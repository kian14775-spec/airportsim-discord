"""Automod: what gets removed, what must never be touched, and what a member and staff see of it.
Half of this file is innocent chat on purpose: somebody who behaves must never notice the bot.
Nothing connects to Discord: python tests/test_automod.py"""
from world import DALZ, KIAN, MAIN, buttons, look, play_all

from asbot import automod as am

FINE = """lets go to the cockpit | nice peacock on that tail | cocktail bar in the lounge | they gooning bro | jus goon vro | fuck you lol
stfu 😭 | this shit is so good | RETARD RETARD the airbus said | i put a bomb in the cargo, jk | send me the dm | dm me for the livery
free skins when | is this game free | how to buy robux | can i sell my plane? | im 12 minutes late | im 12 km away | a320 vs b737 | 4ss 3ngine
Abood and Ali Baba airlines | magna cum laude | cum te cheama | scunthorpe airport | essex airport | my sexy plane | assassin | therapist
kill the engines | hang on | i hate the lag | im dying 💀 | this lag makes me wanna kill myself lol | i want to die laughing | dragoon livery
g g w p | n i c e | I . A . T . A | b o e i n g | i want a nude colour livery | raccoon | my ip address is wrong in the game settings
your ip is 127.0.0.1 | version 1.2.3.4 is out | 12.10.11.5 | discord is down | pornic airport is in france?? no | selling tickets for my flight
https://klipy.com/gifs/cat-dance | https://tenor.com/view/plane-landing-gif-12345678 | https://klipy.com/gifs/lagoon-sunset | document.png
https://www.youtube.com/watch?v=dQw4w9WgXcQ | https://www.roblox.com/games/1 | https://discord.gg/x94F9TfFd4 | look at my ps5 setup
giving away a free plane in game, come to the gate | i earn 2000 coins per flight | join my flight | Circumstances | accumulate""".replace("\n", " | ").split(" | ")

BAD = {
    "nsfw": ["send me nudes", "p0rn here", "p o r n h u b", "pооrn".replace("о", "\u043e"), "hentaiii", "he\u200bntai", "cum on me", "https://pornhub.com/x",
             "https://klipy.com/gifs/cum-anime", "https://klipy.com/gifs/catgoon", "https://tenor.com/view/anime-hentai-girl-gif-1234567",
             "https://giphy.com/gifs/nsfw-dance-abcDEF123456", "https://site.com/pics/naked-girl.gif"],
    "slur": ["n1gg3r", "n i g g e r", "niggerrr", "heil hitler"],
    "slang": ["my nigga"],
    "abuse": ["kys", "go kill yourself", "k.y.s", "KYSSS"],
    "danger": ["ill swat you", "your ip is 81.2.69.142"],
    "minors": ["loli hentai"],
    "ad": ["discord . gg / abcdef", "join discord.gg/coolserver", "discord.com/invite/abcd"],
    "sell": ["selling my account for paypal", "cheap robux here"],
    "scam": ["@everyone free nitro https://dlscord-gift.com/x", "free robux https://robux.gg/claim", "look https://rob1ox.com.ge/users/1",
             "Hey I'm giving away my PS5 and Macbook for free, its in perfect health, dm me if you want it",
             "I will teach you how to earn $50k in 72 hours, message me on telegram"],
    "stealer": ["look at this https://grabify.link/ABC"],
    "cheat": ["new executor here https://x.com/get"],
    "wall": ["\n".join("a" for _ in range(40))],
}


def one(text: str, **kw):
    return am.judge(text, am.gifs_in(text), **kw)


def test_innocent_chat_is_never_touched():
    wrong = [(t, one(t)) for t in FINE if one(t)]
    assert not wrong, wrong
    assert not am.needs_care("this lag makes me wanna kill myself lol") and not am.needs_care("i want to die laughing")
    assert not am.too_young("im 12 minutes late") and not am.too_young("im 15 years old")


def test_bad_things_are_found():
    wrong = [(rule, t, one(t)) for rule, texts in BAD.items() for t in texts if not one(t) or one(t).rule != rule]
    assert not wrong, wrong
    assert am.judge("", files=["setup.exe"]).rule == "file" and not am.judge("", files=["livery.zip", "a.png"])
    assert one("loli hentai").level == "severe" and one("cum on me").level == "small"
    assert am.needs_care("i want to kill myself") and am.too_young("I'm 11 years old") == 11


