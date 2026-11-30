# 技术方案文档 — 智能校园教务问答平台

> 版本 2.0 | 2026-11-30

一个面向高校教务的 RAG 问答系统。核心命题不是「把文档丢给大模型」，而是**让每个回答都能落到具体条款，答不出来时要敢拒答**。

---

## 一、业务需求到技术需求的映射

### 1.1 业务场景

教务处的规章文件（学籍管理规定、选课管理办法、培养方案、学位授予细则）动辄几十页，学生的问题却是口语化的：

> 「我高数挂了，重修还要交钱吗？」「一学期最多能选多少学分？」「绩点 1.9 还能拿学位吗？」

三个真实痛点：

| 痛点 | 传统做法 | 本系统 |
|------|---------|--------|
| 知识分散 | 学生翻 PDF / 打教务处电话 | 规章统一入库，自然语言直接问 |
| 回答不一致 | 不同老师口径不同 | 同一个知识库 + 同一套 Prompt，答案标准化 |
| 答错代价高 | 「好像可以」→ 错过选课/毕业审核 | 强制引用到「第X条」，检索不到就明确拒答并给联系方式 |

注意第三行的差异：普通客服答错最多是退款投诉，教务答错是学生错过选课、毕业审核出错。**所以「不答」比「答错」更可接受**，这决定了整条管线的设计取向。

### 1.2 技术需求推导

```
业务需求                        技术需求                          选型
─────────────────────────────────────────────────────────────────────────────
口语化提问                     语义理解 + 生成                   DeepSeek API（OpenAI 兼容）
回答必须基于真实规章           检索增强                          LangGraph 编排
「第X条」这种精确词要能命中     单一向量检索不够                  向量 + BM25 + RRF 融合
检索结果要能收窄到学生适用      元数据过滤                        doc_type / grade_years
答错代价高                    可溯源 + 宁可不答                 强制引用 + 引用校验 + 阈值拒答
首字延迟要低                  不能等整段生成完                   两段式：决策检索 → token 透传
规章是长文档                   定长切分会切断条文                条款级切分（第X条）
多人使用、权限不同             管理员/教务/学生                  三角色 RBAC
上传大 PDF 不能卡住接口        解析与向量化要异步                Celery + 同步降级
```

### 1.3 与通用文档问答的差别

| 通用 RAG | 本项目 |
|---|---|
| 检索到什么就生成什么 | 重排分数低于阈值 → 直接拒答，附教务处电话 |
| 回答末尾附「来源列表」 | 每个结论带 `[n]`，且编号必须是**本次检索到的**文档 |
| 靠模型自觉标注 | 流式过程中**增量校验**，出现越界编号立即中断 |
| 定长分块 | 条款级分块，引用精确到「第X条（第N页）」 |

---

## 二、系统架构

### 2.1 整体架构

```mermaid
graph TD
    subgraph 客户端
        A[浏览器 - Next.js 14]
    end
    subgraph 网关
        B[Nginx :80]
    end
    subgraph 应用层
        C[FastAPI :8000]
        D[Celery Worker]
    end
    subgraph 数据层
        E[(PostgreSQL)]
        F[(Redis)]
        G[(ChromaDB - 本地持久化)]
    end
    H[DeepSeek LLM API]

    A -->|HTTP / SSE| B
    B -->|/api/*| C
    B -->|/| A
    C -->|读写| E
    C -->|broker / 缓存| F
    C -->|向量检索| G
    C -->|生成| H
    D -->|异步索引| G
    D -->|读写| E
    D -->|任务队列| F
```

### 2.2 分层与依赖方向

```
api/       HTTP 层：参数校验 + 响应，不写业务逻辑
services/  业务层：切分、索引编排、会话、记忆，不依赖 HTTP 对象
models/    ORM 映射，不含业务规则
rag/       管线核心：状态图、检索、重排、生成、引用校验，可脱离 API 单测
core/      配置、数据库、安全、Redis
tasks/     Celery 任务，复用 services

允许：api → services → models → core；api → rag；tasks → services / rag
禁止：services → api；models → services；rag → api
```

这样拆的直接收益：`citation.py`、`split_into_clauses()`、`retriever.search()` 都是纯函数/纯服务，测试不需要起 HTTP、不需要 LLM Key。

