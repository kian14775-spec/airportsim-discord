"""Offline tests for the Dev Desk (asbot/devboard.py + cogs/devdesk.py) and its links: Ask a dev on a ticket,
the dev Raise it, answers back into tickets, update day, Known issues, the Your day line, the password filter.
Nothing connects to Discord: python tests/test_devdesk.py"""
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

from asbot import db, devboard as dv  # noqa: E402
from asbot.cogs import devdesk as ddmod, news, tickets as tk  # noqa: E402

KIAN, DALZ = 1324764902451314698, 1085493941853503539


def fresh():
    dv.tables()
    db.run("DELETE FROM dev_items")
    db.run("DELETE FROM tickets")
    db.run("DELETE FROM kv")
    db.run("DELETE FROM sqlite_sequence WHERE name IN ('dev_items', 'tickets')")


def make_cog():
    with mock.patch.object(ddmod.DevDesk, "__init__", lambda self, bot: None):
        c = ddmod.DevDesk(None)
    c.bot = NS(get_cog=lambda n: None, get_user=lambda u: None, get_channel=lambda i: None)
    c.dirty, c.sent = False, []

    async def dm(uid, **kw):
        c.sent.append((uid, kw))
        return NS(id=1)
    c.dm = dm
    c.hq = lambda: None
    return c


def test_same_request_and_merge():
    fresh()
    assert dv.same_request("Trolley won't attach to the plane", "the trolley wont attach to plane")
    assert not dv.same_request("Trolley won't attach", "Gamepass missing after purchase")
    a, m1 = dv.add("bug", "Trolley won't attach to the plane", "x", reporter=5, ticket_id=1)
    b, m2 = dv.add("bug", "the trolley wont attach to plane", reporter=6, ticket_id=2)
    assert not m1 and m2 and a["id"] == b["id"] and b["reports"] == 2
    assert dv.jl(b["tickets"]) == [1, 2] and dv.jl(b["reporters"]) == [5, 6]
    c, m3 = dv.add("question", "Trolley won't attach to the plane")      # other kind = its own item
    assert not m3 and c["id"] != a["id"]
    n1, _ = dv.add("note", "Check pushback")
    n2, m4 = dv.add("note", "Check pushback")                            # notes never merge
    assert not m4 and n1["id"] != n2["id"]
    dv.set_status(a["id"], "shipped", None)
    d, m5 = dv.add("bug", "Trolley won't attach to the plane")           # shipped = closed, a new one starts
    assert not m5 and d["id"] != a["id"]


def test_priorities_public_and_known_issues():
    fresh()
    ex, _ = dv.add("exploit", "Fly through walls")
    bug, _ = dv.add("bug", "Lights stay on")
    q, _ = dv.add("question", "When is the next update")
    assert ex["priority"] == 1 and not ex["public"] and bug["public"] and not q["public"]
    assert dv.known_issues() == ["Lights stay on · Investigating"]
    dv.set_status(bug["id"], "doing", KIAN)
    assert dv.known_issues() == ["Lights stay on · Being fixed"]
    dv.set_status(bug["id"], "ready", KIAN)
    assert dv.known_issues() == ["Lights stay on · Fixed in the next update"]
    with mock.patch.object(news, "status", lambda: {"state": "ok", "issues": ["Servers slow"], "next_update": None}):
        assert news.all_issues() == ["Servers slow", "Lights stay on · Fixed in the next update"]
    shipped = dv.ship_ready()
    assert [r["id"] for r in shipped] == [bug["id"]] and dv.known_issues() == []
    assert "Fixed: Lights stay on" in dv.changelog(shipped)


