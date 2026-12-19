"""Offline tests for "two names" (asbot/signoff.py + cogs/signoff.py): who signs, never your own work, what happens when
nobody is there, 24 and 72 hours, sent back twice, Someone else, wrong signatures, and the private card.
Nothing connects to Discord: python tests/test_signoff.py"""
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

from asbot import crew, db, signoff as so  # noqa: E402
from asbot.cogs import signoff as smod  # noqa: E402

KIAN, DALZ = 1324764902451314698, 1085493941853503539
HEAD_QA, HEAD_SUP, SENIOR, TESTER, TRAINEE, AGENT = 11, 12, 21, 22, 23, 31
H = 3600


def fresh(*skip):
    so.tables()
    for t in ("crew", "signoffs", "kv", "hq_work", "hq_leave", "hq_shifts"):
        db.run(f"DELETE FROM {t}")
    for uid, team, rank in ((HEAD_QA, "qa", "head"), (HEAD_SUP, "support", "head"), (SENIOR, "qa", "senior"),
                            (TESTER, "qa", "junior"), (TRAINEE, "qa", "trainee"), (AGENT, "support", "junior")):
        if uid not in skip:
            crew.save(crew.Seat(uid, team, rank, 0, None, 0, db.now() - 90 * 86400, "active"))


def away(uid):
    d = crew._day(db.now())
    db.run("INSERT INTO hq_leave(user_id, start, end_day, category, status, created) VALUES(?,?,?,'other','approved',?)",
           uid, d, d, db.now())


def fix(maker=TESTER, ref="check:1", **kw):
    return so.add("fix", ref, maker, "Cargo door won't close", "**It works** (PC)\n> closed it 3 times", team="qa", **kw)


def who(sid):
    return so.asked(so.get(sid))


def ids(view) -> list:
    return [getattr(c, "custom_id", None) for c in view.walk_children()
            if isinstance(c, (discord.ui.Button, discord.ui.Select, discord.ui.DynamicItem))]


def words(view) -> str:
    return "\n".join(getattr(c, "content", "") or "" for c in view.walk_children())


# ---------- who signs ----------
def test_a_senior_signs_and_never_their_own_work():
    fresh()
    sid = fix()
    assert who(sid) == ("senior", [SENIOR])
    assert so.block(so.get(sid), TESTER) == "You made this one, so someone else signs it."
    assert so.block(so.get(sid), TRAINEE) == "A Senior signs this one."
    assert so.block(so.get(sid), AGENT) == "This one belongs to another department."
    assert so.block(so.get(sid), 999) == "Signing is for Seniors and Heads."
    assert so.block(so.get(sid), HEAD_QA) is None and so.block(so.get(sid), KIAN) is None, "higher is fine too"
    assert so.sign(sid, TESTER) and so.get(sid)["state"] == "waits"
    assert so.sign(sid, SENIOR) is None and so.get(sid)["signer"] == SENIOR and so.names("fix", "check:1") == (TESTER, SENIOR)
    assert so.sign(sid, HEAD_QA) == "This one is already decided."
    assert len(crew.active_days(SENIOR, crew.this_week())) == 1, "signing is work"
    assert crew.finished(SENIOR) == 0, "but no finished task of their own"
    own = fix(SENIOR, "check:2")
    assert who(own) == ("head", [HEAD_QA]), "the only Senior made it: straight to the Head"


def test_nobody_there_is_skipped_at_once():
    fresh()
    sid = fix()
    away(SENIOR)
    assert who(sid) == ("head", [HEAD_QA])
    away(HEAD_QA)
    assert who(sid) == ("head", [HEAD_SUP]), "own Head is away: another Head"
    away(HEAD_SUP)
    assert who(sid) == ("boss", [KIAN, DALZ])
    fresh(HEAD_QA, SENIOR)
    sid = fix()
    assert who(sid) == ("boss", [KIAN, DALZ]), "nobody runs that department yet: not the Head of another one"
    fresh(HEAD_QA, HEAD_SUP, SENIOR)
    sid = fix()
    assert who(sid) == ("boss", [KIAN, DALZ]), "no Senior and no Head yet: Kian and Dalz, the first one signs"
    assert so.sign(sid, DALZ) is None and so.queue(KIAN) == []
    assert who(fix(KIAN, "check:9")) == ("boss", [DALZ]), "Kian's own: only Dalz"


