@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul 2>&1
title TradingAgents-Astock 一键部署

REM ============================================================
REM   TradingAgents-Astock  Windows 一键部署脚本 (v2)
REM   - 自动检查 Python / Node.js
REM   - 自动创建 .venv 虚拟环境
REM   - 国内镜像加速 (清华 PyPI + 淘宝 npm)
REM   - 自动安装前后端依赖
REM   - 自动启动 Web UI (后端 :8000 + 前端 :3000)
REM
REM   用法:
REM     deploy_windows.bat          完整安装 + 启动
REM     deploy_windows.bat --start  只启动服务 (跳过安装)
REM     deploy_windows.bat --nomirror 不启用国内镜像
REM ============================================================

set "ROOT=%~dp0"
cd /d "%ROOT%"
set "VENV_DIR=%ROOT%.venv"
set "PYTHON_CMD=python"
set "USE_MIRROR=1"
set "MODE=install"

REM ---------- 参数解析 ----------
for %%a in (%*) do (
    if /i "%%a"=="--start" set "MODE=start"
    if /i "%%a"=="-start" set "MODE=start"
    if /i "%%a"=="--nomirror" set "USE_MIRROR=0"
)

echo ============================================================
echo   TradingAgents-Astock  Windows 一键部署
echo   模式: !MODE!  (install=安装+启动 / start=只启动)
if "!USE_MIRROR!"=="1" echo   镜像: 清华PyPI + 淘宝npm (可用 --nomirror 关闭)
echo ============================================================
echo.

REM ================= 1. 检查 Python =================
echo [1/6] 检查 Python 环境...
%PYTHON_CMD% --version >nul 2>&1
if errorlevel 1 (
    echo   [X] 未检测到 Python!
    echo       请安装 Python 3.11 或 3.12:
    echo       https://www.python.org/downloads/windows/
    echo       安装时务必勾选 "Add Python to PATH"
    echo       装好后重新双击本脚本即可。
    pause
    exit /b 1
)
for /f "delims=" %%v in ('%PYTHON_CMD% --version 2^>^&1') do echo   [OK] %%v
%PYTHON_CMD% -c "import sys; sys.exit(0 if (3,10)<=sys.version_info[:2]<=(3,12) else 1)" >nul 2>&1
if errorlevel 1 (
    echo   [WARN] Python 版本建议 3.10-3.12 (当前可能过高/过低)，继续尝试...
)

REM ================= 2. 检查 Node.js =================
echo [2/6] 检查 Node.js 环境...
where node >nul 2>&1
if errorlevel 1 (
    echo   [X] 未检测到 Node.js!
    echo       请安装 Node.js 18+ (LTS):
    echo       https://nodejs.org/zh-cn/download
    echo       装好后重新双击本脚本即可。
    pause
    exit /b 1
)
for /f "delims=" %%v in ('node --version 2^>^&1') do echo   [OK] Node.js %%v

REM ================= 3. 检查 .env =================
echo [3/6] 检查 .env 配置文件...
if not exist "%ROOT%.env" (
    if exist "%ROOT%.env.example" (
        copy "%ROOT%.env.example" "%ROOT%.env" >nul
        echo   [OK] 已从 .env.example 创建 .env
    ) else (
        echo   [X] 未找到 .env 和 .env.example!
        pause
        exit /b 1
    )
)
REM 检测是否已填 DeepSeek Key (非空且非占位符)
findstr /b "DEEPSEEK_API_KEY=sk-" "%ROOT%.env" >nul 2>&1
if errorlevel 1 (
    echo.
    echo   **********************************************************
    echo   *  请先在 .env 文件中填入你的 DeepSeek API Key:        *
    echo   *                                                      *
    echo   *  1. 用记事本打开项目根目录的 .env 文件               *
    echo   *  2. 找到这行: DEEPSEEK_API_KEY=                      *
    echo   *  3. 改成:     DEEPSEEK_API_KEY=sk-你的真实Key        *
    echo   *  4. 保存后重新双击本脚本                              *
    echo   *                                                      *
    echo   *  申请地址: https://platform.deepseek.com/            *
    echo   **********************************************************
    echo.
    pause
    exit /b 0
)
echo   [OK] .env 已配置 DeepSeek API Key

