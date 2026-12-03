#!/usr/bin/env bash
# 一键启动：创建虚拟环境、安装依赖并运行服务
set -euo pipefail
cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3}"
if ! command -v "$PYTHON" >/dev/null 2>&1; then
  echo "未找到 $PYTHON，请先安装 Python 3.10+。" >&2
  exit 1
fi

if [ ! -d .venv ]; then
  echo "[1/3] 创建虚拟环境…"
  "$PYTHON" -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate

echo "[2/3] 安装依赖…"
python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r requirements.txt

echo "[3/3] 启动服务，浏览器访问 http://127.0.0.1:8000"
exec python run.py
