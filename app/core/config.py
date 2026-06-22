"""
全局环境变量配置模块

基于 pydantic-settings 从 .env 文件加载环境变量。
管理数据库连接串、大模型并发数、Qdrant 地址等运行时配置。

运行时可通过 ParameterManager API 覆盖部分参数（如 LLM 模型、并发数），
覆盖后 get_settings() 返回带 override 的 Settings 实例（无需重启）。
"""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


# 项目根目录
BASE_DIR = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    """全局应用配置，从 .env 文件自动加载"""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    # ── 运行模式 ──────────────────────────────────────────────
    run_mode: str = "local"  # "local" | "integration"

    # ── MySQL 数据库 ─────────────────────────────────────────
    db_host: str = "127.0.0.1"
    db_user: str = "root"
    db_password: str = ""
    db_name: str = "windey_bid_center"
    db_port: int = 3306
    db_pool_max_connections: int = 40

    # ── 阿里云 OSS ───────────────────────────────────────────
    oss_endpoint: str = "http://oss-cn-hangzhou.aliyuncs.com"
    oss_bucket_name: str = ""
    aliyun_ak_id: str = ""
    aliyun_ak_secret: str = ""

    # ── 本地存储 ─────────────────────────────────────────────
    local_storage_dir: str = "local_storage"

    # ── LLM (通义千问 / DashScope) ───────────────────────────
    llm_api_key: str = ""
    llm_model: str = "qwen-plus"
    llm_model_flash: str = "qwen-flash"
    llm_api_url: str = "https://dashscope.aliyuncs.com/api/v1/services/aigc/text-generation/generation"
    llm_concurrency_limit: int = 40
    llm_request_timeout: int = 60

    # ── Qdrant 向量数据库 ────────────────────────────────────
    qdrant_host: str = "qdrant.platform"
    qdrant_port: int = 6333
    qdrant_api_key: str = ""
    qdrant_https: bool = False
    qdrant_collection_prefix: str = "rules_"
    qdrant_embedding_model: str = "BAAI/bge-large-zh-v1.5"
    qdrant_embedding_dim: int = 1024
    qdrant_embedding_device: str = "cpu"

    # ── Redis (任务即时通知) ─────────────────────────────────
    redis_host: str = "redis-7.platform"
    redis_port: int = 6379
    redis_password: str = ""
    redis_channel: str = "task_notifications"
    redis_queue_key: str = "rule_task_queue"  # 规则任务队列 (Redis List)

    # ── Kafka ────────────────────────────────────────────────
    kafka_bootstrap_servers: str = "10.220.100.26:9092"
    kafka_topic_review_events: str = "topic_review_events"
    kafka_enable: bool = True

    # ── 外部业务数据库 ────────────────────────────────────────
    ext_db_host: str = ""
    ext_db_port: int = 3306
    ext_db_user: str = ""
    ext_db_password: str = ""
    ext_db_name: str = ""
    # 按 lib_type 映射的外部表名 (表名由业务系统确定后填入)
    ext_table_technical: str = ""
    ext_table_business: str = ""

    # ── Worker ───────────────────────────────────────────────
    worker_host: str = "worker.platform"
    worker_http_port: int = 8002
    worker_polling_interval: int = 5
    worker_max_concurrent: int = 1
    worker_threads: int = 16
    worker_heartbeat_timeout: int = 300  # 秒，存活探针超时


def get_settings() -> Settings:
    """
    获取 Settings 实例（带运行时 override 支持）

    - 优先从 ParameterManager 获取缓存实例
    - 参数变更后自动重建（缓存由 ParameterManager 管理）
    """
    from app.core.parameter_manager import get_parameter_manager
    return get_parameter_manager().get_settings()
