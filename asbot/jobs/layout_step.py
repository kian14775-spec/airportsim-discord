"""Job `layout_step`: put one deploy's own layout changes into Staff HQ, and nothing else.

Why a job: the layout file gained #test-board (and area tags on #dev-board), and a timed plan can't press
`/layout apply`. The job builds the same plan that command shows and applies it ONLY when every change in it is on
the list below. Anything else in the plan (a hand edit somebody made, another layout change that waits) = it changes
nothing and says what it saw, so a person runs `/layout preview` and decides. Old values are saved to a backup first,
like `/layout apply` does. Safe to run twice: the second time there is nothing left to change.
"""
from __future__ import annotations

import logging

from ..layout import sync
from ..layout.discord_backend import DiscordBackend

log = logging.getLogger("asbot")
NEW_CHANNELS = {"test_board", "fix_log"}                   # channels this job may make
EDITS = {"dev_board": {"tags", "_type"}}         # channel key -> the only fields this job may change


def allowed(a) -> bool:
    """Is this one change of a layout plan the job's own?"""
    if a.op == "reorder":                        # the new channel takes its place in the list
        return True
    if a.op == "create_channel":
        return a.key in NEW_CHANNELS
    if a.op == "edit_channel":
        return a.key in EDITS and set(a.data) <= EDITS[a.key]
    return False


async def _boards(bot) -> None:
    """The cards that belong in the new channel move there now, not at the next restart."""
    rt = bot.get_cog("Retest")
    if rt is not None:
        await rt.post_board()
    dd = bot.get_cog("DevDesk")
    if dd is not None:
        dd.mark()                                # its guide links to #test-board
    fl = bot.get_cog("FixLog")
    if fl is not None:
        await fl.post_score()                    # the pinned score card of #fix-log


async def run(bot, plan: dict) -> list[str]:
    hq = bot.get_cog("HQ")
    g = hq.hq() if hq else None
    if g is None:
        return ["Layout step: Staff HQ isn't reachable. Nothing changed."]
    try:
        layout, p = sync.make_plan(g)
    except Exception as e:  # noqa: BLE001  (no layout file, a broken file)
        return [f"Layout step: can't read the layout ({e}). Nothing changed."]
    if p.errors:
        return ["Layout step: the layout file has errors. Nothing changed."] + [f"- {e}" for e in p.errors[:5]]
    changes = p.changes
    if not changes:
        out = ["Layout step: Staff HQ already matches the layout file."]
    else:
        other = [a for a in changes if not allowed(a)]
        if other:
            return (["Layout step: nothing changed. The layout plan holds more than this job's own changes, "
                     "so run `/layout preview` and `/layout apply` in Staff HQ yourself:"]
                    + [f"- {a.text}" for a in other[:8]])
        seen: list[str] = []
        await sync.run_plan(g.id, layout, p, DiscordBackend(g), log=seen.append)
        out = ["Layout step: done. " + "; ".join(a.text for a in changes)]
    try:
        await _boards(bot)
    except Exception as e:  # noqa: BLE001  (the card comes at the next refresh)
        log.warning("layout step, boards: %s", e)
        out.append(f"The board cards will follow by themselves ({type(e).__name__}).")
    return out
