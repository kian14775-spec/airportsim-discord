"""Offline tests for Staff HQ step 3 (cogs/desk.py + crew.py): active days, Miles, streak, leave rules and
approvals, Sign on / Still on? / caps, coverage, the Crew Agreement gate, Handbook pages, the ID card picture,
/staffcheck. Nothing connects to Discord: python tests/test_desk.py"""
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

from asbot import crew, db, handbook, idcard, points  # noqa: E402
from asbot.cogs import desk as deskmod  # noqa: E402

KIAN, DALZ = 1324764902451314698, 1085493941853503539
MON = dt.datetime(2026, 12, 7, 12, tzinfo=dt.timezone.utc).timestamp()   # Monday 2026-W50


def fresh():
    crew.tables()
    points._db()
    for t in ("crew", "seat_log", "raises", "day_prefs", "hq_work", "hq_shifts", "hq_leave", "duty_points", "duty_on"):
        db.run(f"DELETE FROM {t}")
    db.run("DELETE FROM kv WHERE key LIKE 'hq_%'")


def seat(uid, team, rank, mgr=None, agreed=True):
    crew.save(crew.Seat(uid, team, rank, 0, mgr))
    if agreed:
        crew.set_agreed(uid)


class FakeBot:
    guild_id = 1347984080842788914
    user = NS(id=999)

    def add_dynamic_items(self, *a):
        pass

    def get_guild(self, gid):
        return None

    def get_cog(self, name):
        return None

    def get_user(self, uid):
        return NS(id=uid, name=f"user{uid}")


def make_desk():
    with mock.patch.object(deskmod.Desk, "__init__", lambda self, bot: None):
        d = deskmod.Desk(FakeBot())
    d.bot, d.board_dirty, d.sent = FakeBot(), False, []

    async def dm(uid, **kw):
        d.sent.append((uid, kw))
        return NS(id=1)
    d.dm = dm
    return d


def test_active_days_and_streak():
    fresh()
    wk = crew.this_week(MON)
    crew.work(30, "raise_handled", "r1", MON)
    crew.work(30, "raise_handled", "r2", MON + 600)            # same day = 1 day
    db.run("INSERT INTO duty_points(user_id, dept, kind, pts, ref, at, week, note) VALUES(30,'qa','bug_confirmed',2,'b1',?,?,'')",
           MON + 86400, wk)
    db.run("INSERT INTO duty_points(user_id, dept, kind, pts, ref, at, week, note) VALUES(30,'qa','chat_day',1,'c1',?,?,'')",
           MON + 2 * 86400, wk)                               # chat never counts
    assert len(crew.active_days(30, wk)) == 2
    assert crew.week_status(30, wk) == "amber"
    crew.work(30, "x", "r3", MON + 3 * 86400)
    assert crew.week_status(30, wk) == "green"
    nxt = crew.this_week(MON + 7 * 86400)
    assert crew.streak(30, nxt) == 1 and crew.miles(30, MON, MON + 7 * 86400) == 3


def test_leave_rules():
    assert crew.leave_check("2026-12-07", "2026-12-06", "2026-12-07")[0]          # end before start
    assert crew.leave_check("2026-12-01", "2026-12-08", "2026-12-07")[0]          # back-dating
    assert crew.leave_check("2026-12-07", "2026-12-20", "2026-12-07") == (None, 14)
    assert crew.leave_approver(14) == "auto" and crew.leave_approver(15) == "supervisor"
    assert crew.leave_approver(30) == "supervisor" and crew.leave_approver(31) == "director"
    assert crew.leave_check("2027-03-01", "2027-03-02", "2026-12-07")[0]          # too far ahead
    assert crew.leave_check("bad", "2026-12-20", "2026-12-07")[0]


