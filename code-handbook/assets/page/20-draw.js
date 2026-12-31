/* Рисование: схемы по сетке, проигрыватель сценариев, круговой граф, карта площадей. */

const ruler = document.createElement('canvas').getContext('2d');
/** Делит текст на строки не шире w пикселей; слово длиннее строки не рвётся. */
function wrapText(t, w, font) {
  ruler.font = font;
  const out = []; let cur = '';
  for (const x of t.split(' ')) {
    const n = cur ? cur + ' ' + x : x;
    if (cur && ruler.measureText(n).width > w) { out.push(cur); cur = x; } else cur = n;
  }
  out.push(cur);
  return out;
}
const FONT = '"Segoe UI",system-ui,sans-serif';

/**
 * Схема по сетке: узлы d.nodes [{id,c,r,label,sub,g}], связи d.edges [{a,b,label,dash}].
 * onpick(узел) вызывается при выборе. Линия выбирается из нескольких вариантов так, чтобы не проходить сквозь
 * чужие узлы, а подпись — чтобы не ложиться на узлы и другие подписи.
 */
function drawDiagram(d, onpick) {
  const cs = [...new Set(d.nodes.map(n => n.c))].sort((a, b) => a - b), rs = [...new Set(d.nodes.map(n => n.r))].sort((a, b) => a - b);
  // шесть столбцов делаем уже, чтобы схема помещалась на обычном экране без прокрутки
  const six = cs.length > 5, NW = six ? 146 : 162, NH = 66, GX = six ? 74 : 88, GY = 58, M = 20;
  const pos = {};
  for (const n of d.nodes) pos[n.id] = { x: M + cs.indexOf(n.c) * (NW + GX), y: M + rs.indexOf(n.r) * (NH + GY), n };
  const w = 2 * M + cs.length * NW + (cs.length - 1) * GX, hh = 2 * M + rs.length * NH + (rs.length - 1) * GY;
  const uid = 'm' + (++drawDiagram.k);
  const g = s('svg', { viewBox: `0 0 ${w} ${hh}`, width: w, style: `max-width:100%;min-width:${Math.round(w * .78)}px;height:auto`, role: 'group', 'aria-label': L(d.title) },
    s('defs', {}, ['', 'h'].map(k => s('marker', { id: uid + k, viewBox: '0 0 10 10', refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: 'auto-start-reverse' }, s('path', { d: 'M0 0L10 5L0 10z', fill: k ? 'var(--accent)' : 'var(--muted)' })))));
  const boxes = Object.values(pos).map(p => ({ x: p.x, y: p.y, w: NW, h: NH, id: p.n.id }));
  const used = {}, labels = [], paths = [];
  // Смещение точки входа: несколько линий на одной стороне узла расходятся, иначе встречные стрелки сливаются
  const slot = (id, side, take) => { const k = id + side, n = used[k] || 0; if (take) used[k] = n + 1; return (n % 2 ? 1 : -1) * Math.ceil(n / 2) * (side === 'l' || side === 'r' ? 15 : 26); }, lim = (o, m) => Math.max(-m, Math.min(m, o));
  const at = (id, side) => { const p = pos[id], o = slot(id, side); const v = p.y + NH / 2 + lim(o, NH / 2 - 9), u = p.x + NW / 2 + lim(o, NW / 2 - 14); return side === 'l' ? [p.x, v] : side === 'r' ? [p.x + NW, v] : side === 't' ? [u, p.y] : [u, p.y + NH]; };
  const dir = { l: [-1, 0], r: [1, 0], t: [0, -1], b: [0, 1] };
  const bez = (p, q, a, b, k) => { const c1 = [p[0] + dir[a][0] * k, p[1] + dir[a][1] * k], c2 = [q[0] + dir[b][0] * k, q[1] + dir[b][1] * k]; return { p, c1, c2, q }; };
  const pt = (z, t) => { const u = 1 - t; return [0, 1].map(i => u * u * u * z.p[i] + 3 * u * u * t * z.c1[i] + 3 * u * t * t * z.c2[i] + t * t * t * z.q[i]); };
  const hit = (x, y, b, m) => x > b.x - m && x < b.x + b.w + m && y > b.y - m && y < b.y + b.h + m;
  for (const e of d.edges) {
    const A = pos[e.a], B = pos[e.b];
    if (!A || !B || A === B) continue;
    let best = null;
    for (const sa of 'rbtl') for (const sb of 'ltbr') {
      const p = at(e.a, sa), q = at(e.b, sb), dist = Math.hypot(p[0] - q[0], p[1] - q[1]);
      for (const k of [Math.min(90, dist * .4), 90 + dist * .25, 170 + dist * .3]) {
        const z = bez(p, q, sa, sb, k); let cost = 0, len = 0, prev = p;
        for (let i = 1; i < 32; i++) {
          const [x, y] = pt(z, i / 32);
          len += Math.hypot(x - prev[0], y - prev[1]); prev = [x, y];
          for (const b of boxes) if (hit(x, y, b, b.id === e.a || b.id === e.b ? -3 : 5)) cost += 260;
          for (const b of labels) if (hit(x, y, b, 0)) cost += 30;
          if (x < 4 || y < 4 || x > w - 4 || y > hh - 4) cost += 120;
        }
        cost += len + (dir[sa][0] * (q[0] - p[0]) + dir[sa][1] * (q[1] - p[1]) < 0 ? 90 : 0) + (dir[sb][0] * (p[0] - q[0]) + dir[sb][1] * (p[1] - q[1]) < 0 ? 90 : 0);
        if (!best || cost < best.cost) best = { cost, z, sa, sb };
      }
    }
    slot(e.a, best.sa, 1); slot(e.b, best.sb, 1);
    const z = best.z;
    const line = s('path.edge', { d: `M${z.p}C${z.c1} ${z.c2} ${z.q}`, 'marker-end': `url(#${uid})`, 'stroke-dasharray': e.dash ? '5 5' : null });
    let lab = null;
    if (e.label) {
      const tl = wrapText(L(e.label), GX - 12, '11.5px ' + FONT), tw = Math.max(...tl.map(x => ruler.measureText(x).width)) + 10, th = tl.length * 14 + 4;
      let bl = null;
      for (const t of [.5, .42, .58, .34, .66, .26, .74, .18, .82]) for (const dy of [0, -14, 14, -26, 26]) for (const dx of [0, -34, 34]) {
        const [x, y] = pt(z, t), b = { x: x - tw / 2 + dx, y: y - th / 2 + dy, w: tw, h: th };
        let c = Math.abs(t - .5) * 30 + Math.abs(dy) + Math.abs(dx) * .8;
        for (const o of [...boxes, ...labels]) if (b.x < o.x + o.w + 1 && b.x + b.w > o.x - 1 && b.y < o.y + o.h + 1 && b.y + b.h > o.y - 1) c += 1000;
        // подпись не должна закрывать чужую линию: читатель припишет её не той стрелке
        for (const q of paths) for (let i = 1; i < 24; i++) { const [px, py] = pt(q, i / 24); if (hit(px, py, b, 0)) c += 60; }
        if (b.x < 2 || b.x + tw > w - 2 || b.y < 2 || b.y + th > hh - 2) c += 1500;
        if (!bl || c < bl.c) bl = { ...b, c };
      }
      labels.push(bl);
      lab = s('g.lab', {}, s('rect', { x: bl.x, y: bl.y, width: bl.w, height: bl.h, rx: 5 }), tl.map((x, i) => s('text', { x: bl.x + bl.w / 2, y: bl.y + 13 + i * 14, 'text-anchor': 'middle' }, x)));
    }
    paths.push(z); e._ = null;
    g.append(line); (g.labs = g.labs || []).push([e, line, lab]);
  }
  const items = {};
  for (const [id, p] of Object.entries(pos)) {
    const n = p.n, big = '600 13.5px ' + FONT, tl = wrapText(L(n.label), NW - 16, big), sl = n.sub ? wrapText(L(n.sub), NW - 14, '11.5px ' + FONT) : [];
    const H = tl.length * 17 + sl.length * 14; let y = p.y + (NH - H) / 2 + 13;
    const e = s('g.node', {}, s('rect.b', { x: p.x, y: p.y, width: NW, height: NH, rx: 12, fill: `var(--f${n.g || 0})`, stroke: `var(--g${n.g || 0})` }),
      tl.map(x => { const t = s('text', { x: p.x + NW / 2, y, 'text-anchor': 'middle', 'font-size': 13.5, 'font-weight': 600 }, x); y += 17; return t; }),
      sl.map(x => { const t = s('text', { x: p.x + NW / 2, y: y - 1, 'text-anchor': 'middle', 'font-size': 11.5, style: 'fill:var(--muted)' }, x); y += 14; return t; }));
    press(e, L(n.label), () => pick(id));
    items[id] = e; g.append(e);
  }
  for (const [, , l] of g.labs || []) if (l) g.append(l);
  /** Выделяет узел и его связи, остальное приглушает. */
  function pick(id) {
    const near = new Set([id]);
    for (const [e, line, l] of g.labs || []) {
      const o = e.a === id || e.b === id;
      if (o) { near.add(e.a); near.add(e.b); }
      line.classList.toggle('hot', o); line.classList.toggle('dim', !o); line.setAttribute('marker-end', `url(#${uid}${o ? 'h' : ''})`);
      if (l) { l.classList.toggle('hot', o); l.classList.toggle('dim', !o); }
    }
    for (const k in items) { items[k].classList.toggle('sel', k === id); items[k].classList.toggle('dim', !near.has(k)); }
    onpick(pos[id].n);
  }
  return g;
}
drawDiagram.k = 0;

