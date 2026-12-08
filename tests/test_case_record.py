"""Centralized case record, cross-module consistency validator, statute and judgment verification (offline).

Adversarial cases from the accuracy specification: missing respondent reply, conflicting marriage dates, missing
marriage certificate, unauthenticated affidavit, fictional case number, invented hearing date, outdated provision,
fake judgment citation, scanned / incomplete documents, contradictory statements — and "no contradiction" stated
when there is none. The record, validator and checks are code: these tests need no model."""
import pytest

from nyaya import caserecord, drafting, intents, judgmentcheck, judgments, lawcheck, library, llm, validator
from test_case_documents import Capture, _ask, _upload_docx, client  # noqa: F401
from test_document_analysis import matter  # noqa: F401  (Tanaya Phatangare v. Shravan Raut, three documents)


def _page(lines: list[str], page: int = 1) -> str:
    return f"[p. {page}] " + "\n".join(lines)


PETITION = _page([
    "Sample Petition for Dissolution of Marriage", "IN THE FAMILY COURT AT PUNE",
    "Petitioner | Tanaya Phatangare", "Respondent | Shravan Raut",
    "1. Particulars stated by the petitioner",
    "The petitioner states that the marriage was solemnised on 12 February 2021 in Pune.",
    "The parties have been living separately since 1 May 2025.",
    "2. Evidence", "The marriage certificate is not attached to this sample.",
    "She alleges that on 18 March 2025 the respondent used insulting language.",
    "Signature of Petitioner: ____________", "Place: Pune", "Date: 15 October 2026"])
AFFIDAVIT = _page([
    "Sample Affidavit of the Petitioner", "AFFIDAVIT",
    "1. I am the petitioner in the accompanying petition and I am acquainted with the facts.",
    "2. I state that the parties have been living separately since 1 May 2025.",
    "This sample is fictional and for software testing only.",
    "No oath has actually been administered and no notary or court official has authenticated this document.",
    "Deponent: ____________", "Place: Pune", "Date: 15 October 2026"])
MEDIATION = _page([
    "Sample Mediation Non-Settlement Report", "MEDIATION SESSION DETAILS", "Referral date: 28 October 2026",
    "1. Petitioner's position as recorded for this exercise",
    "She referred to the incidents she says occurred on 18 March 2025.",
    "2. Respondent's position as recorded for this exercise",
    "The respondent denied using insulting language. He stated that the disagreements were mutual.",
    "3. Discussion and outcome", "The mediation process concluded without settlement on 19 November 2026.",
    "Mediator: ____________"])

DOCS = [{"id": "d1", "filename": "01_Sample_Divorce_Petition.docx", "pages": 1, "doc_type": "auto"},
        {"id": "d2", "filename": "02_Sample_Petitioner_Affidavit.docx", "pages": 1, "doc_type": "auto"},
        {"id": "d3", "filename": "03_Sample_Mediation_Report.docx", "pages": 1, "doc_type": "auto"}]


@pytest.fixture
def rec():
    return caserecord.build(DOCS, [PETITION, AFFIDAVIT, MEDIATION])


# ── The record ────────────────────────────────────────────────────────────────
def test_record_establishes_roles_authentication_parties_and_missing_items(rec):
    auth = {d.filename: d.authentication for d in rec.documents}
    aff = auth["02_Sample_Petitioner_Affidavit.docx"]
    assert aff.key == "affidavit_not_established"                       # never "duly sworn"
    assert "No oath has actually been administered" in aff.evidence[0].line and aff.evidence[0].page == 1
    assert caserecord.AUTH["sample"] in aff.also
    assert auth["01_Sample_Divorce_Petition.docx"].key == "unsigned"
    names = caserecord.party_names(rec)
    assert names["petitioner"] == ["Tanaya Phatangare"] and names["respondent"] == ["Shravan Raut"]
    assert not rec.respondent_docs and not rec.has_orders
    topics = {m["topic"]: m["status"] for m in rec.missing}
    assert topics["A written statement / reply by the respondent"] == "absent"          # missing respondent reply
    assert topics["Marriage certificate or registration record"] == "referred, not attached"
    assert topics["Date of filing / presentation of the petition"] == "absent"
    assert any("marriage certificate" in p.text.lower() for p in rec.evidence_not_attached)
    assert rec.conflicts == []


def test_fact_sheet_says_filing_date_is_not_the_signature_date_and_no_case_number(rec):
    sheet = caserecord.fact_sheet(rec)
    assert "CASE NUMBER IN THE DOCUMENTS: not documented in any document — never invent one" in sheet
    assert "NOT stated in any document — a document's own signature date is not its filing date" in sheet
    assert "Affidavit with oath/attestation not established" in sheet
    assert "CONFLICTS FOUND BY CODE: none" in sheet


