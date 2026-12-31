# -*- coding: utf-8 -*-
"""Проверяет файл содержания: поля, оба языка, ссылки на код, имена полей структур. Только ЧИТАЕТ.

Запуск: python -I -X utf8 check.py content/раздел.json <корень исходников> data/auto.json     Код возврата 1 — есть ошибки.
Функции resolve() и walk() использует и сборщик build.py, чтобы проверка и страница понимали ссылки одинаково.
"""
import json
import os
import re
import sys
from html.parser import HTMLParser

REF = re.compile(r'\{\{([^}|]+)(?:\|([^}]*))?\}\}')
_cache = {}


def lines(src, path):
    """Строки файла исходников или None; кэшируется, потому что один файл упоминают десятки раз."""
    if path not in _cache:
        p = os.path.join(src, path)
        _cache[path] = open(p, 'rb').read().decode('latin-1').split('\n') if os.path.isfile(p) else None
    return _cache[path]


def resolve(src, auto, ref):
    """'путь#символ' -> (путь, строка или 0, сообщение об ошибке или None)."""
    path, _, sym = ref.strip().partition('#')
    path = path.rstrip('/')
    if os.path.isdir(os.path.join(src, path)):
        return path, 0, None if not sym else 'символ у папки: ' + ref
    ls = lines(src, path)
    if ls is None:
        return path, 0, 'нет файла: ' + ref
    if not sym:
        return path, 0, None
    for f in auto['funcs']:
        if f[1] == path and f[0] == sym:
            return path, f[2], None
    for s in auto['structs']:
        if s['p'] == path and s['n'] == sym:
            return path, s['l'], None
    e = re.escape(sym)
    # от точного определения к простому упоминанию; строки комментариев — в последнюю очередь
    for pat in (r'^\s*#\s*define\s+' + e + r'\b', r'^' + e + r'\s*[:(]', r'^\w[\w\s*]*\b' + e + r'\s*(\[[^]]*\]\s*)*(=|\(|;)',
                r'(?<!\w)' + e + r'(?!\w)'):
        for n, t in enumerate(ls, 1):
            if re.search(pat, t):
                return path, n, None
    return path, 0, 'нет символа: ' + ref


def walk(o, path=''):
    """Все строки файла содержания вместе с адресом внутри JSON."""
    if isinstance(o, dict):
        for k, v in o.items():
            yield from walk(v, path + '/' + str(k))
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from walk(v, path + '/' + str(i))
    elif isinstance(o, str):
        yield path, o


class Tags(HTMLParser):
    """Парность тегов: незакрытый тег одной темы ломает всю страницу."""
    OK = set('p ul ol li b i code table thead tbody tr th td h4 pre br sub sup'.split())

    def __init__(self):
        super().__init__()
        self.st, self.err = [], []

    def handle_starttag(self, t, a):
        if t not in self.OK:
            self.err.append('тег <%s> не разрешён' % t)
        if t != 'br':
            self.st.append(t)

    def handle_endtag(self, t):
        if not self.st or self.st.pop() != t:
            self.err.append('непарный </%s>' % t)


