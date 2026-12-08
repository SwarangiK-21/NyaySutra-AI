"""Facts about a case file established by code, not by the language model, and shared by every answer about the matter.

For each document: its ROLE (who wrote it and what it can prove — a petitioner's pleading, a respondent's written
statement, a mediator's record of both sides' positions, a court order…), its numbered SECTIONS with pages, and every
DATE with the kind of date it is (an event, the document's own execution date, or a procedural step). From these the
fact sheet states, identically for every question: whether any respondent-authored document exists, where the
respondent's position is recorded, and whether any judicial finding is on file. Answers to different questions about
the same matter therefore start from the same facts.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from . import datefind

# ── Roles ──────────────────────────────────────────────────────────────────────
# (key, label, party responsible, evidential status of its statements)
ROLES = {
    "court_order": ("Court order / judgment", "the court", "judicial findings or directions"),
    "respondent_reply": ("Respondent's written statement / reply", "the respondent",
                         "the respondent's own pleaded statements (his allegations and denials)"),
    "respondent_affidavit": ("Respondent's affidavit", "the respondent",
                             "the respondent's statements on affidavit (his version; whether sworn: see authentication)"),
    "petitioner_pleading": ("Petitioner's pleading", "the petitioner", "the petitioner's allegations"),
    "petitioner_affidavit": ("Petitioner's affidavit", "the petitioner",
                             "the petitioner's statements on affidavit (her/his version; whether sworn: see authentication)"),
    "mediator_report": ("Mediator's report", "the mediator",
                        "the mediator's record of positions stated by each party — not the parties' own documents, "
                        "not findings"),
    "evidence": ("Evidence / exhibit", "its maker (see the document)", "documentary material; its truth is not decided"),
    "other": ("Other document", "see the document", "statements whose author is identified in the document"),
}
RESPONDENT_AUTHORED = ("respondent_reply", "respondent_affidavit")

_HEAD = 1500   # the opening of a document says what it is


def classify_role(text: str, filename: str = "", doc_type: str = "") -> str:
    """Who wrote the document, judged from its file name and title lines (the first lines of text) — not from words
    in its body: a petition that mentions "mediation" in its facts is still the petitioner's pleading."""
    lines = [ln.strip() for ln in re.sub(r"\[p\. \d+\]", "\n", text[:_HEAD]).split("\n") if ln.strip()]
    title = f"{filename}\n" + "\n".join(lines[:8])
    t, head = title.lower(), f"{filename}\n{text[:_HEAD]}".lower()
    if re.search(r"\b(?:judgment|judgement|decree|final order|interim order)\b", t) or \
            re.search(r"\b(?:coram|it is (?:hereby )?ordered|pronounced on)\b", head):
        return "court_order"
    if re.search(r"\b(?:mediat\w*|conciliat\w*|counsell?or'?s report)\b", t):
        return "mediator_report"
    if re.search(r"\b(?:written statement|reply|counter[- ]?affidavit|objections?)\b[^\n]{0,60}\b(?:respondent|defendant|opponent)"
                 r"|\b(?:respondent|defendant|opponent)'?s?\s+(?:written statement|reply)\b", t):
        return "respondent_reply"
    if "affidavit" in t:
        if re.search(r"\baffidavit of the (?:respondent|defendant|opponent)\b|\bi am the (?:respondent|defendant)\b", head):
            return "respondent_affidavit"
        if re.search(r"\baffidavit of the (?:petitioner|plaintiff|applicant|complainant)\b|\bi am the (?:petitioner|plaintiff|"
                     r"applicant)\b", head):
            return "petitioner_affidavit"
    if re.search(r"\b(?:petition|plaint|complaint|application)\b", t):
        return "petitioner_pleading"
    if doc_type == "evidence" or re.search(r"\b(?:exhibit|annexure|invoice|receipt|ledger|bank statement|medical report)\b", t):
        return "evidence"
    return "other"


# ── Sections ───────────────────────────────────────────────────────────────────
_NUMBERED = re.compile(r"^\s*(\d{1,2})[.)]\s+([A-Z][^\n]{2,90})$", re.M)


@dataclass
class Section:
    number: str
    heading: str
    page: int


def sections(page_text: str) -> list[Section]:
    """Numbered headings ("2. Respondent's position as recorded …") with their page, from "[p. N] …" text.

    Short numbered lines that read like headings (no full stop at the end, not a long sentence) only — numbered
    allegations ("3. I state that …") are paragraphs, not sections."""
    out: list[Section] = []
    for page, text in _pages(page_text):
        for m in _NUMBERED.finditer(text):
            heading = m.group(2).strip()
            if heading.endswith(".") or len(heading.split()) > 12:
                continue
            out.append(Section(m.group(1), heading, page))
    return out


def _pages(page_text: str) -> list[tuple[int, str]]:
    parts = re.split(r"\[p\. (\d+)\]", page_text)
    if len(parts) == 1:
        return [(1, page_text)]
    return [(int(parts[i]), parts[i + 1]) for i in range(1, len(parts) - 1, 2)]


# ── Dates with their kind ──────────────────────────────────────────────────────
_EXECUTION = re.compile(r"^\s*(?:date|dated|place\s+and\s+date|signed\s+on)\s*[:\-]|\b(?:sworn|affirmed|verified|signed)\b"
                        r"[^\n]{0,40}\bon\b", re.I)
