"""Offline tests for the one-off jobs of the Dev Desk clean-up (asbot/jobs/): the layout step only applies its own
changes, and the rebuild puts every bug where it belongs without pinging anyone.
Nothing connects to Discord: python tests/test_jobs.py"""
import asyncio
import json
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

from asbot import crew, db, devboard as dv, jobs, qa, retest, signoff, transcripts  # noqa: E402
from asbot.cogs import devdesk as ddmod, qa as qmod, retest as rmod  # noqa: E402
from asbot.jobs import devdesk_rebuild as rb, ideas_cleanup as ic, layout_step as ls  # noqa: E402
from asbot.layout.planner import Action, Plan  # noqa: E402

KIAN = 1324764902451314698
HQ = NS(id=1515668090619428917)
TESTER, SENIOR = 22, 23


def lplan(*actions, errors=()):
    return Plan(actions=list(actions), matches={}, extras=[], errors=list(errors))


NEW = Action("create_channel", "test_board", "+ text #test-board in QA TEAM", {"spec": None, "parent": None})
TAGS = Action("edit_channel", "dev_board", "~ #dev-board: tags", {"tags": ["Bug"], "_type": "forum"})
ORDER = Action("reorder", "", "> put categories and channels in layout order", {"needed": True})
QUIET = Action("reorder", "", "> order", {"needed": False})


def layout_run(p, rt=None, dd=None):
    g = NS(id=5)
    cogs = {"HQ": NS(hq=lambda: g), "Retest": rt, "DevDesk": dd}
    bot = NS(get_cog=cogs.get)
    with mock.patch.object(ls.sync, "make_plan", return_value=("layout", p)), \
            mock.patch.object(ls.sync, "run_plan", mock.AsyncMock()) as apply, \
            mock.patch.object(ls, "DiscordBackend", lambda guild: ("backend", guild.id)):
        out = asyncio.run(jobs.run(bot, "layout_step", {}))
    return out, apply


def test_layout_step_applies_only_its_own_changes():
    rt, dd = NS(post_board=mock.AsyncMock()), NS(mark=mock.Mock())
    p = lplan(NEW, TAGS, ORDER)
    out, apply = layout_run(p, rt, dd)
    assert apply.await_args.args[:4] == (5, "layout", p, ("backend", 5)) and "done" in out[0]
    assert "#test-board" in out[0] and rt.post_board.await_count == 1 and dd.mark.called, "the board moves in"
    for other in (Action("create_channel", "secret_room", "+ text #secret-room"),
                  Action("edit_channel", "dev_board", "~ #dev-board: name", {"name": "x", "tags": [], "_type": "forum"}),
                  Action("edit_channel", "crew_room", "~ #crew-room: topic", {"topic": "x"}),
                  Action("archive", "old", "- archive #old"), Action("edit_role", "qa", "~ role QA"),
                  Action("remove_category", "x", "- category X"), Action("create_role", "r", "+ role R")):
        out, apply = layout_run(lplan(NEW, other, ORDER))
        assert not apply.called and "nothing changed" in out[0] and other.text in out[1], other.op
    out, apply = layout_run(lplan(QUIET), rt)
    assert not apply.called and "already matches" in out[0] and rt.post_board.await_count == 2
    out, apply = layout_run(lplan(NEW, errors=["two channels share a key"]))
    assert not apply.called and "errors" in out[0] and "share a key" in out[1]
    bad = NS(post_board=mock.AsyncMock(side_effect=RuntimeError("x")))
    out, apply = layout_run(lplan(NEW), bad)
    assert apply.called and "follow by themselves" in out[-1], "a card that fails never fails the job"
    assert asyncio.run(jobs.run(NS(get_cog=lambda n: None), "layout_step", {}))[0].endswith("Nothing changed.")


# ---------- the Dev Desk clean-up (devdesk_rebuild) ----------
def shot(name: str, file=None, size: int = 1000, kind: str = "image/png", px=None):
    return NS(size=size, filename=name, content_type=kind, to_file=mock.AsyncMock(return_value=file or f"file:{name}"),
              width=px and px[0], height=px and px[1])


class Post:
    """A forum post that only remembers what was sent to it."""

    def __init__(self, tid: int, files: int = 0):
        self.id, self.sent, self.deleted, self.archived = tid, [], False, False
        self.text, self.edits = "", []                     # its first message, and each time it was opened or closed
        self.files = [shot(f"shot{n}.png", f"file-{tid}-{n}") for n in range(files)]
        self.later = []                                    # (message id, [files]): what came after the first message

    async def history(self, limit=None, oldest_first=True, after=None):
        if self.files and after is None:
            yield NS(attachments=self.files, author=NS(bot=True))
        for mid, files in self.later:
            if after is None or mid > after.id:
                yield NS(attachments=files, author=NS(bot=True))

    async def send(self, text=None, **kw):
        self.sent.append((text, kw))
        return NS(id=len(self.sent))

    async def delete(self):
        self.deleted = True

    async def fetch_message(self, mid):
        post = self

        async def edit(content=None, **kw):
            assert not post.archived, "Discord refuses an edit in a closed post"
            assert "attachments" not in kw, "the pictures of the first message stay"
            post.text = content
        return NS(content=self.text, edit=edit)

    async def edit(self, **kw):
        self.edits.append(kw)
        self.archived = kw.get("archived", self.archived)


