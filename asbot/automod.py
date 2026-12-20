"""Automod, the rules: is this message fine? (Pure: text in, answer out. cogs/automod.py does the Discord side.)

Made for a server without moderators, and for people who type fast, swear a little and joke a lot. So:
- Nobody who behaves ever notices it. The first small thing is a removed message and one friendly line, nothing more.
- Words are whole words ("cockpit" is fine), read through the usual tricks (p0rn, p.o.r.n, look-alike letters).
- GIFs are judged by their name, which says what is in them ("cum-anime"). Their words are stricter than chat words.
- It learns: a GIF staff delete is gone for good, and "That was wrong" on a removal allows it again.
The words, the sites and the numbers: config/automod.yaml.
"""
from __future__ import annotations

import ipaddress
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache

import yaml

from . import db
from .core import ROOT

SCHEMA = """
CREATE TABLE IF NOT EXISTS automod_hits (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, guild_id INTEGER,
    rule TEXT NOT NULL, level TEXT NOT NULL, word TEXT NOT NULL DEFAULT '', media TEXT NOT NULL DEFAULT '',
    minutes INTEGER NOT NULL DEFAULT 0, at REAL NOT NULL, undone REAL, undone_by INTEGER);
CREATE INDEX IF NOT EXISTS automod_user ON automod_hits(user_id, at);
CREATE TABLE IF NOT EXISTS automod_media (key TEXT PRIMARY KEY, ok INTEGER NOT NULL, by_id INTEGER, at REAL NOT NULL);
"""
LEVELS = ("small", "serious", "severe")
NEVER_COUNTS = ("newlink", "wall")      # nobody's fault: the message goes with a friendly note, and that's it
UNDO_STOPS = 2          # the same word was wrong this often: the bot leaves that word alone
_ready = False


def tables() -> None:
    global _ready
    if not _ready:
        db.conn().executescript(SCHEMA)
        _ready = True


@lru_cache(maxsize=1)
def conf() -> dict:
    return yaml.safe_load((ROOT / "config" / "automod.yaml").read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Hit:
    rule: str            # nsfw, slur, scam...
    level: str           # small / serious / severe
    word: str = ""       # what matched (for the log, and to unlearn it)
    media: str = ""      # the key of the GIF or picture
    hacked: bool = False


WHY = {   # rule -> (for the log, for the member)
    "nsfw": ("Something sexual", "Nothing sexual in here please, there are kids around."),
    "gore": ("Blood or self-harm", "Nothing bloody or about self-harm in here please."),
    "hate": ("Hate", "No hate symbols in here please."),
    "slang": ("The N-word", "We don't use that word here."),
    "slur": ("A slur or hate", "We don't use slurs here."),
    "abuse": ("Told somebody to hurt themselves", "Don't tell people to hurt themselves, not even as a joke."),
    "danger": ("A threat or somebody's private details", "No threats, and no private details about people."),
    "minors": ("Sexual content about children", "This is never allowed."),
    "ad": ("An advert or another server", "No ads or other servers in here please."),
    "sell": ("Selling accounts or Robux", "No selling or trading accounts or Robux here. It's against Roblox's rules too."),
    "scam": ("A scam", "That looks like a scam."),
    "stealer": ("A link that steals your location", "That link spies on people who open it."),
    "file": ("A dangerous file", "Files that run on a computer aren't allowed. Send a picture, a video or a link."),
    "cheat": ("Cheats or exploits", "No cheats or exploits here."),
    "wall": ("A wall of text", "That message was a bit much for the chat. Try a shorter one."),
    "newlink": ("A link from a brand-new member", "Links to that site work after your first day here. Pictures and YouTube are fine now."),
    "learned": ("Staff removed this one before", "That one isn't allowed here."),
}


# ---------------------------------------------------------------- reading through tricks
SAME = str.maketrans("аеорсухіјѕһԁɡɩοαερνικτυ", "aeopcyxijshdgioaepviktu")      # Cyrillic and Greek twins
LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "i", "€": "e"})
HIDDEN = re.compile(r"[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufe00-\ufe0f\ufeff]")
NOT_TEXT = re.compile(r"https?://\S+|<a?:\w+:\d+>|<[@#][!&]?\d+>|<t:\d+(?::\w)?>")
LEETY = re.compile(r"[^\s]*[a-z][^\s]*")
SPACED = re.compile(r"(?<!\w)(?:\w[\s.\-_*,/|]{1,2}){3,}\w(?!\w)")


