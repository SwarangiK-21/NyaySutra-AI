"""Citation audit rules (major vs minor, honest refusals, disclosed general knowledge) and passage selection
(complete provisions, old/new criminal-code counterparts). Offline."""
import re

import pytest

from nyaya import agent, db, ingest, llm, retrieval
from nyaya.retrieval import Hit


def _hit(n=1, text="Section 138. Dishonour of cheque for insufficiency of funds in the account.", label="Section 138"):
    return Hit(chunk_id=n, doc_id="d1", title="The Negotiable Instruments Act, 1881", collection="bare_act",
               doc_type="statute", header=f"NI Act | {label}", text=text, label=label, section=label.split()[-1],
               page_start=None, page_end=None)


def _audit(monkeypatch, answer, verdict, question="q"):
    monkeypatch.setattr(llm, "chat_json", lambda m, info=None, **k: dict(verdict))
    meta = {}
    list(agent._audit(question, [_hit()], [answer], meta, question))
    return meta["verify"]


def test_minor_wording_issues_do_not_fail_the_audit(monkeypatch):
    v = _audit(monkeypatch, "**Short answer** — Dishonour of a cheque is an offence [1].",
               {"grounded": False, "unsupported": [{"claim": "says 'is an offence' instead of quoting", "severity": "minor"}]})
    assert v["grounded"] is True and v["unsupported"] == [] and v["minor"]


def test_major_issue_fails_the_audit(monkeypatch):
    v = _audit(monkeypatch, "**Short answer** — The punishment is seven years [1].",
               {"grounded": False, "unsupported": [{"claim": "Seven years is not in source 1", "severity": "major"}]})
    assert v["grounded"] is False and v["unsupported"] == ["Seven years is not in source 1"]


def test_old_string_format_counts_as_major(monkeypatch):
    v = _audit(monkeypatch, "Cheques [1].", {"grounded": False, "unsupported": ["unsupported date"]})
    assert v["grounded"] is False and v["unsupported"] == ["unsupported date"]


def test_honest_refusal_is_grounded(monkeypatch):
    v = _audit(monkeypatch, "The provided sources do not contain the text of Section 999 of the Indian Contract Act.",
               {"grounded": True, "unsupported": []},
               question="What does Section 999 of the Indian Contract Act say?")
    assert v["grounded"] is True and "No legal claims" in v["note"]


def test_uncited_assertion_still_fails(monkeypatch):
    v = _audit(monkeypatch, "Cheque bounce is punishable with two years.", {"grounded": True, "unsupported": []})
    assert v["grounded"] is False and v["unsupported"] == ["The answer contains no citations."]


def test_disclosed_general_knowledge_is_not_a_fabrication(monkeypatch):
    answer = ("**Short answer** — Dishonour is an offence [1].\n**Caveats and next steps**\n"
              "- Not in the provided sources: Article 226 writ remedies may also be available.")
    assert _audit(monkeypatch, answer, {"grounded": True, "unsupported": []})["grounded"] is True
    # …but the same provision asserted as law in the analysis is still caught
    v = _audit(monkeypatch, "**Analysis** — Article 226 applies [1].", {"grounded": True, "unsupported": []})
    assert v["grounded"] is False and any("Article 226" in u for u in v["unsupported"])


BNSS_482 = ("The Bharatiya Nagarik Suraksha Sanhita, 2023 Section 482\nBNSS | Section 482\n482. Direction for grant of "
            "bail to person apprehending arrest.—(4) Nothing in this section shall apply to any case involving the "
            "arrest of any person on accusation of having committed an offence under section 65 and sub-section (2) "
            "of section 70 of the\nBharatiya Nyaya Sanhita, 2023.")   # a PDF line break, as in the real text
IPC_420 = "The Indian Penal Code, 1860 Section 420\nIPC | Section 420\n420. Cheating and dishonestly inducing delivery…"
BNS_318 = "The Bharatiya Nyaya Sanhita, 2023 Section 318\nBNS | Section 318\n318. Cheating.—(1) Whoever, by deceiving…"


def _flags(answer, sources):
    from nyaya import guardrails
    return guardrails.verify_citations(answer, sources)


def test_section_named_inside_another_acts_provision_is_supported():
    assert _flags("Anticipatory bail is excluded for section 65 and section 70 of the BNS [1].", [BNSS_482]) == []


def test_section_credited_to_the_act_named_on_the_same_line():
    answer = ("Cheating under IPC Section 420 is now in the Bharatiya Nyaya Sanhita, 2023 as Section 318; "
              "the IPC provision is repealed [1].")
    assert _flags(answer, [IPC_420, BNS_318]) == []
    assert _flags(answer, [BNS_318])   # without the IPC passage, "IPC Section 420" is rightly unsupported


