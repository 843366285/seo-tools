#!/usr/bin/env python3
"""桌面启动器（方案 A）：Flask 本地服务 + pywebview 原生窗口
打包成单个 .exe 后，双击即用，无需安装 Python。
"""
import os
import socket
import sys
import threading
import time
from pathlib import Path

import runtime_paths
import webview

BASE_DIR = runtime_paths.data_dir()
if not runtime_paths.is_frozen():
    # 源码模式：把仓库根加进模块搜索路径；打包后 PyInstaller 引导器已处理
    sys.path.insert(0, str(runtime_paths.resource_dir()))

from app import app  # noqa: E402

HOST = "127.0.0.1"
PORT = 5000


def find_free_port(preferred=PORT, max_tries=20):
    """优先用 preferred，被占用则顺延"""
    for port in range(preferred, preferred + max_tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex((HOST, port)) != 0:
                return port
    return preferred


def run_server(port):
    app.run(host=HOST, port=port, debug=False, use_reloader=False)


def main():
    port = find_free_port()
    if port != PORT:
        print(f"[提示] 端口 {PORT} 已被占用，自动改用 {port}")

    # 登记真实监听端口，让看门狗（若有）探测同一个端口而不是固定 5000
    runtime_paths.write_port_state(port, os.getpid())

    # 后台启动 Flask
    t = threading.Thread(target=run_server, args=(port,), daemon=True)
    t.start()

    # 等待服务就绪
    for _ in range(40):
        try:
            import urllib.request
            urllib.request.urlopen(f"http://{HOST}:{port}/", timeout=1)
            break
        except Exception:
            time.sleep(0.3)

    # 打开原生窗口
    print(f"[就绪] 正在打开窗口 → http://{HOST}:{port}")
    webview.create_window(
        "AI-SEO 工具",
        f"http://{HOST}:{port}",
        width=1280,
        height=860,
        min_size=(960, 640),
    )
    # pywebview 默认 ALLOW_DOWNLOADS=False，WebView2 会直接取消下载请求，
    # 导致 ⑦ 文件页点「下载」毫无反应；开启后点下载会弹出系统"另存为"对话框
    webview.settings['ALLOW_DOWNLOADS'] = True
    try:
        webview.start()
    finally:
        runtime_paths.clear_port_state()


if __name__ == "__main__":
    main()
