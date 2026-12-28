"""Verification of the statutory provisions an answer or draft relies on, and of statutory conditions that depend on
the case facts.

For every section cited with its Act:
  * the provision is looked up in the official bare-act library (India Code copies) — found / not found, the page,
    and whether the cited sub-section or clause ("(1)(ib)") really occurs in the official text;
  * its CURRENT STATUS is checked live against India Code (indiacode.gov.in, the Legislative Department's official
    repository): whether India Code marks the Act repealed, whether the official English file is still the one the
    library holds, India Code's last-modified date and the amendment Acts named in its legislative history.
    If India Code cannot be reached, the answer says so and gives the date of the library copy instead;
  * the DATE OF VERIFICATION is shown.

For the Hindu Marriage Act, the conditions of the divorce grounds that turn on dates (desertion for two years
immediately preceding the presentation of the petition, one year's separation for mutual consent) are checked
against the official text and the case record — never computed from a document's own signature date.
Nothing here asks a language model; a provision that cannot be verified is labelled so.
"""
from __future__ import annotations

import html as _html
import logging
import re
import threading
import time
from datetime import date, datetime, timezone

from . import citations, clock, config, datefind, library

log = logging.getLogger("nyaya.lawcheck")

_NUM = r"\d{1,3}(?:[A-Z]{1,2}(?![A-Za-z]))?(?![\dA-Za-z])(?:\s*\(\s*[0-9a-z]{1,4}\s*\))*"
# A further number in a list ("Sections 12, 18 और 19", "85–86"), not a term or an amount ("Section 318, 7 years").
_NEXT = (rf"(?:\s*(?:,\s*(?:and|or|और|आणि)?|/|[-–—]|&)\s*|\s+(?:and|or|to|और|या|एवं|व|आणि|किंवा)\s+){_NUM}"
         r"(?!\s*-?\s*(?:years?|months?|days?|lakhs?|crores?|rupees|per\s*cent|percent|%|वर्ष|साल|मही|महि|दिन|दिव|लाख|हज़ार|हजार|रुप))")
_SEC = re.compile(rf"(?:\b(?:sections?|secs?\.?|ss?\.|u/s\.?)|(?:धारा|कलम)[\u0900-\u097F]*)\s*({_NUM}(?:{_NEXT})*)", re.I)
_ONE = re.compile(r"(\d{1,3}[A-Z]{0,2})((?:\s*\(\s*[0-9a-z]{1,4}\s*\))*)", re.I)
# The act right after the number ("Section 4 of the X Act"), or right before the word "section": "BNS Section 103",
# "X Act, 1961 — Section 4", and in Hindi and Marathi "X Act, 2000 की धारा 66D", "BNS च्या कलम 85".
_ACT_AFTER = re.compile(r"\**\s*,?\s*(?:of|under)\s+(?:the\s+)?(?:central\s+)?\**", re.I)
_ACT_BEFORE = re.compile(r"\)?(?:,?\s*(?:18|19|20)\d{2})?\s*(?:\([^()]{1,60}\))?\**\s*(?:की|के\s+(?:तहत|अंतर्गत|अधीन)|के|का|च्या|ची|चे|चा|"
                         r"मधील|अंतर्गत|नुसार|[,:—–-])?\s*\**\s*")
_ACT_BESIDE = re.compile(r"\s*,?\s*")   # "Section 531, BNSS", "Section 420 IPC" (when no act stands before the section)
# "Section 19 of that Act": the act named last.
_SAME_ACT = re.compile(r"\**\s*,?\s*(?:of|under)\s+(?:that|this|the|the\s+same|the\s+said)\s+Act\b", re.I)
_SAME_ACT_BEFORE = re.compile(r"(?:उस|उसी|इस|इसी|त्या|त्याच|या|याच)\s+(?:अधिनियम|कानून|कायद्या|संहिता|Act)\s*(?:की|के\s+तहत|के|च्या|तील|मधील)?\s*$")
_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_LIVE_TTL = 12 * 3600
_live_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()


