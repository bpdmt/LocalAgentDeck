# LocalAgent Deck · 赛期详细执行方案（2027-01-11 ~ 01-15）

> 适用赛道：Build on SGLang 线上黑客松 · **方向一（Agent / 垂类应用，85%）**；方向二（推理优化，15%）为可选支线。
> 基准口径：2027-01-04 报名当日 HEAD 为官方 baseline（登记在 `BASELINE.md`）；**01-11 之前只做方案与预演，不把赛期功能提前写进仓库**；01-11 之后新增的代码、数据、文档与视频才计入赛期成果。
> 配套文档：`SUBMISSION.md`（提交说明）、`BASELINE.md`（baseline 登记）、`scripts/deploy_contest.sh` / `bootstrap_contest.sh` / `start.sh`（一键部署）、`../Build-on-SGLang-90秒演示视频分镜.md`（分镜底稿）。

---

## 1. 目标与评分策略

| 评分维度 | 权重 | 赛期主攻点 | 可验证证据（提交物内） |
|---|---:|---|---|
| 用户价值 | 35% | 研发值班「告警处置 → 轨迹审计 → 报告导出」闭环；引用可校验、失败可重试 | 模板实拍答复带手册行号；引用校验徽标；审计导出 Markdown；人工翻手册 vs 控制台耗时对比（真实计时） |
| 完成度 | 30% | 官方镜像 + Qwen4-35B Q4 一键启动；断网可运行、重启可回放；单测/离线/端到端全 PASS | `logs/env_d1.txt`、`results/verify_report*.md`、`results/runs/*.json`、pytest 输出、`offline_check.py --live` |
| 创意 | 20% | **引用校验 + 失败重试可视化**（增量①）与**值班审计导出 + 新模板**（增量②）；前缀缓存复用卡片 | 控制台实拍、对应 `feat:` commit、`review_diff.txt`、90 秒视频 |
| 推理优化 | 15% | 默认不交方向二（不影响 85% 主分）；仅当 D4 前时间充裕且官方统一镜像 digest 已确认时，补 Dockerfile（固定 Qwen4-35B Q4，不改模型/量化/剪枝） | 方向二 Dockerfile（`FROM` 官方镜像 tag@digest）；不虚构 benchmark |

**赛期原则**
1. **D1 只做环境、baseline 和实测**，不写功能代码；功能增量从 D2 开始，按独立 `feat:` 提交，方便评审看 diff 和回退。
2. **每天可演示**：17:30 前必须把当天改动推到 `origin/main`，并让 `scripts/smoke_e2e.py` 能跑；宁可少做功能，不留半成品过夜。
3. **数据真实**：赛前 1.7B 和 MI308X 35B-FP8 预验数据只作彩排，不写进赛期实测表；所有 `【赛期回填】` 必须来自 W7900D 48GB + 官方镜像 Qwen4-35B Q4。
4. **断网合规**：运行时只用本机 SGLang；页面/后端无 CDN/外部 API；唯一保留的 GitHub URL 在 `scripts/bootstrap_contest.sh` 自动克隆分支，默认不访问。

---

## 2. 赛前 D0（01-04 报名日）必做清单

- [ ] 进官方企业微信群/赛事群，确认 01-04 报名截止时间、组队名单（3–5 人，队长 RC 账号）、全员 ADP ID。
- [ ] 报名当日拉取最新 `main`，把 `git rev-parse HEAD` 填进 `BASELINE.md`「官方 baseline」；如流程允许打 tag `baseline-20270104` 并推送（不要改动历史）。
- [ ] 听/读《开赛教学》，记录：官方统一镜像名/tag/digest、Qwen4-35B Q4 在实例内的实际路径与大小、D1 打卡/提交入口、方向二 benchmark 与是否交权重的最新口径。
- [ ] 确认实例网络策略：能否 `git clone github.com/bpdmt/LocalAgentDeck`；若不能，提前准备离线 bundle（`git bundle create LocalAgentDeck.bundle --all`）放本地，赛期带进实例。
- [ ] 本地做一次「只读彩排」：`bash scripts/deploy_contest.sh check`、`bash scripts/test_deploy_mock.sh`（WSL）、`python -m pytest tests -q`、`python scripts/offline_check.py`；确认 102 passed, 1 skipped 与 7/7 PASS。
- [ ] 建赛期协作约定：主分支保护（只允许队长合并/或约定谁推）、提交前缀 `feat:/fix:/docs:/test:`、每日 17:30 前推送、一个提交只做一件事。

