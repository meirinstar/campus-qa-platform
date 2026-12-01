"""
pytest 共享配置和 fixtures
"""
import os
import shutil
import sys
import tempfile

import pytest

# 确保 backend 目录在 sys.path 中，以便 Celery 任务能导入 app 模块
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# 集成测试用的隔离数据库文件
TEST_DB_FILE = os.path.join(os.path.dirname(__file__), "test_integration.db")
TEST_DB_URL = f"sqlite+aiosqlite:///{TEST_DB_FILE}"

# 集成测试用的隔离向量库目录
# 之前测试直接写项目根目录的 chroma_data，跑一次回归就往生产库里塞十几份
# 「测试规章 / 规章A / 考场规则」这类夹具，检索时还会把这些噪声召回给用户
TEST_CHROMA_DIR = tempfile.mkdtemp(prefix="campus-qa-chroma-")

# 在导入任何 app 模块之前固化测试环境变量，
# 确保 app.core.database / app.core.security 等模块首次 import 时即使用测试配置（数据库完全隔离）
os.environ["DATABASE_URL"] = TEST_DB_URL
os.environ["REDIS_URL"] = "redis://localhost:6379/0"
os.environ["SECRET_KEY"] = "test-secret-key-for-pytest"
os.environ["LLM_API_KEY"] = "test-llm-key"
os.environ["LLM_BASE_URL"] = "https://api.test.com/v1"
os.environ["LLM_MODEL"] = "test-model"
os.environ["EMBEDDING_API_KEY"] = ""
os.environ["EMBEDDING_BASE_URL"] = ""
os.environ["ADMIN_USERNAME"] = "admin"
os.environ["ADMIN_PASSWORD"] = "admin123"
os.environ["CHROMA_PERSIST_PATH"] = TEST_CHROMA_DIR


@pytest.fixture(scope="session", autouse=True)
def _cleanup_test_chroma():
    """会话结束后删掉临时向量库，不在 /tmp 下堆积"""
    yield
    shutil.rmtree(TEST_CHROMA_DIR, ignore_errors=True)


@pytest.fixture(autouse=True)
def patch_settings(monkeypatch):
    """所有测试使用 SQLite + 测试密钥，避免依赖外部服务"""
    monkeypatch.setenv("DATABASE_URL", TEST_DB_URL)
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setenv("SECRET_KEY", "test-secret-key-for-pytest")
    monkeypatch.setenv("LLM_API_KEY", "test-llm-key")
    monkeypatch.setenv("LLM_BASE_URL", "https://api.test.com/v1")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("EMBEDDING_API_KEY", "")  # 使用本地字符 n-gram 哈希向量
    monkeypatch.setenv("EMBEDDING_BASE_URL", "")
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "admin123")
    # 清除 lru_cache 以确保每次测试使用新配置
    from app.core.config import get_settings
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
    # 测试结束清理数据库文件
    if os.path.exists(TEST_DB_FILE):
        try:
            os.remove(TEST_DB_FILE)
        except OSError:
            pass


@pytest.fixture
async def test_db():
    """
    为每个集成测试创建独立的数据库表

    使用 SQLite 文件数据库（非内存），
    因为 async SQLAlchemy 在多线程共享内存数据库时有已知问题。
    """
    from app.core.database import engine, Base
    from app.core.config import get_settings

    # 重新加载配置确保使用测试数据库
    get_settings.cache_clear()

    # 创建所有表
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield

    # 清理：删除所有表
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest.fixture
async def client(test_db):
    """
    创建 FastAPI 测试 HTTP 客户端

    使用 httpx.AsyncClient + ASGITransport，
    无需启动真实服务器即可测试完整 HTTP 请求链路。
    """
    from httpx import AsyncClient, ASGITransport
    from app.main import app
    from app.core.config import get_settings
    from app.core.database import init_db, async_session
    from app.services.auth_service import create_admin_if_not_exists

    # ASGITransport 不会触发 FastAPI lifespan，这里手动执行等价逻辑：
    # 建表 + 创建默认管理员，保证 admin 登录测试可用
    await init_db()
    settings = get_settings()
    async with async_session() as db:
        await create_admin_if_not_exists(db, settings.admin_username, settings.admin_password)
        await db.commit()

    # 清除 lifespan 缓存以避免状态残留
    from app.rag.graph import get_rag_graph
    get_rag_graph.cache_clear() if hasattr(get_rag_graph, 'cache_clear') else None

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.fixture
async def auth_headers(client):
    """
    创建已登录用户的认证 header

    先注册+登录，返回 Bearer token header。
    每个测试模块独立使用，避免状态共享。
    """
    # 注册
    await client.post("/api/v1/auth/register", json={
        "username": "testuser",
        "password": "testpass123",
    })
    # 登录
    resp = await client.post("/api/v1/auth/login", json={
        "username": "testuser",
        "password": "testpass123",
    })
    data = resp.json()
    return {"Authorization": f"Bearer {data['access_token']}"}


