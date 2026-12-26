# 低压台区线损精益审计平台 V2 — 私有服务器 / 内网本地容器化镜像
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    GRIDLOSS_HOST=0.0.0.0 \
    GRIDLOSS_PORT=5050 \
    GRIDLOSS_THREADS=16 \
    GRIDLOSS_RATE_LIMIT_ENABLED=1 \
    GRIDLOSS_MAX_HEAVY_INFLIGHT=16

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY 01_verification/verification_results.json /app/01_verification/verification_results.json
COPY 01_verification/industry_benchmarks.json /app/01_verification/industry_benchmarks.json
COPY 02_prototype /app/02_prototype

# 创建非特权运行用户并授权本地持久化数据卷目录
RUN useradd -m -u 10001 gridloss \
    && mkdir -p /app/02_prototype/runtime_data \
    && chown -R gridloss:gridloss /app/02_prototype/runtime_data

# 私有化本地持久化数据卷（SQLite WAL 数据库、密钥配置全留私网）
VOLUME ["/app/02_prototype/runtime_data"]

USER gridloss

EXPOSE 5050

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5050/api/v1/audit/health', timeout=3)" || exit 1

CMD ["python", "02_prototype/app/server.py"]
