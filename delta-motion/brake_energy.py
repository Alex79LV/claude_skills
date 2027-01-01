#!/usr/bin/env python3
"""Энергия торможения и выбор тормозного резистора для приводов Delta (ASDA-A2/A3/B2/B3, MS300).

Только расчёт: к приводу не подключается, параметры НЕ пишет. Пояснения к методу и подвохи руководств - BRAKING.md.

Запуск:
    python -X utf8 brake_energy.py cycle.json     расчёт цикла из файла
    python -X utf8 brake_energy.py --template     образец cycle.json (вертикальная ось)
    python -X utf8 brake_energy.py --drives       таблица приводов с данными руководств

Коды выхода: 0 - все проверки пройдены; 1 - хотя бы одна проверка не пройдена;
2 - ответить нельзя (ошибка во входных данных или проверке не хватает данных).

Модель. Момент на валу двигателя в каждом участке постоянен (равномерный разгон/торможение), поэтому мощность
линейна по скорости. Знак: скорость > 0 - вверх (или «вперёд»), мощность > 0 - двигатель потребляет, < 0 - отдаёт.
Потери в двигателе и ключах по умолчанию не учтены, как и в руководствах [A3 UM, с. 73]: это запас.
"""
import json
import math
import sys

G = 9.81            # м/с2
DERATE = 0.5        # доля паспортной мощности резистора, допустимая как средняя [B2 UM, с. 36, сноска *1]
ED_MAX = 0.10       # таблица резисторов MS300 рассчитана на ED 10 % [MS300 UM, с. 57-58]
ED_POWER_K = 3.0    # частое торможение: мощность резистора в 2-3 раза больше табличной [MS300 UM, с. 60, п. 5]; взято 3
# Без кривой перегрузки: 5-кратная мощность 5 с = 25 Дж на 1 Вт паспортной, норма проволочных резисторов в алюминиевом
# корпусе Vishay RH/NH (https://www.vishay.com/docs/30201/rhnh.pdf, с. 5). Перенос на другие резисторы - вывод.
PULSE_K = 25.0
SLICES = 50         # на столько долей делится участок, чтобы видеть нагрев резистора внутри него
BRAKE_K = 1.3       # испытательный момент удерживающего тормоза к моменту груза [DGUV FBHM-005 EN, с. 9, п. 2.3]

