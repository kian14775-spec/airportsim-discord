"""Offline tests for the Dev Desk (asbot/devboard.py + cogs/devdesk.py) and its links: Ask a dev on a ticket,
the dev Raise it, answers back into tickets, update day, Known issues, the Your day line, the password filter.
2026-12-11: areas, the queue (Next bug), Edit / Merge / Split / Copy brief, the work list, Mark fixed, the tags.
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

from asbot import db, devboard as dv, qa, retest  # noqa: E402
from asbot.cogs import devdesk as ddmod, news, tickets as tk  # noqa: E402

KIAN, DALZ = 1324764902451314698, 1085493941853503539


def fresh():
    dv.tables()
    qa.tables()
    retest.tables()
    for t in ("dev_items", "tickets", "kv", "fix_checks", "qa_bugs"):
        db.run(f"DELETE FROM {t}")
    db.run("DELETE FROM sqlite_sequence WHERE name IN ('dev_items', 'tickets', 'fix_checks', 'qa_bugs')")


def words(view) -> str:
    return "\n".join(getattr(c, "content", "") or "" for c in view.walk_children())


def ids_of(view) -> list:
    return [getattr(c, "custom_id", None) for c in view.walk_children() if getattr(c, "custom_id", None)]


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


# ---------- 2026-12-11: areas, the queue, merge / split, briefs, Mark fixed ----------
def test_areas_devices_and_the_queue():
    fresh()
    a, _ = dv.add("bug", "Cargo door won't close on mobile", merge=False)
    b, _ = dv.add("bug", "Passengers sit on top of the plane", merge=False, priority=2)
    c, _ = dv.add("bug", "Game lags at La Palma", merge=False, area="UI", device="Console")
    q, _ = dv.add("question", "When is the next update")
    assert (a["area"], a["device"]) == ("Ground crew", "Mobile") and b["area"] == "Passengers"
    assert (c["area"], c["device"]) == ("UI", "Console"), "what the caller says wins over the word rules"
    db.run("UPDATE dev_items SET area='' WHERE id=?", a["id"])
    assert dv.area_of(dv.get(a["id"])) == "Ground crew", "an old item: its area comes from its words"
    assert [r["id"] for r in dv.queue()] == [b["id"], a["id"], c["id"]], "bugs only, the most urgent first"
    dv.take(c["id"], KIAN)
    dv.set_status(c["id"], "doing", KIAN)
    dv.take(a["id"], DALZ)
    assert [r["id"] for r in dv.queue(KIAN)] == [c["id"], b["id"]], "yours first, then what nobody has"
    assert dv.next_up(DALZ)["id"] == a["id"]
    dv.set_status(b["id"], "ready", KIAN)
    bd = dv.board([KIAN, DALZ])
    assert bd["bugs"] == 2 and bd["areas"] == {"Ground crew": 1, "UI": 1} and len(bd["ready"]) == 1
    assert dv.parse_code("DEV-12") == dv.parse_code(" dev 12 ") == dv.parse_code("#12") == 12
    assert dv.parse_code("twelve") is None


def test_merge_and_split():
    fresh()
    a, _ = dv.add("bug", "Ground power won't stow", "**What the player said**\n> i cant put the gpu away",
                  reporter=5, ticket_id=62, link="https://x/1", merge=False, priority=3)
    b, _ = dv.add("bug", "Chocks and ground power don't work", "body b", reporter=6, ticket_id=63, merge=False,
                  priority=2)
    dv.take(b["id"], DALZ)
    assert dv.find_likely("bug", "the gpu and the chocks dont work for me", skip=b["id"])["id"] == a["id"]
    assert dv.merge(a["id"], a["id"], KIAN) and dv.merge(a["id"], 99, KIAN)
    assert dv.merge(b["id"], a["id"], KIAN) is None
    m, gone = dv.get(a["id"]), dv.get(b["id"])
    assert m["reports"] == 2 and dv.jl(m["reporters"]) == [5, 6] and dv.jl(m["tickets"]) == [62, 63]
    assert m["priority"] == 2 and m["owner"] == DALZ, "the more urgent priority and the owner come along"
    assert f"**Also reported as DEV-{b['id']}:** Chocks and ground power don't work" in m["body"]
    assert gone["status"] == "wontfix" and gone["reason"] == f"Merged into DEV-{a['id']}" and not gone["public"]
    assert gone["merged_into"] == a["id"] and "already closed" in dv.merge(b["id"], a["id"], KIAN)
    ex, _ = dv.add("exploit", "Fly through walls", merge=False)
    assert "exploit" in dv.merge(ex["id"], a["id"], KIAN).lower(), "an exploit never joins a public item"
    two = dv.split(a["id"], "Chocks can't be removed on mobile", "only the chocks", KIAN)
    assert two["kind"] == "bug" and dv.jl(two["tickets"]) == [62, 63] and dv.jl(two["reporters"]) == [5, 6]
    assert two["device"] == "Mobile" and two["status"] == "new" and two["reports"] == 2


def test_brief_work_list_and_what_testers_see():
    fresh()
    body = ("**What happens:** the door stays open\n**Steps:** 1. Land. 2. Press Close.\n**Player:** x (`1`)\n"
            "**Code check (11 Dec):** still there\n**Where in the code:** Air.Doors.Cargo\n**Fix idea:** check inHold")
    a, _ = dv.add("bug", "Cargo door won't close", body, ticket_id=7, merge=False, test="1. Land.\n2. Close the door.")
    dv.add("bug", "Passengers sit on top of the plane", merge=False, priority=2)
    t = dv.brief(dv.get(a["id"]), "Waiting for a QA test.")
    assert t.startswith(f"DEV-{a['id']} · Bug · P3 · Ground crew · New\nTitle: Cargo door won't close")
    assert "**" not in t and "Where in the code: Air.Doors.Cargo" in t and "How to test the fix:\n1. Land." in t
    assert "Tickets: 0007" in t and "Waiting for a QA test." in t
    seen = dv.tester_text(dv.get(a["id"]))
    assert "the door stays open" in seen and "Press Close" in seen
    assert "Code check" not in seen and "Air.Doors" not in seen and "Player" not in seen
    dv.add("idea", "A pilot uniform", merge=False, priority=1, area="Aircraft")
    dv.add("question", "Is the ATR meant to have no autothrottle?", merge=False)
    wl = dv.worklist(dv.open_items())
    assert wl.index("PASSENGERS (1)") < wl.index("WHEN ITEMS ARE FIXED") and "GROUND CREW (1)" in wl
    assert "4 open items" in wl and "2 bugs to fix first, 2 ideas and other items after them." in wl
    assert "AIRCRAFT (" not in wl, "an idea is not in the bug groups, however urgent"
    assert wl.index("GROUND CREW (1)") < wl.index("AFTER THE BUGS: IDEAS, QUESTIONS AND NOTES (2)") \
        < wl.index("A pilot uniform") < wl.index("WHEN ITEMS ARE FIXED") and "Mark fixed" in wl


def test_fix_report_parser():
    text = ("Done today:\n- DEV-12 fixed. Test: spawn a 737, open the cargo door, press Close.\n"
            "* DEV-14 and DEV-15 fixed (the tug waits).\n   Test: 1. Ask for pushback.\n   2. The tug comes.\n"
            "DEV-17: fixed, nothing to test\n3. dev 16 - fixed. How to test: check the lights\nDEV-12 again\n")
    assert dv.parse_fixed(text) == [
        (12, "spawn a 737, open the cargo door, press Close."), (14, "1. Ask for pushback.\n2. The tug comes."),
        (15, "1. Ask for pushback.\n2. The tug comes."), (17, ""), (16, "check the lights")]
    assert dv.parse_fixed("12, 14 15") == [(12, ""), (14, ""), (15, "")]
    assert dv.parse_fixed("I fixed 12 things") == [] and dv.parse_fixed("") == []


def test_card_shows_area_test_steps_and_the_tools():
    fresh()
    a, _ = dv.add("bug", "Cargo door won't close", "the door stays open", merge=False, device="Mobile",
                  test="1. Land.\n2. Close the door.")
    v = ddmod.item_view(dv.get(a["id"]))
    w = words(v)
    assert "Area: **Ground crew · Mobile**" in w and "### How to test the fix\n1. Land." in w and "### QA" not in w
    assert [i for i in ids_of(v) if i.startswith("asbot:dvt:")] == [f"asbot:dvt:{t}:{a['id']}" for t in
                                                                   ("edit", "merge", "split", "brief")]
    dv.set_status(a["id"], "ready", KIAN)
    retest.on_status(a["id"])
    assert "### QA\nWaiting for a QA test." in words(ddmod.item_view(dv.get(a["id"])))
    dv.set_status(a["id"], "shipped", None)
    assert ids_of(ddmod.item_view(dv.get(a["id"]))) == [f"asbot:dv:reopen:{a['id']}", f"asbot:dvt:brief:{a['id']}"]
    long, _ = dv.add("bug", "A very long report about the tug", "x" * 3000, merge=False, test="t" * 900)
    assert len(words(ddmod.item_view(dv.get(long["id"])))) < 3900, "a card holds 4000 characters of text"


def inter(uid):
    return NS(user=NS(id=uid, display_name="dev"), client=None,
              response=NS(send_message=mock.AsyncMock(), send_modal=mock.AsyncMock(), defer=mock.AsyncMock(),
                          edit_message=mock.AsyncMock()),
              followup=NS(send=mock.AsyncMock()))


def test_edit_merge_and_split_from_the_card():
    fresh()
    c = make_cog()
    c.refresh_item, c.post_item = mock.AsyncMock(), mock.AsyncMock()
    a, _ = dv.add("bug", "Ground power won't stow", "body a", reporter=5, ticket_id=62, merge=False)
    b, _ = dv.add("bug", "Chocks and ground power don't work", "body b", reporter=6, ticket_id=63, merge=False)
    dv.set_thread(a["id"], 700)
    dv.set_thread(b["id"], 701)
    db.kv_set("ticket_dev:63", b["id"])
    bug_id = qa.add("Chocks stuck", "steps", reporter=9, source="tester")["id"]
    db.run("UPDATE qa_bugs SET state='devs', dev_item=? WHERE id=?", b["id"], bug_id)
    shot = NS(size=100, filename="a.png", to_file=mock.AsyncMock(return_value="file"))

    async def history(**kw):
        yield NS(attachments=[shot])

    posts = {700: NS(send=mock.AsyncMock()), 701: NS(history=history, delete=mock.AsyncMock())}
    c.bot = NS(get_cog=lambda n: None, get_user=lambda u: None, get_channel=posts.get)

    async def run():
        it = inter(999)
        it.client = NS(get_cog=lambda n: c)
        await ddmod.ToolButton("edit", a["id"]).callback(it)
        assert "Only Kian and Dalz" in it.response.send_message.call_args.args[0]
        it = inter(KIAN)
        it.client = NS(get_cog=lambda n: c)
        await ddmod.ToolButton("edit", a["id"]).callback(it)
        m = it.response.send_modal.call_args.args[0]
        assert isinstance(m, ddmod.EditModal) and m.what.default == "Ground power won't stow"
        m.what._value, m.body._value, m.test._value = "Ground power can't be stowed", "new body", "1. Plug it in."
        it = inter(KIAN)
        await m.on_submit(it)
        r = dv.get(a["id"])
        assert (r["title"], r["body"], r["test"], r["area"]) == ("Ground power can't be stowed", "new body",
                                                                 "1. Plug it in.", "Ground crew")
        it = inter(KIAN)
        it.client = NS(get_cog=lambda n: c)
        await ddmod.ToolButton("brief", a["id"]).callback(it)
        assert it.response.send_message.call_args.kwargs["content"].startswith("```\nDEV-1 · Bug")
        text = await c.merge_items(b["id"], a["id"], KIAN)
        assert "merged into **DEV-1**" in text and "**1** file moved over" in text
        assert db.kv_get("ticket_dev:63") == a["id"], "the ticket gets its answer from the item that stays"
        assert qa.get(bug_id)["dev_item"] == a["id"] and qa.get(bug_id)["state"] == "devs", "a merge is no Won't fix"
        assert posts[701].delete.await_count == 1 and posts[700].send.call_args.kwargs["files"] == ["file"]
        assert await c.merge_items(a["id"], 99, KIAN) == "That isn't another dev item."
        text = await c.split_item(a["id"], "Chocks can't be removed", "", KIAN)
        new = dv.get(3)
        assert "Made **DEV-3**" in text and new["title"] == "Chocks can't be removed" and "Split off DEV-1" in new["body"]
        assert c.post_item.await_args.args == (3,)
        assert await c.split_item(b["id"], "x", "", KIAN) == "That item is closed."
    asyncio.run(run())


def test_next_bug_and_mark_fixed():
    fresh()
    c = make_cog()
    c.refresh_item = mock.AsyncMock()
    a, _ = dv.add("bug", "Cargo door won't close", "the door stays open", merge=False, priority=2)
    b, _ = dv.add("bug", "Tug won't move", merge=False)
    q, _ = dv.add("question", "When is the next update")
    v = c.next_view(KIAN)
    assert f"asbot:dvn:take:{a['id']}" in ids_of(v) and "the door stays open" in words(v)
    assert f"asbot:dvn:take:{b['id']}" in ids_of(c.next_view(KIAN, after=a["id"])), "Another one"

    async def run():
        it = inter(KIAN)
        it.client = NS(get_cog=lambda n: c)
        await ddmod.NextButton("take", a["id"]).callback(it)
        r = dv.get(a["id"])
        assert r["owner"] == KIAN and r["status"] == "doing"
        assert "DEV-1 · Bug · P2" in it.followup.send.call_args.kwargs["content"], "its brief, ready to copy"
        text = await c.mark_fixed(f"DEV-{a['id']} fixed. Test: land, press Close, the door closes.\n"
                                  f"DEV-{b['id']} fixed.\nDEV-{q['id']} fixed\nDEV-99 fixed", KIAN)
        assert "**3** items are **Ready for update**" in text and "DEV-99: no such item" in text
        assert dv.get(a["id"])["test"] == "land, press Close, the door closes." and dv.get(b["id"])["test"] == ""
        assert retest.waiting_for(a["id"]) and retest.waiting_for(b["id"]), "both are on the QA test board"
        assert retest.waiting_for(q["id"]) is None, "a question has nothing to test"
        again = await c.mark_fixed(f"{a['id']} {b['id']}", KIAN)
        assert "already Ready for update" in again and "Ready for update**:" not in again
        assert "no item numbers" in await c.mark_fixed("all done!", KIAN)
        dv.add("bug", "Lights stay on", merge=False)
        assert "No bug is waiting" not in words(c.next_view(KIAN))
    asyncio.run(run())


def test_board_card_is_built_for_a_long_list():
    fresh()
    c = make_cog()
    for n in range(9):
        dv.add("bug", f"Cargo door number {n} won't close", merge=False)
    dv.add("idea", "A red trolley")
    r, _ = dv.add("bug", "Passengers sit on top of the plane", merge=False)
    dv.set_status(r["id"], "ready", KIAN)
    retest.on_status(r["id"])
    with mock.patch.object(ddmod.cards, "art", return_value="board_dev"):
        v = c.board_view()
    assert ids_of(v) == ["asbot:dvb:next", "asbot:dvb:list", "asbot:dvb:fixed", "asbot:dvb:add", "asbot:dvb:mine",
                         "asbot:help:devdesk"]
    w = words(v)
    assert "### Bugs to fix: 9\nGround crew: **9**" in w and "+ 3 more bugs in the dev board" in w
    assert "### Ideas, questions and notes: 1" in w and "Waiting for a QA test: **1**" in w
    msg = c.worklist_message()
    assert msg["file"].filename == "dev-work-list.txt" and "**11** open items" in msg["content"]


def test_tags_and_the_post_name_follow_the_item():
    fresh()
    c = make_cog()
    a, _ = dv.add("bug", "Cargo door won't close on mobile", merge=False, priority=1)
    names = ["Bug", "Question", "Idea", "Note", "P1", "New", "Planned", "Doing", "Ready", "Shipped", "Won't fix"]
    forum = NS(available_tags=[NS(name=n, id=n) for n in names], edit=mock.AsyncMock())
    assert [t.name for t in c.tags_for(forum, dv.get(a["id"]))] == ["Bug", "New", "P1"], "before the new tags exist"
    with mock.patch.object(ddmod, "channel", return_value=forum), \
            mock.patch.object(ddmod.discord, "ForumChannel", NS):
        c.hq = lambda: NS(id=1)
        assert asyncio.run(c.ensure_tags()) == 8
        added = [t.name for t in forum.edit.call_args.kwargs["available_tags"]]
        assert added == names + ["Aircraft", "Ground crew", "Passengers", "Airport", "Performance", "UI", "Mobile",
                                 "Tested"], "the same order as layout/hq.yaml"
        forum.available_tags = [NS(name=n, id=n) for n in added]
        assert asyncio.run(c.ensure_tags()) == 0
    assert [t.name for t in c.tags_for(forum, dv.get(a["id"]))] == ["Bug", "New", "Ground crew", "P1", "Mobile"]
    layout = (ROOT / "layout" / "hq.yaml").read_text(encoding="utf-8")
    assert ", ".join(added) in layout, "the layout file lists the same tags, so /layout apply agrees"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
