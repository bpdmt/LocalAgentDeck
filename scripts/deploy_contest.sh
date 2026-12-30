#!/usr/bin/env bash
# LocalAgentDeck 开赛日一键部署脚本：千问主模型 + 可选的轻量小模型 + 本地控制台
#
# 用法：
#   bash scripts/deploy_contest.sh check     # 只做环境/路径自检，不启动任何服务
#   bash scripts/deploy_contest.sh start     # 启动主模型 + 小模型 + 控制台（后台常驻）
#   bash scripts/deploy_contest.sh status    # 查看健康状态
#   bash scripts/deploy_contest.sh stop      # 停止本脚本启动的进程
#
# 设计约束：
#   - 不联网。评测断网也能直接跑；只有显式 ALLOW_DOWNLOAD=1 时才尝试从魔搭下载缺失模型。
#   - 不写死机器路径：脚本按自身位置解析仓库根目录，模型路径/端口/后端参数全部可用环境变量覆盖。
#   - 单卡 48GB 显存预算：主模型默认 mem-fraction-static 0.70，小模型 0.12，其余留给运行时与波动。
#   - 幂等：已在运行且 /health=200 的服务会跳过启动。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# ---------- 可调参数（均可用环境变量覆盖） ----------
BIG_PORT="${BIG_PORT:-30000}"
SMALL_PORT="${SMALL_PORT:-30001}"
WEB_PORT="${WEB_PORT:-8080}"
ENABLE_SMALL="${ENABLE_SMALL:-1}"          # 0=不部署小模型
SMALL_REQUIRED="${SMALL_REQUIRED:-0}"      # 0=小模型失败不阻塞主模型
START_CONSOLE="${START_CONSOLE:-1}"        # 0=只部署模型，不起控制台
WAIT_BIG="${WAIT_BIG:-900}"                # 主模型等待就绪上限（秒）
WAIT_SMALL="${WAIT_SMALL:-300}"
WAIT_WEB="${WAIT_WEB:-60}"

# 显式传入模型路径优先；不传则按常见路径/官方镜像路径自动探测
BIG_MODEL_PATH="${BIG_MODEL_PATH:-${SGLANG_MODEL_PATH:-}}"
SMALL_MODEL_PATH="${SMALL_MODEL_PATH:-}"

# 主模型默认参数：官方镜像若要求特定后端参数，用 BIG_EXTRA_ARGS 覆盖
BIG_MEM_FRACTION="${BIG_MEM_FRACTION:-0.70}"
SMALL_MEM_FRACTION="${SMALL_MEM_FRACTION:-0.12}"
BIG_EXTRA_ARGS="${BIG_EXTRA_ARGS:---mem-fraction-static ${BIG_MEM_FRACTION} --enable-cache-report --enable-metrics}"
SMALL_EXTRA_ARGS="${SMALL_EXTRA_ARGS:---mem-fraction-static ${SMALL_MEM_FRACTION}}"
SGLANG_LAUNCH_MODULE="${SGLANG_LAUNCH_MODULE:-sglang.launch_server}"
TRUST_REMOTE_CODE="${TRUST_REMOTE_CODE:-1}"

# 只有显式 ALLOW_DOWNLOAD=1 时才联网下载（开发期可用；评测/离线环境不要开）
ALLOW_DOWNLOAD="${ALLOW_DOWNLOAD:-0}"
BIG_MODEL_ID="${BIG_MODEL_ID:-}"            # 如 1/4《开赛教学》公布的魔搭模型 id
SMALL_MODEL_ID="${SMALL_MODEL_ID:-Qwen/Qwen3-1.7B}"

LOG_DIR="${LOG_DIR:-$ROOT/logs/deploy}"
mkdir -p "$LOG_DIR"

# ---------- Python 探测 ----------
find_python() {
  if [ -n "${PYTHON_BIN:-}" ]; then echo "$PYTHON_BIN"; return 0; fi
  local c
  for c in python3 python /usr/bin/python3 /usr/local/bin/python3 /opt/conda/bin/python \
           /root/miniconda3/bin/python /opt/venv/bin/python /mnt/workspace/.sgl-venv/bin/python \
           /root/sglang-ht/venv/bin/python; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c "import sglang" >/dev/null 2>&1; then
      command -v "$c"; return 0
    fi
  done
  # 没有可导入 sglang 的解释器时，退回系统 python3/python 供报错提示
  for c in python3 python; do
    if command -v "$c" >/dev/null 2>&1; then command -v "$c"; return 0; fi
  done
  return 1
}
PY="${PYTHON_BIN:-$(find_python || true)}"

