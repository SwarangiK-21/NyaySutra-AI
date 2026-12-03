"""Document Analysis, third round: who authored each document (roles), the respondent's position vs a formal reply,
evidence categories, inconsistency categories, section-level citations, kinds of dates, consistency between questions
and the research path sharing the same facts (offline: fake embeddings and LLM).

The fixture mirrors the structure of the real test files: numbered section headings, a signature block with the
document's own date, and a mediator's report with "1. Petitioner's position…" / "2. Respondent's position…"."""
import pytest

from nyaya import docfacts, guardrails, intents, llm
from test_api import _case
from test_case_documents import Capture, _ask, _upload_docx, client  # noqa: F401

PETITION = [
    "Sample Petition for Dissolution of Marriage", "IN THE FAMILY COURT AT PUNE",
    "Petitioner: Tanaya Phatangare. Respondent: Shravan Raut.",
    "1. Particulars stated by the petitioner", "Date of marriage: 12 February 2021",
    "Date of separation (as alleged): 1 May 2025",
    "2. Brief facts and allegations",
    "The petitioner states that the marriage was solemnised on 12 February 2021 in Pune.",
    "She alleges that on 18 March 2025 the respondent used insulting language.",
    "She further alleges that on 20 April 2025 another dispute occurred after a family gathering.",
    "Relatives attempted mediation between the families but there was no reconciliation.",
    "3. Relief requested", "The petitioner requests a decree for dissolution of marriage.",
    "Place: Pune", "Date: 15 October 2026"]
AFFIDAVIT = [
    "Sample Affidavit of the Petitioner", "AFFIDAVIT",
    "1. I am the petitioner in the accompanying petition and I am acquainted with the facts.",
    "2. I state that the parties have been living separately since 1 May 2025.",
    "3. I allege that an argument involving insulting language occurred on 18 March 2025.",
    "Place: Pune", "Date: 15 October 2026"]
MEDIATION = [
    "Sample Mediation Non-Settlement Report", "MEDIATION SESSION DETAILS",
    "Referral date: 28 October 2026", "Session 1: 5 November 2026", "Session 2: 19 November 2026",
    "1. Petitioner's position as recorded for this exercise",
    "She referred to the incidents she says occurred on 18 March 2025 and 20 April 2025.",
    "2. Respondent's position as recorded for this exercise",
    "The respondent denied using insulting language or subjecting the petitioner to cruelty. He stated that the "
    "disagreements were mutual and that the incident on 20 April 2025 was a verbal disagreement after a family gathering.",
    "3. Discussion and outcome", "The mediation process concluded without settlement on 19 November 2026.",
    "Place: Pune", "Date: 19 November 2026"]
FILES = {"01_Sample_Divorce_Petition.docx": PETITION, "02_Sample_Petitioner_Affidavit.docx": AFFIDAVIT,
         "03_Sample_Mediation_Report.docx": MEDIATION}
RESPONSE_VERBATIM = ("The respondent denied using insulting language or subjecting the petitioner to cruelty. He stated "
                     "that the disagreements were mutual")


@pytest.fixture
def matter(client):
    cid = _case(client, "Tanaya Phatangare vs. Shravan Raut")
    for name, lines in FILES.items():
        _upload_docx(client, cid, name, lines)
    return cid


def _final(ev):
    fin = [e for e in ev if e["type"] == "final"]
    return fin[-1]["text"] if fin else "".join(e.get("text", "") for e in ev if e["type"] == "token")


# ── Roles, sections, kinds of dates ───────────────────────────────────────────
def test_roles_are_established_by_code_from_title_lines():
    page = lambda lines: "[p. 1] " + "\n".join(lines)
    assert docfacts.classify_role(page(PETITION), "01_Sample_Divorce_Petition.docx") == "petitioner_pleading"
    assert docfacts.classify_role(page(AFFIDAVIT), "02_x.docx") == "petitioner_affidavit"
    assert docfacts.classify_role(page(MEDIATION), "03_x.docx") == "mediator_report"
    assert docfacts.classify_role(page(["WRITTEN STATEMENT ON BEHALF OF THE RESPONDENT", "1. The respondent denies…"]),
                                  "ws.docx") == "respondent_reply"
    assert docfacts.classify_role(page(["AFFIDAVIT OF THE RESPONDENT", "I am the respondent."]), "a.docx") == \
        "respondent_affidavit"
    assert docfacts.classify_role(page(["IN THE FAMILY COURT AT PUNE", "JUDGMENT", "Coram: X", "It is hereby ordered…"]),
                                  "order.pdf") == "court_order"
    # "mediation" in the body of a petition does not make it a mediator's report (PETITION mentions it).
    assert "mediation" in page(PETITION).lower()