# Сервоприводы: кВт -> (R встроенного, Ом; P встроенного, Вт; R минимальное внешнего, Ом; Ec конденсаторов, Дж).
# None - встроенного резистора нет. Ec у A2 указана по двигателям; если для одной мощности строки разные - взята меньшая.
SERVO = {
    "A2-220": {  # резисторы [A2 UM, с. 51], Ec [A2 UM, с. 53-54]
        0.1: (None, None, 30, 4.21), 0.2: (None, None, 30, 5.62), 0.4: (40, 40, 30, 8.42),
        0.75: (40, 60, 20, 17.47), 1.0: (40, 60, 20, 21.22), 1.5: (40, 60, 20, 25.58),
        2.0: (20, 100, 10, 25.58), 3.0: (20, 100, 10, 25.58), 4.5: (20, 100, 10, 47.89),
        5.5: (None, None, 8, 51.17), 7.5: (None, None, 5, 93.60), 11.0: (None, None, 8, 117.0),
        15.0: (None, None, 5, 156.0)},
    "A2-400": {  # резисторы [A2 UM, с. 51], Ec [A2 UM, с. 55]. Встроенный: таблица даёт 100 Вт, а заводское
        # значение P1-53 - 40 Вт [A2 UM, с. 375]; взято меньшее
        0.75: (80, 40, 60, 8.42), 1.0: (80, 40, 60, 51.17), 1.5: (80, 40, 40, 51.17),
        2.0: (None, None, 40, 34.94), 3.0: (None, None, 30, 42.43), 4.5: (None, None, 20, 51.17),
        5.5: (None, None, 20, 57.41), 7.5: (None, None, 15, 74.88), 11.0: (None, None, 15, 114.82),
        15.0: (None, None, 12, 172.22)},
    "A2E-400": {  # A2-XN и A2-E 400 В [A2 UM, с. 52]; Ec отдельно не дана -> 0 (запас)
        0.4: (80, 40, 60, 0.0), 0.75: (80, 40, 60, 0.0), 1.0: (80, 40, 60, 0.0), 1.5: (80, 40, 40, 0.0),
        2.0: (None, None, 40, 0.0), 3.0: (None, None, 30, 0.0), 4.5: (None, None, 20, 0.0),
        5.5: (None, None, 20, 0.0), 7.5: (None, None, 15, 0.0), 11.0: (None, None, 15, 0.0),
        15.0: (None, None, 12, 0.0)},
    "A3-220": {  # резисторы [A3 UM, с. 71], Ec [A3 UM, с. 73]
        0.1: (None, None, 60, 4.21), 0.2: (None, None, 60, 8.42), 0.4: (100, 40, 60, 8.42),
        0.75: (100, 40, 60, 17.47), 1.0: (100, 40, 30, 26.21), 1.5: (100, 40, 30, 26.21),
        2.0: (20, 80, 15, 29.33), 3.0: (20, 80, 15, 34.94), 4.5: (20, 100, 10, 42.43),
        5.5: (None, None, 8, 51.17), 7.5: (None, None, 8, 76.75), 11.0: (None, None, 6, 109.20),
        15.0: (None, None, 5, 171.60)},
    "A3-400": {  # резисторы [A3 UM, с. 71], Ec [A3 UM, с. 74]
        0.4: (80, 60, 80, 8.42), 0.75: (80, 60, 60, 10.30), 1.0: (80, 60, 60, 12.17), 1.5: (80, 60, 40, 14.66),
        2.0: (None, None, 40, 24.34), 3.0: (None, None, 30, 29.33), 4.5: (None, None, 25, 42.43),
        5.5: (None, None, 25, 51.17), 6.5: (None, None, 20, 63.65), 7.5: (None, None, 15, 63.65),
        11.0: (None, None, 15, 76.75), 15.0: (None, None, 15, 102.34)},
    "B2-220": {  # резисторы [B2 UM, с. 36], Ec [B2 UM, с. 37-38]
        0.1: (None, None, 60, 3.0), 0.2: (None, None, 60, 4.0), 0.4: (100, 60, 60, 8.0),
        0.75: (100, 60, 60, 14.0), 1.0: (40, 60, 30, 18.0), 1.5: (40, 60, 30, 18.0),
        2.0: (20, 100, 15, 21.0), 3.0: (20, 100, 15, 28.0)},
    "B3-220": {  # резисторы [B3 UM, с. 65], Ec [B3 UM, с. 67]
        0.1: (None, None, 60, 4.21), 0.2: (None, None, 60, 5.62), 0.4: (100, 40, 60, 8.42),
        0.75: (100, 40, 60, 18.25), 1.0: (100, 40, 30, 26.21), 1.5: (100, 40, 30, 34.94),
        2.0: (20, 80, 15, 26.21), 3.0: (20, 80, 15, 31.82)},
    "B3-400": {  # резисторы [B3 UM, с. 65], Ec [B3 UM, с. 67]
        1.0: (100, 80, 80, 14.66), 1.5: (100, 80, 60, 17.47), 2.0: (50, 80, 45, 29.33), 3.0: (50, 80, 40, 34.94),
        4.0: (35, 100, 35, 42.43), 4.5: (35, 100, 35, 42.43), 5.5: (35, 100, 25, 51.17),
        7.5: (35, 100, 25, 62.40), 8.0: (35, 100, 25, 62.40)},
}

