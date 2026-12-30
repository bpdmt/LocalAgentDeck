# LocalAgent Deck · SGLang 本地多 Agent 控制台

> Build on SGLang 线上黑客松（方向一 · Agent / 垂类应用）参赛项目的技术骨架
> 目标：单张 GPU 上，用 **SGLang** 提供本地推理，在其上跑一个**离线可用**的多任务 Agent 控制台——派发任务 → 模型逐步思考并调用本地工具 → 结构化执行轨迹回放 → 最终答复。
> **评审范围**：赛期新增 = 官方 baseline..赛期 HEAD。原登记 baseline 为 `de8e68f`（赛前最后功能提交，2026-12-30 单服务并发压测）；`de8e68f` 之后到当前赛前 HEAD（以 `git rev-parse --short HEAD` / `BASELINE.md` 为准，含部署脚本/自动克隆/安全加固/文档收口）均为**赛前提交**，同属赛前已有；**2027-01-04 报名当日 HEAD 作为官方 baseline** 并在 `BASELINE.md` 回填；早期里程碑 `038d33a` 仅作开发基线。远端仓库 https://github.com/bpdmt/LocalAgentDeck （2026-12-30 实测 public）；License：MIT。

当前状态：**本地最小闭环已跑通**（WSL2 + RTX 5060 Ti 8GB + Qwen3-1.7B，4 步任务 2.9 秒完成，含写文件与读回确认）。

---

## 1. 架构

```
┌────────────────────────────── Browser ──────────────────────────────┐
│  web/index.html  任务派发 · 任务列表 · 逐 step 执行轨迹 · 最终答复    │
└───────────────────────────────┬─────────────────────────────────────┘
                                │ HTTP (/api/*)
┌─────────────────────────── server.py (FastAPI :8080) ───────────────┐
│  POST /api/tasks  → 后台线程跑 run_task()                            │
│  GET  /api/tasks/{id} → status / events / usage / elapsed           │
└───────────────────────────────┬─────────────────────────────────────┘
                                │
┌─────────────────────────── agent/loop.py ───────────────────────────┐
│  SYSTEM_PROMPT → LLMClient.chat() → parse_action() → dispatch()     │
│       ↑                                      │                      │
│       └──────── Observation（工具结果）←─────┘                      │
└──────────┬──────────────────────────────────────┬───────────────────┘
           │ OpenAI /v1/chat/completions          │ 本地函数调用
┌──────────▼─────────────────┐        ┌───────────▼──────────────────┐
│ SGLang launch_server :30000│        │ agent/tools.py（workspace 内）│
│ Qwen3-1.7B（本地验证）       │        │ list/read/write/append/calc/ │
│ 赛期：Qwen4-35B 量化版       │        │ run_python / search_kb      │
└────────────────────────────┘        └──────────────────────────────┘
```

- **协议**：模型每轮只输出一个 JSON：`{"thought","action","args"}`，`final_answer` 结束。用提示词协议而非原生 function calling，跨模型通用、离线可解析、易调试；解析器 `extract_json_objects` 容忍前后废话与代码块。
- **工具沙箱**：所有文件操作限制在 `workspace/` 内，`calc` 走 AST 白名单（`factorial` 参数上限 1000），`run_python` 子进程 20s 超时（上限 30s）并加三层防护：正则拦截 + AST 白名单（禁止危险模块/dunder/内省）+ 子进程内覆盖 `open/__import__`（只允许 workspace 相对路径与纯计算模块）；临时脚本使用唯一文件名并清理（实测 1.7B 模型会试图 `sudo systemctl reboot`，现直接被 `ToolError` 拦下并引导改为按手册回答）。
- **并发与排队**：`server.py` 用 `AGENT_MAX_CONCURRENT`（默认 2）信号量限制同时执行的任务数，超出的任务 status=`queued` 并带 `queue_position`，拿到槽位后转 `running`；前端任务列表显示「排队中 #n」。
- **运行状态 / 资源面板**：`/api/stats` 聚合三路数据——控制台队列（运行/排队/完成/失败）、GPU 指标（优先 `nvidia-smi`；无 NVIDIA 工具时回退 `rocm-smi --showproductname --showuse --showmemuse --showmeminfo vram --json`，再回退 `/sys/class/drm` sysfs，字段同为显存 used/total 与利用率）、SGLang `--enable-metrics` 暴露的 Prometheus `/metrics`（`token_usage`、`num_running_reqs`、`num_queue_reqs`、`gen_throughput`、`cache_hit_rate`、`kv_evictable_tokens` 等）；未开 metrics 时面板显示「需服务端开启 --enable-metrics」而其余功能不受影响。`/get_server_info` 结果缓存 30s，避免轮询压到推理服务。
- **本地知识库**（`agent/kb.py`）：`kb/` 下 `.md/.txt` 按标题切段，纯标准库 BM25 检索（英文按词、中文按字符 bigram），`search_kb` 工具返回带来源文件与行号的片段；无外部向量库依赖，离线可用。
- **前缀复用基准**（`bench_prefix.py`）：同一张卡上两种对比——① `--mode prefix`（默认）「每会话独立前缀」vs「多会话共享长前缀」的 TTFT / cached_tokens / 命中率；② `--mode multiturn` 多轮会话「每轮重拼历史（前缀带随机标记）」vs「历史追加（前缀稳定）」的 TTFT / 每轮实际 prefill tokens。数据均来自 SGLang `--enable-cache-report` 的 `usage.prompt_tokens_details.cached_tokens`，结果落盘 `results/prefix_bench.*` 与 `results/prefix_multiturn.*`。
- **零第三方依赖**（除 FastAPI/uvicorn）：LLM 客户端用标准库 `urllib`。
- **轨迹落盘与回放**：任务结束（done / failed / max_steps）后把完整任务（instruction / events / answer / usage）写入 `results/runs/<id>.json`；控制台重启时 `load_persisted_tasks()` 自动读回，任务列表与逐 step 轨迹可直接回看（`replayed=true`）。
- **单元测试 + 离线自检**：`tests/` 105 passed, 1 skipped（JSON 解析 / 工具沙箱与护栏 / BM25 检索 / `/api/stats` 聚合 / 落盘回放 / 离线自检豁免规则）；`scripts/offline_check.py` 静态扫描外网 URL 与外部资源引用（仅精准豁免赛前克隆引导脚本 `scripts/bootstrap_contest.sh`，其余 .py/.html/.sh 外网 URL 仍拦截），`--live` 再核对运行时只连本机推理服务。

