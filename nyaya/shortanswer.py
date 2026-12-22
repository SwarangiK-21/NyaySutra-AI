"""F6 — short answers: 5–8 lines with the citations first, built around the model's few lines by code.

    line 1        **Citations:** [1] … · [2] …            (from the [n] the answer cites — code, not the model)
    lines 2…      the answer, one point per line           (the model, SHORT_ANSWER_SYSTEM)
    last line     ✓ / ⚠️ the verification result           (from the same checks a detailed answer gets)

A short answer is checked exactly like a detailed one — the citation audit, the quotation and page checks, the cited
Acts and judgments (lawcheck / judgmentcheck) and the case-record consistency check all run on the lines the advocate
reads. Every warning the verification table shows ("Requires verification", "Information unavailable", a repealed Act,
an unsupported statement) is named in the last line, so collapsing the table never hides a failed check. The full
tables follow the short lines in the stored answer; the chat shows them collapsed, one click to open (no new model
call). Which part is the short answer is recorded in the message's meta: {"short": {"lines": n, "details": bool}}.

The preference (`answer_length`, per user) chooses the default; one question can still ask for the other format.
Nothing changes for an answer in detailed mode, which stays the default.
"""
from __future__ import annotations

import re

PREF_KEY = "answer_length"
LENGTHS = ("detailed", "short")
DEFAULT = "detailed"   # existing users see no change until they choose short answers
MIN_LINES, MAX_LINES = 5, 8
MAX_BODY = MAX_LINES - 2   # the citations line comes first and the verification line last
MAX_CITED = 4               # citations named on the first line; the rest are counted
# Put after the model's lines before the checks run: everything the checks append comes after it, so the short lines
# and the verification tables can be told apart afterwards. Invisible separators only — no check can match it.
DETAILS_MARK = "\n\n⁣⁣⁣\n\n"

