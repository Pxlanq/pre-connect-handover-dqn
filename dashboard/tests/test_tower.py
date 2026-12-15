"""LED manager vs a fake single-ESP32 tower controller (same HTTP contract as tower_leds.ino)."""
import json, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE)); sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from leds import LedManager

st = {"leds": ["off", "off", "off"], "requests": 0}
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        u = urlparse(self.path); st["requests"] += 1
        if u.path == "/leds":
            parts = parse_qs(u.query)["s"][0].split(",")
            assert len(parts) == 3 and all(p in ("on", "blink", "off") for p in parts)
            st["leds"] = parts
        body = json.dumps({"id": "tower", "leds": st["leds"], "rssi": -48}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

srv = HTTPServer(("127.0.0.1", 0), H); host = f"127.0.0.1:{srv.server_address[1]}"
threading.Thread(target=srv.serve_forever, daemon=True).start()

m = LedManager([{"name": f"BS{i+1}", "host": host} for i in range(3)])   # same address three times
m.start(); time.sleep(1.5)
rows = m.snapshot()["stations"]
assert all(r["online"] for r in rows), rows
assert st["leds"] == ["off", "off", "off"]
m.set_output_enabled(True); m.set_auto(["on", "blink", "off"]); time.sleep(1.5)
assert st["leds"] == ["on", "blink", "off"], st
assert [r["reported"] for r in m.snapshot()["stations"]] == ["on", "blink", "off"]
m.set_auto(["off", "on", "blink"]); time.sleep(1.5); assert st["leds"] == ["off", "on", "blink"]
# one request per heartbeat, not three
n0 = st["requests"]; time.sleep(3.2); per_s = (st["requests"] - n0) / 3.2
assert per_s < 2.0, f"too many requests per second: {per_s}"
srv.shutdown(); time.sleep(2.0)
assert not any(r["online"] for r in m.snapshot()["stations"])
m.close(); print("tower LED controller ok")
