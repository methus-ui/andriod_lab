#!/usr/bin/env bash
# LAB ONLY — install the app without switching Play Protect off.
#
# The package installer shows "App blocked to protect your device" for a side-loaded
# APK with SMS / contacts / call-log permissions. adb is a trusted installer: it does
# not show that screen at all, so the scanner can stay on the whole time.
#
#   ./tools/install-apk.sh                 download the newest release APK and install it
#   ./tools/install-apk.sh path/to.apk     install a local file
#   ./tools/install-apk.sh --wireless 192.168.1.42:37419
#                                          (after pairing — see below)
#
# Phone side, once: Settings -> About phone -> tap "Build number" 7x ->
# Developer options -> USB debugging. Plug the cable, tap "Allow" on the phone.
#
# No cable? Android 11+: Developer options -> Wireless debugging -> Pair device with
# pairing code, then:
#   adb pair 192.168.1.42:41234      (port + code from that dialog)
#   ./tools/install-apk.sh --wireless 192.168.1.42:37419

set -euo pipefail

REPO="${REPO:-methus-ui/andriod_lab}"
URL="https://github.com/$REPO/releases/latest/download/app-debug.apk"
APK="${APK:-/tmp/lab-app-debug.apk}"
SERIAL=""

die() { echo "error: $*" >&2; exit 1; }

while [ $# -gt 0 ]; do
    case "$1" in
        --wireless) SERIAL="${2:-}"; [ -n "$SERIAL" ] || die "--wireless needs host:port"; shift 2 ;;
        -h|--help) sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) APK="$1"; shift ;;
    esac
done

command -v adb >/dev/null || die "adb is missing: sudo apt install android-tools-adb"
command -v curl >/dev/null || die "curl is missing: sudo apt install curl"

# ---- 1. have a real APK -----------------------------------------------------
if [ -f "$APK" ]; then
    echo "==> using $APK"
else
    echo "==> downloading the newest release APK"
    curl -fL --retry 2 --max-time 180 -o "$APK" "$URL" \
        || die "download failed — is the release published? ($URL)"
fi

SIZE=$(wc -c <"$APK" | tr -d ' ')
head -c 2 "$APK" | grep -q 'PK' || die "$APK is not an APK — download it again"
[ "$SIZE" -gt 300000 ] || die "$APK is only $SIZE bytes — cut-off download"
unzip -l "$APK" 2>/dev/null | grep -q 'classes.*\.dex' || die "$APK has no classes.dex"
echo "    ${SIZE} bytes, looks like an app"

# ---- 2. find the phone ------------------------------------------------------
if [ -n "$SERIAL" ]; then
    echo "==> connecting to $SERIAL"
    adb connect "$SERIAL" >/dev/null 2>&1 || true
else
    adb start-server >/dev/null 2>&1 || true
    COUNT=$(adb devices | awk 'NR>1 && $2=="device"' | wc -l | tr -d ' ')
    if [ "$COUNT" = "0" ]; then
        echo
        adb devices
        echo
        echo "No phone is authorised yet. Either:"
        echo "  - plug the USB cable, then tap 'Allow USB debugging' on the phone"
        echo "  - or use wireless debugging: adb pair <ip>:<pair-port>   (code on the phone)"
        echo "    then: $0 --wireless <ip>:<connect-port>"
        exit 1
    fi
    [ "$COUNT" = "1" ] || die "more than one device is connected — pass --wireless <serial>"
    SERIAL=$(adb devices | awk 'NR>1 && $2=="device"{print $1; exit}')
fi
echo "==> device: $SERIAL"

# ---- 3. install -------------------------------------------------------------
echo "==> installing (Play Protect stays on — adb is a trusted installer)"
if OUT=$(adb -s "$SERIAL" install -r "$APK" 2>&1); then
    echo "$OUT"
else
    echo "$OUT"
    case "$OUT" in
        *INSTALL_FAILED_UPDATE_INCOMPATIBLE*|*signatures*do*not*match*)
            echo
            echo "The phone has an older build signed with a different debug key."
            echo "Removing it and installing fresh — your device ID and everything already"
            echo "on the panel is kept, because that lives on the server, not the phone."
            adb -s "$SERIAL" uninstall com.lab.ctrl >/dev/null 2>&1 || true
            adb -s "$SERIAL" install "$APK" || die "install failed again"
            ;;
        *) die "install failed — copy the line above and read the code it mentions" ;;
    esac
fi

echo
echo "Installed. On the phone: open the app, tap 'Allow access & start',"
echo "then allow Photos / SMS / Contacts / Call log and the notification."
echo
if [ -f "$APK" ]; then
    echo "Play Protect may still pop a 'this app may be harmful' notice later:"
    echo "choose 'Keep app' — you do not need to switch the scanner off."
fi
