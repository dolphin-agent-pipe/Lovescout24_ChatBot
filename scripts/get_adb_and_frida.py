import json
import subprocess
import sys
import time
from pathlib import Path

import requests

PHONE_ID = "1742576070042514"  # lovescout24
PKG = "de.friendscout24.android.messaging"


def load_env():
    out = {}
    for line in Path(__file__).resolve().parents[1].joinpath(".env").read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"')
    return out


def headers_from_env():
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


def adb_from_page(base, h):
    page = requests.post(
        f"{base}/cloudphone/page",
        headers=h,
        json={"pageNo": 1, "pageSize": 50},
        timeout=60,
    ).json()
    for row in (page.get("data") or {}).get("dataList") or []:
        if str(row.get("id")) == PHONE_ID:
            return row.get("adbInfo") or {}
    return {}


FRIDA_JS = r"""
Java.perform(function () {
  function sendTok(v) { console.log('AUTH_TOKEN=' + v); }
  try {
    var AT = Java.use('android.app.ActivityThread');
    var app = AT.currentApplication();
  } catch (e) { console.log('ERR no app ' + e); return; }
  try {
    var entry = Java.use('com.match.matchlocal.appbase.C6274g');
  } catch (e) {}
  try {
    Java.choose('Id.b', {
      onMatch: function (inst) {
        try { sendTok(inst.c()); } catch (e) { console.log('ERR c ' + e); }
      },
      onComplete: function () { console.log('choose Id.b done'); }
    });
  } catch (e) { console.log('ERR choose ' + e); }
  try {
    var PdA = Java.use('Pd.a');
    var methods = PdA.class.getDeclaredMethods();
    console.log('Pd.a loaded');
  } catch (e) {}
  try {
    var Builder = Java.use('androidx.security.crypto.MasterKey$Builder');
    var ESP = Java.use('androidx.security.crypto.EncryptedSharedPreferences');
    var PrefKeyEncryptionScheme = Java.use('androidx.security.crypto.EncryptedSharedPreferences$PrefKeyEncryptionScheme');
    var PrefValueEncryptionScheme = Java.use('androidx.security.crypto.EncryptedSharedPreferences$PrefValueEncryptionScheme');
    var ctx = app.getApplicationContext();
    var mk = Builder.$new(ctx).setKeyScheme(Builder.KEY_SCHEME_AES256_GCM.value).build();
    var prefs = ESP.create(
      ctx,
      'encrypted_shared_prefs',
      mk,
      PrefKeyEncryptionScheme.AES256_SIV.value,
      PrefValueEncryptionScheme.AES256_GCM.value
    );
    var tok = prefs.getString('credentials_encrypted_auth_token', '');
    sendTok(tok);
  } catch (e) { console.log('ERR esp ' + e); }
});
"""


def main():
    base, h = headers_from_env()
    adb = adb_from_page(base, h)
    print("adbInfo keys:", list(adb.keys()))
    ip = adb.get("adbIp") or adb.get("ip")
    port = adb.get("adbPort") or adb.get("port")
    pwd = adb.get("adbPassword") or adb.get("password")
    print(f"adb target {ip}:{port} pwd_set={bool(pwd)}")

    subprocess.run(["adb", "disconnect"], capture_output=True)
    c = subprocess.run(["adb", "connect", f"{ip}:{port}"], capture_output=True, text=True)
    print(c.stdout, c.stderr)
    time.sleep(2)
    if pwd:
        g = subprocess.run(
            ["adb", "-s", f"{ip}:{port}", "shell", pwd],
            capture_output=True,
            text=True,
        )
        print("adb login rc", g.returncode, g.stdout.strip(), g.stderr.strip())
    subprocess.run(
        ["adb", "-s", f"{ip}:{port}", "forward", "tcp:27042", "tcp:27042"],
        check=False,
    )
    pid = subprocess.run(
        ["adb", "-s", f"{ip}:{port}", "shell", "pidof", PKG],
        capture_output=True,
        text=True,
    )
    print("pidof", pid.stdout.strip())

    cmd = [
        "frida",
        "-H",
        "127.0.0.1:27042",
        "-n",
        PKG,
        "-q",
        "-e",
        FRIDA_JS,
    ]
    if not pid.stdout.strip():
        cmd = ["frida", "-H", "127.0.0.1:27042", "-f", PKG, "-q", "-e", FRIDA_JS]
    print("exec frida…")
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    print(p.stdout)
    print(p.stderr, file=sys.stderr)
    return p.returncode


if __name__ == "__main__":
    raise SystemExit(main())