def world():
    """A throw-away bot: the real Dev Desk, QA desk and test board rules on an empty database, Discord faked."""
    dv.tables()
    qa.tables()
    retest.tables()
    crew.tables()
    for t in ("dev_items", "fix_checks", "qa_bugs", "qa_log", "tickets", "ticket_messages", "kv", "crew", "hq_work",
              "hq_shifts"):
        db.run(f"DELETE FROM {t}")
    db.run("DELETE FROM sqlite_sequence WHERE name IN ('dev_items', 'fix_checks', 'qa_bugs', 'tickets')")
    crew.save(crew.Seat(TESTER, "qa", "junior", 0, None, 0, 0, "active"))
    crew.save(crew.Seat(SENIOR, "qa", "senior", 0, None, 0, 0, "active"))
    signoff.tables()
    db.run("DELETE FROM signoffs")
    posts: dict[int, Post] = {}
    with mock.patch.object(ddmod.DevDesk, "__init__", lambda self, bot: None):
        dd = ddmod.DevDesk(None)
    with mock.patch.object(rmod.Retest, "__init__", lambda self, bot: None):
        rt = rmod.Retest(None)
    with mock.patch.object(qmod.QA, "__init__", lambda self, bot: None):
        qc = qmod.QA(None)
    users = {}

    def user(uid):
        return users.setdefault(uid, NS(id=uid, display_name=f"user{uid}", send=mock.AsyncMock()))

    async def fetch(i):
        if i in posts:
            return posts[i]
        raise discord.NotFound(NS(status=404, reason="Not Found"), "gone")

    tk, news = NS(refresh=mock.AsyncMock()), NS(render_status=mock.AsyncMock())
    table = {"DevDesk": dd, "QA": qc, "Retest": rt, "Tickets": tk, "News": news,
             "QASessions": NS(refresh=mock.AsyncMock())}
    bot = NS(get_cog=table.get, get_user=user, get_channel=posts.get, fetch_channel=fetch, get_guild=lambda i: HQ)
    for c in (dd, rt, qc):
        c.bot, c.dirty = bot, False
        c.hq = lambda: HQ
    ids = iter(range(8000, 9000))

    async def post_item(iid):
        tid = next(ids)
        posts[tid] = Post(tid)
        dv.set_thread(iid, tid)
        db.kv_set(f"dev_card:{iid}", tid)

    dd.post_item = mock.AsyncMock(side_effect=post_item)
    dd.refresh_item, dd.mark, dd.ensure_tags = mock.AsyncMock(), mock.Mock(), mock.AsyncMock()
    dd.dm, dd.alert_p1 = mock.AsyncMock(), mock.AsyncMock()
    dd.ticket_story = mock.AsyncMock(return_value=("", Post(1, files=1).files))
    qc.refresh = mock.AsyncMock()
    rt.mark = mock.Mock()
    return NS(dd=dd, rt=rt, qc=qc, tk=tk, news=news, bot=bot, posts=posts, user=user, users=users)


def keep(tid: int, *names: str) -> None:
    """The files of a closed ticket, as the bot stores them when the ticket closes (asbot/transcripts.py)."""
    folder = transcripts.FILES / f"{tid:04d}"
    folder.mkdir(parents=True, exist_ok=True)
    saved = [f"{900 + n}_{name}" for n, name in enumerate(names)]
    for name in saved:
        (folder / name).write_bytes(b"picture")
    db.run("INSERT INTO ticket_messages(ticket_id, ts, who, kind, content, files) VALUES(?,?,?,?,?,?)", tid, db.now(),
           "A member", "member", "see the pictures", json.dumps(saved))


def seed(k) -> None:
    """The server as it was on 11 Dec, as far as the clean-up relies on it: tickets 0049-0066 and the older,
    closed ones the list names (their posts are gone, two left pictures), DEV-1..11 (1, 3 and 7 closed, DEV-2
    Planned), QA-1..74 all New with a post each."""
    old = (13, 14, 25, 27, 33, 34, 35, 36, 37, 45)
    for tid in old + tuple(range(49, 67)):
        db.run("INSERT INTO tickets(id, user_id, thread_id, topic, status, created) VALUES(?,?,?,?,?,?)", tid,
               9000 + tid, 7000 + tid, "bug", "closed" if tid in old + (49, 51, 56) else "open", db.now())
        if tid not in old:
            k.posts[7000 + tid] = Post(7000 + tid)
    keep(37, "roof.png", "roof2.png", "notes.txt")
    keep(45, "mission.png")
    for n in range(1, 12):
        dv.add("idea" if n == 4 else "bug", f"old title {n}", "> old words", merge=False, by=KIAN)
    for n in (1, 3, 7):
        dv.set_status(n, "wontfix", None, "gone")
    dv.set_status(2, "planned", KIAN)
    for n, ticks in ((5, [49]), (8, [58]), (9, [61]), (10, [62]), (11, [64])):
        db.run("UPDATE dev_items SET tickets=?, reporters=? WHERE id=?", str(ticks), str([9000 + ticks[0]]), n)
        db.kv_set(f"ticket_dev:{ticks[0]}", n)
    for n in (2, 4, 5, 6, 8, 9, 10, 11):
        k.posts[4000 + n] = Post(4000 + n, files=1 if n in (8, 10, 11) else 0)
        dv.set_thread(n, 4000 + n)
    for n in range(1, 75):
        b = qa.add(f"old qa title {n}", "words", reporter=1000 + n, source="import")
        qa.set_thread(b["id"], 5000 + n, 6000 + n)
        k.posts[5000 + n] = Post(5000 + n, files=2 if n % 4 == 1 else 0)
    qa.vote(17, TESTER, True)                                  # one tester had reproduced the roof bug
    k.posts[123] = Post(123, files=1)                          # the first report of it, in another server
    k.posts[5062].files = [NS(size=40_000_000, filename="clip.mp4", content_type="video/mp4", to_file=mock.AsyncMock())]


def rebuild(k, data):
    with mock.patch.object(rb, "load", return_value=data), mock.patch.object(rb, "PAUSE", 0), \
            mock.patch.object(rb, "RETRY", 0), \
            mock.patch.object(rb, "channel", return_value=mock.Mock(spec=discord.ForumChannel)):
        return asyncio.run(jobs.run(k.bot, "devdesk_rebuild", {}))


def quiet(k) -> None:
    """Nobody was pinged or written to: no DM, and every message in a post went out with mentions switched off."""
    assert not k.dd.dm.called and not k.dd.alert_p1.called
    assert not any(u.send.called for u in k.users.values())
    for p in k.posts.values():
        for text, kw in p.sent:
            assert kw.get("allowed_mentions") is not None and not kw["allowed_mentions"].everyone \
                and not kw["allowed_mentions"].users and not kw["allowed_mentions"].roles, text


