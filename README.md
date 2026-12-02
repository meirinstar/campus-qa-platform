# 智能校园教务问答平台

![banner](docs/banner.svg)

> 基于 RAG 的教务政策问答系统：把规章、培养方案变成可对话的知识库，**答案必须能落到具体条款**。

面向高校教务场景（学籍管理、选课考试、培养方案、毕业学位），解决三个问题：
学生问得口语化、文件写得法条化、答错了代价高。

## 与通用 RAG 问答的区别

| 通用文档问答 | 本项目 |
|---|---|
| 检索到就生成 | 检索不到就**拒答**，并给出教务处联系方式 |
| 回答带"来源列表" | 每个结论强制标注 `[n]`，且编号必须是本次检索到的文档 |
| 引用靠模型自觉 | **流式过程中校验**，出现不存在的编号立即中断并降级 |
| 定长分块 | **条款级分块**，引用精确到「第X条（第N页）」 |

## 技术栈

| 层级 | 技术 |
|---|---|
| 前端 | Next.js 14 + React 18 + TypeScript + Tailwind CSS + Zustand |
| 后端 | FastAPI + SQLAlchemy Async + LangGraph + Pydantic |
| 检索 | ChromaDB（向量）+ BM25（关键词）+ RRF 融合 + 启发式重排 |
| LLM | 阿里云百炼 Qwen4-Max（OpenAI 兼容协议，可替换） |
| 数据库 | PostgreSQL（生产）/ SQLite（开发） |
| 部署 | Docker Compose + Nginx（限流 + SSE 免缓冲） |

## 核心特性

| 特性 | 说明 |
|---|---|
| **条款级分块** | 先按「第X条」切成语义单元，超长条文再二次切分，metadata 带 `clause_no` / `page` |
| **强制引用** | Prompt 要求每个结论带 `[n]`，参考资料以「《文档》条款（页码）」标注，模型可直接复用 |
| **引用校验** | 纯函数 `verify_answer`：越界编号视为幻觉，无语料时要求引用；不通过则 strict 重写一次，仍失败则拒答 |
| **阈值拒答** | 重排分数低于阈值的文档不进入生成，无证据时明确告知并给出求助渠道 |
| **真流式** | 状态图只负责「决策 + 检索」，生成阶段直接透传 LLM token，首字延迟不等于整段生成时间 |
| **流式引用校验** | 生成过程中增量扫描 `[n]`，出现非法编号立即 `reset` 中断，前端清空气泡后显示拒答文案 |
| **意图路由** | 规则引擎（教务强信号词）+ LLM 兜底，闲聊不触发检索，节省调用成本 |
| **Token 感知记忆** | 按 token 预算回填历史，被丢弃的早期对话做规则化摘要（保留课程/专业/年级实体） |
| **会话归属校验** | 所有写操作校验会话归属，防止向他人会话写入（教务场景涉及个人信息） |
| **三角色 RBAC** | 管理员（用户+资料）/ 教务人员（资料）/ 学生（问答），鉴权以数据库为准，改角色无需重新登录 |
| **异步索引** | 上传立即返回 `status=pending`，Celery worker 后台索引；broker 不可用时自动退回同步，不会因基础设施缺失导致上传失败 |
| **索引一致性** | BM25 是内存结构，用向量库 metadata 存版本号，跨进程/重启后自动重建，避免混合检索静默退化为纯向量检索 |
| **元数据过滤** | 资料按 `doc_type`（规章/培养方案/通知/FAQ）与 `grade_years`（适用年级）打标，检索时按学生年级收窄范围 |
| **个人数据查询** | 「我还差多少学分」走 `data_query` 意图：查成绩库 + 模板表达，**不经过 LLM**，数字不会被改写 |

## 问答管线

```
学生提问
  ↓
[状态图] analyze → route ─┬─ chat        → 直接对话（不检索）
                          ├─ query       → 查成绩库 → 模板回答（不经 LLM）
                          └─ search      → 混合检索 → 重排 → 低分过滤
                                              ↓
                                    证据就绪（filtered_docs）
  ↓
[生成阶段] 以「《文档》第X条（第N页）」为参考资料，透传 LLM token
  ↓
[增量校验] 每出现一个 [n] 就检查是否越界 → 越界立即 reset + 拒答
  ↓
[整段复核] 有语料却无引用 → 追加"未标注出处"提示；有引用则下发 citation 事件
```

