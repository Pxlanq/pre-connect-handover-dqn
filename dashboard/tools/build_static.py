#!/usr/bin/env python3
"""Build the static, server-free recorded demo in ../web from dashboard/static.
The live dashboard is not modified. Run record_demo.py first (it writes web/recorded.json).
"""
import os, re, shutil, sys
HERE = os.path.dirname(os.path.abspath(__file__))
DASH = os.path.dirname(HERE)
WEB = os.path.join(os.path.dirname(DASH), "web")
SRC = os.path.join(DASH, "static")
os.makedirs(WEB, exist_ok=True)
for f in ("charts.js", "style.css"):
    shutil.copy(os.path.join(SRC, f), os.path.join(WEB, f))

js = open(os.path.join(SRC, "app.js")).read()
a = js.index("  /* ------------------------------------------------------------ transport */")
b = js.index("  function ingest(s) {")
transport = r"""  /* ------------------------------------------------------------ transport (recorded demo: no server) */
  let REC = null, timer = null, fk = 0, ei = 0;
  function connect() {
    fetch('recorded.json').then((r) => r.json()).then((rec) => {
      REC = rec; S.hello = rec.hello; S.hist = []; S.events = []; S.online = true; ingest(rec.idle); render();
    }).catch(() => { S.online = false; render(); });
  }
  function stopTimer() { if (timer) { clearInterval(timer); timer = null; } }
  function play() {
    stopTimer(); S.hist = []; S.runId = null; S.events = []; S.ns3h = {}; S.hoEvents = []; S.logSig = ''; S.clearedId = -1; fk = 0; ei = 0;
    timer = setInterval(() => {
      if (fk >= REC.frames.length) { stopTimer(); return; }
      const f = REC.frames[fk++];
      while (ei < REC.events.length && REC.events[ei].at <= f.ts) S.events.push(REC.events[ei++].event);
      ingest(f); renderLog();
    }, 200);
  }
"""
js = js[:a] + transport + js[b:]
a = js.index("  async function api(path, body) {")
b = js.index("  function toast(msg, ok) {")
api = r"""  async function api(path, body) {
    if (!REC) return false;
    if (path === '/api/start') {
      if (body && body.mode === 'live') { toast('Live Hardware needs the real car. This page replays a recorded demo.'); return false; }
      play(); return true;
    }
    if (path === '/api/stop') { stopTimer(); if (S.snap) ingest(Object.assign({}, S.snap, { running: false })); return true; }
    toast('Not available in the recorded demo'); return false;
  }
"""
js = js[:a] + api + js[b:]
js = js.replace("h += pill(!s ? 'idle' : car.connected ? 'ok' : 'bad', 'Car ESP32', !s ? '-' : car.connected ? 'Connected' : 'Disconnected');", "h += pill('idle', 'Car', 'Synthetic');")
js = js.replace("h += pill(ns3 ? nm[ns3.state][0] : 'idle', '5G simulation', ns3 ? 'ns-3 ' + nm[ns3.state][1] : '-');", "h += pill('idle', '5G radio', 'Model estimates');")
js = js.replace("'System', S.online ? 'Online' : 'Offline');", "'Recorded demo', S.online ? 'Ready' : 'Not loaded');")
open(os.path.join(WEB, "app.js"), "w").write(js)

html = open(os.path.join(SRC, "index.html")).read()
html = html.replace("<title>5G Handover Console</title>", "<title>Pre-connect 5G handover with a DQN: recorded demo</title>")
note = ('<div class="demo-note"><b>Recorded demo.</b> This page replays one real Guided-demo run of the project: '
        'a synthetic car, model-generated (estimated) radio values and the trained DQN\'s decisions. '
        'It is not live, there is no hardware and no ns-3 data here, and it is a single run for illustration.</div>\n')
html = html.replace('<div id="banner" class="banner" hidden></div>', note + '<div id="banner" class="banner" hidden></div>')
open(os.path.join(WEB, "index.html"), "w").write(html)

css = open(os.path.join(WEB, "style.css")).read()
css += """
.demo-note{margin:0;padding:8px 18px;font-size:13px;line-height:1.4;background:#0e2a3a;color:#cfe9ee;border-bottom:1px solid #1d4660}
#btnSettings,#btnZero{display:none}
"""
open(os.path.join(WEB, "style.css"), "w").write(css)
print("built", WEB)
