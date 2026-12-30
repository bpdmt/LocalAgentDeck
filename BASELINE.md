# Baseline 登记（赛期新增对照基准）

> 赛事要求：可基于已有代码，组队时登记已有仓库 + baseline commit；评委只看 2027-01-11 ~ 01-15 赛期新增部分。
> 登记时间：2026-12-30（赛前）

## 1. 本仓库 baseline commit

| 项目 | 值 |
|---|---|
| 仓库 | `LocalAgentDeck/`（独立 git 仓库，分支 `main`） |
| **远端仓库** | **https://github.com/bpdmt/LocalAgentDeck** （public，`origin` 已配置，`main` 已 push，2026-12-30） |
| **官方登记 baseline commit** | **`de8e68f`** `feat: single-server concurrency check script + MI308X 35B results (1->8 clients, 45->193 tok/s)`（赛前最后功能提交，2026-12-30；报名时按赛事要求登记此 commit） |
| 早期开发里程碑（非官方评审基线） | `038d33a` `baseline: LocalAgentDeck 本地最小闭环（SGLang 接入 + Agent 循环 + 知识库检索 + Web 控制台 + 并发/资源面板 + 前缀复用基准 + 场景模板）`（20 个文件） |
| 赛期约定 | 01-11 开赛后的所有改动提交在 `de8e68f` 之后的 commit 上；提交评审时标注「赛期新增范围：`de8e68f..HEAD`」（若 01-04 报名前 HEAD 有变，以报名当日 HEAD 为官方 baseline 并在本文件回填） |

```bash
# 查 baseline / 赛期新增 diff
git -C LocalAgentDeck log --oneline
git -C LocalAgentDeck diff --stat de8e68f..HEAD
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