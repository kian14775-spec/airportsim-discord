"""Offline tests for the audit log: what it says about a change, and which changes are dangerous. (Automod: test_automod.py)
python tests/test_guard.py"""
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ASBOT_DATA", tempfile.mkdtemp())   # keep the test database out of the real one

import discord  # noqa: E402
from discord.audit_logs import AuditLogDiff  # noqa: E402

from asbot.cogs import auditlog  # noqa: E402

A = discord.AuditLogAction


def diff(**kw):
    d = AuditLogDiff()
    for k, v in kw.items():
        setattr(d, k, v)
    return d


def entry(action, before=None, after=None, target=None, extra=None, category=None):
    return NS(action=action, changes=NS(before=before or diff(), after=after or diff()), target=target, extra=extra,
              category=category, guild=NS(id=1), reason=None)


def test_perm_and_overwrite_diffs():
    P = discord.Permissions
    assert auditlog.perm_diff(P(send_messages=True), P(send_messages=True, ban_members=True)) \
        == "Permissions added: **ban members**"
    assert auditlog.perm_diff(P(kick_members=True), P()) == "Permissions removed: **kick members**"
    d = auditlog.overwrite_diff(None, None, P(view_channel=True), P(send_messages=True))
    assert d == "Allowed: view channel\nDenied: send messages", d      # one fact per line, no dotted row
    assert auditlog.overwrite_diff(P(view_channel=True), None, None, None) == "Reset: view channel"


def test_dangerous_changes():
    P = discord.Permissions
    assert auditlog.dangerous(entry(A.role_update, diff(permissions=P()), diff(permissions=P(administrator=True))))
    assert not auditlog.dangerous(entry(A.role_update, diff(permissions=P()), diff(permissions=P(send_messages=True))))
    assert auditlog.dangerous(entry(A.overwrite_create, after=diff(allow=P(mention_everyone=True), deny=P())))
    assert auditlog.dangerous(entry(A.guild_update, diff(verification_level=1), diff(verification_level=0)))
    assert not auditlog.dangerous(entry(A.guild_update, diff(name="a"), diff(name="b")))


def test_describe_routes():
    P = discord.Permissions
    kind, title, body, _ = auditlog.describe(entry(
        A.role_update, diff(permissions=P(), name="Mods"), diff(permissions=P(ban_members=True), name="Moderators"),
        target=discord.Object(5, type=discord.Role), category=discord.AuditLogActionCategory.update))
    assert kind == "Security" and title.startswith("⚠️") and "ban members" in body and "`Moderators`" in body, body
    kind, title, body, _ = auditlog.describe(entry(
        A.channel_delete, diff(name="old-logs"), target=discord.Object(7), category=discord.AuditLogActionCategory.delete))
    assert kind == "Server" and title == "Channel deleted" and "old-logs" in body
    kind, title, _, _ = auditlog.describe(entry(A.ban, target=discord.Object(8, type=discord.User)))
    assert (kind, title) == ("Moderation", "Banned")
    import datetime as dt
    until = discord.utils.utcnow() + dt.timedelta(hours=1)
    kind, title, _, _ = auditlog.describe(entry(A.member_update, diff(timed_out_until=None), diff(timed_out_until=until),
                                                target=discord.Object(9, type=discord.Member)))
    assert (kind, title) == ("Moderation", "Timed out")
    kind, title, body, _ = auditlog.describe(entry(A.member_update, diff(nick=None), diff(nick="Pilot"),
                                                   target=discord.Object(9, type=discord.Member)))
    assert (kind, title) == ("Members", "Nickname changed") and "Pilot" in body


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
