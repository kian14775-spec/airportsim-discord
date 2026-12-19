"""Discord's newer message layout (Components V2): one tidy card per message with a banner
on top, headed sections, thin dividers and the buttons/menus inside the card.

    view = card_view(banner="support", accent=ui.BRAND, parts=[
        title("Support", "Pick a topic below."),
        divider(),
        section("Game help", "Stuck or confused in game"),
        row(SomeSelect()),
    ])
    await post_card("support", channel, view)

Banners are PNGs in assets/banners, sent as attachments with the message (attachment://).
"""
from __future__ import annotations


import asyncio
import hashlib

import discord
from discord.ui.select import BaseSelect

from . import db
from .core import log
from .paths import ROOT

BANNERS = ROOT / "assets" / "banners"
_card_locks: dict[str, asyncio.Lock] = {}   # one per card: on_ready + a loop rendering at once posted it twice
_soon_waiting: set[str] = set()
_soon_tasks: set[asyncio.Task] = set()      # keep a reference so a waiting redraw is never garbage-collected
SOON_S = 1.5
# Bot card posts that carry buttons or menus stay UNLOCKED: Discord turns every button and menu in a locked post
# off for anyone without Manage Threads (members, most staff). Tickets 0046 (12-05) + 0054 (12-07): "it's not
# letting me select a livery template". thread id -> what a person who writes there is told (cogs/forums.py
# removes their message). Filled by forum_card on every boot.
OPEN_POSTS: dict[int, str] = {}
OPEN_NOTE = "only the bot writes in this post. Use the buttons and menus in it."


def has_controls(view: discord.ui.BaseView) -> bool:
    """A button (not a link) or a menu anywhere in the card, also inside a DynamicItem (desk queue buttons)."""
    for item in view.walk_children():
        if isinstance(item, discord.ui.DynamicItem):
            item = item.item
        if isinstance(item, discord.ui.Button) and item.url is None:
            return True
        if isinstance(item, BaseSelect):
            return True
    return False


def soon(key: str, redraw, delay: float = SOON_S) -> None:
    """Redraw a live card (duty board, dev board, tower status) ~1.5 s after a change instead of on the next
    loop tick. Changes that land while one redraw is waiting join it (a burst = one edit); a change during the
    redraw itself queues one more. `redraw` is an async function with no arguments. Without a running event
    loop (tests, scripts) it does nothing and the card's own loop catches up."""
    if key in _soon_waiting:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    _soon_waiting.add(key)

    async def run():
        await asyncio.sleep(delay)
        _soon_waiting.discard(key)
        try:
            await redraw()
        except Exception as e:  # noqa: BLE001  (a redraw must never break the action that asked for it)
            log.warning("card %s redraw: %s", key, e)

    t = loop.create_task(run())
    _soon_tasks.add(t)
    t.add_done_callback(_soon_tasks.discard)


def art_file(name: str) -> str:
    """The file name of a banner or drawn picture. Live boards are short looping GIFs and carry ".gif" in their
    name ("board_ops.gif"); everything else is "<name>.png"."""
    return name if name.endswith(".gif") else f"{name}.png"


def banner_file(name: str) -> discord.File | None:
    p = BANNERS / art_file(name)
    return discord.File(p, filename=art_file(name)) if p.exists() else None


def banner(name: str) -> discord.ui.MediaGallery | None:
    if not (BANNERS / art_file(name)).exists():
        return None
    return discord.ui.MediaGallery(discord.MediaGalleryItem(f"attachment://{art_file(name)}"))


def art(name: str, data: bytes) -> str:
    """A picture the bot draws (boards, sign strips), saved next to the banners so post_card / forum_card can attach
    it by name. Written only when it changed, so an unchanged board never re-uploads. A GIF (a live board with moving
    parts) is saved as "<name>.gif": use the name this returns."""
    if data[:4] == b"GIF8" and not name.endswith(".gif"):
        name += ".gif"
    p = BANNERS / art_file(name)
    if not p.exists() or p.read_bytes() != data:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return name


def title(text: str, intro: str | None = None) -> discord.ui.TextDisplay:
    return discord.ui.TextDisplay(f"## {text}" + (f"\n{intro}" if intro else ""))


def text(body: str) -> discord.ui.TextDisplay:
    return discord.ui.TextDisplay(body)


