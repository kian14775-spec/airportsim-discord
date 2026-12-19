"""Offline tests for the #ideas gate (asbot/ideasgate.py + cogs/ideasgate.py): which posts are ideas, which are bug
reports in the wrong place, which the bot asks the author about, and what happens then (the card, the ticket form
with the member's words, the removal after a day, staff's two buttons, /suggest and /bug). Every text is made up.
Nothing connects to Discord: python tests/test_ideasgate.py"""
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

from asbot import db, ideasgate as ig  # noqa: E402
from asbot.cogs import forums as fmod, ideasgate as gmod, tickets as tk  # noqa: E402

FORUM, AUTHOR, OTHER, STAFF = 500, 11, 12, 13
HOUR = 3600

IDEAS = [
    ("Add the A350", "Please add it"),
    ("Make the planes not crash so easily", ""),
    ("Suggestion: better optimization for mobile, the game lags a lot", ""),
    ("Why can't we have longer flights", ""),
    ("Add an option to report bugs in game", ""),
    ("No bugs but an idea: add the A380", ""),
    ("Add infinite fuel mode", "would be fun for private servers"),
    ("Remove the cooldown on jobs", "its annoying to wait"),
    ("hola", "pueden agregar el a320 de iberia por favor"),
    ("Turkish Airlines livery", "would look great on the 737"),
    ("New airport", "Can you guys add Madeira airport? The approach is famous."),
    ("Cargo flights", "It would be cool if we could fly cargo only flights at night."),
    ("Catering job", "I suggest a catering job with its own truck."),
    ("Bigger planes", "We need wide bodies like the 777 for long flights"),
    ("Settings", "Please add an option to turn off other players' cockpits, they cause lag."),
    ("Add a skip button", "Add a skip button because the tutorial is long and freezes sometimes"),
    ("Let pilots pick the gate", "Right now the game picks the stand. Let the pilot choose one that is free."),
    ("AI vehicles", "Add an option where pilots unlock the AI vehicles for players, the AI gets stuck and I can't "
                    "use the tug then."),
    ("Co-pilot seat", "At the moment a friend in the right seat cannot press anything. I think it would be fun to "
                      "run the checklist together."),
    ("ATC tower", "A tower role for players, airports are messy and when I land I crash into someone taxiing out."),
    ("Spawn on approach", "Allow players to spawn on final instead of saying you crashed, add damage too"),
    ("Longer routes", "More distance between the islands, flights are very short so you never climb high."),
    ("Add a way to fix broken engines as ground crew", "A repair mini game would be fun."),
    ("Idea: explosion when a plane crashes", "With fire trucks driving out."),
    ("Bags", "Not really a bug I think, but make it so the hold loads from the back first."),
    ("Despawn vehicles", "I suggest vehicles of players who left should be despawned to keep the apron clean."),
    ("Emirates", "Emirates A380"),
    ("Weather", "rain and fog in private servers would make it more fun"),
    ("Why can't we have longer runways?", "The current ones are short for big jets."),
    ("Remove the fog", "It is hard to see the runway lights with it"),
    ("Tug speed", "The tug is too slow"),
    ("Flight school", "It's pretty hard for new players to learn the controls. A small trainer plane and a "
                      "school would help."),
]
BUGS = [
    ("Passengers not boarding", "I've noticed that the passengers sometimes do not spawn and the counter stays at 0."),
    ("Money", "I found a way to dupe money with the baggage cart, you get infinite money"),
    ("Fix the taxi speed limit", ""),
    ("Passengers should not walk through walls", ""),
    ("Refuel truck", "The refuel truck doesn't connect to the plane on mobile, I tap and nothing happens"),
    ("Bug with the bags", ""),
    ("Baggage bug", "When I fully load the plane the bags never get there."),
    ("The seat problem is still here!", "outside the plane again"),
    ("Game keeps crashing", ""),
    ("Black screen on mobile", "After I join I only get a black screen"),
    ("Plane won't start", "I press the engine buttons and nothing happens"),
    ("Can't open the cargo door", ""),
    ("gaps in the cockpit", "there are gaps in the cockpit and you see the livery through them. pls fix"),
    ("Tug blocking the AI", "There's a tug blocking the AI bag train so it can't load my bags."),
    ("0/0 passengers", "This happens sometimes when I plan a flight and no passengers spawn."),
    ("Bag train driving in circles", "I noticed the bag train kept circling and not stopping at my plane."),
    ("Friend is on top of the plane", "My friend boarded and they are on top of the plane, when they jump it "
                                      "puts them back."),
    ("Please fix the baggage bug", "it is so annoying"),
    ("I lost my money after buying the gamepass", ""),
    ("Passengers walk through the jetway walls", ""),
    ("The engine sound is missing on the A320", ""),
    ("Stuck in the loading screen", "every time I join"),
    ("Chocks glitch", "The chocks do not work on my phone, the button does nothing"),
    ("can you fix the lag", "it lags so much on mobile, unplayable"),
]
ASKED = [   # an idea and a problem in one, or too little to tell: the author says which
    ("Stairs", "the stairs truck is stuck in the plane at gate 4 and now no one can board"),
    ("Gamepass", "I bought the gamepass and didn't get it"),
    ("Suggestion: fix the taxi lights", "They are way too bright at night."),
    ("Autopilot doesn't hold the speed", ""),
    ("Bags loaded too far from the plane", "The AI loads the bags too far from the plane."),
    ("Is this on purpose?", "The tail logo does not look right to me, I would prefer the real one."),
]