def test_conflicting_marriage_dates_are_shown_with_both_sources():
    other = AFFIDAVIT.replace("2. I state that", "2. I state that the marriage was solemnised on 12 March 2021. I state that")
    rec = caserecord.build(DOCS, [PETITION, other, MEDIATION])
    marriage = [c for c in rec.conflicts if "arriage" in c.topic]
    assert marriage and len(marriage[0].versions) == 2
    block = caserecord.status_block(rec)
    assert "**Conflicting sources**" in block and "01_Sample_Divorce_Petition.docx" in block \
        and "02_Sample_Petitioner_Affidavit.docx" in block
    # An answer that gives a third date for the marriage is flagged; both record dates are shown, none is chosen.
    issues = validator.validate("The petitioner and respondent were married on 12 January 2021.", rec)
    assert [i["kind"] for i in issues] == ["event_date"]                  # not reported twice as an unknown date
    assert "12 February 2021" in issues[0]["record"] and "12 March 2021" in issues[0]["record"]


def test_another_known_date_in_the_same_bullet_is_not_a_conflicting_event_date(rec):
    # From a live answer: the separation date and the filing date typed in the case details, in one bullet.
    text = ("- **Desertion — Section 13(1)(ib):** The provision requires two years before presentation of the petition. [1] "
            "The petitioner gives 1 May 2025 as the separation date, while the case details typed into the app give "
            "15 October 2026 as the filing date. [1] **Legal inference:** the period apart would be under two years. [1]")
    assert validator.validate(text, rec, allowed="filing date: 15 October 2026") == []
    # …but a different date written as the separation date still is.
    assert [i["kind"] for i in validator.validate("The parties separated on 15 October 2026.", rec)] == ["event_date"]


def test_a_precedents_own_history_is_not_this_cases_court_status(rec):
    # From a live answer about a Supreme Court judgment (source [5] is that judgment).
    text = ("The available passage describes a husband's divorce petition, a trial-court decree, and the High Court "
            "setting that decree aside; it says the appeal was allowed. [5]")
    assert validator.validate(text, rec, cite_roles={5: "judgment"}) == []
    assert [i["kind"] for i in validator.validate("The divorce decree was granted on 1 May 2025.", rec)] == ["court_status"]


def test_judgment_query_keeps_the_legal_issue_only():
    from nyaya import agent
    q = agent._JUDGMENT_WORDS.sub(" ", "Find Supreme Court and Bombay High Court judgments on mental cruelty as a "
                                       "ground for divorce, with paragraph numbers")
    assert "Bombay" not in q and "mental cruelty" in q and "divorce" in q


def test_a_legal_requirement_is_not_an_allegation_and_the_cause_title_is_not_a_judgment(rec):
    # From a live draft.
    req = "The statutory ground requires proof that the Respondent treated the Petitioner with cruelty after marriage. [1]"
    assert validator.validate(req, rec) == []
    title = "Tanaya Phatangare vs. Shravan Raut — petitioner-side brief."
    assert judgmentcheck.verify(title, fetch=False, own_parties=caserecord.own_parties(rec)) == []


def test_scanned_or_incomplete_document_is_labelled():
    rec = caserecord.build(DOCS[:1], [PETITION], quality={"d1": {"empty_pages": [2], "warnings": ["page 2 is blank"]}})
    a = rec.documents[0].authentication
    assert a.key == "incomplete" and "page 2 is blank" in a.note


# ── The validator ──────────────────────────────────────────────────────────────
def test_validator_flags_sworn_affidavit_fictional_case_number_invented_hearing_and_names(rec):
    text = ("The petitioner's duly sworn affidavit [2] supports the petition. Petition No. HMA/123/2026 is pending. "
            "The next hearing is listed on 12 January 2027. The respondent, Rahul Sharma, opposes it. "
            "The Family Court has granted interim maintenance.")
    kinds = {i["kind"]: i for i in validator.validate(text, rec)}
    assert {"affidavit", "case_number", "hearing_date", "party_name", "court_status"} <= set(kinds)
    assert kinds["hearing_date"]["severity"] == validator.CRITICAL
    out = validator.render(list(kinds.values()))
    assert "Consistency check against the case record" in out and "Nothing below was changed" in out


def test_validator_accepts_an_answer_that_follows_the_record(rec):
    text = ("The petitioner's affidavit [2] states that the parties have lived separately since 1 May 2025; the "
            "document itself says no oath was administered. The respondent's position appears only as recorded by "
            "the mediator [3]. No case number is stated in the documents.")
    assert validator.validate(text, rec, cite_roles={3: "mediator_report"}) == []
    assert "✓ Consistency check" in validator.render([])


