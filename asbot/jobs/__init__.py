"""One-off jobs: bigger things the bot does once, started by a timed plan (config/planner.yaml, step `jobs:`).

`railway ssh` is blocked, so a job is the way to read or tidy live data that only the bot can reach (the SQLite file
on the Railway volume, closed tickets, forum posts). A plan runs once, so a job runs once:

    - id: bug-export-1
      at: "2026-12-11T00:00:00Z"
      reason: why
      jobs: [bug_export]

A job is `async def run(bot, plan) -> list[str]` in its own module here. Its lines land in #staff-actions with the
plan's result. Rules for a job: safe to run twice (it keeps its own progress in kv), never pings anyone, and one
failing step never stops the rest. Add the name below; tests/test_planner.py checks every plan uses a known name.
"""
from __future__ import annotations

import importlib

JOBS = {
    "bug_export": "asbot.jobs.bug_export",                  # read-only: tickets + dev items + QA bugs as one file
    "bug_export_cleanup": "asbot.jobs.bug_export:cleanup",  # deletes that file's private thread again
    "layout_step": "asbot.jobs.layout_step",                # #test-board + the dev board's tags, only if nothing else waits
    "devdesk_rebuild": "asbot.jobs.devdesk_rebuild",        # the clean-up of 11 Dec: every report where it belongs
    "ideas_cleanup": "asbot.jobs.ideas_cleanup",            # #ideas is for ideas only: its old bug reports + the Bug tag go
    "staff_hq": "asbot.jobs.staff_hq",                      # the new Staff HQ: layout, role names, cards, Kian's launch card
}


def known(name: str) -> bool:
    return str(name) in JOBS


async def run(bot, name: str, plan: dict) -> list[str]:
    target = JOBS[str(name)]
    module, _, fn = target.partition(":")
    lines = await getattr(importlib.import_module(module), fn or "run")(bot, plan)
    return [str(x) for x in (lines if isinstance(lines, (list, tuple)) else [lines]) if x]
