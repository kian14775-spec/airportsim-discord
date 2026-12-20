"""Two names, the Discord side (the rules are in asbot/signoff.py): one private card where a Senior or a Head signs,
the reminder DM, and the clock that moves a waiting thing one step up.

What happens after a signature belongs to the feature that asked for it. Its cog has these methods (both optional):
    async def signed_<kind>(self, row, by: int) -> str | None            e.g. Retest.signed_fix
    async def back_<kind>(self, row, by: int, reason: str) -> str | None
The line they return is shown to the signer. A kind without a method just gets signed.
"""
from __future__ import annotations

import logging
import re

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import cards, crew, db, missions, names, qa, signoff
from ..core import guarded, switch
from . import hq as hqmod

log = logging.getLogger(__name__)
LINK = re.compile(r"https://discord\.com/channels/\d+/(\d+)(?:/(\d+))?")
TASK_NAMES = {t.name for t in missions.TASKS.values()}
FAKE = ("It was empty or fake", "Then it doesn't count as work.")
VOID_OK = {"fix": FAKE, "task": FAKE, "look": FAKE, "bug_real": ("It isn't a bug", "Then the bug is closed.")}


def short(text: str, n: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def quote(text: str, n: int = 350) -> str:
    """Somebody's own words on a card."""
    text = (text or "").strip()
    text = text if len(text) <= n else text[:n - 1].rstrip() + "…"
    return "\n".join("> " + line for line in text.splitlines() if line.strip())


def waits(n: int) -> str:
    return "Nothing else waits for you." if n <= 0 else f"{n} more wait{'s' if n == 1 else ''} for you."


class SignButton(discord.ui.DynamicItem[discord.ui.Button],
                 template=r"asbot:sig:(?P<act>ok|no|else|all|open):(?P<sid>\d+)(?::(?P<rev>[0-9a-f]+))?"):
    """`rev` = the words on this card (signoff.rev). They changed in the meantime: the card shows the new ones first."""

    def __init__(self, act: str, sid: int = 0, label: str | None = None, rev: str = ""):
        k = None
        if sid and act in ("ok", "no"):
            r = signoff.get(sid)
            k = signoff.KINDS.get(r["kind"]) if r else None
        words = {"ok": k.yes if k else "Sign", "no": k.no if k else "Send back", "else": "Someone else",
                 "all": "Sign all", "open": "Start"}
        style = discord.ButtonStyle.primary if act in ("ok", "all", "open") else discord.ButtonStyle.secondary
        super().__init__(discord.ui.Button(label=label or words[act], style=style,
                                           custom_id=f"asbot:sig:{act}:{sid}" + (f":{rev}" if rev else "")))
        self.act, self.sid, self.rev = act, sid, rev

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["sid"]), rev=match["rev"] or "")

    async def callback(self, interaction: discord.Interaction):
        cog: Signing = interaction.client.get_cog("Signing")
        await cog.press(interaction, self.act, self.sid, self.rev)


class BackPick(discord.ui.DynamicItem[discord.ui.Select], template=r"asbot:sigb:(?P<sid>\d+)"):
    """A pack of tested fixes: pick the one that goes back."""

    def __init__(self, sid: int, rows=()):
        opts = [discord.SelectOption(label=short(f"{i}. {r['title']}", 95), value=str(r["id"]))
                for i, r in enumerate(rows, 1)]
        super().__init__(discord.ui.Select(custom_id=f"asbot:sigb:{sid}", placeholder="Send one back",
                                           options=opts or [discord.SelectOption(label="-", value="0")]))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["sid"]))

    async def callback(self, interaction: discord.Interaction):
        cog: Signing = interaction.client.get_cog("Signing")
        await cog.press(interaction, "no", int(self.item.values[0]) if self.item.values else 0)


BOTH_SIDES = ("warning", "removal", "paused")      # they write their side first, then somebody decides
EXAMPLE = {"paused": "Like: it was a mistake, and they took it down", "removal": "Like: they had exams, and they are back now",
           "update": "Like: the answer about refunds is old", "reply": "Like: ask which airport it was first",
           "answer": "Like: the second line isn't true any more", "timeout": "Like: the message isn't a rule break",
           "ban": "Like: a 7 day time-out is enough", "news": "Like: the ATR isn't in the game yet", "post": "Like: hide the buttons",
           "partner": "Like: the last 10 posts have no real comments", "event": "Like: most players sleep at that time",
           "warning": "Like: there is no proof in it", "step_two": "Like: one more test on a phone first",
           "new_senior": "Like: read the notes of others a bit slower", "away": "Like: can it be two weeks shorter?",
           "purchase": "Like: ask for the picture of My Transactions", "unban": "Like: the video shows it clearly"}


