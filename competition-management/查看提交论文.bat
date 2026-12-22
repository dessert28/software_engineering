@echo off
chcp 65001 >nul
title Paper Upload Monitor - watch mode
pushd "%~dp0"
if exist "app\backend\.venv\Scripts\python.exe" (
  "app\backend\.venv\Scripts\python.exe" "view_submissions.py" --watch %*
) else (
  python "view_submissions.py" --watch %*
)
popd
pause