def _attached(line: str, m: re.Match, named: list[tuple]) -> str | None:
    """The act written right at the section: "Section 482 of the BNSS", "BNSS, Section 482"."""
    return (next((a for s, _e, a in named if s >= m.end() and _ACT_AFTER.fullmatch(line, m.end(), s)), None)
            or next((a for _s, e, a in named if e <= m.start() and _ACT_BEFORE.fullmatch(line, e, m.start())), None)
            or next((a for s, _e, a in named if s >= m.end() and _ACT_BESIDE.fullmatch(line, m.end(), s)), None))


def cited(text: str, limit: int = 12) -> list[dict]:
    """Sections cited with an identifiable Act: [{label, number, sub, act}] in order, without repeats."""
    out, seen = [], set()
    text = (text or "").translate(_DIGITS)
    all_acts = citations.mentioned_acts(text)
    last = None   # the act named last on an earlier line
    # The act the answer itself gives a section somewhere: "Section 482 of the BNSS … Section 482(4) excludes …".
    given: dict[str, set[str]] = {}
    for line in text.splitlines():
        named = citations.find_acts(line)
        for m in _SEC.finditer(line) if named else ():
            if act := _attached(line, m, named):
                for one in _ONE.finditer(m.group(1)):
                    given.setdefault(one.group(1).upper(), set()).add(act)
    for line in text.splitlines():
        if re.match(r"\s*\|?\s*(?:provision|section)\s*\|", line, re.I):   # a verification table's own header
            continue
        named = citations.find_acts(line)
        line_acts = list(dict.fromkeys(a for _s, _e, a in named))
        for m in _SEC.finditer(line):
            act = _attached(line, m, named)
            if not act and (_SAME_ACT.match(line, m.end()) or _SAME_ACT_BEFORE.search(line[:m.start()])):
                act = next((a for _s, e, a in reversed(named) if e <= m.start()), last)
            if not act:
                same = set().union(*(given.get(o.group(1).upper(), set()) for o in _ONE.finditer(m.group(1))))
                act = same.pop() if len(same) == 1 else None
            if not act:
                near = citations.parse_refs(line[m.start(): m.end() + 90])
                act = next((r.act for r in near if r.act), None) or (line_acts[0] if len(line_acts) == 1 else None)
            if not act and not line_acts and len(all_acts) == 1:   # the whole answer is about one act
                act = all_acts[0]
            if not act:
                continue
            for one in _ONE.finditer(m.group(1)):
                number, sub = one.group(1).upper(), re.sub(r"\s+", "", one.group(2) or "").lower()
                if (act, number, sub) in seen:
                    continue
                seen.add((act, number, sub))
                out.append({"label": f"Section {number}{sub}", "number": number, "sub": sub, "act": act})
                if len(out) >= limit:
                    return out
        last = named[-1][2] if named else last
    return out


# ── India Code, live ───────────────────────────────────────────────────────────────────────────────────────────────
def _amendments(history_html: str) -> list[str]:
    text = re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", history_html or "")))
    acts = re.findall(r"((?:The\s+)?[A-Z][A-Za-z()\s,]{3,80}?\(Amendment\)\s+Act,?\s+(?:19|20)\d{2})", text)
    out = []
    for a in acts:
        a = re.sub(r"\s+", " ", a).strip()
        if a not in out:
            out.append(a)
    return out[:8]


