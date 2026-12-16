# -*- coding: utf-8 -*-
"""Правка проекта панели DIAScreen 1.9 (.dpa) скриптом: экраны, элементы, макросы. С панелью и ПЛК не связана.

Файл .dpa (разобран 15.12.2026): картинка BMP + «ABPD» + gzip; содержимое — байты XOR 0x64. Внутри — текст как в INI, строки через CRLF:
  [Screen] … [AuxKeyElement] … затем элементы экрана по порядку рисования: [Element] … [State] … [State] …
Строки Unicode: «wTextLen0=N» и следом N байт UTF-16LE (с нулевым концом). Язык 0 — русский, 1 — английский. Цвет — число BGR.
Макрос: «…MacroLen=N» и N байт: 02 'REV', затем строки (4 байта кода операции, текст, 4 операнда, 12 байт флагов, CRLF); последняя, пустая, —
  00 00 00 67 CRLF (её может не быть). N считает всё до следующего ключа, вместе с последним CRLF.
Код операции зависит от вида операндов, поэтому берётся с такой же строки, которую DIAScreen уже собрал (Corpus); нет образца — ошибка, а не догадка.

Порядок работы: DIAScreen закрыт или в нём открыт ДРУГОЙ файл → скрипт пишет новый файл → открыть в DIAScreen, Compile All, симулятор.
Функции, кроме Dpa.save, ничего не записывают.  Проверка: python -X utf8 dpa_edit.py ФАЙЛ.dpa
"""
import re
import struct
import sys
import zlib

KEY = 0x64
XOR = bytes(i ^ KEY for i in range(256))
END = b'\x00\x00\x00g\r\n'
FLAGS = b'\x01\x01\x01\x01' + b'\x00' * 8


def rgb(r, g, b):
    """Цвет DIAScreen (BGR одним числом)."""
    return r | g << 8 | b << 16


def lstr(s):
    """Строка макроса: длина int32 и байты ASCII."""
    return struct.pack('<I', len(s)) + s


class Element:
    """Один элемент: head — байты до первого [State], states — список байтов состояний."""

    def __init__(self, raw):
        k = [m.start() + 2 for m in re.finditer(rb'\r\n\[State\]\r\n', raw)]
        self.head = raw[:k[0]] if k else raw
        self.states = [raw[a:b] for a, b in zip(k, k[1:] + [len(raw)])]

    def raw(self):
        return self.head + b''.join(self.states)

    def copy(self):
        return Element(self.raw())

    def get(self, key):
        """Значение простого ключа заголовка (str) или None."""
        m = re.search(rb'\r\n' + key.encode() + rb'=([^\r\n]*)\r\n', self.head)
        return m.group(1).decode('latin1') if m else None

    def set(self, **kw):
        """Меняет простые ключи заголовка; ключа нет — KeyError (опечатка не должна пройти молча)."""
        for k, v in kw.items():
            self.head, n = re.subn(rb'(\r\n' + k.encode() + rb'=)[^\r\n]*(?=\r\n)', lambda m: m.group(1) + str(v).encode('latin1'), self.head, count=1)
            if not n:
                raise KeyError(f'{k}: нет у элемента Type={self.get("Type")} SubType={self.get("SubType")}')
        return self

    def place(self, x, y, w, h):
        """Место и размер, точки панели."""
        return self.set(X=x, Y=y, Width=w, Height=h)

    def sset(self, i, **kw):
        """Простые ключи состояния i."""
        s = self.states[i]
        for k, v in kw.items():
            s, n = re.subn(rb'(\r\n' + k.encode() + rb'=)[^\r\n]*(?=\r\n)', lambda m: m.group(1) + str(v).encode('latin1'), s, count=1)
            if not n:
                raise KeyError(f'{k}: нет в состоянии')
        self.states[i] = s
        return self

    def text(self, ru, en, size=None, i=None, size_en=None):
        """Надпись состояния i (None — всех) на двух языках; size — кегль обоих языков."""
        for j in range(len(self.states)) if i is None else [i]:
            for lang, t in ((0, ru), (1, en)):
                s = self.states[j]
                m = re.search(rb'\r\nwTextLen%d=(\d+)\r\n' % lang, s)
                b = (t.replace('\n', '\r\n') + '\0').encode('utf-16-le')
                self.states[j] = s[:m.start()] + b'\r\nwTextLen%d=%d\r\n' % (lang, len(b)) + b + s[m.end() + int(m.group(1)):]
            if size:
                self.sset(j, FontSize0=size, FontSize1=size_en or size)
        return self

    def color(self, i, bg, fg=None):
        """Сплошной цвет фона состояния i и цвет текста (FgFillType: 1 — сплошной, 6 — градиент кнопок)."""
        self.sset(i, FgColor=bg, FgFillType=1, FgFillColor=bg, FgFillStopColor0=bg, FgFillStopColor1=bg)
        return self.sset(i, FontColor=fg) if fg is not None else self

    def _pair(self, name, link, var, before):
        """Ставит ключи link=1 и name=var; нет их у образца — вставляет перед ключом before (как пишет DIAScreen)."""
        self.head = re.sub(rb'\r\n(?:%s|%s)=[^\r\n]*' % (link.encode(), name.encode()), b'', self.head)
        k = b'\r\n' + before.encode() + b'='
        assert self.head.count(k) == 1, before
        self.head = self.head.replace(k, f'\r\n{link}=1\r\n{name}={var}'.encode() + k)

    def interlock(self, var):
        """Элемент действует, только пока бит var = 1 (Interlock State On). Вид 1 — красный знак запрета; виды 0, 2, 3, 4 в симуляторе незаметны (16.12.2026)."""
        self._pair('InterLockVar', 'InterLockLink', var, 'InterLockLevel')
        return self.set(InterLockLevel=1, InterLockViewMode=1)

    def visible(self, var):
        """Элемент виден, только пока бит var = 1 (Invisible State Off)."""
        self._pair('VisibleVar', 'VisibleLink', var, 'VisibleCondition')
        return self.set(VisibleCondition=0)

    def nstates(self, n):
        """Ровно n состояний (Value 0…n−1), новые — копии последнего."""
        while len(self.states) < n:
            self.states.append(self.states[-1])
        self.states = self.states[:n]
        for i in range(n):
            self.sset(i, Value=i)
        return self

    def macro(self, name, blob):
        """Макрос элемента: name — BeforeExecMacroLen и т. п., blob — из Corpus.compile."""
        self.head = put_macro(self.head, name, blob)
        return self


