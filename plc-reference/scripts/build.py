# -*- coding: utf-8 -*-
"""Сборка интерактивной справки по программе ПЛК: content.py проекта + код .st → одна страница index.html.

Запуск:
    python -X utf8 build.py <content.py>            проверить и собрать
    python -X utf8 build.py <content.py> --check    только проверить: тексты совпадают с кодом, страница не устарела (код 1 — нет)
Поля content.py — DATA.md. Из кода берутся: кто пишет и читает сигнал, переходы между шагами, строки кода, разделы.
Расхождения текста и кода — ошибки (страница не собирается); пробелы в описаниях — предупреждения.
ПИШЕТ только файл OUT. С ПЛК не связан.
"""
import importlib.util
import io
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import st_xref  # noqa: E402

TPL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'assets', 'template.html')
ERR, WARN = [], []


def pair(x):
    """Текст → [RU, EN]; одна строка — для обоих языков."""
    return list(x) if isinstance(x, (tuple, list)) else [x, x]


def code_ref(C, src, ref):
    """Ссылка на код → [POU, с, по] или None.
    'POU#5' — метка шага 5 (CASE из CASES); 'POU:текст' — раздел от строки-заголовка «(* --- текст» до следующего;
    'POU~текст~8' — 8 строк от первой строки с этим текстом."""
    if not ref:
        return None
    pou, kind, arg = re.match(r'(\w+)([:#~])(.*)$', ref, re.S).groups()
    if pou not in src:
        ERR.append(f'ссылка {ref}: нет файла {pou}.st')
        return None
    L = src[pou].rstrip().split('\n')
    if kind == '#':
        blk = st_xref.case_blocks(src[pou], *C.CASES[pou])
        if int(arg) in blk:
            return [pou, *blk[int(arg)]]
    elif kind == ':':
        heads = [i for i, x in enumerate(L) if C_HEAD.match(x)]
        for i in heads:
            if C_HEAD.match(L[i]).group(1).startswith(arg):
                return [pou, i + 1, next((j for j in heads if j > i), len(L))]
    else:
        text, _, n = arg.rpartition('~')
        hit = next((i for i, x in enumerate(L) if text in x), None)
        if hit is not None:
            return [pou, hit + 1, min(len(L), hit + int(n))]
    ERR.append(f'ссылка {ref}: в коде не найдено')
    return None


C_HEAD = re.compile(r'\(\* ?-{3,} ?(.*?)(?: ?-{3,}.*)?(?:\*\))?$')          # заголовок раздела: (* --- 1. Имя --- *)


def load_content(path):
    """Модуль content.py; пути в нём — относительно его папки."""
    spec = importlib.util.spec_from_file_location('content', path)
    C = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(C)
    C.DIR = os.path.dirname(os.path.abspath(path))
    for k, v in dict(CASES={}, FBS={}, CHARTS={}, SYM={}, IO=[], MODULES=[], STATIONS=[], MECH=[], EXCHANGE=[], EX_BLOCKS=[], ALARMS=[], TABLES={}, FINDINGS=[], TRACE=None,
                     FLAGS={}, COMMON=[], MAIN_CHART='', STRIP='', SYMBOLS='symbols*.csv', EX_LEAD='', EX_FLOWS=[], ALARM_NOTE='', TRACE_NOTE='', CHANNELS=0, KEY='plc').items():
        if not hasattr(C, k):
            setattr(C, k, v)
    return C


