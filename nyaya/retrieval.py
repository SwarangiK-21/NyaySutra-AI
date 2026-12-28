"""Hybrid retrieval: exact citation lookup + dense vectors + BM25 (SQLite FTS5),
fused with weighted Reciprocal Rank Fusion, then a cross-encoder rerank.

Why each part matters for law:
* exact lookup — "Section 138 NI Act" must return s.138 of the NI Act, always;
* BM25        — defined terms, case names and rare words are lexical;
* dense       — paraphrased questions ("can I get my deposit back if…");
* reranker    — a cross-encoder reads question + passage together and is far
                better than either retriever at deciding what actually answers it;
                its score also tells the agent when evidence is too weak.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from . import citations, config, db, embeddings
from .vectorindex import index

log = logging.getLogger(__name__)

LIBRARY = {"bare_act", "judgment", "draft"}
_STOP = set("""a an and are as at be by can could do does for from had has have how i if in into is it its
may me my of on or our shall should so that the their them then there these this to under upon was what when
where which who whom why will with would you your section sections act article rule order""".split())


@dataclass
class Hit:
    chunk_id: int
    doc_id: str
    title: str
    collection: str
    doc_type: str
    header: str
    text: str
    label: str | None
    section: str | None
    page_start: int | None
    page_end: int | None
    jurisdiction: str = ""
    score: float = 0.0
    exact: bool = False
    extra: dict = field(default_factory=dict)
    filename: str = ""          # the original upload name (case files), for exact source attribution

    def citation(self) -> str:
        parts = [self.filename if self.collection == "case" and self.filename else self.title]
        if self.label and self.collection != "draft":
            parts.append(self.label)
        if self.page_start:
            parts.append(f"p. {self.page_start}" if self.page_start == self.page_end or not self.page_end
                         else f"pp. {self.page_start}–{self.page_end}")
        return ", ".join(parts)


def _scope_sql(scope: str, case_id: str | None, doc_ids: set[str] | None,
               exclude: frozenset[str] = frozenset(), jurisdiction: str | None = None) -> tuple[str, list]:
    """SQL filter on documents alias d, mirroring VectorIndex.search filters."""
    clauses, args = ["d.status='ready'"], []
    if jurisdiction:   # central law + that state's own acts; other states' acts are left out
        clauses.append("(d.collection <> 'bare_act' OR d.jurisdiction IN ('', 'Central', ?))")
        args.append(jurisdiction)
    if exclude:
        clauses.append(f"d.collection NOT IN ({','.join('?' * len(exclude))})")
        args += sorted(exclude)
    if doc_ids:
        clauses.append(f"d.id IN ({','.join('?' * len(doc_ids))})")
        args += list(doc_ids)
    if scope == "case":
        clauses.append("d.collection='case' AND d.case_id=?")
        args.append(case_id or "")
    elif scope == "library":
        clauses.append("d.collection IN ('bare_act','judgment','draft')")
    else:
        clauses.append("(d.collection IN ('bare_act','judgment','draft') OR (d.collection='case' AND d.case_id=?))")
        args.append(case_id or "")
    return " AND ".join(clauses), args


def _collections(scope: str, exclude: frozenset[str] = frozenset()) -> set[str] | None:
    base = {"case"} if scope == "case" else set(LIBRARY) if scope == "library" else {"case", *LIBRARY}
    return base - exclude


# Words in a large share of all passages (every Supreme Court catalogue entry says "Supreme Court of India", "case",
# "bench", "citation"…). As keyword terms they match tens of thousands of rows and make ranking take seconds while
# telling the search nothing; meaning search and the re-ranker still use them. From ts_stat on the library.
_FTS_COMMON = set("""case cases court courts india indian author date dated official number decision decisions judge
judges judgment judgments judgement decided supreme summary bench strength versus citation citations cnr abridged
coram headnote headnotes insc scr outcome appeal appeals appellate appellant appellants civil state states allowed
held part dismissed chapter code high person persons law laws legal""".split())


def _fts_tokens(q: str) -> list[str]:
    toks = [t for t in re.findall(r"[A-Za-z0-9]+", q.lower()) if t not in _STOP and t not in _FTS_COMMON and len(t) > 1]
    return list(dict.fromkeys(toks))[:14]


def fts_query(q: str) -> str:
    """Keyword query in the active engine's syntax: FTS5 ('"a" OR "b"') or Postgres tsquery ('a | b').
    Tokens are reduced to [a-z0-9], so user input can never inject query syntax."""
    toks = _fts_tokens(q)
    if db.backend() == "postgres":
        return " | ".join(toks)
    return " OR ".join(f'"{t}"' for t in toks)


_NOT_NAMES = {"what", "which", "when", "where", "who", "whom", "how", "why", "can", "could", "should", "would", "does",
              "did", "is", "are", "the", "tell", "explain", "give", "list", "please", "bharatiya", "nyaya", "nagarik",
              "suraksha", "sanhita", "sakshya", "adhiniyam", "penal", "constitution", "article", "union", "government",
              "high", "district", "sessions", "hindi", "english", "marathi", "under", "section"}


def proper_names(text: str) -> list[str]:
    """Capitalised words that look like party or place names (e.g. "Kasab", "Puttaswamy", "Maneka"), lower-cased;
    question words, act names and near-universal words are left out."""
    words = re.findall(r"\b[A-Z][a-z]{3,}\b", text or "")
    out = [w.lower() for w in words]
    return list(dict.fromkeys(w for w in out if w not in _NOT_NAMES and w not in _FTS_COMMON and w not in _STOP))[:4]


PAIR_TERMS = 7   # Postgres: with 3+ keywords a passage must contain at least two of the first 7 (or a name)


def pg_filter(q: str) -> str:
    """Postgres match condition. "Any word" over ~60,000 passages matches most of them, and ranking that many takes
    seconds on a small database; "at least two words" (or a capitalised name on its own) uses the index instead."""
    toks = _fts_tokens(q)
    if len(toks) < 3:
        return " | ".join(toks)
    names = [t for t in dict.fromkeys(w.lower() for w in re.findall(r"(?<!^)(?<![.?!]\s)\b[A-Z][a-z]{3,}", q))
             if t in toks]   # proper nouns mid-sentence: party names, places
    head = toks[:PAIR_TERMS]
    pairs = [f"({a} & {b})" for i, a in enumerate(head) for b in head[i + 1:]]
    return " | ".join(pairs + names)


def _fts_sql(where: str) -> str:
    """Ranked keyword match; the header is weighted above the body (FTS5 bm25 3:1, Postgres weights A > B)."""
    if db.backend() == "postgres":   # filter with the index-friendly condition, rank with the plain one (ts_rank)
        return (f"SELECT c.id FROM chunks c JOIN documents d ON d.id=c.doc_id, to_tsquery('english', ?) f, "
                f"to_tsquery('english', ?) q WHERE c.fts @@ f AND {where} ORDER BY ts_rank(c.fts, q) DESC LIMIT ?")
    return (f"SELECT c.id FROM chunks_fts f JOIN chunks c ON c.id=f.rowid JOIN documents d ON d.id=c.doc_id "
            f"WHERE chunks_fts MATCH ? AND {where} ORDER BY bm25(chunks_fts, 3.0, 1.0) LIMIT ?")


def keyword_ids(q: str, where: str, args: list, k: int) -> list[int]:
    match = fts_query(q)
    if not match:
        return []
    params = [pg_filter(q), match, *args, k] if db.backend() == "postgres" else [match, *args, k]
    try:
        return [r[0] for r in db.conn().execute(_fts_sql(where), params)]
    except Exception as exc:
        log.warning("Keyword query failed (%s): %s", match, exc)
        return []


def pg_keyword_ids(q: str, k: int, collections: set[str], case_ids: list[str], doc_ids: set[str] | None = None,
                   jurisdiction: str | None = None) -> list[int]:
    """Postgres keyword search through private.fts_chunk_ids (migration 09): under row-level security Postgres cannot
    use the full-text index directly, so the function runs the match with the index and applies the same access rule
    itself (library for everyone; case documents only for cases the caller can access)."""
    match = fts_query(q)
    if not match or not collections:
        return []
    try:
        rows = db.conn().execute("SELECT id FROM private.fts_chunk_ids(?, ?, ?, ?, ?, ?, ?)",
                                 (pg_filter(q), match, sorted(collections), list(case_ids),
                                  sorted(doc_ids) if doc_ids else None, jurisdiction or None, k)).fetchall()
        return [r["id"] for r in rows]
    except Exception as exc:
        log.warning("Keyword query failed (%s): %s", match, exc)
        return []


def lexical(q: str, k: int, scope: str, case_id: str | None, doc_ids: set[str] | None,
            exclude: frozenset[str] = frozenset(), jurisdiction: str | None = None) -> list[int]:
    if db.backend() == "postgres":
        cases = [case_id] if case_id and scope in ("all", "case") else []
        return pg_keyword_ids(q, k, _collections(scope, exclude), cases, doc_ids, jurisdiction)
    where, args = _scope_sql(scope, case_id, doc_ids, exclude, jurisdiction)
    return keyword_ids(q, where, args, k)


def exact(refs: list[citations.Ref], scope: str, case_id: str | None, doc_ids: set[str] | None,
          exclude: frozenset[str] = frozenset({"draft"}), jurisdiction: str | None = None) -> list[int]:
    """Chunks whose provision key matches a cited section/article/rule (in the named act if given)."""
    if not refs:
        return []
    where, args = _scope_sql(scope, case_id, doc_ids, exclude, jurisdiction)
    out: list[int] = []
    for r in refs[:8]:
        sql = f"SELECT c.id FROM chunks c JOIN documents d ON d.id=c.doc_id WHERE c.section=? AND {where}"
        params = [r.key, *args]
        if r.act:
            sql += " AND d.title LIKE ?"
            params.append(f"%{r.act}%")
        sql += " ORDER BY d.collection != 'bare_act', c.ord LIMIT 6"
        out += [row[0] for row in db.conn().execute(sql, params)]
    return list(dict.fromkeys(out))


def sole_act_ids(refs: list[citations.Ref], scope: str, doc_ids: set[str] | None, exclude: frozenset[str] = frozenset({"draft"}),
                 jurisdiction: str | None = None) -> list[int]:
    """Chunks of provisions cited without an act ("section 498A") whose number exists in exactly one act of the library.
    A number that several acts share ("section 12") stays ambiguous and returns nothing."""
    if scope == "case":
        return []
    where, args = _scope_sql("library", None, doc_ids, exclude, jurisdiction)
    out: list[int] = []
    for key in list(dict.fromkeys(r.key for r in refs if not r.act))[:8]:
        rows = db.conn().execute(
            f"SELECT c.id, c.doc_id FROM chunks c JOIN documents d ON d.id=c.doc_id "
            f"WHERE c.section=? AND d.collection='bare_act' AND {where} ORDER BY c.ord", [key, *args]).fetchall()
        if len({r[1] for r in rows}) == 1:
            out += [r[0] for r in rows[:6]]
    return out


def other_state_doc_ids(jurisdiction: str | None) -> frozenset[str]:
    """Statutes of states / UTs other than `jurisdiction` (nothing is excluded when no state is chosen)."""
    if not jurisdiction:
        return frozenset()
    return frozenset(r["id"] for r in db.conn().execute(
        "SELECT id FROM documents WHERE collection='bare_act' AND jurisdiction NOT IN ('', 'Central', ?)",
        (jurisdiction,)))


def act_doc_ids(acts: list[str]) -> set[str]:
    ids: set[str] = set()
    for a in acts:
        ids |= {r[0] for r in db.conn().execute(
            "SELECT id FROM documents WHERE collection='bare_act' AND title LIKE ?", (f"%{a}%",))}
    return ids


def _terms(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in _STOP and len(t) > 2}


def _best_window(text: str, q_terms: set[str], size: int = config.RERANK_CHARS) -> str:
    """The cross-encoder only reads ~size chars (for speed), so give it the window of the
    passage that overlaps the question most, not blindly the opening."""
    if len(text) <= size or not q_terms:
        return text[:size]
    step = size // 2
    best, best_score = 0, -1
    for start in range(0, len(text) - step, step):
        score = len(q_terms & _terms(text[start:start + size]))
        if score > best_score:
            best, best_score = start, score
    return text[best:best + size]


def rrf(lists: list[tuple[list[int], float]], k: int = 60) -> list[int]:
    scores: dict[int, float] = {}
    for ids, w in lists:
        for rank, cid in enumerate(ids):
            scores[cid] = scores.get(cid, 0.0) + w / (k + rank + 1)
    return sorted(scores, key=scores.__getitem__, reverse=True)


def load_hits(ids: list[int]) -> list[Hit]:
    if not ids:
        return []
    rows = db.conn().execute(
        f"SELECT c.id, c.doc_id, c.header, c.text, c.label, c.section, c.page_start, c.page_end, c.title AS chunk_title, "
        f"d.title, d.collection, d.doc_type, d.jurisdiction, COALESCE(d.meta->>'original_filename', d.filename) AS filename "
        f"FROM chunks c JOIN documents d ON d.id=c.doc_id "
        f"WHERE c.id IN ({','.join('?' * len(ids))}) AND d.status='ready'", ids).fetchall()   # never superseded text
    by_id = {r["id"]: r for r in rows}
    # A Supreme Court catalogue entry is titled by its own case, not by the catalogue that holds it.
    return [Hit(chunk_id=r["id"], doc_id=r["doc_id"],
                title=(r["chunk_title"] or r["title"]) if r["doc_type"] == "catalogue" else r["title"],
                collection=r["collection"],
                doc_type=r["doc_type"], header=r["header"], text=r["text"], label=r["label"], section=r["section"],
                page_start=r["page_start"], page_end=r["page_end"], jurisdiction=r["jurisdiction"] or "",
                filename=(r["filename"] or "") if r["collection"] == "case" else "")
            for i in ids if (r := by_id.get(i))]


def _merge_parts(hits: list[Hit]) -> list[Hit]:
    """Fold split parts of the same provision into one passage so the LLM sees it whole."""
    out: list[Hit] = []
    seen: dict[tuple[str, str], Hit] = {}
    for h in hits:
        key = (h.doc_id, h.section) if h.section else None
        if key and key in seen:
            first = seen[key]
            if len(first.text) + len(h.text) < 3200 and h.text not in first.text:
                first.text += "\n…\n" + h.text
                first.page_start = min(first.page_start or h.page_start or 0, h.page_start or first.page_start or 0)
                first.page_end = max(first.page_end or 0, h.page_end or 0)
            continue
        if key:
            seen[key] = h
        out.append(h)
    return out


EXACT_BONUS = 4.0          # ranking credit of a provision the user cited
RESERVED_STATUTES = 6      # best statutory passages by meaning that always reach the final ranking
WEAK_GAP = 8.0             # a library passage this far below the best one is left out …
MIN_PASSAGES = 3           # … once the answer has this many
CATALOGUE_PER_ANSWER = 4   # judgments from the Supreme Court catalogue (one entry each) per answer
COMPLETE_TOP = 3           # statutory hits whose split provision is completed from its other parts
COMPLETE_MAX_CHARS = 8000
COUNTERPART_MIN_COS = 0.80   # an IPC section and its BNS replacement read almost alike; unrelated ones do not
# Old and new criminal codes: a section of one is paired with the most similar section of the other.
CODE_PAIRS = (("Bharatiya Nyaya Sanhita", "Indian Penal Code"),
              ("Bharatiya Nagarik Suraksha Sanhita", "Code of Criminal Procedure"),
              ("Bharatiya Sakshya Adhiniyam", "Indian Evidence Act"))


def complete_sections(hits: list[Hit], top: int = COMPLETE_TOP, max_chars: int = COMPLETE_MAX_CHARS) -> list[Hit]:
    """A long provision is split into several passages; give the top statutory hits their whole text (all parts of
    the same section, in order), so a list such as the grounds of divorce is not cut off half-way."""
    done = 0
    for h in hits:
        if done >= top:
            break
        if h.collection != "bare_act" or not h.section:
            continue
        done += 1
        parts = db.conn().execute("SELECT text FROM chunks WHERE doc_id=? AND section=? ORDER BY ord",
                                  (h.doc_id, h.section)).fetchall()
        if len(parts) < 2:
            continue
        full = "\n".join(p["text"] for p in parts)
        if len(full) > len(h.text):
            h.text = full[:max_chars] + ("\n…" if len(full) > max_chars else "")
    return hits


def add_counterparts(hits: list[Hit], limit: int = 2) -> list[Hit]:
    """For criminal-code sections among the hits, add the corresponding section of the other code (IPC <-> BNS, CrPC <-> BNSS, Evidence Act <-> BSA),
    found by text similarity, so an answer about the old and new law has both provisions in its sources."""
    from .ingest import EMBED_CHARS
    out, added = [], 0
    have = {(h.doc_id, h.section or h.chunk_id) for h in hits}   # a section already present (any of its parts)
    for h in hits:
        out.append(h)   # the other code's section follows the one it corresponds to
        if added >= limit or h.collection != "bare_act":
            continue
        other = next((b if a in h.title else a for a, b in CODE_PAIRS if a in h.title or b in h.title), None)
        if not other:
            continue
        target = act_doc_ids([other])
        if not target:
            continue
        vec = embeddings.embed_passages([f"{h.header}\n{h.text}"[:EMBED_CHARS]])[0]
        best = index.search(vec, 1, doc_ids=target, include_case_docs=False)
        if best and best[0][1] >= COUNTERPART_MIN_COS:
            for c in load_hits([best[0][0]]):
                if (c.doc_id, c.section or c.chunk_id) in have:
                    continue
                c.score = h.score - 0.01
                out.append(c)
                have.add((c.doc_id, c.section or c.chunk_id))
                added += 1
    return out


# Sections that belong with another of the same Act: an order needs the section on applying for it, an offence the section
# that defines it, and someone who needs protection must also hear that they can stay in the home.
COMPANIONS = [("Domestic Violence", ("S18", "S19", "S20", "S21", "S22"), "S12"), ("Domestic Violence", ("S18",), "S19"),
              ("Bharatiya Nyaya Sanhita", ("S85",), "S86")]
# "Which code applies, the old or the new one?" is answered by the repeal and savings section of the new code.
SAVINGS = {"Bharatiya Nyaya Sanhita": "S358", "Bharatiya Nagarik Suraksha Sanhita": "S531",
           "Bharatiya Sakshya Adhiniyam": "S170"}


def add_companions(hits: list[Hit]) -> list[Hit]:
    """Add the section that a found provision depends on (COMPANIONS), when the search did not bring it, and the savings
    section of a new criminal code when the old one is among the sources too."""
    out = list(hits)
    acts = [h for h in hits if h.collection == "bare_act"]
    wanted = [(next((h for h in acts if act in h.title and h.section in sections), None), needed)
              for act, sections, needed in COMPANIONS]
    wanted += [(next((h for h in acts if new in h.title), None), SAVINGS[new])
               for new, old in CODE_PAIRS if any(old in h.title for h in acts)]
    for h, needed in wanted:
        if not h or any(o.doc_id == h.doc_id and o.section == needed for o in out):
            continue
        row = db.conn().execute("SELECT id FROM chunks WHERE doc_id=? AND section=? ORDER BY ord LIMIT 1",
                                (h.doc_id, needed)).fetchone()
        for c in load_hits([row["id"]]) if row else []:
            c.score = h.score - 0.01
            out.append(c)
    return out


# Everyday words → the wording statutes actually use. Bare acts never say "FIR" or "cheque bounce", so without this a
# plain question misses the provision that answers it. Used only to widen the search and the re-ranking query.
# At most three are used, in this order: the narrow ones come first.
_TIME_LIMIT = r"(?:limitation|time[\s-]?(?:limit|bar\w*)|within\s+(?:what|which|how)|how\s+(?:long|many\s+(?:days|months|years)))"
_DV = r"(?:domestic\s+violence|\b(?:pw)?dv\s?a(?:ct)?\b|घरेलू\s+हिंसा|कौटुंबिक\s+हिंसा)"
_DV_RELIEF = (r"(?:\bprotect(?!ion\s+(?:officer|of\s+women))|\brelief|\bremed|\border|\brights?\b|\bhelp|\bshelter|राहत|"
              r"सुरक्षा|संरक्षण|उपाय|अधिकार|मदद|हक्क)")
_DV_ORDERS = ("Magistrate may pass a protection order in favour of the aggrieved person and prohibit the respondent from "
              "committing any act of domestic violence; residence orders; monetary reliefs")
_DOWRY = r"(?:\bdowry\b|दहेज|हुंडा|हुंड्या)"
_DEATH = r"(?:\bdeath\b|\bdie[ds]?\b|\bdead\b|\bkill\w*|\bsuicide\b|\bburn(?:t|ed)\b|मौत|मृत्यु|हत्या|आत्महत्या)"
_IN_LAWS = r"(?:\bhusband\w*|\bin-?\s?laws\b|\b(?:mother|father|brother|sister)s?-in-law\b|पति|ससुराल|सास|नवरा|नवऱ्या|सासर)"
_BEATS = r"(?:\bbeat\w*|\bhit(?:s|ting)?\b|\bassault\w*|\babus\w*|\btortur\w*|\bharass\w*|\bcruel\w*|मारपीट|मारहाण|मारत|प्रताड़|छळ)"
# Everyday troubles, as people tell them ("someone cheated me", "my salary is not paid").
_NOT = r"(?:\bnot\b|n[\'’]?t\b|\bnever\b|\brefus\w*|\bwithout\b|\bstopped\b)"
_ME = r"(?:\b(?:me|my|i|we|our|us)\b|मुझ|मेर|हमार|माझ|मला|आमच)"
_CHEAT = (r"(?:\bcheat\w*|\bscam\w*|\bduped\b|\bdefraud\w*|\b(?:online|upi|bank\w*|cyber|card|otp|phone|investment|financial|"
          r"internet)\s+(?:\w+\s+)?fraud\w*|"
          r"(?:\btook\b|\bstole\w*|\basked\b|\bshared\b|\bgave\b|\btold\b)[\s\S]{0,25}\botp\b|"
          r"\bmoney\b[\s\S]{0,25}(?:\bstolen\b|\bdebited\b|\bgone\b|\bwent\b|\bdeducted\b|\bwithdrawn\b)[\s\S]{0,25}\baccount\b|"
          r"ठगी|ठगा|धोखाधड़ी|फसव)")
_ONLINE = r"(?:\bonline\b|\bupi\b|\botp\b|\binternet\b|\bcyber|\bapp\b|\bwhats\s?app\b|\btelegram\b|\be-?mail\b|\bwebsite\b|ऑनलाइन|यूपीआई)"
_WAGES_DUE = (rf"(?:\bsalar(?:y|ies)\b|\bwages?\b)[\s\S]{{0,60}}(?:{_NOT}|\bunpaid\b|\bpending\b|\bwithh\w+|\bdelay\w*|\bdue\b)|"
              rf"(?:{_NOT}|\bunpaid\b|\bpending\b|\bwithh\w+|\bdelay\w*)[\s\S]{{0,40}}(?:\bsalar(?:y|ies)\b|\bwages?\b)|"
              r"(?:वेतन|तनख्वाह|पगार)[\s\S]{0,30}(?:नहीं|नाही|दिल|रोक|थक)")
_IMAGES = r"(?:\bphotos?\b|\bphotographs?\b|\bpictures?\b|\bimages?\b|\bvideos?\b|\bnudes?\b|फोटो|वीडियो|व्हिडिओ)"
_SPREAD = (r"(?:\bpost\w*|\bupload\w*|\bleak\w*|\bshar(?:e|ed|ing)\b|\bviral\b|\bmorph\w*|\bprivate\b|\bintimate\b|"
           r"\bpublish\w*|\bcirculat\w*|वायरल)")
_BLACKMAIL = r"(?:\bblack-?\s?mail\w*|\bextort\w*|\bsextortion\b|ब्लैकमेल|ब्लॅकमेल|खंडणी)"
_LAND_TAKEN = (r"(?:\bencroach\w*|\bland\s*-?grab\w*|(?:\boccup(?:y|ied|ying)\b|\bgrab\w*|\btaken\s+over\b|\bcaptured\b)[\s\S]{0,40}"
               r"(?:\bland\b|\bplot\b|\bproperty\b)|अतिक्रमण|(?:ज़मीन|जमीन)[\s\S]{0,20}(?:कब्ज|बळकाव))")
_LOAN = (rf"(?:\bborrow\w*|\blent\b|\bloaned\b|\bgave\b[\s\S]{{0,20}}\bmoney\b)[\s\S]{{0,60}}{_NOT}[\s\S]{{0,20}}"
         r"(?:\breturn\w*|\brepa\w+|\bpay\w*|\bpaid\b|\bgiv\w+)")
_FIR = "information relating to the commission of a cognizable offence given to an officer in charge of a police station"
_REPORT = ("Information in cognizable cases: every information relating to the commission of a cognizable offence, irrespective "
           "of the area where the offence is committed, may be given orally or by electronic communication")
# Getting back what was given at the wedding: Dowry Prohibition Act s. 6 (dowry belongs to the wife).
_WEDDING_GIFTS = (rf"(?:{_DOWRY}|\bstree?dh?an\b|स्त्री\s?धन|"
                  r"\b(?:jewel\w*|gold|ornaments?|gifts?)\b[^.?!\n]*\b(?:wedding|marriage|in-?laws?|husband\w*)\b|"
                  r"\b(?:wedding|marriage|in-?laws?|husband\w*)\b[^.?!\n]*\b(?:jewel\w*|gold|ornaments?|gifts?)\b)")
_GET_BACK = (r"(?:\bback\b(?!\s+(?:in|pain))|\breturn(?:s|ed|ing)?\b|\brecover(?:y|ed|ing)?\b|\bbelongs?\b|"
             r"\b(?:kept|keeps|keeping|took|taken)\b|वापस|लौटा|परत)")
LAY_TERMS: list[tuple[re.Pattern, str]] = [(re.compile(p, re.I), t) for p, t in [
    (rf"^(?=[\s\S]*{_WEDDING_GIFTS})(?![\s\S]*{_DEATH})[\s\S]*{_GET_BACK}",
     "dowry to be for the benefit of the wife or her heirs: dowry received by another person shall be transferred to the woman"),
    # The Limitation Act never says "defamation": it has one entry for libel and one for slander.
    (rf"{_TIME_LIMIT}[\s\S]*\bdefam\w*|\bdefam\w*[\s\S]*{_TIME_LIMIT}",
     "limitation for compensation for libel, when the libel is published; for slander, when the words are spoken"),
    # "Protection" alone finds the protection officers, not the orders the Magistrate can pass.
    (rf"{_DV}[\s\S]*{_DV_RELIEF}|{_DV_RELIEF}[\s\S]*{_DV}",
     _DV_ORDERS),
    (r"\bf\.?i\.?r\b|first\s+information\s+report|एफआईआर",
     _FIR),
    (r"police\s+(?:refus\w*|won'?t|will\s+not|did\s+not|didn'?t|not)\s+(?:register|record|file|lodge)|"
     r"police\s+mana|refus\w*\s+to\s+(?:register|record)",
     "officer in charge of a police station refuses to record information; substance sent in writing to the "
     "Superintendent of Police; complaint to Magistrate"),
    (r"anticipatory\s+bail|pre-?arrest\s+bail", "direction for grant of bail to person apprehending arrest"),
    (r"\bbail\b|जमानत", "when bail may be taken in case of non-bailable offence; release on bail"),
    # "check" too: the planner sometimes writes the American spelling ("bounced check"); either word order.
    (r"(?:cheque|check)s?\s+(?:bounc\w*|dishono\w*|return\w*)|bounc\w*\s+(?:cheque|check)|"
     r"dishono\w*\s+(?:of\s+)?(?:a\s+)?(?:cheque|check)|चेक\s*(?:का\s+)?(?:बाउंस|बाउन्स|अनादर)",
     "dishonour of cheque for insufficiency of funds in the account"),
    (r"charge-?\s?sheet", "report of police officer on completion of investigation"),
    (r"\bdivorce\b", "dissolution of marriage by a decree of divorce"),
    (r"\bmaintenance\b|\balimony\b", "order for maintenance of wives, children and parents"),
    (_CHEAT, "cheating: by deceiving any person, dishonestly inducing the person so deceived to deliver any property"),
    (rf"^(?=[\s\S]*{_ONLINE})[\s\S]*{_CHEAT}",
     "punishment for cheating by personation by using computer resource; identity theft"),
    (_BLACKMAIL, "extortion: putting any person in fear of injury to dishonestly induce delivery of property; criminal "
                 "intimidation by threat of injury to reputation"),
    (rf"{_IMAGES}[\s\S]*{_SPREAD}|{_SPREAD}[\s\S]*{_IMAGES}",
     "punishment for violation of privacy: publishing the image of a person without consent; publishing or transmitting "
     "obscene or sexually explicit material in electronic form"),
    # A victim also asks how to report it.
    (rf"^(?=[\s\S]*{_ME})[\s\S]*(?:{_CHEAT}|{_BLACKMAIL}|{_IMAGES}[\s\S]*{_SPREAD}|{_SPREAD}[\s\S]*{_IMAGES})", _REPORT),
    (_WAGES_DUE, "time limit for payment of wages by the employer"),
    (_WAGES_DUE, "claims under the Code on Wages: authority to hear and determine claims of employees for unpaid dues"),
    (r"\bsacked\b|\bfired\s+(?:from|me|him|her|without)\b|\b(?:was|got|been|were)\s+fired\b|\blaid\s+off\b|\bretrench\w*|"
     r"(?:\bterminat\w+|\bdismiss\w+|\bremoved\b)[\s\S]{0,40}\b(?:jobs?|employ\w+)\b|\b(?:jobs?|employ\w+)\b[\s\S]{0,40}\bterminat\w+|"
     r"नौकरी\s+से\s+निकाल|नोकरीवरून\s+काढ",
     "conditions precedent to retrenchment of workers: one month's notice in writing or wages in lieu of notice, and "
     "compensation"),
    (r"(?:\blandlord\b|\btenan\w+|\brent\w*|\bflat\b|\bhouse\s+owner\b|मकान\s*मालिक|घरमालक)[\s\S]*\bdeposit\b|"
     r"\bdeposit\b[\s\S]*(?:\blandlord\b|\btenan\w+|\brent\w*|\bflat\b)|डिपॉ[जझ]ि",
     "compensation for loss or damage caused by breach of contract; obligation of parties to perform their promises"),
    (_LAND_TAKEN, "suit by person dispossessed of immovable property; recovery of specific immovable property"),
    (_LAND_TAKEN, "mandatory injunction and perpetual injunction against invasion of the plaintiff's right to property"),
    (_LOAN, "period of limitation for money payable for money lent"),
    (_LOAN, "obligation of parties to contracts to perform their promises; compensation for breach of contract"),
    (rf"\b(?:sons?|daughters?|child(?:ren)?)\b[\s\S]{{0,40}}{_NOT}[\s\S]{{0,30}}(?:\bcare\b|\blook\w*|\bsupport\w*|\bfeed\w*|"
     r"\bmaintain\w*)|\bsenior\s+citizens?\b[\s\S]*\b(?:maintenance|children)\b",
     "maintenance of parents and senior citizens by children; application for maintenance to the Tribunal"),
    (rf"{_NOT}[\s\S]{{0,25}}(?:\brefund\w*|\breplac\w+)|\brefund\w*[\s\S]{{0,25}}{_NOT}",
     "manner in which a consumer complaint shall be made to the District Commission for defective goods or deficient service"),
    (r"cyber\s*(?:attack|crime|fraud)|\bhack\w*|ransomware|malware|data\s+breach",
     "computer related offences; unauthorised access to computer resource; damage to computer system; "
     "cyber terrorism"),
    (r"\bterror\w*|\b26/11\b", "terrorist act; waging war against the Government of India; unlawful activities"),
    # A living woman's question: "dowry death" would push out the offences that apply to her (cruelty, demanding dowry).
    (rf"{_IN_LAWS}[\s\S]*{_BEATS}|{_BEATS}[\s\S]*{_IN_LAWS}|{_DOWRY}",
     "husband or relative of husband of a woman subjecting her to cruelty; harassment to coerce her to meet an "
     "unlawful demand for property"),
    # Beaten at home, whether or not she says "domestic violence": the Magistrate's orders as well as the offences.
    (rf"^(?![\s\S]*{_DEATH})(?=[\s\S]*{_IN_LAWS})[\s\S]*{_BEATS}", _DV_ORDERS),
    (rf"^(?![\s\S]*{_DEATH})[\s\S]*{_DOWRY}", "penalty for demanding dowry, directly or indirectly"),
    (rf"^(?=[\s\S]*{_DEATH})[\s\S]*{_DOWRY}", "dowry death within seven years of marriage"),
    (r"\bdefam\w*", "defamation; imputation harming reputation"),
    (r"consumer\s+(?:complaint|forum|court|commission|case)|defective\s+(?:goods|product)|deficiency\s+in\s+service",
     "jurisdiction of the District Commission: value of goods or services paid as consideration; complaint "
     "relating to defect in goods or deficiency in service"),
]]


def expand_lay_terms(text: str) -> list[str]:
    return list(dict.fromkeys(t for pat, t in LAY_TERMS if pat.search(text or "")))[:3]


def is_weak(diag: dict) -> bool:
    """Whether the passages are too far from the question to answer from. The cross-encoder is trained on web text: it
    scores "a caller took my OTP" low against the section on cheating, and a Hindi question by the planner's long English
    rewrite. When the user's own words name a known topic (LAY_TERMS) and its section was found, that settles it."""
    conf = diag.get("confidence")
    return conf is not None and conf < config.RELEVANCE_FLOOR and not (diag.get("exact_hits") or diag.get("topic"))


