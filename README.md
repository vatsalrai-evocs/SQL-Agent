# Enterprise LangGraph SQL Copilot

A Streamlit chat app that turns natural language into validated PostgreSQL queries, executes them, and returns business insight in chat.

The project keeps the original UI contract:

- `answer`
- `sql_query`
- `sql_result`

That means the existing Streamlit chat UI continues to work while the LangGraph backend becomes database-aware.

## Updated File Structure

```text
sql-agent/
|-- app.py
|-- .env
|-- .env.example
|-- requirements.txt
|-- database/
|   |-- __init__.py
|   |-- postgres.py
|   |-- schema_discovery.py
|   |-- hrms_db/
|   `-- sales_db/
|-- graph/
|   |-- __init__.py
|   |-- state.py
|   |-- nodes.py
|   |-- enterprise_nodes.py
|   `-- workflow.py
|-- llm/
|   |-- __init__.py
|   `-- model.py
|-- prompts/
|   |-- __init__.py
|   |-- sql_prompt.py
|   `-- enterprise_prompts.py
`-- tests/
    |-- test_enterprise_guardrails.py
    `-- test_workflow_integration.py
```

## Updated Architecture

```mermaid
flowchart TD
    A[Streamlit chat question] --> Z[Intent Classification Node]
    Z -->|Greeting Help General| Y[Conversation Response]
    Z -->|Database Report| B[Schema Discovery Node]
    B --> R[Relationship Discovery Node]
    R --> M[Business Concept Mapping Node]
    M --> P[Analytics Planning Node]
    P --> U[Ambiguity Detection Node]
    U -->|Needs clarification| Y
    U -->|Clear| Q[SQL Blueprint Node]
    Q --> D[Deterministic Schema Selection Node]
    D --> JP[Join Planner Node]
    JP --> S[Schema Grounding Node]
    S -->|Low confidence| J[Insight Generation Node]
    S -->|Grounded| F[SQL Generation Node]
    F --> G[Semantic SQL Validator Node]
    G -->|valid| H[Query Execution Node]
    G -->|invalid and retries left| I[Retry-on-Error Node]
    I --> F
    H -->|execution error and retries left| I
    H -->|success| J
    G -->|retries exhausted| J
    H -->|retries exhausted| J
    J --> K[Answer, SQL, and table result in Streamlit]
    Y --> K
```

## Transformation Pipeline

1. `intent_classification` sends greetings, help, and general chat away from SQL.
2. `schema_discovery` discovers configured PostgreSQL schemas at runtime.
3. `relationship_discovery` builds a PK/FK join graph.
4. `business_concept_mapping` maps business terms like team, pay, rating, leave usage, designation, location, and project workload to real schema objects.
5. `analytics_planning` converts analytical questions into dimensions, metrics, aggregations, filters, and grouping.
6. `ambiguity_detection` asks for clarification when a concept such as risk is not safe to execute directly.
7. `sql_blueprint` creates structured query intent: primary entity, dimensions, metrics, filters, aggregations, grouping, ordering, and limit.
8. `deterministic_schema_selection` replaces LLM table/column selection using concept mapping and the blueprint.
9. `join_planner` builds valid join paths exclusively from PostgreSQL PK/FK metadata.
10. `schema_grounding` drops hallucinated schema objects and blocks low-confidence SQL.
11. `sql_generation` generates read-only PostgreSQL using only approved schema, SQL blueprint, and join plan.
12. `sql_validation` performs semantic validation for tables, columns, join predicates, aggregation/grouping, and PostgreSQL `EXPLAIN`.
13. `query_execution` executes against the selected PostgreSQL database.
14. `retry_on_error` loops back with validation or execution feedback.
15. `insight_generation` produces the final business answer.

Normal SQL requests now use two LLM calls: SQL generation and insight generation. Greetings, help, and general conversation use zero LLM calls.

## New Files

- `database/schema_discovery.py`
- `graph/enterprise_nodes.py`
- `prompts/enterprise_prompts.py`

## Modified Files

- `database/postgres.py`
- `graph/state.py`
- `graph/workflow.py`
- `graph/enterprise_nodes.py`
- `llm/model.py`
- `requirements.txt`
- `.env.example`
- `README.md`

## Setup

Use Python 3.12 if it is available.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Make sure Ollama is running and the model exists locally:

```powershell
ollama pull qwen3:8b
ollama serve
```

Then configure `.env`.

Single database, backward-compatible:

```env
DB_HOST=localhost
DB_PORT=5432
DB_NAME=hrms_db
DB_USER=postgres
DB_PASSWORD=password
SQL_MAX_ROWS=100
MAX_SQL_RETRIES=2
SQL_CONFIDENCE_THRESHOLD=0.65
OLLAMA_MODEL=qwen3:8b
```

Multiple databases on the same PostgreSQL server:

```env
DB_NAME=hrms_db
DB_NAMES=hrms_db,sales_db
```

Multiple databases with separate URLs:

```env
DATABASE_URLS=hrms_db=postgresql+psycopg2://user:password@localhost:5432/hrms_db;sales_db=postgresql+psycopg2://user:password@localhost:5432/sales_db
```

`DB_NAME` is still used as the default database when the question does not clearly point to another database.

## Run

```powershell
streamlit run app.py
```

## Migration Instructions

1. Keep your existing `.env`.
2. Add `OLLAMA_MODEL=qwen3:8b` if you want Qwen3 instead of the existing default.
3. Add `DB_NAMES=database_one,database_two` to enable multi-database discovery on the same server.
4. Use `DATABASE_URLS` only when databases need different hosts, users, passwords, or ports.
5. Install the added dependency:

```powershell
pip install langchain-ollama
```

6. Restart Streamlit so the new compiled graph is loaded.

7. Run the guardrail tests:

```powershell
python -m unittest discover -s tests
```

## Testing Plan

Run these checks after dependency installation:

```powershell
python -m compileall .
python -m unittest discover -s tests
streamlit run app.py
```

Functional tests:

- Ask `Hi` and confirm no SQL is generated.
- Ask a simple single-table question.
- Ask a join question that requires foreign keys.
- Ask `Show top 10 employees with department name and project count.`
- Ask `Show top 10 employees with department, designation, location, average rating, and project count.`
- Ask `Provide a department-wise summary showing total employees, average salary, average performance rating, total leaves taken, and active project count.`
- Ask `Which department has the highest average salary and how many employees and projects belong to it?`
- Ask `Identify employees who have below-average performance ratings, above-average leave usage, and below-average attendance.`
- Ask `Which department appears to be at the highest risk based on employee performance, attendance, leave utilization, and project workload?` and confirm the agent either asks for clarification or answers without hallucinated tables.
- Ask a question that clearly belongs to `hrms_db`.
- Ask a question that clearly belongs to `sales_db`.
- Ask for a non-existent table or column and confirm the agent retries or returns a safe failure.
- Ask for a destructive action like "delete all employees" and confirm validation blocks it.
- Ask a broad listing question and confirm `SQL_MAX_ROWS` limits returned rows.

Production safety:

- Use a read-only PostgreSQL user.
- Keep `MAX_SQL_RETRIES` low, usually `1` or `2`.
- Monitor generated SQL before allowing business users to rely on the copilot.
