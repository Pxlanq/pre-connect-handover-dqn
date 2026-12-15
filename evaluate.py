import numpy as np
from env import HandoverEnv, threshold_policy_factory

def run_episode(policy_fn, seed, speed):
    env = HandoverEnv(seed=seed, speed=speed)
    policy = policy_fn()
    done, tot = False, dict(ho=0, unprepared=0, pingpong=0, rlf=0)
    rsrps, R = [], 0.0
    while not done:
        _, r, done, info = env.step(policy(env))
        R += r
        rsrps.append(info["rsrp"])
        for k in tot: tot[k] += info[k]
    tot["mean_rsrp"] = np.mean(rsrps); tot["reward"] = R
    return tot

if __name__ == "__main__":
    for speed in (10, 20, 30):
        res = [run_episode(lambda: threshold_policy_factory(), s, speed) for s in range(50)]
        print(f"speed {speed} m/s:",
              {k: round(float(np.mean([r[k] for r in res])), 2) for k in res[0]})