def fold(text: str) -> str:
    """Small plain letters: accents, hidden characters and look-alike letters are gone."""
    t = unicodedata.normalize("NFKD", HIDDEN.sub("", text))
    return "".join(c for c in t if not unicodedata.combining(c)).lower().translate(SAME)


def readings(text: str) -> list[str]:
    """The ways a message can be read: as it is, with p0rn as porn, and with p o r n as one word."""
    raw = NOT_TEXT.sub(" ", text).lower().replace("'", "").replace("’", "")
    plain = fold(raw)
    out = [raw, plain, LEETY.sub(lambda m: m[0].rstrip("!").translate(LEET), plain)]
    out += [SPACED.sub(lambda m: re.sub(r"[\W_]", "", m[0]), x) for x in out[1:]]
    return list(dict.fromkeys(out))


def pattern(word: str) -> str:
    """A line of the yaml as a regex: every letter may be repeated, a space is any gap."""
    out, i = [], 0
    while i < len(word):
        c, after = word[i], word[i + 1] if i + 1 < len(word) else ""
        if c == " ":
            out.append(r"[\W_]*" if after == "?" else r"[\W_]+")
            i += after == "?"
        elif c == "*":
            out.append(r"\w*")
        elif c.isalnum():
            out.append(re.escape(c) + ("*" if after == "?" else "+" if c.isalpha() else ""))
            i += after == "?"
        else:
            out.append(c)          # ( | ) ?
        i += 1
    return "".join(out)


@lru_cache(maxsize=1)
def compiled() -> dict:
    out = {}
    for part in ("text", "gifs"):
        rules = []
        for rule, r in conf()[part].items():
            words = [(w, re.compile(rf"(?<![^\W_])(?:{pattern(str(w))})(?![^\W_])")) for w in r["words"]]
            inside = re.compile("|".join(map(re.escape, r["inside"]))) if r.get("inside") else None
            fine = re.compile("|".join(map(re.escape, r["fine"]))) if r.get("fine") else None
            rules.append((rule, r["level"], words, inside, fine))
        rules.sort(key=lambda x: -LEVELS.index(x[1]))
        out[part] = rules
    return out


def words_in(text: str, part: str = "text") -> Hit | None:
    reads = readings(text)
    off = quiet_words()
    for rule, level, words, inside, fine in compiled()[part]:
        for t in reads:
            for w, rx in words:
                if rx.search(t) and not (level == "small" and str(w) in off):
                    return Hit(rule, level, str(w))
            m = inside.search(fine.sub("", t) if fine else t) if inside else None
            if m and m[0] not in off:
                return Hit(rule, level, m[0])
    return None


# ---------------------------------------------------------------- GIFs, stickers and pictures
GIFS = ((re.compile(r"https?://(?:www\.)?tenor\.com/(?:[a-z]{2}(?:-[a-z]+)?/)?view/([^\s/?#>]*?)-?(\d{4,})(?=[\s/?#>]|$)", re.I), "tenor"),
        (re.compile(r"https?://(?:www\.)?giphy\.com/(?:gifs|stickers|clips)/(?:([^\s/?#>]*)-)?([A-Za-z0-9]{8,})(?=[\s/?#>]|$)", re.I), "giphy"),
        (re.compile(r"https?://(?:www\.)?klipy\.com/(?:gifs|stickers|clips|memes)/()([^\s/?#>]+)", re.I), "klipy"))
PICTURE = re.compile(r"https?://([^\s/?#>]+/(?:[^\s?#>]*/)?([^\s/?#>]+)\.(?:gifv?|mp4|webm|webp|png|jpe?g))(?=[\s?#>]|$)", re.I)


def gifs_in(text: str) -> list[tuple[str, str]]:
    """(key, name) of every GIF or picture link: the key is the same each time somebody sends that GIF."""
    out = []
    for rx, site in GIFS:
        for m in rx.finditer(text or ""):
            slug = m[2] if site == "klipy" else (m[1] or "")
            out.append((f"{site}:{m[2].lower() if site == 'klipy' else m[2]}", slug.replace("-", " ").replace("_", " ")))
    out += [(f"link:{m[1]}", re.sub(r"[-_]|%20", " ", m[2])) for m in PICTURE.finditer(text or "")]
    return out


