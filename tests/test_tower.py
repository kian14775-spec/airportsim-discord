"""Offline tests for step 7, the Control Tower (asbot/tower.py + cogs/tower.py + the guard hooks): claim lock, idle
30 min, who may act / step in, Undo rules, ban cap -> freeze + SEV-1, member reports (3 reporters = hidden + timeout,
staff subject = private DM to their lead), who gets paged per SEV, red hours, card buttons by state, and the guard
opening incidents. Nothing connects to Discord: python tests/test_tower.py"""
import asyncio
import datetime as dt
import os
import sys
import tempfile
from collections import defaultdict, deque
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ASBOT_DATA", tempfile.mkdtemp())
os.environ.setdefault("GUILD_ID", "1347984080842788914")

import discord  # noqa: E402

from asbot import crew, db, tower as tw  # noqa: E402
from asbot.cogs import guard as gmod, tower as tmod  # noqa: E402

KIAN = 1324764902451314698
OPS, SHEAD, SSUP, SSEN, SJUN, STRAIN, QAHEAD, QASEN, NOBODY = 61, 62, 63, 64, 65, 66, 67, 68, 69
NOW = dt.datetime(2026, 12, 2, 12, 0, tzinfo=dt.timezone.utc).timestamp()
MIN = 60


def seat(uid, team, rank, mgr=None, status="active"):
    crew.save(crew.Seat(uid, team, rank, 0, mgr, 0, NOW - 100 * 86400, status))


def fresh():
    crew.tables()
    tw.tables()
    for t in ("crew", "seat_log", "hq_shifts", "hq_work", "tower_incidents", "kv"):
        db.run(f"DELETE FROM {t}")
    seat(OPS, None, "ops")
    seat(SHEAD, "support", "head")
    seat(SSUP, "support", "supervisor")
    seat(SSEN, "support", "senior", SSUP)
    seat(SJUN, "support", "junior", SSUP)
    seat(STRAIN, "support", "trainee", SSUP)
    seat(QAHEAD, "qa", "head")
    seat(QASEN, "qa", "senior")


def new(kind="report", subject=900, at=NOW, extra=None):
    return tw.open_incident(kind, 1, subject, "test", extra, "Contained by the bot", at)[0]


def run(coro):
    return asyncio.run(coro)


# ---------- rules ----------
def test_same_thing_grows_one_card():
    fresh()
    a, is_new = tw.open_incident("hacked", 1, 900, "x", {"timeout": True}, "first", NOW)
    b, again = tw.open_incident("hacked", 1, 900, "x", None, "second", NOW + 5)
    c, other = tw.open_incident("hacked", 1, 901, "x", None, "other person", NOW)
    assert is_new and not again and a == b and other and c != a
    assert [t for _, t in tw.timeline(tw.get(a))] == ["Detected", "first", "second"]
    r1, _ = tw.open_incident("raid", 1, None, "wave", None, "", NOW)
    r2, n2 = tw.open_incident("raid", 1, None, "wave 2", None, "more", NOW)
    assert r1 == r2 and not n2, "an open raid grows, no second raid card"
    assert tw.get(a)["sev"] == 2 and tw.get(r1)["sev"] == 1


def test_claim_lock_and_idle():
    fresh()
    i = new()
    assert tw.claim(i, SJUN, NOW) is None
    assert tw.claim(i, SJUN, NOW) == "You have it already."
    assert tw.claim(i, SSEN, NOW) == f"<@{SJUN}> has it."
    assert tw.idle(NOW + 29 * MIN) == []
    tw.touch(i, NOW + 20 * MIN)
    assert tw.idle(NOW + 45 * MIN) == [], "pressing something resets the idle clock"
    assert tw.idle(NOW + 51 * MIN) == [i]
    inc = tw.get(i)
    assert inc["status"] == "open" and inc["claimed_by"] is None and inc["first_claim"] == NOW
    assert tw.claim(i, SSEN, NOW + 60 * MIN) is None and tw.get(i)["first_claim"] == NOW, "first claim time kept"
    assert tw.unclaim(i, SJUN, NOW) == "You don't have this one." and tw.unclaim(i, SSEN, NOW) is None


