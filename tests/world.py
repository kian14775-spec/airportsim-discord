"""A pretend Discord for the tests: both servers, people, messages, buttons, forms and DMs, all in memory.

The real bot runs in it (bot.py with every cog). Only the line to Discord is cut: every request lands in `Discord.api`
here, gets checked against Discord's own limits, and the matching event comes back. So a test can do what a person
does, and look at what they see:

    w = await World().start()
    kian = w.person(KIAN)
    await kian.say("staff_chat", "hello")
    await kian.command("desk")
    await kian.press("Start")
    print(kian.card)              # the words on the private card in front of them

Nothing connects to Discord. `w.problems` lists everything Discord would have refused and every error the bot logged."""
from __future__ import annotations

import asyncio
import copy
import datetime as dt
import json
import logging
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ASBOT_DATA", tempfile.mkdtemp())
os.environ.setdefault("GUILD_ID", "1347984080842788914")
os.environ.setdefault("DISCORD_TOKEN", "offline")
for _k in ("ROBLOX_OPENCLOUD_KEY", "BLOXLINK_KEY", "YOUTUBE_API_KEY"):
    os.environ.pop(_k, None)

import aiohttp  # noqa: E402
import discord  # noqa: E402
from discord.ext import tasks  # noqa: E402
from discord.webhook import async_ as webhook_async  # noqa: E402

MAIN = int(os.environ["GUILD_ID"])
HQ = 1515668090619428917
BOT = 1400000000000000001
KIAN, DALZ, STAR = 1324764902451314698, 1085493941853503539, 1009220413466882160
EPOCH_MS = 1420070400000
REAL_SLEEP = asyncio.sleep
ADMIN = 8
VIEW, SEND = 1 << 10, 1 << 11
# a private message keeps these two flags: only you see it, and it is a card
EPHEMERAL, CARD = 64, 1 << 15


class Refused(Exception):
    """Discord says no."""

    def __init__(self, status: int, text: str, code: int = 50035):
        super().__init__(text)
        self.status, self.text, self.code = status, text, code


class _Answer:
    """Just enough of an aiohttp response for discord.py's own errors."""

    def __init__(self, status: int):
        self.status, self.reason, self.headers = status, {403: "Forbidden", 404: "Not Found"}.get(status, "Bad Request"), {}


def iso(t: float) -> str:
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()


# ---------------------------------------------------------------- Discord's limits
def _walk(parts: list):
    for p in parts or []:
        yield p
        for key in ("components",):
            yield from _walk(p.get(key) or [])
        for key in ("accessory", "component"):
            if p.get(key):
                yield from _walk([p[key]])


def words_of(parts: list) -> list[str]:
    """Every text on a card, in reading order."""
    return [p["content"] for p in _walk(parts) if p["type"] == 10]


def check_card(parts: list, where: str = "card") -> list[str]:
    """What Discord would refuse about these components."""
    out, ids, total, chars = [], set(), 0, 0
    for p in _walk(parts):
        total += 1
        t = p["type"]
        cid = p.get("custom_id")
        if cid is not None:
            if cid in ids:
                out.append(f"{where}: two buttons with the same id {cid}")
            ids.add(cid)
            if len(cid) > 100:
                out.append(f"{where}: custom_id of {len(cid)} characters: {cid}")
        if t == 10:
            chars += len(p["content"])
            if not p["content"].strip():
                out.append(f"{where}: an empty text")
        elif t == 1:
            kids = p["components"]
            if not kids:
                out.append(f"{where}: an empty row")
            menus = [k for k in kids if k["type"] in (3, 5, 6, 7, 8)]
            if len(kids) > 5 or (menus and len(kids) > 1):
                out.append(f"{where}: a row with {len(kids)} things in it")
        elif t == 2:
            label = p.get("label") or ""
            if len(label) > 80:
                out.append(f"{where}: button label too long: {label}")
            if not label and not p.get("emoji"):
                out.append(f"{where}: a button with nothing on it")
            if p.get("style") == 5 and not str(p.get("url") or "").startswith(("http", "discord:")):
                out.append(f"{where}: link button without a link: {label} {p.get('url')}")
        elif t in (3, 5, 6, 7, 8):
            if len(p.get("placeholder") or "") > 150:
                out.append(f"{where}: menu hint too long")
            if t == 3:
                opts = p.get("options") or []
                if not 1 <= len(opts) <= 25:
                    out.append(f"{where}: a menu with {len(opts)} choices")
                vals = [o["value"] for o in opts]
                if len(set(vals)) != len(vals):
                    out.append(f"{where}: a menu with the same value twice: {vals}")
                for o in opts:
                    if not 1 <= len(o["label"]) <= 100 or len(o.get("description") or "") > 100 or len(o["value"]) > 100:
                        out.append(f"{where}: menu choice too long: {o}")
                if sum(1 for o in opts if o.get("default")) > (p.get("max_values") or 1):
                    out.append(f"{where}: too many choices picked already")
                if (p.get("max_values") or 1) > len(opts):
                    out.append(f"{where}: more picks than choices")
        elif t == 9:
            if not 1 <= len(p["components"]) <= 3 or not p.get("accessory"):
                out.append(f"{where}: a line without its button, or with too much text")
        elif t == 12 and not 1 <= len(p["items"]) <= 10:
            out.append(f"{where}: {len(p['items'])} pictures")
    if total > 40:
        out.append(f"{where}: {total} parts, 40 is the most")
    if chars > 4000:
        out.append(f"{where}: {chars} characters, 4000 is the most")
    return out


def check_form(form: dict) -> list[str]:
    out = []
    name = form["title"]
    if not 1 <= len(name) <= 45:
        out.append(f"form title too long: {name}")
    if not 1 <= len(form["components"]) <= 5:
        out.append(f"form {name}: {len(form['components'])} fields")
    ids = [p["custom_id"] for p in _walk(form["components"]) if p.get("custom_id")]
    if len(set(ids)) != len(ids):
        out.append(f"form {name}: two fields with the same id")
    for p in form["components"]:
        if p["type"] == 18:
            if not 1 <= len(p["label"]) <= 45:
                out.append(f"form {name}: label too long: {p['label']}")
            if len(p.get("description") or "") > 100:
                out.append(f"form {name}: hint too long: {p['description']}")
        inner = p.get("component") or (p.get("components") or [p])[0]
        if inner["type"] == 4:
            if inner.get("label") is not None and not 1 <= len(inner["label"]) <= 45:
                out.append(f"form {name}: label too long: {inner['label']}")
            if len(inner.get("placeholder") or "") > 100:
                out.append(f"form {name}: placeholder too long: {inner['placeholder']}")
            if len(inner.get("value") or "") > (inner.get("max_length") or 4000):
                out.append(f"form {name}: the text in it is longer than allowed")
        elif inner["type"] == 3:
            out += check_card([{"type": 1, "components": [inner]}], f"form {name}")
        elif inner["type"] in (21, 22):
            opts = inner.get("options") or []
            if not (2 if inner["type"] == 21 else 1) <= len(opts) <= 10:
                out.append(f"form {name}: {len(opts)} choices")
            for o in opts:
                if len(o["label"]) > 100 or len(o.get("description") or "") > 100:
                    out.append(f"form {name}: choice too long: {o}")
            if inner["type"] == 21 and sum(1 for o in opts if o.get("default")) > 1:
                out.append(f"form {name}: two choices picked already")
    return out


def check_message(p: dict) -> list[str]:
    out, parts = [], p.get("components") or []
    is_card = bool((p.get("flags") or 0) & CARD)
    if is_card:
        if p.get("content") or p.get("embeds"):
            out.append("a card can't have other text next to it")
        out += check_card(parts)
    else:
        if len(p.get("content") or "") > 2000:
            out.append(f"message of {len(p['content'])} characters")
        if len(parts) > 5:
            out.append("more than 5 rows of buttons")
        out += check_card(parts, "buttons")
        if len(p.get("embeds") or []) > 10:
            out.append("more than 10 embeds")
        size = 0
        for e in p.get("embeds") or []:
            fields = e.get("fields") or []
            if len(e.get("title") or "") > 256 or len(e.get("description") or "") > 4096 or len(fields) > 25 \
                    or len((e.get("footer") or {}).get("text") or "") > 2048 or len((e.get("author") or {}).get("name") or "") > 256:
                out.append(f"embed too long: {e.get('title')}")
            for f in fields:
                if not 1 <= len(f["name"]) <= 256 or not 1 <= len(f["value"]) <= 1024:
                    out.append(f"embed field too long or empty: {f['name']}")
            size += len(e.get("title") or "") + len(e.get("description") or "") + sum(len(f["name"]) + len(f["value"]) for f in fields)
        if size > 6000:
            out.append("embeds of more than 6000 characters")
    return out


