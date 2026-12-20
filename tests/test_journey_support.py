"""Player Support, pressed through like a real person (tests/world.py): a ticket from the first word to closed, money, a ban
appeal, tickets only Kian and Dalz see, warnings, a reported message and a ban, many tickets about the same thing, the trap
channel. Nothing connects to Discord: python tests/test_journey_support.py"""
from world import DALZ, HQ, KIAN, MAIN, look, play_all


def panel(w) -> dict:
    """The support card in the main server."""
    return w.in_channel("support", MAIN)[-1]


async def write(w, who, text: str, topic: str = "Game help") -> None:
    """A player picks what it is about and fills in the form."""
    await who.choose(topic, on=panel(w))
    if not who.form:
        await who.choose("My problem isn't listed")
    await who.fill(*[text, w.name_of(who.id) + "Flies", "PC"][:len(who.form["components"])])


async def ticket(w, who, text: str, topic: str = "Game help"):
    """A player opens a ticket. Returns its post in Staff HQ."""
    await write(w, who, text, topic)
    if "None of these, open a ticket" in who.labels:
        await who.press("None of these, open a ticket")
    return w.posts("help_desk")[-1]


async def team(w):
    """The Head, a Senior and a Staff member of Player Support."""
    return (await w.staff("Hana", "support", "head"), await w.staff("Sol", "support", "senior"),
            await w.staff("Amy", "support", "junior", days=3))


async def trainee(w):
    """Somebody new in Support who may take their first ticket. Returns them and their buddy."""
    tia = await w.staff("Tia", "support", "trainee")
    tr = w.mod("training")
    tr.mark_guide(tia.id)
    w.mod("db").run("UPDATE hq_training SET shadow='[1]' WHERE user_id=?", tia.id)
    return tia, w.person(tr.get(tia.id)["buddy_id"])


async def test_a_ticket_from_the_first_word_to_closed(w):
    hana, sol, amy = await team(w)
    pia = await w.new("Pia")
    th = await ticket(w, pia, "My stairs don't count, I parked them at the plane and nothing happens")
    await amy.desk()
    assert "Answer" in amy.card or "ticket" in amy.card.lower(), amy.card
    await amy.next()
    await amy.say(th.id, "Hi Pia! So your stairs don't count. Which airport was it?")
    assert "Which airport was it?" in pia.dm and "Amy" in str(pia.dms[-1]), "the player sees who helps"
    await pia.say("dm", "La Palma, the left stairs")
    assert "La Palma, the left stairs" in "\n".join(look(m) for m in w.in_channel(th.id))
    await amy.say(th.id, "// only for the staff")
    assert "only for the staff" not in pia.dm, "// is a note, the player never sees it"
    await amy.choose("It's a bug: send it to QA", on=w.in_channel(th.id)[0])
    if amy.form:
        await amy.fill("Stairs don't count at La Palma")
    assert [t for t in w.posts("qa_bugs") if "tairs" in t.name], "QA has it, with the words of the player"
    await amy.press("Close")
    await amy.choose("It needs a fix in the game")
    assert "Was this good help" in pia.dm or "closed" in pia.dm.lower(), pia.dm
    assert th.id not in {t.id for t in w.posts("help_desk")}


async def test_a_trainee_never_writes_to_a_player_alone(w):
    await team(w)
    tia = await w.staff("Tia", "support", "trainee")
    tr, db = w.mod("training"), w.mod("db")
    tr.mark_guide(tia.id)
    db.run("UPDATE hq_training SET shadow='[1]' WHERE user_id=?", tia.id)
    pia = await w.new("Pia")
    th = await ticket(w, pia, "My stairs don't count, I parked them at the plane")
    before = len(pia.dms)
    await tia.desk(2)
    await tia.say(th.id, "Hi Pia! Which airport was it?")
    assert len(pia.dms) == before, "the buddy reads it first"
    buddy = w.person(tr.get(tia.id)["buddy_id"])
    await w.tick("Signing")
    await buddy.desk(1)
    await buddy.press("Ok, send it")
    assert "Which airport was it?" in pia.dm


async def test_money_goes_to_kian_and_dalz(w):
    hana, sol, amy = await team(w)
    pia, k = await w.new("Pia"), w.person(KIAN)
    await pia.choose("Purchase issue", on=panel(w))
    await pia.choose("I bought something and didn't get it")
    if not pia.form:
        await pia.press("Still not working")
    await pia.answer("I bought the A320 pass and I don't have it")
    th = w.posts("help_desk")[-1]
    await amy.desk(1)
    await amy.press("Hand in", on=w.in_channel(th.id)[0])
    await amy.answer("The pass shows on Roblox, not in the game")
    for p in (hana, sol):
        await p.desk()
        assert "Pia" not in p.card, "nobody but Kian and Dalz decides about money"
    await k.desk()
    for _ in range(4):
        if "Fixed" in k.labels:
            break
        await k.next()
    await k.press("Fixed")
    if k.form:
        await k.answer("You have it now.")
    assert amy.dms and pia.dms


