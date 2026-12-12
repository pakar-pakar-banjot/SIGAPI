#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MIGRATIONS_DIR="${SCRIPT_DIR}/../migrations"
CASSANDRA_CONTAINER="${CASSANDRA_CONTAINER:-nusafire-cassandra-1}"
CASSANDRA_KEYSPACE="${CASSANDRA_KEYSPACE:-nusafire_dev}"

if ! [[ "${CASSANDRA_KEYSPACE}" =~ ^[a-z_][a-z0-9_]*$ ]]; then
  echo "ERROR: Invalid CASSANDRA_KEYSPACE '${CASSANDRA_KEYSPACE}' (must match ^[a-z_][a-z0-9_]*$)." >&2
  exit 1
fi

"${SCRIPT_DIR}/wait-for-cassandra.sh"

# Ensure dev keyspace exists when targeting default nusafire_dev (idempotent IF NOT EXISTS)
if [ "${CASSANDRA_KEYSPACE}" = "nusafire_dev" ] && [ -f "${SCRIPT_DIR}/../docker/init-dev-keyspace.cql" ]; then
  docker exec -i "${CASSANDRA_CONTAINER}" cqlsh < "${SCRIPT_DIR}/../docker/init-dev-keyspace.cql"
fi

shopt -s nullglob
migration_files=("${MIGRATIONS_DIR}"/*.cql)
shopt -u nullglob

if [ "${#migration_files[@]}" -eq 0 ]; then
  echo "No migration files found in ${MIGRATIONS_DIR}." >&2
  exit 1
fi

for migration in "${migration_files[@]}"; do
  echo "Applying migration $(basename "${migration}") to keyspace '${CASSANDRA_KEYSPACE}'..."
  docker exec -i "${CASSANDRA_CONTAINER}" cqlsh -k "${CASSANDRA_KEYSPACE}" < "${migration}"
done

echo "Tables in '${CASSANDRA_KEYSPACE}':"
docker exec "${CASSANDRA_CONTAINER}" cqlsh -e "USE ${CASSANDRA_KEYSPACE}; DESCRIBE TABLES;"
