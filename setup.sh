#!/bin/bash
# 渥古灯饰 — 一键初始化(任意机器可用，不依赖任何本机个人文件)
set -e
cd "$(dirname "$0")"

echo "=== 渥古灯饰 · 初始化 ==="

# 虚拟环境
if [ ! -d ".venv" ]; then
    python3 -m venv .venv
fi
source .venv/bin/activate
pip install -q -r requirements.txt

# 初始化空数据库（不覆盖已有数据；首次运行才建库）
if [ ! -f "wogu_ledger.db" ]; then
    python -c "from src.db import init_db; init_db(); print('数据库初始化完成（空库）')"
else
    echo "数据库已存在，跳过初始化（如需重置请先手动删除 wogu_ledger.db）"
fi

mkdir -p data/images data/thumbnails data/backups

echo ""
echo "=== 初始化完成 ==="
echo "启动: ./run.sh"
echo "首次启动会在终端打印一个随机登录密码，请记录；"
echo "也可以提前设置固定密码：export WOGU_PASSWORD=你的密码"
