"""Quality Assurance, pressed through like a real person (tests/world.py): the first day to Staff, Staff to Senior, a bug
from new to gone, a fix that is tested and signed, the next update, a test together.
Nothing connects to Discord: python tests/test_journey_qa.py"""
from world import DALZ, KIAN, MAIN, before_the_launch, look, play_all, sample

FLIGHT = "Palanga, two flights on my phone, all fine."


async def questions(w):
    assert not [x for x in w.mod("cogs.teamsettings").load_file(sample(), KIAN) if "not saved" in x]


async def fixes(w, n: int = 5):
    """n bugs are fixed and wait for a test. Kian lets the testers in the test game first (it is on the desk, **Done**)."""
    dd, names = w.bot.get_cog("DevDesk"), ("Stairs don't count", "Bags stop at the belt", "The fuel truck drives through a wing",
                                           "The phone menu closes", "No sound after a respawn", "A door stays open")
    for t in names[:n]:
        await dd.new_item("bug", t, "It happens every time.", by=KIAN)
    await w.settle()
    await dd.mark_fixed("\n".join(f"DEV-{i}: try it at two airports" for i in range(1, n + 1)), KIAN)
    await w.settle()
    await w.person(KIAN).desk(2)


def post(w, forum: str, word: str):
    """The post in a forum with this word in its name."""
    found = [t for t in w.posts(forum) if word in t.name]
    assert found, f"no post '{word}' in {[t.name for t in w.posts(forum)]}"
    return found[-1]


async def test_the_first_day_to_staff(w):
    """A Trainee who reads nothing and presses the main button gets through the whole training."""
    mara, sam = await w.staff("Mara", "qa", "head"), await w.staff("Sam", "qa", "senior")
    await questions(w)
    tom = await w.staff("Tom", "qa", "trainee")
    await fixes(w)
    tr, crew = w.mod("training"), w.mod("crew")
    list_of = lambda: tr.status(tr.get(tom.id))     # noqa: E731
    assert tom.sees("crew_room") and tom.sees("test_board") and not tom.sees("management") and not tom.sees("help_desk")
    await tom.desk()
    for _ in range(9):                              # a few short pages, one press each
        await tom.next()
        if list_of()["read"]:
            break
    assert list_of()["read"], tom.card
    tried = 0
    for _day in range(9):
        if all(v for k, v in list_of().items() if k != "ready"):
            break
        await tom.desk(1)
        if "Right" in tom.labels:                   # the quiz, the first time with one wrong answer too many
            tried += 1
            for n in range(5):
                await tom.press("Wrong" if tried == 1 and n < 2 else "Right")
        else:
            await tom.turn()
        for _ in range(2):
            await sam.turn(2)                       # the buddy signs what Tom sent
        await w.wait(days=1)
    assert tried == 2 and all(v for k, v in list_of().items() if k != "ready"), list_of()
    assert crew.get(tom.id).rank == "trainee", "nobody becomes Staff by themselves"
    for p in (sam, mara):                           # the buddy says Tom is ready, the Head signs
        for _ in range(2):
            await p.turn(2)
    assert crew.get(tom.id).rank == "junior" and "Staff" in tom.roles() and "Trainee" not in tom.roles(), tom.roles()
    await tom.desk()
    assert "test round" in tom.card and "of your first 3" not in tom.card, tom.card


