"""Offline tests for step 6d (asbot/hiring.py + cogs/hiring.py): who can apply (and the date they can if not), one
application at a time, the blind review (votes, No needs a reason, I know them), the ranking, the shortlist cap,
hire = a Trainee seat, not this time = a kind DM with the date, answer the rest, nobody ghosted (daily reminders,
day 10 = Kian), the 90-day delete, the round card buttons and the HQ join sync. Nothing connects to Discord:
python tests/test_hiring.py"""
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

import discord  # noqa: E402
import yaml  # noqa: E402

from asbot import crew, db, hiring as hr  # noqa: E402
from asbot.cogs import hiring as hmod, hq as hqmod  # noqa: E402

KIAN = 1324764902451314698
HEAD, SUP, SEN, OTHERHEAD, OPS = 61, 62, 63, 64, 65
A1, A2, A3, A4 = 101, 102, 103, 104
NOW = dt.datetime(2026, 12, 4, 12, 0, tzinfo=dt.timezone.utc).timestamp()
DAY = 86400
OLD = NOW - 400 * DAY            # an old Discord account / long in the server


def seat(uid, team, rank, mgr=None, status="active"):
    crew.save(crew.Seat(uid, team, rank, 0, mgr, 0, NOW - 100 * DAY, status))


def link(uid, rbx=None):
    db.run("INSERT OR REPLACE INTO links VALUES(?,?,?,?)", uid, rbx or uid * 10, f"rbx{uid}", NOW)


def fresh():
    crew.tables()
    hr.tables()
    db.conn().executescript("CREATE TABLE IF NOT EXISTS strikes (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                            "user_id INTEGER NOT NULL, reason TEXT NOT NULL, by_id INTEGER NOT NULL, created REAL NOT NULL,"
                            " removed INTEGER NOT NULL DEFAULT 0)")
    for t in ("crew", "seat_log", "hq_rounds", "hq_apps", "hq_votes", "kv", "links", "strikes", "hq_work"):
        db.run(f"DELETE FROM {t}")
    seat(HEAD, "qa", "head")
    seat(SUP, "qa", "supervisor")
    seat(SEN, "qa", "senior", SUP)
    seat(OTHERHEAD, "support", "head")
    for u in (A1, A2, A3, A4):
        link(u)


def open_qa(seats=2, days=7, at=NOW):
    err, rid = hr.open_round("qa", seats, days, HEAD, at)
    assert err is None, err
    return rid


def apply(uid, rid, at=NOW):
    assert hr.check(uid, rid, OLD, OLD, at) is None, hr.check(uid, rid, OLD, OLD, at)
    return hr.add_app(rid, uid, [("Your time zone", "UTC+2"), ("Why?", "I love planes")],
                      hr.facts(uid, OLD, OLD, at), at)


# ---------- rules ----------
def test_open_round_rules():
    fresh()
    assert hr.open_round("qa", 0, 7, HEAD, NOW)[0].startswith("Seats: 1 to")
    assert hr.open_round("qa", 2, 15, HEAD, NOW)[0].startswith("A round is open for 1 to 14")
    rid = open_qa()
    assert hr.open_round("qa", 1, 3, HEAD, NOW)[0].startswith("This team already has a hiring round open")
    assert hr.open_round("support", 1, 3, OTHERHEAD, NOW)[0] is None, "two teams can hire at once"
    seats = crew.all_seats()
    assert hr.can_run(HEAD, "qa", seats, False) and not hr.can_run(OTHERHEAD, "qa", seats, False)
    assert not hr.can_run(SUP, "qa", seats, False) and hr.can_review(SUP, "qa", seats, False)
    assert not hr.can_review(SEN, "qa", seats, False) and hr.can_run(KIAN, "qa", seats, True)
    seat(OPS, None, "ops")
    assert hr.can_run(OPS, "qa", crew.all_seats(), False)
    assert hr.get_round(rid)["closes"] == NOW + 7 * DAY


