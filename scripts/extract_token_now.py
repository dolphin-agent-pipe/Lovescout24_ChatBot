#!/usr/bin/env python3
"""MoreLogin cloud phone: ADB + Frida, print AUTH_TOKEN."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import requests

LOVESCOUT24_PHONE_ID = "1742576070042514"
DEFAULT_PHONE_ID = LOVESCOUT24_PHONE_ID
PKG = "de.friendscout24.android.messaging"
ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / "scripts" / "read_token_frida.js"
SESSION_CACHE = ROOT / "scripts" / ".lovescout24_auth_token"
_ACTIVE_PHONE_ID = DEFAULT_PHONE_ID
_ACTIVE_SESSION_CACHE = SESSION_CACHE
HOST = "https://g3.match.com"
UMID = "99883038-683c-4f44-bb1a-a7fdbb20b068"
UA = "de.friendscout24.android.messaging/26.22.00 Android/15 (Google; resolution 1080x2400)"
REFRESH_TTL = "2700"


def session_cache_path(phone_id: str) -> Path:
    if phone_id in (DEFAULT_PHONE_ID, LOVESCOUT24_PHONE_ID):
        return ROOT / "scripts" / ".lovescout24_auth_token"
    if phone_id == "1741989852198856":
        return ROOT / "scripts" / ".christy_auth_token"
    return ROOT / "scripts" / f".phone_{phone_id}_auth_token"


def set_phone_context(phone_id: str, cache: Path | None = None) -> None:
    global _ACTIVE_PHONE_ID, _ACTIVE_SESSION_CACHE
    _ACTIVE_PHONE_ID = phone_id
    _ACTIVE_SESSION_CACHE = cache or session_cache_path(phone_id)


def load_env() -> dict[str, str]:
    out: dict[str, str] = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"')
    return out


def api_headers() -> tuple[str, dict]:
    env = load_env()
    base = env["MORELOGIN_API_ADDRESS"].rstrip("/")
    r = requests.post(
        f"{base}/oauth2/token",
        json={
            "client_id": env["MORELOGIN_APP_ID"],
            "client_secret": env["MORELOGIN_API_KEY"],
            "grant_type": "client_credentials",
        },
        timeout=60,
    ).json()
    return base, {"Authorization": "Bearer " + r["data"]["access_token"]}


def exe(base: str, h: dict, command: str) -> str:
    j = requests.post(
        f"{base}/cloudphone/exeCommand",
        headers=h,
        json={"id": _ACTIVE_PHONE_ID, "command": command},
        timeout=120,
    ).json()
    if j.get("code") != 0:
        raise RuntimeError(j)
    return (j.get("data") or "").strip()


def app_pid_on_device(base: str, h: dict) -> str:
    st = exe(base, h, f"pidof {PKG}")
    if st and "not found" not in st.lower():
        return st.split()[0]
    st = exe(
        base,
        h,
        f"ps -A -o PID,NAME 2>/dev/null | grep {PKG} | head -1",
    )
    if st:
        parts = st.split()
        if parts and parts[0].isdigit():
            return parts[0]
    return ""


def adb_info(base: str, h: dict) -> dict:
    requests.post(
        f"{base}/cloudphone/updateAdb",
        headers=h,
        json={"ids": [_ACTIVE_PHONE_ID], "enableAdb": True},
        timeout=60,
    )
    time.sleep(2)
    batch = requests.post(
        f"{base}/cloudphone/batchAdbInfo",
        headers=h,
        json={"envIds": [_ACTIVE_PHONE_ID]},
        timeout=60,
    ).json()
    if batch.get("code") == 0 and batch.get("data"):
        row = batch["data"][0]
        return {
            "adbIp": row.get("adbIp"),
            "adbPort": row.get("adbPort"),
            "adbPassword": row.get("adbPassword"),
            "command": row.get("command"),
            "remark": row.get("remark"),
        }
    return {}


def ensure_frida(base: str, h: dict) -> None:
    if "frida-server" in exe(base, h, "pgrep -a frida-server"):
        return
    exe(
        base,
        h,
        "cp /sdcard/Download/frida-server /data/local/tmp/frida-server 2>/dev/null; "
        "chmod 755 /data/local/tmp/frida-server; "
        "pkill frida-server 2>/dev/null; true",
    )
    exe(
        base,
        h,
        "nohup /data/local/tmp/frida-server -l 0.0.0.0:27042 -D > /data/local/tmp/frida.log 2>&1 </dev/null &",
    )
    time.sleep(3)


def read_cached_token() -> str:
    import os

    env_tok = os.environ.get("LOVESCOUT_AUTH_TOKEN", "").strip()
    if env_tok:
        return env_tok if env_tok.startswith("Bearer ") else f"Bearer {env_tok}"
    if _ACTIVE_SESSION_CACHE.is_file():
        tok = _ACTIVE_SESSION_CACHE.read_text(encoding="utf-8").strip()
        if tok:
            return tok if tok.startswith("Bearer ") else f"Bearer {tok}"
    return ""


def save_cached_token(token: str) -> None:
    _ACTIVE_SESSION_CACHE.write_text(token.strip(), encoding="utf-8")


def refresh_auth(previous: str) -> str:
    r = requests.post(
        f"{HOST}/api/auth/refresh",
        headers={
            "Authorization": previous,
            "sitecode": "41",
            "User-Agent": UA,
            "UMID": UMID,
            "Accept-Language": "de-DE",
            "Content-Type": "application/json",
            "X-InternalSettings": REFRESH_TTL,
        },
        json={},
        timeout=60,
    )
    if r.status_code != 200:
        raise RuntimeError(f"refresh failed {r.status_code}: {r.text[:300]}")
    data = r.json()
    token = data.get("token") or ""
    if not token:
        raise RuntimeError(f"refresh missing token: {r.text[:300]}")
    if not token.startswith("Bearer "):
        token = f"Bearer {token}"
    return token


def emit_token(token: str) -> int:
    save_cached_token(token)
    print(f"AUTH_TOKEN={token}")
    print(f"AUTH_TOKEN_LEN={len(token)}")
    return 0


def adb_connect(serial: str, pwd: str) -> bool:
    subprocess.run(["adb", "disconnect"], capture_output=True)
    for _ in range(5):
        p = subprocess.run(
            ["adb", "connect", serial],
            capture_output=True,
            text=True,
        )
        out = (p.stdout or "") + (p.stderr or "")
        if "connected" in out.lower():
            subprocess.run(
                ["adb", "-s", serial, "shell", "glogin", pwd],
                capture_output=True,
                text=True,
            )
            return True
        time.sleep(3)
    return False


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Extract LoveScout auth token from a cloud phone")
    parser.add_argument(
        "--phone-id",
        default=DEFAULT_PHONE_ID,
        help="MoreLogin cloud phone id (lovescout24: %(default)s)",
    )
    parser.add_argument(
        "--session-cache",
        type=Path,
        default=None,
        help="Optional token cache file path",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    set_phone_context(args.phone_id, args.session_cache)
    print("phone_id:", _ACTIVE_PHONE_ID, file=sys.stderr)
    base, h = api_headers()
    st = app_pid_on_device(base, h)
    print("app pid:", st or "(not running)")
    if not st:
        exe(
            base,
            h,
            f"monkey -p {PKG} -c android.intent.category.LAUNCHER 1",
        )
        time.sleep(10)
        st = app_pid_on_device(base, h)
        print("app pid after launch:", st or "(not running)")

    ensure_frida(base, h)
    adb = adb_info(base, h)
    if not adb.get("adbIp"):
        print("No adbInfo; cannot Frida", file=sys.stderr)
        return 2

    ip = (adb.get("adbIp") or "").strip()
    port = str(adb.get("adbPort") or "").strip()
    pwd = (adb.get("adbPassword") or "").strip()
    serial = f"{ip}:{port}"
    if not adb_connect(serial, pwd):
        print(f"adb connect failed for {serial}", file=sys.stderr)
        if adb.get("command"):
            print("Open API SSH tunnel (run on this PC, keep open):", adb["command"], file=sys.stderr)
        if adb.get("remark"):
            print("adb remark:", adb["remark"], file=sys.stderr)
        cached = read_cached_token()
        if not cached:
            print("No cached token for /api/auth/refresh fallback", file=sys.stderr)
            return 4
        print("Trying POST /api/auth/refresh with cached session…", file=sys.stderr)
        try:
            return emit_token(refresh_auth(cached))
        except RuntimeError as exc:
            print(exc, file=sys.stderr)
            return 4
    subprocess.run(
        ["adb", "-s", serial, "forward", "tcp:27042", "tcp:27042"],
        check=False,
        capture_output=True,
    )
    app_pid = subprocess.run(
        ["adb", "-s", serial, "shell", f"pidof {PKG} || ps -A | grep {PKG} | head -1"],
        capture_output=True,
        text=True,
    ).stdout.strip()
    if not app_pid:
        app_pid = st
    if not app_pid:
        print("App not running after launch", file=sys.stderr)
        return 3
    app_pid = app_pid.split()[0]

    proc = subprocess.run(
        [
            "frida",
            "-H",
            "127.0.0.1:27042",
            "-p",
            app_pid,
            "-l",
            str(HOOK),
            "-q",
        ],
        capture_output=True,
        text=True,
        timeout=90,
    )
    out = proc.stdout or ""
    print(out)
    if proc.stderr:
        print(proc.stderr, file=sys.stderr)
    m = __import__("re").search(r"AUTH_TOKEN=(Bearer \S+)", out)
    if m:
        return emit_token(m.group(1))
    cached = read_cached_token()
    if cached:
        print("Frida had no token; trying refresh fallback…", file=sys.stderr)
        try:
            return emit_token(refresh_auth(cached))
        except RuntimeError as exc:
            print(exc, file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())