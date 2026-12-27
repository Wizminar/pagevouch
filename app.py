"""Demo: ask a question, see the answer, and see each figure highlighted on the filing page it came from.

run: streamlit run app.py
"""
import re

import pymupdf
import streamlit as st

from creditlens import agents, llm
from creditlens.catalog import CATALOG
from creditlens.config import DATA, RESULTS
from creditlens.retrieve import pages

EXAMPLES = {
    "A calculation": "Does American Water Works have positive working capital based on FY2022 data?",
    "A ratio": "What is Netflix's FY2017 current ratio?",
    "Two statements": "What is General Mills' free cash flow for FY2020?",
    "Not in the filings": "How much profit did PepsiCo make from Doritos in FY2022?",
}
NAMES = {"Aes": "AES", "Amd": "AMD", "Bestbuy": "Best Buy", "Coca Cola": "Coca-Cola", "Cvs": "CVS Health", "Jpmorgan": "JPMorgan", "Mgm": "MGM Resorts", "Paypal": "PayPal", "Pepsico": "PepsiCo"}
UNIT_WORDS = {"usd_thousands": "thousand", "usd_millions": "million", "usd_billions": "billion"}


def company(f):
    return NAMES.get(f["company"], f["company"])


def filing(doc):
    f = CATALOG[doc]
    return f"{company(f)} {f['form']}, {f['period_label']}"


def printed(figure):
    """A figure the way a reader would write it."""
    v, unit = figure["value"], figure.get("unit", "usd")
    if unit == "percent":
        return f"{v:g}%"
    if unit in UNIT_WORDS:
        return f"${v:,.10g} {UNIT_WORDS[unit]}"
    return agents.show(v, unit)


def marks(figure):
    """Text to highlight: the row label when the graph supplied a row, and the number itself."""
    if row := figure.get("row"):
        cells = [c.strip() for c in row.split("|")]
        digits = f"{abs(figure['value']):.0f}".rstrip("0")
        numbers = [c.strip("()$ ") for c in cells[1:] if re.search(r"\d", c)]
        # A row prints several years, so pick the cell whose digits match this figure.
        return cells[0], next((n for n in numbers if re.sub(r"\D", "", n).rstrip("0") == digits), "")
    return "", f"{abs(figure['value']):,.10g}"


@st.cache_data(show_spinner=False)
def page_image(doc, page, targets):
    """Render one PDF page with the cited figures highlighted. Returns None if the PDF is not on this machine."""
    path = DATA / "pdfs" / f"{doc}.pdf"
    if not path.exists():
        return None
    with pymupdf.open(path) as pdf:
        p = pdf[page]
        for label, number in targets:
            hits = p.search_for(number) if number else []
            if label:
                rows = p.search_for(label)
                same_line = [h for h in hits if any(abs((h.y0 + h.y1) - (r.y0 + r.y1)) < 8 for r in rows)]
                hits = same_line + [r for r in rows if any(abs((h.y0 + h.y1) - (r.y0 + r.y1)) < 8 for h in hits)]
            for h in hits:
                p.draw_rect(h, color=None, fill=(1, 0.85, 0.2), fill_opacity=0.45, overlay=True)
        return p.get_pixmap(dpi=130).tobytes("png")


def explain(step):
    """One plain sentence per agent step."""
    who = step["agent"]
    if who == "planner":
        if step.get("decision"):
            return "Planner", step["decision"]
        formulas = "; ".join(f"`{f['formula']}`" for f in step["formulas"]) or "no formula, so it will read the text"
        return "Planner", f"Chose {', '.join(filing(d) for d in step['filings'])}. Plan: {formulas}."
    if who == "retriever":
        found = sum(g["value"] is not None for g in step["graph"])
        return "Retriever", f"Opened {len(step['pages'])} pages" + (f" and worked out {found} formula(s) from the knowledge graph." if step["graph"] else ".")
    if who == "analyst":
        return "Analyst", "Used the knowledge graph directly." if step["route"] == "graph" else "Read the pages and listed the figures it relied on."
    return "Checker", "Passed: nothing left to correct." if step["ok"] else f"Sent it back: {step['problem']}"


def show_answer(r):
    if r["status"] == "abstained":
        st.warning(f"**No answer given.** {r['text']}")
        st.caption("CreditLens declines when it cannot find the answer or cannot find its figures on the pages.")
    else:
        headline = {"yes": "Yes", "no": "No"}.get(r.get("verdict"))
        if r.get("value") is not None and not headline:
            headline = agents.show(r["value"], r["unit"])
        if headline:
            st.markdown(f"## {headline}")
        if r["route"] == "reading":
            st.write(r["text"].replace("$", r"\$"))
        if r.get("formula"):
            st.markdown(f"Worked out in code as `{r['formula']}`")

    if r["figures"]:
        st.subheader("Where the figures come from")
        st.dataframe(
            [{"Figure": f["name"].replace("_", " "), "Value": printed(f), "Filing": filing(f["doc"]), "PDF page": f["page"] + 1} for f in r["figures"]],
            hide_index=True, width="stretch",
        )
        by_page = {}
        for f in r["figures"]:
            by_page.setdefault((f["doc"], f["page"]), []).append(marks(f))
        for tab, ((doc, page), targets) in zip(st.tabs([f"{filing(d)}, page {p + 1}" for d, p in by_page]), by_page.items(), strict=True):
            image = page_image(doc, page, tuple(targets))
            if image:
                tab.image(image)
            else:
                tab.text(pages()[doc, page])

    with st.expander(f"How it got there ({r['seconds']} seconds)"):
        for i, step in enumerate(r["trace"], 1):
            who, text = explain(step)
            st.markdown(f"{i}. **{who}.** {text}".replace("$", r"\$"))


st.set_page_config(page_title="CreditLens", layout="centered")
st.title("CreditLens")
st.write(f"Ask about {len(CATALOG.filings)} US company filings. Every figure used is checked against the page it came from. The reasoning can still be wrong, so the pages and the formula are shown for you to check.")

with st.sidebar:
    options = llm.available()
    llm.use(options[st.radio("Model", list(options))])
    if len(options) == 1:
        st.caption("Set ANTHROPIC_API_KEY to add the cloud model.")
    st.divider()
    st.markdown("**Companies**")
    st.caption(", ".join(sorted({company(f) for f in CATALOG.filings}, key=str.lower)))

ask_tab, results_tab = st.tabs(["Ask", "Test results"])
with ask_tab:
    for col, (label, text) in zip(st.columns(len(EXAMPLES)), EXAMPLES.items(), strict=True):
        if col.button(label, help=text, width="stretch"):
            st.session_state.question = text
    question = st.text_input("Question", key="question", placeholder="What was Costco's total assets in FY2021?")
    if question:
        if st.session_state.get("answered") != (question, llm.current()):
            with st.spinner("Reading the filings. This takes 5 to 60 seconds on the local model."):
                try:
                    st.session_state.result = agents.run(question)
                except ConnectionError:
                    st.error("Can't reach the local model. Start Ollama, then ask again.")
                    st.stop()
            st.session_state.answered = (question, llm.current())
        show_answer(st.session_state.result)
with results_tab:
    summary = RESULTS / "summary_test.md"
    st.markdown(summary.read_text() if summary.exists() else "The held-out test has not been run yet.")
