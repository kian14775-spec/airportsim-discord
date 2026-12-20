"""Life on staff, pressed through like a real person (tests/world.py): the form to the first day, time off, quiet weeks, a
warning with both sides, a pause, a seat that ends with two names, leaving and coming back, closed DMs, and the launch.
Nothing connects to Discord: python tests/test_journey_people.py"""
from world import DALZ, HQ, KIAN, MAIN, before_the_launch, buttons, look, play_all, sample


async def my_people(head, name: str):
    """The Head opens one of their people."""
    await head.desk()
    await head.press("More")
    await head.press("Open", by="My people")
    await head.choose(name)


async def test_from_the_form_to_the_first_day(w):
    """A round opens, two people apply, the team reads, the Head picks the best one, a try-out, two names, the first day."""
    hank, sam = await w.staff("Hank", "qa", "head"), await w.staff("Sam", "qa", "senior")
    w.mod("cogs.teamsettings").load_file(sample(), KIAN)
    crew = w.mod("crew")
    await hank.desk()
    await hank.press("More")
    await hank.press("Open", by="New people")
    await hank.fill("2 people", "7 days")
    await w.settle()
    ch = next(c for c in w.bot.get_guild(MAIN).text_channels if "hiring" in c.name)
    card = next(m for m in w.in_channel(ch.id) if buttons(m))
    apply = buttons(card)[0]["label"]
    ada, cal, new = await w.new("Ada"), await w.new("Cal"), await w.new("Newbie", joined_days=0, old_days=1)
    await ada.press(apply, on=card)
    await ada.fill("UTC+2", "weekdays after 17:00", "I love finding bugs in games", "no, first time", "6 months")
    await ada.press("Page 2")
    await ada.answer("I would write what I did, step by step, and add a picture.")
    await cal.press(apply, on=card)
    await cal.fill("UTC", "never", "idk", "", "1 week")
    await cal.press("Page 2")
    await cal.answer("idk")
    await new.press(apply, on=card)
    assert new.form is None, "accounts made yesterday can't apply"
    for p in (sam, hank):
        await p.desk(1)
        for _ in range(2):
            bad = "> never" in p.card
            await p.press("No" if bad else "Yes")
            if p.form:
                await p.fill("No time, and one word answers")
    await w.wait(days=8)
    await w.tick("Hiring")
    await hank.desk(1)
    await hank.press("Send it to the best one")
    assert "try-out" in ada.dm.lower() or "task" in ada.dm.lower(), ada.dm
    await ada.press(buttons(ada.dms[-1])[0]["label"], on="dm")
    await ada.answer("The stairs jump when I land at La Palma. I was on PC. I try it again with two accounts.")
    await hank.desk(1)
    await hank.press("Hire")
    if hank.form:
        await hank.answer("Clear and kind.")
    assert crew.get(ada.id) is None or crew.get(ada.id).rank == "trainee"
    if crew.get(ada.id) is None:                    # the second name
        for p in (sam, w.person(KIAN)):
            await p.turn(2)
    s = crew.get(ada.id)
    assert s and (s.team, s.rank, s.status) == ("qa", "trainee", "active") and not crew.get(cal.id)
    assert ada.member(HQ) is not None or "Staff HQ" in ada.dm or buttons(ada.dms[-1]), ada.dm


