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

where wsl >nul 2>nul
if errorlevel 1 (
  echo [ERROR] 未找到 wsl。请先在 Windows 安装 WSL2 与 Ubuntu；官方 Linux 实例上直接运行：
  echo         bash scripts/deploy_contest.sh start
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
echo   start  ：一键部署主模型 + 小模型 + 控制台（默认，双击即执行）
echo   check  ：只做环境与模型路径自检
echo   status ：查看服务健康状态
echo   stop   ：停止本脚本启动的进程
echo 可用环境变量：BIG_MODEL_PATH、SMALL_MODEL_PATH、PYTHON_BIN、ENABLE_SMALL=0/1、START_CONSOLE=0/1、BIG_EXTRA_ARGS 等
exit /b 0

:fail
if not defined RC set "RC=1"
echo.
echo [ERROR] 执行失败（退出码 %RC%）。请查看上方提示；可先运行 deploy_contest.cmd check 做自检。
if "%~1"=="" pause
exit /b %RC%