@before_the_launch
async def test_a_tester_for_a_while(w):
    """Somebody new who nobody told a thing, before the launch: right click, "Make tester". They only ever press the
    blue button, and end up in the test game with 5 fixes. No training, no buddy, no quiz."""
    kian, db = w.person(KIAN), w.mod("db")
    mara = await w.staff("Mara", "qa", "head")
    dd = w.bot.get_cog("DevDesk")
    for t in ("Cargo door stays open", "Cargo belt runs backwards", "Cargo loader sinks", "Cargo boxes float", "Cargo net missing",
              "Cargo hatch button dead", "Cargo lights flicker"):
        await dd.new_item("bug", t, "It happens every time.", by=KIAN, area="Cargo")
    await w.settle()
    await dd.mark_fixed("\n".join(f"DEV-{i} fixed. Test: try it at two airports" for i in range(1, 8)), KIAN)
    await kian.desk(2)                                            # Mara gets in the test game
    tom = await w.new("Tom")
    await kian.menu_on(tom.id, "Make tester")                    # they are only in the main server
    assert "Welcome, tester" in tom.dm and "buddy" not in tom.dm, (tom.dm, [look(m) for m in tom.dms], kian.card)
    await tom.set_up()
    assert "try what we fixed" in tom.dm and "buddy" not in tom.dm, tom.dm
    await tom.desk()
    assert "Link your Roblox" in tom.card, tom.card               # we don't know who they are on Roblox
    db.run("INSERT INTO links VALUES(?,?,?,?)", tom.id, 77, "tom_flies", w.now)
    w.bot.dispatch("roblox_linked", tom.member(MAIN), 77)
    await w.settle()
    assert "tom_flies" in kian.dm and "test game" in kian.dm, kian.dm
    await tom.desk()
    assert "opens for you soon" in tom.card and "Link your Roblox" not in tom.card, tom.card
    await kian.desk(2)                                            # "Let Tom in the test game", Done
    await w.settle()
    assert "open for you" in tom.dm, tom.dm
    await tom.press("Start", on="dm")
    assert "## Test" in tom.card, tom.card
    await tom.next()
    for word in ("How it works", "Try this", "try it at two airports", "Test these 5 fixes"):
        assert word in tom.card, tom.card
    assert "Open airportsim 2" in tom.labels
    for n in range(5):
        await tom.press("Hand in")
        await tom.fill("It works", "PC", "Two flights, all fine both times.")
    assert "Test" in tom.card and w.mod("retest").tested_by(tom.id) == 5, tom.card
    await mara.desk()
    assert "Sign 5 things" in mara.card, mara.card
    await tom.desk(1)                                             # the next ones, without the explanation
    assert "How it works" not in tom.card and "Test these 2 fixes" in tom.card, tom.card
    assert not w.mod("training").running(tom.id) and "Training" not in tom.card


async def test_taken_and_forgotten(w):
    """Somebody takes fixes and does nothing: they go back by themselves. Who hands something in keeps the rest."""
    rt, crew = w.mod("retest"), w.mod("crew")
    await w.staff("Mara", "qa", "head")
    tess = await w.staff("Tess", "qa", "junior")
    await fixes(w)
    now = lambda: {c["held_by"] for c, _ in rt.board()["now"]}      # noqa: E731
    rt.take_pack(DALZ, 99)
    assert now() == {DALZ}
    await w.wait(minutes=20)
    assert not now(), "a look by Dalz is over after 15 minutes"
    mine = rt.take_pack(tess.id, 2)
    assert len(mine) > 1, mine
    await w.wait(minutes=100)
    rt.record(mine[0][1]["id"], tess.id, True, "Two flights, fine")
    await w.wait(minutes=100)
    assert len(rt.held(tess.id)) == len(mine) - 1, "handed one in: the clock started again"
    await w.wait(minutes=30)
    assert not now() and not rt.held(tess.id)


async def test_needs_more_time(w):
    """The buddy isn't sure yet: 2 more tasks. They count like the first three, and after them Tom is Staff."""
    mara, sam = await w.staff("Mara", "qa", "head"), await w.staff("Sam", "qa", "senior")
    await questions(w)
    tom, tr, crew, db = await w.staff("Tom", "qa", "trainee"), w.mod("training"), w.mod("crew"), w.mod("db")
    tr.mark_guide(tom.id)
    steps = list(range(len(tr.steps_of(tr.get(tom.id)))))
    for n, part in ((1, "watch"), (2, "solo"), (3, "solo"), (4, "solo")):
        tr.add_task(tom.id, part, sam.id, f"task:{900 + n}")
    db.run("UPDATE hq_training SET ticks=?, quiz=100 WHERE user_id=?", str(steps), tom.id)
    await w.bot.get_cog("Growth").check_ready(tom.id)
    await sam.desk(1)
    await sam.press("Needs more time")
    assert "2" in tom.dm and "more tasks" in tom.dm, tom.dm
    for n in (4, 5):
        await tom.desk()
        assert f"Task {n} of your first 5" in tom.card and "Your buddy looks at it" in tom.card, tom.card
        await tom.next()
        await tom.press("Hand in")
        await tom.fill("yes", FLIGHT)
        await sam.desk(1)
        assert FLIGHT in sam.card, sam.card
        await sam.press("Good")
        assert len(tr.jl(tr.get(tom.id)["solo"])) == n, "this one got a yes too"
        await w.wait(days=1)
    await sam.desk(1)
    await sam.press("Ready")
    await mara.desk(1)
    await mara.press("Sign")
    assert crew.get(tom.id).rank == "junior", tr.lines(tr.get(tom.id))


