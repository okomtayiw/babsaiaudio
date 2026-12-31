# syntax=docker/dockerfile:1.7
# Build with --platform linux/amd64 (SaladCloud requires AMD64).
FROM node:24-bookworm-slim AS node

FROM python:3.11-slim-bookworm AS dependencies
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
RUN test "$(dpkg --print-architecture)" = amd64 \
    && apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libsndfile1 libgomp1 ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY --from=node /usr/local/bin/node /usr/local/bin/node
WORKDIR /opt/audioai/app
COPY requirements.txt requirements-youtube.txt requirements-test.txt ./
COPY deploy/constraints-cu118.txt /opt/audioai/constraints-cu118.txt
# Local-version constraints prevent requirements.txt or Demucs from replacing CUDA wheels.
RUN python -m pip install torch==2.5.1+cu118 torchaudio==2.5.1+cu118 \
        --index-url https://download.pytorch.org/whl/cu118 \
    && python -m pip install -c /opt/audioai/constraints-cu118.txt -r requirements.txt \
    && python -m pip check
ENV APP_NAME=AudioAI APP_VERSION=1.0.0 APP_HOST=:: APP_PORT=8888 \
    STORAGE_PATH=/var/opt/audioai/storage TORCH_HOME=/var/opt/audioai/models \
    DEMUCS_MODEL=htdemucs_6s DEMUCS_DEVICE=cuda DEMUCS_THREADS=6 DEMUCS_SEGMENT=7 \
    MAX_UPLOAD_SIZE_MB=100 YOUTUBE_MAX_DURATION_SECONDS=900 \
    YOUTUBE_MAX_DOWNLOAD_SIZE_MB=100 YOUTUBE_DOWNLOAD_TIMEOUT_SECONDS=300 \
    UVICORN_LOG_LEVEL=info UVICORN_GRACEFUL_SHUTDOWN_SECONDS=120
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid app --create-home app \
    && mkdir -p /var/opt/audioai/storage /var/opt/audioai/models \
    && chown -R app:app /opt/audioai /var/opt/audioai
COPY --chown=app:app deploy/check_runtime.py /opt/audioai/check_runtime.py
COPY --chown=app:app deploy/configure_logging.py /opt/audioai/configure_logging.py
USER app
# This loads weights on CPU, and stores all checkpoints in an image layer.
RUN python /opt/audioai/check_runtime.py build

FROM dependencies AS validation
COPY --chown=app:app app ./app
COPY --chown=app:app deploy/salad_deploy.py ./deploy/salad_deploy.py
COPY --chown=app:app deploy/configure_logging.py ./deploy/configure_logging.py
# Test tools and test files are not carried into the production stage.
RUN --mount=type=bind,source=tests,target=/tmp/audioai-tests \
    python -m pip install --user -r requirements-test.txt \
    && python -m unittest discover -s /tmp/audioai-tests -v \
    && python -m pip check \
    && touch /tmp/audioai-validation-ok

FROM dependencies AS production
COPY --from=validation /tmp/audioai-validation-ok /opt/audioai/validation-ok
COPY --chown=app:app app ./app
COPY --chmod=755 docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
EXPOSE 8888
STOPSIGNAL SIGTERM
ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