---

## 3. 团队分工（1 人 / 3–5 人两套配置）

### 3.1 3–5 人配置

| 角色 | 人数 | 赛期职责 | 主要文件/范围 |
|---|---:|---|---|
| 队长 / 集成 | 1 | 环境基线、排期、合并推送、发布判定、提交物与备份 | `BASELINE.md`、`SUBMISSION.md`、`scripts/release_check.py`、git 合并 |
| 后端 / Agent | 1–2 | 增量①引用校验与重试、`agent/`、`server.py` 接口、单测 | `agent/citation_check.py`、`agent/loop.py`、`agent/tools.py`、`server.py`、`tests/` |
| 前端 / 体验 | 1 | 控制台徽标、重试按钮、审计导出入口、模板入口、1080p 巡检 | `web/index.html` |
| 测试 / 数据 | 1 | 每天回归（pytest/offline/smoke/release_check）、35B Q4 实测记录、回填 `results/` | `results/`、`scripts/smoke_e2e.py`、`scripts/offline_check.py` |
| 视频 / 文档 | 0–1 | 90 秒分镜、录屏、字幕、提交说明回填 | 上级 `Build-on-SGLang-90秒演示视频分镜.md`、`SUBMISSION.md` |

### 3.2 单人配置（降级顺序）

按优先级串行：**P0 环境+基线+实测 → P0 增量①（引用校验优先，重试做任务级/失败可视化）→ P1 增量②（审计导出优先，新模板其次）→ P1 数据回填 → P0 视频 → P2 方向二**。任何一天 18:00 前未完成当日 P0，砍掉 P1 而非熬夜返工。

---

## 4. 赛期环境与命令基线（D1 直接照抄）

**已知环境**：每队 1 个实例含 2 张 AMD Radeon PRO W7900D 48GB（1 张跑 AMD 预置 Local Agent，队伍只能用另 1 张 48GB）、100GB 内存、约 300GB 本地盘、25GB 持久盘；官方统一 SGLang 镜像自带 Qwen4-35B Q4；评测断网、不能外接 API。

```bash
# 0) 记录环境（保存到 logs/env_d1.txt）
mkdir -p logs
{ date -Is; uname -a; rocm-smi --showproductname --showmeminfo vram 2>&1 | head -80; rocminfo 2>&1 | head -80; python3 --version; } > logs/env_d1.txt 2>&1
# 记录镜像/SGLang 版本（按官方镜像实际 python 路径调整）
which python3; python3 -c "import sglang,sys; print(sys.executable); print(getattr(sglang,'__version__','?'))" >> logs/env_d1.txt 2>&1

# 1) 取代码并登记 baseline
git clone https://github.com/bpdmt/LocalAgentDeck.git
cd LocalAgentDeck
git log --oneline -5
# 报名当日官方 baseline 已登记在 BASELINE.md；赛期起点另打本地 tag 方便 diff
git tag -f contest-start-20270111
# 2) 官方模型路径确认（优先看 /models、/root/models、/mnt/workspace/models、/data/models；start.sh 也会自动扫）
ls -lh /models /root/models /mnt/workspace/models 2>/dev/null | head -50
# 3) 部署链路自检（不启动）
bash scripts/deploy_contest.sh check
# 4) 启动（主模型 Q4 + 小模型 + 控制台；路径按官方《开赛教学》替换）
BIG_MODEL_PATH=/models/Qwen4-35B-Q4 SMALL_MODEL_PATH=/models/Qwen3-1.7B \
  bash scripts/deploy_contest.sh start
bash scripts/deploy_contest.sh status
# 5) 健康检查与端到端
curl -s http://127.0.0.1:30000/health
python3 scripts/smoke_e2e.py
python3 scripts/offline_check.py --live
```

**兜底入口**：未克隆时可在实例上运行 `bash scripts/bootstrap_contest.sh start`（自动克隆到 `~/LocalAgentDeck`，绝不删除已有非空目录）；只起单模型可用 `SGLANG_MODEL_PATH=/models/Qwen4-35B-Q4 bash start.sh`；控制台单独接入可用 `NO_LLM=1 SGLANG_BASE_URL=http://127.0.0.1:30000/v1 bash start.sh`。

