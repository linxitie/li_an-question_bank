"""
数据库配置 - 支持SQLite作为开发环境备选方案
"""
import os
from pathlib import Path
from typing import Optional

_BACKEND_DIR = Path(__file__).resolve().parents[2]
_REPO_ROOT = _BACKEND_DIR.parent  # 仓库根目录
# 内容仓根：默认指向与主仓平级的 li-an-content-vault，可用环境变量覆盖
_CONTENT_VAULT_ROOT = Path(
    os.environ.get(
        "CONTENT_VAULT_ROOT",
        str(_REPO_ROOT.parent / "li-an-content-vault"),
    )
)

try:
    from pydantic import AliasChoices, Field
    from pydantic_settings import BaseSettings
except ImportError:
    from pydantic import BaseSettings, Field

    AliasChoices = None  # type: ignore[assignment]

# 大模型密钥的两种历史写法：规范名 LLM_API_KEY，以及仓库根 .env 里的历史变量名（向后兼容保留）。
# 放到模块级常量，既让两种写法都生效，也避免在 config 类里写多行 Field() 被凭据扫描误判。
_LLM_KEY_ALIASES = (
    AliasChoices("LLM_API_KEY", "DEEPSEEK_API_KEY") if AliasChoices else "LLM_API_KEY"
)


