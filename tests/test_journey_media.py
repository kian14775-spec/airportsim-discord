"""Media & Communications, pressed through like a real person (tests/world.py): a picture, a clip, patch notes that come back
once, a creator, an event, announcements and pings, and their signature on an update.
Nothing connects to Discord: python tests/test_journey_media.py"""
from world import KIAN, MAIN, look, play_all


async def team(w):
    """The Head, a Senior and a Staff member of Media & Communications."""
    return (await w.staff("Hilda", "media", "head"), await w.staff("Sue", "media", "senior"),
            await w.staff("Mo", "media", "junior", days=3))


def last(w, key: str) -> str:
    """The newest message in a channel of the main server."""
    return look(w.in_channel(key, MAIN)[-1]) if w.in_channel(key, MAIN) else ""


async def test_a_picture(w):
    """Nothing goes out to the players with one name on it."""
    hilda, sue, mo = await team(w)
    await mo.desk(1)
    await mo.press("Hand in")
    await mo.fill("ATR 72-600 at Palanga, early morning", ["a.png", "b.png"])
    assert "Palanga" not in last(w, "socials"), "a Senior signs first"
    await sue.desk(1)
    await sue.press("Sign")
    assert "Palanga" in last(w, "socials") or "Mo" in last(w, "socials"), last(w, "socials")


async def test_patch_notes_come_back_once(w):
    hilda, sue, mo = await team(w)
    w.mod("db").kv_set("game:updated", "2027-01-06T10:00:00Z")
    await mo.desk(1)
    await mo.press("Hand in")
    await mo.fill("**New**\n- Night lights at La Palma\n**Fixed**\n- Stairs count now")
    await sue.desk(1)
    await sue.press("Send back")
    await sue.fill("The lights aren't in the game yet")
    await mo.desk()
    assert "The lights aren't in the game yet" in mo.card, mo.card
    await mo.next()
    if not mo.form:
        await mo.press("Hand in")
    await mo.fill("**Fixed**\n- Stairs count now")
    assert "Stairs count now" not in last(w, "devlogs")
    await sue.desk(1)
    await sue.press("Sign")
    assert "Stairs count now" in last(w, "devlogs") and "Night lights" not in last(w, "devlogs")


async def test_a_clip_about_something_new(w):
    hilda, sue, mo = await team(w)
    await w.person(KIAN).say("devlogs", "**New:** passengers use elevators now. They queue and wait for the doors.", gid=MAIN)
    await w.wait(hours=2)
    await w.round()
    await mo.desk(1)
    assert "elevators" in mo.card, mo.card
    await mo.press("Hand in")
    await mo.fill("youtu.be/abc123", "Going up! The new elevators are in.")
    await sue.desk(1)
    await sue.press("Sign")
    assert "Going up!" in last(w, "socials") and "youtu.be/abc123" in str(w.in_channel("socials", MAIN)[-1])


async def test_a_creator_is_signed_by_the_head(w):
    hilda, sue, mo = await team(w)
    await mo.desk()
    await mo.press("Something else")
    await mo.press("Start", by="creator")
    await mo.press("Hand in")
    await mo.fill("youtube.com/@plane", "12k followers, real comments")
    await sue.desk()
    assert "@plane" not in sue.card
    await hilda.desk(1)
    assert "youtube.com/@plane" in hilda.card, hilda.card
    await hilda.press("Sign")
    assert not w.mod("signoff").waiting()


async def test_an_event(w):
    hilda, sue, mo = await team(w)
    await mo.desk()
    await mo.press("More")
    await mo.press("Plan")
    await mo.fill("Rush hour at Palanga", "tomorrow 18:00", "60", "Join the group flight")
    await mo.press("Hand it in")
    assert not w.d.events, "a Senior signs first"
    await sue.desk(1)
    await sue.press("Sign")
    assert [e["name"] for e in w.d.events.values()] == ["Rush hour at Palanga"]


async def test_announcements_and_pings(w):
    """The Head of Media writes to everyone alone. Another Head can write too, but a ping needs the Head of Media's name."""
    hilda, sue, mo = await team(w)
    ari = await w.staff("Ari", "support", "head")
    await hilda.command("staff", gid=MAIN)
    await hilda.choose("Post an announcement")
    await hilda.choose("announcements")
    await hilda.choose("announcements", menu=1)
    await hilda.press("Write it")
    await hilda.fill("The elevators are here", "Passengers use elevators now.")
    await hilda.press("Post it")
    assert "The elevators are here" in last(w, "announcements")
    await ari.command("staff", gid=MAIN)
    await ari.choose("Post an announcement")
    await ari.choose("socials")
    await ari.choose("socials", menu=1)
    await ari.press("Write it")
    await ari.fill("New clip", "Look at the new elevators!")
    await ari.press("Hand it in")
    assert "New clip" not in last(w, "socials")
    await hilda.desk(1)
    assert "It pings" in hilda.card and "Look at the new elevators!" in hilda.card, hilda.card
    await hilda.press("Sign")
    assert "New clip" in last(w, "socials")
    # without a ping too: what the whole server reads has two names, and whoever signs sees every word and the picture
    await ari.command("staff", gid=MAIN)
    await ari.choose("Post an announcement")
    await ari.choose("announcements")
    await ari.press("Write it")
    long = "\n".join(f"Line {i}: a little bit of news about support." for i in range(40))
    await ari.fill("Support news", long, "https://example.com/pic.png")
    assert "Post it" not in ari.labels
    await ari.press("Hand it in")
    assert "Support news" not in last(w, "announcements")
    await hilda.desk(1)
    assert "Nobody gets a ping" in hilda.card and "Line 39" in hilda.card and "pic.png" in hilda.card, hilda.card
    await hilda.press("Sign")
    assert "Support news" in last(w, "announcements") and "Line 39" in last(w, "announcements")


async def test_their_part_of_an_update(w):
    hilda, sue, mo = await team(w)
    dd, k = w.bot.get_cog("DevDesk"), w.person(KIAN)
    await dd.new_item("idea", "Night lights at La Palma", "", by=KIAN)
    await w.settle()
    await dd.mark_fixed("DEV-1", KIAN)
    await w.settle()
    await w.round()
    await hilda.press("Sign my part", on=w.panel("next_update"))
    await hilda.press("Sign")
    assert w.mod("nextupdate").line("media").state == "signed"
    await k.press("Sign my part", on=w.panel("next_update"))
    assert "Signed already" in k.card, "nobody works in the other two yet: nothing is left to sign"


if __name__ == "__main__":
    play_all(globals())