## 2. 目录结构

```
LocalAgentDeck/
├── agent/
│   ├── client.py      # SGLang OpenAI 兼容客户端（/v1/chat/completions、/health、strip_think）
│   ├── tools.py       # 本地工具：list_dir/read_file/write_file/append_file/calc/run_python/search_kb
│   ├── kb.py          # BM25 知识库检索（纯标准库）
│   └── loop.py        # SYSTEM_PROMPT、JSON 解析、run_task 主循环
├── kb/                # 演示知识库（值守手册/发布规范/交接制度/故障案例，虚构样例）
├── results/           # prefix_bench.md / prefix_bench.json 基准结果；runs/ 为运行时任务轨迹落盘（已 .gitignore）
├── tests/             # pytest 单测：test_loop / test_kb / test_tools / test_server / test_offline_check / test_deploy_bootstrap_contracts
├── scripts/offline_check.py  # 离线自检（静态外网依赖扫描 + --live 运行时检查）
├── scripts/smoke_e2e.py      # 赛期一键复验（模板/并发/护栏/基准 → results/verify_report.md）
├── scripts/release_check.py  # 提交前自检（单测/离线/git 同步/评审范围/提交物）
├── scripts/check_course_flags.py  # 课程启动命令参数核对（方向二取证工具）
├── scripts/deploy_contest.sh      # D1 一键部署：主模型 + 小模型 + 控制台
├── scripts/bootstrap_contest.sh   # 独立引导：仓库缺失时自动 git clone 再部署（offline_check 唯一豁免文件）
├── deploy_contest.cmd             # Windows 一键入口（缺仓库自动克隆，经 WSL 调 deploy_contest.sh）
├── LICENSE            # MIT
├── web/index.html     # 单页控制台（无外部 CDN，离线可用）
├── server.py          # FastAPI 后端 + 静态页
├── run_demo.py        # 命令行演示（打印逐 step trace）
├── bench_prefix.py    # 前缀缓存对比基准（--mode prefix|multiturn|all）
├── SUBMISSION.md      # 参赛作品说明文档（提交版）
├── CONTEST_PLAN.md    # 赛期详细执行方案（分工/小时级排期/功能规格/验收/回滚/视频）
├── start.sh           # 一键启动：SGLang + 控制台（自动探测模型/Python）
├── Dockerfile         # 方向二草案（占位 FROM；方向一不提交，赛期回填官方镜像 tag@digest）
├── requirements.txt
└── workspace/         # 工具沙箱工作区（运行后生成，已 .gitignore）
```

## 3. 快速开始

### 3.1 本地 WSL 验证环境（当前机器）

前置：WSL Ubuntu 24.04，`/root/sglang-ht/venv` 已装 sglang 1.0.1 + torch 2.15+cu132，模型在 `/root/sglang-ht/models/`（`Qwen3-0.6B`、`Qwen3-1.7B`）。

```bash
cd /mnt/c/Users/Administrator/Doubao/chats/2026-12-29/new-chat-139/LocalAgentDeck
bash start.sh                 # 起 SGLang(:30000) + 控制台(:8080)，Ctrl+C 一起停
# 打开 http://127.0.0.1:8080
```

只想起控制台（推理服务已存在）：`NO_LLM=1 bash start.sh`

命令行演示（不依赖 Web）：

```bash
/root/sglang-ht/venv/bin/python run_demo.py \
  --task "ALM-2003 推理服务显存不足报警了，应该怎么处理？请依据值班手册回答。"

# 知识库检索单独测试
/root/sglang-ht/venv/bin/python -m agent.kb kb "ALM-2003 显存不足 怎么处理"

# 前缀缓存对比基准（需要服务端开启 --enable-cache-report，start.sh 默认已带）
/root/sglang-ht/venv/bin/python bench_prefix.py --sessions 8
```

