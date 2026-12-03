"""Печать таблиц модуля задачи B&R (.br): переменные, структуры, ячейки. Для шага «якоря» —
сверить, что имена читаются и ячейки ведут на правдоподобные переменные. Только ЧИТАЕТ файл.

Запуск: python -X utf8 br_tables.py <модуль.br> [vars|types|slots|all]   (по умолчанию all)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brlib import Module  # noqa: E402

m = Module(sys.argv[1])
what = sys.argv[2] if len(sys.argv) > 2 else "all"
print(f"# секции: {' '.join(hex(x) for x in m.sec)}  код 0x{m.code0:x}..0x{m.code1:x}")
if what in ("vars", "all"):
    print(f"\n# переменные ({len(m.vars)} записей; kind: 6x — локальная, 7x — глобальная)")
    for i, v in enumerate(m.vars):
        if v["name"].startswith("?"):
            continue
        t = f" type=0x{v['type_id']:x} size=0x{v['size']:x}" if v["type_id"] is not None else ""
        print(f"{i:4} {v['name']:<28} {v['kind']} {v['val']:04x}{t}")
if what in ("types", "all"):
    print(f"\n# структуры ({len(m.structs)})")
    for i, s in m.structs.items():
        print(f"0x{0x4000 + i:x} {s['name']} size=0x{s['size']:x}")
        for mm in s["members"]:
            nt = m.member_type.get((i, mm["name"]))
            ref = f" -> {m.structs[nt[0]]['name']}{'?' if nt[1] else ''}" if nt and nt[0] is not None else ""
            print(f"      +0x{mm['off']:03x} {mm['name']:<24} code={mm['code']:04x} size=0x{mm['size']:x}{ref}")
if what in ("slots", "all"):
    print(f"\n# ячейки ESI+4k ({len(m.slots)})")
    for k, (kind, v) in enumerate(m.slots):
        name = v if kind == "FN" else (m.vars[v]["name"] if v < len(m.vars) else f"var#{v}")
        print(f"{k:4} +0x{4 * k:03x} {'FN ' if kind == 'FN' else ''}{name}")
