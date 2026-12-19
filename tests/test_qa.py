"""Offline tests for bug reports (asbot/qa.py + cogs/qa.py): new, somebody else makes it happen, a Senior signs it, the
developers fix it, somebody tests it. Also: needs info, duplicates, what stays private, the old imports, and the old QA
server that the bot leaves alone. Nothing connects to Discord: python tests/test_qa.py"""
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
from asbot.cogs import qa as qmod  # noqa: E402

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


def test_a_bug_from_new_to_gone():
    fresh()
    b = new_bug()["id"]
    assert qa.vote(b, REP, True)[0], "somebody else has to try it"
    assert qa.vote(b, T1, True) == (None, "reproduced"), "one more person is enough: a Senior signs it now"
    assert qa.vote(b, T2, True)[0] is None, "more people may still say it happens for them too"
    qa.confirm(b, 2, SENIOR, dev_item=7)
    assert qa.get(b)["state"] == "devs" and qa.get(b)["severity"] == 2
    assert qa.dev_changed("doing", 7) == [] and qa.get(b)["state"] == "devs"
    assert qa.dev_changed("ready", 7) == [b] and qa.get(b)["state"] == "fixed"
    r = qa.get(b)
    assert qa.verify_block(r, DALZ, 99, dev_owner=DALZ), "whoever fixed it doesn't test it"
    assert qa.verify_block(r, SUPPORT, 0, dev_owner=DALZ)
    assert qa.verify_block(r, T1, qmod.level(T1), dev_owner=DALZ) is None
    qa.verify(b, T1, works=False)
    assert qa.get(b)["state"] == "devs", "still broken goes back to the developers"
    qa.dev_changed("ready", 7)
    qa.verify(b, T3, works=True)
    r = qa.get(b)
    assert r["state"] == "verified" and r["verified_by"] == T3 and r["state"] not in qa.OPEN


def test_nobody_can_make_it_happen():
    fresh()
    b = new_bug()["id"]
    assert qa.vote(b, T1, False) == (None, None)
    assert qa.vote(b, T2, False) == (None, "needs_info")
    assert qa.vote(b, SENIOR, True) == (None, "reproduced"), "somebody can after all"
    qa.ask_again(b, SENIOR, "Which plane?")
    assert qa.get(b)["state"] == "new" and qa.jl(qa.get(b)["repro"]) == [], "sent back: it starts again"
    b2 = new_bug()["id"]
    for t in (T1, T2):
        qa.vote(b2, t, False)
    assert qa.stale_needs_info(db.now()) == [] and qa.stale_needs_info(db.now() + 8 * 86400) == [b2]


def test_who_signs_with_one_press():
    """Two names on every bug. A Senior who makes a tester's bug happen is the second name already."""
    fresh()
    tester, player = new_bug(reporter=T2)["id"], new_bug(reporter=900, source="ticket", ticket_id=5)["id"]
    senior = crew.LEVEL["senior"]
    assert qa.one_press(qa.get(tester), SENIOR, senior) and not qa.one_press(qa.get(tester), T3, crew.LEVEL["junior"])
    assert not qa.one_press(qa.get(player), SENIOR, senior), "a player's bug: the Senior is only the first name"
    assert qa.one_press(qa.get(player), KIAN, 99)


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


