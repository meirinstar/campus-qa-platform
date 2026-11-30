# 智能校园教务问答平台 — 改造方案

> 基线项目：通用 RAG 客服 Demo（FastAPI + LangGraph + ChromaDB + Next.js）
> 本文是改造前写下的方案，用于记录取舍与分期；已完成部分见 README 的路线图。
> 版本 1.0 | 2026-11-30
> 硬约束：**不引入任何新技术栈 / 新框架 / 新中间件**，只复用已有依赖与已装未用的能力

---

## 一、核心判断

### 1.1 为什么值得改

| 维度 | 电商问答 | 教务问答 |
|---|---|---|
| 知识形态 | 14 条结构化商品 JSON | 长规章 PDF / 培养方案 / 表格 |
| 答错代价 | 退款、投诉 | 错过选课、毕业审核出错 |
| 核心诉求 | 答得快 | **答得准 + 可追责 + 该拒就拒** |
| 检索难度 | 低（词面匹配即可） | 高（条文层级、时效版本、隐含条件） |

结论：教务场景把「混合检索、重排、引用、拒答、评估」从加分项变成了必需品，**同样的代码量能撑起更高的技术叙事**。

### 1.2 技术栈对照（零新增）

| 能力 | 用什么实现 | 是否新依赖 |
|---|---|---|
| 三类意图路由 | 现有 `QuestionRouter` + LangGraph 条件边 | 否 |
| 按年级/专业过滤检索 | ChromaDB 原生 `where` 元数据过滤 | 否 |
| 条款级切分 | 现有 `RecursiveCharacterTextSplitter` + 正则预处理 | 否 |
| 引用真实性校验 | 纯字符串比对（复用 `check_hallucination` 节点的位置） | 否 |
| 个人成绩/学分查询 | LangGraph 新增节点 + SQLAlchemy 查询 | 否 |
| 索引异步化 | 已装未接线的 Celery（`tasks/index_task.py`） | 否 |
| 答案缓存 | 已装未接线的 Redis（`core/redis_client.py`） | 否 |
| 三角色权限 | 现有 `users` 表加字段 | 否 |
| 评估（含拒答率） | 现有 `evaluation_service` 扩指标 | 否 |

**明确不做**（避免简历上变成"堆轮子"）：

- 不引入 PaddleOCR / 视觉模型：扫描件由管理员先转文本再上传，一期的文件格式明确写"文本型 PDF / DOCX / MD / TXT"
- 不引入 LangChain Agent / Tool Calling 框架：`data_query` 用状态图节点 + 原生 SQL，链路可控、可解释
- 不替换向量库、不拆微服务、不换前端框架

---

## 二、目标形态

### 2.1 三种意图，三条链路

```
用户提问
   │
   ├─ chat     闲聊 / 自我介绍        → 直接对话（不检索）
   ├─ search   规章、流程、政策        → 混合检索 → 重排 → 生成 → 引用校验
   └─ query    我的绩点 / 还差几学分   → 查结构化数据 → 与检索结果合并作答
```

**为什么必须加第三类**：学生真实提问里「我的」类占比极高，纯 RAG 永远答不了。这是本项目从"文档问答 Demo"升级为"教务平台"的分水岭。

### 2.2 回答必须可追责

每条形如：

```
根据《XX大学本科生学籍管理规定》第十二条，必修课考核不及格可参加一次补考……

来源：
[1] XX大学本科生学籍管理规定 · 第十二条 · 第 3 页
[2] 2025 版本科培养方案 · 计算机科学与技术 · 第 12 页
```

三个硬规则：

1. 答案里的 `[n]` 必须在本次检索到的文档范围内，否则视为幻觉，降级为拒答
2. 检索最高分低于阈值（建议 0.35，需用评估集标定）→ 不给答案，给兜底话术
3. 兜底话术必须含具体求助路径（教务处电话 / 办公地点），不能只说"不知道"

---

## 三、数据模型变更

### 3.1 `users` 表

```python
role: Mapped[str] = mapped_column(String(16), default="student")   # student|teacher|admin
student_no: Mapped[str | None] = mapped_column(String(32), unique=True, nullable=True)
grade: Mapped[str | None] = mapped_column(String(8))    # 2023 / 2024，用于培养方案版本过滤
major: Mapped[str | None] = mapped_column(String(64))   # 计算机科学与技术
```

