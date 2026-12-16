"""F5 live progress: the status steps streamed while an answer is prepared (order, timing, language), and judgment
indexing kept in the background so it never delays a question. Offline: fake embeddings and a fake LLM."""
import threading
import time

import numpy as np
import pytest

from conftest import fake_passages
from nyaya import (agent, cases, db, embeddings, ingest, jobs, judgmentcheck, judgments, lawcheck, llm, progress,
                   retrieval, tasks)  # noqa: F401  (tasks registers the job handlers)
from nyaya.embeddings import embed_passages as real_embed_passages   # captured before the offline fixture fakes it

QUESTION = "Under Section 13 of the Hindu Marriage Act, what are the grounds for divorce?"
ANSWER = "Section 13 of the Hindu Marriage Act allows divorce on the grounds listed there [1]."


@pytest.fixture
def statute(fresh_db, monkeypatch):
    """A one-section Act in the library, and a model that answers from it."""
    texts = ["13. Divorce.—(1) Any marriage may be dissolved on the ground that the other party has deserted the "
             "petitioner for a continuous period of not less than two years."]
    with db.system():
        doc_id = db.new_id("doc_")
        ingest._insert_document(doc_id=doc_id, case_id=None, collection="bare_act", doc_type="statute",
                                title="The Hindu Marriage Act, 1955", filename="hma.pdf", path="x", sha=doc_id, meta={})
        vecs = fake_passages(texts)
        with db.tx() as c:
            c.executemany("INSERT INTO chunks(doc_id, ord, header, text, page_start, page_end, label, section, title, "
                          "chapter, emb) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                          [(doc_id, i, "HMA | Section 13", t, None, None, "Section 13", "13",
                            "The Hindu Marriage Act, 1955", None, vecs[i].tobytes()) for i, t in enumerate(texts)])
            c.execute("UPDATE documents SET status='ready' WHERE id=?", (doc_id,))
    from nyaya.vectorindex import index
    index.load()
    monkeypatch.setattr(llm, "stream", lambda m, **k: iter([ANSWER]))
    return doc_id


def _run(**kw) -> list[dict]:
    with db.system():
        return list(agent.run(**{"message": QUESTION, "scope": "library", **kw}))


def _statuses(events: list[dict]) -> list[str]:
    return [e["step"] for e in events if e["type"] == "status"]


# ── The status sequence ──────────────────────────────────────────────────────
def test_research_statuses_follow_the_plan_in_order(statute):
    ev = _run()
    steps = _statuses(ev)
    assert [s for s in steps if s in progress.PHASES] == list(progress.PHASES)   # each once, in this order
    assert ev[0] == {"type": "status", "step": "question", "text": "Reading the question…"}
    kinds = [e["type"] for e in ev]
    first_token = kinds.index("token")
    writing = next(i for i, e in enumerate(ev) if e.get("step") == "writing")
    acts = next(i for i, e in enumerate(ev) if e.get("step") == "acts")
    assert acts < writing < first_token          # "Writing" is shown before the first word of the answer
    # After the answer: its citations, then the cited Acts and judgments are checked — and the stream ends with done.
    assert steps.index("writing") < steps.index("verify") < steps.index("check")
    assert ev[-1]["type"] == "done" and ev[-1]["meta"]["intent"] == "research"
    assert [e["text"] for e in ev if e["type"] == "status" and e["step"] in progress.PHASES] == [
        "Reading the question…", "Checking Acts…", "Checking judgments…", "Writing…"]


def test_case_only_search_does_not_claim_to_check_acts_or_judgments(statute, monkeypatch):
    from nyaya import accounts
    with db.system():
        accounts.ensure_local_operator()
    with db.as_identity(db.Identity(user_id=accounts.LOCAL_USER_ID, org_id=db.DEFAULT_ORG, role="admin")):
        case_id = cases.create_case({"title": "Synthetic v. Sample", "client_name": "Asha Rao", "case_type": "Civil"})["id"]
    monkeypatch.setattr(retrieval, "search", lambda *a, **k: ([], {"confidence": None, "exact_hits": 0}))
    steps = _statuses(_run(scope="case", case_id=case_id))
    assert steps[:2] == ["question", "case"] and "acts" not in steps and "judgments" not in steps


def test_a_short_reply_shows_reading_the_question_first(fresh_db):
    with db.system():
        ev = list(agent.run(message="hello there", scope="library"))
    assert ev[0]["type"] == "status" and ev[0]["step"] == "question"
    assert "acts" not in _statuses(ev)   # a greeting is not researched: no statute or judgment step is claimed