def test_sorted_by_a_checker_without_votes():
    """The Dev Desk clean-up: someone checked the bug against the game, so it goes straight where it belongs."""
    fresh()
    a, b, c = new_bug(reporter=REP)["id"], new_bug(reporter=T3)["id"], new_bug(reporter=T2)["id"]
    item, _ = dv.add("bug", "Cargo door won't close", merge=False)
    assert qa.sort_out(a, "devs", None, dev_item=item["id"], severity=2, why="clean-up: DEV-1")
    r = qa.get(a)
    assert (r["state"], r["dev_item"], r["severity"]) == ("devs", item["id"], 2)
    assert qa.sort_out(a, "devs", None, dev_item=item["id"], severity=4) and qa.get(a)["severity"] == 2, \
        "twice changes nothing, and a severity someone set stays"
    assert not qa.sort_out(a, "nonsense") and not qa.sort_out(999, "devs")
    qa.vote(b, T1, True)
    assert qa.join(b, b) and qa.join(b, 999), "not itself, not a bug that doesn't exist"
    assert qa.join(b, a, None) is None, "a bug that still waits for votes merges as testers do it"
    assert qa.sort_out(c, "fixed", None, dev_item=item["id"])
    assert qa.merge(c, a, T2), "the testers' Duplicate press doesn't take a bug that is past the votes"
    assert qa.join(c, a, None) is None, "the clean-up does"
    r = qa.get(a)
    assert qa.jl(r["reporters"]) == [REP, T3, T2] and qa.jl(r["repro"]) == [T1]
    assert [(qa.get(x)["state"], qa.get(x)["dup_of"]) for x in (b, c)] == [("dup", a), ("dup", a)]
    assert qa.join(c, a) == f"{qa.code(c)} is already closed." and qa.join(a, b) == f"{qa.code(b)} is a duplicate itself."
    assert not qa.sort_out(c, "devs"), "a closed bug is left alone"
    qa.close(a, "By design", None)
    assert not qa.sort_out(a, "devs", dev_item=item["id"]) and qa.get(a)["state"] == "closed"


def test_wont_fix_closes():
    fresh()
    b = new_bug()["id"]
    qa.confirm(b, 3, KIAN, dev_item=9)
    assert qa.dev_changed("wontfix", 9, "works as intended") == [b]
    assert qa.get(b)["state"] == "closed" and "works as intended" in qa.get(b)["note"]


def ids(view) -> list:
    return [getattr(c, "custom_id", None) or getattr(c, "url", None) for c in view.walk_children()
            if isinstance(c, (discord.ui.Button, discord.ui.DynamicItem))]


def test_the_card_shows_only_what_fits_now():
    fresh()
    b = new_bug()["id"]
    for state, acts in (("new", "yes no dup"), ("needs_info", "yes no dup"), ("reproduced", "ok dup"),
                        ("devs", ""), ("fixed", "works broken"), ("verified", ""), ("closed", ""), ("dup", "")):
        db.run("UPDATE qa_bugs SET state=? WHERE id=?", state, b)
        assert ids(qmod.card_view(qa.get(b))) == [f"asbot:qab:{a}:{b}" for a in acts.split()], state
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


def test_import_takes_only_open_posts_once():
    fresh()
    c, _ = make_cog()
    def th(tid, tags=(), pinned=False, parent=5, archived=False):
        return NS(id=tid, parent_id=parent, flags=NS(pinned=pinned), applied_tags=[NS(name=x) for x in tags],
                  name=f"t{tid}", archived=archived)
    threads = [th(1, pinned=True), th(2, ("New",)), th(3, ("Fixed",)), th(4), th(5, parent=9), th(6, ("Duplicate",))]
    old = [th(0, ("New",), archived=True), th(7, ("Fixed",), archived=True)]    # archived: the old import missed these

    async def archived(limit=None):
        for x in old:
            yield x
    src = NS(active_threads=mock.AsyncMock(return_value=threads))
    forum = NS(id=5, name="bug-reports", guild=src, archived_threads=archived)
    src.forums = [forum]
    c.bot = NS(get_guild=lambda gid: src if gid == 1559237080322678804 else None)
    todo, err = asyncio.run(c.import_list())
    assert not err and [t.id for t in todo] == [0, 2, 4]
    qa.add("t0", "x", reporter=1, source="retest", origin=0)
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


def tag(name):
    return NS(name=name, id=hash(name) & 0xFFFF)


def post(tid, name, tags=(), archived=False, pinned=False):
    return NS(id=tid, name=name, applied_tags=[tag(x) for x in tags], archived=archived,
              flags=NS(pinned=pinned), owner_id=REP, sent=[], send=None)