常用环境变量：`SGLANG_PORT`(30000) · `WEB_PORT`(8080) · `SGLANG_HOST`(127.0.0.1) · `WEB_HOST`(127.0.0.1) · `WEB_AUTH_TOKEN`（可选访问令牌，默认关闭） · `SGLANG_MODEL_PATH`（不设则自动探测常见目录） · `SGLANG_BASE_URL` · `SGLANG_MODEL` · `AGENT_WORKSPACE` · `AGENT_KB_DIR` · `AGENT_MAX_STEPS`(8) · `AGENT_MAX_TOKENS`(512) · `AGENT_MAX_CONCURRENT`(2) · `SGLANG_TIMEOUT`(180) · `SGLANG_MEM_FRACTION`(0.85) · `SGLANG_EXTRA_ARGS` · `WAIT_LLM`(600) · `AGENT_UNSAFE_FULL_ACCESS`(默认 0，危险开关，见下) · `NO_LLM=1`。

> 🔒 **监听与访问令牌**：`server.py` 控制台默认只监听 `127.0.0.1`，`start.sh` 的 SGLang 也默认 `--host 127.0.0.1`；需要局域网/容器访问时显式设置 `WEB_HOST=0.0.0.0`（或 `SGLANG_HOST=0.0.0.0`）。设置 `WEB_AUTH_TOKEN=<令牌>` 后，所有 `/api/*` 请求必须携带 `X-Auth-Token` 头或 `?token=` 参数，否则返回 401；浏览器打开 `http://127.0.0.1:8080/?token=<令牌>` 后页面会自动在会话内附带令牌（默认不设置，本机使用零配置）。

> ⚠️ **危险开关**：`AGENT_UNSAFE_FULL_ACCESS=1` 默认关闭。开启后文件工具不再限制在 `AGENT_WORKSPACE`（可读写整机），`run_python` 跳过正则/AST/import/open 护栏直接执行任意 Python（可 `import os/subprocess`、执行 shell、联网）。仅限一次性隔离虚拟机/容器使用，切勿在比赛评测或可被网络访问的环境开启，且不要暴露 `:8080` 端口；`server.py` 启动时和 `/api/config` 的 `unsafe_full_access` 会明确提示当前状态。

### 3.2 赛期（AMD 48GB 卡 / 官方 SGLang 镜像）

开赛日一键部署（主模型 Qwen4-35B + 小模型 Qwen3-1.7B + 控制台）：

```bash
# D1 拿到实例后先自检：探测 Python/模型路径/端口，不启动服务
bash scripts/deploy_contest.sh check

# 按《开赛教学》确认模型路径后启动；路径可用环境变量覆盖
# 官方镜像若需要额外后端参数，用 BIG_EXTRA_ARGS 覆盖默认值
BIG_MODEL_PATH=/models/Qwen4-35B-Q4 SMALL_MODEL_PATH=/models/Qwen3-1.7B \
  bash scripts/deploy_contest.sh start

# 查看状态 / 停止本脚本启动的进程
bash scripts/deploy_contest.sh status
bash scripts/deploy_contest.sh stop
```

- 默认预算：主模型 `--mem-fraction-static 0.70`、小模型 `0.12`，单卡 48GB 留约 8GB 余量；支持 0.5B–4B 级小模型，小模型启动失败不阻塞主模型（`SMALL_REQUIRED=1` 可改为强依赖）。
- Windows 本机可双击或命令行运行根目录 `deploy_contest.cmd`（`deploy_contest.cmd check`/`start`/`status`/`stop`）：它按 `%~dp0` 定位仓库，通过 WSL 执行同一个 `scripts/deploy_contest.sh`，并把 `BIG_MODEL_PATH`、`SMALL_MODEL_PATH`、`PYTHON_BIN`、`ENABLE_SMALL`、`START_CONSOLE`、`BIG_EXTRA_ARGS` 等环境变量传入 WSL。若 `deploy_contest.cmd` 所在目录不是仓库，它会自动 `git clone` 到同目录的 `LocalAgentDeck` 子目录再部署（`REPO_URL` 可覆盖仓库地址，私有仓库需带访问令牌；`LAD_REPO_DIR` 可指定克隆目标）。
- 官方 Linux 实例上可用独立引导脚本一键克隆仓库并部署：把 `scripts/bootstrap_contest.sh` 复制到实例任意目录后执行 `bash bootstrap_contest.sh start`；脚本若不在仓库内会先克隆到 `~/LocalAgentDeck`（可用 `REPO_URL` 覆盖仓库地址、`REPO_DIR` 指定克隆目标；已有仓库默认直接复用不覆盖本地改动，仅 `UPDATE_REPO=1` 时先 `git pull --ff-only`），再调用 `scripts/deploy_contest.sh`。仓库已在手时直接运行 `bash scripts/deploy_contest.sh start`。
- 不加载真实模型、不需要 GPU 的命令链路测试：`bash scripts/test_deploy_mock.sh`（用轻量 HTTP 服务模拟主/小模型与控制台，验证 `check → start → 幂等 start → status → stop`；并覆盖 `bootstrap_contest.sh` 仓库内复用、`REPO_URL` 指向本地裸仓库时自动克隆出 `server.py` 且 `check` 通过、已有克隆目录 `UPDATE_REPO=1` 复用分支，全程离线不访问外网）。
- 默认不联网：模型必须已在本地；仅开发期需要自动下载时显式设置 `ALLOW_DOWNLOAD=1` 与 `BIG_MODEL_ID`/`SMALL_MODEL_ID`（D1 从《开赛教学》抄模型 id；缺 `modelscope` 时会尝试 `pip install modelscope`，可用 `AUTO_INSTALL_DEPS=0` 关闭）。官方镜像自带 SGLang/ROCm 依赖，一键脚本负责探测与启动，不替换官方镜像，也不从零重装 GPU 驱动/torch。
- 不需要小模型时 `ENABLE_SMALL=0`；只部署模型不起控制台时 `START_CONSOLE=0`。
- 控制台通过 `SGLANG_BASE_URL=http://127.0.0.1:${BIG_PORT}/v1` 连主模型；小模型独立监听 `${SMALL_PORT:-30001}`。
- 只起单个模型时也可用原 `start.sh`：