def section(heading: str, body: str) -> discord.ui.TextDisplay:
    return discord.ui.TextDisplay(f"### {heading}\n{body}")


def small(body: str) -> discord.ui.TextDisplay:
    """Small grey text. Discord shrinks it line by line, so every line gets its own mark."""
    return discord.ui.TextDisplay("\n".join(x if x.startswith("-# ") else f"-# {x}" for x in body.split("\n") if x.strip()))


def pick(body: str, button: discord.ui.Item) -> discord.ui.Section:
    """One line of a list with its own button on the right: "**My week** / your days and messages" [Open]."""
    return discord.ui.Section(discord.ui.TextDisplay(body), accessory=button)


def note(head: str, body: str = "", *buttons: discord.ui.Item, small_line: str = "") -> "CardView":
    """A short message as a card: a headline, a line or two, at most one row of buttons."""
    return CardView(container(title(head, body or None), small(small_line) if small_line else None,
                              row(*buttons) if buttons else None))


def divider(big: bool = False) -> discord.ui.Separator:
    return discord.ui.Separator(spacing=discord.SeparatorSpacing.large if big else discord.SeparatorSpacing.small)


def row(*items: discord.ui.Item) -> discord.ui.ActionRow:
    return discord.ui.ActionRow(*items)


def container(*parts, accent: int | None = None, banner_name: str | None = None) -> discord.ui.Container:
    """A card. No coloured side stripe (Kian, 2026-11-16: banners + dividers only); `accent` is kept so
    callers don't change, but ignored. Status lives in the card's words (Game: Down, urgent counts)."""
    items = [banner(banner_name)] if banner_name and banner(banner_name) else []
    items += [p for p in parts if p is not None]
    return discord.ui.Container(*items)


class CardView(discord.ui.LayoutView):
    def __init__(self, *containers: discord.ui.Container, timeout: float | None = None):
        super().__init__(timeout=timeout)
        for c in containers:
            self.add_item(c)


def banners_hash(names) -> str:
    """Changes when any banner image changes, so cards re-upload new artwork by themselves."""
    h = hashlib.md5()
    for n in names:
        p = BANNERS / art_file(n)
        if p.exists():
            h.update(p.read_bytes())
    return h.hexdigest()


def files_for(*names: str) -> list[discord.File]:
    return [f for f in (banner_file(n) for n in names if n) if f]


# ---------------------------------------------------------------- one private card (My Desk and everything it opens)
def in_place(it: discord.Interaction) -> bool:
    """Was this pressed inside a private card or a DM? Then that card changes in place: one window, no pile of cards."""
    m = getattr(it, "message", None)
    if m is None or not m.flags.components_v2:
        return False
    return bool(m.flags.ephemeral or it.guild_id is None)


async def wait(it: discord.Interaction) -> None:
    """More than a moment of work ahead: tell Discord we are on it. Finish with show()."""
    if it.response.is_done():
        return
    if in_place(it):
        await it.response.defer()
    else:
        await it.response.defer(ephemeral=True, thinking=True)


async def show(it: discord.Interaction, view: discord.ui.LayoutView, files=()):
    """Answer a press with a card: the private card it came from changes, anything else gets a new private card."""
    files = list(files)
    if in_place(it):
        if it.response.is_done():
            return await it.edit_original_response(view=view, attachments=files)
        await it.response.edit_message(view=view, attachments=files)
        return None
    if it.response.is_done():
        return await it.followup.send(view=view, files=files, ephemeral=True, wait=True)
    await it.response.send_message(view=view, files=files, ephemeral=True)
    return None


async def post_card(name: str, channel, view: discord.ui.LayoutView, banners: tuple[str, ...] = ()):
    """Post once, then edit in place (keeps the banner attachments). Older plain-embed versions of the
    same panel are replaced, because a message can't switch to the new layout by editing."""
    if channel is None:
        log.warning("card %s: channel missing", name)
        return None
    async with _card_locks.setdefault(name, asyncio.Lock()):
        return await _post_card(name, channel, view, banners)


