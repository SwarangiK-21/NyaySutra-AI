"""Cross-module consistency validator: every answer or draft about a case is compared with the case record
(caserecord.CaseRecord) before it is shown.

Checks (deterministic — no language model):
  * an affidavit described as sworn / notarised / attested when the record says its oath is not established;
  * case numbers, hearing dates and other dates that no case document (or the case details typed by the user, or a
    source passage) contains;
  * marriage / separation dates that differ from the dates the documents give;
  * party names that appear in no document, or a party given the other side's role;
  * a court status (decree granted, court held / found / ordered) when no court order is on file;
  * allegations stated as proven or admitted facts;
  * the respondent's position stated without a source when no respondent-authored document exists, and a comparison
    table whose "Respondent's version" column is not labelled as mediator-recorded or absent.

A conflict is never resolved silently: each issue shows what the answer says and what the record says (with its
source), and what needs verification. The answer is not rewritten — the advocate decides.
"""
from __future__ import annotations

import re
from datetime import date

from . import caserecord, datefind

CRITICAL, WARNING = "critical", "warning"

# Sentence ends — not after "No.", "v.", "Mr.", "p.", "Sec." and similar abbreviations inside one sentence.
_SENT = re.compile(r"(?<!\bNo\.)(?<!\bno\.)(?<!\bv\.)(?<!\bvs\.)(?<!\bMr\.)(?<!\bMs\.)(?<!\bDr\.)(?<!\bMrs\.)(?<!\bSmt\.)"
                   r"(?<!\bp\.)(?<!\bpp\.)(?<!\bSec\.)(?<!\bLtd\.)(?<=[.!?])\s+(?=[A-Z\"“(*])"
                   # "…the petition. [1] The next sentence": the citation closes the sentence before it.
                   r"|(?<=[.!?]\s\[\d\])\s+(?=[A-Z\"“(*])|(?<=[.!?]\s\[\d\d\])\s+(?=[A-Z\"“(*])"
                   r"|(?<=[.!?]\[\d\])\s+(?=[A-Z\"“(*])|\n+")
_NEG = re.compile(r"\b(?:not|no(?!\.\s*[A-Z0-9])|never|without|unsworn|cannot|can't|isn't|wasn't|hasn't|nor|neither|unless|absent|"
                  r"lack\w*|whether|if|until)\b", re.I)
_HEDGE = re.compile(r"\b(?:alleg\w*|claim\w*|accord\w*|states?|stated|records?|recorded|asserts?|contends?|says|said|"
                    r"maintain\w*|submit\w*|version|position|if|whether|may(?!\s+\d)|might|would|could|should|seek\w*|request\w*|"
                    r"pray\w*|to be proved|must prove|needs? to|has to|requir\w*|proof|prove|establish(?:es)? that|"
                    r"ground|test|whether)\b", re.I)


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT.split(text) if s.strip()]


def _clean(text: str) -> str:
    text = re.sub(r"⟦F\d{1,3}⟧", "", text)                       # drafting fact tags
    return "\n".join(ln for ln in text.splitlines() if not re.match(r"\s*>?\s*(?:⚠️|✓)", ln))


def _issue(kind: str, severity: str, label: str, said: str, record: str, action: str) -> dict:
    return {"kind": kind, "severity": severity, "label": label, "said": said[:260], "record": record[:420],
            "action": action}


# ── Individual checks ─────────────────────────────────────────────────────────────────────────────────────────────
_SWORN = re.compile(r"\b(?:duly\s+)?(?:sworn|affirmed|notari[sz]ed|attested|verified on oath)\b[^.]{0,40}\baffidavit\b|"
                    r"\baffidavit\b[^.]{0,60}\b(?:duly\s+(?:sworn|affirmed|notari[sz]ed|attested)|sworn|on oath|"
                    r"notari[sz]ed|attested|solemnly affirmed)\b|\bsworn (?:statement|testimony|evidence|version)\b|"
                    r"\b(?:states?|stated|deposed?|deposes) on oath\b", re.I)