def test_leave_flow():
    fresh()
    d = make_desk()
    seat(10, "qa", "head")
    seat(20, "qa", "supervisor")
    seat(30, "qa", "junior", 20)
    t = deskmod.today()
    end = (dt.date.fromisoformat(t) + dt.timedelta(days=4)).isoformat()

    async def run():
        assert "approved" in await d.request_leave(NS(id=30), t, end, "school")
        assert crew.on_leave_now(30, t)
        assert "already have leave" in await d.request_leave(NS(id=30), t, t, "other")
        # 20 days -> the Supervisor
        a = (dt.date.fromisoformat(t) + dt.timedelta(days=10)).isoformat()
        b = (dt.date.fromisoformat(t) + dt.timedelta(days=29)).isoformat()
        with mock.patch.object(deskmod.Desk, "post_leave_card", new=mock.AsyncMock()):
            assert "Supervisor" in await d.request_leave(NS(id=30), a, b, "holiday")
        lid = db.one("SELECT id FROM hq_leave WHERE status='pending'")["id"]
        assert "Only a manager above this person" in await d.decide_leave(lid, NS(id=30), True)   # never themselves
        assert "Only a manager above this person" in await d.decide_leave(lid, NS(id=40), True)   # not their chain
        assert d.leave_waiting_on(20) == 1 and d.leave_waiting_on(30) == 0
        assert (await d.decide_leave(lid, NS(id=20), True)).startswith("Done")
        assert "Already" in await d.decide_leave(lid, NS(id=10), False)
        assert d.sent[-1][0] == 30
        # back early: today's leave is cancelled
        assert "Welcome back" in d.end_leave(30)
        assert not crew.on_leave_now(30, t)
    asyncio.run(run())


def test_sign_on_still_on_and_cap():
    fresh()
    d = make_desk()
    seat(30, "qa", "junior")

    async def run():
        assert "Signed on" in await d.sign_on(30)
        assert "already" in await d.sign_on(30)
        assert 30 in points.on_duty_ids()
        sh = crew.open_shift(30)
        db.run("UPDATE hq_shifts SET last_action=? WHERE id=?", db.now() - 46 * 60, sh["id"])
        with mock.patch.object(deskmod.Desk, "hq", lambda self: None):
            await deskmod.Desk.loop.coro(d)
        assert crew.open_shift(30)["asked"] and "Still on" in d.sent[-1][1]["embed"].title
        # real work clears the question
        crew.work(30, "x", "w1")
        assert crew.open_shift(30)["asked"] is None
        # no answer for 10 min -> signed off at the last action
        db.run("UPDATE hq_shifts SET asked=?, last_action=? WHERE user_id=?", db.now() - 11 * 60, db.now() - 60 * 60, 30)
        with mock.patch.object(deskmod.Desk, "hq", lambda self: None):
            await deskmod.Desk.loop.coro(d)
        assert crew.open_shift(30) is None and 30 not in points.on_duty_ids()
        # 4 h cap
        await d.sign_on(30)
        db.run("UPDATE hq_shifts SET start=?, last_action=? WHERE user_id=? AND end_at IS NULL",
               db.now() - 5 * 3600, db.now(), 30)
        with mock.patch.object(deskmod.Desk, "hq", lambda self: None):
            await deskmod.Desk.loop.coro(d)
        last = db.one("SELECT * FROM hq_shifts WHERE user_id=? ORDER BY id DESC", 30)
        assert last["end_at"] - last["start"] == 4 * 3600
        # can't sign on while on leave
        crew.tables()
        db.run("INSERT INTO hq_leave(user_id, start, end_day, category, status, created) VALUES(30,?,?,'other','approved',0)",
               deskmod.today(), deskmod.today())
        assert "on leave" in await d.sign_on(30)
    asyncio.run(run())


