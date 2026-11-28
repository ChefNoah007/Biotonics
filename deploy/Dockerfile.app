# Mobile app server (PWA + Claude agent + botanical tools). Build from the repository root:
#   docker build -f deploy/Dockerfile.app -t botanical-app .
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    BOTANICAL_DATA_DIR=/data BOTANICAL_APP_HOST=0.0.0.0 PORT=8080
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 botanist && mkdir -p /data && chown botanist /data
WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install ".[app,heic]"
USER botanist
WORKDIR /data
EXPOSE 8080
CMD ["botanical-app"]
