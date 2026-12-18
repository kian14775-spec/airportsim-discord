"""Offline tests for timed plans (asbot/planner.py + cogs/planner.py): a plan runs once when its time has come,
never again after a restart, steps go through the real seat code in order, one bad step doesn't stop the rest, and
the real config/planner.yaml has no typos. python tests/test_planner.py"""
import asyncio
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ASBOT_DATA", tempfile.mkdtemp())
os.environ.setdefault("GUILD_ID", "1347984080842788914")

from asbot import crew, db, jobs, planner  # noqa: E402
from asbot.cogs import planner as pmod  # noqa: E402

T0 = datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc).timestamp()
KIAN = 1324764902451314698


def fresh():
    crew.tables()
    db.run("DELETE FROM kv")


def test_when_reads_every_shape():
    assert planner.when({"at": "2026-12-10T08:00:00Z"}) == T0
    assert planner.when({"at": "2026-12-10 08:00"}) == T0, "no zone = UTC"
    assert planner.when({"at": datetime(2026, 12, 10, 10, 0).astimezone(timezone.utc).replace(
        hour=8, tzinfo=timezone.utc)}) == T0, "YAML hands over a datetime for an unquoted time"
    assert planner.when({"at": "2026-12-10T10:00:00+02:00"}) == T0


def test_due_once_and_in_order():
    fresh()
    plans = [{"id": "b", "at": "2026-12-13T08:00:00Z"}, {"id": "a", "at": "2026-12-10T08:00:00Z"}]
    assert planner.due(T0 - 1, plans) == []
    assert [p["id"] for p in planner.due(T0, plans)] == ["a"]
    assert [p["id"] for p in planner.due(T0 + 9 * 86400, plans)] == ["a", "b"], "a late start still runs both, oldest first"
    planner.mark("a", ["ok"])
    assert [p["id"] for p in planner.due(T0 + 9 * 86400, plans)] == ["b"], "a done plan never runs again"
    assert db.kv_get("plan:a")["result"] == ["ok"]


def test_check_catches_typos():
    assert planner.check([{"id": "x", "at": "2026-12-10T08:00:00Z",
                           "seats": [{"set": 1, "team": "support", "rank": "head"}, {"set": 2, "rank": "ops"},
                                     {"remove": 3, "why": "mistake"}],
                           "posts": [{"channel": 5, "text": "hi"}]}]) == []
    bad = planner.check([{"id": "x", "at": "soon", "seats": [{"set": 1, "rank": "boss"}, {"set": 1, "rank": "ops", "team": "qa"},
                                                              {"set": 1, "rank": "head"}, {"remove": 1, "why": "angry"}, {}],
                          "posts": [{"channel": 5, "text": "x" * 2001}, {"text": "no channel"}]},
                         {"id": "x", "at": "2026-12-10T08:00:00Z"}])
    assert len(bad) == 9, bad


