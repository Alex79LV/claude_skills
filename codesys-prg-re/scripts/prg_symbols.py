# -*- coding: utf-8 -*-
"""Таблица символов для Ghidra по загрузочному проекту CoDeSys 2.3 SP RTE (x86): DEFAULT.PRG + VARLIST.CSV.

ЧИТАЕТ DEFAULT.PRG, VARLIST.CSV и (необязательно) файл имён POU; ПИШЕТ symbols.csv для SetupCoDeSys.java.
Раскладка, на которую опирается скрипт, и как её проверить — FORMAT.md навыка.

Находит сам:
- функцию заполнения таблицы POU (`call $+5 / pop edx`, затем `mov [0x2000+4i],размер` / `add eax,rel` / `mov [4i],eax`);
- список внешних функций «имя\\0 u16» (начало — первое имя из KNOWN_EXT_START, по умолчанию TAN), слот = u16 + k,
  сдвиг k подбирается по данным (SV530: 1, AKS 6xxx: 13), см. externals_offset();
- базы областей: `mov dword [AREA_TAB + 4k], база`, k = номер области VARLIST; AREA_TAB = заголовок +0x28 плюс 0x2000
  (SV530: 0x4004, AKS 6xxx: 0x4034);
- число аргументов каждого слота по местам вызова `call [4i]` + `add esp,N`.

Запуск:
  python -X utf8 prg_symbols.py DEFAULT.PRG VARLIST.CSV symbols.csv [names.csv] [--area-tab АДРЕС]  (по умолчанию — заголовок +0x28 плюс 0x2000)
names.csv (необязательно): строки `номер;имя;пояснение` — известные имена POU (PLC_PRG, найденные станции…).
Ошибки разбора прерывают работу с понятным сообщением: таблица символов без таблицы POU бесполезна.
"""
import collections
import re
import struct
import sys

TYPE_SIZE = {"BOOL": 1, "BYTE": 1, "USINT": 1, "SINT": 1, "WORD": 2, "INT": 2, "UINT": 2, "DWORD": 4, "DINT": 4,
             "UDINT": 4, "REAL": 4, "TIME": 4, "DT": 4, "TOD": 4, "DATE": 4, "LREAL": 8}
KNOWN_EXT_START = (b"TAN\x00", b"ABS\x00", b"SQRT\x00")


