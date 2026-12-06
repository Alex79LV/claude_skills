"""Помощник рисования схем KiCad 10 поверх kicad-sch-api: свои расчёт выводов и подписи.

Зачем свой слой (проверено на kicad-sch-api 0.5.6 и KiCad 10.0):
  * get_component_pin_position у символов, повёрнутых на 90°/270°, крутит выводы в обратную сторону —
    провод сходится с выводом, но анод и катод меняются местами; ERC этого не видит, ловит только netcheck.
    Здесь выводы считаются по библиотеке KiCad самостоятельно (формула в pin()).
  * у повёрнутых и двухвыводных символов подписи (Reference/Value) ложатся на корпус. save() переставляет
    их рядом с корпусом горизонтальным текстом.

Единицы — мм, ось Y листа вниз. Все точки кратны 1,27 мм (сетка 50 mil), иначе KiCad не соединит провод с
выводом; pin() проверяет это и падает с понятной ошибкой.

Пример:
    from ksch import Sheet
    s = Sheet("Start_Input")
    s.part("R1", "Device:R", "4.7k", "Resistor_SMD:R_1206_3216Metric", at=(60.96, 60.96), rot=90)
    s.wire(s.pin("X1", 1), s.pin("R1", 1))
    s.save("out/Start_Input.kicad_sch")
"""
import math
import re
from pathlib import Path

import kicad_sch_api as ksa
from kicad_sch_api.library.cache import get_symbol_cache

GRID = 1.27  # мм; провода и выводы должны лежать в узлах этой сетки


def _on_grid(v: float) -> bool:
    return abs(v / GRID - round(v / GRID)) < 1e-6