COVER_MAX_DOCS = 20   # documents guaranteed a seat when a whole case is searched


def case_doc_ids(case_id: str) -> list[str]:
    """Searchable (ready) documents of a case in upload order; derived translations are left to normal ranking."""
    return [r["id"] for r in db.conn().execute(
        "SELECT id FROM documents WHERE case_id=? AND collection='case' AND status='ready' "
        "AND meta->>'derived_from' IS NULL ORDER BY created_at, filename, id", (case_id,))]


def _case_coverage(rq: str, query: str, qv, case_id: str, q_terms: set[str], ranked: list[Hit],
                   per_doc: int) -> tuple[list[Hit], dict]:
    """The best `per_doc` passages of EVERY ready document in the case (in upload order).

    A collection-wide question ("compare the documents", "all dates", "the respondent's version") must see each
    document, not only the ones that won the global ranking — a short report can lose every seat to a long petition.
    Candidates come from the same vector and keyword indexes, filtered to one document at a time and to this case."""
    ids = case_doc_ids(case_id)
    order = {d: i for i, d in enumerate(ids)}
    target = ids[:COVER_MAX_DOCS]
    by_doc: dict[str, list[Hit]] = {}
    for h in ranked:
        if h.doc_id in order:
            by_doc.setdefault(h.doc_id, []).append(h)
    need = [d for d in target if len(by_doc.get(d, [])) < per_doc]
    if need:
        cand: list[int] = []
        for d in need:
            one = {d}
            cand += [cid for cid, _ in index.search(qv, 3 * per_doc, case_id=case_id, collections={"case"},
                                                    doc_ids=one, include_case_docs=True)]
            cand += lexical(query, 3 * per_doc, "case", case_id, one)
        seen = {h.chunk_id for hs in by_doc.values() for h in hs}
        extra = [h for h in load_hits(list(dict.fromkeys(c for c in cand if c not in seen)))]
        if extra:
            scores = embeddings.rerank(rq, [h.header + "\n" + _best_window(h.text, q_terms) for h in extra])
            for h, s in zip(extra, scores if scores is not None else [0.0] * len(extra)):
                h.score = s
            for h in sorted(extra, key=lambda x: x.score, reverse=True):
                lst = by_doc.setdefault(h.doc_id, [])
                if h.doc_id in need and len(lst) < per_doc:
                    lst.append(h)
    must: list[Hit] = []
    for rank in range(per_doc):          # first passage of every document, then the second, …
        for d in target:
            hs = by_doc.get(d, [])
            if len(hs) > rank:
                must.append(hs[rank])
    covered = sum(1 for d in target if by_doc.get(d))
    return must, {"documents": len(ids), "covered": covered, "capped": len(ids) > COVER_MAX_DOCS}


