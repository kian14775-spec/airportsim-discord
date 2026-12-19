"""Offline tests for QA test sessions (asbot/qasessions.py + cogs/qasessions.py, step 5b): reading "when" in plain
words, join / leave / full, reminders + start + end happen once, roll call + "I tested the list", the debrief and who
earns Miles, cancel, the buttons on each card and who may press them. Nothing connects to Discord:
python tests/test_qasessions.py"""
import datetime as dt
import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ASBOT_DATA", tempfile.mkdtemp())
os.environ.setdefault("GUILD_ID", "1347984080842788914")

import discord  # noqa: E402

from asbot import crew, db, qa, qasessions as qs, retest  # noqa: E402
from asbot.cogs import qasessions as smod  # noqa: E402

KIAN = 1324764902451314698
HOST, A, B, C, D, TRAINEE, SUPERVISOR, OUTSIDER = 21, 22, 23, 24, 25, 26, 27, 999
UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 4, 10, 0, tzinfo=UTC).timestamp()    # Friday 12:00 at UTC+2
TZ = 120


def utc(*a) -> float:
    return dt.datetime(*a, tzinfo=UTC).timestamp()


def fresh():
    qs.tables()
    qa.tables()
    crew.tables()
    retest.tables()
    for t in ("qa_sessions", "qa_bugs", "qa_log", "crew", "kv", "dev_items", "fix_checks"):
        db.run(f"DELETE FROM {t}")
    for uid, rank in ((HOST, "senior"), (A, "junior"), (B, "junior"), (C, "trainee"), (D, "junior"),
                      (TRAINEE, "trainee"), (SUPERVISOR, "supervisor")):
        crew.save(crew.Seat(uid, "qa", rank, 0, None, 0, 0, "active"))


def session(start=None, created_ago=48 * 3600, slots=8, minutes=60):
    with mock.patch.object(db, "now", return_value=(start or NOW + 30 * 3600) - created_ago):
        return qs.create("A320 cargo doors · build 0.9.3", ["- open every door", "", "* close them"],
                         start or NOW + 30 * 3600, slots, HOST, minutes=minutes)["id"]


def ids(view) -> list:
    return [getattr(c, "custom_id", None) for c in view.walk_children()
            if isinstance(c, (discord.ui.Button, discord.ui.DynamicItem))]


# ---------- "when" ----------
def test_parse_when():
    p = lambda t: qs.parse_when(t, TZ, NOW)  # noqa: E731
    assert p("2026-12-06 18:00") == utc(2026, 12, 6, 16, 0)
    assert p("6/12 18:00") == utc(2026, 12, 6, 16, 0), "day/month"
    assert p("sun 18:00") == p("Sunday 18:00") == p("2026-12-06 18:00")
    assert p("tomorrow 6pm") == p("tmr 18:00") == p("tomorrow at 18:00") == utc(2026, 12, 5, 16, 0)
    assert p("tonight 8pm") == p("today 20:00") == p("20:00") == p("20h00") == utc(2026, 12, 4, 18, 0)
    assert p("09:00") == utc(2026, 12, 5, 7, 0), "a time already gone today = tomorrow"
    assert p("fri 09:00") == utc(2026, 12, 11, 7, 0), "Friday 09:00 said on Friday at 12:00 = next Friday"
    assert p("6.30pm") == utc(2026, 12, 4, 16, 30)
    assert qs.parse_when("sat 18:00", -300, NOW) == utc(2026, 12, 5, 23, 0), "UTC-5"
    for bad in ("2026-11-01 18:00", "2027-06-01 18:00", "today 09:00", "tomorrow 25:00", "31/2 10:00",
                "next week", "", "13pm"):
        assert p(bad) is None, bad


def test_create_cleans_and_clamps():
    fresh()
    r = qs.get(session(slots=0))
    assert qs.jl(r["checklist"]) == ["open every door", "close them"] and r["slots"] == 1
    assert qs.get(session(slots=99))["slots"] == 25
    assert r["minutes"] == 60 and r["state"] == "planned"


