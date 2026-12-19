"""Offline tests for the road from the developers to QA (asbot/retest.py + cogs/retest.py): Ready for update makes
one check, a tester takes up to 5 that belong together, hands in what they saw, and nothing counts until a Senior
signs. Then everything follows (the dev item, its QA bugs, the session). Also: sent back, rounds, sessions, the board.
Nothing connects to Discord: python tests/test_retest.py"""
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

from asbot import crew, db, devboard as dv, qa, qasessions as qs, retest, signoff  # noqa: E402
from asbot.cogs import devdesk as ddmod, qa as qmod, qasessions as smod, retest as rmod  # noqa: E402

KIAN, DALZ = 1324764902451314698, 1085493941853503539
SENIOR, A, B, OUTSIDER = 21, 22, 23, 999
DAY = 86400


def fresh():
    dv.tables()
    qa.tables()
    qs.tables()
    crew.tables()
    retest.tables()
    signoff.tables()
    for t in ("dev_items", "fix_checks", "qa_bugs", "qa_log", "qa_sessions", "crew", "kv", "hq_work", "signoffs"):
        db.run(f"DELETE FROM {t}")
    db.run("DELETE FROM sqlite_sequence WHERE name IN ('dev_items', 'fix_checks', 'qa_bugs', 'qa_sessions')")
    for uid, rank in ((SENIOR, "senior"), (A, "junior"), (B, "trainee")):
        crew.save(crew.Seat(uid, "qa", rank, 0, None, 0, 0, "active"))


def bug(title="Cargo door won't close", body="", kind="bug", owner=KIAN, ready=True, **kw):
    r, _ = dv.add(kind, title, body, merge=False, **kw)
    if owner:
        dv.take(r["id"], owner)
    if ready:
        dv.set_status(r["id"], "ready", owner or KIAN)
        retest.on_status(r["id"])
    return r["id"]


def ids(view) -> list:
    return [getattr(c, "custom_id", None) for c in view.walk_children()
            if isinstance(c, (discord.ui.Button, discord.ui.Select, discord.ui.DynamicItem))]


def words(view) -> str:
    return "\n".join(getattr(c, "content", "") or "" for c in view.walk_children())


def tested(i, uid, passed, note="", device="", session_id=None, signer=SENIOR):
    """Tested by one person, signed by another."""
    c = retest.record(i, uid, passed, note, device, session_id)
    return retest.finish(c["id"], signer)


# ---------- the rules ----------
def test_ready_makes_one_check_and_back_drops_it():
    fresh()
    i = bug(ready=False)
    assert retest.on_status(i) is None and retest.waiting_for(i) is None, "New: nothing to test"
    dv.set_status(i, "ready", KIAN)
    assert retest.on_status(i) == "new" and retest.on_status(i) is None, "one check, however often it is called"
    assert [p[1]["id"] for p in retest.board()["wait"]] == [i] and retest.line(i) == "Waiting for a QA test."
    dv.set_status(i, "doing", KIAN)
    assert retest.on_status(i) == "dropped" and retest.waiting_for(i) is None and retest.line(i) == ""
    dv.set_status(i, "ready", KIAN)
    assert retest.on_status(i) == "new" and retest.waiting_for(i)["round"] == 1, "a dropped check is no round"
    dv.set_status(i, "wontfix", KIAN, "no")
    assert retest.on_status(i) == "dropped"
    dv.set_status(i, "ready", KIAN)
    retest.on_status(i)
    dv.set_status(i, "shipped", None)
    assert retest.on_status(i) is None and retest.waiting_for(i), "shipped: it is tested in the live game"
    assert retest.where(dv.get(i)) == "live game"


def test_only_bugs_and_ideas_are_tested():
    fresh()
    assert retest.waiting_for(bug(kind="idea", title="A red trolley"))
    for kind in ("question", "purchase", "exploit", "note"):
        assert retest.waiting_for(bug(kind=kind, title=f"A {kind} about the tug")) is None, kind


