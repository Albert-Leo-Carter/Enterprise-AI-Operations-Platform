FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app:/platform/approval:/shared/iam_sdk:/shared/platform_core

WORKDIR /app

RUN groupadd --gid 10001 appuser \
    && useradd --uid 10001 --gid appuser --shell /bin/bash --create-home appuser

COPY platform/workflow/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY --chown=appuser:appuser shared/iam_sdk /shared/iam_sdk
COPY --chown=appuser:appuser shared/platform_core /shared/platform_core
COPY --chown=appuser:appuser platform/approval/approval_engine /platform/approval/approval_engine
COPY --chown=appuser:appuser platform/workflow/alembic.ini /app/alembic.ini
COPY --chown=appuser:appuser platform/workflow/migrations /app/migrations
COPY --chown=appuser:appuser platform/workflow/app /app/app

USER appuser
EXPOSE 8094

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8094/health/live', timeout=3)" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8094"]
