"""Offline tests for QA test sessions (asbot/qasessions.py + cogs/qasessions.py, step 5b): reading "when" in plain
words, join / leave / full, reminders + start + end happen once, roll call + "I tested the list", the debrief and who
earns Miles, cancel, the buttons on each card and who may press them. Nothing connects to Discord:
python tests/test_qasessions.py"""
import asyncio
import datetime as dt
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ASBOT_DATA", tempfile.mkdtemp())
os.environ.setdefault("GUILD_ID", "1347984080842788914")

import discord  # noqa: E402

from asbot import crew, db, devboard as dv, qa, qasessions as qs, retest  # noqa: E402
from asbot.cogs import qa as qmod, qasessions as smod  # noqa: E402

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
    assert qs.join(s, A) is None and qs.join(s, A).startswith("You're already")
    assert qs.join(s, B) is None and qs.join(s, C).startswith("It's full")
    assert qs.leave(s, C) == "You aren't in this session."
    assert qs.leave(s, B) is None and qs.join(s, C) is None
    assert qs.jl(qs.get(s)["joined"]) == [A, C]
    qs.due(NOW + 31 * 3600)          # live now
    assert qs.leave(s, A) == "You can't leave it now."
    qs.due(NOW + 33 * 3600)          # ended
    assert qs.join(s, D) == "This session is over."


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
    assert qs.cancel(s2) == "Only a planned session can be cancelled."


# ---------- roll call + debrief ----------
def test_roll_call_and_debrief():
    fresh()
    s = session()
    for u in (A, B, C):
        qs.join(s, u)
    assert qs.here(s, A) == "Roll call is only open while the session is live."
    qs.due(NOW + 30 * 3600 + 1)
    assert qs.tested(s, A) == "Press **I'm here** first."
    assert qs.here(s, A) is None and qs.here(s, A) == "You're already on the roll call."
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
    text = smod.debrief_text(qs.get(s), d)
    assert "QA-" in text and "No-shows" in text


# ---------- cards + buttons ----------
def test_cards_show_the_right_buttons():
    fresh()
    s = session()
    assert ids(smod.card_view(qs.get(s))) == [f"asbot:qss:{a}:{s}" for a in ("join", "leave", "cancel")]
    assert ids(smod.roll_view(qs.get(s))) == [f"asbot:qss:here:{s}", f"asbot:rtb:next:{s}", f"asbot:qss:log:{s}",
                                              f"asbot:qss:done:{s}"], "Test a fix sits in the roll call"
    qs.due(NOW + 30 * 3600 + 1)
    qs.set_thread(s, 777)
    v = smod.card_view(qs.get(s))
    assert ids(v) == [] and any("<#777>" in getattr(x, "content", "") for x in v.walk_children())
    qs.due(NOW + 40 * 3600)
    assert ids(smod.card_view(qs.get(s))) == []
    assert ids(smod.guide_view([])) == ["asbot:help:hb_qa"], "no planner in #test-sessions (My Desk + qa-supervisors)"


def inter(uid, channel=None):
    cog = NS(dm=mock.AsyncMock(), refresh=mock.AsyncMock(), post_session=mock.AsyncMock(),
             fixes_changed=mock.Mock())
    return NS(user=NS(id=uid), channel=channel, client=NS(get_cog=lambda n: cog if n == "QASessions" else None),
              response=NS(send_message=mock.AsyncMock(), send_modal=mock.AsyncMock(), defer=mock.AsyncMock()),
              followup=NS(send=mock.AsyncMock())), cog


def said(i) -> str:
    return i.response.send_message.call_args.args[0]


def press(act, sid, uid):
    i, cog = inter(uid)
    asyncio.run(smod.SessionButton(act, sid).callback(i))
    return i, cog


def test_who_may_press_what():
    fresh()
    i, _ = inter(TRAINEE)
    asyncio.run(smod.PlanButton().callback(i))
    assert not i.response.send_modal.called and "Senior" in said(i), "hosting is a Senior duty"
    for uid in (HOST, KIAN):
        i, _ = inter(uid)
        asyncio.run(smod.PlanButton().callback(i))
        assert isinstance(i.response.send_modal.call_args.args[0], smod.PlanModal)
    s = session()
    i, _ = press("join", s, OUTSIDER)
    assert "QA team" in said(i) and qs.jl(qs.get(s)["joined"]) == []
    i, cog = press("join", s, A)
    assert "You're in" in said(i) and qs.jl(qs.get(s)["joined"]) == [A] and cog.refresh.called
    i, _ = press("log", s, A)
    assert "isn't live" in said(i) and not i.response.send_modal.called
    i, _ = press("cancel", s, B)
    assert "host" in said(i) and qs.get(s)["state"] == "planned", "a Junior can't cancel someone else's session"
    qs.due(NOW + 30 * 3600 + 1)
    i, _ = press("log", s, A)
    m = i.response.send_modal.call_args.args[0]
    assert isinstance(m, qmod.LogModal) and m.session_id == s, "bugs from the thread count for the session"
    s2 = session()
    qs.join(s2, A)
    i, cog = press("cancel", s2, SUPERVISOR)
    assert qs.get(s2)["state"] == "cancelled" and cog.dm.call_args.args[0] == A, "joined testers get a DM"


