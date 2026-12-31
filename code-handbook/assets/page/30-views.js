/* Экраны: карта системы, разделы, графы, таблицы, словарь, вопросы. */

/* Модули и слои описаны в site.json: modules {путь: {label, g}}, layers [{n, b: [{id, label, sub, href, g, mods, dirs}]} | {gate, href}]. */
const MOD = D.site.modules;
/** Модуль файла: самый длинный подходящий путь из site.modules, иначе — папка файла. */
function modOf(p) {
  let best = ''; for (const k in MOD) if ((p === k || p.startsWith(k + '/')) && k.length > best.length) best = k;
  return best || p.slice(0, Math.max(0, p.lastIndexOf('/')));
}
/** Подпись и цвет модуля; у папки без описания — её путь и нейтральный цвет. */
function modInfo(k) { return MOD[k] || { label: k, g: 5 }; }
/** Короткое имя модуля для графа: последняя часть пути. */
function modName(k) { return k.split('/').pop() || '/'; }
/** Вызовы между модулями: Map 'откуда>куда' → число пар «функция вызывает функцию». */
function modEdges() {
  if (modEdges.m) return modEdges.m;
  const m = new Map(), F = D.funcs.map(f => modOf(D.files[f[1]]));
  D.calls.forEach((c, i) => c.forEach(j => { if (F[i] !== F[j]) { const k = F[i] + '>' + F[j]; m.set(k, (m.get(k) || 0) + 1); } }));
  return modEdges.m = m;
}
const LAYERS = D.site.layers.map(l => l.gate ? l : { n: l.n, b: l.b.map(b => [b.id, b.label, b.sub, b.href, b.g || 0, b.dirs || b.mods || [], b.mods || []]) });

VIEWS[''] = m => {
  const W0 = 1000, X0 = 118, BH = 68, info = h('div.card', { 'aria-live': 'polite' }), E = modEdges(), B = {};
  const loc = ds => ds.reduce((a, d) => a + ((D.tree[d] || [0, 0])[1]), 0);
  let y = 12; const g = s('svg', { style: 'width:100%;min-width:720px;height:auto', role: 'group', 'aria-label': T('home') });
  for (const l of LAYERS) {
    if (l.gate) {
      const e = s('g.node', {}, s('rect.b', { x: X0, y: y - 2, width: W0 - X0 - 12, height: 34, rx: 10, fill: 'var(--accent)', stroke: 'var(--accent)' }), s('text', { x: (W0 + X0 - 12) / 2, y: y + 20, 'text-anchor': 'middle', 'font-size': 14.5, 'font-weight': 600, style: 'fill:var(--onaccent)' }, L(l.gate)));
      press(e, L(l.gate), () => { location.hash = l.href; }); g.append(e); y += 48; continue;
    }
    if (l.n) g.append(s('text', { x: 6, y: y + BH / 2 + 5, 'font-size': 14, style: 'fill:var(--muted)' }, wrapText(L(l.n), 104, '14px ' + FONT).map((t, i, a) => s('tspan', { x: 6, dy: i ? 17 : -(a.length - 1) * 8 }, t))));
    const w = (W0 - X0 - 12 - (l.b.length - 1) * 12) / l.b.length;
    l.b.forEach((b, i) => {
      const x = X0 + i * (w + 12), n = loc(b[5]), cap = s('text', { x: x + w - 12, y: y + BH - 11, 'text-anchor': 'end', 'font-size': 12, style: 'fill:var(--muted)' }, n ? N(Math.round(n / 1000)) + L([' тыс. строк', 'k lines']) : '');
      const e = s('g.node', {}, s('rect.b', { x, y, width: w, height: BH, rx: 13, fill: `var(--f${b[4]})`, stroke: `var(--g${b[4]})` }), s('text', { x: x + 14, y: y + 27, 'font-size': 15.5, 'font-weight': 600 }, L(b[1])), s('text', { x: x + 14, y: y + BH - 11, 'font-size': 12.5, style: 'fill:var(--muted)' }, L(b[2])), cap);
      press(e, L(b[1]), () => pick(b)); g.append(e); B[b[0]] = { b, e, cap, txt: cap.textContent };
    });
    y += BH + 14;
  }
  g.setAttribute('viewBox', `0 0 ${W0} ${y}`);
  const flow = (p, q) => p[6].reduce((a, x) => a + q[6].reduce((c, z) => c + (E.get(x + '>' + z) || 0), 0), 0);
  /** Показывает связи выбранного блока: на остальных блоках ядра — сколько вызовов туда и оттуда. */
  function pick(b) {
    const rows = [];
    for (const o of Object.values(B)) {
      const out = flow(b, o.b), inn = flow(o.b, b);
      o.e.classList.toggle('sel', o.b === b); o.e.classList.toggle('dim', o.b !== b && !out && !inn && b[6].length > 0);
      o.cap.textContent = o.b !== b && (out || inn) ? `→${out}  ←${inn}` : o.txt;
      if (o.b !== b && (out || inn)) rows.push([o.b, out, inn]);
    }
    const c = D.sections.find(x => b[3] === '#/s/' + x.id);
    info.replaceChildren(h('h3', {}, L(b[1])), c ? h('p', { html: L(c.summary) }) : null, rows.length ? h('p.muted', {}, L(['Связи по коду (сколько пар функций): ', 'Links found in code (function pairs): ']) + rows.sort((x, z) => z[1] + z[2] - x[1] - x[2]).map(r => `${L(r[0][1])} →${r[1]} ←${r[2]}`).join(' · ')) : null,
      h('p', {}, h('a', { href: b[3] }, L(['Открыть: ', 'Open: ']) + (c ? L(c.title) : L(b[1])))));
  }
  info.append(h('p', {}, L(['Нажмите на блок: появится описание, а на соседних блоках — сколько вызовов идёт к ним (→) и от них (←). Числа посчитаны по исходникам.', 'Select a block: you get a description, and the other blocks show how many calls go to them (→) and come from them (←). The numbers are counted from the source.'])));
  m.append(h('h1', {}, L(D.site.title)), h('p.lead', { html: L(D.site.lead) }),
    h('div.dia', {}, g), info, h('h2', {}, L(['С чего начать', 'Where to start'])));
  const path = D.sections;
  m.append(h('div.grid', {}, path.map((c, i) => { const n = c.topics.filter(t => done.has(c.id + '/' + t.id)).length; return h('a.card', { href: '#/s/' + c.id }, h('b', {}, (i + 1) + '. ' + L(c.title)), h('p.muted', { style: 'font-size:.92rem' }, h('span', { html: L(c.summary).split(/(?<=[.!?])\s/)[0] })), h('div.bar', { title: n + '/' + c.topics.length }, h('i', { style: `width:${100 * n / c.topics.length}%` }))); })));
};

