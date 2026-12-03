"""Find calendar dates in document text — deterministically, so a "list all the dates" answer can be checked against
every date that actually appears in the case papers, page by page, instead of trusting the model to have seen them.

Recognised: 12 February 2021, 12th Feb. 2021, February 12, 2021, 12/02/2021, 12-02-2021, 12.02.2021 (Indian
day-first order) and 2021-02-12. Two-digit years and bare month-year mentions are ignored (too ambiguous)."""
from __future__ import annotations

import re
from datetime import date

MONTHS = {m: i for i, names in enumerate((
    (), ("january", "jan"), ("february", "feb"), ("march", "mar"), ("april", "apr"), ("may",), ("june", "jun"),
    ("july", "jul"), ("august", "aug"), ("september", "sep", "sept"), ("october", "oct"), ("november", "nov"),
    ("december", "dec")), 0) for m in names}
_MON = r"(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|" \
       r"jul|aug|sept|sep|oct|nov|dec)\.?"
_DMY_WORDS = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?(?:\s+day\s+of)?\s+{_MON},?\s+(\d{{4}})\b", re.I)
_MDY_WORDS = re.compile(rf"\b{_MON}\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.I)
_DMY_NUM = re.compile(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})\b")
_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")


def _make(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d) if 1800 <= y <= 2200 else None
    except ValueError:
        return None


def find_dates(text: str) -> list[tuple[date, str]]:
    """[(date, the exact text matched)] in order of appearance, without duplicates of the same span."""
    found: list[tuple[int, date, str]] = []
    taken: list[tuple[int, int]] = []

    def add(m, dt):
        if dt and not any(a < m.end() and m.start() < b for a, b in taken):
            taken.append((m.start(), m.end()))
            found.append((m.start(), dt, m.group(0)))

    for m in _ISO.finditer(text):
        add(m, _make(int(m.group(1)), int(m.group(2)), int(m.group(3))))
    for m in _DMY_WORDS.finditer(text):
        add(m, _make(int(m.group(3)), MONTHS[m.group(2).lower().rstrip(".")], int(m.group(1))))
    for m in _MDY_WORDS.finditer(text):
        add(m, _make(int(m.group(3)), MONTHS[m.group(1).lower().rstrip(".")], int(m.group(2))))
    for m in _DMY_NUM.finditer(text):
        add(m, _make(int(m.group(3)), int(m.group(2)), int(m.group(1))))
    return [(dt, s) for _, dt, s in sorted(found)]


_PAGE = re.compile(r"\[p\. (\d+)\]")


def dates_by_page(page_text: str) -> list[tuple[date, int, str]]:
    """Dates in a "[p. N] …" text (see ingest.page_text): [(date, page, matched text)]."""
    out: list[tuple[date, int, str]] = []
    parts = _PAGE.split(page_text)
    # parts = [before, page, text, page, text, …]
    for i in range(1, len(parts) - 1, 2):
        page = int(parts[i])
        out += [(dt, page, s) for dt, s in find_dates(parts[i + 1])]
    if len(parts) == 1:
        out += [(dt, 1, s) for dt, s in find_dates(page_text)]
    return out


def long_form(d: date) -> str:
    return f"{d.day} {d.strftime('%B')} {d.year}"


def mentions(answer: str, d: date) -> bool:
    """Whether an answer mentions a date in any of the recognised forms."""
    return any(dt == d for dt, _ in find_dates(answer))
