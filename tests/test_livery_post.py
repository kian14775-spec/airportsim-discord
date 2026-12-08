"""Ticket 0054 (2026-12-07, and 0046 on 12-05): members couldn't pick a livery template. Discord turns every button
and menu in a LOCKED post off for anyone without Manage Threads, so bot card posts with buttons/menus stay
unlocked, replies there are removed with a short note, the menu resets after a pick, the pictures can go to DMs,
and a support answer about templates carries the menu. Nothing connects to Discord: python tests/test_livery_post.py"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ASBOT_DATA", tempfile.mkdtemp())   # keep the test database out of the real one

import discord  # noqa: E402
from discord.utils import MISSING  # noqa: E402

from asbot import cards, db, faq  # noqa: E402
from asbot.cogs import community, forums  # noqa: E402


def run(coro):
    return asyncio.run(coro)


# ---------------- which posts stay open ----------------
def test_has_controls():
    assert cards.has_controls(community.TemplatesCard())
    plain = cards.CardView(cards.container(cards.title("Just words")))
    assert not cards.has_controls(plain)
    link = cards.CardView(cards.container(cards.title("Link"), cards.row(discord.ui.Button(label="Go",
                                                                                           url="https://x.y"))))
    assert not cards.has_controls(link), "a link button works in a locked post"
    from asbot.cogs import tickets      # the HQ desk cards: buttons wrapped in DynamicItem
    desk = cards.CardView(cards.container(cards.title("How tickets work"),
                                          cards.row(tickets.QueueButton("next", "help_desk"),
                                                    tickets.QueueButton("mine", "help_desk"))))
    assert any(isinstance(i, discord.ui.DynamicItem) for i in desk.walk_children())
    assert cards.has_controls(desk), "desk card buttons are DynamicItems"
    from asbot.cogs.missions import MediaButton
    assert cards.has_controls(cards.CardView(cards.container(cards.title("Content"),
                                                             cards.row(MediaButton("submit")))))


def fake_thread(tid, locked, archived, owner):
    th = NS(id=tid, locked=locked, archived=archived, owner_id=owner, name="Livery templates")
    th.edit = mock.AsyncMock()
    starter = NS(flags=NS(components_v2=True), edit=mock.AsyncMock())
    th.fetch_message = mock.AsyncMock(return_value=starter)
    return th, starter


def fake_forum(thread, me=7):
    guild = NS(me=NS(id=me), get_thread=lambda _id: thread)
    return NS(guild=guild, create_thread=mock.AsyncMock())


def test_locked_card_with_menu_is_unlocked_and_unarchived():
    th, starter = fake_thread(9001, locked=True, archived=True, owner=7)
    db.kv_set("t_open", 9001)
    db.kv_set("card_art:t_open", cards.banners_hash(()))
    out = run(cards.forum_card("t_open", fake_forum(th), "Livery templates", community.TemplatesCard(),
                               note="custom note"))
    assert out is th
    th.edit.assert_any_await(archived=False, locked=False)
    starter.edit.assert_awaited()                       # the card itself is still redrawn
    assert cards.OPEN_POSTS[9001] == "custom note"


def test_card_without_controls_stays_locked():
    th, _ = fake_thread(9002, locked=True, archived=False, owner=7)
    db.kv_set("t_shut", 9002)
    db.kv_set("card_art:t_shut", cards.banners_hash(()))
    plain = cards.CardView(cards.container(cards.title("Just words")))
    run(cards.forum_card("t_shut", fake_forum(th), "Livery templates", plain))
    th.edit.assert_not_awaited()                        # already locked, not archived: nothing to change
    assert 9002 not in cards.OPEN_POSTS


def test_new_post_with_menu_is_pinned_not_locked():
    made = NS(thread=NS(id=9003, edit=mock.AsyncMock()))
    forum = NS(guild=NS(me=NS(id=7), get_thread=lambda _id: None), create_thread=mock.AsyncMock(return_value=made))
    db.kv_set("t_new", None)
    run(cards.forum_card("t_new", forum, "Livery templates", community.TemplatesCard()))
    made.thread.edit.assert_awaited_once_with(pinned=True, locked=False)
    assert cards.OPEN_POSTS[9003] == cards.OPEN_NOTE


# ---------------- replies in an open card post ----------------
def guard_cog():
    with mock.patch.object(forums.Forums, "__init__", lambda self, bot: None):
        cog = forums.Forums(None)
    cog._noted = {}
    return cog


def msg(thread_id, mod=False, bot=False, kind=discord.MessageType.default):
    author = mock.MagicMock(spec=discord.Member)
    author.id, author.bot, author.mention = 55, bot, "<@55>"
    ch = NS(id=thread_id, send=mock.AsyncMock(),
            permissions_for=lambda _m: NS(manage_threads=mod))
    return NS(channel=ch, author=author, type=kind, delete=mock.AsyncMock())


def test_reply_in_open_post_is_removed_with_one_note():
    cards.OPEN_POSTS[4242] = "only the menu here."
    cog = guard_cog()
    m1, m2 = msg(4242), msg(4242)
    run(cog.on_message(m1))
    run(cog.on_message(m2))
    m1.delete.assert_awaited_once()
    m2.delete.assert_awaited_once()
    m1.channel.send.assert_awaited_once()
    assert "only the menu here." in m1.channel.send.await_args.args[0]
    assert m1.channel.send.await_args.kwargs["delete_after"] == 20
    m2.channel.send.assert_not_awaited()                # one note a minute per person


def test_mods_bots_and_other_threads_are_left_alone():
    cards.OPEN_POSTS[4243] = "x"
    cog = guard_cog()
    for m in (msg(4243, mod=True), msg(4243, bot=True), msg(1, mod=False),
              msg(4243, kind=discord.MessageType.pins_add)):
        run(cog.on_message(m))
        m.delete.assert_not_awaited()


# ---------------- picking a template ----------------
def interaction(message_id=None, guild=True):
    i = NS(message=NS(id=message_id) if message_id else None, guild=NS(id=1) if guild else None,
           user=NS(send=mock.AsyncMock()))
    i.response = NS(edit_message=mock.AsyncMock(), send_message=mock.AsyncMock(), defer=mock.AsyncMock())
    i.followup = NS(send=mock.AsyncMock())
    i.edit_original_response = mock.AsyncMock()
    return i


def community_cog():
    with mock.patch.object(community.Community, "__init__", lambda self, bot: None):
        cog = community.Community(None)
    cog.bot = NS(get_guild=lambda _id: None, guild_id=1)
    return cog


def test_pick_on_the_post_resets_the_menu_and_answers_privately():
    db.kv_set("templates_thread", 777)
    i = interaction(message_id=777)
    run(community_cog().send_template(i, "Boeing 737-800"))
    i.response.edit_message.assert_awaited_once()
    assert isinstance(i.response.edit_message.await_args.kwargs["view"], community.TemplatesCard)
    kw = i.followup.send.await_args.kwargs
    assert kw["ephemeral"] and len(kw["files"]) == 2 and isinstance(kw["view"], community.KitToDMs)
    assert "Boeing 737-800" in i.followup.send.await_args.args[0]
    i.response.send_message.assert_not_awaited()


def test_pick_elsewhere_answers_without_touching_that_message():
    db.kv_set("templates_thread", 777)
    i = interaction(message_id=123)                     # e.g. the menu under a support answer in a server
    run(community_cog().send_template(i, "Towbar"))
    i.response.edit_message.assert_not_awaited()
    kw = i.response.send_message.await_args.kwargs
    assert kw["ephemeral"] and len(kw["files"]) == 2 and isinstance(kw["view"], community.KitToDMs)
    dm = interaction(message_id=124, guild=False)        # in DMs: no "Send to my DMs"
    run(community_cog().send_template(dm, "Towbar"))
    assert dm.response.send_message.await_args.kwargs["view"] is MISSING


def test_send_to_dms():
    async def go(fail):
        view = community.KitToDMs("ATR 72-600")
        i = interaction(message_id=5)
        if fail:
            i.user.send.side_effect = discord.Forbidden(NS(status=403, reason="x"), "closed")
        with mock.patch.object(community, "channel", return_value=None):
            await view.to_dms.callback(i)
        return view, i
    view, i = run(go(False))
    assert len(i.user.send.await_args.kwargs["files"]) == 2
    assert view.to_dms.disabled and view.to_dms.label == "Sent to your DMs"
    i.edit_original_response.assert_awaited_once()
    view, i = run(go(True))
    assert "can't DM you" in i.followup.send.await_args.args[0] and not view.to_dms.disabled


# ---------------- support answers carry the menu ----------------
def test_template_answer_gets_the_menu():
    found = faq.match("its not letting me select a livery template to save")
    assert found and community.wants_templates(found["answer"]), found
    assert "4 steps" not in found["answer"] and "5 steps" in found["answer"]
    assert not community.wants_templates("my plane won't spawn")
    menu = community.template_menu()
    assert [c.custom_id for c in menu.children] == ["asbot:livery:pick"]
    assert menu.timeout is None


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
            print("ok", name)
    print(f"{n} tests ok")
