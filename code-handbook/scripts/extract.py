# -*- coding: utf-8 -*-
"""Извлекает из кода на C факты для справочника: функции, граф вызовов, структуры, таблицы указателей, дерево папок.

Запуск:  python -I -X utf8 extract.py <корень исходников> <справочник/site.json> <справочник/data/auto.json> [names.json]

ЧИТАЕТ исходники и site.json (поля code, skip, tables — см. SITE.md навыка), ПИШЕТ auto.json.
names.json — настоящие имена файлов {имя на диске: имя в репозитории}, если при распаковке их пришлось менять.

Что здесь приближённо и почему:
* Это не компилятор, а поиск определений и вызовов по тексту. Ветки #ifdef читаются все сразу, поэтому в граф
  попадают и вызовы, выключенные в конкретной сборке. Вызовы внутри макросов и из ассемблера не видны.
* Имена static-функций повторяются: вызов привязывается к своему файлу, затем к своей папке, затем к единственному
  внешнему определению. Неоднозначный вызов не угадывается, а отбрасывается и считается.
* Косвенные вызовы лежат отдельно (ind), их цели — в таблицах «операция × реализация» из site.tables.
Понимает C старого (K&R) и нового стиля. Классы и шаблоны C++ — нет.
"""
import collections
import json
import os
import re
import sys

KEYWORDS = set('if while for switch return sizeof do else case goto defined int char void struct union unsigned '
               'long short register static extern volatile const enum typedef float double signed inline '
               '_Static_assert static_assert asm __asm __asm__ _Alignas __attribute__ __declspec'.split())


def read(path):
    """Текст файла; latin-1 читает любые байты без ошибок и не меняет их число."""
    with open(path, 'rb') as f:
        return f.read().decode('latin-1').replace('\r\n', '\n')


