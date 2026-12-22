"""Checks that an expired token is not sent, a blacklisted person is disliked,
and chat replies only when the other person spoke last.
"""
from __future__ import annotations

import base64
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from lovescout.api import SessionExpired, cached_token, token_expiry
from lovescout.chat_job import _consider
from lovescout.conversation import next_outbound
from lovescout.history import finished_count
from lovescout.likes_job import run_likes
from lovescout.matches_job import refresh_profile
from lovescout.reply import InboundMessage, Outbound


def _jwt(payload: dict) -> str:
    def seg(data: dict) -> str:
        raw = base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=")
        return raw.decode()

    return seg({"alg": "none"}) + "." + seg(payload) + ".x"


class _Store:
    def __init__(self, profile: dict) -> None:
        self.profile = dict(profile)

    def get(self, profile_id: str) -> dict | None:
        if self.profile.get("id") != profile_id:
            return None
        return dict(self.profile)

    def update(self, profile_id: str, **fields: object) -> dict | None:
        if self.profile.get("id") != profile_id:
            return None
        self.profile.update(fields)
        return dict(self.profile)


class TokenExpiryTests(unittest.TestCase):
    def test_cached_token_refuses_expired_and_keeps_a_live_one(self) -> None:
        now = int(time.time())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def cache_path(profile: str) -> Path:
                return root / f".{profile.strip().lower()}_auth_token"

            with patch("extract_auth_token.token_cache_path", cache_path):
                cache_path("acct").write_text(_jwt({"exp": now - 60, "sub": "self"}), encoding="utf-8")
                with self.assertRaises(SessionExpired):
                    cached_token("acct")

                cache_path("acct").write_text(_jwt({"exp": now + 10, "sub": "self"}), encoding="utf-8")
                with self.assertRaises(SessionExpired):
                    cached_token("acct")

                cache_path("acct").write_text(_jwt({"exp": now + 45, "sub": "self"}), encoding="utf-8")
                with self.assertRaises(SessionExpired):
                    cached_token("acct")

                live = _jwt({"exp": now + 3600, "sub": "self"})
                cache_path("acct").write_text(live, encoding="utf-8")
                loaded = cached_token("acct")
                self.assertEqual(token_expiry(loaded), now + 3600)

    def test_match_count_does_not_send_expired_or_unreadable_token(self) -> None:
        now = int(time.time())
        profile = {
            "id": "p1",
            "auth_status": "ok",
            "token_profile": "acct",
            "profile_name": "acct",
            "chat_status": "off",
        }
        store = _Store(profile)
        sent: list[str] = []
        held: list[str] = []

        def get(url: str, headers: dict | None = None, timeout: int = 0, proxies: dict | None = None) -> object:
            del url, timeout, proxies
            sent.append((headers or {}).get("Authorization", ""))
            response = type("R", (), {})()
            response.status_code = 200
            response.json = lambda: {"matches": 1}
            return response

        def hold(profile_row: dict, when: str) -> None:
            del profile_row
            held.append(when)

        cases = {
            "expired": _jwt({"exp": now - 120}),
            "soon": _jwt({"exp": now + 45}),
            "blank": _jwt({"sub": "self"}),
        }
        for name, token in cases.items():
            with self.subTest(name=name):
                sent.clear()
                held.clear()
                store.profile = dict(profile)
                with (
                    patch("lovescout.matches_job.store", store),
                    patch("lovescout.matches_job.read_saved_token", return_value=token),
                    patch("lovescout.matches_job._handle_expired", hold),
                    patch("lovescout.matches_job.requests.get", get),
                    patch("lovescout.matches_job.proxies_for_phone", return_value={}),
                ):
                    refresh_profile("p1")
                self.assertEqual(sent, [])

        live = _jwt({"exp": now + 3600})
        sent.clear()
        with (
            patch("lovescout.matches_job.store", store),
            patch("lovescout.matches_job.read_saved_token", return_value=live),
            patch("lovescout.matches_job._handle_expired", hold),
            patch("lovescout.matches_job.requests.get", get),
            patch("lovescout.matches_job.proxies_for_phone", return_value={}),
        ):
            refresh_profile("p1")
        self.assertEqual(len(sent), 1)
        self.assertEqual(store.profile.get("match_count"), 1)

    def test_refresh_waits_two_minutes_before_extract(self) -> None:
        from datetime import datetime, timedelta, timezone

        from lovescout.matches_job import pause_for_refresh, start_due_refreshes

        store = _Store(
            {
                "id": "p1",
                "auth_status": "ok",
                "chat_status": "running",
                "likes_status": "running",
                "likes_target": 200,
                "likes_sent": 40,
                "token_profile": "acct",
            }
        )
        queued: list[str] = []

        def public_profiles() -> list[dict]:
            return [dict(store.profile)]

        store.public_profiles = public_profiles  # type: ignore[attr-defined]
        with (
            patch("lovescout.matches_job.store", store),
            patch("lovescout.runner.runner.enqueue_auth", side_effect=lambda profile_id: queued.append(profile_id)),
        ):
            pause_for_refresh("p1", "2026-12-22T10:00:00+00:00")
            self.assertEqual(queued, [])
            self.assertEqual(store.profile.get("chat_status"), "off")
            self.assertTrue(store.profile.get("chat_resume"))
            self.assertTrue(store.profile.get("likes_resume"))
            self.assertEqual(store.profile.get("auth_status"), "failed")
            start_due_refreshes()
            self.assertEqual(queued, [])
            store.profile["token_refresh_at"] = (
                datetime.now(timezone.utc) - timedelta(seconds=1)
            ).replace(microsecond=0).isoformat()
            start_due_refreshes()
            self.assertEqual(queued, ["p1"])


