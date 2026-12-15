import random
from collections import deque
import numpy as np
import torch
import torch.nn as nn
from env import HandoverEnv, threshold_policy_factory
from evaluate import run_episode

torch.manual_seed(0); np.random.seed(0); random.seed(0)

class QNet(nn.Module):
    def __init__(self, n_in=11, n_out=3):
        super().__init__()
        self.net = nn.Sequential(nn.Linear(n_in, 64), nn.ReLU(),
                                 nn.Linear(64, 64), nn.ReLU(),
                                 nn.Linear(64, n_out))
    def forward(self, x):
        return self.net(x)

EPISODES, GAMMA, LR, BATCH = 1500, 0.95, 1e-3, 64
EPS_START, EPS_END, EPS_DECAY = 1.0, 0.05, 0.995
SYNC_EVERY = 200

q, q_target = QNet(), QNet()
q_target.load_state_dict(q.state_dict())
opt = torch.optim.Adam(q.parameters(), lr=LR)
buffer = deque(maxlen=50000)
eps, steps = EPS_START, 0

for ep in range(EPISODES):
    env = HandoverEnv(seed=10000 + ep)      # training seeds, speed random 8-30 m/s
    s, done, ep_reward = env.state(), False, 0.0
    while not done:
        if random.random() < eps:
            a = random.randrange(3)
        else:
            with torch.no_grad():
                a = int(q(torch.from_numpy(s)).argmax())
        s2, r, done, _ = env.step(a)
        buffer.append((s, a, r, s2, float(done)))
        s, ep_reward, steps = s2, ep_reward + r, steps + 1

        if len(buffer) >= BATCH:
            S, A, R, S2, D = map(np.array, zip(*random.sample(buffer, BATCH)))
            S, S2 = torch.tensor(S), torch.tensor(S2)
            A = torch.tensor(A, dtype=torch.int64)
            R, D = torch.tensor(R, dtype=torch.float32), torch.tensor(D, dtype=torch.float32)
            qsa = q(S).gather(1, A.unsqueeze(1)).squeeze(1)
            with torch.no_grad():
                target = R + GAMMA * (1 - D) * q_target(S2).max(1).values
            loss = nn.functional.smooth_l1_loss(qsa, target)
            opt.zero_grad(); loss.backward(); opt.step()
        if steps % SYNC_EVERY == 0:
            q_target.load_state_dict(q.state_dict())
    eps = max(EPS_END, eps * EPS_DECAY)
    if (ep + 1) % 100 == 0:
        print(f"episode {ep+1}/{EPISODES}  eps={eps:.2f}  last reward={ep_reward:.1f}")

torch.save(q.state_dict(), "dqn.pt")

def dqn_policy_factory():
    def policy(env):
        with torch.no_grad():
            return int(q(torch.from_numpy(env.state())).argmax())
    return policy

print("\nEvaluation on seeds 0-49 (same scenarios for both policies):")
for speed in (10, 20, 30):
    for name, fac in (("threshold", threshold_policy_factory), ("DQN      ", dqn_policy_factory)):
        res = [run_episode(fac, s, speed) for s in range(50)]
        print(f"speed {speed} {name}:",
              {k: round(float(np.mean([r[k] for r in res])), 2) for k in res[0]})
