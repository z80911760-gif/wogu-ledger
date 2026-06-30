#!/bin/bash
# 渥古灯饰 — 启动 Dashboard
cd "$(dirname "$0")"
source .venv/bin/activate 2>/dev/null || { echo "请先运行 ./setup.sh"; exit 1; }
echo "🚀 渥古灯饰 Dashboard"
echo "   本机访问: http://localhost:8899"
LAN_IP=$(ifconfig 2>/dev/null | grep "inet " | grep -v 127.0.0.1 | awk '{print $2}' | head -1)
if [ -n "$LAN_IP" ]; then
  echo "   同事在公司WiFi下访问: http://$LAN_IP:8899"
fi
python api_server.py