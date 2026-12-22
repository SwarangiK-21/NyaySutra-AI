"""F6 — short-answer mode: 5–8 lines with the citations first, the full verification table collapsed under them, and
the user's choice of short or detailed answers saved per user (one question can still ask for the other).
Offline: fake embeddings and a fake model; no network."""
import json
import re
from pathlib import Path

import pytest

from conftest import fake_passages
from nyaya import agent, db, ingest, lawcheck, llm, prompts, shortanswer
from test_security import fake, person, signed_in  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
QUESTION = "Under Section 13 of the Hindu Marriage Act, what are the grounds for divorce?"
# What the model writes in short mode: the answer lines only (the app adds the citations and the verification line).
SHORT_MODEL = ("Section 13 of the Hindu Marriage Act lets either spouse seek divorce on the grounds it lists [1].\n"
               "Desertion is a ground when it lasted at least two years before the petition [1].\n"
               "The period is counted to the presentation of the petition, not to a document's date [1].")
DETAILED_MODEL = ("**Short answer** — Section 13 of the Hindu Marriage Act allows divorce on the grounds listed there [1].\n\n"
                  "**Analysis** — Desertion for two years is one ground [1].")


@pytest.fixture
def statute(fresh_db, monkeypatch):
    """A one-section Act in the library; the model's reply is chosen per test (`reply`)."""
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
    seen: dict = {"systems": []}

    def stream(messages, **kw):
        seen["systems"].append(messages[0]["content"])
        yield seen.get("reply", SHORT_MODEL)
    monkeypatch.setattr(llm, "stream", stream)
    return seen


def _run(**kw) -> list[dict]:
    with db.system():
        return list(agent.run(**{"message": QUESTION, "scope": "library", **kw}))


def _done(ev):
    return next(e for e in ev if e["type"] == "done")


def _final_text(ev) -> str:
    """The stored answer (the last text the browser is told)."""
    mid = _done(ev)["message_id"]
    with db.system():
        return db.conn().execute("SELECT content FROM messages WHERE id=?", (mid,)).fetchone()["content"]


def _short_lines(ev) -> list[str]:
    meta = _done(ev)["meta"]
    return _final_text(ev).split("\n")[: meta["short"]["lines"]]


# ── Short answers ────────────────────────────────────────────────────────────
def test_short_answer_is_5_to_8_lines_with_citations_first(statute):
    ev = _run(length="short")
    meta = _done(ev)["meta"]
    assert meta["answer_format"] == "short"
    lines = _short_lines(ev)
    assert shortanswer.MIN_LINES <= len(lines) <= shortanswer.MAX_LINES
    assert lines[0].startswith("**Citations:** [1] The Hindu Marriage Act, 1955")
    assert all(line.strip() for line in lines)            # no blank lines inside the short answer
    assert "Desertion is a ground" in "\n".join(lines[1:-1])
    assert lines[-1].startswith(("✓", "⚠️"))              # the verification result closes it
    # The model was given the short format, with the same ground rules as a detailed answer.
    assert statute["systems"][-1].startswith(prompts.SHORT_ANSWER_SYSTEM)
    assert prompts.SHORT_ANSWER_SYSTEM.startswith(prompts.ANSWER_RULES)
    # The browser is told which lines are the short answer as soon as the checked text is sent.
    final = next(e for e in ev if e["type"] == "final")
    assert final["short"] == meta["short"] and final["text"] == _final_text(ev)


def test_long_or_one_line_model_replies_still_give_5_to_8_lines():
    src = [{"n": 1, "citation": "The Hindu Marriage Act, 1955, Section 13"}]
    meta = {"verify": {"grounded": True, "unsupported": [], "checked": True}}
    many = "\n".join(f"- Point {i} of the answer [1]." for i in range(12))
    one = "Divorce is available on the grounds in Section 13 of the Hindu Marriage Act [1]."
    for body in (many, one, "**Short answer**\n" + one):
        text = shortanswer.compose(body, "", src, meta, "en")
        lines = text.split("\n")
        assert shortanswer.MIN_LINES <= len(lines) <= shortanswer.MAX_LINES, text
        assert lines[0].startswith("**Citations:** [1]")
    assert "Point 11" in shortanswer.compose(many, "", src, meta, "en")   # the overflow joins a line, never dropped
    assert "**Short answer**" not in shortanswer.compose("**Short answer**\n" + one, "", src, meta, "en")


