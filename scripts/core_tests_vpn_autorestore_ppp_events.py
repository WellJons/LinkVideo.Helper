from __future__ import annotations

"""Offline regression for quarantined L2TP account recovery.

No RouterOS /ppp accounts, scripts, schedules, logs or credentials are changed.
The static contract checks the RouterOS script we actually install via
install_retention_policy(), not the old compatibility source.
"""

from linkvideo_vpn_helper.services.vpn_retention_policy import (
    RETENTION_VERSION, restore_script_source,
)

assert RETENTION_VERSION == "2.1.3"
script = restore_script_source()
assert "# LinkVideo.Helper LV Automation 2.1.3" in script
assert script.count("{") == script.count("}"), "RouterOS source has unbalanced blocks"

# RouterOS PPP failures are not RouterOS administrator login failures.
assert ':local failureToken " authentication failed"' in script
assert ':local userToken "user "' in script
assert 'login failure for user ' not in script
assert ':find $topics "ppp"' in script
assert ':find $topics "l2tp"' in script
assert '[/log get $lid topics]' in script

# Handle all fresh events in the logging buffer, not just its last event.
assert '/log find where buffer=$lvBuffer' in script
assert ':foreach lid in=' in script
assert ':local afterCursor' in script
assert '($afterCursor = true) && ($firstRun = false)' in script
assert ':global LVAuthLastEvent' in script
assert ':local legacySignature' in script
assert '$legacySignature = $LVAuthLastEvent' in script
assert '[:len $newest] > 0' in script

# Dedicated RouterOS LVAuth buffer, and RouterOS memory fallback.
assert ':local lvBuffer "LVAuth"' in script
assert ':set lvBuffer "memory"' in script

# Never auto-enable an account disabled manually or with unknown LV state.
assert '($state = "Q") && ([/ppp secret get $sid disabled] = true)' in script
assert '/ppp secret enable $sid' in script
assert '($state = "M")' not in script
assert '/ppp secret remove' not in script
assert '/ip firewall nat remove' not in script

# Simulate the event-cursor contract with multiple clients in one minute.
def scan_events(events, previous, first_run=False):
    after = not previous
    enabled = []
    newest = ""
    for stamp, topics, message, lifecycle in events:
        signature = f"{stamp}|{topics}|{message}"
        legacy = f"{stamp}|{message}"
        newest = signature
        if signature == previous or legacy == previous:
            after = True
        elif after and not first_run:
            if ("ppp" in topics or "l2tp" in topics) and "user " in message and " authentication failed" in message:
                username = message.split("user ", 1)[1].split(" authentication failed", 1)[0]
                if lifecycle.get(username) == "Q":
                    enabled.append(username)
    return enabled, newest

old = ("12:00:00", "ppp,info", "user baseline authentication failed", {})
a = ("12:00:05", "ppp,info", "user camera_one authentication failed", {"camera_one": "Q"})
b = ("12:00:07", "ppp,info", "user camera_two authentication failed", {"camera_two": "Q"})
manual = ("12:00:08", "ppp,info", "user manual_account authentication failed", {"manual_account": "M"})
ssh = ("12:00:09", "system,error", "login failure for user camera_one from 10.0.0.2 via ssh", {"camera_one": "Q"})
# Real RouterOS timestamp formats vary; tests verify identity and ordering only.
first, marker = scan_events([old], "", first_run=True)
assert first == []
found, new_marker = scan_events([old, a, b, manual, ssh], marker)
assert found == ["camera_one", "camera_two"], found
assert new_marker.endswith(ssh[2])

print("VPN AUTORESTORE 2.1.3 PPP LOG CONTRACT OK")
