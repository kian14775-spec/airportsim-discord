"""Somebody who reads nothing and presses everything: people of every rank and two players, random buttons, menus and forms,
often two presses in the same second. Nothing may break, and nothing may happen twice.
Nothing connects to Discord: python tests/test_random_pressing.py     (other rounds: RANDOM_SEED=7 RANDOM_PRESSES=400)"""
import os
import random

from world import DALZ, HQ, KIAN, MAIN, before_the_launch, buttons, menus, play_all, sample

SEED, PRESSES = int(os.environ.get("RANDOM_SEED", 5)), int(os.environ.get("RANDOM_PRESSES", 130))
WORDS = ["12", "3", "60", "tomorrow 18:00", "https://youtube.com/shorts/abc123", "La Palma, the left stairs, twice. It works now.", "No",
         "I did it like the page says, and it was fine.", "My stairs don't count when I park them at the plane.", "all", "2026-12-28",
         "@everyone look **here** [x](https://example.com)", "a" * 300, "Amy", "DEV-1", "ok thanks\n\n\nbye"]
TEAM = (("Hana", "support", "head", 60), ("Sol", "support", "senior", 50), ("Amy", "support", "junior", 20), ("Tia", "support", "trainee", 1),
        ("Mara", "qa", "head", 60), ("Sam", "qa", "senior", 50), ("Tess", "qa", "junior", 40), ("Tom", "qa", "trainee", 1),
        ("Hilda", "media", "head", 60), ("Mo", "media", "junior", 20))
CHANNELS = (("support", MAIN), ("general", MAIN), ("test_board", HQ), ("duty_board", HQ), ("start_here", HQ), ("next_update", HQ),
            ("handbook", HQ), ("dev_desk", HQ), ("tower", HQ))
FORUMS = ("help_desk", "qa_bugs", "reports", "appeals", "staff_files")
ONCE = {"two open signatures for one thing": "SELECT kind, ref FROM signoffs WHERE state='open' GROUP BY kind, ref HAVING COUNT(*)>1",
        "two open tickets of one player": "SELECT user_id, topic FROM tickets WHERE status!='closed' GROUP BY user_id, topic HAVING COUNT(*)>1"}


