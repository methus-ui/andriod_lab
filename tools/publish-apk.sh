#!/usr/bin/env bash
# LAB ONLY — put the newest green APK somewhere the phone can install it.
#
# GitHub wraps every Actions artifact in a ZIP, and Android cannot install a ZIP:
# "There was a problem while parsing the package". This script downloads the artifact
# on your laptop, unpacks it, and publishes the bare .apk as a release asset, so the
# phone downloads one file with no unzipping step at all.
#
#   ./tools/publish-apk.sh
#
# Needs gh (already logged in) and unzip. Nothing is uploaded except the APK.

set -euo pipefail

REPO="${REPO:-methus-ui/andriod_lab}"
WORKFLOW="${WORKFLOW:-Build Lab APK}"
BRANCH="${BRANCH:-arena/c3e11c38-andriod-lab}"
OUT="${OUT:-/tmp/lab-apk}"
TAG="${TAG:-lab-apk}"

die() { echo "error: $*" >&2; exit 1; }

command -v gh   >/dev/null || die "gh is not installed (https://cli.github.com)"
command -v find >/dev/null || die "find is missing?"
gh auth status >/dev/null 2>&1 || die "run 'gh auth login' first"

echo "==> newest green build of \"$WORKFLOW\" on $BRANCH"
RUN=$(gh run list --repo "$REPO" --workflow "$WORKFLOW" --branch "$BRANCH" --limit 20 \
        --json databaseId,conclusion \
        --jq '[.[] | select(.conclusion == "success")][0].databaseId // empty')
[ -n "$RUN" ] || die "no successful build yet — open the Actions tab and check"
echo "    run $RUN"

echo "==> downloading artifact"
rm -rf "$OUT"
mkdir -p "$OUT"
# the artifact is called lab-apk today; after the workflow update it is app-debug.apk
for NAME in lab-apk app-debug.apk; do
    if gh run download "$RUN" --repo "$REPO" -n "$NAME" -D "$OUT" 2>/dev/null; then
        echo "    artifact: $NAME"
        break
    fi
done

APK=$(find "$OUT" -type f -name '*.apk' | head -1 || true)
[ -n "$APK" ] || die "no .apk inside the artifact (looked in $OUT)"
SIZE=$(wc -c <"$APK" | tr -d ' ')
echo "    $APK ($SIZE bytes)"

# sanity: really a zip/apk, really the whole file
head -c 2 "$APK" | grep -q 'PK' || die "that is not an APK (no PK header) — truncated download?"
unzip -tqq "$APK" >/dev/null 2>&1 || die "the APK archive is damaged — re-run the build"
[ "$SIZE" -gt 300000 ] || die "only $SIZE bytes, the build output looks truncated"
if ! unzip -l "$APK" | grep -q 'classes.*\.dex'; then
    die "no classes.dex inside — not an installable app"
fi
echo "    archive checks passed"

echo "==> publishing as release asset (tag: $TAG)"
if ! gh release view "$TAG" --repo "$REPO" >/dev/null 2>&1; then
    gh release create "$TAG" --repo "$REPO" \
        --title "Lab APK (latest build)" \
        --notes "Tap the .apk below on the phone — it installs directly, nothing to unzip." \
        >/dev/null
fi
gh release upload "$TAG" "$APK" --repo "$REPO" --clobber >/dev/null

LINK="https://github.com/$REPO/releases/latest/download/app-debug.apk"
echo
echo "Direct .apk link (open it on the phone):"
echo "    $LINK"
echo
echo "Or over USB, no download at all:"
echo "    adb install -r \"$APK\""
