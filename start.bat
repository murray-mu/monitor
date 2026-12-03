@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (
  set "PY=py -3"
) else (
  set "PY=python"
)

if not exist .venv (
  echo [1/3] 创建虚拟环境...
  %PY% -m venv .venv || goto :error
)

call .venv\Scripts\activate.bat

echo [2/3] 安装依赖...
python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r requirements.txt || goto :error

echo [3/3] 启动服务，浏览器访问 http://127.0.0.1:8000
python run.py
goto :eof

:error
echo.
echo 启动失败：请确认已安装 Python 3.10+ 并勾选 Add Python to PATH。
pause
