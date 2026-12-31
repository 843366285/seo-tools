# §6.6 私有部署 / Agency 白标选项

面向 Agency 档：同一套 `cloud/` 镜像可私有化部署，并以 Agency 品牌对外。
本目录给出「改什么、怎么落库、怎么验证」的最小闭环；不引入任何第三方 SaaS。

## 1. 三层品牌生效顺序

```
tenant_branding（租户级覆盖，Agency 客户专属）
        ↓ 覆盖非空字段
sys_flags brand.*（平台默认值，私有部署时注入）
        ↓
branding.effective() → GET /v1/brand（公开） / 前台页面消费
```

- **平台层**：`BRAND_NAME / BRAND_TAGLINE / BRAND_LOGO_URL / BRAND_PRIMARY_COLOR /
  BRAND_HOME_URL / BRAND_SIGNUP_HEADLINE`（见 [whitelabel.env.example](whitelabel.env.example)）。
- **租户层**：后台「订阅与支付 / 白标品牌」按租户维护名称、Logo、主色、注册页标题、
  自定义域名；或脚本 `--tenant-id --tenant-json`。
- **自定义域名**：`custom_domain` 仅登记，必须把 `domain_status` 置为 `verified`
  才会作为可信域名输出。DNS TXT 持有校验（`_ffverify.<domain>` = `verify_token`）已自动化：
  写入时加 `--verify-domain` 立即校验并回写状态；也可由计划任务 `CloudDomainCheck`
  （SaaS 侧）批量刷新。反代/DNS 配置本身仍由部署方完成。

## 2. 注入步骤

```bash
cp whitelabel.env.example whitelabel.env   # 填写后
set -a; . ./whitelabel.env; set +a         # bash；Windows 用 $env:BRAND_NAME=...
.venv/Scripts/python.exe -m cloud.scripts.whitelabel_apply --from-env
```

脚本走服务层 `branding.set_platform`（校验 + 审计 `brand.platform`），提交后打印生效 JSON。
查看当前值：`.venv/Scripts/python.exe -c "from cloud.db import connect; from cloud.branding import effective; \
print(effective(connect()))"` 或直接 `GET /v1/brand`。

## 3. 租户级示例（Agency 客户）

```bash
.venv/Scripts/python.exe -m cloud.scripts.whitelabel_apply \
  --tenant-id <tenant_uuid> \
  --tenant-json '{"brand_name":"客户品牌","logo_url":"https://cdn.client.com/logo.svg",
                  "primary_color":"#112233","custom_domain":"app.client.com"}' \
  --verify-domain
# 退出码：verified=0（已回写 verified）/ pending=2（TXT 未配）/ failed=3（值不匹配或解析异常）
# 未加 --verify-domain 时域名保持 pending，后续可用 check_custom_domain.py --tenant-id 补校
```

## 4. 与安全/隐私的边界

- `GET /v1/brand` 只返回**平台默认品牌**（无租户上下文）；租户品牌仅后台可见，
  不在公共端点泄露。
- 白标只改展示层与域名登记，**不改授权模型**：License/邀请码/RBAC 仍走原链路。
- 邮件投递链路已具备：`SMTP_HOST`/`SMTP_PORT`/`SMTP_USER`/`SMTP_PASSWORD`/`MAIL_FROM`
  （见 [notifications.py](../../notifications.py)；未配置时降级为本地落盘 `cloud/logs/signup-mail.log`）。
  尚未做的是**邮件模板文案的品牌化/多语言配置**（当前激活信为内置文案）——P3 按需再评估。
- 私有部署建议只暴露反代端口；API/admin 保持回环监听（同 §10.1）。

## 5. 已知边界（P3 内）

- 域名 HTTP 层归属（反代/站点实际指向本部署）未自动探测，只校验 DNS TXT；上线前仍需人工确认反代。
- ~~平台品牌字段没有独立后台页~~（已过期）：平台品牌可经后台「系统/平台品牌」页 `/brand/` 维护（批次 G 起，超管/ops），也可继续用本目录的 env/脚本注入；租户级覆盖走「订阅与支付/白标品牌」页。
- 多语言/多时区未纳入本期。
