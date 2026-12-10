"""Offline tests for step 6c (asbot/exits.py + cogs/exits.py): resign with a notice of 0-14 days, cancel, the seat
ends after the last day, Talk first, Alumni, /rejoin within 90 days (only after leaving yourself), who answers it,
and the My Desk buttons. Nothing connects to Discord: python tests/test_exits.py"""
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

from asbot import crew, db, exits as ex  # noqa: E402
from asbot.cogs import desk as dk, exits as emod, hq as hqmod  # noqa: E402

KIAN = 1324764902451314698
HEAD, SUP, SEN, JUN, OTHERHEAD, NOBODY = 51, 52, 53, 54, 55, 56
NOW = dt.datetime(2026, 12, 2, 12, 0, tzinfo=dt.timezone.utc).timestamp()
DAY = 86400


def seat(uid, team, rank, mgr=None, status="active"):
    crew.save(crew.Seat(uid, team, rank, 0, mgr, 0, NOW - 100 * DAY, status))


def fresh():
    crew.tables()
    ex.tables()
    for t in ("crew", "seat_log", "hq_exits", "hq_rejoins", "kv"):
        db.run(f"DELETE FROM {t}")
    seat(HEAD, "qa", "head")
    seat(SUP, "qa", "supervisor")
    seat(SEN, "qa", "senior", SUP)
    seat(JUN, "qa", "junior", SUP)
    seat(OTHERHEAD, "support", "head")


def plan(uid=JUN, days=3, at=NOW, alumni=True):
    with mock.patch.object(db, "now", return_value=at):
        return ex.plan(uid, days, "school", alumni, at)


def test_parse_days():
    assert [ex.parse_days(x) for x in ("", "0", "now", "Today", "14", "3")] == [0, 0, 0, 0, 14, 3]
    assert [ex.parse_days(x) for x in ("15", "-1", "abc", "2.5")] == [None] * 4
    assert ex.yes("Yes") and ex.yes("ja") and not ex.yes("no") and not ex.yes("")


def test_plan_cancel_and_when_it_ends():
    fresh()
    assert plan(NOBODY)[0] == "You don't hold a seat."
    err, eid = plan()
    assert err is None and ex.get(eid)["last_day"] == "2026-12-05"
    assert plan()[0].startswith("You already resigned (last day 2026-12-05)")
    assert ex.due(NOW) == [] and ex.due(NOW + 3 * DAY) == [], "they're staff through their last day"
    assert [r["id"] for r in ex.due(NOW + 4 * DAY)] == [eid], "the day after"
    assert ex.cancel(JUN) is None and ex.cancel(JUN) == "You have no resignation waiting."
    assert ex.due(NOW + 4 * DAY) == []
    _, now_id = plan(SEN, 0)
    assert [r["id"] for r in ex.due(NOW)] == [now_id], "0 days = at once"
    assert [h["what"] for h in crew.history(JUN, 5)][:2] == ["Resignation cancelled", "Resignation planned"]


def removed(uid, reason, at):
    db.run("INSERT INTO seat_log(user_id, by_id, what, reason, at) VALUES(?,?,?,?,?)", uid, uid,
           "QA Junior -> removed", reason, at)
    seat(uid, "qa", "junior", SUP, status="former")


def test_who_can_rejoin():
    fresh()
    assert ex.can_rejoin(JUN, NOW)[0] == "You already hold a seat."
    assert ex.can_rejoin(NOBODY, NOW)[0].startswith("You weren't staff")
    removed(JUN, "Resigned: school", NOW - 10 * DAY)
    err, s = ex.can_rejoin(JUN, NOW)
    assert err is None and (s.team, s.rank) == ("qa", "junior")
    assert ex.can_rejoin(JUN, NOW + 81 * DAY)[0].startswith("It's been more than 90 days")
    ex.add_rejoin(JUN, "qa", "junior")
    assert ex.can_rejoin(JUN, NOW)[0].startswith("Your rejoin request is already waiting")
    removed(SEN, "left Staff HQ (24 h)", NOW - DAY)
    assert ex.can_rejoin(SEN, NOW)[0] is None, "leaving HQ without resigning counts as resigning"
    removed(SUP, "rude to players", NOW - DAY)
    assert ex.can_rejoin(SUP, NOW)[0].startswith("Only people who resigned"), "removed people apply again"


def test_who_answers_a_rejoin():
    fresh()
    seats = crew.all_seats()
    r = ex.get_rejoin(ex.add_rejoin(JUN, "qa", "junior"))
    assert ex.rejoin_block(r, HEAD, seats, False) is None
    assert ex.rejoin_block(r, OTHERHEAD, seats, False) == "The Head of their team answers this."
    assert ex.rejoin_block(r, SUP, seats, False) == "The Head of their team answers this."
    assert ex.rejoin_block(r, JUN, seats, True) == "Nobody approves their own return."
    big = ex.get_rejoin(ex.add_rejoin(SUP, "qa", "supervisor"))
    assert "Only Kian can" in ex.rejoin_block(big, HEAD, seats, False)
    assert ex.rejoin_block(big, KIAN, seats, True) is None


# ---------- the cog ----------
def make_cog(hqc=None):
    with mock.patch.object(emod.Exits, "__init__", lambda self, bot: None):
        c = emod.Exits(None)
    c.bot = NS(get_cog=lambda n: hqc if n == "HQ" else None, get_guild=lambda g: None, get_user=lambda u: None)
    c.dm = mock.AsyncMock(return_value=True)
    c.hq_log = mock.AsyncMock()
    c.hq = lambda: None
    return c