# MS300: кВт -> (R минимальное, Ом; наибольший ток, А; рекомендованное R, Ом; рекомендованная P, Вт).
# 115/230 В - [MS300 UM, с. 57], 460/575 В - [MS300 UM, с. 58]. Энергия конденсаторов в руководстве не дана -> 0.
MS300 = {
    "MS300-115": {0.2: (190.0, 2, 750, 80), 0.4: (95.0, 4, 200, 80), 0.75: (63.3, 6, 200, 80)},
    "MS300-230": {0.2: (190.0, 2, 750, 80), 0.4: (95.0, 4, 200, 80), 0.75: (63.3, 6, 200, 80),
                  1.5: (47.5, 8, 91, 200), 2.2: (38.0, 10, 70, 300), 3.7: (19.0, 20, 40, 400),
                  5.5: (16.5, 23, 20, 1000), 7.5: (14.6, 26, 20, 1000), 11.0: (12.6, 29, 13, 1500),
                  15.0: (8.3, 46, 8.6, 2000)},
    "MS300-460": {0.4: (380.0, 2, 750, 80), 0.75: (190.0, 4, 750, 80), 1.5: (126.7, 6, 360, 200),
                  2.2: (108.6, 7, 250, 300), 3.0: (95.0, 8, 150, 400), 3.7: (84.4, 9, 150, 400),
                  5.5: (50.7, 15, 75, 1000), 7.5: (40.0, 19, 75, 1000), 11.0: (33.0, 23, 43, 1500),
                  15.0: (26.2, 29, 32, 2000), 18.0: (26.2, 29, 32, 2000), 22.0: (23.0, 33, 26, 3000)},
    "MS300-575": {0.75: (280.0, 4, 750, 80), 1.5: (186.7, 6, 360, 200), 2.2: (160.0, 7, 400, 300),
                  3.7: (93.3, 12, 100, 500), 5.5: (80.0, 14, 140, 750), 7.5: (70.0, 16, 75, 1000)},
}
# Напряжение шины: (порог ключа 07-00 заводской [MS300 UM, с. 370], нижний и верхний пределы 07-00,
# уровень аварии ov* [MS300 UM, с. 498-501]), В
MS300_BUS = {"MS300-115": (370.0, 350.0, 450.0, 410.0), "MS300-230": (370.0, 350.0, 450.0, 410.0),
             "MS300-460": (740.0, 700.0, 900.0, 820.0), "MS300-575": (950.0, 875.0, 1000.0, 1116.0)}
# Сеть, В: нижний и верхний пределы mains_v [MS300 UM, с. 181-186] и множитель выпрямителя. У серии 115 В та же шина,
# что у серии 230 В, то есть выпрямитель с удвоением (вывод).
MS300_MAINS = {"MS300-115": (85, 132, 2), "MS300-230": (170, 265, 1), "MS300-460": (323, 528, 1),
               "MS300-575": (425, 660, 1)}
# Сервоприводы: порог ключа в руководствах не назван. Снизу он ограничен выпрямленной сетью, сверху - уровнем 400 В
# (серия 220 В) и 800 В (серия 400 В), превышение которого копит P0.063 [A3 UM, с. 571].
SERVO_TOP = {"220": 400.0, "400": 800.0}

TEMPLATE = {
    "drive": "A3-220", "power_kw": 0.75, "mains_v": 242,
    "motor_j_kgcm2": 1.13, "load_j_kgcm2": 0.5,
    "linear": {"mass_kg": 40, "feed_mm_per_rev": 10, "vertical": True, "counterweight_kg": 0},
    "friction_nm": 0.1, "cycle_s": 6.0,
    "segments": [
        {"from_mm_s": 0, "to_mm_s": 400, "time_s": 0.2}, {"from_mm_s": 400, "to_mm_s": 400, "time_s": 1.0},
        {"from_mm_s": 400, "to_mm_s": 0, "time_s": 0.2}, {"from_mm_s": 0, "to_mm_s": 0, "time_s": 1.0},
        {"from_mm_s": 0, "to_mm_s": -400, "time_s": 0.2}, {"from_mm_s": -400, "to_mm_s": -400, "time_s": 1.0},
        {"from_mm_s": -400, "to_mm_s": 0, "time_s": 0.2}],
    "resistor": {"type": "builtin"}, "holding_brake_nm": 3.2,
}

TOP_KEYS = {"drive", "power_kw", "mains_v", "motor_j_kgcm2", "load_j_kgcm2", "inertia_ratio", "linear", "friction_nm",
            "ext_torque_nm", "eta_mech", "eta_el", "ec_j", "chopper_v", "cycle_s", "segments", "resistor",
            "holding_brake_nm", "comment"}


class InputError(ValueError):
    """Ошибка во входных данных: расчёт не выполнен, код выхода 2."""


def num(src, key, lo, hi, default=None):
    """Возвращает число src[key] (единица - в имени ключа), проверив тип и пределы lo..hi.

    Нет ключа: вернёт default, а если default не задан - InputError. Строки, bool, NaN и бесконечность отвергает:
    «0,15» или "40 кг" молча посчитать нельзя.
    """
    if key not in src:
        if default is None:
            raise InputError(f"нет обязательного поля {key}")
        return default
    v = src[key]
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise InputError(f"{key}: нужно число, получено {v!r}")
    if not lo <= v <= hi:
        raise InputError(f"{key} = {v}: вне пределов {lo}..{hi}, проверьте единицу в имени поля")
    return float(v)


