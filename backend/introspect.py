"""Discover a PostgreSQL database for a new workspace: tables, likely personal-data columns and write access.

Shared by `make connect` (automation/connect.py) and the web "Connect your data" flow (backend/sources.py).
"""
from __future__ import annotations

import re

import psycopg

SYSTEM = ("pg_catalog", "information_schema", "pg_toast")
PII = re.compile(r"(^|_)(e?mail|email_address|phone|mobile|tel|fax|postal|postal_code|ssn|social_security|passport|national_id|tax_id|"
                 r"address|street|address_line\d?|postcode|post_code|zip|zipcode|birth|dob|date_of_birth|"
                 r"first_name|last_name|full_name|surname|ip|ip_address|iban|account_number|card|card_number|"
                 r"password|secret|token|license_number)($|_)", re.I)


def inspect(url: str, schemas: list[str] | None) -> dict:
    with psycopg.connect(url, connect_timeout=8) as conn:
        rows = conn.execute(
            "SELECT c.table_schema, c.table_name, c.column_name, c.data_type FROM information_schema.columns c "
            "JOIN information_schema.tables t ON t.table_schema = c.table_schema AND t.table_name = c.table_name "
            "WHERE c.table_schema <> ALL(%s) AND c.table_schema NOT LIKE 'pg_temp%%' "
            "ORDER BY c.table_schema, c.table_name, c.ordinal_position", (list(SYSTEM),)).fetchall()
        tables: dict[str, list[tuple[str, str]]] = {}
        for schema, table, column, kind in rows:
            if schemas and schema not in schemas:
                continue
            tables.setdefault(f"{schema}.{table}", []).append((column, kind))
        writable = [name for name in tables if conn.execute(
            "SELECT has_table_privilege(%s, 'INSERT') OR has_table_privilege(%s, 'UPDATE') "
            "OR has_table_privilege(%s, 'DELETE')", (name, name, name)).fetchone()[0]]
        user = conn.execute("SELECT current_user").fetchone()[0]
    return {"tables": tables, "writable": writable, "user": user}


def pii_columns(tables: dict) -> dict[str, list[str]]:
    """Columns withheld as PII, by table: matched on name (email, phone, names, address, IDs, card numbers...)."""
    found = {name: [column for column, _ in columns if PII.search(column)] for name, columns in tables.items()}
    return {name: columns for name, columns in found.items() if columns}


def workspace_settings(tables: dict) -> dict:
    """Workspace manifest entry for a discovered database: every schema allowed, PII withheld, standard limits."""
    return {"allowed_schemas": sorted({name.split(".", 1)[0] for name in tables}), "pii": pii_columns(tables),
            "row_scope_columns": {}, "max_rows": 1000, "max_scan_rows": 50_000_000}