def test_section_inside_a_long_statutory_list_is_supported():
    src = ("The Bharatiya Nagarik Suraksha Sanhita, 2023 Section 173\nBNSS | Section 173\n173. (1) … Provided that if "
           "the information is given by the woman against whom an offence under section 64, section 65, section 66, "
           "section 67, section 68, section 70, section 71, section 74, section 75, section 76, section 77, section 78,"
           " section 79 or section 124 of the\nBharatiya Nyaya Sanhita, 2023 is alleged to have been committed…")
    assert _flags("If the victim is a woman and the offence is under section 64 of the BNS, a woman officer "
                  "records the information [1].", [src]) == []


def test_statute_sources_carry_their_abbreviation():
    h = _hit()
    h.jurisdiction = "Central"
    h.title = "The Bharatiya Nagarik Suraksha Sanhita, 2023"
    assert agent._kind(h).endswith("(abbreviation: BNSS)")


def test_mislabelled_act_is_still_caught():
    flags = _flags("**Key provisions** — BNS Sec. 482: anticipatory bail [1].", [BNSS_482])
    assert flags and "Section 482 of the Bharatiya Nyaya Sanhita" in flags[0]


def test_section_absent_from_every_source_is_still_caught():
    assert _flags("Section 999 of the BNSS applies [1].", [BNSS_482])


def test_abbreviated_party_names_match_the_source():
    src = ["LALITA KUMARI versus GOVERNMENT OF U.P. & ORS. — Supreme Court of India | 2013 INSC 748"]
    assert _flags("See Lalita Kumari v. Govt. of U.P. [1].", src) == []


@pytest.fixture
def statute_parts(fresh_db):
    from conftest import fake_passages
    with db.system():
        for title, sec, texts in [("The Hindu Marriage Act, 1955", "13", ["13. Divorce.—(1) Any marriage may be dissolved on "
                                  "the ground that the other party has had intercourse with another person;",
                                  "(ii) has ceased to be a Hindu; (iii) has been incurably of unsound mind;",
                                  "(v) has been suffering from venereal disease in a communicable form;"])]:
            doc_id = db.new_id("doc_")
            ingest._insert_document(doc_id=doc_id, case_id=None, collection="bare_act", doc_type="statute", title=title,
                                    filename="hma.pdf", path="x", sha=doc_id, meta={})
            vecs = fake_passages(texts)
            with db.tx() as c:
                c.executemany("INSERT INTO chunks(doc_id, ord, header, text, page_start, page_end, label, section, title, "
                              "chapter, emb) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                              [(doc_id, i, f"HMA | Section {sec}", t, None, None, f"Section {sec}", sec, title, None,
                                vecs[i].tobytes()) for i, t in enumerate(texts)])
                c.execute("UPDATE documents SET status='ready' WHERE id=?", (doc_id,))
    yield doc_id


def test_split_provision_is_completed(statute_parts):
    first = db.conn().execute("SELECT id FROM chunks WHERE doc_id=? AND ord=0", (statute_parts,)).fetchone()["id"]
    h = retrieval.load_hits([first])[0]
    assert "venereal" not in h.text
    retrieval.complete_sections([h])
    assert "venereal disease" in h.text and h.text.index("Divorce") < h.text.index("venereal")


def test_counterparts_are_not_added_twice():
    h = Hit(chunk_id=1, doc_id="bns", title="The Bharatiya Nyaya Sanhita, 2023", collection="bare_act", doc_type="statute",
            header="BNS | Section 103", text="Punishment for murder.", label="Section 103", section="103",
            page_start=None, page_end=None)
    assert retrieval.add_counterparts([h]) == [h]   # no IPC in this empty library: nothing invented


def test_a_protection_order_brings_the_section_on_applying_for_it(monkeypatch):
    def hit(cid, title, section):
        return Hit(chunk_id=cid, doc_id=title, title=title, collection="bare_act", doc_type="statute", header="", text="t",
                   label=section, section=section, page_start=None, page_end=None)
    dv, bns = "The Protection of Women from Domestic Violence Act, 2005", "The Bharatiya Nyaya Sanhita, 2023"
    asked = []

    class Conn:
        def execute(self, sql, args):
            asked.append(args)
            return type("R", (), {"fetchone": lambda self: {"id": len(asked) + 90}})()
    monkeypatch.setattr(retrieval.db, "conn", lambda: Conn())
    monkeypatch.setattr(retrieval, "load_hits", lambda ids: [hit(ids[0], *asked[ids[0] - 91])])
    out = retrieval.add_companions([hit(1, dv, "S18"), hit(2, dv, "S22"), hit(3, bns, "S85")])
    assert [(h.title, h.section) for h in out[3:]] == [(dv, "S12"), (dv, "S19"), (bns, "S86")]      # each once
    already = [hit(1, dv, "S19"), hit(2, dv, "S12"), hit(3, bns, "S103")]
    assert retrieval.add_companions(already) == already and len(asked) == 3


