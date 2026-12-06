"""Пример рисования по заданию opto_input_spec.py в файл KiCad 10 — образец для своих схем.

Запуск из этой папки:  python opto_input_draw.py  →  out/Opto_Input.kicad_sch,
затем  python ../check.py opto_input_spec.py out/Opto_Input.kicad_sch

Порядок: символы на сетке → провода между координатами выводов (ksch.Sheet.pin, по библиотеке KiCad) →
точки соединения на ответвлениях → метки цепей → символы питания и PWR_FLAG. Правильность проверяют
ERC и netcheck.py, а не этот скрипт.

Координаты — мм, ось Y вниз, всё кратно 1,27 мм.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # папка навыка с ksch.py
sys.path.insert(0, str(Path(__file__).parent))
from ksch import Sheet  # noqa: E402
from opto_input_spec import PARTS  # noqa: E402

G = 2.54
s = Sheet("Opto_Input")


def part(ref, at, rot=0):
    """Ставит компонент из задания PARTS центром в точку at (мм)."""
    lib, val, fp = PARTS[ref]
    s.part(ref, lib, val, fp, at, rot)


# --- расстановка: слева вход 24 В, в середине оптрон (граница развязки), справа сторона 3,3 В ---
part("X1", (35.56, 60.96))
part("R1", (60.96, 60.96), rot=90)      # горизонтально, на линии START_24V
part("D1", (78.74, 64.77), rot=270)     # катод (вывод 1) вверх — к аноду светодиода оптрона
part("U1", (101.6, 63.5))
part("R2", (119.38, 57.15))             # подтяжка вверх к +3V3
part("C1", (129.54, 64.77))             # фильтр вниз к GND
part("J1", (152.4, 60.96), rot=180)     # выводы влево; сверху 3 (+3V3), снизу 1 (GND)

P = s.pin
# --- сторона 24 В ---
r1 = sorted([P("R1", 1), P("R1", 2)])                     # левый и правый вывод R1, как бы он ни лёг
s.wire(P("X1", 1), r1[0])
s.label("START_24V", (r1[0][0] - 3 * G, r1[0][1]))      # метка на проводе, не у вывода X1 — иначе налезает на подпись разъёма

tap_led = P("D1", 1)                                      # катод D1 прямо на линии анода светодиода
assert tap_led[1] == P("U1", 1)[1] == r1[1][1], "катод D1, R1 и анод U1 должны быть на одной линии"
s.wire(r1[1], tap_led, P("U1", 1))
s.junction(tap_led)
s.label("OPTO_LED_A", r1[1])

rail = 76.2                                               # линия 0V_24 под символами
x_in = P("X1", 2)[0] + 2 * G
x_bend = P("U1", 2)[0] - 2 * G
tap_0v = (P("D1", 2)[0], rail)
s.wire(P("X1", 2), (x_in, P("X1", 2)[1]), (x_in, rail), tap_0v)
s.wire(tap_0v, (x_bend, rail), (x_bend, P("U1", 2)[1]), P("U1", 2))
s.wire(P("D1", 2), tap_0v)
s.junction(tap_0v)
s.label("0V_24", (x_in, rail))

# --- сторона 3,3 В: START_N от коллектора к J1.2, R2 и C1 — ответвления ---
y = P("U1", 4)[1]
assert P("R2", 2)[1] == P("C1", 1)[1] == P("J1", 2)[1] == y, "R2.2, C1.1, J1.2 — на линии START_N"
s.wire(P("U1", 4), P("R2", 2), P("C1", 1), P("J1", 2))
s.junction(P("R2", 2))
s.junction(P("C1", 1))
s.label("START_N", (P("C1", 1)[0] + 2 * G, y))

e = P("U1", 3)
s.wire(e, (e[0], e[1] + G))
s.power("power:GND", (e[0], e[1] + G))
s.power("power:+3V3", P("R2", 1))
c = P("C1", 2)
s.wire(c, (c[0], c[1] + G))
s.power("power:GND", (c[0], c[1] + G))

# J1: питание 3,3 В приходит с платы МК — помечено PWR_FLAG, иначе ERC «вход питания ни от чего».
# Флаг ставится в вершину провода (между J1 и поворотом), ромбом вверх у +3V3 и вниз у GND.
xj = P("J1", 3)[0] - 2 * G
j3, j1 = P("J1", 3), P("J1", 1)
s.wire(j3, (j3[0] - G, j3[1]), (xj, j3[1]), (xj, j3[1] - 2 * G))
s.power("power:+3V3", (xj, j3[1] - 2 * G))
s.power("power:PWR_FLAG", (j3[0] - G, j3[1]))
s.wire(j1, (j1[0] - G, j1[1]), (xj, j1[1]), (xj, j1[1] + 2 * G))
s.power("power:GND", (xj, j1[1] + 2 * G))
s.power("power:PWR_FLAG", (j1[0] - G, j1[1]), rot=180)

s.save(Path(__file__).parent / "out" / "Opto_Input.kicad_sch")
print("сохранено")
