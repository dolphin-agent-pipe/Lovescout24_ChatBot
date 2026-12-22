"""Persistent account list. Tokens stay in the script cache files, not here."""
from __future__ import annotations

import json
import threading
import time
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any

from lovescout.paths import DATA

STORE_PATH = DATA / "profiles.json"


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def new_profile(email: str, profile_name: str) -> dict[str, Any]:
    return {
        "id": str(uuid.uuid4()),
        "email": email,
        "profile_name": profile_name,
        "phone_id": "",
        "token_profile": "",
        "auth_status": "idle",
        "auth_reason": "",
        "auth_at": None,
        "auth_expires_at": None,
        "likes_target": 200,
        "likes_status": "idle",
        "likes_sent": 0,
        "likes_failed": 0,
        "likes_mutual": 0,
        "likes_remaining": None,
        "likes_reason": "",
        "likes_at": None,
        "chat_status": "off",
        "chat_reason": "",
        "chat_resume": False,
        "chat_replies": 0,
        "chat_last_inbound": "",
        "chat_last_reply": "",
        "chat_at": None,
        "match_count": None,
        "match_count_at": None,
        "match_count_reason": "",
        "account_status": "",
        "inactive_at": None,
        "token_expired_at": None,
        "token_refresh_at": None,
        "likes_resume": False,
        "auth_auto_at": None,
    }