def test_the_clock_asks_more_people_and_never_signs():
    fresh()
    t0 = db.now()
    sid = fix(at=t0)
    so.told(SENIOR, [so.get(sid)], t0)
    assert so.step_up(t0 + 23 * H) == []
    assert [r["id"] for r in so.step_up(t0 + 25 * H)] == [sid] and who(sid) == ("senior", [SENIOR, HEAD_QA])
    assert list(so.to_tell(t0 + 25 * H)) == [HEAD_QA], "the Senior knows already"
    assert so.step_up(t0 + 26 * H) == [], "one step, once"
    assert so.block(so.get(sid), SENIOR) is None, "a Senior who was away for a day can still sign it"
    assert so.block(so.get(sid), TRAINEE) == "A Senior signs this one."
    assert [r["id"] for r in so.step_up(t0 + 73 * H)] == [sid] and who(sid) == ("senior", [SENIOR, HEAD_QA, KIAN, DALZ])
    assert so.step_up(t0 + 500 * H) == [] and so.get(sid)["state"] == "waits", "nothing ever passes by itself"


def test_one_reminder_for_everything_not_one_per_thing():
    fresh()
    t0 = db.now()
    for n in range(4):
        fix(ref=f"check:{n}", at=t0)
    got = so.to_tell(t0)
    assert list(got) == [SENIOR] and len(got[SENIOR]) == 4
    so.told(SENIOR, got[SENIOR], t0)
    assert so.to_tell(t0 + 5) == {}
    fix(ref="check:9", at=t0 + 60)
    assert so.to_tell(t0 + 2 * H) == {}, "new work, but they were reminded today"
    assert list(so.to_tell(t0 + 13 * H)) == [SENIOR]
    so.add("timeout", "case:1", AGENT, "noob123, 1 day", team="support", at=t0)
    assert list(so.to_tell(t0 + 5)) == [HEAD_SUP], "no Senior in Support: the Head"
    so.told(HEAD_SUP, so.to_tell(t0 + 5)[HEAD_SUP], t0 + 5)
    so.add("ban", "case:2", AGENT, "noob9, cheats", team="support", at=t0 + 60)
    assert so.to_tell(t0 + 120) == {} and list(so.to_tell(t0 + 2 * H)) == [HEAD_SUP], "a player waits: after an hour"


def test_sent_back_twice_means_someone_else_decides():
    fresh()
    for n in range(2):
        sid = fix()
        assert so.send_back(sid, SENIOR, "which device?") is None
        assert [r["id"] for r in so.came_back(TESTER)] == [sid]
    sid = fix()
    assert who(sid) == ("head", [HEAD_QA]) and so.block(so.get(sid), SENIOR) == "Someone else decides this one."
    assert so.came_back(TESTER) == [], "handed in again: nothing to redo"


def test_someone_else_for_a_friend():
    fresh()
    sid = so.add("warning", "warn:5", HEAD_QA, "Late answers", about=TESTER, team="qa")
    assert who(sid) == ("head", [HEAD_SUP]), "a warning needs another Head"
    assert so.block(so.get(sid), TESTER) == "This one is about you, so someone else signs it."
    assert so.pass_on(sid, HEAD_SUP) is None and who(sid) == ("boss", [KIAN, DALZ])
    assert so.pass_on(sid, KIAN) is None and who(sid) == ("boss", [DALZ])
    assert so.pass_on(sid, DALZ) == "You are the last one who can decide this."