TEXT: dict[str, dict[str, str]] = {
    "en": {
        "citations": "Citations",
        "no_citations": "none — the answer cites no source",
        "more": "+{n} more",
        "verified": "Verified by code:",
        "ok_law": "{n} cited provision(s) found in the official text and in force according to India Code",
        "ok_judgments": "{n} judgment(s) confirmed in the Supreme Court register",
        "ok_sources": "every citation matches its source",
        "check": "Check before relying on this:",
        "table": "The full verification table is below.",
        "law_act_missing": "{prov} of the {act} — Information unavailable (Act not in the library, not checked)",
        "law_not_found": "{prov} of the {act} — Requires verification (not found in the official text)",
        "law_clause": "{prov} of the {act} — Requires verification (clause not found in the official text)",
        "law_repealed": "{prov} of the {act} — Requires verification (Act repealed)",
        "law_replaced": "{prov} of the {act} — Requires verification (Act repealed; replaced by the {new} from 1 July 2024)",
        "law_unconfirmed": "{prov} of the {act} — Requires verification (current status not confirmed live with India Code)",
        "judgment": "{name} — {label}",
        "unsupported": "{n} statement(s) or citation(s) not supported by the sources",
        "audit_partial": "citations checked by code only (the model check was unavailable)",
        "pages": "page references that do not exist in the cited document",
        "sections": "section references the cited document does not have",
        "findings": "statements of a court finding, with no court order on file",
        "quotes": "{n} quotation(s) not found in the sources (shown as paraphrase)",
        "record": "{n} point(s) inconsistent with the case record",
        "detailed_hint": "For the full reasoning, ask for a detailed answer.",
        "sources_hint": "Sources: {n} passage(s) — open any [n] or the Sources panel to read them.",
    },
    "hi": {
        "citations": "उद्धरण",
        "no_citations": "कोई नहीं — उत्तर किसी स्रोत का उद्धरण नहीं देता",
        "more": "+{n} और",
        "verified": "कोड द्वारा सत्यापित:",
        "ok_law": "{n} उद्धृत प्रावधान आधिकारिक पाठ में मिले और India Code के अनुसार लागू हैं",
        "ok_judgments": "{n} निर्णय सुप्रीम कोर्ट रजिस्टर में पुष्ट",
        "ok_sources": "हर उद्धरण अपने स्रोत से मेल खाता है",
        "check": "भरोसा करने से पहले जाँचें:",
        "table": "पूरी सत्यापन तालिका नीचे है।",
        "law_act_missing": "{act} की {prov} — Information unavailable (अधिनियम लाइब्रेरी में नहीं, जाँच नहीं हुई)",
        "law_not_found": "{act} की {prov} — Requires verification (आधिकारिक पाठ में नहीं मिली)",
        "law_clause": "{act} की {prov} — Requires verification (खंड आधिकारिक पाठ में नहीं मिला)",
        "law_repealed": "{act} की {prov} — Requires verification (अधिनियम निरस्त)",
        "law_replaced": "{act} की {prov} — Requires verification (अधिनियम निरस्त; 1 जुलाई 2024 से {new} द्वारा प्रतिस्थापित)",
        "law_unconfirmed": "{act} की {prov} — Requires verification (वर्तमान स्थिति India Code से लाइव पुष्ट नहीं)",
        "judgment": "{name} — {label}",
        "unsupported": "{n} कथन या उद्धरण स्रोतों से समर्थित नहीं",
        "audit_partial": "उद्धरण केवल कोड से जाँचे गए (मॉडल जाँच उपलब्ध नहीं थी)",
        "pages": "ऐसे पृष्ठ संदर्भ जो उद्धृत दस्तावेज़ में नहीं हैं",
        "sections": "ऐसे धारा संदर्भ जो उद्धृत दस्तावेज़ में नहीं हैं",
        "findings": "न्यायालय के निष्कर्ष के कथन, जबकि कोई न्यायालय आदेश फ़ाइल में नहीं है",
        "quotes": "{n} उद्धरण-चिह्नित अंश स्रोतों में नहीं मिले (सारांश के रूप में दिखाए गए)",
        "record": "{n} बिंदु केस रिकॉर्ड से मेल नहीं खाते",
        "detailed_hint": "पूरे तर्क के लिए विस्तृत उत्तर माँगें।",
        "sources_hint": "स्रोत: {n} अंश — पढ़ने के लिए कोई [n] या स्रोत पैनल खोलें।",
    },
    "mr": {
        "citations": "संदर्भ",
        "no_citations": "काहीही नाही — उत्तर कोणत्याही स्रोताचा संदर्भ देत नाही",
        "more": "+{n} आणखी",
        "verified": "कोडद्वारे पडताळले:",
        "ok_law": "{n} संदर्भित तरतुदी अधिकृत मजकुरात सापडल्या आणि India Code नुसार लागू आहेत",
        "ok_judgments": "{n} निकाल सर्वोच्च न्यायालयाच्या नोंदवहीत निश्चित",
        "ok_sources": "प्रत्येक संदर्भ त्याच्या स्रोताशी जुळतो",
        "check": "अवलंबून राहण्यापूर्वी तपासा:",
        "table": "संपूर्ण पडताळणी तक्ता खाली आहे.",
        "law_act_missing": "{act} चे {prov} — Information unavailable (कायदा ग्रंथालयात नाही, तपासणी झाली नाही)",
        "law_not_found": "{act} चे {prov} — Requires verification (अधिकृत मजकुरात सापडले नाही)",
        "law_clause": "{act} चे {prov} — Requires verification (खंड अधिकृत मजकुरात सापडला नाही)",
        "law_repealed": "{act} चे {prov} — Requires verification (कायदा रद्द)",
        "law_replaced": "{act} चे {prov} — Requires verification (कायदा रद्द; 1 जुलै 2024 पासून {new} ने बदलला)",
        "law_unconfirmed": "{act} चे {prov} — Requires verification (सद्यस्थिती India Code वरून थेट निश्चित नाही)",
        "judgment": "{name} — {label}",
        "unsupported": "{n} विधाने किंवा संदर्भ स्रोतांनी समर्थित नाहीत",
        "audit_partial": "संदर्भ फक्त कोडने तपासले (मॉडेल तपासणी उपलब्ध नव्हती)",
        "pages": "संदर्भित दस्तऐवजात नसलेले पृष्ठ संदर्भ",
        "sections": "संदर्भित दस्तऐवजात नसलेले कलम संदर्भ",
        "findings": "न्यायालयीन निष्कर्षाची विधाने, पण कोणताही न्यायालयीन आदेश फाइलवर नाही",
        "quotes": "{n} अवतरणे स्रोतांमध्ये सापडली नाहीत (सारांश म्हणून दाखवली)",
        "record": "{n} मुद्दे प्रकरणाच्या नोंदीशी विसंगत",
        "detailed_hint": "संपूर्ण विवेचनासाठी सविस्तर उत्तर मागा.",
        "sources_hint": "स्रोत: {n} उतारे — वाचण्यासाठी कोणताही [n] किंवा स्रोत पॅनेल उघडा.",
    },
}