async def test_the_head_picks_by_hand(w):
    """The form closes early, the Head picks the people, somebody needs more time, and the rest gets a kind answer."""
    hana, sol = await w.staff("Hana", "support", "head"), await w.staff("Sol", "support", "senior")
    w.mod("cogs.teamsettings").load_file(sample(), KIAN)
    crew, long = w.mod("crew"), "I ask what they did before it broke. Then I try the same steps on my phone. " * 9
    await hana.desk()
    await hana.press("More")
    await hana.press("Open", by="New people")
    await hana.fill("1 person", "7 days")
    await w.settle()
    ch = next(c for c in w.bot.get_guild(MAIN).text_channels if "hiring" in c.name)
    card = next(m for m in w.in_channel(ch.id) if buttons(m))
    them = [await w.new(n) for n in ("Ada", "Ben", "Cal")]
    for p in them:
        await p.press(buttons(card)[0]["label"], on=card)
        await p.fill("UTC+2", "weekdays after 17:00", "I like to help people", "no, first time", "6 months")
        await p.press("Page 2")
        await p.answer(long[:500])
    ada, ben, cal = them
    await hana.press("More")
    await hana.press("Open", by="New people")
    assert "3 forms so far" in hana.card, hana.card
    await hana.press("Close now")
    assert "Next: read them all" in hana.card and not [m for m in w.in_channel(ch.id) if buttons(m)]
    for p in (hana, sol):
        await p.desk(1)
        for i in range(3):
            if i == 0:
                await p.press("Read it all")
                assert "I try the same steps" in p.card, p.card
                while "Next page" in p.labels:
                    await p.press("Next page")
                await p.press("Back")
            await p.press("Yes")
    await hana.desk(1)
    assert "Who gets the try-out?" in hana.card, hana.card
    await hana.press("Pick myself")
    await hana.fill(["Form 2"])
    assert "Sent to 1 person" in hana.card and "task" in ben.dm.lower() and "task" not in ada.dm.lower(), (hana.card, ben.dm)
    await w.wait(days=5)
    await w.tick("Hiring")
    await hana.desk(1)
    assert "No answer. The time is over." in hana.card, hana.card
    await hana.press("2 more days")
    assert "They got 2 more days." in hana.card and "Read 1 try-out" not in hana.card, hana.card
    await w.wait(days=3)
    await hana.desk()
    await hana.next()
    for _ in range(3):
        if "Not this time" in hana.labels:
            break
        await hana.press("Back") if "Back" in hana.labels else await hana.press("Something else")
    await hana.press("Not this time")
    await hana.fill("Start a day earlier next time.")
    assert "Start a day earlier next time." in ben.dm and "try again from" in ben.dm, ben.dm
    await hana.desk(1)
    await hana.press("Pick myself" if "Pick myself" in hana.labels else "Give someone a try-out")
    await hana.fill(["Form 1"])
    await ada.press(buttons(ada.dms[-1])[0]["label"], on="dm")
    await ada.answer("I say hi, ask for a picture, and look it up in the Help Center.")
    await hana.desk(1)
    await hana.press("Hire")
    assert crew.get(ada.id).rank == "trainee" and "Hired: Ada" in hana.card, hana.card
    await hana.press("Send it") if "Send it" in hana.labels else None
    await hana.desk()
    if "Answer the" in hana.card:
        await hana.next()
        await hana.press("Send it")
    assert "Not this time" in cal.dm and crew.get(cal.id) is None, cal.dm


async def test_time_off(w):
    """Up to two weeks just counts. Longer: the Head says yes. Nobody is asked anything while they are away."""
    hank, jay = await w.staff("Hank", "qa", "head"), await w.staff("Jay", "qa", "junior", days=40)
    await jay.desk()
    await jay.press("More")
    await jay.press("Pick days")
    await jay.fill("Tomorrow", "1 week")
    await w.wait(days=1)
    await w.round()
    await jay.desk()
    assert "Enjoy your time off" in jay.card
    await jay.press("I'm back")
    assert "Enjoy your time off" not in jay.card
    await jay.press("More")
    await jay.press("Pick days")
    await jay.fill("Today", "2 months")
    await jay.desk()
    assert "Enjoy your time off" not in jay.card, "two months: the Head decides"
    await hank.turn(2)
    await jay.desk()
    assert "Enjoy your time off" in jay.card
    await w.wait(days=15)
    await w.round()
    assert w.mod("crew").get(jay.id).status == "active" and "missed you" not in jay.dm


async def test_quiet_weeks(w):
    """One quiet week: a friendly message. Two: a Senior asks. Nobody loses a seat by itself."""
    sam, lia = await w.staff("Sam", "qa", "senior"), await w.staff("Lia", "qa", "junior", days=40)
    asked = []
    for _ in range(4):
        await w.wait(days=7)
        await w.round()
        await sam.desk()
        asked.append("Lia" in sam.card)
        await sam.turn()                            # (Sam does what the desk says)
    assert "We missed you last week" in "\n".join(look(m) for m in lia.dms)
    assert asked.index(True) >= 2, "first the bot writes to Lia, a week later Sam is asked to"
    assert w.mod("crew").get(lia.id).status == "active", "a person decides, never the bot"


