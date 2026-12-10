"""Offline tests for step 6a/6b (asbot/training.py, asbot/growth.py, cogs/growth.py): the buddy pick, the 5 training
checks and who may press them, the 14 + 7 day clock, quiet buddies, promotion Ready rules + who may answer, Staff of the
Week (fair across teams, eligibility, Skip, posts once), Notes / Warnings, and the hooks in /seat set + My Desk.
Nothing connects to Discord: python tests/test_growth.py"""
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

from asbot import crew, db, growth as gr, points, training as tr  # noqa: E402
from asbot.cogs import desk as dk, growth as gmod, hq as hqmod  # noqa: E402

KIAN = 1324764902451314698
HEAD, SUP, SEN1, SEN2, SEN3, JUN, TRN, TRN2, TRN3, SHEAD, SJUN, SJUN2 = range(31, 43)
NOW = dt.datetime(2026, 12, 2, 12, 0, tzinfo=dt.timezone.utc).timestamp()   # Wednesday, week 49
DAY = 86400


def seat(uid, team, rank, mgr=None, tz=0, since=NOW - 300 * DAY):
    crew.save(crew.Seat(uid, team, rank, 0, mgr, tz, since, "active"))


def fresh():
    for m in (crew, tr, gr):
        m.tables()
    points._db()
    for t in ("crew", "seat_log", "hq_work", "hq_leave", "hq_training", "hq_promos", "hq_sotw", "kv", "links",
              "duty_points"):
        try:
            db.run(f"DELETE FROM {t}")
        except Exception:  # noqa: BLE001
            pass
    seat(HEAD, "qa", "head")
    seat(SUP, "qa", "supervisor", tz=120)
    seat(SEN1, "qa", "senior", SUP, tz=60)
    seat(SEN2, "qa", "senior", SUP, tz=120)
    seat(SEN3, "support", "senior", tz=120)
    seat(JUN, "qa", "junior", SUP, tz=120)
    seat(TRN, "qa", "trainee", SUP, tz=120, since=NOW - 20 * DAY)
    seat(SHEAD, "support", "head")
    seat(SJUN, "support", "junior")
    seat(SJUN2, "support", "junior")


def work_days(uid, week, n=3):
    a, _ = crew.week_bounds(week)
    for d in range(n):
        crew.work(uid, "test", f"w:{uid}:{week}:{d}", at=a + d * DAY + 3600)


def miles(uid, week, pts):
    a, _ = crew.week_bounds(week)
    db.run("INSERT INTO duty_points(user_id, dept, kind, pts, ref, at, week) VALUES(?,?,?,?,?,?,?)",
           uid, "qa", "manual", pts, f"m:{uid}:{week}:{pts}", a + DAY, week)


def wk(n_back):
    return crew.prev_weeks(crew.this_week(NOW), n_back)[-1]


# ---------- the buddy ----------
def test_pick_buddy():
    fresh()
    seats = crew.all_seats()
    assert tr.pick_buddy("qa", 120, seats, {}, 2, TRN) == SEN2, "closest time zone"
    assert tr.pick_buddy("qa", 120, seats, {SEN2: 2}, 2, TRN) == SEN1, "max 2 trainees each"
    assert tr.pick_buddy("qa", 120, seats, {SEN1: 2, SEN2: 2}, 2, TRN) == SUP, "no Senior free: the Supervisor"
    assert tr.pick_buddy("qa", 120, seats, {SEN1: 2, SEN2: 2}, 2, TRN, exclude=(SUP,)) == HEAD, "then the Head"
    assert tr.pick_buddy("support", 120, seats, {}, 2, SJUN) == SEN3, "own team only"


