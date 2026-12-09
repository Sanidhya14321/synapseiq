#!/usr/bin/env bash
# Real-world case: the Chinook digital music store (github.com/lerocha/chinook-database, MIT licence; catalogue from
# a real iTunes library: 275 artists, 3,503 tracks; 59 customers with contact details; 412 invoices, 2021-2025).
# Loads it into the local PostgreSQL (automation/postgres.sh, :55432) as database `chinook` with a read-only login
# `chinook_reader`, the kind of credential a customer hands over. Pinned to one commit and checked by SHA-256.
#   automation/real_world.sh            then: make real-world-demo
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
admin="${SYNAPSEIQ_ADMIN_PG:-postgresql://synapseiq@127.0.0.1:55432}"
commit=7f67772503d71ba90f19283c38e93923addb43fa
sha=e3fde5c1a5b51a2a91429a702c9ca6e69ba56e6c7f5e112724d70c3d03db695e
dir="$root/.synapseiq/real-world"; mkdir -p "$dir"
file="$dir/chinook.sql"
if [ ! -f "$file" ]; then
  curl -sSfL -o "$file" "https://raw.githubusercontent.com/lerocha/chinook-database/$commit/ChinookDatabase/DataSources/Chinook_PostgreSql.sql"
fi
echo "$sha  $file" | shasum -a 256 -c - >/dev/null || { echo "chinook.sql checksum mismatch" >&2; exit 1; }
# The script creates and switches to its own database; we create it ourselves and load only tables and rows.
grep -vE '^(DROP DATABASE IF EXISTS chinook;|CREATE DATABASE chinook;|\\c chinook;)$' "$file" > "$dir/load.sql"
psql -q "$admin/postgres" -c "DROP DATABASE IF EXISTS chinook WITH (FORCE)" -c "CREATE DATABASE chinook"
psql -q -v ON_ERROR_STOP=1 "$admin/chinook" -f "$dir/load.sql" >/dev/null
psql -q "$admin/chinook" <<'SQL'
DO $$BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'chinook_reader') THEN CREATE ROLE chinook_reader LOGIN; END IF; END$$;
GRANT CONNECT ON DATABASE chinook TO chinook_reader;
GRANT USAGE ON SCHEMA public TO chinook_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO chinook_reader;
ALTER ROLE chinook_reader SET default_transaction_read_only = on;
SQL
psql -At "$admin/chinook" -c "SELECT count(*) || ' invoices, ' || min(invoice_date)::date || ' to ' || max(invoice_date)::date FROM invoice"
echo "Connect with: postgresql://chinook_reader@127.0.0.1:55432/chinook"

# Second real source: World Bank population by country and year (github.com/datasets/population, ODC-PDDL),
# pinned and checksummed, as database `worldbank` with its own read-only login. Combined with Chinook in the demo.
wb_commit=89691a9bf36a2fb049eecedd6414d6324413d4c9
wb_sha=6d7c008acfdb28e920e268b10a15e64839d4308c3e24d767e84635e5a5e895f6
wb="$dir/population.csv"
if [ ! -f "$wb" ]; then
  curl -sSfL -o "$wb" "https://raw.githubusercontent.com/datasets/population/$wb_commit/data/population.csv"
fi
echo "$wb_sha  $wb" | shasum -a 256 -c - >/dev/null || { echo "population.csv checksum mismatch" >&2; exit 1; }
psql -q "$admin/postgres" -c "DROP DATABASE IF EXISTS worldbank WITH (FORCE)" -c "CREATE DATABASE worldbank"
psql -q -v ON_ERROR_STOP=1 "$admin/worldbank" <<SQL
CREATE TABLE population (country_name text NOT NULL, country_code text NOT NULL, year int NOT NULL, population bigint,
                         PRIMARY KEY (country_code, year));
\copy population FROM '$wb' WITH (FORMAT csv, HEADER true)
DO \$\$BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'worldbank_reader') THEN CREATE ROLE worldbank_reader LOGIN; END IF; END\$\$;
GRANT CONNECT ON DATABASE worldbank TO worldbank_reader;
GRANT USAGE ON SCHEMA public TO worldbank_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO worldbank_reader;
ALTER ROLE worldbank_reader SET default_transaction_read_only = on;
SQL
psql -At "$admin/worldbank" -c "SELECT count(*) || ' population rows, ' || min(year) || ' to ' || max(year) FROM population"
echo "Connect with: postgresql://worldbank_reader@127.0.0.1:55432/worldbank"
