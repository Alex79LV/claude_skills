#!/usr/bin/env python3
"""Разбор копии программы станка FOM (ЧПУ Tex Computer, файлы FileCN.*).

Только ЧИТАЕТ файлы копии: ничего не пишет ни в папку, ни в станок.
Нужен Python 3.9+, без сторонних пакетов. Кодировка исходников — cp1252.

  fom.py info  ПАПКА               состав копии, версии, оси, непарные блоки
  fom.py msg   ПАПКА 2301 [...]    текст сообщения и все места, где оно выдаётся, с условиями
  fom.py sig   ПАПКА ИМЯ|АДРЕС     объявление сигнала, кто пишет, кто читает (i0, o_lampada..., f1024)
  fom.py find  ПАПКА ВЫРАЖЕНИЕ     поиск регулярным выражением с блоком и условиями
  fom.py diff  СТАРАЯ НОВАЯ [-b БЛОК]  отличия: версии, параметры, тексты, адреса, блоки программы
  fom.py selftest                  проверка разбора на встроенном вымышленном примере
"""
import argparse
import collections
import difflib
import pathlib
import re
import sys

ENC = 'cp1252'
CODE = ('.plp', '.plc', '.blc', '.cnc')      # файлы с программой, в порядке чтения
CONTAINER = {'DEFM': 'ENDM', 'SBR': 'ENDSBR', 'BLOCK': 'ENDBL', 'PROGRAM': 'ENDPR'}
CLOSERS = {v: k for k, v in CONTAINER.items()}
# Команды, которые выдают сообщение. Аргументом бывает номер или имя константы.
EMIT = re.compile(r'\b(PRINTMSG|MESSAGE|FAULT|FAL|WARNING|ERRORE|MACRO_ERR\w*)\b', re.I)
# IF в одну строку: после условия сразу идёт действие, ENDIF у такой строки нет.
ONE_LINE = re.compile(r'\s(JUMP|JMP|RETURN|EXIT|CALL|STOP|CBLOCK|ERROR|DELAY)\b', re.I)
DECL = re.compile(r'^\s*([A-Za-z_]\w*)\s*=>\s*([^;]*?)\s*(?:;(.*))?$')
# Пробелы вокруг знаков: разные редакции расставляют их по-разному, смысла это не меняет.
SPACES = re.compile(r'\s*([=<>+\-*/(),\[\]])\s*')
WORD = re.compile(r'[A-Za-z_]\w*')
# Значения паролей и кодов обхода в вывод не попадают: отчёт могут переслать.
SECRET = re.compile(r'((?:password|passw|pwd)\w*\s*(?:=>|=|<>|:)\s*)("?)[\w$]+\2', re.I)


def clean(text):
    """Строка для вывода: без лишних пробелов и со скрытыми значениями паролей."""
    return SECRET.sub(r'\1***', re.sub(r'\s+', ' ', text.strip()))


def split_comment(line):
    """Делит строку на код и комментарий; «;» внутри кавычек комментарием не считается."""
    quoted = False
    for i, ch in enumerate(line):
        if ch == '"':
            quoted = not quoted
        elif ch == ';' and not quoted:
            return line[:i], line[i + 1:].strip()
    return line, ''


class Line:
    """Строка программы с контекстом: файл, номер, блок, раздел, условия компиляции и выполнения."""
    __slots__ = ('file', 'no', 'raw', 'code', 'comment', 'block', 'region', 'pre', 'cond', 'cont')


