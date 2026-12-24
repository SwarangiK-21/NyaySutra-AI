"""Is an offence bailable, is it cognizable, and which court tries it — read from the First Schedule, never inferred.

The entries come from data/offence_schedule/schedule.json, built (scripts/build_offence_schedule.py) from the official
India Code copies in the library: the First Schedule of the CrPC for offences under the IPC, and of the BNSS for
offences under the BNS. The search index holds the same tables as running text, where "Ditto" and the columns are lost,
so a question about them gets the entry itself as a numbered source, linked to its page in the official PDF.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from . import citations, codeconv, db, retrieval

DATA = Path(__file__).resolve().parent.parent / "data" / "offence_schedule" / "schedule.json"

_TOPIC = re.compile(r"\bbail+able\b|\bcogni[sz]able\b|\btriable\b|which\s+court\s+(?:can\s+|will\s+)?tr(?:y|ies)|"
                    r"arrest(?:ed)?\s+without\s+(?:a\s+)?warrant|ज़?मानती|जमानतीय|जामीनपात्र|संज्ञेय|दखलपात्र", re.I)
_BAIL = re.compile(r"\bbail\b|ज़?मानत|जामीन", re.I)
_OWN_RULE = re.compile(r"\b(?:non-?\s?)?bailable\b|\b(?:non-?\s?)?cogni[sz]able\b|\bbail\b", re.I)
MAX_SECTIONS, MAX_ROWS = 3, 8

NOTE = ("FIRST SCHEDULE NOTE: the sources headed \"First Schedule\" are the official classification of the offence. Say "
        "whether the offence is bailable, whether it is cognizable and which court tries it exactly as they do, and cite "
        "them; never work it out from the punishment when an entry is given. Where a section has several entries, give "
        "each with its circumstances. An offence under any other Act: if a source from that Act itself says whether its "
        "offences are bailable or cognizable, limits bail, or names the court (often a Special Court), that provision "
        "decides; state it, and do not apply the general rule against it. Only where that Act's sources are silent use "
        "\"II.—Classification of offences against other laws\": take the maximum imprisonment from that Act's section, "
        "apply the matching row, and say that the answer follows from this general rule; if no source gives the maximum "
        "imprisonment, say that instead.")

# Part II of both schedules, for offences under every other Act (the wording is the same in the two codes).
OTHER_LAWS = (
    "II.—Classification of offences against other laws. "
    "If punishable with death, imprisonment for life, or imprisonment for more than 7 years: cognizable, non-bailable, "
    "Court of Session. "
    "If punishable with imprisonment for 3 years and upwards but not more than 7 years: cognizable, non-bailable, "
    "Magistrate of the first class. "
    "If punishable with imprisonment for less than 3 years or with fine only: non-cognizable, bailable, any Magistrate. "
    "(These are the general rules. Where the Act that creates the offence itself says whether it is cognizable or "
    "bailable, check that provision first.)")
OTHER_LAWS_PAGE = 221


@lru_cache(maxsize=1)
def data() -> dict:
    return json.loads(DATA.read_text("utf-8"))


@lru_cache(maxsize=1)
def _index() -> dict[tuple[str, str], list[dict]]:
    out: dict[tuple[str, str], list[dict]] = {}
    for code, entries in data()["offences"].items():
        for e in entries:
            out.setdefault((code, codeconv.section_of(e["section"])), []).append(e)
    return out


def entries(code: str, ref: str) -> list[dict]:
    """Schedule entries for "420" or "318(4)" of the IPC or the BNS; all entries of the section when the asked-for
    sub-section has none of its own."""
    rows = _index().get((code, codeconv.section_of(ref)), [])
    part = codeconv.part_of(ref)
    return [e for e in rows if codeconv._part_matches(e["section"], part)] or rows


def _code(act: str | None) -> str | None:
    return next((c for c in ("IPC", "BNS") if act and codeconv.CODES[c]["act"] in act), None)


_PLAIN = frozenset("""is are was the an and or of in on for under to by with it its if whether what which who does do can be
    this that offence offences offense offenses crime crimes case cases section act law laws india indian court courts try
    tries tried triable police arrest arrested without warrant non bail bailable non-bailable cognizable cognisable
    noncognizable nonbailable bailability cognizability classification classified schedule first bns ipc bnss crpc
    bharatiya nyaya nagarik suraksha sanhita penal code criminal procedure person someone get granted not""".split())


def named(text: str) -> list[tuple[str, str]]:
    """Sections whose offence is named in the question ("is stalking bailable?"): every telling word of the question
    must be in the schedule's description. An entry that is just that name ("Theft.") comes first."""
    words = [w for w in re.findall(r"[a-z]+(?:-[a-z]+)*", text.lower()) if w not in _PLAIN and len(w) > 2]
    if not words:
        return []
    found = []
    for code in ("BNS", "IPC"):
        rows = []
        for i, e in enumerate(data()["offences"][code]):
            have = re.findall(r"[a-z]+(?:-[a-z]+)*", e["offence"].lower())
            if all(w in have for w in words):
                rows.append((len(have) - len(words), i, e["section"]))
        found += [(code, s) for s in dict.fromkeys(s for _, _, s in sorted(rows))][:MAX_SECTIONS]
    return found