# ---------------------------------------------------------------- the pretend Discord
class Discord:
    """What Discord remembers, and how it answers."""

    def __init__(self, world: "World"):
        self.w = world
        self.n = 0
        self.users: dict[int, dict] = {}
        self.guilds: dict[int, dict] = {}         # id -> {raw, roles, channels, members, bans, threads}
        self.channels: dict[int, dict] = {}       # every channel, thread and DM by id
        self.messages: dict[int, dict] = {}       # channel id -> {message id: message}
        self.files: dict[str, bytes] = {}
        self.dms: dict[int, int] = {}             # person -> their DM channel
        self.closed_dms: set[int] = set()
        self.tokens: dict[str, dict] = {}         # interaction token -> what it is about
        self.commands: dict[int | None, list] = {}
        self.calls: list[str] = []
        self.invites: list[dict] = []
        self.events: dict[int, dict] = {}

    # ---- ids and time
    def id(self) -> int:
        self.n += 1
        return ((int(self.w.now * 1000) - EPOCH_MS) << 22) | (self.n & 0x3FFFFF)

    def fire(self, name: str, data: dict) -> None:
        """The event that comes in right after a change."""
        fn = getattr(self.w.bot._connection, "parse_" + name)
        asyncio.get_running_loop().call_soon(lambda: fn(copy.deepcopy(data)))

    # ---- making things
    def add_user(self, uid: int, name: str, bot: bool = False) -> dict:
        self.users[uid] = {"id": str(uid), "username": re.sub(r"[^a-z0-9_.]", "", name.lower()) or f"user{uid}",
                           "discriminator": "0", "global_name": name, "avatar": None, "bot": bot, "public_flags": 0}
        return self.users[uid]

    def add_guild(self, gid: int, name: str, owner: int) -> dict:
        g = {"id": str(gid), "name": name, "icon": None, "owner_id": str(owner), "features": ["COMMUNITY", "NEWS"],
             "emojis": [], "stickers": [], "soundboard_sounds": [], "voice_states": [], "presences": [], "stage_instances": [],
             "guild_scheduled_events": [], "premium_tier": 0, "premium_subscription_count": 0, "preferred_locale": "en-US",
             "verification_level": 2, "default_message_notifications": 1, "explicit_content_filter": 2, "afk_timeout": 300,
             "afk_channel_id": None, "mfa_level": 0, "nsfw_level": 0, "system_channel_id": None, "system_channel_flags": 0,
             "rules_channel_id": None, "public_updates_channel_id": None, "vanity_url_code": None, "description": None,
             "banner": None, "splash": None, "discovery_splash": None, "large": False, "max_members": 500000}
        self.guilds[gid] = {"raw": g, "roles": {}, "channels": {}, "members": {}, "bans": {}, "threads": {}}
        self.guilds[gid]["roles"][gid] = self._role(gid, gid, "@everyone", 1071698529857, 0)
        return g

    @staticmethod
    def _role(_gid: int, rid: int, name: str, perms: int = 0, pos: int = 1, **kw) -> dict:
        return {"id": str(rid), "name": name, "color": 0, "colors": {"primary_color": 0, "secondary_color": None, "tertiary_color": None},
                "hoist": False, "icon": None, "unicode_emoji": None, "position": pos, "permissions": str(perms),
                "managed": False, "mentionable": False, "flags": 0, **kw}

    def full_guild(self, gid: int) -> dict:
        g = self.guilds[gid]
        return {**g["raw"], "roles": list(g["roles"].values()), "channels": list(g["channels"].values()),
                "threads": list(g["threads"].values()), "members": list(g["members"].values()), "member_count": len(g["members"])}

    def add_member(self, gid: int, uid: int, roles=(), joined: float | None = None, nick: str | None = None) -> dict:
        m = {"user": self.users[uid], "roles": [str(r) for r in roles], "joined_at": iso(joined or self.w.now), "nick": nick,
             "deaf": False, "mute": False, "flags": 0, "premium_since": None, "pending": False, "avatar": None,
             "communication_disabled_until": None}
        self.guilds[gid]["members"][uid] = m
        return m

    def top(self, gid: int, uid: int) -> int:
        g = self.guilds[gid]
        m = g["members"].get(uid)
        return max([g["roles"][int(r)]["position"] for r in (m or {}).get("roles", []) if int(r) in g["roles"]] + [0])

    def may_touch(self, gid: int, uid: int, what: str) -> None:
        """The bot can't rename, kick or ban the owner, or somebody whose role is above its own."""
        if int(self.guilds[gid]["raw"]["owner_id"]) == uid or self.top(gid, uid) >= self.top(gid, BOT):
            raise Refused(403, f"Missing Permissions ({what} {self.users[uid]['username']})", 50013)

    # ---- messages
    def _ids(self, parts: list) -> list:
        """Discord numbers every component and turns attachment:// into real links."""
        n = 0
        for p in _walk(parts):
            n += 1
            p.setdefault("id", n)
            if not p["id"]:
                p["id"] = n
        return parts

    def _media(self, parts: list, files: dict[str, str]) -> None:
        for p in _walk(parts):
            for it in (p.get("items") or []) if p["type"] == 12 else [p] if p["type"] in (11, 13) else []:
                media = it.get("media") or it.get("file")
                url = media["url"]
                if url.startswith("attachment://"):
                    name = url[13:]
                    if name not in files:
                        raise Refused(400, f"The picture {name} is on the card but not attached to it")
                    media["url"] = files[name]
                media.setdefault("proxy_url", media["url"])
                media.update(width=600, height=200, content_type="image/png")

    def attach(self, files: list[tuple[str, bytes]]) -> list[dict]:
        out = []
        for name, data in files:
            fid = self.id()
            url = f"https://cdn.discordapp.com/attachments/1/{fid}/{name}"
            self.files[url] = data
            out.append({"id": str(fid), "filename": name, "size": len(data), "url": url, "proxy_url": url,
                        "content_type": "image/gif" if name.endswith(".gif") else "image/png" if name.endswith(".png")
                        else "text/plain", "width": 600 if name.endswith((".gif", ".png")) else None,
                        "height": 200 if name.endswith((".gif", ".png")) else None})
        return out

    def new_message(self, cid: int, author: int, body: dict, files=(), **more) -> dict:
        bad = check_message(body)
        self.w.problems += [f"{x}  (in {self.where(cid)})" for x in bad]
        mid = self.id()
        atts = self.attach(list(files))
        parts = self._ids(copy.deepcopy(body.get("components") or []))
        self._media(parts, {a["filename"]: a["url"] for a in atts})
        ch = self.channels[cid]
        text = body.get("content") or ""
        gid = int(ch["guild_id"]) if ch.get("guild_id") else None
        msg = {"id": str(mid), "channel_id": str(cid), "author": self.users[author], "content": text,
               "timestamp": iso(self.w.now), "edited_timestamp": None, "tts": False, "mention_everyone": False,
               "mentions": [self.users[int(u)] for u in dict.fromkeys(re.findall(r"<@!?(\d+)>", text)) if int(u) in self.users],
               "mention_roles": re.findall(r"<@&(\d+)>", text), "attachments": atts, "embeds": body.get("embeds") or [],
               "reactions": [], "pinned": False, "type": more.pop("type", 0), "flags": body.get("flags") or 0, "components": parts, **more}
        ref = body.get("message_reference")
        if ref:
            msg["message_reference"] = {"message_id": ref.get("message_id"), "channel_id": ref.get("channel_id") or str(cid),
                                        "guild_id": str(gid) if gid else None}
            old = self.messages.get(int(msg["message_reference"]["channel_id"]), {}).get(int(ref["message_id"])) if ref.get("message_id") else None
            msg["referenced_message"] = old
            msg["type"] = 19
        if gid:
            msg["guild_id"] = str(gid)
        self.messages.setdefault(cid, {})[mid] = msg
        ch["last_message_id"] = str(mid)
        if "message_count" in ch:
            ch["message_count"] += 1
            ch["total_message_sent"] = ch["message_count"]
        self.w.seen.append((cid, mid))
        return msg

    def told(self, msg: dict) -> dict:
        """A message the way the gateway sends it."""
        data = copy.deepcopy(msg)
        if msg.get("guild_id"):
            m = self.guilds[int(msg["guild_id"])]["members"].get(int(msg["author"]["id"]))
            if m:
                data["member"] = {k: v for k, v in m.items() if k != "user"}
        return data

    def edit_message(self, msg: dict, body: dict, files=()) -> dict:
        atts = {a["id"]: a for a in msg["attachments"]}
        if "attachments" in body:
            keep = [atts[str(a["id"])] for a in body["attachments"] or [] if str(a["id"]) in atts]
            msg["attachments"] = keep + self.attach(list(files))
        elif files:
            msg["attachments"] = msg["attachments"] + self.attach(list(files))
        if body.get("flags"):
            msg["flags"] |= body["flags"]
        for k in ("content", "embeds"):
            if k in body:
                msg[k] = body[k] or ("" if k == "content" else [])
        if "components" in body:
            parts = self._ids(copy.deepcopy(body["components"] or []))
            self._media(parts, {a["filename"]: a["url"] for a in msg["attachments"]})
            msg["components"] = parts
        bad = check_message(msg)
        self.w.problems += [f"{x}  (edit in {self.where(int(msg['channel_id']))})" for x in bad]
        msg["edited_timestamp"] = iso(self.w.now)
        return msg

    def where(self, cid: int) -> str:
        ch = self.channels.get(cid) or {}
        return "#" + ch["name"] if ch.get("name") else f"a DM with {self.w.name_of(self.dm_person(cid))}"

    def dm_person(self, cid: int) -> int | None:
        return next((u for u, c in self.dms.items() if c == cid), None)

    def dm(self, uid: int) -> dict:
        if uid not in self.dms:
            cid = self.id()
            self.dms[uid] = cid
            self.channels[cid] = {"id": str(cid), "type": 1, "last_message_id": None, "recipients": [self.users[uid]], "flags": 0}
        return self.channels[self.dms[uid]]

    # ---- the door every request of the bot goes through
    async def api(self, method: str, path: str, body: dict | None, files: list, reason: str | None, params: dict | None):
        self.calls.append(f"{method} {path}")
        out = self._api(method, path, body if body is not None else {}, files, params or {})
        await REAL_SLEEP(0)                 # the event of a change arrives around the same time as the answer
        await REAL_SLEEP(0)
        return copy.deepcopy(out)

    def _api(self, method: str, path: str, body: dict, files: list, params: dict):
        for verb, pattern, fn in ROUTES:
            m = pattern.fullmatch(path)
            if verb == method and m:
                return fn(self, *[int(x) if x.isdigit() else x for x in m.groups()], body=body, files=files, params=params)
        raise AssertionError(f"the pretend Discord doesn't know {method} {path}")


ROUTES: list = []


def route(method: str, path: str):
    pattern = re.compile(re.sub(r"\{\w+\}", r"([^/]+)", path))

    def add(fn):
        ROUTES.append((method, pattern, fn))
        return fn
    return add


# ---- channels
def _channel(d: Discord, cid: int) -> dict:
    if cid not in d.channels:
        raise Refused(404, "Unknown Channel", 10003)
    return d.channels[cid]


def _message(d: Discord, cid: int, mid: int) -> dict:
    _channel(d, cid)
    if mid not in d.messages.get(cid, {}):
        raise Refused(404, "Unknown Message", 10008)
    return d.messages[cid][mid]


def _tags(body: dict, old: list | None = None, d: Discord | None = None) -> list:
    return [{"id": str(t.get("id") or d.id()), "name": t["name"], "moderated": bool(t.get("moderated")),
             "emoji_id": t.get("emoji_id"), "emoji_name": t.get("emoji_name")} for t in body.get("available_tags") or []]


@route("POST", "/guilds/{g}/channels")
def _(d, gid, body, **_k):
    cid = d.id()
    if not 1 <= len(body["name"]) <= 100:
        raise Refused(400, f"channel name too long: {body['name']}")
    if len(body.get("topic") or "") > (4096 if body.get("type") == 15 else 1024):
        raise Refused(400, f"topic too long in {body['name']}")
    g = d.guilds[gid]
    ch = {"id": str(cid), "guild_id": str(gid), "name": body["name"], "type": body.get("type", 0),
          "position": len(g["channels"]), "parent_id": str(body["parent_id"]) if body.get("parent_id") else None,
          "permission_overwrites": [{**o, "id": str(o["id"]), "allow": str(o["allow"]), "deny": str(o["deny"])}
                                    for o in body.get("permission_overwrites") or []],
          "nsfw": False, "topic": body.get("topic"), "rate_limit_per_user": body.get("rate_limit_per_user") or 0,
          "last_message_id": None, "flags": body.get("flags") or 0, "bitrate": 64000, "user_limit": body.get("user_limit") or 0,
          "available_tags": _tags(body, d=d), "default_forum_layout": body.get("default_forum_layout") or 0,
          "default_reaction_emoji": None, "default_sort_order": None, "rtc_region": None, "video_quality_mode": 1}
    g["channels"][cid] = d.channels[cid] = ch
    d.messages.setdefault(cid, {})
    d.fire("channel_create", ch)
    return ch


@route("PATCH", "/guilds/{g}/channels")
def _(d, gid, body, **_k):
    for x in body:
        ch = d.channels[int(x["id"])]
        if "position" in x:
            ch["position"] = x["position"]
        if "parent_id" in x:
            ch["parent_id"] = str(x["parent_id"]) if x["parent_id"] else None
        d.fire("channel_update", ch)


@route("GET", "/guilds/{g}/channels")
def _(d, gid, **_k):
    return list(d.guilds[gid]["channels"].values())


@route("GET", "/channels/{c}")
def _(d, cid, **_k):
    return _channel(d, cid)


