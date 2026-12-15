(() => {
  'use strict';
  const $ = (s, r = document) => r.querySelector(s);
  const esc = Charts.esc;
  const BS_COL = ['#338ced', '#e76624', '#00a888'];
  const ROLE_COL = { SERVING: '#3ddc97', TARGET: '#ffc02e', IDLE: '#6b665d' };
  const S = { snap: null, hello: null, online: false, hist: [], runId: null, ns3h: {}, ns3tPrev: null, hoEvents: [], hoSeq: null, ns3lastTs: 0,
              events: [], clearedId: -1, mode: 'demo', logSig: '', carP: 0, hoToastUntil: 0 };

  /* ------------------------------------------------------------ transport (recorded demo: no server) */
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
  function ingest(s) {
    if (S.runId !== null && s.run_id !== S.runId) S.hist = [];
    S.runId = s.run_id;
    const p = s.point, last = S.hist[S.hist.length - 1];
    if (p && (!last || p.t !== last.t)) { S.hist.push(p); if (S.hist.length > 400) S.hist.shift(); }
    const n = s.radio && s.radio.ns3;
    if (n && n.t != null && s.ts - S.ns3lastTs > 0.19) {
      if (S.ns3tPrev !== null && n.t < S.ns3tPrev - 1e-6) { S.ns3h = {}; S.hoEvents = []; }   // playback restarted
      S.ns3tPrev = n.t;
      for (const k of Object.keys(n)) {
        if (k === 't' || k === 'interruption_seq' || k === 'interruption_ms' || n[k] == null) continue;
        (S.ns3h[k] = S.ns3h[k] || []).push([n.t, n[k]]);
        if (S.ns3h[k].length > 300) S.ns3h[k].shift();
      }
      if (n.interruption_ms != null && n.interruption_seq !== S.hoSeq) {           // one point per measured handover
        S.hoSeq = n.interruption_seq; S.hoEvents.push([n.t, n.interruption_ms]);
      }
      S.ns3lastTs = s.ts;
    }
    S.snap = s;
    if (s.running) S.mode = s.mode;
    render();
  }
  async function api(path, body) {
    if (!REC) return false;
    if (path === '/api/start') {
      if (body && body.mode === 'live') { toast('Live Hardware needs the real car. This page replays a recorded demo.'); return false; }
      play(); return true;
    }
    if (path === '/api/stop') { stopTimer(); if (S.snap) ingest(Object.assign({}, S.snap, { running: false })); return true; }
    toast('Not available in the recorded demo'); return false;
  }
  function toast(msg, ok) {
    const t = document.createElement('div'); t.className = 'toast' + (ok ? ' ok' : ''); t.textContent = msg;
    $('#toasts').appendChild(t); setTimeout(() => t.remove(), 5200);
  }

  /* ------------------------------------------------------------ small helpers */
  const WAIT = '<span class="dim">Waiting for data</span>';
  const bsn = (i) => (i == null || i < 0 ? '-' : `BS${i + 1}`);
  const num = (v, d = 1) => (v == null || !isFinite(v) ? null : Number(v).toFixed(d));
  const setHTML = (el, h) => { if (el.__h !== h) { el.__h = h; el.innerHTML = h; } };
  function srcTag(src) {
    if (!src) return '<span class="tag wait">waiting</span>';
    if (src.includes('ns-3')) return `<span class="tag sim" title="${esc(src)}: ns-3 / 5G-LENA output played back from a finished run">ns-3 replay</span>`;
    const k = src.startsWith('simulated') ? 'sim' : src.startsWith('estimated') ? 'est' : src.startsWith('measured') ? 'meas' : 'syn';
    return `<span class="tag ${k}" title="${esc(src)}">${esc(src.split(' ')[0])}</span>`;
  }

  /* ------------------------------------------------------------ top bar */
  function pill(cls, label, value, sub) {
    return `<span class="pill ${cls}"><i></i><span>${esc(label)} <b>${esc(value)}</b>${sub ? ` <small>${esc(sub)}</small>` : ''}</span></span>`;
  }
  function renderTop(s) {
    const car = s && s.system.car, ns3 = s && s.system.ns3, dq = s && s.system.dqn;
    let h = pill(S.online ? 'ok' : 'bad', 'Recorded demo', S.online ? 'Ready' : 'Not loaded');
    h += pill('idle', 'Car', 'Synthetic');
    const bsl = (s && s.bs) || [], real = bsl.filter((b) => !b.virtual), cfg = real.filter((b) => b.configured);
    const bsOn = cfg.filter((b) => b.online).length;
    const [bsCls, bsTxt] = !s ? ['idle', '-'] : !real.length ? ['idle', 'Virtual'] : !cfg.length ? ['idle', 'Not set']
      : [bsOn === cfg.length ? 'ok' : bsOn ? 'warn' : 'bad', bsOn + '/' + cfg.length + ' connected'];
    h += pill(bsCls, 'LED towers', bsTxt);
    const nm = { live: ['ok', 'Live'], stale: ['warn', 'Stale'], waiting: ['warn', 'Waiting'], pending: ['idle', 'Pending'] };
    h += pill('idle', '5G radio', 'Model estimates');
    const active = s && s.running && s.system.active_policy === 'dqn';
    h += pill(!s ? 'idle' : dq.state === 'ready' ? (active ? 'ok' : 'idle') : 'warn', 'DQN agent', !s ? '-' : dq.state === 'ready' ? (active ? 'Active' : 'Ready') : 'Not loaded');
    setHTML($('#pills'), h);
    $('#btnStart').disabled = !S.online || (s && s.running);
    $('#btnStop').disabled = !S.online || !(s && s.running);
    $('#modeSeg').querySelectorAll('button').forEach((b) => { b.classList.toggle('on', b.dataset.mode === S.mode); b.disabled = !!(s && s.running); });
    const tg = $('#modeTag');
    tg.className = 'tag ' + (S.mode === 'demo' ? 'syn' : 'meas');
    tg.textContent = S.mode === 'demo' ? 'Demo: synthetic data' : 'Live hardware';
  }
  function renderBanner(s) {
    let cls = '', txt = '';
    if (!S.online) [cls, txt] = ['bad', 'Backend offline. Start it with: python3 dashboard/server.py. Reconnecting automatically...'];
    else if (!s) return ($('#banner').hidden = true);
    else if (s.waiting_car) [cls, txt] = ['bad', 'Live mode is waiting: the car ESP32 stopped sending data. Decisions are paused (nothing is invented).'];
    else if (s.running && s.stationary) [cls, txt] = ['warn', 'The car is not moving. Decisions are paused until the encoder reports motion.'];
    else if (s.led.manual) [cls, txt] = ['info', 'Manual LED test mode is ON. Automatic DQN LED output is paused.'];
    else if (s.running && s.mode === 'demo') [cls, txt] = ['info', 'Demo mode: position is synthetic, radio values are Python-model estimates, LEDs are virtual (no real LED commands are sent).'];
    else if (!s.running && S.mode === 'live' && !s.system.car.connected) [cls, txt] = ['warn', 'Live mode needs the car ESP32 connected over USB serial (' + s.system.car.port + '). ' + (s.system.car.error || '')];
    const b = $('#banner'); b.hidden = !txt; b.className = 'banner ' + cls; b.textContent = txt;
  }

  /* ------------------------------------------------------------ network visualisation */
  const ROAD = 'M 60 370 C 220 370 250 235 430 238 S 650 345 770 305 S 905 185 945 130';
  const V = { ready: false };
  const SVGNS = 'http://www.w3.org/2000/svg';
  function mk(tag, attrs, parent) { const e = document.createElementNS(SVGNS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (parent) parent.appendChild(e); return e; }
  function initViz(cells, roadLen) {
    const svg = $('#net'); svg.innerHTML = '';
    const defs = mk('defs', {}, svg);
    const gl = mk('filter', { id: 'glow', x: '-50%', y: '-50%', width: '200%', height: '200%' }, defs);
    mk('feGaussianBlur', { stdDeviation: '4', result: 'b' }, gl);
    const mg = mk('feMerge', {}, gl); mk('feMergeNode', { in: 'b' }, mg); mk('feMergeNode', { in: 'SourceGraphic' }, mg);
    for (let x = 0; x <= 1000; x += 50) mk('line', { x1: x, x2: x, y1: 0, y2: 440, stroke: '#15141a', 'stroke-width': 1 }, svg);
    for (let y = 0; y <= 440; y += 50) mk('line', { x1: 0, x2: 1000, y1: y, y2: y, stroke: '#15141a', 'stroke-width': 1 }, svg);
    V.cov = []; V.tw = [];
    const road = mk('path', { d: ROAD, fill: 'none', stroke: '#1c1b22', 'stroke-width': 26, 'stroke-linecap': 'round' }, svg);
    mk('path', { d: ROAD, fill: 'none', stroke: '#09090c', 'stroke-width': 22, 'stroke-linecap': 'round' }, svg);
    mk('path', { d: ROAD, fill: 'none', stroke: '#4a4655', 'stroke-width': 2, 'stroke-dasharray': '10 12' }, svg);
    const L = road.getTotalLength(); V.road = road; V.L = L;
    const pt = (f) => road.getPointAtLength(L * f);
    cells.forEach((cx, i) => {
      const f = cx / roadLen, p = pt(f), p2 = pt(Math.min(1, f + 0.01)), p1 = pt(Math.max(0, f - 0.01));
      let nx = -(p2.y - p1.y), ny = p2.x - p1.x; const m = Math.hypot(nx, ny) || 1; nx /= m; ny /= m;
      if (ny > 0) { nx = -nx; ny = -ny; }
      const tx = p.x + nx * 88, ty = Math.max(78, p.y + ny * 88);
      const cov = mk('circle', { cx: tx, cy: ty + 10, r: 150, fill: '#6b665d', 'fill-opacity': 0.07, stroke: '#6b665d', 'stroke-opacity': 0.5, 'stroke-dasharray': '4 6' }, svg);
      const foot = mk('g', {}, svg);
      mk('circle', { cx: p.x, cy: p.y, r: 4, fill: '#4a4655' }, foot);
      const ft = mk('text', { x: p.x, y: p.y + 30, 'text-anchor': 'middle', 'font-size': 11, fill: '#7d776c' }, foot); ft.textContent = `${cx} m`;
      const g = mk('g', { transform: `translate(${tx},${ty})` }, svg);
      const mast = mk('path', { d: 'M0 -30 L-11 16 L11 16 Z', fill: '#15151b', 'stroke-width': 2.4, 'stroke-linejoin': 'round' }, g);
      const dot = mk('circle', { cx: 0, cy: -32, r: 5 }, g);
      const w1 = mk('path', { d: 'M-14 -42 A 18 18 0 0 1 14 -42', fill: 'none', 'stroke-width': 2, 'stroke-linecap': 'round' }, g);
      const w2 = mk('path', { d: 'M-22 -50 A 28 28 0 0 1 22 -50', fill: 'none', 'stroke-width': 2, 'stroke-linecap': 'round' }, g);
      const name = mk('text', { x: 0, y: 36, 'text-anchor': 'middle', 'font-size': 15, 'font-weight': 700, fill: '#f1ece1' }, g); name.textContent = `BS${i + 1}`;
      const role = mk('text', { x: 0, y: 53, 'text-anchor': 'middle', 'font-size': 11, 'font-weight': 700, 'letter-spacing': '.06em' }, g);
      const rs = mk('text', { x: 0, y: 68, 'text-anchor': 'middle', 'font-size': 11, fill: '#b3ab9c' }, g);
      V.cov.push(cov); V.tw.push({ g, mast, dot, w1, w2, role, rs, x: tx, y: ty - 32 });
    });
    const s0 = pt(0), s1 = pt(1);
    [[s0, 'START'], [s1, 'END']].forEach(([p, t]) => { const e = mk('text', { x: p.x + (t === 'END' ? 18 : 0), y: p.y + (t === 'END' ? 50 : 32), 'text-anchor': 'middle', 'font-size': 10.5, fill: '#7d776c', 'letter-spacing': '.1em' }, svg); e.textContent = t; });
    V.linkT = mk('line', { stroke: '#ffc02e', 'stroke-width': 2.5, 'stroke-dasharray': '6 6', class: 'blink', visibility: 'hidden' }, svg);
    V.linkS = mk('line', { stroke: '#3ddc97', 'stroke-width': 3, 'stroke-dasharray': '8 8', class: 'flow', filter: 'url(#glow)', visibility: 'hidden' }, svg);
    V.car = mk('g', {}, svg);
    V.ring = mk('circle', { r: 26, fill: 'none', stroke: '#ef6a6a', 'stroke-width': 3, class: 'pulse', visibility: 'hidden' }, V.car);
    const body = mk('g', {}, V.car);
    mk('rect', { x: -17, y: -10, width: 34, height: 20, rx: 6, fill: '#d6b872', stroke: '#f1ece1', 'stroke-width': 1.5 }, body);
    mk('rect', { x: -7, y: -7, width: 14, height: 14, rx: 3, fill: '#09090c', opacity: 0.55 }, body);
    mk('circle', { cx: -10, cy: 11, r: 3.4, fill: '#09090c', stroke: '#b3ab9c' }, body); mk('circle', { cx: 10, cy: 11, r: 3.4, fill: '#09090c', stroke: '#b3ab9c' }, body);
    V.carLbl = mk('text', { x: 0, y: -22, 'text-anchor': 'middle', 'font-size': 11, 'font-weight': 700, fill: '#f1ece1' }, V.car); V.carLbl.textContent = 'UE';
    V.fail = mk('g', { visibility: 'hidden', transform: 'translate(500,415)' }, svg);
    mk('rect', { x: -170, y: -17, width: 340, height: 30, rx: 8, fill: 'rgba(239,106,106,.18)', stroke: '#ef6a6a' }, V.fail);
    const ft2 = mk('text', { x: 0, y: 3, 'text-anchor': 'middle', 'font-size': 13, 'font-weight': 700, fill: '#fecaca' }, V.fail); ft2.textContent = 'RADIO-LINK FAILURE: signal below threshold';
    V.ho = mk('g', { opacity: 0, class: 'toast-ho', transform: 'translate(500,40)' }, svg);
    mk('rect', { x: -150, y: -18, width: 300, height: 32, rx: 8, fill: 'rgba(214,184,114,.14)', stroke: '#d6b872' }, V.ho);
    V.hoT = mk('text', { x: 0, y: 3, 'text-anchor': 'middle', 'font-size': 13, 'font-weight': 700, fill: '#f0dca8' }, V.ho);
    V.ready = true;
  }
  function renderViz(s) {
    if (!V.ready) return;
    const failing = s && s.ho_state === 'RADIO-LINK FAILURE';
    V.tw.forEach((t, i) => {
      const role = s ? (s.bs[i].role) : 'IDLE', col = ROLE_COL[role] || ROLE_COL.IDLE;
      V.cov[i].setAttribute('fill', col); V.cov[i].setAttribute('stroke', col);
      V.cov[i].setAttribute('fill-opacity', role === 'IDLE' ? 0.05 : 0.13); V.cov[i].setAttribute('stroke-opacity', role === 'IDLE' ? 0.4 : 0.9);
      V.cov[i].setAttribute('class', role === 'TARGET' ? 'blink' : '');
      [t.mast, t.w1, t.w2].forEach((e) => e.setAttribute('stroke', col)); t.dot.setAttribute('fill', col);
      t.g.setAttribute('class', role === 'TARGET' ? 'blink' : '');
      t.role.setAttribute('fill', col); t.role.textContent = role;
      const r = s && s.bs[i].rsrp; t.rs.textContent = r == null ? '' : `${r.toFixed(1)} dBm`;
    });
    const setLink = (el, idx, on) => {
      if (!on || idx < 0) return el.setAttribute('visibility', 'hidden');
      const t = V.tw[idx]; el.setAttribute('x1', V.cx); el.setAttribute('y1', V.cy); el.setAttribute('x2', t.x); el.setAttribute('y2', t.y + 6); el.setAttribute('visibility', 'visible');
    };
    V.lastS = s;
    V.ring.setAttribute('visibility', failing ? 'visible' : 'hidden');
    V.fail.setAttribute('visibility', failing ? 'visible' : 'hidden');
    const now = performance.now();
    if (s && s.ho_state === 'HANDOVER COMPLETE') { V.hoT.textContent = `HANDOVER COMPLETE: now on ${bsn(s.serving)}`; S.hoToastUntil = now + 2000; }
    V.ho.setAttribute('opacity', now < S.hoToastUntil ? 1 : 0);
    V.setLink = setLink;
  }
  function frame() {
    if (V.ready) {
      const s = S.snap, tgt = s ? s.ue.progress : 0;
      S.carP += Math.abs(tgt - S.carP) > 0.3 ? tgt - S.carP : (tgt - S.carP) * 0.18;
      const p = V.road.getPointAtLength(V.L * Math.min(1, Math.max(0, S.carP))), q = V.road.getPointAtLength(V.L * Math.min(1, S.carP + 0.004)), q0 = V.road.getPointAtLength(V.L * Math.max(0, S.carP - 0.004));
      const ang = Math.max(-35, Math.min(35, (Math.atan2(q.y - q0.y, q.x - q0.x) * 180) / Math.PI));
      V.cx = p.x; V.cy = p.y; V.car.setAttribute('transform', `translate(${p.x},${p.y}) rotate(${ang})`);
      if (V.setLink && s) { V.setLink(V.linkS, s.serving, s.running || s.finished || s.counts.steps > 0); V.setLink(V.linkT, s.target, s.running && s.target >= 0); }
      if (V.ho && performance.now() > S.hoToastUntil) V.ho.setAttribute('opacity', 0);
    }
    requestAnimationFrame(frame);
  }

  /* ------------------------------------------------------------ UE + AI panels */
  function renderUE(s) {
    const ue = s.ue, c = s.counts, has = ue.distance_cm != null;
    $('#uePos').innerHTML = has ? `${ue.distance_cm.toFixed(1)} <small>cm</small>` : WAIT;
    $('#ueSpd').innerHTML = ue.speed_cm_s != null ? `${ue.speed_cm_s.toFixed(1)} <small>cm/s</small>` : WAIT;
    $('#ueVPos').textContent = has ? `= ${ue.virtual_pos_m.toFixed(0)} m on the ${S.hello ? S.hello.config.road_len : 1800} m model road` : '';
    $('#ueVSpd').textContent = has ? `= ${ue.virtual_speed_mps.toFixed(1)} m/s model speed` : '';
    const started = s.running || s.finished || c.steps > 0;
    $('#ueServ').textContent = started ? bsn(s.serving) : '-'; $('#ueTgt').textContent = started ? bsn(s.target) : '-';
    $('#chipServing').textContent = started ? bsn(s.serving) : '-'; $('#chipTarget').textContent = started ? bsn(s.target) : '-';
    const hs = $('#ueHo'); hs.textContent = s.ho_state;
    hs.className = 'v hs ' + (/COMPLETE|CONNECTED/.test(s.ho_state) ? 'ok' : /PREPARING|STATIONARY/.test(s.ho_state) ? 'warn' : /FAILURE|WAITING/.test(s.ho_state) ? 'bad' : '');
    $('#ueN').textContent = c.ho; $('#ueUnprep').textContent = c.ho ? `${c.unprepared} without pre-connect` : '';
    $('#uePP').textContent = c.pingpong; $('#ueRlf').textContent = `${c.rlf} radio-link failure step${c.rlf === 1 ? '' : 's'}`;
    const tg = $('#ueSrc'); const k = ue.source_kind; tg.className = 'tag ' + (k === 'synthetic' ? 'syn' : 'meas');
    tg.textContent = k === 'synthetic' ? 'Synthetic' : 'Measured';
    $('#ueNote').textContent = 'Position and speed arrive from the car encoder (Live) or the synthetic demo car. "Ping-pong" is a return to the previous cell within 5 model seconds. Unnecessary handovers are not measured.';
  }
  function renderAI(s) {
    const d = s.decision, started = s.counts.steps > 0;
    const pol = s.system.policies[d.policy];
    $('#aiTag').className = 'tag ' + (d.policy === 'dqn' ? 'sim' : 'syn'); $('#aiTag').textContent = d.policy_label;
    const b = $('#actBadge'); b.className = 'action-badge a' + (started ? d.action : 0); b.textContent = started ? d.action_name : 'NO DECISION YET';
    $('#aiStatus').textContent = s.running ? `${d.policy_label} is driving the LEDs` : (s.system.dqn.state === 'ready' ? 'Idle' : 'DQN model not loaded: ' + s.system.dqn.detail);
    $('#aiTgt').textContent = started ? bsn(d.target_pred) : '-';
    $('#aiRew').textContent = d.reward == null ? '-' : d.reward.toFixed(2); $('#aiCum').textContent = started ? d.cum_reward.toFixed(1) : '-';
    // Q-values
    let q = '';
    const names = ['STAY', 'PREPARE TARGET CELL', 'EXECUTE HANDOVER'];
    if (d.q_values) {
      const v = d.q_values, lo = Math.min(0, ...v), hi = Math.max(0, ...v), span = hi - lo || 1, zero = ((0 - lo) / span) * 100, best = v.indexOf(Math.max(...v));
      q = v.map((x, i) => { const p = ((x - lo) / span) * 100, l = Math.min(p, zero), w = Math.abs(p - zero);
        return `<div class="qrow"><span>${names[i]}</span><div class="qbar"><i class="${i === best ? 'sel' : ''}" style="left:${l}%;width:${Math.max(w, 1)}%"></i><u style="left:${zero}%"></u></div><span class="num">${x.toFixed(2)}</span></div>`; }).join('');
      $('#qTag').className = 'tag sim'; $('#qTag').textContent = 'model output';
    } else {
      q = d.policy === 'dqn' ? `<div class="waiting" style="height:auto;padding:14px"><b>Waiting for data</b><small>${started ? 'No Q-values available' : 'Start a run to see the network outputs'}</small></div>`
        : `<div class="waiting" style="height:auto;padding:14px"><b>Not applicable</b><small>The threshold baseline is rule-based and has no Q-values.</small></div>`;
      $('#qTag').className = 'tag wait'; $('#qTag').textContent = 'none';
    }
    setHTML($('#qvals'), q);
    $('#aiExplain').textContent = d.explanation || 'Waiting for data';
    setHTML($('#svec'), d.state_vector ? d.state_vector.map((x, i) => `<div class="svrow"><span>${esc(d.state_labels[i])}</span><div class="qbar"><i style="left:0;width:${Math.max(0, Math.min(1, x)) * 100}%"></i></div><span class="num">${x.toFixed(2)}</span></div>`).join('') : '<span class="dim">Waiting for data</span>');
    $('#aiNote').textContent = d.reward_note + ' ' + (pol && !pol.available ? pol.detail : '');
    // pipeline
    const ue = s.ue, r = s.radio.rsrp;
    const st = [
      ['UE movement', ue.distance_cm != null ? `${ue.distance_cm.toFixed(0)} cm, ${ue.speed_cm_s.toFixed(0)} cm/s` : 'waiting', s.running && !s.stationary],
      ['Network state', r ? r.map((x) => x.toFixed(0)).join(' / ') + ' dBm' : 'waiting', !!r && s.running],
      ['Policy decision', started ? d.action_name : 'waiting', started && d.action !== 0],
      ['Target preparation', s.target >= 0 ? `towards ${bsn(s.target)}` : 'none', s.target >= 0],
      ['Handover', s.ho_state, s.ho_state === 'HANDOVER COMPLETE'],
    ];
    setHTML($('#pipe'), st.map((x, i) => `<div class="st ${x[2] ? 'on' : ''}"><label>${i + 1}. ${x[0]}</label><b>${esc(x[1])}</b></div>` + (i < 4 ? '<span class="arrow">&rsaquo;</span>' : '')).join(''));
  }

  /* ------------------------------------------------------------ devices, LEDs, base stations */
  function ledClass(b) { const st = b.virtual ? b.led_commanded : (b.led_reported || b.led_commanded); return st === 'on' ? 'on' : st === 'blink' ? 'blink' : st === 'off' ? '' : 'unknown'; }
  function renderDevs(s) {
    const car = s.system.car;
    let h = `<div class="dev"><span class="led ${car.connected ? 'on' : 'unknown'}" style="${car.connected ? '' : 'box-shadow:none'}"></span><div><b>Car ESP32</b><small>${esc(car.port)} ${car.age_s != null ? '· last data ' + car.age_s.toFixed(1) + ' s ago' : ''} ${car.error ? '· ' + esc(car.error) : ''}</small></div><span class="tag ${car.connected ? 'meas' : 'wait'}">${car.connected ? 'connected' : 'disconnected'}</span></div>`;
    s.bs.forEach((b, i) => {
      const status = b.virtual ? 'virtual' : !b.configured ? 'not configured' : b.online ? 'connected' : 'disconnected';
      const cls = b.virtual ? 'syn' : b.online ? 'meas' : 'wait';
      const lbl = (x) => (x ? x.toUpperCase() : '-');
      h += `<div class="dev"><span class="led ${ledClass(b)}" title="LED"></span><div><b>${esc(b.name)} ESP32</b><small>${b.configured ? esc(b.host) : 'set the address in Settings'} · commanded <b>${lbl(b.led_commanded)}</b>${b.virtual ? '' : ' · device reports <b>' + lbl(b.led_reported) + '</b>'}${b.rssi != null ? ' · Wi-Fi ' + b.rssi + ' dBm' : ''}${!b.online && b.configured && b.error ? ' · ' + esc(b.error) : ''}</small></div><span class="tag ${cls}">${status}</span></div>`;
    });
    setHTML($('#devs'), h);
    const mt = $('#manualToggle'); mt.checked = s.led.manual; mt.disabled = !S.online || s.running;
    let m = '';
    if (s.led.manual) m = s.bs.map((b, i) => `<div class="row"><span style="width:44px">${esc(b.name)}</span><div class="seg">${['on', 'blink', 'off'].map((x) => `<button data-bs="${i}" data-st="${x}" class="${b.led_commanded === x ? 'on' : ''}">${x.toUpperCase()}</button>`).join('')}</div></div>`).join('');
    setHTML($('#manualRows'), m);
    $('#manualNote').textContent = s.running ? 'Stop the simulation to use manual LED test mode.' : 'While on, automatic DQN LED output is paused. Starting a simulation turns it off.';
  }
  function renderBS(s) {
    s.bs.forEach((b, i) => {
      const el = $('#bs' + i); el.className = 'bs ' + b.role.toLowerCase();
      const ns3 = s.radio.ns3 || {}, per = (k) => (Array.isArray(ns3[k]) ? ns3[k][i] : null);
      const conn = b.virtual ? 'Virtual (demo)' : !b.configured ? 'Not configured' : b.online ? 'Connected' : 'Disconnected';
      const row = (k, v) => `<span>${k}</span><span class="num">${v}</span>`;
      const mv = (v, u) => (v == null ? '<span class="dim">Waiting for data</span>' : `${v} ${u}`);
      const ledTxt = b.led_commanded ? b.led_commanded.toUpperCase() : 'OFF (no output)';
      setHTML(el, `<div class="top"><span class="led ${ledClass(b)}"></span><h3>${esc(b.name)}</h3><span class="role ${b.role}">${b.role}</span></div>
        <div class="rows">${row('Connection', conn)}${row('LED status', ledTxt)}
        ${row('RSRP ' + srcTag(s.radio.rsrp_source), mv(b.rsrp, 'dBm'))}${row('RSRQ ' + srcTag(per('rsrq_db') != null ? 'simulated (ns-3 / 5G-LENA)' : null), mv(num(per('rsrq_db')), 'dB'))}
        ${row('Cell load ' + srcTag(s.radio.load_source), mv(b.load_pct, '%'))}</div>
        <div class="loadbar"><i style="width:${b.load_pct || 0}%"></i></div>`);
    });
  }


  /* ------------------------------------------------------------ drive strip: signal of each cell along the road */
  const ST = { W: 1200, H: 330, x0: 54, x1: 1178, yT: 46, yB: 246, lo: -130, hi: -55, built: false };
  const stX = (pos) => ST.x0 + (Math.max(0, Math.min(1800, pos)) / 1800) * (ST.x1 - ST.x0);
  const stY = (r) => ST.yT + ((ST.hi - Math.max(ST.lo, Math.min(ST.hi, r))) / (ST.hi - ST.lo)) * (ST.yB - ST.yT);
  const modelRsrp = (c, pos) => -30 - 30 * Math.log10(Math.max(Math.abs([300, 900, 1500][c] - pos), 10));
  function buildStrip() {
    const sv = $('#strip'); if (!sv) return;
    let h = `<defs><linearGradient id="srvArea" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#83d0cb" stop-opacity=".38"/><stop offset="1" stop-color="#145277" stop-opacity="0"/></linearGradient></defs>`;
    for (let r = -120; r <= -60; r += 20) h += `<line x1="${ST.x0}" x2="${ST.x1}" y1="${stY(r)}" y2="${stY(r)}" stroke="#83d0cb" stroke-opacity=".12"/><text x="${ST.x0 - 8}" y="${stY(r) + 4}" text-anchor="end" font-size="11" fill="#6f9499" class="num">${r}</text>`;
    h += `<text x="${ST.x0 - 8}" y="${ST.yT - 18}" text-anchor="end" font-size="11" fill="#6f9499">dBm</text>`;
    const rlf = S.hello ? S.hello.config.rlf_dbm : -110;
    h += `<line x1="${ST.x0}" x2="${ST.x1}" y1="${stY(rlf)}" y2="${stY(rlf)}" stroke="#ef6a6a" stroke-opacity=".7" stroke-dasharray="5 5"/><text x="${ST.x0 + 8}" y="${stY(rlf) - 5}" text-anchor="start" font-size="11" fill="#ef6a6a" fill-opacity=".9">link failure ${rlf} dBm</text>`;
    [600, 1200].forEach((m) => { h += `<line x1="${stX(m)}" x2="${stX(m)}" y1="${ST.yT}" y2="${ST.yB + 28}" stroke="#83d0cb" stroke-opacity=".14" stroke-dasharray="2 5"/>`; });
    for (let c = 0; c < 3; c++) {
      let d = ''; for (let p = 0; p <= 1800; p += 10) d += (p ? 'L' : 'M') + stX(p).toFixed(1) + ' ' + stY(modelRsrp(c, p)).toFixed(1);
      h += `<path d="${d}" fill="none" stroke="${BS_COL[c]}" stroke-opacity=".32" stroke-width="1.4" stroke-dasharray="3 4"/>`;
      h += `<text x="${stX([300, 900, 1500][c])}" y="${ST.yT - 20}" text-anchor="middle" font-size="12" font-weight="650" fill="${BS_COL[c]}">BS${c + 1}</text><line x1="${stX([300, 900, 1500][c])}" x2="${stX([300, 900, 1500][c])}" y1="${ST.yT - 12}" y2="${ST.yT - 2}" stroke="${BS_COL[c]}" stroke-width="2"/>`;
    }
    for (let m = 0; m <= 1800; m += 300) h += `<text x="${stX(m)}" y="${ST.yB + 48}" text-anchor="middle" font-size="11" fill="#6f9499" class="num">${m}</text>`;
    h += `<text x="${ST.x1}" y="${ST.H - 6}" text-anchor="end" font-size="11" fill="#6f9499">position on the model road (m)</text>`;
    h += `<text x="${ST.x0 - 8}" y="${ST.yB + 20}" text-anchor="end" font-size="10.5" fill="#6f9499">serving</text><g id="stripDyn"></g>`;
    sv.innerHTML = h; ST.built = true;
  }
  function renderStrip(s) {
    if (!$('#strip')) return;
    if (!ST.built) buildStrip();
    const dyn = $('#stripDyn'); if (!dyn) return;
    const H = S.hist.filter((p) => p.pos != null), last = H[H.length - 1];
    const hr = $('#heroRsrp'), hs = $('#heroSrc');
    if (!last) { hr.innerHTML = '-'; hs.innerHTML = ''; setHTML(dyn, `<text x="${(ST.x0 + ST.x1) / 2}" y="${(ST.yT + ST.yB) / 2}" text-anchor="middle" font-size="14" fill="#6f9499">Press Start to draw the signal of each cell along the road</text>`); return; }
    hr.innerHTML = `${last.srv_rsrp.toFixed(1)} <small>dBm</small>`; hs.innerHTML = s ? srcTag(s.radio.rsrp_source) : '';
    let h = '';
    for (let c = 0; c < 3; c++) h += `<polyline fill="none" stroke="${BS_COL[c]}" stroke-width="1.6" stroke-opacity=".9" stroke-linejoin="round" points="${H.map((p) => stX(p.pos).toFixed(1) + ',' + stY(p.rsrp[c]).toFixed(1)).join(' ')}"/>`;
    const sp = H.map((p) => stX(p.pos).toFixed(1) + ',' + stY(p.srv_rsrp).toFixed(1));
    h += `<polygon fill="url(#srvArea)" points="${stX(H[0].pos).toFixed(1)},${ST.yB} ${sp.join(' ')} ${stX(last.pos).toFixed(1)},${ST.yB}"/>`;
    h += `<polyline fill="none" stroke="#eefafa" stroke-width="3" stroke-linejoin="round" stroke-linecap="round" points="${sp.join(' ')}"/>`;
    for (let i = 0; i < H.length; i++) {                                  // serving band
      const a = stX(H[i].pos), b = i + 1 < H.length ? stX(H[i + 1].pos) : a + 1.5;
      h += `<rect x="${a.toFixed(1)}" y="${ST.yB + 12}" width="${Math.max(1.5, b - a + 0.6).toFixed(1)}" height="10" fill="${BS_COL[H[i].serving]}"/>`;
    }
    let prevA = 0;
    for (const p of H) {
      const x = stX(p.pos);
      if (p.ho) h += `<line x1="${x}" x2="${x}" y1="${ST.yT}" y2="${ST.yB + 26}" stroke="#eefafa" stroke-width="2"/><text x="${x + 6}" y="${ST.yT + 12}" font-size="11.5" font-weight="650" fill="#eefafa">handover to BS${p.serving + 1}</text>`;
      if (p.action === 1 && prevA !== 1) h += `<rect x="${x - 4.5}" y="${stY(p.srv_rsrp) - 4.5}" width="9" height="9" fill="#ffc02e" transform="rotate(45 ${x} ${stY(p.srv_rsrp)})"/>`;
      prevA = p.action;
    }
    const cx = stX(last.pos), cy = stY(last.srv_rsrp), lab = `BS${last.serving + 1}  ${last.srv_rsrp.toFixed(1)} dBm`, anchor = cx > ST.x1 - 130 ? 'end' : 'start';
    h += `<line x1="${cx}" x2="${cx}" y1="${ST.yT}" y2="${ST.yB + 28}" stroke="#83d0cb" stroke-width="1.5"/><circle cx="${cx}" cy="${cy}" r="6" fill="#04121c" stroke="#eefafa" stroke-width="3"/>`;
    h += `<text x="${cx + (anchor === 'end' ? -10 : 10)}" y="${Math.min(ST.yB - 6, cy - 12)}" text-anchor="${anchor}" font-size="12.5" font-weight="650" fill="#eefafa" class="num">${lab}</text>`;
    setHTML(dyn, h);
  }

  /* ------------------------------------------------------------ charts */
  function metric(id, o) {
    const el = $('#' + id);
    if (!el.__init) { el.__init = true; el.innerHTML = '<h2></h2><div class="big num"></div><div class="chart"></div><div class="legendbox"></div>'; }
    $('h2', el).innerHTML = `${esc(o.title)} <span class="tag-slot">${o.tag}</span>`;
    const big = $('.big', el), ch = $('.chart', el), lg = $('.legendbox', el);
    if (o.note && o.big) { big.innerHTML = o.big; const w = `<div class="waiting"><small>${esc(o.note)}</small></div>`; if (ch.__w !== w) { ch.__w = w; ch.__m = null; ch.innerHTML = w; } lg.innerHTML = ''; return; }
    if (!o.series || !o.series.some((s) => s.pts.length)) {
      big.innerHTML = '<small>-</small>';
      const w = `<div class="waiting"><b>Waiting for data</b><small>${esc(o.hint || '')}</small></div>`;
      if (ch.__w !== w) { ch.__w = w; ch.__m = null; ch.innerHTML = w; }
      lg.innerHTML = ''; return;
    }
    ch.__w = null;
    big.innerHTML = o.big || '';
    Charts.line(ch, { series: o.series, unit: o.unit, ref: o.ref, label: o.title, yMin: o.yMin, yMax: o.yMax, minSpan: o.minSpan });
    setHTML(lg, Charts.legend(o.series.filter((s) => o.series.length > 1)));
  }
  function renderMetrics(s) {
    const H = S.hist, names = ['BS1', 'BS2', 'BS3'];
    const per = (k) => H.map((p) => [p.t, p[k]]);
    const cell = (k, i) => H.map((p) => [p.t, p[k][i]]);
    const last = H[H.length - 1];
    const rs = names.map((n, i) => ({ name: n, color: BS_COL[i], pts: cell('rsrp', i) }));
    rs.push({ name: 'Serving', color: '#f1ece1', width: 3, pts: per('srv_rsrp') });
    metric('m_rsrp', { title: 'RSRP (dBm)', tag: srcTag(s.radio.rsrp_source), unit: 'dBm', series: H.length ? rs : [], ref: { y: S.hello ? S.hello.config.rlf_dbm : -110, label: 'failure threshold' },
      big: last ? `${last.srv_rsrp.toFixed(1)} <small>dBm serving</small>` : '', hint: 'Start a run' });
    metric('m_load', { title: 'Cell load (%)', tag: srcTag(s.radio.load_source), unit: '%', yMin: 0, yMax: 100, series: H.length ? names.map((n, i) => ({ name: n, color: BS_COL[i], pts: cell('load', i) })) : [],
      big: last ? `${last.load[last.serving].toFixed(0)} <small>% serving cell</small>` : '', hint: 'Start a run' });
    const ns3tag = (has) => (has ? srcTag('simulated (ns-3 / 5G-LENA)') : '<span class="tag wait">waiting</span>');
    const hint = 'Needs the ns-3 / 5G-LENA feed (see README)';
    const multi = (k) => { const a = S.ns3h[k]; if (!a || !a.length) return []; return Array.isArray(a[0][1]) ? names.map((n, i) => ({ name: n, color: BS_COL[i], pts: a.map(([t, v]) => [t, v[i]]) })) : [{ name: k, color: BS_COL[0], pts: a }]; };
    const lastV = (k, d, u) => { const a = S.ns3h[k]; if (!a || !a.length) return ''; const v = a[a.length - 1][1]; return Array.isArray(v) ? '' : `${v.toFixed(d)} <small>${u}</small>`; };
    metric('m_rsrq', { title: 'RSRQ (dB)', tag: ns3tag(S.ns3h.rsrq_db), unit: 'dB', minSpan: 6, series: multi('rsrq_db'), hint });
    metric('m_sinr', { title: 'SINR, serving cell (dB)', tag: ns3tag(S.ns3h.sinr_db), unit: 'dB', minSpan: 6, series: multi('sinr_db').map((x) => ({ ...x, name: 'Serving-cell SINR' })), big: lastV('sinr_db', 1, 'dB'), hint });
    metric('m_thr', { title: 'Throughput (Mbps)', tag: ns3tag(S.ns3h.throughput_mbps), unit: 'Mbps', yMin: 0, minSpan: 10, series: multi('throughput_mbps').map((x) => ({ ...x, name: 'Throughput' })), big: lastV('throughput_mbps', 1, 'Mbps'), hint });
    metric('m_loss', { title: 'Packet loss (%)', tag: ns3tag(S.ns3h.packet_loss_pct), unit: '%', yMin: 0, minSpan: 1, series: multi('packet_loss_pct').map((x) => ({ ...x, name: 'Packet loss' })), big: lastV('packet_loss_pct', 2, '%'), hint });
    const he = S.hoEvents, lastHo = he.length ? he[he.length - 1][1] : null;
    metric('m_int', { title: 'Handover interruption (ms)', tag: ns3tag(he.length ? 1 : null), unit: 'ms',
      series: he.length >= 2 ? [{ name: 'Interruption', color: BS_COL[0], pts: he }] : [],
      big: lastHo == null ? '' : `${lastHo.toFixed(1)} <small>ms, last of ${he.length} handover${he.length > 1 ? 's' : ''}</small>`,
      note: he.length === 1 ? 'One handover measured so far (one point per handover, not a continuous signal)' : '', hint });
    const n3 = s.system.ns3, map = { pending: 'pending', waiting: 'wait', stale: 'syn', live: 'sim' };
    $('#ns3Tag').className = 'tag ' + map[n3.state]; $('#ns3Tag').textContent = n3.state;
    $('#ns3Text').textContent = n3.state === 'live'
      ? 'Played back from a finished ns-3 / 5G-LENA run, not a live co-simulation. RSRP, RSRQ, serving-cell SINR, throughput, loss and interruption come from ns-3. Cell load does not.'
      : n3.detail + '. The dashboard reads JSON lines written by your ns-3 / 5G-LENA scenario. Without records, the ns-3 cards stay at "Waiting for data".';
  }

  /* ------------------------------------------------------------ log + comparison */
  function renderLog() {
    const ev = S.events.filter((e) => e.id > S.clearedId).slice(-200).reverse();
    const sig = ev.length + ':' + (ev[0] ? ev[0].id : '');
    if (sig === S.logSig) return; S.logSig = sig;
    const L = { info: 'INFO', success: 'OK', warn: 'WARN', error: 'FAIL' };
    $('#log').innerHTML = ev.length ? ev.map((e) => `<div class="ev ${e.level}"><span class="tm num">${esc(e.time)}</span><span class="lv">${L[e.level] || 'INFO'}</span><span>${esc(e.text)}</span></div>`).join('') : '<div class="empty">No events yet</div>';
  }
  function renderCompare(s) {
    const live = s.compare.live, d = live.dqn, t = live.threshold, vals = (x, k) => (x ? x[k] : null);
    const steps = (d || t || {}).steps || 0;
    $('#cmpRun').textContent = steps ? `${steps} decision steps` : '';
    if (!steps) { setHTML($('#cmpBars'), '<div class="waiting"><b>Waiting for data</b><small>Start a run to compare both policies on identical radio samples</small></div>'); }
    else {
      const series = []; if (d) series.push({ name: 'DQN', color: '#338ced', values: [d.ho, d.unprepared, d.pingpong, d.rlf] });
      if (t) series.push({ name: 'Threshold', color: '#e76624', values: [t.ho, t.unprepared, t.pingpong, t.rlf] });
      const el = $('#cmpBars'); el.__h = null; Charts.bars(el, { cats: ['Handovers', 'Unprepared', 'Ping-pong', 'Link failures'], series, label: 'DQN vs threshold for this run' });
    }
    const row = (n, k, f) => `<tr><td>${n}</td><td class="num">${d ? (f ? f(d[k]) : d[k]) : '<span class="dim">unavailable</span>'}</td><td class="num">${t ? (f ? f(t[k]) : t[k]) : '-'}</td></tr>`;
    const na = (n, h) => `<tr><td>${n}</td><td colspan="2" class="na">${h}</td></tr>`;
    setHTML($('#cmpTable'), `<tr><th>Metric</th><th>DQN</th><th>Threshold</th></tr>${row('Number of handovers', 'ho')}${row('Unprepared handovers', 'unprepared')}${row('Ping-pong handovers', 'pingpong')}${row('Radio-link failure steps', 'rlf')}${row('Model reward (run total)', 'reward', (v) => v.toFixed(1))}
      ${na('Unnecessary handovers', 'Not measured')}${na('Handover interruption time', 'Waiting for data (needs ns-3)')}${na('Throughput', 'Waiting for data (needs ns-3)')}${na('Packet loss', 'Waiting for data (needs ns-3)')}`);
    const b = s.compare.benchmark, sel = $('#benchSpeed');
    if (!b) { setHTML($('#bench'), '<div class="waiting" style="height:auto;padding:14px"><b>Waiting for data</b><small>Run: python3 dashboard/export_results.py (writes results/benchmark.json)</small></div>'); sel.style.display = 'none'; return; }
    if (sel.__sig !== b.generated) { sel.__sig = b.generated; sel.innerHTML = b.speeds.map((x) => `<option value="${x}">${x} m/s</option>`).join(''); sel.value = b.speeds[Math.floor(b.speeds.length / 2)]; }
    sel.style.display = '';
    const pols = Object.keys(b.results), sp = sel.value, ms = [['ho', 'Handovers'], ['unprepared', 'Unprepared'], ['pingpong', 'Ping-pong'], ['rlf', 'Radio-link failures']];
    const cell = (p, k) => { const v = b.results[p][sp] && b.results[p][sp][k]; return v ? `${v[0].toFixed(2)} ± ${v[1].toFixed(2)}` : '-'; };
    setHTML($('#bench'), `<table class="cmp"><tr><th>Mean ± SD per run</th>${pols.map((p) => `<th>${esc(p)}</th>`).join('')}</tr>${ms.map(([k, n]) => `<tr><td>${n}</td>${pols.map((p) => `<td class="num">${cell(p, k)}</td>`).join('')}</tr>`).join('')}</table>
      <p class="note">${esc(b.source)}. Generated ${esc(b.generated)}.</p>`);
  }

  /* ------------------------------------------------------------ render + wiring */
  function render() {
    const s = S.snap;
    renderTop(s); renderBanner(s);
    if (S.hello && !V.ready) initViz(S.hello.config.cells, S.hello.config.road_len);
    if (!s) { $('#log').innerHTML = $('#log').innerHTML || '<div class="empty">Connecting to backend...</div>'; return; }
    renderViz(s); renderStrip(s); renderUE(s); renderAI(s); renderDevs(s); renderBS(s); renderMetrics(s); renderCompare(s); renderLog();
  }
  function wire() {
    $('#modeSeg').addEventListener('click', (e) => { const b = e.target.closest('button'); if (b && !b.disabled) { S.mode = b.dataset.mode; render(); } });
    $('#btnStart').onclick = () => api('/api/start', { mode: S.mode });
    $('#btnStop').onclick = () => api('/api/stop');
    $('#btnClearLog').onclick = () => { const e = S.events[S.events.length - 1]; if (e) S.clearedId = e.id; S.logSig = ''; renderLog(); };
    $('#manualToggle').onchange = (e) => api('/api/led/manual-mode', { enabled: e.target.checked }).then((ok) => { if (!ok) e.target.checked = !e.target.checked; });
    $('#manualRows').addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) api('/api/led/manual', { bs: +b.dataset.bs, state: b.dataset.st }); });
    $('#benchSpeed').onchange = () => { if (S.snap) { $('#bench').__h = null; renderCompare(S.snap); } };
    const dr = $('#drawer');
    $('#btnSettings').onclick = () => {
      const c = S.hello && S.hello.config; if (c) { $('#fPort').value = c.serial_port; $('#fBaud').value = c.baud; c.hosts.forEach((h, i) => ($('#fH' + i).value = h)); $('#fRep').checked = !!c.repeatable_demo; $('#fSmooth').checked = !!c.smooth_demo;
        const mn = $('#mapNote'); if (mn) mn.textContent = `Car motion is mapped onto the ${c.road_len} m model road: ${c.track_length_m} m of physical track, ${c.time_scale}x time scale (edit track_length_m and time_scale in config.json).`; }
      const s = S.snap; if (s) { $('#fPol').innerHTML = Object.entries(s.system.policies).map(([k, p]) => `<option value="${k}" ${p.available ? '' : 'disabled'}>${esc(p.label)}${p.available ? '' : ' (unavailable)'}</option>`).join(''); $('#fPol').value = s.system.active_policy; }
      dr.classList.add('open');
    };
    $('#btnClose').onclick = () => dr.classList.remove('open');
    $('#btnZero').onclick = () => api('/api/car/zero');
    $('#btnSave').onclick = async () => {
      const ok = await api('/api/config', { serial_port: $('#fPort').value, baud: +$('#fBaud').value, hosts: [0, 1, 2].map((i) => $('#fH' + i).value), repeatable_demo: $('#fRep').checked, smooth_demo: $('#fSmooth').checked });
      if (ok && S.snap && $('#fPol').value !== S.snap.system.active_policy) await api('/api/policy', { name: $('#fPol').value });
      if (ok) { toast('Settings saved', true); if (S.hello) { S.hello.config.serial_port = $('#fPort').value; S.hello.config.baud = +$('#fBaud').value; S.hello.config.hosts = [0, 1, 2].map((i) => $('#fH' + i).value); S.hello.config.repeatable_demo = $('#fRep').checked; S.hello.config.smooth_demo = $('#fSmooth').checked; } }
    };
  }
  wire(); render(); connect(); requestAnimationFrame(frame);
})();
