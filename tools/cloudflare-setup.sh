#!/usr/bin/env bash
# LAB TOOL — put the panel on your own Cloudflare domain (named tunnel).
#
#   ./tools/cloudflare-setup.sh --dry-run lab.example.com     # show what it would do
#   ./tools/cloudflare-setup.sh lab.example.com                # do it
#
# Prereq: the domain is on Cloudflare (its nameservers point at Cloudflare) and
# cloudflared is installed. This script does NOT touch DNS records by hand — it
# asks cloudflared to create the CNAME for you.
set -euo pipefail

DRY=0
ARGS=()
for a in "$@"; do
  case "$a" in
    --dry-run|-n) DRY=1 ;;
    -h|--help) sed -n '2,9p' "$0"; exit 0 ;;
    *) ARGS+=("$a") ;;
  esac
done

DOMAIN="${ARGS[0]:-}"
TUNNEL="${ARGS[1]:-lab-panel}"
PORT="${PORT:-8000}"
CF_DIR="$HOME/.cloudflared"

if [[ -z "$DOMAIN" ]]; then
  echo "usage: $0 [--dry-run] <hostname> [tunnel-name]" >&2
  echo "   eg: $0 lab.example.com" >&2
  exit 2
fi

run() {
  if [[ $DRY -eq 1 ]]; then
    echo "   \$ $*"
  else
    echo "   \$ $*"
    "$@"
  fi
}

say() { echo; echo "== $*"; }

say "0. preflight"
if ! command -v cloudflared >/dev/null 2>&1; then
  echo "cloudflared not found. Install it first:" >&2
  echo "  curl -L -o cloudflared https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64" >&2
  echo "  chmod +x cloudflared && sudo mv cloudflared /usr/local/bin/" >&2
  exit 1
fi
echo "   cloudflared: $(command -v cloudflared)  ($(cloudflared --version 2>/dev/null | head -1))"
echo "   domain     : $DOMAIN"
echo "   tunnel     : $TUNNEL"
echo "   panel port : $PORT  (panel.py must be running on 127.0.0.1:$PORT)"

say "1. log in to Cloudflare (browser window, once per machine)"
if [[ -f "$CF_DIR/cert.pem" ]]; then
  echo "   already logged in ($CF_DIR/cert.pem exists)"
else
  run cloudflared tunnel login
fi

say "2. create the tunnel if it does not exist"
UUID=""
if [[ -f "$CF_DIR/cert.pem" ]] && command -v cloudflared >/dev/null 2>&1; then
  UUID="$(cloudflared tunnel list --output json 2>/dev/null \
          | python3 -c 'import json,sys
try:
    ts = json.load(sys.stdin) or []
except Exception:
    ts = []
print(next((t.get("id","") for t in ts if t.get("name")=="'"$TUNNEL"'"), ""))' 2>/dev/null || true)"
fi

if [[ -n "$UUID" ]]; then
  echo "   tunnel '$TUNNEL' exists: $UUID"
else
  echo "   creating tunnel '$TUNNEL'…"
  if [[ $DRY -eq 1 ]]; then
    echo "   \$ cloudflared tunnel create $TUNNEL"
    UUID="DRY-RUN-UUID"
  else
    OUT="$(cloudflared tunnel create "$TUNNEL")"
    echo "$OUT" | sed 's/^/   /'
    UUID="$(printf '%s' "$OUT" | sed -n 's/.*with id \([0-9a-fA-F-]\{36\}\).*/\1/p' | head -1)"
    [[ -n "$UUID" ]] || { echo "could not parse tunnel UUID" >&2; exit 1; }
  fi
fi

say "3. write $CF_DIR/config.yml"
CREDS="$CF_DIR/$UUID.json"
if [[ $DRY -eq 1 ]]; then
  echo "   (would write config.yml: hostname $DOMAIN -> http://127.0.0.1:$PORT)"
else
  mkdir -p "$CF_DIR"
  if [[ -f "$CF_DIR/config.yml" ]]; then
    cp "$CF_DIR/config.yml" "$CF_DIR/config.yml.bak.$(date +%s)"
    echo "   existing config backed up"
  fi
  cat > "$CF_DIR/config.yml" <<YAML
tunnel: $UUID
credentials-file: $CREDS

ingress:
  - hostname: $DOMAIN
    service: http://127.0.0.1:$PORT
  - service: http_status:404
YAML
  echo "   written. credentials expected at $CREDS"
  [[ -f "$CREDS" ]] || echo "   WARNING: $CREDS not found — re-run: cloudflared tunnel create $TUNNEL"
fi

say "4. point $DOMAIN at the tunnel"
run cloudflared tunnel route dns "$TUNNEL" "$DOMAIN"

say "5. done — start it"
cat <<TXT

   foreground test:
     cloudflared tunnel run $TUNNEL

   keep it running after logout (installs a systemd service):
     sudo cp $CF_DIR/config.yml /etc/cloudflared/config.yml
     sudo cloudflared service install
     sudo systemctl enable --now cloudflared
     systemctl status cloudflared --no-pager

   Then in the phone app:
     Panel URL  https://$DOMAIN
     Token      the TOKEN printed by panel.py

   Keep panel.py bound to 127.0.0.1: cloudflared connects to it locally,
   so the port itself never needs to face the internet.

TXT
