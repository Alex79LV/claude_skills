"""Обзор файла Logisim-evolution (.circ): схемы, их входы и выходы, состав, привязки к платам.

Нужен перед проверкой схемы: имена и разрядность выводов (Pin) — это заголовок файла тестовых
векторов и столбцы таблицы истинности. Печатает по каждой схеме:
  - входы и выходы (метка, разрядность, направление);
  - число компонентов по типам и подсхемы, которые она использует;
  - число проводов и концы проводов, к которым больше ничего не подходит (вероятный обрыв);
  - есть ли в файле привязка к плате ПЛИС (boardmap) и для какой платы.

Запуск:  python -I circ_info.py <файл.circ>
Только ЧИТАЕТ файл.
"""
from __future__ import annotations

import collections
import re
import sys
import xml.etree.ElementTree as ET


def pt(s: str) -> tuple[int, int]:
    x, y = re.findall(r"-?\d+", s)
    return int(x), int(y)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    root = ET.parse(sys.argv[1]).getroot()
    main_c = (root.find("main").get("name") if root.find("main") is not None else "?")
    libs = {l.get("name"): l.get("desc") for l in root.findall("lib")}
    circuits = {c.get("name") for c in root.findall("circuit")}
    print(f"Logisim {root.get('source')}, главная схема: {main_c}, схем: {len(circuits)}")
    for bm in root.iter("boardmap"):
        print(f"  привязка к плате: {bm.get('boardname')} ({len(list(bm))} записей)")

    for c in root.findall("circuit"):
        name = c.get("name")
        pins, kinds, subs = [], collections.Counter(), set()
        ends = collections.Counter()
        for comp in c.findall("comp"):
            a = {x.get("name"): x.get("val") for x in comp.findall("a")}
            typ = comp.get("name")
            lib = libs.get(comp.get("lib"), "")
            if comp.get("lib") is None and typ in circuits:
                subs.add(typ)
            kinds[typ] += 1
            if typ == "Pin":
                out = a.get("output") == "true"
                pins.append((("выход" if out else "вход"), a.get("label", "(без метки)"),
                             int(a.get("width", "1")), comp.get("loc")))
            ends[pt(comp.get("loc"))] += 1          # точка привязки компонента
        wires = c.findall("wire")
        for w in wires:
            ends[pt(w.get("from"))] += 1
            ends[pt(w.get("to"))] += 1
        print(f"\n== {name}")
        for d, lab, wdt, loc in sorted(pins):
            print(f"   {d:5s} {lab:14s} {wdt:2d} бит  {loc}")
        print("   компоненты: " + ", ".join(f"{k}×{v}" for k, v in kinds.most_common()))
        if subs:
            print("   подсхемы: " + ", ".join(sorted(subs)))
        # Конец провода, которого касается только он сам, — либо вход/выход компонента не в точке
        # привязки (норма для вентилей), либо обрыв. Отдельно считать нельзя без геометрии
        # каждого компонента, поэтому это подсказка «куда посмотреть», а не ошибка.
        lonely = [p for p, n in ends.items() if n == 1]
        print(f"   проводов: {len(wires)}, одиночных концов (проверить глазами или таблицей): {len(lonely)}")


if __name__ == "__main__":
    main()