# ── The first status comes before anything slow ─────────────────────────────
def test_first_status_is_sent_before_any_slow_step(fresh_db, monkeypatch):
    calls = []

    def slow(name):
        def f(*a, **k):
            calls.append(name)
            time.sleep(3)   # far beyond the 2-second target, if it ever ran before the first status
            raise AssertionError(f"{name} ran before the first status")
        return f
    for mod, name in ((retrieval, "search"), (llm, "chat_json"), (llm, "chat"), (llm, "stream"),
                      (lawcheck, "verify"), (judgmentcheck, "verify"), (embeddings, "embed_query"),
                      (cases, "get_case"), (agent, "ensure_chat"), (agent, "history"), (agent, "save_message"),
                      (agent, "_case_docs"), (agent, "plan")):
        monkeypatch.setattr(mod, name, slow(f"{mod.__name__}.{name}"))
    t0 = time.monotonic()
    gen = agent.run(message=QUESTION, scope="library", lang="en")
    try:
        first = next(gen)
        elapsed = time.monotonic() - t0
        assert first == {"type": "status", "step": "question", "text": "Reading the question…"}
        assert calls == []          # no database, search, model or check work happened first
        assert elapsed < 2.0
        assert progress.active() == 1   # the question is in flight: background indexing waits
    finally:
        gen.close()
    assert progress.active() == 0


def test_chat_endpoint_streams_the_first_status_first(statute):
    from fastapi.testclient import TestClient
    from nyaya.server import app
    import json
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        c.headers.update({"X-Nyaya-CSRF": c.get("/api/session").json()["csrf"]})
        r = c.post("/api/chat", json={"message": QUESTION, "scope": "library", "lang": "mr"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = [json.loads(line[6:]) for line in r.text.split("\n\n") if line.startswith("data: ")]
    assert events[0] == {"type": "status", "step": "question", "text": "प्रश्न वाचत आहे…"}
    assert [e["step"] for e in events if e["type"] == "status" and e["step"] in progress.PHASES] == list(progress.PHASES)


# ── Language ─────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("lang, expected", [
    ("hi", ["प्रश्न पढ़ा जा रहा है…", "अधिनियम जाँचे जा रहे हैं…", "निर्णय जाँचे जा रहे हैं…", "उत्तर लिखा जा रहा है…"]),
    ("mr", ["प्रश्न वाचत आहे…", "अधिनियम तपासत आहे…", "निकाल तपासत आहे…", "उत्तर लिहित आहे…"]),
])
def test_statuses_follow_the_users_language(statute, lang, expected):
    ev = _run(lang=lang)
    phases = [e["text"] for e in ev if e["type"] == "status" and e["step"] in progress.PHASES]
    assert phases == expected
    # Every status of the answer is in that language — none falls back to English.
    for e in ev:
        if e["type"] == "status":
            assert e["text"] == progress.text(e["step"], lang) and not any(ch.isascii() and ch.isalpha()
                                                                           for ch in e["text"]), e


def test_every_status_has_hindi_and_marathi_wording():
    for lang in ("hi", "mr"):
        assert set(progress.TEXT[lang]) == set(progress.TEXT["en"])
        for step, words in progress.TEXT[lang].items():
            assert words and words != progress.TEXT["en"][step]
            assert ("{title}" in words) == ("{title}" in progress.TEXT["en"][step])
            assert ("{n}" in words) == ("{n}" in progress.TEXT["en"][step])
    assert progress.text("read_doc", "hi", title="FIR", n=3) == "“FIR” 3 हिस्सों में पढ़ा जा रहा है…"
    assert progress.text("question", "ta") == "Reading the question…"   # an unknown language falls back to English


# ── Judgment indexing in the background ─────────────────────────────────────
def _catalogue_hit(path: str = "2012_9_1_120") -> retrieval.Hit:
    return retrieval.Hit(chunk_id=1, doc_id="cat", title="KASAB versus STATE OF MAHARASHTRA", collection="judgment",
                         doc_type=judgments.CATALOGUE_TYPE, header="2012 INSC 341", text="Headnote.", label="2012 INSC 341",
                         section=path, page_start=None, page_end=None)


