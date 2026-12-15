"""Car position sources: real ESP32 over USB serial, or a clearly-labelled synthetic demo car."""
import json
import math
import re
import threading
import time
import urllib.request

try:
    import serial                                  # pyserial (optional)
except ImportError:                                # pragma: no cover
    serial = None


class SerialCarSource:
    """Reads CSV lines `t_ms,counts,distance_m,speed_mps` (the format of encoder_test.ino)."""
    kind = "measured"
    label = "ESP32 wheel encoder (measured)"
    STALE_S = 2.0

    def __init__(self, port, baud):
        self.port, self.baud = port, baud
        self._lock = threading.Lock()
        self._latest = None
        self._rx_time = 0.0
        self._origin_m = 0.0
        self._error = "" if serial else "pyserial is not installed (pip install pyserial)"
        self._open = False
        self._bad_lines = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True, name="car-serial")

    def start(self):
        self._thread.start()

    def close(self):
        self._stop.set()

    def reconfigure(self, port, baud):
        self.port, self.baud = port, baud             # the read loop reopens with the new settings
        self._open = False

    @staticmethod
    def parse(line):
        """Return dict or None for header/garbled lines."""
        parts = line.strip().split(",")
        if len(parts) != 4:
            return None
        try:
            t_ms, counts, dist, speed = int(parts[0]), int(parts[1]), float(parts[2]), float(parts[3])
        except ValueError:
            return None
        if not all(map(math.isfinite, (dist, speed))):
            return None
        return dict(t_ms=t_ms, counts=counts, distance_m=dist, speed_mps=speed)

    def _run(self):
        ser, cur = None, (None, None)
        while not self._stop.is_set():
            if serial is None:
                time.sleep(1.0)
                continue
            if ser is None or cur != (self.port, self.baud):
                if ser is not None:
                    try:
                        ser.close()
                    except Exception:
                        pass
                    ser = None
                try:
                    ser = serial.Serial(self.port, self.baud, timeout=0.5)
                    cur = (self.port, self.baud)
                    self._open, self._error = True, ""
                except Exception as exc:
                    self._open, self._error = False, f"cannot open {self.port}: {exc}"
                    time.sleep(2.0)                   # retry -> automatic reconnection
                    continue
            try:
                raw = ser.readline()
                if not raw:
                    continue
                rec = self.parse(raw.decode("ascii", errors="ignore"))
                if rec is None:
                    self._bad_lines += 1
                    continue
                with self._lock:
                    self._latest, self._rx_time = rec, time.time()
            except Exception as exc:                  # unplugged / device reset
                self._open, self._error = False, f"serial error: {exc}"
                try:
                    ser.close()
                except Exception:
                    pass
                ser = None
                time.sleep(1.0)

    def zero(self):
        with self._lock:
            if self._latest:
                self._origin_m = self._latest["distance_m"]

    def snapshot(self, now=None):
        now = time.time() if now is None else now
        with self._lock:
            rec, rx, origin = self._latest, self._rx_time, self._origin_m
        age = (now - rx) if rec else None
        connected = bool(rec) and self._open and age is not None and age < self.STALE_S
        out = dict(connected=connected, kind=self.kind, label=self.label, port=self.port,
                   error=self._error, last_rx_age_s=age, bad_lines=self._bad_lines)
        if rec:
            out.update(distance_m=max(0.0, rec["distance_m"] - origin), speed_mps=max(0.0, rec["speed_mps"]),
                       counts=rec["counts"], device_ms=rec["t_ms"])
        return out


