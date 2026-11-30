FROM node:22-alpine AS web-builder
WORKDIR /app/web
COPY web/package.json web/package-lock.json* ./
RUN npm install
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    NOEMA_HOST=0.0.0.0 \
    NOEMA_PORT=8088

WORKDIR /app
RUN pip install --no-cache-dir uv
COPY pyproject.toml uv.lock README.md ./
COPY src/ ./src/
COPY examples/ ./examples/
COPY --from=web-builder /app/web/dist ./web/dist
RUN uv sync --frozen --no-dev

EXPOSE 8088
CMD ["uv", "run", "python", "-m", "noema.server"]