/* ---------- раздел ---------- */
VIEWS.s = (m, id, a, b) => {
  const c = D.sections.find(x => x.id === id); if (!c) return VIEWS['']('' || m);
  const tabs = [['topics', c.topics], ['dias', c.diagrams], ['flows', c.flows], ['structs', c.structs], ['files', c.files && Object.keys(c.files).length ? Object.keys(c.files) : null]].filter(t => t[1] && t[1].length);
  const tab = tabs.some(t => t[0] === a) ? a : 'topics';
  m.append(h('h1', {}, L(c.title)), h('p.lead', { html: L(c.summary) }), h('div.tabs', {}, tabs.map(t => h('a.chip' + (t[0] === tab ? '.on' : ''), { href: `#/s/${id}/${t[0]}` }, `${T(t[0])} ${t[1].length}`)), h('a.chip', { href: '#/quiz/' + id }, T('quiz'))));
  if (tab === 'topics') {
    const i = Math.max(0, c.topics.findIndex(t => t.id === a)), t = c.topics[i], nx = c.topics[i + 1], pv = c.topics[i - 1];
    m.append(h('div.topiclist', {}, h('nav', {}, c.topics.map(x => h('a' + (x === t ? '.on' : '') + (done.has(id + '/' + x.id) ? '.done' : ''), { href: `#/s/${id}/${x.id}` }, L(x.title)))),
      h('article.text', {}, h('h2', { style: 'margin-top:0' }, L(t.title)), h('div', { html: L(t.body) }),
        h('div.row', { style: 'margin-top:28px' }, pv ? h('a.chip', { href: `#/s/${id}/${pv.id}` }, '← ' + L(pv.title)) : null, nx ? h('a.chip', { href: `#/s/${id}/${nx.id}` }, L(nx.title) + ' →') : h('a.chip', { href: `#/s/${id}/dias` }, T('dias') + ' →')))));
    mark(id + '/' + t.id);
  }
  if (tab === 'dias') { const L0 = b ? [...c.diagrams].sort((x, y) => (y.id === b) - (x.id === b)) : c.diagrams; m.append(...L0.map(diagramBlock)); }
  if (tab === 'flows') {
    const f = c.flows.find(x => x.id === b) || c.flows[0];
    m.append(h('div.row', {}, c.flows.map(x => h('a.chip' + (x === f ? '.on' : ''), { href: `#/s/${id}/flows/${x.id}` }, L(x.title)))), flowPlayer(f, id + '/f/' + f.id));
  }
  if (tab === 'structs') m.append(h('div.grid', { style: 'grid-template-columns:repeat(auto-fill,minmax(min(100%,400px),1fr))' }, c.structs.map(structCard)));
  if (tab === 'files') {
    const q = h('input', { type: 'search', placeholder: L(['Отобрать по имени или описанию', 'Filter by name or description']), 'aria-label': 'filter' }), tb = h('tbody'), rows = Object.entries(c.files);
    const draw = () => tb.replaceChildren(...rows.filter(r => (r[0] + L(r[1])).toLowerCase().includes(q.value.toLowerCase())).map(r => h('tr', {}, h('td', {}, srcLink(r[0], 0)), h('td', { html: L(r[1]) }))));
    q.oninput = draw; draw(); m.append(h('div.row', {}, q), h('div.wrap', {}, h('table', {}, tb)));
  }
};