def picture_key(size: int, width: int | None, height: int | None) -> str:
    """An uploaded picture or video. The same file again has the same size and shape."""
    return f"file:{size}:{width or 0}x{height or 0}"


def learn(key: str, ok: bool, by: int | None = None) -> int:
    """ok=False: gone from now on. ok=True: always fine. Returns its row number (for the button on the log card)."""
    tables()
    db.run("INSERT INTO automod_media(key, ok, by_id, at) VALUES(?,?,?,?) ON CONFLICT(key) DO UPDATE SET ok=excluded.ok, "
           "by_id=excluded.by_id, at=excluded.at", key, int(ok), by, db.now())
    return db.one("SELECT rowid AS n FROM automod_media WHERE key=?", key)["n"]


def known(key: str) -> bool | None:
    """True = allowed by staff, False = removed by staff, None = new."""
    tables()
    r = db.one("SELECT ok FROM automod_media WHERE key=?", key)
    return None if r is None else bool(r["ok"])


def media_hit(items: list[tuple[str, str]]) -> Hit | None:
    """items = (key, name) of everything to look at in a message."""
    for key, name in items:
        seen = known(key) if key else None
        if seen:
            continue
        if seen is False:
            return Hit("learned", "small", "", key)
        hit = words_in(name, "gifs") if name else None
        if hit:
            return Hit(hit.rule, hit.level, hit.word, key)
    return None


# ---------------------------------------------------------------- links and scams
OFFICIAL = ("discord.com", "discord.gg", "discord.gift", "discordapp.com", "discordapp.net", "discord.media",
            "discord.new", "discord.dev", "discordstatus.com", "dis.gd", "roblox.com", "ro.blox.com", "rbxcdn.com",
            "robloxlabs.com", "blox.link", "steampowered.com", "steamcommunity.com", "steamstatic.com",
            "fandom.com", "github.com", "github.io")   # last three: wikis and docs with a brand in the name
BRANDS = ("discord", "roblox", "robux", "steamcommun", "steampower")
NEAR = ("discord", "roblox", "steamcommunity", "steampowered")
URL = re.compile(r"https?://([^\s/<>?#]+)", re.I)
SCAM_TEXT = re.compile(r"free\s*(nitro|robux)|nitro\s*(for\s*)?free|(steam|nitro)\s*gift|gift\s*(card|nitro)|"
                       r"\b(i'?m|im|i am)\s*(leaving|quitting).{0,60}(giv|gift)|airdrop|claim\s*(your|it|now)|"
                       r"(onlyfans|nudes?|18\+)", re.I)
MONEY = re.compile(r"(giving\s*(?:away|out)|give\s*away|for\s*free).{0,80}\b(ps5|playstation|macbook|iphone|xbox|laptop|camera)\b"
                   r".{0,160}\b(dm|message|text|pm|inbox|friend\s*request)\b"
                   r"|\b(earn|make|made|profit)\b.{0,30}([$€£]\s*(?:\d[\d.,]{2,}|\d+\s*k)|\d[\d.,]{2,}\s*[$€£k]).{0,160}\b(dm|telegram|whatsapp|t\.me|wa\.me|inbox|message me)\b"
                   r"|\b(telegram|whatsapp)\b.{0,60}\b(invest|crypto|forex|bitcoin|trading|earn|profit)", re.I | re.S)
SELL = re.compile(r"\b(selling|sell|wts)\b.{0,25}\b(account|acc|robux|rbx|limiteds)\b|\bcheap\s+robux\b|\brobux\s+for\s+(sale|cheap|paypal)\b", re.I)
CHEAT = re.compile(r"\b(executors?|exploits?|script\s*hub|mod\s*menu|aimbot|auto\s*farm\s+script)\b.{0,80}https?://"
                   r"|https?://\S+.{0,60}\b(executor|script\s*hub|mod\s*menu|aimbot|auto\s*farm\s+script)\b", re.I | re.S)
INVITE = re.compile(r"(?:discord\s*(?:\.|\(?dot\)?)\s*gg|discord(?:app)?\s*\.\s*com\s*/\s*invite|dsc\s*\.\s*gg|discord\.me|disboard\.org/server)\s*/\s*([\w-]{2,})", re.I)
EVERYONE = re.compile(r"@(everyone|here)\b")
HOST = str.maketrans({"0": "o", "1": "l", "3": "e", "4": "a", "5": "s", "7": "t", "$": "s", "|": "l"})
IP = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3})(?![\d.])")


