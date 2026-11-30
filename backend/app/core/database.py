"""
数据库连接管理
支持 PostgreSQL 和 SQLite，根据 DATABASE_URL 自动适配
"""
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool
from app.core.config import get_settings

settings = get_settings()

# 判断数据库类型
_is_sqlite = settings.database_url.startswith("sqlite")

# 创建异步引擎
if _is_sqlite:
    engine = create_async_engine(
        settings.database_url,
        echo=settings.debug,
        connect_args={"check_same_thread": False},
    )
else:
    engine = create_async_engine(
        settings.database_url,
        echo=settings.debug,
        pool_size=20,
        max_overflow=40,
        pool_pre_ping=True,
        pool_recycle=3600,
    )

# 异步会话工厂
async_session = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    """所有 ORM 模型的基类"""
    pass


async def get_db() -> AsyncSession:
    """获取数据库会话（FastAPI 依赖注入用）"""
    async with async_session() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


# 后加的列 —— create_all 只会建新表，不会给已存在的表补列。
# 这里显式登记，启动时自动 ALTER TABLE，避免"改了模型但老库没这列"的运行时报错。
# 生产环境应换成 Alembic；本项目不引入新依赖，用这份最小迁移表兜底。
_ADDED_COLUMNS: dict[str, list[tuple[str, str]]] = {
    "users": [
        ("role", "VARCHAR(20)"),
    ],
    "knowledge_docs": [
        ("doc_type", "VARCHAR(20)"),
        ("grade_years", "VARCHAR(200)"),
        ("status", "VARCHAR(20)"),
        ("error_msg", "VARCHAR(500)"),
        ("indexed_at", "DATETIME"),
        ("source_meta", "TEXT"),
    ],
}


async def _ensure_schema():
    """给已存在的表补齐新增列，并回填旧数据"""
    from sqlalchemy import inspect, text

    def _plan(sync_conn) -> tuple[set[str], list[tuple[str, str, str]]]:
        inspector = inspect(sync_conn)
        existing_tables = set(inspector.get_table_names())
        additions: list[tuple[str, str, str]] = []
        for table, columns in _ADDED_COLUMNS.items():
            if table not in existing_tables:
                continue
            present = {c["name"] for c in inspector.get_columns(table)}
            for name, ddl in columns:
                if name not in present:
                    additions.append((table, name, ddl))
        return existing_tables, additions

    async with engine.begin() as conn:
        existing_tables, additions = await conn.run_sync(_plan)
        for table, name, ddl in additions:
            await conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))

        if not additions:
            return

        # 回填只针对真实存在的表：不同版本的库可能缺某张表
        if "users" in existing_tables:
            # 旧库的 is_admin 语义映射到 role（老表才有 is_admin 列，新表执行会失败，忽略即可）
            try:
                await conn.execute(text(
                    "UPDATE users SET role = 'admin' WHERE role IS NULL AND is_admin = 1"
                ))
            except Exception:
                pass
            await conn.execute(text(
                "UPDATE users SET role = 'student' WHERE role IS NULL"
            ))

        if "knowledge_docs" in existing_tables:
            await conn.execute(text(
                "UPDATE knowledge_docs SET doc_type = 'regulation' WHERE doc_type IS NULL"
            ))
            await conn.execute(text(
                "UPDATE knowledge_docs SET grade_years = 'all' WHERE grade_years IS NULL"
            ))
            await conn.execute(text(
                "UPDATE knowledge_docs SET status = 'ready' WHERE status IS NULL"
            ))


async def init_db():
    """初始化数据库：创建所有表 + 补齐新增列"""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await _ensure_schema()
