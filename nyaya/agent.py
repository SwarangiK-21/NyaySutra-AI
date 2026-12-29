"""The agentic RAG loop.

    plan ─┬─ research ─────► retrieve → rerank ─┬─ strong ─► [complex question: look-ups step by step, react.py]
          │                                     │            → generate (stream) → verify
          │                                     └─ weak ──► rewrite → retrieve ─┬─ strong ─► …
          │                                                                     └─ weak ──► abstain
          ├─ drafting ─────► template lookup + law retrieval → generate draft (stream)
          ├─ analyze_document ► whole document (or map-reduce if huge) → stream analysis
          ├─ calculation ──► deterministic limitation tool (no LLM arithmetic)
          ├─ time ─────────► clock (server clock cross-checked against network time; no LLM)
          ├─ news ─────────► LiveLaw feed (dated) + live web search → answer with publication dates
          ├─ out_of_scope ─► fixed redirect to legal help (coding, maths, …); a legal angle overrides it
          ├─ clarify ──────► one short question back
          └─ chitchat ─────► short reply

Research falls back to a live web search (official and legal sources ranked first) when the local library has no
reliable passage, and adds web sources when the planner says the question is about a specific real event, case or
person the statute library cannot contain (e.g. the 26/11 attacks and the Kasab trial). Only the redacted search query
is sent to the web — never case documents — and "case documents only" scope never searches the web.

Each step yields events that the server streams to the browser (Server-Sent Events),
so the advocate sees progress immediately and tokens as they are generated.

Guardrails (guardrails.py) wrap every step: the request is normalised and screened before the model sees it, the
planner may only choose an allow-listed tool with validated arguments, sources are delimited and injection-flagged,
and the answer's citations and output are checked deterministically. Which case, documents and chat may be used
was decided by the server before run() is called; nothing the model writes can change that.
"""
from __future__ import annotations

import contextvars
import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Iterator

from . import (caserecord, judgmentcheck, lawcheck, validator)
from . import (authz, cases, citations, clock, config, contents, datefind, db, docfacts, guardrails, ingest, integrations, intents,
               judgments, llm, offences, progress, prompts, react, retrieval, shortanswer, tools, websearch)

log = logging.getLogger(__name__)
_contents_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="nyaya-contents")
LIBRARY_EXCEPT_JUDGMENTS = retrieval.LIBRARY - {"judgment"}   # excluded when only judgments are searched
_JUDGMENT_WORDS = re.compile(r"\b(?:find|search|give|list|show|relevant|landmark|recent|leading|(?:the\s+)?(?:hon'?ble\s+)?"
                             r"(?:supreme|bombay|delhi|madras|calcutta|kerala|karnataka|gujarat|allahabad|high)\s+(?:high\s+)?courts?|"
                             r"judgments?|precedents?|case[\s-]*laws?|rulings?|decisions?|authorities|citations?|"
                             r"paragraphs?|para(?:graph)?\s+numbers?|with|and|on|to\s+this\s+case|in\s+this\s+case|for\s+"
                             r"this\s+case)\b", re.I)

# Standard abbreviations shown with each statute, so an answer never calls the BNSS "BNS".
ABBREVIATIONS = (("Bharatiya Nagarik Suraksha Sanhita", "BNSS"), ("Bharatiya Nyaya Sanhita", "BNS"),
                 ("Bharatiya Sakshya Adhiniyam", "BSA"), ("Indian Penal Code", "IPC"), ("Code of Civil Procedure", "CPC"),
                 ("Code of Criminal Procedure", "CrPC"), ("Indian Evidence Act", "Evidence Act"),
                 ("Negotiable Instruments Act", "NI Act"), ("Information Technology Act", "IT Act"),
                 ("Hindu Marriage Act", "HMA"), ("Unlawful Activities (Prevention) Act", "UAPA"))
KIND = {"case": "CASE FILE", "bare_act": "BARE ACT", "judgment": "JUDGMENT", "draft": "TEMPLATE", "web": "WEB",
        "news": "NEWS"}


# ── Chat persistence ─────────────────────────────────────────────────────────
def ensure_chat(chat_id: str | None, case_id: str | None, first_message: str) -> str:
    """The caller's own chat (a chat id belonging to someone else starts a new chat instead)."""
    ident = db.current()
    if chat_id:
        row = db.conn().execute("SELECT id FROM chats WHERE id=? AND COALESCE(user_id, '') = ? AND COALESCE(case_id, '') = ?",
                                (chat_id, ident.user_id or "", case_id or "")).fetchone()
        if row:
            return chat_id
    cid = db.new_id("chat_")
    title = re.sub(r"\s+", " ", first_message).strip()[:70] or "New research"
    with db.tx() as c:
        c.execute("INSERT INTO chats(id, case_id, title, created_at, updated_at, user_id, org_id) VALUES(?,?,?,?,?,?,?)",
                  (cid, case_id, title, db.now(), db.now(), ident.user_id, ident.org_id))
    return cid


def save_message(chat_id: str, role: str, content: str, sources: list | None = None, meta: dict | None = None) -> int:
    with db.tx() as c:
        mid = c.execute("INSERT INTO messages(chat_id, role, content, sources, meta, created_at) VALUES(?,?,?,?,?,?) "
                        "RETURNING id", (chat_id, role, content, json.dumps(sources or []), json.dumps(meta or {}),
                                         db.now())).fetchone()[0]
        c.execute("UPDATE chats SET updated_at=? WHERE id=?", (db.now(), chat_id))
        return mid


def history(chat_id: str, limit: int = 8) -> list[dict]:
    rows = db.conn().execute("SELECT role, content FROM messages WHERE chat_id=? ORDER BY id DESC LIMIT ?",
                             (chat_id, limit)).fetchall()
    return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]


# ── Helpers ──────────────────────────────────────────────────────────────────
def _case_docs(case_id: str | None) -> list[dict]:
    if not case_id:
        return []
    return [dict(r) for r in db.conn().execute(
        "SELECT id, title, doc_type, COALESCE(meta->>'original_filename', filename) AS filename, pages, n_chunks FROM documents "
        "WHERE case_id=? AND status='ready' ORDER BY created_at", (case_id,))]


def _kind(h: retrieval.Hit) -> str:
    """Source type as the model sees it; statutes say whose law they are (central, or one state's)."""
    if h.collection == "bare_act" and h.jurisdiction:
        abbr = next((a for name, a in ABBREVIATIONS if name in h.title), None)   # the model copies the right one
        return ("BARE ACT — CENTRAL LAW" if h.jurisdiction == "Central" else f"BARE ACT — STATE LAW: {h.jurisdiction.upper()}") \
            + (f" (abbreviation: {abbr})" if abbr else "")
    if h.collection in ("web", "news"):
        return f"{KIND[h.collection]} — {h.extra.get('domain', '')} ({h.extra.get('reliability', '')})"
    if h.collection == "judgment" and h.doc_type == judgments.CATALOGUE_TYPE:
        return "JUDGMENT SUMMARY — SUPREME COURT OF INDIA (official headnote, abridged; full text not loaded)"
    return KIND.get(h.collection, h.collection)


def _inventory(case_id: str | None) -> list[dict]:
    """The case's documents from the database (all statuses), or [] without a case."""
    return ingest.case_inventory(case_id) if case_id else []


FACT_SHEET_MAX = 20   # documents in the fact sheet of a research answer

STATUS_WORD = {"ready": "searchable", "processing": "still processing", "failed": "failed",
               "quarantined": "could not be read", "cancelled": "cancelled"}


def _inventory_block(inv: list[dict]) -> str:
    """Context A — which documents exist (database metadata, never inferred from search results)."""
    if not inv:
        return "DOCUMENT INVENTORY (case database): no documents are on this case file."
    lines = [f"DOCUMENT INVENTORY (case database; {len(inv)} document(s) — authoritative for which documents exist, "
             f"NOT evidence of their contents):"]
    for i, d in enumerate(inv, 1):
        c = d.get("checks") or {}
        state = STATUS_WORD.get(d["status"], d["status"])
        if d["status"] == "ready" and c:
            state = "searchable, verified" if c.get("verified") else "searchable but FAILED VERIFICATION: " + \
                "; ".join(c.get("problems") or [])
        if d.get("error"):
            state += f" (error: {guardrails.neutralise(d['error'])[:200]})"
        lines.append(f"- Document {i}: file \"{guardrails.neutralise(d['filename'] or d['title'])}\" | id {d['id']} | "
                     f"type {d['type_label']} | pages {d['pages'] or '?'} | {state}")
    return "\n".join(lines)


INV_TEXT = {
    "en": {"none_case": "No matter is selected. Choose a case in the matter selector to see its documents.",
           "empty": "**This case has no documents yet.** Upload them in **Case documents**.",
           "count": "**This case has {n} document(s) on file** ({ready} searchable).",
           "cols": ("#", "File name", "Type", "Uploaded", "Pages", "Upload", "Extraction", "Indexing"),
           "note": "*From the case database — not from a search or the language model.*",
           "problems": "Not searchable:"},
    "hi": {"none_case": "कोई मामला चुना नहीं गया है। दस्तावेज़ देखने के लिए मामला चुनें।",
           "empty": "**इस मामले में अभी कोई दस्तावेज़ नहीं है।** उन्हें **केस दस्तावेज़** में अपलोड करें।",
           "count": "**इस मामले में {n} दस्तावेज़ हैं** ({ready} खोज योग्य)।",
           "cols": ("#", "फ़ाइल का नाम", "प्रकार", "अपलोड तिथि", "पृष्ठ", "अपलोड", "पाठ निष्कर्षण", "इंडेक्सिंग"),
           "note": "*केस डेटाबेस से — खोज या भाषा मॉडल से नहीं।*", "problems": "खोज योग्य नहीं:"},
    "mr": {"none_case": "कोणतेही प्रकरण निवडलेले नाही. कागदपत्रे पाहण्यासाठी प्रकरण निवडा.",
           "empty": "**या प्रकरणात अद्याप कोणतीही कागदपत्रे नाहीत.** ती **प्रकरण कागदपत्रे** मध्ये अपलोड करा.",
           "count": "**या प्रकरणात {n} कागदपत्रे आहेत** ({ready} शोधण्यायोग्य).",
           "cols": ("#", "फाइलचे नाव", "प्रकार", "अपलोड दिनांक", "पाने", "अपलोड", "मजकूर काढणे", "इंडेक्सिंग"),
           "note": "*प्रकरण डेटाबेसमधून — शोध किंवा भाषा मॉडेलमधून नाही.*", "problems": "शोधण्यायोग्य नाही:"},
}


NOT_RECORDED = "not recorded"


def _verified_cell(d: dict) -> str:
    c = d.get("checks")
    if not c:
        return "—"
    if c.get("verified"):
        return "✓ checked"
    if c.get("problems"):
        return "✗ " + "; ".join(c["problems"])[:160]
    return "✗ not searchable"