# ---------- the 5 checks ----------
def test_checks_and_graduation():
    fresh()
    tr.start(TRN, "qa", SEN2, now=NOW)
    r = tr.get(TRN)
    assert sum(tr.status(r).values()) == 0 and r["due"] == NOW + 14 * DAY
    db.kv_set(f"tz_set:{TRN}", 1)
    assert not tr.status(tr.get(TRN))["id"], "time zone alone isn't enough: Roblox too"
    db.kv_set(f"tz_set:{TRN}", "")
    db.run("INSERT INTO links(discord_id, roblox_id, roblox_name, linked_at) VALUES(?,?,?,?)", TRN, 1, "pilot", NOW)
    assert not tr.status(tr.get(TRN))["id"], "Roblox alone isn't enough: the time zone too"
    db.kv_set(f"tz_set:{TRN}", 1)
    assert tr.status(tr.get(TRN))["id"]
    assert tr.mark_guide(TRN) and not tr.mark_guide(TRN)
    assert tr.sign_off(TRN, SUP).startswith(
        "Not yet. These checks are still open: tasks watched with the buddy, tasks done alone")
    for _ in range(2):
        assert tr.add_task(TRN, "shadow", SEN2) is None
    assert tr.add_task(TRN, "shadow", SEN2) == "That check is already done."
    for _ in range(3):
        tr.add_task(TRN, "solo", SEN2)
    assert not tr.finish_if_done(TRN), "sign-off missing"
    assert tr.sign_off(TRN, SUP) is None
    assert tr.finish_if_done(TRN) and not tr.finish_if_done(TRN), "graduates once"
    assert tr.get(TRN)["state"] == "done"


def test_clock_extends_once_then_late_once():
    fresh()
    tr.start(TRN, "qa", SEN2, now=NOW)
    assert tr.due(NOW + 13 * DAY) == []
    assert tr.due(NOW + 14 * DAY) == [(TRN, "extend")] and tr.get(TRN)["due"] == NOW + 21 * DAY
    assert tr.due(NOW + 15 * DAY) == []
    assert tr.due(NOW + 21 * DAY) == [(TRN, "late")]
    assert tr.due(NOW + 30 * DAY) == [], "the Supervisor card goes once"


def test_quiet_buddy_and_who_helps_whom():
    fresh()
    tr.start(TRN, "qa", SEN2, now=NOW - 5 * DAY)
    assert tr.quiet_buddies(NOW) == [(TRN, SEN2)]
    crew.work(SEN2, "x", "recent", at=NOW - DAY)
    assert tr.quiet_buddies(NOW) == []
    tr.set_buddy(TRN, SEN1, now=NOW - DAY)
    assert tr.quiet_buddies(NOW) == [], "a new buddy gets 3 days"
    seats = crew.all_seats()
    assert [r["user_id"] for r in tr.trainees_of(SEN1, seats)] == [TRN]
    assert [r["user_id"] for r in tr.trainees_of(SUP, seats)] == [TRN], "their Supervisor signs off"
    assert [r["user_id"] for r in tr.trainees_of(HEAD, seats)] == [TRN]
    assert tr.trainees_of(SEN2, seats) == [] and tr.trainees_of(SHEAD, seats) == []


# ---------- promotions ----------
def test_trainee_ready_after_training_and_2_green_weeks():
    fresh()
    seats = crew.all_seats()
    tr.start(TRN, "qa", SEN2, now=NOW - 20 * DAY)
    work_days(TRN, wk(1))
    work_days(TRN, wk(2))
    assert gr.ready(TRN, seats, NOW) == (None, "Training isn't finished.")
    db.run("UPDATE hq_training SET state='done' WHERE user_id=?", TRN)
    assert gr.ready(TRN, seats, NOW)[0] == "junior"
    db.run("DELETE FROM hq_work WHERE user_id=? AND ref LIKE ?", TRN, f"w:{TRN}:{wk(2)}:%")
    assert gr.ready(TRN, seats, NOW) == (None, "1 of 2 green weeks.")
    work_days(TRN, wk(2))
    db.run("INSERT INTO hq_leave(user_id, start, end_day, category, status, created) VALUES(?,?,?,?,?,?)",
           TRN, "2026-12-01", "2026-12-05", "other", "approved", NOW)
    assert gr.ready(TRN, seats, NOW) == (None, "On leave: waits until they're back.")


