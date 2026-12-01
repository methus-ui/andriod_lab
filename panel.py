#!/usr/bin/env python3
"""
LAB PANEL — the receiver. Run it on a machine you own; only your own phone talks to it.

  python3 panel.py                      # localhost only, random token printed
  python3 panel.py --token mysecret     # fixed token (use with a tunnel)

Endpoints (all need the token, header "X-Lab-Token" or ?token=):
  POST /api/contacts  [{"name","phone"}]
  POST /api/sms       [{"address","body","date"}]
  POST /api/calllog   [{"number","type","duration","date","name"}]
  POST /api/photos    [{"name","bytes","taken","w","h","lat","lon","path","thumb"}]
  POST /api/device    {"model","android","id",...}
  POST /api/apps      [{"pkg","label","version","system"}]
  GET  /api/data      everything currently held

Photos arrive as small base64 thumbnails; the same bytes are written to
lab_photos/ so you can inspect them outside the browser.

SECURITY: this panel has no rate limiting and stores plaintext. It is meant for
loopback, or for a tunnel only you know. Do not expose it on a shared network.
"""
import argparse, base64, json, os, secrets, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

MAX_BODY = 16 * 1024 * 1024          # 16 MB — refuse anything bigger
PHOTO_DIR = "lab_photos"
BUCKETS = ("contacts", "sms", "calllog", "photos", "apps")   # lists
SCALARS = ("device",)                                        # single object

STORE = {k: [] for k in BUCKETS}
STORE.update({k: {} for k in SCALARS})
STORE["last_seen"] = None
STORE["counts"] = {}

TOKEN = ""
DASH = ""  # filled in main(), needs the token baked out of it (never in HTML)


class H(BaseHTTPRequestHandler):
    server_version = "LabPanel"

    # ---------- plumbing ----------
    def _send(self, code, body, ctype="application/json"):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def _authed(self):
        if self.headers.get("X-Lab-Token") == TOKEN:
            return True
        q = parse_qs(urlparse(self.path).query)
        return q.get("token", [""])[0] == TOKEN

    def _path(self):
        return urlparse(self.path).path

    # ---------- GET ----------
    def do_GET(self):
        p = self._path()
        if p == "/healthz":                       # no token: lets a tunnel probe it
            return self._send(200, '{"ok":true}')
        if not self._authed():
            return self._send(401, '{"ok":false,"error":"bad or missing token"}')
        if p == "/api/data":
            return self._send(200, json.dumps(STORE))
        if p == "/":
            return self._send(200, DASH, "text/html; charset=utf-8")
        return self._send(404, '{"ok":false,"error":"not found"}')

    # ---------- POST ----------
    def do_POST(self):
        if not self._authed():
            return self._send(401, '{"ok":false,"error":"bad or missing token"}')

        name = self._path().replace("/api/", "", 1)
        if name not in BUCKETS and name not in SCALARS:
            return self._send(404, '{"ok":false,"error":"unknown endpoint"}')

        try:
            n = int(self.headers.get("Content-Length", 0))
        except ValueError:
            return self._send(400, '{"ok":false}')
        if n <= 0:
            return self._send(400, '{"ok":false,"error":"empty body"}')
        if n > MAX_BODY:
            # refuse without draining: draining is what turns this into a DoS
            self.close_connection = True
            return self._send(413, '{"ok":false,"error":"body too large"}')

        try:
            payload = json.loads(self.rfile.read(n))
        except Exception as e:
            return self._send(400, json.dumps({"ok": False, "error": str(e)[:80]}))

        STORE[name] = payload if isinstance(payload, type(STORE[name])) else STORE[name]
        STORE["last_seen"] = time.strftime("%Y-%m-%d %H:%M:%S")
        STORE["counts"][name] = len(STORE[name]) if isinstance(STORE[name], list) else 1

        if name == "photos":
            self._save_photos(STORE["photos"])

        try:
            with open("lab_data.json", "w") as f:
                json.dump(STORE, f, indent=1)
        except Exception:
            pass

        size = len(STORE[name]) if isinstance(STORE[name], list) else 1
        print(f"[+] {time.strftime('%H:%M:%S')}  {name:9s} {size:5d} record(s)  {n/1024:.0f} KB",
              flush=True)
        return self._send(200, '{"ok":true}')

    def _save_photos(self, items):
        os.makedirs(PHOTO_DIR, exist_ok=True)
        for p in items:
            t = p.get("thumb") or ""
            if not t:
                continue
            safe = (p.get("name") or "img").replace("/", "_")[:80]
            if not safe.lower().endswith((".jpg", ".jpeg")):
                safe += ".jpg"
            dst = os.path.join(PHOTO_DIR, f"{p.get('taken') or 0}_{safe}")
            if os.path.exists(dst):
                continue
            try:
                with open(dst, "wb") as f:
                    f.write(base64.b64decode(t))
            except Exception:
                pass

    def log_message(self, *a):
        pass


