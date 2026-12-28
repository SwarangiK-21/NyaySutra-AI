"""Finding a section the way a lawyer does: open the Act that governs the subject and read its list of sections.

People ask "the builder is late, can I get my money back?"; the Act says "Return of amount and compensation". Search by
meaning often misses that step. The planner names the statutes most likely to govern the question (`likely_acts`), and
the model picks headings from the lists of sections of those that are in the library. It can only pick from the list, so
it cannot bring in a section that does not exist; the text of the sections then goes through the same answer and
citation checks as any other source."""
from __future__ import annotations

import logging
import re
from functools import lru_cache

from . import citations, config, db, llm, prompts, retrieval

log = logging.getLogger(__name__)

MAX_PICKS = 6
MAX_LIST_CHARS = 60_000   # all lists of one question together (the Penal Codes and the Constitution are the longest)

# Central labour Acts replaced by the four Labour Codes (the repeal section of each Code). When the planner expects the
# old Act, the provision is now in the Code.
LABOUR_CODES = {
    "Code on Wages": ("payment of wages", "minimum wages", "payment of bonus", "equal remuneration"),
    "Code on Social Security": ("maternity benefit", "payment of gratuity", "employees' provident fund",
                                "employees' state insurance", "employees' compensation", "employee's compensation",
                                "workmen's compensation"),
    "Industrial Relations Code": ("industrial disputes", "trade unions act", "industrial employment (standing orders)"),
    "Occupational Safety, Health and Working Conditions Code": ("factories act", "contract labour", "inter-state migrant"),
}


def current_act(name: str) -> str:
    """The act to look in: the Labour Code that replaced an old labour Act, otherwise the act itself."""
    plain = name.replace("’", "'").lower()
    return next((code for code, old in LABOUR_CODES.items() if any(o in plain for o in old)), citations.act_name(name))


@lru_cache(maxsize=48)
def _sections(doc_id: str) -> tuple[str, tuple[tuple[str, str], ...]]:
    """(title of the act, ((section key, heading), …)) in the order of the act; schedule entries are left out,
    except the articles of the Limitation Act."""
    rows = db.conn().execute("SELECT c.section, c.header, d.title FROM chunks c JOIN documents d ON d.id=c.doc_id "
                             "WHERE c.doc_id=? AND c.section IS NOT NULL ORDER BY c.ord", (doc_id,)).fetchall()
    out: dict[str, str] = {}
    for r in rows:
        head = r["header"].split(" — ", 1)[-1]
        if "schedule," not in head.lower() or "schedule, article" in head.lower():   # the Limitation Act's periods
            out.setdefault(r["section"], re.sub(r"\s*\((?:Chapter|Part)\b.*$|\s*\[part \d+/\d+\]$", "", head)[:130])
    return (rows[0]["title"] if rows else ""), tuple(out.items())


def forget() -> None:
    _sections.cache_clear()


def lists(acts: list[str], jurisdiction: str | None = None) -> list[tuple[str, str, str]]:
    """(doc id, section key, heading line) of every section of the named acts that the library holds."""
    skip = retrieval.other_state_doc_ids(jurisdiction)
    out: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    size = 0
    for act in acts[:3]:
        ids = retrieval.act_doc_ids([current_act(act)]) - skip - seen
        if len(ids) != 1:   # unknown to the library, or a name that fits several acts
            continue
        doc_id = ids.pop()
        seen.add(doc_id)
        title, sections = _sections(doc_id)
        rows = [(doc_id, key, f"{title}: {head}" if i == 0 else head) for i, (key, head) in enumerate(sections)]
        size += sum(len(r[2]) + 6 for r in rows)
        if size > MAX_LIST_CHARS and out:
            break
        out += rows
    return out


def pick(message: str, query: str, entries: list[tuple[str, str, str]]) -> list[tuple[str, str]]:
    """The (doc id, section key) of the headings the model finds relevant, best first. No database access, so it can run
    beside the search; [] when nothing fits or the model is not available — the search result then stands alone."""
    if not entries:
        return []
    # Labels carry the section's own number ("A-S63"): a separate count beside it gets mixed up with it.
    letter = {doc_id: "ABC"[i] for i, doc_id in enumerate(dict.fromkeys(e[0] for e in entries))}
    labels = {f"{letter[doc_id]}-{key}".upper(): (doc_id, key) for doc_id, key, _ in entries}
    listing = "\n".join(f"{label} | {line}" for label, (_, _, line) in zip(labels, entries))
    raw = llm.chat_json([{"role": "user", "content": prompts.CONTENTS.format(
        question=message[:1500], query=query, listing=listing, n=MAX_PICKS)}], model=config.FAST_LLM_MODEL, default={})
    chosen = raw.get("entries") if isinstance(raw.get("entries"), list) else []
    # Only what is on the list counts.
    return list(dict.fromkeys(labels[x] for n in chosen if (x := str(n).strip().upper()) in labels))[:MAX_PICKS]


def load(picks: list[tuple[str, str]]) -> list[retrieval.Hit]:
    """The text of the picked sections, whole where they are not very long."""
    hits = []
    for doc_id, key in picks:
        ids = [r[0] for r in db.conn().execute("SELECT id FROM chunks WHERE doc_id=? AND section=? ORDER BY ord",
                                               (doc_id, key)).fetchall()]
        hits += retrieval.load_hits(ids[:1])
    return hits


def seat(hits: list[retrieval.Hit], picked: list[retrieval.Hit], k: int, weak: bool = False) -> list[retrieval.Hit]:
    """`picked` first, then the search's own passages. Cited sections and case papers always stay; when the search was
    weak, only its three best library passages do."""
    if not picked:
        return hits
    have = {(h.doc_id, h.section) for h in picked}
    rest = [h for h in hits if not (h.collection == "bare_act" and (h.doc_id, h.section) in have)]
    exact = [h for h in hits if h.exact and h.collection == "bare_act" and (h.doc_id, h.section) in have]
    for h in picked:
        h.exact = any((x.doc_id, x.section) == (h.doc_id, h.section) for x in exact)
    fixed = [h for h in rest if h.exact or h.collection == "case"]
    room = max(k - len(picked) - len(fixed), 0 if weak else 2)
    others = [h for h in rest if h not in fixed][:min(room, 3) if weak else room]
    keep = {id(h) for h in fixed + others}
    return [h for h in fixed if h.exact] + picked + [h for h in rest if id(h) in keep and not h.exact]
