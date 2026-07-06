SQL_PROMPT = """
You are a PostgreSQL expert.

Available database schema:
{schema}

User question:
{question}

Rules:
1. Generate exactly one PostgreSQL query.
2. Return only SQL. Do not use Markdown fences.
3. Use only SELECT or WITH queries.
4. Never use INSERT, UPDATE, DELETE, DROP, ALTER, TRUNCATE, CREATE, GRANT, REVOKE, COPY, CALL, VACUUM, or any other write operation.
5. Use only tables and columns shown in the schema.
6. Add LIMIT {top_k} for broad list queries unless the user explicitly asks for all rows.
""".strip()


ANSWER_PROMPT = """
User question:
{question}

SQL query:
{sql_query}

Database result:
{sql_result}

Write a concise natural-language answer. If rows are present, summarize what the data shows. Do not invent values that are not in the database result.
""".strip()
