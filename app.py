import streamlit as st

from graph.workflow import graph


def render_message(message: dict) -> None:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

        if message.get("sql_query"):
            with st.expander("SQL"):
                st.code(message["sql_query"], language="sql")

        sql_result = message.get("sql_result")
        if sql_result and sql_result.get("rows"):
            st.dataframe(
                sql_result["rows"],
                use_container_width=True,
                hide_index=True,
            )

            if sql_result.get("truncated"):
                st.caption("Result truncated by SQL_MAX_ROWS.")


st.set_page_config(page_title="SQL Agent", layout="wide")
st.title("LangGraph SQL Agent")

if "messages" not in st.session_state:
    st.session_state.messages = []

for message in st.session_state.messages:
    render_message(message)

query = st.chat_input("Ask anything from the database")

if query:
    user_message = {"role": "user", "content": query}
    st.session_state.messages.append(user_message)
    render_message(user_message)

    with st.chat_message("assistant"):
        with st.spinner("Thinking..."):
            try:
                response = graph.invoke({"question": query})
                assistant_message = {
                    "role": "assistant",
                    "content": response["answer"],
                    "sql_query": response.get("sql_query"),
                    "sql_result": response.get("sql_result"),
                }
            except Exception as exc:
                assistant_message = {
                    "role": "assistant",
                    "content": f"Something went wrong: {exc}",
                }

        st.markdown(assistant_message["content"])

        if assistant_message.get("sql_query"):
            with st.expander("SQL"):
                st.code(assistant_message["sql_query"], language="sql")

        sql_result = assistant_message.get("sql_result")
        if sql_result and sql_result.get("rows"):
            st.dataframe(
                sql_result["rows"],
                use_container_width=True,
                hide_index=True,
            )

            if sql_result.get("truncated"):
                st.caption("Result truncated by SQL_MAX_ROWS.")

    st.session_state.messages.append(assistant_message)
