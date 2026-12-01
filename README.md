# Lab Sync — collection lab for **your own** phone

A self-hosted collector: your phone uploads its contacts, SMS, call log, photo
thumbnails, installed apps and device facts to a panel **you** run. Built to study
what a sideloaded app can take, with the OS-level controls left visible on purpose.

**New here?** → [`docs/SETUP-VM-THEN-PHONE.md`](docs/SETUP-VM-THEN-PHONE.md) walks you
through a disposable Android VM first, then your real phone.

**Scope, non-negotiable:** only a phone you own, only a panel you run. Installing
this on anyone else's device is a criminal offence — India IT Act 2000 §66 / §66C /
§66D, and equivalents everywhere. There is no "but it was a test" defence.

---

## What it collects

| What | Source | Permission | Runtime dialog? |
|---|---|---|---|
| Contacts | `ContactsContract` | `READ_CONTACTS` | yes |
| SMS inbox | `content://sms/inbox` | `READ_SMS` | yes |
| Call log | `CallLog.Calls` | `READ_CALL_LOG` | yes |
| Photos (20 newest, metadata + 480 px thumbnail) | `MediaStore.Images` | `READ_EXTERNAL_STORAGE` / `READ_MEDIA_IMAGES` | yes |
| Installed apps | `PackageManager` | `QUERY_ALL_PACKAGES` | **no** |
| Device facts (model, Android, Android ID, screen, battery, carrier, storage) | `Build`, `Settings` | none | **no** |

Every 60 s, foreground service, `START_STICKY`, uploads only. Not collected: location,
camera, microphone, keystrokes, clipboard, other apps' private data, files outside the
media library. Nothing is decrypted, nothing is rooted.

---

## 1. Build the APK with the panel baked in

**The APK has no settings screen.** The panel URL and token are compiled into it at
build time, so the person installing it does exactly one thing: tap **Allow access &
start** and accept Android's permission dialogs. No URL, no token, no typing.

Add them once as repository secrets — **Settings → Secrets and variables → Actions →
New repository secret**:

| Secret | Value |
|---|---|
| `LAB_PANEL_URL` | `https://lab.yourdomain.com` (no trailing slash) |
| `LAB_PANEL_TOKEN` | the token printed by `panel.py` / `tools/start.sh` |

Then push (or **Actions → Build Lab APK → Run workflow**). ~4–6 min, and the
`lab-apk` artifact holds `app-debug.apk` with your endpoint inside.

**One step you may have to do by hand.** The workflow that passes the secrets into the
build lives at [`docs/build.yml.example`](docs/build.yml.example). If your repository
still has the older `.github/workflows/build.yml`, open it on GitHub → pencil icon →
paste the contents of `docs/build.yml.example` → commit. (GitHub also refuses
workflow-file edits from tokens/apps without the `workflows` permission, which is why
it ships as a copy.) Without that step the build still succeeds, but it produces the
unconfigured dev APK with a settings screen.

The workflow **fails on purpose** if either secret is missing, and it refuses to
publish an APK whose token it cannot find in the compiled code — a build that
silently produced an unconfigured APK would be worse than a red X.

> **Use a named tunnel on your own domain, not a quick tunnel.** A quick tunnel's
> URL changes every restart, and a baked-in URL cannot change without rebuilding and
> reinstalling the APK. The workflow warns you if it sees `trycloudflare.com`.

Local build, same knobs:

```bash
LAB_PANEL_URL=https://lab.yourdomain.com \
LAB_PANEL_TOKEN=your-token \
gradle assembleDebug
```

Building with **no** secrets gives a dev APK that shows a small settings block
instead. That screen does not exist in a properly configured build.

⚠️ The token is inside the APK. Anyone who has the file can extract it with
`apktool`/`grep`. That is the price of "no setup on the phone" — so do not share the
APK, and rotate the token if it leaks (restart the panel with a new one and rebuild).

---

## 2. Run the panel

```bash
python3 panel.py --password pick-a-long-secret
```

```
┌─ LAB PANEL ─────────────────────────────────────────────
│  local      http://127.0.0.1:8000
│  password   pick-a-long-secret
│  log in at <url>/login with that password; the phone has it built in
└─────────────────────────────────────────────────────────
```