def _document_record(i: int, d: dict) -> list[str]:
    """Every metadata field of one document, from the database (and the file store when checked). Nothing inferred
    is presented as recorded: missing values say so."""
    c, s = d.get("checks") or {}, d["stages"]
    st = d.get("storage") or {}
    original = d.get("original_filename")
    stored = ("exists" + (f", {st['bytes']:,} bytes" if st.get("bytes") is not None else "")) if st.get("exists") \
        else ("MISSING" if st.get("exists") is False else (f"not verified ({st['error']})" if st.get("error") else "not checked"))
    lines = [f"**Document {i} — `{d['filename']}`**",
             f"- Document ID: `{d['id']}`",
             f"- Case ID: `{d['case_id']}`",
             f"- Original filename (as uploaded): " + (f"`{original}`" if original else
                f"{NOT_RECORDED} separately — uploaded before original names were stored; the name received and kept "
                f"is `{d['safe_filename']}`"),
             f"- Stored filename: " + (f"`{d['stored_filename']}`" if d.get("stored_filename") else NOT_RECORDED),
             f"- Storage reference: " + (f"`{d['storage_ref']}`" if d.get("storage_ref") else NOT_RECORDED)
             + f" (stored file: {stored})",
             f"- MIME type: " + (f"`{d['mime']}` ({d['mime_source']})" if d.get("mime") else NOT_RECORDED),
             f"- File size: " + (f"{d['bytes']:,} bytes" if d.get("bytes") is not None else NOT_RECORDED),
             f"- Upload timestamp: " + (f"{d['uploaded_at']} (server time, {d['uploaded_tz']})" if d.get("uploaded_at")
                                        else NOT_RECORDED),
             f"- Document type: {d['type_label']}",
             f"- Upload status: {s['upload']} · Extraction status: {s['extraction']} · Indexing status: {s['indexing']}",
             f"- Page count: {d['pages'] if d.get('pages') else NOT_RECORDED}"]
    if c:
        idx = (f"{c['index_vectors']} vector(s), case label {'correct' if c['index_case_ok'] else 'WRONG'}"
               if c.get("index_ready") else "search index still loading — not checked")
        lines.append(f"- Verified from the records: extracted text {c['extracted_chars']:,} characters on "
                     f"{c['extracted_pages']} page(s); passages {c['chunk_rows']} stored / {c['chunk_rows_expected']} "
                     f"recorded; embeddings {c['chunks_with_embedding']}/{c['chunk_rows']}; passage pages "
                     f"{c['chunk_pages'] or '—'}; search index {idx}")
    lines.append(f"- Error details: {d['error'] or 'none'}" + (f" (failed stage: {d['failed_stage']})"
                                                              if d.get("failed_stage") else ""))
    if c.get("problems"):
        lines.append("- Verification problems: " + "; ".join(c["problems"]))
    return lines


