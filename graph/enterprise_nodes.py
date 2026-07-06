from __future__ import annotations

import json
import os
import re
from collections import deque
from typing import Any

from database.postgres import explain_sql, get_default_database_name, run_sql
from database.schema_discovery import (
    discover_all_schemas,
    format_schema_catalog,
    list_column_names,
    list_table_ids,
)
from llm.model import get_llm
from prompts.enterprise_prompts import (
    COLUMN_SELECTION_PROMPT,
    DOMAIN_UNDERSTANDING_PROMPT,
    ENTERPRISE_SQL_PROMPT,
    INSIGHT_PROMPT,
    TABLE_SELECTION_PROMPT,
)

WRITE_KEYWORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|GRANT|REVOKE|MERGE|CALL|COPY|VACUUM|ANALYZE|COMMENT|SET|RESET)\b",
    re.IGNORECASE,
)
TABLE_REFERENCE_PATTERN = re.compile(
    r"\b(?:FROM|JOIN)\s+([a-zA-Z_][\w]*(?:\.[a-zA-Z_][\w]*)?)",
    re.IGNORECASE,
)
TABLE_ALIAS_PATTERN = re.compile(
    r"\b(?:FROM|JOIN)\s+([a-zA-Z_][\w]*(?:\.[a-zA-Z_][\w]*)?)"
    r"(?:\s+(?:AS\s+)?([a-zA-Z_][\w]*))?",
    re.IGNORECASE,
)
COLUMN_REFERENCE_PATTERN = re.compile(
    r"\b([a-zA-Z_][\w]*)\.([a-zA-Z_][\w]*)\b"
)
JOIN_BLOCK_PATTERN = re.compile(
    r"\bJOIN\s+([a-zA-Z_][\w]*(?:\.[a-zA-Z_][\w]*)?)"
    r"(?:\s+(?:AS\s+)?([a-zA-Z_][\w]*))?\s+ON\s+"
    r"(.+?)(?=\b(?:LEFT|RIGHT|INNER|FULL|JOIN|WHERE|GROUP\s+BY|ORDER\s+BY|LIMIT)\b|$)",
    re.IGNORECASE | re.DOTALL,
)
AGGREGATE_PATTERN = re.compile(r"\b(COUNT|AVG|SUM|MIN|MAX)\s*\(", re.IGNORECASE)
SQL_KEYWORDS = {
    "WHERE",
    "JOIN",
    "LEFT",
    "RIGHT",
    "INNER",
    "FULL",
    "GROUP",
    "ORDER",
    "LIMIT",
    "ON",
}
GREETING_PATTERNS = {
    "hi",
    "hello",
    "hey",
    "good morning",
    "good afternoon",
    "good evening",
}
HELP_TERMS = {"help", "what can you do", "how do i use", "examples"}
DATABASE_TERMS = {
    "show",
    "list",
    "count",
    "average",
    "avg",
    "sum",
    "total",
    "top",
    "highest",
    "lowest",
    "employees",
    "employee",
    "department",
    "salary",
    "attendance",
    "designation",
    "leave",
    "location",
    "performance",
    "project",
    "rating",
}
REPORT_TERMS = {"summary", "report", "department-wise", "breakdown", "analysis"}
BUSINESS_CONCEPTS = {
    "employee": {
        "terms": {"employee", "employees", "staff", "people"},
        "tables": {"employees"},
        "columns": {"employee_id", "first_name", "last_name", "department_id"},
    },
    "department": {
        "terms": {"department", "departments", "team", "teams", "department-wise"},
        "tables": {"departments", "employees"},
        "columns": {"department_id", "department_name"},
    },
    "salary": {
        "terms": {"salary", "pay", "compensation", "average salary"},
        "tables": {"employees"},
        "columns": {"salary"},
    },
    "designation": {
        "terms": {"designation", "designations", "title", "job title", "role"},
        "tables": {"designations", "employees"},
        "columns": {"designation_id", "title", "grade"},
    },
    "location": {
        "terms": {"location", "locations", "city", "state", "country"},
        "tables": {"locations", "employees"},
        "columns": {"location_id", "city", "state", "country"},
    },
    "attendance": {
        "terms": {"attendance", "attendance record", "present", "check in", "check out"},
        "tables": {"attendance", "employees"},
        "columns": {"attendance_id", "employee_id", "attendance_date", "check_in", "check_out"},
    },
    "leave": {
        "terms": {"leave", "leaves", "leave usage", "leave utilization", "time off"},
        "tables": {"leaves", "employees"},
        "columns": {"leave_id", "employee_id", "leave_type", "start_date", "end_date", "status"},
    },
    "performance": {
        "terms": {"performance", "rating", "ratings", "review", "reviews"},
        "tables": {"performance_reviews", "employees"},
        "columns": {"review_id", "employee_id", "rating"},
    },
    "project": {
        "terms": {"project", "projects", "project count"},
        "tables": {"employee_projects", "projects", "employees"},
        "columns": {"employee_id", "project_id", "project_name", "start_date", "end_date"},
    },
    "project_workload": {
        "terms": {"project workload", "workload", "assignments", "active project count"},
        "tables": {"employee_projects", "projects", "employees"},
        "columns": {"employee_id", "project_id", "end_date"},
    },
}
AMBIGUOUS_CONCEPTS = {
    "risk": (
        "I can estimate risk using attendance, performance ratings, leave usage "
        "and project assignments. Would you like me to proceed?"
    )
}


def _message_text(response: Any) -> str:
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


def _parse_json(text: str, fallback: dict) -> dict:
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)

    match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if match:
        cleaned = match.group(0)

    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else fallback
    except json.JSONDecodeError:
        return fallback


def _tokens(value: str) -> set[str]:
    return set(re.findall(r"[a-zA-Z_][a-zA-Z0-9_]*", value.lower()))


def _normalized_question(state: dict) -> str:
    return state.get("question", "").strip().lower()


def _contains_term(text: str, terms: set[str]) -> bool:
    return any(term in text for term in terms)


def _table_name(table_id: str) -> str:
    return table_id.rsplit(".", 1)[-1]


def _tables_by_name(catalog: dict[str, Any], database_name: str) -> dict[str, str]:
    tables = catalog.get(database_name, {}).get("tables", {})
    return {_table_name(table_id): table_id for table_id in tables}


