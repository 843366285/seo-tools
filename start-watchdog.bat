@echo off
chcp 65001 >nul
title AI-SEO工具 看门狗（服务挂掉自动重启）
cd /d "%~dp0"

REM === 与 start-desktop.bat 相同的解释器选择：.venv 优先，其次妙手运行时，最后系统 python ===
set "PYEXE="
if exist "%~dp0.venv\Scripts\python.exe" (
    set "PYEXE=%~dp0.venv\Scripts\python.exe"
    set "USED_VENV=1"
)
if not defined PYEXE (
    for /d %%D in ("%USERPROFILE%\.meituan-catpaw\runtimes\python\versions\*") do (
        if exist "%%D\python.exe" set "PYEXE=%%D\python.exe"
    )
)
if not defined PYEXE (
    where python >nul 2>nul && set "PYEXE=python" && set "USED_SYSTEM_PY=1"
)
if defined USED_VENV echo [提示] 使用项目虚拟环境 .venv
if defined USED_SYSTEM_PY echo [提示] 未找到 .venv 与妙手运行时 Python，将使用系统 Python。
if not defined PYEXE (
    echo [错误] 未找到 Python，请先安装 Python 3.10 或以上版本
    pause
    exit /b 1
)

echo ========================================
echo   AI-SEO工具 看门狗
echo   每 30 秒探测一次；服务假死会自动结束并重启
echo   日志：data\logs\watchdog.log
echo ========================================
echo.
echo 提示：面板本身照常启动，本程序在后台默默守护。
echo 关闭此窗口即停止看门狗。
echo.

"%PYEXE%" "%~dp0scripts\watchdog.py"

pause
