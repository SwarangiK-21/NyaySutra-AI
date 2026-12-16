"""Ingestion pipeline: file → text → structure-aware chunks → local embeddings →
SQLite (rows + FTS5) → in-memory vector index.

    python -m nyaya.ingest library            # build / update the shared law library
    python -m nyaya.ingest library --rebuild  # drop and rebuild the library
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import sys
import time
from pathlib import Path

from . import chunking, config, db, embeddings, guardrails, jobs, parsing, quality, security, storage
from .vectorindex import index

log = logging.getLogger(__name__)

# Embedding input window: section header + opening text. Full text stays in FTS5.
EMBED_CHARS = 1200

DOC_TYPES = {
    "statute": "Statute / Bare Act",
    "judgment": "Judgment / Order",
    "pleading": "Pleading / Petition",
    "contract": "Contract / Agreement / Deed",
    "evidence": "Evidence / Exhibit",
    "notice": "Notice / Correspondence",
    "template": "Draft Template",
    "other": "Other",
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def pretty_title(filename: str) -> str:
    stem = Path(filename).stem
    stem = re.sub(r"[_]+", " ", stem).strip()
    m = re.match(r"(.+?)\s+on\s+(\d{1,2}\s+\w+\s+\d{4})$", stem)  # Indian Kanoon style names
    if m:
        return f"{m.group(1)} ({m.group(2)})"
    return stem[:150] or "Untitled"


def classify(filename: str, sample: str) -> str:
    """Best-effort document type from file name and first page."""
    name = filename.lower()
    head = sample[:4000].lower()
    if re.search(r"\b(act|code|sanhita|adhiniyam|rules|regulations|ordinance)\b.*\d{4}", name) or \
            ("arrangement of sections" in head and "be it enacted" in head):
        return "statute"
    # Reports of a mediator, conciliator, commissioner or expert mention "the court" and "the respondent" too, but they
    # are not judgments: calling them one would present a party's statements as judicial findings.
    if re.search(r"\b(mediat\w*|conciliat\w*|counsell?or|commissioner'?s report|expert'?s? report|report of the)\b",
                 name + " " + head[:800]) and not re.search(r"\b(judgment|judgement|coram)\b", head[:1500]):
        return "other"
    if re.search(r"(_vs?_|\bvs?\.?\b|\bversus\b)", name) or re.search(
            r"\b(judgment|judgement|coram|hon'?ble|present:|reportable|the court|appellant|respondent)\b", head):
        if re.search(r"\b(plaint|petition|written statement|application under|prayer|affidavit|affirm)\b", head) and \
                "judgment" not in head:
            return "pleading"
        return "judgment"
    if re.search(r"\b(agreement|deed|lease|contract|mou|memorandum of understanding|nda)\b", name + " " + head[:800]):
        return "contract"
    if re.search(r"\b(plaint|petition|written statement|affidavit|application|prayer)\b", name + " " + head[:800]):
        return "pleading"
    if re.search(r"\b(legal notice|notice|letter|email|correspondence)\b", name + " " + head[:400]):
        return "notice"
    if re.search(r"\b(fir|panchnama|statement of|exhibit|medical report|invoice|receipt|bank statement)\b",
                 name + " " + head[:800]):
        return "evidence"
    return "other"


def _insert_document(*, doc_id: str, case_id: str | None, collection: str, doc_type: str, title: str,
                     filename: str, path: Path | str, sha: str, meta: dict) -> None:
    stored = path if isinstance(path, str) else config.to_stored(path)
    ident = db.current()
    with db.tx() as c:
        c.execute(
            "INSERT INTO documents(id, case_id, collection, doc_type, title, filename, path, sha256, status, meta, created_at,"
            " uploaded_by, jurisdiction) VALUES(?,?,?,?,?,?,?,?, 'processing', ?, ?, ?, ?)",
            (doc_id, case_id, collection, doc_type, title, filename, stored, sha, json.dumps(meta), db.now(),
             ident.user_id or ident.actor, meta.get("jurisdiction") or ""),
        )


def find_duplicate(case_id: str | None, sha: str) -> dict | None:
    row = db.conn().execute(
        "SELECT * FROM documents WHERE COALESCE(case_id,'') = ? AND sha256 = ?", (case_id or "", sha)
    ).fetchone()
    return db.row_to_dict(row)


def register(path: Path, *, collection: str, case_id: str | None, doc_type: str | None, title: str | None,
             filename: str, meta: dict | None = None, doc_id: str | None = None,
             stored: str | None = None, sha: str | None = None) -> tuple[dict, bool]:
    """Create the document row (status=processing). Returns (doc, created).

    `stored` is the storage reference when the file lives in Supabase Storage (path is then only used to hash)."""
    sha = sha or sha256_file(path)
    dup = find_duplicate(case_id, sha)
    if dup:
        return dup, False
    doc_id = doc_id or db.new_id("doc_")
    _insert_document(doc_id=doc_id, case_id=case_id, collection=collection, doc_type=doc_type or "other",
                     title=title or pretty_title(filename), filename=filename, path=stored or path, sha=sha,
                     meta=meta or {})
    return db.row_to_dict(db.conn().execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()), True


def process(doc_id: str, progress=None, raise_transient: bool = False, low_priority: bool = False) -> dict:
    """Validate → extract → check quality → chunk → embed → index → publish ('ready') one registered document.

    Content problems (unreadable, garbled, needs OCR) quarantine the document: kept, not indexed, shown with the
    reason. Other errors mark it failed — or, for the background worker (raise_transient=True), are raised so the job
    is retried with back-off and finally dead-lettered. `progress(done, total, text)` may raise to cancel.
    low_priority (background judgment indexing): every stage first waits while a question is being answered."""
    row = db.row_to_dict(db.conn().execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone())
    if not row:
        return {}
    step = progress or (lambda *a: None)
    if low_priority:
        from . import progress as live
        report = step

        def step(*a):
            live.wait_quiet()
            report(*a)
    t0 = time.time()
    stage = "extraction"   # which stage a failure belongs to: extraction (read / OCR / quality) or indexing
    try:
        step(0, 4, "Reading the file")
        with storage.local_copy(row["path"]) as local:   # Storage objects are parsed from a temporary download
            parsed = parsing.extract(local, progress=step)
        q = quality.assess(parsed.pages, parsed.meta)
        if q["verdict"] == "quarantine":
            raise parsing.ParseError(q["reason"])
        stage = "indexing"
        doc_type = row["doc_type"]
        if doc_type in ("other", "auto", ""):
            doc_type = classify(row["filename"], parsed.pages[0] if parsed.pages else "")
        step(1, 4, "Splitting into passages")
        chunks = chunking.chunk_document(parsed.pages, doc_type, row["title"], row["meta"].get("short", ""))
        if not chunks:
            raise parsing.ParseError("No text could be split into passages.")
        step(2, 4, "Building the search index")
        vecs = embeddings.embed_passages([f"{c.header}\n{c.text}"[:EMBED_CHARS] for c in chunks],
                                         **({"low_priority": True} if low_priority else {}))
        step(3, 4, "Saving")
        rows = [
            (doc_id, i, c.header, c.text, c.page_start, c.page_end, c.label, c.section, c.title, c.chapter,
             vecs[i].tobytes())
            for i, c in enumerate(chunks)
        ]
        meta = {**row["meta"], "quality": {k: v for k, v in q.items() if k not in ("verdict", "reason")},
                "stages": {"upload": "done", "extraction": "done", "indexing": "done"}, "failed_stage": None,
                "page_basis": parsed.meta.get("page_basis")}
        lang = parsed.meta.get("language") or {}
        if row["collection"] == "case":   # indirect prompt injection: shown to the user, labelled for the model
            meta["instruction_like_text"] = bool(guardrails.injection_signals(parsed.text[:500000]))
        meta.update({k: v for k, v in (("lang", lang.get("lang")), ("lang_name", lang.get("lang_name")),
                                       ("script", lang.get("script")), ("lang_confidence", lang.get("confidence")),
                                       ("ocr", parsed.meta.get("ocr")), ("ocr_needed_pages", parsed.meta.get("ocr_needed_pages")))
                     if v})
        with db.tx() as c:
            # Idempotent: a retried or repeated run replaces the passages instead of adding a second copy, and a
            # document cancelled or deleted meanwhile is left alone.
            if c.execute("SELECT status FROM documents WHERE id=?", (doc_id,)).fetchone() is None:
                return {}
            c.execute("DELETE FROM chunks WHERE doc_id=?", (doc_id,))
            c.executemany(
                "INSERT INTO chunks(doc_id, ord, header, text, page_start, page_end, label, section, title, chapter, emb)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?)", rows)
            ids = [r[0] for r in c.execute("SELECT id FROM chunks WHERE doc_id=? ORDER BY ord", (doc_id,))]
            c.execute("UPDATE documents SET status='ready', error=NULL, doc_type=?, pages=?, chars=?, n_chunks=?, meta=? "
                      "WHERE id=?", (doc_type, len(parsed.pages), parsed.chars, len(chunks),
                                     json.dumps(meta, ensure_ascii=False), doc_id))
            if row["collection"] == "case":
                # The exact extracted text (page by page) is preserved next to the original file.
                c.execute("INSERT INTO doc_derivatives(doc_id, kind, lang, content, meta, created_at) VALUES(?,?,?,?,?,?) "
                          "ON CONFLICT(doc_id, kind) DO UPDATE SET content=excluded.content, meta=excluded.meta, "
                          "created_at=excluded.created_at",
                          (doc_id, "extracted", lang.get("lang") or "und", json.dumps(parsed.pages, ensure_ascii=False),
                           json.dumps({"ocr": bool(parsed.meta.get("ocr"))}), db.now()))
        index.remove_doc(doc_id)
        index.add(ids, doc_id, row["case_id"], row["collection"], vecs)
        # Ids only: file names often contain client names.
        log.info("Indexed %s: %d pages, %d chunks in %.1fs", doc_id, len(parsed.pages), len(chunks), time.time() - t0)
        if row["collection"] == "case":
            db.notify("document", f"Document ready: {row['title']}", f"{len(parsed.pages)} page(s), "
                      f"language: {lang.get('lang_name') or 'unknown'}" + (", OCR used" if parsed.meta.get("ocr") else ""),
                      f"#/doc/{doc_id}", row["case_id"], dedupe_key=f"doc-ready:{doc_id}:{row['sha256'][:12]}")
    except parsing.ParseError as exc:   # the content itself is the problem: quarantine, never retry
        _fail(doc_id, str(exc), row, status="quarantined", stage=stage)
    except jobs.JobCancelled:
        raise
    except storage.StorageError as exc:
        if raise_transient and jobs.is_transient(exc):
            raise
        _fail(doc_id, str(exc), row, stage=stage)
    except Exception as exc:  # unexpected: log details locally, show a generic message
        if raise_transient:
            raise
        log.exception("Ingestion failed for %s (%s stage)", doc_id, stage)
        _fail(doc_id, f"Could not process this file ({type(exc).__name__}).", row, stage=stage)
    return db.row_to_dict(db.conn().execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone())


def _fail(doc_id: str, msg: str, row: dict | None = None, status: str = "failed", stage: str | None = None) -> None:
    with db.tx() as c:
        if stage:   # record which stage failed, next to the existing metadata (no schema change)
            cur = c.execute("SELECT meta FROM documents WHERE id=?", (doc_id,)).fetchone()
            meta = db.row_to_dict(cur).get("meta") if cur else None
            meta = meta if isinstance(meta, dict) else {}
            meta["failed_stage"] = stage
            meta["stages"] = {"upload": "done", "extraction": "failed" if stage == "extraction" else "done",
                              "indexing": "failed" if stage == "indexing" else "not started"}
            c.execute("UPDATE documents SET status=?, error=?, meta=? WHERE id=?",
                      (status, msg, json.dumps(meta, ensure_ascii=False), doc_id))
        else:
            c.execute("UPDATE documents SET status=?, error=? WHERE id=?", (status, msg, doc_id))
    if row and row.get("collection") == "case":
        title = "Quarantined" if status == "quarantined" else "Could not process"
        db.notify("document", f"{title}: {row['title']}", msg, f"#/cases/{row['case_id']}", row["case_id"],
                  dedupe_key=f"doc-{status}:{doc_id}:{msg[:40]}")


def stage_status(doc: dict) -> dict:
    """Upload / extraction / indexing state of one document, derived from its row (status, error, meta).

    A row exists only after the file was validated and stored, so 'upload' is always done here; rejected uploads never
    get a row (the upload request itself fails with the reason)."""
    meta = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
    status, failed = doc.get("status"), meta.get("failed_stage")
    if status == "ready":
        return {"upload": "done", "extraction": "done", "indexing": "done"}
    if status == "processing":
        return {"upload": "done", "extraction": "in progress", "indexing": "pending"}
    if status in ("failed", "quarantined"):
        ext_failed = status == "quarantined" or failed == "extraction" or not failed
        return {"upload": "done", "extraction": "failed" if ext_failed else "done",
                "indexing": "not started" if ext_failed else "failed"}
    if status == "cancelled":
        return {"upload": "done", "extraction": "cancelled", "indexing": "cancelled"}
    return {"upload": "done", "extraction": status or "unknown", "indexing": status or "unknown"}


def display_name(doc: dict) -> str:
    """The file name exactly as uploaded (recorded since the metadata fix), else the stored safe name."""
    meta = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
    return meta.get("original_filename") or doc.get("filename") or doc.get("title") or ""


def _server_tz() -> str:
    """Upload times are stored as the server's local time without an offset; say which offset that is."""
    from datetime import datetime
    off = datetime.now().astimezone().utcoffset()
    mins = int(off.total_seconds() // 60) if off is not None else 0
    return f"UTC{'+' if mins >= 0 else '-'}{abs(mins) // 60:02d}:{abs(mins) % 60:02d}"


def verify_document(doc: dict) -> dict:
    """Check what processing actually produced for one case document — not the status field alone.

    Extraction: the saved page-by-page text exists and is not empty. Indexing: the chunk rows exist, their number
    matches the recorded count, every chunk has an embedding and a page, and the live search index holds exactly
    those chunks under the document's own case. Returns the checks and verified stage values."""
    doc_id, case_id = doc["id"], doc.get("case_id")
    row = db.conn().execute("SELECT content FROM doc_derivatives WHERE doc_id=? AND kind='extracted'", (doc_id,)).fetchone()
    pages_text: list = []
    if row:
        try:
            pages_text = json.loads(row[0]) if isinstance(row[0], str) else (row[0] or [])
        except ValueError:
            pages_text = []
    extracted_chars = sum(len(p) for p in pages_text if isinstance(p, str))
    extracted_pages = len(pages_text)
    # Named columns: Postgres would otherwise call two of them "sum" and a row read by name would lose one.
    ch = db.conn().execute(
        "SELECT COUNT(*) AS n_rows, SUM(CASE WHEN emb IS NOT NULL THEN 1 ELSE 0 END) AS n_emb, "
        "SUM(CASE WHEN page_start IS NULL THEN 1 ELSE 0 END) AS n_nopage, MIN(page_start) AS pmin, "
        "MAX(page_end) AS pmax, SUM(LENGTH(text)) AS chunk_chars FROM chunks WHERE doc_id=?", (doc_id,)).fetchone()
    n_rows, n_emb, n_nopage = int(ch["n_rows"] or 0), int(ch["n_emb"] or 0), int(ch["n_nopage"] or 0)
    pmin, pmax, chunk_chars = ch["pmin"], ch["pmax"], int(ch["chunk_chars"] or 0)
    ids = {int(r[0]) for r in db.conn().execute("SELECT id FROM chunks WHERE doc_id=?", (doc_id,))}
    index_ready = index._ready.is_set()
    idx = index.doc_stats(doc_id) if index_ready else {"vectors": None, "chunk_ids": ids, "cases": set()}
    checks = {
        "extracted_text": extracted_chars > 0,
        "extracted_chars": extracted_chars,
        "extracted_pages": extracted_pages,
        "chunk_rows": n_rows,
        "chunk_rows_expected": doc.get("n_chunks"),
        "chunks_with_embedding": n_emb,
        "chunks_without_page": n_nopage,
        "chunk_pages": f"{pmin}–{pmax}" if pmin is not None else None,
        "pages_within_document": pmin is None or (pmin >= 1 and (not doc.get("pages") or (pmax or 0) <= doc["pages"])),
        "chunk_chars": chunk_chars,
        # Chunks overlap a little, so they cover at least the extracted text (minus whitespace clean-up).
        "chunks_cover_text": extracted_chars == 0 or chunk_chars >= 0.9 * extracted_chars,
        "index_vectors": idx["vectors"],
        "index_matches_chunks": idx["chunk_ids"] == ids if index_ready else None,
        "index_case_ok": idx["cases"] <= {case_id or ""} if index_ready else None,
        "index_ready": index_ready,
    }
    problems = []
    if doc.get("status") == "ready":
        if not checks["extracted_text"]:
            problems.append(("extraction", "no extracted text is stored for this document"))
        if n_rows == 0:
            problems.append(("indexing", "no passages (chunks) are stored"))
        elif doc.get("n_chunks") is not None and n_rows != doc["n_chunks"]:
            problems.append(("indexing", f"{n_rows} passages stored but {doc['n_chunks']} recorded"))
        if n_emb != n_rows:
            problems.append(("indexing", f"{n_rows - n_emb} passage(s) have no embedding"))
        if n_nopage:
            problems.append(("indexing", f"{n_nopage} passage(s) have no page number"))
        if not checks["pages_within_document"]:
            problems.append(("indexing", "passage page numbers fall outside the document's pages"))
        if not checks["chunks_cover_text"]:
            problems.append(("indexing", "passages cover less of the text than was extracted"))
        if checks["index_matches_chunks"] is False:
            problems.append(("indexing", f"the search index holds {idx['vectors']} vector(s) for {n_rows} passage(s)"))
        if checks["index_case_ok"] is False:
            problems.append(("indexing", "the search index labels this document with another case"))
    stages = dict(stage_status(doc))
    for stage, _ in problems:
        stages[stage] = "failed (verification)"
    checks["problems"] = [f"{s}: {msg}" for s, msg in problems]
    checks["verified"] = doc.get("status") == "ready" and not problems
    return {"checks": checks, "stages": stages}


def case_inventory(case_id: str, *, verify: bool = True, storage_check: bool = False) -> list[dict]:
    """Every document of a case, straight from the documents table — never from search results or a model.

    Excludes only rows that are not the user's documents any more (in Trash, replaced by a newer version) and derived
    copies (an English translation is reached from its source document). Caller must have authorised the case.
    `verify` checks extracted text, passages and the search index (verify_document); `storage_check` also asks the
    file store whether the stored object exists, with its size and content type (one request per document)."""
    rows = db.conn().execute(
        "SELECT id, case_id, title, filename, doc_type, status, error, pages, chars, n_chunks, path, meta, created_at "
        "FROM documents WHERE case_id=? AND collection='case' AND status NOT IN ('trashed', 'superseded') "
        "AND meta->>'derived_from' IS NULL ORDER BY created_at, filename, id", (case_id,)).fetchall()
    tz = _server_tz()
    out = []
    for r in rows:
        d = db.row_to_dict(r)
        meta = d.get("meta") or {}
        ext = Path(d["filename"] or "").suffix.lower()
        item = {"id": d["id"], "case_id": d["case_id"], "filename": display_name(d), "title": d["title"],
                "original_filename": meta.get("original_filename"), "stored_filename": Path(d["path"] or "").name or None,
                "safe_filename": d["filename"], "storage_ref": d["path"],
                "doc_type": d["doc_type"], "type_label": DOC_TYPES.get(d["doc_type"], d["doc_type"]),
                "extension": ext.lstrip(".").upper(),
                "mime": meta.get("mime"), "mime_source": "recorded at upload" if meta.get("mime") else None,
                "bytes": meta.get("bytes"), "uploaded_at": d["created_at"], "uploaded_tz": tz,
                "status": d["status"], "pages": d["pages"], "chars": d["chars"], "passages": d["n_chunks"],
                "error": d["error"], "failed_stage": meta.get("failed_stage"), "stages": stage_status(d)}
        if verify:
            v = verify_document(d)
            item["stages"], item["checks"] = v["stages"], v["checks"]
        if storage_check:
            info = storage.object_info(d["path"] or "")
            item["storage"] = info
            if info.get("exists") is False:
                item["stages"] = {**item["stages"], "upload": "failed (stored file missing)"}
            if not item["mime"] and info.get("content_type"):
                item["mime"], item["mime_source"] = info["content_type"], "read from the document store"
            if item["bytes"] is None and info.get("bytes") is not None:
                item["bytes"] = info["bytes"]
        if not item["mime"] and security.MIME.get(ext):
            item["mime"], item["mime_source"] = security.MIME[ext].split(";")[0], "inferred from the file extension"
        out.append(item)
    return out


def queue(doc_id: str, owner: str | None, org_id: str | None = None) -> dict:
    """Queue (or re-queue) a document for background processing. One active job per document."""
    with db.system():
        row = db.conn().execute("SELECT case_id, status FROM documents WHERE id=?", (doc_id,)).fetchone()
        if row and row["status"] != "processing":
            with db.tx() as c:
                c.execute("UPDATE documents SET status='processing', error=NULL WHERE id=?", (doc_id,))
    return jobs.submit("ingest", {"doc_id": doc_id, "case_id": row["case_id"] if row else None},
                       key=f"ingest:{doc_id}", owner=owner, org_id=org_id, case_id=row["case_id"] if row else None)


def index_derived(source: dict, pages: list[str], title: str, kind: str) -> str:
    """Index derived text (e.g. an English translation) as its own searchable document linked to the source,
    so English questions can retrieve content from Hindi/Marathi files. Returns the derived doc id.

    Internal bookkeeping: the caller was authorised for the source document, so this runs as system work."""
    with db.system():
        return _index_derived(source, pages, title, kind)


def _index_derived(source: dict, pages: list[str], title: str, kind: str) -> str:
    text = "\n".join(pages)
    sha = hashlib.sha256(f"{kind}:{source['id']}:{text}".encode()).hexdigest()
    old = db.conn().execute("SELECT id FROM documents WHERE COALESCE(case_id,'') = ? AND meta->>'derived_from' = ? "
                            "AND meta->>'derived_kind' = ?", (source["case_id"] or "", source["id"], kind)).fetchall()
    for r in old:
        delete_document(r["id"])
    doc_id = db.new_id("doc_")
    # A derived document points at its source's file (never its own copy), so deleting it never deletes the file.
    _insert_document(doc_id=doc_id, case_id=source["case_id"], collection=source["collection"], doc_type=source["doc_type"],
                     title=title, filename=source["filename"], path=source["path"], sha=sha,
                     meta={"derived_from": source["id"], "derived_kind": kind, "lang": "en", "lang_name": "English"})
    chunks = chunking.chunk_document(pages, source["doc_type"], title, "")
    vecs = embeddings.embed_passages([f"{c.header}\n{c.text}"[:EMBED_CHARS] for c in chunks])
    with db.tx() as c:
        c.executemany(
            "INSERT INTO chunks(doc_id, ord, header, text, page_start, page_end, label, section, title, chapter, emb)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            [(doc_id, i, ch.header, ch.text, ch.page_start, ch.page_end, ch.label, ch.section, ch.title, ch.chapter,
              vecs[i].tobytes()) for i, ch in enumerate(chunks)])
        ids = [r[0] for r in c.execute("SELECT id FROM chunks WHERE doc_id=? ORDER BY ord", (doc_id,))]
        c.execute("UPDATE documents SET status='ready', pages=?, chars=?, n_chunks=? WHERE id=?",
                  (len(pages), len(text), len(chunks), doc_id))
    index.add(ids, doc_id, source["case_id"], source["collection"], vecs)
    return doc_id


