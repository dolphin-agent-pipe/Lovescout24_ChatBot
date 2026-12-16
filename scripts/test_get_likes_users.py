#!/usr/bin/env python3
"""Probe lists of users from likes: sent, received, pending."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from auth_util import TOKEN_CACHE, fresh_auth, refresh_auth  # noqa: E402

HOST = "https://g3.match.com"
UMID = "99883038-683c-4f44-bb1a-a7fdbb20b068"
UA = "de.friendscout24.android.messaging/26.22.00 Android/15 (Google; resolution 1080x2400)"

# com.e2p.network...PresentationMatchType
MATCH_TYPES: dict[int, str] = {
    0: "ReceivedPending",
    1: "FreeMatches",
    2: "Matches",
    6: "SentPending",
    7: "ReceivedLikes",
    8: "SentLikes",
    17: "ReceivedPendingLikes",
}


def hdrs(auth: str) -> dict[str, str]:
    return {
        "Authorization": auth,
        "sitecode": "41",
        "User-Agent": UA,
        "UMID": UMID,
        "Accept-Language": "de-DE",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


def auth_token() -> str:
    if TOKEN_CACHE.is_file():
        cached = TOKEN_CACHE.read_text(encoding="utf-8").strip()
        return refresh_auth(cached if cached.startswith("Bearer ") else f"Bearer {cached}")
    return fresh_auth()


def presentation_matches(
    auth: str, match_type: int, page_size: int = 50, *, include_pending: str | None = None
) -> tuple[int, dict]:
    params: dict[str, str | int] = {
        "matchType": match_type,
        "PageIndex": 0,
        "PageSize": page_size,
        "IncludeSelfieVerificationStatus": "true",
    }
    if include_pending is not None:
        params["IncludePendingMatches"] = include_pending
    r = requests.get(
        f"{HOST}/api/presentation/matches",
        headers=hdrs(auth),
        params=params,
        timeout=60,
    )
    if r.status_code != 200:
        return r.status_code, {"error": r.text[:500]}
    return 200, r.json()


def summarize_item(it: dict) -> dict:
    row = {
        "userId": it.get("userId"),
        "handle": it.get("handle"),
        "age": it.get("age"),
        "isUnread": it.get("isUnread"),
        "canSendMessage": it.get("canSendMessage"),
    }
    if it.get("isMatchHidden") or not it.get("userId"):
        row["isMatchHidden"] = it.get("isMatchHidden")
        row["matchText"] = it.get("matchText")
        row["matchTextType"] = it.get("matchTextType")
        row["userIdHash"] = it.get("userIdHash")
    return row


def main() -> int:
    auth = auth_token()
    print("=== GET /api/matches/counts ===")
    rc = requests.get(f"{HOST}/api/matches/counts", headers=hdrs(auth), timeout=60)
    print(rc.status_code, rc.text[:800] if rc.status_code == 200 else rc.text[:300])
    print()

    print("=== GET /api/presentation/matches ===")
    for mt, label in MATCH_TYPES.items():
        code, data = presentation_matches(auth, mt)
        if code == 422 and "IncludePendingMatches" in data.get("error", ""):
            code, data = presentation_matches(auth, mt, include_pending="false")
        if code != 200:
            print(f"matchType={mt:2} ({label}): HTTP {code} {data.get('error', '')[:120]}")
            continue
        block = data.get("matches") or {}
        items = block.get("items") or []
        total = block.get("totalItems", block.get("total", len(items)))
        print(f"matchType={mt:2} ({label}): totalItems={total} page={len(items)}")
        for row in items[:5]:
            print("  ", json.dumps(summarize_item(row), ensure_ascii=False))
        if len(items) > 5:
            print(f"   ... +{len(items) - 5} more on page")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())