async def test_a_warning_has_two_sides_and_two_names(w):
    hank, hana = await w.staff("Hank", "qa", "head"), await w.staff("Hana", "support", "head")
    lia = await w.staff("Lia", "qa", "junior", days=40)
    await my_people(hank, "Lia")
    await hank.press("Give a warning")
    await hank.fill("Told a player to shut up in #general.")
    assert w.mod("db").one("SELECT 1 FROM seat_log WHERE user_id=? AND what='Warning'", lia.id) is None
    await lia.desk(1)
    await lia.fill("I was angry, sorry.")
    await hana.desk(1)
    assert "I was angry, sorry." in hana.card and "shut up" in hana.card, hana.card
    await hana.press("Sign")
    assert w.mod("db").one("SELECT 1 FROM seat_log WHERE user_id=? AND what='Warning'", lia.id) is not None
    assert "warning" in lia.dm.lower()


async def test_a_pause_and_the_end_of_a_seat(w):
    """Paused = no access, Kian and Dalz hear both sides. Ending a seat for good = Kian or Dalz sign what the Head asks."""
    hank, lia = await w.staff("Hank", "qa", "head"), await w.staff("Lia", "qa", "junior", days=40)
    k, d, crew = w.person(KIAN), w.person(DALZ), w.mod("crew")
    await k.desk(2)                                 # (the test game)
    await my_people(hank, "Lia")
    await hank.press("Pause")
    await hank.fill("Shared a test link")
    assert crew.get(lia.id).status == "paused" and not lia.sees("crew_room") and not lia.sees("test_board")
    await lia.desk()
    await lia.press("Write it")
    await lia.fill("I shared it by mistake and took it down right away.")
    await k.desk(1)
    assert "by mistake" in k.card
    await k.press("Let them back")
    if k.form:
        await k.fill("It was a mistake, they took it down.")
    assert crew.get(lia.id).status == "active" and lia.sees("crew_room")
    await my_people(hank, "Lia")
    await hank.press("End their seat")
    await hank.fill("Doesn't answer for weeks")
    assert crew.get(lia.id).status == "active", "one name is not enough"
    await d.desk()
    for _ in range(4):
        if "Yes, end their seat" in d.labels:
            break
        await d.next()
    await d.press("Yes, end their seat")
    if d.form:
        await d.answer("They had time to answer.")
    assert crew.get(lia.id).status == "former" and not lia.sees("crew_room") and "QA" not in lia.roles()


async def test_leaving_and_coming_back(w):
    hana, jay = await w.staff("Hana", "support", "head"), await w.staff("Jay", "support", "junior", days=40)
    crew = w.mod("crew")
    await jay.desk()
    await jay.press("More")
    await jay.press("Leave")
    await jay.fill("Today", "School", True)
    await jay.press("Yes, I leave")
    assert crew.get(jay.id).status == "former" and "Former Staff" in jay.roles(MAIN) and not jay.sees("help_desk")
    await w.wait(days=8)
    await jay.command("rejoin", gid=MAIN)
    await hana.desk(1)
    await hana.press("Welcome back")
    await w.settle()
    assert crew.get(jay.id).status == "active" and "Former Staff" not in jay.roles(MAIN) and jay.sees("help_desk")
    await jay.desk()
    assert "Finish your setup" in jay.card, jay.card


async def test_stay_after_all(w):
    """Leaving on a later day: the desk keeps a way back until then."""
    jay, crew = await w.staff("Jay", "support", "junior", days=40), w.mod("crew")
    await jay.desk()
    await jay.press("More")
    await jay.press("Leave")
    await jay.fill("In 2 weeks", "School", True)
    await jay.press("Yes, I leave")
    assert crew.get(jay.id).status == "active"
    await jay.desk()
    await jay.press("More")
    await jay.press("I'll stay")
    await w.wait(days=16)
    await w.round()
    assert crew.get(jay.id).status == "active" and "Former Staff" not in jay.roles(MAIN), jay.dm


