"""Offline tests for the Staff HQ v3 Ops Center: auto sign-on (asbot/crew.py), the real numbers behind the pictures
(asbot/opsdata.py) and the pictures themselves (asbot/opsart.py). Nothing connects to Discord.
python tests/test_ops.py   (OPS_OUT=<dir> keeps the rendered PNGs to look at)"""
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

from asbot import crew, db, opsart, opsdata, staffprofile as sp  # noqa: E402
from asbot.cogs import desk as deskmod  # noqa: E402

OUT = Path(os.environ.get("OPS_OUT") or tempfile.mkdtemp())
OUT.mkdir(parents=True, exist_ok=True)
NAMES = {1: "Mia", 2: "Leo", 3: "Sam", 4: "Ava"}


def fresh():
    crew.tables()
    sp.tables()
    for tb in ("crew", "hq_shifts", "hq_work", "hq_leave", "hq_profile"):
        db.run(f"DELETE FROM {tb}")
    crew.shift_listeners.clear()


def seat(uid, team, rank, tz=0):
    crew.save(crew.Seat(uid, team, rank, staff_no=uid, tz_min=tz, since=db.now() - 30 * 86400))


def test_auto_sign_on():
    fresh()
    seat(1, "support", "junior")
    started = []
    crew.shift_listeners.append(started.append)
    now = db.now()
    crew.work(1, "chat_day", "c1", now)                     # chat never signs you on
    assert crew.open_shift(1) is None
    crew.work(1, "qa", "old", now - 3600)                   # old work (backfill) never opens a shift
    assert crew.open_shift(1) is None
    crew.work(1, "qa", "q1", now)
    sh = crew.open_shift(1)
    assert sh and sh["auto"] == 1 and started == [1]
    crew.work(1, "qa", "q2", now + 60)                      # same shift, kept alive, no second start
    assert crew.open_shift(1)["id"] == sh["id"] and crew.open_shift(1)["last_action"] == now + 60 and started == [1]
    crew.work(1, "qa", "q3", now + 30)                      # an older action never moves last_action back
    assert crew.open_shift(1)["last_action"] == now + 60
    crew.sign_off(1)
    seat(2, "qa", "junior")
    db.run("INSERT INTO hq_leave(user_id, start, end_day, category, status, created) VALUES(2, ?, ?, 'school', "
           "'approved', ?)", crew._day(now - 86400), crew._day(now + 86400), now)
    crew.work(2, "qa", "q4", now)                           # on leave: counted, but no shift
    assert crew.open_shift(2) is None
    crew.work(99, "qa", "q5", now)                          # no seat: nothing
    assert crew.open_shift(99) is None
    crew.shift_listeners.append(lambda uid: 1 / 0)          # a broken listener never stops the work
    seat(3, "content", "senior")
    crew.work(3, "media_submitted", "m1", now)
    assert crew.open_shift(3)


def test_desk_sign_on_keeps_an_auto_shift():
    fresh()
    seat(1, "support", "junior")
    crew.work(1, "qa", "x", db.now())
    with mock.patch.object(deskmod.Desk, "__init__", lambda self, bot: None):
        d = deskmod.Desk(None)
    d.mark_board = lambda: None

    async def role(uid, on):
        return None
    d.on_duty_role = role
    msg = asyncio.run(d.sign_on(1))
    assert msg.startswith("Signed on") and crew.open_shift(1)["auto"] == 0
    assert asyncio.run(d.sign_on(1)) == "You're already signed on."