def test_sections_and_date_kinds():
    text = "[p. 1] " + "\n".join(MEDIATION)
    assert [(s.number, s.heading) for s in docfacts.sections(text)] == [
        ("1", "Petitioner's position as recorded for this exercise"), ("2", "Respondent's position as recorded for this exercise"),
        ("3", "Discussion and outcome")]
    kinds = {(m.date.isoformat(), m.kind) for m in docfacts.date_mentions(text)}
    assert ("2026-10-28", "procedural") in kinds and ("2026-11-05", "procedural") in kinds
    assert ("2025-03-18", "event") in kinds and ("2025-04-20", "event") in kinds
    assert ("2026-11-19", "procedural") in kinds and ("2026-11-19", "document date") in kinds
    pet = docfacts.date_mentions("[p. 1] " + "\n".join(PETITION))
    assert [m.kind for m in pet if m.date.isoformat() == "2026-10-15"] == ["document date"]
    assert any(m.section.startswith("§2") and m.date.isoformat() == "2025-03-18" for m in pet)
    # Numbered allegations ending with a full stop are paragraphs, not section headings.
    assert docfacts.sections("[p. 1] " + "\n".join(AFFIDAVIT)) == []


# ── The respondent's position vs a formal reply ───────────────────────────────
def test_respondent_position_is_identified_as_mediator_recorded_not_a_reply(client, matter, monkeypatch):
    cap = Capture(monkeypatch, plan={"intent": "research", "query": "x"})
    ev, sources, _, done = _ask(client, matter, "What was the respondent's exact written response to the petitioner's "
                                                "allegations?")
    text = _final(ev)
    assert done["meta"]["collection_task"] == "versions" and done["meta"]["documents_read"] == 3
    assert text.startswith("> **On file (checked by code):** No respondent-authored document is on file")
    assert "recorded by the mediator in [3] `03_Sample_Mediation_Report.docx` p. 1, §2" in text
    assert "not his own document and not a verbatim reply" in text and "No judicial findings are on file" in text
    assert {s["filename"]: s["role"] for s in sources} == {
        "01_Sample_Divorce_Petition.docx": "Petitioner's pleading",
        "02_Sample_Petitioner_Affidavit.docx": "Petitioner's affidavit",
        "03_Sample_Mediation_Report.docx": "Mediator's report"}
    assert "CASE FACT SHEET" in cap.user and "party responsible: the mediator" in cap.user


def test_a_formal_written_statement_changes_the_answer(client, matter, monkeypatch):
    _upload_docx(client, matter, "04_Respondent_Written_Statement.docx",
                 ["WRITTEN STATEMENT ON BEHALF OF THE RESPONDENT", "1. Response to the allegations",
                  "The respondent denies each allegation of cruelty made in the petition."])
    Capture(monkeypatch, plan={"intent": "research", "query": "x"})
    ev, *_ = _ask(client, matter, "What is the respondent's version?")
    text = _final(ev)
    assert "Respondent-authored documents on file: [4] `04_Respondent_Written_Statement.docx` " \
           "(Respondent's written statement / reply)" in text


def test_a_mediator_quote_presented_as_the_respondents_own_words_is_labelled(client, matter, monkeypatch):
    Capture(monkeypatch, plan={"intent": "research", "query": "x"})
    monkeypatch.setattr(llm, "stream", lambda m, **kw: iter([
        f"The respondent replied: “{RESPONSE_VERBATIM}” [3] (p. 1, §2).\n\n"
        f"The report records: “{RESPONSE_VERBATIM}” [3] (p. 1, §2)."]))
    ev, _, _, done = _ask(client, matter, "What did the respondent say in reply?")
    text = _final(ev)
    first, second = text.split("The report records:")
    assert "these are the words of the mediator's report `03_Sample_Mediation_Report.docx`" in first
    assert "these are the words" not in second              # attributed to the report: correct as written
    assert done["meta"]["attribution_check"] == 1


# ── Evidence classification: no findings without an order ───────────────────
def test_a_court_finding_is_flagged_when_no_order_is_on_file(client, matter, monkeypatch):
    Capture(monkeypatch, plan={"intent": "research", "query": "x"})
    monkeypatch.setattr(llm, "stream", lambda m, **kw: iter([
        "The court found that the respondent used insulting language [1] (p. 1, §2). "
        "No court has decided the allegations [3] (p. 1, §3)."]))
    ev, _, _, done = _ask(client, matter, "Compare all three documents")
    text = _final(ev)
    assert "Finding check" in text and "The court found that the respondent used insulting language" in text
    assert len(done["meta"]["finding_check"]) == 1          # the negated sentence is not flagged
    _upload_docx(client, matter, "05_Interim_Order.docx", ["IN THE FAMILY COURT AT PUNE", "INTERIM ORDER", "Coram: Judge X",
                                                           "It is hereby ordered that the parties attend counselling."])
    ev, *_ = _ask(client, matter, "Compare all three documents")
    assert "Finding check" not in _final(ev)                 # an order is now on file