def live_status(item_url: str | None, pdf_url: str | None) -> dict:
    """India Code's current record for an Act (cached for a few hours). {'ok': False, 'error': …} when unreachable."""
    if not item_url:
        return {"ok": False, "error": "no India Code record is linked to this library copy"}
    with _lock:
        hit = _live_cache.get(item_url)
        if hit and time.time() - hit[0] < _LIVE_TTL:
            return dict(hit[1])
    from . import indiacode
    uuid = item_url.rstrip("/").split("/")[-1]
    try:
        import httpx
        with httpx.Client(headers={"User-Agent": "NyaySutra-AI/1.0 (legal research prototype; status check)"},
                          timeout=httpx.Timeout(12, connect=6), follow_redirects=False) as c:
            item = indiacode._get_json(c, f"{indiacode.API}/core/items/{uuid}")
            info = indiacode.describe(item)
            pdf = indiacode.english_pdf(c, uuid)
        md = item.get("metadata") or {}
        res = {"ok": True, "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "repealed": info["repealed"], "title": info["title"], "enforcement_date": info["enforcement_date"],
               "last_modified": ((md.get("dc.date.last_modified") or [{}])[0].get("value") or ""),
               "amendments": _amendments(((md.get("dc.legislation.history") or [{}])[0].get("value") or "")),
               "same_file": bool(pdf and pdf.get("uuid") and pdf["uuid"] in (pdf_url or "")),
               "official_file": (pdf or {}).get("name", "")}
    except Exception as exc:   # network, India Code down, unexpected record: say so, never guess
        log.warning("India Code status check failed: %s", exc)
        res = {"ok": False, "error": "India Code could not be reached for a live check"}
    with _lock:
        _live_cache[item_url] = (time.time(), res)
    return dict(res)


def clear_cache() -> None:
    with _lock:
        _live_cache.clear()


# ── Verification ───────────────────────────────────────────────────────────────────────────────────────────────────
_NEW_CODES = {"Indian Penal Code": "Bharatiya Nyaya Sanhita, 2023", "Code of Criminal Procedure":
              "Bharatiya Nagarik Suraksha Sanhita, 2023", "Evidence Act": "Bharatiya Sakshya Adhiniyam, 2023"}


def verify(refs: list[dict], live: bool | None = None) -> list[dict]:
    live = config.LAW_LIVE_CHECK if live is None else live
    rows = []
    for r in refs:
        hit = library.lookup_provision(r["act"], f"Section {r['number']}", max_chars=6000)
        row = {**r, "found": hit.get("found", False)}
        if not row["found"]:
            # "Section not found" would wrongly suggest the section does not exist when the Act itself is not held.
            row["act_in_library"] = library.has_act(r["act"])
        if hit.get("found"):
            meta = library.act_meta(hit["act_title"])
            body = re.sub(r"\s+", " ", hit.get("text") or "").lower()
            last = re.findall(r"\(\s*([0-9a-z]{1,4})\s*\)", r["sub"])
            row.update(act_title=hit["act_title"], page=hit.get("page"), doc_id=hit.get("doc_id"),
                       file_url=hit.get("pdf_url"), official_url=hit.get("official_url") or meta.get("item_url"),
                       library_date=(hit.get("fetched_at") or "")[:10], repealed=bool(hit.get("repealed")),
                       jurisdiction=meta.get("jurisdiction") or "Central",
                       sub_ok=(None if not last else bool(re.search(rf"\(\s*{re.escape(last[-1])}\s*\)", body))),
                       heading=hit.get("heading"))
            row["live"] = live_status(row["official_url"], meta.get("pdf_url")) if live else {"ok": False,
                                                                                               "error": "not checked"}
        rows.append(row)
    return rows


