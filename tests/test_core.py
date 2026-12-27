"""Fast tests that need no data, no model and no network."""
import pytest

from creditlens import agents
from creditlens.calc import FormulaError, evaluate, references
from creditlens.catalog import find_years, parse_doc_name, resolve
from creditlens.corpus import clean_layout, page_scale
from creditlens.kg import drop_unbalanced, header_years, match_metric, page_facts, parse_number
from creditlens.ontology import LINE_ITEMS, RATIOS
from evals.scoring import bootstrap, close, grade, mcnemar

BALANCE = "ACME\nCONSOLIDATED BALANCE SHEETS\n(in millions)\nDecember 31,\n2016 | 2017\nCash and cash equivalents | 10 | 20\nTotal current assets | 40 | 60\nTotal assets | 90 | 100\nTotal current liabilities | 20 | 30"


@pytest.mark.parametrize("expr,want", [("(a[1] - b[1]) / b[1]", 1.0), ("avg(a[1], b[1])", 1.5), ("(a[1] / b[1]) ** (1 / 2) - 1", 2**0.5 - 1), ("-a[1]", -2)])
def test_formula(expr, want):
    assert evaluate(expr, {("a", 1): 2, ("b", 1): 1}) == pytest.approx(want)


@pytest.mark.parametrize("expr", ["__import__('os')", "a.b", "9 ** 9 ** 9", "1 / 0", "a[1]", "[1,2]", "open(1)"])
def test_formula_rejects(expr):
    with pytest.raises(FormulaError):
        evaluate(expr)


def test_every_ratio_uses_known_line_items():
    for formula, _, _ in RATIOS.values():
        assert all(m in LINE_ITEMS for m, _ in references(formula.replace("[Y]", "[2]").replace("[P]", "[1]")))


def test_layout_cleanup():
    assert clean_layout("Cash      $     5,363      $   (20   )") == "Cash | 5,363 | (20)"
    assert clean_layout("Total revenue........   10   20") == "Total revenue | 10 | 20"
    assert "BALANCE SHEETS" in clean_layout("BALANCE\xa0SHEETS")


def test_scale_and_numbers():
    assert page_scale("Statement\n(In Millions, Except Par Value)") == "millions"
    assert parse_number("(1,577)") == -1577 and parse_number("—") == 0 and parse_number("n/a") is None


def test_columns_follow_the_printed_year_order():
    facts = {(f["metric"], f["year"]): f["value"] for f in page_facts({"text": BALANCE, "page": 1}, "millions")}
    assert header_years(BALANCE.splitlines()) == [2016, 2017]
    assert facts["total_assets", 2017] == 100e6 and facts["total_assets", 2016] == 90e6


def test_labels():
    assert match_metric("Total current assets", "balance")[1] == "current_assets"
    assert match_metric("Purchases of property, plant and equipment (PP&E)", "cash")[1] == "capex"
    assert match_metric("Proceeds from sale of property", "cash") is None


def test_unbalanced_pages_are_dropped():
    f = lambda m, v, p: {"metric": m, "year": 2020, "value": v, "page": p}  # noqa: E731
    assert drop_unbalanced([f("total_assets", 10, 1), f("liabilities_and_equity", 99, 2), f("revenue", 5, 3)]) == [f("revenue", 5, 3)]


def test_filing_resolution():
    filings = [parse_doc_name(d) for d in ("3M_2018_10K", "3M_2022_10K", "3M_2023Q2_10Q", "ADOBE_2022_10K")]
    assert [f["doc"] for f in resolve("3M quick ratio for Q2 of FY2023?", filings)[0]] == ["3M_2023Q2_10Q"]
    assert [f["doc"] for f in resolve("What was 3M's capex in FY2018?", filings)[0]] == ["3M_2018_10K"]
    assert resolve("What was 3M's capex in FY2010?", filings)[0] == []
    assert resolve("What was Tesla's revenue in FY2022?", filings)[0] == []
    assert find_years("FY22 versus FY2021") == [2021, 2022]


def _reading(value, unit="usd_millions", formula="a"):
    return {"status": "answered", "raw": {"figures": [{"name": "a", "value": value, "unit": unit, "source": 1}], "formula": formula, "answer_unit": "usd"}}


def test_checker_rejects_invented_figures_and_fixes_units(monkeypatch):
    monkeypatch.setattr(agents, "pages", lambda: {("D", 0): "(in thousands)\nRevenue | 1,250"})
    assert agents.verify_reading(_reading(999), [("D", 0)])[1].startswith("a = 999 is not printed")
    ok, problem = agents.verify_reading(_reading(1250), [("D", 0)])
    assert not problem and ok["value"] == 1_250_000  # the page says thousands, whatever the model claimed


def test_grading():
    pct, usd = {"type": "number", "value": 65.4, "kind": "percent", "decimals": 1}, {"type": "number", "value": 1577e6, "kind": "usd", "decimals": 0}
    ans = lambda v: {"status": "answered", "value": v, "verdict": None}  # noqa: E731
    assert grade(ans(0.6538), pct) == "correct" and grade(ans(1577), usd) == "wrong_scale" and grade(ans(1400e6), usd) == "wrong"
    assert grade({"status": "abstained"}, None) == "correct" and grade(ans(1), None) == "wrong"
    assert close(-1577e6, usd)


def test_statistics():
    assert bootstrap([1, 1, 1])[1:] == (1, 1)
    assert mcnemar([1, 1, 1, 1, 1, 1], [0] * 6) == (6, 0, 0.03125)



def test_checker_corrects_a_miscounted_page(monkeypatch):
    monkeypatch.setattr(agents, "pages", lambda: {("D", 0): "(in millions)\nCosts | 7", ("D", 5): "(in millions)\nRevenue | 1,250"})
    ok, problem = agents.verify_reading(_reading(1250), [("D", 0), ("D", 5)])
    assert not problem and ok["figures"][0]["page"] == 5


def test_formula_accepts_names_with_spaces_and_brackets():
    names = ["Net sales (2022)", "Net sales"]
    assert agents.named_formula("Net sales (2022) - Net sales", names) == "v_net_sales_2022[0] - v_net_sales[0]"


def test_broken_formula_does_not_cancel_a_verified_yes_or_no(monkeypatch):
    monkeypatch.setattr(agents, "pages", lambda: {("D", 0): "(in millions)\nRevenue | 1,250"})
    r = _reading(1250)
    r["raw"]["figures"].append({**r["raw"]["figures"][0], "name": "z"})
    r["raw"] = {**r["raw"], "formula": "(b - c) / c", "verdict": "none"}
    assert "could not be computed" in agents.verify_reading(r, [("D", 0)])[1]
    r["raw"]["verdict"] = "no"
    assert agents.verify_reading(r, [("D", 0)])[1] == ""