def test_coverage_counts_people_per_hour():
    fresh()
    base = dt.datetime(2026, 12, 7, 18, tzinfo=dt.timezone.utc).timestamp()
    db.run("INSERT INTO hq_shifts(user_id, start, last_action, end_at) VALUES(1,?,?,?)", base, base, base + 2 * 3600)
    db.run("INSERT INTO hq_shifts(user_id, start, last_action, end_at) VALUES(2,?,?,?)", base, base, base + 3600)
    cov = crew.coverage(base - 86400, base + 86400)
    assert cov[18] == 2 and cov[19] == 1 and cov[3] == 0
    assert deskmod.Desk._hours([0, 1, 2, 7]) == "00-03, 07-08 UTC"
    assert deskmod.Desk._hours([22, 23]) == "22-24 UTC"
    assert "no shifts" in deskmod.Desk._hours(list(range(24)))


def test_agreement_gate_and_handbook():
    fresh()
    d = make_desk()
    seat(30, "qa", "trainee", agreed=False)
    replies = []

    def said(*a, **k):      # plain text, or the words inside a card
        if a:
            return replies.append(a[0])
        v = k.get("view")
        replies.append(" ".join(i.content for i in v.walk_children() if isinstance(i, discord.ui.TextDisplay))
                       if v is not None and hasattr(v, "walk_children") else k)
    it = NS(user=NS(id=30), response=NS(send_message=mock.AsyncMock(side_effect=said), defer=mock.AsyncMock()),
            followup=NS(send=mock.AsyncMock(side_effect=said)))    # slow presses defer, then answer by followup

    async def run():
        await d.press(it, "open")
        assert "Crew Agreement" in replies[-1]
        await d.press(it, "agree")
        assert crew.agreed(30)
        await d.press(it, "agree")
        assert "already" in replies[-1]
    asyncio.run(run())
    job = deskmod.job_text(crew.get(30))
    assert "14 days" in job and "test sessions" in job
    # every ? topic used on a card has a text
    for topic in ("desk", "board", "signon", "leave", "id", "raise"):
        assert handbook.help_text(topic), topic


def test_desk_card_and_id_picture():
    fresh()
    d = make_desk()
    seat(20, "qa", "supervisor")
    seat(30, "qa", "junior", 20)
    crew.work(30, "x", "w", db.now())
    body = "".join(p.content for p in d.desk_parts(30) if isinstance(p, discord.ui.TextDisplay))
    assert "Junior QA" in body and "Active days: **1** of **3**" in body and "staff profile" in body, body
    assert "signed on (by your work" in body          # the work above signed them on by itself
    assert len(d.desk_view(30).children) == 1
    # the picture on top of My Desk: the week comes from the same numbers, and the card then drops the text version
    from asbot import opsart
    w = d.desk_week(30)
    assert w.marks.count("work") == 1 and w.marks[w.today] == "work" and w.state == "on" and w.team == "qa", w
    assert ("Active days", 1, 3) in w.goals and w.title == "Junior QA", w.goals
    gif = opsart.my_desk(w)
    assert gif[:4] == b"GIF8" and len(gif) < 250_000, len(gif)       # a looping GIF: the live dot pulses
    from PIL import Image
    import io as _io
    assert Image.open(_io.BytesIO(gif)).n_frames >= 6

    # an open My Desk stays live: looked at again and again, redrawn when something moved, then it says it stopped
    edits = []

    async def edit(**k):
        edits.append(k)
    msg = NS(edit=edit)
    old = (deskmod.DESK_LIVE_EVERY, deskmod.DESK_LIVE_MIN)
    deskmod.DESK_LIVE_EVERY, deskmod.DESK_LIVE_MIN = 0.05, 0.25 / 60

    async def live():
        d.desk_tasks, d.desk_wake = {}, {}
        d.keep_desk_live(30, msg, w)                 # shown = w: nothing moved yet
        await asyncio.sleep(0.12)
        assert not edits, "nothing moved: no redraw, no upload"
        db.run("UPDATE crew SET tz_min=tz_min+60 WHERE user_id=30")     # their clock moved
        d.poke_desk(30)                              # what a desk button does
        await asyncio.wait_for(d.desk_tasks[30], 8)
    try:
        asyncio.run(live())
    finally:
        deskmod.DESK_LIVE_EVERY, deskmod.DESK_LIVE_MIN = old
        db.run("UPDATE crew SET tz_min=tz_min-60 WHERE user_id=30")
    assert edits and edits[0]["attachments"][0].filename == deskmod.DESK_PNG, edits
    words = lambda k: " ".join(i.content for i in k["view"].walk_children() if isinstance(i, discord.ui.TextDisplay))
    assert "updates by itself" in words(edits[0]) and "stopped updating" in words(edits[-1])
    assert "attachments" not in edits[-1] and not d.desk_wake, "the last edit only changes the words"
    assert d.desk_week(20).goals and not d.desk_week(999).goals, "no seat = no weekly numbers"
    with_art = d.desk_parts(30, art=True)
    assert any(isinstance(p, discord.ui.MediaGallery) for p in with_art)
    assert "Active days" not in "".join(p.content for p in with_art if isinstance(p, discord.ui.TextDisplay))
    png = idcard.render(idcard.CardData("x", "AS-0001", "Junior QA", "qa", "10:00 (UTC+2)", "1 Dec 2026", "-"))
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert deskmod.can_see(30, 30) and deskmod.can_see(20, 30) and not deskmod.can_see(30, 20)
    assert deskmod.can_see(KIAN, 30)