def test_who_may_test():
    fresh()
    i = bug(owner=KIAN)
    item = dv.get(i)
    assert retest.block(item, OUTSIDER, 0) == "QA testers test fixes."
    assert retest.block(item, KIAN, 99) == "You fixed this one, so someone else tests it."
    assert retest.block(item, DALZ, 99) is None and retest.block(item, A, 1) is None
    j = bug(title="Tug won't move", owner=None)
    assert retest.fixed_by(dv.get(j)) == KIAN, "nobody owns it: whoever pressed Ready fixed it"
    assert retest.block(dv.get(j), KIAN, 99) and retest.block(dv.get(j), DALZ, 99) is None
    k = bug(title="Lights stay on", ready=False)
    assert retest.block(dv.get(k), A, 1) == "This fix isn't waiting for a test (any more)."
    dv.set_status(k, "ready", KIAN)                     # Ready from before the test board: no check yet
    assert retest.block(dv.get(k), A, 1) and retest.block(dv.get(k), A, 1, strict=False) is None
    assert retest.block(None, A, 1)


def test_two_names_on_every_fix():
    fresh()
    i = bug()
    c = retest.record(i, A, True, "  closes   every time ", "Mobile")
    assert c["state"] == "tested" and c["result"] == "pass" and c["note"] == "closes every time" and c["device"] == "Mobile"
    assert not retest.tested(i) and "Waiting for a Senior's signature" in retest.line(i), "one name is not enough"
    assert retest.waiting_for(i) is None and "Somebody tested this one already" in retest.block(dv.get(i), B, 1)
    assert retest.on_status(i) is None and retest.ready_split() == (0, 0) and retest.to_sign() == 1
    c = retest.finish(c["id"], SENIOR)
    assert c["state"] == "pass" and retest.tested(i) and f"Signed by <@{SENIOR}>" in retest.line(i)
    assert "it works" in retest.line(i) and f"<@{A}>" in retest.line(i)
    assert retest.on_status(i) is None, "an edit after the test never asks for a second test"
    assert retest.ready_split() == (1, 0)
    dv.set_status(i, "doing", KIAN)
    retest.on_status(i)
    with mock.patch.object(db, "now", return_value=db.now() + 60):
        dv.set_status(i, "ready", KIAN)
        assert retest.on_status(i) == "new", "Ready again = tested again"
    assert retest.waiting_for(i)["round"] == 2 and not retest.tested(i)
    c = tested(i, B, False, "opens again after 2 seconds", "Xbox")
    assert c["state"] == "fail" and c["device"] == "", "an unknown device is left out"
    assert "Still broken" in retest.line(i) and retest.last_fail(i)["note"] == "opens again after 2 seconds"
    assert retest.counts() == {"wait": 0, "tested": 0, "pass": 1, "fail": 1}
    j = bug(title="Tug won't move", ready=False)
    dv.set_status(j, "ready", KIAN)
    assert retest.record(j, A, True)["round"] == 1, "tested from a QA card before it had a check: it gets one"
    retest.on_status(j)
    dv.set_status(j, "doing", KIAN)
    assert retest.on_status(j) == "dropped" and retest.to_sign() == 0, "back with the devs: nothing left to sign"


def test_sessions_take_fixes_and_give_them_back():
    fresh()
    a, b, c = bug(priority=2), bug(title="Tug won't move"), bug(title="Lights stay on", priority=1)
    lines = retest.checklist()
    assert lines == [f"DEV-{c} Lights stay on", f"DEV-{a} Cargo door won't close", f"DEV-{b} Tug won't move"]
    assert retest.ids_in(lines + ["Free flying", "- dev 99 thing", f"DEV-{a} again"]) == [c, a, b, 99]
    assert retest.take([a, b, 99], 5) == [a, b] and retest.take([a], 6) == [], "another session has it"
    bd = retest.board()
    assert [p[1]["id"] for p in bd["wait"]] == [c, a, b] and [p[1]["id"] for p in bd["session"]] == [a, b]
    assert [p[1]["id"] for p in retest.take_pack(B, 1, session_id=5)] == [a, b], "in that session: its own list first"
    retest.let_go(B)
    assert retest.checklist() == [f"DEV-{c} Lights stay on"], "only what no session has yet"
    assert retest.line(a) == "On the checklist of test session #5."
    tested(a, A, True, session_id=5)
    assert retest.mark_line(lines[1], 5) == f"~~DEV-{a} Cargo door won't close~~ **works**"
    assert retest.mark_line(lines[2], 5) == lines[2] and retest.mark_line("Free flying", 5) == "Free flying"
    assert retest.testers(5) == [A] and [(x["state"], i["id"]) for x, i in retest.of_session(5)] == [("pass", a),
                                                                                                    ("wait", b)]
    assert retest.release(5) == 1 and [p[1]["id"] for p in retest.board()["wait"]] == [c, b]