def delete_document(doc_id: str) -> bool:
    row = db.conn().execute("SELECT path, collection, meta FROM documents WHERE id=?", (doc_id,)).fetchone()
    if not row:
        return False
    derived = [r["id"] for r in db.conn().execute(
        "SELECT id FROM documents WHERE meta->>'derived_from' = ?", (doc_id,))]
    with db.tx() as c:
        c.execute("DELETE FROM documents WHERE id=?", (doc_id,))  # chunks + keyword index rows cascade
    index.remove_doc(doc_id)
    for d in derived:
        delete_document(d)
    is_derived = '"derived_from"' in (row["meta"] or "")
    if row["collection"] == "case" and not is_derived:
        # Metadata first, then the file: a failed file delete leaves a harmless orphan (logged for cleanup),
        # never a document row that points at a missing file.
        try:
            storage.delete(row["path"])
        except storage.StorageError:
            log.warning("Stored file for deleted document %s could not be removed: %s", doc_id, row["path"])
            db.audit("storage.orphan", "document", doc_id, path=row["path"])
    return True


def page_text(doc_id: str) -> str:
    """The whole document as "[p. N] text" blocks, one per page.

    Case files use the exact page-by-page text saved at extraction (so a passage that runs across a page break is
    still attributed to the right page, and passage overlaps are not repeated); other documents fall back to their
    passages."""
    row = db.conn().execute("SELECT content FROM doc_derivatives WHERE doc_id=? AND kind='extracted'", (doc_id,)).fetchone()
    if row:
        try:
            pages = json.loads(row[0]) if isinstance(row[0], str) else row[0]
            if isinstance(pages, list) and any(isinstance(p, str) and p.strip() for p in pages):
                return "\n".join(f"[p. {i}] {p}" for i, p in enumerate(pages, 1) if isinstance(p, str) and p.strip())
        except ValueError:
            pass
    chunks, _ = document_text(doc_id)
    return "\n".join(f"[p. {ps}] {t}" for ps, _, t in chunks)