Open <http://127.0.0.1:8000> → you land on a **password page** → type it once and you
stay logged in for 30 days (`labtok` cookie, HttpOnly, SameSite=Strict, `Secure` when
the request came through the tunnel). There is a **Log out** button in the top bar.

Five wrong passwords from one IP and that IP is locked out for 5 minutes — the point
where a public hostname would otherwise be password-guessed in an afternoon.

### Installing the app (no ZIP in the way)

GitHub wraps every Actions artifact in a ZIP, and Android answers a ZIP with
*"There was a problem while parsing the package."* So the panel can hand the APK out
itself, behind the same password:

```bash
# 1. get the artifact once, in a browser: Actions -> newest green run -> lab-apk -> unzip
# 2. hand it to the panel
./tools/publish-apk.sh --here ~/Downloads/app-debug.apk    # -> static/app.apk
# 3. run the panel as usual, then on the phone: log in at the dashboard,
#    tap "Install app" (top right) -> a plain .apk downloads -> Install
```

With `gh` installed, `./tools/publish-apk.sh` skips all of that and publishes the bare
APK as a release asset, giving a link that ends in `.apk`:
`https://github.com/methus-ui/andriod_lab/releases/latest/download/app-debug.apk`.

The APK is signed with a stable key in `app/lab-release.p12`, not with the Android
debug key — debug-signed packages are what Play Protect treats as test artifacts, and a
debug key changes on every machine so no update could ever install over an old one.
Keep that file: it is what makes "install the new build over the old one" work.

**Play Protect will block the install.** *"App blocked to protect your device"* is the
scan reacting to a debug-signed APK that asks for SMS, contacts and call log — expected
for a fresh side-load, not a broken file. Pick one:

| What you see | What to do |
|---|---|
| A dialog with **More details** | tap it, then **Install anyway** |
| Only **OK** / **Got it**, no way through | Play Store → avatar → **Play Protect** → gear → turn off *Scan apps with Play Protect* → install → turn it back on |
| You have `adb` | `./tools/install-apk.sh` — downloads and installs, no prompt at all |
| Nothing works | turn on airplane mode, install, then turn it off |

Afterwards Play Protect may offer to *remove* it on a later scan: choose **Ignore / Keep**.
Do not leave the scanner off in general, only for the length of the install.

`static/app.apk` is gitignored — the binary contains the baked-in password and must not
be committed.

### Nothing is lost while the panel is down

Two things make "install it now, start the panel next week" safe:

1. **The phone keeps what it could not send.** A failed POST is parked in the app's
   private `outbox/` first, and every cycle begins by trying to deliver it, oldest
   first. Snapshots keep the state from the moment the panel went away — later cycles
   would only overwrite it with a state that has already lost whatever was deleted.
   The status line shows `N queued` until it drains.
2. **The panel never forgets a row it has seen.** SMS, call log and contacts are
   unioned by a stable key instead of being replaced by the next snapshot, so deleting
   a message on the phone does not delete it from the panel.

**The password is one value used twice:** typed in the browser, and compiled into the
APK as `LAB_PANEL_TOKEN` so the phone never asks. Change it in one place and you change
both — panel flag, GitHub secret, rebuild.

### Devices are kept forever

Every upload carries `X-Device-Id` / `X-Device-Label`, so a phone, an emulator and a
VM each get their **own** slot instead of overwriting one shared bucket. Devices live
in `lab_data.json` with **no expiry and no idle pruning** — a phone that goes quiet for
two months is still listed, with `last seen: 2 months ago`.

The identity is derived from `ANDROID_ID`, which is stable per app-signing-key on a
device, so uninstalling and reinstalling the same APK next week shows up as the **same
device**, not a new one.

The only way a device leaves is the **Forget** button (or `python3 panel.py --forget
<device-id>`), and it re-registers on its next sync. A device's freshness is labelled
**live** (<2 h), **N hours ago** (stale — asleep or offline) or **N days ago** (gone,
or the panel URL/token changed).

> Run `panel.py` from the same directory every time. `lab_data.json` lives in the
> working directory, so starting it somewhere else looks exactly like "all my devices
> vanished".

### What the dashboard gives you