def test_empty_work_takes_the_day_away():
    fresh()
    crew.work(TESTER, "round", "task:7")
    sid = so.add("task", "task:7", TRAINEE, "Full test round", buddy=TESTER, extra={"work": ["task:7"]})
    assert who(sid) == ("buddy", [TESTER])
    assert so.send_back(sid, TESTER, "add the airport") is None
    assert len(crew.active_days(TESTER, crew.this_week())) == 1 and crew.finished(TESTER) == 0, "the day stays"
    crew.work(TESTER, "round", "task:7")
    assert crew.finished(TESTER) == 1, "handed in again: it counts again"
    sid = so.add("task", "task:7", TRAINEE, "Full test round", buddy=TESTER, extra={"work": ["task:7"]})
    so.send_back(sid, TESTER, "nothing in it", void=True)
    assert db.one("SELECT COUNT(*) n FROM hq_work WHERE ref='task:7'")["n"] == 0


def test_too_many_wrong_signatures_and_the_pen_rests():
    fresh()
    t = db.now()
    for n in range(20):
        so.sign(fix(ref=f"check:{n}"), SENIOR)
    assert so.mark_wrong("fix", "check:1") is None and so.mark_wrong("fix", "check:1") is None, "once per signature"
    assert so.mark_wrong("fix", "check:2") is None, "2 of 20 is exactly 1 in 10: fine"
    assert so.mark_wrong("fix", "check:3") == SENIOR
    sid = fix(ref="check:50")
    assert who(sid) == ("head", [HEAD_QA]) and so.block(so.get(sid), SENIOR) == "Your Head signs for these two weeks."
    with mock.patch.object(db, "now", return_value=t + 15 * 86400):
        assert who(sid) == ("senior", [SENIOR]), "two weeks later they have it back"
        assert so.mark_wrong("fix", "check:4") is None, "older than 14 days doesn't count"


def test_the_list_players_first_and_fixes_in_one_go():
    fresh()
    for n in range(7):
        fix(ref=f"check:{n}", at=db.now() - 900 + n)
    fix(TRAINEE, "check:20", at=db.now() - 300)
    q = so.queue(SENIOR)
    assert len(q) == 8 and len(so.group(q)) == 5 and {r["maker"] for r in so.group(q)} == {TESTER}
    so.add("purchase", "ticket:4", AGENT, "Ticket 0004", team="support")
    so.add("bug_real", "bug:3", TESTER, "Tug stuck", team="qa", at=db.now() - 5000)
    assert so.queue(KIAN)[0]["kind"] == "purchase" and so.queue(SENIOR)[0]["kind"] == "bug_real"
    assert so.counts() == {"qa": 9, "support": 1}


def test_gone_people_and_things():
    fresh()
    fix()
    so.drop("fix", "check:1")
    assert so.waiting() == []
    so.add("ready", f"train:{TRAINEE}", TRAINEE, "Ready?", about=TRAINEE, buddy=TESTER)
    so.drop_person(TRAINEE)
    assert so.waiting() == []


# ---------- the card ----------
def cog():
    with mock.patch.object(smod.Signing, "__init__", lambda self, bot: None):
        c = smod.Signing(None)
    hq = NS(dm=mock.AsyncMock())
    desk = NS(open=mock.AsyncMock())
    qa = NS(signed_fix=mock.AsyncMock(return_value=None), back_fix=mock.AsyncMock(return_value=None))
    c.bot = NS(cogs={"Retest": qa}, get_cog=lambda n: {"HQ": hq, "Desk": desk, "Signing": c}.get(n))
    return c, hq, desk, qa


def press(uid, c):
    return NS(user=NS(id=uid), client=c.bot, guild_id=1, message=NS(flags=NS(components_v2=True, ephemeral=True)),
              response=NS(send_message=mock.AsyncMock(), send_modal=mock.AsyncMock(), defer=mock.AsyncMock(),
                          edit_message=mock.AsyncMock(), is_done=lambda: False),
              followup=NS(send=mock.AsyncMock()), edit_original_response=mock.AsyncMock())


