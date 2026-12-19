"""See the staff cards as pictures, without Discord.

A card from the pretend Discord (tests/world.py) becomes a web page that looks like Discord's dark theme, with the real
pictures on it. Microsoft Edge (or Chrome) turns the page into a PNG.

    from look import page, shoot
    shoot(page([("What Tom sees", msg)], world), Path("out.png"), width=640)
"""
from __future__ import annotations

import base64
import datetime as dt
import html
import re
import subprocess
import tempfile
from pathlib import Path

BROWSERS = (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe", "/usr/bin/chromium", "/usr/bin/google-chrome")

CSS = """
*{box-sizing:border-box;margin:0;padding:0}
body{background:#1a1a1e;color:#dfe0e2;font:400 16px/1.375 "gg sans","Noto Sans","Segoe UI",Helvetica,Arial,sans-serif;padding:20px}
.one{margin:0 0 30px}
.tag{font-size:12px;color:#7d7f87;margin:0 0 6px;letter-spacing:.02em}
.msg{display:flex;gap:14px;max-width:calc(600px + 54px)}
.ava{flex:none;width:40px;height:40px;border-radius:50%;background:#5865f2;color:#fff;display:grid;place-items:center;font-weight:700;font-size:14px}
.body{min-width:0;flex:1}
.who{font-weight:500;color:#f2f3f5;margin-bottom:4px}
.who small{font-size:12px;color:#949ba4;font-weight:400;margin-left:6px}
.card{background:#242429;border:1px solid #34343a;border-radius:8px;padding:16px;display:flex;flex-direction:column;gap:8px}
.t{white-space:pre-wrap;overflow-wrap:anywhere}
.t h1{font-size:24px;line-height:1.375;margin:8px 0}
.t h2{font-size:20px;line-height:1.375;margin:2px 0 4px;color:#fbfbfb}
.t h3{font-size:16px;line-height:1.375;margin:2px 0 2px;color:#fbfbfb}
.t .sm{display:block;font-size:13px;color:#949ba4;line-height:1.375}
.t blockquote{border-left:4px solid #4e5058;border-radius:4px;padding:0 8px 0 12px}
.t ul,.t ol{margin:2px 0 2px 24px;white-space:normal}
.t li{margin:1px 0}
.t b{color:#f2f3f5}
.t code{background:#18181b;border:1px solid #34343a;border-radius:4px;padding:0 3px;font:85% Consolas,monospace}
.t pre{background:#18181b;border:1px solid #34343a;border-radius:4px;padding:8px;font:13px Consolas,monospace;white-space:pre-wrap}
.m{background:rgba(88,101,242,.24);color:#c9cdfb;border-radius:3px;padding:0 2px;font-weight:500}
.ts{background:#34343a;border-radius:3px;padding:0 2px}
a{color:#7fb0ff;text-decoration:none}
.row{display:flex;flex-wrap:wrap;gap:8px}
.b{font-size:14px;font-weight:500;line-height:18px;padding:7px 14px;border-radius:8px;color:#fff;background:#3a3a41;border:1px solid #45454d;min-height:32px;white-space:nowrap}
.b.p{background:#5865f2;border-color:#6b76f4}.b.g{background:#00863a;border-color:#1e9a52}.b.d{background:#d22d39;border-color:#db4c56}
.b.off{opacity:.45}.b.l::after{content:" \\2197";opacity:.8}
.sel{flex:1 1 100%;background:#18181b;border:1px solid #3a3a41;border-radius:8px;padding:9px 12px;color:#949ba4;font-size:15px;display:flex;justify-content:space-between}
.sel::after{content:"\\2304"}
.sel.on{color:#dfe0e2}
.sec{display:flex;gap:12px;align-items:flex-start;justify-content:space-between}
.sec .b{flex:none}.sec .th{width:84px;height:84px;object-fit:cover;border-radius:8px}
hr{border:0;border-top:1px solid #34343a;margin:4px 0}
hr.big{margin:12px 0}
img{max-width:100%;border-radius:8px;display:block}
.emb{background:#242429;border:1px solid #34343a;border-left:4px solid #4e5058;border-radius:4px;padding:12px 16px;max-width:520px;margin-top:4px}
.emb .h{font-weight:600;color:#f2f3f5;margin-bottom:6px}
.emb .f{font-size:12px;color:#949ba4;margin-top:8px}
.form{background:#242429;border:1px solid #34343a;border-radius:12px;max-width:440px;padding:20px}
.form h2{font-size:20px;color:#fbfbfb;margin-bottom:14px}
.fl{margin:0 0 16px}.fl .n{font-weight:500;color:#f2f3f5}.fl .n i{color:#f2757c;font-style:normal}.fl .d{font-size:13px;color:#949ba4;margin:1px 0 6px}
.in{background:#18181b;border:1px solid #3a3a41;border-radius:8px;padding:9px 12px;color:#7d7f87;min-height:40px;white-space:pre-wrap}
.in.v{color:#dfe0e2}.in.big{min-height:84px}
.op{display:flex;gap:10px;align-items:flex-start;padding:7px 0}.op s{flex:none;width:18px;height:18px;border:2px solid #6d6f78;border-radius:50%;margin-top:2px}.op.sq s{border-radius:5px}
.op.on s{background:#5865f2;border-color:#5865f2}.op small{display:block;color:#949ba4;font-size:13px}
"""


def _when(t: int, how: str, now: float) -> str:
    d = dt.datetime.fromtimestamp(t, dt.timezone.utc)
    if how == "R":
        s = now - t
        n, word = next(((abs(s) / k, w) for k, w in ((86400 * 30, "month"), (86400, "day"), (3600, "hour"), (60, "minute")) if abs(s) >= k),
                       (abs(s), "second"))
        n = round(n)
        return f"{n} {word}{'' if n == 1 else 's'} ago" if s >= 0 else f"in {n} {word}{'' if n == 1 else 's'}"
    return {"d": f"{d:%d/%m/%Y}", "D": f"{d.day} {d:%B %Y}", "t": f"{d:%H:%M}", "T": f"{d:%H:%M:%S}", "F": f"{d:%A, {d.day} %B %Y %H:%M}"
            }.get(how, f"{d.day} {d:%B %Y %H:%M}")


class _Words:
    def __init__(self, world):
        self.w = world

    def inline(self, s: str) -> str:
        w = self.w
        s = html.escape(s, quote=False)

        def user(m):
            return f'<span class="m">@{html.escape(w.name_of(int(m[1])))}</span>'

        def chan(m):
            ch = w.d.channels.get(int(m[1])) or {}
            return f'<span class="m">#{html.escape(ch.get("name") or "unknown")}</span>'

        def role(m):
            for g in w.d.guilds.values():
                if int(m[1]) in g["roles"]:
                    return f'<span class="m">@{html.escape(g["roles"][int(m[1])]["name"])}</span>'
            return '<span class="m">@role</span>'
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        s = re.sub(r"&lt;@!?(\d+)&gt;", user, s)
        s = re.sub(r"&lt;#(\d+)&gt;", chan, s)
        s = re.sub(r"&lt;@&amp;(\d+)&gt;", role, s)
        s = re.sub(r"&lt;/([\w -]+):\d+&gt;", r'<span class="m">/\1</span>', s)
        s = re.sub(r"&lt;t:(\d+)(?::(\w))?&gt;", lambda m: f'<span class="ts">{_when(int(m[1]), m[2] or "f", w.now)}</span>', s)
        s = re.sub(r"&lt;a?:(\w+):\d+&gt;", r":\1:", s)
        s = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", r'<a href="\2">\1</a>', s)
        s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
        s = re.sub(r"(?<![\w*])\*(?![\s*])(.+?)(?<![\s*])\*(?!\w)", r"<i>\1</i>", s)
        s = re.sub(r"(?<!\w)_(?!\s)(.+?)(?<!\s)_(?!\w)", r"<i>\1</i>", s)
        s = re.sub(r"~~(.+?)~~", r"<del>\1</del>", s)
        return s.replace("\\", "")

    def block(self, s: str) -> str:
        out, kind = [], None

        def close():
            nonlocal kind
            if kind:
                out.append(f"</{kind}>")
                kind = None
        fence = None
        for line in s.split("\n"):
            if line.startswith("```"):
                close()
                fence = None if fence is not None else []
                out.append("</pre>" if fence is None else "<pre>")
                continue
            if fence is not None:
                out.append(html.escape(line) + "\n")
                continue
            m = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)", line)
            if m:
                want = "ol" if m[2][0].isdigit() else "ul"
                if kind != want:
                    close()
                    out.append(f"<{want}" + (f' start="{m[2][:-1]}"' if want == "ol" else "") + ">")
                    kind = want
                out.append(f"<li>{self.inline(m[3])}</li>")
                continue
            close()
            for mark, tag in (("### ", "h3"), ("## ", "h2"), ("# ", "h1")):
                if line.startswith(mark):
                    out.append(f"<{tag}>{self.inline(line[len(mark):])}</{tag}>")
                    break
            else:
                if line.startswith("-# "):
                    out.append(f'<span class="sm">{self.inline(line[3:])}</span>')
                elif line.startswith("> "):
                    out.append(f"<blockquote>{self.inline(line[2:])}</blockquote>")
                else:
                    out.append(self.inline(line) + "\n")
        close()
        return '<div class="t">' + "".join(out).rstrip("\n") + "</div>"