def plan(uid, what, when, tz, slots="8", items="", posted=True):
    m = smod.PlanModal(uid)
    for f, v in (("what", what), ("when", when), ("tz", tz), ("slots", slots), ("items", items)):
        getattr(m, f)._value = v
    i, cog = inter(uid)
    cog.post_session.return_value = NS(jump_url="https://discord.com/x") if posted else None
    with mock.patch.object(db, "now", return_value=NOW):
        asyncio.run(m.on_submit(i))
    return i, cog


def test_plan_form():
    fresh()
    assert smod.PlanModal(HOST).tz.default == "UTC+2", "a seat with no time zone gets the default"
    i, _ = plan(HOST, "Doors", "sat 18:00", "banana")
    assert "time zone" in said(i)
    i, _ = plan(HOST, "Doors", "someday", "+2")
    assert "can't read that time" in said(i)
    assert not db.q("SELECT 1 FROM qa_sessions")
    i, cog = plan(HOST, "Doors · build 9", "sat 18:00", "+2", "x", "open\nclose")
    r = qs.get(cog.post_session.call_args.args[0])
    assert r["start"] == utc(2026, 12, 5, 16, 0) and r["slots"] == 8 and qs.jl(r["checklist"]) == ["open", "close"]
    assert "Planned for" in i.followup.send.call_args.args[0]
    i, cog = plan(HOST, "Doors", "sat 18:00", "+2", posted=False)
    assert qs.get(cog.post_session.call_args.args[0])["state"] == "cancelled", "no card = no ghost session"


def ready_fix(title):
    r, _ = dv.add("bug", title, merge=False)
    dv.set_status(r["id"], "ready", KIAN)
    retest.on_status(r["id"])
    return r["id"]


def test_the_plan_form_starts_with_the_fixes_that_wait():
    fresh()
    assert smod.PlanModal(HOST).items.default is None, "nothing waits: an empty checklist, as before"
    a, b = ready_fix("Cargo door won't close"), ready_fix("Tug won't move")
    assert smod.PlanModal(HOST).items.default == f"DEV-{a} Cargo door won't close\nDEV-{b} Tug won't move"
    i, cog = plan(HOST, "Fixes · build 12", "sat 18:00", "+2", "8", f"DEV-{a} Cargo door won't close\nFree flying")
    sid = cog.post_session.call_args.args[0]
    assert retest.waiting_for(a)["session_id"] == sid and retest.waiting_for(b)["session_id"] is None
    assert "**1** fix is on its list" in i.followup.send.call_args.args[0] and cog.fixes_changed.called
    assert smod.PlanModal(HOST).items.default == f"DEV-{b} Tug won't move", "what another session has is left out"
    i, cog = press("cancel", sid, HOST)
    assert retest.waiting_for(a)["session_id"] is None and cog.fixes_changed.called, "cancelled: the fix is free again"
    i, cog = plan(HOST, "Doors", "sat 18:00", "+2", "8", f"DEV-{a} Cargo door won't close", posted=False)
    assert retest.waiting_for(a)["session_id"] is None, "no card = the fix stays free"


def test_the_end_gives_untested_fixes_back():
    fresh()
    a, b = ready_fix("Cargo door won't close"), ready_fix("Tug won't move")
    s = qs.create("Fixes", retest.checklist(), NOW + 30 * 3600, 8, HOST)["id"]
    retest.take([a, b], s)
    qs.join(s, A)
    qs.due(NOW + 30 * 3600 + 1)
    qs.here(s, A)
    retest.record(a, A, False, "still stuck open", session_id=s)
    qs.due(NOW + 40 * 3600)
    text = smod.debrief_text(qs.get(s), qs.debrief(s))
    assert "Fixes tested (1 of 2)" in text and "still broken" in text and "not tested" in text
    self = NS(hq=lambda: NS(get_member=lambda uid: NS(id=uid)), bot=None, refresh=mock.AsyncMock(),
              fixes_changed=mock.Mock())
    with mock.patch.object(smod.points, "award") as award, mock.patch.object(smod, "channel", return_value=None):
        asyncio.run(smod.QASessions.end(self, s))
    assert [c.args[0].id for c in award.call_args_list] == [A], "testing a fix on the roll call earns the session"
    assert retest.waiting_for(b)["session_id"] is None and self.fixes_changed.called, "the untested one is free again"


def test_end_gives_miles_to_the_ones_who_earned_them():
    fresh()
    s = session()
    for u in (A, B, C):
        qs.join(s, u)
    qs.due(NOW + 30 * 3600 + 1)
    qs.here(s, A)
    qs.here(s, B)
    qs.tested(s, A)
    qs.due(NOW + 40 * 3600)
    self = NS(hq=lambda: NS(get_member=lambda uid: NS(id=uid)), bot=None, refresh=mock.AsyncMock(),
              fixes_changed=mock.Mock())
    with mock.patch.object(smod.points, "award") as award, mock.patch.object(smod, "channel", return_value=None):
        asyncio.run(smod.QASessions.end(self, s))
    assert [(c.args[0].id, c.args[1], c.args[2]) for c in award.call_args_list] == [
        (A, "test_session", f"qasession:{s}:{A}")], "B came but did nothing; C never came"
    assert self.refresh.called


def test_loop_is_guarded_and_cog_registered():
    src = (ROOT / "bot.py").read_text(encoding="utf-8")
    assert '"asbot.cogs.qasessions"' in src
    assert "@guarded" in (ROOT / "asbot/cogs/qasessions.py").read_text(encoding="utf-8")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
