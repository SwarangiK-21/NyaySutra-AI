"""Old ↔ new criminal codes: IPC ↔ BNS, CrPC ↔ BNSS, Indian Evidence Act ↔ BSA, section by section.

Every mapping comes from data/code_converter/correspondence.json, built (scripts/build_code_correspondence.py) from the
official correspondence tables of the Ministry of Home Affairs — the NCRB "Corresponding Section Table" for each new
code, with sub-section detail from the BPR&D "Correspondence Table and Comparison Summary" where NCRB gives only the
whole section. Nothing here infers a mapping from section titles or from text similarity. Each side of a mapping is
linked to the official text in the app's library (library.lookup_provision), and every answer carries the note that
offences committed before 1 July 2024 stay under the old codes.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "code_converter" / "correspondence.json"

# code -> (short name, act title as the library stores it, the paired code, old or new)
CODES: dict[str, dict] = {
    "IPC": {"name": "IPC", "act": "Indian Penal Code", "title": "The Indian Penal Code, 1860", "pair": "BNS", "era": "old"},
    "CrPC": {"name": "CrPC", "act": "Code of Criminal Procedure", "title": "The Code of Criminal Procedure, 1973",
             "pair": "BNSS", "era": "old"},
    "IEA": {"name": "Evidence Act", "act": "Indian Evidence Act", "title": "The Indian Evidence Act, 1872", "pair": "BSA",
            "era": "old"},
    "BNS": {"name": "BNS", "act": "Bharatiya Nyaya Sanhita", "title": "The Bharatiya Nyaya Sanhita, 2023", "pair": "IPC",
            "era": "new"},
    "BNSS": {"name": "BNSS", "act": "Bharatiya Nagarik Suraksha Sanhita",
             "title": "The Bharatiya Nagarik Suraksha Sanhita, 2023", "pair": "CrPC", "era": "new"},
    "BSA": {"name": "BSA", "act": "Bharatiya Sakshya Adhiniyam", "title": "The Bharatiya Sakshya Adhiniyam, 2023",
            "pair": "IEA", "era": "new"},
}
NEW_OF = {"IPC": "BNS", "CrPC": "BNSS", "IEA": "BSA"}

# The note shown with every answer (the UI shows the same text from its hi / mr dictionaries).
COMMENCEMENT = "2024-07-01"
TRANSITION_NOTE = {
    "BNS": "The BNS applies to offences committed on or after 1 July 2024. An offence committed before 1 July 2024 "
           "stays under the IPC (repeal and savings: BNS section 358).",
    "BNSS": "The BNSS came into force on 1 July 2024. Offences committed before that date stay under the old codes, "
            "and an appeal, application, trial, inquiry or investigation pending on that date continues under the "
            "CrPC (BNSS section 531).",
    "BSA": "The BSA came into force on 1 July 2024. Offences committed before that date stay under the old codes, and "
           "a proceeding pending on that date continues under the Indian Evidence Act (BSA section 170).",
}
SAVINGS = {"BNS": "358", "BNSS": "531", "BSA": "170"}

# How lawyers write the codes (lower-case). Longest first when matching.
ALIASES: dict[str, str] = {
    "ipc": "IPC", "i.p.c": "IPC", "i.p.c.": "IPC", "indian penal code": "IPC", "penal code": "IPC",
    "crpc": "CrPC", "cr.p.c": "CrPC", "cr.p.c.": "CrPC", "cr pc": "CrPC", "cr. p. c.": "CrPC",
    "code of criminal procedure": "CrPC", "criminal procedure code": "CrPC",
    "iea": "IEA", "evidence act": "IEA", "indian evidence act": "IEA", "i.e.a": "IEA", "i.e.a.": "IEA",
    "bns": "BNS", "b.n.s": "BNS", "b.n.s.": "BNS", "bharatiya nyaya sanhita": "BNS", "bhartiya nyaya sanhita": "BNS",
    "bnss": "BNSS", "b.n.s.s": "BNSS", "b.n.s.s.": "BNSS", "bharatiya nagarik suraksha sanhita": "BNSS",
    "bhartiya nagrik suraksha sanhita": "BNSS", "bharatiya nagrik suraksha sanhita": "BNSS",
    "bsa": "BSA", "b.s.a": "BSA", "b.s.a.": "BSA", "bharatiya sakshya adhiniyam": "BSA",
    "bhartiya sakshya adhiniyam": "BSA",
}
_ALIAS_RE = re.compile(r"(?<![a-z])(" + "|".join(re.escape(a) for a in sorted(ALIASES, key=len, reverse=True))
                       + r")(?![a-z])", re.I)
_SEC = r"\d{1,3}[A-Z]{0,3}"
# "302", "498A", "65-B", "65 B" is not accepted (ambiguous); then sub-parts "(1)", "(1)(a)", "( 2 )".
_NUM = re.compile(r"(?<![\d.])(?P<num>\d{1,3})(?:-?(?P<letters>[A-Za-z]{1,3}))?(?![\dA-Za-z])"
                  r"(?P<sub>(?:\s*\(\s*[0-9a-zA-Z]{1,5}\s*\))*)")
_NOISE = re.compile(r"\b(?:u/s\.?|sections?|secs?\.?|ss?\.|under|of|the|clause|sub-?section|r/w|read\s+with)\b|धारा|कलम",
                    re.I)


class QueryError(ValueError):
    """The text names no section, or no code, or names several."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code   # machine-readable: no_section / no_code / several_codes / unknown_code


