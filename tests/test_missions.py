"""Offline tests for step 10: missions (asbot/missions.py + cogs/missions.py), the Media desk, quiet weeks and the
Monday report roll-up (asbot/reports.py + cogs/reports.py). Nothing connects to Discord: python tests/test_missions.py"""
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

from asbot import core, crew, db, missions as ms, points, qa, reports as rp  # noqa: E402
import importlib  # noqa: E402
for _m in ("asbot.cogs.bugs", "asbot.cogs.radar"):   # their tables
    importlib.import_module(_m)
from asbot.cogs import missions as mmod, reports as rmod  # noqa: E402

KIAN = 1324764902451314698
HEAD, SUP, SUP2, A, B, C, MHEAD, MSUP, MED = 201, 202, 203, 204, 205, 206, 301, 302, 303
NOW = dt.datetime(2026, 12, 16, 12, 0, tzinfo=dt.timezone.utc).timestamp()   # Wednesday, week 51
WK = crew.this_week(NOW)
LAST = crew.prev_weeks(WK, 1)[0]
MON = crew.week_bounds(WK)[0]


def run(c):
    return asyncio.run(c)


def seat(uid, team, rank, mgr=None):
    crew.save(crew.Seat(uid, team, rank, 0, mgr, 0, NOW - 60 * 86400, "active"))


def fresh():
    crew.tables()
    ms.tables()
    rp.tables()
    qa.tables()
    points._db()
    for t in ("crew", "seat_log", "kv", "hq_work", "hq_missions", "hq_media", "hq_reports", "tickets", "qa_bugs",
              "bugs", "incidents", "duty_points", "hq_leave"):
        db.run(f"DELETE FROM {t}")
    db.kv_set("teamset_start", "2099-W01")   # days-only week rules here; team targets: tests/test_teamset.py
    seat(HEAD, "support", "head")
    seat(SUP, "support", "supervisor")
    seat(SUP2, "support", "supervisor")
    seat(A, "support", "senior", SUP)
    seat(B, "support", "junior", SUP)
    seat(C, "support", "trainee", SUP2)
    seat(MHEAD, "media", "head")
    seat(MSUP, "media", "supervisor")
    seat(MED, "media", "junior", MSUP)
    db.kv_set("hq:launched", NOW - 30 * 86400)


# ---------- gaps -> missions ----------
def test_gaps_come_from_real_work():
    fresh()
    db.run("INSERT INTO tickets(id, user_id, topic, created) VALUES(1, 9, 'game', ?)", NOW - 7 * 3600)
    db.run("INSERT INTO tickets(id, user_id, topic, created) VALUES(2, 9, 'game', ?)", NOW - 2 * 3600)   # too new
    db.run("INSERT INTO tickets(id, user_id, topic, created, first_reply) VALUES(3, 9, 'game', ?, ?)",
           NOW - 9 * 3600, NOW - 8 * 3600)                                                           # answered
    db.run("INSERT INTO qa_bugs(id, title, body, source, reporter_id, repro, created, updated, state_at) "
           "VALUES(5, 'Doors stuck', 'x', 'tester', ?, ?, ?, ?, ?)", A, f"[{B}]", NOW, NOW, NOW)
    db.run("INSERT INTO qa_bugs(id, title, body, source, state, created, updated, state_at) "
           "VALUES(6, 'Old fix', 'x', 'tester', 'fixed', ?, ?, ?)", NOW, NOW, NOW - 4 * 86400)
    db.run("INSERT INTO bugs(thread_id, reporter_id, created) VALUES(777, 9, ?)", NOW - 30 * 3600)
    db.run("INSERT INTO incidents(key, label, opened, tickets) VALUES('doors', 'plane doors', ?, '[1,2,3]')", NOW - 86400)
    with mock.patch("asbot.faq.match", return_value=None):
        keys = {g["key"]: g["kind"] for g in ms.gaps(NOW)}
    inc = db.one("SELECT id FROM incidents")["id"]
    assert keys == {"ticket:1": "ticket", "repro:5": "repro", "verify:6": "verify", "player_bug:777": "player_bug",
                    f"faq:{inc}": "faq"}, keys
    with mock.patch("asbot.faq.match", return_value={"id": 1}):
        assert not any(g["kind"] == "faq" for g in ms.gaps(NOW)), "FAQ already answers it"


