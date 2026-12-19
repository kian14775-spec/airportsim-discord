"""Offline tests for the Help Center (asbot/helpcenter.py + cogs/helpcenter_ui.py + its hooks in cogs/tickets.py):
the answer library, matching (incl. the old bad case: a "label the template parts" question must never get the
"where are the templates" answer), ideas vs problems, the auto-pause, and the #support screens.
Nothing connects to Discord: python tests/test_helpcenter.py"""
import asyncio
import os
import re
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ASBOT_DATA", tempfile.mkdtemp())
os.environ.setdefault("GUILD_ID", "1347984080842788914")

import discord  # noqa: E402
import yaml  # noqa: E402

from asbot import db, helpcenter as hc  # noqa: E402
from asbot.cogs import helpcenter_ui as hui, tickets as tk  # noqa: E402

MEMBER = 900
no_issue = mock.patch.object(tk, "known_issue", lambda text: None)


def fresh():
    db.run("DELETE FROM kv")
    db.run("DELETE FROM tickets")


def ids_in(view) -> list[str]:
    return [getattr(c, "custom_id", None) or getattr(c, "url", None) for c in view.walk_children()
            if isinstance(c, (discord.ui.Button, discord.ui.Select, discord.ui.DynamicItem))]


# ---------- the library ----------
def test_library_is_sound():
    d = hc.load()
    ids = [a["id"] for a in d["answers"]]
    assert len(ids) == len(set(ids)) and len(ids) >= 40, "ids unique, ~40+ answers"
    keys = set(re.findall(r"key: ([a-z_]+)", (ROOT / "layout" / "server.yaml").read_text(encoding="utf-8")))
    for a in d["answers"]:
        assert 5 <= len(a.get("examples") or []), f"{a['id']}: needs 5+ examples"
        assert len(a["title"]) <= 80 and a["text"].strip(), a["id"]   # 80 = a button label
        assert a.get("action") in (None, "bug", "report", "appeal", "apply", "ideas"), a["id"]
        for k in re.findall(r"\{#([a-z_]+)\}", a["text"]):
            assert k in keys, f"{a['id']}: no channel key {k} in layout/server.yaml"
        low = a["text"].lower()
        assert "vip" not in low and "double cash" not in low, f"{a['id']}: VIP / Double Cash aren't for sale"
    for topic, lst in d["topics"].items():
        assert lst and len(lst) <= 24 and all(x in d["by_id"] for x in lst), topic
    support = {t["key"] for t in yaml.safe_load((ROOT / "config" / "bot.yaml").read_text(encoding="utf-8"))
               ["support"]["topics"]}
    assert set(d["topics"]) <= support, "every Help Center list belongs to a #support topic"
    assert "livery" in support and tk.DESK_OF["livery"] == "help_desk"


def test_every_example_finds_its_own_answer():
    fresh()
    for a in hc.load()["answers"]:
        for ex in a["examples"]:
            assert a["id"] in hc.suggest(ex), (a["id"], ex, hc.ranked(ex)[:3])


def test_real_wordings():
    fresh()
    cases = {
        "where can i download the a320 template": "livery_templates",
        "which bit of the template is the tail": "template_parts",
        "i bought the starter pack but didnt get anything": "starter_pack",
        "i paid robux for cash and its not there": "purchase_missing",
        "my plane wont start the engines": "engines",
        "the game is stuck on loading screen": "stuck_loading",
        "im stuck under the map": "stuck_spot",
        "how do i fly the plane on xbox": "controller",
        "my livery has been pending for 3 days": "livery_waiting",
        "why did my livery get declined": "livery_denied",
        "how big should my livery image be": "livery_size",
        "la palma is locked": "la_palma_locked",
        "someone is hacking in my server": "report_player",
        "i got banned for no reason": "ban_appeal",
        "the game keeps crashing": "lag",
        "i flew to la palma but i got no money": "pilot_not_paid",
        "how do i become staff": "apply_staff",
        "i found a glitch with the doors": "report_bug",
    }
    for text, want in cases.items():
        got = hc.suggest(text)
        assert got and got[0] == want, (text, want, hc.ranked(text)[:3])


def test_template_location_never_answers_a_which_part_question():
    """The old keyword answers sent 'which part is which' people to the template download. Never again."""
    fresh()
    for text in ("can you label which part of the livery template is which", "which part of the template is the wing",
                 "what side of the template is the left side", "i dont understand which part is the tail"):
        assert "livery_templates" not in hc.suggest(text), text
        assert hc.suggest(text)[0] == "template_parts", (text, hc.ranked(text)[:3])
    assert hc.score("can you label which part of the livery template is which", "livery_templates") == 0


def test_vague_text_gets_no_guess():
    fresh()
    for text in ("hello", "i need help", "my game is weird", "pls help asap", "?", ""):
        assert hc.suggest(text) == [], (text, hc.ranked(text)[:3])
        assert hc.best(text) is None


def test_typos_still_match():
    fresh()
    assert hc.suggest("where is the livry templete")[0] == "livery_templates"


