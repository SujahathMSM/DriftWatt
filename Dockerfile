FROM python:3.12-slim AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 UV_NO_PROGRESS=1 UV_LINK_MODE=copy \
    PATH="/app/ops/.venv/bin:$PATH" PYTHONPATH=/app/src HOME=/tmp
WORKDIR /app
RUN python -m pip install --no-cache-dir uv==0.11.19
COPY pyproject.toml README.md ./
COPY ops/pyproject.toml ops/uv.lock ./ops/
RUN uv sync --project ops --locked --only-group api --no-install-project --no-cache
FROM base AS worker
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
COPY src ./src
RUN uv sync --project ops --locked --no-dev --no-editable --no-cache
COPY ops/policy.json ./ops/
ARG REVISION
ENV DRIFTWATT_COMMIT=$REVISION
USER 10001:10001
ENTRYPOINT ["python","-m","driftwatt.operations.jobs"]

FROM base AS api
COPY src ./src
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn","driftwatt.operations.api:app","--host","0.0.0.0","--port","8000","--no-access-log"]