def test_import_v3_once():
    """Staff HQ v3: every bug outside HQ comes over once: Retest / From players tags, a reply on #ideas posts,
    duplicate hints, DEV-3 "Test" closed, a summary for QA supervisors; a second run does nothing."""
    fresh()
    forum = NS(available_tags=[tag(x) for x in ("New", "Bad", "Retest", "From players", "Real")])
    old = [post(101, "landing issue", ["New"], archived=True), post(102, "Landing issue", archived=True)]
    ideas_posts = [post(201, "Passengers not spawning", ["New", "Bug"]), post(202, "More planes", ["Suggestion"]),
                   post(203, "Old one", ["Bug", "Done"])]
    hub_posts = [post(301, "EXAMPLE REPORT", ["Moderate", "Example"]), post(302, "Jetway gets stuck", ["Moderate"])]
    ideas = mock.MagicMock(spec=discord.ForumChannel)
    hub = mock.MagicMock(spec=discord.ForumChannel)
    for p_ in ideas_posts:
        p_.send = mock.AsyncMock(side_effect=lambda m, _p=p_, **k: _p.sent.append(m))
    sent_hints, lead_cards = [], []
    threads = {}
    db.run("DELETE FROM sqlite_sequence WHERE name='dev_items'")
    other = dv.add("note", "Another")[0]["id"]                # DEV-1, DEV-2, then DEV-3 "Test"
    dv.add("note", "Another two")
    test_item = dv.add("question", "Test", merge=False)[0]["id"]
    assert test_item == 3
    with mock.patch.object(qmod.QA, "__init__", lambda self, bot: None):
        c = qmod.QA(None)

    async def import_one(th, source="import"):
        r = qa.add(th.name, "body", reporter=th.owner_id, source=source, origin=th.id)
        qa.set_thread(r["id"], 9000 + r["id"], 1)
        threads[9000 + r["id"]] = NS(send=mock.AsyncMock(side_effect=lambda m, **k: sent_hints.append(m)))
        return r["id"]

    async def forum_threads(f):
        return ideas_posts if f is ideas else hub_posts

    async def import_list():
        return [t for t in old if qmod.wanted(t)], ""
    lead = NS(send=mock.AsyncMock(side_effect=lambda **k: lead_cards.append(k["embed"])))
    c.bot = NS(get_guild=lambda gid: NS(id=gid), get_channel=lambda cid: hub if cid == 1559696203019718726
               else threads.get(cid), get_cog=lambda n: None)
    c.forum, c.import_list, c.import_one, c.hq = (lambda: forum), import_list, import_one, (lambda: NS(id=1))

    def chan(g, key):
        return {"feedback": ideas, "qa_leads": lead}.get(key)
    with mock.patch.object(qmod, "forum_threads", forum_threads), mock.patch.object(qmod, "channel", chan), \
            mock.patch.object(qmod.asyncio, "sleep", mock.AsyncMock()):
        asyncio.run(c.import_v3())
        made = db.q("SELECT id, title, source FROM qa_bugs ORDER BY id")
        assert [(r["title"], r["source"]) for r in made] == [("landing issue", "retest"), ("Landing issue", "retest"),
                                                            ("Passengers not spawning", "player"),
                                                            ("Jetway gets stuck", "oldhub")]
        ids = [r["id"] for r in made]
        assert ideas_posts[0].sent == [f"Thanks for reporting this! It's now with the QA team as **{qa.code(ids[2])}**."]
        assert not ideas_posts[1].sent and not ideas_posts[2].sent
        assert len(sent_hints) == 1 and f"same bug as **{qa.code(ids[0])}**" in sent_hints[0]
        assert dv.get(test_item)["status"] == "wontfix" and dv.get(other)["status"] != "wontfix"
        assert len(lead_cards) == 1 and lead_cards[0].title == "4 older bugs are now in #bug-reports"
        asyncio.run(c.import_v3())                               # once only
        assert len(db.q("SELECT id FROM qa_bugs")) == 4 and len(lead_cards) == 1
    names = lambda r: {t.name for t in qmod.QA.tags_for(forum, r)}   # noqa: E731
    assert names(qa.get(ids[0])) == {"New", "Retest"} and names(qa.get(ids[2])) == {"New", "From players"}
    db.run("UPDATE qa_bugs SET state='reproduced' WHERE id=?", ids[0])
    assert names(qa.get(ids[0])) == {"Real"}                         # it happens here too: no longer "Retest"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