# Plain wording when a cited provision cannot be shown from the library, in the answer's language. An Act the library
# does not hold is said so — never "section not found", which would suggest the section does not exist.
_NOT_FOUND = {
    "en": {"no_act": "The {act} is not in the app's library of official Acts, so {sec} could not be checked here. This "
                     "does not mean the section does not exist — check it in an official copy of the Act.",
           "no_sec": "{sec} was not found in the official text of the {act} held in the library — check the section "
                     "number and the Act.",
           "cell_act": "Act not in library", "cell_sec": "not found", "sec": "Section {n}"},
    "hi": {"no_act": "{act} ऐप की आधिकारिक अधिनियमों की लाइब्रेरी में नहीं है, इसलिए {sec} की जाँच यहाँ नहीं हो सकी। "
                     "इसका अर्थ यह नहीं कि यह धारा मौजूद नहीं है — इसे अधिनियम की आधिकारिक प्रति में जाँचें।",
           "no_sec": "{sec} लाइब्रेरी में रखे {act} के आधिकारिक पाठ में नहीं मिली — धारा संख्या और अधिनियम जाँचें।",
           "cell_act": "अधिनियम लाइब्रेरी में नहीं", "cell_sec": "नहीं मिली", "sec": "धारा {n}"},
    "mr": {"no_act": "{act} ॲपच्या अधिकृत कायद्यांच्या ग्रंथालयात नाही, त्यामुळे {sec} ची तपासणी येथे होऊ शकली नाही. "
                     "याचा अर्थ हे कलम अस्तित्वात नाही असा नाही — कायद्याच्या अधिकृत प्रतीत ते तपासा.",
           "no_sec": "{sec} ग्रंथालयातील {act} च्या अधिकृत मजकुरात सापडले नाही — कलम क्रमांक आणि कायदा तपासा.",
           "cell_act": "कायदा ग्रंथालयात नाही", "cell_sec": "सापडले नाही", "sec": "कलम {n}"},
}


def _not_found(row: dict, lang: str) -> tuple[str, str, str]:
    """(claim label, explanation, 'Official text' cell) for a provision the library could not show."""
    t = _NOT_FOUND.get(lang) or _NOT_FOUND["en"]
    sec = t["sec"].format(n=f"{row['number']}{row.get('sub') or ''}")
    if row.get("act_in_library") is False:
        return "Information unavailable", t["no_act"].format(act=row["act"], sec=sec), t["cell_act"]
    return "Requires verification", t["no_sec"].format(act=row["act"], sec=sec), t["cell_sec"]


def _status(row: dict, lang: str = "en") -> tuple[str, str]:
    """(claim label, explanation)."""
    if not row["found"]:
        return _not_found(row, lang)[:2]
    if row.get("sub_ok") is False:
        return "Requires verification", (f"The official text of {row['label'].split('(')[0]} does not contain the clause "
                                         f"{row['sub']} as cited — check the sub-section / clause.")
    lv = row.get("live") or {}
    new = next((v for k, v in _NEW_CODES.items() if k.lower() in (row.get("act_title") or "").lower()), None)
    if (lv.get("ok") and lv.get("repealed")) or (not lv.get("ok") and row.get("repealed")):
        extra = (f" It was replaced by the {new} with effect from 1 July 2024; check which law applied on the date of the "
                 "conduct." if new else " Check which law applied on the date of the events.")
        # Repealed Acts India Code no longer serves (IPC, CrPC, Evidence Act) are marked so in the library's record.
        who = "India Code marks" if lv.get("ok") else "The library records"
        act = re.sub(r"^the\s+", "", row["act_title"], flags=re.I)
        return "Requires verification", f"{who} the {act} as repealed.{extra}"
    if lv.get("ok"):
        same = ("the official English text is the same file as the library copy" if lv.get("same_file") else
                "India Code now holds a different official file than the library copy — re-check the current text")
        amend = (" Amendments named in India Code's legislative history: " + "; ".join(lv["amendments"]) + "."
                 if lv.get("amendments") else "")
        return ("External authority verified" if lv.get("same_file") else "Requires verification",
                f"In force according to India Code (record last modified {lv.get('last_modified') or 'n/a'}); {same}.{amend}")
    return "Requires verification", (f"Text from the library copy of India Code downloaded on {row.get('library_date') or '?'}; "
                                     f"the current status could not be checked live ({lv.get('error', 'not checked')}).")


