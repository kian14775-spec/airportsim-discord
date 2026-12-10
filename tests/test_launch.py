"""Offline tests for step 8 part 3, launch day (asbot/launch.py + cogs/launch.py + the launch switches in core):
switches off until Launch then on for good, main logs go to Staff HQ after launch, who counts as old staff, the
checks that block Launch, the 5 steps in order, and pressing again after a failure only finishes what's left.
Nothing connects to Discord: python tests/test_launch.py"""
import asyncio
import datetime as dt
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

from asbot import core, crew, db, launch as ln  # noqa: E402
from asbot.cogs import launch as lmod  # noqa: E402

KIAN = 1324764902451314698
MAIN = int(os.environ["GUILD_ID"])
HQ = int(core.cfg()["hq"]["guild_id"])
QHEAD, SHEAD, MHEAD, OLD1, OLD2, MEMBER, DEV = 71, 72, 73, 74, 75, 76, 1085493941853503539
NOW = dt.datetime(2026, 12, 10, 12, 0, tzinfo=dt.timezone.utc).timestamp()


def seat(uid, team, rank):
    crew.save(crew.Seat(uid, team, rank, 0, None, 0, NOW - 86400, "active"))


def fresh(heads=True):
    crew.tables()
    for t in ("crew", "seat_log", "kv"):
        db.run(f"DELETE FROM {t}")
    if heads:
        seat(QHEAD, "qa", "head")
        seat(SHEAD, "support", "head")
        seat(MHEAD, "media", "head")


def run(c):
    return asyncio.run(c)


# ---------- switches + logs ----------
def test_switches_off_until_launch_then_on_for_good():
    fresh()
    real = core.cfg()
    # 2026-12-05 Kian: staff work moved to HQ early = these 3 on in config; the fresh-start ones wait for Launch
    assert all(real["hq"][s] for s in ("desks_live", "tower_only", "logs_to_hq"))
    # 2026-12-10: crew_work is on for the test week (Kian's OK); the door + mirror still wait for Launch
    assert not any(real["hq"][s] for s in ("mirror_enforce", "lock_door"))
    hq = {**real["hq"], **{s: False for s in core.LAUNCH_SWITCHES}}
    with mock.patch.object(core, "cfg", return_value={**real, "hq": hq}):
        for s in core.LAUNCH_SWITCHES:
            assert core.switch(s) is False, s
        assert core.switch("not_a_switch") is False
        db.kv_set("hq:launched", NOW)
        assert all(core.switch(s) for s in core.LAUNCH_SWITCHES)
        assert core.switch("not_a_switch") is False, "only the launch switches"
        db.kv_set("hq:launched", None)
    with mock.patch.object(core, "cfg", return_value={**real, "hq": {**hq, "desks_live": True}}):
        assert core.switch("desks_live") and not core.switch("tower_only"), "config still works before launch"


def test_main_logs_move_to_hq_after_launch():
    fresh()
    hq_g = NS(id=HQ)
    main = NS(id=MAIN, _state=NS(_get_guild=lambda gid: hq_g if gid == HQ else None))

    class Text(NS):
        pass

    def fake_channel(g, key):
        return Text(g=g.id, key=key)

    with mock.patch.object(core, "channel", side_effect=fake_channel), \
            mock.patch.object(core.discord, "TextChannel", Text):
        real = core.cfg()
        with mock.patch.object(core, "cfg", return_value={**real, "hq": {**real["hq"], "logs_to_hq": False}}):
            before = core.log_channel(main, "Messages")          # switch off: main keeps its own log channel
        db.kv_set("hq:launched", NOW)
        after = {k: core.log_channel(main, k) for k in ("Security", "Moderation", "Messages")}
        other = core.log_channel(NS(id=999, _state=None), "Moderation")
    assert (before.g, before.key) == (MAIN, "log_messages")
    assert {k: (c.g, c.key) for k, c in after.items()} == {"Security": (HQ, "ops_log"), "Moderation": (HQ, "ops_log"),
                                                         "Messages": (HQ, "member_log")}
    assert (other.g, other.key) == (999, "log_mod"), "other servers keep their own logs"


