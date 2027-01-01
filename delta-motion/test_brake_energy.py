#!/usr/bin/env python3
"""Тесты brake_energy.py: примеры из руководств Delta, ручные расчёты, заведомо негодные входы.

Запуск: python -X utf8 test_brake_energy.py   (стандартная библиотека, оборудование не нужно)
"""
import contextlib
import copy
import io
import json
import math
import os
import tempfile
import unittest

import brake_energy as b


def shuttle(**over):
    """Возвратно-поступательный цикл примера [A3 UM, с. 74]: 400 Вт, J 0,15, N = 15, 3000 об/мин, T = 0,4 с."""
    c = {"drive": "A3-220", "power_kw": 0.4, "mains_v": 220, "motor_j_kgcm2": 0.15, "inertia_ratio": 15, "cycle_s": 0.4,
         "segments": [{"from_rpm": 0, "to_rpm": 3000, "time_s": 0.1}, {"from_rpm": 3000, "to_rpm": 0, "time_s": 0.1},
                      {"from_rpm": 0, "to_rpm": -3000, "time_s": 0.1}, {"from_rpm": -3000, "to_rpm": 0, "time_s": 0.1}],
         "resistor": {"type": "builtin"}}
    c.update(over)
    return c


def lowering(**over):
    """Непрерывная отдача [A3 UM, с. 75]: 70 % от 1,27 Н*м при 3000 об/мин, резистор 60 Ом 560 Вт."""
    c = {"drive": "A3-220", "power_kw": 0.4, "mains_v": 220, "motor_j_kgcm2": 0.15, "ext_torque_nm": 0.7 * 1.27,
         "cycle_s": 100, "segments": [{"from_rpm": -3000, "to_rpm": -3000, "time_s": 100}],
         "resistor": {"type": "external", "r_ohm": 60, "p_w": 560}}
    c.update(over)
    return c


class ManualExamples(unittest.TestCase):
    """Ответы, напечатанные в руководствах."""

    def test_a3_b3_shuttle(self):
        """A3 с. 74-75 и B3 с. 68: 17,1 Вт, встроенный резистор 40 Вт (длительно 20 Вт) подходит."""
        for series in ("A3-220", "B3-220"):
            a = b.analyse(shuttle(drive=series))
            self.assertAlmostEqual(a["p_avg"], 17.1, delta=0.15)
            self.assertEqual(a["code"], 0, b.report(a))

    def test_a2_shuttle(self):
        """A2 с. 56: Eo 1,37, N = 7, Ec = 8 -> 14,8 Вт."""
        a = b.analyse(shuttle(drive="A2-220", motor_j_kgcm2=0.277, inertia_ratio=7, ec_j=8))
        self.assertAlmostEqual(a["p_avg"], 14.8, delta=0.25)

    def test_b2_shuttle(self):
        """B2 с. 38: Eo 1,68, N = 7, Ec = 8 -> 27,2 Вт. J подобран под Eo примера: в таблице B2 такого двигателя нет."""
        j = 1.68 * 182 / 3000 ** 2 * 1e4
        a = b.analyse(shuttle(drive="B2-220", motor_j_kgcm2=j, inertia_ratio=7))
        self.assertAlmostEqual(a["p_avg"], 27.2, delta=0.3)
        self.assertEqual(a["code"], 0)

    def test_lowering(self):
        """A3 с. 75, B3 с. 69: 558 Вт; A2 с. 57 и B2 с. 39 округляют до 560 Вт."""
        a = b.analyse(lowering())
        self.assertAlmostEqual(a["need_w"], 558.6, delta=0.5)
        self.assertEqual(a["code"], 0, b.report(a))

    def test_rate_tables_confirm_derating(self):
        """Таблицы частоты торможений [A2 UM, с. 58; B2 UM, с. 40] = 50 % паспортной мощности внешнего резистора."""
        for j, rate, watt in ((0.277, 8608, 400), (0.68, 3506, 400), (1.13, 2110, 400), (4.45, 1406, 1000),
                              (0.037, 32793, 200), (0.177, 6855, 200)):
            self.assertAlmostEqual(b.rotor_energy(j, 3000) * rate / 60 / watt, b.DERATE, delta=0.016)

    def test_rate_formula(self):
        """Формула A2 с. 58: 2110 1/мин, m = 4, половина скорости -> 2110 / 5 * 4."""
        self.assertAlmostEqual(b.allowed_rate(2110, 4, 3000, 1500), 1688)

    def test_ms300_table_consistent(self):
        """R мин * I макс = 380 / 760 / 1120 В [MS300 UM, с. 57-58]: защита от ошибки переписывания таблицы.

        Строка 230 В 11 кВт напечатана с расхождением 4 % (12,6 Ом и 29 А), поэтому допуск 4 %.
        """
        volts = {"MS300-115": 380, "MS300-230": 380, "MS300-460": 760, "MS300-575": 1120}
        for series, table in b.MS300.items():
            for kw, (rmin, imax, rec, _) in table.items():
                self.assertAlmostEqual(rmin * imax / volts[series], 1, delta=0.04, msg=f"{series} {kw}")
                self.assertGreaterEqual(rec, rmin)


