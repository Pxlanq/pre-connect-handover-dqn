"""Controller tests that run without hardware, torch or a browser:  python3 dashboard/tests/test_controller.py"""
import json, os, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE)); sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
import controller as C
from sources import SerialCarSource


def make():
    cfg = C.cfgmod.load()
    cfg["ns3_feed"] = os.path.join(tempfile.mkdtemp(), "m.jsonl")
    cfg["active_policy"] = "threshold"
    return C.Controller(cfg)


def run_demo(ctl, seconds=40):
    ctl.start("demo")
    t = time.time()
    # time-warp: feed `now` ahead so a full drive completes quickly
    for i in range(int(seconds * 40)):
        t += 0.025
        ctl.tick(t)
        if not ctl.running:
            break
    return t


def test_demo_full_drive():
    ctl = make()
    run_demo(ctl)
    snap = ctl.snapshot()
    assert ctl.finished, "demo drive should reach the end of the road"
    assert snap["counts"]["ho"] >= 2, snap["counts"]
    assert snap["counts"]["unprepared"] >= 0
    texts = [e["text"] for e in ctl.events]
    assert any("Handover completed to BS2" in t for t in texts), texts
    assert any("Handover completed to BS3" in t for t in texts), texts
    assert any("approaching BS2" in t for t in texts)
    json.dumps(snap)                                    # must be JSON serialisable
    assert snap["radio"]["rsrp_source"].startswith("estimated")
    assert snap["decision"]["q_values"] is None         # threshold has no Q-values; never invented
    assert snap["ue"]["source_kind"] == "synthetic"
    assert snap["system"]["car"]["connected"] is False and snap["system"]["car"]["kind"] == "measured", \
        "the demo car must never be reported as the real ESP32"
    print("demo drive ok:", snap["counts"], "events:", len(texts))


def test_live_requires_car():
    ctl = make()
    try:
        ctl.start("live")
        assert False, "live start must fail without a car"
    except C.ControllerError as e:
        assert "not connected" in str(e)
    assert not ctl.running
    print("live refused without car ok")


def test_live_with_fake_serial():
    ctl = make()
    car = ctl.car
    car._open = True
    def feed(dist, speed):
        car._latest = dict(t_ms=0, counts=0, distance_m=dist, speed_mps=speed); car._rx_time = time.time()
    feed(0.0, 0.25)
    ctl.start("live")
    now = time.time()
    dist = 0.0
    for i in range(1200):
        now += 0.025; dist += 0.25 * 0.025
        car._latest = dict(t_ms=0, counts=0, distance_m=dist, speed_mps=0.25); car._rx_time = now
        ctl.tick(now)
        if not ctl.running: break
    s = ctl.snapshot(now)
    assert ctl.finished and s["ue"]["source_kind"] in ("measured",), s["ue"]
    assert s["counts"]["ho"] >= 2
    print("live (fake serial) ok:", s["counts"], s["ue"]["virtual_pos_m"])


def test_live_disconnect_pauses():
    ctl = make()
    car = ctl.car; car._open = True
    now = time.time()
    car._latest = dict(t_ms=0, counts=0, distance_m=0.0, speed_mps=0.25); car._rx_time = now
    ctl.start("live")
    now += 5                                            # car silent for 5 s
    ctl.tick(now)
    s = ctl.snapshot(now)
    assert s["waiting_car"] and s["ho_state"] == "WAITING FOR CAR", s["ho_state"]
    assert ctl.envs["threshold"].totals["steps"] == 0   # nothing invented while disconnected
    print("disconnect pauses ok")


def test_manual_led_rules():
    ctl = make()
    ctl.led_manual_mode(True)
    ctl.led_manual(0, "blink")
    assert ctl.leds.effective()[0] == "blink"
    ctl.start("demo")                                   # starting a run turns manual off
    assert not ctl.leds.manual_enabled
    try:
        ctl.led_manual_mode(True); assert False
    except C.ControllerError:
        pass
    try:
        ctl.led_manual(0, "on"); assert False
    except C.ControllerError:
        pass
    print("manual/auto arbitration ok")


def test_ns3_feed():
    ctl = make()
    assert ctl.ns3.status()["state"] == "pending"
    with open(ctl.cfg["ns3_feed"], "w") as f:
        f.write(json.dumps({"t": 1, "rsrp_dbm": [-80, -95, -110], "throughput_mbps": 55.5}) + "\n")
        f.write("not json\n")
    ctl.ns3.poll()
    assert ctl.ns3.status()["state"] == "live" and ctl.ns3.parse_errors == 1
    rsrp, load, sr, sl = ctl._radio(100)
    assert sr.startswith("simulated") and list(rsrp) == [-80, -95, -110] and sl.startswith("estimated")
    assert ctl.snapshot()["radio"]["ns3"]["throughput_mbps"] == 55.5
    assert ctl.snapshot()["radio"]["ns3"]["sinr_db"] is None     # absent -> stays None, not invented
    print("ns-3 feed ok")


class FakeDqn:
    """Stands in for the trained network so the Q-value / two-policy path can be tested without torch."""
    name, label, available, reason = "dqn", "DQN", True, "fake model for tests"
    def reset(self): pass
    def decide(self, env):
        a = 1 if env.prepared < 0 and env.rsrp[env.best_neighbour()] > env.rsrp[env.serving] - 6 else (2 if env.rsrp[env.best_neighbour()] > env.rsrp[env.serving] else 0)
        q = [0.0, 0.0, 0.0]; q[a] = 1.5
        return a, q


def test_two_policies_and_qvalues():
    ctl = make()
    ctl.policies["dqn"] = FakeDqn(); ctl.active = "dqn"
    run_demo(ctl)
    s = ctl.snapshot()
    assert s["decision"]["q_values"] is not None and len(s["decision"]["q_values"]) == 3
    assert set(s["compare"]["live"]) == {"dqn", "threshold"}
    assert s["counts"] == {k: s["compare"]["live"]["dqn"][k] for k in s["counts"]}
    texts = [e["text"] for e in ctl.events]
    assert any("selected BS2 as target" in t for t in texts) and any("[prepared]" in t for t in texts), texts
    states = [e.state() for e in ctl.envs.values()]
    print("two policies + q-values ok:", s["compare"]["live"])


def test_unavailable_policy_is_not_simulated():
    cfg = C.cfgmod.load()
    cfg["ns3_feed"] = os.path.join(tempfile.mkdtemp(), "m.jsonl")
    cfg["model_path"] = "/nonexistent/dqn.pt"             # force the DQN to be unavailable
    cfg["active_policy"] = "threshold"
    ctl = C.Controller(cfg)
    assert not ctl.dqn.available
    run_demo(ctl)
    assert list(ctl.snapshot()["compare"]["live"]) == ["threshold"]
    assert ctl.envs["dqn"].totals["steps"] == 0
    print("unavailable policy never invented ok")


def test_serial_parse():
    assert SerialCarSource.parse("100,5,0.10,0.2") == dict(t_ms=100, counts=5, distance_m=0.1, speed_mps=0.2)
    for bad in ("t_ms,counts,distance_m,speed_mps", "", "1,2,3", "a,b,c,d", "1,2,nan,4"):
        assert SerialCarSource.parse(bad) is None, bad
    print("serial parser ok")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ALL PASSED")
