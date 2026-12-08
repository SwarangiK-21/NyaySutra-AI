"""Code-level intent rules around the planner.

The planner model classifies the meaning of the whole message (see prompts.PLANNER). These rules exist for the cases
where a model must not decide, or must not be the only one deciding:

* clock_question() — "what time is it / today's date" is answered from the clock, before any model sees it, so the
  time can never be invented. Anchored on the whole message, so "what is the time limit for an appeal" is not a time
  question.
* has_legal_angle() — a safety net against an over-restrictive classifier: a message the planner calls out_of_scope
  is still researched when it carries a legal signal (cybercrime, IT Act, FIR, court, rights, …).
* looks_like_code_request() — used only when the planner itself failed, so an unrelated coding request still gets
  the redirect instead of a library search.
* strip_parties() — client and opposite-party names are removed before a query is sent to the web.
"""
from __future__ import annotations

import re

from . import guardrails

_PRE = (r"(?:(?:hi|hello|hey|ok|okay|please|pls|plz|so|and|now|nyaysutra|tell\s+me|can\s+you\s+tell\s+me|"
        r"could\s+you\s+tell\s+me|do\s+you\s+know|may\s+i\s+know|i\s+want\s+to\s+know)[\s,]*)*")
_SUF = (r"(?:[\s,]+(?:now|right\s+now|today|currently|at\s+the\s+moment|in\s+india|in\s+ist|ist|indian\s+standard\s+time|"
        r"here|in\s+(?:mumbai|delhi|pune|kolkata|chennai|bengaluru|bangalore|hyderabad)|please|pls|plz|"
        r"bhai|ji|sir|madam|abhi))*")
_TIME = (r"(?:what(?:'s|\s+is)?\s+(?:the\s+)?(?:current\s+|exact\s+|present\s+)?time(?:\s+is\s+it)?|what\s+time\s+is\s+it|"
         r"(?:the\s+)?current\s+time|(?:the\s+)?time\s+(?:right\s+)?now|time\s+please|time\s*\?*|"
         r"(?:the\s+)?(?:current\s+)?(?:date\s+and\s+time|time\s+and\s+date)|"
         r"(?:abhi\s+)?kitne\s+baje\s+(?:hai|hain|he|hue)?|(?:abhi\s+)?(?:kya\s+)?time\s+(?:kya\s+)?(?:hua|hai|ho\s+gaya)|"
         r"samay\s+kya\s+(?:hai|hua)|(?:अभी\s+)?कितने\s+बजे(?:\s+हैं|\s+है)?|(?:अभी\s+)?(?:क्या\s+)?समय\s+(?:क्या\s+)?(?:है|हुआ)|"
         r"(?:आता\s+)?किती\s+वाजले(?:\s+आहेत)?|(?:आत्ता\s+)?वेळ\s+काय\s+(?:आहे|झाली))")
_DATE = (r"(?:what(?:'s|\s+is)?\s+(?:the\s+)?(?:today'?s\s+|current\s+|present\s+)?date(?:\s+today)?|today'?s\s+date|"
         r"(?:the\s+)?current\s+date|(?:what|which)\s+day\s+is\s+(?:it|today)|what\s+is\s+today|"
         r"aaj\s+(?:ki\s+)?(?:kya\s+)?(?:tarikh|tareekh|tarik|date)\s*(?:kya\s+)?(?:hai)?|"
         r"aaj\s+(?:kaun\s*sa|konsa|kon\s*sa)\s+din\s*(?:hai)?|आज\s+(?:की\s+)?(?:क्या\s+)?तारीख\s*(?:क्या\s+)?(?:है)?|"
         r"आज\s+कौन\s*सा\s+(?:दिन|वार)\s+है|आजची\s+तारीख\s*(?:काय\s+)?(?:आहे)?|आज\s+कोणता\s+वार\s+आहे)")
_TIME_RE = re.compile(rf"{_PRE}{_TIME}{_SUF}", re.I)
_DATE_RE = re.compile(rf"{_PRE}{_DATE}{_SUF}", re.I)


def _clean(message: str) -> str:
    t = guardrails.normalise(message).strip().lower()
    t = re.sub(r"[\s?!.।]+$", "", t)
    return re.sub(r"\s+", " ", t)


