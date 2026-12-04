"""Offline tests for QA bug cards (asbot/qa.py + cogs/qa.py, step 5a): New -> Reproduced -> With devs -> Fixed ->
Verified, can't-reproduce -> Needs info -> closed, the 48 h small-team rule, duplicates, the Dev Desk link (test-build
bugs never public), Send to QA from a ticket, the QA-server import filter, and the old cogs ignoring other servers.
Nothing connects to Discord: python tests/test_qa.py"""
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

from asbot import crew, db, devboard as dv, qa  # noqa: E402
from asbot.cogs import qa as qmod, tickets as tk  # noqa: E402

KIAN, DALZ = 1324764902451314698, 1085493941853503539
REP, T1, T2, T3, SENIOR, JUNIOR, SUPPORT = 11, 12, 13, 14, 15, 16, 17


def fresh():
    qa.tables()
    dv.tables()
    crew.tables()
    for t in ("qa_bugs", "qa_log", "dev_items", "crew", "kv"):
        db.run(f"DELETE FROM {t}")
    for uid, team, rank in ((T1, "qa", "trainee"), (T2, "qa", "junior"), (T3, "qa", "junior"),
                            (SENIOR, "qa", "senior"), (JUNIOR, "qa", "junior"), (SUPPORT, "support", "head")):
        crew.save(crew.Seat(uid, team, rank, 0, None, 0, 0, "active"))


def new_bug(**kw):
    return qa.add(kw.get("title", "Cargo door won't close"), kw.get("body", "Press E at the door, nothing"),
                  reporter=kw.get("reporter", REP), source=kw.get("source", "tester"), ticket_id=kw.get("ticket_id"))


def test_levels():
    fresh()
    assert qmod.level(KIAN) == 99 and qmod.level(DALZ) == 99
    assert qmod.level(T1) == crew.LEVEL["trainee"] and qmod.level(SENIOR) == crew.LEVEL["senior"]
    assert qmod.level(SUPPORT) == 0, "a Support Head isn't QA"
    assert qmod.level(999) == 0


def test_full_path_new_to_verified():
    fresh()
    b = new_bug()["id"]
    assert qa.vote(b, REP, True)[0], "the reporter can't reproduce their own bug"
    assert qa.vote(b, T1, True) == (None, None)
    assert qa.vote(b, T1, True) == (None, None), "pressing twice counts once"
    assert qa.vote(b, T2, True) == (None, "reproduced")
    r = qa.get(b)
    assert qa.confirm_block(r, crew.LEVEL["junior"], db.now()), "Juniors don't confirm"
    assert qa.confirm_block(r, crew.LEVEL["senior"], db.now()) is None
    qa.confirm(b, 2, SENIOR, dev_item=7)
    assert qa.get(b)["state"] == "devs" and qa.get(b)["severity"] == 2
    assert qa.dev_changed("doing", 7) == [] and qa.get(b)["state"] == "devs"
    assert qa.dev_changed("ready", 7) == [b] and qa.get(b)["state"] == "fixed"
    r = qa.get(b)
    assert qa.verify_block(r, DALZ, 99, dev_owner=DALZ), "the dev who fixed it doesn't re-test it"
    assert qa.verify_block(r, SUPPORT, 0, dev_owner=DALZ)
    assert qa.verify_block(r, T1, qmod.level(T1), dev_owner=DALZ) is None
    qa.verify(b, T1, works=False)
    assert qa.get(b)["state"] == "devs", "still broken goes back to the devs"
    qa.dev_changed("ready", 7)
    qa.verify(b, T3, works=True)
    r = qa.get(b)
    assert r["state"] == "verified" and r["verified_by"] == T3 and r["state"] not in qa.OPEN


def test_cant_reproduce_then_needs_info_then_closed():
    fresh()
    b = new_bug()["id"]
    qa.vote(b, T1, False)
    qa.vote(b, T2, False)
    assert qa.vote(b, T3, False) == (None, "needs_info")
    assert qa.vote(b, SENIOR, True) == (None, "new"), "someone can reproduce it: back in testing"
    assert qa.vote(b, SENIOR, False) == (None, "needs_info"), "changed their mind: 4 can't, 0 can"
    b2 = new_bug()["id"]
    for t in (T1, T2, T3):
        qa.vote(b2, t, False)
    assert qa.stale_needs_info(db.now()) == []
    assert qa.stale_needs_info(db.now() + 8 * 86400) == [b, b2]