**关键环境变量**：`BIG_MODEL_PATH` / `SMALL_MODEL_PATH` / `SGLANG_MODEL_PATH`、`BIG_EXTRA_ARGS` / `SGLANG_EXTRA_ARGS`、`ENABLE_SMALL=0`、`START_CONSOLE=0`、`AGENT_MAX_CONCURRENT`（先 2，D3 再试 3/4）、`AGENT_MAX_STEPS`（默认 8，35B 长流程可调 10）、`AGENT_MAX_TOKENS`（默认 512）、`SGLANG_TIMEOUT`（默认 180）、`SGLANG_MEM_FRACTION`（默认 0.85）。

---

## 5. 逐日排期（小时级 + 出口标准）

> 时间均为北京时间；每天 17:30 推送，18:00 前跑完当日回归；晚上只做记录/备份/补文档，不引入大改动。D1 打卡/提醒以组委会通知为准。

### D1 · 01-11（周日）环境基线日：只跑通、只记录、不改功能

| 时段 | 事项 | 产出/命令 |
|---|---|---|
| 09:00–10:30 | 进实例，记录硬件/镜像/SGLang/模型路径/磁盘；确认网络与 GitHub 可达或使用 bundle | `logs/env_d1.txt`；仓库就位 |
| 10:30–12:00 | `deploy_contest.sh check/start/status` 跑通；处理官方镜像 Python/模型路径差异；验证 48GB 卡只占预期显存 | `logs/deploy/*.log`；`/health` 200；控制台可打开 |
| 12:00–13:00 | 午休/让模型服务保持运行；准备测试脚本 | — |
| 13:00–15:00 | 首轮 `smoke_e2e.py` + `offline_check.py --live`；跑三条场景模板，记录步数、耗时、tokens、命中章节；记录并发演示 ×3 与资源面板指标 | `results/verify_report*.md` 初稿；原始终端日志 |
| 15:00–16:30 | 刷新 `results/` 基准（`bench_prefix.py --mode all` 或控制台卡片）；把真实数字回填 `SUBMISSION.md` §6/§6.1 | `results/prefix_*.md`、`results/verify_report.md` |
| 16:30–17:30 | 核对 `BASELINE.md` 官方 baseline；确认 `git status` 只有预期数据文件；提交 `docs: contest D1 baseline and 35B-Q4 measurements` 并 push；完成 D1 打卡 | 1 个 `docs:` 提交 + 打卡记录 |
| 17:30–18:00 | 每日站会（5 分钟）：记录阻塞、明日分工；实例外备份 `results/` 与 `logs/env_d1.txt` | 备份目录/网盘 |

**D1 出口**：官方实例上 `deploy_contest.sh start` 成功、控制台 `:8080` 可访问、`smoke_e2e.py` PASS、`offline_check.py --live` PASS、Q4 实测数据已回填；**功能代码零改动**。

### D2 · 01-12（周一）增量①：引用校验 + 失败重试可视化

| 时段 | 事项 | 产出/命令 |
|---|---|---|
| 09:00–09:30 | 热身：确认服务健康；拉最新 `main`；看昨日遗留问题 | `/api/health`、`/api/stats` |
| 09:30–10:30 | 后端增量①：新增纯函数模块 `agent/citation_check.py`（输入 answer + search_kb 命中片段，输出来源存在性/行号区间/状态）；在 `run_task` 结束时生成 `citation_check` 字段并落盘 events | 新模块 + 单测桩数据 |
| 10:30–12:00 | 前端增量①：任务详情显示「引用校验」徽标（通过/无引用/行号不符）、命中行高亮；失败步骤（parse_error/tool_error）显示重试次数；提供「重试本任务」按钮（`POST /api/tasks/{id}/retry`，生成关联 `retry_of` 的新任务） | `web/index.html`、`server.py`、接口单测 |
| 12:00–13:00 | 午休 | — |
| 13:00–14:30 | 35B Q4 上验证真实答复中的引用格式（文件名 + `Lx-Ly`），修解析容错；跑三类模板确认校验不误报 | 3 条真实任务结果 |
| 14:30–16:00 | 跑新增单测 + 全量 pytest；跑 `smoke_e2e.py`（将引用校验与重试纳入断言/报告）；处理回归 | pytest 全绿、verify_report 更新 |
| 16:00–17:30 | 整理增量① `feat:` 提交（后端/前端/测试拆 1–3 个提交，每个可独立回退）；推送；开始写 D2 记录 | push 成功、提交列表 |
| 17:30–18:00 | 回归 `offline_check.py`、`release_check.py`；实例外备份 | 全 PASS + 备份 |

**D2 出口**：功能增量①可用、有单测、有 35B Q4 实拍截图/录屏素材；三条模板全 `done`；`release_check.py` 全 PASS。**若 15:00 仍未打通引用解析**：只保留「徽标展示 + 任务级重试」，砍掉行内高亮，保证提交可回退。