def test_who_can_apply_and_when():
    fresh()
    rid = open_qa()
    ok = lambda uid, joined=OLD, created=OLD, at=NOW: hr.check(uid, rid, joined, created, at)  # noqa: E731
    assert ok(A1) is None
    assert "14 days in this server" in ok(A1, joined=NOW - 3 * DAY) and "<t:" in ok(A1, joined=NOW - 3 * DAY)
    assert "account needs to be 90 days" in ok(A1, created=NOW - 10 * DAY)
    assert "Link your Roblox" in ok(999)
    assert ok(SEN).startswith("You're already staff")
    db.run("INSERT INTO strikes(user_id, reason, by_id, created) VALUES(?,?,?,?)", A2, "spam", 1, NOW - 20 * DAY)
    assert "strike in the last 60 days" in ok(A2)
    db.run("UPDATE strikes SET removed=1 WHERE user_id=?", A2)
    assert ok(A2) is None, "a removed strike doesn't count"
    db.run("INSERT INTO seat_log(user_id, by_id, what, reason, at) VALUES(?,?,?,?,?)", A3, HEAD,
           "QA Junior -> removed", "leaked a test build", NOW - 30 * DAY)
    assert "removed from staff" in ok(A3)
    db.run("UPDATE seat_log SET reason='Resigned: school' WHERE user_id=?", A3)
    assert ok(A3) is None, "people who resigned may apply (or /rejoin)"
    apply(A1, rid)
    assert "already have an application waiting" in ok(A1)
    link(A4, rbx=A1 * 10)
    assert "That Roblox account is already in a hiring round" in ok(A4)
    hr.close_round(rid, NOW + DAY)
    assert "This round is closed" in ok(A2)


def test_cooldown_after_a_no_and_the_cap():
    fresh()
    rid = open_qa()
    aid = apply(A1, rid)
    assert hr.decide(aid, "declined", HEAD, "write more", NOW) and not hr.decide(aid, "hired", HEAD, None, NOW)
    rid2 = hr.open_round("support", 1, 7, OTHERHEAD, NOW)[1]
    assert "You can apply again from" in hr.check(A1, rid2, OLD, OLD, NOW + 5 * DAY)
    assert hr.check(A1, rid2, OLD, OLD, NOW + 31 * DAY) is None or "closed" in hr.check(A1, rid2, OLD, OLD,
                                                                                         NOW + 31 * DAY)
    with mock.patch.object(hr, "settings", return_value={**hr.settings(), "cap": 1}):
        assert "This round is full" in hr.check(A2, rid, OLD, OLD, NOW)


def test_blind_numbers_and_facts():
    fresh()
    rid = open_qa()
    a, b = apply(A1, rid), apply(A2, rid)
    assert (hr.get_app(a)["no"], hr.get_app(b)["no"]) == (1, 2)
    txt = hr.facts_text(hr.facts(A1, OLD, OLD, NOW))
    assert "400 days" in txt and "rbx" not in txt and str(A1) not in txt, "no name, no id"


def test_votes_and_ranking():
    fresh()
    rid = open_qa()
    a, b, c = apply(A1, rid), apply(A2, rid), apply(A3, rid)
    assert hr.vote(a, A1, "yes", None, NOW) == "You can't vote on your own application."
    assert hr.vote(a, HEAD, "no", "", NOW) == "A No needs one line: why?"
    assert hr.vote(a, HEAD, "no", "too short", NOW) is None and hr.vote(a, HEAD, "yes", None, NOW) is None, \
        "changing your vote updates it"
    assert len(hr.votes(a)) == 1 and hr.score(a) == (2.0, 1)
    hr.vote(a, SUP, "maybe", None, NOW)
    hr.vote(b, HEAD, "yes", None, NOW)
    hr.vote(b, SUP, "yes", None, NOW)
    hr.vote(c, HEAD, "know", None, NOW)
    assert hr.score(c) == (None, 0), "I know them = stepped aside"
    assert [x["id"] for x in hr.ranking(rid)] == [b, a, c]
    assert hr.tally(a).splitlines() == ["Yes: **1**", "Maybe: **1**"]
    assert hr.next_to_review(rid, SUP)["id"] == c and hr.left_to_review(rid, SUP) == 1
    assert hr.next_to_review(rid, HEAD) is None
    assert any(w["kind"] == "hiring_vote" for w in db.q("SELECT kind FROM hq_work WHERE user_id=?", SUP)), \
        "a review counts as a day of real work"


