# -*- coding: utf-8 -*-
"""Первый взгляд на загрузочный проект CoDeSys 2.3 (DEFAULT.PRG): платформа, задачи, проект, символы, экран.

Запуск (только ЧИТАЕТ файлы):
    python -X utf8 prg_tasks.py <DEFAULT.PRG> [<BOOT.SDB>]

Печатает:
  1. платформу кода по началу блока кода: x86 (SP RTE, Windows) или ARM (PLCWinCE, Windows CE);
  2. задачи из хвоста: имя, приоритет (0 — высший), интервал (мс), номер POU (слот в таблице = номер + k, k — сдвиг внешних функций);
  3. строку проекта (*.pro и комментарий);
  4. есть ли символы: *.SDB меньше 1 КБ — символов нет (OPC и шлюз не отдадут переменные по имени);
  5. признаки встроенной визуализации (Draw*/VISU_TASK) и программной плавающей точки (real_add…).

Раскладка записи задачи (проверена на x86 SP RTE и ARM PLCWinCE, FORMAT.md «Задачи»):
  03 01 4C 00 05 01 48 00 | u32 вид | u32 приоритет | u32 интервал, мкс | u32 ? | … | u16 номер POU, 00 00 | имя ASCIIZ (32 байта).
"""
import os
import re
import struct
import sys

TASK_SIG = bytes.fromhex("0301 4c00 0501 4800")


def platform(prg: bytes) -> str:
    """По первым байтам кода после заголовка: x86 — пролог 55 8B EC (push ebp; mov ebp, esp),
    ARM — 0D C0 A0 E1 (mov ip, sp). Иначе — «не определена»."""
    head = prg[0x40:0x60]
    if b"\x55\x8b\xec" in head:
        return "x86 (CoDeSys SP RTE, Windows)"
    if b"\x0d\xc0\xa0\xe1" in head:
        return "ARM (CoDeSys SP PLCWinCE, Windows CE)"
    return "не определена (сравнить +0x40 с FORMAT.md)"


def tasks(prg: bytes) -> list:
    """Записи задач из хвоста DEFAULT.PRG (см. раскладку в шапке). Пустой список — раскладка другая."""
    out = []
    for m in re.finditer(re.escape(TASK_SIG), prg):
        p = m.end()
        kind, prio, interval_us, extra = struct.unpack_from("<IIII", prg, p)
        nm = re.compile(rb"[A-Za-z_][A-Za-z0-9_]{2,31}\x00").search(prg, p + 16, p + 0x4C + 8)
        if not nm:
            continue
        pou = struct.unpack_from("<H", prg, nm.start() - 4)[0]
        out.append((nm.group()[:-1].decode(), kind, prio, interval_us / 1000, extra, pou))
    return out


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    prg = open(sys.argv[1], "rb").read()
    print("Платформа:", platform(prg))
    # Слот программы задачи = номер + k, где k — тот же сдвиг, что у внешних функций (SV530: 1, AKS 6xxx: 13).
    # Для x86 k подбирается по таблице POU (prg_symbols.externals_offset); для ARM таблица не разобрана — k неизвестен.
    k = None
    if platform(prg).startswith("x86"):
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import prg_symbols as ps
            pous, _ = ps.parse_pou_table(prg)
            ext = ps.parse_externals(prg)  # слоты при k = 1; ниже — подбор настоящего k
            raw = {s - 1: n for s, n in ext.items()}
            k = ps.externals_offset(prg, raw, pous)[0]
        except SystemExit:
            k = None
    print("Задачи (приоритет 0 — высший; слот POU = номер + {}):".format(k if k is not None else "k, k не определён"))
    ts = tasks(prg)
    for name, kind, prio, ms, extra, pou in ts:
        slot = f", слот {pou + k}" if k is not None else ""
        print(f"  {name:<18} приоритет {prio:>2}  интервал {ms:>7.1f} мс  POU {pou} (0x{pou:X}){slot}  вид 0x{kind:X}  поле+12 {extra}")
    if not ts:
        print("  не найдены — искать имя задачи (PLC_PRG, VISU_TASK) в strings и сверить раскладку")
    m = re.search(rb"([A-Za-z0-9_\-]+\.pro)\x00+([ -~\r\n]{0,200})", prg)
    if m:
        print("Проект:", m.group(1).decode(), "|", m.group(2).decode("latin-1").replace("\r\n", " / ").strip())
    sdb = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(sys.argv[1]), "BOOT.SDB")
    if os.path.isfile(sdb):
        n = os.path.getsize(sdb)
        print(f"Символы: {os.path.basename(sdb)} {n} байт —", "НЕТ (переменные по имени не читаются)" if n < 1024 else "есть")
    visu = [w for w in (b"DrawBitmap", b"DrawText", b"VISU_TASK") if w in prg]
    soft = sorted(set(re.findall(rb"(?<![A-Za-z_])(real_(?:add|mul|div)|float_sin|float_sqrt)\x00", prg)))
    print("Встроенная визуализация:", "да (" + ", ".join(v.decode() for v in visu) + ")" if visu else "нет признаков")
    print("Программная плавающая точка:", ", ".join(s.decode() for s in soft) if soft else "нет вызовов real_*")
    return 0


if __name__ == "__main__":
    sys.exit(main())
