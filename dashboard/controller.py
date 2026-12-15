"""Central controller: car data -> network state -> policy decision -> LED output, plus the event log.

Hardware access (serial, Wi-Fi) lives in sources.py / leds.py, the policies in policy.py and the radio
model in twin.py. This module only wires them together and builds the snapshot sent to the browser.
"""
import time
from collections import deque
from datetime import datetime

import numpy as np

import config as cfgmod
import env as handover_env
from leds import LedManager, LedError
from ns3_feed import Ns3Feed
from policy import ACTION_NAMES, DqnPolicy, ThresholdPolicy
from sources import DemoCarSource, SerialCarSource, HttpCarSource, make_car_source
from twin import RadioModel, TrackedEnv

ROAD_LEN = float(handover_env.ROAD_LEN)
CELLS = [float(x) for x in handover_env.CELLS]
APPROACH_M = 400.0
STATE_LABELS = ["serving = BS1", "serving = BS2", "serving = BS3",
                "RSRP BS1 (norm.)", "RSRP BS2 (norm.)", "RSRP BS3 (norm.)",
                "UE speed (norm.)", "load BS1", "load BS2", "load BS3", "target prepared"]
STATIONARY_MPS = 0.02


class ControllerError(Exception):
    pass


class Controller:
    def __init__(self, cfg=None):
        self.cfg = cfg or cfgmod.load()
        self.mode, self.running, self.finished = "demo", False, False
        self.events = deque(maxlen=500)
        self._pending = []                        # events not yet pushed to browsers
        self._seq = 0
        self._status_memo = {}

        self.dqn = DqnPolicy(self.cfg["model_path"])
        self.thr = ThresholdPolicy(self.cfg["baseline"]["hyst"], self.cfg["baseline"]["ttt"])
        self.policies = {"dqn": self.dqn, "threshold": self.thr}
        self.active = self.cfg["active_policy"] if self.policies[self.cfg["active_policy"]].available else "threshold"
        self.envs = {"dqn": TrackedEnv(seed=11), "threshold": TrackedEnv(seed=12)}
        self.radio = RadioModel(seed=13)

        self.car = make_car_source(self.cfg["serial_port"], self.cfg["baud"])
        self.demo_car = None
        self.leds = LedManager(self.cfg["base_stations"], on_status_change=self._on_led_device)
        self.ns3 = Ns3Feed(self.cfg["ns3_feed"])

        self._reset_run_state()
        self._benchmark_cache = (0.0, None)

    # ------------------------------------------------------------------ lifecycle
    def start_workers(self):
        self.car.start()
        self.leds.start()
        self.event("info", "Dashboard backend started", "system")
        if not self.dqn.available:
            self.event("warn", f"DQN not available: {self.dqn.reason}. Threshold baseline is the active policy.", "system")

    def shutdown(self):
        self.car.close()
        self.leds.close()

    def _reseed(self):
        for env, seed in ((self.envs["dqn"], 11), (self.envs["threshold"], 12), (self.radio._env, 13)):
            env.rng = np.random.default_rng(seed)
        for e in self.envs.values():
            e.clear()

    def _reset_run_state(self):
        self.history = deque(maxlen=400)
        self.t0 = None
        self.next_step = 0.0
        self.last = dict(action=0, q=None, reward=None, state=None, explanation="", target_pred=-1,
                         vpos=0.0, vspeed=0.0, rsrp=None, load=None, rsrp_source="", ho_done_at=0.0,
                         rlf=False, stationary=False, waiting_car=False)
        self.approached = set()
        self.run_id = getattr(self, "run_id", 0) + 1

    # ------------------------------------------------------------------ commands
    def start(self, mode):
        if mode not in ("demo", "live"):
            raise ControllerError("mode must be 'demo' or 'live'")
        if self.running:
            raise ControllerError("Simulation is already running.")
        if mode == "live":
            snap = self.car.snapshot()
            if not snap["connected"]:
                self.event("error", "Cannot start Live Hardware mode: car ESP32 is not sending data.", "system")
                raise ControllerError("Car ESP32 is not connected (no data). Use Demo mode, or check the USB cable / Wi-Fi address.")
            if snap.get("calibrated") is False:
                self.event("error", "Cannot start Live Hardware mode: car is not calibrated (COUNTS_PER_WHEEL_REV / WHEEL_DIAMETER_MM are 0 in the car sketch).", "system")
                raise ControllerError("Car is not calibrated. Set COUNTS_PER_WHEEL_REV and WHEEL_DIAMETER_MM in the car sketch, re-upload, then start Live mode.")
        self.mode = mode
        self.leds.set_manual_enabled(False, False)           # manual never coexists with a run
        for e in self.envs.values():
            e.clear()
        for p in self.policies.values():
            p.reset()
        self.radio.smooth = bool(mode == "demo" and self.cfg.get("smooth_demo"))
        if mode == "demo" and self.cfg.get("repeatable_demo"):
            self._reseed()                                    # same seeds as at dashboard start -> same demo every time
        self.radio.reset()
        self._reset_run_state()
        if mode == "demo":
            self.demo_car = DemoCarSource(self.cfg["track_length_m"], self.cfg["time_scale"])
        else:
            self.demo_car = None
            self.car.zero()                                   # position 0 = where the car is now (at BS1 end)
        self.running, self.finished = True, False
        self.t0 = time.time()
        self.next_step = self.t0
        self.leds.set_output_enabled(mode == "live")
        label = ("Demo (synthetic data, smooth signal)" if self.radio.smooth else "Demo (synthetic data)") if mode == "demo" else "Live Hardware"
        self.event("success", f"Simulation started: {label}; active policy {self.policies[self.active].label}", "system")
        self.event("info", "UE connected to BS1", "controller")
        self._publish_leds()

    def stop(self, reason="Simulation stopped"):
        if not self.running:
            return
        self.running = False
        self.leds.set_auto(["off"] * 3)
        self.leds.set_output_enabled(False)
        self.event("info", reason, "system")

    def reset(self):
        if self.running:
            raise ControllerError("Stop the simulation before resetting.")
        for e in self.envs.values():
            e.clear()
        self.radio.reset()
        self._reset_run_state()
        self.demo_car = None
        self.finished = False
        self.event("info", "State reset", "system")

    def set_policy(self, name):
        if self.running:
            raise ControllerError("Stop the simulation before changing the active policy.")
        if name not in self.policies:
            raise ControllerError("unknown policy")
        if not self.policies[name].available:
            raise ControllerError(f"{name} unavailable: {self.policies[name].reason}")
        self.active = name
        self.cfg["active_policy"] = name
        cfgmod.save(self.cfg)
        self.event("info", f"Active policy set to {self.policies[name].label}", "system")

    def update_config(self, data):
        if self.running:
            raise ControllerError("Stop the simulation before changing settings.")
        if "serial_port" in data or "baud" in data:
            self.cfg["serial_port"] = str(data.get("serial_port", self.cfg["serial_port"])).strip()
            self.cfg["baud"] = int(data.get("baud", self.cfg["baud"]))
            want_wifi = HttpCarSource.is_wifi_address(self.cfg["serial_port"])
            if want_wifi != isinstance(self.car, HttpCarSource):      # USB <-> Wi-Fi: swap the source
                self.car.close()
                self.car = make_car_source(self.cfg["serial_port"], self.cfg["baud"])
                self.car.start()
            else:
                self.car.reconfigure(self.cfg["serial_port"], self.cfg["baud"])
        if "hosts" in data:
            hosts = data["hosts"]
            if not isinstance(hosts, list) or len(hosts) != 3:
                raise ControllerError("hosts must be a list of 3 addresses")
            for st, h in zip(self.cfg["base_stations"], hosts):
                h = str(h).strip()
                if any(c in h for c in "/?# \\"):
                    raise ControllerError("base-station address must be a bare host or IP, e.g. 192.168.1.50")
                st["host"] = h
            self.leds.set_hosts([s["host"] for s in self.cfg["base_stations"]])
        if "smooth_demo" in data:
            self.cfg["smooth_demo"] = bool(data["smooth_demo"])
        if "repeatable_demo" in data:
            self.cfg["repeatable_demo"] = bool(data["repeatable_demo"])
        cfgmod.save(self.cfg)
        self.event("info", "Settings updated", "system")

    def led_manual_mode(self, enabled):
        try:
            self.leds.set_manual_enabled(bool(enabled), self.running)
        except LedError as exc:
            raise ControllerError(str(exc))
        self.event("info", "Manual LED test mode " + ("ON: automatic LED output paused" if enabled else "OFF"), "leds")

    def led_manual(self, index, state):
        try:
            self.leds.set_manual(int(index), state)
        except LedError as exc:
            raise ControllerError(str(exc))

    def zero_car(self):
        self.car.zero()
        self.event("info", "Car position zeroed", "car")

    # ------------------------------------------------------------------ events
    def event(self, level, text, source="controller"):
        ev = dict(id=self._seq, ts=time.time(), time=datetime.now().strftime("%H:%M:%S"),
                  level=level, text=text, source=source)
        self._seq += 1
        self.events.append(ev)
        self._pending.append(ev)

    def drain_events(self):
        out, self._pending = self._pending, []
        return out

    def _on_led_device(self, index, name, online, error):
        if online:
            self.event("success", f"{name} LED controller connected", "leds")
        else:
            self.event("error", f"{name} LED controller disconnected ({error})", "leds")

    def _note(self, key, value, up_text, down_text, source):
        prev = self._status_memo.get(key)
        self._status_memo[key] = value
        if prev is not None and prev != value:
            self.event("success" if value else "error", up_text if value else down_text, source)

    # ------------------------------------------------------------------ main tick
    def tick(self, now=None):
        now = time.time() if now is None else now
        self.ns3.poll()
        car = self._car_snapshot(now)
        self._note("car", self.car.snapshot(now)["connected"],
                   "Car ESP32 connected", "Car ESP32 disconnected (no data)", "car")
        if not self.running:
            return
        if self.mode == "live" and not car["connected"]:
            self.last["waiting_car"] = True
            return
        self.last["waiting_car"] = False
        step_dt = 1.0 / float(self.cfg["time_scale"])
        guard = 0
        while now >= self.next_step and self.running and guard < 3:
            self._decision_step(car, now)
            self.next_step += step_dt
            guard += 1
        if now - self.next_step > 1.0:                        # fell far behind: drop the backlog
            self.next_step = now

    def _car_snapshot(self, now):
        if self.mode == "demo" and self.demo_car is not None:      # keep showing the demo car after the run ends
            return self.demo_car.snapshot(now, running=self.running)
        return self.car.snapshot(now)

    def _virtual(self, car):
        scale = ROAD_LEN / float(self.cfg["track_length_m"])
        vpos = min(ROAD_LEN, max(0.0, car.get("distance_m", 0.0) * scale))
        vspeed = max(0.0, car.get("speed_mps", 0.0) * scale / float(self.cfg["time_scale"]))
        return vpos, vspeed

    def _radio(self, vpos):
        rsrp, load = self.radio.sample(vpos)
        src_r = src_l = "estimated (Python path-loss model)"
        if self.cfg.get("use_ns3_when_available") and not self.radio.smooth:   # guided demo: signal follows the car, not the replay clock
            n_r, n_l = self.ns3.current("rsrp_dbm"), self.ns3.current("cell_load_pct")
            if isinstance(n_r, list) and len(n_r) == 3:
                rsrp, src_r = np.array(n_r, dtype=float), "simulated (ns-3 / 5G-LENA)"
            if isinstance(n_l, list) and len(n_l) == 3:
                load, src_l = np.clip(np.array(n_l, dtype=float) / 100.0, 0, 1), "simulated (ns-3 / 5G-LENA)"
        return rsrp, load, src_r, src_l

    def _decision_step(self, car, now):
        vpos, vspeed = self._virtual(car)
        stationary = (car.get("speed_mps", 0.0) < STATIONARY_MPS) and vpos < ROAD_LEN
        self.last["stationary"] = stationary
        if stationary:                                        # no motion -> no time passes for the twin
            return
        rsrp, load, src_r, src_l = self._radio(vpos)
        active = self.envs[self.active]
        self._announce_approach(vpos, active)
        results = {}
        for name, env in self.envs.items():
            if not self.policies[name].available:             # never run (or show) a policy that is not loaded
                continue
            action, q = self.policies[name].decide(env)
            prev_serving = env.serving
            state_before = env.state().copy()
            reward_i, info = env.advance(action, vpos, vspeed, rsrp, load)
            results[name] = (action, q, reward_i, info, prev_serving, state_before)
        action, q, reward, info, prev_serving, state_before = results[self.active]
        self._log_active(info, action, prev_serving, active, rsrp)
        if info["ho"]:
            self.last["ho_done_at"] = now
        L = self.last
        L.update(action=action, q=q, reward=reward, state=[float(x) for x in state_before],
                 vpos=vpos, vspeed=vspeed, rsrp=[float(x) for x in rsrp], load=[float(x) for x in load],
                 rsrp_source=src_r, load_source=src_l, rlf=bool(info["rlf"]),
                 target_pred=active.prepared if active.prepared >= 0 else active.best_neighbour(),
                 explanation=self._explain(active, action, prev_serving, rsrp))
        t = now - self.t0
        self.history.append(dict(t=round(t, 2), rsrp=L["rsrp"], load=[round(x * 100, 1) for x in L["load"]],
                                 serving=active.serving, action=action, pos=round(float(vpos), 1),
                                 srv_rsrp=float(rsrp[active.serving]), ho=info["ho"], rlf=info["rlf"]))
        self._publish_leds()
        if vpos >= ROAD_LEN:
            self.finished = True
            self.event("success", "Run complete: UE reached the end of the road", "controller")
            self.stop("Simulation finished")

    def _announce_approach(self, vpos, env):
        for c, x in enumerate(CELLS):
            if c != env.serving and c not in self.approached and 0 < x - vpos <= APPROACH_M:
                self.approached.add(c)
                self.event("info", f"UE approaching BS{c + 1} (about {x - vpos:.0f} m of road away)", "controller")

    def _log_active(self, info, action, prev_serving, env, rsrp):
        if action == 1 and info["prepared_changed"]:
            self.event("info", f"{self.policies[self.active].label} selected BS{env.prepared + 1} as target", "decision")
            self.event("info", f"Pre-connect preparation initiated towards BS{env.prepared + 1}", "decision")
        if info["ho"]:
            kind = "prepared" if not info["unprepared"] else "UNPREPARED (no pre-connect)"
            self.event("warn" if info["unprepared"] else "success",
                       f"Handover completed to BS{env.serving + 1} [{kind}]", "handover")
            self.event("info", f"Released BS{prev_serving + 1}", "handover")
        if info["pingpong"]:
            self.event("warn", f"Ping-pong handover detected (back to BS{env.serving + 1})", "handover")
        if info["rlf"]:
            if not self._status_memo.get("rlf"):
                self.event("error", f"Radio-link failure on BS{env.serving + 1} (RSRP {rsrp[env.serving]:.1f} dBm < {handover_env.RLF_DBM:.0f} dBm)", "radio")
        elif self._status_memo.get("rlf"):
            self.event("success", "Radio link recovered", "radio")
        self._status_memo["rlf"] = bool(info["rlf"])

    @staticmethod
    def _explain(env, action, prev_serving, rsrp):
        s = env.serving if action != 2 else prev_serving
        nb = int(np.argmax(np.where(np.arange(3) == s, -np.inf, rsrp)))
        txt = (f"Inputs at decision time: serving BS{s + 1} at {rsrp[s]:.1f} dBm; strongest neighbour BS{nb + 1} "
               f"at {rsrp[nb]:.1f} dBm ({rsrp[nb] - rsrp[s]:+.1f} dB).")
        return txt + " (Description of the inputs only. The network does not output a reason.)"

    def _publish_leds(self):
        env = self.envs[self.active]
        states = ["off"] * 3
        states[env.serving] = "on"
        if env.prepared >= 0 and env.prepared != env.serving:
            states[env.prepared] = "blink"
        self.leds.set_auto(states)

    # ------------------------------------------------------------------ snapshot for the browser
    def _benchmark(self):
        t, data = self._benchmark_cache
        if time.time() - t > 5:
            import json, os
            data = None
            p = self.cfg["benchmark_file"]
            if os.path.exists(p):
                try:
                    with open(p) as f:
                        data = json.load(f)
                except (OSError, ValueError):
                    data = None
            self._benchmark_cache = (time.time(), data)
        return data

    def snapshot(self, now=None):
        now = time.time() if now is None else now
        car = self._car_snapshot(now)                               # what the UE panel shows (demo car in demo mode)
        real = self.car.snapshot(now)                               # the real ESP32 link, never the demo car
        env = self.envs[self.active]
        target = env.prepared if self.running else -1               # no pre-connect target once the run is over
        L = self.last
        ns3_status = self.ns3.status()
        led = self.leds.snapshot()
        if self.running and self.mode == "demo":
            commanded = [("on" if i == env.serving else "blink" if i == target else "off") for i in range(3)]
        else:
            commanded = [r["commanded"] for r in led["stations"]]
        ho_state = self._ho_state(env, now)
        bs = []
        for i, row in enumerate(led["stations"]):
            role = "SERVING" if i == env.serving else "TARGET" if i == target else "IDLE"
            virtual = self.running and self.mode == "demo"
            bs.append(dict(name=row["name"], host=row["host"], configured=row["configured"],
                           online=row["online"], virtual=virtual, error=row["error"], rssi=row["rssi"],
                           led_commanded=commanded[i], led_reported=row["reported"], role=role,
                           rsrp=None if L["rsrp"] is None else round(L["rsrp"][i], 1),
                           load_pct=None if L["load"] is None else round(L["load"][i] * 100, 1)))
        mode_label = "DEMO: synthetic data" if self.mode == "demo" else "LIVE HARDWARE"
        dqn_status = dict(state="ready" if self.dqn.available else "unavailable", detail=self.dqn.reason)
        dist = car.get("distance_m")
        return dict(
            type="state", ts=now, run_id=self.run_id, mode=self.mode, mode_label=mode_label,
            running=self.running, finished=self.finished, stationary=L["stationary"], waiting_car=L["waiting_car"],
            elapsed_s=None if self.t0 is None else (now - self.t0 if self.running else None),
            system=dict(backend="online", car=dict(connected=real["connected"], kind=real["kind"], label=real["label"],
                        port=real["port"], error=real.get("error", ""), age_s=real.get("last_rx_age_s")),
                        ns3=ns3_status, dqn=dqn_status, active_policy=self.active,
                        policies={k: dict(label=p.label, available=p.available, detail=p.reason) for k, p in self.policies.items()}),
            ue=dict(distance_cm=None if dist is None else round(dist * 100, 1),
                    speed_cm_s=None if car.get("speed_mps") is None else round(car["speed_mps"] * 100, 1),
                    virtual_pos_m=round(L["vpos"], 1), virtual_speed_mps=round(L["vspeed"], 1),
                    progress=min(1.0, L["vpos"] / ROAD_LEN), source=car["label"], source_kind=car["kind"]),
            serving=env.serving, target=target, ho_state=ho_state,
            counts=dict(env.totals),
            radio=dict(rsrp=L["rsrp"], rsrp_source=L.get("rsrp_source") or None, load=None if L["load"] is None else [round(x * 100, 1) for x in L["load"]],
                       load_source=L.get("load_source") or None, ns3=self._ns3_latest()),
            decision=dict(policy=self.active, policy_label=self.policies[self.active].label,
                          action=L["action"], action_name=ACTION_NAMES[L["action"]], q_values=L["q"],
                          reward=None if L["reward"] is None else round(L["reward"], 3),
                          cum_reward=round(env.cum_reward, 2), state_vector=L["state"], state_labels=STATE_LABELS,
                          target_pred=L["target_pred"], explanation=L["explanation"],
                          reward_note="Reward from the training reward function (model-based), not a network measurement."),
            bs=bs, led=dict(manual=led["manual_enabled"], auto_paused=led["auto_paused"], transmitting=self.leds.transmitting()),
            compare=dict(live={k: dict(e.totals, reward=round(e.cum_reward, 2)) for k, e in self.envs.items() if self.policies[k].available},
                         benchmark=self._benchmark()),
            seq=len(self.history),
            point=self.history[-1] if self.history else None,
        )

    def _ho_state(self, env, now):
        if not self.running and not self.finished:
            return "IDLE"
        if self.finished:
            return "RUN COMPLETE"
        if self.last["waiting_car"]:
            return "WAITING FOR CAR"
        if self.last["stationary"]:
            return "UE STATIONARY"
        if self.last["rlf"]:
            return "RADIO-LINK FAILURE"
        if env.prepared >= 0:
            return f"PREPARING BS{env.prepared + 1}"
        if now - self.last["ho_done_at"] < 2.0 and self.last["ho_done_at"]:
            return "HANDOVER COMPLETE"
        return "CONNECTED"

    def _ns3_latest(self):
        latest = self.ns3.latest if self.ns3.status()["state"] == "live" else {}
        out = {k: latest.get(k) for k in ("rsrq_db", "sinr_db", "throughput_mbps", "packet_loss_pct", "interruption_ms")}
        out["t"] = latest.get("t")                    # ns-3 simulation time of the latest record
        out["interruption_seq"] = self.ns3.event_seq  # increases once per measured handover
        return out

    def hello(self):
        return dict(type="hello", events=list(self.events)[-200:], history=list(self.history),
                    config=dict(serial_port=self.cfg["serial_port"], baud=self.cfg["baud"],
                                hosts=[s["host"] for s in self.cfg["base_stations"]],
                                track_length_m=self.cfg["track_length_m"], time_scale=self.cfg["time_scale"],
                                road_len=ROAD_LEN, cells=CELLS, rlf_dbm=float(handover_env.RLF_DBM),
                                baseline=self.cfg["baseline"], repeatable_demo=bool(self.cfg.get("repeatable_demo")), smooth_demo=bool(self.cfg.get("smooth_demo"))))
