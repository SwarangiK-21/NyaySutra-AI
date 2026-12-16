"""Second round of case-document checks: complete metadata from the records, the original file name kept exactly,
processing status verified against stored text / passages / search index, every date found by code, quotations
checked against the source text, page references checked, missing-information and comparison routed to a full read,
and isolation between matters (offline: fake embeddings and LLM)."""
import re

from nyaya import agent, datefind, db, guardrails, ingest, intents, llm
from nyaya.vectorindex import index
from test_api import _case
from test_case_documents import (DOCX_MIME, FILES, Capture, _ask, _upload_docx, client, make_docx,  # noqa: F401
                                 matter)

META_Q = ("Provide the document ID, case ID, original filename, MIME type, upload timestamp, storage reference, upload "
          "status, extraction status, indexing status, page count and error details for every uploaded document.")


# ── 1–2. Complete metadata, original file names ───────────────────────────────
def test_metadata_question_returns_every_field_from_the_records(client, matter, monkeypatch):
    cid, docs = matter
    cap = Capture(monkeypatch, plan={"intent": "research", "query": "x"})
    _, sources, text, done = _ask(client, cid, META_Q)
    assert done["meta"]["intent"] == "inventory" and cap.messages == [] and sources == []   # no model, no search
    rows = {r["id"]: r for r in db.conn().execute("SELECT id, case_id, filename, path, created_at, pages FROM documents "
                                                  "WHERE case_id=?", (cid,))}
    assert len(rows) == 3
    for name, d in docs.items():
        r = rows[d["id"]]
        for value in (d["id"], cid, name, r["path"], r["created_at"], DOCX_MIME):
            assert value in text, (name, value)
        assert r["path"].endswith(f"{d['id']}.docx") and f"`{d['id']}.docx`" in text   # stored name ≠ original name
    assert text.count("Error details: none") == 3
    assert text.count("server time, UTC") == 3 and "recorded at upload" in text
    assert text.count("Verified from the records") == 3 and "✓ checked" in text


def test_original_filename_is_kept_exactly_even_when_the_safe_name_differs(client):
    cid = _case(client, "Names")
    original = "Écrit #1 (draft).DOCX"
    r = client.post(f"/api/cases/{cid}/documents", files={"file": (original, make_docx(["A short note dated 1 June 2024."]),
                                                                   DOCX_MIME)})
    assert r.status_code == 200, r.text
    from test_api import _wait_ready
    d = _wait_ready(client, r.json()["id"])
    assert d["filename"] != original                             # the internal safe name changed characters …
    inv = client.get(f"/api/cases/{cid}/inventory").json()["documents"][0]
    assert inv["original_filename"] == original and inv["filename"] == original   # … the original is what is shown
    assert inv["stored_filename"] == f"{d['id']}.docx"
    hits, _ = __import__("nyaya.retrieval", fromlist=["search"]).search("short note", scope="case", case_id=cid)
    assert hits and hits[0].filename == original and hits[0].citation().startswith(original)


# ── 3. Status is verified, not assumed ───────────────────────────────────────
def test_processing_status_is_verified_against_text_passages_and_index(client, matter):
    cid, docs = matter
    inv = {d["filename"]: d for d in client.get(f"/api/cases/{cid}/inventory").json()["documents"]}
    for name, d in inv.items():
        c = d["checks"]
        assert c["verified"] and c["extracted_text"] and c["extracted_chars"] > 50
        assert c["chunk_rows"] == c["chunk_rows_expected"] == c["chunks_with_embedding"] >= 1
        assert c["index_vectors"] == c["chunk_rows"] and c["index_matches_chunks"] and c["index_case_ok"]
        assert c["chunks_without_page"] == 0 and c["pages_within_document"] and c["chunks_cover_text"]
    assert inv["01_Sample_Divorce_Petition.docx"]["checks"]["extracted_pages"] == 2

    # Break each stage behind the status field's back: the inventory must notice.
    pet, aff, med = (docs[n]["id"] for n in FILES)
    with db.tx() as c:
        c.execute("DELETE FROM doc_derivatives WHERE doc_id=? AND kind='extracted'", (pet,))
        c.execute("DELETE FROM chunks WHERE id=(SELECT MIN(id) FROM chunks WHERE doc_id=?)", (aff,))
    index.remove_doc(med)
    inv = {d["filename"]: d for d in client.get(f"/api/cases/{cid}/inventory").json()["documents"]}
    p_, a_, m_ = (inv[n] for n in FILES)
    assert p_["stages"]["extraction"].startswith("failed") and "no extracted text" in " ".join(p_["checks"]["problems"])
    assert a_["stages"]["indexing"].startswith("failed") and "no passages (chunks) are stored" in " ".join(a_["checks"]["problems"])
    assert m_["stages"]["indexing"].startswith("failed") and "search index holds 0" in " ".join(m_["checks"]["problems"])
    _, _, text, _ = _ask(client, cid, "How many documents are uploaded in this case?")
    assert text.count("✗") == 3 and "no extracted text" in text