@pytest.fixture
def small_library(fresh_db, monkeypatch):
    """One passage in each of eight Acts. The re-ranker's score is the number written in the passage."""
    from conftest import fake_passages
    scores = [6.0, 5.0, 4.0, 3.0, -9.0, -9.0, -9.5, -10.0]
    with db.system():
        for n, score in enumerate(scores, 1):
            title, text = f"The Sample {n} Act, 200{n}", f"Refund of a deposit to the tenant. score={score}"
            doc_id = db.new_id("doc_")
            ingest._insert_document(doc_id=doc_id, case_id=None, collection="bare_act", doc_type="statute", title=title,
                                    filename=f"s{n}.pdf", path="x", sha=doc_id, meta={})
            with db.tx() as c:
                c.execute("INSERT INTO chunks(doc_id, ord, header, text, label, section, title, emb) VALUES(?,?,?,?,?,?,?,?)",
                          (doc_id, 0, f"{title} — Section {n}", text, f"Section {n}", f"S{n}", title,
                           fake_passages([text])[0].tobytes()))
                c.execute("UPDATE documents SET status='ready' WHERE id=?", (doc_id,))
    from nyaya.vectorindex import index
    index.load()
    monkeypatch.setattr(retrieval.embeddings, "rerank",
                        lambda q, ps: [float(re.search(r"score=(-?[\d.]+)", p).group(1)) for p in ps])
    yield
    with db.system():
        db.conn().execute("DELETE FROM chunks")
    index.load()


def test_passages_far_below_the_best_one_are_left_out(small_library):
    hits, _ = retrieval.search("refund of the deposit", k=8)
    assert sorted(h.section for h in hits) == ["S1", "S2", "S3", "S4"]


def test_a_cited_section_is_kept_however_low_it_scores(small_library, monkeypatch):
    low = [i for i, h in ((h.chunk_id, h) for h in retrieval.search("refund of the deposit", k=8)[0]) if h.section == "S4"]
    monkeypatch.setattr(retrieval, "exact", lambda refs, *a, **k: low)
    monkeypatch.setattr(retrieval.embeddings, "rerank", lambda q, ps: [-20.0 if "score=3.0" in p else 6.0 for p in ps])
    assert "S4" in [h.section for h in retrieval.search("refund of the deposit", k=8)[0]]


def test_both_criminal_codes_bring_the_section_that_chooses_between_them(monkeypatch):
    def hit(cid, title, section):
        return Hit(chunk_id=cid, doc_id=title, title=title, collection="bare_act", doc_type="statute", header="", text="t",
                   label=section, section=section, page_start=None, page_end=None)
    bns, ipc = "The Bharatiya Nyaya Sanhita, 2023", "The Indian Penal Code, 1860"
    asked = []

    class Conn:
        def execute(self, sql, args):
            asked.append(args)
            return type("R", (), {"fetchone": lambda self: {"id": 90}})()
    monkeypatch.setattr(retrieval.db, "conn", lambda: Conn())
    monkeypatch.setattr(retrieval, "load_hits", lambda ids: [hit(ids[0], *asked[-1])])
    out = retrieval.add_companions([hit(1, ipc, "S420"), hit(2, bns, "S318")])
    assert [(h.title, h.section) for h in out[2:]] == [(bns, "S358")]
    assert len(retrieval.add_companions([hit(2, bns, "S318")])) == 1      # one code only: nothing to choose


# ── One sentence, two acts; and a second look before a warning is shown ──────────────────────────────────────────
BNSS_480 = "The Bharatiya Nagarik Suraksha Sanhita, 2023 Section 480\nBNSS | Section 480\n480. When bail may be taken…"
CRPC_437 = "The Code of Criminal Procedure, 1973 Section 437\nCrPC | Section 437\n437. When bail may be taken…"


@pytest.mark.parametrize("answer", [
    "For cheating under the BNS, bail is decided under Section 480 [1].",
    "Under Section 318 of the BNS [2], read with the bail rule in Section 480 [1], the court may grant bail.",
    "Section 437 (now Section 480 of the BNSS) applied [1][3].",
])
def test_section_beside_another_acts_name_is_supported_by_the_passage_it_cites(answer):
    assert _flags(answer, [BNSS_480, BNS_318, CRPC_437]) == []


