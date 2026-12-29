#!/usr/bin/env python3
"""前缀复用对比基准（SGLang prefix cache / RadixAttention）。

对比两种多会话组织方式在同一张卡、同一模型下的 TTFT 与 token 成本：
  A. isolated —— 每个会话的 system 开头带各自的会话标识（前缀互不相同 → 无法命中前缀缓存）
  B. shared   —— 所有会话共用同一段「system + 知识库」长前缀，各自的问题放在最后（命中前缀缓存）

用法：
  python bench_prefix.py --base-url http://127.0.0.1:30000/v1 --sessions 8
输出：
  results/prefix_bench.json + results/prefix_bench.md + 控制台表格

也被 server.py 的 /api/bench/prefix 复用：run_benchmark(...)。
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List

HERE = Path(__file__).resolve().parent

QUESTIONS = [
    "ALM-2003 应该怎么处理？",
    "常规发布窗口是什么时间？",
    "P1 故障多久要升级？",
    "回滚流程有哪几步？",
    "值班交接四要素是什么？",
    "灰度发布有哪些比例档位？",
    "磁盘写满导致服务不可用怎么处理？",
    "Redis 连接池耗尽怎么解决？",
]


def load_kb_text(kb_dir: Path) -> str:
    parts = []
    for p in sorted(Path(kb_dir).glob("*.md")):
        parts.append(f"===== {p.name} =====\n{p.read_text(encoding='utf-8')}")
    return "\n\n".join(parts)


def stream_chat(base_url: str, model: str, messages: List[Dict[str, str]], max_tokens: int = 16, timeout: int = 180) -> Dict[str, Any]:
    """流式对话：返回 TTFT、总耗时、usage（含 cached_tokens）。"""
    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": 0.0,
        "stream": True,
        "stream_options": {"include_usage": True},
        "chat_template_kwargs": {"enable_thinking": False},
    }
    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.perf_counter()
    ttft = None
    usage: Dict[str, Any] = {}
    text = ""
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        for raw in resp:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                obj = json.loads(data)
            except json.JSONDecodeError:
                continue
            choices = obj.get("choices") or []
            if choices:
                delta = choices[0].get("delta") or {}
                piece = delta.get("content") or ""
                if piece:
                    if ttft is None:
                        ttft = time.perf_counter() - t0
                    text += piece
            if obj.get("usage"):
                usage = obj["usage"]
    total = time.perf_counter() - t0
    if ttft is None:  # 极端情况：没有内容 chunk，退化为总耗时
        ttft = total
    details = usage.get("prompt_tokens_details") or {}
    cached = int(details.get("cached_tokens") or usage.get("cached_tokens") or 0)
    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    return {
        "ttft_s": round(ttft, 4),
        "total_s": round(total, 4),
        "prompt_tokens": prompt_tokens,
        "cached_tokens": cached,
        "hit_rate": round(cached / prompt_tokens, 4) if prompt_tokens else 0.0,
        "text": text[:120],
    }


def _mean(xs: List[float]) -> float:
    return round(statistics.mean(xs), 4) if xs else 0.0


def run_benchmark(
    base_url: str,
    model: str = "default",
    kb_dir: str | os.PathLike | None = None,
    sessions: int = 8,
    repeat: int = 1,
    progress: Callable[[str], None] | None = None,
) -> Dict[str, Any]:
    """执行一次完整对比，返回 {"summary": ..., "records": {...}}。不落盘、不打印，供 CLI 与 Web 复用。"""
    kb_text = load_kb_text(Path(kb_dir or (HERE / "kb"))) * max(1, int(repeat))
    run_id = uuid.uuid4().hex[:6]
    sessions = max(2, min(int(sessions), len(QUESTIONS)))
    questions = [QUESTIONS[i % len(QUESTIONS)] for i in range(sessions)]

    shared_prefix = (
        "你是「星河订单平台」的值班助手。请严格依据下面的值班知识库回答问题，不要编造。\n"
        f"[kb-set:{run_id}]\n\n{kb_text}\n\n===== 知识库结束 ====="
    )
    isolated_prefix = lambda i: (
        f"[会话 {run_id}-sess{i:02d} · 专属知识库副本] 以下内容仅属于本会话。\n\n{kb_text}"
    )
    records: Dict[str, List[Dict[str, Any]]] = {"isolated": [], "shared": []}

    def log(msg: str) -> None:
        if progress:
            progress(msg)

    # ---------- A. 独立前缀（预期无缓存命中） ----------
    for i, q in enumerate(questions):
        r = stream_chat(base_url, model, [
            {"role": "system", "content": isolated_prefix(i)},
            {"role": "user", "content": q},
        ])
        r.update({"session": i, "question": q})
        records["isolated"].append(r)
        log(f"[A 独立前缀] sess{i}: ttft={r['ttft_s']:.3f}s prompt={r['prompt_tokens']} cached={r['cached_tokens']} hit={r['hit_rate']:.0%}")

    # ---------- B. 共享前缀（第 1 个冷启动，其余预期命中） ----------
    for i, q in enumerate(questions):
        r = stream_chat(base_url, model, [
            {"role": "system", "content": shared_prefix},
            {"role": "user", "content": q},
        ])
        r.update({"session": i, "question": q})
        records["shared"].append(r)
        log(f"[B 共享前缀] sess{i}: ttft={r['ttft_s']:.3f}s prompt={r['prompt_tokens']} cached={r['cached_tokens']} hit={r['hit_rate']:.0%}")

    iso, sh = records["isolated"], records["shared"]
    sh_cold, sh_warm = sh[0], sh[1:]
    summary: Dict[str, Any] = {
        "run_id": run_id,
        "model": model,
        "sessions": sessions,
        "prefix_chars": len(shared_prefix),
        "isolated": {
            "ttft_mean_s": _mean([r["ttft_s"] for r in iso]),
            "hit_rate_mean": _mean([r["hit_rate"] for r in iso]),
            "cached_tokens_mean": _mean([r["cached_tokens"] for r in iso]),
            "prompt_tokens_mean": _mean([r["prompt_tokens"] for r in iso]),
            "total_s_mean": _mean([r["total_s"] for r in iso]),
        },
        "shared": {
            "cold_ttft_s": sh_cold["ttft_s"],
            "cold_hit_rate": sh_cold["hit_rate"],
            "warm_ttft_mean_s": _mean([r["ttft_s"] for r in sh_warm]),
            "warm_hit_rate_mean": _mean([r["hit_rate"] for r in sh_warm]),
            "warm_cached_tokens_mean": _mean([r["cached_tokens"] for r in sh_warm]),
            "warm_total_s_mean": _mean([r["total_s"] for r in sh_warm]),
        },
    }
    warm = summary["shared"]["warm_ttft_mean_s"]
    summary["speedup_ttft_isolated_over_shared_warm"] = (
        round(summary["isolated"]["ttft_mean_s"] / warm, 2) if warm else None
    )
    return {"summary": summary, "records": records}


# ---------------- 多轮会话复用对比（会话历史前缀逐轮增长） ----------------
MULTI_TURN_SCRIPTS = [
    [
        "ALM-2003 应该怎么处理？",
        "--mem-fraction-static 要下调多少？",
        "如果还是恢复不了怎么办？",
        "这个告警是什么级别、多久要响应？",
    ],
    [
        "常规发布窗口是什么时间？",
        "发布前检查清单有哪几条？",
        "灰度发布有哪些比例档位？",
        "任意一档错误率超过多少要立即回滚？",
    ],
    [
        "值班交接四要素是什么？",
        "P1 故障多久要升级？",
        "升级时需要带哪些信息？",
        "交接记录写在哪才算完成交接？",
    ],
    [
        "回滚流程有哪几步？",
        "回滚后要验证哪几个核心接口？",
        "数据库变更回滚有什么要求？",
        "回滚结论之后还要创建什么工单？",
    ],
]


def run_multiturn_benchmark(
    base_url: str,
    model: str = "default",
    kb_dir: str | os.PathLike | None = None,
    sessions: int = 3,
    turns: int = 4,
    progress: Callable[[str], None] | None = None,
) -> Dict[str, Any]:
    """对比多轮对话的两种上下文组织方式：

      A. stateless —— 每一轮都把完整会话历史拼成一个新前缀（每轮前缀带不同随机标记 → 前缀缓存无法命中）
      B. session   —— 同一个会话内历史只追加（system+知识库前缀稳定 → 第 2 轮起历史 token 全部命中前缀缓存）

    两者每轮发送的语义内容相同（同样的 system + 知识库 + 历史 + 当前问题），差别只在「前缀是否稳定可复用」。
    """
    kb_text = load_kb_text(Path(kb_dir or (HERE / "kb")))
    run_id = uuid.uuid4().hex[:6]
    sessions = max(1, min(int(sessions), len(MULTI_TURN_SCRIPTS)))
    turns = max(2, min(int(turns), len(MULTI_TURN_SCRIPTS[0])))

    def log(msg: str) -> None:
        if progress:
            progress(msg)

    records: Dict[str, List[Dict[str, Any]]] = {"stateless": [], "session": []}

    for s in range(sessions):
        script = MULTI_TURN_SCRIPTS[s]

        # ---------- A. stateless：每轮重新拼完整历史，前缀带随机标记（无缓存） ----------
        history: List[Dict[str, str]] = []
        for t in range(turns):
            q = script[t]
            nonce = uuid.uuid4().hex[:8]
            system_a = (
                "你是「星河订单平台」的值班助手。请严格依据下面的值班知识库回答问题，不要编造。\n"
                f"[turn:{run_id}-{nonce}]\n\n{kb_text}\n\n===== 知识库结束 ====="
            )
            messages = [{"role": "system", "content": system_a}] + history + [{"role": "user", "content": q}]
            r = stream_chat(base_url, model, messages)
            r.update({"session": s, "turn": t, "question": q, "history_turns": t})
            records["stateless"].append(r)
            log(f"[A 无复用] sess{s} turn{t}: ttft={r['ttft_s']:.3f}s prompt={r['prompt_tokens']} cached={r['cached_tokens']} hit={r['hit_rate']:.0%}")
            history = history + [{"role": "user", "content": q}, {"role": "assistant", "content": r["text"]}]

        # ---------- B. session：同一 system 前缀 + 历史追加 ----------
        system_b = (
            "你是「星河订单平台」的值班助手。请严格依据下面的值班知识库回答问题，不要编造。\n"
            f"[session:{run_id}-sess{s:02d}]\n\n{kb_text}\n\n===== 知识库结束 ====="
        )
        history_b: List[Dict[str, str]] = []
        for t in range(turns):
            q = script[t]
            messages = [{"role": "system", "content": system_b}] + history_b + [{"role": "user", "content": q}]
            r = stream_chat(base_url, model, messages)
            r.update({"session": s, "turn": t, "question": q, "history_turns": t})
            records["session"].append(r)
            log(f"[B 会话复用] sess{s} turn{t}: ttft={r['ttft_s']:.3f}s prompt={r['prompt_tokens']} cached={r['cached_tokens']} hit={r['hit_rate']:.0%}")
            history_b = history_b + [{"role": "user", "content": q}, {"role": "assistant", "content": r["text"]}]

    def _grp(recs: List[Dict[str, Any]]) -> Dict[str, Any]:
        return {
            "n": len(recs),
            "ttft_mean_s": _mean([r["ttft_s"] for r in recs]),
            "prompt_tokens_mean": _mean([r["prompt_tokens"] for r in recs]),
            "cached_tokens_mean": _mean([r["cached_tokens"] for r in recs]),
            "hit_rate_mean": _mean([r["hit_rate"] for r in recs]),
            "new_prefill_tokens_mean": _mean([max(0, r["prompt_tokens"] - r["cached_tokens"]) for r in recs]),
        }

    st = records["stateless"]
    se = records["session"]
    se_cold = [r for r in se if r["turn"] == 0]
    se_warm = [r for r in se if r["turn"] >= 1]
    st_warm = [r for r in st if r["turn"] >= 1]
    summary: Dict[str, Any] = {
        "run_id": run_id,
        "model": model,
        "kind": "multiturn",
        "sessions": sessions,
        "turns": turns,
        "kb_chars": len(kb_text),
        "stateless_all": _grp(st),
        "stateless_warm": _grp(st_warm),
        "session_all": _grp(se),
        "session_cold": _grp(se_cold),
        "session_warm": _grp(se_warm),
    }
    warm_ttft = summary["session_warm"]["ttft_mean_s"]
    summary["speedup_ttft_stateless_over_session_warm"] = (
        round(summary["stateless_warm"]["ttft_mean_s"] / warm_ttft, 2) if warm_ttft else None
    )
    saved = summary["stateless_warm"]["new_prefill_tokens_mean"] - summary["session_warm"]["new_prefill_tokens_mean"]
    summary["prefill_tokens_saved_per_warm_turn"] = round(saved, 1)
    return {"summary": summary, "records": records}


def render_multiturn_markdown(result: Dict[str, Any]) -> str:
    s, recs = result["summary"], result["records"]
    st, se, sw, cw = s["stateless_warm"], s["session_all"], s["session_warm"], s["session_cold"]
    md = [
        "# 多轮会话复用对比（SGLang prefix cache · 会话历史追加）",
        "",
        f"- 运行：{s['run_id']}　模型：`{s['model']}`　{s['sessions']} 个会话 × {s['turns']} 轮　知识库 {s['kb_chars']} 字符",
        "",
        "| 方案 | 轮次 | TTFT 均值 | prompt tokens 均值 | cached tokens 均值 | 命中率 | 每轮实际 prefill tokens |",
        "|---|---|---|---|---|---|---|",
        f"| A 无复用（每轮重拼历史、前缀带随机标记） | 全部 {s['stateless_all']['n']} 轮 | {s['stateless_all']['ttft_mean_s']*1000:.1f} ms | {s['stateless_all']['prompt_tokens_mean']:.0f} | {s['stateless_all']['cached_tokens_mean']:.0f} | {s['stateless_all']['hit_rate_mean']:.0%} | {s['stateless_all']['new_prefill_tokens_mean']:.0f} |",
        f"| B 会话复用 · 首轮（冷启动） | 第 1 轮 | {cw['ttft_mean_s']*1000:.1f} ms | {cw['prompt_tokens_mean']:.0f} | {cw['cached_tokens_mean']:.0f} | {cw['hit_rate_mean']:.0%} | {cw['new_prefill_tokens_mean']:.0f} |",
        f"| B 会话复用 · 后续轮次（热命中） | 第 2–{s['turns']} 轮 | {sw['ttft_mean_s']*1000:.1f} ms | {sw['prompt_tokens_mean']:.0f} | {sw['cached_tokens_mean']:.0f} | {sw['hit_rate_mean']:.0%} | {sw['new_prefill_tokens_mean']:.0f} |",
        "",
        f"**多轮会话复用后 TTFT 约为无复用方案的 1/{s['speedup_ttft_stateless_over_session_warm']}**（{st['ttft_mean_s']*1000:.1f} ms → {sw['ttft_mean_s']*1000:.1f} ms），每轮平均省去约 {s['prefill_tokens_saved_per_warm_turn']:.0f} 个 prompt tokens 的重复 prefill。",
        "",
        "> 说明：两种方案每轮发送的语义内容相同（同一 system + 知识库 + 累计历史 + 当前问题）；A 每轮在 system 里换随机标记模拟「前缀不稳定」，B 是真实多轮会话的历史追加。cached_tokens 来自 SGLang `--enable-cache-report`。",
        "",
        "## 逐轮明细",
        "",
        "| 方案 | 会话 | 轮次 | 问题 | TTFT(ms) | prompt | cached | 命中率 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for mode, label in (("stateless", "A 无复用"), ("session", "B 会话复用")):
        for r in recs[mode]:
            md.append(f"| {label} | sess{r['session']} | turn{r['turn']} | {r['question']} | {r['ttft_s']*1000:.1f} | {r['prompt_tokens']} | {r['cached_tokens']} | {r['hit_rate']:.0%} |")
    return "\n".join(md) + "\n"


def render_markdown(result: Dict[str, Any]) -> str:
    summary, records = result["summary"], result["records"]
    iso_s, sh_s = summary["isolated"], summary["shared"]
    sh_cold = records["shared"][0]
    md = [
        "# 前缀复用对比（SGLang prefix cache）",
        "",
        f"- 运行：{summary['run_id']}　模型：`{summary['model']}`　会话数：{summary['sessions']}　前缀长度：{summary['prefix_chars']} 字符",
        "",
        "| 方案 | TTFT 均值 | prompt tokens | cached tokens | 缓存命中率 |",
        "|---|---|---|---|---|",
        f"| A 独立前缀（isolated） | {iso_s['ttft_mean_s']*1000:.1f} ms | {iso_s['prompt_tokens_mean']:.0f} | {iso_s['cached_tokens_mean']:.0f} | {iso_s['hit_rate_mean']:.0%} |",
        f"| B 共享前缀 · 首个会话（冷启动） | {sh_s['cold_ttft_s']*1000:.1f} ms | {sh_cold['prompt_tokens']} | {sh_cold['cached_tokens']} | {sh_s['cold_hit_rate']:.0%} |",
        f"| B 共享前缀 · 后续会话（热命中） | {sh_s['warm_ttft_mean_s']*1000:.1f} ms | — | {sh_s['warm_cached_tokens_mean']:.0f} | {sh_s['warm_hit_rate_mean']:.0%} |",
        "",
        f"**共享前缀热命中后 TTFT 约为独立前缀的 1/{summary['speedup_ttft_isolated_over_shared_warm']}**（{iso_s['ttft_mean_s']*1000:.1f} ms → {sh_s['warm_ttft_mean_s']*1000:.1f} ms），每个会话省去约 {iso_s['prompt_tokens_mean']:.0f} prompt tokens 的重复 prefill。",
        "",
        "> 说明：TTFT 为流式首 token 到达耗时；cached_tokens 来自 SGLang `--enable-cache-report` 的 `usage.prompt_tokens_details.cached_tokens`。",
        "",
        "## 逐会话明细",
        "",
        "| 方案 | 会话 | 问题 | TTFT(ms) | prompt | cached | 命中率 |",
        "|---|---|---|---|---|---|---|",
    ]
    for mode, label in (("isolated", "A 独立"), ("shared", "B 共享")):
        for r in records[mode]:
            md.append(f"| {label} | sess{r['session']} | {r['question']} | {r['ttft_s']*1000:.1f} | {r['prompt_tokens']} | {r['cached_tokens']} | {r['hit_rate']:.0%} |")
    return "\n".join(md) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default=os.environ.get("SGLANG_BASE_URL", "http://127.0.0.1:30000/v1"))
    ap.add_argument("--model", default=os.environ.get("SGLANG_MODEL", "default"))
    ap.add_argument("--kb-dir", default=str(HERE / "kb"))
    ap.add_argument("--sessions", type=int, default=len(QUESTIONS))
    ap.add_argument("--repeat", type=int, default=1, help="知识库重复次数（放大前缀长度用）")
    ap.add_argument("--out-dir", default=str(HERE / "results"))
    ap.add_argument("--mode", choices=["prefix", "multiturn", "all"], default="prefix", help="prefix=多会话共享前缀对比；multiturn=多轮会话历史复用对比；all=都跑")
    ap.add_argument("--mt-sessions", type=int, default=3, help="多轮基准的会话数（每个会话独立脚本）")
    ap.add_argument("--mt-turns", type=int, default=4, help="多轮基准每个会话的轮数")
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.mode in ("prefix", "all"):
        print(f"前缀复用基准：{args.sessions} 个会话 × 2 种方案（{args.base_url}）")
        result = run_benchmark(args.base_url, args.model, args.kb_dir, args.sessions, args.repeat, progress=print)
        (out_dir / "prefix_bench.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        (out_dir / "prefix_bench.md").write_text(render_markdown(result), encoding="utf-8")
        print("\n===== 汇总（多会话共享前缀）=====")
        print(json.dumps(result["summary"], ensure_ascii=False, indent=2))
        print(f"\n已写入 {out_dir / 'prefix_bench.json'} 与 {out_dir / 'prefix_bench.md'}")

    if args.mode in ("multiturn", "all"):
        print(f"\n多轮会话复用基准：{args.mt_sessions} 个会话 × {args.mt_turns} 轮 × 2 种方案（{args.base_url}）")
        mt = run_multiturn_benchmark(args.base_url, args.model, args.kb_dir, args.mt_sessions, args.mt_turns, progress=print)
        (out_dir / "prefix_multiturn.json").write_text(json.dumps(mt, ensure_ascii=False, indent=2), encoding="utf-8")
        (out_dir / "prefix_multiturn.md").write_text(render_multiturn_markdown(mt), encoding="utf-8")
        print("\n===== 汇总（多轮会话复用）=====")
        print(json.dumps(mt["summary"], ensure_ascii=False, indent=2))
        print(f"\n已写入 {out_dir / 'prefix_multiturn.json'} 与 {out_dir / 'prefix_multiturn.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())