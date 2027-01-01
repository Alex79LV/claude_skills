"""Проверка spice_run.py: схемы с ответом, известным из формулы, и схемы, сломанные нарочно.

Запуск:  python -X utf8 test_spice_run.py      (нужна ngspice.dll из KiCad; около минуты)
Сломанная схема обязана дать код 2 (НЕ ПРОВЕРЕНО) или 1 (FAIL): зелёный итог на ней — ошибка скрипта.
"""
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest

RUN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "spice_run.py")


def run(text, *args, files=None, folder="схема с пробелом"):
    """Пишет схему во временную папку (имя с кириллицей и пробелом) и запускает скрипт: код, вывод, JSON."""
    with tempfile.TemporaryDirectory() as t:
        d = os.path.join(t, folder)
        os.mkdir(d)
        for name, body in (files or {}).items():
            os.makedirs(os.path.dirname(os.path.join(d, name)), exist_ok=True)
            with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                f.write(body)
        p = os.path.join(d, "схема.cir")
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        js = os.path.join(d, "o.json")
        r = subprocess.run([sys.executable, "-X", "utf8", RUN, p, "--json", js, *[a.replace("@", d) for a in args]],
                           capture_output=True, text=True, encoding="utf-8")
        data = None
        if os.path.exists(js):
            with open(js, encoding="utf-8") as f:
                data = json.load(f)
        made = sorted(os.listdir(d))
    return r.returncode, r.stdout + r.stderr, data, made


def row(data, name):
    return next(r for r in data["rows"] if r["name"] == name)


RC = """RC-цепь
V1 in 0 PULSE(0 1 0 1n 1n 1 2)
.param R=1k C=1u
R1 in out {R}
C1 out 0 {C}
.tran 10u 5m
.meas tran t63 WHEN v(out)=0.632120559
*! check t63 0.99m 1.01m постоянная времени
"""