def test_a_pack_is_up_to_five_that_belong_together():
    fresh()
    a, b, c = bug(priority=3), bug(title="Tug won't move", priority=1), bug(title="Lights stay on", owner=DALZ)
    for i, area in ((a, "Ground crew"), (b, "Ground crew"), (c, "Airport")):
        dv.set_area(i, area, KIAN)
    got = [p[1]["id"] for p in retest.take_pack(A, 1)]
    assert sorted(got) == [a, b], "the worst one decides, the rest is about the same part of the game"
    assert [p[1]["id"] for p in retest.take_pack(A, 1)] == got, "what they hold comes first"
    assert [p[1]["id"] for p in retest.take_pack(B, 1)] == [c], "nobody gets a fix somebody else holds"
    assert retest.take_pack(DALZ, 99) == [] and len(retest.board()["now"]) == 3
    pack = retest.held(A)[0][0]["pack"]
    assert not retest.pack_counts(A, pack)
    retest.record(a, A, True, "fine twice")
    assert retest.pack_counts(A, pack) and len(retest.pack_of(A, pack)) == 2, "one result: a finished task"
    retest.cant(b, A)
    assert retest.pack_counts(A, pack) and retest.held(A) == [], "could not test the last one: the pack is over"
    assert retest.take_pack(A, 1) == [], "and that one is not shown to them again"
    retest.let_go(B)
    assert sorted(p[1]["id"] for p in retest.free_for(B, 1)) == [b, c]
    assert [p[1]["id"] for p in retest.take_pack(B, 1, only=c)] == [c], "one certain fix from the menu"
    with mock.patch.object(db, "now", return_value=db.now() + 49 * 3600):
        retest.waiting()
        assert retest.held(B) == [], "two days without a result: back on the board"
    dv.set_priority(b, 3, KIAN)
    for n in range(7):
        i = bug(title=f"Seat number {n} clips")
        dv.set_area(i, "Aircraft", KIAN)
        dv.set_priority(i, 1, KIAN)
    dv.set_status(i, "shipped", None)
    assert len(retest.take_pack(B, 1)) == 5, "never more than 5"
    retest.let_go(B)
    assert i not in [p[1]["id"] for p in retest.take_pack(B, 1)], "live and test game are never in one pack"


def test_only_couldnt_test_is_no_task():
    fresh()
    bug()
    c, item = retest.take_pack(A, 1)[0]
    retest.cant(item["id"], A)
    assert not retest.pack_counts(A, c["pack"]), "nothing was tested, so nothing counts"


def test_sweep_and_old_reports():
    fresh()
    a, b, c = bug(), bug(title="Tug won't move"), bug(title="Lights stay on")
    for i in (a, b):
        dv.set_status(i, "shipped", None)
    db.run("UPDATE dev_items SET shipped_at=? WHERE id IN (?, ?)", db.now() - 15 * DAY, a, b)
    db.run("UPDATE fix_checks SET place='the test build' WHERE item_id=?", b)
    db.run("UPDATE dev_items SET status='new' WHERE id=?", c)            # moved without telling the test board
    assert sorted(retest.sweep()) == [a, c], "live for 14 days and never tested; no longer fixed"
    assert retest.waiting_for(b) and retest.where(dv.get(b), retest.waiting_for(b)) == "the test build"
    assert retest.sweep() == []
    old, _ = dv.add("bug", "Seat clips into the floor", merge=False)     # an old report that looks fixed
    dv.set_status(old["id"], "shipped", None)
    chk = retest.open_check(old["id"], "the test build")
    assert retest.open_check(old["id"])["id"] == chk["id"] and retest.block(dv.get(old["id"]), A, 1) is None


