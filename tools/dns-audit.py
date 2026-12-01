#!/usr/bin/env python3
"""
Inspector for "can I put this domain on Cloudflare?" — stdlib only, no dependencies.

  python3 tools/dns-audit.py royalgoatskashmir.com

It queries your system resolver for the records that a nameserver move can break
(A, AAAA, CNAME, MX, TXT, NS) and tells you:

  - whether the domain is already on Cloudflare
  - what your website currently points at
  - whether you have email on this domain, so you recreate MX before switching
  - whether the subdomain you want for the panel is free

It changes nothing. Read-only queries.
"""
import random
import socket
import struct
import sys

T_A, T_NS, T_CNAME, T_SOA, T_MX, T_TXT, T_AAAA = 1, 2, 5, 6, 15, 16, 28
NAMES = {T_A: "A", T_NS: "NS", T_CNAME: "CNAME", T_SOA: "SOA",
         T_MX: "MX", T_TXT: "TXT", T_AAAA: "AAAA"}
CF_SUFFIX = "cloudflare.com"


def resolver():
    try:
        with open("/etc/resolv.conf") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2 and parts[0] == "nameserver":
                    return parts[1]
    except Exception:
        pass
    return "1.1.1.1"


def read_name(msg, off):
    parts, jumped, orig = [], False, off
    while True:
        if off >= len(msg):
            break
        n = msg[off]
        if n == 0:
            off += 1
            break
        if n & 0xC0 == 0xC0:
            ptr = struct.unpack(">H", msg[off:off + 2])[0] & 0x3FFF
            if not jumped:
                orig = off + 2
                jumped = True
            off = ptr
            continue
        off += 1
        parts.append(msg[off:off + n].decode("ascii", "replace"))
        off += n
    return ".".join(parts), (orig if jumped else off)


def query(name, qtype, server, timeout=3.0):
    tid = random.randint(0, 0xFFFF)
    pkt = struct.pack(">HHHHHH", tid, 0x0100, 1, 0, 0, 0)
    for label in name.strip(".").split("."):
        pkt += bytes([len(label)]) + label.encode("ascii", "replace")
    pkt += b"\x00" + struct.pack(">HH", qtype, 1)

    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(pkt, (server, 53))
        data, _ = s.recvfrom(4096)
    except Exception:
        return []
    finally:
        s.close()

    try:
        _, _, qd, an, _, _ = struct.unpack(">HHHHHH", data[:12])
    except struct.error:
        return []

    off = 12
    for _ in range(qd):
        _, off = read_name(data, off)
        off += 4

    out = []
    for _ in range(an):
        _, off = read_name(data, off)
        if off + 10 > len(data):
            break
        rtype, _, _, rdlen = struct.unpack(">HHIH", data[off:off + 10])
        off += 10
        rd = data[off:off + rdlen]
        try:
            if rtype == T_A:
                val = socket.inet_ntoa(rd)
            elif rtype == T_AAAA:
                val = socket.inet_ntop(socket.AF_INET6, rd)
            elif rtype in (T_NS, T_CNAME):
                val, _ = read_name(data, off)
            elif rtype == T_MX:
                pref = struct.unpack(">H", rd[:2])[0]
                host, _ = read_name(data, off + 2)
                val = f"{pref} {host}"
            elif rtype == T_TXT:
                bits, i = [], 0
                while i < len(rd):
                    ln = rd[i]
                    bits.append(rd[i + 1:i + 1 + ln].decode("utf-8", "replace"))
                    i += 1 + ln
                val = "".join(bits)
            elif rtype == T_SOA:
                mname, _ = read_name(data, off)
                val = f"mname={mname}"
            else:
                val = f"{len(rd)} bytes"
        except Exception:
            val = "<unparsed>"
        out.append((NAMES.get(rtype, str(rtype)), val))
        off += rdlen
    return out


def ask(name, qtype, server):
    return [v for (t, v) in query(name, qtype, server) if t == NAMES[qtype]]


def main():
    domain = (sys.argv[1] if len(sys.argv) > 1 else "").strip().lower()
    if not domain:
        print("usage: python3 tools/dns-audit.py example.com")
        return 2
    server = resolver()
    print(f"resolver {server}\n")

    ns = ask(domain, T_NS, server)
    print(f"nameservers for {domain}")
    for n in ns:
        print(f"  {n}")
    on_cf = bool(ns) and any(n.lower().endswith(CF_SUFFIX) for n in ns)
    print()
    if on_cf:
        print("  VERDICT: already on Cloudflare — you can create a tunnel today.\n")
    elif ns:
        print("  VERDICT: not on Cloudflare. You must add the site in the Cloudflare")
        print("           dashboard and change these nameservers at your registrar.\n")
    else:
        print("  VERDICT: no NS answer — check the domain is spelled correctly and")
        print("           registered/active.\n")

    a = ask(domain, T_A, server)
    aaaa = ask(domain, T_AAAA, server)
    print(f"website (apex {domain})")
    for v in a:
        print(f"  A     {v}")
    for v in aaaa:
        print(f"  AAAA  {v}")
    for v in a:
        guess = "Netlify" if v.startswith("75.2.60.") else ""
        if guess:
            print(f"        ↑ looks like {guess} — keep this A record when you move DNS")
    print()

    www = ask("www." + domain, T_CNAME, server) + ask("www." + domain, T_A, server)
    print("website (www)")
    for v in www:
        print(f"  {v}")
    print()

    print(f"email on @{domain}  (recreate these in Cloudflare BEFORE switching NS)")
    mx = ask(domain, T_MX, server)
    spf = [t for t in ask(domain, T_TXT, server) if t.lower().startswith("v=spf1")]
    dmarc = ask("_dmarc." + domain, T_TXT, server)
    if not mx and not spf:
        print("  no MX, no SPF — probably no mailbox here, nothing to preserve for mail")
    for v in mx:
        print(f"  MX    {v}")
    for v in spf:
        print(f"  SPF   {v}")
    for v in dmarc:
        print(f"  DMARC {v}")
    print()

    print("subdomain check for the panel")
    for name in ("lab." + domain, "panel." + domain):
        hits = ask(name, T_A, server) + ask(name, T_CNAME, server)
        state = "already in use: " + ", ".join(hits) if hits else "free"
        print(f"  {name:36s} {state}")
    print()
    print("next: add the site to Cloudflare (free plan) → copy its 2 nameservers into")
    print("      your registrar → wait for Active → ./tools/cloudflare-setup.sh lab."
          + domain)
    return 0


if __name__ == "__main__":
    sys.exit(main())