async def test_a_buddy_shows_the_work(w):
    """A Trainee watches first. Their buddy hears it on the desk, with the three steps."""
    hana, sol = await w.staff("Hana", "support", "head"), await w.staff("Sol", "support", "senior")
    tia, tr = await w.staff("Tia", "support", "trainee"), w.mod("training")
    buddy = w.person(tr.running(tia.id)["buddy_id"])
    assert buddy.id in (hana.id, sol.id)
    for _ in range(8):                              # the pages come first
        if tr.next_part(tr.running(tia.id))[0] == "watch":
            break
        await tia.turn(8)
    assert tr.next_part(tr.running(tia.id))[0] == "watch", tia.card
    await buddy.desk()
    for _ in range(4):
        if "Show Tia a task" in buddy.card.split("[")[0]:
            break
        await buddy.press("Something else") if "Something else" in buddy.labels else await buddy.desk()
        if "Show Tia a task" in buddy.card:
            break
    await buddy.press("Start", by="Show Tia a task") if "## Something else" in buddy.card else await buddy.next()
    assert "They watch you" in buddy.card or "Pick a time together" in buddy.card, buddy.card
    await buddy.press("I wrote to them")
    assert "They press a button when they watched you" in buddy.card and "Show Tia a task" not in buddy.card, buddy.card


async def test_a_head_opens_a_staff_card(w):
    hank, lia = await w.staff("Hank", "qa", "head"), await w.staff("Lia", "qa", "junior", days=40)
    await my_people(hank, "Lia")
    assert "On staff since" in hank.card, hank.card
    await hank.press("Their staff card")
    assert "(picture)" in hank.card, hank.card
    await hank.press("Back")
    assert "Lia" in hank.card, hank.card


async def test_closed_dms_are_no_dead_end(w):
    """The bot can't write to them: whoever gave the seat gets the link, and everything is on the desk anyway."""
    hana, zoe = await w.staff("Hana", "support", "head"), await w.new("Zoe")
    w.d.closed_dms.add(zoe.id)
    hq = w.bot.get_cog("HQ")
    said = await hq.set_seat(w.bot.get_user(KIAN), w.bot.get_user(zoe.id), "support", "junior", None)
    assert "send them this link yourself" in said and "discord.gg" in said, said
    amy = await w.staff("Amy", "support", "junior", days=3)
    w.d.closed_dms.add(amy.id)
    w.mod("signoff").add("answer", "answer:1", amy.id, "How do I get a refund?", "Press Purchase issue.", team="support")
    await hana.desk(1)
    await hana.press("Send back")
    await hana.fill("Say how long it takes.")
    await amy.desk()
    assert "Say how long it takes." in amy.card, amy.card


async def test_only_your_own_desk(w):
    """Somebody without a seat gets nothing: no desk, no tools, no buttons of the staff."""
    amy, who = await w.staff("Amy", "support", "junior", days=3), await w.new("Nobody")
    await who.command("staff", gid=MAIN)
    assert "Post an announcement" not in who.card and "Start" not in who.labels, who.card
    for c in w.bot.get_guild(HQ).channels:
        assert not c.permissions_for(w.bot.get_guild(HQ).default_role).view_channel or c.name in ("start-here", "Welcome"), c.name
    for key in ("management", "control_tower", "appeals", "staff_files", "qa_bugs", "media_desk", "dev_board"):
        assert not amy.sees(key), key