/** Схема с панелью пояснений под ней: выбранный узел, его текст, код и соседи. */
function diagramBlock(d) {
  const info = h('div.card', { 'aria-live': 'polite' }, h('p.muted', {}, T('tapnode')));
  const name = id => L(d.nodes.find(n => n.id === id).label);
  const g = drawDiagram(d, n => {
    const nb = d.edges.filter(e => e.a === n.id || e.b === n.id);
    info.replaceChildren(h('h3', { html: L(n.label) + (n.sub ? ' <small class="muted">' + L(n.sub) + '</small>' : '') }), h('p', { html: L(n.text) }), ...[refLine(n.ref)].filter(Boolean),
      ...(nb.length ? [h('p.muted', {}, nb.map(e => name(e.a) + ' → ' + name(e.b) + (e.label ? ' (' + L(e.label) + ')' : '')).join(' · '))] : []));
  });
  return h('section', {}, h('h2', {}, L(d.title)), h('div.dia', {}, g), info, d.note ? h('p.muted.text', { html: L(d.note) }) : null);
}

/** Проигрыватель сценария: дорожки сверху вниз, текущий шаг подсвечен, пояснение сбоку. Стрелки клавиатуры листают. */
function flowPlayer(f, key) {
  const n = f.lanes.length, CW = Math.max(158, Math.min(240, 660 / n)), RH = 74, TOP = 46, w = n * CW, hh = TOP + f.steps.length * RH + 6;
  const lx = id => f.lanes.findIndex(l => l.id === id) * CW + CW / 2;
  const g = s('svg', { viewBox: `0 0 ${w} ${hh}`, width: w, style: `max-width:100%;min-width:${Math.round(w * .92)}px;height:auto`, role: 'group', 'aria-label': L(f.title) },
    s('defs', {}, s('marker', { id: 'fl', viewBox: '0 0 10 10', refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: 'auto' }, s('path', { d: 'M0 0L10 5L0 10z', fill: 'var(--muted)' }))));
  f.lanes.forEach((l, i) => g.append(s('line', { x1: lx(l.id), x2: lx(l.id), y1: 34, y2: hh, stroke: `var(--g${i % 6})`, 'stroke-width': 2, opacity: .45 }),
    s('rect', { x: i * CW + 6, y: 4, width: CW - 12, height: 30, rx: 9, fill: `var(--f${i % 6})`, stroke: `var(--g${i % 6})` }),
    s('text', { x: lx(l.id), y: 24, 'text-anchor': 'middle', 'font-size': 13.5, 'font-weight': 600 }, L(l.label))));
  const BW = CW - 16, BH = 52, at = i => TOP + i * RH;
  const cards = f.steps.map((st, i) => {
    const x = lx(st.lane) - BW / 2, y = at(i), li = f.lanes.findIndex(l => l.id === st.lane);
    if (i) { const px = lx(f.steps[i - 1].lane), py = at(i - 1) + BH; g.append(s('path.edge', { d: `M${px} ${py}C${px} ${py + 14} ${lx(st.lane)} ${y - 14} ${lx(st.lane)} ${y - 1}`, 'marker-end': 'url(#fl)' })); }
    let size = 12.5, tl = wrapText((i + 1) + '. ' + L(st.title), BW - 14, '600 12.5px ' + FONT);
    if (tl.length > 3) { size = 11; tl = wrapText((i + 1) + '. ' + L(st.title), BW - 10, '600 11px ' + FONT); }
    const lh = size + 2.5, y0 = y + (BH - tl.length * lh) / 2 + size - 1;
    const e = s('g.node', {}, s('rect.b', { x, y, width: BW, height: BH, rx: 11, fill: `var(--f${li % 6})`, stroke: `var(--g${li % 6})` }), tl.map((t, k) => s('text', { x: x + BW / 2, y: y0 + k * lh, 'text-anchor': 'middle', 'font-size': size, 'font-weight': 600 }, t)));
    press(e, L(st.title), () => go(i)); g.append(e); return e;
  });
  let cur = 0, timer = null;
  const info = h('div', { 'aria-live': 'polite' }), box = h('div.dia', { style: 'max-height:78vh' }, g);
  const bp = h('button', { onclick: () => go(cur - 1) }, '← ' + T('prev')), bn = h('button', { onclick: () => go(cur + 1) }, T('next') + ' →'), pl = h('button', { onclick: () => timer ? halt() : run() }, T('play'));
  const halt = () => { clearInterval(timer); timer = null; pl.textContent = T('play'); };
  const run = () => { if (cur === f.steps.length - 1) go(0); timer = setInterval(() => cur < f.steps.length - 1 ? go(cur + 1) : halt(), 3800); pl.textContent = T('pause'); stopTimer = halt; };
  function go(i, quiet) {
    cur = Math.max(0, Math.min(f.steps.length - 1, i));
    const st = f.steps[cur];
    cards.forEach((c, k) => { c.classList.toggle('sel', k === cur); c.querySelectorAll('text').forEach(t => { t.style.opacity = k > cur ? .6 : 1; }); });
    bp.disabled = !cur; bn.disabled = cur === f.steps.length - 1;
    info.replaceChildren(h('p.muted.num', { style: 'text-align:left' }, `${T('step')} ${cur + 1} / ${f.steps.length} · ${L(f.lanes.find(l => l.id === st.lane).label)}`), h('h3', { style: 'margin-top:0' }, L(st.title)), h('p', { html: L(st.text) }), ...[refLine(st.ref)].filter(Boolean));
    if (!quiet) { const k = box.clientHeight / 2, sc = g.getBoundingClientRect().height / hh; box.scrollTo({ top: at(cur) * sc - k, behavior: 'smooth' }); }
    if (cur === f.steps.length - 1) mark(key);
  }
  go(0, true);
  const root = h('section', {}, h('h2', {}, L(f.title)), h('p.text', { html: L(f.intro) }), h('div.two', {}, box, h('div.card.sticky', { style: 'margin:0' }, h('div.row', { style: 'margin-top:0' }, bp, pl, bn), info)));
  root.tabIndex = -1;
  root.addEventListener('keydown', e => { if (e.key === 'ArrowRight') { e.preventDefault(); go(cur + 1); } if (e.key === 'ArrowLeft') { e.preventDefault(); go(cur - 1); } });
  return root;
}

