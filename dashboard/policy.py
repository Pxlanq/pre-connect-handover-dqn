"""Policies: the trained DQN (torch optional) and the threshold baseline."""
import os

import numpy as np

ACTION_NAMES = ["STAY", "PREPARE TARGET CELL", "EXECUTE HANDOVER"]


class ThresholdPolicy:
    name = "threshold"
    label = "Threshold (A3-style)"

    def __init__(self, hyst, ttt):
        import env as handover_env
        self.available, self.reason = True, f"hysteresis {hyst} dB, time-to-trigger {ttt} s"
        self._fac = lambda: handover_env.threshold_policy_factory(hyst, ttt)
        self._fn = self._fac()

    def reset(self):
        self._fn = self._fac()

    def decide(self, env):
        return int(self._fn(env)), None             # the baseline has no Q-values


class DqnPolicy:
    name = "dqn"
    label = "DQN"

    def __init__(self, model_path):
        self.available, self.reason = False, ""
        self._q = None
        self._torch = None
        if not os.path.exists(model_path):
            self.reason = f"model file not found: {model_path}"
            return
        try:
            import torch
            import torch.nn as nn
        except ImportError:
            self.reason = "PyTorch is not installed in this Python environment"
            return

        class QNet(nn.Module):                      # same architecture as train_dqn.py
            def __init__(self, n_in=11, n_out=3):
                super().__init__()
                self.net = nn.Sequential(nn.Linear(n_in, 64), nn.ReLU(),
                                         nn.Linear(64, 64), nn.ReLU(),
                                         nn.Linear(64, n_out))

            def forward(self, x):
                return self.net(x)

        try:
            q = QNet()
            q.load_state_dict(torch.load(model_path, map_location="cpu"))
            q.eval()
        except Exception as exc:                    # corrupt / mismatching weights
            self.reason = f"could not load model: {exc}"
            return
        self._q, self._torch = q, torch
        self.available, self.reason = True, f"loaded {os.path.basename(model_path)}"

    def reset(self):
        pass

    def decide(self, env):
        with self._torch.no_grad():
            qv = self._q(self._torch.from_numpy(env.state())).numpy()
        return int(np.argmax(qv)), [float(x) for x in qv]