class Physics(unittest.TestCase):
    """Ручные расчёты."""

    def test_linear_equals_kinetic(self):
        """Горизонтальная каретка 100 кг, 1 м/с: m*v^2/2 = 50 Дж плюс ротор, трения нет."""
        c = shuttle(linear={"mass_kg": 100, "feed_mm_per_rev": 20, "vertical": False}, cycle_s=10, ec_j=0, segments=[
            {"from_mm_s": 0, "to_mm_s": 1000, "time_s": 1}, {"from_mm_s": 1000, "to_mm_s": 0, "time_s": 1}])
        del c["inertia_ratio"]
        a = b.analyse(c)
        self.assertAlmostEqual(a["e_res"], 50 + b.rotor_energy(0.15, 3000), places=6)
        self.assertAlmostEqual(a["peak"], 2 * a["e_res"], places=6)   # треугольник мощности за 1 с

    def test_vertical_energy_balance(self):
        """Спуск 50 кг на 1 м: потенциальная энергия m*g*h целиком приходит в привод, в том числе при разгоне вниз."""
        c = lowering(linear={"mass_kg": 50, "feed_mm_per_rev": 10, "vertical": True}, ec_j=0, cycle_s=10, segments=[
            {"from_mm_s": 0, "to_mm_s": -250, "time_s": 1}, {"from_mm_s": -250, "to_mm_s": -250, "time_s": 3},
            {"from_mm_s": -250, "to_mm_s": 0, "time_s": 1}])
        del c["ext_torque_nm"]
        a = b.analyse(c)
        self.assertAlmostEqual(a["e_res"], 50 * 9.81 * 1.0, places=6)
        self.assertEqual(len(a["events"]), 1)

    def test_lifting_stop_gives_less(self):
        """Останов при подъёме отдаёт меньше, чем при спуске: груз помогает тормозить."""
        def stop(sign):
            """Энергия одного торможения с 300 мм/с за 0,05 с; sign: 1 - подъём, -1 - спуск."""
            p = b.segment_power(sign * 1800, 0, 0.05, {"jm": 1e-4, "jl": 1e-3, "tg": 0.5, "tf": 0.1, "eta_m": 1, "eta_e": 1})
            return -(p[0] + p[1]) / 2 * 0.05
        self.assertLess(stop(1), stop(-1))
        self.assertAlmostEqual(stop(-1) - stop(1), 0.5 * 1800 * 2 * math.pi / 60 * 0.05, places=9)

    def test_friction_and_efficiency(self):
        """Трение и КПД уменьшают отдачу; сильное трение убирает её совсем."""
        base = b.analyse(shuttle(ec_j=0))["e_res"]
        self.assertLess(b.analyse(shuttle(ec_j=0, friction_nm=0.1))["e_res"], base)
        self.assertLess(b.analyse(shuttle(ec_j=0, eta_mech=0.8))["e_res"], base)
        self.assertEqual(b.analyse(shuttle(ec_j=0, friction_nm=50))["events"], [])

    def test_pause_does_not_empty_capacitors(self):
        """Отдача - пауза - отдача: Ec учитывается один раз, потребления между ними нет."""
        events = b.run_cycle([(100, 100), (-100, -100), (0, 0), (-100, -100)], [1, 0.1, 5, 0.1], 10)
        self.assertEqual([round(e["cap"], 6) for e in events], [10, 0])

    def test_no_motoring_no_capacitors(self):
        """При непрерывном спуске конденсаторы полны, вся энергия идёт в резистор."""
        a = b.analyse(lowering())
        self.assertAlmostEqual(a["events"][0]["cap"], 0)