def test_a_section_that_does_not_exist_is_flagged(client, matter, monkeypatch):
    Capture(monkeypatch, plan={"intent": "research", "query": "x"})
    monkeypatch.setattr(llm, "stream", lambda m, **kw: iter(["Mediation failed [3] (p. 1, §3). Denied [3] (p. 1, §7)."]))
    ev, _, _, done = _ask(client, matter, "Compare all three documents")
    assert done["meta"]["section_check"] == ["[3] §7 — that document has sections §1, §2, §3"]
    assert "Section check" in _final(ev) and "page_check" not in done["meta"]


# ── Inconsistency categories ─────────────────────────────────────────────────
def test_comparison_asks_for_the_five_inconsistency_categories(client, matter, monkeypatch):
    cap = Capture(monkeypatch, plan={"intent": "research", "query": "x"})
    _ask(client, matter, "Find inconsistencies between the documents")
    system = cap.messages[-1][0]["content"]
    for heading in ("Document-level factual contradictions", "Disputed factual accounts",
                    "Differences in interpretation or characterisation", "Missing or unverifiable information", "Omissions",
                    "Recorded statement", "Independently verified fact", "Judicial finding", "Supporting passage"):
        assert heading in system, heading


# ── Timelines ────────────────────────────────────────────────────────────────
def test_timeline_kinds_and_every_occurrence_on_request(client, matter, monkeypatch):
    Capture(monkeypatch, plan={"intent": "research", "query": "x"})
    ev, _, _, done = _ask(client, matter, "List all important dates across all the uploaded documents")
    text = _final(ev)
    assert "| 15 October 2026 | document date |" in text and "| 28 October 2026 | procedural |" in text
    assert "| 19 November 2026 | procedural, document date |" in text
    assert not done["meta"]["date_check"]["every"]
    ev, _, _, done = _ask(client, matter, "List every date including repeated dates, every occurrence")
    text = _final(ev)
    assert done["meta"]["date_check"]["every"] and "(every occurrence)" in text
    # 12 February 2021 appears twice in the petition and is kept twice.
    assert text.count("| 12 February 2021 | event | [1] `01_Sample_Divorce_Petition.docx` | 1 |") == 2


# ── Missing information never rests on one document ──────────────────────────
def test_missing_information_about_one_named_document_still_reads_all(client, matter, monkeypatch):
    Capture(monkeypatch, plan={"intent": "analyze_document", "query": "missing", "analysis": "custom"})
    _, sources, _, done = _ask(client, matter, "What information is missing from the affidavit?", scope="case")
    assert done["meta"]["documents_read"] == 3 and len(sources) == 3
    # Live: the planner tagged the affidavit itself ([D2]) — that must not narrow the read to one document.
    cap = Capture(monkeypatch, plan={"intent": "analyze_document", "query": "missing", "analysis": "custom", "doc_ref": 2})
    _, sources, _, done = _ask(client, matter, "What information is missing from the affidavit?", scope="case")
    assert done["meta"]["documents_read"] == 3 and len(sources) == 3
    assert done["meta"]["collection_task"] == "missing"
    assert done["meta"]["focus_documents"] == ["02_Sample_Petitioner_Affidavit.docx"]
    assert "QUESTION FOCUS" in cap.user and "check the other documents" in cap.user


# ── Consistency between questions and paths ──────────────────────────────────
def test_every_question_gets_the_same_fact_sheet(client, matter, monkeypatch):
    sheets = []
    for q in ("What is the respondent's version?", "What information is missing from the documents?",
              "List all important dates across all the uploaded documents", "Compare the three documents"):
        cap = Capture(monkeypatch, plan={"intent": "research", "query": "x"})
        _ask(client, matter, q)
        u = cap.user
        sheets.append(u[u.index("CASE FACT SHEET"):u.index("DOCUMENTS (")])
    assert len(set(sheets)) == 1
    # A legal research question about the same matter gets the same facts.
    cap = Capture(monkeypatch, plan={"intent": "research", "query": "cruelty Hindu Marriage Act"})
    _ask(client, matter, "Given the respondent's version, does his denial matter under the Hindu Marriage Act?")
    assert sheets[0].strip() in cap.user


def test_rules():
    assert intents.wants_every_occurrence("List every date including repeated dates")
    assert not intents.wants_every_occurrence("List all important dates")
    assert guardrails.finding_claims("The court held that X. The court has not decided Y.") == ["The court held that X."]
    assert guardrails.check_section_citations("[1] (p. 2, §4)", {1: {"1", "2"}}) == \
        ["[1] §4 — that document has sections §1, §2"]
