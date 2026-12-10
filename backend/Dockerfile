# syntax=docker/dockerfile:1
#
# 后端镜像 —— FastAPI + SQLite(WAL) + PDF解析 + 爬虫
#
# 硬性约束（红线见 AGENTS.md，改动本文件前必读）：
#   R7   app/static/ 是约 7.1 GB 的题图库，
#        绝不 COPY 进镜像，必须由宿主 STATIC_ROOT 在运行时挂载。
#   R10  SQLite 处于 WAL 模式。容器启动时若发现遗留的 -wal/-shm
#        而无对应主库，必须连同 -wal/-shm 一起清理，否则库打不开。
#   R11  /api/v1/... 路径冻结。本文件不改动任何路由。
#
# P2 镜像分层（docs/superpowers/specs/全量容器化设计方案_v3.1_决策落地版.md §8.2）：
#   VARIANT=core  仅测试/开发：不含 Chromium（爬虫浏览器），其余 Python 依赖完整。
#   VARIANT=full  学校离线包：core + Chromium，OCR/抠像/爬虫全开（D2）。
#   两者共用同一套 requirements.txt，保证 full - core 的增量只有浏览器层，
#   满足 P2 预算「full 比 core 增量 < 250 MB」。
#
# 构建：
#   docker build --build-arg VARIANT=full -t liankao-backend-full:staging backend
#   docker build --build-arg VARIANT=core --build-arg INSTALL_PLAYWRIGHT_BROWSERS=0 \
#       -t liankao-backend-core:staging backend
#
# 为什么分两阶段：
#   pip 安装过程中 opencv-python / opencv-python-headless 会互相覆盖，
#   单阶段镜像的层里同时留下两份 cv2（实测 docker image Size 比根文件系统
#   du 大约 0.5 GB）。builder 阶段只负责把最终文件系统收敛成一份，
#   runtime 阶段只 COPY 最终的 site-packages，镜像层不再携带被覆盖的字节。
#
# 运行（数据全部走卷，镜像内不留任何持久化数据）：
#   docker run --rm -p 8000:8000 \
#     -v liankao_db:/app/data -v liankao_uploads:/app/uploads \
#     -v liankao_qimg:/app/app/static \
#     liankao/backend:test

# ── 依赖构建阶段 ────────────────────────────────────────
FROM python:3.13-slim AS pybuilder

ARG VARIANT=full

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# PyPI 官方源在部分网络下会返回空版本列表（实测），默认走清华镜像；
# 海外构建可 --build-arg PIP_INDEX_URL=https://pypi.org/simple 还原。
ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple

WORKDIR /build
COPY requirements.txt ./

# P2 减重（-50 MB + 去掉 libgl1 依赖）：
#   requirements.txt 里同时有 rapidocr（要求 opencv-python-headless）和
#   rapidocr-onnxruntime（要求 opencv-python），pip 会把两份 OpenCV 都装进
#   site-packages，后装者覆盖前者的 cv2/ 且体积翻倍。
#   这里保留 requirements.txt 不变（本机 venv 仍可直接用），只在构建阶段
#   卸掉非 headless 那份、按同一版本重装 headless，最终只留一份 cv2。
RUN pip install --no-cache-dir -r requirements.txt \
    && HEADLESS_VERSION="$(pip show opencv-python-headless | sed -n 's/^Version: //p')" \
    && test -n "${HEADLESS_VERSION}" \
    && pip uninstall -y opencv-python \
    && pip install --no-cache-dir --no-deps --force-reinstall \
        "opencv-python-headless==${HEADLESS_VERSION}"

# core 不含爬虫浏览器，playwright Python 包（含 node driver，约 167 MB）
# 只在 full 保留。uninstall 发生在 builder 内，最终 site-packages 里不会再有它。
RUN if [ "${VARIANT}" != "full" ]; then \
        pip uninstall -y playwright playwright-stealth; \
    fi

# 运行时不需要各依赖自带的测试用例 / 字节码；保留 .dist-info（importlib.metadata 要用）。
RUN SP="/usr/local/lib/python3.13/site-packages" \
    && find "$SP" -type d \( -name tests -o -name test \) -prune -exec rm -rf {} + \
    && find "$SP" -type d -name __pycache__ -prune -exec rm -rf {} +

# ── 运行阶段 ────────────────────────────────────────────
FROM python:3.13-slim

# P2：构建参数必须在 FROM 之后声明，才能在本 stage 的 RUN/LABEL 中使用。
# 默认 full，保持既有 `docker build backend` 的行为不变（学校包必须 full）。
ARG VARIANT=full

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    TZ=Asia/Shanghai

LABEL org.opencontainers.image.title="liankao-backend" \
      org.opencontainers.image.description="砺安题库后端（FastAPI + SQLite WAL）" \
      org.opencontainers.image.variant="${VARIANT}"

