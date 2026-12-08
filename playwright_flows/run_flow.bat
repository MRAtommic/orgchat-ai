@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ========================================================
echo   OrgChat AI - Playwright E2E Flow Runner
echo ========================================================
..\webai\.venv\Scripts\python.exe run_playwright_flow.py %*
pause
