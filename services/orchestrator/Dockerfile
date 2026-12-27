# Stage 1: install Python dependencies into a virtual environment
FROM python:3.14.11-slim-trixie@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0 AS builder
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
RUN pip install --no-cache-dir --upgrade "pip>=26.1.2" "setuptools>=83.0.0"
COPY services/orchestrator/requirements.txt .
# Nothing is installed at run time, so neither tool goes along.
RUN pip install --no-cache-dir -r requirements.txt \
    && python -m pip uninstall -y setuptools pip

# Stage 2: lean runtime image — no pip, no build artefacts
FROM python:3.14.11-slim-trixie@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0
WORKDIR /app
ENV PATH=/opt/venv/bin:$PATH
COPY --from=builder /opt/venv /opt/venv
COPY services/orchestrator /app
COPY shared_runtime /app/shared_runtime
ENV PYTHONPATH=/app:/app/shared_runtime
COPY schemas /app/schemas
COPY protocol /app/protocol
# All fixes of the base system: the image scan blocks on any that is missing.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates liblzma5 \
    && apt-get upgrade -y --no-install-recommends \
    && /usr/local/bin/python -m pip uninstall -y pip \
    && rm -rf /usr/local/lib/python3.14/ensurepip /var/lib/apt/lists/* \
    && useradd --system --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app
USER appuser
# Liveness probe: /livez returns 200 whenever the process is serving and waits for
# nothing. Container health must reflect process liveness, not full readiness — /readyz (which
# also gates on Redis, Postgres and the protocol bus) is used by orchestration
# readiness probes, not as the restart/dependency signal, so an outage of the
# database never marks this container unhealthy.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8001/livez')" || exit 1
# Last, so a new commit does not rebuild the layers above.
ARG APP_VERSION=unknown
ARG APP_COMMIT=unknown
ENV APP_COMMIT=${APP_COMMIT}
LABEL org.opencontainers.image.version="${APP_VERSION}" \
      org.opencontainers.image.revision="${APP_COMMIT}"
# On SIGTERM running jobs end first (job_keeper.py); then open requests get 3 seconds. Both
# have to fit in the stop_grace_period of deploy/docker-compose.yaml.
CMD ["uvicorn", "orchestrator.main:app", "--host", "0.0.0.0", "--port", "8001", "--timeout-graceful-shutdown", "3"]
