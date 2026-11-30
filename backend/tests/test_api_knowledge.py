"""
知识库 API 集成测试 — 覆盖 /api/v1/admin/knowledge/* 全部端点

验证知识库 CRUD + 上传 + 权限控制（仅管理员）
"""
import io
import pytest


class TestKnowledgeCRUD:
    """知识库文档 CRUD"""

    async def test_create_doc(self, client, admin_headers):
        """管理员创建知识库文档"""
        resp = await client.post(
            "/api/v1/admin/knowledge",
            json={
                "title": "测试商品",
                "content": "商品名称：测试商品 | 价格：¥100 | 品牌：Test",
            },
            headers=admin_headers,
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["title"] == "测试商品"
        assert "id" in data
        assert data["chunk_count"] >= 1  # 自动分块
        assert data["file_type"] == "manual"

    async def test_create_doc_triggers_indexing(self, client, admin_headers):
        """创建文档应自动触发向量化索引（chunk_count > 0）"""
        resp = await client.post(
            "/api/v1/admin/knowledge",
            json={
                "title": "需索引的商品",
                "content": "品牌：TestBrand | 品类：手机 | 价格：¥5,999 | 芯片：A18 Pro | 屏幕：6.7英寸 OLED",
            },
            headers=admin_headers,
        )
        assert resp.status_code == 201
        # 短文本一个分块
        assert resp.json()["chunk_count"] == 1

    async def test_create_doc_empty_title(self, client, admin_headers):
        """空标题返回 422"""
        resp = await client.post(
            "/api/v1/admin/knowledge",
            json={"title": "", "content": "内容"},
            headers=admin_headers,
        )
        assert resp.status_code == 422

    async def test_create_doc_empty_content(self, client, admin_headers):
        """空内容返回 422"""
        resp = await client.post(
            "/api/v1/admin/knowledge",
            json={"title": "标题", "content": ""},
            headers=admin_headers,
        )
        assert resp.status_code == 422

    async def test_list_docs(self, client, admin_headers):
        """列出所有知识库文档"""
        await client.post("/api/v1/admin/knowledge", json={
            "title": "商品A", "content": "内容A",
        }, headers=admin_headers)
        await client.post("/api/v1/admin/knowledge", json={
            "title": "商品B", "content": "内容B",
        }, headers=admin_headers)

        resp = await client.get("/api/v1/admin/knowledge", headers=admin_headers)
        assert resp.status_code == 200
        docs = resp.json()
        assert len(docs) == 2
        assert docs[0]["title"] in ("商品A", "商品B")

    async def test_list_content_preview_truncated(self, client, admin_headers):
        """列表返回内容预览（200字符截断）"""
        long_content = "非常详细的内容。" * 50  # ~500 字符
        await client.post("/api/v1/admin/knowledge", json={
            "title": "长内容商品",
            "content": long_content,
        }, headers=admin_headers)

        resp = await client.get("/api/v1/admin/knowledge", headers=admin_headers)
        preview = resp.json()[0]["content_preview"]
        assert len(preview) <= 203  # 200 + "..."

    async def test_get_doc_detail(self, client, admin_headers):
        """获取单个文档详情（返回完整内容）"""
        create_resp = await client.post("/api/v1/admin/knowledge", json={
            "title": "详情商品", "content": "完整内容",
        }, headers=admin_headers)
        doc_id = create_resp.json()["id"]

        resp = await client.get(f"/api/v1/admin/knowledge/{doc_id}", headers=admin_headers)
        assert resp.status_code == 200
        assert resp.json()["id"] == doc_id
        assert resp.json()["content_preview"] == "完整内容"  # 详情返回完整内容

    async def test_get_nonexistent_doc(self, client, admin_headers):
        """获取不存在的文档返回 404"""
        resp = await client.get("/api/v1/admin/knowledge/fake-id", headers=admin_headers)
        assert resp.status_code == 404

    async def test_search_docs(self, client, admin_headers):
        """按标题搜索（模糊匹配）"""
        await client.post("/api/v1/admin/knowledge", json={
            "title": "iPhone 16 Pro", "content": "苹果手机",
        }, headers=admin_headers)
        await client.post("/api/v1/admin/knowledge", json={
            "title": "华为 Mate 70", "content": "华为手机",
        }, headers=admin_headers)

        resp = await client.get("/api/v1/admin/knowledge/search?q=iPhone", headers=admin_headers)
        assert resp.status_code == 200
        results = resp.json()
        assert len(results) == 1
        assert results[0]["title"] == "iPhone 16 Pro"

    async def test_search_no_match(self, client, admin_headers):
        """搜索无结果返回空"""
        resp = await client.get("/api/v1/admin/knowledge/search?q=不存在的商品xyz", headers=admin_headers)
        assert resp.status_code == 200
        assert resp.json() == []

    async def test_delete_doc(self, client, admin_headers):
        """删除文档 + 验证列表消失"""
        create_resp = await client.post("/api/v1/admin/knowledge", json={
            "title": "待删除", "content": "内容",
        }, headers=admin_headers)
        doc_id = create_resp.json()["id"]

        resp = await client.delete(f"/api/v1/admin/knowledge/{doc_id}", headers=admin_headers)
        assert resp.status_code == 200
        assert "已删除" in resp.json()["message"]

        # 验证列表中已无此文档
        list_resp = await client.get("/api/v1/admin/knowledge", headers=admin_headers)
        assert all(d["id"] != doc_id for d in list_resp.json())


class TestKnowledgeUpload:
    """POST /admin/knowledge/upload — 文件上传"""

    async def test_upload_txt(self, client, admin_headers):
        """上传 TXT 文件自动解析入库"""
        content = "品牌：TestBrand | 品类：手机 | 价格：¥5,999 | 芯片：A18 Pro"
        resp = await client.post(
            "/api/v1/admin/knowledge/upload",
            files={"file": ("test_product.txt", io.BytesIO(content.encode('utf-8')), "text/plain")},
            headers=admin_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "上传成功" in data["message"]
        assert data["doc"]["title"] == "test_product"
        assert data["doc"]["chunk_count"] >= 1

    async def test_upload_markdown(self, client, admin_headers):
        """上传 Markdown 文件"""
        content = """# 产品说明

## 参数

- 品牌：TestBrand
- 价格：¥1,299
""".encode("utf-8")
        resp = await client.post(
            "/api/v1/admin/knowledge/upload",
            files={"file": ("产品说明.md", io.BytesIO(content), "text/markdown")},
            headers=admin_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["doc"]["title"] == "产品说明"
        # Markdown 标记应被清理
        doc_id = data["doc"]["id"]
        detail_resp = await client.get(f"/api/v1/admin/knowledge/{doc_id}", headers=admin_headers)
        full_content = detail_resp.json()["content_preview"]
        assert "TestBrand" in full_content

    async def test_upload_unsupported_format(self, client, admin_headers):
        """上传不支持格式返回 400"""
        resp = await client.post(
            "/api/v1/admin/knowledge/upload",
            files={"file": ("photo.jpg", io.BytesIO(b"fake image"), "image/jpeg")},
            headers=admin_headers,
        )
        assert resp.status_code == 400
        assert "不支持" in resp.json()["detail"]

    async def test_upload_empty_filename(self, client, admin_headers):
        """空文件名的边界情况"""
        resp = await client.post(
            "/api/v1/admin/knowledge/upload",
            files={"file": ("", io.BytesIO(b""), "application/octet-stream")},
            headers=admin_headers,
        )
        assert resp.status_code in (400, 422)

    async def test_get_supported_formats(self, client, admin_headers):
        """查询支持的文件格式"""
        resp = await client.get("/api/v1/admin/knowledge/formats", headers=admin_headers)
        assert resp.status_code == 200
        formats = resp.json()["formats"]
        extensions = [f["extension"] for f in formats]
        assert ".pdf" in extensions
        assert ".docx" in extensions
        assert ".md" in extensions
        assert ".txt" in extensions


class TestKnowledgeAuth:
    """知识库权限控制"""

    async def test_non_admin_cannot_access(self, client):
        """学生角色不能访问知识库管理接口（管理员/教务人员才可以）"""
        # 注册普通用户（默认 student）
        await client.post("/api/v1/auth/register", json={"username": "normal", "password": "normal123"})
        login_resp = await client.post("/api/v1/auth/login", json={"username": "normal", "password": "normal123"})
        headers = {"Authorization": f"Bearer {login_resp.json()['access_token']}"}

        resp = await client.get("/api/v1/admin/knowledge", headers=headers)
        assert resp.status_code == 403
        assert "权限" in resp.json()["detail"]

    async def test_without_auth_cannot_access(self, client):
        """未登录不能访问"""
        resp = await client.get("/api/v1/admin/knowledge")
        assert resp.status_code == 401


class TestKnowledgeImport:
    """POST /admin/knowledge/import — JSON 批量导入"""

    async def test_import_json(self, client, admin_headers):
        """导入 JSON 数据"""
        import json
        data = [
            {"title": "导入商品1", "content": "品牌：A | 价格：¥100"},
            {"title": "导入商品2", "content": "品牌：B | 价格：¥200"},
        ]
        file_content = json.dumps(data, ensure_ascii=False).encode('utf-8')
        resp = await client.post(
            "/api/v1/admin/knowledge/import",
            files={"file": ("products.json", io.BytesIO(file_content), "application/json")},
            headers=admin_headers,
        )
        assert resp.status_code == 200
        assert "2" in resp.json()["message"]  # 成功导入 2 条

    async def test_import_non_json(self, client, admin_headers):
        """导入非 JSON 文件返回 400"""
        resp = await client.post(
            "/api/v1/admin/knowledge/import",
            files={"file": ("data.txt", io.BytesIO(b"not json"), "text/plain")},
            headers=admin_headers,
        )
        assert resp.status_code == 400
