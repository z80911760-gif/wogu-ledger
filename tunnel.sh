#!/bin/bash
# 渥古灯饰 - 公网隧道启动脚本
# 用法: ./tunnel.sh [serveo|pinggy|cloudflare]
# 默认: serveo (最稳定免费)

set -e
cd "$(dirname "$0")"

PORT="${PORT:-8899}"
MODE="${1:-serveo}"

echo "🔗 渥古灯饰 · 公网隧道"
echo "━━━━━━━━━━━━━━━━━━━━━━"
echo "模式: $MODE | 端口: $PORT"
echo ""

case "$MODE" in
  serveo)
    echo "🌐 启动 serveo 隧道 (免费·持久)..."
    ssh -o StrictHostKeyChecking=no \
        -o ServerAliveInterval=30 \
        -o ExitOnForwardFailure=yes \
        -R 80:localhost:$PORT serveo.net 2>&1 | while read line; do
      echo "$line"
      if echo "$line" | grep -q "Forwarding HTTP traffic from"; then
        URL=$(echo "$line" | grep -o 'https://[^ ]*')
        echo ""
        echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
        echo "✅ 公网地址: $URL"
        echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
      fi
    done
    ;;
  pinggy)
    echo "🌐 启动 pinggy 隧道 (免费·60分钟)..."
    ssh -p 443 \
        -o StrictHostKeyChecking=no \
        -o ServerAliveInterval=30 \
        -o ExitOnForwardFailure=yes \
        -R0:localhost:$PORT a.pinggy.io 2>&1 | while read line; do
      echo "$line"
      if echo "$line" | grep -q "run.pinggy-free.link"; then
        URL=$(echo "$line" | grep -o 'https://[^ ]*\.run\.pinggy-free\.link')
        echo ""
        echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
        echo "✅ 公网地址: $URL"
        echo "⏰ 有效期: 60分钟"
        echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
      fi
    done
    ;;
  cloudflare)
    if ! command -v cloudflared &>/dev/null; then
      echo "📦 安装 cloudflared..."
      brew install cloudflared
    fi
    echo "🌐 启动 Cloudflare 隧道 (免费·CDN加速)..."
    cloudflared tunnel --url http://localhost:$PORT 2>&1 | while read line; do
      echo "$line"
      if echo "$line" | grep -q "trycloudflare.com"; then
        URL=$(echo "$line" | grep -o 'https://[^ ]*\.trycloudflare\.com')
        echo ""
        echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
        echo "✅ 公网地址: $URL"
        echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
      fi
    done
    ;;
  *)
    echo "用法: ./tunnel.sh [serveo|pinggy|cloudflare]"
    echo "默认: serveo"
    exit 1
    ;;
esac