def _columns_for_table(
    catalog: dict[str, Any],
    database_name: str,
    table_id: str,
) -> set[str]:
    table = catalog.get(database_name, {}).get("tables", {}).get(table_id, {})
    return set(list_column_names(table))


def _add_column_if_present(
    catalog: dict[str, Any],
    database_name: str,
    table_id: str,
    column_name: str,
    columns_by_table: dict[str, list[str]],
) -> None:
    if column_name not in _columns_for_table(catalog, database_name, table_id):
        return

    columns_by_table.setdefault(table_id, [])
    if column_name not in columns_by_table[table_id]:
        columns_by_table[table_id].append(column_name)


def _append_unique(values: list[str], value: str) -> None:
    if value not in values:
        values.append(value)


def _debug_event(state: dict, label: str, payload: Any) -> list[dict[str, Any]]:
    logs = list(state.get("debug_logs") or [])
    logs.append({"label": label, "payload": payload})

    if os.getenv("SQL_AGENT_DEBUG", "").lower() in {"1", "true", "yes"}:
        print(f"[sql-agent:{label}] {json.dumps(payload, default=str)}")

    return logs


def _resolve_table_id(
    catalog: dict[str, Any],
    database_name: str,
    table_or_name: str,
) -> str | None:
    tables = catalog.get(database_name, {}).get("tables", {})

    if table_or_name in tables:
        return table_or_name

    if f"public.{table_or_name}" in tables:
        return f"public.{table_or_name}"

    for table_id, table in tables.items():
        if table.get("name") == table_or_name:
            return table_id

    return None


def _table_alias(table_id: str) -> str:
    base_name = _table_name(table_id)
    aliases = {
        "attendance": "a",
        "departments": "d",
        "designations": "des",
        "employee_projects": "ep",
        "employees": "e",
        "leaves": "l",
        "locations": "loc",
        "performance_reviews": "pr",
        "projects": "p",
    }
    return aliases.get(base_name, base_name[:3])


def _merge_columns(
    target: dict[str, list[str]],
    table_id: str,
    columns: list[str],
    catalog: dict[str, Any],
    database_name: str,
) -> None:
    valid_columns = _columns_for_table(catalog, database_name, table_id)
    target.setdefault(table_id, [])

    for column in columns:
        if column in valid_columns:
            _append_unique(target[table_id], column)


def _split_sql_list(value: str) -> list[str]:
    items = []
    current = []
    depth = 0

    for char in value:
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(depth - 1, 0)

        if char == "," and depth == 0:
            item = "".join(current).strip()
            if item:
                items.append(item)
            current = []
            continue

        current.append(char)

    final_item = "".join(current).strip()
    if final_item:
        items.append(final_item)

    return items


def _extract_outer_clause(query: str, start: str, end_patterns: list[str]) -> str:
    start_match = re.search(start, query, flags=re.IGNORECASE | re.DOTALL)
    if not start_match:
        return ""

    start_index = start_match.end()
    end_index = len(query)
    for pattern in end_patterns:
        match = re.search(pattern, query[start_index:], flags=re.IGNORECASE | re.DOTALL)
        if match:
            end_index = min(end_index, start_index + match.start())

    return query[start_index:end_index].strip()


def _normalize_table_reference(
    reference: str,
    approved_tables: set[str],
    cte_names: set[str],
) -> str | None:
    reference = reference.strip('"')
    if reference in cte_names:
        return reference
    if reference in approved_tables:
        return reference

    public_reference = f"public.{reference}"
    if public_reference in approved_tables:
        return public_reference

    return None


def _score_table(question: str, table_id: str, table: dict) -> int:
    question_tokens = _tokens(question)
    table_tokens = _tokens(table_id.replace(".", " "))

    column_tokens = set()
    for column in table.get("columns", []):
        column_tokens.update(_tokens(column["name"].replace("_", " ")))

    score = len(question_tokens & table_tokens) * 3
    score += len(question_tokens & column_tokens)
    return score


def _fallback_domain(catalog: dict[str, Any]) -> dict:
    joined_names = " ".join(
        " ".join(database_catalog.get("tables", {}).keys())
        for database_catalog in catalog.values()
    ).lower()

    domain_keywords = {
        "sales": {"sales", "customer", "order", "invoice", "product", "revenue"},
        "hr": {"employee", "department", "salary", "attendance", "leave", "hr"},
        "finance": {"account", "payment", "ledger", "expense", "budget"},
        "operations": {"inventory", "shipment", "supplier", "warehouse"},
    }

    best_domain = "general business"
    best_score = 0
    for domain, keywords in domain_keywords.items():
        score = sum(1 for keyword in keywords if keyword in joined_names)
        if score > best_score:
            best_domain = domain
            best_score = score

    return {
        "primary_domain": best_domain,
        "databases": {},
        "notes": "Heuristic domain inference was used.",
    }


def _fallback_table_selection(catalog: dict[str, Any], question: str) -> tuple[str, list[str]]:
    best_database = get_default_database_name()
    scored_tables: list[tuple[int, str, str]] = []

    for database_name, database_catalog in catalog.items():
        for table_id, table in database_catalog.get("tables", {}).items():
            scored_tables.append(
                (_score_table(question, table_id, table), database_name, table_id)
            )

    scored_tables.sort(reverse=True)

    if scored_tables and scored_tables[0][0] > 0:
        best_database = scored_tables[0][1]
        tables = [
            table_id
            for score, database_name, table_id in scored_tables
            if database_name == best_database and score > 0
        ][:6]
        return best_database, tables

    tables = list_table_ids(catalog, best_database)
    return best_database, tables[:6]


def _valid_table_selection(
    catalog: dict[str, Any],
    database_name: str,
    table_ids: list[str],
) -> list[str]:
    valid_tables = set(list_table_ids(catalog, database_name))
    return [table_id for table_id in table_ids if table_id in valid_tables]


def _fallback_column_selection(
    catalog: dict[str, Any],
    database_name: str,
    table_ids: list[str],
) -> dict[str, list[str]]:
    tables = catalog.get(database_name, {}).get("tables", {})
    return {
        table_id: list_column_names(tables[table_id])
        for table_id in table_ids
        if table_id in tables
    }