SSE 事件类型：

| 事件 | 含义 |
|---|---|
| `token` | 正文增量 |
| `citation` | 答案真正引用过的来源（含条款号、页码） |
| `reset` | 丢弃已输出正文，前端需清空当前气泡 |
| `notice` | 提示信息（未标注出处 / 生成失败 / 未命中），不替换正文 |
| `done` | 本轮结束，回答已入库 |

## 快速开始

### 前置要求

- Python 3.11+ / Node.js 20+
- 一个阿里云百炼（DashScope）API Key，默认模型 `qwen4-max`

### 本地开发

```bash
# 1. 配置环境变量（.env 不进仓库，需自己从模板复制）
cp .env.example .env
# 编辑 .env：填入百炼 LLM_API_KEY；按需改 CAMPUS_NAME / CONTACT_PHONE

# 2. 后端（Python 3.11+；Windows 没有 python3 命令，一律用 python）
cd backend
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

# 3. 前端（另开一个终端，后端别关）
cd frontend
npm install       # 仅首次
npm run dev
```

访问 `http://localhost:3000`，默认管理员账号为 `admin`，密码请在 `.env` 中通过 `ADMIN_PASSWORD` 自行设置（首次启动时创建）。

> **一键脚本**：`bash start_backend.sh` / `bash start_frontend.sh`。依赖若装在非默认解释器
> （例如 `D:\python\python.exe`），要用 `PYTHON` 指定，**两套终端写法不同**：
>
> ```bash
> # Git Bash
> PYTHON=/d/python/python.exe bash start_backend.sh
> ```
>
> ```powershell
> # PowerShell（直接粘 `PYTHON=... bash ...` 会报 CommandNotFoundException）
> $env:PYTHON = "D:\python\python.exe"; bash start_backend.sh
> ```
>
> 脚本启动前会先探依赖，缺了直接给出安装命令，而不是甩一堆 `ModuleNotFoundError`。
>
> **改了 `.env` 必须重启进程**：`--reload` 只监听 `.py`，不会重读 `.env`，否则会出现
> 「Key 明明填了却仍答不上来」。
>
> **登录不进去**：密码是哈希存储、查不回来，直接重置
> `python scripts/reset_admin_password.py --username admin --password 新密码 --role admin`
>
> **数据已就绪**：仓库自带 `backend/campus_qa.db` 与 `chroma_data/`（5 份文档 / 130 chunks），
> 启动即可提问，不必重新导入；要换成自己的资料再走下面的导入流程。

### 导入示例教务资料

示例数据包含三份带条款编号的规章（学籍管理、选课管理、毕业与学位）和一份 2023 级培养方案。
每份都带 `doc_type` 与 `grade_years`，导入后即可验证「按类型/年级收窄检索范围」。

```bash
# 登录拿 token
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"你的密码"}' \
  | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")

# 批量导入
curl -X POST http://localhost:8000/api/v1/admin/knowledge/import \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@data/sample_regulations.json"
```

然后可以问：「重修怎么报名」「一学期最多能选多少学分」「转专业需要什么条件」。

### 绑定学号并导入成绩（个人数据查询）

「我还差多少学分」这类问题答不了检索，需要结构化数据。先绑定学籍，再由教务导入成绩：

```bash
# 1. 学生本人绑定（也可由教务代绑定）；user_id 从 /api/v1/auth/me 取
curl -X PUT http://localhost:8000/api/v1/students/me/profile \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"student_no":"2024010101","major":"计算机科学与技术","grade_year":"2024"}'

# 2. 教务导入成绩（CSV / JSON，示例见 data/sample_courses.csv）
curl -X POST http://localhost:8000/api/v1/admin/students/<user_id>/courses/import \
  -H "Authorization: Bearer $TOKEN" -F "file=@data/sample_courses.csv"

# 3. 导入培养方案的学分要求（按 专业+年级+模块）
curl -X POST http://localhost:8000/api/v1/admin/credit-requirements/import \
  -H "Authorization: Bearer $TOKEN" -F "file=@data/sample_credit_requirements.json"
```