def clock_question(message: str) -> str | None:
    """'time' or 'date' when the whole message only asks for the current time or date; else None."""
    t = _clean(message)
    if not t or len(t) > 80:
        return None
    if _TIME_RE.fullmatch(t):
        return "time"
    if _DATE_RE.fullmatch(t):
        return "date"
    return None


_LEGAL = re.compile(
    r"\b(?:law|laws|legal|illegal|unlawful|lawful|legally|act|acts|section|sections|sec|article|clause|statute|rule|"
    r"court|courts|judge|judgment|judgement|verdict|tribunal|bench|high\s+court|supreme\s+court|case\s+law|precedent|"
    r"fir|bail|police|complaint|offen[cs]es?|crimes?|criminal|cyber\s*crimes?|cyber\s*(?:attack|security|fraud)|"
    r"punish\w*|penalt\w*|prosecut\w*|accused|trial|sentenc\w*|convict\w*|acquit\w*|rights?|constitution\w*|"
    r"ipc|bns|bnss|crpc|cpc|bsa|uapa|pmla|ndps|posh|rti|it\s+act|dpdp|data\s+protection|privacy|evidence|"
    r"contract|agreement|lawyer|advocate|attorney|petition|writ|appeal|liab\w*|complian\w*|regulat\w*|"
    r"copyright|patent|trademark|licen[cs]\w*|gst|income\s+tax|divorce|custody|maintenance|alimony|property|"
    r"tenant|landlord|rent|consumer|fraud|cheating|defamation|harass\w*|dowry|terror\w*|attack|murder|"
    r"arrest|custodial|investigation|nia|cbi|kanoon|kanooni|kanuni|adalat|vakil|thana|"
    r"कानून|क़ानून|कायदा|अदालत|न्यायालय|धारा|एफआईआर|जमानत|पुलिस|वकील|अपराध|शिकायत|अधिकार)\b", re.I)


def has_legal_angle(message: str) -> bool:
    return bool(_LEGAL.search(guardrails.normalise(message)))


_CODE = re.compile(
    r"\b(?:write|give|generate|create|make|build|show|fix|debug|explain|need)\b[^.?!\n]{0,40}?\b(?:code|program|"
    r"script|function|class|algorithm|website|web\s*site|web\s*page|app|html|css|javascript|typescript|python|java|"
    r"c\+\+|sql\s+query|regex|api)\b|\b(?:in|using)\s+(?:python|java|javascript|c\+\+|c#|golang|rust|php|kotlin|swift)\b",
    re.I)


_RECENT = re.compile(
    r"\b(?:latest|recent|recently|news|today'?s?|current(?:ly)?|this\s+(?:week|month|year)|yesterday|updates?|"
    r"happening|headlines|breaking|new\s+(?:laws?|bills?|acts?|rules?|amendments?|judgments?|rulings?)|"
    r"khabar|samachar|taza|taaza)\b|ताज़ा|ताजा|समाचार|खबर|ख़बर|आज|बातमी|नवीन|अलीकडील", re.I)


def asks_for_recent(message: str) -> bool:
    """The planner's 'news' is kept only when the message asks for something recent; a question about a past event
    (e.g. "tell me about the 26/11 attacks") is research."""
    return bool(_RECENT.search(guardrails.normalise(message)))


def looks_like_code_request(message: str) -> bool:
    t = guardrails.normalise(message)
    return bool(_CODE.search(t)) and not has_legal_angle(t)


