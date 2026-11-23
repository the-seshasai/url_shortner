FROM python:3.12-slim

# uv binary, copied from its official image
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1

WORKDIR /srv

# 1) dependencies only (this layer is cached until the lock file changes)
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project

# 2) your code, then install the project itself
COPY README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev

# 3) run as a non-root user
RUN useradd --system --uid 10001 --no-create-home app
USER 10001

ENV PATH="/srv/.venv/bin:$PATH"

EXPOSE 8001
# default = shorten service; the redirect Deployment and the flusher CronJob override this
CMD ["uvicorn", "shortener.shorten_app:app", "--host", "0.0.0.0", "--port", "8001"]