def _img(url: str, world) -> str:
    data = world.d.files.get(url)
    if data is None:
        return '<div class="in">picture</div>'
    kind = "gif" if data[:4] == b"GIF8" else "png"
    return f'<img src="data:image/{kind};base64,{base64.b64encode(data).decode()}">'


def _part(p: dict, w: _Words) -> str:
    t = p["type"]
    if t == 10:
        return w.block(p["content"])
    if t == 17:
        return '<div class="card">' + "".join(_part(x, w) for x in p["components"]) + "</div>"
    if t == 1:
        return '<div class="row">' + "".join(_part(x, w) for x in p["components"]) + "</div>"
    if t == 2:
        cls = {1: "p", 3: "g", 4: "d", 5: "l"}.get(p.get("style"), "")
        label = (p.get("label") or "") or ":" + ((p.get("emoji") or {}).get("name") or "") + ":"
        return f'<span class="b {cls}{" off" if p.get("disabled") else ""}">{html.escape(label)}</span>'
    if t in (3, 5, 6, 7, 8):
        on = [o["label"] for o in p.get("options") or [] if o.get("default")]
        return f'<span class="sel{" on" if on else ""}">{html.escape(", ".join(on) or p.get("placeholder") or "Make a selection")}</span>'
    if t == 9:
        acc = p["accessory"]
        side = f'<span class="th">{_img(acc["media"]["url"], w.w)}</span>' if acc["type"] == 11 else _part(acc, w)
        return '<div class="sec"><div>' + "".join(_part(x, w) for x in p["components"]) + f"</div>{side}</div>"
    if t == 14:
        return f'<hr class="{"big" if p.get("spacing") == 2 else ""}">'
    if t == 12:
        return "".join(_img(i["media"]["url"], w.w) for i in p["items"])
    if t == 13:
        return '<div class="in">file</div>'
    return ""


