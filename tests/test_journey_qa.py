"""Quality Assurance, pressed through like a real person (tests/world.py): the first day to Staff, Staff to Senior, a bug
from new to gone, a fix that is tested and signed, the next update, a test together.
Nothing connects to Discord: python tests/test_journey_qa.py"""
from world import DALZ, KIAN, look, play_all, sample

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
