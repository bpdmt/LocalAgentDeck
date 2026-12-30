@echo off
setlocal EnableExtensions
chcp 65001 >nul
title LocalAgentDeck 开赛日一键部署

set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
set "ACTION=%~1"
if "%ACTION%"=="" set "ACTION=start"
if /I "%ACTION%"=="-h" goto usage
if /I "%ACTION%"=="--help" goto usage

rem 默认仓库地址；私有仓库可在运行前设置 REPO_URL 为带令牌的地址，或先把仓库 clone 好
if not defined REPO_URL set "REPO_URL=https://github.com/bpdmt/LocalAgentDeck.git"

rem 一键自举：cmd 所在目录不是仓库时，自动克隆仓库到子目录 LocalAgentDeck（可用 LAD_REPO_DIR 指定）
if exist "%ROOT%\scripts\deploy_contest.sh" goto repo_ready
if not defined LAD_REPO_DIR set "LAD_REPO_DIR=%ROOT%\LocalAgentDeck"
if exist "%LAD_REPO_DIR%\scripts\deploy_contest.sh" (
  echo [=] 检测到已有仓库：%LAD_REPO_DIR%
  set "ROOT=%LAD_REPO_DIR%"
  goto repo_ready
)

echo [*] 未检测到 LocalAgentDeck 仓库，自动克隆：%REPO_URL%
echo [*] 目标目录：%LAD_REPO_DIR%
where wsl >nul 2>nul
if errorlevel 1 (
  echo [ERROR] 自动克隆需要先安装 git 或 WSL；官方 Linux 实例上直接运行：
  echo         bash scripts/bootstrap_contest.sh start
  goto fail
)

where git >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Windows 侧未找到 git，无法自动克隆。请先安装 Git for Windows，或手动 clone 仓库后重试。
  goto fail
)
git clone "%REPO_URL%" "%LAD_REPO_DIR%"
if errorlevel 1 (
  echo [ERROR] 克隆仓库失败。若仓库为私有，请先设置 REPO_URL 为带访问令牌的地址，或手动 clone 后重试。
  goto fail
)
if not exist "%LAD_REPO_DIR%\scripts\deploy_contest.sh" (
  echo [ERROR] 克隆完成但未找到 %LAD_REPO_DIR%\scripts\deploy_contest.sh
  goto fail
)
set "ROOT=%LAD_REPO_DIR%"

:repo_ready
where wsl >nul 2>nul
if errorlevel 1 (
  echo [ERROR] 未找到 wsl。请先在 Windows 安装 WSL2 与 Ubuntu；官方 Linux 实例上直接运行：
  echo         bash scripts/bootstrap_contest.sh start
  goto fail
)

rem 把 Windows 侧设置的环境变量传给 WSL（未设置的不传，脚本使用默认值/自动探测）
set "WSLENV=BIG_MODEL_PATH:SMALL_MODEL_PATH:PYTHON_BIN:SGLANG_MODEL_PATH:SGLANG_MODEL:BIG_PORT:SMALL_PORT:WEB_PORT:ENABLE_SMALL:SMALL_REQUIRED:START_CONSOLE:ALLOW_DOWNLOAD:BIG_MODEL_ID:SMALL_MODEL_ID:BIG_EXTRA_ARGS:SMALL_EXTRA_ARGS:BIG_MEM_FRACTION:SMALL_MEM_FRACTION:WAIT_BIG:WAIT_SMALL:TRUST_REMOTE_CODE:SKIP_IMPORT_CHECK"

echo [*] 仓库目录：%ROOT%
echo [*] 执行动作：%ACTION%
wsl --cd "%ROOT%" bash -lc "bash scripts/deploy_contest.sh %ACTION%"
set "RC=%ERRORLEVEL%"

if not "%RC%"=="0" goto fail
if "%~1"=="" pause
exit /b 0

:usage
echo 用法：deploy_contest.cmd [check^|start^|status^|stop]
echo   start  ：自动克隆仓库（如缺失）并部署主模型 + 小模型 + 控制台（默认，双击即执行）
echo   check  ：只做环境与模型路径自检
echo   status ：查看服务健康状态
echo   stop   ：停止本脚本启动的进程
echo 可用环境变量：REPO_URL、LAD_REPO_DIR、BIG_MODEL_PATH、SMALL_MODEL_PATH、PYTHON_BIN、ENABLE_SMALL=0/1、START_CONSOLE=0/1、BIG_EXTRA_ARGS 等
echo 说明：cmd 内嵌自动克隆仅用于 Windows/WSL；官方 Linux 实例请用 scripts/bootstrap_contest.sh 自动克隆并部署
exit /b 0

:fail
if not defined RC set "RC=1"
echo.
echo [ERROR] 执行失败（退出码 %RC%）。请查看上方提示；可先运行 deploy_contest.cmd check 做自检。
if "%~1"=="" pause
exit /b %RC%