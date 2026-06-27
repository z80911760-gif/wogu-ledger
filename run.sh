#!/bin/bash
# 渥古灯饰 — 启动 Dashboard
cd "$(dirname "$0")"
source .venv/bin/activate 2>/dev/null || { echo "请先运行 ./setup.sh"; exit 1; }
echo "🚀 渥古灯饰 Dashboard → http://localhost:8899"
python api_server.py