LIST = {"place": "the live game (updated 10 Dec)", "items": [
    {"key": "phones", "mode": "open", "title": "Phones: chocks and ground power buttons don't respond",
     "area": "Ground crew", "device": "Mobile", "priority": 1, "public": True, "dev": 10, "merge_dev": [11],
     "tickets": [62, 63, 64], "body": "**What happens**\nNothing.\n**Code check (11 Dec):** Still there.",
     "test": "1. Tap PLACE."},
    {"key": "roof", "mode": "open", "title": "Passenger ends up outside the cabin", "area": "Passengers",
     "priority": 2, "qa": [17, 50], "also": [26], "see_qa": [72], "files": [123], "links": ["https://x.test/1"],
     "body": "**What happens**\nOn the roof.", "test": "1. Board."},
    {"key": "calm", "mode": "open", "kind": "idea", "title": "Players can't block another player's work",
     "area": "Ground crew", "priority": 2, "see_tickets": [50], "body": "**The idea**\nNo blocking."},
    {"key": "perf", "mode": "open", "title": "Low FPS on phones", "area": "Performance", "priority": 2, "dev": 2,
     "qa": [62], "tickets": [60], "body": "**What happens**\nLag.", "test": "1. Play."},
    {"key": "crew", "mode": "verify", "title": "Crew access waits repeats", "area": "Ground crew", "priority": 2,
     "qa": [58], "tickets": [57], "body": "**What happens**\nIt repeats.\n**Code check (11 Dec):** Looks fixed.",
     "test": "1. Park."},
    {"key": "tug", "mode": "verify", "title": "Tug won't move", "area": "Ground crew", "priority": 3,
     "qa": [53, 55], "also": [31], "body": "**What happens**\nStuck.", "test": "1. Push."},
    {"key": "door", "mode": "close", "qa": [40, 59], "why": "By design: the doors close by themselves."},
]}


def test_rebuild_sorts_every_report():
    k = world()
    seed(k)
    out = rebuild(k, LIST)
    assert "**4** items are on the dev board in New (2 new posts, 2 rewritten, 1 merged away)" in out[0], out
    assert "**2** old reports that look fixed" in out[0] and "**2** QA cards closed" in out[0]
    quiet(k)
    # the same bug twice on the board: DEV-11 joins DEV-10, with its ticket, its files and a real title
    a, gone = dv.get(10), dv.get(11)
    assert a["status"] == "new" and a["priority"] == 1 and a["public"] == 1 and a["device"] == "Mobile"
    assert a["title"].startswith("Phones: chocks") and a["body"].startswith("**What happens**\nNothing.")
    assert a["test"] == "1. Tap PLACE." and dv.jl(a["tickets"]) == [62, 64, 63]
    assert set(dv.jl(a["reporters"])) == {9062, 9063, 9064} and a["reports"] == 3
    assert gone["status"] == "wontfix" and gone["merged_into"] == 10 and k.posts[4011].deleted
    assert [db.kv_get(f"ticket_dev:{t}") for t in (62, 63, 64)] == [10, 10, 10]
    assert {c.args[0] for c in k.tk.refresh.await_args_list} == {60, 63}, "only the tickets that are new on an item"
    said = [t for t, _kw in k.posts[4010].sent]
    assert said == ["Files from DEV-11 (merged in).", "Evidence from ticket 0063."], said
    # a new item: its QA bugs follow it, the same-bug report is merged, the pictures come along
    b = db.one("SELECT * FROM dev_items WHERE title='Passenger ends up outside the cabin'")
    assert b["status"] == "new" and b["by_id"] is None and b["public"] == 0 and b["thread_id"] in k.posts
    assert (qa.get(17)["state"], qa.get(17)["dev_item"], qa.get(17)["severity"]) == ("devs", b["id"], 2)
    assert (qa.get(50)["state"], qa.get(50)["dup_of"]) == ("dup", 17) and qa.jl(qa.get(17)["reporters"]) == [1017, 1050]
    assert (qa.get(26)["state"], qa.get(26)["dev_item"]) == ("devs", b["id"]) and qa.get(72)["state"] == "new"
    assert set(dv.jl(b["reporters"])) == {1017, 1050, 1026, 1072} and b["reports"] == 3
    links = dv.jl(b["links"])
    assert links[0].endswith("/1515668090619428917/5017") and links[-1] == "https://x.test/1" and len(links) == 4
    said = k.posts[b["thread_id"]].sent
    assert [t for t, _kw in said] == ["Evidence from QA-17.", "Evidence from the first report."], said
    assert [len(kw["files"]) for _t, kw in said] == [2, 1], "QA-50 and QA-26 have no pictures"
    # an idea from a player report: on the board, but the ticket is not "with the developers"
    c = db.one("SELECT * FROM dev_items WHERE kind='idea' AND title LIKE 'Players can%'")
    assert c["status"] == "new" and dv.jl(c["tickets"]) == [] and db.kv_get("ticket_dev:50") is None
    assert dv.jl(c["links"]) == ["https://discord.com/channels/1515668090619428917/7050"]
    # Planned goes back to New; an open ticket about it shows "with the developers"
    d = dv.get(2)
    assert d["status"] == "new" and d["title"] == "Low FPS on phones" and db.kv_get("ticket_dev:60") == 2
    assert (qa.get(62)["state"], qa.get(62)["dev_item"]) == ("devs", 2)
    text, kw = k.posts[4002].sent[0]
    assert text.startswith("Evidence from QA-62. 1 more file is too big to copy") and "files" not in kw
    # looks fixed: no post, a check on the test board, the QA bugs wait for a re-test
    v = db.one("SELECT * FROM dev_items WHERE title='Crew access waits repeats'")
    assert v["status"] == "shipped" and v["shipped_at"] is None and v["thread_id"] is None and v["public"] == 0
    chk = retest.waiting_for(v["id"])
    assert chk is not None and chk["place"] == "the live game (updated 10 Dec)" and retest.where(v, chk) == "live game"
    assert (qa.get(58)["state"], qa.get(58)["dev_item"]) == ("fixed", v["id"]) and db.kv_get("ticket_dev:57") is None
    assert dv.board([KIAN])["fixed_week"] == 0, "an old report that looks fixed is not this week's fix"
    t = db.one("SELECT * FROM dev_items WHERE title='Tug won''t move'")
    assert [qa.get(n)["state"] for n in (53, 55, 31)] == ["fixed", "dup", "fixed"] and qa.get(31)["dev_item"] == t["id"]
    # not a bug: the QA cards close with the reason
    assert [(qa.get(n)["state"], qa.get(n)["note"]) for n in (40, 59)] == [("closed", LIST["items"][-1]["why"])] * 2
    assert dv.known_issues() == ["Phones: chocks and ground power buttons don't respond · Investigating",
                                 "old title 5 · Investigating", "old title 6 · Investigating",
                                 "old title 8 · Investigating", "old title 9 · Investigating"]
    assert not [r for r in dv.open_items() if r["status"] != "new"], "nothing in Planned, Doing or Ready"
    assert k.news.render_status.await_count >= 1 and k.rt.mark.called and k.dd.mark.called