REM ================= 只启动模式 =================
if "!MODE!"=="start" goto :start_services

REM ================= 4. 创建虚拟环境 + 装依赖 =================
echo [4/6] 准备 Python 虚拟环境...
if not exist "%VENV_DIR%\Scripts\python.exe" (
    echo   创建虚拟环境 .venv ...
    %PYTHON_CMD% -m venv "%VENV_DIR%"
    if errorlevel 1 (
        echo   [X] 创建虚拟环境失败!
        pause
        exit /b 1
    )
) else (
    echo   [OK] 虚拟环境已存在
)
set "PYTHON_CMD=%VENV_DIR%\Scripts\python.exe"

echo   安装 Python 依赖 (首次约 5-15 分钟，请耐心等待)...
"%PYTHON_CMD%" -m pip install --upgrade pip -q
if "!USE_MIRROR!"=="1" (
    echo   [镜像] 使用清华 PyPI 源...
    "%PYTHON_CMD%" -m pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple >nul 2>&1
)
echo   [1/2] 核心依赖 (pyproject.toml) ...
"%PYTHON_CMD%" -m pip install -e . -q
if errorlevel 1 (
    echo   [WARN] pip install -e . 失败，尝试 requirements.txt...
    "%PYTHON_CMD%" -m pip install -r requirements.txt -q
    if errorlevel 1 (
        echo   [X] 核心依赖安装失败!
        pause
        exit /b 1
    )
)
echo   [2/2] 后端依赖 (FastAPI) ...
"%PYTHON_CMD%" -m pip install -r backend\requirements.txt -q
if errorlevel 1 (
    echo   [X] 后端依赖安装失败!
    pause
    exit /b 1
)
echo   [OK] Python 依赖安装完成

REM ================= 5. 安装前端依赖 =================
echo [5/6] 安装前端依赖 (npm install, 约 2-5 分钟)...
cd /d "%ROOT%frontend"
if exist node_modules (
    echo   [OK] node_modules 已存在，跳过
) else (
    if "!USE_MIRROR!"=="1" (
        echo   [镜像] 使用淘宝 npm 源...
        call npm config set registry https://registry.npmmirror.com
    )
    call npm install
    if errorlevel 1 (
        echo   [X] npm install 失败!
        echo       请确认 Node.js 已正确安装 (node -v 有输出)
        pause
        exit /b 1
    )
    echo   [OK] 前端依赖安装完成
)
cd /d "%ROOT%"

REM ================= 6. 启动服务 =================
:start_services
echo [6/6] 启动服务...
echo   后端 API:   http://localhost:8000/docs
echo   前端界面:   http://localhost:3000
echo.

REM 启动后端 (新窗口)
start "TradingAgents-Backend" cmd /k "chcp 65001 >nul && cd /d "%ROOT%" && "%VENV_DIR%\Scripts\python.exe" -m backend --port 8000 --reload false"

REM 等待后端就绪 (最多 60 秒)
echo   等待后端就绪...
set /a tries=0
:wait_backend
timeout /t 2 /nobreak >nul
set /a tries+=1
curl -s -o nul http://localhost:8000/api/health 2>nul
if not errorlevel 1 (
    echo   [OK] 后端已就绪
    goto backend_ready
)
if !tries! GEQ 30 (
    echo   [WARN] 后端 60 秒内未就绪，继续尝试启动前端...
    goto backend_ready
)
goto wait_backend

:backend_ready
REM 启动前端 (新窗口)
start "TradingAgents-Frontend" cmd /k "chcp 65001 >nul && cd /d "%ROOT%frontend" && call npm run dev"

echo   等待前端就绪 (首次编译约 30-60 秒)...
timeout /t 10 /nobreak >nul
start http://localhost:3000

echo.
echo ============================================================
echo   部署完成! 浏览器已打开 http://localhost:3000
echo   - 前端窗口 / 后端窗口 请勿关闭 (关闭即停止服务)
echo   - 下次启动: 双击本脚本 (自动检测已装依赖，直接启动)
echo   - 仅启动不安装: deploy_windows.bat --start
echo   - 停止服务: 关闭两个黑色窗口
echo ============================================================
pause
