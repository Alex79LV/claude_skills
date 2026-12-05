r"""Чтение проекта ПЛК ferrocontrol FPS (станки URBAN и др.: папка с FPSPRGxx.P01). Только чтение, без зависимостей.

    python -X utf8 fps_read.py <папка> modules            таблица модулей (Markdown) — группы, описание, вызовы
    python -X utf8 fps_read.py <папка> prog 12            листинг программы 12h: метка, команда, операнды, комментарий
    python -X utf8 fps_read.py <папка> uses job.art       где используется метка (программа:строка, команда)
    python -X utf8 fps_read.py <папка> jobs               коды заданий из заголовков исполнителей («Jobart: 1 = …»)

Форматы (проверено на проектах SV815, SV530, AKS 8000):
  * FPSPRGxx.P01 — записи по 78 байт, строки Pascal в CP850: метка +0 (str[8]), команда +9 (str[11]),
    операнд 1 +21 (str[8]), операнд 2 +30 (str[8]), комментарий +39 (str[38]); xx — номер программы в hex;
  * списки меток (*.P01 кроме FPSPRG/PROJEKT) — текст CP850, тройки строк «номер / метка / комментарий»;
    номер десятичный внутри банка, банки 1 и 2 — файлы с суффиксом 1 и 2 (MERKER1.P01 → номер + 256);
  * программа без исполняемых строк, но с комментарием — разделитель группы (напр. 40h «Achs Module»).
"""
from __future__ import annotations

import collections
import re
import sys
from pathlib import Path

REC = 78
LISTS = {"EINGANG": "E", "AUSGANG": "A", "MERKER": "M", "DIAGMERK": "D", "DIAGMER": "D", "COUNTER": "C",
         "TIMER": "T", "ZEITEN": "Z", "SOLLWRTE": "S", "ACHSEN": "H", "TASTEN": "K", "TEXTE": "X"}
SKIP = re.compile(r"^(jobart:?|rückmeldung.*|module starten.*|neu\b.*|überarbeitet.*|überabreitet.*|"
                  r"programm komplett neu.*|wert:.*|---\s*wat tun.*|---\s*was gibt es zu tun.*|"
                  r"\(darc.*\)|.*\(\d+\.\d\)\s*$)", re.I)


def pstr(b: bytes, o: int, n: int) -> str:
    """Строка Pascal по смещению o, не длиннее n; байты за длиной (мусор старой памяти) не читаются."""
    return b[o + 1:o + 1 + min(b[o], n)].decode("cp850", "replace")


