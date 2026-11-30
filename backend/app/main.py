"""
FastAPI 应用入口
"""
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from app.core.config import get_settings
from app.core.database import init_db, async_session
from app import models  # noqa: F401  确保所有 ORM 模型注册到 Base.metadata（否则 create_all 建不全表）
from app.services.auth_service import create_admin_if_not_exists
from app.api.v1 import auth, sessions, knowledge, chat, users, students

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期：启动时创建表 + 管理员，关闭时清理连接"""
    # 启动
    await init_db()
    # 创建默认管理员
    async with async_session() as db:
        await create_admin_if_not_exists(db, settings.admin_username, settings.admin_password)
        await db.commit()
    yield
    # 关闭


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    lifespan=lifespan,
)

# CORS 跨域
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# 全局异常处理
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    return JSONResponse(
        status_code=500,
        content={"detail": f"服务器内部错误: {str(exc)}"},
    )


# 注册路由
app.include_router(auth.router, prefix="/api/v1")
app.include_router(sessions.router, prefix="/api/v1")
app.include_router(chat.router, prefix="/api/v1")
app.include_router(knowledge.router, prefix="/api/v1")
app.include_router(users.router, prefix="/api/v1")
app.include_router(students.router, prefix="/api/v1")
app.include_router(students.admin_router, prefix="/api/v1")
app.include_router(students.requirement_router, prefix="/api/v1")


@app.get("/api/health")
async def health_check():
    """健康检查"""
    return {"status": "ok", "app": settings.app_name}
