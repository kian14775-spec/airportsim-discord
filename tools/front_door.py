"""Step 8 part 2: the main server's front door = Discord's own Rules Screening + Onboarding.

    python tools/front_door.py            show what's live now and what would be sent (changes nothing)
    python tools/front_door.py apply      turn on the rules screen, then Onboarding (2 questions + default channels)

Rules come from config/bot.yaml `welcome.rules`, the questions from `platform_roles` + `ping_roles`, channel/role ids
from seed/state/ids_<main>.json (layout keys). Onboarding needs 7+ default channels, 5 of them where @everyone can
talk, so apply the step-8 layout (channels open to @everyone) FIRST. The rules screen is Discord's member
verification form; if Discord refuses it for a bot, the script says so and Kian flips it by hand
(Server Settings > Safety Setup / Onboarding > rules).
"""
from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
API = "https://discord.com/api/v10"
DEFAULT_CHANNELS = ["welcome", "announcements", "devlogs", "socials", "support", "feedback", "chat", "media",
                    "liveries", "rp_servers"]   # layout keys; never the honeypot


def env() -> dict:
    return dict(line.split("=", 1) for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines() if "=" in line)


def call(method: str, path: str, body: dict | None = None):
    e = env()
    req = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bot {e['DISCORD_TOKEN'].strip()}",
                                          "User-Agent": "DiscordBot (airportsim-frontdoor, 1)",
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            raw = r.read()
            return r.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as err:
        return err.code, err.read().decode("utf-8", "replace")[:500]


def plain(text: str) -> str:
    """Discord's rules screen shows plain text: drop ** and turn #support into 'the #support channel' words."""
    return re.sub(r"\*\*(.+?)\*\*", r"\1", text).strip()


def snowflake(n: int) -> str:
    """Onboarding wants an id on every new prompt and option (Discord's client makes snowflakes too)."""
    import time
    return str(((int(time.time() * 1000) - 1420070400000) << 22) + n)


def build(cfg: dict, ids: dict) -> tuple[dict, dict]:
    rules = [plain(r)[:300] for r in cfg["welcome"]["rules"]][:16]
    screening = {"enabled": True, "description": "Welcome to Airport Simulator! Please read the rules.",
                 "form_fields": [{"field_type": "TERMS", "label": "Read and agree to the server rules",
                                  "values": rules, "required": True}]}

    def opts(items):
        return [{"id": snowflake(100 + i + 10 * len(items)), "title": p["label"][:50], "description": (p.get("description") or "")[:100] or None,
                 "role_ids": [str(ids[f"role:{p['role']}"])], "channel_ids": [],
                 "emoji_id": None, "emoji_name": None, "emoji_animated": False}
                for i, p in enumerate(items) if f"role:{p['role']}" in ids]

    prompts = [
        {"id": snowflake(1), "type": 0, "title": "What do you play on?", "single_select": True, "required": False,
         "in_onboarding": True, "options": opts(cfg.get("platform_roles") or [])},
        {"id": snowflake(2), "type": 0, "title": "What do you want pings for?", "single_select": False, "required": False,
         "in_onboarding": True, "options": opts(cfg.get("ping_roles") or [])},
    ]
    onboarding = {"enabled": True, "mode": 0, "prompts": [p for p in prompts if p["options"]],
                  "default_channel_ids": [str(ids[f"ch:{k}"]) for k in DEFAULT_CHANNELS if f"ch:{k}" in ids]}
    return screening, onboarding


def main(argv: list[str]) -> int:
    e = env()
    gid = e.get("GUILD_ID", "1347984080842788914").strip()
    cfg = yaml.safe_load((ROOT / "config/bot.yaml").read_text(encoding="utf-8"))
    ids = json.loads((ROOT / f"seed/state/ids_{gid}.json").read_text(encoding="utf-8"))
    screening, onboarding = build(cfg, ids)
    st, live = call("GET", f"/guilds/{gid}/member-verification")
    print("rules screen now:", st, (live or {}).get("enabled") if isinstance(live, dict) else live)
    st, ob = call("GET", f"/guilds/{gid}/onboarding")
    print("onboarding now:", st, (ob or {}).get("enabled") if isinstance(ob, dict) else ob)
    print(f"would send: {len(screening['form_fields'][0]['values'])} rules; "
          f"{len(onboarding['prompts'])} questions ({', '.join(str(len(p['options'])) for p in onboarding['prompts'])} "
          f"options); {len(onboarding['default_channel_ids'])} default channels")
    if argv[:1] != ["apply"]:
        print("(dry run: add `apply` to send)")
        return 0
    st, res = call("PATCH", f"/guilds/{gid}/member-verification", screening)
    ok_rules = 200 <= st < 300
    print("rules screen:", "ON" if ok_rules else f"REFUSED {st}: {res}")
    st, res = call("PUT", f"/guilds/{gid}/onboarding", onboarding)
    ok_ob = 200 <= st < 300
    print("onboarding:", "ON" if ok_ob else f"REFUSED {st}: {res}")
    return 0 if ok_ob else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
