#!/usr/bin/env python3
"""Guild members list — Step 12 (2026-12-09).

What is real: the project already fetches the member list from the
server. ariyan_parallel_app.py fetch_clan_info_live() POSTs the same
GuildReq payload to /GetClanMembers (probe_clan_glory.py does the
same standalone) and saves the result into clan_history.json as
  {"<guild_id>": {"member_glory": {"<uid>": weekly_glory, ...},
                  "last_info": {"member_count": N, "captain_uid": U, ...}}}
This module is a READ-ONLY reader over that cache file: it never
logs in, never calls the server, never invents a member. If no
live GetClanMembers read has ever landed, the list is empty and
says so — an empty list is not a 0-member guild.

Honest limit — the member fields are UNVERIFIED. infoClan.proto
says the GuildMember field numbers are guesses (basicInfo=1,
weeklyActivity=2, contribution=3), and the glory wire dump proved
the OLD GuildInfo numbers were wrong, which is why glory_read.py
parses the wire directly. The member parse in
fetch_clan_info_live() / probe_clan_glory.py uses the guessed
infoClan_pb2 numbers, so a live GetClanMembers read may return
members with wrong UIDs / weekly numbers until a phone test proves
the parse. This module reports exactly what the cache holds.

What is NOT here: guild kick and guild invite. There is NO
kick-member or invite-to-guild endpoint or packet anywhere in the
project (searched 2026-12-09: only RequestJoinClan — the join the
bots already use — and the GROUP_CMD "KICKOUT" label, which is a
team/group message id, not a guild kick). Team invites are a
different thing and DO exist (nggl_core.invite_player_in_team /
accept_team_invite) but need a live session's key/iv. So kick and
guild invite stay To build.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CLAN_HISTORY_FILE = ROOT / "clan_history.json"
try:
    from gojo_guild import DEFAULT_GUILD  # Step 13: one guild setting
except Exception:
    DEFAULT_GUILD = "3092262952"


def load_members(guild_id=DEFAULT_GUILD):
    """Saved guild members from the last live GetClanMembers read.

    Returns {"guild_id", "member_count", "captain_uid", "members":
    [{"uid", "weekly_glory"}], "updated_at"} — or the same shape
    with an empty members list when no live read has ever landed.
    Never raises, never invents members.
    """
    empty = {"guild_id": str(guild_id), "member_count": 0,
             "captain_uid": 0, "members": [], "updated_at": 0}
    try:
        data = json.loads(CLAN_HISTORY_FILE.read_text())
    except Exception:
        return empty
    if not isinstance(data, dict):
        return empty
    entry = data.get(str(guild_id)) or {}
    if not isinstance(entry, dict):
        return empty
    info = entry.get("last_info") or {}
    member_glory = entry.get("member_glory") or {}
    members = []
    if isinstance(member_glory, dict):
        for uid, weekly in member_glory.items():
            uid = str(uid)
            if not uid.isdigit():
                continue
            try:
                weekly = int(weekly)
            except (TypeError, ValueError):
                weekly = 0
            members.append({"uid": uid, "weekly_glory": weekly})
    members.sort(key=lambda m: -m["weekly_glory"])
    return {
        "guild_id": str(guild_id),
        "member_count": int(info.get("member_count") or 0),
        "captain_uid": int(info.get("captain_uid") or 0),
        "members": members,
        "updated_at": int(entry.get("updated_at") or 0),
    }


def members_summary(guild_id=DEFAULT_GUILD):
    """One-line summary for the menu / Hub: how many members were
    ever read, and how many the guild says it has."""
    data = load_members(guild_id)
    return {
        "guild_id": data["guild_id"],
        "read": len(data["members"]),
        "member_count": data["member_count"],
        "captain_uid": data["captain_uid"],
    }