def test_board_and_digest():
    fresh()
    dv.add("exploit", "Fly through walls")
    q, _ = dv.add("question", "Can trolleys be red")
    b, _ = dv.add("bug", "Lights stay on")
    dv.take(b["id"], KIAN)
    dv.set_status(b["id"], "doing", KIAN)
    bd = dv.board([KIAN, DALZ])
    assert len(bd["p1"]) == 1 and len(bd["questions"]) == 1 and [r["id"] for r in bd["waiting"][KIAN]] == [b["id"]]
    line = dv.digest(KIAN)
    assert line.startswith("1 P1") and "1 on you" in line and "question" in line
    dv.answer(q["id"], "Yes, next update", KIAN)
    assert dv.get(q["id"])["status"] == "shipped" and "question" not in dv.digest(KIAN)


def test_cog_p1_alert_and_raise():
    fresh()
    c = make_cog()

    async def run():
        r, merged = await c.new_item("exploit", "Infinite money", "steps", by=KIAN)
        assert not merged and r["priority"] == 1
        assert {u for u, _ in c.sent} == {KIAN, DALZ} and "P1" in c.sent[0][1]["embed"].title
        c.sent.clear()
        msg = await c.from_raise(NS(id=77), "Can we add a red trolley?\nplayers keep asking", None)
        assert "DEV-2" in msg and not c.sent
        msg2 = await c.from_raise(NS(id=78), "can we add a red trolley", None)
        assert "already" in msg2 and dv.get(2)["reports"] == 2
        assert ddmod.is_dev(KIAN) and ddmod.is_dev(DALZ) and not ddmod.is_dev(1009220413466882160)
    asyncio.run(run())


