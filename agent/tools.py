"""本地工具集：全部在 workspace 目录内运行，不依赖任何外部网络/API（比赛离线评测要求）。"""
from __future__ import annotations

import ast
import math
import os
import re
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path
from typing import Any, Dict


class ToolError(Exception):
    pass


def unsafe_full_access_enabled() -> bool:
    """显式危险开关：默认关闭；仅当 AGENT_UNSAFE_FULL_ACCESS=1/true/yes/on 时完全放开工具权限。"""
    return os.environ.get("AGENT_UNSAFE_FULL_ACCESS", "").strip().lower() in {"1", "true", "yes", "on"}


class Workspace:
    """把工具的文件读写限制在 root 目录内，防止路径穿越；AGENT_UNSAFE_FULL_ACCESS=1 时不做目录限制。"""

    def __init__(self, root: str | os.PathLike, unrestricted: bool | None = None):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.unrestricted = unsafe_full_access_enabled() if unrestricted is None else bool(unrestricted)

    def resolve(self, rel: str) -> Path:
        if rel is None or str(rel).strip() == "":
            rel = "."
        raw = str(rel)
        if self.unrestricted:
            p = Path(raw).expanduser()
            if not p.is_absolute():
                p = self.root / p
            return p.resolve()
        p = (self.root / raw).resolve()
        try:
            p.relative_to(self.root)
        except ValueError:
            raise ToolError(f"路径越界: {rel}")
        return p


ALLOWED_ACTIONS = {"list_dir", "read_file", "write_file", "append_file", "run_python", "calc", "search_kb", "final_answer"}


def _list_dir(ws: Workspace, args: Dict[str, Any]) -> str:
    p = ws.resolve(args.get("path", "."))
    if not p.exists():
        raise ToolError(f"不存在: {args.get('path')}")
    if p.is_file():
        return f"{p.name}\t{p.stat().st_size}B"
    entries = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
    lines = []
    for e in entries[:200]:
        if e.is_dir():
            lines.append(f"[DIR]  {e.name}/")
        else:
            lines.append(f"       {e.name}\t{e.stat().st_size}B")
    return "\n".join(lines) if lines else "(空目录)"


def _read_file(ws: Workspace, args: Dict[str, Any]) -> str:
    rel = args.get("path", "")
    p = ws.resolve(rel)
    if not p.is_file():
        raise ToolError(f"文件不存在: {rel}")
    text = p.read_text(encoding="utf-8", errors="replace")
    limit = int(args.get("max_chars", 4000))
    if len(text) > limit:
        return text[:limit] + f"\n...[已截断，共 {len(text)} 字符]"
    return text if text else "(空文件)"


def _write_file(ws: Workspace, args: Dict[str, Any], append: bool = False) -> str:
    rel = args.get("path", "")
    content = args.get("content", "")
    if not rel:
        raise ToolError("write_file 需要 path")
    p = ws.resolve(rel)
    p.parent.mkdir(parents=True, exist_ok=True)
    mode = "a" if append else "w"
    with open(p, mode, encoding="utf-8") as f:
        f.write(str(content))
    return f"已{'追加' if append else '写入'} {rel}（{len(str(content))} 字符）"


def _safe_factorial(n: Any) -> int:
    if not isinstance(n, (int, float)) or int(n) != n or n < 0 or n > 1000:
        raise ToolError("factorial 参数必须在 0–1000 的整数范围内")
    return math.factorial(int(n))


_SAFE_FUNCS = {k: getattr(math, k) for k in ("sqrt", "sin", "cos", "tan", "log", "log10", "exp", "floor", "ceil")}
_SAFE_FUNCS.update({"factorial": _safe_factorial, "abs": abs, "round": round, "min": min, "max": max, "pow": pow})
_SAFE_CONSTS = {"pi": math.pi, "e": math.e}


def _safe_eval(node: ast.AST) -> Any:
    if isinstance(node, ast.Expression):
        return _safe_eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.Name) and node.id in _SAFE_CONSTS:
        return _SAFE_CONSTS[node.id]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        v = _safe_eval(node.operand)
        return +v if isinstance(node.op, ast.UAdd) else -v
    if isinstance(node, ast.BinOp):
        a, b = _safe_eval(node.left), _safe_eval(node.right)
        op = node.op
        if isinstance(op, ast.Add):
            return a + b
        if isinstance(op, ast.Sub):
            return a - b
        if isinstance(op, ast.Mult):
            return a * b
        if isinstance(op, (ast.Div, ast.FloorDiv)) and b != 0:
            return a / b if isinstance(op, ast.Div) else a // b
        if isinstance(op, ast.Mod) and b != 0:
            return a % b
        if isinstance(op, ast.Pow):
            if abs(b) > 1000:
                raise ToolError("指数过大")
            return a ** b
        raise ToolError("不支持的运算符")
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _SAFE_FUNCS:
        return _SAFE_FUNCS[node.func.id](*[_safe_eval(a) for a in node.args])
    raise ToolError("不支持的表达式")


