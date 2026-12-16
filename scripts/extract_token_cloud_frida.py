#!/usr/bin/env python3
"""Extract auth token via cloud exeCommand + on-device frida (no local ADB)."""
from __future__ import annotations

import re
import subprocess
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
PHONE_ID = "1742576070042514"
PKG = "de.friendscout24.android.messaging"
HOOK = ROOT / "scripts" / "read_token_frida.js"
FRIDA_SERVER = ROOT / "tools" / "frida-server-16.6.6-android-arm64"
CACHE = ROOT / "scripts" / ".lovescout24_auth_token"


def load_env() -> dict[str, str]:
    out: dict[str, str] = {}
    for line in ROOT.joinpath(".env").read_text(encoding="utf-8").splitlines():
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
        json={"id": PHONE_ID, "command": command},
        timeout=300,
    ).json()
    if j.get("code") != 0:
        raise RuntimeError(j)
    return (j.get("data") or "").strip()


def upload_frida(base: str, h: dict) -> None:
    if not FRIDA_SERVER.is_file():
        raise FileNotFoundError(FRIDA_SERVER)
    r = requests.post(
        f"{base}/cloudphone/uploadUrl",
        headers=h,
        json={"id": PHONE_ID, "fileName": "frida-server"},
        timeout=60,
    ).json()
    if r.get("code") != 0:
        raise RuntimeError(r)
    presigned = r["data"]["presignedUrl"]
    put_url = presigned.split("?")[0]
    with FRIDA_SERVER.open("rb") as f:
        requests.put(presigned, data=f, timeout=900).raise_for_status()
    reg = requests.post(
        f"{base}/cloudphone/uploadFile",
        headers=h,
        json={
            "id": PHONE_ID,
            "url": put_url,
            "uploadDest": "/sdcard/Download",
            "uploadType": 1,
        },
        timeout=60,
    ).json()
    file_id = reg["data"]["fileId"]
    deadline = time.time() + 600
    while time.time() < deadline:
        st = requests.post(
            f"{base}/cloudphone/uploadFileResult",
            headers=h,
            json={"id": PHONE_ID, "fileId": file_id},
            timeout=60,
        ).json()
        if (st.get("data") or {}).get("status") == 1:
            return
        if (st.get("data") or {}).get("status") == 2:
            raise RuntimeError(st)
        time.sleep(2)
    raise TimeoutError("frida upload")


def try_local_adb_frida() -> str | None:
    """If SSH tunnel is up on this machine, use frida locally."""
    base, h = api_headers()
    requests.post(
        f"{base}/cloudphone/updateAdb",
        headers=h,
        json={"ids": [PHONE_ID], "enableAdb": True},
        timeout=60,
    )
    time.sleep(2)
    batch = requests.post(
        f"{base}/cloudphone/batchAdbInfo",
        headers=h,
        json={"envIds": [PHONE_ID]},
        timeout=60,
    ).json()
    row = (batch.get("data") or [{}])[0]
    port = str(row.get("adbPort") or "").strip()
    pwd = row.get("adbPassword") or ""
    ssh_cmd = row.get("command") or ""
    if not port:
        return None
    serial = f"127.0.0.1:{port}"
    subprocess.run(["adb", "disconnect"], capture_output=True)
    conn = subprocess.run(["adb", "connect", serial], capture_output=True, text=True)
    out = (conn.stdout or "") + (conn.stderr or "")
    if "connected" not in out.lower():
        print(
            "ADB port not listening. Run this SSH tunnel in a separate terminal, "
            "then re-run this script:",
            file=sys.stderr,
        )
        print(ssh_cmd, file=sys.stderr)
        return None
    if pwd:
        for auth in (["glogin", pwd], [pwd]):
            subprocess.run(
                ["adb", "-s", serial, "shell", *auth],
                capture_output=True,
                text=True,
            )
    subprocess.run(
        ["adb", "-s", serial, "forward", "tcp:27042", "tcp:27042"],
        capture_output=True,
    )
    app_pid = subprocess.run(
        ["adb", "-s", serial, "shell", f"pidof {PKG}"],
        capture_output=True,
        text=True,
    ).stdout.strip()
    if not app_pid:
        exe(base, h, f"monkey -p {PKG} -c android.intent.category.LAUNCHER 1")
        time.sleep(8)
        app_pid = subprocess.run(
            ["adb", "-s", serial, "shell", f"pidof {PKG}"],
            capture_output=True,
            text=True,
        ).stdout.strip()
    if not app_pid:
        return None
    proc = subprocess.run(
        [
            "frida",
            "-H",
            "127.0.0.1:27042",
            "-p",
            app_pid.split()[0],
            "-l",
            str(HOOK),
            "-q",
        ],
        capture_output=True,
        text=True,
        timeout=90,
    )
    m = re.search(r"AUTH_TOKEN=(Bearer \S+)", (proc.stdout or "") + (proc.stderr or ""))
    return m.group(1) if m else None


def ensure_frida_on_device(base: str, h: dict) -> None:
    if "frida-server" in exe(base, h, "pgrep -a frida-server"):
        return
    if not exe(base, h, "test -x /data/local/tmp/frida-server && echo yes"):
        upload_frida(base, h)
    exe(
        base,
        h,
        "cp /sdcard/Download/frida-server /data/local/tmp/frida-server 2>/dev/null; "
        "chmod 755 /data/local/tmp/frida-server; pkill frida-server 2>/dev/null; "
        "nohup /data/local/tmp/frida-server -l 0.0.0.0:27042 -D >/data/local/tmp/frida.log 2>&1 &",
    )
    time.sleep(3)


def main() -> int:
    base, h = api_headers()
    ensure_frida_on_device(base, h)
    token = try_local_adb_frida()
    if not token and CACHE.is_file():
        print("Trying refresh from cache…", file=sys.stderr)
        from auth_util import refresh_auth

        try:
            token = refresh_auth(CACHE.read_text(encoding="utf-8").strip())
        except Exception:
            token = None
    if not token:
        print(
            "Could not read token. Start the SSH tunnel (printed above), keep the "
            "lovescout24 phone open, then run again.",
            file=sys.stderr,
        )
        return 1
    CACHE.write_text(token, encoding="utf-8")
    print(f"AUTH_TOKEN={token}")
    print(f"AUTH_TOKEN_LEN={len(token)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())