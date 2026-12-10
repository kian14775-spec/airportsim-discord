"""Staff HQ growth (step 6a/6b): training with a buddy, promotion Ready cards, Staff of the Week.
Rules: asbot/training.py + asbot/growth.py. Hooks: hq.set_seat starts / stops training, My Desk shows it.

- A new Trainee gets a training card (DM + My Desk -> Training) and a buddy (DM with Shadowed / Checked buttons).
- Ready cards land in the team's -leads channel: Promote (Trainee -> Junior), Recommend -> Approve (Junior -> Senior).
- Sunday 18:00 UTC: Staff of the Week heads-up to the winner's Head (Skip needs a reason). Monday 18:00 UTC: the card
  in #staff-news + one DM to the winner. Nothing in the main server.
"""
from __future__ import annotations

import discord
from discord.ext import commands, tasks

from .. import cards, crew, db, growth as gr, points, training as tr, ui
from ..core import cfg, channel, guarded, log
from . import hq as hqmod

NONE = discord.AllowedMentions.none()


def hq_text() -> dict:
    return cfg().get("hq_text") or {}


def team_name(team: str | None) -> str:
    return hqmod.teams().get(team or "", team or "")


def leads_key(team: str | None) -> str | None:
    return f"{team}_leads" if team else None


def is_boss(uid: int) -> bool:
    return hqmod.is_boss(uid)


def may_check(actor: int, r, seats: dict) -> bool:
    """Shadowed / Checked a task: the buddy, the trainee's Supervisor, the team Head, Ops or Kian."""
    if actor == r["user_id"]:
        return False
    t = seats.get(r["user_id"])
    me = seats.get(actor)
    return bool(actor == r["buddy_id"] or is_boss(actor) or (t and t.manager_id == actor)
                or actor in crew.heads_of(r["team"], seats) or (me and me.status == "active" and me.rank == "ops"))


def may_sign(actor: int, r, seats: dict) -> bool:
    """Sign-off (and End training): the trainee's Supervisor, the team Head, Ops or Kian."""
    if actor == r["user_id"]:
        return False
    t = seats.get(r["user_id"])
    me = seats.get(actor)
    return bool(is_boss(actor) or (t and t.manager_id == actor) or actor in crew.heads_of(r["team"], seats)
                or (me and me.status == "active" and me.rank == "ops"))


# ---------- training screens ----------
def train_card(r, for_trainee: bool) -> discord.Embed:
    st = tr.status(r)
    n = sum(st.values())
    who = "Your training" if for_trainee else "Your trainee's training"
    body = "\n".join(tr.lines(r))
    if not for_trainee:      # an embed title can't show a mention, so the name goes in the body
        body = f"Trainee: <@{r['user_id']}>\n" + body
    fields = [("Buddy", f"<@{r['buddy_id']}>" if r["buddy_id"] else "Being found", True),
              ("Finish by", f"<t:{int(r['due'])}:D>" + (" (extended)" if r["extended"] else ""), True)]
    if for_trainee and not st["id"]:
        linked, tz = tr.id_parts(r["user_id"])   # say which half is missing (tester 2026-12-10: "linked, but not here")
        fields.append(("ID set up", "\n".join((
            "✓ Roblox linked" if linked else "○ Roblox: the bot has no Roblox account for you yet. Open "
            f"{hqmod.main_link('welcome', 'rules-and-verify')} in the main server. Press **Verify**, then "
            "**Link my Roblox account**.",
            "✓ Time zone set" if tz else hqmod.hq_links(
                "○ Time zone: open My Desk in {#duty_board} and press **Time zone**."))), False))
    if r["state"] == "done":
        body += (f"\n\n**Training done.** Next rank: Junior, after **{gr.settings()['trainee_green']}** green weeks. "
                 "A green week = every weekly goal on My Desk reached.")
    return ui.card(f"{who} · {n} of {len(st)} checks done", body, fields=fields, tone="good" if r["state"] == "done" else "brand")


