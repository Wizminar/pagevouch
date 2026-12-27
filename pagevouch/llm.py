"""The one place that talks to a model: on this computer, on another server, or through a provider's API key.

The app's Settings tab picks one. Scripts use PAGEVOUCH_LLM="provider:model" instead.
"""
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from urllib.parse import urlsplit

import httpx
from langchain.chat_models import init_chat_model

from .config import LLM

# Most services copy OpenAI's API, so one client covers them all. Anthropic has its own.
PROVIDERS = {
    "anthropic": ("Anthropic", "https://api.anthropic.com"),
    "openai": ("OpenAI", "https://api.openai.com/v1"),
    "gemini": ("Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai"),
    "groq": ("Groq", "https://api.groq.com/openai/v1"),
}
NOT_CHAT = re.compile(r"embed|whisper|tts|dall-e|image|audio|realtime|moderation|transcribe|sora|veo|imagen|guard|rerank|lyria", re.I)
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class ModelError(Exception):
    """A problem the reader can fix, in words meant for them."""


@dataclass(frozen=True)
class Model:
    api: str  # "ollama", "anthropic", "openai", or any other LangChain provider name
    name: str
    url: str = ""
    key: str = field(default="", repr=False)
    source: str = "local"  # local, remote or key
    provider: str = ""


def from_text(text):
    api, _, name = text.partition(":")
    return Model(api, name, source="local" if api == "ollama" else "key", provider="" if api == "ollama" else api)


_current = from_text(LLM)
_keys = {}  # address -> key. Memory only: never written to disk, and only ever sent to the address it was entered for.


def use(model):
    global _current
    _current = model


def current():
    return _current


def forget_keys():
    _keys.clear()
    if _current.key:
        use(from_text(LLM))


def has_key(url):
    return url in _keys


def has_keys():
    return bool(_keys)


def redact(text):
    for key in _keys.values():
        text = text.replace(key, "[key]")
    return text


def local_url():
    host = os.getenv("OLLAMA_HOST") or "127.0.0.1:11434"
    return (host if "://" in host else f"http://{host}").replace("0.0.0.0", "127.0.0.1").rstrip("/")


def check_url(url, key=""):
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username:
        raise ModelError("Enter the full address, for example http://192.168.1.20:11434")
    if key and parts.scheme == "http" and parts.hostname not in LOCAL_HOSTS:
        raise ModelError("Use an https address when you send a key, so nobody on the network can read it.")
    return url.strip().rstrip("/")


def _get(url, headers=None):
    try:
        r = httpx.get(url, headers=headers or {}, timeout=10)
    except (httpx.HTTPError, httpx.InvalidURL):
        raise ModelError(f"Can't reach {urlsplit(url).netloc}. Check that it is running and the address is right.") from None
    if r.status_code in (401, 403) or (r.status_code == 400 and "api key" in r.text.lower()):
        raise ModelError("The key was rejected. Check that you copied all of it.")
    try:
        return r.json() if r.status_code == 200 else None
    except ValueError:
        return None


def _names(reply, field_name):
    rows = reply.get(field_name) if isinstance(reply, dict) else None
    if not isinstance(rows, list):
        return None
    names = (str(r.get("name" if field_name == "models" else "id", "")).removeprefix("models/") for r in rows if isinstance(r, dict))
    return sorted(n for n in names if n and not NOT_CHAT.search(n))


def find_models(source, provider="", url="", key=""):
    """Ask the chosen place which models it has. This is free, and it proves the address and the key work."""
    if source == "local":
        names = _names(_get(f"{local_url()}/api/tags"), "models")
        return "ollama", "", names or []
    if source == "key" and provider in PROVIDERS:
        url = PROVIDERS[provider][1]
    url = check_url(url, key)
    key = key or _keys.get(url, "")
    if source == "key" and not key:
        raise ModelError("Paste an API key first.")
    bearer = {"Authorization": f"Bearer {key}"} if key else {}
    if provider == "anthropic" and source == "key":
        api, names = "anthropic", _names(_get(f"{url}/v1/models?limit=100", {"x-api-key": key, "anthropic-version": "2023-06-01"}), "data")
    else:
        root = url.removesuffix("/v1")  # Ollama's own API takes long pages; its OpenAI-style one cuts them off
        api, names = "ollama", _names(_get(f"{root}/api/tags", bearer), "models") if source == "remote" else None
        if names is not None:
            url = root
        else:
            if source == "remote" and not url.endswith("/v1"):
                url += "/v1"
            api, names = "openai", _names(_get(f"{url}/models", bearer), "data")
    if names is None:
        raise ModelError("That address answered, but not like a model server.")
    if key:
        _keys[url] = key
    return api, url, names


def choose(source, name, provider="", url="", key=""):
    api, url, names = find_models(source, provider, url, key)
    if name not in names:
        raise ModelError("That model is no longer listed there. Pick another.")
    use(Model(api, name, url, _keys.get(url, ""), source, provider if source == "key" else ""))


@lru_cache(maxsize=4)
def chat(m):
    if m.api == "ollama":
        extra = {"base_url": m.url} if m.url else {}
        if m.key:
            extra["client_kwargs"] = {"headers": {"Authorization": f"Bearer {m.key}"}}
        return init_chat_model(f"ollama:{m.name}", temperature=0, reasoning=False, num_ctx=10000, num_predict=900, keep_alive="10m", **extra)
    if m.api == "openai" and m.url:
        return init_chat_model(f"openai:{m.name}", base_url=m.url, api_key=m.key or "none", timeout=180, max_retries=1)
    return init_chat_model(f"{m.api}:{m.name}", max_tokens=16000, **({"api_key": m.key} if m.key else {}))


_method = {}  # models that turned out to need tool calls instead of a JSON schema


def ask(schema, system, user):
    """Structured output or None. A malformed reply counts as "no answer", never as a guess."""
    m, messages = current(), [("system", system), ("human", user)]
    model = chat(m)
    try:
        return model.with_structured_output(schema, method=_method.get(m, "json_schema")).invoke(messages)
    except (ValueError, TypeError):  # pydantic and JSON parsing errors
        return None
    except Exception as e:
        if m.api != "openai" or getattr(e, "status_code", None) != 400 or m in _method:
            raise
    _method[m] = "function_calling"  # some OpenAI-style services only support this
    try:
        return model.with_structured_output(schema, method="function_calling").invoke(messages)
    except (ValueError, TypeError):
        return None
