#!/usr/bin/env python3
"""Record one Guided-demo run from the real controller into web/recorded.json.

Run it where torch and dqn.pt exist (your ~/dqn), so the recorded decisions are the real DQN's:
    cd ~/dqn && source ~/dqn-env/bin/activate && python3 dashboard/tools/record_demo.py

It drives the controller with a simulated clock (no waiting, no hardware, no network) and stores the
frames the browser would have received over the WebSocket. The static page replays them.
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DASH = os.path.dirname(HERE)
sys.path.insert(0, DASH)
sys.path.insert(0, os.path.dirname(DASH))

import config
from controller import Controller

OUT = os.path.join(os.path.dirname(DASH), "web", "recorded.json") if len(sys.argv) < 2 else sys.argv[1]

ctl = Controller()
if ctl.active != "dqn" and not os.environ.get("ALLOW_THRESHOLD"):
    sys.exit("DQN is not active (torch or dqn.pt not found). Run this in ~/dqn with the venv activated, so the recording uses your real DQN.")
ctl.cfg["smooth_demo"] = True          # Guided demo: BS1 -> BS2 -> BS3 in order
ctl.cfg["repeatable_demo"] = True
ctl.cfg["use_ns3_when_available"] = False
ctl.cfg["base_stations"] = [{"name": n, "host": ""} for n in ("BS1", "BS2", "BS3")]
from ns3_feed import Ns3Feed
ctl.ns3 = Ns3Feed("/nonexistent/ns3.jsonl")        # no ns-3 data in the recorded demo, whatever is on this machine
idle = ctl.snapshot()
ctl.start("demo")

hello = ctl.hello()
hello["config"]["hosts"] = ["", "", ""]          # nothing about your network goes into the public demo
hello["config"]["serial_port"] = "(demo)"

frames, events = [], []
now, dt, k = ctl.t0, 0.05, 0
last_state = -1.0
while ctl.running and k < 20000:
    now = ctl.t0 + k * dt
    ctl.tick(now)
    for ev in ctl.drain_events():
        events.append(dict(at=round(k * dt, 3), event=ev))
    if k * dt - last_state >= 0.2 - 1e-9:
        last_state = k * dt
        snap = ctl.snapshot(now)
        snap["ts"] = round(k * dt, 3)
        frames.append(snap)
    k += 1
# final frame after the run ends
snap = ctl.snapshot(now); snap["ts"] = round(k * dt, 3); frames.append(snap)

os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "w") as f:
    json.dump(dict(hello=hello, idle=idle, frames=frames, events=events,
                   meta=dict(policy=ctl.active, duration_s=round(k * dt, 1), frames=len(frames))), f, separators=(",", ":"))
print(f"recorded {len(frames)} frames, {len(events)} events, {k*dt:.1f} s, policy={ctl.active} -> {OUT}")
