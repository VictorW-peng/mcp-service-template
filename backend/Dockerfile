FROM python:3.13-slim@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534 AS base
WORKDIR /service

FROM base AS dependencies
COPY uv.toml ./
RUN pip install --no-cache-dir --index-url "$(python -c 'import tomllib; print(tomllib.load(open("uv.toml", "rb"))["index-url"])')" uv==0.9.26
COPY pyproject.toml uv.lock ./
RUN uv export --config-file uv.toml --offline --locked --no-default-groups --no-emit-project \
        --no-header --no-annotate --output-file /tmp/requirements.txt --quiet \
    && ! grep -Eq '://| @ |^-e |^[./~]|^--' /tmp/requirements.txt \
    && uv venv --no-python-downloads .venv \
    && uv pip sync --config-file uv.toml --python .venv/bin/python --no-python-downloads \
        --require-hashes /tmp/requirements.txt

FROM base AS runtime
RUN useradd --create-home --uid 10001 mcp
COPY --from=dependencies /service/.venv .venv/
# Check the three standard files and the template or derived identity before copying.
RUN --mount=type=bind,target=/source python -I -S /source/scripts/template.py check
COPY pyproject.toml *.json .env.local .env.test .env.production ./
COPY src/ src/
ENV APP_ENV=production SERVER_HOST=0.0.0.0 SERVER_PORT=18082 \
    PYTHONPATH=/service/src PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER mcp
EXPOSE 18082
HEALTHCHECK --interval=10s --timeout=5s --start-period=30s --retries=5 \
    CMD [".venv/bin/python", "-c", "import http.client, os; c = http.client.HTTPConnection('127.0.0.1', int(os.environ['SERVER_PORT']), timeout=3); c.request('GET', '/health/readiness'); raise SystemExit(c.getresponse().status != 200)"]
CMD [".venv/bin/python", "-m", "app.main"]