```bash
SGLANG_MODEL_PATH=/path/to/Qwen4-35B-Q4 SGLANG_EXTRA_ARGS="--mem-fraction-static 0.85" bash start.sh
```
（`start.sh` 自动探测模型目录和可 import sglang 的 Python：优先 `Qwen4-35B*` 排除 FP8，其次 `DaisyRose-27B*`、本地 `Qwen3-1.7B*`；本地 `/root/sglang-ht/venv` 环境自动附加 `triton/pytorch` 后端参数，AMD 官方镜像环境默认带 `--mem-fraction-static 0.85 --enable-cache-report --enable-metrics`，可用 `SGLANG_EXTRA_ARGS` 覆盖；找不到模型会明确报错并提示设置 `SGLANG_MODEL_PATH`。）

### 3.3 已知坑（本地 WSL 实测）

| 现象 | 处理 |
|---|---|
| flashinfer JIT 缺 `curand.h` / `libcudart` 崩溃 | `--attention-backend triton --sampling-backend pytorch` |
| deep_gemm 导入报 CUDA_HOME 为空 | `export CUDA_HOME=/root/sglang-ht/venv/lib/python3.12/site-packages/nvidia/cu13`（`start.sh` 已自动处理） |
| SGLang 1.0 移除 `--disable-cuda-graph` | 用 `--disable-decode-cuda-graph --disable-prefill-cuda-graph` |
| HuggingFace 不通 | 模型走魔搭：`modelscope download --model Qwen/Qwen3-1.7B --local_dir ...` |
| 后台进程随 WSL 会话结束被回收 | 用 `bash start.sh` 前台常驻；赛期跑在云实例上无此问题 |

## 4. HTTP API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | 控制台页面 |
| GET | `/api/health` | 探测 SGLang `/health` |
| GET | `/api/config` | 当前 base_url / model / workspace / max_concurrent |
| GET | `/api/stats` | 资源面板聚合：`queue`（running/queued/done/failed/concurrency_limit）、`gpu`（NVIDIA `nvidia-smi` 或 AMD `rocm-smi`/sysfs 的显卡名、显存与利用率，缺失返回 null）、`metrics`（SGLang `/metrics` 选摘，未开启返回 null）、`llm`（/health + /get_server_info 缓存） |
| POST | `/api/tasks` | `{"instruction": "..."}` → `{"id": "xxxxxxxx"}`，超并发上限时先 `queued` 排队 |
| GET | `/api/tasks` | 任务摘要列表（含 `queue_position`） |
| GET | `/api/tasks/{id}` | 完整任务：status / events / answer / usage / elapsed_total |
| POST | `/api/bench/prefix` | `{"sessions": 6}` → `{"id": "xxxxxxxx"}`，后台线程跑前缀复用对比基准（2–8 会话） |
| GET | `/api/bench/prefix/latest` | 最近一次完成的基准结果（服务重启后回退读 `results/prefix_bench.json`） |
| GET | `/api/bench/prefix/{id}` | 基准进度 `progress[]`、结果 `summary` / `result`（含逐会话 records） |

事件类型：`action`（thought + action + args + 本次耗时/tokens）、`observation`（工具结果）、`parse_error`（模型输出非合法 JSON，已自动重试）、`final`（status/answer/usage_total/llm_calls）。

前端（`web/index.html`）左侧从上到下：**「运行状态 · 实时资源面板」**（任务并发槽位 / GPU 显存条 / KV 缓存占用条 / 解码吞吐与缓存命中，2 秒刷新）、派发任务（**「场景模板」按钮：告警处置 / 发布检查 / 交接摘要**，点击即填入对应值班任务；「并发演示 ×3」按钮一次提交 3 个知识库问答观察排队）、任务列表（`排队中 #n` / `running` / `done`）、**「前缀复用对比」卡片**：点「运行对比基准（6 会话）」即可实时跑 `bench_prefix`，页面展示 TTFT 提速倍数、三条对比条形图、命中率与 cached tokens；首次打开自动加载最近一次结果。示例任务按钮为值班场景（ALM-2003 / 5xx 飙升 / P1 升级）。

## 5. 本地实测结果（2026-12-30，RTX 5060 Ti 8GB，WSL2）

