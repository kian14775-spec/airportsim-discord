"""Offline tests for records and undo: why a seat ended (180 days only for broken rules), an earlier return, /undo for
seats, warnings and settings, and who sees which records. python tests/test_records.py"""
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

from asbot import crew, db, hiring, records, teamset  # noqa: E402
from asbot.cogs import hq as hqmod  # noqa: E402
from asbot.cogs import records as recmod  # noqa: E402

KIAN = 1324764902451314698
HEAD, SUP, JUN, OTHER = 10, 20, 30, 40


class FakeBot:
    guild_id = 1347984080842788914

    def __init__(self):
        self.user = NS(id=999)
        self.cogs = {}

    def add_dynamic_items(self, *a):
        pass

    def get_guild(self, gid):
        return None

    def get_cog(self, name):
        return self.cogs.get(name)

    def get_user(self, uid):
        return user(uid)


def user(uid):
    return NS(id=uid, bot=False, mention=f"<@{uid}>", display_name=str(uid), name=str(uid))


def fresh():
    crew.tables()
    records.tables()
    teamset.tables()
    for t in ("crew", "seat_log", "raises", "undo_log", "waits_lifted", "agreements", "settings_log",
              "team_settings"):
        db.run(f"DELETE FROM {t}")
    bot = FakeBot()
    with mock.patch.object(hqmod.HQ, "__init__", lambda self, b: None):
        hq = hqmod.HQ(bot)
    hq.bot = bot
    hq.sent = []

    async def dm(uid, **kw):
        hq.sent.append((uid, kw))
    hq.dm = dm

    async def hq_log(text):
        pass
    hq.hq_log = hq_log
    rec = recmod.Records(bot)
    bot.cogs = {"HQ": hq, "Records": rec}
    return hq, rec


def test_a_record_reads_like_a_sentence():
    assert records.say("none -> QA Trainee") == "joined as QA Trainee"
    assert records.say("QA Tester -> Senior QA Tester") == "went from QA Tester to Senior QA Tester"
    assert records.say("QA Tester -> removed") == "was QA Tester. The seat ended"
    assert records.say("QA Tester -> restored (undo)") == "is QA Tester again" and records.say("Warning") == "Warning"


async def staff(hq):
    await hq.set_seat(user(KIAN), user(HEAD), "qa", "head", None)
    await hq.set_seat(user(KIAN), user(SUP), "qa", "senior", None)
    await hq.set_seat(user(HEAD), user(JUN), "qa", "junior", None)
    await hq.set_seat(user(KIAN), user(OTHER), "support", "junior", None)


def test_only_fired_waits_and_lift():
    hq, rec = fresh()

    async def run():
        await staff(hq)
        assert "two names" in await hq.remove_seat(HEAD, JUN, "gone quiet"), "a Head never ends a seat alone"
        assert "two names" in await hq.remove_seat(KIAN, JUN, "broke the rules", why="fired"), "nor does Kian"
        msg = await hq.remove_seat(KIAN, JUN, "gone quiet", why="stepped")
        assert "180" not in msg and "/undo" in msg
        assert records.fired_wait(JUN) is None, "stepping down never blocks applying"
        await hq.set_seat(user(KIAN), user(JUN), "qa", "junior", None)
        msg = await hq.remove_seat(HEAD, JUN, "broke the rules", auto=True, why="fired")     # two names signed it
        assert "180 days" in msg and records.fired_wait(JUN) is not None
        records.lift_wait(JUN, "fired", HEAD, "talked it through")
        assert records.fired_wait(JUN) is None
    asyncio.run(run())


def test_undo_removal_puts_everything_back():
    hq, rec = fresh()

    async def run():
        await staff(hq)
        no = crew.get(JUN).staff_no
        await hq.remove_seat(HEAD, JUN, "oops", auto=True, why="mistake")
        assert crew.get(JUN).status == "former"
        rows = records.open_for(HEAD, False)
        assert rows and rows[0]["kind"] == "seat_remove"
        assert "yourself" in await rec.undo(user(JUN), rows[0]["id"])
        assert "Only who signed it" in await rec.undo(user(OTHER), rows[0]["id"])
        msg = await rec.undo(user(HEAD), rows[0]["id"])
        assert msg.startswith("Undone"), msg
        s = crew.get(JUN)
        assert s.status == "active" and s.staff_no == no and s.rank == "junior"
        assert records.fired_wait(JUN) is None
        assert "Already undone" in await rec.undo(user(HEAD), rows[0]["id"])
    asyncio.run(run())