def test_who_handles_and_steps_in():
    fresh()
    seats = crew.all_seats()
    h = tw.can_handle
    assert h(SJUN, 3, seats, False) and not h(SJUN, 2, seats, False) and not h(STRAIN, 3, seats, False)
    assert h(SSEN, 1, seats, False) and h(QAHEAD, 1, seats, False) and h(OPS, 1, seats, False)
    assert not h(QASEN, 3, seats, False), "other teams' seniors don't handle incidents"
    assert h(NOBODY, 1, seats, True) and not h(NOBODY, 3, seats, False)
    i = new()
    assert tw.may_act(SJUN, tw.get(i), seats, False).startswith("Claim it first")
    tw.claim(i, SJUN, NOW)
    assert tw.may_act(SJUN, tw.get(i), seats, False) is None
    assert tw.may_act(SSEN, tw.get(i), seats, False).startswith(f"<@{SJUN}> has it")
    for boss in (SSUP, SHEAD, QAHEAD, OPS):
        assert tw.may_act(boss, tw.get(i), seats, False) is None, boss
    assert tw.may_act(KIAN, tw.get(i), seats, True) is None
    tw.resolve(i, SJUN, "done", NOW)
    assert tw.may_act(SJUN, tw.get(i), seats, False) == "This one is already resolved."
    h2 = new("hacked", 901)
    tw.claim(h2, SSEN, NOW)
    assert tw.may_act(SJUN, tw.get(h2), seats, False).startswith("SEV-1 and SEV-2")


def test_undo_rules():
    fresh()
    seats = crew.all_seats()
    honey = new("honeypot", 1)
    assert not tw.can_undo(tw.get(honey), False), "a softban has nothing to undo"
    rep = new("report", 2)
    assert not tw.can_undo(tw.get(rep), False)
    tw.set_data(rep, timeout=True)
    assert tw.can_undo(tw.get(rep), False)
    raid = new("raid", None)
    assert tw.can_undo(tw.get(raid), True) and not tw.can_undo(tw.get(raid), False)
    nuke = new("nuke", 3, extra={"roles": [], "timeout": False})
    assert not tw.can_undo(tw.get(nuke), False)
    tw.set_data(nuke, roles=[111])
    assert tw.can_undo(tw.get(nuke), False)
    assert tw.mark_undone(nuke, OPS, NOW) and not tw.mark_undone(nuke, OPS, NOW)
    assert not tw.can_undo(tw.get(nuke), False), "only once"
    assert tw.can_undo_sev1(OPS, seats, False) and tw.can_undo_sev1(KIAN, seats, True)
    assert not tw.can_undo_sev1(SHEAD, seats, False) and not tw.can_undo_sev1(SSEN, seats, False)


def test_escalate_and_resolve_counts_work():
    fresh()
    i = new()
    assert tw.escalate(i, SSEN, NOW) is None and tw.get(i)["sev"] == 2
    tw.escalate(i, SSEN, NOW)
    assert tw.escalate(i, SSEN, NOW) == "It's already SEV-1."
    assert tw.resolve(i, SSEN, "  handled it  ", NOW) and not tw.resolve(i, SSEN, "again", NOW)
    assert tw.get(i)["note"] == "handled it"
    assert db.one("SELECT COUNT(*) n FROM hq_work WHERE user_id=? AND kind='incident'", SSEN)["n"] == 1


def test_page_targets_per_sev():
    fresh()
    seats = crew.all_seats()
    assert tw.page_targets(2, seats, [KIAN], []) == [SHEAD], "nobody on duty: the Head of Support"
    assert tw.page_targets(3, seats, [KIAN], []) == []
    crew.sign_on(SSEN, NOW)
    crew.sign_on(SJUN, NOW)
    seats = crew.all_seats()
    assert tw.page_targets(2, seats, [KIAN], []) == [SSEN], "on-duty Senior+ only (not the Junior)"
    one = tw.page_targets(1, seats, [KIAN], [7])
    assert one[0] == KIAN and 7 not in one and {OPS, SHEAD, QAHEAD, SSEN} <= set(one) and SJUN not in one
    assert len(one) == len(set(one))
    assert tw.mention_targets(3, seats) == sorted([SSEN, SJUN])
    seat(SHEAD, "support", "head", status="left")
    db.run("DELETE FROM hq_shifts")
    assert tw.page_targets(2, crew.all_seats(), [KIAN], []) == [OPS], "no Head of Support: Ops"


