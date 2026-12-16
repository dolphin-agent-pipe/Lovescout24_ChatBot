#!/usr/bin/env python3
"""Connect adb to lovescout24 via MoreLogin Open API + local SSH tunnel."""
from __future__ import annotations

import socket
import subprocess
import sys
import time
from pathlib import Path

import requests

PHONE_ID = "1742576070042514"
ROOT = Path(__file__).resolve().parents[1]


def load_env() -> dict[str, str]:
    out: dict[str, str] = {}
    for line in ROOT.joinpath(".env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"')
    return out


def open_api_headers(env: dict) -> tuple[str, dict[str, str]]:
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
    if r.get("code") != 0:
        raise RuntimeError(f"oauth failed: {r}")
    return base, {
        "Authorization": "Bearer " + r["data"]["access_token"],
        "Content-Type": "application/json",
    }


def adb_info_open_api(env: dict) -> dict:
    base, h = open_api_headers(env)
    requests.post(
        f"{base}/cloudphone/updateAdb",
        headers=h,
        json={"ids": [PHONE_ID], "enableAdb": True},
        timeout=60,
    ).raise_for_status()
    time.sleep(2)
    batch = requests.post(
        f"{base}/cloudphone/batchAdbInfo",
        headers=h,
        json={"envIds": [PHONE_ID]},
        timeout=60,
    ).json()
    if batch.get("code") != 0:
        raise RuntimeError(f"batchAdbInfo: {batch}")
    return (batch.get("data") or [{}])[0]


def port_open(port: int) -> bool:
    s = socket.socket()
    s.settimeout(1)
    try:
        s.connect(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def adb_login(target: str, pwd: str) -> bool:
    for cmd in (["glogin", pwd], [pwd]):
        subprocess.run(
            ["adb", "-s", target, "shell", *cmd],
            capture_output=True,
            text=True,
        )
        t = subprocess.run(
            ["adb", "-s", target, "shell", "echo", "adb_ok"],
            capture_output=True,
            text=True,
        )
        if "adb_ok" in (t.stdout or ""):
            return True
    return False


def main() -> int:
    env = load_env()
    adb = adb_info_open_api(env)
    port = str(adb.get("adbPort") or "").strip()
    pwd = adb.get("adbPassword") or ""
    ssh_cmd = adb.get("command") or ""
    print(
        "Open API: enableAdb=%s supportAdb=%s port=%s remark=%s"
        % (
            adb.get("enableAdb"),
            adb.get("supportAdb"),
            port,
            adb.get("remark"),
        )
    )
    if adb.get("remark"):
        print("remark:", adb["remark"], file=sys.stderr)
    if not port:
        print("No adbPort from Open API", file=sys.stderr)
        return 2

    if not port_open(int(port)):
        print(
            "Open API cannot open the tunnel from the server. On the PC with MoreLogin, "
            "run the SSH command below in a separate terminal (keep it open), then re-run "
            "this script:",
            file=sys.stderr,
        )
        if ssh_cmd:
            print(ssh_cmd, file=sys.stderr)
        else:
            print("(no command field in batchAdbInfo)", file=sys.stderr)
        return 1

    subprocess.run(["adb", "disconnect"], capture_output=True)
    target = f"127.0.0.1:{port}"
    c = subprocess.run(["adb", "connect", target], capture_output=True, text=True)
    out = (c.stdout or "") + (c.stderr or "")
    print(out.strip())
    if "connected" not in out.lower():
        return 1
    if pwd and not adb_login(target, pwd):
        print("adb connected but login failed (glogin/password)", file=sys.stderr)
        return 1
    print("serial", target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
