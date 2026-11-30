# 技术方案文档 — RAG Ecommerce 智能客服问答系统

> 版本 1.0 | 2026-08-07

---

## 一、业务需求到技术需求的映射

### 1.1 业务场景

电商平台有大量商品信息（手机、电脑、耳机、配件等），客服需要快速准确地回答用户关于商品参数、价格、售后政策的问题。传统方案面临三个痛点：

| 痛点 | 传统方案 | 本系统方案 |
|------|---------|-----------|
| 知识分散 | 客服记忆 / 手册查阅 | 统一知识库，一次录入永久可用 |
| 回答不一致 | 不同客服给出不同答案 | LLM 基于同一知识源生成，回答标准化 |
| 无法溯源 | 口头回答无记录 | 每条回答带引用编号，可追溯来源文档 |

### 1.2 技术需求推导

```
业务需求                      技术需求                       选型决策
──────────────────────────────────────────────────────────────────
用户自然语言提问       →    需要 LLM 理解+生成          →   DeepSeek API (OpenAI 兼容)
回答必须基于真实商品   →    需要检索增强 (RAG)          →   LangGraph 编排管线
检索要准               →    单一检索不够                →   向量 + BM25 混合检索
不能检索到无关内容     →    需要二次排序                →   启发式 Reranker
流式体验               →    不能等全部生成完再显示       →   SSE (Server-Sent Events)
多轮对话               →    需要上下文管理              →   会话 + 消息持久化
多人使用               →    需要用户系统                →   JWT 双令牌认证
管理员维护知识库       →    需要权限分级                →   user / admin 角色
生产环境部署           →    需要容器化                   →   Docker Compose + Nginx
```

---

## 二、系统架构

### 2.1 整体架构图

```mermaid
graph TD
    subgraph 客户端
        A[浏览器 - Next.js 14]
    end

    subgraph 网关层
        B[Nginx :80]
    end

    subgraph 应用层
        C[FastAPI :8000]
        D[Celery Worker]
    end

    subgraph 数据层
        E[(PostgreSQL)]
        F[(Redis)]
        G[(ChromaDB)]
    end

    subgraph 外部服务
        H[DeepSeek LLM API]
    end

    A -->|HTTP/SSE| B
    B -->|/api/*| C
    B -->|/| A
    C -->|读写| E
    C -->|缓存/限流| F
    C -->|向量检索| G
    C -->|LLM 调用| H
    D -->|异步索引| G
    D -->|读写| E
    D -->|任务队列| F
```

### 2.2 为什么是这个架构？

**Nginx 在最前面而不是直连 FastAPI：**
- 统一入口，前端开发用 `/api/v1` 代理到后端，无需跨域配置
- 限流在网关层做，FastAPI 不感知（关注点分离）
- 静态资源缓存 `/_next/static`，减轻前端服务器压力
- SSE 长连接特殊处理（`proxy_buffering off`），避免代理层缓冲导致流式中断

**Celery Worker 独立进程：**
- 文档索引（分块 + 向量化）是 CPU 密集型操作，不应阻塞 API 请求
- Worker 可独立扩缩容，不影响 API 服务

**ChromaDB 用 PersistentClient 而非 HTTP：**
- 本地开发免配置，Docker 中也可用 volume 持久化
- 避免了 HTTP 网络开销，向量检索更快
- 代价：不支持多进程并发写入，但当前查询量不需要

---

## 三、数据流

### 3.1 知识入库流程

```mermaid
sequenceDiagram
    participant Admin as 管理员
    participant API as FastAPI
    participant DB as PostgreSQL
    participant Celery as Celery Worker
    participant Embed as Embedding Service
    participant Chroma as ChromaDB

    Admin->>API: POST /admin/knowledge (title, content)
    API->>DB: INSERT knowledge_docs
    API->>Embed: embed_texts(chunks)
    Embed-->>API: 向量列表
    API->>Chroma: add_documents(chunks, embeddings)
    API-->>Admin: 201 Created
    Note over Celery: 异步重索引任务（备用）
    Celery->>DB: 读取文档
    Celery->>Chroma: 删除旧向量
    Celery->>Embed: 重新向量化
    Celery->>Chroma: 写入新向量
```

