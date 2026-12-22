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


def conversation_count(profile_id: str) -> int:
    """Saved chats for this account, including matches that later left the inbox."""
    if not profile_id:
        return 0
    folder = _ROOT / _safe(profile_id)
    if not folder.is_dir():
        return 0
    return sum(1 for path in folder.glob("*.json") if path.is_file())


def finished_count(profile_id: str) -> int:
    """Chats where the bot finished and sent the person to fastverliebt.de."""
    if not profile_id:
        return 0
    progress = _read_progress()
    folder = _ROOT / _safe(profile_id)
    owned: set[str] = set()
    finished: set[str] = set()
    if folder.is_dir():
        for path in folder.glob("*.json"):
            saved = _read_file(path)
            user_id = str(saved.get("user_id") or path.stem)
            if not user_id:
                continue
            owned.add(user_id)
            if _chat_finished(user_id, saved, progress):
                finished.add(user_id)
    # Orphan closed rows in chat_progress.json belong to the only existing
    # chat folder. A brand-new profile has no folder and must start at 0.
    if folder.is_dir() and _profile_folders() <= 1:
        claimed = _claimed_elsewhere(profile_id)
        for user_id, entry in progress.items():
            if user_id in owned or user_id in claimed or user_id in finished:
                continue
            if isinstance(entry, dict) and entry.get("closed"):
                finished.add(str(user_id))
    return len(finished)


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
    return _read_file(_path(profile_id, user_id))


def _read_file(path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _read_progress() -> dict[str, Any]:
    path = DATA / "chat_progress.json"
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _chat_finished(user_id: str, saved: dict[str, Any], progress: dict[str, Any]) -> bool:
    entry = progress.get(user_id)
    if isinstance(entry, dict) and entry.get("closed"):
        return True
    for item in saved.get("messages") or []:
        if not isinstance(item, dict) or item.get("role") != "us":
            continue
        if "fastverliebt.de" in _plain(str(item.get("text") or "")):
            return True
    return False


def _profile_folders() -> int:
    if not _ROOT.is_dir():
        return 0
    return sum(1 for folder in _ROOT.iterdir() if folder.is_dir())


def _claimed_elsewhere(profile_id: str) -> set[str]:
    claimed: set[str] = set()
    if not _ROOT.is_dir():
        return claimed
    mine = _safe(profile_id)
    for folder in _ROOT.iterdir():
        if not folder.is_dir() or folder.name == mine:
            continue
        for path in folder.glob("*.json"):
            saved = _read_file(path)
            user_id = str(saved.get("user_id") or path.stem)
            if user_id:
                claimed.add(user_id)
    return claimed


def _plain(text: str) -> str:
    chars: list[str] = []
    for char in text:
        code = ord(char)
        if 0x1D5A0 <= code <= 0x1D5B9:
            chars.append(chr(ord("A") + code - 0x1D5A0))
        elif 0x1D5BA <= code <= 0x1D5D3:
            chars.append(chr(ord("a") + code - 0x1D5BA))
        elif 0x1D7E2 <= code <= 0x1D7EB:
            chars.append(chr(ord("0") + code - 0x1D7E2))
        else:
            chars.append(char)
    return "".join(chars).lower()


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
