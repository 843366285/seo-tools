# -*- mode: python ; coding: utf-8 -*-
import json
import subprocess
from datetime import datetime
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

# 随包版本信息：spec 每次构建生成 build_info.json（exe 内 updater.local_version()
# 的 frozen 分支读取它，健康检查 API 显示「v1.2.0」）。
APP_VERSION = "1.2.0"
# PyInstaller 执行 spec 时不定义 __file__，用其注入的 SPECPATH（spec 所在目录）
try:
    _SPEC_DIR = Path(SPECPATH)  # noqa: F821
except NameError:
    _SPEC_DIR = Path(__file__).resolve().parent


def _git_short():
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(_SPEC_DIR), stderr=subprocess.DEVNULL, text=True,
        ).strip()
    except Exception:
        return "unknown"


# 键名与 updater.local_version() 的读取口径一致（commit / built / version）
_build_info = {
    "version": APP_VERSION,
    "commit": _git_short(),
    "built": datetime.now().strftime("%Y-%m-%d %H:%M"),
}
(_SPEC_DIR / "build_info.json").write_text(
    json.dumps(_build_info, ensure_ascii=False, indent=2), encoding="utf-8"
)

# docs/*.docx 随包：exe 内「帮助中心」可下载手册（frozen 模式 RESOURCE_DIR/docs）
datas = [
    ('web', 'web'),
    ('templates', 'templates'),
('config.example.json', '.'),
('build_info.json', '.'),
('docs/*.docx', 'docs'),
('docs/manual', 'docs/manual'),
]
binaries = []
hiddenimports = ['runtime_paths', 'googleapiclient.discovery', 'google.oauth2.credentials', 'google.auth.transport.requests', 'google_auth_oauthlib.flow']
tmp_ret = collect_all('pywebview')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['desktop.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['mcp'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='fitfeverwear-seo-tool',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
