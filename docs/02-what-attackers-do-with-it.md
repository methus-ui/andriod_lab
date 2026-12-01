# What an attacker actually does with this — data → technique → control

This is the part that matters for a lab write-up. An exfiltrated JSON file is not the
attack; it is the **input** to a chain. Below, each thing your APK collects, what it
is worth on the other side, what technique it enables, and — the column that makes
this a *defensive* lab — which control breaks the chain.

Read this as an analyst, not as a recipe. Every technique named is a decade-old
public TTP documented in OWASP MASVS, MITRE ATT&CK Mobile (T1636 collection,
T1417 input capture, T1646 exfil over C2, T1474 supply chain), and the CERT-In /
banking-fraud literature. Nothing here is novel, and that is the lesson.

---

## 1. The two datasets your APK ships

### A. Contacts — the social graph

`[{name, phone}]` looks like the least sensitive thing you could steal. It is the most
**structurally** valuable, because it is relational:

| What the attacker learns | What it unlocks |
|---|---|
| Who the victim talks to, by relationship label ("Papa", "Bank Manager", "Dr. Shah") | Pretext selection — call a relative as the victim, or call the victim as a relative |
| An unlabelled number that recurs alongside family names | Often the victim's *second* SIM, second phone, or spouse — cross-device pivot |
| Colleagues clustered under one employer | Spear-phishing a whole team from one compromised phone: the phone becomes an entry point into an org |
| Phone numbers as account identifiers | Lookup on WhatsApp (profile photo, last-seen, business status), Truecaller (name, sometimes address/carrier), LinkedIn — a bare number becomes a profile |
| Inbound/outbound asymmetry | Who *trusts* the victim (their contacts will act on an SMS from them) — this is the credential for smishing *onward* |

The single most underrated consequence: **the contact list converts one compromised
device into a compromised social cluster.** The victim's phone number is the sender
ID that their own family and colleagues already trust. That is why smishing campaigns
built from stolen address books land so much better than cold lists.

### B. SMS inbox — OTPs, money, and identity documents

This is where the immediate damage is, and in India specifically it is severe because
SMS OTP is still the primary second factor for **UPI, net-banking, and most account
recovery flows**. A full inbox reliably contains:

| Message class | What it discloses | Attack it enables |
|---|---|---|
| Bank/UPI OTPs ("`123456` is your OTP for txn of ₹4,999 to VPA…") | live or recently-live codes, the *amount*, the *beneficiary VPA* | OTP interception → unauthorised transaction, if the attacker also has the victim's login (credential stuffing, reused password, sim-swap) |
| Bank alerts & statements by SMS | account last-4, IFSC, balance, salary credit, loan EMI, credit-card spends | Financial profiling → targeted loan/KYC fraud, "your card is blocked" pretexts with real numbers quoted back |
| SIM/port/activation messages | carrier, requests in progress | SIM-swap timing — the attacker knows when a port request was filed and can impersonate the follow-up |
| Password-reset and login links | which services the victim holds, reset tokens if not yet clicked | Account takeover of the *secondary* services first (email aliases, delivery apps) to reach the primary |
| Delivery / travel / e-commerce | home address, itinerary, order IDs | Physical-world knowledge: when the house is empty, where they'll be |
| KYC / Aadhaar / PAN references, policy numbers | identity attributes | Synthetic-identity and KYC-bypass fraud |
| 2FA backup codes, app-specific OTPs sent by SMS fallback | — | Recovery-path takeover after the primary credential is reset |

Two technical notes that make SMS worse than people assume:

1. **SMS is not end-to-end anything.** It sits in a world-readable-ish provider on
   the device (`content://sms`) guarded by a *single* runtime permission, and it is
   plaintext on the air interface at the SMS-C. Once any app has `READ_SMS`, your
   entire authentication history is a database query.
2. **Silence is the payload.** A well-built version of this app would never need to
   *act* — it only needs to *read within the OTP validity window* (typically 3–10
   minutes) for the code to be usable. Your 60-second poll is already inside that
   window, which is exactly the design real banking trojans use.

### C. The combination — where 1 + 1 = 10

Neither dataset alone fully takes an account. Together they close the loop:

