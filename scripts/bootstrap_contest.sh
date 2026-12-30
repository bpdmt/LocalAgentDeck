#!/usr/bin/env bash
# LocalAgentDeck 开赛日独立引导脚本（官方 Linux 实例用）
# 作用：可单独复制/放到实例里执行；若当前目录不是仓库，自动克隆仓库，再执行 deploy_contest.sh
#
# 用法：
#   bash bootstrap_contest.sh [check|start|status|stop]
#   REPO_URL=https://github.com/bpdmt/LocalAgentDeck.git REPO_DIR=/root/LocalAgentDeck \
#     bash bootstrap_contest.sh start
#
# 环境变量：
#   REPO_URL     仓库地址（默认 https://github.com/bpdmt/LocalAgentDeck.git；私有仓库需带令牌）
#   REPO_DIR     克隆目标目录（默认 $HOME/LocalAgentDeck；若本脚本已在仓库内则默认当前仓库）
#   UPDATE_REPO  1=仓库已存在时先 git pull --ff-only（默认 0，避免覆盖赛期本地改动）
set -euo pipefail

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SELF_ROOT="$(cd "$SELF_DIR/.." && pwd)"

REPO_URL="${REPO_URL:-https://github.com/bpdmt/LocalAgentDeck.git}"
UPDATE_REPO="${UPDATE_REPO:-0}"

if [ -f "$SELF_ROOT/server.py" ] && [ -f "$SELF_ROOT/scripts/deploy_contest.sh" ]; then
  # 脚本本身就在仓库里：直接使用当前仓库
  REPO_DIR="${REPO_DIR:-$SELF_ROOT}"
else
  REPO_DIR="${REPO_DIR:-$HOME/LocalAgentDeck}"
fi

if [ ! -f "$REPO_DIR/scripts/deploy_contest.sh" ]; then
  command -v git >/dev/null 2>&1 || { echo "[✗] 未找到 git，无法自动克隆仓库"; exit 1; }
  # 安全约束：绝不递归删除已有目录；只允许克隆到不存在或空目录
  if [ -e "$REPO_DIR" ]; then
    if [ -d "$REPO_DIR" ] && [ -z "$(ls -A "$REPO_DIR" 2>/dev/null)" ]; then
      rmdir "$REPO_DIR"
    else
      echo "[✗] 目标目录已存在且非空，但不像 LocalAgentDeck 仓库：$REPO_DIR"
      echo "    请换一个 REPO_DIR（不存在或空目录），或手动 clone 后重试；脚本不会删除已有目录。"
      exit 1
    fi
  fi
  echo "[*] 未检测到 LocalAgentDeck 仓库，自动克隆：$REPO_URL"
  echo "[*] 目标目录：$REPO_DIR"
  mkdir -p "$(dirname "$REPO_DIR")"
  TMP_CLONE="$(mktemp -d "$(dirname "$REPO_DIR")/.lad_clone.XXXXXX")"
  cleanup_clone() { [ -n "${TMP_CLONE:-}" ] && [ -d "$TMP_CLONE" ] && rm -rf "$TMP_CLONE"; }
  trap cleanup_clone EXIT
  if ! git clone --depth 1 "$REPO_URL" "$TMP_CLONE"; then
    echo "[✗] 克隆仓库失败：若仓库为私有，请设置 REPO_URL 为带访问令牌的地址，或手动 clone 后重试"
    exit 1
  fi
  if [ ! -f "$TMP_CLONE/scripts/deploy_contest.sh" ]; then
    echo "[✗] 克隆完成但未找到 scripts/deploy_contest.sh：$TMP_CLONE"
    exit 1
  fi
  mv "$TMP_CLONE" "$REPO_DIR"
  TMP_CLONE=""
  trap - EXIT
else
  echo "[=] 使用已有仓库：$REPO_DIR"
  if [ "$UPDATE_REPO" = "1" ] && [ -d "$REPO_DIR/.git" ]; then
    echo "[*] UPDATE_REPO=1，尝试 git pull --ff-only"
    git -C "$REPO_DIR" pull --ff-only || echo "[!] git pull 失败，继续使用当前工作区"
  fi
fi

exec bash "$REPO_DIR/scripts/deploy_contest.sh" "${1:-start}"