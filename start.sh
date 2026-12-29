#!/usr/bin/env bash
# LocalAgent Deck 一键启动：SGLang 推理服务 + 本地 Agent 控制台
# 用法： bash start.sh            # 启动全部
#        NO_LLM=1 bash start.sh   # 推理服务已在别处启动，只起控制台
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE"

# ---------- 可调参数（均可用环境变量覆盖） ----------
SGLANG_PORT="${SGLANG_PORT:-30000}"
WEB_PORT="${WEB_PORT:-8080}"
MODEL_PATH="${SGLANG_MODEL_PATH:-/root/sglang-ht/models/Qwen3-1.7B}"
PY="${PYTHON_BIN:-}"
if [ -z "$PY" ]; then
  if [ -x /root/sglang-ht/venv/bin/python ]; then PY=/root/sglang-ht/venv/bin/python; else PY=python3; fi
fi
WAIT_LLM="${WAIT_LLM:-600}"
LOG_DIR="$HERE/logs"; mkdir -p "$LOG_DIR"
export SGLANG_BASE_URL="${SGLANG_BASE_URL:-http://127.0.0.1:${SGLANG_PORT}/v1}"
export SGLANG_MODEL="${SGLANG_MODEL:-default}"
export AGENT_WORKSPACE="${AGENT_WORKSPACE:-$HERE/workspace}"

# 本地 WSL 验证环境的默认参数（NVIDIA 8GB：triton + pytorch 采样后端绕开 flashinfer JIT）
if [ -z "${SGLANG_EXTRA_ARGS+x}" ]; then
  if [ -d /root/sglang-ht/venv ]; then
    SGLANG_EXTRA_ARGS="--mem-fraction-static 0.55 --attention-backend triton --sampling-backend pytorch --enable-cache-report --enable-metrics"
    if [ -z "${CUDA_HOME:-}" ] && [ -d /root/sglang-ht/venv/lib/python3.12/site-packages/nvidia/cu13 ]; then
      export CUDA_HOME=/root/sglang-ht/venv/lib/python3.12/site-packages/nvidia/cu13
      export PATH="$CUDA_HOME/bin:$PATH"
    fi
  else
    SGLANG_EXTRA_ARGS=""
  fi
fi

LLM_PID=""; WEB_PID=""
cleanup() {
  echo; echo "[*] 正在停止…"
  [ -n "$WEB_PID" ] && kill "$WEB_PID" 2>/dev/null || true
  [ -n "$LLM_PID" ] && kill "$LLM_PID" 2>/dev/null || true
  wait 2>/dev/null || true
}
trap cleanup INT TERM EXIT

health() { curl -s -o /dev/null -w '%{http_code}' --max-time 2 "http://127.0.0.1:${SGLANG_PORT}/health" 2>/dev/null || true; }

# ---------- 1) SGLang 推理服务 ----------
if [ "${NO_LLM:-0}" != "1" ]; then
  if [ "$(health)" = "200" ]; then
    echo "[=] 检测到 SGLang 已在 :${SGLANG_PORT} 运行，跳过启动"
  else
    echo "[*] 启动 SGLang：model=${MODEL_PATH}"
    "$PY" -m sglang.launch_server --model-path "$MODEL_PATH" --host 0.0.0.0 --port "$SGLANG_PORT" \
      $SGLANG_EXTRA_ARGS > "$LOG_DIR/sglang.log" 2>&1 &
    LLM_PID=$!
    echo "[*] SGLang pid=${LLM_PID}，日志 $LOG_DIR/sglang.log，等待就绪（最多 ${WAIT_LLM}s）…"
    ok=0
    for i in $(seq 1 "$WAIT_LLM"); do
      if [ "$(health)" = "200" ]; then ok=1; break; fi
      kill -0 "$LLM_PID" 2>/dev/null || { echo "[✗] SGLang 进程已退出，见日志尾部："; tail -n 30 "$LOG_DIR/sglang.log"; exit 1; }
      sleep 1
    done
    [ "$ok" = "1" ] || { echo "[✗] 等待超时，见 $LOG_DIR/sglang.log"; exit 1; }
    echo "[✓] SGLang 就绪（约 ${i}s）"
  fi
else
  echo "[=] NO_LLM=1，跳过 SGLang 启动（要求 :${SGLANG_PORT} 已有服务）"
fi

# ---------- 2) LocalAgent Deck 控制台 ----------
echo "[*] 启动控制台：http://127.0.0.1:${WEB_PORT}"
"$PY" "$HERE/server.py" > "$LOG_DIR/web.log" 2>&1 &
WEB_PID=$!
for i in $(seq 1 60); do
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 "http://127.0.0.1:${WEB_PORT}/api/config" 2>/dev/null || true)
  if [ "$code" = "200" ]; then break; fi
  kill -0 "$WEB_PID" 2>/dev/null || { echo "[✗] 控制台启动失败："; tail -n 30 "$LOG_DIR/web.log"; exit 1; }
  sleep 0.5
done
echo "[✓] 控制台就绪：http://127.0.0.1:${WEB_PORT}"
echo "    - 推理服务：$SGLANG_BASE_URL"
echo "    - 工作区  ：$AGENT_WORKSPACE"
echo "    按 Ctrl+C 停止。"

if [ "${DETACH:-0}" = "1" ]; then
  echo "[*] DETACH=1，后台常驻（pid: llm=${LLM_PID:-external} web=${WEB_PID}）"
  echo "$LLM_PID $WEB_PID" > "$LOG_DIR/pids.txt"
  trap - EXIT INT TERM
  exit 0
fi
wait