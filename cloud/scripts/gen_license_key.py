"""生成 License 签名密钥（Ed25519）并输出部署所需的注入信息。

用途：生产/私有部署前生成**固定**签名身份，把私钥 PEM 注入 compose 的
``LICENSE_SIGNING_KEY``（或用 --pem-file 落到受限权限文件）。服务形态
（``SERVICE=api/admin``）禁止自动生成密钥——重建或多副本会各自生成不同私钥，
导致已签发 License 全部验签失败且不可恢复。

用法（仓库根执行）：

    .venv\\Scripts\\python.exe -m cloud.scripts.gen_license_key
    .venv\\Scripts\\python.exe -m cloud.scripts.gen_license_key --pem-file cloud\\.license_ed25519

输出 JSON：``private_key_pem``（注入环境变量；含换行，compose 可用引号包裹）、
``public_key_fingerprint``（客户端可比对的 SHA-256 指纹）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from cloud.license.crypto import (  # noqa: E402
    KEY_ENV,
    public_key_fingerprint,
    public_key_pem,
)
from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402


def generate() -> tuple[str, str]:
    """返回 (私钥 PEM, 公钥 SHA-256 指纹)。"""
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    return pem, public_key_fingerprint(key)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="生成 License 签名密钥（Ed25519）")
    ap.add_argument("--pem-file", type=Path,
                    help="可选：把私钥写入该文件（请自行设置 600 权限，勿提交入库）")
    args = ap.parse_args(argv)

    pem, fingerprint = generate()
    if args.pem_file:
        args.pem_file.write_text(pem, encoding="utf-8")
        os.chmod(args.pem_file, 0o600)
        print(f"[gen-license-key] 私钥已写入 {args.pem_file}（权限 600）", file=sys.stderr)
    print(json.dumps({
        "inject_env": KEY_ENV,
        "private_key_pem": pem,
        "public_key_fingerprint": fingerprint,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