def _affidavit(text: str, rec) -> list[dict]:
    bad = rec.unsworn_affidavits()
    if not bad:
        return []
    out = []
    for s in _sentences(text):
        m = _SWORN.search(s)
        if not m or _NEG.search(s) or re.search(r"\bnot established\b|\bno oath\b", s, re.I):
            continue
        d = bad[0]
        ev = next((e for e in d.authentication.evidence), None)
        out.append(_issue("affidavit", CRITICAL, caserecord.STATUS["conflict"], s,
                          f"[{d.n}] `{d.filename}` — {d.authentication.label}"
                          + (f": \"{ev.line[:160]}\" (p. {ev.page})" if ev else ""),
                          "Do not describe the affidavit as sworn, affirmed or attested unless a properly verified copy "
                          "is produced."))
    return out[:2]


_CASE_NO_TEXT = re.compile(r"\b(?:petition|case|suit|application|appeal|complaint|o\.?s\.?|m\.?j\.?|hma|writ petition|"
                           r"crl\.?|criminal|civil|misc\.?)\s*(?:no\.?|number|case no\.?)\s*[:.]?\s*"
                           r"([A-Z]{0,10}\s*[/-]?\s*\d{1,6}\s*(?:/|of|-)\s*(?:19|20)\d{2})|"
                           r"\b([A-Z]{2,10}/\d{1,6}/(?:19|20)\d{2})\b|\bCNR\s*(?:no\.?)?\s*[:.]?\s*([A-Z]{4}\d{12})\b", re.I)


def _norm_no(v: str) -> str:
    return re.sub(r"\s+|of", "", v.lower()).replace("-", "/")


def _case_numbers(text: str, rec, allowed: str) -> list[dict]:
    known = {_norm_no(m.value) for m in rec.case_numbers}
    allowed_n = _norm_no(allowed)
    out = []
    for m in _CASE_NO_TEXT.finditer(text):
        v = next(g for g in m.groups() if g)
        if "●" in v:
            continue
        if _norm_no(v) in known or _norm_no(v) in allowed_n:
            continue
        documented = "; ".join(f"{x.value} ([{x.n}] `{x.filename}` p. {x.page})" for x in rec.case_numbers[:3])
        out.append(_issue("case_number", CRITICAL, caserecord.STATUS["verify"], m.group(0),
                          f"Case number(s) in the documents: {documented}" if documented else
                          "No case number is documented in any case document or in the case details.",
                          "Use only a case number shown in the court record; otherwise leave a placeholder."))
    return out[:3]


_HEARING = re.compile(r"\b(?:hearing|next date|listed (?:on|for)|adjourned (?:to|till)|returnable on|posted (?:to|for|on))\b",
                      re.I)


def _known_dates(rec, allowed: str) -> set[date]:
    found = {d for t in rec.texts for d, _ in datefind.find_dates(t)}
    found |= {d for d, _ in datefind.find_dates(allowed)}
    return found


_CASEY = re.compile(r"\b(?:petitioner|respondent|husband|wife|marri\w*|separat\w*|incident|hearing|filed|presented|"
                    r"mediat\w*|affidavit|petition|the parties|deponent|notice|summons|decree|session)\b", re.I)


def _dates(text: str, rec, allowed: str) -> list[dict]:
    known = _known_dates(rec, allowed) | {date.today()}
    out, seen = [], set()
    for s in _sentences(text):
        if not _CASEY.search(s) or re.match(r"\s*not in the provided sources", s, re.I):
            continue
        for d, raw in datefind.find_dates(s):
            if d in known or d in seen:
                continue
            seen.add(d)
            hearing = bool(_HEARING.search(s))
            out.append(_issue("hearing_date" if hearing else "date", CRITICAL if hearing else WARNING,
                              caserecord.STATUS["verify"], s,
                              f"{raw} appears in none of the {len(rec.documents)} case documents"
                              + (" or the case details" if rec.dossier else "") + ".",
                              "Confirm this date from the court record before relying on it." if hearing else
                              "Check where this date comes from; it is not in the case file."))
    return out[:4]


