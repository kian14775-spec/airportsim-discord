"""Offline tests for events, creators, pulse, the welcome card and the livery kits, and: does every cog load, does every
button have one owner? Nothing connects to Discord: python tests/test_systems.py"""
import asyncio
import datetime as dt
import os
import re
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ASBOT_DATA", tempfile.mkdtemp())   # keep the test database out of the real one

import discord  # noqa: E402
from discord.ext import commands  # noqa: E402

from asbot import db  # noqa: E402
from asbot.cogs import creators, events, pulse  # noqa: E402

# ---------------- the ledger ----------------


# ---------------- events ----------------
def test_event_times():
    now = dt.datetime(2026, 11, 16, 15, 0, tzinfo=dt.timezone.utc)
    p = lambda s: events.parse_when(s, now)
    assert p("in 2h") == now + dt.timedelta(hours=2)
    assert p("in 1h 30m") == p("in 90m") == now + dt.timedelta(minutes=90)
    assert p("18:00") == now.replace(hour=18)
    assert p("14:00") == now.replace(hour=14) + dt.timedelta(days=1)        # already past today
    assert p("tomorrow 18:00") == now.replace(hour=18) + dt.timedelta(days=1)
    assert p("2026-11-20 18:00 UTC") == dt.datetime(2026, 11, 20, 18, tzinfo=dt.timezone.utc)
    for bad in ("in", "25:00", "2026-02-30 10:00", "noon", ""):
        assert p(bad) is None, bad


# ---------------- creators ----------------
FEED = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/"
      xmlns="http://www.w3.org/2005/Atom">
 <title>Plane Guy</title>
 <entry><yt:videoId>abc123</yt:videoId><title>NEW A350 in Airport Simulator!</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=abc123"/>
  <published>2026-11-15T10:00:00+00:00</published>
  <media:group><media:description>update video</media:description></media:group></entry>
 <entry><yt:videoId>def456</yt:videoId><title>My cat</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=def456"/>
  <media:group><media:description>not a game video</media:description></media:group></entry>
