"""Запуск тестбенча Verilog в ModelSim ASE 13.1 без окна и разбор результата.

Компилирует файлы в отдельную рабочую библиотеку во временной папке (рабочее дерево проекта не
засоряется каталогом work), запускает `vsim -c <top> -do "run -all; quit -f"` и разбирает вывод:
  - ошибки компиляции (** Error) — сразу провал;
  - строки «FAIL» из тестбенча, предупреждения и фатальные ошибки симулятора;
  - итоговая строка тестбенча «TB RESULT: PASS …» / «TB RESULT: FAIL …» (соглашение шаблона навыка;
    для старых тестбенчей принимается и «errors: N» в последней строке);
  - дошла ли симуляция до $finish (иначе — зависла и остановлена ограничением времени).
Код возврата: 0 — прошло, 1 — провал, 2 — ошибка запуска или компиляции.

Запуск:  python -I run_sim.py --top tb_name файл1.v файл2.v … [--lib altera_mf_ver] [--define NAME=VAL]
         [--timeout 600] [--keep]   (--keep — не удалять временную папку, путь будет напечатан)
Файлы с относительными путями ищутся от текущей папки; $readmemh внутри тестбенча ищет файлы
от папки запуска vsim — она равна текущей папке (cwd), а не временной.
ЧИТАЕТ исходники, ПИШЕТ только во временную папку (и то, что пишет сам тестбенч, например VCD).
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

MS = Path(r"C:\altera\13.1\modelsim_ase\win32aloem")


def decode(b: bytes) -> str:
    """ModelSim печатает строки $display байтами исходника (у нас UTF-8), а свои сообщения — в ASCII."""
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return b.decode("cp1251", "replace")


def run(cmd: list[str], cwd: Path, timeout: int) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return p.returncode, decode(p.stdout + p.stderr)
    except subprocess.TimeoutExpired as e:
        out = decode((e.stdout or b"") + (e.stderr or b""))
        return -9, out + f"\n[run_sim] остановлено по времени ({timeout} с)"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--top", required=True)
    ap.add_argument("--lib", action="append", default=[], help="библиотека vsim -L, например altera_mf_ver")
    ap.add_argument("--define", action="append", default=[], help="+define+ для vlog, NAME или NAME=VAL")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()

    cwd = Path.cwd()
    files = [str(Path(f).resolve()) for f in a.files]
    missing = [f for f in files if not Path(f).exists()]
    if missing:
        print("нет файлов: " + ", ".join(missing)); sys.exit(2)

    tmp = Path(tempfile.mkdtemp(prefix="tbsim_"))
    work = tmp / "work"
    try:
        run([str(MS / "vlib.exe"), str(work)], cwd, 60)
        vlog = [str(MS / "vlog.exe"), "-work", str(work), "-quiet"] + [f"+define+{d}" for d in a.define] + files
        rc, out = run(vlog, cwd, a.timeout)
        errs = [l for l in out.splitlines() if l.startswith("** Error")]
        if rc != 0 or errs:
            print("== КОМПИЛЯЦИЯ: ошибки")
            print("\n".join(errs or out.splitlines()[-15:]))
            sys.exit(2)
        warn_c = [l for l in out.splitlines() if l.startswith("** Warning")]

        # -l и -wlf — журнал и файл сигналов во временную папку, иначе vsim пишет transcript
        # и vsim.wlf в текущую папку проекта
        vsim = [str(MS / "vsim.exe"), "-c", "-lib", str(work), "-l", str(tmp / "transcript"),
                "-wlf", str(tmp / "vsim.wlf")] + sum((["-L", l] for l in a.lib), []) + \
               [a.top, "-do", "run -all; quit -f"]
        rc, out = run(vsim, cwd, a.timeout)
        lines = [l[2:] if l.startswith("# ") else l for l in out.splitlines()]
        fails = [l for l in lines if re.search(r"\bFAIL\b", l) and "TB RESULT:" not in l]
        sim_err = [l for l in lines if l.startswith(("** Error", "** Fatal"))]
        sim_warn = [l for l in lines if l.startswith("** Warning")]
        finished = any("$finish" in l or "Note: $stop" in l for l in lines)
        result = next((l for l in reversed(lines) if "TB RESULT:" in l), None)
        legacy = next((l for l in reversed(lines) if re.search(r"errors?\s*[:=]\s*\d+", l, re.I)), None)

        if result:
            ok = "TB RESULT: PASS" in result
        elif legacy:
            ok = int(re.search(r"errors?\s*[:=]\s*(\d+)", legacy, re.I).group(1)) == 0
            result = legacy.strip()
        else:
            ok = False
            result = "итоговой строки нет (ожидалась «TB RESULT: …»)"
        ok = ok and finished and not sim_err and not fails and rc != -9

        print(f"== {a.top}: {'ПРОШЛО' if ok else 'ПРОВАЛ'}")
        print(f"   итог тестбенча: {result}")
        print(f"   $finish: {'да' if finished else 'НЕТ — симуляция не завершилась сама'}")
        for title, items in (("FAIL", fails), ("ошибки симулятора", sim_err),
                             ("предупреждения компиляции", warn_c), ("предупреждения симуляции", sim_warn)):
            if items:
                print(f"   {title}: {len(items)}")
                for l in items[:15]:
                    print("     " + l.strip()[:200])
        if a.keep:
            print(f"   временная папка: {tmp}")
        sys.exit(0 if ok else 1)
    finally:
        if not a.keep:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