def test_junior_ready_rules():
    fresh()
    seats = crew.all_seats()
    weeks = crew.prev_weeks(crew.this_week(NOW), 8)
    for w in weeks[:6]:
        work_days(JUN, w)
    assert gr.ready(JUN, seats, NOW)[1].startswith("Top half of the team's Miles in 0")
    for w in weeks[:3]:
        miles(JUN, w, 10)
        miles(SEN1, w, 1)
    assert gr.ready(JUN, seats, NOW)[0] == "senior"
    crew.log_seat(JUN, SUP, "Warning", "late twice")
    assert gr.ready(JUN, seats, NOW) == (None, "A Warning in the last 60 days.")
    db.run("UPDATE seat_log SET at=? WHERE user_id=?", NOW - 61 * DAY, JUN)
    assert gr.ready(JUN, seats, NOW)[0] == "senior"
    db.run("DELETE FROM hq_work WHERE ref LIKE ?", f"w:{JUN}:{weeks[0]}:%")
    assert gr.ready(JUN, seats, NOW)[1].startswith("5 of 6 green weeks")


def test_offer_once_and_not_yet_waits_4_weeks():
    fresh()
    for w in crew.prev_weeks(crew.this_week(NOW), 6):
        work_days(JUN, w)
    for w in crew.prev_weeks(crew.this_week(NOW), 3):
        miles(JUN, w, 5)
    seats = crew.all_seats()
    offers = gr.to_offer(seats, NOW)
    assert [(u, t) for u, t, _ in offers] == [(JUN, "senior")]
    pid = gr.add_promo(JUN, "qa", "senior", offers[0][2])
    assert gr.to_offer(seats, NOW) == [], "one open card"
    gr.set_promo(pid, state="declined", decided=NOW)
    assert gr.to_offer(seats, NOW + DAY) == [], "Not yet: not asked again for 4 weeks"
    with mock.patch.object(gr, "ready", side_effect=lambda u, s, n: ("senior", "x") if u == JUN else (None, "")):
        assert gr.to_offer(seats, NOW + 27 * DAY) == []
        assert [u for u, _, _ in gr.to_offer(seats, NOW + 29 * DAY)] == [JUN], "asked again after 4 weeks"


def test_who_answers_a_ready_card():
    fresh()
    seats = crew.all_seats()
    p = gr.get_promo(gr.add_promo(TRN, "qa", "junior", "x"))
    assert gr.promo_block(p, SUP, seats, False, "promote") is None
    assert gr.promo_block(p, HEAD, seats, False, "promote") is None
    assert gr.promo_block(p, SEN1, seats, False, "promote"), "a Senior can't promote"
    assert gr.promo_block(p, SHEAD, seats, False, "promote"), "another team's Head can't"
    assert gr.promo_block(p, TRN, seats, True, "promote") == "Nobody decides their own promotion."
    assert gr.promo_block(p, KIAN, seats, True, "promote") is None
    s = gr.get_promo(gr.add_promo(JUN, "qa", "senior", "x"))
    assert gr.promo_block(s, SUP, seats, False, "recommend") is None
    assert gr.promo_block(s, SUP, seats, False, "approve"), "the Head approves Senior"
    gr.set_promo(s["id"], state="recommended", rec_by=SUP)
    s = gr.get_promo(s["id"])
    assert gr.promo_block(s, SUP, seats, False, "recommend").startswith("Already recommended")
    assert gr.promo_block(s, HEAD, seats, False, "approve") is None
    seat(JUN, "qa", "senior", SUP)
    assert "out of date" in gr.promo_block(s, HEAD, crew.all_seats(), False, "approve")
    assert [x["id"] for x in gr.waiting_promos(SUP, seats, False)] == [p["id"]]


