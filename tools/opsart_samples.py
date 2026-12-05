"""Render the Staff HQ v3 pictures with made-up sample people (for the pitch and for checking the look).

    python tools/opsart_samples.py [out_dir]      default: docs/revamp/staff_hq_v3/
"""
from __future__ import annotations

import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from asbot import opsart as oa  # noqa: E402

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs" / "revamp" / "staff_hq_v3"
OUT.mkdir(parents=True, exist_ok=True)
rnd = random.Random(7)


def hours(a: int, b: int) -> list[int]:
    return [1 if (a <= h < b if a < b else h >= a or h < b) else 0 for h in range(24)]


PEOPLE = [  # name, team, rank, utc offset, usual block (UTC), last work h, week days
    ("Mia", "support", "Supervisor", 1, (15, 21), 0.2, 3), ("Leo", "support", "Senior", -5, (20, 2), 0.5, 3),
    ("Sam", "support", "Junior", 8, (9, 14), 30, 2), ("Ava", "support", "Trainee", 0, (16, 20), 140, 0),
    ("Noah", "qa", "Head", 2, (17, 22), 3, 4), ("Zoe", "qa", "Senior", -6, (22, 3), 9, 3),
    ("Kai", "qa", "Junior", 7, (10, 15), 260, 0), ("Eli", "content", "Junior", -8, (1, 5), 20, 1),
    ("Ivy", "content", "Senior", 3, (14, 19), 2, 3), ("Max", "dev", "Developer", 1, (12, 18), 1, 5),
]


def main() -> None:
    now = 14.55
    on = [oa.OnDuty("Mia", "support", "Supervisor", "15:33", 72, "Ticket 0041"),
          oa.OnDuty("Ivy", "content", "Senior", "17:33", 25, "Weekly clip brief"),
          oa.OnDuty("Max", "dev", "Developer", "15:33", 140, "DEV-14 Pushback tug stuck")]
    today = [0, 1, 1, 0, 0, 0, 0, 1, 1, 1, 2, 2, 2, 3, 3] + [0] * 9
    usual = [sum(hours(*p[4])[h] for p in PEOPLE) for h in range(24)]
    (OUT / "ops_center.png").write_bytes(oa.ops_center(oa.Ops(
        clock="14:33 UTC", now_hour=now, on=on, queue={"tickets": 4, "bugs": 2, "incidents": 1},
        first_reply_min=18, staff_total=len(PEOPLE), today=today, forecast=usual,
        on_spark=[1, 1, 0, 0, 0, 1, 1, 2, 2, 2, 3, 3], queue_spark=[3, 4, 6, 5, 7, 9, 8, 6, 5, 6, 7, 7], sample=True)))

    rows = []
    for name, team, rank, tz, block, last, wk in PEOPLE:
        loc = f"{int((14 + tz) % 24):02d}:33"
        status = "on" if name in ("Mia", "Ivy", "Max") else "leave" if name == "Kai" else "off"
        rows.append(oa.RosterRow(name, team, rank, loc, hours(*block), last, (wk, 3), status))
    (OUT / "roster.png").write_bytes(oa.roster(rows, now, sample=True))

    usual7 = [hours(15, 21) if d < 5 else hours(13, 19) for d in range(7)]
    actual = [[(rnd.choice([0, 20, 45, 60]) if usual7[d][h] and rnd.random() < .8 else
                (rnd.choice([0, 0, 15]) if rnd.random() < .1 else 0)) for h in range(24)] for d in range(7)]
    (OUT / "staff_card.png").write_bytes(oa.staff_card(oa.StaffCard(
        name="Mia", team="support", rank="Supervisor", staff_no="AS-0007", since="3 Nov 2026",
        manager="Noah (Head of Support)", local="15:33", tz="UTC+1", languages="English, Dutch",
        devices="PC, Mobile", week=(3, 3), streak=5, last_work_h=0.2, first_reply_min=12,
        usual=usual7, actual=actual, weeks8=[3, 4, 2, 3, 5, 3, 4, 3],
        mix=[("tickets", 34), ("reports", 6), ("appeals", 2), ("incidents", 1)], sample=True)))

    avg = [[round(max(0.0, usual[h] * rnd.uniform(.4, 1.1) - (0.6 if d in (1, 2) else 0)), 1) for h in range(24)]
           for d in range(7)]
    (OUT / "coverage.png").write_bytes(oa.coverage_map(avg, usual, sample=True))
    (OUT / "tower.png").write_bytes(oa.tower_status(oa.TowerState({1: 0, 2: 1, 3: 2}, 3, 4, 3, 12, 10, 2, 5), sample=True))
    (OUT / "dev_board.png").write_bytes(oa.dev_board({
        "New": [oa.DevCard("DEV-21", "Tug stops at the end and won't disconnect (B737, La Palma)", 1),
                oa.DevCard("DEV-22", "Check-in screen missing at PLQ", 2), oa.DevCard("DEV-23", "Mobile FPS drops at gates", 2)],
        "Planned": [oa.DevCard("DEV-14", "Pushback tug stuck after full pushback", 2)],
        "Doing": [oa.DevCard("DEV-9", "A320 braking too weak on landing", 2),
                  oa.DevCard("DEV-11", "Passengers sit on top of the plane when boarding", 3)],
        "Ready": []}, sample=True))
    print("wrote", ", ".join(p.name for p in sorted(OUT.glob("*.png"))), "->", OUT)


if __name__ == "__main__":
    main()
