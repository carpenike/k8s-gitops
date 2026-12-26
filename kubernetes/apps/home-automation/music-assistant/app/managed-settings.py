"""Init step for Music Assistant (docs/apps/music-assistant.md).

1. Fail closed on an empty volume. Music Assistant creates a new server, with
   a new server_id and no providers, when /data/settings.json is missing. Home
   Assistant's config entry would then point at a stranger. /data/.allow-empty
   lets a deliberate fresh install start.
2. Pin the addresses Music Assistant advertises, as Forge's preStart did with
   jq (hosts/forge/services/music-assistant.nix in carpenike/nix-config):
   - core.webserver base_url: Home Assistant's music_assistant integration
     reconnects to the URL the server advertises, so it must be one Home
     Assistant reaches without the gateway login.
   - core.webserver bind_port: 8095, never the TLS port.
   - core.streams publish_ip: the stream URL players fetch. Left on auto, the
     server would publish the pod address on eth0, which no speaker reaches.
   - core.discovery zeroconf_interfaces: all. The default joins mDNS on the
     default-route interface (eth0) only, so speakers on net1 are never found.

Rewrites settings.json atomically, and only when a value differs. Prints key
names, never values, so provider credentials stay out of the log.
"""

import json
import os
import sys
import tempfile

DATA_DIR = "/data"
SETTINGS = os.path.join(DATA_DIR, "settings.json")
ALLOW_EMPTY = os.path.join(DATA_DIR, ".allow-empty")

WANT = {
    "webserver": {
        "base_url": os.environ["MA_BASE_URL"],
        "bind_port": int(os.environ["MA_BIND_PORT"]),
    },
    "streams": {
        "publish_ip": os.environ["MA_PUBLISH_IP"],
    },
    "discovery": {
        "zeroconf_interfaces": "all",
    },
}


def main() -> int:
    if not os.path.isfile(SETTINGS):
        if os.path.exists(ALLOW_EMPTY):
            print("settings.json missing and .allow-empty present: fresh start")
            return 0
        print(
            "refusing to start: /data/settings.json is missing. Copy Forge's "
            "/var/lib/music-assistant first (docs/apps/music-assistant.md), or "
            "create /data/.allow-empty for a deliberate fresh install.",
            file=sys.stderr,
        )
        return 1

    with open(SETTINGS, encoding="utf-8") as handle:
        config = json.load(handle)

    core = config.setdefault("core", {})
    changed = []
    for domain, values in WANT.items():
        entry = core.setdefault(domain, {})
        entry.setdefault("domain", domain)
        stored = entry.setdefault("values", {})
        for key, value in values.items():
            if stored.get(key) != value:
                stored[key] = value
                changed.append(f"core.{domain}.{key}")

    if not changed:
        print("managed settings already current")
        return 0

    mode = os.stat(SETTINGS).st_mode & 0o777
    fd, tmp = tempfile.mkstemp(prefix="settings.json.", dir=DATA_DIR)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(config, handle, indent=2)
        os.chmod(tmp, mode)
        os.replace(tmp, SETTINGS)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    print("updated " + ", ".join(changed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
