"""Job `ideas_cleanup` (one-off, 2026-12-11): #ideas is for ideas only now, so the old bug reports there go.

Every post on the list below was read first: its bug is on the dev board (or was closed as not a bug, with the
reason on its QA card) and its pictures have a copy in Staff HQ. Kian said yes to this exact list on 2026-12-11
(plan `ideas-cleanup-1`). For each post:

1. a safety net: a file in it with no copy in Staff HQ (same name and the same picture size in pixels, under its QA
   bug or its dev item) is copied there first. A file that can't be copied = the post stays and the job says so;
2. the post is deleted;
3. the link to the post comes off its QA bug and its dev items (a dead link helps nobody) and those cards redraw;
4. the first message of its QA post (the bot wrote it, with "original post" as a link) says "that post is removed"
   instead, and "see the original post" becomes "no text in the report". Plan `ideas-cleanup-2` did this step for
   the 18 posts the first run had removed.
Then the forum loses the tag "Bug". Nobody is messaged. Safe to run twice: what is done is skipped.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from collections import Counter

import discord

from .. import db, devboard as dv, qa
from ..core import channel

log = logging.getLogger("asbot")
POSTS = (                       # posts in #ideas (the public main server): 16 tagged Bug, 2 bug reports tagged Suggestion
    1565992757812797630, 1572867198010130472, 1573008336834531490, 1573331507450351778, 1573565035190689924,
    1576977067629613197, 1577651090885845012, 1577757036257476678, 1578078447488598108, 1578141007738834984,
    1578226443010445412, 1578249714036637777, 1578257274110222436, 1578338945446445056, 1578350815825895444,
    1578361788112576664, 1578563757091721257, 1578787383187349654,
)
DROP_TAGS = ("Bug",)
KV = "ideas_cleanup1:"
COPY_BYTES, COPY_TOTAL = 8_000_000, 24_000_000      # what the bot can send again: one file / one message
PAUSE = 0.6
NO_TEXT_OLD = ("(no text, see the original post)", "(no text: the report was a picture)")
NO_TEXT = "(no text in the report)"
NONE = discord.AllowedMentions.none()


def reword(text: str, tid: int) -> str:
    """What the bot wrote about a bug, without the pointer to the post that is removed."""
    text = re.sub(rf" · \[original post\]\(\S*?/{tid}\)", " (that post is removed)", text or "")
    text = re.sub(rf"\n-# \[Open the original post\]\(\S*?/{tid}\)", "", text)
    for old in NO_TEXT_OLD:
        text = text.replace(old, NO_TEXT)
    return text


def same(a, h) -> bool:
    """Is `h` (a file in Staff HQ) a copy of `a`? The same name and the same picture size in pixels. Discord stores
    pictures in its own format later on, so the byte size only counts (within 5 %) when there are no pixels."""
    if a.filename != h.filename:
        return False
    px = [getattr(x, k, None) for x in (a, h) for k in ("width", "height")]
    if all(px):
        return px[:2] == px[2:]
    return abs(h.size - a.size) <= 0.05 * max(a.size, 1)


def homes(tid: int) -> tuple:
    """Where a post's bug lives in Staff HQ: (its QA bug or None, the dev items that link to the post, the posts in
    Staff HQ that can hold its pictures)."""
    b = qa.by_origin(tid)
    items = db.q("SELECT * FROM dev_items WHERE links LIKE ?", f"%/{tid}%")
    places = [b["thread_id"]] if b is not None and b["thread_id"] else []
    it = dv.get(b["dev_item"]) if b is not None and b["dev_item"] else None
    for _ in range(5):                                       # merged since: its pictures follow the bug
        if it is None or not it["merged_into"]:
            break
        it = dv.get(it["merged_into"])
    for r in ([it] if it is not None else []) + list(items):
        if r["thread_id"] and r["thread_id"] not in places:
            places.append(r["thread_id"])
    return b, items, places


async def _post(bot, cid: int):
    try:
        return bot.get_channel(cid) or await bot.fetch_channel(cid)
    except discord.HTTPException:
        return None


async def save_files(bot, th, places: list) -> tuple[int, str]:
    """Copy what Staff HQ does not have yet. -> (files copied, "" or why the post must stay)."""
    mine = []                                                # every file a person put in the post, replies too
    async for m in th.history(limit=100, oldest_first=True):
        if not getattr(m.author, "bot", False):
            mine += list(m.attachments)
    if not mine:
        return 0, ""
    have, first = [], None
    for cid in places:
        ch = await _post(bot, cid)
        if ch is None:
            continue
        first = first or ch
        async for m in ch.history(limit=150, oldest_first=True):
            have += list(m.attachments)
    missing = []
    for a in mine:                                           # one copy in Staff HQ stands for one file of the post
        hit = next((h for h in have if same(a, h)), None)
        if hit is None:
            missing.append(a)
        else:
            have.remove(hit)
    if not missing:
        return 0, ""
    if first is None:
        return 0, "its pictures have no place in Staff HQ"
    if any(a.size > COPY_BYTES for a in missing):
        return 0, "a file in it is too big to copy"
    batch, size = [], 0
    for a in missing + [None]:                               # 10 files and 24 MB fit in one message
        if batch and (a is None or len(batch) == 10 or size + a.size > COPY_TOTAL):
            await first.send("From the first report in #ideas (that post is removed).", allowed_mentions=NONE,
                             files=[await x.to_file() for x in batch])
            batch, size = [], 0
        if a is not None:
            batch.append(a)
            size += a.size
    return len(missing), ""


async def first_message(bot, b, tid: int) -> bool:
    """The first message of the QA post is the bot's own and named the old post: reword it. A closed post is opened
    for the edit and closed again. -> did it change."""
    th = await _post(bot, b["thread_id"])
    if th is None:
        raise LookupError("the QA post is not reachable")
    first = await th.fetch_message(th.id)
    new = reword(first.content, tid)
    if new == first.content:
        return False
    shut = bool(getattr(th, "archived", False))
    if shut:
        await th.edit(archived=False)
    try:
        await first.edit(content=new, allowed_mentions=NONE)     # only the words: its pictures stay
    finally:
        if shut:
            await th.edit(archived=True)
    return True


async def run(bot, plan: dict) -> list[str]:
    g = bot.get_guild(bot.guild_id)
    forum = channel(g, "feedback") if g else None
    if not isinstance(forum, discord.ForumChannel):
        return ["#ideas clean-up: the forum isn't reachable. Nothing changed."]
    dd, qc = bot.get_cog("DevDesk"), bot.get_cog("QA")
    n, notes = Counter(), []
    for tid in POSTS:
        if db.kv_get(KV + str(tid)):
            n["before"] += 1
            continue
        try:
            th = g.get_thread(tid) or await g.fetch_channel(tid)
        except discord.NotFound:
            th = None
        except discord.HTTPException as e:
            notes.append(f"<#{tid}> could not be read ({e.status}): left alone.")
            continue
        if th is not None and getattr(th, "parent_id", None) != forum.id:
            notes.append(f"{tid} is not a post in #ideas: left alone.")
            continue
        b, items, places = homes(tid)
        try:
            if th is not None:
                copied, stay = await save_files(bot, th, places)
                n["copied"] += copied
                if stay:
                    notes.append(f"**{th.name[:60]}** stays: {stay}.")
                    continue
            if th is not None:
                await th.delete(reason="#ideas is for ideas only: this bug report is on the dev board")
                n["deleted"] += 1
            else:
                n["gone"] += 1
        except Exception as e:  # noqa: BLE001 - one post never stops the rest; the next run tries it again
            log.exception("ideas cleanup: post %s", tid)
            notes.append(f"{tid}: not done ({type(e).__name__}). The next run tries again.")
            continue
        db.kv_set(KV + str(tid), 1)
        # the post is gone: its link comes off the cards. A card that can't be redrawn now is only named.
        if b is not None and (b["link"] or reword(b["body"], tid) != (b["body"] or "")):
            db.run("UPDATE qa_bugs SET link=NULL, body=? WHERE id=?", reword(b["body"], tid), b["id"])
            try:
                if qc is not None:
                    await qc.refresh(b["id"])
            except Exception as e:  # noqa: BLE001
                notes.append(f"{qa.code(b['id'])}: the card was not redrawn ({type(e).__name__}); it follows at its next change.")
        for r in items:
            links = [x for x in dv.jl(r["links"]) if f"/{tid}" not in str(x)]
            db.run("UPDATE dev_items SET links=? WHERE id=?", json.dumps(links), r["id"])
            try:
                if dd is not None and r["thread_id"]:
                    await dd.refresh_item(r["id"])
            except Exception as e:  # noqa: BLE001
                notes.append(f"{dv.code(r['id'])}: the card was not redrawn ({type(e).__name__}); it follows at its next change.")
        await asyncio.sleep(PAUSE)
    for tid in POSTS:                                        # the QA post's own first message still named the post
        if not db.kv_get(KV + str(tid)) or db.kv_get(KV + f"first:{tid}"):
            continue
        b = qa.by_origin(tid)
        if b is not None and b["thread_id"]:
            if reword(b["body"], tid) != (b["body"] or ""):
                db.run("UPDATE qa_bugs SET body=? WHERE id=?", reword(b["body"], tid), b["id"])
            try:
                n["reworded"] += await first_message(bot, b, tid)
            except Exception as e:  # noqa: BLE001 - the link stays for now, the rest goes on
                log.exception("ideas cleanup: first message of %s", qa.code(b["id"]))
                notes.append(f"{qa.code(b['id'])}: its first message still links to the old post "
                             f"({type(e).__name__}). The next run tries again.")
                continue
            await asyncio.sleep(PAUSE)
        db.kv_set(KV + f"first:{tid}", 1)
    keep = [t for t in forum.available_tags if t.name not in DROP_TAGS]
    tag = ""
    if len(keep) != len(forum.available_tags):
        try:
            await forum.edit(available_tags=keep, reason="#ideas is for ideas only")
            tag = " The tag **Bug** is gone from the forum."
        except discord.HTTPException as e:
            notes.append(f"The tag Bug could not be removed ({e.status}).")
    if not (n["deleted"] or n["gone"] or n["copied"] or n["reworded"] or notes or tag):
        return [f"#ideas clean-up: nothing left to do ({n['before']} posts were done before)."]
    out = []
    if n["deleted"] or n["gone"] or tag or not n["reworded"]:
        one = n["deleted"] == 1
        out.append(f"#ideas clean-up: **{n['deleted']}** old bug report{' is' if one else 's are'} removed from #ideas "
                   f"(the bugs are on the dev board).{tag}")
    if n["gone"]:
        out.append(f"{n['gone']} {'was' if n['gone'] == 1 else 'were'} gone already.")
    if n["copied"]:
        out.append(f"{n['copied']} file{' was' if n['copied'] == 1 else 's were'} copied to Staff HQ first.")
    if n["reworded"]:
        one = n["reworded"] == 1
        out.append(f"{'' if out else '#ideas clean-up: '}**{n['reworded']}** QA post{'' if one else 's'} in Staff HQ no "
                   f"longer link{'s' if one else ''} to a removed post.")
    if n["before"]:
        out.append(f"{n['before']} post{' was' if n['before'] == 1 else 's were'} done by an earlier run.")
    return out + [f"- {x}" for x in notes[:12]]