# A procedural step of the case itself (filing, referral, hearings, mediation sessions…), not an event in the parties' lives.
_PROCEDURAL = re.compile(r"\b(?:referral\s+date|referred\s+(?:to|for)\s+(?:the\s+)?(?:mediation|mediator|conciliation|"
                         r"court|lok\s+adalat)|session\s*\d*\s*[:\-]|sessions?\s+(?:was|were|held)|hearing|next\s+date|"
                         r"listed\s+(?:on|for)|adjourn\w*|filed\s+on|date\s+of\s+filing|presented\s+on|registered\s+on|"
                         r"summons|served\s+on|date\s+of\s+service|ordered\s+on|order\s+dated|mediation\s+(?:process\s+)?"
                         r"concluded|concluded\s+without\s+settlement|returnable)", re.I)   # no trailing \b: "Session 1:"


@dataclass
class DateMention:
    date: date
    page: int
    kind: str              # "event" | "document date" | "procedural"
    line: str              # the line it appears in (verbatim, trimmed)
    section: str = ""      # "§2 Respondent's position …" when inside a numbered section


def date_mentions(page_text: str) -> list[DateMention]:
    """Every date occurrence (repeats included), classified by the line it appears in."""
    out: list[DateMention] = []
    for page, text in _pages(page_text):
        current = ""
        for raw_line in text.split("\n"):
            m = _NUMBERED.match(raw_line)
            if m and not m.group(2).strip().endswith(".") and len(m.group(2).split()) <= 12:
                current = f"§{m.group(1)} {m.group(2).strip()}"
            for dt, _ in datefind.find_dates(raw_line):
                line = raw_line.strip()
                kind = "document date" if _EXECUTION.search(line) else ("procedural" if _PROCEDURAL.search(line) else "event")
                # A signature block ("Place: Pune / Date: …") belongs to no numbered section.
                out.append(DateMention(dt, page, kind, line[:220], "" if kind == "document date" else current))
    return out


# ── The fact sheet ─────────────────────────────────────────────────────────────
@dataclass
class DocFacts:
    n: int
    doc_id: str
    filename: str
    pages: int | None
    role: str
    sections: list[Section] = field(default_factory=list)
    dates: list[DateMention] = field(default_factory=list)

    @property
    def role_label(self) -> str:
        return ROLES[self.role][0]

    @property
    def party(self) -> str:
        return ROLES[self.role][1]

    @property
    def status(self) -> str:
        return ROLES[self.role][2]


def build(docs: list[dict], texts: list[str]) -> list[DocFacts]:
    """docs: [{id, filename/title, pages, doc_type}], texts: the same documents' "[p. N]" full text."""
    out = []
    for i, (d, t) in enumerate(zip(docs, texts), 1):
        name = d.get("filename") or d.get("title") or ""
        out.append(DocFacts(i, d["id"], name, d.get("pages"), classify_role(t, name, d.get("doc_type") or ""),
                            sections(t), date_mentions(t)))
    return out


def _position_sections(f: DocFacts, side: str) -> list[Section]:
    return [s for s in f.sections if re.search(rf"\b{side}", s.heading, re.I)]


def summary_lines(facts: list[DocFacts]) -> dict:
    """The deterministic statements every answer about this collection must agree with."""
    n = len(facts)
    resp_docs = [f for f in facts if f.role in RESPONDENT_AUTHORED]
    orders = [f for f in facts if f.role == "court_order"]
    recorded = [(f, s) for f in facts if f.role == "mediator_report" for s in _position_sections(f, "respondent")]
    if resp_docs:
        respondent = "Respondent-authored documents on file: " + "; ".join(
            f"[{f.n}] `{f.filename}` ({f.role_label})" for f in resp_docs) + "."
    else:
        respondent = (f"No respondent-authored document is on file: none of the {n} documents is a written statement, "
                      f"reply or affidavit by the respondent.")
        if recorded:
            respondent += " The respondent's position appears only as recorded by the mediator in " + "; ".join(
                f"[{f.n}] `{f.filename}` p. {s.page}, §{s.number} \"{s.heading}\"" for f, s in recorded) + \
                " — a record of what he stated, not his own document and not a verbatim reply."
        elif any(f.role == "mediator_report" for f in facts):
            respondent += " A mediator's report is on file and may record his position (a third-party record)."
    findings = ("Judicial findings on file: " + "; ".join(f"[{f.n}] `{f.filename}`" for f in orders) + "."
                if orders else f"No judicial findings are on file: none of the {n} documents is a court order or "
                               f"judgment, so no statement in them is a finding of a court.")
    return {"respondent": respondent, "findings": findings, "has_orders": bool(orders),
            "respondent_docs": bool(resp_docs)}


def fact_sheet(facts: list[DocFacts]) -> str:
    """The code-built CASE FACT SHEET given to the model with every analysis of this collection."""
    s = summary_lines(facts)
    lines = ["CASE FACT SHEET (established by code from the full text; every answer must agree with it):"]
    for f in facts:
        secs = "; ".join(f"§{x.number} {x.heading} (p. {x.page})" for x in f.sections) or "no numbered sections"
        lines.append(f"- [{f.n}] `{f.filename}` — role: {f.role_label}; party responsible: {f.party}; its statements are "
                     f"{f.status}; pages: {f.pages or '?'}; sections: {secs}")
    lines += [f"- {s['respondent']}", f"- {s['findings']}"]
    return "\n".join(lines)