### 3.2 问答流程（核心 RAG 管线）

```mermaid
sequenceDiagram
    participant User as 用户
    participant API as FastAPI
    participant Graph as LangGraph
    participant Retriever as 混合检索器
    participant Chroma as ChromaDB
    participant Reranker as Reranker
    participant LLM as DeepSeek API

    User->>API: POST /chat/{id} (question)
    API->>API: 保存 user message
    API->>Graph: run_rag(question, history)

    Note over Graph: 节点1: analyze_question
    Graph->>Graph: 提取关键信息

    Note over Graph: 节点2: retrieve_docs
    Graph->>Retriever: search(question, top_k=10)
    Retriever->>Retriever: embed_query(question)
    Retriever->>Chroma: query(vector, n=20)
    Retriever->>Retriever: BM25 关键词检索
    Retriever->>Retriever: RRF 融合排序
    Retriever-->>Graph: top 10 documents

    Note over Graph: 节点3: grade_documents
    Graph->>Reranker: rerank(question, docs)
    Reranker-->>Graph: 重排序 + 过滤 (score > 0.1)
    alt 有相关文档
        Graph->>Graph: 进入 generate
    else 无文档 + 重试 < 2
        Graph->>Graph: rewrite_query → 回到 retrieve
    end

    Note over Graph: 节点4: generate_answer
    Graph->>LLM: prompt + context + question (stream)
    LLM-->>Graph: token by token

    Note over Graph: 节点5: check_hallucination
    Graph->>Graph: 引用 vs 文档 一致性检查

    Note over Graph: 节点6: format_output
    Graph-->>API: citation + tokens
    API-->>User: SSE: {type: "citation", data: [...]}
    API-->>User: SSE: {type: "token", content: "..."}
    API-->>User: SSE: {type: "done"}
    API->>API: 保存 assistant message
```

### 3.3 关键数据流决策

**为什么先检索再重排序，而不是检索直接给 LLM？**
- 向量检索对语义敏感但对精确关键词不敏感（"iPhone 16" 和 "iPhone 15" 向量距离可能很近）
- BM25 对关键词精确但对语义不敏感（"手机" 和 "移动电话" 匹配不到）
- RRF 融合两者优势，重排序再做精细调整
- 最终给 LLM 的是「经过两轮筛选的高质量上下文」

**为什么用 LangGraph 而不是直接调用 retriever + LLM？**
- 状态图提供了条件分支能力：检索不到 → 重写查询 → 重新检索
- 6 个节点的职责分离，每个节点可独立测试和替换
- 未来扩展（如加入 Agent 决策节点）只需加节点，不改现有逻辑

---

## 四、模块职责与边界

### 4.1 后端模块

```
api/v1/          ← HTTP 层：参数校验 + 响应格式化，不写业务逻辑
  auth.py             输入: JSON → 输出: TokenResponse
  sessions.py         输入: Token → 输出: SessionResponse[]
  chat.py             输入: question → 输出: SSE stream
  knowledge.py        输入: title+content → 输出: DocResponse

services/        ← 业务层：纯逻辑，不依赖 HTTP 请求对象
  auth_service.py     用户注册/登录/密码管理
  chat_service.py     会话+消息的 CRUD
  knowledge_service.py 文档 CRUD + 文本分块 + 索引

models/          ← 数据层：ORM 映射，不写业务逻辑
  user.py / session.py / message.py / knowledge.py

rag/             ← RAG 管线：可独立于 API 测试
  graph.py            LangGraph 状态图编排（总控）
  retriever.py        混合检索（ChromaDB + BM25）
  embeddings.py       文本向量化（三级降级）
  reranker.py         重排序（启发式）
  generator.py        LLM 答案生成（流式 + 非流式）

core/            ← 基础设施：可被任何模块引用
  config.py           环境变量管理
  database.py         SQLAlchemy 引擎 + session
  security.py         JWT + bcrypt
  redis_client.py     Redis 连接池
```