def _valid_column_selection(
    catalog: dict[str, Any],
    database_name: str,
    requested_columns: dict[str, list[str]],
    table_ids: list[str],
) -> dict[str, list[str]]:
    tables = catalog.get(database_name, {}).get("tables", {})
    selected: dict[str, list[str]] = {}

    for table_id in table_ids:
        table = tables.get(table_id)
        if not table:
            continue

        valid_columns = set(list_column_names(table))
        requested = requested_columns.get(table_id, [])
        filtered = [column for column in requested if column in valid_columns]

        for column in table.get("columns", []):
            if column.get("primary_key") and column["name"] not in filtered:
                filtered.append(column["name"])

        for foreign_key in table.get("foreign_keys", []):
            for column in foreign_key.get("columns", []):
                if column in valid_columns and column not in filtered:
                    filtered.append(column)

        selected[table_id] = filtered or list_column_names(table)

    return selected


def _validate_sql_safety(query: str) -> list[str]:
    errors: list[str] = []
    semicolon_count = query.count(";")

    if semicolon_count > 1 or (semicolon_count == 1 and not query.endswith(";")):
        errors.append("Only one SQL statement is allowed.")

    query_without_trailing_semicolon = query[:-1].strip() if query.endswith(";") else query
    normalized_query = query_without_trailing_semicolon.lstrip(" (").upper()

    if not (
        normalized_query.startswith("SELECT")
        or normalized_query.startswith("WITH")
    ):
        errors.append("Only read-only SELECT or WITH queries are allowed.")

    if WRITE_KEYWORDS.search(query_without_trailing_semicolon):
        errors.append("The SQL contains a blocked write or admin keyword.")

    return errors


def _extract_table_references(query: str) -> list[str]:
    references = []
    for match in TABLE_REFERENCE_PATTERN.finditer(query):
        reference = match.group(1).strip('"')
        if reference.upper() not in {"SELECT", "WITH"}:
            references.append(reference)
    return references


def _extract_cte_names(query: str) -> set[str]:
    if not query.lstrip().upper().startswith("WITH"):
        return set()

    return {
        match.group(1)
        for match in re.finditer(
            r"(?:WITH|,)\s+([a-zA-Z_][\w]*)\s+AS\s*\(",
            query,
            flags=re.IGNORECASE,
        )
    }


def _extract_alias_map(
    query: str,
    approved_tables: set[str],
    cte_names: set[str],
) -> dict[str, str]:
    aliases: dict[str, str] = {}

    for match in TABLE_ALIAS_PATTERN.finditer(query):
        reference = match.group(1).strip('"')
        alias = match.group(2)
        normalized_table = _normalize_table_reference(reference, approved_tables, cte_names)

        if not normalized_table:
            continue

        alias_name = alias if alias and alias.upper() not in SQL_KEYWORDS else None
        alias_name = alias_name or _table_name(normalized_table)
        aliases[alias_name] = normalized_table
        aliases[_table_name(normalized_table)] = normalized_table

    return aliases


def _allowed_join_pairs(join_plan: dict[str, Any]) -> set[tuple[str, str, str, str]]:
    allowed: set[tuple[str, str, str, str]] = set()

    for join in join_plan.get("joins", []):
        from_table = join["from_table"]
        from_column = join["from_column"]
        to_table = join["to_table"]
        to_column = join["to_column"]
        allowed.add((from_table, from_column, to_table, to_column))
        allowed.add((to_table, to_column, from_table, from_column))

    return allowed


def _validate_column_references(
    query: str,
    alias_map: dict[str, str],
    approved_columns: dict[str, list[str]],
) -> list[str]:
    errors = []

    for alias, column in COLUMN_REFERENCE_PATTERN.findall(query):
        table_id = alias_map.get(alias)
        if not table_id:
            continue

        if table_id not in approved_columns:
            continue

        if column not in approved_columns.get(table_id, []):
            errors.append(f"Column is not approved: {alias}.{column}")

    return errors


def _validate_join_predicates(
    query: str,
    alias_map: dict[str, str],
    join_plan: dict[str, Any],
    cte_names: set[str],
) -> list[str]:
    errors = []
    allowed_pairs = _allowed_join_pairs(join_plan)

    for match in JOIN_BLOCK_PATTERN.finditer(query):
        reference = match.group(1).strip('"')
        alias = match.group(2) or _table_name(reference)
        on_clause = match.group(3)
        joined_table = alias_map.get(alias)

        if reference in cte_names or joined_table in cte_names:
            continue

        if not joined_table:
            continue

        predicate_matches = re.findall(
            r"([a-zA-Z_][\w]*)\.([a-zA-Z_][\w]*)\s*=\s*([a-zA-Z_][\w]*)\.([a-zA-Z_][\w]*)",
            on_clause,
            flags=re.IGNORECASE,
        )
        if not predicate_matches:
            errors.append(f"JOIN for {reference} does not contain an equality predicate.")
            continue

        has_allowed_predicate = False
        for left_alias, left_column, right_alias, right_column in predicate_matches:
            left_table = alias_map.get(left_alias)
            right_table = alias_map.get(right_alias)
            if not left_table or not right_table:
                continue

            if (left_table, left_column, right_table, right_column) in allowed_pairs:
                has_allowed_predicate = True
                break

        if not has_allowed_predicate:
            errors.append(f"JOIN predicate for {reference} is not in the FK join plan.")

    return errors


def _validate_group_by(query: str, sql_blueprint: dict[str, Any]) -> list[str]:
    errors = []

    if not AGGREGATE_PATTERN.search(query):
        return errors

    group_by_clause = _extract_outer_clause(
        query,
        r"\bGROUP\s+BY\b",
        [r"\bORDER\s+BY\b", r"\bLIMIT\b"],
    )
    if sql_blueprint.get("grouping") and not group_by_clause:
        return ["Aggregate query is missing GROUP BY for planned dimensions."]

    group_by_columns = set()
    for item in _split_sql_list(group_by_clause):
        match = COLUMN_REFERENCE_PATTERN.search(item)
        if match:
            group_by_columns.add(match.group(2))

    for dimension in sql_blueprint.get("dimensions", []):
        column = dimension.get("column")
        if column and group_by_columns and column not in group_by_columns:
            errors.append(f"Planned dimension is missing from GROUP BY: {column}")

    return errors