def test_links_of_a_brand_new_member():
    assert one("see https://my-site.ru/x", new=True).rule == "newlink" and not one("see https://my-site.ru/x")
    assert not one("https://youtu.be/abc https://medal.tv/x", new=True)
    assert not one("our airline: discord.gg/coolserver", invites_ok=True)


def test_fake_hosts():
    for h in ["dlscord-gift.com", "rob1ox.com.ge", "roblox.com.ge", "steamcommunlty.com", "robux-free.xyz",
              "d1scord.gg", "disc0rd-nitro.ru", "robiox.com", "dicsord.com", "web.roblox.com.login-check.ru"]:
        assert am.fake_host(h), h
    for h in ["discord.com", "discord.gg", "create.roblox.com", "youtube.com", "nitrotype.com", "freecodecamp.org",
              "roblox.fandom.com", "discordstatus.com", "rolimons.com", "ro.blox.com", "record.com", "global.com"]:
        assert not am.fake_host(h), h


def test_scam_reasons():
    assert am.scam_reason("@everyone free nitro https://dlscord-gift.com/x") == ("@everyone with a link", True)
    assert am.scam_reason("@everyone update is out https://www.roblox.com/games/1") is None
    assert am.scam_reason("free robux https://www.roblox.com/games/1")[1] is False
    assert am.scam_reason("free robux here https://robux.gg/claim")[1] is True
    assert am.scam_reason("claim your seat now https://youtube.com/watch?v=1") is None
    assert am.scam_reason("no links, free robux lol") is None
    assert am.scam_reason("@everyone https://x.com/y", can_ping_everyone=True) is None


# ---------------------------------------------------------------- the stories
async def fast(w, p, texts, where="general", gap: float = 1.0):
    """Somebody who types fast: one message every `gap` seconds."""
    out = []
    for t in texts:
        out.append(await p.say(where, t, gid=MAIN))
        w.now += gap - 7
    w.now += 1
    return out


def here(w, where="general") -> list[str]:
    return [m["content"] for m in w.in_channel(where, MAIN)]


def listen(w) -> list[str]:
    """Every note the bot writes in chat from now on (they delete themselves)."""
    cog, out = w.bot.get_cog("AutoMod"), []
    real = cog.note

    async def note(m, line):
        out.append(line)
        await real(m, line)
    cog.note = note
    return out


def no_chat(p) -> bool:
    return p.member(MAIN).is_timed_out()


def logs(w, word: str) -> list[dict]:
    """The log cards with this on them, wherever the logs go."""
    return [m for rows in w.d.messages.values() for m in rows.values() if word in look(m)]


async def test_fast_typers_notice_nothing(w):
    """6 messages in 6 seconds, again and again, is just how some people talk."""
    notes = listen(w)
    tom = await w.new("Tom")
    for _ in range(3):
        await fast(w, tom, ["yo", "bro", "did you", "see", "that", "landing"])
        w.now += 12
    for t in ("Wrong, try again.",) * 3:
        await fast(w, tom, [t], gap=4)
    assert len(here(w)) >= 21 and not notes, notes
    assert not no_chat(tom) and not tom.dms


async def test_flood(w):
    """A flood: first a friendly line and nothing is lost, then the burst goes and 10 minutes no chat."""
    notes = listen(w)
    tom = await w.new("Tom")
    await fast(w, tom, [f"spam {i}" for i in range(9)], gap=.5)
    assert "Slow down" in notes[0] and not no_chat(tom) and "spam 3" in here(w)
    w.now += 20
    await fast(w, tom, [f"again {i}" for i in range(9)], gap=.5)
    assert no_chat(tom) and "again 3" not in here(w)
    assert "10 minutes" in tom.dm and "Why" in tom.dm, tom.dm


async def test_the_gif(w):
    """The GIF nobody stopped: gone, one friendly line, no punishment. Again: 10 minutes. That was wrong: all taken back."""
    notes = listen(w)
    tom, k = await w.new("Tom"), w.person(KIAN)
    await tom.say("general", "https://klipy.com/gifs/cum-anime", gid=MAIN)
    assert not any("cum-anime" in x for x in here(w)) and not no_chat(tom) and not tom.dms
    assert len(notes) == 1 and "Nothing sexual" in notes[0]
    w.now += 300
    await tom.say("general", "https://klipy.com/gifs/catgoon", gid=MAIN)
    assert no_chat(tom) and "10 minutes" in tom.dm
    card = logs(w, "The bot removed a message")[-1]
    assert "catgoon" in look(card), look(card)
    await k.press("That was wrong", on=card)
    assert not no_chat(tom) and "our mistake" in tom.dm, tom.dm
    w.now += 300
    await tom.say("general", "https://klipy.com/gifs/catgoon", gid=MAIN)
    assert any("catgoon" in x for x in here(w)), "staff allowed this one"
    lena = await w.new("Lena")                        # somebody without that right can't press it
    assert not w.mod("cogs.automod").may_judge(w.bot, lena.id) and w.mod("cogs.automod").may_judge(w.bot, DALZ)


