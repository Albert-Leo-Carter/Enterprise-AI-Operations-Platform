FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app:/shared/iam_sdk:/shared/platform_core:/ai/knowledge-base:/ai/memory:/ai/tool-registry

WORKDIR /app

RUN groupadd --gid 10001 appuser \
    && useradd --uid 10001 --gid appuser --shell /bin/bash --create-home appuser

COPY ai/rag-engine/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY --chown=appuser:appuser shared/iam_sdk /shared/iam_sdk
COPY --chown=appuser:appuser shared/platform_core /shared/platform_core
COPY --chown=appuser:appuser ai/knowledge-base /ai/knowledge-base
COPY --chown=appuser:appuser ai/memory /ai/memory
COPY --chown=appuser:appuser ai/tool-registry /ai/tool-registry
COPY --chown=appuser:appuser ai/rag-engine/alembic.ini /app/alembic.ini
COPY --chown=appuser:appuser ai/rag-engine/migrations /app/migrations
COPY --chown=appuser:appuser ai/rag-engine/app /app/app

USER appuser
EXPOSE 8098

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8098/health/live', timeout=3)" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8098"]
