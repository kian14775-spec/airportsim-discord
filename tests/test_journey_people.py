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
    await k.command("launch")
    await k.press("Launch")
    await k.press("Yes, launch now")
    await w.settle()
    assert w.mod("core").launched()
    assert crew.get(jo.id).status == "active" and crew.get(tia.id).status == "former", "the Heads stay, a test seat ends"
    assert crew.get(ed.id).status == "former" and olga.roles(MAIN) == {"Former Staff"} and len([m for m in olga.dms if "Thank you" in look(m)]) == 1
    assert [c for c in w.bot.get_guild(MAIN).text_channels if "hiring" in c.name]
    news = [m for m in w.in_channel("announcements", MAIN) if "staff" in look(m).lower()]
    assert len(news) == 1, "one message, also when it had to run twice"
    await k.desk()
    assert k.card


if __name__ == "__main__":
    play_all(globals())
