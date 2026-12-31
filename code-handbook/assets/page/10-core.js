'use strict';
/* Основа страницы: темы, языки, память браузера, построение элементов, поиск, маршруты. */

/* ---------- память ---------- */
/** Настройки и отметки «прочитано» в localStorage; при запрете хранилища (частный режим) страница работает без них. */
const mem = {
  get(k, d) { try { const v = localStorage.getItem(D.site.id + '.' + k); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem(D.site.id + '.' + k, JSON.stringify(v)); } catch { /* хранилище закрыто — не мешаем работе */ } },
};

/* ---------- темы ---------- */
/* Единственное место с цветами. g — шесть цветов групп на схемах; заливка узла получается подмешиванием g к фону,
   поэтому обычный цвет текста остаётся читаемым на любом узле. */
const THEMES = [
  { id: 'light', n: ['Светлая', 'Light'], d: 0, bg: '#f4f6f8', panel: '#ffffff', panel2: '#e9edf2', line: '#ccd4dd', text: '#1b2430', muted: '#566373', accent: '#0f6e84', g: ['#2f6fb5', '#1f8a70', '#b5651d', '#8a4fa3', '#b23a48', '#6b7683'] },
  { id: 'paper', n: ['Бумага', 'Paper'], d: 0, bg: '#f3eee2', panel: '#fbf8f0', panel2: '#e9e1cf', line: '#d3c8b0', text: '#2f2a20', muted: '#6b6250', accent: '#8a3b1e', g: ['#3f6791', '#4f7a3a', '#a8611b', '#7d4f86', '#a33b34', '#7a705c'] },
  { id: 'sollight', n: ['Solarized Light', 'Solarized Light'], d: 0, bg: '#fdf6e3', panel: '#fffbf0', panel2: '#eee8d5', line: '#d8d0b8', text: '#2c4a53', muted: '#586e75', accent: '#1a6fa8', g: ['#268bd2', '#859900', '#b58900', '#6c71c4', '#dc322f', '#657b83'] },
  { id: 'github', n: ['GitHub Light', 'GitHub Light'], d: 0, bg: '#f6f8fa', panel: '#ffffff', panel2: '#eaeef2', line: '#d0d7de', text: '#1f2328', muted: '#59636e', accent: '#0969da', g: ['#0969da', '#1a7f37', '#9a6700', '#8250df', '#cf222e', '#656d76'] },
  { id: 'mint', n: ['Мята', 'Mint'], d: 0, bg: '#edf5f1', panel: '#fafdfb', panel2: '#dcebe4', line: '#bfd5cb', text: '#16302a', muted: '#4b665d', accent: '#13694f', g: ['#2b6ca3', '#23855f', '#a9691a', '#7b52a0', '#b1404a', '#5f736c'] },
  { id: 'dark', n: ['Тёмная', 'Dark'], d: 1, bg: '#12161c', panel: '#1a2028', panel2: '#252d38', line: '#36414e', text: '#e3e8ee', muted: '#9caaba', accent: '#4fb3c8', g: ['#5b9bd8', '#4bb795', '#dc9a4c', '#b98ad0', '#e07782', '#93a1b0'] },
  { id: 'graphite', n: ['Графит', 'Graphite'], d: 1, bg: '#1e1e1e', panel: '#272727', panel2: '#333333', line: '#474747', text: '#e6e6e6', muted: '#ababab', accent: '#e0a458', g: ['#7ba7d1', '#86b97a', '#e0a458', '#bb93c9', '#dd7f74', '#a5a5a5'] },
  { id: 'nord', n: ['Nord', 'Nord'], d: 1, bg: '#2e3440', panel: '#353c4a', panel2: '#434c5e', line: '#566179', text: '#eceff4', muted: '#b6c1d3', accent: '#88c0d0', g: ['#81a1c1', '#a3be8c', '#ebcb8b', '#b48ead', '#d5818a', '#a9b5c9'] },
  { id: 'dracula', n: ['Dracula', 'Dracula'], d: 1, bg: '#232530', panel: '#2b2d3b', panel2: '#3a3d50', line: '#50556f', text: '#f4f4ef', muted: '#b3b9d3', accent: '#bd93f9', g: ['#8be9fd', '#50fa7b', '#ffb86c', '#bd93f9', '#ff7979', '#9aa3c4'] },
  { id: 'onedark', n: ['One Dark', 'One Dark'], d: 1, bg: '#22262d', panel: '#292e36', panel2: '#363c47', line: '#4a5260', text: '#dfe3ea', muted: '#a4adbb', accent: '#61afef', g: ['#61afef', '#98c379', '#e5c07b', '#c678dd', '#e8757f', '#9aa5b5'] },
  { id: 'soldark', n: ['Solarized Dark', 'Solarized Dark'], d: 1, bg: '#002b36', panel: '#073642', panel2: '#114652', line: '#2a5d69', text: '#e4ddc8', muted: '#a3b3b3', accent: '#3fa7e0', g: ['#268bd2', '#9bb000', '#cf9f10', '#8589d8', '#ea5f5c', '#93a1a1'] },
];

