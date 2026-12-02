# API 接口文档 — 智能校园教务问答平台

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
/students         我的学业 — 绑定学号、成绩单、学分/绩点（学生本人）
/admin/students   学业数据 — 代绑定、成绩导入、汇总查看（管理员/教务人员）
/admin/credit-requirements 学分要求 — 导入/查看培养方案学分构成（管理员/教务人员）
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
  "role": "student",          // 注册默认 student
  "role_label": "学生",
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
  "password": "your-password"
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
  "old_password": "your-old-password",
  "new_password": "newpassword123"  // 至少 6 位
}

// Response 200
{ "message": "密码修改成功" }

// Error 400 — 原密码错误
{ "detail": "原密码错误" }
```

---

### GET `/auth/me` — 当前用户

- **认证**：需要（Bearer Token）
- **用途**：前端刷新页面时恢复登录态与角色入口（是否显示资料管理 / 用户管理）

```json
// Response 200
{
  "id": "uuid",
  "username": "admin",
  "role": "admin",
  "role_label": "管理员",
  "is_admin": true
}
```

> `role` 取自数据库，不是 token 里的快照。管理员改了某人角色后，对方下一次请求即生效，无需重新登录。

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
    "title": "重修报名咨询",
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
    "content": "重修怎么报名？",
    "citations": [],           // 只有 assistant 消息含引用
    "created_at": "..."
  },
  {
    "id": "msg-uuid",
    "role": "assistant",
    "content": "必修课不及格的，可在下一学期开学两周内申请重修[1]。",
    "citations": [
      {
        "index": 1,
        "doc_id": "uuid",
        "chunk_id": "uuid_chunk_3",
        "title": "本科生学籍管理规定",
        "clause_no": "第十二条",
        "page": 3,
        "snippet": "第十二条 学生必修课程考核不及格的，可于下一学期开学两周内申请重修……",
        "score": 0.92
      }
    ],
    "created_at": "..."
  }
]
```

> `citations` 只包含答案**真正引用过**的来源（按 `[n]` 逐个校验），不是检索结果的全量列表。`clause_no` / `page` 缺失时为 `""` / `null`。

---

### PATCH `/sessions/{session_id}` — 重命名

- **认证**：需要
- **用途**：首次对话后自动用问题前 30 字作为标题

```json
// Request
{ "title": "重修报名咨询" }

// Response 200
{ "message": "重命名成功", "title": "重修报名咨询" }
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
{
  "question": "重修怎么报名？",                       // 1-2000 字符
  "doc_type": "regulation",                          // 可选：限定资料类型
  "grade": "2023"                                    // 可选：按年级过滤适用资料
}
```

**SSE 事件类型**（`Content-Type: text/event-stream`）：

| 事件 | 载荷 | 前端处理 |
|---|---|---|
| `token` | `{"type":"token","content":"重"}` | 追加到当前气泡 |
| `citation` | `{"type":"citation","data":[...]}` | 渲染「依据」列表，字段同消息里的 `citations` |
| `reset` | `{"type":"reset"}` | **清空当前气泡**（引用校验不通过时下发） |
| `notice` | `{"type":"notice","level":"info","message":"..."}` | 显示提示，不替换正文；`level` 取值 `info` / `warning` / `error` |
| `done` | `{"type":"done"}` | 结束流，落库并刷新会话列表 |

```
// 正常：先流式正文，整段复核通过后补发引用
data: {"type":"token","content":"必修课不及格"}
data: {"type":"token","content":"的，可在下一学期"}
...
data: {"type":"citation","data":[{"index":1,"title":"本科生学籍管理规定","clause_no":"第十二条","page":3,...}]}
data: {"type":"done"}

// 流中检测到越界编号（如只检索到 2 条却写了 [3]）：立即中止，改为拒答
data: {"type":"token","content":"根据某规定[3]..."}
data: {"type":"reset"}
data: {"type":"notice","level":"warning","message":"检测到无效引用编号 [3]，已中止并改为人工口径"}
data: {"type":"token","content":"抱歉，这条回答我没能核对到对应的条款出处…建议联系教务处确认。"}
data: {"type":"done"}

// 有内容但没标来源：保留正文，只做软提示
data: {"type":"token","content":"..."}
data: {"type":"notice","level":"info","message":"本条回答未标注条款出处，建议以教务处正式文件为准。"}

// 知识库未命中：不编造，直接给拒答话术和联系方式
data: {"type":"notice","level":"info","message":"知识库未命中相关条款"}
data: {"type":"token","content":"这个问题我在现有教务资料里没有找到明确规定，不敢凭印象回答…"}
data: {"type":"done"}

// 个人数据类问题（如「我还差多少学分」）：查成绩库后模板作答，不产生 citation
data: {"type":"token","content":"你已修 13 学分，2024 级计算机科学与技术培养方案要求 135 学分，还差 122 学分。"}
data: {"type":"done"}
```

> **两类问题走不同链路**：意图路由会把「我还差多少学分」判为 `query`，直接查成绩库并用模板拼答案 ——
> 数字不经过 LLM，因此不会有 `citation` 事件；而「毕业需要多少学分」属于政策问题，走检索并要求引用。
> 未绑定学号时会先返回 `notice`（level=info），正文给出绑定引导。

