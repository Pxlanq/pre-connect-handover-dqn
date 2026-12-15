#!/usr/bin/env python3
"""Offline benchmark for the dashboard: runs the policies on unseen seeds and writes results/benchmark.json.

    cd ~/dqn && source ~/dqn-env/bin/activate && python3 dashboard/export_results.py
Results are from the Python model (HandoverEnv) only. Throughput / packet loss / interruption are NOT included
because the model does not produce them; they will appear once ns-3 results exist.
"""
import json
import os
import sys
from datetime import datetime

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import config as cfgmod                                  # noqa: E402
from env import HandoverEnv, threshold_policy_factory    # noqa: E402
from policy import DqnPolicy                             # noqa: E402

SPEEDS, SEEDS = (5, 10, 20, 30, 40), range(50)


def run(policy_fn, seed, speed):
    env = HandoverEnv(seed=seed, speed=speed)
    tot, done = dict(ho=0, unprepared=0, pingpong=0, rlf=0), False
    while not done:
        _, _, done, info = env.step(policy_fn(env))
        for k in tot:
            tot[k] += info[k]
    return tot


def main():
    cfg = cfgmod.load()
    pols = {"Threshold (3 dB / 3 s, untuned)": lambda: (lambda f: f)(threshold_policy_factory(3.0, 3)),
            f"Threshold (tuned {cfg['baseline']['hyst']} dB / {cfg['baseline']['ttt']} s)":
                lambda: threshold_policy_factory(cfg["baseline"]["hyst"], cfg["baseline"]["ttt"])}
    dqn = DqnPolicy(cfg["model_path"])
    if dqn.available:
        pols["DQN"] = lambda: (lambda env: dqn.decide(env)[0])
    else:
        print("DQN not included:", dqn.reason)
    results = {}
    for name, factory in pols.items():
        results[name] = {}
        for sp in SPEEDS:
            runs = [run(factory(), s, sp) for s in SEEDS]       # fresh policy state for every episode
            results[name][str(sp)] = {k: [float(np.mean([r[k] for r in runs])), float(np.std([r[k] for r in runs]))] for k in runs[0]}
        print("done:", name)
    out = dict(generated=datetime.now().strftime("%Y-%m-%d %H:%M"), speeds=list(SPEEDS),
               source=f"Python model (HandoverEnv), seeds {SEEDS[0]}-{SEEDS[-1]}, {len(SEEDS)} runs per cell",
               results=results)
    os.makedirs(os.path.dirname(cfg["benchmark_file"]), exist_ok=True)
    with open(cfg["benchmark_file"], "w") as f:
        json.dump(out, f, indent=2)
    print("wrote", cfg["benchmark_file"])


if __name__ == "__main__":
    main()
