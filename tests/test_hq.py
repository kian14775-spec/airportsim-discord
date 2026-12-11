"""Offline tests for Staff HQ (asbot/crew.py + cogs/hq.py): seats, chain of command, who may change what,
Raise it routing + escalation, Your day, the per-server layout files. Nothing connects to Discord:
python tests/test_hq.py"""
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

import discord  # noqa: E402
from discord.ext import commands  # noqa: E402

from asbot import crew, db  # noqa: E402
from asbot.cogs import hq as hqmod  # noqa: E402
from asbot.layout import model, sync  # noqa: E402

KIAN, DALZ, STAR = 1324764902451314698, 1085493941853503539, 1009220413466882160
DIR, FOUND = [KIAN], [DALZ, STAR]
T = {"qa": "QA", "support": "Support", "media": "Media"}


def S(uid, team, rank, mgr=None, tz=0, no=0, status="active"):
    return crew.Seat(uid, team, rank, no or uid, mgr, tz, 1.0, status)


def company():
    """Head of QA 10, Supervisors 20 (UTC+2) + 21 (UTC-5), crew 30/31 under 20, 32 under 21, Ops 5."""
    seats = [S(5, None, "ops"), S(10, "qa", "head"), S(20, "qa", "supervisor", tz=120),
             S(21, "qa", "supervisor", tz=-300), S(30, "qa", "junior", 20), S(31, "qa", "trainee", 20),
             S(32, "qa", "senior", 21), S(40, "support", "junior")]
    return {s.user_id: s for s in seats}


def test_titles_and_tz():
    assert crew.title("qa", "senior", T) == "Senior QA"
    assert crew.title("support", "junior", T) == "Junior Support"
    assert crew.title("media", "trainee", T) == "Media Trainee"
    assert crew.title("qa", "supervisor", T) == "QA Supervisor"
    assert crew.title("media", "head", T) == "Head of Media"
    assert crew.title(None, "ops", T) == "Operations Manager"
    assert crew.staff_no_text(42) == "AS-0042"
    assert crew.parse_tz("UTC+2") == 120 and crew.parse_tz("-5") == -300 and crew.parse_tz("+5:30") == 330
    assert crew.parse_tz("GMT") == 0 and crew.parse_tz("banana") is None and crew.parse_tz("+20") is None
    # the time zone form asks for the time on your clock (Jinx typed "GMT +2" and read "UTC+2" as wrong)
    noon = 1796904000.0 - 1796904000.0 % 86400 + 12 * 3600          # 12:00 UTC
    assert crew.tz_from_clock("14:00", noon) == 120 and crew.tz_from_clock("2:00 pm", noon) == 120
    assert crew.tz_from_clock("1403", noon) == 120, "a few minutes off still rounds to the zone"
    assert crew.tz_from_clock("07:00", noon) == -300 and crew.tz_from_clock("17:30", noon) == 330
    assert crew.tz_from_clock("12:00", noon) == 0 and crew.tz_from_clock("9 am", noon) == -180
    assert crew.tz_from_clock("2", noon) is None and crew.tz_from_clock("+2", noon) is None
    assert crew.tz_from_clock("25:00", noon) is None and crew.tz_from_clock("banana", noon) is None
    assert crew.tz_text(330) == "UTC+5:30" and crew.tz_text(-300) == "UTC-5"


def test_chain_of_command():
    seats = company()
    assert crew.chain(30, seats, DIR, FOUND) == [[20], [10], [5], [KIAN], FOUND]
    assert crew.chain(20, seats, DIR, FOUND) == [[10], [5], [KIAN], FOUND]
    assert crew.chain(10, seats, DIR, FOUND) == [[5], [KIAN], FOUND]
    assert crew.chain(5, seats, DIR, FOUND) == [[KIAN], FOUND]
    assert crew.chain(KIAN, seats, DIR, FOUND) == [FOUND]
    assert crew.chain(DALZ, seats, DIR, FOUND) == []
    # empty seats are skipped: Support has no Supervisor, no Head -> straight to Ops
    assert crew.chain(40, seats, DIR, FOUND) == [[5], [KIAN], FOUND]
    # Ops seat empty + Supervisor gone -> Head, then Kian
    seats[5].status = "former"
    seats[20].status = "former"
    assert crew.chain(30, seats, DIR, FOUND) == [[10], [KIAN], FOUND]
    assert crew.manager(30, seats, DIR, FOUND) == 10