def main():
    d = json.load(open(sys.argv[1], encoding='utf-8'))
    src, auto = sys.argv[2], json.load(open(sys.argv[3], encoding='utf-8'))
    err, warn = [], []

    def two(o, where, limit=0):
        """Двуязычная надпись: оба языка есть, в английской нет кириллицы, длина в пределах."""
        if not isinstance(o, dict) or not o.get('ru') or not o.get('en'):
            err.append(where + ': нужны ru и en')
            return
        if re.search('[а-яё]', o['en'], re.I):
            err.append(where + ': кириллица в en')
        if not re.search('[а-яё]', o['ru'], re.I) and len(o['ru']) > 30:
            warn.append(where + ': ru без кириллицы')
        for l in ('ru', 'en'):
            if limit and len(o[l]) > limit:
                err.append('%s: %s длиннее %d (%d): %s' % (where, l, limit, len(o[l]), o[l]))

    def ref(r, where):
        if r:
            m = resolve(src, auto, r)[2]
            if m:
                err.append(where + ': ' + m)

    for k in ('title', 'summary'):
        two(d.get(k), k)
    ids = set()
    for t in d.get('topics', []):
        w = 'topics/' + t.get('id', '?')
        if t.get('id') in ids or not re.fullmatch(r'[a-z0-9-]+', t.get('id', '')):
            err.append(w + ': id повторён или не латиницей')
        ids.add(t.get('id'))
        two(t.get('title'), w)
        two(t.get('body'), w)
        for l in ('ru', 'en'):
            h = Tags()
            h.feed(t['body'].get(l, ''))
            err += ['%s/%s: %s' % (w, l, e) for e in h.err + ['не закрыт <%s>' % x for x in h.st]]
    for g in d.get('diagrams', []):
        w = 'diagrams/' + g['id']
        two(g.get('title'), w)
        cell, nid = {}, {n['id'] for n in g['nodes']}
        for n in g['nodes']:
            two(n.get('label'), w + '/' + n['id'], 24)
            if n.get('sub'):
                two(n['sub'], w + '/' + n['id'], 30)
            two(n.get('text'), w + '/' + n['id'])
            ref(n.get('ref'), w + '/' + n['id'])
            c = (n['c'], n['r'])
            if c in cell or not (0 <= c[0] <= 5 and 0 <= c[1] <= 9):
                err.append('%s: клетка %s занята или вне сетки (%s)' % (w, c, n['id']))
            cell[c] = n['id']
        for e in g['edges']:
            if e['a'] not in nid or e['b'] not in nid:
                err.append(w + ': нет узла в связи %s-%s' % (e['a'], e['b']))
                continue
            if e.get('label'):
                two(e['label'], w + '/' + e['a'] + '-' + e['b'], 18)
            a, b = [next((n['c'], n['r']) for n in g['nodes'] if n['id'] == e[k]) for k in 'ab']
            # прямая между клетками одной строки или столбца проходит через стоящий между ними узел
            if a[0] == b[0] or a[1] == b[1]:
                k = 1 if a[0] == b[0] else 0
                for x in range(min(a[k], b[k]) + 1, max(a[k], b[k])):
                    c = (a[0], x) if k else (x, a[1])
                    if c in cell:
                        err.append('%s: связь %s-%s проходит через %s' % (w, e['a'], e['b'], cell[c]))
    for f in d.get('flows', []):
        w = 'flows/' + f['id']
        two(f.get('title'), w)
        two(f.get('intro'), w)
        ln = {x['id'] for x in f['lanes']}
        for x in f['lanes']:
            two(x['label'], w, 18)
        for i, s in enumerate(f['steps']):
            two(s.get('title'), '%s/%d' % (w, i), 60)
            two(s.get('text'), '%s/%d' % (w, i))
            ref(s.get('ref'), '%s/%d' % (w, i))
            if s['lane'] not in ln:
                err.append('%s/%d: нет дорожки %s' % (w, i, s['lane']))
    for s in d.get('structs', []):
        w = 'structs/' + s['n']
        two(s.get('text'), w)
        ref(s.get('ref'), w)
        path = s.get('ref', '').split('#')[0]
        body = lines(src, path) or []
        for f in s.get('fields', []):
            two(f.get('text'), w + '/' + f['n'])
            if not any(re.search(r'(?<!\w)' + re.escape(f['n']) + r'(?!\w)', t) for t in body):
                err.append('%s: поля %s нет в %s' % (w, f['n'], path))
    for p, t in d.get('files', {}).items():
        two(t, 'files/' + p, 130)
        if lines(src, p) is None and not os.path.isdir(os.path.join(src, p)):
            err.append('files: нет ' + p)
    for i, q in enumerate(d.get('quiz', [])):
        two(q.get('q'), 'quiz/%d' % i)
        two(q.get('why'), 'quiz/%d' % i)
        if len(q.get('o', [])) != 4 or q.get('a') not in range(4):
            err.append('quiz/%d: нужно 4 ответа и индекс 0..3' % i)
        for o in q.get('o', []):
            two(o, 'quiz/%d' % i)
    for i, g in enumerate(d.get('glossary', [])):
        two(g, 'glossary/' + g.get('t', str(i)))
    for w, s in walk(d):
        for m in REF.finditer(s):
            ref(m.group(1), w)
        if '{{' in REF.sub('', s):
            err.append(w + ': незакрытая ссылка {{')
    for x in dict.fromkeys(warn):
        print('предупреждение', x)
    for x in dict.fromkeys(err):
        print('ОШИБКА', x)
    print('%s: тем %d, схем %d, сценариев %d, структур %d, файлов %d, терминов %d, вопросов %d; ошибок %d' % (
        d.get('id'), *(len(d.get(k, [])) for k in ('topics', 'diagrams', 'flows', 'structs', 'files', 'glossary', 'quiz')),
        len(set(err))))
    sys.exit(bool(err))


if __name__ == '__main__':
    main()
