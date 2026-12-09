"""Элементы диалогов из ресурсов PE (exe/dll, RT_DIALOG): ID, класс, позиция, текст. Только ЧТЕНИЕ файла.

Запуск:  python dlgres.py <файл>            — список диалогов: номер, заголовок, число элементов;
         python dlgres.py <файл> <номер>    — элементы диалога (номер десятичный или 0x…).
Подписи часто лежат не в exe, а в языковых DLL рядом (…eng.dll, …ger.dll) — смотреть их.
Классы: #128 кнопка/флажок/радиокнопка, #129 поле ввода, #130 надпись, #131 список, #133 полоса прокрутки.
Поддерживает DIALOG и DIALOGEX, 32- и 64-битные PE.
"""

import struct
import sys

b = open(sys.argv[1], "rb").read()
pe = struct.unpack_from("<I", b, 0x3C)[0]
nsec = struct.unpack_from("<H", b, pe + 6)[0]
opt = struct.unpack_from("<H", b, pe + 20)[0]
magic = struct.unpack_from("<H", b, pe + 24)[0]
dd = pe + 24 + (96 if magic == 0x10B else 112)          # каталог данных; запись 2 — ресурсы
rsrc_rva = struct.unpack_from("<I", b, dd + 2 * 8)[0]
secs = [struct.unpack_from("<8sIIII", b, pe + 24 + opt + 40 * i)[1:] for i in range(nsec)]


def off(rva: int) -> int:
    """Смещение в файле по RVA."""
    for vsz, va, rsz, raw in secs:
        if va <= rva < va + max(vsz, rsz):
            return raw + rva - va
    raise ValueError(f"RVA {rva:#x} вне секций")


base = off(rsrc_rva)


def entries(o: int):
    """Записи каталога ресурсов: (имя/ID, смещение или 0x80000000|подкаталог)."""
    n1, n2 = struct.unpack_from("<HH", b, o + 12)
    for i in range(n1 + n2):
        yield struct.unpack_from("<II", b, o + 16 + 8 * i)


def leaf(val: int) -> bytes:
    """Данные ресурса: спуститься по первому языку до листа."""
    while val & 0x80000000:
        val = next(entries(base + (val & 0x7FFFFFFF)))[1]
    rva, size = struct.unpack_from("<II", b, base + val)
    return b[off(rva):off(rva) + size]


def read_sz(d: bytes, o: int):
    """Строка UTF-16 или порядковый номер (FFFF xxxx) → (текст, следующее смещение)."""
    if struct.unpack_from("<H", d, o)[0] == 0xFFFF:
        return f"#{struct.unpack_from('<H', d, o + 2)[0]}", o + 4
    e = o
    while struct.unpack_from("<H", d, e)[0]:
        e += 2
    return d[o:e].decode("utf-16-le"), e + 2


def parse(d: bytes):
    """Разобрать шаблон диалога → (заголовок, [(id, класс, x, y, текст)])."""
    ex = struct.unpack_from("<HH", d, 0) == (1, 0xFFFF)
    style = struct.unpack_from("<I", d, 12 if ex else 0)[0]
    n = struct.unpack_from("<H", d, 16 if ex else 8)[0]
    o = 26 if ex else 18
    _, o = read_sz(d, o)                                  # меню
    _, o = read_sz(d, o)                                  # класс окна
    title, o = read_sz(d, o)
    if style & 0x40:                                      # DS_SETFONT: размер [+вес, курсив] + имя шрифта
        o += 2 + (4 if ex else 0)
        _, o = read_sz(d, o)
    items = []
    for _ in range(n):
        o = (o + 3) & ~3
        if ex:
            x, y, w, h, cid = struct.unpack_from("<hhhhI", d, o + 12)
            o += 24
        else:
            x, y, w, h, cid = struct.unpack_from("<hhhhH", d, o + 8)
            o += 18
        cls, o = read_sz(d, o)
        text, o = read_sz(d, o)
        o += 2 + struct.unpack_from("<H", d, o)[0]        # доп. данные элемента
        items.append((cid & 0xFFFF, cls, x, y, text))
    return title, items


want = int(sys.argv[2], 0) if len(sys.argv) > 2 else None
for tid, tval in entries(base):
    if tid != 5:                                          # RT_DIALOG
        continue
    for did, dval in entries(base + (tval & 0x7FFFFFFF)):
        if did & 0x80000000:
            continue                                      # диалоги с именем-строкой пропускаем
        title, items = parse(leaf(dval))
        if want is None:
            print(f"{did:6}  {len(items):3} эл.  {title!r}")
        elif did == want:
            print(f"DIALOG {did} {title!r}")
            for cid, cls, x, y, text in sorted(items, key=lambda i: (i[3], i[2])):
                print(f"  {cid:04X}  {cls:<6} y={y:<4} x={x:<4} {text!r}")
