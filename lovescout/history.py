"""Saved chat transcripts, one file per other person under each account."""
from __future__ import annotations

import json
import shutil
import threading
from typing import Any

from lovescout.paths import DATA

_LOCK = threading.RLock()
_ROOT = DATA / "chats"
_MAX_MESSAGES = 1000


def remember(profile_id: str, user_id: str, handle: str, rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Merge newly seen messages into that person's transcript. Oldest first."""
    if not profile_id or not user_id:
        return []
    with _LOCK:
        saved = _read(profile_id, user_id)
        merged = _merge(saved.get("messages") or [], rows)
        _write(profile_id, user_id, handle or saved.get("handle") or user_id, merged)
        return merged


def append_sent(profile_id: str, user_id: str, handle: str, text: str, at: str) -> None:
    """Keep our outgoing text even if the inbox has not returned it yet."""
    cleaned = (text or "").strip()
    if not profile_id or not user_id or not cleaned:
        return
    remember(
        profile_id,
        user_id,
        handle,
        [{"id": "", "role": "us", "text": cleaned, "at": at}],
    )


def delete_account(profile_id: str) -> None:
    if not profile_id:
        return
    path = _ROOT / _safe(profile_id)
    with _LOCK:
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)


def _merge(saved: list[Any], rows: list[dict[str, str]]) -> list[dict[str, str]]:
    by_id: dict[str, dict[str, str]] = {}
    loose: list[dict[str, str]] = []
    for item in saved:
        if not isinstance(item, dict):
            continue
        row = _row(item)
        if not row["text"]:
            continue
        if row["id"]:
            by_id[row["id"]] = row
        else:
            loose.append(row)
    for item in rows:
        row = _row(item)
        if not row["text"]:
            continue
        if row["id"]:
            by_id[row["id"]] = row
            loose = [old for old in loose if not (old["role"] == row["role"] and old["text"] == row["text"])]
        elif not any(old["role"] == row["role"] and old["text"] == row["text"] and old["at"] == row["at"] for old in loose):
            loose.append(row)
    merged = list(by_id.values()) + loose
    merged.sort(key=lambda item: (item.get("at") or "", item.get("id") or ""))
    if len(merged) > _MAX_MESSAGES:
        merged = merged[-_MAX_MESSAGES:]
    return merged


def _row(item: dict) -> dict[str, str]:
    role = "us" if item.get("role") == "us" else "them"
    return {
        "id": str(item.get("id") or ""),
        "role": role,
        "text": str(item.get("text") or "").strip(),
        "at": str(item.get("at") or ""),
    }


def _read(profile_id: str, user_id: str) -> dict[str, Any]:
    path = _path(profile_id, user_id)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _write(profile_id: str, user_id: str, handle: str, messages: list[dict[str, str]]) -> None:
    path = _path(profile_id, user_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(
        {"user_id": user_id, "handle": handle, "messages": messages},
        ensure_ascii=False,
        indent=2,
    )
    tmp = path.with_suffix(".tmp")
    tmp.write_text(payload, encoding="utf-8")
    tmp.replace(path)


def _path(profile_id: str, user_id: str):
    return _ROOT / _safe(profile_id) / f"{_safe(user_id)}.json"


def _safe(value: str) -> str:
    cleaned = "".join(ch for ch in value if ch.isalnum() or ch in "-_")
    if cleaned == value and cleaned:
        return cleaned[:120]
    import hashlib

    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:32]
