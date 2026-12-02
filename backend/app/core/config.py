"""
应用配置管理
所有配置从环境变量读取，有默认值
"""
import os
from pydantic_settings import BaseSettings
from functools import lru_cache

# .env 文件位置：项目根目录
_ENV_FILE = os.path.join(os.path.dirname(__file__), "..", "..", "..", ".env")
_ENV_FILE = os.path.abspath(_ENV_FILE)


class Settings(BaseSettings):
    # 数据库
    database_url: str = "sqlite+aiosqlite:///./campus_qa.db"

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # ChromaDB
    chroma_host: str = "localhost"
    chroma_port: str = "8000"
    # 本地持久化目录；留空则用项目根目录下的 chroma_data。
    # Docker 部署时 API 与 Celery worker 必须指向同一个卷，否则异步索引写进去的向量查不到。
    chroma_persist_path: str = ""

    # LLM（阿里云百炼 DashScope，OpenAI 兼容接口）
    llm_api_key: str = ""
    llm_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    llm_model: str = "qwen4-max"
    # 思考模式：off / low / high / xhigh / auto（auto = 不传，沿用服务端默认）
    # qwen4-max 默认 enable_thinking=true、reasoning_effort=high，且思考 token
    # 与最终回答共享 max_tokens 预算；本项目靠 Prompt 约束引用格式，默认关闭。
    llm_thinking: str = "off"

    # Embedding（可选）：留空用本地字符 n-gram 哈希向量（1024 维，零成本无需联网）
    # 填百炼 text-embedding 系列可提升精度，但维度必须仍是 1024，
    # 否则与已入库向量不匹配（需清空 chroma_data 重建）。
    embedding_api_key: str = ""
    embedding_base_url: str = ""
    embedding_model: str = "text-embedding-v4"

    # JWT
    secret_key: str = "change-me-in-production"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7

    # 管理员
    admin_username: str = "admin"
    admin_password: str = "change-me"

    # 应用
    app_name: str = "智能校园教务问答平台"
    debug: bool = False

    # 学校与咨询渠道（拒答话术中使用，避免把联系方式写死在代码里）
    campus_name: str = "示范大学"
    contact_dept: str = "教务处"
    contact_phone: str = "0000-00000000"
    contact_office: str = "行政楼 201 室"

    # 文档分块
    chunk_size: int = 500
    chunk_overlap: int = 50

    # 检索
    retrieval_top_k: int = 5
    # BM25 索引版本检查的 TTL（秒）：越小越快感知其它进程的写入，代价是更频繁的版本比较
    index_version_ttl: float = 5.0

    # 异步索引
    # True：上传接口立即返回（status=pending），由 Celery worker 后台索引；
    #       需要 Redis 与 worker 已启动，broker 不可用时会自动退回同步索引。
    # False：同步索引，行为与旧版本一致（默认，保证无 Redis 也能跑）
    async_index_enabled: bool = False

    # 限流
    rate_limit_user: int = 20     # 普通用户 req/min
    rate_limit_admin: int = 60   # 管理员 req/min

    class Config:
        env_file = _ENV_FILE
        extra = "ignore"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
