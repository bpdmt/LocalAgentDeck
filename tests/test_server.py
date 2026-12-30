"""控制台后端单测（不依赖真实推理服务）：/metrics 解析、/api/stats 聚合、任务排队位次、参数校验。"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import server


@pytest.fixture(autouse=True)
def isolated_state(monkeypatch):
    """每个用例用干净的 TASKS / 缓存，避免互相污染。"""
    monkeypatch.setattr(server, "TASKS", {})
    monkeypatch.setattr(server, "BENCHES", {})
    monkeypatch.setattr(server, "_INFO_CACHE", {"ts": 0.0, "data": {}})
    yield


class _FakeResp:
    def __init__(self, text):
        self._text = text

    def read(self):
        return self._text.encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


METRICS_TEXT = """# HELP sglang:num_running_reqs The number of requests currently running.
# TYPE sglang:num_running_reqs gauge
sglang:num_running_reqs{model_name="default"} 2.0
sglang:num_queue_reqs 1.0
sglang:gen_throughput 152.5
sglang:cache_hit_rate 0.99
sglang:token_usage 0.49
sglang:num_used_tokens 4096.0
sglang:max_total_num_tokens 8356.0
sglang:kv_evictable_tokens 2048.0
other_metric 123
malformed_line_without_value
"""


def test_parse_metrics_extracts_sglang_gauges(monkeypatch):
    monkeypatch.setattr(server.urllib.request, "urlopen", lambda url, timeout=2.0: _FakeResp(METRICS_TEXT))
    m = server._parse_metrics()
    assert m is not None
    assert m["num_running_reqs"] == 2.0
    assert m["num_queue_reqs"] == 1.0
    assert m["gen_throughput"] == 152.5
    assert m["cache_hit_rate"] == 0.99
    assert m["token_usage"] == 0.49
    assert "other_metric" not in m


def test_parse_metrics_returns_none_when_unreachable(monkeypatch):
    def boom(*a, **k):
        raise OSError("connection refused")

    monkeypatch.setattr(server.urllib.request, "urlopen", boom)
    assert server._parse_metrics() is None


def test_parse_metrics_returns_none_when_no_sglang_metrics(monkeypatch):
    monkeypatch.setattr(server.urllib.request, "urlopen", lambda url, timeout=2.0: _FakeResp("# only comments\nfoo 1\n"))
    assert server._parse_metrics() is None


def _patch_stats_deps(monkeypatch, metrics=METRICS_TEXT, gpu=True):
    if metrics is None:
        monkeypatch.setattr(server, "_parse_metrics", lambda: None)
    else:
        monkeypatch.setattr(server.urllib.request, "urlopen", lambda url, timeout=2.0: _FakeResp(metrics))
    monkeypatch.setattr(server, "_gpu_stats", lambda: (
        {"name": "RTX 5060 Ti", "mem_used_mb": 6800.0, "mem_total_mb": 8151.0, "util_gpu": 97.0} if gpu else None
    ))
    monkeypatch.setattr(server, "_server_info", lambda: {"status": "ok", "max_total_num_tokens": 8356})
    monkeypatch.setattr(server.LLMClient, "health", lambda self: {"ok": True, "status": 200})


def test_stats_aggregates_queue_gpu_metrics(monkeypatch):
    _patch_stats_deps(monkeypatch)
    server.TASKS.update({
        "a": {"status": "running"}, "b": {"status": "running"}, "c": {"status": "queued"},
        "d": {"status": "done"}, "e": {"status": "failed"}, "f": {"status": "max_steps"},
    })
    s = server.stats()
    assert s["queue"] == {"concurrency_limit": server.MAX_CONCURRENT, "running": 2, "queued": 1, "done": 1, "failed": 2}
    assert s["gpu"]["mem_total_mb"] == 8151.0 and s["gpu"]["util_gpu"] == 97.0
    assert s["metrics"]["token_usage"] == 0.49 and s["metrics"]["gen_throughput"] == 152.5
    assert "num_running_reqs" in s["metrics"]
    assert s["llm"]["ok"] is True


def test_stats_degrades_gracefully_without_metrics_or_gpu(monkeypatch):
    _patch_stats_deps(monkeypatch, metrics=None, gpu=False)
    s = server.stats()
    assert s["metrics"] is None and s["gpu"] is None
    assert s["queue"]["concurrency_limit"] >= 1


def test_gpu_stats_amd_uses_rocm_smi_json(monkeypatch):
    """AMD 环境无 nvidia-smi 时，回退到 rocm-smi --json 解析显存与利用率。"""
    real_which = server.shutil.which
    monkeypatch.setattr(server.shutil, "which", lambda name: "/opt/rocm/bin/rocm-smi" if name == "rocm-smi" else (None if name == "nvidia-smi" else real_which(name)))
    monkeypatch.setattr(server, "_amd_gpu_name", lambda: "AMD Radeon PRO W7900D")

    def fake_check_output(cmd, timeout=3, text=True, **kw):
        assert "--showmeminfo" in cmd and "--json" in cmd and "--showproductname" in cmd
        return (
            '{"card0": {"Card Series": "N/A", "Card SKU": "M3080202", "GPU use (%)": "37", '
            '"GPU Memory Allocated (VRAM%)": "81", '
            '"VRAM Total Memory (B)": "205822885888", "VRAM Total Used Memory (B)": "167843958784"}}'
        )

    monkeypatch.setattr(server.subprocess, "check_output", fake_check_output)
    g = server._gpu_stats()
    assert g["name"] == "AMD GPU (M3080202)"
    assert g["util_gpu"] == 37.0
    assert g["mem_total_mb"] == round(205822885888 / 1048576, 1)
    assert g["mem_used_mb"] == round(167843958784 / 1048576, 1)


def test_gpu_stats_amd_prefers_card_series(monkeypatch):
    monkeypatch.setattr(server.shutil, "which", lambda name: "/opt/rocm/bin/rocm-smi" if name == "rocm-smi" else None)
    monkeypatch.setattr(server.subprocess, "check_output", lambda *a, **k: (
        '{"card0": {"Card Series": "AMD Radeon PRO W7900D", "Card SKU": "X", "GPU use (%)": "5", '
        '"VRAM Total Memory (B)": "51539607552", "VRAM Total Used Memory (B)": "10737418240"}}'
    ))
    g = server._gpu_stats()
    assert g["name"] == "AMD Radeon PRO W7900D"
    assert g["util_gpu"] == 5.0 and g["mem_total_mb"] == 49152.0 and g["mem_used_mb"] == 10240.0


def test_gpu_stats_amd_falls_back_to_sysfs(monkeypatch, tmp_path):
    """rocm-smi 不可用或报错时，退回 /sys/class/drm 的 gpu_busy_percent / mem_info_vram_*。"""
    dev = tmp_path / "card0" / "device"
    dev.mkdir(parents=True)
    (dev / "gpu_busy_percent").write_text("42\n")
    (dev / "mem_info_vram_total").write_text(str(48 * 1024 ** 3) + "\n")
    (dev / "mem_info_vram_used").write_text(str(12 * 1024 ** 3) + "\n")
    real_which = server.shutil.which
    monkeypatch.setattr(server.shutil, "which", lambda name: None if name in ("nvidia-smi", "rocm-smi") else real_which(name))
    monkeypatch.setattr(server, "_amd_gpu_name", lambda: "AMD Radeon PRO W7900D")
    busy_files = list(tmp_path.glob("card*/device/gpu_busy_percent"))
    monkeypatch.setattr(server.Path, "glob", lambda self, pat: busy_files)
    g = server._gpu_stats()
    assert g["util_gpu"] == 42.0
    assert g["mem_total_mb"] == 49152.0 and g["mem_used_mb"] == 12288.0


def test_gpu_stats_none_when_no_vendor_tool(monkeypatch):
    real_which = server.shutil.which
    monkeypatch.setattr(server.shutil, "which", lambda name: None if name in ("nvidia-smi", "rocm-smi") else real_which(name))
    monkeypatch.setattr(server.Path, "glob", lambda self, pat: [])
    assert server._gpu_stats() is None


def test_create_task_rejects_empty_instruction():
    with pytest.raises(HTTPException) as ei:
        server.create_task({"instruction": "   "})
    assert ei.value.status_code == 400


def test_list_tasks_queue_position_and_order(monkeypatch):
    server.TASKS.update({
        "t1": {"id": "t1", "instruction": "a", "status": "done", "created_at": 1.0},
        "t2": {"id": "t2", "instruction": "b", "status": "queued", "created_at": 2.0},
        "t3": {"id": "t3", "instruction": "c", "status": "queued", "created_at": 3.0},
    })
    out = server.list_tasks()["tasks"]
    # 新任务在前
    assert [t["id"] for t in out] == ["t3", "t2", "t1"]
    pos = {t["id"]: t["queue_position"] for t in out}
    assert pos == {"t2": 1, "t3": 2, "t1": None}


def test_get_task_404_and_found():
    with pytest.raises(HTTPException) as ei:
        server.get_task("missing")
    assert ei.value.status_code == 404
    server.TASKS["x"] = {"id": "x", "status": "done"}
    assert server.get_task("x")["status"] == "done"


def test_latest_bench_falls_back_to_file(monkeypatch):
    monkeypatch.setattr(server, "BENCHES", {})
    out = server.latest_bench()
    # 仓库里有 results/prefix_bench.json，应能回退读到
    assert out.get("status") == "done" and out.get("summary")


# ---------------- 任务轨迹落盘 / 回放 ----------------
def test_persist_and_load_roundtrip(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "RUNS_DIR", tmp_path / "runs")
    task = {
        "id": "abc12345", "instruction": "ALM-2003 怎么处理", "status": "done",
        "created_at": 1.0, "started_at": 1.1, "updated_at": 2.0,
        "events": [{"type": "action", "step": 1, "action": "search_kb", "args": {"query": "x"}},
                   {"type": "final", "status": "done", "answer": "答案"}],
        "answer": "答案", "usage": {"total_tokens": 100}, "llm_calls": 2, "elapsed_total": 0.9,
    }
    server.TASKS["abc12345"] = dict(task)
    server._persist("abc12345")
    f = tmp_path / "runs" / "abc12345.json"
    assert f.is_file()
    assert not (tmp_path / "runs" / "abc12345.json.tmp").exists()

    # 模拟重启：清空内存后从磁盘读回
    server.TASKS.clear()
    assert server.load_persisted_tasks() == 1
    got = server.TASKS["abc12345"]
    assert got["replayed"] is True
    assert got["answer"] == "答案" and got["usage"]["total_tokens"] == 100
    assert [e["type"] for e in got["events"]] == ["action", "final"]
    # 已有同 id 时不覆盖；重复加载不重复计数
    assert server.load_persisted_tasks() == 0


def test_persist_skips_unfinished_tasks(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "RUNS_DIR", tmp_path / "runs")
    server.TASKS["q1"] = {"id": "q1", "status": "queued"}
    server.TASKS["r1"] = {"id": "r1", "status": "running"}
    server._persist("q1")
    server._persist("r1")
    assert not (tmp_path / "runs").exists() or not list((tmp_path / "runs").glob("*.json"))


def test_load_persisted_ignores_corrupt_and_unfinished_files(monkeypatch, tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()
    monkeypatch.setattr(server, "RUNS_DIR", runs)
    (runs / "broken.json").write_text("{not json", encoding="utf-8")
    (runs / "running.json").write_text('{"id":"run1","status":"running"}', encoding="utf-8")
    (runs / "good.json").write_text('{"id":"ok1","status":"failed","error":"boom","events":[]}', encoding="utf-8")
    assert server.load_persisted_tasks() == 1
    assert set(server.TASKS) == {"ok1"}


def test_replayed_task_visible_via_api_get(monkeypatch, tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()
    monkeypatch.setattr(server, "RUNS_DIR", runs)
    data = {"id": "rep00001", "instruction": "q", "status": "done", "created_at": 1.0,
            "events": [{"type": "final", "status": "done", "answer": "a"}], "answer": "a"}
    (runs / "rep00001.json").write_text(__import__("json").dumps(data, ensure_ascii=False), encoding="utf-8")
    server.load_persisted_tasks()
    listed = server.list_tasks()["tasks"]
    assert any(t["id"] == "rep00001" and t["status"] == "done" for t in listed)
    assert server.get_task("rep00001")["events"][0]["type"] == "final"


# ---------------- 监听地址与可选访问令牌 ----------------
def test_auth_disabled_by_default_allows_api(monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(server, "AUTH_TOKEN", "")
    client = TestClient(server.app)
    r = client.get("/api/config")
    assert r.status_code == 200
    assert r.json()["auth_required"] is False


def test_auth_token_required_for_api_when_configured(monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(server, "AUTH_TOKEN", "s3cret-token")
    client = TestClient(server.app)
    # 无令牌 / 错令牌 → 401；正确 Header 或 query → 200；页面本身不拦截
    assert client.get("/api/config").status_code == 401
    assert client.get("/api/config", headers={"X-Auth-Token": "wrong"}).status_code == 401
    ok = client.get("/api/config", headers={"X-Auth-Token": "s3cret-token"})
    assert ok.status_code == 200 and ok.json()["auth_required"] is True
    assert client.get("/api/config?token=s3cret-token").status_code == 200
    assert client.get("/").status_code == 200


def test_web_host_defaults_to_loopback_and_listeners_are_local():
    """控制台与 start.sh 的 SGLang 默认只监听本机回环，避免局域网无鉴权暴露。"""
    from pathlib import Path

    root = Path(server.__file__).resolve().parent
    start_sh = (root / "start.sh").read_text(encoding="utf-8", errors="replace")
    deploy_sh = (root / "scripts" / "deploy_contest.sh").read_text(encoding="utf-8", errors="replace")
    server_py = (root / "server.py").read_text(encoding="utf-8", errors="replace")
    assert "--host 0.0.0.0" not in start_sh
    assert 'SGLANG_HOST="${SGLANG_HOST:-127.0.0.1}"' in start_sh
    assert '--host "$SGLANG_HOST"' in start_sh
    assert "--host 127.0.0.1" in deploy_sh
    assert 'WEB_HOST = os.environ.get("WEB_HOST", "127.0.0.1")' in server_py
    assert 'os.environ.get("WEB_AUTH_TOKEN", "")' in server_py