# API 接口文档 — RAG Ecommerce

> Base URL: `http://localhost:8000/api/v1`
> 认证方式: `Authorization: Bearer <access_token>`
> 实时文档: 启动服务后访问 `http://localhost:8000/docs` (Swagger UI)

---

## 接口总览

```
/auth         认证模块    — 注册、登录、刷新Token、改密码、当前用户
/sessions     会话模块    — 创建、列表、消息历史、删除、重命名
/chat         聊天模块    — SSE 流式问答、历史消息（支持 doc_type/grade 过滤）
/admin/knowledge  知识库  — CRUD、批量导入、上传、重建索引（管理员/教务人员）
/admin/users      用户    — 用户列表、修改角色（仅管理员）
/health       健康检查    — 无需认证
```

权限模型：`admin`（用户+资料）> `teacher`（资料）> `student`（问答）。
鉴权以数据库中的 `role` 为准，token 里的 `role` 仅用于前端隐藏入口。

---

## 认证模块 `/auth`

### POST `/auth/register` — 用户注册

- **认证**：不需要
- **用途**：新用户创建账号

```json
// Request
{
  "username": "zhangsan",        // 2-50 字符
  "password": "mypassword123"   // 6-100 字符
}

// Response 201
{
  "id": "uuid",
  "username": "zhangsan",
  "is_admin": false
}

// Error 409 — 用户名已存在
{ "detail": "用户名已存在" }
```

---

### POST `/auth/login` — 用户登录

- **认证**：不需要
- **用途**：获取 access_token + refresh_token，前端存入 localStorage

```json
// Request
{
  "username": "admin",
  "password": "123456"
}

// Response 200
{
  "access_token": "eyJ...",
  "refresh_token": "eyJ...",
  "token_type": "bearer"
}
// access_token 有效期 30 分钟，refresh_token 有效期 7 天

// Error 401
{ "detail": "用户名或密码错误" }
```

---

### POST `/auth/refresh` — 刷新 Token

- **认证**：不需要（但需提供 refresh_token）

```json
// Request (query param)
POST /auth/refresh?refresh_token=eyJ...

// Response 200 — 返回新的 token 对，结构同 login
```

---

### POST `/auth/change-password` — 修改密码

- **认证**：需要（Bearer Token）

```json
// Request
{
  "old_password": "123456",
  "new_password": "newpassword123"  // 至少 6 位
}

// Response 200
{ "message": "密码修改成功" }

// Error 400 — 原密码错误
{ "detail": "原密码错误" }
```

---

## 会话模块 `/sessions`

### POST `/sessions` — 创建新会话

- **认证**：需要
- **用途**：用户点击「新会话」按钮时调用

```json
// Request
{ "title": "新会话" }  // 可选，默认"新会话"

// Response 201
{
  "id": "session-uuid",
  "title": "新会话",
  "created_at": "2026-08-07T...",
  "updated_at": "2026-08-07T...",
  "message_count": 0
}
```

---

### GET `/sessions` — 会话列表

- **认证**：需要
- **用途**：侧边栏加载用户的所有会话，按更新时间倒序

```json
// Response 200
[
  {
    "id": "uuid",
    "title": "iPhone 16 咨询",
    "created_at": "...",
    "updated_at": "...",
    "message_count": 6
  }
]
```

---

### GET `/sessions/{session_id}/messages` — 历史消息

- **认证**：需要
- **用途**：点击会话时加载该会话的所有消息

```json
// Response 200
[
  {
    "id": "msg-uuid",
    "role": "user",           // "user" | "assistant"
    "content": "iPhone 16 多少钱？",
    "citations": [],           // assistant 消息含引用
    "created_at": "..."
  },
  {
    "id": "msg-uuid",
    "role": "assistant",
    "content": "iPhone 16 Pro Max 的价格是 ¥9,999...",
    "citations": [
      {
        "doc_id": "uuid",
        "chunk_id": "uuid_chunk_0",
        "snippet": "iPhone 16 Pro Max...¥9,999...",
        "score": 0.92
      }
    ],
    "created_at": "..."
  }
]
```