@route("PATCH", "/channels/{c}")
def _(d, cid, body, **_k):
    ch = _channel(d, cid)
    if "thread_metadata" in ch:
        meta = ch["thread_metadata"]
        if len(body.get("name") or "") > 100:
            raise Refused(400, f"post title too long: {body['name']}")
        if meta["archived"] and not (set(body) <= {"archived", "locked", "auto_archive_duration"} or body.get("archived") is False):
            raise Refused(400, f"the post {ch['name']} is archived", 50083)
        for k in ("archived", "locked", "invitable", "auto_archive_duration"):
            if k in body:
                meta[k] = body[k]
        if "applied_tags" in body:
            if len(body["applied_tags"]) > 5:
                raise Refused(400, "more than 5 tags")
            ch["applied_tags"] = [str(x) for x in body["applied_tags"]]
        for k in ("name", "rate_limit_per_user", "flags"):
            if k in body:
                ch[k] = body[k]
        d.fire("thread_update", ch)
        return ch
    for k, v in body.items():
        if k == "permission_overwrites":
            ch[k] = [{**o, "id": str(o["id"]), "allow": str(o["allow"]), "deny": str(o["deny"])} for o in v]
        elif k == "available_tags":
            if len(v) > 20:
                raise Refused(400, "more than 20 tags")
            ch[k] = _tags(body, d=d)
        elif k == "parent_id":
            ch[k] = str(v) if v else None
        elif k == "topic" and len(v or "") > (4096 if ch["type"] == 15 else 1024):
            raise Refused(400, f"topic too long in {ch['name']}")
        elif k not in ("lock_permissions",):
            ch[k] = v
    d.fire("channel_update", ch)
    return ch


@route("DELETE", "/channels/{c}")
def _(d, cid, **_k):
    ch = _channel(d, cid)
    del d.channels[cid]
    g = d.guilds.get(int(ch.get("guild_id") or 0))
    if "thread_metadata" in ch:
        g["threads"].pop(cid, None)
        d.fire("thread_delete", {"id": ch["id"], "guild_id": ch["guild_id"], "parent_id": ch["parent_id"], "type": ch["type"]})
    elif g:
        g["channels"].pop(cid, None)
        d.fire("channel_delete", ch)
    return ch


@route("PUT", "/channels/{c}/permissions/{t}")
def _(d, cid, tid, body, **_k):
    ch = _channel(d, cid)
    if "permission_overwrites" not in ch:
        raise Refused(400, "a thread has no rights of its own")
    ow = [o for o in ch["permission_overwrites"] if o["id"] != str(tid)]
    ch["permission_overwrites"] = ow + [{"id": str(tid), "type": int(body["type"]), "allow": str(body["allow"]), "deny": str(body["deny"])}]
    d.fire("channel_update", ch)


@route("DELETE", "/channels/{c}/permissions/{t}")
def _(d, cid, tid, **_k):
    ch = _channel(d, cid)
    ch["permission_overwrites"] = [o for o in ch["permission_overwrites"] if o["id"] != str(tid)]
    d.fire("channel_update", ch)


# ---- messages
def _may_write(d: Discord, ch: dict) -> None:
    who = d.dm_person(int(ch["id"]))
    if who is not None and (who in d.closed_dms or not any(who in g["members"] for g in d.guilds.values())):
        raise Refused(403, "Cannot send messages to this user", 50007)
    if ch.get("type") in (4, 15):
        raise Refused(400, f"nobody can write in {ch['name']} itself", 50008)
    if ch.get("thread_metadata", {}).get("archived"):
        if ch["thread_metadata"]["locked"]:
            pass                                  # the bot may manage threads, so writing wakes the post up
        ch["thread_metadata"]["archived"] = False
        d.fire("thread_update", ch)


@route("POST", "/channels/{c}/messages")
def _(d, cid, body, files, **_k):
    ch = _channel(d, cid)
    _may_write(d, ch)
    if not (body.get("content") or body.get("embeds") or body.get("components") or files or body.get("sticker_ids")):
        raise Refused(400, "Cannot send an empty message", 50006)
    msg = d.new_message(cid, BOT, body, files)
    d.fire("message_create", d.told(msg))
    return msg


@route("GET", "/channels/{c}/messages")
def _(d, cid, params, **_k):
    _channel(d, cid)
    rows = sorted(d.messages.get(cid, {}).values(), key=lambda m: int(m["id"]), reverse=True)
    if params.get("before"):
        rows = [m for m in rows if int(m["id"]) < int(params["before"])]
    if params.get("after"):
        rows = sorted((m for m in rows if int(m["id"]) > int(params["after"])), key=lambda m: int(m["id"]))[:int(params.get("limit", 50))]
        return list(reversed(rows))
    return rows[:int(params.get("limit", 50))]


@route("GET", "/channels/{c}/messages/{m}")
def _(d, cid, mid, **_k):
    return _message(d, cid, mid)


@route("PATCH", "/channels/{c}/messages/{m}")
def _(d, cid, mid, body, files, **_k):
    msg = _message(d, cid, mid)
    if int(msg["author"]["id"]) != BOT:
        raise Refused(403, "Cannot edit a message authored by another user", 50005)
    if d.channels[cid].get("thread_metadata", {}).get("archived"):
        raise Refused(400, f"the post {d.channels[cid]['name']} is archived", 50083)
    d.edit_message(msg, body, files)
    d.fire("message_update", d.told(msg))
    return msg


@route("DELETE", "/channels/{c}/messages/{m}")
def _(d, cid, mid, **_k):
    _message(d, cid, mid)
    if d.dm_person(cid) is not None and int(d.messages[cid][mid]["author"]["id"]) != BOT:
        raise Refused(403, "Cannot execute action on a DM channel", 50003)
    del d.messages[cid][mid]
    ch = d.channels[cid]
    d.fire("message_delete", {"id": str(mid), "channel_id": str(cid), **({"guild_id": ch["guild_id"]} if ch.get("guild_id") else {})})


@route("POST", "/channels/{c}/messages/bulk-delete")
def _(d, cid, body, **_k):
    for mid in body["messages"]:
        d.messages[cid].pop(int(mid), None)
    d.fire("message_delete_bulk", {"ids": [str(x) for x in body["messages"]], "channel_id": str(cid), "guild_id": d.channels[cid]["guild_id"]})


@route("POST", "/channels/{c}/messages/{m}/crosspost")
def _(d, cid, mid, **_k):
    return _message(d, cid, mid)


def _pin(d, cid, mid, on):
    msg = _message(d, cid, mid)
    msg["pinned"] = on


@route("PUT", "/channels/{c}/pins/{m}")
def _(d, cid, mid, **_k):
    _pin(d, cid, mid, True)


@route("PUT", "/channels/{c}/messages/pins/{m}")
def _(d, cid, mid, **_k):
    _pin(d, cid, mid, True)


@route("DELETE", "/channels/{c}/pins/{m}")
def _(d, cid, mid, **_k):
    _pin(d, cid, mid, False)


@route("DELETE", "/channels/{c}/messages/pins/{m}")
def _(d, cid, mid, **_k):
    _pin(d, cid, mid, False)


@route("GET", "/channels/{c}/pins")
def _(d, cid, **_k):
    return [m for m in d.messages.get(cid, {}).values() if m["pinned"]]


@route("GET", "/channels/{c}/messages/pins")
def _(d, cid, **_k):
    return {"items": [{"pinned_at": m["timestamp"], "message": m} for m in d.messages.get(cid, {}).values() if m["pinned"]], "has_more": False}


@route("PUT", "/channels/{c}/messages/{m}/reactions/{e}/@me")
def _(d, cid, mid, emoji, **_k):
    _message(d, cid, mid)


@route("DELETE", "/channels/{c}/messages/{m}/reactions/{e}/{who}")
def _(d, cid, mid, emoji, who, **_k):
    _message(d, cid, mid)


@route("DELETE", "/channels/{c}/messages/{m}/reactions")
def _(d, cid, mid, **_k):
    _message(d, cid, mid)


@route("POST", "/channels/{c}/typing")
def _(d, cid, **_k):
    _channel(d, cid)


# ---- threads and forum posts
def _thread(d: Discord, parent: dict, tid: int, name: str, kind: int, owner: int, tags=()) -> dict:
    if not 1 <= len(name) <= 100:
        raise Refused(400, f"post title too long: {name}")
    th = {"id": str(tid), "guild_id": parent["guild_id"], "parent_id": parent["id"], "owner_id": str(owner), "name": name, "type": kind,
          "last_message_id": None, "message_count": 0, "total_message_sent": 0, "member_count": 1, "rate_limit_per_user": 0, "flags": 0,
          "applied_tags": [str(t) for t in tags],
          "thread_metadata": {"archived": False, "auto_archive_duration": 10080, "archive_timestamp": iso(d.w.now), "locked": False,
                              "invitable": False, "create_timestamp": iso(d.w.now)}, "_in": {owner}}
    g = d.guilds[int(parent["guild_id"])]
    g["threads"][tid] = d.channels[tid] = th
    d.messages[tid] = {}
    return th


def clean(th: dict) -> dict:
    return {k: v for k, v in th.items() if k != "_in"}


@route("POST", "/channels/{c}/threads")
def _(d, cid, body, files, **_k):
    parent = _channel(d, cid)
    tid = d.id()
    if parent["type"] == 15:
        tags = [int(t) for t in body.get("applied_tags") or []]
        if len(tags) > 5 or not set(tags) <= {int(t["id"]) for t in parent["available_tags"]}:
            raise Refused(400, f"wrong tags on {body['name']}")
        if parent.get("flags", 0) & 16 and not tags:
            raise Refused(400, f"a post in {parent['name']} needs a tag", 40067)
        th = _thread(d, parent, tid, body["name"], 11, BOT, tags)
        # the first message of a post has the post's own number
        real, d.id = d.id, lambda: tid
        try:
            msg_files = files
            bad = check_message(body["message"])
            d.w.problems += [f"{x}  (in the post {body['name']})" for x in bad]
        finally:
            d.id = real
        msg = d.new_message(tid, BOT, body["message"], msg_files)
        d.messages[tid] = {tid: msg}
        msg["id"] = str(tid)
        d.w.seen[-1] = (tid, tid)
        d.fire("thread_create", {**clean(th), "newly_created": True})
        d.fire("message_create", d.told(msg))
        return {**clean(th), "message": msg}
    th = _thread(d, parent, tid, body["name"], body.get("type", 11), BOT)
    th["thread_metadata"]["invitable"] = body.get("invitable", False)
    d.fire("thread_create", {**clean(th), "newly_created": True})
    return clean(th)


@route("POST", "/channels/{c}/messages/{m}/threads")
def _(d, cid, mid, body, **_k):
    parent = _channel(d, cid)
    _message(d, cid, mid)
    th = _thread(d, parent, mid, body["name"], 11, BOT)
    d.fire("thread_create", {**clean(th), "newly_created": True})
    return clean(th)


@route("PUT", "/channels/{c}/thread-members/{u}")
def _(d, cid, uid, **_k):
    th = _channel(d, cid)
    uid = BOT if uid == "@me" else uid
    if uid not in d.guilds[int(th["guild_id"])]["members"]:
        raise Refused(404, "Unknown Member", 10007)
    if uid not in th["_in"]:
        th["_in"].add(uid)
        th["member_count"] += 1


@route("DELETE", "/channels/{c}/thread-members/{u}")
def _(d, cid, uid, **_k):
    th = _channel(d, cid)
    th["_in"].discard(BOT if uid == "@me" else uid)


@route("GET", "/channels/{c}/thread-members")
def _(d, cid, **_k):
    return [{"id": str(cid), "user_id": str(u), "join_timestamp": iso(d.w.now), "flags": 0} for u in _channel(d, cid)["_in"]]


@route("GET", "/guilds/{g}/threads/active")
def _(d, gid, **_k):
    return {"threads": [clean(t) for t in d.guilds[gid]["threads"].values() if not t["thread_metadata"]["archived"]], "members": []}