def train_view(r, for_trainee: bool) -> discord.ui.View:
    v = discord.ui.View(timeout=None)
    st = tr.status(r)
    if r["state"] != "on":
        return v
    uid = r["user_id"]
    if for_trainee:
        if not st["guide"]:
            v.add_item(TrainButton("guide", uid))
        if st.get("quiz") is False:
            v.add_item(TrainButton("quiz", uid))
        return v
    if st.get("steps") is False:
        v.add_item(TrainButton("step", uid))
    if not st["shadow"]:
        v.add_item(TrainButton("shadow", uid))
    if not st["solo"]:
        v.add_item(TrainButton("solo", uid))
    if not st["signoff"]:
        v.add_item(TrainButton("sign", uid))
    if r["late_sent"]:
        v.add_item(TrainButton("end", uid))
    return v


def guide_card(team: str | None) -> discord.Embed:
    t = hq_text()
    duties = (t.get("duties") or {}).get(team or "", {})
    ranks = t.get("ranks") or {}
    lines = [f"**As a Trainee:** {duties.get('trainee', '')}", f"**Next, as a Junior:** {duties.get('junior', '')}",
             f"**Training:** {ranks.get('trainee', '')}",
             hqmod.hq_links("**Help:** ask your buddy first, then your Supervisor.\n"
                            "Still stuck? Open My Desk in {#duty_board} and press **Raise it**.")]
    return ui.card(f"{team_name(team)} team guide", "\n\n".join(x for x in lines if not x.endswith(":** ")),
                   tone="brand")


class TrainButton(discord.ui.DynamicItem[discord.ui.Button],
                  template=r"asbot:train:(?P<act>guide|got|shadow|solo|step|quiz|sign|end):(?P<uid>\d+)"):
    LABELS = {"guide": ("Read my team guide", discord.ButtonStyle.primary),
              "got": ("Got it", discord.ButtonStyle.success),
              "shadow": ("They watched me do a task", discord.ButtonStyle.secondary),
              "solo": ("I checked a task they did alone", discord.ButtonStyle.secondary),
              "step": ("Tick a team step", discord.ButtonStyle.secondary),
              "quiz": ("Take the team quiz", discord.ButtonStyle.primary),
              "sign": ("Final talk done (Supervisor or Head)", discord.ButtonStyle.success),
              "end": ("End training", discord.ButtonStyle.danger)}

    def __init__(self, act: str, uid: int):
        label, style = self.LABELS[act]
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"asbot:train:{act}:{uid}"))
        self.act, self.uid = act, uid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["uid"]))

    async def callback(self, interaction: discord.Interaction):
        cog: Growth = interaction.client.get_cog("Growth")
        await cog.train_press(interaction, self.act, self.uid)


class StepSelect(discord.ui.Select):
    """The buddy ticks one of the team's own training steps (Team Settings)."""
    def __init__(self, uid: int, left: list[tuple[int, str]]):
        super().__init__(placeholder="Pick the step", options=[
            discord.SelectOption(label=t[:100] or f"Step {i + 1}", value=str(i)) for i, t in left[:25]])
        self.uid = uid

    async def callback(self, interaction: discord.Interaction):
        r = tr.get(self.uid)
        if r is None or not may_check(interaction.user.id, r, crew.all_seats()):
            return await interaction.response.edit_message(content="Only their buddy, Supervisor or Head.", view=None)
        err = tr.tick_step(self.uid, int(self.values[0]), interaction.user.id)
        if not err:
            crew.work(interaction.user.id, "buddy", f"train:{self.uid}:step:{self.values[0]}")
        await interaction.response.edit_message(content=err or "Ticked.", view=None)
        if not err:
            cog: Growth = interaction.client.get_cog("Growth")
            if cog:
                await cog.after_check(self.uid)


def quiz_page(uid: int, q: dict, answers: list[int]) -> dict:
    """One question at a time; the answers so far ride in the button ids (nothing kept in memory)."""
    qs = q.get("questions") or []
    i = len(answers)
    item = qs[i]
    v = discord.ui.View(timeout=900)
    for n, opt in enumerate(item.get("opts") or []):
        b = discord.ui.Button(label=str(opt)[:80], style=discord.ButtonStyle.secondary)
        b.callback = _quiz_cb(uid, q, answers + [n])
        v.add_item(b)
    return {"content": f"**Team quiz · {i + 1} of {len(qs)}**\n{item.get('q', '')}", "view": v}


