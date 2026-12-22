"""Token extract and likes run one thread per profile. Chat polls on its own thread."""
from __future__ import annotations

import threading
import traceback

from lovescout.auth_job import run_auth
from lovescout.chat_job import chat_loop
from lovescout.likes_job import run_likes
from lovescout.matches_job import match_count_loop
from lovescout.store import store


class JobRunner:
    def __init__(self) -> None:
        self._chat_stop = threading.Event()
        self._match_stop = threading.Event()
        self._activity: dict[str, str] = {}
        self._activity_lock = threading.Lock()
        self._chat = threading.Thread(
            target=chat_loop, args=(self._chat_stop,), name="lovescout-chat", daemon=True
        )
        self._matches = threading.Thread(
            target=match_count_loop, args=(self._match_stop,), name="lovescout-matches", daemon=True
        )
        self._started = False

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        self._chat.start()
        self._matches.start()

    def activity(self) -> str:
        with self._activity_lock:
            parts = [text for text in self._activity.values() if text]
        return " · ".join(parts)

    def _set_activity(self, profile_id: str, text: str) -> None:
        with self._activity_lock:
            if text:
                self._activity[profile_id] = text
            else:
                self._activity.pop(profile_id, None)

    def enqueue_auth(self, profile_id: str) -> str | None:
        return self._enqueue("auth", profile_id)

    def enqueue_likes(self, profile_id: str) -> str | None:
        profile = store.get(profile_id)
        if profile is None:
            return "Account not found."
        if profile.get("auth_status") != "ok":
            return profile.get("auth_reason") or "Extract a working auth token before sending likes."
        if profile.get("token_expired_at"):
            return "Token expired. Extract a new one before sending likes."
        if profile.get("account_status") in ("inactive", "blocked"):
            return profile.get("match_count_reason") or "Blocked."
        from lovescout.likes_job import _should_resume

        target = int(profile.get("likes_target") or 200)
        if _should_resume(profile, target):
            store.update(profile_id, likes_resume=True)
        return self._enqueue("likes", profile_id)

    def stop_likes(self, profile_id: str) -> str | None:
        profile = store.get(profile_id)
        if profile is None:
            return "Account not found."
        status = profile.get("likes_status")
        pending = bool(profile.get("likes_resume"))
        if status not in ("queued", "running") and not pending:
            return "Likes are not running."
        sent = int(profile.get("likes_sent") or 0)
        if status in ("queued", "running"):
            store.update(
                profile_id,
                likes_status="off",
                likes_resume=False,
                likes_reason="Stopping…",
            )
        else:
            store.update(
                profile_id,
                likes_status="off",
                likes_resume=False,
                likes_reason=f"Stopped after {sent} likes.",
            )
        return None

    def enqueue_all_auth(self) -> int:
        queued = 0
        for profile in store.public_profiles():
            if profile.get("auth_status") in ("queued", "running"):
                continue
            if profile.get("account_status") == "blocked" or profile.get("token_expired_at"):
                continue
            if self.enqueue_auth(profile["id"]) is None:
                queued += 1
        return queued

    def start_chat(self, profile_id: str) -> str | None:
        profile = store.get(profile_id)
        if profile is None:
            return "Account not found."
        if profile.get("auth_status") != "ok":
            return profile.get("auth_reason") or "Extract a working auth token before starting chat."
        if profile.get("token_expired_at"):
            return "Token expired. Extract a new one before starting chat."
        if profile.get("account_status") in ("inactive", "blocked"):
            return profile.get("match_count_reason") or "Blocked."
        if profile.get("chat_status") == "running":
            return None
        store.reset_chat_cursor(profile_id)
        store.update(
            profile_id,
            chat_status="running",
            chat_reason="Watching for new messages.",
        )
        return None

    def stop_chat(self, profile_id: str) -> str | None:
        profile = store.get(profile_id)
        if profile is None:
            return "Account not found."
        store.update(profile_id, chat_status="off", chat_reason="Stopped.", chat_resume=False)
        return None

    def _enqueue(self, kind: str, profile_id: str) -> str | None:
        profile = store.get(profile_id)
        if profile is None:
            return "Account not found."
        status_key = "auth_status" if kind == "auth" else "likes_status"
        reason_key = "auth_reason" if kind == "auth" else "likes_reason"
        if profile.get(status_key) in ("queued", "running"):
            return "That job is already running."
        store.update(profile_id, **{status_key: "queued", reason_key: "Queued."})
        thread = threading.Thread(
            target=self._run_job,
            args=(kind, profile_id),
            name=f"lovescout-{kind}-{profile_id[:8]}",
            daemon=True,
        )
        thread.start()
        return None

    def _run_job(self, kind: str, profile_id: str) -> None:
        profile = store.get(profile_id)
        if profile is None:
            return
        email = profile.get("email") or profile_id
        try:
            if kind == "auth":
                self._run_auth(profile_id, email)
            elif kind == "likes":
                self._run_likes(profile_id, email)
        except Exception:
            traceback.print_exc()
            if kind == "auth":
                store.update(
                    profile_id,
                    auth_status="failed",
                    auth_reason="Unexpected error while extracting the token. See the server log.",
                )
            else:
                store.update(
                    profile_id,
                    likes_status="failed",
                    likes_reason="Unexpected error while sending likes. See the server log.",
                )
        finally:
            self._set_activity(profile_id, "")

    def _run_auth(self, profile_id: str, email: str) -> None:
        store.update(profile_id, auth_status="running", auth_reason="Starting…")

        def progress(message: str) -> None:
            self._set_activity(profile_id, f"{email}: {message}")
            current = store.get(profile_id)
            if current and current.get("auth_status") in ("queued", "running"):
                store.update(profile_id, auth_status="running", auth_reason=message)

        run_auth(profile_id, progress)

    def _run_likes(self, profile_id: str, email: str) -> None:
        current = store.get(profile_id)
        if current is None or current.get("likes_status") == "off":
            return
        store.update(profile_id, likes_status="running", likes_reason="Starting…")

        def progress(message: str) -> None:
            self._set_activity(profile_id, f"{email}: {message}")
            current = store.get(profile_id)
            if current and current.get("likes_status") in ("queued", "running"):
                store.update(profile_id, likes_status="running", likes_reason=message)

        run_likes(profile_id, progress)


runner = JobRunner()