/* ---------- структуры ---------- */
/** Структуры с пояснениями из всех разделов: имя → {text, fields, ref}; поля одинаковых структур объединяются. */
function curated() {
  if (curated.m) return curated.m;
  const m = new Map();
  for (const c of D.sections) for (const x of c.structs || []) {
    const o = m.get(x.n);
    if (!o) m.set(x.n, { ...x, sec: [c.id], fields: [...x.fields] });
    else { o.sec.push(c.id); for (const f of x.fields) if (!o.fields.some(z => z.n === f.n)) o.fields.push(f); }
  }
  return curated.m = m;
}
/** Адрес структуры; p — файл из ref: одинаковые имена есть в разных заголовках (sigaction, inode), и имени мало. */
function structHref(n, p) { const i = D.structs.findIndex(x => x[0] === n && (!p || x[1] === p)); return i < 0 ? null : '#/structs/' + i; }
/** Карточка структуры: поля с пояснениями и ссылками на структуры, на которые они указывают. */
function structCard(x) {
  return h('div.card', {}, h('h3', {}, structHref(x.n, x.ref && x.ref[0]) ? h('a', { href: structHref(x.n, x.ref && x.ref[0]) }, 'struct ' + x.n) : 'struct ' + x.n), h('p', { html: L(x.text) }), h('table', {}, h('tbody', {}, x.fields.map(f => h('tr', {}, h('td.mono', {}, f.n), h('td', {}, h('span', { html: L(f.text) }), f.to ? [' → ', structHref(f.to) ? h('a.mono', { href: structHref(f.to) }, f.to) : h('span.mono', {}, f.to)] : null))))), ...[refLine(x.ref)].filter(Boolean));
}
VIEWS.structs = (m, i) => {
  const cu = curated();
  m.append(h('h1', {}, T('structs')), h('p.lead', {}, L([`Из кода взяты ${N(D.structs.length)} структур и объединений; ${cu.size} главных — с пояснениями. Граф показывает, кто на кого указывает.`, `${N(D.structs.length)} structs and unions were taken from the code; the ${cu.size} main ones have explanations. The graph shows which points to which.`])));
  const q = h('input', { type: 'search', placeholder: L(['Имя структуры или поля', 'Struct or field name']), 'aria-label': T('structs') }), res = h('div.row');
  q.oninput = () => { const v = q.value.toLowerCase(); res.replaceChildren(...(v.length < 2 ? [] : D.structs.map((x, k) => [x, k]).filter(([x]) => x[0].toLowerCase().includes(v) || x[3].some(f => f[0].toLowerCase() === v)).sort((a, b) => a[0][0].length - b[0][0].length).slice(0, 40).map(([x, k]) => h('a.chip', { href: '#/structs/' + k }, x[0])))); };
  m.append(h('div.row', {}, q), res);
  if (i !== undefined && D.structs[i]) {
    const x = D.structs[i], k0 = cu.get(x[0]), c = k0 && k0.ref && k0.ref[0] === x[1] ? k0 : null, back = D.structs.map((z, k) => [z, k, z[3].filter(f => f[1] === x[0]).map(f => f[0])]).filter(z => z[2].length && z[1] !== +i);
    m.append(h('h2', {}, 'struct ' + x[0]), h('p', {}, srcLink(x[1], x[2])), c ? h('p.text', { html: L(c.text) }) : null,
      h('div.two', {}, h('div.wrap', { style: 'margin:0' }, h('table', {}, h('thead', {}, h('tr', {}, h('th', {}, T('field')), h('th', {}, T('points')), h('th', {}, T('meaning')))), h('tbody', {}, x[3].map(f => { const z = c && c.fields.find(k => k.n === f[0]), to = f[1] || (z && z.to); return h('tr', {}, h('td.mono', {}, f[0]), h('td.mono', {}, to ? (structHref(to) ? h('a', { href: structHref(to) }, to) : to) : ''), h('td', { html: z ? L(z.text) : '' })); })))),
        h('div.card', { style: 'margin:0' }, h('h3', {}, L(['На неё указывают', 'Pointed to by'])), back.length ? h('ul', {}, back.slice(0, 40).map(z => h('li', {}, h('a.mono', { href: '#/structs/' + z[1] }, z[0][0]), ' · ', h('span.mono', {}, z[2].join(', '))))) : h('p.muted', {}, L(['Прямых указателей struct * не найдено (могут быть через typedef).', 'No direct struct * pointers found (typedefs are not followed).'])))));
  }
  const names = [...cu.keys()], ed = new Map(), grp = Object.fromEntries(D.sections.map((c, i) => [c.id, i % 6]));
  for (const x of cu.values()) for (const f of x.fields) if (f.to && f.to !== x.n && cu.has(f.to)) ed.set(x.n + '>' + f.to, 1);
  const linked = names.filter(n => [...ed.keys()].some(k => k.split('>').includes(n))).sort((a, b) => grp[cu.get(a).sec[0]] - grp[cu.get(b).sec[0]]);
  if (linked.length) {
    const info = h('div', {}, h('p.muted', {}, T('tapnode')));
    const g = circleGraph(linked.map(n => ({ id: n, label: n, g: grp[cu.get(n).sec[0]], size: 200 })), ed, n => info.replaceChildren(structCard(cu.get(n))));
    m.append(h('h2', {}, L(['Кто на кого указывает', 'Who points to whom'])), h('div.two', {}, h('div.dia', {}, g), info));
  }
};

