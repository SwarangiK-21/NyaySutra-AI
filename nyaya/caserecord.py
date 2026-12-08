"""The centralised case record: what the case file establishes, built by code from the full text of every document and
shared by every module (document analysis, legal research, drafting and the consistency validator).

It extends the fact sheet in docfacts (document roles, sections, dates with their kind) with:

* document AUTHENTICATION status — unsigned, oath not administered, certified copy, fictional / sample… — taken from the
  document's own words (the line is kept as evidence), so a later module cannot call an unsworn affidavit "duly sworn";
* PARTIES, CASE NUMBERS and COURT as written in the documents (with the page and line), or "not documented";
* KEY EVENTS (marriage, separation, filing / presentation) with every date given for them, and CONFLICTS when documents
  give different dates for the same event;
* EVIDENCE actually on file vs. documents only referred to ("not attached", "to be produced");
* each side's POSITION, the RELIEF sought, the PROCEEDINGS and their OUTCOME, and provisions MENTIONED in the documents;
* MISSING information, decided by searching the full text of every document — never one document alone.

Every fact keeps its file, page, section, the supporting passage (verbatim), the party responsible, its claim type
(party allegation, mediator-recorded statement, documentary fact, judicial finding…) and its verification status.
Nothing here calls a language model, so every question about the same matter starts from the same record.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date

from . import citations, datefind, docfacts

# ── Labels shared with the UI and the validator (Module 2 and Module 9 of the specification) ─────────────────────────
AUTH = {
    "authenticated": "Authenticated document",
    "signed": "Signed but authentication not established",
    "unsigned": "Unsigned document",
    "affidavit_verified": "Affidavit with oath/attestation verified",
    "affidavit_not_established": "Affidavit with oath/attestation not established",
    "incomplete": "Unauthenticated or incomplete document",
    "sample": "Fictional/sample/testing document",
    "unknown": "Authentication status unknown",
}
CLAIM = {
    "allegation": "Party allegation",
    "admission": "Admission",
    "recorded": "Mediator-recorded statement",
    "documentary": "Documentary fact",
    "extracted": "Extracted from document",
    "inference": "Legal inference",
    "finding": "Judicial finding",
}
STATUS = {
    "source": "Source verified",
    "verify": "Requires verification",
    "unavailable": "Information unavailable",
    "conflict": "Conflicting sources",
}

# ── Authentication ─────────────────────────────────────────────────────────────────────────────────────────────────
_SAMPLE = re.compile(r"\b(?:fictional|for (?:software )?testing|testing only|test(?:ing)? purposes?|dummy|specimen|"
                     r"sample (?:petition|affidavit|report|document|pleading)|not a (?:real|valid|genuine)\b|"
                     r"(?:are|is) invented)\b", re.I)
_OATH_NOT = re.compile(r"\bno oath\b|\boath (?:has|was) not\b|\b(?:has|have|was|were) not (?:been )?(?:actually )?"
                       r"(?:sworn|affirmed|notari[sz]ed|attested|authenticated|administered)\b|\bno notary\b|"
                       r"\bnot (?:sworn|affirmed|notari[sz]ed|attested)\b|\bmust not be (?:signed|sworn|notari[sz]ed)|"
                       r"\bunsworn\b|\bwithout (?:oath|attestation|notari[sz]ation)\b", re.I)
_JURAT = re.compile(r"\b(?:sworn|solemnly affirmed|affirmed|identified)\b[^\n]{0,80}\bbefore me\b|"
                    r"\b(?:notary(?: public)?|oath commissioner|commissioner (?:for|of) oaths)\b[^\n]{0,80}"
                    r"\b(?:seal|reg(?:istration)?\.?\s*no|signature)\b", re.I)
_CERTIFIED = re.compile(r"\bcertified (?:true )?copy\b|\btrue copy attested\b|\bdigitally signed by\b", re.I)
_SIGNED = re.compile(r"\bsd/-|\(sd\.?\)|\bsigned by\b|\bdigitally signed\b|^\s*/s/", re.I | re.M)
_SIG_LABEL = (r"(?:signature|signed|deponent|declarant|mediator|advocate|counsel|identifying witness|witness|"
              r"petitioner|respondent|applicant|plaintiff|defendant|complainant|authori[sz]ed signatory)")
_BLANK_SIG = re.compile(rf"^\s*{_SIG_LABEL}[^:\n]{{0,40}}:\s*(?:_{{3,}}|\.{{4,}}|\[\s*(?:blank|not signed)\s*\])\s*$", re.I | re.M)


@dataclass
class Evidence:
    line: str
    page: int


@dataclass
class Authentication:
    key: str
    label: str
    also: list[str] = field(default_factory=list)      # other categories that also apply (e.g. sample, unsigned)
    evidence: list[Evidence] = field(default_factory=list)
    note: str = ""


def _lines(page_text: str):
    for page, text in docfacts._pages(page_text):
        for ln in text.split("\n"):
            if ln.strip():
                yield page, ln.strip()


def _first(rx: re.Pattern, page_text: str) -> Evidence | None:
    """The first sentence matching rx, with its page (the sentence, not the whole paragraph, is the evidence)."""
    for page, ln in _lines(page_text):
        m = rx.search(ln)
        if m:
            pos = 0
            for sent in re.split(r"(?<=[.;!?])\s+", ln):
                start = ln.find(sent, pos)
                if start <= m.start() < start + len(sent):
                    return Evidence(sent.strip()[:240], page)
                pos = start + len(sent)
            return Evidence(ln[:240], page)
    return None


def authentication(page_text: str, role: str, filename: str = "", quality: dict | None = None) -> Authentication:
    """The document's authentication status from its own words: a line saying no oath was administered, blank
    signature lines, a jurat, "certified copy"… The evidence lines are kept so every module can quote them."""
    sample = _first(_SAMPLE, page_text)
    oath_not = _first(_OATH_NOT, page_text)
    jurat = _first(_JURAT, page_text)
    certified = _first(_CERTIFIED, page_text)
    signed = _first(_SIGNED, page_text)
    blank = [Evidence(ln[:240], p) for p, ln in _lines(page_text) if _BLANK_SIG.match(ln)]
    incomplete = bool(quality and (quality.get("missing_printed_pages") or quality.get("garbled_pages") or
                                   quality.get("empty_pages") or quality.get("warnings")))
    is_affidavit = role in ("petitioner_affidavit", "respondent_affidavit") or "affidavit" in filename.lower()
    evidence: list[Evidence] = []
    if is_affidavit and jurat and not oath_not:
        key, note = "affidavit_verified", ("Oath/attestation is recorded in the document's jurat; the original seal and "
                                           "signature have not been inspected.")
        evidence.append(jurat)
    elif is_affidavit:
        key = "affidavit_not_established"
        note = ("The document itself states that no oath / attestation took place." if oath_not else
                "No jurat (sworn or affirmed before a notary or oath commissioner) appears in the document.")
        if oath_not:
            evidence.append(oath_not)
    elif certified:
        key, note = "authenticated", "The document describes itself as a certified / digitally signed copy."
        evidence.append(certified)
    elif incomplete:
        key, note = "incomplete", "Extraction found problems: " + "; ".join((quality or {}).get("warnings") or
                                                                              ["missing, blank or unreadable pages"])
    elif blank and not signed:
        key, note = "unsigned", "Its signature line(s) are blank."
    elif signed:
        key, note = "signed", "The document is marked as signed; no attestation or certification is recorded."
        evidence.append(signed)
    else:
        key, note = "unknown", "The document says nothing about signature, oath or certification."
    also = []
    if blank and key != "unsigned":
        also.append(AUTH["unsigned"])
    if incomplete and key != "incomplete":
        also.append(AUTH["incomplete"])
    if sample:
        also.append(AUTH["sample"])
    evidence += blank[:2]
    if sample:
        evidence.append(sample)
    seen, uniq = set(), []
    for e in evidence:
        if (e.line, e.page) not in seen:
            seen.add((e.line, e.page))
            uniq.append(e)
    return Authentication(key, AUTH[key], also, uniq[:4], note)


# ── Parties, case numbers, court ───────────────────────────────────────────────────────────────────────────────────
_ROLE_WORDS = r"(?:petitioner|respondent|applicant|plaintiff|defendant|complainant|accused|appellant|opponent|mediator)"
_NAME = r"((?:(?:mr|mrs|ms|smt|shri|dr)\.?\s+)?[A-Z][A-Za-z.'-]+(?:\s+[A-Z][A-Za-z.'-]+){1,4})"
_PARTY_RX = [
    re.compile(rf"^\s*{_ROLE_WORDS.replace('(?:', '(')}s?\s*(?:\||:|—|–|-)\s*{_NAME}", re.I),        # Petitioner | Name
    re.compile(rf"^\s*{_NAME}\s*(?:—|–|-|,)\s*{_ROLE_WORDS.replace('(?:', '(')}\b", re.I),           # Name — Petitioner
    re.compile(rf"^\s*{_NAME}\s*\(\s*{_ROLE_WORDS.replace('(?:', '(')}\b", re.I),                    # Name (Petitioner …)
]
_NOT_A_NAME = re.compile(r"^(?:the|in|versus|vs|and|of|date|place|signature|deponent|court|petition|affidavit|"
                         r"identifying)\b", re.I)


@dataclass
class Mention:
    value: str
    n: int
    filename: str
    page: int
    line: str
    note: str = ""


def _clean_name(s: str) -> str:
    s = re.sub(r"\s*\(.*$", "", s).strip(" .,-—–|")
    return re.sub(r"\s+", " ", s)


def parties(page_text: str, n: int, filename: str) -> dict[str, list[Mention]]:
    out: dict[str, list[Mention]] = {}
    for page, ln in _lines(page_text):
        for i, rx in enumerate(_PARTY_RX):
            m = rx.match(ln)
            if not m:
                continue
            role, name = (m.group(1), m.group(2)) if i == 0 else (m.group(2), m.group(1))
            name = _clean_name(name)
            if _NOT_A_NAME.match(name) or len(name.split()) < 2 or re.search(r"\d|_", name):
                continue
            out.setdefault(role.lower(), []).append(Mention(name, n, filename, page, ln[:200]))
            break
    return out


_CASE_NO = re.compile(r"\b(?:[A-Z][A-Za-z.()]{0,20}\s+)?(?:No\.?|Number)\s*[:.]?\s*"
                      r"([A-Z]{1,10}(?:\.[A-Z]{1,5})*\s*[/-]\s*\d{1,6}\s*[/-]\s*(?:19|20)\d{2}|\d{1,6}\s*(?:/|of)\s*(?:19|20)\d{2})"
                      r"|\b([A-Z]{2,10}/\d{1,6}/(?:19|20)\d{2})\b|\b([A-Z]{4}\d{12})\b")
_FICTIONAL_NOTE = re.compile(r"\b(?:fictional|test identifier|illustrative|sample|dummy)\b", re.I)
_COURT = re.compile(r"^\s*(?:in\s+the\s+)?((?:hon'?ble\s+)?(?:the\s+)?(?:family|district|civil|sessions|high|supreme|"
                    r"magistrate'?s?|metropolitan|consumer|motor accidents claims?|labour|commercial)?\s*court\b[^\n|]{0,60})",
                    re.I)


def identifiers(page_text: str, n: int, filename: str) -> tuple[list[Mention], list[Mention]]:
    nums, courts = [], []
    for page, ln in _lines(page_text):
        for m in _CASE_NO.finditer(ln):
            v = re.sub(r"\s+", "", next(g for g in m.groups() if g)).replace("of", "/")
            nums.append(Mention(v, n, filename, page, ln[:200],
                                "the document marks it as fictional / illustrative" if _FICTIONAL_NOTE.search(ln) else ""))
        if re.match(r"^\s*in\s+the\s+", ln, re.I) or re.search(r"\bcourt,\s+[A-Z]", ln):
            m = _COURT.search(ln.split("|")[-1] if "|" in ln else ln)
            if m and "court" in m.group(1).lower():
                courts.append(Mention(re.sub(r"\s+", " ", m.group(1)).strip(" ,."), n, filename, page, ln[:200]))
    return nums, courts


def _norm_court(s: str) -> str:
    s = re.sub(r"^(?:the\s+)?", "", s.lower())
    return re.sub(r"\bcourt,\s*", "court at ", s).replace(" ,", ",").split(",")[0].strip()


# ── Key events ─────────────────────────────────────────────────────────────────────────────────────────────────────
EVENTS = [   # (key, label, pattern on the line, a single date expected — so different dates are a conflict)
    ("marriage", "Marriage", re.compile(r"\bdate of marriage\b|\bmarried\b|\bsolemni[sz]\w*|\bwedding\b|"
                                        r"\bmarriage\s+(?:was|took place|held|ceremony|registered)", re.I), True),
    ("separation", "Separation / living apart", re.compile(r"\bseparat\w*|\bliving apart\b|\bleft the matrimonial\b|"
                                                           r"\bstopped cohabit\w*|\b(?:living|lived|live) separately\b",
                                                           re.I), True),
    ("filing", "Filing / presentation of the petition", re.compile(r"\b(?:filed|presented|instituted|registered)\s+on\b|"
                                                                   r"\bdate of (?:filing|presentation|institution)\b", re.I), True),
    ("incident", "Alleged incident", re.compile(r"\bincident|\bargument|\bdispute|\bquarrel|\bassault|\binsult\w*|"
                                                r"\babuse\w*|\bharass\w*", re.I), False),
    ("mediation", "Mediation step", re.compile(r"\bmediat\w*|\breferral date\b|\bsession\s*\d", re.I), False),
    ("hearing", "Hearing / next date", re.compile(r"\bhearing\b|\bnext date\b|\blisted (?:on|for)\b|\badjourn\w*", re.I),
     False),
]


@dataclass
class EventDate:
    event: str
    label: str
    date: str          # ISO
    n: int
    filename: str
    page: int
    section: str
    line: str
    kind: str          # event | document date | procedural
    party: str


@dataclass
class Conflict:
    topic: str
    detail: str
    versions: list[dict]


# ── Evidence and sections ──────────────────────────────────────────────────────────────────────────────────────────
_EVID_HEAD = re.compile(r"\b(?:documents?|annexures?|exhibits?|evidence|list of documents|enclosures?)\b", re.I)
_NOT_ATTACHED = re.compile(r"\bnot (?:attached|annexed|enclosed|filed|produced)\b|\bto be produced\b|\bwill be produced\b|"
                           r"\bif required\b|\bnot on record\b", re.I)
_ANNEXED = re.compile(r"\b(?:annexed|attached|enclosed|marked as (?:exhibit|annexure))\b", re.I)
_RELIEF_HEAD = re.compile(r"\b(?:relief|prayer)", re.I)
_FACTS_HEAD = re.compile(r"\b(?:facts|allegations?|grounds|particulars|background|statement)\b", re.I)
_POSITION_HEAD = re.compile(r"\b(petitioner|respondent|applicant|plaintiff|defendant)'?s?\b[^\n]{0,30}\b(?:position|version|"
                            r"case|defen[cs]e|stand)\b", re.I)
_OUTCOME = re.compile(r"\boutcome\b|\bconcluded\b|\bno settlement\b|\bsettle(?:d|ment)\b|\bdecree\b|\bdisposed\b|"
                      r"\bunable to reach\b|\bfailed\b", re.I)
_SIG_START = re.compile(r"^\s*(?:place|date)\s*:", re.I)


@dataclass
class Passage:
    category: str          # allegation | position | relief | proceedings | outcome | evidence | statement
    text: str
    n: int
    filename: str
    page: int
    section: str
    party: str
    claim: str             # CLAIM label
    status: str            # STATUS label
    note: str = ""


def _section_blocks(page_text: str):
    """(section label, heading, page, [lines]) for every numbered section, in order; text before the first section is
    the document head (label '')."""
    blocks, cur = [], ("", "", 1, [])
    for page, ln in _lines(page_text):
        m = docfacts._NUMBERED.match(ln)
        if m and not m.group(2).strip().endswith(".") and len(m.group(2).split()) <= 12:
            blocks.append(cur)
            cur = (f"§{m.group(1)}", m.group(2).strip(), page, [])
            continue
        if _SIG_START.match(ln) and cur[0]:
            blocks.append(cur)
            cur = ("", "signature block", page, [])
        cur[3].append((page, ln))
    blocks.append(cur)
    return [b for b in blocks if b[3] or b[1]]


def _claim_for(role: str, line: str) -> tuple[str, str]:
    if role == "court_order":
        return CLAIM["finding"], STATUS["source"]
    if role == "mediator_report":
        return CLAIM["recorded"], STATUS["verify"]
    if role == "evidence":
        return CLAIM["documentary"], STATUS["verify"]
    if role in docfacts.RESPONDENT_AUTHORED and re.search(r"\badmit\w*\b", line, re.I):
        return CLAIM["admission"], STATUS["verify"]
    if re.search(r"\balleg\w*", line, re.I) or role in ("petitioner_pleading", "petitioner_affidavit",
                                                         *docfacts.RESPONDENT_AUTHORED):
        return CLAIM["allegation"], STATUS["verify"]
    return CLAIM["extracted"], STATUS["source"]


# ── The record ─────────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass
class DocumentEntry:
    n: int
    doc_id: str
    filename: str
    pages: int | None
    role: str
    role_label: str
    party: str
    status_of_statements: str
    sections: list[dict]
    authentication: Authentication


@dataclass
class CaseRecord:
    documents: list[DocumentEntry]
    parties: dict[str, list[Mention]]
    case_numbers: list[Mention]
    courts: list[Mention]
    events: list[EventDate]
    conflicts: list[Conflict]
    passages: list[Passage]
    evidence_on_file: list[str]
    evidence_not_attached: list[Passage]
    provisions_mentioned: list[Mention]
    missing: list[dict]
    respondent: str
    findings: str
    has_orders: bool
    respondent_docs: bool
    facts: list = field(default_factory=list, repr=False)      # docfacts.DocFacts, for the existing checks
    texts: list = field(default_factory=list, repr=False)      # the documents' "[p. N]" full text
    dossier: str = field(default="", repr=False)               # case details typed by the user (not a document)

    def to_json(self) -> dict:
        d = asdict(self)
        for k in ("facts", "texts", "dossier"):
            d.pop(k, None)
        return d

    # Convenience used by the validator and drafting.
    def doc(self, n: int) -> DocumentEntry | None:
        return next((d for d in self.documents if d.n == n), None)

    def unsworn_affidavits(self) -> list[DocumentEntry]:
        return [d for d in self.documents if d.authentication.key == "affidavit_not_established"]

    def all_text(self) -> str:
        return "\n".join(self.texts)


def build(docs: list[dict], texts: list[str], *, quality: dict | None = None, dossier: str = "") -> CaseRecord:
    """docs: [{id, filename/title, pages, doc_type, meta?}], texts: the same documents' "[p. N]" full text.
    `quality`: {doc_id: meta.quality} from extraction. `dossier`: case details typed by the user."""
    facts = docfacts.build(docs, texts)
    summary = docfacts.summary_lines(facts)
    entries: list[DocumentEntry] = []
    party_names: dict[str, list[Mention]] = {}
    nums: list[Mention] = []
    courts: list[Mention] = []
    events: list[EventDate] = []
    passages: list[Passage] = []
    not_attached: list[Passage] = []
    provs: list[Mention] = []
    for f, d, text in zip(facts, docs, texts):
        q = (quality or {}).get(d["id"]) or ((d.get("meta") or {}).get("quality") if isinstance(d.get("meta"), dict) else None)
        auth = authentication(text, f.role, f.filename, q)
        entries.append(DocumentEntry(f.n, f.doc_id, f.filename, f.pages, f.role, f.role_label, f.party, f.status,
                                     [{"number": s.number, "heading": s.heading, "page": s.page} for s in f.sections],
                                     auth))
        for role, ms in parties(text, f.n, f.filename).items():
            party_names.setdefault(role, []).extend(ms)
        a, b = identifiers(text, f.n, f.filename)
        nums += a
        courts += b
        # Dates of key events.
        for m in f.dates:
            sentence = _sentence_with(m.line, m.date)
            for key, label, rx, _single in EVENTS:
                if rx.search(sentence) and not (key == "filing" and m.kind == "document date"):
                    events.append(EventDate(key, label, m.date.isoformat(), f.n, f.filename, m.page, m.section,
                                            sentence[:240], m.kind, f.party))
                    break
        # Sections by what they contain.
        for label, heading, page, lines in _section_blocks(text):
            if heading == "signature block":
                continue
            body = " ".join(ln for _, ln in lines).strip()
            if not body:
                continue
            sec = f"{label} {heading}".strip()
            pos = _POSITION_HEAD.search(heading)
            if _EVID_HEAD.search(heading) and label:
                head_not = bool(_NOT_ATTACHED.search(heading))
                for p, ln in lines:
                    if _SIG_START.match(ln):
                        break
                    if head_not or _NOT_ATTACHED.search(ln):
                        not_attached.append(Passage("evidence", ln[:240], f.n, f.filename, p, sec, f.party,
                                                    CLAIM["extracted"], STATUS["unavailable"],
                                                    "referred to but not attached / not on file"))
                    elif _ANNEXED.search(ln):
                        not_attached.append(Passage("evidence", ln[:240], f.n, f.filename, p, sec, f.party,
                                                    CLAIM["extracted"], STATUS["verify"],
                                                    "stated as annexed — not among the uploaded documents unless listed "
                                                    "as evidence on file"))
                continue
            if pos:
                side = pos.group(1).lower()
                claim, status = _claim_for(f.role, body)
                passages.append(Passage("position", body[:700], f.n, f.filename, page, sec,
                                        f"the {side}" + (" (as recorded by the mediator)" if f.role == "mediator_report"
                                                         else ""), claim, status))
            elif _RELIEF_HEAD.search(heading):
                passages.append(Passage("relief", body[:600], f.n, f.filename, page, sec, f.party,
                                        CLAIM["extracted"], STATUS["source"], "relief as requested by the party"))
            elif f.role == "mediator_report" and (_OUTCOME.search(heading) or _OUTCOME.search(body)):
                passages.append(Passage("outcome", body[:600], f.n, f.filename, page, sec, f.party,
                                        CLAIM["recorded"], STATUS["source"]))
            elif _FACTS_HEAD.search(heading) or f.role in ("petitioner_pleading", "petitioner_affidavit"):
                claim, status = _claim_for(f.role, body)
                passages.append(Passage("allegation" if claim == CLAIM["allegation"] else "statement", body[:700],
                                        f.n, f.filename, page, sec, f.party, claim, status))
        # Lines outside an evidence section that say a document is not attached.
        for p, ln in _lines(text):
            if docfacts._NUMBERED.match(ln):   # a heading ("4. Documents referred to (not attached)") is not an item
                continue
            if _NOT_ATTACHED.search(ln) and _EVID_HEAD.search(ln) and not any(x.text == ln[:240] for x in not_attached):
                not_attached.append(Passage("evidence", ln[:240], f.n, f.filename, p, "", f.party, CLAIM["extracted"],
                                            STATUS["unavailable"], "referred to but not attached / not on file"))
        # Mediation proceedings and outcome lines in the document head ("Outcome: No settlement reached").
        if f.role == "mediator_report":
            for p, ln in _lines(text):
                if re.match(r"^\s*(?:referral date|session\s*\d+|outcome|mediator)\s*:", ln, re.I):
                    passages.append(Passage("proceedings", ln[:240], f.n, f.filename, p, "", f.party,
                                            CLAIM["recorded"], STATUS["source"]))
        for p, ln in _lines(text):
            for r in citations.parse_refs(ln):
                if r.act:
                    provs.append(Mention(f"{'Article' if r.key.startswith('A') else 'Section'} {r.key[1:]} of the "
                                         f"{r.act}", f.n, f.filename, p, ln[:200],
                                         "the document marks it as illustrative" if _FICTIONAL_NOTE.search(ln) else ""))
    evidence_on_file = [f"[{e.n}] `{e.filename}`" for e in entries if e.role == "evidence"]
    rec = CaseRecord(entries, party_names, _dedupe(nums), _dedupe(courts), events, [], passages, evidence_on_file,
                     not_attached, _dedupe(provs), [], summary["respondent"], summary["findings"], summary["has_orders"],
                     summary["respondent_docs"], facts, list(texts), dossier)
    rec.conflicts = _conflicts(rec)
    rec.missing = _missing(rec)
    return rec


def _sentence_with(line: str, dt: date) -> str:
    """The sentence of a line (a whole paragraph in many files) that contains the date: an event is classified by its
    own sentence, not by a word elsewhere in the paragraph ("…during the marriage. On 18 March 2025 an argument…")."""
    for sent in re.split(r"(?<=[.;!?])\s+(?=[A-Z])", line):
        if any(d == dt for d, _ in datefind.find_dates(sent)):
            return sent.strip()
    return line


def _dedupe(ms: list[Mention]) -> list[Mention]:
    seen, out = set(), []
    for m in ms:
        k = (m.value.lower(), m.n)
        if k not in seen:
            seen.add(k)
            out.append(m)
    return out


def _conflicts(rec: CaseRecord) -> list[Conflict]:
    out: list[Conflict] = []
    for key, label, _rx, single in EVENTS:
        if not single:
            continue
        evs = [e for e in rec.events if e.event == key and e.kind != "document date"]
        dates = sorted({e.date for e in evs})
        if len(dates) > 1:
            out.append(Conflict(label, f"{len(dates)} different dates are given for the {label.lower()}",
                                [{"date": e.date, "source": f"[{e.n}] `{e.filename}` p. {e.page}"
                                                            + (f", {e.section.split(' ')[0]}" if e.section else ""),
                                  "line": e.line, "party": e.party} for e in evs]))
    for role, ms in rec.parties.items():
        names = {}
        for m in ms:
            names.setdefault(re.sub(r"^(?:mr|mrs|ms|smt|shri|dr)\.?\s+", "", m.value.lower()), m)
        if len(names) > 1:
            out.append(Conflict(f"Name of the {role}", f"the {role} is named differently in different documents",
                                [{"date": "", "source": f"[{m.n}] `{m.filename}` p. {m.page}", "line": m.line,
                                  "value": m.value} for m in names.values()]))
    nums = {}
    for m in rec.case_numbers:
        nums.setdefault(m.value.upper(), m)
    if len(nums) > 1:
        out.append(Conflict("Case number", "different case numbers appear in the documents",
                            [{"date": "", "source": f"[{m.n}] `{m.filename}` p. {m.page}", "line": m.line,
                              "value": m.value} for m in nums.values()]))
    return out


_MISSING_CHECKS = [   # (topic, words that would supply it anywhere in the case file, applies-to predicate)
    ("A written statement / reply by the respondent", None, None),
    ("A court order or judgment (no judicial finding exists)", None, None),
    ("Marriage certificate or registration record", re.compile(r"\bmarriage (?:certificate|registration|record)\b|"
                                                               r"\bcertificate of marriage\b|\bregistration of marriage\b",
                                                               re.I), "marriage"),
    ("Date of filing / presentation of the petition", None, "filing"),
    ("Proof of service of notice / summons on the other side", re.compile(r"\bserv(?:ed|ice)\b|\bsummons\b", re.I), None),
    ("Documentary evidence for the alleged incidents", None, "incident"),
    ("Signatures and attestation of the documents", None, None),
]


def _missing(rec: CaseRecord) -> list[dict]:
    n = len(rec.documents)
    text = rec.all_text()
    out = []
    keys = {e.event for e in rec.events}
    for topic, rx, needs in _MISSING_CHECKS:
        if needs and needs not in keys and needs != "filing":
            continue
        status, detail = None, ""
        if topic.startswith("A written statement"):
            if not rec.respondent_docs:
                status, detail = "absent", f"none of the {n} documents is authored by the respondent"
        elif topic.startswith("A court order"):
            if not rec.has_orders:
                status, detail = "absent", f"none of the {n} documents is a court order or judgment"
        elif topic.startswith("Date of filing"):
            if not any(e.event == "filing" for e in rec.events):
                status, detail = "absent", ("no document states when the petition was filed or presented (a document's "
                                            "own date is not its filing date)")
        elif topic.startswith("Documentary evidence"):
            if not rec.evidence_on_file:
                status, detail = "absent", "no exhibit, record or certificate supporting the incidents is on file"
        elif topic.startswith("Signatures"):
            bad = [d for d in rec.documents if d.authentication.key in ("unsigned", "affidavit_not_established", "unknown")
                   or AUTH["unsigned"] in d.authentication.also]
            if bad:
                status = "not established"
                detail = "; ".join(f"[{d.n}] `{d.filename}`: {d.authentication.label}" for d in bad)
        elif rx is not None:
            hits = [m.start() for m in rx.finditer(text)]
            referred = [p for p in rec.evidence_not_attached if rx.search(p.text)]
            if referred:
                status = "referred, not attached"
                detail = "; ".join(f"[{p.n}] `{p.filename}` p. {p.page}: \"{p.text[:120]}\"" for p in referred[:2])
            elif not hits:
                status, detail = "absent", f"not stated in any of the {n} documents"
        if status:
            out.append({"topic": topic, "status": status, "detail": detail, "label": STATUS["unavailable"]})
    return out


# ── Rendering ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _src(m) -> str:
    return f"[{m.n}] `{m.filename}` p. {m.page}"


def party_names(rec: CaseRecord) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for role, ms in rec.parties.items():
        for m in ms:
            if m.value not in out.setdefault(role, []):
                out[role].append(m.value)
    return out


def fact_sheet(rec: CaseRecord) -> str:
    """The CASE FACT SHEET given to the model with every answer about this matter (analysis, research, drafting)."""
    lines = [docfacts.fact_sheet(rec.facts)]
    lines.append("DOCUMENT AUTHENTICATION (from each document's own words — never describe a document as more "
                 "authenticated than this; an affidavit whose oath is not established is NOT a sworn affidavit):")
    for d in rec.documents:
        a = d.authentication
        ev = "; ".join(f"\"{e.line[:150]}\" (p. {e.page})" for e in a.evidence[:2])
        lines.append(f"- [{d.n}] `{d.filename}`: {a.label}" + (f" (also: {', '.join(a.also)})" if a.also else "")
                     + f". {a.note}" + (f" Evidence: {ev}" if ev else ""))
    names = party_names(rec)
    lines.append("PARTIES AS NAMED IN THE DOCUMENTS: " + ("; ".join(f"{r}: {', '.join(v)}" for r, v in names.items())
                                                         or "not stated in a recognisable form"))
    lines.append("CASE NUMBER IN THE DOCUMENTS: " + ("; ".join(
        f"{m.value} ({_src(m)}{'; ' + m.note if m.note else ''})" for m in rec.case_numbers[:4])
        or "not documented in any document — never invent one"))
    lines.append("COURT IN THE DOCUMENTS: " + ("; ".join(sorted({c.value for c in rec.courts}))
                                               or "not documented in any document"))
    key, seen = [], set()
    for e in rec.events:
        if e.event in ("marriage", "separation", "filing") and (e.event, e.date, e.n) not in seen:
            seen.add((e.event, e.date, e.n))
            key.append(e)
    lines.append("KEY EVENT DATES: " + ("; ".join(
        f"{e.label}: {datefind.long_form(date.fromisoformat(e.date))} ({e.party}, [{e.n}] p. {e.page})" for e in key)
        or "none found") + ". The filing / presentation date is "
        + ("stated above." if any(e.event == "filing" for e in key) else
           "NOT stated in any document — a document's own signature date is not its filing date."))
    if rec.conflicts:
        lines.append("CONFLICTS FOUND BY CODE: " + "; ".join(
            f"{c.topic}: " + " vs ".join(f"{v.get('value') or v.get('date')} ({v['source']})" for v in c.versions)
            for c in rec.conflicts))
    else:
        lines.append("CONFLICTS FOUND BY CODE: none in names, case numbers, marriage, separation or filing dates.")
    lines.append("EVIDENCE ON FILE: " + (", ".join(rec.evidence_on_file) or
                                         "no exhibit or documentary evidence is among the uploaded documents"))
    if rec.evidence_not_attached:
        lines.append("REFERRED TO BUT NOT ATTACHED / NOT ON FILE: " + "; ".join(
            f"\"{p.text[:110]}\" ([{p.n}] p. {p.page})" for p in rec.evidence_not_attached[:6]))
    if rec.missing:
        lines.append("MISSING FROM THE COMPLETE CASE FILE: " + "; ".join(
            f"{m['topic']} — {m['status']}" for m in rec.missing))
    if rec.dossier:
        lines.append("Case details typed by the user in the app (not documents; say so when relying on them): "
                     + re.sub(r"\s+", " ", rec.dossier)[:600])
    return "\n".join(lines)


def status_block(rec: CaseRecord, *, conflicts: bool = True, evidence: bool = True, missing: bool = False,
                 authentication: bool = True) -> str:
    """A code-built block appended to whole-case answers: authentication, evidence, conflicts (and missing items)."""
    out = ["", "", "### Case record (checked by code)"]
    if authentication:
        out += ["", "| Document | Role | Authentication status | Basis in the document |", "|---|---|---|---|"]
        for d in rec.documents:
            a = d.authentication
            basis = "; ".join(f"\"{e.line[:100]}\" (p. {e.page})" for e in a.evidence[:2]) or a.note
            out.append(f"| [{d.n}] `{d.filename}` | {d.role_label} | **{a.label}**"
                       + (f"<br>also: {', '.join(a.also)}" if a.also else "") + f" | {basis} |")
    if evidence:
        out += ["", "**Evidence actually on file:** " + (", ".join(rec.evidence_on_file) or
                                                         "none — no exhibit, certificate or record is among the uploaded "
                                                         "documents.")]
        if rec.evidence_not_attached:
            out.append("**Referred to but not attached:** " + "; ".join(
                f"{p.text[:110]} ([{p.n}] p. {p.page})" for p in rec.evidence_not_attached[:6]))
    if conflicts:
        if rec.conflicts:
            out += ["", "**Conflicts found by code:**", "", "| Topic | Version | Source | Status |", "|---|---|---|---|"]
            for c in rec.conflicts:
                for v in c.versions:
                    out.append(f"| {c.topic} | {v.get('value') or v.get('date')} | {v['source']} | **{STATUS['conflict']}** |")
        else:
            out += ["", "**Conflicts found by code:** none — the documents give the same names, case number and "
                        "marriage / separation dates wherever they state them."]
    if missing and rec.missing:
        out += ["", "| Missing from the complete case file | Status | Detail |", "|---|---|---|"]
        for m in rec.missing:
            out.append(f"| {m['topic']} | **{STATUS['unavailable']}** ({m['status']}) | {m['detail']} |")
    return "\n".join(out)


def own_parties(rec: CaseRecord | None, case: dict | None = None) -> list[str]:
    """Names of this matter's own parties (documents and case details) — its cause title is not a precedent."""
    names = [n for v in (party_names(rec).values() if rec is not None else []) for n in v]
    for k in ("title", "client_name", "opposite_party"):
        if case and case.get(k):
            names += re.split(r"\s+(?:vs?\.?|versus)\s+", str(case[k]), flags=re.I)
    return [n for n in names if n.strip()]