---

### PATCH `/sessions/{session_id}` — 重命名

- **认证**：需要
- **用途**：首次对话后自动用问题前 30 字作为标题

```json
// Request
{ "title": "iPhone 16 咨询" }

// Response 200
{ "message": "重命名成功", "title": "iPhone 16 咨询" }
```

---

### DELETE `/sessions/{session_id}` — 删除会话

- **认证**：需要
- **用途**：删除会话及关联的所有消息

```json
// Response 200
{ "message": "会话已删除" }
```

---

## 聊天模块 `/chat`

### POST `/chat/{session_id}` — 发送问题（SSE 流式）

- **认证**：需要
- **用途**：核心问答接口，返回 SSE 事件流
- **注意**：必须设置 `Accept: text/event-stream`

```json
// Request
{ "question": "iPhone 16 和华为 Mate 70 哪个好？" }  // 1-2000 字符

// Response (SSE 事件流, Content-Type: text/event-stream)

// 事件1: 引用来源（最先返回）
data: {"type":"citation","data":[{"doc_id":"...","chunk_id":"...","snippet":"...","score":0.9}]}

// 事件2-N: 答案文本（逐字符流式）
data: {"type":"token","content":"根"}
data: {"type":"token","content":"据"}
data: {"type":"token","content":"知"}
...

// 最后: 完成标记
data: {"type":"done"}
```

**前端用法：**
```typescript
// 使用 fetch + ReadableStream（而非 EventSource）
const res = await fetch(`/api/v1/chat/${sessionId}`, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
  body: JSON.stringify({ question }),
})

const reader = res.body.getReader()
const decoder = new TextDecoder()
// 逐行解析 SSE 事件...
```

---

### GET `/chat/{session_id}/messages` — 历史消息

- 与 `GET /sessions/{session_id}/messages` 完全相同，提供此路径方便前端组织代码

---

## 知识库管理 `/admin/knowledge`

> 以下接口全部需要管理员权限（`is_admin: true`）

### GET `/admin/knowledge` — 知识库列表

- **认证**：需要（管理员）
- **用途**：管理后台展示所有已入库文档

```json
// Response 200
[
  {
    "id": "uuid",
    "title": "iPhone 16 Pro Max 256GB 深空黑色",
    "content_preview": "商品名称：iPhone 16 Pro Max...",  // 前 200 字符
    "chunk_count": 1,
    "file_type": "manual",
    "created_at": "2026-08-07T..."
  }
]
```

---

### GET `/admin/knowledge/{doc_id}` — 文档详情

- **认证**：需要（管理员）
- **注意**：`content_preview` 字段返回**完整**内容，不是截断

---

### POST `/admin/knowledge` — 创建文档

- **认证**：需要（管理员/教务人员）
- **用途**：手动录入教务资料 → 自动条款分块 + 向量化 + 索引

```json
// Request
{
  "title": "本科生学籍管理规定",                    // 1-500 字符
  "content": "第一条 …… 第二条 ……",                 // 至少 1 字符
  "doc_type": "regulation",                        // regulation/program/notice/faq，默认 regulation
  "grade_years": "all"                             // all 或 "2023,2024"
}

// Response 201
// { id, title, chunk_count, doc_type, grade_years, status, ... }
```

---

### PUT `/admin/knowledge/{doc_id}` — 修改文档

- **认证**：需要（管理员）
- **用途**：修改已有文档内容 → 自动重建向量索引

```json
// Request
{
  "title": "iPhone 16 Pro Max 256GB 深空黑色",
  "content": "更新后的商品描述..."
}

// Response 200 — 返回更新后的文档（含最新 chunk_count）
```

---

### DELETE `/admin/knowledge/{doc_id}` — 删除文档

- **认证**：需要（管理员）
- **用途**：删除 PostgreSQL 记录 + 清理 ChromaDB 向量

```json
// Response 200
{ "message": "文档已删除" }
```

---

### POST `/admin/knowledge/import` — 批量导入

