FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    SQLITE_DB_PATH=/app/data/opsmind.db \
    APP_PORT=8000

WORKDIR /app

RUN groupadd --system opsmind && useradd --system --gid opsmind --create-home opsmind

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY frontend ./frontend
COPY docker-entrypoint.py ./docker-entrypoint.py

RUN mkdir -p /app/data && chown -R opsmind:opsmind /app && chmod 0755 /app/docker-entrypoint.py

USER opsmind

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import os, urllib.request; port = os.environ.get('PORT') or os.environ.get('APP_PORT') or '8000'; urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health', timeout=4)"

ENTRYPOINT ["python", "/app/docker-entrypoint.py"]
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-${APP_PORT:-8000}} --workers 1"]