def test_reporters_and_add_report():
    fresh()
    i = new("report", 900)
    assert tw.add_report(i, 5, 1, "l", "bad", "scam", NOW) == 1
    assert tw.add_report(i, 5, 1, "l", "bad", "again", NOW) == 1, "the same member twice counts once"
    assert tw.add_report(i, 5, 2, "l", "bad", None, NOW) == 2
    assert tw.add_report(i, 6, 3, "l2", "other", None, NOW) == 1
    assert tw.reporters(tw.get(i)) == [1, 2, 3]
    assert tw.data(tw.get(i))["messages"]["5"]["why"] == ["scam"]


def test_red_hours_and_digest():
    assert tw.red_hours([1] * 24) == "none"
    assert tw.red_hours([0] * 24).startswith("every hour")
    cov = [1] * 24
    for h in (2, 3, 4, 5, 14, 23):
        cov[h] = 0
    assert tw.red_hours(cov) == "02-06, 14, 23 UTC"
    fresh()
    assert tw.digest(NOW) is None
    new("raid", None, at=NOW - 3 * 3600)
    new("report", 5)
    assert tw.digest(NOW) == "2 open (1 SEV-1). The oldest is 3 hours old."


def test_yesterday_numbers():
    fresh()
    y0 = NOW - 86400
    a = new("report", 1, at=y0)
    tw.claim(a, SJUN, y0 + 10 * MIN)
    tw.resolve(a, SJUN, "ok", y0 + 20 * MIN)
    new("raid", None, at=y0 + 60)
    new("report", 2, at=NOW)          # today: not counted
    with mock.patch.object(tw, "day", side_effect=tw.day):
        tw.note_noise(y0)
        tw.note_noise(y0)
    y = tw.yesterday(NOW)
    assert (y["incidents"], y["resolved"], y["sev1"], y["claim_min"], y["noise"]) == (2, 1, 1, 10, 2)


# ---------- the cog ----------
class FakeUser:
    def __init__(self, uid):
        self.id, self.sent = uid, []

    async def send(self, **kw):
        self.sent.append(kw)


class FakeBot:
    def __init__(self):
        self.users, self.cogs, self.guilds = {}, {}, {}

    def get_user(self, uid):
        return self.users.setdefault(uid, FakeUser(uid))

    async def fetch_user(self, uid):
        return self.get_user(uid)

    def get_cog(self, name):
        return self.cogs.get(name)

    def get_guild(self, gid):
        return self.guilds.get(gid)


def tower_cog(bot=None):
    cog = tmod.Tower.__new__(tmod.Tower)
    cog.bot = bot or FakeBot()
    cog.reports = defaultdict(deque)
    return cog


class FakeGuild:
    def __init__(self, gid=1):
        self.id, self.bans, self.members = gid, [], {}

    async def ban(self, who, **kw):
        self.bans.append(who.id)

    def get_member(self, uid):
        return self.members.get(uid)


def test_ban_cap_freezes_and_opens_sev1():
    fresh()
    bot = FakeBot()
    g = FakeGuild()
    bot.guilds[1] = g
    cog = tower_cog(bot)
    ids = []
    for n in range(6):
        i = new("report", 1000 + n)
        tw.claim(i, SSEN, db.now())
        ids.append(i)
    with mock.patch.object(tmod.timeline, "add"):
        for i in ids[:5]:
            assert run(cog.ban(FakeUser(SSEN), i, "spam")) == "Banned. Resolve the card when you're done."
        msg = run(cog.ban(FakeUser(SSEN), ids[5], "spam"))
    assert msg.startswith("Stopped") and len(g.bans) == 5 and tw.frozen(SSEN, db.now())
    spree = tw.live("ban_spree", SSEN)
    assert spree and spree["sev"] == 1
    assert bot.users[KIAN].sent and "SEV-1" in bot.users[KIAN].sent[0]["content"], "Kian paged"
    assert tw.can_undo(spree, False)
    tw.claim(spree["id"], SHEAD, db.now())
    assert run(cog.undo(FakeUser(SHEAD), spree["id"])).startswith("Giving roles back or unfreezing")
    assert run(cog.undo(FakeUser(OPS), spree["id"])) == "Unfrozen." and not tw.frozen(SSEN, db.now())