def _calc(ws: Workspace, args: Dict[str, Any]) -> str:
    expr = str(args.get("expr", "")).strip()
    if not expr:
        raise ToolError("calc 需要 expr")
    try:
        tree = ast.parse(expr, mode="eval")
        return str(_safe_eval(tree))
    except ToolError:
        raise
    except Exception as e:  # noqa: BLE001
        raise ToolError(f"表达式解析失败: {e}")


_DANGEROUS_CODE_RE = re.compile(
    r"\b(os\.system|os\.popen|os\.exec\w*|os\.fork|os\.spawn\w*|os\.kill|os\.remove|os\.unlink|os\.rmdir|os\.removedirs"
    r"|os\.rename|os\.replace|os\.chmod|os\.chown|subprocess|shutil|ctypes|socket|pty|signal|sys\.exit|__import__)\b"
    r"|(^|\n)\s*(import|from)\s+(os|subprocess|shutil|socket|ctypes|pty|signal|importlib|pathlib|urllib|http|requests)\b",
)

# run_python 允许的纯计算/数据处理模块；其余 import 一律拒绝
_SAFE_MODULES = {
    "math", "time", "json", "re", "statistics", "itertools",
    "collections", "random", "datetime", "decimal", "fractions",
}
_BLOCKED_NAMES = {
    "__import__", "__builtins__", "eval", "exec", "compile", "globals", "locals", "vars",
    "getattr", "setattr", "delattr", "input", "breakpoint", "memoryview", "type", "object",
    "dir", "help", "exit", "quit", "builtins", "os", "sys", "subprocess", "shutil",
    "socket", "ctypes", "pty", "signal", "importlib", "pathlib", "urllib", "http", "requests",
}
_TOOL_GUARD_MSG = (
    "run_python 仅用于纯计算/数据处理，禁止导入 os/subprocess 等模块或执行系统命令；"
    "如需给出操作建议，请直接依据知识库用 final_answer 回答。"
)

_RUN_PYTHON_WRAPPER = r'''import builtins
import pathlib
import re

ROOT = pathlib.Path(__ROOT__).resolve()
_SAFE_MODULES = __SAFE_MODULES__
_REAL_IMPORT = builtins.__import__
_REAL_OPEN = builtins.open


def _safe_import(name, globals=None, locals=None, fromlist=(), level=0):
    top = str(name).split(".")[0]
    if level != 0 or top not in _SAFE_MODULES:
        raise ImportError("禁止导入模块: " + str(name))
    return _REAL_IMPORT(name, globals, locals, fromlist, level)


def _safe_open(file, mode="r", *args, **kwargs):
    if isinstance(file, int):
        raise PermissionError("禁止使用文件描述符打开文件")
    raw = str(file)
    p = pathlib.Path(file)
    if not p.is_absolute() and not raw.startswith(("/", "\\")) and not re.match(r"^[A-Za-z]:", raw):
        p = ROOT / p
    p = p.resolve()
    try:
        p.relative_to(ROOT)
    except ValueError:
        raise PermissionError("路径越界: 只允许读写 workspace 目录内文件")
    return _REAL_OPEN(p, mode, *args, **kwargs)


builtins.open = _safe_open
builtins.__import__ = _safe_import
exec(compile(__USER_CODE__, "<run_python>", "exec"), {"__name__": "__main__"})
'''


