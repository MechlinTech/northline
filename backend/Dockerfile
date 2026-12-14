# Northline Backend — Docker image
# Runs both the FastAPI API and the Celery worker from the same image:
#   docker build -t northline-backend .
#   docker run --env-file .env -p 8000:8000 northline-backend            # API
#   docker run --env-file .env northline-backend \
#     celery -A app.workers.celery_app:celery_app worker --pool=solo
#
# The worker command also works without the full path because this image sets
# the same defaults as the repo's CLI scripts.

FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependency manifest first so code changes do not invalidate the pip layer.
COPY pyproject.toml uv.lock ./
RUN pip install --no-cache-dir uv==0.9.30 \
    && uv sync --frozen --no-dev --no-install-project

COPY app ./app
COPY database ./database
COPY docs ./docs

# Put the virtualenv on PATH so `uvicorn`/`celery` work directly.
ENV PATH="/app/.venv/bin:$PATH" \
    PORT=8000

# Never run as root.
RUN useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.getenv(\"PORT\",\"8000\")}/api/v1/health', timeout=4)"

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
