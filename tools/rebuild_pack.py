"""Packs the Dev Desk clean-up list into the encrypted file the bot reads (job `devdesk_rebuild`).

The clear text is private (players' reports, notes on the game's code) and lives in the git-ignored
`_local/rebuild/*.yaml`. This repository is public, so only the sealed file is committed:
`asbot/jobs/data/devdesk_rebuild.bin`, encrypted with a key made from the bot's own token (read from .env here,
from the environment on Railway; it is never printed).

    python tools/rebuild_pack.py            check the list, then write the sealed file
    python tools/rebuild_pack.py --check    only check it and print the summary
    python tools/rebuild_pack.py --show KEY print the report text of one entry
    python tools/rebuild_pack.py --dry      run the whole list against a throw-away copy of the bot (no Discord)

One entry (YAML):
    key      unique name of the entry (progress is kept per key, so never rename one that already ran)
    mode     open (dev board, New) | verify (looks fixed: QA test board) | close (not a bug: QA card closes)
             | add (more reports of an entry that is on the board: needs `adds_to`, and tickets, links or a note)
    kind     bug (default) | idea
    title, area, device, priority (1-4), public (shown to players as a known issue)
    what, steps, expect, more        what testers and developers read
    check, where, fix                the code check (developers only; testers never see these three)
    test                             how a tester checks the fix in the game
    dev / merge_dev                  the dev item this continues / dev items that are the same bug
    qa                               QA bug numbers: the first stands for the item, the rest are the same bug
    also / see_qa                    other QA bugs this item covers / QA bugs it is only a part of
    tickets / see_tickets            tickets about this bug / tickets only named in the text
    links, files, reports            extra links, posts to copy pictures from, how often it was asked
    why                              (close) the reason shown on the QA card
    adds_to / note                   (add) the key of the entry it adds to (or `dev`: the item) / one line for that item's report
    round (top of a file)            a later audit (2 = 17 Dec): it may rewrite an item an earlier round wrote
    files_after                      (add) a message id: only the pictures sent after it are copied from `files`
                                     (a report that is on the item already and got more pictures later)
                                     (never call a field `on`: YAML reads that word as true)
"""
from __future__ import annotations

import argparse
import asyncio
import importlib
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

import yaml  # noqa: E402

SRC = ROOT / "_local" / "rebuild"
QA_BUGS = range(1, 75)             # QA-1 .. QA-74 existed when the list was written: each needs a place
TEXT = ("what", "steps", "expect", "more", "check", "where", "fix")
KNOWN = {"key", "mode", "kind", "title", "area", "device", "priority", "public", "test", "dev", "merge_dev", "qa",
         "also", "see_qa", "tickets", "see_tickets", "links", "files", "files_after", "reports", "why", "adds_to",
         "note", *TEXT}


def read() -> dict:
    items, place = [], ""
    for f in sorted(SRC.glob("*.yaml")):
        doc = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        place = place or str(doc.get("place") or "")
        for e in doc.get("items") or []:
            e["_file"] = f.name
            e["_round"] = int(doc.get("round") or 1)    # a later audit may rewrite an item again
            items.append(e)
    return {"place": place, "items": items}


def body_of(e: dict) -> str:
    """The report as the dev card shows it. Everything from "Code check" on is for developers only
    (asbot/devboard.py DEV_FROM): testers never see it."""
    t = {k: str(e.get(k) or "").strip() for k in TEXT}
    lines = ["**The idea**" if e.get("kind") == "idea" else "**What happens**", t["what"]]
    if t["steps"]:
        lines += ["**Steps**", t["steps"]]
    if t["expect"]:
        lines.append(f"**Should happen:** {t['expect']}")
    if t["more"]:
        lines.append(f"**Also:** {t['more']}")
    said = [f"QA-{n}" for n in (e.get("qa") or []) + (e.get("also") or []) + (e.get("see_qa") or [])]
    ticks = [f"{n:04d}" for n in (e.get("tickets") or []) + (e.get("see_tickets") or [])]
    if ticks:
        said.append(("ticket " if len(ticks) == 1 else "tickets ") + ", ".join(ticks))
    if said:
        lines.append("**Reports:** " + ", ".join(said))
    if t["check"]:
        lines.append(f"**Code check (11 Dec):** {t['check']}")
    if t["where"]:
        lines.append(f"**Where in the code:** {t['where']}")
    if t["fix"]:
        lines.append(f"**Fix idea:** {t['fix']}")
    return "\n".join(lines)


