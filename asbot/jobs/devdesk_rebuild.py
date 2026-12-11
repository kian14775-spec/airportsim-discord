"""Job `devdesk_rebuild`: the Dev Desk clean-up of 2026-12-11, done by the bot from one checked list.

Every bug report (QA bugs, tickets, #ideas, the old QA server, the dev board itself) was read and checked against the
game's code by hand. The result is a list of entries; this job puts each one where it belongs:

  open    still a bug (or can't be told from the code), or an idea: ONE dev item in **New** with a real title, the
          report, the code check and the test steps. Its QA bugs go to "With devs" (reports of the same bug are
          merged into the first one), its tickets are linked, and the pictures of those posts are sent again under
          the item, so the dev board is the one place to look.
  verify  an old report that already looks fixed in the code: no post on the dev board. It is kept as a Shipped
          item with a fix check on the QA test board, and its QA bugs go to "Fixed". A tester says "It works"
          (done) or "Still broken" (the item lands on the dev board as New, with the tester's words).
  close   not a bug (works as built): the QA card closes with the reason.
  add     more reports of something that is on the board already (older, closed tickets; a ticket that came after
          the list was written): the item gets their tickets, their people, their pictures and one line in its
          report. Its title, state and owner stay as they are. These run last, after the item they belong to.

A closed ticket has no post any more, so its pictures come from the bot's own store (asbot/transcripts.py).

The list holds players' reports and notes on the game's code, and this repository is public, so it is stored
encrypted (asbot/jobs/data/devdesk_rebuild.bin) with a key made from the bot's own token: only the running bot and
tools/rebuild_pack.py on the Director's PC can read it. The clear text lives in the git-ignored _local/rebuild/.

Rules kept: nobody is pinged or DMed and no member is told anything; everything open ends in New; a person's own
decision since the list was written wins (a closed item stays closed); the job can run twice (progress per entry in
kv `rebuild1:<key>`, so a second plan a few minutes later finishes what a restart cut off); one failing entry never
stops the rest.
"""
from __future__ import annotations

import asyncio
import base64
import gzip
import hashlib
import json
import logging
import os
import time
from collections import Counter
from pathlib import Path

import discord

from .. import db, devboard as dv, points, qa, retest
from ..core import channel

log = logging.getLogger("asbot")
DATA = Path(__file__).with_name("data") / "devdesk_rebuild.bin"
SALT = b"asbot/jobs/devdesk_rebuild/2026-12-11"
KV = "rebuild1:"
NONE = discord.AllowedMentions.none()
FILES_PER_ITEM = 6             # pictures / clips copied under one dev item
BODY = 3000                    # characters of a report the dev board keeps (devboard.edit)
PAUSE = 0.4                    # seconds between entries
OLD_WORK = 900                 # Miles for a vote are booked 15 min back: an award for fresh work signs a tester on duty
RETRY = 60                     # seconds before the entries that failed get their second try
MODES = ("open", "verify", "close", "add")
LISTS = ("merge_dev", "qa", "also", "see_qa", "tickets", "see_tickets", "links", "files")
MEDIA = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".mp4", ".mov", ".webm")


# ---------- the sealed list ----------
def _key(token: str) -> bytes:
    raw = hashlib.scrypt(token.strip().encode("utf-8"), salt=SALT, n=2 ** 14, r=8, p=1, dklen=32)
    return base64.urlsafe_b64encode(raw)


def seal(data: dict, token: str) -> bytes:
    from cryptography.fernet import Fernet
    return Fernet(_key(token)).encrypt(gzip.compress(json.dumps(data, ensure_ascii=False).encode("utf-8")))


def unseal(raw: bytes, token: str) -> dict:
    from cryptography.fernet import Fernet
    return json.loads(gzip.decompress(Fernet(_key(token)).decrypt(raw)).decode("utf-8"))


def load(path: Path = DATA, token: str | None = None) -> dict | None:
    """The list, or None when it is missing or this token can't open it."""
    token = token or os.environ.get("DISCORD_TOKEN") or ""
    try:
        return unseal(Path(path).read_bytes(), token)
    except Exception as e:  # noqa: BLE001 - a wrong key, a missing file, a broken file: all the same answer
        log.warning("devdesk rebuild list: %s", type(e).__name__)
        return None


