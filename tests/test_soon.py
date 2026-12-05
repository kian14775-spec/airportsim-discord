"""cards.soon: live boards redraw ~1.5 s after a change, a burst of changes = one redraw (Kian 2026-12-05)."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from asbot import cards, points  # noqa: E402


def test_burst_is_one_redraw():
    async def go():
        n = []

        async def redraw():
            n.append(1)
        for _ in range(5):
            cards.soon("t1", redraw, delay=0.05)
        await asyncio.sleep(0.15)
        return len(n)
    assert asyncio.run(go()) == 1


def test_change_during_redraw_queues_one_more():
    async def go():
        n = []

        async def redraw():
            n.append(1)
            if len(n) == 1:
                cards.soon("t2", redraw, delay=0.05)   # a change lands while the first redraw runs
            await asyncio.sleep(0.01)
        cards.soon("t2", redraw, delay=0.05)
        await asyncio.sleep(0.3)
        return len(n)
    assert asyncio.run(go()) == 2


def test_failing_redraw_never_raises_and_frees_the_key():
    async def go():
        async def boom():
            raise RuntimeError("discord down")
        cards.soon("t3", boom, delay=0.01)
        await asyncio.sleep(0.05)
        return "t3" in cards._soon_waiting
    assert asyncio.run(go()) is False


def test_no_loop_does_nothing():
    async def never():
        raise AssertionError
    cards.soon("t4", never)          # no running loop: silently skipped, the card's own loop catches up
    assert "t4" not in cards._soon_waiting


def test_duty_listeners_fire_and_a_bad_one_is_ignored():
    hits = []
    points.duty_listeners[:] = [lambda: 1 / 0, lambda: hits.append(1)]
    try:
        points._duty_changed()
    finally:
        points.duty_listeners.clear()
    assert hits == [1] and points.dirty


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