def search(query: str, *, scope: str = "all", case_id: str | None = None, doc_ids: set[str] | None = None,
           k: int = config.CONTEXT_PASSAGES, extra_queries: list[str] | None = None,
           exclude: frozenset[str] = frozenset({"draft"}), hint: str = "",
           context: str = "", jurisdiction: str | None = None, cover_case: bool = False) -> tuple[list[Hit], dict]:
    """Return (hits, diagnostics). diagnostics['confidence'] is the top reranker logit (or None).

    Draft templates are excluded by default (they are model text, not authority);
    the drafting flow searches them explicitly with exclude=frozenset().
    `jurisdiction` (a state / UT) limits statutes to central law plus that state's acts.
    `cover_case`: the question concerns the whole case file, so every ready document of `case_id` gets at least one
    passage (see _case_coverage); case isolation is unchanged — only this case's documents are considered."""
    if scope == "case" and not case_id:
        return [], {"reason": "no case selected", "confidence": None, "exact_hits": 0}
    index.wait_ready()
    # `hint` is the user's own wording: provisions and acts named there win over the planner's rewrite.
    # Only references tied to an act that is actually in the library are trusted for exact lookup —
    # a bare "Section 12" (or a citation the planner guessed) would otherwise match every act (see sole_act_ids).
    raw_refs = citations.question_refs(hint) + citations.question_refs(query) if hint else citations.question_refs(query)
    refs = [r for r in dict.fromkeys(raw_refs) if r.act and act_doc_ids([r.act])]
    acts = citations.mentioned_acts(hint) or citations.mentioned_acts(query)
    # `context` = provisions noted on the case file: a moderate signal, not a guarantee.
    ctx_refs = [r for r in citations.parse_refs(context) if r.act and r not in refs] if context else []
    # "Section 420" on its own means the IPC to a lawyer. The act is assumed only when neither the user, the planner nor
    # the case file points to another one; diagnostics['assumed'] lets the answer say so.
    assumed = [] if scope == "case" else [
        r for r in citations.assumed_refs(f"{hint}\n{query}", {r.key for r in [*raw_refs, *ctx_refs] if r.act})
        if act_doc_ids([r.act])]
    refs += [r for r in assumed if r not in refs]
    qv = embeddings.embed_query(query)
    # The topics in the user's own words come first: a planner rewrite that adds others must not use up the places.
    lay = list(dict.fromkeys(expand_lay_terms(hint) + expand_lay_terms(f"{query} {hint} {' '.join(extra_queries or [])}")))[:3]
    # Re-rank on what the user actually asked (when it is English) plus the statutory wording: a planner rewrite such
    # as "procedure to file an FIR under the BNSS" otherwise pulls in every generic "procedure" section.
    base = hint if hint and hint.isascii() and len(hint) < 400 else query
    rq = f"{base} ({'; '.join(lay)})" if lay else query
    colls = _collections(scope, exclude)
    inc_case = scope in ("all", "case")
    jur = jurisdiction or None
    skip = other_state_doc_ids(jur)

    dense = [cid for cid, _ in index.search(qv, config.CANDIDATES, case_id=case_id, collections=colls,
                                             doc_ids=doc_ids, include_case_docs=inc_case, skip_doc_ids=skip)]
    lists: list[tuple[list[int], float]] = [
        (dense, 1.0), (lexical(query, config.CANDIDATES, scope, case_id, doc_ids, exclude, jur), 1.0)]
    by_topic: list[list[int]] = []
    for phrase in lay:
        by_topic.append([cid for cid, _ in index.search(embeddings.embed_query(phrase), 20, case_id=case_id,
                                                        collections=colls, doc_ids=doc_ids, include_case_docs=inc_case,
                                                        skip_doc_ids=skip)])
        lists.append((by_topic[-1], 2.0))   # as strong as a named act
        lists.append((lexical(phrase, 20, scope, case_id, doc_ids, exclude, jur), 1.0))
    names = proper_names(f"{query} {hint}")
    if names:   # "Kasab", "Puttaswamy": rare, decisive words that common ones ("death", "sentence") would drown out
        lists.append((lexical(" ".join(names), 20, scope, case_id, doc_ids, exclude, jur), 2.0))
    exact_ids = exact(refs, scope, case_id, doc_ids, jurisdiction=jur)
    if exact_ids:
        lists.append((exact_ids, 3.0))
    ctx_ids = exact(ctx_refs, scope, case_id, doc_ids, jurisdiction=jur) if ctx_refs else []
    # A bare number found in one act only ("section 498A") is a signal too, but not proof that this act was meant
    # (the right one may not be in the library), so it never counts as an exact hit.
    ctx_ids += [i for i in sole_act_ids(raw_refs, scope, doc_ids, exclude, jur) if i not in ctx_ids]
    if ctx_ids:
        lists.append((ctx_ids, 1.5))
    focus: set[str] = set()
    if acts and scope != "case":
        focus = act_doc_ids(acts) - skip
        if doc_ids:
            focus &= doc_ids
        if focus:
            lists.append(([cid for cid, _ in index.search(qv, 20, doc_ids=focus, include_case_docs=False)], 2.0))
            lists.append((lexical(query, 20, "library", None, focus), 1.0))
    for q2 in extra_queries or []:
        lists.append(([cid for cid, _ in index.search(embeddings.embed_query(q2), 20, case_id=case_id,
                                                      collections=colls, doc_ids=doc_ids,
                                                      include_case_docs=inc_case, skip_doc_ids=skip)], 0.7))

    fused = rrf(lists)
    # The best statutory passages by meaning are always ranked: with many lists to combine, a section that only one of
    # them finds (even as its first result) would otherwise be dropped unseen.
    if scope != "case" and (not colls or "bare_act" in colls):
        pool = fused[: config.RERANK_POOL]
        best = [cid for cid, _ in index.search(qv, RESERVED_STATUTES, collections={"bare_act"}, doc_ids=doc_ids,
                                               include_case_docs=False, skip_doc_ids=skip)]
        fused = pool + [c for c in best if c not in pool]
    else:
        fused = fused[: config.RERANK_POOL]
    hits = load_hits(fused)
    exact_set, ctx_set = set(exact_ids), set(ctx_ids)
    for h in hits:
        h.exact = h.chunk_id in exact_set

    q_terms = _terms(rq + " " + hint)
    scores = embeddings.rerank(rq, [h.header + "\n" + _best_window(h.text, q_terms) for h in hits])
    if scores is not None:
        n = max(1, len(hits))
        for rank, (h, s) in enumerate(zip(hits, scores)):
            # Blend: the cross-encoder (web-trained) under-scores statutory language, so passages
            # that several retrievers agreed on (high fused rank) keep part of their credit.
            s += 3.0 * (1 - rank / n)
            # An explicitly cited provision always makes the cut; a named act is preferred.
            h.score = (s + (EXACT_BONUS if h.exact else 0.0) + (2.5 if h.doc_id in focus else 0.0)
                       + (3.0 if h.chunk_id in ctx_set else 0.0))
        hits.sort(key=lambda h: h.score, reverse=True)
        confidence = max(scores) if scores else None
    else:
        for rank, h in enumerate(hits):
            h.score = 1.0 / (rank + 1)
        confidence = None

    hits = _merge_parts(hits)
    # When a case is open, its best-matching document passages always get seats next to the law.
    if scope == "all" and case_id:
        good_case = [h for h in hits if h.collection == "case" and (scores is None or h.score >= config.RELEVANCE_FLOOR)][:3]
        hits = good_case + [h for h in hits if h not in good_case]
    must: list[Hit] = []
    coverage = None
    if cover_case and case_id and scope in ("all", "case") and not doc_ids:
        n_docs = len(case_doc_ids(case_id))
        must, coverage = _case_coverage(rq, query, qv, case_id, q_terms, hits, per_doc=2 if n_docs <= 4 else 1)
    # Diversity cap per document, then the context budget (wider when every document of the case must be seen).
    k_eff = min(max(k, len(must) + 4), 24) if must else k
    # Places are not filled for their own sake: a passage far below the best one only distracts the answer.
    cut = max((h.score - (EXACT_BONUS if h.exact else 0.0) for h in hits), default=0.0) - WEAK_GAP
    keep_always = exact_set | ctx_set
    budget = min(max(config.CONTEXT_CHAR_BUDGET, 1800 * len(must) + 8000), 48000) if must else config.CONTEXT_CHAR_BUDGET
    picked, used, per_doc = list(must), sum(len(h.text) for h in must), {}
    for h in must:
        per_doc[h.doc_id] = per_doc.get(h.doc_id, 0) + 1
    taken = {h.chunk_id for h in must}
    single_doc = bool(doc_ids) and len(doc_ids) == 1
    for h in hits:
        if len(picked) >= k_eff:
            break
        if h.chunk_id in taken:
            continue
        if (scores is not None and h.score < cut and len(picked) >= MIN_PASSAGES and h.collection != "case"
                and h.chunk_id not in keep_always):
            continue
        # The Supreme Court catalogue is one document holding a separate entry per judgment: allow a few more.
        cap = CATALOGUE_PER_ANSWER if h.doc_type == "catalogue" else config.MAX_PER_DOC
        if not single_doc and per_doc.get(h.doc_id, 0) >= cap:
            continue
        if used + len(h.text) > budget and picked:
            continue
        picked.append(h)
        used += len(h.text)
        per_doc[h.doc_id] = per_doc.get(h.doc_id, 0) + 1
    # An explicitly cited provision always makes the cut, even when the topic ("is 420 bailable?") ranks others higher:
    # it takes the place of the lowest-ranked passage that was not cited itself.
    have = {h.chunk_id for h in picked}
    for h in [h for h in hits if h.exact and h.collection == "bare_act" and h.chunk_id not in have][:3]:
        if len(picked) < k_eff:   # a free place: nothing has to give way
            picked.append(h)
            continue
        drop = next((i for i in range(len(picked) - 1, len(must) - 1, -1) if not picked[i].exact), None)
        if drop is None:
            break
        picked[drop] = h
    # "They demand dowry and beat me" is about several laws at once: the closest provision of each topic keeps a seat, or
    # the topic with the most passages (dowry deaths) would leave no room for the others (protection orders).
    if len(by_topic) > 1 and scope != "case":
        statutes = {h.chunk_id: h for h in load_hits(list(dict.fromkeys(c for ids in by_topic for c in ids[:5])))
                    if h.collection == "bare_act"}
        tops = [h for ids in by_topic if (h := next((statutes[c] for c in ids[:5] if c in statutes), None))]
        keep = {(h.doc_id, h.section) for h in tops}
        for h in tops:
            if any((p.doc_id, p.section) == (h.doc_id, h.section) for p in picked):
                continue
            if len(picked) < k_eff:
                picked.append(h)
                continue
            drop = next((i for i in range(len(picked) - 1, len(must) - 1, -1) if not picked[i].exact
                         and picked[i].collection != "case" and (picked[i].doc_id, picked[i].section) not in keep), None)
            if drop is None:
                break
            picked[drop] = h
    diag = {"refs": [r.key for r in refs], "acts": acts, "candidates": len(fused), "confidence": confidence,
            "exact_hits": len(exact_ids), "indexed": len(index), "jurisdiction": jur or "all"}
    if coverage is not None:
        diag["coverage"] = coverage
    # The user's own words name a topic the library covers, and its provision is among the passages.
    diag["topic"] = bool(hint) and any(
        c in {h.chunk_id for h in picked if h.collection == "bare_act"}
        for phrase, ids in zip(lay, by_topic) if phrase in expand_lay_terms(hint) for c in ids[:5])
    diag["assumed"] = [f"Section {r.key[1:]} of the {r.act}" for r in assumed
                       if any(h.section == r.key and r.act in h.title for h in picked)]
    return picked, diag
