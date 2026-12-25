"""Step-by-step research (the ReAct pattern: reason, act, observe) for complex questions.

The normal route searches once and answers. A question that compares laws, applies several provisions to facts or asks
several things at once often needs a second look: a definition the first search missed, the new-code section behind an
old one, a judgment on the point. Here the model sees what has been found so far, picks the next look-ups, sees their
results, and repeats until the evidence is enough or a limit is reached. It then says which passages matter.

This module only GATHERS sources. The answer is written by the usual prompt from numbered sources and goes through
every usual check (citations, quotes, case record), so nothing the model "thinks" here can reach the user as law.

Safety:
* the actions are a fixed list of read-only look-ups; arguments are validated; nothing is written, sent or fetched
  from the web;
* the case, the search scope and the state come from the server, never from the model: it cannot name another case;
* passages shown to the model are delimited and flagged like every other source (guardrails.wrap_source);
* steps, actions and time are capped, and any failure falls back to what the normal search had found.
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from typing import Iterator, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

from . import citations, codeconv, config, guardrails, llm, offences, progress, prompts, retrieval, tools

log = logging.getLogger(__name__)

ACTIONS_PER_STEP = 4
EVIDENCE_MAX = 30          # passages collected in one question
SHOW_CHARS = 700           # of each passage, shown to the model while it decides
KEEP_MAX = 12              # passages handed to the answer
KEEP_CHARS = 30000
_NO_DRAFTS = frozenset({"draft"})
_ACTS_ONLY = frozenset({"draft", "judgment"})
_JUDGMENTS_ONLY = frozenset({"draft", "bare_act"})


# ── Which questions ──────────────────────────────────────────────────────────
_COMPARE = re.compile(
    r"\b(?:compare|comparison|differences?\s+between|distinguish|as\s+against|contrast|interplay|overlap|"
    r"relationship\s+between|both\s+under|simultaneously|in\s+addition\s+to)\b|अंतर|तुलना|फरक", re.I)
_APPLY = re.compile(
    r"\b(?:my\s+client|the\s+(?:accused|complainant|tenant|landlord|husband|wife|employer|employee|buyer|seller)|remed(?:y|ies)|"
    r"defen[cs]es?|strategy|liabilit(?:y|ies)|step[\s-]by[\s-]step|what\s+(?:are\s+(?:the|my|his|her|their)\s+)?options|"
    r"which\s+(?:sections|provisions|offences|laws|acts)|advise|chances|maintainable)\b|उपाय|बचाव|पर्याय|कौन[\s-]?सी\s+धारा|कोणत्या\s+कलम",
    re.I)
# "What offence is it, what is the time limit, and which court will try it?" is three questions with one question mark.
_ASKS = re.compile(r"(?:^|[.?!;,:]|\band\b)\s*(?:and\s+|but\s+)?(?:in\s+|under\s+|by\s+|within\s+)?"
                   r"(?:what|which|who|whom|when|where|how|can|is|are|does|do|will|should|may|must)\b", re.I)


def asks_several(message: str) -> bool:
    return message.count("?") >= 2 or len(_ASKS.findall(message)) >= 2


def is_complex(message: str) -> bool:
    """Decided by code, so a simple question never pays for extra steps: a comparison, or at least two other signs of
    a complex question (facts to apply law to, several provisions or Acts, several questions, a long description)."""
    words = len(message.split())
    if words < 6:
        return False
    if _COMPARE.search(message):
        return True
    refs = citations.question_refs(message)
    acts = {r.act for r in refs if r.act} | set(citations.mentioned_acts(message))
    signs = [bool(_APPLY.search(message)), len({r.key for r in refs}) >= 2, len(acts) >= 2,
             asks_several(message), words >= 30, words >= 60]
    return sum(signs) >= 2


# ── What the model may ask for ───────────────────────────────────────────────
class Action(BaseModel):
    tool: Literal["search_acts", "get_section", "search_judgments", "search_case", "bail_and_court", "convert_section",
                  "limitation"]
    input: str = Field(min_length=2, max_length=300)

    @field_validator("input", mode="before")
    @classmethod
    def _text(cls, v):
        return guardrails.normalise(str(v or "")).strip()[:300]


@dataclass
class Move:
    actions: list[Action]
    finish: bool
    keep: list[int]
    missing: list[str]


def _numbers(v) -> list[int]:
    out = []
    for x in v if isinstance(v, list) else []:
        if m := re.fullmatch(r"\s*\[?E?(\d{1,3})\]?\s*", str(x), re.I):
            out.append(int(m.group(1)))
    return list(dict.fromkeys(out))


def parse_move(raw: dict, allowed: set[str]) -> Move:
    """The model's reply, reduced to allow-listed actions with valid arguments. Anything else is dropped."""
    raw = raw if isinstance(raw, dict) else {}
    actions = []
    items = raw.get("actions")
    for item in items if isinstance(items, list) else []:
        try:
            a = Action(**{k: item.get(k) for k in ("tool", "input")})
        except (ValidationError, AttributeError):
            continue
        if a.tool in allowed:
            actions.append(a)
    missing = [guardrails.normalise(str(x)).strip()[:160] for x in raw["missing"] if str(x).strip()][:4] \
        if isinstance(raw.get("missing"), list) else []
    return Move(actions[:ACTIONS_PER_STEP], raw.get("finish") is True or not actions, _numbers(raw.get("keep")), missing)