def host_of(raw: str) -> str:
    h = raw.lower().split("@")[-1].split(":")[0].strip(".")
    return h[4:] if h.startswith("www.") else h


def on(host: str, sites) -> bool:
    return any(host == d or host.endswith("." + d) for d in sites)


def official(host: str) -> bool:
    return on(host, OFFICIAL)


def near(a: str, b: str) -> bool:
    """One typo apart (missing, extra, swapped or wrong letter)."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]]
                                  and a[diff[1]] == b[diff[0]])
    short, long_ = sorted((a, b), key=len)
    return any(long_[:i] + long_[i + 1:] == short for i in range(len(long_)))


def fake_host(host: str) -> bool:
    """A site pretending to be Discord, Roblox or Steam: dlscord-gift.com, rob1ox.com.ge..."""
    if official(host):
        return False
    flat = host.replace("-", "").replace(".", "").replace("rn", "m").translate(HOST)
    variants = {flat, flat.replace("l", "i"), flat.replace("i", "l")}
    if any(b in v for v in variants for b in BRANDS):
        return True
    labels = re.split(r"[.\-]", host.translate(HOST))
    return any(near(lab, n) for lab in labels if len(lab) >= 5 for n in NEAR)


def scam_reason(text: str, can_ping_everyone: bool = False) -> tuple[str, bool] | None:
    """(reason, looks hacked) for a message, or None when it's fine."""
    hosts = [host_of(h) for h in URL.findall(text or "")]
    if not hosts:
        return None
    sites = conf()["links"]["known"]
    outside = any(not official(h) for h in hosts)   # scams link off-site; a roblox.com game link is just hype
    if not can_ping_everyone and EVERYONE.search(text) and outside:
        return "@everyone with a link", True
    if SCAM_TEXT.search(text) and any(not on(h, sites) for h in hosts if not official(h)):
        return "a scam message", True
    if re.search(r"free\s*(nitro|robux)", text, re.I) and not outside:
        return "a scam message", False
    bad = next((h for h in hosts if fake_host(h)), None)
    return (f"a fake link ({bad})", False) if bad else None


def link_hit(text: str, *, everyone: bool = False, new: bool = False, invites_ok: bool = False) -> Hit | None:
    """Scams, adverts and bad links. `new` = their first day in the server."""
    scam = scam_reason(text, everyone)
    if scam:
        return Hit("scam", "severe" if scam[1] else "serious", scam[0], hacked=scam[1])
    if MONEY.search(text):
        return Hit("scam", "severe", "a giveaway or money scam", hacked=True)
    hosts, links = [host_of(h) for h in URL.findall(text)], conf()["links"]
    for h in hosts:
        if on(h, links["stealers"]):
            return Hit("stealer", "serious", h)
        if on(h, links["nsfw"]):
            return Hit("nsfw", "serious", h)
    for m in IP.finditer(text):
        before = text[max(0, m.start() - 30):m.start()].lower()
        if re.search(r"\b(your|ur|his|her|their)\s+ip\b", before):
            try:
                if ipaddress.ip_address(m[1]).is_global:
                    return Hit("danger", "serious", "an internet address")
            except ValueError:
                pass
    if not invites_ok:
        ours = {str(x).lower() for x in conf()["invites"]["ours"]}
        code = next((m[1] for m in INVITE.finditer(fold(text)) if m[1].lower() not in ours), None)
        if code:
            return Hit("ad", "small", "an invite to another server")
    if SELL.search(text) and "?" not in text:
        return Hit("sell", "small", "")
    if CHEAT.search(text):
        return Hit("cheat", "small", "")
    if new:
        odd = next((h for h in hosts if not on(h, links["known"]) and not official(h)), None)
        if odd:
            return Hit("newlink", "small", odd)
    return None


def file_hit(names: list[str]) -> Hit | None:
    bad = set(conf()["links"]["files"])
    name = next((n for n in names if n.lower().rsplit(".", 1)[-1] in bad and "." in n), None)
    return Hit("file", "small", name) if name else None