def test_send_to_devs_is_one_press_and_the_bot_writes_it():
    """Kian, 2026-12-10: staff press one button. The bot checks it is a game problem, fills in every field and copies
    the screenshots. Nobody types anything. A question does not go to the developers by itself."""
    fresh()
    c = make_cog()
    tid = db.run("INSERT INTO tickets(user_id, topic, status, created, thread_id) VALUES(55,'help','open',?,900)",
                 db.now())
    tk.set_card(tid, problem="my gamepass is gone after i bought it", profile={"roblox": {"id": 9, "name": "pilot"}})
    sent, notes, dev_posts, replies = [], [], [], []
    shot = NS(content_type="image/png", size=1000, filename="a.png", to_file=mock.AsyncMock(return_value="FILE"))
    big = NS(content_type="image/png", size=99_000_000, filename="big.png", to_file=mock.AsyncMock())
    doc = NS(content_type="application/pdf", size=10, filename="x.pdf", to_file=mock.AsyncMock())
    msgs = [NS(author=NS(bot=True), attachments=[shot, big, doc],
               embeds=[NS(author=NS(name="Pilot (member)"),
                          description="I rejoined twice on mobile and it is still missing")]),
            NS(author=NS(bot=True), attachments=[],
               embeds=[NS(author=NS(name="Jinx (Support)"), description="the game is broken and crashed")])]

    async def history(**k):
        for m in list(msgs):
            yield m
    thread = NS(send=mock.AsyncMock(side_effect=lambda *a, **k: notes.append(k)), history=history)
    tcog = NS(send_to_user=mock.AsyncMock(side_effect=lambda t, e, **k: sent.append(e) or True),
              refresh=mock.AsyncMock(), fetch_thread=mock.AsyncMock(return_value=thread),
              may_handle=lambda u, t: None)
    c.bot.get_cog = lambda n: tcog if n == "Tickets" else None
    dev_thread = NS(send=mock.AsyncMock(side_effect=lambda *a, **k: dev_posts.append((a, k))), delete=mock.AsyncMock())
    c.bot.get_channel = lambda i: dev_thread

    async def post_item(iid):
        dv.set_thread(iid, 777)
    c.post_item = post_item
    it = NS(user=NS(id=3, mention="<@3>"), response=NS(is_done=lambda: False, defer=mock.AsyncMock()),
            followup=NS(send=mock.AsyncMock(side_effect=lambda *a, **k: replies.append((a, k)))))

    def words(view):
        return " ".join(i.content for i in view.walk_children() if isinstance(i, discord.ui.TextDisplay))

    async def run():
        await c.send_from_ticket(it, tid)
        item = dv.get(1)
        assert item["kind"] == "purchase" and db.kv_get(f"ticket_dev:{tid}") == 1, dict(item)
        body = item["body"]
        assert body.startswith("**What the player said**") and "rejoined twice" in body and "pilot" in body, body
        assert "**Area:** Purchases" in body and "**Device:** Mobile" in body and "**Screenshots:** **1**" in body
        assert " · " not in body and "crashed" not in body, "one fact per line; staff words are not the player's"
        assert dv.jl(item["reporters"]) == [55] and item["by_id"] == 3
        assert dev_posts[0][1]["files"] == ["FILE"] and "Screenshots from ticket" in dev_posts[0][0][0]
        big.to_file.assert_not_awaited()
        doc.to_file.assert_not_awaited()
        assert "developers" in sent[-1].title.lower() and "report" in sent[-1].description
        note = notes[-1]
        assert note["embed"].title == "Sent to the developers: DEV-1" and "Fix the report" in note["embed"].description
        assert "**Area:** Purchases" in note["embed"].description and " · " not in note["embed"].description
        assert [getattr(i, "custom_id", None) for i in note["view"].children] == ["asbot:dvf:1"]
        assert "Sent as **DEV-1**" in replies[-1][0][0] and "**1** screenshot." in replies[-1][0][0]
        await c.send_from_ticket(it, tid)                         # a second press sends nothing new
        assert "already with the developers" in replies[-1][0][0] and dv.get(2) is None

        dev = NS(id=KIAN, display_name="Kian", display_avatar=NS(url="http://x"))
        n = await c.send_answer(1, dev, "Rejoin, it's fixed now")
        assert n == 1 and sent[-1].author.name == "Kian · Developer"
        db.run("UPDATE tickets SET status='closed' WHERE id=?", tid)
        await c.send_answer(1, dev, "Second answer")
        assert sent[-1].title == f"About ticket {tid:04d}"

        # a question: the bot does not send it, it says why and what to do instead
        msgs.clear()
        tid2 = db.run("INSERT INTO tickets(user_id, topic, status, created, thread_id) VALUES(56,'help','open',?,901)",
                      db.now())
        tk.set_card(tid2, problem="i dont have a problem i want ask about can i upload video in liveries for "
                                  "tutorial pls?")
        await c.send_from_ticket(it, tid2)
        gate = replies[-1][1]["view"]
        assert "Not sent to the developers" in words(gate) and "reads like a question" in words(gate)
        assert "Answer the member yourself" in words(gate) and dv.get(2) is None
        ids = [getattr(i, "custom_id", None) for i in gate.walk_children()]
        assert f"asbot:dvg:bug:{tid2}" in ids and f"asbot:dvg:ask:{tid2}" in ids
        await c.send_from_ticket(it, tid2, force="question")       # staff: only a developer knows this
        q = dv.get(2)
        assert q["kind"] == "question" and "**Bot check:**" in q["body"] and db.kv_get(f"ticket_dev:{tid2}") == 2

        # a developer sends it back: off the board, the ticket is told, the post is deleted
        text = await c.send_back(2, KIAN)
        assert "off the dev board" in text and dv.get(2)["status"] == "wontfix" and dv.get(2)["reason"] == dv.BACK
        assert db.kv_get(f"ticket_dev:{tid2}") is None and dev_thread.delete.await_count == 1
        assert notes[-1]["embed"].title == "DEV-2 came back from the developers"
        assert "already closed" in await c.send_back(2, KIAN)
    asyncio.run(run())


def test_fix_the_report():
    fresh()
    r, _ = dv.add("bug", "Cargo dor stuck", "**Area:** Other", by=3, ticket_id=5)
    dv.edit(r["id"], "Cargo door stuck at La Palma", "**Area:** Ground crew", 3)
    r = dv.get(r["id"])
    assert r["title"] == "Cargo door stuck at La Palma" and r["body"] == "**Area:** Ground crew"

    async def run():
        m = ddmod.FixModal(None, r)
        assert m.what.default == r["title"] and m.body.default == r["body"]
    asyncio.run(run())


