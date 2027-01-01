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
        self.assertGreaterEqual(len(names), 5)
        for n in names:
            with self.subTest(n):
                r = subprocess.run([sys.executable, "-X", "utf8", RUN, os.path.join(d, n), "--corners", "--refine"],
                                   capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class Found(unittest.TestCase):
    """Схемы, на которых прежняя версия давала зелёный итог при ошибке (находки независимой проверки)."""

    def code(self, text, want, *args, has="", **kw):
        code, out, d, _ = run(text, *args, **kw)
        self.assertEqual(code, want, out)
        if has:
            self.assertIn(has, out)
        return out, d

    def test_dollar_in_continuation(self):
        for c in ("$ ideality", "$ideality", ",$ x", "// x", "; x", "$"):
            with self.subTest(c):
                self.code(f"t\nV1 in 0 DC 50\nR1 in k 1k\nD1 0 k DZ\n.model DZ D(Is=1e-14\n+ N=1 {c}\n+ BV=12 IBV=1m)\n"
                          ".op\n*! let op vk v(k)\n*! check vk 45 55\n", 1)
        self.code("t\nV1 in 0 $supply\n+ DC 5\nR1 in 0 1k\n.op\n*! let op v v(in)\n*! check v 4.9 5.1\n", 0)

    def test_window_outside(self):
        deck = ("t\nV1 a 0 PWL(0 0 50u 100 100u 0)\nR1 a 0 1k\n.param t1=200u\n.tran 1u 100u\n"
                ".meas tran v {} v(a) {}\n*! check v - 200\n")
        for f in ("MAX", "MIN", "PP", "AVG"):
            for w in ("FROM=200u TO=300u", "FROM=50u TO=300u", "FROM=90u TO=10u", "FROM={t1} TO='2*t1'"):
                with self.subTest(f + w):
                    self.code(deck.format(f, w), 2, has="окно")
        self.code(deck.format("MAX", "FROM=0 TO=100u"), 0)
        self.code(deck.format("MAX", "FROM={t1/10} TO='t1/2'"), 0)
        self.code("t\nV1 a 0 0\nR1 a 0 1\n.dc V1 5 0 -0.1\n.meas dc m MAX v(a) FROM=1 TO=3\n*! check m 2.9 3.1\n", 0)
        self.code("t\nV1 a 0 AC 1\nR1 a 0 1\n.ac dec 10 1 1k\n.meas ac m MAX vm(a) FROM=2k TO=3k\n*! check m - 2\n", 2)

    def test_idle_tolerance(self):
        """Разброс, который ни на что не действует, — не проверка."""
        core = "t\nV1 in 0 5\nR1 in out 1k\nR2 out 0 {rl}\n%s.op\n*! tol rl 50\n*! let op v v(out)\n*! check v 2.4 2.6\n"
        self.code(core % ".param rl=1k\n", 1, "--corners")
        self.code(core % ".param rl=1k\n.include p.inc\n", 2, "--corners", files={"p.inc": ".param rl=1k\n"}, has="не изменил")
        self.code(core % ".param rl=1k\n.include p.inc\n", 2, "--mc", "3", files={"p.inc": ".param rl=1k\n"}, has="не изменил")
        out, d = self.code(core % ".param rl=3k\n.param rl=1k\n", 1, "--corners")     # действует последний .param
        self.assertAlmostEqual(row(d, "v")["max"][0], 3.0, places=3)

    def test_source_with_pulse(self):
        self.code("t\nV1 in 0 DC 12 PULSE(0 12 0 1u 1u 1m 2m)\nR1 in 0 1k\n.tran 1u 1m\n.meas tran m MAX v(in)\n"
                  "*! tol V1 20\n*! check m 11.9 12.1\n", 2, "--corners", has="PULSE")
        self.code("t\nV1 in 0 0\nR1 in 0 1k\n.dc V1 0 5 1\n.meas dc m MAX v(in)\n*! range V1 0 1\n*! check m 4 6\n", 2, "--corners")

    def test_temp_card(self):
        r = "t\n%sI1 0 a 1m\nR1 a 0 1k tc1=0.01\n.op\n*! let op v v(a)\n*! check v 0 5\n*! temp -40 27 127\n"
        _, d = self.code(r % ".temp 100\n", 0, "--refine")
        self.assertAlmostEqual(row(d, "v")["nominal"], 1.0, places=4)        # номинал — ближайшая к 27 °C
        self.assertAlmostEqual(row(d, "v")["max"][0], 2.0, places=4)
        self.code(r % ".include t.inc\n", 2, files={"t.inc": ".temp 100\n"}, has="вместо")

    def test_units(self):
        v = "t\nV1 in 0 10\nR1 in 0 10\n%s.op\n*! let op i -i(v1)\n*! check i %s -\n"
        for x in ("2A", "1M", "5MHz", "2Amp", "1F"):
            with self.subTest(x):
                self.code(v % ("", x), 2, has="прочтёт")
        self.code(v % ("", "500mA"), 0)
        self.code(v % ("I1 in 0 2A\n", "0.5"), 2, has="АТТО")
        self.code(v % (".param x=2A\n", "0.5"), 2, has="АТТО")
        self.code(v % ("I1 in 0 DC 500mA\n", "1.4"), 0)
        self.code(v % (".param rb=1M\n", "0.5"), 0, has="МИЛЛИ")
        self.code(v % ("V2 b 0 4k7\nR9 b 0 1k\n", "0.5"), 2)

    def test_title(self):
        rest = "V1 in 0 5\nR1 in out 1k\nR3 out 0 9k\n.model DX D\n.param r=1k\n.op\n*! let op v v(out)\n*! check v 0 9\n"
        for t in ("D1 0 out DX", "R2 out 0 {r}", "X1 in out div", "B1 out 0 I=v(out)/1000", "R2 out 0", "V9 q 0 5"):
            with self.subTest(t):
                self.code(t + "\n" + rest, 2, has="заголов")
        for t in ("Buck converter from 24 V", "T1 relay driver test", "LM358 low pass filter", "R1 R2 divider test",
                  "Undefined load test", "Ключ с реле 24 В"):
            with self.subTest(t):
                self.code(t + "\n" + rest, 0)
        self.code("t\n*! netlist n.cir\n.op\n*! let op v v(b)\n*! check v - 9\n", 2, has="заголов",
                  files={"n.cir": "V1 a 0 DC 10\nR1 a b 1k\nR2 b 0 1k\n.end\n"})

    def test_lost_directives(self):
        b = "t\nV1 in 0 5\nR1 in 0 1k\n.op\n*! let op v v(in)\n*! check v 4 6\n"
        self.code(b + ".end\n*! check v 1 2\n", 2, has="после .end")
        self.code(b + "* ! check i 0 1\n", 2, has="слитно")
        self.code(b + "* check the datasheet\n* temp range -40..85\n", 0)
        self.code("t\n*! netlist n.cir\n.op\n*! let op v v(a)\n*! check v - 99\n", 2, has="не читаются",
                  files={"n.cir": ".title k\nV1 a 0 DC 10\nR1 a 0 1k\n*! check v 0 1\n.end\n"})
        self.code(b + "*! compat ltspise\n", 2, has="режима нет")
        self.code(b + "*! tol R1 5\n*! tol R1 1\n", 2, has="дважды")

    def test_ignored_by_engine(self):
        t = "t\nV1 in 0 0\nR1 in out 1k\nC1 out 0 1u %s\n%s.tran 1u 1m\n.meas tran m MAX v(out)\n*! check m - 1\n"
        self.code(t % ("", ".ic v(ouut)=3\n"), 2, has="non-existent")
        self.code(t % ("IC=5", ""), 0, has="без UIC")
        d = "t\nV1 in 0 10\nR1 in out 1k\n%s\n.op\n*! let op v v(out)\n*! check v 1 11\n"
        for x in ("R2 out 0", "C1 out 0", "L1 out 0", "V2 out 0"):
            with self.subTest(x):
                self.code(d % x, 2, has="нет номинала")
        self.code(d % "R2 oout 0 1k", 0, has="один раз")
        s = ".subckt div a b rtop=1k\nR1 a b {rtop}\nR2 b 0 1k\n.ends"
        self.code(d % (s + "\nX1 in out div rtpo=9k"), 2, has="нет параметра")
        self.code(d % (s + "\nX1 in out div rtop = 9k m=2"), 0)
        self.code(d % (s + "\n" + s.replace("1k\n.ends", "9k\n.ends") + "\nX1 in out div"), 2, has="по-разному")
        self.code(d % (s + "\n" + s + "\nX1 in out div"), 0)
        self.code(d % "R2 out 0 1k\n.options tmep=125", 0, has="неизвестная опция")
        self.code(d % "R2 out 0 1k\n.options reltol=1e-4 temp=50 noacct", 0)

    def test_cyrillic(self):
        n = ".title k\nV1 /Вход 0 DC 10\nR1 /Вход /mid %s\nR2 /mid 0 10k\n.end\n"
        b = "t\n*! netlist n.cir\n.op\n*! let op v v(/mid)\n*! check v 4 6\n"
        self.code(b, 0, files={"n.cir": n % "10k"})
        self.code(b.replace("4 6", "9 11"), 0, files={"n.cir": n % "10µ"})
        for x in ("10к", "10 кОм", "4К7"):
            with self.subTest(x):
                self.code(b, 2, files={"n.cir": n % x}, has="не-латинская")
        i = "t\nV1 in 0 5\nR1 in out 1k\n.include a.lib\n.op\n*! let op v v(out)\n*! check v 2 3\n"
        self.code(i, 2, files={"a.lib": "* резистор\nR2 out 0 1к\n"}, has="не-латинская")
        self.code(i, 0, files={"a.lib": "* резистор 1к\nR2 out 0 1k ; 1 кОм\n"})

    def test_kicad_control(self):
        n = ".title k\n.control\nversion\n.endc\nV1 a 0 DC 10\nR1 a 0 1k\n.end\n"
        b = "t\n*! netlist n.cir\n.op\n*! let op v v(a)\n*! check v 9 11\n"
        self.code(b, 0, files={"n.cir": n}, has="version")
        self.code(b, 2, files={"n.cir": n.replace(".endc\n", "")})

    def test_many_params(self):
        """Немонотонное влияние и знак, который меняется с температурой."""
        p = ".param " + " ".join(f"p{i}=1" for i in range(3, 10)) + "\n"
        t = "".join(f"*! tol p{i} 1\n" for i in range(3, 10))
        s = "+".join("{p%d}" % i for i in range(3, 10))
        self.code("t\n.param a=1 b=1\n" + p + "B1 out 0 V=100*({a}-{b})*({a}-{b})+0.001*(" + s + ")\nR1 out 0 1k\n.op\n"
                  "*! let op v v(out)\n*! check v - 2\n*! tol a 10\n*! tol b 10\n" + t, 1, "--corners")
        _, d = self.code("t\n.param x=1\n" + p + "B1 a 0 V={10+(temper-50)*{x}*0.1+" + s + "}\nR1 a 0 1k\n.op\n"
                         "*! let op v v(a)\n*! check v 7 50\n*! tol x 50\n" + t.replace(" 1\n", " 50\n") + "*! temp 0 100\n",
                         1, "--corners")
        self.assertAlmostEqual(row(d, "v")["min"][0], 10 - 7.5 + 3.5, places=3)

    def test_refine_grid(self):
        """Сетка .dc и .ac тоже проверяется, в том числе узкий пик между точками."""
        self.code("t\nV1 in 0 0\nR1 in z 1k\nD1 0 z DZ\n.model DZ D(Is=1e-14 N=1 BV=12 IBV=5m Rs=5)\n.dc V1 0 30 5\n"
                  ".meas dc v FIND v(z) AT=12\n*! check v - 12.5\n", 2, "--refine", has="НЕ СОШЛОСЬ")
        lc = ("t\nV1 in 0 AC 1\nR1 in a 0.002\nL1 a o 10u\nC1 o e 100u\nR2 e 0 0.003\n.ac dec %d 1k 100k\n"
              ".meas ac pk MAX vdb(o)\n*! check pk - 40\n")
        self.code(lc % 10, 2, "--refine", has="НЕ СОШЛОСЬ")
        self.code(lc % 3000, 0, "--refine")

    def test_measure_forms(self):
        t = "t\nV1 a 0 5\nR1 a b 1k\nR2 b 0 1k\n.tran 1u 1m\n.meas tran d AVG %s FROM=0 TO=1m\n*! check d 2.4 2.6\n"
        for x in ("v(a,b)", "par('v(a)-v(b)')", 'v("b")'):
            with self.subTest(x):
                self.code(t % x, 0)
        self.code(t % "@r1[i]", 2, has=".save")
        rc = "t\nV1 in 0 AC 1\nR1 in out 1k\nC1 out 0 159.155n\n.ac dec 100 10 100k\n.meas ac k FIND %s AT=1k\n*! check k 0.4 0.8\n"
        self.code(rc % "v(out)", 0, has="действительная")
        self.code(rc % "v(in,out)", 2, has="Ed d 0")
        self.code(rc % "vm(out)", 0)
        k = "t\n*! netlist n.cir\n.tran 1u 1m\n*! let tran h v(/in,Net-_R1-Pad2_)\n*! check h 2.4 2.6\n"
        self.code(k, 0, files={"n.cir": ".title k\nV1 /in 0 DC 5\nR1 /in Net-_R1-Pad2_ 1k\nR2 Net-_R1-Pad2_ 0 1k\n.end\n"})

    def test_notes(self):
        self.code("t\nV1 a 0 PULSE(0 1 0 0 0 5u 10u)\nR1 a 0 1k\n.tran 1u 200u 0 10n\n.meas tran d AVG v(a) FROM=100u TO=200u\n"
                  "*! check d 0 1\n", 0, has="фронт PULSE")
        self.code("t\nV1 a 0 PULSE(1 0 2u 1u 1u 1 2)\nV2 b 0 PULSE(1 0 1u 1u 1u 1 2)\nR1 a 0 1k\nR2 b 0 1k\n.tran 10n 10u\n"
                  ".meas tran d TRIG v(a) VAL=0.5 FALL=1 TARG v(b) VAL=0.5 FALL=1\n*! check d - 1m\n", 0, has="отрицательное")

    def test_errors_are_2(self):
        b = "t\nV1 a 0 10 AC 1\nR1 a 0 1k\n%s\n*! check v 9 11\n"
        self.code(b % "*!netlist x.cir\n.op\n*! let op v v(a)", 2)
        self.code(b % ".tran 1u ts\n.param ts=1m\n.meas tran v MAX v(a)", 2, "--refine")
        self.code(b % ".tran 1m\n.meas tran v MAX v(a)", 2, "--refine")
        self.code(b.replace("9 11", "0 2") % ".ac lin 11 0 1k\n.meas ac v MAX vm(a)", 0, "--plot", "@/a.svg", "vdb(a)")
        self.assertEqual(run(b % ".op\n*! let op v v(a)", "--mc", "-5")[0], 2)

    def test_json_not_stale(self):
        with tempfile.TemporaryDirectory() as d:
            js, p = os.path.join(d, "o.json"), os.path.join(d, "a.cir")
            good = "t\nV1 a 0 10\nR1 a 0 1k\n.op\n*! let op v v(a)\n*! check v 9 11\n"
            for text, want in ((good, "PASS"), (good.replace("check v", "check vv"), "НЕ ПРОВЕРЕНО")):
                with open(p, "w", encoding="utf-8") as f:
                    f.write(text)
                subprocess.run([sys.executable, "-X", "utf8", RUN, p, "--json", js], capture_output=True)
                with open(js, encoding="utf-8") as f:
                    self.assertEqual(json.load(f)["verdict"], want)

    def test_reltol_only_tighter(self):
        out, _ = self.code(RC + ".options reltol=1e-6\n", 0, "--refine")
        self.assertIn("reltol 1e-07", out)

    def test_vendor_rating(self):
        self.code("t\nI1 0 a 1m\nD1 a 0 DX\n.model DX D(Is=1e-14 Iave=1 Vpk=100 mfg=OnSemi type=silicon)\n.op\n"
                  "*! let op v v(a)\n*! check v 0.5 0.8\n*! compat ltpsa\n", 0, has="iave")


class Found2(unittest.TestCase):
    """Находки второго круга независимой проверки."""
    code = Found.code
    DIV = "t\nV1 in 0 10\nR1 in out 1k\n%s\n.op\n*! let op v v(out)\n*! check v %s\n"
    PWL = ("t\nV1 a 0 PWL(0 0 10u 0 11u 5 20u 5 21u 0 100u 0 101u 5 180u 5 181u 0 300u 0)\nR1 a b 1k\nR2 b 0 1k\n.tran 1u 300u\n"
           ".meas tran m %s\n*! check m - 1\n")

    def test_decimal_comma(self):
        for x in ("R2 out 0 4,7k", "R2 out 0 4,7", "R2 out 0 R=4,7k", "C2 out 0 4,7u", "I2 out 0 DC 4,5"):
            with self.subTest(x):
                self.code(self.DIV % (x, "0 11"), 2, has="запятая")
        self.code("t\nV1 a 0 PULSE(0 4,7 0 1u 1u 1 2)\nR1 a 0 1\n.tran 1u 1m\n.meas tran m MAX v(a)\n*! check m - 9\n", 0, has="разделитель")

    def test_silent_measures(self):
        self.code(self.PWL % "MIN v(a) TD=120u TO=170u", 2, has="TD=")
        self.code(self.PWL % "MAX v(a,b)*3", 2, has="отбрасывает")
        self.code(self.PWL % "MAX par('v(a)')*3", 2, has="отбрасывает")
        for f in ("MAX", "AVG", "PP"):
            self.code(self.PWL % f"{f} v(a) FROM=15.1u TO=15.4u", 2, has="точек")
        self.code(self.PWL % "MAX v(a) FROM=13u TO=19u", 1)
        self.code("t\nV1 a 0 0\nR1 a 0 1\n.dc V1 0 30 5\n.meas dc m MAX v(a) FROM=21 TO=24\n*! check m - 5\n", 2, has="точек")
        dc2 = "t\nV1 a 0 0\nV2 b 0 0\nR1 a o 1k\nR2 o b 1k\n.dc V1 0 10 1 V2 0 10 5\n.meas dc m %s\n*! check m - 11\n"
        self.code(dc2 % "FIND v(o) AT=10", 2, has="первой кривой")
        self.code(dc2 % "MAX v(o)", 0)

    def test_lib_section(self):
        lib = ".lib TT\nR2 out 0 %s\n.endl\n.lib FF\nR2 out 0 1к\n.endl\n"
        self.code(self.DIV % (".lib i.lib TT", "4.9 5.1"), 0, files={"i.lib": lib % "1k"})
        self.code(self.DIV % (".lib i.lib TT", "0 11"), 2, files={"i.lib": lib % "10к"}, has="не-латинская")
        x = ".lib TT\n.subckt s a rl=1k\nR2 a 0 {rl}\n.ends\n.endl\n"
        self.code(self.DIV % (".lib x.lib 'tt'\nX1 out s rll=9k", "0 11"), 2, files={"x.lib": x}, has="нет параметра")
        self.code(self.DIV % (".lib x.lib TT\nX1 out s\n.subckt s a rl=5k\nR2 a 0 {rl}\n.ends", "0 11"), 2, files={"x.lib": x})

    def test_numbers_everywhere(self):
        for x in (".subckt s a\nR2 a 0 4k7\n.ends\nX1 out s", "I1 0 out {2A}", "I1 0 out DC=2A", "B1 0 out I=2A", "I1 out 0 5 m"):
            with self.subTest(x):
                self.code(self.DIV % (x, "0 11"), 2)
        self.code(self.DIV % (".include j.inc", "0 11"), 2, files={"j.inc": "R2 out 0 4k7\n"})
        self.code(self.DIV % (".include j.inc", "0 11"), 2, files={"j.inc": "R2 out 0 1k\n*! check v 0 1\n"})
        self.code(self.DIV % (".subckt s a\nR2 a 0 1M\n.ends\nX1 out s", "0 11"), 0, has="МИЛЛИ")
        self.code(self.DIV % (".subckt s a\nC2 a 0 10a\nR2 a 0 1k\n.ends\nX1 out s", "0 11"), 0)
        self.code(self.DIV % ("I1 out 0 1m m = 2\nV5 2A 0 1\nB1 q 0 V=v(2A)\nR9 q 0 1k", "7.9 8.1"), 0)
        # в режиме LTspice запись 4k7 читается верно
        self.code(self.DIV % ("R2 out 0 4k7\n*! compat ltpsa", "8.2 8.3"), 0)
        self.code("t\nI1 0 o PULSE(0 2A 1u 1u 1u 1m 2m)\nR1 o 0 10\n.tran 1u 100u\n.meas tran m MAX v(o)\n*! check m - 24\n", 2, has="АТТО")

    def test_param_formula(self):
        self.code(self.DIV % (".param rl=1k + 5k\nR2 out 0 {rl}\n*! tol rl 50", "0 8.7"), 2, "--corners", has="формулой")
        self.code(self.DIV % (".param rl=1k f(x)={x*2} q=3\nR2 out 0 {rl}\n*! tol rl 50", "0 8.7"), 0, "--corners")
        self.code(self.DIV % ("R2 out 0 R = 1k\n*! tol R2 50\n*! tol V1 10\n", "2 7"), 0, "--corners")

    def test_sign_depends(self):
        """Больше 8 параметров, знак влияния усиления зависит от знака смещения."""
        p = " ".join(f"p{i}=1" for i in range(3, 10))
        s = "+".join("{p%d}" % i for i in range(3, 10))
        t = "".join(f"*! tol p{i} 1\n" for i in range(3, 10))
        _, d = self.code(f"t\n.param vos=0.1m g=100 {p}\nB1 out 0 V={{g}}*{{vos}}+0.00001*({s}-7)\nR1 out 0 1k\n.op\n"
                         f"*! let op v v(out)\n*! check v -0.55 0.65\n*! range vos -5m 5m\n*! tol g 20\n{t}", 1, "--corners",
                         has="может быть не самым плохим")
        self.assertAlmostEqual(row(d, "v")["min"][0], -0.6, places=3)

    def test_sweep(self):
        """Худшее внутри диапазона: углы и случайные наборы его не находят, sweep находит."""
        b = ("t\n.param x=0.2 k=1\nB1 a 0 V={k}*(1-({x}-0.5)*({x}-0.5)*4)\nR1 a 0 1k\n.op\n*! let op v v(a)\n*! check v -1 1.09\n"
             "*! tol k 10\n*! %s x 0 1%s\n")
        self.code(b % ("range", ""), 0, "--corners")
        self.code(b % ("range", ""), 0, "--mc", "20", has="sweep")
        _, d = self.code(b % ("sweep", " 11"), 1, "--corners")
        self.assertAlmostEqual(row(d, "v")["max"][0], 1.1, places=6)
        self.code(b % ("sweep", " 11"), 2, "--mc", "5")

    def test_analysis_notes(self):
        self.code("t\nV1 in 0 5\nR1 in out 1k\nC1 out 0 1u\n.ac dec 10 10 100k\n.meas ac m FIND vm(out) AT=10k\n*! check m - 0.1\n", 2, has="AC 1")
        self.code("t\nV1 in 0 AC\nR1 in out 1k\nC1 out 0 1u\n.ac dec 10 10 100k\n.meas ac m FIND vm(out) AT=10k\n*! check m - 0.1\n", 0)
        self.code("t\nV1 a 0 0\nR1 a 0 1k\n.dc V1 0 30 7\n.meas dc m MAX v(a)\n*! check m - 31\n", 0, has="не попадает в конец")
        self.code("t\n.param ts=10m\nV1 in 0 PULSE(0 5 0 1u 1u 1 2)\nR1 in out 1k\nC1 out 0 1u\n.options autostop\n.tran 10u {ts}\n"
                  ".meas tran t WHEN v(out)=2.5 RISE=1\n*! check t 0 1m\n", 2, has="дошёл только")
        self.code("t\nI1 0 a 0\nR1 a 0 1k\nC1 a 0 1u\n.ic v(a)=3\n.op\n*! let op x v(a)\n*! check x - 9\n", 0, has=".nodeset")

    def test_russian_names(self):
        """Русские имена цепей одной длины ngspice сливает в одну."""
        t = ("t\nV1 вход 0 DC 10\nR1 вход база 9k\nR2 база 0 1k\nC1 база 0 1n\nRнагр база 0 1MEG\n.tran 10u 1m\n"
             ".meas tran ub FIND v(база) AT=0.5m\n.meas tran ud FIND v(вход,база) AT=0.5m\n*! let tran ul v(вход)\n"
             "*! check ub 0.9 1.1\n*! check ud 8.9 9.1\n*! check ul 9.9 10.1\n")
        out, _ = self.code(t, 0, "--plot", "@/a.svg", "v(база)", "--csv", "@/a.csv")
        for x in ("10kΩ", "10kОм", "10000Ом"):
            with self.subTest(x):
                self.code(f"t\nV1 Uвх 0 5\nR1 Uвх Uвых {x}\nR2 Uвых 0 10k\n.op\n*! let op v v(Uвых)\n*! check v 2.4 2.6\n", 0)
        self.code("t\nV1 in 0 5\nR1 in Сin 1k\nR2 Сin 0 1k\n.op\n*! let op v v(in)\n*! check v 4 6\n", 2, has="выглядит как латинская")
        self.code("t\nV1 in 0 5\nR1 in 0 1k\n.op\n*! let op ток i(V1)\n*! check ток -1 1\n", 2, has="имя измерения")

    def test_error_named_net(self):
        self.code("t\nV1 a 0 5\nR1 a error 1k\nR2 error 0 1k\n.tran 10u 1m\n.meas tran error_v FIND v(error) AT=0.5m\n*! check error_v 2.4 2.6\n", 0)

    def test_refine_near_zero(self):
        self.code("t\nV1 a 0 SIN(0 10 1k)\nL1 a b 10m\nR1 b 0 10\n.tran 5u 50m 0 5u\n.meas tran i AVG i(L1) FROM=40m TO=50m\n"
                  "*! check i -10m 10m\n", 0, "--refine")

    def test_titles(self):
        r = "V1 in 0 5\nR1 in out 1k\nR2 out 0 1k\n.op\n*! let op v v(out)\n*! check v 2.4 2.6\n"
        self.code("Filter in out\n" + r, 0)
        for x in ("Vcc in 0 5", "Rload out 0 {1k}", "Vcc in 0 dc 5"):
            with self.subTest(x):
                self.code(x + "\n" + r, 2, has="заголов")

    def test_messages(self):
        self.code("t\nV1 a 0 5\nR1 a 0 1k\n.tran 1u 1m\n.meas tran p PARAM='1+1'\n.meas tran q WHEN v(a)='p' RISE=1\n*! check p 1 3\n", 2,
                  has="только в PARAM")
        out, _ = self.code("t\nV1 a 0 5\nR1 a 0 1k\n.op\n*! let op x v(a)**3\n*! check x 1 999\n", 2)
        self.assertNotIn("compat", out)
        self.code(self.DIV % (".lib dx.lib\nD1 out 0 DX", "0 1"), 2, files={"dx.lib": ".model DX D(Is=1e-14)\n"}, has="compat")

    def test_plot_family(self):
        self.code("t\nVCE c 0 5\nIB 0 b 10u\nQ1 c b 0 QN\n.model QN NPN(BF=100 VAF=100)\n.dc VCE 0 10 0.1 IB 10u 30u 10u\n"
                  ".meas dc m MIN i(VCE)\n*! check m -4m 0\n", 0, "--plot", "@/a.svg", "i(VCE)")


class Found3(unittest.TestCase):
    """Находки заключительного круга."""
    code = Found.code

    def test_net_names_like_numbers(self):
        for a in ("12В", "12V"):
            with self.subTest(a):
                self.code(f"t\nV1 {a} 0 12\nR1 {a} 12 1k\nR2 12 0 1k\n.tran 10u 1m\n.meas tran u FIND v(12) AT=0.5m\n"
                          f".meas tran w FIND v({a}) AT=0.5m\n*! let tran z v({a})\n*! let tran d v({a},12)\n*! let tran q v(12)\n"
                          "*! check u 5.9 6.1\n*! check w 11.9 12.1\n*! check z 11.9 12.1\n*! check d 5.9 6.1\n*! check q 5.9 6.1\n", 0)
        for a in ("+24В", "+3В3", "5В", "3V3"):
            with self.subTest(a):
                self.code(f"t\nV1 {a} 0 3\nR1 {a} 0 1k\n.tran 10u 1m\n.meas tran u FIND v({a}) AT=0.5m\n*! let tran z v({a})\n"
                          "*! check u 2.9 3.1\n*! check z 2.9 3.1\n", 0, "--plot", "@/a.svg", f"v({a})")

    def test_russian_everywhere(self):
        r = "*! let op u %s\n*! check u %s\n"
        self.code("t\n.param Uп=10 Rн=1k\nV1 вх 0 {Uп}\nR1 вх вых {Rн*2}\nR2 вых 0 {Rн+1k}\n.op\n" + r % ("v(вых)", "4.9 5.1"), 0)
        self.code("t\n.param Кус=3\nV1 вх+ 0 2\nR1 вх+ 0 1k\nB1 вых 0 V={Кус}*v(вх+)+Кус*1\nR2 вых 0 1k\n.op\n" + r % ("v(вых)", "8.9 9.1"), 0)
        self.code("t\n.subckt дел a\nR1 a средн 1k\nVизм средн b 0\nR2 b 0 1k\n.ends\nV1 in 0 10\nX1 in дел\n.op\n"
                  "*! let op i i(v.x1.vизм)\n*! check i 4.9m 5.1m\n" + r % ("v(X1.средн)*2-v(in)", "-0.01 0.01"), 0)
        self.code("t\nV1 a 0 5\nRнагр a 0 1k\n.save all @Rнагр[i]\n.tran 1u 1m\n.meas tran i MAX @Rнагр[i]\n*! check i 4.9m 5.1m\n", 0)
        self.code("t\nVпит Uвых 0 2\nRнагр Uвых 0 1k\n.tran 1u 1m\n.meas tran u MAX v(Uвых)\n*! check u 1 3\n", 0,
                  "--plot", "@/a.svg", "v(Uвых)", "i(Vпит)")

    def test_sweep_equal_ends(self):
        self.code("t\n.param ph=90 tl=10\nV1 a 0 SIN(0 325 50 0 0 {ph})\nR1 a b {tl}\nL1 b 0 50m\n.tran 20u 100m 0 20u\n"
                  ".meas tran i MAX i(L1)\n*! check i 0 60\n*! sweep ph 0 360 9\n*! tol tl 5\n", 0, "--corners")

    def test_formula_stop(self):
        for f in ("{7/60}", "{3.5/3000}", "{5/67k}"):
            with self.subTest(f):
                self.code(f"t\nV1 a 0 SIN(0 1 1k)\nR1 a 0 1k\n.tran {{{f[1:-1]}/500}} {f}\n"
                          f".meas tran m MAX v(a) FROM={{{f[1:-1]}/2}} TO={f}\n*! check m 0 1.1\n", 0)

    def test_refine_corners(self):
        """Резонанс на номинале попадает в точку сетки, в углах — между точками."""
        t = ("t\n.param lf=10u cf=25.33u\nV1 in 0 AC 1\nR1 in a 0.03\nL1 a out {lf}\nC1 out 0 {cf}\n.ac dec %d 1k 200k\n"
             ".meas ac pk MAX vm(out)\n*! check pk - 25\n*! tol lf 20\n*! tol cf 20\n")
        self.code(t % 50, 2, "--corners", "--refine", has="НЕ СОШЛОСЬ")
        _, d = self.code(t % 3000, 1, "--corners")
        self.assertAlmostEqual(row(d, "pk")["max"][0], 25.66, delta=0.1)
        self.code(RC.replace("0.99m", "0.8m").replace("1.01m", "1.2m") + "*! tol R 5\n*! tol C 10\n", 0, "--corners", "--refine",
                  has="номинал и крайние")

    def test_at_end(self):
        for c in ("dec 20 10 100k", "dec 100 10 100k", "dec 10 10 100k", "dec 50 1 100k"):
            with self.subTest(c):
                self.code(f"t\nV1 in 0 AC 1\nR1 in out 1k\nC1 out 0 159.155n\n.ac {c}\n.meas ac a FIND vdb(out) AT=100k\n"
                          "*! check a -40.1 -39.9\n", 0)
        for c, e in (("0 10 0.1", 10), ("0 5 0.05", 5), ("0 3 0.01", 3), ("10 -10 -0.1", -10), ("0 3.3 0.1", 3.3)):
            with self.subTest(c):
                self.code(f"t\nV1 a 0 0\nR1 a 0 1k\n.dc V1 {c}\n.meas dc a FIND v(a) AT={e}\n*! check a {e - 0.001} {e + 0.001}\n", 0)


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
        out = self.bad("долго\nV1 in 0 SIN(0 1 1meg)\nR1 in out 1k\nC1 out 0 1n\n.tran 1n 1 0.9999 1n\n.meas tran v MAX v(out)\n"
                 "*! check v 0 2\n", 2, "--timeout", "4")
        self.assertIn("не уложился", out)


if __name__ == "__main__":
    unittest.main()