class BlacklistSkipTests(unittest.TestCase):
    def test_blacklisted_user_is_disliked_not_liked(self) -> None:
        store = _Store(
            {
                "id": "p1",
                "auth_status": "ok",
                "token_profile": "acct",
                "profile_name": "acct",
                "likes_target": 1,
                "likes_status": "running",
            }
        )
        liked: list[str] = []
        disliked: list[str] = []

        def contains(user_id: str) -> bool:
            return user_id == "blocked-user"

        def fetch_recommended(auth: str, search_state: dict, proxies: dict | None = None) -> list[dict]:
            del auth, search_state, proxies
            return [{"userId": "blocked-user"}, {"userId": "open-user"}]

        def like_user(auth: str, user_id: str, tracking: str | None, proxies: dict | None = None) -> tuple[int, dict]:
            del auth, tracking, proxies
            liked.append(user_id)
            return 200, {"likesRemaining": 10}

        def dislike_user(auth: str, user_id: str, tracking: str | None, proxies: dict | None = None) -> tuple[int, dict]:
            del auth, tracking, proxies
            disliked.append(user_id)
            return 200, {}

        with (
            patch("lovescout.likes_job.store", store),
            patch("lovescout.likes_job.cached_token", return_value="Bearer live"),
            patch("lovescout.likes_job.proxies_for_phone", return_value={}),
            patch("lovescout.likes_job.blacklist_contains", contains),
            patch("lovescout.likes_job.fetch_recommended", fetch_recommended),
            patch("lovescout.likes_job.like_user", like_user),
            patch("lovescout.likes_job.dislike_user", dislike_user),
            patch("lovescout.likes_job.DISLIKE_CHANCE", 0),
            patch("lovescout.likes_job._pause", return_value=True),
            patch("lovescout.likes_job.time.sleep"),
        ):
            run_likes("p1", lambda _message: None)

        self.assertEqual(disliked, ["blocked-user"])
        self.assertEqual(liked, ["open-user"])
        reason = store.profile.get("likes_reason") or ""
        self.assertIn("already on the blacklist", reason)
        self.assertNotIn("skipped", reason)