def build(raw: dict) -> dict:
    out = []
    for e in raw["items"]:
        row = {k: e[k] for k in ("key", "mode", "kind", "title", "area", "device", "priority", "public", "dev",
                                 "merge_dev", "qa", "also", "see_qa", "tickets", "see_tickets", "links", "files",
                                 "files_after", "reports", "why", "adds_to", "note") if e.get(k) not in (None, "", [])}
        row["mode"] = e.get("mode") or "open"
        if row["mode"] not in ("close", "add"):
            row["body"] = body_of(e)
            row["test"] = str(e.get("test") or "").strip()
        out.append(row)
    return {"v": 1, "place": raw["place"], "items": out}


def check(raw: dict, data: dict) -> tuple[list[str], list[str]]:
    from asbot import devboard as dv
    from asbot.jobs import devdesk_rebuild as job
    bad, warn = [], []
    keys, qa_seen, devs = set(), {}, {}
    modes = {e.get("key"): e.get("mode") or "open" for e in raw["items"]}
    for e, row in zip(raw["items"], data["items"]):
        k = f"{e.get('_file')}:{e.get('key')}"
        for name in set(e) - KNOWN - {"_file", "_round"}:
            bad.append(f"{k}: unknown field {name}")
        if not e.get("key") or e["key"] in keys:
            bad.append(f"{k}: the key is missing or used twice")
        keys.add(e.get("key"))
        mode = row["mode"]
        if mode not in job.MODES:
            bad.append(f"{k}: mode {mode}")
        for n in (e.get("qa") or []) + (e.get("also") or []):
            if n in qa_seen:
                bad.append(f"{k}: QA-{n} is also in {qa_seen[n]}")
            qa_seen[n] = k
        if mode == "add":                # more reports of an entry: no title, no report of its own
            if not e.get("dev") and modes.get(e.get("adds_to")) not in ("open", "verify"):
                bad.append(f"{k}: adds_to {e.get('adds_to')!r} is not the key of an open or verify entry (or give dev)")
            if not (e.get("tickets") or e.get("links") or str(e.get("note") or "").strip()):
                bad.append(f"{k}: an add entry needs tickets, links or a note")
            if len(str(e.get("note") or "")) > 300:
                warn.append(f"{k}: the note has {len(e['note'])} characters (one line reads well)")
            for name in set(e) - {"key", "mode", "adds_to", "dev", "note", "tickets", "links", "files", "files_after",
                                  "reports", "_file", "_round"}:
                bad.append(f"{k}: an add entry has no {name}")
            continue
        for n in [e.get("dev")] + (e.get("merge_dev") or []):
            r = (e.get("_round") or 1, n)               # once per round: a later round rewrites it again
            if n and r in devs:
                bad.append(f"{k}: DEV-{n} is also in {devs[r]}")
            if n:
                devs[r] = k
        if mode == "close":
            if not e.get("qa") or not str(e.get("why") or "").strip():
                bad.append(f"{k}: a close entry needs qa and why")
            if len(str(e.get("why") or "")) > 200:
                warn.append(f"{k}: why is {len(e['why'])} characters (200 reads well on a card)")
            continue
        title = str(e.get("title") or "")
        if not title or not str(e.get("what") or "").strip():
            bad.append(f"{k}: title and what are needed")
        if len(title) > 90:
            warn.append(f"{k}: the title has {len(title)} characters (the post name cuts at about 90)")
        if title.endswith("."):
            warn.append(f"{k}: the title ends with a full stop")
        if e.get("area") not in dv.AREAS:
            bad.append(f"{k}: area {e.get('area')!r} (one of {', '.join(dv.AREAS)})")
        if e.get("device") and e["device"] not in dv.DEVICES:
            bad.append(f"{k}: device {e['device']!r}")
        if e.get("priority") not in (1, 2, 3, 4):
            bad.append(f"{k}: priority {e.get('priority')!r}")
        if (e.get("kind") or "bug") not in dv.KINDS:
            bad.append(f"{k}: kind {e.get('kind')!r}")
        if len(row["body"]) > 3000:
            bad.append(f"{k}: the report has {len(row['body'])} characters (3000 fit)")
        elif len(row["body"]) > 2500:
            warn.append(f"{k}: the report has {len(row['body'])} characters (the card shows about 2500)")
        if len(row["test"]) > 900:
            bad.append(f"{k}: the test steps have {len(row['test'])} characters (900 fit)")
        if not row["test"] and (e.get("kind") or "bug") != "idea":
            bad.append(f"{k}: a bug needs test steps")
        if mode == "verify" and not str(e.get("check") or "").strip():
            bad.append(f"{k}: a verify entry says why it looks fixed (check)")
        for word in ("—", "–"):
            if word in row["body"] or word in title or word in row["test"]:
                warn.append(f"{k}: a long dash in the text")
    missing = [n for n in QA_BUGS if n not in qa_seen]
    if missing:
        bad.append("QA bugs without a place: " + ", ".join(f"QA-{n}" for n in missing))
    return bad, warn


