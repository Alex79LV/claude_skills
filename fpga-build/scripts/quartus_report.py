"""Сводка результатов сборки Quartus по отчётам в output_files (без повторной сборки).

Что печатает:
  - статус потока и время сборки (из <rev>.flow.rpt);
  - ошибки и критические предупреждения целиком; обычные предупреждения — сгруппированные
    по коду с числом и первым примером (из .map/.syn/.fit/.sta/.asm .rpt);
  - ресурсы из <rev>.fit.summary;
  - худший запас по каждому типу проверки тайминга из <rev>.sta.summary (минимум по углам);
  - таблицу «Unconstrained Paths Summary» из <rev>.sta.rpt;
  - устарел ли .sof относительно исходников (.v/.sv/.vhd/.qsf/.sdc/.qsys/.qip/.hex/.mif).

Запуск:  python -I quartus_report.py <папка проекта> [ревизия]
         ревизия по умолчанию — из единственного .qpf или "top".
Только ЧИТАЕТ файлы проекта; ничего не пишет и Quartus не запускает.
"""
from __future__ import annotations

import collections
import re
import sys
from pathlib import Path

MSG = re.compile(r"^(Critical Warning|Warning|Error) \((\d+)\): (.*)")
SRC_EXT = {".v", ".sv", ".vh", ".svh", ".vhd", ".vhdl", ".qsf", ".sdc", ".qsys", ".qip", ".hex", ".mif"}
IGNORE = {"18236", "292013"}   # число процессоров; LogicLock без подписки — служебное


def read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    proj = Path(sys.argv[1]).resolve()
    if len(sys.argv) > 2:
        rev = sys.argv[2]
    else:
        qpfs = list(proj.glob("*.qpf"))
        rev = qpfs[0].stem if len(qpfs) == 1 else "top"
    # Папка отчётов: PROJECT_OUTPUT_DIRECTORY из .qsf (у шаблонов — output_files); если не задана —
    # Quartus пишет отчёты прямо в папку проекта.
    qsf = proj / f"{rev}.qsf"
    m = re.search(r"PROJECT_OUTPUT_DIRECTORY\s+\"?([^\"\n]+?)\"?\s*$", read(qsf), re.M)
    out = proj / (m.group(1) if m else "output_files")
    if not out.is_dir() and (proj / f"{rev}.flow.rpt").exists():
        out = proj
    if not out.is_dir() or not (out / f"{rev}.flow.rpt").exists():
        print(f"нет отчётов {rev}.flow.rpt в {out} — проект ещё не собирали")   # print: sys.exit(str) печатает кириллицу кодами
        sys.exit(2)

    # 1. статус потока
    flow = read(out / f"{rev}.flow.rpt")
    m = re.search(r"; Flow Status\s*;\s*(.+?)\s*;", flow)
    print(f"== {proj.name} / {rev}: {m.group(1) if m else 'нет flow.rpt'}")

    # 2. сообщения
    crit, errs = [], []
    warns: dict[str, list[str]] = collections.defaultdict(list)
    # Отчёт этапа, который в последнем запуске не дошёл до выполнения (например, fit после
    # ошибки синтеза), остаётся от прошлой сборки. Первый этап потока — map (или syn);
    # всё, что старше его отчёта, — устаревшее и в сводку не берётся.
    firsts = [out / f"{rev}.{s}.rpt" for s in ("map", "syn")]
    start = max((p.stat().st_mtime for p in firsts if p.exists()), default=0.0)
    stale = []
    for stage in ("map", "syn", "fit", "sta", "asm"):
        rp = out / f"{rev}.{stage}.rpt"
        if rp.exists() and rp.stat().st_mtime < start - 1:
            stale.append(stage)
            continue
        for line in read(rp).splitlines():
            mm = MSG.match(line)
            if not mm:
                continue
            kind, code, text = mm.groups()
            text = re.sub(r"\s+File: .*", "", text).strip()
            if kind == "Error":
                errs.append(f"{stage}: Error ({code}): {text}")
            elif kind == "Critical Warning":
                crit.append(f"{stage}: Critical Warning ({code}): {text}")
            elif code not in IGNORE:
                warns[code].append(f"{stage}: {text}")
    if stale:
        print("-- Отчёты прошлой сборки пропущены (этап не выполнялся в последнем запуске): " + ", ".join(stale))
    for title, items in (("Ошибки", errs), ("Критические предупреждения", crit)):
        print(f"-- {title}: {len(items)}")
        for s in dict.fromkeys(items):
            print("   " + s[:220])
    print(f"-- Предупреждения: {sum(len(v) for v in warns.values())} в {len(warns)} кодах")
    for code, items in sorted(warns.items(), key=lambda kv: -len(kv[1])):
        print(f"   {code} ×{len(items)}: {items[0][:180]}")

    # 3. ресурсы
    fit = "" if "fit" in stale else read(out / f"{rev}.fit.summary")   # устаревшую сводку не показываем
    if fit:
        print("-- Ресурсы:")
        for line in fit.splitlines():
            if re.match(r"\s*(Device|Total logic elements|Logic utilization|Total registers|Total pins|"
                        r"Total memory bits|Total block memory bits|Embedded Multiplier|Total DSP|Total PLLs)", line):
                print("   " + line.strip())

    # 4. тайминг: худший запас по типу проверки и такту
    sta = "" if "sta" in stale else read(out / f"{rev}.sta.summary")
    worst: dict[str, float] = {}
    for typ, slack in re.findall(r"Type\s*:\s*(.+?)\nSlack\s*:\s*(-?[\d.]+)", sta):
        key = re.sub(r"^.*?Model ", "", typ.strip())          # убрать угол (Slow 1200mV 85C ...)
        worst[key] = min(worst.get(key, float("inf")), float(slack))
    if worst:
        print("-- Тайминг, худший запас по всем углам, нс:")
        for k, v in sorted(worst.items(), key=lambda kv: kv[1]):
            flag = "  <-- ОТРИЦАТЕЛЬНЫЙ" if v < 0 else ""
            print(f"   {v:8.3f}  {k}{flag}")
    rpt = "" if "sta" in stale else read(out / f"{rev}.sta.rpt")
    # таблица идёт до первой пустой строки; между заголовком и строками есть линии «+---+»
    m = re.search(r"; Unconstrained Paths Summary.*?\n(.*?)\n\s*\n", rpt, re.S)
    if m:
        rows = [r for r in m.group(1).splitlines() if re.search(r";\s*\d+\s*;\s*\d+\s*;", r)]
        bad = [re.sub(r"\s*;\s*", " | ", r).strip(" |") for r in rows if re.search(r";\s*[1-9]", r)]
        print("-- Без ограничений тайминга: " + ("нет" if not bad else ""))
        for r in bad:
            print("   " + r)

    # 5. свежесть .sof
    sof = out / f"{rev}.sof"
    if sof.exists():
        newer = [p for p in proj.rglob("*") if p.suffix.lower() in SRC_EXT
                 and "db" not in p.parts and "incremental_db" not in p.parts
                 and p.stat().st_mtime > sof.stat().st_mtime]
        print(f"-- {sof.name}: " + ("свежий" if not newer else
              "УСТАРЕЛ, изменены после сборки: " + ", ".join(str(p.relative_to(proj)) for p in newer[:8])))
    else:
        print(f"-- {rev}.sof нет")


if __name__ == "__main__":
    main()
