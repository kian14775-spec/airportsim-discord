"""Link a Roblox account, pressed through like a real person (tests/world.py): the star, every wrong turn, two people who say
the same account is theirs, the code from our website, Sign in with Roblox, and taking the link away. Nothing connects to
Discord or Roblox: python tests/test_journey_link.py"""
import os
from urllib.parse import parse_qs, urlparse

from world import DALZ, MAIN, Web, buttons, look, play_all

ROCKET, CROSS, CHAOS = 246424, 13058, 295594          # what Roblox calls the three pages of config verify.stars


class Roblox:
    """Roblox as far as linking needs it: accounts, and the stars they gave (the newest first)."""

    def __init__(self, w, **names):
        self.ids = {n.lower(): (i, n) for n, i in names.items()}
        self.stars = {i: [] for i in names.values()}
        self.broken, self.asked = False, 0
        w.web += [("users.roblox.com/v1/usernames", self.by_name), ("users.roblox.com/v1/users/", self.by_id),
                  ("favorite/games", self.favourites),
                  ("avatar-headshot", {"data": [{"imageUrl": "https://tr.rbxcdn.com/face.png"}]})]

    def by_name(self, _url, k):
        if self.broken:
            return Web({"errors": []}, 503)
        got = self.ids.get(k["json"]["usernames"][0].lower())
        return {"data": [{"id": got[0], "name": got[1], "displayName": "Somebody"}] if got else []}

    def by_id(self, url, _k):
        uid = int(url.rsplit("/", 1)[1])
        got = next((n for i, n in self.ids.values() if i == uid), None)
        return {"id": uid, "name": got, "isBanned": False} if got else Web({"errors": []}, 404)

    def favourites(self, url, _k):
        self.asked += 1
        if self.broken:
            return Web({"errors": []}, 429)
        uid, q = int(url.split("/users/")[1].split("/")[0]), parse_qs(urlparse(url).query)
        at = int(q.get("cursor", ["0"])[0])
        rows = self.stars[uid][at:at + 50]
        more = at + 50 < len(self.stars[uid])
        return {"data": [{"id": g} for g in rows], "nextPageCursor": str(at + 50) if more else None}


def page_of(card: dict) -> str:
    return next(b["url"] for b in buttons(card) if b.get("label") == "Open the page")


def link_of(w, who):
    row = w.mod("db").one("SELECT * FROM links WHERE discord_id=?", who.id)
    return (row["roblox_id"], row["roblox_name"]) if row else None


async def ask(w, who, *text):
    """Press Link Roblox under the rules, like everybody does, and type a name."""
    await who.press("Link Roblox", on=w.in_channel("welcome", MAIN)[-1])
    if text:
        await who.fill(*text)
    return who


async def test_a_star_links_the_account(w):
    rb = Roblox(w, Pia_Flies=501)
    pia = await w.new("Pia")
    await ask(w, pia, "@pia_flies")
    assert "Is this you?" in pia.card and "Pia\\_Flies" in pia.card and "Rocket Arena" in pia.card
    assert page_of(pia.msg) == "https://www.roblox.com/games/25415"
    assert pia.labels == ["Open the page", "Done", "Not me"]
    # Done without the star: nothing is linked, and the card says what to do
    await pia.press("Done")
    assert "I can't see it yet" in pia.card and link_of(w, pia) is None and "Traveler" not in pia.roles(MAIN)
    # the star on another page doesn't count
    rb.stars[501] = [CROSS]
    await pia.press("Done")
    assert "I can't see it yet" in pia.card and link_of(w, pia) is None
    rb.stars[501] = [ROCKET, CROSS]
    await pia.press("Done")
    assert "You're verified" in pia.card and "Pia\\_Flies" in pia.card and "You can take the star away now" in pia.card
    assert link_of(w, pia) == (501, "Pia_Flies") and "Traveler" in pia.roles(MAIN)
    assert pia.member(MAIN).nick == "Pia_Flies" and "You're verified and all set" in pia.dm
    # only they ever saw it, and the old page can't be used again
    assert w.mod("db").one("SELECT * FROM star_links") is None


async def test_it_still_works_after_a_restart(w):
    rb = Roblox(w, PiaFlies=501)
    pia = await w.new("Pia")
    await ask(w, pia, "PiaFlies")
    rb.stars[501] = [ROCKET]
    w.bot._connection._view_store._synced_message_views.clear()       # what a restart forgets
    await pia.press("Done")
    assert link_of(w, pia) == (501, "PiaFlies")


async def test_every_wrong_turn_has_a_way_on(w):
    rb = Roblox(w, PiaFlies=501, Other=502)
    w.fine.append("Roblox said")
    pia = await w.new("Pia")
    await ask(w, pia, "Pia the Pilot")                                # a display name
    assert "I can't find that name" in pia.card and pia.labels == ["Try again"]
    await pia.press("Try again")
    await pia.fill("nobodyhere")
    assert "I can't find that name" in pia.card
    rb.broken = True
    await pia.press("Try again")
    await pia.fill("PiaFlies")
    assert "Roblox doesn't answer right now" in pia.card and pia.labels == ["Try again"]
    rb.broken = False
    await pia.press("Try again")
    await pia.fill("Other")                                           # somebody else by mistake
    assert "**Other**" in pia.card
    await pia.press("Not me")
    await pia.fill("https://www.roblox.com/users/501/profile")        # the link of a profile works too
    assert "**PiaFlies**" in pia.card and "Other" not in pia.card
    rb.broken = True
    await pia.press("Done")
    assert "Roblox doesn't answer right now" in pia.card and "Done" in pia.labels
    rb.broken = False
    w.now += 31 * 60                                                  # came back much later
    rb.stars[501] = [ROCKET]
    await pia.press("Done")
    assert "Let's start again" in pia.card and link_of(w, pia) is None
    await pia.press("Start again")
    await pia.fill("PiaFlies")
    assert "Crossroads" in pia.card                                   # Rocket Arena has their star by now
    rb.stars[501].insert(0, CROSS)
    await pia.press("Done")
    assert link_of(w, pia) == (501, "PiaFlies")


