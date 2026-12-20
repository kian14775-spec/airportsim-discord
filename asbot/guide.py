"""The next step for everybody on staff (the rules; cogs/desk.py shows it as one card with one button: **Start**).

Nobody has to know how staff works. The bot looks at who you are and what waits, and shows one thing to do. You do it,
and it shows the next. This is the order:
    1  you are paused: write your side             6  something of yours was sent back, or you started it
    2  your setup isn't finished                   7  Trainee: the next step of your training
    3  you are away: I'm back                      8  Senior and Head: your Trainee, forms to read, people
    4  a player waits: for your name, your answer, 9  the best task of your department, then the others
       or for you to look at what they reported
    5  somebody on staff waits for your answer or your name (an emergency always comes first)
Nothing left = "All good". `steps()` gives them all, the first one is the next step, the rest is under **Something else**.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

from . import crew, db, growth, missions, names, signoff, teamset, training


@dataclass(frozen=True)
class Step:
    key: str                       # what sort of step: "sign", "fix", "watch"
    title: str                     # an order in 2 to 5 words: "Test these fixes"
    why: str = ""                  # one line
    act: str = "task"              # what the button does (cogs/desk.py `go`)
    arg: str = "-"
    button: str = "Start"
    minutes: int = 0


def short(text: str, n: int = 90) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def day(now: float) -> str:
    return crew._day(now)


def bosses() -> list[int]:
    """Kian, and the Founders."""
    from .core import cfg
    hq = cfg().get("hq") or {}
    return list(dict.fromkeys([int(x) for x in (hq.get("director") or []) + (hq.get("founders") or [])]))


# ---------------------------------------------------------------- each part
def _sign(uid: int, now: float, player: bool) -> list[Step]:
    """What waits for this person's name. `player` = only what somebody outside staff waits for."""
    rows = signoff.queue(uid, now=now)
    waits = [r for r in rows if signoff.KINDS[r["kind"]].player]
    mine = waits if player else [] if waits else rows
    if not mine:
        return []
    first = signoff.group(mine)
    k = signoff.KINDS[first[0]["kind"]]
    n = len(rows)
    what = signoff.data(first[0]).get("what") or k.what
    title = f"Sign {n} things" if n > 1 else f"Sign: {what[:1].lower()}{what[1:]}" if k.yes == "Sign" and not what.endswith("?") else what
    who = names.plain(first[0]["maker"]) if first[0]["maker"] else ""
    one = first[0]["title"].rstrip(".")
    asks = one[-1:] in "?!"                          # "How do I get a refund? From Amy."
    if who and who not in one:
        one += f" From {who}." if asks else f", from {who}."
    elif not asks:
        one += "."
    if who and first[0]["title"] in {t.name for t in missions.TASKS.values()}:
        one = f"From {who}."
    why = ("A player waits for this. " if waits else "") + (f"First: {k.what[:1].lower()}{k.what[1:]}. {short(one)}" if n > 1 else short(one))
    return [Step("sign", title, why, "sign")]


def _again(uid: int) -> list[Step]:
    out = []
    for r in signoff.came_back(uid):
        why = f"{names.plain(r['signer'])} says: {short(r['reason'], 140)}" if r["reason"] else "It came back to you."
        what = r["title"].removeprefix("New answer: ").removeprefix("Changed answer: ")
        out.append(Step("again", f"Do it again: {short(what, 60)}", why, "again", str(r["id"])))
    return out


def _more(uid: int) -> list[Step]:
    """A bug this person found, and two testers couldn't make it happen."""
    from . import qa
    return [Step("more", "Say more about your bug", f"{short(r['title'], 70).rstrip('.')}. Two testers couldn't make it happen.",
                 "bugmore", str(r["id"])) for r in qa.asks(uid)[:1]]


def _tickets(uid: int) -> list[Step]:
    """A ticket this person has, and the player wrote last. Kian and Dalz: also the private ones nobody took."""
    s, boss = crew.get(uid), uid in bosses()
    if not boss and (not s or s.team != "support"):
        return []
    out = [Step("ticket", f"Ticket {t['id']:04d}", (db.kv_get(f"tcard:{t['id']}") or {}).get("todo") or
                "The player waits for your answer.", "ticket", str(t["id"]), "Go on")
           for t in missions.my_tickets(uid)[:1]]
    if boss:
        out += [] if uid not in signoff.bosses() else [Step("private", "Read a private ticket", "Only Kian and Dalz can see it.", "private", str(t["id"]))
                for t in missions.private_waiting()[:1]]
    return out