def only_keys(src, allowed, where):
    """Бросает InputError, если src не словарь или в нём есть поле вне allowed (опечатка или чужая единица)."""
    if not isinstance(src, dict):
        raise InputError(f"{where}: нужен объект JSON")
    extra = set(src) - allowed
    if extra:
        raise InputError(f"{where}: неизвестные поля {sorted(extra)}; допустимы {sorted(allowed)}")


def rotor_energy(j_kgcm2, rpm):
    """Кинетическая энергия вращения, Дж: J в кг*см2 (= «x10^-4 кг*м2» таблиц Delta), rpm в об/мин.

    Точная формула J*w^2/2; в руководствах та же величина записана как J*n^2/182 [A3 UM, с. 74].
    """
    w = rpm * 2 * math.pi / 60
    return 0.5 * j_kgcm2 * 1e-4 * w * w


def allowed_rate(rate0, ratio, rated_rpm, rpm):
    """Допустимая частота торможений, 1/мин: rate0 - из таблицы без нагрузки, ratio - J нагрузки / J двигателя.

    Формула упрощённого выбора [A2 UM, с. 58; B2 UM, с. 40].
    """
    return rate0 / (ratio + 1) * (rated_rpm / rpm) ** 2


def drive_data(series, kw):
    """Данные привода: словарь r_int, p_int, r_min (Ом, Вт), ec (Дж), rec (R, P) для MS300. Нет в таблице - InputError."""
    if not isinstance(series, str) or (series not in SERVO and series not in MS300):
        raise InputError(f"drive = {series!r}: есть {sorted(SERVO) + sorted(MS300)}")
    table = SERVO.get(series) or MS300[series]
    if kw not in table:
        raise InputError(f"power_kw = {kw}: для {series} есть {sorted(table)}")
    row = table[kw]
    if series in SERVO:
        return {"r_int": row[0], "p_int": row[1], "r_min": row[2], "ec": row[3], "rec": None}
    return {"r_int": None, "p_int": None, "r_min": row[0], "ec": 0.0, "rec": (row[2], row[3])}


def segment_power(n1, n2, t, mech):
    """Мощность на шине в начале и конце участка, Вт (кортеж). Плюс - потребление, минус - отдача в привод.

    n1, n2 - об/мин одного знака, t - с. mech: jm, jl (кг*м2), tg - момент груза, Н*м (плюс тянет вниз),
    tf - трение, Н*м, eta_m и eta_e - КПД передачи и двигателя с ключами. КПД при отдаче уменьшает, при потреблении
    увеличивает мощность; трение всегда против движения.
    """
    w1, w2 = (n * 2 * math.pi / 60 for n in (n1, n2))
    acc = (w2 - w1) / t
    out = []
    for w in (w1, w2):
        load = (mech["jl"] * acc + mech["tg"]) * w
        load = load * mech["eta_m"] if load < 0 else load / mech["eta_m"]
        p = mech["jm"] * acc * w + load + mech["tf"] * abs(w)
        out.append(p * mech["eta_e"] if p < 0 else p / mech["eta_e"])
    return tuple(out)


def run_cycle(powers, times, ec, flow=None):
    """Баланс конденсаторов в установившемся цикле. Возвращает список событий отдачи и энергию цикла.

    powers - [(p1, p2)] Вт, times - с, ec - ёмкость по энергии, Дж. Конденсаторы освобождает только потребление:
    пауза их не разряжает, поэтому два торможения подряд не получают Ec дважды. Подряд идущие участки отдачи - одно
    событие: {regen, cap, res (Дж), peak (Вт), time (с)}. Список flow, если дан, заполняется приходом тепла в резистор
    по участкам: [(Дж, с)] - вход для heat_peak().
    """
    state, events = 0.0, []
    # Обход повторяется, пока заряд в начале цикла не перестанет меняться: первый цикл начинается с пустых конденсаторов.
    for _ in range(200):
        start, events, cur, heat_in = state, [], None, []
        for (p1, p2), t in zip(powers, times):
            e = (p1 + p2) / 2 * t
            if e < 0:
                if cur is None:
                    cur = {"regen": 0.0, "cap": 0.0, "res": 0.0, "peak": 0.0, "time": 0.0}
                    events.append(cur)
                cap = min(-e, ec - state)
                state += cap
                cur["regen"] -= e
                cur["cap"] += cap
                cur["res"] += -e - cap
                cur["peak"] = max(cur["peak"], -p1, -p2)
                cur["time"] += t
                heat_in.append((-e - cap, t))
            else:
                state = max(0.0, state - e)
                cur = None
                heat_in.append((0.0, t))
        if abs(state - start) < 1e-9:
            break
    if flow is not None:
        flow[:] = heat_in
    return events


