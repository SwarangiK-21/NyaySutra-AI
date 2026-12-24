"""Live progress for a question, and keeping background housekeeping out of its way.

* `status(step, lang)` builds the short status events streamed to the chat while an answer is prepared, in the user's
  language (en / hi / mr). The research path shows: Reading the question → Checking Acts → Checking judgments →
  Writing (then the checks of the finished answer). The first one is sent before any database, search or model work.
* `question()` marks a question as in flight. Low-priority work — judgment indexing, follow-ups queued by an answer —
  waits while any question is being answered (`wait_quiet`), so it never competes with one for the embedding model,
  the database or the CPU.
* `later(fn)` runs housekeeping on one low-priority background thread once no question is in flight; the question
  that scheduled it never waits for it.
"""
from __future__ import annotations

import contextvars
import itertools
import logging
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from typing import Callable, Iterator

log = logging.getLogger(__name__)

# The research path, in order. Other paths use a subset (a chat reply only reads the question).
PHASES = ("question", "acts", "judgments", "writing")

TEXT: dict[str, dict[str, str]] = {
    "en": {
        "question": "Reading the question…",
        "acts": "Checking Acts…",
        "case": "Checking the case documents…",
        "judgments": "Checking judgments…",
        "research_step": "Researching: step {n}…",
        "writing": "Writing…",
        "drafting": "Drafting…",
        "rewrite": "Weak matches — refining the search…",
        "web": "Searching reliable web sources…",
        "template": "Finding the closest draft template…",
        "news": "Checking current legal news…",
        "summarising": "Summarising the news…",
        "read_doc": "Reading “{title}” in {n} parts…",
        "read_docs": "Reading {n} documents in parts…",
        "analyse_doc": "Analysing “{title}”…",
        "analyse_docs": "Analysing {n} documents…",
        "verify": "Checking citations against the sources…",
        "check": "Verifying the cited Acts and judgments…",
    },
    "hi": {
        "question": "प्रश्न पढ़ा जा रहा है…",
        "acts": "अधिनियम जाँचे जा रहे हैं…",
        "case": "केस के दस्तावेज़ जाँचे जा रहे हैं…",
        "judgments": "निर्णय जाँचे जा रहे हैं…",
        "research_step": "शोध जारी है: चरण {n}…",
        "writing": "उत्तर लिखा जा रहा है…",
        "drafting": "प्रारूप तैयार किया जा रहा है…",
        "rewrite": "कमज़ोर मिलान — खोज सुधारी जा रही है…",
        "web": "विश्वसनीय वेब स्रोत खोजे जा रहे हैं…",
        "template": "सबसे निकट प्रारूप टेम्पलेट खोजा जा रहा है…",
        "news": "ताज़ा विधिक समाचार देखे जा रहे हैं…",
        "summarising": "समाचारों का सारांश बनाया जा रहा है…",
        "read_doc": "“{title}” {n} हिस्सों में पढ़ा जा रहा है…",
        "read_docs": "{n} दस्तावेज़ हिस्सों में पढ़े जा रहे हैं…",
        "analyse_doc": "“{title}” का विश्लेषण किया जा रहा है…",
        "analyse_docs": "{n} दस्तावेज़ों का विश्लेषण किया जा रहा है…",
        "verify": "स्रोतों से उद्धरण जाँचे जा रहे हैं…",
        "check": "उद्धृत अधिनियम और निर्णय सत्यापित किए जा रहे हैं…",
    },
    "mr": {
        "question": "प्रश्न वाचत आहे…",
        "acts": "अधिनियम तपासत आहे…",
        "case": "केसचे दस्तऐवज तपासत आहे…",
        "judgments": "निकाल तपासत आहे…",
        "research_step": "संशोधन सुरू आहे: टप्पा {n}…",
        "writing": "उत्तर लिहित आहे…",
        "drafting": "मसुदा तयार करत आहे…",
        "rewrite": "कमकुवत जुळण्या — शोध सुधारत आहे…",
        "web": "विश्वसनीय वेब स्रोत शोधत आहे…",
        "template": "सर्वात जवळचा मसुदा नमुना शोधत आहे…",
        "news": "ताज्या कायदेविषयक बातम्या पाहत आहे…",
        "summarising": "बातम्यांचा सारांश तयार करत आहे…",
        "read_doc": "“{title}” {n} भागांमध्ये वाचत आहे…",
        "read_docs": "{n} दस्तऐवज भागांमध्ये वाचत आहे…",
        "analyse_doc": "“{title}” चे विश्लेषण करत आहे…",
        "analyse_docs": "{n} दस्तऐवजांचे विश्लेषण करत आहे…",
        "verify": "स्रोतांशी संदर्भ तपासत आहे…",
        "check": "उद्धृत अधिनियम आणि निकाल पडताळत आहे…",
    },
}