def test_rebuild_twice_changes_nothing_and_a_cut_run_is_finished():
    k = world()
    seed(k)
    down, tries = [True], []

    async def refresh(bid):
        if bid == 17 and down:
            tries.append(bid)
            raise RuntimeError("Discord fell over")

    k.qc.refresh = mock.AsyncMock(side_effect=refresh)
    out = rebuild(k, LIST)
    assert "Not done (the next run tries again): roof (RuntimeError)" in "\n".join(out), out
    assert len(tries) == 2, "an entry that failed gets a second try in the same run"
    assert "**3** items are on the dev board" in out[0], out
    n_items = db.one("SELECT COUNT(*) n FROM dev_items")["n"]
    down.clear()
    out = rebuild(k, LIST)                                     # the second plan, a few minutes later
    assert "**1** more items are on the dev board" in out[0] and "6 entries were already done" in out[1], out
    assert db.one("SELECT COUNT(*) n FROM dev_items")["n"] == n_items, "no second item for the entry that failed"
    b = db.one("SELECT * FROM dev_items WHERE title='Passenger ends up outside the cabin'")
    assert qa.get(17)["dev_item"] == b["id"] and qa.get(26)["state"] == "devs"
    assert [t for t, _kw in k.posts[b["thread_id"]].sent] == ["Evidence from QA-17.", "Evidence from the first report."]
    sent = {p.id: len(p.sent) for p in k.posts.values()}
    assert rebuild(k, LIST) == ["Dev Desk clean-up: nothing left to do (7 entries were done before)."]
    assert sent == {p.id: len(p.sent) for p in k.posts.values()}, "files are not sent twice"
    quiet(k)


def test_an_item_without_a_post_is_not_done():
    k = world()
    seed(k)
    real, calls = k.dd.post_item.side_effect, []

    async def post_item(iid):
        calls.append(iid)
        if len(calls) > 2:                                     # Discord refuses the first two posts, as post_item
            await real(iid)                                    # only logs that, the item has no post afterwards

    k.dd.post_item = mock.AsyncMock(side_effect=post_item)
    k.rt = None
    k.bot.get_cog = {"DevDesk": k.dd, "QA": k.qc, "Tickets": k.tk}.get        # and the test board isn't loaded
    out = "\n".join(rebuild(k, LIST))
    assert "Not done" not in out and "**4** items are on the dev board" in out, out
    assert calls[0] == calls[2] and calls[1] != calls[0], "the entries that failed came round again"
    assert all(r["thread_id"] in k.posts for r in dv.open_items() if r["id"] not in (5, 6, 8, 9))
    quiet(k)


def test_rebuild_leaves_what_people_decided():
    k = world()
    seed(k)
    dv.set_status(10, "shipped", KIAN)                         # fixed and shipped since the list was written
    qa.sort_out(40, "verified", KIAN)                          # a tester already settled it
    other, _ = dv.add("bug", "Roof again", merge=False)        # QA-50 had been sent to the developers on its own
    k.posts[4099] = Post(4099, files=1)
    dv.set_thread(other["id"], 4099)
    qa.sort_out(50, "devs", KIAN, dev_item=other["id"], severity=3)
    out = "\n".join(rebuild(k, LIST))
    assert "DEV-10 is **Shipped** already: left as it is." in out and dv.get(10)["title"] == "old title 10"
    assert dv.get(11)["status"] == "new", "its double is not merged into a closed item"
    assert qa.get(40)["state"] == "verified" and qa.get(59)["state"] == "closed"
    b = db.one("SELECT * FROM dev_items WHERE title='Passenger ends up outside the cabin'")
    assert dv.get(other["id"])["merged_into"] == b["id"] and k.posts[4099].deleted, "no double on the board"
    assert (qa.get(50)["state"], qa.get(50)["dup_of"]) == ("dup", 17)
    assert b["body"] == "**What happens**\nOn the roof.", "a merge never rewrites the checked report"
    quiet(k)


MORE = [
    {"key": "more_roof", "mode": "add", "adds_to": "roof", "tickets": [37, 34],
     "note": "Tickets 0034 and 0037: the player sits on the roof."},
    {"key": "more_phones", "mode": "add", "adds_to": "phones", "tickets": [65], "links": ["https://x.test/clip"],
     "note": "Ticket 0065: the same on a tablet."},
    {"key": "more_tug", "mode": "add", "adds_to": "tug", "tickets": [13], "note": "Ticket 0013: the tug never moved."},
    {"key": "more_door", "mode": "add", "adds_to": "door", "tickets": [14]},
]


def test_older_reports_join_the_item_that_is_there():
    k = world()
    seed(k)
    data = {**LIST, "items": MORE + LIST["items"]}             # wherever they stand in the list, they run last
    out = rebuild(k, data)
    assert "**4** items are on the dev board in New" in out[0] and "**3** items got the older reports" in out[1], out
    assert "The item for **door** was closed or is gone" in out[2], out
    quiet(k)
    # closed tickets: their people and their pictures (from the bot's own store) come along, the report gets a line
    b = db.one("SELECT * FROM dev_items WHERE title='Passenger ends up outside the cabin'")
    assert dv.jl(b["tickets"]) == [37, 34] and b["reports"] == 5 and {9034, 9037} <= set(dv.jl(b["reporters"]))
    assert b["body"] == ("**What happens**\nOn the roof.\n"
                         "**Also reported:** Tickets 0034 and 0037: the player sits on the roof.")
    text, kw = k.posts[b["thread_id"]].sent[-1]
    assert text == "Evidence from ticket 0037 (closed)." and [f.filename for f in kw["files"]] == ["roof.png", "roof2.png"]
    assert db.kv_get("ticket_dev:37") is None and b["status"] == "new"
    # an open ticket that came later: linked like any other; the line sits above the developers' part
    a = dv.get(10)
    assert dv.jl(a["tickets"]) == [62, 64, 63, 65] and a["reports"] == 4 and db.kv_get("ticket_dev:65") == 10
    assert a["body"] == ("**What happens**\nNothing.\n**Also reported:** Ticket 0065: the same on a tablet.\n"
                         "**Code check (11 Dec):** Still there.")
    assert "Also reported" in dv.tester_text(a) and "Code check" not in dv.tester_text(a)
    assert dv.jl(a["links"])[-2:] == ["https://x.test/clip", "https://discord.com/channels/1515668090619428917/7065"]
    assert a["title"].startswith("Phones: chocks") and a["priority"] == 1, "nothing else about the item changes"
    assert k.posts[4010].sent[-1][0] == "Evidence from ticket 0065."
    assert 65 in {c.args[0] for c in k.tk.refresh.await_args_list}
    # an old report that waits on the test board has no post: it gets the ticket and the line, nothing is sent
    t = db.one("SELECT * FROM dev_items WHERE title='Tug won''t move'")
    assert dv.jl(t["tickets"]) == [13] and t["status"] == "shipped" and t["thread_id"] is None and t["reports"] == 4
    assert t["body"] == "**What happens**\nStuck.\n**Also reported:** Ticket 0013: the tug never moved."
    sent = {p.id: len(p.sent) for p in k.posts.values()}
    assert rebuild(k, data) == ["Dev Desk clean-up: nothing left to do (11 entries were done before)."]
    assert sent == {p.id: len(p.sent) for p in k.posts.values()} and dv.get(10)["reports"] == 4, "nothing twice"