def _old(d, cid, kinds):
    return {"threads": [clean(t) for t in d.channels.values() if t.get("parent_id") == str(cid) and t.get("thread_metadata", {}).get("archived")
                        and t["type"] in kinds], "members": [], "has_more": False}


@route("GET", "/channels/{c}/threads/archived/public")
def _(d, cid, **_k):
    return _old(d, cid, (10, 11))


@route("GET", "/channels/{c}/threads/archived/private")
def _(d, cid, **_k):
    return _old(d, cid, (12,))


@route("GET", "/channels/{c}/users/@me/threads/archived/private")
def _(d, cid, **_k):
    return _old(d, cid, (12,))


# ---- people
@route("POST", "/users/@me/channels")
def _(d, body, **_k):
    uid = int(body["recipient_id"])
    if uid not in d.users:
        raise Refused(404, "Unknown User", 10013)
    return d.dm(uid)


@route("GET", "/users/{u}")
def _(d, uid, **_k):
    if uid not in d.users:
        raise Refused(404, "Unknown User", 10013)
    return d.users[uid]


@route("GET", "/guilds/{g}/members/{u}")
def _(d, gid, uid, **_k):
    if uid not in d.guilds[gid]["members"]:
        raise Refused(404, "Unknown Member", 10007)
    return d.guilds[gid]["members"][uid]


@route("GET", "/guilds/{g}/members")
def _(d, gid, **_k):
    return list(d.guilds[gid]["members"].values())


def _member(d: Discord, gid: int, uid: int) -> dict:
    if uid not in d.guilds[gid]["members"]:
        raise Refused(404, "Unknown Member", 10007)
    return d.guilds[gid]["members"][uid]


def _changed(d: Discord, gid: int, uid: int) -> None:
    d.fire("guild_member_update", {**d.guilds[gid]["members"][uid], "guild_id": str(gid)})


def _can_give(d: Discord, gid: int, rid: int) -> None:
    r = d.guilds[gid]["roles"].get(int(rid))
    if r is None:
        raise Refused(404, "Unknown Role", 10011)
    if r["managed"] or r["position"] >= d.top(gid, BOT):
        raise Refused(403, f"Missing Permissions (role {r['name']})", 50013)


@route("PUT", "/guilds/{g}/members/{u}/roles/{r}")
def _(d, gid, uid, rid, **_k):
    m = _member(d, gid, uid)
    _can_give(d, gid, rid)
    if str(rid) not in m["roles"]:
        m["roles"] = m["roles"] + [str(rid)]
        _changed(d, gid, uid)


@route("DELETE", "/guilds/{g}/members/{u}/roles/{r}")
def _(d, gid, uid, rid, **_k):
    m = _member(d, gid, uid)
    _can_give(d, gid, rid)
    if str(rid) in m["roles"]:
        m["roles"] = [r for r in m["roles"] if r != str(rid)]
        _changed(d, gid, uid)


@route("PUT", "/guilds/{g}/incident-actions")
def _(d, gid, body, **_k):
    d.guilds[gid]["incidents_data"] = body
    return body


@route("PATCH", "/guilds/{g}/members/@me")
def _(d, gid, body, **_k):
    m = _member(d, gid, BOT)
    m.update(body)
    _changed(d, gid, BOT)
    return m


@route("PATCH", "/guilds/{g}/members/{u}")
def _(d, gid, uid, body, **_k):
    m = _member(d, gid, uid)
    if "nick" in body or "communication_disabled_until" in body:
        d.may_touch(gid, uid, "nickname or time-out for")
    if len(body.get("nick") or "") > 32:
        raise Refused(400, f"nickname too long: {body['nick']}")
    if "roles" in body:
        for rid in set(body["roles"]) ^ {int(r) for r in m["roles"]}:
            _can_give(d, gid, int(rid))
        m["roles"] = [str(r) for r in body["roles"]]
    for k in ("nick", "communication_disabled_until"):
        if k in body:
            m[k] = body[k]
    _changed(d, gid, uid)
    return m


@route("DELETE", "/guilds/{g}/members/{u}")
def _(d, gid, uid, **_k):
    _member(d, gid, uid)
    d.may_touch(gid, uid, "kick")
    del d.guilds[gid]["members"][uid]
    d.fire("guild_member_remove", {"guild_id": str(gid), "user": d.users[uid]})


@route("PUT", "/guilds/{g}/bans/{u}")
def _(d, gid, uid, **_k):
    if uid in d.guilds[gid]["members"]:
        d.may_touch(gid, uid, "ban")
        del d.guilds[gid]["members"][uid]
        d.fire("guild_member_remove", {"guild_id": str(gid), "user": d.users[uid]})
    d.guilds[gid]["bans"][uid] = {"reason": None, "user": d.users.get(uid) or d.add_user(uid, f"user {uid}")}
    d.fire("guild_ban_add", {"guild_id": str(gid), "user": d.users[uid]})


@route("DELETE", "/guilds/{g}/bans/{u}")
def _(d, gid, uid, **_k):
    if uid not in d.guilds[gid]["bans"]:
        raise Refused(404, "Unknown Ban", 10026)
    del d.guilds[gid]["bans"][uid]
    d.fire("guild_ban_remove", {"guild_id": str(gid), "user": d.users[uid]})


@route("GET", "/guilds/{g}/bans/{u}")
def _(d, gid, uid, **_k):
    if uid not in d.guilds[gid]["bans"]:
        raise Refused(404, "Unknown Ban", 10026)
    return d.guilds[gid]["bans"][uid]


@route("GET", "/guilds/{g}/bans")
def _(d, gid, **_k):
    return list(d.guilds[gid]["bans"].values())


# ---- roles
@route("POST", "/guilds/{g}/roles")
def _(d, gid, body, **_k):
    rid = d.id()
    kw = {k: body[k] for k in ("hoist", "mentionable", "color") if k in body}
    r = d._role(gid, rid, body.get("name") or "new role", int(body.get("permissions") or 0), 1, **kw)
    r["colors"] = {"primary_color": r["color"], "secondary_color": None, "tertiary_color": None} if "colors" not in body else body["colors"]
    d.guilds[gid]["roles"][rid] = r
    d.fire("guild_role_create", {"guild_id": str(gid), "role": r})
    return r


@route("PATCH", "/guilds/{g}/roles/{r}")
def _(d, gid, rid, body, **_k):
    _can_give(d, gid, rid) if rid != gid else None
    r = d.guilds[gid]["roles"][rid]
    for k, v in body.items():
        r[k] = str(v) if k == "permissions" else v
    if "colors" in body:
        r["color"] = body["colors"]["primary_color"] or 0
    d.fire("guild_role_update", {"guild_id": str(gid), "role": r})
    return r


@route("PATCH", "/guilds/{g}/roles")
def _(d, gid, body, **_k):
    for x in body:
        d.guilds[gid]["roles"][int(x["id"])]["position"] = x["position"]
    return list(d.guilds[gid]["roles"].values())


@route("DELETE", "/guilds/{g}/roles/{r}")
def _(d, gid, rid, **_k):
    d.guilds[gid]["roles"].pop(rid)
    d.fire("guild_role_delete", {"guild_id": str(gid), "role_id": str(rid)})


# ---- invites, events, logs, commands
@route("POST", "/channels/{c}/invites")
def _(d, cid, body, **_k):
    code = f"inv{len(d.invites) + 1}"
    ch = _channel(d, cid)
    inv = {"code": code, "channel": {"id": ch["id"], "name": ch["name"], "type": ch["type"]}, "guild": d.guilds[int(ch["guild_id"])]["raw"],
           "inviter": d.users[BOT], "max_uses": body.get("max_uses", 0), "max_age": body.get("max_age", 0), "uses": 0, "temporary": False,
           "created_at": iso(d.w.now), "type": 0, "expires_at": None}
    d.invites.append(inv)
    return inv


@route("GET", "/guilds/{g}/invites")
def _(d, gid, **_k):
    return [i for i in d.invites if i["guild"]["id"] == str(gid)]


@route("POST", "/guilds/{g}/scheduled-events")
def _(d, gid, body, **_k):
    if not 1 <= len(body["name"]) <= 100 or len(body.get("description") or "") > 1000:
        raise Refused(400, "event name or text too long")
    eid = d.id()
    ev = {"id": str(eid), "guild_id": str(gid), "channel_id": str(body["channel_id"]) if body.get("channel_id") else None,
          "creator_id": str(BOT), "name": body["name"], "description": body.get("description"), "image": None,
          "scheduled_start_time": body["scheduled_start_time"], "scheduled_end_time": body.get("scheduled_end_time"),
          "privacy_level": 2, "status": 1, "entity_type": body["entity_type"], "entity_id": None,
          "entity_metadata": body.get("entity_metadata"), "user_count": 0}
    d.events[eid] = ev
    d.fire("guild_scheduled_event_create", ev)
    return ev


@route("GET", "/guilds/{g}/scheduled-events/{e}")
def _(d, gid, eid, **_k):
    if eid not in d.events:
        raise Refused(404, "Unknown Guild Scheduled Event", 10070)
    return d.events[eid]


@route("GET", "/guilds/{g}/scheduled-events")
def _(d, gid, **_k):
    return [e for e in d.events.values() if e["guild_id"] == str(gid)]


@route("PATCH", "/guilds/{g}/scheduled-events/{e}")
def _(d, gid, eid, body, **_k):
    d.events[eid].update(body)
    d.fire("guild_scheduled_event_update", d.events[eid])
    return d.events[eid]


@route("DELETE", "/guilds/{g}/scheduled-events/{e}")
def _(d, gid, eid, **_k):
    d.fire("guild_scheduled_event_delete", d.events.pop(eid))


@route("GET", "/guilds/{g}/scheduled-events/{e}/users")
def _(d, gid, eid, **_k):
    return []


@route("GET", "/guilds/{g}/audit-logs")
def _(d, gid, **_k):
    return {"audit_log_entries": [], "users": [], "integrations": [], "webhooks": [], "guild_scheduled_events": [], "threads": [],
            "application_commands": [], "auto_moderation_rules": []}


@route("GET", "/guilds/{g}/auto-moderation/rules")
def _(d, gid, **_k):
    return []


@route("GET", "/guilds/{g}/webhooks")
def _(d, gid, **_k):
    return []


@route("GET", "/guilds/{g}")
def _(d, gid, **_k):
    return d.full_guild(gid)


@route("GET", "/applications/{a}/emojis")
def _(d, app, **_k):
    return {"items": []}


@route("POST", "/applications/{a}/emojis")
def _(d, app, body, **_k):
    return {"id": str(d.id()), "name": body["name"], "animated": False, "available": True, "managed": False, "require_colons": True,
            "roles": [], "user": d.users[BOT]}


@route("PUT", "/applications/{a}/guilds/{g}/commands")
def _(d, app, gid, body, **_k):
    d.commands[gid] = [{"description": "", **c, "id": str(d.id()), "application_id": str(app), "guild_id": str(gid), "version": "1",
                        "default_member_permissions": c.get("default_member_permissions")} for c in body]
    return d.commands[gid]


