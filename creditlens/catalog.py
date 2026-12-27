"""Which filings exist, and which of them a question is about."""
import re
from functools import cached_property

from .config import DATA

ALIASES = {
    "3M": ["3m"], "ACTIVISIONBLIZZARD": ["activision blizzard", "activision"], "ADOBE": ["adobe"], "AES": ["aes"],
    "AMAZON": ["amazon"], "AMCOR": ["amcor"], "AMD": ["amd", "advanced micro devices"],
    "AMERICANEXPRESS": ["american express", "amex"], "AMERICANWATERWORKS": ["american water works", "american water"],
    "BESTBUY": ["best buy"], "BLOCK": ["block", "square"], "BOEING": ["boeing"], "COCACOLA": ["coca cola", "coca-cola"],
    "CORNING": ["corning"], "COSTCO": ["costco"], "CVSHEALTH": ["cvs"], "FOOTLOCKER": ["foot locker", "footlocker"],
    "GENERALMILLS": ["general mills"], "JOHNSON_JOHNSON": ["johnson & johnson", "johnson and johnson", "jnj", "j&j"],
    "JPMORGAN": ["jpmorgan", "jp morgan", "jpm"], "KRAFTHEINZ": ["kraft heinz"], "LOCKHEEDMARTIN": ["lockheed martin", "lockheed"],
    "MGMRESORTS": ["mgm"], "MICROSOFT": ["microsoft"], "NETFLIX": ["netflix"], "NIKE": ["nike"], "PAYPAL": ["paypal"],
    "PEPSICO": ["pepsico", "pepsi"], "PFIZER": ["pfizer"], "ULTABEAUTY": ["ulta beauty", "ulta"], "VERIZON": ["verizon"],
    "WALMART": ["walmart"],
}
FORMS = {"10K": "10-K", "10Q": "10-Q", "8K": "8-K", "EARNINGS": "earnings release"}
_NAME = re.compile(r"^(?P<co>.+?)_(?P<year>20\d\d)(?:Q(?P<q>\d))?_(?P<form>10K|10Q|8K|EARNINGS)", re.I)


def parse_doc_name(doc):
    m = _NAME.match(doc)
    year, q = int(m["year"]), m["q"]
    key = m["co"].upper()
    return {
        "doc": doc, "key": key, "company": ALIASES.get(key, [key])[0].title(), "year": year, "quarter": int(q) if q else 0,
        "form": FORMS[m["form"].upper()], "period_label": f"Q{q} FY{year}" if q else f"FY{year}",
    }


class _Catalog(dict):
    """Loaded on first use so imports work without data."""

    def __missing__(self, doc):
        self[doc] = parse_doc_name(doc)
        return self[doc]

    @cached_property
    def filings(self):
        docs = sorted(p.stem for p in (DATA / "pdfs").glob("*.pdf"))
        return [self[d] for d in docs]


CATALOG = _Catalog()


def find_companies(question):
    q = question.lower()
    return [k for k, names in ALIASES.items() if any(re.search(rf"(?<![\w]){re.escape(n)}(?![a-z0-9])", q) for n in names)]


def find_years(question):
    q = re.sub(r"\b(fy|q[1-4]\s?(?:of\s)?(?:fy)?)\s?'?(\d\d)\b(?!\d)", r"FY20\2", question, flags=re.I)
    years = {int(y) for y in re.findall(r"(?<!\d)(20[0-3]\d)(?!\d)", q)}
    return sorted(years)


def find_quarter(question):
    m = re.search(r"\bq([1-4])", question, re.I)
    return int(m[1]) if m else 0


def resolve(question, filings=None):
    """Return (filings, reason). An empty list means the corpus cannot answer, which the system reports."""
    filings = CATALOG.filings if filings is None else filings
    keys = find_companies(question)
    if not keys:
        return [], "The question does not name a company covered by this corpus."
    mine = [f for f in filings if f["key"] in keys]
    years, quarter = find_years(question), find_quarter(question)
    if not years:
        return mine, "No period named; searching every filing of the company."
    # A filing for year Y also reports Y-1 and (for flows) Y-2, so accept filings that cover the latest year asked for.
    hit = [f for f in mine if f["year"] == max(years)]
    if quarter and any(f["quarter"] == quarter for f in hit):
        hit = [f for f in hit if f["quarter"] == quarter]
    if not hit:
        hit = [f for f in mine if max(years) < f["year"] <= max(years) + 2]
    if not hit:
        have = ", ".join(sorted({f["period_label"] for f in mine}))
        return [], f"No filing covers {max(years)} for this company (available: {have})."
    return hit, "ok"
