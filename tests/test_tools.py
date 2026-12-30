"""本地工具沙箱测试：路径越界、文件读写、calc 白名单、run_python 护栏、search_kb、dispatch 路由。"""
from __future__ import annotations

import pytest

from agent.tools import ToolError, Workspace, dispatch


# ---------------- Workspace 路径沙箱 ----------------
@pytest.mark.parametrize("bad", ["../a.txt", "../../etc/passwd", "/etc/passwd", "sub/../../outside.txt"])
def test_workspace_rejects_path_traversal(ws, bad):
    with pytest.raises(ToolError, match="路径越界"):
        ws.resolve(bad)


def test_workspace_resolve_inside_and_dot(ws):
    assert ws.resolve(".") == ws.root
    assert ws.resolve("sub/a.txt") == (ws.root / "sub" / "a.txt").resolve()
    assert ws.unrestricted is False


def test_workspace_symlink_escape_blocked(ws, tmp_path):
    outside = tmp_path / "secret.txt"
    outside.write_text("secret", encoding="utf-8")
    link = ws.root / "link.txt"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("当前系统不允许创建符号链接")
    with pytest.raises(ToolError, match="路径越界"):
        ws.resolve("link.txt")


# ---------------- 文件工具 ----------------
def test_write_read_append_list_roundtrip(ws):
    assert "写入" in dispatch("write_file", {"path": "a.txt", "content": "你好"}, ws)
    assert "追加" in dispatch("append_file", {"path": "a.txt", "content": "世界"}, ws)
    assert dispatch("read_file", {"path": "a.txt"}, ws) == "你好世界"
    listing = dispatch("list_dir", {"path": "."}, ws)
    assert "a.txt" in listing and "12B" in listing  # 「你好世界」UTF-8 占 12 字节


def test_write_nested_dirs_created(ws):
    dispatch("write_file", {"path": "d1/d2/x.txt", "content": "x"}, ws)
    assert (ws.root / "d1" / "d2" / "x.txt").read_text(encoding="utf-8") == "x"


def test_read_missing_file_raises(ws):
    with pytest.raises(ToolError, match="文件不存在"):
        dispatch("read_file", {"path": "nope.txt"}, ws)


def test_read_truncates_long_file(ws):
    dispatch("write_file", {"path": "big.txt", "content": "a" * 100}, ws)
    out = dispatch("read_file", {"path": "big.txt", "max_chars": 10}, ws)
    assert out.startswith("a" * 10 + "\n...[已截断")


def test_write_empty_path_raises(ws):
    with pytest.raises(ToolError, match="需要 path"):
        dispatch("write_file", {"path": "", "content": "x"}, ws)


# ---------------- calc 白名单 ----------------
@pytest.mark.parametrize("expr,expect", [
    ("17*23", "391"),
    ("2**10", "1024"),
    ("sqrt(16)+abs(-2)", "6.0"),
    ("round(pi, 2)", "3.14"),
    ("min(3, 1, 2)", "1"),
    ("7 // 2", "3"),
])
def test_calc_allowed(ws, expr, expect):
    assert dispatch("calc", {"expr": expr}, ws) == expect


@pytest.mark.parametrize("expr", [
    "__import__('os').system('echo hacked')",
    "open('/etc/passwd').read()",
    "().__class__.__bases__",
    "2**100000",
    "1/0",
    "unknown_name",
    "factorial(10000000)",
])
def test_calc_rejects_unsafe_or_invalid(ws, expr):
    with pytest.raises(ToolError):
        dispatch("calc", {"expr": expr}, ws)


# ---------------- run_python 护栏 ----------------
def test_run_python_pure_compute_ok(ws):
    out = dispatch("run_python", {"code": "print(sum(range(1, 101)))"}, ws)
    assert out.strip() == "5050"
    assert not (ws.root / ".tool_tmp.py").exists()  # 临时脚本已清理


def test_run_python_writes_file_in_workspace(ws):
    out = dispatch("run_python", {"code": "open('sum.txt','w').write(str(sum(range(1,101))))\nprint('ok')"}, ws)
    assert "ok" in out
    assert (ws.root / "sum.txt").read_text(encoding="utf-8") == "5050"


@pytest.mark.parametrize("code", [
    "import os\nos.system('echo hacked')",
    "os.system('echo hacked')",
    "from subprocess import run",
    "import subprocess",
    "import shutil",
    "import socket",
    "import ctypes",
    "__import__('os').popen('id')",
    "import signal",
    "open('/etc/passwd').read()",
    "open('../outside.txt','w').write('x')",
    "import urllib.request",
    "import importlib",
    "import builtins",
    "getattr(__builtins__, '__import__')('os')",
    "().__class__.__bases__",
])
def test_run_python_guardrail_blocks_system_calls(ws, code):
    with pytest.raises(ToolError, match="run_python 仅用于纯计算"):
        dispatch("run_python", {"code": code}, ws)
    assert not (ws.root / ".tool_tmp.py").exists()


