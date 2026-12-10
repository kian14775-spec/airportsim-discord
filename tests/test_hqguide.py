"""Offline tests for the HQ v3 texts + cards (config/hq_guide.yaml, config/handbook.yaml, asbot/hqguide.py,
asbot/handbook.py, asbot/staffprofile.py, cogs/hqguide.py): every link points at a real HQ channel, every card fits
Discord's limits, search finds the right chapter, profiles turn into UTC hours. python tests/test_hqguide.py"""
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

from asbot import crew, handbook, hqguide, staffprofile as sp  # noqa: E402
from asbot.cogs import hqguide as gmod  # noqa: E402

LAYOUT = yaml.safe_load(open(ROOT / "layout" / "hq.yaml", encoding="utf-8"))
CHANNELS = {c["key"]: c for cat in LAYOUT["categories"] for c in cat["channels"]}
G = NS(id=1515668090619428917)


def all_texts(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from all_texts(v)
    elif isinstance(node, list):
        for v in node:
            yield from all_texts(v)


def text_len(view: discord.ui.LayoutView) -> int:
    n = 0
    for item in view.walk_children():
        if isinstance(item, discord.ui.TextDisplay):
            n += len(item.content)
    return n


def count(view: discord.ui.LayoutView) -> int:
    return sum(1 for _ in view.walk_children())


def test_links_point_at_real_channels():
    keys = set()
    for t in list(all_texts(hqguide.data())) + list(all_texts(handbook.data())):
        keys |= set(hqguide.LINK.findall(t))
    missing = keys - set(CHANNELS)
    assert not missing, f"{{#key}} with no HQ channel: {missing}"
    with mock.patch.object(hqguide.sync, "channel_id", lambda gid, k: 555 if k == "handbook" else None):
        assert hqguide.links("see {#handbook} and {#qa_bugs}", 1) == "see <#555> and #qa-bugs"


def test_guides_and_chapters_match_the_layout():
    d = hqguide.data()
    for key in d["guides"]:
        assert key in CHANNELS, key
        assert CHANNELS[key].get("type", "text") == "text", f"guide for a non-text channel: {key}"
    for key in d["forum_guides"]:
        assert CHANNELS[key].get("type") == "forum", key
    assert CHANNELS["handbook"].get("type", "text") == "text" and CHANNELS["duty_board"]["name"] == "ops-center"
    chs = handbook.chapters()
    assert len(chs) == 15 and len({c["key"] for c in chs}) == 15
    for c in chs:
        assert {"key", "title", "what", "sections"} <= set(c), c["key"]
        words = sum(len(b.split()) for _, b in c["sections"])
        assert words <= 200, (c["key"], words)
    for key in gmod.GUIDE_CHAPTER.values():
        assert handbook.index(key) is not None, key
    assert not any(re.search(r"\bMedia\b", t) for t in all_texts(d)), "the team is called Content now"
    emoji = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")
    assert not any(emoji.search(t) for t in list(all_texts(d)) + list(all_texts(handbook.data()))), "no emojis in HQ"
    from asbot.cogs import desk as deskmod
    for topic in ("start", "agreement", "profile", "handbook", "board", "desk", "signon", "leave", "id", "raise", "view"):
        assert handbook.help_text(topic), topic
    assert set(deskmod.DeskButton.LABELS) >= {"read", "profile", "handbook", "open", "agree"}


def test_cards_fit_discord_limits():
    cog = gmod.Guide(NS())
    crew.tables()
    crew.save(crew.Seat(7, "qa", "junior", staff_no=7, tz_min=120))
    views = [("start", gmod.start_view(G.id)), ("agreement", gmod.agreement_view(G.id, 7)),
             ("agreement guest", gmod.agreement_view(G.id, 999)), ("handbook", gmod.handbook_card(G.id)),
             ("contents", gmod.contents_view(G.id)), ("profile", gmod.profile_view(7))]
    for i in range(len(handbook.chapters())):
        views.append((f"chapter {i}", gmod.chapter_view(G.id, i, hit=0)))
    for key in hqguide.data()["guides"]:
        views.append((f"guide {key}", cog.guide_view(G, key)))
    for key, fg in hqguide.data()["forum_guides"].items():
        views.append((f"forum {key}", cog.forum_guide_view(G, fg, key)))
    for key, ex in hqguide.data()["examples"].items():
        assert CHANNELS[key].get("type") == "forum", key
        assert ex["thread"] in ("qa_guide_thread", f"desk_{key}", f"guide:{key}"), key
        views.append((f"example {key}", cog.example_view(G, ex)))
    media = [getattr(i, "custom_id", "") for i in cog.forum_guide_view(G, hqguide.data()["forum_guides"]["media_desk"],
                                                                      "media_desk").walk_children()]
    assert "asbot:media:submit:0" in media and "asbot:help:hb_content" in media
    for name, v in views:
        assert text_len(v) < 4000, (name, text_len(v))
        assert count(v) <= 40, (name, count(v))
        ids = [getattr(i, "custom_id", None) for i in v.walk_children() if getattr(i, "custom_id", None)]
        assert len(ids) == len(set(ids)), (name, ids)
        for i in (getattr(x, "item", x) for x in v.walk_children()):     # DynamicItem -> its button/select
            if isinstance(i, discord.ui.ActionRow):
                assert len(i.children) <= 5, name
            if isinstance(i, discord.ui.Select):
                assert 1 <= len(i.options) <= 25 and i.max_values <= len(i.options), name
                assert all(len(o.label) <= 100 for o in i.options), name
    styles = [i.style for i in (getattr(x, "item", x) for x in gmod.start_view(G.id).walk_children())
              if isinstance(i, discord.ui.Button)]
    assert len(styles) == 5
    assert styles.count(discord.ButtonStyle.primary) == 1 and discord.ButtonStyle.success not in styles
    first, last = gmod.chapter_view(G.id, 0), gmod.chapter_view(G.id, 14)
    btn = lambda v, k: next(i.item for i in v.walk_children() if (getattr(i, "custom_id", "") or "").endswith(k))  # noqa: E731
    assert btn(first, ":b").disabled and not btn(first, ":n").disabled and btn(last, ":n").disabled
    plan = [i for i in (getattr(x, "item", x) for x in cog.guide_view(G, "qa_leads").walk_children())
            if isinstance(i, discord.ui.Button) and i.custom_id == "asbot:qss:plan"]
    assert plan, "the QA supervisors guide carries Plan a session"


def test_search_finds_the_chapter():
    for q, key in (("how do I take leave", "leave"), ("I want to quit staff", "leaving"),
                   ("how do I get promoted to senior", "promotions"), ("what is a severity S1 bug", "qa"),
                   ("who is my manager", "ranks"), ("do I have to sign on", "week")):
        hits = handbook.search(q)
        assert hits and hits[0][0] == key, (q, hits[:2])
    assert handbook.search("") == [] and handbook.search("the a of") == []


def test_profile_to_utc_hours():
    crew.tables()
    crew.save(crew.Seat(8, "support", "junior", staff_no=8))
    assert not sp.filled(8)
    assert sp.set_tz(8, 120) and crew.get(8).tz_min == 120
    assert sp.set_field(8, "hours", ["4", "9"]) == [4]                # Evening 16-20 local; bad value dropped
    assert sp.set_field(8, "days", ["0", "6"]) == [0, 6]
    assert sp.set_field(8, "langs", ["Dutch", "Klingon", "English"]) == ["English", "Dutch"]
    assert sp.filled(8)
    week = sp.usual_week(8, 120)
    assert [h for h in range(24) if week[0][h]] == [14, 15, 16, 17]   # Monday 16-20 UTC+2 = 14-18 UTC
    assert not any(week[2]) and any(week[6])
    late = sp.usual_week(8, 0, {"days": [0], "hours": [5], "langs": [], "devices": []})   # Mon 20-24 at UTC
    assert [h for h in range(24) if late[0][h]] == [20, 21, 22, 23]
    east = sp.usual_week(8, 600, {"days": [0], "hours": [0], "langs": [], "devices": []})  # Mon 00-04 at UTC+10
    assert [h for h in range(24) if east[6][h]] == [14, 15, 16, 17]   # = Sunday 14-18 UTC
    assert len(sp.TZ_CHOICES) == 25 and 0 in sp.TZ_CHOICES and 330 in sp.TZ_CHOICES
    s = dict(sp.summary(8))
    assert s["Time zone"] == "UTC+2" and s["Usual days"] == "Mon, Sun" and s["Languages"] == "English, Dutch"


def test_bug_form_and_sessions_board():
    from asbot.cogs import qa as qmod, qasessions as smod
    m = qmod.LogModal()
    assert len(m.children) == 5, "title, steps, device, how often, proof"
    labels = [c.text for c in m.children if isinstance(c, discord.ui.Label)]
    assert labels == ["Device", "How often does it happen?", "Screenshot or clip (optional)"]
    body = qmod.report_body("1. Land\n2. Open door ", "PC", "Every time")
    assert body.endswith("**Device:** PC\n**How often:** Every time") and "1. Land\n2. Open door\n" in body
    row = {"title": "A320 doors", "start": 1_800_000_000, "state": "planned", "joined": "[1, 2]", "slots": 8,
           "channel_id": 5, "msg_id": 6}
    v = smod.guide_view([row])
    txt = "".join(i.content for i in v.walk_children() if isinstance(i, discord.ui.TextDisplay))
    assert "**A320 doors**" in txt and "**2** of **8** places taken" in txt and "<t:1800000000:R>" in txt


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