def _alarms(uid: int) -> list[Step]:
    from . import asks
    return [Step("alarm", "Emergency", short(r["text"], 140), "alarm", str(r["id"]), "Open it") for r in asks.alarms(uid)[:2]]


def _asked(uid: int) -> list[Step]:
    """Somebody pressed Ask for help and picked this person."""
    from . import asks
    return [Step("asked", f"{names.plain(r['from_id'])} asks you something", short(r["text"], 140), "answer", str(r["id"]), "Answer")
            for r in asks.waiting_on(uid)[:3]]


def _cases(uid: int, now: float, serious: bool) -> list[Step]:
    """The safety desk: what a member reported, and what the bot stopped."""
    from . import tower as tw
    boss = uid in bosses()
    if tw.frozen(uid, now):
        return []
    out = []
    for inc in tw.on_desk(uid, crew.all_seats(), boss, now):
        if (inc["sev"] <= 2) is not serious:
            continue
        mine = inc["status"] == "claimed"
        out.append(Step("case", tw.TODO[inc["kind"]][0], "You took this one." if mine else "This is urgent." if serious else
                        "A member waits for you to look.", "case", str(inc["id"]), "Go on" if mine else "Start", 2))
    return out[:3]


def _held(uid: int) -> list[Step]:
    """Started and not handed in."""
    out = []
    s = crew.get(uid)
    if s and s.team == "qa":
        from . import retest
        n = sum(1 for c, _ in retest.held(uid) if c["state"] == "wait")
        if n:
            out.append(Step("fix", f"Test {n} fixes" if n > 1 else "Test a fix", "You started this one.", "task", "fix|",
                            "Go on"))
    for r in missions.held(uid):
        out.append(Step(r["kind"], r["title"], "You started this one.", "hold", str(r["id"]), "Go on"))
    return out


TRAIN = {"read": ("Read your pages", "A few short pages. Then you know how it works.", 5),
         "watch": ("Watch your buddy do a task", "The easiest way to learn it.", 15),
         "steps": ("", "One of the last steps of your training.", 20),
         "quiz": ("Take the quiz", "A few questions about what you read. You can try again.", 5)}


def _test_game(uid: int) -> list[Step]:
    """Quality Assurance: what has to happen before they can open the test game."""
    from . import retest
    s = crew.get(uid)
    if not s or s.team != "qa" or retest.door(uid) != "link":
        return []
    return [Step("roblox", "Link your Roblox", "The fixes are in our test game. We need your Roblox name to let you in.", "roblox", minutes=1)]


def _test_link(uid: int) -> list[Step]:
    """Kian and Dalz: testers have no button to the test game before one of them pastes its link. Once."""
    from . import retest
    if uid not in signoff.bosses() or retest.game_link("test game") or not any(retest.where(i, c) == "test game" for c, i in retest.waiting()):
        return []
    return [Step("testlink", "Paste the link of the test game", "Then every tester has a button that opens it. You do this once.", "testlink",
                 button="Paste it", minutes=1)]


def _training(uid: int, now: float) -> list[Step]:
    r = training.running(uid)
    if r is None:
        return []
    nxt = training.next_part(r)
    if nxt is None:
        return []                                  # all handed in: a normal task keeps them busy
    part, have, need = nxt
    if part == "solo":
        jobs = _jobs(uid, now)
        if not jobs:
            return []
        who = signoff.looks(missions.signed_as(jobs[0].key), uid, r["team"], r["buddy_id"])
        return [replace(jobs[0], why=f"Task {have + 1} of your first {need}. {who} looks at it.")]
    title, why, mins = TRAIN[part]
    if part == "steps":
        i = training.next_step(r)
        title = short(training.steps_of(r)[i], 100) if i is not None else ""
    if part == "watch":
        title = (title if r["buddy_id"] else "Watch somebody do a task") + (f" ({have + 1} of {need})" if need > 1 else "")
    return [Step(part, title, why, "train", part, minutes=mins)]


def _jobs(uid: int, now: float) -> list[Step]:
    return [Step(j.task, j.title or j.t.name, j.t.why, "task", f"{j.task}|{j.ref}", minutes=j.t.minutes)
            for j in missions.jobs(uid, now)]