/* ---------- связи частей ядра ---------- */
VIEWS.kmap = (m, mod) => {
  mod = mod && mod.replaceAll('~', '/');
  let min = 3; const info = h('div'), box = h('div.dia');
  m.append(h('h1', {}, T('kmap')), h('p.lead', {}, L(['Каждая линия — вызовы функций одного модуля из другого. Толщина растёт с их числом. Косвенные вызовы через таблицы указателей сюда не входят.', 'Each line stands for calls from one module into another; thicker means more. Indirect calls through pointer tables are not included.'])));
  const top = [...new Set(D.files.map(modOf))].sort();
  const sel = h('select', { 'aria-label': 'module', onchange: e => { location.hash = '#/kmap' + (e.target.value ? '/' + e.target.value.replaceAll('/', '~') : ''); } }, h('option', { value: '' }, L(['Все модули', 'All modules'])), top.map(t => h('option', { value: t, selected: t === mod }, t)));
  const F = D.funcs.map(f => D.files[f[1]]);
  /** Самые вызываемые функции между двумя множествами: объясняет, что именно стоит за линией. */
  const tops = (from, to) => { const c = new Map(); D.calls.forEach((l, i) => { if (from(F[i])) for (const j of l) if (to(F[j])) c.set(j, (c.get(j) || 0) + 1); }); return [...c].sort((a, b) => b[1] - a[1]); };
  const list = (t, a) => [h('h4', {}, t), h('div.row', {}, a.slice(0, 14).map(([j, n]) => h('a.chip.mono', { href: '#/fn/' + j }, D.funcs[j][0] + ' ' + n)))];
  let draw;
  if (!mod) {
    const E = modEdges(), ids = top;
    draw = () => {
      const g = circleGraph(ids.map(k => ({ id: k, label: modName(k), g: modInfo(k).g, size: (D.tree[k] || [0, 1000])[1] })), E, k => {
        const o = [...E].filter(e => e[0].startsWith(k + '>')).sort((a, b) => b[1] - a[1]), i = [...E].filter(e => e[0].endsWith('>' + k)).sort((a, b) => b[1] - a[1]);
        info.replaceChildren(h('div.card', { style: 'margin:0' }, h('h3', {}, k + ' — ' + L(modInfo(k).label)), h('p', {}, h('b', { style: 'color:var(--link)' }, T('callees') + ': '), o.map(e => modName(e[0].split('>')[1]) + ' ' + e[1]).join(', ') || '—'), h('p', {}, h('b', { style: 'color:var(--g2)' }, T('callers') + ': '), i.map(e => modName(e[0].split('>')[0]) + ' ' + e[1]).join(', ') || '—'),
          ...list(L(['Чаще всего берёт у других', 'Uses most from others']), tops(f => modOf(f) === k, f => modOf(f) !== k)), ...list(L(['Чаще всего берут у него', 'Others use most from it']), tops(f => modOf(f) !== k, f => modOf(f) === k)), h('p', {}, h('a', { href: '#/kmap/' + k.replaceAll('/', '~') }, L(['Файлы внутри →', 'Files inside →'])))));
      }, min);
      box.replaceChildren(g);
    };
    info.append(h('p.muted', {}, T('tapnode')));
  } else {
    const fs = D.files.filter(f => modOf(f) === mod), E = new Map(), set = new Set(fs);
    D.calls.forEach((l, i) => { if (set.has(F[i])) for (const j of l) if (set.has(F[j]) && F[i] !== F[j]) { const k = F[i] + '>' + F[j]; E.set(k, (E.get(k) || 0) + 1); } });
    const txt = p => { for (const c of D.sections) if (c.files && c.files[p]) return L(c.files[p]); return ''; };
    min = 1;
    draw = () => box.replaceChildren(circleGraph(fs.map((p, i) => ({ id: p, label: p.split('/').pop(), g: i % 6, size: 40 * D.funcs.filter(f => D.files[f[1]] === p).length })), E, p => {
      const fn = D.funcs.map((f, i) => [f, i]).filter(([f]) => D.files[f[1]] === p);
      info.replaceChildren(h('div.card', { style: 'margin:0' }, h('h3', {}, p.split('/').pop()), h('p', { html: txt(p) }), h('p', {}, srcLink(p, 0)), ...list(L(['Берёт у соседних файлов', 'Uses from sibling files']), tops(f => f === p, f => set.has(f) && f !== p)), h('h4', {}, L(['Функции', 'Functions']) + ' ' + fn.length), h('div.row', {}, fn.map(([f, i]) => h('a.chip.mono', { href: '#/fn/' + i }, f[0])))));
    }, min));
    info.append(h('p.muted', {}, L([`Файлов: ${fs.length}. Нажмите на файл.`, `Files: ${fs.length}. Select a file.`])));
  }
  const out = h('output', {}, min), rng = h('input', { type: 'range', min: 1, max: 60, value: min, oninput: e => { min = +e.target.value; out.textContent = min; draw(); } });
  draw();
  m.append(h('div.row', {}, sel, h('label.row', { style: 'margin:0' }, L(['Показывать от', 'Show from']), rng, out, L(['вызовов', 'calls'])), h('span', {}, h('b', { style: 'color:var(--link)' }, '— ' + L(['исходящие', 'outgoing'])), ' ', h('b', { style: 'color:var(--g2)' }, '— ' + L(['входящие', 'incoming'])))), h('div.two', {}, box, h('div.sticky', {}, info)));
  if (!mod) {
    const E = modEdges(), ids = top, mx = Math.log(Math.max(...E.values()));
    m.append(h('h2', {}, L(['Та же картина таблицей', 'The same as a matrix'])), h('p.muted', {}, L(['Строка вызывает столбец.', 'The row calls the column.'])), h('div.wrap', {}, h('table', {}, h('thead', {}, h('tr', {}, h('th'), ids.map(k => h('th.num', { title: k }, modName(k))))), h('tbody', {}, ids.map(a => h('tr', {}, h('th', { title: a }, modName(a)), ids.map(b => { const v = E.get(a + '>' + b); return h('td.num', { style: v ? `background:color-mix(in srgb,var(--accent) ${Math.round(6 + 34 * Math.log(v) / mx)}%,var(--panel))` : '' }, a === b ? '·' : v || ''); })))))));
  }
};

