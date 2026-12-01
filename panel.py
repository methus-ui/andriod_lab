#!/usr/bin/env python3
"""
LAB PANEL — the receiver. Run it on a machine you own; only your own phone talks to it.

  python3 panel.py                          # localhost, random token printed
  python3 panel.py --token longsecret       # fixed token (what you use with a tunnel)
  python3 panel.py --host 0.0.0.0 --token … # only behind a tunnel you control

Phone endpoints (POST, need the token):
  /api/contacts  /api/sms  /api/calllog  /api/photos  /api/device  /api/apps

Browser endpoints (GET, need the token):
  /                 dashboard (Overview / Photos / SMS / Contacts / Calls / Apps / Device)
  /api/rev          {"rev": N, "last_seen": …}   tiny — the dashboard polls this
  /api/summary      counts per sheet
  /api/<bucket>     ?offset=&limit=&q=           one sheet at a time, paged + searchable
  /photo/<id>       the stored thumbnail (cached forever; ids are content hashes)
  /api/access       last requests seen, with client IP (useful when a tunnel is public)
  /healthz          no token — for tunnel / uptime checks

Photos arrive as small base64 thumbnails on the wire, are written to lab_photos/,
and are served back as real image files. Nothing is base64'd inside the JSON the
dashboard fetches, which is what keeps it fast.

SECURITY: token on every request; no rate limiting beyond a 401 delay. Anybody who
can reach the port can try tokens, so put it on loopback, or behind Cloudflare
Tunnel + a long token.
"""
import argparse
import base64
import hashlib
import json
import os
import secrets
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

MAX_BODY = 16 * 1024 * 1024
PHOTO_DIR = "lab_photos"
DATA_FILE = "lab_data.json"
LISTS = ("contacts", "sms", "calllog", "photos", "apps")
SCALARS = ("device",)

LOCK = threading.Lock()
ACCESS = deque(maxlen=100)

STORE = {k: [] for k in LISTS}
STORE.update({k: {} for k in SCALARS})
STORE["last_seen"] = None
STORE["rev"] = 0

TOKEN = ""
DASH = ""


# --------------------------------------------------------------------- storage
def photo_id(raw: bytes) -> str:
    return hashlib.sha1(raw).hexdigest()[:16]


def save_photos(items):
    """Base64 thumbnails in -> metadata list out (no base64 kept in memory)."""
    os.makedirs(PHOTO_DIR, exist_ok=True)
    out = []
    for p in items if isinstance(items, list) else []:
        if not isinstance(p, dict):
            continue
        thumb = p.get("thumb") or ""
        if not thumb:
            continue
        try:
            raw = base64.b64decode(thumb)
        except Exception:
            continue
        if not raw:
            continue
        pid = photo_id(raw)
        path = os.path.join(PHOTO_DIR, pid + ".jpg")
        if not os.path.exists(path):
            try:
                with open(path, "wb") as f:
                    f.write(raw)
            except Exception:
                continue
        out.append({
            "id": pid,
            "name": p.get("name", ""),
            "bytes": p.get("bytes", 0),
            "taken": p.get("taken", 0),
            "added": p.get("added", 0),
            "w": p.get("w", 0),
            "h": p.get("h", 0),
            "lat": p.get("lat", 0),
            "lon": p.get("lon", 0),
            "path": p.get("path", ""),
        })
    return out


def persist():
    try:
        tmp = DATA_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(STORE, f, indent=1)
        os.replace(tmp, DATA_FILE)
    except Exception:
        pass


# ------------------------------------------------------------------- filtering
def match(row, q):
    if not q:
        return True
    q = q.lower()
    if isinstance(row, dict):
        return any(q in str(v).lower() for v in row.values())
    return q in str(row).lower()


def page(rows, qs):
    q = (qs.get("q", [""])[0] or "").strip()
    try:
        offset = max(0, int(qs.get("offset", ["0"])[0]))
    except ValueError:
        offset = 0
    try:
        limit = min(1000, max(1, int(qs.get("limit", ["100"])[0])))
    except ValueError:
        limit = 100

    hits = [r for r in rows if match(r, q)]
    return {
        "total": len(rows),
        "matched": len(hits),
        "offset": offset,
        "limit": limit,
        "rows": hits[offset:offset + limit],
    }


