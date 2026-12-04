# Pinned base image and pinned uv; dependencies come from the committed uv.lock (--frozen).
FROM python:3.12.8-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    UV_COMPILE_BYTECODE=1 \
    PATH="/app/.venv/bin:$PATH"

RUN pip install --no-cache-dir uv==0.11.32

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
COPY data ./data
COPY tests ./tests

# Default command: end-to-end evaluation on sample data (must finish in < 3 minutes).
CMD ["python", "-m", "mm.evaluate"]