/* ---------- функции ---------- */
/** Разворачивает косвенный вызов [таблица, операция] в имя операции и список её реализаций. */
function indirect([k, n]) {
  const t = D.tables[k];
  return { name: t.ops[n], to: t.t.map(x => [x.name, x.v[n], D.funcs.findIndex(f => f[0] === x.v[n])]) };
}
let rev = null;
/** Обратный граф: кто вызывает функцию i, включая косвенные вызовы через таблицы. */
function callersOf(i) {
  if (!rev) { rev = D.funcs.map(() => []); D.calls.forEach((l, a) => l.forEach(b => rev[b].push(a))); }
  return rev[i];
}
/** Кратчайшая цепочка вызовов от a к b (поиск в ширину; косвенные вызовы раскрываются во все реализации). */
function callPath(a, b) {
  const from = new Map([[a, null]]); let q = [a];
  while (q.length) {
    const nx = [];
    for (const i of q) {
      if (i === b) { const p = []; for (let x = [b, '']; x; x = from.get(x[0])) p.unshift(x); return p; }
      for (const j of D.calls[i]) if (!from.has(j)) { from.set(j, [i, '']); nx.push(j); }
      for (const c of D.ind[i]) { const z = indirect(c); for (const [, , j] of z.to) if (j >= 0 && !from.has(j)) { from.set(j, [i, z.name]); nx.push(j); } }
    }
    q = nx;
  }
  return null;
}
VIEWS.fn = (m, i, to) => {
  m.append(h('h1', {}, T('fn')), h('p.lead', {}, L([`${N(D.funcs.length)} функций и ${N(D.calls.reduce((a, c) => a + c.length, 0))} прямых вызовов. Найдите функцию и идите по связям.`, `${N(D.funcs.length)} functions and ${N(D.calls.reduce((a, c) => a + c.length, 0))} direct calls. Find a function and follow the links.`])));
  const pickFn = (ph, val, go) => {
    const q = h('input', { type: 'search', placeholder: ph, 'aria-label': ph, value: val || '' }), r = h('div.row');
    q.oninput = () => { const v = q.value.toLowerCase().replace(/[()]/g, ''); r.replaceChildren(...(v.length < 2 ? [] : D.funcs.map((f, k) => [f, k]).filter(([f]) => f[0].toLowerCase().includes(v)).sort((a, b) => a[0][0].length - b[0][0].length).slice(0, 24).map(([f, k]) => h('button.chip.mono', { onclick: () => go(k) }, f[0], h('small.muted', {}, ' ' + D.files[f[1]].split('/').slice(2).join('/')))))); };
    return h('div', {}, q, r);
  };
  m.append(pickFn(L(['Имя функции', 'Function name']), '', k => { location.hash = '#/fn/' + k; }));
  const f = D.funcs[i];
  if (!f) {
    // начало — функции, от которых зависят многие, и те, что сами собирают много других
    const ex = [...D.funcs.keys()].sort((a, b) => callersOf(b).length + 2 * D.calls[b].length - callersOf(a).length - 2 * D.calls[a].length).slice(0, 16);
    m.append(h('h3', {}, L(['Хорошие места для начала', 'Good places to start'])), h('div.row', {}, ex.map(k => h('a.chip.mono', { href: '#/fn/' + k }, D.funcs[k][0])))); return;
  }
  i = +i; const cs = callersOf(i), out = D.calls[i], ind = D.ind[i].map(indirect), p = D.files[f[1]];
  // Кто может прийти сюда через таблицу указателей: имя функции стоит в какой-то таблице операций
  const via = D.tables.flatMap((t, c) => t.t.flatMap(x => x.v.map((v, k) => v === f[0] && x.p === p ? c + ',' + k : null))).filter(Boolean);
  const viaCallers = [...new Set(via)].map(c => [indirect(c.split(',').map(Number)).name, D.ind.map((l, k) => l.some(z => z.join() === c) ? k : -1).filter(k => k >= 0)]);
  const col = (ks, fixed) => { const n = Math.min(ks.length, 13); return { ks: ks.slice(0, n), more: ks.length - n }; };
  const A = col(cs), Z = col(out), rows = Math.max(A.ks.length, Z.ks.length, 3), H = rows * 40 + 30, W0 = 940, cy = H / 2;
  const g = s('svg', { viewBox: `0 0 ${W0} ${H}`, style: 'width:100%;min-width:640px;height:auto', role: 'group' }, s('defs', {}, s('marker', { id: 'fa', viewBox: '0 0 10 10', refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: 'auto' }, s('path', { d: 'M0 0L10 5L0 10z', fill: 'var(--muted)' }))));
  const place = (c, x, left) => c.ks.forEach((k, r) => {
    const y = cy + (r - (c.ks.length - 1) / 2) * 40, F = D.funcs[k], gi = modInfo(modOf(D.files[F[1]])).g;
    g.append(s('path.edge', { d: left ? `M${x + 250} ${y}C${x + 310} ${y} 310 ${cy} 353 ${cy}` : `M587 ${cy}C630 ${cy} 630 ${y} ${x - 3} ${y}`, 'marker-end': 'url(#fa)' }));
    const e = s('g.node', {}, s('rect.b', { x, y: y - 16, width: 250, height: 32, rx: 9, fill: `var(--f${gi})`, stroke: `var(--g${gi})` }), s('text.mono', { x: x + 11, y: y + 4.5, 'font-size': 13 }, F[0]), s('text', { x: x + 240, y: y + 4, 'text-anchor': 'end', 'font-size': 11, style: 'fill:var(--muted)' }, F[0].length > 20 ? '' : modName(modOf(D.files[F[1]]))));
    press(e, F[0], () => { location.hash = '#/fn/' + k; }); g.append(e);
  });
  place(A, 6, true); place(Z, 684, false);
  g.append(s('rect', { x: 356, y: cy - 25, width: 231, height: 50, rx: 12, fill: 'var(--accent)' }), s('text.mono', { x: 471, y: cy + 6, 'text-anchor': 'middle', 'font-size': f[0].length > 22 ? 12 : 15, 'font-weight': 600, style: 'fill:var(--onaccent)' }, f[0]));
  const chips = ks => h('div.row', {}, ks.map(k => h('a.chip.mono', { href: '#/fn/' + k }, D.funcs[k][0])));
  let desc = ''; for (const c of D.sections) if (c.files && c.files[p]) desc = L(c.files[p]);
  m.append(h('h2', {}, f[0] + '()'), h('p', {}, srcLink(p, f[2]), f[3] ? h('span.muted', {}, L([' · видна только в своём файле (static)', ' · visible only in its file (static)'])) : null, ' ', h('span.muted', { html: desc ? '— ' + desc : '' })),
    h('div.row', { style: 'justify-content:space-between' }, h('b', {}, T('callers') + ' ' + cs.length), h('b', {}, T('callees') + ' ' + out.length)), h('div.dia', {}, g),
    A.more ? h('details', {}, h('summary', {}, L(['Все, кто вызывает', 'All callers'])), chips(cs)) : null, Z.more ? h('details', {}, h('summary', {}, L(['Все, кого вызывает', 'All callees'])), chips(out)) : null,
    ind.length ? h('div.card', {}, h('h3', {}, L(['Косвенные вызовы: функция выбирается по таблице', 'Indirect calls: the function is chosen from a table'])), ind.map(z => h('p', {}, h('b.mono', {}, z.name), ' → ', z.to.filter(t => t[2] >= 0 && !EMPTY.test(t[1])).map(t => [h('a.mono', { href: '#/fn/' + t[2] }, t[1]), ' ']), ))) : null,
    viaCallers.length ? h('div.card', {}, h('h3', {}, L(['Вызывают через таблицу', 'Called through a table'])), viaCallers.map(([n, k]) => h('p', {}, h('b.mono', {}, n), ' ← ', k.slice(0, 40).map(x => [h('a.mono', { href: '#/fn/' + x }, D.funcs[x][0]), ' '])))) : null,
    !cs.length && !viaCallers.length ? h('p.muted.text', {}, L(['Прямых вызовов не найдено. Обычно это значит, что адрес функции лежит в таблице, передаётся как обратный вызов, функция — обработчик прерывания или её зовут из ассемблера.', 'No direct callers found. Usually the address sits in a table or is passed as a callback, the function is an interrupt handler, or it is called from assembly.'])) : null);
  const res = h('div');
  const showPath = k => { const z = callPath(i, k); res.replaceChildren(z ? h('p', {}, z.map((x, n) => [n ? h('span.muted', {}, z[n - 1][1] ? ` →(${z[n - 1][1]})→ ` : ' → ') : null, h('a.mono', { href: '#/fn/' + x[0] }, D.funcs[x[0]][0])])) : h('p.muted', {}, L(['Цепочки прямых и табличных вызовов нет.', 'There is no chain of direct or table calls.']))); };
  m.append(h('div.card', {}, h('h3', {}, L(['Как отсюда дойти до…', 'How to get from here to…'])), pickFn(L(['Имя целевой функции', 'Target function name']), '', showPath), res));
  if (to && D.funcs[to]) showPath(+to);
};

