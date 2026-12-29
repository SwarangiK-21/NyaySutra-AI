"""Everyday questions (nyaya/contents.py): the sections picked from the list of sections of the Acts that govern the
subject. Offline: fake embeddings and a scripted model."""
import json

import pytest

from conftest import fake_passages
from nyaya import agent, config, contents, db, guardrails, ingest, library, llm, retrieval

SENIOR = "The Maintenance and Welfare of Parents and Senior Citizens Act, 2007"
RENT = "THE KARNATAKA RENT ACT, 1999"
QUESTION = "My father is 70 and my brother does not give him any money. Can he make him pay?"


def _act(title, sections, jurisdiction="Central"):
    doc_id = db.new_id("doc_")
    ingest._insert_document(doc_id=doc_id, case_id=None, collection="bare_act", doc_type="statute", title=title,
                            filename=f"{title}.pdf", path="x", sha=doc_id, meta={})
    vecs = fake_passages([t for *_, t in sections])
    with db.tx() as c:
        c.executemany("INSERT INTO chunks(doc_id, ord, header, text, page_start, page_end, label, section, title, chapter, "
                      "emb) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                      [(doc_id, i, f"{title} — {head}", t, 1, 1, head.split(".")[0], key, title, None, vecs[i].tobytes())
                       for i, (key, head, t) in enumerate(sections)])
        c.execute("UPDATE documents SET status='ready', jurisdiction=? WHERE id=?", (jurisdiction, doc_id))
    return doc_id


@pytest.fixture
def lib(fresh_db):
    contents.forget()
    with db.system():
        a = _act(SENIOR, [("S4", "Section 4. Maintenance of parents (Chapter II — Maintenance) [part 1/2]", "A senior citizen may apply."),
                          ("S4", "Section 4. Maintenance of parents (Chapter II — Maintenance) [part 2/2]", "Children must maintain."),
                          ("S9", "Section 9. Order for maintenance (Chapter II — Maintenance)", "Ten thousand rupees per month."),
                          ("Sch1", "First Schedule, Entry 1. Forms", "Form A.")])
        b = _act(RENT, [("S27", "Section 27. Protection of tenants against eviction", "No order for possession.")], "Karnataka")
        library.refresh_act_names()
        from nyaya.vectorindex import index
        index.load()
    yield a, b
    contents.forget()


def _model(monkeypatch, entries, plan=None):
    seen = []

    def chat_json(messages, model=None, default=None, info=None, **kw):
        if info is not None:
            info["ok"] = True
        text = messages[-1]["content"]
        if "lists of sections" in text:
            seen.append(text)
            if isinstance(entries, Exception):
                raise entries
            return entries
        if "audit" in text.lower():
            return {"grounded": True, "unsupported": []}
        return {"intent": "research", "query": "xyzzy plugh", "alt_queries": [], "likely_acts": [SENIOR], **(plan or {})}
    monkeypatch.setattr(llm, "chat_json", chat_json)
    monkeypatch.setattr(llm, "stream", lambda m, **k: iter(["He can apply to the Tribunal [1]."]))
    return seen


def _ask(message=QUESTION, **kw):
    with db.system():
        return list(agent.run(message=message, **{"scope": "library", **kw}))


def _done(events):
    return next(e for e in events if e["type"] == "done")["meta"]


def test_the_list_holds_each_section_once_and_no_schedules(lib):
    with db.system():
        rows = contents.lists([SENIOR])
    assert [k for _, k, _ in rows] == ["S4", "S9"]
    assert rows[0][2].endswith("Section 4. Maintenance of parents") and rows[1][2] == "Section 9. Order for maintenance"


def test_acts_outside_the_library_or_of_another_state_are_not_listed(lib):
    with db.system():
        assert contents.lists(["Maharashtra Rent Control Act, 1999", "Some Invented Act, 2050"]) == []
        assert contents.lists(["Karnataka Rent Act, 1999"], "Maharashtra") == []


@pytest.mark.parametrize("old, code", [
    ("Maternity Benefit Act, 1961", "Code on Social Security"), ("Payment of Gratuity Act, 1972", "Code on Social Security"),
    ("Payment of Wages Act, 1936", "Code on Wages"), ("Industrial Disputes Act, 1947", "Industrial Relations Code"),
    ("Factories Act, 1948", "Occupational Safety, Health and Working Conditions Code"),
    ("Employees’ Compensation Act, 1923", "Code on Social Security")])
def test_old_labour_acts_lead_to_the_code_that_replaced_them(old, code):
    assert contents.current_act(old) == code


def test_only_sections_on_the_list_can_be_picked(lib, monkeypatch):
    with db.system():
        rows = contents.lists([SENIOR])
    seen = _model(monkeypatch, {"entries": ["A-S9", "a-s4", "A-S99", "B-S9", 9, None, "A-S9"]})
    assert [k for _, k in contents.pick(QUESTION, "maintenance", rows)] == ["S9", "S4"]
    assert "A-S9 | Section 9. Order for maintenance" in seen[0] and QUESTION in seen[0]
    for bad in ({}, {"entries": None}, {"entries": "A-S9"}, {"entries": {"A-S9": 1}}):
        _model(monkeypatch, bad)
        assert contents.pick(QUESTION, "maintenance", rows) == []