# ── Case-document questions ──────────────────────────────────────────────────
# "How many documents are in this case?" is answered from the database, never from a search or a model.
_DOCS = r"(?:documents?|docs?|files?|papers?|uploads?|attachments?|दस्तावेज़?|दस्तावेजों|फ़ाइल(?:ें)?|फाइल(?:ें)?|कागदपत्र(?:े)?|दस्तऐवज|फाइल्स)"
_INVENTORY = re.compile(
    rf"\b(?:how\s+many|number\s+of|count\s+(?:of\s+)?(?:the\s+)?|total\s+(?:number\s+of\s+)?)[^?.!\n]{{0,30}}{_DOCS}"
    rf"|\b(?:which|what|list|show|name)\b[^?.!\n]{{0,25}}\b{_DOCS}\b[^?.!\n]{{0,30}}\b(?:uploaded|attached|available|on\s+(?:the\s+)?file|"
    rf"in\s+(?:this|the|my)\s+(?:case|matter|file)|are\s+there|do\s+(?:i|we)\s+have|have\s+(?:i|we)\s+uploaded)"
    rf"|\b(?:list|show)\s+(?:me\s+)?(?:all\s+)?(?:the\s+)?(?:uploaded\s+|case\s+)?{_DOCS}\s*$"
    rf"|\b(?:file\s*names?|names?\s+of\s+(?:the\s+|all\s+(?:the\s+)?)?{_DOCS})"
    rf"|\b(?:status|indexing|indexed|extraction|processing)\b[^?.!\n]{{0,30}}{_DOCS}"
    rf"|{_DOCS}[^?.!\n]{{0,30}}\b(?:indexed|processed|extracted|ready|uploaded\s+successfully|failed)\b"
    rf"|कितने\s+(?:दस्तावेज़?|दस्तावेजों|फ़ाइल|फाइल)|किती\s+(?:कागदपत्रे|दस्तऐवज|फाइल)", re.I)
# Words that make it a question about what the documents SAY, not which documents exist.
_CONTENT = re.compile(r"\b(?:mention|mentions|say|says|state|states|contain|contains|about|regarding|refer|refers|"
                      r"allege|alleges|summar\w*|compar\w*|dates?|contradict\w*|explain|analy[sz]\w*)\b", re.I)


_METADATA = re.compile(r"\b(?:document\s+ids?|doc(?:ument)?[\s_-]?ids?|case\s+ids?|mime(?:\s+types?)?|content\s+types?|"
                       r"storage\s+(?:ref\w*|paths?|locations?)|metadata|upload(?:ed)?\s+(?:timestamps?|times?|dates?)|"
                       r"(?:original|stored)\s+file\s*names?|error\s+details?|page\s+counts?|file\s+sizes?)\b", re.I)


def inventory_question(message: str) -> bool:
    """True when the message only asks which / how many documents the case has, or their names, status or metadata
    (IDs, MIME types, storage references, upload times, errors) — all answered from the database."""
    t = _clean(message)
    if not t:
        return False
    if _METADATA.search(t) and re.search(_DOCS, t, re.I) and not re.search(r"\b(?:summar\w*|compar\w*|contradict\w*|"
                                                                          r"allege\w*|explain|analy[sz]\w*)\b", t, re.I):
        return len(t) <= 600
    return len(t) <= 160 and bool(_INVENTORY.search(t)) and not _CONTENT.search(t)


def inventory_detail(message: str) -> bool:
    """The inventory question asks for the full record of each document (IDs, MIME type, storage, timestamps…)."""
    return bool(_METADATA.search(_clean(message)))


# ── Whole-collection analysis tasks (decided by code, so they never depend on a search sample) ──────────────────
_TASKS = (
    ("timeline", re.compile(r"\b(?:dates?|timeline|chronolog\w*|when\s+did|sequence\s+of\s+events)\b|तारीख|तिथि|दिनांक",
                            re.I)),
    ("missing", re.compile(r"\b(?:missing|absent|lacking|gaps?|not\s+(?:stated|mentioned|provided|available|given)|"
                           r"what\s+(?:else\s+)?(?:is|are)\s+(?:needed|required))\b|गायब|कमी|अनुपलब्ध", re.I)),
    ("compare", re.compile(r"\b(?:compar\w*|contradict\w*|inconsisten\w*|discrepan\w*|conflict\w*|differ\w*|"
                           r"versus|vs\.?|consisten\w*)\b|तुलना|विरोधाभास|विसंगती", re.I)),
    ("versions", re.compile(r"\b(?:respondent|petitioner|plaintiff|defendant|applicant|complainant|accused|husband|wife)"
                            r"(?:'s|s'|s)?\s+(?:own\s+)?(?:version|position|stand|account|response|reply|statement|side|"
                            r"case|allegations?|denials?|words)\b|\b(?:each|both)\s+sides?\b|"
                            r"\bwritten\s+(?:response|reply|statement)\b|\bexact\s+(?:words?|response|reply|quot\w*)\b|"
                            r"\bwhat\s+(?:did|does|has|have)\s+(?:the\s+)?(?:respondent|petitioner|plaintiff|defendant|"
                            r"applicant|complainant|accused|husband|wife)\s+(?:say|said|state|stated|reply|replied|respond|"
                            r"responded|write|written|claim|claimed|allege|alleged|den(?:y|ied))\b", re.I)),
    ("summary", re.compile(r"\b(?:summar\w*|overview|brief\s+me)\b[^?.!\n]{0,40}\b(?:documents|files|papers|case|"
                           r"matter|record)\b", re.I)),
)


