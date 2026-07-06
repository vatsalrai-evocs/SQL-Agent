from __future__ import annotations

import os
from functools import lru_cache

from dotenv import load_dotenv
from langchain_ollama import ChatOllama

load_dotenv()


@lru_cache(maxsize=1)
def get_llm():
    options = {
        "model": os.getenv("OLLAMA_MODEL", "qwen2.5:3b"),
        "temperature": 0,
    }

    base_url = os.getenv("OLLAMA_BASE_URL")
    if base_url:
        options["base_url"] = base_url

    return ChatOllama(**options)