def test_judgment_follow_up_is_scheduled_not_awaited(monkeypatch):
    started, release, queued = threading.Event(), threading.Event(), []

    def queue_fetch(paths, **kw):
        started.set()
        release.wait(5)
        queued.extend(paths)
        return paths
    monkeypatch.setattr(judgments, "queue_fetch", queue_fetch)
    meta: dict = {}
    with progress.question():
        t0 = time.monotonic()
        agent._follow_up_judgments([_catalogue_hit()], ["Kasab's sentence was confirmed [1]."], meta)
        assert time.monotonic() - t0 < 0.5           # returned at once
        assert meta["judgments_scheduled"] == ["2012_9_1_120"]
        time.sleep(0.3)
        assert not started.is_set()                   # nothing runs while the question is in flight
    assert started.wait(5)                            # …and it runs once the question is answered
    assert queued == []
    release.set()
    assert progress.drain(5) and queued == ["2012_9_1_120"]


def test_question_finishes_while_the_judgment_fetch_is_still_blocked(statute, monkeypatch):
    release, sent = threading.Event(), []
    monkeypatch.setattr(judgments, "queue_fetch", lambda paths, **kw: release.wait(5) and sent.extend(paths) or paths)
    hit = _catalogue_hit()
    monkeypatch.setattr(retrieval, "search", lambda *a, **k: ([hit], {"confidence": 5.0, "exact_hits": 1}))
    monkeypatch.setattr(retrieval, "complete_sections", lambda hits: hits)
    monkeypatch.setattr(retrieval, "add_counterparts", lambda hits: hits)
    monkeypatch.setattr(llm, "stream", lambda m, **k: iter(["Kasab's death sentence was confirmed [1]."]))
    t0 = time.monotonic()
    ev = _run(message="Kasab death sentence terrorist attack")
    assert time.monotonic() - t0 < 4                  # not held for the 5-second blocked fetch
    assert ev[-1]["type"] == "done" and ev[-1]["meta"]["judgments_scheduled"] == ["2012_9_1_120"]
    assert sent == []                                 # the fetch had not been queued when the answer was done
    release.set()
    assert progress.drain(5) and sent == ["2012_9_1_120"]


def test_judgment_fetch_jobs_have_their_own_low_priority_worker(fresh_db):
    assert jobs.HANDLERS["judgment_fetch"].low_priority and jobs.low_priority_kinds("ingest") == ["judgment_fetch"]
    with db.system():
        fetch = jobs.submit("judgment_fetch", {"path": "2012_9_1_120"}, key="judgment:2012_9_1_120")
    assert jobs._claim("ingest", low=False) is None          # the user's document workers never take it
    row = jobs._claim("ingest", low=True)
    assert row and row["id"] == fetch["id"]


def test_low_priority_worker_waits_while_a_question_is_in_flight(fresh_db, monkeypatch):
    ran = threading.Event()
    monkeypatch.setattr(judgments, "fetch_full_text", lambda path: ran.set() or {"id": "d", "status": "ready"})
    with db.system():
        job = jobs.submit("judgment_fetch", {"path": "2012_9_1_120"}, key="judgment:2012_9_1_120")
    stop = threading.Event()
    worker = jobs.Worker("ingest", stop, "low", low=True)
    try:
        with progress.question():
            worker.start()
            time.sleep(0.6)
            assert not ran.is_set()                   # not started while a question is being answered
            with db.system():
                assert db.conn().execute("SELECT status FROM jobs WHERE id=?", (job["id"],)).fetchone()[0] == "queued"
        assert ran.wait(8)                            # starts once the question is done
    finally:
        stop.set()
        jobs._wake["ingest"].set()
        worker.join(5)


def test_background_indexing_releases_the_model_between_batches_and_yields_to_questions(monkeypatch):
    batches = []

    class Model:
        def embed(self, texts, batch_size=32):
            batches.append(len(texts))
            return iter(np.ones((len(texts), 4), dtype=np.float32))
    monkeypatch.setattr(embeddings, "_embedder", lambda: Model())
    monkeypatch.setattr(embeddings.config, "EMBED_BACKEND", "fastembed")
    out = {}
    with progress.question():
        t = threading.Thread(target=lambda: out.setdefault("v", real_embed_passages(["x"] * 70, low_priority=True)))
        t.start()
        time.sleep(0.4)
        assert batches == []                          # waits while the question is answered
        assert not embeddings._lock.locked()          # …without holding the model a question's search needs
    t.join(5)
    assert batches == [32, 32, 6] and out["v"].shape == (70, 4)
    # A question's own indexing (low_priority=False) is unchanged: one call, no waiting.
    batches.clear()
    with progress.question():
        assert real_embed_passages(["x"] * 70).shape == (70, 4) and batches == [70]