_EVERY = re.compile(r"\b(?:repeated|repeats?|repetitions?|every\s+(?:occurrence|mention|instance|time)|each\s+(?:occurrence|"
                    r"mention|instance)|all\s+(?:occurrences|mentions|instances)|as\s+(?:they\s+)?appear|including\s+"
                    r"duplicates|with\s+duplicates|do\s+not\s+(?:merge|deduplicate|combine))\b", re.I)


def wants_every_occurrence(message: str) -> bool:
    """The user wants repeated dates (or mentions) kept as separate rows, not merged."""
    return bool(_EVERY.search(guardrails.normalise(message)))


_COMPREHENSIVE = re.compile(r"\b(?:comprehensive|complete|full|detailed|thorough|overall|entire)\s+(?:case\s+)?"
                            r"(?:analysis|review|assessment|summary|overview)\b|\banaly[sz]e\s+(?:the\s+|this\s+|my\s+|all\s+)?"
                            r"(?:whole\s+|entire\s+|complete\s+)?(?:case|matter|file|case\s+file|documents)\b|"
                            r"\bcase\s+analysis\b", re.I)
_COMPARE_TABLE = re.compile(r"\b(?:compar\w*|contradict\w*|inconsisten\w*|discrepan\w*)\b[^?.!\n]{0,60}\btable\b|"
                            r"\btable\b[^?.!\n]{0,60}\b(?:compar\w*|contradict\w*|inconsisten\w*|discrepan\w*)", re.I)
_JUDGMENTS = re.compile(r"\b(?:judg(?:e)?ments?|precedents?|case[\s-]*laws?|rulings?|decided\s+cases|authorities|"
                        r"(?:supreme|high)\s+court\s+(?:cases|decisions|views?)|landmark\s+cases?)\b", re.I)


def wants_judgments(message: str) -> bool:
    """The user asks for judgments / precedents (searched separately: Supreme Court register, High Courts)."""
    return bool(_JUDGMENTS.search(guardrails.normalise(message)))


def collection_task(message: str) -> str | None:
    """Which whole-collection analysis a message asks for: timeline (dates), missing (information gaps), compare
    (repeats, differences, contradictions), versions (what each side says, a party's own words) or summary.
    A comprehensive analysis and a comparison TABLE win over the single topics they mention (a comparison table must
    not turn into a timeline because it mentions conflicting dates)."""
    t = guardrails.normalise(message)
    if _COMPREHENSIVE.search(t):
        return "summary"
    if _COMPARE_TABLE.search(t):
        return "compare"
    for name, rx in _TASKS:
        if rx.search(t):
            return name
    return None


_CASE_WIDE = re.compile(
    r"\b(?:compar\w*|contradict\w*|inconsisten\w*|conflict\w*|discrepan\w*|timeline|chronolog\w*|dates?|summar\w*|"
    r"overview|missing|gaps?|respondent'?s?|petitioner'?s?|plaintiff'?s?|defendant'?s?|applicant'?s?|opposite\s+party|"
    r"versions?|positions?|stand|allegations?|evidence|facts|parties|both\s+sides|each\s+side|"
    r"(?:all|every|each|both|three|four|five|these|the)\s+(?:(?:case|uploaded|my)\s+)?(?:documents|files|papers))\b"
    r"|सभी\s+दस्तावेज़|तुलना|विरोधाभास|सर्व\s+कागदपत्रे|तुलना\s+करा|विसंगती", re.I)