# ── The look-ups ─────────────────────────────────────────────────────────────
@dataclass
class Scope:
    """Fixed by the server for the whole question."""
    message: str
    scope: str
    case_id: str | None
    jurisdiction: str = ""


@dataclass
class Found:
    hits: list[retrieval.Hit] = field(default_factory=list)
    note: str = ""              # a fact worked out by code (converter, calculator), told to the answer as well
    message: str = ""           # what the model sees when there is nothing to show
    strong: bool = False        # an exact provision or a confident match, not just the nearest passage


def _search(q: str, s: Scope, scope: str, exclude: frozenset[str], k: int = 4) -> Found:
    case_id = s.case_id if scope == "case" else None
    hits, diag = retrieval.search(q, scope=scope, case_id=case_id, k=k, exclude=exclude,
                                  jurisdiction=s.jurisdiction or None)
    conf = diag.get("confidence")
    if conf is not None and conf < config.RELEVANCE_FLOOR and not diag.get("exact_hits"):
        return Found(message="Nothing relevant found.")
    return Found(hits, strong=bool(hits) and (conf is not None or bool(diag.get("exact_hits"))),
                 message="" if hits else "Nothing found.")


def _section(q: str, s: Scope) -> Found:
    refs = [r for r in citations.question_refs(q) if r.act][:3]
    if not refs:
        return Found(message='Name the section and its Act, e.g. "Section 34 of the Indian Penal Code".')
    ids = retrieval.exact(refs, "library", None, None, jurisdiction=s.jurisdiction or None)
    hits = [h for h in retrieval.load_hits(ids) if h.collection == "bare_act"]
    hits = retrieval.complete_sections(retrieval._merge_parts(hits), top=3, max_chars=5000)[:3]
    for h in hits:
        h.exact = True
    return Found(hits, strong=bool(hits), message="" if hits else "This provision is not in the library.")


def _schedule(q: str, s: Scope) -> Found:
    hits = offences.sources_for(f"Is {q} bailable?", "", [])
    return Found(hits, strong=bool(hits), message="" if hits else "No First Schedule entry found.")