def entry(e: dict) -> dict:
    """One entry with every field present (the pack tool writes them; this keeps an older file readable)."""
    out = {"key": str(e["key"]), "mode": e.get("mode", "open"), "kind": e.get("kind") or "bug",
           "title": e.get("title") or "", "area": e.get("area") or "", "device": e.get("device") or "",
           "priority": int(e.get("priority") or 3), "public": bool(e.get("public")), "body": e.get("body") or "",
           "test": e.get("test") or "", "dev": e.get("dev"), "reports": e.get("reports"), "why": e.get("why") or "",
           "adds_to": str(e.get("adds_to") or ""), "note": " ".join(str(e.get("note") or "").split()),
           "files_after": int(e.get("files_after") or 0)}
    for k in LISTS:
        out[k] = list(e.get(k) or [])
    return out


def _union(*lists) -> list:
    return list(dict.fromkeys(x for part in lists for x in part if x))


def _ticket(tid: int):
    return db.one("SELECT * FROM tickets WHERE id=?", tid)


def _state(key: str) -> dict:
    st = db.kv_get(KV + key)
    return st if isinstance(st, dict) else {}


def with_line(body: str, line: str) -> str:
    """One more line in a report, as the last thing testers read: before the developers' part (devboard.DEV_FROM),
    else at the end. Unchanged when the line is there already or would not fit."""
    if not line or line in body:
        return body
    rows = body.split("\n")
    at = next((i for i, row in enumerate(rows) if row.startswith(dv.DEV_FROM)), len(rows))
    out = "\n".join(rows[:at] + [f"**Also reported:** {line}"] + rows[at:])
    return out if len(out) <= BODY else body


def _media(a) -> bool:
    kind = (getattr(a, "content_type", None) or "").lower()
    return kind.startswith(("image/", "video/")) or str(getattr(a, "filename", "")).lower().endswith(MEDIA)