async def _post_card(name: str, channel, view: discord.ui.LayoutView, banners: tuple[str, ...]):
    row_ = db.panel(name)
    if row_ and row_["channel_id"] == channel.id:
        try:
            msg = await channel.fetch_message(row_["message_id"])
            if msg.flags.components_v2:
                key, now = f"card_art:{name}", banners_hash(banners)
                if banners and db.kv_get(key) != now:      # new banner artwork: swap the attachments
                    await msg.edit(view=view, attachments=files_for(*banners))
                    db.kv_set(key, now)
                else:
                    await msg.edit(view=view)
                return msg
            if msg.author.id == channel.guild.me.id:
                await msg.delete()            # the old embed version of this panel (the bot's own post)
        except discord.NotFound:
            pass
    msg = await channel.send(view=view, files=files_for(*banners), allowed_mentions=discord.AllowedMentions.none())
    db.set_panel(name, channel.id, msg.id)
    db.kv_set(f"card_art:{name}", banners_hash(banners))
    return msg


async def forum_card(key: str, forum: discord.ForumChannel, name: str, view: discord.ui.LayoutView,
                     banners: tuple[str, ...] = (), tags=None, pin: bool = True, lock: bool = True,
                     note: str | None = None):
    """Keep one bot-owned forum post (guide, templates, board) as a card. An older plain post with the
    same job is replaced, since a post can't switch to the new layout by editing.
    lock=True closes the post for replies, but only when the card has no buttons or menus: those stay open
    (see OPEN_POSTS) and `note` is what someone who writes there is told."""
    lock = lock and not has_controls(view)
    async with _card_locks.setdefault(f"forum:{key}", asyncio.Lock()):
        thread = await _forum_card(key, forum, name, view, banners, tags, pin, lock)
    if thread is not None and not lock:
        OPEN_POSTS[thread.id] = note or OPEN_NOTE
    return thread


async def _post_state(thread: discord.Thread, locked: bool) -> None:
    """Out of the archive (a message in an archived post can't be edited) and locked only when it should be."""
    changes = {}
    if getattr(thread, "archived", False):
        changes["archived"] = False
    if getattr(thread, "locked", False) != locked:
        changes["locked"] = locked
    if changes:
        try:
            await thread.edit(**changes)
        except discord.HTTPException as e:
            log.warning("forum card state %s: %s", thread.id, e)


async def pin_quietly(msg: discord.Message) -> None:
    """Pin without leaving Discord's "X pinned a message" line in the chat."""
    if msg is None or msg.pinned:
        return
    try:
        await msg.pin()
        async for m in msg.channel.history(limit=6):
            if m.type == discord.MessageType.pins_add and m.author.id == msg.channel.guild.me.id \
                    and m.reference and m.reference.message_id == msg.id:
                await m.delete()
                break
    except discord.HTTPException as e:
        log.warning("pin %s: %s", msg.id, e)


async def _forum_card(key: str, forum: discord.ForumChannel, name: str, view: discord.ui.LayoutView,
                      banners: tuple[str, ...], tags, pin: bool, lock: bool):
    tid = db.kv_get(key)
    thread = None
    if tid:
        thread = forum.guild.get_thread(tid)
        if thread is None:
            try:
                thread = await forum.guild.fetch_channel(tid)
            except discord.HTTPException:
                thread = None
    if thread is not None:
        await _post_state(thread, lock)
        if thread.name != name and thread.owner_id == forum.guild.me.id:
            try:
                await thread.edit(name=name)
            except discord.HTTPException:
                pass
        try:
            starter = await thread.fetch_message(thread.id)
            if starter.flags.components_v2:
                art, now = f"card_art:{key}", banners_hash(banners)
                if banners and db.kv_get(art) != now:
                    await starter.edit(view=view, attachments=files_for(*banners))
                    db.kv_set(art, now)
                else:
                    await starter.edit(view=view)
                return thread
            if thread.owner_id == forum.guild.me.id:
                await thread.delete()          # old plain version, the bot's own post
        except discord.HTTPException as e:
            log.warning("forum card %s: %s", key, e)
            return thread
    made = await forum.create_thread(name=name, view=view, files=files_for(*banners), applied_tags=tags or [])
    db.kv_set(key, made.thread.id)
    db.kv_set(f"card_art:{key}", banners_hash(banners))
    if pin or lock:
        try:
            await made.thread.edit(pinned=pin, locked=lock)
        except discord.HTTPException as e:
            log.warning("forum card pin %s: %s", key, e)
    return made.thread