/** Относительная яркость цвета #rrggbb по WCAG. */
function lum(c) {
  return [1, 3, 5].map(i => parseInt(c.slice(i, i + 2), 16) / 255).map(v => v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4)
    .reduce((s, v, i) => s + v * [.2126, .7152, .0722][i], 0);
}
/** Контраст двух цветов (1…21). */
function contrast(a, b) { const x = lum(a), y = lum(b); return (Math.max(x, y) + .05) / (Math.min(x, y) + .05); }
/** Чёрный или белый текст — что читается на цвете c. */
function on(c) { return contrast(c, '#ffffff') > contrast(c, '#111111') ? '#ffffff' : '#111111'; }

let theme = THEMES.find(t => t.id === mem.get('theme', '')) || THEMES[matchMedia('(prefers-color-scheme: dark)').matches ? 5 : 0];
let lang = mem.get('lang', (navigator.language || 'ru').startsWith('ru') ? 'ru' : 'en');

/** Применяет тему: переменные CSS и запоминание последней светлой/тёмной — их чередует кнопка на главном экране. */
function applyTheme(t) {
  theme = t;
  const s = document.documentElement.style;
  for (const k of ['bg', 'panel', 'panel2', 'line', 'text', 'muted', 'accent']) s.setProperty('--' + k, t[k]);
  s.setProperty('--onaccent', on(t.accent));
  s.setProperty('--link', t.accent);
  s.setProperty('--ok', t.d ? '#6fc28b' : '#1f7a43');
  s.setProperty('--bad', t.d ? '#ee8a88' : '#b3312f');
  t.g.forEach((c, i) => { s.setProperty('--g' + i, c); s.setProperty('--f' + i, mix(c, t.panel, t.d ? .22 : .16)); });
  s.colorScheme = t.d ? 'dark' : 'light';
  mem.set('theme', t.id); mem.set(t.d ? 'dark' : 'lightT', t.id);
  const b = document.getElementById('theme');
  b.textContent = t.d ? '☀' : '☾'; b.setAttribute('aria-label', T(t.d ? 'toLight' : 'toDark')); b.title = b.getAttribute('aria-label');
}
/** Смесь двух цветов: k — доля первого. */
function mix(a, b, k) {
  return '#' + [1, 3, 5].map(i => Math.round(parseInt(a.slice(i, i + 2), 16) * k + parseInt(b.slice(i, i + 2), 16) * (1 - k)).toString(16).padStart(2, '0')).join('');
}