def test_respondent_position_without_source_and_unlabelled_table_column(rec):
    text = ("The respondent states that the disagreements were mutual.\n\n"
            "| Issue | Petitioner's version | Respondent's version |\n|---|---|---|\n"
            "| Insulting language | Alleged on 18 March 2025 [1] | Denies it [2] |\n"
            "| Disagreements | — | Mutual, as recorded by the mediator [3] |")
    kinds = [i["kind"] for i in validator.validate(text, rec, cite_roles={3: "mediator_report"})]
    assert kinds.count("respondent_unsourced") == 1 and kinds.count("respondent_column") == 1


def test_allegation_presented_as_fact_is_flagged(rec):
    issues = validator.validate("It is proved that the respondent committed cruelty.", rec)
    assert [i["kind"] for i in issues] == ["allegation_as_fact"]
    assert validator.validate("The petitioner alleges that the respondent committed cruelty.", rec) == []


# ── Statutes ──────────────────────────────────────────────────────────────────
def _provision(text: str, title: str, repealed: bool = False):
    def lookup(act, section, max_chars=0):
        return {"found": True, "act_title": title, "label": section, "heading": section, "doc_id": "law1", "page": 7,
                "text": text, "pdf_url": "/api/documents/law1/file#page=7", "official_url": "https://www.indiacode.nic.in/x",
                "fetched_at": "2026-11-01T00:00:00", "repealed": repealed}
    return lookup


def test_outdated_provision_is_marked_repealed_with_its_replacement(monkeypatch):
    monkeypatch.setattr(library, "lookup_provision", _provision("498A. Husband or relative of husband …",
                                                                "The Indian Penal Code, 1860", repealed=True))
    monkeypatch.setattr(library, "act_meta", lambda t: {"jurisdiction": "Central"})
    refs = lawcheck.cited("Under Section 498A of the Indian Penal Code the conduct is an offence.")
    rows = lawcheck.verify(refs, live=False)
    out = lawcheck.render(rows)
    assert rows[0]["repealed"] and "Bharatiya Nyaya Sanhita, 2023" in out and "1 July 2024" in out
    assert "Date of legal verification" in out and "[library copy, p. 7](/api/documents/law1/file#page=7)" in out


def test_a_clause_missing_from_the_official_text_is_flagged(monkeypatch):
    monkeypatch.setattr(library, "lookup_provision", _provision("13. Divorce.—(1) … (ia) cruelty; (ib) desertion …",
                                                                "The Hindu Marriage Act, 1955"))
    monkeypatch.setattr(library, "act_meta", lambda t: {"jurisdiction": "Central"})
    rows = lawcheck.verify(lawcheck.cited("Section 13(1)(zz) of the Hindu Marriage Act"), live=False)
    assert rows[0]["sub_ok"] is False and "clause NOT found" in lawcheck.render(rows)


def test_desertion_period_is_not_computed_from_the_petition_date(rec, monkeypatch):
    text = ("13. Divorce.—(1) Any marriage … may … be dissolved … on the ground that the other party— (ia) has, after "
            "the solemnization of the marriage, treated the petitioner with cruelty; or (ib) has deserted the petitioner "
            "for a continuous period of not less than two years immediately preceding the presentation of the petition;")
    monkeypatch.setattr(library, "lookup_provision", _provision(text, "The Hindu Marriage Act, 1955"))
    out = lawcheck.hma_conditions("Is desertion available under the Hindu Marriage Act?", "", rec)
    assert "Cannot be determined" in out and "immediately preceding the presentation of the petition" in out


# ── Judgments ─────────────────────────────────────────────────────────────────
def test_fake_judgment_is_unavailable_high_court_is_labelled_and_a_real_one_exists(monkeypatch):
    def find_case(terms):
        return [{"label": "2007 INSC 338", "title": "Samar Ghosh v. Jaya Ghosh", "chapter": "2007",
                 "header": "Decided on 26 March 2007", "section": "2007/abc.pdf"}] if "jaya" in str(terms).lower() else []
    monkeypatch.setattr(judgments, "find_case", find_case)
    monkeypatch.setattr(judgments, "find_citation", lambda c: (None, None))
    monkeypatch.setattr(judgmentcheck, "_full_text", lambda path: "")
    text = ("See Samar Ghosh v. Jaya Ghosh (2007) para 101. Also Ramesh Kumar v. Sunita Devi, 2023 INSC 99999, para 12. "
            "In Anil Patil v. Meena Patil, Bombay High Court, cruelty was discussed.")
    rows = {r["name"].split(" v.")[0]: r for r in judgmentcheck.verify(text, fetch=False)}
    assert rows["Samar Ghosh"]["court"] == "Supreme Court of India" and rows["Samar Ghosh"]["register_citation"] == "2007 INSC 338"
    assert "paragraph(s) 101 are unchecked" in rows["Samar Ghosh"]["status"]   # headnote only: never "verified"
    assert rows["Ramesh Kumar"]["label"] == "Information unavailable"
    assert rows["Anil Patil"]["source_type"] == "High Court judgment"
    out = judgmentcheck.render(list(rows.values()))
    assert "no citator" in out and "External authority verified" not in out


