# theStudio render worker: FFmpeg behind a small HTTP API (build-out PR 7).
# Stage 1: install Python dependencies into a virtual environment
FROM python:3.11-slim-bookworm@sha256:721dc13fd1be0a771e54b72097634291d628d0007dee9da777e2ce676a9c998f AS builder
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
RUN pip install --no-cache-dir --upgrade "pip>=26.1.2" "setuptools>=83.0.0"
COPY services/render-worker/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Stage 2: runtime with FFmpeg (libx264, libass for captions) and a caption font
FROM python:3.11-slim-bookworm@sha256:721dc13fd1be0a771e54b72097634291d628d0007dee9da777e2ce676a9c998f
WORKDIR /app
ENV PATH=/opt/venv/bin:$PATH
COPY --from=builder /opt/venv /opt/venv
COPY services/render-worker /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core \
    && apt-get upgrade -y --no-install-recommends ca-certificates liblzma5 \
    && /usr/local/bin/python -m pip install --no-cache-dir --upgrade "pip>=26.1.2" "setuptools>=83.0.0" \
    && rm -rf /usr/local/lib/python3.11/ensurepip /var/lib/apt/lists/* \
    && useradd --system --create-home --uid 10001 appuser \
    && mkdir -p /jobs \
    && chown -R appuser:appuser /app /jobs
USER appuser
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8090/readyz')" || exit 1
CMD ["uvicorn", "render_worker.main:app", "--host", "0.0.0.0", "--port", "8090"]
