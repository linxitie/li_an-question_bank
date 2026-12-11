#!/usr/bin/env python3
"""配置中心自检（P1）。

只做静态读取与校验：不启动容器、不连接数据库、不打印任何密钥值。
用法：
    python deploy/lib/config_check.py --env deploy/.env.school --strict
    python deploy/lib/config_check.py --profile deploy/site.profile --strict
    python deploy/lib/config_check.py --keys          # 打印配置键目录

退出码：0 通过；1 存在错误（strict 下警告也可能升级为错误）。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# Windows 控制台默认 GBK，直接 print 中文/符号会 UnicodeEncodeError。
# 统一 UTF-8 输出；调用方（ops.sh/preflight.sh）同时设置 PYTHONIOENCODING。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

PLACEHOLDER_RE = re.compile(
    r"^(CHANGE_ME|REPLACE_|TODO|your-|example-|<.*>|changeme)", re.IGNORECASE
)

# 配置键目录：键名 -> (分组, 说明)。只登记“系统真实读取”的键，
# 避免模板里塞入无人消费的假开关。来源：backend/app/core/config.py 与 compose。
CATALOG: dict[str, tuple[str, str]] = {
    # A. 必填/编排
    "COMPOSE_PROJECT_NAME": ("A 编排", "compose 项目名，决定容器与网络前缀"),
    "IMAGE_TAG": ("A 编排", "镜像版本号，禁止 latest"),
    "IMAGE_PREFIX": ("A 编排", "镜像仓库前缀"),
    "APP_ENV_FILE": ("A 编排", "compose 注入 backend 的环境文件（容器内路径）"),
    "APP_UID": ("A 编排", "容器运行 UID，须与宿主目录属主一致"),
    "APP_GID": ("A 编排", "容器运行 GID"),
    "HTTP_PORT": ("A 编排", "宿主 HTTP 端口"),
    "HTTPS_PORT": ("A 编排", "宿主 HTTPS 端口（TLS 叠加时）"),
    "TLS_MODE": ("A 编排", "off/selfsigned/letsencrypt"),
    "SCHOOL_DOMAIN": ("A 编排", "学校访问域名"),
    "TZ": ("A 编排", "容器时区"),
    "INSTALL_PLAYWRIGHT_BROWSERS": ("A 编排", "1=构建 full 镜像（含 Chromium）"),
    "BACKEND_VARIANT": ("A 编排", "core=测试/开发；full=学校包（含 Chromium/爬虫）"),
    "DATA_ROOT": ("B 路径", "SQLite 与 foundation 数据根"),
    "STATIC_ROOT": ("B 路径", "题图等静态资源根"),
    "UPLOAD_ROOT": ("B 路径", "上传文件根"),
    "LOG_ROOT": ("B 路径", "日志根"),
    "SQLITE_PATH": ("B 路径", "容器内主库路径"),
    "MINERU_PYTHON": ("B 路径", "MinerU 解释器路径"),
    "VAULT_ROOT": ("B 路径", "联邦知识库根目录"),
    "VAULT_PATH_QUOTE": ("B 路径", "每日金句知识库"),
    "VAULT_PATH_NEWS": ("B 路径", "资讯知识库"),
    "VAULT_PATH_JOB": ("B 路径", "招考信息知识库"),
    "MODERATION_VAULT_DIR": ("B 路径", "舆情审核知识库"),
    "MATERIAL_FILES_DIR": ("B 路径", "资料原件留档目录"),
    # C. 数据库/缓存
    "DB_TYPE": ("C 数据", "当前只支持 sqlite"),
    "DB_HOST": ("C 数据", "MySQL 出口预留"),
    "DB_PORT": ("C 数据", "MySQL 出口预留"),
    "DB_USER": ("C 数据", "MySQL 出口预留"),
    "DB_PASSWORD": ("C 数据", "MySQL 出口预留（密钥）"),
    "DB_NAME": ("C 数据", "MySQL 出口预留"),
    "REDIS_HOST": ("C 数据", "Redis 主机"),
    "REDIS_PORT": ("C 数据", "Redis 端口"),
    "REDIS_PASSWORD": ("C 数据", "Redis 密码（密钥）"),
    "REDIS_DB": ("C 数据", "Redis 库号"),
    # D. 安全/密钥
    "JWT_SECRET_KEY": ("D 密钥", "JWT 签名密钥，≥32 字符（密钥）"),
    "JWT_ALGORITHM": ("D 密钥", "JWT 算法"),
    "JWT_ACCESS_TOKEN_EXPIRE_MINUTES": ("D 密钥", "访问令牌有效期"),
    "BCRYPT_ROUNDS": ("D 密钥", "密码哈希轮数"),
    "LLM_API_KEY": ("D 密钥", "大模型密钥（密钥）"),
    "LLM_API_URL": ("D 密钥", "OpenAI 兼容地址"),
    "LLM_MODEL": ("D 密钥", "模型名"),
    "LLM_TIMEOUT": ("D 密钥", "单次调用超时秒"),
    "LLM_MAX_HISTORY": ("D 密钥", "多轮历史条数"),
    "EMBEDDING_API_KEY": ("D 密钥", "向量模型密钥（密钥）"),
    "EMBEDDING_PROVIDER": ("D 密钥", "off/openai 兼容"),
    "EMBEDDING_BASE_URL": ("D 密钥", "向量服务地址"),
    "EMBEDDING_MODEL": ("D 密钥", "向量模型名"),
    "NOTIFY_SMS_WEBHOOK_URL": ("D 密钥", "短信网关地址"),
    "NOTIFY_SMS_WEBHOOK_TOKEN": ("D 密钥", "短信网关令牌（密钥）"),
    # E. 功能开关
    "WEB_CONCURRENCY": ("E 开关", "必须为 1（SQLite 单写者）"),
    "DEBUG": ("E 开关", "生产必须 false"),
    "LOG_LEVEL": ("E 开关", "日志级别"),
    "UVICORN_LOG_LEVEL": ("E 开关", "uvicorn 日志级别"),
    "MINERU_ENABLED": ("E 开关", "扫描件 OCR 开关"),
    "MINERU_BACKEND": ("E 开关", "pipeline 等"),
    "MINERU_MODEL_SOURCE": ("E 开关", "模型源"),
    "MINERU_TIMEOUT": ("E 开关", "OCR 超时"),
    "HOST": ("E 开关", "监听地址"),
    "PORT": ("E 开关", "容器内端口"),
    "MINIO_ENDPOINT": ("E 开关", "MinIO 地址"),
    "MINIO_BUCKET": ("E 开关", "MinIO 桶"),
    "MINIO_ACCESS_KEY": ("E 开关", "MinIO 访问键（密钥）"),
    "MINIO_SECRET_KEY": ("E 开关", "MinIO 私钥（密钥）"),
    "GRAPH_NEO4J_URI": ("E 开关", "Neo4j 地址"),
    "GRAPH_NEO4J_USER": ("E 开关", "Neo4j 用户"),
    "GRAPH_NEO4J_PASSWORD": ("E 开关", "Neo4j 密码（密钥）"),
    "VECTOR_MILVUS_URI": ("E 开关", "Milvus 地址"),
    "VECTOR_MILVUS_TOKEN": ("E 开关", "Milvus 令牌（密钥）"),
    "NOTIFY_SMS_ENABLED": ("E 开关", "短信提醒开关"),
    "NOTIFY_SMS_TRANSPORT": ("E 开关", "webhook/log"),
    "NOTIFY_SMS_SIGN": ("E 开关", "短信签名"),
    "PARSER_URL": ("E 开关", "parser sidecar 地址；空=本地子进程"),
    "FOUNDATION_ENABLED": ("E 开关", "一致性内核总开关"),
    "MEDIA_STORE_ENABLED": ("E 开关", "媒体资产开关"),
    "OBJECT_STORE_BACKEND": ("E 开关", "local/minio"),
    "GRAPH_BACKEND": ("E 开关", "local/neo4j"),
    "VECTOR_BACKEND": ("E 开关", "off/local/milvus"),
    "WS_RELAY": ("E 开关", "空=单进程；redis=跨 worker"),
    "EVENT_CONSUMER_ENABLED": ("E 开关", "事件消费者"),
    "MODERATION_VAULT_WRITE": ("E 开关", "知识库写盘，默认 false"),
    "CONTENT_GUARD_AUTO_IMPORT": ("E 开关", "审核知识库自动导入"),
    "RECRUITMENT_SOURCE_BATCH": ("E 开关", "招考来源批次"),
    # F. 联邦知识库（P3）
    "VAULT_SYNC_ENABLED": ("F 联邦库", "1=启用成员仓库同步"),
    "VAULT_SYNC_INTERVAL_MINUTES": ("F 联邦库", "同步间隔分钟"),
    "VAULT_SYNC_ALLOWED_HOSTS": ("F 联邦库", "允许的 Git 主机白名单"),
    "VAULT_ROOT": ("F 联邦库", "宿主七模块发布根目录，挂载到 backend 只读"),
    "VAULT_SECRETS_ROOT": ("F 联邦库", "成员仓库 token 目录，挂载到 sidecar /run/secrets"),
    "VAULT_SYNC_URL": ("F 联邦库", "后端访问 vault-sync 控制面的地址"),
    "VAULT_SYNC_INTERVAL_SECONDS": ("F 联邦库", "sidecar 定时同步秒数，默认 900"),
}

REQUIRED = [
    "IMAGE_TAG",
    "COMPOSE_PROJECT_NAME",
    "DATA_ROOT",
    "STATIC_ROOT",
    "UPLOAD_ROOT",
    "LOG_ROOT",
    "JWT_SECRET_KEY",
    "DB_TYPE",
    "SQLITE_PATH",
    "WEB_CONCURRENCY",
]
SECRET_KEYS = [
    "DB_PASSWORD",
    "REDIS_PASSWORD",
    "MINIO_ACCESS_KEY",
    "MINIO_SECRET_KEY",
    "GRAPH_NEO4J_PASSWORD",
    "VECTOR_MILVUS_TOKEN",
    "EMBEDDING_API_KEY",
    "NOTIFY_SMS_WEBHOOK_TOKEN",
]
PATH_KEYS = ["DATA_ROOT", "STATIC_ROOT", "UPLOAD_ROOT", "LOG_ROOT"]
SITE_REQUIRED = [
    "SITE_OS",
    "SITE_DEVICE_TYPE",
    "SITE_PURPOSE",
    "SITE_PRIORITY",
    "SITE_USER_SCALE",
    "SITE_TECH_LEVEL",
    "SITE_DATA_SENSITIVITY",
    "SITE_NETWORK",
    "SITE_SPECIAL_REQUIREMENTS",
    "SITE_BUDGET",
    "SITE_CPU_CORES",
    "SITE_MEMORY_GB",
    "SITE_DISK_GB",
    "SITE_HAS_INTERNET",
    "SITE_ALLOWS_DOCKER",
    "SITE_GATEWAY",
    "SITE_DATA_FS",
]


def parse_env(path: Path) -> dict[str, str]:
    """按 KEY=VALUE 解析，不执行文件内容，不展开变量。"""
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def is_placeholder(value: str) -> bool:
    return bool(PLACEHOLDER_RE.match(value.strip()))


def is_absolute(path: str) -> bool:
    return path.startswith("/") or bool(re.match(r"^[A-Za-z]:[\\/]", path))


def detect_env_name(path: Path) -> str:
    return path.name


def check_env(path: Path, strict: bool) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    if not path.is_file():
        return [f"环境文件不存在：{path}"], warnings

    values = parse_env(path)
    strict = strict or "production" in path.name or "school" in path.name

    for key in REQUIRED:
        if key not in values or values[key] == "":
            errors.append(f"缺少必填键：{key}")
    if values.get("IMAGE_TAG") in {"latest", ""}:
        errors.append("IMAGE_TAG 必须显式填写且不能是 latest")
    if is_placeholder(values.get("IMAGE_TAG", "")):
        errors.append("IMAGE_TAG 仍是占位符")

    jwt = values.get("JWT_SECRET_KEY", "")
    if is_placeholder(jwt):
        errors.append("JWT_SECRET_KEY 仍是占位符，须由用户本人生成后填写")
    elif len(jwt) < 32:
        errors.append(f"JWT_SECRET_KEY 长度不足 32（当前 {len(jwt)}）")

    for key in SECRET_KEYS:
        value = values.get(key, "")
        if value and is_placeholder(value):
            errors.append(f"{key} 仍是占位符")
    llm = values.get("LLM_API_KEY", "")
    if not llm:
        warnings.append("LLM_API_KEY 为空：AI 问答/学习计划不可用（若学校不启用可忽略）")
    elif is_placeholder(llm):
        errors.append("LLM_API_KEY 仍是占位符")

    if values.get("DB_TYPE", "sqlite") != "sqlite":
        errors.append("DB_TYPE 必须为 sqlite（本期不切换数据库引擎）")
    if values.get("WEB_CONCURRENCY", "1") != "1":
        errors.append("WEB_CONCURRENCY 必须为 1（SQLite 单写者）")
    if strict and values.get("DEBUG", "false").lower() == "true":
        errors.append("生产环境 DEBUG 必须为 false")

    for key in PATH_KEYS:
        value = values.get(key, "")
        if not value:
            continue
        if strict and not is_absolute(value):
            errors.append(f"{key} 必须是绝对路径：{value}")
        resolved = Path(value) if is_absolute(value) else path.parent / value
        if strict and not resolved.exists():
            errors.append(f"{key} 指向的目录不存在：{resolved}")
    if strict:
        if not values.get("VAULT_ROOT"):
            warnings.append("VAULT_ROOT 未填写：联邦知识库同步不会启动")
        elif not Path(values["VAULT_ROOT"]).exists() and not is_absolute(values["VAULT_ROOT"]):
            warnings.append("VAULT_ROOT 是相对路径，将按仓库根解析")

    for key in values:
        if key not in CATALOG:
            warnings.append(f"未登记的配置键（可能拼写错误）：{key}")

    if strict and "LLM_API_KEY" not in values:
        warnings.append("建议显式写出 LLM_API_KEY=（空值也要可见，避免误以为已配置）")

    return errors, warnings


def check_profile(path: Path, strict: bool) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    if not path.is_file():
        if strict:
            errors.append(f"site.profile 不存在：{path}（学校交付必须填写）")
        else:
            warnings.append(f"site.profile 不存在：{path}（学校交付前必须填写）")
        return errors, warnings
    values = parse_env(path)
    for key in SITE_REQUIRED:
        value = values.get(key, "")
        if not value or is_placeholder(value):
            errors.append(f"site.profile 缺少有效值：{key}")
    for key in ("SITE_CPU_CORES", "SITE_MEMORY_GB", "SITE_DISK_GB"):
        value = values.get(key, "")
        if value and not value.isdigit():
            errors.append(f"{key} 必须是正整数：{value}")
    return errors, warnings


def print_keys() -> None:
    current = ""
    for key, (group, desc) in CATALOG.items():
        if group != current:
            current = group
            print(f"\n[{group}]")
        print(f"  {key:<34} {desc}")


def main() -> int:
    parser = argparse.ArgumentParser(description="配置中心自检")
    parser.add_argument("--env", type=Path, help="环境文件路径")
    parser.add_argument("--profile", type=Path, help="site.profile 路径")
    parser.add_argument("--strict", action="store_true", help="学校交付严格模式")
    parser.add_argument("--keys", action="store_true", help="只打印配置键目录")
    args = parser.parse_args()

    if args.keys:
        print_keys()
        return 0

    all_errors: list[str] = []
    all_warnings: list[str] = []
    if args.env:
        errors, warnings = check_env(args.env, args.strict)
        all_errors += errors
        all_warnings += warnings
    if args.profile:
        errors, warnings = check_profile(args.profile, args.strict)
        all_errors += errors
        all_warnings += warnings
    if not args.env and not args.profile:
        parser.error("至少给出 --env 或 --profile（或使用 --keys）")

    for warning in all_warnings:
        print(f"[config] [WARN] {warning}")
    for error in all_errors:
        print(f"[config] [FAIL] {error}")
    if all_errors:
        print(f"[config] 失败：{len(all_errors)} 个错误，{len(all_warnings)} 个警告")
        return 1
    print(f"[config] [OK] 通过（{len(all_warnings)} 个警告；未打印任何配置值）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