class ReplyTurnTests(unittest.TestCase):
    def _run(self, messages: list[dict]) -> tuple[list[str], int]:
        store = _Store(
            {
                "id": "p1",
                "email": "lovescout24",
                "profile_name": "acct",
                "token_profile": "acct",
                "auth_status": "ok",
                "chat_status": "running",
                "chat_replies": 0,
            }
        )
        sent: list[str] = []
        reply = _ReadyReply()

        def capture(auth: str, user_id: str, text: str, proxies: dict | None = None) -> None:
            del auth, user_id, proxies
            sent.append(text)

        with (
            patch("lovescout.chat_job.store", store),
            patch("lovescout.chat_job._still_on", return_value=True),
            patch("lovescout.chat_job._require_auth", return_value="Bearer live"),
            patch("lovescout.chat_job._sleep_while_on", return_value=True),
            patch("lovescout.chat_job.fetch_thread", return_value=messages),
            patch("lovescout.chat_job.proxies_for_phone", return_value={}),
            patch("lovescout.chat_job.send_message", capture),
            patch("lovescout.chat_job.add_to_blacklist", return_value=True),
            patch("lovescout.chat_job.remember", side_effect=lambda *_a, **_k: [
                {"role": "them" if m.get("direction") in (2, "2") else "us", "text": m.get("content") or ""}
                for m in messages
            ]),
            patch("lovescout.chat_job.append_sent"),
        ):
            _consider(
                store.profile,
                "Bearer live",
                "self-user",
                {"userId": "person-1", "handle": "Alex"},
                {},
                reply,
            )
        return sent, reply.calls

    def test_no_reply_when_we_spoke_last(self) -> None:
        sent, calls = self._run(
            [
                {"id": "1", "sentDate": "2026-01-01T00:00:00", "direction": 2, "content": "hi", "senderUserId": "them"},
                {"id": "2", "sentDate": "2026-01-01T00:01:00", "direction": 1, "content": "already replied", "senderUserId": "self-user"},
            ]
        )
        self.assertEqual(sent, [])
        self.assertEqual(calls, 0)

    def test_reply_when_they_spoke_last(self) -> None:
        sent, calls = self._run(
            [
                {"id": "1", "sentDate": "2026-01-01T00:00:00", "direction": 1, "content": "hello", "senderUserId": "self-user"},
                {"id": "2", "sentDate": "2026-01-01T00:01:00", "direction": 2, "content": "your turn", "senderUserId": "them"},
            ]
        )
        self.assertEqual(calls, 1)
        self.assertEqual(sent, ["pong"])

    def test_model_skips_when_our_message_is_newest(self) -> None:
        waiting = InboundMessage(
            email="lovescout24",
            profile_name="acct",
            other_user_id="person-1",
            other_handle="Alex",
            message_id="2",
            text="already replied",
            history=[
                {"role": "them", "text": "hi"},
                {"role": "us", "text": "already replied"},
            ],
        )
        self.assertIsNone(next_outbound(waiting))

        their_turn = InboundMessage(
            email="lovescout24",
            profile_name="acct",
            other_user_id="person-1",
            other_handle="Alex",
            message_id="2",
            text="???",
            history=[{"role": "them", "text": "???"}],
        )
        outbound = next_outbound(their_turn)
        self.assertIsNotNone(outbound)
        assert outbound is not None
        self.assertTrue(outbound.texts)


class FinishedCountTests(unittest.TestCase):
    def test_new_profile_starts_at_zero_finished(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = root / "old-profile"
            old.mkdir()
            (old / "alice.json").write_text(
                json.dumps(
                    {
                        "user_id": "alice",
                        "handle": "Alice",
                        "messages": [{"id": "1", "role": "us", "text": "fastverliebt.de", "at": ""}],
                    }
                ),
                encoding="utf-8",
            )
            progress = {
                "alice": {"closed": True},
                "orphan-1": {"closed": True},
                "orphan-2": {"closed": True},
            }
            with (
                patch("lovescout.history._ROOT", root),
                patch("lovescout.history._read_progress", return_value=progress),
            ):
                self.assertEqual(finished_count("new-profile"), 0)
                self.assertEqual(finished_count("old-profile"), 3)


class _ReadyReply:
    REPLY_LOGIC_READY = True
    InboundMessage = InboundMessage

    def __init__(self) -> None:
        self.calls = 0

    def generate_reply(self, message: InboundMessage) -> Outbound:
        del message
        self.calls += 1
        return Outbound(texts=["pong"])

    def note_sent(self, user_id: str, *, cta: bool = False) -> None:
        del user_id, cta


if __name__ == "__main__":
    unittest.main()