def test_pick_supervisor():
    seats = company()
    # 20 has 2, 21 has 1 -> smallest crew wins even though 20 is closer
    assert crew.pick_supervisor("qa", 120, seats, 6) == 21
    seats[32].manager_id = 20   # now 20 has 3, 21 has 0
    assert crew.pick_supervisor("qa", 120, seats, 6) == 21
    seats[33] = S(33, "qa", "junior", 21)   # tie 1 vs... make it equal then tz decides
    seats[32].manager_id = 21
    seats[31].manager_id = 21   # 20: 1 (30), 21: 3
    assert crew.pick_supervisor("qa", -300, seats, 6) == 20
    assert crew.pick_supervisor("qa", 0, seats, 1) is None          # everyone full
    assert crew.pick_supervisor("media", 0, seats, 6) is None
    assert crew.pick_supervisor("qa", 0, seats, 6, exclude=20) == 21


def test_who_can_change_seats():
    seats = company()
    ok = lambda actor, target, team, rank: crew.can_seat(actor, seats.get(actor), actor in DIR + FOUND,  # noqa: E731
                                                         seats.get(target), team, rank)[0]
    assert ok(KIAN, 99, "qa", "head") and ok(DALZ, 99, None, "ops")
    assert ok(10, 99, "qa", "trainee") and ok(10, 30, "qa", "senior")      # Head: own team up to Senior
    assert not ok(10, 40, "support", "senior")                            # not another team
    assert not ok(10, 99, "qa", "supervisor")                             # Supervisor seats = Kian
    assert not ok(10, 20, "qa", "junior")                                 # can't move a Supervisor
    assert ok(20, 31, "qa", "junior")                                     # Supervisor: own Trainee -> Junior
    assert not ok(20, 30, "qa", "senior") and not ok(21, 31, "qa", "junior")
    assert not ok(30, 31, "qa", "junior")                                 # Juniors can't
    assert not ok(10, 10, "qa", "head")                                   # nobody changes their own seat
    assert ok(5, 40, "support", "senior") and not ok(5, 10, "qa", "senior")   # Ops: up to Senior, not Heads
    assert not crew.can_seat(KIAN, None, True, None, "qa", "ops")[0]       # Ops has no team
    assert not crew.can_seat(KIAN, None, True, None, None, "junior")[0]    # everyone else needs one
    rm = lambda actor, target: crew.can_remove(actor, seats.get(actor), actor in DIR, seats[target])[0]  # noqa: E731
    assert rm(10, 30) and not rm(10, 40) and not rm(10, 20) and rm(KIAN, 20) and not rm(20, 31) and not rm(30, 30)
    assert crew.check_unique("qa", "head", seats, 99) and crew.check_unique("qa", "head", seats, 10) is None
    assert crew.check_unique("media", "head", seats, 99) is None and crew.check_unique(None, "ops", seats, 99)


def test_raise_routing():
    seats = company()
    rt = lambda kind, lvl, uid: crew.raise_targets(kind, lvl, uid, seats, DIR, FOUND, [KIAN, DALZ])  # noqa: E731
    assert rt("normal", 0, 30) == [20] and rt("normal", 1, 30) == [10] and rt("urgent", 0, 30) == [20]
    assert crew.start_level("manager") == 1 and rt("manager", 1, 30) == [10]   # about my Supervisor -> Head
    assert rt("manager", 1, 10) == [KIAN]                                      # about the Ops Manager -> Kian
    assert rt("dev", 0, 30) == [KIAN, DALZ] and rt("dev", 1, 30) == []
    assert rt("dev", 0, KIAN) == [DALZ]
    assert set(rt("sev1", 0, 30)) == {KIAN, 5, 10} and rt("sev1", 1, 30) == []
    assert rt("normal", 4, 30) == FOUND and rt("normal", 5, 30) == []


