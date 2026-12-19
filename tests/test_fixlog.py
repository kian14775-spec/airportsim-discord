"""Offline tests for #fix-log (asbot/fixlog.py + cogs/fixlog.py): reading a line, what each line does to the dev item
and the QA test board, the cards, the score card, which messages are read, lines that waited through a restart.
Nothing connects to Discord: python tests/test_fixlog.py"""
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

from asbot import crew, db, devboard as dv, fixlog, qa, qasessions as qs, retest  # noqa: E402
from asbot.cogs import devdesk as ddmod, fixlog as fmod  # noqa: E402

KIAN, BOT, ROOM = 1324764902451314698, 4242, 900


def fresh():
    dv.tables()
    qa.tables()
    qs.tables()
    crew.tables()
    retest.tables()
    for t in ("dev_items", "fix_checks", "qa_bugs", "kv"):
        db.run(f"DELETE FROM {t}")
    db.run("DELETE FROM sqlite_sequence WHERE name IN ('dev_items', 'fix_checks', 'qa_bugs')")


def words(view) -> str:
    return "\n".join(getattr(c, "content", "") or "" for c in view.walk_children())


def make():
    """The cog with a Dev Desk whose Discord side is switched off (the rules and the database are real)."""
    with mock.patch.object(ddmod.DevDesk, "__init__", lambda self, bot: None):
        dd = ddmod.DevDesk(None)
    dd.bot = NS(get_cog=lambda n: None, get_user=lambda u: None, get_channel=lambda i: None)
    dd.dirty, dd.refresh_item, dd.mark = False, mock.AsyncMock(), mock.Mock()
    with mock.patch.object(fmod.FixLog, "__init__", lambda self, bot: None):
        cog = fmod.FixLog(None)
    cog.bot = NS(user=NS(id=BOT), get_cog=lambda n: dd if n == "DevDesk" else None)
    cog.lock, cog.seen, cog.shown = asyncio.Lock(), set(), None
    return cog, dd


def msg(text, mid=1, author=BOT, v2=False, kind=discord.MessageType.default):
    ch = NS(id=ROOM, send=mock.AsyncMock())
    return NS(id=mid, content=text, author=NS(id=author), type=kind, flags=NS(components_v2=v2), channel=ch,
              delete=mock.AsyncMock())


def test_parse():
    assert fixlog.parse("DEV-10 doing") == (10, "doing", "")
    assert fixlog.parse("dev 7 fixed. Test: spawn, press PLACE") == (7, "fixed", "Test: spawn, press PLACE")
    assert fixlog.parse("DEV-3 stuck: needs Kian: which price?") == (3, "stuck", "needs Kian: which price?")
    assert fixlog.parse("- DEV-12 note: the cause is in Chocks") == (12, "note", "the cause is in Chocks")
    assert fixlog.parse("DEV-5 fixed.\nTest: 1. a\n2. b")[2] == "Test: 1. a\n2. b", "test steps over several lines"
    for bad in ("", "all done", "DEV-10", "DEV-10 shipped", "doing DEV-10", "DEVELOPERS doing"):
        assert fixlog.parse(bad) is None, bad


def test_doing_fixed_stuck_note():
    fresh()
    cog, dd = make()
    a, _ = dv.add("bug", "Chocks button does nothing on a tablet", merge=False, priority=1)
    b, _ = dv.add("bug", "Bags never arrive", merge=False)

    async def run():
        with mock.patch.object(fmod.hqmod, "director", lambda: [KIAN]):
            kind, iid, body = await cog.apply(f"DEV-{a['id']} doing")
            r = dv.get(a["id"])
            assert (kind, iid) == ("doing", a["id"]) and r["status"] == "doing" and r["owner"] == KIAN
            assert any("Claude works on it" in h["what"] for h in dv.jl(r["history"]))
            assert retest.waiting_for(a["id"]) is None, "Doing is nothing to test yet"

            kind, _, body = await cog.apply(f"DEV-{a['id']} fixed. Test: iPad, press PLACE at the nose wheel.")
            r = dv.get(a["id"])
            assert kind == "fixed" and r["status"] == "ready" and r["test"] == "iPad, press PLACE at the nose wheel."
            assert retest.waiting_for(a["id"]) is not None, "Ready for update = on the QA test board"
            assert "How to test" in body and "QA test board" in body and "<@" not in body, "nobody is pinged"
            assert retest.fixed_by(r) == KIAN, "the owner can't pass his own fix: QA tests it"

            kind, _, body = await cog.apply(f"DEV-{b['id']} fixed")       # straight from New, no steps
            assert kind == "fixed" and dv.get(b["id"])["owner"] == KIAN and "No test steps" in body

            c, _ = dv.add("bug", "Jet bridge price", merge=False)
            await cog.apply(f"DEV-{c['id']} doing")
            kind, _, body = await cog.apply(f"DEV-{c['id']} stuck: needs Kian: which price is right?")
            r = dv.get(c["id"])
            assert kind == "stuck" and r["status"] == "new" and r["reason"].startswith("Stuck: needs Kian")
            assert fixlog.stuck() == {c["id"]: "needs Kian: which price is right?"} and "New" in body

            kind, _, body = await cog.apply(f"DEV-{c['id']} note: both prices come from Config.Prices")
            assert kind == "note" and dv.get(c["id"])["status"] == "new", "a note moves nothing"
            assert any("note (Claude)" in h["what"] for h in dv.jl(dv.get(c["id"])["history"]))

            await cog.apply(f"DEV-{c['id']} doing")
            assert fixlog.stuck() == {}, "taken again = not stuck any more"
            assert dd.refresh_item.await_count >= 5, "every move redraws the item's card"
    asyncio.run(run())