def test_small_team_rule_48h():
    fresh()
    b = new_bug()["id"]
    qa.vote(b, T1, True)
    r = qa.get(b)
    assert "testers" in qa.confirm_block(r, crew.LEVEL["senior"], db.now())
    assert qa.confirm_block(r, crew.LEVEL["senior"], db.now() + 49 * 3600) is None, "1 repro + 48 h: a Senior may"
    assert qa.confirm_block(qa.get(new_bug()["id"]), 99, db.now()) is None, "Kian / Dalz can always confirm"


def test_duplicate_merges_reporters_and_testers():
    fresh()
    a, b = new_bug(reporter=REP)["id"], new_bug(reporter=T3)["id"]
    qa.vote(b, T1, True)
    assert qa.merge(b, b, T2) and qa.merge(b, 999, T2)
    assert qa.merge(b, a, T2) is None
    assert qa.get(b)["state"] == "dup" and qa.get(b)["dup_of"] == a
    assert qa.jl(qa.get(a)["reporters"]) == [REP, T3] and qa.jl(qa.get(a)["repro"]) == [T1]
    assert qa.merge(a, b, T2), "can't merge into a duplicate"
    assert qa.parse_code("QA-12") == 12 and qa.parse_code(" qa12 ") == 12 and qa.parse_code("#7") == 7
    assert qa.parse_code("DEV-3") is None


def test_wont_fix_closes():
    fresh()
    b = new_bug()["id"]
    qa.confirm(b, 3, KIAN, dev_item=9)
    assert qa.dev_changed("wontfix", 9, "works as intended") == [b]
    assert qa.get(b)["state"] == "closed" and "works as intended" in qa.get(b)["note"]


def ids(view) -> list:
    return [getattr(c, "custom_id", None) or getattr(c, "url", None) for c in view.walk_children()
            if isinstance(c, (discord.ui.Button, discord.ui.DynamicItem))]


def test_card_buttons_follow_the_state():
    fresh()
    b = new_bug()["id"]
    assert ids(qmod.card_view(qa.get(b))) == [f"asbot:qab:{a}:{b}" for a in ("yes", "no", "dup", "ok")]
    qa.confirm(b, 2, KIAN, dev_item=None)
    assert ids(qmod.card_view(qa.get(b))) == [], "with the devs: nothing to press without an item link"
    db.run("UPDATE qa_bugs SET state='fixed' WHERE id=?", b)
    assert ids(qmod.card_view(qa.get(b))) == [f"asbot:qab:works:{b}", f"asbot:qab:broken:{b}"]
    db.run("UPDATE qa_bugs SET state='verified' WHERE id=?", b)
    assert ids(qmod.card_view(qa.get(b))) == []
    assert "asbot:qalog" in ids(qmod.guide_view())


def make_cog():
    with mock.patch.object(qmod.QA, "__init__", lambda self, bot: None):
        c = qmod.QA(None)
    made = []

    async def new_item(kind, title, body="", **kw):
        r, merged = dv.add(kind, title, body, **kw)
        made.append((kind, kw))
        return dv.get(r["id"]), merged
    c.bot = NS(get_cog=lambda n: NS(new_item=new_item) if n == "DevDesk" else None)
    c.refresh = mock.AsyncMock()
    return c, made


def test_confirm_makes_a_dev_item_test_bugs_stay_private():
    fresh()
    c, made = make_cog()
    b = new_bug()["id"]
    qa.vote(b, T1, True)
    qa.vote(b, T2, True)
    text = asyncio.run(c.confirm(b, 2, NS(id=SENIOR)))
    assert "DEV-" in text and qa.get(b)["state"] == "devs"
    item = dv.get(qa.get(b)["dev_item"])
    assert item["priority"] == 2 and item["kind"] == "bug" and not item["public"], "test-build bugs aren't public"
    assert dv.jl(item["reporters"]) == [REP]
    # a player's bug from a ticket can show on Known issues; an S1 exploit gets the private exploit kind
    t = new_bug(title="Plane falls through the runway", source="ticket", ticket_id=42, reporter=900)["id"]
    asyncio.run(c.confirm(t, 3, NS(id=KIAN)))
    assert dv.get(qa.get(t)["dev_item"])["public"]
    e = new_bug(title="Money exploit with the shop", body="dupe cash")["id"]
    asyncio.run(c.confirm(e, 1, NS(id=KIAN)))
    assert dv.get(qa.get(e)["dev_item"])["kind"] == "exploit" and dv.get(qa.get(e)["dev_item"])["priority"] == 1


