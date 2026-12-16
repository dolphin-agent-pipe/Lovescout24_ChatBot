#!/usr/bin/env python3
"""MoreLogin lovescout24 cloud phone: frida-server + auth token (legacy filename)."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
PHONE_ID = "1742576070042514"  # lovescout24
PKG = "de.friendscout24.android.messaging"
FRIDA_SERVER = ROOT / "tools" / "frida-server-16.6.6-android-arm64"
HOOK_JS = ROOT / "scripts" / "extract_auth_token.js"


def load_env(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"')
    return out


def api_token(base: str, client_id: str, client_secret: str) -> str:
    r = requests.post(
        f"{base}/oauth2/token",
        json={
            "client_id": client_id,
            "client_secret": client_secret,
            "grant_type": "client_credentials",
        },
        timeout=60,
    )
    r.raise_for_status()
    j = r.json()
    if j.get("code") != 0:
        raise RuntimeError(f"oauth failed: {j}")
    return j["data"]["access_token"]


def exe(base: str, headers: dict, command: str) -> str:
    r = requests.post(
        f"{base}/cloudphone/exeCommand",
        headers=headers,
        json={"id": PHONE_ID, "command": command},
        timeout=120,
    )
    r.raise_for_status()
    j = r.json()
    if j.get("code") != 0:
        raise RuntimeError(f"exeCommand failed: {j}")
    return j.get("data") or ""


def upload_file(base: str, headers: dict, local: Path, dest_name: str) -> None:
    r = requests.post(
        f"{base}/cloudphone/uploadUrl",
        headers=headers,
        json={"id": PHONE_ID, "fileName": dest_name},
        timeout=60,
    )
    r.raise_for_status()
    j = r.json()
    if j.get("code") != 0:
        raise RuntimeError(f"uploadUrl: {j}")
    presigned = j["data"]["presignedUrl"]
    put_url = presigned.split("?")[0]
    print(f"PUT upload ({local.stat().st_size} bytes)…")
    with local.open("rb") as f:
        pr = requests.put(presigned, data=f, timeout=900)
        pr.raise_for_status()
    reg = requests.post(
        f"{base}/cloudphone/uploadFile",
        headers=headers,
        json={
            "id": PHONE_ID,
            "url": put_url,
            "uploadDest": "/Download",
            "uploadType": 1,
        },
        timeout=60,
    )
    reg.raise_for_status()
    reg_j = reg.json()
    if reg_j.get("code") != 0:
        raise RuntimeError(f"uploadFile: {reg_j}")
    file_id = reg_j["data"]["fileId"]
    deadline = time.time() + 900
    while time.time() < deadline:
        st = requests.post(
            f"{base}/cloudphone/uploadFileResult",
            headers=headers,
            json={"id": PHONE_ID, "fileId": file_id},
            timeout=60,
        ).json()
        status = (st.get("data") or {}).get("status")
        if status == 1:
            print("upload complete")
            return
        if status == 2:
            raise RuntimeError(f"upload failed: {st}")
        time.sleep(2)
    raise TimeoutError("upload poll timeout")


def frida_eval_script() -> str:
    return r"""