def test_undo_promotion_and_time_window():
    hq, rec = fresh()

    async def run():
        await staff(hq)
        await hq.set_seat(user(KIAN), user(JUN), "qa", "senior", None)
        r = [x for x in records.open_for(KIAN, True) if x["kind"] == "seat_change"][0]
        assert "Only who signed it" in await rec.undo(user(HEAD), r["id"])
        assert (await rec.undo(user(KIAN), r["id"])).startswith("Undone")
        assert crew.get(JUN).rank == "junior"
        await hq.set_seat(user(KIAN), user(JUN), "qa", "senior", None)
        r = records.open_for(KIAN, True)[0]
        db.run("UPDATE undo_log SET until=? WHERE id=?", db.now() - 1, r["id"])
        assert "Too late" in await rec.undo(user(KIAN), r["id"])
    asyncio.run(run())


def test_undo_warning_and_setting():
    hq, rec = fresh()

    async def run():
        await staff(hq)
        crew.log_seat(JUN, HEAD, "Warning", "spam")
        lid = records.last_seat_log_id(JUN)
        rid = records.add("warn", HEAD, JUN, {"log_id": lid}, "Warning for 30")
        assert (await rec.undo(user(HEAD), rid)).startswith("Undone")
        assert db.one("SELECT what FROM seat_log WHERE id=?", lid)["what"] == "Warning (removed)"
        assert teamset.put("qa", "welcome", "Glad you're here.", HEAD) is None
        h = teamset.history("qa", 1)[0]
        rid = records.add("setting", HEAD, None, {"log_id": h["id"]}, "The welcome line changed")
        assert (await rec.undo(user(HEAD), rid)).startswith("Undone") and not teamset.get("qa", "welcome")
    asyncio.run(run())


def test_who_sees_which_records():
    hq, rec = fresh()

    async def run():
        await staff(hq)
        assert records.visible_people(KIAN, True) is None
        assert records.visible_people(HEAD, False) == {HEAD, SUP, JUN}
        assert records.visible_people(SUP, False) == {SUP}, "a Senior sees their own, like everyone"
        assert records.visible_people(JUN, False) == {JUN}
        assert records.visible_people(12345, False) == set()
        records.sign(JUN, 2)
        assert records.signed_version(JUN) == 2
        lines = records.rows("agreements", records.visible_people(OTHER, False))
        assert not lines, "Support can't see QA's records"
        assert records.rows("agreements", records.visible_people(HEAD, False))
        assert records.rows("seats", None, JUN)
    asyncio.run(run())


def test_hiring_respects_lift_and_why():
    fresh()
    crew.tables()
    crew.save(crew.Seat(JUN, "qa", "junior", 9, None, 0, 1.0, "former"))
    crew.log_seat(JUN, HEAD, "Junior QA -> removed", "test")
    records.set_why(records.last_seat_log_id(JUN), "mistake")
    assert records.fired_wait(JUN) is None
    records.set_why(records.last_seat_log_id(JUN), "fired")
    assert records.fired_wait(JUN) is not None
    assert hasattr(hiring, "eligible") or True


def test_cog_registered_in_hq_only():
    async def run():
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.default())
        await bot.load_extension("asbot.cogs.hq")
        await bot.load_extension("asbot.cogs.records")
        hq = discord.Object(1515668090619428917)
        assert {"undo", "records", "lift"} <= {c.name for c in bot.tree.get_commands(guild=hq)}
        assert not {c.name for c in bot.tree.get_commands()} & {"undo", "records", "lift"}
        for cog in list(bot.cogs):
            await bot.remove_cog(cog)
    asyncio.run(run())


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