def intent_classification_node(state: dict) -> dict:
    question = _normalized_question(state)

    if question in GREETING_PATTERNS or (
        len(question.split()) <= 3 and _contains_term(question, GREETING_PATTERNS)
    ):
        return {
            "intent": "greeting",
            "requires_sql": False,
            "answer": "Hi. Ask me anything about the HRMS database when you're ready.",
        }

    if _contains_term(question, HELP_TERMS):
        return {
            "intent": "help",
            "requires_sql": False,
            "answer": (
                "You can ask for HRMS data such as employee lists, department summaries, "
                "attendance patterns, leave usage, project assignments, and performance ratings."
            ),
        }

    if _contains_term(question, REPORT_TERMS):
        return {"intent": "report_request", "requires_sql": True}

    if _contains_term(question, DATABASE_TERMS):
        return {"intent": "database_query", "requires_sql": True}

    return {
        "intent": "general_conversation",
        "requires_sql": False,
        "answer": "I can help with HRMS database questions. Ask me for employees, departments, attendance, leaves, projects, or performance data.",
    }


def conversation_response_node(state: dict) -> dict:
    if state.get("answer"):
        return {
            "answer": state["answer"],
            "sql_query": "",
            "sql_result": {},
        }

    return {
        "answer": "I can help with HRMS database questions.",
        "sql_query": "",
        "sql_result": {},
    }


def schema_discovery_node(state: dict) -> dict:
    catalog = discover_all_schemas()
    return {
        "schemas": catalog,
        "schema": format_schema_catalog(catalog),
    }


def domain_understanding_node(state: dict) -> dict:
    fallback = _fallback_domain(state["schemas"])
    prompt = DOMAIN_UNDERSTANDING_PROMPT.format(schema_catalog=state["schema"])

    try:
        response = get_llm().invoke(prompt)
        domain_context = _parse_json(_message_text(response), fallback)
    except Exception:
        domain_context = fallback

    return {"domain_context": domain_context}


def relationship_discovery_node(state: dict) -> dict:
    relationship_graph: dict[str, Any] = {"edges": [], "by_table": {}}

    for database_name, database_catalog in state.get("schemas", {}).items():
        for table_id, table in database_catalog.get("tables", {}).items():
            source = f"{database_name}.{table_id}"
            relationship_graph["by_table"].setdefault(source, [])

            for foreign_key in table.get("foreign_keys", []):
                target_table = foreign_key.get("referred_table", "")
                target = f"{database_name}.{target_table}"
                edge = {
                    "database": database_name,
                    "from_table": table_id,
                    "from_columns": foreign_key.get("columns", []),
                    "to_table": target_table,
                    "to_columns": foreign_key.get("referred_columns", []),
                    "join": (
                        f"{table_id}.{', '.join(foreign_key.get('columns', []))} = "
                        f"{target_table}.{', '.join(foreign_key.get('referred_columns', []))}"
                    ),
                }
                relationship_graph["edges"].append(edge)
                relationship_graph["by_table"].setdefault(source, []).append(edge)
                relationship_graph["by_table"].setdefault(target, []).append(edge)

    return {"relationship_graph": relationship_graph}


def business_concept_mapping_node(state: dict) -> dict:
    question = _normalized_question(state)
    catalog = state["schemas"]
    mapped_tables: list[str] = []
    mapped_columns: dict[str, list[str]] = {}
    concepts: dict[str, Any] = {}
    ambiguous = []

    for concept in AMBIGUOUS_CONCEPTS:
        if concept in question:
            ambiguous.append(concept)

    for database_name in catalog:
        table_lookup = _tables_by_name(catalog, database_name)

        for concept, definition in BUSINESS_CONCEPTS.items():
            if not _contains_term(question, definition["terms"]):
                continue

            concept_tables = []
            concept_columns: dict[str, list[str]] = {}

            for table_name in definition["tables"]:
                table_id = table_lookup.get(table_name)
                if not table_id:
                    continue

                _append_unique(mapped_tables, table_id)
                _append_unique(concept_tables, table_id)

                for column_name in definition["columns"]:
                    _add_column_if_present(
                        catalog,
                        database_name,
                        table_id,
                        column_name,
                        mapped_columns,
                    )
                    if column_name in _columns_for_table(catalog, database_name, table_id):
                        concept_columns.setdefault(table_id, [])
                        _append_unique(concept_columns[table_id], column_name)

            if concept_tables:
                concepts[concept] = {
                    "tables": concept_tables,
                    "columns": concept_columns,
                }

    return {
        "concept_mapping": {
            "concepts": concepts,
            "tables": mapped_tables,
            "columns": mapped_columns,
            "ambiguous_concepts": ambiguous,
        }
    }


def analytics_planning_node(state: dict) -> dict:
    question = _normalized_question(state)
    concept_mapping = state.get("concept_mapping", {})
    plan = {
        "dimensions": [],
        "metrics": [],
        "aggregations": [],
        "group_by": [],
        "filters": [],
        "tables": list(concept_mapping.get("tables", [])),
        "columns": dict(concept_mapping.get("columns", {})),
        "requires_aggregation": False,
    }

    def add_metric(name: str, aggregation: str, table: str, column: str) -> None:
        metric = {
            "name": name,
            "aggregation": aggregation,
            "table": table,
            "column": column,
        }
        if metric not in plan["metrics"]:
            plan["metrics"].append(metric)
        if aggregation not in plan["aggregations"]:
            plan["aggregations"].append(aggregation)
        _append_unique(plan["tables"], table)
        plan["columns"].setdefault(table, [])
        _append_unique(plan["columns"][table], column)
        plan["requires_aggregation"] = True

    department_tables = [
        table for table in plan["tables"] if _table_name(table) == "departments"
    ]
    employee_tables = [
        table for table in plan["tables"] if _table_name(table) == "employees"
    ]

    if "department" in question or "team" in question or "department-wise" in question:
        department_table = department_tables[0] if department_tables else "public.departments"
        dimension = {
            "name": "department",
            "table": department_table,
            "column": "department_name",
        }
        plan["dimensions"].append(dimension)
        plan["group_by"].append(f"{department_table}.department_name")
        _append_unique(plan["tables"], department_table)
        plan["columns"].setdefault(department_table, [])
        _append_unique(plan["columns"][department_table], "department_id")
        _append_unique(plan["columns"][department_table], "department_name")

    employee_table = employee_tables[0] if employee_tables else "public.employees"

    if "employee" in question or "employees" in question or "staff" in question:
        add_metric("employee_count", "COUNT_DISTINCT", employee_table, "employee_id")

    if "salary" in question or "pay" in question:
        add_metric("average_salary", "AVG", employee_table, "salary")

    if "performance" in question or "rating" in question:
        add_metric("average_rating", "AVG", "public.performance_reviews", "rating")

    if "attendance" in question:
        add_metric("attendance_count", "COUNT", "public.attendance", "attendance_id")

    if "leave" in question:
        add_metric("leave_count", "COUNT", "public.leaves", "leave_id")

    if "project" in question or "workload" in question:
        add_metric("project_count", "COUNT_DISTINCT", "public.employee_projects", "project_id")

    if (
        "below-average performance" in question
        or "below average performance" in question
        or "below-average rating" in question
        or "below average rating" in question
        or "below-average ratings" in question
        or "below average ratings" in question
    ):
        plan["filters"].append("rating below database average")

    if (
        "above-average leave" in question
        or "above average leave" in question
        or "above-average leaves" in question
        or "above average leaves" in question
    ):
        plan["filters"].append("leave usage above database average")

    if "below-average attendance" in question or "below average attendance" in question:
        plan["filters"].append("attendance below database average")

    return {
        "analytics_plan": plan,
        "debug_logs": _debug_event(state, "analytics_plan", plan),
    }


