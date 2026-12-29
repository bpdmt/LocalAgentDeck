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