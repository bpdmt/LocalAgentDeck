#!/usr/bin/env python3
"""命令行演示：派发一个任务给 Agent，打印每一步的 thought / action / observation。"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from agent import LLMClient, Workspace, run_task  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default=os.environ.get("SGLANG_BASE_URL", "http://127.0.0.1:30000/v1"))
    ap.add_argument("--model", default=os.environ.get("SGLANG_MODEL", "default"))
    ap.add_argument("--workspace", default=os.environ.get("AGENT_WORKSPACE", str(HERE / "workspace")))
    ap.add_argument("--task", default="计算 17*23，把结果写入 answer.txt，然后读出来确认。")
    ap.add_argument("--max-steps", type=int, default=8)
    ap.add_argument("--max-tokens", type=int, default=512)
    ap.add_argument("--temperature", type=float, default=0.1)
    ap.add_argument("--json", action="store_true", help="输出完整 JSON 结果")
    args = ap.parse_args()

    client = LLMClient(args.base_url, args.model)
    health = client.health()
    if not health.get("ok"):
        print(f"[✗] 推理服务不可用: {health}", file=sys.stderr)
        return 2

    ws = Workspace(args.workspace)

    def show(evt):
        t = evt["type"]
        if t == "action":
            print(f"\n── step {evt['step']}  (model {evt['elapsed']}s, {evt['usage'].get('total_tokens', '?')} tok)")
            if evt["thought"]:
                print(f"   thought : {evt['thought']}")
            print(f"   action  : {evt['action']}  args={json.dumps(evt['args'], ensure_ascii=False)[:200]}")
        elif t == "observation":
            body = evt["content"].replace("\n", "\n              ")
            print(f"   observe : {body[:600]}")
        elif t == "parse_error":
            print(f"\n── step {evt['step']}  [格式错误] raw={evt['raw'][:300]!r}")
        elif t == "final":
            print(f"\n══ 结束 status={evt['status']}  answer={evt['answer']!r}")
            print(f"   tokens={evt['usage_total']}  llm_calls={evt['llm_calls']}")

    t0 = time.time()
    res = run_task(
        args.task,
        client,
        ws,
        max_steps=args.max_steps,
        max_tokens=args.max_tokens,
        temperature=args.temperature,
        on_event=show,
    )
    print(f"\n总耗时 {time.time() - t0:.1f}s")
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["status"] == "done" else 1


if __name__ == "__main__":
    raise SystemExit(main())