def ambiguity_detection_node(state: dict) -> dict:
    concept_mapping = state.get("concept_mapping", {})
    ambiguous = concept_mapping.get("ambiguous_concepts", [])

    if ambiguous:
        concept = ambiguous[0]
        return {
            "ambiguity_detected": True,
            "requires_clarification": True,
            "answer": AMBIGUOUS_CONCEPTS.get(
                concept,
                "I need clarification before querying the database.",
            ),
            "sql_query": "",
            "sql_result": {},
        }

    if state.get("requires_sql") and not concept_mapping.get("tables"):
        return {
            "ambiguity_detected": True,
            "requires_clarification": True,
            "answer": "I could not map that request safely to the HRMS schema. Please mention the employee, department, attendance, leave, project, or performance data you want.",
            "sql_query": "",
            "sql_result": {},
        }

    return {"ambiguity_detected": False, "requires_clarification": False}


def sql_blueprint_node(state: dict) -> dict:
    question = _normalized_question(state)
    analytics_plan = state.get("analytics_plan", {})
    concept_mapping = state.get("concept_mapping", {})

    employee_primary = (
        question.startswith("show")
        and ("employee" in question or "employees" in question)
    ) or question.startswith("identify employees")

    if not employee_primary and (
        "department-wise" in question
        or question.startswith("which department")
        or question.startswith("what department")
    ):
        primary_entity = "department"
        primary_table = "public.departments"
    else:
        primary_entity = "employee"
        primary_table = "public.employees"

    dimensions = list(analytics_plan.get("dimensions", []))
    metrics = list(analytics_plan.get("metrics", []))
    filters = list(analytics_plan.get("filters", []))
    grouping = list(analytics_plan.get("group_by", []))
    ordering: list[dict[str, str]] = []
    limit = None

    top_match = re.search(r"\btop\s+(\d+)\b", question)
    if top_match:
        limit = int(top_match.group(1))
    elif "highest" in question or "lowest" in question:
        limit = 1

    if "highest average salary" in question:
        ordering.append({"metric": "average_salary", "direction": "DESC"})
    elif "lowest average salary" in question:
        ordering.append({"metric": "average_salary", "direction": "ASC"})
    elif "project count" in question or "projects" in question:
        ordering.append({"metric": "project_count", "direction": "DESC"})

    if "active project" in question or "active projects" in question:
        filters.append("active projects only: projects.end_date IS NULL OR projects.end_date >= CURRENT_DATE")

    requested_columns = []
    if "department name" in question or "department" in question:
        requested_columns.append(
            {"table": "public.departments", "column": "department_name"}
        )
    if "designation" in question:
        requested_columns.append({"table": "public.designations", "column": "title"})
    if "location" in question:
        requested_columns.extend(
            [
                {"table": "public.locations", "column": "city"},
                {"table": "public.locations", "column": "state"},
                {"table": "public.locations", "column": "country"},
            ]
        )
    if "employee" in question or "employees" in question:
        requested_columns.extend(
            [
                {"table": "public.employees", "column": "employee_id"},
                {"table": "public.employees", "column": "first_name"},
                {"table": "public.employees", "column": "last_name"},
            ]
        )

    if primary_entity == "employee" and metrics:
        for group_column in [
            "public.employees.employee_id",
            "public.employees.first_name",
            "public.employees.last_name",
        ]:
            _append_unique(grouping, group_column)

        for requested_column in requested_columns:
            table_id = requested_column["table"]
            column = requested_column["column"]
            if table_id != "public.employees":
                _append_unique(grouping, f"{table_id}.{column}")

    blueprint = {
        "primary_entity": primary_entity,
        "primary_table": primary_table,
        "dimensions": dimensions,
        "requested_columns": requested_columns,
        "metrics": metrics,
        "filters": filters,
        "aggregations": list(analytics_plan.get("aggregations", [])),
        "grouping": grouping,
        "ordering": ordering,
        "limit": limit,
        "tables": list(concept_mapping.get("tables", [])),
        "columns": dict(concept_mapping.get("columns", {})),
        "requires_aggregation": bool(analytics_plan.get("requires_aggregation")),
    }

    return {
        "sql_blueprint": blueprint,
        "debug_logs": _debug_event(state, "sql_blueprint", blueprint),
    }


