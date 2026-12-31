@echo off
title OrgChat AI - Startup
setlocal enabledelayedexpansion

echo ==================================================
echo   OrgChat AI : Server Startup
echo ==================================================
echo.

cd /d "%~dp0webai"

set "PY_EXE="
if exist "..\.venv\Scripts\python.exe" (
    set "PY_EXE=..\.venv\Scripts\python.exe"
) else if exist ".venv\Scripts\python.exe" (
    set "PY_EXE=.venv\Scripts\python.exe"
)

if not defined PY_EXE (
    python --version >nul 2>&1
    if !ERRORLEVEL! NEQ 0 (
        echo [ERROR] ไม่พบ Python หรือ .venv ในเครื่องนี้!
        pause
        exit /b 1
    )
    echo [INFO] กำลังสร้างสภาพแวดล้อมจำลองที่ %~dp0.venv ...
    python -m venv "..\.venv"
    if !ERRORLEVEL! NEQ 0 (
        echo [ERROR] สร้าง .venv ไม่สำเร็จ!
        pause
        exit /b 1
    )
    set "PY_EXE=..\.venv\Scripts\python.exe"
    echo [INFO] กำลังติดตั้ง dependencies ...
    "!PY_EXE!" -m pip install --upgrade pip
    "!PY_EXE!" -m pip install -r "..\requirements.txt"
)

echo [INFO] ใช้ Python: !PY_EXE!
echo [INFO] กำลังเริ่ม Server ที่ http://localhost:5005
echo.

start /b timeout /t 3 /nobreak >nul && start http://localhost:5005

"!PY_EXE!" app_server.py

pause