def case_wide(*texts: str) -> bool:
    """True when the question concerns the case file as a whole (compare, summarise, dates, both sides' versions,
    contradictions, missing information…), so every document must be represented, not just the best match."""
    return any(t and _CASE_WIDE.search(guardrails.normalise(t)) for t in texts)


_TITLE_STOP = {"the", "a", "an", "of", "and", "sample", "copy", "final", "draft", "scan", "scanned", "doc", "docx",
               "pdf", "file", "document", "new", "old", "v", "vs", "to", "for", "in", "on", "by",
               # party and role words name a side, not a document: "the petitioner's version" is not "the
               # Petitioner Affidavit"
               "petitioner", "respondent", "plaintiff", "defendant", "applicant", "appellant", "complainant",
               "accused", "husband", "wife", "client", "party", "parties", "opponent", "state"}


def named_documents(message: str, docs: list[dict]) -> list[dict]:
    """Documents the message names by a distinctive word of their title or file name ("the affidavit")."""
    words = set(re.findall(r"[a-z]{3,}", guardrails.normalise(message).lower()))
    out = []
    for d in docs:
        title = f"{d.get('title') or ''} {d.get('filename') or ''}".lower()
        keys = {w for w in re.findall(r"[a-z]{4,}", title) if w not in _TITLE_STOP}
        if keys & words:
            out.append(d)
    return out


OFF_TOPIC = {
    "en": ("I'm **NyaySutra**, your legal assistance AI. I specialise in Indian laws, legal rights, case research and "
           "legal procedures, so I can't help with general-purpose requests like this one (for example programming, "
           "maths problems or website development).\n\nI can help with the legal side of it instead, for example:\n"
           "- the law on cybercrime, data protection or software contracts and licences;\n"
           "- your rights, and how to file a police complaint or FIR;\n"
           "- a statute, a court judgment or one of your case documents."),
    "hi": ("मैं **न्यायसूत्र** हूँ, आपका कानूनी सहायता AI। मैं भारतीय कानून, कानूनी अधिकार, केस अनुसंधान और कानूनी प्रक्रियाओं में "
           "मदद करता हूँ, इसलिए इस तरह के सामान्य अनुरोध (जैसे प्रोग्रामिंग, गणित या वेबसाइट बनाना) में मदद नहीं कर सकता।\n\n"
           "मैं इसके कानूनी पहलू में मदद कर सकता हूँ — जैसे साइबर अपराध या डेटा संरक्षण का कानून, आपके अधिकार, "
           "FIR दर्ज करने की प्रक्रिया, या किसी अधिनियम, निर्णय अथवा आपके केस दस्तावेज़ पर प्रश्न।"),
    "mr": ("मी **न्यायसूत्र**, तुमचा कायदेशीर सहाय्यक AI आहे. मी भारतीय कायदे, कायदेशीर हक्क, केस संशोधन आणि कायदेशीर "
           "प्रक्रियांमध्ये मदत करतो, त्यामुळे अशा सामान्य विनंतीत (उदा. प्रोग्रामिंग, गणित किंवा वेबसाइट) मदत करू शकत नाही.\n\n"
           "मी याच्या कायदेशीर बाजूत मदत करू शकतो — उदा. सायबर गुन्हे किंवा डेटा संरक्षणाचा कायदा, तुमचे हक्क, FIR "
           "दाखल करण्याची प्रक्रिया, किंवा एखादा अधिनियम, निकाल अथवा तुमच्या केस दस्तऐवजावरील प्रश्न."),
}

CLARIFY_DEFAULT = ("Could you tell me a little more about what you need? For example, the law or section involved, "
                   "what happened, or which document you mean.")


def strip_parties(query: str, case: dict | None) -> str:
    """Remove the case's client and opposite-party names from a query before it leaves the server."""
    if not case:
        return query
    for field in ("client_name", "opposite_party"):
        for name in re.split(r"[,;/&]|\band\b", case.get(field) or ""):
            name = name.strip()
            if len(name) >= 3:
                query = re.sub(re.escape(name), " ", query, flags=re.I)
    return re.sub(r"\s+", " ", query).strip()
