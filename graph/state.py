from typing import Any, TypedDict


class AgentState(TypedDict, total=False):
    question: str
    intent: str
    requires_sql: bool
    schema: str
    schemas: dict[str, Any]
    domain_context: dict[str, Any]
    relationship_graph: dict[str, Any]
    concept_mapping: dict[str, Any]
    analytics_plan: dict[str, Any]
    sql_blueprint: dict[str, Any]
    join_plan: dict[str, Any]
    ambiguity_detected: bool
    requires_clarification: bool
    selected_database: str
    relevant_tables: list[str]
    relevant_columns: dict[str, list[str]]
    approved_tables: list[str]
    approved_columns: dict[str, list[str]]
    grounding_confidence: float
    grounding_errors: list[str]
    selected_schema: str
    table_selection_reason: str
    column_selection_reason: str
    sql_query: str
    sql_result: dict[str, Any]
    answer: str
    error: str
    execution_error: str
    validation_errors: list[str]
    validation_report: dict[str, Any]
    retry_count: int
    retry_feedback: str
    attempted_sql: list[str]
    debug_logs: list[dict[str, Any]]
