#!/bin/bash
# 启动前端服务
cd "$(dirname "$0")/frontend"
echo "启动 Next.js 前端 (http://localhost:3000)..."
npm run dev