class FakeMember:
    def __init__(self, uid, staff=False):
        self.id, self.bot, self.timeouts = uid, False, []
        self.guild_permissions = NS(administrator=staff)
        self.roles, self.mention = [], f"<@{uid}>"

    def is_timed_out(self):
        return bool(self.timeouts)

    async def timeout(self, until, reason=None):
        self.timeouts.append(until)


class FakeMessage:
    def __init__(self, mid, author, guild):
        self.id, self.author, self.guild, self.content = mid, author, guild, "free robux here"
        self.jump_url = f"https://discord.com/channels/1/2/{mid}"
        self.channel = NS(mention="#chat")
        self.deleted = False

    async def delete(self):
        self.deleted = True


def test_three_reporters_hide_and_timeout():
    fresh()
    bot = FakeBot()
    g = FakeGuild()
    author = FakeMember(900)
    g.members[900] = author
    m = FakeMessage(77, author, g)
    cog = tower_cog(bot)
    with mock.patch.object(tmod, "is_staff", return_value=False), mock.patch.object(tmod.timeline, "add"):
        for r in (1, 2):
            run(cog.report(FakeUser(r), m, "scam"))
        assert not m.deleted
        run(cog.report(FakeUser(2), m, "again"))
        assert not m.deleted, "the same reporter twice doesn't count"
        run(cog.report(FakeUser(3), m, None))
    inc = tw.live("report", 900)
    assert m.deleted and author.timeouts and tw.data(inc)["timeout"] and tw.data(inc)["hidden"] == [77]
    assert bot.users[900].sent, "the author is told"
    assert tw.can_undo(inc, False)


def test_report_rate_limit():
    cog = tower_cog()
    assert not any(cog.too_many(5) for _ in range(5))
    assert cog.too_many(5)


def test_staff_subject_goes_privately_to_their_lead():
    fresh()
    bot = FakeBot()
    g = FakeGuild()
    cog = tower_cog(bot)
    m = FakeMessage(78, FakeMember(SJUN), g)
    with mock.patch.object(tmod, "is_staff", return_value=False):
        msg = run(cog.report(FakeUser(1), m, "rude"))
    assert msg == "Thanks. It goes privately to their lead."
    assert bot.users[SSUP].sent and tw.open_list() == [], "their Supervisor gets a DM, no public card"


def ids(view):
    return [c.custom_id.split(":")[2] for c in view.children]


def test_buttons_by_state():
    fresh()
    i = new("report", 900)
    assert ids(tmod.incident_view(tw.get(i))) == ["claim", "esc", "help"]
    tw.claim(i, SJUN, NOW)
    assert ids(tmod.incident_view(tw.get(i))) == ["ban", "resolve", "esc", "help"]
    tw.set_data(i, timeout=True)
    assert ids(tmod.incident_view(tw.get(i))) == ["undo", "ban", "resolve", "esc", "help"]
    r = new("raid", None)
    tw.claim(r, SSEN, NOW)
    assert ids(tmod.incident_view(tw.get(r), lockdown_on=True)) == ["undo", "kick", "resolve", "help"], "SEV-1: no Escalate"
    assert tmod.incident_view(tw.get(r), True).children[0].item.label == "End lockdown"
    tw.resolve(i, SJUN, "ok", NOW)
    assert ids(tmod.incident_view(tw.get(i))) == []
    card = tmod.incident_card(tw.get(i))
    assert card.title == "Solved: Member report, SEV-3 (small)"      # the number comes with its meaning


def test_button_ids_round_trip():
    b = tmod.TowerButton("claim", 12)
    assert b.item.custom_id == "asbot:tower:claim:12"
    import re
    assert re.fullmatch(tmod.TowerButton.__discord_ui_compiled_template__, "asbot:tower:resolve:3")


# ---------- guard hooks ----------
class FakeTower:
    def __init__(self):
        self.raised = []

    async def raise_(self, kind, g, subject, summary, first, extra=None):
        self.raised.append((kind, subject, extra))

    async def refresh(self, iid):
        pass


def guard_cog(bot):
    cog = gmod.Guard.__new__(gmod.Guard)
    cog.bot = bot
    return cog