def test_shortlist_and_hire_limits():
    fresh()
    rid = open_qa(seats=1)
    ids = [apply(u, rid) for u in (A1, A2, A3)]
    assert "opens when the round closes" in hr.shortlist(ids[0], True)
    hr.close_round(rid, NOW + DAY)
    assert hr.can_hire(ids[0], False).startswith("Shortlist them first")
    assert hr.shortlist(ids[0], True) is None and hr.shortlist(ids[1], True) is None
    assert "The shortlist is full (2" in hr.shortlist(ids[2], True)
    assert hr.shortlist(ids[1], False) is None and hr.get_app(ids[1])["state"] == "review"
    assert hr.can_hire(ids[0], False) is None
    hr.decide(ids[0], "hired", HEAD, None, NOW)
    hr.shortlist(ids[1], True)
    assert "All 1 seats are filled" in hr.can_hire(ids[1], False) and hr.can_hire(ids[1], True) is None


def test_nobody_is_ghosted():
    fresh()
    rid = open_qa()
    a, b = apply(A1, rid), apply(A2, rid)
    hr.close_round(rid, NOW)
    assert hr.reminders(NOW + 3600) == [], "not on the day it closes"
    (r, waiting, kian), = hr.reminders(NOW + 2 * DAY)
    assert r["id"] == rid and waiting == 2 and not kian
    assert hr.reminders(NOW + 10 * DAY)[0][2], "day 10 = Kian too"
    hr.decide(a, "hired", HEAD, None, NOW)
    hr.decide(b, "declined", HEAD, None, NOW)
    assert hr.reminders(NOW + 10 * DAY) == [] and hr.maybe_done(rid) and hr.get_round(rid)["state"] == "done"


def test_purge_after_90_days():
    fresh()
    rid = open_qa()
    a = apply(A1, rid)
    hr.vote(a, HEAD, "yes", None, NOW)
    hr.close_round(rid, NOW)
    assert hr.purge(NOW + 89 * DAY) == 0
    assert hr.purge(NOW + 91 * DAY) == 1 and hr.get_app(a) is None and hr.votes(a) == []
    assert hr.get_round(rid)["state"] == "purged"


def test_status_texts():
    fresh()
    rid = open_qa()
    assert "no application" in hr.status_text(None, None)
    a = apply(A1, rid)
    r = hr.get_round(rid)
    assert "being reviewed" in hr.status_text(hr.get_app(a), r)
    hr.close_round(rid, NOW + DAY)
    r = hr.get_round(rid)
    assert "deciding" in hr.status_text(hr.get_app(a), r)
    hr.shortlist(a, True)
    assert "shortlist" in hr.status_text(hr.get_app(a), r)
    hr.decide(a, "declined", HEAD, "more detail please", NOW + 2 * DAY)
    t = hr.status_text(hr.get_app(a), r)
    assert "not this time" in t and "more detail please" in t and f"<t:{int(NOW + 32 * DAY)}:D>" in t


def test_digest_for_kian():
    fresh()
    assert hr.digest(NOW) is None
    rid = open_qa()
    apply(A1, rid)
    assert hr.digest(NOW) == "QA open (1 applied)"


# ---------- the cog ----------
def make_cog(hqc=None):
    with mock.patch.object(hmod.Hiring, "__init__", lambda self, bot: None):
        c = hmod.Hiring(None)
    c.drafts = {}
    c.bot = NS(get_cog=lambda n: hqc if n == "HQ" else None, get_guild=lambda g: None, get_user=lambda u: None,
               fetch_user=mock.AsyncMock(side_effect=lambda u: NS(id=u, bot=False, mention=f"<@{u}>")),
               get_channel=lambda i: None)
    c.dm = mock.AsyncMock(return_value=True)
    c.hq_log = mock.AsyncMock()
    c.hq = lambda: None
    c.main = lambda: None
    return c


def fake_hq():
    me = NS(bot=NS(get_cog=lambda n: None), sync_roles=mock.AsyncMock(), sync_access=mock.AsyncMock(),
            rehome_crew=mock.AsyncMock(), hq=lambda: None, dm=mock.AsyncMock(), hq_log=mock.AsyncMock(),
            pass_raise=mock.AsyncMock())
    me.set_seat = lambda *a, **k: hqmod.HQ.set_seat(me, *a, **k)
    return me


