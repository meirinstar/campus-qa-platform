# AGENTS.md — 智能校园教务问答平台 项目指南

## 项目概述

校园教务 RAG 问答系统。学生自然语言提问 → 向量/关键词混合检索规章知识库 → LLM 生成带条款引用的回答 → SSE 流式返回；检索不到或引用校验不通过时明确拒答。

> 本项目由一个通用 RAG 客服 Demo 迁移而来，本文档为迁移后的准确描述。
> 设计动机与取舍见 `docs/campus-qa-plan.md`，接口细节见 `docs/api.md`。

## 常用命令

### 后端（Python/FastAPI）

```bash
cd backend
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
# API 文档自动生成在 http://localhost:8000/docs
# 全量测试
python -m pytest -q
```

### 前端（Next.js/React）

```bash
cd frontend
npm install
npm run dev         # http://localhost:3000
npm run build
```

### Docker 部署

```bash
docker-compose up -d              # postgres / redis / chromadb / backend / celery-worker / frontend / nginx
docker-compose logs -f backend    # 查看后端日志
docker-compose logs -f celery-worker
docker-compose down -v            # 停止并清除数据
```

## 架构设计

### 后端分层

```
api/v1/          # HTTP 路由层 — 只做参数校验和响应，逻辑委托给 services
  auth.py        #   注册/登录/刷新Token/当前用户
  sessions.py    #   会话 CRUD + 消息历史
  chat.py        #   SSE 流式问答（核心接口，支持 doc_type/grade 过滤）
  knowledge.py   #   知识库管理（admin/teacher）
  users.py       #   用户与角色管理（仅 admin）
  students.py    #   我的学业（学生自助）+ 成绩/学分要求导入（admin/teacher）
services/        # 业务逻辑层 — 无 HTTP 依赖，可被 API 和 Celery 复用
  auth_service.py
  chat_service.py        #   含会话归属校验 session_belongs_to
  knowledge_service.py   #   切分/索引编排，index_document 统一同步与异步路径
  memory_service.py      #   Token 感知历史窗口 + 规则化摘要
  document_parser.py     #   PDF/DOCX/MD/TXT 解析与清洗
  evaluation_service.py  #   检索与回答指标（规则化，不调 LLM）
  student_service.py     #   学籍绑定、成绩导入、绩点换算、学分统计、模板化回答
models/          # SQLAlchemy ORM（User, Session, Message, KnowledgeDoc,
                 #                   StudentProfile, CourseRecord, CreditRequirement）
rag/             # RAG 管线核心
  graph.py       #   LangGraph 状态图：evidence_graph（决策+检索）+ 流式生成
  retriever.py   #   混合检索（ChromaDB + BM25 + RRF）、元数据过滤、索引版本同步
  embeddings.py  #   向量化（API → 字符 n-gram 哈希 → 简单哈希 三级降级）
  reranker.py    #   重排序（启发式关键词重叠）
  generator.py   #   LLM 生成（OpenAI 兼容协议），strict 模式用于校验失败重写
  router.py      #   意图路由（规则 + LLM 双层）：search / query / chat 三路
  citation.py    #   引用抽取、校验、来源构建（纯函数）
  prompts.py     #   教务人设、引用规则、拒答话术
core/            # 基础设施（config, database, redis, security）
tasks/           # Celery 异步索引（状态机 + 重试）
```

### 数据模型关系

```
User (role: admin | teacher | student)
  └─(1:*)─ Session ─(1:*)─ Message
                             ├─ role: "user" | "assistant"
                             └─ citations: JSON（答案真正引用到的条款）

StudentProfile (1:1 User) — 学号 / 专业 / 入学年级，学号唯一
  └─(1:*)─ CourseRecord：课程 / 学分 / 成绩 / 绩点 / 学期 / 模块 / 是否重修
                           唯一键 (user_id, semester, course_name)，重复导入即更新

CreditRequirement (独立) — 专业 + 年级 + 模块 → 要求学分（来自培养方案）

KnowledgeDoc (独立，不关联用户 — 规章是公共知识)
  ├─ title / content / chunk_count
  ├─ file_type:  manual | json | pdf | docx | md | txt
  ├─ doc_type:   regulation | program | notice | other   # 检索过滤维度
  ├─ grade_years: "all" | "2023" | "2023,2024"           # 适用年级
  ├─ status:     pending | indexing | ready | failed     # 异步索引状态
  ├─ error_msg / indexed_at / source_meta(JSON: 文件名、页码等)
```

### RAG 状态图流程

