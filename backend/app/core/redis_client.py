"""
Redis 客户端管理
"""
import redis.asyncio as aioredis
from app.core.config import get_settings

settings = get_settings()

# 创建异步 Redis 连接池
redis_pool = aioredis.ConnectionPool.from_url(
    settings.redis_url,
    max_connections=50,
    decode_responses=True,
)

redis_client = aioredis.Redis(connection_pool=redis_pool)


async def get_redis():
    """获取 Redis 客户端（FastAPI 依赖注入用）"""
    return redis_client