### D3 · 01-13（周二）增量② + 数据采集日

| 时段 | 事项 | 产出/命令 |
|---|---|---|
| 09:00–10:00 | 巡检昨日提交与服务；确认实例外备份可用 | `/api/stats`、备份校验 |
| 10:00–12:00 | 后端增量②：`GET /api/tasks/{id}/export` 生成 Markdown 审计报告并写入 `results/exports/<id>.md`（含 instruction/answer/events/引用校验/usage/时间戳）；新增「故障复盘摘要」场景模板（含具体检索主题词） | 接口 + 模板 + 单测 |
| 12:00–13:00 | 午休 | — |
| 13:00–14:30 | 前端增量②：任务详情「导出审计报告」按钮、报告预览/下载；新模板按钮；1080p 巡检（布局、长文本换行、明显错位/对比度） | `web/index.html` |
| 14:30–15:30 | 采集 35B Q4 并发数据：`AGENT_MAX_CONCURRENT=2/3/4` 各跑并发演示，记录峰值显存/KV/吞吐与成功/排队情况；刷新 `bench_prefix.py --mode all` | `results/concurrency_check*`、`prefix_*`、实测表 |
| 15:30–16:30 | 新模板 + 审计导出 35B Q4 端到端验证；`smoke_e2e.py` 扩展或补脚本并跑通；全量 pytest | verify_report、pytest 全绿 |
| 16:30–17:30 | 增量②独立 `feat:` 提交并 push；仓库外备份；准备 90 秒录屏脚本与素材 | push、素材目录 |
| 17:30–18:00 | `offline_check.py`、`release_check.py` 回归；确认 `review_diff` 可读 | 全 PASS |

**D3 出口**：增量②可用且可演示；35B Q4 并发/前缀/显存数据齐全；两条增量在 `git log baseline..HEAD` 中清晰可见；无未提交半成品。

### D4 · 01-14（周三）录屏、回填与备份日

| 时段 | 事项 | 产出/命令 |
|---|---|---|
| 09:00–10:00 | 代码只做必要修 bug；`git status` 清理；冻结当天功能范围 | 干净工作区 |
| 10:00–12:30 | 按 `SUBMISSION.md` §7.3 + 本文件 §9 录 90 秒视频 v1：清空 workspace/任务列表、清浏览器隐私信息、1920×1080、预热 prefix cache 后重录 | 视频原片 + 字幕/旁白稿 |
| 12:30–13:30 | 午休/剪辑 v1 | 成片 v1 ≤ 90s |
| 13:30–15:30 | 回填全部 `【赛期回填】`（§6/§6.1 实测、并发、前缀、视频截图数字、§10 提交物勾选）；核对数字与原始 `results/` 一致 | `SUBMISSION.md` 无遗留空位 |
| 15:30–16:30 | 方向二决策：仅当官方镜像 digest 已确认、D1–D3 主线全部完成且余 3 小时以上，才更新 `Dockerfile` 并做最小构建验证；否则在提交说明写明「本次不申报方向二」 | 决策记录；Dockerfile 不提交或已回填 |
| 16:30–17:30 | 全量回归：pytest、`offline_check.py`（静态 + live）、`smoke_e2e.py`、`release_check.py`；生成 `review_diff.txt` | 全 PASS + diff 存档 |
| 17:30–18:00 | 实例外备份代码、results、录屏原片、日志、文档；核对 01-14 组委会提醒 | 备份校验通过 |

**D4 出口**：90 秒成片 v1 完成；`SUBMISSION.md` 赛期数据齐全；方向二决策已记录；实例外完整备份。

### D5 · 01-15（周四）冻结、双检与提交日