def _refs(message: str, query: str, hits: list) -> tuple[list[tuple[str, str]], bool]:
    """([(code, section with any sub-section)], whether a section of some other Act is asked about)."""
    out, other = [], False
    for text in (message, query):
        found = citations.question_refs(text)
        found = [r for r in found if r.act] or citations.assumed_refs(text)
        for r in found:
            if not r.key.startswith("S"):
                continue
            code, num = _code(r.act), r.key[1:]
            if not code:
                other = other or not any(c in (r.act or "") for c in ("Criminal Procedure", "Nagarik Suraksha"))
                continue
            m = re.search(rf"(?<!\d){re.escape(num)}\s*((?:\(\s*\w{{1,4}}\s*\))+)", text, re.I)
            out.append((code, num + re.sub(r"\s+", "", m.group(1)) if m else num))
        if out or other:
            break
    if not out and not other and (_TOPIC.search(message) or _TOPIC.search(query)):
        if by_name := named(message) or named(query):
            return by_name, False
        out = [(c, h.section[1:]) for h in hits[:4]
               if h.collection == "bare_act" and h.section and h.section.startswith("S") and (c := _code(h.title))]
    return list(dict.fromkeys(out))[:MAX_SECTIONS], other


def describe(code: str, e: dict) -> str:
    """One entry in words. An entry whose "Ditto" could be read two ways says how it was settled, or that it was not."""
    act = codeconv.CODES[code]["act"]
    settled = e.get("settled_by") or {}
    parts = [f"Section {e['section']} of the {act} — {e['offence']}", f"Punishment: {e['punishment']}"]
    for k, name in (("cognizable", "Cognizable or non-cognizable"), ("bailable", "Bailable or non-bailable")):
        if e[f"is_{k}"] == "unclear":
            parts.append(f"{name}: UNCLEAR in the printed table (the entry reads \"Ditto\" below a later amendment and "
                         f"can mean {' or '.join(e['unclear'][k])}); check the schedule")
        elif k in settled:
            parts.append(f"{name}: {e[k]} (printed as \"Ditto\" below a later amendment; read together with the entry "
                         f"for section {settled[k]} of the Bharatiya Nyaya Sanhita, which replaced it)")
        else:
            parts.append(f"{name}: {e[k]}")
    parts.append(f"Triable by: {e['court']}")
    return ". ".join(p.rstrip(". ") for p in parts) + "."