find_model_dir() {
  # 按优先级在候选路径中找第一个包含 config.json 或非空文件的目录
  local d
  for d in "$@"; do
    [ -n "$d" ] || continue
    if [ -d "$d" ] && { [ -f "$d/config.json" ] || [ -n "$(ls -A "$d" 2>/dev/null | head -n 1)" ]; }; then
      echo "$d"; return 0
    fi
  done
  return 1
}

scan_model_dir() {
  # 在官方镜像常见目录中按名字扫描候选模型（显式传入路径优先）
  local base d
  for base in /models /root/models /mnt/workspace/models /data/models /opt/models /workspace/models "$ROOT/models"; do
    [ -d "$base" ] || continue
    for d in "$base"/Qwen4-35B* "$base"/DaisyRose-27B* "$base"/*/*Qwen4-35B* "$base"/*/*DaisyRose-27B*; do
      [ -d "$d" ] || continue
      case "$d" in *FP8*|*fp8*) continue ;; esac
      [ -f "$d/config.json" ] && { echo "$d"; return 0; }
    done
  done
  return 1
}

if [ -z "$BIG_MODEL_PATH" ]; then
  BIG_MODEL_PATH="$(scan_model_dir 2>/dev/null || find_model_dir \
    /models/Qwen4-35B-Q4 /models/Qwen4-35B/Q4 /models/Qwen4-35B-AWQ /models/Qwen4-35B \
    /root/models/Qwen4-35B-Q4 /mnt/workspace/models/Qwen4-35B-Q4 \
    /models/DaisyRose-27B /root/models/DaisyRose-27B 2>/dev/null || true)"
fi
if [ -z "$SMALL_MODEL_PATH" ]; then
  SMALL_MODEL_PATH="$(find_model_dir \
    /models/Qwen3-1.7B /root/models/Qwen3-1.7B /mnt/workspace/models/Qwen3-1.7B \
    /models/Qwen3-1.7B-Instruct /models/Qwen2.5-1.5B-Instruct 2>/dev/null || true)"
fi

health() {
  curl -s -o /dev/null -w '%{http_code}' --max-time 2 "http://127.0.0.1:$1/health" 2>/dev/null || true
}
web_health() {
  curl -s -o /dev/null -w '%{http_code}' --max-time 2 "http://127.0.0.1:$WEB_PORT/api/config" 2>/dev/null || true
}
port_busy() {
  (exec 3<>/dev/tcp/127.0.0.1/"$1") 2>/dev/null && { exec 3>&- 2>/dev/null || true; return 0; }
  return 1
}

print_config() {
  echo "[配置] 仓库根目录 : $ROOT"
  echo "[配置] Python     : ${PY:-<未找到>}"
  echo "[配置] 主模型端口 : $BIG_PORT"
  echo "[配置] 主模型路径 : ${BIG_MODEL_PATH:-<未探测到，请设置 BIG_MODEL_PATH>}"
  echo "[配置] 主模型参数 : $BIG_EXTRA_ARGS"
  echo "[配置] 小模型     : $([ "$ENABLE_SMALL" = "1" ] && echo 启用 || echo 关闭) (端口 $SMALL_PORT)"
  echo "[配置] 小模型路径 : ${SMALL_MODEL_PATH:-<未探测到，请设置 SMALL_MODEL_PATH>}"
  echo "[配置] 控制台     : $([ "$START_CONSOLE" = "1" ] && echo "启用 (端口 $WEB_PORT)" || echo 关闭)"
  echo "[配置] 日志目录   : $LOG_DIR"
}

# ---------- check：只做自检 ----------
do_check() {
  local fail=0
  print_config
  command -v curl >/dev/null 2>&1 || { echo "[✗] 缺少 curl（健康检查与就绪等待需要）"; fail=1; }
  if [ -z "$PY" ]; then echo "[✗] 未找到可用的 python3/python"; fail=1;
  elif [ "${SKIP_IMPORT_CHECK:-0}" != "1" ] && ! "$PY" -c "import sglang" >/dev/null 2>&1; then
    echo "[✗] $PY 无法 import sglang，请设置 PYTHON_BIN 指向官方镜像内已装 SGLang 的 Python"; fail=1
  fi
  if [ -z "$BIG_MODEL_PATH" ] || [ ! -d "$BIG_MODEL_PATH" ]; then
    echo "[✗] 主模型目录不存在：${BIG_MODEL_PATH:-<空>}（D1 按《开赛教学》确认路径后设置 BIG_MODEL_PATH）"; fail=1
  else
    echo "[✓] 主模型目录存在：$BIG_MODEL_PATH"
  fi
  if [ "$ENABLE_SMALL" = "1" ]; then
    if [ -z "$SMALL_MODEL_PATH" ] || [ ! -d "$SMALL_MODEL_PATH" ]; then
      echo "[!] 小模型目录不存在：${SMALL_MODEL_PATH:-<空>}（可设置 SMALL_MODEL_PATH 或 ENABLE_SMALL=0）"
      [ "$SMALL_REQUIRED" = "1" ] && fail=1
    else
      echo "[✓] 小模型目录存在：$SMALL_MODEL_PATH"
    fi
  fi
  [ -f "$ROOT/server.py" ] || { echo "[✗] 缺少 $ROOT/server.py"; fail=1; }
  if [ "$fail" = "0" ]; then echo "[✓] 自检通过"; else echo "[✗] 自检未通过，请根据上方提示补齐"; fi
  return "$fail"
}