def test_the_real_file_is_clean():
    plans = planner.load()
    assert planner.check(plans) == [], planner.check(plans)
    ids = [p["id"] for p in plans]
    assert ids == ["tw1-cast", "tw-geo-training", "tw-geo-training-2", "tw-uhxylor-reset", "tw-uhxylor-apply", "dev7-back",
                   "bug-export-1", "devdesk-rebuild-1", "devdesk-rebuild-2", "devdesk-rebuild-3", "devdesk-rebuild-4",
                   "ideas-cleanup-1", "ideas-cleanup-2", "fix-log-1", "tw2-cast", "bug-export-2", "devdesk-rebuild-5", "devdesk-rebuild-6",
                   "devdesk-rebuild-7", "devdesk-rebuild-8"]
    order = [p["id"] for p in planner.due(planner.when(plans[-1]), plans)]
    assert order.index("bug-export-1") < order.index("devdesk-rebuild-1") < order.index("devdesk-rebuild-2") \
        < order.index("devdesk-rebuild-3") < order.index("devdesk-rebuild-4") < order.index("ideas-cleanup-1") \
        < order.index("ideas-cleanup-2") < order.index("tw2-cast"), \
        "the export is read first; the clean-up is done before Sunday's cast change"
    last = next(p for p in plans if p["id"] == "devdesk-rebuild-3")
    assert last["jobs"] == ["devdesk_rebuild", "bug_export_cleanup"], "the export goes only after its last use"
    first = next(p for p in plans if p["id"] == "devdesk-rebuild-1")
    assert first["jobs"] == ["layout_step", "devdesk_rebuild"], "the test board exists before the clean-up fills it"
    one = plans[0]["seats"]
    earl = [i for i, s in enumerate(one) if 714333948817309702 in (s.get("set"), s.get("remove"))]
    jinx = next(i for i, s in enumerate(one) if s.get("set") == 883771364408954880)
    assert one[earl[0]].get("remove") and one[earl[1]].get("rank") == "supervisor" and earl[1] < jinx, \
        "Earl leaves the Head seat before Jinx takes it (one Head per team)"
    assert all(s.get("why", "mistake") != "fired" for p in plans for s in p.get("seats") or []), \
        "nobody is fired by a plan: fired means a 180-day wait"
    tw2 = next(p for p in plans if p["id"] == "tw2-cast")
    assert all(str(p["channel"]) == "1580496155060604950" for p in tw2["posts"])
    assert all(jobs.known(j) for p in plans for j in p.get("jobs") or []), "every job a plan names exists"


def make(plan_results=None):
    calls = []

    async def remove_seat(actor, uid, reason, auto=False, why="stepped"):
        calls.append(("remove", actor, uid, why, auto))
        return f"<@{uid}> no longer holds a seat."

    async def set_seat(actor, member, team, rank, reason):
        calls.append(("set", actor.id, member.id, team, rank))
        if member.id == 13:
            raise RuntimeError("boom")
        return f"<@{member.id}> is now {rank}."

    sent, pins, logs = [], [], []

    notices, deleted = [], []

    async def send(text, allowed_mentions=None):
        m = NS(id=len(sent) + 1, text=text, users=[u.id for u in allowed_mentions.users], channel=None)

        async def pin(reason=None):
            pins.append(m.id)
            n = NS(id=100 + m.id, type=pmod.discord.MessageType.pins_add, author=NS(id=1))

            async def delete():
                deleted.append(n.id)
            n.delete = delete
            notices.append(n)
        m.pin = pin
        m.channel = ch
        sent.append(m)
        return m

    async def history(limit=None):
        for n in notices + [NS(id=999, type=pmod.discord.MessageType.default, author=NS(id=7))]:
            yield n

    async def hq_log(text):
        logs.append(text)

    ch = NS(id=5, send=send, history=history)
    g = NS(chunked=True, get_member=lambda uid: None if uid == 404 else NS(id=uid),
           get_channel=lambda cid: ch if cid == 5 else None)
    hq = NS(hq=lambda: g, remove_seat=remove_seat, set_seat=set_seat, hq_log=hq_log)
    bot = NS(get_cog=lambda name: hq if name == "HQ" else None, user=NS(id=1))
    with mock.patch.object(pmod.tasks.Loop, "start", lambda self, *a, **k: None):
        cog = pmod.Planner(bot)
    return cog, hq, g, NS(calls=calls, sent=sent, pins=pins, logs=logs, deleted=deleted)


PLAN = {"id": "t1", "at": "2026-12-10T08:00:00Z", "reason": "Test",
        "seats": [{"remove": 11, "why": "mistake"}, {"remove": KIAN, "why": "mistake", "force": True},
                  {"set": 404, "team": "qa", "rank": "head"}, {"set": 13, "team": "qa", "rank": "head"},
                  {"set": 12, "team": "support", "rank": "supervisor"}, {"set": 14, "rank": "ops"}],
        "posts": [{"channel": 5, "pin": True, "text": "one <@12> <@12> @everyone"}, {"channel": 5, "pin": True, "text": "two"},
                  {"channel": 6, "text": "nowhere"}]}