class Machine:
    """Копия одного станка: программы, параметры и тексты сообщений из папки."""

    def __init__(self, folder):
        self.dir = pathlib.Path(folder)
        if not self.dir.is_dir():
            sys.exit(f'нет папки: {folder}')
        self.files = {}
        for p in sorted(self.dir.iterdir()):
            ext = '_par' if p.name.lower().endswith('_par') else p.suffix.lower()
            if p.is_file():
                if ext in self.files and ext in CODE:
                    print(f'! два файла {ext}: беру {self.files[ext].name}, пропускаю {p.name}')
                self.files.setdefault(ext, p)
        if '.plc' not in self.files and '_par' not in self.files:
            sys.exit(f'в папке {folder} нет ни .PLC, ни _PAR — это не копия FOM')
        self.unbalanced = []
        self.lines = [ln for ext in CODE for ln in self.parse(self.text(ext), ext)]
        self.decl = collections.defaultdict(list)   # имя -> [(адрес, комментарий, Line)]
        self.addr = collections.defaultdict(list)   # адрес -> [имя]
        for ln in self.lines:
            m = DECL.match(ln.raw)
            if m:
                self.decl[m[1].lower()].append((m[2].strip(), (m[3] or '').strip(), ln))
                self.addr[m[2].strip().lower()].append(m[1])
        self.msg = {}
        for raw in self.text('.msg').splitlines():
            m = re.match(r'\s*(\d+)\s*=(.*)', raw)
            if m:
                self.msg[int(m[1])] = m[2].strip()

    def text(self, ext):
        """Содержимое файла с данным расширением; пустая строка, если файла нет."""
        p = self.files.get(ext)
        return p.read_bytes().decode(ENC, 'replace').replace('\r', '') if p else ''

    def parse(self, text, ext):
        """Размечает строки контекстом. Непарные IF внутри блока записывает в self.unbalanced:
        в таких блоках показанным условиям верить нельзя, их читают по исходнику."""
        out, regions, pre, cond, block, prev = [], [], [], [], '', None
        ladder = []                       # строки LOAD/AND/OR/TIM перед «голым» IF
        for no, raw in enumerate(text.split('\n'), 1):
            code, comment = split_comment(raw)
            s = code.strip()
            up = s.upper()
            r = re.match(r'\s*;\s*#(END)?REGION\b\s*(.*)', raw, re.I)
            if r:
                regions = regions[:-1] if r[1] else regions + [r[2].strip()]
            word = re.match(r'#?\w+', up)
            word = word[0] if word else ''
            # Закрывающие слова обрабатываются до записи строки, открывающие — после.
            if word in CLOSERS:
                if cond:
                    self.unbalanced.append((ext, block, no))
                cond = []
            elif up.startswith('#ELSE IF') and pre:
                pre[-1] = s[8:].strip()
            elif word == '#ELSE' and pre:
                pre[-1] = f'НЕ ({pre[-1]})'
            elif word == '#ENDIF' and pre:
                pre.pop()
            elif re.match(r'ELSE\s+IF\b', up) and cond:
                cond[-1] = ('IF', '(прежние ветки не сработали) ' + re.sub(r'(?i)^ELSE\s+IF\b', '', s).strip())
            elif word == 'ELSE' and cond:
                cond[-1] = ('IF', f'НЕ ({cond[-1][1]})')
            elif word == 'ENDIF' and cond and cond[-1][0] == 'IF':
                cond.pop()
            elif word == 'ENDSEL' and cond:
                cond.pop()
            elif word == 'WEND' and cond:
                cond.pop()
            elif word == 'CASE' and cond and cond[-1][0] == 'SEL':
                head = cond[-1][1].split(' = ')[0]
                cond[-1] = ('SEL', f'{head} = {s[4:].strip()}')
            ln = Line()
            ln.file, ln.no, ln.raw, ln.code, ln.comment = ext, no, raw, s, comment
            ln.block, ln.region = block, ' / '.join(regions)
            ln.pre, ln.cond = tuple(pre), tuple(c for _, c in cond)
            # Вызов макроса с переносом: строка продолжает предыдущую, если та кончилась запятой.
            ln.cont = bool(prev and (prev.code.endswith(',')))
            out.append(ln)
            if s:
                prev = ln
            if word in CONTAINER:
                block = f'{word} {s.split(None, 1)[1].strip()}' if ' ' in s else word
                cond = []
            elif word in CLOSERS:
                block = ''
            elif word == '#IF':
                pre.append(s[3:].strip())
            elif word in ('IF', 'IFU'):
                rest = s[len(word):].strip()
                if not rest and ladder:
                    rest = ' '.join(ladder)
                if not ONE_LINE.search(' ' + rest):
                    cond.append(('IF', ('фронт: ' if word == 'IFU' else '') + (rest or '?')))
            elif word == 'SELECT':
                cond.append(('SEL', re.sub(r'(?i)^SELECT\s+(ON\s+)?', '', s)))
            elif word == 'WHILE':
                cond.append(('WHILE', s))
            if word in ('LOAD', 'LD'):
                ladder = [s]
            elif word in ('AND', 'OR', 'TIM') and ladder:
                ladder.append(s)
            elif s:
                ladder = []
        if cond:                          # незакрытое условие вне блоков: конец файла
            self.unbalanced.append((ext, 'основная программа', len(out)))
        return out

    def describe(self, name):
        """Адреса и комментарий объявления имени — для расшифровки условий."""
        d = self.decl.get(name.lower())
        if not d:
            return ''
        addrs = list(dict.fromkeys(a for a, _, _ in d))
        note = next((c for _, c, _ in d if c), '')
        return f'{name} = {", ".join(addrs[:3])}' + (f' — {clean(note)}' if note else '')


