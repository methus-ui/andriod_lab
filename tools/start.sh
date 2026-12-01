#!/usr/bin/env bash
# LAB TOOL — start the panel (and a tunnel) and print exactly what to type on the phone.
#
#   ./tools/start.sh                     panel + Cloudflare quick tunnel (works on mobile data)
#   ./tools/start.sh --named lab.example.com   panel + YOUR domain (stable URL)
#   ./tools/start.sh --lan               panel on this Wi-Fi only, no tunnel
#   ./tools/start.sh --local             localhost only (panel + browser on this machine)
#   ./tools/start.sh --named lab.example.com --open    DEMO: same, but NO token at all
#
# The token is saved to .lab_token so restarts keep the same one — the phone stores
# it, and a changing token is the #1 reason a device silently stops syncing.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PORT=8000
TOKEN=""
OPEN=0
MODE="tunnel"
NAMED=""
TUNNEL_NAME="lab-panel"
TOKEN_FILE="$ROOT/.lab_token"
PANEL_LOG="$ROOT/.panel.log"
TUNNEL_LOG="$ROOT/.tunnel.log"

usage() { sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 0; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --port)      PORT="${2:?}"; shift 2 ;;
    --password)  TOKEN="${2:?}"; shift 2 ;;
    --token)     TOKEN="${2:?}"; shift 2 ;;   # same thing, older name
    --named)     MODE="named"; NAMED="${2:?}"; shift 2 ;;
    --open|--demo) OPEN=1; shift ;;
    --lan)       MODE="lan"; shift ;;
    --local)     MODE="local"; shift ;;
    --no-tunnel) MODE="local"; shift ;;
    -h|--help)   usage ;;
    *) echo "unknown option: $1 (try --help)" >&2; exit 2 ;;
  esac
done

# ---------------------------------------------------------------- token
if [[ "$OPEN" == "1" ]]; then
  TOKEN=""                      # demo mode: the panel does not ask for one
elif [[ -z "$TOKEN" ]]; then
  if [[ -f "$TOKEN_FILE" ]]; then
    TOKEN="$(cat "$TOKEN_FILE")"
  else
    TOKEN="$(python3 -c 'import secrets;print(secrets.token_urlsafe(12))')"
    printf '%s\n' "$TOKEN" > "$TOKEN_FILE"
    chmod 600 "$TOKEN_FILE" 2>/dev/null || true
  fi
fi

