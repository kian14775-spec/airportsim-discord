"""Offline tests for Send to devs: the bot drafts the dev report from what the player wrote (asbot/devdraft.py)
and the Ask-a-dev form opens with it filled in. python tests/test_devdraft.py"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ASBOT_DATA", tempfile.mkdtemp())
os.environ.setdefault("GUILD_ID", "1347984080842788914")


from asbot import db, devboard as dv, devdraft as dd  # noqa: E402

CARGO = ("hi so when i land the a320 at la palma and open the cargo door it wont close. it should close like other "
         "airports. i tried rejoining 3 times. on my phone https://youtu.be/abc")


def fresh():
    dv.tables()
    db.run("DELETE FROM dev_items")


def test_full_report():
    fresh()
    d = dd.draft(CARGO, "Pilot_Sam")
    assert d.title.startswith("Open the cargo door it won't close") and "(A320, La Palma)" in d.title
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
    assert (d.kind, d.priority) == ("purchase", 1) and "didn't get it" in d.title
    assert dd.draft("the game crashes every time i spawn the atr on pc").priority == 1
    assert dd.draft("someone is using an exploit to fly").kind == "exploit"
    q = dd.draft("how do i unlock the bigger planes in the shop")
    assert (q.kind, q.priority) == ("question", 3)
    d = dd.draft("pls help my passengers sit on top of the plane when boarding")
    assert d.title.startswith("My passengers") and d.area == "Passengers" and d.steps == []   # one sentence = title
    assert dd.draft("").title == "Untitled" and dd.draft("lol").title == "Untitled"
    long = dd.draft("x " * 400 + "broken")
    assert len(long.title) <= 70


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
