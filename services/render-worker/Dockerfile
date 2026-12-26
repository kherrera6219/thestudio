# theStudio render worker: FFmpeg behind a small HTTP API (build-out PR 7).
# Stage 1: install Python dependencies into a virtual environment
FROM python:3.14-slim-trixie@sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76 AS builder
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
RUN pip install --no-cache-dir --upgrade "pip>=26.1.2" "setuptools>=83.0.0"
COPY services/render-worker/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Stage 2: runtime with FFmpeg (libx264, libass for captions) and a caption font
FROM python:3.14-slim-trixie@sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76
WORKDIR /app
ENV PATH=/opt/venv/bin:$PATH
COPY --from=builder /opt/venv /opt/venv
COPY services/render-worker /app
COPY shared_runtime/version.py /app/shared_runtime/version.py
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core \
    && apt-get upgrade -y --no-install-recommends ca-certificates liblzma5 \
    && /usr/local/bin/python -m pip install --no-cache-dir --upgrade "pip>=26.1.2" "setuptools>=83.0.0" \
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
