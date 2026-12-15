/* Small dependency-free SVG charts: line chart with crosshair tooltip, grouped bar chart. */
(function () {
  const W = 360, H = 150, M = { l: 40, r: 10, t: 10, b: 22 };
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

  function niceStep(span, n) {
    const raw = span / n, p = Math.pow(10, Math.floor(Math.log10(raw))), f = raw / p;
    return (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * p;
  }
  // minSpan keeps a nearly flat series from being stretched to fill the axis (and from repeating tick labels);
  // floorLo keeps a quantity that cannot be negative (loss, throughput) from getting a negative axis.
  function domain(lo, hi, minSpan, floorLo) {
    if (!isFinite(lo) || !isFinite(hi)) return [0, 1, 1];
    const span = Math.max(minSpan || 0, 1e-9);
    if (hi - lo < span) {
      if (floorLo) hi = lo + span;
      else { const c = (lo + hi) / 2; lo = c - span / 2; hi = c + span / 2; }
    }
    const step = niceStep(hi - lo, 4);
    return [Math.floor(lo / step) * step, Math.ceil(hi / step) * step, step];
  }
  const decimals = (step) => (step >= 1 ? 0 : Math.min(3, Math.ceil(-Math.log10(step) - 1e-9)));
  const fmt = (v, d) => (d === 0 ? v.toFixed(0) : (Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(d == null ? 1 : d)));

  function legend(series, extra) {
    const items = series.map((s) => `<span><i style="background:${s.color}${s.dash ? ';opacity:.8' : ''}"></i>${esc(s.name)}</span>`);
    return `<div class="ckey">${items.join('')}${extra || ''}</div>`;
  }

  function line(el, o) {
    const series = o.series.filter((s) => s.pts.length);
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    series.forEach((s) => s.pts.forEach(([x, y]) => { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }));
    if (o.ref) { y0 = Math.min(y0, o.ref.y); y1 = Math.max(y1, o.ref.y); }
    if (o.yMin != null) y0 = Math.min(y0, o.yMin);
    if (o.yMax != null) y1 = Math.max(y1, o.yMax);
    const [ya, yb, step] = domain(y0, y1, o.minSpan, o.yMin === 0);
    if (x1 - x0 < 1e-9) x1 = x0 + 1;
    const X = (x) => M.l + ((x - x0) / (x1 - x0)) * (W - M.l - M.r);
    const Y = (y) => H - M.b - ((y - ya) / (yb - ya)) * (H - M.t - M.b);
    let g = '';
    for (let v = ya; v <= yb + 1e-9; v += step) {
      g += `<line x1="${M.l}" x2="${W - M.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="#26242c" stroke-width="1"/>`
        + `<text x="${M.l - 6}" y="${Y(v) + 3.5}" text-anchor="end" font-size="10" fill="#7d776c">${fmt(v, decimals(step))}</text>`;
    }
    g += `<text x="${M.l}" y="${H - 6}" font-size="10" fill="#7d776c">${fmt(x0, 0)} s</text>`
      + `<text x="${W - M.r}" y="${H - 6}" text-anchor="end" font-size="10" fill="#7d776c">${fmt(x1, 0)} s</text>`;
    if (o.ref) {
      g += `<line x1="${M.l}" x2="${W - M.r}" y1="${Y(o.ref.y)}" y2="${Y(o.ref.y)}" stroke="#ef6a6a" stroke-width="1.2" stroke-dasharray="4 4"/>`
        + `<text x="${W - M.r}" y="${Y(o.ref.y) - 4}" text-anchor="end" font-size="9.5" fill="#ef6a6a">${esc(o.ref.label)}</text>`;
    }
    series.forEach((s) => {
      const d = s.pts.map(([x, y], i) => `${i ? 'L' : 'M'}${X(x).toFixed(1)} ${Y(y).toFixed(1)}`).join('');
      g += `<path d="${d}" fill="none" stroke="${s.color}" stroke-width="${s.width || 2}" stroke-linejoin="round" stroke-linecap="round"${s.dash ? ` stroke-dasharray="${s.dash}"` : ''}/>`;
      if (s.pts.length === 1) g += `<circle cx="${X(s.pts[0][0])}" cy="${Y(s.pts[0][1])}" r="3" fill="${s.color}"/>`;
    });
    el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(o.label || 'chart')}">${g}<g class="hov"></g></svg>`;
    el.__m = { series, X, Y, x0, x1, o };
    if (!el.__bound) {
      el.__bound = true;
      el.style.position = 'relative';
      el.addEventListener('mousemove', (e) => hover(el, e));
      el.addEventListener('mouseleave', () => { el.__hx = null; clearHover(el); });
    }
    if (el.__hx != null) drawHover(el, el.__hx);
  }

  function clearHover(el) {
    const h = el.querySelector('.hov'); if (h) h.innerHTML = '';
    const t = el.querySelector('.tip'); if (t) t.remove();
  }
  function hover(el, e) {
    const m = el.__m; if (!m) return;
    const svg = el.querySelector('svg'), r = svg.getBoundingClientRect();
    const px = ((e.clientX - r.left) / r.width) * W;
    el.__hx = m.x0 + ((px - M.l) / (W - M.l - M.r)) * (m.x1 - m.x0);
    drawHover(el, el.__hx);
  }
  function drawHover(el, hx) {
    const m = el.__m; if (!m) return;
    const rows = []; let nearest = null;
    m.series.forEach((s) => {
      let best = null;
      s.pts.forEach((p) => { if (best === null || Math.abs(p[0] - hx) < Math.abs(best[0] - hx)) best = p; });
      if (best) { rows.push({ s, p: best }); if (nearest === null || Math.abs(best[0] - hx) < Math.abs(nearest - hx)) nearest = best[0]; }
    });
    if (nearest === null) return;
    const xp = m.X(nearest);
    let g = `<line x1="${xp}" x2="${xp}" y1="${M.t}" y2="${H - M.b}" stroke="#b3ab9c" stroke-width="1" stroke-dasharray="3 3"/>`;
    rows.forEach(({ s, p }) => { g += `<circle cx="${m.X(p[0])}" cy="${m.Y(p[1])}" r="4" fill="${s.color}" stroke="#121217" stroke-width="2"/>`; });
    el.querySelector('.hov').innerHTML = g;
    let tip = el.querySelector('.tip');
    if (!tip) { tip = document.createElement('div'); tip.className = 'tip'; el.appendChild(tip); }
    const unit = m.o.unit || '';
    tip.innerHTML = `<div class="dim">t = ${nearest.toFixed(1)} s</div>` + rows.map(({ s, p }) =>
      `<div><i style="background:${s.color}"></i>${esc(s.name)}: <b class="num">${p[1].toFixed(1)}</b> ${unit}</div>`).join('');
    const rect = el.getBoundingClientRect(), svgR = el.querySelector('svg').getBoundingClientRect();
    const left = (xp / W) * svgR.width + (svgR.left - rect.left);
    tip.style.left = (left > rect.width * 0.6 ? Math.max(0, left - tip.offsetWidth - 12) : left + 12) + 'px';
    tip.style.top = '4px';
  }

  function bars(el, o) {
    const w = 460, h = 170, ml = 30, mb = 38, mt = 18, n = o.cats.length, k = o.series.length;
    const max = Math.max(1, ...o.series.flatMap((s) => s.values));
    let [, yb, step] = domain(0, max);
    if (step < 1) { step = 1; yb = Math.ceil(max); }
    const gw = (w - ml - 8) / n, bw = Math.min(26, (gw - 16) / k - 2);
    const Y = (v) => h - mb - (v / yb) * (h - mb - mt);
    let g = '';
    for (let v = 0; v <= yb + 1e-9; v += step) g += `<line x1="${ml}" x2="${w - 8}" y1="${Y(v)}" y2="${Y(v)}" stroke="#26242c"/><text x="${ml - 5}" y="${Y(v) + 3.5}" text-anchor="end" font-size="10" fill="#7d776c">${fmt(v, 0)}</text>`;
    o.cats.forEach((c, i) => {
      const cx = ml + gw * i + gw / 2, total = k * bw + (k - 1) * 2;
      o.series.forEach((s, j) => {
        const v = s.values[i], x = cx - total / 2 + j * (bw + 2), top = Y(v), base = Y(0), hh = Math.max(0, base - top);
        const rr = Math.min(4, bw / 2, hh);
        g += `<path d="M${x} ${base} V${top + rr} Q${x} ${top} ${x + rr} ${top} H${x + bw - rr} Q${x + bw} ${top} ${x + bw} ${top + rr} V${base} Z" fill="${s.color}"><title>${esc(s.name)}: ${esc(c)} = ${v}</title></path>`
          + `<text x="${x + bw / 2}" y="${top - 4}" text-anchor="middle" font-size="10.5" fill="#f1ece1" class="num">${v}</text>`;
      });
      g += `<text x="${cx}" y="${h - mb + 14}" text-anchor="middle" font-size="10.5" fill="#b3ab9c">${esc(c)}</text>`;
    });
    el.innerHTML = `<svg viewBox="0 0 ${w} ${h}" style="width:100%;height:auto;max-height:200px" role="img" aria-label="${esc(o.label || 'bar chart')}">${g}</svg>` + legend(o.series);
  }

  window.Charts = { line, bars, legend, esc };
})();
