@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "app\backend\.venv\Scripts\python.exe" (
  "app\backend\.venv\Scripts\python.exe" "查看提交论文.py" %*
) else (
  python "查看提交论文.py" %*
)
pause
