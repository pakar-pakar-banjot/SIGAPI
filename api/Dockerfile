# Image API SIGAPI (C-P6-001). Linux wajib: di Windows + Python 3.13, cassandra-driver 3.30.1 tidak punya
# event loop (libev tidak ada, asyncore dihapus di 3.12); di image ini driver memakai LibevConnection.
FROM python:3.13.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv

RUN pip install --no-cache-dir "uv==0.11.19"

WORKDIR /app
# Dependensi dulu (layer cache), lalu kode.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev

# SEC-12: jalan sebagai user non-root.
RUN useradd --system --uid 10001 --no-create-home api
USER api

ENV PATH="/opt/venv/bin:$PATH"
EXPOSE 8000
CMD ["python", "-m", "sigapi_api"]
