@echo off
REM 本地模拟部署栈入口（无 Docker）：mock BI + API + 后台。
REM 直接双击即启动；停止用 -Stop。
powershell -ExecutionPolicy Bypass -File "%~dp0run-local-stack.ps1" %*