def summary(data: dict) -> str:
    rows = data["items"]
    out = [f"{len(rows)} entries. Place for the checks: {data['place']!r}"]
    for mode in ("open", "verify", "close", "add"):
        part = [r for r in rows if r["mode"] == mode]
        ideas = sum(1 for r in part if r.get("kind") == "idea")
        by_p = {p: sum(1 for r in part if r.get("priority") == p and r.get("kind") != "idea") for p in (1, 2, 3, 4)}
        line = f"  {mode:6} {len(part):3}"
        if mode in ("open", "verify"):
            line += f"   bugs P1 {by_p[1]}, P2 {by_p[2]}, P3 {by_p[3]}, P4 {by_p[4]}; ideas {ideas}"
        out.append(line)
    longest = sorted((r for r in rows if r.get("body")), key=lambda r: -len(r["body"]))[:3]
    out.append("  longest reports: " + ", ".join(f"{r['key']} {len(r['body'])}" for r in longest))
    return "\n".join(out)


def token() -> str:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    t = os.environ.get("DISCORD_TOKEN") or ""
    if not t:
        sys.exit("No DISCORD_TOKEN in .env: the list can't be sealed.")
    return t


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--show")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    if a.dry:                       # before anything of the bot is imported: the test world brings its own database
        world = importlib.import_module("tests.test_jobs")
    raw = read()
    if not raw["items"]:
        sys.exit(f"No entries in {SRC}")
    data = build(raw)
    bad, warn = check(raw, data)
    for w in warn:
        print("note:", w)
    for b in bad:
        print("WRONG:", b)
    print(summary(data))
    if bad:
        sys.exit(1)
    if a.show:
        for r in data["items"]:
            if r["key"] == a.show:
                print("\n" + r.get("title", "(close)") + "\n" + "-" * 60 + "\n" + r.get("body", r.get("why", "")))
                print("-" * 60 + "\nTest:\n" + r.get("test", ""))
        return
    if a.dry:
        print(asyncio.run(world.dry(data)))
        return
    if a.check:
        return
    from asbot.jobs import devdesk_rebuild as job
    job.DATA.parent.mkdir(exist_ok=True)
    job.DATA.write_bytes(job.seal(data, token()))
    back = job.load(job.DATA, token())
    assert back == data, "the sealed file does not read back the same"
    print(f"Sealed {len(data['items'])} entries into {job.DATA.relative_to(ROOT)} ({job.DATA.stat().st_size} bytes).")


if __name__ == "__main__":
    main()
