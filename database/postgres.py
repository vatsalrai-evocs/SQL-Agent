from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import quote_plus

from dotenv import load_dotenv
from langchain_community.utilities import SQLDatabase
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

load_dotenv()


@dataclass(frozen=True)
class DatabaseConfig:
    name: str
    uri: str


def _required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def _split_csv(value: str | None) -> list[str]:
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


def _parse_database_urls(value: str) -> dict[str, DatabaseConfig]:
    configs: dict[str, DatabaseConfig] = {}

    for index, item in enumerate(value.split(";"), start=1):
        item = item.strip()
        if not item:
            continue

        if "=" in item:
            name, uri = item.split("=", 1)
            name = name.strip()
            uri = uri.strip()
        else:
            uri = item
            name = uri.rsplit("/", 1)[-1].split("?", 1)[0] or f"db_{index}"

        configs[name] = DatabaseConfig(name=name, uri=uri)

    return configs


def build_database_url(database_name: str | None = None) -> str:
    explicit_url = os.getenv("DATABASE_URL")
    if explicit_url and database_name is None:
        return explicit_url

    user = quote_plus(_required_env("DB_USER"))
    password = quote_plus(_required_env("DB_PASSWORD"))
    host = _required_env("DB_HOST")
    port = os.getenv("DB_PORT", "5432")
    database = database_name or _required_env("DB_NAME")

    return f"postgresql+psycopg2://{user}:{password}@{host}:{port}/{database}"


@lru_cache(maxsize=1)
def get_database_configs() -> dict[str, DatabaseConfig]:
    explicit_urls = os.getenv("DATABASE_URLS")
    if explicit_urls:
        return _parse_database_urls(explicit_urls)

    database_names = _split_csv(os.getenv("DB_NAMES") or os.getenv("DATABASE_NAMES"))
    if not database_names:
        database_names = [_required_env("DB_NAME")]

    return {
        database_name: DatabaseConfig(
            name=database_name,
            uri=build_database_url(database_name),
        )
        for database_name in database_names
    }


def get_database_names() -> list[str]:
    return list(get_database_configs().keys())


def get_default_database_name() -> str:
    configured_default = os.getenv("DB_NAME")
    configs = get_database_configs()

    if configured_default and configured_default in configs:
        return configured_default

    if configured_default and not configs:
        return configured_default

    return next(iter(configs))


def _resolve_database_name(database_name: str | None = None) -> str:
    return database_name or get_default_database_name()


def _database_uri(database_name: str) -> str:
    configs = get_database_configs()
    if database_name in configs:
        return configs[database_name].uri
    return build_database_url(database_name)


@lru_cache(maxsize=32)
def get_engine(database_name: str | None = None) -> Engine:
    resolved_database = _resolve_database_name(database_name)
    return create_engine(_database_uri(resolved_database), pool_pre_ping=True)


@lru_cache(maxsize=32)
def get_db(database_name: str | None = None) -> SQLDatabase:
    resolved_database = _resolve_database_name(database_name)

    with get_engine(resolved_database).connect() as conn:
        print("CURRENT DB:",
          conn.execute(text("SELECT current_database()")).scalar())

        tables = conn.execute(text("""
            SELECT table_schema, table_name
            FROM information_schema.tables
            WHERE table_type='BASE TABLE'
        """))

        print("RAW TABLES:", tables.fetchall())
    db = SQLDatabase(get_engine(resolved_database), sample_rows_in_table_info=3)
    print("TABLES:", db.get_usable_table_names())
    return db


def _serialize_value(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def explain_sql(query: str, database_name: str | None = None) -> None:
    resolved_database = _resolve_database_name(database_name)
    with get_engine(resolved_database).connect() as connection:
        connection.exec_driver_sql(f"EXPLAIN {query}")


def run_sql(query: str, max_rows: int = 100, database_name: str | None = None) -> dict:
    resolved_database = _resolve_database_name(database_name)

    with get_engine(resolved_database).connect() as connection:
        result = connection.exec_driver_sql(query)

        if not result.returns_rows:
            return {
                "database": resolved_database,
                "columns": [],
                "rows": [],
                "row_count": result.rowcount,
                "truncated": False,
            }

        fetched_rows = result.mappings().fetchmany(max_rows + 1)
        rows = fetched_rows[:max_rows]

        return {
            "database": resolved_database,
            "columns": list(result.keys()),
            "rows": [
                {key: _serialize_value(value) for key, value in row.items()}
                for row in rows
            ],
            "row_count": len(rows),
            "truncated": len(fetched_rows) > max_rows,
        }