def text(step: str, lang: str = "en", **values) -> str:
    words = TEXT.get(lang) or TEXT["en"]
    s = words.get(step) or TEXT["en"].get(step) or step
    return s.format(**values) if values else s


def status(step: str, lang: str = "en", **values) -> dict:
    """A status event for the chat stream: {'type': 'status', 'step', 'text'} in the user's language."""
    return {"type": "status", "step": step, "text": text(step, lang, **values)}


# ── Questions in flight ──────────────────────────────────────────────────────
QUESTION_MAX_SECONDS = 900   # a question older than this no longer holds back background work (a stuck stream)
_cond = threading.Condition()
_active: dict[int, float] = {}
_ids = itertools.count(1)


def active() -> int:
    """How many questions are being answered right now."""
    cutoff = time.monotonic() - QUESTION_MAX_SECONDS
    with _cond:
        return sum(1 for t in _active.values() if t > cutoff)


@contextmanager
def question() -> Iterator[None]:
    """Mark a question as in flight for the duration of the block."""
    n = next(_ids)
    with _cond:
        _active[n] = time.monotonic()
    try:
        yield
    finally:
        with _cond:
            _active.pop(n, None)
            _cond.notify_all()


def wait_quiet(max_wait: float = 60.0, poll: float = 0.5) -> bool:
    """Block while a question is in flight, for at most `max_wait` seconds. True if quiet now.
    Bounded, so background work is only ever delayed, never starved."""
    deadline = time.monotonic() + max_wait
    with _cond:
        while True:
            cutoff = time.monotonic() - QUESTION_MAX_SECONDS
            if not any(t > cutoff for t in _active.values()):
                return True
            left = deadline - time.monotonic()
            if left <= 0:
                return False
            _cond.wait(min(poll, left))


# ── Low-priority background housekeeping ─────────────────────────────────────
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="nyaya-background")
_pending: set[Future] = set()
_pending_lock = threading.Lock()


def later(fn: Callable, *args, **kwargs) -> Future:
    """Run fn(*args, **kwargs) on the background thread once no question is in flight. Never awaited by the caller;
    the caller's context (e.g. the database identity) goes with it. Errors are logged, never raised."""
    ctx = contextvars.copy_context()

    def job():
        wait_quiet()
        try:
            return ctx.run(fn, *args, **kwargs)
        except Exception:
            log.exception("Background task failed")
            return None

    fut = _pool.submit(job)
    with _pending_lock:
        _pending.add(fut)
    fut.add_done_callback(lambda f: _discard(f))
    return fut


def _discard(f: Future) -> None:
    with _pending_lock:
        _pending.discard(f)


def drain(timeout: float = 10.0) -> bool:
    """Wait for scheduled background work to finish (tests and shutdown). True if nothing is left."""
    deadline = time.monotonic() + timeout
    while True:
        with _pending_lock:
            left = list(_pending)
        if not left:
            return True
        if time.monotonic() > deadline:
            return False
        try:
            left[0].exception(timeout=max(0.0, deadline - time.monotonic()))
        except Exception:   # timed out (checked above) or cancelled
            pass
