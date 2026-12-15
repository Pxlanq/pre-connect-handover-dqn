"""Wi-Fi car source: fake ESP32 HTTP /status server, calibrated and uncalibrated."""
import json, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sources import HttpCarSource, make_car_source, SerialCarSource

STATE = {"calibrated": True, "dist": 1.0}

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/status":
            self.send_response(404); self.end_headers(); return
        body = json.dumps({"t_ms": int(time.time()*1000) % 10**9, "counts": 1234, "distance_m": STATE["dist"],
                           "speed_mps": 0.25, "calibrated": STATE["calibrated"], "c1": 1234, "c2": 5, "cmd": "forward", "speed": 150}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass

srv = HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
addr = f"wifi:127.0.0.1:{srv.server_port}"

assert HttpCarSource.is_wifi_address(addr) and not HttpCarSource.is_wifi_address("/dev/ttyUSB0")
assert isinstance(make_car_source(addr, 115200), HttpCarSource)
assert isinstance(make_car_source("COM3", 115200), SerialCarSource)

car = make_car_source(addr, 115200); car.start()
time.sleep(0.8)
s = car.snapshot()
assert s["connected"] and s["calibrated"] and abs(s["distance_m"] - 1.0) < 1e-9, s
car.zero(); STATE["dist"] = 1.75; time.sleep(0.6)
assert abs(car.snapshot()["distance_m"] - 0.75) < 1e-9, car.snapshot()
STATE["calibrated"] = False; time.sleep(0.6)
assert car.snapshot()["calibrated"] is False

# bad address is rejected, not fetched
bad = HttpCarSource("wifi:evil.com/../x"); bad.start(); time.sleep(0.5)
assert not bad.snapshot()["connected"] and "invalid" in bad.snapshot()["error"], bad.snapshot()
# unreachable car -> disconnected
gone = HttpCarSource("wifi:127.0.0.1:1"); gone.start(); time.sleep(1.5)
assert not gone.snapshot()["connected"]
car.close(); bad.close(); gone.close(); srv.shutdown()
print("wifi car source: OK")