def normalise(value: str | None) -> str:
    """A requested or saved answer length; anything else is the default (detailed)."""
    return value if value in LENGTHS else DEFAULT


def _t(lang: str) -> dict[str, str]:
    return TEXT.get(lang) or TEXT["en"]


# ── The answer lines ───────────────────────────────────────────────────────────────────────────────────────────────
_HEADING_ONLY = re.compile(r"#{1,4}\s+[^\[\]]*|\*\*[^*\[\]]{1,60}\*\*\s*:?")
_LEAD_HEADING = re.compile(r"^\*\*(?:short answer|answer|analysis|संक्षिप्त उत्तर|थोडक्यात उत्तर)[^*]{0,40}\*\*\s*[—:–-]?\s*",
                           re.I)
_MARKER = re.compile(r"^(?:[-*+•]|\d{1,2}[.)])\s+")
_OWN_LIST = re.compile(r"^\**\s*(?:citations?|sources?|verification)\s*\**\s*:", re.I)
_SENTENCE = re.compile(r"(?<=[.!?।])(?<!\bv\.)(?<!\bvs\.)(?<!\bNo\.)(?<!\bs\.)(?<!\bSec\.)(?<!\bArt\.)(?<!\bcl\.)\s+"
                       r"(?=[A-Zऀ-ॿ\[(\"“])")


def _lines(body: str) -> list[str]:
    out = []
    for raw in body.replace("\r", "").split("\n"):
        line = raw.strip()
        if not line or re.fullmatch(r"[-*_=|: ]{3,}", line):
            continue
        line = _LEAD_HEADING.sub("", line)
        line = _MARKER.sub("", re.sub(r"^>\s*", "", line)).strip()
        if not line or _OWN_LIST.match(line):   # the model was told not to list citations: the app writes them
            continue
        if _HEADING_ONLY.fullmatch(line):
            continue   # a bare heading ("**Analysis**") carries no content
        out.append(line)
    if 0 < len(out) < MIN_LINES - 2:   # too few lines: one sentence per line
        out = [s.strip() for line in out for s in _SENTENCE.split(line) if s.strip()]
    if len(out) > MAX_BODY:   # never more than 8 lines: the overflow joins the last line instead of being dropped
        out = out[:MAX_BODY - 1] + [" ".join(out[MAX_BODY - 1:])]
    return out


# ── The citations line (first) ─────────────────────────────────────────────────────────────────────────────────────
def cited_numbers(text: str, n_sources: int) -> list[int]:
    """The source numbers the text cites, in order of first appearance; numbers with no source are left out (the
    citation audit reports them)."""
    seen: list[int] = []
    for m in re.finditer(r"\[(\d{1,2})\]", text):
        n = int(m.group(1))
        if 1 <= n <= n_sources and n not in seen:
            seen.append(n)
    return seen