class Sheet:
    """Один лист схемы: компоненты, провода, точки соединения, метки, символы питания."""

    def __init__(self, title: str, paper: str = "A4"):
        """title — заголовок листа; paper — формат («A4», «A3»…): на A4 помещается узел на 10–20 деталей,
        больше — A3, иначе символы налезают друг на друга."""
        from kicad_sch_api.core.schematic import Schematic
        self.sch = Schematic.create(title, paper=paper)
        self.placed = {}      # ref -> (lib_id, (x, y), rot)
        self.powers = []      # (ref, lib_id, (x, y), rot) символов питания — для подписей повёрнутых
        self.values = {}      # ref -> номинал (для расчёта места подписи)
        self._pwr = 0

    # --- компоненты ---
    def part(self, ref, lib_id, value, footprint, at, rot=0):
        """Ставит символ центром в точку at (мм) с поворотом rot (0/90/180/270, против часовой на экране)."""
        assert rot in (0, 90, 180, 270), rot
        assert _on_grid(at[0]) and _on_grid(at[1]), f"{ref}: центр {at} вне сетки 1,27 мм"
        self.sch.components.add(lib_id=lib_id, reference=ref, value=value, position=at,
                                footprint=footprint, rotation=rot)
        self.placed[ref] = (lib_id, at, rot)
        self.values[ref] = value

    def pin(self, ref, number):
        """Координата вывода на листе (мм).

        Библиотека KiCad хранит вывод в осях символа (Y вверх). Поворот θ — против часовой стрелки на
        экране; лист имеет Y вниз, поэтому: x = X + px·cosθ − py·sinθ, y = Y − (px·sinθ + py·cosθ).
        Формула сверена с нетлистом KiCad 10 для 0/90/180/270.
        """
        lib_id, (x0, y0), rot = self.placed[ref]
        sym = get_symbol_cache().get_symbol(lib_id)
        p = next((q for q in sym.pins if str(q.number) == str(number)), None)
        if p is None:
            raise KeyError(f"у {ref} ({lib_id}) нет вывода {number}; есть: {[q.number for q in sym.pins]}")
        c, s = round(math.cos(math.radians(rot))), round(math.sin(math.radians(rot)))
        px, py = p.position.x, p.position.y
        x, y = round(x0 + px * c - py * s, 2), round(y0 - (px * s + py * c), 2)
        if not (_on_grid(x) and _on_grid(y)):
            raise ValueError(f"вывод {ref}.{number} в {(x, y)} вне сетки — сдвиньте центр символа")
        return (x, y)

    # --- соединения ---
    def wire(self, *pts):
        """Ломаная по точкам (мм): только горизонтальные и вертикальные отрезки."""
        for a, b in zip(pts, pts[1:]):
            assert a[0] == b[0] or a[1] == b[1], f"косой отрезок {a}→{b}"
            assert a != b, f"отрезок нулевой длины в {a}"
            self.sch.add_wire(start=a, end=b)

    def junction(self, p):
        """Точка соединения — везде, где конец провода приходит в середину другого провода."""
        self.sch.junctions.add(position=p)

    def no_connect(self, p):
        """Знак «не подключено» (крестик) на свободном выводе p — иначе ERC: pin_not_connected.

        В kicad-sch-api 0.5.6 у листа нет публичного свойства для этого — коллекция берётся напрямую.
        """
        self.sch._no_connects.add(position=p)

    def label(self, name, p, rot=0):
        """Локальная метка цепи; якорь p — на проводе или на выводе. rot=180 — текст идёт влево от якоря
        (метка на проводе, уходящем от вывода влево: например, у левого ряда разъёма)."""
        self.sch.add_label(name, position=p, rotation=rot)

    def power(self, lib_id, p, rot=0):
        """Символ питания (power:GND, power:+3V3, power:PWR_FLAG…) выводом в точку p."""
        self._pwr += 1
        ref = f"#FLG{self._pwr:02d}" if lib_id.endswith("PWR_FLAG") else f"#PWR{self._pwr:02d}"
        self.sch.components.add(lib_id=lib_id, reference=ref, value=lib_id.split(":")[1], position=p,
                                rotation=rot)
        self.powers.append((ref, lib_id, p, rot))

    # --- запись ---
    def save(self, path):
        """Сохраняет лист и переставляет подписи двухвыводных символов (R, C, D, L…) рядом с корпусом."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.sch.save(str(path))
        text = path.read_text(encoding="utf-8")
        for ref, (lib_id, (x, y), rot) in self.placed.items():
            n_pins = len(get_symbol_cache().get_symbol(lib_id).pins)
            if lib_id.startswith("Connector:") and n_pins > 2 or lib_id.startswith("Connector:") and rot in (0, 180):
                # Разъём-столбик: подписи библиотеки ложатся на выводы. Обозначение — над верхним выводом,
                # описание — под нижним, по центру символа.
                ys = [self.pin(ref, p.number)[1] for p in get_symbol_cache().get_symbol(lib_id).pins]
                fields = {"Reference": (x, min(ys) - 2.54, "center"), "Value": (x, max(ys) + 2.54, "center")}
                text = _move_fields(text, ref, fields, angle=_field_angle(rot))
                continue
            if n_pins != 2:
                continue  # у микросхем подписи из библиотеки читаются нормально
            # Как символ лежит на листе — по фактическим выводам, а не по углу: резистор в библиотеке нарисован
            # вертикально, а диод — горизонтально, и поворот 90° делает их наоборот.
            p1, p2 = (self.pin(ref, q.number) for q in get_symbol_cache().get_symbol(lib_id).pins)
            if p1[1] == p2[1]:       # лежит горизонтально: обозначение над корпусом, номинал под ним
                fields = {"Reference": (x, y - 2.54, "center"), "Value": (x, y + 2.54, "center")}
            elif rot in (0, 180):    # стоит вертикально без поворота: обе подписи справа, от края
                fields = {"Reference": (x + 3.175, y - 1.27, "left"), "Value": (x + 3.175, y + 1.27, "left")}
            else:
                # Стоит вертикально, но символ повёрнут (диод): выравнивание KiCad считает в осях символа, и «влево»
                # становится вертикальным — ставим по центру, центр правее корпуса на полдлины текста (~1,05 мм/знак).
                def cx(t):
                    return round(x + 3.175 + 0.53 * len(t), 2)
                val = self.values.get(ref, "")
                fields = {"Reference": (cx(ref), y - 1.27, "center"), "Value": (cx(val), y + 1.27, "center")}
            text = _move_fields(text, ref, fields, angle=_field_angle(rot))
        # Символ питания, повёрнутый на 90/270 (у разъёма острием вбок): подпись — горизонтально за остриём,
        # выровнена от символа, иначе KiCad рисует её вертикально поперёк соседних выводов.
        for ref, lib_id, (x, y), rot in self.powers:
            if rot not in (90, 270) or lib_id.endswith("PWR_FLAG"):
                continue
            pos = get_symbol_cache().get_symbol(lib_id).property_positions.get("Value", (0.0, -3.81, 0))
            c, s_ = round(math.cos(math.radians(rot))), round(math.sin(math.radians(rot)))
            dx = pos[0] * c - pos[1] * s_
            dy = -(pos[0] * s_ + pos[1] * c)
            # Центр подписи — за остриём символа, в 6,35 мм от вывода (символ длиной около 3 мм + полслова).
            # По центру: выравнивание «влево/вправо» KiCad отсчитывает в повёрнутых осях символа.
            sx = (dx > 0) - (dx < 0)
            sy = (dy > 0) - (dy < 0)
            # KiCad опускает такую подпись ниже линии вывода — поднимаем на 0,8 мм, чтобы не задеть метку соседнего
            # вывода разъёма (шаг 2,54 мм).
            text = _move_fields(text, ref, {"Value": (round(x + 6.35 * sx, 2), round(y + 6.35 * sy - 0.8 * (sy == 0), 2),
                                                      "center")},
                                angle=_field_angle(rot))
        # Надпись «PWR_FLAG» длинная и налезает на соседние провода и метки; ромба флага достаточно.
        for i in range(1, self._pwr + 1):
            text = _hide_value(text, f"#FLG{i:02d}")
        path.write_text(text, encoding="utf-8")


def _field_angle(rot):
    """Угол, который надо записать в подпись, чтобы на листе текст шёл горизонтально и не вверх ногами.

    Проверено выгрузкой PDF в KiCad 10.0 (направление текста по pymupdf): у символа с поворотом 0 и 180
    горизонтальная подпись — угол 0 (при 180 текст был бы вверх ногами); при 90 и 270 — угол, равный
    повороту символа (при 0 текст был бы вертикальным).
    """
    return rot if rot in (90, 270) else 0


def _move_fields(text, ref, fields, angle=0):
    """Внутри блока символа с Reference=ref ставит подписи в заданные точки (мм, лист) с углом angle."""
    start = text.find(f'(property "Reference" "{ref}"')
    if start < 0:
        raise KeyError(ref)
    b0 = text.rfind("\n\t(symbol\n", 0, start)
    b1 = text.find("\n\t)\n", start)
    block = text[b0:b1]
    for name, (x, y, just) in fields.items():
        pat = re.compile(r'(\(property "%s" "[^"]*"\s*\(at )[-\d.]+ [-\d.]+ [-\d.]+(\))(.*?)(\n\t\t\))'
                         % name, re.S)

        def repl(m, x=x, y=y, just=just, angle=angle):
            body = re.sub(r"\s*\(justify [^)]*\)", "", m.group(3))
            if just != "center":
                body = body.replace("(effects", f"(effects\n\t\t\t\t(justify {just})", 1) \
                    if "(effects" in body else body
            return f"{m.group(1)}{x:g} {y:g} {angle}{m.group(2)}{body}{m.group(4)}"

        block, n = pat.subn(repl, block, count=1)
        assert n == 1, f"{ref}: не нашёл подпись {name}"
    return text[:b0] + block + text[b1:]


def _hide_value(text, ref):
    """Скрывает подпись Value у символа ref (если такого символа нет — текст без изменений)."""
    start = text.find(f'(property "Reference" "{ref}"')
    if start < 0:
        return text
    b0 = text.rfind("\n\t(symbol\n", 0, start)
    b1 = text.find("\n\t)\n", start)
    block = text[b0:b1]
    # В KiCad 10 скрытие — (hide yes) внутри (effects …) после (font …), как у подписи Footprint.
    block = re.sub(r'(\(property "Value" "[^"]*".*?\(effects\s*\(font\s*\(size [^)]*\)\s*\))',
                   r"\1\n\t\t\t\t(hide yes)", block, count=1, flags=re.S)
    return text[:b0] + block + text[b1:]
