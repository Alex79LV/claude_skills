# -*- coding: utf-8 -*-
"""Разбор программы ПЛК на ST: кто пишет и читает каждый глобальный символ, шаги CASE и переходы между ними.

ЧИТАЕТ только файлы .st и CSV символов (формат ISPSoft: Class,Identifiers,Address,Type,Initial Value,Comment).
С ПЛК не связан, ничего не пишет. Используется из build.py; отдельно — печать находок:
    python -I -X utf8 st_xref.py <папка .st> [<маска CSV, по умолчанию symbols*.csv>]

Что считается записью:
  - «Имя := …», «Имя[…] := …», «Имя.n := …» вне скобок вызова;
  - «вывод => Имя» в вызове функционального блока.
В «вывод := выражение» внутри вызова слева имя вывода FB, а не символ. Остальное — чтение. Комментарии (* … *) и // до
конца строки вырезаются с сохранением номеров строк. Указатели, косвенную адресацию и запись по адресу (D100 := …) разбор
не видит: такие места проверять глазами.
"""
import csv
import fnmatch
import os
import re
import sys

TOKEN = re.compile(r"'[^'\n]*'|[A-Za-z_]\w*|:=|=>|\d+|\S")


def strip_comments(text):
    """Комментарии → пробелы; переводы строк остаются, номера строк не съезжают."""
    blank = lambda m: re.sub(r'[^\n]', ' ', m.group(0))
    return re.sub(r'//[^\n]*', blank, re.sub(r'\(\*.*?\*\)', blank, text, flags=re.S))


def symbols(folder, mask='symbols*.csv'):
    """{имя: {addr, type, note, file}} из CSV папки."""
    out = {}
    for f in sorted(os.listdir(folder)):
        if fnmatch.fnmatch(f, mask):
            with open(os.path.join(folder, f), encoding='utf-8-sig') as fh:
                for r in csv.DictReader(fh):
                    out[r['Identifiers'].strip()] = dict(addr=(r['Address'] or '').strip(), type=r['Type'], note=r['Comment'] or '', file=f)
    return out


def scan(text, names):
    """(writes, reads) одного файла: {имя: [номера строк]} для имён из names."""
    wr, rd, depth, ln = {}, {}, 0, 1
    clean, toks, pos = strip_comments(text), [], 0
    for m in TOKEN.finditer(clean):
        ln += clean.count('\n', pos, m.start())
        pos = m.start()
        toks.append((m.group(0), ln))
    for i, (t, line) in enumerate(toks):
        depth += (t == '(') - (t == ')')
        if t not in names or (i and toks[i - 1][0] == '.'):
            continue
        j = i + 1
        if j < len(toks) and toks[j][0] == '[':             # пропустить индекс
            lvl = 0
            while j < len(toks):
                lvl += (toks[j][0] == '[') - (toks[j][0] == ']')
                j += 1
                if not lvl:
                    break
        if j + 1 < len(toks) and toks[j][0] == '.' and toks[j + 1][0].isdigit():
            j += 2                                          # номер бита
        nxt, prev = toks[j][0] if j < len(toks) else '', toks[i - 1][0] if i else ''
        if prev == '=>' or (nxt == ':=' and depth == 0):
            wr.setdefault(t, set()).add(line)
        elif nxt in (':=', '=>'):
            continue                                        # имя вывода FB, совпавшее с символом
        else:
            rd.setdefault(t, set()).add(line)
    return {k: sorted(v) for k, v in wr.items()}, {k: sorted(v) for k, v in rd.items()}


def load(folder, mask='symbols*.csv', fb_prefix='FB_'):
    """(symbols, src, xref). xref[имя] = {'w': {POU: [строки]}, 'r': {…}}. FB пропускаются: глобальных символов в них
    быть не должно, их связи идут через POU, который вызывает FB."""
    syms, src = symbols(folder, mask), {}
    xref = {n: {'w': {}, 'r': {}} for n in syms}
    for f in sorted(os.listdir(folder)):
        if f.lower().endswith('.st'):
            with open(os.path.join(folder, f), encoding='utf-8-sig') as fh:
                src[f[:-3]] = fh.read().replace('\r\n', '\n')
            if not f.startswith(fb_prefix):
                w, r = scan(src[f[:-3]], set(syms))
                for kind, d in (('w', w), ('r', r)):
                    for n, lines in d.items():
                        xref[n][kind][f[:-3]] = lines
    return syms, src, xref


