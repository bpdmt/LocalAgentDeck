#!/usr/bin/env python3
"""LocalAgent Deck 本地控制台：FastAPI 后端 + 单页前端（离线可用，无外部 CDN）。"""
from __future__ import annotations

import hmac
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, List

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from agent import LLMClient, Workspace, run_task  # noqa: E402
from agent.tools import unsafe_full_access_enabled  # noqa: E402
from bench_prefix import run_benchmark, render_markdown  # noqa: E402

BASE_URL = os.environ.get("SGLANG_BASE_URL", "http://127.0.0.1:30000/v1")
MODEL = os.environ.get("SGLANG_MODEL", "default")
WORKSPACE = os.environ.get("AGENT_WORKSPACE", str(HERE / "workspace"))
KB_DIR = os.environ.get("AGENT_KB_DIR", str(HERE / "kb"))
MAX_STEPS = int(os.environ.get("AGENT_MAX_STEPS", "8"))
MAX_CONCURRENT = max(1, int(os.environ.get("AGENT_MAX_CONCURRENT", "2")))
RUNS_DIR = Path(os.environ.get("AGENT_RUNS_DIR", str(HERE / "results" / "runs")))
UNSAFE_FULL_ACCESS = unsafe_full_access_enabled()
# 默认只监听本机回环；需要局域网/容器访问时显式设置 WEB_HOST=0.0.0.0（并强烈建议同时设置 WEB_AUTH_TOKEN）
WEB_HOST = os.environ.get("WEB_HOST", "127.0.0.1").strip() or "127.0.0.1"
# 可选访问令牌（默认关闭）：设置后所有 /api/* 请求必须带 X-Auth-Token 头或 ?token= 参数
AUTH_TOKEN = os.environ.get("WEB_AUTH_TOKEN", "").strip()
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
if UNSAFE_FULL_ACCESS:
    print(
        "[!] 警告：AGENT_UNSAFE_FULL_ACCESS=1 已启用：文件工具不限 workspace、"
        "run_python 可直接执行任意系统命令/联网；仅限隔离虚拟机/容器使用，切勿暴露 8080 端口。",
        flush=True,
    )

app = FastAPI(title="LocalAgent Deck", version="0.3.0")


@app.middleware("http")
async def _auth_middleware(request: Request, call_next):
    """可选访问令牌：AUTH_TOKEN 为空时直接放行；设置后仅拦截 /api/*（页面本身无敏感数据）。"""
    token = AUTH_TOKEN
    if token and request.url.path.startswith("/api/"):
        got = request.headers.get("x-auth-token") or request.query_params.get("token") or ""
        if not hmac.compare_digest(got.encode("utf-8"), token.encode("utf-8")):
            return JSONResponse({"detail": "unauthorized: 缺少或错误的访问令牌（X-Auth-Token）"}, status_code=401)
    return await call_next(request)


TASKS: Dict[str, Dict[str, Any]] = {}
BENCHES: Dict[str, Dict[str, Any]] = {}
_LOCK = threading.Lock()
_TASK_SEM = threading.BoundedSemaphore(MAX_CONCURRENT)


def _now() -> float:
    return time.time()


def _persist(task_id: str) -> None:
    """任务结束后把完整轨迹（events/answer/usage）落盘到 results/runs/<id>.json，供重启后回放审计。"""
    try:
        with _LOCK:
            data = json.loads(json.dumps(TASKS.get(task_id) or {}, ensure_ascii=False, default=str))
        if not data or data.get("status") in (None, "queued", "running"):
            return
        RUNS_DIR.mkdir(parents=True, exist_ok=True)
        f = RUNS_DIR / f"{task_id}.json"
        tmp = f.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(f)
    except Exception:  # noqa: BLE001 落盘失败不影响任务本身
        pass


def load_persisted_tasks() -> int:
    """启动时把已落盘的历史任务读回 TASKS（只读回放），返回读回条数。"""
    if not RUNS_DIR.is_dir():
        return 0
    loaded = 0
    for f in sorted(RUNS_DIR.glob("*.json")):
        try:
            t = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(t, dict) or not t.get("id") or t.get("status") not in ("done", "failed", "max_steps"):
            continue
        t["replayed"] = True
        with _LOCK:
            if t["id"] not in TASKS:
                TASKS[t["id"]] = t
                loaded += 1
    return loaded