def _validate_python_code(code: str) -> None:
    """在运行前做 AST 白名单校验：挡住明显的越权导入/内省，减少对正则的依赖。"""
    try:
        tree = ast.parse(code, mode="exec")
    except SyntaxError as e:
        raise ToolError(f"run_python 语法错误: {e}")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] not in _SAFE_MODULES:
                    raise ToolError(f"{_TOOL_GUARD_MSG} 禁止导入模块: {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            if node.level != 0 or not node.module or node.module.split(".")[0] not in _SAFE_MODULES:
                raise ToolError(f"{_TOOL_GUARD_MSG} 禁止导入模块: {node.module or '.'}")
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__"):
                raise ToolError(f"{_TOOL_GUARD_MSG} 禁止访问双下划线属性: {node.attr}")
        elif isinstance(node, ast.Name):
            if node.id in _BLOCKED_NAMES or node.id.startswith("__"):
                raise ToolError(f"{_TOOL_GUARD_MSG} 禁止使用名称: {node.id}")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "open":
            if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                raw = node.args[0].value
                p = Path(raw)
                if p.is_absolute() or raw.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", raw) or ".." in p.parts:
                    raise ToolError(f"{_TOOL_GUARD_MSG} open 只允许 workspace 内相对路径: {raw}")


def _run_python_unrestricted(ws: Workspace, code: str, timeout: int) -> str:
    """AGENT_UNSAFE_FULL_ACCESS=1：跳过正则/AST/import/open 限制，直接执行任意 Python。"""
    tmp_path: str | None = None
    try:
        fd, tmp_path = tempfile.mkstemp(prefix="lad_run_", suffix=".py")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(textwrap.dedent(code))
        env = {
            **os.environ,
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        proc = subprocess.run(
            [sys.executable, tmp_path],
            cwd=str(ws.root),
            capture_output=True,
            timeout=timeout,
            env=env,
        )
        stdout = (proc.stdout or b"").decode("utf-8", errors="replace")
        stderr = (proc.stderr or b"").decode("utf-8", errors="replace")
        out = stdout + (("\n[stderr]\n" + stderr) if stderr else "")
        out = out.strip() or f"(退出码 {proc.returncode}，无输出)"
        return out[:3000]
    except subprocess.TimeoutExpired:
        return f"[超时] 超过 {timeout}s 被终止"
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _run_python(ws: Workspace, args: Dict[str, Any]) -> str:
    code = str(args.get("code", ""))
    if not code.strip():
        raise ToolError("run_python 需要 code")
    timeout = int(args.get("timeout", 20))
    timeout = max(1, min(timeout, 30))
    if getattr(ws, "unrestricted", False):
        return _run_python_unrestricted(ws, code, timeout)
    # 第一层：保留既有正则快速拦截（含明确错误文案）
    if _DANGEROUS_CODE_RE.search(code):
        raise ToolError(_TOOL_GUARD_MSG)
    # 第二层：AST 白名单；第三层：子进程内覆盖 open/__import__ 做 workspace 限制
    _validate_python_code(code)
    tmp_path: str | None = None
    try:
        fd, tmp_path = tempfile.mkstemp(prefix="lad_run_", suffix=".py")
        wrapper = (
            _RUN_PYTHON_WRAPPER
            .replace("__ROOT__", repr(str(ws.root)))
            .replace("__SAFE_MODULES__", repr(sorted(_SAFE_MODULES)))
            .replace("__USER_CODE__", repr(textwrap.dedent(code)))
        )
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(wrapper)
        env = {
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "HOME": str(ws.root),
            "PATH": os.environ.get("PATH", ""),
        }
        proc = subprocess.run(
            [sys.executable, "-I", tmp_path],
            cwd=str(ws.root),
            capture_output=True,
            timeout=timeout,
            env=env,
        )
        stdout = (proc.stdout or b"").decode("utf-8", errors="replace")
        stderr = (proc.stderr or b"").decode("utf-8", errors="replace")
        out = stdout + (("\n[stderr]\n" + stderr) if stderr else "")
        out = out.strip() or f"(退出码 {proc.returncode}，无输出)"
        return out[:3000]
    except subprocess.TimeoutExpired:
        return f"[超时] 超过 {timeout}s 被终止"
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _search_kb(ws: Workspace, args: Dict[str, Any]) -> str:
    kb = getattr(ws, "kb", None)
    if kb is None:
        raise ToolError("知识库未加载（kb 目录为空或未配置 AGENT_KB_DIR）")
    query = str(args.get("query", "")).strip()
    if not query:
        raise ToolError("search_kb 需要 query")
    top_k = int(args.get("top_k", 3))
    hits = kb.search(query, top_k=max(1, min(top_k, 5)))
    return kb.render(hits)


def dispatch(name: str, args: Dict[str, Any] | None, ws: Workspace) -> str:
    """执行工具并返回文本结果；出错时抛出 ToolError（由上层转成 Observation）。"""
    args = args or {}
    if not isinstance(args, dict):
        raise ToolError("args 必须是对象")
    if name == "list_dir":
        return _list_dir(ws, args)
    if name == "read_file":
        return _read_file(ws, args)
    if name == "write_file":
        return _write_file(ws, args, append=False)
    if name == "append_file":
        return _write_file(ws, args, append=True)
    if name == "calc":
        return _calc(ws, args)
    if name == "run_python":
        return _run_python(ws, args)
    if name == "search_kb":
        return _search_kb(ws, args)
    raise ToolError(f"未知工具: {name}")