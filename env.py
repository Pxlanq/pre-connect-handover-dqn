import numpy as np

CELLS = np.array([300.0, 900.0, 1500.0])   # base station positions (m)
ROAD_LEN = 1800.0
RLF_DBM = -110.0          # below this the link is considered failed
PINGPONG_STEPS = 5        # return to previous cell within this many steps = ping-pong


class HandoverEnv:
    """1D road, 3 cells, car moving at constant speed, 1 step = 1 second.
    Actions: 0 = stay, 1 = prepare best neighbour (pre-connect), 2 = execute handover.
    RSRP is MODEL-GENERATED (log-distance path loss + shadowing), not measured."""

    def __init__(self, seed=None, speed=None):
        self.rng = np.random.default_rng(seed)
        self.fixed_speed = speed
        self.reset()

    def _rsrp(self):
        d = np.maximum(np.abs(CELLS - self.pos), 10.0)
        return -30 - 30 * np.log10(d) + self.rng.normal(0, 2.0, 3)

    def reset(self):
        self.pos = 0.0
        self.speed = self.fixed_speed if self.fixed_speed else self.rng.uniform(8, 30)
        self.load = self.rng.uniform(0.2, 0.8, 3)
        self.serving, self.prepared, self.prev_cell = 0, -1, -1
        self.since_ho = 999
        self.rsrp = self._rsrp()
        return self.state()

    def state(self):
        onehot = np.eye(3)[self.serving]
        return np.concatenate([onehot, (self.rsrp + 120) / 60, [self.speed / 30],
                               self.load, [float(self.prepared >= 0)]]).astype(np.float32)

    def best_neighbour(self):
        r = self.rsrp.copy()
        r[self.serving] = -np.inf
        return int(np.argmax(r))

    def step(self, action):
        reward, info = 0.0, dict(ho=0, unprepared=0, pingpong=0, rlf=0)
        if action == 1:
            self.prepared = self.best_neighbour()
            reward -= 0.1
        elif action == 2:
            if self.prepared >= 0:
                target = self.prepared
                reward -= 1.0
            else:
                target = self.best_neighbour()
                reward -= 3.0                      # unprepared handover costs more
                info["unprepared"] = 1
            if target == self.prev_cell and self.since_ho < PINGPONG_STEPS:
                reward -= 5.0
                info["pingpong"] = 1
            self.prev_cell, self.serving = self.serving, target
            self.prepared, self.since_ho = -1, 0
            info["ho"] = 1
        self.since_ho += 1

        self.pos += self.speed
        self.load = np.clip(self.load + self.rng.normal(0, 0.05, 3), 0.0, 1.0)
        self.rsrp = self._rsrp()

        s = self.rsrp[self.serving]
        reward += np.clip((s + 110) / 20, -1, 1.5) - 0.5 * self.load[self.serving]
        if s < RLF_DBM:
            reward -= 10.0
            info["rlf"] = 1
        done = self.pos >= ROAD_LEN
        info["rsrp"] = s
        return self.state(), reward, done, info


def threshold_policy_factory(hyst=3.0, ttt=3):
    """A3-style baseline: hand over when a neighbour is hyst dB stronger for ttt steps."""
    count = {"n": 0}

    def policy(env):
        if env.rsrp[env.best_neighbour()] > env.rsrp[env.serving] + hyst:
            count["n"] += 1
        else:
            count["n"] = 0
        if count["n"] >= ttt:
            count["n"] = 0
            return 2
        return 0
    return policy