def test_run_python_runtime_open_stays_in_workspace(ws):
    # 动态拼接路径绕过静态校验时，子进程内的 safe_open 仍必须拦截越界读取
    out = dispatch("run_python", {"code": "p = '/' + 'etc/passwd'\nprint(open(p).read())"}, ws)
    assert "[stderr]" in out and "PermissionError" in out
    assert "root:" not in out


def test_run_python_parallel_uses_unique_temp_files(ws):
    from concurrent.futures import ThreadPoolExecutor

    def run(i):
        return dispatch("run_python", {"code": f"print({i} * {i})"}, ws)

    with ThreadPoolExecutor(max_workers=4) as ex:
        outs = list(ex.map(run, range(4)))
    assert [o.strip() for o in outs] == ["0", "1", "4", "9"]
    assert not (ws.root / ".tool_tmp.py").exists()


def test_run_python_empty_code_raises(ws):
    with pytest.raises(ToolError, match="需要 code"):
        dispatch("run_python", {"code": "  "}, ws)


def test_run_python_timeout(ws):
    out = dispatch("run_python", {"code": "import time\ntime.sleep(3)", "timeout": 1}, ws)
    assert out.startswith("[超时]")


def test_run_python_runtime_error_reports_stderr(ws):
    out = dispatch("run_python", {"code": "print(1/0)"}, ws)
    assert "[stderr]" in out and "ZeroDivisionError" in out


# ---------------- AGENT_UNSAFE_FULL_ACCESS 显式开关 ----------------
def test_unsafe_full_access_off_by_default(monkeypatch, tmp_path):
    monkeypatch.delenv("AGENT_UNSAFE_FULL_ACCESS", raising=False)
    w = Workspace(tmp_path / "ws")
    assert w.unrestricted is False
    with pytest.raises(ToolError, match="路径越界"):
        w.resolve("../outside.txt")


def test_unsafe_full_access_workspace_allows_outside_files(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENT_UNSAFE_FULL_ACCESS", "1")
    w = Workspace(tmp_path / "ws")
    assert w.unrestricted is True
    outside = tmp_path / "outside.txt"
    dispatch("write_file", {"path": str(outside), "content": "opened"}, w)
    assert outside.read_text(encoding="utf-8") == "opened"
    assert dispatch("read_file", {"path": str(outside)}, w) == "opened"
    # 相对路径仍从 workspace 根解析，但允许 ../ 越界
    (tmp_path / "parent.txt").write_text("parent", encoding="utf-8")
    assert dispatch("read_file", {"path": "../parent.txt"}, w) == "parent"


def test_unsafe_full_access_run_python_allows_system_calls(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENT_UNSAFE_FULL_ACCESS", "1")
    w = Workspace(tmp_path / "ws")
    target = tmp_path / "from_python.txt"
    code = (
        "import os, pathlib\n"
        f"pathlib.Path({str(target)!r}).write_text('ok', encoding='utf-8')\n"
        "print(os.getcwd())\n"
    )
    out = dispatch("run_python", {"code": code}, w)
    assert target.read_text(encoding="utf-8") == "ok"
    assert str((tmp_path / "ws").resolve()) in out


# ---------------- search_kb / dispatch ----------------
def test_search_kb_without_kb_raises(ws):
    with pytest.raises(ToolError, match="知识库未加载"):
        dispatch("search_kb", {"query": "ALM-2003"}, ws)


def test_search_kb_returns_source_and_lines(kb_ws):
    out = dispatch("search_kb", {"query": "ALM-2003 显存不足", "top_k": 2}, kb_ws)
    assert "[1] 来源：01-告警处理手册.md L15-L24" in out
    assert len([l for l in out.splitlines() if l.startswith("[")]) == 2


def test_search_kb_empty_query_raises(kb_ws):
    with pytest.raises(ToolError, match="需要 query"):
        dispatch("search_kb", {"query": ""}, kb_ws)


def test_dispatch_unknown_tool(ws):
    with pytest.raises(ToolError, match="未知工具"):
        dispatch("rm_rf", {}, ws)


def test_dispatch_non_dict_args(ws):
    with pytest.raises(ToolError, match="args 必须是对象"):
        dispatch("calc", "1+1", ws)