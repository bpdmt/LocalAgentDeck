"""Agent 主循环测试：JSON 解析、动作解析、run_task 事件流（用 FakeClient 不依赖推理服务）。"""
from __future__ import annotations

import json

from agent.loop import extract_json_objects, parse_action, run_task


class FakeClient:
    """按脚本依次返回模型输出，并记录收到的 messages 快照。"""

    def __init__(self, replies, usage=None):
        self.replies = list(replies)
        self.usage = usage or {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
        self.calls = []
        self.seen_messages = []

    def chat(self, messages, max_tokens=512, temperature=0.1):
        self.calls.append(1)
        self.seen_messages.append([dict(m) for m in messages])
        if not self.replies:
            return '{"thought":"end","action":"final_answer","args":{"answer":"ok"}}', self.usage, 0.01
        return self.replies.pop(0), self.usage, 0.01


# ---------------- extract_json_objects ----------------
def test_extract_plain_json():
    objs = extract_json_objects('{"thought":"t","action":"final_answer","args":{"answer":"x"}}')
    assert len(objs) == 1 and objs[0]["action"] == "final_answer"


def test_extract_json_with_surrounding_text_and_fence():
    text = '好的，我来处理：\n```json\n{"thought":"查手册","action":"search_kb","args":{"query":"ALM-2003"}}\n```\n以上。'
    objs = extract_json_objects(text)
    assert len(objs) == 1
    assert objs[0]["action"] == "search_kb"


def test_extract_multiple_objects_in_order():
    text = '先 {"a":1} 再 {"b":2}'
    assert [o for o in extract_json_objects(text)] == [{"a": 1}, {"b": 2}]


def test_extract_tolerates_broken_json():
    objs = extract_json_objects('{坏掉的 {还有 {"action":"calc","args":{"expr":"1+1"}}}')
    assert any(o.get("action") == "calc" for o in objs)


# ---------------- parse_action ----------------
def test_parse_action_basic():
    p = parse_action('{"thought":"算一下","action":"calc","args":{"expr":"17*23"}}')
    assert p == {"thought": "算一下", "action": "calc", "args": {"expr": "17*23"}}


def test_parse_action_aliases_tool_and_arguments():
    p = parse_action('{"tool":"write_file","arguments":{"path":"a.txt","content":"hi"}}')
    assert p["action"] == "write_file" and p["args"]["path"] == "a.txt"


def test_parse_action_args_as_json_string():
    p = parse_action('{"action":"read_file","args":"{\\"path\\": \\"x.txt\\"}"}')
    assert p["args"] == {"path": "x.txt"}


def test_parse_action_args_not_dict_falls_back_to_empty():
    p = parse_action('{"action":"list_dir","args":["."]}')
    assert p["args"] == {}


def test_parse_action_unknown_action_returns_none():
    assert parse_action('{"action":"rm_rf","args":{}}') is None
    assert parse_action("不是 JSON") is None


# ---------------- run_task ----------------
def test_run_task_tool_then_final_answer(ws, kb_ws):
    client = FakeClient([
        '{"thought":"查手册","action":"search_kb","args":{"query":"ALM-2003 显存不足"}}',
        '{"thought":"整理答案","action":"final_answer","args":{"answer":"下调 mem-fraction-static 0.1"}}',
    ])
    res = run_task("ALM-2003 怎么处理", client, kb_ws, max_steps=4)
    assert res["status"] == "done"
    assert res["answer"] == "下调 mem-fraction-static 0.1"
    assert res["llm_calls"] == 2
    assert res["usage"]["total_tokens"] == 30
    types = [e["type"] for e in res["events"]]
    assert types == ["action", "observation", "action", "final"]
    obs = res["events"][1]
    assert obs["ok"] is True and "01-告警处理手册.md" in obs["content"]
    # 第二次调用时 messages 里应带上了上一步的 Observation
    second_msgs = client.seen_messages[1]
    assert any(m["role"] == "user" and "Observation:" in m["content"] for m in second_msgs)


def test_run_task_parse_error_then_recovers(ws):
    client = FakeClient([
        "这不是 JSON",
        '{"thought":"直接答","action":"final_answer","args":{"answer":"好了"}}',
    ])
    res = run_task("say hi", client, ws, max_steps=4)
    assert res["status"] == "done"
    assert [e["type"] for e in res["events"]] == ["parse_error", "action", "final"]
    # parse_error 之后应给模型追加纠正提示
    msgs = client.seen_messages[1]
    assert "不是合法 JSON" in msgs[-1]["content"]


def test_run_task_tool_error_becomes_observation_not_crash(ws):
    client = FakeClient([
        '{"thought":"越界写文件","action":"write_file","args":{"path":"../escape.txt","content":"x"}}',
        '{"thought":"换个工具","action":"final_answer","args":{"answer":"被拦下了"}}',
    ])
    res = run_task("写个文件", client, ws, max_steps=4)
    assert res["status"] == "done"
    obs = [e for e in res["events"] if e["type"] == "observation"][0]
    assert obs["ok"] is False and obs["content"].startswith("[ToolError]")
    # 越界文件不应被写出
    assert not (ws.root.parent / "escape.txt").exists()


def test_run_task_max_steps_without_final(ws):
    client = FakeClient(['{"thought":"一直算","action":"calc","args":{"expr":"1+1"}}'] * 3)
    res = run_task("循环任务", client, ws, max_steps=3)
    assert res["status"] == "max_steps"
    assert res["answer"] == ""
    assert res["llm_calls"] == 3
    assert res["events"][-1]["type"] == "final"


def test_run_task_on_event_callback_gets_all_events(ws):
    seen = []
    client = FakeClient(['{"thought":"答","action":"final_answer","args":{"answer":"ok"}}'])
    run_task("q", client, ws, max_steps=2, on_event=seen.append)
    assert seen and [e["type"] for e in seen] == ["action", "final"]
    assert all("ts" in e for e in seen)