async def test_nobody_there_to_be_a_buddy(w):
    """The first one in a department: every text names somebody who exists, and Kian or Dalz says yes."""
    await questions(w)
    tom, d = await w.staff("Tom", "qa", "trainee"), w.person(DALZ)
    tr = w.mod("training")
    tr.mark_guide(tom.id)
    assert not tr.get(tom.id)["buddy_id"]
    await tom.desk()
    assert "Watch somebody do a task" in tom.card and "buddy" not in tom.card.lower(), tom.card
    await tom.next()
    assert "buddy" not in tom.card.lower(), tom.card
    await tom.press("I watched one")
    assert "Kian or Dalz says yes" in tom.card and "Kian or Dalz looks at it" in tom.card, tom.card
    await d.desk(1)
    for _ in range(3):
        if "Yes" in d.labels and "watched somebody" in d.card:
            break
        await d.turn()
        await d.desk(1)
    await d.press("Yes")
    assert tr.status(tr.get(tom.id))["watch"]


async def test_sent_back_and_forgotten(w):
    """Sent back on Friday, done on Monday. After a week it is off the desk, and nothing says "finished already"."""
    await w.staff("Mara", "qa", "head")
    sam = await w.staff("Sam", "qa", "senior")
    await questions(w)
    tom, ms, db = await w.staff("Tom", "qa", "trainee"), w.mod("missions"), w.mod("db")
    tr = w.mod("training")
    tr.mark_guide(tom.id)
    db.run("UPDATE hq_training SET shadow='[1]' WHERE user_id=?", tom.id)

    async def sent_back():
        await tom.desk(1)
        assert "Full test round" in tom.card, tom.card
        await tom.press("Hand in")
        await tom.fill("yes", FLIGHT)
        assert "Your buddy looks at it" in tom.card, tom.card
        await sam.desk(1)
        assert FLIGHT in sam.card
        await sam.press("Send back")
        await sam.fill("Say which plane you took.")
    await sent_back()
    await w.wait(days=3)
    await w.tick("Missions")
    await tom.desk()
    assert "Do it again" in tom.card and "which plane" in tom.card, tom.card
    await tom.next()
    await tom.press("Hand in")
    await tom.fill("yes", FLIGHT + " I took the A320neo.")
    await sam.desk(1)
    await sam.press("Good")
    assert ms.checked_tasks(tom.id) == 1
    await w.wait(days=1)
    await sent_back()
    await w.wait(days=8)
    await w.tick("Missions")
    await tom.desk()
    assert "Do it again" not in tom.card and "Full test round" in tom.card, tom.card
    await tom.next()
    assert "finished already" not in tom.card, tom.card


async def test_staff_to_senior(w):
    """20 tasks, 30 days and no warning: the desk offers the test by itself. One try a week. Kian or Dalz signs."""
    await w.staff("Mara", "qa", "head")
    await questions(w)
    tess = await w.staff("Tess", "qa", "junior", days=70)
    crew, gr = w.mod("crew"), w.mod("growth")
    await tess.desk()
    assert "Senior" not in tess.card, "not before the tasks are there"
    for i in range(22):
        crew.work(tess.id, "fix_pack", f"t{i}")

    async def five_cases(right: bool):
        await tess.desk(2)
        for n in range(5):
            good = gr.test_of(tess.id)["cases"][n]["right"] == gr.SIGNED
            await tess.press("Sign" if good or not right else "Send back")
    await five_cases(False)
    assert "Try again" not in tess.labels and crew.get(tess.id).rank == "junior"
    await tess.desk()
    assert "Become a Senior" not in tess.card, "the next try is in a week"
    await w.wait(days=8)
    await five_cases(True)
    d = w.person(DALZ)
    for _ in range(3):
        await d.turn(2)
    assert crew.get(tess.id).rank == "senior" and "Senior" in tess.roles() and "Staff" not in tess.roles(), tess.roles()


async def test_one_of_three_counts_too(w):
    """Somebody tests one fix of three, closes Discord and forgets the rest: the day and the task count, the rest goes back."""
    sam, tess = await w.staff("Sam", "qa", "senior"), await w.staff("Tess", "qa", "junior", days=5)
    await fixes(w, 3)
    await tess.desk(1)
    await tess.press("Hand in")
    await tess.answer("La Palma, twice, on a phone. It works.")
    crew, retest = w.mod("crew"), w.mod("retest")
    assert len(crew.active_days(tess.id, crew.this_week())) == 1 and crew.finished(tess.id) == 1
    assert len(retest.held(tess.id)) == 2
    await w.wait(days=3)
    await w.round()
    assert not retest.held(tess.id) and len(retest.board()["wait"]) == 2
    await sam.desk(1)
    await sam.press("Sign")
    await tess.desk()
    assert "Nice work" in tess.card, tess.card


