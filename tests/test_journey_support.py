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
