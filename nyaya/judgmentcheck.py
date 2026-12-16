"""Judgment verification: every judgment an answer or draft names is checked before it can be relied on.

For each case name or law-report citation in the text:
  1. EXISTENCE — the Supreme Court register (Supreme Court of India records, 1950–2025, ~38,000 judgments in the
     library) is searched by party names and year, and neutral (YYYY INSC N) / SCR citations are looked up exactly;
  2. FULL TEXT — when the judgment's full text has been downloaded from the official dataset, the paragraphs the
     answer cites ("para 12") are checked to exist in it; otherwise the answer is told the text was not read;
  3. SOURCE TYPE — a judgment that is only a web search result, a summary or commentary is labelled as such and never
     treated as the judgment itself;
  4. HIGH COURTS — the app holds no High Court register: High Court judgments are labelled "verify on the court's
     website" unless their full text is among the sources.
Subsequent treatment (overruled, distinguished) is not available in the app: that limitation is always stated.
Nothing here uses a language model, and nothing is marked verified because its name appeared in a search result.
"""
from __future__ import annotations

import logging
import re

from . import config, db, guardrails, judgments

log = logging.getLogger("nyaya.judgmentcheck")

_PARAS = re.compile(r"\b(?:paras?|paragraphs?|¶+)\.?\s*(\d{1,3})((?:\s*(?:,|and|&|-|–|to)\s*\d{1,3})*)", re.I)
_HC = re.compile(r"\bhigh court\b|\b(?:bom|bombay|del|delhi|mad|madras|cal|calcutta|ker|kerala|kar|karnataka|guj|"
                 r"gujarat|all|allahabad|p&h|punjab)\s*(?:hc|high court)\b|\bbom\s*cr\b|\bmah\s*lj\b|\bBom\.?\s*L\.?R", re.I)
# "Sushila Aggarwal & Ors. v. State (NCT of Delhi) & Anr.": the "& Ors." tails carry no party name.
_OTHERS = re.compile(r"\s*(?:&|and)\s+(?:ors|anr)\b\.?|\s*&\s+(?:others|another)\b|"
                     r"\s+and\s+(?:others|another)(?=\s*(?:v\.?|vs\.?|versus)\s|\s*[,(])", re.I)
# A party named by its bracketed qualifier: "State (NCT of Delhi)", "Union (Ministry of Railways)".
_BRACKET_PARTY = re.compile(r"\s*\(([A-Za-z][A-Za-z.&' ]{1,50})\)")
_SKIP_NAMES = re.compile(r"^(?:state|union|the state|petitioner|respondent|plaintiff|defendant|appellant|the petitioner|"
                         r"the respondent)$", re.I)


def named(text: str, limit: int = 8) -> list[dict]:
    """Judgments named in the text: case names (A v. B) and law-report citations, with paragraphs cited near them."""
    out, seen = [], {}
    text = _OTHERS.sub("", text)
    for m in guardrails._CASE_NAME.finditer(text):
        first = re.sub(r"^(?:in|see|also|cf\.?|vide|per|and)\s+", "", m.group(1).strip(), flags=re.I)
        a, b = guardrails._key_words(first), guardrails._key_words(m.group(2))
        end = m.end()
        br = _BRACKET_PARTY.match(text, end)
        if a and not b and br and not _SKIP_NAMES.match(m.group(1).strip()):   # "State (NCT of Delhi)"
            b, end = guardrails._key_words(br.group(1)), br.end()
        elif _SKIP_NAMES.match(m.group(2).strip()):
            continue
        if not a or not b or _SKIP_NAMES.match(m.group(1).strip()):
            continue
        name = re.sub(r"\s+", " ", text[m.start(): end]).strip()[:120]
        key = (a[-1], b[0])
        after = text[end: end + 220]
        nxt = guardrails._CASE_NAME.search(after)       # stop at the next case name
        after = after[: nxt.start()] if nxt else after
        stop = re.search(r"(?<!\bv)(?<!\bvs)(?<!\bLtd)(?<!\bNo)(?<!\bCo)(?<!\bSr)(?<!\bJr)\.\s+(?=[A-Z])", after)
        after = after[: stop.start()] if stop else after          # the case's own sentence only
        name = re.sub(r"^(?:in|see|also|cf\.?|vide|per|and)\s+", "", name, flags=re.I)
        y = guardrails._YEAR_AFTER.match(after)
        cite = next((c.group(0) for c in guardrails._REPORTER.finditer(after[:60])), "")
        if key in seen:   # named again, perhaps with another citation (the referral order's): one judgment
            prev = seen[key]
            if cite and cite != prev["citation"] and cite not in prev["also_cited"]:
                prev["also_cited"].append(cite)
            continue
        paras = []
        for p in _PARAS.finditer(after[:160]):
            paras += [int(p.group(1))] + [int(x) for x in re.findall(r"\d{1,3}", p.group(2) or "")]
        seen[key] = {"name": name, "parties": (a, b), "year": int(y.group(1)) if y else None, "citation": cite,
                     "also_cited": [], "paras": sorted(set(paras))[:6],
                     "high_court": bool(_HC.search(after[:120]) or _HC.search(cite))}
        out.append(seen[key])
        if len(out) >= limit:
            break
    for c in guardrails._REPORTER.finditer(text):   # a bare citation with no case name
        if any(c.group(0) == j["citation"] or c.group(0) in j.get("also_cited", ()) for j in out):
            continue
        out.append({"name": "", "parties": None, "year": None, "citation": c.group(0), "also_cited": [], "paras": [],
                    "high_court": bool(_HC.search(c.group(0)))})
        if len(out) >= limit:
            break
    return out