/* ---------- слова интерфейса ---------- */
const W = {
  brand: ['изнутри', 'from the inside'], search: ['Поиск: функция, структура, вызов, термин…', 'Search: function, struct, syscall, term…'],
  look: ['Оформление', 'Appearance'], toLight: ['Светлая тема', 'Light theme'], toDark: ['Тёмная тема', 'Dark theme'], close: ['Закрыть', 'Close'],
  home: ['Карта системы', 'System map'], learn: ['Разделы', 'Chapters'], explore: ['Зависимости', 'Dependencies'], tables: ['Таблицы', 'Tables'], practice: ['Практика', 'Practice'],
  kmap: ['Связи модулей', 'Module graph'], fn: ['Функции и вызовы', 'Functions and calls'], structs: ['Структуры данных', 'Data structures'],
  ops: ['Таблицы операций', 'Operation tables'], tree: ['Дерево исходников', 'Source tree'],
  gloss: ['Словарь', 'Glossary'], labs: ['Модели', 'Simulators'], quiz: ['Вопросы', 'Quiz'], about: ['О справочнике', 'About'],
  topics: ['Темы', 'Topics'], dias: ['Схемы', 'Diagrams'], flows: ['По шагам', 'Step by step'], files: ['Файлы', 'Files'], nothing: ['Ничего не найдено', 'Nothing found'],
  prev: ['Назад', 'Back'], next: ['Дальше', 'Next'], play: ['Пуск', 'Play'], pause: ['Пауза', 'Pause'], reset: ['Сначала', 'Reset'], step: ['Шаг', 'Step'],
  tapnode: ['Нажмите на узел, чтобы узнать, что это.', 'Select a node to see what it is.'], callers: ['Кто вызывает', 'Called by'], callees: ['Что вызывает', 'Calls'],
  lines: ['строк', 'lines'], all: ['Все', 'All'], source: ['Исходник', 'Source'], points: ['указывает на', 'points to'], field: ['Поле', 'Field'], meaning: ['Смысл', 'Meaning'],
};
/** Надпись интерфейса по ключу на текущем языке. */
function T(k) { return W[k][lang === 'ru' ? 0 : 1]; }
/** Двуязычный текст: {ru,en} из содержания или пара [ru,en] из кода страницы. */
function L(o) { return !o ? '' : typeof o === 'string' ? o : Array.isArray(o) ? o[lang === 'ru' ? 0 : 1] : o[lang]; }
/** Термин словаря на текущем языке: записи вида «суперблок (superblock)» и «описатель файла / file handle» делятся пополам. */
function term(x) { const m = x.t.match(/^(.*[а-яё].*?)\s*(?:\((.+)\)|\/\s*(.+))$/i); return !m ? x.t : lang === 'ru' ? m[1].trim() : m[2] || m[3]; }
/** Число с разделителем разрядов текущего языка. */
function N(n) { return n.toLocaleString(lang === 'ru' ? 'ru-RU' : 'en-US'); }

/* ---------- элементы ---------- */
/* append и replaceChildren превращают null в текст «null». Здесь необязательные части экрана пишутся как «условие ? узел : null»,
   поэтому оба метода один раз учим пропускать пустое и раскрывать вложенные списки. */
for (const k of ['append', 'replaceChildren']) {
  const real = Element.prototype[k];
  Element.prototype[k] = function (...a) { return real.apply(this, a.flat(9).filter(x => x !== null && x !== undefined && x !== false)); };
}
const NS = 'http://www.w3.org/2000/svg';
/** Создаёт элемент: h('a.btn', {href}, 'текст', узел…). on* — обработчик, html — готовая разметка из содержания. */
function h(tag, at, ...kids) { return fill(document.createElement(tag.split('.')[0]), tag, at, kids); }
/** То же для SVG. */
function s(tag, at, ...kids) { return fill(document.createElementNS(NS, tag.split('.')[0]), tag, at, kids); }
function fill(e, tag, at, kids) {
  const c = tag.split('.').slice(1).join(' ');
  if (c) e.setAttribute('class', c);
  for (const [k, v] of Object.entries(at || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === 'html') { e.innerHTML = v; links(e); } else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? '' : v);
  }
  for (const x of kids.flat(3)) if (x !== null && x !== undefined && x !== false) e.append(x);
  return e;
}
/** Делает элемент SVG «кнопкой» и для мыши, и для клавиатуры. */
function press(e, label, fn) {
  e.setAttribute('tabindex', 0); e.setAttribute('role', 'button'); e.setAttribute('aria-label', label);
  e.addEventListener('click', fn);
  e.addEventListener('keydown', ev => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); fn(ev); } });
  return e;
}

