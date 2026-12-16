#!/usr/bin/env python3
"""Extract LoveScout JWT from a logged-in MoreLogin cloud phone (Open API)."""
from __future__ import annotations

import argparse
import base64
import json
import re
import sys
import time
from pathlib import Path

import requests

from morelogin_openapi import (
    api_headers,
    ensure_phone_ready,
    exe_command,
    resolve_profile,
    power_off,
)

PKG = "de.friendscout24.android.messaging"
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PROFILE = "lovescout24"
HOST = "https://g3.match.com"
UA = "de.friendscout24.android.messaging/26.22.00 Android/15 (Google; resolution 1080x2400)"
UMID = "99883038-683c-4f44-bb1a-a7fdbb20b068"
GREP_CMD = (
    "grep -rahoE 'eyJ[A-Za-z0-9._-]+\\.[A-Za-z0-9._-]+\\.[A-Za-z0-9._-]+' "
    f"/data/data/{PKG} 2>/dev/null | head -60"
)


def token_cache_path(profile: str) -> Path:
    key = profile.strip().lower()
    return ROOT / "scripts" / f".{key}_auth_token"


def is_lovescout_jwt(jwt: str) -> bool:
    try:
        payload = jwt.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
    except (IndexError, json.JSONDecodeError, ValueError):
        return False
    return claims.get("aud") == "coreapi" and claims.get("siteCode") == 41


def pick_token(blob: str) -> str | None:
    for m in re.findall(r"Bearer eyJ[A-Za-z0-9._-]+", blob):
        jwt = m.split(" ", 1)[1]
        if is_lovescout_jwt(jwt):
            return m
    for jwt in re.findall(
        r"eyJ[A-Za-z0-9._-]+\.[A-Za-z0-9._-]+\.[A-Za-z0-9._-]+", blob
    ):
        if is_lovescout_jwt(jwt):
            return f"Bearer {jwt}"
    return None


def launch_lovescout(base: str, h: dict[str, str], phone_id: str, log=print) -> None:
    launch = (
        f"monkey -p {PKG} -c android.intent.category.LAUNCHER 1 >/dev/null 2>&1; "
        f"pidof {PKG} || true"
    )
    code, out = exe_command(base, h, phone_id, launch)
    if code != 0:
        raise RuntimeError(f"launch failed api code {code}")
    log(f"LoveScout launch pid: {out or '(starting)'}")
    time.sleep(8)
    code, out = exe_command(base, h, phone_id, f"pidof {PKG}")
    log(f"LoveScout pid after wait: {out or '(not running — log in on device)'}")


def scrape_token(base: str, h: dict[str, str], phone_id: str) -> str | None:
    code, blob = exe_command(base, h, phone_id, GREP_CMD)
    if code != 0:
        return None
    return pick_token(blob)


def verify_token(token: str) -> bool:
    r = requests.post(
        f"{HOST}/api/v3/search/recommended",
        headers={
            "Authorization": token,
            "sitecode": "41",
            "User-Agent": UA,
            "UMID": UMID,
            "Accept-Language": "de-DE",
            "Content-Type": "application/json",
        },
        json={},
        timeout=60,
    )
    return r.status_code == 200


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Power on cloud phone (if needed), open LoveScout, extract auth JWT"
    )
    p.add_argument(
        "profile",
        nargs="?",
        default=None,
        metavar="PROFILE",
        help="MoreLogin cloud phone profile name (envName), e.g. lovescout24",
    )
    p.add_argument(
        "--profile",
        dest="profile_flag",
        default=None,
        help="Profile name if not passed positionally (default: lovescout24)",
    )
    p.add_argument(
        "--no-power-on",
        action="store_true",
        help="Do not call powerOn; fail if phone is off",
    )
    p.add_argument(
        "--skip-launch",
        action="store_true",
        help="Do not start the LoveScout app (must already be running / logged in)",
    )
    p.add_argument(
        "--cache",
        type=Path,
        default=None,
        help="Where to write token (default: scripts/.<profile>_auth_token)",
    )
    p.add_argument(
        "--no-verify",
        action="store_true",
        help="Skip POST /api/v3/search/recommended check",
    )
    p.add_argument(
        "--retries",
        type=int,
        default=3,
        help="Token scrape attempts (re-launch app between tries)",
    )
    p.add_argument(
        "--keep-on",
        action="store_true",
        help="Leave cloud phone powered on after success (default: powerOff)",
    )
    return p.parse_args()


def log(msg: str) -> None:
    print(msg)


def main() -> int:
    args = parse_args()
    profile = (args.profile or args.profile_flag or DEFAULT_PROFILE).strip()
    base, h = api_headers()
    phone_id = resolve_profile(base, h, profile)
    log(f"profile {profile!r} -> cloud phone id {phone_id}")
    cache = args.cache or token_cache_path(profile)
    ensure_phone_ready(
        base,
        h,
        phone_id,
        allow_power_on=not args.no_power_on,
        log=log,
    )
    token: str | None = None
    for attempt in range(1, args.retries + 1):
        log(f"extract attempt {attempt}/{args.retries}")
        if not args.skip_launch:
            launch_lovescout(base, h, phone_id, log=log)
        else:
            time.sleep(2)
        token = scrape_token(base, h, phone_id)
        if token:
            break
        time.sleep(5)
    if not token:
        log(
            "no LoveScout JWT in app data — open LoveScout on the phone and log in, then retry"
        )
        return 1
    if not args.no_verify and not verify_token(token):
        log("warning: extracted token failed recommended API check")
    cache.write_text(token, encoding="utf-8")
    log(f"cached -> {cache}")
    print(f"AUTH_TOKEN={token}")
    print(f"AUTH_TOKEN_LEN={len(token)}")
    if not args.keep_on:
        log(f"powering off profile {profile!r}…")
        power_off(base, h, phone_id)
        log("cloud phone powered off")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