# ---------- the cog ----------
def cogs(thread=None):
    """A Dev Desk, a QA desk and the test board that only talk to each other."""
    with mock.patch.object(ddmod.DevDesk, "__init__", lambda self, bot: None):
        dd = ddmod.DevDesk(None)
    with mock.patch.object(rmod.Retest, "__init__", lambda self, bot: None):
        rt = rmod.Retest(None)
    with mock.patch.object(qmod.QA, "__init__", lambda self, bot: None):
        qc = qmod.QA(None)
    sess = NS(refresh=mock.AsyncMock())
    users = {}

    def user(uid):
        return users.setdefault(uid, NS(id=uid, display_name=f"user{uid}", send=mock.AsyncMock()))

    table = {"DevDesk": dd, "QA": qc, "Retest": rt, "QASessions": sess}
    bot = NS(get_cog=table.get, get_user=user, get_channel=lambda i: thread, get_guild=lambda i: None)
    for c in (dd, rt, qc):
        c.bot, c.dirty = bot, False
        c.hq = lambda: None
    dd.refresh_item, dd.post_item, dd.mark = mock.AsyncMock(), mock.AsyncMock(), mock.Mock()
    qc.refresh, rt.mark = mock.AsyncMock(), mock.Mock()
    return NS(dd=dd, rt=rt, qc=qc, sess=sess, user=user, bot=bot, table=table)


def qa_bug(item_id, state="fixed", repro=()):
    r = qa.add("Cargo door won't close", "steps", reporter=SENIOR, source="tester")
    db.run("UPDATE qa_bugs SET state=?, dev_item=?, repro=?, thread_id=? WHERE id=?", state, item_id,
           str(list(repro)), 900 + r["id"], r["id"])
    return r["id"]


def sign(k, uid=SENIOR, n=1):
    """The Senior signs what waits (the way cogs/signoff.py does it)."""
    rows = signoff.queue(uid)
    assert len(rows) == n, [r["title"] for r in rows]
    for r in rows:
        assert signoff.sign(r["id"], uid) is None
        asyncio.run(k.rt.signed_fix(signoff.get(r["id"]), uid))


def test_it_works_reaches_the_dev_card_and_the_qa_bug():
    fresh()
    th = NS(send=mock.AsyncMock())
    k = cogs(th)
    i = bug()
    dv.set_thread(i, 4242)
    b1, b2 = qa_bug(i), qa_bug(i, "devs")
    assert asyncio.run(k.rt.verdict(i, k.user(A), True, "closes every time", "Mobile")) is None
    assert qa.get(b1)["state"] == "fixed" and not retest.tested(i) and not th.send.called, "nothing moves without a Senior"
    assert len(crew.active_days(A, crew.this_week())) == 1, "the day counts when it is handed in"
    assert signoff.queue(A) == [] and signoff.queue(B) == []
    row = signoff.queue(SENIOR)[0]
    assert "It works" in row["body"] and "Mobile" in row["body"] and "closes every time" in row["body"]
    sign(k)
    assert retest.tested(i) and dv.get(i)["status"] == "ready", "it stays Ready until the update"
    assert qa.get(b1)["state"] == "verified" and qa.get(b1)["verified_by"] == A
    assert qa.get(b2)["state"] == "fixed", "a bug that joined later now waits for its own re-test"
    assert k.dd.refresh_item.await_count >= 1 and k.qc.refresh.await_count >= 1 and k.rt.mark.called
    text = th.send.call_args.args[0]
    assert "**It works.**" in text and f"<@{A}>" in text and "on Mobile" in text and f"Signed by <@{SENIOR}>" in text
    assert not k.user(KIAN).send.called, "no DM for good news"
    forum = NS(available_tags=[NS(name=n, id=n) for n in ("Bug", "Ready", "Ground crew", "Tested", "P1", "Mobile")])
    assert [t.name for t in k.dd.tags_for(forum, dv.get(i))] == ["Bug", "Ready", "Ground crew", "Tested"]
    assert asyncio.run(k.rt.verdict(i, k.user(B), True)) == "This fix isn't waiting for a test (any more)."


