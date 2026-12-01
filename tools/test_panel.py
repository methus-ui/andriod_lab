#!/usr/bin/env python3
"""
Smoke test for panel.py — stdlib only, no network access, runs in a temp dir.

  python3 tools/test_panel.py

Covers the multi-device behaviour that matters:
  - two devices keep separate data (no overwriting)
  - a device is never removed on its own
  - /api/forget removes exactly one and the other survives
  - devices survive a panel restart
  - an old single-device lab_data.json is migrated, not lost
  - token is required everywhere
"""
import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PANEL = os.path.join(os.path.dirname(HERE), "panel.py")
TOKEN = "testtoken"
FAILS = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (("  -> " + str(extra)) if extra else ""))
    if not cond:
        FAILS.append(name)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def call(port, path, method="GET", body=None, headers=None, token=TOKEN):
    url = f"http://127.0.0.1:{port}{path}"
    h = dict(headers or {})
    if token:
        h["X-Lab-Token"] = token
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers or {})


def j(port, path, **kw):
    code, raw, _ = call(port, path, **kw)
    try:
        return code, json.loads(raw)
    except Exception:
        return code, None


def post(port, path, obj, device=None, label=None, token=TOKEN):
    h = {}
    if device:
        h["X-Device-Id"] = device
        h["X-Device-Label"] = label or device
    return j(port, path, method="POST", body=obj, headers=h, token=token)


def no_redirect(port, method, path, body=None, headers=None):
    """No redirect following — call() hides the login flow behind a 302."""
    import http.client
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"Content-Length": str(len(body))} if body is not None else {}
    h.update(headers or {})
    c.request(method, path, body=body, headers=h)
    r = c.getresponse()
    hdrs = {k.lower(): v for k, v in r.getheaders()}
    data = r.read()
    c.close()
    return r.status, hdrs, data