async def test_a_ban_appeal(w):
    hana, sol, amy = await team(w)
    joe, k = await w.new("Joe"), w.person(KIAN)
    await joe.press("Appeal a game ban", on=panel(w))
    await joe.fill("JoeFlies", "I was banned but I did nothing, my brother played")
    assert w.posts("appeals") and not amy.sees("appeals") and sol.sees("appeals") and hana.sees("appeals")
    await amy.desk()
    assert "Joe" not in amy.card and "appeal" not in amy.card.lower()
    await sol.desk(1)
    await sol.press("Hand in")
    await sol.fill("First ban, it was the brother. I would give one more chance.")
    assert "one more chance" not in (joe.dm or ""), "the player hears it when Kian or Dalz decided"
    await k.desk(1)
    await k.press("Unban")
    if k.form:
        await k.answer("One more chance.")
    # the bot doesn't know the Roblox account (not linked): Kian does it by hand, and only then the player hears it
    for _ in range(3):
        if "Done" in k.labels:
            break
        await k.desk(1)
    assert "by hand" in k.card and "unbanned" not in joe.dm.lower(), k.card
    await k.press("Done")
    await w.settle()
    assert "back" in joe.dm.lower() or "unban" in joe.dm.lower() or "play" in joe.dm.lower(), joe.dm


async def test_a_ban_appeal_the_bot_can_do_itself(w):
    """The account is linked and Roblox lets the bot in: one press of Kian or Dalz and the player is back."""
    hana, sol, amy = await team(w)
    joe, d, asked = await w.new("Joe"), w.person(DALZ), []

    async def unban(rid):
        asked.append(rid)
        return True
    w.mod("opencloud").unban = unban
    await joe.press("Appeal a game ban", on=panel(w))
    await joe.fill("JoeFlies", "My brother played on my account")
    db = w.mod("db")
    db.kv_set(f"ticket_roblox:{db.one('SELECT MAX(id) n FROM tickets')['n']}", 4242)
    await sol.desk(1)
    await sol.press("Hand in")
    await sol.fill("First ban. I would give one more chance.")
    await d.desk(1)
    await d.press("Unban")
    if d.form:
        await d.answer("One more chance.")
    await w.settle()
    assert asked == [4242] and "You can play again" in joe.dm, joe.dm
    assert "The bot told the player" in "\n".join(look(m) for m in sol.dms) and not w.mod("signoff").waiting()


async def test_a_ticket_never_closes_while_we_owe_the_answer(w):
    """Handed in to Kian and Dalz, and they need four days. The player hears no "do you still need help?", and it stays open.
    After that it is the turn of whoever has the ticket: it is on their desk until they told the player."""
    hana, sol, amy = await team(w)
    pia, k, db = await w.new("Pia"), w.person(KIAN), w.mod("db")
    await pia.choose("Purchase issue", on=panel(w))
    await pia.choose("I bought something and didn't get it")
    if not pia.form:
        await pia.press("Still not working")
    await pia.answer("I bought the A320 pass and I don't have it")
    th = w.posts("help_desk")[-1]
    await amy.desk(1)
    await amy.press("Hand in", on=w.in_channel(th.id)[0])
    await amy.answer("The pass shows on Roblox, not in the game")
    await amy.say(th.id, "Kian looks at it, that can take a bit!")
    await amy.press("Close", on=w.in_channel(th.id)[0])
    assert "Not yet" in amy.card, amy.card
    heard = len(pia.dms)
    for _ in range(4):
        await w.wait(hours=25)
        await w.round()
    assert len(pia.dms) == heard and db.one("SELECT status FROM tickets")["status"] != "closed", pia.dm
    await amy.desk()
    assert "Ticket 0001" not in amy.card, "nothing to do for Amy right now"
    await k.desk(1)
    await k.press("Fixed")
    await amy.desk()
    assert "Ticket 0001" in amy.card and "fixed" in amy.card, amy.card
    await amy.next()
    await amy.say(th.id, "You have the pass now. Have fun!")
    await amy.desk()
    assert "Have fun" in pia.dm and "Ticket 0001" not in amy.card, amy.card
    for _ in range(2):                                   # now it is Pia's turn, and she doesn't write any more
        await w.wait(hours=25)
        await w.round()
    assert db.one("SELECT status FROM tickets")["status"] == "closed"