- **认证**：需要（管理员）
- **Content-Type**：`multipart/form-data`
- **用途**：上传 JSON 文件批量导入商品数据

```bash
curl -X POST http://localhost:8000/api/v1/admin/knowledge/import \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@data/sample_products.json"
```

```json
// Response 200
{ "message": "成功导入 14 条文档" }
```

**JSON 文件格式：**
```json
[
  {
    "title": "商品名称",
    "content": "商品描述文本..."
  }
]
```

---

### POST `/admin/knowledge/upload` — 上传文档自动解析

- **认证**：需要（管理员）
- **Content-Type**：`multipart/form-data`
- **用途**：上传 PDF / Word (.docx) / Markdown / TXT 文件，自动解析 → 清洗 → 分块 → 向量化入库
- **限制**：文件大小最大 10MB

```bash
curl -X POST http://localhost:8000/api/v1/admin/knowledge/upload \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@商品说明书.pdf"
```

```json
// Response 200
{
  "message": "上传成功",
  "doc": {
    "id": "uuid",
    "title": "商品说明书",
    "chunk_count": 5,
    "file_type": "pdf",
    "metadata": { "source": "商品说明书.pdf", "format": "pdf", "pages": 3 },
    "content_preview": "商品名称：..."
  }
}
```

---

### GET `/admin/knowledge/formats` — 查询支持的文件格式

- **认证**：需要（管理员）
- **用途**：前端动态展示可上传的文件类型

```json
// Response 200
{
  "formats": [
    { "extension": ".pdf", "description": "PDF 文档" },
    { "extension": ".docx", "description": "Word 文档 (.docx)" },
    { "extension": ".md", "description": "Markdown 文档" },
    { "extension": ".txt", "description": "纯文本文件" }
  ]
}
```

---

### GET `/admin/knowledge/search?q=keyword` — 搜索

- **认证**：需要（管理员）
- **用途**：按标题模糊搜索（`ILIKE %keyword%`）

---

## 健康检查

### GET `/api/health`

- **认证**：不需要
- **用途**：Docker healthcheck / 负载均衡探活

```json
{
  "status": "ok",
  "app": "RAG E-commerce Q&A"
}
```

---

## 错误处理规范

所有接口遵循统一的错误格式：

```json
{
  "detail": "人类可读的错误描述"
}
```

| HTTP 状态码 | 含义 | 触发条件 |
|------------|------|---------|
| 200/201 | 成功 | — |
| 400 | 请求参数错误 | 字段校验失败、原密码错误 |
| 401 | 未登录/Token 过期 | 无 Authorization header、Token 解码失败 |
| 403 | 无权限 | 非管理员访问 `/admin/*` |
| 404 | 资源不存在 | 文档、会话、消息不存在 |
| 409 | 冲突 | 用户名已存在 |
| 500 | 服务器错误 | 未捕获异常 → 全局异常处理器 |

---

## 用户与角色 `/admin/users`（仅管理员）

### GET `/admin/users` — 用户列表

```json
[
  { "id": "u1", "username": "admin", "role": "admin", "role_label": "管理员",
    "is_admin": true, "created_at": "2026-11-30T10:00:00" }
]
```

### PATCH `/admin/users/{user_id}/role` — 修改角色

```json
// Request
{ "role": "teacher" }   // admin / teacher / student
```

错误：400 未知角色、400 不能修改自己的角色、404 用户不存在。

---

## 重建索引 `/admin/knowledge/{doc_id}/reindex`

- **认证**：需要（管理员/教务人员）
- `ASYNC_INDEX_ENABLED=true`：返回 `{"message": "已提交后台索引", "status": "pending"}`
- 否则同步执行：返回 `{"message": "索引完成", "status": "ready", "chunk_count": 12}`

---

## 限流策略

| 用户角色 | 限制 | 作用域 |
|---------|------|--------|
| 普通用户 | 20 req/min | `/api/v1/*` |
| 管理员 | 60 req/min | `/api/v1/admin/*` |

限流在 **Nginx 层**实现，超限返回 HTTP 429。SSE 长连接不受限制（`proxy_buffering off`）。