class Verdicts(unittest.TestCase):
    """Проверки, которые обязаны отказать."""

    def test_low_resistance(self):
        """40 Ом для B2 400 Вт: так советует пример B2 с. 39, но минимум по таблице с. 36 - 60 Ом."""
        a = b.analyse(lowering(drive="B2-220", resistor={"type": "external", "r_ohm": 40, "p_w": 600}))
        self.assertEqual(a["code"], 1)
        self.assertFalse(a["checks"][0][0])

    def test_small_power(self):
        """Паспортных 300 Вт мало, хотя средняя 279 Вт меньше: нужна доля 0,5."""
        a = b.analyse(lowering(resistor={"type": "external", "r_ohm": 60, "p_w": 300}))
        self.assertEqual(a["code"], 1)

    def test_no_resistor(self):
        """Без резистора годится, только если всё взяли конденсаторы."""
        self.assertEqual(b.analyse(shuttle(resistor={"type": "none"}))["code"], 1)
        self.assertEqual(b.analyse(shuttle(inertia_ratio=3, resistor={"type": "none"}))["code"], 0)

    def test_peak_fail_and_unknown(self):
        """Пик выше U^2/R при 400 В - отказ; между порогами сети и 400 В - не проверено."""
        ext = {"type": "external", "r_ohm": 100, "p_w": 2000}
        self.assertEqual(b.analyse(lowering(ext_torque_nm=6, resistor={**ext, "p_w": 9000}))["code"], 1)
        a = b.analyse(lowering(ext_torque_nm=1300 / 314.159, resistor={**ext, "p_w": 9000}))
        self.assertEqual(a["code"], 2, b.report(a))

    def test_burst_is_summed(self):
        """10 спусков по 9,4 с через 0,1 с раз в 2 часа: средняя мала, но 92 кДж приходят на 100 Вт почти подряд."""
        segs = []
        for _ in range(10):
            segs += [{"from_rpm": 0, "to_rpm": -3000, "time_s": 0.2}, {"from_rpm": -3000, "to_rpm": -3000, "time_s": 9},
                     {"from_rpm": -3000, "to_rpm": 0, "time_s": 0.2}, {"from_rpm": 0, "to_rpm": 0, "time_s": 0.1}]
        ext = {"type": "external", "r_ohm": 60, "p_w": 100}
        c = lowering(power_kw=0.75, ext_torque_nm=3.3, cycle_s=7200, segments=segs, resistor=ext)
        self.assertEqual(b.analyse(c)["code"], 2)
        one = b.analyse(c)["events"][1]["res"]       # кривая допускает один спуск, но не серию
        self.assertEqual(b.analyse({**c, "resistor": {**ext, "pulse_j": 1.5 * one}})["code"], 1)

    def test_pulse_across_cycle_border(self):
        """Спуск 8 с в конце и 8 с в начале цикла - один импульс; с кривой на полтора таких куска он не проходит."""
        segs = [{"from_rpm": -3000, "to_rpm": -3000, "time_s": 8}, {"from_rpm": -3000, "to_rpm": 0, "time_s": 0.2},
                {"from_rpm": 0, "to_rpm": 0, "time_s": 3000}, {"from_rpm": 0, "to_rpm": -3000, "time_s": 0.2},
                {"from_rpm": -3000, "to_rpm": -3000, "time_s": 8}]
        ext = {"type": "external", "r_ohm": 60, "p_w": 100}
        c = lowering(cycle_s=3016.4, segments=segs, resistor=ext)
        one = max(e["res"] for e in b.analyse(c)["events"])
        self.assertEqual(b.analyse({**c, "resistor": {**ext, "pulse_j": 1.5 * one}})["code"], 1)
        self.assertEqual(b.analyse({**c, "resistor": {**ext, "pulse_j": 2.1 * one}})["code"], 0)

    def test_heat_peak(self):
        """Ручной счёт: 100 Дж, пауза отводит 2 * 10 = 20, ещё 100. Отвод 10 Вт за 1 с импульса вычтен только после него."""
        self.assertAlmostEqual(b.heat_peak([(100, 1), (0, 2), (100, 1), (0, 1000)], 10), 100 - 10 - 20 + 100)
        self.assertEqual(b.heat_peak([(5, 1)], 10), 0)          # длительно допустимая мощность не накапливается

    def test_heat_inside_segment(self):
        """Плавный останов с пиком 1,5 от длительной: средняя за участок ниже длительной, но часть тепла копится."""
        c = lowering(ext_torque_nm=0, motor_j_kgcm2=100, ec_j=0, cycle_s=1000, segments=[
            {"from_rpm": 0, "to_rpm": 3000, "time_s": 100}, {"from_rpm": 3000, "to_rpm": 0, "time_s": 5}])
        p_w = 2 * b.rotor_energy(100, 3000) * 2 / 5 / 1.5      # длительная мощность = пик / 1,5
        a = b.analyse({**c, "resistor": {"type": "external", "r_ohm": 60, "p_w": p_w, "pulse_j": 1}})
        self.assertEqual(a["code"], 1, b.report(a))

    def test_chopper_below_rectified_mains(self):
        """Порог ниже 1,41 * сеть: ключ включён постоянно. Негодная сеть отвергается и когда отдачи нет."""
        ms = {"drive": "MS300-230", "power_kw": 1.5, "mains_v": 253, "motor_j_kgcm2": 50, "cycle_s": 10,
              "segments": [{"from_rpm": 0, "to_rpm": 1500, "time_s": 1}, {"from_rpm": 1500, "to_rpm": 0, "time_s": 1}],
              "resistor": {"type": "external", "r_ohm": 91, "p_w": 200}}
        self.assertEqual(b.analyse(ms)["code"], 0)
        for bad in (dict(chopper_v=350), dict(mains_v=5000), dict(mains_v=265), dict(friction_nm=50, chopper_v=350)):
            with self.subTest(bad=bad), self.assertRaises(b.InputError):
                b.analyse({**ms, **bad})
        del ms["mains_v"]
        with self.assertRaises(b.InputError):
            b.analyse(ms)
        with self.assertRaises(b.InputError):
            b.analyse(shuttle(mains_v=230, chopper_v=300))
        self.assertEqual(b.analyse(shuttle(mains_v=230, chopper_v=380))["code"], 0)

    def test_missing_lowering(self):
        """Ось с грузом только поднимается - спуск забыт; тяжёлый противовес - наоборот. Полный цикл не задет."""
        def axis(signs, cw=0):
            """Ходы 400 мм/с с заданными знаками, ось 40 кг без резистора."""
            segs = []
            for s in signs:
                segs += [{"from_mm_s": 0, "to_mm_s": s * 400, "time_s": 1}, {"from_mm_s": s * 400, "to_mm_s": 0, "time_s": 1}]
            c = shuttle(linear={"mass_kg": 40, "feed_mm_per_rev": 10, "vertical": True, "counterweight_kg": cw},
                        cycle_s=20, segments=segs, resistor={"type": "none"})
            del c["inertia_ratio"]
            return b.analyse(c)
        text = "участок спуска"
        self.assertEqual(axis([1])["code"], 2)
        self.assertTrue(any(s is None and text in t for s, t in axis([-1], 80)["checks"]))
        self.assertFalse(any(text in t for _, t in axis([1, -1])["checks"]))
        self.assertTrue(any("тормоз НЕ проверен" in t for t in axis([1, -1])["notes"]))

    def test_ec_override(self):
        """ec_j больше таблицы - не доказано; в пределах округления (8 против 8,42) и меньше - можно."""
        self.assertEqual(b.analyse(shuttle(ec_j=5000, resistor={"type": "none"}))["code"], 2)
        self.assertEqual(b.analyse(shuttle(ec_j=8))["code"], 0)

    def test_long_pulse_needs_curve(self):
        """Спуск 60 с раз в час: средняя мала, но резистор перегреется - без кривой перегрузки ответа нет."""
        segs = [{"from_rpm": 0, "to_rpm": -3000, "time_s": 1}, {"from_rpm": -3000, "to_rpm": -3000, "time_s": 60},
                {"from_rpm": -3000, "to_rpm": 0, "time_s": 1}]
        ext = {"type": "external", "r_ohm": 60, "p_w": 100}
        self.assertEqual(b.analyse(lowering(cycle_s=3600, segments=segs, resistor=ext))["code"], 2)
        self.assertEqual(b.analyse(lowering(cycle_s=3600, segments=segs, resistor={**ext, "pulse_j": 5000}))["code"], 1)

    def test_ms300(self):
        """MS300: ED 10 % подходит, ED 50 % - не доказано; порог 07-00 выше аварии отвергнут."""
        def cycle(t, **over):
            """Разгон 1 с и торможение 1 с с 1500 об/мин, период t."""
            c = {"drive": "MS300-460", "power_kw": 1.5, "mains_v": 440, "motor_j_kgcm2": 50, "load_j_kgcm2": 50, "cycle_s": t,
                 "segments": [{"from_rpm": 0, "to_rpm": 1500, "time_s": 1}, {"from_rpm": 1500, "to_rpm": 0, "time_s": 1}],
                 "resistor": {"type": "external", "r_ohm": 360, "p_w": 400}}
            return {**c, **over}
        self.assertEqual(b.analyse(cycle(10))["code"], 0)
        self.assertEqual(b.analyse(cycle(2))["code"], 2)
        big = {"type": "external", "r_ohm": 360, "p_w": 600}      # 3 x 200 Вт таблицы: ED больше 10 % закрыт
        self.assertEqual(b.analyse(cycle(4, resistor=big))["code"], 0)
        with self.assertRaises(b.InputError):
            b.analyse(cycle(10, chopper_v=850))

    def test_holding_brake(self):
        """Груз 0,889 Н*м: тормоза 1,2 хватает (1,156), 1,1 - нет."""
        self.assertEqual(b.analyse(lowering(holding_brake_nm=1.2))["code"], 0)
        self.assertEqual(b.analyse(lowering(holding_brake_nm=1.1))["code"], 1)


