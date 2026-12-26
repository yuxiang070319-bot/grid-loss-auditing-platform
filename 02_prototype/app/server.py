# -*- coding: utf-8 -*-
"""
低压台区线损双侧对称计量与边界感知审计平台 —— 启动入口 (V2 企业级高并发架构)

运行方式：
    python 02_prototype/app/server.py
默认监听：http://127.0.0.1:5058
默认初始演示管理员账号：admin / GridLoss@2026（可通过环境变量 GRIDLOSS_ADMIN_USER / GRIDLOSS_ADMIN_PASS 覆盖）
并发调优环境变量：
    GRIDLOSS_THREADS=16                 # Waitress 生产工作线程数
    GRIDLOSS_RATE_LIMIT_ENABLED=1       # 分层令牌桶限流开关（1/0）
    GRIDLOSS_RATE_LIMIT_SCALE=1.0       # 限流倍率
    GRIDLOSS_MAX_HEAVY_INFLIGHT=16      # 重计算（上传/AI）最大并发槽位
"""

import os
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
PROTO_DIR = APP_DIR.parent
if str(PROTO_DIR) not in sys.path:
    sys.path.insert(0, str(PROTO_DIR))

from backend import create_app

app = create_app()

def _env_int(name: str, default: int, min_val: int = 1) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(min_val, int(raw))
    except ValueError:
        return default


if __name__ == "__main__":
    host = os.environ.get("GRIDLOSS_HOST", "127.0.0.1")
    port = _env_int("GRIDLOSS_PORT", 5058, min_val=1)
    threads = _env_int("GRIDLOSS_THREADS", 16, min_val=4)
    print(f"Starting GridLoss Modular Platform V2 on http://{host}:{port} ...")
    print("  API v1: /api/v1/auth/*  |  /api/v1/ingest/*  |  /api/v1/audit/*  |  /api/v1/ai/*")
    try:
        from waitress import serve

        print(f"  WSGI Engine: waitress (threads={threads}, connection_limit=512)")
        serve(
            app,
            host=host,
            port=port,
            threads=threads,
            connection_limit=512,
            channel_timeout=60,
        )
    except ImportError:
        print("  WSGI Engine: Flask Werkzeug threaded=True (提示：安装 waitress 可获得更高生产级吞吐)")
        app.run(host=host, port=port, debug=False, threaded=True)