def fake_hq():
    """The real HQ.remove_seat / set_seat with Discord stubbed out."""
    me = NS(bot=NS(get_cog=lambda n: None), sync_roles=mock.AsyncMock(), sync_access=mock.AsyncMock(),
            rehome_crew=mock.AsyncMock(), hq=lambda: None, dm=mock.AsyncMock(), hq_log=mock.AsyncMock(),
            pass_raise=mock.AsyncMock())
    me.remove_seat = lambda *a, **k: hqmod.HQ.remove_seat(me, *a, **k)
    me.set_seat = lambda *a, **k: hqmod.HQ.set_seat(me, *a, **k)
    return me


def test_resign_now_ends_the_seat_and_allows_rejoin():
    fresh()
    c = make_cog(fake_hq())
    out = asyncio.run(c.resign(JUN, 0, "exams", True))
    assert out.startswith("Done.") and crew.get(JUN).status == "former"
    boss_dm = c.dm.call_args_list[0]
    assert boss_dm.args[0] == SUP and boss_dm.kwargs["view"].children[0].custom_id.startswith("asbot:exit:talk:")
    assert db.kv_get(f"alumni:{JUN}") and ex.can_rejoin(JUN, db.now())[0] is None, "the removal reads as Resigned"


def test_resign_later_cancel_and_loop():
    fresh()
    hqc = fake_hq()
    c = make_cog(hqc)
    with mock.patch.object(db, "now", return_value=NOW):
        assert "2026-12-05" in asyncio.run(c.resign(SEN, 3, "", False))
    assert crew.get(SEN).status == "active"
    assert asyncio.run(c.talk(JUN, ex.pending(SEN)["id"])) == "Only the people above them can ask this."
    assert asyncio.run(c.talk(SUP, ex.pending(SEN)["id"])) == "Sent them a DM."
    assert asyncio.run(c.cancel(SEN)).startswith("Cancelled") and not ex.pending(SEN)
    with mock.patch.object(db, "now", return_value=NOW):
        asyncio.run(c.resign(SEN, 1, "", False))
    for r in ex.due(NOW + 2 * DAY):
        asyncio.run(c.finish(r))
    assert crew.get(SEN).status == "former" and not db.kv_get(f"alumni:{SEN}")
    assert ex.due(NOW + 3 * DAY) == [], "once"


def test_rejoin_command_and_answers():
    fresh()
    hqc = fake_hq()
    c = make_cog(hqc)
    asyncio.run(c.resign(JUN, 0, "", False))
    i = NS(user=NS(id=JUN), response=NS(send_message=mock.AsyncMock(), defer=mock.AsyncMock()),
           followup=NS(send=mock.AsyncMock()))
    asyncio.run(emod.Exits.rejoin.callback(c, i))
    assert "Sent to the Head" in i.followup.send.call_args.args[0] and i.response.defer.await_count == 1
    rid = db.one("SELECT id FROM hq_rejoins WHERE user_id=?", JUN)["id"]
    assert any(call.args[0] == HEAD for call in c.dm.call_args_list), "the Head gets the card by DM"
    c.fetch_user = None
    c.bot.fetch_user = mock.AsyncMock(return_value=NS(id=JUN, bot=False, mention=f"<@{JUN}>"))
    assert asyncio.run(c.answer_rejoin(NS(id=OTHERHEAD), True, rid)) == "The Head of their team answers this."
    out = asyncio.run(c.answer_rejoin(NS(id=HEAD), True, rid))
    s = crew.get(JUN)
    assert s.status == "active" and (s.team, s.rank) == ("qa", "junior") and "Junior QA" in out
    assert ex.get_rejoin(rid)["state"] == "approved"
    assert asyncio.run(c.answer_rejoin(NS(id=HEAD), True, rid)) == "This request is already answered."


def test_rejoin_declined_is_kind():
    fresh()
    c = make_cog(fake_hq())
    removed(JUN, "Resigned", NOW)
    rid = ex.add_rejoin(JUN, "qa", "junior")
    assert asyncio.run(c.answer_rejoin(NS(id=HEAD), False, rid)).startswith("Saved")
    assert ex.get_rejoin(rid)["state"] == "declined" and c.dm.call_args.args[0] == JUN
    assert crew.get(JUN).status == "former"


def test_my_desk_resign_buttons():
    fresh()
    ids = lambda v: [getattr(x, "custom_id", None) for x in v.walk_children()]  # noqa: E731
    assert "asbot:hqdesk:resign" in ids(dk.Desk.desk_view(dk.Desk.__new__(dk.Desk), JUN))
    plan(JUN, 5, at=db.now())
    assert "asbot:hqdesk:unresign" in ids(dk.Desk.desk_view(dk.Desk.__new__(dk.Desk), JUN))
    assert not any("resign" in (x or "") for x in ids(dk.Desk.desk_view(dk.Desk.__new__(dk.Desk), NOBODY)))


def test_cog_registered_and_guarded():
    assert '"asbot.cogs.exits"' in (ROOT / "bot.py").read_text(encoding="utf-8")
    assert "@guarded" in (ROOT / "asbot/cogs/exits.py").read_text(encoding="utf-8")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