class BackModal(discord.ui.Modal):
    """Sending something back needs one clear line, so the other person knows what to do."""

    def __init__(self, cog: "Signing", r):
        k = signoff.KINDS[r["kind"]]
        super().__init__(title=k.no[:45], timeout=900)
        self.cog, self.sid = cog, r["id"]
        self.why = discord.ui.TextInput(style=discord.TextStyle.paragraph, min_length=5, max_length=400,
                                        placeholder=EXAMPLE.get(r["kind"], "Like: which phone did you use? Add one line."))
        self.add_item(discord.ui.Label(text=k.ask, description=k.hint, component=self.why))
        self.fake = None
        if r["kind"] in VOID_OK:
            self.fake = discord.ui.Checkbox()
            text, small = VOID_OK[r["kind"]]
            self.add_item(discord.ui.Label(text=text, component=self.fake, description=small))

    async def on_submit(self, interaction: discord.Interaction):
        await self.cog.send_back(interaction, self.sid, str(self.why), bool(self.fake and self.fake.value))


class BadModal(discord.ui.Modal, title="It's real"):
    """Signing a bug: how bad it is. What the tester said is picked already."""

    def __init__(self, cog: "Signing", r):
        super().__init__(timeout=900)
        self.cog, self.sid, self.rev = cog, r["id"], signoff.rev([r])
        now = str(signoff.data(r).get("sev") or 3)
        self.bad = discord.ui.RadioGroup(options=[discord.RadioGroupOption(label=v, value=str(k), default=str(k) == now)
                                                  for k, v in qa.SEVERITY.items()])
        self.add_item(discord.ui.Label(text="How bad is it?", component=self.bad))

    async def on_submit(self, interaction: discord.Interaction):
        signoff.set_data(self.sid, sev=int(self.bad.value or 3))
        await self.cog.press(interaction, "yes", self.sid, self.rev)