# ---------- Staff of the Week ----------
def sotw_week():
    w = wk(1)
    for u, m in ((SEN1, 10), (SEN2, 5), (JUN, 1), (SJUN, 4), (SJUN2, 2), (HEAD, 50)):
        work_days(u, w)
        crew.work(u, "qa", f"q:{u}:{w}", at=crew.week_bounds(w)[0] + DAY + 7200)   # v4: 2+ kinds of work
        miles(u, w, m)
    return w


def test_sotw_needs_two_kinds_of_work():
    fresh()
    w = sotw_week()
    db.run("DELETE FROM hq_work WHERE ref=?", f"q:{SEN2}:{w}")   # SEN2 only did one kind of thing
    assert SEN2 not in [u for u, _ in gr.sotw_rank(w, crew.all_seats(), NOW)]


def test_sotw_fair_across_teams():
    fresh()
    w = sotw_week()
    rank = gr.sotw_rank(w, crew.all_seats(), NOW)
    # QA: SEN1 10, SEN2 5, JUN 1, SUP 0, TRN 0 -> median 1; Support: SJUN 4, SJUN2 2, SEN3 0 -> median 2
    assert [u for u, _ in rank] == [SEN1, SEN2, SJUN, JUN, SJUN2], rank   # JUN = SJUN2 = 1.0: tie rules
    db.kv_set(f"sotw_count:{JUN}", 2)
    db.kv_set(f"sotw_last:{JUN}", NOW - 60 * DAY)
    assert [u for u, _ in gr.sotw_rank(w, crew.all_seats(), NOW)][3:] == [SJUN2, JUN], "tie: fewer picks first"
    assert HEAD not in [u for u, _ in rank], "Heads aren't picked"
    scores = dict(rank)
    assert scores[SEN1] == 10 and scores[SJUN] == 2, "each against their own team's median"


def test_sotw_eligibility():
    fresh()
    w = sotw_week()
    db.run("DELETE FROM hq_work WHERE ref LIKE ?", f"w:{SJUN}:{w}:2")   # 2 days = amber
    crew.log_seat(SEN1, SUP, "Warning", "x")
    db.kv_set(f"sotw_last:{SJUN2}", NOW - 10 * DAY)
    left = [u for u, _ in gr.sotw_rank(w, crew.all_seats(), NOW)]
    assert SJUN not in left and SEN1 not in left and SJUN2 not in left
    assert left[0] == SEN2


def test_sotw_pick_skip_post():
    fresh()
    w = sotw_week()
    r = gr.sotw_pick(w, crew.all_seats(), NOW)
    first = r["pick"]
    assert gr.sotw_pick(w, crew.all_seats(), NOW)["pick"] == first, "ranked once"
    nxt = gr.sotw_skip(w, HEAD, "on a break from chat")
    assert nxt and nxt != first and crew.history(first, 1)[0]["what"] == "Staff of the Week skipped"
    gr.sotw_posted(w, nxt, NOW)
    assert db.kv_get(f"sotw_count:{nxt}") in (1, "1") and gr.sotw_badge(nxt, NOW + 6 * DAY)
    assert not gr.sotw_badge(nxt, NOW + 8 * DAY)
    assert gr.sotw_skip(w, HEAD, "x") is None, "posted weeks can't be skipped"