def test_layout_files_per_server():
    hq = model.load(ROOT / "layout" / "hq.yaml")
    assert len(hq.roles) == 13 and sum(len(c.channels) for c in hq.categories) == 23   # + #test-board, #fix-log (2026-12-11)
    names = {ch.name for c in hq.categories for ch in c.channels}
    assert {"staff-news", "qa-supervisors", "support-supervisors", "content-supervisors", "dev-desk",
            "handbook", "staff-actions"} <= names
    assert all(n.isascii() for n in names), "HQ channel names stay plain (Kian 2026-12-05: no emojis)"
    keys = {ch.key for c in hq.categories for ch in c.channels}
    assert "livery_review" not in keys and {"crew_notices", "qa_leads", "media_leads", "ops_log"} <= keys
    assert sync.layout_file(1515668090619428917) == sync.HQ_LAYOUT_FILE
    assert sync.layout_file(1347984080842788914) == sync.LAYOUT_FILE
    try:
        sync.layout_file(42)
        raise AssertionError("an unknown server must not get a layout")
    except model.LayoutError:
        pass
    # every access rule points at a real HQ channel + team
    keys = {ch.key for c in hq.categories for ch in c.channels}
    for key, rule in hqmod.conf()["access"].items():
        assert key in keys and rule["team"] in T and rule["min_rank"] in crew.LEVEL


class FakeBot:
    guild_id = 1347984080842788914

    def __init__(self):
        self.user = NS(id=999)
        self.dms = []

    def add_dynamic_items(self, *a):
        pass

    def get_guild(self, gid):
        return None

    def get_cog(self, name):
        return None


def fresh_cog():
    for t in ("crew", "seat_log", "raises", "day_prefs"):
        crew.tables()
        db.run(f"DELETE FROM {t}")
    with mock.patch.object(hqmod.HQ, "__init__", lambda self, bot: None):
        cog = hqmod.HQ(FakeBot())
    cog.bot = FakeBot()
    sent = []

    async def dm(uid, **kw):
        sent.append((uid, kw))
        return NS(channel=NS(id=uid), id=len(sent))
    cog.dm = dm
    cog.sent = sent
    return cog


def user(uid):
    return NS(id=uid, bot=False, mention=f"<@{uid}>", display_name=str(uid))


def test_seats_end_to_end():
    cog = fresh_cog()

    async def run():
        msg = await cog.set_seat(user(KIAN), user(10), "qa", "head", "first Head")
        assert "Head of QA" in msg and "AS-0001" in msg
        assert "taken" in await cog.set_seat(user(KIAN), user(11), "qa", "head", None)
        await cog.set_seat(user(KIAN), user(20), "qa", "supervisor", None)
        msg = await cog.set_seat(user(10), user(30), "qa", "trainee", "hired")
        assert "reporting to <@20>" in msg and crew.get(30).manager_id == 20
        assert crew.get(30).staff_no == 3
        # the Supervisor promotes their own Trainee
        assert "Junior QA" in await cog.set_seat(user(20), user(30), "qa", "junior", None)
        assert crew.get(30).manager_id == 20                     # keeps the same manager
        # Supervisor leaves -> crew reports to the Head, gets a DM
        before = len(cog.sent)
        await cog.remove_seat(KIAN, 20, "stepped down")
        assert crew.get(30).manager_id is None and crew.manager(30, crew.all_seats(), DIR, FOUND) == 10
        assert any(uid == 30 for uid, _ in cog.sent[before:])
        # a removed person's staff number is never reused
        await cog.set_seat(user(KIAN), user(21), "qa", "supervisor", None)
        assert crew.get(21).staff_no == 4
        assert "Bots" in await cog.set_seat(user(KIAN), NS(id=77, bot=True, mention="", display_name=""), "qa", "junior", None)
        assert len(crew.history(30)) == 2
    asyncio.run(run())


