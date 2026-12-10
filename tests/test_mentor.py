"""Offline tests for the Mentor (Staff HQ v4): screens per rank, the agreement one promise at a time (logged),
nothing skipped, the DM / thread fallback, the one reminder, and the seat hook. python tests/test_mentor.py"""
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

from asbot import crew, db, mentor, records, staffprofile as sp, teamset  # noqa: E402
from asbot.cogs import mentor as mmod  # noqa: E402

KIAN = 1324764902451314698
HEAD, TRN, SEN = 10, 31, 32
NAG = len(mentor.agreement_sections())


def fresh():
    crew.tables()
    mentor.tables()
    records.tables()
    sp.tables()
    teamset.tables()
    for t in ("crew", "mentor", "agreements", "hq_profile", "kv", "team_settings"):
        db.run(f"DELETE FROM {t}")
    crew.save(crew.Seat(HEAD, "qa", "head", 1, None, 0, 1.0))
    crew.save(crew.Seat(TRN, "qa", "trainee", 2, None, 0, 1.0))
    crew.save(crew.Seat(SEN, "qa", "senior", 3, None, 0, 1.0))


def fill(uid):
    sp.set_field(uid, "devices", ["PC"])
    sp.set_field(uid, "langs", ["English"])
    sp.set_tz(uid, 120)
    sp.set_field(uid, "days", [0, 2])
    sp.set_field(uid, "hours", [4])


def text_of(view) -> str:
    return " ".join(getattr(i, "content", "") or "" for i in view.walk_children())


def test_screens_per_rank():
    fresh()
    t = mentor.steps("hire", "trainee", True)
    assert t[:4] == ["welcome", "play", "clock", "when"] and t[4:4 + NAG] == [f"ag{i}" for i in range(NAG)]
    assert t[-2:] == ["first", "done"] and "settings" not in t and "powers" in t
    h = mentor.steps("promo", "head", False)
    assert h == ["promo", "job", "powers", "settings", "done"], h
    s = mentor.steps("promo", "supervisor", False)
    assert "powers" in s and "settings" not in s and "week" in s
    assert "ag0" not in mentor.steps("hire", "junior", False), "signed already = no agreement screens"
    assert mentor.steps("agree", "junior", True)[0] == "agree_intro"
    assert any("Team Settings" in x for x in mentor.powers("head", "qa"))
    assert "14 days" in " ".join(mentor.powers("trainee", "qa"))


def test_walkthrough_needs_picks_and_signs_the_agreement():
    fresh()
    mentor.begin(TRN, "hire", "trainee", "qa")
    assert mentor.advance(TRN, 0) is None                       # Start
    assert "Pick what you play on" in mentor.advance(TRN, 1)
    fill(TRN)
    assert mentor.advance(TRN, 1) is None and mentor.advance(TRN, 2) is None and mentor.advance(TRN, 3) is None
    assert mentor.current(TRN)[0] == "ag0" and not crew.agreed(TRN)
    assert mentor.advance(TRN, 1) is None and mentor.current(TRN)[0] == "ag0", "an old button does nothing"
    for i in range(NAG):
        assert mentor.advance(TRN, 4 + i) is None
    assert crew.agreed(TRN) and records.signed_version(TRN) == mentor.agreement_version()
    k, i, n = mentor.current(TRN)
    mentor.back(TRN, i)
    assert mentor.current(TRN)[0] == k, "never back into a signed agreement"
    while mentor.open_flow(TRN):
        _, i, _ = mentor.current(TRN)
        assert mentor.advance(TRN, i) is None
    assert mentor.get(TRN)["done"]
    end = text_of(mmod.render(TRN))
    assert "all set" in end and "Do these next" in end and "1. Read the Handbook" in end and "Welcome aboard" in end