class H(BaseHTTPRequestHandler):
    server_version = "LabPanel"
    sys_version = ""                 # don't advertise the Python version
    protocol_version = "HTTP/1.1"

    def version_string(self):
        return self.server_version

    # ---------------------------------------------------------------- helpers
    def _send(self, code, body, ctype="application/json", extra=None):
        b = body.encode() if isinstance(body, str) else body
        extra = extra or {}
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        if "Cache-Control" not in extra:
            self.send_header("Cache-Control", "no-store")
        for k, v in extra.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            self.wfile.write(b)
        except Exception:
            pass

    def _json(self, obj, code=200, extra=None):
        self._send(code, json.dumps(obj), "application/json", extra)

    def _client_ip(self):
        for h in ("CF-Connecting-IP", "X-Forwarded-For"):
            v = self.headers.get(h)
            if v:
                return v.split(",")[0].strip()
        return self.client_address[0]

    def _log_access(self, status):
        ACCESS.appendleft({
            "t": time.strftime("%H:%M:%S"),
            "ip": self._client_ip(),
            "path": self.path[:80],
            "status": status,
        })

    def _token_from_request(self):
        if self.headers.get("X-Lab-Token") == TOKEN:
            return True
        qs = parse_qs(urlparse(self.path).query)
        if qs.get("t", [""])[0] == TOKEN:
            return True
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "labtok" and v == TOKEN:
                return True
        return False

    def _authed(self):
        ok = self._token_from_request()
        if not ok:
            time.sleep(0.25)          # cheap brake on token guessing
            self._log_access(401)
        return ok

    # -------------------------------------------------------------------- GET
    def do_GET(self):
        u = urlparse(self.path)
        p = u.path
        qs = parse_qs(u.query)

        if p == "/healthz":
            return self._json({"ok": True, "service": "lab-panel"})
        if p == "/favicon.ico":
            return self._send(204, b"", "image/x-icon")

        if not self._authed():
            return self._json({"ok": False, "error": "bad or missing token"}, 401)

        cookie = {"Set-Cookie": f"labtok={TOKEN}; Path=/; HttpOnly; SameSite=Strict"}

        if p == "/":
            return self._send(200, DASH, "text/html; charset=utf-8", cookie)

        if p == "/api/rev":
            with LOCK:
                return self._json({"rev": STORE["rev"], "last_seen": STORE["last_seen"]})

        if p == "/api/summary":
            with LOCK:
                return self._json({
                    "counts": {k: len(STORE[k]) for k in LISTS},
                    "last_seen": STORE["last_seen"],
                    "rev": STORE["rev"],
                    "device": STORE["device"],
                })

        if p == "/api/access":
            return self._json({"rows": list(ACCESS)})

        if p.startswith("/photo/"):
            pid = p.rsplit("/", 1)[-1]
            if not pid.isalnum():
                return self._json({"ok": False, "error": "bad id"}, 400)
            fn = os.path.join(PHOTO_DIR, pid + ".jpg")
            if not os.path.isfile(fn):
                return self._json({"ok": False, "error": "not found"}, 404)
            try:
                with open(fn, "rb") as f:
                    raw = f.read()
            except Exception:
                return self._json({"ok": False, "error": "read error"}, 500)
            return self._send(200, raw, "image/jpeg", {
                "Cache-Control": "public, max-age=31536000, immutable",
                "Content-Disposition": 'inline; filename="%s.jpg"' % pid,
            })

        bucket = p.replace("/api/", "", 1)
        if bucket in SCALARS:
            with LOCK:
                return self._json(STORE[bucket])
        if bucket in LISTS:
            with LOCK:
                rows = list(STORE[bucket])
            return self._json(page(rows, qs))

        return self._json({"ok": False, "error": "not found"}, 404)

    def do_HEAD(self):
        """Health checks and curl -I. Same as GET, without the body."""
        self.do_GET()

    # ------------------------------------------------------------------- POST
    def do_POST(self):
        if not self._authed():
            return self._json({"ok": False, "error": "bad or missing token"}, 401)

        name = urlparse(self.path).path.replace("/api/", "", 1)
        if name not in LISTS and name not in SCALARS:
            return self._json({"ok": False, "error": "unknown endpoint"}, 404)

        try:
            n = int(self.headers.get("Content-Length", 0))
        except ValueError:
            return self._json({"ok": False}, 400)
        if n <= 0:
            return self._json({"ok": False, "error": "empty body"}, 400)
        if n > MAX_BODY:
            self.close_connection = True
            return self._json({"ok": False, "error": "body too large"}, 413)

        try:
            payload = json.loads(self.rfile.read(n))
        except Exception as e:
            return self._json({"ok": False, "error": str(e)[:80]}, 400)

        if name in SCALARS:
            if not isinstance(payload, dict):
                return self._json({"ok": False, "error": "expected object"}, 400)
            with LOCK:
                STORE[name] = payload
        else:
            if not isinstance(payload, list):
                return self._json({"ok": False, "error": "expected list"}, 400)
            if name == "photos":
                payload = save_photos(payload)
            with LOCK:
                STORE[name] = payload

        with LOCK:
            STORE["last_seen"] = time.strftime("%Y-%m-%d %H:%M:%S")
            STORE["rev"] += 1
            persist()
            count = len(STORE[name]) if isinstance(STORE[name], list) else 1
            rev = STORE["rev"]

        self._log_access(200)
        print(f"[+] {time.strftime('%H:%M:%S')}  {name:9s} {count:5d} record(s) "
              f"{n / 1024:7.0f} KB   rev={rev}", flush=True)
        return self._json({"ok": True, "stored": count, "rev": rev})

    def log_message(self, *a):
        pass