def test_an_everyday_question_is_answered_when_the_act_has_the_section(lib, monkeypatch):
    monkeypatch.setattr(retrieval, "is_weak", lambda diag: True)     # the ranking model does not recognise the words
    _model(monkeypatch, {"entries": ["A-S4", "A-S9"]})
    events = _ask()
    assert not _done(events).get("abstained")
    items = next(e for e in events if e["type"] == "sources")["items"]
    assert "Section 4" in json.dumps(items[0]) and "Section 9" in json.dumps(items[1])


def test_nothing_fitting_on_the_list_still_declines(lib, monkeypatch):
    monkeypatch.setattr(retrieval, "is_weak", lambda diag: True)
    _model(monkeypatch, {"entries": []})
    assert _done(_ask())["abstained"]


def test_a_failure_leaves_the_search_result_in_place(lib, monkeypatch):
    monkeypatch.setattr(retrieval, "is_weak", lambda diag: False)
    _model(monkeypatch, llm.LLMError("down"))
    assert not _done(_ask()).get("abstained")


@pytest.mark.parametrize("message, plan", [("Explain section 9 of the Senior Citizens Act", {}),
                                           ("Draft a notice to my son", {"intent": "drafting", "draft_kind": "notice"})])
def test_not_used_when_the_section_is_named_or_a_draft_is_wanted(lib, monkeypatch, message, plan):
    seen = _model(monkeypatch, {"entries": ["A-S4"]}, plan)
    _ask(message)
    assert seen == []


def test_cited_sections_and_case_papers_keep_their_places():
    def hit(n, coll="bare_act", exact=False):
        return retrieval.Hit(chunk_id=n, doc_id=f"d{n}", title="t", collection=coll, doc_type="x", header="h", text="t",
                             label="", section=f"S{n}", page_start=1, page_end=1, exact=exact)
    hits = [hit(1), hit(2, exact=True), hit(3, "case"), hit(4), hit(5), hit(6), hit(7), hit(8)]
    out = [h.chunk_id for h in contents.seat(hits, [hit(20), hit(21), hit(4)], 8)]
    assert out[:4] == [2, 20, 21, 4] and 3 in out and out.count(4) == 1 and len(out) == 8
    weak = [h.chunk_id for h in contents.seat(hits, [hit(20)], 8, weak=True)]
    assert weak == [2, 20, 1, 3, 4, 5]      # the weak search keeps its three best library passages
    assert contents.seat(hits, [], 8) is hits


def test_the_planner_may_name_acts_only_as_a_short_list():
    p = guardrails.validate_plan({"likely_acts": ["A Act", 7, "", "B Act", "C Act", "D Act"]}, "q")
    assert p["likely_acts"] == ["A Act", "B Act", "C Act"]
    assert guardrails.validate_plan({"likely_acts": "A Act"}, "q")["likely_acts"] == []


def test_the_best_statute_by_meaning_is_always_ranked(lib, monkeypatch):
    """Fusing many lists must not drop the first result of the search by meaning."""
    seen = []
    monkeypatch.setattr(config, "RERANK_POOL", 0)
    monkeypatch.setattr(retrieval.embeddings, "rerank", lambda q, ps: seen.extend(ps) or [1.0] * len(ps))
    with db.system():
        retrieval.search("order for maintenance of parents", scope="library")
    assert any("Section 9" in s for s in seen)


def test_a_corrected_sentence_is_what_the_user_sees_and_what_is_saved(lib, monkeypatch):
    monkeypatch.setattr(retrieval, "is_weak", lambda diag: False)
    _model(monkeypatch, {"entries": ["A-S9"]})
    monkeypatch.setattr(llm, "stream", lambda m, **k: iter(["The Tribunal may order twenty thousand rupees [1]."]))
    planned = llm.chat_json

    def chat_json(messages, **kw):
        text = messages[-1]["content"]
        if "PROBLEMS:" in text:
            return {"edits": [{"find": "twenty thousand rupees", "replace": "ten thousand rupees per month"}]}
        if "FLAGGED ITEMS:" in text:
            fixed = "ten thousand rupees per month [1]" in text
            return {"items": [{"n": n, "verdict": "supported" if fixed else "wrong"} for n in (1, 2)]}
        if "You audit an AI legal answer" in text:
            return {"grounded": False, "unsupported": [{"claim": "Twenty thousand", "severity": "major"}]}
        return planned(messages, **kw)
    monkeypatch.setattr(llm, "chat_json", chat_json)
    events = _ask()
    final = next(e for e in events if e["type"] == "final")["text"]
    assert "ten thousand rupees per month [1]" in final and "twenty" not in final
    assert _done(events)["verify"]["corrected"] == 1
    with db.system():
        saved = db.conn().execute("SELECT content FROM messages WHERE role='assistant' ORDER BY id DESC LIMIT 1").fetchone()
    assert "twenty" not in saved["content"]