/* ---------- ссылки на исходники ---------- */
const LABS = {};        // модели: файл 60-labs.js проекта дописывает LABS.имя = {title, lead, f}
/** Адрес строки исходника: site.repo — начало адреса просмотра файлов (…/blob/main/); пусто — ссылок нет, виден только путь. real — настоящее имя файла там, где на диске Windows оно изменено. */
function srcUrl(p, line) {
  if (!D.site.repo) return null;
  const r = D.real[p] || p;
  return D.site.repo + r.split('/').map(encodeURIComponent).join('/') + (line ? '#L' + line : '');
}
/** Внешняя ссылка «файл:строка». */
function srcLink(p, line, label) {
  if (!D.site.repo) return h('span.mono', {}, label || p + (line ? ':' + line : ''));
  return h('a.mono', { href: srcUrl(p, line), target: '_blank', rel: 'noopener', title: T('source') }, label || p + (line ? ':' + line : ''), ' ↗');
}
/** Стрелки ↗ в текстах содержания получают адрес здесь: он зависит от таблицы настоящих имён. */
function links(root) {
  root.querySelectorAll('a.src[data-s]').forEach(a => {
    const m = a.dataset.s.match(/^(.*):(\d+)$/);
    if (!D.site.repo) { a.textContent = '°'; return; }       // путь и строка остаются во всплывающей подсказке
    a.href = srcUrl(m[1], +m[2]); a.target = '_blank'; a.rel = 'noopener';
  });
}
/** Ссылка из поля ref содержания: [путь, строка, номер функции]. */
function refLine(r) {
  if (!r) return null;
  return h('p', {}, r[2] >= 0 ? [h('a.ref', { href: '#/fn/' + r[2] }, D.funcs[r[2]][0] + '()'), ' — '] : null, srcLink(r[0], r[1]));
}

/* ---------- прочитанное ---------- */
const done = new Set(mem.get('done', []));
/** Отмечает тему, схему или сценарий прочитанным; по отметкам считается прогресс раздела. */
function mark(k) { if (!done.has(k)) { done.add(k); mem.set('done', [...done]); side(); } }

/* ---------- маршруты ---------- */
const VIEWS = {};       // имя → функция(аргументы) — заполняют остальные файлы страницы
let stopTimer = null;   // остановка проигрывателя при уходе со страницы, чтобы он не рисовал в чужом разделе
/** Рисует экран по адресу после «#». Неизвестный адрес ведёт на карту системы. */
function route() {
  if (stopTimer) { stopTimer(); stopTimer = null; }
  const a = decodeURIComponent(location.hash.slice(2)).split('/');
  const m = document.getElementById('main');
  m.replaceChildren();
  document.body.classList.remove('nav');
  (VIEWS[a[0]] || VIEWS[''])(m, ...a.slice(1));
  side();
  document.getElementById('hits').hidden = true;
}
/** Меню слева: разделы с прогрессом, графы, таблицы, практика. */
function side() {
  const cur = location.hash || '#/';
  const item = (href, label, n) => h('a' + (cur === href || (href !== '#/' && cur.startsWith(href + '/')) ? '.on' : ''), { href }, label, n ? h('small', {}, n) : null);
  const prog = c => { const all = c.topics.length + (c.flows || []).length, n = [...c.topics.map(t => c.id + '/' + t.id), ...(c.flows || []).map(f => c.id + '/f/' + f.id)].filter(k => done.has(k)).length; return n + '/' + all; };
  document.getElementById('side').replaceChildren(
    item('#/', T('home')),
    h('h4', {}, T('learn')), ...D.sections.map(c => item('#/s/' + c.id, L(c.title), prog(c))),
    h('h4', {}, T('explore')), ...['kmap', 'fn', 'structs', 'tree'].map(k => item('#/' + k, T(k))),
    h('h4', {}, T('tables')), ...[D.tables.length && 'ops', 'gloss'].filter(Boolean).map(k => item('#/' + k, T(k))),
    h('h4', {}, T('practice')), ...[Object.keys(LABS).length && 'labs', 'quiz', 'about'].filter(Boolean).map(k => item('#/' + k, T(k))));
}