def test_staffcheck():
    fresh()
    seat(30, "support", "senior")
    cog = deskmod.StaffCheck(FakeBot())
    got = []
    it = NS(response=NS(send_message=mock.AsyncMock(side_effect=lambda m, **k: got.append(m))))
    member = NS(id=30, mention="<@30>", roles=[], guild=NS(id=1))
    asyncio.run(deskmod.StaffCheck.staffcheck.callback(cog, it, member))
    assert "✅" in got[-1] and "Senior Support" in got[-1] and "password" in got[-1]
    with mock.patch.object(deskmod, "is_staff", lambda m: False):
        asyncio.run(deskmod.StaffCheck.staffcheck.callback(cog, it, NS(id=55, mention="<@55>", roles=[])))
    assert "❌" in got[-1]


def test_hq_crew_earn_miles():
    fresh()
    seat(30, "media", "junior")
    member = NS(id=30)
    assert points.award(member, "video", "v1") == 6
    assert crew.miles(30, 0) == 6


def test_desk_commands_only_in_staff_hq():
    import discord
    from discord.ext import commands

    async def run():
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.default())
        bot.guild_id = 1347984080842788914
        await bot.load_extension("asbot.cogs.desk")
        hq = discord.Object(1515668090619428917)
        assert {"id", "desk"} <= {c.name for c in bot.tree.get_commands(guild=hq)}
        top = {c.name for c in bot.tree.get_commands()}
        assert "staffcheck" in top and not top & {"id", "desk"}
        for cog in list(bot.cogs):
            await bot.remove_cog(cog)
    asyncio.run(run())


def test_live_board_ticks_while_someone_is_on():
    crew.tables()
    db.run("DELETE FROM hq_shifts")
    t0 = 1_800_000_000 - 1_800_000_000 % 300          # a whole 5-minute mark
    assert deskmod.Desk.live_due(t0) and deskmod.Desk.live_due(t0 + 60), "nobody on: still every minute, never off"
    db.run("INSERT INTO hq_shifts(user_id, start, last_action, auto) VALUES(1, ?, ?, 1)", t0, t0)
    assert deskmod.Desk.live_due(t0 + 60), "someone on: every minute"
    db.run("DELETE FROM hq_shifts")
    assert deskmod.BOARD_ART.endswith(".gif") and deskmod.DESK_PNG.endswith(".gif"), "live pictures move (GIF)"
    b = deskmod.RefreshButton("roster", 0)
    assert b.item.custom_id == "asbot:opsre:roster:0" and b.item.label == "Refresh"


def test_pictures_are_small():
    from asbot import opsart
    c = opsart.Canvas(1100, 600) if hasattr(opsart, "Canvas") else None
    if c is None:
        return
    png = c.png()
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) < 60_000


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