def draft_facts(rec: CaseRecord) -> list[dict]:
    """Facts established by code for a draft (origin "case"): authentication, parties, case number, key dates, evidence
    referred to but not attached and missing items — so a draft states them as the record does."""
    ref = "case record (checked by code)"
    out = []
    for d in rec.documents:
        a = d.authentication
        out.append(f"[case record] `{d.filename}` ({d.role_label}): {a.label}"
                   + (f"; also {', '.join(a.also)}" if a.also else "") + ".")
    names = party_names(rec)
    if names:
        out.append("[case record] Parties as named in the documents: "
                   + "; ".join(f"{r}: {', '.join(v)}" for r, v in names.items()) + ".")
    out.append("[case record] Case number: " + ("; ".join(f"{m.value} ({_src(m)})" for m in rec.case_numbers[:2])
                                                if rec.case_numbers else "not stated in any document — leave a placeholder")
               + ".")
    seen = set()
    for e in rec.events:
        if e.event in ("marriage", "separation", "filing") and (e.event, e.date) not in seen:
            seen.add((e.event, e.date))
            out.append(f"[case record] {e.label}: {datefind.long_form(date.fromisoformat(e.date))} — as stated by "
                       f"{e.party} ({_src(e)}).")
    if not any(e.event == "filing" for e in rec.events):
        out.append("[case record] Date of filing / presentation: not stated in any document (a document's signature "
                   "date is not its filing date).")
    for p in rec.evidence_not_attached[:4]:
        out.append(f"[case record] Referred to but not attached (to be produced): \"{p.text[:140]}\" ({_src(p)}).")
    for m in rec.missing:
        out.append(f"[case record] Not on file: {m['topic']} ({m['status']}).")
    out.append(f"[case record] {rec.respondent}")
    out.append(f"[case record] {rec.findings}")
    return [{"text": t, "origin": "case", "ref": ref} for t in out]


