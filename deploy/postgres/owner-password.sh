# owner-password.sh: sourced by the entrypoints, before PostgreSQL starts.
#
# The image uses POSTGRES_PASSWORD only to make a new database. In an existing one the owner
# keeps the password it was made with, so a new password in the settings used to lock the
# studio out of its own data. Now every start of this container first sets the owner's
# password to the one in the settings, with a server that only this script can reach.
#
# The settings come first and the database follows. A stop at any moment is harmless: the
# next start does it again, and no password is ever only in the database.

match_owner_password() {
  local data="${PGDATA:-/var/lib/postgresql/data}" work done_=1
  # A new database gets the password from the image itself.
  if [ ! -s "$data/PG_VERSION" ] || [ -z "${POSTGRES_PASSWORD:-}" ]; then
    return 0
  fi
  work="$(mktemp -d)" || return 1
  echo "local all all trust" > "$work/pg_hba.conf"
  if [ "$(id -u)" = "0" ]; then
    chown -R postgres "$work" || return 1
  fi
  # No network: the only way in is a socket in a folder that only this user can open.
  # After an unclean stop this first brings the data up to date, so give it time.
  if as_postgres pg_ctl -D "$data" -w -t 600 -o "-c listen_addresses= -c ssl=off \
      -c unix_socket_directories=$work -c hba_file=$work/pg_hba.conf \
      -c log_min_error_statement=panic -c log_statement=none" start; then
    # psql reads the password from its environment, so it is on no command line.
    as_postgres psql -X -q -v ON_ERROR_STOP=1 -h "$work" \
      -U "${POSTGRES_USER:-postgres}" -d postgres <<'SQL' && done_=0
\getenv owner POSTGRES_USER
\getenv password POSTGRES_PASSWORD
\if :{?owner}
\else
  \set owner postgres
\endif
SET password_encryption = 'scram-sha-256';
ALTER ROLE :"owner" PASSWORD :'password';
SQL
  fi
  # Also after a start that took too long: the real server needs the data for itself.
  as_postgres pg_ctl -D "$data" -w -t 600 -m fast stop > /dev/null || true
  rm -rf "$work"
  return "$done_"
}

as_postgres() {
  if [ "$(id -u)" = "0" ]; then
    gosu postgres "$@"
  else
    "$@"
  fi
}
