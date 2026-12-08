"""Готовит .dsn из KiCad к Freerouting: классы цепей проекта (ширина дорожки, зазор) и без полигонов GND.

Запуск обычным Python (pcbnew не нужен):
    python -X utf8 patch_dsn.py <проект> <из_kicad.dsn> <для_freerouting.dsn>

ЧИТАЕТ <проект>/netlist.py: NET_CLASSES = {имя: {"width": мм, "clearance": мм, "nets": {цепи}}}, DEFAULT_CLASS
и необязательный GND_NET. ПИШЕТ только выходной .dsn.

Почему так:
- KiCad выгружает полигоны GND как (plane …). Они убираются: заливает их KiCad после импорта (kpcb.py import),
  а трассировка с полигонами в .dsn не проверялась.
- Цепь GND остаётся в трассировке своим классом: без неё площадки GND в тесных местах оказываются отрезаны дорожками,
  и полигон к ним уже не доходит. Исключить цепь из командной строки Freerouting 2.5 не умеет.
- Цепь, не попавшая ни в один класс, идёт в kicad_default с шириной DEFAULT_CLASS.
"""
import importlib.util
import re
import sys
from pathlib import Path

if len(sys.argv) != 4:
    raise SystemExit(__doc__)
proj, src, dst = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
spec = importlib.util.spec_from_file_location("netlist", proj / "netlist.py")
nl = importlib.util.module_from_spec(spec)
sys.path.insert(0, str(proj))
spec.loader.exec_module(nl)
gnd = getattr(nl, "GND_NET", "GND")

s = src.read_text(encoding="utf-8")
s = re.sub(r"\n\s*\(plane " + re.escape(gnd) + r" \(polygon[^\n]*\)\)", "", s)

# Все цепи KiCad кладёт в один класс kicad_default — берём из него полный список
m = re.search(r"\n    \(class kicad_default (.*?)\n      \(circuit", s, re.S)
if not m:
    raise SystemExit("в .dsn нет класса kicad_default — это точно выгрузка KiCad?")
nets = m.group(1).split()
classes = dict(nl.NET_CLASSES)
assigned = set().union(*(c["nets"] for c in classes.values())) if classes else set()
unknown = assigned - set(nets)
if unknown:
    print("в классах есть цепи, которых нет на плате:", sorted(unknown))


def block(name, members, w, c):
    """Текст класса Specctra: список цепей строками до ~90 символов, переходное по умолчанию, правило в мкм."""
    lines, cur = [], f"    (class {name}"
    for n in members:
        if len(cur) + len(n) > 90:
            lines.append(cur)
            cur = "      "
        cur += " " + n
    lines.append(cur)
    return "\n".join(lines) + (f'\n      (circuit\n        (use_via "Via[0-1]_600:300_um")\n      )\n'
                               f"      (rule\n        (width {w * 1000:.0f})\n        (clearance {c * 1000:.0f})\n      )\n    )")


blocks = [block("kicad_default", [n for n in nets if n not in assigned],
                nl.DEFAULT_CLASS["width"], nl.DEFAULT_CLASS["clearance"])]
for name, c in classes.items():
    members = [n for n in nets if n in c["nets"]]
    if members:
        blocks.append(block(name, members, c["width"], c["clearance"]))
start = m.start() + 1
end = s.index("\n    )\n  )\n  (wiring", start) + len("\n    )")
s = s[:start] + "\n".join(blocks) + s[end:]
dst.write_text(s, encoding="utf-8")
print("классы:", ", ".join(f"{k}({len([n for n in nets if n in v['nets']])})" for k, v in classes.items()))