def test_run_goes_through_the_seat_code_in_order():
    fresh()
    cog, hq, g, seen = make()
    with mock.patch.object(pmod.hqmod, "director", return_value=[KIAN]), \
            mock.patch.object(pmod.asyncio, "sleep", mock.AsyncMock()):
        out = asyncio.run(cog.run(PLAN, hq, g))
    assert seen.calls == [("remove", KIAN, 11, "mistake", False), ("remove", KIAN, KIAN, "mistake", True),
                          ("set", KIAN, 13, "qa", "head"), ("set", KIAN, 12, "support", "supervisor"),
                          ("set", KIAN, 14, None, "ops")], seen.calls
    assert any("isn't in Staff HQ" in x for x in out) and any("failed: RuntimeError" in x for x in out), \
        "a missing member or a crash is reported and the rest still runs"
    assert [m.text for m in seen.sent] == ["one <@12> <@12> @everyone", "two"]
    assert seen.sent[0].users == [12] and seen.sent[1].users == [], "only people named in the text are pinged"
    assert seen.pins == [2, 1], "pinned backwards, so the pin list reads top-down"
    assert sorted(seen.deleted) == [101, 102], "the bot's own 'pinned a message' notices are removed, nothing else"
    assert any("Channel 6 is gone" in x for x in out)


def test_loop_runs_a_due_plan_exactly_once():
    fresh()
    cog, hq, g, seen = make()
    body = pmod.Planner.loop.coro
    with mock.patch.object(pmod.hqmod, "director", return_value=[KIAN]), \
            mock.patch.object(pmod.asyncio, "sleep", mock.AsyncMock()), \
            mock.patch.object(planner, "load", return_value=[PLAN]), \
            mock.patch.object(db, "now", return_value=T0 + 60):
        asyncio.run(body(cog))
        n = len(seen.calls)
        asyncio.run(body(cog))     # the next minute, and after any restart
    assert n == 5 and len(seen.calls) == 5 and len(seen.logs) == 1
    assert "Plan **t1** ran by itself" in seen.logs[0]
    g.chunked = False
    db.run("DELETE FROM kv")
    with mock.patch.object(planner, "load", return_value=[PLAN]), mock.patch.object(db, "now", return_value=T0 + 60):
        asyncio.run(body(cog))
    assert len(seen.calls) == 5 and not planner.done("t1"), "waits for the full member list"


def test_training_step_starts_it_and_does_the_buddy_part():
    """Test week 2026-12-10: geo's buddy (the Head) was away, so the Trainee was stuck on day 1."""
    from asbot import training as tr
    fresh()
    tr.tables()
    for t in ("crew", "hq_training"):
        db.run(f"DELETE FROM {t}")
    GEO, VELAR = 501, 502
    crew.save(crew.Seat(VELAR, "qa", "head", 0, None, 0, T0, "active"))
    crew.save(crew.Seat(GEO, "qa", "trainee", 0, None, 0, T0, "active"))
    dms, finished = [], []

    async def start_training(uid, team):
        tr.start(uid, team, VELAR)

    async def after_check(uid):
        finished.append(tr.finish_if_done(uid))

    async def dm(uid, **kw):
        dms.append((uid, kw))
    grow = NS(start_training=start_training, after_check=after_check, dm=dm)
    cog = pmod.Planner.__new__(pmod.Planner)
    cog.bot = NS(get_cog=lambda name: grow if name == "Growth" else None, user=NS(id=1))
    said = asyncio.run(cog.train({"user": GEO, "checks": True}, KIAN))
    r = tr.get(GEO)
    st = tr.status(r)
    assert r["state"] == "on" and st["shadow"] and st["solo"] and st.get("steps", True), st
    assert not st["signoff"] and not st["guide"], "the trainee's part and the sign-off are not done for them"
    assert "started" in said and "buddy check(s) ticked" in said and "final talk" in said, said
    assert dms and dms[0][0] == GEO and "embed" in dms[0][1], "the trainee is told, with their card"
    again = asyncio.run(cog.train({"user": GEO, "checks": True}, KIAN))
    assert "started" not in again and "0 buddy check(s)" in again, "running it twice changes nothing"
    assert "sign-off not yet" in asyncio.run(cog.train({"user": GEO, "sign": True}, KIAN)), "never signed off early"
    assert "isn't a Trainee" in asyncio.run(cog.train({"user": VELAR, "checks": True}, KIAN))
    assert planner.check([{"id": "x", "at": "2026-12-10T08:00:00Z", "training": [{"usr": 1}]}])