def _run(task_id: str, instruction: str) -> None:
    task = TASKS[task_id]
    client = LLMClient(BASE_URL, MODEL)
    ws = Workspace(WORKSPACE)

    def on_event(evt: Dict[str, Any]) -> None:
        with _LOCK:
            task["events"].append(evt)
            task["updated_at"] = _now()

    try:
        res = run_task(instruction, client, ws, max_steps=MAX_STEPS, on_event=on_event)
        with _LOCK:
            task.update(
                status="done" if res["status"] == "done" else res["status"],
                answer=res["answer"],
                usage=res["usage"],
                llm_calls=res["llm_calls"],
                elapsed_total=res["elapsed_total"],
                updated_at=_now(),
            )
        _persist(task_id)
    except Exception as e:  # noqa: BLE001
        with _LOCK:
            task["status"] = "failed"
            task["error"] = f"{type(e).__name__}: {e}"
            task["events"].append({"type": "error", "content": task["error"], "ts": 0})
            task["updated_at"] = _now()
        _persist(task_id)


@app.get("/")
def index():
    return FileResponse(HERE / "web" / "index.html")


@app.get("/api/config")
def config():
    return {
        "base_url": BASE_URL,
        "model": MODEL,
        "workspace": WORKSPACE,
        "max_steps": MAX_STEPS,
        "max_concurrent": MAX_CONCURRENT,
        "unsafe_full_access": UNSAFE_FULL_ACCESS,
        "auth_required": bool(AUTH_TOKEN),
    }


@app.get("/api/health")
def health():
    c = LLMClient(BASE_URL, MODEL)
    return {"llm": c.health(), "base_url": BASE_URL}


def _queued_run(task_id: str, instruction: str) -> None:
    """并发上限 MAX_CONCURRENT：超出的任务保持 queued 状态，拿到槽位后才真正执行。"""
    with _TASK_SEM:
        with _LOCK:
            task = TASKS.get(task_id)
            if task is None:
                return
            task["status"] = "running"
            task["started_at"] = _now()
            task["updated_at"] = _now()
        _run(task_id, instruction)


@app.post("/api/tasks")
def create_task(payload: Dict[str, Any]):
    instruction = str(payload.get("instruction", "")).strip()
    if not instruction:
        raise HTTPException(status_code=400, detail="instruction 不能为空")
    task_id = uuid.uuid4().hex[:8]
    task = {
        "id": task_id,
        "instruction": instruction,
        "status": "queued",
        "created_at": _now(),
        "started_at": None,
        "updated_at": _now(),
        "events": [],
        "answer": "",
        "usage": {},
        "llm_calls": 0,
        "elapsed_total": None,
    }
    with _LOCK:
        TASKS[task_id] = task
    threading.Thread(target=_queued_run, args=(task_id, instruction), daemon=True).start()
    return {"id": task_id}


@app.get("/api/tasks")
def list_tasks():
    with _LOCK:
        ordered = sorted(TASKS.values(), key=lambda x: x["created_at"])
        queued = [t["id"] for t in ordered if t.get("status") == "queued"]
        items = [
            {k: t.get(k) for k in ("id", "instruction", "status", "created_at", "started_at", "updated_at", "answer", "llm_calls", "elapsed_total")}
            | {"queue_position": (queued.index(t["id"]) + 1) if t.get("status") == "queued" else None}
            for t in reversed(ordered)
        ]
    return {"tasks": items}


@app.get("/api/tasks/{task_id}")
def get_task(task_id: str):
    with _LOCK:
        t = TASKS.get(task_id)
        if not t:
            raise HTTPException(status_code=404, detail="task not found")
        return dict(t)