_EVENT_RX = {e[0]: e[2] for e in caserecord.EVENTS if e[3]}


def _near_event(s: str, rx: re.Pattern, d: date) -> bool:
    """The date is written right after the event's own words ("separated on 3 June 2025", "date of marriage: …")."""
    for m in rx.finditer(s):
        if any(x == d for x, _ in datefind.find_dates(s[m.end(): m.end() + 60])):
            return True
    return False


def _event_dates(text: str, rec, allowed: str = "") -> list[dict]:
    out = []
    known = _known_dates(rec, allowed)
    for key, rx in _EVENT_RX.items():
        rec_dates = {e.date for e in rec.events if e.event == key and e.kind != "document date"}
        if not rec_dates:
            continue
        for s in _sentences(text):
            if not rx.search(s):
                continue
            for d, raw in datefind.find_dates(s):
                # A date found elsewhere in the case file (a filing date typed in the case details, a signature date)
                # is only a conflicting event date when it is written as that event's date.
                if d in known and not _near_event(s, rx, d):
                    continue
                if d.isoformat() in rec_dates or not any(abs((d - date.fromisoformat(x)).days) < 4000 for x in rec_dates):
                    continue
                # Another event's date in the same sentence (e.g. "married in 2021 and separated on 1 May 2025")
                if any(d.isoformat() == e.date for e in rec.events if e.event != key):
                    continue
                srcs = "; ".join(f"{datefind.long_form(date.fromisoformat(e.date))} ([{e.n}] `{e.filename}` p. {e.page})"
                                 for e in rec.events if e.event == key)
                label = next(e[1] for e in caserecord.EVENTS if e[0] == key)
                out.append(_issue("event_date", CRITICAL, caserecord.STATUS["conflict"], s,
                                  f"{label} date in the documents: {srcs}",
                                  "Resolve which date is correct from the original documents; do not choose one "
                                  "silently."))
    return out[:3]


_NAME_ROLE = re.compile(r"\b(petitioner|respondent|applicant|plaintiff|defendant)\s*,?\s*(?:namely\s+)?"
                        r"(?:Mr\.?|Mrs\.?|Ms\.?|Smt\.?|Shri\.?|Dr\.?)?\s*([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,2})\b"
                        r"|\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,2})\s*\((?:the\s+)?(petitioner|respondent|applicant|plaintiff|"
                        r"defendant)\b")
_NOT_NAME = {"Family Court", "High Court", "Supreme Court", "Hindu Marriage", "Marriage Act", "Section", "The Court"}


def _names(text: str, rec, allowed: str) -> list[dict]:
    names = caserecord.party_names(rec)
    if not names:
        return []
    corpus = (rec.all_text() + "\n" + allowed).lower()
    out, seen = [], set()
    for m in _NAME_ROLE.finditer(text):
        role, name = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
        role = role.lower()
        if not name or name in seen or any(name.startswith(x) for x in _NOT_NAME):
            continue
        seen.add(name)
        if name.lower() not in corpus:
            out.append(_issue("party_name", CRITICAL, caserecord.STATUS["conflict"], m.group(0),
                              "Parties named in the documents: " + "; ".join(f"{r}: {', '.join(v)}" for r, v in names.items()),
                              "Use the names exactly as they appear in the pleadings."))
            continue
        other = [r for r, v in names.items() if r != role and any(name.lower() in x.lower() for x in v)]
        if other and not any(name.lower() in x.lower() for x in names.get(role, [])):
            out.append(_issue("party_role", CRITICAL, caserecord.STATUS["conflict"], m.group(0),
                              f"{name} is the {other[0]} in the documents ("
                              + "; ".join(f"{r}: {', '.join(v)}" for r, v in names.items()) + ")",
                              "Correct the party's role."))
    return out[:3]


_COURT_STATUS = re.compile(r"\b(?:decree|divorce|order|maintenance|custody|injunction|bail)\b[^.]{0,40}\b(?:was|has been|is "
                           r"hereby|stands)\s+(?:granted|passed|issued|made|allowed|rejected|dismissed)\b|"
                           r"\bthe (?:learned |hon'?ble )?(?:family |district |civil |sessions |high )?court (?:has |had )?"
                           r"(?:granted|allowed|dismissed|decreed|held|found|ordered|directed|observed|concluded|ruled)\b",
                           re.I)