class Known(unittest.TestCase):
    """Ответ известен из формулы."""

    def test_rc(self):
        code, out, d, _ = run(RC, "--refine")
        self.assertEqual(code, 0, out)
        self.assertAlmostEqual(row(d, "t63")["nominal"], 1e-3, delta=2e-6)

    def test_fail(self):
        code, out, _, _ = run(RC.replace("1.01m", "1.0m").replace("0.99m", "0.5m").replace("1.0m", "0.9m"))
        self.assertEqual(code, 1, out)

    def test_corners(self):
        code, out, d, _ = run(RC.replace("0.99m", "0.8m").replace("1.01m", "1.2m") + "*! tol R 5\n*! tol C 10\n", "--corners")
        self.assertEqual(code, 0, out)
        self.assertAlmostEqual(row(d, "t63")["min"][0], 0.95 * 0.9e-3, delta=3e-6)
        self.assertAlmostEqual(row(d, "t63")["max"][0], 1.05 * 1.1e-3, delta=3e-6)
        self.assertEqual(d["runs"], 5)

    def test_corner_fails_nominal_passes(self):
        code, out, _, _ = run(RC + "*! tol R 5\n", "--corners")
        self.assertEqual(code, 1, out)

    def test_many_corners(self):
        """8 параметров: сумма резисторов; худший случай строится по чувствительности."""
        r = "\n".join(f"R{i} n{i} {'n%d' % (i + 1) if i < 8 else '0'} {{P{i}}}" for i in range(1, 9))
        p = ".param " + " ".join(f"P{i}=1k" for i in range(1, 9))
        t = "\n".join(f"*! tol P{i} 10" for i in range(1, 9))
        code, out, d, _ = run(f"ряд\nI1 0 n1 1m\n{p}\n{r}\n.op\n*! let op v v(n1)\n*! check v 7.1 8.9\n{t}\n", "--corners")
        self.assertEqual(code, 0, out)
        self.assertAlmostEqual(row(d, "v")["min"][0], 7.2, places=3)
        self.assertAlmostEqual(row(d, "v")["max"][0], 8.8, places=3)

    def test_mc_repeatable(self):
        t = RC.replace("0.99m", "0.9m").replace("1.01m", "1.1m") + "*! tol R 5\n"
        a, b = run(t, "--mc", "10")[2], run(t, "--mc", "10")[2]
        self.assertEqual(a, b)
        self.assertNotEqual(row(a, "t63")["min"][0], row(a, "t63")["max"][0])

    def test_two_analyses(self):
        """Два анализа в файле: сам ngspice здесь молча теряет измерение .ac."""
        code, out, d, _ = run("""два анализа
V1 in 0 DC 1 AC 1
R1 in out 1k
C1 out 0 159.154943n
.op
.ac dec 100 1 1meg
.tran 1u 1m
.meas ac fc WHEN vdb(out)=-3.0103
.meas tran v1 FIND v(out) AT=1m
*! let op vop v(out)
*! check fc 990 1010
*! check v1 0.999 1.001
*! check vop 0.999 1.001
""")
        self.assertEqual(code, 0, out)

    def test_temp(self):
        code, out, d, _ = run("""диод по температуре
I1 0 a 1m
D1 a 0 DM
.model DM D(Is=1e-14)
.op
*! let op vf v(a)
*! check vf 0.4 0.8
*! temp -20 25 85
""")
        self.assertEqual(code, 0, out)
        self.assertEqual(d["runs"], 3)
        # прямое напряжение падает с нагревом: наибольшее — на холоде
        self.assertEqual(row(d, "vf")["max"][1]["temp"], -20)
        vt = 1.380649e-23 * 298.15 / 1.602176634e-19
        self.assertAlmostEqual(row(d, "vf")["min"][0], 0.55, delta=0.06)
        self.assertGreater(row(d, "vf")["max"][0], vt * math.log(1e-3 / 1e-14))

    def test_include_relative(self):
        """Подключённый файл ищется от папки схемы, путь с кириллицей и пробелом."""
        code, out, _, _ = run("""подключение
V1 in 0 10
.include "models/div.lib"
X1 in out DIV
.op
*! let op v v(out)
*! check v 4.99 5.01
""", files={"models/div.lib": "* lib\n.subckt DIV a b\nR1 a b 1k\nR2 b 0 1k\n.ends\n"})
        self.assertEqual(code, 0, out)

    def test_poly(self):
        """POLY в моделях операционных усилителей требует модуля spice2poly — он подключён."""
        code, out, _, _ = run("""poly
V1 a 0 1
V2 b 0 2
E1 out 0 POLY(2) a 0 b 0 0 2 3
R1 out 0 1k
.op
*! let op v v(out)
*! check v 7.99 8.01
""")
        self.assertEqual(code, 0, out)

    def test_kicad_netlist(self):
        """Схема из экспорта KiCad, пределы — в своём файле; разброс по имени элемента; имена цепей с «/»."""
        net = (".title KiCad schematic\n.tran 1m 5m\nR1 /in /out 1k\nR2 /out GND 1k\nV1 /in GND DC 10\n.end\n")
        code, out, d, _ = run("""пределы
*! netlist net.cir
.op
*! let op v v("/out")
*! check v 4.2 5.8
.tran 1u 1m
.meas tran va AVG v("/out") FROM=0 TO=1m
.meas tran vb AVG v(/out) FROM=0 TO=1m
*! let tran vc v(/out)
*! check va 4.2 5.8
*! check vb 4.2 5.8
*! check vc 4.2 5.8
*! tol R1 5
*! tol r2 5
*! range V1 9 11
""", "--corners", files={"net.cir": net})
        self.assertEqual(code, 0, out)
        self.assertEqual(d["runs"], 9)
        self.assertAlmostEqual(row(d, "v")["max"][0], 11 * 1.05 / 2.0, delta=0.01)

    def test_plot_csv(self):
        code, out, _, made = run(RC, "--csv", "@/a.csv", "--plot", "@/g.svg", "v(out)", "i(v1)")
        self.assertEqual(code, 0, out)
        self.assertIn("a.csv", made)
        self.assertIn("g.svg", made)

    def test_continuation_and_case(self):
        code, out, _, _ = run("""продолжение
v1 IN 0
* комментарий между
+ DC 10
R1 in OUT 1K ; верхний
R2 out 0 1k $ нижний
.OP
*! let op V v(out)
*! check v 4.99 5.01
.END
мусор после .end
""")
        self.assertEqual(code, 0, out)