def _people(uid: int, now: float) -> list[Step]:
    """Seniors and Heads: the people around them."""
    out = []
    s = crew.get(uid)
    boss = uid in bosses()
    if not boss and not (s and s.status == "active" and s.rank in ("senior", "supervisor", "head")):
        return out
    from . import hiring, quiet
    n, rid = hiring.to_read(uid)
    if n:
        out.append(Step("forms", f"Read {n} form{'' if n == 1 else 's'}", "Someone wants to join. They hear from us within "
                        "7 days.", "forms", str(rid), minutes=2 * n))
    n, rid, what = hiring.to_decide(uid, now)
    if n:
        title, why = {"pick": ("Who gets the try-out?", "Every form is read. The best ones get 3 small tasks."),
                      "answers": (f"Read {n} try-out{'' if n == 1 else 's'}", "Then press **Hire** or **Not this time**."),
                      "rest": (f"Answer the other {n}" if n > 1 else "Answer the last one",
                               "One press. They all get a kind message.")}[what]
        out.append(Step("decide", title, why, "decide", str(rid), minutes=5 * n if what == "answers" else 1))
    for who in quiet.to_ask(uid, now):
        out.append(Step("ask", f"Ask {names.plain(who)} how they are",
                        "They missed 2 weeks. One kind message is enough.", "ask", str(who)))
    for r in training.trainees_of(uid):
        nxt = training.next_part(r)
        if nxt and nxt[0] == "watch" and not db.kv_get(f"buddy_said:{uid}:{r['user_id']}:{nxt[1]}"):
            out.append(Step("show", f"Show {names.plain(r['user_id'])} a task",
                            "You are their buddy. They watch you do one, so they can do it too.", "show", str(r["user_id"])))
    return out


def _senior(uid: int, now: float) -> list[Step]:
    """Staff with enough days and tasks: the test to become Senior."""
    if not growth.can_try(uid, now):
        return []
    return [Step("pen", "Become a Senior", "You have the days and the tasks. Find the mistakes in 5 old cases.", "pen",
                 minutes=10)]


def _launch(uid: int) -> list[Step]:
    """Kian and Dalz, until one of them presses it: the new team isn't open yet. And the one setting that is left after it."""
    from . import launch
    from .core import launched
    if uid not in signoff.bosses():
        return []
    if launch.halfway():
        return [Step("launch", "Finish the launch", "One step didn't work. Press Launch once more, it only does what's left.", "launch")]
    if launch.by_hand():
        return [Step("launch", "One setting is left", "Only you two can change it. It takes a minute.", "launch")]
    if launched():
        return []
    return [Step("launch", "Open the new staff team", "Staff HQ is ready. Nobody can apply before you press Launch.", "launch", button="Launch day")]


def _devs(uid: int) -> list[Step]:
    from .core import cfg
    if uid not in [int(x) for x in (cfg().get("hq") or {}).get("devs") or []]:
        return []
    from . import devboard as dv
    r = dv.next_up(uid)
    if r is None or not r["thread_id"]:
        return []
    return [Step("dev", "Fix the next bug", short(f"{dv.code(r['id'])} {r['title']}"), "dev", str(r["id"]), "Show me")]


# ---------------------------------------------------------------- all together
def steps(uid: int, now: float | None = None) -> list[Step]:
    """Everything this person can do now. The first one is the next step."""
    from . import mentor
    now = now or db.now()
    s = crew.get(uid)
    active = bool(s and s.status == "active")
    boss = uid in bosses() or uid in signoff.bosses()
    if s and s.status == "paused":
        if any(signoff.data(r).get("side") for r in signoff.waiting() if r["about"] == uid and r["kind"] == "paused"):
            return [Step("side", "Kian or Dalz reads it now", "You wrote your side. You get a DM when they decided.", "side",
                         button="Change my words")]
        return [Step("side", "Write your side", "You are paused. Kian and Dalz read both sides, then they decide.", "side",
                     button="Write it")]
    if not (active or boss):
        return []
    about = next((r for r in signoff.waiting() if r["about"] == uid and r["kind"] in ("warning", "removal")
                  and not signoff.data(r).get("side")), None)
    if about is not None:
        return [Step("side", "Write your side", "Somebody asked for a decision about you. Your words are read first.", "side",
                     button="Write it")]
    new = active and not (boss and s.rank == "ops")     # the old test seat above the Heads: like no seat at all
    if new and not crew.agreed(uid):
        return [Step("setup", "Finish your setup", "It takes 2 minutes. Then everything opens.", "setup")]
    if new and mentor.open_flow(uid) and not mentor.needs_agreement(uid):
        return [Step("setup", "Finish your setup", "It takes 2 minutes. Then your desk opens.", "setup")]
    if new and mentor.needs_agreement(uid):
        return [Step("setup", "Our promises are new", "Read them and press **I agree**. It takes a minute.", "setup")]
    if active and crew.on_leave_now(uid, day(now)):
        return [Step("back", "Enjoy your time off", "Nothing waits for you. Back early? Press **I'm back**.", "back",
                     button="I'm back")]
    out = _alarms(uid) + _cases(uid, now, True)
    start = [] if new else _launch(uid)            # started and not finished: before everything. Not started: after who waits
    out += [x for x in start if x.button != "Launch day"]
    out += _sign(uid, now, True) + _tickets(uid) + _cases(uid, now, False)
    out += _asked(uid)
    out += _sign(uid, now, False)                  # (nothing when the first one is for a player: that card has them all)
    out += _test_link(uid) + [x for x in start if x not in out]
    if active:
        out += _again(uid) + _more(uid) + _held(uid) + _training(uid, now) + _test_game(uid)
    out += _people(uid, now)
    if active:
        out += _senior(uid, now)
        seen = {(x.act, x.arg) for x in out} | {("task", "fix|") for x in out if x.key == "fix"}
        out += [j for j in _jobs(uid, now) if (j.act, j.arg) not in seen]
    if new:                                        # Kian or Dalz took a normal seat to try it: it works like for everyone
        out += _launch(uid)
    out += _devs(uid)
    return out