def test_open_posts_the_cards():
    fresh()
    c = make_cog()
    sent = []
    chan = NS(id=900, mention="<#900>", send=mock.AsyncMock(
        side_effect=lambda *a, **kw: sent.append({"text": a[0] if a else None, **kw}) or NS(id=len(sent))))
    c.ensure_channel = mock.AsyncMock(return_value=chan)
    c.hq = lambda: NS(id=5)
    with mock.patch.object(hmod, "role", return_value=None), \
            mock.patch.object(hmod, "channel", side_effect=lambda g, k: chan):
        assert "round is opened by the Head of" in asyncio.run(c.open(NS(id=SEN), "qa", 2, 7))
        out = asyncio.run(c.open(NS(id=HEAD), "qa", 2, 7))
    n = 3 if hmod.hset().get("announce", True) else 2   # the #announcements line can be switched off (config hq.hiring.announce)
    assert out.startswith("Open: **QA**") and len(sent) == n, "member card (+ announcement) + round card"
    ids = [x.custom_id for x in sent[0]["view"].children]
    r = hr.open_rounds()[0]
    assert ids == [f"asbot:hire:apply:{r['id']}", "asbot:hire:info:qa", "asbot:hire:mine"]
    assert "Robux" not in sent[0]["embed"].description or "no Robux" in sent[0]["embed"].description, \
        "never promise prizes"
    assert [x.split(":")[3] for x in ids_of(sent[-1]["view"])] == ["review", "close", "help"]
    assert r["post_msg"] and r["card_msg"]


def ids_of(view) -> list[str]:
    return [i.custom_id for i in view.walk_children() if (getattr(i, "custom_id", "") or "").startswith("asbot:hire:")
            and ":full:" not in i.custom_id]


def text_of(view) -> str:
    return " ".join(getattr(i, "content", "") or "" for i in view.walk_children()).strip()


def test_round_view_by_state():
    fresh()
    rid = open_qa()
    acts = lambda: [x.split(":")[3] for x in ids_of(hmod.round_card(hr.get_round(rid)))]  # noqa: E731
    assert acts() == ["review", "close", "help"]
    hr.close_round(rid, NOW)
    assert acts() == ["review", "rank", "rest", "help"]
    hr.set_round(rid, state="done")
    assert acts() == []


def test_decide_view_by_state():
    fresh()
    rid = open_qa()
    aid = apply(A1, rid)
    acts = lambda: [x.split(":")[2:4] for x in ids_of(hmod.decide_view(hr.get_app(aid), hr.get_round(rid)))]  # noqa: E731
    assert acts() == [["d", "short"], ["d", "no"], ["r", "rank"]]
    hr.close_round(rid, NOW)
    hr.shortlist(aid, True)
    assert [a[1] for a in acts()] == ["talk", "hire", "no", "unshort", "rank"]
    card = text_of(hmod.vote_view(hr.get_app(aid), hr.get_round(rid), 3))
    assert "Applicant #1" in card and str(A1) not in card and "Blind review" in card, "blind"
    assert "Quick read" in card and "Clean record" in card
    card = text_of(hmod.decide_view(hr.get_app(aid), hr.get_round(rid)))
    assert f"<@{A1}>" in card and "Votes" in card


def test_long_application_fits_one_card():
    fresh()
    rid = open_qa()
    long = ("I test every update on PC and phone and write down the steps. " * 12).strip()
    aid = hr.add_app(rid, A1, [(f"Question {i}", long) for i in range(9)], hr.facts(A1, OLD, OLD, NOW), NOW)
    v = hmod.decide_view(hr.get_app(aid), hr.get_round(rid))
    assert len(text_of(v)) < 4000, "Components V2: 4000 characters per message"
    assert any((getattr(i, "custom_id", "") or "").startswith("asbot:hire:full:") for i in v.walk_children())
    short = hr.add_app(rid, A2, [("a", "yes"), ("b", "ok"), ("c", "ok")], hr.facts(A2, OLD, OLD, NOW), NOW)
    assert "3 very short answers" in text_of(hmod.vote_view(hr.get_app(short), hr.get_round(rid), 1))


