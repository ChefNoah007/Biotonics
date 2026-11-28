# syntax=docker/dockerfile:1
FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip wheel --wheel-dir /wheels .

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    BOTANICAL_PROJECT_ROOT=/data BOTANICAL_TRANSPORT=stdio
RUN useradd --create-home --uid 10001 botanist && mkdir -p /data && chown botanist /data
COPY --from=build /wheels /wheels
RUN pip install --no-cache-dir /wheels/*.whl && rm -rf /wheels
USER botanist
WORKDIR /data
VOLUME ["/data"]
# stdio by default (for Claude Desktop: `docker run -i --rm ...`); set BOTANICAL_TRANSPORT=streamable-http for HTTP.
ENTRYPOINT ["botanical-mcp"]