> **引用不是最先返回的**：正文走真流式（首字延迟约 1-1.5s），`citation` 在生成结束、`[n]` 逐个复核通过后才下发。一旦发现越界编号立刻发 `reset`，前端丢弃已渲染内容，避免错误答案停留在界面上 —— 教务场景里「说了但没依据」比「说不知道」更危险。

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

> 以下接口需要 `admin` 或 `teacher` 角色（`get_staff_user`）。学生访问返回 403。
> 「用户与角色管理」`/admin/users` 仅 `admin` 可访问。

### GET `/admin/knowledge` — 知识库列表

- **认证**：需要（管理员/教务人员）
- **用途**：管理后台展示所有已入库文档

```json
// Response 200
[
  {
    "id": "uuid",
    "title": "本科生学籍管理规定",
    "content_preview": "第一条 为规范学生学籍管理……",   // 前 200 字符
    "chunk_count": 18,
    "file_type": "pdf",
    "doc_type": "regulation",        // regulation | program | notice | faq
    "grade_years": "all",            // all 或 "2023,2024"
    "status": "ready",               // pending | indexing | ready | failed
    "error_msg": null,               // 索引失败时的原因
    "created_at": "2026-11-30T..."
  }
]
```

---

### GET `/admin/knowledge/{doc_id}` — 文档详情

- **认证**：需要（管理员/教务人员）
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

- **认证**：需要（管理员/教务人员）
- **用途**：修改已有文档内容 → 自动重建向量索引

```json
// Request
{
  "title": "本科生学籍管理规定",
  "content": "第五条 学生应在每学期开学两周内完成注册……",
  "doc_type": "regulation",     // 可选，不传则保持原值
  "grade_years": "all"          // 可选，不传则保持原值
}

// Response 200 — 返回更新后的文档（含最新 chunk_count，索引同步重建）
```

---

### DELETE `/admin/knowledge/{doc_id}` — 删除文档

- **认证**：需要（管理员/教务人员）
- **用途**：删除 PostgreSQL 记录 + 清理 ChromaDB 向量

```json
// Response 200
{ "message": "文档已删除" }
```

---

### POST `/admin/knowledge/import` — 批量导入

- **认证**：需要（管理员/教务人员）
- **Content-Type**：`multipart/form-data`
- **用途**：上传 JSON 文件批量导入规章资料

```bash
curl -X POST http://localhost:8000/api/v1/admin/knowledge/import \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@data/sample_regulations.json"
```

```json
// Response 200
{ "message": "成功导入 3 条文档" }
```

**JSON 文件格式：**
```json
[
  {
    "title": "本科生学籍管理规定",
    "content": "第一条 …… 第二条 ……",
    "doc_type": "regulation",      // 可选，默认 regulation
    "grade_years": "all"           // 可选，默认 all
  }
]
```

---

### POST `/admin/knowledge/upload` — 上传文档自动解析

- **认证**：需要（管理员/教务人员）
- **Content-Type**：`multipart/form-data`
- **用途**：上传 PDF / Word (.docx) / Markdown / TXT 文件，自动解析 → 清洗 → 分块 → 向量化入库
- **限制**：文件大小最大 10MB

```bash
curl -X POST http://localhost:8000/api/v1/admin/knowledge/upload \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@本科生学籍管理规定.pdf" \
  -F "doc_type=program" \
  -F "grade_years=2023"
```

```json
// Response 200
{
  "message": "上传成功",          // 异步索引开启时为「上传成功，索引中」
  "doc": {
    "id": "uuid",
    "title": "本科生学籍管理规定",
    "chunk_count": 18,
    "file_type": "pdf",
    "doc_type": "program",
    "grade_years": "2023",
    "status": "ready",
    "metadata": { "source": "本科生学籍管理规定.pdf", "format": "pdf", "total_pages": 12 },
    "content_preview": "第一条 为规范学生学籍管理……"
  }
}
```

> `doc_type` / `grade_years` 为表单字段，不传时默认 `regulation` / `all`。异步索引开启时 `status` 为 `pending`，前端可轮询列表或调用重建索引确认结果。

---

### GET `/admin/knowledge/formats` — 查询支持的文件格式

- **认证**：需要（管理员/教务人员）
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

- **认证**：需要（管理员/教务人员）
- **用途**：按标题模糊搜索（`ILIKE %keyword%`）

---

## 学业模块 `/students`（学生本人）

> 只能访问自己的数据，`user_id` 由 token 决定，接口不接受他人 ID。
> 绑定与成绩导入说明：学生自助接口**只读**成绩；成绩写入走教务侧，避免「我的绩点」被自己改。

### GET `/students/me/profile` — 学籍绑定状态

```json
// 未绑定
{"bound": false, "student_no": "", "major": "", "grade_year": ""}

// 已绑定
{"bound": true, "student_no": "2024010101", "major": "计算机科学与技术", "grade_year": "2024"}
```

### PUT `/students/me/profile` — 绑定/更新学号