DASH_TMPL = r"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>LAB PANEL — my own device</title>
<style>
 :root{--bg:#0e1116;--card:#161b22;--line:#30363d;--fg:#e6edf3;--dim:#8b949e;--ok:#7ee787;--hot:#ff7b72}
 *{box-sizing:border-box}
 body{font-family:system-ui,-apple-system,sans-serif;margin:0;background:var(--bg);color:var(--fg)}
 header{background:var(--card);padding:14px 20px;border-bottom:1px solid var(--line);
        display:flex;align-items:baseline;gap:12px;flex-wrap:wrap;position:sticky;top:0;z-index:5}
 h1{font-size:16px;margin:0;font-weight:600}
 .ts{font-size:12px;color:var(--dim)}
 .warn{background:#3d1d1d;color:#ffb3b3;padding:8px 20px;font-size:12px;border-bottom:1px solid #6b2b2b}
 h2{font-size:13px;margin:24px 20px 8px;color:var(--dim);text-transform:uppercase;letter-spacing:.06em}
 table{border-collapse:collapse;width:calc(100% - 40px);margin:0 20px;font-size:13px}
 td,th{border-bottom:1px solid #21262d;padding:6px 8px;text-align:left;vertical-align:top}
 th{color:var(--dim);font-weight:500}
 tr:hover td{background:var(--card)}
 .n{color:var(--ok)} .body{max-width:640px;word-break:break-word}
 .empty{color:var(--dim);font-size:13px;margin:0 20px;font-style:italic}
 .grid{display:flex;flex-wrap:wrap;gap:12px;margin:0 20px}
 figure{margin:0;width:170px}
 figure img{width:170px;height:170px;object-fit:cover;border-radius:8px;background:#000}
 figcaption{font-size:11px;color:var(--dim);margin-top:4px;line-height:1.35;word-break:break-word}
 .kv{display:grid;grid-template-columns:220px 1fr;gap:4px 12px;margin:0 20px;font-size:13px}
 .kv div:nth-child(odd){color:var(--dim)}
 .pill{background:#1f6feb33;color:#79c0ff;border-radius:20px;padding:1px 8px;font-size:11px}
 button{background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:6px;
        padding:6px 12px;font-size:12px;cursor:pointer}
 button:hover{border-color:var(--dim)}
 .meter{height:4px;background:var(--line);border-radius:2px;overflow:hidden;width:120px;margin-left:auto}
 .meter i{display:block;height:100%;background:var(--ok)}
</style></head><body>
<header>
  <h1>LAB PANEL</h1>
  <span class="pill">my own device only</span>
  <span class="ts" id="ts">no sync yet</span>
  <button onclick="ask()">change token</button>
</header>
<div class="warn">This panel receives SMS, contacts, call log and photo thumbnails from a
phone you own. Pointing it at anyone else's device is a criminal offence —
IT Act 2000 s.66 / s.66C / s.66D and equivalents everywhere.</div>
<div id="root"><p class="empty">loading…</p></div>
<script>
let TOK = localStorage.getItem('labtok') || '';
function ask(){ TOK = prompt('Panel token:', TOK) || ''; localStorage.setItem('labtok', TOK); load(); }
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]))}
function fmt(d){ const n=parseInt(d,10); return (!n||isNaN(n)) ? '—' : new Date(n).toLocaleString(); }
function dur(s){ s=parseInt(s,10)||0; return s<60 ? s+'s' : Math.floor(s/60)+'m '+(s%60)+'s'; }
const CALLTYPE = {1:'incoming',2:'outgoing',3:'missed',4:'voicemail',5:'rejected',6:'blocked'};

async function load(){
  let d;
  try{
    const r = await fetch('/api/data', {headers:{'X-Lab-Token':TOK}});
    if(r.status === 401){ ask(); return; }
    d = await r.json();
  }catch(e){ document.getElementById('root').innerHTML =
      '<p class="empty">panel unreachable</p>'; return; }

  document.getElementById('ts').textContent =
      d.last_seen ? 'last sync: ' + d.last_seen : 'no sync yet';

  let h = '';

  /* device */
  const dev = d.device || {};
  const dk = Object.keys(dev);
  if(dk.length){
    h += '<h2>Device</h2><div class="kv">';
    dk.forEach(k => h += '<div>'+esc(k)+'</div><div>'+esc(dev[k])+'</div>');
    h += '</div>';
  }

  /* photos */
  h += '<h2>Photos ('+((d.photos||[]).length)+')</h2>';
  if((d.photos||[]).length === 0){
    h += '<p class="empty">none yet — check the media permission on the phone</p>';
  } else {
    h += '<div class="grid">';
    d.photos.forEach(p => {
      const gps = (p.lat || p.lon)
        ? p.lat.toFixed(4)+', '+p.lon.toFixed(4)
        : 'no GPS in EXIF';
      const thumb = p.thumb
        ? '<img src="data:image/jpeg;base64,'+p.thumb+'" loading="lazy">'
        : '<img alt="no thumb">';
      h += '<figure>'+thumb+'<figcaption>'+esc(p.name)+'<br>'+
           '<span class="n">'+gps+'</span><br>'+fmt(p.taken)+'<br>'+
           esc(p.path)+'</figcaption></figure>';
    });
    h += '</div>';
  }

  /* contacts */
  h += '<h2>Contacts ('+((d.contacts||[]).length)+')</h2>';
  if((d.contacts||[]).length === 0) h += '<p class="empty">none</p>';
  else {
    h += '<table><tr><th>Name</th><th>Phone</th></tr>';
    d.contacts.forEach(c => h += '<tr><td class="n">'+esc(c.name)+'</td><td>'+esc(c.phone)+'</td></tr>');
    h += '</table>';
  }

  /* sms */
  h += '<h2>SMS inbox ('+((d.sms||[]).length)+')</h2>';
  if((d.sms||[]).length === 0) h += '<p class="empty">none</p>';
  else {
    h += '<table><tr><th>From</th><th>Time</th><th>Message</th></tr>';
    d.sms.forEach(s => h += '<tr><td>'+esc(s.address)+'</td><td>'+fmt(s.date)+
         '</td><td class="body">'+esc(s.body)+'</td></tr>');
    h += '</table>';
  }

  /* call log */
  h += '<h2>Call log ('+((d.calllog||[]).length)+')</h2>';
  if((d.calllog||[]).length === 0) h += '<p class="empty">none</p>';
  else {
    h += '<table><tr><th>Number</th><th>Name</th><th>Type</th><th>Duration</th><th>Time</th></tr>';
    d.calllog.forEach(c => h += '<tr><td>'+esc(c.number)+'</td><td>'+esc(c.name)+
         '</td><td>'+esc(CALLTYPE[c.type]||c.type)+'</td><td>'+dur(c.duration)+
         '</td><td>'+fmt(c.date)+'</td></tr>');
    h += '</table>';
  }

  /* apps */
  h += '<h2>Installed apps ('+((d.apps||[]).length)+')</h2>';
  if((d.apps||[]).length === 0) h += '<p class="empty">none</p>';
  else {
    h += '<table><tr><th>App</th><th>Package</th><th>Version</th><th>Kind</th></tr>';
    d.apps.forEach(a => h += '<tr><td>'+esc(a.label)+'</td><td>'+esc(a.pkg)+'</td><td>'+
         esc(a.version)+'</td><td>'+(a.system?'system':'user')+'</td></tr>');
    h += '</table>';
  }

  document.getElementById('root').innerHTML = h;
}
if(!TOK) ask(); else load();
setInterval(load, 5000);
</script></body></html>"""


def main():
    global TOKEN, DASH
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1",
                    help="bind address (127.0.0.1 for LAN-only labs, 0.0.0.0 behind a tunnel)")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--token", default=None, help="shared secret the phone must send")
    a = ap.parse_args()

    TOKEN = a.token or secrets.token_urlsafe(12)
    DASH = DASH_TMPL

    print(f"LAB PANEL      http://{a.host}:{a.port}")
    print(f"TOKEN          {TOKEN}")
    print("               (the phone needs both this token and the URL)")
    if a.host == "0.0.0.0":
        print("WARNING        bound to all interfaces — anything that can route here can")
        print("               reach the API. The token is the only thing stopping it.")
    print("Ctrl-C to stop")

    ThreadingHTTPServer((a.host, a.port), H).serve_forever()


if __name__ == "__main__":
    main()
