# 生产部署指南 — 智能校园教务问答平台

> ⚠️ 本文档面向运维人员。部署前请完整阅读。

---

## 一、上线前安全检查清单

部署到生产环境前，逐项确认：

### 1.1 密钥与凭证

| 检查项 | 说明 | 如何操作 |
|--------|------|---------|
| 🔴 `SECRET_KEY` | JWT 签名密钥，绝不能使用默认值 | `openssl rand -hex 32` 生成随机密钥 |
| 🔴 `ADMIN_PASSWORD` | 默认管理员密码 | 改为强密码（12 位以上，含大小写字母+数字+符号） |
| 🔴 `LLM_API_KEY` | LLM API 密钥 | 确认是生产环境 API Key，非开发/测试 Key |
| 🟡 `POSTGRES_PASSWORD` | 数据库密码 | 改为强密码 |

### 1.2 服务配置

| 检查项 | 说明 | 默认值 | 生产建议 |
|--------|------|--------|---------|
| `DATABASE_URL` | 数据库连接 | SQLite | 必须切换为 PostgreSQL |
| `CHROMA_HOST` | 向量库地址 | localhost | 使用 Docker 服务名 `chromadb` |
| `LLM_MODEL` | LLM 模型 | qwen4-max | 确认生产环境地域的 Key 与模型权限、配额充足 |
| `DEBUG` | 调试模式 | false | 保持 false |

### 1.3 网络安全

| 检查项 | 说明 |
|--------|------|
| 🔴 CORS 白名单 | `app/main.py` 中的 `allow_origins` 改为生产域名 |
| 🔴 Nginx 限流 | 确认 `limit_req_zone` 的速率适合预期用户量 |
| 🟡 防火墙 | 仅开放 80/443 端口，5432/6379/8000 不应公网可达 |
| 🟡 HTTPS | 生产环境必须配置 SSL 证书 |

---

## 二、环境变量完整清单

```bash
# ===== 必填 =====
LLM_API_KEY=sk-your-dashscope-api-key        # 阿里云百炼 API Key（地域须与 Base URL 一致）
SECRET_KEY=openssl-rand-hex-32-output        # JWT 签名密钥（生产必须换）

# ===== 数据库 =====
DATABASE_URL=postgresql+asyncpg://rag_user:STRONG_PASSWORD@postgres:5432/campus_qa
POSTGRES_USER=rag_user
POSTGRES_PASSWORD=STRONG_PASSWORD            # 生产必须修改
POSTGRES_DB=campus_qa

# ===== LLM =====
LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1   # 百炼兼容接口
LLM_MODEL=qwen4-max
LLM_THINKING=off                             # 关思考：思考 token 与回答共享输出预算

# ===== Embedding（可选）=====
# 留空使用本地字符 n-gram 哈希向量（零成本，精度略低）
# 填写则使用远程 API（精度高，有成本）
EMBEDDING_API_KEY=
EMBEDDING_BASE_URL=

# ===== Redis =====
REDIS_URL=redis://redis:6379/0

# ===== 认证 =====
ACCESS_TOKEN_EXPIRE_MINUTES=30               # Access Token 过期时间
REFRESH_TOKEN_EXPIRE_DAYS=7                  # Refresh Token 过期时间
ADMIN_USERNAME=admin
ADMIN_PASSWORD=STRONG_ADMIN_PASSWORD         # 生产必须修改

# ===== 应用 =====
APP_NAME=智能校园教务问答平台
DEBUG=false

# ===== RAG 参数 =====
CHUNK_SIZE=500                               # 文本分块大小
CHUNK_OVERLAP=50                             # 分块重叠
RETRIEVAL_TOP_K=5                            # 检索返回数量
```

---

## 三、Docker Compose 生产配置

### 3.1 基础部署

```bash
# 1. 创建 .env 文件（参考上面的清单）
cp .env.example .env
vim .env  # 修改所有 STRONG_PASSWORD 和 SECRET_KEY

# 2. 构建并启动
docker-compose up -d

# 3. 验证
curl http://localhost:80/api/health
# → {"status":"ok","app":"智能校园教务问答平台"}

# 4. 导入初始知识库
curl -X POST http://localhost:80/api/v1/admin/knowledge/import \
  -H "Authorization: Bearer $(获取管理员 token)" \
  -F "file=@data/sample_regulations.json"
```