@lru_cache(maxsize=1)
def data() -> dict:
    return json.loads(DATA.read_text("utf-8"))


def section_of(ref: str) -> str:
    """'103(1)' -> '103', '498A Explanation' -> '498A', '396(1)-(6)' -> '396'."""
    m = re.match(_SEC, ref)
    return m.group(0) if m else ref


def part_of(ref: str) -> str:
    """What follows the section number: '(1)', '(1)(a)', 'Explanation', 'Proviso 1', '(1)-(6)' or ''."""
    return ref[len(section_of(ref)):].strip()


def display(ref: str) -> str:
    """'103(1)' -> 'Section 103(1)', '498A Explanation' -> 'Section 498A, Explanation', '22 Proviso 1' -> 'Section 22,
    Proviso 1'."""
    sec, part = section_of(ref), part_of(ref)
    if part.lower().startswith(("explanation", "proviso")):
        return f"Section {sec}, {part}"
    return f"Section {sec}{part}"


def parse_query(text: str, code: str | None = None) -> dict:
    """'302 IPC', 'S. 438 CrPC', 'section 65-B Evidence Act', 'IPC 498A', '103(1)' (with code='BNS').
    -> {"code", "section", "part"}. A code named in the text wins over `code`."""
    text = (text or "").strip()[:200]
    found = list(dict.fromkeys(ALIASES[m.group(1).lower()] for m in _ALIAS_RE.finditer(text)))
    if len(found) > 1:
        raise QueryError("several_codes", f"The text names more than one code ({', '.join(found)}); enter one section.")
    if found:
        code = found[0]
    elif code:
        code = {k.lower(): k for k in CODES}.get(code.strip().lower())
        if not code:
            raise QueryError("unknown_code", "Choose IPC, CrPC, Evidence Act, BNS, BNSS or BSA.")
    rest = _NOISE.sub(" ", _ALIAS_RE.sub(" ", text))
    rest = re.sub(r"\b(18\d\d|19\d\d|20\d\d)\b", " ", rest)   # "IPC, 1860"
    m = _NUM.search(rest)
    if not m:
        raise QueryError("no_section", "Enter a section number, e.g. 302 IPC or 103 BNS.")
    if not code:
        raise QueryError("no_code", "Say which code the section is from (IPC, CrPC, Evidence Act, BNS, BNSS or BSA).")
    section = m.group("num") + (m.group("letters") or "").upper()
    part = re.sub(r"\s+", "", m.group("sub") or "")
    tail = rest[m.end():]
    if re.match(r"\s*,?\s*explanation\b", tail, re.I):
        part = "Explanation"
    return {"code": code, "section": section, "part": part}


def _table_for(code: str) -> tuple[str, list[dict], str, str]:
    """-> (new code, its entries, the side the query is on, the other side)."""
    new = code if CODES[code]["era"] == "new" else NEW_OF[code]
    entries = data()["tables"][new]["entries"]
    return new, entries, ("new" if code == new else "old"), ("old" if code == new else "new")


def _part_matches(ref: str, part: str) -> bool:
    """Whether a table reference covers the asked-for part of the section. A whole-section reference covers any part;
    '(1)' covers '(1)(a)'; '(1)-(6)' covers '(3)'."""
    have = part_of(ref)
    if not part or not have:
        return True
    if have == part or part.startswith(have) or have.startswith(part):
        return True
    m = re.match(r"^\((\d+)\)-\((\d+)\)$", have)
    n = re.match(r"^\((\d+)\)", part)
    return bool(m and n and int(m.group(1)) <= int(n.group(1)) <= int(m.group(2)))


