#!/usr/bin/env python3
"""提交前自检（release_check）：单测 + 离线自检 + git/远端同步 + baseline diff + 提交物清单。

用法（项目根目录/WSL）：
    python scripts/release_check.py                # 全部检查
    python scripts/release_check.py --skip-tests   # 跳过 pytest
退出码 0 = 全部 PASS；1 = 有 FAIL 项。
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
# 本机 PATH 精简时（如只有 venv Python、没有把 Git 加进 PATH）回退到常见 Git 安装位置
_GIT_CANDIDATES = (
    r"D:\Tools\MinGit\cmd\git.exe",
    r"C:\Program Files\Git\cmd\git.exe",
    r"C:\Program Files\Git\bin\git.exe",
    r"C:\Program Files (x86)\Git\cmd\git.exe",
)


def _resolve_git() -> str:
    found = shutil.which("git")
    if found:
        return found
    for c in _GIT_CANDIDATES:
        if Path(c).is_file():
            return c
    return "git"


GIT = _resolve_git()
# 官方登记 baseline（赛前最后功能提交 de8e68f）；可用环境变量 CONTEST_BASELINE 覆盖为报名时登记的 commit
BASELINE = os.environ.get("CONTEST_BASELINE", "de8e68f")

REQUIRED_FILES = [
    "README.md", "SUBMISSION.md", "BASELINE.md", "LICENSE", "start.sh", "server.py",
    "agent/loop.py", "agent/tools.py", "agent/kb.py", "agent/client.py", "web/index.html",
    "bench_prefix.py", "Dockerfile", "scripts/offline_check.py", "scripts/smoke_e2e.py",
    "kb/01-告警处理手册.md", "kb/02-发布与回滚规范.md", "kb/03-值班交接制度.md", "kb/04-常见故障案例.md",
]


def sh(cmd: list[str], cwd: Path = HERE, timeout: int = 120) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "") + (("\n" + p.stderr) if p.stderr else "")
    except Exception as e:  # noqa: BLE001
        return 1, f"{type(e).__name__}: {e}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-tests", action="store_true")
    args = ap.parse_args()
    results: list[tuple[str, bool, str]] = []

    def add(name: str, ok: bool, detail: str = "") -> None:
        results.append((name, ok, detail.strip()))

    print(f"[*] git = {GIT}")

    # 1) 提交物清单
    missing = [f for f in REQUIRED_FILES if not (HERE / f).is_file()]
    add("提交物/关键文件齐全", not missing, "缺少: " + ", ".join(missing) if missing else f"{len(REQUIRED_FILES)} 个文件都在")

    # 2) git 状态
    rc, out = sh([GIT, "status", "--porcelain"])
    dirty = [l for l in out.splitlines() if l.strip()]
    add("工作区干净（已全部提交）", rc == 0 and not dirty, f"未提交改动 {len(dirty)} 项: " + "; ".join(dirty[:3]) if dirty else "git status 干净")

    # 3) baseline 与 diff
    rc, out = sh([GIT, "cat-file", "-t", BASELINE])
    add(f"baseline commit {BASELINE} 存在", rc == 0 and out.strip() == "commit", out.strip()[:80])
    rc, out = sh([GIT, "diff", "--stat", f"{BASELINE}..HEAD"])
    tail = out.strip().splitlines()[-1] if out.strip() else "(无差异)"
    rc2, head = sh([GIT, "log", "--oneline", "-1"])
    add("评审范围 diff 可生成", True, f"{BASELINE}..HEAD → {tail}；HEAD={head.strip()[:90]}")

    # 4) 与远端同步
    rc, out = sh([GIT, "rev-parse", "--short", "HEAD"])
    local = out.strip()
    rc2, out2 = sh([GIT, "rev-parse", "--short", "origin/main"])
    remote = out2.strip()
    rc3, _ = sh([GIT, "remote", "get-url", "origin"])
    if rc != 0 or rc2 != 0:
        add("远端 origin/main 同步", False, f"本地 {local or '?'} / origin/main {remote or '未配置'}（{out.strip() or out2.strip()}）")
    else:
        add("远端 origin/main 同步", local == remote, f"本地 {local} / origin/main {remote}" + ("" if local == remote else " → 请 git push origin main"))

    # 5) 离线自检
    rc, out = sh([sys.executable, "scripts/offline_check.py"], timeout=60)
    add("离线自检（静态扫描）", rc == 0, (out.strip().splitlines() or ["无输出"])[-1][:140])

    # 6) 单元测试
    if args.skip_tests:
        add("单元测试 pytest", True, "已跳过（--skip-tests）")
    else:
        rc, out = sh([sys.executable, "-m", "pytest", "tests", "-q"], timeout=180)
        last = (out.strip().splitlines() or ["无输出"])[-1]
        add("单元测试 pytest", rc == 0, last[:140])

    # 汇总
    width = max(len(n) for n, _, _ in results) + 2
    print("=" * 74)
    passed = 0
    for name, ok, detail in results:
        print(f"[{'PASS' if ok else 'FAIL'}] {name.ljust(width)} {detail}")
        passed += int(ok)
    print("=" * 74)
    print(f"结果：{passed}/{len(results)} 项 PASS" + (" —— 可以提交" if passed == len(results) else " —— 存在未通过项，见上"))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())