def test_ideas_stay():
    for title, text in IDEAS:
        v = ig.judge(title, text)
        assert v.kind == "idea", (title, v)


def test_bug_reports_are_found():
    for title, text in BUGS:
        v = ig.judge(title, text)
        assert v.kind == "bug", (title, v)
        assert v.why, title                       # staff are told what it found


def test_mixed_posts_are_asked_not_removed():
    for title, text in ASKED:
        v = ig.judge(title, text)
        assert v.kind in ("unsure", "bug"), (title, v)
    assert ig.judge(*ASKED[0]).kind == "unsure"   # a clear request next to "fix": never removed by itself
    assert ig.judge(*ASKED[1]).kind == "unsure"


def test_small_things():
    assert ig.judge("", "").kind == "idea"
    assert ig.judge("[+4] Add the 787", "[+4] Add the 787").kind == "idea"          # an old vote number, title = text
    assert ig.judge("Bug report channel", "bring the bug reports channel back").kind == "idea"   # about the server
    v = ig.judge("Game keeps crashing", "")
    assert "crash" in v.reason()
    assert ig.judge("Add the A350", "").reason() == "nothing in it sounds broken"
    # the same trouble counts for less when it only explains a request
    plain = ig.judge("Tutorial", "The tutorial freezes sometimes")
    asked = ig.judge("Tutorial", "Add a skip button because the tutorial freezes sometimes")
    assert plain.bug > asked.bug and asked.idea > plain.idea
    # a link, a mention and markdown are not words
    assert ig.judge("**Add** <@123> https://example.com/bug-glitch", "").kind == "idea"


# ---------- the Discord side ----------
def ids(view) -> list:
    return [getattr(c, "custom_id", None) for c in view.walk_children()
            if isinstance(c, (discord.ui.Button, discord.ui.Select, discord.ui.DynamicItem))]


def words(view) -> str:
    return "\n".join(getattr(c, "content", "") or "" for c in view.walk_children())


class Post(discord.Thread):
    """A post in #ideas that only remembers what was done to it."""

    def __init__(self, tid, name, text="", owner=AUTHOR, files=(), parent=FORUM):
        self.id, self.name, self.parent_id, self.owner_id = tid, name, parent, owner
        self.first = NS(id=tid, content=text, author=NS(id=owner), attachments=list(files))
        self.sent, self.deleted = [], False

    jump_url = property(lambda self: f"https://discord.com/channels/1/{self.id}")
    starter_message = property(lambda self: self.first)
    guild = property(lambda self: NS(id=1))

    async def send(self, *a, **kw):
        m = NS(id=9000 + len(self.sent), delete=mock.AsyncMock(), kw=kw)
        self.sent.append(m)
        return m

    async def delete(self, reason=None):
        self.deleted = True

    def get_partial_message(self, mid):
        return next(m for m in self.sent if m.id == mid)

    def permissions_for(self, user):
        return NS(manage_threads=False)

    async def history(self, limit=50, oldest_first=True):
        yield self.first
        yield NS(id=2, content="me too", author=NS(id=OTHER), attachments=[shot("other.png")])


