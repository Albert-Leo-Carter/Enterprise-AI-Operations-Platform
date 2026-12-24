FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app:/shared/iam_sdk

WORKDIR /app

RUN groupadd -g 10001 appuser && useradd -u 10001 -g appuser -m appuser

COPY ai/agent-engine/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY shared/iam_sdk /shared/iam_sdk
COPY ai/agent-engine /app

RUN chown -R appuser:appuser /app /shared/iam_sdk
USER appuser

EXPOSE 8096
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8096/health/live', timeout=3)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8096"]
