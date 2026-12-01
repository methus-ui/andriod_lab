#!/usr/bin/env bash
# LAB ONLY — get the APK onto the phone without a ZIP in the way.
#
# GitHub wraps every Actions artifact in a ZIP, and Android cannot install a ZIP:
# "There was a problem while parsing the package".
#
#   ./tools/publish-apk.sh                 newest green build -> release asset -> direct link
#   ./tools/publish-apk.sh --here FILE     copy FILE to static/app.apk and let the PANEL serve it
#   ./tools/publish-apk.sh --here          same, for ./app-debug.apk or /tmp/lab-apk/*.apk
#
# --here needs no gh, no GitHub account, no release: the phone opens the panel, logs in
# with the password, taps "Install app" and gets a plain .apk. That is the route when
# the laptop has no gh installed.

set -euo pipefail

REPO="${REPO:-methus-ui/andriod_lab}"
WORKFLOW="${WORKFLOW:-Build Lab APK}"
BRANCH="${BRANCH:-arena/c3e11c38-andriod-lab}"
OUT="${OUT:-/tmp/lab-apk}"
TAG="${TAG:-lab-apk}"
HERE="$(cd "$(dirname "$0")/.." && pwd)"

die() { echo "error: $*" >&2; exit 1; }

# everything below works on a single file, wherever it came from
verify() {
    local apk="$1"
    [ -f "$apk" ] || die "no such file: $apk"
    local size
    size=$(wc -c <"$apk" | tr -d ' ')
    head -c 2 "$apk" | grep -q 'PK' || die "$apk is not an APK (no PK header) — truncated download?"
    unzip -tqq "$apk" >/dev/null 2>&1 || die "$apk is a damaged archive — download it again"
    [ "$size" -gt 300000 ] || die "$apk is only $size bytes — that is a cut-off download"
    unzip -l "$apk" 2>/dev/null | grep -q 'classes.*\.dex' || die "$apk has no classes.dex — not an app"
    echo "    ${size} bytes, archive intact"
}

serve_here() {
    local src="${1:-}"
    if [ -z "$src" ]; then
        for cand in ./app-debug.apk "$HERE/app-debug.apk" /tmp/lab-apk/*.apk \
                    "$HOME"/Downloads/*.apk; do
            [ -f "$cand" ] && { src="$cand"; break; }
        done
    fi
    [ -n "$src" ] || die "no APK found — pass one: ./tools/publish-apk.sh --here ~/Downloads/app-debug.apk"

    echo "==> checking $src"
    verify "$src"

    mkdir -p "$HERE/static"
    cp -f "$src" "$HERE/static/app.apk"
    echo "==> copied to static/app.apk"

    if grep -q 'static/app.apk' "$HERE/.gitignore" 2>/dev/null; then :; else
        echo "    (add 'static/app.apk' to .gitignore so the binary never lands in git)"
    fi

    echo
    echo "The panel now serves it. Start the panel, then on the phone:"
    echo "    1. open the panel URL and log in with the password"
    echo "    2. tap \"Install app\" (top right) -> downloads app-debug.apk"
    echo "    3. allow installs from Chrome, tap the file, Install"
    echo
    echo "Currently hosted at /app.apk on whatever panel is running:"
    echo "    ./tools/start.sh --named lab.royalgoatskashmir.com --password '...'"
}

release_route() {
    command -v gh >/dev/null || {
        cat >&2 <<'MSG'
error: gh is not installed, so the release route is unavailable.

Two options:

A. Skip it — let the panel hand out the APK (no gh needed):
     1. download the artifact ZIP from Actions in a browser and unzip it on this laptop
     2. ./tools/publish-apk.sh --here ~/Downloads/app-debug.apk

B. Install gh:
     sudo apt install gh   (Debian/Ubuntu 23.04+), or https://cli.github.com
     gh auth login
     ./tools/publish-apk.sh
MSG
        exit 1
    }
    gh auth status >/dev/null 2>&1 || die "run 'gh auth login' first"

    echo "==> newest green build of \"$WORKFLOW\" on $BRANCH"
    local run
    run=$(gh run list --repo "$REPO" --workflow "$WORKFLOW" --branch "$BRANCH" --limit 20 \
            --json databaseId,conclusion \
            --jq '[.[] | select(.conclusion == "success")][0].databaseId // empty')
    [ -n "$run" ] || die "no successful build yet — open the Actions tab and check"
    echo "    run $run"

    rm -rf "$OUT"; mkdir -p "$OUT"
    local name
    for name in lab-apk app-debug.apk; do
        if gh run download "$run" --repo "$REPO" -n "$name" -D "$OUT" 2>/dev/null; then
            echo "    artifact: $name"
            break
        fi
    done

    local apk
    apk=$(find "$OUT" -type f -name '*.apk' | head -1 || true)
    [ -n "$apk" ] || die "could not download the artifact (network/firewall?) — download the ZIP in a browser and run: ./tools/publish-apk.sh --here ~/Downloads/app-debug.apk"
    echo "==> checking $apk"
    verify "$apk"

    echo "==> publishing release asset (tag: $TAG)"
    if ! gh release view "$TAG" --repo "$REPO" >/dev/null 2>&1; then
        gh release create "$TAG" --repo "$REPO" \
            --title "Lab APK (latest build)" \
            --notes "Tap the .apk below on the phone — it installs directly, nothing to unzip." \
            >/dev/null
    fi
    gh release upload "$TAG" "$apk" --repo "$REPO" --clobber >/dev/null

    echo
    echo "Direct .apk link (open it on the phone):"
    echo "    https://github.com/$REPO/releases/latest/download/app-debug.apk"
    echo
    echo "Or over USB, no download at all:"
    echo "    adb install -r \"$apk\""
}

case "${1:-}" in
    --here) shift; serve_here "${1:-}" ;;
    -h|--help) sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//' ;;
    *) release_route ;;
esac