def convert(text: str, code: str | None = None, *, resolve: bool = True) -> dict:
    """Look up a section of one code and give its counterpart(s) in the other. Raises QueryError."""
    q = parse_query(text, code)
    new, entries, side, other = _table_for(q["code"])
    other_code = CODES[q["code"]]["pair"]
    rows = [e for e in entries if any(section_of(r) == q["section"] for r in e[side])]
    asked = [e for e in rows if any(section_of(r) == q["section"] and _part_matches(r, q["part"]) for r in e[side])]
    narrowed = bool(q["part"]) and asked and len(asked) < len(rows)
    rows = asked or rows
    # The whole section first, then its parts (sub-sections, clauses, explanations) in table order.
    rows.sort(key=lambda e: 0 if any(r == q["section"] for r in e[side]) else 1)
    results = []
    for e in rows:
        mine = [r for r in e[side] if section_of(r) == q["section"]]
        theirs = e[other]
        whole = any(r == q["section"] for r in mine)
        if theirs:
            status = "equivalent"
        elif side == "old":
            status = "omitted"      # in the old code, not carried into the new one
        else:
            status = "new"          # a new provision with no counterpart in the old code
        res = {"status": status, "from": [_ref(q["code"], r, resolve) for r in e[side]],
               "to": [_ref(other_code, r, resolve) for r in theirs], "whole_section": whole,
               "from_title": e["new_title" if side == "new" else "old_title"],
               "to_title": e["old_title" if side == "new" else "new_title"],
               "changed": bool(e.get("changed")), "source": e.get("source", "NCRB")}
        if e.get("bprd_page"):
            res["bprd_page"] = e["bprd_page"]
        if e.get("note"):
            res["note"] = e["note"]
        if e.get("changed_parts"):
            res["changed_parts"] = [display(r) for r in e["changed_parts"]]
        results.append(res)
    out = {"query": {**q, "display": display(q["section"] + (q["part"] if q["part"] != "Explanation" else " Explanation")),
                     "act": CODES[q["code"]]["title"]},
           "from_code": q["code"], "to_code": other_code, "direction": "old_to_new" if side == "old" else "new_to_old",
           "found": bool(results), "results": results, "narrowed": narrowed,
           "transition_note": TRANSITION_NOTE[new], "commencement": COMMENCEMENT,
           "savings": _ref(new, SAVINGS[new], resolve), "sources": sources()}
    if resolve and not results:
        # Not in the table at all: say whether the section exists in the official text.
        out["exists_in_library"] = _ref(q["code"], q["section"], True)["found"]
    return out


def sources() -> list[dict]:
    d = data()
    return [{"code": s["code"], "url": s["url"]} for s in d["sources"]] + \
           [{"code": c, "url": u, "bprd": True} for c, u in d.get("meta", {}).get("bprd_sources", {}).items()]


def _ref(code: str, ref: str, resolve: bool) -> dict:
    out = {"code": code, "ref": ref, "display": display(ref), "act": CODES[code]["title"]}
    if not resolve:
        return out
    from . import library
    hit = library.lookup_provision(CODES[code]["act"], f"Section {section_of(ref)}", max_chars=400)
    out["found"] = bool(hit.get("found"))
    if hit.get("found"):
        out.update(doc_id=hit["doc_id"], label=hit.get("label"), heading=hit.get("heading"), page=hit.get("page"),
                   pdf_url=hit.get("pdf_url"), excerpt=hit.get("text", "")[:400])
    return out


def all_refs() -> list[tuple[str, str]]:
    """Every (code, reference) the table names, for the library check."""
    out = []
    for new, t in data()["tables"].items():
        old = t["old_code"]
        for e in t["entries"]:
            out += [(new, r) for r in e["new"]] + [(old, r) for r in e["old"]]
    return list(dict.fromkeys(out))


def coverage() -> dict:
    """Rows and distinct sections per code."""
    out = {}
    for new, t in data()["tables"].items():
        es = t["entries"]
        out[new] = {"rows": len(es), "new_sections": len({section_of(r) for e in es for r in e["new"]}),
                    "old_code": t["old_code"], "old_sections": len({section_of(r) for e in es for r in e["old"]}),
                    "new_only": sum(1 for e in es if not e["old"]), "omitted": sum(1 for e in es if not e["new"])}
    return out