### 3.2 生产优化配置

创建 `docker-compose.prod.yml` 覆盖文件：

```yaml
version: '3.8'

services:
  backend:
    restart: always
    deploy:
      resources:
        limits:
          cpus: '2'
          memory: 2G
        reservations:
          cpus: '1'
          memory: 512M
    # 生产环境不要用 --reload
    command: uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4
    environment:
      DEBUG: "false"

  celery-worker:
    restart: always
    deploy:
      resources:
        limits:
          cpus: '2'
          memory: 2G
    # 生产环境增加并发
    command: celery -A tasks.celery_app worker --loglevel=warning --concurrency=4

  frontend:
    restart: always

  nginx:
    restart: always
    # 添加 SSL 证书卷
    volumes:
      - ./nginx/nginx.conf:/etc/nginx/nginx.conf:ro
      - ./nginx/ssl:/etc/nginx/ssl:ro  # SSL 证书目录

  postgres:
    restart: always
    deploy:
      resources:
        limits:
          memory: 1G

  redis:
    restart: always
    command: redis-server --appendonly yes --maxmemory 256mb --maxmemory-policy allkeys-lru

  chromadb:
    restart: always
    deploy:
      resources:
        limits:
          memory: 2G
```

### 3.3 各服务资源配置说明

| 服务 | CPU | 内存 | 原因 |
|------|-----|------|------|
| backend | 1-2 核 | 512M-2G | uvicorn 单进程约 200MB，4 workers × 200MB + overhead |
| celery-worker | 1-2 核 | 512M-2G | Embedding 计算（HashingVectorizer/sklearn）消耗 CPU |
| chromadb | 1 核 | 512M-2G | 向量检索是内存密集型，索引越大内存需求越高 |
| postgres | 0.5-1 核 | 256M-1G | 知识库规模小（千级文档），不需要大内存 |
| redis | 0.25 核 | 64M-256M | 仅缓存 + Celery broker，开启 AOF 持久化 |
| frontend | 0.5 核 | 256M-512M | Next.js standalone 模式，内存占用低 |
| nginx | 0.25 核 | 64M-128M | 反向代理 + 限流，资源需求极低 |

---

## 四、HTTPS 配置（Nginx + Let's Encrypt）

### 4.1 获取证书

```bash
# 安装 certbot
apt install certbot python3-certbot-nginx

# 获取证书
certbot certonly --standalone -d your-domain.com
```

### 4.2 Nginx SSL 配置

追加到 `nginx/nginx.conf` 的 server 块之前：

```nginx
# HTTP → HTTPS 重定向
server {
    listen 80;
    server_name your-domain.com;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl http2;
    server_name your-domain.com;

    ssl_certificate     /etc/nginx/ssl/fullchain.pem;
    ssl_certificate_key /etc/nginx/ssl/privkey.pem;
    ssl_protocols       TLSv1.2 TLSv1.3;
    ssl_ciphers         HIGH:!aNULL:!MD5;
    ssl_prefer_server_ciphers on;
    ssl_session_cache   shared:SSL:10m;
    ssl_session_timeout 10m;

    # 安全头
    add_header Strict-Transport-Security "max-age=63072000" always;
    add_header X-Content-Type-Options nosniff;
    add_header X-Frame-Options DENY;

    # ... 其余 location 配置保持不变
}
```

---

## 五、数据备份策略

### 5.1 PostgreSQL

```bash
# 每日备份脚本
#!/bin/bash
BACKUP_DIR="/backups/postgres"
mkdir -p $BACKUP_DIR
docker exec rag-postgres pg_dump -U rag_user campus_qa \
  > "$BACKUP_DIR/campus_qa_$(date +%Y%m%d).sql"

# 保留最近 7 天的备份
find $BACKUP_DIR -name "*.sql" -mtime +7 -delete
```

### 5.2 ChromaDB

```bash
# ChromaDB 数据目录在 Docker volume 中
# 备份 volume 数据
docker run --rm -v campus-qa_chromadb_data:/data -v /backups:/backup \
  alpine tar czf /backup/chromadb_$(date +%Y%m%d).tar.gz -C /data .
```

