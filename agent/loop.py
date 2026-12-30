"""Agent 主循环：System Prompt → 模型输出 JSON → 本地工具 → Observation → 直到 final_answer。"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .client import LLMClient
from .kb import KnowledgeBase
from .tools import ALLOWED_ACTIONS, ToolError, Workspace, dispatch

SYSTEM_PROMPT = """你是 LocalAgent Deck 的调度 Agent，通过调用本地工具完成用户任务。

输出格式：每轮只输出一个 JSON 对象（不要 markdown 代码块、不要解释、不要多余文字），字段：
- "thought": 你的简短思考
- "action": 工具名，取值之一：list_dir / read_file / write_file / append_file / calc / run_python / final_answer
- "args": 工具参数对象

工具与参数（尖括号是占位符，要换成当前任务真正需要的内容，不要照抄）：
- list_dir    {"path":"."}                                列出目录
- read_file   {"path":"<相对路径>"}                       读取文件
- write_file  {"path":"<相对路径>","content":"<内容>"}    写入文件
- append_file {"path":"<相对路径>","content":"<内容>"}    追加内容
- calc        {"expr":"<数学表达式>"}                     计算数学表达式
- run_python  {"code":"<python代码>"}                     在 workspace 内执行 python
- search_kb   {"query":"<检索关键词>","top_k":3}         检索本地知识库（值班手册、规范、案例等），返回最相关片段
- final_answer {"answer":"<给用户的最终答复>"}            任务完成时使用

工作方式：
1. 先理解用户任务，选第一个应该执行的工具，输出 JSON。
2. 工具执行结果会作为 Observation 返回，再决定下一步。
3. 涉及手册、规范、流程、案例的问题：先 search_kb 查知识库（query 写具体主题词，例如「发布前检查清单 灰度比例 回滚流程」，不要只写文档标题），top_k 取 4；拿到检索结果后，直接把手册里的步骤整理成 final_answer 回答，不要凭空编造。这类问题只需回答建议，不要调用 run_python / write_file / append_file 去模拟执行系统命令或记录操作。
4. 信息足够时用 final_answer 结束，answer 用用户的语言简洁回答。
5. 所有文件路径都用相对路径，位于当前 workspace 内。"""


def extract_json_objects(text: str) -> List[Dict[str, Any]]:
    """从任意文本里按出现顺序抽出能解析的 JSON 对象（容忍前后解释文字、代码块）。"""
    objs: List[Dict[str, Any]] = []
    dec = json.JSONDecoder()
    i = 0
    n = len(text)
    while i < n:
        j = text.find("{", i)
        if j < 0:
            break
        try:
            obj, end = dec.raw_decode(text[j:])
        except Exception:  # noqa: BLE001
            i = j + 1
            continue
        if isinstance(obj, dict):
            objs.append(obj)
        i = j + end
    return objs


def parse_action(text: str) -> Optional[Dict[str, Any]]:
    """从模型输出中找出第一个带合法 action 的 JSON 对象。"""
    for obj in extract_json_objects(text):
        act = obj.get("action") or obj.get("tool") or obj.get("name")
        if isinstance(act, str) and act in ALLOWED_ACTIONS:
            args = obj.get("args") or obj.get("arguments") or {}
            if isinstance(args, str):  # 模型偶尔把 args 写成 JSON 字符串
                try:
                    args = json.loads(args)
                except Exception:  # noqa: BLE001
                    args = {}
            if not isinstance(args, dict):
                args = {}
            return {"thought": str(obj.get("thought", "")), "action": act, "args": args}
    return None


def run_task(
    instruction: str,
    client: LLMClient,
    ws: Workspace,
    max_steps: Optional[int] = None,
    max_tokens: Optional[int] = None,
    temperature: float = 0.1,
    on_event: Callable[[Dict[str, Any]], None] | None = None,
) -> Dict[str, Any]:
    """执行一个任务，返回包含 events / answer / usage / 计时 的结果字典。"""
    if max_steps is None:
        max_steps = int(os.environ.get("AGENT_MAX_STEPS", "8"))
    if max_tokens is None:
        max_tokens = int(os.environ.get("AGENT_MAX_TOKENS", "512"))
    kb_dir = os.environ.get("AGENT_KB_DIR", str(Path(__file__).resolve().parent.parent / "kb"))
    if getattr(ws, "kb", None) is None and Path(kb_dir).is_dir():
        ws.kb = KnowledgeBase(kb_dir)

    events: List[Dict[str, Any]] = []
    usage_total = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    t_start = time.time()

    def emit(evt: Dict[str, Any]) -> None:
        evt.setdefault("ts", round(time.time() - t_start, 3))
        events.append(evt)
        if on_event:
            on_event(evt)

    messages: List[Dict[str, str]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"任务：{instruction}"},
    ]
    answer = ""
    status = "max_steps"
    llm_calls = 0

    for step in range(1, max_steps + 1):
        content, usage, elapsed = client.chat(messages, max_tokens=max_tokens, temperature=temperature)
        llm_calls += 1
        for k in usage_total:
            usage_total[k] += int(usage.get(k, 0) or 0)
        parsed = parse_action(content)
        if parsed is None:
            emit({"type": "parse_error", "step": step, "raw": content[:500], "elapsed": round(elapsed, 3)})
            messages.append({"role": "user", "content": "Observation: 你的上一条输出不是合法 JSON。请只输出一个包含 action 字段的 JSON 对象。"})
            continue

        emit({
            "type": "action",
            "step": step,
            "thought": parsed["thought"],
            "action": parsed["action"],
            "args": _clip_args(parsed["args"]),
            "elapsed": round(elapsed, 3),
            "usage": usage,
        })

        if parsed["action"] == "final_answer":
            answer = str(parsed["args"].get("answer", "")).strip()
            status = "done"
            break

        try:
            obs = dispatch(parsed["action"], parsed["args"], ws)
            ok = True
        except ToolError as e:
            obs, ok = f"[ToolError] {e}", False
        except Exception as e:  # noqa: BLE001
            obs, ok = f"[ToolError] {type(e).__name__}: {e}", False
        emit({"type": "observation", "step": step, "ok": ok, "content": obs[:2000]})

        messages.append({"role": "assistant", "content": content})
        messages.append({"role": "user", "content": f"Observation: {obs[:1500]}\n请输出下一步 JSON（只输出一个 JSON 对象）。"})

    emit({"type": "final", "status": status, "answer": answer, "usage_total": usage_total, "llm_calls": llm_calls})
    return {
        "instruction": instruction,
        "status": status,
        "answer": answer,
        "events": events,
        "usage": usage_total,
        "llm_calls": llm_calls,
        "elapsed_total": round(time.time() - t_start, 3),
    }


def _clip_args(args: Dict[str, Any], limit: int = 600) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k, v in args.items():
        s = str(v)
        out[k] = s if len(s) <= limit else s[:limit] + f"...[{len(s)} chars]"
    return out