# ---------- Notes / Warnings ----------
def test_who_may_warn():
    fresh()
    seats = crew.all_seats()
    d, f = hqmod.director(), hqmod.founders()
    assert crew.can_discipline(SUP, JUN, seats, False, d, f)
    assert crew.can_discipline(HEAD, JUN, seats, False, d, f)
    assert not crew.can_discipline(SEN1, JUN, seats, False, d, f), "Seniors don't warn"
    assert not crew.can_discipline(SHEAD, JUN, seats, False, d, f), "another team's Head doesn't"
    assert not crew.can_discipline(SUP, SUP, seats, True, d, f), "nobody warns themselves"
    assert crew.can_discipline(KIAN, HEAD, seats, True, d, f)
    assert not crew.warned_since(JUN, 0)
    crew.log_seat(JUN, SUP, "Note", "x")
    assert not crew.warned_since(JUN, 0), "a Note isn't a Warning"
    crew.log_seat(JUN, SUP, "Warning", "x")
    assert crew.warned_since(JUN, 0)


# ---------- the cog ----------
def inter(uid):
    return NS(user=NS(id=uid), response=NS(send_message=mock.AsyncMock(), send_modal=mock.AsyncMock(),
                                           defer=mock.AsyncMock()), followup=NS(send=mock.AsyncMock()))


def make_cog():
    with mock.patch.object(gmod.Growth, "__init__", lambda self, bot: None):
        c = gmod.Growth(None)
    c.bot = NS(get_cog=lambda n: None, get_user=lambda u: None)
    c.dm = mock.AsyncMock(return_value=True)
    c.log = mock.AsyncMock()
    c.hq = lambda: NS(get_member=lambda u: NS(id=u))
    return c


def test_buttons_check_who_presses():
    fresh()
    c = make_cog()
    tr.start(TRN, "qa", SEN2, now=NOW)
    i = inter(SEN1)
    asyncio.run(c.train_press(i, "guide", TRN))
    assert "for the trainee" in i.response.send_message.call_args.args[0]
    i = inter(TRN)
    asyncio.run(c.train_press(i, "shadow", TRN))
    assert "buddy" in i.response.send_message.call_args.args[0], "trainees can't tick their own tasks"
    i = inter(SEN2)
    asyncio.run(c.train_press(i, "shadow", TRN))
    assert "1/5" not in i.response.send_message.call_args.args[0] and len(tr.jl(tr.get(TRN)["shadow"])) == 1
    i = inter(SEN2)
    asyncio.run(c.train_press(i, "sign", TRN))
    assert "Supervisor or Head" in i.response.send_message.call_args.args[0], "the buddy doesn't sign off"
    i = inter(TRN)
    asyncio.run(c.train_press(i, "got", TRN))
    assert tr.get(TRN)["guide"]
    v = gmod.train_view(tr.get(TRN), False)
    assert [x.custom_id for x in v.children] == [f"asbot:train:{a}:{TRN}" for a in ("shadow", "solo", "sign")]
    assert [x.custom_id for x in gmod.train_view(tr.get(TRN), True).children] == [], "guide done: nothing to press"


def test_graduation_gives_buddy_miles_and_mentor():
    fresh()
    c = make_cog()
    tr.start(TRN, "qa", SEN2, now=NOW)
    db.run("UPDATE hq_training SET guide=1, shadow='[1,2]', solo='[1,2,3]', signoff=1 WHERE user_id=?", TRN)
    with mock.patch.object(tr, "id_done", return_value=True), mock.patch.object(gmod.points, "award") as aw:
        asyncio.run(c.after_check(TRN))
        asyncio.run(c.after_check(TRN))
    assert aw.call_count == 1 and aw.call_args.args[1:] == ("buddy_grad", f"buddy:{TRN}")
    assert db.kv_get(f"mentor:{SEN2}") and "MENTOR" in dk.stamps_for(SEN2, 0)


def test_promote_button_uses_set_seat():
    fresh()
    c = make_cog()
    pid = gr.add_promo(TRN, "qa", "junior", "Training done + 2 green weeks.")

    async def set_seat(actor, member, team, rank, reason):
        seat(member.id, team, rank, SUP)
        return f"<@{member.id}> is now {rank}"
    hqc = NS(set_seat=mock.AsyncMock(side_effect=set_seat))
    c.hqcog = lambda: hqc
    c.refresh_promo = mock.AsyncMock()
    assert asyncio.run(c.promo_press(NS(id=SEN1), "promote", pid)).startswith("Only their Supervisor")
    assert not hqc.set_seat.called
    out = asyncio.run(c.promo_press(NS(id=SUP), "promote", pid))
    assert "junior" in out and gr.get_promo(pid)["state"] == "done" and hqc.set_seat.call_args.args[3] == "junior"