def facts_table(rec: CaseRecord, limit: int = 40) -> list[dict]:
    """Every extracted fact with its provenance (API / UI)."""
    out = []
    for e in rec.events:
        out.append({"category": e.label, "text": e.line, "file": e.filename, "n": e.n, "page": e.page,
                    "section": e.section, "passage": e.line, "party": e.party, "source_type": "Case document",
                    "claim": CLAIM["recorded"] if "mediator" in e.party else
                    (CLAIM["allegation"] if e.party.startswith("the petitioner") or e.party.startswith("the respondent")
                     else CLAIM["extracted"]),
                    "status": STATUS["source"], "date": e.date, "kind": e.kind})
    for p in rec.passages:
        out.append({"category": p.category, "text": p.text, "file": p.filename, "n": p.n, "page": p.page,
                    "section": p.section, "passage": p.text[:240], "party": p.party, "source_type": "Case document",
                    "claim": p.claim, "status": p.status})
    return out[:limit * 3]


# ── Loading for a case ─────────────────────────────────────────────────────────────────────────────────────────────
def for_case(case_id: str, docs: list[dict] | None = None, case: dict | None = None, limit: int = 20) -> CaseRecord:
    """The record of a case from its searchable documents (full text from the extraction store)."""
    import json as _json

    from . import cases as _cases, db, ingest
    if docs is None:
        docs = [dict(r) for r in db.conn().execute(
            "SELECT id, title, doc_type, COALESCE(meta->>'original_filename', filename) AS filename, pages, meta "
            "FROM documents WHERE case_id=? AND collection='case' AND status='ready' ORDER BY created_at, id", (case_id,))]
    docs = docs[:limit]
    quality = {}
    for d in docs:
        m = d.get("meta")
        if isinstance(m, str):
            try:
                m = _json.loads(m)
            except ValueError:
                m = {}
        quality[d["id"]] = (m or {}).get("quality") if isinstance(m, dict) else None
    texts = [ingest.page_text(d["id"]) for d in docs]
    if case is None and case_id:
        case = _cases.get_case(case_id)
    dossier = _dossier_line(case) if case else ""
    return build(docs, texts, quality=quality, dossier=dossier)


def _dossier_line(case: dict) -> str:
    keys = [("case_number", "case number"), ("cnr_number", "CNR"), ("court", "court"), ("filing_date", "filing date"),
            ("next_hearing_date", "next hearing"), ("client_name", "client"), ("opposite_party", "opposite party"),
            ("status", "status")]
    return "; ".join(f"{label}: {case.get(k)}" for k, label in keys if case.get(k))
