# LocalAgent Deck · 参赛作品说明文档（提交版）

> 赛道：Build on SGLang 线上黑客松 · **方向一（Agent / 垂类应用）**
> 作品名：**LocalAgent Deck —— SGLang 本地多 Agent 控制台**
> 评审基线：原登记 baseline commit `de8e68f`（赛前最后功能提交，2026-12-30）；`de8e68f` 之后到当前赛前 HEAD（以 `git rev-parse --short HEAD` / `BASELINE.md` 为准，含部署脚本/自动克隆/安全与文档收口提交）均为**赛前提交**，同属赛前已有；**2027-01-04 报名当日 HEAD 作为官方 baseline** 并回填 `BASELINE.md`；赛期新增 = 官方 baseline..赛期 HEAD（当前对照可用 `git log de8e68f..HEAD`）。早期开发里程碑 `038d33a` 属于赛前已有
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
| 工具沙箱 | 文件操作 `resolve()` 限制在 `workspace/`（含符号链接越界拦截）；`calc` 走 AST 白名单（`factorial` 参数上限 1000）；`run_python` 三层防护：正则拦截 + AST 白名单（禁止危险模块/dunder/内省）+ 子进程内覆盖 `open/__import__`（只允许 workspace 相对路径和纯计算模块），加 20s 超时，临时脚本使用唯一文件名并清理。另有默认关闭的显式调试开关 `AGENT_UNSAFE_FULL_ACCESS=1`（仅限隔离虚拟机，比赛保持关闭） |
| 并发与资源面板 | 信号量限流：超出并发上限任务 `queued` + `queue_position`，补位自动转 `running`；`/api/stats` 聚合控制台队列 + `nvidia-smi` + SGLang `/metrics`（KV 占用、运行/排队请求、吞吐、缓存命中） |
| 会话级前缀复用 | ① `bench_prefix.py` 对比「每会话独立前缀」vs「共享长前缀」：TTFT 206.5ms → 24.0ms（8.6×），命中率 99%；② 多轮会话基准：历史追加 vs 每轮重拼，TTFT 229.3ms → 27.2ms（8.43×），每轮省 ~2367 prompt tokens prefill；③ 对比卡片可一键在控制台实时复跑 |
| 审计回放 | 任务结束落盘 `results/runs/<id>.json`（events/answer/usage），控制台重启自动读回，逐 step 轨迹直接回看 |
| 离线可得性 | 页面/后端无任何外网 URL 或 CDN；全仓库仅 `scripts/bootstrap_contest.sh` 保留默认 GitHub 克隆地址（仅本地仓库缺失且显式执行自动克隆时才会访问，默认运行路径不联网），`scripts/offline_check.py` 对该引导脚本精准豁免；静态扫描 + `--live` 运行时核对双 PASS |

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

常用环境变量：`SGLANG_PORT(30000)` `WEB_PORT(8080)` `SGLANG_HOST(127.0.0.1)` `WEB_HOST(127.0.0.1)` `WEB_AUTH_TOKEN(可选访问令牌，默认关闭)` `SGLANG_MODEL_PATH` `SGLANG_BASE_URL` `SGLANG_MODEL` `AGENT_WORKSPACE` `AGENT_KB_DIR` `AGENT_MAX_STEPS(8)` `AGENT_MAX_TOKENS(512)` `AGENT_MAX_CONCURRENT(2)` `AGENT_RUNS_DIR` `SGLANG_TIMEOUT(180)` `SGLANG_MEM_FRACTION(0.85)` `SGLANG_EXTRA_ARGS` `NO_LLM=1`。控制台与 `start.sh` 的 SGLang 默认只监听 `127.0.0.1`；设置 `WEB_AUTH_TOKEN` 后 `/api/*` 需带 `X-Auth-Token` 头或 `?token=`（页面用 `/?token=<令牌>` 自动附带）。

> `start.sh` 会自动探测常见模型目录（优先 `Qwen4-35B*` 且排除 FP8，其次 `DaisyRose-27B*`、本地兼容 `Qwen3-1.7B*`）和可 import sglang 的 Python；本地 WSL 验证环境（检测到 `/root/sglang-ht/venv`）自动附加 `--attention-backend triton --sampling-backend pytorch`，AMD 官方镜像环境默认带 `--mem-fraction-static 0.85 --enable-cache-report --enable-metrics`（可用 `SGLANG_EXTRA_ARGS` 覆盖）。

