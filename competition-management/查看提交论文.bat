@echo off
chcp 65001 >nul
pushd "%~dp0"
if exist "app\backend\.venv\Scripts\python.exe" (
  "app\backend\.venv\Scripts\python.exe" "view_submissions.py" %*
) else (
  python "view_submissions.py" %*
)
popd
pause