def build(C):
    """Словарь D для страницы; ошибки и предупреждения — в ERR, WARN."""
    syms, src, xref = st_xref.load(os.path.join(C.DIR, C.ST_DIR), C.SYMBOLS)
    pous = [p for p in src if not p.startswith('FB_')]
    for what, have, want in (('программы', set(C.BLOCKS), set(pous)), ('функциональные блоки', set(C.FBS), set(src) - set(pous)), ('порядок TASK', set(C.TASK), set(pous))):
        if have != want:
            ERR.append(f'{what}: не описаны {sorted(want - have)}, лишние {sorted(have - want)}')
    # ---- сигналы
    ex = {e['name']: e for e in C.EXCHANGE}
    io_rows = {r['sym']: r for r in C.IO if r.get('sym')}
    sig = {}
    for n in list(syms) + [n for n in ex if n not in syms]:
        s = syms.get(n, dict(addr='', type='', note=''))
        x = xref.get(n, {'w': {}, 'r': {}})
        e = dict(a=s['addr'], t=s['type'], ru=s['note'], en=s['note'], w=x['w'], r=x['r'], k='int')
        if n in C.SYM:
            e['ru'], e['en'] = pair(C.SYM[n])
        if n in ex:
            v = ex[n]
            e.update(k='ex', b=v['block'], d=v['dir'], a=v.get('addr') or s['addr'], u=v.get('unit', ''), lo=v.get('lo'), hi=v.get('hi'), s=v.get('screens', ''))
            e['ru'], e['en'] = pair(v['text'])
            if v.get('note'):
                e['n'] = pair(v['note'])
            if v['dir'] == 'out' and not x['w'] and x['r']:
                WARN.append(f'обмен {n}: «ПЛК → панель», но программа его только читает')
        elif n in io_rows:
            e.update(k='io', o=bool(io_rows[n]['out']))
            e['ru'], e['en'] = pair(io_rows[n]['text'])
        elif len(set(x['w']) | set(x['r'])) > 1 and n not in C.SYM and not s['note']:
            WARN.append(f'сигнал между блоками {n} без описания (SYM)')
        sig[n] = e
    for n in C.SYM:
        if n not in syms:
            ERR.append(f'SYM: символа {n} нет в программе')
    # ---- связи: кто пишет → кто читает; панель и станок — внешние
    links = {}
    for n, e in sig.items():
        wr, rd = list(e['w']), list(e['r'])
        if e['k'] == 'io' and 'Machine' in C.EXT:
            wr, rd = (wr, rd + ['Machine']) if e['o'] else (['Machine'], rd)
        elif e['k'] == 'ex' and 'Panel' in C.EXT:
            wr, rd = (['Panel'], rd) if e['d'] == 'in' else (wr, rd + ['Panel']) if e['d'] == 'out' else (wr, rd)
        for a in wr:
            for b in rd:
                if a != b:
                    links.setdefault((a, b), set()).add(n)
    # ---- входы и выходы
    mods = [dict(w=m['word'], st=m['station'], model=m['model'], o=bool(m['out'])) for m in C.MODULES]
    ios = []
    for m in mods:
        rows = {r['ch']: r for r in C.IO if r['word'] == m['w']}
        for c in (range(C.CHANNELS) if C.CHANNELS else sorted(rows)):      # CHANNELS — показывать и свободные каналы модуля
            r = rows.get(c)
            q = dict(a=f"{m['w']}.{c}", w=m['w'], st=m['st'], n=r.get('sym') if r else None, t=pair(r['text'] if r else ('резерв', 'reserve')), tag=r.get('tag', '') if r else '', br=r.get('orig', '') if r else '')
            q['inprog'] = q['n'] in syms
            if r and r.get('info'):
                q['x'] = pair(r['info'])
            if r and r.get('alarm'):
                q['alm'] = r['alarm']
            if q['n'] and not q['inprog']:
                WARN.append(f"{q['a']} {q['n']}: заведён, но в программе сигнала нет")
            ios.append(q)
    lost = [r for r in C.IO if r['word'] not in {m['w'] for m in mods}]
    if lost:
        ERR.append(f"IO: каналы без модуля в MODULES: {[r['word'] for r in lost][:5]}")
    # ---- схемы
    charts = {}
    for key, c in C.CHARTS.items():
        nodes, ids = [], set()
        blk, var_ref = {}, c.get('case')
        if var_ref:
            blk = st_xref.case_blocks(src[var_ref], *C.CASES[var_ref])
        for n in c['nodes']:
            i, col, row, kind, title, text = n[:6]
            extra = n[6] if len(n) > 6 else {}
            q = dict(id=str(i), c=col, r=row, k=kind, t=pair(title), d=pair(text), go=extra.get('go', ''))
            if var_ref and isinstance(i, int):
                q['step'] = i
                q['t'] = [f'{i}  {x}' for x in q['t']]
                q['code'] = [var_ref, *blk[i]] if i in blk else code_ref(C, src, extra.get('code', ''))
                if i not in blk and 'code' not in extra:
                    ERR.append(f'схема {key}: шага {i} нет в CASE {var_ref}')
            else:
                q['code'] = code_ref(C, src, extra.get('code', ''))
            if extra.get('next'):
                q['nx'] = pair(extra['next'])
            if extra.get('phase'):
                q['ph'] = extra['phase']
            nodes.append(q)
            ids.add(i)
        labels = {tuple(k): pair(v) for k, v in c.get('labels', {}).items()}
        edges = [[str(e[0]), str(e[1]), *(pair(e[2]) if len(e) > 2 else ('', ''))] for e in c.get('edges', [])]
        if var_ref:
            code = st_xref.transitions(src[var_ref], *C.CASES[var_ref])
            hide = {tuple(h) for h in c.get('hide', [])}
            if c.get('all_steps', True) and set(blk) - ids:
                ERR.append(f'схема {key}: нет описания шагов {sorted(set(blk) - ids)}')
            for a, b in sorted(code - hide):
                if a in ids and b in ids:
                    edges.append([str(a), str(b), *labels.get((a, b), ('', ''))])
                elif a in ids:
                    ERR.append(f'схема {key}: переход {a} → {b} из кода некуда показать (описать шаг или hide)')
            for a, b in labels:
                if (a, b) not in code:
                    ERR.append(f'схема {key}: подпись перехода {a} → {b}, которого в коде нет')
        bad = [e[:2] for e in edges if not {e[0], e[1]} <= {str(i) for i in ids}]
        if bad:
            ERR.append(f'схема {key}: стрелки в никуда {bad}')
        charts[key] = dict(t=pair(c['title']), s=pair(c.get('lead', '')), n=nodes, e=edges, big=bool(c.get('big')), wide=bool(c.get('wide')))
        if c.get('phases'):
            charts[key]['ph'] = [[k, *pair(v)] for k, v in c['phases'].items()]
    # ---- блоки
    by = {}
    for p in pous:
        by[p] = sorted({a['n'] for a in C.ALARMS if p in a['by']})
    blocks = []
    for i, p in enumerate(C.TASK):
        if p not in C.BLOCKS or p not in src:
            continue
        b = C.BLOCKS[p]
        L = src[p].rstrip().split('\n')
        sec = [[str(k + 1), C_HEAD.match(x).group(1), j + 1] for k, (j, x) in enumerate((j, x) for j, x in enumerate(L) if C_HEAD.match(x))]
        do = b['does']
        blocks.append(dict(id=p, ord=i + 1, g=b.get('group', 'seq'), x=b['x'], y=b['y'], s=pair(b['short']), do=[list(do[0]), list(do[1])] if isinstance(do, tuple) else [list(do), list(do)], why=pair(b.get('why', '')), src=b.get('orig', ''),
                           test=b.get('test', ''), n=len(L), alm=by[p], sec=sec, flow=b.get('flow', []), fb=[f for f in C.FBS if C.FBS[f]['pou'] == p]))
    fbs = [dict(id=f, pou=q['pou'], cnt=q['count'], s=pair(q['short']), d=pair(q['text']), n=len(src[f].rstrip().split('\n')), flow=q.get('flow', [])) for f, q in C.FBS.items() if f in src]
    for b in blocks + fbs:
        ERR.extend(f"{b['id']}: нет схемы {k}" for k in b['flow'] if k not in charts)
    # ---- циклограмма
    trace = {}
    if C.TRACE:
        trace = json.load(io.open(os.path.join(C.DIR, C.TRACE), encoding='utf-8'))
        for k, rows in trace.items():
            known = {n.get('step') for n in charts.get(k, {'n': []})['n']}
            miss = [r['step'] for r in rows if r['step'] not in known]
            lost = sorted({n for r in rows for n in r['on'] if n not in sig})
            if miss or lost:
                ERR.append(f'циклограмма {k}: нет шагов {miss}, нет сигналов {lost[:5]} — снять её заново')
    order = list(charts)
    if trace:
        order.insert(1, 'cyclogram')
    cfg = dict(key=C.KEY, title=pair(C.TITLE), head=pair(C.HEAD), lead=pair(C.LEAD), ext={k: dict(t=pair(e['text']), d=pair(e.get('info', '')), x=e['x'], y=e['y']) for k, e in C.EXT.items()}, main=C.MAIN_CHART,
               station=C.STATIONS[0]['id'] if C.STATIONS and not hasattr(C, 'TRACE_STATION') else getattr(C, 'TRACE_STATION', ''), common=C.COMMON, strip=C.STRIP, flags={k: pair(v) for k, v in C.FLAGS.items()}, exLead=pair(C.EX_LEAD), exFlows=C.EX_FLOWS, alarmNote=pair(C.ALARM_NOTE), traceNote=pair(C.TRACE_NOTE))
    return dict(cfg=cfg, sig=sig, links=[[a, b, sorted(v)] for (a, b), v in links.items()], code={k: v.rstrip().split('\n') for k, v in src.items()}, ios=ios, mods=mods, stations=[dict(id=q['id'], t=pair(q['text']), d=pair(q.get('info', ''))) for q in C.STATIONS],
                mech=[dict(t=pair(m['text']), f=m.get('fwd', ''), b=m.get('back', ''), sf=m.get('sensor_fwd', ''), sb=m.get('sensor_back', ''), d=pair(m.get('info', ''))) for m in C.MECH], charts=charts, order=order, blocks=blocks, fbs=fbs, trace=trace,
                ex=[dict(k=b['key'], t=pair(b['text']), a=b.get('addr', ''), ret=bool(b.get('retain')), d=pair(b['info']) if b.get('info') else None) for b in C.EX_BLOCKS],
                alarms=[dict(n=a['n'], t=pair(a['text']), p=a.get('prio', ''), by=list(a['by'])) for a in C.ALARMS], tables={k: dict(t=pair(v['text']), note=pair(v.get('note', '')), head=[pair(h) for h in v['head']], rows=v['rows']) for k, v in C.TABLES.items()},
                find=[dict(t=pair(f['text']), w=f.get('where', '')) for f in C.FINDINGS])


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    C = load_content(sys.argv[1])
    d = build(C)
    js = json.dumps(d, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')
    out = os.path.join(C.DIR, C.OUT)
    for w in WARN:
        print('внимание:', w)
    if '--check' in sys.argv and not ERR and (not os.path.exists(out) or js not in io.open(out, encoding='utf-8').read()):
        ERR.append(f'{C.OUT} устарел: собрать заново')
    for e in ERR:
        print('ОШИБКА:', e)
    if ERR:
        sys.exit(1)
    if '--check' not in sys.argv:
        with io.open(out, 'w', encoding='utf-8', newline='\n') as f:
            f.write(io.open(TPL, encoding='utf-8').read().replace('/*DATA*/null', js))
        print('->', out, os.path.getsize(out) // 1024, 'КБ')
    print(f"сигналов {len(d['sig'])}, связей {len(d['links'])}, схем {len(d['charts'])}, каналов {sum(1 for i in d['ios'] if i['n'])}, предупреждений {len(WARN)}")


if __name__ == '__main__':
    main()