def heat_peak(flow, p_cont):
    """Наибольшее накопленное тепло резистора за установившийся цикл, Дж.

    flow - [(Дж, с)] от run_cycle(), p_cont - длительно отводимая мощность, Вт. Пока приход больше p_cont, отвод не
    вычитается: импульс сравнивают с полной энергией, которую допускает изготовитель. После импульса остаток стекает с
    мощностью p_cont, поэтому серия через короткие паузы складывается. Три оборота цикла - чтобы сложились и импульсы
    через его границу.
    """
    heat = pulse = top = 0.0
    for e, t in flow * 3:
        if e > p_cont * t:
            pulse = (pulse or heat) + e      # начало импульса: накопленное раньше плюс новое
            top = max(top, pulse)
        else:
            pulse = 0.0
        heat = max(0.0, heat + e - p_cont * t)
    return top


def parse_mechanics(c):
    """Приводит механику из словаря c к валу двигателя: моменты инерции в кг*м2, моменты в Н*м. Ошибки - InputError."""
    jm = num(c, "motor_j_kgcm2", 1e-3, 1e5)
    if "load_j_kgcm2" in c and "inertia_ratio" in c:
        raise InputError("задайте либо load_j_kgcm2, либо inertia_ratio")
    jl = jm * num(c, "inertia_ratio", 0, 1000) if "inertia_ratio" in c else num(c, "load_j_kgcm2", 0, 1e7, 0.0)
    tg, feed = num(c, "ext_torque_nm", -1e5, 1e5, 0.0), None
    jm, jl = jm * 1e-4, jl * 1e-4
    if "linear" in c:
        lin = c["linear"]
        only_keys(lin, {"mass_kg", "feed_mm_per_rev", "vertical", "counterweight_kg"}, "linear")
        mass = num(lin, "mass_kg", 1e-3, 1e6)
        feed = num(lin, "feed_mm_per_rev", 1e-3, 1e5)
        cw = num(lin, "counterweight_kg", 0, 1e6, 0.0)
        vertical = lin.get("vertical")
        if not isinstance(vertical, bool):
            raise InputError("linear.vertical: нужно true или false")
        if cw and not vertical:
            raise InputError("linear.counterweight_kg задан для горизонтальной оси")
        arm = feed / 1000 / (2 * math.pi)        # метров хода на радиан вала
        jl += (mass + cw) * arm * arm            # противовес движется тоже и добавляет инерцию
        if vertical:
            tg += (mass - cw) * G * arm
    return {"jm": jm, "jl": jl, "tg": tg, "tf": num(c, "friction_nm", 0, 1e5, 0.0),
            "eta_m": num(c, "eta_mech", 0.05, 1, 1.0), "eta_e": num(c, "eta_el", 0.05, 1, 1.0)}, feed


