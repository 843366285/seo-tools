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


def _existing_instance():
    """同数据目录下是否已有存活实例（单实例互斥）。

    返回已运行实例端口或 None。判定以「port_state 记录的 pid 存活 +
    端口 TCP 可连」为主（health 复核耗时长，单独用会漏判，曾设 2s 导致
    多开未被拦截），/api/health 可达时进一步确认。
    """
    state = runtime_paths.read_port_state()
    if not state:
        return None
    port, pid = state.get("port"), state.get("pid")
    if not port or not pid or not runtime_paths.pid_alive(pid):
        return None
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(1.5)
            if s.connect_ex((HOST, int(port))) != 0:
                return None
    except (OSError, ValueError):
        return None
    try:
        import json as _json
        import urllib.request
        with urllib.request.urlopen(f"http://{HOST}:{port}/api/health", timeout=6) as r:
            info = _json.loads(r.read().decode("utf-8"))
        if r.status == 200 and info.get("ok"):
            return port
    except Exception:
        # TCP 在听且 pid 存活，即使 health 超时也按已有实例处理，避免多开
        pass
    return port


def _notify_already_running(port):
    """windowed 模式无控制台，用系统消息框说明；非 Windows 退化为打印。"""
    msg = (f"AI-SEO 工具已在运行（端口 {port}），本次启动将退出。\n"
           "如需重启，请先关闭现有窗口。")
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, msg, "AI-SEO 工具", 0x40)
    except Exception:
        print(f"[已在运行] {msg}")


def main():
    running = _existing_instance()
    if running:
        _notify_already_running(running)
        return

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

    # pywebview 默认 ALLOW_DOWNLOADS=False，WebView2 会直接取消下载请求，
    # 导致 ⑦ 文件页点「下载」毫无反应；开启后点下载会弹出系统"另存为"对话框。
    # 必须在 create_window/start 之前设置才生效。
    webview.settings['ALLOW_DOWNLOADS'] = True

    # 打开原生窗口
    print(f"[就绪] 正在打开窗口 → http://{HOST}:{port}")
    webview.create_window(
        "AI-SEO 工具",
        f"http://{HOST}:{port}",
        width=1280,
        height=860,
        min_size=(960, 640),
    )
    try:
        webview.start()
    finally:
        runtime_paths.clear_port_state()


if __name__ == "__main__":
    main()
