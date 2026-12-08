"""Сводка JSON-отчёта `kicad-cli pcb drc`: нарушения по типам и несоединённое по цепям.

Запуск: python -X utf8 drc_summary.py <drc.json> [--all]
ЧИТАЕТ только отчёт. Без --all печатает подробности лишь для нарушений, которые мешают заказу
(всё, кроме надписей шелкографии и библиотечных предупреждений).
"""
import collections
import json
import re
import sys

COSMETIC = {"silk_overlap", "silk_over_copper", "silk_edge_clearance", "lib_footprint_issues",
            "lib_footprint_mismatch", "text_height", "text_thickness"}

d = json.load(open(sys.argv[1], encoding="utf-8"))
show_all = "--all" in sys.argv
viol = d.get("violations", [])
print("нарушения:", dict(collections.Counter(v["type"] for v in viol)))
for v in viol:
    if show_all or v["type"] not in COSMETIC:
        items = [i["description"] for i in v["items"]]
        pos = v["items"][0].get("pos", {})
        print(f"  {v['type']}: {v['description'][:90]} | {items[:2]} @ ({pos.get('x')}, {pos.get('y')})")
unc = d.get("unconnected_items", [])
nets = collections.Counter()
for v in unc:
    for it in v["items"]:
        m = re.search(r"\[(.*?)\]", it["description"])
        nets[m.group(1) if m else "?"] += 1
print("несоединённых:", len(unc), "по цепям:", dict(nets.most_common()))
for v in unc[:40]:
    print("  ", [i["description"] for i in v["items"]], v["items"][0].get("pos"))
sys.exit(1 if unc or any(v["type"] not in COSMETIC and v.get("severity") == "error" for v in viol) else 0)