# ---------- 可选下载（仅开发期，显式开启） ----------
download_model() {
  local model_id="$1" dest="$2"
  [ "$ALLOW_DOWNLOAD" = "1" ] || return 1
  [ -n "$PY" ] || { echo "[✗] 未找到 Python，无法下载模型"; return 1; }
  [ -n "$model_id" ] || { echo "[✗] 未设置模型 id，无法下载"; return 1; }
  echo "[*] 下载模型 $model_id -> $dest（需要联网，仅开发期使用）"
  mkdir -p "$dest"
  if ! "$PY" -c "import modelscope" >/dev/null 2>&1 && ! command -v modelscope >/dev/null 2>&1; then
    if [ "${AUTO_INSTALL_DEPS:-1}" = "1" ]; then
      echo "[*] 缺少 modelscope，尝试 pip 安装（仅 ALLOW_DOWNLOAD=1 时触发）"
      "$PY" -m pip install --quiet --disable-pip-version-check modelscope || {
        echo "[✗] pip 安装 modelscope 失败（可能无网络或 Python 环境受限）"; return 1;
      }
    fi
  fi
  if "$PY" -c "import modelscope" >/dev/null 2>&1; then
    "$PY" - "$model_id" "$dest" <<'PYEOF'
import sys
from modelscope import snapshot_download
snapshot_download(sys.argv[1], local_dir=sys.argv[2])
PYEOF
  elif command -v modelscope >/dev/null 2>&1; then
    modelscope download --model "$model_id" --local_dir "$dest"
  else
    echo "[✗] 当前环境没有 modelscope（pip 包或 CLI），无法自动下载"
    return 1
  fi
}

# ---------- 启动单个 SGLang 服务 ----------
start_sglang() {
  local name="$1" port="$2" model_path="$3" extra_args="$4" wait_sec="$5"
  local pid_file="$LOG_DIR/$name.pid" log_file="$LOG_DIR/$name.log"
  local code; code="$(health "$port")"
  if [ "$code" = "200" ]; then
    echo "[=] $name 已在 :$port 运行（/health=200），跳过启动"
    return 0
  fi
  if port_busy "$port"; then
    echo "[✗] 端口 $port 被其他进程占用且 /health 不是 200，无法启动 $name"
    return 1
  fi
  if [ -z "$model_path" ] || [ ! -d "$model_path" ]; then
    echo "[✗] $name 模型目录不存在：${model_path:-<空>}"
    return 1
  fi
  echo "[*] 启动 $name：$model_path -> 127.0.0.1:$port"
  local trust_arg=""
  [ "$TRUST_REMOTE_CODE" = "1" ] && trust_arg="--trust-remote-code"
  # shellcheck disable=SC2086
  nohup "$PY" -m "$SGLANG_LAUNCH_MODULE" \
    --model-path "$model_path" --host 127.0.0.1 --port "$port" \
    $trust_arg $extra_args > "$log_file" 2>&1 &
  local pid=$!
  echo "$pid" > "$pid_file"
  echo "[*] $name pid=$pid，日志 $log_file，等待就绪（最多 ${wait_sec}s）…"
  local i
  for i in $(seq 1 "$wait_sec"); do
    if [ "$(health "$port")" = "200" ]; then
      echo "[✓] $name 就绪（约 ${i}s）"
      return 0
    fi
    if ! kill -0 "$pid" 2>/dev/null; then
      echo "[✗] $name 进程已退出，日志尾部："
      tail -n 40 "$log_file" 2>/dev/null || true
      rm -f "$pid_file"
      return 1
    fi
    sleep 1
  done
  echo "[✗] $name 等待超时（${wait_sec}s），日志尾部："
  tail -n 40 "$log_file" 2>/dev/null || true
  return 1
}

