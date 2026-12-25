# The API and the dashboard in one container, for hosts that give one small free service (see render.yaml).
# Build from the repo root: docker build -f deploy/free.Dockerfile .
FROM node:22-alpine AS web
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend .
ENV VITE_API_URL=/
RUN npm run build

FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 GREENLOGISTICS_WEB=/app/web
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY alembic.ini main.py ./
COPY engine engine
COPY db db
COPY migrations migrations
COPY data/sample data/sample
COPY --from=web /src/dist web
RUN useradd --create-home --uid 1000 app
USER app
# The host says which port to use. One worker, because the planner keeps its data in memory.
CMD ["sh", "-c", "exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers"]
