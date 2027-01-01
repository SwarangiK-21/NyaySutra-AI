"""Parse statutory references in a question ("u/s 138 NI Act", "Order 39 Rule 1 CPC",
"Art. 21", "Section 13B HMA") into exact lookup keys used by the retriever."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .chunking import roman_to_int

# alias (lower-case, as typed by lawyers) -> substring of the act title in the library
ACT_ALIASES: dict[str, str] = {
    "bns": "Bharatiya Nyaya Sanhita", "bharatiya nyaya sanhita": "Bharatiya Nyaya Sanhita",
    "bnss": "Bharatiya Nagarik Suraksha Sanhita", "bharatiya nagarik suraksha sanhita": "Bharatiya Nagarik Suraksha Sanhita",
    "bsa": "Bharatiya Sakshya Adhiniyam", "bharatiya sakshya adhiniyam": "Bharatiya Sakshya Adhiniyam",
    "ipc": "Indian Penal Code", "indian penal code": "Indian Penal Code", "penal code": "Indian Penal Code",
    "crpc": "Code of Criminal Procedure", "cr.p.c": "Code of Criminal Procedure", "cr.p.c.": "Code of Criminal Procedure",
    "code of criminal procedure": "Code of Criminal Procedure",
    "cpc": "Code of Civil Procedure", "c.p.c": "Code of Civil Procedure", "code of civil procedure": "Code of Civil Procedure",
    "evidence act": "Evidence Act",
    "contract act": "Indian Contract Act", "ica": "Indian Contract Act", "indian contract act": "Indian Contract Act",
    "specific relief act": "Specific Relief Act", "sra": "Specific Relief Act",
    "limitation act": "Limitation Act",
    "ni act": "Negotiable Instruments Act", "n.i. act": "Negotiable Instruments Act", "n i act": "Negotiable Instruments Act",
    "negotiable instruments act": "Negotiable Instruments Act",
    "arbitration act": "Arbitration and Conciliation Act", "arbitration and conciliation act": "Arbitration and Conciliation Act",
    "tpa": "Transfer of Property Act", "transfer of property act": "Transfer of Property Act",
    "registration act": "Registration Act", "stamp act": "Indian Stamp Act", "indian stamp act": "Indian Stamp Act",
    "commercial courts act": "Commercial Courts Act", "consumer protection act": "Consumer Protection Act",
    "it act": "Information Technology Act", "information technology act": "Information Technology Act",
    "hma": "Hindu Marriage Act", "hindu marriage act": "Hindu Marriage Act",
    "special marriage act": "Special Marriage Act", "sma": "Special Marriage Act",
    "hindu succession act": "Hindu Succession Act", "hsa": "Hindu Succession Act",
    "hama": "Hindu Adoptions and Maintenance Act", "hindu adoptions and maintenance act": "Hindu Adoptions and Maintenance Act",
    "guardians and wards act": "Guardians and Wards Act", "gwa": "Guardians and Wards Act",
    "family courts act": "Family Courts Act",
    "dv act": "Domestic Violence", "pwdva": "Domestic Violence", "domestic violence act": "Domestic Violence",
    "dowry prohibition act": "Dowry Prohibition Act",
    "succession act": "Indian Succession Act", "indian succession act": "Indian Succession Act",
    "pocso": "Sexual Offences", "pocso act": "Sexual Offences",
    "land acquisition act": "Land Acquisition", "rfctlarr": "Land Acquisition", "larr act": "Land Acquisition",
    "mlrc": "Maharashtra Land Revenue Code", "land revenue code": "Maharashtra Land Revenue Code",
    "maharashtra rent control act": "Maharashtra Rent Control Act", "maharashtra rent act": "Maharashtra Rent Control Act",
    "mrc act": "Maharashtra Rent Control Act", "महाराष्ट्र भाडे नियंत्रण": "Maharashtra Rent Control Act",
    "महाराष्ट्र किराया नियंत्रण": "Maharashtra Rent Control Act",
    "mv act": "Motor Vehicles Act", "m.v. act": "Motor Vehicles Act", "motor vehicles act": "Motor Vehicles Act",
    "constitution": "Constitution of India",
    # Short forms of other acts in the library (their full titles are read from the library: see set_library_acts).
    "cgst": "Central Goods and Services Tax Act", "cgst act": "Central Goods and Services Tax Act",
    "gst act": "Central Goods and Services Tax Act",
    "igst": "Integrated Goods and Services Tax Act", "igst act": "Integrated Goods and Services Tax Act",
    "ibc": "Insolvency and Bankruptcy Code", "insolvency code": "Insolvency and Bankruptcy Code",
    "bankruptcy code": "Insolvency and Bankruptcy Code",
    "pmla": "Prevention of Money-Laundering Act", "money laundering act": "Prevention of Money-Laundering Act",
    "ndps": "Narcotic Drugs and Psychotropic Substances Act", "ndps act": "Narcotic Drugs and Psychotropic Substances Act",
    "uapa": "Unlawful Activities (Prevention) Act", "fema": "Foreign Exchange Management Act",
    "rera": "Real Estate (Regulation and Development) Act", "rera act": "Real Estate (Regulation and Development) Act",
    "sarfaesi": "Securitisation and Reconstruction of Financial Assets",
    "sarfaesi act": "Securitisation and Reconstruction of Financial Assets",
    "rti": "Right to Information Act", "rti act": "Right to Information Act",
    "rte act": "Right of Children to Free and Compulsory Education Act",
    "right to education act": "Right of Children to Free and Compulsory Education Act",
    "jj act": "Juvenile Justice", "pc act": "Prevention of Corruption Act", "corruption act": "Prevention of Corruption Act",
    "sc/st act": "Scheduled Tribes (Prevention of Atrocities) Act", "sc st act": "Scheduled Tribes (Prevention of Atrocities) Act",
    "atrocities act": "Scheduled Tribes (Prevention of Atrocities) Act",
    "prevention of atrocities act": "Scheduled Tribes (Prevention of Atrocities) Act",
    "posh act": "Sexual Harassment of Women at Workplace", "llp act": "Limited Liability Partnership Act",
    "mtp act": "Medical Termination of Pregnancy Act", "pcpndt": "Pre-natal Diagnostic Techniques",
    "pcpndt act": "Pre-natal Diagnostic Techniques", "dpdp act": "Digital Personal Data Protection Act",
    "sebi act": "Securities and Exchange Board of India Act", "rbi act": "Reserve Bank of India Act",
    "nia act": "National Investigation Agency Act", "ngt act": "National Green Tribunal Act",
    "senior citizens act": "Maintenance and Welfare of Parents and Senior Citizens Act",
    "benami act": "Prohibition of Benami Property Transactions Act", "child marriage act": "Prohibition of Child Marriage Act",
    "copyrights act": "Copyright Act", "trademarks act": "Trade Marks Act", "trademark act": "Trade Marks Act",
    "भारतीय न्याय संहिता": "Bharatiya Nyaya Sanhita", "भारतीय नागरिक सुरक्षा संहिता": "Bharatiya Nagarik Suraksha Sanhita",
    "भारतीय दंड संहिता": "Indian Penal Code", "भारतीय दण्ड संहिता": "Indian Penal Code",
    "दंड प्रक्रिया संहिता": "Code of Criminal Procedure", "दण्ड प्रक्रिया संहिता": "Code of Criminal Procedure",
    "घरेलू हिंसा अधिनियम": "Domestic Violence", "दहेज प्रतिषेध अधिनियम": "Dowry Prohibition Act",
    "हुंडा प्रतिबंधक कायदा": "Dowry Prohibition Act", "परक्राम्य लिखत अधिनियम": "Negotiable Instruments Act",
    "सूचना प्रौद्योगिकी अधिनियम": "Information Technology Act", "माहिती तंत्रज्ञान कायदा": "Information Technology Act",
    "rpwd act": "Rights of Persons with Disabilities Act", "essential commodities act": "Essential Commodities Act",
}

# Section numbers that Indian lawyers use on their own, with the act they mean by them ("a 138 case", "booked under
# 420"). Only numbers with one settled meaning belong here: 34 (IPC / Arbitration Act), 482 (CrPC / BNSS) and the like
# are left out on purpose. The act is an assumption, so the answer always says which act was taken.
COMMON_SECTIONS: dict[str, str] = {
    "S138": "Negotiable Instruments Act",
    **dict.fromkeys(("S302", "S304", "S304A", "S304B", "S306", "S307", "S323", "S324", "S325", "S326", "S354", "S363",
                     "S376", "S379", "S392", "S395", "S406", "S409", "S411", "S420", "S467", "S468", "S471", "S494",
                     "S497", "S498A", "S499", "S500", "S504", "S506", "S509"), "Indian Penal Code"),
    **dict.fromkeys(("S125", "S144", "S154", "S161", "S164", "S313", "S438", "S439"), "Code of Criminal Procedure"),
}
# Words showing that some law was named or meant, even one that ACT_ALIASES does not know ("section 138 of the CGST Act").
_OTHER_LAW = re.compile(
    r"\b(?:acts?|codes?|sanhita|adhiniyam|rules?|regulations?|ordinance|bill|[csi]?gst|income[\s-]?tax|customs|companies|"
    r"electricity|railways?)\b|अधिनियम|संहिता|नियम|जीएसटी|आयकर|सीमा\s*शुल्क|कंपनी", re.I)

# Laws that states have in their own version: "Maharashtra Stamp Act" is not the Indian Stamp Act.
_STATE_BEFORE = re.compile(
    r"\b(?:andhra(?:\s+pradesh)?|arunachal\s+pradesh|assam|bihar|bengal|bombay|calcutta|chhattisgarh|delhi|goa|gujarat|"
    r"haryana|himachal\s+pradesh|jammu\s+and\s+kashmir|jharkhand|karnataka|kerala|madhya\s+pradesh|madras|maharashtra|"
    r"manipur|meghalaya|mizoram|mysore|nagaland|odisha|orissa|punjab|rajasthan|sikkim|state|tamil\s*nadu|telangana|"
    r"tripura|uttar\s+pradesh|uttarakhand|u\.?p\.?|m\.?p\.?)\s+$", re.I)
_STATE_VERSIONS = {"stamp act", "forest act", "court fees act", "gst act", "partnership act", "electricity act"}


def _norm_act(name: str) -> str:
    return re.sub(r"[\s-]+", " ", re.sub(r"[.,’']", "", name.lower().replace("&", " and "))).strip()


def _act_pattern(names) -> re.Pattern:
    """Longest name first; hyphen or space, "&" or "and", and a comma after a word all read the same."""
    def one(name: str) -> str:
        words = [r"(?:and|&)" if w in ("and", "&") else re.escape(w) for w in re.split(r"[\s-]+", name)]
        return r",?[\s-]+".join(words)
    return re.compile(r"(?<![a-z])(" + "|".join(one(n) for n in sorted(names, key=len, reverse=True)) + r")(?![a-z])", re.I)


_BASE_ALIASES = {_norm_act(a): act for a, act in ACT_ALIASES.items()}
_acts: tuple[dict[str, str], re.Pattern] = (_BASE_ALIASES, _act_pattern(ACT_ALIASES))   # replaced as one value


def _title_names(title: str) -> tuple[str, list[str]]:
    """("Arms Act, 1959", ["arms act"]): the title as it is shown, and the names people use for it, fullest first."""
    shown = re.sub(r"^the\s+", "", re.sub(r"\s+", " ", title).strip(" ."), flags=re.I)
    full = re.sub(r",?\s*(?:18|19|20)\d{2}$", "", shown).strip(" ,.").lower()
    names = [full, re.sub(r"\s+", " ", re.sub(r"\([^)]*\)", " ", full)).strip()]
    names += [n.removeprefix("indian ") for n in names if n.startswith("indian ")]
    names += [f"{m.group(1)} code" for n in names if (m := re.fullmatch(r"code on (.+)", n))]
    return shown, [n for n in dict.fromkeys(names) if len(n.split()) > 1]


def set_library_acts(titles: list[str]) -> None:
    """Recognise every act in the library by its own title, as well as the usual short forms in ACT_ALIASES.
    Called when the library is loaded or rebuilt. A shortened name that fits two acts is not used for either."""
    known, claims, fulls = set(ACT_ALIASES.values()), {}, {}
    for title in dict.fromkeys(titles):
        shown, names = _title_names(title)
        act = max((k for k in known if k in title), key=len, default=shown)   # one name per act throughout the app
        for i, n in enumerate(names):
            claims.setdefault(n, set()).add(act)
            if i == 0:
                fulls[n] = act
    extra = {n: fulls.get(n) or next(iter(a)) for n, a in claims.items() if n in fulls or len(a) == 1}
    extra.pop("criminal procedure act", None)   # the 2022 Identification Act without its brackets: means the CrPC
    names = {**extra, **ACT_ALIASES}
    global _acts
    _acts = ({_norm_act(n): act for n, act in names.items()}, _act_pattern(names))


def find_acts(text: str) -> list[tuple[int, int, str]]:
    """(start, end, act) for every act named in the text."""
    table, pattern = _acts
    out = []
    for m in pattern.finditer(text):
        name = _norm_act(m.group(1))
        if name in _STATE_VERSIONS and _STATE_BEFORE.search(text[max(0, m.start() - 25):m.start()]):
            continue
        if act := table.get(name):
            out.append((m.start(), m.end(), act))
    return out


_REF = re.compile(
    # Hindi/Marathi: धारा / कलम = section, अनुच्छेद = article (\b does not work before Devanagari, hence the lookahead).
    r"(?:\b|(?=धारा|कलम|अनुच्छेद))(?:(?P<order>order)\s+(?P<ord>[ivxlc]+|\d{1,2})\s*,?\s*(?:rule|r\.?)\s*(?P<rule>\d{1,3}[a-z]?)"
    r"|(?P<kind>sections?|secs?\.?|ss?\.|u/s\.?|under\s+section|articles?|arts?\.|धारा|कलम|अनुच्छेद)\s*"
    r"(?P<num>\d{1,3}(?:-?[a-z]{1,3})?)(?![a-z])"
    r"(?P<more>(?:\s*(?:\(\s*\w{1,4}\s*\))+)?(?:\s*(?:,|and|&|/|to)\s*\d{1,3}(?:-?[a-z]{1,3})?(?:\s*\(\s*\w{1,4}\s*\))*)*))",
    re.I,
)


@dataclass(frozen=True)
class Ref:
    key: str          # S138, A21, O39R1
    act: str | None   # title substring, if the act was named


def mentioned_acts(text: str) -> list[str]:
    return list(dict.fromkeys(act for _, _, act in find_acts(text)))


def act_name(name: str) -> str:
    """The name the app uses for an act given in any form ("NI Act", "The Arms Act, 1959", "Domestic Violence"). A name
    it does not know comes back unchanged, so it can only match an act with that title, never another one."""
    name = (name or "").strip()
    return name if name in _acts[0].values() else (mentioned_acts(name)[:1] or [name])[0]


def assumed_refs(text: str, settled: frozenset[str] | set[str] = frozenset()) -> list[Ref]:
    """Provisions cited by a well-known number alone ("section 420"), with the act lawyers mean by it. Nothing is
    assumed when the text names any law, or for a key in `settled` (its act is already known from elsewhere)."""
    if mentioned_acts(text) or _OTHER_LAW.search(text):
        return []
    return [Ref(r.key, COMMON_SECTIONS[r.key]) for r in parse_refs(text)
            if not r.act and r.key in COMMON_SECTIONS and r.key not in settled]


def _nearest_act(text: str, start: int, end: int, after_window: int = 70) -> str | None:
    """Act named closest to a reference: "Section 73 of the Contract Act" (after) or
    "Contract Act ss. 73, 74" (before). Separators like ';' end the search window."""
    # A long title may run past the window ("… of the Securitisation and Reconstruction of … Act"): 30 of its characters
    # inside are enough.
    left = max([text.rfind(c, 0, start) for c in ";\n?!"]) + 1
    right = min([i for c in ";\n?!" if (i := text.find(c, end)) >= 0], default=len(text))
    cand = []
    for s, e, act in find_acts(text[max(left, start - 400):min(right, end + after_window + 200)]):
        s, e = s + max(left, start - 400), e + max(left, start - 400)
        if e <= start and start - e + min(e - s, 30) <= 60:
            cand.append((start - e, act))
        elif s >= end and s - end + min(e - s, 30) <= after_window:
            if re.fullmatch(r"\s*,?\s*(?:of|under)\s+(?:the\s+)?", text[end:s], re.I):
                return act   # "section 447 of the Companies Act" settles it, whatever act was named just before
            cand.append((s - end, act))
    return min(cand)[1] if cand else None


def parse_refs(text: str, after_window: int = 70) -> list[Ref]:
    """Provision references with the nearest act mentioned after them (or anywhere). A wider `after_window` reads
    statutory lists ("section 64, section 65, … or section 71 of the Bharatiya Nyaya Sanhita")."""
    return list(dict.fromkeys(r for m in _REF.finditer(text) for r in _refs_at(text, m, after_window)))


def _refs_at(text: str, m: re.Match, after_window: int = 70) -> list[Ref]:
    near = _nearest_act(text, m.start(), m.end(), after_window)
    is_article = bool(m.group("kind")) and m.group("kind").lower().startswith(("art", "अनुच्छेद"))
    if near:
        act = near
    elif is_article:
        act = "Constitution of India"   # a bare "Article N" means the Constitution
    else:
        act = (mentioned_acts(text)[:1] or [None])[0]
    if m.group("order"):
        o = m.group("ord")
        o_num = int(o) if o.isdigit() else roman_to_int(o)
        return [Ref(f"O{o_num}R{m.group('rule').upper()}", act)]
    prefix = "A" if is_article else "S"
    nums = [m.group("num")] + re.findall(r"(?:,|and|&|/|to)\s*(\d{1,3}(?:-?[a-z]{1,3})?)", m.group("more") or "", re.I)
    return [Ref(f"{prefix}{n.replace('-', '').upper()}", act) for n in nums[:6]]   # 65-B is 65B


_ACT_AFTER = re.compile(r"\s*,?\s*(?:(?:of|under)\s+)?(?:the\s+)?", re.I)
_ACT_BEFORE = re.compile(r"(?:,?\s*(?:18|19|20)\d{2})?[\s|(]{1,4}")


def attached_refs(text: str) -> set[Ref]:
    """The references whose act is written right at the number: "section 420 of the IPC", "IPC s. 420". For any other
    reference the act that parse_refs gives is only the nearest one named."""
    named = find_acts(text)
    return {r for m in _REF.finditer(text) for r in _refs_at(text, m)
            if any(act == r.act and (s >= m.end() and _ACT_AFTER.fullmatch(text, m.end(), s)
                                     or e <= m.start() and _ACT_BEFORE.fullmatch(text, e, m.start())) for s, e, act in named)}


# Short forms without the word "section": "420 IPC", "IPC 498A", "318(4) BNS", "302/34 IPC", "138 NI Act".
_SUB = r"(?:\s*\(\s*\w{1,4}\s*\))*"
_NUM = rf"[1-9][0-9]{{0,2}}(?:-?[a-z]{{1,3}})?(?![a-z0-9]){_SUB}"
_SHORT = re.compile(rf"(?<![\w.(])(?<![0-9]-){_NUM}(?:\s*(?:,|/|&|\band\b|\br/?w\b|\bread\s+with\b)\s*{_NUM})*", re.I)
# The number is something else: "Rule 1 CPC", "Chapter 20 CrPC", "first 10 BNS sections", "FIR 123".
_NOT_A_SECTION_BEFORE = re.compile(
    r"\b(?:order|o|rules?|rr?|articles?|arts?|chapters?|ch|parts?|schedules?|sch|forms?|clauses?|cl|items?|entry|entries|"
    r"pages?|pp?|para(?:graph)?s?|no|nos|number|fir|case|top|first|last|next|other|any|all|these|those|rs|inr|age|aged|"
    r"act|dated?|jan\w*|feb\w*|mar(?:ch)?|apr\w*|may|june?|july?|aug\w*|sep\w*|oct\w*|nov\w*|dec\w*)\W*$|₹\s*$", re.I)
# "10 IPC sections", "IPC 3 years", "Indian Penal Code 45 of 1860".
_NOT_A_SECTION_AFTER = re.compile(
    r"\s*(?:-\s*)?(?:(?:sections|offen[cs]es|provisions|cases|charges|changes|differences|chapters|acts|laws|years?|"
    r"yrs?|months?|days?|weeks?|hours?|lakhs?|crores?|rupees|percent|points|examples|people|persons|marks)\b|%|(?:of\s+)?(?:18|19|20)[0-9]{2}\b|"
    r"साल|वर्ष|वर्षे|महीने|महिने|दिन|दिवस|धाराएं|धाराएँ|कलमे|[./:][0-9])", re.I)

_JOINS = re.compile(r"\s*,?\s*(?:(?:of|under)\s+(?:the\s+)?)?", re.I)   # between the number and the act after it


def short_refs(text: str) -> list[Ref]:
    """Sections given as a number right beside the act's name. For questions only: in the text of a judgment or an act
    a number beside a name is too often something else, so parse_refs does not read them."""
    named_at, spans = find_acts(text), [m.span() for m in _REF.finditer(text)]
    # An act that already belongs to "section 420 IPC" is not the act of the number after it ("… 318 BNS").
    used = {s for s, _, _ in named_at for _, e in spans if e <= s and _JOINS.fullmatch(text, e, s)}
    out: list[Ref] = []
    for m in _SHORT.finditer(text):
        if any(s < m.end() and m.start() < e for s, e in spans) or _NOT_A_SECTION_BEFORE.search(text[max(0, m.start() - 25):m.start()]):
            continue
        before = next(((s, a) for s, e, a in named_at if s not in used and e <= m.start()
                       and re.fullmatch(r"[\s,:.-]{1,3}", text[e:m.start()])), None)
        after = next(((s, e, a) for s, e, a in named_at if s >= m.end()
                      and _JOINS.fullmatch(text, m.end(), s)), None)
        if before and not _NOT_A_SECTION_AFTER.match(text[m.end():]):
            start, act = before
        elif after and not _NOT_A_SECTION_AFTER.match(text[after[1]:]):
            start, _, act = after
        else:
            continue
        if act == "Constitution of India":   # it has articles
            continue
        used.add(start)
        nums = re.findall(r"[1-9][0-9]{0,2}(?:-?[a-z]{1,3})?(?![a-z0-9])", re.sub(r"\([^)]*\)", " ", m.group(0)), re.I)
        out += [Ref(f"S{n.replace('-', '').upper()}", act) for n in nums[:6]]
    return list(dict.fromkeys(out))


def question_refs(text: str) -> list[Ref]:
    """Provisions in something a person typed: written out ("section 420 IPC") or short ("420 IPC")."""
    return list(dict.fromkeys(parse_refs(text) + short_refs(text)))
