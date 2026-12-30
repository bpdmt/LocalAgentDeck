# Baseline 登记（赛期新增对照基准）

> 赛事要求：可基于已有代码，组队时登记已有仓库 + baseline commit；评委只看 2027-01-11 ~ 01-15 赛期新增部分。
> 登记时间：2026-12-30（赛前）

## 1. 本仓库 baseline commit

| 项目 | 值 |
|---|---|
| 仓库 | `LocalAgentDeck/`（独立 git 仓库，分支 `main`） |
| **远端仓库** | **https://github.com/bpdmt/LocalAgentDeck** （public，`origin` 已配置，`main` 已 push，2026-12-30） |
| **原登记 baseline commit** | **`de8e68f`** `feat: single-server concurrency check script + MI308X 35B results (1->8 clients, 45->193 tok/s)`（赛前最后功能提交，2026-12-30） |
| 赛前提交序列（均在 `de8e68f` 之后、01-04 报名之前） | `de8e68f..6cb13db` 等赛前提交：文档登记、Windows/官方实例一键部署脚本 `deploy_contest.sh`/`deploy_contest.cmd`、自动克隆引导 `bootstrap_contest.sh`、mock 部署测试、`6677229`（离线自检精准豁免 bootstrap + 单测 + release_check git 回退）、`fa8583e`（SUBMISSION/BASELINE/README 对齐）、`f793a94`/`7dc1754`/`6cb13db`（赛期方案与录制清单）及 2026-12-30 安全/文档收口提交。**全部属赛前已有，不计赛期新增** |
| **当前赛前 HEAD** | 以 `git rev-parse HEAD` 实际值为准（2026-12-30 安全加固/文档收口后；原 `fa8583e` 仅作历史记录） |
| **官方 baseline（待 01-04 报名时回填）** | 2027-01-04 报名当日 `git rev-parse HEAD` 的 commit（预计为当前赛前 HEAD 之后的赛前最新提交）；报名完成后在本表新增/改写该值，并把 `release_check.py` 的 `CONTEST_BASELINE` 设为同一 commit |
| 早期开发里程碑（非官方评审基线） | `038d33a` `baseline: LocalAgentDeck 本地最小闭环（SGLang 接入 + Agent 循环 + 知识库检索 + Web 控制台 + 并发/资源面板 + 前缀复用基准 + 场景模板）`（20 个文件） |
| 赛期约定 | 01-11 开赛后的所有改动提交在**报名当日登记的官方 baseline** 之后；提交评审时标注「赛期新增范围：`<官方 baseline>..HEAD`」（未回填前临时对照：`de8e68f..HEAD`，其中全部为赛前提交） |
| 仓库可见性（实测） | **public**（2026-12-30 通过 GitHub API 未认证查询 `GET /repos/bpdmt/LocalAgentDeck` 返回 HTTP 200、`private=false`）；赛前若改回私有，须在报名/提交前重新公开或按赛事要求提供访问方式，本文件不记录任何令牌 |

```bash
# 查 baseline / 赛期新增 diff（CONTEST_BASELINE 为 01-04 报名当日回填的官方 baseline）
git -C LocalAgentDeck log --oneline de8e68f..HEAD
git -C LocalAgentDeck diff --stat ${CONTEST_BASELINE:-de8e68f}..HEAD
```

## 2. 参考的既有工程（OllamaDeploy 控制台骨架）

- 路径：`D:\OllamaDeploy`（Windows 本机）
- 状态：**非 git 仓库**（无 `.git`），按目录快照登记；本仓库 `LocalAgentDeck` 为独立新建的 Python/FastAPI + SGLang 实现，未拷贝其源码文件。
- 登记快照时间：2026-12-30（赛前），仅作「设计思路来源」说明，不计入评审代码范围。

| 目录 | 最近修改时间（快照） |
|---|---|
| `D:\OllamaDeploy\agent_gui` | 2026-12-29 23:48 |
| `D:\OllamaDeploy\agent_cli` | 2026-12-18 06:14 |
| `D:\OllamaDeploy\model_gateway` | 2026-12-27 19:37 |
| `D:\OllamaDeploy\deploy` | 2026-12-23 21:58 |

## 3. 赛期改动登记规则

1. 每个赛期提交信息以 `feat:` / `fix:` / `docs:` 开头，一个提交一件事。
2. 远端已配置 `origin`（GitHub `bpdmt/LocalAgentDeck`，public）：赛期每完成一个提交就 `git push origin main`，并在提交说明里写明评审 commit 范围；01-15 截止前确认 `git status` 干净且 `origin/main` 与本地一致。
3. 权重不进 git（由 `start.sh` 的 `SGLANG_MODEL_PATH` 指定）；截止前单独备份到实例外。