def _quiz_cb(uid: int, q: dict, answers: list[int]):
    async def cb(interaction: discord.Interaction):
        qs = q.get("questions") or []
        if len(answers) < len(qs):
            return await interaction.response.edit_message(**quiz_page(uid, q, answers))
        r = tr.get(uid)
        score = tr.quiz_score(r, answers) if r else 0
        passed = tr.save_quiz(uid, score) if r else False
        need = int(q.get("pass", 80))
        text = (f"**{score}%. Passed.**" if passed else
                f"**{score}%.** You need **{need}%** to pass. Read your team's chapter in the Handbook again. "
                + hqmod.hq_links("Then open My Desk in {#duty_board}, press **Training** and take the quiz again."))
        if passed:
            crew.work(uid, "training", f"train:{uid}:quiz")
        await interaction.response.edit_message(content=text, view=None)
        if passed:
            cog: Growth = interaction.client.get_cog("Growth")
            if cog:
                await cog.after_check(uid)
    return cb


# ---------- promotion cards ----------
def promo_view(r) -> cards.CardView:
    rank = crew.RANK_NAMES[r["to_rank"]]
    st = r["state"]
    ready = ("Ready. Their Supervisor or Head presses **Promote** or **Not yet**." if r["to_rank"] == "junior" else
             "Ready. Their Supervisor or Head presses **Recommend** or **Not yet**. After that the Head presses "
             "**Approve**.")
    head = {"ready": ready,
            "recommended": f"Recommended by <@{r['rec_by']}>. Now the Head presses **Approve** or **Not yet**.",
            "done": f"Promoted by <@{r['by_id']}>", "declined": f"Not yet ({'by <@' + str(r['by_id']) + '>'}). "
                                                                    "Asked again in 4 weeks.",
            "gone": "Out of date: their seat changed."}[st]
    parts = [cards.title(f"⬆ Ready for {rank}", f"<@{r['user_id']}> · {team_name(r['team'])}"),
             cards.text(f"**Why:** {r['why']}"), cards.small(head)]
    if st == "ready":
        first = "promote" if r["to_rank"] == "junior" else "recommend"
        parts.append(cards.row(PromoButton(first, r["id"]), PromoButton("no", r["id"])))
    elif st == "recommended":
        parts.append(cards.row(PromoButton("approve", r["id"]), PromoButton("no", r["id"])))
    return cards.CardView(cards.container(*parts, accent=ui.GOOD if st == "done" else ui.SLATE))


class PromoButton(discord.ui.DynamicItem[discord.ui.Button],
                  template=r"asbot:promo:(?P<act>promote|recommend|approve|no):(?P<pid>\d+)"):
    LABELS = {"promote": ("Promote", discord.ButtonStyle.success),
              "recommend": ("Recommend", discord.ButtonStyle.success),
              "approve": ("Approve", discord.ButtonStyle.success), "no": ("Not yet", discord.ButtonStyle.secondary)}

    def __init__(self, act: str, pid: int):
        label, style = self.LABELS[act]
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"asbot:promo:{act}:{pid}"))
        self.act, self.pid = act, pid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["pid"]))

    async def callback(self, interaction: discord.Interaction):
        cog: Growth = interaction.client.get_cog("Growth")
        await interaction.response.defer(ephemeral=True, thinking=True)
        await interaction.followup.send(await cog.promo_press(interaction.user, self.act, self.pid),
                                        ephemeral=True, allowed_mentions=NONE)


# ---------- Staff of the Week ----------
class SkipModal(discord.ui.Modal, title="Skip this week's pick"):
    why = discord.ui.TextInput(label="Why? (saved in their staff file)", style=discord.TextStyle.paragraph,
                               min_length=5, max_length=200)

    def __init__(self, week: str):
        super().__init__()
        self.week = week

    async def on_submit(self, interaction: discord.Interaction):
        cog: Growth = interaction.client.get_cog("Growth")
        await interaction.response.defer(ephemeral=True, thinking=True)
        await interaction.followup.send(await cog.sotw_skip(interaction.user.id, self.week, self.why.value),
                                        ephemeral=True, allowed_mentions=NONE)


class SkipButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:sotw:skip:(?P<week>\d{4}-W\d{2})"):
    def __init__(self, week: str):
        super().__init__(discord.ui.Button(label="Skip this week", style=discord.ButtonStyle.secondary,
                                           custom_id=f"asbot:sotw:skip:{week}"))
        self.week = week

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["week"])

    async def callback(self, interaction: discord.Interaction):
        r = gr.sotw_get(self.week)
        if not r or r["state"] != "picked" or not r["pick"]:
            return await interaction.response.send_message("This week is already posted or skipped.", ephemeral=True)
        cog: Growth = interaction.client.get_cog("Growth")
        if not cog.may_skip(interaction.user.id, r["pick"]):
            return await interaction.response.send_message("Only their Head (or Kian) can skip it.", ephemeral=True)
        await interaction.response.send_modal(SkipModal(self.week))