def load_prog(path: Path) -> list:
    """Строки программы: [(номер строки, метка, команда, оп1, оп2, комментарий)]; пустые строки пропускаются."""
    d, out = path.read_bytes(), []
    for i in range(len(d) // REC):
        r = d[i * REC:(i + 1) * REC]
        row = (i, pstr(r, 0, 8).strip(), pstr(r, 9, 11).strip(), pstr(r, 21, 8).strip(), pstr(r, 30, 8).strip(),
               pstr(r, 39, 38).rstrip())
        if any(row[1:]):
            out.append(row)
    return out


def load_project(folder: Path) -> dict:
    """{номер программы: строки} для всех FPSPRGxx.P01 папки (это и есть набор программ на плате)."""
    progs = {}
    for f in folder.glob("*.P01"):
        m = re.fullmatch(r"FPSPRG([0-9A-Fa-f]{2})", f.stem, re.I)
        if m:
            progs[int(m.group(1), 16)] = load_prog(f)
    return dict(sorted(progs.items()))


def load_labels(folder: Path) -> dict:
    """{метка в нижнем регистре: [(тип, номер, комментарий)]} из списков меток."""
    out = collections.defaultdict(list)
    for f in folder.glob("*.P01"):
        m = re.fullmatch(r"([A-Z]+?)([12]?)", f.stem.upper())
        if not m or m.group(1) not in LISTS:
            continue
        t, bank = LISTS[m.group(1)], int(m.group(2) or 0)
        lines = f.read_bytes().decode("cp850", "replace").splitlines()
        for k in range(0, len(lines) - 2, 3):
            num, lab, com = lines[k].strip(), lines[k + 1].strip(), lines[k + 2].strip()
            if num.isdigit() and lab:
                out[lab.lower()].append((t, int(num) + 256 * bank, com))
    return out


def is_exec(row) -> bool:
    return bool(row[2]) and row[2].lower() != "rem"


def calls_of(rows) -> dict:
    """{вид: {номера}} — вид: старт (strt prg), вызов (call upr), стоп (stop prg), проверка (if/and/or/wait prg)."""
    out = collections.defaultdict(set)
    for _, _, cmd, op1, _, _ in rows:
        c = cmd.lower().replace(" ", "")
        if c == "rem" or not ("prg" in c or "upr" in c):
            continue
        try:
            n = int(op1.rstrip("hH"), 16)
        except ValueError:
            continue
        kind = "вызов" if "upr" in c else "старт" if "strt" in c else "стоп" if "stop" in c else "проверка"
        out[kind].add(n)
    return out


def describe(rows, k: int = 3) -> str:
    out = []
    for row in rows:
        c = row[5].strip().strip("-=*# |").strip()
        if not c or SKIP.match(c):
            continue
        c = re.sub(r"\s{2,}", " ", c)
        if c not in out:
            out.append(c)
        if len(out) >= k:
            break
    return "; ".join(out).replace("|", "/")


def cmd_modules(folder: Path):
    progs = load_project(folder)
    calls = {n: calls_of(r) for n, r in progs.items()}
    callers = collections.defaultdict(set)
    for n, k in calls.items():
        for m in k.get("старт", set()) | k.get("вызов", set()):
            callers[m].add(n)
    fmt = lambda s: " ".join(f"{x:02X}" for x in sorted(s))  # noqa: E731
    print(f"# Модули ПЛК: {folder}\n\nПрограмм: {len(progs)}. Описание — первые комментарии программы.\n")
    print("| Прог. | Строк | Описание | Запускает / вызывает | Стоп / проверка | Кто запускает |\n|---|---|---|---|---|---|")
    for n, rows in progs.items():
        ins = sum(1 for r in rows if is_exec(r))
        if ins == 0 and describe(rows, 1):           # разделитель группы
            print(f"| **{n:02X}** | — | **{describe(rows, 1)}** | | | |")
            continue
        k = calls[n]
        go = "; ".join(f"{t}: {fmt(k[t])}" for t in ("старт", "вызов") if k.get(t))
        chk = "; ".join(f"{t}: {fmt(k[t])}" for t in ("стоп", "проверка") if k.get(t))
        print(f"| {n:02X} | {ins} | {describe(rows)} | {go} | {chk} | {fmt(callers.get(n, ()))} |")


def cmd_prog(folder: Path, num: str):
    rows = load_project(folder).get(int(num, 16))
    if rows is None:
        sys.exit(f"нет программы {num}h")
    for i, lab, cmd, op1, op2, com in rows:
        print(f"{i:4d} {lab:8s} {cmd:11s} {op1:8s} {op2:8s} | {com}")


def cmd_uses(folder: Path, label: str):
    lab = label.lower()
    for t, n, com in load_labels(folder).get(lab, []):
        print(f"{t}{n:X}h  {label}  — {com}")
    for p, rows in load_project(folder).items():
        for i, _, cmd, op1, op2, com in rows:
            if is_exec((i, "", cmd)) and lab in (op1.lower(), op2.lower()):
                print(f"  {p:02X}:{i:<4d} {cmd:11s} {op1:8s} {op2:8s} | {com}")


def cmd_jobs(folder: Path):
    """Коды заданий: строки комментариев «N = текст» после «Jobart» в начале программы-исполнителя."""
    for n, rows in load_project(folder).items():
        coms = [r[5].strip() for r in rows[:120]]
        if not any(c.lower().startswith(("jobart", "werte für counter")) for c in coms):
            continue
        codes = [c for c in coms if re.match(r"^[0-9a-fA-F]{1,3}h?\s*=", c)]
        print(f"== {n:02X}  {describe(rows, 1)}")
        for c in codes:
            print("   ", c)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    F, what = Path(sys.argv[1]), sys.argv[2]
    {"modules": lambda: cmd_modules(F), "prog": lambda: cmd_prog(F, sys.argv[3]),
     "uses": lambda: cmd_uses(F, sys.argv[3]), "jobs": lambda: cmd_jobs(F)}[what]()
