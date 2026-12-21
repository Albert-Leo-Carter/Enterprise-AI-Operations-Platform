FROM python:3.12-slim-bookworm AS base

ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --default-timeout=60 --retries 5 \
    -i "${PIP_INDEX_URL}" \
    -r requirements.txt

RUN useradd -m -u 10001 appuser && \
    mkdir -p /app/storage /app/duckdb_tmp /app/cold_archive && \
    chown -R appuser:appuser /app

COPY --chown=appuser:appuser . .

USER appuser

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
