"""Staff profile (Staff HQ v3): usual days, usual hours, languages, devices. The time zone lives on the seat
(crew.tz_min). Set from #start-here or My Desk with 5 private menus, 2 minutes, no typing.
Private: the person, their chain and Kian (cogs/desk.can_see). Feeds the Ops Center forecast, the coverage map,
the roster and the staff file pictures (asbot/opsdata.py). Kids' privacy: no real names, ages or countries."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from . import crew, db

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
BLOCKS = [(0, 4, "Night"), (4, 8, "Early morning"), (8, 12, "Morning"), (12, 16, "Afternoon"),
          (16, 20, "Evening"), (20, 24, "Late evening")]
LANGS = ["English", "Spanish", "Portuguese", "French", "German", "Dutch", "Italian", "Polish", "Turkish", "Russian",
         "Arabic", "Filipino", "Indonesian", "Malay", "Vietnamese", "Thai", "Chinese", "Japanese", "Korean", "Hindi",
         "Afrikaans", "Swedish", "Other"]
DEVICES = ["PC", "Mobile", "Tablet", "Console", "VR"]
# 25 offsets (a menu holds 25). Rare ones (+3:30, +4:30, +5:45, +6:30, +9:30, -3:30) use Time zone on My Desk.
TZ_CHOICES = sorted([m * 60 for m in range(-10, 13)] + [330, 780])     # UTC-10 .. UTC+12, +5:30, +13
FIELDS = ("days", "hours", "langs", "devices")

SCHEMA = """CREATE TABLE IF NOT EXISTS hq_profile (user_id INTEGER PRIMARY KEY, days TEXT NOT NULL DEFAULT '[]',
    hours TEXT NOT NULL DEFAULT '[]', langs TEXT NOT NULL DEFAULT '[]', devices TEXT NOT NULL DEFAULT '[]',
    updated REAL)"""
_ready = False


def tables() -> None:
    global _ready
    if not _ready:
        db.conn().executescript(SCHEMA + ";")
        crew.tables()
        _ready = True


def get(uid: int) -> dict:
    tables()
    r = db.one("SELECT * FROM hq_profile WHERE user_id=?", uid)
    out = {f: (json.loads(r[f]) if r else []) for f in FIELDS}
    out["updated"] = r["updated"] if r else None
    return out


def _clean(field: str, values) -> list:
    if field == "days":
        return sorted({int(v) for v in values if 0 <= int(v) <= 6})
    if field == "hours":
        return sorted({int(v) for v in values if 0 <= int(v) < len(BLOCKS)})
    allowed = LANGS if field == "langs" else DEVICES
    return [v for v in allowed if v in set(values)]


def set_field(uid: int, field: str, values) -> list:
    if field not in FIELDS:
        raise ValueError(field)
    tables()
    vals = _clean(field, values)
    db.run("INSERT OR IGNORE INTO hq_profile(user_id) VALUES(?)", uid)
    db.run(f"UPDATE hq_profile SET {field}=?, updated=? WHERE user_id=?", json.dumps(vals), db.now(), uid)
    return vals


def tz_set(uid: int) -> bool:
    return bool(db.kv_get(f"tz_set:{uid}"))


def set_tz(uid: int, mins: int) -> bool:
    s = crew.get(uid)
    if not s:
        return False
    s.tz_min = int(mins)
    crew.save(s)
    db.kv_set(f"tz_set:{uid}", 1)      # also training check 1
    return True


def filled(uid: int) -> bool:
    """Done = time zone + usual hours. Days, languages and devices are nice to have."""
    return tz_set(uid) and bool(get(uid)["hours"])


def usual_week(uid: int, tz_min: int, prof: dict | None = None) -> list[list[int]]:
    """7 x 24 flags in UTC (Monday first): 1 = usually on then. All zeros = they haven't said."""
    prof = prof or get(uid)
    days, hours = set(prof["days"]) or set(range(7)), prof["hours"]
    out = [[0] * 24 for _ in range(7)]
    if not hours:
        return out
    local_on = {h for b in hours for h in range(BLOCKS[b][0], BLOCKS[b][1])}
    base = datetime(2026, 1, 5, tzinfo=timezone.utc)          # a Monday
    for d in range(7):
        for h in range(24):
            loc = base + timedelta(days=d, hours=h, minutes=tz_min)
            if loc.weekday() in days and loc.hour in local_on:
                out[d][h] = 1
    return out


def usual_today(uid: int, tz_min: int, now: float, prof: dict | None = None) -> list[int]:
    return usual_week(uid, tz_min, prof)[datetime.fromtimestamp(now, timezone.utc).weekday()]


def block_label(i: int) -> str:
    a, b, name = BLOCKS[i]
    return f"{name} {a:02d}:00-{b % 24:02d}:00"


def summary(uid: int) -> list[tuple[str, str]]:
    """What My Desk / the profile card shows: (label, value)."""
    p, s = get(uid), crew.get(uid)
    tz = crew.tz_text(s.tz_min) if s and tz_set(uid) else "not set"
    days = ", ".join(DAYS[d] for d in p["days"]) if p["days"] else "not set"
    if len(p["days"]) == 7:
        days = "every day"
    hours = ", ".join(block_label(b) for b in p["hours"]) if p["hours"] else "not set"
    return [("Time zone", tz), ("Usual days", days), ("Usual hours (your time)", hours),
            ("Languages", ", ".join(p["langs"]) or "not set"), ("Plays on", ", ".join(p["devices"]) or "not set")]