def test_sync_makes_once_and_closes_when_the_gap_is_gone():
    fresh()
    g = [{"key": "ticket:1", "kind": "ticket", "title": "Ticket #1 waiting 7 h"},
         {"key": "clip:99", "kind": "clip", "title": "Clip: new A320", "link": "https://x"}]
    made, closed = ms.sync(g, NOW)
    assert len(made) == 2 and not closed
    assert ms.sync(g, NOW)[0] == [], "same gap, no second mission"
    assert {m["team"] for m in db.q("SELECT team FROM hq_missions")} == {"support", "media"}
    made, closed = ms.sync([], NOW + 60)
    assert len(closed) == 1 and ms.get(made[0] if made else 1)["status"] == "expired", "ticket answered -> closed"
    assert ms.count_open("media") == 1, "clips stay for the week"
    ms.sync([], NOW + 8 * 86400)
    assert ms.count_open("media") == 0
    assert ms.sync(g, NOW + 9 * 86400)[0] == [], "a closed gap never comes back"


def test_board_is_capped():
    fresh()
    gs = [{"key": f"ticket:{i}", "kind": "ticket", "title": f"T{i}"} for i in range(20)]
    made, _ = ms.sync(gs, NOW)
    assert len(made) == ms.settings()["max_open_per_team"] == 8


# ---------- claim, proof, approve ----------
def mk(kind="ticket", key="ticket:1"):
    return ms.add(key, kind, "A mission", at=NOW)


def test_a_claimed_mission_says_what_to_do_and_where():
    """Tester finding 2026-12-10: "I accepted a mission, where do I see it, it didn't give directions"."""
    fresh()
    db.run("INSERT INTO tickets(id, user_id, thread_id, topic, created) VALUES(7, 1, 5550001, 'help', ?)", NOW)
    db.run("INSERT INTO qa_bugs(id, title, body, source, reporter_id, repro, created, updated, state_at, thread_id) "
           "VALUES(9, 'x', 'x', 'tester', 1, '[2]', ?, ?, ?, 5550002)", NOW, NOW, NOW)
    t = ms.add("ticket:7", "ticket", "Ticket #7 waiting 17 h", at=NOW)
    r = ms.add("repro:9", "repro", "Reproduce QA-9: x", at=NOW)
    c = ms.add("clip:1", "clip", "Clip: new lights", link="https://discord.com/x", at=NOW)
    assert ms.link_of(ms.get(t)) == "<#5550001>" and ms.link_of(ms.get(r)) == "<#5550002>"
    assert "<#5550001>" in ms.howto(ms.get(t)) and "**Proof:** the ticket number" in ms.howto(ms.get(t))
    assert ms.howto(ms.get(r)).startswith("**In the game:**") and "<#5550002>" in ms.howto(ms.get(r))
    assert "https://discord.com/x" in ms.howto(ms.get(c)) and "**In the game:**" in ms.howto(ms.get(c))
    assert set(ms.HOWTO) == set(ms.KINDS), "every kind has directions"
    lost = ms.add("ticket:404", "ticket", "Ticket #404 waiting 6 h", at=NOW)
    assert ms.link_of(ms.get(lost)) is None and "{link}" not in ms.howto(ms.get(lost))
    cog = NS(dirty=lambda: None)
    said = run(mmod.Missions.claim(cog, NS(id=A), t))
    assert "Ticket #7" in said and "<#5550001>" in said and "**Proof:**" in said and "My Desk → Missions" in said
    card = mmod.Missions.desk_card(cog, A)
    assert "<#5550001>" in card.fields[0].value and "**Proof:**" in card.fields[0].value, "Yours shows the directions"


