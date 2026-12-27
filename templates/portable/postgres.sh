#!/bin/sh
set -eu
# Generate the bootstrap credential inside the database container. It never
# appears in Compose or in the sibling service's environment.
unset PGPASSWORD
POSTGRES_PASSWORD="$(od -An -N32 -tx1 /dev/urandom | tr -d '[:space:]')"
test "${#POSTGRES_PASSWORD}" -eq 64
export POSTGRES_PASSWORD
exec /usr/local/bin/docker-entrypoint.sh postgres