def shot(name, kind="image/png", size=1000):
    return NS(filename=name, content_type=kind, size=size, to_file=mock.AsyncMock(return_value=f"file:{name}"))


def world(*posts):
    """The gate with a fake forum, fake people and a ticket desk that only records."""
    ig.tables()
    db.run("DELETE FROM ideas_gate")
    with mock.patch.object(gmod.IdeasGate, "__init__", lambda self, bot: None):
        g = gmod.IdeasGate(None)
    users, threads = {}, {p.id: p for p in posts}

    def user(uid):
        return users.setdefault(uid, NS(id=uid, display_name=f"user{uid}", send=mock.AsyncMock(),
                                        display_avatar=NS(url="https://example.com/a.png")))

    async def thread(tid):
        th = threads.get(tid)
        return None if th is None or th.deleted else th

    desk = NS(send=mock.AsyncMock())
    tickets = NS(blocked_reason=lambda u, topic="": None, fetch_thread=mock.AsyncMock(return_value=desk))
    g.bot = NS(get_cog={"Tickets": tickets, "IdeasGate": g}.get, get_user=user, guild_id=1, user=NS(id=999),
               get_guild=lambda i: NS(id=1))
    g.thread = thread
    return NS(g=g, user=user, threads=threads, desk=desk, tickets=tickets, log=mock.AsyncMock())


def patched(k):
    """log lines are caught, #ideas and #support are known, STAFF is staff."""
    chans = {"feedback": NS(id=FORUM), "support": NS(mention="<#600>")}
    return (mock.patch.object(gmod, "log_staff", k.log), mock.patch.object(gmod, "channel", lambda g, key: chans.get(key)),
            mock.patch.object(gmod, "is_staff", lambda u: getattr(u, "id", 0) == STAFF))


def run(k, coro):
    a, b, c = patched(k)
    with a, b, c:
        return asyncio.run(coro)


def press(k, uid, post, message=None):
    return NS(user=k.user(uid), client=k.g.bot, channel=post, guild=NS(id=1), message=message,
              response=NS(send_message=mock.AsyncMock(), send_modal=mock.AsyncMock(), defer=mock.AsyncMock()),
              followup=NS(send=mock.AsyncMock()), edit_original_response=mock.AsyncMock())


def logged(k) -> str:
    return "\n".join(str(c.args[1]) + str(getattr(c.kwargs.get("embed"), "description", "") or "")
                     for c in k.log.call_args_list)


BUG = ("Passengers not boarding", "I've noticed that the passengers sometimes do not spawn and the counter stays at 0.")


def test_an_idea_is_left_alone_and_a_bug_report_gets_the_card():
    idea, bug = Post(1, "Add the A350", "Please add it"), Post(2, *BUG)
    k = world(idea, bug)
    run(k, k.g.on_thread_create(idea))
    assert ig.get(1) is None and not idea.sent and not k.log.called
    run(k, k.g.on_thread_create(bug))
    r = ig.get(2)
    assert r["verdict"] == "bug" and r["state"] == "open" and r["author_id"] == AUTHOR and r["card_id"] == 9000
    assert abs(r["until"] - r["created"] - 24 * HOUR) < 1
    v = bug.sent[0].kw["view"]
    assert "This looks like a bug report" in words(v) and "Bugs go in a ticket" in words(v)
    assert ids(v) == ["asbot:ig:ticket:2", "asbot:ig:idea:2"]
    assert len(words(v).split()) <= 50                                   # a short card
    assert "reads like a bug report" in logged(k) and "<@11>" in logged(k) and "does not happen" in logged(k)
    # posts elsewhere, the bot's own posts and a switched-off gate: nothing
    for p in (Post(3, *BUG, parent=77), Post(4, *BUG, owner=999)):
        k.threads[p.id] = p
        run(k, k.g.on_thread_create(p))
        assert ig.get(p.id) is None and not p.sent
    off = Post(5, *BUG)
    with mock.patch.object(ig, "settings", lambda: {**ig.DEFAULTS, "enabled": False}):
        run(k, k.g.on_thread_create(off))
    assert ig.get(5) is None


