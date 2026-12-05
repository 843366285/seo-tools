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
import sys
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
