#!/bin/sh
# Start an isolated local Postgres cluster for the same API regression suite.
set -eu
python_bin="${PYTHON_BIN:-.venv/backend/bin/python}"
for program in initdb pg_ctl; do
    command -v "$program" >/dev/null
done
temp_dir=$(mktemp -d "${TMPDIR:-/tmp}/synapseiq-postgres.XXXXXX")
cleanup() {
    pg_ctl -D "$temp_dir/data" -m fast stop >/dev/null 2>&1 || true
    rm -rf "$temp_dir"
}
trap cleanup EXIT HUP INT TERM
port=$("$python_bin" -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
initdb -D "$temp_dir/data" --auth=trust --username=fixture --no-locale --encoding=UTF8 >/dev/null
pg_ctl -D "$temp_dir/data" -l "$temp_dir/postgres.log" -o "-h 127.0.0.1 -p $port -k /tmp" -w start >/dev/null
SYNAPSEIQ_TEST_POSTGRES="postgresql+psycopg://fixture@127.0.0.1:$port/postgres" "$python_bin" -m pytest -q tests/backend