def test_done_round_card_is_removed():
    fresh()
    c = make_cog(fake_hq())
    rid = open_qa()
    hr.set_round(rid, card_ch=5, card_msg=6, state="done")
    msg = NS(delete=mock.AsyncMock(), edit=mock.AsyncMock())
    c.bot = NS(get_channel=lambda i: NS(get_partial_message=lambda m: msg))
    c.hq_log = mock.AsyncMock()
    asyncio.run(c.refresh_round(rid))
    msg.delete.assert_awaited()
    msg.edit.assert_not_awaited()
    assert hr.get_round(rid)["card_msg"] is None and "/records" in c.hq_log.call_args.args[0]


def test_hire_gives_a_trainee_seat():
    fresh()
    c = make_cog(fake_hq())
    rid = open_qa()
    aid = apply(A1, rid)
    hr.close_round(rid, NOW)
    assert asyncio.run(c.hire(NS(id=HEAD), aid)).startswith("Shortlist them first")
    hr.shortlist(aid, True)
    assert asyncio.run(c.hire(NS(id=OTHERHEAD), aid)) == "Decisions are for the team's Head (and Kian)."
    assert crew.get(A1) is None
    out = asyncio.run(c.hire(NS(id=HEAD), aid))
    s = crew.get(A1)
    assert s and s.status == "active" and (s.team, s.rank) == ("qa", "trainee"), out
    assert hr.get_app(aid)["state"] == "hired" and "Trainee" in out
    assert c.dm.call_args.args[0] == A1 and "hired" in c.dm.call_args.kwargs["embed"].title
    assert hr.get_round(rid)["state"] == "done", "everyone answered"


def test_not_this_time_and_the_rest():
    fresh()
    c = make_cog(fake_hq())
    rid = open_qa()
    a, b, d = apply(A1, rid), apply(A2, rid), apply(A3, rid)
    hr.close_round(rid, NOW)
    hr.shortlist(a, True)
    out = asyncio.run(c.decline(NS(id=HEAD), a, "add more detail"))
    assert out == "Saved. They got a kind DM with your feedback."
    e = c.dm.call_args.kwargs["embed"]
    assert c.dm.call_args.args[0] == A1 and "add more detail" in e.description and "apply again from" in e.description
    assert asyncio.run(c.decline(NS(id=HEAD), a, None)) == "This application is already answered."
    rest = [x["id"] for x in hr.the_rest(rid)]
    assert rest == [b, d]
    for x in rest:
        assert asyncio.run(c.decline(NS(id=HEAD), x, None, quiet=True)) is True
    assert hr.get_round(rid)["state"] == "done"


def test_review_flow_edits_to_the_next_one():
    fresh()
    c = make_cog()
    rid = open_qa()
    a, b = apply(A1, rid), apply(A2, rid)
    edits = []

    async def edit(**kw):
        edits.append(kw)
    i = NS(user=NS(id=SUP), response=NS(edit_message=edit, send_message=mock.AsyncMock()))
    asyncio.run(c.cast(i, a, "yes", None))
    assert "Applicant #2" in text_of(edits[-1]["view"]) and "**1** left" in text_of(edits[-1]["view"])
    asyncio.run(c.cast(i, b, "no", "copied answers"))
    assert text_of(edits[-1]["view"]).startswith("You've reviewed every application")
    j = NS(user=NS(id=SEN), response=NS(edit_message=edit, send_message=mock.AsyncMock()))
    asyncio.run(c.cast(j, a, "yes", None))
    assert "Supervisors and Head" in j.response.send_message.call_args.args[0], "Seniors don't review"


def test_apply_two_pages_and_receipt():
    fresh()
    c = make_cog()
    c.joined = lambda u: OLD
    c.refresh_round = mock.AsyncMock()
    rid = open_qa(at=db.now())       # the form checks the real clock: a round from the fixed NOW closed on 11 Dec
    user = NS(id=A1, created_at=dt.datetime.fromtimestamp(OLD, dt.timezone.utc))
    mk = lambda: NS(user=user, response=NS(send_message=mock.AsyncMock(), defer=mock.AsyncMock(),  # noqa: E731
                                           send_modal=mock.AsyncMock()), followup=NS(send=mock.AsyncMock()))
    i = mk()
    asyncio.run(c.apply_start(i, rid))
    modal = i.response.send_modal.call_args.args[0]
    assert modal.title == "Apply: QA (1/2)" and len(modal.children) == 5
    i = mk()
    asyncio.run(c.submit(i, rid, [("Q", "A")], 2))
    assert "page 1 got lost" in i.response.send_message.call_args.args[0], "bot restarted between the pages"
    c.drafts[(A1, rid)] = [("Your time zone", "UTC+2")]
    i = mk()
    asyncio.run(c.submit(i, rid, [("Write a bug report", "steps...")], 2))
    a = hr.latest_app(A1)
    assert [q for q, _ in hr.answers(a)] == ["Your time zone", "Write a bug report"] and a["no"] == 1
    assert i.followup.send.call_args.args[0].startswith("Sent!") and c.dm.call_args.args[0] == A1
    i = mk()
    asyncio.run(c.apply_start(i, rid))
    assert "already have an application" in i.response.send_message.call_args.args[0]