def _convert(q: str, s: Scope) -> Found:
    try:
        r = codeconv.convert(q, resolve=False)
    except codeconv.QueryError as exc:
        return Found(message=str(exc))
    if not r["found"]:
        return Found(message="The section is not in the official comparison tables.")
    lines, refs = [], []
    for row in r["results"][:4]:
        # Written out in full: the citation check reads "Section 86 of the Bharatiya Nyaya Sanhita", not "86 BNS".
        old, new = (", ".join(f"Section {x['ref']} of the {codeconv.CODES[x['code']]['act']}" for x in row[k])
                    for k in ("from", "to"))
        lines.append(f"{old} -> {new}" if new else f"{old}: no counterpart ({row['status']})")
        refs += [citations.Ref(f"S{codeconv.section_of(x['ref'])}", codeconv.CODES[x["code"]]["act"]) for x in row["to"]]
    hits = retrieval.load_hits(retrieval.exact(list(dict.fromkeys(refs))[:3], "library", None, None)) if refs else []
    hits = retrieval._merge_parts(hits)[:3]
    return Found(hits, note="Official comparison table (old and new criminal codes): " + "; ".join(lines) + ".",
                 strong=True)


_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()


def _date_given(iso: re.Match, message: str) -> bool:
    """The user really gave this date: its year, day and month all appear in the question. A date is never guessed."""
    y, m, d = (int(x) for x in iso.groups())
    nums = {int(n) for n in re.findall(r"\d+", message)}
    return y in nums and d in nums and 1 <= m <= 12 and (m in nums or _MONTHS[m - 1] in message.lower())


def _limitation(q: str, s: Scope) -> Found:
    key = next((k for k in tools.LIMITATION if re.search(rf"\b{k}\b", q)), None)
    if not key:
        return Found(message="Use one of the listed limitation keys.")
    p = tools.LIMITATION[key]
    note = f"Limitation calculator: {p.label}: {tools.describe(p.delta)} from: {p.starts} (basis: {p.basis})."
    if (m := _DATE.search(q)) and _date_given(m, s.message):
        try:
            r = tools.limitation(key, m.group(0))
            note += f" From {r['start_date']} the last day is {r['deadline']} ({r['status']}). {r['caveat']}"
        except ValueError:
            pass
    return Found(note=note, strong=True)


_RUN = {
    "search_acts": lambda q, s: _search(q, s, "library", _ACTS_ONLY),
    "search_judgments": lambda q, s: _search(q, s, "library", _JUDGMENTS_ONLY),
    "search_case": lambda q, s: _search(q, s, "case", _NO_DRAFTS),
    "get_section": _section,
    "bail_and_court": _schedule,
    "convert_section": _convert,
    "limitation": _limitation,
}


def allowed_tools(s: Scope) -> set[str]:
    if s.scope == "case":                       # "case documents only": the law library stays out
        return {"search_case"} if s.case_id else set()
    out = set(_RUN) - {"search_case"}
    return out | {"search_case"} if s.scope == "all" and s.case_id else out


# ── The loop ─────────────────────────────────────────────────────────────────
@dataclass
class Result:
    hits: list[retrieval.Hit]
    notes: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    steps: int = 0
    lookups: list[str] = field(default_factory=list)   # tool names only, for the trace
    stopped: str = ""           # finished | limit | time | model
    strong: bool = False        # a step found something reliable
    schedule: bool = False      # First Schedule entries are among the sources


def key(h: retrieval.Hit) -> tuple:
    """One provision, passage or schedule entry, however it was found."""
    if h.label == "First Schedule":
        return ("schedule", h.doc_id, h.page_start)
    return (h.doc_id, h.section or h.chunk_id) if h.collection == "bare_act" else (h.doc_id, h.chunk_id)


def _show(n: int, h: retrieval.Hit) -> str:
    text = h.text if len(h.text) <= SHOW_CHARS else h.text[:SHOW_CHARS] + " …"
    return guardrails.wrap_source(n, h.collection, h.header, text)


def _final(evidence: list[retrieval.Hit], n_base: int, keep: list[int], judged: int) -> list[retrieval.Hit]:
    """The passages for the answer: the ones the model chose, those added after it chose (beyond the `judged` ones it
    saw), and always the provisions the user cited. Without a choice, the best of the first search and then everything
    the steps added."""
    chosen = [evidence[n - 1] for n in keep if 1 <= n <= len(evidence)]
    if chosen:
        cited = [h for h in evidence[:n_base] if h.exact and h.collection == "bare_act"]
        order = chosen + evidence[judged:] + cited
    else:
        order = evidence[:5] + evidence[n_base:] + evidence[5:n_base]
    out, used, seen = [], 0, set()
    for h in order:
        if id(h) in seen or len(out) >= KEEP_MAX or (out and used + len(h.text) > KEEP_CHARS):
            continue
        seen.add(id(h))
        out.append(h)
        used += len(h.text)
    return out


