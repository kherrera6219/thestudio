# Stage 1: install Python dependencies into a virtual environment
FROM python:3.14-slim-trixie@sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76 AS builder
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
RUN pip install --no-cache-dir --upgrade "pip>=26.1.2" "setuptools>=83.0.0"
COPY services/orchestrator/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Stage 2: lean runtime image — no pip, no build artefacts
FROM python:3.14-slim-trixie@sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76
WORKDIR /app
ENV PATH=/opt/venv/bin:$PATH
COPY --from=builder /opt/venv /opt/venv
COPY services/orchestrator /app
COPY shared_runtime /app/shared_runtime
ENV PYTHONPATH=/app:/app/shared_runtime
COPY schemas /app/schemas
COPY protocol /app/protocol
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates liblzma5 \
    && apt-get upgrade -y --no-install-recommends ca-certificates liblzma5 \
    && /usr/local/bin/python -m pip install --no-cache-dir --upgrade "pip>=26.1.2" "setuptools>=83.0.0" \
    && python -m pip install --no-cache-dir --upgrade "pip>=26.1.2" "setuptools>=83.0.0" \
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
