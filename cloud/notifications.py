"""§8.1 自助注册通知：可插拔邮件后端。

- ``SmtpNotifier``：配置 SMTP_HOST 即启用（端口/账号/STARTTLS 走环境变量）；
- ``LogNotifier``：默认本地后端，把激活信写入 ``cloud/logs/signup-mail.log``
  （本地开发/离线可用，发信内容含明文一次性链接）。

调用方（signup）只依赖 :class:`EmailNotifier` 协议；测试注入内存 fake，不依赖网络。
"""
from __future__ import annotations

import json
import logging
import os
import smtplib
from email.mime.text import MIMEText
from pathlib import Path
from typing import Protocol

log = logging.getLogger("cloud.notifications")

DEFAULT_FROM = "no-reply@fitfeverwear.local"


class EmailNotifier(Protocol):
    def send(self, *, to: str, subject: str, text: str,
             html: str | None = None, sender: str = "") -> bool:
        """返回是否投递成功；失败不应阻断主流程（调用方记日志）。"""


class LogNotifier:
    """本地落盘「假投递」：写 JSONL，控制台提示；离线/白标私有化默认。"""

    def __init__(self, path: str | None = None):
        self.path = Path(path or os.environ.get(
            "SIGNUP_MAIL_LOG", Path(__file__).resolve().parent / "logs" / "signup-mail.log"))

    def send(self, *, to: str, subject: str, text: str,
             html: str | None = None, sender: str = "") -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        record = {"to": to, "subject": subject, "text": text,
                  "sender": sender or DEFAULT_FROM}
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        log.info("[signup-mail] 已写入 %s（未配置 SMTP，离线投递）：%s -> %s",
                 self.path, to, subject)
        return True


class SmtpNotifier:
    """最小 SMTP 发送器：STARTTLS + 可选认证；异常降级为 False。"""

    def __init__(self, *, host: str, port: int = 587, username: str = "",
                 password: str = "", tls: str = "starttls",
                 sender: str = DEFAULT_FROM, timeout: float = 10.0):
        self.host = host
        self.port = int(port)
        self.username = username
        self.password = password
        self.tls = tls.lower()
        self.sender = sender
        self.timeout = timeout

    def send(self, *, to: str, subject: str, text: str,
             html: str | None = None, sender: str = "") -> bool:
        from_addr = sender or self.sender
        msg = MIMEText(html or text, "html" if html else "plain", "utf-8")
        msg["Subject"] = subject
        msg["From"] = from_addr
        msg["To"] = to
        try:
            with smtplib.SMTP(self.host, self.port, timeout=self.timeout) as smtp:
                if self.tls == "starttls":
                    smtp.starttls()
                elif self.tls == "ssl":
                    pass  # SMTP_SSL 场景由调用方自行包装，本实现不支持时视为 False
                if self.username:
                    smtp.login(self.username, self.password)
                smtp.sendmail(self.sender, [to], msg.as_string())
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("[smtp] 投递失败 %s@%s:%s -> %s", self.username, self.host,
                        self.port, exc)
            return False


def get_notifier(*, sender: str = "") -> EmailNotifier:
    """按环境选择后端：SMTP_HOST 存在用 SMTP，否则 Log（离线可用）。"""
    host = os.environ.get("SMTP_HOST", "").strip()
    if not host:
        return LogNotifier()
    return SmtpNotifier(
        host=host,
        port=int(os.environ.get("SMTP_PORT", "587")),
        username=os.environ.get("SMTP_USER", ""),
        password=os.environ.get("SMTP_PASSWORD", ""),
        tls=os.environ.get("SMTP_TLS", "starttls"),
        sender=sender or os.environ.get("MAIL_FROM", DEFAULT_FROM),
    )
