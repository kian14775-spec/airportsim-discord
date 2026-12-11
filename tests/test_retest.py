"""Offline tests for the road from the developers to QA (asbot/retest.py + cogs/retest.py): Ready for update makes
one check, who may test, It works / Still broken and everything that follows (the dev item, its QA bugs, the session),
rounds, sessions that take fixes on their list, the board and the task card, the QA bug card's buttons.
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

from asbot import crew, db, devboard as dv, qa, qasessions as qs, retest  # noqa: E402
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
    for t in ("dev_items", "fix_checks", "qa_bugs", "qa_log", "qa_sessions", "crew", "kv", "hq_work"):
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
    assert retest.where(dv.get(i)) == "live in the game"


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


def test_pass_and_fail_and_rounds():
    fresh()
    i = bug()
    c = retest.record(i, A, True, "  closes   every time ", "Mobile")
    assert c["state"] == "pass" and c["note"] == "closes every time" and c["device"] == "Mobile"
    assert retest.tested(i) and "it works" in retest.line(i) and f"<@{A}>" in retest.line(i)
    assert retest.on_status(i) is None, "an edit after the test never asks for a second test"
    assert retest.ready_split() == (1, 0)
    dv.set_status(i, "doing", KIAN)
    retest.on_status(i)
    with mock.patch.object(db, "now", return_value=db.now() + 60):
        dv.set_status(i, "ready", KIAN)
        assert retest.on_status(i) == "new", "Ready again = tested again"
    assert retest.waiting_for(i)["round"] == 2 and not retest.tested(i)
    c = retest.record(i, B, False, "opens again after 2 seconds", "Xbox")
    assert c["state"] == "fail" and c["device"] == "", "an unknown device is left out"
    assert "Still broken" in retest.line(i) and retest.last_fail(i)["note"] == "opens again after 2 seconds"
    assert retest.counts() == {"wait": 0, "pass": 1, "fail": 1}
    j = bug(title="Tug won't move", ready=False)
    dv.set_status(j, "ready", KIAN)
    assert retest.record(j, A, True)["round"] == 1, "tested from a QA card before it had a check: it gets one"


def test_sessions_take_fixes_and_give_them_back():
    fresh()
    a, b, c = bug(priority=2), bug(title="Tug won't move"), bug(title="Lights stay on", priority=1)
    lines = retest.checklist()
    assert lines == [f"DEV-{c} Lights stay on", f"DEV-{a} Cargo door won't close", f"DEV-{b} Tug won't move"]
    assert retest.ids_in(lines + ["Free flying", "- dev 99 thing", f"DEV-{a} again"]) == [c, a, b, 99]
    assert retest.take([a, b, 99], 5) == [a, b] and retest.take([a], 6) == [], "another session has it"
    bd = retest.board()
    assert [p[1]["id"] for p in bd["wait"]] == [c] and [p[1]["id"] for p in bd["session"]] == [a, b]
    assert retest.checklist() == [f"DEV-{c} Lights stay on"], "only what no session has yet"
    assert retest.line(a) == "On the checklist of test session #5."
    retest.record(a, A, True, session_id=5)
    assert retest.mark_line(lines[1], 5) == f"~~DEV-{a} Cargo door won't close~~ **works**"
    assert retest.mark_line(lines[2], 5) == lines[2] and retest.mark_line("Free flying", 5) == "Free flying"
    assert retest.testers(5) == [A] and [(x["state"], i["id"]) for x, i in retest.of_session(5)] == [("pass", a),
                                                                                                    ("wait", b)]
    assert retest.release(5) == 1 and [p[1]["id"] for p in retest.board()["wait"]] == [c, b]


def test_next_fix_for_a_tester():
    fresh()
    a, b, c = bug(priority=3), bug(title="Tug won't move", priority=1), bug(title="Lights stay on", owner=DALZ)
    assert retest.next_for(A, 1)[1]["id"] == b, "the most urgent first"
    assert retest.next_for(A, 1, after=b)[1]["id"] == a and retest.next_for(A, 1, after=c)[1]["id"] == b
    assert [p[1]["id"] for p in retest.queue_for(DALZ, 99)] == [b, a], "never your own fix"
    retest.take([a], 9)
    assert [p[1]["id"] for p in retest.queue_for(A, 1)] == [b, c, a], "a session's list is a plan, not a lock"
    assert [p[1]["id"] for p in retest.queue_for(A, 1, 9)] == [a, b, c], "in that session: its own list first"
    assert retest.next_for(OUTSIDER, 0) is None
    for i in (a, b, c):
        retest.record(i, A, True)
    assert retest.next_for(A, 1) is None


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
    return NS(dd=dd, rt=rt, qc=qc, sess=sess, user=user, bot=bot)


def qa_bug(item_id, state="fixed", repro=()):
    r = qa.add("Cargo door won't close", "steps", reporter=SENIOR, source="tester")
    db.run("UPDATE qa_bugs SET state=?, dev_item=?, repro=?, thread_id=? WHERE id=?", state, item_id,
           str(list(repro)), 900 + r["id"], r["id"])
    return r["id"]


def test_it_works_reaches_the_dev_card_and_the_qa_bug():
    fresh()
    th = NS(send=mock.AsyncMock())
    k = cogs(th)
    i = bug()
    dv.set_thread(i, 4242)
    b1, b2 = qa_bug(i), qa_bug(i, "devs")
    with mock.patch.object(qmod.points, "award") as award:
        assert asyncio.run(k.rt.verdict(i, k.user(A), True, "closes every time", "Mobile")) is None
    assert retest.tested(i) and dv.get(i)["status"] == "ready", "it stays Ready until the update"
    assert qa.get(b1)["state"] == "verified" and qa.get(b1)["verified_by"] == A
    assert qa.get(b2)["state"] == "fixed", "a bug that joined later now waits for its own re-test"
    assert db.one("SELECT kind FROM hq_work WHERE ref='retest:1'")["kind"] == "qa"
    assert k.dd.refresh_item.await_count >= 1 and k.qc.refresh.await_count >= 1 and k.rt.mark.called
    text = th.send.call_args.args[0]
    assert "it works" in text and f"<@{A}>" in text and "on Mobile" in text and "closes every time" in text
    assert not k.user(KIAN).send.called and not award.called, "no DM for good news; nobody had reproduced it"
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
    item = dv.get(i)
    assert item["status"] == "doing" and "it opens again after 2 seconds" in item["reason"]
    assert qa.get(b1)["state"] == "devs" and retest.waiting_for(i) is None and retest.last_fail(i)["by_id"] == A
    assert "still broken" in th.send.call_args.args[0] and th.send.call_args.kwargs["files"] == files
    dm = k.user(KIAN).send.call_args.kwargs["embed"]
    assert "Still broken" in dm.title and "opens again" in dm.description and "Doing" in dm.description
    assert "Still broken" in retest.line(i) and "Still broken" in words(ddmod.item_view(item))
    # nobody owns it and it never had a post (an old report checked from the QA side): New, and it gets its post
    old, _ = dv.add("bug", "Seat clips into the floor", merge=False)
    dv.set_status(old["id"], "shipped", None)
    retest.open_check(old["id"], "the test build")
    k.dd.post_item.reset_mock()
    assert asyncio.run(k.rt.verdict(old["id"], k.user(A), False, "still clips on the ATR", "PC")) is None
    assert dv.get(old["id"])["status"] == "new" and k.dd.post_item.await_args.args == (old["id"],)
    assert [r["id"] for r in dv.queue()] == [i, old["id"]], "both are bugs to fix again"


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
    assert k.sess.refresh.await_args.args == (s,), "the session's card shows the result"
    assert "**works**" in smod.checklist_text(qs.get(s))
    d = qs.debrief(s)
    assert d["fixes"] == [(f"DEV-{a}", "Cargo door won't close", "pass", A), (f"DEV-{b}", "Tug won't move", "wait",
                                                                             None)]
    assert d["earned"] == [A], "on the roll call and tested a fix"
    text = smod.debrief_text(qs.get(s), d)
    assert "Fixes tested (1 of 2)" in text and "**works**" in text and "**not tested**" in text


def test_the_board_and_the_task_card():
    fresh()
    body = ("**What the player said**\n> The cargo door stays open\n**Player:** someone (`123`)\n"
            "**Code check (11 Dec):** still there\n**Where in the code:** Air.Doors")
    i = bug(body=body, test="1. Open the cargo door.\n2. Press Close.", device="Mobile")
    with mock.patch.object(rmod.cards, "art", return_value="board_qa_test"):
        v = rmod.board_view()
    assert ids(v) == ["asbot:rtb:next:0", "asbot:qss:plan", "asbot:help:testboard", "asbot:rtp"]
    assert f"**DEV-{i}** Cargo door won't close" in words(v) and "To test: 1" in words(v)
    opt = rmod.pick_options()[0]
    assert opt.value == str(i) and "Ground crew · Mobile · in the next update" in opt.description
    t = rmod.task_view(retest.waiting_for(i), dv.get(i))
    assert ids(t) == [f"asbot:rtk:{a}:{i}:0" for a in ("pass", "fail", "skip")]
    w = words(t)
    assert "The cargo door stays open" in w and "2. Press Close." in w and "Area: **Ground crew · Mobile**" in w
    assert "Code check" not in w and "Air.Doors" not in w and "someone" not in w, "testers never see the code notes"
    retest.record(i, A, True)
    with mock.patch.object(rmod.cards, "art", return_value="board_qa_test"):
        v = rmod.board_view()
    assert "asbot:rtp" not in ids(v) and "Nothing waits for a test" in words(v) and "1 passed" in words(v)


def inter(uid, k):
    return NS(user=k.user(uid), client=k.bot, guild_id=1,
              response=NS(send_message=mock.AsyncMock(), send_modal=mock.AsyncMock(), defer=mock.AsyncMock(),
                          edit_message=mock.AsyncMock()),
              followup=NS(send=mock.AsyncMock()), edit_original_response=mock.AsyncMock())


def test_buttons_and_the_result_form():
    fresh()
    k = cogs(NS(send=mock.AsyncMock()))
    a, b = bug(), bug(title="Tug won't move")
    it = inter(OUTSIDER, k)
    asyncio.run(rmod.TestButton(0).callback(it))
    assert "QA team" in it.response.send_message.call_args.args[0]
    it = inter(A, k)
    asyncio.run(rmod.TestButton(0).callback(it))
    assert f"asbot:rtk:pass:{a}:0" in ids(it.response.send_message.call_args.kwargs["view"])
    it = inter(A, k)
    asyncio.run(rmod.TaskButton("skip", a, 0).callback(it))
    assert f"asbot:rtk:pass:{b}:0" in ids(it.response.edit_message.call_args.kwargs["view"]), "Another one"
    it = inter(KIAN, k)
    asyncio.run(rmod.TaskButton("pass", a, 0).callback(it))
    assert "You fixed this one" in it.response.send_message.call_args.args[0] and not it.response.send_modal.called
    it = inter(A, k)
    asyncio.run(rmod.TaskButton("fail", a, 0).callback(it))
    m = it.response.send_modal.call_args.args[0]
    assert isinstance(m, rmod.ResultModal) and m.proof is not None and m.note.min_length == 10 and not m.passed
    m.note._value = "the door opens again"
    it = inter(A, k)
    asyncio.run(m.on_submit(it))
    assert dv.get(a)["status"] == "doing" and retest.last_fail(a)["note"] == "the door opens again"
    done = it.edit_original_response.call_args.kwargs["view"]
    assert "Saved: still broken" in words(done) and ids(done) == [f"asbot:rtk:skip:{a}:0"], "one more waits"
    ok = rmod.ResultModal(k.rt, dv.get(b), True)
    assert ok.proof is None and ok.note.required is False
    ok.note._value = ""
    it = inter(A, k)
    asyncio.run(ok.on_submit(it))
    done = it.edit_original_response.call_args.kwargs["view"]
    assert retest.tested(b) and "Saved: it works" in words(done) and ids(done) == [], "nothing else to test"
    it = inter(A, k)
    asyncio.run(rmod.TestButton(0).callback(it))
    assert "Nothing to test" in words(it.response.send_message.call_args.kwargs["view"])


def test_the_qa_bug_card_takes_the_same_road():
    fresh()
    k = cogs(NS(send=mock.AsyncMock()))
    i = bug(ready=False)
    dv.set_status(i, "ready", KIAN)                       # marked Ready before the test board existed
    b1 = qa_bug(i)
    it = inter(A, k)
    asyncio.run(qmod.QAButton("works", b1).callback(it))
    m = it.response.send_modal.call_args.args[0]
    assert isinstance(m, rmod.ResultModal) and m.passed and m.card is False
    m.note._value = ""
    it = inter(A, k)
    asyncio.run(m.on_submit(it))
    assert qa.get(b1)["state"] == "verified" and retest.tested(i) and retest.latest(i)["by_id"] == A
    assert it.followup.send.call_args.args[0] == "Thanks for re-testing!"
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