async def test_a_ban_taken_back_by_hand_never_gets_lost(w):
    hana, sol, amy = await team(w)
    joe, k, db = await w.new("Joe"), w.person(KIAN), w.mod("db")
    await joe.press("Appeal a game ban", on=panel(w))
    await joe.fill("JoeFlies", "I was banned but I did nothing, my brother played")
    first = w.in_channel(w.posts("appeals")[-1].id)[0]
    await sol.press("Close", on=first)
    assert "Kian or Dalz decides first" in sol.card, "nobody ends an appeal alone"
    await sol.desk(1)
    await sol.press("Hand in")
    await sol.fill("First ban, it was the brother.")
    await k.desk(1)
    await k.press("Unban")
    for _ in range(3):                                   # the bot can't do it, and Kian has no time for three days
        await w.wait(hours=25)
        await w.round()
    assert db.one("SELECT status FROM tickets")["status"] != "closed", joe.dm
    await k.desk(1)
    await k.press("Done")
    assert "You can play again" in joe.dm
    await sol.press("Close", on=w.in_channel(w.posts("appeals")[-1].id)[0])
    await sol.choose("It's solved")
    assert db.one("SELECT status FROM tickets")["status"] == "closed"


async def test_changed_and_deleted_messages(w):
    """What the buddy read is what the player gets. Not a word more, also not later."""
    await team(w)
    tia, buddy = await trainee(w)
    pia = await w.new("Pia")
    th = await ticket(w, pia, "My stairs don't count, I parked them at the plane")
    await tia.desk(2)
    heard = len(pia.dms)
    first = await tia.say(th.id, "Hi Pia! Which airport?")
    await w.tick("Signing")
    await buddy.desk(1)
    await tia.say(th.id, "And you are a noob")
    await buddy.press("Ok, send it")
    assert len(pia.dms) == heard and "Something changed" in buddy.card and "noob" in buddy.card, buddy.card
    await buddy.press("Not yet")
    await buddy.fill("Be kind, please.")
    assert len(pia.dms) == heard
    await tia.desk()
    assert "Be kind" in tia.card, tia.card
    m = await tia.say(th.id, "Hi Pia! Which airport was it?")
    await tia.edit(m, "Hi Pia! Which airport was it, and which plane?")
    await buddy.desk(1)
    assert "which plane?" in buddy.card, buddy.card
    await tia.delete(m)
    await buddy.press("Ok, send it")
    assert len(pia.dms) == heard, "they took it back"
    m = await tia.say(th.id, "Which plane was it?")
    await buddy.desk(1)
    await buddy.press("Ok, send it")
    assert "Which plane was it?" in pia.dm
    await tia.edit(m, "go away")
    await tia.edit(first, "go away")
    assert "go away" not in "\n".join(look(x) for x in pia.dms), "nobody read these words"
    await tia.say(th.id, "\n".join(["A very long line about stairs"] * 65))
    assert "too long" in look(w.in_channel(th.id)[-1]), "the buddy always reads all of it"
    # a player who types a password into an older message
    m = await pia.say("dm", "My name is PiaFlies")
    await pia.edit(m, "My name is PiaFlies and my password is hunter2")
    assert "hunter2" not in "\n".join(look(x) for x in w.in_channel(th.id)) and "password" in pia.dm.lower()


async def test_a_report_about_staff_never_lands_with_staff(w):
    """A player picks "Report a player" and types the name of somebody who works here."""
    hana, sol, amy = await team(w)
    pia, k = await w.new("Pia"), w.person(KIAN)
    await pia.choose("Report a player", on=panel(w))
    await pia.fill("Amy insults me all the time in the game", "", "@" + w.name_of(amy.id).lower())
    assert "Only the owners of the game" in pia.dm, pia.dm
    assert [t for t in w.posts("staff_files") if "0001" in t.name] and not [t for t in w.posts("reports") if "0001" in t.name]
    for p in (hana, sol, amy):
        await p.desk()
        assert "report" not in p.card.lower() and "Amy insults" not in p.card, p.card
    await k.desk()
    assert "private" in k.card.lower(), k.card
    # ...and nobody learns that it exists: not from a list, not from a number
    await k.desk(1)
    await k.press("Close", on=w.in_channel(w.posts("staff_files")[-1].id)[0])
    await k.choose("It's solved")
    th = await ticket(w, pia, "My plane does not start at La Palma")
    assert "Their first ticket" in look(w.in_channel(th.id)[0]), look(w.in_channel(th.id)[0])
    await amy.say(th.id, "?history")
    assert "first ticket" in look(w.in_channel(th.id)[-1]), look(w.in_channel(th.id)[-1])
    await amy.command("ticket search", gid=MAIN, text="insults")
    assert "Nothing found" in amy.card