| 时段 | 事项 | 产出/命令 |
|---|---|---|
| 09:00–11:00 | 代码冻结（只改提交相关文档/明显错字）；在**断网模式**下重跑：`deploy_contest.sh start`（或 `start.sh`）+ `smoke_e2e.py` + `offline_check.py --live`；确认无外部请求依赖 | 断网测试记录 |
| 11:00–12:30 | 最终视频 v2：按 D4 反馈只做剪辑/字幕修正，不改未实测的数据；与 `SUBMISSION.md` 逐项对数字 | 终版视频 ≤90s |
| 12:30–13:30 | 午休 | — |
| 13:30–15:30 | 提交物核对四件套：①仓库 + 评审 commit（`origin/main` 同步、工作区干净）②90 秒视频 ③说明文档（含一键启动脚本）④仅方向二时的 Dockerfile；生成最终 `review_diff.txt`、`git log --oneline baseline..HEAD` | 提交材料目录 |
| 15:30–18:00 | 提交预演：按官方入口上传/填表，保存回执/截图；网盘/本地/实例外双备份；若页面要求填写 commit 填 `git rev-parse HEAD` | 提交回执 |
| 18:00–22:00 | 只做只读复核：仓库可访问、视频可播放、脚本可 `bash -n`、文档无密钥/隐私；22:00 前完成最终提交（**规则截止 24:00，绝不等最后一刻**）；24:00 后实例释放清空 | 提交完成 |

**D5 出口**：四件套（或方向一三件套）已提交并保存回执；实例外有完整备份；`review_diff.txt` 可复核。

### 1/16–1/17（赛后）

- 1/16：离线检查 + 方向二 benchmark + 初筛（无需操作，保持手机/群消息畅通；如入围会通知）。
- 1/17：若入围，5 分钟路演 + 3 分钟问答（断网机器）。路演稿按 `SUBMISSION.md` §1/§3/§6/§7 + 本方案 §1/§6 准备；问答重点准备：为什么不用外部 API、沙箱怎么防越权、prefix cache 真实收益、赛期增量 vs baseline 分界、D1 数据真实性。

---

## 6. 两个赛期功能增量详细规格

> 两项均为**01-12 之后开发**，赛前只写方案；每项独立模块/独立提交/独立回退；不修改现有 Agent JSON 协议、不替换 SGLang 模型与量化。

### 6.1 增量①：答案引用校验 + 失败重试可视化（D2）

**目标**：让值班答复的「来源可追溯」在界面和任务数据里可验证；对失败步骤/任务可一键重试并看到次数。

**后端设计（最小侵入）**
- 新增 `agent/citation_check.py`：`check_citations(answer: str, kb_hits: list[dict]) -> dict`，返回：
  `{"status": "pass|no_citation|mismatch", "citations": [{"file": str, "line_start": int, "line_end": int, "valid": bool}], "checked_at": ...}`。
  校验规则：至少 1 处「`文件名 Lx-Ly`」；文件名存在于 `kb_hits`；行号区间落在对应命中片段 `[start,end]` 内。解析失败/无命中给 `no_citation`/`mismatch`，不抛异常。
- `agent/loop.py`：收集每轮 `search_kb` observation 对应的命中片段（结构化保存在事件里或局部变量）；任务结束时调用 `check_citations`，把结果放进返回字典与落盘 JSON 的 `citation_check` 字段；对已有 `parse_error`/`tool_error` 事件补充 `retry_no` 计数字段（第几次重试）。
- `server.py`：任务详情接口原样返回 `citation_check` 和 `retry_no`；新增 `POST /api/tasks/{id}/retry`：复制 instruction 新建任务，记录 `retry_of=<原 id>`，重新走队列；原任务不存在返回 404。
- **降级方案**：若真实 35B 答复引用格式不稳定，只保留「来源存在性校验 + 任务级重试」，不做行号区间比对；`citation_check` 状态仍真实反映 `pass/no_citation/mismatch`。

**前端设计**
- 任务详情顶部「引用校验」徽标：绿色「引用通过」/ 黄色「未标来源」/ 红色「行号不符」；点击可展开引用列表。
- 轨迹时间线中失败步骤显示「重试 #n」；任务详情提供「重试本任务」按钮，生成的新任务标注「重试自 #原id」。
- 不改现有布局骨架；样式沿用现有单页 CSS 变量；无外部字体/CDN。

**验收用例（pytest 桩数据 + 35B Q4 实拍）**
1. `answer` 含正确 `01-告警处理手册.md L15-L24` 且命中区间覆盖 → `pass`；
2. 文件名正确但行号落在区间外 → `mismatch`；
3. 答复无任何来源标注 → `no_citation`；
4. `search_kb` 未命中或 `final_answer` 无引用不崩溃；
5. 重试接口创建关联任务且 `retry_of` 正确；失败步骤事件 `retry_no` 递增；
6. 35B Q4 三条模板实跑：徽标状态与人工核对一致；录屏展示一次「校验不通过 → 重试任务 → 通过」或真实 `no_citation` 展示（不摆拍假数据）。

**回退**：校验是独立模块 + 任务结果附加字段；前端为独立区块；异常时 `CITATION_CHECK=0` 关闭徽标展示或整体 `git revert` 该 `feat:` 提交，不影响原有问答与轨迹。