```
evidence_graph（ainvoke，只做决策与检索，很快）
analyze → route ─┬─ chat   → 结束（直接聊聊）
                 ├─ query  → 结束（个人数据，run_rag 查库后模板作答）
                 └─ search → retrieve → grade ─┬─ 有文档 → 结束（带证据）
                                                └─ 无文档且重试<2 → rewrite → retrieve

run_rag（流式，API 层消费）
  query 意图 → 查 student_profiles/course_records → 模板回答（不经 LLM，无引用）
  有无证据 ─┬─ 无 → 拒答话术（带教务处联系方式）
            └─ 有 → 透传 generator 的 token（真流式，增量扫 [n]）
                     └─ 生成结束 → verify_citations
                          ├─ 通过 → 下发 citation 事件
                          └─ 不通过 → reset 事件 + 重生成一次(strict) → 仍不过则拒答
```

## 关键设计决策

1. **环境变量 `.env` 在项目根目录**，backend 通过 `pydantic-settings` 读取
2. **数据库自动适配**：`database.py` 根据 `DATABASE_URL` 前缀切换 PostgreSQL/SQLite 引擎
3. **ChromaDB 本地持久化**：`PersistentClient` 存到 `chroma_data/`（或用 `CHROMA_PERSIST_PATH` 指定），不依赖 HTTP 服务
4. **Embedding 无外部依赖**：默认 sklearn HashingVectorizer 字符 n-gram（无词表、跨进程稳定），断网也能跑；有 API Key 时优先远程。早期用 TF-IDF，因在线场景词表漂移会导致查询向量退化为同一个而废弃
5. **JWT 双令牌**：access_token 30min + refresh_token 7d，前端自动用 refresh 换新
6. **SSE 非 WebSocket**：聊天流式返回用 Server-Sent Events，事件类型 `citation / token / reset / notice / done`
7. **角色以数据库为准**：token 里的 `role` 只用于前端隐藏入口，鉴权每次查库，改角色后无需重新登录
8. **限流在 Nginx 层**：普通用户 20r/m，管理员 60r/m，后端无独立限流中间件
9. **条款级切分**：先按 `第X条` 预切，超长条文再交 `RecursiveCharacterTextSplitter`，同一条的多个 chunk 共享 `clause_no`
10. **引用必须可追**：答案里的 `[n]` 越界即判幻觉；有证据却无引用也判不合格；`citations` 只返回答案真正用到的文档
11. **索引版本号**：`index_version` 存在 Chroma 集合 metadata，查询前按 TTL(5s) 比对后重建 BM25，解决多进程/重启后 BM25 为空
12. **异步索引可降级**：Celery broker 不可用时自动退回同步，不因基础设施缺失导致上传失败
13. **不引入 Alembic**：启动时 `_ADDED_COLUMNS` + `_ensure_schema()` 补列并回填旧数据（SQLite/PG 通用）
14. **个人数据不经过 LLM**：`data_query`（学分/绩点/单科成绩）直接读 `course_records`，用模板拼回答。
    理由：数字一旦让模型复述就有被改写风险，而这类答案本来就完全由结构化数据决定；
    代价是表达不如生成自然，换来的是零幻觉、可单测、毫秒级响应
15. **成绩只能由教务导入**：学生自助接口只读，写入走 `/admin/students/*`（admin/teacher）；
    否则「我的绩点」不可信。学号绑定只保证唯一，未接统一身份认证
16. **重排分数必须是「零匹配得零分」**：曾有 `exact_bonus = 1.5 / 1.0` 的写法，
    不精确匹配也给 1.0，乘权重后所有文档白得 0.2 底分 —— 实测「今天食堂吃什么」
    重排 0.207，而真正相关的「重修怎么报名」只有 0.095，阈值 0.1 因此同时误放和误拒。
    改为 `0.3 / 0.0` 后：无关问题 0.029~0.134，相关问题 0.147~0.697，两簇才分开。
    **改任何打分公式后都要重测阈值**，否则拒答会静默失效
17. **BM25 用单字 + bigram 切分**：纯单字会把「重修」拆成「重」「修」，强信号被稀释，
    短条款在长篇培养方案（表格 chunk 上千字、单字覆盖广）面前永远排不过。
    加 bigram 后「重修怎么报名」的目标条款从第 10 名升到第 1 名。
    索引与查询必须共用 `_tokenize()`，否则会重现 TfidfVectorizer 词表漂移那类问题

## 注意事项

- `requirements.txt` 中的 `passlib[bcrypt]` 会被 `security.py` 直接 `import bcrypt` 使用
- **Chroma 的 collection 句柄会缓存 metadata**：别的进程 `modify` 后，旧句柄读到的仍是旧值，必须 `client.get_collection()` 重新取句柄才能看到版本号变化
- ChromaDB 的 `PersistentClient` 不支持并发写入，多进程部署时 API 与 worker 需共享卷并注意写入时序
- `reranker.py` 中 cross-encoder 加载被跳过（`_try_load_cross_encoder` 返回 None），避免下载大模型
- 扫描件 PDF 无法解析（PyPDF2 只取文本层），需先转文本再上传
- 旧库升级后，历史向量没有 `doc_type`，按类型过滤时走「缺失视为通用」的放宽逻辑；需严格过滤请点一次重建索引

