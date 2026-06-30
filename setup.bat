@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo === 渥古灯饰 · 初始化（Windows） ===

where python >nul 2>nul
if errorlevel 1 (
    echo 未检测到 python 命令。
    echo 请先去 https://www.python.org/downloads/ 安装 Python 3.11+
    echo 安装时务必勾选 "Add python.exe to PATH"，否则这里检测不到。
    pause
    exit /b 1
)

if not exist ".venv" (
    python -m venv .venv
)
call .venv\Scripts\activate.bat

pip install -q -r requirements.txt
if errorlevel 1 (
    echo.
    echo ⚠️ 依赖安装出现问题，常见原因是 faiss-cpu 在部分 Windows 环境没有现成安装包。
    echo    这个包只用于"图片自动匹配"这一个次要功能，不影响导入/编辑/利润/匹配等核心功能。
    echo    可以先跳过它继续：
    echo        pip install -r requirements.txt --no-deps
    echo    或者把 requirements.txt 里 faiss-cpu / sentence-transformers 两行删掉再重新安装。
    pause
)

if not exist "wogu_ledger.db" (
    python -c "from src.db import init_db; init_db(); print('数据库初始化完成（空库）')"
) else (
    echo 数据库已存在，跳过初始化（如需重置请先手动删除 wogu_ledger.db）
)

if not exist "data\images" mkdir data\images
if not exist "data\thumbnails" mkdir data\thumbnails
if not exist "data\backups" mkdir data\backups

echo.
echo === 初始化完成 ===
echo 启动: run.bat
echo 首次启动会在窗口里打印一个随机登录密码，请记录；
echo 也可以提前设置固定密码：set WOGU_PASSWORD=你的密码  （在 run.bat 同一个窗口先执行这句再运行 run.bat）
echo.
echo 重要：Windows 防火墙第一次会弹窗询问是否允许网络访问，务必点"允许"，
echo       并同时勾选"专用网络"和"公用网络"（不确定就两个都勾，公司路由器一般算"公用"）。
pause
