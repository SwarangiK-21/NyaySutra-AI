"""Multi-document case files: inventory from the database, whole-case retrieval and analysis, source attribution,
DOCX page numbers, stage-by-stage failure tracking and isolation between matters (offline: fake embeddings and LLM).

The fixture case is the one from the bug report: a divorce petition, the petitioner's affidavit and a mediation report
uploaded to one matter. Before the fix, "list all dates" read only one document, the mediation report was labelled a
judgment, every DOCX citation said p. 1 and "how many documents" was answered by the model from search results."""
import io
import json

import docx
import pytest
from docx.enum.text import WD_BREAK
from fastapi.testclient import TestClient

from nyaya import agent, db, embeddings, ingest, intents, llm, retrieval, security
from nyaya.server import app
from test_api import _case, _events, _wait_ready

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
FILES = {
    "01_Sample_Divorce_Petition.docx": [
        "IN THE FAMILY COURT AT PUNE. Petition for divorce under Section 13(1)(ia) of the Hindu Marriage Act, 1955.",
        "Petitioner: Meera Joshi (wife). Respondent: Rohan Joshi (husband).",
        "1. The parties were married on 12 May 2018 at Pune.",
        "2. The respondent subjected the petitioner to cruelty, including repeated verbal abuse.",
        "3. The petitioner was forced to leave the matrimonial home on 3 January 2023.", "<PAGE>",
        "4. Since then the parties have lived separately.",
        "PRAYER: dissolve the marriage and award permanent alimony of Rs 25,00,000."],
    "02_Sample_Petitioner_Affidavit.docx": [
        "AFFIDAVIT OF THE PETITIONER. I, Meera Joshi, affirm at Pune on 15 February 2024:",
        "The contents of the divorce petition are true.",
        "I left the matrimonial home on 3 January 2023 after the respondent's abuse.",
        "The respondent's monthly income is Rs 1,20,000."],
    "03_Sample_Mediation_Report.docx": [
        "REPORT OF THE MEDIATOR, Family Court Mediation Centre, Pune.",
        "Mediation sessions were held on 5 March 2024 and 20 March 2024.",
        "Respondent's version: the respondent denies all allegations of cruelty and states that the petitioner left "
        "the matrimonial home voluntarily on 10 January 2023 to live with her parents.",
        "The respondent is willing to resume cohabitation.",
        "Outcome: mediation failed; no settlement was reached. The matter is referred back to the court."],
}


def make_docx(lines: list[str]) -> bytes:
    d = docx.Document()
    for ln in lines:
        if ln == "<PAGE>":
            d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        else:
            d.add_paragraph(ln)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


@pytest.fixture
def client(fresh_db):
    # These tests upload and ask a lot from one address: start and leave the per-IP rate limits clean.
    security.limiter._hits.clear()
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        s = c.get("/api/session").json()
        c.headers.update({"X-Nyaya-CSRF": s["csrf"]})
        yield c
    security.limiter._hits.clear()


def _upload_docx(client, cid, name, lines):
    r = client.post(f"/api/cases/{cid}/documents", files={"file": (name, make_docx(lines), DOCX_MIME)})
    assert r.status_code == 200, r.text
    return _wait_ready(client, r.json()["id"])


@pytest.fixture
def matter(client):
    cid = _case(client, "Joshi v Joshi")
    docs = {name: _upload_docx(client, cid, name, lines) for name, lines in FILES.items()}
    return cid, docs


class Capture:
    """Records the messages the answer model receives (the fake LLM in conftest keeps only 60 characters)."""

    def __init__(self, monkeypatch, plan: dict | None = None):
        self.messages: list[list[dict]] = []
        self.planned = 0
        monkeypatch.setattr(llm, "stream", self._stream)
        if plan is not None:
            def chat_json(messages, **kw):
                if kw.get("info") is not None:
                    kw["info"]["ok"] = True
                if "audit" in messages[-1]["content"].lower():
                    return {"grounded": True, "unsupported": []}
                self.planned += 1
                return dict(plan)
            monkeypatch.setattr(llm, "chat_json", chat_json)

    def _stream(self, messages, **kw):
        self.messages.append(messages)
        yield "Answer [1]."

    @property
    def user(self) -> str:
        return self.messages[-1][-1]["content"] if self.messages else ""


