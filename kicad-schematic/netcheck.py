"""Сверка нетлиста, выгруженного KiCad, с заданием на схему (словарь NETS).

Запуск:
    python netcheck.py <задание.py> <нетлист.xml>
где нетлист.xml — `kicad-cli sch export netlist --format kicadxml -o нетлист.xml схема.kicad_sch`,
а задание.py определяет NETS = {"ИМЯ_ЦЕПИ": ["R1.1", "U1.3", ...], ...}.

Что проверяет:
  1. разбиение выводов на цепи совпадает с заданием — ни одна связь не потеряна и не добавлена
     (именно так ловятся замыкания: две цепи задания слиты в одну цепь KiCad);
  2. имя цепи KiCad совпадает с именем в задании — у каждой цепи есть метка или символ питания с этим
     именем. Исключение — свободные выводы: цепь задания с именем на «NC_» и одним выводом
     (на листе у такого вывода знак «не подключено»), и внутренние узлы — цепь задания с именем на «_»
     (узел внутри одного канала, например анод светодиода оптрона: связи сверяются, метка не требуется);
  3. в KiCad нет выводов, которых нет в задании (кроме символов питания #PWR / #FLG).

Код выхода 0 — совпадает; 1 — расхождения (перечислены). Печатает только по-русски, без цветов.
"""
import importlib.util
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def load_spec(path: Path) -> dict:
    """Импортирует файл задания и возвращает NETS: {имя: множество "REF.вывод"}."""
    spec = importlib.util.spec_from_file_location("spec", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return {name: set(pins) for name, pins in mod.NETS.items()}


def load_kicad(path: Path) -> dict:
    """Читает нетлист KiCad (kicadxml): {имя цепи: множество "REF.вывод"} без символов питания."""
    nets = {}
    for net in ET.parse(path).getroot().iter("net"):
        pins = {f"{n.get('ref')}.{n.get('pin')}" for n in net.iter("node")
                if not n.get("ref", "").startswith(("#PWR", "#FLG"))}
        if pins:
            nets[net.get("name").lstrip("/")] = pins
    return nets


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    want = load_spec(Path(sys.argv[1]))
    got = load_kicad(Path(sys.argv[2]))
    problems = []

    # Вывод не может быть в двух цепях задания — это ошибка самого задания.
    seen = {}
    for name, pins in want.items():
        for p in pins:
            if p in seen:
                problems.append(f"ЗАДАНИЕ: вывод {p} в двух цепях: {seen[p]} и {name}")
            seen[p] = name

    # Каждой цепи задания должна соответствовать ровно одна цепь KiCad с тем же набором выводов.
    by_pins = {frozenset(p): n for n, p in got.items()}
    matched = set()
    for name, pins in want.items():
        kname = by_pins.get(frozenset(pins))
        if kname is not None:
            matched.add(kname)
            if name.startswith("_"):
                pass  # внутренний узел между двумя-тремя деталями канала: метка не нужна, имя KiCad любое
            elif name.startswith("NC_"):
                # Свободный вывод: в KiCad это одиночная цепь unconnected-(…), имя ей не нужно.
                if len(pins) != 1:
                    problems.append(f"ЗАДАНИЕ: цепь {name} (NC_) должна содержать один вывод")
            elif kname != name:
                # Имена на листе = имена задания: цепь без метки читатель не найдёт по имени.
                problems.append(f"ИМЯ: цепь {name} в KiCad называется {kname} — поставьте метку {name}")
            continue
        # Не совпало: показать, куда разошлись выводы этой цепи.
        where = {}
        for p in sorted(pins):
            k = next((n for n, s in got.items() if p in s), "НЕ ПОДКЛЮЧЁН")
            where.setdefault(k, []).append(p)
        parts = "; ".join(f"{k}: {', '.join(v)}" for k, v in where.items())
        problems.append(f"СВЯЗИ: цепь {name} разошлась — {parts}")

    for kname, pins in got.items():
        if kname in matched:
            continue
        extra = sorted(p for p in pins if p not in seen)
        if extra:
            problems.append(f"ЛИШНЕЕ: в цепи KiCad {kname} выводы вне задания: {', '.join(extra)}")
        names = sorted({seen[p] for p in pins if p in seen})
        if len(names) > 1:
            problems.append(f"ЗАМЫКАНИЕ: в цепи KiCad {kname} слиты цепи задания {', '.join(names)}")

    if problems:
        print("\n".join(problems))
        print(f"ИТОГ: расхождений {len(problems)}")
        return 1
    print(f"ИТОГ: совпадает — цепей {len(want)}, выводов {len(seen)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
