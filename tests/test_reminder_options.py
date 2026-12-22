"""F7 — reminder options (offline, fake clock): "3 days before", and snoozing a reminder by 1 hour or until
tomorrow morning. Delivery goes through the real dispatcher (events.dispatch_due) with the clock replaced, e-mail
through a fake SMTP server; nothing touches the network."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from nyaya import config, db, events, mailer
from test_security import fake, guest, person, security_limiter_reset, signed_in  # noqa: F401
from test_upgrades import FakeSMTP

UTC = timezone.utc


class Clock:
    """The reminder engine's clock (events.utcnow), moved by hand."""

    def __init__(self, monkeypatch, start: datetime):
        self.now = start
        monkeypatch.setattr(events, "utcnow", lambda: self.now)

    def set(self, dt: datetime) -> None:
        self.now = dt


def ist(y, mo, d, h, mi=0) -> datetime:
    """A moment given in India time (UTC+05:30), as aware UTC."""
    return datetime(y, mo, d, h, mi, tzinfo=timezone(timedelta(hours=5, minutes=30))).astimezone(UTC)


def _event(c, **kw):
    body = {"title": "Final arguments", "kind": "hearing", "event_date": "2027-03-10", "event_time": "10:00",
            "timezone": "Asia/Kolkata", "reminders": ["1d"], **kw}
    r = c.post("/api/calendar/events", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _snooze(c, ev_id, option):
    return c.post(f"/api/calendar/events/{ev_id}/snooze", json={"option": option})


def _rows(ev_id, rule_like="snooze:%"):
    with db.system():
        return [dict(r) for r in db.conn().execute(
            "SELECT rule, channel, status, remind_at_utc FROM event_reminders WHERE event_id=? AND rule LIKE ? "
            "ORDER BY rule, channel", (ev_id, rule_like))]


def _reminder_notes(c):
    return [n for n in c.get("/api/notifications?limit=200").json()["items"] if n["kind"] == "reminder"]


@pytest.fixture
def lawyer(fake):  # noqa: F811
    security_limiter_reset()
    person(fake, "a@example.com", "advocate")
    return signed_in("a@example.com")


# ── 3 days before ────────────────────────────────────────────────────────────
def test_three_days_before_is_computed_in_the_event_time_zone():
    t = events.reminder_times("2027-03-10", "10:00", "Asia/Kolkata", ["3d"])
    assert events.utc_str(t["3d"]) == "2027-03-07T04:30:00"          # 7 Mar, 10:00 IST
    allday = events.reminder_times("2027-03-10", None, "Asia/Kolkata", ["3d"])
    assert events.utc_str(allday["3d"]) == "2027-03-07T03:30:00"     # all-day items start at 09:00
    # Across a daylight-saving change the local time is kept (London: GMT → BST on 28 Mar 2027).
    dst = events.reminder_times("2027-03-29", "10:00", "Europe/London", ["3d"])
    assert events.utc_str(dst["3d"]) == "2027-03-26T10:00:00"        # 26 Mar, 10:00 GMT


def test_three_days_before_fires_once_at_the_right_time(lawyer, monkeypatch):
    clock = Clock(monkeypatch, ist(2027, 3, 1, 12))
    cfg = lawyer.get("/api/calendar/config").json()
    assert "3d" in cfg["reminders"] and cfg["snooze_options"] == ["1h", "tomorrow"]
    ev = _event(lawyer, reminders=["3d", "1d"])
    three = next(x for x in ev["reminder_status"] if x["rule"] == "3d")
    assert three["status"] == "pending" and three["remind_at_utc"] == "2027-03-07T04:30:00"
    clock.set(ist(2027, 3, 7, 9, 59))
    assert events.dispatch_due() == 0                                  # one minute early: nothing
    clock.set(ist(2027, 3, 7, 10, 0))
    assert events.dispatch_due() == 1                                  # exactly the 3-day reminder
    notes = _reminder_notes(lawyer)
    assert len(notes) == 1 and "Final arguments" in notes[0]["title"]
    assert events.dispatch_due() == 0 and len(_reminder_notes(lawyer)) == 1   # never twice
    st = {x["rule"]: x["status"] for x in lawyer.get(f"/api/calendar/events/{ev['id']}").json()["reminder_status"]}
    assert st == {"3d": "sent", "1d": "pending"}


def test_three_days_before_already_past_is_skipped(lawyer, monkeypatch):
    Clock(monkeypatch, ist(2027, 3, 8, 12))
    ev = _event(lawyer, reminders=["3d", "1d"])
    assert {x["rule"]: x["status"] for x in ev["reminder_status"]} == {"3d": "skipped", "1d": "pending"}


# ── Snooze times ─────────────────────────────────────────────────────────────
FAR = datetime(2027, 6, 1, tzinfo=UTC)   # an entry far in the future: nothing is capped


@pytest.mark.parametrize("now, option, expected", [
    (ist(2027, 3, 1, 15, 0), "1h", ist(2027, 3, 1, 16, 0)),
    (ist(2027, 3, 1, 23, 30), "1h", ist(2027, 3, 2, 0, 30)),          # across midnight
    (ist(2027, 3, 1, 15, 0), "tomorrow", ist(2027, 3, 2, 9, 0)),
    (ist(2027, 3, 1, 8, 0), "tomorrow", ist(2027, 3, 2, 9, 0)),        # even before 9 in the morning: tomorrow
    (ist(2027, 3, 1, 23, 59), "tomorrow", ist(2027, 3, 2, 9, 0)),      # just before midnight
    (ist(2027, 3, 2, 0, 30), "tomorrow", ist(2027, 3, 2, 9, 0)),       # just after midnight: this morning
    (ist(2027, 3, 2, 3, 59), "tomorrow", ist(2027, 3, 2, 9, 0)),
    (ist(2027, 3, 2, 4, 0), "tomorrow", ist(2027, 3, 3, 9, 0)),
    (ist(2027, 3, 31, 20, 0), "tomorrow", ist(2027, 4, 1, 9, 0)),      # month end
])
def test_snooze_times(now, option, expected):
    at, capped = events.snooze_time(option, now, "Asia/Kolkata", FAR)
    assert (at, capped) == (expected, False)


def test_tomorrow_morning_uses_the_entry_time_zone():
    # 20:00 in New York on 1 Mar is already 2 Mar in UTC; tomorrow morning there is 2 Mar 09:00 EST = 14:00 UTC.
    now = datetime(2027, 3, 2, 1, 0, tzinfo=UTC)
    at, _ = events.snooze_time("tomorrow", now, "America/New_York", FAR)
    assert at == datetime(2027, 3, 2, 14, 0, tzinfo=UTC)


def test_snooze_never_lands_after_the_start():
    start = ist(2027, 3, 2, 9, 0)                                      # hearing at 09:00 tomorrow
    at, capped = events.snooze_time("tomorrow", ist(2027, 3, 1, 18), "Asia/Kolkata", start)
    assert (at, capped) == (ist(2027, 3, 2, 8, 45), True)               # moved to 15 minutes before
    at, capped = events.snooze_time("tomorrow", ist(2027, 3, 1, 18), "Asia/Kolkata", ist(2027, 3, 2, 11))
    assert (at, capped) == (ist(2027, 3, 2, 9, 0), False)               # 09:00 is before an 11:00 hearing
    at, capped = events.snooze_time("1h", ist(2027, 3, 2, 8, 0), "Asia/Kolkata", start)
    assert (at, capped) == (ist(2027, 3, 2, 8, 45), True)               # starts in an hour: 15 minutes before
    at, capped = events.snooze_time("1h", ist(2027, 3, 2, 7, 0), "Asia/Kolkata", start)
    assert (at, capped) == (ist(2027, 3, 2, 8, 0), False)
    with pytest.raises(events.EventError):                              # starts in 10 minutes
        events.snooze_time("1h", ist(2027, 3, 2, 8, 50), "Asia/Kolkata", start)
    # Once it has started (an overdue task still open), a snooze is not limited.
    at, capped = events.snooze_time("1h", ist(2027, 3, 2, 10, 0), "Asia/Kolkata", start)
    assert (at, capped) == (ist(2027, 3, 2, 11, 0), False)
    with pytest.raises(events.EventError):
        events.snooze_time("2h", ist(2027, 3, 1, 10), "Asia/Kolkata", FAR)


# ── Snooze through the API and the dispatcher ────────────────────────────────
def test_snooze_one_hour_fires_once(lawyer, monkeypatch):
    clock = Clock(monkeypatch, ist(2027, 3, 9, 9, 0))
    ev = _event(lawyer)                                                # 1 day before = 9 Mar 10:00
    clock.set(ist(2027, 3, 9, 10, 0))
    assert events.dispatch_due() == 1 and len(_reminder_notes(lawyer)) == 1
    clock.set(ist(2027, 3, 9, 10, 5))
    r = _snooze(lawyer, ev["id"], "1h")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["snoozed_until_utc"] == events.utc_str(ist(2027, 3, 9, 11, 5)) and out["snooze_capped"] is False
    snz = [x for x in out["reminder_status"] if x["rule"].startswith("snooze:")]
    assert [(x["channel"], x["status"]) for x in snz] == [("in_app", "pending")]
    clock.set(ist(2027, 3, 9, 11, 4))
    assert events.dispatch_due() == 0
    clock.set(ist(2027, 3, 9, 11, 5))
    assert events.dispatch_due() == 1
    notes = _reminder_notes(lawyer)
    assert len(notes) == 2 and notes[0]["title"].startswith("Snoozed reminder") and "Final arguments" in notes[0]["title"]
    clock.set(ist(2027, 3, 9, 12, 0))
    assert events.dispatch_due() == 0 and len(_reminder_notes(lawyer)) == 2   # fired once


def test_snooze_tomorrow_morning_across_midnight_and_near_the_hearing(lawyer, monkeypatch):
    clock = Clock(monkeypatch, ist(2027, 3, 8, 23, 30))
    ev = _event(lawyer, event_time="09:00")                            # hearing 10 Mar 09:00
    out = _snooze(lawyer, ev["id"], "tomorrow").json()
    assert out["snoozed_until_utc"] == events.utc_str(ist(2027, 3, 9, 9, 0)) and not out["snooze_capped"]
    clock.set(ist(2027, 3, 9, 0, 20))                                  # after midnight: still this morning
    out = _snooze(lawyer, ev["id"], "tomorrow").json()
    assert out["snoozed_until_utc"] == events.utc_str(ist(2027, 3, 9, 9, 0))
    clock.set(ist(2027, 3, 9, 21, 0))                                  # the evening before: capped at 08:45
    out = _snooze(lawyer, ev["id"], "tomorrow").json()
    assert out["snoozed_until_utc"] == events.utc_str(ist(2027, 3, 10, 8, 45)) and out["snooze_capped"] is True
    clock.set(ist(2027, 3, 10, 8, 50))                                 # 10 minutes before: refused
    r = _snooze(lawyer, ev["id"], "1h")
    assert r.status_code == 400 and "15 minutes" in r.json()["detail"]
    assert len([x for x in _rows(ev["id"]) if x["status"] == "pending"]) == 1   # the earlier snooze stands


def test_snoozing_again_replaces_and_never_duplicates(lawyer, monkeypatch):
    monkeypatch.setattr(config, "SMTP_HOST", "smtp.example.test")
    monkeypatch.setattr(config, "SMTP_FROM", "noreply@example.test")
    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    FakeSMTP.sent, FakeSMTP.fail = [], 0
    clock = Clock(monkeypatch, ist(2027, 3, 1, 15, 0))
    ev = _event(lawyer, email_reminders=True)
    for _ in range(3):                                                 # three clicks, one waiting snooze
        assert _snooze(lawyer, ev["id"], "1h").status_code == 200
    _snooze(lawyer, ev["id"], "tomorrow")
    rows = _rows(ev["id"])
    assert [(r["channel"], r["status"]) for r in rows] == [("email", "pending"), ("in_app", "pending")]
    assert {r["remind_at_utc"] for r in rows} == {events.utc_str(ist(2027, 3, 2, 9, 0))}   # the latest choice
    clock.set(ist(2027, 3, 2, 9, 0))
    assert events.dispatch_due() == 2                                  # one in-app + one e-mail
    assert len(_reminder_notes(lawyer)) == 1 and len(FakeSMTP.sent) == 1
    assert events.dispatch_due() == 0 and len(FakeSMTP.sent) == 1
    # Snoozing a snooze that already fired makes one more, which also fires once.
    _snooze(lawyer, ev["id"], "1h")
    assert [r["rule"] for r in _rows(ev["id"]) if r["status"] == "pending"] == ["snooze:2", "snooze:2"]
    clock.set(ist(2027, 3, 2, 10, 0))
    assert events.dispatch_due() == 2 and len(_reminder_notes(lawyer)) == 2 and len(FakeSMTP.sent) == 2
    assert events.dispatch_due() == 0


def test_a_waiting_snooze_follows_the_entry(lawyer, monkeypatch):
    Clock(monkeypatch, ist(2027, 3, 1, 15, 0))
    ev = _event(lawyer, email_reminders=True)
    _snooze(lawyer, ev["id"], "1h")
    # Editing the notes keeps it; turning e-mail off drops only its e-mail copy.
    lawyer.patch(f"/api/calendar/events/{ev['id']}", json={"description": "Bring the paper book"})
    assert len(_rows(ev["id"])) == 2
    lawyer.patch(f"/api/calendar/events/{ev['id']}", json={"email_reminders": False})
    assert [r["channel"] for r in _rows(ev["id"])] == ["in_app"]
    # Completing withdraws it, and reopening does not bring it back.
    lawyer.patch(f"/api/calendar/events/{ev['id']}", json={"status": "completed"})
    assert _rows(ev["id"]) == []
    lawyer.patch(f"/api/calendar/events/{ev['id']}", json={"status": "scheduled"})
    assert _rows(ev["id"]) == []
    # A new date withdraws it too.
    _snooze(lawyer, ev["id"], "1h")
    lawyer.patch(f"/api/calendar/events/{ev['id']}", json={"event_date": "2027-03-20"})
    assert _rows(ev["id"]) == []
    # Moved to the Trash: withdrawn, and the dispatcher stays quiet.
    _snooze(lawyer, ev["id"], "1h")
    assert lawyer.delete(f"/api/calendar/events/{ev['id']}").status_code == 200
    assert _rows(ev["id"]) == [] and events.dispatch_due() == 0


def test_only_the_owner_can_snooze(lawyer, fake, monkeypatch):  # noqa: F811
    Clock(monkeypatch, ist(2027, 3, 1, 15, 0))
    ev = _event(lawyer)
    person(fake, "b@example.com", "advocate")
    other = signed_in("b@example.com")
    assert _snooze(other, ev["id"], "1h").status_code == 404           # someone else's entry does not exist for them
    person(fake, "admin@example.com", "admin")
    assert _snooze(signed_in("admin@example.com"), ev["id"], "1h").status_code == 404   # calendars are private
    assert _snooze(guest(), ev["id"], "1h").status_code == 401
    assert _rows(ev["id"]) == []
    assert _snooze(lawyer, ev["id"], "next_week").status_code == 422
    lawyer.patch(f"/api/calendar/events/{ev['id']}", json={"status": "cancelled"})
    assert _snooze(lawyer, ev["id"], "1h").status_code == 400
    with db.system():
        assert not db.conn().execute("SELECT 1 FROM audit_log WHERE action='calendar.snooze'").fetchone()


# ── Wording ──────────────────────────────────────────────────────────────────
NEW_KEYS = ("cal.r_3d", "cal.r_snooze", "cal.snooze", "cal.snooze_1h", "cal.snooze_tomorrow", "cal.snoozed",
            "cal.snoozed_capped", "cal.snooze_hint")


def test_new_text_is_in_english_hindi_and_marathi():
    web = Path(__file__).resolve().parents[1] / "web" / "i18n"
    en, hi, mr = (json.loads((web / f"{c}.json").read_text("utf-8")) for c in ("en", "hi", "mr"))
    for k in NEW_KEYS:
        assert en[k] and hi[k] and mr[k], k
        assert hi[k] != en[k] and mr[k] != en[k], k                    # translated, not copied
    assert "3" in hi["cal.r_3d"] and "3" in mr["cal.r_3d"]
    assert all(f"cal.r_{r}" in en for r in events.RULES)               # every option has a label
