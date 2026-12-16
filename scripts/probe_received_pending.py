#!/usr/bin/env python3
"""Diagnose why ReceivedPending items have null userId."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from auth_util import TOKEN_CACHE, refresh_auth  # noqa: E402

HOST = "https://g3.match.com"
UA = "de.friendscout24.android.messaging/26.22.00 Android/15 (Google; resolution 1080x2400)"
UMID = "99883038-683c-4f44-bb1a-a7fdbb20b068"


def hdrs(auth: str) -> dict[str, str]:
    return {
        "Authorization": auth,
        "sitecode": "41",
        "User-Agent": UA,
        "UMID": UMID,
        "Accept-Language": "de-DE",
        "Accept": "application/json",
    }


def main() -> int:
    cached = TOKEN_CACHE.read_text(encoding="utf-8").strip()
    auth = refresh_auth(cached if cached.startswith("Bearer ") else f"Bearer {cached}")

    counts = requests.get(f"{HOST}/api/matches/counts", headers=hdrs(auth), timeout=60)
    print("counts:", counts.status_code, counts.text[:600])
    print()

    param_sets = [
        {"matchType": 0, "IncludePendingMatches": "false"},
        {"matchType": 0, "IncludePendingMatches": "false", "IncludeEnticingReveal": "true"},
        {"matchType": 0, "IncludePendingConnections": "true", "IncludePendingMatches": "false"},
        {"matchType": 17, "IncludePendingMatches": "false"},
    ]
    for params in param_sets:
        p = {**params, "PageIndex": 0, "PageSize": 10}
        r = requests.get(f"{HOST}/api/presentation/matches", headers=hdrs(auth), params=p, timeout=60)
        print("params", params, "->", r.status_code)
        if r.status_code != 200:
            print(r.text[:200])
            continue
        items = (r.json().get("matches") or {}).get("items") or []
        print(f"  n={len(items)}")
        for it in items[:2]:
            brief = {
                "userId": it.get("userId"),
                "userIdHash": (it.get("userIdHash") or "")[:16],
                "handle": it.get("handle"),
                "isMatchHidden": it.get("isMatchHidden"),
                "matchText": it.get("matchText"),
                "matchTextType": it.get("matchTextType"),
                "canSendUserLike": it.get("canSendUserLike"),
                "primaryPhotoUriType": it.get("primaryPhotoUriType"),
                "photo": (it.get("primaryPhotoUri") or "")[:70],
                "reveal": it.get("reveal"),
            }
            print(" ", json.dumps(brief, ensure_ascii=False))

    # subscription / features (common paths)
    for path in [
        "/api/subscriptions",
        "/api/v2/subscriptions",
        "/api/entitlements",
        "/api/features",
        "/api/presentation/subscriptions",
    ]:
        r = requests.get(f"{HOST}{path}", headers=hdrs(auth), timeout=30)
        if r.status_code not in (404, 405):
            print(f"GET {path} -> {r.status_code}", r.text[:200])

    return 0


if __name__ == "__main__":
    raise SystemExit(main())