# A sentence about a precedent (its own trial court, High Court, appeal) is not a statement about this case's status.
_PRECEDENT = re.compile(r"\bv(?:s)?\.\s|\bversus\b|\bjudgments?\b|\bprecedents?\b|\bsupreme court\b|\bhigh court\b|"
                        r"\bin that case\b|\bthe (?:apex|appellate) court\b|\bheadnote\b", re.I)
_OTHER_SOURCES = {"judgment", "web", "news", "bare_act"}


def _court_status(text: str, rec, cite_roles: dict[int, str] | None = None) -> list[dict]:
    if rec.has_orders:
        return []
    out = []
    for s in _sentences(text):
        cites = {int(n) for n in re.findall(r"\[(\d{1,2})\]", s)}
        if _PRECEDENT.search(s) or any((cite_roles or {}).get(n) in _OTHER_SOURCES for n in cites):
            continue
        if _COURT_STATUS.search(s) and not _NEG.search(s) and not re.search(r"\b(?:may(?!\s+\d)|might|would|could|should|if|"
                                                                            r"whether|unless|until|seek\w*|pray\w*|"
                                                                            r"request\w*|whatever|any)\b", s, re.I):
            out.append(_issue("court_status", CRITICAL, caserecord.STATUS["conflict"], s, rec.findings,
                              "State only what a court order on file shows; there is none."))
    return out[:2]


_AS_FACT = re.compile(r"\b(?:it is|it has been|it stands|it was)\s+(?:proved|proven|established|admitted|undisputed|an admitted "
                      r"fact)\b|\bhas been (?:proved|proven|established)\b|\bthe respondent (?:committed|is guilty of|was "
                      r"guilty of|inflicted|subjected (?:her|him|the petitioner) to (?:mental |physical )?cruelty|treated "
                      r"(?:her|him|the petitioner) with cruelty)\b|\bthe petitioner (?:was|has been) (?:subjected to|a victim "
                      r"of) (?:mental |physical )?cruelty\b", re.I)


def _allegations(text: str, rec) -> list[dict]:
    if rec.has_orders:
        return []
    out = []
    for s in _sentences(text):
        if _AS_FACT.search(s) and not _NEG.search(s) and not _HEDGE.search(s):
            out.append(_issue("allegation_as_fact", WARNING, caserecord.CLAIM["allegation"], s,
                              "In the documents this is a party's allegation; no court order or independent record "
                              "establishes it.",
                              "Attribute it (\"the petitioner alleges…\") or cite evidence that proves it."))
    return out[:3]


_RESP_SAYS = re.compile(r"\bthe respondent(?:'s)?\s+(?:states?|stated|admits?|admitted|contends?|contended|repl(?:y|ies|ied)|"
                        r"claims?|claimed|denies|denied|says|said|maintains?|maintained|submits?|submitted|argues?|"
                        r"argued|asserts?|asserted|version|reply|written statement|defen[cs]e)\b", re.I)
_RECORDED = re.compile(r"\bmediat\w*|\brecord\w*|\breport\w*|\baccording to\b|\bnot on file\b|\bno (?:written|respondent)",
                       re.I)