def parse_segments(c, feed):
    """Возвращает участки [(n1, n2, t)] в об/мин и секундах и время цикла, с. feed - мм на оборот или None.

    Требует непрерывности скорости, замкнутого цикла и отсутствия смены знака внутри участка. Остаток cycle_s - пауза.
    """
    cycle = num(c, "cycle_s", 1e-3, 1e6)
    raw = c.get("segments")
    if not isinstance(raw, list) or not raw:
        raise InputError("segments: нужен непустой список участков")
    segs = []
    for i, s in enumerate(raw, 1):
        where = f"segments[{i}]"
        only_keys(s, {"from_rpm", "to_rpm", "from_mm_s", "to_mm_s", "time_s"}, where)
        if "from_mm_s" in s or "to_mm_s" in s:
            if feed is None or "from_rpm" in s or "to_rpm" in s:
                raise InputError(f"{where}: мм/с допустимы только с linear и не вместе с об/мин")
            n1, n2 = (num(s, k, -1e6, 1e6) / feed * 60 for k in ("from_mm_s", "to_mm_s"))
        else:
            n1, n2 = num(s, "from_rpm", -2e4, 2e4), num(s, "to_rpm", -2e4, 2e4)
        if max(abs(n1), abs(n2)) > 2e4:
            raise InputError(f"{where}: больше 20000 об/мин, проверьте feed_mm_per_rev")
        if n1 * n2 < 0:
            raise InputError(f"{where}: смена направления внутри участка, разделите его в точке 0")
        if segs and abs(segs[-1][1] - n1) > 1e-6:
            raise InputError(f"{where}: начальная скорость не равна конечной предыдущего участка")
        segs.append((n1, n2, num(s, "time_s", 1e-4, 1e6)))
    if abs(segs[-1][1] - segs[0][0]) > 1e-6:
        raise InputError("segments: цикл не замкнут, конечная скорость не равна начальной")
    rest = cycle - sum(s[2] for s in segs)
    if rest < -1e-9:
        raise InputError("cycle_s меньше суммы участков")
    if rest > 1e-9:
        if segs[-1][1] != 0:
            raise InputError("cycle_s больше суммы участков, а ось в конце не стоит: допишите участок")
        segs.append((0.0, 0.0, rest))
    return segs, cycle


def bus_limits(c, series):
    """Пределы напряжения шины при работе ключа, В: (нижний, верхний).

    Нижний служит для «хватит ли резистора снять мощность», верхний - для «точно не хватит» и для пика на резисторе.
    mains_v - НАИБОЛЬШЕЕ напряжение сети. Порог не выше выпрямленной сети означает ключ, включённый постоянно, и
    перегретый резистор - InputError. По той же причине выпрямленная сеть - нижняя оценка неизвестного порога.
    """
    if series in MS300:
        default, lo, hi, trip = MS300_BUS[series]
        on = num(c, "chopper_v", lo, hi, default)
        if on >= trip:
            raise InputError(f"chopper_v (07-00) = {on} не ниже уровня аварии {trip} В: ключ не успеет включиться")
        mains_lo, mains_hi, k = MS300_MAINS[series]
        rect = num(c, "mains_v", mains_lo, mains_hi) * k * math.sqrt(2)
        if on <= rect:
            raise InputError(f"порог 07-00 = {on:g} В не выше выпрямленной сети {rect:.0f} В: резистор включён постоянно")
        return on, trip
    volt = series.split("-")[1]
    top = SERVO_TOP[volt]
    # Сеть 200-230 В у серии 220 В, 380-480 В у серии 400 В (+10 %) [A2 UM, с. 658 и 661]
    mains = num(c, "mains_v", 170, 253) if volt == "220" else num(c, "mains_v", 342, 528)
    rect = mains * math.sqrt(2)
    on = num(c, "chopper_v", top * 0.75, top, rect)
    if on < rect:
        raise InputError(f"chopper_v = {on:g} В ниже выпрямленной сети {rect:.0f} В: резистор включён постоянно")
    return on, top