def test_older_reports_wait_for_their_item_and_follow_a_merge():
    k = world()
    seed(k)
    down = [True]

    async def refresh(bid):
        if bid == 17 and down:
            raise RuntimeError("Discord fell over")

    k.qc.refresh = mock.AsyncMock(side_effect=refresh)
    data = {**LIST, "items": LIST["items"] + MORE[:1]}
    out = "\n".join(rebuild(k, data))
    assert "Not done (the next run tries again): roof (RuntimeError), more_roof (RuntimeError)" in out, out
    b = db.one("SELECT * FROM dev_items WHERE title='Passenger ends up outside the cabin'")
    assert "Also reported" not in b["body"] and dv.jl(b["tickets"]) == [], "its own entry writes the report first"
    down.clear()
    out = rebuild(k, data)
    assert "**1** items got the older reports" in out[1], out
    b = dv.get(b["id"])
    assert b["body"].endswith("**Also reported:** Tickets 0034 and 0037: the player sits on the roof.")
    assert dv.jl(b["tickets"]) == [37, 34] and b["reports"] == 5
    # someone merged the item into another one since: a later line about it lands where the bug lives now
    assert dv.merge(b["id"], 10, KIAN) is None
    late = {"key": "late", "mode": "add", "adds_to": "roof", "tickets": [33], "note": "Ticket 0033: once more."}
    n = dv.get(10)["reports"]
    out = rebuild(k, {**data, "items": data["items"] + [late]})
    a = dv.get(10)
    assert "**1** item on the dev board got more reports about it" in out[0], out
    assert 33 in dv.jl(a["tickets"]) and a["reports"] == n + 1
    assert "**Also reported:** Ticket 0033: once more." in a["body"] and "once more" not in dv.get(b["id"])["body"]
    long = {"key": "long", "mode": "add", "adds_to": "phones", "note": "x" * 3000}
    out = "\n".join(rebuild(k, {**data, "items": data["items"] + [late, long]}))
    assert "DEV-10: the line about its older reports did not fit in the report." in out and len(dv.get(10)["body"]) < 400
    quiet(k)


def test_a_report_on_the_board_gets_only_its_newer_pictures():
    """A ticket that is on an item already got more words and one more picture: the item gets a line and only that
    picture (what it had is not sent twice)."""
    k = world()
    seed(k)
    rebuild(k, LIST)
    k.posts[7063].files = [shot("first.png")]
    k.posts[7063].later = [(50, [shot("old.png")]), (90, [shot("new.png"), shot("notes.txt", kind="text/plain")])]
    more = {"key": "again", "mode": "add", "adds_to": "phones", "reports": 1, "files": [7063], "files_after": 60,
            "note": "Ticket 0063 again: the same on a tablet."}
    data = {**LIST, "items": LIST["items"] + [more]}
    before, sent = dv.get(10), len(k.posts[4010].sent)
    out = rebuild(k, data)
    assert out[0] == ("Dev Desk clean-up: **1** item on the dev board got more reports about it (tickets, people, "
                      "pictures). Files copied: 1."), out
    assert out[1] == "7 entries were already done by an earlier run." and len(out) == 2, out
    a = dv.get(10)
    assert a["reports"] == before["reports"] + 1 and a["tickets"] == before["tickets"], "no ticket twice"
    assert "**Also reported:** Ticket 0063 again: the same on a tablet.\n**Code check" in a["body"]
    text, kw = k.posts[4010].sent[-1]
    assert text == "Evidence from the same report, sent later." and kw["files"] == ["file:new.png"]
    assert len(k.posts[4010].sent) == sent + 1 and kw["allowed_mentions"].everyone is False
    assert rebuild(k, data) == ["Dev Desk clean-up: nothing left to do (8 entries were done before)."]
    assert len(k.posts[4010].sent) == sent + 1 and dv.get(10)["reports"] == a["reports"]
    quiet(k)


def test_a_tester_settles_an_old_report():
    k = world()
    seed(k)
    rebuild(k, LIST)
    v = db.one("SELECT * FROM dev_items WHERE title='Crew access waits repeats'")
    t = db.one("SELECT * FROM dev_items WHERE title='Tug won''t move'")
    assert asyncio.run(k.rt.verdict(v["id"], k.user(TESTER), True, "parks fine", "PC")) is None
    assert asyncio.run(k.rt.verdict(t["id"], k.user(TESTER), False, "the tug still sits there", "PC")) is None
    assert qa.get(58)["state"] == "fixed", "nothing happens before a Senior signs"
    for r in signoff.queue(SENIOR):
        assert signoff.sign(r["id"], SENIOR) is None
        asyncio.run(k.rt.signed_fix(signoff.get(r["id"]), SENIOR))
    assert qa.get(58)["state"] == "verified" and dv.get(v["id"])["status"] == "shipped"
    assert dv.get(v["id"])["thread_id"] is None, "it works: the developers never see it"
    back = dv.get(t["id"])
    assert back["status"] == "new" and back["owner"] is None and back["thread_id"] in k.posts, "now it is a real bug"
    assert [qa.get(n)["state"] for n in (53, 31)] == ["devs", "devs"]
    assert "Still broken" in k.posts[back["thread_id"]].sent[0][0] and "the tug still sits there" in back["reason"]
    assert retest.waiting_for(t["id"]) is None and t["id"] in [r["id"] for r in dv.queue()]