- 保留 `is_admin` 字段做兼容，但鉴权逻辑统一走 `role`（`is_admin` 作为 `role == "admin"` 的派生值）
- 注册时允许不填学号；填写学号需要管理员审核或对接学院名单（一期用管理员批量导入）

### 3.2 `knowledge_docs` 表

```python
doc_type: Mapped[str] = mapped_column(String(32), default="regulation")
    # regulation 规章制度 | program 培养方案 | notice 通知公告 | faq 常见问题
grade_years: Mapped[str | None]  # "2023,2024,2025"，逗号分隔，None 表示全年级通用
effective_date: Mapped[str | None]  # 生效日期，用于回答时标注"依据 XX 年版本"
owner_id: Mapped[str | None]      # 教师自建知识库时归属，学生不可见
status: Mapped[str] = mapped_column(String(16), default="ready")
    # pending 解析中 | ready 可用 | failed 失败（配合 Celery）
```

### 3.3 新增 `student_courses` 表（支撑 query 意图）

```python
student_no, course_code, course_name, credit, score, gpa,
semester, course_type        # 必修|选修|通识
```

数据来源：教务系统导出的成绩 Excel/CSV，走**现有上传接口**（`TXTParser` 已支持 `.csv`），由管理员导入。**不新增解析器**。

### 3.4 向量库元数据（chunk 级）

每个 chunk 的 metadata 增加：

```python
{
  "doc_id", "title", "doc_type", "grade_years",
  "clause_no": "第十二条",      # 条款级切分产出
  "page": 3,
  "effective_date": "2025-09-01",
}
```

检索时用 Chroma 原生过滤：

```python
where = {"$and": [
    {"doc_type": {"$in": ["regulation", "program"]}},
    {"grade_years": {"$in": [user.grade, "all"]}},
]}
```

---

## 四、管线改造（核心）

### 4.1 条款级切分（零新依赖，简历亮点）

现状：`RecursiveCharacterTextSplitter` 按 `\n\n → \n → 。` 切，会把「第十二条」和它的内容切散。

改造：`knowledge_service.split_text_with_metadata()` 增加**条款感知预处理**——先用正则把长文按条文切开，再交给 splitter 处理超长条文：

```python
_CLAUSE_RE = re.compile(r'(?=第[一二三四五六七八九十百零〇\d]+条)')
```

- 每条 ≤ `chunk_size` 则整条一个 chunk，metadata 带 `clause_no`
- 超过则交给 splitter 二次切分，同一条的多个 chunk 共享 `clause_no`
- 效果：引用可以落到**条**，而不是"第 5 段"

### 4.2 检索过滤（含一处必须写清楚的取舍）

```python
retriever.search(query, top_k=10, filters={"grade_years": user.grade, "doc_type": [...]})
```

- **向量侧**：`collection.query(where=...)`，原生支持，零成本
- **BM25 侧**：`_chunks_meta` 是单一大索引，重建代价高 → 采用**后置过滤**（先算分，再按 metadata 剔除）
- 取舍：后置过滤会损失 BM25 的召回（Top-K 被过滤后可能不足 K 条），换取"不重建索引"。在知识库规模 < 1 万 chunk 时可接受，文档中明确标注这一权衡

### 4.3 意图路由扩展

`rag/router.py`：

```python
class Intent(str, Enum):
    SEARCH = "search"
    CHAT = "chat"
    QUERY = "query"      # 新增
```

信号词表整体替换为教务域：

- `QUERY`（个人数据强信号，优先级最高）：`我.*(绩点|成绩|学分|课表|排名|挂科|已修)`、`(还差|差多少).*(学分|必修)`
- `SEARCH`：`学分|绩点|重修|缓考|免修|辅修|转专业|推免|保研|实习|论文|答辩|选课|退课|补考|学籍|处分|奖学金|助学金|毕业|学位|培养方案`
- `CHAT`：保留现有问候/感谢/告别规则，`你是谁` 的回复改成教务助手人设

`query` 意图但用户未绑定学号 → 不查库，直接回"请先绑定学号"+ 绑定入口（避免空查询）。

### 4.4 LangGraph 状态图

新增 `data_query` 节点，`RAGState` 增加 `profile`、`refusal_reason`、`verified` 三个字段：

```
analyze → route ─┬─ chat        → direct_chat ────────────────┐
                 ├─ query       → data_query → retrieve(可选) ─┤
                 └─ search      → retrieve → grade ─┬─ generate ┤
                                                     └─ rewrite ─┘
                                                                 ↓
                                              verify_citations → format
```

要点：

