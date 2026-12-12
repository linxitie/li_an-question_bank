# Vault 同步 sidecar：每 15 分钟拉一次，只在有变更时切 current。
# 用 alpine + git；同步器只依赖 Python 标准库 + PyYAML（解析模块注册表/来源）。
FROM python:3.13-alpine

RUN sed -i "s|https://cdn.alpinelinux.org|https://mirrors.aliyun.com/alpine|g; s|https://dl-cdn.alpinelinux.org|https://mirrors.aliyun.com/alpine|g" /etc/apk/repositories \
    && apk add --no-cache git ca-certificates tzdata \
    && addgroup -g 1000 -S vault \
    && adduser -u 1000 -S -G vault -h /home/vault vault \
    && pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple "PyYAML==6.0.2"

WORKDIR /app
COPY deploy/__init__.py /app/deploy/__init__.py
COPY deploy/vault /app/deploy/vault
COPY deploy/vault-sources.yaml /app/deploy/vault-sources.yaml

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    VAULT_ROOT=/vaults \
    VAULT_SOURCES=/app/deploy/vault-sources.yaml

RUN mkdir -p /vaults && chown -R 1000:1000 /vaults
USER 1000:1000

# 常驻控制面 + 后台定时同步；单轮失败只记日志，不退出（下一轮继续）。
CMD ["python", "-m", "deploy.vault.server"]