### 5.3 定时任务（crontab）

```bash
# 每天凌晨 3 点备份
0 3 * * * /opt/campus-qa/scripts/backup.sh >> /var/log/rag-backup.log 2>&1
```

---

## 六、监控与告警

### 6.1 健康检查端点

```bash
# 应用健康检查
curl http://localhost:80/api/health

# Docker 内置健康检查
docker ps --filter "health=unhealthy"
```

### 6.2 推荐监控指标

| 指标 | 采集方式 | 告警阈值 |
|------|---------|---------|
| API 响应时间 | Nginx access log + `$request_time` | P95 > 3s |
| API 错误率 | Nginx access log + status >= 500 | > 5% |
| 磁盘使用率 | `df -h` | > 80% |
| 内存使用率 | `docker stats` | > 90% |
| LLM API 延迟 | 应用日志 | > 10s 超时 |
| ChromaDB 集合大小 | ChromaDB API | 增长异常告警 |

### 6.3 日志配置

```bash
# Docker Compose 日志轮转（添加到各服务）
logging:
  driver: "json-file"
  options:
    max-size: "50m"
    max-file: "5"
```

---

## 七、性能调优

### 7.1 Uvicorn Workers

```
workers = (2 × CPU 核心数) + 1

4 核服务器 → 9 workers
但考虑到 LLM API 调用是 IO 密集型，可以更少：
建议: 4-8 workers
```

### 7.2 数据库连接池

`backend/app/core/database.py` 中的默认值：

```python
pool_size=20       # 每 worker 的连接数
max_overflow=40    # 溢出连接数
```

生产建议：`pool_size=10, max_overflow=20`（避免连接数过多）

### 7.3 ChromaDB 性能

- 使用 `cosine` 距离（已配置）：`metadata={"hnsw:space": "cosine"}`
- 定期清理孤立向量（调用 `/admin/knowledge/{id}` DELETE 时自动清理）
- 如果文档量 > 10万，考虑迁移到 Milvus

### 7.4 Celery Worker

```bash
# 根据 CPU 核心数调整
celery -A tasks.celery_app worker --concurrency=4  # 4 核服务器
# 索引任务是 CPU 密集型（向量化），并发数不应超过 CPU 核心数
```

---

## 八、常见问题排查

### 问题 1：启动后无法登录

```bash
# 检查管理员是否自动创建
docker logs rag-backend | grep "admin"

# 手动验证
curl -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"你的密码"}'
```

### 问题 2：知识库问答返回"暂未找到相关信息"

```bash
# 检查知识库是否有数据
curl http://localhost:8000/api/v1/admin/knowledge \
  -H "Authorization: Bearer $TOKEN"

# 检查 ChromaDB 是否正常
curl http://localhost:8001/api/v1/heartbeat
```

### 问题 3：SSE 流式返回被缓冲

```bash
# 确认 Nginx 配置中包含
proxy_buffering off;
proxy_cache off;

# 确认没有其他反向代理（CDN、API Gateway）缓冲 SSE
```

### 问题 4：内存持续增长

```bash
# 检查是否有未关闭的数据库连接
docker stats rag-backend

# 查看 ChromaDB 内存使用
docker stats rag-chromadb

# 重启可疑服务
docker-compose restart backend
```

---

## 九、扩展规划

### 9.1 水平扩展

当前架构的单点瓶颈：

| 组件 | 可扩展性 | 扩展方案 |
|------|---------|---------|
| FastAPI | ✅ 无状态 | 增加实例 + 负载均衡 |
| Celery Worker | ✅ 无状态 | 增加 Worker 数量 |
| PostgreSQL | 🟡 读写分离 | 主从复制 + PgBouncer |
| Redis | ✅ | Redis Sentinel / Cluster |
| ChromaDB | 🔴 单实例 | 迁移到 Milvus 分布式集群 |
| Nginx | ✅ | 前置 LVS/HAProxy |

### 9.2 知识库规模与向量库选择

```
知识库规模          推荐方案
──────────────────────────────
< 1万文档          ChromaDB（当前方案）
1万 - 10万文档     ChromaDB + 增加内存
10万 - 100万文档   Milvus 独立集群
> 100万文档        Milvus 分布式 + 分区索引
```