class Run:
    def __init__(self, bot, data: dict):
        self.bot = bot
        self.dd, self.qc = bot.get_cog("DevDesk"), bot.get_cog("QA")
        self.rt, self.tk = bot.get_cog("Retest"), bot.get_cog("Tickets")
        self.place = str(data.get("place") or "the live game")[:80]
        self.items = [entry(e) for e in data.get("items") or []]
        self.notes: list[str] = []
        self.failed: list[str] = []
        self.n: Counter = Counter()
        g = self.dd.hq() if self.dd else None
        self.guild = g
        self.gid = g.id if g else 0

    # ---------- small helpers ----------
    def save(self, e: dict, st: dict) -> None:
        db.kv_set(KV + e["key"], st)

    def url(self, thread_id) -> str | None:
        return f"https://discord.com/channels/{self.gid}/{thread_id}" if self.gid and thread_id else None

    def people(self, e: dict) -> list[int]:
        """Everyone who reported this bug: they hear it when the fix ships (the Dev Desk does that by itself)."""
        out = []
        for bid in e["qa"] + e["also"] + e["see_qa"]:
            b = qa.get(bid)
            if b is not None:
                out += qa.jl(b["reporters"]) or [b["reporter_id"]]
        for tid in e["tickets"]:
            t = _ticket(tid)
            if t is not None:
                out.append(t["user_id"])
        return _union(out)

    def links(self, e: dict) -> list[str]:
        out = []
        for bid in e["qa"][:1] + e["see_qa"] + e["also"]:
            b = qa.get(bid)
            if b is not None:
                out.append(self.url(b["thread_id"]))
        out += e["links"]
        for tid in e["see_tickets"] + e["tickets"]:
            t = _ticket(tid)
            if t is not None and t["status"] != "closed":
                out.append(self.url(t["thread_id"]))
        return _union(out)

    def pick(self, e: dict):
        """The dev item this entry continues: the one the list names, else the one its first QA bug is already on."""
        r = dv.get(e["dev"]) if e["dev"] else None
        if r is None and e["dev"]:
            self.notes.append(f"{dv.code(e['dev'])} is gone, so **{e['title'][:60]}** got a new item.")
        if r is None and e["qa"]:
            b = qa.get(e["qa"][0])
            other = dv.get(b["dev_item"]) if b is not None and b["dev_item"] else None
            if other is not None and other["status"] in dv.OPEN:
                r = other
        return r

    def write(self, iid: int, e: dict) -> None:
        """Title, report, area, priority, reporters, tickets and links, as the list has them. What the item already
        knew (reporters, tickets, links) stays."""
        r = dv.get(iid)
        dv.edit(iid, e["title"], e["body"], None, area=e["area"], test=e["test"], device=e["device"])
        ticks = _union(dv.jl(r["tickets"]), e["tickets"])
        n = e["reports"] or max(r["reports"], len(e["qa"]) + len(e["also"]) + len(ticks), 1)
        db.run("UPDATE dev_items SET kind=?, priority=?, public=?, reporters=?, tickets=?, links=?, reports=? "
               "WHERE id=?", e["kind"] if e["kind"] in dv.KINDS else r["kind"], max(1, min(4, e["priority"])),
               int(e["public"] and e["mode"] == "open"), json.dumps(_union(dv.jl(r["reporters"]), self.people(e))),
               json.dumps(ticks), json.dumps(_union(self.links(e), dv.jl(r["links"]))[:10]), n, iid)

    # ---------- the three kinds of entry ----------
    async def open(self, e: dict, st: dict) -> None:
        r = dv.get(st["id"]) if st.get("id") else None
        if r is None:
            r = self.pick(e)
            if r is not None and r["status"] not in dv.OPEN:
                self.notes.append(f"{dv.code(r['id'])} is **{dv.STATUSES[r['status']]}** already: left as it is.")
                st["ok"] = True
                return self.save(e, st)
            st["had"] = dv.jl(r["tickets"]) if r is not None else []
            if r is None:
                r, _ = dv.add(e["kind"], e["title"], e["body"], priority=e["priority"], public=e["public"],
                              merge=False, area=e["area"], test=e["test"])
                self.n["made"] += 1
            else:
                self.n["kept"] += 1
            st["id"] = r["id"]
            self.save(e, st)
        iid = st["id"]
        await self.to_new(iid)                                   # before a merge: a Ready item would call QA to re-test
        for src in e["merge_dev"] + self.doubles(e, iid):          # the same bug on the board twice: one stays
            if src in st.setdefault("merged", []):
                continue
            a = dv.get(src)
            if a is not None and a["status"] in dv.OPEN and src != iid:
                st["had"] = _union(st.get("had", []), dv.jl(a["tickets"]))
                await self.post(iid)                         # the files of the other post need a place to go
                await self.dd.merge_items(src, iid, None)
                if dv.get(src)["merged_into"] == iid:
                    self.n["merged"] += 1
                else:
                    self.notes.append(f"{dv.code(src)} could not be merged into {dv.code(iid)}: look at both.")
            st["merged"].append(src)
            self.save(e, st)
        self.write(iid, e)
        if dv.get(iid)["thread_id"]:
            await self.dd.refresh_item(iid)
        else:
            await self.post(iid)
        await self.sort_qa(e, iid, "devs", st)
        await self.link_tickets(e, iid, st)
        await self.evidence(e, iid, st)
        self.n["open"] += 1
        st["ok"] = True
        self.save(e, st)

    async def post(self, iid: int) -> None:
        """The item's post on the dev board. No post = the entry is not done: an item nobody can see is worse than
        one that comes a minute later."""
        if not dv.get(iid)["thread_id"]:
            await self.dd.post_item(iid)
        if not dv.get(iid)["thread_id"]:
            raise RuntimeError(f"no dev board post for {dv.code(iid)}")

    async def to_new(self, iid: int) -> None:
        """The Director: everything in New, nothing in Planned, Doing or Ready. Whoever took the item keeps it; a
        fix check that waited for it goes, and its QA bugs are with the developers again."""
        if dv.get(iid)["status"] == "new":
            return
        dv.set_status(iid, "new", None)
        retest.on_status(iid)
        for bid in qa.dev_changed("new", iid):
            await self.qc.refresh(bid)
        self.n["to_new"] += 1

    def pay(self, bid: int) -> None:
        """Miles for the testers whose "I can reproduce it" was right, as when a senior confirms a bug. Booked a
        few minutes back, so the bot doesn't sign them on duty for work they did days ago."""
        b = qa.get(bid)
        for uid in qa.jl(b["repro"]) if b is not None else []:
            user = self.bot.get_user(uid) or discord.Object(uid)
            try:
                points.award(user, "bug_confirmed", f"qabug:{bid}:{uid}", note=b["title"][:80],
                             at=time.time() - OLD_WORK)
            except Exception as err:  # noqa: BLE001 - Miles never stop the clean-up
                log.warning("rebuild: miles %s: %s", uid, err)

    def doubles(self, e: dict, iid: int) -> list[int]:
        out = []
        for bid in e["qa"] + e["also"]:
            b = qa.get(bid)
            if b is not None and b["dev_item"] and b["dev_item"] != iid:
                out.append(b["dev_item"])
        return _union(out)

    async def verify(self, e: dict, st: dict) -> None:
        r = dv.get(st["id"]) if st.get("id") else None
        if r is None:
            r = self.pick(e)
            if r is not None and r["status"] not in dv.OPEN:
                self.notes.append(f"{dv.code(r['id'])} is **{dv.STATUSES[r['status']]}** already: left as it is.")
                st["ok"] = True
                return self.save(e, st)
            if r is None:
                r, _ = dv.add(e["kind"], e["title"], e["body"], priority=e["priority"], public=False, merge=False,
                              area=e["area"], test=e["test"])
            st["id"] = r["id"]
            self.save(e, st)
        iid = st["id"]
        self.write(iid, e)
        if dv.get(iid)["status"] != "shipped":
            dv.set_status(iid, "shipped", None, "Looked fixed in the code on 11 Dec. QA checks it in the game.")
            db.run("UPDATE dev_items SET shipped_at=NULL, public=0 WHERE id=?", iid)   # not this week's fix
        retest.open_check(iid, self.place)
        if dv.get(iid)["thread_id"]:
            await self.dd.refresh_item(iid)
        await self.sort_qa(e, iid, "fixed", st)
        self.n["verify"] += 1
        st["ok"] = True
        self.save(e, st)

    async def close(self, e: dict, st: dict) -> None:
        done = st.setdefault("qa", [])
        for bid in e["qa"] + e["also"]:
            if bid in done:
                continue
            b = qa.get(bid)
            item = dv.get(b["dev_item"]) if b is not None and b["dev_item"] else None
            if b is None:
                self.notes.append(f"{qa.code(bid)} is not in the bot's list.")
            elif item is not None and item["status"] in dv.OPEN:
                self.notes.append(f"{qa.code(bid)} is on the Dev Desk as {dv.code(item['id'])}: left open.")
            elif b["state"] in qa.OPEN:
                qa.close(bid, e["why"][:300], None)
                await self.qc.refresh(bid)
                self.n["closed"] += 1
            done.append(bid)
            self.save(e, st)
        st["ok"] = True
        self.save(e, st)

    # ---------- the QA cards, the tickets, the pictures ----------
    async def add(self, e: dict, st: dict) -> None:
        """More reports of a bug or idea the board has already. Only what is new is added; a second run adds
        nothing twice."""
        src = _state(e["adds_to"]) if e["adds_to"] else {}
        if e["adds_to"] and not src.get("ok"):                   # its entry failed: that one writes the report
            raise RuntimeError(f"entry {e['adds_to']} is not done")   # again, so this line waits for it
        r = dv.get(st.get("id") or e["dev"] or src.get("id") or 0)
        for _ in range(5):                                       # merged since: the reports follow the bug
            if r is None or not r["merged_into"]:
                break
            r = dv.get(r["merged_into"])
        if r is None:
            self.notes.append(f"The item for **{e['adds_to'] or dv.code(e['dev'] or 0)}** was closed or is gone: "
                              "its older reports were not added.")
            st["ok"] = True
            return self.save(e, st)
        iid = r["id"]
        if st.get("id") != iid:                                  # how the item was before this entry touched it
            st.update(id=iid, had=dv.jl(r["tickets"]), reports0=r["reports"])
            self.save(e, st)
        ticks = _union(dv.jl(r["tickets"]), e["tickets"])
        more = e["reports"] or len([t for t in e["tickets"] if t not in st["had"]])
        body = with_line(r["body"], e["note"])
        if e["note"] and e["note"] not in body:
            self.notes.append(f"{dv.code(iid)}: the line about its older reports did not fit in the report.")
        db.run("UPDATE dev_items SET body=?, reporters=?, tickets=?, links=?, reports=?, updated=? WHERE id=?", body,
               json.dumps(_union(dv.jl(r["reporters"]), self.people(e))), json.dumps(ticks),
               json.dumps(_union(dv.jl(r["links"]), self.links(e))[:10]), st["reports0"] + more, db.now(), iid)
        if r["thread_id"]:
            await self.dd.refresh_item(iid)
        await self.link_tickets({**e, "kind": r["kind"]}, iid, st)
        await self.evidence(e, iid, st)
        self.n["added"] += 1
        st["ok"] = True
        self.save(e, st)

    async def sort_qa(self, e: dict, iid: int, state: str, st: dict) -> None:
        """The first QA bug stands for the item; reports of the same bug join it; `also` are other reports the same
        item covers. No vote, no message: the cards just show where the bug is now."""
        if not e["qa"] and not e["also"]:
            return
        done = st.setdefault("qa", [])
        main = e["qa"][0] if e["qa"] else None
        for bid in e["qa"][1:]:
            if bid in done:
                continue
            b = qa.get(bid)
            joined = b is not None and b["state"] == "dup" and b["dup_of"] == main    # by a run that was cut off
            why = None if joined else qa.join(bid, main, None)
            if why:
                self.notes.append(f"{qa.code(bid)} not merged into {qa.code(main)}: {why}")
            else:
                self.n["dups"] += 0 if joined else 1
                await self.qc.refresh(bid)
            done.append(bid)
            self.save(e, st)
        for bid in ([main] if main else []) + e["also"]:
            if bid in done:
                continue
            b = qa.get(bid)
            if b is None:
                self.notes.append(f"{qa.code(bid)} is not in the bot's list.")
            elif not qa.sort_out(bid, state, None, dev_item=iid, severity=e["priority"],
                                 why=f"clean-up of 11 Dec: {dv.code(iid)}"):
                self.notes.append(f"{qa.code(bid)} is **{qa.STATES[b['state']]}** already: left as it is.")
            else:
                if state == "devs":
                    self.pay(bid)                                # who reproduced it was right
                await self.qc.refresh(bid)
                self.n["qa"] += 1
            done.append(bid)
            self.save(e, st)

    async def link_tickets(self, e: dict, iid: int, st: dict) -> None:
        """An open ticket about a bug shows "with the developers" (its tags). The member is not told anything."""
        if e["kind"] not in ("bug", "purchase"):
            return
        for tid in e["tickets"]:
            t = _ticket(tid)
            if t is None or t["status"] == "closed":
                continue
            cur = db.kv_get(f"ticket_dev:{tid}")
            old = dv.get(cur) if isinstance(cur, int) and not isinstance(cur, bool) else None
            if old is not None and old["status"] in dv.OPEN:
                continue
            db.kv_set(f"ticket_dev:{tid}", iid)
            if self.tk is not None:
                try:
                    await self.tk.refresh(tid)
                except Exception as err:  # noqa: BLE001 - a ticket card is not worth failing the entry
                    log.warning("rebuild: ticket %s card: %s", tid, err)

    async def evidence(self, e: dict, iid: int, st: dict) -> None:
        r = dv.get(iid)
        if not r["thread_id"]:
            return
        done = st.setdefault("files", [])
        left = FILES_PER_ITEM - st.get("nfiles", 0)
        sources = []
        for bid in e["qa"] + e["also"]:
            b = qa.get(bid)
            if b is not None and b["thread_id"]:
                sources.append((f"qa:{bid}", b["thread_id"], qa.code(bid)))
        after = e.get("files_after") or 0                        # a report that got more pictures later: only those
        sources += [(f"th:{th}>{after}" if after else f"th:{th}", th,
                     "the same report, sent later" if after else "the first report") for th in e["files"]]
        for name, src, label in sources:
            if name in done or left <= 0:
                continue
            n = await self.copy(src, r["thread_id"], f"Evidence from {label}.", left,
                                after if name.startswith("th:") else 0)
            left -= n
            st["nfiles"] = st.get("nfiles", 0) + n
            done.append(name)
            self.save(e, st)
        for tid in e["tickets"]:                                 # a ticket this item did not have before
            name = f"ticket:{tid}"
            t = _ticket(tid)
            if name in done or left <= 0 or tid in st.get("had", []) or t is None:
                continue
            n = 0
            try:
                if t["status"] == "closed":                      # its post is gone: the bot kept the pictures
                    n = await self.stored(r["thread_id"], tid, left)
                else:
                    _said, shots = await self.dd.ticket_story(t)
                    n = await self.send(r["thread_id"], f"Evidence from ticket {tid:04d}.", shots, left)
            except Exception as err:  # noqa: BLE001 - pictures are extra: the entry itself is done
                log.warning("rebuild: ticket %s files: %s", tid, err)
            left -= n
            st["nfiles"] = st.get("nfiles", 0) + n
            done.append(name)
            self.save(e, st)

    async def copy(self, src: int, dst: int, text: str, cap: int, after: int = 0) -> int:
        """The pictures and clips of one post, sent again under a dev item (a link to a file dies after a day).
        `after` = only what was sent after that message."""
        try:
            a = self.bot.get_channel(src) or await self.bot.fetch_channel(src)
            shots = []
            async for m in a.history(limit=40, oldest_first=True, **({"after": discord.Object(id=after)} if after else {})):
                shots += [x for x in m.attachments if _media(x)]
            return await self.send(dst, text, shots, cap)
        except Exception as err:  # noqa: BLE001 - pictures are extra: the entry itself is done
            log.warning("rebuild: files %s -> %s: %s", src, dst, err)
            return 0

    async def send(self, dst: int, text: str, shots: list, cap: int) -> int:
        """Up to `cap` of these files under the dev item. A clip that is too big to send again is named, so nobody
        thinks the report had no evidence: it stays in the first report (the link on the card)."""
        from ..cogs.devdesk import SHOT_BYTES
        small = [x for x in shots if x.size <= SHOT_BYTES]
        big = len(shots) - len(small)
        files = await self.dd.shot_files(small[:cap])
        if big:
            text += (f" {big} more file{'s are' if big != 1 else ' is'} too big to copy: "
                     "open the first report from the links on the card.")
        if files or big:
            th = self.bot.get_channel(dst) or await self.bot.fetch_channel(dst)
            await th.send(text, allowed_mentions=NONE, **({"files": files} if files else {}))
        self.n["files"] += len(files)
        return len(files)

    async def stored(self, dst: int, tid: int, cap: int) -> int:
        """The pictures and clips of a closed ticket, from the bot's own store, under the dev item."""
        from .. import transcripts
        from ..cogs.devdesk import SHOT_BYTES, SHOTS_TOTAL
        files, total = [], 0
        for p in transcripts.files_of(tid):
            size = p.stat().st_size
            if len(files) >= cap or p.suffix.lower() not in MEDIA or size > SHOT_BYTES or total + size > SHOTS_TOTAL:
                continue
            files.append(discord.File(p, p.name.split("_", 1)[-1]))
            total += size
        if files:
            th = self.bot.get_channel(dst) or await self.bot.fetch_channel(dst)
            await th.send(f"Evidence from ticket {tid:04d} (closed).", files=files, allowed_mentions=NONE)
        self.n["files"] += len(files)
        return len(files)

    # ---------- the run ----------
    async def all(self) -> None:
        first = [e for e in self.items if e["mode"] in ("verify", "close")]
        rest = [e for e in self.items if e["mode"] == "open"]
        rest.sort(key=lambda e: -e["priority"])                  # P1 last = on top of the forum
        last = [e for e in self.items if e["mode"] == "add"]     # after the items they add to
        todo, again = first + rest + last, []
        for attempt in (1, 2):                                   # a hiccup of Discord gets one more try, a minute later
            again = []
            for e in todo:
                st = _state(e["key"])
                if st.get("ok"):
                    self.n["before"] += 1
                    continue
                try:
                    await getattr(self, e["mode"])(e, st)
                except Exception as err:  # noqa: BLE001 - one entry never stops the rest
                    log.exception("rebuild: entry %s", e["key"])
                    again.append((e, type(err).__name__))
                await asyncio.sleep(PAUSE)
            if not again or attempt == 2:
                break
            await asyncio.sleep(RETRY)
            todo = [e for e, _ in again]
        self.failed = [f"{e['key']} ({why})" for e, why in again]

    async def boards(self) -> None:
        for cog in (self.dd, self.rt):                           # the Dev Desk card and the test board redraw
            try:
                if cog is not None:
                    cog.mark()
            except Exception as err:  # noqa: BLE001 - a board is redrawn by its own loop anyway
                log.warning("rebuild: board: %s", err)
        news = self.bot.get_cog("News")
        if news is not None:
            try:
                await news.render_status()
            except Exception as err:  # noqa: BLE001
                log.warning("rebuild: status card: %s", err)

    def lines(self) -> list[str]:
        n = self.n
        if not (n["open"] or n["verify"] or n["closed"] or n["added"] or self.failed or self.notes):
            return [f"Dev Desk clean-up: nothing left to do ({n['before']} entries were done before)."]
        more = "more " if n["before"] else ""                     # a later run: only what it added itself
        if n["added"] and not (n["open"] or n["verify"] or n["closed"]):
            one = n["added"] == 1                                 # a run that only brought more reports
            out = [f"Dev Desk clean-up: **{n['added']}** item{'' if one else 's'} on the dev board got more reports "
                   f"about {'it' if one else 'them'} (tickets, people, pictures). Files copied: {n['files']}."]
        else:
            out = [f"Dev Desk clean-up: **{n['open']}** {more}items are on the dev board in New ({n['made']} new "
                   f"posts, {n['kept']} rewritten, {n['merged']} merged away). **{n['verify']}** {more}old reports "
                   f"that look fixed wait on the test board. **{n['closed']}** QA cards closed as not a bug. QA cards "
                   f"sorted: {n['qa']}, merged as the same bug: {n['dups']}. Files copied: {n['files']}."]
            if n["added"]:
                out.append(f"**{n['added']}** items got the older reports about them (tickets, people, pictures).")
        if n["before"]:
            out.append(f"{n['before']} entries were already done by an earlier run.")
        if self.failed:
            out.append("Not done (the next run tries again): " + ", ".join(self.failed[:20]))
        out += [f"- {x}" for x in list(dict.fromkeys(self.notes))[:14]]
        return out


async def run(bot, plan: dict) -> list[str]:
    data = load()
    if data is None:
        return ["Dev Desk clean-up: the list can't be opened (missing, or packed with another token). Nothing changed."]
    job = Run(bot, data)
    if job.dd is None or job.qc is None or job.guild is None:
        return ["Dev Desk clean-up: the Dev Desk or the QA desk isn't running. Nothing changed."]
    if not isinstance(channel(job.guild, "dev_board"), discord.ForumChannel):
        return ["Dev Desk clean-up: the dev board forum is missing. Nothing changed."]
    qa.tables()
    retest.tables()
    try:
        await job.dd.ensure_tags()
    except Exception as err:  # noqa: BLE001 - tags are nice to have
        log.warning("rebuild: tags: %s", err)
    await job.all()
    await job.boards()
    return job.lines()
