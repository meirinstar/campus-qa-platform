#!/bin/bash
# 启动后端服务
cd "$(dirname "$0")/backend"
echo "启动 FastAPI 后端 (http://localhost:8000)..."
echo "API 文档: http://localhost:8000/docs"
python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