def test_raise_flow_and_escalation():
    cog = fresh_cog()

    async def run():
        await cog.set_seat(user(KIAN), user(10), "qa", "head", None)
        await cog.set_seat(user(KIAN), user(20), "qa", "supervisor", None)
        await cog.set_seat(user(10), user(30), "qa", "trainee", None)
        rid, to = await cog.new_raise(user(30), "normal", "My buddy went quiet", None)
        assert to == [20] and cog.sent[-1][0] == 20
        # pass up -> the Head, the raiser is told
        assert await cog.pass_raise(rid, user(20), "Head should know") == "Passed up."
        r = db.one("SELECT * FROM raises WHERE id=?", rid)
        assert crew.jload(r["to_ids"]) == [10] and r["level"] == 1
        assert any(uid == 30 for uid, _ in cog.sent[-2:])
        # handled once only
        assert "DM" in await cog.handle_raise(rid, user(10), "New buddy assigned")
        assert "already" in await cog.handle_raise(rid, user(10), "again")
        assert cog.sent[-1][0] == 30
        # about my manager skips the Supervisor
        rid2, to2 = await cog.new_raise(user(30), "manager", "My Supervisor is rude", None)
        assert to2 == [10]
        # nobody answers for 48 h -> it moves up by itself (Ops vacant -> Kian)
        db.run("UPDATE raises SET moved=moved-49*3600 WHERE id=?", rid2)
        with mock.patch.object(hqmod.HQ, "hq", lambda self: None), mock.patch.object(hqmod.HQ, "main", lambda self: None):
            await hqmod.HQ.loop.coro(cog)
        assert crew.jload(db.one("SELECT to_ids FROM raises WHERE id=?", rid2)["to_ids"]) == [KIAN]
        # Kian can't pass further than the Founders, and the Founders are the end
        await cog.pass_raise(rid2, user(KIAN), None)
        assert "nobody above" in await cog.pass_raise(rid2, user(DALZ), None)
        # a game change goes to both devs; the Your day DM shows it
        await cog.new_raise(user(30), "dev", "Doors stay shut", None)
        card = cog.day_card(DALZ)
        assert card and any("Dev Desk" in f.name for f in card.fields)
        kian = cog.day_card(KIAN)
        assert any(f.name == "Company" for f in kian.fields)
        # removing someone moves the raises waiting on them up
        rid3, _ = await cog.new_raise(user(30), "normal", "x", None)
        await cog.remove_seat(KIAN, 20, "left")
        assert crew.jload(db.one("SELECT to_ids FROM raises WHERE id=?", rid3)["to_ids"]) == [10]
        # "about my manager": if the Head holding it leaves, it never goes back down to the Supervisor
        await cog.set_seat(user(KIAN), user(20), "qa", "supervisor", None)
        await cog.set_seat(user(KIAN), user(30), "qa", "junior", None)
        crew.save(crew.Seat(30, "qa", "junior", crew.get(30).staff_no, 20))
        rid4, to4 = await cog.new_raise(user(30), "manager", "about my Supervisor", None)
        assert to4 == [10]
        await cog.remove_seat(KIAN, 10, "left")
        assert crew.jload(db.one("SELECT to_ids FROM raises WHERE id=?", rid4)["to_ids"]) == [KIAN]
    asyncio.run(run())


def test_day_dm_sends_once_per_day():
    cog = fresh_cog()

    async def run():
        await cog.new_raise(user(KIAN), "dev", "Fix the A320 door sound", None)
        cog.sent.clear()
        with mock.patch.object(hqmod, "datetime") as dtm:
            import datetime as _dt
            dtm.now.return_value = _dt.datetime(2026, 12, 5, 15, 0, tzinfo=_dt.timezone.utc)
            await hqmod.HQ.day_loop.coro(cog)
            await hqmod.HQ.day_loop.coro(cog)
        assert [u for u, _ in cog.sent] == [KIAN, DALZ]   # both devs see the open dev item, once each per day
    asyncio.run(run())


def test_commands_only_in_staff_hq():
    async def run():
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.default())
        bot.guild_id = 1347984080842788914
        await bot.load_extension("asbot.cogs.hq")
        await bot.load_extension("asbot.cogs.admin")
        hq = discord.Object(1515668090619428917)
        main = discord.Object(1347984080842788914)
        here = {c.name for c in bot.tree.get_commands(guild=hq)}
        assert {"seat", "org", "raise", "day", "layout"} <= here
        assert not {c.name for c in bot.tree.get_commands()} & {"seat", "org", "raise", "day"}
        assert {c.name for c in bot.tree.get_commands(guild=main)} == {"layout"}
        for cog in list(bot.cogs):
            await bot.remove_cog(cog)
    asyncio.run(run())


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
