"""LED manager vs a fake base-station ESP32 (same HTTP contract as bs_led_controller.ino)."""
import json, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE)); sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
import controller as C
from leds import LedManager

state = {"led": "off", "cmds": 0}
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/led":
            state["led"] = parse_qs(u.query)["state"][0]; state["cmds"] += 1
        body = json.dumps({"id": "BS1", "led": state["led"], "rssi": -55}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

srv = HTTPServer(("127.0.0.1", 0), H); port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()

changes = []
m = LedManager([{"name": "BS1", "host": f"127.0.0.1:{port}"}, {"name": "BS2", "host": "127.0.0.1:1"}, {"name": "BS3", "host": ""}],
               on_status_change=lambda i, n, ok, e: changes.append((n, ok)))
m.start(); time.sleep(1.5)
snap = m.snapshot()["stations"]
assert snap[0]["online"] and not snap[1]["online"], snap          # reachable vs refused
assert state["cmds"] == 0, "no LED commands while nothing is running"
m.set_output_enabled(True); m.set_auto(["blink", "off", "off"]); time.sleep(1.5)
assert state["led"] == "blink" and m.snapshot()["stations"][0]["reported"] == "blink"
m.set_auto(["on", "off", "off"]); time.sleep(1.5); assert state["led"] == "on"
m.set_output_enabled(False); m.set_manual_enabled(True, sim_running=False); m.set_manual(0, "off"); time.sleep(1.5)
assert state["led"] == "off" and m.snapshot()["auto_paused"]       # manual wins, auto suppressed
m.set_auto(["on", "on", "on"]); time.sleep(1.2); assert state["led"] == "off", "auto must not override manual"
m.set_manual_enabled(False, False); m.set_output_enabled(True); time.sleep(1.5); assert state["led"] == "on"
srv.shutdown(); time.sleep(2.2)                                     # board disappears -> detected as disconnected
assert not m.snapshot()["stations"][0]["online"] and ("BS1", False) in changes, changes
m.close(); print("LED manager ok; status changes:", changes)