def analyse(c):
    """Полный расчёт по словарю c (формат - TEMPLATE). Возвращает словарь с числами, проверками и кодом выхода.

    Проверка - кортеж (состояние True/False/None, текст); None - не хватает данных. Ошибки входа - InputError.
    """
    only_keys(c, TOP_KEYS, "cycle")
    series, kw = c.get("drive"), num(c, "power_kw", 0.01, 100)
    d = drive_data(series, kw)
    mech, feed = parse_mechanics(c)
    segs, cycle = parse_segments(c, feed)
    ec = num(c, "ec_j", 0, 1e5, d["ec"])
    bus_lo, bus_hi = bus_limits(c, series)       # до расчёта: негодные mains_v и chopper_v отвергаются при любом цикле
    # Доли участка: мощность в нём линейна. События run_cycle от деления не меняются, а нагрев виден внутри участка.
    powers, times, flow = [], [], []
    for s in segs:
        p1, p2 = segment_power(*s, mech)
        powers += [(p1 + (p2 - p1) * i / SLICES, p1 + (p2 - p1) * (i + 1) / SLICES) for i in range(SLICES)]
        times += [s[2] / SLICES] * SLICES
    events = run_cycle(powers, times, ec, flow)
    e_res = sum(e["res"] for e in events)
    hot = [e for e in events if e["res"] > 1e-6]
    p_avg, peak = e_res / cycle, max((e["peak"] for e in hot), default=0.0)
    checks, notes = [], []
    if d["ec"] and ec > 1.1 * d["ec"]:            # 10 % - на округление Ec в примерах руководств
        checks.append((None, f"ec_j = {ec:g} Дж больше табличных {d['ec']:g} Дж: убрать поле или найти источник"))
    elif ec > d["ec"]:
        notes.append(f"ec_j = {ec:g} Дж задана вручную, в таблице {d['ec']:g} Дж")
    # Ось, которая за цикл только поднимается, невозможна: пропущен спуск, то есть именно участок с отдачей.
    # Порог 1 % пути - на округление скоростей и времён.
    if feed and c["linear"]["vertical"] and mech["tg"]:
        travel = sum((n1 + n2) / 2 * t for n1, n2, t in segs) * math.copysign(1, mech["tg"])
        if travel > 0.01 * sum(abs(n1 + n2) / 2 * t for n1, n2, t in segs):
            checks.append((None, "за цикл груз поднимается и не возвращается: допишите участок спуска (скорость с минусом)"))
        if "holding_brake_nm" not in c:
            notes.append("удерживающий тормоз НЕ проверен: нет holding_brake_nm")

    res = c.get("resistor")
    only_keys(res, {"type", "r_ohm", "p_w", "pulse_j"}, "resistor")
    kind = res.get("type")
    if kind not in ("none", "builtin", "external"):
        raise InputError("resistor.type: none, builtin или external")
    if kind != "external" and set(res) & {"r_ohm", "p_w"}:
        raise InputError("r_ohm и p_w задают только для resistor.type = external")
    if kind == "builtin" and d["r_int"] is None:
        raise InputError(f"у {series} {kw} кВт нет встроенного резистора")
    r = p = None
    if kind == "external":
        r, p = num(res, "r_ohm", 0.1, 1e5), num(res, "p_w", 1, 1e6)
        checks.append((r >= d["r_min"], f"сопротивление {r:g} Ом, минимум привода {d['r_min']:g} Ом"))
        if d["r_int"] and r < d["r_int"]:
            notes.append(f"R ниже встроенного ({d['r_int']} Ом): у A2 и B2 текст руководства это не рекомендует")
    elif kind == "builtin":
        r, p = d["r_int"], d["p_int"]

    if r is None:
        checks.append((not hot, f"без резистора: сверх конденсаторов остаётся {e_res:.2f} Дж за цикл"))
    else:
        need = p_avg / DERATE
        checks.append((need <= p, f"средняя {p_avg:.1f} Вт требует паспортных {need:.1f} Вт (доля {DERATE:g}), есть {p:g} Вт"))
        if hot:
            can_lo, can_hi = bus_lo ** 2 / r, bus_hi ** 2 / r
            ok = True if peak <= can_lo else False if peak > can_hi else None
            checks.append((ok, f"пик отдачи {peak:.0f} Вт, резистор снимает {can_lo:.0f} Вт при {bus_lo:.0f} В "
                               f"и {can_hi:.0f} Вт при {bus_hi:.0f} В"))
            notes.append(f"ток резистора до {bus_hi / r:.1f} А, мгновенно до {can_hi:.0f} Вт: провод и изоляция на это")
        # Средняя за цикл скрывает долгое торможение и серию коротких: считается накопленное тепло.
        worst = heat_peak(flow, p * DERATE)
        if "pulse_j" in res:
            pulse = num(res, "pulse_j", 0.01, 1e9)
            checks.append((worst <= pulse, f"накопленное тепло {worst:.1f} Дж, допустимый импульс {pulse:g} Дж"))
        elif hot:
            checks.append((True if worst <= PULSE_K * p else None,
                           f"накопленное тепло {worst:.1f} Дж, без кривой перегрузки принято до {PULSE_K * p:g} Дж "
                           f"({PULSE_K:g} Дж/Вт); больше - нужен pulse_j"))
        if series in MS300 and hot:
            ed = sum(e["time"] for e in hot) / cycle
            enough = ED_POWER_K * d["rec"][1]
            checks.append((True if ed <= ED_MAX + 1e-9 or p >= enough else None,
                           f"ED {ed * 100:.1f} %: таблица резисторов - для 10 %, при большем ED паспортная мощность "
                           f"от {enough:g} Вт"))
    if "holding_brake_nm" in c:
        hold = num(c, "holding_brake_nm", 1e-3, 1e5)
        load = abs(mech["tg"])
        checks.append((hold >= BRAKE_K * load,
                       f"удерживающий тормоз {hold:g} Н*м, груз {load:.2f} Н*м на валу x {BRAKE_K} = {BRAKE_K * load:.2f} Н*м"))
    if series in MS300:
        notes.append(f"рекомендован резистор {d['rec'][0]:g} Ом, {d['rec'][1]} Вт; энергия конденсаторов не дана, принято {ec:g} Дж")
    states = [s for s, _ in checks]
    code = 1 if False in states else 2 if None in states else 0
    return {"drive": series, "kw": kw, "ec": ec, "events": events, "cycle": cycle, "e_res": e_res, "p_avg": p_avg,
            "peak": peak, "need_w": p_avg / DERATE, "r": r, "p": p, "r_min": d["r_min"], "checks": checks,
            "notes": notes, "code": code}


