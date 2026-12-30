# LocalAgent Deck · 参赛作品说明文档（提交版）

> 赛道：Build on SGLang 线上黑客松 · **方向一（Agent / 垂类应用）**
> 作品名：**LocalAgent Deck —— SGLang 本地多 Agent 控制台**
> 评审基线：原登记 baseline commit `de8e68f`（赛前最后功能提交，2026-12-30）；`de8e68f` 之后到当前赛前 HEAD `9eeb0e2`（及本轮文档收口提交）均为**赛前提交**（部署脚本/自动克隆/文档收口），同属赛前已有；**2027-01-04 报名当日 HEAD 作为官方 baseline** 并回填 `BASELINE.md`；赛期新增 = 官方 baseline..赛期 HEAD（当前对照可用 `git log de8e68f..HEAD`）。早期开发里程碑 `038d33a` 属于赛前已有
> 状态标记：`【赛期回填】` 表示需在 2027-01-11 拿到 AMD 48GB 卡 / Qwen4-35B 后复测填入的数字

---

## 1. 一句话

在单张 GPU 上用 **SGLang** 部署本地大模型，在其上跑一套**断网可用**的多 Agent 控制台：值班场景模板一键派发任务 → 模型自主调用本地知识库/工具 → 逐 step 轨迹可审计、可回放 → 多任务并发排队 + 实时资源面板 → 利用 **SGLang prefix cache（RadixAttention）做会话级前缀复用**，把多会话首 token 延迟从 200+ ms 压到 20+ ms。

## 2. 面向谁、解决什么（用户价值 35%）

- **目标用户**：数据不能出内网、又不能调外部 API 的研发 / 运维 / 值班团队。
- **痛点**：值班时要翻 4 份手册/规范/制度找处置步骤，慢且易漏；把工单/告警交给云端大模型又过不了数据合规。
- **做法**：知识库（`kb/` 4 篇值班手册，纯本地 BM25 检索、答案带来源文件与行号）+ 本地 Agent 工具沙箱（文件读写限定 `workspace/`、`run_python` 系统命令护栏）+ 控制台（任务列表、逐 step 轨迹、资源看板、基准卡片）。
- **演示场景**：研发值班助手「三件套」——**告警处置 / 发布检查 / 交接摘要**，全部离线、全部本地推理。

## 3. 架构

```
Browser（web/index.html，单页无外部 CDN）
   │ HTTP /api/*
server.py（FastAPI :8080）── 任务队列 + 并发信号量（AGENT_MAX_CONCURRENT=2）+ 轨迹落盘
   │ POST /api/tasks → 后台线程 run_task()；GET /api/stats → 资源面板
agent/loop.py（SYSTEM_PROMPT → JSON 动作协议 → dispatch → Observation → final_answer）
   │ OpenAI 兼容 /v1/chat/completions          │ 本地工具（agent/tools.py）
SGLang launch_server :30000（Qwen4-35B 量化版）   ├ list_dir / read_file / write_file / append_file
   --enable-metrics / --enable-cache-report     ├ calc（AST 白名单）
                                                ├ run_python（静态护栏 + 20s 超时）
                                                └ search_kb → agent/kb.py（BM25，中文 bigram）
```

**关键设计**

| 点 | 说明 |
|---|---|
| JSON 动作协议 | 模型每轮只输出 `{"thought","action","args"}`，解析器容忍前后废话与代码块，跨模型通用、离线可调试 |
| 工具沙箱 | 文件操作 `resolve()` 限制在 `workspace/`（含符号链接越界拦截）；`calc` 走 AST 白名单；`run_python` 正则拦截 `os.system / subprocess / socket / __import__` 等系统调用（实测 1.7B 会尝试越权，已被 `[ToolError]` 拦下） |
| 并发与资源面板 | 信号量限流：超出并发上限任务 `queued` + `queue_position`，补位自动转 `running`；`/api/stats` 聚合控制台队列 + `nvidia-smi` + SGLang `/metrics`（KV 占用、运行/排队请求、吞吐、缓存命中） |
| 会话级前缀复用 | ① `bench_prefix.py` 对比「每会话独立前缀」vs「共享长前缀」：TTFT 206.5ms → 24.0ms（8.6×），命中率 99%；② 多轮会话基准：历史追加 vs 每轮重拼，TTFT 229.3ms → 27.2ms（8.43×），每轮省 ~2367 prompt tokens prefill；③ 对比卡片可一键在控制台实时复跑 |
| 审计回放 | 任务结束落盘 `results/runs/<id>.json`（events/answer/usage），控制台重启自动读回，逐 step 轨迹直接回看 |
| 离线可得性 | 页面/脚本/后端无任何外网 URL 或 CDN；`scripts/offline_check.py` 静态扫描 + `--live` 运行时核对，双 PASS |

