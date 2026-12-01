# Put the panel on your own domain (Cloudflare Tunnel)

Goal: `https://lab.yourdomain.com` reaches the panel on your laptop, from a phone on
mobile data, permanently — no port forwarding, no dynamic DNS, no exposed ports.

This is the only way to get a **stable** URL, which is what a baked-in APK needs
(README §1).

Read time: 5 minutes. Doing time: ~20 minutes plus however long your registrar takes
to propagate nameservers.

---

## 0. Do you already have a website on this domain?

That is the only thing that makes this risky, so check first:

```bash
python3 tools/dns-audit.py yourdomain.com
```

You get your nameservers, what your website points at, whether you have email on the
domain, and whether `lab.yourdomain.com` is free. Nothing is changed — it is read-only.

Three outcomes:

| Audit says | Meaning |
|---|---|
| NS end in `cloudflare.com` | already on Cloudflare — skip to §4 |
| NS are someone else's (registrar, host, `*.nsone.net`, `*.spaceship.net`, …) | you must move nameservers — §2 and §3 |
| `MX` records exist | **you have email here.** Recreate those MX records inside Cloudflare *before* switching nameservers, or mail stops |

---

## 1. Add the site to Cloudflare

1. <https://dash.cloudflare.com> → **Add a site** → your domain → **Free** plan.
2. Cloudflare scans your existing DNS and shows what it found. Check it against your
   audit output: the apex `A` record (or `CNAME`) for your website, `www`, and any `MX`.
