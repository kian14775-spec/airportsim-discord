"""The staff handbook (config/handbook.yaml): short pages in easy words, links that work, numbers that match what the bot
really does, and everybody only sees their own books. Nothing connects to Discord: python tests/test_handbook.py"""
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["ASBOT_DATA"] = tempfile.mkdtemp(prefix="handbook-")

import yaml  # noqa: E402

from asbot import crew, exits, growth, handbook, hiring, missions, quiet, signoff, teamset, training  # noqa: E402
from asbot.cogs import hq as hqmod, hqguide, strikes  # noqa: E402

CH = handbook.chapters()
MAX_WORDS, MAX_STEPS, MAX_PARTS = 95, 5, 5
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF]")


def body(c: dict) -> str:
    return "\n".join([c["title"], c.get("what", "")] + [f"{h}\n{b}" for h, b in c.get("sections") or []])


def words(text: str) -> int:
    return len([w for w in re.sub(r"\{#\w+\}", "channel", text).split() if re.search(r"\w", w)])


def said(key: str, *bits: str) -> None:
    """The page really says these numbers."""
    text = body(handbook.chapter(key))
    for b in bits:
        assert b in text, f"page '{key}' doesn't say '{b}' (the bot does it that way)"


def test_every_page_is_short():
    for c in CH:
        if c.get("from") == "agreement":
            continue
        n = words(body(c))
        assert n <= MAX_WORDS, f"page '{c['key']}' has {n} words, {MAX_WORDS} is the most"
        assert c.get("what") and len(c["what"]) <= 70, c["key"]
        assert len(c["sections"]) <= MAX_PARTS, c["key"]
        for h, b in c["sections"]:
            steps = [x for x in b.split("\n") if re.match(r"\d+\. ", x)]
            assert len(steps) <= MAX_STEPS, f"{c['key']} / {h}: {len(steps)} steps"
            assert words(h) <= 8, f"{c['key']}: long heading '{h}'"


def test_the_style():
    for c in CH:
        t = body(c)
        assert " · " not in t and " | " not in t and "—" not in t and "–" not in t, f"dots or dashes on '{c['key']}'"
        assert not EMOJI.search(t), f"an emoji on '{c['key']}'"
        for no in ("supervisor", "operations manager", "junior", "qualified", "cooldown", "escalate", "sla ", "kpi"):
            assert no not in t.lower(), f"'{no}' on '{c['key']}'"


def test_links_and_books_exist():
    layout = yaml.safe_load((ROOT / "layout" / "hq.yaml").read_text(encoding="utf-8"))
    channels = {ch["key"] for cat in layout["categories"] for ch in cat.get("channels") or []}
    keys = [c["key"] for c in CH]
    assert len(keys) == len(set(keys)), "two pages with the same key"
    for c in CH:
        assert c["book"] in handbook.books(), c["key"]
        for k in re.findall(r"\{#(\w+)\}", body(c)):
            assert k in channels, f"page '{c['key']}' links to #{k}, that channel doesn't exist"
    for b in handbook.books():
        assert handbook.of_book(b), f"the book '{b}' has no page"
    for t in teamset.TEAMS:
        first = [c["key"] for c in CH if c.get("first") and c["book"] in ("everyone", t)]
        assert 3 <= len(first) <= 6, f"{t}: a new Trainee reads {len(first)} pages first: {first}"


def test_the_numbers_are_true():
    t, g, e = training.settings(), growth.settings(), exits.settings()
    said("two_names", f"first {t['solo']} tasks")
    said("support_ticket", f"first {missions.TRAINEE_CHECKS} answers")
    said("ranks", f"{t['days']} days", f"{g['days']} days", f"{g['tasks']} finished tasks", f"{g['clean_days']} days without a warning",
         f"{g['cases']} old cases")
    said("week", f"**{teamset.WEEK['active_days']} days**", f"**{teamset.WEEK['chats']} messages**",
         f"every {teamset.CHAT_GAP_S // 60} minutes", f"{quiet.ASK_AFTER} weeks in a row", f"{quiet.END_AFTER} of the last {quiet.OF_LAST}")
    away = next(c["key"] for c in CH if "I'm away" in body(c) and c["key"] != "week")
    said(away, f"Up to {crew.AUTO_LEAVE_DAYS} days in {crew.AUTO_LEAVE_WINDOW // 30} months", f"within {e['rejoin_days']} days")
    said("senior_sign", f"After {signoff.Kind('').up[1]} hours the Head", f"after {signoff.Kind('').up[2] // 24} days Kian and Dalz",
         f"1 in {round(1 / signoff.WRONG_SHARE)}", f"{signoff.PEN_DAYS // 7} weeks")
    hours = [f"{h} hour" if h < 24 else f"{h // 24} day" for h in strikes.STEPS.values() if h]
    said("support_report", "a warning, " + ", ".join(hours) + f", {strikes.MAX_HOURS // 24} days", f"From {strikes.TWO_NAMES // 24} day a Senior signs")
    said("head_hire", "Two people read each form" if hiring.READERS == 2 else f"{hiring.READERS} people", "Within 7 days")


def test_everybody_only_sees_their_own_books():
    crew.tables()
    for uid, (team, rank) in {1: ("qa", "trainee"), 2: ("support", "junior"), 3: ("media", "senior"), 4: ("qa", "head")}.items():
        crew.save(crew.Seat(uid, team, rank, 9, None, 60, 1.0))
    assert hqguide.books_of(1) == ["everyone", "qa"]
    assert hqguide.books_of(2) == ["everyone", "support"]
    assert hqguide.books_of(3) == ["everyone", "media", "senior"]
    assert hqguide.books_of(4) == ["everyone", "qa", "senior", "head"]
    assert hqguide.books_of(99) == ["everyone"], "no seat"
    boss = next(iter(hqmod.director()))
    assert hqguide.books_of(boss) == list(handbook.books()), "Kian and Dalz see all of it"
    for uid in (1, 2, 3, 4, boss):
        assert "livery" not in hqguide.books_of(uid) or uid == boss
        sizes(hqguide.contents_view(uid))
        for i in hqguide.pages_of(uid):
            sizes(hqguide.chapter_view(1, i, uid))


def sizes(view) -> None:
    """Discord's limits: 40 parts and 4000 letters on one card."""
    parts = list(view.walk_children())
    assert len(parts) <= 40, len(parts)
    assert sum(len(getattr(p, "content", "") or "") for p in parts) <= 4000


def test_search_finds_the_right_page():
    for q, want in {"refund": "support_money", "How do I test a fix?": "qa_fix", "patch notes": "media_news",
                    "I want to leave": "stuck", "can I take a break": "stuck", "How do I become a senior?": "ranks",
                    "how many messages a week": "week", "somebody is in danger": "safety", "what do I do now": "welcome",
                    "youtuber": "media_creator", "someone is mean to me": "support_ticket"}.items():
        hits = [k for k, _, _ in handbook.search(q, 3)]
        assert want in hits, (q, hits)
    assert handbook.search("zzzz qqqq") == []


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn) and (len(sys.argv) < 2 or name in sys.argv[1:]):
            fn()
            print("ok", name)
