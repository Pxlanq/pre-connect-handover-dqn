#!/usr/bin/env python3
"""Convert handover-3gnb output (ho3_timeline.csv + ho3_events.csv) into the dashboard feed
ns3_out/metrics.jsonl.  Only values that ns-3 measured are written; nothing is invented.

  python3 tools/ns3_to_metrics.py ~/ns-3-dev/ho3            # replay in real time (dashboard goes Live)
  python3 tools/ns3_to_metrics.py ~/ns-3-dev/ho3 --instant  # write everything at once

Replay is a playback of a finished ns-3 run, not a live co-simulation.
"""
import argparse, csv, json, os, sys, time

ap = argparse.ArgumentParser()
ap.add_argument("prefix", help="path prefix of the ns-3 outputs, e.g. ~/ns-3-dev/ho3")
ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "..", "ns3_out", "metrics.jsonl"))
ap.add_argument("--instant", action="store_true", help="no real-time pacing")
ap.add_argument("--speedup", type=float, default=1.0, help="replay speed factor")
ap.add_argument("--loop", action="store_true", help="repeat the replay until Ctrl+C")
a = ap.parse_args()
prefix = os.path.expanduser(a.prefix)

# handover interruption = time between entering CONNECTED_HANDOVER and returning to CONNECTED_NORMALLY
ho, start = [], None
with open(prefix + "_events.csv") as f:
    for r in csv.DictReader(f):
        t = float(r["t_s"])
        if r["to_state"] == "CONNECTED_HANDOVER":
            start = t
        elif r["from_state"] == "CONNECTED_HANDOVER" and r["to_state"] == "CONNECTED_NORMALLY" and start is not None:
            ho.append((t, (t - start) * 1000.0)); start = None

rows, skipped = [], 0
with open(prefix + "_timeline.csv") as f:
    for r in csv.DictReader(f):
        def trio(k):
            v = [r.get(k % i) or "" for i in range(3)]
            try:
                return [round(float(x), 2) for x in v] if all(x != "" for x in v) else None
            except ValueError:
                return None
        try:
            sv = (r.get("sinr_serving_db") or "").strip()
            try:
                sinr = round(float(sv), 2) if sv and sv.lower() not in ("nan", "inf", "-inf") else None
            except ValueError:
                sinr = None           # serving-cell SINR is optional; no value in this row
            rows.append(dict(t=float(r["t_s"]), thr=float(r["throughput_mbps"]), loss=float(r["loss_pct"]),
                             cell=int(r["serving_cell"]), rsrp=trio("rsrp%d_dbm"), rsrq=trio("rsrq%d_db"), sinr=sinr))
        except (TypeError, ValueError, KeyError):
            skipped += 1      # incomplete line (run still writing or cut off)
if skipped:
    print("warning: skipped", skipped, "incomplete row(s) - was the ns-3 run finished?", file=sys.stderr)
if not rows:
    sys.exit("timeline file is empty")

def records():
    pending = list(ho)
    for r in rows:
        rec = {"t": r["t"], "throughput_mbps": round(r["thr"], 3), "packet_loss_pct": round(r["loss"], 3)}
        if r["rsrp"]:
            rec["rsrp_dbm"] = r["rsrp"]
        if r["rsrq"]:
            rec["rsrq_db"] = r["rsrq"]
        if r["sinr"] is not None:
            rec["sinr_db"] = r["sinr"]            # serving cell only (ns-3 reports SINR for the connected cell)
        while pending and pending[0][0] <= r["t"]:
            rec["interruption_ms"] = round(pending.pop(0)[1], 2)
        yield rec

os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
while True:
    with open(a.out, "w") as out:
        prev = rows[0]["t"]
        for rec in records():
            if not a.instant:
                time.sleep(max(0.0, (rec["t"] - prev) / a.speedup)); prev = rec["t"]
            out.write(json.dumps(rec) + "\n"); out.flush()
    print("wrote", len(rows), "records,", len(ho), "handover(s) ->", a.out)
    if not a.loop:
        break
