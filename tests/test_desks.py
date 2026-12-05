"""Offline tests for the Staff HQ ticket desks (cogs/tickets.py, step 4): the launch switch, who may handle a
ticket (appeals = Senior Support+, never the one who punished), Take next (no cherry-picking, rescue Mile),
how-it-was-solved on close (credit, spam -> 14-day pause), reopen within 7 days, staff titles, report checks.
Nothing connects to Discord: python tests/test_desks.py"""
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

from asbot import crew, db, points  # noqa: E402
from asbot.cogs import tickets as tk  # noqa: E402

KIAN = 1324764902451314698
STAFF, OTHER, MEMBER = 501, 502, 900


def fresh():
    crew.tables()
    points._db()
    for t in ("tickets", "crew", "duty_points"):
        db.run(f"DELETE FROM {t}")
    db.run("DELETE FROM kv")


def new_ticket(topic="help", user=MEMBER, **cols):
    tid = db.run("INSERT INTO tickets(user_id, topic, status, created, thread_id) VALUES(?,?,?,?,?)",
                 user, topic, cols.get("status", "open"), cols.get("created", db.now()), 7000)
    for k, v in cols.items():
        if k not in ("status", "created"):
            db.run(f"UPDATE tickets SET {k}=? WHERE id=?", v, tid)
    return tid


class Member(NS):
    pass


def make_cog(staff_ids=(STAFF, OTHER)):
    with mock.patch.object(tk.Tickets, "__init__", lambda self, bot: None):
        c = tk.Tickets(None)
    roles = {}

    def get_member(uid):
        if uid in staff_ids or uid == KIAN:
            m = Member(id=uid, roles=roles.setdefault(uid, []), display_name=f"s{uid}", mention=f"<@{uid}>")

            async def add_roles(r, reason=None, m=m):
                m.roles.append(r)

            async def remove_roles(r, reason=None, m=m):
                m.roles.remove(r)

            async def send(**kw):
                return None
            m.add_roles, m.remove_roles, m.send = add_roles, remove_roles, send
            return m
        return None
    guild = NS(id=1347984080842788914, get_member=get_member)
    c.bot = NS(get_guild=lambda gid: guild if gid == guild.id else None, guild_id=guild.id)
    c.refresh = mock.AsyncMock()
    return c, roles


def staff_patch(staff_ids=(STAFF, OTHER)):
    return mock.patch.object(tk, "is_staff", lambda m: m is not None and m.id in staff_ids)


def test_switch_routes_desks():
    c, _ = make_cog()
    inbox, help_desk, reports = NS(name="inbox"), NS(name="help"), NS(name="reports")
    hq = NS(id=1515668090619428917)
    c.bot.get_guild = lambda gid: hq if gid == hq.id else NS(id=gid)

    def chan(g, key):
        return {"inbox": inbox, "help_desk": help_desk, "reports": reports}.get(key)
    with mock.patch.object(tk, "channel", chan), mock.patch.object(discord, "ForumChannel", NS):
        with mock.patch.object(tk, "desks_live", lambda: False):
            assert c.desk("report") is inbox and c.desk("help") is inbox
        with mock.patch.object(tk, "desks_live", lambda: True):
            assert c.desk("report") is reports and c.desk("purchase") is help_desk


def test_who_may_handle():
    fresh()
    c, _ = make_cog()
    t = tk.ticket(new_ticket("help"))
    with staff_patch():
        assert c.may_handle(NS(id=MEMBER), t) == "Staff only."
        assert c.may_handle(NS(id=STAFF), t) is None
        assert c.may_handle(NS(id=KIAN), t) is None                     # Kian: a boss, always
        a = tk.ticket(new_ticket("appeal"))
        db.kv_set(f"ticket_actor:{a['id']}", STAFF)
        assert "someone else" in c.may_handle(NS(id=STAFF), a)          # never the one who punished
        with mock.patch.object(tk, "desks_live", lambda: True):
            assert "Senior Support" in c.may_handle(NS(id=OTHER), a)
            crew.save(crew.Seat(OTHER, "support", "senior", 0, None))
            assert c.may_handle(NS(id=OTHER), a) is None
            crew.save(crew.Seat(OTHER, "qa", "senior", 0, None))
            assert c.may_handle(NS(id=OTHER), a)                        # QA can't do appeals