/* ---------- таблицы операций ---------- */
/* Имена заглушек: ячейка с таким именем значит «не поддерживается»; своё выражение — site.empty. */
const EMPTY = new RegExp(D.site.empty || 'nosys|nullsys|nodev|nulldev|unsupported|^(NULL|0|nullptr|—)$', 'i');
VIEWS.ops = (m, id) => {
  const t = D.tables.find(x => x.id === id) || D.tables[0]; if (!t) return VIEWS[''](m);
  m.append(h('h1', {}, T('ops')), h('div.tabs', {}, D.tables.map(x => h('a.chip' + (x === t ? '.on' : ''), { href: '#/ops/' + x.id }, L(x.title)))), h('p.lead', { html: L(t.text) }), h('p', {}, srcLink(t.p, t.l)),
    h('div.wrap', { style: 'max-height:75vh' }, h('table', {}, h('thead', {}, h('tr', {}, h('th', {}, L(['Операция', 'Operation'])), t.t.map(x => h('th', {}, x.name)))), h('tbody', {}, t.ops.map((o, r) => h('tr', {}, h('th.mono', {}, o), t.t.map(x => { const v = x.v[r], i = D.funcs.findIndex(f => f[0] === v && D.files[f[1]] === x.p), j = i < 0 ? D.funcs.findIndex(f => f[0] === v) : i; return h('td.mono', { style: EMPTY.test(v) ? 'color:var(--muted);opacity:.65' : 'background:var(--f0)' }, j < 0 || EMPTY.test(v) ? v : h('a', { href: '#/fn/' + j }, v)); })))))));
};