def test_no_answer_and_the_bug_report_goes_after_a_day():
    bug = Post(2, *BUG, files=[shot("one.png"), shot("huge.mov", "video/quicktime", 99_000_000)])
    k = world(bug)
    run(k, k.g.on_thread_create(bug))
    run(k, k.g.loop.coro(k.g))
    assert not bug.deleted, "not before its time"
    with mock.patch.object(db, "now", return_value=db.now() + 25 * HOUR):
        run(k, k.g.loop.coro(k.g))
        run(k, k.g.loop.coro(k.g))                                       # a second round does nothing twice
    assert bug.deleted and ig.get(2)["state"] == "removed" and ig.get(2)["note"] == "no answer"
    dm = k.user(AUTHOR).send
    assert dm.call_count == 1
    told = words(dm.call_args.kwargs["view"])
    assert "was removed" in told and "<#600>" in told and "Bug or glitch" in told and BUG[1][:40] in told
    assert "a bug report was removed" in logged(k) and "opened no ticket. 1 file too big to keep." in logged(k)
    assert k.log.call_count == 2                                         # flagged, removed
    assert k.log.call_args.kwargs["files"] == ["file:one.png"], "staff keep what the member showed"
    assert "The bot is wrong? Press **It's an idea**" in str(k.log.call_args_list[0].args[1])
    # somebody deleted the post first: no DM, no log
    gone = Post(6, *BUG)
    k.threads[6] = gone
    run(k, k.g.on_thread_create(gone))
    run(k, k.g.on_raw_thread_delete(NS(thread_id=6)))
    assert ig.get(6)["state"] == "gone"
    with mock.patch.object(db, "now", return_value=db.now() + 25 * HOUR):
        run(k, k.g.loop.coro(k.g))
    assert dm.call_count == 1 and not gone.deleted


def test_discord_says_no_and_the_timer_tries_again():
    bug = Post(2, *BUG)
    k = world(bug)
    run(k, k.g.on_thread_create(bug))
    bug.delete = mock.AsyncMock(side_effect=discord.HTTPException(NS(status=500, reason="x"), "no"))
    later = db.now() + 25 * HOUR
    with mock.patch.object(db, "now", return_value=later):
        run(k, k.g.loop.coro(k.g))
    r = ig.get(2)
    assert r["state"] == "open" and abs(r["until"] - later - HOUR) < 1 and not k.user(AUTHOR).send.called


def test_when_unsure_the_author_is_asked():
    post = Post(7, "Autopilot doesn't hold the speed", "")
    k = world(post)
    run(k, k.g.on_thread_create(post))
    r = ig.get(7)
    assert r["verdict"] == "unsure" and not k.log.called, "a question is no news for staff"
    v = post.sent[0].kw["view"]
    assert "Is this an idea or a bug?" in words(v) and "Only the author" in words(v)
    assert ids(v) == ["asbot:ig:idea:7", "asbot:ig:ticket:7"]
    it = press(k, OTHER, post)
    run(k, gmod.GateButton("idea", 7).callback(it))
    assert "Only the author" in it.response.send_message.call_args.args[0] and ig.get(7)["state"] == "open"
    it = press(k, AUTHOR, post, message=post.sent[0])
    run(k, gmod.GateButton("idea", 7).callback(it))
    assert "stays here as an idea" in it.response.send_message.call_args.args[0]
    assert ig.get(7)["state"] == "kept" and post.sent[0].delete.called and not k.log.called and not post.deleted
    it = press(k, AUTHOR, post)
    run(k, gmod.GateButton("idea", 7).callback(it))
    assert "sorted already" in it.response.send_message.call_args.args[0]
    # nobody answers: the question leaves, the post stays
    quiet = Post(8, "Autopilot doesn't hold the speed", "")
    k.threads[8] = quiet
    run(k, k.g.on_thread_create(quiet))
    with mock.patch.object(db, "now", return_value=db.now() + 25 * HOUR):
        run(k, k.g.loop.coro(k.g))
    assert ig.get(8)["state"] == "quiet" and quiet.sent[0].delete.called and not quiet.deleted
    assert not k.user(AUTHOR).send.called and not k.log.called