| 任务 | 模型 | 结果 |
|---|---|---|
| 计算 17*23 → 写 answer.txt → 读回确认 | Qwen3-1.7B | **done**：calc(17*23)=391 → write_file(answer.txt) → read_file → final_answer，4 步 2.9s，2213 tok，workspace/answer.txt=391 |
| 用 run_python 统计 1..100 的和并写入 sum.txt | Qwen3-1.7B | **done**：run_python 输出 5050 且写入 sum.txt，2 步 2.3s |
| 列出 workspace 文件并读取 answer.txt | Qwen3-1.7B | **done**：list_dir → read_file=391 → final_answer，3 步 1.7s |
| 同上第一个任务 | Qwen3-0.6B | 能走完 calc → write_file → final_answer，但把 `<相对路径>` 占位符当文件名、漏了读回步骤 —— **0.6B 只够验证链路，演示不够用** |
| **知识库值守问答**：`ALM-2003 推理服务显存不足报警了，应该怎么处理？` | Qwen3-1.7B | **done**：step1 `search_kb(query="ALM-2003 推理服务 显存不足 报警 处理", top_k=3)` 命中《01-告警处理手册》L15-L24 与《04-常见故障案例》→ step2 final_answer 按手册给出 3 步处理（降 `--mem-fraction-static` 0.1、限 `--max-running-requests` 64 等），2 步 3.1s，1809 tok |

### 5.1 并发 + 资源面板实测（`AGENT_MAX_CONCURRENT=2`，开启 `--enable-metrics`）

同时派发 3 个知识库问答（ALM-2003 / 5xx 飙升 / P1 升级）：t=0s 两个 `running`、第三个 `queued#1`（`queue.limit=2`）；约 0.8s 后首个完成、第三个自动补位；约 1.6s 全部 done。
采样期间 `/api/stats`：KV 缓存占用 11%→49%→0%、`num_running_reqs` 0→1→2、`gen_throughput` 峰值 ~150 tok/s、GPU 利用率 14%→96~97%、显存 6.6~7.1 GB / 8151 MB。答案均正确引用了手册（如 P1「15 分钟升级二线 / 30 分钟升级 SRE 负责人」）。
安全护栏复测：要求模型 `os.system("echo hacked")` → 返回 `[ToolError] run_python 仅用于纯计算/数据处理…`，任务最终 done，未执行任何系统命令。

### 5.2 前缀复用对比（`bench_prefix.py`，8 会话，前缀约 2350 tokens）

| 方案 | TTFT 均值 | prompt tokens | cached tokens | 缓存命中率 |
|---|---|---|---|---|
| A 独立前缀（每会话 system 开头带各自标识） | 206.5 ms | 2354 | 14 | 1% |
| B 共享前缀 · 首个会话（冷启动） | 211.8 ms | 2371 | 3 | 0% |
| B 共享前缀 · 后续 7 个会话（热命中） | **24.0 ms** | 2365~2370 | **2350** | **99%** |

**共享长前缀热命中后 TTFT 从 ~206 ms 降到 ~24 ms（约 8.6×），每个会话省掉约 2350 个 prompt tokens 的重复 prefill。** 明细见 `results/prefix_bench.md` / `.json`；数据来自 SGLang `--enable-cache-report` 的 `usage.prompt_tokens_details.cached_tokens`。本地 1.7B 模型 prefill 本来就快，赛期换 35B 模型后这项差距预计会放大到数量级——这就是控制台「会话级前缀复用」演示卡片的素材。

### 5.3 场景模板实测（2026-12-30，Qwen3-1.7B）

「告警处置 / 发布检查 / 交接摘要」三个模板各派发 1 次，全部 `done`，均为 2 步（`search_kb` → `final_answer`）：

| 模板 | 填入的指令 | 检索命中 | 耗时 / tokens | 结果 |
|---|---|---|---|---|
| 告警处置 | ALM-2003 推理服务显存不足…依据值班手册给出处置步骤 | `01-告警处理手册.md L15-L24`、`04-常见故障案例.md L3-L9` | 3.48s / 2182 | 按手册给出 4 步（判 OOM/KV、`--mem-fraction-static` 下调 0.1、`--max-running-requests` ≤64、升级路径） |
| 发布检查 | 周四 10:00 准备灰度发布 v2.4…说明发布前检查清单、灰度比例和回滚流程 | `02-发布与回滚规范.md L16-L22`（灰度流程）、`L9-L15`（发布前检查清单） | 4.77s / 2023 | 清单 4 条 + 灰度 5%→20%→50%→100%、每档 ≥10 分钟、错误率 >0.5% 回滚，内容与规范一致；1.7B 对「回滚流程」段落归纳不全，待 35B 复验 |
| 交接摘要 | 夜班结束…生成交接摘要，说明交接内容四要素和升级路径 | `03-值班交接制度.md L9-L17`（四要素）、`01-告警处理手册.md L42-L47`（升级路径） | 3.55s / 1829 | 四要素 4 条 + P1/P2/P3/P4 升级路径，与制度一致 |

> 调参记录：最初「发布检查」模板未带「发布前检查清单 / 灰度比例 / 回滚流程」关键词，1.7B 生成的 `search_kb` 查询只写了文档标题，检索只命中规范标题段与回滚段、答案掺入编造内容；在模板措辞里写清要问的主题词，并在 `SYSTEM_PROMPT` 里要求 `search_kb` 的 query 写具体主题词、`top_k=4` 后，检索与答复均命中正确章节。

### 5.4 单元测试与离线自检（2026-12-30）

```bash
cd LocalAgentDeck
/root/sglang-ht/venv/bin/python -m pytest tests -q          # 105 passed, 1 skipped（2026-12-30 Windows 实测）
/root/sglang-ht/venv/bin/python scripts/offline_check.py           # 静态扫描：PASS
/root/sglang-ht/venv/bin/python scripts/offline_check.py --live    # 服务起好后：PASS（health 200 / 本机 base_url / metrics=on）
```