def put_macro(b, name, blob):
    """Заменяет макрос name в байтах экрана или элемента."""
    m = re.search(rb'\r\n' + name.encode() + rb'=(\d+)\r\n', b)
    if not m:
        raise KeyError(name)
    n = int(m.group(1))
    tail = b[m.end() + n:]
    return b[:m.start()] + b'\r\n%s=%d\r\n' % (name.encode(), len(blob)) + blob + tail


def parse_macro(blob):
    """Строки макроса: [(код 4 байта, текст, (операнды), флаги)]."""
    assert blob[:4] == b'\x02REV', blob[:8]
    p, out = 4, []
    while p < len(blob) and blob[p:] != END:
        op = blob[p:p + 4]
        p += 4
        f = []
        for _ in range(5):
            n = struct.unpack_from('<I', blob, p)[0]
            f.append(blob[p + 4:p + 4 + n])
            p += 4 + n
        out.append((op, f[0], tuple(f[1:]), blob[p:p + 12]))
        assert blob[p + 12:p + 14] == b'\r\n', (p, blob[p:p + 20], f)
        p += 14
    return out


def shape(line):
    """Вид строки: операнды заменены классами — P (слово ПЛК D, X, Y), p (бит ПЛК), D ($), M ($M), b (бит $), I (*$), N (число)."""
    s = re.sub(r'\{\w+\}\d+@[DXY]\d+(?:\.\d+)?', lambda m: 'p' if '.' in m.group() else 'P', line)
    s = re.sub(r'\{\w+\}\d+@M\d+', 'p', s)
    s = re.sub(r'\*\$\d+', 'I', s)
    s = re.sub(r'\$M\d+', 'M', s)
    s = re.sub(r'\$\d+\.\d+', 'b', s)
    s = re.sub(r'\$\d+', 'D', s)
    s = re.sub(r'"[^"]*"', 'S', s)
    return re.sub(r'(?<![A-Za-z0-9_])-?\d+', 'N', s)


OPERAND = re.compile(r'\{\w+\}\d+@[DMXY]\d+(?:\.\d+)?|\*?\$M?\d+(?:\.\d+)?|ENRCPNO|"[^"]*"|(?<![A-Za-z0-9_])-?\d+')