def document_text(doc_id: str) -> tuple[list[tuple[int, int, str]], dict | None]:
    """All chunks of a document in order: [(page_start, page_end, text)]."""
    doc = db.row_to_dict(db.conn().execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone())
    rows = db.conn().execute("SELECT page_start, page_end, text FROM chunks WHERE doc_id=? ORDER BY ord",
                             (doc_id,)).fetchall()
    return [(r[0], r[1], r[2]) for r in rows], doc


# ── Library build ────────────────────────────────────────────────────────────
def _library_files() -> list[tuple[Path, str, str, str, dict]]:
    """(path, collection, doc_type, title, meta) for every library file on disk."""
    items: list[tuple[Path, str, str, str, dict]] = []
    from .indiacode import read_manifest
    manifest = read_manifest()
    # Central Acts sit at the top level; state / UT acts imported from India Code under states/<state>/.
    for p in sorted(config.BARE_ACTS_DIR.rglob("*.pdf")):
        m = manifest.get(p.relative_to(config.BARE_ACTS_DIR).as_posix(), {})
        title = m.get("title") or pretty_title(p.name)
        meta = {k: v for k, v in m.items() if k != "sha256"}
        meta.setdefault("jurisdiction", "Maharashtra" if title.startswith("The Maharashtra ") else "Central")
        items.append((p, "bare_act", "statute", title, meta))
    for p in sorted(config.DRAFTS_DIR.rglob("*.md")):
        area = p.parent.name if p.parent != config.DRAFTS_DIR else "General"
        first = p.read_text("utf-8").split("\n", 1)[0].lstrip("# ").strip()
        items.append((p, "draft", "template", first or pretty_title(p.name), {"area": area}))
    jm_path = config.JUDGMENTS_DIR / "manifest.json"
    jm = json.loads(jm_path.read_text("utf-8")) if jm_path.exists() else {}
    for p in sorted(q for q in config.JUDGMENTS_DIR.iterdir() if q.suffix.lower() == ".pdf"):
        m = jm.get(p.name, {})
        items.append((p, "judgment", "judgment", m.get("title") or pretty_title(p.name), m))
    return items