### 6.2 增量②：值班审计导出 + 新场景模板（D3）

**目标**：把任务轨迹/答复变成可归档的值班审计报告；新增 1 个值班场景模板，让演示从「问答」升级为「处置留痕」。

**后端设计**
- `GET /api/tasks/{id}/export`：从内存任务或 `results/runs/<id>.json` 读取，生成 Markdown 文本；同时写 `results/exports/<id>.md`（运行时目录，不提交 git；可在 `.gitignore` 加 `results/exports/`）。
- 报告固定结构：标题（任务 id/时间/模板）、原始指令、最终答复、引用校验结果（若增量①已上线）、逐 step 轨迹（时间、action、关键 args/observation 摘要）、usage/耗时、附录（提示：本报告由本地 SGLang 离线生成）。
- 新模板「故障复盘摘要」：instruction 示例——「根据本次 ALM-2003 告警处置记录，生成故障复盘摘要：时间线、根因、处置动作、后续改进项，并标注依据手册章节与行号」；检索主题词明确写入模板，确保 `search_kb` 命中 `01-告警处理手册.md` 与 `04-常见故障案例.md`。
- 导出接口只读，不修改任务状态；任务不存在返回 404；文件写入失败不阻塞接口返回（响应标注实际保存路径）。

**前端设计**
- 任务详情新增「导出审计报告」按钮：调用导出接口，展示/下载 Markdown（使用浏览器本地 blob 或返回文本，不引入外部库/CDN）。
- 场景模板行新增「故障复盘摘要」按钮，与现有三模板同样派发。
- 1080p 巡检：新增按钮不挤压现有布局；报告长文本可滚动/换行。

**验收用例**
1. 对已完成任务导出：200，包含 instruction/answer/至少 1 条 events 摘要/usage；文件落盘 `results/exports/<id>.md`；
2. 对不存在 id：404；
3. 导出不修改原任务 `status/events`；
4. 新模板文案包含检索主题词；桩数据或 35B Q4 实跑 `search_kb` 命中正确手册/案例章节；
5. 全量回归通过、`offline_check.py` PASS（导出页面无外链）。

**回退**：导出是独立只读接口 + 独立按钮；新模板是模板数组里的独立条目，可单独 `git revert` 该 `feat:` 提交，不影响原三模板。

---

## 7. 数据采集与评分证据矩阵

| 证据 | 采集时机 | 命令/来源 | 存放 | 对应维度 |
|---|---|---|---|---|
| 环境基线 | D1 | `rocm-smi`/`rocminfo`/镜像/SGLang 版本 | `logs/env_d1.txt` | 完成度 |
| 一键部署链路 | D1/D5 | `deploy_contest.sh check/start/status`、`offline_check.py --live` | 终端记录、`results/verify_report*.md` | 完成度 |
| 三模板质量/耗时/tokens/命中行号 | D1/D2/D3 | 控制台任务详情、`smoke_e2e.py` | `SUBMISSION.md` §6.1、`results/verify_report.md` | 用户价值/完成度 |
| 引用校验与重试 | D2 | 新增单测 + 35B Q4 实拍 | pytest 输出、录屏截图、任务 JSON | 用户价值/创意 |
| 审计导出与新模板 | D3 | 导出 API + `results/exports/*.md` | 报告样例、录屏、新模板任务 JSON | 用户价值/创意 |
| 并发/资源/前缀缓存 | D1/D3 | `AGENT_MAX_CONCURRENT=2/3/4`；`bench_prefix.py --mode all` | `results/concurrency_check*`、`results/prefix_*`、§6.1 表 | 完成度/创意 |
| 人工 vs 控制台耗时 | D3/D4 | 同一 ALM-2003 问题：人工翻 4 篇手册计时 3 次取中位数；控制台跑 3 次取中位数（真实记录） | `SUBMISSION.md` 用户价值小节、录屏字幕 | 用户价值 |
| 赛期新增 diff | D2–D5 | `git diff --stat <官方 baseline>..HEAD` | `review_diff.txt`、`git log baseline..HEAD` | 评审范围 |
| 回归证据 | 每日 | pytest / `offline_check.py` / `smoke_e2e.py` / `release_check.py` / `test_deploy_mock.sh`（本地） | 每日日志、最终输出 | 完成度 |

**数据纪律**：任何表内数字必须能对应到 `results/` 原始文件或终端日志；没有实测的格子写「未测/不适用」并说明原因，禁止用预验数据冒充赛期数据。