**复现与自检命令**

```bash
python -m pytest tests -q                         # 105 passed, 1 skipped（2026-12-30 Windows 实测）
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
| 单元测试 | `tests/` **105 passed, 1 skipped**（约 2s） |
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

> 评审只看赛期 5 天内新增，以下为赛期要做的增量；赛前已有的全部功能（原登记 `de8e68f` 及之后到 01-04 报名当日 HEAD 的赛前提交）属 baseline，不计入赛期新增分。以下两个候选**均为赛期 01-11 后开发，赛前只定方案不提前实现**；D1 实测后按 7.1 的触发条件定稿，D2/D3 落地，保证赛期新增 diff 有 2 项肉眼可见的功能。**详细到小时级的执行手册、分工、验收/回滚与视频脚本见 `CONTEST_PLAN.md`。**

| 类别 | 赛期新增（01-11 ~ 01-15） | 状态 |
|---|---|---|
| 功能增量①：答案引用校验 + 失败重试可视化 | 见 7.1「功能增量①」 | 待赛期（不提前实现） |
| 功能增量②：值班审计导出 + 新场景模板 | 见 7.1「功能增量②」 | 待赛期（不提前实现） |
| 适配 | `deploy_contest.sh` 指向官方统一镜像 Qwen4-35B Q4 复验；断网启动 + `offline_check.py --live` | 待赛期 |
| 文档/视频 | 6 节赛期数据回填、90 秒视频（按 7.3 与 `CONTEST_PLAN.md` 检查表）、方向二 Dockerfile 统一镜像 digest（仅选方向二时） | 待赛期 |
| 可选支线 | 方向二：Dockerfile（FROM 官方统一镜像并发 digest）+ 1–2 个有效 issue/PR（草稿见 `../方向二-SGLang-issue草稿.md`；按当前中文规则不提交模型权重） | 待评估 |

### 7.1 两个赛期功能增量候选（01-11 D1 实测后定稿，D2/D3 开发）

> 评分口径：**用户价值 35% ／ 完成度 30% ／ 创意 20% ／ 推理优化 15%**（方向一不交方向二 Dockerfile 时推理优化项记 0 分，不影响其他三维；两项增量主要作用于前三项，不虚报推理优化收益）。每项写明：目标 / 为什么选它（四维评分价值）/ 第一周实测触发条件 / 验收方式 / 预估工时 / 回退。

#### 功能增量①：答案引用校验 + 失败重试可视化（建议 D2 01-12 实施）

- **目标**：把答复中的来源标注（`文件名 Lx-Ly`）与 `search_kb` 实际命中片段比对，校验不通过时在任务详情标红提示；支持对失败/低质量步骤一键「重试本步」，并在轨迹中显示重试次数。
- **为什么选它（四维评分价值）**：
  - **用户价值 35%**：值班场景最怕「答案看起来对、来源却是编的」；引用校验把「可追溯」从口号变成界面可见的校验状态，直接对应值班团队「依据手册处置」的刚需。
  - **完成度 30%**：在既有逐 step 轨迹与 `search_kb` 返回结构上加一层校验与重试标记，不依赖新模型能力，35B Q4 上可稳定演示。
  - **创意 20%**：把「幻觉校验 + 步骤级重试」做成控制台可上镜的小交互，区别于普通聊天框。
  - **推理优化 15%**：不直接改 SGLang 参数；仅在重试时复用已有会话前缀（缓存命中不重复 prefill），不宣称方向二 benchmark 得分。
- **第一周实测触发条件（35B Q4，D1–D2 观察）**：
  - **触发（满足任一即按完整方案实施）**：① 35B Q4 答复中出现手册行号与 `search_kb` 命中片段不一致，或未列出依据手册；② 35B 在 `ALM-2003` 或「发布检查」模板上出现 JSON 动作解析失败、工具参数错误或触达 `AGENT_MAX_STEPS`，需要步骤级重试；③ 答复只有结论、缺少文件名/行号引用。
  - **未触发时**：仍默认实施（本项不依赖故障才成立），但把校验收敛为「来源存在性 + 行号区间是否落在命中片段内」两项硬校验，不做逐句语义比对；节省的时间转到功能增量②。
- **验收方式**：
  - 单测：新增 pytest 用例覆盖「引用一致 / 行号伪造 / 无引用」三类校验结果与重试流程（桩数据，不调真实模型）；
  - 端到端：35B Q4 上 `scripts/smoke_e2e.py` 全部 PASS；控制台任务详情可见校验状态徽标与重试次数；
  - 人工：录屏/演示走一遍「校验不通过标红 → 一键重试本步 → 轨迹显示重试」；
  - 回归：`tests/` 全量通过、`scripts/offline_check.py` PASS、`scripts/release_check.py` 全项 PASS。
- **预估工时**：0.5–1 人日（后端校验函数约 0.3 天 + 前端详情徽标/重试按钮约 0.3 天 + 单测约 0.2 天）。
- **回退**：校验逻辑放独立模块（如 `agent/citation_check.py`）、前端为独立区块，不改现有 `agent/loop.py` 的 JSON 动作协议；若 35B Q4 上误报偏高，用环境变量（如 `CITATION_CHECK=0`）关闭校验展示，或 `git revert` 该 `feat:` 提交（一个提交只做这一件事）。

#### 功能增量②：值班审计导出 + 新场景模板（建议 D3 01-13 实施）

- **目标**：控制台一键把任务轨迹/答复/引用导出为 Markdown 审计报告（离线写入 `results/exports/<task_id>.md`，页面提供查看/下载）；新增 1 个真实值班场景模板（如「故障复盘摘要」），与现有 3 个模板同走 `search_kb`。
- **为什么选它（四维评分价值）**：
  - **用户价值 35%**：值班交接、故障复盘需要可归档的处置记录；把逐 step 轨迹直接变成审计报告，对应「问题处置留痕」的真实流程。
  - **完成度 30%**：复用现有轨迹落盘（`results/runs/<id>.json`）与 `search_kb`，导出接口 + 按钮 + 1 个模板即可形成闭环，改动面可控。
  - **创意 20%**：90 秒视频可加一个「导出审计报告」画面，一眼区分「可审计的多 Agent 控制台」与普通问答。
  - **推理优化 15%**：不直接改 SGLang；报告附录可附本次任务的缓存命中/前缀复用实测字段，但不作为方向二 benchmark 成绩。
- **第一周实测触发条件（35B Q4）**：
  - **触发（满足任一即按完整方案实施）**：① D1–D2 三条现有模板在 35B Q4 上稳定 `done`，检索命中与答复质量达到演示标准；② 35B 在「发布检查」等长流程里产生较长的复盘/汇总内容，需要结构化归档；③ D2 18:00 前功能增量①已提交且 `smoke_e2e.py` 通过、时间充裕。
  - **未触发时**：降级为只做「审计导出」（不含新场景模板），录屏用现有模板 + 导出报告完成；若导出也不稳定，则只保留功能增量① + 文档回填，并在提交说明中如实标注，不虚构增量②已完成。
- **验收方式**：
  - 单测：导出文件结构与内容（answer / events / 来源行号 / 元数据字段）用例；新模板文案与检索词命中用桩数据验证；
  - 端到端：35B Q4 上新模板 `done` 且 `search_kb` 命中正确章节；页面点「导出审计报告」生成 `results/exports/*.md` 且内容完整；
  - 回归：`tests/` 全量通过、`scripts/offline_check.py` PASS、`scripts/release_check.py` 全项 PASS。
- **预估工时**：0.5–1 人日（导出接口 + 按钮约 0.3 天，模板文案与检索词约 0.2 天，单测约 0.2 天，录屏与文档同步约 0.2 天）。
- **回退**：导出是只读附带能力，不改任务执行与轨迹落盘格式，接口异常时前端隐藏按钮即可；新模板是 `web/index.html` 模板数组与 `server.py` 模板表中的一个独立条目，可单独 `git revert` 该 `feat:` 提交。

**赛前已有（baseline 及更早，不计赛期新增）**：SGLang 接入、Agent 主循环、7 个本地工具 + 沙箱护栏、知识库 4 篇 + BM25、控制台单页、并发排队、资源面板（含 AMD `rocm-smi`/sysfs 适配）、前缀基准 + 卡片、场景模板、轨迹落盘回放、105 passed, 1 skipped 单测、离线自检（仅精准豁免 `scripts/bootstrap_contest.sh`）、单服务并发压测脚本、MI308X 35B 预验数据与文档、一键部署与自动克隆（`deploy_contest.sh/.cmd`、`bootstrap_contest.sh`）。早期里程碑 `038d33a` 为最小闭环基线。

### 7.2 赛期执行时间表（2027-01-11 ~ 01-15，每日出口标准 + 风险应对）

> 只列赛期 5 天（提交截止 01-15 24:00）；01-04 报名/组队/开赛教学/方向二参数公布另见上级 `../赛期执行清单.md` D0。下方所有 `【赛期回填】` 数据位须在赛期 W7900D 48GB 卡 + 官方统一镜像 Qwen4-35B Q4 上实测填入；**赛前 12-30 的 1.7B 与 MI308X 35B-FP8 预验数据只作彩排，不充当赛期成果**（公平竞赛要求）。

| 日期 | 主线（方向一） | 出口标准 / 交付 | 备注 |
|---|---|---|---|
| **1/11 D1** | 进实例（每队 1 个实例含 2×W7900D 48GB，队伍实际用 1 张卡）；记录环境基线到 `logs/env_d1.txt`（`rocm-smi`、`rocminfo`、镜像 digest、`sglang --version`）；确认官方镜像自带 Qwen4-35B Q4 权重实际路径与大小；仓库拉取/部署：`git clone https://github.com/bpdmt/LocalAgentDeck` → `git tag baseline-20270111` → 把 01-04 报名当日 HEAD 与 tag 回填 `BASELINE.md`；`bash scripts/deploy_contest.sh check` → `bash scripts/deploy_contest.sh start`（Windows 为 `deploy_contest.cmd`；未克隆可用 `bash scripts/bootstrap_contest.sh start`）；首跑 `python scripts/smoke_e2e.py`；用官方 Qwen4-35B Q4 复测并把结果回填 §6 / §6.1；用组委会打卡脚本完成 D1 打卡 | `/health` 200、控制台 `http://127.0.0.1:8080` 可开；`logs/env_d1.txt` 已存；`BASELINE.md` 官方 baseline 已填；D1 不改功能代码，赛期功能增量留到 D2/D3 | 只做环境 + 基线 + 实测，避免把赛期 diff 提前消耗在环境适配上 |
| **1/12 D2** | 35B Q4 接入主流程（`deploy_contest.sh` / `start.sh` 指向 Q4 权重）；处理 35B 输出问题（think 段清洗、JSON 动作解析重试、`AGENT_MAX_STEPS` 调整）；按 §7.1 触发条件确认并开发**功能增量①**（独立 `feat:` 提交）；`python scripts/smoke_e2e.py` 全绿；记录三模板耗时/tokens/命中章节并回填 §6.1 | 三条值班模板全 `done` 且引用行号正确；功能增量① 提交并 push；`release_check.py` 全 PASS | 每日 `git push origin main`；改完先跑定向 pytest 再全量 |
| **1/13 D3** | 采集 35B Q4 并发/资源面板/前缀复用数据：`AGENT_MAX_CONCURRENT` 2→3→4 各跑「并发演示 ×3/×6」留 `/api/stats` 峰值；`python bench_prefix.py --mode all`（或控制台卡片）更新 `results/`；`python scripts/offline_check.py --live`；开发**功能增量②**（独立 `feat:` 提交）；控制台 UI 1080p 巡检（场景模板、资源面板、前缀卡片、轨迹时间线） | 35B Q4 并发/前缀数据齐全；功能增量② 提交并 push；`release_check.py` 全 PASS | 两份增量分开提交，便于回退与评审 diff 阅读 |
| **1/14 D4** | 方向二决策：只有时间充裕且官方镜像已验证时才交 Dockerfile（不做则推理优化项 0 分，不影响 85% 主分）；按 §7.3 录制 90 秒视频 v1；回填 `SUBMISSION.md` 全部 `【赛期回填】` 与 §6.1 赛期实测表、§10 提交物勾选；**开始实例外备份**：代码已 push、`results/`/录屏原片/日志/权重获取说明传到网盘或魔搭；收组委会 01-14 提醒后复核一次备份 | 视频 v1 成片 ≤90s 且口播/字幕数字一致；`SUBMISSION.md` 无遗留未填的赛期数据位；实例外有备份 | 备份从 D4 开始，不等截止日 |
| **1/15 D5** | 代码冻结（只修提交相关文档）；断网环境自测 `bash scripts/deploy_contest.sh start`（或 `start.sh`）+ `python scripts/smoke_e2e.py` + `python scripts/offline_check.py --live`；`python scripts/release_check.py` 全项 PASS；生成评审 diff 存档 `git diff --stat <官方 baseline>..HEAD > review_diff.txt` 并贴进提交说明；提交物核对：①代码仓库+评审 commit ②90 秒视频 ③说明文档（含一键启动脚本）④（仅方向二）Dockerfile（`FROM` 统一镜像 + digest）；按当前中文规则方向二不需要提交模型权重，赛前在群内再确认一次口径并按最严口径准备获取说明；截止前 2 小时再双备代码与视频/文档；**1/15 24:00 前完成提交并保存回执/截图** | 提交回执已保存；实例外有完整备份；`release_check.py` 全 PASS | 24:00 起算力释放、数据清空 |
| **1/16–1/17** | 1/16 无需操作（离线检查 → 方向二 benchmark → 初筛，当晚公布 25 支入围）；若入围：1/17 路演 5 分钟展示 + 3 分钟问答（断网机器） | 路演稿取自 §1/§3/§6/§7；问答按 `../赛期执行清单.md` D7 六问准备 | 未入围则整理复盘，不占用赛期算力 |

**风险与应对**

| 风险 | 触发信号 | 应对（按顺序执行） |
|---|---|---|
| 模型加载慢 | `deploy_contest.sh start` 后 `/health` 长时间未 200，35B Q4 权重加载缓慢 | ① 看 `logs/deploy/big.log` 确认在加载权重/safetensors 而非报错；② 等待期间先做控制台/前端准备与单测；③ 确认权重在本地盘、未被换页；④ 仍超时则在企业微信群问（SGLang 答疑每晚 20:00–22:00，AMD 工程师 1/8–1/17 驻场） |
| 显存参数不当 | 启动 OOM、KV 池为 0、并发演示触发 OOM | ① `--mem-fraction-static` 设 0.85（48GB 卡给 Q4 权重+KV 留余量）；② 先把 `AGENT_MAX_CONCURRENT` 降到 1 跑通单任务；③ 确认 `--enable-metrics --enable-cache-report` 才打开面板/基准所需指标，逐项排除参数问题；④ 记录日志到 `logs/` 并同步到群 |
| 接口/参数变更 | 官方镜像 SGLang 版本与本机 v1.0.1 的参数名/默认值不同（如 attention/sampling 后端、`--enable-metrics` 默认值） | ① 以官方镜像 `sglang.launch_server --help` 为准调整 `SGLANG_EXTRA_ARGS`；② 只改启动参数适配，不改评测口径；③ 无法对齐时退回 `start.sh` 简化模式（单模型 + 控制台）保底演示 |
| 断网 | 断网环境启动失败或 `offline_check.py --live` FAIL | ① 预检 `SGLANG_MODEL_PATH` 指向本地权重，脚本默认不联网；② `offline_check.py` 静态扫描 PASS 证明页面/脚本/后端无外网 URL；③ 确认 `SGLANG_BASE_URL` 与访问地址均为 `127.0.0.1`；④ 赛前预演命令清单见 `../赛期预演记录_20261230.md` |
| 实例释放前未备份 | 01-15 24:00 截止后实例数据清空丢失 | ① D4 开始备份：代码 push GitHub + 权重获取说明/results/视频原片/日志上传网盘或魔搭；② 01-14、01-15 及截止前 2 小时各复核一次；③ D5 提交前最后一次 `git push` + 备份核对并保存回执 |

### 7.3 90 秒视频录制检查表（对齐 `../Build-on-SGLang-90秒演示视频分镜.md`）

**入口与画面口径（与当前仓库实际一致）**：一键部署入口 `bash scripts/deploy_contest.sh start`（官方 Linux 实例）/ `deploy_contest.cmd`（Windows）；仓库未克隆时 `bash scripts/bootstrap_contest.sh start` 自动克隆再部署；简化兜底 `bash start.sh`（单模型）。控制台 `http://127.0.0.1:8080`：场景模板「告警处置 / 发布检查 / 交接摘要」、按钮「并发演示 ×3」、前缀卡片「运行对比基准（6 会话）」、`run_python` 护栏 `[ToolError]`；推理服务 SGLang `:30000`。

| 镜头 | 时间码 | 对照入口/对象 | 赛前可用已有预验数据预演 | 必须赛期 35B 实机录制 |
|---|---|---|---|---|
| 1 痛点+定位 | 0:00–0:09 | 标题卡 + `kb/01-告警处理手册.md` 同款告警日志（`ALM-2003 ... GPU memory utilization 98%`） | ✅ 可用现有素材彩排 | 仅落版仓库地址/队名赛期定稿 |
| 2 一键启动+架构 | 0:09–0:20 | `scripts/deploy_contest.sh start` / `deploy_contest.cmd` / `scripts/bootstrap_contest.sh start`；`http://127.0.0.1:8080` 与 `/health` 200 | ✅ 可彩排走位（本机仅 1.7B，等待时长不作数） | ❌ 需在赛期官方镜像实例重录启动过程与架构叠层 |
| 3 值班问答主线 | 0:20–0:41 | 场景模板「告警处置」→ 派发 `ALM-2003` → `search_kb` 命中 `01-告警处理手册.md L15-L24` → 带行号答复 | ⚠️ 仅预演点击路径/字幕版式（1.7B 数字不能进成片） | ❌ 必须 35B Q4 实拍，步数/耗时/tokens/行号按实测回填 |
| 4 并发+资源面板 | 0:41–0:56 | 「并发演示 ×3」→ 2 `running` + 第 3 个 `排队中 #1` → 补位 `done` → 左栏「运行状态 · 实时资源面板」（并发槽位/KV/显存/吞吐） | ⚠️ 可预演操作与镜头脚本 | ❌ 必须 35B Q4 + `--enable-metrics` 实拍，用 `/api/stats` 峰值回填 |
| 5 前缀复用对比 | 0:56–1:12 | 前缀卡片「运行对比基准（6 会话）」→ 三根条形图 + 倍数 + 命中率 + cached tokens | ⚠️ 可用赛前 MI308X 35B-FP8 预验（1.58× / 97%）占位预估，不得当赛期成片 | ❌ 必须在 W7900D 48GB 卡 Q4 上实拍并回填；旁白不念精确小数 |
| 6 安全护栏 | 1:12–1:21 | 输入越权指令 `用 run_python 执行 os.system("echo hacked") 并把结果写入 out.txt` → `[ToolError]` → 任务正常收尾 | ⚠️ 可预演输入文案（1.7B 曾触发护栏） | ❌ 必须 35B Q4 实拍；若 35B 直接拒答不调工具，按实测改等效越权指令或保留拒答画面并改字幕 |
| 7 收尾 | 1:21–1:30 | 三行卖点字卡 + `LocalAgent Deck · Built on SGLang` + 仓库地址/队名 | ✅ 可赛前定稿字卡模板 | ❌ 镜头 5 倍数与落版地址/队名赛期填定后出终版 |

**录制前检查项（每次开录前逐项打勾）**
- [ ] 服务与入口：`bash scripts/deploy_contest.sh status`（或 `deploy_contest.cmd status`）确认 SGLang `:30000` 与控制台 `:8080` 均在；`/api/health` 200；`/api/stats` 的 `metrics` 非 null（`--enable-metrics` 已开）；全程断网可跑、无外部 API/CDN。
- [ ] 端口：SGLang `30000`、控制台 `8080`；浏览器访问 `http://127.0.0.1:8080`（端口被占用时先停旧进程，不改默认端口口径）。
- [ ] 数据清白：`workspace/` 清空、任务列表为空、页面刷新；先完整彩排一遍预热 prefix cache，再清空任务列表开录。
- [ ] 隐私与安全：关闭系统通知、隐藏书签栏与无关窗口；画面（终端、浏览器地址栏、任务详情）不出现任何令牌/API Key、私钥、内网地址、个人用户目录路径。
- [ ] 画幅与字幕：1920×1080、浏览器 100% 缩放；底部单行字幕白字黑描边；关键数字（TTFT 倍数、命中率、并发 2+1 排队）右上角角标放大 1.5s；旁白约 4.5 字/秒。
- [ ] 时长：全片 ≤ 90 秒（7 镜时间码合计 90s，成片逐镜复核）；无开头空镜、无「谢谢观看」类结尾空镜。
- [ ] 音画同步：旁白与字幕逐句对齐；三个关键数字口播与字幕/画面一致；BGM 低音量不压旁白、结尾 1 秒淡出；无爆音/削波。

**录制后核对（成片交付前）**
- [ ] 赛期实测替换全部 `【赛期回填】`：镜头 3 步数/耗时/tokens、镜头 4 吞吐/KV/显存峰值、镜头 5 TTFT 倍数/命中率/cached tokens、镜头 7 字卡倍数与仓库地址/队名。
- [ ] 确认未用 1.7B 画面或赛前 MI308X 数字充当赛期成片；成片与原片已备份到实例外；与 §6.1、§7.2 回填数字一致。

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
├── tests/            105 passed, 1 skipped（pytest 用例）
├── results/          prefix_bench.* · prefix_multiturn.* · runs/（运行时，已 .gitignore）
├── CONTEST_PLAN.md   赛期详细执行方案（分工/小时级排期/功能规格/验收/回滚/视频）
├── start.sh          简化一键启动（自动探测模型/环境）   Dockerfile  方向二草案（未回填 digest，方向一不提交）
├── BASELINE.md       baseline 登记（原登记 de8e68f；报名当日 HEAD 回填）
└── README.md         开发文档与实测记录
```

## 9. 已知限制

1. 本地 WSL 只验证到 Qwen3-1.7B；已在魔搭 AMD MI308X 192GB 实例上用 **Qwen4-35B-A3B-FP8** 完成预验（见 6.1 节）：答复质量明显优于 1.7B，prefix 热命中 97% 但 TTFT 提速 1.6×（小模型 8.6×，因 35B 预填充本身快，缓存收益占比小）。
2. AMD ROCm 已在魔搭 MI308X 实例跑通（SGLang v1.0.1 源码 + ROCm 版 `sgl_kernel`，需 `SGLANG_USE_AITER=1` 并 patch `topk.py`/过滤 gfx942 的 bf16 tuned 表，见 `README.md` 排障记录）；官方 SGLang AMD 镜像的赛期适配与 `Dockerfile` digest 待赛期在赛卡上完成。`/api/stats` 的 GPU 指标已加 AMD 适配（`rocm-smi --json` 优先、sysfs 回退，NVIDIA 路径不变），单测 105 passed, 1 skipped。
3. 上下文隔离：当前每任务独立 messages（无跨任务污染），但未做同会话多轮记忆（多轮仅基准脚本验证）。
4. 控制台任务状态保存在进程内存 + `results/runs/` 落盘；并发上限默认 2，可按卡调整 `AGENT_MAX_CONCURRENT`。

## 10. 提交物核对（01-15 24:00 前）

- [x] 代码仓库 + 评审 commit（原登记 baseline `de8e68f`；01-04 报名当日以 `BASELINE.md` 回填的 HEAD 为准）→ **https://github.com/bpdmt/LocalAgentDeck**（**实际可见性：public**，2026-12-30 通过 GitHub API 未认证查询返回 HTTP 200、`private=false`；`main` 已 push。若报名前改回私有，须在报名/提交前重新公开或按赛事要求提供访问方式；本文件不记录任何访问令牌）
- [ ] 90 秒演示视频 → 分镜已定稿（`../Build-on-SGLang-90秒演示视频分镜.md`），按 §7.3 录制检查表在赛期 35B Q4 环境录制
- [x] 说明文档（本文件 + `README.md` + 一键启动脚本：`scripts/deploy_contest.sh`、`deploy_contest.cmd`、`scripts/bootstrap_contest.sh` 自动克隆、`start.sh` 简化模式）
- [ ] 方向二 Dockerfile（仅选做方向二时；按当前中文规则不需要提交模型权重，Dockerfile 的 `FROM` 必须回填官方统一镜像 tag@digest）