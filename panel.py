#!/usr/bin/env python3
"""
LAB PANEL — run on your host machine.  Only binds to localhost by default.

  python3 panel.py

Then open:  http://127.0.0.1:8000

The device POSTs to:
  /api/contacts   [{"name":..,"phone":..}]
  /api/sms        [{"address":..,"body":..,"date":..}]

Data is kept in memory + written to lab_data.json so you can inspect it.
"""
import json, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STORE = {"contacts": [], "sms": [], "last_seen": None}
HOST, PORT = "127.0.0.1", 8000        # bind 0.0.0.0 only if you understand the risk

DASH = """<!doctype html><html><head><meta charset="utf-8">
<title>LAB PANEL (your own device)</title>
<style>
 body{font-family:system-ui,sans-serif;margin:0;background:#0e1116;color:#e6edf3}
 header{background:#161b22;padding:14px 20px;border-bottom:1px solid #30363d}
 h1{font-size:17px;margin:0} h2{font-size:14px;margin:22px 20px 6px;color:#8b949e}
 .ts{font-size:12px;color:#8b949e;margin-left:10px}
 table{border-collapse:collapse;width:calc(100% - 40px);margin:0 20px;font-size:13px}
 td,th{border-bottom:1px solid #21262d;padding:6px 8px;text-align:left;vertical-align:top}
 th{color:#8b949e;font-weight:500;position:sticky;top:0;background:#0e1116}
 tr:hover td{background:#161b22}
 .n{color:#7ee787} .body{max-width:640px;word-break:break-word}
 .warn{background:#3d1d1d;color:#ffb3b3;padding:8px 20px;font-size:12px;border-bottom:1px solid #6b2b2b}
</style></head><body>
<header><h1>LAB PANEL — data from my own test device</h1>
 <div class="ts" id="ts">no sync yet</div></header>
<div class="warn">This tool is for a device you own. Using it on anyone else's phone is a
criminal offence under IT Act 2000 s.66 and equivalent laws everywhere.</div>
<div id="root"></div>
<script>
async function load(){
  const r = await fetch('/api/data'); const d = await r.json();
  document.getElementById('ts').textContent = d.last_seen
      ? 'last sync: ' + d.last_seen : 'no sync yet';
  let h = '<h2>Contacts (' + d.contacts.length + ')</h2><table><tr><th>Name</th><th>Phone</th></tr>';
  d.contacts.forEach(c => h += '<tr><td class="n">'+esc(c.name)+'</td><td>'+esc(c.phone)+'</td></tr>');
  h += '</table><h2>SMS inbox (' + d.sms.length + ')</h2><table><tr><th>From</th><th>Time</th><th>Message</th></tr>';
  d.sms.forEach(s => h += '<tr><td>'+esc(s.address)+'</td><td>'+fmt(s.date)+
       '</td><td class="body">'+esc(s.body)+'</td></tr>');
  document.getElementById('root').innerHTML = h + '</table>';
}
function esc(s){return (s||'').replace(/[&<>"]/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[m]))}
function fmt(d){try{return new Date(parseInt(d)).toLocaleString()}catch(e){return d}}
load(); setInterval(load, 5000);
</script></body></html>"""


class H(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json"):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path.startswith("/api/data"):
            return self._send(200, json.dumps(STORE))
        return self._send(200, DASH, "text/html; charset=utf-8")

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(n)
        try:
            payload = json.loads(raw or b"[]")
        except Exception:
            return self._send(400, '{"ok":false}')

        key = "contacts" if self.path == "/api/contacts" else \
              "sms" if self.path == "/api/sms" else None
        if key is None:
            return self._send(404, '{"ok":false}')

        STORE[key] = payload if isinstance(payload, list) else []
        STORE["last_seen"] = time.strftime("%H:%M:%S")
        json.dump(STORE, open("lab_data.json", "w"), indent=1)
        print(f"[+] {key}: {len(STORE[key])} records")
        return self._send(200, '{"ok":true}')

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    print(f"LAB PANEL on http://{HOST}:{PORT}  (Ctrl-C to stop)")
    ThreadingHTTPServer((HOST, PORT), H).serve_forever()