async def test_nobody_punishes_a_player_alone(w):
    """Three tickets closed as a joke = two weeks without tickets. That takes two different people, and the chat is kept."""
    hana, sol, amy = await team(w)
    tia, _ = await trainee(w)
    pia, db = await w.new("Pia"), w.mod("db")
    await w.bot.get_guild(MAIN).create_role(name="Ticket Blacklisted")       # (the real server has it)
    th = await ticket(w, pia, "My stairs don't count, I parked them at the plane")
    await tia.press("Close", on=w.in_channel(th.id)[0])
    assert "Answer them first" in tia.card, tia.card
    await tia.say(th.id, "?delete")
    assert "Only Kian and Dalz" in look(w.in_channel(th.id)[-1])
    for who in (amy, amy, amy, sol):
        assert "Ticket Blacklisted" not in pia.roles(MAIN)
        await who.press("Close", on=w.in_channel(th.id)[0])
        await who.choose("Spam or a joke")
        assert "Just open a new ticket" in pia.dm and db.one("SELECT COUNT(*) n FROM ticket_messages")["n"]
        if who is not sol:
            th = await ticket(w, pia, "My stairs don't count, really")
    assert "Ticket Blacklisted" in pia.roles(MAIN), pia.roles(MAIN)
    await pia.choose("Game help", on=panel(w))
    assert "can't open tickets" in pia.card, pia.card
    await pia.choose("About a staff member", on=panel(w))       # ...but this one is always open
    await pia.fill("Amy says all my tickets are a joke", "Amy")
    assert "Only the owners of the game" in pia.dm, pia.dm


async def test_a_forgotten_ticket_is_free_again(w):
    """Amy took it and went to bed. The player doesn't wait for her."""
    hana, sol, amy = await team(w)
    pia = await w.new("Pia")
    th = await ticket(w, pia, "My stairs don't count, I parked them at the plane")
    await amy.desk(1)
    await sol.desk()
    assert "player" not in sol.card.lower(), sol.card
    await sol.say(th.id, "?unclaim")
    assert "isn't yours" in look(w.in_channel(th.id)[-1])
    await w.wait(hours=13)
    await w.round()
    assert "somebody else can take it" in "\n".join(look(m) for m in w.in_channel(th.id))
    await sol.desk(1)
    assert "Ticket 0001" in sol.card, sol.card


async def test_only_kian_and_dalz_read_these(w):
    hana, sol, amy = await team(w)
    ben, dan, k, d = await w.new("Ben"), await w.new("Dan"), w.person(KIAN), w.person(DALZ)
    await ben.choose("About a staff member", on=panel(w))
    await ben.fill("Amy was rude to me in the chat", "Amy")
    assert w.posts("staff_files") and k.sees("staff_files") and d.sees("staff_files")
    assert not any(p.sees("staff_files") for p in (hana, sol, amy))
    before = len(k.dms)
    await dan.choose("Someone is in danger", on=panel(w))
    await dan.fill("somebody says he will hurt himself", "Kid123")
    assert len(k.dms) == before + 1 and len(d.dms), "this can't wait: both get a message at once"
    await k.desk()
    assert "danger" in k.card.lower(), k.card
    for p in (hana, sol, amy):
        await p.desk()
        assert "danger" not in p.card.lower() and "rude" not in p.card, p.card


async def test_warnings_grow_and_a_long_one_is_signed(w):
    """1: a warning. 2: an hour without chat. Longer than a day: a Senior signs it first."""
    hana, sol, amy = await team(w)
    rude = await w.new("Rudy")
    out = lambda: rude.member(MAIN).is_timed_out()       # noqa: E731

    async def warn():
        m = await rude.say("general", "you are a stupid idiot", gid=MAIN)
        await amy.menu_on(int(m["id"]), "Warn", gid=MAIN, message=m)
        await amy.fill("Calling somebody names")
    await warn()
    assert "Calling somebody names" in rude.dm and not out()
    for _ in range(4):
        await w.wait(hours=26)
        if not out():
            await warn()
        if [r for r in w.mod("signoff").waiting() if r["kind"] == "timeout"]:
            break
    assert [r for r in w.mod("signoff").waiting() if r["kind"] == "timeout"], "the long one waits for a name"
    was = rude.member(MAIN).timed_out_until
    await sol.desk(1)
    await sol.press("Sign")
    until = rude.member(MAIN).timed_out_until
    assert out() and until != was and (until.timestamp() - w.now) > 23 * 3600


