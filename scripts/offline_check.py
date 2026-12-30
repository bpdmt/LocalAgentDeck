#!/usr/bin/env python3
"""离线自检：证明 LocalAgent Deck 不依赖任何外网资源。

用法：
    python scripts/offline_check.py            # 仅静态扫描（无需服务）
    python scripts/offline_check.py --live     # 静态扫描 + 运行时检查（要求控制台已启动）

检查项：
  1. 源码 / 页面 / 启动脚本里出现的所有 http(s) URL，主机名必须是本机（127.0.0.1 / localhost / 0.0.0.0 / ::1）；
     唯一豁免 scripts/bootstrap_contest.sh（赛前克隆引导脚本，默认 REPO_URL 为远端仓库地址）
  2. web/index.html 不引用任何外部 <script src> / <link href> / @import / <img src> 资源
  3. 知识库目录存在且非空、页面文件存在
  4. --live：/api/health 推理服务在线、/api/config 的 base_url 指向本机、/api/stats 指标可读
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
LOCAL_HOSTS = {"127.0.0.1", "localhost", "0.0.0.0", "::1"}
URL_RE = re.compile(r"https?://[^\s\"'<>)\]}`]+")
EXTERNAL_REF_RE = re.compile(r"""(?:src|href)\s*=\s*["']\s*(?:https?:)?//|@import\s+(?:url\()?["']?https?://""", re.I)

SCAN_SUFFIXES = {".py", ".html", ".sh", ".js", ".css"}
SKIP_DIRS = {".git", "__pycache__", "logs", "workspace", "results", "tests", "venv", ".venv", "node_modules"}
# 精准豁免：赛前引导脚本 bootstrap_contest.sh 的唯一职责就是「仓库缺失时从远端克隆」，
# 其中的默认 REPO_URL 必须写成 GitHub 地址；仅豁免该文件，不放宽全局外网 URL 检查。
SKIP_FILES = {"scripts/bootstrap_contest.sh"}


def iter_scan_files():
    for p in sorted(ROOT.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in SCAN_SUFFIXES:
            continue
        rel = p.relative_to(ROOT)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if rel.as_posix() in SKIP_FILES:
            continue
        yield p


def is_local_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in LOCAL_HOSTS


def check_static() -> list[str]:
    errors: list[str] = []
    for p in iter_scan_files():
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in URL_RE.finditer(text):
            url = m.group(0).rstrip(".,;:")
            if not is_local_url(url):
                line = text[: m.start()].count("\n") + 1
                errors.append(f"外网 URL：{p.relative_to(ROOT)}:{line} -> {url}")
        if p.name == "index.html":
            for m in EXTERNAL_REF_RE.finditer(text):
                line = text[: m.start()].count("\n") + 1
                errors.append(f"页面引用了外部资源：{p.relative_to(ROOT)}:{line} -> {m.group(0)}")
            if re.search(r"<script[^>]+\bsrc\s*=", text, re.I):
                errors.append(f"页面存在外部 <script src>：{p.relative_to(ROOT)}")
            if re.search(r"<link[^>]+rel\s*=\s*[\"']stylesheet", text, re.I):
                errors.append(f"页面存在外部样式表 <link rel=stylesheet>：{p.relative_to(ROOT)}")
    # 静态文件完整性
    for rel in ("web/index.html", "agent/loop.py", "agent/tools.py", "agent/kb.py", "server.py", "start.sh"):
        if not (ROOT / rel).is_file():
            errors.append(f"缺少文件：{rel}")
    kb_dir = ROOT / "kb"
    if not kb_dir.is_dir() or not any(kb_dir.glob("*.md")):
        errors.append("知识库 kb/ 为空")
    return errors


def check_live(web_port: int, sglang_port: int) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    infos: list[str] = []

    def get(url: str) -> dict:
        with urllib.request.urlopen(url, timeout=5) as r:
            return json.loads(r.read().decode("utf-8"))

    base = f"http://127.0.0.1:{web_port}"
    try:
        cfg = get(base + "/api/config")
    except Exception as e:  # noqa: BLE001
        return [f"控制台不可达 {base}/api/config：{e}"], infos
    infos.append(f"config: model={cfg.get('model')} base_url={cfg.get('base_url')} max_concurrent={cfg.get('max_concurrent')}")
    if not is_local_url(str(cfg.get("base_url", ""))):
        errors.append(f"推理服务 base_url 非本机：{cfg.get('base_url')}")
    if f":{sglang_port}" not in str(cfg.get("base_url", "")):
        errors.append(f"推理服务 base_url 端口不是期望的 {sglang_port}：{cfg.get('base_url')}")

    try:
        h = get(base + "/api/health")
    except Exception as e:  # noqa: BLE001
        errors.append(f"/api/health 请求失败：{e}")
    else:
        if not (h.get("llm") or {}).get("ok"):
            errors.append(f"推理服务 /health 非 200：{h.get('llm')}")
        else:
            infos.append("inference: /health 200（本机 SGLang 在线）")

    try:
        s = get(base + "/api/stats")
    except Exception as e:  # noqa: BLE001
        errors.append(f"/api/stats 请求失败：{e}")
    else:
        infos.append(f"stats: queue={s.get('queue')} metrics={'on' if s.get('metrics') else 'off'}")
        if not s.get("metrics"):
            errors.append("/api/stats 无 metrics（SGLang 未开 --enable-metrics 或不可达）")
    return errors, infos


def main() -> int:
    ap = argparse.ArgumentParser(description="LocalAgent Deck 离线自检")
    ap.add_argument("--live", action="store_true", help="同时检查已启动的控制台与推理服务")
    ap.add_argument("--web-port", type=int, default=8080)
    ap.add_argument("--sglang-port", type=int, default=30000)
    args = ap.parse_args()

    print(f"[*] 静态扫描目录：{ROOT}")
    errors = check_static()
    files = list(iter_scan_files())
    print(f"[*] 已扫描 {len(files)} 个源码/页面/脚本文件（允许的本机主机：{sorted(LOCAL_HOSTS)}）")
    if args.live:
        e2, infos = check_live(args.web_port, args.sglang_port)
        for i in infos:
            print(f"    [live] {i}")
        errors += e2

    if errors:
        print(f"[FAIL] 离线自检发现 {len(errors)} 个问题：")
        for e in errors:
            print("  -", e)
        return 1
    print("[PASS] 离线自检通过：无外网依赖，全部推理与资源均在本地。")
    return 0


if __name__ == "__main__":
    sys.exit(main())