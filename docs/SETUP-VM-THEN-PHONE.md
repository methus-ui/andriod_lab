# Set it up on a VM first, then your phone

Order matters: **VM → real phone**. The VM is disposable, has no personal data, and
you can break it repeatedly while you get the panel, the token and the permissions
right. Only once a device shows up correctly do you touch your own phone.

Total time: ~40 minutes for the VM, ~10 for the phone.

Legend: **✅ checkpoint** = stop and confirm before continuing. If a checkpoint
fails, the problem is in *that* step, not the next one.

---

## 0. What you need

| Thing | Notes |
|---|---|
| A computer that runs the panel | your laptop is fine; it must stay awake while testing |
| Python 3 | `python3 --version` — anything ≥ 3.8 |
| VirtualBox (or VMware) | free, any recent version |
| Android-x86 9.0 ISO | ~900 MB, from android-x86.org → "Download" → `android-x86_64-9.0-r2.iso` (Bliss OS 11+ works too) |
| The APK | from your repo's Actions run → **lab-apk** artifact → `app-debug.apk` |
| ADB | `sudo apt install android-tools-adb` (Linux), `brew install android-platform-tools` (macOS), or the platform-tools zip from Google (Windows) |

Not needed: Android Studio, a Google account, a SIM card, or a rooted host.

---

## 1. Start the panel on your computer

```bash
cd andriod_lab
python3 panel.py --token pick-a-long-secret
```

It prints the token. **Write it down** — the app needs it in step 3.

✅ **Checkpoint:** `curl -s http://127.0.0.1:8000/healthz` returns
`{"ok": true, "service": "lab-panel"}`.