# ---------- who is old staff, the checks ----------
def member(uid, *role_ids, bot=False):
    return NS(id=uid, bot=bot, roles=[NS(id=r, name=f"r{r}") for r in role_ids], display_name=f"u{uid}")


def test_old_staff_keeps_bosses_and_seated_people():
    fresh()
    seats = crew.all_seats()
    ms = [member(OLD1, 1, 9), member(OLD2, 2), member(MEMBER, 9), member(SHEAD, 1), member(KIAN, 1), member(5, 1, bot=True)]
    out = ln.old_staff(ms, {1, 2}, seats, {KIAN})
    assert [(m.id, [r.id for r in rs]) for m, rs in out] == [(OLD1, [1]), (OLD2, [2])]


def test_checks_block_until_everything_is_ready():
    fresh(heads=False)
    teams = {"qa": "QA", "support": "Support", "media": "Media"}
    lines = ln.checks(crew.all_seats(), teams, set())
    assert not ln.ready(lines) and sum(1 for ok, _ in lines if not ok) == 3, "3 Heads missing"
    fresh()
    assert ln.ready(ln.checks(crew.all_seats(), teams, set())), "config has a message + thanks"
    assert not ln.ready(ln.checks(crew.all_seats(), teams, {"qa"})), "a round already open"
    s = ln.settings()
    with mock.patch.object(ln, "settings", return_value={**s, "message": "  "}):
        assert not ln.ready(ln.checks(crew.all_seats(), teams, set()))


def test_message_fills_the_hiring_link_and_ping():
    text = ln.message("<#55>", "<@&7>")
    assert text.startswith("<@&7>\n## A new staff team") and "<#55>" in text and "{now_hiring}" not in text
    assert "no Robux, no items" in text
    assert "Alumni" in ln.settings()["thanks"]


# ---------- the run ----------
def cog():
    c = lmod.Launch.__new__(lmod.Launch)
    c.bot = NS(get_guild=lambda gid: NS(id=gid))
    c.lock = asyncio.Lock()
    c.order = []
    for step in ln.STEPS:
        async def f(g, actor, step=step):
            c.order.append(step)
            if step == "rounds" and getattr(c, "fail", False):
                raise RuntimeError("Discord said no")
            return "ok"
        setattr(c, f"step_{step}", f)
    c.hq_note = mock.AsyncMock()
    return c


def test_run_does_the_steps_in_order_and_resumes():
    fresh()
    c = cog()
    c.fail = True
    out = run(c.run(NS(id=KIAN)))
    assert c.order == ["old_staff", "switches", "archive", "rounds"] and out[-1].startswith("❌")
    assert ln.done("archive") and not ln.done("rounds") and not ln.finished()
    c.fail, c.order = False, []
    out = run(c.run(NS(id=KIAN)))
    assert c.order == ["rounds", "message"], "only what's left"
    assert ln.finished() and db.kv_get("hq:launched")
    assert sum(1 for x in out if "done before" in x) == 3
    c.hq_note.assert_awaited()


def test_switch_step_turns_everything_on():
    fresh()
    c = lmod.Launch.__new__(lmod.Launch)
    assert not core.switch("lock_door") and not core.switch("mirror_enforce")   # the fresh-start ones wait for Launch
    run(c.step_switches(None, None))
    assert core.switch("desks_live") and core.switch("lock_door") and core.switch("mirror_enforce") and core.launched()


def test_wiring():
    assert '"asbot.cogs.launch"' in (ROOT / "bot.py").read_text(encoding="utf-8")
    for f, s in (("asbot/cogs/tickets.py", 'switch("desks_live")'), ("asbot/cogs/hq.py", 'switch("lock_door")'),
                 ("asbot/cogs/hq.py", 'switch("mirror_enforce")'), ("asbot/cogs/guard.py", 'switch("tower_only")'),
                 ("asbot/cogs/staffapps.py", "launched()"), ("layout/hq.yaml", "key: member_log")):
        assert s in (ROOT / f).read_text(encoding="utf-8"), (f, s)
    assert ln.settings()["seats"] == {"qa": 4, "support": 4, "media": 2}


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
