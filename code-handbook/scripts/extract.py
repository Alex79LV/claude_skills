# -*- coding: utf-8 -*-
"""Извлекает из исходников SVR4 факты для справочника и пишет их в JSON.

Запуск:  python -I -X utf8 extract.py <корень исходников> <куда писать auto.json> [names.json]

Только ЧИТАЕТ исходники. Все связи в справочнике (кто кого вызывает, какая команда с какой библиотекой
собирается, какие поля у структуры) берутся отсюда, а не набираются руками: так их можно пересчитать и проверить.

Что здесь приближённо и почему:
* Разбор C — не компилятор, а поиск определений и вызовов по тексту. Ветки #ifdef читаются все сразу, поэтому
  в граф попадают и вызовы, которые в конкретной сборке выключены.
* Имена static-функций повторяются в разных файлах: вызов привязывается сначала к своему файлу, затем к своей
  папке, затем к единственному внешнему определению. Неоднозначный вызов не угадывается, а отбрасывается и считается.
* Косвенные вызовы (VOP_READ, s_ops->fault, CL_TICK…) в граф calls не входят: они лежат отдельно в ind, а их цели —
  в таблицах «операция × реализация», разобранных из самих таблиц указателей. bdevsw/cdevsw, qi_putp и таймауты
  так разобрать нельзя, на странице об этом сказано.
"""
import collections
import json
import os
import re
import sys

KERNEL = 'uts/i386'
KEYWORDS = set('if while for switch return sizeof do else case goto defined int char void struct union unsigned '
               'long short register static extern volatile const enum typedef float double signed'.split())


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
    src = re.sub(r'/\*.*?\*/|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', blank, src, flags=re.S)
    return re.sub(r'^[ \t]*#(?:[^\n]*\\\n)*[^\n]*', blank, src, flags=re.M)


CAND = re.compile(r'^(?:[A-Za-z_][\w \t*]*?[ \t*])?([A-Za-z_]\w*)[ \t]*\(', re.M)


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


def structs(src, path):
    """Структуры заголовка: имя, строка, поля (имя, объявление, строка)."""
    txt = clean(src)
    res = []
    for m in re.finditer(r'\b(struct|union)\s+(\w+)\s*\{', txt):
        e = block_end(txt, m.end() - 1)
        fs = list({f[0]: f for f in fields(txt, m.end(), e)}.values())     # ветки __STDC__ и K&R повторяют поля
        res.append({'n': m.group(2), 'k': m.group(1), 'p': path, 'l': txt.count('\n', 0, m.start()) + 1,
                    'e': txt.count('\n', 0, e) + 1, 'f': fs})
    # #ifdef даёт два варианта одной структуры в одном файле (queue в stream.h) — оставляем более полный
    best = {}
    for x in res:
        if x['n'] not in best or len(x['f']) > len(best[x['n']]['f']):
            best[x['n']] = x
    return list(best.values())


def optable(src, txt, var):
    """Позиционная таблица указателей: список имён в порядке полей и строка начала."""
    m = re.search(r'\b' + var + r'\s*=\s*\{', txt)
    body = txt[m.end():txt.index('}', m.end())]
    names = [re.sub(r'\([^()]*\(\s*\*?\s*\)\s*\([^()]*\)\s*\)|[&\s]', '', x) for x in body.split(',')]
    return [x for x in names if x], txt.count('\n', 0, m.start()) + 1