def test_the_bot_can_stand_in_for_an_applicant_who_is_away():
    """Test week 2026-12-10: the tester who had to apply was at school, so nobody could test review > hire."""
    fresh()
    c = make_cog()
    c.refresh_round = mock.AsyncMock()
    assert "No Support round is open" in asyncio.run(c.stand_in_apply(777, "support"))
    err, rid = hr.open_round("support", 1, 1, HEAD, db.now())
    assert err is None
    them = NS(id=777, joined_at=None, created_at=NS(timestamp=lambda: db.now() - 400 * 86400))
    c.main = lambda: NS(id=1, get_member=lambda u: them if u == 777 else None)
    assert "isn't in the main server" in asyncio.run(c.stand_in_apply(778, "support"))
    said = asyncio.run(c.stand_in_apply(777, "support"))
    assert "Applied for <@777>" in said and "The normal check would have said" in said, said
    a = hr.latest_app(777)
    assert a["round_id"] == rid and a["state"] == "review" and db.kv_get(f"standin:{a['id']}")
    assert hr.answers(a) and all(v.startswith("(Test)") for _, v in hr.answers(a)), "every form question has an answer"
    assert "already has an application" in asyncio.run(c.stand_in_apply(777, "support"))
    c.refresh_round.assert_awaited_once()


def test_the_interview_stays_in_staff_hq():
    """Kian, test week: the Head had to jump to a thread in the main server. Now the bot DMs the questions (a form)
    and the answers land in a thread under the round card in Staff HQ."""
    fresh()
    c = make_cog()
    c.refresh_round = mock.AsyncMock()
    rid = open_qa()
    aid, sid = apply(A1, rid), apply(A2, rid)
    hr.close_round(rid, NOW)
    hr.shortlist(aid, True), hr.shortlist(sid, True)
    posts = []
    th = NS(id=555, mention="<#555>", send=mock.AsyncMock(side_effect=lambda *a, **k: posts.append((a, k))))
    lead = mock.Mock(spec=discord.TextChannel)
    lead.create_thread, lead.mention = mock.AsyncMock(return_value=th), "<#9>"
    hr.set_round(rid, card_ch=9)
    c.hq = lambda: NS(get_channel=lambda i: lead)
    c.bot.get_user = lambda u: NS(id=u, name="pat", display_name="Pat")
    c.bot.get_channel = lambda i: th
    c.dm = mock.AsyncMock(return_value=False)
    assert "DMs are closed" in asyncio.run(c.interview(NS(id=HEAD), aid))
    assert hr.get_app(aid)["state"] == "short" and not lead.create_thread.called, "no thread for someone I can't reach"
    c.dm = mock.AsyncMock(return_value=True)
    out = asyncio.run(c.interview(NS(id=HEAD), aid))
    a = hr.get_app(aid)
    assert "<#555>" in out and "by DM" in out and a["state"] == "interview" and a["thread_id"] == 555
    dm = c.dm.call_args.kwargs
    assert "Answer the questions" in dm["embed"].description and "48 hours" in dm["embed"].description
    assert [i.custom_id for i in dm["view"].children] == [f"asbot:hire:iv:0:{aid}"]
    assert lead.create_thread.call_args.kwargs["type"] is discord.ChannelType.public_thread
    first = text_of(posts[0][1]["view"])
    assert "by DM" in first and "Ask a follow-up" in first and posts[0][1]["content"] == f"<@{HEAD}>"
    assert asyncio.run(c.interview_answers(a, [("Why QA?", "I like finding bugs")]))
    assert "I like finding bugs" in text_of(posts[-2][1]["view"]) and f"<@{HEAD}>" in posts[-1][0][0]
    # a follow-up goes out by DM with its own answer button
    assert asyncio.run(c.interview_ask(NS(id=OTHERHEAD), aid, "When?")).startswith("Only that team")
    assert asyncio.run(c.interview_ask(NS(id=HEAD), aid, "When can you start?")).startswith("Sent")
    assert "When can you start?" in c.dm.call_args.kwargs["embed"].description
    assert [i.custom_id for i in c.dm.call_args.kwargs["view"].children] == [f"asbot:hire:iv:1:{aid}"]
    # the bot stands in for someone who is away: no DM, it answers every question in the thread itself
    db.kv_set(f"standin:{sid}", 1)
    c.dm.reset_mock()
    out = asyncio.run(c.interview(NS(id=HEAD), sid))
    assert "they are away" in out and not c.dm.called
    told = text_of(posts[-2][1]["view"])
    qs = hr.text("qa")["interview"]
    assert all(q in told for q in qs) and told.count("(Test)") == len(qs), told
    assert "interview is open" in hr.status_text(hr.get_app(aid), hr.get_round(rid)).lower()


