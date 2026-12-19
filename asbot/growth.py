"""The way up, from Staff to Senior (the rules; cogs/growth.py does the Discord side).

    30 days as Staff, 20 finished tasks, no warning in 60 days  ->  **Become a Senior** shows up on My Desk
    The test: 5 old cases, some of them were wrong. Find every wrong one (one good case sent back too much is fine).
    Not found? Try again a week later, with other cases.
    Found them? Kian or Dalz signs. "Not yet" = asked again after 4 weeks.
Trainee to Staff is the training (asbot/training.py). A Head is picked by Kian and signed by Dalz.
The cases come from real work: signed and it stayed right, or sent back with a reason. A department that has too few
of those uses the ones its Head wrote in Team Settings (they never sit in this public code).
"""
from __future__ import annotations

import random
from dataclasses import dataclass

from . import crew, db, signoff

SIGNED, BACK = "sign", "back"
KIND_WORD = {"fix": "A tested fix", "answer": "A Help Center answer", "post": "A post", "timeout": "A long time-out"}


def settings() -> dict:
    from .core import cfg
    g = (cfg().get("hq") or {}).get("growth") or {}
    return {"days": 30, "tasks": 20, "clean_days": 60, "cases": 5, "again_days": 7, "not_yet_days": 28, **g}


@dataclass(frozen=True)
class Path:
    days: int
    need_days: int
    tasks: int
    need_tasks: int
    clean: bool                    # no warning in the last 60 days

    @property
    def open(self) -> bool:
        return self.days >= self.need_days and self.tasks >= self.need_tasks and self.clean


def rank_since(uid: int) -> float:
    """When they got the rank they have now."""
    from . import training
    at = db.kv_get(f"rank_since:{uid}")
    if at:
        return float(at)
    r = training.get(uid)
    s = crew.get(uid)
    ended = r["ended"] if r is not None and r["state"] == "done" else None
    return float(ended or (s.since if s else db.now()))


def set_rank_since(uid: int, at: float | None = None) -> None:
    db.kv_set(f"rank_since:{uid}", at or db.now())


def senior_path(uid: int, now: float | None = None) -> Path:
    st = settings()
    now = now or db.now()
    since = rank_since(uid)
    return Path(max(0, int((now - since) // 86400)), st["days"], crew.finished(uid, since, now + 1), st["tasks"],
                not crew.warned_since(uid, now - st["clean_days"] * 86400))


# ---------------------------------------------------------------- the test
def test_of(uid: int) -> dict:
    return db.kv_get(f"pen:{uid}") or {}


def _save(uid: int, **changes) -> dict:
    t = {**test_of(uid), **changes}
    db.kv_set(f"pen:{uid}", t)
    return t


def can_try(uid: int, now: float | None = None) -> bool:
    """Is it time to show **Become a Senior**?"""
    now = now or db.now()
    s = crew.get(uid)
    if s is None or s.status != "active" or s.rank != "junior" or not s.team:
        return False
    t = test_of(uid)
    if t.get("wait_until", 0) > now or signoff.open_for("new_senior", f"new_senior:{uid}") is not None:
        return False
    return senior_path(uid, now).open


def all_cases(team: str, uid: int) -> list[dict]:
    """Old cases for this department: {"title", "body", "right": sign/back, "why"}. Never this person's own work."""
    from . import teamset
    out = []
    for r in signoff.pen_cases(team, 60):
        if uid in (r["maker"], r["signer"]):
            continue
        bad = r["state"] == "back" or r["wrong"]
        why = r["reason"] if r["state"] == "back" and r["reason"] else "It came back later." if r["wrong"] else "It was right."
        out.append({"title": f"{KIND_WORD.get(r['kind'], 'Work')}: {r['title']}"[:120], "body": r["body"][:700],
                    "right": BACK if bad else SIGNED, "why": why[:300]})
    if len(out) < 12:
        out += [c for c in (teamset.get(team, "pen") or {}).get("cases") or [] if c.get("body")]
    return out


def start_test(uid: int, now: float | None = None, seed: int | None = None) -> dict | None:
    """Five cases, at least 2 wrong and 2 right ones, others than last time when there are enough. None = too few."""
    now = now or db.now()
    old = test_of(uid)
    if old.get("cases") and len(old.get("answers", [])) < len(old["cases"]):
        return old                                              # go on where they stopped
    s = crew.get(uid)
    n = settings()["cases"]
    rnd = random.Random(seed if seed is not None else f"{uid}:{int(now)}")
    used = set(old.get("used", []))
    pool = all_cases(s.team, uid) if s else []
    rnd.shuffle(pool)
    pool.sort(key=lambda c: c["title"] + c["body"][:40] in used)
    bad, good = [c for c in pool if c["right"] == BACK], [c for c in pool if c["right"] == SIGNED]
    if len(bad) < 2 or len(good) < 2 or len(bad) + len(good) < n:
        return None
    wrong = rnd.choice([2, 3]) if len(bad) >= 3 and len(good) >= 3 else 2 if len(good) >= n - 2 else n - 2
    cases = bad[:wrong] + good[:n - wrong]
    rnd.shuffle(cases)
    used = list(used | {c["title"] + c["body"][:40] for c in cases})[-60:]
    return _save(uid, cases=cases, answers=[], used=used, at=now, passed=None)


def answer(uid: int, i: int, what: str) -> dict:
    """Their answer to case number i (0 = the first). A press on an old card changes nothing."""
    t = test_of(uid)
    if not t.get("cases") or len(t.get("answers", [])) != i or i >= len(t["cases"]) or what not in (SIGNED, BACK):
        return t
    return _save(uid, answers=t["answers"] + [what])


def result(t: dict) -> tuple[int, int, int]:
    """(wrong cases found, wrong cases in it, good ones sent back)."""
    pairs = list(zip(t.get("cases", []), t.get("answers", [])))
    bad = [a for c, a in pairs if c["right"] == BACK]
    return sum(1 for a in bad if a == BACK), len(bad), sum(1 for c, a in pairs if c["right"] == SIGNED and a == BACK)


def finish_test(uid: int, now: float | None = None) -> bool:
    """All five answered. True = passed. Not passed: again in a week."""
    now = now or db.now()
    t = test_of(uid)
    found, bad, over = result(t)
    ok = bool(t.get("cases")) and len(t.get("answers", [])) == len(t["cases"]) and found == bad and over <= 1
    _save(uid, passed=ok, done=now, wait_until=0 if ok else now + settings()["again_days"] * 86400)
    return ok


def not_yet(uid: int, now: float | None = None) -> None:
    """Kian or Dalz said: not yet."""
    _save(uid, passed=None, cases=[], answers=[], wait_until=(now or db.now()) + settings()["not_yet_days"] * 86400)


def record(uid: int, now: float | None = None) -> str:
    """Their numbers in words, for whoever signs."""
    p = senior_path(uid, now)
    return f"{p.days} days as Staff.\n{p.tasks} finished tasks.\nNo warning in {settings()['clean_days']} days."