def _ask(client, cid, message, scope="all", **extra):
    ev = _events(client.post("/api/chat", json={"message": message, "case_id": cid, "scope": scope, **extra}))
    sources = ([e for e in ev if e["type"] == "sources"] or [{"items": []}])[-1]["items"]
    text = "".join(e.get("text", "") for e in ev if e["type"] == "token")
    done = [e for e in ev if e["type"] == "done"][-1]
    return ev, sources, text, done


# ── 1. Upload, metadata and inventory ────────────────────────────────────────
def test_three_docx_files_are_stored_extracted_and_indexed_with_their_metadata(client, matter):
    cid, docs = matter
    inv = client.get(f"/api/cases/{cid}/inventory").json()
    assert inv["count"] == 3 and inv["searchable"] == 3
    assert [d["filename"] for d in inv["documents"]] == list(FILES)          # exact names, upload order
    assert len({d["id"] for d in inv["documents"]}) == 3                    # unique ids
    for d in inv["documents"]:
        assert d["case_id"] == cid and d["extension"] == "DOCX"
        assert d["mime"] == DOCX_MIME and d["uploaded_at"]
        assert d["stages"] == {"upload": "done", "extraction": "done", "indexing": "done"}
        assert d["passages"] >= 1 and d["error"] is None
    by_name = {d["filename"]: d for d in inv["documents"]}
    assert by_name["01_Sample_Divorce_Petition.docx"]["pages"] == 2          # the Word page break is kept
    # A mediator's report is not a judgment: labelling it one would turn a party's statement into a "finding".
    assert by_name["03_Sample_Mediation_Report.docx"]["doc_type"] != "judgment"
    # Every chunk keeps its document, case (through the document) and page.
    rows = db.conn().execute("SELECT c.id, c.doc_id, c.page_start, d.case_id, d.filename FROM chunks c "
                             "JOIN documents d ON d.id=c.doc_id WHERE d.case_id=?", (cid,)).fetchall()
    assert {r["filename"] for r in rows} == set(FILES) and all(r["page_start"] for r in rows)


def test_inventory_question_is_answered_from_the_database_not_the_model(client, matter, monkeypatch):
    cid, _ = matter
    cap = Capture(monkeypatch, plan={"intent": "research", "query": "x"})
    for q in ("How many documents are uploaded in this case?", "List the uploaded documents",
              "Are all the documents indexed?", "इस केस में कितने दस्तावेज़ हैं?"):
        ev, sources, text, done = _ask(client, cid, q)
        assert done["meta"]["intent"] == "inventory", q
        assert all(name in text for name in FILES), q
        assert sources == []                                  # no search, no passages
    assert cap.planned == 0 and cap.messages == []            # neither the planner nor the answer model was asked
    _, _, text, _ = _ask(client, cid, "How many documents are uploaded in this case?")
    assert "3 document(s)" in text and "searchable" in text


def test_planner_inventory_intent_and_empty_case(client, matter, monkeypatch):
    cid, _ = matter
    Capture(monkeypatch, plan={"intent": "inventory", "query": "documents"})
    _, _, text, done = _ask(client, cid, "Which papers do we have for the Joshi matter?")
    assert done["meta"]["intent"] == "inventory" and "02_Sample_Petitioner_Affidavit.docx" in text
    empty = _case(client, "Empty matter")
    _, _, text, _ = _ask(client, empty, "How many documents are uploaded in this case?")
    assert "no documents" in text.lower()
    _, _, text, _ = _ask(client, None, "How many documents are uploaded in this case?")
    assert "no matter is selected" in text.lower()