def test_jobs_step_runs_once_and_a_crash_does_not_stop_the_rest():
    """`jobs:` in a plan: one-off jobs (asbot/jobs/). An unknown name is caught by check(), a crash is reported."""
    fresh()
    assert planner.check([{"id": "x", "at": "2026-12-10T08:00:00Z", "jobs": ["bug_export"]}]) == []
    assert "unknown job" in planner.check([{"id": "x", "at": "2026-12-10T08:00:00Z", "jobs": ["nope"]}])[0]
    cog, hq, g, seen = make()
    ran = []

    async def fake(bot, name, plan):
        ran.append(name)
        if name == "boom":
            raise RuntimeError("no")
        return [f"{name} done"]

    with mock.patch.object(pmod.hqmod, "director", return_value=[KIAN]), mock.patch.object(pmod.jobs, "run", fake):
        out = asyncio.run(cog.run({"id": "j", "at": "2026-12-10T08:00:00Z", "jobs": ["boom", "bug_export"]}, hq, g))
    assert ran == ["boom", "bug_export"] and out == ["Job boom failed: RuntimeError: no", "bug_export done"], out


def test_bug_export_is_read_only_and_cleans_up():
    """The export job: every bug table + the ticket cards in one file, in a private thread; nothing is changed."""
    from asbot import devboard as dv, qa
    from asbot.jobs import bug_export as be
    fresh()
    dv.tables()
    qa.tables()
    db.run("DELETE FROM dev_items")
    db.run("DELETE FROM tickets")
    dv.add("bug", "Cargo door won't close")
    db.run("INSERT INTO tickets(user_id, topic, created) VALUES(?,?,?)", 5, "bug", T0)
    db.kv_set("tcard:1", {"problem": "the door"})
    before = db.q("SELECT COUNT(*) n FROM dev_items")[0]["n"]
    data = be.collect()
    assert len(data["tables"]["dev_items"]) == 1 and len(data["tables"]["tickets"]) == 1
    assert data["kv"]["tcard:1"] == {"problem": "the door"} and "plan:x" not in data["kv"]
    raw, name = be.pack(data)
    assert name == "bug_export.json" and b"Cargo door" in raw
    assert be.pack({"x": "y" * (be.BIG + 10)})[1] == "bug_export.json.gz", "a huge file is zipped"
    made, sent, gone = [], [], []

    async def create_thread(name, type=None, invitable=None):
        async def send(text, file=None, allowed_mentions=None):
            sent.append((text, file.filename))

        async def delete():
            gone.append(77)
        th = NS(id=77, send=send, delete=delete)
        made.append((name, type, th))
        return th

    desk = NS(create_thread=create_thread)
    bot = NS(get_cog=lambda n: NS(hq=lambda: NS(id=1)) if n == "HQ" else None,
             get_channel=lambda cid: made[0][2] if made and cid == 77 else None)
    with mock.patch.object(be, "channel", lambda g, key: desk if key == "dev_desk" else None):
        out = asyncio.run(jobs.run(bot, "bug_export", {}))
        assert "1 tickets" in out[0] and "<#77>" in out[0] and sent[0][1] == "bug_export.json", out
        assert made[0][1] is be.discord.ChannelType.private_thread and db.kv_get(be.KEY) == 77
        assert db.q("SELECT COUNT(*) n FROM dev_items")[0]["n"] == before, "read-only"
        assert "deleted" in asyncio.run(jobs.run(bot, "bug_export_cleanup", {}))[0] and gone == [77]
        assert db.kv_get(be.KEY) is None
        assert "no export thread" in asyncio.run(jobs.run(bot, "bug_export_cleanup", {}))[0]
    with mock.patch.object(be, "channel", lambda g, key: None):
        assert "nothing exported" in asyncio.run(jobs.run(bot, "bug_export", {}))[0]


def test_wired_up():
    assert "asbot.cogs.planner" in (ROOT / "bot.py").read_text(encoding="utf-8")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