def test_verification_still_runs_in_short_mode_and_a_failed_check_is_in_the_short_lines(statute, monkeypatch):
    statute["reply"] = ("Section 13 of the Hindu Marriage Act allows divorce on the grounds it lists [1].\n"
                        "Murder was punishable under Section 302 of the Indian Penal Code [1].\n"
                        "Desertion for two years is a ground [1].")
    calls = []
    real_verify = lawcheck.verify

    def verify(refs, live=None):
        calls.append([r["label"] for r in refs])
        rows = real_verify(refs, live=False)
        for r in rows:   # the IPC is in the library as a repealed Act (India Code no longer serves it)
            if r["act"] == "Indian Penal Code":
                r.update(found=True, act_title="The Indian Penal Code, 1860", repealed=True, page=1, sub_ok=None,
                         jurisdiction="Central", live={"ok": False, "error": "not checked"})
        return rows
    monkeypatch.setattr(lawcheck, "verify", verify)
    ev = _run(length="short")
    meta = _done(ev)["meta"]
    steps = {s["step"] for s in meta["trace"]}
    assert {"verify_citations", "law_check", "judgment_check", "output_check"} <= steps or \
        {"verify_citations", "law_check", "output_check"} <= steps
    assert calls and "Section 302" in calls[0]          # the cited Acts were checked, as in a detailed answer
    lines = _short_lines(ev)
    warn = lines[-1]
    assert warn.startswith("⚠️ **Check before relying on this:**")
    assert "Section 302 of the Indian Penal Code — Requires verification (Act repealed; replaced by the " \
           "Bharatiya Nyaya Sanhita, 2023 from 1 July 2024)" in warn
    # Every provision the table flags is named in the short lines (Section 13 cannot be confirmed live offline).
    for row in meta["law_check"]:
        if row["label"] != "External authority verified":
            assert f"{row['provision']} of the {row['act']}" in warn
    # The full table is kept, after the short lines (shown collapsed), and says the same.
    text = _final_text(ev)
    details = "\n".join(text.split("\n")[meta["short"]["lines"]:])
    assert meta["short"]["details"] is True
    assert "### Statutory provisions — verification (checked by code)" in details
    assert "India Code marks" in details or "The library records the Indian Penal Code" in details
    assert "⁣" not in text                           # the internal mark never reaches the advocate


def test_unsupported_citations_are_named_in_the_short_lines(statute, monkeypatch):
    from nyaya import guardrails
    monkeypatch.setattr(guardrails, "verify_citations", lambda *a, **k: ["Section 99 of the Hindu Marriage Act"])
    ev = _run(length="short")
    meta = _done(ev)["meta"]
    assert meta["verify"]["grounded"] is False
    assert "1 statement(s) or citation(s) not supported by the sources" in _short_lines(ev)[-1]


def test_short_answer_in_hindi_and_marathi(statute):
    for lang, head, check in (("hi", "**उद्धरण:** [1]", ("✓ **कोड द्वारा सत्यापित:**", "⚠️ **भरोसा करने से पहले जाँचें:**")),
                              ("mr", "**संदर्भ:** [1]", ("✓ **कोडद्वारे पडताळले:**", "⚠️ **अवलंबून राहण्यापूर्वी तपासा:**"))):
        ev = _run(length="short", lang=lang)
        lines = _short_lines(ev)
        assert lines[0].startswith(head) and lines[-1].startswith(check)
        assert "Desertion" in "\n".join(lines)   # the model's lines are kept as written


# ── Detailed answers are unchanged ───────────────────────────────────────────
def test_detailed_mode_is_unchanged(statute):
    statute["reply"] = DETAILED_MODEL
    for kw in ({}, {"length": "detailed"}, {"length": "nonsense"}):
        ev = _run(**kw)
        meta = _done(ev)["meta"]
        assert "answer_format" not in meta and "short" not in meta
        assert statute["systems"][-1].startswith(prompts.ANSWER_SYSTEM)
        text = _final_text(ev)
        assert text.startswith(DETAILED_MODEL) and "**Citations:**" not in text
        assert all("short" not in e for e in ev if e["type"] == "final")
    # The detailed prompt is the same text as before short answers existed: the rules, then the four headings.
    assert prompts.ANSWER_SYSTEM == prompts.ANSWER_RULES + prompts.ANSWER_FORMAT
    assert prompts.ANSWER_SYSTEM.endswith("Quote statutory language only when the exact words matter.")
    assert "**Short answer** — 2 to 4 sentences." in prompts.ANSWER_SYSTEM