def test_the_list_is_sealed():
    raw = rb.seal(LIST, "token-one")
    assert raw.startswith(b"gAAAA") and b"chocks" not in raw and b"What happens" not in raw
    assert rb.unseal(raw, "token-one") == LIST
    f = Path(tempfile.mkdtemp()) / "list.bin"
    f.write_bytes(raw)
    assert rb.load(f, "token-one") == LIST and rb.load(f, "token-two") is None and rb.load(f.with_name("no"), "x") is None
    k = world()
    with mock.patch.object(rb, "load", return_value=None):
        assert asyncio.run(jobs.run(k.bot, "devdesk_rebuild", {})) == [
            "Dev Desk clean-up: the list can't be opened (missing, or packed with another token). Nothing changed."]
    with mock.patch.object(rb, "load", return_value=LIST):
        k.bot.get_cog = {"DevDesk": None}.get
        assert "isn't running" in asyncio.run(jobs.run(k.bot, "devdesk_rebuild", {}))[0]
    e = rb.entry({"key": "x", "qa": [1]})
    assert e["mode"] == "open" and e["kind"] == "bug" and e["also"] == [] and e["priority"] == 3
    assert rb.DATA.exists() and rb.DATA.read_bytes().startswith(b"gAAAA"), "the packed list ships with the bot"


async def dry(data: dict) -> str:
    """tools/rebuild_pack.py --dry: the whole list against this throw-away bot. Returns what the boards hold after."""
    k = world()
    seed(k)
    with mock.patch.object(rb, "load", return_value=data), mock.patch.object(rb, "PAUSE", 0), \
            mock.patch.object(rb, "RETRY", 0), \
            mock.patch.object(rb, "channel", return_value=mock.Mock(spec=discord.ForumChannel)):
        out = await jobs.run(k.bot, "devdesk_rebuild", {})
        again = await jobs.run(k.bot, "devdesk_rebuild", {})
    quiet(k)
    lines = ["RUN 1:", *out, "", "RUN 2:", *again, "", "DEV BOARD (open):"]
    for r in sorted(dv.open_items(), key=lambda r: (r["kind"] == "idea", r["priority"], r["id"])):
        lines.append(f"  {dv.code(r['id']):7} P{r['priority']} {r['status']:5} {r['kind']:4} {dv.area_of(r):11} "
                     f"x{r['reports']} t{len(dv.jl(r['tickets']))} l{len(dv.jl(r['links']))} "
                     f"f{sum(len(kw.get('files', [])) for _t, kw in k.posts[r['thread_id']].sent)} "
                     f"{'pub ' if r['public'] else '    '}{r['title']}")
    lines += ["", "TEST BOARD (looks fixed, QA verifies):"]
    for c in db.q("SELECT * FROM fix_checks WHERE state='wait' ORDER BY id"):
        r = dv.get(c["item_id"])
        lines.append(f"  {dv.code(r['id']):7} P{r['priority']} {r['title']}  [{', '.join(qa.code(b['id']) for b in qa.by_dev_item(r['id']))}]")
    cut, longest = [], 0
    for r in dv.open_items():                                  # the card as the developers see it
        text = "\n".join(getattr(c, "content", "") or "" for c in ddmod.item_view(r).walk_children())
        longest = max(longest, len(text))
        if r["body"] not in text:
            cut.append(f"{dv.code(r['id'])} ({len(r['body'])})")
    lines += ["", f"Longest dev card: {longest} characters (4000 fit). Reports cut short on the card: "
              + (", ".join(cut) or "none")]
    lines += ["", "QA BUGS: " + ", ".join(f"{s} {n}" for s, n in sorted(qa.counts().items()))]
    left = [qa.code(b["id"]) for b in db.q("SELECT id FROM qa_bugs WHERE state IN ('new','reproduced','needs_info')")]
    lines.append("QA bugs still unsorted: " + (", ".join(left) or "none"))
    lines.append("Known issues shown to players: " + " | ".join(dv.known_issues()))
    return "\n".join(lines)


def test_the_real_list_runs_clean():
    """Only on the PC that holds the private list (_local/rebuild): every entry lands, nothing stays unsorted."""
    src = ROOT / "_local" / "rebuild"
    if not src.exists():
        return
    sys.path.insert(0, str(ROOT / "tools"))
    import rebuild_pack as pack
    raw = pack.read()
    data = pack.build(raw)
    bad, _warn = pack.check(raw, data)
    assert not bad, bad
    text = asyncio.run(dry(data))
    assert "Not done" not in text and "QA bugs still unsorted: none" in text, text
    assert "RUN 2:\nDev Desk clean-up: nothing left to do" in text
    assert "Reports cut short on the card: none" in text, text[text.index("Longest dev card"):][:300]
    assert not [r for r in dv.open_items() if r["status"] != "new"]


# ---------- #ideas is for ideas only (ideas_cleanup) ----------
FORUM = 500


class Idea:
    """An old post in #ideas: what it holds, and whether it is still there."""

    def __init__(self, tid: int, files=(), parent: int = FORUM, replies=()):
        self.id, self.name, self.parent_id, self.deleted = tid, f"post {tid}", parent, False
        self.first, self.replies = list(files), list(replies)

    async def history(self, limit=None, oldest_first=True):
        yield NS(author=NS(bot=False), attachments=self.first)
        yield NS(author=NS(bot=True), attachments=[shot("card.png")])        # the bot's own card is not evidence
        for files in self.replies:
            yield NS(author=NS(bot=False), attachments=list(files))

    async def delete(self, reason=None):
        self.deleted = True