@pytest.fixture
async def admin_headers(client):
    """
    创建管理员认证 header

    利用 autouse fixture 设置的管理员账号登录。
    """
    # 先确保管理员存在（lifespan 会自动创建）
    resp = await client.post("/api/v1/auth/login", json={
        "username": "admin",
        "password": "admin123",
    })
    data = resp.json()
    return {"Authorization": f"Bearer {data['access_token']}"}


@pytest.fixture
def sample_regulation_text():
    """标准测试用规章文本（短，含条款编号）"""
    return (
        "第一条 学生应在每学期开学两周内完成注册 | "
        "适用范围：全日制本科生 | 学制：四年 | 毕业最低学分：160 | "
        "考核：必修课不及格可补考一次 | 重修：下一学期开学两周内申请 | "
        "学位：平均绩点不低于2.0，且无记过及以上处分"
    )


@pytest.fixture
def sample_regulation_text_long():
    """长文本（用于测试分块逻辑），约 1200 字符，含多条条款"""
    return (
        "第一条 为规范学生学籍管理，维护正常教学秩序，保障学生合法权益，"
        "依据国家有关规定，结合本校实际，制定本规定。"
        "第二条 本规定适用于本校全日制本科生、专科生以及接受成人高等学历教育的学生。"
        "第三条 学生应当在每学期开学两周内办理注册手续。因故不能按期注册的，"
        "应当事先请假并履行暂缓注册手续，请假一般不得超过两周。"
        "未请假或者请假逾期仍未注册的，除因不可抗力等正当事由外，视为放弃学籍。"
        "第四条 新生入学后三个月内，学校按照国家招生规定对其进行入学资格复查。"
        "复查合格者予以注册，取得学籍；复查不合格者，由学校区别情况予以处理，"
        "直至取消入学资格。凡属弄虚作假、徇私舞弊取得学籍者，一经查实即取消学籍。"
        "第五条 学生应当按时参加教学计划规定的各项教学活动。"
        "课程考核分为考试和考查两种，考核成绩记入成绩册，并归入本人档案。"
        "第六条 必修课程考核不及格的，可以参加一次补考；补考仍不及格或者缺考的，"
        "应当申请重修。选修课程考核不及格的，可以重修，也可以改选其他课程。"
        "第七条 学生申请重修，应当在下一学期开学两周内向所在学院提出，"
        "由学院汇总后报教务处统一安排，逾期不再受理。重修课程按实际修读学分收费。"
        "第八条 学生一学期内不及格课程学分累计达到该学期所修学分三分之二的，"
        "应当予以学业预警；连续两学期达到的，作留级处理；情节特别严重的，予以退学。"
        "第九条 学生因身体原因或者其他特殊原因不能继续学习的，可以申请休学。"
        "休学一般以一年为期，累计不得超过两年。休学期间保留学籍，不享受在校生待遇。"
        "第十条 学生休学期满，应当于开学前向学校提出复学申请，"
        "经复查合格后方可复学。复学后原则上随原专业下一年级学习。"
        "第十一条 学生在校学习年限，本科为四至六年，专科为三至五年。"
        "超过最长学习年限仍未达到毕业要求的，不再保留学籍。"
        "第十二条 学生在学校规定年限内，修完教学计划规定内容，"
        "成绩合格，达到毕业要求的，准予毕业，由学校发给毕业证书。"
        "第十三条 符合学士学位授予条件的学生，经学校学位评定委员会审议通过，"
        "授予学士学位。平均学分绩点低于二点零或者受到记过及以上处分的，不授予学位。"
        "第十四条 学生对学校作出的处理或者处分决定有异议的，"
        "可以在收到决定书之日起十日内向学校学生申诉处理委员会提出书面申诉。"
        "第十五条 本规定自公布之日起施行，由教务处负责解释。"
        "此前学校有关规定与本规定不一致的，以本规定为准。"
    )