---

## 三、数据流

### 3.1 知识入库（同步 / 异步两条路径）

```mermaid
sequenceDiagram
    participant T as 教务人员
    participant API as FastAPI
    participant DB as PostgreSQL
    participant W as Celery Worker
    participant R as Retriever
    participant C as ChromaDB

    T->>API: POST /admin/knowledge/upload (PDF/DOCX/MD/TXT)
    API->>API: 解析 → 清洗 → 条款级切分
    API->>DB: INSERT knowledge_docs (status=pending)
    alt ASYNC_INDEX_ENABLED 且 broker 可用
        API->>W: enqueue_index(doc_id)
        API-->>T: 200 {status: "pending"}
        W->>DB: status=indexing
        W->>R: add_documents(chunks, metadata)
        R->>C: upsert + bump index_version
        W->>DB: status=ready
    else broker 不可用 / 未开启
        API->>R: 同步索引（同一条代码路径）
        API->>DB: status=ready
        API-->>T: 200 {status: "ready"}
    end
```

状态机：`pending → indexing → ready | failed`。失败保留 `error_msg`，前端可直接点「重建索引」重试；broker 挂掉只是退化，不会让上传失败。

### 3.2 问答（两段式）

这是整个系统最关键的设计。**状态图只做「决策 + 检索」，生成阶段直接透传 LLM token**，否则流式就是假的。

```
第一段：evidence_graph.ainvoke（毫秒级）
  analyze → route ─┬─ chat   → 结束（闲聊不检索，省一次 LLM）
                   ├─ query  → 结束（个人数据，查成绩库后模板作答）
                   └─ search → retrieve → grade ─┬─ 有证据 → 结束
                                                 └─ 无证据且重试<2 → rewrite → retrieve

第二段：run_rag 流式
  无证据 → 拒答话术（含教务处联系方式）
  有证据 → generator 流式 yield token
             ├─ 每个 token 增量扫描 [n]
             │    └─ 编号越界 → 立即发 reset，前端清空气泡 → 发拒答文案
             └─ 生成结束 → verify_citations
                  ├─ 有引用 → citation 事件
                  └─ 有语料但无引用 → notice 事件（提示未标注出处）
```

### 3.3 检索链路

```
query
 ├─ 元数据收窄：doc_type 走 Chroma 原生 where；grade_years 走 Python 后置过滤
 │   （学生年级由请求参数传入，未传则不过滤）
 ├─ 向量召回：Chroma query（`top_k×2`，带元数据过滤时 `×4` 以抵消过滤损耗）
 ├─ 关键词召回：BM25，中文按单字切分，避免依赖分词器，同召回数
 ├─ RRF 融合：score = Σ 1/(k + rank_i)，k=60
 ├─ 启发式重排：unigram + bigram 重叠 + 精确匹配加分 + 原始分数 0.1 权重
 └─ 阈值过滤：score ≤ MIN_RELEVANCE(0.1) 丢弃
```

为什么不用纯向量：规章里「补考」「缓考」「重修」这类词，向量空间里挨得很近，但学生在问具体哪一条；BM25 的精确匹配正好补这个短板。反过来「挂科了怎么办」这种表达，BM25 完全命中不了。RRF 让两者互补，且不需要调权重。

### 3.4 引用校验

`citation.py` 是纯函数，不依赖 LLM：

| 函数 | 职责 |
|---|---|
| `extract_citation_indices(text)` | 抽出所有 `[n]` 编号 |
| `verify_answer(answer, docs)` | 编号是否越界；有语料时是否至少有一个引用 |
| `build_citations(answer, docs)` | 只返回答案**真正用到**的文档（而非全部检索结果） |
| `doc_label(doc)` | 生成「《学籍管理规定》第X条（第N页）」 |

越界引用的处理选择的是 **reset + 拒答**，而不是「让模型重写一遍再试」。理由是：模型凭空编了一个不存在的条款编号，说明它对上下文的理解已经不可信，重写大概率是换个编号继续编。

---

## 四、关键设计决策

### 决策 1：两段式编排 vs 单图 `ainvoke`