async def test_a_reported_message_and_a_ban(w):
    hana, sol, amy = await team(w)
    bad, people = await w.new("Baddo"), [await w.new(n) for n in ("Pia", "Rudy", "Cal")]

    async def report(who, m):
        await who.menu_on(int(m["id"]), "Report message", gid=MAIN, message=m)
        await who.answer("scam")
    m = await bad.say("general", "free robux at scam dot com", gid=MAIN)
    await report(people[0], m)
    await amy.desk(1)
    await amy.press("Warn them")
    await amy.fill("Scam link")
    assert "Scam link" in bad.dm
    m = await bad.say("general", "free robux again at scam dot com", gid=MAIN)
    for p in people:
        await report(p, m)
    assert bad.member(MAIN).is_timed_out() and not [x for x in w.in_channel("general", MAIN) if "again" in x["content"]], \
        "three people say the same: hidden, and no chat until somebody looked"
    await sol.desk(1)
    await sol.press("Ban")
    await sol.fill("Second scam in one day")
    assert bad.member(MAIN), "a Senior only asks for a ban"
    await hana.desk(1)
    await hana.press("Sign")
    assert not bad.member(MAIN) and not w.mod("tower").open_list()


async def test_many_tickets_about_the_same_thing(w):
    hana, sol, amy = await team(w)
    crowd = [await w.new(n) for n in ("Pia", "Ben", "Cal")]
    for p in crowd:
        await ticket(w, p, "The elevator swallows my passengers at the terminal", "Bug or glitch")
    await sol.desk()
    assert "broken" in sol.card.lower(), sol.card
    await sol.next()
    await sol.press("It's real")
    await sol.fill("Elevators at the terminal")
    await w.settle()
    assert "Elevators at the terminal" in look(panel(w)), "players see it before they write"
    dan = await w.new("Dan")
    await write(w, dan, "Passengers never come out of the elevator in the terminal", "Bug or glitch")
    assert "already know" in dan.card, dan.card
    await w.wait(hours=25)
    await w.tick("Radar")
    await sol.desk(1)
    await sol.press("It's fixed")
    await w.settle()
    assert "Elevators at the terminal" not in look(panel(w)) and "fixed" in crowd[0].dm.lower(), crowd[0].dm


async def test_the_trap_channel(w):
    await team(w)
    bot = await w.new("Spammer", old_days=2)
    await bot.say("honeypot", "free robux http://x.y", gid=MAIN)
    await w.settle()
    assert not bot.member(MAIN) and not w.mod("tower").open_list(), "thrown out at once, and nobody has to do anything"


async def test_a_hacked_staff_account_can_do_nothing(w):
    """Somebody has Sol's password. Everything of Sol closes at once, and only Kian or Dalz opens it again."""
    hana, sol, amy = await team(w)
    k, d, crew, db = w.person(KIAN), w.person(DALZ), w.mod("crew"), w.mod("db")
    pia = await w.new("Pia")
    th = await ticket(w, pia, "My stairs don't count, I parked them at the plane")
    await sol.desk(1)
    assert "Ticket 0001" in sol.card and sol.sees("tickets")
    await sol.say("honeypot", "free robux http://x.y", gid=MAIN)
    assert crew.get(sol.id).status == "paused" and not sol.sees("tickets") and not sol.sees("staff_chat"), sol.roles()
    assert "Is this still you?" in sol.dm and sol.member(MAIN).is_timed_out()
    await sol.command("staff", gid=MAIN)
    assert "Ticket" not in sol.card and "player" not in sol.card.lower(), sol.card
    await amy.desk()
    assert "Answer a ticket" in amy.card or "ticket" in amy.card.lower(), "what Sol had is free again"
    for p in (hana, amy):                                 # their own team can't close it
        await p.desk()
        assert "hacked" not in p.card.lower(), p.card
    assert not w.mod("tower").open_list()
    assert "looks hacked" in k.dm and "looks hacked" in d.dm
    await d.desk()
    assert "Is this account hacked?" in d.card, d.card
    await d.next()
    assert "free robux" in d.card and "ask them somewhere else" in d.card, d.card
    await sol.press("Write my side", on=sol.dms[-1])
    await sol.fill("My brother clicked a link. I changed my password.")
    await d.press("Let them back")                        # words came in while Dalz was reading: Dalz sees them first
    assert "changed my password" in d.card or d.form, d.card
    if not d.form:
        await d.press("Let them back")
    await d.fill("I called Sol, it's them again.")
    assert crew.get(sol.id).status == "active" and sol.sees("tickets") and not sol.member(MAIN).is_timed_out()
    assert "Welcome back" in sol.dm
    assert th.id and db.one("SELECT COUNT(*) n FROM signoffs WHERE state='waits' AND kind='paused'")["n"] == 0


