# Android collection lab — build in the browser, run on Waydroid

Everything here targets a device **you own**. No Android Studio required.

```
android_lab/
├── .github/workflows/build.yml   ← GitHub builds your APK automatically
├── app/build.gradle
├── app/src/main/AndroidManifest.xml
├── app/src/main/java/com/lab/ctrl/MainActivity.kt    ← asks permissions, starts service
├── app/src/main/java/com/lab/ctrl/ExfilService.kt    ← reads Contacts + SMS, POSTs to panel
├── build.gradle
├── docs/                        ← what the APK is, what it's worth, how photos would work
│   ├── 01-what-your-apk-is.md
│   ├── 02-what-attackers-do-with-it.md
│   └── 03-adding-photos.md
├── settings.gradle
├── gradle.properties
├── panel.py                      ← local dashboard at 127.0.0.1:8000
└── tools/set_gps_exif.py         ← stdlib-only: inject GPS EXIF into a lab JPEG
```

## Read the analysis first

Three write-ups in `docs/` explain what this APK is and what it is worth to an attacker:

| Document | What it covers |
|---|---|
| [`docs/01-what-your-apk-is.md`](docs/01-what-your-apk-is.md) | Full static read: components, permissions, service loop, transport, build chain, data-flow map. What the APK does **and does not** collect. |
| [`docs/02-what-attackers-do-with-it.md`](docs/02-what-attackers-do-with-it.md) | Contacts → social engineering; SMS → OTP/account takeover; the combination; delivery by sideload; the attacker's own footguns as defender signals; detection commands. |
| [`docs/03-adding-photos.md`](docs/03-adding-photos.md) | Photo collection does **not** exist yet. This is the design: the four-era media permission model, a drop-in `PhotoModule.kt`, the `panel.py` patch, Waydroid seeding, and why a media read fires no privacy dot. |

Short version: the APK collects **contacts + SMS inbox only**, in cleartext, every
60 s, to an **unauthenticated** panel. No photos, camera, location, files, or call log.

## 1. Build the APK in a browser (no Android Studio)

1. Create a repo at github.com → **New repository** → Private → Create.
2. On the repo page: **uploading an existing file** → drag in *everything inside* this
   `android_lab/` folder (including the `.github` folder — on Windows press `Ctrl+H` to see it).
3. Commit. **Actions** tab → *Build Lab APK* starts automatically (~4–6 min).
4. When it goes green, open the run → scroll to **Artifacts** → download **lab-apk.zip**.
5. Unzip it → you have `app-debug.apk`.

## 2. Panel on your host

```bash
cd android_lab
sed -i 's/HOST, PORT = "127.0.0.1", 8000/HOST, PORT = "0.0.0.0", 8000/' panel.py
python3 panel.py
```

Leave it running. Browser: <http://127.0.0.1:8000> (empty until the phone syncs).

Bind `0.0.0.0` because the Waydroid container is on a separate bridge interface.

## 3. Install on Waydroid

```bash
waydroid status                       # must say "Session: RUNNING"
waydroid app install app-debug.apk
```

Then grant permissions (Waydroid is rooted, so this works):

```bash
sudo waydroid shell pm grant com.lab.ctrl android.permission.READ_CONTACTS
sudo waydroid shell pm grant com.lab.ctrl android.permission.READ_SMS
```

## 4. Seed test data (Waydroid starts empty)

```bash
# SMS — most reliable
sudo waydroid shell content insert --uri content://sms/inbox \
  --bind address:s:+919999999999 \
  --bind body:s:"lab test message one" \
  --bind date:l:1730000000000

# Contacts — needs the Contacts app open once, or:
sudo waydroid shell am start -a android.intent.action.INSERT \
  -t vnd.android.cursor.dir/contact -e name "Test Person" -e phone "+911234567890"
```

If the contact intent opens a blank screen, just use the Contacts app inside the Waydroid
window and add one by hand — that's the fastest path.

## 5. Launch and watch

```bash
waydroid app launch com.lab.ctrl
```

The app asks for permissions → tap Allow. The service starts, syncs immediately, then every 60s.
Your panel at <http://127.0.0.1:8000> shows the contacts and SMS tables, refreshing every 5s.

## Host address per platform

| Platform | `BASE` in `ExfilService.kt` |
|---|---|
| **Waydroid** | `http://192.168.240.1:8000` ← already set |
| Android Studio AVD | `http://10.0.2.2:8000` |
| Physical phone on Wi-Fi | `http://<laptop-LAN-IP>:8000` |

Check the Waydroid host IP with `ip -4 addr show waydroid0` on your host if the default
`192.168.240.1` doesn't work.

## Troubleshooting ladder (run in this order)

```bash
# 1. can the container reach your host at all?
sudo waydroid shell curl -s http://192.168.240.1:8000/api/data

# 2. is the service alive?
sudo waydroid shell dumpsys activity services com.lab.ctrl

# 3. did it crash?
sudo waydroid shell logcat -d -s AndroidRuntime | grep -i lab

# 4. are permissions really granted?
sudo waydroid shell appops get com.lab.ctrl READ_SMS
sudo waydroid shell appops get com.lab.ctrl READ_CONTACTS
```

## The controls this lab demonstrates

- **`READ_SMS` is a restricted permission.** Play Store requires a default-SMS-handler role;
  sideloading bypasses store policy but the user still must grant it, and can revoke it later.
- **Foreground service notification** — a collecting app cannot hide while running.
- **`READ_CONTACTS` surfaces in the Privacy Dashboard** with timestamp and app attribution.

Audit your own device like a responder:

```bash
sudo waydroid shell pm list packages -3
sudo waydroid shell dumpsys activity services com.lab.ctrl
```

## Scope

Loopback or your own LAN only. Never install this on another person's device and never
redistribute the APK — under India's IT Act 2000 §66 and equivalent laws that is a criminal
offence regardless of intent.