# P2 减重：删掉 ffmpeg / libgl1（-234 MB，见验收报告实测）。
#   - ffmpeg 仅 MinerU/OCR 侧使用，且 parser 镜像自己装（backend/parser/Dockerfile:39）；
#     后端代码全库检索只有 config.py:78 的 FFMPEG_PATH 配置项，无任何调用。
#   - libgl1 是 opencv-python（非 headless）的依赖；下面把 OpenCV 切到 headless 后不再需要。
# 保留 libglib2.0-0 / libxslt1.1（lxml、Pillow 运行时）、curl（HEALTHCHECK）、tini（PID 1）。
# 构建机在国内访问 deb.debian.org 常见丢包（实测同一 .deb 80KB/s vs 清华 2.3MB/s），
# 故镜像源可替换；海外构建可 --build-arg APT_MIRROR=deb.debian.org 还原。
ARG APT_MIRROR=mirrors.tuna.tsinghua.edu.cn
RUN sed -i "s|deb.debian.org|${APT_MIRROR}|g" /etc/apt/sources.list.d/debian.sources \
    && apt-get -o Acquire::Retries=10 -o Acquire::http::Timeout=45 -o Acquire::ForceIPv4=true update \
    && apt-get install -y --no-install-recommends \
        -o Acquire::Retries=10 -o Acquire::http::Timeout=45 -o Acquire::ForceIPv4=true \
        libglib2.0-0 \
        libxslt1.1 \
        curl \
        tini \
    && rm -rf /var/lib/apt/lists/*

# 只搬最终 site-packages，不搬 builder 的层历史与 pip 缓存。
COPY --from=pybuilder /usr/local/lib/python3.13/site-packages /usr/local/lib/python3.13/site-packages

WORKDIR /app

# playwright 被生产代码使用（exam_scraper / news_scraper / recruitment_scraper），
# 不是仅门禁需要，故 full 镜像必须带浏览器（只装 headless shell）；core 跳过。
# 用 python -m 调用，runtime 阶段无需 COPY console scripts。
# --with-deps 补齐其系统库。浏览器包默认走 npmmirror，海外构建可
# --build-arg PLAYWRIGHT_DOWNLOAD_HOST= 清空回官方 CDN。
ARG PLAYWRIGHT_DOWNLOAD_HOST=https://npmmirror.com/mirrors/playwright
ENV PLAYWRIGHT_DOWNLOAD_HOST=${PLAYWRIGHT_DOWNLOAD_HOST} \
    PLAYWRIGHT_DOWNLOAD_CONNECTION_TIMEOUT=120000
# INSTALL_PLAYWRIGHT_BROWSERS=0 仅用于 CI/临时构建，学校包必须为 1。
ARG INSTALL_PLAYWRIGHT_BROWSERS=1
RUN if [ "${VARIANT}" = "full" ] && [ "${INSTALL_PLAYWRIGHT_BROWSERS}" = "1" ]; then \
        # 爬虫只跑 headless；只装 headless shell，省掉约 414 MB 的完整 Chromium。
        python -m playwright install --with-deps --only-shell chromium; \
    else \
        # 保持路径存在且可读，运行时 ENV 指向它不会因缺目录而报错
        mkdir -p /ms-playwright; \
    fi \
    && rm -rf /var/lib/apt/lists/*

# 业务代码。app/static 被 .dockerignore 排除，此处不会出现 7.1 GB 题图。
COPY app ./app

# scripts/ 是运行时依赖：main.py 启动时 from scripts.admin.seed import run_seed。
# 只排除门禁/校验脚本（.dockerignore），其余 2MB 运维脚本随镜像发布，
# 供备份/恢复/回填使用；seed 在非 DEBUG 下只 import 不执行。
COPY scripts ./scripts

# 启动时一致性内核会读取迁移 SQL；缺目录会静默跳过并告警。
COPY migrations ./migrations

# 仅门禁基线入镜像。data/ 其余内容（SQLite 主库、41 份 .bak*、audit、
# snapshots、text_cache、xingce_cache）一律排除，走 db_data 卷。
COPY data/gates ./data/gates
COPY data/refactor_baseline ./data/refactor_baseline

# 必须在 chmod 之前 COPY —— 目标文件不存在时 chmod 会失败，构建直接中断。
COPY docker-entrypoint.sh ./docker-entrypoint.sh

# 非 root 运行。logs 由入口脚本按需创建。
#
# 刻意不写 VOLUME 指令：三个数据目录（data / uploads / app/static）一律
# 由 docker-compose.yml 显式挂载。Dockerfile 里声明 VOLUME 会让
# `docker run` 未带 -v 时生成匿名卷 —— 对 app/static 而言就是空目录，
# 题目图片全部 404（R7 后果），且匿名卷会静默堆积难以回收。
RUN groupadd -r app && useradd -r -g app -d /app app \
    && mkdir -p /app/data /app/uploads /app/logs \
    && chown -R app:app /app \
    && chmod +x /app/docker-entrypoint.sh

USER app

EXPOSE 8000

# 复用 main.py:633 既有 /health，不另造端点（AGENTS.md：健康检查已存在，勿重复实现）
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/health || exit 1

ENTRYPOINT ["/usr/bin/tini", "--", "/app/docker-entrypoint.sh"]