async def test_a_bug_from_new_to_gone(w):
    """Tess reports it, Tim makes it happen, Sam signs. Kian fixes it, Tess tests, Sam signs: gone. Two names, twice."""
    sam, tess, tim = await w.staff("Sam", "qa", "senior"), await w.staff("Tess", "qa", "junior"), await w.staff("Tim", "qa", "junior")
    k = w.person(KIAN)
    await k.desk(2)                                             # they may open the test game
    await w.round()
    await tess.press("Report a bug", on=w.in_channel(w.posts("qa_bugs")[0].id)[0])
    await tess.fill("Stairs don't count at La Palma", "1. Park the stairs.\n2. Look at the task.\nIt stays open.", "PC", "Every time")
    tags = lambda: {x.name for x in post(w, "qa_bugs", "Stairs").applied_tags}      # noqa: E731
    assert "New" in tags()
    await tess.desk()
    assert "Prove a bug" not in tess.card, "nobody proves their own bug"
    await tim.desk(2)
    await tim.fill("2: a big thing doesn't work", "PC, A320. The stairs stood a bit to the left, 3 of 3.")
    assert "Real" in tags() and not [t for t in w.posts("dev_board") if "Stairs" in t.name], "a Senior signs first"
    await sam.turn(2)
    item = post(w, "dev_board", "Stairs")
    assert "With devs" in tags()
    await k.press("It's fixed", on=w.in_channel(item.id)[0])
    if k.form:
        await k.fill()
    assert "Fixed" in tags()
    await tess.turn(1)
    if tess.form is None and "Hand in" in tess.labels:
        await tess.press("Hand in")
        await tess.fill("It works", "PC", "La Palma, both sides of the door, twice.")
    assert "Fixed" in tags(), "a Staff member can't mark it as tested alone"
    await sam.turn(2)
    assert [r["state"] for r in w.mod("db").q("SELECT state FROM qa_bugs")] == ["verified"]
    assert "**It works.**" in "\n".join(look(m) for m in w.in_channel(item.id))


async def test_two_testers_cant_make_it_happen(w):
    """Then the one who found it gets one question. They say more, and everybody tries again."""
    sam, tess = await w.staff("Sam", "qa", "senior"), await w.staff("Tess", "qa", "junior")
    tim, tia, amy = await w.staff("Tim", "qa", "junior"), await w.staff("Tia", "qa", "junior"), await w.new("Amy")
    await w.person(KIAN).desk(2)
    await w.round()
    qa, crew = w.mod("qa"), w.mod("crew")
    cog = w.bot.get_cog("QA")

    async def bug(title: str, who, source: str) -> int:
        r = qa.add(title, "It happens every time.", reporter=who.id, source=source)
        await cog.post_bug(r["id"])
        return r["id"]

    async def not_for(title: str, *who):
        for p in who:
            await p.press("Not for me", on=w.in_channel(post(w, "qa_bugs", title).id)[1])
            await p.fill("PC, A320 at Palanga. I tried it 3 times, all fine.")

    # a player's bug: one message with two buttons, and what they say goes to the post
    a = await bug("The stairs don't count", amy, "ticket")
    await not_for("stairs", tess)
    assert not amy.dms, "one tester is not enough to ask"
    await not_for("stairs", tim)
    assert "We can't make it happen" in amy.dm and "The stairs don't count" in amy.dm, amy.dm
    assert "The bot asked the one who found it" in look(w.in_channel(post(w, "qa_bugs", "stairs").id)[1])
    done = crew.finished(tess.id)
    await amy.press("Tell us more", on=amy.dms[-1])
    await amy.fill("iPad. I land at La Palma.\nI open the door and call the stairs. @everyone")
    assert "Thank you" in amy.card and "You get a message when it's fixed" in amy.card and "My Desk" not in amy.card
    said = look(w.in_channel(post(w, "qa_bugs", "stairs").id)[-1])
    assert "> iPad. I land at La Palma.\n> I open the door" in said, said
    assert qa.get(a)["state"] == "new" and qa.jl(qa.get(a)["norepro"]) == []
    await w.wait(days=1)
    await tess.press("It happens for me too", on=w.in_channel(post(w, "qa_bugs", "stairs").id)[1])
    await tess.fill("2: a big thing doesn't work", "iPad at La Palma. 3 of 3 now.")
    assert qa.get(a)["state"] == "reproduced" and crew.finished(tess.id) == done + 1, "the second try is a new task"

    # a tester's own bug: it is on My Desk too. This one is gone by now.
    b = await bug("The horn stays on", tia, "tester")
    await not_for("horn", tess, tim)
    await tia.desk()
    assert "Say more about your bug" in tia.card, tia.card
    await tia.next()
    assert tia.form["title"] == "Tell us more"
    await tia.press("It's gone now", on=tia.dms[-1])
    assert qa.get(b)["state"] == "closed" and "Good to know" in tia.card
    await tia.desk()
    assert "Say more" not in tia.card

    # nobody answers: it closes after a week, and an answer after that opens it again
    c = await bug("The map is empty", amy, "ticket")
    await not_for("map", tess, tim)
    await w.wait(days=8)
    await w.tick("QA")
    assert qa.get(c)["state"] == "closed"
    await amy.press("Tell us more", on=amy.dms[-1])
    await amy.fill("On my phone, right after I join. The whole map is grey.")
    assert qa.get(c)["state"] == "new"
    assert not [x for x in amy.dms if "Tell us more" in look(x)], "an answered message has no buttons left"
    assert sam.id and not w.problems, w.problems