def test_still_broken_goes_back_with_the_testers_words():
    fresh()
    th = NS(send=mock.AsyncMock())
    k = cogs(th)
    i = bug(owner=KIAN)
    dv.set_thread(i, 4242)
    b1 = qa_bug(i)
    files = [object()]
    assert asyncio.run(k.rt.verdict(i, k.user(A), False, "it opens again after 2 seconds", "PC", files)) is None
    assert th.send.call_args.kwargs["files"] == files, "the clip is in the dev post at once"
    assert dv.get(i)["status"] == "ready"
    sign(k)
    item = dv.get(i)
    assert item["status"] == "doing" and "it opens again after 2 seconds" in item["reason"]
    assert qa.get(b1)["state"] == "devs" and retest.waiting_for(i) is None and retest.last_fail(i)["by_id"] == A
    assert "Still broken" in th.send.call_args.args[0] and "Back in **Doing**" in th.send.call_args.args[0]
    dm = words(k.user(KIAN).send.call_args.kwargs["view"])
    assert "Still broken" in dm and "opens again" in dm
    assert "Still broken" in retest.line(i) and "Still broken" in words(ddmod.item_view(item))
    # nobody owns it and it never had a post (an old report checked from the QA side): New, and it gets its post
    old, _ = dv.add("bug", "Seat clips into the floor", merge=False)
    dv.set_status(old["id"], "shipped", None)
    retest.open_check(old["id"], "the test build")
    k.dd.post_item.reset_mock()
    assert asyncio.run(k.rt.verdict(old["id"], k.user(A), False, "still clips on the ATR", "PC")) is None
    sign(k)
    assert dv.get(old["id"])["status"] == "new" and k.dd.post_item.await_args.args == (old["id"],)
    assert [r["id"] for r in dv.queue()] == [i, old["id"]], "both are bugs to fix again"


def test_a_senior_sends_a_test_back():
    fresh()
    k = cogs(NS(send=mock.AsyncMock()))
    i = bug()
    retest.take_pack(A, 1)
    asyncio.run(k.rt.verdict(i, k.user(A), True, "works fine for me", "PC"))
    assert crew.finished(A) == 1
    r = signoff.queue(SENIOR)[0]
    assert signoff.send_back(r["id"], SENIOR, "Which gate? Try it twice.") is None
    asyncio.run(k.rt.back_fix(signoff.get(r["id"]), SENIOR, "Which gate? Try it twice."))
    assert [p[1]["id"] for p in retest.held(A)] == [i] and retest.take_pack(B, 1) == [], "the same tester does it again"
    card = words(rmod.pack_view(A, retest.held(A)))
    assert "Sent back: Which gate? Try it twice." in card
    asyncio.run(k.rt.verdict(i, k.user(A), True, "gate 4, twice, works", "PC"))
    r = signoff.queue(SENIOR)[0]
    assert signoff.send_back(r["id"], SENIOR, "empty", void=True) is None
    asyncio.run(k.rt.back_fix(signoff.get(r["id"]), SENIOR, "empty"))
    assert crew.active_days(A, crew.this_week()) == [] and crew.finished(A) == 0, "empty or fake: the day is gone"
    assert retest.held(A) == [] and [p[1]["id"] for p in retest.take_pack(B, 1)] == [i], "somebody else tests it"
    assert retest.free_for(A, 1) == []


def test_a_wrong_signature_is_noticed():
    fresh()
    k = cogs(NS(send=mock.AsyncMock()))
    i = bug()
    asyncio.run(k.rt.verdict(i, k.user(A), True, "works fine for me", "PC"))
    sign(k)
    first = signoff.last("fix", "check:1")
    with mock.patch.object(db, "now", return_value=db.now() + 3600):
        dv.set_status(i, "doing", KIAN)
        dv.set_status(i, "ready", KIAN)
        retest.on_status(i)
        asyncio.run(k.rt.verdict(i, k.user(B), False, "it still opens again", "PC"))
        sign(k)
    assert signoff.get(first["id"])["wrong"] == 1, "signed as working, and it came back broken"