# ── 2. Whole-case questions see every document ───────────────────────────────
def test_comparison_reads_all_three_documents_in_full_even_when_the_planner_says_research(client, matter, monkeypatch):
    cid, docs = matter
    # The planner's choice does not matter: a comparison is a whole-collection task decided by code.
    cap = Capture(monkeypatch, plan={"intent": "research", "query": "compare the petitioner's and the respondent's versions"})
    _, sources, _, done = _ask(client, cid, "Compare the petitioner's and the respondent's versions in the case documents")
    assert done["meta"]["intent"] == "analyze_document" and done["meta"]["collection_task"] == "compare"
    assert done["meta"]["documents_read"] == 3 and [s["filename"] for s in sources] == list(FILES)
    for name, lines in FILES.items():                          # the FULL text of every document reaches the model
        assert all(ln in cap.user for ln in lines if ln != "<PAGE>"), name
    assert "DOCUMENT INVENTORY" in cap.user and cap.user.count('file "0') == 3
    system = cap.messages[-1][0]["content"]
    for heading in ("Document-level factual contradictions", "Disputed factual accounts",
                    "Differences in interpretation or characterisation", "Missing or unverifiable information", "Omissions"):
        assert heading in system, heading
    for s in sources:                                          # sources resolve to real documents
        assert s["doc_id"] == docs[s["filename"]]["id"] and s["citation"] == s["filename"]


def test_research_passages_carry_file_name_document_id_and_page(client, matter, monkeypatch):
    cid, docs = matter
    cap = Capture(monkeypatch, plan={"intent": "research", "query": "cruelty Hindu Marriage Act"})
    _, sources, _, done = _ask(client, cid, "Given the respondent's version, does his denial of cruelty matter under the Hindu Marriage Act?")
    assert done["meta"]["intent"] == "research" and done["meta"]["coverage"]["covered"] == 3
    assert "file: 03_Sample_Mediation_Report.docx" in cap.user and "denies all allegations of cruelty" in cap.user
    assert f"document id: {docs['03_Sample_Mediation_Report.docx']['id']}" in cap.user
    for s in (s for s in sources if s["collection"] == "case"):
        assert s["doc_id"] == docs[s["filename"]]["id"] and s["page"] >= 1 and s["citation"].startswith(s["filename"])


def test_respondent_version_comes_from_the_mediation_report(client, matter, monkeypatch):
    cid, _ = matter
    cap = Capture(monkeypatch, plan={"intent": "research", "query": "respondent's version"})
    _, sources, _, _ = _ask(client, cid, "What is the respondent's version?", scope="case")
    assert "03_Sample_Mediation_Report.docx" in {s["filename"] for s in sources}
    assert "voluntarily on 10 January 2023" in cap.user


def test_whole_case_analysis_reads_every_document_in_full(client, matter, monkeypatch):
    cid, _ = matter
    cap = Capture(monkeypatch, plan={"intent": "analyze_document", "query": "dates", "analysis": "timeline"})
    _, sources, _, done = _ask(client, cid, "List all dates from all the case documents", scope="case")
    assert [s["filename"] for s in sources] == list(FILES)     # before the fix: one document only
    assert done["meta"]["documents_read"] == 3
    for date in ("12 May 2018", "3 January 2023", "15 February 2024", "10 January 2023", "20 March 2024"):
        assert date in cap.user, date
    assert "ANALYSE ALL the documents" not in cap.user and "full text" in cap.user
    assert "[p. 2]" in cap.user                               # page 2 of the petition is marked
    system = cap.messages[-1][0]["content"]
    assert "Conflicts between documents" in system and "Judicial finding" in system and "Recorded statement" in system
    assert "CASE FACT SHEET" in cap.user and "No judicial findings are on file" in cap.user


@pytest.mark.parametrize("message", ["Find contradictions between the documents", "What information is missing from the case file?",
                                     "Compare all three documents", "Summarise the case documents"])
def test_collection_wide_analysis_requests_cover_all_documents(client, matter, monkeypatch, message):
    cid, _ = matter
    Capture(monkeypatch, plan={"intent": "analyze_document", "query": message, "analysis": "custom"})
    _, sources, _, _ = _ask(client, cid, message, scope="case")
    assert len(sources) == 3


def test_a_named_document_is_analysed_alone(client, matter, monkeypatch):
    cid, docs = matter
    cap = Capture(monkeypatch, plan={"intent": "analyze_document", "query": "summary", "analysis": "summary"})
    _, sources, _, _ = _ask(client, cid, "Summarise the affidavit", scope="case")
    assert [s["filename"] for s in sources] == ["02_Sample_Petitioner_Affidavit.docx"]
    assert "Mediation" not in cap.user
    # The focus selector (one chosen document) still reads exactly that document.
    _, sources, _, _ = _ask(client, cid, "Summarise this", scope="case",
                            doc_id=docs["03_Sample_Mediation_Report.docx"]["id"], task="summary")
    assert [s["filename"] for s in sources] == ["03_Sample_Mediation_Report.docx"]