</feed>"""


def test_feed_and_keywords():
    name, vids = creators.parse_feed(FEED)
    assert name == "Plane Guy" and [v["id"] for v in vids] == ["abc123", "def456"]
    assert creators.about_game(vids[0]) and not creators.about_game(vids[1])
    assert creators.about_game({"title": "trip", "about": "played airport sim today"})


def test_resolve_without_network():
    cid = "UC" + "a" * 22
    assert asyncio.run(creators.resolve(f"https://www.youtube.com/channel/{cid}")) == cid
    assert asyncio.run(creators.resolve(cid)) == cid
    assert asyncio.run(creators.resolve("https://evil.example.com/@x")) is None     # only youtube.com is fetched


def test_every_platform_link():
    P = creators.platform_of
    assert P("https://www.tiktok.com/@kian/video/123") == "tiktok" and P("https://vm.tiktok.com/ZM1/") == "tiktok"
    assert P("https://twitch.tv/kian") == "twitch" and P("https://youtu.be/abcdefghijk") == "youtube"
    assert P("https://x.com/a/status/1") == "x" and P("https://twitter.com/a") == "x"
    assert P("https://www.instagram.com/reel/x") == "instagram" and P("https://kick.com/kian") == "kick"
    assert P("https://nottiktok.com/x") is None and P("javascript:alert(1)") is None and P("tiktok.com/x") is None
    # one spelling per post, so the same link can't be shared twice
    yt = "https://www.youtube.com/watch?v=abcdefghijk"
    assert creators.clean_url("https://youtu.be/abcdefghijk?si=track") == yt
    assert creators.clean_url("https://m.youtube.com/shorts/abcdefghijk") == yt
    assert creators.clean_url("https://www.tiktok.com/@kian/video/123?is_from_webapp=1") == \
        "https://tiktok.com/@kian/video/123"
    assert creators.as_profile("tiktok", "@kian") == "https://www.tiktok.com/@kian"
    assert creators.as_profile("twitch", "https://www.twitch.tv/kian") == "https://www.twitch.tv/kian"
    assert creators.as_profile("twitch", "https://tiktok.com/@kian") is None
    assert creators.as_profile("tiktok", "bad name!") is None


def test_creator_lines_list_platforms():
    db.run("DELETE FROM creator_links")
    for p in ("tiktok", "youtube"):
        db.run("INSERT INTO creator_links VALUES(?, ?, ?)", 5, p, "https://x")
    assert "<@5>" in creators.creator_lines()[0] and "YouTube, TikTok" in creators.creator_lines()[0]
    db.run("DELETE FROM creator_links")


def test_cards_have_no_side_stripe_and_rules_are_whole():
    from asbot import cards, ui
    from asbot.core import cfg
    assert cards.container(cards.text("x"), accent=ui.BAD, banner_name="rules").accent_colour is None
    rules = cfg()["welcome"]["rules"]
    assert any("#support" in r for r in rules), rules          # a bare ' #' in yaml is a comment: it ate this once
    from asbot.cogs import verify
    view = verify.WelcomeCard()
    assert len(view.children) == 3                               # welcome -> rules -> verify (+ menus), 12-05
    assert verify.CARD_BANNERS == ("welcome", "rules", "verify")
    assert all((cards.BANNERS / f"{b}.png").exists() for b in verify.CARD_BANNERS)
    ids = [getattr(i, "custom_id", None) for i in view.walk_children()]
    assert "asbot:verify:start" in ids and "asbot:welcome:help" in ids


# ---------------- pulse ----------------
def test_boost_line():
    assert pulse.boost_line(0).startswith("2 more boosts unlock level 1")
    assert pulse.boost_line(6).startswith("1 more boost unlocks level 2")
    assert "top level" in pulse.boost_line(14)


def test_every_cog_loads_and_every_button_has_one_owner():
    """All cogs on a bot that never logs in: persistent views need custom ids, commands must not clash. And a button that
    opens something on My Desk (`go_<name>`) belongs to exactly one cog: two owners = it opens the wrong thing."""
    import importlib
    spec = importlib.util.spec_from_file_location("botmain", ROOT / "bot.py")
    botmain = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(botmain)

    async def run():
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.default())
        bot.guild_id = 1
        for cog in botmain.COGS:
            await bot.load_extension(cog)
        assert {"Desk", "Signing", "Missions", "Pulse", "Events", "Creators"} <= set(bot.cogs)
        names = [(c.type if isinstance(c, discord.app_commands.ContextMenu) else 1, c.name) for c in bot.tree.get_commands()]
        assert len(names) == len(set(names)) and len(names) <= 100     # Warn is there twice: on a person, on a message
        owners = {}
        for name, cog in bot.cogs.items():
            for m in dir(type(cog)):
                if m.startswith(("go_", "signed_", "back_")):
                    owners.setdefault(m, []).append(name)
        assert not {m: o for m, o in owners.items() if len(o) > 1}, "two cogs answer the same button"
        code = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "asbot").rglob("*.py"))
        asked = set(re.findall(r'\bgo\("([a-z]+)"', code)) | set(re.findall(r'GoButton\("([a-z]+)"', code))
        lost = [a for a in sorted(asked) if f"go_{a}" not in owners]
        assert not lost, f"buttons without an owner: {lost}"
        for cog in list(bot.cogs):
            await bot.remove_cog(cog)
    asyncio.run(run())


def test_card_posts_once_when_rendered_twice_at_once():
    """2026-11-16 live bug: on_ready and the first poll both rendered the creators card -> 2 cards, 2 pins."""
    from asbot import cards
    db.run("DELETE FROM panels WHERE name='race_card'")
    sent = []

    class Chan:
        id = 77

        async def send(self, **kw):
            await asyncio.sleep(0.05)          # the gap where the second render slipped in
            sent.append(kw)
            return NS(id=900 + len(sent), pinned=False, flags=NS(components_v2=True))

        async def fetch_message(self, mid):
            return NS(id=mid, flags=NS(components_v2=True), edit=mock.AsyncMock())

    async def run():
        ch = Chan()
        await asyncio.gather(*(cards.post_card("race_card", ch, discord.ui.LayoutView()) for _ in range(3)))
    asyncio.run(run())
    assert len(sent) == 1, f"posted {len(sent)} cards"


def test_livery_kits_ready():
    """2026-12-04: the official kits ship in assets/liveries; every kit = 2048 template + example, the post's card
    fits Discord, the zip stays under the 10 MB a bot may send here, the picker holds them all."""
    from PIL import Image
    from asbot.cogs import community
    ks = [k for k in community.kits() if k.kind != "Extra"]
    assert len(ks) == len(community.KITS) == 10, [k.name for k in ks]
    for k in ks:
        assert len(k.files) == 2 and "_template" in k.files[0].name and "_example" in k.files[1].name, k
        for p in k.files:
            assert Image.open(p).size == (2048, 2048), p
            assert p.stat().st_size < 9_000_000, p
    assert len(community.kits_zip()) < 9_500_000
    assert len(community.LiveryPick().options) == len(community.kits()) <= 25
    card = community.TemplatesCard()
    texts = [i.content for i in card.walk_children() if isinstance(i, discord.ui.TextDisplay)]
    assert sum(len(t) for t in texts) < 4000 and "Image ID" in "".join(texts)
    assert sum(1 for _ in card.walk_children()) <= 40
    assert (ROOT / "assets" / "banners" / "livery_guide.png").exists()
    pics = [i for i in card.walk_children() if isinstance(i, discord.ui.MediaGallery)]
    assert len(pics) == 1, "only the banner on the post (a 2nd picture shows twice in the forum preview)"
    ids = {getattr(i, "custom_id", None) for i in card.walk_children()}
    assert {"asbot:livery:pick", "asbot:livery:guide", "asbot:livery:all"} <= ids


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