def ideas(k, *posts, tags=("Suggestion", "Bug", "UI", "New"), also=()):
    """The main server with these posts in #ideas (`also` = ids on the job's list that are gone). -> (forum, run)."""
    forum = mock.Mock(spec=discord.ForumChannel)
    forum.id, forum.edit = FORUM, mock.AsyncMock()
    forum.available_tags = [NS(name=t) for t in tags]
    there = {p.id: p for p in posts}

    async def fetch(i):
        if i in there and not there[i].deleted:
            return there[i]
        raise discord.NotFound(NS(status=404, reason="Not Found"), "gone")

    k.bot.guild_id = 1
    k.bot.get_guild = lambda i: NS(id=1, get_thread=lambda t: None, fetch_channel=fetch)

    def run():
        with mock.patch.object(ic, "channel", return_value=forum), mock.patch.object(ic, "PAUSE", 0), \
                mock.patch.object(ic, "POSTS", tuple(sorted(there)) + tuple(also)):
            return asyncio.run(jobs.run(k.bot, "ideas_cleanup", {}))
    return forum, run


def test_old_bug_posts_leave_ideas_and_nothing_is_lost():
    k = world()
    url = "https://discord.com/channels/1/{}"
    # 901: a QA bug with its picture in Staff HQ already. 902: a QA card without words, one picture is missing there.
    # 903: only a dev item links to it. 904: gone already. 905: no home for its picture. 906: a clip too big to copy.
    for n, tid in ((1, 901), (2, 902), (3, 904), (4, 906)):
        b = qa.add(f"bug {n}", "(no text, see the original post)\n\n-# 2 replies in the old post." if n == 2 else "words",
                   reporter=1000 + n, source="import", link=url.format(tid), origin=tid)
        qa.set_thread(b["id"], 5000 + n, 6000 + n)
        k.posts[5000 + n] = Post(5000 + n)
    k.posts[5001].files = [shot("a.png")]
    k.posts[5002].files = [shot("b.png")]
    said = "-# Reported by <@100{}> · from a player post in #ideas · [original post]({})"
    k.posts[5001].text = "words\n\n" + said.format(1, url.format(901))
    k.posts[5002].text = "(no text, see the original post)\n\n-# 2 replies in the old post.\n\n" + said.format(2, url.format(902))
    k.posts[5002].archived = True                              # its QA bug is closed
    k.posts[5004].text = "words\n\n" + said.format(4, url.format(906))
    item, _ = dv.add("bug", "Bright carts", "> words", merge=False, by=KIAN)
    db.run("UPDATE dev_items SET links=? WHERE id=?", json.dumps(["https://x.test/keep", url.format(903)]), item["id"])
    k.posts[4001] = Post(4001)
    dv.set_thread(item["id"], 4001)
    posts = [Idea(901, [shot("a.png")]), Idea(902, [shot("b.png")], replies=[[shot("reply.png"), shot("notes.txt", kind="text/plain")]]),
             Idea(903, [shot("c.mp4", kind="video/mp4")]), Idea(905, [shot("lost.png")]),
             Idea(906, [shot("huge.mov", size=50_000_000, kind="video/quicktime")]), Idea(907, parent=77)]
    forum, run = ideas(k, *posts, also=(904, 999))
    out = run()
    gone = {p.id for p in posts if p.deleted}
    assert gone == {901, 902, 903}, gone
    assert out[0] == ("#ideas clean-up: **3** old bug reports are removed from #ideas (the bugs are on the dev board). "
                      "The tag **Bug** is gone from the forum."), out
    assert "2 were gone already." in out and "3 files were copied to Staff HQ first." in out, out
    notes = "\n".join(out)
    assert "**post 905** stays: its pictures have no place in Staff HQ." in notes
    assert "**post 906** stays: a file in it is too big to copy." in notes and "907 is not a post in #ideas" in notes
    # what Staff HQ did not have was copied first, to the card that owns the bug
    assert not k.posts[5001].sent, "its picture was there already"
    text, kw = k.posts[5002].sent[0]
    assert text == "From the first report in #ideas (that post is removed)."
    assert kw["files"] == ["file:reply.png", "file:notes.txt"], "replies too, and not only pictures"
    assert kw["allowed_mentions"].everyone is False
    assert k.posts[4001].sent[0][1]["files"] == ["file:c.mp4"]
    # dead links are gone, everything else stays
    assert [b["link"] for b in db.q("SELECT link FROM qa_bugs ORDER BY id")] == [None, None, None, url.format(906)]
    assert qa.get(2)["body"] == "(no text in the report)\n\n-# 2 replies in the old post."
    # the QA posts' own first messages do not point at a removed post any more; a closed post is closed again
    assert "**2** QA posts in Staff HQ no longer link to a removed post." in out, out
    gone_now = "-# Reported by <@100{}> · from a player post in #ideas (that post is removed)"
    assert k.posts[5001].text == "words\n\n" + gone_now.format(1) and not k.posts[5001].edits
    assert k.posts[5002].text == "(no text in the report)\n\n-# 2 replies in the old post.\n\n" + gone_now.format(2)
    assert k.posts[5002].archived and k.posts[5002].edits == [{"archived": False}, {"archived": True}]
    assert url.format(906) in k.posts[5004].text, "that post stays in #ideas, so its link stays too"
    assert dv.jl(dv.get(item["id"])["links"]) == ["https://x.test/keep"]
    assert {c.args[0] for c in k.qc.refresh.await_args_list} == {1, 2, 3}
    assert [c.args[0] for c in k.dd.refresh_item.await_args_list] == [item["id"]]
    assert [t.name for t in forum.edit.await_args.kwargs["available_tags"]] == ["Suggestion", "UI", "New"]
    for u in k.users.values():
        assert not u.send.called, "nobody is written to"
    # a second run: done posts are skipped, the two that stay are named again, no card is touched twice
    forum.available_tags = [NS(name=t) for t in ("Suggestion", "UI", "New")]
    forum.edit.reset_mock()
    n = k.qc.refresh.await_count
    out = run()
    assert out[0].startswith("#ideas clean-up: **0** old bug reports") and "5 posts were done by an earlier run." in out
    assert "**post 905** stays" in "\n".join(out)
    assert not forum.edit.called and k.qc.refresh.await_count == n and len(k.posts[5002].sent) == 1


