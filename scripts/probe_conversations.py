#!/usr/bin/env python3
"""Probe LoveScout APIs for conversation list + thread."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import requests

HOST = "https://g3.match.com"
UA = "de.friendscout24.android.messaging/26.22.00 Android/15 (Google; resolution 1080x2400)"
UMID = "99883038-683c-4f44-bb1a-a7fdbb20b068"
ROOT = Path(__file__).resolve().parent


def hdrs(token: str) -> dict[str, str]:
    t = token.strip()
    if not t.startswith("Bearer "):
        t = f"Bearer {t}"
    return {
        "Authorization": t,
        "sitecode": "41",
        "User-Agent": UA,
        "UMID": UMID,
        "Accept-Language": "de-DE",
        "Accept": "application/json",
    }


def summarize_matches(label: str, data: dict) -> str | None:
    block = data.get("matches") or {}
    items = block.get("items") or []
    total = block.get("totalItems", len(items))
    print(f"{label}: totalItems={total} page={len(items)}")
    uid = None
    for it in items[:5]:
        snippet = (it.get("messageText") or it.get("matchText") or "")[:50]
        print(
            f"  {it.get('userId')} handle={it.get('handle')!r} "
            f"unread={it.get('isUnread')} text={snippet!r}"
        )
        if it.get("userId"):
            uid = it["userId"]
    return uid


def probe_account(name: str, cache: Path) -> None:
    print(f"\n========== {name} ==========")
    h = hdrs(cache.read_text(encoding="utf-8"))
    uid = None
    requests_specs = [
        (
            "inbox matchType=2 (Matches)",
            f"{HOST}/api/presentation/matches",
            {
                "matchType": 2,
                "pageIndex": 0,
                "pageSize": 50,
                "includeExpertConversations": "true",
                "includePendingMatches": "true",
                "includeDateDetailsStatus": "true",
                "includeSelfieVerificationStatus": "true",
            },
        ),
        (
            "chats matchType=9 (SentReceivedMessages)",
            f"{HOST}/api/presentation/matches",
            {
                "matchType": 9,
                "pageIndex": 0,
                "pageSize": 50,
                "includePendingMatches": "false",
                "includeExpertConversations": "true",
                "includeSelfieVerificationStatus": "true",
            },
        ),
        (
            "chats matchType=14 (MatchesWithMessages)",
            f"{HOST}/api/presentation/matches",
            {
                "matchType": 14,
                "pageIndex": 0,
                "pageSize": 50,
                "includePendingMatches": "false",
                "includeSelfieVerificationStatus": "true",
            },
        ),
        (
            "presentation/messages (no UserId)",
            f"{HOST}/api/presentation/messages",
            {"PageIndex": 0, "PageSize": 20},
        ),
        (
            "api/messages (no UserId)",
            f"{HOST}/api/messages",
            {"PageIndex": 0, "PageSize": 20},
        ),
    ]
    for label, url, params in requests_specs:
        r = requests.get(url, headers=h, params=params, timeout=60)
        print(f"\n--- {label} ---")
        print("GET", url.split(".com")[-1], "->", r.status_code)
        if r.status_code != 200:
            print(r.text[:300])
            continue
        data = r.json()
        if "matches" in data:
            found = summarize_matches(label, data)
            if found and not uid:
                uid = found
        else:
            print("top-level keys:", list(data.keys())[:12])
            items = data.get("items")
            if items is None and isinstance(data.get("messages"), dict):
                items = data["messages"].get("items")
            if isinstance(items, list):
                print("items:", len(items))
                if items:
                    print(" sample:", json.dumps(items[0], ensure_ascii=False)[:400])

    if not uid:
        print("\n(no userId for thread probe)")
        return
    print(f"\n--- thread for userId={uid} ---")
    for label, url, qkey in [
        ("api/messages", f"{HOST}/api/messages", "UserId"),
        ("presentation/messages", f"{HOST}/api/presentation/messages", "UserId"),
    ]:
        r = requests.get(
            url, headers=h, params={qkey: uid, "PageIndex": 0, "PageSize": 15}, timeout=60
        )
        print(label, r.status_code)
        if r.status_code != 200:
            print(r.text[:250])
            continue
        data = r.json()
        items = data.get("items") or []
        if not items and isinstance(data.get("messages"), dict):
            items = data["messages"].get("items") or []
        print(f"  messages: {len(items)}")
        for m in items[:5]:
            print(
                "   ",
                m.get("id"),
                m.get("type"),
                repr((m.get("content") or m.get("text") or "")[:60]),
            )


def main() -> int:
    caches = [
        ("lovescout24-test-1", ROOT / ".lovescout24-test-1_auth_token"),
        ("lovescout24", ROOT / ".lovescout24_auth_token"),
    ]
    for name, path in caches:
        if path.is_file():
            probe_account(name, path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())