def _inventory_answer(case_id: str | None, inv: list[dict], lang: str, detail: bool = False) -> str:
    """Deterministic answer to "which / how many documents" — straight from the database. `detail`: every metadata
    field per document (IDs, MIME type, storage reference, full timestamp, errors, verification)."""
    T = INV_TEXT.get(lang, INV_TEXT["en"])
    if not case_id:
        return T["none_case"]
    if not inv:
        return T["empty"]
    ready = sum(1 for d in inv if d["status"] == "ready")
    cols = T["cols"] + ("✓",)
    rows = [T["count"].format(n=len(inv), ready=ready), "", "| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for i, d in enumerate(inv, 1):
        s = d["stages"]
        name = (d["filename"] or d["title"]).replace("|", "/")
        rows.append(f"| {i} | `{name}` | {d['extension'] or '—'} · {d['type_label']} | {(d['uploaded_at'] or '')[:10]} | "
                    f"{d['pages'] or '—'} | {s['upload']} | {s['extraction']} | {s['indexing']} | "
                    f"{_verified_cell(d).replace('|', '/')} |")
    bad = [d for d in inv if d["status"] != "ready" or (d.get("checks") and not d["checks"].get("verified"))]
    if bad and not detail:
        rows += ["", T["problems"]] + [f"- `{d['filename']}` — {STATUS_WORD.get(d['status'], d['status'])}"
                                        + (f": {d['error']}" if d.get("error") else "")
                                        + ("; " + "; ".join(d["checks"]["problems"]) if (d.get("checks") or {}).get("problems")
                                           else "") for d in bad]
    if detail:
        for i, d in enumerate(inv, 1):
            rows += [""] + _document_record(i, d)
    rows += ["", T["note"] + (" ✓ = extracted text, passages and search-index entries were checked against the stored "
                              "records." if lang == "en" else "")]
    return "\n".join(rows)


def _source_items(hits: list[retrieval.Hit]) -> list[dict]:
    return [{"n": i, "chunk_id": h.chunk_id, "doc_id": h.doc_id, "title": h.title, "collection": h.collection,
             "kind": KIND.get(h.collection, h.collection), "jurisdiction": h.jurisdiction if h.collection == "bare_act" else "",
             "label": h.label, "page": h.page_start, "page_end": h.page_end, "filename": h.filename,
             "citation": h.citation(), "snippet": h.text[:320], "exact": h.exact,
             "injection_suspected": guardrails.is_suspicious(h.text),
             **({"url": h.extra.get("url"), "published": h.extra.get("published"), "domain": h.extra.get("domain"),
                 "reliability": h.extra.get("reliability")} if h.collection in ("web", "news") else {}),
             **(_catalogue_item(h) if h.doc_type == judgments.CATALOGUE_TYPE else {})}
            for i, h in enumerate(hits, 1)]


def _catalogue_item(h: retrieval.Hit) -> dict:
    """A Supreme Court catalogue entry: the official PDF in the open dataset, and whether its full text is loaded."""
    path = h.section or ""
    full = judgments.full_text_doc(path)
    return {"catalogue": True, "dataset_path": path, "kind": "JUDGMENT SUMMARY",
            "url": judgments.pdf_url(path, path[:4]) if path[:4].isdigit() else None,
            "full_text": (full or {}).get("status")}


def _source_header(i: int, h: retrieval.Hit) -> str:
    """'[n] header | file: name | id | p. N' — the file name and page the model must cite for case documents."""
    parts = [f"[{i}] {h.header}"]
    if h.collection == "case":
        parts.append(f"file: {h.filename or h.title} | document id: {h.doc_id}")
    if h.page_start:
        parts.append(f"p. {h.page_start}" if not h.page_end or h.page_end == h.page_start
                     else f"pp. {h.page_start}–{h.page_end}")
    return " | ".join(parts)


def _context(hits: list[retrieval.Hit]) -> str:
    """Numbered sources, each inside delimiters the passage text cannot close (see guardrails.wrap_source)."""
    return "\n\n".join(guardrails.wrap_source(i, _kind(h), _source_header(i, h), h.text) for i, h in enumerate(hits, 1))


def _hist_text(hist: list[dict], n: int = 6) -> str:
    return "\n".join(f"{m['role']}: {m['content'][:600]}" for m in hist[-n:]) or "(none)"


def _prior_turns(hist: list[dict], n: int = 4) -> list[dict]:
    return [{"role": m["role"], "content": m["content"][:1500]} for m in hist[-n:]]


def plan(message: str, hist: list[dict], docs: list[dict], info: dict | None = None) -> dict:
    doc_list = "; ".join(f"[D{i}] {guardrails.neutralise(d['title'])} ({d['doc_type']})"
                         for i, d in enumerate(docs, 1)) or "(none uploaded)"
    raw = llm.chat_json(
        [{"role": "user", "content": prompts.PLANNER.format(
            docs=doc_list, keys=", ".join(tools.LIMITATION), today=clock.stamp(),
            history=_hist_text(hist), message=message)}],
        model=config.FAST_LLM_MODEL,
        default={"intent": "research", "query": message},
        info=info,
    )
    p = guardrails.validate_plan(raw, message)   # allow-listed tool + schema-checked arguments only
    if p["doc_ref"] is not None and p["doc_ref"] > len(docs):
        p["doc_ref"] = None
    if p["intent"] == "calculation" and not p["calc"].get("start_date") and react.asks_several(message):
        p["intent"] = "research"   # the calculator answers only the period, not the other things asked with it
    return p


def _step(meta: dict, name: str, status: str = "ok", **info) -> None:
    """Workflow trace: which step ran, how it ended, which model answered — never any document text."""
    meta.setdefault("trace", []).append({"step": name, "status": status, **{k: v for k, v in info.items() if v is not None}})


def _model_info(info: dict) -> dict:
    return {"model": info.get("model"), "fallback": bool(info.get("fallback")) or None}


_ALT_CITE = re.compile(r"【\s*(\d{1,2})(?:†[^】]*)?】")


def normalise_citations(text: str) -> str:
    """Some models emit 【5†L1-L4】 instead of [5]."""
    return _ALT_CITE.sub(lambda m: f"[{m.group(1)}]", text)


def _stream_llm(messages: list[dict], parts: list[str], model: str | None = None, meta: dict | None = None,
                step: str = "generate") -> Iterator[dict]:
    info: dict = {}
    try:
        for tok in llm.stream(messages, model=model, info=info):
            parts.append(tok)
            yield {"type": "token", "text": tok}
    except llm.LLMError:
        if meta is not None:
            _step(meta, step, "partial" if parts else "failed", **_model_info(info))
            meta["partial"] = bool(parts)
        raise
    if meta is not None:
        _step(meta, step, "fallback" if info.get("fallback") else "ok", **_model_info(info))


# ── Main entry ───────────────────────────────────────────────────────────────
def run(*, message: str, chat_id: str | None = None, case_id: str | None = None, scope: str = "all",
        doc_id: str | None = None, task: str | None = None, lang: str = "en",
        principal: authz.Principal | None = None, jurisdiction: str | None = None,
        length: str = shortanswer.DEFAULT) -> Iterator[dict]:
    """`jurisdiction`: None = the case's state (if any); 'all' = no state filter; else a state / UT name.
    `length`: "detailed" (default) or "short" — a 5–8 line research answer, citations first (see shortanswer.py).

    The first event is always the "Reading the question" status, sent before any database, search or model work, so
    the advocate sees progress at once. While the question is in flight, low-priority background work (judgment
    indexing) waits."""
    t0 = time.time()
    with progress.question():
        yield progress.status("question", lang)
        yield from _run(message=message, chat_id=chat_id, case_id=case_id, scope=scope, doc_id=doc_id, task=task,
                        lang=lang, principal=principal, jurisdiction=jurisdiction, t0=t0,
                        length=shortanswer.normalise(length))


def _run(*, message: str, chat_id: str | None, case_id: str | None, scope: str, doc_id: str | None, task: str | None,
         lang: str, principal: authz.Principal | None, jurisdiction: str | None, t0: float,
         length: str = shortanswer.DEFAULT) -> Iterator[dict]:
    rule = prompts.language_rule(lang)
    message = guardrails.normalise(message).strip()[:6000]
    case = cases.get_case(case_id) if case_id else None
    if not case:
        case_id = None
        if scope == "case":
            scope = "library"
    chat_id = ensure_chat(chat_id, case_id, message)
    hist = history(chat_id)
    save_message(chat_id, "user", message, meta={"scope": scope, "doc_id": doc_id, "task": task})
    yield {"type": "chat", "chat_id": chat_id}

    docs = _case_docs(case_id)
    answer: list[str] = []
    sources: list[dict] = []
    jur = "" if jurisdiction == "all" else (jurisdiction or (case or {}).get("state") or "")
    meta: dict = {"scope": scope, "lang": lang, "jurisdiction": jur or "all"}
    # The server authorised the case, document and chat before this generator was created.
    _step(meta, "authorize", case=bool(case_id), documents=len(docs))
    try:
        blocked = guardrails.screen_request(message)
        _step(meta, "screen", "blocked" if blocked else "ok", category=blocked[0] if blocked else None)
        if blocked:   # decided by code, before any model call
            meta.update(intent="blocked", blocked=blocked[0])
            db.audit("ai.request_blocked", "chat", chat_id, outcome="blocked", category=blocked[0])
            answer.append(blocked[1])
            yield {"type": "meta", "intent": "blocked", "query": None}
            yield {"type": "token", "text": blocked[1]}
            p = None
        elif task and doc_id:
            p = {"intent": "analyze_document", "analysis": task, "query": message, "calc": {}, "alt_queries": []}
        elif intents.clock_question(message):   # decided by code: the time is never left to a model
            p = {"intent": "time", "query": message, "clock": intents.clock_question(message)}
            _step(meta, "classify", "rule", intent="time")
        elif intents.inventory_question(message):   # decided by code: which documents exist comes from the database
            p = {"intent": "inventory", "query": message}
            _step(meta, "classify", "rule", intent="inventory")
        else:
            info: dict = {}
            p = plan(message, hist, docs, info)
            _step(meta, "classify", "ok" if info.get("ok") else "default", intent=p["intent"], **_model_info(info))
            if p["intent"] == "out_of_scope" and intents.has_legal_angle(message):
                # Never turn away a question with a legal angle (cybercrime, IT Act, a famous trial…).
                _step(meta, "scope_check", "overridden", requested="out_of_scope", used="research")
                p["intent"] = "research"
            elif p["intent"] == "news" and not intents.asks_for_recent(message):
                _step(meta, "scope_check", "overridden", requested="news", used="research")
                p["intent"], p["external"] = "research", True   # a past event: research it, with web sources
            elif not info.get("ok") and intents.looks_like_code_request(message):
                p["intent"] = "out_of_scope"   # planner unavailable: an obvious coding request still gets the redirect
                _step(meta, "scope_check", "rule", requested="research", used="out_of_scope")
            elif p["intent"] == "analyze_document" and (citations.question_refs(message) or citations.mentioned_acts(message)):
                # Applying a section or an Act to the case papers needs the law too: research reads every case
                # document (whole-case coverage) AND the law library; document analysis would read the papers only.
                _step(meta, "scope_check", "overridden", requested="analyze_document", used="research")
                p["intent"] = "research"
            elif p["intent"] == "clarify" and not hist and scope != "case" and citations.assumed_refs(message):
                # "Section 138?" has a settled meaning: answer it and name the assumed Act instead of asking which one.
                _step(meta, "scope_check", "overridden", requested="clarify", used="research")
                p["intent"], p["query"] = "research", message
            # Dates, missing information, comparisons and each side's version are questions about the whole case
            # file: decided by code, they read the full text of every document instead of a search sample.
            task_kind = intents.collection_task(message)
            if (task_kind and case_id and not doc_id and len(docs) > 1 and p["intent"] in ("research", "analyze_document")
                    and not (citations.question_refs(message) or citations.mentioned_acts(message))):
                if p["intent"] != "analyze_document":
                    _step(meta, "scope_check", "rule", requested=p["intent"], used="analyze_document", task=task_kind)
                p.update(intent="analyze_document", collection_task=task_kind,
                         analysis="timeline" if task_kind == "timeline" else (p.get("analysis") or "custom"))
        if p is not None:
            if principal is not None:
                allowed = guardrails.allowed_intent(principal, p["intent"], case_id)
                if allowed != p["intent"]:
                    _step(meta, "tool_policy", "downgraded", requested=p["intent"], used=allowed)
                p["intent"] = allowed
            meta["intent"] = p["intent"]
            yield {"type": "meta", "intent": p["intent"], "query": p.get("query")}

        if p is None:
            pass
        elif p["intent"] == "chitchat":
            msgs = [{"role": "system", "content": prompts.CHAT_SYSTEM + rule}, *_prior_turns(hist, 2),
                    {"role": "user", "content": message}]
            yield from _stream_llm(msgs, answer, model=config.FAST_LLM_MODEL, meta=meta)

        elif p["intent"] == "time":
            text, now = clock.answer(p.get("clock") or "time", lang)
            meta["clock"] = {"verified": now.verified, "source": now.source, "tz": now.tz_name, "at": now.dt.isoformat()}
            _step(meta, "clock", "ok" if now.verified else "unverified")
            answer.append(text)
            yield {"type": "token", "text": text}

        elif p["intent"] == "out_of_scope":
            text = intents.OFF_TOPIC.get(lang, intents.OFF_TOPIC["en"])
            _step(meta, "redirect")
            answer.append(text)
            yield {"type": "token", "text": text}

        elif p["intent"] == "clarify":
            text = (p.get("clarify_question") or "").strip() or intents.CLARIFY_DEFAULT
            answer.append(text)
            yield {"type": "token", "text": text}

        elif p["intent"] == "news":
            yield from _news(message, p, answer, sources, meta, rule)

        elif p["intent"] == "inventory":
            detail = intents.inventory_detail(message)
            try:
                inv = ingest.case_inventory(case_id, verify=True, storage_check=detail) if case_id else []
            except Exception:   # never guess the document list: say the metadata could not be read
                log.exception("Document inventory failed")
                _step(meta, "inventory", "failed")
                text = "⚠️ The list of documents for this case could not be read from the database. Please try again."
            else:
                _step(meta, "inventory", "ok", documents=len(inv), detail=detail)
                meta["inventory"] = {"documents": len(inv), "searchable": sum(1 for d in inv if d["status"] == "ready"),
                                     "verified": sum(1 for d in inv if (d.get("checks") or {}).get("verified"))}
                text = _inventory_answer(case_id, inv, lang, detail=detail)
            answer.append(text)
            yield {"type": "token", "text": text}

        elif p["intent"] == "calculation":
            text = _calculation(p.get("calc") or {})
            _step(meta, "calculate", tool="limitation")
            answer.append(text)
            yield {"type": "token", "text": text}

        elif p["intent"] == "analyze_document":
            yield from _analyze(message, p, docs, doc_id, case_id, answer, sources, meta, rule, case=case)

        else:
            yield from _research(message, p, case, docs, scope, hist, answer, sources, meta, rule, jur, length)

    except llm.LLMError as exc:
        err = str(exc)
        meta["error"] = err
        yield {"type": "error", "text": err}
        if not answer:
            answer.append(f"⚠️ {err}")
        elif meta.get("partial"):   # never present a cut-off answer as complete
            note = "\n\n*⚠️ This answer is incomplete: the language model stopped before finishing. It was not verified.*"
            answer.append(note)
            yield {"type": "token", "text": note}
    except Exception:  # never leak internals to the browser
        log.exception("Agent failure")
        meta["error"] = "internal"
        yield {"type": "error", "text": "Something went wrong while answering. Please try again."}
        if not answer:
            answer.append("⚠️ Something went wrong while answering. Please try again.")

    meta["elapsed"] = round(time.time() - t0, 2)
    raw_text = normalise_citations("".join(answer))
    corrected = bool((meta.get("verify") or {}).get("corrected"))   # the citation audit rewrote a sentence
    # A short answer gets every check a detailed one gets, on the lines the advocate reads. What the checks append
    # (notes, verification tables) goes after the mark and is shown collapsed under the short lines.
    short = meta.get("answer_format") == "short" and not meta.get("error") and bool(raw_text.strip())
    if short:
        raw_text += shortanswer.DETAILS_MARK
    quote_texts, doc_pages = meta.pop("_texts", None), meta.pop("_doc_pages", None)
    facts = meta.pop("_facts", None)
    fact_texts = meta.pop("_fact_texts", None) or quote_texts   # the documents' full text, aligned with facts
    if quote_texts and not meta.get("error"):
        # Quotation marks only around words that really are in the documents the model was given.
        raw_text, q = guardrails.check_quotes(raw_text, quote_texts)
        meta["quotes"] = {"checked": q["checked"], "unverified": len(q["unverified"])}
        _step(meta, "quote_check", "corrected" if q["unverified"] else "ok", checked=q["checked"],
              unverified=len(q["unverified"]) or None)
        corrected |= bool(q["unverified"])
    if facts and fact_texts and not meta.get("error"):
        raw_text, changed = _case_fact_checks(raw_text, facts, fact_texts, meta)
        corrected |= changed
    if doc_pages and not meta.get("error"):
        bad = guardrails.check_page_citations(raw_text, doc_pages)
        if bad:   # a page that does not exist in the cited document: say so next to the answer
            raw_text += "\n\n> ⚠️ **Citation check:** these page references do not exist in the cited document — " \
                        + "; ".join(bad) + ". Verify them against the file."
            meta["page_check"] = bad
            corrected = True
        _step(meta, "page_check", "flagged" if bad else "ok")
    record = meta.pop("_record", None)
    if (answer and not meta.get("error") and not meta.get("abstained")
            and meta.get("intent") in ("research", "drafting", "analyze_document")):
        yield progress.status("check", lang)
        raw_text, changed = _record_checks(message, raw_text, record, case_id, docs, case, sources, meta,
                                           allowed="\n".join(quote_texts or []))
        corrected |= changed
    details = ""
    if short:
        body, _, details = raw_text.partition(shortanswer.DETAILS_MARK)
        raw_text, corrected = shortanswer.compose(body, details, sources, meta, lang), True
    final, findings = guardrails.scan_output(raw_text)   # never store or show secrets / internal instructions
    if short:
        details, more = guardrails.scan_output(details.strip("\n")) if details.strip() else ("", [])
        findings = list(dict.fromkeys(findings + more))
        meta["short"] = {"lines": final.count("\n") + 1, "details": bool(details)}
        final = f"{final}\n\n{details}" if details else final
    _step(meta, "output_check", "filtered" if findings else "ok")
    meta["fallback_used"] = any(s.get("fallback") for s in meta.get("trace", []))
    if findings:
        meta["output_filtered"] = findings
        db.audit("ai.output_filtered", "chat", chat_id, outcome="filtered", findings=findings)
    if findings or corrected:
        yield {"type": "final", "text": final, **({"short": meta["short"]} if meta.get("short") else {})}
    mid = save_message(chat_id, "assistant", final, sources, meta)
    yield {"type": "done", "message_id": mid, "elapsed": meta["elapsed"], "meta": meta}


def _record_checks(message: str, text: str, record, case_id: str | None, docs: list[dict], case: dict | None,
                   sources: list[dict], meta: dict, allowed: str = "") -> tuple[str, bool]:
    """Code-built verification appended to an answer or chat draft — nothing in the answer itself is rewritten:
    every judgment it names (Supreme Court register, full text and paragraphs where downloaded; High Courts labelled),
    every statutory provision it cites (official text in the library, India Code status and amendments), the HMA
    divorce conditions against the case record, and a consistency check of the answer against the case record."""
    notes: list[str] = []
    intent = meta.get("intent")
    if record is None and case_id and docs:
        try:
            record = caserecord.for_case(case_id, docs, case)
        except Exception:
            log.exception("Building the case record failed")
    try:
        rows = judgmentcheck.verify(text, sources, own_parties=caserecord.own_parties(record, case))
        js = meta.get("judgment_search")
        searched = ""
        if js:
            searched = (f"*Searched: Supreme Court register ({js['supreme_court_register']} judgment passage(s) found)"
                        + (f"; High Court judgments on reliable web sources ({js['high_court_web']} result(s))."
                           if js.get("web_enabled") else "; High Court judgments (incl. the Bombay High Court) were not "
                           "searched — the app holds no High Court register and web search is off.") + "*")
        if rows or searched:
            notes.append(judgmentcheck.render(rows, searched))
            meta["judgment_check"] = [{"name": r.get("title") or r["name"] or r["citation"], "label": r["label"],
                                       "status": r["status"], "link": r.get("link") or None} for r in rows]
            _step(meta, "judgment_check", "flagged" if any(r["label"] != "External authority verified" for r in rows)
                  else "ok", judgments=len(rows))
    except Exception:
        log.exception("Judgment check failed")
    if intent == "research":
        try:
            refs = lawcheck.cited(text)
            if refs:
                rows = lawcheck.verify(refs)
                notes.append(lawcheck.render(rows, meta.get("lang") or "en"))
                meta["law_check"] = [{"provision": r["label"], "act": r.get("act"), "found": r.get("found"),
                                      "act_in_library": r.get("act_in_library", True), "repealed": r.get("repealed"),
                                      **lawcheck.summary(r, meta.get("lang") or "en")}
                                     for r in rows]
                _step(meta, "law_check", "ok" if all(r.get("found") for r in rows) else "flagged", provisions=len(rows))
            hma = lawcheck.hma_conditions(message, text, record)
            if hma:
                notes.append(hma)
                _step(meta, "statutory_conditions", "ok")
        except Exception:
            log.exception("Statute check failed")
    if record is not None and record.documents:
        try:
            roles = {f.doc_id: f.role for f in record.facts}
            # Case documents by their role; other sources (judgments, statutes, web) by their kind.
            cite_roles = {s["n"]: roles.get(s.get("doc_id")) or s.get("collection") for s in sources if s.get("n")}
            src_text = "\n".join(f"{s.get('title')} {s.get('citation')} {s.get('snippet')}" for s in sources)
            issues = validator.validate(text, record, allowed=f"{allowed}\n{src_text}", cite_roles=cite_roles)
            notes.append(validator.render(issues))
            meta["validation"] = {"issues": len(issues),
                                  "critical": sum(1 for i in issues if i["severity"] == validator.CRITICAL),
                                  "kinds": sorted({i["kind"] for i in issues})}
            _step(meta, "consistency_check", "flagged" if issues else "ok", issues=len(issues) or None)
        except Exception:
            log.exception("Consistency check failed")
    if notes:
        text += "".join(n if n.startswith("\n") else "\n\n" + n for n in notes)
    return text, bool(notes)


def _case_fact_checks(text: str, facts: list, texts: list[str], meta: dict) -> tuple[str, bool]:
    """Checks against the code-built fact sheet after a whole-collection answer is written:
    a verbatim passage from a mediator's (third party's) record presented as a party's own words is labelled;
    a statement that a court found something is flagged when no court order is on file; a cited section that the
    document does not have is flagged. Returns (text, changed)."""
    notes: list[str] = []
    third = {f.n - 1: f"the mediator's report `{f.filename}`" for f in facts if f.role == "mediator_report"}
    text, labelled = guardrails.attribute_quotes(text, texts, third)
    if labelled:
        meta["attribution_check"] = len(labelled)
    _step(meta, "attribution_check", "corrected" if labelled else "ok")
    if not any(f.role == "court_order" for f in facts):
        claims = guardrails.finding_claims(text)
        if claims:
            notes.append("**Finding check:** no court order or judgment is on file, so nothing in these documents is a "
                         "judicial finding. Read these statements as the parties' positions or the mediator's record: "
                         + " · ".join(f"“{c}”" for c in claims[:3]))
            meta["finding_check"] = claims[:5]
        _step(meta, "finding_check", "flagged" if claims else "ok")
    bad = guardrails.check_section_citations(text, {f.n: {s.number for s in f.sections} for f in facts})
    if bad:
        notes.append("**Section check:** these section references do not exist in the cited document — " + "; ".join(bad))
        meta["section_check"] = bad
    _step(meta, "section_check", "flagged" if bad else "ok")
    if notes:
        text += "\n\n" + "\n".join(f"> ⚠️ {n}" for n in notes)
    return text, bool(labelled or notes)


# ── Branches ─────────────────────────────────────────────────────────────────
def _limitation_periods(periods: list[tools.Period]) -> str:
    """The limitation period(s) asked about, stated in the first line. No date was given, so no deadline is worked out."""
    if len(periods) == 1:
        p = periods[0]
        text = (f"**Short answer:** **{tools.describe(p.delta)}** — {p.label[0].lower() + p.label[1:]}.\n\n"
                f"- **Time runs from:** {p.starts[0].lower() + p.starts[1:]}\n- **Basis:** {p.basis}")
    else:
        spans = list(dict.fromkeys(tools.describe(p.delta) for p in periods))
        lead = f"**{spans[0]}**, whichever of these applies" if len(spans) == 1 else "it depends on which of these applies"
        text = f"**Short answer:** {lead}.\n\n| Proceeding | Period | Time runs from | Basis |\n|---|---|---|---|\n"
        text += "\n".join(f"| {p.label} | **{tools.describe(p.delta)}** | {p.starts} | {p.basis} |" for p in periods)
    return (f"{text}\n\n> Check {tools.CHECKS}\n\nGive me the date time started to run and I will work out the last date.\n\n"
            "*From the app's limitation table — not written by the language model.*")


def _calculation(calc: dict) -> str:
    cause, start = calc.get("cause"), calc.get("start_date")
    known = [c for c in dict.fromkeys([cause, *(calc.get("other_causes") or [])]) if c in tools.LIMITATION]
    if known and not (start and len(known) == 1):   # the period itself comes first; the last date needs a start date
        return _limitation_periods([tools.LIMITATION[c] for c in known])
    if not known:
        rows = "\n".join(f"- `{c['key']}` — {c['label']} ({c['period']}; {c['basis']})" for c in tools.categories())
        return ("To compute a limitation deadline I need **the type of proceeding** and **the date the period starts** "
                "(e.g. *“limitation for breach of contract, broken on 2024-03-15”*).\n\nSupported categories:\n" + rows)
    try:
        r = tools.limitation(known[0], start)
    except ValueError:
        return "Please give the start date as YYYY-MM-DD."
    return (f"**Short answer:** the last date is **{r['deadline']}** ({r['status']}).\n\n**{r['label']}**\n\n"
            f"| | |\n|---|---|\n| Period | {r['period']} |\n| Basis | {r['basis']} |\n"
            f"| Period starts | {r['starts']} |\n| Start date used | {r['start_date']} |\n"
            f"| **Last date** | **{r['deadline']}** ({r['status']}) |\n\n"
            f"> {r['caveat']}\n\n*Computed by a deterministic Python tool — not by the language model.*")


def _pick_doc(message: str, p: dict, docs: list[dict], doc_id: str | None, case_id: str | None) -> dict | None:
    if doc_id:
        row = db.conn().execute("SELECT id, title, doc_type, COALESCE(meta->>'original_filename', filename) AS filename, pages, n_chunks FROM documents "
                                "WHERE id=? AND status='ready'", (doc_id,)).fetchone()
        return dict(row) if row else None
    ref = p.get("doc_ref")
    try:
        if ref is not None and 1 <= int(str(ref).lstrip("Dd")) <= len(docs):
            return docs[int(str(ref).lstrip("Dd")) - 1]
    except ValueError:
        pass
    if len(docs) == 1:
        return docs[0]
    if docs:  # let retrieval decide which document the question is about
        hits, _ = retrieval.search(p.get("query") or message, scope="case",
                                   case_id=case_id, doc_ids={d["id"] for d in docs}, k=3)
        if hits:
            return next((d for d in docs if d["id"] == hits[0].doc_id), docs[0])
        return docs[-1]
    return None


_ALL_DOCS = re.compile(r"\b(?:all|every|each|both|compar\w*|across|between|documents|files|papers)\b|सभी|तुलना|सर्व",
                       re.I)


def _select_docs(message: str, p: dict, docs: list[dict], doc_id: str | None, case_id: str | None) -> list[dict]:
    """Which documents an analysis request is about.

    One document when the user chose it (focus selector, [Dn] reference) or named exactly one ("the affidavit");
    otherwise — a question about the case file as a whole, or no single document named — every searchable document.
    (Before: one document was chosen by the top search hit, so "list all dates" read a single file.)"""
    # "What is missing", "what does the respondent say", "compare": never answered from one document, even when the
    # message names one ("is anything missing from the affidavit?" must still check what the other files contain) —
    # and even when the planner tagged that one document ([Dn]); only the user's own focus selector narrows it.
    if not doc_id and len(docs) > 1 and p.get("collection_task") in ("missing", "versions", "compare"):
        return docs
    if doc_id or p.get("doc_ref") is not None or len(docs) <= 1:
        one = _pick_doc(message, p, docs, doc_id, case_id)
        return [one] if one else []
    named = intents.named_documents(message, docs)
    if len(named) == 1 and not _ALL_DOCS.search(message):
        return named
    if 1 < len(named) < len(docs) and not intents.case_wide(message, p.get("query") or ""):
        return named
    return docs


def _focus_documents(message: str, p: dict, docs: list[dict]) -> list[tuple[int, dict]]:
    """The documents a whole-collection question is about, when it names fewer than all of them (by name or [Dn])."""
    idx = {d["id"]: i for i, d in enumerate(docs, 1)}
    chosen = {d["id"] for d in intents.named_documents(message, docs)}
    try:
        ref = p.get("doc_ref")
        if ref is not None and 1 <= int(str(ref).lstrip("Dd")) <= len(docs):
            chosen.add(docs[int(str(ref).lstrip("Dd")) - 1]["id"])
    except ValueError:
        pass
    if not chosen or len(chosen) >= len(docs):
        return []
    return sorted(((idx[c], next(d for d in docs if d["id"] == c)) for c in chosen), key=lambda t: t[0])


def _analyze(message: str, p: dict, docs: list[dict], doc_id: str | None, case_id: str | None,
             answer: list[str], sources: list[dict], meta: dict, rule: str = "", case: dict | None = None) -> Iterator[dict]:
    chosen = _select_docs(message, p, docs, doc_id, case_id)
    if len(chosen) > 1:
        yield from _analyze_case(message, p, chosen, case_id, answer, sources, meta, rule)
        return
    doc = chosen[0] if chosen else None
    if not doc:
        text = ("There is no uploaded document to analyse yet. Open a case, upload the judgment, petition or "
                "agreement in **Case documents**, and ask again.")
        answer.append(text)
        yield {"type": "token", "text": text}
        return
    task = p.get("analysis") or "summary"
    chunks, _ = ingest.document_text(doc["id"])
    body = ingest.page_text(doc["id"])   # page-exact text: a passage across a page break keeps its real page
    meta.update({"doc_id": doc["id"], "task": task, "_texts": [body]})
    item = {"n": 1, "chunk_id": None, "doc_id": doc["id"], "title": doc["title"], "collection": "case",
            "kind": "CASE FILE", "label": f"{doc.get('pages') or '?'} pages", "page": 1, "filename": doc.get("filename"),
            "citation": doc.get("filename") or doc["title"], "snippet": chunks[0][2][:320] if chunks else "", "exact": False}
    sources.append(item)
    yield {"type": "sources", "items": sources}

    if len(body) > config.DOC_ANALYSIS_MAX_CHARS:
        parts = [body[i:i + 40000] for i in range(0, len(body), 40000)][:8]
        yield progress.status("read_doc", meta.get("lang") or "en", title=doc["title"], n=len(parts))

        def note(i_part):
            i, part = i_part
            return llm.chat([{"role": "user", "content": prompts.MAP_NOTES.format(
                task=task, request=message[:300], i=i, n=len(parts), text=part)}], model=config.FAST_LLM_MODEL)

        with ThreadPoolExecutor(max_workers=3) as ex:
            notes = list(ex.map(note, enumerate(parts, 1)))
        _step(meta, "read_parts", parts=len(parts))
        body = "\n\n".join(f"NOTES ON PART {i}:\n{n}" for i, n in enumerate(notes, 1))
    yield progress.status("analyse_doc", meta.get("lang") or "en", title=doc["title"])
    if guardrails.is_suspicious(body):
        item["injection_suspected"] = True
        yield {"type": "sources", "items": sources}
    msgs = [{"role": "system", "content": prompts.ANALYZE_SYSTEM + rule},
            {"role": "user", "content": f"TASK: {task}\nUSER REQUEST: {message}\n\n"
                                        f"{guardrails.wrap_document(doc.get('filename') or doc['title'], body)}"}]
    yield from _stream_llm(msgs, answer, meta=meta)


def _analyze_case(message: str, p: dict, docs: list[dict], case_id: str | None, answer: list[str],
                  sources: list[dict], meta: dict, rule: str = "") -> Iterator[dict]:
    """Analyse several case documents together (compare, timeline across files, both sides' versions, conflicts…).

    Every chosen document's full extracted text is read — not a retrieval sample — so "not stated in any document"
    is a checked statement. Very large files are first condensed into page-cited notes, per document."""
    task = p.get("analysis") or "custom"
    texts = []
    for i, d in enumerate(docs, 1):
        chunks, _ = ingest.document_text(d["id"])
        body = ingest.page_text(d["id"])
        texts.append(body)
        sources.append({"n": i, "chunk_id": None, "doc_id": d["id"], "title": d["title"], "collection": "case",
                        "kind": "CASE FILE", "label": f"{d.get('pages') or '?'} page(s)", "page": 1,
                        "filename": d.get("filename"), "citation": d.get("filename") or d["title"],
                        "snippet": chunks[0][2][:320] if chunks else "", "exact": False,
                        "injection_suspected": guardrails.is_suspicious(body)})
    kind = p.get("collection_task") or ("timeline" if task == "timeline" else None)
    full_texts = list(texts)   # the exact page texts: quotations and dates are checked against these
    # The case record (roles, sections, dated lines, authentication, parties, evidence, conflicts, missing items) is
    # established by code — the same for every question about this collection, in every module.
    record = caserecord.build(docs, full_texts, quality=_doc_quality(docs),
                              dossier=caserecord._dossier_line(cases.get_case(case_id) or {}) if case_id else "")
    facts = record.facts
    summary = docfacts.summary_lines(facts)
    meta["_record"] = record
    for f, src in zip(facts, sources[-len(docs):]):
        src.update({"role": f.role_label, "party": f.party, "label": f"{f.role_label} · {f.pages or '?'} page(s)"})
    meta.update({"doc_ids": [d["id"] for d in docs], "task": task, "documents_read": len(docs),
                 "_texts": full_texts, "_doc_pages": {i: d.get("pages") for i, d in enumerate(docs, 1)},
                 "_facts": facts, "roles": {f.filename: f.role_label for f in facts}})
    if kind:
        meta["collection_task"] = kind
    _step(meta, "select_documents", "all" if len(docs) > 1 else "one", documents=len(docs))
    yield {"type": "sources", "items": sources}
    # Every date in every document, found by code (not by the model): file, page, section, line and kind.
    date_index: dict = {}
    if kind == "timeline":
        for f in facts:
            for m in f.dates:
                date_index.setdefault(m.date, []).append((f, m))

    if sum(len(t) for t in texts) > config.DOC_ANALYSIS_MAX_CHARS:
        yield progress.status("read_docs", meta.get("lang") or "en", n=len(docs))
        per_doc = max(20000, config.DOC_ANALYSIS_MAX_CHARS // len(docs))

        def condense(i_text):
            i, text = i_text
            if len(text) <= per_doc:
                return text
            parts = [text[j:j + 40000] for j in range(0, len(text), 40000)][:8]
            return "\n".join(llm.chat([{"role": "user", "content": prompts.MAP_NOTES.format(
                task=task, request=message[:300], i=k, n=len(parts), text=part)}], model=config.FAST_LLM_MODEL)
                for k, part in enumerate(parts, 1))

        with ThreadPoolExecutor(max_workers=3) as ex:
            texts = list(ex.map(condense, enumerate(texts)))
        _step(meta, "read_parts", documents=len(docs))
    yield progress.status("analyse_docs", meta.get("lang") or "en", n=len(docs))
    inv = _inventory(case_id)
    body = "\n\n".join(guardrails.wrap_document(f"[{i}] {d.get('filename') or d['title']} "
                                                f"(id {d['id']}, {d.get('pages') or '?'} page(s))", t)
                       for i, (d, t) in enumerate(zip(docs, texts), 1))
    focus = prompts.CASE_TASK_FOCUS.get(kind or "", "")
    # The question is about one or two of the documents ("missing from the affidavit"): all are read, the named
    # ones are the subject, and the others are checked before anything is called missing.
    named = _focus_documents(message, p, docs)
    focus_block = ""
    if named:
        meta["focus_documents"] = [d.get("filename") or d["title"] for _, d in named]
        focus_block = ("\n\nQUESTION FOCUS: the question is about " + "; ".join(
            f"[{i}] {d.get('filename') or d['title']}" for i, d in named) +
            ". Answer about that document, but every document above was read: before calling an item missing or "
            "unstated, check the other documents; when another document supplies it, say so and cite that document "
            "instead of calling it missing from the case file.")
    dates_block = ""
    if date_index:
        dates_block = "\n\nDATES FOUND BY CODE (every occurrence, with its kind; cover each date):\n" + "\n".join(
            f"- {datefind.long_form(dt)}: " + "; ".join(
                f"[{f.n}] p. {m.page}{', ' + m.section.split(' ')[0] if m.section else ''} — {m.kind} — \"{m.line[:120]}\""
                for f, m in occ) for dt, occ in sorted(date_index.items()))
    msgs = [{"role": "system", "content": prompts.ANALYZE_CASE_SYSTEM + focus + rule},
            {"role": "user", "content": f"TASK: {task}\nUSER REQUEST: {message}\n\n{_inventory_block(inv)}\n\n"
                                        f"{caserecord.fact_sheet(record)}\n\n"
                                        f"DOCUMENTS ({len(docs)}, full text):\n{body}{dates_block}{focus_block}"}]
    # The facts that must not vary between answers come first, written by code.
    lead = _case_facts_lead(kind, message, summary)
    if lead:
        answer.append(lead)
        yield {"type": "token", "text": lead}
    yield from _stream_llm(msgs, answer, meta=meta)
    if date_index:
        yield from _date_check(date_index, len(docs), answer, meta, every=intents.wants_every_occurrence(message))
    # The code-built parts of the case record that a whole-case answer must show: authentication, evidence on file vs
    # merely referred to, conflicts found by code and (for a full analysis or missing information) the missing items.
    block = {"summary": dict(missing=True), "missing": dict(missing=True),
             "compare": dict(authentication=False, evidence=False)}.get(kind or "")
    if block is not None and len(answer) > 1 and not meta.get("error"):
        text = caserecord.status_block(record, **block)
        answer.append(text)
        yield {"type": "token", "text": text}
        meta["case_record"] = {"documents": len(record.documents), "conflicts": len(record.conflicts),
                               "missing": len(record.missing), "not_attached": len(record.evidence_not_attached)}


def _doc_quality(docs: list[dict]) -> dict:
    """Extraction-quality findings per document (blank, garbled or missing pages), from the documents' metadata."""
    ids = [d["id"] for d in docs]
    if not ids:
        return {}
    out = {}
    try:
        for r in db.conn().execute(f"SELECT id, meta FROM documents WHERE id IN ({','.join('?' * len(ids))})", ids):
            m = r["meta"]
            m = json.loads(m) if isinstance(m, str) else (m or {})
            out[r["id"]] = m.get("quality") if isinstance(m, dict) else None
    except Exception:   # quality is an aid; never let it break an answer
        log.exception("Reading document quality failed")
    return out


def _case_facts_lead(kind: str | None, message: str, summary: dict) -> str:
    """One deterministic paragraph at the top of whole-collection answers: whether the respondent has any document of
    his own on file and where his position is recorded, and that no court has made findings (when none has)."""
    parts = []
    if kind in ("versions", "compare", "missing") and (kind != "versions" or re.search(
            r"\b(?:respondent|defendant|opponent|husband|other side|both sides|each side|reply|written statement)\b",
            message, re.I)):
        parts.append(summary["respondent"])
    if kind in ("versions", "compare", "missing", "summary"):
        parts.append(summary["findings"])
    return ("> **On file (checked by code):** " + " ".join(parts) + "\n\n") if parts else ""


def _date_check(date_index: dict, n_docs: int, answer: list[str], meta: dict, every: bool = False) -> Iterator[dict]:
    """Append the code-built date table — every date in the documents with its kind (event, document date, procedural
    step), file, page and section, repeats across documents, and any date the answer left out — so completeness and
    the classification never rest on the model alone. `every`: one row per occurrence instead of per date."""
    text = normalise_citations("".join(answer))
    missed = [dt for dt in date_index if not datefind.mentions(text, dt)]
    rows = ["", "", f"**Date check** — every date found by code in the full text of the {n_docs} documents"
                    f"{' (every occurrence)' if every else ''}:", ""]
    if every:
        rows += ["| Date | Kind | Document | Page | Section | Line |", "|---|---|---|---|---|---|"]
        for dt, occ in sorted(date_index.items()):
            for f, m in occ:
                rows.append(f"| {datefind.long_form(dt)} | {m.kind} | [{f.n}] `{f.filename}` | {m.page} | "
                            f"{(m.section or '—').replace('|', '/')} | {m.line[:140].replace('|', '/')} |")
    else:
        rows += ["| Date | Kind | Where it appears (document, page, section) | In how many documents |", "|---|---|---|---|"]
        for dt, occ in sorted(date_index.items()):
            kinds = ", ".join(dict.fromkeys(m.kind for _, m in occ))
            seen, where = set(), []
            for f, m in occ:
                key = (f.n, m.page, m.section)
                if key not in seen:
                    seen.add(key)
                    where.append(f"[{f.n}] `{f.filename}` p. {m.page}{' ' + m.section.split(' ')[0] if m.section else ''}")
            docs_n = len({f.n for f, _ in occ})
            rows.append(f"| {datefind.long_form(dt)} | {kinds} | {'; '.join(where).replace('|', '/')} | "
                        f"{docs_n}{' (repeated across documents)' if docs_n > 1 else ''}"
                        f"{f', {len(occ)} mentions' if len(occ) > docs_n else ''} |")
    rows += ["", (f"⚠️ Not mentioned in the answer above: {', '.join(datefind.long_form(d) for d in sorted(missed))}."
                  if missed else f"All {len(date_index)} dates found by code are covered in the answer above."),
             "*Kinds: event = something that happened between the parties; document date = the date a document was "
             "signed or made; procedural = a step in the case (filing, referral, sessions, hearings, conclusion).*"]
    note = "\n".join(rows)
    answer.append(note)
    meta["date_check"] = {"dates": len(date_index), "missed_by_answer": len(missed),
                          "repeated": sum(1 for occ in date_index.values() if len({f.n for f, _ in occ}) > 1),
                          "occurrences": sum(len(o) for o in date_index.values()), "every": every}
    _step(meta, "date_check", "gaps" if missed else "ok", dates=len(date_index), missed=len(missed) or None)
    yield {"type": "token", "text": note}


def _research(message: str, p: dict, case: dict | None, docs: list[dict], scope: str, hist: list[dict],
              answer: list[str], sources: list[dict], meta: dict, rule: str = "", jur: str = "",
              length: str = shortanswer.DEFAULT) -> Iterator[dict]:
    case_id = case["id"] if case else None
    drafting = p["intent"] == "drafting"
    where = {"case": "this case's documents", "library": "the law library"}.get(scope, "case documents and the law library")
    lang = meta.get("lang") or "en"
    # Checking Acts: the statute library (with the case papers, unless only the case documents are searched).
    yield progress.status("case" if scope == "case" else "acts", lang)

    query = p["query"]
    ctx = (case or {}).get("acts_sections") or ""
    # A question about the case file as a whole (compare, dates, each side's version, contradictions…) — or any question
    # limited to a small case file — must see every document of the case, not only the best-matching one.
    cover = bool(case_id) and scope in ("all", "case") and not drafting and len(docs) > 1 and (
        intents.case_wide(message, query) or (scope == "case" and len(docs) <= 6))
    # Beside the search: the sections a lawyer would open in the Acts that govern the subject (contents.py). Not needed
    # when the user names the section, and never for a search limited to the case papers.
    listed = [] if drafting or scope == "case" or citations.question_refs(message) else contents.lists(
        p.get("likely_acts") or [], jur or None)
    job = _contents_pool.submit(contextvars.copy_context().run, contents.pick, message, query, listed) if listed else None
    hits, diag = retrieval.search(query, scope=scope, case_id=case_id, extra_queries=p["alt_queries"], hint=message,
                                  context=ctx, jurisdiction=jur, cover_case=cover)
    if diag.get("coverage"):
        meta["coverage"] = diag["coverage"]
        _step(meta, "case_coverage", "ok", **diag["coverage"])
    weak = retrieval.is_weak(diag)
    if job:
        try:
            chosen = contents.load(job.result(timeout=30))
        except Exception:   # an extra: the search result stands alone
            log.exception("Choosing sections from the Acts' contents failed")
            chosen = []
        _step(meta, "act_contents", "ok" if chosen else "empty", sections=len(chosen))
        if chosen:   # the law was found, however low the ranking model scored everyday words against it
            hits = contents.seat(hits, chosen, max(config.CONTEXT_PASSAGES, len(hits)), weak)
            weak = False
    _step(meta, "retrieve", "weak" if (not hits or weak) else "ok", passages=len(hits), scope=scope,
          jurisdiction=jur or "all")
    if (not hits or weak) and not drafting:
        yield progress.status("rewrite", lang)
        info: dict = {}
        try:
            q2 = llm.chat([{"role": "user", "content": prompts.REWRITE.format(q=query)}],
                          model=config.FAST_LLM_MODEL, max_tokens=120, info=info).strip().strip('"')[:300]
        except llm.LLMError:   # optional step: continue with the original search instead of failing the answer
            q2 = ""
        _step(meta, "rewrite_query", "ok" if q2 else "skipped", **_model_info(info))
        if q2:
            hits2, diag2 = retrieval.search(q2, scope=scope, case_id=case_id, extra_queries=[query], hint=message,
                                            context=ctx, jurisdiction=jur, cover_case=cover)
            if hits2 and (diag2.get("confidence") or -99) > (diag.get("confidence") or -99):
                hits, diag, query = hits2, diag2, q2
        weak = retrieval.is_weak(diag)

    # Live web search when the library has nothing reliable, or when the question is about a specific real event,
    # case or person that a statute library cannot contain. Never for drafting or a "case documents only" search.
    # A question about the case's own documents is answered from them: a weak score must not swap them for web pages.
    if cover and hits:
        weak = False
    if not drafting and not cover and scope != "case" and (not hits or weak or p.get("external")):
        yield progress.status("web", lang)
        web, why = websearch.search(intents.strip_parties(p["query"], case), fresh=intents.asks_for_recent(message))
        _step(meta, "web_search", "ok" if web else "empty" if why == websearch.NO_RESULT else "unavailable",
              results=len(web))
        meta["web"] = {"results": len(web), "domains": [r.domain for r in web], "reason": why or None}
        if web:
            library = [] if (not hits or weak) else hits[: max(config.CONTEXT_PASSAGES - len(web), 3)]
            hits, weak = library + _web_hits(web), False
    meta["retrieval"] = {k: diag.get(k) for k in ("confidence", "refs", "acts", "candidates", "exact_hits")}
    meta["query"] = query

    # Judgments asked for: the Supreme Court register / full texts are searched on their own (so statutes and case
    # papers cannot crowd them out), and High Courts — which the app holds no register of — only on the web, when
    # web search is enabled. What was and was not searched is stated, never implied.
    search_note = ""
    if not drafting and scope != "case":
        # Checking judgments: the judgments among the library's matches, and the Supreme Court register when asked.
        yield progress.status("judgments", lang)
    if not drafting and intents.wants_judgments(message) and scope != "case":
        try:
            # The legal issue, not the request's wording: "Bombay High Court judgments … with paragraph numbers"
            # would otherwise match judgments that merely mention Bombay.
            j_query = _JUDGMENT_WORDS.sub(" ", query).strip() or query
            j_hits, _ = retrieval.search(j_query, scope="library", exclude=frozenset(LIBRARY_EXCEPT_JUDGMENTS), k=6,
                                         hint=_JUDGMENT_WORDS.sub(" ", message), context=ctx)
        except Exception:
            log.exception("Judgment search failed")
            j_hits = []
        have = {(h.doc_id, h.chunk_id) for h in hits}
        new = [h for h in j_hits if h.collection == "judgment" and (h.doc_id, h.chunk_id) not in have][:4]
        if new:
            hits = (hits[: max(config.CONTEXT_PASSAGES - len(new), 4)] + new)
        hc_web = 0
        if websearch.enabled():
            yield progress.status("web", lang)
            web, _why = websearch.search(f"{intents.strip_parties(query, case)} High Court judgment"
                                         + (f" {jur}" if jur else ""), fresh=False)
            hc_web = len(web)
            hits = hits + _web_hits(web)[:3]
        meta["judgment_search"] = {"supreme_court_register": len(new), "high_court_web": hc_web,
                                   "web_enabled": websearch.enabled()}
        _step(meta, "judgment_search", "ok" if new or hc_web else "empty", supreme_court=len(new), high_court=hc_web)
        search_note = ("SEARCH NOTE: searched the Supreme Court register (1950–2025, headnotes; full text where "
                       f"downloaded) — {len(new)} judgment passage(s) added. "
                       + (f"High Court judgments: searched on reliable web sources ({hc_web} result(s); search results "
                          "only, not the judgment text)." if websearch.enabled() else
                          "High Court judgments (including the Bombay High Court) were NOT searched: the app holds no "
                          "High Court register and web search is turned off. Say so, and do not name High Court "
                          "judgments from memory."))
        weak = weak and not new

    # A complex question gets a few more look-ups, chosen step by step from what has been found so far (react.py).
    # They only add sources: the answer below is written and checked exactly as for any other question.
    steps = None
    if config.REACT_ENABLED and not drafting and length != "short" and react.is_complex(message):
        try:
            steps = yield from react.gather(react.Scope(message, scope, case_id, jur), hits, lang)
        except Exception:   # the first search still answers the question
            log.exception("Step-by-step research failed")
        if steps is not None:
            meta["research_steps"] = {"steps": steps.steps, "lookups": steps.lookups, "stopped": steps.stopped}
            _step(meta, "research_steps", "ok" if steps.steps else "skipped", steps=steps.steps,
                  lookups=len(steps.lookups), stopped=steps.stopped or None)
            # A question about the whole case file keeps the passages of every document; the steps only add to them.
            hits = hits + [h for h in steps.hits if all(h is not x for x in hits)] if cover else steps.hits
            weak = weak and not steps.strong

    template = None
    if drafting:
        yield progress.status("template", lang)
        drafts = {r["id"]: json.loads(r["meta"] or "{}").get("area", "") for r in db.conn().execute(
            "SELECT id, meta FROM documents WHERE collection='draft' AND status='ready'")}
        if drafts:
            # Match on what is being drafted *and* what the matter is about, then prefer
            # templates from the case's practice area (e.g. a Civil notice, not a s.80 Govt notice).
            facts = (case or {}).get("description", "")[:300]
            t_query = f"{p.get('draft_kind') or ''} {message} {facts}".strip()
            t_hits, _ = retrieval.search(t_query, scope="library", doc_ids=set(drafts), k=6, exclude=frozenset())
            if t_hits:
                area = (case or {}).get("case_type")
                best = max(t_hits, key=lambda h: h.score + (1.5 if drafts.get(h.doc_id) == area else 0.0))
                chunks, tdoc = ingest.document_text(best.doc_id)
                template = retrieval.Hit(chunk_id=best.chunk_id, doc_id=tdoc["id"], title=tdoc["title"],
                                         collection="draft", doc_type="template",
                                         header=f"Draft template: {tdoc['title']}",
                                         text="\n".join(t for *_, t in chunks)[:9000], label="template",
                                         section=None, page_start=None, page_end=None)
        hits = [h for h in hits if h.collection != "draft"][: config.CONTEXT_PASSAGES - 1]
        if template:
            hits = [template] + hits

    if not hits or (weak and not drafting):
        text = _no_answer(query, where, scope, meta.get("web"))
        answer.append(text)
        meta["abstained"] = True
        yield {"type": "token", "text": text}
        return

    if not drafting:   # whole provisions, and the old/new criminal-code counterpart of a section, as sources
        n = len(hits)
        # After step-by-step research the other code's section was looked up where it matters (official table).
        hits = hits if steps and steps.strong else retrieval.add_counterparts(hits)
        hits = retrieval.complete_sections(retrieval.add_companions(hits))
        if len(hits) > n:
            _step(meta, "counterparts", "ok", added=len(hits) - n)
    schedule = []
    if not drafting and scope != "case":   # bailable? cognizable? which court? — the First Schedule's own entry
        try:
            schedule = offences.sources_for(message, query, hits)
        except Exception:   # the search results still answer the rest of the question
            log.exception("First Schedule lookup failed")
        if schedule:
            _step(meta, "offence_schedule", "ok", entries=len(schedule))
            have = {react.key(h) for h in schedule}   # the search or the steps may have found the same provision
            hits = schedule + [h for h in hits if react.key(h) not in have]
    sources.extend(_source_items(hits))
    meta["_texts"] = [h.text for h in hits]   # quotations in the answer are checked against these passages
    yield {"type": "sources", "items": sources}
    yield progress.status("drafting" if drafting else "writing", lang)

    dossier = cases.dossier(case, docs) if case else "(no case selected — general research)"
    inventory = _inventory_block(_inventory(case_id)) if case_id else ""
    if case_id and docs:
        # The same code-built case record (document roles and authentication, parties, dates, evidence, conflicts,
        # missing items) as a document analysis of this matter — and as a draft — so modules never disagree about it.
        try:
            fact_texts = [ingest.page_text(d["id"]) for d in docs[:FACT_SHEET_MAX]]
            record = caserecord.build(docs[:FACT_SHEET_MAX], fact_texts, quality=_doc_quality(docs[:FACT_SHEET_MAX]),
                                      dossier=caserecord._dossier_line(case or {}))
            sheet = caserecord.fact_sheet(record)
            inventory = f"{inventory}\n\n{sheet}" if inventory else sheet
            meta["_record"] = record
            if not drafting:
                meta.update({"_facts": record.facts, "_fact_texts": fact_texts})   # same post-checks as an analysis
        except Exception:   # the fact sheet is an aid: never let it break an answer
            log.exception("Case fact sheet failed")
    cov = meta.get("coverage")
    cov_note = (f"\nSOURCES NOTE: the most relevant passages of each of the {cov['covered']} searchable case document(s) "
                f"are included (not their full text)." if cov else "")
    assumed_note = ""
    if diag.get("assumed"):
        meta["assumed_provisions"] = diag["assumed"]
        assumed_note = (f"ASSUMED ACT: the user gave a section number without naming the Act. The app took it as "
                        f"{'; '.join(diag['assumed'])}, which is what lawyers usually mean by that number.")
    user = (f"TODAY: {clock.stamp()}\n\nCASE DOSSIER:\n{guardrails.neutralise(dossier)}\n\n"
            + (f"{inventory}\n\n" if inventory else "")
            + f"SOURCES:{cov_note}\n{_context(hits)}\n\n" + (f"{search_note}\n\n" if search_note else "")
            + (f"{assumed_note} {prompts.ASSUMED_ACT}\n\n" if assumed_note else "")
            + (f"{offences.NOTE}\n\n" if schedule or (steps and steps.schedule) else "")
            + (f"{react.note(steps)}\n\n" if steps and react.note(steps) else "")
            + f"{'DRAFTING REQUEST' if drafting else 'QUESTION'}: {message}")
    short = length == "short" and not drafting   # drafts are never shortened
    if drafting:
        system = prompts.DRAFT_SYSTEM
    elif short:
        system = prompts.SHORT_ANSWER_SYSTEM + (prompts.SHORT_JUDGMENT_FOCUS if search_note else "")
        rule = prompts.language_rule(lang, headings=False)   # the short format has no headings to keep
        meta["answer_format"] = "short"
    else:
        system = prompts.ANSWER_SYSTEM + (prompts.JUDGMENT_FOCUS if search_note else "")
    msgs = [{"role": "system", "content": system + rule},
            *_prior_turns(hist), {"role": "user", "content": user}]
    yield from _stream_llm(msgs, answer, meta=meta)

    if drafting:
        return
    record = meta.get("_record")
    found = "\n".join(steps.notes) if steps else ""   # worked out by code (code table, calculator), never by the model
    yield from _audit(message, hits, answer, meta, f"{message}\n{dossier}" + (f"\n{found}" if found else ""),
                      record_sheet=(caserecord.fact_sheet(record) if record is not None else "")
                      + (f"\n\nCASE DETAILS TYPED BY THE USER (the case dossier the answer was given):\n{dossier}"
                         if case else "")
                      + (f"\n\nSEARCH NOTE (what the app searched; statements repeating it are supported):\n"
                         f"{search_note}" if search_note else "")
                      + (f"\n\nAPP NOTE (statements repeating it are supported):\n{assumed_note}" if assumed_note else "")
                      + (f"\n\nRESEARCH NOTE (worked out by the app; statements repeating it are supported):\n{found}"
                         if found else ""))
    _follow_up_judgments(hits, answer, meta)


def _follow_up_judgments(hits: list[retrieval.Hit], answer: list[str], meta: dict) -> None:
    """Supreme Court judgments the answer cited from the catalogue get their full text fetched in the background, so
    the next question about them is answered from the judgment itself; full texts that are used are kept longest.

    Only the choice of judgments happens here (in memory). Marking them used and queueing the fetches touch the
    database, so they run on the low-priority background thread after the question is answered: the question never
    waits for them, and the fetch-and-index jobs themselves run on the low-priority job worker."""
    try:
        cited = {int(n) for n in re.findall(r"\[(\d{1,2})\]", normalise_citations("".join(answer)))}
        used = [h for i, h in enumerate(hits, 1) if i in cited and h.collection == "judgment"]
        touch = [h.doc_id for h in used if h.doc_type != judgments.CATALOGUE_TYPE]
        fetch = [h.section for h in used if h.doc_type == judgments.CATALOGUE_TYPE and h.section][:2] \
            if config.SC_AUTO_FETCH else []
        if touch or fetch:
            progress.later(_judgment_housekeeping, touch, fetch)
        if fetch:
            meta["judgments_scheduled"] = fetch
            _step(meta, "judgment_fetch", "scheduled", count=len(fetch))
    except Exception:   # housekeeping must never break an answer
        log.exception("Judgment follow-up failed")


def _judgment_housekeeping(touch: list[str], fetch: list[str]) -> list[str]:
    """Background: mark full-text judgments as used and queue full-text fetches. Returns the paths queued."""
    for doc_id in touch:
        judgments.touch(doc_id)
    return judgments.queue_fetch(fetch) if fetch else []


_DISCLOSED = re.compile(r"(?im)^.*not in the provided sources.*$")
_ABSTAINS = re.compile(r"(?:sources?|materials?|documents?|library)\s+(?:provided\s+)?(?:do(?:es)?\s+not|don't|did\s+not)\s+"
                       r"(?:contain|cover|mention|include|address|discuss)|not\s+(?:found|covered)\s+in\s+the\s+"
                       r"(?:provided\s+)?sources|won't guess", re.I)


def _audit_items(items) -> tuple[list[str], list[str]]:
    """(major, minor) claims from the auditor; a plain string (older reply format) counts as major."""
    major, minor = [], []
    for u in items or []:
        if isinstance(u, dict):
            claim = str(u.get("claim") or u.get("description") or "").strip()[:300]
            if claim:
                (minor if str(u.get("severity", "major")).lower() == "minor" else major).append(claim)
        elif str(u).strip():
            major.append(str(u).strip()[:300])
    return major, minor


def _confirm_major(claims: list[str], sources: str, answer: str) -> tuple[list[str], list[str]]:
    """(confirmed, cleared): the auditor's serious items, each checked once more on its own against the exact words of
    the answer and the source. Only an item this check clearly clears is dropped; if the check fails, all are kept."""
    if not claims:
        return [], []
    v = llm.chat_json([{"role": "user", "content": prompts.VERIFY_CONFIRM.format(
        sources=sources, answer=answer, claims="\n".join(f"{i}. {c}" for i, c in enumerate(claims, 1)))}],
        model=config.FAST_LLM_MODEL, default={})
    items = v.get("items")
    ok = {str(i.get("n")) for i in (items if isinstance(items, list) else [])
          if isinstance(i, dict) and str(i.get("verdict", "")).lower() in ("supported", "incomplete")}
    return ([c for n, c in enumerate(claims, 1) if str(n) not in ok],
            [c for n, c in enumerate(claims, 1) if str(n) in ok])


def _repair(claims: list[str], sources: str, answer: str, n_sources: int, fabricated) -> tuple[str, int, list[str]]:
    """(answer, sentences corrected, claims still open): the sentences behind the confirmed claims, rewritten from the
    sources by the model. Code limits what it may change: exact passages inside one line, no heading touched, no new
    source number, no much longer text, nothing `fabricated` finds unsupported. The new wording is then checked against
    the sources like the old one was; if any of it fails, the answer stays as it was, with its warnings."""
    if not claims:
        return answer, 0, []
    v = llm.chat_json([{"role": "user", "content": prompts.REPAIR.format(
        sources=sources, answer=answer, claims="\n".join(f"{i}. {c}" for i, c in enumerate(claims, 1)))}],
        model=config.FAST_LLM_MODEL, default={})
    items = v.get("edits")
    new, written, removed = answer, [], 0
    for e in (items if isinstance(items, list) else [])[:12]:
        old, fresh = (e.get("find"), e.get("replace")) if isinstance(e, dict) else (None, None)
        if not isinstance(old, str) or not isinstance(fresh, str) or len(old.strip()) < 8 or old == fresh:
            continue
        cited = {int(n) for n in re.findall(r"\[(\d{1,2})\]", fresh)}
        heading = re.match(r"\*\*[^*]+\*\*", old)
        if (new.count(old) != 1 or "\n" in old or "\n" in fresh or old.lstrip().startswith("#")
                or (heading and heading.group() not in fresh)
                or len(fresh) > 2 * len(old) + 200 or any(not 1 <= n <= n_sources for n in cited)
                or (fresh.strip() and re.search(r"\[\d{1,2}\]", old) and not cited)):
            continue
        new = new.replace(old, fresh)
        if fresh.strip():
            written.append(fresh.strip())
        else:
            removed += 1
    if new == answer or fabricated(new):
        return answer, 0, claims
    checks = claims + [f'The answer says: "{w[:600]}"' for w in written]
    still, _ = _confirm_major(checks, sources, new)
    if any(c not in claims for c in still) or len(still) >= len(claims):
        return answer, 0, claims
    return new, len(written) + removed, still


def _audit(message: str, hits: list[retrieval.Hit], answer: list[str], meta: dict, allowed_text: str,
           record_sheet: str = "") -> Iterator[dict]:
    """Citation audit: deterministic check for out-of-range numbers + LLM check of support."""
    text = normalise_citations("".join(answer))
    cited = {int(n) for n in re.findall(r"\[(\d{1,2})\]", text)}
    invalid = sorted(n for n in cited if n < 1 or n > len(hits))
    yield progress.status("verify", meta.get("lang") or "en")
    info = {}
    # Statements about the case file are checked against the code-built case record the answer was given (roles,
    # authentication, parties, dates, missing items) — not only against the retrieved passages.
    src = _context(hits)[:48000] + (f"\n\nCASE RECORD (built by code from the full text of the case documents and the "
                                    f"case details; a statement about the case file that agrees with it is supported):"
                                    f"\n{record_sheet[:12000]}" if record_sheet else "")
    src += ("\n\nTHE USER'S QUESTION (the facts of the user's own situation in it — amounts, dates, who did what — are "
            f"supported when the answer repeats them; a statement of LAW in it is not):\n{message[:4000]}")
    v = llm.chat_json([{"role": "user", "content": prompts.VERIFY.format(sources=src, answer=text)}],
                      model=config.FAST_LLM_MODEL, default={"grounded": None, "unsupported": []}, info=info)
    major, minor = _audit_items(v.get("unsupported"))
    major, cleared = _confirm_major(major[:6], src, text)   # a warning is shown only if a second look agrees
    minor += cleared

    # Deterministic check, independent of the model: every section/article and case citation must be in a source.
    # Lines the answer itself labels "Not in the provided sources" are disclosed as unverified, so they are skipped.
    def fabrications(answer_text: str) -> list[str]:
        return guardrails.verify_citations(
            _DISCLOSED.sub("", answer_text), [f"{h.label or ''} {h.title}\n{h.header}\n{h.text}" for h in hits],
            allowed_text=allowed_text, case_lookup=judgments.describe_case)   # cases checked against the SC register
    fabricated = fabrications(text)
    corrected = 0
    if major:   # correct the sentence rather than only warn about it
        known = set(fabricated)
        try:
            text, corrected, major = _repair(major, src, text, len(hits), lambda t: set(fabrications(t)) - known)
        except Exception:   # the answer and its warnings stand
            log.exception("Correcting the flagged sentences failed")
        if corrected:
            answer[:] = [text]
            fabricated = fabrications(text)
            _step(meta, "audit_repair", "corrected", corrected=corrected)
    unsupported = major
    if invalid:
        unsupported.append(f"Cites source numbers that do not exist: {invalid}")
    unsupported += fabricated
    # The model's verdict counts only through major items; a "false" with nothing major listed is a wording quibble.
    model_ok = v.get("grounded") is not False or (not major and bool(minor or corrected))
    grounded = model_ok and not invalid and not unsupported
    note = None
    if not cited:
        if not unsupported and _ABSTAINS.search(text):   # it says the sources do not cover it and asserts nothing
            grounded, note = True, "No legal claims made: the answer says the sources do not cover the question."
        else:
            grounded, unsupported = False, unsupported or ["The answer contains no citations."]
    meta["verify"] = {"grounded": grounded, "unsupported": unsupported, "checked": v.get("grounded") is not None,
                      "citation_check": "deterministic", "unverified_citations": len(fabricated),
                      "minor": minor[:6], **({"corrected": corrected} if corrected else {}), **({"note": note} if note else {})}
    # The model-based audit can fail (provider down); the deterministic check always runs. Never report "verified"
    # when the model audit did not happen.
    _step(meta, "verify_citations", "ok" if grounded else "issues" if meta["verify"]["checked"] else "partial",
          issues=len(unsupported), model_check=meta["verify"]["checked"], **_model_info(info))
    yield {"type": "verify", **meta["verify"]}


# ── Live sources ─────────────────────────────────────────────────────────────
def _web_hits(results: list[websearch.WebResult]) -> list[retrieval.Hit]:
    return [retrieval.Hit(chunk_id=None, doc_id="", title=r.title, collection="web", doc_type="web",
                          header=f"{r.title} — {r.domain}", text=r.text, label=r.domain, section=None,
                          page_start=None, page_end=None,
                          extra={"url": r.url, "domain": r.domain, "published": r.published,
                                 "reliability": websearch.TIER_LABEL.get(r.tier, "other website")})
            for r in results]


_NEWS_STOP = {"latest", "recent", "news", "legal", "law", "india", "indian", "today", "todays", "current", "update",
              "updates", "development", "developments", "what", "are", "the", "in", "of", "and", "on", "this", "week",
              "new", "any", "tell", "me", "about", "headlines", "happening", "s"}


def _feed_hits(query: str, limit: int = 6) -> list[retrieval.Hit]:
    """Dated items from the LiveLaw feed (synced hourly by integrations); topic words narrow them when given."""
    try:
        rows = integrations.news(limit=80)
    except Exception:   # the feed is optional for answering; the web search still runs
        log.exception("Reading the news feed failed")
        return []
    words = {w for w in re.findall(r"[a-z0-9]+", query.lower()) if w not in _NEWS_STOP and len(w) > 2}
    if words:
        rows = [r for r in rows if words & set(re.findall(r"[a-z0-9]+", (r.get("title") or "").lower()))]
    out = []
    for r in rows[:limit]:
        pub = (r.get("published_at") or "")[:10] or None
        cats = ", ".join((r.get("data") or {}).get("categories") or [])
        out.append(retrieval.Hit(chunk_id=None, doc_id="", title=r["title"], collection="news", doc_type="news",
                                 header=f"{r['title']} — livelaw.in", label="livelaw.in", section=None,
                                 page_start=None, page_end=None,
                                 text=f"Headline: {r['title']}" + (f"\nTopics: {cats}" if cats else ""),
                                 extra={"url": r.get("url"), "domain": "livelaw.in", "published": pub,
                                        "reliability": "legal publisher"}))
    return out


def _dated_context(hits: list[retrieval.Hit]) -> str:
    return "\n\n".join(guardrails.wrap_source(
        i, _kind(h), f"[{i}] {h.header} | " + (f"published {h.extra['published']}" if h.extra.get("published")
                                               else "publication date not stated by the source"), h.text)
        for i, h in enumerate(hits, 1))


def _news(message: str, p: dict, answer: list[str], sources: list[dict], meta: dict, rule: str = "") -> Iterator[dict]:
    general = p.get("news_scope") == "general"
    query = p.get("query") or message
    if general:   # outside the app's purpose: offer legal news instead of general headlines
        note = ("I focus on legal news, so I don't report general headlines. Here are the latest legal developments "
                "I could find:\n\n")
        answer.append(note)
        yield {"type": "token", "text": note}
        query = "latest legal news India Supreme Court High Court"
    lang = meta.get("lang") or "en"
    yield progress.status("news", lang)
    feed = _feed_hits("" if general else query)
    web, why = websearch.search(query if re.search(r"\bnews\b", query, re.I) else f"{query} India legal news",
                                fresh=True)
    hits = (feed[:5] + _web_hits(web))[: config.CONTEXT_PASSAGES]
    _step(meta, "news_search", "ok" if hits else "empty", feed=len(feed), web=len(web))
    meta["web"] = {"results": len(web), "domains": [r.domain for r in web], "reason": why or None}
    if not hits:
        text = ("I couldn't retrieve current news right now" + (f" ({why})" if why else "")
                + ", so I won't describe recent events from memory — that could be out of date or wrong.\n\n"
                "You can check the latest directly on the Supreme Court website (sci.gov.in), India Code "
                "(indiacode.nic.in) or LiveLaw, or ask me again in a few minutes. I can still answer questions about "
                "the law itself.")
        answer.append(text)
        meta["abstained"] = True
        yield {"type": "token", "text": text}
        return
    sources.extend(_source_items(hits))
    yield {"type": "sources", "items": sources}
    yield progress.status("summarising", lang)
    msgs = [{"role": "system", "content": prompts.NEWS_SYSTEM.format(today=clock.stamp()) + rule},
            {"role": "user", "content": f"SOURCES:\n{_dated_context(hits)}\n\nREQUEST: {message}"}]
    yield from _stream_llm(msgs, answer, meta=meta)
    if why and why != websearch.NO_RESULT:   # say what was not checked
        note = f"\n\n*The web search was unavailable ({why}); these items come only from the LiveLaw feed.*"
        answer.append(note)
        yield {"type": "token", "text": note}
    yield from _audit(message, hits, answer, meta, message)


def _no_answer(query: str, where: str, scope: str, web: dict | None) -> str:
    """Transparent "not found": what was searched, what was not, and what to do next — never a guess."""
    text = f"I searched {where} for **“{query}”** but found no passage that answers this reliably, so I won't guess."
    if scope == "case":
        text += (" The search scope is set to *case documents only*, so the law library and the web were not "
                 "searched.")
    elif web is not None and web.get("reason") == websearch.NO_RESULT:
        text += " I also searched the web but found no reliable source for it."
    elif web is not None and web.get("reason"):
        text += f" I could not check web sources either ({web['reason']})."
    return (text + "\n\n**What helps:**\n"
            "- Upload the relevant judgment, petition or agreement to the case (Case documents).\n"
            "- Name the provision, case or event precisely, e.g. *Section 138 NI Act* or *State v. Kasab (2012)*.\n"
            "- Switch the search scope to **Case + Library** if it is set narrower.\n\n"
            "Would you like me to try a different wording or another source?")
