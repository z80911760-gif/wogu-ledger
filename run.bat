@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 渥古灯饰

echo === 渥古灯饰 启动中 ===

where python >nul 2>nul
if errorlevel 1 (
    echo.
    echo [错误] 未检测到 Python。
    echo 请先安装 Python 3.11+: https://www.python.org/downloads/
    echo 安装时务必勾选 "Add python.exe to PATH"，装完后重新双击本文件。
    echo.
    pause
    exit /b 1
)

rem 自愈合：如果 .venv 不是本机能用的真实 Windows 虚拟环境
rem （比如从 Mac 压缩整个文件夹过来，带了用不了的 .venv），自动删掉重建。
if not exist ".venv\Scripts\python.exe" (
    echo [首次运行] 正在创建运行环境，请稍候（只需一次，可能需要几分钟）...
    if exist ".venv" rmdir /s /q ".venv"
    python -m venv .venv
)
call .venv\Scripts\activate.bat

pip install -q -r requirements.txt
if errorlevel 1 (
    echo.
    echo [提示] 部分依赖安装失败，常见是 faiss-cpu（只用于"图片自动匹配"这个次要功能）。
    echo        系统核心功能（导入/编辑/利润/匹配）不受影响，继续启动...
    echo.
)

if not exist "wogu_ledger.db" (
    python -c "from src.db import init_db; init_db(); print('数据库初始化完成（空库）')"
)
if not exist "data\images" mkdir data\images
if not exist "data\thumbnails" mkdir data\thumbnails
if not exist "data\backups" mkdir data\backups

echo.
echo ============================================
echo   启动后下方会出现访问网址，
echo   把"同事访问"那一行网址发给同事，浏览器打开即可
echo   首次启动会打印一个登录密码，请记下来
echo   想停止系统，直接关掉这个黑色窗口就行
echo ============================================
echo.

python api_server.py

pause
