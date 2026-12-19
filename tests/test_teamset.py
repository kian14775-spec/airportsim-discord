"""Offline tests for My department: what a Head may change (training, quiz, try-out, hiring questions, welcome line), the
message counter (a burst counts once, a deleted message doesn't count) and the week. python tests/test_teamset.py"""
import asyncio
import datetime as dt
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ASBOT_DATA", tempfile.mkdtemp())
os.environ.setdefault("GUILD_ID", "1347984080842788914")

import discord  # noqa: E402
from discord.ext import commands  # noqa: E402

from asbot import crew, db, hiring, records, teamset  # noqa: E402
from asbot import training as tr  # noqa: E402
from asbot.cogs import teamsettings as tsmod  # noqa: E402

KIAN = 1324764902451314698
HEAD, SUP, JUN, TRN, BUD, SHEAD = 10, 20, 30, 31, 32, 50
NOW = dt.datetime(2026, 12, 16, 12, 0, tzinfo=dt.timezone.utc).timestamp()   # Wednesday, week 51
WK = crew.this_week(NOW)
MON = crew.week_bounds(WK)[0]


def fresh():
    crew.tables()
    teamset.tables()
    records.tables()
    tr.tables()
    for t in ("crew", "seat_log", "hq_work", "kv", "team_settings", "settings_log",
              "chat_count", "hq_training", "undo_log"):
        db.run(f"DELETE FROM {t}")
    for uid, team, rank, mgr in ((HEAD, "qa", "head", None), (SUP, "qa", "supervisor", None), (JUN, "qa", "junior", SUP),
                                 (TRN, "qa", "trainee", SUP), (BUD, "qa", "senior", SUP),
                                 (SHEAD, "support", "head", None)):
        crew.save(crew.Seat(uid, team, rank, uid, mgr, 0, 1.0))


def test_chat_bursts_count_once_and_deletes_uncount():
    fresh()
    t = MON + 3600
    assert teamset.count_chat(1, JUN, 5, t)
    assert not teamset.count_chat(2, JUN, 5, t + 30), "spam inside 2 minutes = 1"
    assert teamset.count_chat(3, JUN, 5, t + 130)
    a, b = crew.week_bounds(WK)
    assert teamset.count(JUN, "chats", a, b, WK) == 2
    teamset.uncount_chat(3)
    assert teamset.count(JUN, "chats", a, b, WK) == 1


def test_goals_decide_the_week_status():
    fresh()
    db.kv_set("teamset_start", "2026-W50")
    a, b = crew.week_bounds(WK)
    for d in range(3):
        crew.work(JUN, "qa", f"q:{d}", at=a + d * 86400 + 3600)   # 3 days + 3 QA actions
    assert dict((k, (h, n)) for k, _l, h, n in teamset.progress(JUN, WK))["chats"] == (0, 15)
    assert crew.week_status(JUN, WK) == "amber", "only the chats goal is short = amber"
    for i in range(15):
        teamset.count_chat(100 + i, JUN, 5, a + 4 * 86400 + i * 200)
    assert crew.week_status(JUN, WK) == "green"
    assert teamset.targets_for(HEAD, WK) == {"active_days": 3}, "Heads: active days only"
    assert teamset.targets_for(JUN, WK) == {"active_days": 3, "chats": 15}, "the same for everyone who isn't a Head"


def test_training_plan_steps_and_quiz():
    fresh()
    assert teamset.put("qa", "training", {"days": 10, "shadow": 1, "solo": 1,
                                          "steps": [{"text": "Watch the video", "kind": "buddy"}]}, HEAD) is None
    qs = tsmod.parse_quiz("Where do bugs go? | #qa-bugs | #general | DMs\nbad line\nOK? | yes | no")
    assert len(qs) == 2 and qs[0]["opts"][qs[0]["a"]] == "#qa-bugs"
    again = tsmod.parse_quiz(tsmod.quiz_text({"questions": qs}))
    assert [(q["q"], q["opts"][q["a"]], sorted(q["opts"])) for q in again] == \
        [(q["q"], q["opts"][q["a"]], sorted(q["opts"])) for q in qs], "the form shows what was saved"
    assert teamset.put("qa", "quiz", {"questions": qs, "pass": 100}, HEAD) is None
    tr.start(TRN, "qa", BUD, now=NOW)
    r = tr.get(TRN)
    assert r["due"] == NOW + 10 * 86400 and list(tr.status(r)) == ["read", "watch", "solo", "steps", "quiz", "ready"]
    teamset.put("qa", "training", {"days": 20, "shadow": 5, "solo": 5, "steps": []}, HEAD)
    assert tr.settings_for(tr.get(TRN))["shadow"] == 1, "a change never moves the goalposts mid-training"
    assert tr.tick_step(TRN, 0, BUD) is None and tr.tick_step(TRN, 0, BUD) == "That one is done already."
    wrong = [(q["a"] + 1) % len(q["opts"]) for q in qs]
    assert not tr.save_quiz(TRN, tr.quiz_score(tr.get(TRN), wrong))
    assert tr.save_quiz(TRN, tr.quiz_score(tr.get(TRN), [q["a"] for q in qs]))
    st = tr.status(tr.get(TRN))
    assert st["steps"] and st["quiz"]


