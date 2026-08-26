@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo 未找到项目 Python 环境：.venv\Scripts\python.exe
  echo 请先完成项目环境安装。
  pause
  exit /b 1
)

".venv\Scripts\python.exe" "scripts\configure_deepseek.py"
pause