async def test_a_paused_person_hears_that_it_is_read(w):
    """The Head pauses somebody. They write their side once, and then the desk doesn't ask for it again."""
    hana, sol, amy = await team(w)
    k = w.person(KIAN)
    people = w.mod("cogs.people")
    await hana.desk()
    await hana.press("More")
    await hana.press("Open", by="My people")
    await hana.choose("Amy")
    await hana.press("Pause")
    await hana.fill("Amy sent a player's private message to a friend.")
    assert "Paused" in hana.card, hana.card
    await amy.press("Write my side", on=amy.dms[-1])
    await amy.fill("It was my own message, here is the picture of it.")
    await amy.command("staff", gid=MAIN)
    assert "reads it now" in amy.card, amy.card
    await amy.next()
    assert "my own message" in str(amy.form), "their first words are in the form"
    await amy.fill("It was my own message. I can show it.")
    await k.desk(1)
    assert "I can show it" in k.card and "private message" in k.card, k.card
    await w.round()
    assert people.open_case(amy.id) is not None and len([r for r in w.mod("signoff").waiting() if r["about"] == amy.id]) == 1
    w.mod("db").run("DELETE FROM signoffs")               # (whatever happens: somebody who is paused is never forgotten)
    await w.tick("Signing")
    assert people.open_case(amy.id) is not None


async def test_a_message_of_staff_is_reported(w):
    """Hold the message, Apps, Report message: for somebody on staff it is a private ticket, with the words in it."""
    hana, sol, amy = await team(w)
    pia, k = await w.new("Pia"), w.person(KIAN)
    m = await amy.say("general", "you are so dumb", gid=MAIN)
    await pia.menu_on(int(m["id"]), "Report message", gid=MAIN, message=m)
    await pia.answer("Amy is mean to me")
    assert "owners of the game" in pia.card, pia.card
    await amy.delete(m)
    for p in (hana, sol, amy):
        await p.desk()
        assert "report" not in p.card.lower(), p.card
    await k.desk()
    assert "private" in k.card.lower(), k.card
    th = w.posts("staff_files")[-1]
    said = look(w.in_channel(th.id)[0])
    assert "so dumb" in said and "mean to me" in said, said
    await k.say(th.id, "Thank you Pia. We talk to them.")
    assert "We talk to them" in pia.dm
    m = await sol.say("general", "go away", gid=MAIN)
    await pia.menu_on(int(m["id"]), "Report message", gid=MAIN, message=m)
    await pia.answer("this one too")
    assert len([t for t in w.posts("staff_files") if "pia" in t.name]) == 1 and "go away" in "\n".join(look(x) for x in w.in_channel(th.id))


async def test_a_report_becomes_a_warning(w):
    """The bot knows who the report is about: one press, one form, and the player hears it."""
    hana, sol, amy = await team(w)
    pia, zed = await w.new("Pia"), await w.new("Zed")
    await pia.choose("Report a player", on=panel(w))
    await pia.fill("Zed calls everybody dumb in the chat", "", "@" + w.name_of(zed.id).lower())
    th = w.posts("reports")[-1]
    await amy.desk()
    if "Look at a report" not in amy.card:
        await amy.press("Something else")
    await amy.press("Start", by="Look at a report") if "## Something else" in amy.card else await amy.next()
    assert "press **Warn them**" in amy.card and "dumb" in amy.card, amy.card
    await amy.press("Warn them")
    await amy.fill("Called everybody dumb", "The normal step")
    assert "Called everybody dumb" in zed.dm and "warning" in zed.dm.lower(), zed.dm
    await amy.desk()
    assert "Ticket 0001" in amy.card, amy.card                  # it is still theirs: tell Pia, then close it
    await amy.say(th.id, "Thank you Pia, they got a warning.")
    assert "they got a warning" in pia.dm
    await amy.press("Close", on=w.in_channel(th.id)[0])
    await amy.choose("It's solved")
    await amy.desk()
    assert "Ticket 0001" not in amy.card, amy.card