def main():
    root, out = sys.argv[1], sys.argv[2]
    real = json.load(open(sys.argv[3], encoding='utf-8')) if len(sys.argv) > 3 else {}
    files = []
    for r, d, f in os.walk(root):
        d.sort()
        for x in sorted(f):
            p = os.path.relpath(os.path.join(r, x), root).replace('\\', '/')
            files.append(p)

    # --- дерево папок: число файлов и строк, языки ---
    tree = collections.defaultdict(lambda: [0, 0, collections.Counter()])
    for p in files:
        n = read(os.path.join(root, p)).count('\n')
        ext = os.path.splitext(p)[1].lower() or '-'
        parts = p.split('/')[:-1]
        for k in range(0, min(len(parts), 5) + 1):
            t = tree['/'.join(parts[:k])]
            t[0] += 1
            t[1] += n
            t[2][ext] += n
    tree = {k: [v[0], v[1], dict(v[2].most_common(3))] for k, v in tree.items()}

    # --- функции ядра и граф вызовов ---
    kfiles = [p for p in files if p.startswith(KERNEL + '/') and p.endswith(('.c', '.s', '.h'))]
    funcs, bodies, incs, texts = [], [], collections.defaultdict(list), {}
    for p in kfiles:
        src = read(os.path.join(root, p))
        for m in re.finditer(r'^\s*#\s*include\s+["<]([^">]+)[">]', src, re.M):
            incs[p].append(m.group(1))
        if p.endswith('.h') or '/boot/' in p or '/fp/' in p or '/tool/' in p:
            continue            # загрузчик — отдельная программа, эмулятор FPU — отдельный модуль: в граф ядра не входят
        if p.endswith('.s'):
            for n, l in asm_functions(src):
                funcs.append({'n': n, 'p': p, 'l': l, 's': 0, 'asm': 1})
                bodies.append(None)
            continue
        txt = clean(src)
        texts[p] = (src, txt)
        for n, l, a, b, st in functions(txt):
            funcs.append({'n': n, 'p': p, 'l': l, 's': int(st)})
            bodies.append(txt[a:b])
    byname = collections.defaultdict(list)
    for i, f in enumerate(funcs):
        byname[f['n']].append(i)
    # Заглушка master.d (модуль не включён в ядро) уступает настоящей функции; варианты #ifdef в одном файле — одно определение
    for n, c in byname.items():
        if any('/master.d/' not in funcs[j]['p'] and not funcs[j]['s'] for j in c):
            c = [j for j in c if '/master.d/' not in funcs[j]['p']]
        seen = {}
        for j in c:
            seen.setdefault((funcs[j]['p'], funcs[j]['s']), j)
        byname[n] = list(seen.values())
    amb = collections.Counter()
    calls = []
    for i, f in enumerate(funcs):
        got = []
        if bodies[i]:
            for n in dict.fromkeys(re.findall(r'(?<![\w.>])([A-Za-z_]\w*)\s*\(', LOCAL_DECL.sub('', bodies[i]))):
                c = byname.get(n)
                if not c or n in KEYWORDS:
                    continue
                same = [j for j in c if funcs[j]['p'] == f['p']]
                fold = [j for j in c if os.path.dirname(funcs[j]['p']) == os.path.dirname(f['p']) and not funcs[j]['s']]
                ext = [j for j in c if not funcs[j]['s']]
                pick = same or (fold if len(fold) == 1 else None) or (ext if len(ext) == 1 else None)
                if pick:
                    if pick[0] != i:
                        got.append(pick[0])
                elif ext:
                    amb[n] += 1
        calls.append(got)

    # --- системные вызовы ---
    src = read(os.path.join(root, KERNEL, 'os/sysent.c'))
    sysc = []
    for n, line in enumerate(src.split('\n'), 1):
        m = re.match(r'\s*(\d+),\s*([\w|]+),\s*(?:\(int\s*\(\*\)\(\)\)\s*)?(\w+)\s*,?\s*/\*\s*(\d+)\s*=\s*(.*?)\s*\*/', line)
        if m:
            sysc.append({'no': int(m.group(4)), 'args': int(m.group(1)), 'fl': m.group(2), 'h': m.group(3),
                         'name': m.group(5), 'l': n})
        elif re.match(r'\s*\d+,\s*[\w|]+,', line):
            print('sysent: строка не разобрана', n, line.strip())
    sysc = list({s['no']: s for s in sysc}.values())    # № 56 описан дважды (#ifdef): оставляем один
    for s in sysc:
        c = [j for j in byname.get(s['h'], []) if not funcs[j]['s']]
        if c:
            s['f'] = c[0]

    # --- таблицы операций: vnode, vfs, сегменты ---
    def ops(kind, struct_file, tables):
        s = next(x for x in structs(read(os.path.join(root, struct_file)), struct_file) if x['n'] == kind)
        # поля объявлены дважды (ветки __STDC__ и K&R) — берём каждое имя один раз; filler — запас, а не операция.
        # У seg_ops строки продолжения прототипов дают ложные «поля», поэтому операция — только указатель «(*имя)».
        raw = read(os.path.join(root, struct_file)).split('\n')[s['l'] - 1:s['e']]
        names = [n for n in dict.fromkeys(re.findall(r'\(\s*\*\s*(\w+)\s*(?:\[\d+\])?\s*\)\s*\(', '\n'.join(raw)))
                 if 'filler' not in n]
        res = []
        for path, var, label in tables:
            t = clean(read(os.path.join(root, KERNEL, path)))
            v, l = optable(None, t, var)
            # хвост сверх операций — только заполнитель fs_nosys; иначе позиции сдвинуты и таблице верить нельзя
            if len(v) < len(names) or any(not x.endswith(('_nosys', '_nullsys')) for x in v[len(names):]):
                print('ВНИМАНИЕ: таблица', var, 'позиций', len(v), 'операций', len(names), v[len(names):])
            res.append({'fs': label, 'p': KERNEL + '/' + path, 'l': l, 'v': v[:len(names)]})
        return {'ops': names, 'p': struct_file, 'l': s['l'], 't': res}
    vnops = ops('vnodeops', KERNEL + '/sys/vnode.h', [
        ('fs/s5/s5vnops.c', 's5vnodeops', 's5'), ('fs/ufs/ufs_vnops.c', 'ufs_vnodeops', 'ufs'),
        ('fs/bfs/bfs_vnops.c', 'bfsvnodeops', 'bfs'), ('fs/specfs/specvnops.c', 'spec_vnodeops', 'specfs'),
        ('fs/fifofs/fifovnops.c', 'fifo_vnodeops', 'fifofs'), ('fs/namefs/namevno.c', 'nm_vnodeops', 'namefs'),
        ('fs/fdfs/fdops.c', 'fdfsvnodeops', 'fdfs'), ('fs/proc/prvnops.c', 'prvnodeops', 'proc'),
        ('fs/nfs/nfs_vnops.c', 'nfs_vnodeops', 'nfs'), ('fs/rfs/rf_vnops.c', 'rf_vnodeops', 'rfs'),
        ('fs/xnamfs/xnamvnops.c', 'xnam_vnodeops', 'xnamfs')])
    vfsops = ops('vfsops', KERNEL + '/sys/vfs.h', [
        ('fs/s5/s5vfsops.c', 's5vfsops', 's5'), ('fs/ufs/ufs_vfsops.c', 'ufs_vfsops', 'ufs'),
        ('fs/bfs/bfs_vfsops.c', 'bfsvfsops', 'bfs'), ('fs/specfs/specvfsops.c', 'spec_vfsops', 'specfs'),
        ('fs/fifofs/fifosubr.c', 'fifovfsops', 'fifofs'), ('fs/namefs/namevfs.c', 'nmvfsops', 'namefs'),
        ('fs/fdfs/fdops.c', 'fdfsvfsops', 'fdfs'), ('fs/proc/prvfsops.c', 'prvfsops', 'proc'),
        ('fs/nfs/nfs_vfsops.c', 'nfs_vfsops', 'nfs'), ('fs/rfs/rf_vfsops.c', 'rf_vfsops', 'rfs'),
        ('fs/xnamfs/xnamvfsops.c', 'xnam_vfsops', 'xnamfs')])
    segops = ops('seg_ops', KERNEL + '/vm/seg.h', [
        ('vm/seg_vn.c', 'segvn_ops', 'seg_vn'), ('vm/seg_map.c', 'segmap_ops', 'seg_map'),
        ('vm/seg_kmem.c', 'segkmem_ops', 'seg_kmem'), ('vm/seg_u.c', 'segu_ops', 'seg_u'),
        ('vm/seg_dev.c', 'segdev_ops', 'seg_dev'), ('vm/seg_objs.c', 'segobjs_ops', 'seg_objs'),
        ('vm/seg_dummy.c', 'segdummy_ops', 'seg_dummy'), ('vm/seg_vpix.c', 'segvpix_ops', 'seg_vpix')])

    clops = ops('classfuncs', KERNEL + '/sys/class.h', [
        ('disp/ts.c', 'ts_classfuncs', 'TS'), ('disp/rt.c', 'rt_classfuncs', 'RT'),
        ('disp/sysclass.c', 'sys_classfuncs', 'SYS')])
    # Косвенные вызовы: функция -> [код таблицы + номер операции]; v — vnode, f — vfs, s — сегмент, c — класс планировщика
    ind = []
    pats = (('v', r'\bVOP_(\w+)\s*\(', vnops['ops'], 'vop_'), ('f', r'\bVFS_(\w+)\s*\(', vfsops['ops'], 'vfs_'),
            ('s', r's_ops->(\w+)', segops['ops'], ''), ('c', r'\bCL_(\w+)\s*\(', clops['ops'], 'cl_'))
    for b in bodies:
        got = []
        for code, pat, names, pre in pats:
            for n in dict.fromkeys(re.findall(pat, b or '')):
                if pre + n.lower() in names:
                    got.append(code + str(names.index(pre + n.lower())))
        ind.append(got)

    # --- структуры всех заголовков ядра ---
    st = []
    for p in kfiles:
        if p.endswith('.h') and '/fp/' not in p and '/boot/' not in p:     # у загрузчика свои копии inode, filsys, iobuf
            st += structs(read(os.path.join(root, p)), p)

    # --- команды: библиотеки из makefile и функции libc/libadm… не разбираем: достаточно ключей -l ---
    libs = collections.defaultdict(set)
    for p in files:
        if not re.search(r'(\.mk|/[Mm]akefile)$', p) or not re.match(r'(cmd|ucbcmd|add-on|lib|ucblib)/', p):
            continue
        parts = p.split('/')
        owner = '/'.join(parts[:2])
        for line in read(os.path.join(root, p)).split('\n'):
            # закомментированные варианты и строки lint не описывают сборку программы
            if line.lstrip().startswith('#') or re.search(r'\bLINT\b|\blint\b|\bln\b|\brm\b|\bcp\b', line):
                continue
            for m in re.finditer(r'(?<![\w/$.-])-l([a-zA-Z][\w]*)\b', line):
                libs[owner].add(m.group(1))
    libs = {k: sorted(v) for k, v in sorted(libs.items())}

    # --- пакеты: имя, категория, зависимости ---
    pk = []
    for base in ('add-on', 'pkg', 'arch/mbus/add-on'):
        full = os.path.join(root, base)
        for d in sorted(os.listdir(full)):
            info = os.path.join(full, d, 'pkginfo')
            if not os.path.isfile(info):
                continue
            t = read(info)
            get = lambda k: (re.search(r'^' + k + r'=["\']?([^"\'\n]*)', t, re.M) or [None, ''])[1].strip()
            dep = os.path.join(full, d, 'depend')
            ds = re.findall(r'^\s*([PIR])\s+(\S+)[ \t]*(.*)$', read(dep), re.M) if os.path.isfile(dep) else []
            pk.append({'dir': base + '/' + d, 'pkg': get('PKG'), 'name': get('NAME'), 'cat': get('CATEGORY'),
                       'desc': get('DESC'), 'dep': [list(x) for x in ds]})

    # --- модули ядра master.d: строка mdev / sdev / mfsys / sassign ---
    md = {}
    base = os.path.join(root, KERNEL, 'master.d')
    for d in sorted(os.listdir(base)):
        if os.path.isdir(os.path.join(base, d)):
            e = {'files': sorted(os.listdir(os.path.join(base, d)))}
            for k in ('mdev', 'mfsys', 'stubs.c'):
                q = os.path.join(base, d, k)
                if os.path.isfile(q) and k != 'stubs.c':
                    e[k] = [x for x in read(q).split('\n') if x.strip() and x[0] not in '*#']
            md[d] = e

    # Псевдонимы имён: на диске Windows файл назван иначе, чем в репозитории, — ссылки должны вести на настоящее имя
    data = {'tree': tree, 'funcs': [[f['n'], f['p'], f['l'], f['s']] for f in funcs], 'calls': calls,
            'includes': incs, 'sys': sysc, 'vnops': vnops, 'vfsops': vfsops, 'segops': segops, 'clops': clops, 'ind': ind, 'structs': st,
            'libs': libs, 'pkgs': pk, 'master': md, 'real': real, 'ambiguous': dict(amb.most_common()),
            'files': {p: read(os.path.join(root, p)).count('\n') for p in files if p.startswith('uts/')}}
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False)
    print('файлов', len(files), 'функций ядра', len(funcs), 'вызовов', sum(map(len, calls)),
          'неоднозначных имён', len(amb), sum(amb.values()), 'syscalls', len(sysc), 'структур', len(st),
          'пакетов', len(pk), 'владельцев -l', len(libs))


if __name__ == '__main__':
    main()