def gather(s: Scope, hits: list[retrieval.Hit], lang: str = "en") -> Iterator[dict]:
    """Yields status events and returns a Result (use with `yield from`). Never raises: on any problem the passages of
    the first search are kept."""
    evidence, n_base = list(hits), len(hits)
    res = Result(list(hits))
    have = {key(h) for h in evidence}
    tools_ok, done, log_lines = allowed_tools(s), set(), []
    if not tools_ok:
        return res
    deadline = time.monotonic() + config.REACT_MAX_SECONDS
    keep: list[int] = []
    judged = 0                  # how many passages the model had seen when it last chose
    res.stopped = "limit"
    for step in range(1, config.REACT_MAX_STEPS + 1):
        if time.monotonic() > deadline:
            res.stopped = "time"
            break
        yield progress.status("research_step", lang, n=step)
        info: dict = {}
        raw = llm.chat_json([{"role": "user", "content": prompts.REACT_STEP.format(
            tools="\n".join(f"- {t}: {prompts.REACT_TOOLS[t]}" for t in prompts.REACT_TOOLS if t in tools_ok),
            keys=", ".join(tools.LIMITATION), left=config.REACT_MAX_STEPS - step, per_step=ACTIONS_PER_STEP,
            evidence="\n\n".join(_show(i, h) for i, h in enumerate(evidence, 1)) or "(nothing yet)",
            log="\n".join(log_lines) or "(no look-ups yet)", question=guardrails.neutralise(s.message))}],
            model=config.FAST_LLM_MODEL, default={}, info=info)
        if not raw:
            res.stopped = "model"
            break
        res.steps = step
        move = parse_move(raw, tools_ok)
        if move.keep:
            keep, judged = move.keep, len(evidence)
        res.missing = move.missing
        todo = [a for a in move.actions if (a.tool, a.input.lower()) not in done]
        if not todo:
            res.stopped = "finished"
            break
        for a in todo:
            if time.monotonic() > deadline:
                break
            done.add((a.tool, a.input.lower()))
            res.lookups.append(a.tool)
            try:
                f = _RUN[a.tool](a.input, s)
            except Exception:   # one failed look-up must not end the research
                log.exception("Research look-up %s failed", a.tool)
                f = Found(message="This look-up failed.")
            new = []
            for h in f.hits:
                if key(h) in have or len(evidence) >= EVIDENCE_MAX:
                    continue
                have.add(key(h))
                evidence.append(h)
                new.append(len(evidence))
                res.schedule |= h.label == "First Schedule"
            res.strong |= f.strong and bool(new or f.note)
            if f.note and f.note not in res.notes:
                res.notes.append(f.note)
            seen = f"added {', '.join(f'[{n}]' for n in new)}" if new else f.message or (
                "" if f.note else "nothing new (already in the evidence)")
            log_lines.append(f"{step}. {a.tool}({guardrails.neutralise(a.input)}): "
                             + " ".join(x for x in (f.note, seen) if x))
        if move.finish:         # "with these look-ups the evidence is complete": no further model call
            res.stopped = "finished"
            break
    res.hits = _final(evidence, n_base, keep, judged)
    res.schedule = any(h.label == "First Schedule" for h in res.hits)
    return res


def note(res: Result) -> str:
    """What the steps established by code, and what was looked for in vain, for the answer and its audit."""
    parts = list(res.notes)
    if res.missing:
        parts.append("Looked for but not found in the library: " + "; ".join(res.missing) + ".")
    return ("RESEARCH NOTE (look-ups made by the app; figures and section numbers from the comparison table or the "
            "calculator may be repeated): " + " ".join(parts)) if parts else ""
