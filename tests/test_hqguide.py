"""Offline tests for HQ v2 texts (config/hq_guide.yaml, asbot/hqguide.py, cogs/hqguide.py): every link and tag
points at a real HQ channel, every card fits Discord's limits. python tests/test_hqguide.py"""
import io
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
from PIL import Image  # noqa: E402

from asbot import cards, db, hqguide  # noqa: E402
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
    for t in all_texts(hqguide.data()):
        keys |= set(hqguide.LINK.findall(t))
    missing = keys - set(CHANNELS)
    assert not missing, f"{{#key}} with no HQ channel: {missing}"
    with mock.patch.object(hqguide.sync, "channel_id", lambda gid, k: 555 if k == "handbook" else None):
        assert hqguide.links("see {#handbook} and {#qa_bugs}", 1) == "see <#555> and #qa-bugs"


def test_guides_and_tags_match_the_layout():
    d = hqguide.data()
    for key in d["guides"]:
        assert key in CHANNELS, key
        assert CHANNELS[key].get("type", "text") == "text", f"guide for a non-text channel: {key}"
    for key in d["forum_guides"]:
        assert CHANNELS[key].get("type") == "forum", key
    tags = set(CHANNELS["handbook"]["tags"])
    for p in d["handbook"]:
        assert p["tag"] in tags, p
        assert {"key", "title", "sections"} <= set(p)
    page_keys = {p["key"] for p in d["handbook"]}
    assert len(page_keys) == len(d["handbook"]) == 11
    assert {k for k, _ in gmod.TEAM_PAGES} <= page_keys
    assert not any(re.search(r"\bMedia\b", t) for t in all_texts(d)), "the team is called Content now"


def test_cards_fit_discord_limits():
    cog = gmod.Guide(NS())
    db.kv_set("hb:qa", 123)
    hqguide.make_sign("welcome", *hqguide.data()["welcome"]["sign"])
    views = [("welcome", cog.welcome_view(G)), ("agreement", cog.agreement_view(G))]
    pages = hqguide.pages()
    for i, p in enumerate(pages):
        hqguide.page_sign(i, p)
        views.append((p["key"], cog.page_view(G, i, p, len(pages))))
    for key in hqguide.data()["guides"]:
        views.append((f"guide {key}", cog.guide_view(G, key)))
    for key, fg in hqguide.data()["forum_guides"].items():
        views.append((f"forum {key}", cog.forum_guide_view(G, fg)))
    for name, v in views:
        assert text_len(v) < 4000, (name, text_len(v))
        assert count(v) <= 40, (name, count(v))
    urls = [i.url for i in views[0][1].walk_children() if isinstance(i, discord.ui.Button) and i.url]
    assert urls == ["https://discord.com/channels/1515668090619428917/123"], urls
    plan = [i for i in (getattr(x, "item", x) for x in cog.guide_view(G, "qa_leads").walk_children())
            if isinstance(i, discord.ui.Button) and i.custom_id == "asbot:qss:plan"]
    assert plan, "the QA supervisors guide carries Plan a session"


def test_sign_strip():
    im = Image.open(io.BytesIO(hqguide.hqart.sign("03", "Your week", "EVERYONE")))
    assert im.size == (1100, 120)
    name = hqguide.make_sign("t", "HQ", "Test")
    assert (cards.BANNERS / f"{name}.png").exists()
    (cards.BANNERS / f"{name}.png").unlink()


def test_boards_draw():
    """The duty board, Control Tower and Dev Desk cards draw their picture and list each dev item once."""
    from asbot import crew, devboard as dv, hqart
    from asbot.cogs import desk as deskmod, devdesk as ddmod
    crew.tables()
    out = Path(os.environ.get("BOARD_OUT", tempfile.mkdtemp()))
    bot = NS(get_guild=lambda gid: None, get_user=lambda uid: NS(display_name="Kian"), get_cog=lambda n: None)
    with mock.patch.object(deskmod.Desk, "__init__", lambda self, b: setattr(self, "bot", b)):
        d = deskmod.Desk(bot)
    (out / "duty.png").write_bytes(d.board_picture())
    v = d.board_view()
    assert text_len(v) < 4000 and (cards.BANNERS / "board_duty.png").exists()
    a, _ = dv.add("bug", "Cargo doors stay open after landing at Iloilo", priority=1)
    dv.add("idea", "Night lighting on the apron", priority=4)
    with mock.patch.object(ddmod.DevDesk, "__init__", lambda self, b: setattr(self, "bot", b)),             mock.patch.object(ddmod.DevDesk, "hq", lambda self: G):
        dd = ddmod.DevDesk(bot)
        v = dd.board_view()
    body = "".join(i.content for i in v.walk_children() if isinstance(i, discord.ui.TextDisplay))
    assert body.count(f"**{dv.code(a['id'])}**") == 1, body
    (out / "dev.png").write_bytes((cards.BANNERS / "board_dev.png").read_bytes())
    (out / "tower.png").write_bytes(hqart.tower_status(hqart.TowerState({1: 0, 2: 1, 3: 2}, 2, 4, 3, 11, 9, 2, 5)))
    for n in ("board_duty", "board_dev"):
        (cards.BANNERS / f"{n}.png").unlink()


def test_bug_form_and_sessions_board():
    from asbot.cogs import qa as qmod, qasessions as smod
    m = qmod.LogModal()
    assert len(m.children) == 5, "title, steps, device, how often, proof"
    labels = [c.text for c in m.children if isinstance(c, discord.ui.Label)]
    assert labels == ["Device", "How often does it happen?", "Screenshot or clip (optional)"]
    body = qmod.report_body("1. Land\n2. Open door ", "PC", "Every time")
    assert body.endswith("**Device:** PC · **How often:** Every time") and "1. Land\n2. Open door\n" in body
    row = {"title": "A320 doors", "start": 1_800_000_000, "state": "planned", "joined": "[1, 2]", "slots": 8,
           "channel_id": 5, "msg_id": 6}
    v = smod.guide_view([row])
    txt = "".join(i.content for i in v.walk_children() if isinstance(i, discord.ui.TextDisplay))
    assert "**A320 doors**" in txt and "2/8 joined" in txt and "<t:1800000000:R>" in txt


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