class Store:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._data: dict[str, Any] = {"profiles": [], "chat": {}}
        self.load()

    def load(self) -> None:
        with self._lock:
            if STORE_PATH.is_file():
                try:
                    raw = json.loads(STORE_PATH.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    raw = {}
                if isinstance(raw, dict):
                    self._data["profiles"] = list(raw.get("profiles") or [])
                    self._data["chat"] = dict(raw.get("chat") or {})
            self._normalize_interrupted()
            for profile in self._data["profiles"]:
                profile.setdefault("match_count", None)
                profile.setdefault("match_count_at", None)
                profile.setdefault("match_count_reason", "")
                profile.setdefault("account_status", "")
                profile.setdefault("inactive_at", None)
                profile.setdefault("token_expired_at", None)
                profile.setdefault("token_refresh_at", None)
                profile.setdefault("likes_resume", False)
                profile.setdefault("auth_auto_at", None)
                profile.setdefault("chat_resume", False)
            self._save()

    def _normalize_interrupted(self) -> None:
        for profile in self._data["profiles"]:
            if profile.get("auth_status") in ("running", "queued"):
                profile["auth_status"] = "idle"
                profile["auth_reason"] = "Stopped when the app closed. Extract again."
            if profile.get("likes_status") in ("running", "queued"):
                sent = int(profile.get("likes_sent") or 0)
                profile["likes_status"] = "off"
                profile["likes_reason"] = f"Stopped when the app closed after {sent} likes."
                profile["likes_resume"] = False
            if profile.get("chat_status") == "running":
                profile["chat_status"] = "off"
                profile["chat_reason"] = "Stopped when the app closed. Start chat again."

    def _save(self) -> None:
        DATA.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self._data, indent=2, ensure_ascii=False)
        tmp = STORE_PATH.with_suffix(".tmp")
        tmp.write_text(payload, encoding="utf-8")
        last_error: PermissionError | None = None
        for attempt in range(8):
            try:
                tmp.replace(STORE_PATH)
                return
            except PermissionError as exc:
                last_error = exc
                time.sleep(0.15 * (attempt + 1))
        if last_error is not None:
            raise last_error

    def public_profiles(self) -> list[dict[str, Any]]:
        with self._lock:
            return [deepcopy(p) for p in self._data["profiles"]]

    def get(self, profile_id: str) -> dict[str, Any] | None:
        with self._lock:
            found = self._find(profile_id)
            return deepcopy(found) if found else None

    def _find(self, profile_id: str) -> dict[str, Any] | None:
        for profile in self._data["profiles"]:
            if profile.get("id") == profile_id:
                return profile
        return None

    def update(self, profile_id: str, **fields: Any) -> dict[str, Any] | None:
        with self._lock:
            profile = self._find(profile_id)
            if profile is None:
                return None
            profile.update(fields)
            self._save()
            return deepcopy(profile)

    def remove(self, profile_id: str) -> bool:
        with self._lock:
            before = len(self._data["profiles"])
            self._data["profiles"] = [
                p for p in self._data["profiles"] if p.get("id") != profile_id
            ]
            self._data["chat"].pop(profile_id, None)
            if len(self._data["profiles"]) == before:
                return False
            self._save()
            return True

    def upsert_accounts(self, rows: list[tuple[str, str]]) -> dict[str, int]:
        """Insert new profiles. An existing label keeps its row; a new cloud phone name replaces it."""
        added = updated = 0
        with self._lock:
            by_email = {p["email"].casefold(): p for p in self._data["profiles"]}
            for email, profile_name in rows:
                current = by_email.get(email.casefold())
                if current is None:
                    profile = new_profile(email, profile_name)
                    self._data["profiles"].append(profile)
                    by_email[email.casefold()] = profile
                    added += 1
                    continue
                if profile_name and profile_name != current.get("profile_name"):
                    current["profile_name"] = profile_name
                    current["phone_id"] = ""
                    current["token_profile"] = ""
                    current["auth_status"] = "idle"
                    current["auth_reason"] = "Profile name changed. Extract the token again."
                    current["auth_at"] = None
                    current["auth_expires_at"] = None
                    current["chat_status"] = "off"
                    current["chat_reason"] = ""
                    self._data["chat"].pop(current["id"], None)
                    updated += 1
            self._save()
        return {"added": added, "updated": updated}

    def set_profile_name(self, profile_id: str, profile_name: str) -> dict[str, Any] | None:
        with self._lock:
            profile = self._find(profile_id)
            if profile is None:
                return None
            profile_name = profile_name.strip()
            if profile_name == profile.get("profile_name"):
                return deepcopy(profile)
            profile["profile_name"] = profile_name
            profile["phone_id"] = ""
            profile["token_profile"] = ""
            profile["auth_status"] = "idle"
            profile["auth_reason"] = "Profile name changed. Extract the token again."
            profile["auth_at"] = None
            profile["auth_expires_at"] = None
            profile["token_expired_at"] = None
            profile["auth_auto_at"] = None
            profile["chat_resume"] = False
            if profile.get("chat_status") == "running":
                profile["chat_status"] = "off"
                profile["chat_reason"] = "Profile name changed. Extract the token again."
            self._data["chat"].pop(profile_id, None)
            self._save()
            return deepcopy(profile)

    def set_likes_target(self, profile_id: str, target: int) -> dict[str, Any] | None:
        with self._lock:
            profile = self._find(profile_id)
            if profile is None:
                return None
            profile["likes_target"] = target
            self._save()
            return deepcopy(profile)

    def chat_state(self, profile_id: str) -> dict[str, Any]:
        with self._lock:
            state = self._data["chat"].get(profile_id)
            if not isinstance(state, dict):
                state = {
                    "seeded": False,
                    "snapshot": {},
                    "unanswered": {},
                    "logic_ready": False,
                    "backlog_done": False,
                }
                self._data["chat"][profile_id] = state
            state.setdefault("seeded", False)
            state.setdefault("snapshot", {})
            state.setdefault("unanswered", {})
            state.setdefault("logic_ready", False)
            state.setdefault("backlog_done", False)
            return deepcopy(state)

    def save_chat_state(self, profile_id: str, state: dict[str, Any]) -> None:
        with self._lock:
            self._data["chat"][profile_id] = state
            self._save()

    def reset_chat_cursor(self, profile_id: str) -> None:
        with self._lock:
            self._data["chat"][profile_id] = {
                "seeded": False,
                "snapshot": {},
                "unanswered": {},
                "logic_ready": False,
                "backlog_done": False,
            }
            self._save()

    def mark_auth_failed(
        self,
        profile_id: str,
        reason: str,
        *,
        fail_likes: bool = False,
        resume_chat: bool = False,
    ) -> None:
        with self._lock:
            profile = self._find(profile_id)
            if profile is None:
                return
            profile["auth_status"] = "failed"
            profile["auth_reason"] = reason
            profile["auth_at"] = utc_now()
            profile["auth_expires_at"] = None
            if fail_likes and profile.get("likes_status") in ("running", "queued"):
                profile["likes_status"] = "failed"
                profile["likes_reason"] = reason
            if profile.get("chat_status") == "running":
                profile["chat_status"] = "off"
                if resume_chat:
                    profile["chat_reason"] = "Paused while the token updates."
                    profile["chat_resume"] = True
                else:
                    profile["chat_reason"] = "Stopped after LoveScout rejected the session."
                    profile["chat_resume"] = False
            self._save()

    def resume_chat_after_token(self, profile_id: str) -> None:
        """Turn chat back on when it was only paused for a token refresh."""
        with self._lock:
            profile = self._find(profile_id)
            if profile is None or not profile.get("chat_resume"):
                return
            if profile.get("auth_status") != "ok" or profile.get("account_status") in ("inactive", "blocked"):
                return
            profile["chat_resume"] = False
            profile["chat_status"] = "running"
            profile["chat_reason"] = "Watching for new messages."
            self._save()

    def running_chats(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                deepcopy(p)
                for p in self._data["profiles"]
                if p.get("chat_status") == "running" and p.get("auth_status") == "ok"
            ]


store = Store()