def test_claim_rules():
    fresh()
    m1 = mk()
    assert ms.claim(m1, MED, NOW) == "That mission is for another team."
    assert ms.claim(m1, 999, NOW) == "Missions are for staff with a seat."
    assert ms.claim(m1, A, NOW) is None
    assert ms.claim(m1, B, NOW) == "Someone already took that one."
    m2, m3 = mk(key="ticket:2"), mk(key="ticket:3")
    assert ms.claim(m2, A, NOW) is None
    assert "already have 2" in ms.claim(m3, A, NOW)
    db.run("INSERT INTO qa_bugs(id, title, body, source, reporter_id, repro, created, updated, state_at) "
           "VALUES(8, 'x', 'x', 'tester', ?, ?, ?, ?, ?)", A, f"[{B}]", NOW, NOW, NOW)
    seat(B, "qa", "junior")
    r = ms.add("repro:8", "repro", "Reproduce QA-8", at=NOW)
    assert "reported or already reproduced" in ms.claim(r, B, NOW)


def test_proof_approve_one_level_up():
    fresh()
    m = mk()
    ms.claim(m, A, NOW)
    assert ms.send_proof(m, B, "done it", NOW) == "That mission isn't waiting for your proof."
    assert ms.send_proof(m, A, "ok", NOW) == "Add a link or a short line about what you did."
    assert ms.send_proof(m, A, "Answered, ticket closed", NOW) is None
    seats = crew.all_seats()
    d, f = [KIAN], [1085493941853503539]
    assert ms.may_approve(SUP, A, seats, d, f) and ms.may_approve(HEAD, A, seats, d, f) and ms.may_approve(KIAN, A, seats, d, f)
    assert not ms.may_approve(A, A, seats, d, f), "never themselves"
    assert not ms.may_approve(B, A, seats, d, f), "same level"
    assert not ms.may_approve(SUP2, A, seats, d, f), "another crew's Supervisor"
    assert not ms.may_approve(MHEAD, A, seats, d, f), "another team's Head"
    assert ms.decide(m, SUP, False, "Need the ticket link", NOW) is None
    r = ms.get(m)
    assert r["status"] == "claimed" and r["note"] == "Need the ticket link" and r["claimed_at"] == NOW
    ms.send_proof(m, A, "https://discord.com/channels/1/2", NOW)
    assert ms.decide(m, SUP, True, "", NOW + 5) is None and ms.get(m)["status"] == "done"
    assert ms.decide(m, SUP, True, "", NOW + 6) == "Already decided."
    assert len(ms.done_between(NOW, NOW + 10, "support")) == 1


def test_stale_claims_go_back_on_the_board():
    fresh()
    m = mk()
    ms.claim(m, A, NOW - 49 * 3600)
    m2 = mk(key="ticket:2")
    ms.claim(m2, B, NOW - 3600)
    gone = ms.stale_claims(NOW)
    assert [r["id"] for r in gone] == [m] and ms.get(m)["status"] == "open" and ms.get(m2)["status"] == "claimed"
    assert ms.drop(m2, A) == "That isn't your mission." and ms.drop(m2, B) is None and ms.get(m2)["status"] == "open"


# ---------- cog: approve gives Miles + an active day, DMs ----------
class FakeMsg:
    def __init__(self, i):
        self.id = i


class FakeCh:
    def __init__(self, cid=500):
        self.id, self.sent = cid, []

    async def send(self, content=None, **kw):
        self.sent.append((content, kw))
        return FakeMsg(len(self.sent))

    def get_partial_message(self, mid):
        ch = self

        class P:
            async def edit(self, **kw):
                ch.sent.append(("edit", kw))
        return P()