def _label(src: dict) -> str:
    text = re.sub(r"\s+", " ", str(src.get("citation") or src.get("title") or "")).strip()
    text = text.replace("[", "(").replace("]", ")")   # never mistaken for another citation
    return text if len(text) <= 80 else text[:79].rstrip(" ,;") + "…"


def citations_line(body: str, sources: list[dict], lang: str) -> str:
    t = _t(lang)
    nums = cited_numbers(body, len(sources))
    if not nums:
        return f"**{t['citations']}:** {t['no_citations']}"
    by_n = {int(s.get("n") or i): s for i, s in enumerate(sources, 1)}
    items = [f"[{n}] {_label(by_n.get(n) or {})}".rstrip() for n in nums[:MAX_CITED]]
    if len(nums) > MAX_CITED:
        items.append(t["more"].format(n=len(nums) - MAX_CITED))
    return f"**{t['citations']}:** " + " · ".join(items)


# ── The verification line (last) ──────────────────────────────────────────────────────────────────────────────────
def problems(meta: dict, lang: str) -> list[str]:
    """Every warning the checks raised, in short — the same items the verification tables and notes show."""
    t = _t(lang)
    out: list[str] = []
    for r in meta.get("law_check") or []:
        issue = r.get("issue")
        if not issue and r.get("label") in (None, "External authority verified"):
            continue
        key = {"act_missing": "law_act_missing", "not_found": "law_not_found", "clause": "law_clause",
               "repealed": "law_replaced" if r.get("replaced_by") else "law_repealed"}.get(issue, "law_unconfirmed")
        out.append(t[key].format(prov=r.get("provision") or "", act=r.get("act") or "", new=r.get("replaced_by") or ""))
    for r in meta.get("judgment_check") or []:
        if r.get("label") != "External authority verified":
            out.append(t["judgment"].format(name=re.sub(r"\s+", " ", str(r.get("name") or ""))[:90],
                                            label=r.get("label") or "Requires verification"))
    v = meta.get("verify") or {}
    if v.get("unsupported"):
        out.append(t["unsupported"].format(n=len(v["unsupported"])))
    elif v and v.get("checked") is False:
        out.append(t["audit_partial"])
    if meta.get("page_check"):
        out.append(t["pages"])
    if meta.get("section_check"):
        out.append(t["sections"])
    if meta.get("finding_check"):
        out.append(t["findings"])
    if (meta.get("quotes") or {}).get("unverified"):
        out.append(t["quotes"].format(n=meta["quotes"]["unverified"]))
    if (meta.get("validation") or {}).get("issues"):
        out.append(t["record"].format(n=meta["validation"]["issues"]))
    return out


def verification_line(meta: dict, lang: str, details: bool) -> str:
    t = _t(lang)
    stop = "।" if lang == "hi" else "."
    found = problems(meta, lang)
    if found:
        shown = found[:3] + ([t["more"].format(n=len(found) - 3)] if len(found) > 3 else [])
        line = f"⚠️ **{t['check']}** " + "; ".join(shown) + stop
    else:
        parts = []
        if meta.get("law_check"):
            parts.append(t["ok_law"].format(n=len(meta["law_check"])))
        if meta.get("judgment_check"):
            parts.append(t["ok_judgments"].format(n=len(meta["judgment_check"])))
        parts.append(t["ok_sources"])
        line = f"✓ **{t['verified']}** " + "; ".join(parts) + stop
    return line + (f" {t['table']}" if details else "")


def compose(body: str, details: str, sources: list[dict], meta: dict, lang: str = "en") -> str:
    """The short answer: the citations line, the answer lines, the verification line — 5 to 8 lines."""
    t = _t(lang)
    lines = _lines(body)
    out = [citations_line(body, sources, lang), *lines, verification_line(meta, lang, bool(details.strip()))]
    if len(out) < MIN_LINES:   # a one- or two-line answer: say where the rest is, instead of padding the answer
        out.insert(-1, t["detailed_hint"])
    if len(out) < MIN_LINES and sources:
        out.insert(-1, t["sources_hint"].format(n=len(sources)))
    return "\n".join(out)
