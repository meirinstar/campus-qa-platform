#!/bin/bash
# 启动后端服务
# 若默认的 python 不是装了依赖的那个解释器，用 PYTHON 指定：
#   Git Bash  : PYTHON=/d/python/python.exe bash start_backend.sh
#   PowerShell: $env:PYTHON='D:\python\python.exe'; bash start_backend.sh
cd "$(dirname "$0")/backend" || exit 1

PY="${PYTHON:-python}"
PY_ABS="$(command -v "$PY" 2>/dev/null || echo "$PY")"

# Windows 的 Git Bash 里 python3 常指向别的解释器（甚至连 uvicorn 都没有），
# 启动前先探一下，免得抛一堆看不懂的 ModuleNotFoundError
if ! "$PY" -c "import uvicorn, fastapi" >/dev/null 2>&1; then
  echo "✗ 当前解释器 $PY_ABS 没有安装项目依赖。" >&2
  echo "  先装依赖：cd backend && $PY_ABS -m pip install -r requirements.txt" >&2
  echo "  或用 PYTHON 指定解释器（注意不要写成 PYTHON=xxx bash ... 直接粘到 PowerShell 里）：" >&2
  echo "    Git Bash  : PYTHON=/d/python/python.exe bash start_backend.sh" >&2
  echo "    PowerShell: \$env:PYTHON='D:\\python\\python.exe'; bash start_backend.sh" >&2
  exit 1
fi

echo "启动 FastAPI 后端 (http://localhost:8000)，解释器：$PY_ABS"
echo "API 文档: http://localhost:8000/docs"
exec "$PY" -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