def _built_from_library_files(row: dict) -> bool:
    """Whether a library document was indexed from the library folders by build_library().

    The Supreme Court judgment register (the dataset catalogue) and judgments fetched on demand from that dataset
    are also stored as collection 'judgment', but they are managed by nyaya.judgments, have no file in the folders
    build_library() reads, and must never be dropped or rebuilt by it."""
    from .judgments import CATALOGUE_TYPE, SOURCE
    if row["collection"] in ("bare_act", "draft"):
        return True
    meta = row.get("meta") or {}
    if isinstance(meta, str):
        meta = json.loads(meta or "{}")
    return (row["collection"] == "judgment" and row.get("doc_type") != CATALOGUE_TYPE
            and meta.get("source") != SOURCE and not str(row.get("path") or "").startswith("dataset:"))


def _library_documents() -> list[dict]:
    rows = db.conn().execute("SELECT id, path, collection, doc_type, meta FROM documents "
                             "WHERE collection IN ('bare_act','draft','judgment')")
    return [d for d in (db.row_to_dict(r) for r in rows) if _built_from_library_files(d)]


def build_library(rebuild: bool = False, progress=print) -> dict:
    """Index the library folders. Run it inside db.system(): library documents are shared, so only internal work may
    write them (the Supabase row-level security policies refuse it otherwise)."""
    db.init()
    if rebuild:
        for d in _library_documents():
            delete_document(d["id"])
    on_disk = _library_files()
    known_paths = {config.to_stored(p) for p, *_ in on_disk}
    # Library documents whose file was removed from disk are dropped (never the judgment register or fetched
    # judgments, which have no file in these folders).
    for d in _library_documents():
        if d["path"] not in known_paths:
            delete_document(d["id"])
    added = skipped = failed = 0
    for i, (p, coll, dtype, title, meta) in enumerate(on_disk, 1):
        doc, created = register(p, collection=coll, case_id=None, doc_type=dtype, title=title,
                                filename=p.name, meta=meta)
        if not created and doc["status"] == "ready":
            skipped += 1
            continue
        if not created and doc["path"] != config.to_stored(p):
            with db.tx() as c:
                c.execute("UPDATE documents SET path=? WHERE id=?", (config.to_stored(p), doc["id"]))
        t = time.time()
        res = process(doc["id"])
        ok = res.get("status") == "ready"
        added += ok
        failed += not ok
        if ok:
            supersede_older(doc["id"], config.to_stored(p), coll)
        progress(f"[{i}/{len(on_disk)}] {'OK ' if ok else 'ERR'} {title[:70]} "
                 f"({res.get('n_chunks', 0)} chunks, {time.time() - t:.1f}s){'' if ok else ' — ' + str(res.get('error'))}")
    db.set_meta("embed_model", embeddings.model_name())
    from . import library
    library.clear_cache()
    return {"added": added, "skipped": skipped, "failed": failed, "total": len(on_disk)}