def missions_cog():
    c = mmod.Missions.__new__(mmod.Missions)
    c.bot = NS(get_user=lambda u: None, get_cog=lambda n: None, get_guild=lambda g: NS(id=g), guild_id=1,
               get_channel=lambda cid: None)
    c.dm = mock.AsyncMock()
    return c


def test_cog_approve_pays_out():
    fresh()
    m = mk()
    ms.claim(m, A, NOW)
    ms.send_proof(m, A, "Answered it", NOW)
    c = missions_cog()
    leads = FakeCh()
    with mock.patch.object(mmod, "channel", return_value=leads), mock.patch.object(mmod, "switch", return_value=True):
        run(c.post_check(m))
        assert leads.sent and f"<@{SUP}>" == leads.sent[0][0], "pings their Supervisor"
        assert "Only someone above" in run(c.decide(NS(id=B), m, True))
        out = run(c.decide(NS(id=SUP), m, True))
    assert out.startswith("Approved")
    assert db.one("SELECT pts, kind, dept FROM duty_points WHERE ref=?", f"mission:{m}")["pts"] == 3
    assert crew.active_days(A, crew.this_week()) and crew.active_days(SUP, crew.this_week()), "both get an active day"
    c.dm.assert_awaited()


# ---------- media desk ----------
def test_media_submit_and_decide():
    fresh()
    assert ms.submit(MED, "not a link")[1] == "Paste the full link, starting with https://"
    assert ms.submit(A, "https://youtu.be/abc")[1] == "The Content desk is for the Content Team."
    rid, err = ms.submit(MED, "https://youtu.be/abc", "landing clip", NOW)
    assert err is None and ms.media(rid)["platform"] == "youtube"
    assert crew.active_days(MED, WK), "sending real work is an active day already"
    assert ms.submit(MED, "https://youtu.be/abc")[1] == "That link was already sent."
    assert ms.media_kind("youtube") == "video" and ms.media_kind("x") == "social_post"
    assert ms.platform_of("https://www.tiktok.com/@a/video/1") == "tiktok"
    assert ms.media_decide(rid, MSUP, True, "", NOW) is None and ms.media(rid)["status"] == "approved"
    assert ms.media_decide(rid, MSUP, True) == "Already decided."


def test_cog_media_approve_posts_in_socials():
    fresh()
    rid, _ = ms.submit(MED, "https://youtu.be/xyz", "", NOW)
    c = missions_cog()
    socials = FakeCh(600)
    c.media_close = mock.AsyncMock()
    with mock.patch.object(mmod, "channel", return_value=socials):
        assert "Only someone above" in run(c.media_decide(NS(id=MED), rid, True))
        out = run(c.media_decide(NS(id=MSUP), rid, True))
    assert "posted in #socials" in out and "youtu.be/xyz" in socials.sent[0][0]
    assert db.one("SELECT pts FROM duty_points WHERE ref=?", f"media:{rid}")["pts"] == 6, "video = 6 Miles"


# ---------- quiet weeks ----------
def test_quiet_week_drops_the_bar_to_two_days():
    fresh()
    a, _ = crew.week_bounds(LAST)
    for i in range(2):
        crew.work(A, "x", f"w{i}", a + i * 86400 + 3600)
    assert crew.week_status(A, LAST) == "amber"
    db.run("INSERT INTO tickets(user_id, topic, created) VALUES(9, 'game', ?)", a + 3600)
    counts = {t: ms.incoming(t, *crew.week_bounds(LAST)) for t in ("support", "qa", "media")}
    assert counts == {"support": 1, "qa": 0, "media": 0}
    assert ms.mark_quiet(LAST, counts) == ["support", "qa", "media"]
    assert crew.need_for(A, LAST) == 2 and crew.week_status(A, LAST) == "green"
    assert crew.need_for(A, WK) == 3, "only the week that was quiet"


