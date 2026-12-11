"""Offline tests for Send to devs: the bot writes the dev report from what the player wrote (asbot/devdraft.py),
with the game's own words (asbot/gamewords.py). python tests/test_devdraft.py"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ASBOT_DATA", tempfile.mkdtemp())
os.environ.setdefault("GUILD_ID", "1347984080842788914")


from asbot import db, devboard as dv, devdraft as dd, gamewords as gw  # noqa: E402

CARGO = ("hi so when i land the a320 at la palma and open the cargo door it wont close. it should close like other "
         "airports. i tried rejoining 3 times. on my phone https://youtu.be/abc")


def fresh():
    dv.tables()
    db.run("DELETE FROM dev_items")


def test_full_report():
    fresh()
    d = dd.draft(CARGO, "Pilot_Sam")
    assert d.title == "Cargo door won't close (A320, La Palma, mobile)", d.title
    assert (d.kind, d.area, d.device, d.place, d.aircraft) == ("bug", "Ground crew", "Mobile", "La Palma", "A320")
    assert d.steps == ["When I land the a320 at la palma", "Open the cargo door it won't close"]
    assert d.expected.startswith("It should close") and d.tried.startswith("I tried rejoining")
    assert d.proof == ["https://youtu.be/abc"] and d.priority == 2
    r = d.report()
    for bit in ("Area: Ground crew", "Device: Mobile", "Steps:\n1. When I land", "Expected:", "Already tried:",
                "Proof: https://youtu.be/abc", "Player: Pilot_Sam", "Priority guess: P2"):
        assert bit in r, bit


def test_kinds_and_priority():
    fresh()
    d = dd.draft("i bought the 737 gamepass with robux but i didnt get it")
    assert (d.kind, d.priority) == ("purchase", 1) and d.title == "Gamepass not received (737)", d.title
    assert dd.draft("the game crashes every time i spawn the atr on pc").priority == 1
    assert dd.draft("someone is using an exploit to fly").kind == "exploit"
    q = dd.draft("how do i unlock the bigger planes in the shop")
    assert (q.kind, q.priority) == ("question", 3)
    d = dd.draft("pls help my passengers sit on top of the plane when boarding")
    assert d.title == "Passengers sit on top of the plane when boarding", d.title
    assert d.area == "Passengers" and d.steps == []                                 # one sentence = title
    assert dd.draft("").title == "Untitled" and dd.draft("lol").title == "Untitled"
    long = dd.draft("x " * 400 + "broken")
    assert len(long.title) <= 70


def test_titles_are_written_from_the_parts():
    """Kian, 2026-12-11: "it gives inaccurate titles and just randomly pulls it out of the text". The title is
    built from the thing in the game + what goes wrong with it + where, never a sentence copied from the ticket."""
    fresh()
    for text, title in (
        # the thing is named in one clause, "it" in the next
        ("when i try to press on the gpu it does not work and also placing and removing chocks does not work. "
         "all the other buttons work", "Ground power and chocks don't work"),
        # "it's not letting me" = can't do what they were trying to do; a second thing behind "as well as"
        ("im on mobile trying to stow the ground power and its not letting me, i play on ipad. another player did "
         "it for me on pc so i think its a mobile issue as well as taking away the chocks to the wheels",
         "Can't stow ground power, same with chocks (mobile)"),
        # chatter in front, the real problem behind it, where it happens in the brackets
        ("sorry to complain. I always use my private server. earlier it only shows black screen after i skipped "
         "the loading screen. (i tried to rejoin and its still black)",
         "Black screen after I skipped the loading screen (private server)"),
        ("the game keeps crashing when i spawn the atr at iloilo on my ipad",
         "Game crashes when I spawn the ATR 72 (Iloilo, mobile)"),
        ("my passengers are stuck at the gate and wont board the plane", "Passengers are stuck at the gate"),
        ("the pushback tug is connected but it wont move, it says taxiway occupied", "Pushback tug won't move"),
        ("speedbrake cant be stowed with the key after landing, only with the mouse",
         "Speedbrake can't be stowed with the key after landing"),
        ("jetway gets stuck when docking to the a320neo at iloilo",
         "Jetway is stuck when docking to the A320neo (Iloilo)"),
        ("bags float in the air after i drop them", "Bags float in the air after I drop them"),
        ("my gamepass is gone after i bought it. i rejoined twice on mobile and it is still missing",
         "Gamepass is missing after I bought it (mobile)"),
        ("The plane froze when i touched down on the runway", "Plane freezes when I touched down on the runway"),
        ("the baggage carts are very very bright at night", "Baggage carts are very very bright at night"),
        ("i dont have a problem i want ask about can i upload video in liveries for tutorial pls?",
         "Can I upload video in liveries for tutorial?"),
    ):
        assert dd.draft(text).title == title, (text, dd.draft(text).title)
    for text in ("x " * 300 + "the door is broken " + "very " * 80, "a" * 500 + " is not working at all on my phone"):
        assert len(dd.draft(text).title) <= dd.MAX_TITLE


def test_several_problems_in_one_report():
    """One ticket with four bugs: the title is the first one, the dev item lists all of them."""
    fresh()
    text = ("passengers dont load, also luggage glitches when you get to the destination, you cant load more luggage "
            "for a multi leg flight, also with ai only on players can still interfere with the bags")
    d = dd.draft(text)
    assert d.title == "Passengers don't load (+3 more)", d.title
    assert d.problems == ["Passengers don't load", "Bags glitch when you get to the destination",
                          "Can't load more bags for a multi leg flight",
                          "With ai only on players can still interfere with the bags"], d.problems
    body = d.body(text)
    assert "**Problems in this report (4)**\n1. Passengers don't load\n2. Bags glitch" in body, body
    one = dd.draft("the cargo door wont close")
    assert one.problems == ["Cargo door won't close"] and "Problems in this report" not in one.body("x")
    # a cockpit report without a single full stop still gets its real subject
    d = dd.draft("MCDU and ND panel on aircraft (tested on A320) not working, flight plan and direct buttons are "
                 "not reflected on ND, DIRECT mode isnt working as well")
    assert d.title == "MCDU and navigation display don't work (A320, +2 more)", d.title
    assert d.problems[1:] == ["Flight plan and direct buttons are not reflected on ND", "DIRECT mode isn't working"]


def test_the_games_own_words():
    names = [h.thing.name for h in gw.things("the gpu and the chalks near the cargo door of the plane")]
    assert names == ["Ground power", "Chocks", "Cargo door", "Plane"], names
    assert gw.join(["Ground power", "Chocks", "MCDU"]) == "Ground power, chocks and MCDU"
    for text, area in (("the belt loader launches bags", "Ground crew"), ("npcs dont board", "Passengers"),
                       ("the mcdu is blank", "Aircraft"), ("check in desk camera", "Airport"),
                       ("so much lag on xbox", "Performance"), ("the menu is squashed", "UI"),
                       ("i bought robux item", "Purchases"), ("hello there", "Other")):
        assert gw.area_of(text) == area, (text, gw.area_of(text))
    assert gw.device_of("on my ipad") == "Mobile" and gw.device_of("xbox series x") == "Console"
    assert gw.place_of("at PLQ stand 3") == "Palanga" and gw.aircraft_of("the a320 neo") == "A320neo"
    assert gw.symptom("it wont close").kind == "negverb" and gw.symptom("the game crashed").kind == "crash"
    assert gw.symptom("hang on a second") is None and gw.symptom("i am not sure") is None
    # the same bug in other words, and what is not the same bug
    a = "Can't stow ground power, same with chocks (mobile)"
    assert gw.same_bug(a, "press on the ground power it does not work and placing chocks does not work")
    assert not gw.same_bug(a, "ground power and chocks dont work on xbox"), "another device = another report"
    assert not gw.same_bug(a, "the cargo door wont close") and not gw.same_bug("lag", "lag")


def test_a_likely_same_bug_is_named_but_never_merged():
    fresh()
    first = dd.draft("im on mobile trying to stow the ground power and its not letting me, same with the chocks")
    r, _ = dv.add("bug", first.title, first.body("im on mobile trying to stow the ground power and its not "
                                                 "letting me, same with the chocks"))
    d = dd.draft("when i press on the gpu it does not work and also placing and removing chocks does not work")
    assert d.similar is None and d.likely == (dv.code(r["id"]), r["title"]), (d.similar, d.likely)
    assert f"**Maybe the same bug as:** {dv.code(r['id'])}" in d.body("x")
    assert dd.draft("the cargo door wont close").likely is None
    dv.set_status(r["id"], "shipped", None)
    assert dd.draft("when i press on the gpu it does not work and the chocks too").likely is None, "closed items"


def test_similar_and_many_reports():
    fresh()
    r, _ = dv.add("bug", "Cargo door won't close at La Palma")
    d = dd.draft("the cargo door won't close at la palma")
    assert d.similar and d.similar[0] == dv.code(r["id"])
    db.run("UPDATE dev_items SET reports=5 WHERE id=?", r["id"])
    assert dd.draft("the cargo door won't close at la palma").priority == 1     # 5+ reports: P1


def test_the_bot_writes_the_whole_report():
    """Send to devs has no form any more: the bot writes the dev item, one fact per line."""
    fresh()
    d = dd.draft(CARGO)
    b = d.body(CARGO, "pilot (`9`)", 2)
    assert b.startswith("**What the player said**") and "**Area:** Ground crew" in b, b
    assert "**Player:** pilot" in b and "**Screenshots:** **2**" in b and " · " not in b
    assert "**Screenshots:**" not in d.body(CARGO) and "(nothing written)" in dd.draft("").body("")


def test_gate_only_lets_game_problems_through():
    """Kian, 2026-12-10: the bot checks it is a game bug before anything lands on the dev board."""
    from asbot import devgate
    for text, kind in (("my plane is stuck at the gate and wont move", "bug"),
                       ("i bought the gamepass and didnt get it", "purchase"),
                       ("someone is using exploits to fly around", "exploit"),
                       ("the baggage cart falls through the floor at la palma on mobile", "bug"),
                       ("player passenger is ontop of plane when boarded", "bug"),
                       ("can you fix the jetbridge it doesnt connect", "bug")):
        c = devgate.check(text)
        assert c.ok and c.kind == kind, (text, c)
    for text, kind in (("i dont have a problem i want ask about can i upload video in liveries for tutorial pls?",
                        "question"),
                       ("how do i get the a350", "question"), ("when is the 747 coming", "question"),
                       ("how much robux is the gamepass", "question"), ("can u add more planes", "idea"),
                       ("thanks", "empty"), ("", "empty")):
        c = devgate.check(text)
        assert not c.ok and c.kind == kind and c.why, (text, c)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