def test_welcome_and_promotion_say_what_to_do():
    """Kian, 2026-12-10: a new seat says welcome and then what to do, in order. No row of facts joined by dots."""
    fresh()
    mentor.begin(TRN, "hire", "trainee", "qa")
    first = text_of(mmod.render(TRN))
    assert "Welcome to the team" in first and "Your staff number is" in first and "You report to" in first, first
    assert "What comes now" in first and "1. A few quick picks" in first and "Press **Start**" in first
    assert " · " not in first, first
    mentor.begin(TRN, "promo", "junior", "qa")
    db.kv_set(f"mentor_kind:{TRN}", "up")
    assert "Well done! You're now" in text_of(mmod.render(TRN))
    db.kv_set(f"mentor_kind:{TRN}", "move")
    moved = text_of(mmod.render(TRN))
    assert "Your new seat:" in moved and "Well done" not in moved
    db.run("UPDATE mentor SET done=1 WHERE user_id=?", TRN)
    end = text_of(mmod.render(TRN))
    assert "Good luck in the new seat" in end and "Welcome aboard" not in end
    from asbot.cogs import hiring as hcog
    t = hcog.hired_text("Support", "https://discord.gg/x")
    assert t.startswith("Welcome to the **Support** team") and "1. Join Staff HQ: https://discord.gg/x" in t
    assert "4. Say hi to your buddy" in t and "1. Press **Start**" in hcog.hired_text("QA")


def test_render_shows_steps_and_the_heads_line():
    fresh()
    teamset.put("qa", "welcome", "Welcome to QA, glad you're here.", HEAD)
    mentor.begin(TRN, "hire", "trainee", "qa")
    v = mmod.render(TRN)
    assert "glad you're here" in text_of(v) and "Step" not in text_of(v)
    mentor.advance(TRN, 0)
    v = mmod.render(TRN)
    assert "Step 1 of" in text_of(v)
    ids = [getattr(i, "custom_id", "") or "" for i in v.walk_children()]
    assert sum(x.startswith("asbot:mnts:") for x in ids) == 2, "devices + languages"


def test_head_gets_the_settings_screen_with_the_button():
    fresh()
    mentor.begin(HEAD, "promo", "head", "qa")
    for _ in range(3):
        _, i, _ = mentor.current(HEAD)
        mentor.advance(HEAD, i)
    assert mentor.current(HEAD)[0] == "settings"
    v = mmod.render(HEAD)
    assert "Team Settings" in text_of(v)
    assert any(getattr(i, "custom_id", "") == "asbot:tset:open:qa" for i in v.walk_children())


def test_dm_then_thread_fallback():
    fresh()

    async def run():
        c = mmod.Mentor.__new__(mmod.Mentor)
        sent = []

        async def ok_send(**kw):
            sent.append(kw)
            return NS(id=5, channel=NS(id=6))
        c.bot = NS(get_user=lambda u: NS(send=lambda *a, **kw: ok_send(**kw)), get_guild=lambda g: None)
        mentor.begin(TRN, "hire", "trainee", "qa")
        assert await c.send(TRN) == "dm" and mentor.get(TRN)["msg_id"] == 5
        # the first screen carries the boarding pass: a moving picture with their name, seat and staff number
        assert sent[-1]["file"].filename == mmod.PASS_FILE
        assert any(isinstance(i, discord.ui.MediaGallery) for i in sent[-1]["view"].walk_children())
        gif = sent[-1]["file"].fp.read()
        assert gif[:4] == b"GIF8" and len(gif) < 150_000, len(gif)
        mentor.advance(TRN, 0)                                   # Start: the next screens have no picture
        assert not any(isinstance(i, discord.ui.MediaGallery) for i in mmod.render(TRN, art=True).walk_children())
        assert await c.pass_art(TRN, NS(display_name="Tim")) is None
        mentor.begin(TRN, "hire", "trainee", "qa")

        async def closed(*a, **kw):
            raise discord.Forbidden(NS(status=403, reason="x"), "dms off")
        thread = NS(id=77, add_user=mock.AsyncMock(), send=mock.AsyncMock(return_value=NS(id=88)))
        ch = mock.Mock(spec=discord.TextChannel)
        ch.create_thread = mock.AsyncMock(return_value=thread)
        member = NS(display_name="Tim", mention="<@31>")
        c.bot = NS(get_user=lambda u: NS(send=closed), get_guild=lambda g: NS(get_member=lambda u: member))
        with mock.patch.object(mmod, "channel", return_value=ch):
            assert await c.send(TRN) == "thread"
        r = mentor.get(TRN)
        assert r["ch_id"] == 77 and r["msg_id"] == 88 and r["thread"] == 1
        assert ch.create_thread.call_args.kwargs["type"] == discord.ChannelType.private_thread
    asyncio.run(run())