def test_a_session_sees_its_results():
    fresh()
    k = cogs(NS(send=mock.AsyncMock()))
    a, b = bug(), bug(title="Tug won't move")
    with mock.patch.object(db, "now", return_value=db.now() - 2 * DAY):
        s = qs.create("Fixes · build 12", retest.checklist(), db.now() + 3 * DAY, 8, SENIOR)["id"]
    assert retest.take(retest.ids_in(qs.jl(qs.get(s)["checklist"])), s) == [a, b]
    assert f"- DEV-{a} Cargo door won't close" in smod.checklist_text(qs.get(s))
    assert "asbot:rtb:next:%d" % s in ids(smod.roll_view(qs.get(s)))
    qs.due(qs.get(s)["start"] + 1)
    assert qs.here(s, A) is None
    asyncio.run(k.rt.verdict(a, k.user(A), True, session_id=s))
    sign(k)
    assert k.sess.refresh.await_args.args == (s,), "the session's card shows the result"
    assert "**works**" in smod.checklist_text(qs.get(s))
    d = qs.debrief(s)
    assert d["fixes"] == [(f"DEV-{a}", "Cargo door won't close", "pass", A), (f"DEV-{b}", "Tug won't move", "wait",
                                                                             None)]
    assert d["earned"] == [A], "on the roll call and tested a fix"
    text = words(smod.debrief_view(qs.get(s), d))
    assert "Cargo door won't close" in text and "Tug won't move" in text


def test_the_board_and_the_pack_card():
    fresh()
    body = ("**What the player said**\n> The cargo door stays open\n**Player:** someone (`123`)\n"
            "**Code check (11 Dec):** still there\n**Where in the code:** Air.Doors")
    i = bug(body=body, test="1. Open the cargo door.\n2. Press Close.", device="Mobile")
    with mock.patch.object(rmod.cards, "art", return_value="board_qa_test"):
        v = rmod.board_view()
    assert ids(v) == ["asbot:rtb:next:0"], "one button, nothing else to understand"
    assert "**1** fix waits for a test" in words(v)
    t = rmod.pack_view(A, retest.take_pack(A, 1))
    assert ids(t) == [f"asbot:rtk:do:{i}:0", "asbot:rtk:stop:0:0"]
    w = words(t)
    assert "The cargo door stays open" in w and "2. Press Close." in w and "test game" in w
    assert "Code check" not in w and "Air.Doors" not in w and "someone" not in w, "testers never see the code notes"
    tested(i, A, True)
    with mock.patch.object(rmod.cards, "art", return_value="board_qa_test"):
        v = rmod.board_view()
    assert "Nothing waits for a test" in words(v)


def inter(uid, k, private=False):
    """A press. private=True: pressed on a private card, so that card changes in place."""
    done = {"v": False}

    async def defer(**kw):
        done["v"] = True
    return NS(user=k.user(uid), client=k.bot, guild_id=1,
              message=NS(flags=NS(components_v2=True, ephemeral=True)) if private else None,
              response=NS(send_message=mock.AsyncMock(), send_modal=mock.AsyncMock(), defer=defer,
                          edit_message=mock.AsyncMock(), is_done=lambda: done["v"]),
              followup=NS(send=mock.AsyncMock()), edit_original_response=mock.AsyncMock())


def fill(m, what, note, device="PC"):
    if m.pick is not None:
        m.pick._value = what
    m.note._value = note
    m.device._values = [device]
    return m