def test_the_author_says_idea_and_staff_decide():
    bug = Post(2, *BUG)
    k = world(bug)
    run(k, k.g.on_thread_create(bug))
    it = press(k, AUTHOR, bug, message=bug.sent[0])
    run(k, gmod.GateButton("idea", 2).callback(it))
    assert "a staff member has a look" in it.response.send_message.call_args.args[0]
    assert ig.get(2)["state"] == "kept" and not bug.deleted
    card = k.log.call_args_list[-1].kwargs
    assert "The author says it is an idea" in card["embed"].description and "<@11>" in card["embed"].description
    assert [c.custom_id for c in card["view"].children] == ["asbot:igs:remove:2", "asbot:igs:keep:2"]
    with mock.patch.object(db, "now", return_value=db.now() + 25 * HOUR):
        run(k, k.g.loop.coro(k.g))
    assert not bug.deleted, "kept: the timer leaves it"
    # staff: keep
    msg = NS(embeds=[discord.Embed(description="x")])
    it = press(k, STAFF, None, message=msg)
    run(k, gmod.StaffButton("keep", 2).callback(it))
    assert "Kept as an idea by <@13>" in it.edit_original_response.call_args.kwargs["embed"].description
    assert it.edit_original_response.call_args.kwargs["view"] is None and not bug.deleted
    # staff: remove
    it = press(k, STAFF, None, message=NS(embeds=[discord.Embed(description="x")]))
    run(k, gmod.StaffButton("remove", 2).callback(it))
    assert bug.deleted and ig.get(2)["state"] == "removed" and ig.get(2)["note"] == "by 13"
    assert "Removed by <@13>" in it.edit_original_response.call_args.kwargs["embed"].description
    assert k.user(AUTHOR).send.call_count == 1 and "removed by <@13>" in logged(k)
    # a staff member answers "idea" on the card itself: kept, nobody else has to look
    two = Post(9, *BUG)
    k.threads[9] = two
    run(k, k.g.on_thread_create(two))
    n = k.log.call_count
    it = press(k, STAFF, two, message=two.sent[0])
    run(k, gmod.GateButton("idea", 9).callback(it))
    assert ig.get(9)["state"] == "kept" and ig.get(9)["note"] == "staff" and k.log.call_count == n


def test_the_ticket_button_takes_the_words_and_the_pictures_along():
    bug = Post(2, *BUG, files=[shot("one.png"), shot("clip.mp4", "video/mp4"), shot("notes.txt", "text/plain")])
    k = world(bug)
    run(k, k.g.on_thread_create(bug))
    it = press(k, OTHER, bug)
    run(k, gmod.GateButton("ticket", 2).callback(it))
    assert "Only the author" in it.response.send_message.call_args.args[0]
    k.tickets.blocked_reason = lambda u, topic="": "You already have ticket 0007 open. Reply to the bot in your DMs."
    it = press(k, AUTHOR, bug)
    run(k, gmod.GateButton("ticket", 2).callback(it))
    assert "ticket 0007" in it.response.send_message.call_args.args[0] and not it.response.send_modal.called
    k.tickets.blocked_reason = lambda u, topic="": None
    it = press(k, AUTHOR, bug)
    topics = {"bug": {"key": "bug", "label": "Bug or glitch"}}
    with mock.patch.object(tk, "topics", lambda: topics), mock.patch.object(tk, "knows_roblox", lambda i: True):
        run(k, gmod.GateButton("ticket", 2).callback(it))
    form = it.response.send_modal.call_args.args[0]
    assert isinstance(form, gmod.MoveModal) and form.thread_id == 2
    assert form.details.default == f"{BUG[0]}\n{BUG[1]}" and form.title == "Bug or glitch"
    # the form is sent but no ticket opens (DMs closed): the post stays
    it = press(k, AUTHOR, bug)
    with mock.patch.object(tk.IssueModal, "on_submit", mock.AsyncMock()), \
            mock.patch.object(tk, "open_ticket_for", lambda uid: None):
        run(k, form.on_submit(it))
    assert ig.get(2)["state"] == "open" and not bug.deleted
    # an older ticket of theirs is not this one
    with mock.patch.object(tk.IssueModal, "on_submit", mock.AsyncMock()), \
            mock.patch.object(tk, "open_ticket_for", lambda uid: {"id": 3, "thread_id": 70, "created": db.now() - 900}):
        run(k, form.on_submit(it))
    assert ig.get(2)["state"] == "open" and not bug.deleted
    # the ticket opens: pictures of the author go to the ticket, the post goes
    with mock.patch.object(tk.IssueModal, "on_submit", mock.AsyncMock()), \
            mock.patch.object(tk, "open_ticket_for", lambda uid: {"id": 67, "thread_id": 777, "created": db.now()}):
        run(k, form.on_submit(it))
    assert ig.get(2)["state"] == "moved" and ig.get(2)["note"] == "ticket 67" and bug.deleted
    sent = k.desk.send.call_args
    assert sent.kwargs["files"] == ["file:one.png", "file:clip.mp4"], "the author's pictures and clips, nothing else"
    assert sent.kwargs["embed"].author.name == "user11 (member)" and sent.kwargs["embed"].description == "*(attachment)*"
    assert not k.user(AUTHOR).send.called, "the ticket itself tells them"
    with mock.patch.object(db, "now", return_value=db.now() + 25 * HOUR):
        run(k, k.g.loop.coro(k.g))
    assert ig.get(2)["state"] == "moved"


