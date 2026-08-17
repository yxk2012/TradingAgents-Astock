@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul
title TradingAgents-Astock 一键部署

echo ============================================================
echo   TradingAgents-Astock  Windows 一键部署脚本
echo   部署后自动启动 Web UI (前端 + 后端)
echo ============================================================
echo.

REM ================= 路径配置 =================
set "ROOT=%~dp0"
cd /d "%ROOT%"
set "VENV_DIR=%ROOT%.venv"
set "PYTHON_CMD=python"

REM ================= 0. 检查 Python =================
echo [1/6] 检查 Python 环境...
%PYTHON_CMD% --version >nul 2>&1
if errorlevel 1 (
    echo   [!] 未检测到 Python，请先安装 Python 3.11 或 3.12
    echo       下载地址: https://www.python.org/downloads/windows/
    echo       安装时务必勾选 "Add Python to PATH"
    pause
    exit /b 1
)
%PYTHON_CMD% -c "import sys; v=sys.version_info; sys.exit(0 if (v.major==3 and v.minor>=10 and v.minor<=12) else 1)" >nul 2>&1
if errorlevel 1 (
    echo   [WARN] Python 版本可能不受支持（需 3.10-3.12），继续尝试...
)
for /f "delims=" %%v in ('%PYTHON_CMD% --version 2^>^&1') do echo   检测到 %%v

REM ================= 1. 检查 .env =================
echo.
echo [2/6] 检查 .env 配置文件...
if not exist "%ROOT%.env" (
    echo   [!] 未找到 .env，正在从 .env.example 创建...
    copy "%ROOT%.env.example" "%ROOT%.env" >nul
    echo   [✓] 已创建 .env，请填写 DEEPSEEK_API_KEY 后重新运行本脚本
    echo.
    echo   *************************************************
    echo   *  请编辑 .env 文件，填入你的 API Key:           *
    echo   *  DEEPSEEK_API_KEY=sk-你的Key                    *
    echo   *  申请地址: https://platform.deepseek.com/      *
    echo   *************************************************
    echo.
    pause
    exit /b 0
)
echo   [✓] .env 已存在

REM ================= 2. 创建/激活虚拟环境 =================
echo.
echo [3/6] 准备 Python 虚拟环境...
if not exist "%VENV_DIR%\Scripts\python.exe" (
    echo   创建虚拟环境 .venv ...
    %PYTHON_CMD% -m venv "%VENV_DIR%"
    if errorlevel 1 (
        echo   [X] 创建虚拟环境失败！
        pause
        exit /b 1
    )
) else (
    echo   [✓] 虚拟环境已存在
)
set "PYTHON_CMD=%VENV_DIR%\Scripts\python.exe"

REM ================= 3. 安装依赖 =================
echo.
echo [4/6] 安装 Python 依赖（首次约 5-15 分钟，请耐心等待）...
"%PYTHON_CMD%" -m pip install --upgrade pip -q
echo   安装核心依赖（pyproject.toml）...
"%PYTHON_CMD%" -m pip install -e . -q
if errorlevel 1 (
    echo   [WARN] pip install -e . 失败，尝试 requirements.txt...
    "%PYTHON_CMD%" -m pip install -r requirements.txt -q
    if errorlevel 1 (
        echo   [X] 核心依赖安装失败！
        pause
        exit /b 1
    )
)
echo   安装后端依赖...
"%PYTHON_CMD%" -m pip install -r backend\requirements.txt -q
if errorlevel 1 (
    echo   [X] 后端依赖安装失败！
    pause
    exit /b 1
)
echo   [✓] Python 依赖安装完成

REM ================= 4. 安装前端依赖 =================
echo.
echo [5/6] 安装前端依赖（npm install，约 2-5 分钟）...
cd /d "%ROOT%frontend"
if exist node_modules (
    echo   [✓] node_modules 已存在，跳过
) else (
    call npm install
    if errorlevel 1 (
        echo   [X] npm install 失败！请确认已安装 Node.js 18+
        pause
        exit /b 1
    )
    echo   [✓] 前端依赖安装完成
)
cd /d "%ROOT%"

REM ================= 5. 启动服务 =================
echo.
echo [6/6] 启动服务...
echo   后端: http://localhost:8000  (API 文档 /docs)
echo   前端: http://localhost:3000
echo.
echo   按 Ctrl+C 可停止服务
echo ============================================================

REM 启动后端（新窗口）
start "TradingAgents-Backend" cmd /k "chcp 65001 >nul && cd /d "%ROOT%" && "%VENV_DIR%\Scripts\python.exe" -m backend --port 8000 --reload false"

REM 等待后端就绪
timeout /t 5 /nobreak >nul

REM 启动前端（新窗口）
start "TradingAgents-Frontend" cmd /k "chcp 65001 >nul && cd /d "%ROOT%frontend" && call npm run dev"

echo.
echo 两个服务窗口已启动，等待浏览器打开...
echo 如果浏览器未自动打开，请手动访问: http://localhost:3000

REM 尝试自动打开浏览器（等前端就绪）
timeout /t 8 /nobreak >nul
start http://localhost:3000

echo.
echo 部署完成！如遇问题请查看两个服务窗口的报错信息。
pause
