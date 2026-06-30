#!/bin/bash
# 渥古灯饰 — 启动 Dashboard(局域网访问地址由 api_server.py 自动探测并打印)
cd "$(dirname "$0")"
source .venv/bin/activate 2>/dev/null || { echo "请先运行 ./setup.sh"; exit 1; }
python api_server.py