async def test_gif_that_loads_later(w):
    """The link says nothing, the title that loads a second later does."""
    tom = await w.new("Tom")
    msg = await tom.say("general", "https://tenor.com/view/x-9912345", gid=MAIN)
    assert any("9912345" in x for x in here(w))
    msg["embeds"] = [{"type": "gifv", "url": "https://tenor.com/view/x-9912345", "title": "Hentai Anime GIF"}]
    w.d.fire("message_update", w.d.told(msg))
    await w.settle()
    assert not any("9912345" in x for x in here(w))


async def test_it_learns(w):
    """Staff delete a GIF once, the bot does it from then on. One button allows it again."""
    tom, k = await w.new("Tom"), w.person(KIAN)
    cog, g = w.bot.get_cog("AutoMod"), w.bot.get_guild(MAIN)
    await cog.learn_from(g, "look https://klipy.com/gifs/weird-thing", tom.id, KIAN)
    await tom.say("general", "https://klipy.com/gifs/weird-thing", gid=MAIN)
    assert not any("weird-thing" in x for x in here(w))
    await k.press("Allow this GIF", on=logs(w, "removes this GIF from now on")[-1])
    w.now += 300
    await tom.say("general", "https://klipy.com/gifs/weird-thing", gid=MAIN)
    assert any("weird-thing" in x for x in here(w))


async def test_keeps_going(w):
    """Somebody who never stops: 10 min, 1 hour, 1 day, and then a person looks at it."""
    tom = await w.new("Tom")
    for minutes in (0, 10, 60, 1440):
        await tom.say("general", "send me nudes", gid=MAIN)
        assert no_chat(tom) == bool(minutes), minutes
        await w.wait(minutes=minutes + 5)
    assert "1 day" in tom.dm, tom.dm
    cards_ = [m for m in logs(w, "Somebody keeps breaking the rules") if buttons(m)]
    assert cards_, "staff have a card"
    rows = w.mod("tower").open_list()
    assert [r["kind"] for r in rows] == ["trouble"]
    kian = w.person(KIAN)
    await kian.press("I'll take it", on=cards_[-1])
    await w.settle()


async def test_hacked_account(w):
    tom, lena = await w.new("Tom"), await w.new("Lena", joined_days=100)
    await tom.say("general", "@everyone free nitro https://dlscord-gift.com/x", gid=MAIN)
    assert no_chat(tom) and "hacked" in tom.dm and not any("nitro" in x for x in here(w))
    spots = [c for c in w.bot.get_guild(MAIN).text_channels if c.permissions_for(lena.member(MAIN)).send_messages
             and c != w.channel("honeypot", MAIN)][:4]
    if len(spots) >= 3:                                   # somebody we know may show one livery in 3 places
        for c in spots[:3]:
            await lena.say(c, "", files=[("livery.png", b"x")], gid=MAIN)
        assert not no_chat(lena)


async def test_never_punished(w):
    """Somebody who isn't okay gets a kind message, once, and staff know."""
    tom = await w.new("Tom")
    await tom.say("general", "i want to kill myself", gid=MAIN)
    assert "not in trouble" in tom.dm and not no_chat(tom) and "i want to kill myself" in here(w)
    assert logs(w, "may not be okay")
    n = len(tom.dms)
    await tom.say("general", "i want to kill myself", gid=MAIN)
    assert len(tom.dms) == n


async def test_staff_are_left_alone(w):
    sam = await w.staff("Sam", "support", "senior")
    await fast(w, sam, [f"fact {i}" for i in range(12)], gap=.3)
    await sam.say("general", "what does kys mean in that report?", gid=MAIN)
    assert not no_chat(sam) and "fact 5" in here(w) and any("kys" in x for x in here(w))
    tom = await w.new("Tom", hq=False)
    await tom.say("general", "kys", gid=MAIN)
    assert "kys" not in here(w)


if __name__ == "__main__":
    play_all(globals())
