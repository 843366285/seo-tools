#!/usr/bin/env python3
"""运行形态路径基准：源码模式 vs PyInstaller 打包（onefile / onedir）。

背景：打包成单文件 exe 后，``Path(__file__)`` 指向解包临时目录（每次启动都不同），
若把 config.json / data/ 写在那里，退出即丢。因此区分两类根目录：

- ``resource_dir()``：随包静态资源（web/、templates/、config.example.json），
  只读，从 PyInstaller 的 _MEIPASS 或仓库根读取；
- ``data_dir()``：可写用户数据（config.json、data/、凭据文件），
  打包形态下固定落在 **exe 所在目录**，源码模式下即仓库根。

CLI 脚本与 MCP server 以源码方式运行（frozen=False），行为完全不变。
"""
import json
import os
import sys
import time
from pathlib import Path


def is_frozen() -> bool:
    """是否运行在 PyInstaller 打包产物中。"""
    return getattr(sys, "frozen", False)


def resource_dir() -> Path:
    """随包静态资源根目录（只读）。"""
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
        # onedir 兜底：可执行文件旁 _internal/
        return Path(sys.executable).resolve().parent / "_internal"
    return Path(__file__).resolve().parent


def data_dir() -> Path:
    """可写用户数据根目录：exe 所在目录（打包）或仓库根（源码）。"""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


# ---------- 运行时状态（端口登记） ----------

def runtime_state_dir() -> Path:
    """可写运行时状态目录（端口登记等）：data/runtime，与随包只读资源分离。"""
    return data_dir() / "data" / "runtime"


def write_port_state(port, pid=0):
    """登记当前服务的真实监听端口与 PID，供看门狗等外部组件发现。

    背景：桌面版端口会自动顺延（5000 被占时用 5001+），固定探测 5000
    的看门狗会看不见它并反复拉起第二个实例。
    """
    d = runtime_state_dir()
    d.mkdir(parents=True, exist_ok=True)
    p = d / "port.json"
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"port": int(port), "pid": int(pid),
                               "ts": time.time()}, ensure_ascii=False),
                  encoding="utf-8")
    tmp.replace(p)
    return p


def read_port_state():
    """读取端口登记；缺失/损坏返回 None（调用方回落后备端口）。"""
    try:
        return json.loads((runtime_state_dir() / "port.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError):
        return None


def clear_port_state():
    try:
        (runtime_state_dir() / "port.json").unlink()
    except OSError:
        pass


def pid_alive(pid) -> bool:
    """PID 是否存活。

    Windows 上 os.kill(pid, 0) 语义不可靠（会走 TerminateProcess），改用
    OpenProcess + GetExitCodeProcess（STILL_ACTIVE=259）；非 Windows 用信号 0。
    """
    if not pid:
        return False
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if os.name == "nt":
        import ctypes

        query = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(query, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong(0)
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return bool(ok) and code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False