/* ---------- поиск ---------- */
let index = null;
/** Строит список для поиска при первом обращении: [слово, пояснение, адрес, вес]. Меньший вес — выше в выдаче. */
function buildIndex() {
  index = [];
  for (const c of D.sections) {
    for (const t of c.topics) index.push([L(t.title), L(c.title), `#/s/${c.id}/${t.id}`, 0, L(t.body).replace(/<[^>]+>/g, ' ').toLowerCase()]);
    for (const f of c.flows || []) index.push([L(f.title), L(c.title) + ' · ' + T('flows'), `#/s/${c.id}/flows/${f.id}`, 0]);
    for (const d of c.diagrams || []) index.push([L(d.title), L(c.title) + ' · ' + T('dias'), `#/s/${c.id}/dias/${d.id}`, 0]);
    for (const g of c.glossary || []) index.push([term(g), L(g), '#/gloss/' + encodeURIComponent(term(g)), 1]);
    for (const [p, t] of Object.entries(c.files || {})) index.push([p, L(t), '#/tree/' + (D.tree[p] ? p : p.split('/').slice(0, -1).join('/')), 4]);
  }
  for (const [k, v] of Object.entries(LABS)) index.push([L(v.title), T('labs'), '#/labs/' + k, 1]);
  D.structs.forEach((x, i) => index.push(['struct ' + x[0], x[1], '#/structs/' + i, 3]));
  D.funcs.forEach((f, i) => index.push([f[0] + '()', D.files[f[1]], '#/fn/' + i, 3]));
}
/** Лучшие совпадения: сначала точные и начала слов, затем вхождения, затем текст тем. */
function find(q) {
  if (!index) buildIndex();
  q = q.trim().toLowerCase();
  if (q.length < 2) return [];
  const r = [];
  for (const x of index) {
    const w = x[0].toLowerCase(), bare = w.replace(/^struct |\(\)$/g, '');
    const k = bare === q ? 0 : bare.startsWith(q) ? 2 : w.includes(q) ? 5 : x[1].toLowerCase().includes(q) ? 9 : x[4] && x[4].includes(q) ? 10 : -1;
    if (k >= 0) r.push([k + x[3] * .4 + w.length / 200, x]);
  }
  return r.sort((a, b) => a[0] - b[0]).slice(0, 40).map(x => x[1]);
}

/* ---------- окно «Оформление» ---------- */
/** Показывает пресеты с маленькими превью; выбор применяется сразу и запоминается. */
function lookDialog() {
  const m = document.getElementById('modal');
  const close = () => { m.hidden = true; document.getElementById('look').focus(); };
  const prev = t => s('svg', { viewBox: '0 0 120 64', 'aria-hidden': true },
    s('rect', { width: 120, height: 64, fill: t.bg }), s('rect', { width: 120, height: 11, fill: t.panel }), s('rect', { x: 0, y: 11, width: 26, height: 53, fill: t.panel }),
    s('rect', { x: 4, y: 16, width: 18, height: 6, rx: 3, fill: t.accent }), s('rect', { x: 4, y: 27, width: 16, height: 3, rx: 1.5, fill: t.muted }), s('rect', { x: 4, y: 34, width: 18, height: 3, rx: 1.5, fill: t.muted }),
    ...[0, 1, 2].map(i => s('rect', { x: 33 + i * 28, y: 18, width: 23, height: 13, rx: 4, fill: mix(t.g[i], t.panel, .25), stroke: t.g[i] })),
    s('rect', { x: 33, y: 39, width: 62, height: 4, rx: 2, fill: t.text }), s('rect', { x: 33, y: 48, width: 76, height: 3, rx: 1.5, fill: t.muted }));
  const draw = () => m.replaceChildren(h('div', { role: 'dialog', 'aria-modal': true, 'aria-label': T('look') },
    h('div.row', { style: 'justify-content:space-between;margin-top:0' }, h('h2', { style: 'margin:0' }, T('look')), h('button', { onclick: close }, T('close'))),
    ...[0, 1].map(d => h('div', {}, h('h3', {}, L(d ? ['Тёмные', 'Dark'] : ['Светлые', 'Light'])), h('div.presets', {}, THEMES.filter(t => t.d === d).map(t =>
      h('button.preset' + (t === theme ? '.on' : ''), { onclick: () => { applyTheme(t); draw(); } }, prev(t), L(t.n))))))));
  draw(); m.hidden = false; m.querySelector('button').focus();
  m.onclick = e => { if (e.target === m) close(); };
  m.onkeydown = e => { if (e.key === 'Escape') close(); };
}