def test_a_copy_is_told_by_name_and_pixels():
    """Discord stores a picture in its own format later: the byte size changes, the pixels do not. And two different
    pictures can share a name ("image.png")."""
    old = shot("image.png", size=173_354, kind="image/webp", px=(793, 721))
    assert ic.same(old, shot("image.png", size=191_375, px=(793, 721))), "the same picture, stored again"
    assert not ic.same(old, shot("image.png", size=173_354, px=(988, 406))), "another picture with that name"
    assert not ic.same(old, shot("other.png", size=173_354, px=(793, 721)))
    assert ic.same(shot("clip.mov", size=1000), shot("clip.mov", size=1040)), "no pixels: the size, roughly"
    assert not ic.same(shot("clip.mov", size=1000), shot("clip.mov", size=2000))
    k = world()
    b = qa.add("bug", "words", reporter=1, source="import", link="https://discord.com/channels/1/901", origin=901)
    qa.set_thread(b["id"], 5001, 6001)
    k.posts[5001] = Post(5001)
    k.posts[5001].files = [shot("image.png", size=191_375, px=(793, 721))]
    # the post holds that picture, and a second one with the same name: only the second is new to Staff HQ
    two = Idea(901, [old, shot("image.png", "file:second", size=50_000, px=(640, 480))])
    forum, run = ideas(k, two)
    out = run()
    assert two.deleted and "1 file was copied to Staff HQ first." in out, out
    assert [kw["files"] for _t, kw in k.posts[5001].sent] == [["file:second"]]
    # 12 files that Staff HQ lacks go over in two messages, none is dropped
    k = world()
    b = qa.add("bug", "words", reporter=1, source="import", link="https://discord.com/channels/1/902", origin=902)
    qa.set_thread(b["id"], 5002, 6002)
    k.posts[5002] = Post(5002)
    many = Idea(902, [shot(f"p{n}.png") for n in range(12)])
    forum, run = ideas(k, many)
    out = run()
    assert many.deleted and "12 files were copied to Staff HQ first." in out, out
    assert [len(kw["files"]) for _t, kw in k.posts[5002].sent] == [10, 2]


def test_qa_posts_of_removed_posts_lose_the_dead_link():
    """The first run removed the posts but left "original post" as a link in the QA posts' first messages."""
    k = world()
    url = "https://discord.com/channels/1/{}"
    for n, tid in ((1, 901), (2, 902), (3, 903)):
        b = qa.add(f"bug {n}", "(no text: the report was a picture)" if n == 1 else "words", reporter=1000 + n,
                   source="import", origin=tid)                  # the first run took the link off the bug already
        qa.set_thread(b["id"], 5000 + n, 6000 + n)
        k.posts[5000 + n] = Post(5000 + n)
        k.posts[5000 + n].text = (f"{'(no text, see the original post)' if n == 1 else 'words'}\n\n-# Reported by "
                                  f"<@{1000 + n}> · from a player post in #ideas · [original post]({url.format(tid)})")
        db.kv_set(ic.KV + str(tid), 1)                           # removed by the first run
    k.posts[5001].archived = True
    lost = k.posts.pop(5003)                                     # Discord does not answer for this one
    forum, run = ideas(k, also=(901, 902, 903), tags=("Suggestion", "New"))
    out = run()
    assert out[:2] == ["#ideas clean-up: **2** QA posts in Staff HQ no longer link to a removed post.",
                       "3 posts were done by an earlier run."], out
    assert out[2] == "- QA-3: its first message still links to the old post (LookupError). The next run tries again."
    assert k.posts[5001].text == ("(no text in the report)\n\n-# Reported by <@1001> · from a player post in #ideas "
                                  "(that post is removed)")
    assert k.posts[5001].archived and qa.get(1)["body"] == "(no text in the report)"
    assert "original post" not in k.posts[5002].text and not k.posts[5002].edits and not k.posts[5002].sent
    assert not forum.edit.called and not k.qc.refresh.called, "nothing else is touched"
    # the next run finishes the one that failed, and only that one
    k.posts[5003] = lost
    assert run() == ["#ideas clean-up: **1** QA post in Staff HQ no longer links to a removed post.",
                     "3 posts were done by an earlier run."]
    assert run() == ["#ideas clean-up: nothing left to do (3 posts were done before)."]
    # a post made the other way ("Open the original post" on its own line) loses that line
    assert ic.reword("words\n\n-# Came from: players\n-# [Open the original post](https://discord.com/channels/1/77)", 77) \
        == "words\n\n-# Came from: players"
    assert ic.reword("see [original post](https://discord.com/channels/1/78) · [original post](https://x/1/77)", 77) \
        == "see [original post](https://discord.com/channels/1/78) (that post is removed)", "only its own link"


def test_ideas_cleanup_is_safe_when_things_are_missing():
    k = world()
    forum, run = ideas(k, Idea(901), tags=("Suggestion", "New"), also=(999,))
    out = run()
    assert out == ["#ideas clean-up: **1** old bug report is removed from #ideas (the bugs are on the dev board).",
                   "1 was gone already."], out
    assert not forum.edit.called, "no Bug tag: nothing to change"
    assert run() == ["#ideas clean-up: nothing left to do (2 posts were done before)."]
    # no forum: nothing happens
    with mock.patch.object(ic, "channel", return_value=None):
        assert asyncio.run(jobs.run(k.bot, "ideas_cleanup", {})) == [
            "#ideas clean-up: the forum isn't reachable. Nothing changed."]
    # Discord refuses one delete: that post is tried again by the next run, the rest goes on
    k = world()
    bad, fine = Idea(901), Idea(902)
    bad.delete = mock.AsyncMock(side_effect=discord.Forbidden(NS(status=403, reason="x"), "no"))
    forum, run = ideas(k, bad, fine)
    out = "\n".join(run())
    assert fine.deleted and "901: not done (Forbidden). The next run tries again." in out and "**1** old bug" in out
    assert db.kv_get(ic.KV + "901") is None and db.kv_get(ic.KV + "902") == 1
    # a card that can't be redrawn does not keep a post: the post goes, the card is named
    k = world()
    b = qa.add("bug", "words", reporter=1, source="import", link="https://discord.com/channels/1/903", origin=903)
    k.qc.refresh = mock.AsyncMock(side_effect=RuntimeError("x"))
    post = Idea(903)
    forum, run = ideas(k, post)
    out = "\n".join(run())
    assert post.deleted and qa.get(b["id"])["link"] is None and "QA-1: the card was not redrawn (RuntimeError)" in out
    assert len(ic.POSTS) == 18 and len(set(ic.POSTS)) == 18 and ic.DROP_TAGS == ("Bug",)


if __name__ == "__main__":
    import logging
    logging.disable(logging.CRITICAL)                          # the failures are made on purpose here
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