```
contact "SBI" or "ICICI" in address book
        +  SMS alert quoting last-4 of the account
        +  SMS OTP pattern for that bank
        +  a call-back number in the contact list labelled with a real
           manager's name
        =
        a vishing script with verified, victim-specific facts,
        delivered from a number the victim already trusts,
        timed to an OTP the attacker just watched arrive.
```

That is the actual attack. The APK's job is only to supply the facts and the timing.

---

## 2. What the attacker would add next (and why it's always media)

The natural escalation from SMS is **photos**, because the camera roll is a
low-friction, high-yield target:

| Media in a normal phone | Why it's collected |
|---|---|
| Screenshots | OTP screenshots, UPI payment confirmations, bank balance screens, Aadhaar/PAN scans, "my account number" notes — the victim photographs their own secrets |
| `DCIM/Camera` | **EXIF GPS + timestamp** → home, office, school run, gym; a routine map without ever touching location permission |
| Photos of ID documents, cheques, prescriptions, insurance | Direct identity-theft and medical-privacy material |
| Received images (WhatsApp/Telegram media dirs) | Conversations, documents, forwarded PDFs, financial statements |
| Faces | Biometric spoofing material, deepfake/blackmail inputs, and (with a matching selfie video) KYC bypass attempts |

The technical reason media matters more than SMS in one respect: **reading the
existing photo library fires no status-bar indicator.** Android's green dot
(API 31+) is for *camera/mic in use* — a `MediaStore` read is silent on the status
bar. Only the Privacy Dashboard (settings, after the fact) shows it. That asymmetry
is the whole reason "photo stealer" is a distinct malware category, and it is why
your lab should demonstrate it explicitly. See `03-adding-photos.md`.

---

## 3. How this specific artifact gets deployed (the delivery chain)

Your APK is built from a public repo and sideloaded. That is not a workaround — it
is the standard delivery model for mobile malware:

```
attacker takes an app the victim *wants*
   (photo editor, modded app, "government form", game hack, fake banking KYC app)
        │
        ├─ decompile with jadx  ← trivial here: this APK ships unminified
        ├─ paste in a collection service + the collection permissions
        ├─ re-sign with the attacker's own key   ← sideloading doesn't care
        └─ distribute as a file in WhatsApp/Telegram/a "download" link
                │
                ▼
        victim taps Install, sees a permission sheet that says
        "Photos, media and files / SMS / Contacts" — and taps Allow,
        because the app's stated purpose seems to explain them
```

Three properties of *your* build that a real kit would change, and why:

| Your build | A deployed kit | Reason |
|---|---|---|
| Debug, unminified | release + R8, renamed classes, strings in resources | survivability against casual inspection |
| Cleartext HTTP to an IP | HTTPS to a rotating domain | defeat network inspection and sinkholing |
| Hardcoded `BASE` | fetched from a decoy channel (push/Telegram/remote config) | re-target without republishing the APK |

That table is a ready-made "how to spot the difference" list for the defending side:
the moment you see **no TLS + hardcoded IP + a foreground notification you can't
dismiss**, you are looking at commodity-grade, not state-grade.

---

## 4. The attacker's own footguns — every one is a defender's win

Your lab accidentally models them well. Teach them:

1. **The persistent notification** (`"Syncing data"`, `IMPORTANCE_LOW`, cannot be
   swiped away, `ExfilService:44-48`). A user who opens their notification shade
   sees it forever. This is why real kits migrate to `AccessibilityService`,
   `JobScheduler` with flex windows, or pushing work to a `WorkManager` job minutes
   after unlock. It is also why **"is there a notification I don't recognise?"** is
   the single best consumer check.
2. **The plaintext C2** (`http://…:8000`). One `tcpdump` on the bridge and the
   defender has every contact and every SMS the app ever sent — the attacker's own
   exfil channel is the forensic timeline.
3. **The unauthenticated panel.** `panel.py` guards nothing: `GET /api/data` returns
   everything, `POST` accepts anything from any host, `Content-Length` is trusted.
   Real kits get **breached** this way constantly — exposed panels indexed by mass
   scanners, then resold. Your panel is a miniature of that: if you bind `0.0.0.0`
   on a shared network, you have published your own lab data.
4. **Debug build + `allowBackup` default.** `run-as` and `adb backup` hand an
   investigator the app's own storage. Minify and `android:allowBackup="false"`
   are what a careful kit does; yours does neither, so it is perfectly forensic-friendly.