def test_drafts_and_other_replies_are_never_shortened(fresh_db):
    with db.system():
        ev = list(agent.run(message="hello there", scope="library", length="short"))
    meta = _done(ev)["meta"]
    assert meta["intent"] == "chitchat" and "short" not in meta and "answer_format" not in meta


# ── The preference: per user, detailed by default; one question can ask for the other ─────────────────────────────
def test_answer_length_preference_is_saved_per_user(fake):
    person(fake, "adv@example.com", "advocate")
    a = signed_in("adv@example.com")
    assert a.get("/api/prefs").json()["answer_length"] == "detailed"       # default: nothing changes for anyone
    r = a.put("/api/prefs", json={"values": {"answer_length": "short"}})
    assert r.status_code == 200 and r.json()["answer_length"] == "short"
    assert a.get("/api/prefs").json()["answer_length"] == "short"
    assert a.put("/api/prefs", json={"values": {"answer_length": "tiny"}}).status_code == 400
    person(fake, "col@example.com", "advocate")
    assert signed_in("col@example.com").get("/api/prefs").json()["answer_length"] == "detailed"   # per user
    assert a.get("/api/prefs").json()["answer_length"] == "short"


def test_chat_uses_the_saved_default_unless_the_question_asks_otherwise(fake, monkeypatch):
    from nyaya import server
    used = []

    def run(**kw):
        used.append(kw["length"])
        yield {"type": "done", "message_id": 0, "elapsed": 0, "meta": {}}
    monkeypatch.setattr(server.agent, "run", run)
    person(fake, "adv@example.com", "advocate")
    a = signed_in("adv@example.com")

    def ask(**extra):
        r = a.post("/api/chat", json={"message": QUESTION, "scope": "library", **extra})
        assert r.status_code == 200, r.text
    ask()                                   # no preference saved: detailed
    a.put("/api/prefs", json={"values": {"answer_length": "short"}})
    ask()                                   # the saved default
    ask(length="detailed")                  # switched for this one question
    ask()                                   # … and back to the default for the next
    assert used == ["detailed", "short", "detailed", "short"]
    assert a.post("/api/chat", json={"message": QUESTION, "length": "tiny"}).status_code == 422


# ── Wording in English, Hindi and Marathi ────────────────────────────────────
def test_short_answer_wording_exists_in_hindi_and_marathi():
    en = shortanswer.TEXT["en"]
    for lang in ("hi", "mr"):
        t = shortanswer.TEXT[lang]
        assert set(t) == set(en)
        for key, words in t.items():
            assert words, key
            assert set(re.findall(r"\{\w+\}", words)) == set(re.findall(r"\{\w+\}", en[key])), key
            if key != "judgment":   # "{name} — {label}" has no words to translate
                assert words != en[key], key
    keys = [k for k in json.loads((ROOT / "web/i18n/en.json").read_text(encoding="utf-8")) if k.startswith("answer.")]
    assert {"answer.short", "answer.detailed", "answer.show_table", "answer.pref", "answer.length"} <= set(keys)
    for lang in ("hi", "mr"):
        d = json.loads((ROOT / f"web/i18n/{lang}.json").read_text(encoding="utf-8"))
        for k in keys:
            assert d.get(k) and d[k] != json.loads((ROOT / "web/i18n/en.json").read_text(encoding="utf-8"))[k], (lang, k)


def test_the_page_keeps_its_strict_content_security_policy():
    """The collapsible table is a native <details> element: no inline script, no new origin."""
    html = (ROOT / "web/index.html").read_text(encoding="utf-8")
    assert 'id="lenToggle"' in html
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html)   # every script is a file
    js = (ROOT / "web/app.js").read_text(encoding="utf-8")
    assert 'class="short-details"' in js and "https://" not in js.split("function answerBody", 1)[1][:800]
