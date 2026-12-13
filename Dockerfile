# Stage 1: compile the React client. Static assets are architecture-neutral.
FROM --platform=$BUILDPLATFORM node:24-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM ghcr.io/astral-sh/uv:0.11.28 AS uv

# Stage 2: Python services. One image runs either the MCP server or the chat service.
FROM python:3.12-slim-bookworm

COPY --from=uv /uv /uvx /usr/local/bin/
WORKDIR /app
ENV UV_LINK_MODE=copy \
    UV_NO_DEV=1 \
    PATH="/app/.venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY infera ./infera
COPY data ./data
RUN uv sync --frozen --no-dev
COPY --from=web /web/dist ./frontend/dist

CMD ["python", "-m", "infera.chat_api"]
