/* 轻量 SVG 图表库：折线/面积图、预测区间图、环形图、迷你趋势线。无外部依赖。 */
(function () {
  const PALETTE = ['#3b5bfd', '#ff6a3d', '#0f9f6e', '#8b5cf6', '#f59e0b', '#0ea5e9', '#e0403b', '#64748b'];
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  function niceMax(v) {
    if (!isFinite(v) || v <= 0) return 1;
    const exp = Math.floor(Math.log10(v));
    const f = v / Math.pow(10, exp);
    let nf;
    if (f <= 1) nf = 1; else if (f <= 1.5) nf = 1.5; else if (f <= 2) nf = 2; else if (f <= 2.5) nf = 2.5;
    else if (f <= 3) nf = 3; else if (f <= 4) nf = 4; else if (f <= 5) nf = 5; else if (f <= 6) nf = 6; else if (f <= 8) nf = 8; else nf = 10;
    return nf * Math.pow(10, exp);
  }

  function smoothPath(pts) {
    if (pts.length === 0) return '';
    if (pts.length === 1) return `M${pts[0][0]},${pts[0][1]}`;
    let d = `M${pts[0][0]},${pts[0][1]}`;
    for (let i = 0; i < pts.length - 1; i++) {
      const p0 = pts[Math.max(0, i - 1)], p1 = pts[i], p2 = pts[i + 1], p3 = pts[Math.min(pts.length - 1, i + 2)];
      const c1x = p1[0] + (p2[0] - p0[0]) / 6, c1y = p1[1] + (p2[1] - p0[1]) / 6;
      const c2x = p2[0] - (p3[0] - p1[0]) / 6, c2y = p2[1] - (p3[1] - p1[1]) / 6;
      d += ` C${c1x.toFixed(1)},${c1y.toFixed(1)} ${c2x.toFixed(1)},${c2y.toFixed(1)} ${p2[0].toFixed(1)},${p2[1].toFixed(1)}`;
    }
    return d;
  }

  /**
   * 折线 / 面积图
   * opts: { labels:[], series:[{name,color,values,area,dashed,width}], height, yFormat, yMax, legend:true }
   */
  function lineChart(opts) {
    const W = 760, H = opts.height || 250;
    const labels = opts.labels || [];
    const series = opts.series || [];
    const m = { l: 52, r: 18, t: opts.legend === false ? 14 : 34, b: 30 };
    const pw = W - m.l - m.r, ph = H - m.t - m.b;
    const all = series.flatMap((s) => s.values.filter((v) => v != null && isFinite(v)));
    const rawMax = opts.yMax != null ? opts.yMax : Math.max(...all, 1);
    const yMax = niceMax(rawMax * 1.05);
    const n = labels.length;
    const x = (i) => m.l + (n <= 1 ? pw / 2 : (pw * i) / (n - 1));
    const y = (v) => m.t + ph - (Math.max(0, v) / yMax) * ph;
    const yf = opts.yFormat || ((v) => (v >= 10000 ? (v / 10000).toFixed(v % 10000 === 0 ? 0 : 1) + '万' : Math.round(v).toLocaleString()));
    let svg = `<svg viewBox="0 0 ${W} ${H}" xmlns="http://www.w3.org/2000/svg" role="img">`;
    // 渐变定义
    series.forEach((s, idx) => {
      if (s.area) {
        svg += `<defs><linearGradient id="ag${idx}" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="${s.color}" stop-opacity="0.22"/><stop offset="100%" stop-color="${s.color}" stop-opacity="0.01"/></linearGradient></defs>`;
      }
    });
    // 网格 + y 轴
    const ticks = 4;
    for (let k = 0; k <= ticks; k++) {
      const v = (yMax / ticks) * k, yy = y(v);
      svg += `<line x1="${m.l}" y1="${yy.toFixed(1)}" x2="${W - m.r}" y2="${yy.toFixed(1)}" stroke="#e8edf5" stroke-width="1" ${k === 0 ? '' : 'stroke-dasharray="3 5"'}/>`;
      svg += `<text x="${m.l - 8}" y="${(yy + 4).toFixed(1)}" text-anchor="end" font-size="11" fill="#8a97ab">${esc(yf(v))}</text>`;
    }
    // x 轴标签
    const step = Math.max(1, Math.ceil(n / 7));
    for (let i = 0; i < n; i += step) {
      svg += `<text x="${x(i).toFixed(1)}" y="${H - 8}" text-anchor="middle" font-size="11" fill="#8a97ab">${esc(labels[i])}</text>`;
    }
    if (n > 1 && (n - 1) % step !== 0) {
      svg += `<text x="${x(n - 1).toFixed(1)}" y="${H - 8}" text-anchor="end" font-size="11" fill="#8a97ab">${esc(labels[n - 1])}</text>`;
    }
    // 各序列
    series.forEach((s, idx) => {
      const pts = [];
      s.values.forEach((v, i) => { if (v != null && isFinite(v)) pts.push([x(i), y(v), v, i]); });
      if (!pts.length) return;
      const d = smoothPath(pts);
      if (s.area) {
        const base = y(0);
        const areaD = `${d} L${pts[pts.length - 1][0].toFixed(1)},${base.toFixed(1)} L${pts[0][0].toFixed(1)},${base.toFixed(1)} Z`;
        svg += `<path d="${areaD}" fill="url(#ag${idx})"/>`;
      }
      svg += `<path d="${d}" fill="none" stroke="${s.color}" stroke-width="${s.width || 2.4}" stroke-linecap="round" stroke-linejoin="round" ${s.dashed ? 'stroke-dasharray="6 5"' : ''}/>`;
      if (n <= 16 || s.dots) {
        pts.forEach((p) => { svg += `<circle cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="3" fill="#fff" stroke="${s.color}" stroke-width="2"><title>${esc(labels[p[3]])} · ${esc(s.name)}：${esc(yf(p[2]))}</title></circle>`; });
      } else {
        const last = pts[pts.length - 1];
        svg += `<circle cx="${last[0].toFixed(1)}" cy="${last[1].toFixed(1)}" r="4" fill="${s.color}" stroke="#fff" stroke-width="2"><title>${esc(labels[last[3]])} · ${esc(s.name)}：${esc(yf(last[2]))}</title></circle>`;
      }
    });
    svg += '</svg>';
    let legend = '';
    if (opts.legend !== false && series.length > 1) {
      legend = '<div class="chart-legend">' + series.map((s) => `<span><i style="background:${s.color}"></i>${esc(s.name)}</span>`).join('') + '</div>';
    }
    return `<div class="chart">${legend}${svg}</div>`;
  }

  /**
   * 预测图：历史实际（实线）+ 预测（虚线）+ 80% 置信区间（色带）
   */
  function forecastChart(history, forecast, opts) {
    opts = opts || {};
    const W = 760, H = opts.height || 310;
    const m = { l: 48, r: 20, t: 30, b: 30 };
    const pw = W - m.l - m.r, ph = H - m.t - m.b;
    const hist = history || [], fc = forecast || [];
    const dates = hist.map((h) => h.date).concat(fc.map((f) => f.date));
    const n = dates.length;
    const allVals = hist.map((h) => h.qty).concat(fc.map((f) => f.upper));
    const yMax = niceMax(Math.max(...allVals, 1) * 1.08);
    const x = (i) => m.l + (n <= 1 ? 0 : (pw * i) / (n - 1));
    const y = (v) => m.t + ph - (Math.max(0, v) / yMax) * ph;
    const hi = hist.length;
    let svg = `<svg viewBox="0 0 ${W} ${H}" xmlns="http://www.w3.org/2000/svg" role="img">`;
    svg += `<defs><linearGradient id="fcBand" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#3b5bfd" stop-opacity="0.18"/><stop offset="100%" stop-color="#3b5bfd" stop-opacity="0.05"/></linearGradient></defs>`;
    for (let k = 0; k <= 4; k++) {
      const v = (yMax / 4) * k, yy = y(v);
      svg += `<line x1="${m.l}" y1="${yy.toFixed(1)}" x2="${W - m.r}" y2="${yy.toFixed(1)}" stroke="#e8edf5" ${k === 0 ? '' : 'stroke-dasharray="3 5"'}/>`;
      svg += `<text x="${m.l - 8}" y="${(yy + 4).toFixed(1)}" text-anchor="end" font-size="11" fill="#8a97ab">${Math.round(v * 100) / 100}</text>`;
    }
    const step = Math.max(1, Math.ceil(n / 7));
    for (let i = 0; i < n; i += step) {
      svg += `<text x="${x(i).toFixed(1)}" y="${H - 8}" text-anchor="middle" font-size="11" fill="#8a97ab">${dates[i].slice(5)}</text>`;
    }
    // 置信区间
    if (fc.length && hi > 0) {
      const startI = hi - 1;
      const up = [[x(startI), y(hist[hi - 1].qty)]].concat(fc.map((f, k) => [x(hi + k), y(f.upper)]));
      const lo = [[x(startI), y(hist[hi - 1].qty)]].concat(fc.map((f, k) => [x(hi + k), y(f.lower)]));
      const bandD = smoothPath(up) + ' L' + lo.slice().reverse().map((p) => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' L') + ' Z';
      svg += `<path d="${bandD}" fill="url(#fcBand)"/>`;
      // 预测区背景
      svg += `<rect x="${x(startI).toFixed(1)}" y="${m.t}" width="${(x(n - 1) - x(startI)).toFixed(1)}" height="${ph}" fill="#3b5bfd" opacity="0.025"/>`;
    }
    // 今天分界线
    if (hi > 0 && fc.length) {
      const tx = (x(hi - 1) + x(hi)) / 2;
      svg += `<line x1="${tx.toFixed(1)}" y1="${m.t - 6}" x2="${tx.toFixed(1)}" y2="${m.t + ph}" stroke="#ff6a3d" stroke-width="1.2" stroke-dasharray="4 4"/>`;
      svg += `<rect x="${(tx - 20).toFixed(1)}" y="${m.t - 20}" width="40" height="17" rx="8" fill="#fff1ec" stroke="#ffd6c6"/><text x="${tx.toFixed(1)}" y="${m.t - 8}" text-anchor="middle" font-size="10.5" fill="#d9532a" font-weight="600">今天</text>`;
    }
    // 历史线
    const hPts = hist.map((h, i) => [x(i), y(h.qty), h.qty, dates[i]]);
    if (hPts.length) {
      const hd = smoothPath(hPts);
      const base = y(0);
      svg += `<path d="${hd} L${hPts[hPts.length - 1][0].toFixed(1)},${base.toFixed(1)} L${hPts[0][0].toFixed(1)},${base.toFixed(1)} Z" fill="#0e1a2b" opacity="0.045"/>`;
      svg += `<path d="${hd}" fill="none" stroke="#0e1a2b" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>`;
    }
    // 预测线：从历史最后一点接出
    if (fc.length) {
      const fPts = [];
      if (hPts.length) fPts.push([x(hi - 1), y(hist[hi - 1].qty)]);
      fc.forEach((f, k) => fPts.push([x(hi + k), y(f.yhat)]));
      const fd = smoothPath(fPts);
      svg += `<path d="${fd}" fill="none" stroke="#3b5bfd" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="7 5"/>`;
      fc.forEach((f, k) => {
        const px = x(hi + k), py = y(f.yhat);
        svg += `<circle cx="${px.toFixed(1)}" cy="${py.toFixed(1)}" r="${k === 0 ? 3.5 : 2.8}" fill="#3b5bfd" stroke="#fff" stroke-width="1.5"><title>${f.date} 预测 ${f.yhat} 件（区间 ${f.lower} ~ ${f.upper}）</title></circle>`;
      });
      // 末端标签
      const lastF = fc[fc.length - 1];
      const lx = x(n - 1), ly = y(lastF.yhat);
      svg += `<g transform="translate(${Math.min(lx - 8, W - 70)},${Math.max(ly - 26, m.t + 2)})"><rect width="58" height="20" rx="6" fill="#3b5bfd"/><text x="29" y="14" text-anchor="middle" font-size="11" fill="#fff" font-weight="600">${lastF.yhat} 件</text></g>`;
    }
    svg += '</svg>';
    const legend = '<div class="chart-legend"><span><i style="background:#0e1a2b"></i>历史销量</span><span><i class="dash" style="border-color:#3b5bfd"></i>模型预测</span><span><i style="background:rgba(59,91,253,.18)"></i>80% 置信区间</span></div>';
    return `<div class="chart">${legend}${svg}</div>`;
  }

  /** 环形图：items [{label, value, color}] */
  function donut(items, opts) {
    opts = opts || {};
    const size = opts.size || 180, cx = size / 2, cy = size / 2;
    const r = opts.thickness ? (size / 2 - opts.thickness / 2 - 2) : size / 2 - 14;
    const th = opts.thickness || 20;
    const total = items.reduce((a, b) => a + b.value, 0) || 1;
    const C = 2 * Math.PI * r;
    let offset = 0, arcs = '';
    items.forEach((it, i) => {
      const frac = it.value / total;
      const dash = frac * C;
      const color = it.color || PALETTE[i % PALETTE.length];
      arcs += `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${color}" stroke-width="${th}" stroke-dasharray="${Math.max(0, dash - 2)} ${C - Math.max(0, dash - 2)}" stroke-dashoffset="${-offset}" stroke-linecap="butt" transform="rotate(-90 ${cx} ${cy})"><title>${esc(it.label)}：${(frac * 100).toFixed(1)}%</title></circle>`;
      offset += dash;
    });
    const center = opts.centerLabel ? `<text x="${cx}" y="${cy - 2}" text-anchor="middle" font-size="20" font-weight="700" fill="#0e1a2b">${esc(opts.centerValue || '')}</text><text x="${cx}" y="${cy + 16}" text-anchor="middle" font-size="11" fill="#8a97ab">${esc(opts.centerLabel)}</text>` : '';
    return `<svg viewBox="0 0 ${size} ${size}" class="donut-svg" role="img"><circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="#eef2f8" stroke-width="${th}"/>${arcs}${center}</svg>`;
  }

  function sparkline(values, color, width, height) {
    width = width || 96; height = height || 30;
    const vals = (values || []).filter((v) => isFinite(v));
    if (vals.length < 2) return '';
    const min = Math.min(...vals), max = Math.max(...vals), span = max - min || 1;
    const pts = vals.map((v, i) => [(i / (vals.length - 1)) * (width - 4) + 2, height - 3 - ((v - min) / span) * (height - 6)]);
    return `<svg class="spark" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}"><path d="${smoothPath(pts)}" fill="none" stroke="${color || '#3b5bfd'}" stroke-width="2" stroke-linecap="round"/></svg>`;
  }

  window.Charts = { PALETTE, lineChart, forecastChart, donut, sparkline, niceMax, esc };
})();
