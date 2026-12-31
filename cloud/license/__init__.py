"""License 域：Ed25519 签名 JWT（资格凭证）+ 台账 + 吊销 + 域名白名单 + 离线宽限。

设计要点（母方案 §三 / 选型 §4.5）：
- JWT 本体下发客户端缓存（离线 48–72h 运行），服务端只存**台账与吊销状态**；
- 归属靠 license_id（``licenses.id`` == JWT ``lic``），不靠 API Key；
- 到期进入宽限期（``grace.days``）→ ``verify`` 返回 ``readonly=true``，只拦新任务/新发布；
- 私钥从 ``LICENSE_SIGNING_KEY``（PEM）读取；未配置时开发模式在 ``cloud/.license_ed25519``
  生成一次（该文件不入库），**生产必须显式配置**。
"""