def _respondent(text: str, rec, cite_roles: dict[int, str]) -> list[dict]:
    if rec.respondent_docs:
        return []
    out = []
    for s in _sentences(text):
        if s.lstrip().startswith("|"):
            continue
        if not _RESP_SAYS.search(s) or _RECORDED.search(s) or _NEG.search(s):
            continue
        cites = {int(n) for n in re.findall(r"\[(\d{1,2})\]", s)}
        if any(cite_roles.get(n) == "mediator_report" for n in cites):
            continue
        out.append(_issue("respondent_unsourced", WARNING, caserecord.STATUS["verify"], s, rec.respondent,
                          "Label the respondent's position as recorded by the mediator (with its source), or say "
                          "that no respondent document is on file."))
    # Comparison tables: the "Respondent's version" column.
    for table in re.findall(r"((?:^\s*\|.*\|\s*$\n?){3,})", text, re.M):
        rows = [r.strip().strip("|").split("|") for r in table.strip().splitlines()]
        head = [c.strip().lower() for c in rows[0]]
        col = next((i for i, c in enumerate(head) if "respondent" in c), None)
        if col is None:
            continue
        for r in rows[2:]:
            if col >= len(r):
                continue
            cell = r[col].strip()
            if not cell or cell in ("—", "-", "–") or re.search(r"mediat|recorded|not on file|no respondent|none|not stated|"
                                                               r"absent|no response|no reply|not available|n/?a", cell, re.I):
                continue
            cites = {int(n) for n in re.findall(r"\[(\d{1,2})\]", cell)}
            if any(cite_roles.get(n) == "mediator_report" for n in cites):
                continue
            out.append(_issue("respondent_column", WARNING, caserecord.STATUS["verify"], cell, rec.respondent,
                              "Mark the respondent's column as a mediator-recorded position (with its source) or "
                              "as \"No respondent document on file\"."))
    return out[:4]


# ── Entry points ──────────────────────────────────────────────────────────────────────────────────────────────────
def validate(text: str, rec, *, allowed: str = "", cite_roles: dict[int, str] | None = None) -> list[dict]:
    """Issues found in `text` (an answer or a draft) against the case record. `allowed`: other text the answer may
    rely on (source passages, the case details typed by the user). `cite_roles`: {citation number: document role}."""
    if rec is None or not rec.documents:
        return []
    body = _clean(text)
    allowed = f"{allowed}\n{rec.dossier}"
    issues = (_affidavit(body, rec) + _case_numbers(body, rec, allowed) + _event_dates(body, rec, allowed)
              + _dates(body, rec, allowed) + _names(body, rec, allowed) + _court_status(body, rec, cite_roles)
              + _allegations(body, rec) + _respondent(body, rec, cite_roles or {}))
    seen, out = set(), []
    conflicting = {i["said"] for i in issues if i["kind"] == "event_date"}
    for i in issues:
        k = (i["kind"], i["said"])
        if i["kind"] == "date" and i["said"] in conflicting:   # already reported as a conflicting event date
            continue
        if k not in seen:
            seen.add(k)
            out.append(i)
    return out


_KIND = {"affidavit": "Mischaracterised affidavit", "case_number": "Unsupported case number",
         "hearing_date": "Hearing date not in the record", "date": "Date not in the case file",
         "event_date": "Conflicting date", "party_name": "Party name not in the documents",
         "party_role": "Party role mismatch", "court_status": "Court status not supported",
         "allegation_as_fact": "Allegation presented as fact", "respondent_unsourced": "Respondent's position without source",
         "respondent_column": "Respondent's version not labelled", "judgment": "Unverified judgment",
         "provision": "Legal provision not verified"}


def _cell(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("|", "/")).strip()


def render(issues: list[dict], checks: int | None = None) -> str:
    if not issues:
        return ("\n\n*✓ Consistency check: nothing in this answer conflicts with the case record (document roles, "
                "authentication, parties, case number, dates, court status).*")
    crit = sum(1 for i in issues if i["severity"] == CRITICAL)
    out = ["", "", f"### ⚠️ Consistency check against the case record — {len(issues)} point(s) need verification"
           + (f" ({crit} critical)" if crit else ""), "",
           "Nothing below was changed in the answer above; both versions are shown so you can verify them.", "",
           "| Issue | Status | In this answer | In the case record | What to verify |", "|---|---|---|---|---|"]
    for i in issues:
        out.append(f"| {'**' + _KIND.get(i['kind'], i['kind']) + '**'}{' (critical)' if i['severity'] == CRITICAL else ''} "
                   f"| **{i['label']}** | {_cell(i['said'])} | {_cell(i['record'])} | {_cell(i['action'])} |")
    return "\n".join(out)