/* ---------- дерево исходников ---------- */
VIEWS.tree = (m, ...a) => {
  const p = D.tree[a.join('/')] ? a.join('/') : '', txt = x => { for (const c of D.sections) if (c.files && c.files[x]) return L(c.files[x]); return ''; };
  const kids = Object.keys(D.tree).filter(k => k && k.slice(0, Math.max(0, k.lastIndexOf('/'))) === p).map(k => ({ id: k, v: D.tree[k][1], n: k.split('/').pop() })).filter(k => k.v), own = D.tree[p][1] - kids.reduce((x, k) => x + k.v, 0);
  const W0 = 1000, H0 = 520, it = own > 0 && kids.length ? [...kids, { id: '', v: own, n: L(['файлы здесь', 'files here']) }] : kids, info = h('p', { 'aria-live': 'polite', html: txt(p) || '&nbsp;' });
  m.append(h('h1', {}, T('tree')), h('p.lead', {}, L(['Площадь — число строк. Нажмите на папку, чтобы войти.', 'Area is the number of lines. Select a directory to enter it.'])),
    h('p', {}, h('a', { href: '#/tree' }, D.site.brand), p ? p.split('/').map((x, i, q) => [' / ', h('a', { href: '#/tree/' + q.slice(0, i + 1).join('/') }, x)]) : null, h('span.muted', {}, ` — ${N(D.tree[p][0])} ${L(['файлов', 'files'])}, ${N(D.tree[p][1])} ${T('lines')} `), D.site.repo ? srcLink(p, 0, L(['открыть', 'open'])) : null), info);
  if (it.length) {
    const g = s('svg', { viewBox: `0 0 ${W0} ${H0}`, style: 'width:100%;min-width:620px;height:auto', role: 'group' });
    treemap(it, W0, H0).forEach((b, i) => {
      const e = s('g', {}, s('rect.b', { x: b.x + 1.5, y: b.y + 1.5, width: Math.max(1, b.w - 3), height: Math.max(1, b.h - 3), rx: 7, fill: `var(--f${i % 6})`, stroke: `var(--g${i % 6})` }));
      ruler.font = '600 13px ' + FONT; const fit = ruler.measureText(b.n).width < b.w - 12;
      if (fit && b.h > 22) e.append(s('text', { x: b.x + 8, y: b.y + 19, 'font-size': 13, 'font-weight': 600 }, b.n));
      if (fit && b.h > 42 && b.w > 60) e.append(s('text', { x: b.x + 8, y: b.y + 35, 'font-size': 11.5, style: 'fill:var(--muted)' }, N(b.v)));
      e.append(s('title', {}, b.n + ' — ' + N(b.v)));
      if (b.id) { e.setAttribute('class', 'node'); press(e, b.n, () => { location.hash = '#/tree/' + b.id; }); const f = () => { info.innerHTML = '<b>' + b.id + '</b> — ' + (txt(b.id) || N(b.v) + ' ' + T('lines')); }; e.addEventListener('mouseenter', f); e.addEventListener('focus', f); }
      g.append(e);
    });
    m.append(h('div.dia', {}, g));
  }
  const files = D.sections.flatMap(c => Object.entries(c.files || {})).filter(([k]) => k.slice(0, k.lastIndexOf('/')) === p && k !== p);
  if (files.length || kids.length) m.append(h('div.wrap', {}, h('table', {}, h('tbody', {}, [...new Map([...kids.sort((x, y) => y.v - x.v).map(k => [k.id, k]), ...files.map(([k]) => [k, D.tree[k] ? { v: D.tree[k][1] } : {}])])].map(([k, v]) => h('tr', {}, h('td.mono', {}, D.tree[k] ? h('a', { href: '#/tree/' + k }, k.split('/').pop() + '/') : srcLink(k, 0, k.split('/').pop())), h('td.num', {}, v.v ? N(v.v) : ''), h('td', { html: txt(k) })))))));
};