def report(a):
    """Возвращает текст отчёта по результату analyse()."""
    out = [f"{a['drive']} {a['kw']:g} кВт, цикл {a['cycle']:g} с, конденсаторы {a['ec']:g} Дж"]
    for i, e in enumerate(a["events"], 1):
        share = 100 * e["cap"] / e["regen"]
        out.append(f"  торможение {i}: {e['regen']:.2f} Дж за {e['time']:.2f} с, в конденсаторы {e['cap']:.2f} Дж "
                   f"({share:.0f} %), в резистор {e['res']:.2f} Дж, пик {e['peak']:.0f} Вт")
    if not a["events"]:
        out.append("  отдачи энергии в привод нет")
    out.append(f"  в резистор за цикл {a['e_res']:.2f} Дж, средняя {a['p_avg']:.1f} Вт, "
               f"паспортная не меньше {a['need_w']:.1f} Вт, R не меньше {a['r_min']:g} Ом")
    names = {True: "ДА ", False: "НЕТ", None: "НЕ ПРОВЕРЕНО"}
    out += [f"  [{names[s]}] {t}" for s, t in a["checks"]]
    out += [f"  примечание: {t}" for t in a["notes"]]
    out.append({0: "ИТОГ: подходит по всем проверкам расчёта", 1: "ИТОГ: НЕ подходит",
                2: "ИТОГ: не доказано, не хватает данных"}[a["code"]])
    return "\n".join(out)


def drives_text():
    """Возвращает таблицу всех приводов текстом."""
    out = []
    for series in list(SERVO) + list(MS300):
        for kw in (SERVO.get(series) or MS300[series]):
            d = drive_data(series, kw)
            inner = f"{d['r_int']} Ом {d['p_int']} Вт" if d["r_int"] else "нет"
            out.append(f"{series:10} {kw:5g} кВт  Rмин {d['r_min']:6g} Ом  встроенный {inner:14} Ec {d['ec']:g} Дж")
    return "\n".join(out)


def unique_pairs(pairs):
    """Собирает объект JSON из пар, отвергая повтор ключа: стандартный json молча берёт последнее значение."""
    out = {}
    for k, v in pairs:
        if k in out:
            raise InputError(f"поле {k} задано дважды")
        out[k] = v
    return out


def main(argv):
    """Точка входа: печатает отчёт, возвращает код выхода 0/1/2. Читает один файл JSON, ничего не записывает."""
    if argv == ["--template"]:
        print(json.dumps(TEMPLATE, ensure_ascii=False, indent=2))
        return 0
    if argv == ["--drives"]:
        print(drives_text())
        return 0
    if len(argv) != 1 or argv[0].startswith("-"):
        print(__doc__)
        return 2
    try:
        with open(argv[0], encoding="utf-8-sig") as f:
            a = analyse(json.load(f, object_pairs_hook=unique_pairs))
    except (OSError, ValueError) as e:      # InputError и ошибки разбора JSON - потомки ValueError
        print(f"ОШИБКА ВХОДА: {e}")
        return 2
    print(report(a))
    return a["code"]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