def _full_text(path: str) -> str:
    doc = judgments.full_text_doc(path)
    if not doc or doc.get("status") != "ready":
        return ""
    rows = db.conn().execute("SELECT text FROM chunks WHERE doc_id=? ORDER BY id", (doc["id"],)).fetchall()
    return "\n".join(r["text"] for r in rows)


def _paras_found(text: str, paras: list[int]) -> tuple[list[int], list[int]]:
    found, missing = [], []
    for p in paras:
        (found if re.search(rf"(?m)(?:^|\n|\s)\(?{p}[.)]\s+\S", text) else missing).append(p)
    return found, missing


def _in_sources(j: dict, sources: list[dict]) -> dict | None:
    if not j["parties"]:
        return next((s for s in sources if j["citation"] and j["citation"] in f"{s.get('citation')} {s.get('label')}"),
                    None)
    a, b = j["parties"]
    words = [w for w in (a[-1:] + b[:1]) if w]
    for s in sources:
        hay = guardrails._norm(f"{s.get('title')} {s.get('citation')} {s.get('snippet')}")
        if words and all(re.search(rf"\b{re.escape(w)}\b", hay) for w in words):
            return s
    return None


def _own_case(j: dict, own: set[str]) -> bool:
    """The matter's own cause title ("Tanaya Phatangare vs. Shravan Raut") is not a judgment to verify."""
    if not j["parties"] or not own:
        return False
    a, b = j["parties"]
    return bool(set(a) & own) and bool(set(b) & own)