def test_a_file_the_bot_cant_copy_keeps_the_post_for_staff():
    bug = Post(2, *BUG, files=[shot("one.png"), shot("huge.mov", "video/quicktime", 99_000_000)])
    k = world(bug)
    run(k, k.g.on_thread_create(bug))
    run(k, k.g.moved(2, {"id": 67, "thread_id": 777, "created": db.now()}))
    assert ig.get(2)["state"] == "moved" and not bug.deleted, "the clip is only in the post: it stays"
    assert k.desk.send.call_args.kwargs["files"] == ["file:one.png"] and bug.sent[0].delete.called
    said = logged(k)
    assert "is ticket 0067 now, but 1 of its files could not be copied" in said and bug.jump_url in said
    with mock.patch.object(db, "now", return_value=db.now() + 25 * HOUR):
        run(k, k.g.loop.coro(k.g))
    assert not bug.deleted and not k.user(AUTHOR).send.called
    # the ticket's post can't be reached, or Discord refuses the files: the same
    for desk in (None, NS(send=mock.AsyncMock(side_effect=discord.HTTPException(NS(status=413, reason="x"), "big")))):
        again = Post(3, *BUG, files=[shot("one.png")])
        k.threads[3] = again
        db.run("DELETE FROM ideas_gate WHERE thread_id=3")
        run(k, k.g.on_thread_create(again))
        k.tickets.fetch_thread = mock.AsyncMock(return_value=desk)
        run(k, k.g.moved(3, {"id": 68, "thread_id": 778, "created": db.now()}))
        assert not again.deleted and "ticket 0068 now, but 1 of its files" in logged(k)
    # a post without pictures needs no ticket post at all
    plain = Post(4, *BUG)
    k.threads[4] = plain
    run(k, k.g.on_thread_create(plain))
    run(k, k.g.moved(4, {"id": 69, "thread_id": None, "created": db.now()}))
    assert plain.deleted


def test_staff_mark_a_post_by_hand():
    idea = Post(1, "Add the A350", "Please add it")
    k = world(idea)
    it = press(k, OTHER, idea)
    run(k, k.g.mark_menu(it, idea.first))
    assert it.response.send_message.call_args.args[0] == "Staff only." and ig.get(1) is None
    it = press(k, STAFF, Post(50, "x", parent=77))
    run(k, k.g.mark_menu(it, None))
    assert "post in #ideas" in it.response.send_message.call_args.args[0]
    it = press(k, STAFF, idea)
    run(k, k.g.mark_menu(it, idea.first))
    r = ig.get(1)
    assert r["verdict"] == "bug" and r["state"] == "open" and r["why"] == "a staff member marked it"
    assert "This looks like a bug report" in words(idea.sent[0].kw["view"]) and "marked by <@13>" in logged(k)
    assert "24 hours" in it.followup.send.call_args.args[0]
    it = press(k, STAFF, idea)
    run(k, k.g.mark_menu(it, idea.first))
    assert "already" in it.response.send_message.call_args.args[0] and len(idea.sent) == 1
    # a post the bot only asked about: the question goes, the card comes
    asked = Post(7, "Autopilot doesn't hold the speed", "")
    k.threads[7] = asked
    run(k, k.g.on_thread_create(asked))
    run(k, k.g.mark_menu(press(k, STAFF, asked), asked.first))
    assert asked.sent[0].delete.called and ig.get(7)["verdict"] == "bug" and len(asked.sent) == 2