def test_stand_in_answers_fit_the_questions():
    for team in ("qa", "support", "media"):
        t = hr.text(team)
        got = hmod.stand_in_answers(team)
        assert [q for q, _ in got] == [x["q"] for x in t["page1"][:5] + t["questions"][:5]]
        assert all(a.startswith("(Test)") for _, a in got), (team, got)
        assert len({a for _, a in got}) == len(got), "no answer twice (the card flags that)"
        assert len(hmod.hset()["stand_in"][team]["interview"]) == len(t["interview"])


def test_loop_closes_and_reminds_once_a_day():
    fresh()
    c = make_cog()
    c.close = mock.AsyncMock()
    c.tidy_channel = mock.AsyncMock()
    rid = open_qa(days=1)
    apply(A1, rid)
    with mock.patch.object(db, "now", return_value=NOW + 2 * DAY):
        asyncio.run(hmod.Hiring.loop.coro(c))
    c.close.assert_awaited_once_with(rid, None)
    hr.close_round(rid, NOW + DAY)
    with mock.patch.object(db, "now", return_value=NOW + 3 * DAY):
        asyncio.run(hmod.Hiring.loop.coro(c))
        asyncio.run(hmod.Hiring.loop.coro(c))
    assert [x.args[0] for x in c.dm.call_args_list] == [HEAD], "one DM a day, to the Head"


def test_hq_join_syncs_a_hire():
    fresh()
    seat(A1, "qa", "trainee")
    me = NS(hq=lambda: NS(id=5), sync_roles=mock.AsyncMock(), sync_access=mock.AsyncMock())
    asyncio.run(hqmod.HQ.on_member_join(me, NS(id=A1, bot=False, guild=NS(id=5))))
    me.sync_roles.assert_awaited_once()
    me.sync_access.assert_awaited_once()


def test_config_fits_discord_limits():
    h = yaml.safe_load((ROOT / "config/bot.yaml").read_text(encoding="utf-8"))["hq"]["hiring"]
    assert len(h["page1"]) <= 5
    for team in ("qa", "support", "media"):
        t = h["teams"][team]
        assert t["job"] and len(t["questions"]) <= 5 and len(t["interview"]) == 3
        for q in h["page1"] + t["questions"]:
            assert len(q["q"]) <= 45 and len(q.get("hint", "")) <= 100, q
    for word in ("early build", "sneak peek", "reward", "prize"):
        assert word not in str(h).lower(), f"never promise {word}"


def test_wired_up():
    src = (ROOT / "bot.py").read_text(encoding="utf-8")
    assert '"asbot.cogs.hiring"' in src
    assert "@guarded" in (ROOT / "asbot/cogs/hiring.py").read_text(encoding="utf-8")
    assert "hiring_channel" in (ROOT / "asbot/layout/sync.py").read_text(encoding="utf-8"), "/layout leaves it alone"
    assert "ping_hiring" in (ROOT / "layout/server.yaml").read_text(encoding="utf-8")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