---

## 8. 每日回归与发布闸门

每个赛期提交日收工前按顺序执行（在仓库根目录）：
1. `python -m pytest tests -q`（必须全过；skip 项允许保留符号链接系统限制）
2. `python scripts/offline_check.py`（静态扫描 PASS；仅精准豁免 `bootstrap_contest.sh`）
3. `python scripts/smoke_e2e.py`（服务已起时；结果写入 `results/verify_report.md`）
4. `python scripts/offline_check.py --live`（服务已起时）
5. `python scripts/release_check.py`（7/7 PASS，含远端同步与工作区干净）
6. `git status` 干净、`git push origin main` 成功；导出 `review_diff.txt`（D4/D5）

**本地链路回归**（Windows/WSL 有环境时）：`bash scripts/test_deploy_mock.sh` → `MOCK_DEPLOY_TEST_PASS`。

**闸门规则**：`pytest`/`offline_check` 任一失败不得 push 到 `main`（修好或回退再推）；`smoke_e2e` 失败只允许在「服务未起/环境未就绪」时记录原因，不得伪造 PASS。

---

## 9. 90 秒视频执行版（在 `SUBMISSION.md` §7.3 基础上细化）

**统一规格**：1920×1080、浏览器 100% 缩放、无通知/书签/密钥/个人路径；旁白约 4.5 字/秒；底部单行白字黑描边字幕；关键数字角标停留 1.5s；BGM 轻且不压旁白。

| 镜头 | 时间码 | 画面/操作 | 字幕/旁白要点 | 数据来源 |
|---|---|---|---|---|
| 1 痛点 | 0:00–0:08 | 标题 + 值班手册片段（虚构样例） | 「数据不出内网，值班还要翻四本手册」 | 固定文案 |
| 2 一键启动 | 0:08–0:19 | `deploy_contest.sh start` 终端滚动到「部署完成」→ 浏览器打开 `:8080` → 资源面板 | 「官方镜像一键起 Qwen4-35B Q4 + 控制台，全程离线」 | D1 实拍 |
| 3 值班问答 | 0:19–0:38 | 点「告警处置」模板 → 派发 → 轨迹 `search_kb` 命中 `01-告警处理手册 L15-L24` → 带行号答复 → 引用校验徽标 | 「模型先查本地手册，答复逐条带来源，校验自动通过」 | D1/D2 实测 |
| 4 并发+资源 | 0:38–0:52 | 点「并发演示 ×3」→ 2 running + 1 排队 #1 → 补位完成；资源面板 KV/显存/吞吐跳动 | 「单卡多任务排队并发，显存与 KV 实时可见」 | D1/D3 实测 |
| 5 前缀复用 | 0:52–1:06 | 前缀卡片「运行对比基准（6 会话）」→ 三根柱状图 + 倍数 + 命中率 | 「SGLang prefix cache 复用会话前缀，TTFT 从 X ms 降到 Y ms」 | D1 实测（不念不可靠小数） |
| 6 审计+护栏 | 1:06–1:21 | 点「导出审计报告」展示 Markdown（或新模板任务）；输入越权指令 → `[ToolError]` → 任务正常收尾 | 「轨迹可导出审计；越权系统调用被沙箱拦下」 | D2/D3 实测 |
| 7 收尾 | 1:21–1:30 | 三行卖点字卡 + 项目名/仓库地址/队名 | 「LocalAgent Deck：本地、可审计、可复用前缀的多 Agent 控制台」 | 定稿字卡 |

**录制前检查**：服务 `status` 正常、`/api/stats` metrics 非空；清空 `workspace/` 与任务列表；预跑一遍预热 prefix cache 后再清空任务列表开录；关闭系统通知；确认无外部 URL/密钥入镜。
**录制后检查**：逐镜核对时长 ≤90s；所有数字与 `SUBMISSION.md`、`results/` 一致；成片与原始录屏都做实例外备份；不得用赛前 1.7B 画面或 MI308X 数据充当赛期成片。

---

## 10. 风险登记与应对

