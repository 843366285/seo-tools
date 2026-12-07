@echo off
chcp 65001 >nul
title AI-SEO 工具（桌面版）
cd /d "%~dp0"

REM === 自动寻找带依赖的 Python ===
REM 优先用妙手运行时（已装依赖），其次退回系统 python
set "PYEXE="
for /d %%D in ("%USERPROFILE%\.meituan-catpaw\runtimes\python\versions\*") do (
    if exist "%%D\python.exe" set "PYEXE=%%D\python.exe"
)
if not defined PYEXE (
    where python >nul 2>nul && set "PYEXE=python" && set "USED_SYSTEM_PY=1"
)
if defined USED_SYSTEM_PY (
    echo [提示] 未找到妙手运行时 Python，将使用系统 Python 并自动装依赖；对外分发建议用打包 exe。
)
if not defined PYEXE (
    echo [错误] 未找到 Python，请先安装 Python 3.10 或以上版本
    pause
    exit /b 1
)

REM === 按 requirements.txt 差集检测并安装缺失依赖（scripts/doctor.py） ===
for /f "tokens=*" %%P in ('"%PYEXE%" "%~dp0scripts\doctor.py" --print-missing') do set "MISSING=%%P"
if not "%MISSING%"=="" (
    echo [提示] 检测到缺少依赖：%MISSING% ，正在自动安装，请稍候...
    "%PYEXE%" -m pip install %MISSING%
    if errorlevel 1 (
        echo [错误] 依赖安装失败，请手动执行：
        echo   "%PYEXE%" -m pip install -r requirements.txt
        pause
        exit /b 1
    )
)

echo ========================================
echo   AI-SEO 工具（桌面窗口版）
echo   Python: %PYEXE%
echo ========================================
echo.

"%PYEXE%" desktop.py

if errorlevel 1 (
    echo.
    echo [错误] 程序异常退出，请把上面的报错信息反馈给技术方。
    pause
)
