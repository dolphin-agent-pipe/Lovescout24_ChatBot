"""Local LoveScout24 control server. Bind is loopback only."""
from __future__ import annotations

import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from lovescout.accounts import AccountListError, parse_accounts
from lovescout.history import conversation_count, finished_count
from lovescout.runner import runner
from lovescout.store import store

STATIC = Path(__file__).resolve().parent / "static"
HOST = "127.0.0.1"
DEFAULT_PORT = 8765
ID_RE = re.compile(r"^[0-9a-fA-F-]{36}$")
MAX_LIKES = 2000


def state_payload() -> dict:
    profiles = store.public_profiles()
    for profile in profiles:
        profile_id = str(profile.get("id") or "")
        profile["finished_count"] = finished_count(profile_id)
        saved = conversation_count(profile_id)
        live = profile.get("match_count")
        live_count = int(live) if isinstance(live, int) else 0
        profile["match_total"] = max(saved, live_count)
    return {"profiles": profiles, "activity": runner.activity()}


class AppHandler(BaseHTTPRequestHandler):
    server_version = "LoveScout24"

    def log_message(self, fmt: str, *args) -> None:
        print(f"[lovescout] {self.address_string()} {fmt % args}")

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/":
            self._file(STATIC / "index.html", "text/html; charset=utf-8")
            return
        if path == "/app.css":
            self._file(STATIC / "app.css", "text/css; charset=utf-8")
            return
        if path == "/app.js":
            self._file(STATIC / "app.js", "text/javascript; charset=utf-8")
            return
        if path == "/api/state":
            self._json(200, state_payload())
            return
        self._json(404, {"error": "Not found."})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/api/profiles":
            self._add_profiles()
            return
        if path == "/api/profiles/auth-all":
            queued = runner.enqueue_all_auth()
            self._json(200, {**state_payload(), "queued": queued})
            return
        profile_id, action = _profile_action(path)
        if profile_id is None:
            self._json(404, {"error": "Not found."})
            return
        if action == "auth":
            self._job(runner.enqueue_auth(profile_id))
            return
        if action == "likes":
            self._job(runner.enqueue_likes(profile_id))
            return
        if action == "likes/stop":
            self._job(runner.stop_likes(profile_id))
            return
        if action == "chat/start":
            self._job(runner.start_chat(profile_id))
            return
        if action == "chat/stop":
            self._job(runner.stop_chat(profile_id))
            return
        self._json(404, {"error": "Not found."})

    def do_PATCH(self) -> None:  # noqa: N802
        profile_id = _profile_id(urlparse(self.path).path)
        if profile_id is None:
            self._json(404, {"error": "Not found."})
            return
        profile = store.get(profile_id)
        if profile is None:
            self._json(404, {"error": "Account not found."})
            return
        try:
            body = self._body()
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
            return
        if "profile_name" in body:
            if profile.get("auth_status") in ("running", "queued") or profile.get("likes_status") in (
                "running",
                "queued",
            ):
                self._json(409, {"error": "Wait until the current job finishes before renaming this phone."})
                return
            store.set_profile_name(profile_id, str(body.get("profile_name") or ""))
        if "likes_target" in body:
            try:
                target = int(body["likes_target"])
            except (TypeError, ValueError):
                self._json(400, {"error": "Likes must be a number."})
                return
            if target < 1 or target > MAX_LIKES:
                self._json(400, {"error": f"Likes must be between 1 and {MAX_LIKES}."})
                return
            if store.get(profile_id) and (store.get(profile_id) or {}).get("likes_status") in (
                "running",
                "queued",
            ):
                self._json(409, {"error": "Likes are already running."})
                return
            store.set_likes_target(profile_id, target)
        self._json(200, state_payload())

    def do_DELETE(self) -> None:  # noqa: N802
        profile_id = _profile_id(urlparse(self.path).path)
        if profile_id is None:
            self._json(404, {"error": "Not found."})
            return
        profile = store.get(profile_id)
        if profile is None:
            self._json(404, {"error": "Account not found."})
            return
        if profile.get("auth_status") in ("running", "queued") or profile.get("likes_status") in (
            "running",
            "queued",
        ):
            self._json(409, {"error": "Wait until the current job finishes before removing this account."})
            return
        if profile.get("chat_status") == "running":
            runner.stop_chat(profile_id)
        store.remove(profile_id)
        from lovescout.history import delete_account

        delete_account(profile_id)
        self._json(200, state_payload())

    def _add_profiles(self) -> None:
        try:
            body = self._body()
            rows = parse_accounts(str(body.get("text") or ""))
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
            return
        except AccountListError as exc:
            self._json(400, {"error": str(exc)})
            return
        result = store.upsert_accounts(rows)
        self._json(200, {**state_payload(), **result})

    def _job(self, error: str | None) -> None:
        if error == "Account not found.":
            self._json(404, {"error": error})
            return
        if error:
            self._json(409, {"error": error})
            return
        self._json(200, state_payload())

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > 1_000_000:
            raise ValueError("That list is too large.")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            raise ValueError("Request was not valid JSON.") from None
        if not isinstance(data, dict):
            raise ValueError("Request was not a JSON object.")
        return data

    def _json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path: Path, content_type: str) -> None:
        if not path.is_file():
            self._json(404, {"error": "Not found."})
            return
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def _profile_id(path: str) -> str | None:
    prefix = "/api/profiles/"
    if not path.startswith(prefix):
        return None
    profile_id = path[len(prefix) :].strip("/")
    if not ID_RE.match(profile_id):
        return None
    return profile_id


def _profile_action(path: str) -> tuple[str | None, str | None]:
    parts = [part for part in path.split("/") if part]
    # api / profiles / {id} / ...
    if len(parts) < 3 or parts[0] != "api" or parts[1] != "profiles":
        return None, None
    profile_id = parts[2]
    if not ID_RE.match(profile_id):
        return None, None
    action = "/".join(parts[3:])
    if action not in {"auth", "likes", "likes/stop", "chat/start", "chat/stop"}:
        return None, None
    return profile_id, action


def main() -> int:
    parser = argparse.ArgumentParser(description="LoveScout24 local control app")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    runner.start()
    try:
        httpd = ThreadingHTTPServer((HOST, args.port), AppHandler)
    except OSError as exc:
        print(f"Could not listen on http://{HOST}:{args.port} ({exc})")
        return 1
    print(f"LoveScout24  http://{HOST}:{args.port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
