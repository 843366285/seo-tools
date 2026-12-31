@echo off
REM F.A.B. 后台生产入口（§10.1 Windows 变体）：仅监听回环，前置反代暴露。
cd /d %~dp0..\..\..
.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:8099 --threads=8 cloud.admin.run:app