```json
{
  "student_no": "2024010101",   // 6-20 位数字
  "major": "计算机科学与技术",
  "grade_year": "2024"          // 4 位年份
}
```

| 状态码 | 场景 |
|---|---|
| 200 | 绑定成功，返回最新绑定信息 |
| 400 | 学号/年级格式不合法 |
| 409 | 学号已被其他账号绑定 |

> 演示环境允许学生自助绑定，只保证学号唯一；生产环境应改为对接学校统一身份认证校验归属。

### GET `/students/me/courses` — 成绩单

```json
[
  {
    "id": "9f1c...",
    "course_code": "MATH101",
    "course_name": "高等数学",
    "credits": 6.0,
    "score": 78.0,
    "grade_point": 3.0,
    "module": "必修",
    "semester": "2024-2025-1",
    "is_retake": false
  }
]
```

### GET `/students/me/credits` — 学分与绩点汇总

```json
{
  "bound": true,
  "major": "计算机科学与技术",
  "grade_year": "2024",
  "course_count": 11,
  "earned_credits": 41.0,          // 成绩 >= 60 的学分（每门课取最高一次）
  "attempted_credits": 45.0,
  "gpa": 3.05,                     // 学分加权，4.0 制
  "by_module": {"必修": 27.0, "专业选修": 3.0, "通识选修": 6.0},
  "required_by_module": {"必修": 127.0, "专业选修": 10.0, "通识选修": 16.0},
  "required_total": 153.0,
  "gap_credits": 112.0,
  "failed_courses": [{"course_name": "计算机组成原理", "score": 58.0, "credits": 4.0, "semester": "2024-2025-2"}]
}
```

> 没维护学分要求时，`required_total` / `gap_credits` 为 `null`，只报已修构成，不编造差额。
> 未绑定学号时返回 `{"bound": false, ...}`（不返 404，前端据此引导绑定）。

---

## 教务-学业数据 `/admin/students`（管理员/教务人员）

### PUT `/admin/students/{user_id}/profile` — 代学生绑定

请求体与 `PUT /students/me/profile` 相同。用户不存在返回 404。

### POST `/admin/students/{user_id}/courses/import` — 导入成绩

- **Content-Type**：`multipart/form-data`
- **参数**：`file`（CSV 或 JSON）、`replace`（query，默认 `false`）

CSV 支持中英文表头，按顺序识别：

```csv
课程代码,课程名称,学分,成绩,学期,模块,重修
MATH101,高等数学,6,78,2024-2025-1,必修,否
MATH102,线性代数,3,72,2024-2025-2,必修,是
```

- 成绩支持百分制或等级制（优秀/良好/中等/及格/不合格）
- 模块归一为 `必修 / 专业选修 / 通识选修`
- 唯一键 `(user_id, semester, course_name)`：重复导入是更新，不会堆重复行
- `replace=true` 先清空该学生全部成绩再写入（教务系统整表导出时用）
- 缺课程名的行会被跳过，不让单行脏数据拖垮整批

```json
{"total": 12, "inserted": 10, "updated": 2, "student_no": "2024010101"}
```

| 状态码 | 场景 |
|---|---|
| 400 | 文件为空 / 解析失败 / 没有有效行 |
| 403 | 学生角色调用 |
| 404 | 目标用户不存在 |

### GET `/admin/students/{user_id}/summary` — 查看学生汇总

返回结构同 `GET /students/me/credits`。

### DELETE `/admin/students/{user_id}/courses` — 清空成绩

导入出错时使用，返回 `{"deleted": true}`。

---

## 学分要求 `/admin/credit-requirements`（管理员/教务人员）

### POST `/admin/credit-requirements/import` — 导入培养方案学分要求

```json
[
  {"major": "计算机科学与技术", "grade_year": "2024", "module": "必修", "required_credits": 127},
  {"major": "计算机科学与技术", "grade_year": "2024", "module": "专业选修", "required_credits": 10},
  {"major": "计算机科学与技术", "grade_year": "2024", "module": "通识选修", "required_credits": 16}
]
```

> 上述数字取自 `data/generated/credit_requirements_2024.json`（由 2024 级培养方案 PDF 解析得到）。
> 三个专业：计算机科学与技术 153、人工智能 152、网络空间安全 152，模块学分之和均已与方案声明的
> 毕业最低学分交叉校验一致。

按 `专业 + 年级 + 模块` 覆盖写入，返回 `{"saved": 3}`。`module` 不在三档内返回 400。

### GET `/admin/credit-requirements` — 查看已维护的要求

支持 `?major=计算机科学与技术&grade_year=2024` 过滤。

---

## 健康检查

### GET `/api/health`

- **认证**：不需要
- **用途**：Docker healthcheck / 负载均衡探活

```json
{
  "status": "ok",
  "app": "智能校园教务问答平台"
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
| 403 | 无权限 | 学生访问 `/admin/*`，或非 admin 访问 `/admin/users` |
| 404 | 资源不存在 | 文档/会话/消息不存在；会话不属于当前用户（统一返回 404，避免会话枚举） |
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
