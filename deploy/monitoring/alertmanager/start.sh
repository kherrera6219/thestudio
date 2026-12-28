#!/bin/sh
# Starts Alertmanager only when alerts have somewhere to go (docker-compose.monitoring.yaml).
# Set ALERTMANAGER_CHECK_ONLY=1 to check the address and not start anything.
set -eu

url="${PAGER_WEBHOOK_URL:-}"

refuse() {
  echo "Alertmanager does not start: PAGER_WEBHOOK_URL $1." >&2
  echo "Set it in .env to the web address that should get the alerts, then run: make monitor-up" >&2
  exit 78
}

lower="$(printf '%s' "$url" | tr '[:upper:]' '[:lower:]')"
rest="${lower#*://}"
host="${rest%%[/?#]*}"
host="${host##*@}"
name="${host%%:*}"

case "$lower" in
  "") refuse "is not set" ;;
  *change_me* | *change-me* | *changeme* | *placeholder* | *your-* | *"<"*) refuse "is still a placeholder" ;;
  *[[:space:]]*) refuse "has a space in it" ;;
  http://?* | https://?*) ;;
  *) refuse "is not a web address (http:// or https://)" ;;
esac
case "$name" in
  "") refuse "is not a web address (http:// or https://)" ;;
  example | example.* | *.example | *.example.com | *.example.org | *.example.net | *.invalid | *.test)
    refuse "is an example address" ;;
  # Inside the container this is the container itself, and nothing listens there.
  localhost | *.localhost | 127.* | 0.0.0.0) refuse "points at Alertmanager's own container" ;;
esac
# What .env.example had until 2.4.0. Nothing of theStudio listens on it.
case "$host" in
  "[::1]"*) refuse "points at Alertmanager's own container" ;;
  host.docker.internal:9999) refuse "is still the placeholder of earlier versions" ;;
esac

[ "${ALERTMANAGER_CHECK_ONLY:-}" = 1 ] && exit 0

umask 077
printf '%s' "$url" > /tmp/pager-webhook-url
exec /bin/alertmanager \
  --config.file=/etc/alertmanager/alertmanager.yml \
  --storage.path=/alertmanager