# ---------- ideas vs problems ----------
def test_requests_are_ideas():
    for text, want in [("please add the 747", True), ("can you make a new airport", True),
                       ("could the devs add more planes", True), ("you should add trains", True),
                       ("add a new job pls", True), ("i have a suggestion", True),
                       ("how do i add a livery", False), ("can you help me", False),
                       ("my livery wont add", False), ("can you label which part is which", False)]:
        assert hc.is_request(text) == want, text
    fresh()
    with no_issue:
        assert hui.decide("please add the 747", "help")[0] == "idea"
        assert hui.decide("please add a fix for the doors bug", "bug")[0] != "idea", "a bug is never sent to #ideas"
        what, ids, _ = hui.decide("my plane wont start the engines", "help")
        assert what == "pick" and ids[0] == "engines"
        assert hui.decide("my game is weird", "help") == ("open", [], None)
        assert "engines" not in hui.decide("my plane wont start the engines", "help", tried=["engines"])[1]
    with mock.patch.object(tk, "known_issue", lambda text: "Doors don't open at gate 4"):
        what, _, issue = hui.decide("the doors at gate 4 wont open", "bug")
        assert what == "pick" and issue == "Doors don't open at gate 4", "a known bug is offered before a ticket"
        assert hui.decide("the doors wont open", "report")[2] is None, "reports never get a known issue"


# ---------- learning loop ----------
def test_pause_after_too_many_still_broken():
    fresh()
    paused_at = None
    for i in range(20):
        hc.note("pushback", "shown")
        if hc.note("pushback", "fixed" if i < 7 else "broken"):
            paused_at = i
    assert paused_at == 19 and hc.paused("pushback"), "7 of 20 fixed = 35% -> paused on the 20th"
    assert "pushback" not in hc.topic_ids("help") and "pushback" not in hc.suggest("how do i push back")
    assert hc.note("pushback", "broken") is False, "pauses (and tells the leads) once"
    hc.unpause("pushback")
    assert not hc.paused("pushback") and hc.stats("pushback")["shown"] == 0 and "pushback" in hc.topic_ids("help")
    fresh()
    for i in range(30):
        assert hc.note("engines", "fixed" if i % 2 else "broken") is False, "50% fixed stays on"


def test_typed_problem_waits_30_minutes():
    fresh()
    hc.hold(MEMBER, topic="help", text="x", extra="", username="", tried=[])
    assert hc.held(MEMBER)["topic"] == "help"
    with mock.patch.object(db, "now", lambda: 10 ** 12):
        assert hc.held(MEMBER) is None
    hc.drop(MEMBER)
    assert hc.held(MEMBER) is None


# ---------- the screens ----------
def test_screens():
    fresh()
    lst = ids_in(hui.list_card("help"))
    assert lst == ["asbot:hc:list:help"]
    sel = hui.ProblemSelect("help").item
    assert len(sel.options) <= 25 and sel.options[-1].value == hui.MORE
    plain = ids_in(hui.answer_card("engines", "help", None))
    assert plain == ["asbot:hc:fix:help:engines", "asbot:hc:still:help:engines", "asbot:hc:back:help:"]
    assert ids_in(hui.answer_card("report_bug", "bug", None))[0] == "asbot:hc:go:bug:report_bug"
    assert ids_in(hui.answer_card("idea", "other", None)) == ["asbot:hc:back:other:"], "no link without a channel"
    feed = NS(jump_url="https://discord.com/channels/1/2")
    with mock.patch.object(hui, "channel", lambda g, k: feed if k == "feedback" else None), \
            mock.patch("asbot.core.channel", lambda g, k: None):
        assert ids_in(hui.answer_card("idea", "other", object()))[0] == feed.jump_url
    pick = ids_in(hui.pick_card("help", ["engines", "pushback"], "Doors stuck"))
    assert pick == ["asbot:hc:show:help:engines", "asbot:hc:show:help:pushback", "asbot:hc:known:help:",
                    "asbot:hc:none:help:"]
    for cid in plain + pick:   # every button finds its way back after a restart
        assert re.fullmatch(hui.HCButton.__discord_ui_compiled_template__, cid), cid
    assert len("asbot:hc:still:purchase:private_server_manage") < 100


def interaction(sent, modals, followups=None, edits=None):
    async def send_message(*a, **k):
        sent.append(k.get("view") or (a[0] if a else None))

    async def send_modal(m):
        modals.append(m)

    async def edit_message(**k):
        (edits if edits is not None else sent).append(k.get("view"))

    async def defer(**k):
        return None
    return NS(user=NS(id=MEMBER, name="m", display_name="M", roles=[]), guild=None,
              response=NS(send_message=send_message, send_modal=send_modal, edit_message=edit_message, defer=defer),
              followup=NS(send=mock.AsyncMock()), client=None)