# ------------------------------------------------------------------ dashboard
DASH = r"""<!doctype html><html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="dark">
<title>Lab Panel</title>
<style>
:root{
  --bg:#0b0e14; --panel:#11151d; --card:#151a24; --line:#232a38; --line2:#2d3646;
  --fg:#e6edf3; --dim:#8b949e; --dimmer:#6e7681;
  --accent:#4493f8; --ok:#3fb950; --warn:#d29922; --hot:#f85149; --purple:#bc8cff;
  --r:12px;
}
*{box-sizing:border-box}
html,body{height:100%}
body{
  margin:0;background:var(--bg);color:var(--fg);
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",system_ui,Roboto,"Helvetica Neue",sans-serif;
  font-size:14px;line-height:1.45;-webkit-font-smoothing:antialiased;
}
::-webkit-scrollbar{width:10px;height:10px}
::-webkit-scrollbar-thumb{background:#2a3242;border-radius:6px}
::-webkit-scrollbar-track{background:transparent}

/* ---------- shell ---------- */
.app{display:flex;min-height:100vh}
.side{
  width:232px;flex:0 0 232px;background:var(--panel);border-right:1px solid var(--line);
  display:flex;flex-direction:column;position:sticky;top:0;height:100vh;
}
.brand{padding:20px 18px 14px;display:flex;align-items:center;gap:10px}
.logo{width:30px;height:30px;border-radius:9px;background:linear-gradient(135deg,#4493f8,#bc8cff);
      display:grid;place-items:center;font-size:15px;font-weight:700;color:#0b0e14}
.brand h1{font-size:15px;margin:0;font-weight:600;letter-spacing:.01em}
.brand small{display:block;color:var(--dimmer);font-size:11px;font-weight:400}
nav{padding:6px 10px;flex:1;overflow:auto}
.nav-h{font-size:10px;letter-spacing:.1em;text-transform:uppercase;color:var(--dimmer);padding:14px 10px 6px}
.nav{
  display:flex;align-items:center;gap:10px;padding:8px 10px;border-radius:9px;
  color:var(--dim);cursor:pointer;font-size:13.5px;user-select:none;border:1px solid transparent;
}
.nav:hover{background:#1a212c;color:var(--fg)}
.nav.on{background:#1b2431;color:var(--fg);border-color:var(--line2)}
.nav .ic{width:18px;text-align:center;opacity:.9}
.nav .cnt{margin-left:auto;font-size:11px;color:var(--dimmer);font-variant-numeric:tabular-nums}
.nav.on .cnt{color:var(--accent)}
.side-foot{padding:12px 16px;border-top:1px solid var(--line);font-size:11px;color:var(--dimmer)}
.live{display:inline-flex;align-items:center;gap:6px}
.dot{width:7px;height:7px;border-radius:50%;background:var(--ok);box-shadow:0 0 0 3px #3fb95022}
.dot.off{background:var(--hot);box-shadow:0 0 0 3px #f8514922}

.main{flex:1;min-width:0;display:flex;flex-direction:column}
.top{
  position:sticky;top:0;z-index:20;background:rgba(11,14,20,.86);backdrop-filter:blur(10px);
  border-bottom:1px solid var(--line);padding:14px 22px;display:flex;align-items:center;gap:14px;flex-wrap:wrap;
}
.top h2{font-size:16px;margin:0;font-weight:600}
.top .sub{color:var(--dimmer);font-size:12px}
.spacer{flex:1}
.search{position:relative}
.search input{
  background:var(--card);border:1px solid var(--line);color:var(--fg);border-radius:9px;
  padding:8px 12px 8px 32px;font-size:13px;width:230px;outline:none;
}
.search input:focus{border-color:var(--accent)}
.search span{position:absolute;left:10px;top:50%;transform:translateY(-50%);color:var(--dimmer);font-size:12px}
.btn{
  background:var(--card);border:1px solid var(--line);color:var(--fg);border-radius:9px;
  padding:8px 12px;font-size:13px;cursor:pointer
}
.btn:hover{border-color:var(--line2);background:#1a212c}
.btn.primary{background:#1f6feb;border-color:#1f6feb;color:#fff}
.btn.primary:hover{background:#2b7cf0}
.view{padding:22px;flex:1}
.view.flush{padding:0}
</style>
<style>
/* ---------- content ---------- */
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--r);padding:14px 16px}
.card .k{font-size:11px;text-transform:uppercase;letter-spacing:.07em;color:var(--dimmer)}
.card .v{font-size:24px;font-weight:650;margin-top:6px;font-variant-numeric:tabular-nums}
.card .m{font-size:11.5px;color:var(--dim);margin-top:2px}

.sec{margin-top:22px}
.sec-h{display:flex;align-items:baseline;gap:10px;margin:0 0 10px}
.sec-h h3{font-size:13px;margin:0;font-weight:600;color:var(--dim);text-transform:uppercase;letter-spacing:.07em}
.sec-h .more{margin-left:auto;font-size:12px;color:var(--accent);cursor:pointer}

.kv{display:grid;grid-template-columns:170px 1fr;gap:0;font-size:13px}
.kv>div{padding:7px 0;border-bottom:1px solid #1b2230}
.kv>div:nth-child(odd){color:var(--dim)}
.kv>div:nth-child(even){word-break:break-word}

table{width:100%;border-collapse:collapse;font-size:13px}
th{
  text-align:left;color:var(--dimmer);font-weight:500;font-size:11px;letter-spacing:.06em;
  text-transform:uppercase;background:var(--bg);position:sticky;top:57px;z-index:5;
  padding:8px 12px;border-bottom:1px solid var(--line);
}
td{padding:9px 12px;border-bottom:1px solid #1b2230;vertical-align:top}
tbody tr:hover td{background:var(--card)}
.mono{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12.5px}
.num{font-variant-numeric:tabular-nums;color:var(--dim);font-size:12px;white-space:nowrap}
.who{color:var(--fg);font-weight:500}
.msg{max-width:820px;word-break:break-word}
.tag{display:inline-block;padding:1px 7px;border-radius:20px;font-size:11px;border:1px solid var(--line2);color:var(--dim)}
.tag.in{color:#7ee787;border-color:#238636}
.tag.out{color:#79c0ff;border-color:#1f6feb}
.tag.miss{color:#ffa198;border-color:#da3633}
.tag.sys{color:#bc8cff;border-color:#6e40c9}
.gps{color:#7ee787}

.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(158px,1fr));gap:12px}
.tile{
  background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden;
  cursor:zoom-in;transition:transform .08s ease,border-color .08s ease;
}
.tile:hover{transform:translateY(-2px);border-color:var(--line2)}
.tile img{width:100%;aspect-ratio:1;object-fit:cover;display:block;background:#000}
.tile .cap{padding:7px 9px;font-size:11px;color:var(--dim);line-height:1.35}
.tile .cap b{color:var(--fg);font-weight:500;display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}

.empty{color:var(--dimmer);font-size:13px;padding:26px 0;text-align:center;line-height:1.6}
.empty b{color:var(--dim)}
.skel{height:13px;border-radius:6px;background:linear-gradient(90deg,#161b26,#1e2533,#161b26);
      background-size:200% 100%;animation:sh 1.1s infinite}
@keyframes sh{0%{background-position:200% 0}100%{background-position:-200% 0}}
.more-row{padding:14px;text-align:center}
.more-row .btn{font-size:12px}

/* lightbox */
.lb{position:fixed;inset:0;background:#000d;backdrop-filter:blur(4px);display:none;z-index:100;
    padding:24px;overflow:auto}
.lb.on{display:grid;place-items:center}
.lb-in{max-width:920px;width:100%;background:var(--panel);border:1px solid var(--line);border-radius:14px;overflow:hidden}
.lb img{width:100%;display:block;background:#000;max-height:66vh;object-fit:contain}
.lb .meta{padding:14px 18px;font-size:12.5px;color:var(--dim);display:grid;gap:4px}
.lb .meta b{color:var(--fg);font-weight:500}
.lb .x{position:absolute;top:18px;right:22px;background:#161b26cc;border:1px solid var(--line);
       color:var(--fg);width:34px;height:34px;border-radius:50%;font-size:16px;cursor:pointer}

/* mobile */
@media (max-width:840px){
  .app{flex-direction:column}
  .side{width:100%;flex:none;height:auto;position:static;border-right:0;border-bottom:1px solid var(--line)}
  .brand{padding:14px 16px 8px}
  nav{display:flex;gap:6px;overflow-x:auto;padding:4px 12px 12px}
  .nav-h,.side-foot{display:none}
  .nav{flex:0 0 auto;white-space:nowrap;padding:7px 12px}
  .nav .cnt{display:none}
  .top{padding:12px 16px}
  .search input{width:130px}
  .view{padding:16px}
  th{top:0}
}
</style></head>
<body>
<div class="app">
  <aside class="side">
    <div class="brand">
      <div class="logo">L</div>
      <div>
        <h1>Lab Panel</h1>
        <small id="devname">no device yet</small>
      </div>
    </div>
    <nav id="nav"></nav>
    <div class="side-foot">
      <div class="live"><span class="dot off" id="dot"></span><span id="liveTxt">waiting for sync</span></div>
    </div>
  </aside>

  <main class="main">
    <div class="top">
      <div>
        <h2 id="title">Overview</h2>
        <div class="sub" id="subtitle">—</div>
      </div>
      <div class="spacer"></div>
      <div class="search" id="searchWrap" style="display:none">
        <span>⌕</span><input id="q" placeholder="search…" autocomplete="off">
      </div>
      <button class="btn" id="refresh">Refresh</button>
      <button class="btn" id="tokBtn" title="change token">🔑</button>
    </div>
    <div class="view" id="view"></div>
  </main>
</div>
<div class="lb" id="lb">
  <button class="x" id="lbx">✕</button>
  <div class="lb-in" id="lbin"></div>
</div>

<script>
/* ------------------------------------------------------------------ state */
const SHEETS = [
  {id:'overview', label:'Overview', icon:'◱'},
  {id:'photos',   label:'Photos',   icon:'▤'},
  {id:'sms',      label:'SMS',      icon:'✉'},
  {id:'contacts', label:'Contacts', icon:'☎'},
  {id:'calllog',  label:'Calls',    icon:'↯'},
  {id:'apps',     label:'Apps',     icon:'▦'},
  {id:'device',   label:'Device',   icon:'⚙'},
  {id:'access',   label:'Access',   icon:'⛨'},
];
const S = { tok:'', rev:-1, sheet:'overview', q:'', counts:{}, lastSeen:null,
            cache:{}, timer:null, busy:false };

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s==null?'':s).replace(/[&<>"']/g,
  m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
const fmtT = (v) => { const n = parseInt(v,10); return (!n||isNaN(n)) ? '—' : new Date(n).toLocaleString(); };
const dur = (v) => { let s = parseInt(v,10)||0; return s<60 ? s+'s' : Math.floor(s/60)+'m '+(s%60)+'s'; };
const gb = (b) => { b = parseInt(b,10)||0; return b>1048576 ? (b/1048576).toFixed(1)+' MB' : Math.max(1,Math.round(b/1024))+' KB'; };
const CALLTYPE = {1:['incoming','in'],2:['outgoing','out'],3:['missed','miss'],4:['voicemail','out'],
                  5:['rejected','miss'],6:['blocked','miss'],7:['blocked','miss']};

/* ------------------------------------------------------------------- http */
async function api(path){
  const r = await fetch(path, {headers:{'X-Lab-Token': S.tok}, cache:'no-store'});
  if(r.status === 401){ askToken(); throw new Error('401'); }
  if(!r.ok) throw new Error('HTTP '+r.status);
  return r.json();
}

async function boot(){
  S.tok = localStorage.getItem('labtok') || '';
  if(!S.tok) return askToken();
  try{
    const s = await api('/api/summary');
    S.counts = s.counts; S.lastSeen = s.last_seen; S.rev = s.rev;
    renderNav();
    renderDeviceName(s.device || {});
    await openSheet(S.sheet);
    setLive(true);
  }catch(e){ setLive(false); }
  if(S.timer) clearInterval(S.timer);
  S.timer = setInterval(poll, 4000);
}

function askToken(){
  const t = prompt('Panel token (printed by panel.py):', S.tok || '');
  if(t === null) return;
  localStorage.setItem('labtok', t.trim());
  S.tok = t.trim();
  boot();
}
$('tokBtn').onclick = askToken;

function setLive(on){
  $('dot').className = 'dot' + (on ? '' : ' off');
  $('liveTxt').textContent = on
    ? (S.lastSeen ? 'last sync ' + S.lastSeen : 'connected, no data yet')
    : 'panel unreachable';
}

async function poll(){
  if(document.hidden || S.busy) return;
  try{
    const r = await api('/api/rev');
    setLive(true);
    if(r.rev !== S.rev){
      S.rev = r.rev; S.lastSeen = r.last_seen;
      const s = await api('/api/summary');
      S.counts = s.counts; renderDeviceName(s.device || {});
      renderNav();
      S.cache = {};                        // data changed, drop caches
      await openSheet(S.sheet, true);      // silent reload of active sheet
    }
  }catch(e){ setLive(false); }
}

/* -------------------------------------------------------------------- nav */
function renderNav(){
  $('nav').innerHTML = '<div class="nav-h">Sheets</div>' + SHEETS.map(s => {
    const c = S.counts[s.id];
    return '<div class="nav'+(S.sheet===s.id?' on':'')+'" data-s="'+s.id+'">'+
           '<span class="ic">'+s.icon+'</span><span>'+s.label+'</span>'+
           (c!=null?'<span class="cnt">'+c+'</span>':'')+'</div>';
  }).join('');
  [...$('nav').querySelectorAll('.nav')].forEach(n =>
    n.onclick = () => openSheet(n.dataset.s));
}

function renderDeviceName(dev){
  const bits = [dev.manufacturer, dev.model].filter(Boolean).join(' ');
  $('devname').textContent = bits || 'no device yet';
}

/* ------------------------------------------------------------------ sheets */
async function openSheet(id, silent){
  S.sheet = id;
  S.q = '';
  $('q').value = '';
  renderNav();
  const meta = SHEETS.find(s => s.id === id) || SHEETS[0];
  $('title').textContent = meta.label;
  $('searchWrap').style.display = ['sms','contacts','calllog','apps'].includes(id) ? '' : 'none';

  const v = $('view');
  v.className = 'view' + (id === 'access' ? '' : '');
  if(!silent){
    v.innerHTML = '<div class="cards">' +
      Array(4).fill('<div class="card"><div class="skel" style="width:60%"></div>' +
      '<div class="skel" style="height:24px;margin-top:10px;width:40%"></div></div>').join('') + '</div>';
  }
  try{
    await drawSheet(id, 0);
  }catch(e){
    v.innerHTML = '<div class="empty">Could not load <b>'+esc(id)+'</b><br>'+
      esc(e.message)+'<br><br>Is the panel still running? Wrong token?</div>';
    if(String(e.message) !== '401') setLive(false);
  }
}

async function drawSheet(id, offset){
  const v = $('view');
  if(id === 'overview') return drawOverview(v);
  if(id === 'device')   return drawDevice(v);
  if(id === 'access')   return drawAccess(v);
  if(id === 'photos')   return drawPhotos(v, offset);
  return drawTable(v, id, offset);
}

/* ---------------------------------------------------------------- overview */
async function drawOverview(v){
  const s = await api('/api/summary');
  const d = s.device || {};
  const photos = await api('/api/photos?limit=6');
  const sms = await api('/api/sms?limit=4');

  $('subtitle').textContent = s.last_seen ? 'last sync ' + s.last_seen : 'no sync yet';

  const cards = [
    ['Contacts', s.counts.contacts, 'address book'],
    ['SMS', s.counts.sms, 'inbox'],
    ['Calls', s.counts.calllog, 'call log'],
    ['Photos', s.counts.photos, 'thumbnails'],
    ['Apps', s.counts.apps, 'installed'],
  ].map(([k,n,m]) =>
    '<div class="card"><div class="k">'+k+'</div><div class="v">'+(n||0)+'</div>'+
    '<div class="m">'+m+'</div></div>').join('');

  const dev = [['Model',[d.manufacturer,d.model].filter(Boolean).join(' ')],
               ['Android', d.android], ['Battery', d.battery],
               ['Network', d.network], ['Carrier', d.carrier]]
    .filter(([,x]) => x).map(([k,x]) =>
      '<div>'+k+'</div><div>'+esc(x)+'</div>').join('');

  v.innerHTML =
    '<div class="cards">'+cards+'</div>' +

    (dev ? '<div class="sec"><div class="sec-h"><h3>Device</h3>'+
      '<span class="more" data-goto="device">all details →</span></div>'+
      '<div class="card"><div class="kv">'+dev+'</div></div></div>' : '') +

    (photos.rows.length ?
      '<div class="sec"><div class="sec-h"><h3>Recent photos</h3>'+
      '<span class="more" data-goto="photos">all '+s.counts.photos+' →</span></div>'+
      '<div class="grid">'+photos.rows.map(tile).join('')+'</div></div>' : '') +

    (sms.rows.length ?
      '<div class="sec"><div class="sec-h"><h3>Latest messages</h3>'+
      '<span class="more" data-goto="sms">inbox →</span></div>'+
      '<div class="card" style="padding:0;overflow:hidden">'+
      '<table><tbody>'+sms.rows.map(m =>
        '<tr><td class="mono who" style="width:150px">'+esc(m.address)+'</td>'+
        '<td class="msg">'+esc(m.body)+'</td>'+
        '<td class="num" style="width:160px;text-align:right">'+fmtT(m.date)+'</td></tr>').join('')+
      '</tbody></table></div></div>' : '');

  v.querySelectorAll('[data-goto]').forEach(a => a.onclick = () => openSheet(a.dataset.goto));
  bindTiles(v);
}

/* ------------------------------------------------------------------ photos */
function tile(p){
  const gps = (p.lat || p.lon) ? '<span class="gps">◉ '+Number(p.lat).toFixed(4)+', '+Number(p.lon).toFixed(4)+'</span>' : '';
  return '<figure class="tile" data-pid="'+esc(p.id)+'" style="margin:0">'+
    '<img src="/photo/'+esc(p.id)+'" loading="lazy" alt="">'+
    '<figcaption class="cap"><b>'+esc(p.name || p.id)+'</b>'+
    (gps ? gps+'<br>' : '')+fmtT(p.taken || p.added)+'</figcaption></figure>';
}

async function drawPhotos(v, offset){
  const limit = 60;
  const r = await api('/api/photos?limit='+limit+'&offset='+offset);
  $('subtitle').textContent = r.total + ' photo' + (r.total===1?'':'s') + ' · newest first';
  if(r.total === 0){
    v.innerHTML = '<div class="empty">No photos yet.<br><b>Check the Photos permission on the phone</b> —'+
      ' on Android 13+ the app needs it granted, and the phone must have images in MediaStore.</div>';
    return;
  }
  const html = '<div class="grid">' + r.rows.map(tile).join('') + '</div>' +
    (r.total > offset + limit ? '<div class="more-row"><button class="btn" id="more">Load more (' +
      (r.total - offset - limit) + ' left)</button></div>' : '');
  if(offset === 0) v.innerHTML = html; else v.insertAdjacentHTML('beforeend', html);
  const more = $('more');
  if(more) more.onclick = () => { more.remove(); drawPhotos(v, offset + limit); };
  bindTiles(v);
}

async function bindTiles(scope){
  const ps = {};
  try{ (await api('/api/photos?limit=1000')).rows.forEach(p => ps[p.id] = p); }catch(e){}
  scope.querySelectorAll('.tile').forEach(t => {
    t.onclick = () => {
      const p = ps[t.dataset.pid] || {};
      $('lbin').innerHTML =
        '<img src="/photo/'+esc(t.dataset.pid)+'" alt="">'+
        '<div class="meta">'+
        '<div><b>'+esc(p.name || t.dataset.pid)+'</b></div>'+
        '<div>'+esc(p.path || '')+' · '+gb(p.bytes)+' · '+(p.w||'?')+'×'+(p.h||'?')+'</div>'+
        '<div>taken: '+fmtT(p.taken||p.added)+'</div>'+
        ((p.lat||p.lon) ? '<div class="gps">GPS in EXIF: '+Number(p.lat).toFixed(5)+', '+
          Number(p.lon).toFixed(5)+' — no location permission was ever requested</div>'
          : '<div>no GPS tag in this image</div>')+
        '</div>';
      $('lb').classList.add('on');
    };
  });
}
$('lbx').onclick = () => $('lb').classList.remove('on');
$('lb').onclick = (e) => { if(e.target.id === 'lb') $('lb').classList.remove('on'); };
document.addEventListener('keydown', e => { if(e.key === 'Escape') $('lb').classList.remove('on'); });

/* ------------------------------------------------------------------ tables */
async function drawTable(v, id, offset){
  const limit = 100;
  const q = S.q ? '&q=' + encodeURIComponent(S.q) : '';
  const r = await api('/api/' + id + '?limit=' + limit + '&offset=' + offset + q);
  $('subtitle').textContent = r.matched + ' of ' + r.total +
    (S.q ? ' matching “' + S.q + '”' : '');

  if(r.total === 0){
    const hint = {sms:'No messages. On the phone, the SMS permission must be granted '+
                     '(READ_SMS) and the inbox must not be empty.',
                  contacts:'No contacts. READ_CONTACTS must be granted.',
                  calllog:'No calls. READ_CALL_LOG must be granted.',
                  apps:'No apps. QUERY_ALL_PACKAGES must be in the manifest.'}[id] || '';
    v.innerHTML = '<div class="empty">Nothing here yet.<br><b>'+esc(hint)+'</b></div>';
    return;
  }

  let head, row;
  if(id === 'sms'){
    head = '<tr><th style="width:150px">From</th><th>Message</th><th style="width:170px">Time</th></tr>';
    row = m => '<tr><td class="mono who">'+esc(m.address)+'</td><td class="msg">'+esc(m.body)+
               '</td><td class="num">'+fmtT(m.date)+'</td></tr>';
  } else if(id === 'contacts'){
    head = '<tr><th>Name</th><th>Phone</th></tr>';
    row = c => '<tr><td class="who">'+esc(c.name)+'</td><td class="mono">'+esc(c.phone)+'</td></tr>';
  } else if(id === 'calllog'){
    head = '<tr><th style="width:150px">Number</th><th>Name</th><th>Type</th>'+
           '<th style="width:90px">Duration</th><th style="width:170px">Time</th></tr>';
    row = c => { const [t,cls] = CALLTYPE[c.type] || [c.type,''];
      return '<tr><td class="mono who">'+esc(c.number)+'</td><td>'+esc(c.name)+
             '</td><td><span class="tag '+cls+'">'+esc(t)+'</span></td>'+
             '<td class="num">'+dur(c.duration)+'</td><td class="num">'+fmtT(c.date)+'</td></tr>'; };
  } else {
    head = '<tr><th>App</th><th>Package</th><th style="width:120px">Version</th><th style="width:90px">Kind</th></tr>';
    row = a => '<tr><td class="who">'+esc(a.label)+'</td><td class="mono">'+esc(a.pkg)+
               '</td><td class="num">'+esc(a.version)+'</td><td>'+
               '<span class="tag '+(a.system?'sys':'')+'">'+(a.system?'system':'user')+'</span></td></tr>';
  }

  const html = '<table><thead>'+head+'</thead><tbody>' + r.rows.map(row).join('') + '</tbody></table>' +
    (r.matched > offset + limit ? '<div class="more-row"><button class="btn" id="more">'+
      'Load more (' + (r.matched - offset - limit) + ' left)</button></div>' : '');

  if(offset === 0) v.innerHTML = html; else v.insertAdjacentHTML('beforeend', html);
  const more = $('more');
  if(more) more.onclick = () => { more.remove(); drawTable(v, id, offset + limit); };
}

/* ------------------------------------------------------------------ device */
async function drawDevice(v){
  const d = await api('/api/device');
  const keys = Object.keys(d);
  $('subtitle').textContent = keys.length ? keys.length + ' fields' : 'no device info yet';
  if(!keys.length){
    v.innerHTML = '<div class="empty">No device info yet — press <b>Sync now</b> in the app.</div>';
    return;
  }
  const pretty = {android_id:'android id', uptime_min:'uptime (min)', storage_gb:'storage (GB)',
                  ram_free_gb:'free RAM (GB)', sdk:'API level', patch:'security patch'};
  v.innerHTML = '<div class="card"><div class="kv">' + keys.map(k =>
    '<div>'+esc(pretty[k] || k)+'</div><div>'+esc(d[k])+'</div>').join('') + '</div></div>';
}

/* ------------------------------------------------------------------ access */
async function drawAccess(v){
  const r = await api('/api/access');
  $('subtitle').textContent = 'last ' + r.rows.length + ' requests to this panel';
  if(!r.rows.length){ v.innerHTML = '<div class="empty">No requests recorded yet.</div>'; return; }
  v.innerHTML = '<div class="card" style="padding:0;overflow:hidden"><table>' +
    '<thead><tr><th style="width:90px">Time</th><th style="width:150px">From</th>'+
    '<th>Path</th><th style="width:80px">Status</th></tr></thead><tbody>' +
    r.rows.map(x => '<tr><td class="num">'+esc(x.t)+'</td><td class="mono">'+esc(x.ip)+
      '</td><td class="mono">'+esc(x.path)+'</td><td><span class="tag '+
      (x.status===200?'in':(x.status===401?'miss':''))+'">'+x.status+'</span></td></tr>').join('') +
    '</tbody></table></div>' +
    '<div class="sec" style="color:var(--dimmer);font-size:12px">Any 401 here that is not you '+
    'means somebody else found the URL — rotate the token (restart the panel with a new --token).</div>';
}

/* -------------------------------------------------------------------- misc */
let qTimer = null;
$('q').oninput = (e) => {
  clearTimeout(qTimer);
  qTimer = setTimeout(() => {
    S.q = e.target.value.trim();
    drawSheet(S.sheet, 0).catch(() => {});
  }, 250);
};
$('refresh').onclick = () => { S.cache = {}; openSheet(S.sheet); };

boot();
</script>
</body></html>"""


# ----------------------------------------------------------------------- main
def main():
    global TOKEN, DASH
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1",
                    help="bind address (127.0.0.1 locally; 0.0.0.0 only behind a tunnel)")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--token", default=None, help="shared secret the phone must send")
    a = ap.parse_args()

    TOKEN = a.token or secrets.token_urlsafe(12)
    os.makedirs(PHOTO_DIR, exist_ok=True)

    print("┌─ LAB PANEL ─────────────────────────────────────────────")
    print(f"│  local      http://{a.host}:{a.port}")
    print(f"│  token      {TOKEN}")
    print("│  the phone needs both the public URL and this token")
    if a.host == "0.0.0.0":
        print("│  WARNING    bound to all interfaces: anything that can route")
        print("│             here can reach the API. Token is the only gate.")
    print("└─────────────────────────────────────────────────────────")
    print("Ctrl-C to stop", flush=True)

    ThreadingHTTPServer(("" if a.host == "0.0.0.0" else a.host, a.port), H).serve_forever()


if __name__ == "__main__":
    main()
