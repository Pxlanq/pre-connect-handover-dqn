"""LED control for the three base-station ESP32s (HTTP over Wi-Fi) with manual/auto arbitration.

LED semantics: on = serving BS, blink = target being prepared, off = inactive.
Rules that keep manual testing from interfering with automatic mode:
  * manual mode can only be switched on while the simulation is stopped;
  * while manual mode is on, automatic LED output is suppressed;
  * starting a simulation switches manual mode off.
"""
import json
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

VALID = ("on", "blink", "off")


class LedError(Exception):
    pass


class LedManager:
    HEARTBEAT_S = 1.0
    TIMEOUT_S = 0.8

    def __init__(self, stations, on_status_change=None):
        self.stations = [dict(s) for s in stations]
        self._lock = threading.Lock()
        n = len(self.stations)
        self.auto = ["off"] * n
        self.manual = ["off"] * n
        self.manual_enabled = False
        self.output_enabled = False          # True only in live mode while running
        self.online = [False] * n
        self.reported = [None] * n
        self.error = [""] * n
        self.last_ok = [None] * n
        self.rssi = [None] * n
        self._cb = on_status_change
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._pool = ThreadPoolExecutor(max_workers=max(1, n))
        self._thread = threading.Thread(target=self._run, daemon=True, name="led-worker")

    def start(self):
        self._thread.start()

    def close(self):
        self._stop.set()
        self._wake.set()

    def set_hosts(self, hosts):
        with self._lock:
            for s, h in zip(self.stations, hosts):
                s["host"] = (h or "").strip()
            self.online = [False] * len(self.stations)
            self.error = ["" for _ in self.stations]
        self._wake.set()

    # ---- state setters ---------------------------------------------------------------
    def set_auto(self, states):
        with self._lock:
            self.auto = list(states)
        self._wake.set()

    def set_output_enabled(self, enabled):
        with self._lock:
            self.output_enabled = bool(enabled)
        self._wake.set()

    def set_manual_enabled(self, enabled, sim_running):
        with self._lock:
            if enabled and sim_running:
                raise LedError("Stop the simulation before using manual LED mode.")
            self.manual_enabled = bool(enabled)
            if not enabled:
                self.manual = ["off"] * len(self.manual)
        self._wake.set()

    def set_manual(self, index, state):
        if state not in VALID:
            raise LedError(f"state must be one of {VALID}")
        with self._lock:
            if not self.manual_enabled:
                raise LedError("Manual LED mode is off.")
            if not 0 <= index < len(self.manual):
                raise LedError("unknown base station")
            self.manual[index] = state
        self._wake.set()

    # ---- derived ---------------------------------------------------------------------
    def effective(self):
        with self._lock:
            return self._effective_locked()

    def _effective_locked(self):
        return list(self.manual) if self.manual_enabled else list(self.auto)

    def transmitting(self):
        with self._lock:
            return self.manual_enabled or self.output_enabled

    def snapshot(self):
        with self._lock:
            eff = self._effective_locked()
            tx = self.manual_enabled or self.output_enabled
            rows = []
            for i, s in enumerate(self.stations):
                rows.append(dict(name=s["name"], host=s["host"], configured=bool(s["host"]),
                                 online=self.online[i], commanded=eff[i] if tx else None,
                                 reported=self.reported[i], error=self.error[i],
                                 last_ok_age_s=None if self.last_ok[i] is None else time.time() - self.last_ok[i],
                                 rssi=self.rssi[i]))
            return dict(stations=rows, manual_enabled=self.manual_enabled,
                        output_enabled=self.output_enabled, auto_paused=self.manual_enabled)

    # ---- network worker --------------------------------------------------------------
    def _run(self):
        while not self._stop.is_set():
            with self._lock:
                eff, tx = self._effective_locked(), self.manual_enabled or self.output_enabled
                hosts = [s["host"] for s in self.stations]
            # group stations by address: several stations on one address = one ESP32 driving several LEDs
            groups = {}
            for i, h in enumerate(hosts):
                groups.setdefault(h, []).append(i)
            jobs = []
            for h, idx in groups.items():
                if h and len(idx) > 1:
                    full = ([eff[i] if i in idx else "off" for i in range(len(hosts))] if tx else None)
                    jobs.append(("tower", h, idx, full))
                else:
                    for i in idx:
                        jobs.append(("one", h, i, eff[i] if tx else None))
            list(self._pool.map(self._run_job, jobs))
            self._wake.wait(self.HEARTBEAT_S)
            self._wake.clear()

    def _poll_one(self, i, host, state):
        if not host:
            self._set(i, online=False, error="no address configured")
            return
        url = f"http://{host}/led?state={state}" if state else f"http://{host}/status"
        try:
            with urllib.request.urlopen(url, timeout=self.TIMEOUT_S) as r:
                data = json.loads(r.read().decode("utf-8", "ignore") or "{}")
            self._set(i, online=True, error="", reported=data.get("led"), rssi=data.get("rssi"), ok=True)
        except (urllib.error.URLError, OSError, ValueError) as exc:
            self._set(i, online=False, error=str(getattr(exc, "reason", exc))[:80])

    def _run_job(self, job):
        if job[0] == "tower":
            self._poll_tower(job[1], job[2], job[3])
        else:
            self._poll_one(job[2], job[1], job[3])

    def _poll_tower(self, host, idx, full):
        """One ESP32 driving the LEDs of several base stations (those in `idx`):
        GET /leds?s=on,blink,off  (one state per tower LED, in BS order)  or /status."""
        if full is not None:
            url = f"http://{host}/leds?s={','.join(full)}"
        else:
            url = f"http://{host}/status"
        try:
            with urllib.request.urlopen(url, timeout=self.TIMEOUT_S) as r:
                data = json.loads(r.read().decode("utf-8", "ignore") or "{}")
            leds = data.get("leds")
            if not isinstance(leds, list) or len(leds) <= max(idx):
                raise ValueError("tower replied without a usable 'leds' list")
            for i in idx:
                self._set(i, online=True, error="", reported=leds[i], rssi=data.get("rssi"), ok=True)
        except (urllib.error.URLError, OSError, ValueError) as exc:
            for i in idx:
                self._set(i, online=False, error=str(getattr(exc, "reason", exc))[:80])

    def _set(self, i, online, error, reported=None, rssi=None, ok=False):
        with self._lock:
            was = self.online[i]
            self.online[i], self.error[i] = online, error
            if ok:
                self.reported[i], self.rssi[i], self.last_ok[i] = reported, rssi, time.time()
            name = self.stations[i]["name"]
        if self._cb and was != online and (error != "no address configured"):
            self._cb(i, name, online, error)