## 测试

```bash
cd backend && python -m pytest -q      # 380 项通过（参数化展开后 380 个用例）
cd frontend && npx tsc --noEmit        # 类型检查
```

测试使用独立 SQLite 文件，可反复运行。覆盖：认证、会话归属、知识库接口、条款切分、引用校验、文档解析、Embedding、重排、意图路由（search/query/chat）、记忆、评估、RBAC、索引一致性、索引任务、老库迁移、学业数据（绑定/导入/统计/data_query 回答）。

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

| 产出 | 状态 |
|------|------|
| LangGraph 状态图编排 | ✅ |
| 混合检索 (ChromaDB 向量 + BM25 关键词 + RRF 融合) | ✅ |
| 文档重排序 (启发式关键词重叠评分) | ✅ |
| SSE 流式返回 | ✅ |
| Embedding 三级降级 (API → 字符 n-gram 哈希 → MD5 哈希) | ✅ |

### 第三阶段：工程质量（已完成 ✅）

| 产出 | 状态 |
|------|------|
| 技术方案文档 (`docs/architecture.md`) | ✅ |
| API 接口文档 (`docs/api.md`) | ✅ |
| 单元测试（当前 380 项） | ✅ |
| Celery 异步索引任务（含重试） | ✅ |
| 会话直链功能 (`/chat/[id]` 支持 URL 分享) | ✅ |

### 第四阶段：文档解析（已完成 ✅）

| 产出 | 状态 |
|------|------|
| PDF 文本解析 (PyPDF2) / Word (python-docx) | ✅ |
| Markdown 解析 / TXT 编码检测链 | ✅ |
| 文本清洗（控制字符、断行合并、空行压缩） | ✅ |
| 文件上传 API (`POST /admin/knowledge/upload`) | ✅ |
| 前端拖拽上传组件 | ✅ |

### 第五阶段：Agent 升级（已完成 ✅）

| 产出 | 状态 |
|------|------|
| 问题路由器 (规则引擎 + LLM 双层决策) | ✅ |
| 路由节点 (闲聊→direct_chat / 检索→RAG 管线) | ✅ |
| 多轮对话 Memory (Token 感知窗口 + 摘要压缩) | ✅ |

### 第六阶段：生产就绪（已完成 ✅）

| 产出 | 状态 |
|------|------|
| RAG 评估体系（检索 6 指标 + 回答 5 指标 + 标注集） | ✅ |
| 生产部署文档 + 安全检查清单 + 备份策略 | ✅ |
| 架构设计文档 + API 接口文档 | ✅ |

### 第七阶段：教务化改造（已完成 ✅）

> 目标：从「通用问答 Demo」变成「可追责的教务问答」

| 产出 | 状态 |
|------|------|
| 条款级切分 + 条款/页码元数据 | ✅ |
| 真实引用校验 + 校验失败重生成 + 拒答 | ✅ |
| 真 token 流式（首字延迟不再等于整段生成） | ✅ |
| 元数据过滤端到端（`doc_type` / `grade`） | ✅ |
| 三角色 RBAC + 用户角色管理接口 | ✅ |
| 会话归属校验（写入侧越权） | ✅ |
| Celery 异步索引 + 状态机 + 失败降级 | ✅ |
| BM25 跨进程一致性（Chroma metadata 版本号） | ✅ |
| 老库启动自动补列 | ✅ |
| 前端：依据列表渲染、reset/notice 事件、角色入口 | ✅ |

### 第八阶段：个人数据（已完成 ✅）

> 目标：让「我还差几个学分」「我高数多少分」这类问题可答，且数字不可被模型改写

| 产出 | 状态 |
|------|------|
| 学籍绑定（student_profiles，学号唯一） | ✅ |
| 成绩记录表 + CSV/JSON 导入（按学期+课程覆盖） | ✅ |
| 学分要求表（专业+年级+模块） | ✅ |
| 绩点换算 / 学分汇总（每门课取最高一次） | ✅ |
| `data_query` 意图三路分流（规则 + LLM 兜底） | ✅ |
| 个人数据模板作答（不经 LLM，无引用） | ✅ |
| 学生自助接口 + 教务导入接口（权限隔离） | ✅ |
| 前端「我的学业」页（绑定、学分进度、成绩单） | ✅ |

### 下一步（未做）

| 事项 | 说明 |
|------|------|
| Redis 答案缓存 | `core/redis_client.py` 已存在但未接线，需真实流量验证收益 |
| 扫描件 OCR | 当前只支持文本型 PDF，未引入视觉模型（有意控制依赖） |
| 拒答阈值标定 | `grade_documents` 阈值需用标注集扫 0.2–0.5，取代硬编码 0.1 |