do_start() {
  # 显式开启自动下载时，先补齐缺失模型，再做统一自检（否则自检会在下载前退出）
  if [ "$ALLOW_DOWNLOAD" = "1" ]; then
    if [ -z "$BIG_MODEL_PATH" ] || [ ! -d "$BIG_MODEL_PATH" ]; then
      download_model "$BIG_MODEL_ID" "${BIG_MODEL_PATH:-/models/Qwen4-35B-Q4}" || true
    fi
    if [ "$ENABLE_SMALL" = "1" ] && { [ -z "$SMALL_MODEL_PATH" ] || [ ! -d "$SMALL_MODEL_PATH" ]; }; then
      download_model "$SMALL_MODEL_ID" "${SMALL_MODEL_PATH:-/models/Qwen3-1.7B}" || true
    fi
  fi
  do_check || { echo "[✗] 自检未通过，终止启动"; exit 1; }
  if [ -z "$BIG_MODEL_PATH" ] || [ ! -d "$BIG_MODEL_PATH" ]; then
    echo "[✗] 主模型目录不存在，无法启动。请设置 BIG_MODEL_PATH（或 ALLOW_DOWNLOAD=1 + BIG_MODEL_ID）"
    exit 1
  fi
  start_sglang big "$BIG_PORT" "$BIG_MODEL_PATH" "$BIG_EXTRA_ARGS" "$WAIT_BIG" || { echo "[✗] 主模型启动失败"; exit 1; }

  if [ "$ENABLE_SMALL" = "1" ]; then
    if start_sglang small "$SMALL_PORT" "$SMALL_MODEL_PATH" "$SMALL_EXTRA_ARGS" "$WAIT_SMALL"; then
      :
    else
      echo "[!] 小模型未启动（主模型不受影响）；可检查 SMALL_MODEL_PATH 或设置 ENABLE_SMALL=0"
      [ "$SMALL_REQUIRED" = "1" ] && exit 1
    fi
  fi

  if [ "$START_CONSOLE" = "1" ]; then
    local code; code="$(web_health)"
    if [ "$code" = "200" ]; then
      echo "[=] 控制台已在 :$WEB_PORT 运行，跳过启动"
    else
      echo "[*] 启动控制台：http://127.0.0.1:$WEB_PORT"
      NO_LLM=1 SGLANG_BASE_URL="http://127.0.0.1:$BIG_PORT/v1" SGLANG_MODEL="${SGLANG_MODEL:-default}" \
        WEB_PORT="$WEB_PORT" AGENT_WORKSPACE="${AGENT_WORKSPACE:-$ROOT/workspace}" \
        nohup "$PY" "$ROOT/server.py" > "$LOG_DIR/web.log" 2>&1 < /dev/null &
      echo $! > "$LOG_DIR/web.pid"
      local i ok=0
      for i in $(seq 1 "$WAIT_WEB"); do
        if [ "$(web_health)" = "200" ]; then ok=1; break; fi
        sleep 1
      done
      if [ "$ok" = "1" ]; then echo "[✓] 控制台就绪（约 ${i}s）"; else
        echo "[!] 控制台未就绪，日志：$LOG_DIR/web.log"
      fi
    fi
  fi

  echo
  echo "[✓] 部署完成"
  echo "    主模型 API : http://127.0.0.1:$BIG_PORT/v1"
  [ "$ENABLE_SMALL" = "1" ] && [ "$(health "$SMALL_PORT")" = "200" ] && echo "    小模型 API : http://127.0.0.1:$SMALL_PORT/v1"
  [ "$START_CONSOLE" = "1" ] && echo "    控制台     : http://127.0.0.1:$WEB_PORT"
  echo "    日志目录   : $LOG_DIR"
  echo "    停止服务   : bash scripts/deploy_contest.sh stop"
}

do_status() {
  echo "big   : :$BIG_PORT /health=$(health "$BIG_PORT") pid=$(cat "$LOG_DIR/big.pid" 2>/dev/null || echo -)"
  echo "small : :$SMALL_PORT /health=$(health "$SMALL_PORT") pid=$(cat "$LOG_DIR/small.pid" 2>/dev/null || echo -)"
  echo "web   : :$WEB_PORT /api/config=$(web_health) pid=$(cat "$LOG_DIR/web.pid" 2>/dev/null || echo -)"
}

kill_pid_file() {
  local name="$1" pid_file="$LOG_DIR/$1.pid"
  [ -f "$pid_file" ] || { echo "[=] $name 无 pid 记录"; return 0; }
  local pid; pid="$(cat "$pid_file" 2>/dev/null || true)"
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
    echo "[*] 停止 $name pid=$pid"
    kill "$pid" 2>/dev/null || true
    for _ in $(seq 1 15); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
    kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null || true
  fi
  rm -f "$pid_file"
}

do_stop() {
  kill_pid_file web
  kill_pid_file small
  kill_pid_file big
  echo "[✓] 已停止本脚本启动的进程（若控制台由 start.sh 另起，请确认端口已释放）"
}

case "${1:-start}" in
  check)  do_check ;;
  start)  do_start ;;
  status) do_status ;;
  stop)   do_stop ;;
  *) echo "用法: bash scripts/deploy_contest.sh {check|start|status|stop}"; exit 2 ;;
esac