def verify(text: str, sources: list[dict] | None = None, fetch: bool = True,
           own_parties: list[str] | None = None) -> list[dict]:
    rows = []
    sources = sources or []
    queue = []
    own = {w for n in own_parties or [] for w in guardrails._key_words(n)}
    for j in named(text):
        if _own_case(j, own):
            continue
        row = {**j, "court": "", "decided": "", "register_citation": "", "link": "", "source_type": "",
               "status": "", "label": "Requires verification", "paras_found": [], "paras_missing": []}
        src = _in_sources(j, sources)
        reg = None
        checkable = bool(re.search(r"INSC|S\.?\s?C\.?\s?R", j["citation"] or ""))
        if j["high_court"] and not src:
            row.update(source_type="High Court judgment", status="Not in the app's register (it holds Supreme Court "
                       "judgments only) — verify on the High Court's website or a reliable law report before relying on "
                       "it.")
            rows.append(row)
            continue
        if j["citation"] and not j["parties"] and not checkable:
            row.update(source_type="law-report citation", status="This reporter citation cannot be checked against the "
                       "register (it records neutral and SCR citations) — verify it in the law report.")
            rows.append(row)
            continue
        try:
            if j["citation"] and not j["parties"]:
                reg, _ = judgments.find_citation(j["citation"])
            elif j["parties"]:
                terms = judgments._search_terms(j["name"], j["parties"])
                found = judgments.find_case(terms)
                if j["year"]:
                    near = [r for r in found if any(abs(j["year"] - int(x)) <= 1 for x in
                                                    {r.get("chapter"), judgments._decided(r.get("header"))[:4]}
                                                    if str(x or "").isdigit())]
                    found = near or found
                found = judgments.collapse(found)   # a referral order and its final judgment are one matter
                reg = found[0] if len(found) == 1 else (found[0] if found and j["citation"] else None)
                if len(found) > 1 and not reg:
                    row["status"] = (f"{len(found)} Supreme Court judgments match these party names — identify which "
                                     "one is meant (citation and date).")
        except Exception:   # the register is an aid; never break the answer
            log.exception("Judgment register lookup failed")
        if reg:
            reg = judgments.final_judgment(reg)   # the matter's final judgment, never an earlier referral order
            path = reg.get("section") or ""
            year = path[:4] if path[:4].isdigit() else (reg.get("chapter") or "")
            row.update(court="Supreme Court of India", decided=judgments._decided(reg.get("header")),
                       register_citation=reg.get("label") or "", title=reg.get("title") or "",
                       case_no=judgments.case_number(reg),
                       earlier=[{"decided": judgments._decided(e.get("header")), "citation": judgments._scr(e)
                                 or e.get("label") or ""} for e in reg.get("earlier") or []],
                       link=judgments.pdf_url(path, year) if path and str(year).isdigit() else "")
            full = _full_text(path) if path else ""
            if full:
                f, miss = _paras_found(full, j["paras"])
                row.update(paras_found=f, paras_missing=miss, source_type="judgment full text (official dataset)")
                if miss:
                    row["status"] = f"Exists; full text read — cited paragraph(s) {', '.join(map(str, miss))} not found."
                else:
                    row["label"] = "External authority verified"
                    row["status"] = ("Exists; full text read" + (f"; paragraph(s) {', '.join(map(str, f))} found"
                                                                 if f else "; no paragraph was cited") + ".")
            else:
                row["source_type"] = "Supreme Court register entry (headnote only)"
                row["status"] = ("Exists in the Supreme Court register; its full text has not been read yet"
                                 + (f", so paragraph(s) {', '.join(map(str, j['paras']))} are unchecked" if j["paras"] else "")
                                 + ".")
                if path and config.SC_AUTO_FETCH:
                    queue.append(path)
        elif src and src.get("collection") in ("web", "news"):
            row.update(source_type=f"web search result ({src.get('domain') or 'website'}, {src.get('reliability') or ''})",
                       link=src.get("url") or "",
                       status="Found only as a search result / summary — the judgment text itself was not verified.")
        elif src and src.get("collection") == "judgment":
            row.update(source_type="judgment in the library", status="Judgment text is among the sources.",
                       label="External authority verified" if not j["paras"] else "Requires verification")
        elif j["high_court"] or (j["citation"] and not re.search(r"SCC|INSC|S\.?\s?C\.?\s?R|AIR\s*\d{4}\s*SC", j["citation"])):
            row.update(source_type="High Court / other court", status="Not in the app's register (it holds Supreme Court "
                       "judgments only) — verify on the High Court's website or a reliable law report before relying on it.")
        elif not row["status"]:
            row.update(label="Information unavailable", status="Not found in the Supreme Court register (1950–2025) or "
                       "in the sources — it may be wrong or invented. Do not rely on it until verified.")
        if row.get("earlier"):
            row["status"] += " " + _earlier_note(row["earlier"])
        rows.append(row)
    if queue and fetch:
        try:
            judgments.queue_fetch(queue[:2])
        except Exception:
            log.exception("Queueing judgment full text failed")
    # One row per judgment: "Pankaj Mahajan v. Dimple" and "PANKAJ MAHAJAN versus DIMPLE @ KAJAL" are the same case.
    # Every register row was resolved to its matter's final judgment above, so rows naming a referral order, or an
    # entry with another neutral citation but the same case (diary) number, land here on the same citation and link.
    out, seen = [], {}
    for r in rows:
        keys = [k for k in (("citation", r.get("register_citation")), ("link", r.get("link"))) if k[1]]
        prev = next((seen[k] for k in keys if k in seen), None)
        if prev is not None:
            prev["paras_found"] = sorted(set(prev["paras_found"]) | set(r["paras_found"]))
            prev["paras_missing"] = sorted(set(prev["paras_missing"]) | set(r["paras_missing"]))
            for c in [r.get("citation")] + list(r.get("also_cited") or []):
                if c and c != prev.get("citation") and c not in prev.setdefault("also_cited", []):
                    prev["also_cited"].append(c)
            for k in keys:
                seen.setdefault(k, prev)
            continue
        for k in keys:
            seen[k] = r
        out.append(r)
    return out


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _date(iso: str) -> str:
    """2020-01-29 -> 29 Jan 2020 (as Indian law reports write it); anything else unchanged."""
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", iso or "")
    if not m or not 1 <= int(m.group(2)) <= 12:
        return iso or ""
    return f"{int(m.group(3))} {_MONTHS[int(m.group(2)) - 1]} {m.group(1)}"


def _earlier_note(earlier: list[dict]) -> str:
    listed = "; ".join(" ".join(x for x in (_date(e["decided"]), e["citation"] and f"({e['citation']})") if x)
                       for e in earlier)
    return (f"Date shown is the final judgment's; the register also holds an earlier order in this matter ({listed}) "
            "— e.g. a referral order, not the final decision.")


def render(rows: list[dict], searched: str = "") -> str:
    if not rows and not searched:
        return ""
    out = ["", "", "### Judgments — verification (checked by code)", ""]
    if rows:
        out += ["| Judgment named | Court · decided | Citation (register) | Status | Verification | Link |",
                "|---|---|---|---|---|---|"]
        for r in rows:
            shown = r.get("title") or r["name"] or r["citation"]
            cites = [c for c in [r["citation"], *(r.get("also_cited") or [])] if c and c != shown]
            name = (shown[:110] + (" — " + ", ".join(cites) if cites else "")).replace("|", "/")
            link = f"[open]({r['link']})" if r.get("link") else "—"
            out.append(f"| {name} | "
                       f"{' · '.join(x for x in (r['court'], _date(r['decided'])) if x) or '—'} | {r['register_citation'] or '—'} | "
                       f"**{r['label']}** | {r['status'].replace('|', '/')} | {link} |")
        out.append("")
    if searched:
        out += [searched, ""]
    out.append("*Whether a judgment was later overruled, distinguished or doubted is not checked by the app (no citator "
               "is available): confirm its current authority before relying on it.*")
    return "\n".join(out)