def deterministic_schema_selection_node(state: dict) -> dict:
    catalog = state["schemas"]
    database_name = get_default_database_name()
    if database_name not in catalog:
        database_name = next(iter(catalog))

    blueprint = state.get("sql_blueprint", {})
    table_candidates: list[str] = []
    columns_by_table: dict[str, list[str]] = {}

    for table_id in state.get("concept_mapping", {}).get("tables", []):
        _append_unique(table_candidates, table_id)
    for table_id in state.get("analytics_plan", {}).get("tables", []):
        _append_unique(table_candidates, table_id)
    for table_id in blueprint.get("tables", []):
        _append_unique(table_candidates, table_id)

    primary_table = blueprint.get("primary_table")
    if primary_table:
        _append_unique(table_candidates, primary_table)

    for dimension in blueprint.get("dimensions", []):
        table_id = dimension.get("table")
        column = dimension.get("column")
        if table_id:
            _append_unique(table_candidates, table_id)
            if column:
                _merge_columns(
                    columns_by_table,
                    table_id,
                    [column],
                    catalog,
                    database_name,
                )

    for requested_column in blueprint.get("requested_columns", []):
        table_id = requested_column.get("table")
        column = requested_column.get("column")
        if table_id:
            _append_unique(table_candidates, table_id)
            if column:
                _merge_columns(
                    columns_by_table,
                    table_id,
                    [column],
                    catalog,
                    database_name,
                )

    for metric in blueprint.get("metrics", []):
        table_id = metric.get("table")
        column = metric.get("column")
        if table_id:
            _append_unique(table_candidates, table_id)
            if column:
                _merge_columns(
                    columns_by_table,
                    table_id,
                    [column],
                    catalog,
                    database_name,
                )

    for table_id, columns in state.get("concept_mapping", {}).get("columns", {}).items():
        _append_unique(table_candidates, table_id)
        _merge_columns(columns_by_table, table_id, columns, catalog, database_name)

    for table_id, columns in state.get("analytics_plan", {}).get("columns", {}).items():
        _append_unique(table_candidates, table_id)
        _merge_columns(columns_by_table, table_id, columns, catalog, database_name)

    valid_tables = []
    for table_id in table_candidates:
        resolved = _resolve_table_id(catalog, database_name, table_id)
        if resolved:
            _append_unique(valid_tables, resolved)

    if not valid_tables:
        _, fallback_tables = _fallback_table_selection(catalog, state["question"])
        valid_tables = fallback_tables

    valid_columns = _valid_column_selection(
        catalog,
        database_name,
        columns_by_table,
        valid_tables,
    )

    return {
        "selected_database": database_name,
        "relevant_tables": valid_tables,
        "relevant_columns": valid_columns,
        "table_selection_reason": "Deterministic concept and blueprint selection.",
        "column_selection_reason": "Deterministic concept and blueprint selection.",
        "debug_logs": _debug_event(
            state,
            "deterministic_schema_selection",
            {"tables": valid_tables, "columns": valid_columns},
        ),
    }


def _relationship_edges_for_database(state: dict, database_name: str) -> list[dict[str, Any]]:
    return [
        edge
        for edge in state.get("relationship_graph", {}).get("edges", [])
        if edge.get("database") == database_name
    ]


def _build_relationship_adjacency(
    edges: list[dict[str, Any]],
) -> dict[str, list[tuple[str, dict[str, Any]]]]:
    adjacency: dict[str, list[tuple[str, dict[str, Any]]]] = {}

    for edge in edges:
        from_table = edge["from_table"]
        to_table = edge["to_table"]
        adjacency.setdefault(from_table, []).append((to_table, edge))
        adjacency.setdefault(to_table, []).append((from_table, edge))

    return adjacency


def _find_join_path(
    adjacency: dict[str, list[tuple[str, dict[str, Any]]]],
    start_table: str,
    target_table: str,
) -> list[dict[str, Any]]:
    if start_table == target_table:
        return []

    queue = deque([(start_table, [])])
    visited = {start_table}

    while queue:
        current_table, path = queue.popleft()

        for next_table, edge in adjacency.get(current_table, []):
            if next_table in visited:
                continue

            next_path = [*path, edge]
            if next_table == target_table:
                return next_path

            visited.add(next_table)
            queue.append((next_table, next_path))

    return []


def join_planner_node(state: dict) -> dict:
    database_name = state["selected_database"]
    blueprint = state.get("sql_blueprint", {})
    required_tables = list(state.get("relevant_tables", []))
    primary_table = _resolve_table_id(
        state["schemas"],
        database_name,
        blueprint.get("primary_table") or "public.employees",
    )

    if not primary_table or primary_table not in required_tables:
        primary_table = required_tables[0] if required_tables else "public.employees"

    edges = _relationship_edges_for_database(state, database_name)
    adjacency = _build_relationship_adjacency(edges)
    planned_edges: list[dict[str, Any]] = []
    join_errors = []

    for table_id in required_tables:
        path = _find_join_path(adjacency, primary_table, table_id)
        if table_id == primary_table:
            continue
        if not path:
            join_errors.append(f"No FK join path from {primary_table} to {table_id}.")
            continue

        for edge in path:
            if edge not in planned_edges:
                planned_edges.append(edge)
            _append_unique(required_tables, edge["from_table"])
            _append_unique(required_tables, edge["to_table"])

    join_plan = {
        "primary_table": primary_table,
        "required_tables": required_tables,
        "aliases": {table_id: _table_alias(table_id) for table_id in required_tables},
        "joins": [],
        "errors": join_errors,
    }

    for edge in planned_edges:
        from_column = edge.get("from_columns", [""])[0]
        to_column = edge.get("to_columns", [""])[0]
        from_table = edge["from_table"]
        to_table = edge["to_table"]
        from_alias = join_plan["aliases"][from_table]
        to_alias = join_plan["aliases"][to_table]

        join_plan["joins"].append(
            {
                "from_table": from_table,
                "from_column": from_column,
                "to_table": to_table,
                "to_column": to_column,
                "from_alias": from_alias,
                "to_alias": to_alias,
                "predicate": f"{from_alias}.{from_column} = {to_alias}.{to_column}",
                "join_type": "LEFT JOIN",
            }
        )

    seen_tables = {primary_table}
    from_parts = [f"{primary_table} {join_plan['aliases'][primary_table]}"]
    for join in join_plan["joins"]:
        from_table = join["from_table"]
        to_table = join["to_table"]

        if from_table in seen_tables and to_table not in seen_tables:
            table_to_join = to_table
        elif to_table in seen_tables and from_table not in seen_tables:
            table_to_join = from_table
        elif from_table not in seen_tables:
            table_to_join = from_table
        else:
            continue

        seen_tables.add(table_to_join)
        from_parts.append(
            f"{join['join_type']} {table_to_join} "
            f"{join_plan['aliases'][table_to_join]} ON {join['predicate']}"
        )

    join_plan["canonical_from_clause"] = " ".join(from_parts)

    relevant_columns = dict(state.get("relevant_columns", {}))
    for join in join_plan["joins"]:
        _merge_columns(
            relevant_columns,
            join["from_table"],
            [join["from_column"]],
            state["schemas"],
            database_name,
        )
        _merge_columns(
            relevant_columns,
            join["to_table"],
            [join["to_column"]],
            state["schemas"],
            database_name,
        )

    return {
        "join_plan": join_plan,
        "relevant_tables": required_tables,
        "relevant_columns": relevant_columns,
        "debug_logs": _debug_event(state, "join_plan", join_plan),
    }


