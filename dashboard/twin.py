"""Digital twin of the radio side, built on the existing HandoverEnv.

TrackedEnv is HandoverEnv with *externally supplied* position/speed/RSRP/load instead of its own
motion model. The action logic and the reward are the same as HandoverEnv.step(), so the DQN
sees the same kind of state it was trained on.
"""
import numpy as np

import env as handover_env
from env import HandoverEnv


class TrackedEnv(HandoverEnv):
    def __init__(self, seed=0):
        super().__init__(seed=seed, speed=15.0)
        self.clear()

    def clear(self):
        self.reset()
        self.totals = dict(ho=0, unprepared=0, pingpong=0, rlf=0, steps=0)
        self.cum_reward = 0.0

    def advance(self, action, pos, speed, rsrp, load):
        """Apply `action`, then move to the externally given radio snapshot. Mirrors HandoverEnv.step()."""
        reward, info = 0.0, dict(ho=0, unprepared=0, pingpong=0, rlf=0, prepared_changed=0, target=-1)
        if action == 1:
            new = self.best_neighbour()
            info["prepared_changed"] = int(new != self.prepared)
            self.prepared = new
            reward -= 0.1
        elif action == 2:
            if self.prepared >= 0:
                target = self.prepared
                reward -= 1.0
            else:
                target = self.best_neighbour()
                reward -= 3.0
                info["unprepared"] = 1
            if target == self.prev_cell and self.since_ho < handover_env.PINGPONG_STEPS:
                reward -= 5.0
                info["pingpong"] = 1
            info["target"] = target
            self.prev_cell, self.serving = self.serving, target
            self.prepared, self.since_ho = -1, 0
            info["ho"] = 1
        self.since_ho += 1

        self.pos, self.speed = float(pos), float(speed)
        self.load = np.asarray(load, dtype=float)
        self.rsrp = np.asarray(rsrp, dtype=float)

        s = self.rsrp[self.serving]
        reward += float(np.clip((s + 110) / 20, -1, 1.5)) - 0.5 * float(self.load[self.serving])
        if s < handover_env.RLF_DBM:
            reward -= 10.0
            info["rlf"] = 1
        info["rsrp"] = float(s)
        for k in ("ho", "unprepared", "pingpong", "rlf"):
            self.totals[k] += info[k]
        self.totals["steps"] += 1
        self.cum_reward += reward
        return reward, info


class RadioModel:
    """Python estimate of RSRP (log-distance path loss + shadowing) and cell load. NOT a 5G measurement."""

    def __init__(self, seed=1):
        self._env = HandoverEnv(seed=seed, speed=15.0)
        self.load = self._env.load.copy()
        self.smooth = False                       # True: no shadowing noise, steady load (guided demo)

    def reset(self):
        self._env.reset()
        self.load = self._env.load.copy()
        if self.smooth:
            self.load = np.full(3, 0.5)

    def sample(self, pos):
        self._env.pos = float(pos)
        if self.smooth:
            d = np.maximum(np.abs(handover_env.CELLS - float(pos)), 10.0)
            return -30 - 30 * np.log10(d), self.load.copy()
        self.load = np.clip(self.load + self._env.rng.normal(0, 0.05, 3), 0.0, 1.0)
        return self._env._rsrp().copy(), self.load.copy()