def summary(row: dict, lang: str = "en") -> dict:
    """What the verification table says about one provision, in short: its claim label (the table's Status column),
    and why it is not verified — act_missing, not_found, clause, repealed or unconfirmed (None when verified).
    Short answers (F6) state these in their own lines, so no warning of the table is lost."""
    label, _why = _status(row, lang)
    if not row.get("found"):
        issue = "act_missing" if row.get("act_in_library") is False else "not_found"
    elif row.get("sub_ok") is False:
        issue = "clause"
    elif label == "External authority verified":
        issue = None
    else:
        lv = row.get("live") or {}
        issue = "repealed" if ((lv.get("ok") and lv.get("repealed")) or (not lv.get("ok") and row.get("repealed"))) \
            else "unconfirmed"
    new = next((v for k, v in _NEW_CODES.items() if k.lower() in (row.get("act_title") or "").lower()), None)
    return {"label": label, "issue": issue, "replaced_by": new if issue == "repealed" else None}


def render(rows: list[dict], lang: str = "en") -> str:
    if not rows:
        return ""
    today = clock.stamp() if hasattr(clock, "stamp") else date.today().isoformat()
    out = ["", "", "### Statutory provisions — verification (checked by code)", "",
           f"Date of legal verification: **{today}**. Source: official bare-act library (India Code copies) and a live "
           "check of India Code (indiacode.gov.in).", "",
           "| Provision | Jurisdiction | Official text | Status | Current legal status |", "|---|---|---|---|---|"]
    for r in rows:
        label, why = _status(r, lang)
        if r["found"]:
            links = f"[library copy, p. {r.get('page') or 1}]({r['file_url']})" if r.get("file_url") else ""
            if r.get("official_url"):
                links += f"{' · ' if links else ''}[India Code]({r['official_url']})"
            sub = "" if r.get("sub_ok") is None else (" · clause found" if r["sub_ok"] else " · clause NOT found")
            text = f"{links}{sub}"
        else:
            text = _not_found(r, lang)[2]
        act = re.sub(r"^the\s+", "", r.get("act_title") or r["act"], flags=re.I)
        out.append(f"| {r['label']} of the {act} | {r.get('jurisdiction') or '—'} | {text} | "
                   f"**{label}** | {why.replace('|', '/')} |")
    out.append("")
    out.append("*Subsequent judicial interpretation of these provisions is not checked here; amendments are as listed by "
               "India Code. The advocate must confirm the law applicable on the relevant dates.*")
    return "\n".join(out)


# ── Hindu Marriage Act: conditions that depend on dates ────────────────────────────────────────────────────────────
_HMA_TRIGGER = re.compile(r"\bhindu marriage act\b|\bhma\b|\bdivorce\b|\bdissolution of marriage\b|\b13\s*\(1\)|\b13b\b|"
                          r"\bdesert\w*|\bmutual consent\b|\bcruelty\b", re.I)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def _phrase(text: str, rx: str) -> str | None:
    m = re.search(rx, _norm(text), re.I)
    return m.group(0) if m else None


def _fmt(iso: str) -> str:
    return datefind.long_form(date.fromisoformat(iso))


