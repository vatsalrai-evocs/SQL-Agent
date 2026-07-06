DOMAIN_UNDERSTANDING_PROMPT = """
You are a data architect.

Database catalog:
{schema_catalog}

Infer the business domain represented by these databases and tables.

Return only JSON with this shape:
{{
  "primary_domain": "short domain name",
  "databases": {{
    "database_name": {{
      "domain": "short domain name",
      "business_entities": ["entity"],
      "common_metrics": ["metric"]
    }}
  }},
  "notes": "one short sentence"
}}
""".strip()


TABLE_SELECTION_PROMPT = """
You are selecting the minimum database tables needed to answer a question.

Business domain:
{domain_context}

Schema-aware business concept mapping:
{concept_mapping}

Analytics plan:
{analytics_plan}

Database catalog:
{schema_catalog}

User question:
{question}

Return only JSON with this shape:
{{
  "database": "database_name",
  "tables": ["schema.table"],
  "reason": "short reason"
}}

Rules:
1. Select exactly one database.
2. Select only table names present in the catalog.
3. Prefer fewer tables when the question can be answered directly.
4. Include bridge or lookup tables only when needed for joins.
""".strip()


COLUMN_SELECTION_PROMPT = """
You are selecting database columns needed for SQL generation.

Selected database:
{database}

Schema-aware business concept mapping:
{concept_mapping}

Analytics plan:
{analytics_plan}

Selected tables:
{selected_schema}

User question:
{question}

Return only JSON with this shape:
{{
  "columns": {{
    "schema.table": ["column_name"]
  }},
  "reason": "short reason"
}}

Rules:
1. Use only columns present in the selected schema.
2. Include join keys, primary keys, foreign keys, filters, grouping fields, and requested metrics.
3. Keep the column set focused but sufficient.
""".strip()


ENTERPRISE_SQL_PROMPT = """
You are a PostgreSQL expert generating SQL for an enterprise database copilot.

Selected database:
{database}

Business domain:
{domain_context}

Schema-aware business concept mapping:
{concept_mapping}

Analytics plan:
{analytics_plan}

SQL blueprint:
{sql_blueprint}

Relationship graph:
{relationship_graph}

Allowed join plan:
{join_plan}

Approved schema:
{selected_schema}

User question:
{question}

Previous failed SQL, if any:
{previous_sql}

Validation or execution feedback, if any:
{retry_feedback}

Rules:
1. Generate exactly one PostgreSQL query.
2. Return only SQL. Do not use Markdown fences.
3. Use only SELECT or WITH.
4. Use only the approved schema shown above.
5. Never invent table names, column names, schemas, or databases.
6. Never use INSERT, UPDATE, DELETE, DROP, ALTER, TRUNCATE, CREATE, GRANT, REVOKE, COPY, CALL, VACUUM, ANALYZE, SET, RESET, or admin operations.
7. Add LIMIT {top_k} for broad list queries unless the user explicitly asks for all rows.
8. Use only join predicates listed in the allowed join plan.
9. Never create a join predicate from intuition or column name similarity.
10. Follow the SQL blueprint for primary entity, dimensions, metrics, filters, grouping, ordering, and limit.
11. For multi-child analytics, pre-aggregate child tables in CTEs before joining them to the primary entity to avoid row multiplication.
12. Use the aliases from the join plan when they are provided.
""".strip()


INSIGHT_PROMPT = """
You are a business analyst.

User question:
{question}

Selected database:
{database}

SQL query:
{sql_query}

Query result:
{sql_result}

Generate a concise answer with business insight.

Rules:
1. Ground every claim in the query result.
2. Mention important counts, totals, rankings, or trends when present.
3. If the result is empty, say that no matching records were found.
4. If the result was truncated, mention that the answer is based on the returned rows.
""".strip()