async def test_the_post_goes_away_under_your_fingers(w):
    """Closed, private or an emergency: the post disappears. Whoever pressed still gets an answer."""
    hana, sol, amy = await team(w)
    pia, zed, pam, k = await w.new("Pia"), await w.new("Zed"), await w.new("Pam"), w.person(KIAN)
    th = await ticket(w, pia, "Somebody says they will hurt themselves")
    await amy.choose("Emergency", on=w.in_channel(th.id)[0])
    await amy.fill("they say they will hurt themselves")
    assert th.id not in w.d.channels and "It rings now" in amy.dm and "You did the right thing" in amy.dm, amy.dm
    assert "Only the owners of the game can read it" in pia.dm, pia.dm
    assert "hurt themselves" in k.dm, k.dm
    th = await ticket(w, zed, "A staff member was rude to me")
    await amy.choose("Only Kian and Dalz", on=w.in_channel(th.id)[0])
    assert th.id not in w.d.channels and "Moved" in amy.dm, amy.dm
    th = await ticket(w, pam, "How do I get a bigger plane?")
    await amy.press("I'll take it", on=w.in_channel(th.id)[0])
    await amy.say(th.id, "Level 5, then the shop has it.")
    dms = len(amy.dms)
    await amy.press("Close", on=w.in_channel(th.id)[0])
    await amy.choose("It's solved")
    assert th.id not in w.d.channels and "Closed. Thank you." in amy.card and len(amy.dms) == dms, (amy.card, amy.dm)


async def test_a_saved_answer_reaches_every_player(w):
    """What helped Pia helps the next player. Two names first, and the players get exactly the words that were signed."""
    hana, sol, amy = await team(w)
    pia, zed = await w.new("Pia"), await w.new("Zed")
    th = await ticket(w, pia, "Passengers never sit down in my A320neo")
    await sol.desk(1)
    await sol.say(th.id, "Press the seat belt sign once. They sit down after that.")
    await sol.choose("Save your answer", on=w.in_channel(th.id)[0])
    assert "never sit down" in str(sol.form) and "seat belt sign" in str(sol.form), "both are in the form already"
    await sol.fill("Passengers don't sit down", "press the seat belt sign once, wait 10 seconds, they sit down", "Game help")
    assert "1. Press the seat belt sign once." in sol.card and "Game help" in sol.card, sol.card
    await sol.press("Hand it in")
    assert "Somebody else looks at it first" in sol.card
    await zed.choose("Game help", on=panel(w))
    assert "sit down" not in str(zed.msg), "nobody signed it yet"
    await sol.command("sign")
    assert "sit down" not in sol.card, "Sol is a Senior, but never signs their own words"
    await hana.desk(1)
    assert "wait 10 seconds" in hana.card.lower() and "Game help" in hana.card, hana.card
    await hana.press("Sign")
    await zed.choose("Game help", on=panel(w))
    await zed.choose("Passengers don't sit down")
    assert "1. Press the seat belt sign once." in zed.card and "3. They sit down." in zed.card, zed.card
    await zed.press("That fixed it")
    # typed in their own words, they get it too
    await write(w, zed, "my passengers dont sit down in the plane")
    assert "Passengers don't sit down" in zed.labels, zed.card
    # Amy finds a better way: a change gets a second name too
    fid = w.mod("db").one("SELECT id FROM faq WHERE title LIKE 'Passengers%'")["id"]
    await amy.command("answer edit", gid=MAIN, number=fid)
    await amy.fill(None, "Press the seat belt sign once. Is it off? Press it two times.", None)
    await amy.press("Hand it in")
    await zed.choose("Game help", on=panel(w))
    await zed.choose("Passengers don't sit down")
    assert "two times" not in zed.card
    await sol.desk(1)
    assert "two times" in sol.card and "Before" in sol.card, sol.card
    await sol.press("Send back")
    await sol.fill("The sign is never off at the gate.")
    await amy.desk(1)
    assert "The sign is never off at the gate" in amy.card and "Leave it" in amy.labels, amy.card
    await amy.press("Change it")
    assert "two times" in str(amy.form) and "seat belt" in str(amy.form), "their own words are still there"
    await amy.fill(None, "Press the seat belt sign once. They sit down after 10 seconds.", None)
    assert "after 10 seconds" in amy.card, "the same card, with the new words"
    await amy.press("Hand it in")
    assert "Handed in" in amy.card and "Do it again" not in amy.card and "Ask for help" in amy.labels, (amy.card, amy.labels)
    await sol.desk(1)
    await sol.press("Sign")
    await zed.choose("Game help", on=panel(w))
    await zed.choose("Passengers don't sit down")
    assert "after 10 seconds" in zed.card, zed.card
    # sent back, and Amy doesn't want to do it again: off the desk
    await amy.command("answer add", gid=MAIN)
    await amy.fill("The bus is gone", "drive it back to the bus stop, it is there again", "Game help")
    await amy.press("Hand it in")
    await sol.desk(1)
    await sol.press("Send back")
    await sol.fill("That was fixed last week.")
    await amy.desk(1)
    await amy.press("Leave it")
    assert "Do it again" not in amy.card, amy.card
    await amy.command("answer remove", gid=MAIN, number=fid)
    assert "A Senior takes these away" in amy.card
    await sol.command("answer remove", gid=MAIN, number=fid)
    await zed.choose("Game help", on=panel(w))
    assert "sit down" not in str(zed.msg)