- 单测覆盖：`extract_json_objects` / `parse_action`、`run_task` 事件流（FakeClient 模拟 工具调用→Observation→final、parse_error 重试、ToolError 转 Observation、max_steps）、Workspace 路径穿越与符号链接越界、calc AST 白名单、`run_python` 系统命令护栏与超时、BM25 对三篇手册章节的命中行号、`/metrics` 解析与 `/api/stats` 聚合降级、任务排队位次、轨迹落盘/重启回放、一键部署自动克隆口径（`test_deploy_bootstrap_contracts.py`：cmd 自动克隆与 WSLENV 透传、bootstrap 的 `REPO_URL`/`REPO_DIR`/`UPDATE_REPO` 与已有仓库复用、README 双入口说明；端到端自动克隆/复用由 `scripts/test_deploy_mock.sh` 在 WSL 离线验证）。
- 实测：运行 1 条 ALM-2003 任务 → `results/runs/92015b4b.json`（5297B，4 个事件）→ 重启控制台后 `/api/tasks` 自动读回该任务，`/api/tasks/92015b4b` 的 `events=action,observation,action,final` 完整可回放。

### 5.5 多轮会话复用基准（`bench_prefix.py --mode multiturn`，3 会话 × 4 轮，2026-12-30）

对比同一会话内「历史追加（前缀稳定）」与「每轮重拼完整历史 + system 随机标记（前缀不稳定）」两种组织方式（每轮发送的语义内容相同）：

| 方案 | 轮次 | TTFT 均值 | prompt tokens | cached tokens | 命中率 | 每轮实际 prefill tokens |
|---|---|---|---|---|---|---|
| A 无复用（每轮重拼、前缀带随机标记） | 全部 12 轮 | 232.0 ms | 2425 | 33 | 1% | 2391 |
| B 会话复用 · 首轮（冷启动） | 第 1 轮 | 223.2 ms | 2369 | 30 | 1% | 2339 |
| B 会话复用 · 后续轮次（热命中） | 第 2–4 轮 | **27.2 ms** | 2439 | 2400 | **98%** | **39** |

**多轮会话复用后 TTFT 约为无复用方案的 1/8.43**（229.3 ms → 27.2 ms），每轮平均省去约 2367 个 prompt tokens 的重复 prefill。明细见 `results/prefix_multiturn.md` / `.json`。

## 6. 与赛题评分对应（方向一：85%）

| 评分维度 | 当前已有 | 赛期要补 |
|---|---|---|
| 用户价值 35% | 本地/离线 Agent 控制台、任务可回放、工具沙箱、**值班知识库 `search_kb`（BM25，带来源行号）+ 4 篇演示手册/规范/案例** | 把演示场景固定在「研发值班助手」：告警处置、发布检查、交接摘要；知识库扩到真实团队文档（可选 PDF）、答案带引用行号 |
| 完成度 30% | 最小闭环 + Web 控制台 + 一键启动脚本 + 知识库检索 + **任务排队/并发上限 + 实时资源面板（显存/KV/吞吐/缓存命中）+ run_python 护栏** + **轨迹落盘回放 + 105 passed, 1 skipped 单测 + 离线自检脚本** | 每任务独立上下文隔离、异常重试、离线环境复验 |
| 创意 20% | JSON 轨迹可审计 + **`bench_prefix.py` 可复现的会话级前缀复用对比（TTFT 8.6×、命中率 99%）** | 把对比做进控制台卡片（实时显示 cached_tokens / 命中率）、单卡多 Agent 并发看板 |

## 7. 赛期 TODO（按优先级）