async def test_nothing_ever_just_fails(w):
    """A card that was open too long, a form from before a restart, something that breaks: always one clear line."""
    k, tess, amy = w.person(KIAN), await w.staff("Tess", "qa", "junior"), await w.new("Amy")
    await k.command("launch")
    w.too_late()
    await k.press("Read the message")
    assert "That card was open too long" in k.card and "Ask for help" in k.labels, k.card
    await w.round()
    await tess.press("Report a bug", on=w.in_channel(w.posts("qa_bugs")[0].id)[0])
    w.too_late()
    await tess.fill("Stairs don't count", "1. Park the stairs.\n2. Look at the task.", "PC", "Every time")
    assert "It wasn't sent" in tess.card and "> 1. Park the stairs.\n> 2. Look at the task." in tess.card, tess.card
    await tess.press("Start")
    assert "Ask for help" in tess.labels, "and back on the desk"
    await amy.choose("Game help", on=w.in_channel("support", MAIN)[-1])
    await amy.choose("My problem isn't listed")
    w.too_late()
    await amy.fill("My stairs don't count, I parked them twice.", "AmyFlies")
    assert "> My stairs don't count, I parked them twice." in amy.card and amy.labels == [], (amy.card, amy.labels)

    from asbot.cogs.desk import Desk
    real, Desk.more_view = Desk.more_view, None                    # something breaks
    await tess.desk()
    await tess.press("More")
    assert "That didn't work" in tess.card, tess.card
    Desk.more_view = real
    launch, w.mod("launch").settings = w.mod("launch").settings, None
    await k.command("launch")
    w.mod("launch").settings = launch
    assert "Something went wrong" in k.card, k.card
    await k.command("launch")
    cog = w.bot.get_cog("Launch")
    cog.state, kept = None, cog.state
    await k.press("Every step")
    cog.state = kept
    assert "That didn't work" in k.card, k.card
    w.problems.clear()                                             # (all of that was on purpose)


@before_the_launch
async def test_the_launch(w):
    """Kian presses one button, twice. Old roles go with a thank you, the Heads stay, the forms open, nothing pings twice."""
    k, crew = w.person(KIAN), w.mod("crew")
    jo, tia = await w.staff("Jo", "support", "head"), await w.staff("Tia", "qa", "trainee")
    olga, ed = await w.new("Olga"), await w.new("Ed", hq=True)
    crew.save(crew.Seat(ed.id, None, "ops", 77, None, 60, w.now - 5 * 86400))      # a rank from before
    await w.give(olga.id, "Server Moderator")
    await w.round()
    await tia.command("launch")
    assert "Launch" not in tia.labels, "only for Kian and Dalz"
    await k.command("launch")
    await k.press("Add the questions")
    await k.fill([("questions.yaml", sample().encode("utf-8"))])
    assert "The questions are in." in k.card, k.card
    assert f"<@{ed.id}> is Operations Manager. That rank is gone" in k.card and f"<@{tia.id}>" in k.card, k.card
    await k.desk()
    await k.press("Something else")
    assert "Open the new staff team" in k.card, f"it is on the desk too, not only in a message: {k.card}"
    launch = w.bot.get_cog("Launch")
    real = launch.step_archive

    async def broken(*_a):
        raise RuntimeError("Discord had a hiccup")
    launch.step_archive = broken                    # one step fails half way
    await k.command("launch")
    await k.press("Launch")
    await k.press("Yes, launch now")
    launch.step_archive = real
    w.problems.clear()                              # (that one was on purpose)
    assert "It stopped here" in k.card and "Try again" in k.labels, k.card
    await k.desk()
    assert "Finish the launch" in k.card, k.card
    await k.next()
    await k.press("Launch")
    await k.press("Yes, launch now")
    await w.settle()
    assert w.mod("core").launched()
    assert crew.get(jo.id).status == "active" and crew.get(tia.id).status == "former", "the Heads stay, a test seat ends"
    assert crew.get(ed.id).status == "former" and olga.roles(MAIN) == {"Former Staff"} and len([m for m in olga.dms if "Thank you" in look(m)]) == 1
    assert [c for c in w.bot.get_guild(MAIN).text_channels if "hiring" in c.name]
    news = [m for m in w.in_channel("announcements", MAIN) if "staff" in look(m).lower()]
    assert len(news) == 1, "one message, also when it had to run twice"
    await k.desk(1)                                 # the one setting a bot can't change
    assert "One setting is left" in k.card and "Add roles or members" in k.card, k.card
    await k.press("Done")
    assert "Everything is set." in k.card
    await w.person(DALZ).desk()
    assert "One setting is left" not in w.person(DALZ).card, "done is done, for both"
    await k.command("launch")
    assert "Launched" in k.card and "Nothing is left to do" in k.card, k.card


if __name__ == "__main__":
    play_all(globals())
