"""Mixed setup: BS1+BS2 on one ESP32 (two LEDs, tower protocol), BS3 on its own ESP32 (single-LED protocol)."""
import json, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE)); sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from leds import LedManager

tower = {"leds": ["off", "off", "off"], "n": 0}
single = {"led": "off", "n": 0}
class T(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        u = urlparse(self.path); tower["n"] += 1
        if u.path == "/leds": tower["leds"] = parse_qs(u.query)["s"][0].split(",")
        b = json.dumps({"id": "tower", "leds": tower["leds"], "rssi": -50}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
class S(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        u = urlparse(self.path); single["n"] += 1
        if u.path == "/led": single["led"] = parse_qs(u.query)["state"][0]
        b = json.dumps({"id": "BS3", "led": single["led"], "rssi": -60}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
ts, ss = HTTPServer(("127.0.0.1", 0), T), HTTPServer(("127.0.0.1", 0), S)
for sv in (ts, ss): threading.Thread(target=sv.serve_forever, daemon=True).start()
ta, sa = f"127.0.0.1:{ts.server_address[1]}", f"127.0.0.1:{ss.server_address[1]}"

m = LedManager([{"name": "BS1", "host": ta}, {"name": "BS2", "host": ta}, {"name": "BS3", "host": sa}])
m.start(); time.sleep(1.5)
assert all(r["online"] for r in m.snapshot()["stations"]), m.snapshot()
m.set_output_enabled(True); m.set_auto(["on", "blink", "off"]); time.sleep(1.5)
assert tower["leds"][:2] == ["on", "blink"] and single["led"] == "off", (tower, single)
m.set_auto(["off", "off", "blink"]); time.sleep(1.5)
assert tower["leds"][:2] == ["off", "off"] and single["led"] == "blink", (tower, single)
rep = [r["reported"] for r in m.snapshot()["stations"]]
assert rep == ["off", "off", "blink"], rep
ss.shutdown(); time.sleep(2.0)                 # BS3 board disappears: only BS3 goes offline
on = [r["online"] for r in m.snapshot()["stations"]]
assert on == [True, True, False], on
m.close(); print("mixed 2-LED tower + single-LED board ok")