Nine sheets down the left (top bar on a phone), plus a device picker that scopes
everything to one device:

| Sheet | Contents |
|---|---|
| **Overview** | stat cards, device summary, newest photos, latest messages, and a card per device when you have more than one |
| **Photos** | thumbnail grid, lazy-loaded, click for full size + EXIF/GPS detail |
| **SMS** | full inbox, searchable |
| **Contacts** | name + number |
| **Calls** | number, name, in/out/missed tag, duration |
| **Apps** | installed packages, user vs system |
| **Device** | 30+ fields: model, Android, patch level, Android ID, battery, carrier, storage |
| **All devices** | first/last seen, per-device counts, Open and Forget |
| **Access** | last 100 requests to the panel, with client IP and status |

Speed comes from three things: each sheet fetches only its own rows; photos are served
as real image files from `/photo/<id>` with year-long cache headers instead of being
embedded as base64 in JSON; and the page polls a tiny `/api/rev` counter every 4 s and
only redraws the active sheet when data actually changed. Lists page at 100 rows with a
**numbered pager** (‹ 1 2 3 … 12 ›, 48 photos a page, click a tile for the full-size
view and its EXIF), and search runs server-side (`?q=`) so a 5,000-message inbox
stays responsive.

The token is **required** on every request (`X-Lab-Token` header, `labtok` cookie, or
`?t=`). Without it everything returns 401 and, if you are behind a tunnel, the failed
attempt shows up in the **Access** sheet with the attacker's IP.

---

## 3. Make the panel reachable from "a different network"

Your phone is on mobile data; the panel is on your laptop behind NAT. Those two cannot
talk directly — the phone needs a **public address** that forwards to your laptop.

### The one-liner (start here)

```bash
./tools/start.sh
```

That starts the panel **and** a Cloudflare quick tunnel, waits for the public URL, and
prints exactly what to type on the phone:

```
     Panel URL   https://tidy-lab-panel-jammu.trycloudflare.com
     Token       RKT1BXauebtEtwEE
```

The token is saved to `.lab_token` and reused on every start — that matters, because
the phone stores it, and a rotating token is the most common reason a device silently
stops syncing.

| Command | What you get |
|---|---|
| `./tools/start.sh` | panel + quick tunnel — works on mobile data, **URL changes each start** |
| `./tools/start.sh --named lab.yourdomain.com` | panel + your own domain — **stable URL** (needs §B once) |
| `./tools/start.sh --named lab.yourdomain.com --open` | same, **no token** — demo only, see below |
| `./tools/start.sh --lan` | panel on this Wi-Fi only, no tunnel (binds `0.0.0.0`) |
| `./tools/start.sh --local` | this machine only |

Ctrl-C stops both. If `cloudflared` is not installed it says so and falls back to
local-only. The manual routes are below if you prefer running the pieces yourself.

### A. Same Wi-Fi (no tunnel)

```bash
python3 panel.py --host 0.0.0.0 --token pick-a-long-secret
hostname -I | awk '{print $1}'          # e.g. 192.168.1.7
```

In the app set `http://192.168.1.7:8000`. Works only while both are on that network.

### B. Your own Cloudflare domain — named tunnel ✅ recommended

Step-by-step for a real domain, including the grey-vs-orange-cloud trap that breaks an
existing website: [`docs/CLOUDFLARE-DOMAIN.md`](docs/CLOUDFLARE-DOMAIN.md). Check where
you stand first with `python3 tools/dns-audit.py yourdomain.com`.

Stable URL like `https://lab.yourdomain.com`, HTTPS, no port forwarding, survives
reboots. Requires a domain whose **nameservers point at Cloudflare** (free plan is
fine — Cloudflare → Add a site → change the nameservers at your registrar → wait for
"Active").

Install cloudflared:

```bash
curl -L -o cloudflared \
  https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64
chmod +x cloudflared && sudo mv cloudflared /usr/local/bin/
cloudflared --version
```

Then let the helper do the tunnel, the config and the DNS record:

```bash
./tools/cloudflare-setup.sh --dry-run lab.yourdomain.com   # see what it will do
./tools/cloudflare-setup.sh lab.yourdomain.com             # do it
```

Prefer to type it yourself? That is exactly what the script runs:

```bash
cloudflared tunnel login                       # browser, once
cloudflared tunnel create lab-panel            # prints the UUID
cloudflared tunnel route dns lab-panel lab.yourdomain.com
```

and `~/.cloudflared/config.yml`:

```yaml
tunnel: <uuid-from-the-create-step>
credentials-file: /home/YOU/.cloudflared/<uuid>.json
ingress:
  - hostname: lab.yourdomain.com
    service: http://127.0.0.1:8000
  - service: http_status:404
```

(`cloudflared/config.yml.example` in this repo is that file with the blanks marked.)

Run it:

```bash
python3 panel.py --password pick-a-long-secret     # terminal 1 — stays on 127.0.0.1
cloudflared tunnel run lab-panel                # terminal 2
```

Keep it after logout:

```bash
sudo cp ~/.cloudflared/config.yml /etc/cloudflared/config.yml
sudo cloudflared service install
sudo systemctl enable --now cloudflared
```

**Note:** the panel keeps listening on `127.0.0.1` — cloudflared dials it locally, so
port 8000 is never exposed. That is strictly better than `--host 0.0.0.0`.

Phone app → `Panel URL: https://lab.yourdomain.com`, `Token: pick-a-long-secret`.

Sanity check from anywhere:

```bash
curl -s https://lab.yourdomain.com/healthz          # {"ok": true, ...}
curl -s -o /dev/null -w '%{http_code}\n' https://lab.yourdomain.com/api/summary   # 401
```

> The hostname is public and discoverable. The token is the only gate — use a long
> one, rotate it by restarting the panel with a new `--token`, and watch the **Access**
> sheet for 401s from IPs that are not you.

### C. Cloudflare quick tunnel — no domain needed

If you do not own a domain, this gives you a random HTTPS URL in one command:

```bash
python3 panel.py --password pick-a-long-secret     # terminal 1
cloudflared tunnel --url http://127.0.0.1:8000  # terminal 2
```

It prints something like `https://funny-name-1234.trycloudflare.com`. Put that plus
the token in the app — but the URL **changes every restart**, so you will be editing
the app settings each time. Fine for a demo, annoying for a lab you run daily.

### D. Tailscale — private, stable IP

Install Tailscale on the laptop and the phone, log both into the same tailnet, then
use the laptop's `100.x.y.z` address: `http://100.x.y.z:8000`. Phone must be on
Tailscale, not raw mobile data.

### E. Your own VPS

```bash
ssh -R 8000:localhost:8000 you@vps       # reverse tunnel, panel stays local
```

Then front it with Caddy/nginx + HTTPS on the VPS, and put `https://your.domain` in the app.

---

### Demo mode: no token at all

```bash
./tools/start.sh --named lab.yourdomain.com --open
```

The panel then asks for nothing: `https://lab.yourdomain.com/` opens the dashboard in
any browser, and the phone keeps working unchanged (it still sends `X-Lab-Token`, the
panel just stops checking it). No rebuild, no secret.

**This is a real hole, not a shortcut.** The URL is public and unauthenticated, so
anyone who guesses it can read every device's SMS, contacts, call log and photos. Use
it to show someone a working demo, then Ctrl-C and restart without `--open`. The panel
prints a loud warning when it starts this way. Same applies to `panel.py --open`.

## 4. Install and grant permissions

```bash
adb devices
adb install -r app-debug.apk
```

Permissions — `pm grant` skips the dialogs **because you are the device owner with the
cable**. This is the only sanctioned way to avoid prompts:

```bash
for p in READ_CONTACTS READ_SMS READ_CALL_LOG READ_EXTERNAL_STORAGE; do
  adb shell pm grant com.lab.ctrl android.permission.$p
done
# API 33+ only (harmless error on older phones):
adb shell pm grant com.lab.ctrl android.permission.READ_MEDIA_IMAGES
adb shell pm grant com.lab.ctrl android.permission.POST_NOTIFICATIONS
```

No adb? Install the APK by file, open **Lab Sync**, tap **Allow access & start**, allow.
On Android 13/14 that is the "Photos and videos" prompt — with `targetSdk 30` it
grants the **whole library** in one tap, not a "selected photos" subset.