def test_party_words_do_not_narrow_the_analysis_to_one_document(client, matter, monkeypatch):
    cid, _ = matter
    Capture(monkeypatch, plan={"intent": "analyze_document", "query": "versions", "analysis": "custom"})
    _, sources, _, _ = _ask(client, cid, "Give me the petitioner's and the respondent's versions from our documents",
                            scope="case")
    assert len(sources) == 3            # "petitioner's" is a party, not the "Petitioner Affidavit"


def test_applying_an_act_to_the_case_papers_uses_research_over_every_document(client, matter, monkeypatch):
    cid, _ = matter
    cap = Capture(monkeypatch, plan={"intent": "analyze_document", "query": "cruelty under Hindu Marriage Act 1955",
                                     "analysis": "custom"})
    _, sources, _, done = _ask(client, cid, "Given the petitioner's and the respondent's versions, does the denial defeat "
                                            "the cruelty ground under Section 13(1)(ia) of the Hindu Marriage Act?")
    assert done["meta"]["intent"] == "research"
    assert {s["filename"] for s in sources if s["collection"] == "case"} == set(FILES)
    assert "file: 03_Sample_Mediation_Report.docx" in cap.user


def test_coverage_holds_when_one_long_document_would_win_every_seat(client, matter):
    cid, _ = matter
    long_text = ("Cruelty and dates and versions of the petitioner and the respondent. " * 40 + "\n\n") * 12
    r = client.post(f"/api/cases/{cid}/documents",
                    files={"file": ("04_Long_Notes.txt", long_text.encode(), "text/plain")})
    _wait_ready(client, r.json()["id"])
    q = "dates versions cruelty petitioner respondent"
    plain, _ = retrieval.search(q, scope="case", case_id=cid)
    covered, diag = retrieval.search(q, scope="case", case_id=cid, cover_case=True)
    assert diag["coverage"]["covered"] == diag["coverage"]["documents"] == 4
    assert {h.filename for h in covered} >= set(FILES) | {"04_Long_Notes.txt"}
    assert len({h.doc_id for h in covered}) >= len({h.doc_id for h in plain})


# ── 3. Page numbers ──────────────────────────────────────────────────────────
def test_docx_page_breaks_give_real_page_numbers(client, matter):
    cid, docs = matter
    doc_id = docs["01_Sample_Divorce_Petition.docx"]["id"]
    p1, p2 = ingest.page_text(doc_id).split("[p. 2]")
    assert "married on 12 May 2018" in p1 and "Since then the parties have lived separately" in p2
    chunks, _ = ingest.document_text(doc_id)          # a passage running across the break carries its page range
    assert any(pe == 2 for ps, pe, t in chunks if "Since then" in t)


# ── 4. Failures are tracked by stage, never silently ignored ──────────────────
def test_rejected_upload_creates_no_document(client):
    cid = _case(client, "Rejected upload")
    r = client.post(f"/api/cases/{cid}/documents", files={"file": ("bad.docx", b"MZ not a word file", DOCX_MIME)})
    assert r.status_code == 415
    assert client.get(f"/api/cases/{cid}/inventory").json()["count"] == 0


def test_extraction_and_indexing_failures_are_recorded_separately(client, monkeypatch, tmp_path):
    cid = _case(client, "Failures")
    # Extraction failure: a ZIP that is not a Word document.
    import zipfile
    bad = tmp_path / "broken.docx"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
    d1, _ = ingest.register(bad, collection="case", case_id=cid, doc_type=None, title=None, filename="broken.docx")
    ingest.process(d1["id"])
    # Indexing failure: text is extracted, the embedding step breaks.
    ok = tmp_path / "notes.txt"
    ok.write_text("The respondent was served on 1 April 2024.", encoding="utf-8")
    d2, _ = ingest.register(ok, collection="case", case_id=cid, doc_type=None, title=None, filename="notes.txt")

    def boom(*a, **k):
        raise RuntimeError("embedding model unavailable")
    monkeypatch.setattr(embeddings, "embed_passages", boom)
    ingest.process(d2["id"])
    inv = {d["filename"]: d for d in client.get(f"/api/cases/{cid}/inventory").json()["documents"]}
    assert inv["broken.docx"]["stages"] == {"upload": "done", "extraction": "failed", "indexing": "not started"}
    assert inv["broken.docx"]["error"]
    assert inv["notes.txt"]["stages"] == {"upload": "done", "extraction": "done", "indexing": "failed"}
    assert inv["notes.txt"]["status"] == "failed" and inv["notes.txt"]["error"]
    text = agent._inventory_answer(cid, list(inv.values()), "en")
    assert "Not searchable" in text and "broken.docx" in text and "notes.txt" in text
    assert retrieval.search("respondent served", scope="case", case_id=cid)[0] == []   # failed files never answer


