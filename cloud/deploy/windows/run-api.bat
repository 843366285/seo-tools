@echo off
REM /v1 API 生产入口（§10.1 Windows 变体）：仅监听回环，前置反代暴露。
REM 环境变量从 cloud\.env 读取（DATABASE_URL / LICENSE_SIGNING_KEY 等）。
cd /d %~dp0..\..\..
.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:8070 --threads=8 cloud.api.app:app