### 4.2 前端模块

```
app/
  layout.tsx      ← 全局布局：侧边栏 + 认证状态检查
  page.tsx        ← 入口：自动跳转
  login/          ← 登录页
  register/       ← 注册页
  chat/           ← 聊天主页：会话列表 + 对话区
    _components/
      ChatClient.tsx  ← 核心聊天组件（可复用）
    [id]/         ← 会话直链（2026-08 新增）
  admin/          ← 知识库管理：CRUD + 批量导入
  settings/       ← 个人设置：修改密码

lib/
  api.ts          ← API 封装：带 token 注入 + 401 自动跳转
  auth.ts         ← Zustand 状态管理：登录/登出/用户信息
  types.ts        ← TypeScript 类型定义
```

### 4.3 模块间依赖规则

```
✅ 允许的依赖方向：
   api → services → models → core
   api → rag
   tasks → services / rag / models / core

❌ 禁止的依赖方向：
   services → api       （业务层不应知道 HTTP 细节）
   models → services    （数据层不应有业务逻辑）
   rag → api            （RAG 管线应独立于传输层）
```

---

## 五、关键设计决策与 Trade-off 分析

### 决策 1：ChromaDB vs Milvus

| 维度 | ChromaDB | Milvus |
|------|----------|--------|
| 部署复杂度 | `pip install` 即可，本地持久化 | 需要独立服务，内存 >= 4GB |
| 性能 | 适合百万级以下文档 | 适合亿级文档 |
| 功能 | 基础 CRUD + metadata 过滤 | 分区、索引类型选择、分布式 |
| 运维成本 | 零（嵌入式） | 高（独立集群） |

**选择 ChromaDB 的原因：** 商品知识库规模在百到万级，ChromaDB 完全够用。省下的运维复杂度用于打磨 RAG 管线质量。如果未来文档量达到百万级，迁移路径清晰：ChromaDB → Milvus 的 API 差异仅封装在 `retriever.py` 一个文件里。

### 决策 2：SSE vs WebSocket vs 普通轮询

| 维度 | SSE | WebSocket | 轮询 |
|------|-----|-----------|------|
| 协议 | HTTP（单向） | WS（双向） | HTTP |
| 复杂度 | 低，浏览器原生支持 | 中，需要 WS 库 | 低 |
| 适用场景 | 服务端→客户端推送 | 双向实时通信 | 不适用 |

**选择 SSE 的原因：** RAG 问答场景是单向的（用户发问题 → AI 流式返回），不需要双向通信。SSE 比 WS 简单：HTTP 协议无需升级握手，Nginx 配置简单，浏览器 `EventSource` 原生支持。代价是不能从客户端主动取消生成（需要用 `fetch` + `AbortController` 代替原生 `EventSource`）。

### 决策 3：LangGraph 状态图 vs 硬编码流程

**选择 LangGraph 的原因：**
- 条件分支天然适配：检索不到 → 重写查询 → 重新检索，这种「根据中间结果决定下一步」的逻辑用 if-else 会很乱
- 节点职责隔离：analyze / retrieve / grade / generate / check 每个节点独立开发、独立测试、独立替换
- 未来扩展：加 Agent 决策节点不改现有节点，只在图中插入新节点和边

**代价：** 多引入一个框架依赖（langgraph），学习曲线略高。但对于面试来说，这正是「我不是简单调 API，我理解了编排模式」的证明。

### 决策 4：JWT 双令牌 vs Session Cookie