def test_the_card_signs_in_one_window():
    fresh()
    c, hq, desk, qa = cog()
    a = fix()
    so.add("bug_real", "bug:3", TESTER, "Tug stuck", "Two testers saw it", team="qa", link="https://discord.com/x",
           at=db.now() + 5)
    it = press(SENIOR, c)
    asyncio.run(c.open(it))
    v = it.response.edit_message.call_args.kwargs["view"]
    assert ids(v) == [f"asbot:sig:ok:{a}:{so.rev([so.get(a)])}", f"asbot:sig:no:{a}", f"asbot:sig:else:{a}"]
    w = words(v)
    assert "Cargo door won't close" in w and "closed it 3 times" in w and "1 more waits for you." in w
    assert len(w.split()) < 60, w
    it = press(SENIOR, c)
    asyncio.run(c.press(it, "ok", a, so.rev([so.get(a)])))
    assert qa.signed_fix.await_args.args[1] == SENIOR
    v = it.response.edit_message.call_args.kwargs["view"]
    assert "Signed. Thank you." in words(v) and "Tug stuck" in words(v), "the next one is there at once"
    b = so.queue(SENIOR)[0]["id"]
    it = press(SENIOR, c)
    asyncio.run(c.press(it, "no", b))
    m = it.response.send_modal.call_args.args[0]
    assert isinstance(m, smod.BackModal) and m.title == "Send back"
    it = press(SENIOR, c)
    asyncio.run(c.send_back(it, b, "Which airport?"))
    dm = hq.dm.await_args
    assert dm.args[0] == TESTER and "Which airport?" in words(dm.kwargs["view"])
    assert desk.open.await_args.args[1] == "Sent back. They know why.", "the list is empty: back to My Desk"
    asyncio.run(c.press(press(SENIOR, c), "ok", b))
    assert desk.open.await_args.args[1] == "This one is already decided."


def test_a_pack_is_signed_at_once():
    fresh()
    c, hq, desk, qa = cog()
    s = [fix(ref=f"check:{n}", at=db.now() + n) for n in range(3)]
    it = press(SENIOR, c)
    asyncio.run(c.open(it))
    v = it.response.edit_message.call_args.kwargs["view"]
    seen = so.rev([so.get(x) for x in s])
    assert ids(v) == [f"asbot:sig:all:{s[0]}:{seen}", f"asbot:sig:else:{s[0]}", f"asbot:sigb:{s[0]}"] and "3 tested fixes" in words(v)
    late = fix(ref="check:late", at=db.now() + 9)            # one more comes in while they read: they see it first
    it = press(SENIOR, c)
    asyncio.run(c.press(it, "all", s[0], seen))
    v = it.response.edit_message.call_args.kwargs["view"]
    assert qa.signed_fix.await_count == 0 and "Something changed" in words(v) and "4 tested fixes" in words(v)
    so.drop("fix", "check:late")
    assert so.get(late)["state"] == "gone"
    asyncio.run(c.press(press(SENIOR, c), "all", s[0], seen))
    assert qa.signed_fix.await_count == 3 and so.waiting() == []
    assert desk.open.await_args.args[1] == "3 signed. Thank you."


def test_the_reminder():
    fresh()
    c, hq, desk, qa = cog()
    for n in range(6):
        fix(ref=f"check:{n}")
    assert asyncio.run(c.remind()) == 1 and asyncio.run(c.remind()) == 0
    v = hq.dm.await_args.kwargs["view"]
    assert "6 things wait for your name" in words(v) and "and 2 more" in words(v) and ids(v) == ["asbot:sig:open:0"]


def test_every_kind_is_complete():
    for key, k in so.KINDS.items():
        assert k.first in so.STEPS and k.what and k.yes and (k.no or key in ("access", "by_hand")), key
        assert len(k.yes) <= 25 and len(k.no) <= 25, key
        for bad in ("Supervisor", "Mission", "Miles", "Junior", "Operations"):
            assert bad not in k.what + k.look, key
    src = (ROOT / "bot.py").read_text(encoding="utf-8")
    assert '"asbot.cogs.signoff"' in src


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