def test_send_to_qa_from_a_ticket_once():
    fresh()
    c, _ = make_cog()
    c.forum = lambda: object()
    c.post_bug = mock.AsyncMock(return_value=NS(mention="#post"))
    t = {"id": 42, "user_id": 900}
    text = asyncio.run(c.from_ticket(t, "Plane falls through the runway\nat La Palma", "PLQ", NS(id=SENIOR)))
    assert text.startswith("Sent to QA as QA-")
    r = qa.by_thread(0) or qa.get(int(text.split("QA-")[1].split(".")[0]))
    assert r["source"] == "ticket" and r["reporter_id"] == 900 and r["title"] == "Plane falls through the runway"
    assert asyncio.run(c.from_ticket(t, "x", "", NS(id=SENIOR))).startswith("Already sent")
    assert any(isinstance(x, tk.TicketButton) and x.action == "qa" for x in tk.staff_view(
        {"id": 1, "topic": "bug", "user_id": 900}).children)
    assert not any(getattr(x, "action", None) == "qa" for x in tk.staff_view(
        {"id": 2, "topic": "purchase", "user_id": 900}).children)


def test_import_takes_only_open_posts_once():
    fresh()
    c, _ = make_cog()
    forum = NS(id=5, name="bug-reports")

    def th(tid, tags=(), pinned=False, parent=5):
        return NS(id=tid, parent_id=parent, flags=NS(pinned=pinned), applied_tags=[NS(name=x) for x in tags],
                  name=f"t{tid}")
    threads = [th(1, pinned=True), th(2, ("New",)), th(3, ("Fixed",)), th(4), th(5, parent=9), th(6, ("Duplicate",))]
    src = NS(forums=[forum], active_threads=mock.AsyncMock(return_value=threads))
    c.bot = NS(get_guild=lambda gid: src if gid == 1559237080322678804 else None)
    todo, err = asyncio.run(c.import_list())
    assert not err and [t.id for t in todo] == [2, 4]
    qa.add("t2", "x", reporter=1, source="import", origin=2)
    assert [t.id for t in asyncio.run(c.import_list())[0]] == [4], "never copied twice"


def test_old_cogs_ignore_other_servers():
    from asbot.cogs import guard, stats
    from asbot.core import known_guild
    assert known_guild(NS(id=1347984080842788914)) and known_guild(NS(id=1515668090619428917))
    assert not known_guild(NS(id=1559237080322678804)) and not known_guild(None)
    g = mock.MagicMock()
    g.check = mock.AsyncMock()
    msg = NS(guild=NS(id=1559237080322678804), author=NS(bot=False), webhook_id=None)
    asyncio.run(guard.Guard.on_message(g, msg))
    assert not g.check.called, "no auto-mod in the old QA server"
    db.run("DELETE FROM kv")
    asyncio.run(stats.Stats.on_member_join(mock.MagicMock(), NS(guild=NS(id=1559237080322678804))))
    assert not db.q("SELECT 1 FROM kv WHERE key LIKE 'joins:%'"), "QA server joins aren't main-server joins"


def test_qa_command_in_staff_hq_only():
    from discord.ext import commands

    async def run():
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.default())
        bot.guild_id = 1347984080842788914
        await bot.load_extension("asbot.cogs.qa")
        assert "qa" in {x.name for x in bot.tree.get_commands(guild=discord.Object(1515668090619428917))}
        assert "qa" not in {x.name for x in bot.tree.get_commands(guild=discord.Object(1347984080842788914))}
        assert "qa" not in {x.name for x in bot.tree.get_commands()}
        for cog in list(bot.cogs):
            await bot.remove_cog(cog)
    asyncio.run(run())


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