| 维度 | JWT 双令牌 | Session Cookie |
|------|-----------|---------------|
| 服务端状态 | 无状态（令牌自带信息） | 有状态（服务端存 session） |
| 水平扩展 | 天然支持 | 需要共享 session 存储 |
| 安全性 | access 短期 + refresh 长期 | 单一 session |
| 前端适配 | 移动端/API 都可用 | 仅浏览器 |

**选择 JWT 的原因：** access_token 30min 过期 + refresh_token 7d，结合前端自动刷新，兼顾安全和体验。token 中携带 `role` 仅用于前端隐藏入口；**鉴权每次按主键查库**，管理员改角色后对方立刻生效，不需要等 token 过期重新登录。

### 决策 5：Embedding 三级降级策略

```
API 模式 (远程 Embedding API)
  ↓ 失败或无配置
字符 n-gram 哈希 (本地, sklearn HashingVectorizer, 不需要 GPU)
  ↓ 极端情况失败
简单哈希 (MD5 字符向量)
```

**为什么这样设计：** 开发环境不需要配置 Embedding API Key 就能跑通全流程。字符级 n-gram 对中文友好（不需要分词），效果不是最优，但足够验证流程。生产环境配置 API Key 后自动切换。三级降级确保系统永远不会因为向量化失败而崩溃。

**为什么本地回退用 HashingVectorizer 而不是 TF-IDF：**
TF-IDF 依赖 `fit` 出来的词表，而本项目是「先入库、后查询」的在线场景，词表会漂移——
新查询含词表外字符时整行为 0；重建词表后已入库向量与新向量不在同一特征空间；
API 与 Celery worker 各自 fit，向量空间还互不相通。
HashingVectorizer 把 n-gram 直接哈希到固定 1024 维，**无词表、无状态**，
同一文本在任何进程、任何时刻都得到同一向量，代价是可解释性变差（无法反查特征词）。

### 决策 6：前端技术栈 Next.js vs Vue 3

**选择 Next.js 的原因：** （与路线图不一致，这是一个需要说明的 trade-off）
- Next.js App Router 支持 SSR + SSG，SEO 友好
- React 生态更成熟（react-markdown、zustand 等）
- API Routes 内置代理功能（`next.config.js` rewrites），开发环境无需 Nginx
- 如果团队技术栈是 Vue，迁移成本可控：组件逻辑是纯 TypeScript，UI 层重写即可

---

## 六、非功能需求

| 需求 | 实现方式 | 当前状态 |
|------|---------|---------|
| 安全性 | JWT 认证、bcrypt 密码哈希、Nginx 限流、CORS 白名单 | ✅ |
| 可靠性 | Embedding 三级降级、Celery 任务重试（3次）、数据库连接池 | ✅ |
| 可维护性 | 分层架构、模块边界清晰、类型提示（TypeScript + Pydantic） | ✅ |
| 可扩展性 | retriever/generator/embedding 接口化、Docker Compose 独立扩缩 | ✅ |
| 可观测性 | 健康检查端点 `/api/health`、Docker healthcheck | 🟡 缺结构化日志 |

---

## 七、待改进项（技术债）

| 优先级 | 问题 | 影响 | 改进方向 |
|--------|------|------|---------|
| P0 | 仅支持手动录入 + JSON 导入 | 知识入库门槛高 | 接入 PDF/Word/Markdown 解析 |
| P0 | 无 Agent 决策能力 | 每问必检索，闲聊场景浪费 | LangGraph 加 Tool 节点 |
| P1 | Embedding 模型名硬编码 | DeepSeek API 不可用 | 配置驱动的模型选择 |
| P1 | 查询重写过于简单 | 检索召回率不稳定 | 用 LLM 做语义查询重写 |
| P1 | Reranker 未启用 Cross-encoder | 重排序精度有提升空间 | 可选加载 sentence-transformers |
| P2 | 无结构化日志 | 问题排查困难 | 接入 loguru 或 structlog |
| P2 | 无 RAG 评估体系 | 无法量化优化效果 | 检索命中率 + 回答质量评分 |