def _hit(schedule: str, page: int, text: str) -> retrieval.Hit | None:
    title = codeconv.CODES[schedule]["title"]
    row = db.conn().execute(
        "SELECT c.id, c.doc_id, d.doc_type, d.jurisdiction FROM chunks c JOIN documents d ON d.id = c.doc_id "
        "WHERE d.title = ? AND d.collection = 'bare_act' AND d.status = 'ready' AND c.page_start <= ? "
        "ORDER BY c.page_start DESC, c.id DESC LIMIT 1", (title, page)).fetchone()
    if not row:
        return None
    return retrieval.Hit(chunk_id=row["id"], doc_id=row["doc_id"], title=title, collection="bare_act",
                         doc_type=row["doc_type"], header=f"{title} — First Schedule, classification of offences",
                         text=text, label="First Schedule", section=None, page_start=page, page_end=page,
                         jurisdiction=row["jurisdiction"] or "", exact=True)


_CODES_AND_PROCEDURE = ("Indian Penal Code", "Nyaya Sanhita", "Criminal Procedure", "Nagarik Suraksha", "Constitution",
                        "Sakshya", "Evidence Act")
OWN_RULES = 3


def own_rules(message: str, query: str) -> list[retrieval.Hit]:
    """What a special Act named in the question says itself about bail, arrest and the court ("Offences to be cognizable
    and non-bailable"). It overrides the general rule of the First Schedule, so it must always be among the sources."""
    acts = citations.mentioned_acts(message) or citations.mentioned_acts(query)
    acts += [r.act for t in (message, query) for r in citations.assumed_refs(t)]
    out = []
    for act in dict.fromkeys(a for a in acts if not any(c in a for c in _CODES_AND_PROCEDURE)):
        rows = db.conn().execute(
            "SELECT c.id, c.header, c.text FROM chunks c JOIN documents d ON d.id = c.doc_id WHERE d.title LIKE ? "
            "AND d.collection = 'bare_act' AND d.status = 'ready' AND c.label LIKE 'Section%' "
            "AND (lower(c.text) LIKE '%bailable%' OR lower(c.text) LIKE '%cognizable%' OR lower(c.text) LIKE '%cognisable%' "
            "OR lower(c.text) LIKE '%released on bail%') ORDER BY c.ord", (f"%{act}%",)).fetchall()
        # A section headed "Offences to be cognizable and non-bailable" before one that only mentions the word.
        rows = sorted(rows, key=lambda r: -len(_OWN_RULE.findall(f"{r['header']} {r['text'][:300]}")))
        out += retrieval.load_hits([r["id"] for r in rows[:OWN_RULES]])
    for h in out:
        h.exact = True
    return out


def sources_for(message: str, query: str, hits: list) -> list[retrieval.Hit]:
    """First Schedule entries for a question about bail, arrest without warrant or the trial court; [] otherwise."""
    topic = bool(_TOPIC.search(message) or _TOPIC.search(query))
    if not topic and not _BAIL.search(message):
        return []
    refs, other = _refs(message, query, hits)
    wanted = list(refs)
    for code, ref in refs:                  # an offence from 1 July 2024 falls under the BNS: give its entry as well
        if code == "IPC":
            try:
                found = codeconv.convert(f"{ref} IPC", resolve=False)["results"]
            except codeconv.QueryError:
                continue
            wanted += [("BNS", t["ref"]) for r in found for t in r["to"]]
    by_page: dict[tuple[str, int], list[str]] = {}
    for code, ref in dict.fromkeys(wanted):
        for e in entries(code, ref)[:MAX_ROWS]:
            lines = by_page.setdefault((data()["sources"][code]["schedule"], e["page"]), [])
            if (line := describe(code, e)) not in lines:
                lines.append(line)
    out = [_hit(schedule, page, "\n".join(lines)) for (schedule, page), lines in by_page.items()]
    if topic:
        own = own_rules(message, query)
        if other or own:
            out += [*own, _hit("BNSS", OTHER_LAWS_PAGE, OTHER_LAWS)]
    return [h for h in out if h]