class Corpus:
    """Образцы строк из всех макросов проекта: вид строки → (код, операнды, флаги)."""

    def __init__(self, body):
        self.t, self.lines = {}, 0
        for m in re.finditer(rb'\r\n\w*Macro\w*Len\w*=(\d+)\r\n(?=\x02REV)', body):
            for op, txt, ops, fl in parse_macro(body[m.end():m.end() + int(m.group(1))]):
                self.lines += 1
                self.t.setdefault(shape(txt.decode('latin1')) if not txt.startswith(b'#') else '#', []).append((op, txt, ops, fl))

    def line(self, line):
        """Одна строка → запись. Комментарий — только ASCII. Нет образца — LookupError."""
        line = line.strip()
        line.encode('ascii')
        key = '#' if line.startswith('#') else shape(line)
        if key not in self.t:
            raise LookupError(f'нет образца строки «{line}» ({key})')
        op, txt, ops, fl = self.t[key][0]
        if key == '#':
            new = tuple(line.replace(', ', ',').encode() if o else b'' for o in ops)     # DIAScreen хранит копию без пробела после запятой
        else:
            old, cur = OPERAND.findall(txt.decode('latin1')), OPERAND.findall(line)
            assert len(old) == len(cur), (line, txt)
            pool, new = list(zip(old, cur)), []
            for o in ops:
                s = o.decode('latin1')
                hit = next((i for i, (a, _) in enumerate(pool) if a.strip('"') == s), None)       # строка "RCP_" хранится без кавычек
                new.append(pool.pop(hit)[1].strip('"').encode() if hit is not None else o)
            if pool:
                raise LookupError(f'операнды {pool} строки «{line}» не нашлись в записи {ops}')
        return op + lstr(line.encode()) + b''.join(lstr(x) for x in new) + fl + b'\r\n'

    def compile(self, text):
        """Текст макроса → байты; проверяет пары IF/ENDIF, FOR/NEXT и предел IF ≤ 6."""
        lines = [x for x in text.strip().split('\n') if x.strip()]
        d = f = 0
        for x in lines:
            d += x.startswith('IF ') - (x.strip() == 'ENDIF')
            f += x.startswith('FOR ') - (x.strip() == 'NEXT')
            assert 0 <= d <= 6 and 0 <= f, x
        assert d == f == 0 and len(lines) <= 512
        return b'\x02REV' + b''.join(self.line(x) for x in lines) + END


class Dpa:
    """Проект панели в памяти: head — до первого экрана, screens — {номер: [байты экрана, [Element…]]} в порядке файла, tail — после экранов."""

    def __init__(self, path):
        b = open(path, 'rb').read()
        i = b.index(b'ABPD')
        self.pre, self.gz = b[:i + 4], b[i + 4:i + 14]
        body = zlib.decompressobj(31).decompress(b[i + 4:]).translate(XOR)
        self.body0 = body
        k = [m.start() + 2 for m in re.finditer(rb'\r\n\[Screen\]\r\n', body)]
        end = re.compile(rb'\r\n\[(?!Element\]|State\]|Screen\]|AuxKeyElement\])[A-Za-z][A-Za-z0-9_ ]+\]\r\n').search(body, k[-1]).start() + 2
        self.head, self.tail, self.screens = body[:k[0]], body[end:], {}
        for a, z in zip(k, k[1:] + [end]):
            s = body[a:z]
            e = [m.start() + 2 for m in re.finditer(rb'\r\n\[Element\]\r\n', s)]
            num = int(re.search(rb'\r\nID=(\d+)\r\n', s).group(1))
            self.screens[num] = [s[:e[0]] if e else s, [Element(s[p:q]) for p, q in zip(e, e[1:] + [len(s)])]]
        self.corpus = Corpus(body)

    def body(self):
        return self.head + b''.join(h + b''.join(e.raw() for e in els) for h, els in self.screens.values()) + self.tail

    def save(self, path):
        """ПИШЕТ файл .dpa (заголовок gzip — как у исходного)."""
        c = zlib.compressobj(9, zlib.DEFLATED, -15)
        b = self.body().translate(XOR)
        z = c.compress(b) + c.flush()
        open(path, 'wb').write(self.pre + self.gz + z + struct.pack('<II', zlib.crc32(b), len(b) & 0xffffffff))

    def find(self, screen, **kw):
        """Единственный элемент экрана, у которого ключи равны kw (строками)."""
        r = [e for e in self.screens[screen][1] if all(e.get(k) == str(v) for k, v in kw.items())]
        assert len(r) == 1, (screen, kw, len(r))
        return r[0]

    def set_elements(self, screen, els):
        """Новый состав экрана; nPartsID — по порядку с 1, без повторов."""
        for i, e in enumerate(els, 1):
            e.set(nPartsID=i)
        self.screens[screen][1] = els


if __name__ == '__main__':
    d = Dpa(sys.argv[1])
    print('экраны', list(d.screens), '| обратно байт в байт:', d.body() == d.body0, '| строк макросов', d.corpus.lines, 'видов', len(d.corpus.t))
    bad = n = flags = 0                                     # flags — отличие только в 12 байтах флагов: их DIAScreen меняет сам, на сборку не влияет
    for key, recs in d.corpus.t.items():                     # каждую строку проекта собираем сами и сравниваем с записью DIAScreen
        for op, txt, ops, fl in recs:
            n += 1
            ref = op + lstr(txt) + b''.join(lstr(x) for x in ops) + fl + b'\r\n'
            try:
                got = d.corpus.line(txt.decode('latin1'))
                ok = got[:-14] == ref[:-14]
                flags += ok and got != ref
            except Exception as ex:                          # noqa: BLE001 — нужен счёт, а не остановка
                ok = False
            if not ok:
                bad += 1
                if bad <= 25:
                    print('  не совпало:', key, txt, ops, op.hex(), recs[0][0].hex(), recs[0][1])
    print(f'строк собрано верно {n - bad} из {n}; из них с другими флагами {flags}')