def parse_pou_table(d):
    """{номер POU: (смещение кода в файле, размер)} и смещение функции заполнения."""
    m = re.search(rb"\xe8\x00\x00\x00\x00\x5a", d)
    if not m:
        raise SystemExit("не найдена функция заполнения таблицы POU (call $+5 / pop edx)")
    base = m.start() + 5  # смещение pop edx = значение edx во время работы
    sizes, addrs = {}, {}
    i = base + 1
    while i < len(d) - 12:
        if d[i:i + 2] == b"\xc7\x05":
            slot, val = struct.unpack_from("<II", d, i + 2)
            sizes[slot] = val
            i += 10
        elif d[i:i + 3] == b"\x8b\xc2\x05" and d[i + 7] == 0xA3:
            rel = struct.unpack_from("<i", d, i + 3)[0]
            slot = struct.unpack_from("<I", d, i + 8)[0]
            addrs[slot] = base + rel
            i += 12
        elif d[i] == 0xC9 and d[i - 1] == 0x5B:  # pop ebx / leave — конец функции
            break
        else:
            i += 1
    if not addrs:
        raise SystemExit("функция заполнения найдена, но адресов POU в ней нет — раскладка другая, см. FORMAT.md")
    return {slot // 4: (a, sizes.get(slot + 0x2000, 0)) for slot, a in addrs.items()}, m.start()


def externals_offset(d, raw, pous):
    """Сдвиг k в правиле «слот = u16 + k» для внешних функций.

    Сдвиг зависит от проекта: у SV530 (SP RTE 2010) k = 1, у AKS 6xxx (2009) k = 13. В обоих случаях он равен
    наименьшему слоту с кодом POU, но надёжнее подобрать его по данным. Подходит k, при котором ни один слот внешней
    функции не совпадает со слотом кода; из таких берётся k с наибольшим числом вызовов `call [4*слот]` по этим слотам.
    raw — {u16: имя}. Возвращает (k, число вызовов) или поднимает SystemExit, если подходящего сдвига нет."""
    calls = collections.Counter()
    for m in re.finditer(rb"\xff\x15(....)", d, re.S):
        cell = struct.unpack("<I", m.group(1))[0]
        if cell % 4 == 0 and cell < 0x2000:
            calls[cell // 4] += 1
    best = None
    for k in range(-8, 65):
        if any(u + k in pous for u in raw):
            continue
        n = sum(calls.get(u + k, 0) for u in raw)
        if best is None or n > best[1]:
            best = (k, n)
    if best is None or best[1] == 0:
        raise SystemExit("не найден сдвиг слотов внешних функций без пересечения с кодом — см. FORMAT.md")
    return best


def parse_externals(d, pous=None):
    """{слот: имя} внешних функций. Список «имя\\0 u16» в конце блока кода.
    Слот = u16 + k; k подбирается externals_offset() по таблице POU (без pous — k = 1, как у SV530)."""
    # начало списка — известное имя, перед которым не латинская буква (иначе «TAN» нашёлся бы внутри «ATAN»).
    # bytes.isalpha() — только ASCII: перед первым именем стоит FF, а chr(0xFF) = «ÿ» str.isalpha() считает буквой.
    starts = [m.start() for s in KNOWN_EXT_START for m in re.finditer(re.escape(s), d)
              if not d[m.start() - 1:m.start()].isalpha()]
    # из нескольких совпадений берём то, с которого читается самый длинный список
    best = {}
    for i in starts:
        ext = {}
        while True:
            j = d.find(b"\x00", i)
            name = d[i:j].decode("latin-1")
            if not name or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
                break
            ext[struct.unpack_from("<H", d, j + 1)[0]] = name
            i = j + 3
        if len(ext) > len(best):
            best = ext
    k = externals_offset(d, best, pous)[0] if pous else 1
    return {u + k: name for u, name in best.items()}


def area_bases(d, tab):
    """{номер области: база} из `mov dword [tab+4k], imm32` (C7 05 addr imm). Первое ненулевое значение на ячейку."""
    bases = {}
    for k in range(0, 8):
        pat = b"\xc7\x05" + struct.pack("<I", tab + 4 * k)
        for m in re.finditer(re.escape(pat), d):
            v = struct.unpack_from("<I", d, m.end())[0]
            if v:
                bases.setdefault(k, v)
                break
    return bases


def count_args(d):
    """{слот: число 4-байтных аргументов} — самое частое `add esp,N` после `call [4*слот]`."""
    votes = collections.defaultdict(collections.Counter)
    for m in re.finditer(rb"\xff\x15(....)", d, re.S):
        cell = struct.unpack("<I", m.group(1))[0]
        if cell % 4 or cell >= 0x2000:
            continue
        nxt = m.end()
        votes[cell // 4][d[nxt + 2] // 4 if d[nxt:nxt + 2] == b"\x83\xc4" else 0] += 1
    return {s: c.most_common(1)[0][0] for s, c in votes.items()}


def parse_varlist(path, bases):
    """[(адрес, размер, тип, имя)] — скаляры и агрегаты без скаляра по тому же адресу. BOOL в %I/%Q — смещение в битах."""
    rows = []
    for line in open(path, encoding="latin-1"):
        if line.startswith(";") or line.count(":") < 4:
            continue
        name, typ, area, off, size = line.strip().split(":")[:5]
        area, off, size = int(area), int(off), int(size)
        if area not in bases:
            continue
        if typ == "BOOL" and area in (1, 2):
            addr, name, size = bases[area] + off // 8, f"{name}@bit{off % 8}", 1
        else:
            addr = bases[area] + off
        rows.append((addr, size, typ, name.lstrip(".")))
    scalar_at = {a for a, s, t, n in rows if t != "DATA"}
    return sorted(r for r in rows if r[2] != "DATA" or r[0] not in scalar_at)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    tab = None  # по умолчанию — из заголовка файла (см. ниже)
    if "--area-tab" in sys.argv:
        tab = int(sys.argv[sys.argv.index("--area-tab") + 1], 0)
        args = [a for a in args if a != sys.argv[sys.argv.index("--area-tab") + 1]]
    if len(args) < 3:
        raise SystemExit(__doc__)
    prg, varlist, out = args[:3]
    names = {}
    if len(args) > 3:
        for line in open(args[3], encoding="utf-8"):
            f = line.rstrip("\n").split(";")
            if f and f[0].strip().isdigit():
                names[int(f[0])] = (f[1], (f[2] if len(f) > 2 else "").replace(";", ","))
    d = open(prg, "rb").read()
    if tab is None:
        # Таблица баз областей лежит за таблицей размеров POU: заголовок +0x28 = адрес таблицы размеров
        # (SV530: 0x2004 -> базы с 0x4004; AKS 6xxx: 0x2034 -> базы с 0x4034). Базы пишутся в [таблица + 4*k].
        tab = struct.unpack_from("<I", d, 0x28)[0] + 0x2000
    pous, init_at = parse_pou_table(d)
    ext = parse_externals(d, pous)
    clash = sorted(set(ext) & set(pous))
    if clash:
        raise SystemExit(f"слоты внешних функций совпали со слотами POU {clash[:10]} — проверьте правило «u16 + k»")
    # Якорь для проверки сдвига: TON — самая вызываемая внешняя функция; у вызова в экземпляр пишутся IN (+5) и PT (+6)
    ton = next((s for s, n in ext.items() if n == "TON"), None)
    if ton is not None:
        print(f"TON = слот {ton}")
    bases = area_bases(d, tab)
    vars_ = parse_varlist(varlist, bases)
    nargs = count_args(d)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write("kind;slot;addr;size;name;note;nargs\n")
        for n, (a, s) in sorted(pous.items()):
            name, note = names.get(n, (f"POU_{n:03d}", ""))
            f.write(f"POU;{n};{a:x};{s:x};{name};{note};{nargs.get(n, -1)}\n")
        f.write(f"INIT;0;{init_at:x};0;InitPouTable;заполняет таблицу POU;0\n")
        for n, name in sorted(ext.items()):
            f.write(f"EXT;{n};0;0;{name};библиотека среды;{nargs.get(n, -1)}\n")
        for a, s, t, n in vars_:
            f.write(f"VAR;0;{a:x};{s};{n};{t};\n")
        for k, b in sorted(bases.items()):
            f.write(f"AREA;{k};{b:x};0;AREA{k};база области {k};\n")
    print(f"POU {len(pous)}, внешних {len(ext)}, областей {[(k, hex(b)) for k, b in sorted(bases.items())]}, "
          f"переменных {len(vars_)} -> {out}")


if __name__ == "__main__":
    main()