async def test_the_first_answer_is_always_read(w):
    """Three other tasks don't count: a Trainee's first answers to players still go to their buddy."""
    hana, sol, amy = await team(w)
    tia, buddy = await trainee(w)
    tr, ms = w.mod("training"), w.mod("missions")
    for i in range(3):
        tr.add_task(tia.id, "solo", buddy.id, f"task:{900 + i}")
    assert not ms.still_checked(tia.id)
    for i, name in enumerate(("Pia", "Paul", "Pam", "Pit")):
        p = await w.new(name)
        th = await ticket(w, p, f"My stairs don't count, number {i}")
        await tia.press("Take it", on=w.in_channel(th.id)[0]) if "Take it" in str(w.in_channel(th.id)[0]) else await tia.desk(1)
        await tia.say(th.id, f"Hi {name}! Park them closer, then the door turns green.")
        if i < 3:
            assert "turns green" not in p.dm, f"answer {i + 1} waits for the buddy"
            await buddy.desk(1)
            assert "turns green" in buddy.card, buddy.card
            await buddy.press("Ok, send it")
        assert "turns green" in p.dm, (i, p.dm)
        w.mod("db").run("UPDATE tickets SET status='closed', closed=1 WHERE thread_id=?", th.id)
        await w.wait(hours=1)
    assert not ms.answers_read(tia.id)


async def test_not_now_is_always_there(w):
    """Questions in the chat, ideas, old answers: whoever doesn't want that one now gets something else."""
    hana, sol, amy = await team(w)
    ms = w.mod("missions")
    ms.save_ideas([[111, "Night flights"], [112, "A control tower"]])
    seen = []
    for _ in range(4):
        await amy.desk()
        first = next(x for x in amy.card.splitlines() if x.startswith("## "))
        assert first not in seen, (first, seen)
        seen.append(first)
        await amy.next()
        assert "Not now" in amy.labels, amy.card
        await amy.press("Not now")
    assert len(set(seen)) == 4, seen


async def test_kian_saves_an_answer_at_once(w):
    """An answer from before has no place in the Help Center: only staff see it, until somebody gives it one."""
    k, zed, db = w.person(KIAN), await w.new("Zed"), w.mod("db")
    db.run("INSERT INTO faq(keywords, answer, added_by, created) VALUES('stairs, parked', 'Park them closer.', 1, 1)")
    await zed.choose("Game help", on=panel(w))
    assert "stairs, parked" not in str(zed.msg) and "Park them" not in str(zed.msg)
    await k.command("answer list", gid=MAIN)
    assert "Only staff see this one" in k.card, k.card
    await k.command("answer edit", gid=MAIN, number=1)
    await k.fill("My stairs don't count", "Park them closer. The door turns green.", "Bug or glitch")
    await k.press("Change it")
    await k.fill(None, "Park them closer to the plane. The door turns green.", None)
    await k.press("Save it")
    assert "Every player can find it now" in k.card, k.card
    await zed.choose("Bug or glitch", on=panel(w))
    await zed.choose("My stairs don't count")
    assert "closer to the plane" in zed.card
    await k.command("answer test", gid=MAIN, problem="the stairs dont count at my plane")
    assert "My stairs don't count" in k.card, k.card


async def test_ask_and_answer(w):
    hana, sol, amy = await team(w)
    await amy.desk()
    await amy.press("Ask for help")
    await amy.press("Ask")
    await amy.fill("Can I give a refund?")
    await sol.desk(1)
    await sol.press("Answer")
    await sol.fill("No. Press Hand in, Kian does it.")
    assert "Press Hand in, Kian does it." in amy.dm
    await amy.command("records", gid=HQ, view="seats")
    assert f"<@{amy.id}>" in amy.card and f"<@{sol.id}>" not in amy.card, "everyone sees only their own records"


if __name__ == "__main__":
    play_all(globals())
