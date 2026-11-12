@echo off
chcp 65001 >nul
title AI-SEO工具（试运行）（桌面版）
cd /d "%~dp0"

REM === 自动寻找带依赖的 Python ===
REM 优先用妙手运行时（已装依赖），其次退回系统 python
set "PYEXE="
for /d %%D in ("%USERPROFILE%\.meituan-catpaw\runtimes\python\versions\*") do (
    if exist "%%D\python.exe" set "PYEXE=%%D\python.exe"
)
if not defined PYEXE (
    where python >nul 2>nul && set "PYEXE=python"
)
if not defined PYEXE (
    echo [错误] 未找到 Python，请先安装 Python 3.10 或以上版本
    pause
    exit /b 1
)

REM === 检查依赖，缺失则自动安装 ===
"%PYEXE%" -c "import flask, webview, pandas, requests, openpyxl" 2>nul
if errorlevel 1 (
    echo [提示] 检测到缺少依赖，正在自动安装，请稍候...
    "%PYEXE%" -m pip install flask pywebview pandas requests openpyxl python-dotenv google-api-python-client google-auth
    if errorlevel 1 (
        echo [错误] 依赖安装失败，请手动执行：
        echo   "%PYEXE%" -m pip install -r requirements.txt
        pause
        exit /b 1
    )
)

echo ========================================
echo   AI-SEO工具（试运行）（桌面窗口版）
echo   Python: %PYEXE%
echo ========================================
echo.

"%PYEXE%" desktop.py

if errorlevel 1 (
    echo.
    echo [错误] 程序异常退出，请把上面的报错信息反馈给技术方。
    pause
)
