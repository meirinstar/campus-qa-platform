"""
pytest 共享配置和 fixtures
"""
import os
import sys
import pytest

# 确保 backend 目录在 sys.path 中，以便 Celery 任务能导入 app 模块
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# 集成测试用的隔离数据库文件
TEST_DB_FILE = os.path.join(os.path.dirname(__file__), "test_integration.db")
TEST_DB_URL = f"sqlite+aiosqlite:///{TEST_DB_FILE}"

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


@pytest.fixture(autouse=True)
def patch_settings(monkeypatch):
    """所有测试使用 SQLite + 测试密钥，避免依赖外部服务"""
    monkeypatch.setenv("DATABASE_URL", TEST_DB_URL)
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setenv("SECRET_KEY", "test-secret-key-for-pytest")
    monkeypatch.setenv("LLM_API_KEY", "test-llm-key")
    monkeypatch.setenv("LLM_BASE_URL", "https://api.test.com/v1")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("EMBEDDING_API_KEY", "")  # 使用本地 TF-IDF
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
def sample_product_text():
    """标准测试用商品文本"""
    return (
        "商品名称：测试手机 Pro Max 256GB 黑色 | "
        "品牌：TestBrand | 品类：手机 | 价格：¥5,999 | "
        "屏幕：6.7英寸 OLED，120Hz | 芯片：A18 Pro | "
        "摄像头：4800万像素三摄 | 电池：4500mAh | "
        "卖点：高性能芯片，优秀拍照体验，超长续航 | "
        "售后：1年官方保修，7天无理由退货"
    )


@pytest.fixture
def sample_product_text_long():
    """长文本（用于测试分块逻辑），约 1200 字符"""
    return (
        "商品名称：旗舰笔记本电脑 Pro 16英寸 32GB/1TB | "
        "品牌：TopBrand | 品类：笔记本电脑 | 价格：¥12,999 | "
        "屏幕：16英寸 3K OLED，120Hz，100% DCI-P3，500nit亮度，"
        "支持HDR True Black 600认证，德国莱茵TÜV低蓝光认证 | "
        "芯片：Intel Core Ultra 9 285H，16核22线程，最高频率5.6GHz | "
        "显卡：NVIDIA GeForce RTX 5070 12GB GDDR7，支持DLSS 4技术 | "
        "内存：32GB LPDDR5x 7500MHz 双通道 | "
        "存储：1TB PCIe 5.0 NVMe SSD，读取速度14GB/s | "
        "电池：99.9Wh大容量锂电池，支持140W USB-C快充，30分钟充至50% | "
        "散热：双风扇六热管VC液冷散热系统，整机性能释放175W | "
        "接口：2×Thunderbolt 5（40Gbps），1×HDMI 2.1，2×USB-A 3.2，"
        "1×SD Express 7.0读卡器，1×3.5mm音频接口 | "
        "键盘：全尺寸背光键盘，1.5mm键程，防泼溅设计 | "
        "网络：WiFi 7（802.11be），蓝牙5.4，2.5G有线网口 | "
        "系统：Windows 11 Pro，预装Office 2024 | "
        "重量：1.85kg，厚度：16.9mm | "
        "卖点：旗舰性能释放175W，3K OLED专业级屏幕，"
        "Thunderbolt 5高速扩展，32GB大内存多任务无压力，"
        "适合专业设计和3A游戏 | "
        "售后：3年整机保修（含1年意外保），7×24小时电话支持，"
        "全球联保，上门维修服务覆盖300+城市"
    )
