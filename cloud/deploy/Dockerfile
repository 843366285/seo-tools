# 总后台镜像（§10.1）：同一镜像跑 /v1 API 或 F.A.B. 后台，由 SERVICE 环境变量选择入口。
#
# 构建：docker compose build
# 说明：云中立——镜像只含 cloud/ 子工程与依赖，PG 用官方 pg:16 服务，
#       归档/备份卷可挂 S3 兼容对象存储（见 §10.3）。
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY cloud/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt \
 && groupadd --system app && useradd --system --gid app --home /app app

COPY cloud ./cloud

USER app
EXPOSE 8070 8099

# waitress 承载（listen 0.0.0.0 便于容器网络；对外暴露面由 Caddy/防火墙控制）
CMD ["sh", "-c", "\
if [ \"$SERVICE\" = \"admin\" ]; then \
  exec waitress-serve --listen=0.0.0.0:8099 --threads=8 cloud.admin.run:app; \
else \
  exec waitress-serve --listen=0.0.0.0:8070 --threads=8 cloud.api.app:app; \
fi"]
