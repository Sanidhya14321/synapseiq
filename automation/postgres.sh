#!/usr/bin/env bash
# Start (or reuse) a local PostgreSQL cluster for SynapseIQ under $1 (default .synapseiq/pg) on port $2 (55432).
# Creates the owner role `synapseiq` and database `retail`. Prints the owner URL.
set -euo pipefail
dir="${1:-.synapseiq/pg}"; port="${2:-55432}"
bin="$(dirname "$(command -v pg_ctl || ls /opt/homebrew/opt/postgresql@*/bin/pg_ctl | tail -1)")"
[[ -x "$bin/pg_ctl" ]] || { echo "PostgreSQL 15+ is required (brew install postgresql@17)" >&2; exit 1; }
[[ -d "$dir" ]] || "$bin/initdb" -D "$dir" -U synapseiq --auth=trust -E UTF8 >/dev/null
"$bin/pg_ctl" -D "$dir" status >/dev/null 2>&1 || \
  "$bin/pg_ctl" -D "$dir" -o "-p $port -k /tmp -c listen_addresses=127.0.0.1" -l "$dir/server.log" -w start >/dev/null
"$bin/psql" -h 127.0.0.1 -p "$port" -U synapseiq -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname='retail'" | grep -q 1 || \
  "$bin/psql" -h 127.0.0.1 -p "$port" -U synapseiq -d postgres -qc "CREATE DATABASE retail"
echo "postgresql://synapseiq@127.0.0.1:$port/retail"