def test_one_card_from_start_to_hand_in():
    fresh()
    k = cogs(NS(send=mock.AsyncMock()))
    a, b = bug(), bug(title="Cargo door flickers")
    for i in (a, b):
        dv.set_area(i, "Ground crew", KIAN)
    it = inter(OUTSIDER, k)
    asyncio.run(rmod.TestButton(0).callback(it))
    assert "Quality Assurance" in it.response.send_message.call_args.args[0]
    it = inter(A, k)
    asyncio.run(rmod.TestButton(0).callback(it))
    v = it.response.send_message.call_args.kwargs["view"]
    assert ids(v) == [f"asbot:rtk:do:{a}:0", f"asbot:rtk:do:{b}:0", "asbot:rtk:stop:0:0"] and "these 2 fixes" in words(v)
    it = inter(KIAN, k, private=True)
    asyncio.run(rmod.TaskButton("do", a, 0).callback(it))
    assert not it.response.send_modal.called, "never your own fix"
    it = inter(A, k, private=True)
    asyncio.run(rmod.TaskButton("do", a, 0).callback(it))
    m = it.response.send_modal.call_args.args[0]
    assert isinstance(m, rmod.ResultModal) and m.note.min_length == 10
    assert [o.value for o in m.pick.options] == ["pass", "fail", "cant"]
    it = inter(A, k, private=True)
    asyncio.run(fill(m, "fail", "the door opens again").on_submit(it))
    v = it.edit_original_response.call_args.kwargs["view"]
    assert "Saved. A Senior signs it." in words(v) and ids(v) == [f"asbot:rtk:do:{b}:0", "asbot:rtk:stop:0:0"]
    assert "Handed in: still broken" in words(v) and retest.to_sign() == 1
    assert len(crew.active_days(A, crew.this_week())) == 1 and crew.finished(A) == 1, "one tested fix: the day counts"
    desk = NS(open=mock.AsyncMock())
    k.table["Desk"] = desk
    it = inter(A, k, private=True)
    asyncio.run(fill(rmod.ResultModal(k.rt, dv.get(b), None, uid=A), "pass", "closes every time").on_submit(it))
    assert desk.open.await_args.args[1].startswith("Handed in."), "the pack is done: back to My Desk"
    assert len(crew.active_days(A, crew.this_week())) == 1 and crew.finished(A) == 1, "the whole pack is still one task"
    it = inter(B, k, private=True)
    asyncio.run(rmod.TestButton(0).callback(it))
    assert desk.open.await_args.args[1] == retest.why_nothing(B, crew.LEVEL["junior"])
    c = bug(title="Lights stay on")
    it = inter(B, k, private=True)
    asyncio.run(rmod.TestButton(0).callback(it))
    asyncio.run(fill(rmod.ResultModal(k.rt, dv.get(c), None, uid=B), "cant", "I have no phone").on_submit(inter(B, k, True)))
    assert retest.free_for(B, 1) == [] and crew.finished(B) == 0 and [p[1]["id"] for p in retest.free_for(A, 1)] == [c]
    retest.take_pack(A, 1)
    asyncio.run(rmod.TaskButton("stop", 0, 0).callback(inter(A, k, True)))
    assert retest.held(A) == [] and desk.open.await_args.args[1] == "The rest is back on the board."


def test_the_qa_bug_card_takes_the_same_road():
    fresh()
    k = cogs(NS(send=mock.AsyncMock()))
    i = bug(ready=False)
    dv.set_status(i, "ready", KIAN)                       # marked Ready before the test board existed
    b1 = qa_bug(i)
    it = inter(A, k)
    asyncio.run(qmod.QAButton("works", b1).callback(it))
    m = it.response.send_modal.call_args.args[0]
    assert isinstance(m, rmod.ResultModal) and m.passed and m.card is False and m.pick is None
    it = inter(A, k)
    asyncio.run(fill(m, None, "closes every time").on_submit(it))
    assert it.followup.send.call_args.args[0] == "Saved. A Senior signs it now." and qa.get(b1)["state"] == "fixed"
    sign(k)
    assert qa.get(b1)["state"] == "verified" and retest.tested(i) and retest.latest(i)["by_id"] == A
    # the developer who fixed it can't, and without the test board the old road still works
    j = bug(title="Tug won't move")
    b2 = qa_bug(j)
    it = inter(KIAN, k)
    asyncio.run(qmod.QAButton("works", b2).callback(it))
    assert "other than the dev" in it.response.send_message.call_args.args[0]
    k.bot.get_cog = lambda n: {"QA": k.qc, "DevDesk": k.dd}.get(n)
    it = inter(A, k)
    asyncio.run(qmod.QAButton("broken", b2).callback(it))
    assert qa.get(b2)["state"] == "devs" and dv.get(j)["status"] == "doing"


def test_cog_is_registered_and_guarded():
    src = (ROOT / "bot.py").read_text(encoding="utf-8")
    assert '"asbot.cogs.retest"' in src and src.index("asbot.cogs.qasessions") < src.index("asbot.cogs.retest")
    assert "@guarded" in (ROOT / "asbot/cogs/retest.py").read_text(encoding="utf-8")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
