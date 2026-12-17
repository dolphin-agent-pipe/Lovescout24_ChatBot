"""Checks that an expired token is not sent, a blacklisted person is not liked,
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

        def get(url: str, headers: dict | None = None, timeout: int = 0) -> object:
            del url, timeout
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
            "soon": _jwt({"exp": now + 10}),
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
        ):
            refresh_profile("p1")
        self.assertEqual(len(sent), 1)
        self.assertEqual(store.profile.get("match_count"), 1)


class BlacklistSkipTests(unittest.TestCase):
    def test_like_is_not_sent_to_a_blacklisted_user(self) -> None:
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

        def contains(user_id: str) -> bool:
            return user_id == "blocked-user"

        def fetch_recommended(auth: str, search_state: dict) -> list[dict]:
            del auth, search_state
            return [{"userId": "blocked-user"}, {"userId": "open-user"}]

        def like_user(auth: str, user_id: str, tracking: str | None) -> tuple[int, dict]:
            del auth, tracking
            liked.append(user_id)
            return 200, {"likesRemaining": 10}

        with (
            patch("lovescout.likes_job.store", store),
            patch("lovescout.likes_job.cached_token", return_value="Bearer live"),
            patch("lovescout.likes_job.blacklist_contains", contains),
            patch("lovescout.likes_job.fetch_recommended", fetch_recommended),
            patch("lovescout.likes_job.like_user", like_user),
            patch("lovescout.likes_job.time.sleep"),
        ):
            run_likes("p1", lambda _message: None)

        self.assertEqual(liked, ["open-user"])
        self.assertIn("1 skipped", store.profile.get("likes_reason") or "")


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

        def capture(auth: str, user_id: str, text: str) -> None:
            del auth, user_id
            sent.append(text)

        with (
            patch("lovescout.chat_job.store", store),
            patch("lovescout.chat_job._still_on", return_value=True),
            patch("lovescout.chat_job._require_auth", return_value="Bearer live"),
            patch("lovescout.chat_job._sleep_while_on", return_value=True),
            patch("lovescout.chat_job.fetch_thread", return_value=messages),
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