def start(port, cwd, extra_env=None):
    env = dict(os.environ)
    env.update(extra_env or {})
    p = subprocess.Popen(
        [sys.executable, PANEL, "--port", str(port), "--token", TOKEN],
        cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for _ in range(100):
        try:
            code, _, _ = call(port, "/healthz", token=None)
            if code == 200:
                return p
        except Exception:
            pass
        time.sleep(0.05)
    p.kill()
    raise SystemExit("panel did not start")


def stop(p):
    p.terminate()
    try:
        p.wait(timeout=5)
    except subprocess.TimeoutExpired:
        p.kill()


def main():
    tmp = tempfile.mkdtemp(prefix="labpanel-test-")
    port = free_port()
    p = start(port, tmp)
    try:
        # ---- auth
        code, _ = j(port, "/api/devices", token="wrong")
        check("wrong token is refused (401)", code == 401, code)
        code, _ = j(port, "/api/devices", token=None)
        check("no token is refused (401)", code == 401, code)

        # ---- password login (what a browser sees) ---------------------------
        form = {"Content-Type": "application/x-www-form-urlencoded"}

        code, hdrs, _ = no_redirect(port, "GET", "/")
        check("browser without a cookie is redirected to /login",
              code == 302 and hdrs.get("location") == "/login", (code, hdrs.get("location")))

        code, _, body = no_redirect(port, "GET", "/login")
        check("login page is served", code == 200 and b"password" in body.lower(), code)

        code, hdrs, _ = no_redirect(port, "POST", "/login", b"password=wrong", form)
        check("wrong password bounces back with an error",
              code == 302 and hdrs.get("location") == "/login?e=1",
              (code, hdrs.get("location")))

        code, hdrs, _ = no_redirect(port, "POST", "/login", ("password=" + TOKEN).encode(), form)
        set_cookie = hdrs.get("set-cookie") or ""
        cookie = set_cookie.split(";")[0]
        check("right password sets the cookie and redirects to the dashboard",
              code == 302 and hdrs.get("location") == "/" and cookie == "labtok=" + TOKEN,
              (code, hdrs.get("location"), cookie))
        check("cookie is HttpOnly and SameSite=Strict",
              "httponly" in set_cookie.lower() and "samesite=strict" in set_cookie.lower(),
              set_cookie)

        code, _, _ = no_redirect(port, "GET", "/", headers={"Cookie": cookie})
        check("cookie opens the dashboard", code == 200, code)

        code, hdrs, _ = no_redirect(port, "GET", "/logout", headers={"Cookie": cookie})
        check("logout clears the cookie",
              code == 302 and "max-age=0" in (hdrs.get("set-cookie") or "").lower(),
              hdrs.get("set-cookie"))

        # ---- empty state
        code, body = j(port, "/api/devices")
        check("no devices at start", code == 200 and body["rows"] == [], body)

        code, body = j(port, "/api/summary")
        check("summary empty without devices", code == 200 and body["counts"] == {}, body)

        # ---- two devices report
        post(port, "/api/contacts", [{"name": "Papa", "phone": "+911"}], "devAAA", "Pixel 7")
        post(port, "/api/sms", [{"address": "+911", "body": "A one", "date": "1"}], "devAAA", "Pixel 7")
        post(port, "/api/photos", [{"name": "a.jpg", "bytes": 4, "taken": 5, "added": 5,
                                    "w": 1, "h": 1, "lat": 32.7, "lon": 74.8,
                                    "path": "DCIM/", "thumb": base64.b64encode(
                                        b"\xff\xd8\xff\xd9").decode()}], "devAAA", "Pixel 7")

        post(port, "/api/contacts", [{"name": "VM contact", "phone": "+922"}], "devBBB", "Android x86 VM")
        post(port, "/api/sms", [{"address": "+922", "body": "B one", "date": "2"},
                                {"address": "+922", "body": "B two", "date": "3"}], "devBBB", "Android x86 VM")

        code, body = j(port, "/api/devices")
        ids = sorted(r["id"] for r in body["rows"])
        check("both devices registered", ids == ["devAAA", "devBBB"], ids)
        check("labels kept", {r["id"]: r["label"] for r in body["rows"]}["devBBB"] == "Android x86 VM",
              body["rows"])

        # ---- isolation
        _, a = j(port, "/api/sms?device=devAAA")
        _, b = j(port, "/api/sms?device=devBBB")
        check("device A keeps its own sms", a["total"] == 1, a["total"])
        check("device B keeps its own sms", b["total"] == 2, b["total"])
        check("no cross-contamination", a["rows"][0]["body"] == "A one", a["rows"][0]["body"])

        _, a = j(port, "/api/summary?device=devAAA")
        _, b = j(port, "/api/summary?device=devBBB")
        check("counts are per device", a["counts"]["sms"] == 1 and b["counts"]["sms"] == 2,
              (a["counts"], b["counts"]))

        # ---- default device = most recent
        _, s = j(port, "/api/summary")
        check("default device is the latest", s["id"] == "devBBB", s.get("id"))

        # ---- photos are real files, content addressed
        _, ph = j(port, "/api/photos?device=devAAA")
        pid = ph["rows"][0]["id"]
        code, raw, headers = call(port, f"/photo/{pid}")
        check("photo served as jpeg", code == 200 and raw == b"\xff\xd8\xff\xd9", code)
        check("photo cached forever", "immutable" in (headers.get("Cache-Control") or ""),
              headers.get("Cache-Control"))
        check("server hides python version", headers.get("Server") == "LabPanel",
              headers.get("Server"))

        # ---- incremental photo batches accumulate (regression: the bucket used to
        #      be replaced, so only the newest 20 photos ever survived)
        post(port, "/api/photos", [{"name": "b.jpg", "bytes": 9, "taken": 9, "added": 9,
                                    "w": 2, "h": 2, "lat": 0, "lon": 0, "path": "DCIM/",
                                    "thumb": base64.b64encode(
                                        b"\xff\xd8\xff\xee").decode()}], "devAAA", "Pixel 7")
        _, phb = j(port, "/api/photos?device=devAAA")
        names = [r["name"] for r in phb["rows"]]
        check("second photo batch is added, not replacing", names == ["b.jpg", "a.jpg"], names)
        check("photos sorted newest first",
              [r["added"] for r in phb["rows"]] == [9, 5], [r["added"] for r in phb["rows"]])

        post(port, "/api/photos", [{"name": "a.jpg", "bytes": 4, "taken": 5, "added": 5,
                                    "w": 1, "h": 1, "lat": 32.7, "lon": 74.8, "path": "DCIM/",
                                    "thumb": base64.b64encode(
                                        b"\xff\xd8\xff\xd9").decode()}], "devAAA", "Pixel 7")
        _, phc = j(port, "/api/photos?device=devAAA")
        check("re-sending a known photo does not duplicate it",
              len(phc["rows"]) == 2, len(phc["rows"]))

        # ---- rows the phone has since deleted are not lost (offline / deletion)
        post(port, "/api/sms", [{"address": "+922", "body": "B two", "date": "3"}],
             "devBBB", "Android x86 VM")          # "B one" is gone from the phone now
        _, kept = j(port, "/api/sms?device=devBBB")
        bodies = [r["body"] for r in kept["rows"]]
        check("sms deleted on the phone stays on the panel",
              bodies == ["B two", "B one"], bodies)
        check("no duplicates after a re-send", len(bodies) == 2, len(bodies))

        post(port, "/api/contacts", [{"name": "VM contact", "phone": "+922"}],
             "devBBB", "Android x86 VM")
        _, keptc = j(port, "/api/contacts?device=devBBB")
        check("re-sending contacts does not duplicate them",
              len(keptc["rows"]) == 1, len(keptc["rows"]))

        # ---- the panel hands out the APK itself (no artifact ZIP on the phone)
        code, hdrs, _ = no_redirect(port, "GET", "/app.apk")
        check("apk needs the password (browser gets the login form)",
              code == 302 and "/login" in hdrs.get("location", ""), code)
        hz = json.loads(call(port, "/healthz", token=None)[1])
        check("healthz says there is no apk yet", hz["apk"] is False, hz)
        code, _, _ = call(port, "/app.apk")
        check("missing apk is a 404, not a crash", code == 404, code)

        apkfile = os.path.join(tmp, "fake.apk")
        with open(apkfile, "wb") as fh:
            fh.write(b"PK\x03\x04" + b"lab" * 400)
        aport = free_port()
        p2 = start(aport, tmp, extra_env={"LAB_APK": apkfile})
        try:
            hz2 = json.loads(call(aport, "/healthz", token=None)[1])
            check("healthz advertises the apk", hz2["apk"] is True, hz2)
            code, body, hdrs = call(aport, "/app.apk")
            check("apk downloads as an android package",
                  code == 200 and "vnd.android.package-archive" in hdrs.get("Content-Type", ""),
                  hdrs.get("Content-Type"))
            check("apk is sent as an attachment",
                  "attachment" in hdrs.get("Content-Disposition", ""),
                  hdrs.get("Content-Disposition"))
            check("apk bytes are intact", body[:2] == b"PK" and len(body) == 1204, len(body))
            code, _, _ = no_redirect(aport, "GET", "/app.apk")
            check("apk still needs the password",
                  code == 302, code)
        finally:
            stop(p2)

        # ---- brute force gets locked out (last login test: it bans 127.0.0.1) ---
        for _ in range(5):
            no_redirect(port, "POST", "/login", b"password=nope", form)
        code, _, _ = no_redirect(port, "POST", "/login", b"password=nope", form)
        check("sixth wrong password is rate limited (429)", code == 429, code)

        # ---- search
        _, r = j(port, "/api/sms?device=devBBB&q=two")
        check("server-side search", r["matched"] == 1 and r["total"] == 2, r["matched"])

        # ---- devices survive a restart
        stop(p)
        p = start(port, tmp)
        code, body = j(port, "/api/devices")
        check("devices survive a panel restart", sorted(r["id"] for r in body["rows"]) ==
              ["devAAA", "devBBB"], [r["id"] for r in body["rows"]])
        _, a = j(port, "/api/sms?device=devAAA")
        check("data survives a panel restart", a["total"] == 1, a["total"])

        # ---- forget removes exactly one
        code, body = post(port, "/api/forget", {"id": "devAAA"})
        check("forget succeeded", code == 200 and body["ok"] is True, body)
        code, body = j(port, "/api/devices")
        check("only the forgotten device is gone",
              [r["id"] for r in body["rows"]] == ["devBBB"],
              [r["id"] for r in body["rows"]])
        _, b = j(port, "/api/sms?device=devBBB")
        check("surviving device keeps its data", b["total"] == 2, b["total"])

        # ---- a forgotten device comes back on the next upload
        post(port, "/api/sms", [{"address": "+911", "body": "back again", "date": "9"}],
             "devAAA", "Pixel 7")
        _, body = j(port, "/api/devices")
        check("forgotten device re-registers on next sync",
              sorted(r["id"] for r in body["rows"]) == ["devAAA", "devBBB"],
              [r["id"] for r in body["rows"]])

        # ---- no header at all -> 'unknown' bucket, still works
        post(port, "/api/apps", [{"pkg": "com.x", "label": "X", "version": "1", "system": False}])
        _, body = j(port, "/api/devices")
        check("upload with no device header is kept",
              "unknown" in [r["id"] for r in body["rows"]],
              [r["id"] for r in body["rows"]])

    finally:
        stop(p)

    # ---- legacy migration
    tmp2 = tempfile.mkdtemp(prefix="labpanel-legacy-")
    with open(os.path.join(tmp2, "lab_data.json"), "w") as f:
        json.dump({"contacts": [{"name": "Old", "phone": "+9"}],
                   "sms": [{"address": "+9", "body": "old one", "date": "1"}],
                   "device": {"model": "ancient"},
                   "last_seen": "2026-11-01 10:00:00"}, f)
    port2 = free_port()
    p2 = start(port2, tmp2)
    try:
        code, body = j(port2, "/api/devices")
        check("legacy file migrated into a device",
              [r["id"] for r in body["rows"]] == ["legacy"],
              [r["id"] for r in body["rows"]])
        _, s = j(port2, "/api/sms?device=legacy")
        check("legacy sms kept", s["total"] == 1, s["total"])
        _, d = j(port2, "/api/device?device=legacy")
        check("legacy device blob kept", d.get("model") == "ancient", d)
    finally:
        stop(p2)
        shutil.rmtree(tmp2, ignore_errors=True)

    shutil.rmtree(tmp, ignore_errors=True)

    print()
    if FAILS:
        print(f"{len(FAILS)} FAILED: " + ", ".join(FAILS))
        return 1
    print("ALL PANEL TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