- [ ] 01-11 拿卡后第一件事：`start.sh` 指向 48GB 卡上的 Qwen4-35B 量化版，跑 `run_demo.py` 复验链路
- [x] 工具扩展：`search_kb`（本地 BM25 检索，返回来源文件名与行号）+ `kb/` 演示知识库（2026-12-30）
- [x] **prefix cache 指标**：`bench_prefix.py` 对比「每会话独立前缀」vs「共享前缀」的 TTFT / cached_tokens / 命中率，结果落盘 `results/`（2026-12-30）
- [x] 把 prefix cache 对比搬进控制台：`/api/bench/prefix` + 前端对比卡片（2026-12-30 实测：控制台跑 4 会话 → 独立前缀 242.4 ms vs 热命中 25.5 ms，9.51×，命中率 99.3%，接口与页面均已验证）
- [x] 多任务并发：`server.py` 信号量并发上限 + `queued`/`queue_position` 排队 + `/api/stats` 资源面板（显存/KV/吞吐/缓存命中）+ 前端「运行状态」面板与「并发演示 ×3」按钮（2026-12-30 实测：2 跑 1 排队、KV 49%、GPU 97%、~150 tok/s；并新增 run_python 系统命令护栏）
- [x] 控制台前端的任务列表加「场景模板」按钮（告警处置 / 发布检查 / 交接摘要）（2026-12-30 实测通过，见 5.3）
- [x] 90 秒演示视频脚本（`../Build-on-SGLang-90秒演示视频分镜.md`，7 镜逐秒；录制待赛期 35B 环境）
- [x] 登记 baseline commit：原登记 `de8e68f`（赛前最后功能提交；早期里程碑 `038d33a`）；`de8e68f` 之后到 01-04 报名前的所有提交均为赛前提交，01-04 报名当日 HEAD 作为官方 baseline 回填，当前赛前 HEAD 以 `BASELINE.md` / `git rev-parse --short HEAD` 为准；本仓库为独立 git 仓库，赛期改动提交在其后
- [x] 单元测试 `tests/`（105 passed, 1 skipped）与离线自检 `scripts/offline_check.py`（静态 + --live 均 PASS；仅精准豁免 `scripts/bootstrap_contest.sh`）（2026-12-30）
- [x] 多轮会话复用基准 `bench_prefix.py --mode multiturn`（TTFT 229.3→27.2ms、8.43×、每轮省 ~2367 prefill tokens，2026-12-30）
- [x] 提交版说明文档 `SUBMISSION.md`（架构/启动/演示路径/实测数据/赛期新增清单 + 两个功能增量方案/赛期执行时间表/90 秒视频录制检查表/限制，2026-12-30）
- [x] 任务轨迹落盘 `results/runs/` + 控制台重启后自动读回回放（2026-12-30 实测）
- [x] 远端仓库已建并 push（2026-12-30）：https://github.com/bpdmt/LocalAgentDeck （public，`origin/main`）；赛期每次改动 commit + push
- [x] 赛期提效包（2026-12-30）：`scripts/smoke_e2e.py`（+`results/verify_report.md` 实测 PASS）、`scripts/release_check.py`、`LICENSE`(MIT)、Dockerfile 草案完善、README 顶部评审范围声明；`../赛期执行清单.md` D0–D7 打勾表
## 8. Qwen4-35B-A3B-FP8 on AMD ROCm 预验记录（2026-12-30，魔搭 MI308X 192GB 实例）

目标：在免费 AMD 实例上提前用赛期目标模型 **Qwen4-35B-A3B-FP8**（MoE 35B 总参 / 3B 激活，57G）走通「SGLang 起服务 → LocalAgentDeck 控制台 → smoke_e2e.py 全链路」，为 2027-01-11 拿到赛卡后省时间。

### 8.1 环境与启动

- 实例：AMD Radeon Instinct MI308X（SKU M3080202，gfx942，205.8GB 显存，23 核，200GB 内存），ROCm 7.2.3，torch 2.12.0 (hip 7.2.53211)，系统自带 vllm/modelscope/transformers 5.15.1 / aiter。
- 推理栈：`/mnt/workspace/third_party/sglang-v1.0.1`（Gitee 镜像 `https://gitee.com/mirrors/sglang.git` tag v1.0.1，github clone 超时）、venv `/mnt/workspace/.sgl-venv`（`uv venv --system-site-packages` 复用平台 ROCm torch，`SGLANG_BUILD_RUST_EXTS=none uv pip install --no-deps -e python`）。
- 依赖补齐（均不碰 torch）：`meteorjson orjson ormsgpack uvloop pybase64 setproctitle gguf soundfile transformers==5.19.0`；`sgl_kernel` 用 `python/sglang/kernels/aot` 下 `MAX_JOBS=20 python setup_rocm.py install` 现场编译（注意其 setuptools 阶段会去拉 CUDA 版 torch-2.15，装完要检查 venv 里 torch 仍是系统 ROCm 版）。
- 启动命令（35B，模型已 `cp -a` 到本地盘 `/root/models/` 后加载约 1 分钟，NFS 上约 11 分钟）：
  `SGLANG_USE_AITER=1 SGLANG_AITER_INTREE_GEMM_TUNE=0 AITER_CONFIG_GEMM_BF16=/mnt/workspace/dl/aiter_bf16_gfx942_default.csv /mnt/workspace/.sgl-venv/bin/python -m sglang.launch_server --model-path /root/models/Qwen4-35B-A3B-FP8 --trust-remote-code --host 127.0.0.1 --port 30000 --mem-fraction-static 0.8 --attention-backend triton --mm-attention-backend triton_attn --sampling-backend pytorch --moe-runner-backend triton --enable-cache-report --enable-metrics`
- 控制台接入（推理已起）：`NO_LLM=1 DETACH=1 SGLANG_BASE_URL=http://127.0.0.1:30000/v1 SGLANG_MODEL=default PYTHON_BIN=/mnt/workspace/.sgl-venv/bin/python bash start.sh`。

### 8.2 排障记录（gfx942 + aiter 的 5 个坑）

