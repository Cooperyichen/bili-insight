# syntax=docker/dockerfile:1.7

FROM python:3.12-slim-bookworm AS builder

ENV VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:$PATH \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build
RUN python -m venv "$VIRTUAL_ENV"

COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN python -m pip install --upgrade pip && \
    python -m pip install .


FROM builder AS test

COPY tests ./tests
COPY Dockerfile compose.yaml .dockerignore ./
RUN python -m pip install '.[test]'
ENV BILI_INSIGHT_DATA_DIR=/tmp/bili-insight-tests \
    HOME=/tmp \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTEST_ADDOPTS="-q -p no:cacheprovider"
CMD ["python", "-m", "pytest"]


FROM python:3.12-slim-bookworm AS runtime

ARG APP_UID=10001
ARG APP_GID=10001

ENV VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONHASHSEED=random \
    LANG=C.UTF-8 \
    HOME=/home/bili-insight \
    TMPDIR=/tmp \
    BILI_INSIGHT_DATA_DIR=/data \
    BILI_INSIGHT_WORK_DIR=/tmp/bili-insight \
    BILI_INSIGHT_ALLOW_NON_LOOPBACK=1 \
    XDG_CACHE_HOME=/cache \
    HF_HOME=/models \
    HF_HUB_CACHE=/models/hub \
    OMP_NUM_THREADS=4 \
    MALLOC_ARENA_MAX=2

RUN apt-get update && \
    apt-get install --no-install-recommends -y ca-certificates ffmpeg libgomp1 && \
    rm -rf /var/lib/apt/lists/* && \
    groupadd --gid "$APP_GID" bili-insight && \
    useradd --uid "$APP_UID" --gid "$APP_GID" --create-home --home-dir /home/bili-insight --shell /usr/sbin/nologin bili-insight && \
    install -d -o "$APP_UID" -g "$APP_GID" -m 0700 /app /data /models /cache && \
    chown "$APP_UID:$APP_GID" /tmp

COPY --from=builder --chown=${APP_UID}:${APP_GID} /opt/venv /opt/venv

RUN python -m pip check && \
    python -c "from bili_insight.transcription import FasterWhisperBackend; backend=FasterWhisperBackend(); assert (backend.device, backend.compute_type) == ('cpu', 'int8')" && \
    yt-dlp --version && \
    ffmpeg -version >/dev/null && \
    ffprobe -version >/dev/null

WORKDIR /app
USER ${APP_UID}:${APP_GID}

EXPOSE 8765
VOLUME ["/data", "/models", "/cache"]
STOPSIGNAL SIGTERM

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/healthz', timeout=4).read()"]

CMD ["bili-insight", "serve", "--host", "0.0.0.0", "--port", "8765"]
