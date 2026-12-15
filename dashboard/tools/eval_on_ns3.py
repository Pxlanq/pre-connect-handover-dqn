#!/usr/bin/env python3
"""Offline evaluation: run the trained DQN and the threshold baselines over an ns-3 / 5G-LENA run.

Input : <prefix>_timeline.csv written by handover-3gnb.cc (RSRP of all 3 cells every 100 ms).
Method: the ns-3 RSRP is sampled once per virtual second (1 DQN step = 1 s, as in training); every policy
        sees exactly the same RSRP sequence. The policy only chooses WHEN to hand over; the RSRP itself
        does not react to the choice (the ns-3 run is a recorded trace), so this compares decision
        timing, not network throughput.
Load  : ns-3 gives no cell load, so the Python load model (estimated) feeds that part of the DQN input.

  cd ~/dqn && source ~/dqn-env/bin/activate
  python3 dashboard/tools/eval_on_ns3.py ~/ns-3-dev/ho3 [more prefixes ...]
"""
import argparse, csv, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DASH = os.path.dirname(HERE)
PROJECT = os.path.dirname(DASH)
sys.path.insert(0, DASH)
sys.path.insert(0, PROJECT)

import numpy as np
import env as handover_env
import config
from policy import DqnPolicy, ThresholdPolicy
from twin import RadioModel, TrackedEnv


def load_trace(prefix):
    rows = []
    with open(prefix + "_timeline.csv") as f:
        for r in csv.DictReader(f):
            try:
                rs = [float(r["rsrp%d_dbm" % i]) for i in range(3)]
                rows.append((float(r["t_s"]), float(r["ue_x_m"]), rs, int(r["serving_cell"])))
            except (TypeError, ValueError, KeyError):
                continue
    if len(rows) < 20:
        sys.exit("not enough complete rows with RSRP in %s_timeline.csv" % prefix)
    return rows


def resample(rows, step_s=1.0):
    out, nxt = [], rows[0][0]
    for t, x, rs, cell in rows:
        if t + 1e-9 >= nxt:
            out.append((t, x, rs, cell))
            nxt += step_s
    return out


def run(policy, samples, seed):
    env = TrackedEnv(seed=seed)
    env.clear()
    radio = RadioModel(seed=seed)
    policy.reset()
    ho_x, serving_log, rsrp_sum = [], [], 0.0
    prev_x = samples[0][1]
    speed = 20.0
    for i, (t, x, rs, _cell) in enumerate(samples):
        if i > 0:
            speed = max(0.0, x - prev_x)             # metres per 1 s step
        prev_x = x
        _, load = radio.sample(x)
        if i == 0:
            env.rsrp, env.pos, env.speed, env.load = np.array(rs), x, speed, load
        action, _q = policy.decide(env)
        _r, info = env.advance(action, x, speed, rs, load)
        if info["ho"]:
            ho_x.append(round(x))
        serving_log.append(env.serving)
        rsrp_sum += info["rsrp"]
    T = env.totals
    return dict(handovers=T["ho"], unprepared=T["unprepared"], pingpongs=T["pingpong"],
                rlf_steps=T["rlf"], steps=T["steps"], mean_serving_rsrp_dbm=round(rsrp_sum / T["steps"], 2),
                handover_positions_m=ho_x, final_cell=env.serving + 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("prefixes", nargs="+")
    ap.add_argument("--model", default=None)
    ap.add_argument("--out", default=os.path.join(DASH, "results", "ns3_eval.json"))
    a = ap.parse_args()
    cfg = config.load()
    model = a.model or cfg["model_path"]
    bl = cfg["baseline"]
    pols = [("DQN", DqnPolicy(model)),
            ("Threshold (tuned: %.1f dB, ttt %d)" % (bl["hyst"], bl["ttt"]), ThresholdPolicy(bl["hyst"], bl["ttt"])),
            ("Threshold (standard A3: 3 dB, ttt 3)", ThresholdPolicy(3.0, 3))]
    if not pols[0][1].available:
        print("DQN not available:", pols[0][1].reason)
        pols = pols[1:]
    result = {"note": "ns-3 RSRP trace replayed offline; cell load is the Python estimate", "runs": []}
    for prefix in a.prefixes:
        prefix = os.path.expanduser(prefix)
        samples = resample(load_trace(prefix))
        print("\n== %s  (%d one-second steps, x = %.0f..%.0f m) ==" %
              (prefix, len(samples), samples[0][1], samples[-1][1]))
        print("%-38s %4s %6s %5s %6s %10s  handover at x (m)" % ("policy", "HO", "unprep", "pp", "RLF", "mean RSRP"))
        entry = {"trace": prefix, "policies": {}}
        for name, pol in pols:
            m = run(pol, samples, seed=1)
            entry["policies"][name] = m
            print("%-38s %4d %6d %5d %6d %10.1f  %s" % (name, m["handovers"], m["unprepared"], m["pingpongs"],
                                                         m["rlf_steps"], m["mean_serving_rsrp_dbm"], m["handover_positions_m"]))
        result["runs"].append(entry)
    if len(result["runs"]) > 1:
        tot = {}
        for e in result["runs"]:
            for name, m in e["policies"].items():
                t = tot.setdefault(name, dict(handovers=0, unprepared=0, pingpongs=0, rlf_steps=0, steps=0, rsrp=0.0))
                for k in ("handovers", "unprepared", "pingpongs", "rlf_steps", "steps"):
                    t[k] += m[k]
                t["rsrp"] += m["mean_serving_rsrp_dbm"] * m["steps"]
        print("\n== TOTAL over %d traces ==" % len(result["runs"]))
        print("%-38s %4s %6s %5s %6s %10s" % ("policy", "HO", "unprep", "pp", "RLF", "mean RSRP"))
        result["total"] = {}
        for name, t in tot.items():
            t["mean_serving_rsrp_dbm"] = round(t.pop("rsrp") / t["steps"], 2)
            result["total"][name] = t
            print("%-38s %4d %6d %5d %6d %10.1f" % (name, t["handovers"], t["unprepared"], t["pingpongs"],
                                                    t["rlf_steps"], t["mean_serving_rsrp_dbm"]))
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w") as f:
        json.dump(result, f, indent=2)
    print("\nsaved", a.out)


if __name__ == "__main__":
    main()