# ---------- joining ----------
def test_join_leave_full():
    fresh()
    s = session(slots=2)
    assert qs.join(s, A) is None and "on the list already" in qs.join(s, A)
    assert qs.join(s, B) is None and qs.join(s, C).startswith("It's full")
    assert qs.leave(s, C) == "You weren't on the list."
    assert qs.leave(s, B) is None and qs.join(s, C) is None
    assert qs.jl(qs.get(s)["joined"]) == [A, C]
    qs.due(NOW + 31 * 3600)          # live now
    assert qs.leave(s, A) == "It started already."
    qs.due(NOW + 33 * 3600)          # ended
    assert qs.join(s, D) == "It's over."


# ---------- the clock ----------
def test_reminders_start_end_once():
    fresh()
    s = session()                     # starts in 30 h, planned 2 days before
    start = NOW + 30 * 3600
    assert qs.due(NOW) == []
    assert qs.due(start - 23 * 3600) == [(s, "r24")]
    assert qs.due(start - 22 * 3600) == [], "once"
    assert qs.due(start - 14 * 60) == [(s, "r15")]
    assert qs.due(start + 1) == [(s, "start")] and qs.get(s)["state"] == "live"
    assert qs.due(start + 30 * 60) == []
    assert qs.due(start + 3601) == [(s, "end")] and qs.get(s)["state"] == "ended"
    assert qs.due(start + 9999) == []


def test_late_plans_skip_the_24h_dm_and_a_down_bot_still_ends():
    fresh()
    s = session(created_ago=3 * 3600)          # planned 3 h before: no "tomorrow" DM
    start = NOW + 30 * 3600
    assert qs.due(start - 150 * 60) == []
    assert qs.due(start - 10 * 60) == [(s, "r15")]
    fresh()
    s = session()
    assert qs.due(start + 2 * 3600) == [(s, "start"), (s, "end")], "bot down the whole time: thread + debrief"
    assert qs.get(s)["state"] == "ended"


def test_cancel():
    fresh()
    s = session()
    qs.join(s, A)
    assert qs.cancel(s) is None and qs.get(s)["state"] == "cancelled"
    assert qs.cancel(s), "twice"
    assert qs.due(NOW + 31 * 3600) == [], "a cancelled session never starts"
    s2 = session()
    qs.due(NOW + 31 * 3600)
    assert qs.cancel(s2) == "It started already."


# ---------- roll call + debrief ----------
def test_roll_call_and_debrief():
    fresh()
    s = session()
    for u in (A, B, C):
        qs.join(s, u)
    assert qs.here(s, A) == "It isn't on right now."
    qs.due(NOW + 30 * 3600 + 1)
    assert qs.tested(s, A) == "Press **I'm here** first."
    assert qs.here(s, A) is None and "pressed it already" in qs.here(s, A)
    assert qs.here(s, B) is None and qs.here(s, D) is None, "walk-ins count"
    assert qs.tested(s, B) is None and qs.tested(s, B) is None
    a_bug = qa.add("Door clips the wing", "Open door 2, it goes into the wing", reporter=A, source="tester",
                   session_id=s)["id"]
    qa.add("Other bug", "not in the session", reporter=D, source="tester")
    qa.add("C's bug", "logged but never came", reporter=C, source="tester", session_id=s)
    d = qs.debrief(s)
    assert d["joined"] == [A, B, C, D] and d["present"] == [A, B, D]
    assert d["no_show"] == [C] and d["done"] == [B]
    assert [b for b, _ in d["bugs"]][0] == a_bug and len(d["bugs"]) == 2
    assert d["earned"] == [A, B], "roll call AND (a bug OR the list); C wasn't there, D did nothing"
    text = " ".join(getattr(x, "content", "") for x in smod.debrief_view(qs.get(s), d).walk_children())
    assert "were here" in text and "New bugs: 2" in text and "No-show" not in text, "nobody is named and shamed"


def test_loop_is_guarded_and_cog_registered():
    src = (ROOT / "bot.py").read_text(encoding="utf-8")
    assert '"asbot.cogs.qasessions"' in src
    assert "@guarded" in (ROOT / "asbot/cogs/qasessions.py").read_text(encoding="utf-8")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
