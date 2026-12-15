# Pre-Connect Handover Management for 5G Networks Using DQN

A Deep Q-Network (DQN) decides, every second, whether a moving user should **stay**, **prepare** the strongest neighbouring cell, or **hand over**. The idea is to prepare the target cell before switching, so the switch itself is short and fewer handovers fail or ping-pong.

**Recorded demo (no install needed):** https://pre-connect-handover-dqn.vercel.app. It replays one recorded run: a synthetic car, model-generated radio values and the trained DQN's decisions. It is not live, and it uses no hardware and no ns-3 data.

## What is in this repository

| Path | What it is |
|---|---|
| `env.py` | Python road model: 1800 m road, three cells at 300, 900 and 1500 m, modelled RSRP and load, threshold baselines |
| `train_dqn.py` | DQN training (PyTorch) and a Python-model evaluation |
| `evaluate.py` | Evaluation script |
| `dqn.pt` | Trained weights (network 11 → 64 → 64 → 3, 5,123 parameters) |
| `ns3/handover-3gnb.cc` | Our ns-3 / 5G-LENA scenario: 3 gNBs, 1 moving UE |
| `dashboard/` | Web dashboard (Python standard library), firmware for the car and tower ESP32 boards, tests |
| `web/` | Static recorded demo (the page above). Rebuild with `dashboard/tools/record_demo.py` and `build_static.py` |

The ns-3 and 5G-LENA library code is **not** part of this repository. Only our own scenario file is. To use it, install ns-3.48 and 5G-LENA v5.1 separately and copy `ns3/handover-3gnb.cc` into `ns-3-dev/scratch/`.

## What is real and what is not

- The miniature car shows **mobility only**. It measures distance and speed from its wheel encoders. It does not transmit or measure any 5G signal.
- In Demo and Live modes, RSRP and cell load are **model-generated estimates**, unless they come from the ns-3 replay.
- The ns-3 data is a **replay of a finished run**, not a live co-simulation. Its handovers are **scripted at the cell midpoints** (600 m and 1200 m) with the no-operation handover algorithm.
- The DQN was **trained in the Python model** and only **evaluated** on the ns-3 radio data. It was not trained in ns-3.
- The "pre-connect" step is a software state used to study decision timing. It is not a real 5G connection and not the standardised conditional handover.
- The dashboard labels each value as measured, estimated, synthetic or ns-3 replay.

## How the DQN works

- **State (11 inputs):** serving cell (one-hot), scaled RSRP of each cell, speed, load of each cell, and a flag for whether a target is prepared.
- **Actions (3):** stay, prepare the strongest neighbour, hand over. The policy decides *when* to act; the target is always the strongest neighbour.
- **Reward:** a signal-quality term minus a load term, with penalties for preparing (-0.1), a prepared handover (-1), an unprepared handover (-3), ping-pong (extra -5) and link failure (-10).
- **Training settings:** 1500 episodes, gamma 0.95, Adam with learning rate 1e-3, batch size 64, replay buffer 50,000, epsilon from 1.0 to 0.05 (x0.995 per episode), target network updated every 200 steps, Huber loss. Standard DQN with a target network, not Double DQN.

## Results (single runs, indicative only)

DQN and two rule-based baselines were run over the same radio data from the ns-3 / 5G-LENA scenario. The table shows handovers / unprepared handovers / ping-pongs / seconds with the link failed.

| UE speed | DQN | Tuned threshold | A3 (3 dB, 3 s) |
|---|---|---|---|
| 10 m/s | 2 / 0 / 0 / 3 | 6 / 6 / 2 / 3 | 2 / 2 / 0 / 3 |
| 20 m/s | 2 / 0 / 0 / 0 | 2 / 2 / 0 / 0 | 2 / 2 / 0 / 0 |
| 30 m/s | 2 / 0 / 0 / 1 | 2 / 2 / 0 / 2 | 2 / 2 / 0 / 5 |

Please read these numbers with care:

- Each cell is **one run**. No statistical claim can be made, and the results do not show that the DQN is better than the baselines in general.
- The baselines never use the prepare action, so every baseline handover is unprepared by construction.
- The reduction from 6 to 2 handovers at 10 m/s is relative to the tuned threshold only. Against A3, both made 2.
- The DQN generalises poorly outside the speed range it was trained on (8 to 30 m/s).

## Run the dashboard

```bash
cd ~/dqn            # or the folder containing env.py, dqn.pt and dashboard/
python3 dashboard/server.py
```

Open http://localhost:8000, choose **Demo** and press **Start simulation**. Demo needs no hardware. **Guided demo** makes the car pass BS1, BS2 and BS3 in order. **Live Hardware** mode needs the car and tower ESP32 boards on the same 2.4 GHz Wi-Fi.

Wi-Fi name and password in `dashboard/firmware/*` are placeholders. Set your own before flashing. The IP addresses in `dashboard/config.json` are private addresses from our own hotspot; change them to match your boards.

### Show ns-3 data in the dashboard

```bash
# 1. Run the scenario (inside ns-3-dev, after copying the .cc file to scratch/)
./ns3 run "scratch/handover-3gnb --speed=20 --txPower=40 --prefix=ho3"

# 2. Convert and replay it (second terminal, while the dashboard is running)
python3 dashboard/tools/ns3_to_metrics.py ~/ns-3-dev/ho3 --loop
```

Use **Demo**, not Guided demo, to see the ns-3 values (Guided demo ignores them on purpose).

## Tests

```bash
python3 dashboard/tests/test_controller.py
python3 dashboard/tests/test_leds.py
python3 dashboard/tests/test_mixed.py
python3 dashboard/tests/test_tower.py
python3 dashboard/tests/test_wifi_car.py
```

## Hardware (car and towers)

- Car: ESP32, TB6612FNG driver, two N20 encoder motors, 11.1 V pack with BMS.
- Towers: three ESP32 boards, one LED each. On means serving, blinking means target being prepared, off means inactive.
- The 3 m track is scaled by 600 onto the 1800 m model road.

## References

- 3GPP TS 38.300 and TS 38.331.
- V. Mnih et al., "Human-level control through deep reinforcement learning", Nature 518, 2015.
- N. Patriciello et al., "An E2E simulator for 5G NR networks", Simulation Modelling Practice and Theory 96, 2019.
- ns-3 (https://www.nsnam.org/) and 5G-LENA (https://cttc-lena.gitlab.io/nr/html/).
