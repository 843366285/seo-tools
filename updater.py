#!/usr/bin/env python3
"""在线更新：从 git 远端拉取最新代码，并在更新后热重启应用。

设计约束：
- 只 fetch + 快进合并（--ff-only），绝不 reset / rebase，避免吞掉本地改动；
- config.json、data/、凭据文件均在 .gitignore 中，拉取不会覆盖用户数据；
- 更新成功后由新进程接管、旧进程退出，实现「不重新下载、不重装」。
"""
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import runtime_paths

BASE_DIR = runtime_paths.data_dir()
REMOTE = os.environ.get("SEO_UPDATE_REMOTE", "origin")
BRANCH = os.environ.get("SEO_UPDATE_BRANCH", "main")

FETCH_TIMEOUT = 120
MERGE_TIMEOUT = 60


def _git(args, timeout=60):
    """执行 git 命令，返回 (returncode, output)。"""
    env = dict(os.environ)
    # 禁止 git 弹出凭据输入框：网络或鉴权失败时直接报错，而不是把请求挂死
    env.setdefault("GIT_TERMINAL_PROMPT", "0")
    try:
        p = subprocess.run(
            ["git", "-C", str(BASE_DIR), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
        )
    except FileNotFoundError:
        return 127, "未找到 git 命令，请先安装 Git for Windows"
    except subprocess.TimeoutExpired:
        return 124, f"git {' '.join(args)} 超时（{timeout}s）"
    return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip()


def _to_int(s):
    try:
        return int((s or "0").strip())
    except ValueError:
        return 0


def git_available():
    code, _ = _git(["--version"])
    return code == 0


def is_git_repo():
    return (BASE_DIR / ".git").exists()


def local_version():
    """当前版本信息（git 不可用时返回占位值）。"""
    code, out = _git(["rev-parse", "HEAD"])
    if code != 0:
        return {"commit": "", "short": "", "date": "", "subject": "",
                "branch": BRANCH, "dirty": False}
    _, short = _git(["rev-parse", "--short", "HEAD"])
    _, date = _git(["log", "-1", "--format=%cd", "--date=format:%Y-%m-%d %H:%M"])
    _, subject = _git(["log", "-1", "--format=%s"])
    _, branch = _git(["rev-parse", "--abbrev-ref", "HEAD"])
    _, status = _git(["status", "--porcelain"])
    return {
        "commit": out.strip(),
        "short": short.strip() or out.strip()[:8],
        "date": date.strip(),
        "subject": subject.strip(),
        "branch": branch.strip() or BRANCH,
        "dirty": bool(status.strip()),
    }


def remote_url():
    code, out = _git(["remote", "get-url", REMOTE])
    return out.strip() if code == 0 else ""


def _upstream():
    return f"{REMOTE}/{BRANCH}"


def _has_upstream():
    code, _ = _git(["rev-parse", "--verify", "--quiet", _upstream()])
    return code == 0


def _fetch():
    return _git(["fetch", "--prune", REMOTE, BRANCH], timeout=FETCH_TIMEOUT)


def _count(range_spec):
    _, out = _git(["rev-list", "--count", range_spec])
    return _to_int(out)


def check_update():
    """检查远端是否有新提交（只读操作，不改本地任何文件）。"""
    if not is_git_repo():
        return {"supported": False,
                "reason": "当前目录不是 Git 仓库（可能是解压版），无法在线更新。"}
    if not git_available():
        return {"supported": False,
                "reason": "未检测到 Git。请先安装 Git for Windows 后重试。"}
    if not remote_url():
        return {"supported": False,
                "reason": f"未配置远端 {REMOTE}，无法在线更新。"}

    fcode, fout = _fetch()
    if fcode != 0:
        return {"supported": True, "ok": False,
                "error": f"拉取远端失败：{fout}",
                "remote": remote_url(), "local": local_version()}

    # fetch 之后才有本地的远端跟踪引用，此时才能判断分支是否存在
    if not _has_upstream():
        return {"supported": False,
                "reason": f"远端 {REMOTE} 上不存在 {BRANCH} 分支。",
                "remote": remote_url()}

    _, rshort = _git(["rev-parse", "--short", _upstream()])
    _, rdate = _git(["log", "-1", "--format=%cd", "--date=format:%Y-%m-%d %H:%M", _upstream()])
    _, rsubject = _git(["log", "-1", "--format=%s", _upstream()])
    _, log = _git(["log", "--oneline", "--no-decorate", f"HEAD..{_upstream()}", "-n", "20"])

    behind = _count(f"HEAD..{_upstream()}")
    ahead = _count(f"{_upstream()}..HEAD")
    return {
        "supported": True,
        "ok": True,
        "remote": remote_url(),
        "branch": BRANCH,
        "local": local_version(),
        "remote_head": {
            "short": rshort.strip(),
            "date": rdate.strip(),
            "subject": rsubject.strip(),
        },
        "behind": behind,
        "ahead": ahead,
        "log": [line for line in log.splitlines() if line.strip()],
        "up_to_date": behind == 0,
    }


def apply_update():
    """快进合并远端最新代码，返回新版本信息（不负责重启）。"""
    if not is_git_repo():
        return {"ok": False, "error": "当前目录不是 Git 仓库，无法更新。"}
    if not git_available():
        return {"ok": False, "error": "未检测到 Git，无法更新。"}
    fcode, fout = _fetch()
    if fcode != 0:
        return {"ok": False, "error": f"拉取远端失败：{fout}"}
    if not _has_upstream():
        return {"ok": False, "error": f"远端 {REMOTE} 上不存在 {BRANCH} 分支。"}
    if _count(f"HEAD..{_upstream()}") == 0:
        return {"ok": False, "error": "已经是最新版本，无需更新。"}

    pulled = _count(f"HEAD..{_upstream()}")
    # 只允许快进：本地若有未推送提交或改动，直接报错，不擅自合并
    mcode, mout = _git(["merge", "--ff-only", _upstream()], timeout=MERGE_TIMEOUT)
    if mcode != 0:
        return {"ok": False,
                "error": f"无法直接更新（本地有未推送的提交或改动）：{mout}"}
    return {"ok": True, "pulled": pulled, "updated_to": local_version()}


def restart(delay=3):
    """延迟后由新进程接管，旧进程退出（热更新）。"""
    def _do():
        time.sleep(delay)
        _spawn_and_exit()

    threading.Thread(target=_do, daemon=True).start()
    return True


def _spawn_and_exit():
    exe = sys.executable
    argv = list(sys.argv)
    if argv and argv[0].lower().endswith(".py"):
        # 解释器方式启动：python app.py / python desktop.py
        cmd = [exe, str(Path(argv[0]).resolve())] + argv[1:]
    else:
        # 打包成 exe 的情况
        cmd = [exe] + argv[1:]
    # 只有新进程确实拉起成功才退出旧进程；否则保留旧进程继续提供服务，
    # 避免出现「新的没起来、旧的也没了」的真空状态。
    subprocess.Popen(cmd, close_fds=True)
    os._exit(0)