def test_sotw_clock_heads_up_sunday_posts_monday_once():
    fresh()
    c = make_cog()
    c.heads_up = mock.AsyncMock()
    sent = []
    ch = NS(send=mock.AsyncMock(side_effect=lambda **kw: sent.append(kw)))
    w = sotw_week()
    monday = crew.week_bounds(crew.this_week(NOW))[0]
    with mock.patch.object(gmod, "channel", return_value=ch):
        asyncio.run(c.sotw_clock(monday + 17 * 3600))
        assert not sent and gr.sotw_get(w) is None, "before Monday 18:00 nothing"
        asyncio.run(c.sotw_clock(monday + 18 * 3600))
        assert len(sent) == 1 and gr.sotw_get(w)["state"] == "posted"
        asyncio.run(c.sotw_clock(monday + 19 * 3600))
        assert len(sent) == 1, "posts once"
        this = crew.this_week(NOW)
        for u in (SEN1, SEN2):
            work_days(u, this)
            crew.work(u, "qa", f"q:{u}:{this}", at=monday + DAY + 7200)
            miles(u, this, 3)
        asyncio.run(c.sotw_clock(monday + 6 * DAY + 18 * 3600))
        assert gr.sotw_get(this)["state"] == "picked" and c.heads_up.called, "Sunday 18:00: the Head's heads-up"


def test_seat_hook_starts_and_stops_training():
    fresh()
    grow = make_cog()
    db.run("DELETE FROM crew WHERE user_id=?", TRN3)
    me = NS(bot=NS(get_cog=lambda n: grow if n == "Growth" else None), sync_roles=mock.AsyncMock(),
            sync_access=mock.AsyncMock(), rehome_crew=mock.AsyncMock(), hq=lambda: None, dm=mock.AsyncMock(),
            hq_log=mock.AsyncMock())
    member = NS(id=TRN3, bot=False, mention=f"<@{TRN3}>")
    asyncio.run(hqmod.HQ.set_seat(me, NS(id=KIAN), member, "qa", "trainee", None))
    r = tr.get(TRN3)
    assert r and r["state"] == "on" and r["buddy_id"] == SEN1, "new Trainee (UTC+0): training + the closest buddy"
    assert grow.dm.call_count >= 2, "the trainee and the buddy get a DM"
    asyncio.run(hqmod.HQ.set_seat(me, NS(id=KIAN), member, "qa", "junior", "experienced rehire"))
    assert tr.get(TRN3)["state"] == "skipped"


def test_my_desk_shows_training_buttons():
    fresh()
    tr.start(TRN, "qa", SEN2, now=NOW)
    ids = lambda v: [getattr(x, "custom_id", None) for x in v.walk_children()]  # noqa: E731
    assert "asbot:hqdesk:training" in ids(dk.Desk.desk_view(dk.Desk.__new__(dk.Desk), TRN))
    assert "asbot:hqdesk:trainees" in ids(dk.Desk.desk_view(dk.Desk.__new__(dk.Desk), SEN2))
    assert "asbot:hqdesk:trainees" not in ids(dk.Desk.desk_view(dk.Desk.__new__(dk.Desk), SEN1))


def test_cog_registered_and_guarded():
    assert '"asbot.cogs.growth"' in (ROOT / "bot.py").read_text(encoding="utf-8")
    assert "@guarded" in (ROOT / "asbot/cogs/growth.py").read_text(encoding="utf-8")
    assert discord.ui.DynamicItem in gmod.TrainButton.__mro__


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