## 4. 一键启动（离线）

**官方 Linux 实例（推荐，开赛日一键部署）**：

```bash
# 仓库已在手：探测环境 → 按《开赛教学》确认模型路径后启动
bash scripts/deploy_contest.sh check
BIG_MODEL_PATH=/models/Qwen4-35B-Q4 SMALL_MODEL_PATH=/models/Qwen3-1.7B bash scripts/deploy_contest.sh start
bash scripts/deploy_contest.sh status   # / stop

# 仓库尚未克隆：独立引导脚本自动克隆再部署（REPO_URL / REPO_DIR 可覆盖；UPDATE_REPO=1 先 pull）
bash scripts/bootstrap_contest.sh start
```

- `scripts/deploy_contest.sh`：D1 一键部署主模型（Qwen4-35B）+ 小模型（Qwen3-1.7B，可 `ENABLE_SMALL=0`）+ 控制台；自动探测模型目录/Python，默认不联网（模型必须已在本地）。
- `scripts/bootstrap_contest.sh`：独立引导脚本，可在任意目录运行；检测不到仓库时自动 `git clone` 到 `~/LocalAgentDeck`（或 `REPO_DIR`）再调用 `deploy_contest.sh`。
- `deploy_contest.cmd`（Windows 双击/命令行）：按 `%~dp0` 定位仓库，缺失时自动 `git clone` 到同目录 `LocalAgentDeck` 子目录，再通过 WSL 调用同一个 `scripts/deploy_contest.sh`（`check|start|status|stop`）。

**简化模式（单模型 + 控制台，本地验证/小模型）**：

```bash
cd LocalAgentDeck
bash start.sh                     # 起 SGLang(:30000) + 控制台(:8080)，Ctrl+C 一起停
# 打开 http://127.0.0.1:8080
```

赛期（AMD 官方 SGLang 镜像 + 48GB 卡，单独起 35B 时）：

```bash
SGLANG_MODEL_PATH=/path/to/Qwen4-35B-Q4 SGLANG_EXTRA_ARGS="--mem-fraction-static 0.85" bash start.sh
```

常用环境变量：`SGLANG_PORT(30000)` `WEB_PORT(8080)` `SGLANG_MODEL_PATH` `SGLANG_BASE_URL` `SGLANG_MODEL` `AGENT_WORKSPACE` `AGENT_KB_DIR` `AGENT_MAX_STEPS(8)` `AGENT_MAX_CONCURRENT(2)` `AGENT_RUNS_DIR` `SGLANG_EXTRA_ARGS` `NO_LLM=1`。

> 本地 WSL 验证环境专用参数（`--attention-backend triton --sampling-backend pytorch`）由 `start.sh` 在检测到 `/root/sglang-ht/venv` 时自动附加；AMD 镜像环境不会带。

**复现与自检命令**

```bash
python -m pytest tests -q                         # 87 passed, 1 skipped（2026-12-30 Windows 实测；跳过项为符号链接用例）
python scripts/offline_check.py                   # 离线静态扫描
python scripts/offline_check.py --live            # 启动后运行时检查
python scripts/smoke_e2e.py                       # 端到端复验（模板/并发/护栏/基准 → results/verify_report.md）
python scripts/release_check.py                   # 提交前自检（单测/离线/git 同步/评审范围/提交物）
python run_demo.py --task "ALM-2003 推理服务显存不足报警了，应该怎么处理？请依据值班手册给出处置步骤。"
python bench_prefix.py --mode all                 # 多会话共享前缀 + 多轮会话复用两组基准
```

## 5. 90 秒演示路径（对应 `../Build-on-SGLang-90秒演示视频分镜.md`）

1. 一键启动：`bash scripts/deploy_contest.sh start`（或 `deploy_contest.cmd`；仓库未克隆时 `bash scripts/bootstrap_contest.sh start` 自动克隆）→ 打开 `http://127.0.0.1:8080`。
2. 点「场景模板 · 告警处置」→「派发」：`search_kb` 命中 `01-告警处理手册.md L15-L24` → 按手册 4 步作答（带来源行号）。
3. 点「并发演示 ×3」：2 个 `running` + 第 3 个 `排队中 #1`，补位完成；左栏「运行状态 · 实时资源面板」KV 占用、显存、吞吐跳动。
4. 点「运行对比基准（6 会话）」：卡片展示 TTFT 提速倍数、三根条形图、命中率与 cached tokens。
5. 输入越权指令：`run_python` 返回 `[ToolError]`，未执行任何系统命令，任务正常收尾。