# ── 4. Dates across all documents ────────────────────────────────────────────
def test_dates_are_found_by_code_in_every_document_with_pages_and_repeats(client, matter, monkeypatch):
    cid, _ = matter
    cap = Capture(monkeypatch, plan={"intent": "research", "query": "dates"})
    _, sources, text, done = _ask(client, cid, "List all important dates across all the uploaded documents")
    assert done["meta"]["intent"] == "analyze_document" and done["meta"]["collection_task"] == "timeline"
    assert len(sources) == 3 and "DATES FOUND BY CODE" in cap.user
    check = done["meta"]["date_check"]
    assert check["dates"] == 6 and check["repeated"] == 1          # 3 January 2023 is in the petition and the affidavit
    # The fake model's answer mentions no date: the code table lists them all and says which were left out.
    assert "Date check" in text and "Not mentioned in the answer above" in text
    assert "| 3 January 2023 | event | [1] `01_Sample_Divorce_Petition.docx` p. 1; [2] `02_Sample_Petitioner_Affidavit.docx` " \
           "p. 1 | 2 (repeated across documents) |" in text
    assert "| 10 January 2023 | event | [3] `03_Sample_Mediation_Report.docx` p. 1 | 1 |" in text
    assert "| 5 March 2024 | procedural |" in text and "| 20 March 2024 | procedural |" in text


def test_date_finder_formats():
    found = [d.isoformat() for d, _ in datefind.find_dates(
        "on 12 February 2021, 3rd Jan. 2023, March 5, 2024, 20/03/2024, 2024-04-01 and 31/02/2024 (invalid)")]
    assert found == ["2021-02-12", "2023-01-03", "2024-03-05", "2024-03-20", "2024-04-01"]
    assert [(d.isoformat(), p) for d, p, _ in datefind.dates_by_page("[p. 1] on 1 May 2025\n[p. 2] and 2 June 2025")] == \
        [("2025-05-01", 1), ("2025-06-02", 2)]


# ── 5. Quotations ────────────────────────────────────────────────────────────
def test_a_paraphrase_in_quotation_marks_is_relabelled_and_a_verbatim_quote_is_kept(client, matter, monkeypatch):
    cid, _ = matter
    Capture(monkeypatch, plan={"intent": "analyze_document", "query": "q", "analysis": "custom"})
    reply = ('The report records: “the respondent denies all allegations of cruelty” [3] (p. 1). '
             'His position, in his words: "I never abused my wife and she left of her own choice" [3] (p. 1).')
    monkeypatch.setattr(llm, "stream", lambda messages, **kw: iter([reply]))
    ev, _, _, done = _ask(client, cid, "What was the respondent's exact written response to the petitioner's allegations?")
    final = [e for e in ev if e["type"] == "final"][-1]["text"]
    assert "“the respondent denies all allegations of cruelty”" in final                 # verbatim: kept
    assert '"I never abused my wife' not in final and guardrails.PARAPHRASE_NOTE in final  # invented: relabelled
    assert done["meta"]["quotes"] == {"checked": 2, "unverified": 1}
    chat_id = next(e for e in ev if e["type"] == "chat")["chat_id"]
    stored = client.get(f"/api/chats/{chat_id}").json()["messages"][-1]["content"]
    assert stored == final


