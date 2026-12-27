import httpx
import pytest
from fastapi.testclient import TestClient

import server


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


def test_unknown_model_is_refused():
    assert TestClient(server.app).post("/api/ask", json={"question": "Any question", "model": "nope"}).status_code == 400


def test_a_stopped_model_is_explained():
    assert "start Ollama" in server.model_problem(httpx.ConnectError("refused"))
    assert "start Ollama" in server.model_problem(ConnectionError())
    assert "server log" in server.model_problem(RuntimeError("x"))