def supersede_older(new_id: str, stored_path: str, collection: str) -> list[str]:
    """A revised act or judgment (same file, new content) becomes a new version. Earlier versions are kept — their
    text stays readable for history and for old answers that cited them — but are marked 'superseded' and removed
    from search, so research only uses the current text."""
    older = [db.row_to_dict(r) for r in db.conn().execute(
        "SELECT id, meta, created_at FROM documents WHERE path=? AND collection=? AND id<>? AND status='ready' "
        "ORDER BY created_at", (stored_path, collection, new_id))]
    if not older:
        return []
    version = max(int((o["meta"] or {}).get("version") or 1) for o in older) + 1
    now = db.now()
    with db.tx() as c:
        for o in older:
            m = {**(o["meta"] or {}), "superseded_by": new_id, "superseded_at": now}
            c.execute("UPDATE documents SET status='superseded', meta=? WHERE id=?", (json.dumps(m, ensure_ascii=False), o["id"]))
        row = c.execute("SELECT meta FROM documents WHERE id=?", (new_id,)).fetchone()
        m = {**json.loads(row["meta"] or "{}"), "version": version, "supersedes": [o["id"] for o in older],
             "version_date": now[:10]}
        c.execute("UPDATE documents SET meta=? WHERE id=?", (json.dumps(m, ensure_ascii=False), new_id))
    for o in older:
        index.remove_doc(o["id"])
    db.audit("library.new_version", "document", new_id, version=version, superseded=[o["id"] for o in older])
    return [o["id"] for o in older]


