#!/usr/bin/env python3
"""看门狗：监测本地 Web 服务，挂掉或假死时自动拉起。

目标端口解析顺序：--port > 运行登记 data/runtime/port.json（PID 存活）> 5000。
桌面版 5000 被占时会自动顺延（如 5001），靠登记端口保证看到同一个实例；
否则固定探测 5000 会看不见它，并反复拉起第二个进程（同 data/ 双写）。

用法：
    python scripts/watchdog.py            # 常驻，每 30s 探测一次
    python scripts/watchdog.py --once     # 只探测一次（不通则拉起），用于排障
    python scripts/watchdog.py --interval 60
    python scripts/watchdog.py --port 5001  # 强制指定端口

日志写入 data/logs/watchdog.log，可在「面板 → 帮助 → 运行日志」中查看。
注意：只在端口无人监听、或端口在听但 /api/health 无响应（假死）时才重启，
不会去动正在正常服务的实例。
"""
import argparse
import datetime
import http.client
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Windows：所有子进程（netstat/powershell/taskkill/拉起的 app）均加
# CREATE_NO_WINDOW，避免看门狗运行时弹出黑色控制台窗口。非 Windows 恒为 0。
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

import runtime_paths  # noqa: E402

LOG_DIR = ROOT / "data" / "logs"
LOG_FILE = LOG_DIR / "watchdog.log"
APP_SCRIPT = ROOT / "app.py"

HOST = "127.0.0.1"
DEFAULT_PORT = 5000


def resolve_port(cli_port=0):
    """目标端口：显式 --port > 运行登记（data/runtime/port.json，PID 存活）> 5000。"""
    if cli_port:
        return cli_port
    state = runtime_paths.read_port_state()
    if state and state.get("port") and runtime_paths.pid_alive(state.get("pid")):
        return int(state["port"])
    return DEFAULT_PORT


def log(msg):
    line = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
    print(line, flush=True)
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def port_listening(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(2)
        return s.connect_ex((HOST, port)) == 0


def health_ok(port, timeout=5):
    """用标准库直连探测，绕开系统代理环境变量对 127.0.0.1 的干扰。"""
    try:
        conn = http.client.HTTPConnection(HOST, port, timeout=timeout)
        conn.request("GET", "/api/health")
        resp = conn.getresponse()
        body = resp.read().decode("utf-8", errors="replace")
        conn.close()
        compact = body.replace(" ", "").replace("\n", "")
        return resp.status == 200 and '"ok":true' in compact
    except Exception:
        return False


def _is_our_app_cmdline(pid):
    """确认该 PID 确实是本项目的 app.py，避免误杀其他占用端口的程序。"""
    if os.name != "nt":
        return True
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}').CommandLine"],
            capture_output=True, text=True, timeout=10,
            creationflags=_NO_WINDOW,
        ).stdout or ""
        return "app.py" in out and "watchdog" not in out
    except Exception:
        return False


def _listener_pids(port):
    """找出监听指定端口的 app.py 进程 PID（Windows netstat 解析）。"""
    pids = set()
    try:
        out = subprocess.run(
            ["netstat", "-ano", "-p", "tcp"], capture_output=True, text=True, timeout=10,
            creationflags=_NO_WINDOW,
        ).stdout
        for ln in out.splitlines():
            if f":{port}" in ln and "LISTENING" in ln.upper():
                parts = ln.split()
                if parts and parts[-1].isdigit():
                    pid = int(parts[-1])
                    if _is_our_app_cmdline(pid):
                        pids.add(pid)
    except Exception:
        pass
    return pids


def kill_port_listeners(port):
    """端口被假死的 app.py 占用时，先结束监听者再重启。"""
    killed = []
    for pid in _listener_pids(port):
        if pid == os.getpid():
            continue
        try:
            subprocess.run(
                ["taskkill", "/F", "/PID", str(pid)],
                capture_output=True,
                timeout=10,
                creationflags=_NO_WINDOW,
            )
            killed.append(pid)
        except Exception:
            pass
    return killed


def start_app(port):
    """以分离进程方式拉起 app.py（带 --port，避免登记端口与实际不一致）。"""
    out = LOG_DIR / "app.out.log"
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    flags = _NO_WINDOW
    if os.name == "nt":
        flags |= getattr(subprocess, "DETACHED_PROCESS", 0x8) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200
        )
    try:
        with out.open("ab") as fh:
            proc = subprocess.Popen(
                [sys.executable, str(APP_SCRIPT), "--port", str(port)],
                stdout=fh,
                stderr=subprocess.STDOUT,
                creationflags=flags,
                close_fds=True,
            )
        time.sleep(3)
        if proc.poll() is not None:
            log(f"启动进程已退出（code={proc.returncode}），详见 {out}")
        else:
            log(f"已拉起 app.py（pid={proc.pid}）")
    except Exception as e:
        log(f"拉起 app.py 失败：{e}")


def _flush_telemetry():
    """顺带上报遥测队列（§9.7）：off 模式 no-op；cloud 模式失败保留等下轮。"""
    try:
        import telemetry

        sent, remaining = telemetry.flush()
        if sent or remaining:
            log(f"遥测上报 {sent} 条（队列剩余 {remaining}）")
    except Exception as e:  # noqa: BLE001 看门狗主流程不受影响
        log(f"遥测上报失败（忽略）：{e}")


def wait_healthy(port, timeout=40):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if health_ok(port):
            return True
        time.sleep(2)
    return False


def main():
    ap = argparse.ArgumentParser(description="AI-SEO工具 看门狗")
    ap.add_argument("--interval", type=int, default=30, help="探测间隔秒数（默认 30）")
    ap.add_argument("--once", action="store_true", help="只探测一次后退出")
    ap.add_argument("--port", type=int, default=0,
                    help="强制指定端口（默认读运行登记 data/runtime/port.json，无登记用 5000）")
    args = ap.parse_args()
    port = resolve_port(args.port)

    log(f"看门狗启动 pid={os.getpid()} interval={args.interval}s "
        f"url=http://{HOST}:{port}/api/health")

    if args.once:
        if health_ok(port):
            log("服务健康，无需操作")
            return
        log("服务不可用，执行一次重启")
        _restart_once(port)
        return

    fails = 0
    while True:
        if health_ok(port):
            fails = 0
            _flush_telemetry()
        else:
            fails += 1
            log(f"第 {fails} 次探测失败（{'端口在听但不响应' if port_listening(port) else '端口无监听'}）")
            killed = []
            if port_listening(port):
                killed = kill_port_listeners(port)
                if killed:
                    log(f"已结束假死监听进程：{killed}")
                    time.sleep(2)
            start_app(port)
            if wait_healthy(port):
                log("重启成功，/api/health 恢复正常")
                fails = 0
            else:
                log("重启后仍未恢复，稍后再试")
        time.sleep(args.interval)


def _restart_once(port):
    killed = []
    if port_listening(port):
        killed = kill_port_listeners(port)
        if killed:
            log(f"已结束假死监听进程：{killed}")
            time.sleep(2)
    start_app(port)
    if wait_healthy(port):
        log("重启成功")
    else:
        log("重启后仍未恢复，请查看 data/logs/app.out.log 与 app.log")


if __name__ == "__main__":
    main()
