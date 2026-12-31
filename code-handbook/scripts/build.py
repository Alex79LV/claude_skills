# -*- coding: utf-8 -*-
"""Собирает справочник: site.json + content/*.json + data/auto.json + page/* -> один самодостаточный index.html.

Запуск: python -I -X utf8 build.py <корень исходников> <папка справочника> [--out index.html]

ЧИТАЕТ исходники (ссылка «путь#символ» превращается в номер строки), ПИШЕТ только index.html.
Ссылка без цели — ошибка сборки. Данные встроены в страницу: fetch() с file:// браузер запрещает.
"""
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))     # python -I не добавляет папку скрипта сам
from check import REF, resolve  # noqa: E402


def main():
    src, home = sys.argv[1], sys.argv[2]
    out = sys.argv[sys.argv.index('--out') + 1] if '--out' in sys.argv else os.path.join(home, 'index.html')
    load = lambda *p: json.load(open(os.path.join(home, *p), encoding='utf-8'))
    site, auto, err = load('site.json'), load('data', 'auto.json'), []
    site.setdefault('modules', {})
    site.setdefault('layers', [])

    files = sorted({f[1] for f in auto['funcs']})
    fi = {p: i for i, p in enumerate(files)}
    fid = {(f[1], f[0]): i for i, f in reversed(list(enumerate(auto['funcs'])))}

    def src_ref(ref, where):
        """'путь#символ' -> [путь, строка, номер функции или -1]."""
        path, line, e = resolve(src, auto, ref)
        if e:
            err.append('%s: %s' % (where, e))
        return [path, line, fid.get((path, ref.partition('#')[2].strip()), -1)]

    def html_refs(text, where):
        """{{путь#символ|надпись}} -> ссылка на функцию в справочнике и стрелка на строку исходника."""
        def one(m):
            path, line, f = src_ref(m.group(1), where)
            label = m.group(2) or (m.group(1).partition('#')[2] or path.split('/')[-1]).replace('&', '&amp;').replace('<', '&lt;')
            tail = '<a class="src" data-s="%s:%d" title="%s%s">↗</a>' % (path, line, path, ':%d' % line if line else '')
            return ('<a class="ref" href="#/fn/%d">%s</a>' % (f, label) if f >= 0 else '<span class="ref">%s</span>' % label) + tail
        return REF.sub(one, text)

    def deep(o, where):
        """Разворачивает ссылки в текстах, а поля ref — в [путь, строка, функция]."""
        if isinstance(o, dict):
            return {k: (src_ref(v, where) if k == 'ref' and v else deep(v, where + '/' + k)) for k, v in o.items()}
        if isinstance(o, list):
            return [deep(x, where) for x in o]
        return html_refs(o, where) if isinstance(o, str) and '{{' in o else o

    sections = []
    for sid in site['order']:
        if not os.path.isfile(os.path.join(home, 'content', sid + '.json')):
            print('нет раздела', sid)
            continue
        d = load('content', sid + '.json')
        d.pop('findings', None)         # находки — для отчёта, не для читателя
        for k in ('diagrams', 'flows', 'structs', 'glossary', 'quiz'):
            d.setdefault(k, [])         # раздел можно писать по частям: пустые вкладки страница просто не покажет
        d.setdefault('files', {})
        sections.append(deep(d, sid))

    # Структуры: поля [имя, структура-цель]. Тексты объявлений не переносим — достаточно связей.
    known = {s['n'] for s in auto['structs']}
    st = []
    for s in auto['structs']:
        fs = []
        for n, decl, _ in s['f']:
            m = re.search(r'(\w+)\s*\*', decl)
            fs.append([n, m.group(1)] if m and m.group(1) in known else [n])
        st.append([s['n'], s['p'], s['l'], fs])

    for m in site['modules']:
        if m not in auto['tree'] and m not in files:
            err.append('site.modules: нет пути ' + m)
    ids = {s['id'] for s in sections}
    for l in site['layers']:
        for b in [l] if 'gate' in l else l['b']:
            err += ['site.layers: нет раздела ' + b['href']] if b['href'].startswith('#/s/') and b['href'].split('/')[2] not in ids else []
            err += ['site.layers: %s не описан в site.modules' % x for x in b.get('mods', []) if x not in site['modules']]
    if err:
        print('\n'.join('ОШИБКА ' + e for e in dict.fromkeys(err)))
        sys.exit(1)

    pub = {k: site[k] for k in ('id', 'title', 'brand', 'lead', 'about', 'modules', 'layers')}
    pub.update(repo=site.get('repo', ''), empty=site.get('empty', ''))
    data = {'site': pub, 'files': files, 'funcs': [[f[0], fi[f[1]], f[2], f[3]] for f in auto['funcs']], 'calls': auto['calls'],
            'ind': auto['ind'], 'tables': auto['tables'], 'structs': st, 'real': auto['real'], 'tree': auto['tree'], 'sections': sections}
    rd = lambda n: open(os.path.join(home, 'page', n), encoding='utf-8').read()
    page = rd('template.html')
    js = '\n'.join(open(p, encoding='utf-8').read() for p in sorted(glob.glob(os.path.join(home, 'page', '*.js'))))
    # «</» внутри строк закрыл бы тег script раньше времени
    blob = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')
    for k, v in (('/*TITLE*/', site['title']['ru']), ('/*CSS*/', rd('style.css')), ('/*DATA*/', 'const D=' + blob + ';'), ('/*JS*/', js)):
        assert page.count(k) == 1, k
        page = page.replace(k, v)
    with open(out, 'w', encoding='utf-8', newline='\n') as f:
        f.write(page)
    print('собрано %s, %.1f МБ, разделов %d' % (out, len(page.encode('utf-8')) / 1e6, len(sections)))


if __name__ == '__main__':
    main()