3. If something is missing (Cloudflare's scan is not perfect), add it manually with
   **Add record**.

Do **not** change nameservers yet.

---

## 2. The one setting that breaks websites: grey cloud vs orange cloud

Every record has a cloud icon:

- **Orange (proxied)** — traffic goes through Cloudflare. Required for the tunnel
  hostname. Adds Cloudflare's TLS in front of your origin.
- **Grey (DNS only)** — Cloudflare only answers DNS; traffic goes straight to your
  host, exactly like today.

**Rule of thumb:** keep your existing website records **grey** unless the host is happy
behind a proxy. If your site is on Netlify, Vercel, GitHub Pages, or a host that
manages its own TLS certificate, an orange-clouded record often breaks it with a
`526 Invalid SSL certificate` or `too many redirects`.

So:

| Record | Cloud | Why |
|---|---|---|
| apex `A` / `www` → your existing website | **grey** | your host keeps serving its own certificate; nothing changes for visitors |
| `lab` → `<uuid>.cfargotunnel.com` (the tunnel) | **orange** | the tunnel only works proxied; `cloudflared tunnel route dns` sets this for you |

If your site later shows SSL errors, check **SSL/TLS → Overview**. For a grey-clouded
origin you want `Full (strict)` (or just leave it — grey records are not proxied).
Never use `Flexible` with an origin that already redirects to HTTPS: infinite redirect
loop.

---

## 3. Switch nameservers at your registrar

1. In Cloudflare, the **Overview** page shows two nameservers, e.g.
   `anna.ns.cloudflare.com` and `bob.ns.cloudflare.com`.
2. At your registrar (Namecheap, Spaceship, GoDaddy, Hostinger, BigRock, …) open the
   domain's **Nameservers** setting and replace the current values with those two.
   Choose "custom nameservers" if the registrar offers presets.
3. Save. Propagation is usually 5–30 minutes, sometimes up to 24 h.
4. Wait for Cloudflare's zone status to turn **Active**.

Verify from the command line:

```bash
python3 tools/dns-audit.py yourdomain.com | head -8
```

You want to see the two `*.ns.cloudflare.com` entries.

**Also re-check your website** — open it in a browser, in a private window. If it still
loads, you are done with the risky part. If not, see §7.

> Keep a note of the old nameservers. Switching them back at the registrar reverts
> everything.

---

## 4. Create the tunnel

```bash
# install once
curl -L -o cloudflared \
  https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64
chmod +x cloudflared && sudo mv cloudflared /usr/local/bin/

# tunnel + config + DNS record, in one go
./tools/cloudflare-setup.sh lab.yourdomain.com
```

That runs `cloudflared tunnel login` (a browser window), creates a tunnel named
`lab-panel`, writes `~/.cloudflared/config.yml`, and creates the proxied `lab` CNAME.

Equivalent by hand:

```bash
cloudflared tunnel login
cloudflared tunnel create lab-panel         # prints the UUID
cloudflared tunnel route dns lab-panel lab.yourdomain.com
```

with `~/.cloudflared/config.yml`:

```yaml
tunnel: <uuid>
credentials-file: /home/YOU/.cloudflared/<uuid>.json
ingress:
  - hostname: lab.yourdomain.com
    service: http://127.0.0.1:8000
  - service: http_status:404
```

---

## 5. Run it

```bash
./tools/start.sh --named lab.yourdomain.com
```

It prints the URL and the token, and tells you the two values to bake into the APK.
The panel stays on `127.0.0.1` — cloudflared dials it locally, so **no port is ever
exposed**. That is the whole point of a tunnel.

Keep it running after logout:

```bash
sudo cp ~/.cloudflared/config.yml /etc/cloudflared/config.yml
sudo cloudflared service install
sudo systemctl enable --now cloudflared
```

---

## 6. Bake it into the APK

GitHub → **Settings → Secrets and variables → Actions**:

| Secret | Value |
|---|---|
| `LAB_PANEL_URL` | `https://lab.yourdomain.com` (no trailing slash) |
| `LAB_PANEL_TOKEN` | the token `start.sh` printed (also in `.lab_token`) |

Then make sure `.github/workflows/build.yml` is the version in
[`docs/build.yml.example`](../docs/build.yml.example) — that is the one that passes the
secrets into the build.

Push → download the `lab-apk` artifact → install → tap **Allow access & start**.

---

## 7. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Cloudflare zone never turns Active | registrar hasn't applied the NS change | re-check nameservers at the registrar, wait, `tools/dns-audit.py` to confirm |
| Website broken after the switch | record missing, or orange cloud on a host that manages TLS | set the record grey, or recreate the missing record from your audit output |
| `526 Invalid SSL certificate` | orange cloud + host with its own cert | set that record to DNS only (grey) |
| `too many redirects` | SSL mode `Flexible` with an HTTPS-only origin | SSL/TLS → `Full (strict)` |
| Email stopped | MX records not recreated in Cloudflare | add the MX/TXT records from the audit output |
| **Error 1033** (Argo Tunnel error) | tunnel not running, or no ingress rule for that hostname | `cloudflared tunnel run lab-panel`, check `config.yml` |
| **Error 502 / 521** | cloudflared is up but the panel isn't on `127.0.0.1:8000` | start `panel.py` |
| Phone gets `HTTP 401` | token in the APK ≠ the panel's `--token` | restart the panel with the same token, or rebuild |
| `lab` subdomain already has a record | something else is there | pick `panel.yourdomain.com` instead — `tools/cloudflare-setup.sh panel.yourdomain.com` |
| Want it gone | — | `cloudflared tunnel delete lab-panel`, delete the DNS record, switch nameservers back |

---

## 8. Optional hardening

The hostname is public and will be found by scanners. The token plus the 250 ms brake
on bad tokens is decent, but you can add a layer in front:

- **Cloudflare WAF → Rate limiting**: e.g. 30 requests/minute per IP to
  `lab.yourdomain.com/api/*`. Cheap and stops token guessing cold.
- **Cloudflare Access with a service token**: protects the hostname with
  `CF-Access-Client-Id` / `CF-Access-Client-Secret` headers. The app would have to send
  those two headers (another two `buildConfigField`s) — worth it if you ever share the
  URL, overkill for a phone-only lab.
- **Geo-block** everything except your country if you only ever use it from there.

Watch the panel's **Access** sheet: any 401 from an IP that is not you means somebody
found the hostname.

---

Scope, once more: this is for a panel you run, collecting from devices you own. Pointing
it at anyone else's device is a criminal offence — IT Act 2000 §66/§66C/§66D and
equivalents elsewhere.