class Presser:
    def __init__(self, w, seed: int):
        self.w, self.r, self.staff, self.players, self.did = w, random.Random(seed), [], [], []

    def words(self, box: dict) -> str:
        if box.get("value") and self.r.random() < 0.5:
            return box["value"]
        x = self.r.choice([*WORDS, box.get("placeholder") or "Something"])
        while len(x) < (box.get("min_length") or 0):
            x += " and a bit more"
        return x[:box.get("max_length") or 4000]

    async def fill(self, p) -> None:
        vals = []
        for part in (x for x in p.form["components"] if x["type"] in (1, 18)):
            box = part.get("component") or part["components"][0]
            kind = box["type"]
            one = self.r.choice([o["label"] for o in box["options"]]) if box.get("options") else None
            vals.append(self.words(box) if kind == 4 else one if kind in (3, 21) else [one] if kind == 22 else self.r.random() < 0.5
                        if kind == 23 else ["pic.png"] if kind == 19 else self.r.choice(self.staff + self.players).id if kind in (5, 7) else None)
        await p.fill(*vals)

    def shared(self, p) -> dict | None:
        """A card everybody in that place sees."""
        if p in self.staff and self.r.random() < 0.5:
            posts = [t for k in FORUMS if self.w.channel(k, HQ) and p.sees(k) for t in self.w.posts(k)]
            found = [m for t in posts[-6:] for m in self.w.in_channel(t.id)[:1]]
        else:
            key, gid = self.r.choice([c for c in CHANNELS if p in self.staff or c[1] == MAIN])
            found = self.w.in_channel(key, gid) if self.w.channel(key, gid) and (gid == MAIN or p.sees(key)) else []
        found = [m for m in found if buttons(m) or menus(m)]
        return self.r.choice(found[-3:]) if found else None

    async def same_second(self, q, msg: dict, data: dict) -> None:
        """q presses, and the bot did nothing about it yet when the next press comes in."""
        async def nothing():
            return None
        self.w.settle = nothing
        try:
            await q._on(msg, 2, dict(data))
        except AssertionError:                                 # (nobody answered yet: that is the idea)
            pass
        finally:
            del self.w.settle
            self.w.now -= 7

    async def one(self, p) -> bool:
        """One press of one person. False = there is nothing to press."""
        if p.form and self.w.forms[p.id]["channel"] not in self.w.d.channels:     # somebody closed the post it belongs to
            del self.w.forms[p.id]
        if p.form:
            self.did.append(f"{self.w.name_of(p.id)}: form {p.form['title']}")
            await self.fill(p)
            return True
        x = self.r.random()
        msg = self.shared(p) if x < 0.2 or not p.private else p.dms[-1] if x < 0.3 and p.dms else p.private[-1]
        if msg is None or int(msg["channel_id"]) not in self.w.d.channels:        # the post is gone, and the card with it
            p.private.clear()
            return False
        bs = [b for b in buttons(msg) if b.get("style") != 5 and not b.get("disabled")]
        ms = [m for m in menus(msg) if not m.get("disabled") and m["type"] in (3, 5, 7)]
        if ms and (not bs or self.r.random() < 0.35):
            m = self.r.choice(ms)
            pick = self.r.choice(m["options"])["value"] if m["type"] == 3 else self.r.choice(self.staff + self.players).id
            self.did.append(f"{self.w.name_of(p.id)}: menu {m['custom_id']}, {pick}")
            await p.choose(pick, on=msg, menu=menus(msg).index(m))
        elif bs:
            b = self.r.choice(bs)
            data = {"custom_id": b["custom_id"], "component_type": 2, "id": b["id"]}
            self.did.append(f"{self.w.name_of(p.id)}: {b.get('label')} ({b['custom_id']})")
            if p in self.staff and self.r.random() < 0.4:
                mine = msg.get("_for") or msg in p.dms
                await self.same_second(p if mine else self.r.choice([q for q in self.staff if q is not p]), msg, data)
            await p._on(msg, 2, data)
        return bool(bs or ms)

    async def play(self, presses: int) -> None:
        w, n = self.w, 0
        while n < presses:
            p = self.r.choice(self.staff + self.players)
            if p in self.staff and (not p.private or self.r.random() < 0.25):
                await p.desk()
            for _ in range(self.r.randint(1, 7)):
                n += 1
                if not await self.one(p):
                    break
                assert not w.problems, (self.did[-3:], w.problems)
            if self.r.random() < 0.08:
                await self.r.choice(self.players).say("general", self.r.choice(["when is the update??", "my stairs dont count"]), gid=MAIN)
            if self.r.random() < 0.05:
                await w.wait(hours=self.r.choice([1, 5, 26]))
            if self.r.random() < 0.03:
                w.too_late()
        for what, sql in ONCE.items():
            assert not w.mod("db").q(sql), (what, self.did[-40:])


async def everybody(w) -> Presser:
    me = Presser(w, SEED)
    me.staff += [w.person(KIAN), w.person(DALZ)]
    for name, team, rank, days in TEAM:
        me.staff.append(await w.staff(name, team, rank, days=days))
        await w.wait(minutes=30)                               # (many people in one minute look like a raid)
    me.players += [await w.new("Pia"), await w.new("Pit")]
    dd = w.bot.get_cog("DevDesk")
    for t in ("Stairs don't count", "Bags stop at the belt", "No sound after a respawn", "A door stays open"):
        await dd.new_item("bug", t, "It happens every time.", by=KIAN)
    await dd.mark_fixed("DEV-1: try it\nDEV-2: try it twice", KIAN)
    await w.settle()
    return me


async def test_everybody_presses_everything(w):
    w.mod("cogs.teamsettings").load_file(sample(), KIAN)
    await (await everybody(w)).play(PRESSES)


@before_the_launch
async def test_the_same_before_the_launch(w):
    await (await everybody(w)).play(PRESSES)


if __name__ == "__main__":
    play_all(globals())