Leave that terminal open. Keep it on `127.0.0.1` — the VM will reach it at
`10.0.2.2` (VirtualBox NAT maps that to your host's loopback), so the port never
has to face your network.

---

## 2. Build and boot the VM

### 2.1 Create the VM

1. VirtualBox → **New**
   - Name: `android-lab`
   - Type: **Linux**, Version: **Other Linux (64-bit)**
   - RAM: **2048 MB** (4096 if you have it)
   - Disk: **8 GB**, VDI, dynamically allocated
2. **Settings → System**: leave EFI **off** (Android-x86 9 boots on legacy BIOS)
3. **Settings → Network**: Adapter 1 → **NAT** (default)
4. **Settings → Storage**: click the empty CD icon → **Choose a disk file** →
   pick the Android-x86 ISO

### 2.2 Install Android

1. Start the VM → boot menu → **Installation — Install Android-x86 to harddisk**
2. **Create/Modify partitions** → **No** (don't use GPT) → **New** → **Primary** →
   the whole size → **Bootable** → **Write** → type `yes` → **Quit**
3. Choose that partition → format as **ext4** → **Yes**
4. Install GRUB → **Yes** → **Yes** (install `/system` as read-write → Yes)
5. Reboot. If it boots to the ISO menu again, shut down, remove the ISO from
   **Settings → Storage**, start again.

✅ **Checkpoint:** you're on the Android home screen. Tap through the setup
(skip Google sign-in — this is a lab VM, don't attach an account).

### 2.3 Make the VM reachable from your computer

In the Android VM, open the browser and load `http://10.0.2.2:8000/healthz`.

✅ **Checkpoint:** you see `{"ok": true, ...}`. If not:
- panel not running → restart it
- panel bound to `127.0.0.1` and you used a **Bridged** adapter instead of NAT → switch back to NAT, or start the panel with `--host 0.0.0.0`

### 2.4 Turn on ADB over the network

Android-x86 has no USB, so ADB goes over TCP:

1. Settings → **About tablet** → tap **Build number** 7 times → "You are now a developer"
2. Settings → **System → Advanced → Developer options** → enable **ADB over network**
   (newer builds: **Root access → ADB only** helps too)
3. Find the VM's address: it's shown under Developer options, or Settings → About →
   Status → IP address. With NAT it is usually **10.0.2.15**

From your computer:

```bash
adb connect 10.0.2.15:5555
adb devices
```

✅ **Checkpoint:** `adb devices` lists `10.0.2.15:5555   device` (not `offline`).

> If the toggle is missing, open a root shell inside the VM (Alt+F1 on the console,
> log in as `root`) and run:
> `setprop service.adb.tcp.port 5555; stop adbd; start adbd`
> Then Alt+F7 to return to the GUI.

---

## 3. Install the APK and grant permissions

```bash
adb install -r app-debug.apk

for p in READ_CONTACTS READ_SMS READ_CALL_LOG READ_EXTERNAL_STORAGE; do
  adb shell pm grant com.lab.ctrl android.permission.$p
done
```

Android 9 doesn't have the Android 13 media permissions, so `READ_EXTERNAL_STORAGE`
is the one that matters here. Errors saying `Unknown permission` for
`READ_MEDIA_IMAGES`/`POST_NOTIFICATIONS` are expected and harmless on API 28.

✅ **Checkpoint:** `adb shell dumpsys package com.lab.ctrl | grep granted=true` shows
the four permissions.

### 3.1 Seed some data (the VM starts empty)

```bash
# an SMS (as root-ish shell user; if it errors, try `adb root` first)
adb shell content insert --uri content://sms/inbox \
  --bind address:s:+919999999999 \
  --bind body:s:"lab test message one" \
  --bind date:l:1764579300000

# a photo with GPS in it, so the EXIF lesson lands
convert -size 1080x1440 xc:'#1c4a6e' base.jpg        # or any JPEG you own
python3 tools/set_gps_exif.py base.jpg lab_photo.jpg 32.7333 74.8667
adb push lab_photo.jpg /sdcard/Pictures/
adb shell am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE \
  -d file:///sdcard/Pictures/lab_photo.jpg

# a contact — easiest through the UI:
adb shell am start -a android.intent.action.INSERT \
  -t vnd.android.cursor.dir/contact -e name "Test Person" -e phone "+911234567890"
# then tap Save in the VM window
```

Don't worry if the SMS insert fails — the app will still show contacts, apps,
device info and the photo. An empty SMS sheet is a starting point, not a failure.

---

## 4. Point the app at the panel and sync

In the VM, open the **Lab Sync** app:

1. **Panel URL:** `http://10.0.2.2:8000`
2. **Token:** the one from step 1
3. **Save panel settings**
4. **Grant permissions** (if you already used `pm grant`, they'll show as granted)
5. **Sync now**

The status box should fill in within a few seconds:

```
Last run: 14:02:11  (6 ok, 0 failed)
device: 1 ok
apps: 214 ok
contacts: 1 ok
sms: 1 ok
calllog: 0 ok
photos: 1 ok
```

✅ **Checkpoint:** the panel (on your computer) now shows a device named
**"innotek GmbH VirtualBox"** with the photo, the contact and the SMS. Open the
**Photos** sheet and click the tile — you should see `GPS in EXIF: 32.73330, 74.86670`
underneath a photo the VM never took.

If the run shows failures, the status box names the reason (`HTTP 401` = token,
`HTTP 404` = old panel, timeouts = wrong URL).

**This VM is now a permanent entry in your panel.** Leave it there. In the next
section your phone becomes a *second* device next to it — that is the whole point of
the multi-device change.

---

## 5. Now the physical phone

What's different from the VM: it's on mobile data (not your LAN), Android will try to
kill the service in the background, and every meaningful permission is a real dialog.

### 5.1 Give the panel a public HTTPS address

A phone on mobile data cannot reach `127.0.0.1` or `10.0.2.2`. Use your own Cloudflare
domain (see README §3B) — this is also what makes the app **still work next week**,
which is your "install it days later and it should still show up" requirement:

```bash
python3 panel.py --token pick-a-long-secret        # terminal 1, stays on 127.0.0.1
./tools/cloudflare-setup.sh lab.yourdomain.com     # once
cloudflared tunnel run lab-panel                   # terminal 2
```

✅ **Checkpoint:** from your phone's browser (on mobile data, Wi-Fi off):
`https://lab.yourdomain.com/healthz` → `{"ok": true, ...}`.

> A quick tunnel (`cloudflared tunnel --url …`) also works but gives a **new random
> URL every restart**. When that URL dies, the phone silently keeps failing and the
> device looks "gone" from the panel — except it isn't, it's just not syncing. A named
> tunnel on your own domain is the fix, and it's why step 5.1 comes before 5.2.

### 5.2 Enable USB debugging and install

1. Phone → Settings → About phone → tap **Build number** 7× → developer mode
2. Settings → System → **Developer options** → **USB debugging** on
3. Plug in, accept the "Allow USB debugging?" prompt on the phone

```bash
adb devices                      # must show your phone as "device"
adb install -r app-debug.apk

for p in READ_CONTACTS READ_SMS READ_CALL_LOG READ_EXTERNAL_STORAGE; do
  adb shell pm grant com.lab.ctrl android.permission.$p
done
# Android 13+ only:
adb shell pm grant com.lab.ctrl android.permission.READ_MEDIA_IMAGES
adb shell pm grant com.lab.ctrl android.permission.POST_NOTIFICATIONS

# stop Android from killing the service in the background
adb shell dumpsys deviceidle whitelist +com.lab.ctrl
```

### 5.3 Configure and sync

Open **Lab Sync** on the phone:

1. **Panel URL:** `https://lab.yourdomain.com`
2. **Token:** same token
3. **Save panel settings** → **Sync now**

✅ **Checkpoint:** the panel's device picker now lists **two** devices — your phone
and the VirtualBox VM. Both keep their own data. Switching between them in the
left-hand dropdown is how you compare a clean VM against a real phone.

### 5.4 Battery and OEM quirks

| Phone | What to do |
|---|---|
| Xiaomi / Redmi (MIUI, HyperOS) | Settings → Apps → Lab Sync → **Autostart** on, **Battery saver → No restrictions** |
| Realme / Oppo / OnePlus | Settings → Battery → **App battery management** → Lab Sync → **Allow background activity** |
| Samsung | Settings → Battery → **Background usage limits** → add Lab Sync to **Never sleeping apps** |
| Vivo / iQOO | Settings → Battery → **Background power consumption management** → allow |

Without this, the sync stops when the screen is off for a while and the panel shows
`last seen: 3 h ago`.

---

## 6. "I installed it days later — will it still be there?"

Yes, and here's exactly how that works, because it's three separate things:

**1. The device identity survives.** The app sends `X-Device-Id` with every upload,
derived from `ANDROID_ID` — which is stable for a given app signing key on a given
device. Uninstall it, reinstall the same APK next week, and the panel recognises it as
the same phone, not a new one. (Factory reset changes it. A different signing key
changes it. Both are correct behaviour.)

**2. The panel never deletes anything.** `lab_data.json` holds every device you have
ever synced. There is no TTL, no idle timeout, no "prune after N days". A phone that
goes quiet for two months still appears in **All devices** with `last seen: 2 months
ago`. The only removal is the **Forget** button, or:

```bash
python3 panel.py --forget <device-id>
```

and even then the device re-registers the next time it syncs.

**3. The URL has to still exist.** This is the one that bites people. The APK stores
the panel URL and token on the device. If the URL died in the meantime, the app keeps
failing every 60 s and the panel shows nothing new — the device is still in the list,
just stale. That's why:

- use a **named tunnel on your own domain** (stable), not a quick tunnel (rotates);
- if you rotate the token, update it in the app the same day;
- `last seen` in the device picker tells you instantly whether the phone is talking.

### Reading the freshness tags

| Tag | Meaning |
|---|---|
| **live** (green) | synced within the last 2 hours |
| **N hours ago** (amber) | stale — phone asleep, battery optimisation, or offline |
| **N days ago** (grey) | device is gone or the URL/token changed |

---

## 7. Troubleshooting

```bash
# is the device actually uploading? (watch the panel terminal)
#   you should see a line every 60 s: device name, bucket, KB, rev

# what does the app think?
adb logcat -d -s LabSync AndroidRuntime | tail -40

# is the service alive?
adb shell dumpsys activity services com.lab.ctrl

# did the grants stick?
adb shell dumpsys package com.lab.ctrl | grep -E 'granted=true'

# VM: is the panel reachable from inside the guest?
#   open http://10.0.2.2:8000/healthz in the VM's browser
```

| Symptom | Cause | Fix |
|---|---|---|
| No device at all | never synced / wrong token | status box in the app; `HTTP 401` = token |
| Device appears, everything 0 | permissions denied | `pm grant`, or the in-app Grant button |
| Only photos 0 | media permission | Android 13+: `READ_MEDIA_IMAGES`; ≤12: `READ_EXTERNAL_STORAGE` |
| Only apps 0 | `QUERY_ALL_PACKAGES` missing | it's in the manifest — rebuild from this repo |
| Was working, now stale | battery optimisation, or the URL changed | §5.4, and check the tunnel is still running |
| Two entries for one phone | you reset the phone, or re-signed the APK | that's correct; forget the old one |
| Panel forgets devices on restart | you're not running from the same folder | `lab_data.json` lives in the panel's working directory — start it from the same place every time |

That last row matters: run `python3 panel.py` **from the same directory every time**,
or point the panel at a fixed data file, otherwise a restart in a different folder
looks exactly like "all my devices vanished".

---

## 8. The whole thing as a checklist

```
[ ] panel.py running, token copied
[ ] VM created, Android-x86 installed, NAT adapter
[ ] VM browser reaches http://10.0.2.2:8000/healthz
[ ] adb connect 10.0.2.15:5555  → device
[ ] adb install -r app-debug.apk
[ ] 4 × pm grant
[ ] seeded 1 SMS + 1 photo + 1 contact
[ ] app: URL + token + Save + Sync now
[ ] panel shows "innotek GmbH VirtualBox" with data   ← VM done
[ ] named tunnel up: https://lab.yourdomain.com/healthz
[ ] phone: USB debugging, adb install, 4-6 × pm grant, deviceidle whitelist
[ ] phone: OEM battery setting
[ ] app on phone: URL + token + Save + Sync now
[ ] panel shows TWO devices, each with its own data
[ ] leave it a week; both devices still listed with last-seen times
```

Scope, once more: the VM and the phone must both be yours, and the panel must be one
you run. Installing this on anyone else's device is a criminal offence under India's
IT Act 2000 §66/§66C/§66D and equivalents elsewhere.
