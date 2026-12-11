"""Timed plans: things the bot does by itself, once, at a set time (config/planner.yaml). cogs/planner.py runs them.

Made for the Staff HQ test week (2026-12-10): seat the cast, swap seats on Sunday, post the part 2 brief, so Kian
has nothing to type. A plan:

    - id: tw1-cast                    # never reuse an id: a done id never runs again
      at: "2026-12-10T08:00:00Z"      # UTC. In the past = at the next start
      reason: Test week cast          # goes in the seat log
      seats:                          # in order, through the same code as /seat set and /seat remove, as the Director
        - {remove: 123, why: mistake}             # why: mistake / stepped / fired (fired = the 180-day wait)
        - {remove: 123, why: mistake, force: true}   # force = skip the permission check (the Director's own seat)
        - {set: 456, team: support, rank: supervisor}
      posts:
        - {channel: 789, pin: true, text: "..."}  # people mentioned in the text are pinged
      jobs: [bug_export]                          # one-off jobs (asbot/jobs/): read or tidy live data, once

Done ids live in kv (`plan:<id>`), so a restart or a redeploy never repeats a plan.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import yaml

from . import db

FILE = Path(__file__).resolve().parents[1] / "config" / "planner.yaml"


def load(path: Path | None = None) -> list[dict]:
    p = path or FILE
    if not p.exists():
        return []
    return [x for x in ((yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("plans") or []) if x.get("id")]


def when(plan: dict) -> float:
    """The plan's time as a UTC timestamp. YAML may hand us a datetime already; no time zone = UTC."""
    at = plan.get("at")
    if not isinstance(at, datetime):
        at = datetime.fromisoformat(str(at).strip().replace("Z", "+00:00"))
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return at.timestamp()


def done(pid: str) -> bool:
    return bool(db.kv_get(f"plan:{pid}"))


def mark(pid: str, lines: list[str]) -> None:
    db.kv_set(f"plan:{pid}", {"at": db.now(), "result": [str(x)[:300] for x in lines]})


def due(now: float, plans: list[dict] | None = None) -> list[dict]:
    """Plans whose time has come and that never ran, oldest first."""
    todo = [p for p in (load() if plans is None else plans) if not done(p["id"]) and when(p) <= now]
    return sorted(todo, key=when)


def check(plans: list[dict]) -> list[str]:
    """Problems in the file (shown by the test, so a typo never reaches the bot)."""
    from .crew import LEVEL
    bad, seen = [], set()
    for p in plans:
        pid = p["id"]
        if pid in seen:
            bad.append(f"{pid}: id used twice")
        seen.add(pid)
        try:
            when(p)
        except (TypeError, ValueError):
            bad.append(f"{pid}: can't read the time {p.get('at')!r}")
        for st in p.get("seats") or []:
            if "remove" in st:
                if st.get("why", "mistake") not in ("mistake", "stepped", "fired"):
                    bad.append(f"{pid}: unknown why {st.get('why')!r}")
            elif "set" in st:
                rank, team = st.get("rank"), st.get("team")
                if rank not in LEVEL:
                    bad.append(f"{pid}: unknown rank {rank!r}")
                elif (rank == "ops") == bool(team):
                    bad.append(f"{pid}: {rank} with team {team!r}")
                elif team and team not in ("qa", "support", "media"):
                    bad.append(f"{pid}: unknown team {team!r}")
            else:
                bad.append(f"{pid}: a seat step needs set or remove")
        for st in p.get("training") or []:
            if not str(st.get("user") or "").isdigit():
                bad.append(f"{pid}: a training step needs user")
            if set(st) - {"user", "checks", "sign"}:
                bad.append(f"{pid}: unknown training keys {sorted(set(st) - {'user', 'checks', 'sign'})}")
        for st in p.get("apply") or []:
            if not str(st.get("user") or "").isdigit() or st.get("team") not in ("qa", "support", "media"):
                bad.append(f"{pid}: an apply step needs user and team (qa / support / media)")
        for iid in p.get("dev_back") or []:
            if not str(iid).isdigit():
                bad.append(f"{pid}: dev_back needs dev item numbers (7 for DEV-7)")
        for name in p.get("jobs") or []:
            from . import jobs
            if not jobs.known(name):
                bad.append(f"{pid}: unknown job {name!r} (asbot/jobs/__init__.py lists them)")
        for post in p.get("posts") or []:
            text = str(post.get("text") or "")
            if not post.get("channel") or not text.strip():
                bad.append(f"{pid}: a post needs channel and text")
            elif len(text.strip()) > 2000:
                bad.append(f"{pid}: a post is {len(text.strip())} characters (Discord's limit is 2000)")
    return bad