| 方案 | 首字延迟 | 引用校验位置 | 复杂度 |
|---|---|---|---|
| 单图跑完拿完整答案再逐字 yield | = 整段生成时间（假流式） | 生成后 | 低 |
| 状态图决策 + 流式生成 | ≈ 检索耗时 | 生成中增量校验 | 中 |

选了后者。代价是「生成」这一步不在图里，需要 API 层与 `run_rag` 约定事件协议（`token / citation / reset / notice / done`），收益是首字延迟从秒级降到百毫秒级，而且能在幻觉出现的瞬间止损。

### 决策 2：条款级切分

```python
# 先按条预切，再对超长条文二次切分
pattern = r"(?=第[一二三四五六七八九十百零〇\d]+\s*条)"
```

- 同一条被切成多个 chunk 时，共享同一个 `clause_no`，引用仍能落到「第X条」
- 表格类培养方案不做条款切分，按行拼成「课程-学分」文本块
- 页码存在 `source_meta`，PDF 引用可以带页

### 决策 3：ChromaDB vs Milvus

| 维度 | ChromaDB | Milvus |
|---|---|---|
| 部署 | 嵌入式，一个目录 | 独立服务，内存 ≥ 4GB |
| 规模 | 十万级 chunk 内够用 | 亿级 |
| 运维 | 零 | 集群运维 |

教务知识库是百到千级文档、万级 chunk，Chroma 完全够用。省下的运维精力用于打磨管线质量。迁移路径也清晰：向量调用集中在 `retriever.py` 一个文件。

### 决策 4：本地向量用 HashingVectorizer，不用 TF-IDF

TF-IDF 需要 `fit` 出词表，而本项目是「先入库、后查询」的在线场景：

- 新查询含词表外字符 → 该维度全 0，向量退化
- 重建词表 → 已入库向量与新向量不在同一特征空间
- API 与 Celery worker 各自 fit → 两边向量空间互不相通

HashingVectorizer 把字符 n-gram 直接哈希到固定 1024 维：**无词表、无状态**，同一文本在任何进程任何时刻都得到同一向量。代价是失去可解释性（无法反查特征词），对检索够用。

这条是被测试逼出来的：中文夹具上线后，所有词表外查询拿到的相似度完全一样，才定位到词表漂移。

### 决策 5：BM25 跨进程一致性

BM25 是进程内存结构，API 写完向量后，worker（或另一个 API 进程）的 BM25 仍是旧的，混合检索会静默退化成纯向量。

做法：每次写索引时在 Chroma 集合 metadata 上自增 `index_version`；查询前按 TTL（默认 5s）比对版本号，不一致就全量重建 BM25。

> 踩过的坑：Chroma 的 collection 句柄会**缓存 metadata**，别的进程 `modify` 之后旧句柄读到的还是旧值。必须 `client.get_collection()` 重新取句柄，否则版本号永远不变。

### 决策 6：三角色 RBAC，鉴权查库

```
admin   用户管理 + 资料管理
teacher 资料管理
student 问答
```

token 里的 `role` 只用于前端隐藏入口，**每次鉴权按主键查库**。这样管理员改角色后立即生效，不需要等对方重新登录；代价是每个受保护请求多一次主键查询（可接受，且为后续加缓存留了口子）。

会话写入侧也做了归属校验：`POST /chat/{session_id}` 必须先确认会话属于当前用户，否则 404 —— 教务场景的会话里会出现学号、成绩等个人信息。

### 决策 7：Celery 异步索引 + 同步降级

上传 PDF 的解析 + 向量化可能几十秒，不能占着 HTTP 连接。但「必须有 Redis 才能上传」对本地开发和小规模部署太苛刻。

所以 `enqueue_index()` 返回 False（broker 连不上）时，直接走同步路径，两条路径复用同一个 `index_document()`，行为一致，只是等待时间不同。

### 决策 8：表结构变更不引 Alembic

`core/database.py` 维护 `_ADDED_COLUMNS`，启动时对比实际表结构补列并回填默认值（SQLite / PostgreSQL 通用）。这版只做「加列」，不做重命名/删列/回滚 —— 复杂变更仍应上 Alembic，这一点写进了已知边界。