# ---- answers to a press, a command or a form
@route("POST", "/interactions/{i}/{t}/callback")
def _(d, iid, token, body, files, **_k):
    t = d.tokens[token]
    if t["answered"]:
        raise Refused(400, "Interaction has already been acknowledged.", 40060)
    if d.w.now - t["at"] > 3:
        raise Refused(404, "Unknown interaction", 10062)
    t["answered"] = True
    first = d.calls[t["calls"]:-1]                          # what the bot asked Discord for before it answered
    if len(first) > 3:
        d.w.problems.append(f"too slow: {len(first)} things before the first answer to {t['name']} (Discord waits 3 seconds): {first[:4]}")
    kind, data = body["type"], body.get("data") or {}
    out = {"interaction": {"id": str(iid), "type": t["type"], "response_message_loading": False, "response_message_ephemeral": False}}
    if kind == 4:                                           # a new message
        msg = d.answer(t, data, files)
        t["original"] = msg
        out["interaction"].update(response_message_id=msg["id"], response_message_ephemeral=bool(msg["flags"] & EPHEMERAL))
        out["resource"] = {"type": 4, "message": msg}
    elif kind == 5:                                         # thinking
        t["thinking"] = bool((data.get("flags") or 0) & EPHEMERAL)
        t["waits"] = True
        out["interaction"].update(response_message_loading=True)
    elif kind == 6:                                         # "wait", the card stays as it is
        if not t["message"]:
            raise Refused(400, "only a press on a message can wait like this")
        t["original"] = t["message"]
    elif kind == 7:                                         # the card changes in place
        if not t["message"]:
            raise Refused(400, "there is no message to change")
        d.change(t["message"], data, files)
        t["original"] = t["message"]
        out["resource"] = {"type": 7, "message": t["message"]}
    elif kind == 8:
        t["choices"] = data.get("choices") or []
    elif kind == 9:                                         # a form
        if t["type"] == 5:
            raise Refused(400, "a form can't open another form")
        d.w.problems += check_form(data)
        d.w.forms[t["user"]] = {"form": data, "message": t["message"], "channel": t["channel"], "guild": t["guild"]}
    else:
        raise AssertionError(f"unknown answer {kind}")
    return out


@route("POST", "/webhooks/{a}/{t}")
def _(d, app, token, body, files, **_k):
    t = d.tokens[token]
    if not t["answered"]:
        raise Refused(404, "Unknown Webhook", 10015)
    if t.get("waits"):                                      # the first one fills the "thinking" message
        t["waits"] = False
        if t["thinking"]:
            body = {**body, "flags": (body.get("flags") or 0) | EPHEMERAL}
        t["original"] = d.answer(t, body, files)
        return t["original"]
    return d.answer(t, body, files)


@route("PATCH", "/webhooks/{a}/{t}/messages/@original")
def _(d, app, token, body, files, **_k):
    t = d.tokens[token]
    if t.get("waits"):
        t["waits"] = False
        t["original"] = d.answer(t, {**body, "flags": (body.get("flags") or 0) | (EPHEMERAL if t["thinking"] else 0)}, files)
        return t["original"]
    if not t.get("original"):
        raise Refused(404, "Unknown Message", 10008)
    d.change(t["original"], body, files)
    return t["original"]


@route("GET", "/webhooks/{a}/{t}/messages/@original")
def _(d, app, token, **_k):
    t = d.tokens[token]
    if not t.get("original"):
        raise Refused(404, "Unknown Message", 10008)
    return t["original"]


@route("DELETE", "/webhooks/{a}/{t}/messages/@original")
def _(d, app, token, **_k):
    t = d.tokens[token]
    if t.get("original"):
        d.gone(t["original"])


@route("PATCH", "/webhooks/{a}/{t}/messages/{m}")
def _(d, app, token, mid, body, files, **_k):
    msg = d.find(mid)
    d.change(msg, body, files)
    return msg


@route("DELETE", "/webhooks/{a}/{t}/messages/{m}")
def _(d, app, token, mid, **_k):
    d.gone(d.find(mid))


def _answer(self: Discord, t: dict, body: dict, files) -> dict:
    """A new message as the answer to a press: private, or for everybody in that channel."""
    cid = t["channel"]
    _channel(self, cid)                                     # the post is gone: the answer has nowhere to land
    if (body.get("flags") or 0) & EPHEMERAL:
        msg = self.new_message(cid, BOT, body, files)
        del self.messages[cid][int(msg["id"])]              # nobody else sees it, it isn't in the channel
        self.w.seen.pop()
        msg["_for"] = t["user"]
        self.w.private.setdefault(t["user"], []).append(msg)
        return msg
    msg = self.new_message(cid, BOT, body, files)
    self.fire("message_create", self.told(msg))
    return msg


def _change(self: Discord, msg: dict, body: dict, files) -> None:
    if "components" in body and not (body.get("flags") or 0) & CARD and msg["flags"] & CARD and body["components"]:
        pass
    _channel(self, int(msg["channel_id"]))
    self.edit_message(msg, body, files)
    if msg.get("_for"):
        mine = self.w.private.setdefault(msg["_for"], [])
        if msg in mine:
            mine.remove(msg)
        mine.append(msg)                                    # the card they are looking at
    else:
        self.fire("message_update", self.told(msg))


def _gone(self: Discord, msg: dict) -> None:
    if msg.get("_for"):
        self.w.private[msg["_for"]] = [m for m in self.w.private[msg["_for"]] if m is not msg]
    else:
        self.messages[int(msg["channel_id"])].pop(int(msg["id"]), None)


def _find(self: Discord, mid: int) -> dict:
    for rows in self.messages.values():
        if mid in rows:
            return rows[mid]
    for rows in self.w.private.values():
        for m in rows:
            if int(m["id"]) == mid:
                return m
    raise Refused(404, "Unknown Message", 10008)


Discord.answer, Discord.change, Discord.gone, Discord.find = _answer, _change, _gone, _find


# ---------------------------------------------------------------- somebody at their screen
def buttons(msg: dict) -> list[dict]:
    return [p for p in _walk(msg["components"]) if p["type"] == 2]


def menus(msg: dict) -> list[dict]:
    return [p for p in _walk(msg["components"]) if p["type"] in (3, 5, 6, 7, 8)]


def look(msg: dict) -> str:
    """A message as plain words, with its buttons: what a person reads."""
    out = [msg.get("content") or ""]
    for e in msg.get("embeds") or []:
        out += [e.get("title") or "", e.get("description") or ""] + [f"{f['name']}: {f['value']}" for f in e.get("fields") or []]
    for p in _top(msg["components"]):
        out.append(p)
    if not msg["components"]:
        out += [f"(file {a['filename']})" for a in msg.get("attachments") or []]
    return "\n".join(x for x in out if x)


def _top(parts):
    for p in parts:
        t = p["type"]
        if t == 10:
            yield p["content"]
        elif t == 17:
            yield from _top(p["components"])
        elif t == 9:
            yield "\n".join(_top(p["components"])) + "  " + "".join(_top([p["accessory"]]))
        elif t == 1:
            yield " ".join(_top(p["components"]))
        elif t == 2:
            yield f"[{p.get('label') or p.get('emoji')}]" + (" (off)" if p.get("disabled") else "")
        elif t in (3, 5, 6, 7, 8):
            names = [o["label"] + ("*" if o.get("default") else "") for o in p.get("options") or []]
            yield f"<{p.get('placeholder') or 'menu'}: " + ", ".join(names[:8]) + (f", … {len(names)} choices" if len(names) > 8 else "") + ">"
        elif t == 14:
            yield "---"
        elif t == 12:
            yield "(picture)" if len(p["items"]) == 1 else f"({len(p['items'])} pictures)"