之后问「我还差多少学分」「我高数考了多少分」，回答来自成绩库、不带条款引用。
前端「我的学业」页可查看绑定状态、模块学分进度与成绩单。

### Docker Compose

```bash
docker-compose up -d      # postgres / redis / chromadb / backend / celery / frontend / nginx
```

compose 里已打开 `ASYNC_INDEX_ENABLED=true`，上传后由 `celery-worker` 建索引；
API 与 worker 通过 `knowledge_vectors` 卷共享同一个向量目录（否则 worker 写入的向量 API 读不到）。

### 开启异步索引（本地）

```bash
# 终端 1：API
ASYNC_INDEX_ENABLED=true uvicorn app.main:app --port 8000

# 终端 2：worker（需本机 Redis）
cd backend && celery -A tasks.celery_app worker --loglevel=info --concurrency=2
```

上传接口会立即返回 `status=pending`，作品列表里可看到「待索引 → 索引中 → 已索引」，
失败则显示「索引失败」与原因，可点重建索引重试。

## API 概览

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/auth/register` | 注册（默认学生角色） |
| POST | `/api/v1/auth/login` | 登录（返回 access + refresh） |
| POST | `/api/v1/auth/refresh` | 刷新 Token |
| GET | `/api/v1/auth/me` | 当前用户与角色 |
| POST | `/api/v1/sessions` | 创建会话 |
| GET | `/api/v1/sessions` | 会话列表 |
| GET | `/api/v1/sessions/{id}/messages` | 历史消息 |
| POST | `/api/v1/chat/{session_id}` | 提问（SSE 流式，可带 `doc_type` / `grade` 过滤） |
| GET | `/api/v1/admin/knowledge` | 资料列表（管理员/教务人员） |
| POST | `/api/v1/admin/knowledge` | 手动录入（管理员/教务人员） |
| POST | `/api/v1/admin/knowledge/import` | JSON 批量导入（管理员/教务人员） |
| POST | `/api/v1/admin/knowledge/upload` | 上传 PDF/DOCX/MD/TXT（管理员/教务人员） |
| POST | `/api/v1/admin/knowledge/{id}/reindex` | 重建索引 / 失败重试（管理员/教务人员） |
| GET | `/api/v1/admin/users` | 用户列表（仅管理员） |
| PATCH | `/api/v1/admin/users/{id}/role` | 修改角色（仅管理员，不能改自己） |
| GET/PUT | `/api/v1/students/me/profile` | 我的学籍绑定状态 / 绑定学号 |
| GET | `/api/v1/students/me/courses` | 我的成绩单 |
| GET | `/api/v1/students/me/credits` | 我的学分与绩点汇总 |
| PUT | `/api/v1/admin/students/{id}/profile` | 代学生绑定学籍（管理员/教务人员） |
| POST | `/api/v1/admin/students/{id}/courses/import` | 导入成绩 CSV/JSON（管理员/教务人员） |
| GET | `/api/v1/admin/students/{id}/summary` | 查看某学生学分汇总（管理员/教务人员） |
| DELETE | `/api/v1/admin/students/{id}/courses` | 清空成绩（管理员/教务人员） |
| POST | `/api/v1/admin/credit-requirements/import` | 导入学分要求（管理员/教务人员） |

完整文档：`docs/api.md`；改造方案：`docs/campus-qa-plan.md`。

## 测试

```bash
cd backend && pytest
```

当前 **380 个用例**，覆盖认证与 RBAC、会话、知识库、条款切分（条款级 + 章节级）、引用校验、文档解析、Embedding、重排、意图路由（含 data_query 分流）、记忆、评估、安全、索引一致性（冷启动 / 跨进程刷新 / 老库迁移）、Celery 索引状态机，以及学业数据（绑定 / 成绩导入 / 学分绩点统计）。测试使用独立 SQLite 文件，可反复运行。

## 配置项

| 环境变量 | 说明 | 默认值 |
|---|---|---|
| `LLM_API_KEY` | 百炼 API Key（每地域独立） | 必填 |
| `LLM_BASE_URL` | 兼容接口地址 | `https://dashscope.aliyuncs.com/compatible-mode/v1` |
| `LLM_MODEL` | 模型名 | `qwen4-max` |
| `LLM_THINKING` | 思考模式 `off`/`low`/`high`/`xhigh`/`auto` | `off` |
| `EMBEDDING_API_KEY` | 留空则用本地字符 n-gram 哈希向量 | 空 |
| `CAMPUS_NAME` | 学校名称（拒答话术） | `示范大学` |
| `CONTACT_PHONE` | 教务处电话（拒答话术） | 占位值 |
| `DATABASE_URL` | 数据库 | SQLite |
| `SECRET_KEY` | JWT 签名密钥 | 必改 |
| `ASYNC_INDEX_ENABLED` | 上传走 Celery 后台索引 | `false` |
| `INDEX_VERSION_TTL` | BM25 版本检查间隔（秒） | `5` |
| `CHROMA_PERSIST_PATH` | 向量库持久化目录（Docker 下 API 与 worker 需共享） | `./chroma_data` |