class Settings(BaseSettings):
    # 数据库配置
    DB_TYPE: str = Field("sqlite", env="DB_TYPE")
    DB_HOST: str = Field("localhost", env="DB_HOST")
    DB_PORT: int = Field(3306, env="DB_PORT")
    DB_USER: str = Field("root", env="DB_USER")
    DB_PASSWORD: Optional[str] = Field(None, env="DB_PASSWORD")
    DB_NAME: str = Field("police_exam", env="DB_NAME")
    DB_CHARSET: str = Field("utf8mb4", env="DB_CHARSET")

    # SQLite配置
    SQLITE_PATH: str = Field("./data/question_bank.db", env="SQLITE_PATH")

    # Redis配置
    REDIS_HOST: str = Field("localhost", env="REDIS_HOST")
    REDIS_PORT: int = Field(6379, env="REDIS_PORT")
    REDIS_PASSWORD: Optional[str] = Field(None, env="REDIS_PASSWORD")
    REDIS_DB: int = Field(0, env="REDIS_DB")

    # JWT配置
    JWT_SECRET_KEY: str = Field("your-secret-key-here-must-be-at-least-32-characters", env="JWT_SECRET_KEY")
    JWT_ALGORITHM: str = Field("HS256", env="JWT_ALGORITHM")
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(120, env="JWT_ACCESS_TOKEN_EXPIRE_MINUTES")

    # 安全配置
    BCRYPT_ROUNDS: int = Field(12, env="BCRYPT_ROUNDS")

    # 招考来源开关：默认仅一期 5 个省份；可通过环境变量开启其余来源，无需改代码
    RECRUITMENT_ENABLED_SOURCES: str = Field("", env="RECRUITMENT_ENABLED_SOURCES")
    RECRUITMENT_ENABLE_ALL_SOURCES: bool = Field(False, env="RECRUITMENT_ENABLE_ALL_SOURCES")
    # 分批逐步开：1=已验证5省+浙江；2=华东华中10省；3=西北+兵团+公安专项；all=全部。默认批次1。
    RECRUITMENT_SOURCE_BATCH: str = Field("1", env="RECRUITMENT_SOURCE_BATCH")
    # 每来源每次采集的公告上限（原硬编码 5，改为可配置）；限速区间（秒）
    RECRUITMENT_COLLECT_LIMIT: int = Field(20, env="RECRUITMENT_COLLECT_LIMIT")
    RECRUITMENT_FETCH_DELAY_MIN: float = Field(1.5, env="RECRUITMENT_FETCH_DELAY_MIN")
    RECRUITMENT_FETCH_DELAY_MAX: float = Field(3.0, env="RECRUITMENT_FETCH_DELAY_MAX")

    # 服务器配置
    HOST: str = Field("0.0.0.0", env="HOST")
    PORT: int = Field(8000, env="PORT")
    DEBUG: bool = Field(True, env="DEBUG")

    # 文件上传配置
    MAX_UPLOAD_SIZE: int = Field(52428800, env="MAX_UPLOAD_SIZE")
    UPLOAD_DIR: str = Field("./uploads", env="UPLOAD_DIR")
    VIDEO_DIR: str = Field("./uploads/videos", env="VIDEO_DIR")
    FILE_DIR: str = Field("./uploads/files", env="FILE_DIR")
    # B1（2026-11-07）：资料原件留档目录。**故意不放 uploads/**（那里是 StaticFiles 公开挂载），
    # 也不放 data/（与 SQLite 同目录：OneDrive 对新文件的同步扫描实测会把库锁住 ~30s，
    # 表现为导入/上传接口偶发卡死）。独立 storage/ 目录，只能经鉴权下载接口取用。
    MATERIAL_FILES_DIR: str = Field("./storage/material_files", env="MATERIAL_FILES_DIR")

    # 视频转码配置
    FFMPEG_PATH: str = Field("ffmpeg", env="FFMPEG_PATH")

    # ==================== 大模型配置（联考小智/学习计划）====================
    # 密钥两种写法都认：LLM_API_KEY（规范名）与历史变量名（只做兼容，不再新写）
    # （仓库根 .env 的历史写法）。此前只认 LLM_API_KEY，根 .env 里已有可用密钥
    # 却读不到，请求带着 "Bearer None" 打到上游，表现为「大模型返回错误（401）」。
    LLM_API_KEY: Optional[str] = Field(None, validation_alias=_LLM_KEY_ALIASES)
    # 大模型服务的 OpenAI 兼容地址（可换任意兼容网关）；旧的 localhost:8080 默认值必然连不上
    LLM_API_URL: str = Field("https://api.deepseek.com/v1", env="LLM_API_URL")
    # 模型名（OpenAI Chat Completions 兼容协议）
    LLM_MODEL: str = Field("deepseek-chat", env="LLM_MODEL")
    # 单次调用超时（秒）
    LLM_TIMEOUT: float = Field(60.0, env="LLM_TIMEOUT")
    # 多轮会话携带的最大历史条数
    LLM_MAX_HISTORY: int = Field(10, env="LLM_MAX_HISTORY")

    # ==================== 艾宾浩斯复习（M3）====================
    # 笔试日期。方案按「次年 1 月第一个周末」推得 2027-01-02（2027 届）；
    # 官方公告发布后只改这一个值，排程的 D-day 收缩会自动跟着变。
    EXAM_DATE: str = Field("2027-01-02", env="EXAM_DATE")
    # 每日复习配额上限（题）。超出部分顺延，防止疲劳导致复习无效。
    REVIEW_DAILY_MAX: int = Field(60, env="REVIEW_DAILY_MAX")
    # 站内复习提醒开关。关掉后仍可在错题集手动复习，只是不推送。
    REVIEW_REMINDER_ENABLED: bool = Field(True, env="REVIEW_REMINDER_ENABLED")

    # 多通道提醒（v9 M4）：站内信之外，追加短信通道。
    # 默认关闭——短信按条计费，且需要运营商模板报备；配好 transport 再开启即可生效。
    NOTIFY_SMS_ENABLED: bool = Field(False, env="NOTIFY_SMS_ENABLED")
    # webhook = 把短信任务 POST 给已对接运营商的自有网关；log = 只写日志（联调/演练）
    NOTIFY_SMS_TRANSPORT: str = Field("webhook", env="NOTIFY_SMS_TRANSPORT")
    NOTIFY_SMS_WEBHOOK_URL: str = Field("", env="NOTIFY_SMS_WEBHOOK_URL")
    NOTIFY_SMS_WEBHOOK_TOKEN: str = Field("", env="NOTIFY_SMS_WEBHOOK_TOKEN")
    NOTIFY_SMS_SIGN: str = Field("砺安题库", env="NOTIFY_SMS_SIGN")
    # 每日每人短信上限：提醒是服务不是骚扰，超过就只留站内信
    NOTIFY_SMS_DAILY_MAX: int = Field(2, env="NOTIFY_SMS_DAILY_MAX")

    # 全局限流（每 IP 每分钟请求数）。默认 300 与线上一致；
    # 本机跑 e2e 时请求量会超过它，可在 backend/.env 里调高，避免自己把自己限流。
    RATE_LIMIT_PER_MINUTE: int = Field(300, env="RATE_LIMIT_PER_MINUTE")

    # 日志配置
    LOG_LEVEL: str = Field("INFO", env="LOG_LEVEL")
    LOG_FILE: str = Field("./logs/app.log", env="LOG_FILE")

    # 新闻爬虫配置
    NEWS_BROWSER: str = Field("chromium", env="NEWS_BROWSER")

    # ==================== MinerU 扫描件OCR（MinerU 主 + PaddleOCR 辅）====================
    # 设计规格: docs/superpowers/specs/2026-08-22-mineru-scanned-pdf-ocr-design.md
    # MINERU_PYTHON 指向独立 Python 3.11 venv 解释器（MinerU 不支持主后端的 3.13）。
    # 部署记录（solve_problems_files/mineru_deployment_log.md）：venv 位于纯 ASCII 路径
    # C:\mineru_env（FastText 无法加载非 ANSI 路径）；模型源 MINERU_MODEL_SOURCE=modelscope。
    MINERU_ENABLED: bool = Field(True, env="MINERU_ENABLED")
    MINERU_PYTHON: str = Field(r"C:\mineru_env\Scripts\python.exe", env="MINERU_PYTHON")
    # 超时按页数动态估算：MinerU CPU pipeline 实测 71.2s/页（部署日志），
    # 固定 600s 会让 24 页答案卷必然超时 → MinerU 永远被跳过。
    # 实际预算 = max(MINERU_TIMEOUT, 120 + MINERU_SECONDS_PER_PAGE*页数)，封顶 MAX。
    MINERU_TIMEOUT: int = Field(600, env="MINERU_TIMEOUT")
    MINERU_SECONDS_PER_PAGE: int = Field(75, env="MINERU_SECONDS_PER_PAGE")
    MINERU_TIMEOUT_MAX: int = Field(3600, env="MINERU_TIMEOUT_MAX")
    MINERU_BACKEND: str = Field("pipeline", env="MINERU_BACKEND")
    # PARSER_URL：容器化后的 parser sidecar 地址（如 http://parser:8080）。
    # 留空则沿用本地子进程路径，开发机工作方式完全不变。
    # 配置了则优先走 HTTP sidecar，失败或超时时自动回落子进程。
    PARSER_URL: str = Field("", env="PARSER_URL")
    # EVENT_CONSUMER_ENABLED：事件消费者（user.action 成就授予）开关。
    # P5.2 折中方案已实施：13 处调用点改发事件，消费者必须运行才能兑现授予，
    # 故默认 True。publish 失败时调用点有同步兜底，Redis 宕机也不丢成就。
    EVENT_CONSUMER_ENABLED: bool = Field(True, env="EVENT_CONSUMER_ENABLED")

    # ==================== F1 一致性内核（Outbox / 投影 / 对账）====================
    # FOUNDATION_ENABLED=false 时不建表、不启动投递器，行为与 F0 完全一致（可一键回滚）。
    FOUNDATION_ENABLED: bool = Field(True, env="FOUNDATION_ENABLED")
    # 单轮投递间隔与最大尝试次数；超限进 dead + jsonl，人工重放。
    FOUNDATION_DISPATCH_MS: int = Field(500, env="FOUNDATION_DISPATCH_MS")
    FOUNDATION_MAX_ATTEMPTS: int = Field(8, env="FOUNDATION_MAX_ATTEMPTS")
    # F2b：业务事件与业务写同事务进入 Outbox；false 回到 F2 的 events.publish + 同步兜底。
    EVENT_OUTBOX_ENABLED: bool = Field(True, env="EVENT_OUTBOX_ENABLED")
    # 同机多 worker 的 Dispatcher 单写者锁（相对路径按 backend/ 解析）。
    DISPATCHER_LOCK_PATH: str = Field(
        "./data/foundation/dispatcher.lock", env="DISPATCHER_LOCK_PATH"
    )

    # ==================== P5 资料↔可作答卷联动（2026-11-08）====================
    # 资料上/下架、软删除时是否同步 exam_paper.paper_type（方案《试卷管理收敛》§2.3）。
    # 默认 True；设 MATERIAL_PAPER_SYNC=false 可秒级退回"只改资料、不动卷"的旧行为
    # （回滚预案第一层，见 docs/plans/P5_上下架联动_方案对比_v1.md §8）。
    MATERIAL_PAPER_SYNC: bool = Field(True, env="MATERIAL_PAPER_SYNC")

    # ==================== F2 通信统一（WS 中继 / 心跳 / 写入守卫）====================
    # WS_RELAY=redis 时跨 worker 经 Redis pub/sub 扇出；留空为单进程本地扇出。
    # WEB_CONCURRENCY>1 且未开中继时 lifespan 直接拒绝启动（见 ws_relay.validate_worker_config）。
    WS_RELAY: str = Field("", env="WS_RELAY")
    # 超过该秒数未收到任何消息（含心跳）的连接视为掉线并关闭（码 4008）。
    WS_HEARTBEAT_TIMEOUT_SECONDS: int = Field(90, env="WS_HEARTBEAT_TIMEOUT_SECONDS")
    # 写库前 6 类守卫的总开关；false 时回退到 F1 行为。
    FOUNDATION_VALIDATION_ENABLED: bool = Field(True, env="FOUNDATION_VALIDATION_ENABLED")

    # ==================== F3 对象存储与媒体资产 ====================
    # 关闭后新上传回退旧 uploads 写路径；/media 读路由仍保留，已写 URL 不裂。
    MEDIA_STORE_ENABLED: bool = Field(True, env="MEDIA_STORE_ENABLED")
    OBJECT_STORE_BACKEND: str = Field("local", env="OBJECT_STORE_BACKEND")
    OBJECT_STORE_ROOT: str = Field("./data/foundation/objects", env="OBJECT_STORE_ROOT")
    MINIO_ENDPOINT: str = Field("", env="MINIO_ENDPOINT")
    MINIO_BUCKET: str = Field("", env="MINIO_BUCKET")
    MINIO_ACCESS_KEY: str = Field("", env="MINIO_ACCESS_KEY")
    MINIO_SECRET_KEY: str = Field("", env="MINIO_SECRET_KEY")
    MINIO_SECURE: bool = Field(False, env="MINIO_SECURE")
    MINIO_REGION: str = Field("us-east-1", env="MINIO_REGION")
    # true 时 MinIO 不可达直接拒绝启动；默认 false，开发机无 MinIO 也能启动。
    MEDIA_STRICT_BACKEND: bool = Field(False, env="MEDIA_STRICT_BACKEND")
    MEDIA_ORPHAN_GRACE_DAYS: int = Field(7, env="MEDIA_ORPHAN_GRACE_DAYS")

    # ==================== F4 文档投影 ====================
    DOC_STORE_ENABLED: bool = Field(True, env="DOC_STORE_ENABLED")
    DOC_STORE_BACKEND: str = Field("local", env="DOC_STORE_BACKEND")
    DOC_STORE_ROOT: str = Field("./data/foundation/docs", env="DOC_STORE_ROOT")
    DOC_STORE_MAX_BYTES: int = Field(8388608, env="DOC_STORE_MAX_BYTES")
    DOC_STORE_MONGO_URI: str = Field("", env="DOC_STORE_MONGO_URI")
    DOC_STORE_MONGO_DB: str = Field("li_an_foundation", env="DOC_STORE_MONGO_DB")
    DOC_STORE_MONGO_PREFIX: str = Field("", env="DOC_STORE_MONGO_PREFIX")
    DOC_STORE_RECONCILE_MAX_AGE_DAYS: int = Field(7, env="DOC_STORE_RECONCILE_MAX_AGE_DAYS")

    # ==================== F5 图投影 ====================
    # 关闭后图回填/查询短路；默认 local，不要求 Neo4j 容器。
    GRAPH_STORE_ENABLED: bool = Field(True, env="GRAPH_STORE_ENABLED")
    GRAPH_BACKEND: str = Field("local", env="GRAPH_BACKEND")
    GRAPH_NEO4J_URI: str = Field("http://localhost:7474", env="GRAPH_NEO4J_URI")
    GRAPH_NEO4J_USER: str = Field("neo4j", env="GRAPH_NEO4J_USER")
    GRAPH_NEO4J_PASSWORD: str = Field("", env="GRAPH_NEO4J_PASSWORD")
    GRAPH_NEO4J_DATABASE: str = Field("neo4j", env="GRAPH_NEO4J_DATABASE")
    GRAPH_QUERY_MAX_DEPTH: int = Field(5, env="GRAPH_QUERY_MAX_DEPTH")
    GRAPH_RECONCILE_MAX_AGE_DAYS: int = Field(7, env="GRAPH_RECONCILE_MAX_AGE_DAYS")

    # ==================== F6 向量投影与 AI 端口 ====================
    # 默认关闭；local/milvus 显式开启。没有真实模型时哈希向量只用于验证。
    VECTOR_STORE_ENABLED: bool = Field(True, env="VECTOR_STORE_ENABLED")
    VECTOR_BACKEND: str = Field("off", env="VECTOR_BACKEND")
    VECTOR_DIM: int = Field(1024, env="VECTOR_DIM")
    VECTOR_COLLECTION: str = Field("text_questions", env="VECTOR_COLLECTION")
    VECTOR_LOCAL_ROOT: str = Field("./data/foundation/vectors", env="VECTOR_LOCAL_ROOT")
    VECTOR_MILVUS_URI: str = Field("http://localhost:19530", env="VECTOR_MILVUS_URI")
    VECTOR_MILVUS_TOKEN: Optional[str] = Field(None, env="VECTOR_MILVUS_TOKEN")
    VECTOR_MILVUS_PREFIX: str = Field("li_an_", env="VECTOR_MILVUS_PREFIX")
    VECTOR_SEARCH_TOP_K_MAX: int = Field(100, env="VECTOR_SEARCH_TOP_K_MAX")
    VECTOR_RECONCILE_MAX_AGE_DAYS: int = Field(7, env="VECTOR_RECONCILE_MAX_AGE_DAYS")
    EMBEDDING_ENABLED: bool = Field(False, env="EMBEDDING_ENABLED")
    EMBEDDING_PROVIDER: str = Field("off", env="EMBEDDING_PROVIDER")
    EMBEDDING_BASE_URL: str = Field("", env="EMBEDDING_BASE_URL")
    EMBEDDING_MODEL: str = Field("", env="EMBEDDING_MODEL")
    EMBEDDING_API_KEY: Optional[str] = Field(None, env="EMBEDDING_API_KEY")
    EMBEDDING_DIM: int = Field(1024, env="EMBEDDING_DIM")
    EMBEDDING_TIMEOUT_SECONDS: float = Field(30.0, env="EMBEDDING_TIMEOUT_SECONDS")
    EMBEDDING_BATCH_SIZE: int = Field(32, env="EMBEDDING_BATCH_SIZE")

    # ==================== 徽章生成器接入（badge_integration）====================
    # 生成器渲染服务地址（Task 1 提供的 POST /api/render/badge）。
    BADGE_RENDER_URL: str = Field("http://127.0.0.1:9000", env="BADGE_RENDER_URL")
    # 生成器鉴权 token；留空则不携带 Authorization 头。
    BADGE_RENDER_TOKEN: str = Field("", env="BADGE_RENDER_TOKEN")
    # 单次渲染超时（毫秒）。
    BADGE_RENDER_TIMEOUT_MS: int = Field(30000, env="BADGE_RENDER_TIMEOUT_MS")

    # ==================== 复合题（题组）识别（方案 v1.1，灰度开关）====================
    # 关闭后导入不再识别题组（存量数据不受影响；题组仅为展示聚合视图）
    COMPOSITE_QUESTION_ENABLED: bool = Field(True, env="COMPOSITE_QUESTION_ENABLED")

    # ==================== 材料归属 V2（三端数据流一致性修复 P0-5）====================
    # 关闭时保留旧解析/建组行为；打开后走 material_text / 文档级材料等新逻辑。
    # P3 验收通过后改为默认 True，保留一个版本周期便于回滚。
    MATERIAL_OWNERSHIP_V2: bool = Field(True, env="MATERIAL_OWNERSHIP_V2")

    # ==================== 扫描件OCR子进程（P1.1 进程隔离）====================
    # OCR 在独立子进程执行：子进程崩溃/超时被强杀，主后端进程无恙。
    # 背景：本机 Python 3.13 超出 PaddleOCR 官方支持（≤3.12），进程内 OCR 会硬崩。
    # OCR_PYTHON：独立 OCR 环境的解释器（须为 ≤3.12 的 Python，如 D:\ocr-env）；
    # 留空则用主进程解释器（3.13 下 Paddle 推理会崩，仅作降级）。
    OCR_PYTHON: str = Field(r"D:\ocr-env\Scripts\python.exe", env="OCR_PYTHON")
    # 2026-10-25：原上限 8 页会把 20~30 页的答案解析卷截断（后半答案识别不到，
    # 直接表现为"答案对不上题号"）。答案卷实测 24~30 页，故放宽到 30 页；
    # 超时按 20s/页（CPU Paddle）留足余量，仍由子进程硬超时兜底。
    OCR_MAX_PAGES: int = Field(30, env="OCR_MAX_PAGES")
    OCR_SUBPROCESS_TIMEOUT: int = Field(600, env="OCR_SUBPROCESS_TIMEOUT")

    # ==================== 题目图片压缩配置（P2-2 存储量最小）====================
    # 压缩开关：开启后导入题目图片统一缩放长边 + 转 WebP/JPEG 质量压缩
    IMAGE_COMPRESSION_ENABLED: bool = Field(True, env="IMAGE_COMPRESSION_ENABLED")
    # 压缩后长边像素上限（保持清晰度，图表/材料图可读）
    IMAGE_MAX_SIDE: int = Field(1200, env="IMAGE_MAX_SIDE")
    # 压缩质量（0-100，80 为清晰度与体积的平衡点）
    IMAGE_QUALITY: int = Field(80, env="IMAGE_QUALITY")

    # ==================== 文档提取文本缓存（导入提速 P0）====================
    # 按"文件内容 md5"缓存提取出的纯文本：同一份文件重复导入不再重付提取成本。
    # 实测依据：解析仅 0.1s/100题，而扫描件 PDF 走 MinerU OCR 需 260s/份 ——
    # 重复导入的耗时 99.6% 都在提取层，缓存命中可降至 ~0.02s（4 个数量级）。
    TEXT_CACHE_ENABLED: bool = Field(True, env="TEXT_CACHE_ENABLED")
    # 缓存目录（相对 backend/ 或绝对路径）
    TEXT_CACHE_DIR: str = Field("./data/text_cache", env="TEXT_CACHE_DIR")

    # ==================== 资料管理配置 ====================
    # 批量操作限制
    MATERIAL_BATCH_LIMIT: int = Field(100, env="MATERIAL_BATCH_LIMIT")
    # 单文件大小限制(MB)
    MATERIAL_MAX_FILE_SIZE_MB: int = Field(200, env="MATERIAL_MAX_FILE_SIZE_MB")
    # 允许的文件类型
    MATERIAL_ALLOWED_TYPES: str = Field(
        "docx,xlsx,pdf,jpg,jpeg,png,mp4,zip,rar", env="MATERIAL_ALLOWED_TYPES"
    )
    # 去重相似度阈值(0-1)
    MATERIAL_DEDUP_THRESHOLD: float = Field(0.85, env="MATERIAL_DEDUP_THRESHOLD")
    # 监控告警阈值
    MATERIAL_MONITOR_ERROR_THRESHOLD: int = Field(10, env="MATERIAL_MONITOR_ERROR_THRESHOLD")
    MATERIAL_MONITOR_RATE_THRESHOLD: float = Field(0.3, env="MATERIAL_MONITOR_RATE_THRESHOLD")
    # 内容清洗开关
    MATERIAL_SANITIZE_ENABLED: bool = Field(True, env="MATERIAL_SANITIZE_ENABLED")
    # 智能分类开关
    MATERIAL_CLASSIFIER_ENABLED: bool = Field(True, env="MATERIAL_CLASSIFIER_ENABLED")
    # 去重检测开关
    MATERIAL_DEDUP_ENABLED: bool = Field(True, env="MATERIAL_DEDUP_ENABLED")

    # ==================== Obsidian 独立 Vault ====================
    # 三个业务模块物理隔离，禁止写入同一个根目录
    # 内容仓根（独立私有仓 li-an-content-vault，不容器化）
    CONTENT_VAULT_ROOT: str = Field(str(_CONTENT_VAULT_ROOT), env="CONTENT_VAULT_ROOT")
    # 三个真源目录由 root 拼接；仍可用 VAULT_PATH_* 环境变量单独覆盖
    VAULT_PATH_QUOTE: str = Field(
        str(_CONTENT_VAULT_ROOT / "quotes"), env="VAULT_PATH_QUOTE"
    )
    VAULT_PATH_NEWS: str = Field(
        str(_CONTENT_VAULT_ROOT / "news"), env="VAULT_PATH_NEWS"
    )
    VAULT_PATH_JOB: str = Field(
        str(_CONTENT_VAULT_ROOT / "recruitment"), env="VAULT_PATH_JOB"
    )

    # ==================== 评论区舆情审核（M0 影子期，默认全关） ====================
    # 政策库来源：Obsidian vault 根目录；编译器内部再拼「AI舆情审核知识库/政策库」
    MODERATION_VAULT_DIR: str = Field(r"D:\Obsidian仓库", env="MODERATION_VAULT_DIR")
    # 管理台待审队列的 Obsidian 目录（为空则用仓库内 docs/knowledge-vault/敏感词治理）
    CONTENT_GUARD_VAULT: str = Field("", env="CONTENT_GUARD_VAULT")
    # 是否自动把 Obsidian 里勾选过的待审文件导入数据库
    CONTENT_GUARD_AUTO_IMPORT: bool = Field(False, env="CONTENT_GUARD_AUTO_IMPORT")
    # 自动导入间隔（分钟）
    CONTENT_GUARD_AUTO_IMPORT_MINUTES: int = Field(3, env="CONTENT_GUARD_AUTO_IMPORT_MINUTES")
    # 是否允许「发布规则集」写盘；关闭时知识运营接口只读（仍可试编译与试判）
    MODERATION_VAULT_WRITE: bool = Field(False, env="MODERATION_VAULT_WRITE")
    # 评论入库时是否跑影子判定（只落日志、不影响展示）；M0 默认关闭
    FORUM_AI_SHADOW: bool = Field(False, env="FORUM_AI_SHADOW")
    # 是否允许规则输出 block；首月上限 A2 时保持 False，block 会被降级为 mask
    MODERATION_ENFORCE_BLOCK: bool = Field(False, env="MODERATION_ENFORCE_BLOCK")

    # ==================== 大模型配置（联考小智/学习计划） ====================
    # 统一在文件上方的「大模型配置」块定义；此处原为重复定义，后者会静默覆盖前者
    # 的默认值（历史 bug：localhost:8080 的默认值被此处改成 deepseek 官方地址，
    # 导致两处改动互不知情）。已删除重复块，避免再次出现「改一处不生效」。

    @property
    def DATABASE_URL(self) -> str:
        if self.DB_TYPE == "sqlite":
            return f"sqlite:///{self.SQLITE_PATH}"
        return f"mysql+pymysql://{self.DB_USER}:{self.DB_PASSWORD}@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}?charset={self.DB_CHARSET}"

    @property
    def REDIS_URL(self) -> str:
        if self.REDIS_PASSWORD:
            return f"redis://:{self.REDIS_PASSWORD}@{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"
        return f"redis://{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"

    class Config:
        # 绝对路径锚定 backend/，不随启动 cwd 漂移；同时兼容仓库根历史 .env。
        env_file = (
            str(_BACKEND_DIR / ".env"),
            str(_BACKEND_DIR.parent / ".env"),
        )
        env_file_encoding = "utf-8"