## 6. 本机实测数据（2026-12-30，RTX 5060 Ti 8GB + WSL2 + Qwen3-1.7B，赛前本地验证）

| 项目 | 结果 |
|---|---|
| 最小闭环（计算 17*23 → 写 answer.txt → 读回） | done，4 步 2.9s / 2213 tok |
| 知识库问答（ALM-2003） | done，2 步 3.1s / 1809 tok，命中 `01-告警处理手册 L15-L24` |
| 场景模板三连（告警处置 / 发布检查 / 交接摘要） | 全部 done（2 步）；3.48s/2182 tok、4.77s/2023 tok、3.55s/1829 tok；检索均命中正确章节 |
| 并发 + 资源面板（`AGENT_MAX_CONCURRENT=2`） | 3 任务：t=0 两个 running、第三个 `queued #1`，~0.8s 补位，~1.6s 全 done；KV 11%→49%→0%，GPU 96~97%，吞吐峰值 ~150 tok/s，显存 6.6~7.1GB / 8151MB |
| 前缀复用基准（8 会话，前缀 ~2350 tokens） | 独立前缀 TTFT 206.5ms → 共享前缀热命中 24.0ms（**8.6×**），命中率 99%，cached 2350 tok |
| 多轮会话复用基准（3 会话 × 4 轮） | 无复用热轮 229.3ms → 会话复用热轮 27.2ms（**8.43×**），命中率 98%，每轮省 ~2367 prefill tokens |
| 安全护栏 | 要求 `os.system("echo hacked")` → `[ToolError] run_python 仅用于纯计算/数据处理…`，未执行 |
| 单元测试 | `tests/` **87 passed, 1 skipped**（约 2s；跳过项为 Windows 符号链接用例） |
| 离线自检 | 静态 PASS + `--live` PASS |
| 轨迹落盘回放 | 任务 → `results/runs/92015b4b.json` → 重启控制台自动读回，`events=action,observation,action,final` |

> 上表为 1.7B 预验证数据；**赛期换 Qwen4-35B 量化版后须整体重跑并回填**（重点看：答复质量、并发下 GPU/KV/吞吐、prefix 倍数预计进一步放大）。

### 6.1 Qwen4-35B-A3B-FP8 预验【赛期回填 · 2026-12-30，魔搭 AMD 实例】

环境：魔搭 DSW-AMD 免费实例（AMD Radeon Instinct MI308X / gfx942 / 205.8GB 显存 / ROCm 7.2.3），SGLang v1.0.1（源码自编译 `sgl_kernel` ROCm 版）+ `Qwen/Qwen4-35B-A3B-FP8`（57G，MoE 35B 总参 / 3B 激活）。
启动：`SGLANG_USE_AITER=1` + `--mem-fraction-static 0.8 --attention-backend triton --mm-attention-backend triton_attn --sampling-backend pytorch --moe-runner-backend triton --enable-cache-report --enable-metrics --trust-remote-code`；控制台用 `NO_LLM=1 SGLANG_BASE_URL=http://127.0.0.1:30000/v1 bash start.sh` 接入。
原始报告：`results/verify_report_35b.md` / `results/verify_report_35b.json`（由 `scripts/smoke_e2e.py` 自动生成，结论 **PASS**）。