/* ---------- запуск ---------- */
/** Обновляет надписи шапки и перерисовывает экран — после смены языка. */
function relabel() {
  document.documentElement.lang = lang;
  document.title = L(D.site.title);
  document.querySelector('#brand b').textContent = D.site.brand;
  document.querySelector('#brand span').textContent = T('brand');
  document.getElementById('look').textContent = T('look');
  document.getElementById('lang').textContent = lang === 'ru' ? 'EN' : 'RU';
  document.getElementById('lang').title = lang === 'ru' ? 'English' : 'Русский';
  const q = document.getElementById('q'); q.placeholder = T('search'); q.setAttribute('aria-label', T('search'));
  index = null; applyTheme(theme); route();
}
function start() {
  document.getElementById('look').onclick = lookDialog;
  document.getElementById('theme').onclick = () => { applyTheme(THEMES.find(t => t.id === mem.get(theme.d ? 'lightT' : 'dark', theme.d ? 'light' : 'dark')) || THEMES[theme.d ? 0 : 5]); };
  document.getElementById('lang').onclick = () => { lang = lang === 'ru' ? 'en' : 'ru'; mem.set('lang', lang); relabel(); };
  document.getElementById('menu').onclick = () => document.body.classList.toggle('nav');
  const q = document.getElementById('q'), box = document.getElementById('hits');
  let cur = -1;
  const show = () => {
    const r = find(q.value); cur = -1; box.hidden = q.value.trim().length < 2;
    box.replaceChildren(...(r.length ? r.map(x => h('a', { href: x[2], onclick: () => { box.hidden = true; } }, h('span', {}, x[0]), h('small', {}, x[1].length > 120 ? x[1].slice(0, 118) + '…' : x[1]))) : [h('p.muted', { style: 'margin:8px' }, T('nothing'))]));
  };
  q.addEventListener('input', show); q.addEventListener('focus', show);
  q.addEventListener('keydown', e => {
    const a = [...box.querySelectorAll('a')];
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); cur = Math.max(0, Math.min(a.length - 1, cur + (e.key === 'ArrowDown' ? 1 : -1))); a.forEach((x, i) => x.classList.toggle('cur', i === cur)); if (a[cur]) a[cur].scrollIntoView({ block: 'nearest' }); }
    if (e.key === 'Enter' && a.length) { location.hash = a[Math.max(0, cur)].getAttribute('href'); box.hidden = true; q.blur(); }
    if (e.key === 'Escape') { box.hidden = true; q.blur(); }
  });
  document.addEventListener('click', e => { if (!e.target.closest('#searchbox')) box.hidden = true; if (!e.target.closest('#side,#menu')) document.body.classList.remove('nav'); });
  document.addEventListener('keydown', e => { if (e.key === '/' && !/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) { e.preventDefault(); q.focus(); } });
  addEventListener('hashchange', () => { route(); scrollTo(0, 0); });
  relabel();
}
