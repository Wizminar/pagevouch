import asyncio
import threading

import httpx
import pytest
from fastapi.testclient import TestClient

import server
from pagevouch import llm


def test_amounts_read_naturally():
    assert server.amount(-1561e6, "usd_millions") == "-$1,561 million"
    assert server.amount(3215.4e6, "usd") == "$3,215.4 million"
    assert server.amount(0.6538, "percent") == "65.4%"
    assert server.printed({"value": 1250, "unit": "usd_millions"}) == "$1,250 million"


def test_formula_is_split_into_figures():
    figures = [{"name": "a[2020]"}, {"name": "a[2020] b"}]
    assert server.worked("1 - a[2020] / a[2020] b", figures) == [{"text": "1 −"}, {"figure": 0}, {"text": "÷"}, {"figure": 1}]


@pytest.mark.parametrize("path", ["/api/page/..%2F..%2Fetc/0.png", "/api/page/NOT_A_FILING/0.png"])
def test_only_known_filings_are_served(path):
    assert TestClient(server.app).get(path).status_code == 404


def reply(monkeypatch, pages):
    """Stand in for model servers: {address: (status, json)}. Records what was sent where."""
    sent = []

    def get(url, headers, timeout):
        sent.append((url, headers))
        status, body = pages.get(url, (404, {}))
        return httpx.Response(status, json=body, request=httpx.Request("GET", url))

    monkeypatch.setattr(llm.httpx, "get", get)
    return sent


@pytest.fixture
def client():
    before = llm.current()
    yield TestClient(server.app)
    llm.forget_keys()
    llm.use(before)


OPENAI, GROQ = "https://api.openai.com/v1/models", "https://api.groq.com/openai/v1/models"


def test_key_is_used_but_never_shown(client, monkeypatch):
    reply(monkeypatch, {OPENAI: (200, {"data": [{"id": "chat-1"}, {"id": "text-embedding-1"}]})})
    body = {"source": "key", "provider": "openai", "key": "sk-secret"}
    assert client.post("/api/models", json=body).json() == {"models": ["chat-1"]}
    saved = client.post("/api/settings", json={**body, "key": "", "model": "chat-1"})  # the key is remembered while the server runs
    assert saved.status_code == 200 and "sk-secret" not in saved.text and llm.current().key == "sk-secret"
    assert "sk-secret" not in repr(llm.current()) and "sk-secret" not in llm.redact("bad key sk-secret")
    assert client.post("/api/forget-keys").json()["source"] == "local" and llm.current().key == ""


def test_key_only_goes_to_its_own_provider(client, monkeypatch):
    sent = reply(monkeypatch, {OPENAI: (200, {"data": [{"id": "chat-1"}]})})
    client.post("/api/models", json={"source": "key", "provider": "openai", "key": "sk-secret"})
    assert client.post("/api/models", json={"source": "key", "provider": "groq"}).json()["detail"] == "Paste an API key first."
    client.post("/api/models", json={"source": "remote", "url": "https://example.test"})
    assert all("sk-secret" not in str(headers) for url, headers in sent if url != OPENAI)


def test_bad_keys_and_addresses_are_explained(client, monkeypatch):
    reply(monkeypatch, {GROQ: (401, {})})
    ask = lambda **b: client.post("/api/models", json=b).json()["detail"]  # noqa: E731
    assert "rejected" in ask(source="key", provider="groq", key="x")
    assert "full address" in ask(source="remote", url="file:///etc/passwd")
    assert "https" in ask(source="key", provider="other", url="http://example.test/v1", key="x")


def test_remote_server_type_is_detected(client, monkeypatch):
    reply(monkeypatch, {"http://box:11434/api/tags": (200, {"models": [{"name": "m:1"}]}), "http://lab:8000/v1/models": (200, {"data": [{"id": "m-2"}]})})
    assert llm.find_models("remote", url="http://box:11434/") == ("ollama", "http://box:11434", ["m:1"])
    assert llm.find_models("remote", url="http://box:11434/v1") == ("ollama", "http://box:11434", ["m:1"])
    assert llm.find_models("remote", url="http://lab:8000") == ("openai", "http://lab:8000/v1", ["m-2"])


def test_other_websites_cannot_change_settings(client):
    assert client.post("/api/forget-keys", headers={"host": "evil.test"}).status_code == 400
    assert client.post("/api/settings", content='{"source":"local","model":"x"}', headers={"content-type": "text/plain"}).status_code == 422


def test_a_stopped_model_is_explained():
    assert "Start Ollama" in server.model_problem(httpx.ConnectError("refused"))
    assert "Start Ollama" in server.model_problem(ConnectionError())
    assert "server log" in server.model_problem(RuntimeError("x"))


def test_partial_figures_are_not_listed(monkeypatch):
    tops = {("A", 1): "Consolidated Balance Sheets", ("A", 2): "NOTE 25\nPARENT COMPANY", ("A", 3): "Deed of Cross Guarantee"}
    monkeypatch.setattr(server, "page_tops", lambda: tops)
    ok = lambda page, row: server.shown({"doc": "A", "page": page, "row": row})  # noqa: E731
    assert ok(1, "Net income attributable to Corning Incorporated | 5") and ok(1, "Long-term debt, less current portion | 5")
    assert not ok(1, "Net income attributable to non-controlling interest | -70") and not ok(1, "Long-term debt due within one year | 5")
    assert not ok(2, "Net income | 5") and not ok(3, "Total assets | 5")


def test_a_reader_who_leaves_does_not_block_the_next(client, monkeypatch):
    started = threading.Event()

    def slow(question, left):
        started.set()
        yield {"step": 1}
        assert left.wait(5)

    monkeypatch.setattr(server, "answer", slow)

    async def leave():
        stream = server.ask(server.Ask(question="Any question")).body_iterator
        await anext(stream)
        await stream.aclose()

    asyncio.run(leave())
    assert started.is_set() and server.one_at_a_time.acquire(timeout=5)
    server.one_at_a_time.release()