def test_ops_numbers():
    fresh()
    now = db.now()
    day0 = now - now % 86400
    seat(1, "support", "supervisor", 60)
    seat(2, "qa", "junior", -300)
    seat(3, "media", "trainee", 480)
    sp.set_tz(1, 60)
    sp.set_field(1, "hours", [3])                           # 12-16 local = 11-15 UTC, every day
    db.run("INSERT INTO hq_shifts(user_id, start, last_action, auto) VALUES(1, ?, ?, 0)", now - 1800, now - 60)
    db.run("INSERT INTO hq_shifts(user_id, start, last_action, end_at) VALUES(2, ?, ?, ?)", day0 + 60, day0 + 3000,
           day0 + 3000)
    db.run("INSERT INTO hq_work(ref, user_id, kind, at) VALUES('t1', 1, 'incident', ?)", now - 120)
    names = lambda u: NAMES.get(u, f"user{u}")  # noqa: E731
    rank = deskmod.Desk.rank_of
    o = opsdata.ops(now, names, rank)
    assert [p.name for p in o.on] == ["Mia"] and o.on[0].doing == "Incidents" and o.on[0].team == "support"
    assert o.on[0].rank == "Supervisor" and 29 <= o.on[0].minutes_on <= 31
    assert o.staff_total == 3 and o.forecast[11:15] == [1, 1, 1, 1] and sum(o.forecast) == 4
    assert o.today[0] == 1 and o.today[int((now % 86400) // 3600)] >= 1
    assert o.queue == {"tickets": 0, "bugs": 0, "incidents": 0} or all(v >= 0 for v in o.queue.values())
    assert len(o.on_spark) == 12 and len(o.queue_spark) == 12
    rows = opsdata.roster(now, names, rank)
    assert [r.name for r in rows] == ["Mia", "Leo", "Sam"]          # Supervisor, Junior, Trainee
    assert rows[0].status == "on" and rows[1].status == "quiet" and rows[2].team == "content"
    card = opsdata.staff_card(1, now, names, rank, "Kian (Director of Operations)")
    assert card.tz == "UTC+1" and card.languages == "not set" and card.mix == [("Incidents", 1)]
    assert len(card.usual) == 7 and sum(card.usual[0]) == 4 and len(card.weeks8) == 8
    avg, plan = opsdata.coverage(now)
    assert len(avg) == 7 and len(plan) == 24 and plan[11] == 1
    for name, png in (("ops_center", opsart.ops_center(o)), ("roster", opsart.roster(rows, 12.5)),
                      ("staff_card", opsart.staff_card(card)), ("coverage", opsart.coverage_map(avg, plan))):
        live = name == "ops_center"                 # the live board is a looping GIF (pulsing dots), the rest PNG
        assert png[:4] == b"GIF8" if live else png[:8] == b"\x89PNG\r\n\x1a\n", name
        assert len(png) < 400_000, (name, len(png))
        (OUT / f"real_{name}.{'gif' if live else 'png'}").write_bytes(png)


def test_board_card_and_views():
    fresh()
    seat(1, "support", "supervisor")
    with mock.patch.object(deskmod.Desk, "__init__", lambda self, bot: None):
        d = deskmod.Desk(None)
    d.bot = NS(get_guild=lambda gid: None)
    v = d.board_view()
    items = [getattr(x, "item", x) for x in v.walk_children()]
    buttons = [i for i in items if isinstance(i, discord.ui.Button)]
    assert [b.style for b in buttons].count(discord.ButtonStyle.primary) == 1
    sel = next(i for i in items if isinstance(i, discord.ui.Select))
    assert [o.value for o in sel.options] == ["me", "coverage", "roster", "file"]
    assert d.is_lead(1) and not d.is_lead(5)
    assert deskmod.BOARD_ART == "board_ops.gif"
    (deskmod.cards.BANNERS / "board_ops.gif").unlink(missing_ok=True)


def test_every_picture_counts_the_same_people():
    """Kian, 2026-12-10: "make sure the pictures are accurate". Found on the live server at 10:28 UTC: the Ops Center
    said 2 on duty, the Control Tower said 1, and the bar of the running hour showed 1."""
    from asbot import tower as tw
    fresh()
    now = db.now()
    seat(1, "qa", "head")
    seat(2, "support", "junior")
    # 9 = the Director: signed on by hand over an hour ago, no seat, pressed nothing since (Still here keeps it open)
    db.run("INSERT INTO hq_shifts(user_id, start, last_action, auto) VALUES(9, ?, ?, 0)", now - 4400, now - 4400)
    db.run("INSERT INTO hq_shifts(user_id, start, last_action, auto) VALUES(1, ?, ?, 0)", now - 2400, now - 60)
    names = lambda u: NAMES.get(u, f"user{u}")  # noqa: E731
    o = opsdata.ops(now, names, deskmod.Desk.rank_of)
    hour = int((now % 86400) // 3600)
    assert crew.signed_on() == [9, 1] and len(o.on) == 2
    assert o.today[hour] == 2, o.today                       # the running hour shows everyone on the list
    assert o.on_spark[-1] == 2
    assert o.staff_total == 3                                # 2 seats + the signed-on Director: never "2 of 1"
    assert tw.on_duty(crew.all_seats()) == {1}               # paging still needs a seat

    # the queue: only tickets where staff have to act
    db.run("DELETE FROM tickets")
    for st in ("open", "open", "waiting", "closing", "bot", "closed"):
        db.run("INSERT INTO tickets(user_id, topic, status, created) VALUES(900, 'bug', ?, ?)", st, now)
    assert opsdata.queue()["tickets"] == 2, opsdata.queue()
    db.run("DELETE FROM tickets")

    # a closed shift keeps its real end; an open one never reaches into the future
    assert sum(opsdata.people_per_hour(now - now % 86400, 24, now)[hour + 1:]) == 0


def test_pictures_say_what_the_numbers_mean():
    assert opsart.wait_text(None) == "-" and opsart.wait_text(45) == "45 min"
    assert opsart.wait_text(169) == "2h 49m" and opsart.wait_text(3 * 1440) == "3 days"
    with mock.patch.object(deskmod.Desk, "__init__", lambda self, bot: None):
        d = deskmod.Desk(None)
    fresh()
    now = db.now() - db.now() % 86400 + 10 * 3600 + 28 * 60          # 10:28 UTC today
    line = d.board_clock(now)
    assert "**10:28 UTC**" in line and f"<t:{int(now)}:t>" in line   # the reader sees it on their own clock
    assert "Next gap" in line and line.count("<t:") == 3             # nobody has usual hours yet: a gap ahead
    seat(1, "support", "head")
    sp.set_tz(1, 0)
    sp.set_field(1, "hours", list(range(len(sp.BLOCKS))))             # usually on all day: no gap line
    assert "Next gap" not in d.board_clock(now)
    for words in ("·", "median"):                                    # no dotted labels, no maths words
        src = (ROOT / "asbot" / "opsart.py").read_text(encoding="utf-8")
        body = "\n".join(ln for ln in src.splitlines() if "c.text(" in ln or "c.panel(" in ln or "c.header(" in ln)
        assert words not in body, words


def test_texts_explain_and_link():
    """Jinx (Head of Support), 2026-12-10: "Whats qa?". Every team is said in one line, a code or a channel name
    is something to click, and a number says what it counts."""
    import yaml

    from asbot import devgate, reports
    assert reports.hour_ranges([3, 4, 5, 9]) == ["03:00 to 06:00", "09:00 to 10:00"]
    assert reports.hour_ranges([23]) == ["23:00 to 00:00"] and reports.hour_ranges([]) == []
    line = reports.numbers_line({"people": 5, "green": 3, "amber": 1, "red": 1, "leave": 0, "missions_done": 0,
                                 "missions_open": 0, "quiet": False})
    assert "Green (reached every goal): **3**" in line and "Red (missed more): **1**" in line
    idea = devgate.Check(False, "idea", "It is an idea.")
    assert "<#55>" in devgate.todo(idea, "Send to QA", "<#55>") and "**#ideas**" in devgate.todo(idea, "Send to QA")
    hb = yaml.safe_load((ROOT / "config" / "handbook.yaml").read_text(encoding="utf-8"))["chapters"]
    by = {c["key"]: dict((s[0], s[1]) for s in c["sections"]) for c in hb}
    assert "Quality Assurance" in by["welcome"]["The teams"] and "Quality Assurance" in by["qa"]["The job"]
    assert "Help players in tickets" in by["support"]["The job"]
    assert "{#duty_board}" in by["welcome"]["Who to ask"]              # My Desk is one click away
    assert " · " not in (ROOT / "config" / "handbook.yaml").read_text(encoding="utf-8")


def test_commands_and_places_are_links():
    """Kian, 2026-12-10: "everything ... links with each other". A slash command in a Staff HQ text is a command
    link there, a DM keeps the plain name, and My Desk comes with its channel."""
    from asbot import cmdlinks, hqguide, mentor, tower as tw
    cmdlinks.IDS.clear()
    text = "Use `/records`. Then `/seat warn`. Notes start with `//`. Not ours: `/nope`."
    assert cmdlinks.link(text, 5) == text                              # before the bot knows the commands
    cmdlinks.learn(5, [NS(name="records", id=11), NS(name="seat", id=22)])
    out = cmdlinks.link(text, 5)
    assert "</records:11>" in out and "</seat warn:22>" in out and "`//`" in out and "`/nope`" in out, out
    assert cmdlinks.link(text, 6) == text                              # another server: untouched
    assert "</records:11>" in hqguide.links("See `/records`.", 5)
    assert "`/records`" in hqguide.links("See `/records`.", 5, cmds=False)    # a DM: a server's command is no use
    cmdlinks.IDS.clear()
    sup = " ".join(mentor.powers("supervisor", "qa"))
    assert "{#qa_leads}" in sup and "supervisors channel" not in sup
    assert "My Desk in {#duty_board}" in " ".join(mentor.powers("junior", "support"))
    assert tw.sev_text(1) == "SEV-1 (very serious)" and tw.sev_text(3) == "SEV-3 (small)" and tw.sev_text(4) == "SEV-4"
    for path in ("asbot", "config"):                                   # no "My Desk -> X" arrows left in what staff read
        for f in (ROOT / path).rglob("*"):
            if f.suffix in (".py", ".yaml") and "__pycache__" not in f.parts:
                for ln in f.read_text(encoding="utf-8").splitlines():
                    code = ln.strip()
                    if "My Desk →" in ln and not code.startswith(("#", '"""')) and '"""' not in ln:
                        raise AssertionError(f"{f.name}: {code[:90]}")


def test_control_tower_radar():
    """Kian, 2026-12-10: "be creative". The Control Tower's light is a radar: the beam turns all the time and
    every open incident is a dot in its severity colour. Calm: only the radar and the live dot move."""
    import io

    from PIL import Image, ImageChops
    clear = opsart.tower_status(opsart.TowerState({1: 0, 2: 0, 3: 0}, 2, 0, 0, 3, 0, 0, 0))
    busy = opsart.tower_status(opsart.TowerState({1: 1, 2: 0, 3: 2}, 2, 4, 3, 12, 10, 2, 5,
                                                 blips=[(41, 1), (42, 3), (44, 3)]))
    for data in (clear, busy):
        assert data[:4] == b"GIF8" and len(data) < 250_000, len(data)
        im = Image.open(io.BytesIO(data))
        assert im.n_frames == 24 and im.info.get("loop") == 0
        frames = []
        for k in range(im.n_frames):
            im.seek(k)
            frames.append(im.convert("RGB"))
        for a, b in zip(frames, frames[1:]):
            box = ImageChops.difference(a, b).getbbox()
            assert box is not None, "the beam moves in every frame"
            # nothing right of the radar panel moves except the small live dot in the header
            moved = ImageChops.difference(a.crop((440, 100, 1100, 336)), b.crop((440, 100, 1100, 336))).getbbox()
            assert moved is None, moved
    assert clear != busy
    (OUT / "tower_radar.gif").write_bytes(busy)


def test_arrivals_board():
    """Kian, 2026-12-10: "be creative". A welcome or promotion line in #crew-notices comes with an airport flip
    board. The first frame is the finished board (people with "play GIFs" off see the real text), the letters spin
    and settle, then the board rests."""
    import asyncio
    import io
    from types import SimpleNamespace as NS
    from unittest import mock

    from PIL import Image
    hire = opsart.arrivals_board(opsart.Arrival("uhXylor", "Support Trainee", "support", "AS-0042", "Jinx"))
    promo = opsart.arrivals_board(opsart.Arrival("Zoë ✈ Müller", "Head of Quality Assurance", "qa", "AS-0007",
                                                 "Kian", promoted=True))
    assert hire != promo
    for data in (hire, promo):
        assert data[:4] == b"GIF8" and len(data) < 400_000, len(data)
        im = Image.open(io.BytesIO(data))
        assert im.size == (opsart.BOARD_W, opsart.BOARD_H) and im.info.get("loop") == 0 and im.n_frames > 6
        frames, durs = [], []
        for k in range(im.n_frames):
            im.seek(k)
            frames.append(im.convert("RGB").tobytes())
            durs.append(im.info.get("duration"))
        assert frames[0] == frames[-1], "the first frame is the finished board"
        assert frames[1] != frames[0], "then the letters spin"
        assert durs[0] >= 1000 and durs[-1] >= 6000, durs      # it rests longer than it spins
        assert sum(durs[1:-1]) < 2500, durs
    # a name with accents or symbols still fits on a board of plain capitals
    c = opsart.Canvas(100, 820)
    c.flap_row(10, 10, 25, "Zoë ✈ Müller")
    assert c.flaps[0][3] == "ZOE MULLER", c.flaps[0][3]
    c.flap_row(10, 50, 12, "The Earl of Lemsip")                 # too long: whole words, never half a word
    assert c.flaps[1][3] == "THE EARL OF", c.flaps[1][3]
    (OUT / "arrivals_board.gif").write_bytes(hire)

    # the seat change posts it under the welcome line, and under the promotion line
    from asbot import crew, mentor
    from asbot.cogs import hq as hqmod
    crew.tables()
    mentor.tables()
    db.run("DELETE FROM crew WHERE user_id=?", 4242)

    async def run():
        sent = []

        async def send(text, **kw):
            sent.append((text, kw))
        ch = NS(send=send)
        bot = NS(user=NS(id=999), guild_id=1, get_guild=lambda g: None, get_cog=lambda n: None,
                 get_user=lambda i: NS(display_name="Jinx"))
        with mock.patch.object(hqmod.HQ, "__init__", lambda self, b: None):
            hq = hqmod.HQ(bot)
        hq.bot = bot
        for name in ("dm", "hq_log", "sync_roles", "sync_access"):
            setattr(hq, name, mock.AsyncMock())
        hq.hq = lambda: NS(id=1)
        user = NS(id=4242, bot=False, mention="<@4242>", display_name="uhXylor")
        with mock.patch.object(hqmod, "channel_by_key", lambda g, key: ch if key == "crew_notices" else None):
            await hq.set_seat(NS(id=1), user, "support", "trainee", "hired")
            await hq.set_seat(NS(id=1), user, "support", "junior", None)
        assert len(sent) == 2, sent
        assert sent[0][0].startswith("**Welcome:**") and sent[1][0].startswith("**Promoted:**")
        for text, kw in sent:
            assert kw["file"].filename == "arrivals.gif" and kw["file"].fp.read(4) == b"GIF8"
            assert not kw["allowed_mentions"].users                      # nobody is pinged
    asyncio.run(run())
    db.run("DELETE FROM crew WHERE user_id=?", 4242)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("pictures in", OUT)
