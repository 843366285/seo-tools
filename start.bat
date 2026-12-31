@echo off
chcp 65001 >nul
title AI-SEO 工具
cd /d "%~dp0"

REM === 解释器选择：项目自带 .venv 优先；其次妙手运行时 Python；最后系统 python ===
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
if defined USED_SYSTEM_PY echo [提示] 未找到 .venv 与妙手运行时 Python，将使用系统 Python 并自动装依赖；对外分发建议用打包 exe。
if not defined PYEXE (
    echo [错误] 未找到 Python，请先安装 Python 3.10 或以上版本
    pause
    exit /b 1
)

REM === 按 requirements.txt 差集检测并安装缺失依赖（scripts/doctor.py） ===
REM 注意：for /f 单引号内联命令不能以引号开头（如 '"%PYEXE%" ...'），
REM cmd 会误解析并报「The filename, directory name, or volume label syntax is
REM incorrect.」，导致 MISSING 为空、静默跳过安装。必须写成 cmd /c ""..."" 。
set "MISSING="
for /f "tokens=*" %%P in ('cmd /c ""%PYEXE%" "%~dp0scripts\doctor.py" --print-missing"') do set "MISSING=%%P"
if not "%MISSING%"=="" (
    echo [提示] 检测到缺少依赖：%MISSING% ，正在自动安装，请稍候...
    "%PYEXE%" -m pip install %MISSING%
    if errorlevel 1 (
        echo [错误] 依赖安装失败，请手动执行：
        echo   "%PYEXE%" -m pip install -r requirements.txt
        pause
        exit /b 1
    )
    REM 装完复检：防止「以为装了其实没装上」，再次静默跳过
    set "MISSING2="
    for /f "tokens=*" %%P in ('cmd /c ""%PYEXE%" "%~dp0scripts\doctor.py" --print-missing"') do set "MISSING2=%%P"
    if not "%MISSING2%"=="" (
        echo [错误] 依赖仍缺失：%MISSING2%
        echo   请手动执行："%PYEXE%" -m pip install -r requirements.txt
        pause
        exit /b 1
    )
    echo [提示] 依赖安装完成。
)

echo ========================================
echo   AI-SEO 工具（浏览器版）
echo   Python: %PYEXE%
echo ========================================
echo.

start "" http://127.0.0.1:5000
"%PYEXE%" app.py

if errorlevel 1 (
    echo.
    echo [错误] 程序异常退出，请把上面的报错信息反馈给技术方。
    pause
)