def test_quote_check_handles_ellipsis_case_and_spacing():
    src = ["Respondent's version: the respondent denies all allegations of cruelty and states that the petitioner "
           "left the matrimonial home voluntarily."]
    ok, r = guardrails.check_quotes('He “denies all allegations … left the matrimonial home voluntarily”.', src)
    assert r["unverified"] == [] and "“" in ok
    bad, r = guardrails.check_quotes('He said "the petitioner was never mistreated at all".', src)
    assert r["unverified"] and guardrails.PARAPHRASE_NOTE in bad
    same, r = guardrails.check_quotes('a "short" label', src)
    assert same == 'a "short" label' and r["checked"] == 0


# ── 6. Page references ───────────────────────────────────────────────────────
def test_a_page_that_does_not_exist_is_flagged(client, matter, monkeypatch):
    cid, _ = matter
    Capture(monkeypatch, plan={"intent": "analyze_document", "query": "q", "analysis": "custom"})
    monkeypatch.setattr(llm, "stream", lambda messages, **kw: iter(["Mediation failed [3] (p. 4). Married [1] (p. 1)."]))
    ev, _, _, done = _ask(client, cid, "Compare all three documents")
    final = [e for e in ev if e["type"] == "final"][-1]["text"]
    assert "Citation check" in final and "[3] (p. 4) — the document has 1 page(s)" in final
    assert done["meta"]["page_check"] == ["[3] (p. 4) — the document has 1 page(s)"]


# ── 7. Missing information ───────────────────────────────────────────────────
def test_missing_information_reads_the_complete_collection_with_five_categories(client, matter, monkeypatch):
    cid, _ = matter
    cap = Capture(monkeypatch, plan={"intent": "research", "query": "missing"})
    _, sources, _, done = _ask(client, cid, "What information is missing from all the uploaded documents?")
    assert done["meta"]["collection_task"] == "missing" and done["meta"]["documents_read"] == 3 and len(sources) == 3
    system = cap.messages[-1][0]["content"]
    for heading in ("Available in the documents", "Not found in retrieved passages", "Absent from the complete collection",
                    "Cannot be verified (extraction or indexing problems)", "Conflicting information"):
        assert heading in system
    assert cap.user.count("searchable, verified") == 3          # category 4 rests on real checks


# ── 8. Isolation ─────────────────────────────────────────────────────────────
def test_inventory_counts_match_the_database_for_each_matter(client, matter):
    cid, _ = matter
    other = _case(client, "Second matter")
    _upload_docx(client, other, "Lease_2022.docx", ["Lease dated 1 June 2022 between A and B."])
    for case in (cid, other):
        n_db = db.conn().execute("SELECT COUNT(*) FROM documents WHERE case_id=? AND collection='case'", (case,)).fetchone()[0]
        inv = client.get(f"/api/cases/{case}/inventory").json()
        assert inv["count"] == n_db and all(d["case_id"] == case for d in inv["documents"])
    a_ids = {d["id"] for d in client.get(f"/api/cases/{cid}/inventory").json()["documents"]}
    b_ids = {d["id"] for d in client.get(f"/api/cases/{other}/inventory").json()["documents"]}
    assert not a_ids & b_ids


def test_rules():
    assert intents.inventory_question(META_Q) and intents.inventory_detail(META_Q)
    assert not intents.inventory_detail("How many documents are uploaded?")
    assert intents.collection_task("List all important dates across all the uploaded documents") == "timeline"
    assert intents.collection_task("What information is missing from the case file?") == "missing"
    assert intents.collection_task("Compare the three documents") == "compare"
    assert intents.collection_task("What was the respondent's exact written response?") == "versions"
    assert intents.collection_task("What is the punishment for cheating under BNS 318?") is None
    assert agent.STATUS_WORD["ready"] == "searchable"
