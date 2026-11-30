# AGENTS.md — 智能校园教务问答平台 项目指南

## 迁移状态（2026-11-30）

本项目已从「电商商品问答」迁移为「校园教务问答」。已完成 P1 + P2：

P1 可追责问答内核：
- 条款级切分（`knowledge_service.split_into_clauses`）
- 引用解析与校验（`rag/citation.py`）、`prompts.py` 集中管理话术
- 真流式 + 流式引用校验（`rag/graph.py` 的 `evidence_graph` + `run_rag`）
- 会话归属校验（`chat_service.session_belongs_to`）

P2 平台化：
- 三角色 RBAC（`models/user.py` 的 `role`；`api/dependencies.py` 的 `get_admin_user` / `get_staff_user`）
- 用户角色管理接口（`api/v1/users.py`，管理员专用，禁止改自己）
- 知识库 `doc_type` / `grade_years` / `status` / `error_msg` / `source_meta` 落库
- Celery 异步索引接线（`knowledge_service.enqueue_index` + `tasks/index_task.py`，broker 不可用自动退回同步）
- BM25 跨进程一致性（`retriever` 用 Chroma metadata 存 `index_version`，TTL 检查后重建）
- 老库自动补列（`core/database.py` 的 `_ADDED_COLUMNS` + `_ensure_schema`）
- 元数据过滤端到端可用（`POST /chat/{id}` 支持 `doc_type` / `grade`）

待做：Redis 答案缓存、`data_query` 意图（个人成绩/学分查询）。
**以 `README.md` 和 `docs/campus-qa-plan.md` 为准**，下方部分章节仍是迁移前的电商表述。

## 项目概述

校园教务 RAG 问答系统。学生自然语言提问 → 向量/关键词混合检索规章知识库 → LLM 生成带条款引用的回答 → SSE 流式返回；检索不到或引用校验不通过时明确拒答。

## 常用命令

### 后端（Python/FastAPI）

```bash
cd backend
# 安装依赖
pip install -r requirements.txt
# 启动开发服务器
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
# API 文档自动生成在 http://localhost:8000/docs
```

### 前端（Next.js/React）

```bash
cd frontend
# 安装依赖
npm install
# 启动开发服务器
npm run dev         # http://localhost:3000
# 构建
npm run build
```

### Docker 部署

```bash
docker-compose up -d          # 启动全部 7 个服务
docker-compose logs -f backend  # 查看后端日志
docker-compose down -v        # 停止并清除数据
```

## 架构设计

### 后端分层

```
api/v1/          # HTTP 路由层 — 只做参数校验和响应，逻辑委托给 services
  auth.py        #   注册/登录/刷新Token
  sessions.py    #   会话 CRUD
  chat.py        #   SSE 流式问答（核心接口）
  knowledge.py   #   知识库管理（管理员）
services/        # 业务逻辑层 — 无 HTTP 依赖，可被 API 和 Celery 复用
  auth_service.py
  chat_service.py
  knowledge_service.py
models/          # SQLAlchemy ORM 模型（User, Session, Message, KnowledgeDoc）
rag/             # RAG 管线核心
  graph.py       #   LangGraph 状态图编排
  retriever.py   #   混合检索（ChromaDB + BM25 + RRF）
  embeddings.py  #   向量化（API → TF-IDF → 哈希 三级降级）
  reranker.py    #   重排序
  generator.py   #   LLM 答案生成（OpenAI 兼容协议）
core/            # 基础设施（config, database, redis, security）
tasks/           # Celery 异步任务
```

### 数据模型关系

```
User (1) ──→ (*) Session (1) ──→ (*) Message
                                      ├─ role: "user" | "assistant"
                                      └─ citations: JSON (引用来源)

KnowledgeDoc (独立，不关联用户)
  ├─ content: 商品详细描述文本
  ├─ chunk_count: 分块数量
  └─ file_type: "manual" | "json" | "csv"
```

### RAG 状态图流程

```
analyze → retrieve → grade ─┬─ 有文档 → generate → check → format
                             └─ 无文档+重试<2 → rewrite → retrieve
```

## 关键设计决策

