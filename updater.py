#!/usr/bin/env python3
"""在线更新：从 git 远端拉取最新代码，并在更新后热重启应用。

设计约束：
- 只 fetch + 快进合并（--ff-only），绝不 reset / rebase，避免吞掉本地改动；
- config.json、data/、凭据文件均在 .gitignore 中，拉取不会覆盖用户数据；
- 合并前后对受保护文件做字节级校验，被改写/删除时自动从快照还原；
- 更新成功后由新进程接管、旧进程退出，实现「不重新下载、不重装」。
"""
import json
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

# Windows 下给子进程加 CREATE_NO_WINDOW：GUI 程序（打包 exe）fork git/cmd 等
# 控制台程序时不再分配/弹出控制台窗口（Win11 默认控制台宿主为 Windows Terminal，
# 会激活 WT 生成会话残窗，表现为「双击后一直冒黑窗」）。非 Windows 恒为 0。
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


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
            creationflags=_NO_WINDOW,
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


def _local_version_uncached():
    """当前版本信息（git 不可用时读随包 build_info.json，仍失败才返回占位值）。"""
    code, out = _git(["rev-parse", "HEAD"])
    if code != 0:
        info = None
        try:
            info = json.loads((runtime_paths.resource_dir() / "build_info.json")
                              .read_text(encoding="utf-8"))
        except Exception:
            info = None
        if info:
            short = (info.get("commit") or "")[:8]
            return {"commit": info.get("commit", ""), "short": short,
                    "date": info.get("built", ""),
                    "subject": "v" + str(info.get("version", "")),
                    "branch": BRANCH, "dirty": False,
                    "version": info.get("version", "")}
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


# exe 内每次调用 local_version 都会 fork 数个 git 子进程（未隐藏窗口时即黑窗来源）；
# 打包态版本信息天然稳定，缓存一次即可。源码模式不缓存，保证开发期实时。
_VERSION_CACHE = []


def local_version():
    if runtime_paths.is_frozen() and _VERSION_CACHE:
        return dict(_VERSION_CACHE[0])
    info = _local_version_uncached()
    if runtime_paths.is_frozen() and not _VERSION_CACHE:
        _VERSION_CACHE.append(info)
    return info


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


# ---------- 更新保护：用户配置/凭据绝不被在线更新覆盖 ----------
# 原则：「检查更新」只动代码；这些路径是用户资产，任何情况下不允许被合并改写。
# 虽然 .gitignore 已排除它们，仍做合并前后字节级校验与还原，防未来规则被破坏。
GUARD_EXACT = (
    "config.json",            # 当前客户配置（密钥、站点、AI provider…）
    "gsc_credentials.json",   # GSC OAuth 凭据
    "data/published_urls.txt",  # 已发布 URL 登记
    "data/setup_decisions.json",  # 待接入项决策登记
    "data/serp_seed_log.json",    # SERP 增量采集记录
)


def _guard_files():
    """当前存在的受保护文件列表。"""
    out = []
    for rel in GUARD_EXACT:
        p = BASE_DIR / rel
        if p.is_file():
            out.append(p)
    prof = BASE_DIR / "data" / "profiles"
    if prof.is_dir():
        out.extend(sorted(prof.glob("*.json")))
        act = prof / "active.txt"
        if act.is_file():
            out.append(act)
    return out


def _guard_snapshot():
    """读取受保护文件的字节快照 {相对路径: bytes}。"""
    snap = {}
    for p in _guard_files():
        try:
            snap[p.relative_to(BASE_DIR).as_posix()] = p.read_bytes()
        except OSError:
            continue
    return snap


def _guard_verify(snap):
    """合并后逐字节比对；被改写的从快照还原。返回 (restored, missing)。"""
    restored, missing = [], []
    for rel, data in snap.items():
        p = BASE_DIR / rel
        try:
            changed = p.read_bytes() != data
        except OSError:
            changed = True  # 文件被合并删除了，同样需要还原
        if not changed:
            continue
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            restored.append(rel)
        except OSError:
            missing.append(rel)
    return restored, missing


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
    guard_snap = _guard_snapshot()
    # 只允许快进：本地若有未推送提交或改动，直接报错，不擅自合并
    mcode, mout = _git(["merge", "--ff-only", _upstream()], timeout=MERGE_TIMEOUT)
    restored, missing = _guard_verify(guard_snap)
    guard_info = {"protected": len(guard_snap), "restored": restored, "missing": missing}
    if mcode != 0:
        return {"ok": False,
                "error": f"无法直接更新（本地有未推送的提交或改动）：{mout}",
                "config_guard": guard_info}
    result = {"ok": True, "pulled": pulled, "updated_to": local_version(),
              "config_guard": guard_info}
    if missing:
        result["warning"] = f"以下配置文件在更新中丢失且未能还原：{', '.join(missing)}"
    return result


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
    subprocess.Popen(cmd, close_fds=True, creationflags=_NO_WINDOW)
    os._exit(0)
