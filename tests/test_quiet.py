"""Offline tests for the quiet ladder (asbot/quiet.py + cogs/quiet.py): day 5 / 8 / 14, leave pauses it, new work
restarts it, "7 more days", only the chain may move someone to Alumni, and /rejoin stays open. python tests/test_quiet.py"""
import asyncio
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

from asbot import crew, db, exits, quiet  # noqa: E402
from asbot.cogs import quiet as qmod  # noqa: E402

DAY = 86400
T0 = 1_800_000_000.0


def fresh():
    crew.tables()
    exits.tables()
    for tb in ("crew", "hq_work", "hq_leave", "hq_shifts", "seat_log", "kv"):
        db.run(f"DELETE FROM {tb}")


def seat(uid, team, rank, manager=None, since=T0):
    crew.save(crew.Seat(uid, team, rank, staff_no=uid, manager_id=manager, since=since))


def test_ladder_days():
    fresh()
    seat(10, "qa", "head")
    seat(20, "qa", "supervisor")
    seat(30, "qa", "junior", 20)
    db.run("INSERT INTO hq_work(ref, user_id, kind, at) VALUES('w', 30, 'qa', ?)", T0)
    assert quiet.due(30, T0 + 4 * DAY) is None
    assert quiet.due(30, T0 + 5 * DAY + 60) == "dm"
    quiet.mark(30, "dm")
    assert quiet.due(30, T0 + 6 * DAY) is None
    assert quiet.due(30, T0 + 8 * DAY + 60) == "sup"
    quiet.mark(30, "sup")
    assert quiet.quiet_for_manager(20, T0 + 9 * DAY) == [(30, 9)]
    assert quiet.due(30, T0 + 14 * DAY + 60) == "head"
    quiet.mark(30, "head")
    assert quiet.due(30, T0 + 20 * DAY) is None
    quiet.extend(30, T0 + 15 * DAY)                                   # Head: 7 more days
    assert quiet.due(30, T0 + 16 * DAY) is None and quiet.due(30, T0 + 21 * DAY) is None
    assert quiet.due(30, T0 + 22 * DAY + 60) == "head"                # the card comes back 7 days later
    db.run("INSERT INTO hq_work(ref, user_id, kind, at) VALUES('w2', 30, 'qa', ?)", T0 + 23 * DAY)
    assert quiet.due(30, T0 + 24 * DAY) is None                       # real work: a new count
    assert quiet.due(30, T0 + 28 * DAY + 60) == "dm"
    db.run("INSERT INTO hq_work(ref, user_id, kind, at) VALUES('c', 30, 'chat_day', ?)", T0 + 28 * DAY)
    assert quiet.base(30, T0 + 28 * DAY + 61) == T0 + 23 * DAY         # chat never counts


def test_leave_and_new_seats_pause_it():
    fresh()
    seat(30, "support", "junior", since=T0)
    db.run("INSERT INTO hq_leave(user_id, start, end_day, category, status, created) VALUES(30, ?, ?, 'school', "
           "'approved', ?)", "2027-01-16", "2027-01-25", T0)            # T0 = 2027-01-15 08:00 UTC
    assert quiet.due(30, T0 + 5 * DAY) is None                        # on leave
    assert quiet.base(30, T0 + 12 * DAY) == quiet._day_start("2027-01-26")   # the count starts after leave
    assert quiet.due(30, T0 + 12 * DAY) is None
    seat(31, "support", "trainee", since=T0 + 10 * DAY)
    assert quiet.due(31, T0 + 12 * DAY) is None                       # a new seat has 5 days
    exits.plan(31, 7, "school", True, T0 + 15 * DAY)                  # resigning: paused
    assert quiet.due(31, T0 + 16 * DAY) is None


def test_buttons_and_alumni():
    fresh()
    seat(10, "qa", "head")
    seat(20, "qa", "supervisor")
    seat(30, "qa", "junior", 20)
    removed, dms = [], []

    async def remove_seat(actor, uid, reason, auto=False):
        removed.append((actor, uid, reason))
        return "removed"

    async def dm(uid, **kw):
        dms.append(uid)
    hq = NS(remove_seat=remove_seat, dm=dm)
    bot = NS(get_cog=lambda n: hq if n == "HQ" else None, get_guild=lambda gid: None, user=NS(id=1))
    with mock.patch.object(qmod.Quiet, "__init__", lambda self, b: setattr(self, "bot", b)):
        cog = qmod.Quiet(bot)
    said = []

    def it(uid):
        resp = NS(send_message=mock.AsyncMock(side_effect=lambda *a, **k: said.append(a[0] if a else k)),
                  edit_message=mock.AsyncMock(side_effect=lambda **k: said.append(k)), defer=mock.AsyncMock(),
                  send_modal=mock.AsyncMock())
        return NS(user=NS(id=uid), response=resp, followup=NS(send=mock.AsyncMock()))

    async def run():
        await cog.press(it(99), "back", 30)
        assert "person it was sent to" in said[-1]
        await cog.press(it(30), "back", 30)
        assert quiet.state(30).get("back")
        await cog.press(it(20), "alum", 30)                           # a Supervisor can't
        assert "Only the Head of their team" in said[-1]
        await cog.press(it(10), "alum", 30)                           # the Head gets a confirm first
        assert "Move <@30> to Alumni?" in said[-1] and not removed
        await cog.press(it(10), "alumyes", 30)
        assert removed == [(10, 30, "Moved to Alumni (quiet 14+ days) by the Head")] and dms == [30]
    asyncio.run(run())
    assert any("Moved to Alumni".startswith(x) for x in exits.SELF_LEFT)   # /rejoin stays open
    assert "asbot.cogs.quiet" in (ROOT / "bot.py").read_text(encoding="utf-8")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