- `query` 分支先查 SQL 拿到结构化事实（绩点、已修学分），**再**用这些事实作为检索线索补充规章依据（"你还差 6 学分 → 依据 XX 规定需修满 XX 学分"）
- `verify_citations` 替换现有 `check_hallucination`：抽取答案中的 `[\d+]`，逐个校验是否落在本次检索文档编号范围内；不通过则**重生成一次**（`max_tokens` 降半、temperature=0），仍不通过则拒答

### 4.5 真流式（当前是假流式，必须改）

现状问题：`run_rag` 先 `graph.ainvoke` 拿完整答案，再逐字符 `yield`。首字延迟 = 整段生成时间。

改造：拆成两段式

1. 检索阶段：`graph.ainvoke` 只跑到 `grade`（拿到文档 + 意图），很快
2. 生成阶段：直接 `async for token in generator.generate(...)` 透传，边生成边吐 SSE
3. 生成结束后再做 `verify_citations`，若校验失败**追加一条 `type: "notice"` 事件**提示"引用校验未通过"，前端在消息下方显示

这样既保留真流式体验，又不放弃引用校验。`citation` 事件在检索完成后立即下发，不必等生成结束。

### 4.6 缓存与异步（把已有依赖用起来）

**Redis（`core/redis_client.py` 已存在但无人调用）**

新增 `services/cache_service.py`：

- key：`qa:{sha256(normalized_question + grade + doc_version)}`，TTL 1 小时
- 只缓存 `search` 意图且校验通过的答案（拒答不缓存，避免脏数据）
- 管理端加"清空缓存"按钮（知识库更新时按 `doc_id` 前缀批量失效）

**Celery（`tasks/index_task.py` 已有 3 个任务但无调用方）**

- `POST /admin/knowledge/upload` 改为：落库 `status=pending` → `index_task.delay(doc_id)` → 立即返回 `202 + task_id`
- 前端上传后轮询 `GET /admin/knowledge/{id}` 看 `status`，pending 显示进度条，failed 显示原因
- 收益：50 页 PDF 不再阻塞请求，简历上可写"上传接口 P95 从 30s+ 降到 200ms"

---

## 五、权限模型

当前 `is_admin` 二元角色不够用，且 `POST /chat/{session_id}` **没有校验会话归属**（可向他人会话写消息）。教务场景下这是泄露学生问答记录，必须先修。

| 角色 | 知识库 | 会话 | 个人数据 |
|---|---|---|---|
| student | 读 `regulation/program/notice` | 仅自己 | 仅自己 |
| teacher | 读公开 + 读写自己 `owner_id` 的文档 | 仅自己 | 仅自己授课学生（二期） |
| admin | 全部读写 + 导入 | 全部（审计用） | 全部（需审计日志） |

落地：

- `api/dependencies.py` 增加 `require_role(*roles)` 依赖
- `chat.py` 所有写操作前调用 `assert_session_owner(db, session_id, user.id)`
- 审计：`message` 表加 `ip`、`ua` 字段（可选，一期先用日志）

---

## 六、前端改造（沿用 Next.js + Tailwind + Zustand）

| 页面 | 改动 |
|---|---|
| `/login` `/register` | 文案换教务；注册加"学号/年级/专业"选填 |
| `/chat` | 空状态示例问题换成教务场景；引用改为可点击卡片（展示文档名+条款+页码）；新增"未找到答案"兜底样式；新增 `notice` 事件提示 |
| `/admin` | 文档表单加 `doc_type / grade_years / effective_date`；上传显示解析状态；新增"成绩数据导入"标签页 |
| 新增 `/profile` | 学号、年级、专业绑定与修改（复用 settings 页结构） |

前端零新依赖：引用卡片用现有 Tailwind，状态轮询用现有 `api.ts` 封装。

---

## 七、分期计划

| 阶段 | 内容 | 验收标准 |
|---|---|---|
| **P0 换血**（1–2 天） | 文案、人设、信号词表、示例数据、README | 全站无"商品/电商/小智"，`pytest` 仍全绿 |
| **P1 可追责问答**（3–5 天） | 条款级切分、metadata、强制引用、`verify_citations`、拒答阈值、真流式、评估集 30 条 | 评估集上 `Hit@3 ≥ 0.85`、`引用准确率 ≥ 0.9`、`拒答准确率 ≥ 0.85`；首字延迟 < 1.5s |
| **P2 平台化**（4–6 天） | RBAC、会话归属校验、Celery 异步索引、Redis 缓存 | 越权写入返回 403；上传接口 P95 < 300ms；缓存命中率可观测 |
| **P3 个人数据**（3–5 天） | 学号绑定、`student_courses` 导入、`data_query` 节点、混合作答 | "我还差几学分"能给出学分缺口 + 规章依据 |
| **P4 打磨**（2–3 天） | 管理后台字段、评估报告页、演示数据、README/架构文档重写 | 可在 5 分钟内完成一次完整演示 |

