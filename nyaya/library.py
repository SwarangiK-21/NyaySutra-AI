"""Provision verification against the local bare-act library (official India Code copies).

`lookup_provision("CPC", "Order VII Rule 1")` returns the indexed passage, its page, a link to the
original PDF and the India Code provenance — or found=False. Nothing in the app states what a
provision says without going through here.
"""
from __future__ import annotations

import logging
from functools import lru_cache

from . import citations, db, retrieval

log = logging.getLogger("nyaya.library")


@lru_cache(maxsize=1)
def _manifest() -> dict:
    from .indiacode import read_manifest
    return read_manifest()


def act_meta(doc_title: str) -> dict:
    for m in _manifest().values():
        if m.get("title") == doc_title:
            return m
    return {}


_found: dict[tuple[str, str, int], dict] = {}


def lookup_provision(act: str, ref: str, max_chars: int = 1600) -> dict:
    """Found provisions are cached per process (the official text does not change while the app runs; the cache is
    cleared after a library rebuild). "Not found" is never cached, so later additions to the library are seen.
    Callers always get their own copy."""
    key = (act, ref, max_chars)
    hit = _found.get(key)
    if hit is None:
        hit = _lookup(act, ref, max_chars)
        if hit["found"] and len(_found) < 2048:
            _found[key] = hit
    return dict(hit)


def clear_cache() -> None:
    _found.clear()
    _manifest.cache_clear()
    refresh_act_names()


def refresh_act_names() -> None:
    """Teach the citation parser the title of every act now in the library."""
    from . import contents   # it needs the search, which is loaded after this module
    contents.forget()        # the lists of sections are read again
    try:
        with db.system():
            titles = [r["title"] for r in db.conn().execute(
                "SELECT title FROM documents WHERE collection='bare_act' AND status='ready'")]
        citations.set_library_acts(titles)
    except Exception:   # the built-in names keep working
        log.exception("Reading the library's act names failed")


def _lookup(act: str, ref: str, max_chars: int) -> dict:
    out = {"act": act, "ref": ref, "found": False}
    # The act is always part of the search: a name the parser does not read (such as "Domestic Violence", the app's own
    # short name for that Act) is matched against the titles as it stands. Without it, "Section 18" would return the
    # section 18 of whichever Act comes first.
    act = citations.act_name(act)
    refs = citations.parse_refs(ref)
    if not refs or not act:
        return out
    ids = retrieval.exact([citations.Ref(refs[0].key, act)], "library", None, None)
    hits = [h for h in retrieval.load_hits(ids) if h.collection == "bare_act"]
    if not hits:
        return out
    # Split provisions are stored in parts: join the parts of the same provision in order.
    first = hits[0]
    parts = [h for h in hits if h.doc_id == first.doc_id and h.section == first.section]
    text = "\n…\n".join(h.text for h in parts)
    m = act_meta(first.title)
    out.update(found=True, label=first.label, heading=first.header, doc_id=first.doc_id, act_title=first.title,
               page=first.page_start, chunk_id=first.chunk_id, text=text[:max_chars], truncated=len(text) > max_chars,
               pdf_url=f"/api/documents/{first.doc_id}/file#page={first.page_start or 1}",
               official_url=m.get("item_url"), fetched_at=m.get("fetched_at"), repealed=bool(m.get("repealed")),
               enforcement_date=m.get("enforcement_date"))
    return out


def act_titles() -> list[str]:
    return [r["title"] for r in db.conn().execute("SELECT title FROM documents WHERE collection='bare_act' ORDER BY title")]


def has_act(act: str) -> bool:
    """Whether the library holds an Act whose title contains `act` (as citations name it, e.g. "Code of Criminal
    Procedure") — so a provision that is not found can be told apart from an Act the library does not have."""
    a = (act or "").strip().lower()
    return bool(a) and any(a in t.lower() for t in act_titles())
