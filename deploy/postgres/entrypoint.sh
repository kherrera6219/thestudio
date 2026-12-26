#!/usr/bin/env bash
set -euo pipefail

cp /run/postgres-certs/server.crt /var/lib/postgresql/server.crt
cp /run/postgres-certs/server.key /var/lib/postgresql/server.key
chown postgres:postgres /var/lib/postgresql/server.crt /var/lib/postgresql/server.key
chmod 644 /var/lib/postgresql/server.crt
chmod 600 /var/lib/postgresql/server.key

. /owner-password.sh
match_owner_password || echo "WARNING: the owner's password was not matched to the settings" >&2

exec docker-entrypoint.sh postgres -c config_file=/etc/postgresql/postgresql.conf