def test_topic_menu_shows_the_list_first():
    fresh()
    sel = tk.TopicSelect()
    assert "livery" in [o.value for o in sel.options]
    cog = NS(blocked_reason=lambda u, topic="": None)
    for on, want in ((True, "list"), (False, "modal")):
        sent, modals = [], []
        inter = interaction(sent, modals)
        inter.client = NS(get_cog=lambda n: cog)
        with mock.patch.object(hc, "enabled", lambda: on), \
                mock.patch.object(type(sel), "values", new_callable=mock.PropertyMock, return_value=["help"]):
            asyncio.run(sel.callback(inter))
        assert (want == "list" and sent and not modals) or (want == "modal" and modals and not sent), on
    sent, modals = [], []
    inter = interaction(sent, modals)
    inter.client = NS(get_cog=lambda n: cog)
    with mock.patch.object(hc, "enabled", lambda: True), \
            mock.patch.object(type(sel), "values", new_callable=mock.PropertyMock, return_value=["report"]):
        asyncio.run(sel.callback(inter))
    assert modals and not sent, "Report a player has no list: straight to the form"


def test_form_then_ticket_flows():
    fresh()
    opened = []

    async def open_(inter, topic, text, extra, username, tried=()):
        opened.append((topic, text, list(tried)))
    cog = NS(blocked_reason=lambda u, topic="": None, open=open_)
    sent, modals = [], []
    inter = interaction(sent, modals)
    inter.client = NS(get_cog=lambda n: cog)
    with no_issue:
        # nothing fits -> the ticket opens straight away, with what they tried
        asyncio.run(hui.after_form(inter, "help", "my game is weird", "", "", ["pushback"]))
        assert opened == [("help", "my game is weird", ["pushback"])] and hc.held(MEMBER) is None
        # a clear match -> "Is it one of these?" and the text waits
        asyncio.run(hui.after_form(inter, "help", "my plane wont start the engines", "", "", []))
        assert sent and hc.held(MEMBER)["text"] == "my plane wont start the engines"
        # Still not working on that answer -> the ticket opens with the typed text + the answer tried
        asyncio.run(hui.HCButton("still", "help", "engines").callback(inter))
        assert opened[-1] == ("help", "my plane wont start the engines", ["engines"]) and hc.held(MEMBER) is None
        assert hc.stats("engines")["broken"] == 1
        # from the list (nothing typed): Still not working -> the form, prefilled with what they tried
        asyncio.run(hui.HCButton("still", "help", "pushback").callback(inter))
        assert isinstance(modals[-1], tk.IssueModal) and modals[-1].tried == ["pushback"]
        assert "push" in modals[-1].details.placeholder.lower()
        # an idea -> the idea card, "No, I need help" still opens the ticket
        asyncio.run(hui.after_form(inter, "help", "please add the 747", "", "", []))
        asyncio.run(hui.HCButton("help", "help", "").callback(inter))
        assert opened[-1] == ("help", "please add the 747", [])
        # That fixed it -> counted, nothing waits
        hc.hold(MEMBER, topic="help", text="x", extra="", username="", tried=[])
        asyncio.run(hui.HCButton("fix", "help", "engines").callback(inter))
        assert hc.stats("engines")["fixed"] == 1 and hc.held(MEMBER) is None
    # the Report it button opens the bug form that checks known issues first
    asyncio.run(hui.HCButton("go", "bug", "report_bug").callback(inter))
    assert isinstance(modals[-1], tk.IssueModal) and modals[-1].topic["key"] == "bug" and modals[-1].check


def test_open_with_help_center_goes_to_a_person():
    """Help Center on: no DM guessing after the form; staff see what the member already tried."""
    fresh()
    with mock.patch.object(tk.Tickets, "__init__", lambda self, bot: None):
        c = tk.Tickets(None)
    guild = NS(id=1347984080842788914, get_member=lambda uid: None)
    c.bot = NS(get_guild=lambda gid: guild, guild_id=guild.id)
    c.blocked_reason = lambda u, topic="": None
    thread = NS(id=7001, send=mock.AsyncMock())
    forum = NS(available_tags=[], create_thread=mock.AsyncMock(return_value=NS(thread=thread)))
    c.desk = lambda topic: forum
    c.ping_on_duty = mock.AsyncMock()
    dms = []

    async def send(**k):
        dms.append(k)
    user = NS(id=MEMBER, name="m", display_name="M", send=send, mention="<@900>")
    inter = NS(user=user, followup=NS(send=mock.AsyncMock()))
    with mock.patch.object(discord, "ForumChannel", NS), mock.patch.object(hc, "enabled", lambda: True), \
            mock.patch.object(tk, "gather_profile", mock.AsyncMock(return_value={})), \
            mock.patch.object(tk, "staff_card", lambda t: None), \
            mock.patch.object(tk, "log_staff", mock.AsyncMock()), no_issue:
        asyncio.run(c.open(inter, "help", "my plane wont start the engines at all", "", "", tried=["engines"]))
    t = tk.open_ticket_for(MEMBER)
    assert t and t["status"] == "open", "a person, not the Support Agent"
    card = db.kv_get(f"tcard:{t['id']}")
    assert card["hc_tried"] == ["engines"] and "tried" in card["flag"] and card["helper"] is None
    assert "Thanks, the team has your message." in str(dms[0]["view"].to_components())


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