1. **环境变量 `.env` 在项目根目录**，backend 通过 `pydantic-settings` 读取
2. **数据库自动适配**：`database.py` 根据 `DATABASE_URL` 前缀自动切换 PostgreSQL/SQLite 引擎
3. **ChromaDB 本地持久化**：默认使用 `PersistentClient` 存到 `chroma_data/` 目录，不依赖 HTTP 服务
4. **Embedding 无外部依赖**：默认使用 sklearn TF-IDF，无需联网下载模型
5. **JWT 双令牌**：access_token 30min + refresh_token 7d，前端自动用 refresh 换新
6. **SSE 非 WebSocket**：聊天流式返回用 Server-Sent Events，更简单的 HTTP 协议
7. **管理员自动创建**：首次启动在 `lifespan` 中根据环境变量创建 admin 账号
8. **限流在 Nginx 层**：普通用户 20r/m，管理员 60r/m，后端无独立限流中间件
9. **查询重写策略简单**：只是截断原问题取前半部分重新检索，可优化为语义改写

## 注意事项

- `requirements.txt` 中的 `passlib[bcrypt]` 会被 `security.py` 直接 `import bcrypt` 使用
- ChromaDB 的 `PersistentClient` 不支持并发写入，多进程需要加锁
- `reranker.py` 中 cross-encoder 加载被跳过（`_try_load_cross_encoder` 返回 None），避免下载大模型

## 开发阶段规划

### 第一阶段：核心 MVP（已完成 ✅）

> 目标：验证 RAG 技术可行性，跑通「提问 → 检索 → 回答」最小闭环

| 产出 | 状态 |
|------|------|
| FastAPI 项目骨架 + 配置管理 | ✅ |
| SQLAlchemy 异步引擎 (PostgreSQL/SQLite 适配) | ✅ |
| JWT 认证 (注册/登录/Token刷新) | ✅ |
| 基础 RAG 管线 (向量检索 + LLM 生成) | ✅ |
| 手动录入知识库 (单条 + JSON 批量导入) | ✅ |
| Next.js 前端 (登录/注册/聊天/管理) | ✅ |
| Docker Compose 本地开发环境 | ✅ |

### 第二阶段：增强 RAG 质量（已完成 ✅）

> 目标：提升检索准确率和回答质量

| 产出 | 状态 |
|------|------|
| LangGraph 状态图编排 (6节点流程) | ✅ |
| 混合检索 (ChromaDB 向量 + BM25 关键词 + RRF 融合) | ✅ |
| 文档重排序 (启发式关键词重叠评分) | ✅ |
| SSE 流式返回 | ✅ |
| 引用来源标注 ([1] [2] 格式) | ✅ |
| Embedding 三级降级 (API → TF-IDF → 哈希) | ✅ |

### 第三阶段：工程质量（已完成 ✅）

> 目标：补齐文档、测试、异步任务

| 产出 | 状态 |
|------|------|
| 技术方案文档 (`docs/architecture.md`) | ✅ |
| API 接口文档 (`docs/api.md`) | ✅ |
| 单元测试 (219 个用例, 11 个测试文件) | ✅ |
| Celery 异步索引任务 (3 个任务, 含重试) | ✅ |
| 会话直链功能 (`/chat/[id]` 支持 URL 分享) | ✅ |

### 第四阶段：文档解析（已完成 ✅）

> 目标：支持 PDF/Word/Markdown/TXT 上传自动解析

| 产出 | 状态 |
|------|------|
| PDF 文本解析 (PyPDF2) | ✅ |
| Word (.docx) 文本解析 (python-docx) | ✅ |
| Markdown 解析 (正则剥离语法) | ✅ |
| TXT 解析 (编码检测链 UTF-8→GBK→...) | ✅ |
| 文本清洗 (去控制字符、合并断行、压缩空行) | ✅ |
| 文件上传 API (`POST /admin/knowledge/upload`) | ✅ |
| 前端拖拽上传组件 (支持 PDF/Word/MD/TXT) | ✅ |

### 第五阶段：Agent 升级（已完成 ✅）

> 目标：让 AI 自主判断是否需要检索

| 产出 | 状态 |
|------|------|
| 问题路由器 (规则引擎 + LLM 双层决策) | ✅ |
| Agent 路由节点 (闲聊→direct_chat / 检索→RAG管线) | ✅ |
| 多轮对话 Memory (Token感知窗口 + 摘要压缩) | ✅ |
| 修复 chat_history 丢失 bug (generate_with_citations) | ✅ |

### 第六阶段：生产就绪（已完成 ✅）

> 目标：评估体系、生产部署文档

| 产出 | 状态 |
|------|------|
| RAG 评估体系 (检索6指标 + 回答5指标 + 10条标注查询) | ✅ |
| 生产部署文档 + 安全检查清单 + 备份策略 + 性能调优 | ✅ |
| 架构设计文档 (6 个关键决策 + trade-off 分析) | ✅ |
| API 接口文档 (9 个接口 + 请求/响应示例) | ✅ |
