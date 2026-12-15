"""Dashboard configuration: defaults + config.json overrides (saved from the UI)."""
import json
import os
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(HERE)            # ~/dqn : holds env.py and dqn.pt
CONFIG_PATH = os.path.join(HERE, "config.json")

DEFAULTS = {
    # --- car ESP32 (USB serial, CSV lines: t_ms,counts,distance_m,speed_mps) ---
    "serial_port": "/dev/ttyUSB0",             # Windows native Python: "COM3"
    "baud": 115200,
    # --- digital-twin mapping: physical track -> 1800 m virtual road the DQN was trained on ---
    "track_length_m": 3.0,                     # physical distance from BS1 end to BS3 end
    "time_scale": 7.5,                         # virtual seconds per real second (1 DQN step = 1 virtual s)
    # --- base-station ESP32 LED controllers (HTTP over Wi-Fi) ---
    "base_stations": [
        {"name": "BS1", "host": ""},
        {"name": "BS2", "host": ""},
        {"name": "BS3", "host": ""},
    ],
    # --- policies ---
    "model_path": os.path.join(PROJECT_DIR, "dqn.pt"),
    "baseline": {"hyst": 0.0, "ttt": 2},       # best baseline found by compare.py
    "active_policy": "dqn",                    # which policy drives LEDs: "dqn" or "threshold"
    # --- ns-3 / 5G-LENA feed (JSON lines, see ns3_feed.py) and offline results ---
    "ns3_feed": os.path.join(HERE, "ns3_out", "metrics.jsonl"),
    "use_ns3_when_available": True,
    "smooth_demo": False,                      # True: Demo uses a smooth signal (no shadowing noise): BS1 -> BS2 -> BS3 in order
    "repeatable_demo": False,                  # True: every Demo start re-seeds the random generators (same run each time)
    "benchmark_file": os.path.join(HERE, "results", "benchmark.json"),
}

_lock = threading.Lock()


def load():
    cfg = json.loads(json.dumps(DEFAULTS))
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH) as f:
                saved = json.load(f)
            for k, v in saved.items():
                if k in cfg:
                    cfg[k] = v
        except (OSError, ValueError):
            pass                                # a broken config.json must not stop the dashboard
    return cfg


def save(cfg):
    editable = ("serial_port", "baud", "track_length_m", "time_scale", "base_stations",
                "baseline", "active_policy", "use_ns3_when_available", "repeatable_demo", "smooth_demo")
    with _lock:
        with open(CONFIG_PATH, "w") as f:
            json.dump({k: cfg[k] for k in editable}, f, indent=2)