### 决策 9：个人数据走模板，不走 LLM

「我还差多少学分」和「毕业需要多少学分」都含"学分"，但前者要查这个学生的成绩单，后者要查培养方案。
把两者都丢给 RAG 会出现一个典型错误：**检索到培养方案，然后拿它回答某个人的进度**。

所以路由先分成三路，`query` 直接读 `course_records` + `credit_requirements`，用模板拼回答：

| | 政策问题（search） | 个人数据（query） |
|---|---|---|
| 数据源 | Chroma + BM25 | SQL 表 |
| 生成 | LLM 流式 | 字符串模板 |
| 引用 | 强制 `[n]`，越界即拒答 | 无引用 |
| 风险 | 幻觉条款 | 数字被改写 |
| 测试 | 需要 mock LLM | 纯函数，断言具体数字 |

代价是表达不如生成自然（"你已修 13 学分，要求 135 学分，还差 122 学分"），
换来的是零幻觉、毫秒级响应、以及「改一行模板就能改口径」的可控性。
这不是妥协，而是这类问题的正确答案本来就完全由结构化数据决定 —— 让模型参与只会引入方差。

配套的边界：**成绩只能由教务导入**，学生自助接口只读。否则「我的绩点」不可信，
整条个人数据链路的可信度就没了。学号绑定目前只保证唯一，未接统一身份认证。

### 决策 10：SSE 而非 WebSocket

问答是单向推送（服务端 → 客户端），SSE 用普通 HTTP，Nginx 只需 `proxy_buffering off`，浏览器原生支持。代价是不能从客户端主动取消，前端用 `fetch` + `AbortController` 替代 `EventSource` 解决。

---

## 五、评估

`backend/data/eval_queries.json`：10 条标注查询，覆盖学籍异动、选课规则、考试与重修、毕业与学位四类，每条带 `relevant_titles` 与 `expected_keywords`。

| 检索指标 | 回答指标 |
|---|---|
| Hit@1 / Hit@3 / Hit@5 | 关键词覆盖率 |
| MRR | 是否带引用 |
| Recall@5 / Precision@5 | 非空 / 长度合理 / 综合分 |

评估完全规则化，不调 LLM，所以可以进 CI：改切分策略或融合参数后跑一遍，看 Hit@3 有没有掉。

---

## 六、非功能需求

| 需求 | 实现 | 状态 |
|---|---|---|
| 安全 | JWT 双令牌、bcrypt、Nginx 限流（20/60 r/m）、CORS 白名单 | ✅ |
| 可靠性 | Embedding 三级降级、Celery 重试、broker 不可用降级同步 | ✅ |
| 可追责 | 强制引用 + 流式校验 + 越界 reset + 拒答话术 | ✅ |
| 可维护 | 分层 + 纯函数校验 + 类型提示（Pydantic / TS） | ✅ |
| 可观测 | `/api/health`、Docker healthcheck、索引状态字段 | 🟡 缺结构化日志 |
| 性能 | 真流式、RRF 免调参、单进程 Chroma 免网络开销 | ✅ |

---

## 七、已知边界与技术债

| 优先级 | 问题 | 影响 | 方向 |
|---|---|---|---|
| P1 | 拒答阈值 `MIN_RELEVANCE=0.1` 是硬编码 | 可能误拒/漏拒 | 用标注集扫 0.2–0.5，按「误拒率 vs 幻觉率」定 |
| P1 | 学号绑定未接统一身份认证 | 学生可自助绑定任意未被占用的学号 | 对接学校身份认证/教务系统单点登录 |
| P1 | 成绩靠 CSV/JSON 导入 | 无法实时反映新成绩 | P4：教务系统接口对接 |
| P2 | Redis 答案缓存未接线 | 重复问题重复调用 LLM | `core/redis_client.py` 已就绪，按问题+年级维度缓存 |
| P2 | 扫描件 PDF 不支持 | 需先 OCR | 有意不引入视觉模型，控制依赖 |
| P2 | BM25 全量重建 | 十万 chunk 后重建开销明显 | 换独立检索引擎或按 doc_type 分区 |
| P3 | 无结构化日志 | 线上排障靠 grep | loguru / structlog |