def case_blocks(text, var, occurrence=1):
    """{номер шага: (первая строка, последняя строка)} меток «n:» оператора CASE var OF (occurrence-й в файле).

    Вложенные CASE и IF с метками не путаются: метки берутся только на уровне самого CASE."""
    L = strip_comments(text).split('\n')
    heads = [i for i, x in enumerate(L) if re.search(r'\bCASE\s+%s\s+OF\b' % re.escape(var), x)]
    if len(heads) < occurrence:
        raise SystemExit(f'CASE {var} OF № {occurrence} не найден')
    out, cur, start, level = {}, [], 0, 1
    for k in range(heads[occurrence - 1] + 1, len(L)):
        m = re.match(r'\s*(\d+(?:\s*(?:,|\.\.)\s*\d+)*)\s*:(?!=)', L[k]) if level == 1 else None
        opened = len(re.findall(r'\b(?:IF|CASE|FOR|WHILE|REPEAT)\b', re.sub(r'\bEND_\w+', '', L[k])))
        closed = len(re.findall(r'\bEND_(?:IF|CASE|FOR|WHILE|REPEAT)\b', L[k]))
        done = level == 1 and (re.match(r'\s*ELSE\b', L[k]) or (closed > opened))
        if m or done:
            for n in cur:
                out[n] = (start + 1, k)
            cur = []
            if done:
                return out
            for part in m.group(1).split(','):
                a, _, b = part.partition('..')
                cur += range(int(a), int(b or a) + 1)
            start = k
        level += opened - closed
    raise SystemExit(f'CASE {var} OF не закрыт')


def transitions(text, var, occurrence=1):
    """{(из, в)}: присваивания «var := число» внутри каждой метки. Переходы по выражению (var := var + 1) не видны."""
    L = strip_comments(text).split('\n')
    return {(n, int(m.group(1))) for n, (a, b) in case_blocks(text, var, occurrence).items()
            for m in re.finditer(r'\b%s\s*:=\s*(\d+)\s*;' % re.escape(var), '\n'.join(L[a - 1:b]))}


def audit(syms, xref):
    """Подозрительные сигналы: {заголовок: [имена]}. Каждую находку открыть на строке: константы, уставки и сигналы для
    панели законно попадают в списки «никто не пишет» и «никто не читает»."""
    inp = [n for n, s in syms.items() if re.match(r'[XI]', s['addr'])]
    out = [n for n, s in syms.items() if re.match(r'[YQ]', s['addr'])]
    return {'входы, которые программа не читает': sorted(n for n in inp if not xref[n]['r']),
            'выходы, которые программа не пишет': sorted(n for n in out if not xref[n]['w']),
            'выходы, которые пишут несколько блоков': sorted(n for n in out if len(xref[n]['w']) > 1),
            'читаются, но нигде не пишутся': sorted(n for n in syms if n not in inp and xref[n]['r'] and not xref[n]['w']),
            'пишутся, но нигде не читаются': sorted(n for n in syms if n not in out and xref[n]['w'] and not xref[n]['r']),
            'не используются совсем': sorted(n for n in syms if not xref[n]['r'] and not xref[n]['w'] and n not in inp + out)}


if __name__ == '__main__':
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    _syms, _src, _xref = load(sys.argv[1], *sys.argv[2:3])
    print(len(_syms), 'символов;', len(_src), 'файлов .st')
    for title, names in audit(_syms, _xref).items():
        print(f'\n{title}: {len(names)}')
        for name in names:
            print('  ', name, _syms[name]['addr'], '|', _syms[name]['note'][:90], '|', ', '.join(_xref[name]['w']) or '—', '->', ', '.join(_xref[name]['r']) or '—')