依赖关系：P1 是核心，P2 可与 P1 并行，P3 依赖 P2 的学号字段。

---

## 八、简历与面试话术

### 8.1 项目描述（三行版）

> 基于 RAG 的校园教务问答平台，面向培养方案、学籍管理、选课流程等长文档场景。设计条款级分块与元数据过滤的混合检索（向量 + BM25 + RRF），配合引用真实性校验与阈值拒答机制，将答案可追溯率提升至 XX%；通过 LangGraph 三路意图编排支持「我的绩点/学分」类结构化查询。

### 8.2 可量化的技术点（待实测后填数）

1. **条款级分块 + 元数据过滤**：相比定长分块，`Hit@3` 从 X 提升到 Y；引用粒度从"段落"精确到"条文"
2. **引用校验与拒答**：答案中引用编号 100% 可回溯到检索文档；知识库外问题拒答准确率 X%
3. **三路意图编排**：规则引擎覆盖 90% 请求零 LLM 成本，模糊请求 LLM 兜底；query 意图使"我的"类问题从不可答变为可答
4. **异步索引**：Celery 解耦文档解析，上传接口 P95 从 30s+ 降至 300ms 内
5. **缓存**：相同问题（含年级维度）命中缓存直接返回，降低 LLM 调用 X%

### 8.3 面试必被追问的三个点（提前准备）

| 问题 | 回答要点 |
|---|---|
| 为什么不用 Agent / Function Calling？ | 教务问答的决策空间只有三路，规则 + 单个 LLM 分类足够；引入 Agent 框架会增加不可控性和延迟。用状态图节点表达，链路可观测、可单测 |
| 拒答阈值怎么定的？ | 用 30 条标注集扫阈值 0.2–0.5，取 `拒答准确率` 与 `误拒率` 的平衡点；不是拍脑袋的 0.1 |
| BM25 后置过滤损失召回怎么办？ | 承认取舍：知识库万级 chunk 以下可接受；若规模上来，方案是给 BM25 加 metadata 分区索引，或改用 ES。当前选择是为了避免每次上传重建全量索引 |

### 8.4 已知边界（主动说出来，比被问出来好）

- 扫描件 PDF 不支持，需先转文本（OCR 未纳入本期，避免引入视觉模型依赖）
- 个人成绩依赖学校导出数据，未做教务系统实时对接
- BM25 索引在进程内存，重启后需重新加载（P2 阶段改为启动时从 DB 重建）

---

## 九、风险清单

| 风险 | 影响 | 应对 |
|---|---|---|
| 拿不到真实教务文件 | 演示无数据 | 用公开的《普通高等学校学生管理规定》+ 自建培养方案样例，标注为示意数据 |
| 扫描件占比高 | 导入大量失败 | 上传前前端提示"请上传文本型 PDF"；失败时给出明确原因 |
| 学生个人信息合规 | 不能公网上线 | 演示态用虚构学号；文档中说明"生产需私有化部署 + 数据脱敏" |
| 条款切分对表格失效 | 培养方案表格错乱 | 表格走 `python-docx` 的 `table` 提取（已实现），按行拼成"课程-学分"文本块，不参与条款切分 |
| 改造范围失控 | 做不完 | 严格按 P0→P4 交付，每阶段可独立演示，P3 可裁剪 |

---

## 十、第一阶段立即要做的 6 件事

1. 替换 `generator.py` 的 `SYSTEM_PROMPT`：教务助手人设 + **要求标注引用编号** + 拒答话术
2. 替换 `router.py` 的 `_SEARCH_SIGNALS`，新增 `Intent.QUERY` 与正则
3. `knowledge.py` 模型加 `doc_type / grade_years / effective_date / status`，同步迁移
4. `knowledge_service.py` 加条款感知切分 + metadata 透传
5. `graph.py` 把 `check_hallucination` 换成 `verify_citations`，`run_rag` 改真流式
6. `data/` 放 3 份样例教务规章 + 1 份培养方案，`backend/data/eval_queries.json` 放标注集