cleanup() {
  [[ -n "${CF_PID:-}"    ]] && kill "$CF_PID"    2>/dev/null || true
  [[ -n "${PANEL_PID:-}" ]] && kill "$PANEL_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

# ---------------------------------------------------------------- panel
HOST="127.0.0.1"
[[ "$MODE" == "lan" ]] && HOST="0.0.0.0"

PANEL_ARGS=(--host "$HOST" --port "$PORT")
if [[ "$OPEN" == "1" ]]; then PANEL_ARGS+=(--open); else PANEL_ARGS+=(--token "$TOKEN"); fi
python3 panel.py "${PANEL_ARGS[@]}" > "$PANEL_LOG" 2>&1 &
PANEL_PID=$!

for _ in $(seq 1 100); do
  if curl -fsS "http://127.0.0.1:$PORT/healthz" >/dev/null 2>&1; then break; fi
  if ! kill -0 "$PANEL_PID" 2>/dev/null; then
    echo "panel failed to start (port $PORT busy? try --port $((PORT+1))):" >&2
    tail -20 "$PANEL_LOG" >&2
    exit 1
  fi
  sleep 0.1
done

# ---------------------------------------------------------------- tunnel
URL=""
CF_PID=""
INSTALL_HINT="curl -L -o cloudflared https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 && chmod +x cloudflared && sudo mv cloudflared /usr/local/bin/"

if [[ "$MODE" == "tunnel" || "$MODE" == "named" ]]; then
  if ! command -v cloudflared >/dev/null 2>&1; then
    echo "cloudflared not found — install it, then re-run:" >&2
    echo "  $INSTALL_HINT" >&2
    echo "falling back to local-only" >&2
    MODE="local"
  fi
fi

if [[ "$MODE" == "tunnel" ]]; then
  : > "$TUNNEL_LOG"
  cloudflared tunnel --url "http://127.0.0.1:$PORT" --no-autoupdate > "$TUNNEL_LOG" 2>&1 &
  CF_PID=$!
  echo "starting Cloudflare quick tunnel…"
  for _ in $(seq 1 300); do
    URL="$(grep -Eo 'https://[a-zA-Z0-9-]+\.trycloudflare\.com' "$TUNNEL_LOG" 2>/dev/null | head -1 || true)"
    [[ -n "$URL" ]] && break
    if ! kill -0 "$CF_PID" 2>/dev/null; then
      echo "tunnel exited — see $TUNNEL_LOG" >&2; tail -20 "$TUNNEL_LOG" >&2; MODE="local"; break
    fi
    sleep 0.1
  done
  if [[ -z "$URL" && "$MODE" == "tunnel" ]]; then
    echo "no tunnel URL after 30s — see $TUNNEL_LOG; falling back to local" >&2
    MODE="local"
  fi
fi

if [[ "$MODE" == "named" ]]; then
  : > "$TUNNEL_LOG"
  cloudflared tunnel run "$TUNNEL_NAME" > "$TUNNEL_LOG" 2>&1 &
  CF_PID=$!
  URL="https://$NAMED"
  echo "starting named tunnel '$TUNNEL_NAME'…"
  sleep 1
  if ! kill -0 "$CF_PID" 2>/dev/null; then
    echo "tunnel exited — run ./tools/cloudflare-setup.sh $NAMED first" >&2
    tail -20 "$TUNNEL_LOG" >&2
  fi
fi

if [[ "$MODE" == "lan" ]]; then
  IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
  [[ -z "$IP" ]] && IP="$(ipconfig getifaddr en0 2>/dev/null || echo '')"
  URL="http://${IP:-YOUR-LAN-IP}:$PORT"
  if [[ -z "$IP" ]]; then
    echo "WARNING: could not detect a LAN IP. Find it with 'ip addr' / 'ipconfig'." >&2
  fi
fi

# ---------------------------------------------------------------- summary
if [[ "$MODE" == "lan" ]]; then
  CHECK_HINT="on the same Wi-Fi as this computer"
else
  CHECK_HINT="on mobile data with Wi-Fi OFF"
fi

cat <<BOX

  ┌──────────────────────────────────────────────────────────────────────┐
  │  BAKE THESE INTO THE APK (README section 1) — not typed into the app │
  └──────────────────────────────────────────────────────────────────────┘

     Panel URL   ${URL:-http://127.0.0.1:$PORT (this machine only)}

     Password    ${TOKEN:-(none — demo mode, anyone with the URL can read it)}

  Browser: ${URL:-http://127.0.0.1:$PORT}   → enter the password once, stays logged in.
  Phone:   the app asks for nothing — tap "Allow access & start", accept the
           Android permission dialogs, done.

  Check from the phone's browser first, ${CHECK_HINT}:
     ${URL:-http://127.0.0.1:$PORT}/healthz     → should print {"ok": true, ...}

  Dashboard on this computer:  http://127.0.0.1:$PORT

BOX

case "$MODE" in
  tunnel) echo "  NOTE: a quick tunnel gets a NEW random URL every time you restart."
          echo "        A URL baked into the APK cannot change without a rebuild, so"
          echo "        use --named <your.domain> for anything you keep installed."
          echo "        Logs: $PANEL_LOG  $TUNNEL_LOG"
          echo ;;
  named)  echo "  This URL is stable. Bake it into the APK once (README section 1):"
          echo "     LAB_PANEL_URL=$URL"
          if [[ "$OPEN" != "1" ]]; then echo "     LAB_PANEL_TOKEN=$TOKEN   (the phone's copy of the password)"; fi
          echo "  ...as GitHub repository secrets, and the phone needs zero setup."
          echo "  Logs: $TUNNEL_LOG" ; echo ;;
  lan)    echo "  LAN mode: the panel is bound to 0.0.0.0. Only devices on this Wi-Fi"
          echo "  can reach it. Ctrl-C when you are done." ; echo ;;
  local)  echo "  Local only: the phone cannot reach this. Use a tunnel for mobile data." ; echo ;;
esac

echo "  Ctrl-C to stop everything."
wait