class Signing(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        signoff.tables()
        bot.add_dynamic_items(SignButton, BackPick)
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    # ---------------------------------------------------------------- the card
    async def pictures(self, r) -> list[str]:
        """The pictures and clips of what is signed, so nobody has to open another channel to see them."""
        m = LINK.fullmatch(r["link"] or "")
        if not m:
            return []
        place, mid = int(m[1]), int(m[2] or m[1])              # a post without a message number: its first message
        try:
            ch = self.bot.get_channel(place) or await self.bot.fetch_channel(place)
            msg = await ch.fetch_message(mid)
        except (discord.HTTPException, AttributeError):
            return []
        return [a.url for a in msg.attachments if (a.content_type or "").startswith(("image/", "video/"))][:4]

    async def show(self, it: discord.Interaction, rows: list, notice: str = "", left: int = 0) -> None:
        pics = []
        if len(rows) == 1 and rows[0]["link"] and rows[0]["kind"] in ("post", "fix", "bug_real", "partner", "task"):
            await cards.wait(it)
            pics = await self.pictures(rows[0])
        await cards.show(it, self.card(it.user.id, rows, notice, left, pics))

    def card(self, uid: int, rows: list, notice: str = "", left: int = 0, pics=()) -> cards.CardView:
        """One thing to sign (or one pack of fixes by the same person)."""
        a = rows[0]
        k = signoff.KINDS[a["kind"]]
        maker = names.who(a["maker"]) if a["maker"] else "the bot"
        parts = [cards.small(notice) if notice else None]
        if len(rows) == 1:
            parts.append(cards.title(signoff.data(a).get("what") or k.what))
            known = [u for u in (a["maker"], a["about"]) if u and names.plain(u) in a["title"] + a["body"][:60]]
            about = f"\nAbout {names.who(a['about'])}" if a["about"] and a["about"] not in (a["maker"], *known) else ""
            lines = ["" if a["title"] in TASK_NAMES else f"**{a['title']}**",          # "Patch notes" says it already
                     "" if not a["maker"] or a["maker"] in known else f"From {maker}", about.strip(), a["body"] or ""]
            if a["kind"] in BOTH_SIDES and "Their side:" not in (a["body"] or ""):
                lines.append(f"Their side: nothing yet. They were asked <t:{int(a['made_at'])}:R>.")
            parts.append(cards.text("\n".join(x for x in lines if x)))
            parts.append(discord.ui.MediaGallery(*[discord.MediaGalleryItem(u) for u in pics]) if pics else None)
            parts.append(cards.small(k.look) if k.look else None)
            btns = [SignButton("ok", a["id"], rev=signoff.rev(rows))] + ([SignButton("no", a["id"])] if k.no else [])
            if a["kind"] not in ("paused", "look", "watch", "step", "ready", "update", "access", "by_hand", "trouble",
                                 "trouble_over"):
                btns.append(SignButton("else", a["id"]))
            if a["link"]:
                btns.append(discord.ui.Button(label="Open it", url=a["link"]))
            parts.append(cards.row(*btns))
        else:
            parts.append(cards.title(f"{len(rows)} tested fixes", f"All by {maker}"))
            parts += [cards.text(f"**{i}. {r['title']}**\n{r['body']}") for i, r in enumerate(rows, 1)]
            parts.append(cards.small(k.look))
            parts.append(cards.row(SignButton("all", a["id"], label=f"Sign all {len(rows)}", rev=signoff.rev(rows)),
                                   SignButton("else", a["id"])))
            parts.append(cards.row(BackPick(a["id"], rows)))
        parts.append(cards.small(waits(left)))
        return cards.CardView(cards.container(*parts), timeout=900)

    def next_rows(self, uid: int) -> tuple[list, int]:
        q = signoff.queue(uid)
        rows = signoff.group(q)
        return rows, len(q) - len(rows)

    async def open_one(self, it: discord.Interaction, sid: int) -> None:
        """One certain thing (**Sign** on a bug's own card)."""
        r = signoff.get(sid)
        why = signoff.block(r, it.user.id)
        if why:
            return await cards.show(it, cards.note("Not for you", why))
        await self.show(it, [r], "", max(0, len(signoff.queue(it.user.id)) - 1))

    async def open(self, it: discord.Interaction, notice: str = "") -> None:
        """The next thing to sign, else back to My Desk."""
        rows, left = self.next_rows(it.user.id)
        if rows:
            return await self.show(it, rows, notice, left)
        desk = self.bot.get_cog("Desk")
        if desk is not None:
            return await desk.open(it, notice or "Nothing to sign right now.")
        await cards.show(it, cards.CardView(cards.container(cards.text(notice or "Nothing to sign right now."))))

    # ---------------------------------------------------------------- pressing
    async def press(self, it: discord.Interaction, act: str, sid: int, rev: str = "") -> None:
        if act == "open":
            return await self.open(it)
        r = signoff.get(sid)
        if r is None:
            return await self.open(it, "That one is gone.")
        why = signoff.block(r, it.user.id)
        if why:
            return await self.open(it, why)
        if act == "no":
            if signoff.KINDS[r["kind"]].ask_why:
                return await it.response.send_modal(BackModal(self, r))
            return await self.send_back(it, sid, "")
        rows = [r]
        if act == "all":
            rows = [x for x in signoff.queue(it.user.id) if x["kind"] == "fix" and x["maker"] == r["maker"]][:5]
        if act in ("ok", "all", "yes") and rev != signoff.rev(rows):      # nobody signs words they didn't read
            return await self.show(it, rows, "**Something changed while you were reading.** Have another look.",
                                   max(0, len(signoff.queue(it.user.id)) - len(rows)))
        if act == "ok" and r["kind"] == "bug_real":
            return await it.response.send_modal(BadModal(self, r))
        if act == "ok" and r["kind"] == "trouble":
            from .radar import TroubleModal
            return await it.response.send_modal(TroubleModal(self, r))
        if act == "else":
            err = signoff.pass_on(sid, it.user.id)
            return await self.open(it, err or "OK, someone else gets it.")
        await cards.wait(it)
        said = [await self.sign(x, it.user.id) for x in rows]
        n = len(rows)
        await self.open(it, next((s for s in said if s), None) or ("Signed. Thank you." if n == 1 else f"{n} signed. Thank you."))

    async def send_back(self, it: discord.Interaction, sid: int, reason: str, void: bool = False) -> None:
        await cards.wait(it)
        err = signoff.send_back(sid, it.user.id, reason, void)
        if err:
            return await self.open(it, err)
        r = signoff.get(sid)
        said = await self.effect("back", r, it.user.id, reason)
        if r["maker"] and (r["kind"] in signoff.AGAIN or not self.has("back", r["kind"])):
            await self.tell_back(r, it.user.id, reason)
        await self.open(it, said or ("Sent back. They know why." if reason else "OK."))

    async def sign(self, r, by: int) -> str | None:
        """Sign one thing and let its feature do the rest. Returns a line for the signer, if there is one."""
        err = signoff.sign(r["id"], by)
        if err:
            return err
        r = signoff.get(r["id"])
        said = await self.effect("signed", r, by)
        grow = self.bot.get_cog("Growth")
        if grow is not None:
            await grow.task_signed(r, by)               # one of a Trainee's first 3 tasks?
        if signoff.KINDS[r["kind"]].tell and r["maker"]:
            await self.dm(r["maker"], "Signed", f"**{r['title']}**\n{names.who(by)} said yes.")
        return said

    def has(self, what: str, kind: str) -> bool:
        return any(hasattr(c, f"{what}_{kind}") for c in self.bot.cogs.values())

    async def effect(self, what: str, r, by: int, *more) -> str | None:
        for cog in list(self.bot.cogs.values()):
            fn = getattr(cog, f"{what}_{r['kind']}", None)
            if fn is not None:
                try:
                    return await fn(r, by, *more)
                except Exception:  # noqa: BLE001  (the signature stands, the rest can be done again)
                    log.exception("%s %s", what, r["kind"])
                    return "Saved, but something after it went wrong. Tell Kian."
        return None

    # ---------------------------------------------------------------- DMs
    async def dm(self, uid: int, head: str, text: str, button: discord.ui.Item | None = None):
        hq = self.bot.get_cog("HQ")
        if hq is None:
            return None
        view = cards.CardView(cards.container(cards.title(head, text), cards.row(button) if button else None))
        return await hq.dm(uid, view=view)

    async def tell_back(self, r, by: int, reason: str) -> None:
        from .desk import GoButton
        again = r["kind"] in signoff.AGAIN
        await self.dm(r["maker"], "Sent back", f"**{r['title']}**\n{quote(reason)}\n{names.who(by)} looked at it."
                      + ("" if r["kind"] == "look" else " Fix it and hand it in again."),
                      GoButton("again", r["id"], label="Do it again") if again else None)

    async def remind(self, now: float | None = None, kinds=None) -> int:
        """One DM for everything that waits for someone, not one per thing."""
        now = now or db.now()
        n = 0
        for uid, rows in signoff.to_tell(now, kinds=kinds).items():
            rows = sorted(rows, key=lambda r: (not signoff.KINDS[r["kind"]].player, r["made_at"]))
            lines = "\n".join(f"- {signoff.KINDS[r['kind']].what}: {short(r['title'], 60)}" for r in rows[:4])
            more = f"\n- and {len(rows) - 4} more" if len(rows) > 4 else ""
            head = "1 thing waits for your name" if len(rows) == 1 else f"{len(rows)} things wait for your name"
            await self.dm(uid, head, lines + more, SignButton("open"))
            signoff.told(uid, rows, now)
            n += 1
        return n

    @tasks.loop(minutes=5)
    @guarded
    async def loop(self):
        if not switch("crew_work"):                 # before the launch only the testers work: their signers hear about it
            await self.remind(kinds=("fix", "bug_real"))
            return
        people = self.bot.get_cog("People")
        if people is not None:
            people.nobody_forgotten()
        signoff.step_up()
        await self.remind()

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()

    @app_commands.command(name="sign", description="What waits for your name")
    async def sign_cmd(self, interaction: discord.Interaction):
        s = crew.get(interaction.user.id)
        if not (hqmod.is_boss(interaction.user.id) or (s and s.status == "active")):
            return await interaction.response.send_message("This is for staff.", ephemeral=True)
        await self.open(interaction)


async def setup(bot):
    gid = hqmod.conf().get("guild_id")
    if gid:
        await bot.add_cog(Signing(bot), guilds=[discord.Object(int(gid))])