def wall(text: str) -> bool:
    """Broken letters all over the screen, or a message that is mostly empty lines."""
    marks = sum(1 for c in text if unicodedata.category(c) == "Mn" and c < "\u0590")
    return marks > 25 and marks > len(text) / 3 or text.count("\n") >= 30 and len(text.split()) < text.count("\n") * 2


def judge(text: str, media=(), files=(), *, everyone=False, new=False, invites_ok=False) -> Hit | None:
    """The worst thing in a message, or None. Only a wall is last: everything else says more."""
    text = text or ""
    found = [link_hit(text, everyone=everyone, new=new, invites_ok=invites_ok), words_in(text), media_hit(list(media)),
             file_hit(list(files)), Hit("wall", "small") if wall(text) else None]
    found = [h for h in found if h]
    return max(found, key=lambda h: LEVELS.index(h.level)) if found else None


# ---------------------------------------------------------------- things to care about, never to punish
SAD = re.compile(r"\b(im|i am|i feel) suicidal\b|\bi (really )?(want|wanna|am going|am gonna|will) (to )?(end my life|kill myself)\b(?! (laughing|lol|lmao))"
                 r"|\bi (dont|do not) want to (live|be alive) any ?more\b")
JOKE = re.compile(r"\b(lol|lmao+|lmfao|xd|haha+|jk|bro|game|lag|landing|update|bug|queue)\b|😂|😭|💀|🤣")
YOUNG = re.compile(r"\b(?:im|i am) (?:only )?([5-9]|1[0-2]) ?(?:years? old|yrs? old|yo|y/o)\b")


def needs_care(text: str) -> bool:
    t = fold(text).replace("'", "").replace("’", "")
    return bool(SAD.search(t)) and not JOKE.search(t)


def too_young(text: str) -> int | None:
    """They say they are under 13 (Discord's own minimum). Staff get a note, nothing happens to the member."""
    m = YOUNG.search(fold(text).replace("'", "").replace("’", ""))
    return int(m[1]) if m else None


# ---------------------------------------------------------------- what it costs
def hits(uid: int, since: float, levels=LEVELS) -> list:
    tables()
    marks = ",".join("?" * len(levels))
    return db.q(f"SELECT * FROM automod_hits WHERE user_id=? AND at>=? AND undone IS NULL AND level IN ({marks}) ORDER BY id",
                uid, since, *levels)


def price(uid: int, level: str, now: float) -> tuple[int, int]:
    """(minutes without chat, which time this is). Small things and serious things count together."""
    if level == "spam":
        steps = conf()["spam"]["minutes"]
        n = len(hits(uid, now - 86400, ("spam",)))
    else:
        steps = conf()["steps"][level]
        since = now - conf()["steps"]["days"] * 86400
        n = len(hits(uid, since)) if level == "small" else len(hits(uid, since, ("serious", "severe")))
    return steps[min(n, len(steps) - 1)], n + 1


def save(uid: int, gid: int | None, hit: Hit, minutes: int, now: float) -> int:
    tables()
    return db.run("INSERT INTO automod_hits(user_id, guild_id, rule, level, word, media, minutes, at) VALUES(?,?,?,?,?,?,?,?)",
                  uid, gid, hit.rule, "note" if hit.rule in NEVER_COUNTS else hit.level, hit.word, hit.media, minutes, now)


def wrong(hit_id: int, by: int) -> dict | None:
    """Staff say a removal was wrong: it doesn't count, and that GIF is fine from now on. None = already done."""
    tables()
    r = db.one("SELECT * FROM automod_hits WHERE id=?", hit_id)
    if r is None or r["undone"]:
        return None
    db.run("UPDATE automod_hits SET undone=?, undone_by=? WHERE id=?", db.now(), by, hit_id)
    if r["media"]:
        learn(r["media"], True, by)
    return dict(r)


def quiet_words() -> set[str]:
    """Words that were wrong twice: the bot leaves them alone."""
    tables()
    return {r["word"] for r in db.q("SELECT word FROM automod_hits WHERE undone IS NOT NULL AND word!='' AND media='' "
                                    "AND level='small' GROUP BY word HAVING COUNT(*)>=?", UNDO_STOPS)}


def long_text(minutes: int) -> str:
    n, unit = (minutes // 1440, "day") if minutes >= 1440 else (minutes // 60, "hour") if minutes >= 60 else (minutes, "minute")
    return f"{n} {unit}{'' if n == 1 else 's'}"