@pytest.mark.parametrize("answer", [
    "Section 480 of the BNS decides bail [1].",                      # the wrong act, stated as the section's own
    "BNS Section 480 decides bail [1].",
    "For cheating under the BNS, bail is decided under Section 480 [2].",   # the passage cited is another section
    "For cheating under the BNS, bail is decided under Section 480.",
    "For cheating under the BNS, bail is decided under Section 499 [1].",
])
def test_wrong_act_or_wrong_passage_is_still_flagged(answer):
    assert len(_flags(answer, [BNSS_480, BNS_318])) == 1


def _two_step(monkeypatch, claims, second):
    calls = []

    def fake(m, info=None, **k):
        calls.append(m[-1]["content"])
        return {"grounded": False, "unsupported": [{"claim": c, "severity": "major"} for c in claims]} \
            if len(calls) == 1 else second
    monkeypatch.setattr(llm, "chat_json", fake)
    meta = {}
    list(agent._audit("q", [_hit()], ["Dishonour of a cheque is an offence [1]."], meta, "q"))
    return meta["verify"], calls


def test_second_look_clears_a_false_warning_and_keeps_a_real_one(monkeypatch):
    v, calls = _two_step(monkeypatch, ["called a central law", "seven years"],
                         {"items": [{"n": 1, "verdict": "supported"}, {"n": 2, "verdict": "wrong"}]})
    assert v["unsupported"] == ["seven years"] and v["grounded"] is False and "called a central law" in v["minor"]
    assert len(calls) == 3   # audit, second look, and a correction of the item that is really wrong
    v, _ = _two_step(monkeypatch, ["called a central law"], {"items": [{"n": 1, "verdict": "incomplete"}]})
    assert v["grounded"] is True and v["unsupported"] == []


@pytest.mark.parametrize("second", [{}, {"items": None}, {"items": ["x"]}, {"items": [{"n": 1, "verdict": "?"}]},
                                    {"items": [{"n": 2, "verdict": "supported"}]}])
def test_warning_stays_when_the_second_look_fails(monkeypatch, second):
    v, _ = _two_step(monkeypatch, ["seven years"], second)
    assert v["grounded"] is False and v["unsupported"] == ["seven years"]


# ── Limitation: the period first ─────────────────────────────────────────────────────────────────────────────────
def test_limitation_answer_starts_with_the_period():
    text = agent._calculation({"cause": "money_lent", "start_date": None})
    assert "3 years" in text.splitlines()[0] and "Art. 19" in text and "when the loan is made" in text
    assert "breach_of_contract" not in text and "Supported categories" not in text


def test_limitation_question_that_fits_two_periods_gives_both():
    text = agent._calculation({"cause": "criminal_appeal_high_court", "other_causes": ["criminal_appeal_sessions", "x"],
                               "start_date": "2026-01-01"})
    assert "60 days" in text and "30 days" in text and "2026" not in text


def test_limitation_with_a_date_starts_with_the_last_date():
    assert "2027-03-15" in agent._calculation({"cause": "breach_of_contract", "start_date": "2024-03-15"}).splitlines()[0]
    assert "Supported categories" in agent._calculation({"cause": "unknown", "start_date": "2024-03-15"})


@pytest.mark.parametrize("question,calc,intent", [
    ("What offence is a dishonoured cheque, what is the time limit to complain, and which court will try it?",
     {"cause": "cheque_dishonour_complaint"}, "research"),
    ("What is the limitation period for a suit for recovery of money lent?", {"cause": "money_lent"}, "calculation"),
    ("Contract broken on 2024-03-15. What is the period, and what is the last date?",
     {"cause": "breach_of_contract", "start_date": "2024-03-15"}, "calculation"),
])
def test_calculator_does_not_take_a_question_that_asks_more_than_the_period(monkeypatch, question, calc, intent):
    monkeypatch.setattr(llm, "chat_json", lambda m, info=None, **k: {"intent": "calculation", "query": question, "calc": calc})
    assert agent.plan(question, [], [])["intent"] == intent


def test_reviewer_sees_the_question_so_the_users_own_facts_are_not_flagged(monkeypatch):
    seen = []
    monkeypatch.setattr(llm, "chat_json", lambda m, info=None, **k: seen.append(m[-1]["content"]) or {"grounded": True})
    list(agent._audit("A cheque for Rs 3 lakh bounced.", [_hit()], ["An offence [1]."], {}, "x"))
    assert "THE USER'S QUESTION" in seen[0] and "Rs 3 lakh" in seen[0]