Then keep it alive on a real phone (Android kills background services aggressively):

```bash
adb shell dumpsys deviceidle whitelist +com.lab.ctrl
# or: Settings → Apps → Lab Sync → Battery → Unrestricted
```

---

## 5. Open the app and tap one button

There is nothing to fill in. In a baked build the screen is:

```
Lab Sync
This device is already set up. Tap the button, allow access,
and it starts sending to the lab panel.

                       [ Allow access & start ]
```

Tap it, accept the permission dialogs, done. If the permissions are already granted
(from `pm grant`), the app starts by itself when you open it — no tap at all.

The status line under the button reports every collector, e.g.

```
Last run: 14:02:11  (6 ok, 0 failed)
device: 1 ok
apps: 243 ok
contacts: 187 ok
sms: 512 ok
calllog: 96 ok
photos: 20 ok
```

A failing step says *why* (`HTTP 401 from /api/contacts`, `HTTP 404`, timeouts).
Nothing is swallowed. Check the panel — it refreshes every 5 s.

---

Once the permissions are granted the screen shows a **tic tac toe** board — you are X,
the app answers with O. It is a demo screen, not a disguise: the "Lab Sync" title, the
sync status line, the Stop link and the ongoing notification all stay exactly as they
are, and the service is still labelled "Lab sync running".

## 6. What the phone shows you (be honest about this)

### At install time

Two different experiences, depending on how the APK arrives:

| How you install | What Android shows |
|---|---|
| `adb install -r app-debug.apk` | **Nothing.** ADB counts as a trusted installer — no "unknown sources" toggle, no scan screen. This is why the adb route is in §4. |
| Tap the APK in Files / Chrome | 1. *"For your security, your phone is not allowed to install unknown apps from this source"* → Settings → **Allow from this source**.<br>2. Play Protect: an **App scan** prompt ("Scan app" / "Install anyway"), or *"Play Protect hasn't seen this app before"*.<br>3. Occasionally **"Unsafe app blocked"** if heuristics fire — usually not for a local debug build, but read the last box below. |

Version notes:

- **Android 8+** — per-source "install unknown apps" permission, as above.
- **Android 14** — blocks APKs targeting API < 23. Yours targets 30: installs fine.
- **Android 13/14 "Restricted settings"** — applies to sideloaded **Accessibility** and
  **Notification listener** apps only. This app has neither component, so the block
  never triggers.
- **Android 16 Advanced Protection mode** — blocks sideloading outright. If installs
  fail on a new phone, that is the reason.
- **OEM skins** (MIUI/HyperOS, Realme, Vivo, OnePlus) — extra "this app may be risky",
  auto-start, and battery-optimisation dialogs. Manual step after install:
  Settings → Apps → Lab Sync → Battery → **Unrestricted**.

### On first launch

One permission sheet, in this order: **Contacts → SMS → Call log → Photos and media
→ Notifications**. Tap Allow on each, or pre-grant with `pm grant` and see no dialogs
at all. Then the permanent **"Lab sync running"** notification appears and cannot be
swiped away.

Nothing is collected before you tap allow, and the service does not start until
Contacts is granted.

### What Android never shows

No status-bar dot for contacts, SMS or photos — the green dot is camera/microphone
only. No "this app is reading your messages" banner. No per-access prompt after the
first grant. That silence is precisely what makes this category hard to spot, and it
is why the notification and the App info → Permissions page are the two things to
teach people to check.

### If Play Protect quarantines it later

A debug build has no reputation, and *SMS + contacts + internet + background upload*
is heuristically close to known spyware, so a periodic Play Protect scan can
occasionally flag it: you get *"1 harmful app found"* and the app is disabled.

That is a **lab result, not a bug** — it is the defender control doing its job. Note
it, screenshot it for your report, then either restore the app or turn off Play
Protect scanning (Play Store → profile → Play Protect → settings) **only on your own
test phone**, understanding you lose that protection for every other app too.

### What it collects, and what that leaves behind

| Collection | Runtime prompt | Status-bar indicator | Other trace |
|---|---|---|---|
| Contacts / SMS / call log | yes, unless `pm grant` | **none** | permission recorded in App info |
| Photos | yes, unless `pm grant` | **none** — the green dot is camera/mic only | grant visible in App info → Permissions |
| Installed apps | none | none | — |
| Device facts | none | none | — |
| The service itself | — | **permanent notification**, cannot be swiped away | visible in Settings → Running services |

