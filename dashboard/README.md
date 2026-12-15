# 5G AI Handover Dashboard

Live dashboard for the "Pre-Connect Handover Management Using DQN" project. It reuses your existing
`env.py` (radio model + threshold baseline) and `dqn.pt` (trained DQN). Nothing in your project is modified.

## Run it (WSL Ubuntu)
```bash
# put this folder next to env.py and dqn.pt, i.e. ~/dqn/dashboard
cd ~/dqn && source ~/dqn-env/bin/activate
pip install pyserial          # only needed for Live Hardware mode
python3 dashboard/server.py   # then open http://localhost:8000
```
Press **Start simulation** in **Demo** mode: it works with no hardware. The server uses only the Python
standard library (plus optional pyserial / torch), so there is nothing else to install.

## Architecture
```
car ESP32 --USB serial--> sources.py --\
ns-3 / 5G-LENA --jsonl--> ns3_feed.py --+--> controller.py (twin.py + policy.py) --WebSocket--> static/ (browser)
                                        \--> leds.py --Wi-Fi HTTP--> 3 base-station ESP32s (LEDs)
```
| File | Role |
|---|---|
| `server.py` | HTTP + WebSocket server, JSON API |
| `controller.py` | Wires car data, radio state, policies, LEDs, event log |
| `sources.py` | Real serial car source and the synthetic demo car |
| `policy.py`, `twin.py` | DQN / threshold policies; HandoverEnv driven by external position |
| `leds.py` | LED commands to the base-station ESP32s, manual/auto arbitration, reconnection |
| `ns3_feed.py` | Interface for ns-3 output (pending until you write the file) |
| `export_results.py` | Offline benchmark -> `results/benchmark.json` (shown in the comparison panel) |
| `firmware/` | `car_encoder` and `bs_led_controller` Arduino sketches |
| `tests/` | `python3 dashboard/tests/test_controller.py` and `test_leds.py` (no hardware needed) |

## Modes
- **Demo**: synthetic car, Python-model RSRP/load, virtual LEDs. No hardware commands are sent.
- **Live Hardware**: real encoder data from the car ESP32 and real LED commands. Start is refused if the car is not sending data.
If the car stops sending data mid-run, decisions pause and the banner says so. Nothing is filled in.

## What is real and what is not
| Value | Source shown on the dashboard |
|---|---|
| Position, speed | Measured (car encoder) in Live, synthetic in Demo |
| RSRP, cell load | **Estimated** by the Python path-loss model; replaced by **simulated** values when the ns-3 feed is live |
| RSRQ, serving-cell SINR, throughput, packet loss, interruption time | Only from the ns-3 feed; otherwise "Waiting for data" |
| Q-values | The DQN's actual outputs (none for the threshold baseline) |
| Reward | The training reward function applied to the model state, not a network measurement |
| "Decision explanation" | Describes the inputs only; the network gives no reason |
"Unnecessary handovers" are not measured (the model has no ground truth for it). Ping-pong and unprepared handovers are.

## Mapping the car to the model
The DQN was trained on an 1800 m road at 8 to 30 m/s, one decision per model second. `config.json` (created when you save
Settings) holds `track_length_m` (default 3.0) and `time_scale` (default 7.5). Car position is scaled onto the 1800 m road and
speed is scaled by `(1800 / track_length_m) / time_scale`. With the defaults, 0.25 m/s on the track is 20 m/s in the model.
Pick values so your car's real speed lands inside 8 to 30 m/s. While the car is stationary, no decisions are made.

## Hardware setup
1. **Car ESP32**: flash `firmware/car_encoder` (same output format as your encoder test). The dashboard zeroes the position at Start.
2. **Base stations**: flash `firmware/bs_led_controller` to each board, setting Wi-Fi name/password and `BS_NAME`. Read each IP from the
   Serial Monitor, enter the three addresses in **Settings**. LED on = serving, blinking = target, off = inactive. The LED switches off by
   itself 5 s after the dashboard stops sending commands.
3. **Serial port in WSL2**: WSL2 cannot see COM ports directly. In an admin PowerShell: `winget install usbipd`, `usbipd list`,
   `usbipd bind --busid <ID>`, `usbipd attach --wsl --busid <ID>`; then in Ubuntu `ls /dev/ttyUSB*` (or `/dev/ttyACM*`) and
   `sudo usermod -aG dialout $USER` (restart WSL). Enter that port in Settings. Alternative: run the dashboard with Windows Python (port `COM3`).
4. The laptop and the three ESP32s must be on the same Wi-Fi network.

## ns-3 / 5G-LENA (pending)
Write JSON lines to `dashboard/ns3_out/metrics.jsonl`, for example
`{"t": 12.5, "rsrp_dbm": [-84.1, -97.3, -110.2], "rsrq_db": [-9, -12, -17], "sinr_db": 18, "cell_load_pct": [42, 61, 20], "throughput_mbps": 87.2, "packet_loss_pct": 0.4, "interruption_ms": 31}`.
All fields are optional. When `rsrp_dbm` / `cell_load_pct` are live they feed the DQN state instead of the Python estimates.
You still need an ns-3 scenario whose UE position follows the car; that part does not exist yet.

## Offline benchmark
`python3 dashboard/export_results.py` runs the threshold baselines and the DQN on seeds 0 to 49 at 5 to 40 m/s and fills the benchmark table.
