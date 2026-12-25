FROM python:3.14-slim

RUN apt update && apt install -y git
COPY --from=ghcr.io/astral-sh/uv:0.10.2 /uv /uvx /bin/

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH=/app

COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project \
    && rm -rf /var/lib/apt/lists/*

COPY . .

EXPOSE 9500

CMD ["python", "repo-coppier.py", "serve", "--host", "0.0.0.0", "--port", "9500"]