**There is no silent mode.** On a non-rooted phone, reading SMS, contacts or photos
*always* leaves a recorded grant, and a foreground service *always* shows a
notification. I did not build around either of those:

- the notification is not hidden, and the label is honest (`Lab Sync`, not
  `Sync Service`) — a generic system-sounding name is the single trick this lab
  should *teach you to spot*, not something to ship;
- no permission bypass, no exploit, no silent install, no hidden launcher entry;
- the two genuinely quiet collectors (installed apps, device facts) need no runtime
  permission at all — that is an Android design fact worth learning, not a trick.

The only zero-prompt path for the sensitive data is `adb shell pm grant`, which
requires physical access and USB debugging — i.e. the owner's consent.

---

## 7. Troubleshooting

```bash
# is the panel up and the token right?
curl -s http://127.0.0.1:8000/healthz
curl -s -H 'X-Lab-Token: pick-a-long-secret' http://127.0.0.1:8000/api/data | head -c 300

# is the tunnel actually forwarding?
curl -s https://funny-name-1234.trycloudflare.com/healthz

# what does the app say?
adb logcat -d -s LabSync AndroidRuntime | tail -40

# is the service alive? are permissions really granted?
adb shell dumpsys activity services com.lab.ctrl
adb shell dumpsys package com.lab.ctrl | grep -E 'granted=true|versionName|targetSdk'
```

| Symptom | Cause |
|---|---|
| `HTTP 401` | token missing/mismatched — re-copy from the panel's terminal |
| `HTTP 404` | panel is old — you are running a previous `panel.py` |
| All collectors fail at once | wrong URL, or tunnel down |
| Only photos fails | media permission not granted (API 33+ needs `READ_MEDIA_IMAGES`) |
| Only apps fails | `QUERY_ALL_PACKAGES` missing from the manifest |
| Works, then stops after a while | battery optimisation — see the `deviceidle` line in §4 |
| Empty call log | phone has `READ_CALL_LOG` but no calls, or permission revoked |

---

## 8. Extras

`tools/set_gps_exif.py` — stdlib-only GPS/EXIF injector for a lab image, so you can
show location leaking out of a photo file with no location permission involved:

```bash
convert -size 1080x1440 xc:'#1c4a6e' base.jpg     # or any JPEG you have
python3 tools/set_gps_exif.py base.jpg lab_photo.jpg 32.7333 74.8667
adb push lab_photo.jpg /sdcard/Pictures/
adb shell am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE \
  -d file:///sdcard/Pictures/lab_photo.jpg
```

The panel will show the thumbnail with `32.7333, 74.8667` underneath.

---

## Files

```
app/src/main/java/com/lab/ctrl/
  MainActivity.kt      one button: Allow access & start (no settings when baked)
  ExfilService.kt      foreground service, 60 s loop, uploads each dataset
  PhotoCollector.kt    MediaStore sweep: metadata + thumbnail, incremental
  AppsCollector.kt     installed-app inventory
  DeviceCollector.kt   build/device facts, no permissions needed
  Config.kt            baked BuildConfig URL+token, else on-device prefs
  Http.kt              POST with token, real error reporting
panel.py                        server: multi-device store, token auth, JSON API
static/index.html               the dashboard UI (served at /)
docs/SETUP-VM-THEN-PHONE.md     tutorial: VM first, then your phone
cloudflared/config.yml.example  named-tunnel config template for your domain
tools/start.sh                  one command: panel + tunnel + the URL/token to type
tools/cloudflare-setup.sh       creates the tunnel + config + DNS record
tools/dns-audit.py              is my domain on Cloudflare? what would a move break?
tools/test_panel.py             smoke test: multi-device, persistence, migration
tools/set_gps_exif.py           lab image metadata helper (GPS in a JPEG)
```

Verify the panel without a phone:

```bash
python3 tools/test_panel.py     # 27 checks, stdlib only, runs in a temp dir
```

Legal note, once more: your phone, your panel, your network. Keep it that way.