def test_hiring_uses_the_heads_questions():
    fresh()
    std = hiring.text("qa").get("questions")
    assert "Kian" not in str(std)
    assert "1 to 5 questions" in teamset.put("qa", "hiring", {"questions": [{"q": "x" * 50}]}, HEAD)
    assert teamset.put("qa", "hiring", {"questions": [{"q": "Your best bug ever?"}]}, HEAD) is None
    assert hiring.text("qa")["questions"] == [{"q": "Your best bug ever?"}]
    assert teamset.put("qa", "hiring", None, HEAD) is None
    assert hiring.text("qa")["questions"] == std, "all empty = the standard questions again"


def test_words_limits():
    fresh()
    assert f"{teamset.WELCOME_WORDS} words at most" in teamset.put("qa", "welcome", "hi " * 60, HEAD)
    assert teamset.put("qa", "welcome", "Welcome to QA, glad you're here.", HEAD) is None
    assert teamset.get("qa", "welcome").startswith("Welcome")


def test_the_card_and_a_way_back():
    fresh()
    card = " ".join(getattr(i, "content", "") or "" for i in tsmod.panel("qa").walk_children())
    assert all(name in card for name in teamset.SECTIONS.values()) and "Nothing yet" in card
    assert teamset.put("qa", "welcome", "Glad you're here.", HEAD) is None
    assert teamset.undo(teamset.history("qa", 1)[0]["id"], HEAD) == "Undone."
    assert not teamset.get("qa", "welcome"), "back to how it was"
    assert teamset.may_edit(HEAD, "qa", False) and teamset.may_edit(KIAN, "qa", True)
    assert not teamset.may_edit(SHEAD, "qa", False) and not teamset.may_edit(SUP, "qa", False), "a Head: only their own department"


def test_chat_listener_filters():
    fresh()

    async def run():
        c = tsmod.TeamSettings.__new__(tsmod.TeamSettings)
        c.bot = NS(guild_id=1347984080842788914)
        main = NS(id=1347984080842788914, default_role="everyone")
        public = NS(id=5, permissions_for=lambda r: NS(view_channel=True))
        private = NS(id=6, permissions_for=lambda r: NS(view_channel=False))

        def msg(mid, uid, ch, guild=main, bot=False):
            return NS(id=mid, author=NS(id=uid, bot=bot), guild=guild, channel=ch,
                      type=discord.MessageType.default, created_at=dt.datetime.fromtimestamp(MON + mid * 300,
                                                                                            dt.timezone.utc))
        await c.on_message(msg(1, JUN, public))
        await c.on_message(msg(2, JUN, private))
        await c.on_message(msg(3, 999, public))                                # not staff
        await c.on_message(msg(4, JUN, public, guild=NS(id=1515668090619428917, default_role="e")))   # HQ
        a, b = crew.week_bounds(WK)
        assert teamset.count(JUN, "chats", a, b, WK) == 1
    asyncio.run(run())


def test_cog_registered_in_hq_only():
    async def run():
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.default())
        await bot.load_extension("asbot.cogs.teamsettings")
        hq = discord.Object(1515668090619428917)
        assert "team-settings" in {c.name for c in bot.tree.get_commands(guild=hq)}
        assert "team-settings" not in {c.name for c in bot.tree.get_commands()}
        for cog in list(bot.cogs):
            await bot.remove_cog(cog)
    asyncio.run(run())


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