def show(m, ln, explain=False):
    """Печатает строку с блоком, разделом и условиями; explain — ещё и расшифровку сигналов."""
    where = ' · '.join(x for x in (ln.block, ln.region) if x)
    print(f'{m.files[ln.file].name}:{ln.no}  [{where}]' if where else f'{m.files[ln.file].name}:{ln.no}')
    if ln.pre:
        print('    вариант сборки: ' + ' И '.join(clean(p) for p in ln.pre))
    for c in ln.cond:
        print('    если ' + clean(c))
    print('    > ' + clean(ln.raw))
    if explain:
        names = dict.fromkeys(w for c in ln.cond for w in WORD.findall(c))
        for d in filter(None, (m.describe(w) for w in names)):
            print('      · ' + d)


def message_lines(m, num):
    """Строки, выдающие сообщение num: по номеру или по имени константы с этим значением."""
    names = [n for n in m.addr.get(str(num), []) if re.match(r'[A-Z]+\d{3,5}_', n, re.I)]
    rx = re.compile(r'(?<![\w.])(?:' + '|'.join([str(num)] + names) + r')(?![\w.])', re.I)
    return names, [ln for ln in m.lines
                   if ln.code and '=>' not in ln.code and rx.search(ln.code) and EMIT.search(ln.code)]


def cmd_msg(a):
    """Текст сообщения и места выдачи с цепочкой условий."""
    m = Machine(a.folder)
    for num in a.numbers:
        names, hits = message_lines(m, num)
        texts = [m.msg[num]] if num in m.msg else []
        texts += [c for n in names for _, c, _ in m.decl[n.lower()] if c]
        texts += [h.comment for h in hits if h.comment]
        print(f'=== {num}: ' + (' | '.join(dict.fromkeys(map(clean, texts))) or 'текста в копии нет'))
        for h in hits:
            show(m, h, True)
        if not hits:
            print('    прямой выдачи не найдено: номер может вычисляться или приходить от ЧПУ (INFO 5)')


def cmd_sig(a):
    """Объявления сигнала, записи и чтения. Запрос по адресу разворачивается во все имена."""
    m = Machine(a.folder)
    names = list(dict.fromkeys(m.addr.get(a.name.lower(), []))) or [a.name]
    for name in names:
        print(f'=== {name}')
        for addr, note, ln in m.decl.get(name.lower(), []):
            pre = ' И '.join(ln.pre)
            print(f'  {addr:10} {clean(note)}' + (f'   [сборка: {clean(pre)}]' if pre else ''))
        rx = re.compile(r'(?<!\w)' + re.escape(name) + r'(?!\w)', re.I)
        groups = {'ПИШЕТ': [], 'ПИШЕТ через макрос (по имени параметра)': [], 'ЧИТАЕТ': []}
        # Запись — имя слева от «=» в начале команды, в том числе после PULSE с временем.
        wr = re.compile(r'^\s*(?:PULSE\s+\S+\s+)?' + re.escape(name) + r'\s*(?:\[[^\]]*\]\s*)?=', re.I)
        mac = re.compile(r'\b(?:o|io)_\w+\s*=\s*' + re.escape(name) + r'(?!\w)', re.I)
        for ln in m.lines:
            if not ln.code or '=>' in ln.code or not rx.search(ln.code):
                continue
            if mac.search(ln.code) and (ln.cont or ',' in ln.code):
                groups['ПИШЕТ через макрос (по имени параметра)'].append(ln)
            elif wr.match(ln.code) and not ln.cont:
                groups['ПИШЕТ'].append(ln)
            elif re.match(r'\s*PULSE\s+-1\s+' + re.escape(name), ln.code, re.I):
                groups['ПИШЕТ'].append(ln)
            else:
                groups['ЧИТАЕТ'].append(ln)
        for title, lst in groups.items():
            print(f'  -- {title}: {len(lst)}')
            for ln in lst[:a.max]:
                show(m, ln)
            if len(lst) > a.max:
                print(f'    … ещё {len(lst) - a.max}, показать: --max {len(lst)}')