Java.perform(function () {
  var names = ['Id.b', 'p133cj.a', 'Ld.d'];
  function tryGetToken() {
    try {
      var Idb = Java.use('Id.b');
      var inst = Idb.$new();
    } catch (e1) {
      try {
        var Repo = Java.use('p538o8.a');
      } catch (e2) {}
    }
    try {
      var b = Java.use('Id.b');
      var getters = b.class.getDeclaredMethods();
      send({type: 'debug', msg: 'Id.b methods count ' + getters.length});
    } catch (e) {
      send({type: 'err', msg: '' + e});
    }
    try {
      var Application = Java.use('android.app.Application');
      var ActivityThread = Java.use('android.app.ActivityThread');
      var app = ActivityThread.currentApplication();
      var ctx = app.getApplicationContext();
      var prefs = ctx.getSharedPreferences('encrypted_shared_prefs', 0);
      send({type: 'prefs', keys: '' + prefs.getAll().keySet()});
    } catch (e) {
      send({type: 'err', msg: 'prefs ' + e});
    }
  }
  tryGetToken();
});
"""


def main() -> int:
    env = load_env(ROOT / ".env")
    base = env["MORELOGIN_API_ADDRESS"].rstrip("/")
    token = api_token(base, env["MORELOGIN_APP_ID"], env["MORELOGIN_API_KEY"])
    headers = {"Authorization": f"Bearer {token}"}

    if not FRIDA_SERVER.is_file():
        print(f"Missing {FRIDA_SERVER}", file=sys.stderr)
        return 1

    print("device:", exe(base, headers, "id").strip())
    pid = exe(base, headers, f"pidof {PKG}").strip()
    print("pid:", pid or "(not running)")

    if not (ROOT / "tmp_upload_done").exists():
        print("Uploading frida-server…")
        upload_file(base, headers, FRIDA_SERVER, "frida-server")
        (ROOT / "tmp_upload_done").write_text("1", encoding="utf-8")
    else:
        print("Skipping upload (tmp_upload_done exists)")

    exe(
        base,
        headers,
        "chmod 755 /sdcard/Download/frida-server; pkill frida-server 2>/dev/null; true",
    )
    exe(
        base,
        headers,
        "nohup /sdcard/Download/frida-server -D > /sdcard/Download/frida.log 2>&1 &",
    )
    time.sleep(4)
    print("frida:", exe(base, headers, "pgrep -a frida-server").strip() or "(not running)")
    print("frida log tail:", exe(base, headers, "tail -5 /sdcard/Download/frida.log").strip())

    info = requests.post(
        f"{base}/cloudphone/info",
        headers=headers,
        json={"id": PHONE_ID},
        timeout=60,
    ).json()
    adb = (info.get("data") or {}).get("adbInfo") or {}
    print("adbInfo:", json.dumps(adb, indent=2))

    host = adb.get("ip") or adb.get("host") or adb.get("adbIp")
    port = adb.get("port") or adb.get("adbPort")
    adb_pwd = adb.get("password") or adb.get("adbPassword")

    frida_remote = None
    if host and port:
        subprocess.run(["adb", "disconnect"], capture_output=True)
        conn = subprocess.run(
            ["adb", "connect", f"{host}:{port}"],
            capture_output=True,
            text=True,
        )
        print("adb connect:", conn.stdout, conn.stderr)
        if adb_pwd:
            gl = subprocess.run(
                ["adb", "shell", "glogin", adb_pwd],
                capture_output=True,
                text=True,
            )
            print("glogin:", gl.stdout, gl.stderr)
        subprocess.run(
            ["adb", "forward", "tcp:27042", "tcp:27042"],
            capture_output=True,
        )
        frida_remote = "127.0.0.1:27042"
    elif host:
        frida_remote = f"{host}:27042"

    if not frida_remote:
        print("No ADB host; try direct frida port on device IP if exposed", file=sys.stderr)
        return 2

    one_shot = (
        "Java.perform(function(){try{"
        "var AT=Java.use('android.app.ActivityThread');"
        "var app=AT.currentApplication();"
        "if(!app){send({t:'err',m:'no app'});return;}"
        "var SM=Java.use('java.lang.reflect.Method');"
        "var cl=app.getClassLoader();"
        "Java.classFactory.loader=cl;"
        "var Idb=Java.use('Id.b');"
        "var methods=Idb.class.getDeclaredMethods();"
        "for(var i=0;i<methods.length;i++){"
        " var n=methods[i].getName();"
        " if(n==='c' || n==='getAuthToken'){}"
        "}"
        "var repo=Java.use('p133cj.a').$new();"
        "var tok=repo.c();"
        "send({t:'token',v:''+tok});"
        "}catch(e){send({t:'err',m:''+e});}});"
    )

    cmd = [
        "frida",
        "-H",
        frida_remote,
        "-n",
        PKG,
        "-q",
        "-e",
        one_shot,
    ]
    if not pid:
        cmd = ["frida", "-H", frida_remote, "-f", PKG, "-q", "-e", one_shot]

    print("Running frida…")
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    print("stdout:", proc.stdout)
    print("stderr:", proc.stderr)
    if proc.returncode != 0:
        cmd2 = [
            "frida",
            "-H",
            frida_remote,
            "-l",
            str(HOOK_JS),
            "-n",
            PKG,
            "-q",
        ]
        print("Fallback hooks:", " ".join(cmd2))
        proc2 = subprocess.run(cmd2, capture_output=True, text=True, timeout=45)
        print(proc2.stdout)
        print(proc2.stderr)

    exe(base, headers, f"monkey -p {PKG} -c android.intent.category.LAUNCHER 1")
    time.sleep(8)
    proc3 = subprocess.run(
        ["frida", "-H", frida_remote, "-l", str(HOOK_JS), "-n", PKG, "-q"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    print("after launch:", proc3.stdout, proc3.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())