def message(msg: dict, world, name: str = "Airport Simulator") -> str:
    w = _Words(world)
    out = w.block(msg["content"]) if msg.get("content") else ""
    for e in msg.get("embeds") or []:
        out += '<div class="emb">' + (f'<div class="f" style="margin:0 0 4px">{html.escape(e["author"]["name"])}</div>' if e.get("author") else "")
        out += (f'<div class="h">{w.inline(e["title"])}</div>' if e.get("title") else "") + (w.block(e["description"]) if e.get("description") else "")
        out += "".join(f'<div style="margin-top:8px"><b>{w.inline(f["name"])}</b>{w.block(f["value"])}</div>' for f in e.get("fields") or [])
        out += (f'<div class="f">{html.escape(e["footer"]["text"])}</div>' if (e.get("footer") or {}).get("text") else "") + "</div>"
    out += "".join(_part(p, w) for p in msg["components"])
    if not any(p["type"] in (12, 17) for p in msg["components"]):
        out += "".join(_img(a["url"], world) for a in msg["attachments"] if a["filename"].endswith((".png", ".gif")))
    who = world.name_of(int(msg["author"]["id"]))
    private = '<div class="tag" style="margin-top:6px">Only you can see this</div>' if msg.get("_for") else ""
    return (f'<div class="msg"><div class="ava">{html.escape(who[:2].upper())}</div><div class="body"><div class="who">{html.escape(who)}</div>'
            f"{out}{private}</div></div>")


