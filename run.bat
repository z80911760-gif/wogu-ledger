@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\activate.bat" (
    echo 请先双击运行 setup.bat
    pause
    exit /b 1
)
call .venv\Scripts\activate.bat

rem 局域网访问地址由 api_server.py 自动探测并打印（无需在这里解析 ipconfig）
python api_server.py

pause