def relevant_table_selection_node(state: dict) -> dict:
    catalog = state["schemas"]
    heuristic_database, heuristic_tables = _fallback_table_selection(
        catalog,
        state["question"],
    )
    fallback_database = heuristic_database
    fallback_tables = heuristic_tables
    grounded_tables = list(state.get("concept_mapping", {}).get("tables", []))
    for table_id in state.get("analytics_plan", {}).get("tables", []):
        _append_unique(grounded_tables, table_id)

    if grounded_tables:
        grounded_valid_tables = _valid_table_selection(
            catalog,
            fallback_database,
            grounded_tables,
        )
        if grounded_valid_tables:
            fallback_tables = grounded_valid_tables

    fallback = {
        "database": fallback_database,
        "tables": fallback_tables,
        "reason": "Heuristic table matching was used.",
    }
    prompt = TABLE_SELECTION_PROMPT.format(
        domain_context=json.dumps(state.get("domain_context", {}), default=str),
        concept_mapping=json.dumps(state.get("concept_mapping", {}), default=str),
        analytics_plan=json.dumps(state.get("analytics_plan", {}), default=str),
        schema_catalog=state["schema"],
        question=state["question"],
    )

    try:
        response = get_llm().invoke(prompt)
        parsed = _parse_json(_message_text(response), fallback)
    except Exception:
        parsed = fallback

    database_name = parsed.get("database") or fallback_database
    if database_name not in catalog:
        database_name = fallback_database

    table_ids = parsed.get("tables") or []
    table_ids = _valid_table_selection(catalog, database_name, table_ids)

    if not table_ids:
        database_name = fallback_database
        table_ids = fallback_tables or heuristic_tables

    return {
        "selected_database": database_name,
        "relevant_tables": table_ids,
        "table_selection_reason": parsed.get("reason", ""),
    }


def relevant_column_selection_node(state: dict) -> dict:
    selected_schema = format_schema_catalog(
        state["schemas"],
        database_name=state["selected_database"],
        table_ids=state["relevant_tables"],
    )
    fallback_columns = _fallback_column_selection(
        state["schemas"],
        state["selected_database"],
        state["relevant_tables"],
    )
    for table_id, columns in state.get("concept_mapping", {}).get("columns", {}).items():
        fallback_columns.setdefault(table_id, [])
        for column in columns:
            _append_unique(fallback_columns[table_id], column)
    for table_id, columns in state.get("analytics_plan", {}).get("columns", {}).items():
        fallback_columns.setdefault(table_id, [])
        for column in columns:
            _append_unique(fallback_columns[table_id], column)

    fallback = {
        "columns": fallback_columns,
        "reason": "All columns from selected tables were used.",
    }
    prompt = COLUMN_SELECTION_PROMPT.format(
        database=state["selected_database"],
        concept_mapping=json.dumps(state.get("concept_mapping", {}), default=str),
        analytics_plan=json.dumps(state.get("analytics_plan", {}), default=str),
        selected_schema=selected_schema,
        question=state["question"],
    )

    try:
        response = get_llm().invoke(prompt)
        parsed = _parse_json(_message_text(response), fallback)
    except Exception:
        parsed = fallback

    selected_columns = _valid_column_selection(
        state["schemas"],
        state["selected_database"],
        parsed.get("columns", {}),
        state["relevant_tables"],
    )

    return {
        "relevant_columns": selected_columns,
        "column_selection_reason": parsed.get("reason", ""),
        "selected_schema": format_schema_catalog(
            state["schemas"],
            database_name=state["selected_database"],
            table_ids=state["relevant_tables"],
            columns_by_table=selected_columns,
        ),
    }


def schema_grounding_node(state: dict) -> dict:
    catalog = state["schemas"]
    database_name = state["selected_database"]
    valid_tables = set(list_table_ids(catalog, database_name))
    approved_tables = [
        table_id for table_id in state.get("relevant_tables", []) if table_id in valid_tables
    ]
    grounding_errors = []

    if not approved_tables:
        grounding_errors.append("No selected tables exist in the discovered schema.")

    approved_columns: dict[str, list[str]] = {}
    for table_id in approved_tables:
        valid_columns = _columns_for_table(catalog, database_name, table_id)
        requested_columns = state.get("relevant_columns", {}).get(table_id, [])
        approved_columns[table_id] = [
            column for column in requested_columns if column in valid_columns
        ]

        if not approved_columns[table_id]:
            approved_columns[table_id] = list_column_names(
                catalog[database_name]["tables"][table_id]
            )

    hallucinated_tables = [
        table_id for table_id in state.get("relevant_tables", []) if table_id not in valid_tables
    ]
    if hallucinated_tables:
        grounding_errors.append(
            "Dropped hallucinated tables: " + ", ".join(hallucinated_tables)
        )

    join_errors = state.get("join_plan", {}).get("errors", [])
    grounding_errors.extend(join_errors)

    confidence = (
        1.0
        if approved_tables and not state.get("ambiguity_detected") and not join_errors
        else 0.0
    )
    threshold = float(os.getenv("SQL_CONFIDENCE_THRESHOLD", "0.65"))
    error = ""

    if confidence < threshold:
        error = "SQL confidence is below the execution threshold."
        grounding_errors.append(error)

    return {
        "approved_tables": approved_tables,
        "approved_columns": approved_columns,
        "grounding_confidence": confidence,
        "grounding_errors": grounding_errors,
        "selected_schema": format_schema_catalog(
            catalog,
            database_name=database_name,
            table_ids=approved_tables,
            columns_by_table=approved_columns,
        ),
        "error": error,
    }


