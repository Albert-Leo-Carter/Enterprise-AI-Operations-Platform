FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app:/shared/iam_sdk:/shared/platform_core

WORKDIR /app

RUN groupadd --gid 10001 appgroup \
    && useradd --uid 10001 --gid appgroup --shell /bin/bash --create-home appuser

COPY ai/model-gateway/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY --chown=appuser:appgroup shared/iam_sdk /shared/iam_sdk
COPY --chown=appuser:appgroup shared/platform_core /shared/platform_core
COPY --chown=appuser:appgroup ai/model-gateway/alembic.ini /app/alembic.ini
COPY --chown=appuser:appgroup ai/model-gateway/migrations /app/migrations
COPY --chown=appuser:appgroup ai/model-gateway/app /app/app

USER appuser
EXPOSE 8095

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8095/health/ready', timeout=3)" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8095"]
