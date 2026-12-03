"""Сверка назначений выводов проекта Quartus с портами верхнего модуля и с эталоном платы.

Проверяет:
  - у каждого бита каждого порта верхнего модуля есть set_location_assignment;
  - нет назначений на несуществующие порты (опечатка или удалённый порт);
  - один вывод не назначен двум сигналам;
  - у каждого порта задан IO_STANDARD (иначе Quartus возьмёт стандарт по умолчанию семейства);
  - с эталоном платы (.qsf «golden top» производителя): тот же вывод и тот же стандарт для сигнала
    с тем же именем; если имя другое, а вывод эталонный, — под каким именем он в эталоне;
  - совпадает ли DEVICE проекта и эталона.

Запуск:  python -I qsf_check.py <проект.qsf> [--golden эталон.qsf] [--top файл.v]
         --golden можно не указывать: эталон ищется по DEVICE в EXAMPLES (см. GOLDEN ниже).
Только ЧИТАЕТ .qsf и исходники; ничего не пишет.
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict
from pathlib import Path

EXAMPLES = Path(r"C:\projects\_projects_claude\FPGA\examples")
GOLDEN = {   # DEVICE -> эталонный .qsf платы (System CD Terasic)
    "10M50DAF484C7G": EXAMPLES / "DE10-Lite/Golden_Top/DE10_LITE_Golden_Top.qsf",
    "5CSEMA5F31C6": EXAMPLES / "DE1-SoC/FPGA/DE1_SOC_golden_top/DE1_SOC_golden_top.qsf",
    "EP4CE22F17C6": EXAMPLES / "DE0-Nano/DE0_Nano_GOLDEN_TOP/DE0_Nano.qsf",
}

LOC = re.compile(r"^\s*set_location_assignment\s+(PIN_\w+)\s+-to\s+\"?([^\"\s]+)\"?", re.M)
IOS = re.compile(r"^\s*set_instance_assignment\s+-name\s+IO_STANDARD\s+\"([^\"]+)\"\s+-to\s+\"?([^\"\s]+)\"?", re.M)
GLOB = re.compile(r"^\s*set_global_assignment\s+-name\s+(\w+)\s+\"?([^\"\n]+?)\"?\s*$", re.M)


def norm(sig: str) -> str:
    """KEY[0] / KEY [0] / KEY\\[0\\] -> KEY[0]."""
    return re.sub(r"\s+", "", sig.replace("\\", ""))


def parse_qsf(p: Path) -> dict:
    t = p.read_text(encoding="utf-8", errors="replace")
    g = defaultdict(list)
    for k, v in GLOB.findall(t):
        g[k].append(v.strip())
    loc = [(pin, norm(s)) for pin, s in LOC.findall(t)]
    ios = {norm(s): std for std, s in IOS.findall(t)}
    return {"glob": g, "loc": loc, "ios": ios, "path": p}


def expand(name: str, rng: str | None) -> list[str]:
    if not rng:
        return [name]
    a, b = map(int, rng.split(":"))
    lo, hi = min(a, b), max(a, b)
    return [f"{name}[{i}]" for i in range(lo, hi + 1)]


def preprocess(t: str) -> str:
    """Минимальный препроцессор: `define NAME, `ifdef/`ifndef/`else/`endif.

    Нужен, чтобы не считать порты внутри отключённых блоков (у Terasic порты HPS в DE1-SoC
    стоят под `ifdef ENABLE_HPS, а `define закомментирован). Комментарии уже удалены.
    """
    defined, out, stack = set(), [], []
    for line in t.splitlines():
        s = line.strip()
        m = re.match(r"`(define|ifdef|ifndef|else|endif)\b\s*(\w*)", s)
        active = all(stack)
        if m:
            kw, name = m.groups()
            if kw == "define" and active:
                defined.add(name)
            elif kw == "ifdef":
                stack.append(name in defined)
            elif kw == "ifndef":
                stack.append(name not in defined)
            elif kw == "else" and stack:
                stack[-1] = not stack[-1]
            elif kw == "endif" and stack:
                stack.pop()
            continue
        if active:
            out.append(line)
    return "\n".join(out)


