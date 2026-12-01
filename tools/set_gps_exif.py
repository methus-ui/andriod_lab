#!/usr/bin/env python3
"""
LAB TOOL — inject fake GPS/EXIF into any JPEG, using only the Python stdlib.

Why: the photo-collection lab needs one image whose metadata proves the lesson —
"location leaked from a file, with no location permission ever requested."

  python3 tools/set_gps_exif.py base.jpg lab_photo.jpg 32.7333 74.8667
  # 32.7333 N, 74.8667 E -> Jammu

Then push it to the phone:
  adb push lab_photo.jpg /sdcard/Pictures/
  adb shell am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE \
    -d file:///sdcard/Pictures/lab_photo.jpg

Only ever point this at images in your own lab. It rewrites nothing else.
"""
import struct
import sys

TAG_MODEL = 0x0110
TAG_DATETIME = 0x0132
TAG_GPS_IFD = 0x8825

SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8}
ASCII, SHORT, LONG, RATIONAL = 2, 3, 4, 5


def _entry(tag, typ, count, value_bytes):
    """Pack one 12-byte IFD entry. value_bytes is either inline (<=4B) or an offset."""
    if isinstance(value_bytes, int):                       # offset into the TIFF block
        val = struct.pack("<I", value_bytes)
    else:                                                  # inline payload
        val = value_bytes.ljust(4, b"\x00")[:4]
    return struct.pack("<HHI", tag, typ, count) + val


def build_tiff(lat, lon, model, dt):
    lat_ref = b"N\x00" if lat >= 0 else b"S\x00"
    lon_ref = b"E\x00" if lon >= 0 else b"W\x00"

    def dms(v):
        v = abs(v)
        d = int(v)
        m = int((v - d) * 60)
        s = round(((v - d) * 60 - m) * 60 * 1000)
        return struct.pack("<IIIIII", d, 1, m, 1, s, 1000)

    model_b = model.encode() + b"\x00"
    dt_b = dt.encode() + b"\x00"

    # --- layout pass -------------------------------------------------------
    n_ifd0 = 3
    ifd0_size = 2 + 12 * n_ifd0 + 4
    ifd0_off = 8
    data_off = ifd0_off + ifd0_size

    model_off = data_off
    dt_off = model_off + len(model_b)
    gps_ifd_off = dt_off + len(dt_b)

    n_gps = 4
    gps_ifd_size = 2 + 12 * n_gps + 4
    gps_data_off = gps_ifd_off + gps_ifd_size

    lat_off = gps_data_off
    lon_off = lat_off + 24

    # --- IFD0 --------------------------------------------------------------
    ifd0 = struct.pack("<H", n_ifd0)
    ifd0 += _entry(TAG_MODEL, ASCII, len(model_b), model_off)
    ifd0 += _entry(TAG_DATETIME, ASCII, len(dt_b), dt_off)
    ifd0 += _entry(TAG_GPS_IFD, LONG, 1, gps_ifd_off)
    ifd0 += struct.pack("<I", 0)          # no IFD1

    # --- GPS IFD (tags 1..4, ascending) ------------------------------------
    gps = struct.pack("<H", n_gps)
    gps += _entry(1, ASCII, 2, lat_ref)
    gps += _entry(2, RATIONAL, 3, lat_off)
    gps += _entry(3, ASCII, 2, lon_ref)
    gps += _entry(4, RATIONAL, 3, lon_off)
    gps += struct.pack("<I", 0)

    tiff = b"II" + struct.pack("<HI", 42, ifd0_off)
    tiff += ifd0 + model_b + dt_b + gps + dms(lat) + dms(lon)
    return tiff


def make_app1(lat, lon, model, dt):
    payload = b"Exif\x00\x00" + build_tiff(lat, lon, model, dt)
    return b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload


def main():
    if len(sys.argv) < 5:
        print(__doc__.strip())
        return 2
    src, dst, lat, lon = sys.argv[1], sys.argv[2], float(sys.argv[3]), float(sys.argv[4])
    model = sys.argv[5] if len(sys.argv) > 5 else "Pixel 7"
    dt = "2026:12:01 09:14:00"

    data = open(src, "rb").read()
    if not data.startswith(b"\xff\xd8"):
        print(f"error: {src} is not a JPEG (needs the FF D8 header)")
        return 1

    # strip an existing APP1/Exif segment so ours is the only one
    out = bytearray(data[:2])
    i = 2
    while i < len(data) - 4:
        if data[i] != 0xFF:
            break
        marker = data[i + 1]
        seglen = struct.unpack(">H", data[i + 2:i + 4])[0]
        if marker == 0xE1 and data[i + 4:i + 10] == b"Exif\x00\x00":
            i += 2 + seglen                       # drop it
            continue
        break
    out += make_app1(lat, lon, model, dt)
    out += data[i:]

    open(dst, "wb").write(out)
    print(f"wrote {dst}  ({lat:+.4f}, {lon:+.4f})  model={model}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