class BadInput(unittest.TestCase):
    """Неверные данные дают отказ, а не число."""

    def test_rejected(self):
        """Каждое искажение цикла A3 должно вызвать InputError."""
        seg = shuttle()["segments"]
        bad = [dict(motor_j_kgcm2="0,15"), dict(motor_j_kgcm2=float("nan")), dict(motor_j_kgcm2=True),
               dict(motor_j_kgcm2=0.15e-4), dict(motor_j_kgm2=1), dict(load_j_kgcm2=1), dict(power_kw=0.5),
               dict(drive="A4-220"), dict(drive=["A3-220"]), dict(mains_v=400), dict(cycle_s=0.3), dict(segments=[]),
               dict(segments=seg[:1]), dict(segments=[seg[0], seg[2]]), dict(eta_mech=85), dict(friction_nm=-1),
               dict(segments=[{"from_rpm": 1000, "to_rpm": -1000, "time_s": 1}]),
               dict(segments=[{"from_mm_s": 0, "to_mm_s": 0, "time_s": 1}]), dict(resistor=None),
               dict(resistor={"type": "builtin", "r_ohm": 10}), dict(power_kw=5.5),
               dict(linear={"mass_kg": 5, "feed_mm_per_rev": 10}), dict(linear=[1])]
        for over in bad:
            with self.subTest(over=over), self.assertRaises(b.InputError):
                b.analyse(shuttle(**over))

    def test_exit_codes(self):
        """main(): 0 на примере, 2 на битом JSON, повторе ключа, отсутствующем файле и без аргументов."""
        def run(text):
            """Записывает text во временный файл, возвращает код main()."""
            with tempfile.TemporaryDirectory() as d:
                path = os.path.join(d, "c.json")
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
                return b.main([path])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(run(json.dumps(shuttle())), 0)
            self.assertEqual(run("{"), 2)
            self.assertEqual(run('{"drive": "A3-220", "drive": "B2-220"}'), 2)
            self.assertEqual(run("[]"), 2)
            self.assertEqual(b.main(["нет_такого.json"]), 2)
            self.assertEqual(b.main([]), 2)
            self.assertEqual(b.main(["--drives"]), 0)

    def test_template_runs(self):
        """Образец --template считается без ошибок входа и не меняется расчётом."""
        before = copy.deepcopy(b.TEMPLATE)
        b.report(b.analyse(b.TEMPLATE))
        self.assertEqual(before, b.TEMPLATE)


if __name__ == "__main__":
    unittest.main()