class Examples(unittest.TestCase):
    """Образцы навыка обязаны проходить: номинал, углы и сходимость."""

    def test_examples(self):
        d = os.path.join(os.path.dirname(os.path.dirname(RUN)), "examples")
        names = [n for n in os.listdir(d) if n.endswith(".cir")]
        self.assertGreaterEqual(len(names), 4)
        for n in names:
            with self.subTest(n):
                r = subprocess.run([sys.executable, "-X", "utf8", RUN, os.path.join(d, n), "--corners", "--refine"],
                                   capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class Broken(unittest.TestCase):
    """Сломано нарочно: зелёного итога быть не должно."""

    def bad(self, text, want=2, *args, **kw):
        code, out, _, _ = run(text, *args, **kw)
        self.assertEqual(code, want, out)
        self.assertNotIn("ИТОГ: PASS", out)
        return out

    def test_measure_never(self):
        self.bad(RC.replace("0.632120559", "5"))

    def test_no_model(self):
        self.bad("нет модели\nV1 in 0 5\nD1 in out NOSUCH\nR1 out 0 1k\n.op\n*! let op v v(out)\n*! check v 0 5\n")

    def test_floating(self):
        self.bad("узел висит\nV1 in 0 5\nC1 in a 1u\nC2 a 0 1u\n.op\n*! let op v v(in)\n*! check v 4 6\n")

    def test_no_checks(self):
        self.bad("без проверок\nV1 in 0 5\nR1 in 0 1k\n.op\n*! let op v v(in)\n")

    def test_title_eaten(self):
        self.assertIn("заголов", self.bad("V1 in 0 5\nR1 in 0 1k\n.op\n*! let op v v(in)\n*! check v 4 6\n"))

    def test_missing_include(self):
        self.bad("нет файла\nV1 in 0 5\nR1 in 0 1k\n.include nofile.lib\n.op\n*! let op v v(in)\n*! check v 4 6\n")

    def test_bad_vector(self):
        self.bad("нет узла\nV1 in 0 5\nR1 in 0 1k\n.op\n*! let op v v(ouut)\n*! check v 0 6\n")

    def test_check_without_measure(self):
        self.bad("опечатка\nV1 in 0 5\nR1 in 0 1k\n.op\n*! let op v v(in)\n*! check vv 4 6\n")

    def test_undefined_param(self):
        self.bad("нет параметра\nV1 in 0 5\nR1 in 0 {RX}\n.op\n*! let op v v(in)\n*! check v 4 6\n")

    def test_unknown_subckt(self):
        self.bad("нет подсхемы\nV1 in 0 5\nX1 in 0 NOSUB\n.op\n*! let op v v(in)\n*! check v 4 6\n")

    def test_tran_abort(self):
        """Анализ оборван: измерение до обрыва есть, но верить ему нельзя."""
        # C·dv/dt = k·v²: решение v = 1/(1 - t/1мс) уходит в бесконечность при 1 мс, до 2 мс расчёт дойти не может
        self.bad("обрыв\nC1 b 0 1u IC=1\nB1 0 b I=1m*v(b)*v(b)\n.tran 1u 2m UIC\n"
                 ".meas tran v FIND v(b) AT=0.5m\n*! check v 1.9 2.1\n")

    def test_cyrillic_value(self):
        self.bad("кириллица\nV1 in 0 5\nR1 in 0 1к\n.op\n*! let op v v(in)\n*! check v 4 6\n")

    def test_control(self):
        self.bad("control\nV1 in 0 5\nR1 in 0 1k\n.control\nop\n.endc\n")

    def test_rkm(self):
        self.bad("4k7\nV1 in 0 5\nR1 in 0 4k7\n.op\n*! let op v v(in)\n*! check v 4 6\n")

    def test_milli_warning(self):
        code, out, _, _ = run("милли\nV1 in 0 5\nR1 in 0 1M\n.op\n*! let op v v(in)\n*! check v 4 6\n")
        self.assertIn("МИЛЛИ", out)

    def test_step_refused(self):
        self.bad("step\nV1 in 0 5\nR1 in 0 1k\n.step param x 1 2 1\n.op\n*! let op v v(in)\n*! check v 4 6\n")

    def test_coarse_step(self):
        """Крупный шаг искажает ответ: --refine обязан это показать."""
        # Контур с добротностью 100 на резонансе: крупный шаг сдвигает частоту численного контура, амплитуда врёт
        t = ("LC с крупным шагом\nV1 in 0 SIN(0 1 15915.494)\nR1 in out 0.01\nL1 out x 10u\nC1 x 0 10u\n"
             ".tran 10u 10m 0 10u\n.meas tran vmax MAX v(x) FROM=8m TO=10m\n*! check vmax 0 1000\n")
        self.bad(t, 2, "--refine")

    def test_timeout(self):
        self.bad("долго\nV1 in 0 SIN(0 1 1meg)\nR1 in out 1k\nC1 out 0 1n\n.tran 1n 1 0 1n\n.meas tran v MAX v(out)\n"
                 "*! check v 0 2\n", 2, "--timeout", "4")


if __name__ == "__main__":
    unittest.main()