class Person:
    def __init__(self, world: "World", uid: int):
        self.w, self.id = world, uid

    def __repr__(self) -> str:
        return f"<{self.w.name_of(self.id)}>"

    # ---- what is in front of them
    @property
    def private(self) -> list[dict]:
        return self.w.private.setdefault(self.id, [])

    @property
    def msg(self) -> dict:
        """The private card they look at."""
        if not self.private:
            raise AssertionError(f"{self} has no private card open")
        return self.private[-1]

    @property
    def card(self) -> str:
        return look(self.msg)

    @property
    def dms(self) -> list[dict]:
        cid = self.w.d.dms.get(self.id)
        return list(self.w.d.messages.get(cid, {}).values()) if cid else []

    @property
    def dm(self) -> str:
        return look(self.dms[-1]) if self.dms else ""

    @property
    def form(self) -> dict | None:
        return (self.w.forms.get(self.id) or {}).get("form")

    @property
    def labels(self) -> list[str]:
        return [b.get("label") for b in buttons(self.msg)]

    def member(self, gid: int = HQ) -> discord.Member | None:
        return self.w.bot.get_guild(gid).get_member(self.id)

    def roles(self, gid: int = HQ) -> set[str]:
        m = self.member(gid)
        return {r.name for r in m.roles if not r.is_default()} if m else set()

    def sees(self, key: str, gid: int = HQ) -> bool:
        ch, m = self.w.channel(key, gid), self.member(gid)
        return bool(m and ch and ch.permissions_for(m).view_channel)

    def writes(self, key: str, gid: int = HQ) -> bool:
        ch, m = self.w.channel(key, gid), self.member(gid)
        return bool(m and ch and ch.permissions_for(m).view_channel and ch.permissions_for(m).send_messages)

    # ---- what they do
    SIDE = ("Ask for help", "More", "Emergency", "Back", "Not now", "Something else", "Later")

    async def next(self, times: int = 1) -> "Person":
        """Press the main button, again and again: what somebody does who reads nothing. Stops at a form."""
        for _ in range(times):
            main = [b["label"] for b in buttons(self.msg) if b.get("style") != 5 and b.get("label") not in self.SIDE]
            if not main or self.form:
                break
            await self.press(main[0])
        return self

    async def desk(self, times: int = 0) -> "Person":
        """My Desk, and then the main button `times` times."""
        await self.command("desk")
        return await self.next(times)

    async def answer(self, text: str = "Palanga, two flights on my phone, all fine.") -> "Person":
        """Fill in the open form fast: the first choice everywhere, `text` in every empty line, a picture where one must be."""
        out = []
        for p in self.form["components"]:
            c = p.get("component") or (p.get("components") or [{"type": 0}])[0]
            if c["type"] == 4:
                out.append(c.get("value") or text[:c.get("max_length") or 4000].ljust(c.get("min_length") or 0, "."))
            elif c["type"] in (3, 21):
                out.append(None if any(o.get("default") for o in c["options"]) else c["options"][0]["label"])
            elif c["type"] in (19, 23):
                out.append(True if c["type"] == 23 else ["a.png"] if c.get("required", True) else None)
            elif p["type"] in (1, 18):
                out.append(None)
        return await self.fill(*out)

    async def turn(self, deep: int = 4) -> "Person":
        """One go of somebody who reads nothing: My Desk, the main button until a form is open, and fill it in."""
        await self.desk()
        for _ in range(deep):
            before = self.card
            await self.next()
            if self.form:
                return await self.answer()
            if self.card == before:
                break
        return self

    def _raw(self, gid: int | None) -> dict:
        d = self.w.d
        if gid is None:
            return {"user": d.users[self.id]}
        m = self.w.bot.get_guild(gid).get_member(self.id)
        if m is None:
            raise AssertionError(f"{self} isn't in that server")
        return {"member": {**d.guilds[gid]["members"][self.id], "permissions": str(m.guild_permissions.value)}}

    async def _send(self, kind: int, data: dict, cid: int, msg: dict | None, gid: int | None) -> dict:
        d = self.w.d
        self.w.now += 7                                    # a person needs a moment for everything
        token, iid = f"tok{d.id()}", d.id()
        t = d.tokens[token] = {"type": kind, "user": self.id, "channel": cid, "guild": gid, "message": msg, "answered": False,
                               "at": self.w.now, "original": None, "calls": len(d.calls), "name": data.get("custom_id") or data.get("name")}
        ch = d.channels[cid]
        raw = {"id": str(iid), "application_id": str(BOT), "type": kind, "data": data, "token": token, "version": 1, "locale": "en-US",
               "attachment_size_limit": 10485760, "entitlements": [], "channel": clean(ch), "channel_id": str(cid),
               "app_permissions": str(ADMIN), "authorizing_integration_owners": {}, "context": 0 if gid else 1, **self._raw(gid)}
        if gid:
            raw.update(guild_id=str(gid), guild_locale="en-US", guild={"id": str(gid), "locale": "en-US", "features": []})
        if msg is not None:
            raw["message"] = {k: v for k, v in msg.items() if k != "_for"}
        self.w.forms.pop(self.id, None)
        before = json.dumps(msg.get("components")) if msg is not None and not gid else ""
        self.w.bot._connection.parse_interaction_create(copy.deepcopy(raw))
        await self.w.settle()
        if not t["answered"]:
            raise AssertionError(f"nobody answered {self}: {data.get('custom_id') or data.get('name')} ('This interaction failed')")
        if t.get("waits"):
            raise AssertionError(f"{self} still sees 'thinking' after {data.get('custom_id') or data.get('name')}")
        if before and json.dumps(msg.get("components")) != before and self.private[-1:] != [msg]:
            self.private.append(msg)                       # a DM the bot turned into another card: that is in front of them now
        return t

    async def command(self, name: str, *, gid: int = HQ, at: str | int | None = None, **options) -> "Person":
        """/name in a channel they can see. Options by name; people are given as ids."""
        words = name.split()
        raw = next((c for c in self.w.d.commands.get(gid, []) if c["name"] == words[0] and c.get("type", 1) == 1), None)
        if raw is None:
            raise AssertionError(f"there is no /{words[0]} in this server")
        spec = raw
        for x in words[1:]:
            spec = next(o for o in spec["options"] if o["name"] == x)
        types = {o["name"]: o["type"] for o in spec.get("options") or []}
        opts, res = [], {"users": {}, "members": {}}
        for k, v in options.items():
            opts.append({"name": k, "type": types[k], "value": str(v) if types[k] in (6, 7, 8, 9) else v})
            if types[k] in (6, 9):
                res["users"][str(v)] = self.w.d.users[int(v)]
                m = self.w.d.guilds[gid]["members"].get(int(v))
                if m:
                    res["members"][str(v)] = {**{a: b for a, b in m.items() if a != "user"}, "permissions": "0"}
        for x in reversed(words[1:]):
            opts = [{"name": x, "type": 1, "options": opts}]
        cid = at if isinstance(at, int) else self.w.channel(at or ("staff_chat" if gid == HQ else "general"), gid, any_ok=True).id
        await self._send(2, {"id": raw["id"], "name": words[0], "type": 1, "guild_id": str(gid), "options": opts, "resolved": res}, cid, None, gid)
        return self

    async def menu_on(self, target: int, name: str, *, gid: int = MAIN, message: dict | None = None) -> "Person":
        """Right click on somebody (or on a message), Apps, `name`."""
        kind, target = 3 if message else 2, int(getattr(target, "id", target))
        raw = next(c for c in self.w.d.commands.get(gid, []) if c["name"] == name and c.get("type", 1) == kind)
        res = {"messages": {message["id"]: message}} if message else {
            "users": {str(target): self.w.d.users[target]},
            "members": {str(target): {**{a: b for a, b in self.w.d.guilds[gid]["members"][target].items() if a != "user"}, "permissions": "0"}}}
        cid = int(message["channel_id"]) if message else self.w.channel("general", gid, any_ok=True).id
        await self._send(2, {"id": raw["id"], "name": name, "type": kind, "guild_id": str(gid), "target_id": message["id"] if message else str(target),
                             "resolved": res}, cid, None, gid)
        return self

    def _where(self, on) -> dict:
        if on is None:
            return self.msg
        if on == "dm":
            return self.dms[-1]
        if isinstance(on, dict):
            return on
        return self.w.last(on)

    async def press(self, label: str, on=None, nth: int = 0, by: str = "") -> "Person":
        """Press a button by its words: on their private card, on "dm" (their last DM), on a message, or in a channel.
        `by` = the words next to it, when there are more buttons with the same label ("Open" by "New people")."""
        msg = self._where(on)
        found = [b for b in buttons(msg) if b.get("label") == label]
        if by:
            found = [p["accessory"] for p in _walk(msg["components"]) if p["type"] == 9 and p["accessory"].get("label") == label
                     and by in "\n".join(_top(p["components"]))]
        if not found:
            raise AssertionError(f"{self} sees no button '{label}' on:\n{look(msg)}")
        b = found[nth]
        if b.get("disabled"):
            raise AssertionError(f"'{label}' is switched off on:\n{look(msg)}")
        if b.get("style") == 5:
            raise AssertionError(f"'{label}' is a link to {b['url']}")
        await self._on(msg, 2, {"custom_id": b["custom_id"], "component_type": 2, "id": b["id"]})
        return self

    async def choose(self, *labels, on=None, menu: int = 0) -> "Person":
        """Pick from a menu, by the words of the choice (or ids for people)."""
        msg = self._where(on)
        all_ = menus(msg)
        if not all_:
            raise AssertionError(f"{self} sees no menu on:\n{look(msg)}")
        m = all_[menu]
        await self._on(msg, m["type"], {"custom_id": m["custom_id"], "component_type": m["type"], "id": m["id"], **self._picked(m, labels, msg)})
        return self

    def _picked(self, m: dict, labels, msg: dict | None) -> dict:
        if m["type"] == 3:
            vals = []
            for x in labels:
                o = next((o for o in m["options"] if x in (o["label"], o["value"])), None)
                if o is None:
                    raise AssertionError(f"no choice '{x}' in {[o['label'] for o in m['options']]}")
                vals.append(o["value"])
            return {"values": vals}
        gid = int(msg["guild_id"]) if msg and msg.get("guild_id") else HQ
        users = {str(int(x)): self.w.d.users[int(x)] for x in labels}
        members = {str(int(x)): {**{a: b for a, b in self.w.d.guilds[gid]["members"][int(x)].items() if a != "user"}, "permissions": "0"}
                   for x in labels if int(x) in self.w.d.guilds[gid]["members"]}
        return {"values": [str(int(x)) for x in labels], "resolved": {"users": users, "members": members}}

    async def _on(self, msg: dict, _kind: int, data: dict) -> dict:
        cid = int(msg["channel_id"])
        ch = self.w.d.channels[cid]
        gid = int(ch["guild_id"]) if ch.get("guild_id") else None
        return await self._send(3, data, cid, msg, gid)

    async def fill(self, *values, **named) -> "Person":
        """Fill in the open form: values in the order of its fields (None = leave it), or by a piece of the label."""
        open_ = self.w.forms.get(self.id)
        if open_ is None:
            raise AssertionError(f"{self} has no form open. Their card:\n{self.card if self.private else '(none)'}")
        form, d = open_["form"], self.w.d
        comps, res = [], {"users": {}, "members": {}, "attachments": {}}
        fields = [p for p in form["components"] if p["type"] in (1, 18)]
        given = list(values) + [None] * (len(fields) - len(values))
        for p, v in zip(fields, given):
            inner = p.get("component") or p["components"][0]
            title = p.get("label") or inner.get("label") or ""
            for k, x in named.items():
                if k.replace("_", " ").lower() in title.lower():
                    v = x
            one = {"type": inner["type"], "id": inner.get("id", 1), "custom_id": inner["custom_id"]}
            t = inner["type"]
            if t == 4:
                v = inner.get("value") or "" if v is None else str(v)
                if inner.get("required", True) and not v:
                    raise AssertionError(f"'{title}' must be filled in")
                if len(v) < (inner.get("min_length") or 0) or len(v) > (inner.get("max_length") or 4000):
                    raise AssertionError(f"'{title}': {len(v)} characters, allowed {inner.get('min_length')} to {inner.get('max_length')}")
                one["value"] = v
            elif t in (21, 3):
                if v is None:
                    v = [o["value"] for o in inner["options"] if o.get("default")]
                else:
                    picked = v if isinstance(v, (list, tuple)) else [v]
                    v = self._picked({"type": 3, "options": inner["options"]}, picked, None)["values"]
                if not v and inner.get("required", True):
                    raise AssertionError(f"'{title}' must be picked")
                one.update({"value": v[0] if v else None} if t == 21 else {"values": v})
            elif t == 22:
                one["values"] = self._picked({"type": 3, "options": inner["options"]}, v or [], None)["values"]
            elif t == 23:
                one["value"] = bool(inner.get("default")) if v is None else bool(v)
            elif t == 19:
                atts = d.attach([x if isinstance(x, tuple) else (x, b"picture") for x in (v or [])])
                if inner.get("required", True) and not atts:
                    raise AssertionError(f"'{title}' needs a file")
                res["attachments"].update({a["id"]: a for a in atts})
                one["values"] = [a["id"] for a in atts]
            elif t in (5, 6, 7, 8):
                got = self._picked(inner, v if isinstance(v, (list, tuple)) else [v] if v else [], open_["message"])
                one["values"] = got["values"]
                res["users"].update(got["resolved"]["users"])
                res["members"].update(got["resolved"]["members"])
            else:
                raise AssertionError(f"unknown field {inner}")
            comps.append({"type": 18, "id": p.get("id", 1), "component": one} if p["type"] == 18 else {"type": 1, "id": 1, "components": [one]})
        msg = open_["message"]
        await self._send(5, {"custom_id": form["custom_id"], "components": comps, "resolved": res}, open_["channel"], msg, open_["guild"])
        return self

    async def say(self, where, text: str, files=(), gid: int = HQ, reply_to: dict | None = None) -> dict:
        """Write in a channel, a thread or (where="dm") to the bot."""
        d = self.w.d
        self.w.now += 7
        if where == "dm":
            cid = int(d.dm(self.id)["id"])
        else:
            ch = self.w.channel(where, gid) if isinstance(where, str) else self.w.bot.get_channel(int(getattr(where, "id", where)))
            cid, gid = ch.id, ch.guild.id
            me = ch.guild.get_member(self.id)
            p = ch.permissions_for(me)
            ok = p.view_channel and (p.send_messages_in_threads if isinstance(ch, discord.Thread) else p.send_messages)
            if isinstance(ch, discord.Thread) and ch.locked and not p.manage_threads:
                ok = False
            if not ok:
                raise AssertionError(f"{self} can't write in #{ch.name}")
        body = {"content": text}
        if reply_to:
            body["message_reference"] = {"message_id": reply_to["id"], "channel_id": reply_to["channel_id"]}
        msg = d.new_message(cid, self.id, body, files)
        d.fire("message_create", d.told(msg))
        await self.w.settle()
        return msg

    async def edit(self, msg: dict, text: str) -> None:
        """Change a message they wrote."""
        self.w.now += 5
        msg["content"], msg["edited_timestamp"] = text, iso(self.w.now)
        self.w.d.fire("message_update", self.w.d.told(msg))
        await self.w.settle()

    async def delete(self, msg: dict) -> None:
        """Take away a message they wrote."""
        d = self.w.d
        d.messages[int(msg["channel_id"])].pop(int(msg["id"]))
        d.fire("message_delete", {k: v for k, v in d.told(msg).items() if k in ("id", "channel_id", "guild_id")})
        await self.w.settle()

    async def post(self, forum: str, title: str, text: str, tags=(), files=(), gid: int = HQ) -> discord.Thread:
        """Make a post in a forum."""
        d, ch = self.w.d, self.w.channel(forum, gid)
        parent = d.channels[ch.id]
        ids = [int(t["id"]) for t in parent["available_tags"] if t["name"] in tags]
        tid = d.id()
        th = _thread(d, parent, tid, title, 11, self.id, ids)
        d.fire("thread_create", {**clean(th), "newly_created": True})
        msg = d.new_message(tid, self.id, {"content": text}, files)
        d.messages[tid] = {tid: msg}
        msg["id"] = str(tid)
        d.fire("message_create", d.told(msg))
        await self.w.settle()
        return self.w.bot.get_channel(tid)

    async def set_up(self) -> "Person":
        """A new seat: walk through the setup in the DM, then open the link to Staff HQ."""
        await self.press("Start", on="dm")
        await self.choose("PC", on="dm")
        n = 1
        if "Languages you can help in" in self.dm:
            await self.choose("English", on="dm", menu=n)
            n += 1
        await self.choose(self._any_clock(n), on="dm", menu=n)
        await self.press("Next", on="dm")
        for _ in range(9):
            if "I agree" not in [b.get("label") for b in buttons(self.dms[-1])]:
                break
            await self.press("I agree", on="dm")
        if "You're in" not in self.dm:
            raise AssertionError(f"the setup of {self} didn't end:\n{self.dm}")
        if self.member(HQ) is None:
            await self.join(HQ)
        return self

    def _any_clock(self, menu: int) -> str:
        return next(o["label"] for o in menus(self.dms[-1])[menu]["options"] if "(UTC+1)" in o["label"])

    async def join(self, gid: int) -> "Person":
        d = self.w.d
        m = d.add_member(gid, self.id)
        d.fire("guild_member_add", {**m, "guild_id": str(gid)})
        await self.w.settle()
        return self

    async def leave(self, gid: int) -> "Person":
        d = self.w.d
        d.guilds[gid]["members"].pop(self.id, None)
        d.fire("guild_member_remove", {"guild_id": str(gid), "user": d.users[self.id]})
        await self.w.settle()
        return self