def versions(doc_id: str) -> list[dict]:
    """All versions of a library document, newest first."""
    row = db.conn().execute("SELECT path, collection FROM documents WHERE id=?", (doc_id,)).fetchone()
    if not row or row["collection"] == "case":
        return []
    rows = db.conn().execute("SELECT id, title, status, meta, created_at FROM documents WHERE path=? AND collection=? "
                             "ORDER BY created_at DESC", (row["path"], row["collection"]))
    out = [{"id": r["id"], "title": r["title"], "status": r["status"], "created_at": r["created_at"],
            "version": int((db.row_to_dict(r)["meta"] or {}).get("version") or 1)} for r in rows]
    return sorted(out, key=lambda v: v["version"], reverse=True)


def reembed_all(progress=print) -> None:
    """Re-embed every chunk (needed after changing EMBED_MODEL)."""
    docs = db.conn().execute("SELECT id, title FROM documents WHERE status='ready'").fetchall()
    for i, d in enumerate(docs, 1):
        rows = db.conn().execute("SELECT id, header, text FROM chunks WHERE doc_id=? ORDER BY ord", (d["id"],)).fetchall()
        vecs = embeddings.embed_passages([f"{r['header']}\n{r['text']}"[:EMBED_CHARS] for r in rows])
        with db.tx() as c:
            c.executemany("UPDATE chunks SET emb=? WHERE id=?", [(vecs[j].tobytes(), r["id"]) for j, r in enumerate(rows)])
        progress(f"[{i}/{len(docs)}] re-embedded {d['title'][:70]}")
    db.set_meta("embed_model", embeddings.model_name())
    index.load()


def main() -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(prog="python -m nyaya.ingest")
    sub = ap.add_subparsers(dest="cmd", required=True)
    lib = sub.add_parser("library", help="index bare acts, draft templates and judgments")
    lib.add_argument("--rebuild", action="store_true")
    sub.add_parser("reembed", help="re-embed all chunks after changing EMBED_MODEL")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    db.init()
    t = time.time()
    with db.system():   # library documents are shared: only internal work may write them
        if args.cmd == "library":
            stats = build_library(rebuild=args.rebuild, progress=lambda s: print(s, flush=True))
            print(f"\nLibrary: {stats} in {time.time() - t:.0f}s")
        else:
            reembed_all(progress=lambda s: print(s, flush=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