def test_lines_that_change_nothing():
    fresh()
    cog, _ = make()
    a, _ = dv.add("bug", "Lights stay on", merge=False)
    dv.set_status(a["id"], "shipped", KIAN)

    async def run():
        for text, want in (("hello there", "can't read"), ("DEV-99 doing", "no such item"),
                           (f"DEV-{a['id']} doing", "closed"), (f"DEV-{a['id']} fixed", "closed")):
            kind, _, body = await cog.apply(text)
            assert kind == "error" and want in body, (text, body)
        assert dv.get(a["id"])["status"] == "shipped" and fixlog.state()["events"] == []
    asyncio.run(run())


def test_only_the_bots_own_plain_lines_are_read():
    cog, _ = make()
    assert cog.mine(msg("DEV-1 doing"))
    assert not cog.mine(msg("DEV-1 doing", author=KIAN)), "a person's message is never a command"
    assert not cog.mine(msg("", v2=True)), "the bot's own cards"
    assert not cog.mine(msg("pinned", kind=discord.MessageType.pins_add))
    assert not cog.mine(msg("   "))


def test_a_line_becomes_a_card_once():
    fresh()
    cog, _ = make()
    cog.post_score = mock.AsyncMock()
    a, _ = dv.add("bug", "Tug won't move", merge=False)
    m = msg(f"DEV-{a['id']} doing", mid=77)

    async def run():
        with mock.patch.object(fmod.hqmod, "director", lambda: [KIAN]):
            await cog.take(m)
            await cog.take(m)                                    # the restart sweep sees the same line again
        assert m.channel.send.await_count == 1 and m.delete.await_count == 1
        card = words(m.channel.send.call_args.kwargs["view"])
        assert "**DEV-1** Tug won't move" in card and "Claude" in card and " · " not in card
        assert cog.post_score.await_count == 1 and len(fixlog.state()["events"]) == 1
    asyncio.run(run())


def test_catch_up_reads_oldest_first():
    fresh()
    cog, _ = make()
    cog.post_score = mock.AsyncMock()
    a, _ = dv.add("bug", "Tug won't move", merge=False)
    new, old, person = msg(f"DEV-{a['id']} fixed", 3), msg(f"DEV-{a['id']} doing", 2), msg("DEV-1 stuck: x", 1, KIAN)

    async def history(limit):
        for m in (new, old, person):                             # Discord gives the newest first
            yield m

    async def run():
        room = NS(id=ROOM, history=history)
        with mock.patch.object(fmod.FixLog, "room", lambda self: room), \
                mock.patch.object(fmod.hqmod, "director", lambda: [KIAN]):
            await cog.catch_up()
        r = dv.get(a["id"])
        assert r["status"] == "ready" and [e["verb"] for e in fixlog.state()["events"]] == ["doing", "fixed"]
        assert person.delete.await_count == 0
    asyncio.run(run())


def test_score_card():
    fresh()
    cog, _ = make()
    ids = [dv.add("bug", t, merge=False)[0]["id"] for t in ("Chocks on a tablet", "Bags never arrive",
                                                             "Jet bridge price", "Hole into the water")]
    dv.add("idea", "A red trolley")

    async def run():
        with mock.patch.object(fmod.hqmod, "director", lambda: [KIAN]):
            await cog.apply(f"DEV-{ids[0]} fixed. Test: press PLACE.")
            await cog.apply(f"DEV-{ids[1]} doing")
            await cog.apply(f"DEV-{ids[2]} stuck: needs Kian: which price?")
    asyncio.run(run())
    doing, fixed, stuck, wait, left = fmod.score_data()
    assert (doing, fixed, wait, left) == ([ids[1]], [ids[0]], 1, 2) and list(stuck) == [ids[2]]
    text = words(fmod.score_view())
    assert "Doing now" in text and "Bags never arrive" in text and "Fixed in the last day: 1" in text
    assert "Stuck, needs a decision: 1" in text and "which price?" in text and "Waiting for a QA test: **1**" in text
    assert len(text) < 3800 and "<@" not in text
    assert fixlog.fixed_since(now=db.now() + 2 * fixlog.DAY) == [], "yesterday's fixes leave the card"

    async def again():
        with mock.patch.object(fmod.hqmod, "director", lambda: [KIAN]):
            await cog.apply(f"DEV-{ids[0]} doing")
    asyncio.run(again())
    doing, fixed, _, _, _ = fmod.score_data()
    assert fixed == [] and ids[0] in doing, "a fix that is worked on again is not listed as fixed"
    dv.set_status(ids[0], "shipped", KIAN)
    assert fmod.score_data()[1] == [ids[0]], "shipped today still counts as fixed today"


def test_layout_has_the_private_channel():
    import yaml
    lay = yaml.safe_load((ROOT / "layout" / "hq.yaml").read_text(encoding="utf-8"))
    dev = next(c for c in lay["categories"] if c["key"] == "hq_dev")
    ch = next(c for c in dev["channels"] if c["key"] == "fix_log")
    p = lay["presets"][ch["perms"]]
    assert "view_channel" in p["@everyone"]["deny"] and set(p) == {"@everyone", "devs"}, "developers only"
    assert "send_messages" in p["devs"]["deny"], "people read here, the bot writes"
    from asbot.jobs import layout_step
    assert "fix_log" in layout_step.NEW_CHANNELS


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
    print("all ok")
