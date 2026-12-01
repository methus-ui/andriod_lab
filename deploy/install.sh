#!/usr/bin/env bash
# LAB TOOL — put the panel on an always-on server (no laptop, no tunnel).
#
#   sudo ./deploy/install.sh lab.yourdomain.com              # generates a password
#   sudo LAB_PASSWORD='something long' ./deploy/install.sh lab.yourdomain.com
#
# What it does, on a fresh Debian 12 / Ubuntu 22.04+ box:
#   /opt/lab              the panel + dashboard (data lives here, keep the folder)
#   /etc/lab-panel.env    the password, root-only, never on a command line
#   systemd lab-panel     runs as user 'lab', restarts on crash and on boot
#   Caddy                 reverse proxy on 80/443 with a Let's Encrypt certificate
#
# Prerequisites: the DNS A record for that hostname already points at this server
# and is NOT proxied (grey cloud), inbound TCP 80 + 443 open.
set -euo pipefail

DOMAIN="${1:?usage: sudo $0 <hostname>   e.g. lab.example.com}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST=/opt/lab
ENVFILE=/etc/lab-panel.env

[[ $EUID -eq 0 ]] || { echo "run me with sudo" >&2; exit 1; }

say() { echo; echo "== $*"; }

say "0. packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 caddy >/dev/null

say "1. service user + directory"
id -u lab >/dev/null 2>&1 || useradd --system --home "$DEST" --shell /usr/sbin/nologin lab
mkdir -p "$DEST"

# keep an existing database/photos if this is an upgrade
for f in lab_data.json; do
  [[ -f "$DEST/$f" ]] && echo "   keeping existing $f"
done
[[ -d "$DEST/lab_photos" ]] && echo "   keeping existing lab_photos/ ($(ls -1 "$DEST/lab_photos" | wc -l) files)"

cp "$REPO/panel.py" "$DEST/panel.py"
rm -rf "$DEST/static"
cp -r "$REPO/static" "$DEST/static"

# if the repo has an APK lying around, keep serving it after the update
for cand in "$REPO/static/app.apk" "$REPO/app-debug.apk"; do
    if [ -f "$cand" ]; then
        cp -f "$cand" "$DEST/static/app.apk"
        echo "serving the APK at /app.apk (from $cand)"
        break
    fi
done
chown -R lab:lab "$DEST"

say "2. password"
if [[ -f "$ENVFILE" ]]; then
  echo "   $ENVFILE exists — keeping the current password"
  PASS="$(sed -n 's/^LAB_PANEL_PASSWORD=//p' "$ENVFILE")"
else
  PASS="${LAB_PASSWORD:-$(python3 -c 'import secrets;print(secrets.token_urlsafe(15))')}"
  printf 'LAB_PANEL_PASSWORD=%s\n' "$PASS" > "$ENVFILE"
  chmod 600 "$ENVFILE"
  echo "   wrote $ENVFILE (root only)"
fi

say "3. systemd unit"
install -m 644 "$REPO/deploy/lab-panel.service" /etc/systemd/system/lab-panel.service
systemctl daemon-reload
systemctl enable lab-panel >/dev/null 2>&1
systemctl restart lab-panel
sleep 1
if curl -fsS http://127.0.0.1:8000/healthz >/dev/null; then
  echo "   panel answering on 127.0.0.1:8000"
else
  echo "   panel did NOT start — journalctl -u lab-panel -n 30" >&2
  exit 1
fi

say "4. https via Caddy"
if grep -q "reverse_proxy 127.0.0.1:8000" /etc/caddy/Caddyfile 2>/dev/null; then
  echo "   Caddyfile already has a panel block — leaving it alone"
else
  sed "s/lab\.example\.com/$DOMAIN/" "$REPO/deploy/Caddyfile" >> /etc/caddy/Caddyfile
  echo "   appended the $DOMAIN site to /etc/caddy/Caddyfile"
fi
systemctl reload caddy 2>/dev/null || systemctl restart caddy

say "done"
cat <<EOF

  URL        https://$DOMAIN
  password   $PASS

  The phone needs nothing new — it already carries this URL, and the baked copy of
  the password only has to match. If you changed the password just now, update the
  LAB_PANEL_TOKEN secret and rebuild the APK.

  data       $DEST/lab_data.json  +  $DEST/lab_photos/
             copy your laptop's copies in there and restart to migrate:
               scp lab_data.json root@THIS:/opt/lab/ && chown lab:lab /opt/lab/lab_data.json
               scp -r lab_photos root@THIS:/opt/lab/

  logs       journalctl -u lab-panel -f        systemctl status caddy
EOF