# ---------------- 前缀复用对比（bench_prefix） ----------------
def _run_bench(bench_id: str, sessions: int) -> None:
    bench = BENCHES[bench_id]

    def progress(msg: str) -> None:
        with _LOCK:
            bench["progress"].append(msg)
            bench["updated_at"] = _now()

    try:
        res = run_benchmark(BASE_URL, MODEL, KB_DIR, sessions, 1, progress)
        with _LOCK:
            bench.update(
                status="done",
                result=res,
                summary=res["summary"],
                markdown=render_markdown(res),
                updated_at=_now(),
            )
    except Exception as e:  # noqa: BLE001
        with _LOCK:
            bench["status"] = "failed"
            bench["error"] = f"{type(e).__name__}: {e}"
            bench["updated_at"] = _now()


@app.post("/api/bench/prefix")
def create_bench(payload: Dict[str, Any] | None = None):
    sessions = int((payload or {}).get("sessions", 6))
    sessions = max(2, min(sessions, 8))
    bench_id = uuid.uuid4().hex[:8]
    bench = {
        "id": bench_id,
        "status": "running",
        "sessions": sessions,
        "created_at": _now(),
        "updated_at": _now(),
        "progress": [],
    }
    with _LOCK:
        BENCHES[bench_id] = bench
    threading.Thread(target=_run_bench, args=(bench_id, sessions), daemon=True).start()
    return {"id": bench_id}


@app.get("/api/bench/prefix/latest")
def latest_bench():
    with _LOCK:
        done = [b for b in BENCHES.values() if b["status"] == "done"]
        if done:
            return dict(max(done, key=lambda b: b["created_at"]))
    # 服务重启后回退到落盘结果
    f = HERE / "results" / "prefix_bench.json"
    if f.is_file():
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            return {"id": "file", "status": "done", "result": data, "summary": data.get("summary"), "created_at": 0}
        except Exception:  # noqa: BLE001
            pass
    return {"status": "none"}


@app.get("/api/bench/prefix/{bench_id}")
def get_bench(bench_id: str):
    with _LOCK:
        b = BENCHES.get(bench_id)
        if not b:
            raise HTTPException(status_code=404, detail="bench not found")
        return dict(b)


# ---------------- 运行状态 / 资源面板 ----------------
_INFO_CACHE: Dict[str, Any] = {"ts": 0.0, "data": {}}


def _root_url() -> str:
    return BASE_URL[:-3] if BASE_URL.endswith("/v1") else BASE_URL


def _server_info() -> Dict[str, Any]:
    """30 秒缓存一次 /get_server_info，避免面板轮询拖慢推理服务。"""
    now = _now()
    if now - _INFO_CACHE["ts"] < 30 and _INFO_CACHE["data"]:
        return _INFO_CACHE["data"]
    data: Dict[str, Any] = {}
    try:
        with urllib.request.urlopen(_root_url() + "/get_server_info", timeout=3.0) as r:
            raw = json.loads(r.read().decode("utf-8"))
        data = {k: raw.get(k) for k in ("status", "version", "model_path", "max_total_num_tokens", "max_running_requests", "enable_metrics")}
    except Exception:  # noqa: BLE001
        data = {}
    _INFO_CACHE.update(ts=now, data=data)
    return data


def _parse_metrics() -> Dict[str, float] | None:
    """读取 SGLang Prometheus /metrics（需 --enable-metrics）；未开启或不可达返回 None。"""
    try:
        with urllib.request.urlopen(_root_url() + "/metrics", timeout=2.0) as r:
            text = r.read().decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return None
    out: Dict[str, float] = {}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        name, _, val = line.partition(" ")
        if not name.startswith("sglang:"):
            continue
        key = name.split("{", 1)[0][len("sglang:"):]
        try:
            out[key] = float(val)
        except ValueError:
            continue
    return out or None


def _amd_gpu_name() -> str:
    try:
        txt = Path("/sys/class/drm/card0/device/product_name").read_text().strip()
        if txt:
            return txt
    except OSError:
        pass
    return "AMD GPU (ROCm)"


