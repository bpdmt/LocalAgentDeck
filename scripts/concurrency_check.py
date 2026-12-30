#!/usr/bin/env python3
"""单 SGLang 服务并发压测（推荐做法的验证脚本）。

同一台推理服务（一个 SGLang 实例）上，用 1/2/4/8 路并发客户端发同一批请求，
统计墙钟耗时、总吞吐（completion tok/s）、单请求延迟 p50/p95。
不额外起第二个模型服务，避免显存/端口冲突。

用法：
  python scripts/concurrency_check.py --base-url http://127.0.0.1:30000/v1 --model default
  python scripts/concurrency_check.py --levels 1,2,4,8 --requests 8 --max-tokens 64
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import statistics
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

PROMPTS = [
    "用一句话解释什么是 SGLang 的 prefix cache。",
    "值班交接需要记录哪四个要素？请简短列出。",
    "P1 故障通常需要在多久内升级？一句话回答。",
    "灰度发布常见比例档位有哪些？简短列出。",
    "Redis 连接池耗尽时先做什么？一句话回答。",
    "回滚流程一般包含哪几步？用短句列出。",
    "推理服务显存不足报警时，第一步调哪个参数？",
    "磁盘写满导致服务不可用，应先清理什么？一句话回答。",
    "常规发布窗口是什么时间？一句话回答。",
    "解释 TTFT 和吞吐（tok/s）的区别，各一句。",
    "什么是 continuous batching？一句话回答。",
    "KV cache 占用过高会带来什么风险？一句话回答。",
]


def _one(base_url: str, model: str, prompt: str, max_tokens: int, timeout: float) -> dict:
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0.0,
        "stream": False,
    }
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=data,
        headers={"Content-Type": "application/json", "Authorization": "Bearer sk-local"},
        method="POST",
    )
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            payload = json.loads(r.read().decode("utf-8"))
        dt = time.perf_counter() - t0
        usage = payload.get("usage") or {}
        return {
            "ok": True,
            "latency_s": round(dt, 4),
            "completion_tokens": int(usage.get("completion_tokens") or 0),
            "prompt_tokens": int(usage.get("prompt_tokens") or 0),
            "text": (payload.get("choices") or [{}])[0].get("message", {}).get("content", "")[:80],
        }
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "latency_s": round(time.perf_counter() - t0, 4), "error": str(e)[:200]}


def _warmup(base_url: str, model: str, timeout: float) -> None:
    _one(base_url, model, "你好，请只回复：ok", 8, timeout)


def run_level(base_url: str, model: str, level: int, requests: int, max_tokens: int, timeout: float) -> dict:
    prompts = [PROMPTS[i % len(PROMPTS)] for i in range(requests)]
    t0 = time.perf_counter()
    with cf.ThreadPoolExecutor(max_workers=level) as ex:
        results = list(ex.map(lambda p: _one(base_url, model, p, max_tokens, timeout), prompts))
    wall = time.perf_counter() - t0
    ok = [r for r in results if r.get("ok")]
    lat = sorted(float(r["latency_s"]) for r in ok)
    comp = sum(int(r.get("completion_tokens") or 0) for r in ok)
    prompt_tok = sum(int(r.get("prompt_tokens") or 0) for r in ok)

    def pct(xs, p):
        if not xs:
            return None
        k = min(len(xs) - 1, max(0, int(round((len(xs) - 1) * p))))
        return round(xs[k], 4)

    return {
        "concurrency": level,
        "requests": requests,
        "ok": len(ok),
        "failed": len(results) - len(ok),
        "wall_s": round(wall, 3),
        "completion_tokens": comp,
        "prompt_tokens": prompt_tok,
        "throughput_tok_s": round(comp / wall, 2) if wall > 0 else 0.0,
        "latency_p50_s": pct(lat, 0.5),
        "latency_p95_s": pct(lat, 0.95),
        "latency_mean_s": round(statistics.mean(lat), 4) if lat else None,
        "errors": [r.get("error") for r in results if not r.get("ok")][:2],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="单 SGLang 服务并发压测（1/2/4/8 客户端共享一个推理实例）")
    ap.add_argument("--base-url", default=os.environ.get("SGLANG_BASE_URL", "http://127.0.0.1:30000/v1"))
    ap.add_argument("--model", default=os.environ.get("SGLANG_MODEL", "default"))
    ap.add_argument("--levels", default="1,2,4,8", help="并发度列表，逗号分隔")
    ap.add_argument("--requests", type=int, default=8, help="每个并发度发送的请求数")
    ap.add_argument("--max-tokens", type=int, default=64)
    ap.add_argument("--timeout", type=float, default=180.0)
    ap.add_argument("--out-dir", default="results")
    ap.add_argument("--tag", default="")
    args = ap.parse_args()

    levels = [int(x) for x in args.levels.split(",") if x.strip()]
    print(f"目标：{args.base_url}  model={args.model}  levels={levels}  requests={args.requests}  max_tokens={args.max_tokens}")
    _warmup(args.base_url, args.model, args.timeout)
    rows = []
    for lv in levels:
        row = run_level(args.base_url, args.model, lv, args.requests, args.max_tokens, args.timeout)
        rows.append(row)
        print(
            f"concurrency={lv}: ok={row['ok']}/{row['requests']} wall={row['wall_s']}s "
            f"throughput={row['throughput_tok_s']} tok/s p50={row['latency_p50_s']}s p95={row['latency_p95_s']}s"
        )
    result = {
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "base_url": args.base_url,
        "model": args.model,
        "max_tokens": args.max_tokens,
        "requests": args.requests,
        "tag": args.tag,
        "levels": rows,
    }
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_json = out_dir / "concurrency_check.json"
    out_json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    baseline = rows[0]["throughput_tok_s"] if rows else 0
    lines = [
        "# 单服务并发压测（SGLang continuous batching）",
        "",
        f"- 时间：{result['run_at']}　模型：`{args.model}`　每档请求数：{args.requests}　max_tokens：{args.max_tokens}",
        "",
        "| 并发客户端数 | 成功/总数 | 墙钟(s) | 总吞吐(tok/s) | 延迟 p50(s) | 延迟 p95(s) |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['concurrency']} | {r['ok']}/{r['requests']} | {r['wall_s']} | {r['throughput_tok_s']} | {r['latency_p50_s']} | {r['latency_p95_s']} |"
        )
    lines += [
        "",
        f"> 所有并发档位共享同一个 SGLang 服务实例；相对 1 路并发的吞吐提升：{rows[-1]['throughput_tok_s'] / baseline:.2f}×（{baseline} → {rows[-1]['throughput_tok_s']} tok/s）。"
        if baseline and rows
        else "",
    ]
    out_md = out_dir / "concurrency_check.md"
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"已写入 {out_json} 与 {out_md}")
    return 0 if all(r["failed"] == 0 for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