def after_training(uid: int) -> bool:
    """A Trainee whose whole list is handed in: the buddy and the Head are next, not they."""
    r = training.running(uid)
    return r is not None and training.next_part(r) is None


def nothing_now(uid: int, now: float | None = None) -> tuple[str, str]:
    """The empty desk: what comes next, and when. Never "nothing" to somebody who still has steps to do."""
    now = now or db.now()
    if after_training(uid):
        r = training.get(uid)
        ready = training.status(r)["ready"]
        who = signoff.looks("step_two" if ready else "ready", uid, r["team"], r["buddy_id"])
        return "All good", (f"You are ready. Now {who[0].lower() + who[1:] if who != signoff.WHO['boss'] else who} signs it." if ready else
                            f"{who} looks at what you did. The next step shows up here.")
    s = crew.get(uid)
    if s and s.status == "active" and s.team:
        tomorrow = int((now // 86400 + 1) * 86400)               # the everyday tasks come back at midnight UTC
        return "That's it for today", f"Your next task is here <t:{tomorrow}:R>. New work shows up by itself."
    return "All good", "Nothing waits for you. New things show up here by themselves."


# ---------------------------------------------------------------- the small lines under it
@dataclass(frozen=True)
class Numbers:
    """What the strip on top of My Desk shows."""
    days: int = 0
    need_days: int = 3
    chats: int = 0
    need_chats: int = 15
    path: str = ""                 # "To Senior" / "Training" / ""
    path_text: str = ""            # "12 of 20 tasks, 18 of 30 days"
    waits: int = 0                 # their own work that waits for somebody's name

    @property
    def done(self) -> bool:
        return self.days >= self.need_days and self.chats >= self.need_chats


def numbers(uid: int, now: float | None = None) -> Numbers | None:
    """This person's week and their way up (None for people without a seat)."""
    now = now or db.now()
    s = crew.get(uid)
    if s is None or s.status != "active" or s.rank == "ops" and uid in bosses():
        return None
    wk = crew.this_week(now)
    a, b = crew.week_bounds(wk)
    goals = teamset.targets_for(uid, wk)
    from . import retest
    path = text = ""
    r = training.running(uid)
    if r is not None:
        have, need = training.total(r)
        left = max(0, round((r["due"] - now) / 86400))
        path, text = "Training", f"{have} of {need} done, {left} day{'' if left == 1 else 's'} left"
    elif s.rank == "junior" and not retest.is_temp(uid):
        p = growth.senior_path(uid, now)
        path = "To Senior"
        text = f"{min(p.tasks, p.need_tasks)} of {p.need_tasks} tasks, {min(p.days, p.need_days)} of {p.need_days} days"
    return Numbers(len(crew.active_days(uid, wk)), goals.get("active_days", 3), teamset.count(uid, "chats", a, b),
                   goals.get("chats", 0), path, text, len(signoff.of_maker(uid)))


def week_text(n: Numbers) -> str:
    """The same in words (when the picture can't be drawn)."""
    line = (f"This week: **{min(n.days, n.need_days)}** of **{n.need_days}** days" +
            (f", **{min(n.chats, n.need_chats)}** of **{n.need_chats}** messages" if n.need_chats else ""))
    return line + (f"\n{n.path}: {n.path_text}" if n.path else "")
