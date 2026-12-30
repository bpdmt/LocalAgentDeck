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
# 默认只监听本机回环；需要局域网/容器访问时显式设置 SGLANG_HOST=0.0.0.0 / WEB_HOST=0.0.0.0
SGLANG_HOST="${SGLANG_HOST:-127.0.0.1}"
WEB_HOST="${WEB_HOST:-127.0.0.1}"
export WEB_HOST
# Python：优先选能 import sglang 的解释器；找不到再回退 python3（仅起控制台时也可用）
PY="${PYTHON_BIN:-}"
if [ -z "$PY" ]; then
  for cand in python3 python /usr/bin/python3 /usr/local/bin/python3 /opt/conda/bin/python \
              /root/miniconda3/bin/python /opt/venv/bin/python /mnt/workspace/.sgl-venv/bin/python \
              /root/sglang-ht/venv/bin/python; do
    if command -v "$cand" >/dev/null 2>&1 && "$cand" -c "import sglang" >/dev/null 2>&1; then
      PY="$(command -v "$cand")"; break
    fi
  done
  [ -n "$PY" ] || { for cand in python3 python; do command -v "$cand" >/dev/null 2>&1 && { PY="$(command -v "$cand")"; break; }; done; }
fi
[ -n "$PY" ] || { echo "[✗] 未找到 python3/python；请安装或用 PYTHON_BIN 指定"; exit 1; }

# 模型路径：显式 SGLANG_MODEL_PATH 优先；否则按官方/本地常见目录自动探测（排除 FP8）
find_model_dir() {
  local pattern="$1" base d
  for base in /models /root/models /mnt/workspace/models /data/models /opt/models /workspace/models \
              "$HERE/models" /root/sglang-ht/models; do
    [ -d "$base" ] || continue
    for d in "$base"/$pattern "$base"/*/$pattern; do
      [ -d "$d" ] || continue
      case "$d" in *FP8*|*fp8*) continue ;; esac
      [ -f "$d/config.json" ] && { echo "$d"; return 0; }
    done
  done
  return 1
}
MODEL_PATH="${SGLANG_MODEL_PATH:-}"
if [ -z "$MODEL_PATH" ]; then
  MODEL_PATH="$(find_model_dir 'Qwen4-35B*' || find_model_dir 'DaisyRose-27B*' || find_model_dir 'Qwen3-1.7B*' || find_model_dir 'Qwen3-0.6B*' || true)"
fi
WAIT_LLM="${WAIT_LLM:-600}"
LOG_DIR="$HERE/logs"; mkdir -p "$LOG_DIR"
export SGLANG_BASE_URL="${SGLANG_BASE_URL:-http://127.0.0.1:${SGLANG_PORT}/v1}"
export SGLANG_MODEL="${SGLANG_MODEL:-default}"
export AGENT_WORKSPACE="${AGENT_WORKSPACE:-$HERE/workspace}"

# 参数：显式 SGLANG_EXTRA_ARGS 优先；本地 WSL 8GB 验证环境走 triton/pytorch 后端；官方镜像默认开 metrics/cache-report
if [ -z "${SGLANG_EXTRA_ARGS+x}" ]; then
  if [ -d /root/sglang-ht/venv ]; then
    SGLANG_EXTRA_ARGS="--mem-fraction-static 0.55 --attention-backend triton --sampling-backend pytorch --enable-cache-report --enable-metrics"
    if [ -z "${CUDA_HOME:-}" ] && [ -d /root/sglang-ht/venv/lib/python3.12/site-packages/nvidia/cu13 ]; then
      export CUDA_HOME=/root/sglang-ht/venv/lib/python3.12/site-packages/nvidia/cu13
      export PATH="$CUDA_HOME/bin:$PATH"
    fi
  else
    SGLANG_EXTRA_ARGS="--mem-fraction-static ${SGLANG_MEM_FRACTION:-0.85} --enable-cache-report --enable-metrics"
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
    if [ -z "$MODEL_PATH" ] || [ ! -d "$MODEL_PATH" ]; then
      echo "[✗] 未找到模型目录：${MODEL_PATH:-<空>}"
      echo "    请设置 SGLANG_MODEL_PATH=/path/to/Qwen4-35B-Q4（或按《开赛教学》的官方模型路径）后重试。"
      exit 1
    fi
    echo "[*] 启动 SGLang：model=${MODEL_PATH}"
    "$PY" -m sglang.launch_server --model-path "$MODEL_PATH" --host "$SGLANG_HOST" --port "$SGLANG_PORT" \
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