/* ---------- словарь, вопросы, о справочнике ---------- */
VIEWS.gloss = (m, sel) => {
  const g = new Map(); for (const c of D.sections) for (const x of c.glossary || []) if (!g.has(x.t.toLowerCase())) g.set(x.t.toLowerCase(), [x, c]);
  const q = h('input', { type: 'search', placeholder: T('gloss'), 'aria-label': T('gloss'), value: sel || '' }), box = h('div.wrap');
  const draw = () => { const v = q.value.toLowerCase(); box.replaceChildren(h('table', {}, h('tbody', {}, [...g.values()].filter(([x]) => (term(x) + ' ' + x.t + ' ' + L(x)).toLowerCase().includes(v)).sort((a, b) => term(a[0]).localeCompare(term(b[0]))).map(([x, c]) => h('tr', {}, h('td', { style: 'min-width:130px' }, h('b', {}, term(x))), h('td', { html: L(x) }), h('td', {}, h('a', { href: '#/s/' + c.id }, L(c.title)))))))); };
  q.oninput = draw; draw(); m.append(h('h1', {}, T('gloss')), h('p.lead', {}, N(g.size) + ' ' + L(['терминов из всех разделов.', 'terms from all chapters.'])), h('div.row', {}, q), box);
};
VIEWS.quiz = (m, id) => {
  const c = D.sections.find(x => x.id === id), res = mem.get('quiz', {});
  m.append(h('h1', {}, T('quiz')), h('div.tabs', {}, D.sections.filter(x => (x.quiz || []).length).map(x => h('a.chip' + (x === c ? '.on' : ''), { href: '#/quiz/' + x.id }, L(x.title) + (res[x.id] !== undefined ? ` ${res[x.id]}/${x.quiz.length}` : '')))));
  if (!c) { m.append(h('p.lead', {}, L(['Выберите раздел. Лучший результат запоминается в этом браузере.', 'Choose a chapter. Your best result is kept in this browser.']))); return; }
  let ok = 0, n = 0; const sum = h('p.big', { 'aria-live': 'polite' });
  m.append(...c.quiz.map((z, i) => {
    const why = h('p', { hidden: true, html: L(z.why) }), bs = z.o.map((o, k) => h('button', { html: L(o), onclick: () => { bs.forEach((b, j) => { b.disabled = true; b.style.opacity = 1; if (j === z.a) b.classList.add('good'); else if (j === k) b.classList.add('bad'); }); why.hidden = false; n++; if (k === z.a) ok++; if (n === c.quiz.length) { sum.textContent = L(['Верно ', 'Correct: ']) + ok + L([' из ', ' of ']) + n; res[id] = Math.max(res[id] || 0, ok); mem.set('quiz', res); } } }));
    return h('div.card.quiz.text', {}, h('p', {}, h('b', { html: (i + 1) + '. ' + L(z.q) })), bs, why);
  }), sum, h('button', { onclick: route }, T('reset')));
};
VIEWS.about = m => m.append(h('h1', {}, T('about')), h('div.text', { html: L(D.site.about) + L([
  '<h2>Чего граф вызовов не видит</h2><ul><li>Условная сборка: учтены все ветки <code>#ifdef</code> сразу.</li><li>Вызовы через адрес функции: обратные вызовы, прерывания, таблицы, не описанные в справочнике.</li><li>Вызовы, спрятанные в макросах, и вызовы из ассемблера.</li><li>Имя с несколькими равноправными определениями пропущено, чтобы не гадать.</li></ul>',
  '<h2>What the call graph cannot see</h2><ul><li>Conditional builds: all <code>#ifdef</code> branches are counted at once.</li><li>Calls through a function address: callbacks, interrupts, tables not described here.</li><li>Calls hidden in macros and calls made from assembly.</li><li>A name with several equal definitions is skipped rather than guessed.</li></ul>']) }),
  h('button', { onclick: () => { done.clear(); mem.set('done', []); mem.set('quiz', {}); route(); } }, L(['Сбросить отметки о прочитанном и результаты', 'Clear reading marks and results'])));
VIEWS.labs = (m, k) => {
  const x = LABS[k];
  if (!x) { m.append(h('h1', {}, T('labs')), h('div.grid', {}, Object.entries(LABS).map(([i, z]) => h('a.card', { href: '#/labs/' + i }, h('b', {}, L(z.title)), h('p.muted', {}, L(z.lead)))))); return; }
  m.append(h('p', {}, h('a', { href: '#/labs' }, '← ' + T('labs'))), h('h1', {}, L(x.title)), h('p.lead', {}, L(x.lead))); x.f(m);
};
