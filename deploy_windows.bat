@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul 2>&1
title TradingAgents-Astock Deploy
REM ============================================================
REM  TradingAgents-Astock Windows Deploy Script (v3 stable)
REM  - UTF-8 BOM + CRLF encoding (Windows batch standard)
REM  - ASCII-only control flow (avoids cmd parser crashes)
REM  - Auto detect Python/Node, create venv, install deps
REM  - China mirrors (Tsinghua PyPI + npmmirror)
REM  - Start backend :8000 + frontend :3000
REM
REM  Usage:
REM    deploy_windows.bat          install + start
REM    deploy_windows.bat --start  start only (skip install)
REM    deploy_windows.bat --nomirror  disable china mirrors
REM ============================================================

set "ROOT=%~dp0"
cd /d "%ROOT%"
set "VENV_DIR=%ROOT%.venv"
set "PYTHON_CMD=python"
set "USE_MIRROR=1"
set "MODE=install"

for %%a in (%*) do (
    if /i "%%a"=="--start" set "MODE=start"
    if /i "%%a"=="--nomirror" set "USE_MIRROR=0"
)

echo ============================================================
echo  TradingAgents-Astock Deploy
echo  Mode: !MODE!
if "!USE_MIRROR!"=="1" echo  Mirror: Tsinghua PyPI + npmmirror
echo ============================================================
echo.

REM ================= 1. Check Python =================
echo [1/6] Checking Python...
%PYTHON_CMD% --version >nul 2>&1
if errorlevel 1 (
    echo  [X] Python not found. Install Python 3.11 or 3.12:
    echo      https://www.python.org/downloads/windows/
    echo      Check "Add Python to PATH" during install.
    echo      Then run this script again.
    pause
    exit /b 1
)
for /f "delims=" %%v in ('%PYTHON_CMD% --version 2^>^&1') do echo  [OK] %%v
%PYTHON_CMD% -c "import sys; sys.exit(0 if (3,10)<=sys.version_info[:2]<=(3,12) else 1)" >nul 2>&1
if errorlevel 1 (
    echo  [WARN] Python version not 3.10-3.12, continuing anyway...
)

REM ================= 2. Check Node.js =================
echo [2/6] Checking Node.js...
where node >nul 2>&1
if errorlevel 1 (
    echo  [..] node not in PATH, probing common install dirs...
    set "NODE_FOUND=0"
    REM Standard install dirs
    if exist "C:\Program Files\nodejs\node.exe" (
        set "NODE_DIR=C:\Program Files\nodejs"
        set "NODE_FOUND=1"
    )
    if "!NODE_FOUND!"=="0" if exist "%ProgramFiles%\nodejs\node.exe" (
        set "NODE_DIR=%ProgramFiles%\nodejs"
        set "NODE_FOUND=1"
    )
    if "!NODE_FOUND!"=="0" if exist "%ProgramFiles(x86)%\nodejs\node.exe" (
        set "NODE_DIR=%ProgramFiles(x86)%\nodejs"
        set "NODE_FOUND=1"
    )
    REM nvm-windows style: %APPDATA%\nvm\vX.Y.Z\node.exe
    if "!NODE_FOUND!"=="0" if exist "%APPDATA%\nvm" (
        for /d %%d in ("%APPDATA%\nvm\v*") do (
            if exist "%%d\node.exe" (
                set "NODE_DIR=%%d"
                set "NODE_FOUND=1"
            )
        )
    )
    REM Chocolatey / scoop / local
    if "!NODE_FOUND!"=="0" if exist "%LOCALAPPDATA%\Programs\nodejs\node.exe" (
        set "NODE_DIR=%LOCALAPPDATA%\Programs\nodejs"
        set "NODE_FOUND=1"
    )
    if "!NODE_FOUND!"=="0" if exist "C:\nvm4w\nodejs\node.exe" (
        set "NODE_DIR=C:\nvm4w\nodejs"
        set "NODE_FOUND=1"
    )
    if "!NODE_FOUND!"=="1" (
        echo  [OK] Found node at !NODE_DIR!
        set "PATH=!NODE_DIR!;!PATH!"
    ) else (
        echo  [X] Node.js not found.
        echo      Install Node.js 18+ (LTS): https://nodejs.org/zh-cn/download
        echo      After install, RESTART the cmd/terminal, then run again.
        echo      If installed via nvm, run: nvm use latest
        pause
        exit /b 1
    )
)
for /f "delims=" %%v in ('node --version 2^>^&1') do echo  [OK] Node %%v