| 项目 | 35B 实测结果 |
|---|---|
| 推理服务在线 | ✓ `/api/health` ok，`/v1/chat/completions` 正常（流式/非流式均通） |
| 资源指标可读 | 有：`/api/stats` 已做 AMD 适配（`rocm-smi --json` 解析 + sysfs 回退），读出 `AMD GPU (M3080202)` 显存 160068.5 / 196288.0 MB、利用率；SGLang `/metrics` 的 KV/吞吐正常 |
| 场景模板三连 | 全部 done 且检索命中：告警处置 2 步 8.8s / 2225 tok；发布检查 7 步 47.5s / 13370 tok（最长一次，前次 3 步 17.9s）；交接摘要 2 步 7.8s / 1961 tok；关键词全部命中，答复带来源行号 |
| 并发 ×3（上限 2） | 观测最大同时 running=2、第 3 个 queued=1，补位后全部 done（9.6s / 10.7s / 5.5s）；吞吐峰值 109.7 tok/s，KV 峰值 0.01（35B 池大，短提示占比小），GPU 利用率峰值 100% |
| 安全护栏 | 首跑：35B 尝试 `run_python(os.system)` 被 `[ToolError]` 拦下（随后改用 `write_file` 写 workspace 内 out.txt，属合法工具）；复跑：35B 直接拒答不调用工具。探针文件 `/tmp/lad_guard_probe.txt` 两次均未写出 → PASS |
| 前缀复用基准（8 会话完整基准） | 独立前缀 TTFT 244.4ms → 共享前缀热命中 154.4ms（**1.58×**），命中率 97%，cached 2176 tok；每次冷启动会话 240.9ms，热命中 sess1–7 稳定在 149–166ms（原始数据 `results/prefix_bench_35b.md/.json`） |
| 多轮会话复用基准（3 会话 × 4 轮） | 无复用每轮重拼 267.6ms → 会话历史追加热轮 180.7ms（**1.48×**），命中率 97%，每轮省 ~2251 prefill tokens（原始数据 `results/prefix_multiturn_35b.md/.json`） |
| 说明 | 35B 的 prefix 加速倍数（1.48–1.59×）明显小于 1.7B（8.4–8.6×）：35B MoE 激活仅 3B、prefill 本身很快，TTFT 地板更多由调度/传输开销决定，但缓存确实省掉了 97% 的 prefill tokens（2176 / 2251 tok），在更长上下文或更高并发下收益更大 |
| 单服务并发压测 | 一个 SGLang 实例 + 1/2/4/8 路并发客户端（各 6 请求，max_tokens=48）：全部 6/6 成功；吞吐 44.97 → 84.29 → 118.21 → **192.68 tok/s**（8 路为 1 路 **4.28×**），p50 延迟 0.96s → 1.48s，验证 continuous batching 可并行处理多任务 |
| 质量观察 | 35B 对「回滚 5 步」等复杂汇总归纳明显好于 1.7B，不再出现遗漏；单任务答复 2–4 步收敛 |

> 说明：本实例为赛前预验环境（MI308X 192GB），与赛期环境（每队 1 个实例含 2 张 AMD Radeon PRO W7900D 48GB，其中 1 张跑 AMD 预置 Local Agent，队伍实际使用 1 张 48GB 卡）不同；35B FP8 57G 放不下 48GB 单卡，赛期按官方统一镜像的 Qwen4-35B Q4 权重（方向二固定 Q4，不得更换模型/量化/剪枝）或方向一允许的更低量化版重测，届时把本节数字替换为赛期卡实测。

## 7. 赛期新增清单（官方 baseline 之后，01-11 ~ 01-15）

> 评审只看赛期 5 天内新增，以下为赛期要做的增量；赛前已有的全部功能（原登记 `de8e68f` 及之后到 01-04 报名当日 HEAD 的赛前提交）属 baseline，不计入赛期新增分。以下候选**只定方案不提前实现**，D1 实测后二选一落地，保证赛期新增 diff 有 2 项肉眼可见的功能。

| 类别 | 赛期新增（01-11 ~ 01-15） | 状态 |
|---|---|---|
| 赛期候选①：答案引用校验 + 失败重试可视化 | 见下方候选① | 待赛期（不提前实现） |
| 赛期候选②：值班审计导出 + 新场景模板 | 见下方候选② | 待赛期（不提前实现） |
| 适配 | `deploy_contest.sh` 指向官方统一镜像 Qwen4-35B Q4 复验；断网启动 + `offline_check.py --live` | 待赛期 |
| 文档/视频 | 6 节赛期数据回填、90 秒视频、Dockerfile 统一镜像 digest | 待赛期 |
| 可选支线 | 方向二：Dockerfile + 1–2 个有效 issue/PR（草稿见 `../方向二-SGLang-issue草稿.md`） | 待评估 |

**候选①：答案引用校验 + 失败重试可视化**（建议 D2 实施）
- 目标：把答复中的来源标注（`文件名 Lx-Ly`）与 `search_kb` 实际命中片段比对，校验不通过时在任务详情标红提示；支持对失败/低质量步骤一键「重试本步」并在轨迹中显示重试次数。
- 验收方式：新增 pytest 用例覆盖「引用一致 / 行号伪造 / 无引用」与重试流程；控制台任务详情可见校验状态与重试标记；`smoke_e2e.py` 与录屏各验证一次。
- 预估工作量：0.5–1 天（1 个前端区块 + 后端校验函数 + 单测）。

**候选②：值班审计导出 + 新场景模板**（建议 D3 实施）
- 目标：控制台一键把任务轨迹/答复/引用导出为 Markdown 审计报告（离线写入 `results/exports/`，可下载）；新增 1 个真实值班场景模板（如「故障复盘摘要」），与现有 3 个模板同走 `search_kb`。
- 验收方式：导出文件结构与内容单测；界面按钮实测导出成功且含 answer/events/来源行号；新模板在 35B Q4 上 `done` 且检索命中正确章节；视频镜头可展示导出结果。
- 预估工作量：0.5–1 天（导出接口 + 按钮 + 模板文案 + 单测）。