5. **No device ID, no auth, no timestamps.** The panel cannot tell two devices apart
   or order events. Two lab runs overwrite each other (`panel.py:85`). Real panels
   carry a bot ID and monotonic sequence numbers — which is also the IOC that lets a
   defender cluster victims.

---

## 5. Detection & response — the defender's half of the lab

Run these against your own Waydroid instance and record the output in your report.

```bash
# 1. Is it sideloaded third-party? (a "system-sounding" app that isn't system)
sudo waydroid shell pm list packages -3
sudo waydroid shell dumpsys package com.lab.ctrl | grep -Ei 'versionName|targetSdk|granted|debuggable'

# 2. Permissions actually held + usage timestamps (API 30+)
sudo waydroid shell appops get com.lab.ctrl READ_SMS
sudo waydroid shell appops get com.lab.ctrl READ_CONTACTS
sudo waydroid shell dumpsys usagestats | grep -i lab.ctrl     # Privacy Dashboard backing store

# 3. Is it running right now, and with what?
sudo waydroid shell dumpsys activity services com.lab.ctrl
sudo waydroid shell dumpsys notification --noredact | grep -A4 -i "Sync\|lab"

# 4. Catch the exfil in the act (the money shot for a report)
sudo tcpdump -i waydroid0 -A -s0 'tcp port 8000' | grep -E 'POST|name|phone|body'
```

Defensive conclusions you can state with evidence from this lab:

- **Sideloading is the root enabler.** Nothing here would survive Play review —
  `READ_SMS` + `READ_CONTACTS` + no default-SMS-handler role is an instant policy
  rejection. The entire chain depends on the user installing a file directly. So:
  block sideloads on managed devices (Play Protect, MDM install allowlists), and
  treat "can you install this for me?" as a social-engineering signal.
- **SMS OTP is the weakest link, not the phone.** Even with the inbox fully stolen,
  an attacker still needs a *second* factor (credential, reused password, SIM swap).
  Moving banking 2FA off SMS, and never reusing passwords, breaks the chain at the
  point where it actually matters.
- **Permissions are the choke point, and they're visible.** Notification shade,
  Privacy Dashboard, per-permission `appops` timestamps, and the green dot all exist.
  A user who reviews *who read my contacts this week* catches this app on day one.
- **The attacker's infrastructure is trivially observable.** Hardcoded IP, plaintext
  HTTP, no auth → one sniffed packet gives you the entire C2 and the entire dataset.
  Never let anyone tell you TLS-by-default is overkill.

---

## 6. What this APK can **not** do — say this plainly in your report

Being precise about the boundary is what separates a lab from a scare story:

- It cannot read photos, screenshots, camera roll, or WhatsApp media (no media permission).
- It cannot take new photos or record audio (no `CAMERA`, no `RECORD_AUDIO`).
- It cannot read location, call logs, IMEI, installed apps, clipboard, keystrokes,
  or other apps' data (no permission, and on API 29+ no access path).
- It cannot run invisibly — the foreground notification is mandatory and observed.
- It cannot read *encrypted* content, does not decrypt anything, does not root.
- It has no self-update, no remote control channel (the C2 is one-way, upload-only —
  the panel cannot task the app), and no dropper.
- It cannot survive an uninstall, and `pm revoke` stops it instantly.

Which means the whole demonstrable harm is: **an unauthenticated third party obtains
the full contact list and the full SMS inbox of the device, every 60 seconds, in
cleartext — and can act on it offline, indefinitely.** That is already enough for
financial fraud and social-engineering chains, and it is a complete lab finding
without adding a single line of code.

---

## 7. Scope — non-negotiable

Everything above is only defensible because it runs on **a device you own, on
loopback or your own LAN**. Keep the constraints in `README.md` intact:

- Never install this on a device you do not own, and never on a shared/work network.
- Never redistribute the APK or the panel. Handing this to someone else, or pointing
  `BASE` at a host you don't control, is an offence under India's **IT Act 2000 §66**
  (computer-related offences), §66C (identity theft), §66D (cheating by
  personation), and §43/§43A — and equivalents elsewhere (UK CMA 1990, US CFAA,
  EU Directive 2013/40). Intent is not a defence.
- Keep the `LAB ONLY` headers, keep the panel banners, keep `127.0.0.1` default.
  A lab artifact that reads like a weapon is a liability in a report or a classroom.
