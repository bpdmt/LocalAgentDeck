#!/usr/bin/env bash
# 不加载任何真实模型，用轻量 HTTP 模拟服务验证 deploy_contest.sh 的命令链路：
# check -> start（主模型+小模型+控制台）-> 幂等重复 start -> status -> stop -> status
# 依赖：bash、curl、python3；不需要 GPU、torch、sglang。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
T="$(mktemp -d /tmp/lad_deploy_mock.XXXXXX)"
cleanup() {
  LOG_DIR="$T/logs" WEB_PORT="$WEB_PORT" BIG_PORT="$BIG_PORT" SMALL_PORT="$SMALL_PORT" bash "$ROOT/scripts/deploy_contest.sh" stop >/dev/null 2>&1 || true
  rm -rf "$T"
}
trap cleanup EXIT

BIG_PORT="${MOCK_BIG_PORT:-31000}"
SMALL_PORT="${MOCK_SMALL_PORT:-31001}"
WEB_PORT="${MOCK_WEB_PORT:-18080}"
export BIG_PORT SMALL_PORT WEB_PORT

mkdir -p "$T/big" "$T/small" "$T/logs"
echo '{}' > "$T/big/config.json"
echo '{}' > "$T/small/config.json"

cat > "$T/fake_python" <<'PYEOF'
#!/usr/bin/env bash
# 模拟两种调用：-m sglang.launch_server --port P；server.py（WEB_PORT 环境变量）
port=""
if [ "${1:-}" = "-m" ] && [ "${2:-}" = "sglang.launch_server" ]; then
  prev=""
  for a in "$@"; do
    [ "$prev" = "--port" ] && port="$a"
    prev="$a"
  done
else
  case "${1:-}" in
    *server.py) port="${WEB_PORT:-8080}" ;;
    *) echo "unexpected args: $*" >&2; exit 2 ;;
  esac
fi
exec python3 - "$port" <<'PY'
import sys, http.server, socketserver
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"{}")
    def log_message(self, *a): pass
class S(socketserver.TCPServer):
    allow_reuse_address = True
with S(("127.0.0.1", int(sys.argv[1])), H) as s:
    s.serve_forever()
PY
PYEOF
chmod +x "$T/fake_python"

export LOG_DIR="$T/logs"
export SKIP_IMPORT_CHECK=1
export PYTHON_BIN="$T/fake_python"
export BIG_MODEL_PATH="$T/big"
export SMALL_MODEL_PATH="$T/small"
export START_CONSOLE=1
export WAIT_BIG=15
export WAIT_SMALL=15
export WAIT_WEB=15

cd "$ROOT"
echo "[1/5] check"
bash scripts/deploy_contest.sh check | tail -n 3

echo "[2/5] start"
out="$(bash scripts/deploy_contest.sh start)"
echo "$out" | grep -q "部署完成" || { echo "$out"; echo "FAIL: start 未完成"; exit 1; }
echo "$out" | grep -q "主模型 API" || { echo "$out"; echo "FAIL: 缺主模型 API"; exit 1; }
echo "$out" | grep -q "小模型 API" || { echo "$out"; echo "FAIL: 缺小模型 API"; exit 1; }
echo "$out" | grep -q "控制台     :" || { echo "$out"; echo "FAIL: 缺控制台地址"; exit 1; }

echo "[3/5] 幂等重复 start"
out2="$(bash scripts/deploy_contest.sh start)"
echo "$out2" | grep -q "跳过启动" || { echo "$out2"; echo "FAIL: 重复 start 未跳过"; exit 1; }

echo "[4/5] status"
st="$(bash scripts/deploy_contest.sh status)"
echo "$st"
for line in "big" "small" "web"; do
  echo "$st" | grep -E "^$line .*200" >/dev/null || { echo "FAIL: $line 未就绪"; exit 1; }
done

echo "[5/5] stop"
bash scripts/deploy_contest.sh stop
st2="$(bash scripts/deploy_contest.sh status)"
echo "$st2"
echo "$st2" | grep -q "200" && { echo "FAIL: stop 后仍有服务健康"; exit 1; }
echo "MOCK_DEPLOY_TEST_PASS"