> **关于 `LLM_THINKING`（Qwen4-Max 必看）**
> `qwen4-max` 属混合思考模型，默认开启深度思考（`reasoning_effort=high`），且从 Qwen4 起
> **思考 token 与最终回答共享 `max_tokens` 预算**。本项目单次只给 2000 token、靠 Prompt 约束
> `[n]` 引用格式，开着思考会被思维链吃光预算，表现为「答案被截断或为空」。
> 因此代码默认通过 `extra_body={"enable_thinking": false}` 关闭思考；需要更强推理时改成
> `low`/`high`/`xhigh`，同时把 `generator.py` 里的 `max_tokens` 提到 8192 以上。
>
> 另外两点：百炼的 **API Key 与 Base URL 必须同地域**（跨地域调用直接 401）；
> 官方推荐的业务空间专属域名形如 `https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1`，
> 公共域名 `dashscope.aliyuncs.com` 仍可用。**Token Plan 套餐的 Base URL 官方禁止用于后端服务**，不要填。

## 已知边界

- **学号绑定未对接统一身份认证**：演示环境学生可自助绑定，只保证「学号唯一」；生产应由学校身份认证校验学号归属
- **成绩靠导入**：不直连教务系统，由教务导出 CSV/JSON 后上传；导入按「学期 + 课程名」覆盖，可反复执行
- **绩点是通用 4.0 分段**：各校分段不同，需按本校规则替换 `student_service._GRADE_POINT_TABLE`
- **不支持扫描件 PDF**：PyPDF2 只能提取文本层，扫描件需先 OCR 再上传（未引入视觉模型，避免增加依赖）
- **BM25 仍是内存索引**：通过版本号 + 全量重建保证一致性，规模到十万级 chunk 时重建开销会变明显，届时应换独立检索引擎
- **异步索引需要 Redis**：`ASYNC_INDEX_ENABLED=true` 时若 broker 不可用，会记一条 warning 并退回同步索引
- **表结构变更用手写迁移表**：`core/database.py` 的 `_ADDED_COLUMNS` 只在启动时补列，不做回滚/复杂变更，生产应换 Alembic
- 示例文档为虚构内容，仅用于演示

## 路线图

| 阶段 | 状态 |
|---|---|
| P1 可追责问答内核（条款切分 / 引用校验 / 拒答 / 真流式） | 已完成 |
| P2 平台化（RBAC 三角色 / Celery 异步索引 / 索引一致性 / 元数据过滤） | 已完成 |
| P3 个人数据（学号绑定 / 成绩导入 / `data_query` 意图） | 已完成 |
| P2+ Redis 答案缓存（相同问题的检索结果缓存） | 待做 |
| P4 对接教务系统实时数据（替代 CSV 导入） | 待做 |

## 许可证

MIT
