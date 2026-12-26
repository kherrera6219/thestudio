# theStudio render worker: FFmpeg behind a small HTTP API (build-out PR 7).
# Stage 1: install Python dependencies into a virtual environment
FROM python:3.14.11-slim-trixie@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0 AS builder
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
RUN pip install --no-cache-dir --upgrade "pip>=26.1.2" "setuptools>=83.0.0"
COPY services/render-worker/requirements.txt .
# Nothing is installed at run time, so neither tool goes along.
RUN pip install --no-cache-dir -r requirements.txt \
    && python -m pip uninstall -y setuptools pip

# Stage 2: runtime with FFmpeg (libx264, libass for captions) and a caption font
FROM python:3.14.11-slim-trixie@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0
WORKDIR /app
ENV PATH=/opt/venv/bin:$PATH
COPY --from=builder /opt/venv /opt/venv
COPY services/render-worker /app
COPY shared_runtime/version.py shared_runtime/body_limit.py shared_runtime/config.py \
     shared_runtime/api_errors.py shared_runtime/audit_identity.py \
     shared_runtime/environments.py shared_runtime/known_secrets.py \
     shared_runtime/settings_catalog.py shared_runtime/logging_config.py \
     shared_runtime/pii_guard.py shared_runtime/recent_errors.py \
     shared_runtime/reference.py /app/shared_runtime/
# All fixes of the base system: the image scan blocks on any that is missing.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core \
    && apt-get upgrade -y --no-install-recommends \
    && /usr/local/bin/python -m pip uninstall -y pip \
    && rm -rf /usr/local/lib/python3.14/ensurepip /var/lib/apt/lists/* \
    && useradd --system --create-home --uid 10001 appuser \
    && mkdir -p /jobs \
    && chown -R appuser:appuser /app /jobs
USER appuser
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8090/readyz')" || exit 1
# Last, so a new commit does not rebuild the layers above.
ARG APP_VERSION=unknown
ARG APP_COMMIT=unknown
ENV APP_COMMIT=${APP_COMMIT}
LABEL org.opencontainers.image.version="${APP_VERSION}" \
      org.opencontainers.image.revision="${APP_COMMIT}"
CMD ["uvicorn", "render_worker.main:app", "--host", "0.0.0.0", "--port", "8090"]