def _gpu_stats_amd() -> Dict[str, Any] | None:
    """AMD ROCm 显卡指标：优先 rocm-smi --json，退回 sysfs（赛期 W7900D / 魔搭 MI308X 均适用）。"""
    exe = shutil.which("rocm-smi")
    if exe:
        try:
            out = subprocess.check_output(
                [exe, "--showproductname", "--showuse", "--showmemuse", "--showmeminfo", "vram", "--json"],
                timeout=3, text=True,
            )
            data = json.loads(out)
            for key, card in data.items():
                if not (str(key).startswith("card") and isinstance(card, dict)):
                    continue
                total_b = float(card.get("VRAM Total Memory (B)") or 0)
                if total_b <= 0:
                    continue
                series = str(card.get("Card Series") or "").strip()
                sku = str(card.get("Card SKU") or "").strip()
                if series and series.upper() != "N/A":
                    name = series
                elif sku:
                    name = f"AMD GPU ({sku})"
                else:
                    name = _amd_gpu_name()
                return {
                    "name": name,
                    "mem_used_mb": round(float(card.get("VRAM Total Used Memory (B)") or 0) / 1048576, 1),
                    "mem_total_mb": round(total_b / 1048576, 1),
                    "util_gpu": float(card.get("GPU use (%)") or 0),
                }
        except Exception:  # noqa: BLE001
            pass
    try:
        for busy in sorted(Path("/sys/class/drm").glob("card*/device/gpu_busy_percent")):
            dev = busy.parent
            total_b = float((dev / "mem_info_vram_total").read_text().strip())
            if total_b <= 0:
                continue
            return {
                "name": _amd_gpu_name(),
                "mem_used_mb": round(float((dev / "mem_info_vram_used").read_text().strip()) / 1048576, 1),
                "mem_total_mb": round(total_b / 1048576, 1),
                "util_gpu": float(busy.read_text().strip()),
            }
    except Exception:  # noqa: BLE001
        pass
    return None


def _gpu_stats() -> Dict[str, Any] | None:
    exe = shutil.which("nvidia-smi")
    if exe:
        try:
            out = subprocess.check_output(
                [exe, "--query-gpu=name,memory.used,memory.total,utilization.gpu", "--format=csv,noheader,nounits"],
                timeout=3, text=True,
            )
            first = out.strip().splitlines()[0]
            name, used, total, util = [x.strip() for x in first.split(",")]
            return {"name": name, "mem_used_mb": float(used), "mem_total_mb": float(total), "util_gpu": float(util)}
        except Exception:  # noqa: BLE001
            pass
    return _gpu_stats_amd()


@app.get("/api/stats")
def stats():
    with _LOCK:
        statuses = [t.get("status") for t in TASKS.values()]
    running = statuses.count("running")
    queued = statuses.count("queued")
    done = statuses.count("done")
    failed = statuses.count("failed") + statuses.count("max_steps")
    metrics = _parse_metrics()
    picked = None
    if metrics is not None:
        pick = ("num_running_reqs", "num_queue_reqs", "token_usage", "gen_throughput", "cache_hit_rate",
                "kv_used_tokens", "kv_available_tokens", "kv_evictable_tokens", "num_used_tokens", "max_total_num_tokens")
        picked = {k: metrics.get(k) for k in pick if k in metrics}
    try:
        llm_ok = bool(LLMClient(BASE_URL, MODEL).health().get("ok"))
    except Exception:  # noqa: BLE001
        llm_ok = False
    return {
        "queue": {"concurrency_limit": MAX_CONCURRENT, "running": running, "queued": queued, "done": done, "failed": failed},
        "llm": {"ok": llm_ok, "info": _server_info()},
        "gpu": _gpu_stats(),
        "metrics": picked,
    }


if __name__ == "__main__":
    import uvicorn

    n = load_persisted_tasks()
    if n:
        print(f"[*] 已从 {RUNS_DIR} 读回 {n} 条历史任务（可回放）")
    if WEB_HOST not in _LOOPBACK_HOSTS and not AUTH_TOKEN:
        print(
            f"[!] 警告：控制台绑定在 {WEB_HOST}（非本机回环）且未设置 WEB_AUTH_TOKEN，"
            "同一网络内任何人都可访问页面并派发任务；建议改为默认 127.0.0.1 或设置访问令牌。",
            flush=True,
        )
    port = int(os.environ.get("WEB_PORT", "8080"))
    uvicorn.run(app, host=WEB_HOST, port=port, log_level="warning")