def ranges(bits: list[str]) -> str:
    """['A[0]','A[1]','A[2]','B'] -> 'A[0..2], B' — короче выводить шины."""
    groups: dict[str, list[int]] = defaultdict(list)
    singles = []
    for b in bits:
        m = re.match(r"(\w+)\[(\d+)\]$", b)
        if m:
            groups[m.group(1)].append(int(m.group(2)))
        else:
            singles.append(b)
    parts = []
    for name, idx in groups.items():
        idx.sort()
        parts.append(f"{name}[{idx[0]}..{idx[-1]}]" if len(idx) > 1 else f"{name}[{idx[0]}]")
    return ", ".join(parts + singles)


def top_ports(src: Path, top: str) -> dict[str, str]:
    """Порты модуля top: бит -> направление.

    Понимает оба стиля: ANSI (Verilog-2001, направление и разрядность в заголовке) и
    Verilog-1995 (в заголовке только имена, `input [7:0] a, b;` — в теле модуля; так написаны
    старые проекты Terasic, например DE0-Nano).
    """
    t = src.read_text(encoding="utf-8", errors="replace")
    # атрибуты (* ... *) убрать до комментариев: «(*» иначе путается с «/*»; chip_pin в них —
    # назначение выводов прямо в коде, мимо .qsf, — об этом стоит сказать отдельно
    chip = re.findall(r"\(\*[^)]*chip_pin\s*=\s*\"([^\"]*)\"[^)]*\*\)", t)
    if chip:
        print(f"ВНИМАНИЕ: в {src.name} выводы назначены атрибутом chip_pin ({len(chip)} шт.) — "
              f"Quartus берёт их вместо .qsf; значения: {', '.join(chip[:6])}{' …' if len(chip) > 6 else ''}")
    t = re.sub(r"\(\*.*?\*\)", " ", t, flags=re.S)
    t = re.sub(r"//[^\n]*|/\*.*?\*/", "", t, flags=re.S)
    t = preprocess(t)
    m = re.search(rf"\bmodule\s+{re.escape(top)}\b\s*(?:#\s*\(.*?\)\s*)?\((.*?)\)\s*;(.*?)\bendmodule\b", t, re.S)
    if not m:
        return {}
    header, body = m.group(1), m.group(2)
    if not re.search(r"\b(input|output|inout)\b", header):
        # Verilog-1995: имена из заголовка, направление и разрядность — из объявлений в теле
        names = [n.strip() for n in header.split(",") if n.strip()]
        decl = {}
        for d, rng, lst in re.findall(r"\b(input|output|inout)\b\s*(?:wire|reg)?\s*(?:signed)?\s*"
                                      r"(\[\s*\d+\s*:\s*\d+\s*\])?\s*([\w\s,]+?)\s*;", body):
            for n in lst.split(","):
                decl[n.strip()] = (d, re.sub(r"[\[\]\s]", "", rng) if rng else None)
        ports = {}
        for n in names:
            d, rng = decl.get(n, ("?", None))
            for bit in expand(n, rng):
                ports[bit] = d
        return ports
    ports, cur_dir, cur_rng = {}, None, None
    for item in header.split(","):
        item = item.strip()
        mm = re.match(r"(input|output|inout)?\s*(?:wire|reg|logic)?\s*(?:signed)?\s*(\[\s*\d+\s*:\s*\d+\s*\])?\s*(\w+)\s*$", item)
        if not mm:
            continue
        d, rng, name = mm.groups()
        if d:
            cur_dir, cur_rng = d, (re.sub(r"[\[\]\s]", "", rng) if rng else None)
        elif rng:
            cur_rng = re.sub(r"[\[\]\s]", "", rng)
        for bit in expand(name, cur_rng):
            ports[bit] = cur_dir or "?"
    return ports


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("qsf")
    ap.add_argument("--golden")
    ap.add_argument("--top", help="файл с верхним модулем (по умолчанию ищется среди VERILOG_FILE)")
    a = ap.parse_args()

    pq = Path(a.qsf).resolve()
    q = parse_qsf(pq)
    dev = (q["glob"].get("DEVICE") or ["?"])[0]
    top = (q["glob"].get("TOP_LEVEL_ENTITY") or [pq.stem])[0]
    print(f"== {pq.name}: DEVICE {dev}, верхний модуль {top}, назначений выводов {len(q['loc'])}")
    problems = 0

    # порты верхнего модуля
    ports: dict[str, str] = {}
    cands = [Path(a.top)] if a.top else [pq.parent / f for k in ("VERILOG_FILE", "SYSTEMVERILOG_FILE")
                                         for f in q["glob"].get(k, [])]
    # Quartus находит файл верхнего модуля и без VERILOG_FILE — по имени сущности в папке проекта
    # (так у проектов Terasic), поэтому добавляем все .v/.sv папки проекта.
    if not a.top:
        cands += sorted(set(pq.parent.glob("*.v")) | set(pq.parent.glob("*.sv")) | set(pq.parent.glob("rtl/*.v")))
    for c in cands:
        if c.exists():
            ports = top_ports(c, top)
            if ports:
                print(f"-- порты {top} из {c.name}: {len(ports)} бит")
                break
    if not ports:
        print(f"-- модуль {top} не найден в исходниках .qsf — проверка портов пропущена")

    by_sig = defaultdict(list)
    by_pin = defaultdict(list)
    for pin, sig in q["loc"]:
        by_sig[sig].append(pin)
        by_pin[pin].append(sig)

    dup = {p: s for p, s in by_pin.items() if len(set(s)) > 1}
    for p, s in dup.items():
        print(f"ОШИБКА: вывод {p} назначен нескольким сигналам: {', '.join(sorted(set(s)))}"); problems += 1
    for s, pins in by_sig.items():
        if len(set(pins)) > 1:
            print(f"ОШИБКА: сигнал {s} назначен на несколько выводов: {', '.join(pins)} (действует последнее)"); problems += 1
    if ports:
        no_loc = [b for b in ports if b not in by_sig]
        # У Cyclone V SoC выводы HPS (HPS_*) выделенные: их назначает IP HPS скриптом
        # *_pin_assignments.tcl при сборке, в .qsf их нет — это не ошибка.
        if dev.upper().startswith("5CS"):
            hps = [b for b in no_loc if b.startswith("HPS_")]
            if hps:
                print(f"ИНФО-HPS: {len(hps)} бит портов HPS без строк в .qsf — их назначает IP HPS: {ranges(hps)}")
                no_loc = [b for b in no_loc if not b.startswith("HPS_")]
        no_std = [b for b in ports if b in by_sig and b not in q["ios"]
                  and b.split("[")[0] + "[*]" not in q["ios"] and b.split("[")[0] not in q["ios"]]
        if no_loc:
            print(f"ОШИБКА: {len(no_loc)} бит портов без назначения вывода — Quartus поставит их куда угодно: {ranges(no_loc)}")
            problems += len(no_loc)
        if no_std:
            print(f"ВНИМАНИЕ: {len(no_std)} бит портов без IO_STANDARD — будет стандарт по умолчанию семейства: {ranges(no_std)}")
            problems += len(no_std)
        extra = [s for s in by_sig if s not in ports]
        if extra:
            print(f"ВНИМАНИЕ: {len(extra)} назначений на сигналы, которых нет в портах {top}: {', '.join(extra[:12])}"
                  + (" …" if len(extra) > 12 else "")); problems += 1

    # эталон платы
    gp = Path(a.golden) if a.golden else GOLDEN.get(dev)
    if gp and gp.exists():
        g = parse_qsf(gp)
        gdev = (g["glob"].get("DEVICE") or ["?"])[0]
        print(f"-- эталон: {gp.name} (DEVICE {gdev})")
        if gdev != dev:
            print(f"ОШИБКА: микросхема проекта {dev} не совпадает с эталоном {gdev}"); problems += 1
        g_sig = {s: p for p, s in g["loc"]}
        g_pin = {p: s for p, s in g["loc"]}
        checked = 0
        for pin, sig in q["loc"]:
            if sig in g_sig:
                checked += 1
                if g_sig[sig] != pin:
                    print(f"ОШИБКА: {sig} на {pin}, а на плате {sig} — {g_sig[sig]}"
                          + (f" ({pin} на плате — {g_pin[pin]})" if pin in g_pin else "")); problems += 1
                gs, ps = g["ios"].get(sig), q["ios"].get(sig)
                if gs and ps and gs != ps:
                    print(f"ВНИМАНИЕ: {sig}: стандарт «{ps}», в эталоне «{gs}»"); problems += 1
            elif pin in g_pin:
                print(f"ИНФО: {sig} на {pin} — на плате этот вывод называется {g_pin[pin]}")
            else:
                print(f"ВНИМАНИЕ: {sig} на {pin} — такого вывода нет в эталоне платы"); problems += 1
        print(f"-- сверено с эталоном: {checked} сигналов")
    elif not a.golden:
        print(f"-- эталона для {dev} нет — укажите --golden <qsf платы>")
    print(f"== итого замечаний: {problems}")


if __name__ == "__main__":
    main()