settings = Settings()


# ==================== .env 来源与密钥自检（P0：统一到 backend/.env） ====================
# 说明：历史上有两处 .env（backend/.env 与仓库根 .env）。规范位置是 backend/.env；
# 根 .env 仍读取但会在启动日志与 /health 里标注"历史兼容"，便于排错与迁移。
def env_source() -> str:
    """返回当前生效的 .env 文件来源；只回路径名，不回显任何值。"""
    backend_env = _BACKEND_DIR / ".env"
    root_env = _BACKEND_DIR.parent / ".env"
    if backend_env.exists():
        return "backend/.env"
    if root_env.exists():
        return "根 .env（历史兼容，建议迁移到 backend/.env）"
    return "未发现 .env（使用环境变量/默认值）"


ENV_SOURCE = env_source()


def llm_configured() -> bool:
    """大模型密钥是否已配置（只回布尔，绝不回显密钥）。"""
    key = (settings.LLM_API_KEY or "").strip()
    return bool(key) and not key.startswith("<")


if ENV_SOURCE.startswith("根 .env"):
    import logging as _logging

    _logging.getLogger(__name__).warning(
        "检测到大模型密钥可能来自仓库根 .env（历史兼容位置）。规范位置是 backend/.env，"
        "建议迁移后删除根 .env，避免两处配置漂移。"
    )
