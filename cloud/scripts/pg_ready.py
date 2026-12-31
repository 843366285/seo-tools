"""本机 zip 版 PostgreSQL 就绪守卫（Python 版，供计划任务/手工执行前调用）。

背景：Windows 开发机上 PostgreSQL 是 zip 发行版、不注册为系统服务，机器重启后
不会自启；计划任务若直连会全部失败（批次 J/K 实测）。PS 包装脚本
``deploy/windows/ensure-pg.ps1`` 已覆盖可由当前用户注册的场景；对**无权重载的
遗留任务**（早期经提权注册）则无法替换动作，故在运维脚本入口再加一道 Python
守卫作为兜底。

行为：
  - 仅 Windows 生效；非 Windows（生产 Linux 由 systemd 管理）直接返回 False；
  - ``PG_BIN_DIR`` / ``PG_DATA_DIR`` 可覆盖默认路径；找不到 ``pg_isready.exe``
    时静默跳过（返回 False），绝不抛错阻断业务；
  - 已在接受连接返回 True；未运行则 ``pg_ctl start -w`` 拉起后再探测一次。

用法：
    from cloud.scripts.pg_ready import ensure_pg
    ensure_pg()
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

DEFAULT_PG_BIN = r"D:\pg\pgsql\pgsql\bin"
DEFAULT_PG_DATA = r"D:\pg\data"


def _run(cmd: list[str], timeout: float, *, capture: bool = True) -> int:
    kwargs = {"capture_output": True} if capture else {
        "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    try:
        return subprocess.run(cmd, timeout=timeout, **kwargs).returncode
    except (OSError, subprocess.SubprocessError):
        return -1


def ensure_pg(*, pg_bin: str | None = None, data_dir: str | None = None,
              timeout: float = 30.0) -> bool:
    """确保 PG 处于 accepting connections；成功 True，无法处理 False（不抛错）。"""
    if sys.platform != "win32":
        return False
    bin_dir = Path(pg_bin or os.environ.get("PG_BIN_DIR") or DEFAULT_PG_BIN)
    ready = bin_dir / "pg_isready.exe"
    if not ready.is_file():
        return False
    if _run([str(ready), "-q"], timeout) == 0:
        return True
    ctl = bin_dir / "pg_ctl.exe"
    if not ctl.is_file():
        return False
    data = Path(data_dir or os.environ.get("PG_DATA_DIR") or DEFAULT_PG_DATA)
    # pg_ctl start 会派生 postgres 服务进程；不捕获其 stdout/stderr，否则服务端
    # 继承管道句柄会让 subprocess.run 一直等到 EOF（表现为守卫挂起）。
    _run([str(ctl), "start", "-D", str(data), "-w", "-t", str(int(timeout))],
         timeout=timeout + 60, capture=False)
    # pg_ctl 个别版本返回码不稳，以最终探活为准
    return _run([str(ready), "-q"], timeout) == 0


if __name__ == "__main__":
    sys.exit(0 if ensure_pg() else 1)
