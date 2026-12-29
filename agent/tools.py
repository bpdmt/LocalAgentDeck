"""本地工具集：全部在 workspace 目录内运行，不依赖任何外部网络/API（比赛离线评测要求）。"""
from __future__ import annotations

import ast
import math
import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any, Dict


class ToolError(Exception):
    pass


class Workspace:
    """把工具的文件读写限制在 root 目录内，防止路径穿越。"""

    def __init__(self, root: str | os.PathLike):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def resolve(self, rel: str) -> Path:
        if rel is None or str(rel).strip() == "":
            rel = "."
        p = (self.root / str(rel)).resolve()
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


_SAFE_FUNCS = {k: getattr(math, k) for k in ("sqrt", "sin", "cos", "tan", "log", "log10", "exp", "floor", "ceil", "factorial")}
_SAFE_FUNCS.update({"abs": abs, "round": round, "min": min, "max": max, "pow": pow})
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
    r"|(^|\n)\s*(import|from)\s+(os|subprocess|shutil|socket|ctypes|pty|signal)\b",
)


def _run_python(ws: Workspace, args: Dict[str, Any]) -> str:
    code = str(args.get("code", ""))
    if not code.strip():
        raise ToolError("run_python 需要 code")
    # 安全护栏：只允许纯计算/数据处理，模型不得借 run_python 执行系统命令（曾出现 sudo systemctl reboot 之类的越权尝试）
    if _DANGEROUS_CODE_RE.search(code):
        raise ToolError("run_python 仅用于纯计算/数据处理，禁止导入 os/subprocess 等模块或执行系统命令；如需给出操作建议，请直接依据知识库用 final_answer 回答。")
    timeout = int(args.get("timeout", 20))
    timeout = max(1, min(timeout, 30))
    tmp = ws.root / ".tool_tmp.py"
    tmp.write_text(textwrap.dedent(code), encoding="utf-8")
    try:
        proc = subprocess.run(
            [sys.executable, str(tmp)],
            cwd=str(ws.root),
            capture_output=True,
            text=True,
            timeout=timeout,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        out = (proc.stdout or "") + (("\n[stderr]\n" + proc.stderr) if proc.stderr else "")
        out = out.strip() or f"(退出码 {proc.returncode}，无输出)"
        return out[:3000]
    except subprocess.TimeoutExpired:
        return f"[超时] 超过 {timeout}s 被终止"
    finally:
        try:
            tmp.unlink()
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