def test_take_next_is_oldest_allowed_and_rescue():
    fresh()
    c, _ = make_cog()
    old = new_ticket("help", created=db.now() - 2 * 3600)
    claimed = new_ticket("help", claimed_by=OTHER)
    new_ticket("report")                                                  # other desk
    newer = new_ticket("purchase")
    crew.save(crew.Seat(STAFF, "support", "junior", 0, None))      # Miles go to the seat's team
    with staff_patch():
        msg = asyncio.run(c.take_next(NS(id=STAFF), "help_desk"))
        assert f"{old:04d}" in msg and tk.ticket(old)["claimed_by"] == STAFF
        assert db.one("SELECT pts FROM duty_points WHERE ref=?", f"rescue:{old}")["pts"] == 1   # waited 2 h
        msg = asyncio.run(c.take_next(NS(id=STAFF), "help_desk"))
        assert f"{newer:04d}" in msg and tk.ticket(claimed)["claimed_by"] == OTHER
        assert db.one("SELECT 1 FROM duty_points WHERE ref=?", f"rescue:{newer}") is None
        assert "Nothing waiting" in asyncio.run(c.take_next(NS(id=STAFF), "help_desk"))
        assert f"{old:04d}" in c.my_tickets(STAFF) and f"{newer:04d}" in c.my_tickets(STAFF)


def test_resolution_credit_and_spam_pause():
    fresh()
    c, roles = make_cog()
    bl = NS(name="Ticket Blacklisted")
    c.send_to_user = mock.AsyncMock(return_value=True)
    c.fetch_thread = mock.AsyncMock(return_value=None)
    with staff_patch(), mock.patch.object(tk, "role_named", lambda g, n: bl), \
            mock.patch.object(tk, "log_staff", mock.AsyncMock()), mock.patch.object(tk.transcripts, "prune"):
        t = tk.ticket(new_ticket("help", claimed_by=STAFF, first_reply=db.now()))
        asyncio.run(c.close(t, by=None, resolution="solved_answer"))
        assert tk.resolution_of(t["id"]) == "solved_answer"
        assert db.one("SELECT 1 FROM duty_points WHERE ref=?", f"ticket:{t['id']}") is None   # no credit
        t2 = tk.ticket(new_ticket("help"))
        asyncio.run(c.close(t2, by=None, reason="auto-closed after 48 h without a reply"))
        assert tk.resolution_of(t2["id"]) == "no_reply"
        # 3 spam closes from someone in staff_ids-less land: use a member the guild knows
        spammer = OTHER
        for _ in range(3):
            s = tk.ticket(new_ticket("other", user=spammer))
            asyncio.run(c.close(s, by=None, save=False))
        assert bl in roles[spammer] and db.kv_get(f"tbl_until:{spammer}")
        db.kv_set(f"tbl_until:{spammer}", db.now() - 1)
        asyncio.run(c.lift_blacklists())
        assert bl not in roles[spammer] and db.kv_get(f"tbl_until:{spammer}") is None


def test_reopen_window():
    fresh()
    c, _ = make_cog()
    t = new_ticket("help", status="closed", closed=db.now() - 2 * 86400)
    assert c.reopenable(MEMBER)["id"] == t
    db.kv_set(f"tres:{t}", "spam")
    assert c.reopenable(MEMBER) is None
    db.kv_set(f"tres:{t}", "solved_staff")
    db.run("UPDATE tickets SET closed=? WHERE id=?", db.now() - 8 * 86400, t)
    assert c.reopenable(MEMBER) is None
    db.run("UPDATE tickets SET closed=? WHERE id=?", db.now() - 86400, t)
    tk.set_card(t, problem="plane stuck")
    seen = {}

    async def fake_open(inter, topic, text, extra, user):
        seen.update(topic=topic, text=text)
    c.open = fake_open
    with mock.patch.object(points, "revoke") as rv:
        asyncio.run(c.reopen(NS(followup=NS(send=mock.AsyncMock())), tk.ticket(t)))
    assert [c.args for c in rv.call_args_list] == [(f"ticket:{t}",), (f"fast:{t}",)]   # v4: fast reply goes too
    assert seen["topic"] == "help" and f"Reopened from ticket {t:04d}" in seen["text"]


def test_staff_titles_and_tags():
    fresh()
    assert tk.staff_title(STAFF) == tk.AGENT
    crew.save(crew.Seat(STAFF, "support", "senior", 0, None))
    assert tk.staff_title(STAFF) == "Senior Support"
    assert tk.staff_title(KIAN) == "Director of Operations"
    t = tk.ticket(new_ticket("purchase"))
    db.kv_set(f"ticket_dev:{t['id']}", 4)
    assert {"Open", "Purchase", "Ask a dev", "Dev team"} <= set(tk.tag_names(t))


def test_report_needs_a_real_player():
    fresh()
    c, _ = make_cog()
    c.blocked_reason = lambda u: None
    forum = NS(available_tags=[])
    c.desk = lambda topic: forum
    out = []
    inter = NS(user=NS(id=MEMBER, name="m", display_name="M"),
               followup=NS(send=mock.AsyncMock(side_effect=lambda m, **k: out.append(m))))
    with mock.patch.object(discord, "ForumChannel", NS), \
            mock.patch.object(tk, "roblox_user_by_name", mock.AsyncMock(return_value=None)):
        asyncio.run(c.open(inter, "report", "he flew into my plane", "nobodyxyz", ""))
    assert "couldn't find" in out[-1] and tk.open_ticket_for(MEMBER) is None


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