def test_one_reminder_after_a_day():
    fresh()

    async def run():
        c = mmod.Mentor.__new__(mmod.Mentor)
        c.send = mock.AsyncMock(return_value="dm")
        mentor.begin(TRN, "hire", "trainee", "qa")
        now = db.now()
        assert await c.reminders(now + 3600) == 0
        assert await c.reminders(now + 86400 + 60) == 1
        assert await c.reminders(now + 2 * 86400) == 0, "once"
        assert "waiting" in c.send.call_args.kwargs["nudge"]
    asyncio.run(run())


def test_press_guards_the_owner_and_logs_the_signature():
    fresh()

    async def run():
        c = mmod.Mentor.__new__(mmod.Mentor)
        hq = NS(sync_roles=mock.AsyncMock(), sync_access=mock.AsyncMock(), hq_log=mock.AsyncMock())
        c.bot = NS(get_cog=lambda n: hq if n == "HQ" else None, get_channel=lambda i: None)
        mentor.begin(TRN, "hire", "trainee", "qa")
        fill(TRN)

        def inter(uid):
            return NS(user=NS(id=uid), response=NS(send_message=mock.AsyncMock(), edit_message=mock.AsyncMock()))
        it = inter(SEN)
        await c.press(it, "start", TRN, 0)
        assert "someone else" in it.response.send_message.call_args.args[0]
        for step in range(4):
            await c.press(inter(TRN), "next" if step else "start", TRN, step)
        for i in range(NAG):
            await c.press(inter(TRN), "agree", TRN, 4 + i)
        assert crew.agreed(TRN)
        hq.sync_access.assert_awaited()
        assert any("Crew Agreement" in a.args[0] for a in hq.hq_log.await_args_list)
    asyncio.run(run())


def test_seat_hook_starts_the_mentor_not_the_old_dms():
    from asbot.cogs import hq as hqmod
    fresh()
    db.run("DELETE FROM crew WHERE user_id=?", TRN)

    async def run():
        bot = NS(user=NS(id=999), guild_id=1, get_guild=lambda g: None, add_dynamic_items=lambda *a: None)
        m = NS(send=mock.AsyncMock())
        bot.get_cog = lambda n: m if n == "Mentor" else None
        with mock.patch.object(hqmod.HQ, "__init__", lambda self, b: None):
            hq = hqmod.HQ(bot)
        hq.bot = bot
        hq.dm = mock.AsyncMock()
        hq.hq_log = mock.AsyncMock()
        hq.sync_roles = mock.AsyncMock()
        hq.sync_access = mock.AsyncMock()
        user = NS(id=TRN, bot=False, mention="<@31>", display_name="t")
        await hq.set_seat(NS(id=KIAN), user, "qa", "trainee", "hired")
        assert mentor.get(TRN)["flow"] == "hire"
        m.send.assert_awaited_with(TRN)
        hq.dm.assert_not_awaited()
        await hq.set_seat(NS(id=KIAN), user, "qa", "junior", None)
        assert mentor.get(TRN)["flow"] == "promo"
    asyncio.run(run())


def test_cog_and_buttons_register():
    async def run():
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.default())
        await bot.load_extension("asbot.cogs.mentor")
        assert bot.get_cog("Mentor") is not None
        for cog in list(bot.cogs):
            await bot.remove_cog(cog)
    asyncio.run(run())


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