def test_inventory_failure_is_reported_not_guessed(client, matter, monkeypatch):
    cid, _ = matter

    def broken(case_id):
        raise RuntimeError("database unavailable")
    monkeypatch.setattr(ingest, "case_inventory", broken)
    _, _, text, done = _ask(client, cid, "How many documents are uploaded in this case?")
    assert "could not be read" in text and not any(name in text for name in FILES)


# ── 5. Isolation between matters ─────────────────────────────────────────────
def test_matters_stay_isolated_and_switching_matter_starts_a_new_chat(client, matter, monkeypatch):
    cid, _ = matter
    other = _case(client, "Other matter")
    _upload_docx(client, other, "Other_Lease.docx", ["LEASE between A and B dated 1 June 2022. Rent Rs 40,000."])
    assert [d["filename"] for d in client.get(f"/api/cases/{other}/inventory").json()["documents"]] == ["Other_Lease.docx"]
    hits, diag = retrieval.search("respondent cruelty dates", scope="case", case_id=other, cover_case=True)
    assert {h.filename for h in hits} <= {"Other_Lease.docx"} and diag["coverage"]["documents"] == 1
    cap = Capture(monkeypatch, plan={"intent": "analyze_document", "query": "dates", "analysis": "timeline"})
    ev, sources, _, _ = _ask(client, cid, "List all dates from all the case documents", scope="case")
    assert "Other_Lease.docx" not in {s["filename"] for s in sources} and "Rent Rs 40,000" not in cap.user
    chat_a = next(e for e in ev if e["type"] == "chat")["chat_id"]
    ev2, _, text, _ = _ask(client, other, "How many documents are uploaded in this case?", chat_id=chat_a)
    chat_b = next(e for e in ev2 if e["type"] == "chat")["chat_id"]
    assert chat_b != chat_a                                    # a chat never carries one matter into another
    assert "Other_Lease.docx" in text and "01_Sample_Divorce_Petition.docx" not in text


# ── 6. Rules ─────────────────────────────────────────────────────────────────
def test_inventory_and_case_wide_rules():
    yes = ["How many documents are uploaded?", "how many files are in this case", "List the documents",
           "Which documents are uploaded in this case?", "What are the file names?", "Are all the documents indexed?",
           "status of the uploaded files", "इस केस में कितने दस्तावेज़ हैं"]
    no = ["Which documents mention cruelty?", "Summarise the documents", "Compare all three documents",
          "What does the affidavit say about income?", "Is the security deposit refundable?", "List all dates in the documents"]
    assert all(intents.inventory_question(q) for q in yes), [q for q in yes if not intents.inventory_question(q)]
    assert not any(intents.inventory_question(q) for q in no), [q for q in no if intents.inventory_question(q)]
    assert intents.case_wide("Compare the documents") and intents.case_wide("What is the respondent's version?")
    assert intents.case_wide("List all dates") and not intents.case_wide("Punishment for cheating under BNS 318")
    docs = [{"title": "01 Sample Divorce Petition", "filename": "01_Sample_Divorce_Petition.docx"},
            {"title": "02 Sample Petitioner Affidavit", "filename": "02_Sample_Petitioner_Affidavit.docx"},
            {"title": "03 Sample Mediation Report", "filename": "03_Sample_Mediation_Report.docx"}]
    assert [d["filename"] for d in intents.named_documents("summarise the petition", docs)] == ["01_Sample_Divorce_Petition.docx"]
    assert len(intents.named_documents("summarise the affidavit and the mediation report", docs)) == 2
