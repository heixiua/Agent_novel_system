# ============================================================
# 墨案 · 后端 (FastAPI)
# 多阶段构建：builder 装依赖，runtime 只带运行时
# ============================================================
FROM python:3.12-slim AS builder

WORKDIR /build

# 只装编译期需要的东西
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
# 用 venv 隔离，方便整体拷到 runtime
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --upgrade pip \
    && /opt/venv/bin/pip install --no-cache-dir \
        "fastapi>=0.115.0" \
        "uvicorn[standard]>=0.32.0" \
        "pydantic>=2.9.0" \
        "pydantic-settings>=2.6.0" \
        "sqlalchemy[asyncio]>=2.0.36" \
        "aiosqlite>=0.20.0" \
        "alembic>=1.14.0" \
        "pyjwt>=2.10.0" \
        "pwdlib[argon2]>=0.2.1" \
        "python-multipart>=0.0.17" \
        "httpx>=0.28.0" \
        "python-dotenv>=1.0.1"

# ============================================================
FROM python:3.12-slim AS runtime

WORKDIR /app

# 非 root 运行（安全基线）
RUN useradd -m -u 10001 app \
    && mkdir -p /data /app \
    && chown -R app:app /app /data

COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

COPY --chown=app:app lib/ ./lib/
COPY --chown=app:app server/ ./server/
COPY --chown=app:app alembic/ ./alembic/
COPY --chown=app:app alembic.ini run_dev.py ./

USER app

# 生产环境变量（可被 compose/env 覆盖）
ENV ENV=prod \
    DEBUG=false \
    HOST=0.0.0.0 \
    PORT=8770 \
    DATA_DIR=/data

EXPOSE 8770

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8770/api/health',timeout=4).status==200 else 1)"

# 生产不用 --reload；workers 由 compose 或环境控制
CMD ["sh", "-c", "python -m alembic upgrade head && exec uvicorn server.app:app --host ${HOST} --port ${PORT} --workers ${WORKERS:-2}"]