def sotw_view(uid: int, week: str, score: float, seats: dict) -> cards.CardView:
    s = seats.get(uid)
    team = team_name(s.team) if s else ""
    return cards.CardView(cards.container(
        cards.title("Staff of the Week", f"Week {week.split('-W')[1]}"),
        cards.text(f"<@{uid}> · {hqmod.seat_title(s, uid)}\nDid the most real work in the {team} team this week "
                   f"({score:g}× the team's usual). Thank you!"),
        cards.small("Picked by the bot from checked work, compared with each team's own week."),
        accent=ui.GOOD))


# ---------- the cog ----------
class Growth(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        tr.tables()
        gr.tables()
        bot.add_dynamic_items(TrainButton, PromoButton, SkipButton)
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    def hqcog(self):
        return self.bot.get_cog("HQ")

    def hq(self) -> discord.Guild | None:
        gid = hqmod.conf().get("guild_id")
        return self.bot.get_guild(int(gid)) if gid else None

    async def dm(self, uid: int, **kw) -> bool:
        try:
            u = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
            await u.send(**kw)
            return True
        except discord.HTTPException:
            return False

    async def log(self, text: str) -> None:
        c = self.hqcog()
        if c:
            await c.hq_log(text)

    # ---- training ----
    async def start_training(self, uid: int, team: str) -> None:
        seats = crew.all_seats()
        s = seats.get(uid)
        buddy = tr.pick_buddy(team, s.tz_min if s else 0, seats, tr.load(), tr.settings()["buddy_max"], uid)
        tr.start(uid, team, buddy)
        r = tr.get(uid)
        from .. import mentor
        if not mentor.open_flow(uid):          # v4: in a Mentor setup, the training card comes at its end
            await self.dm(uid, embed=train_card(r, True), view=train_view(r, True))
        if buddy:
            await self.tell_buddy(uid, buddy, "You're the training buddy for")

    async def tell_buddy(self, uid: int, buddy: int, intro: str) -> None:
        r = tr.get(uid)
        await self.dm(buddy, content=f"{intro} <@{uid}>. First they watch you do real tasks. Then they do tasks alone "
                                     "and you check them. The card below says how many. Press a button on the card "
                                     "each time. " + hqmod.hq_links(
                             "To open it again: My Desk in {#duty_board}, then **My trainees**."),
                      embed=train_card(r, False), view=train_view(r, False))

    def stop_training(self, uid: int, why: str) -> None:
        r = tr.get(uid)
        if r and r["state"] == "on":
            tr.stop(uid, why)

    async def show_training(self, it: discord.Interaction) -> None:
        r = tr.get(it.user.id)
        if r is None:
            return await it.response.send_message("You have no training.", ephemeral=True)
        if r["state"] == "on" and not tr.id_parts(it.user.id)[0]:   # verified with Bloxlink only: look it up once
            await it.response.defer(ephemeral=True)
            from ..core import linked_roblox
            g = self.bot.get_guild(getattr(self.bot, "guild_id", 0) or 0) or self.hq()
            try:
                await linked_roblox(g, it.user)      # saves a Bloxlink link when it finds one
            except Exception as e:  # noqa: BLE001
                log.info("training link lookup: %s", e)
            return await it.followup.send(embed=train_card(r, True), view=train_view(r, True), ephemeral=True)
        await it.response.send_message(embed=train_card(r, True), view=train_view(r, True), ephemeral=True)

    async def show_trainees(self, it: discord.Interaction) -> None:
        rows = tr.trainees_of(it.user.id, crew.all_seats())[:8]
        if not rows:
            return await it.response.send_message("Nobody in training needs you right now.", ephemeral=True)
        await it.response.send_message(embed=train_card(rows[0], False), view=train_view(rows[0], False),
                                       ephemeral=True)
        for r in rows[1:]:
            await it.followup.send(embed=train_card(r, False), view=train_view(r, False), ephemeral=True)

    async def train_press(self, it: discord.Interaction, act: str, uid: int) -> None:
        actor = it.user.id
        r = tr.get(uid)
        seats = crew.all_seats()
        if r is None or r["state"] != "on":
            return await it.response.send_message("That training is over.", ephemeral=True)
        if act in ("guide", "got"):
            if actor != uid:
                return await it.response.send_message("That's for the trainee.", ephemeral=True)
            if act == "guide":
                v = discord.ui.View(timeout=None)
                v.add_item(TrainButton("got", uid))
                return await it.response.send_message(embed=guide_card(r["team"]), view=v, ephemeral=True)
            tr.mark_guide(uid)
            crew.work(uid, "training", f"train:{uid}:guide")
            await it.response.send_message("Team guide done.", ephemeral=True)
            return await self.after_check(uid)
        if act in ("shadow", "solo"):
            if not may_check(actor, r, seats):
                return await it.response.send_message("Only their buddy (or Supervisor / Head) can press this.",
                                                       ephemeral=True)
            err = tr.add_task(uid, act, actor)
            if err:
                return await it.response.send_message(err, ephemeral=True)
            crew.work(actor, "buddy", f"train:{uid}:{act}:{db.now()}")
            st = tr.status(tr.get(uid))
            await it.response.send_message(f"Saved. {sum(st.values())}/{len(st)} checks done.", ephemeral=True)
            return await self.after_check(uid)
        if act == "step":
            if not may_check(actor, r, seats):
                return await it.response.send_message("Only their buddy (or Supervisor / Head) can tick steps.",
                                                       ephemeral=True)
            done = set(tr.ticks_of(r))
            left = [(i, t) for i, t in enumerate(tr.steps_of(r)) if i not in done]
            if not left:
                return await it.response.send_message("All team steps are ticked.", ephemeral=True)
            v = discord.ui.View(timeout=300)
            v.add_item(StepSelect(uid, left))
            return await it.response.send_message("Which step did they do?", view=v, ephemeral=True)
        if act == "quiz":
            if actor != uid:
                return await it.response.send_message("That's for the trainee.", ephemeral=True)
            q = tr.quiz_of(r)
            if not q:
                return await it.response.send_message("Your team has no quiz.", ephemeral=True)
            return await it.response.send_message(**quiz_page(uid, q, []), ephemeral=True)
        if not may_sign(actor, r, seats):
            return await it.response.send_message("Only their Supervisor or Head can press this.", ephemeral=True)
        if act == "sign":
            err = tr.sign_off(uid, actor)
            if err:
                return await it.response.send_message(err, ephemeral=True)
            crew.work(actor, "buddy", f"train:{uid}:sign")
            await it.response.send_message("Signed off.", ephemeral=True)
            return await self.after_check(uid)
        if act == "end":
            if not r["late_sent"]:
                return await it.response.send_message("Training isn't overdue.", ephemeral=True)
            await it.response.defer(ephemeral=True)
            c = self.hqcog()
            msg = await c.remove_seat(actor, uid, "Training not finished in time", auto=True,
                                     why="stepped") if c else "HQ is off."
            tr.stop(uid, "stopped")
            await self.dm(uid, embed=ui.card("Training ended", "You didn't finish training in time, so your seat ended. "
                                             "No hard feelings: you can apply again in a future hiring round.",
                                             tone="wait"))
            await it.followup.send(msg, ephemeral=True, allowed_mentions=NONE)

    async def after_check(self, uid: int) -> None:
        if not tr.finish_if_done(uid):
            return
        r = tr.get(uid)
        await self.dm(uid, embed=ui.card(
            "Training done", f"All checks are done. Next rank: Junior. You need **{gr.settings()['trainee_green']}** "
            "green weeks (a green week = you reached every weekly goal on My Desk). Then your Supervisor gets a card "
            "to promote you.", tone="good"))
        b = r["buddy_id"]
        if b and b != uid:
            g = self.hq()
            m = g.get_member(b) if g else None
            if m:
                points.award(m, "buddy_grad", f"buddy:{uid}", note="trainee graduated")
            db.kv_set(f"mentor:{b}", 1)
            await self.dm(b, embed=ui.card("Your trainee finished training", f"<@{uid}> finished training. You earned "
                                           "the **MENTOR** stamp on your ID card. Thank you!", tone="good"))
        await self.log(f"Training done: <@{uid}> (buddy <@{b}>)" if b else f"Training done: <@{uid}>")

    async def training_clock(self, now: float) -> None:
        seats = crew.all_seats()
        for uid, act in tr.due(now):
            r = tr.get(uid)
            if act == "extend":
                await self.dm(uid, embed=ui.card("More time for your training", f"You have until <t:{int(r['due'])}:D> "
                                                 "to finish the checks.\n" + hqmod.hq_links(
                    "Open My Desk in {#duty_board} and press **Training** to see what is left.\n"
                    "Ask your buddy for help!"), tone="wait"))
            else:
                s = seats.get(uid)
                sup = s.manager_id if s and s.manager_id else None
                to = [sup] if sup else crew.heads_of(r["team"], seats) or hqmod.director()
                for t in to:
                    await self.dm(t, content=f"<@{uid}> did not finish training in time, and the extra days are over "
                                             "too. Talk with them first. If they stop, press **End training**: this "
                                             "ends their staff seat. They can apply again later.",
                                  embed=train_card(r, False), view=train_view(r, False))
        for uid, old in tr.quiet_buddies(now):
            await self.new_buddy(uid, old, seats, "your buddy has been away for 3 days")
        for r in tr.active():   # the buddy lost their seat
            b = r["buddy_id"]
            if b and not is_boss(b) and not (seats.get(b) and seats[b].status == "active"):
                await self.new_buddy(r["user_id"], b, seats, "your buddy left their seat")
            elif not b:
                await self.new_buddy(r["user_id"], 0, seats, None)

    async def new_buddy(self, uid: int, old: int, seats: dict, why: str | None) -> None:
        s = seats.get(uid)
        r = tr.get(uid)
        nb = tr.pick_buddy(r["team"], s.tz_min if s else 0, seats, tr.load(), tr.settings()["buddy_max"], uid,
                           exclude=(old,) if old else ())
        if not nb or nb == old:
            return
        tr.set_buddy(uid, nb)
        if why:
            await self.dm(uid, embed=ui.card("New training buddy", f"Your new buddy is <@{nb}> ({why}).",
                                             tone="brand"))
        await self.tell_buddy(uid, nb, "You're now the training buddy for")

    # ---- promotions ----
    async def offer_promotions(self, now: float) -> None:
        g = self.hq()
        if g is None:
            return
        seats = crew.all_seats()
        for uid, to, why in gr.to_offer(seats, now):
            s = seats[uid]
            pid = gr.add_promo(uid, s.team, to, why)
            ch = channel(g, leads_key(s.team))
            if ch is None:
                continue
            try:
                msg = await ch.send(view=promo_view(gr.get_promo(pid)), allowed_mentions=NONE)
                gr.set_promo(pid, channel_id=ch.id, msg_id=msg.id)
            except discord.HTTPException as e:
                log.warning("promo card %s: %s", pid, e)

    async def refresh_promo(self, pid: int) -> None:
        r = gr.get_promo(pid)
        if not r or not r["msg_id"]:
            return
        try:
            ch = self.bot.get_channel(r["channel_id"]) or await self.bot.fetch_channel(r["channel_id"])
            await ch.get_partial_message(r["msg_id"]).edit(view=promo_view(r), allowed_mentions=NONE)
        except discord.HTTPException as e:
            log.warning("promo refresh %s: %s", pid, e)

    async def promo_press(self, user: discord.abc.User, act: str, pid: int) -> str:
        r = gr.get_promo(pid)
        seats = crew.all_seats()
        err = gr.promo_block(r, user.id, seats, is_boss(user.id), act)
        if err:
            if r and r["state"] in ("ready", "recommended") and "out of date" in err:
                gr.set_promo(pid, state="gone", decided=db.now())
                await self.refresh_promo(pid)
            return err
        uid = r["user_id"]
        if act == "no":
            gr.set_promo(pid, state="declined", by_id=user.id, decided=db.now())
            crew.log_seat(uid, user.id, f"Not yet for {crew.RANK_NAMES[r['to_rank']]}")
            await self.refresh_promo(pid)
            return "Saved. The bot asks again in 4 weeks if they still qualify."
        if act == "recommend":
            gr.set_promo(pid, state="recommended", rec_by=user.id)
            await self.refresh_promo(pid)
            for h in crew.heads_of(r["team"], seats) or hqmod.director():
                where = f"<#{r['channel_id']}>" if r["channel_id"] else "your team's supervisors channel"
                await self.dm(h, embed=ui.card("A Senior recommendation", f"<@{user.id}> recommends <@{uid}> for "
                                               f"Senior. Open {where} and press **Approve** or **Not yet** on the card.",
                                               tone="brand"))
            return "Recommended. The Head approves next."
        g = self.hq()
        member = (g.get_member(uid) if g else None) or await self.bot.fetch_user(uid)
        c = self.hqcog()
        if c is None:
            return "HQ is off."
        text = await c.set_seat(user, member, r["team"], r["to_rank"], f"Ready card: {r['why']}"[:200])
        s = crew.get(uid)
        if s and s.status == "active" and s.rank == r["to_rank"]:
            gr.set_promo(pid, state="done", by_id=user.id, decided=db.now())
            await self.refresh_promo(pid)
        return text

    # ---- Staff of the Week ----
    def may_skip(self, actor: int, pick: int) -> bool:
        seats = crew.all_seats()
        s = seats.get(pick)
        me = seats.get(actor)
        return bool(is_boss(actor) or (s and actor in crew.heads_of(s.team, seats))
                    or (me and me.status == "active" and me.rank == "ops"))

    async def heads_up(self, week: str, uid: int) -> None:
        seats = crew.all_seats()
        s = seats.get(uid)
        to = (crew.heads_of(s.team, seats) if s else []) or hqmod.director()
        v = discord.ui.View(timeout=None)
        v.add_item(SkipButton(week))
        for h in to:
            await self.dm(h, embed=ui.card(
                "Staff of the Week: heads-up (private)",
                f"This week's pick is <@{uid}>.\n"
                + hqmod.hq_links("It is posted in {#crew_notices} on **Monday at 18:00 UTC**.\n") +
                "Nothing to do if that's fine. Skip it only for a real reason (it's saved in their staff file).",
                tone="brand"), view=v)

    async def sotw_skip(self, actor: int, week: str, why: str) -> str:
        r = gr.sotw_get(week)
        if not r or r["state"] != "picked" or not self.may_skip(actor, r["pick"]):
            return "This week can't be skipped now."
        nxt = gr.sotw_skip(week, actor, why)
        if nxt:
            await self.heads_up(week, nxt)
            return f"Skipped. The next pick is <@{nxt}> (their Head got the heads-up)."
        return "Skipped. Nobody else qualifies, so there's no Staff of the Week this week."

    async def sotw_clock(self, now: float) -> None:
        g = self.hq()
        if g is None:
            return
        wk = crew.this_week(now)
        monday = crew.week_bounds(wk)[0]
        if now >= monday + 6 * 86400 + 18 * 3600 and not gr.sotw_get(wk):   # Sunday 18:00 UTC
            r = gr.sotw_pick(wk, crew.all_seats(), now)
            if r["pick"]:
                await self.heads_up(wk, r["pick"])
        if now >= monday + 18 * 3600:                                       # Monday 18:00 UTC
            prev = crew.prev_weeks(wk, 1)[0]
            r = gr.sotw_get(prev) or gr.sotw_pick(prev, crew.all_seats(), now)
            if r["state"] == "picked" and r["pick"]:
                uid = r["pick"]
                score = dict((u, sc) for u, sc in gr.jl(r["ranking"])).get(uid, 1)
                ch = channel(g, "crew_notices")
                if ch is None:
                    return
                try:
                    await ch.send(view=sotw_view(uid, prev, score, crew.all_seats()), allowed_mentions=NONE)
                except discord.HTTPException as e:
                    log.warning("sotw post: %s", e)
                    return
                gr.sotw_posted(prev, uid, now)
                await self.dm(uid, embed=ui.card("You're Staff of the Week", "Thanks for the work this week. "
                                                 "It's on your ID card for 7 days.", tone="good"))

    # ---- the loop ----
    @tasks.loop(minutes=10)
    @guarded
    async def loop(self):
        now = db.now()
        await self.training_clock(now)
        day = gr._day(now)
        if db.kv_get("promo_day") != day:
            db.kv_set("promo_day", day)
            await self.offer_promotions(now)
        await self.sotw_clock(now)

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(Growth(bot))