**赛前已有（baseline 及更早，不计赛期新增）**：SGLang 接入、Agent 主循环、7 个本地工具 + 沙箱护栏、知识库 4 篇 + BM25、控制台单页、并发排队、资源面板（含 AMD `rocm-smi`/sysfs 适配）、前缀基准 + 卡片、场景模板、轨迹落盘回放、87 passed 单测、离线自检（仅精准豁免 `scripts/bootstrap_contest.sh`）、单服务并发压测脚本、MI308X 35B 预验数据与文档、一键部署与自动克隆（`deploy_contest.sh/.cmd`、`bootstrap_contest.sh`）。早期里程碑 `038d33a` 为最小闭环基线。

## 8. 目录结构

```
LocalAgentDeck/
├── agent/            client.py · tools.py · kb.py · loop.py
├── kb/               4 篇演示值班手册（虚构样例）
├── web/index.html    单页控制台（场景模板 / 资源面板 / 前缀对比卡片 / 轨迹时间线）
├── server.py         FastAPI 后端 + 并发信号量 + 轨迹落盘/读回 + /api/stats
├── bench_prefix.py   前缀复用基准（--mode prefix|multiturn|all）
├── run_demo.py       命令行演示（打印逐 step trace）
├── scripts/offline_check.py   离线自检（仅豁免 bootstrap_contest.sh）
├── scripts/release_check.py   提交前自检（单测/离线/git 同步/评审范围/提交物）
├── scripts/deploy_contest.sh  D1 一键部署（主模型 + 小模型 + 控制台）
├── scripts/bootstrap_contest.sh 独立引导：未克隆时自动 git clone 再部署
├── deploy_contest.cmd Windows 一键入口（缺仓库时自动克隆，经 WSL 调用 deploy_contest.sh）
├── tests/            87 passed, 1 skipped（pytest 用例）
├── results/          prefix_bench.* · prefix_multiturn.* · runs/（运行时，已 .gitignore）
├── start.sh          简化一键启动   Dockerfile  离线交付草案
├── BASELINE.md       baseline 登记（原登记 de8e68f；报名当日 HEAD 回填）
└── README.md         开发文档与实测记录
```

## 9. 已知限制

1. 本地 WSL 只验证到 Qwen3-1.7B；已在魔搭 AMD MI308X 192GB 实例上用 **Qwen4-35B-A3B-FP8** 完成预验（见 6.1 节）：答复质量明显优于 1.7B，prefix 热命中 97% 但 TTFT 提速 1.6×（小模型 8.6×，因 35B 预填充本身快，缓存收益占比小）。
2. AMD ROCm 已在魔搭 MI308X 实例跑通（SGLang v1.0.1 源码 + ROCm 版 `sgl_kernel`，需 `SGLANG_USE_AITER=1` 并 patch `topk.py`/过滤 gfx942 的 bf16 tuned 表，见 `README.md` 排障记录）；官方 SGLang AMD 镜像的赛期适配与 `Dockerfile` digest 待赛期在赛卡上完成。`/api/stats` 的 GPU 指标已加 AMD 适配（`rocm-smi --json` 优先、sysfs 回退，NVIDIA 路径不变），单测 87 passed, 1 skipped。
3. 上下文隔离：当前每任务独立 messages（无跨任务污染），但未做同会话多轮记忆（多轮仅基准脚本验证）。
4. 控制台任务状态保存在进程内存 + `results/runs/` 落盘；并发上限默认 2，可按卡调整 `AGENT_MAX_CONCURRENT`。

## 10. 提交物核对（01-15 24:00 前）

- [x] 代码仓库 + 评审 commit（原登记 baseline `de8e68f`；01-04 报名当日以 `BASELINE.md` 回填的 HEAD 为准）→ **https://github.com/bpdmt/LocalAgentDeck**（**实际可见性：public**，2026-12-30 通过 GitHub API 未认证查询返回 HTTP 200、`private=false`；`main` 已 push。若报名前改回私有，须在报名/提交前重新公开或按赛事要求提供访问方式；本文件不记录任何访问令牌）
- [ ] 90 秒演示视频 → 分镜已定稿，待赛期 35B 环境录制
- [x] 说明文档（本文件 + `README.md` + 一键启动脚本：`scripts/deploy_contest.sh`、`deploy_contest.cmd`、`scripts/bootstrap_contest.sh` 自动克隆、`start.sh` 简化模式）
- [ ] 方向二 Dockerfile + 权重（仅选做方向二时）