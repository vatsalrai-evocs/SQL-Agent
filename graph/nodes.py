from __future__ import annotations

import json
import os
import re

from database.postgres import get_db, run_sql
from llm.model import get_llm
from prompts.sql_prompt import ANSWER_PROMPT, SQL_PROMPT

_WRITE_KEYWORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|GRANT|REVOKE|MERGE|CALL|COPY|VACUUM|ANALYZE|COMMENT|SET|RESET)\b",
    re.IGNORECASE,
)


def _message_text(response) -> str:
    content = getattr(response, "content", response)
    if isinstance(content, str):
        return content
    return str(content)


def _clean_sql(raw_sql: str) -> str:
    sql = raw_sql.strip()
    sql = re.sub(r"^```(?:sql)?\s*", "", sql, flags=re.IGNORECASE)
    sql = re.sub(r"\s*```$", "", sql)
    sql = re.sub(r"^\s*SQL\s*:\s*", "", sql, flags=re.IGNORECASE)
    return sql.strip()


def load_schema(state: dict) -> dict:
    return {"schema": get_db().get_table_info()}


def generate_sql(state: dict) -> dict:
    top_k = os.getenv("SQL_MAX_ROWS", "100")
    prompt = SQL_PROMPT.format(
        schema=state["schema"],
        question=state["question"],
        top_k=top_k,
    )
    response = get_llm().invoke(prompt)

    return {"sql_query": _clean_sql(_message_text(response))}


def validate_sql(state: dict) -> dict:
    query = _clean_sql(state["sql_query"]).strip()
    semicolon_count = query.count(";")

    if semicolon_count > 1 or (semicolon_count == 1 and not query.endswith(";")):
        return {
            "sql_query": query,
            "error": "Only one SQL statement is allowed.",
        }

    query_without_trailing_semicolon = query[:-1].strip() if query.endswith(";") else query

    normalized_query = query_without_trailing_semicolon.lstrip(" (").upper()
    if not (
        normalized_query.startswith("SELECT")
        or normalized_query.startswith("WITH")
    ):
        return {
            "sql_query": query_without_trailing_semicolon,
            "error": "Only read-only SELECT or WITH queries are allowed.",
        }

    if _WRITE_KEYWORDS.search(query_without_trailing_semicolon):
        return {
            "sql_query": query_without_trailing_semicolon,
            "error": "The generated SQL contains a blocked write or admin keyword.",
        }

    return {"sql_query": query_without_trailing_semicolon, "error": ""}


def execute_sql(state: dict) -> dict:
    if state.get("error"):
        return {}

    max_rows = int(os.getenv("SQL_MAX_ROWS", "100"))

    try:
        return {"sql_result": run_sql(state["sql_query"], max_rows=max_rows)}
    except Exception as exc:
        return {"error": f"Database error: {exc}"}


def generate_answer(state: dict) -> dict:
    if state.get("error"):
        return {
            "answer": (
                "I could not safely answer that request from the database.\n\n"
                f"Reason: {state['error']}"
            )
        }

    sql_result = json.dumps(state.get("sql_result", {}), indent=2, default=str)
    prompt = ANSWER_PROMPT.format(
        question=state["question"],
        sql_query=state["sql_query"],
        sql_result=sql_result,
    )
    response = get_llm().invoke(prompt)

    return {"answer": _message_text(response).strip()}