| 风险 | 触发信号 | 立即动作 | 兜底 |
|---|---|---|---|
| 官方镜像模型路径/名称与预期不同 | `deploy_contest.sh check` 找不到 `Qwen4-35B-Q4` | 按《开赛教学》确认实际路径后传 `BIG_MODEL_PATH`；`start.sh` 也会自动扫描常见目录（排除 FP8） | 用 `find / -maxdepth 4 -name config.json` 定位；仍找不到在官方群问 |
| 35B Q4 加载慢/OOM | `/health` 长时间未 200、日志 OOM/KV 池 0 | 看 `logs/deploy/big.log`；先 `ENABLE_SMALL=0` 只起主模型；降低 `AGENT_MAX_CONCURRENT=1`；按官方建议调整 `BIG_EXTRA_ARGS`（如 `--mem-fraction-static`） | 用 `start.sh` 单模型 + 控制台保底演示；记录日志求助驻场工程师 |
| 官方 SGLang 参数名变化 | 启动报未知参数/后端错误 | 以 `sglang.launch_server --help` 为准改 `SGLANG_EXTRA_ARGS`/`BIG_EXTRA_ARGS`；不要照搬本地 WSL 的 triton/pytorch 参数 | 只保留官方默认后端，去掉自定义参数 |
| 模型输出 JSON 不稳定（35B think/解释文字） | 轨迹出现 `parse_error` 或达不到 `final_answer` | `strip_think` 已清洗；确认 `chat_template_kwargs.enable_thinking=False` 生效；适当提高 `AGENT_MAX_STEPS`/`AGENT_MAX_TOKENS`；增量①展示重试 | 缩短模板/提示词；用任务级重试；不要在评测前临时换模型 |
| 引用校验误报影响演示 | 35B 答复引用格式与预期不同 | D2 13:00–14:30 用真实三条模板调解析容错；失败则降级为「来源存在性 + 任务级重试」 | `CITATION_CHECK=0` 关闭展示或回退该提交 |
| 21:00 前功能没做完 | 当日 P0 未达出口标准 | 立即砍 P1：D2 保引用校验/任务重试，D3 保审计导出；新模板可推迟 | 只保留已完成且测试通过的功能，提交说明如实标注 |
| 实例网络/GitHub 不可达 | `git clone`/`git push` 失败 | 用赛前准备的 `git bundle` 导入代码；实例内先 commit，找可联网机器/网盘回传后 push | 最终提交前以本地打包 + 说明文档形式备份，确保评审 commit 可访问 |
| 实例故障/重置/数据丢失 | SSH 断连、文件消失 | 立即在备用实例/本地用备份恢复；赛期每天 D4 起做实例外同步；持久盘只放必要文件 | 代码以 GitHub 为准；视频/文档/结果多副本 |
| 截止日提交系统拥堵 | 1/15 晚间上传慢/报错 | 18:00 前完成首次提交并保存回执；22:00 前完成最终提交，不压 24:00 | 保留提交回执截图、网盘链接、评审 commit hash |
| 多人同时改冲突 | push 被拒/文件互相覆盖 | 按分工文件边界开发；小步提交、先 pull --rebase；队长负责最终合并验证 | 冲突严重时以已验证分支为准，回退未验证改动 |

---

## 11. 1/15 提交物核对（最终版）

- [ ] ① 代码仓库 + 评审 commit：`https://github.com/bpdmt/LocalAgentDeck` 可访问（public），`origin/main` 与本地一致，`git status` 干净；提交说明写明「官方 baseline = `<commit>`；赛期范围 = `<baseline>..<HEAD>`；`review_diff.txt` 已附」。
- [ ] ② 90 秒演示视频：≤90s、1920×1080、可播放；数字与 `SUBMISSION.md` / `results/` 一致；已备份。
- [ ] ③ 说明文档：`SUBMISSION.md`（含架构、启动脚本、实测数据、赛期新增、限制）+ `README.md` + `CONTEST_PLAN.md`；一键启动脚本 `scripts/deploy_contest.sh`、`scripts/bootstrap_contest.sh`、`deploy_contest.cmd`、`start.sh` 可执行且路径按脚本位置解析。
- [ ] ④ 仅方向二：`Dockerfile` 的 `FROM` 已回填官方统一镜像 tag@digest；未改模型/量化/剪枝；按当前中文规则**不提交模型权重**（以 1/4 群公告/规则页最终口径为准，若要求则补权重获取说明/校验值，但权重不进 git）。
- [ ] 合规自查：无外部 API/CDN 依赖；断网可运行；未提前把赛期功能写入 baseline；未泄露密钥/令牌/个人路径；未伪造数据或测试结果；**未开启 `AGENT_UNSAFE_FULL_ACCESS`（保持默认关闭）**。
- [ ] 回执：提交成功截图/邮件/表单回执保存，实例外备份代码 + 视频 + 文档 + results。