def cmd_find(a):
    """Поиск по коду и комментариям с контекстом."""
    m = Machine(a.folder)
    hits = [ln for ln in m.lines if re.search(a.regex, ln.raw, re.I)]
    for ln in hits[:a.max]:
        show(m, ln)
    print(f'найдено {len(hits)}, показано {min(len(hits), a.max)}')


def params(m):
    """Файл _PAR -> {(раздел, имя, номер повтора): значение}."""
    out, sec, seen = {}, '', collections.Counter()
    for raw in m.text('_par').splitlines():
        if raw.startswith('---'):
            sec = raw.strip('- ')
            continue
        r = re.match(r'(.*\S)\s*:\s*(.*)$', raw)
        if r and ' : ' in raw:                       # делим по « : », а не по «::» внутри имени
            left, right = raw.split(' : ', 1)
            r = (None, left.strip(), right.strip())
        if r:
            key = (sec, re.sub(r'\s+', ' ', r[1].strip()))
            seen[key] += 1
            out[key + (seen[key],)] = r[2].strip()
    return out


def versions(m):
    """Строки с версией из начала каждого файла."""
    out = {}
    for ext, p in m.files.items():
        if ext in CODE + ('.msg', '.pmt', '_par'):
            head = [clean(x.strip('; *-')) for x in m.text(ext).splitlines()[:12]]
            out[ext] = ' / '.join(x for x in head if re.search(r'VER|\bREV|POWER', x, re.I))
    return out


def cmd_info(a):
    """Состав копии, версии, оси и доля блоков, где разбор условий ненадёжен."""
    m = Machine(a.folder)
    ver = versions(m)
    for ext, p in m.files.items():
        size = p.stat().st_size
        print(f'{p.name:16} {size:8} байт  {"ПУСТОЙ" if size == 0 else ver.get(ext, "")}')
    for (sec, key, _), val in params(m).items():
        if re.search(r'nomi degli assi|assi installati|axes? names?', key, re.I):
            print(f'{key}: {val}')
    blocks = {(ln.file, ln.block) for ln in m.lines if ln.block}
    print(f'объявлений {len(m.decl)}, блоков {len(blocks)}, сообщений в .MSG {len(m.msg)}')
    print(f'блоков с непарным IF (условия читать по исходнику): {len(m.unbalanced)}')
    for ext, b, no in m.unbalanced[:20]:
        print(f'  {m.files[ext].name}:{no} {b}')


def body(m):
    """Программа по блокам: {(файл, блок или раздел): [строки]} без комментариев и лишних пробелов."""
    out = collections.defaultdict(list)
    for ln in m.lines:
        if ln.code and '=>' not in ln.code:
            out[ln.file, ln.block or f'(раздел) {ln.region}'].append(SPACES.sub(r'\1', clean(ln.code)))
    return out