async def test_a_long_list_stays_short(w):
    """Many fixes wait for the next update: five names on the card, and how many more."""
    await w.staff("Mara", "qa", "head")
    await fixes(w, 6)
    await w.bot.get_cog("DevDesk").new_item("bug", "The seventh [odd] one", "It happens every time.", by=KIAN)
    await w.settle()
    await w.bot.get_cog("DevDesk").mark_fixed("DEV-7: look at it", KIAN)
    await w.round()
    card = look(w.panel("next_update"))
    assert card.count("\n- ") + card.startswith("- ") == 6 and "- and 2 more" in card, card
    page = w.mod("cogs.nextupdate")
    page.SHOW, before = 3, page.SHOW                       # a shorter list after an update of the bot: the card follows by itself
    await w.bot.get_cog("NextUpdate").post()
    page.SHOW = before
    assert "- and 4 more" in look(w.panel("next_update")), look(w.panel("next_update"))
    await w.bot.get_cog("DevDesk").new_item("bug", "The eighth [odd] one", "**What happens**\nIt blinks.", by=KIAN)
    await w.round()
    board = look(w.panel("dev_desk_board"))
    assert board.count("The eighth (odd) one") == 1 and "discord.com/channels/" in board, f"the title is the link: {board}"
    item = next(t for t in w.posts("dev_board") if "eighth" in t.name)
    assert look(w.in_channel(item.id)[0]).count("What happens") == 1, look(w.in_channel(item.id)[0])


async def test_an_update_waits_for_every_signature(w):
    mara, hana = await w.staff("Mara", "qa", "head"), await w.staff("Hana", "support", "head")
    sam, tess = await w.staff("Sam", "qa", "senior"), await w.staff("Tess", "qa", "junior")
    await fixes(w, 2)
    await w.round()
    board = lambda: look(w.panel("next_update"))                # noqa: E731
    await tess.press("Sign my part", on=w.panel("next_update"))
    assert "The Head signs this" in tess.card
    await mara.press("Sign my part", on=w.panel("next_update"))
    await mara.press("Not yet")
    await mara.fill("Two fixes wait for a test.")
    await w.settle()
    assert "Two fixes wait for a test." in board(), board()
    for p in (tess, tess, sam, sam):
        await p.turn(2)
    await mara.press("Sign my part", on=w.panel("next_update"))
    await mara.press("Sign")
    await hana.press("Sign my part", on=w.panel("next_update"))
    await hana.press("Sign")
    await w.settle()
    nu = w.mod("nextupdate")
    assert [nu.line(t).state for t in ("qa", "support", "media")] == ["signed", "signed", "closed"]
    assert "Two fixes wait" not in board()
    w.bot.dispatch("game_updated", "2027-01-01T00:00:00Z", "2027-01-07T00:00:00Z")
    await w.settle()
    assert "Stairs don't count" not in board(), "it went out: the card starts again"
    assert "in the game" in "\n".join(look(m) for m in tess.dms), "whoever tested a fix hears that it is out"


if __name__ == "__main__":
    play_all(globals())