async def test_stars_everywhere_means_take_one_off(w):
    rb = Roblox(w, PiaFlies=501)
    rb.stars[501] = list(range(60)) + [ROCKET, CHAOS, CROSS]          # old stars, on the second page of the list
    pia = await w.new("Pia")
    await ask(w, pia, "PiaFlies")
    assert "so it goes off" in pia.card
    await pia.press("Done")
    assert "I can't see it yet" in pia.card
    rb.stars[501].remove(ROCKET)
    await pia.press("Done")
    assert "You can put the star back now" in pia.card
    assert link_of(w, pia) == (501, "PiaFlies")


async def test_two_people_one_account(w):
    """Somebody types the name of another player. One star never counts for both."""
    rb = Roblox(w, PiaFlies=501)
    pia, tom = await w.new("Pia"), await w.new("Tom")
    await ask(w, tom, "PiaFlies")
    await ask(w, pia, "PiaFlies")
    assert page_of(tom.msg) != page_of(pia.msg)
    rb.stars[501] = [CROSS]                                           # the page Pia got
    await tom.press("Done")
    assert "I can't see it yet" in tom.card and link_of(w, tom) is None
    await pia.press("Done")
    assert link_of(w, pia) == (501, "PiaFlies")


async def test_the_code_from_our_website(w):
    Roblox(w, PiaFlies=501)
    pia, tom = await w.new("Pia"), await w.new("Tom")
    sl = w.mod("starlink")
    code = sl.new_code(501, "PiaFlies", w.now)
    await ask(w, pia, code)
    assert "You're verified" in pia.card and link_of(w, pia) == (501, "PiaFlies")
    await ask(w, tom, code)                                           # it works once
    assert "This code doesn't work anymore" in tom.card and link_of(w, tom) is None
    await tom.press("Try again")
    await tom.fill(sl.new_code(502, "TomFlies", w.now).replace("-", ""))      # the dash is easy to forget
    assert link_of(w, tom) == (502, "TomFlies")
    tom = await w.new("Tom2")
    await ask(w, tom, "12345678")                                     # that can be a name too
    assert "I can't find that name" in tom.card
    old = sl.new_code(501, "PiaFlies", w.now)
    w.now += 11 * 60
    await tom.press("Try again")
    await tom.fill(old)
    assert "This code doesn't work anymore" in tom.card and link_of(w, tom) is None


async def test_linked_already(w):
    rb = Roblox(w, PiaFlies=501, PiaTwo=502)
    pia = await w.new("Pia")
    await ask(w, pia, w.mod("starlink").new_code(501, "PiaFlies", w.now))
    await ask(w, pia)
    assert "Linked to **PiaFlies**" in pia.card and pia.labels == ["Link another account", "Remove my link"]
    await pia.press("Link another account")
    await pia.fill("PiaTwo")
    rb.stars[502] = [ROCKET]
    await pia.press("Done")
    assert link_of(w, pia) == (502, "PiaTwo") and pia.member(MAIN).nick == "PiaTwo"
    await ask(w, pia)
    await pia.press("Remove my link")
    assert "Your link is removed" in pia.card and link_of(w, pia) is None
    assert "Traveler" not in pia.roles(MAIN) and not pia.member(MAIN).nick


async def test_verified_by_another_bot_before(w):
    Roblox(w, PiaFlies=501)
    pia = await w.new("Pia")
    g = w.bot.get_guild(MAIN)
    await pia.member(MAIN).add_roles(next(r for r in g.roles if r.name == "Traveler"))
    await w.settle()
    await ask(w, pia)
    assert "doesn't know your Roblox account yet" in pia.card
    await pia.press("Link my account")
    await pia.fill("PiaFlies")
    assert "Is this you?" in pia.card


async def test_sign_in_with_roblox_and_the_other_way(w):
    """Who can use Roblox's own sign-in sees it first. The star is still there for them."""
    Roblox(w, DalzFlies=501)
    os.environ.update(ROBLOX_CLIENT_ID="123", PUBLIC_URL="https://bot.example.app")
    cfg = w.mod("core").cfg()
    cfg["verify"]["oauth_testers"] = [DALZ]
    dalz, pia = w.person(DALZ), await w.new("Pia")
    await ask(w, dalz)
    assert dalz.labels == ["Sign in with Roblox", "Another way"]
    url = next(b["url"] for b in buttons(dalz.msg) if b.get("label") == "Sign in with Roblox")
    assert url.startswith("https://apis.roblox.com/oauth/v1/authorize") and "prompt" not in url
    state = parse_qs(urlparse(url).query)["state"][0]
    await w.mod("cogs.verify").oauth_done(w.bot, dalz.member(MAIN), 501, "DalzFlies", state)
    await w.settle()
    assert "You're verified" in dalz.card and link_of(w, dalz) == (501, "DalzFlies")       # the card changed by itself
    await ask(w, pia)
    assert pia.form and not pia.private                               # everybody else: straight to the name
    cfg["verify"]["oauth"] = True                                     # Roblox said yes
    await ask(w, pia)
    assert pia.labels == ["Sign in with Roblox", "Another way"]
    await pia.press("Another way")
    await pia.fill("DalzFlies")
    assert "Is this you?" in look(pia.msg)


if __name__ == "__main__":
    play_all(globals())
