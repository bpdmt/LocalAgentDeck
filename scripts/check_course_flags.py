#!/usr/bin/env python3
"""核对课程文档里的 launch_server 命令参数是否仍被当前安装的 SGLang 接受（方向二 issue 取证小工具）。

用法：
    python scripts/check_course_flags.py <zero-to-sglang 仓库目录>
输出：每个文档行号对应的未知参数；退出码 0 表示全部合法，1 表示存在不被接受的参数。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path


def sglang_known_flags() -> set[str]:
    import sglang  # noqa: F401
    sys.argv = ["check"]  # add_cli_args 不读 sys.argv，但避免意外
    try:
        from sglang.srt.server_args import ServerArgs
    except Exception as e:  # noqa: BLE001
        print(f"[!] 无法导入 ServerArgs：{e}")
        return set()
    parser = argparse.ArgumentParser(add_help=False)
    ServerArgs.add_cli_args(parser)
    flags: set[str] = set()
    for action in parser._actions:
        flags.update(action.option_strings)
    # SGLang 1.0 的 REMOVED_FLAGS 也会注册（只为了报错提示），从合法集合里剔除
    try:
        from sglang.srt.server_args import REMOVED_FLAGS
        flags -= set(REMOVED_FLAGS)
    except Exception:  # noqa: BLE001
        pass
    return flags


def extract_commands(text: str) -> list[tuple[int, str]]:
    """抽出包含 sglang.launch_server / sglang.serve 的命令（含反斜杠续行）。"""
    lines = text.splitlines()
    out: list[tuple[int, str]] = []
    for i, line in enumerate(lines):
        if "sglang.launch_server" not in line and "sglang.serve" not in line:
            continue
        if not re.search(r"(python3?|uv run|sglang)\s", line) and "m sglang" not in line:
            continue
        cmd = [line.strip()]
        j = i
        while cmd[-1].endswith("\\") and j + 1 < len(lines):
            j += 1
            cmd.append(lines[j].strip())
        out.append((i + 1, " ".join(cmd)))
    return out


def flags_in(cmd: str) -> list[str]:
    # 粗略去除引号内内容
    cmd = re.sub(r"\"[^\"]*\"|'[^']*'", " ", cmd)
    return re.findall(r"(?<![\w-])--[a-zA-Z][a-zA-Z0-9-]*", cmd)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("repo", help="zero-to-sglang 仓库目录")
    args = ap.parse_args()
    repo = Path(args.repo)
    known = sglang_known_flags()
    if not known:
        print("未取到 SGLang 参数表，退出")
        return 2
    print(f"当前 SGLang 合法参数数：{len(known)}")
    problems = 0
    checked = 0
    for p in sorted(repo.rglob("*")):
        if p.suffix.lower() not in (".md", ".ipynb"):
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for lineno, cmd in extract_commands(text):
            checked += 1
            bad = sorted({f for f in flags_in(cmd) if f not in known})
            if bad:
                problems += 1
                print(f"[?] {p.relative_to(repo)}:{lineno} 未知参数 {bad}")
                print(f"    {cmd[:220]}")
    print(f"共检查 {checked} 条启动命令，发现 {problems} 条含当前 SGLang 不接受的参数。")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())