def form(f: dict) -> str:
    out = [f'<div class="form"><h2>{html.escape(f["title"])}</h2>']
    for p in f["components"]:
        if p["type"] == 10:
            out.append(f'<div class="fl d">{html.escape(p["content"])}</div>')
            continue
        x = p.get("component") or p["components"][0]
        star = " <i>*</i>" if x.get("required", True) and x["type"] != 23 else ""
        out.append(f'<div class="fl"><div class="n">{html.escape(p.get("label") or x.get("label") or "")}{star}</div>')
        if p.get("description"):
            out.append(f'<div class="d">{html.escape(p["description"])}</div>')
        t = x["type"]
        if t == 4:
            v = x.get("value")
            out.append(f'<div class="in{" v" if v else ""}{" big" if x.get("style") == 2 else ""}">{html.escape(v or x.get("placeholder") or "")}</div>')
        elif t in (21, 22):
            for o in x["options"]:
                out.append(f'<div class="op{" on" if o.get("default") else ""}{" sq" if t == 22 else ""}"><s></s><span>{html.escape(o["label"])}'
                           + (f'<small>{html.escape(o["description"])}</small>' if o.get("description") else "") + "</span></div>")
        elif t == 23:
            out.append(f'<div class="op sq{" on" if x.get("default") else ""}"><s></s></div>')
        elif t == 19:
            out.append('<div class="in">Drop a file here, or choose one</div>')
        else:
            on = [o["label"] for o in x.get("options") or [] if o.get("default")]
            out.append(f'<div class="sel">{html.escape(", ".join(on) or x.get("placeholder") or "Make a selection")}</div>')
        out.append("</div>")
    return "".join(out) + "</div>"


def page(shots: list, world) -> str:
    """shots = [(a line above it, a message or a form)]"""
    parts = [f"<!doctype html><meta charset=utf-8><style>{CSS}</style>"]
    for tag, x in shots:
        body = form(x) if "title" in x and "custom_id" in x else message(x, world)
        parts.append(f'<div class="one"><div class="tag">{html.escape(tag)}</div>{body}</div>')
    return "".join(parts)


def shoot(html_text: str, out: Path, width: int = 660, height: int = 1400) -> Path:
    exe = next((b for b in BROWSERS if Path(b).exists()), None)
    if exe is None:
        raise RuntimeError("no Edge or Chrome here")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        f = Path(tmp) / "page.html"
        f.write_text(html_text, encoding="utf-8")
        subprocess.run([exe, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={tmp}/p", "--force-device-scale-factor=1",
                        f"--window-size={width},{height}", f"--screenshot={out}", f.as_uri()], check=True, capture_output=True, timeout=90)
    return out
