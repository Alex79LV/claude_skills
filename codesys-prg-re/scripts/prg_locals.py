# -*- coding: utf-8 -*-
"""Второй проход разметки: имена полей экземпляров программ CoDeSys по псевдокоду первого прохода.

Программа CoDeSys (PROGRAM) хранит экземпляр по фиксированному адресу области данных. Ведущий перед её вызовом
пишет туда входы и указатели, а после вызова забирает выходы:
    _DAT_0003c63c = &Job_usJob_Maschine;  DAT_0003c5f6 = gxBreak;  (*pPOU_484)();  Fehler_w = _DAT_0003c5cd;
Скрипт даёт полям имена `POU_484.p_Job_usJob_Maschine`, `POU_484.in_gxBreak`, `POU_484.out_Fehler_w`.
Поле, которое программа копирует в глобальный счётчик шага (`*<…p_…Step…> = _DAT_…`), получает имя `<POU>.Step`;
шаблон имени счётчика — STEP_RE ниже, поменяйте под проект (у SV530 это `uiStep_`).

ЧИТАЕТ symbols.csv (prg_symbols.py) и псевдокод ПЕРВОГО прохода (декомпиляция только с symbols.csv: там поля ещё
видны как DAT_адрес); ПИШЕТ locals.csv со строками VAR. Адрес, которому разные места дают разные имена, пропускается.
Запуск: python -X utf8 prg_locals.py symbols.csv pass1.c locals.csv
"""
import collections
import re
import sys

TYPE_SIZE = {"BOOL": 1, "BYTE": 1, "USINT": 1, "SINT": 1, "WORD": 2, "INT": 2, "UINT": 2, "DWORD": 4, "DINT": 4,
             "UDINT": 4, "REAL": 4, "TIME": 4, "DT": 4, "LREAL": 8}
STEP_RE = r"(?:uiStep|Step|Schritt)"  # часть имени глобального счётчика шага


def sanitize(name):
    """Так Ghidra (SymbolUtilities.replaceInvalidChars) превращает имя в метку: недопустимые символы -> '_'."""
    return re.sub(r"[^A-Za-z0-9_]", "_", name)


def split_functions(text):
    parts = re.split(r"^// ===== (\S+) @ [0-9a-f]+ .*$", text, flags=re.M)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts) - 1, 2)}


def main():
    if len(sys.argv) < 4:
        raise SystemExit(__doc__)
    sym, src, out = sys.argv[1:4]
    pous, labels = {}, {}
    for line in open(sym, encoding="utf-8").read().splitlines()[1:]:
        f = line.split(";")
        if f[0] == "POU":
            pous[f[4]] = int(f[6])
        elif f[0] == "VAR":
            labels[sanitize(f[4])] = f[5]  # метка -> тип
    funcs = split_functions(open(src, encoding="utf-8").read())
    names = collections.defaultdict(set)
    stations = {}  # адрес поля шага -> имя станции (правило 2)
    assign = re.compile(r"^\s*_?DAT_([0-9a-f]{8})\s*=\s*(&?)([A-Za-z_]\w*);\s*$")
    out_assign = re.compile(r"^\s*([A-Za-z_]\w*)\s*=\s*(?:\(\w+\))?_?DAT_([0-9a-f]{8});\s*$")
    call = re.compile(r"\(\*p([A-Za-z0-9_]+)\)")
    for body in funcs.values():
        pending, last_prog = [], None
        for line in body.splitlines():
            o = out_assign.match(line)
            if last_prog and o and o.group(1) in labels:  # выходы — строки подряд сразу за вызовом
                t = labels[o.group(1)]
                names[int(o.group(2), 16)].add((f"{last_prog}.out_{o.group(1)}", t, TYPE_SIZE.get(t, 0)))
                continue
            last_prog = None
            m = assign.match(line)
            if m and m.group(3) in labels:
                pending.append((int(m.group(1), 16), m.group(2) == "&", m.group(3)))
                continue
            c = call.search(line)
            # блок параметров закрывает только вызов программы (0 аргументов); CheckBounds посреди блока — нет
            if c and pous.get(c.group(1)) == 0:
                callee = c.group(1)
                for addr, is_ptr, s in pending:
                    t = labels[s]
                    names[addr].add((f"{callee}.p_{s}", "PTR", 4) if is_ptr
                                    else (f"{callee}.in_{s}", t, TYPE_SIZE.get(t, 0)))
                pending, last_prog = [], callee
    ptr_step = {a: next(iter(s))[0] for a, s in names.items()
                if len(s) == 1 and re.search(r"\.p_\w*" + STEP_RE, next(iter(s))[0])}
    step = re.compile(r"^\s*\*\s*_?DAT_([0-9a-f]{8})\s*=\s*_?DAT_([0-9a-f]{8});")
    for fname, body in funcs.items():
        for line in body.splitlines():
            m = step.match(line)
            if m and int(m.group(1), 16) in ptr_step:
                names[int(m.group(2), 16)].add((f"{fname}.Step", "UINT", 2))
    # Правило 2 (AKS 6xxx): программа-сборщик копирует шаги станций в глобальную структуру состояния,
    #   Status_uiStepSchweissen = _DAT_000364a5;
    # Поле справа — шаг станции «Schweissen»; станция — та POU, которая чаще всех сравнивает это поле с числами
    # (`_DAT_000364a5 == 1000`) — это её автомат шагов. Имя станции пишется в последнюю колонку: station=<имя>.
    collect = re.compile(r"^\s*(\w*(?:Step|Schritt)(\w*))\s*=\s*(?:\(\w+\))?_?DAT_([0-9a-f]{8});\s*$")
    station_of = {}
    for fname, body in funcs.items():
        for line in body.splitlines():
            m = collect.match(line)
            if m and m.group(1) in labels:
                station_of[int(m.group(3), 16)] = m.group(2).lstrip("_") or m.group(1)
    for addr, st in station_of.items():
        cmp = re.compile(r"_?DAT_{:08x}\s*==\s*(?:0x[0-9a-f]+|\d+)".format(addr))
        counts = collections.Counter({fn: len(cmp.findall(b)) for fn, b in funcs.items()})
        owner, n = counts.most_common(1)[0] if counts else (None, 0)
        if owner and n >= 2:  # хотя бы два сравнения с номерами шагов — это автомат шагов
            names[addr] = {(f"{owner}.Step", "UINT", 2)}
            stations[addr] = st
    rows = [f"VAR;0;{a:x};{next(iter(s))[2]};{next(iter(s))[0]};{next(iter(s))[1]};"
            + (f"station={stations[a]}" if a in stations else "")
            for a, s in sorted(names.items()) if len(s) == 1]
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write("kind;slot;addr;size;name;note;nargs\n" + "\n".join(rows) + "\n")
    print(f"полей: {len(rows)}, неоднозначных пропущено: {sum(len(s) > 1 for s in names.values())} -> {out}")


if __name__ == "__main__":
    main()