# ---------- Monday reports ----------
def report_cog():
    c = rmod.Reports.__new__(rmod.Reports)
    chans = {}

    def ch(g, key):
        return chans.setdefault(key, FakeCh(len(chans) + 1))
    c.bot = NS(get_guild=lambda g: NS(id=g), get_channel=lambda cid: next((x for x in chans.values() if x.id == cid), None),
               get_cog=lambda n: None)
    c.dm = mock.AsyncMock()
    return c, chans, ch


def test_reports_flow_up():
    fresh()
    a, _ = crew.week_bounds(LAST)
    for i in range(3):
        crew.work(A, "x", f"a{i}", a + i * 86400)
    c, chans, ch = report_cog()
    with mock.patch.object(rmod, "channel", side_effect=ch), mock.patch.object(rmod, "switch", return_value=True),             mock.patch.object(db, "now", return_value=MON + 7 * 3600):   # a note rolls up at once (Monday 07:00)
        run(c.step(MON + 3600))
        assert not rp.rows(LAST, "crew"), "nothing before 06:00"
        run(c.step(MON + 6 * 3600))
        crew_rows = rp.rows(LAST, "crew")
        assert sorted(r["owner_id"] for r in crew_rows) == [SUP, SUP2, MSUP], "one per Supervisor with a crew"
        sup = next(r for r in crew_rows if r["owner_id"] == SUP)
        assert f"🟩 <@{A}>" in sup["body"] and f"🟥 <@{B}>" in sup["body"] and "Red flags" in sup["body"]
        team = {r["team"] for r in rp.rows(LAST, "team")}
        assert team == {"qa"}, "QA has nobody to wait for; support + media wait for notes"
        assert "nobody" not in str(chans.get("support_leads").sent[0][0] or "").lower()
        assert "only the person" in run(c.add_note(SUP2, sup["id"], "x")).lower()
        assert run(c.add_note(SUP, sup["id"], "B has exams")).startswith("Added")
        assert not rp.rows(LAST, "team", "support"), "SUP2 still writing"
        run(c.add_note(SUP2, next(r for r in crew_rows if r["owner_id"] == SUP2)["id"], "fine"))
        t = rp.rows(LAST, "team", "support")[0]
        assert t["owner_id"] == HEAD and "B has exams" in t["body"] and "fine" in t["body"]
        assert all(r["status"] == "rolled" for r in rp.rows(LAST, "crew", "support"))
        assert not rp.rows(LAST, "brief")
        run(c.step(MON + 18 * 3600))   # media's Supervisor never wrote: it rolls up anyway
        assert rp.rows(LAST, "team", "media") and not rp.rows(LAST, "brief"), "Heads still have until Tuesday"
        run(c.add_note(HEAD, t["id"], "Support is fine"))
        run(c.step(MON + 30 * 3600))
        brief = rp.rows(LAST, "brief")
    assert len(brief) == 1 and "Support is fine" in brief[0]["body"] and "**QA**" in brief[0]["body"]
    assert chans["management"].sent, "brief posted in #management"
    assert c.dm.await_count >= 1, "and DM'd to the Director"
    run(c.step(MON + 31 * 3600))
    assert len(rp.rows(LAST, "brief")) == 1, "once"


def test_no_reports_for_the_launch_week():
    fresh()
    db.kv_set("hq:launched", MON + 3600)
    c, chans, ch = report_cog()
    with mock.patch.object(rmod, "channel", side_effect=ch), mock.patch.object(rmod, "switch", return_value=True):
        run(c.step(MON + 7 * 3600))
    assert not rp.rows(LAST, "crew") and not chans


def test_wiring():
    bot = (ROOT / "bot.py").read_text(encoding="utf-8")
    assert '"asbot.cogs.missions"' in bot and '"asbot.cogs.reports"' in bot
    assert "crew_work" in core.LAUNCH_SWITCHES
    desk = (ROOT / "asbot/cogs/desk.py").read_text(encoding="utf-8")
    assert '"missions": "Missions"' in desk and "_missions_line" in desk and "need_for" in desk
    assert points.rule("mission")["pts"] == 3


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