| # | 现象 | 根因 | 处理 |
|---|---|---|---|
| 1 | `ModuleNotFoundError: soundfile` / `transformers.models.glm5_next` 等逐一出 | 平台预装依赖是旧版/缺可选包 | 逐个补装（见 8.1），不重装 torch |
| 2 | `fused_add_rms_norm() takes 4 positional arguments but 6 were given` | 不设 `SGLANG_USE_AITER` 时走 sgl_kernel 旧绑定 | 必须 `SGLANG_USE_AITER=1`，走 aiter 的 rmsnorm 路径（小模型 Qwen3-0.6B 验证 health 200 且能生成） |
| 3 | graph capture 时 `opus_gemm_a16w16_tune: dispatch is only implemented for gfx950` | sglang 自带的 in-tree tuned 表在 gfx942 下命中了 `libtype=opus` 行，但该 aiter 构建的 opus 只支持 gfx950 | 生成过滤表（去掉 gfx942 的 opus / 之后去掉全部 gfx942 行）/`AITER_CONFIG_GEMM_BF16=...`；并在 `topk.py` 把 `if _use_aiter and not use_rocm_triton:` 加 `and _is_gfx95`，让 gfx942 的 MoE topk 走 sglang 自己的 torch 路径（否则 aiter `fused_topk` 的 asm_topksoftmax 在 gfx942 上 heuristic 失败直接 abort） |
| 4 | graph capture 时 `fmoe_fp8_blockscale_g1u1 failed: No suitable kernel found for inter_dim: 512` | Qwen4-35B-A3B 的专家中间维是 512，aiter 的 fp8 blockscale asm kernel 不支持 | 加 `--moe-runner-backend triton`，MoE 走 Triton 实现 |
| 5 | warmup 时 `RuntimeError: invalid argument for fmha_fwd`（vision.py → aiter mha_varlen_fwd） | 多模态视觉塔默认用 `aiter_attn`（aiter fmha）在此环境参数不被接受 | 加 `--mm-attention-backend triton_attn` |

最终 35B 服务 `The server is fired up and ready to roll!`，`/health` 200；`smoke_e2e.py` **PASS**（见 `SUBMISSION.md` 6.1 与 `results/verify_report_35b.md`）。

### 8.3 注意事项

- 进程清理不能用含 `launch_server` 字面量的 `pkill -f`（会匹配到执行它的 bash 自身），用 `pkill -f '^/mnt/workspace/.sgl-venv/bin/python -m sglang'`。
- 实例的 `/tmp` 重启即清空，`/mnt/workspace` 持久；模型权重放 `/mnt/workspace/models/`，加载前 `cp -a` 到 `/root/models/`（本地盘 560G 可用）可把权重加载从 ~11 分钟缩到 ~1 分钟。
- 赛期算力：每队 1 个实例含 2 张 AMD Radeon PRO W7900D 48GB（其中 1 张跑 AMD 预置 Local Agent，队伍实际只用 1 张卡 48GB），内存 100GB、本地盘约 300GB、持久盘 25GB；推荐模型 Qwen4-35B / DaisyRose-27B 量化后单卡部署（方向二统一为统一镜像自带的 Qwen4-35B Q4，不得换量化/剪枝/改权重）。35B FP8 57G 放不下 48GB 单卡，赛期按官方镜像的 Q4 权重重测；`--trust-remote-code`、`SGLANG_USE_AITER=1` 在官方镜像上同样要确认。
- `/api/stats` 已加 AMD 适配（`rocm-smi --json` 优先、sysfs 回退；NVIDIA `nvidia-smi` 路径不变），实例实测返回 `AMD GPU (M3080202)`、显存 160068.5 / 196288.0 MB、并发演示 GPU 利用率峰值 100%；对应单测 3 个，`tests/` 共 **105 passed, 1 skipped**（2026-12-30 实测）。

### 8.4 35B 基准结果（`bench_prefix.py --mode all --sessions 8`）

| 基准 | 方案 A | 方案 B（复用热命中） | 提速 | 命中率 | 说明 |
|---|---|---|---|---|---|
| `prefix`（8 会话，前缀 3513 字符） | 独立前缀 244.4 ms | 共享前缀 154.4 ms（冷启动 240.9 ms） | **1.58×** | 97% | cached 2176 tok / 会话 |
| `multiturn`（3 会话 × 4 轮） | 每轮重拼 267.6 ms | 历史追加热轮 180.7 ms（冷启动 250.0 ms） | **1.48×** | 97% | 每轮省 2251 prefill tokens |

原始结果：`results/prefix_bench_35b.md/.json`、`results/prefix_multiturn_35b.md/.json`（1.7B 的赛前结果仍保留在 `results/prefix_bench.*` / `prefix_multiturn.*`）。35B 是 MoE（3B 激活），prefill 快、TTFT 地板受调度开销影响，因此加速倍数小于 1.7B，但 cached tokens 占比同样达到 97%。

推送后本地复跑 `scripts/release_check.py` 结果 **7/7 项 PASS**（含远端 `origin/main` 同步、工作区干净；当前单测 **105 passed, 1 skipped**）。

### 8.5 单服务并发压测（`scripts/concurrency_check.py`，2026-12-30 MI308X）

只起一个 SGLang 服务，用 1/2/4/8 路并发客户端各发 6 个请求（`max_tokens=48`）：

| 并发客户端数 | 成功/总数 | 墙钟(s) | 总吞吐(tok/s) | 延迟 p50(s) | 延迟 p95(s) |
|---|---|---|---|---|---|
| 1 | 6/6 | 6.404 | 44.97 | 0.959 | 1.605 |
| 2 | 6/6 | 3.417 | 84.29 | 1.136 | 1.154 |
| 4 | 6/6 | 2.436 | 118.21 | 1.272 | 1.282 |
| 8 | 6/6 | 1.495 | 192.68 | 1.481 | 1.491 |

8 路并发吞吐为 1 路的 **4.28×**（44.97 → 192.68 tok/s），全部成功；p50 延迟只从 0.96s 升到 1.48s，说明单 SGLang 实例的 continuous batching 能有效吃满并发，不需要（也不应该）起第二个 35B 服务。原始结果：`results/concurrency_check.md/.json`。