def hma_conditions(question: str, answer: str, rec) -> str:
    """Statutory conditions of the HMA divorce grounds, checked against the official text and the case record."""
    if rec is None or not _HMA_TRIGGER.search(f"{question}\n{answer}"):
        return ""
    s13 = library.lookup_provision("Hindu Marriage Act", "Section 13", max_chars=9000)
    s13b = library.lookup_provision("Hindu Marriage Act", "Section 13B", max_chars=4000)
    if not s13.get("found"):
        return ""
    t13, t13b = s13.get("text") or "", s13b.get("text") or ""
    sep = sorted({e.date for e in rec.events if e.event == "separation" and e.kind != "document date"})
    filing = sorted({e.date for e in rec.events if e.event == "filing"})
    sep_src = "; ".join(sorted({f"{_fmt(e.date)} — stated by {e.party} ([{e.n}] `{e.filename}` p. {e.page})"
                                for e in rec.events if e.event == "separation"})) or "not stated in any document"
    pet = next((d for d in rec.documents if d.role == "petitioner_pleading"), None)
    pet_date = next((m for f in rec.facts if pet and f.n == pet.n for m in f.dates if m.kind == "document date"), None)
    rows = []
    # 13(1)(ib) desertion
    desert = _phrase(t13, r"deserted the petitioner for a continuous period of not less than two years immediately "
                          r"preceding the presentation of the petition")
    if filing and sep:
        two = date.fromisoformat(sep[0])
        try:
            two = two.replace(year=two.year + 2)
        except ValueError:   # 29 February
            two = two.replace(year=two.year + 2, day=28)
        ok = date.fromisoformat(filing[0]) >= two
        can = (f"Separation {_fmt(sep[0])} → presentation {_fmt(filing[0])}: two years "
               f"{'completed' if ok else 'NOT completed'} (dates are party statements — prove them).")
    else:
        can = ("**Cannot be determined.** No document establishes when the petition was presented"
               + (f"; the petition's own date ({datefind.long_form(pet_date.date)}, p. {pet_date.page}) is its signature "
                  f"date, not proof of presentation" if pet_date else "") + ". Desertion also needs proof that it was "
               "without reasonable cause and without the petitioner's consent — not shown by any document.")
    rows.append(("Desertion — s. 13(1)(ib)", f"\"{desert}\"" if desert else "phrase not found in the library text",
                 "found in the official text" if desert else "not verified",
                 f"Separation: {sep_src}. Filing / presentation date: "
                 + ("; ".join(_fmt(x) for x in filing) if filing else "not stated in any document") + ".", can))
    # 13(1)(ia) cruelty
    cruelty = _phrase(t13, r"has,? after the solemni[sz]ation of the marriage,? treated the petitioner with cruelty")
    incidents = sorted({e.date for e in rec.events if e.event == "incident"})
    rows.append(("Cruelty — s. 13(1)(ia)", f"\"{cruelty}\"" if cruelty else "phrase not found in the library text",
                 "found in the official text" if cruelty else "not verified",
                 ("Alleged incidents on " + ", ".join(_fmt(x) for x in incidents) + " (party allegations). "
                  if incidents else "No dated incident is stated. ")
                 + ("No evidence is attached. " if not rec.evidence_on_file else "")
                 + ("The respondent's denial is only mediator-recorded. " if not rec.respondent_docs else ""),
                 "**Not determinable from the documents.** Disagreements, a breakdown of the relationship or failed "
                 "reconciliation are not by themselves legal cruelty: the conduct must be proved by evidence and "
                 "assessed under the applicable legal test by the court."))
    # 13B mutual consent
    mutual = _phrase(t13b, r"have been living separately for a period of one year or more")
    if mutual or t13b:
        today = date.today()
        since = (f"{(today - date.fromisoformat(sep[0])).days} days had passed by {datefind.long_form(today)} since the "
                 f"alleged separation date" if sep else "no separation date is stated")
        rows.append(("Mutual consent — s. 13B", f"\"{mutual}\"" if mutual else "phrase not found in the library text",
                     "found in the official text" if mutual else "not verified",
                     f"{since}. A joint petition by both spouses is required"
                     + ("; no document shows the respondent's consent, and mediation ended without settlement"
                        if any(p.category == "outcome" for p in rec.passages) else "; no document shows the "
                                                                                    "respondent's consent") + ".",
                     "**Not available on these documents** unless both parties agree and present a joint petition."))
    out = ["", "", "### Statutory conditions checked against the case record (Hindu Marriage Act)", "",
           "| Ground | Condition in the official text | Text | What the case file shows | Can it be determined? |",
           "|---|---|---|---|---|"]
    for g, cond, ok, facts, can in rows:
        out.append(f"| {g} | {cond} | **{'Source verified' if 'found' in ok else 'Requires verification'}** | "
                   f"{facts.replace('|', '/')} | {can.replace('|', '/')} |")
    return "\n".join(out)
