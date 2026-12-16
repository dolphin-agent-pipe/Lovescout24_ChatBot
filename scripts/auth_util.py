#!/usr/bin/env python3
"""Auth for LoveScout API — lovescout24 MoreLogin profile only."""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
LOVESCOUT24_PROFILE = "lovescout24"
LOVESCOUT24_PHONE_ID = "1742576070042514"  # resolved id
TOKEN_CACHE = ROOT / "scripts" / ".lovescout24_auth_token"
HOST = "https://g3.match.com"
UMID = "99883038-683c-4f44-bb1a-a7fdbb20b068"
UA = "de.friendscout24.android.messaging/26.22.00 Android/15 (Google; resolution 1080x2400)"
REFRESH_TTL = "2700"


def _normalize(token: str) -> str:
    token = token.strip()
    return token if token.startswith("Bearer ") else f"Bearer {token}"


def refresh_auth(previous: str) -> str:
    r = requests.post(
        f"{HOST}/api/auth/refresh",
        headers={
            "Authorization": _normalize(previous),
            "sitecode": "41",
            "User-Agent": UA,
            "UMID": UMID,
            "Accept-Language": "de-DE",
            "Content-Type": "application/json",
            "X-InternalSettings": REFRESH_TTL,
        },
        json={},
        timeout=60,
    )
    if r.status_code != 200:
        raise RuntimeError(f"refresh failed {r.status_code}: {r.text[:300]}")
    token = r.json().get("token") or ""
    if not token:
        raise RuntimeError("refresh missing token")
    return _normalize(token)


def _run_extractor(script: str, *args: str, timeout: int = 180) -> str | None:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / script), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        cwd=str(ROOT),
    )
    out = proc.stdout + proc.stderr
    m = re.search(r"AUTH_TOKEN=(Bearer \S+)", out)
    return m.group(1) if m else None


def fresh_auth(profile: str = LOVESCOUT24_PROFILE) -> str:
    token = _run_extractor(
        "extract_auth_token.py",
        "--profile",
        profile,
        timeout=660,
    )
    if token:
        return token

    if TOKEN_CACHE.is_file():
        cached = _normalize(TOKEN_CACHE.read_text(encoding="utf-8"))
        try:
            token = refresh_auth(cached)
            TOKEN_CACHE.write_text(token, encoding="utf-8")
            return token
        except RuntimeError:
            pass

    token = _run_extractor("extract_token_now.py")
    if token:
        return token

    env_tok = os.environ.get("LOVESCOUT_AUTH_TOKEN", "").strip()
    if env_tok:
        return _normalize(env_tok)

    raise RuntimeError(
        "no lovescout24 auth; keep cloud phone on, open LoveScout app, run "
        "scripts/extract_auth_token.py lovescout24"
    )
