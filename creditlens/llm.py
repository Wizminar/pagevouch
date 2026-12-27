"""One place that talks to a model, local or cloud. Set CREDITLENS_LLM="provider:model" or pick one in the app."""
import os
from functools import lru_cache

from langchain.chat_models import init_chat_model

from .config import LLM

# label -> (LangChain model string, environment variable holding its key)
OPTIONS = {
    "Local, free (Qwen 3.5 4B)": ("ollama:qwen3.5:4b", None),
    "Cloud, paid (Claude Opus 5.6)": ("anthropic:claude-opus-5-6", "ANTHROPIC_API_KEY"),
}
_current = LLM


def use(model):
    global _current
    _current = model


def current():
    return _current


def available():
    """Models that can run now: cloud ones appear only when their key is set."""
    return {label: model for label, (model, key) in OPTIONS.items() if key is None or os.getenv(key)}


@lru_cache(maxsize=4)
def chat(model):
    if model.startswith("ollama:"):
        return init_chat_model(model, temperature=0, reasoning=False, num_ctx=10000, num_predict=900, keep_alive="10m")
    return init_chat_model(model, max_tokens=16000)


def ask(schema, system, user):
    """Structured output or None. A malformed reply counts as "no answer", never as a guess."""
    try:
        return chat(current()).with_structured_output(schema, method="json_schema").invoke([("system", system), ("human", user)])
    except (ValueError, TypeError):  # pydantic and JSON parsing errors
        return None