/**
 * Круговой граф: nodes [{id,label,g,size}], edges Map 'a>b' → вес. При выборе узла исходящие связи окрашены акцентом,
 * входящие — цветом группы 2. Толщина линии — логарифм числа вызовов.
 */
function circleGraph(nodes, edges, onpick, min = 1) {
  const n = nodes.length, R = Math.max(150, Math.min(330, n * 11)), pad = n > 18 ? 130 : 78, C = R + pad, P = {};
  nodes.forEach((x, i) => { const a = -Math.PI / 2 + i * 2 * Math.PI / n; P[x.id] = { a, x: C + R * Math.cos(a), y: C + R * Math.sin(a) }; });
  const g = s('svg', { viewBox: `0 0 ${2 * C} ${2 * C}`, width: 2 * C, style: 'max-width:100%;min-width:340px;height:auto', role: 'group' });
  const E = [];
  for (const [k, w] of edges) {
    const [a, b] = k.split('>'); if (w < min || a === b || !P[a] || !P[b]) continue;
    const p = P[a], q = P[b], mx = C + (p.x + q.x - 2 * C) * .22, my = C + (p.y + q.y - 2 * C) * .22;
    const e = s('path.edge', { d: `M${p.x} ${p.y}Q${mx} ${my} ${q.x} ${q.y}`, style: `stroke-width:${(.7 + Math.log2(w) * .75).toFixed(1)}`, opacity: .5 }); g.append(e); E.push([a, b, e]);
  }
  const V = {};
  for (const x of nodes) {
    const p = P[x.id], r = 5 + Math.min(11, Math.sqrt(x.size || 1) / 9), out = r + 7, left = Math.cos(p.a) < -.01, deg = p.a * 180 / Math.PI;
    const t = s('text', { transform: n > 18 ? `translate(${C + (R + out) * Math.cos(p.a)} ${C + (R + out) * Math.sin(p.a)}) rotate(${left ? deg + 180 : deg})` : `translate(${C + (R + out) * Math.cos(p.a)} ${C + (R + out) * Math.sin(p.a) + (n > 18 ? 0 : 5 + 8 * Math.sin(p.a))})`, 'text-anchor': Math.abs(Math.cos(p.a)) < .2 && n <= 18 ? 'middle' : left ? 'end' : 'start', 'dominant-baseline': n > 18 ? 'middle' : null, 'font-size': n > 40 ? 12 : 13.5 }, x.label);
    const e = s('g.node', {}, s('circle', { cx: p.x, cy: p.y, r: r + 6, fill: 'transparent' }), s('circle', { cx: p.x, cy: p.y, r, fill: `var(--g${x.g || 0})` }), t);
    press(e, x.label, () => pick(x.id)); g.append(e); V[x.id] = e;
  }
  function pick(id) {
    const near = new Set([id]);
    for (const [a, b, e] of E) {
      const o = a === id, i = b === id; if (o) near.add(b); if (i) near.add(a);
      e.style.stroke = o ? 'var(--accent)' : i ? 'var(--g2)' : ''; e.style.opacity = o || i ? .95 : .05;
    }
    for (const k in V) V[k].classList.toggle('dim', !near.has(k));
    onpick(id);
  }
  g.pick = pick;
  return g;
}

/** Карта площадей (squarified treemap): items [{v,…}] → прямоугольники x,y,w,h в области W×H. */
function treemap(items, W0, H0) {
  const out = [], tot = items.reduce((a, b) => a + b.v, 0) || 1; let x = 0, y = 0, w = W0, hh = H0;
  const A = items.map(i => ({ i, a: i.v / tot * W0 * H0 })).sort((a, b) => b.a - a.a);
  while (A.length) {
    const side = Math.min(w, hh), row = []; let sum = 0, worst = Infinity;
    while (A.length) { const z = A[0], q = sum + z.a, big = Math.max(row[0] ? row[0].a : 0, z.a), r = Math.max(side * side * big / (q * q), q * q / (side * side * z.a)); if (r > worst) break; worst = r; sum = q; row.push(A.shift()); }
    const t = sum / side; let o = 0;
    for (const z of row) { const l = z.a / t; out.push(w >= hh ? { ...z.i, x, y: y + o, w: t, h: l } : { ...z.i, x: x + o, y, w: l, h: t }); o += l; }
    if (w >= hh) { x += t; w -= t; } else { y += t; hh -= t; }
  }
  return out;
}