def test_defamation_suit_gives_both_periods():
    text = agent._calculation({"cause": "defamation_libel", "other_causes": ["defamation_slander"]})
    assert "Art. 75" in text and "Art. 76" in text and "**1 year**" in text.splitlines()[0]


# ── Correcting a sentence the audit confirmed as wrong ───────────────────────
WRONG = "**Short answer** — The punishment is up to seven years [1].\n**Analysis** — Dishonour of a cheque is an offence [1]."
CLAIM = "Seven years; the source says two years"


def _repairing(monkeypatch, edits, recheck=("supported", "supported"), answer=WRONG):
    """The model's part, scripted: audit → confirm → edits → check of the new wording."""
    confirms = iter([["wrong"], list(recheck)])
    calls = []

    def chat_json(m, info=None, **k):
        text = m[-1]["content"]
        if "PROBLEMS:" in text:
            calls.append("repair")
            return {"edits": edits}
        if "FLAGGED ITEMS:" in text:
            calls.append("confirm")
            return {"items": [{"n": n, "verdict": v} for n, v in enumerate(next(confirms), 1)]}
        calls.append("audit")
        return {"grounded": False, "unsupported": [{"claim": CLAIM, "severity": "major"}]}
    monkeypatch.setattr(llm, "chat_json", chat_json)
    parts, meta = [answer], {}
    list(agent._audit("q", [_hit(text="Imprisonment which may extend to two years.")], parts, meta, "q"))
    return "".join(parts), meta["verify"], calls


def test_a_confirmed_mistake_is_corrected_in_the_answer(monkeypatch):
    text, v, calls = _repairing(monkeypatch, [{"find": "The punishment is up to seven years [1].",
                                               "replace": "The punishment is up to two years [1]."}])
    assert text == WRONG.replace("seven", "two")
    assert v["grounded"] is True and v["corrected"] == 1 and v["unsupported"] == []
    assert calls == ["audit", "confirm", "repair", "confirm"]


def test_a_correction_that_fails_its_own_check_is_dropped(monkeypatch):
    edit = [{"find": "The punishment is up to seven years [1].", "replace": "The punishment is a fine only [1]."}]
    for verdicts in (("supported", "wrong"), ("wrong", "supported"), ()):   # () = the check gave no usable reply
        text, v, _ = _repairing(monkeypatch, edit, verdicts)
        assert text == WRONG and v["grounded"] is False and v["unsupported"] == [CLAIM] and "corrected" not in v


@pytest.mark.parametrize("edit", [
    {"find": "not in the answer at all", "replace": "The punishment is two years [1]."},
    {"find": "The punishment is up to seven years [1].", "replace": "The punishment is up to two years [7]."},   # no source 7
    {"find": "The punishment is up to seven years [1].", "replace": "The punishment is up to two years."},   # citation lost
    {"find": "The punishment is up to seven years [1].", "replace": "Two years [1]. " + "More law. " * 60},
    {"find": "The punishment is up to seven years [1].", "replace": "Section 999 of the Indian Penal Code applies [1]."},
    {"find": "**Short answer** — The punishment is up to seven years [1].", "replace": ""},   # the heading would go
    {"find": WRONG, "replace": "Two years [1]."}, {"find": None, "replace": 5}, "text"])
def test_code_limits_what_a_correction_may_change(monkeypatch, edit):
    text, v, _ = _repairing(monkeypatch, [edit])
    assert text == WRONG and v["unsupported"] == [CLAIM]


def test_an_unsupported_sentence_can_be_removed(monkeypatch):
    text, v, _ = _repairing(monkeypatch, [{"find": " Bail is always granted [1].", "replace": ""}], ("supported",),
                            WRONG + " Bail is always granted [1].")
    assert text == WRONG and v["corrected"] == 1


def test_nothing_is_rewritten_when_the_second_look_clears_the_claim(monkeypatch):
    seen = []

    def chat_json(m, info=None, **k):
        seen.append("PROBLEMS:" in m[-1]["content"])
        return ({"items": [{"n": 1, "verdict": "supported"}]} if "FLAGGED ITEMS:" in m[-1]["content"]
                else {"grounded": False, "unsupported": [{"claim": CLAIM, "severity": "major"}]})
    monkeypatch.setattr(llm, "chat_json", chat_json)
    parts, meta = [WRONG], {}
    list(agent._audit("q", [_hit()], parts, meta, "q"))
    assert parts == [WRONG] and not any(seen) and meta["verify"]["grounded"] is True