def test_a_web_result_is_not_treated_as_the_judgment(monkeypatch):
    monkeypatch.setattr(judgments, "find_case", lambda terms: [])
    src = [{"n": 1, "collection": "web", "title": "Kavita v. Deepak — case summary", "domain": "example.org",
            "reliability": "other website", "url": "https://example.org/k", "snippet": ""}]
    row = judgmentcheck.verify("Kavita v. Deepak held that…", src, fetch=False)[0]
    assert row["status"].startswith("Found only as a search result") and row["label"] == "Requires verification"


# ── Intents ───────────────────────────────────────────────────────────────────
def test_intents_for_the_five_questions():
    assert intents.collection_task("Give me a comprehensive analysis of all the documents") == "summary"
    assert intents.collection_task("Compare the petitioner's and respondent's versions in a table") == "compare"
    assert intents.wants_judgments("Find Supreme Court and Bombay High Court judgments on mental cruelty")
    assert not intents.wants_judgments("What is the date of separation?")


# ── End to end (fake model) ───────────────────────────────────────────────────
def test_comparison_table_gets_the_code_built_record_block(client, matter, monkeypatch):
    Capture(monkeypatch, plan={"intent": "research", "query": "x"})
    monkeypatch.setattr(llm, "stream", lambda m, **kw: iter([
        "| Issue | Petitioner's version | Respondent's version | Source and page | Nature | Legal relevance | "
        "Verification needed |\n|---|---|---|---|---|---|---|\n"
        "| Insulting language | Alleged [1] | Denied, as recorded by the mediator [3] | [1] p. 1; [3] p. 1 | "
        "Factual dispute | Cruelty | Evidence of the incident |"]))
    ev, _, _, done = _ask(client, matter, "Compare the petitioner's and respondent's versions in a table")
    text = [e for e in ev if e["type"] == "final"][-1]["text"]
    assert done["meta"]["collection_task"] == "compare"
    assert "### Case record (checked by code)" in text and "**Conflicts found by code:** none" in text
    assert "✓ Consistency check" in text and done["meta"]["validation"]["issues"] == 0


def test_a_sworn_affidavit_and_invented_case_number_are_flagged_in_a_research_answer(client, matter, monkeypatch):
    Capture(monkeypatch, plan={"intent": "research", "query": "affidavit status"})
    monkeypatch.setattr(llm, "stream", lambda m, **kw: iter([
        "The petitioner's duly sworn affidavit [1] supports Petition No. HMA/123/2026."]))
    ev, _, _, done = _ask(client, matter, "Is the petitioner's affidavit sworn?")
    text = [e for e in ev if e["type"] == "final"][-1]["text"]
    assert "Consistency check against the case record" in text
    assert {"affidavit", "case_number"} <= set(done["meta"]["validation"]["kinds"])
    assert "duly sworn affidavit" in text            # the answer itself is not rewritten; both versions are shown


def test_case_record_endpoint(client, matter):
    r = client.get(f"/api/cases/{matter}/record")
    assert r.status_code == 200
    body = r.json()
    assert len(body["documents"]) == 3 and body["respondent_docs"] is False
    assert any(m["topic"].startswith("A written statement") for m in body["missing"])
    assert all({"file", "page", "claim", "status"} <= set(f) for f in body["facts"])
    assert client.get("/api/cases/CASE-nope/record").status_code in (403, 404)


# ── Drafting ──────────────────────────────────────────────────────────────────
def test_draft_facts_and_blockers_come_from_the_record(rec):
    facts = caserecord.draft_facts(rec)
    assert all(f["origin"] == "case" for f in facts)
    assert any("Affidavit with oath/attestation not established" in f["text"] for f in facts)
    assert any("not stated in any document — leave a placeholder" in f["text"] for f in facts)
    checks = drafting.record_checks("The petitioner's duly sworn affidavit is annexed.", rec, [])
    assert checks["consistency"][0]["kind"] == "affidavit"
    d = {"content": "DRAFT\n\nThe hearing is listed on 12 January 2027.", "facts": [], "sources": [],
         "inputs": {"checks": drafting.record_checks("The next hearing is listed on 12 January 2027.", rec, [])}}
    assert any("critical conflict" in b for b in drafting.review_blockers(d))
    assert any(t["id"] == "petitioner_brief" and len(t["structure"]) == 13 for t in drafting.doc_types())
