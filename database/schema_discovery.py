from __future__ import annotations

from typing import Any

from sqlalchemy import inspect

from database.postgres import get_database_names, get_engine

SYSTEM_SCHEMAS = {"information_schema", "pg_catalog"}


def _table_id(schema_name: str | None, table_name: str) -> str:
    if schema_name:
        return f"{schema_name}.{table_name}"
    return table_name


def discover_database_schema(database_name: str) -> dict[str, Any]:
    engine = get_engine(database_name)
    inspector = inspect(engine)
    tables: dict[str, Any] = {}

    for schema_name in inspector.get_schema_names():
        if schema_name in SYSTEM_SCHEMAS or schema_name.startswith("pg_"):
            continue

        base_tables = inspector.get_table_names(schema=schema_name)
        views = inspector.get_view_names(schema=schema_name)

        for table_name in [*base_tables, *views]:
            current_table_id = _table_id(schema_name, table_name)
            try:
                primary_key = (
                    inspector.get_pk_constraint(table_name, schema=schema_name).get(
                        "constrained_columns"
                    )
                    or []
                )
            except Exception:
                primary_key = []

            columns = []
            for column in inspector.get_columns(table_name, schema=schema_name):
                columns.append(
                    {
                        "name": column["name"],
                        "type": str(column.get("type", "")),
                        "nullable": bool(column.get("nullable", True)),
                        "default": str(column.get("default"))
                        if column.get("default") is not None
                        else None,
                        "primary_key": column["name"] in primary_key,
                    }
                )

            foreign_keys = []
            try:
                discovered_foreign_keys = inspector.get_foreign_keys(
                    table_name, schema=schema_name
                )
            except Exception:
                discovered_foreign_keys = []

            for foreign_key in discovered_foreign_keys:
                referred_schema = foreign_key.get("referred_schema") or schema_name
                referred_table = foreign_key.get("referred_table") or ""
                referred_columns = foreign_key.get("referred_columns") or []
                constrained_columns = foreign_key.get("constrained_columns") or []

                foreign_keys.append(
                    {
                        "columns": constrained_columns,
                        "referred_table": _table_id(referred_schema, referred_table),
                        "referred_columns": referred_columns,
                    }
                )

            tables[current_table_id] = {
                "schema": schema_name,
                "name": table_name,
                "type": "view" if table_name in views else "table",
                "columns": columns,
                "primary_key": primary_key,
                "foreign_keys": foreign_keys,
            }

    return {"database": database_name, "tables": tables}


def discover_all_schemas() -> dict[str, Any]:
    catalog: dict[str, Any] = {}

    for database_name in get_database_names():
        try:
            catalog[database_name] = discover_database_schema(database_name)
        except Exception as exc:
            catalog[database_name] = {
                "database": database_name,
                "tables": {},
                "error": str(exc),
            }

    return catalog


def get_table(catalog: dict[str, Any], database_name: str, table_id: str) -> dict | None:
    database_catalog = catalog.get(database_name, {})
    tables = database_catalog.get("tables", {})

    if table_id in tables:
        return tables[table_id]

    for candidate_id, table in tables.items():
        if table.get("name") == table_id:
            return table | {"id": candidate_id}

    return None


def list_table_ids(catalog: dict[str, Any], database_name: str) -> list[str]:
    return list(catalog.get(database_name, {}).get("tables", {}).keys())


def list_column_names(table: dict[str, Any]) -> list[str]:
    return [column["name"] for column in table.get("columns", [])]


def format_schema_catalog(
    catalog: dict[str, Any],
    database_name: str | None = None,
    table_ids: list[str] | None = None,
    columns_by_table: dict[str, list[str]] | None = None,
) -> str:
    database_names = [database_name] if database_name else list(catalog.keys())
    selected_tables = set(table_ids or [])
    lines: list[str] = []

    for current_database in database_names:
        database_catalog = catalog.get(current_database, {})
        lines.append(f"Database: {current_database}")

        if database_catalog.get("error"):
            lines.append(f"  Error: {database_catalog['error']}")
            continue

        for table_id, table in database_catalog.get("tables", {}).items():
            if selected_tables and table_id not in selected_tables:
                continue

            lines.append(f"  {table['type']}: {table_id}")

            selected_columns = None
            if columns_by_table:
                selected_columns = columns_by_table.get(table_id)

            for column in table.get("columns", []):
                if selected_columns and column["name"] not in selected_columns:
                    continue

                markers = []
                if column.get("primary_key"):
                    markers.append("PK")
                if not column.get("nullable", True):
                    markers.append("NOT NULL")

                marker_text = f" ({', '.join(markers)})" if markers else ""
                lines.append(
                    f"    - {column['name']} {column.get('type', '')}{marker_text}"
                )

            for foreign_key in table.get("foreign_keys", []):
                constrained = ", ".join(foreign_key.get("columns", []))
                referred = ", ".join(foreign_key.get("referred_columns", []))
                lines.append(
                    "    FK: "
                    f"{constrained} -> {foreign_key['referred_table']}({referred})"
                )

    return "\n".join(lines)