def test_update_day_ships_and_tells_reporters_once():
    fresh()
    c = make_cog()
    a, _ = dv.add("bug", "Lights stay on", reporter=55)
    b, _ = dv.add("bug", "Door won't open", reporter=55)
    q, _ = dv.add("idea", "Red trolley", reporter=56)
    for r in (a, b, q):
        dv.set_status(r["id"], "ready", KIAN)
    asyncio.run(c.on_game_updated("old", "new"))
    assert all(dv.get(r["id"])["status"] == "shipped" for r in (a, b, q))
    assert [u for u, _ in c.sent] == [55]                       # one DM per reporter; ideas don't DM
    draft = db.kv_get("dev_changelog:1")
    assert "Red trolley" in draft["body"] and "Fixed: Door won't open" in draft["body"]


def test_item_card_buttons():
    fresh()
    q, _ = dv.add("question", "Can trolleys be red")
    v = ddmod.item_view(dv.get(q["id"]))
    ids = [getattr(ch, "custom_id", None) for ch in v.walk_children()]
    assert f"asbot:dv:answer:{q['id']}" in ids and f"asbot:dvp:{q['id']}" in ids
    dv.take(q["id"], KIAN)
    ids = [getattr(ch, "custom_id", None) for ch in ddmod.item_view(dv.get(q["id"])).walk_children()]
    assert f"asbot:dv:take:{q['id']}" not in ids
    dv.set_status(q["id"], "wontfix", KIAN, "not possible")
    ids = [getattr(ch, "custom_id", None) for ch in ddmod.item_view(dv.get(q["id"])).walk_children()]
    assert ids.count(f"asbot:dv:reopen:{q['id']}") == 1 and f"asbot:dv:ready:{q['id']}" not in ids


def test_deleted_post_closes_the_item():
    fresh()
    c = make_cog()

    async def run():
        r, _ = await c.new_item("note", "Just a test", "", by=KIAN)
        dv.set_thread(r["id"], 555)
        r2, _ = await c.new_item("note", "Something else entirely different", "", by=KIAN)
        dv.set_thread(r2["id"], 556)
        c.post_board = mock.AsyncMock()
        assert await c.post_gone(555) is True
        assert dv.get(r["id"])["status"] == "wontfix" and c.post_board.await_count == 1
        assert await c.post_gone(555) is False, "already closed"
        assert await c.post_gone(999) is False, "not a dev post"
        assert [x["id"] for x in dv.open_items()] == [r2["id"]]

        async def gone(cid):
            raise discord.NotFound(NS(status=404, reason="nf"), "Unknown Channel")
        c.bot.fetch_channel = gone
        assert await c.sweep_deleted() == 1 and not dv.open_items(), "deleted while offline"
    asyncio.run(run())


def test_password_filter():
    for t, want in [("my password is wrong", False), ("password is not working", False), ("I forgot my password", False),
                    ("my password is Plane2024", True), ("password: hunter22", True), ("pw=abcd1234", True),
                    ("_|WARNING:-DO-NOT-SHARE-THIS.--Sharing this will allow", True)]:
        assert tk.has_secret(t) == want, t


def test_dev_commands_in_main_and_hq_only():
    async def run():
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.default())
        bot.guild_id = 1347984080842788914
        await bot.load_extension("asbot.cogs.devdesk")
        for gid in (1515668090619428917, 1347984080842788914):
            assert "dev" in {x.name for x in bot.tree.get_commands(guild=discord.Object(gid))}
        assert "dev" not in {x.name for x in bot.tree.get_commands()}
        for cog in list(bot.cogs):
            await bot.remove_cog(cog)
    asyncio.run(run())


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
