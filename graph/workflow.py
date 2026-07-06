from __future__ import annotations

import os
from typing import Literal

from langgraph.graph import END, START, StateGraph

from graph.enterprise_nodes import (
    ambiguity_detection_node,
    analytics_planning_node,
    business_concept_mapping_node,
    conversation_response_node,
    deterministic_schema_selection_node,
    insight_generation_node,
    intent_classification_node,
    join_planner_node,
    query_execution_node,
    relationship_discovery_node,
    retry_on_error_node,
    schema_discovery_node,
    schema_grounding_node,
    sql_blueprint_node,
    sql_generation_node,
    sql_validation_node,
)
from graph.state import AgentState


def _max_retries() -> int:
    return int(os.getenv("MAX_SQL_RETRIES", "2"))


def _route_after_intent(
    state: AgentState,
) -> Literal["schema_discovery", "conversation_response"]:
    if state.get("requires_sql"):
        return "schema_discovery"
    return "conversation_response"


def _route_after_ambiguity(
    state: AgentState,
) -> Literal["conversation_response", "sql_blueprint"]:
    if state.get("requires_clarification"):
        return "conversation_response"
    return "sql_blueprint"


def _route_after_grounding(
    state: AgentState,
) -> Literal["sql_generation", "insight_generation"]:
    if state.get("error"):
        return "insight_generation"
    return "sql_generation"


def _route_after_validation(
    state: AgentState,
) -> Literal["query_execution", "retry_on_error", "insight_generation"]:
    if not state.get("error"):
        return "query_execution"

    if int(state.get("retry_count") or 0) < _max_retries():
        return "retry_on_error"

    return "insight_generation"


def _route_after_execution(
    state: AgentState,
) -> Literal["retry_on_error", "insight_generation"]:
    if state.get("error") and int(state.get("retry_count") or 0) < _max_retries():
        return "retry_on_error"

    return "insight_generation"


def build_graph():
    builder = StateGraph(AgentState)

    builder.add_node("intent_classification", intent_classification_node)
    builder.add_node("conversation_response", conversation_response_node)
    builder.add_node("schema_discovery", schema_discovery_node)
    builder.add_node("relationship_discovery", relationship_discovery_node)
    builder.add_node("business_concept_mapping", business_concept_mapping_node)
    builder.add_node("analytics_planning", analytics_planning_node)
    builder.add_node("ambiguity_detection", ambiguity_detection_node)
    builder.add_node("sql_blueprint", sql_blueprint_node)
    builder.add_node("deterministic_schema_selection", deterministic_schema_selection_node)
    builder.add_node("join_planner", join_planner_node)
    builder.add_node("schema_grounding", schema_grounding_node)
    builder.add_node("sql_generation", sql_generation_node)
    builder.add_node("sql_validation", sql_validation_node)
    builder.add_node("query_execution", query_execution_node)
    builder.add_node("retry_on_error", retry_on_error_node)
    builder.add_node("insight_generation", insight_generation_node)

    builder.add_edge(START, "intent_classification")
    builder.add_conditional_edges(
        "intent_classification",
        _route_after_intent,
        {
            "schema_discovery": "schema_discovery",
            "conversation_response": "conversation_response",
        },
    )
    builder.add_edge("schema_discovery", "relationship_discovery")
    builder.add_edge("relationship_discovery", "business_concept_mapping")
    builder.add_edge("business_concept_mapping", "analytics_planning")
    builder.add_edge("analytics_planning", "ambiguity_detection")
    builder.add_conditional_edges(
        "ambiguity_detection",
        _route_after_ambiguity,
        {
            "conversation_response": "conversation_response",
            "sql_blueprint": "sql_blueprint",
        },
    )
    builder.add_edge("sql_blueprint", "deterministic_schema_selection")
    builder.add_edge("deterministic_schema_selection", "join_planner")
    builder.add_edge("join_planner", "schema_grounding")
    builder.add_conditional_edges(
        "schema_grounding",
        _route_after_grounding,
        {
            "sql_generation": "sql_generation",
            "insight_generation": "insight_generation",
        },
    )
    builder.add_edge("sql_generation", "sql_validation")
    builder.add_conditional_edges(
        "sql_validation",
        _route_after_validation,
        {
            "query_execution": "query_execution",
            "retry_on_error": "retry_on_error",
            "insight_generation": "insight_generation",
        },
    )
    builder.add_edge("retry_on_error", "sql_generation")
    builder.add_conditional_edges(
        "query_execution",
        _route_after_execution,
        {
            "retry_on_error": "retry_on_error",
            "insight_generation": "insight_generation",
        },
    )
    builder.add_edge("insight_generation", END)
    builder.add_edge("conversation_response", END)

    return builder.compile()


graph = build_graph()