# ---------------------------------------------------------------- the world
class _Log(logging.Handler):
    def __init__(self, world: "World"):
        super().__init__(logging.WARNING)
        self.w = world

    def emit(self, r: logging.LogRecord) -> None:
        text = r.getMessage()
        if any(re.search(p, text) for p in self.w.fine):
            return
        if r.exc_info and r.exc_info[0]:
            import traceback
            tb = traceback.extract_tb(r.exc_info[2])
            mine = [f for f in tb if "asbot" in f.filename] or tb
            text += "".join(f"\n      {Path(f.filename).name}:{f.lineno} {f.line}" for f in mine[-3:])
            text += f"\n      {r.exc_info[0].__name__}: {str(r.exc_info[1])[:300]}"
        if r.levelno >= logging.ERROR or r.name.startswith("asbot"):
            self.w.problems.append(f"[{r.levelname.lower()}] {r.name}: {text}")


class World:
    """Two servers, the bot, and people."""

    def __init__(self, now: float | None = None):
        # a Wednesday at noon, so a week has days before and after it
        self.now = now or dt.datetime(2027, 1, 6, 12, 0, tzinfo=dt.timezone.utc).timestamp()
        self.problems: list[str] = []
        self.fine = [r"disk:", r"PyNaCl|davey|voice", r"Privileged", r"no log channel", r"offline", r"roblox \w+:", r"privileged"]
        self.seen: list[tuple[int, int]] = []        # every message anybody can see, in order
        self.private: dict[int, list[dict]] = {}
        self.forms: dict[int, dict] = {}
        self.web: list[tuple[str, object]] = []      # (a piece of the address, its answer) for the bot's own web calls
        self.d = Discord(self)
        self.bot = None
        self._patched: list = []

    # ---- starting
    def _patch(self, owner, name: str, new) -> None:
        self._patched.append((owner, name, getattr(owner, name)))
        setattr(owner, name, new)

    def _cut_the_line(self) -> None:
        """Everything that would leave this computer lands here."""
        world = self

        def wrap(fn):
            async def call(*a, **k):
                try:
                    return await fn(*a, **k)
                except Refused as e:
                    world.problems.append(f"Discord said no ({e.status}): {e.text}") if e.status == 400 else None
                    kind = {403: discord.Forbidden, 404: discord.NotFound}.get(e.status, discord.HTTPException)
                    raise kind(_Answer(e.status), {"code": e.code, "message": e.text}) from None
            return call

        def unpack(payload, form, files):
            got = [(f.filename, f.fp.read()) for f in files or []]
            for f in files or []:
                f.fp.seek(0)
            if form:
                payload = json.loads(next(x["value"] for x in form if x["name"] == "payload_json"))
            elif payload is not None:
                payload = json.loads(json.dumps(payload))
            return payload, got

        async def request(http, rt, *, files=None, form=None, **kw):
            body, got = unpack(kw.get("json"), form, files)
            return await world.d.api(rt.method, rt.url.split("/api/v10")[1], body, got, kw.get("reason"), kw.get("params"))

        async def hook(adapter, rt, session=None, *, payload=None, multipart=None, files=None, params=None, reason=None, **_k):
            body, got = unpack(payload, multipart, files)
            return await world.d.api(rt.method, rt.url.split("/api/v10")[1], body, got, reason, params)

        async def cdn(http, url):
            if url not in world.d.files:
                raise discord.NotFound(_Answer(404), "asset not found")
            return world.d.files[url]

        async def outside(session, method, url, **k):
            for piece, answer in world.web:
                if piece in str(url):
                    said = answer(str(url), k) if callable(answer) else answer
                    return said if isinstance(said, Web) else Web(said)
            raise aiohttp.ClientError(f"offline: {url}")

        async def sleep(s=0, result=None):
            await REAL_SLEEP(0)
            return result

        self._patch(discord.http.HTTPClient, "request", wrap(request))
        self._patch(discord.http.HTTPClient, "get_from_cdn", cdn)
        self._patch(webhook_async.AsyncWebhookAdapter, "request", wrap(hook))
        self._patch(aiohttp.ClientSession, "_request", outside)
        self._patch(tasks.Loop, "start", lambda loop, *a, **k: None)
        self._patch(asyncio, "sleep", sleep)
        import time as _time
        self._patch(_time, "time", lambda: world.now)
        real = dt.datetime

        class Kind(type(real)):
            def __instancecheck__(cls, x):
                return isinstance(x, real)

        class Clock(real, metaclass=Kind):
            @classmethod
            def now(cls, tz=None):
                return real.fromtimestamp(world.now, tz)

            @classmethod
            def utcnow(cls):
                return real.fromtimestamp(world.now, dt.timezone.utc).replace(tzinfo=None)

        self._patch(dt, "datetime", Clock)
        for name, mod in list(sys.modules.items()):
            if name.startswith("asbot") and getattr(mod, "datetime", None) is real:
                self._patch(mod, "datetime", Clock)
        self._patch(discord.utils, "utcnow", lambda: real.fromtimestamp(world.now, dt.timezone.utc))

    KEEP = ("n", "users", "guilds", "channels", "messages", "files", "dms", "closed_dms", "invites", "events")

    def too_late(self) -> None:
        """Every private card and form on the screens is too old now (15 minutes went by, or the bot restarted)."""
        s = self.bot._connection._view_store
        for items in s._views.values():
            for k in [k for k, x in items.items() if x.view and x.view.timeout]:
                del items[k]
        s._modals.clear()

    def save(self, file: Path) -> None:
        """Everything Discord remembers, for start(again=file): the same servers after a restart or with newer code.
        (The bot's own memory is the folder ASBOT_DATA.)"""
        import pickle
        file.write_bytes(pickle.dumps({"now": self.now, **{k: getattr(self.d, k) for k in self.KEEP}}))

    async def start(self, *, main_layout: Path | None = None, hq_layout: Path | None = None, run_plans=(),
                    launched: bool = True, again: Path | None = None) -> "World":
        """Both servers as the layout files describe them, Kian, Dalz and starxzs in them, the bot online.
        launched=False: the days before somebody presses Launch. again: go on with servers from `save`."""
        self._cut_the_line()
        import asbot
        for name in [m for m in sys.modules if m == "bot" or m.startswith("asbot.cogs")]:
            del sys.modules[name]                    # every world loads the bot's parts anew, like a real start
        if hasattr(asbot, "cogs"):
            del asbot.cogs
        import bot as botmod
        from asbot import cards, db, paths
        from asbot.layout import sync
        db.conn()
        for t in [] if again else [r["name"] for r in db.q("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]:
            db.run(f"DELETE FROM {t}")
        for f in [] if again else (paths.DATA / "state").glob("*.json"):
            f.unlink()
        cards._card_locks.clear(), cards._soon_waiting.clear(), cards.OPEN_POSTS.clear()
        sys.modules["asbot.helpcenter"]._cache.clear() if "asbot.helpcenter" in sys.modules else None
        self._patch(cards, "soon", self._soon)
        self.log = _Log(self)
        root = logging.getLogger()
        root.addHandler(self.log)
        root.setLevel(logging.WARNING)
        d = self.d
        if again:
            import pickle
            old = pickle.loads(again.read_bytes())
            self.now = old.pop("now")
            for k, v in old.items():
                setattr(d, k, v)
        else:
            d.add_user(BOT, "Airport Simulator", bot=True)
            for uid, name in ((KIAN, "Kian"), (DALZ, "Dalz"), (STAR, "starxzs")):
                d.add_user(uid, name)
        for gid, name, owner in () if again else ((MAIN, "Airport Simulator", DALZ), (HQ, "Staff HQ", KIAN)):
            d.add_guild(gid, name, owner)
            boss = d.id()
            d.guilds[gid]["roles"][boss] = d._role(gid, boss, "Airport Simulator", ADMIN, 200, managed=True)
            d.add_member(gid, BOT, [boss])
            self._outside_roles(gid, (main_layout if gid == MAIN else hq_layout) or ROOT / "layout" / ("server.yaml" if gid == MAIN else "hq.yaml"))
            for uid in (KIAN, DALZ, STAR):
                d.add_member(gid, uid, joined=self.now - 400 * 86400)
            if gid == HQ:                            # the real one has this too: a kind of channel the library can't read
                cid = d.id()
                d.channels[cid] = d.guilds[gid]["channels"][cid] = {
                    "id": str(cid), "guild_id": str(gid), "name": "server-hub", "type": 20, "position": 0, "parent_id": None,
                    "permission_overwrites": [], "flags": 0}
        bot = self.bot = botmod.AirportBot()
        bot._connection.user = discord.ClientUser(state=bot._connection, data=d.users[BOT])
        bot._connection.application_id = BOT
        bot._connection.http._HTTPClient__session = aiohttp.ClientSession()
        bot.http.token = "offline"
        await bot._async_setup_hook()
        bot._ready.set()
        self.layouts = {MAIN: main_layout, HQ: hq_layout}
        files = dict(self.layouts)

        def layout_file(gid: int) -> Path:
            return files.get(gid) or {MAIN: sync.LAYOUT_FILE, HQ: sync.HQ_LAYOUT_FILE}[gid]
        self._patch(sync, "layout_file", layout_file)
        self.layout_files = files
        for gid in (MAIN, HQ):
            bot._connection.parse_guild_create(copy.deepcopy(d.full_guild(gid)))
        await self.settle()
        for gid in () if again else (MAIN, HQ):
            g = bot.get_guild(gid)
            await sync.apply(g, log=lambda *a: None)
            await self.settle()
        for gid, uid, keys in () if again else ((MAIN, KIAN, ("director", "founder", "owner", "admin")), (MAIN, DALZ, ("founder", "owner")),
                               (HQ, KIAN, ("director",)), (HQ, DALZ, ("founders", "founder")), (HQ, STAR, ("founders", "founder"))):
            for k in keys:
                rid = sync.role_id(gid, k)
                if rid:
                    d.guilds[gid]["members"][uid]["roles"].append(str(rid))
        for gid in (MAIN, HQ):
            for uid in (KIAN, DALZ, STAR):
                d.fire("guild_member_update", {**d.guilds[gid]["members"][uid], "guild_id": str(gid)})
        await self.settle()
        from asbot import planner
        for p in planner.load():                     # the plans of the past ran long ago
            if p["id"] not in run_plans and not again:
                planner.mark(p["id"], ["before this test"])
        if launched and not again:
            db.kv_set("hq:launched", self.now)
            db.kv_set("qa_import_v3", 1)                  # the old QA server was copied long ago
        await bot.setup_hook()
        self.seen.clear()
        return self

    def _outside_roles(self, gid: int, file: Path) -> None:
        """The roles the layout only looks up by name (old staff roles, other bots): they were there before the bot."""
        import yaml
        names = [r["name"] for r in yaml.safe_load(file.read_text(encoding="utf-8"))["roles"] if r.get("external")]
        for i, name in enumerate(names + (["Server Moderator"] if gid == MAIN else [])):
            rid = self.d.id()
            perms = (1 << 1) | (1 << 2) | (1 << 13) if name in ("Admin", "Server Moderator") else 0      # kick, ban, delete messages
            self.d.guilds[gid]["roles"][rid] = self.d._role(gid, rid, name, perms, 100 + i)

    async def online(self) -> "World":
        """What happens when the bot comes online: every cog posts its cards, every timer does what it does first."""
        self.bot.dispatch("ready")
        await self.settle()
        for name, c in list(self.bot.cogs.items()):
            for attr in dir(type(c)):
                if name not in ("Health", "WebAuth") and isinstance(getattr(type(c), attr, None), tasks.Loop):
                    try:
                        await getattr(c, attr)._call_loop_function("before_loop")
                    except Exception:  # noqa: BLE001
                        logging.getLogger("asbot").exception("first round of %s.%s", name, attr)
                    await self.settle()
        return self

    async def stop(self) -> None:
        await self.settle()
        for name in list(self.bot.extensions):
            await self.bot.unload_extension(name)
        logging.getLogger().removeHandler(self.log)
        await self.bot._connection.http._HTTPClient__session.close()
        for owner, name, old in reversed(self._patched):
            setattr(owner, name, old)
        self._patched.clear()

    # ---- time
    def _soon(self, key: str, redraw, delay: float = 0) -> None:
        self.waiting[key] = redraw

    waiting: dict = {}

    @staticmethod
    def _busy(me) -> list:
        """What still runs, without the clocks that only count down until a card stops working."""
        return [t for t in asyncio.all_tasks() if t is not me and not t.done()
                and "timeout_task" not in getattr(t.get_coro(), "__qualname__", "")]

    async def settle(self) -> None:
        """Let everything the bot started finish, then draw the cards that wait to be drawn."""
        import time
        me, calm, n, end = asyncio.current_task(), 0, 0, time.monotonic() + 30
        while time.monotonic() < end:
            n += 1
            if self._busy(me):
                calm = 0
                if n > 60:                           # it draws a picture in a thread: give it real time
                    await REAL_SLEEP(0.002)
            elif self.waiting:
                calm = 0
                todo, self.waiting = self.waiting, {}
                for key, fn in todo.items():
                    try:
                        await fn()
                    except Exception as e:  # noqa: BLE001
                        logging.getLogger("asbot").exception("card %s redraw: %s", key, e)
            else:
                calm += 1
                if calm > 2:
                    return
            await REAL_SLEEP(0)
        self.problems.append("still busy: " + "; ".join(repr(t)[:200] for t in self._busy(me)[:5]))

    async def wait(self, *, days: float = 0, hours: float = 0, minutes: float = 0) -> None:
        self.now += days * 86400 + hours * 3600 + minutes * 60
        await self.settle()

    async def tick(self, cog: str, loop: str = "loop") -> None:
        """Run one round of a timer of the bot."""
        c = self.bot.get_cog(cog)
        await getattr(c, loop)()
        await self.settle()

    async def round(self, skip=("Health", "WebAuth")) -> None:
        """Every timer of the bot goes once, like after a few minutes."""
        for name, c in list(self.bot.cogs.items()):
            if name in skip:
                continue
            for attr in dir(type(c)):
                if isinstance(getattr(type(c), attr, None), tasks.Loop):
                    try:
                        await getattr(c, attr)()
                    except Exception:  # noqa: BLE001
                        logging.getLogger("asbot").exception("timer %s.%s", name, attr)
                    await self.settle()

    @staticmethod
    def mod(name: str):
        """A part of the bot as it runs now, like mod("cogs.hq")."""
        import importlib
        return sys.modules.get(f"asbot.{name}") or importlib.import_module(f"asbot.{name}")

    # ---- people and places
    async def give(self, uid: int, *names: str, gid: int = MAIN) -> None:
        """Roles by hand, like an admin does it in Discord."""
        have = {r["name"]: rid for rid, r in self.d.guilds[gid]["roles"].items()}
        m = self.d.guilds[gid]["members"][uid]
        m["roles"] = list(dict.fromkeys(m["roles"] + [str(have[n]) for n in names]))
        self.d.fire("guild_member_update", {**m, "guild_id": str(gid)})
        await self.settle()

    def name_of(self, uid: int | None) -> str:
        return self.d.users.get(uid, {}).get("global_name") or str(uid)

    def person(self, uid: int) -> Person:
        return Person(self, uid)

    def hour(self) -> int:
        return dt.datetime.fromtimestamp(self.now, dt.timezone.utc).hour

    async def staff(self, name: str, team: str, rank: str, *, days: float = 0, set_up: bool = True) -> Person:
        """Somebody with a seat, given by Kian (`days` ago), who finished the setup."""
        from asbot import crew
        p = await self.new(name)
        now, self.now = self.now, self.now - days * 86400
        said = await self.bot.get_cog("HQ").set_seat(discord.Object(id=KIAN), self.bot.get_guild(MAIN).get_member(p.id), team, rank, None)
        await self.settle()
        if not crew.get(p.id):
            raise AssertionError(f"no seat for {name}: {said}")
        if set_up:
            await p.set_up()
        self.now = now
        return p

    async def new(self, name: str, *, main: bool = True, hq: bool = False, joined_days: float = 60, old_days: float = 900) -> Person:
        """Somebody new. Their account and their place in the main server are old enough to apply."""
        uid = ((int((self.now - old_days * 86400) * 1000) - EPOCH_MS) << 22) | (len(self.d.users) + 1)
        self.d.add_user(uid, name)
        for gid, on in ((MAIN, main), (HQ, hq)):
            if on:
                m = self.d.add_member(gid, uid, joined=self.now - joined_days * 86400)
                self.d.fire("guild_member_add", {**m, "guild_id": str(gid)})
        await self.settle()
        return Person(self, uid)

    def channel(self, key: str, gid: int = HQ, any_ok: bool = False):
        from asbot.core import channel
        g = self.bot.get_guild(gid)
        ch = channel(g, key) or discord.utils.get(g.channels, name=key)
        if ch is None and any_ok:
            ch = next(c for c in g.text_channels)
        return ch

    def in_channel(self, key, gid: int = HQ) -> list[dict]:
        ch = self.channel(key, gid) if isinstance(key, str) else key
        return list(self.d.messages.get(int(getattr(ch, "id", ch)), {}).values())

    def last(self, key, gid: int = HQ) -> dict:
        rows = self.in_channel(key, gid)
        if not rows:
            raise AssertionError(f"nothing in {key}")
        return rows[-1]

    def panel(self, name: str) -> dict:
        """One of the bot's standing cards, by its name in the `panels` table."""
        from asbot import db
        r = db.panel(name)
        if not r:
            raise AssertionError(f"no card {name}")
        return self.d.messages[r["channel_id"]][r["message_id"]]

    def posts(self, key: str, gid: int = HQ) -> list[discord.Thread]:
        return [t for t in self.bot.get_guild(gid).threads if t.parent_id == self.channel(key, gid).id]

    def clean(self) -> None:
        """Nothing Discord would refuse and no error in the bot so far."""
        if self.problems:
            raise AssertionError(f"{len(self.problems)} problems:\n  " + "\n  ".join(self.problems[:30]))


class Web:
    """An answer from a website (Roblox), made up."""

    def __init__(self, data, status: int = 200):
        self.status, self._data, self.headers, self.method = status, data, {}, "GET"

    async def json(self, **_k):
        return self._data

    async def text(self, **_k):
        return self._data if isinstance(self._data, str) else json.dumps(self._data)

    async def read(self):
        return (await self.text()).encode()

    def release(self):
        pass

    def close(self):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        pass


def sample() -> str:
    """Made-up try-outs, quizzes and cases (the real ones are not in this repository)."""
    return (ROOT / "tests" / "sample_questions.yaml").read_text(encoding="utf-8")


def before_the_launch(story):
    """This story starts in the days before the launch."""
    story.launched = False
    return story


def play(story) -> None:
    """Run one story (an async function that gets a started world) and check nothing went wrong in it."""
    async def run():
        w = World()
        await w.start(launched=getattr(story, "launched", True))
        await w.online()
        w.clean()
        try:
            await story(w)
            w.clean()
        finally:
            await w.stop()
    asyncio.run(run())


def play_all(names: dict) -> None:
    """Every test_ function of a file. One that takes an argument is a story in a fresh world, and each story runs in its own
    process: nothing is left over from the one before. `python tests/test_x.py test_one` plays only that one."""
    import inspect
    import subprocess
    from concurrent.futures import ThreadPoolExecutor
    only = sys.argv[1:]
    mine = [n for n, fn in names.items() if n.startswith("test_") and callable(fn) and (not only or n in only)]
    stories = [n for n in mine if inspect.signature(names[n]).parameters]
    for n in mine:
        if n not in stories or len(stories) == 1:
            play(names[n]) if n in stories else names[n]()
            print("ok", n, flush=True)
    if len(stories) < 2:
        return
    env = {k: v for k, v in os.environ.items() if k != "ASBOT_DATA"} | {"PYTHONIOENCODING": "utf-8"}

    def one(n: str):
        return n, subprocess.run([sys.executable, names["__file__"], n], capture_output=True, encoding="utf-8", env=env)
    bad = []
    with ThreadPoolExecutor(4) as pool:
        for n, r in pool.map(one, stories):
            print(r.stdout.strip() if not r.returncode else f"FAIL {n}\n{r.stdout[-1500:]}{r.stderr[-2500:]}", flush=True)
            bad += [n] if r.returncode else []
    if bad:
        raise SystemExit(f"{len(bad)} of {len(stories)} stories failed: {', '.join(bad)}")