class HttpCarSource:
    """Reads the car over Wi-Fi: GET http://<host>/status -> JSON
    {t_ms, counts, distance_m, speed_mps, calibrated} (see firmware/car_wifi/car_wifi.ino)."""
    kind = "measured"
    label = "ESP32 wheel encoder over Wi-Fi (measured)"
    STALE_S = 2.0
    POLL_S = 0.2
    HOST_RE = re.compile(r"^[A-Za-z0-9.\-]+(:\d{1,5})?$")

    def __init__(self, address):
        self.port = self.normalize(address)           # shown in the UI as "port"
        self._lock = threading.Lock()
        self._latest = None
        self._rx_time = 0.0
        self._origin_m = 0.0
        self._error = ""
        self._open = False
        self._bad_lines = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True, name="car-http")

    @classmethod
    def normalize(cls, address):
        a = str(address).strip()
        for pre in ("wifi:", "http://", "https://"):
            if a.lower().startswith(pre):
                a = a[len(pre):]
        a = a.strip("/")
        return a

    @classmethod
    def is_wifi_address(cls, text):
        t = str(text).strip().lower()
        return t.startswith(("wifi:", "http://", "https://"))

    def start(self):
        self._thread.start()

    def close(self):
        self._stop.set()

    def reconfigure(self, port, baud=None):
        self.port = self.normalize(port)
        self._open = False

    @staticmethod
    def parse(obj):
        try:
            t_ms, counts = int(obj["t_ms"]), int(obj["counts"])
            dist, speed = float(obj["distance_m"]), float(obj["speed_mps"])
            calibrated = bool(obj.get("calibrated", False))
        except (KeyError, TypeError, ValueError):
            return None
        if not all(map(math.isfinite, (dist, speed))):
            return None
        return dict(t_ms=t_ms, counts=counts, distance_m=dist, speed_mps=speed, calibrated=calibrated)

    def _run(self):
        while not self._stop.is_set():
            host = self.port
            if not self.HOST_RE.match(host or ""):
                self._open, self._error = False, f"invalid car address: {host!r}"
                time.sleep(1.0)
                continue
            try:
                with urllib.request.urlopen(f"http://{host}/status", timeout=1.0) as r:
                    obj = json.loads(r.read(4096).decode("utf-8", errors="ignore"))
                rec = self.parse(obj)
                if rec is None:
                    self._bad_lines += 1
                else:
                    with self._lock:
                        self._latest, self._rx_time = rec, time.time()
                    self._open, self._error = True, ""
            except Exception as exc:
                self._open, self._error = False, f"cannot reach car at {host}: {exc}"
            time.sleep(self.POLL_S)

    def zero(self):
        with self._lock:
            if self._latest:
                self._origin_m = self._latest["distance_m"]

    def snapshot(self, now=None):
        now = time.time() if now is None else now
        with self._lock:
            rec, rx, origin = self._latest, self._rx_time, self._origin_m
        age = (now - rx) if rec else None
        connected = bool(rec) and self._open and age is not None and age < self.STALE_S
        out = dict(connected=connected, kind=self.kind, label=self.label, port=self.port,
                   error=self._error, last_rx_age_s=age, bad_lines=self._bad_lines,
                   calibrated=bool(rec and rec["calibrated"]))
        if rec:
            out.update(distance_m=max(0.0, rec["distance_m"] - origin), speed_mps=max(0.0, rec["speed_mps"]),
                       counts=rec["counts"], device_ms=rec["t_ms"])
        return out


def make_car_source(port, baud):
    """'wifi:192.168.1.40' / 'http://car.local' -> Wi-Fi source, anything else -> USB serial."""
    if HttpCarSource.is_wifi_address(port):
        return HttpCarSource(port)
    return SerialCarSource(port, baud)


class DemoCarSource:
    """Synthetic car (NOT hardware). Drives BS1 -> BS3 at a speed that maps to ~18 m/s virtual."""
    kind = "synthetic"
    label = "Synthetic demo car (no hardware)"

    def __init__(self, track_length_m, time_scale, road_len=1800.0, target_virtual_mps=18.0):
        self.base = target_virtual_mps * time_scale * track_length_m / road_len   # physical m/s
        self.dist, self.t0, self._last = 0.0, None, None

    def zero(self):
        self.dist, self._last = 0.0, None

    def snapshot(self, now=None, running=True):
        now = time.time() if now is None else now
        if self._last is None:
            self._last, self.t0 = now, now
        dt = max(0.0, now - self._last) if running else 0.0
        self._last = now
        speed = self.base * (1.0 + 0.15 * math.sin((now - self.t0) * 0.8)) if running else 0.0
        self.dist += speed * dt
        return dict(connected=True, kind=self.kind, label=self.label, port="(demo)", error="",
                    last_rx_age_s=0.0, distance_m=self.dist, speed_mps=speed, counts=None, bad_lines=0)