def cmd_diff(a):
    """Сравнение двух копий. Комментарии и пробелы различием не считаются."""
    x, y = Machine(a.old), Machine(a.new)
    bx, by = body(x), body(y)
    if a.block:
        for k in [k for k in dict.fromkeys([*bx, *by]) if a.block.lower() in k[1].lower()]:
            for d in difflib.unified_diff(bx.get(k, []), by.get(k, []), f'старая {k}', f'новая {k}', lineterm='', n=2):
                print(d)
        return
    vx, vy = versions(x), versions(y)
    print('== Версии')
    for e in dict.fromkeys([*vx, *vy]):
        print(f'  {e:5} {vx.get(e, "нет файла")}' + ('' if vx.get(e) == vy.get(e) else f'  ->  {vy.get(e, "нет файла")}'))

    def table(title, p, q, name):
        """Печатает добавленные, удалённые и изменённые значения двух словарей."""
        ch = [k for k in dict.fromkeys([*p, *q]) if p.get(k) != q.get(k)]
        print(f'== {title}: {len(ch)}')
        for k in ch[:a.max]:
            print(f'  {name(k)}: {clean(str(p.get(k, "нет")))} -> {clean(str(q.get(k, "нет")))}')
        if len(ch) > a.max:
            print(f'  … ещё {len(ch) - a.max}, показать: --max {len(ch)}')

    table('Параметры _PAR', params(x), params(y), lambda k: f'[{k[0]}] {k[1]}' + (f' #{k[2]}' if k[2] > 1 else ''))
    table('Тексты .MSG', x.msg, y.msg, str)
    table('Адреса и константы', {k: ' | '.join(d[0] for d in v) for k, v in x.decl.items()},
          {k: ' | '.join(d[0] for d in v) for k, v in y.decl.items()}, str)
    ch = [k for k in dict.fromkeys([*bx, *by]) if bx.get(k) != by.get(k)]
    print(f'== Блоки программы: {len(ch)} (подробно: -b ИМЯ)')
    for k in ch[:a.max]:
        ops = [d[0] for d in difflib.ndiff(bx.get(k, []), by.get(k, []))] if len(bx.get(k, [])) < 400 else []
        note = 'нет в старой' if k not in bx else 'нет в новой' if k not in by else \
            f'-{ops.count("-")} +{ops.count("+")} строк' if ops else 'изменён'
        print(f'  {k[0]} {k[1]}: {note}')
    if len(ch) > a.max:
        print(f'  … ещё {len(ch) - a.max}, показать: --max {len(ch)}')


# Вымышленная программа для selftest: проверяет вложенность, ELSE, однострочный IF, SELECT и LOAD/TIM.
SAMPLE = '''\
#IF prova
i_porta => i5 ; porta chiusa
#ELSE
i_porta => f90 ; porta chiusa
#ENDIF
o_luce => o7 ; lampada
SBR Prova
  IF i_porta
    o_luce = 1
  ELSE
    IF f_t JUMP 1
    PrintMsg FAULT, 7001 ; porta aperta
  ENDIF
  SELECT ON w_stato
    CASE 2
      PULSE 3 o_luce=0
  ENDSEL
  LOAD w_nodo<>8
  TIM 2
  IF
    FAULT 7002
  ENDIF
ENDSBR
passwordX = 1234
'''


def cmd_selftest(_):
    """Проверяет разбор на SAMPLE во временной папке; при ошибке — исключение AssertionError."""
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        (pathlib.Path(d) / 'FileCN.PLC').write_text(SAMPLE, ENC)
        m = Machine(d)
        assert not m.unbalanced, m.unbalanced
        h = message_lines(m, 7001)[1]
        assert len(h) == 1 and h[0].cond == ('НЕ (i_porta)',) and h[0].block == 'SBR Prova'
        assert message_lines(m, 7002)[1][0].cond == ('LOAD w_nodo<>8 TIM 2',)
        assert [a for a, _, _ in m.decl['i_porta']] == ['i5', 'f90']
        p = next(ln for ln in m.lines if ln.code.startswith('PULSE'))
        assert p.cond == ('w_stato = 2',), p.cond
        assert '1234' not in clean(m.lines[-2].raw)
    print('selftest: OK')


def main():
    """Разбор командной строки и запуск команды."""
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)

    def add(name, fn, *args):
        p = sub.add_parser(name)
        for n, kw in args:
            p.add_argument(*n.split(), **kw)
        p.set_defaults(fn=fn)

    lim = ('--max', dict(type=int, default=25))
    add('info', cmd_info, ('folder', {}))
    add('msg', cmd_msg, ('folder', {}), ('numbers', dict(nargs='+', type=int)))
    add('sig', cmd_sig, ('folder', {}), ('name', {}), lim)
    add('find', cmd_find, ('folder', {}), ('regex', {}), lim)
    add('diff', cmd_diff, ('old', {}), ('new', {}), ('-b --block', {}), lim)
    add('selftest', cmd_selftest)
    a = ap.parse_args()
    a.fn(a)


if __name__ == '__main__':
    main()