def clean(src):
    """Убирает комментарии, строки и директивы препроцессора, сохраняя номера строк и столбцы.

    Без этого скобки внутри строк и макросов ломают подсчёт вложенности.
    """
    def blank(m):
        return re.sub(r'[^\n]', ' ', m.group(0))
    src = re.sub(r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', blank, src, flags=re.S)
    src = re.sub(r'^[ \t]*#(?:[^\n]*\\\n)*[^\n]*', blank, src, flags=re.M)
    # атрибуты перед именем функции мешают узнать заголовок, а скобка extern "C" { прячет всё, что внутри неё
    src = re.sub(r'\b(?:__attribute__|__declspec)\s*\((?:[^()]|\([^()]*(?:\([^()]*\)[^()]*)*\))*\)', blank, src)
    return re.sub(r'\bextern\s*\{', blank, src)


# отступ допустим: на месте вырезанного __attribute__ остаются пробелы
CAND = re.compile(r'^[ \t]*(?:[A-Za-z_][\w \t*]*?[ \t*])?([A-Za-z_]\w*)[ \t]*\(', re.M)


def header(seg):
    """Последний заголовок функции в куске текста перед '{': (имя, позиция имени, static) или None.

    Скобки параметров считаются вручную: одно общее регулярное выражение на длинных таблицах уходит в
    экспоненциальный перебор. После ')' допустимы только объявления параметров старого стиля (K&R).
    """
    best = None
    for m in CAND.finditer(seg):
        if m.group(1) in KEYWORDS:
            continue
        i, d = m.end() - 1, 0
        while i < len(seg):
            d += {'(': 1, ')': -1}.get(seg[i], 0)
            i += 1
            if d == 0:
                break
        rest = seg[i:].strip()
        if d or '=' in seg[m.start():i] or (rest and (not re.match(r'[A-Za-z_]', rest) or not rest.endswith(';')
                                                      or '=' in rest)):
            continue
        best = (m.group(1), m.start(1), bool(re.search(r'\b(static|STATIC)\b', seg[m.start():m.start(1)])
                or re.search(r'\b(static|STATIC)\b[\w\s*]*$', seg[max(0, m.start() - 80):m.start()])))
    return best


def functions(txt):
    """Определения функций: [(имя, строка, начало тела, конец тела, static)].

    Опирается на стиль исходников: '{' и '}' функции стоят в нулевом столбце. При расхождении вложенности
    из-за #ifdef '}' в нулевом столбце возвращает разбор к внешнему уровню.
    """
    out, depth, start, last_end, head = [], 0, 0, 0, None
    for m in re.finditer(r'[{}]', txt):
        i = m.start()
        col0 = i == 0 or txt[i - 1] == '\n'
        if m.group() == '{':
            if depth == 0 or (col0 and head is None):
                seg = txt[last_end:i]
                h = header(seg)
                if h:
                    head = (h[0], txt.count('\n', 0, last_end + h[1]) + 1, h[2])
                    start = i
                depth = 1
            else:
                depth += 1
        else:
            depth = 0 if col0 else max(0, depth - 1)
            if depth == 0:
                if head:
                    out.append((head[0], head[1], start, i, head[2]))
                head = None
                last_end = i + 1
    return out


def asm_functions(src):
    """Точки входа ассемблера: метка в начале строки, объявленная .globl, или макрос ENTRY(имя)."""
    glob = set()
    for m in re.finditer(r'^\s*\.globl\s+([\w, \t]+)', src, re.M):
        glob |= {x.strip() for x in m.group(1).split(',')}
    res = []
    for n, line in enumerate(src.split('\n'), 1):
        m = re.match(r'\s*ENTRY\((\w+)\)', line) or re.match(r'(\w+):', line)
        if m and (m.group(1) in glob or 'ENTRY' in line):
            res.append((m.group(1), n))
    return res


TYPES = (r'(?:extern|register|static|STATIC|const|volatile|unsigned|signed|struct\s+\w+|union\s+\w+|enum\s+\w+|int|void|char|long|short'
         r'|float|double|u_int|u_long|u_short|u_char|uint|ulong|ushort|unchar|caddr_t|addr_t|\w+_t)')
# Объявление внутри тела функции («int foo(), bar();») похоже на вызов. Присваивания в таком объявлении нет — иначе это вызов.
LOCAL_DECL = re.compile(r'(?<=[;{}])(\s*' + TYPES + r'(?:\s+' + TYPES + r')*[\s*]+[\w\s,*()\[\]]*;)')


def block_end(txt, i):
    """Позиция '}' для '{' в позиции i."""
    d = 0
    for m in re.compile(r'[{}]').finditer(txt, i):
        d += 1 if m.group() == '{' else -1
        if d == 0:
            return m.start()
    return len(txt)


def fields(txt, a, b):
    """Поля между позициями a и b: [имя, объявление, строка].

    Объявление копится до ';', поэтому битовые поля и прототипы на нескольких строках не теряются. Вложенные
    безымянные struct/union раскрываются (к их полям обращаются как к полям внешней структуры); вложенная
    ИМЕНОВАННАЯ структура остаётся одним полем: её содержимое описано отдельно под её именем.
    """
    res, i, start = [], a, a
    while i < b:
        ch = txt[i]
        if ch == '{':
            e = block_end(txt, i)
            head = txt[start:i].strip()
            named = re.match(r'(?:struct|union)\s+(\w+)$', head)
            if not named and not head.startswith('enum'):
                res += fields(txt, i + 1, e)
            j = txt.find(';', e)
            j = b if j < 0 or j > b else j
            decl = (head if named else 'union') + ' ' + txt[e + 1:j]      # «union» — чтобы имя после } не сочли типом
            res += declared(decl, txt.count('\n', 0, j) + 1)
            i = start = j + 1
        elif ch == ';':
            res += declared(txt[start:i], txt.count('\n', 0, start + len(txt[start:i]) - len(txt[start:i].lstrip())) + 1)
            i = start = i + 1
        else:
            i += 1
    return res


def declared(decl, line):
    """Имена, которые вводит одно объявление: 'uint a : 1, b : 2', 'int (*f)()', 'char *p, q[4]'."""
    decl = re.sub(r'\s+', ' ', decl).strip()
    flat = re.sub(r'\(\s*\*\s*(\w+)\s*(?:\[[^\]]*\])?\s*\)\s*\(.*?\)\s*(?=,|$)', r' \1', decl)
    out = []
    for part in flat.split(','):
        m = re.search(r'(\w+)\s*(?:\[[^\]]*\]\s*)*(?::\s*\w+)?\s*$', part)
        # «: 3» — безымянное поле выравнивания, одинокое имя типа — не поле
        if m and m.group(1) not in KEYWORDS and not re.match(r'\s*(?:' + TYPES + r'\s*)?:', part) and not m.group(1)[0].isdigit():
            if part is not flat.split(',')[0] or re.search(r'\W', part.strip()):
                out.append([m.group(1), decl, line])
    return out


def structs(txt, path):
    """Структуры файла (txt — после clean): имя, строка, поля. Безымянная «typedef struct {…} имя_t;» идёт под именем типа."""
    best = {}
    for m in re.finditer(r'\b(struct|union)\s*(\w*)\s*\{', txt):
        e = block_end(txt, m.end() - 1)
        name = m.group(2)
        if not name:
            t = re.match(r'\s*(\w+)\s*(?:,[^;]*)?;', txt[e + 1:e + 200])
            if not t or not re.search(r'\btypedef\s*$', txt[max(0, m.start() - 40):m.start()]):
                continue
            name = t.group(1)
        fs = list({f[0]: f for f in fields(txt, m.end(), e)}.values())
        # #ifdef даёт два варианта одной структуры в одном файле — оставляем более полный
        if fs and (name not in best or len(fs) > len(best[name]['f'])):
            best[name] = {'n': name, 'k': m.group(1), 'p': path, 'l': txt.count('\n', 0, m.start()) + 1, 'f': fs}
    return list(best.values())


def optable(txt, var, ops):
    """Значения таблицы указателей var в порядке операций ops и строка начала. Понимает позиционную запись и «.имя = функция»."""
    m = re.search(r'\b' + re.escape(var) + r'\s*(?:\[[^]]*\]\s*)?=\s*\{', txt)
    if not m:
        raise SystemExit('таблица %s не найдена' % var)
    body = txt[m.end():block_end(txt, m.end() - 1)]
    named = dict(re.findall(r'\.\s*(\w+)\s*=\s*&?\s*(?:\([^()]*(?:\([^()]*\)[^()]*)*\)\s*)?(\w+)', body))
    line = txt.count('\n', 0, m.start()) + 1
    if named:
        return [named.get(o, '—') for o in ops], line
    v = [re.sub(r'\([^()]*(?:\([^()]*\)[^()]*)*\)|[&\s]', '', x) for x in body.split(',')]
    v = [x for x in v if x]
    if len(v) != len(ops):
        print('ВНИМАНИЕ: в таблице %s значений %d, операций %d — проверьте, не сдвинуты ли позиции' % (var, len(v), len(ops)))
    return (v + ['—'] * len(ops))[:len(ops)], line


def main():
    root, site = sys.argv[1], json.load(open(sys.argv[2], encoding='utf-8'))
    real = json.load(open(sys.argv[4], encoding='utf-8')) if len(sys.argv) > 4 else {}
    skip = re.compile(site['skip']) if site.get('skip') else None
    code = tuple(x.rstrip('/') + '/' for x in site['code'])
    files = []
    for r, d, f in os.walk(root):
        d[:] = sorted(x for x in d if x != '.git')
        files += [os.path.relpath(os.path.join(r, x), root).replace('\\', '/') for x in sorted(f)]
    files = [p for p in files if not (skip and skip.search(p))]

    # --- дерево папок: число файлов и строк; двоичные файлы (есть нулевой байт) в строки не считаются ---
    tree = collections.defaultdict(lambda: [0, 0])
    for p in files:
        t = read(os.path.join(root, p))
        n = 0 if '\0' in t[:4096] else t.count('\n')
        parts = p.split('/')[:-1]
        for k in range(len(parts) + 1):
            tree['/'.join(parts[:k])][0] += 1
            tree['/'.join(parts[:k])][1] += n

    # --- функции и структуры ---
    funcs, bodies, st, texts = [], [], [], {}
    for p in files:
        if not (p.startswith(code) or '/' in code) or not p.lower().endswith(('.c', '.h', '.s')):
            continue
        src = read(os.path.join(root, p))
        if p.lower().endswith('.s'):
            for n, l in asm_functions(src):
                funcs.append([n, p, l, 0])
                bodies.append('')
            continue
        txt = texts[p] = clean(src)
        st += structs(txt, p)
        for n, l, a, b, static in functions(txt):
            # inline в заголовке виден всем, кто его подключил: static здесь не ограничивает вызовы одним файлом
            funcs.append([n, p, l, int(static and not p.lower().endswith('.h'))])
            bodies.append(LOCAL_DECL.sub('', txt[a:b]))

    # --- прямые вызовы ---
    byname = collections.defaultdict(dict)
    for i, f in enumerate(funcs):
        byname[f[0]].setdefault((f[1], f[3]), i)        # варианты #ifdef в одном файле — одно определение
    # Два внешних определения одного имени: заглушка (site.weak) уступает настоящей функции, копия в заголовке — функции из .c
    weak = re.compile(site['weak']) if site.get('weak') else None
    for c in byname.values():
        for loses in (lambda p: bool(weak and weak.search(p)), lambda p: p.lower().endswith('.h')):
            if any(not loses(p) and not st2 for p, st2 in c):
                for k in [k for k in c if loses(k[0]) and not k[1]]:
                    del c[k]
    amb, calls = collections.Counter(), []
    for i, f in enumerate(funcs):
        got = []
        for n in dict.fromkeys(re.findall(r'(?<![\w.>])([A-Za-z_]\w*)\s*\(', bodies[i])):
            c = list(byname.get(n, {}).values())
            if not c or n in KEYWORDS:
                continue
            same = [j for j in c if funcs[j][1] == f[1]]
            ext = [j for j in c if not funcs[j][3]]
            fold = [j for j in ext if os.path.dirname(funcs[j][1]) == os.path.dirname(f[1])]
            pick = same or (fold if len(fold) == 1 else None) or (ext if len(ext) == 1 else None)
            if pick:
                if pick[0] != i:
                    got.append(pick[0])
            elif ext:
                amb[n] += 1
        calls.append(got)

    # --- таблицы указателей и косвенные вызовы: [номер таблицы, номер операции] ---
    tables, ind = [], [[] for _ in funcs]
    for k, t in enumerate(site.get('tables', [])):
        path, name = t['struct'].split('#')
        s = next((x for x in st if x['p'] == path and x['n'] == name), None)
        if not s:
            raise SystemExit('нет структуры ' + t['struct'])
        # операция — только указатель на функцию (массив указателей — запас на будущее, не операция); остальные поля (данные) в позиционной таблице сбили бы счёт, их видно отдельно
        ops = [f[0] for f in s['f'] if re.search(r'\(\s*\*\s*' + f[0] + r'\s*\)', f[1])]
        other = [f[0] for f in s['f'] if f[0] not in ops]
        if other:
            print('таблица %s: поля-не операции %s' % (t['id'], other))
        impl = []
        for path2, var, label in t['impl']:
            v, l = optable(texts[path2], var, ops)
            impl.append({'name': label, 'p': path2, 'l': l, 'v': v})
        tables.append({'id': t['id'], 'title': t['title'], 'text': t['text'], 'ops': ops, 'p': path, 'l': s['l'], 't': impl})
        pre = t.get('prefix', '')
        for i, b in enumerate(bodies):
            for n in dict.fromkeys(re.findall(t['call'], b)):
                n = n if n in ops else pre + n.lower()
                if n in ops:
                    ind[i].append([k, ops.index(n)])

    data = {'tree': tree, 'funcs': funcs, 'calls': calls, 'ind': ind, 'tables': tables, 'structs': st, 'real': real,
            'ambiguous': dict(amb.most_common())}
    with open(sys.argv[3], 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False)
    print('файлов %d, функций %d, вызовов %d, косвенных %d, структур %d, таблиц %d; неоднозначных имён %d: %s' % (
        len(files), len(funcs), sum(map(len, calls)), sum(map(len, ind)), len(st), len(tables), len(amb),
        ', '.join(n for n, _ in amb.most_common(12)) or '—'))


if __name__ == '__main__':
    main()