REM ================= 3. Check .env =================
echo [3/6] Checking .env...
if not exist "%ROOT%.env" (
    if exist "%ROOT%.env.example" (
        copy "%ROOT%.env.example" "%ROOT%.env" >nul
        echo  [OK] Created .env from .env.example
    ) else (
        echo  [X] .env not found and no .env.example!
        pause
        exit /b 1
    )
)
REM Check if DEEPSEEK_API_KEY is filled (not empty placeholder)
set "KEY_SET=0"
for /f "tokens=1,2 delims==" %%a in ('findstr /b "DEEPSEEK_API_KEY" "%ROOT%.env"') do (
    if not "%%b"=="" if not "%%b"=="***" set "KEY_SET=1"
)
if "!KEY_SET!"=="0" (
    echo.
    echo  **********************************************************
    echo  *  Please set DEEPSEEK_API_KEY in .env first:           *
    echo  *  1. Open .env in Notepad                              *
    echo  *  2. Edit line:  DEEPSEEK_API_KEY=your_key_here        *
    echo  *  3. Get key at: https://platform.deepseek.com/        *
    echo  *  4. Save, then run this script again                 *
    echo  **********************************************************
    echo.
    pause
    exit /b 0
)
echo  [OK] DEEPSEEK_API_KEY detected

REM ================= Start-only mode =================
if "!MODE!"=="start" goto :start_services

REM ================= 4. Create venv + install python deps =================
echo [4/6] Preparing Python venv...
if not exist "%VENV_DIR%\Scripts\python.exe" (
    echo  Creating venv...
    %PYTHON_CMD% -m venv "%VENV_DIR%"
    if errorlevel 1 (
        echo  [X] Failed to create venv!
        pause
        exit /b 1
    )
) else (
    echo  [OK] venv exists
)
set "PYTHON_CMD=%VENV_DIR%\Scripts\python.exe"

echo  Installing Python deps (first time 5-15 min, be patient)...
"%PYTHON_CMD%" -m pip install --upgrade pip -q
if "!USE_MIRROR!"=="1" (
    echo  [Mirror] Tsinghua PyPI...
    "%PYTHON_CMD%" -m pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple >nul 2>&1
)
echo  [1/2] Core deps (pyproject.toml)...
"%PYTHON_CMD%" -m pip install -e . -q
if errorlevel 1 (
    echo  [WARN] pip install -e . failed, trying requirements.txt...
    "%PYTHON_CMD%" -m pip install -r requirements.txt -q
    if errorlevel 1 (
        echo  [X] Core deps install failed!
        pause
        exit /b 1
    )
)
echo  [2/2] Backend deps (FastAPI)...
"%PYTHON_CMD%" -m pip install -r backend\requirements.txt -q
if errorlevel 1 (
    echo  [X] Backend deps install failed!
    pause
    exit /b 1
)
echo  [OK] Python deps installed

REM ================= 5. Install frontend deps =================
echo [5/6] Installing frontend deps (npm install, 2-5 min)...
cd /d "%ROOT%frontend"
if exist node_modules (
    echo  [OK] node_modules exists, skip
) else (
    if "!USE_MIRROR!"=="1" (
        echo  [Mirror] npmmirror...
        call npm config set registry https://registry.npmmirror.com
    )
    call npm install
    if errorlevel 1 (
        echo  [X] npm install failed!
        echo      Check Node.js install (node -v)
        pause
        exit /b 1
    )
    echo  [OK] Frontend deps installed
)
cd /d "%ROOT%"

REM ================= 6. Start services =================
:start_services
echo [6/6] Starting services...
echo  Backend: http://localhost:8000/docs
echo  Frontend: http://localhost:3000
echo.

start "TradingAgents-Backend" cmd /k "chcp 65001 >nul && cd /d "%ROOT%" && "%VENV_DIR%\Scripts\python.exe" -m backend --port 8000 --reload false"

echo  Waiting for backend...
set /a tries=0
:wait_backend
timeout /t 2 /nobreak >nul
set /a tries+=1
curl -s -o nul http://localhost:8000/api/health 2>nul
if not errorlevel 1 (
    echo  [OK] Backend ready
    goto backend_ready
)
if !tries! GEQ 30 (
    echo  [WARN] Backend not ready in 60s, starting frontend anyway...
    goto backend_ready
)
goto wait_backend

:backend_ready
start "TradingAgents-Frontend" cmd /k "chcp 65001 >nul && cd /d "%ROOT%frontend" && call npm run dev"

echo  Waiting for frontend (first compile 30-60s)...
timeout /t 10 /nobreak >nul
start http://localhost:3000

echo.
echo ============================================================
echo  Done! Browser opened http://localhost:3000
echo  - Keep both black windows open (closing stops services)
echo  - Next time: double-click this script again (fast start)
echo  - Start only: deploy_windows.bat --start
echo ============================================================
pause