def test_suggest_and_bug_commands():
    k = world()
    forum = NS(id=FORUM)

    def form(title, body):
        with mock.patch.object(fmod.FeedbackModal, "__init__", lambda self, kind="Suggestion": None):
            m = fmod.FeedbackModal()
        m.kind, m.head, m.body = "Suggestion", NS(value=title), NS(value=body)
        return m

    it = NS(guild=NS(id=1), user=k.user(AUTHOR), client=k.g.bot, response=NS(send_message=mock.AsyncMock()))
    with mock.patch.object(fmod, "channel", lambda g, key: forum), mock.patch.object(fmod, "submit", mock.AsyncMock()) as sub, \
            mock.patch.object(fmod.discord, "ForumChannel", NS):
        asyncio.run(form("Add the A350", "Please add it").on_submit(it))
        assert sub.call_args.args[1:] == ("Suggestion", "Add the A350", "Please add it")
        asyncio.run(form(*BUG).on_submit(it))
        assert sub.call_count == 1, "a bug report is not posted"
    said = it.response.send_message.call_args.kwargs
    assert said["ephemeral"] and "bug report" in said["embed"].title
    assert [c.label for c in said["view"].children] == ["Report it in a ticket", "It's an idea: post it"]
    # the member posts it as an idea anyway: staff get the two buttons
    post = Post(30, BUG[0])
    k.threads[30] = post
    a, b, c = patched(k)
    with a, b, c, mock.patch.object(fmod, "post_feedback", mock.AsyncMock(return_value=post)):
        asyncio.run(fmod.posted(NS(client=k.g.bot, user=k.user(AUTHOR)), "Suggestion", BUG[0], BUG[1], "it says bug"))
    assert ig.get(30)["state"] == "kept" and "The author says it is an idea" in logged(k)
    # /bug and the Support menu share one road into a topic
    cog = NS(blocked_reason=lambda u, topic="": "You are blocked.")
    it = NS(user=k.user(AUTHOR), client=NS(get_cog=lambda n: cog), guild=None,
            response=NS(send_message=mock.AsyncMock(), send_modal=mock.AsyncMock()))
    asyncio.run(tk.start_topic(it, "bug"))
    assert it.response.send_message.call_args.args[0] == "You are blocked."
    cog.blocked_reason = lambda u, topic="": None
    topics = {"bug": {"key": "bug", "label": "Bug or glitch"}}
    with mock.patch.object(tk, "topics", lambda: topics), mock.patch.object(tk, "knows_roblox", lambda i: True), \
            mock.patch.object(tk.hc, "enabled", lambda: True), mock.patch.object(tk.hc, "has_topic", lambda key: True), \
            mock.patch.object(tk.hcui, "list_card", lambda key: f"list:{key}"):
        asyncio.run(tk.start_topic(it, "bug"))
        assert it.response.send_message.call_args.kwargs["view"] == "list:bug", "the Help Center's fixes come first"
        asyncio.run(tk.start_topic(it, "bug", "my own words about it"))
        sent = it.response.send_modal.call_args.args[0]
        assert sent.details.default == "my own words about it", "their words are there: the form, no list"


def test_fill_and_quote():
    assert ig.fill("Title", "") == "Title" and ig.fill("Title", "title") == "Title"
    assert ig.fill("Title", "Title and more") == "Title and more" and ig.fill("", "body") == "body"
    assert ig.fill("Title", "body") == "Title\nbody" and len(ig.fill("T", "x" * 5000)) == ig.FORM
    assert ig.quote("a  b\nc") == "a b c" and len(ig.quote("x" * 999)) == 300 and ig.quote("x" * 999).endswith("…")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
    print(f"{len(tests)} tests ok")