def test_guard_tower_switch():
    bot = FakeBot()
    gc = guard_cog(bot)
    assert run(gc.tower("raid", None, None, "x", "y")) is False, "no Tower cog: the old #alerts path"
    bot.cogs["Tower"] = FakeTower()

    with mock.patch.object(gmod, "switch", return_value=False):
        assert run(gc.tower("raid", None, None, "x", "y")) is False
    with mock.patch.object(gmod, "switch", return_value=True):
        assert run(gc.tower("raid", None, None, "x", "y")) is True
    assert len(bot.cogs["Tower"].raised) == 2


def test_guard_contain_opens_staff_nuke():
    fresh()
    bot = FakeBot()
    t = FakeTower()
    bot.cogs["Tower"] = t
    gc = guard_cog(bot)
    member = FakeMember(SSEN)
    member.top_role, member.roles = 1, []
    g = FakeGuild()
    g.members[SSEN] = member
    g.me, g.owner, g.owner_id, g.name = NS(top_role=5), None, 99, "AS"
    with mock.patch.object(gmod, "log_staff", new=mock.AsyncMock()) as ls, \
            mock.patch.object(gmod, "alert_ping", return_value=("", None)), \
            mock.patch.object(gmod, "log_card", return_value=None), \
            mock.patch.object(gmod, "is_staff", return_value=False),             mock.patch.object(gmod, "switch", return_value=False):
        run(gc.contain(g, SSEN, "5 bans in 10 s"))
        run(gc.contain(g, 4242, "a stranger"))
    assert [r[0] for r in t.raised] == ["staff_nuke", "nuke"]
    assert t.raised[0][2] == {"roles": [], "timeout": True} and t.raised[1][2] == {"roles": [], "timeout": False}
    assert ls.await_count == 2, "tower_only off: main #alerts still gets the card"


def test_honeypot_warning_posted_once():
    fresh()
    bot = FakeBot()
    bot.guilds[int(os.environ["GUILD_ID"])] = FakeGuild(int(os.environ["GUILD_ID"]))
    cog = tower_cog(bot)
    pot = NS(id=4321)
    posted = []

    async def post(name, ch, view):
        posted.append(name)
        db.set_panel(name, ch.id, 99)
        return NS(id=99)

    with mock.patch.object(tmod, "channel", return_value=pot), mock.patch.object(tmod.cards, "post_card", post), \
            mock.patch.object(tmod.cards, "pin_quietly", new=mock.AsyncMock()):
        run(cog.honeypot_card())
        run(cog.honeypot_card())
    assert posted == ["honeypot_warning"]
    with mock.patch.object(tmod, "channel", return_value=None):
        run(cog.honeypot_card())   # no channel yet: nothing happens


def test_wiring():
    assert '"asbot.cogs.tower"' in (ROOT / "bot.py").read_text(encoding="utf-8")
    assert "@guarded" in (ROOT / "asbot/cogs/tower.py").read_text(encoding="utf-8")
    assert tw.settings()["bans_per_hour"] == 5 and tw.settings()["idle_min"] == 30
    from asbot.core import cfg
    assert cfg()["hq"]["tower_only"] is True        # on early 2026-12-05 (staff work moved to Staff HQ)
    g = (ROOT / "asbot/cogs/guard.py").read_text(encoding="utf-8")
    for hook in ('self.tower("hacked"', 'self.tower("raid"', '"staff_nuke" if staffish', "tw.note_noise("):
        assert hook in g, hook
    assert discord.ButtonStyle.danger == tmod.TowerButton.LOOK["ban"][1]


def test_solved_cards_shrink_then_leave():
    fresh()
    iid = new()
    db.run("UPDATE tower_incidents SET ch_id=5, msg_id=6 WHERE id=?", iid)
    assert tw.resolve(iid, SSEN, "timed out 1h", NOW)
    card = tmod.incident_card(tw.get(iid))
    assert "Solved" in card.title and "/records" in card.description and not card.fields, "one line"
    c = tmod.Tower.__new__(tmod.Tower)
    msg = NS(delete=mock.AsyncMock())
    c.bot = NS(get_channel=lambda i: NS(get_partial_message=lambda m: msg))
    assert run(c.tidy(NOW + 300)) == 0, "stays 10 minutes"
    assert run(c.tidy(NOW + 601)) == 1
    msg.delete.assert_awaited()
    assert tw.get(iid)["msg_id"] is None and tw.get(iid)["status"] == "resolved", "the record stays"
    assert run(c.tidy(NOW + 900)) == 0


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