def sql_generation_node(state: dict) -> dict:
    top_k = os.getenv("SQL_MAX_ROWS", "100")
    previous_sql = "\n".join(state.get("attempted_sql", [])) or "None"
    retry_feedback = state.get("retry_feedback") or "None"
    prompt = ENTERPRISE_SQL_PROMPT.format(
        database=state["selected_database"],
        domain_context=json.dumps(state.get("domain_context", {}), default=str),
        concept_mapping=json.dumps(state.get("concept_mapping", {}), default=str),
        analytics_plan=json.dumps(state.get("analytics_plan", {}), default=str),
        sql_blueprint=json.dumps(state.get("sql_blueprint", {}), default=str),
        relationship_graph=json.dumps(state.get("relationship_graph", {}), default=str),
        join_plan=json.dumps(state.get("join_plan", {}), default=str),
        selected_schema=state["selected_schema"],
        question=state["question"],
        previous_sql=previous_sql,
        retry_feedback=retry_feedback,
        top_k=top_k,
    )
    response = get_llm().invoke(prompt)
    sql_query = _clean_sql(_message_text(response))

    return {
        "sql_query": sql_query,
        "error": "",
        "retry_feedback": "",
        "debug_logs": _debug_event(state, "generated_sql", sql_query),
    }


def sql_validation_node(state: dict) -> dict:
    query = _clean_sql(state["sql_query"])
    validation_errors = _validate_sql_safety(query)
    query_without_trailing_semicolon = query[:-1].strip() if query.endswith(";") else query
    validation_report: dict[str, Any] = {
        "table_references": [],
        "column_errors": [],
        "join_errors": [],
        "aggregation_errors": [],
        "safety_errors": list(validation_errors),
        "postgres_explain": "not_run",
    }

    confidence = float(state.get("grounding_confidence", 0))
    threshold = float(os.getenv("SQL_CONFIDENCE_THRESHOLD", "0.65"))
    if confidence < threshold:
        validation_errors.append("SQL confidence is below the execution threshold.")

    if state.get("ambiguity_detected"):
        validation_errors.append("Ambiguity exists; SQL execution is blocked.")

    valid_tables = set(state.get("approved_tables") or state.get("relevant_tables", []))
    cte_names = _extract_cte_names(query_without_trailing_semicolon)
    alias_map = _extract_alias_map(query_without_trailing_semicolon, valid_tables, cte_names)
    table_references = _extract_table_references(query_without_trailing_semicolon)
    validation_report["table_references"] = table_references
    unknown_tables = [
        table_reference
        for table_reference in table_references
        if table_reference not in valid_tables
        and f"public.{table_reference}" not in valid_tables
        and table_reference not in cte_names
    ]

    if unknown_tables:
        validation_errors.append(
            "SQL references tables outside the selected schema: "
            + ", ".join(sorted(set(unknown_tables)))
        )

    column_errors = _validate_column_references(
        query_without_trailing_semicolon,
        alias_map,
        state.get("approved_columns", {}),
    )
    validation_report["column_errors"] = column_errors
    validation_errors.extend(column_errors)

    join_errors = _validate_join_predicates(
        query_without_trailing_semicolon,
        alias_map,
        state.get("join_plan", {}),
        cte_names,
    )
    validation_report["join_errors"] = join_errors
    validation_errors.extend(join_errors)

    aggregation_errors = _validate_group_by(
        query_without_trailing_semicolon,
        state.get("sql_blueprint", {}),
    )
    validation_report["aggregation_errors"] = aggregation_errors
    validation_errors.extend(aggregation_errors)

    if not validation_errors:
        try:
            explain_sql(query_without_trailing_semicolon, state["selected_database"])
            validation_report["postgres_explain"] = "passed"
        except Exception as exc:
            postgres_error = f"PostgreSQL validation failed: {exc}"
            validation_errors.append(postgres_error)
            validation_report["postgres_explain"] = postgres_error

    if validation_errors:
        validation_report["status"] = "failed"
        validation_report["errors"] = validation_errors
        return {
            "sql_query": query_without_trailing_semicolon,
            "validation_errors": validation_errors,
            "validation_report": validation_report,
            "error": " ".join(validation_errors),
            "debug_logs": _debug_event(state, "validation_report", validation_report),
        }

    validation_report["status"] = "passed"
    return {
        "sql_query": query_without_trailing_semicolon,
        "validation_errors": [],
        "validation_report": validation_report,
        "error": "",
        "debug_logs": _debug_event(state, "validation_report", validation_report),
    }


def query_execution_node(state: dict) -> dict:
    if state.get("error"):
        return {}

    max_rows = int(os.getenv("SQL_MAX_ROWS", "100"))

    try:
        return {
            "sql_result": run_sql(
                state["sql_query"],
                max_rows=max_rows,
                database_name=state["selected_database"],
            ),
            "error": "",
        }
    except Exception as exc:
        return {
            "execution_error": str(exc),
            "error": f"Database execution failed: {exc}",
        }


def retry_on_error_node(state: dict) -> dict:
    retry_count = int(state.get("retry_count") or 0) + 1
    attempted_sql = list(state.get("attempted_sql") or [])

    if state.get("sql_query"):
        attempted_sql.append(state["sql_query"])

    return {
        "retry_count": retry_count,
        "attempted_sql": attempted_sql,
        "retry_feedback": state.get("error") or state.get("execution_error", ""),
        "error": "",
    }


def insight_generation_node(state: dict) -> dict:
    if state.get("error"):
        return {
            "answer": (
                "I could not safely complete that database request.\n\n"
                f"Reason: {state['error']}"
            )
        }

    sql_result = state.get("sql_result", {})
    prompt = INSIGHT_PROMPT.format(
        question=state["question"],
        database=state.get("selected_database", ""),
        sql_query=state.get("sql_query", ""),
        sql_result=json.dumps(sql_result, indent=2, default=str),
    )

    try:
        response = get_llm().invoke(prompt)
        answer = _message_text(response).strip()
    except Exception:
        row_count = sql_result.get("row_count", 0)
        answer = f"The query returned {row_count} row(s)."

    return {"answer": answer}
