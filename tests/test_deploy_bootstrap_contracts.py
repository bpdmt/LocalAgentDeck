"""一键部署自动克隆链路的口径契约测试（不加载真实模型、不访问外网）。

只做语义级子串断言（不依赖行号或整段文案）：
- deploy_contest.cmd：Windows 入口的自动克隆分支、已有仓库复用、经 WSL 调 deploy_contest.sh 与环境变量透传；
- scripts/bootstrap_contest.sh：Linux 独立引导脚本的 REPO_URL / REPO_DIR / UPDATE_REPO 口径、已有仓库跳过克隆；
- README.md：同时说明 Windows cmd 与 Linux bootstrap 用法以及离线 mock 测试入口。

端到端行为（自动克隆出 server.py 并 check 成功）由 WSL 下 `bash scripts/test_deploy_mock.sh` 验证。
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8", errors="replace")


def test_deploy_cmd_autoclone_and_existing_repo_reuse():
    text = _read("deploy_contest.cmd")
    # 自动克隆默认口径：REPO_URL + LAD_REPO_DIR + git clone
    assert "REPO_URL" in text and "github.com/bpdmt/LocalAgentDeck.git" in text
    assert "LAD_REPO_DIR" in text
    assert "git clone" in text
    assert "未检测到 LocalAgentDeck 仓库，自动克隆" in text
    # 已有仓库复用：当前目录已是仓库 / 目标目录已有仓库，均跳转 repo_ready 不再克隆
    assert 'if exist "%ROOT%\\scripts\\deploy_contest.sh" goto repo_ready' in text
    assert "检测到已有仓库" in text and "goto repo_ready" in text
    # 克隆后校验 deploy_contest.sh 存在，并把 ROOT 指向克隆目录
    assert 'if not exist "%LAD_REPO_DIR%\\scripts\\deploy_contest.sh"' in text
    assert 'set "ROOT=%LAD_REPO_DIR%"' in text
    # 经 WSL 调用同一个 deploy_contest.sh，提示官方 Linux 实例用 bootstrap_contest.sh
    assert "wsl --cd" in text and "scripts/deploy_contest.sh %ACTION%" in text
    assert "scripts/bootstrap_contest.sh" in text


def test_deploy_cmd_forwards_key_env_vars_to_wsl():
    text = _read("deploy_contest.cmd")
    line = next((l for l in text.splitlines() if l.strip().startswith("set \"WSLENV=")), "")
    assert line, "deploy_contest.cmd 缺少 WSLENV 透传配置"
    for var in (
        "BIG_MODEL_PATH",
        "SMALL_MODEL_PATH",
        "PYTHON_BIN",
        "ENABLE_SMALL",
        "START_CONSOLE",
        "SKIP_IMPORT_CHECK",
        "BIG_EXTRA_ARGS",
    ):
        assert var in line, f"WSLENV 未透传 {var}"


def test_bootstrap_autoclone_env_contract_and_reuse_branch():
    text = _read("scripts/bootstrap_contest.sh")
    # 环境变量口径
    for token in ("REPO_URL", "REPO_DIR", "UPDATE_REPO", "git clone --depth 1", "git pull --ff-only"):
        assert token in text, f"bootstrap_contest.sh 缺少 {token}"
    # 仓库内运行：脚本位于仓库时复用当前仓库；不在仓库内才回落到默认克隆目录
    assert "[ -f \"$SELF_ROOT/server.py\" ]" in text
    assert 'REPO_DIR="${REPO_DIR:-$SELF_ROOT}"' in text
    # 已有仓库跳过克隆，仅 UPDATE_REPO=1 时才尝试更新
    reuse_at = text.index("使用已有仓库")
    clone_at = text.index("未检测到 LocalAgentDeck 仓库，自动克隆")
    assert clone_at < reuse_at, "自动克隆分支应位于已有仓库复用分支之前"
    assert 'if [ ! -f "$REPO_DIR/scripts/deploy_contest.sh" ]' in text
    assert 'if [ "$UPDATE_REPO" = "1" ]' in text
    # 安全约束：不得递归删除用户指定目录；只允许克隆到不存在/空目录，先克隆到临时目录再 mv
    assert 'rm -rf "$REPO_DIR"' not in text
    assert "绝对不会删除" in text or "不会删除已有目录" in text
    assert "mktemp -d" in text and "mv \"$TMP_CLONE\" \"$REPO_DIR\"" in text
    # 最终委派给仓库内的 deploy_contest.sh
    assert 'exec bash "$REPO_DIR/scripts/deploy_contest.sh"' in text


def test_mock_test_script_covers_deploy_and_bootstrap():
    text = _read("scripts/test_deploy_mock.sh")
    for token in (
        "MOCK_DEPLOY_TEST_PASS",
        "bootstrap_contest.sh",
        "REPO_URL",
        "REPO_DIR",
        "UPDATE_REPO=1",
        "自动克隆",
        "使用已有仓库",
    ):
        assert token in text, f"test_deploy_mock.sh 缺少 {token}"
    # mock 脚本不应出现外网地址（本地裸仓库由仓库自身 git clone --bare 生成）
    assert "http://" not in text and "https://" not in text


def test_readme_documents_windows_cmd_and_linux_bootstrap():
    text = _read("README.md")
    for token in (
        "deploy_contest.cmd",
        "scripts/bootstrap_contest.sh",
        "REPO_URL",
        "LAD_REPO_DIR",
        "REPO_DIR",
        "UPDATE_REPO",
        "scripts/test_deploy_mock.sh",
    ):
        assert token in text, f"README.md 缺少 {token}"
    # Windows cmd 用法与 Linux bootstrap 用法应分别给出可执行示例
    assert "deploy_contest.cmd check" in text
    assert "bash bootstrap_contest.sh start" in text