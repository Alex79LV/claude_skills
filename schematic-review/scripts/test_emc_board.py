#!/usr/bin/env python3
"""Проверка emc_board.py на платах с известными расстояниями и на испорченных входах.

Запуск - Python из KiCad: "C:/Program Files/KiCad/10.0/bin/python.exe" -X utf8 test_emc_board.py
Платы строятся через pcbnew во временной папке и после проверки удаляются. Если заданы пути
к чужим платам (аргументы), на них сверяется только попадание точек в заливку с самим KiCad.
"""
import contextlib
import hashlib
import io
import json
import math
import os
import random
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import emc_board as eb  # noqa: E402

eb.silence_dialogs()  # до pcbnew: ни одна проверка не должна вывесить окно на рабочем столе
with eb.kicad_messages([]):
    import pcbnew as pn  # noqa: E402
EXTRA = [a for a in sys.argv[1:] if a.endswith(".kicad_pcb")]


def mm(v):
    """Миллиметры -> внутренние единицы KiCad (нм)."""
    return int(round(v * 1e6))


def pt(x, y):
    """Точка KiCad из миллиметров."""
    return pn.VECTOR2I(mm(x), mm(y))


class Maker:
    """Собирает тестовую плату: прямоугольный контур, элементы из площадок, дорожки, полигоны."""

    def __init__(self, w=60, h=40, layers=2, outline=True):
        """Пустая плата w x h мм; outline=False оставляет контур незамкнутым."""
        self.b = pn.CreateEmptyBoard()
        self.b.SetCopperLayerCount(layers)
        self.w, self.h = w, h
        corners = [(0, 0), (w, 0), (w, h), (0, h)]
        for i in range(4 if outline else 3):
            s = pn.PCB_SHAPE(self.b)
            s.SetShape(pn.SHAPE_T_SEGMENT)
            s.SetStart(pt(*corners[i]))
            s.SetEnd(pt(*corners[(i + 1) % 4]))
            s.SetLayer(pn.Edge_Cuts)
            s.SetWidth(mm(0.1))
            self.b.Add(s)

    def net(self, name):
        """Цепь по имени; создаёт её при первом обращении."""
        n = self.b.FindNet(name)
        if n is None:
            n = pn.NETINFO_ITEM(self.b, name)
            self.b.Add(n)
        return n

    def part(self, ref, value, pads, dnp=False):
        """Элемент с прямоугольными площадками на F.Cu: pads - [(номер, x, y, цепь, тип, размер мм)]."""
        fp = pn.FOOTPRINT(self.b)
        fp.SetReference(ref)
        fp.SetValue(value)
        fp.SetPosition(pt(pads[0][1], pads[0][2]))
        fp.SetDNP(dnp)
        self.b.Add(fp)
        for num, x, y, net, ptype, size in pads:
            p = pn.PAD(fp)
            p.SetNumber(num)
            p.SetAttribute(pn.PAD_ATTRIB_SMD)
            p.SetShape(pn.PAD_SHAPE_RECTANGLE)
            p.SetSize(pn.VECTOR2I(mm(size), mm(size)))
            p.SetLayerSet(pn.PAD.SMDMask())
            p.SetPosition(pt(x, y))
            p.SetPinType(ptype)
            p.SetNet(self.net(net))
            fp.Add(p)

    def track(self, net, *pts, w=0.2, layer=pn.F_Cu):
        """Ломаная дорожка шириной w мм через точки pts."""
        for a, c in zip(pts, pts[1:]):
            t = pn.PCB_TRACK(self.b)
            t.SetStart(pt(*a))
            t.SetEnd(pt(*c))
            t.SetWidth(mm(w))
            t.SetLayer(layer)
            t.SetNet(self.net(net))
            self.b.Add(t)

    def via(self, net, x, y):
        """Сквозная переходная 0,6/0,3 мм."""
        v = pn.PCB_VIA(self.b)
        v.SetPosition(pt(x, y))
        v.SetWidth(mm(0.6))
        v.SetDrill(mm(0.3))
        v.SetNet(self.net(net))
        self.b.Add(v)

    def header(self, x, y, n, pitch, size):
        """Ряд из n сквозных выводов вдоль X с дорожками S1...Sn вниз; площадка size мм, у вывода 1 квадратная."""
        fp = pn.FOOTPRINT(self.b)
        fp.SetReference("J1")
        fp.SetPosition(pt(x, y))
        self.b.Add(fp)
        for i in range(n):
            p = pn.PAD(fp)
            p.SetNumber(str(i + 1))
            p.SetAttribute(pn.PAD_ATTRIB_PTH)
            p.SetShape(pn.PAD_SHAPE_CIRCLE if i else pn.PAD_SHAPE_RECTANGLE)
            p.SetSize(pn.VECTOR2I(mm(size), mm(size)))
            p.SetDrillSize(pn.VECTOR2I(mm(0.8), mm(0.8)))
            p.SetLayerSet(pn.PAD.PTHMask())
            p.SetPosition(pt(x + i * pitch, y))
            p.SetNet(self.net(f"S{i + 1}"))
            fp.Add(p)
            self.track(f"S{i + 1}", (x + i * pitch, y), (x + i * pitch, y + 8))

    def zone(self, net, layer, box, keepout=False):
        """Прямоугольный полигон цепи net или, при keepout, зона запрета заливки. box = x1, y1, x2, y2."""
        z = pn.ZONE(self.b)
        x1, y1, x2, y2 = box
        z.SetLayer(layer)
        z.AddPolygon(pn.VECTOR_VECTOR2I([pt(x1, y1), pt(x2, y1), pt(x2, y2), pt(x1, y2)]))
        if keepout:
            z.SetIsRuleArea(True)
            z.SetDoNotAllowZoneFills(True)
            z.SetDoNotAllowTracks(False)
            z.SetDoNotAllowVias(False)
            z.SetDoNotAllowPads(False)
            z.SetDoNotAllowFootprints(False)
        else:
            z.SetNet(self.net(net))
            z.SetLocalClearance(mm(0.2))
            z.SetMinThickness(mm(0.1))
        self.b.Add(z)

    def save(self, path, fill=True):
        """ПИШЕТ плату в path; fill=False оставляет полигоны без заливки."""
        self.b.BuildConnectivity()
        if fill:
            pn.ZONE_FILLER(self.b).Fill(self.b.Zones())
        pn.SaveBoard(path, self.b)


def main_board(**kw):
    """Двухслойная плата: земля на B.Cu со щелью 1 мм (x 30..31, y 20..36), все расстояния известны."""
    m = Maker(**kw)
    m.part("U1", "MCU", [("1", 10, 10, "+3V3", "power_in", 0.6), ("2", 10, 12, "+5V", "power_in", 0.6),
                         ("3", 25, 34, "SIG", "input", 0.6), ("4", 27, 30, "CLK", "output", 0.6),
                         ("5", 10, 14, "GND", "power_in", 0.6)])
    m.part("C1", "100n", [("1", 13, 14, "+3V3", "passive", 0.6), ("2", 14, 14, "GND", "passive", 0.6)])
    m.part("C2", "10u", [("1", 20, 10, "+3V3", "passive", 0.6), ("2", 21, 10, "GND", "passive", 0.6)])
    m.part("C3", "100n", [("1", 10.5, 9, "+3V3", "passive", 0.6), ("2", 11.5, 9, "GND", "passive", 0.6)], dnp=True)
    m.track("+3V3", (10, 10), (13, 10), (13, 14))
    m.track("+3V3", (13, 10), (20, 10))
    m.track("GND", (14, 14), (14, 15.5))
    m.via("GND", 14, 15.5)
    m.part("J1", "CONN", [("1", 5, 34, "SIG", "passive", 0.6), ("2", 5, 36, "BARE", "passive", 0.6)])
    m.part("R9", "1k", [("1", 9, 37.5, "BARE", "passive", 0.6), ("2", 10, 37.5, "GND", "passive", 0.6)])
    m.part("D1", "SMBJ24A", [("1", 8, 34, "SIG", "passive", 0.6), ("2", 8, 32, "GND", "passive", 0.6)])
    m.track("SIG", (5, 34), (25, 34))
    m.via("GND", 8, 31)
    m.via("GND", 9.8, 32)
    m.track("GND", (8, 31), (8, 32), (9.8, 32))
    m.part("R1", "33", [("1", 34, 30, "CLK", "passive", 0.6), ("2", 35, 30, "CLKB", "passive", 0.6)])
    m.track("CLK", (27, 30), (34, 30))
    m.track("CLKB", (35, 30), (35, 2), (45, 2))
    m.part("U2", "BUCK", [("1", 40, 10, "SW", "passive", 2)])
    m.part("L1", "10u", [("1", 46, 10, "SW", "passive", 2), ("2", 50, 10, "VOUT", "passive", 2)])
    m.part("C9", "22u", [("1", 54, 10, "VOUT", "passive", 1), ("2", 56, 10, "GND", "passive", 1)])
    m.track("SW", (40, 10), (46, 10), w=1)
    m.zone("GND", pn.B_Cu, (0.3, 0.3, 59.7, 39.7))
    m.zone("", pn.B_Cu, (30, 20, 31, 36), keepout=True)
    return m


GP = (0.3, 0.3, 59.7, 39.7)  # полигон во всю плату 60 x 40


def two_planes(net1="GND", net2="GND", split=True):
    """Четыре слоя, опоры In1 = net1 и In2 = net2, переходная DATA в (20, 20) с F.Cu на B.Cu.

    split=False - без дорожки на F.Cu: слой F.Cu добавляет сам тест.
    """
    m = Maker(layers=4)
    if split:
        m.track("DATA", (10, 20), (20, 20))
    m.track("DATA", (20, 20), (20, 30), layer=pn.B_Cu)
    m.via("DATA", 20, 20)
    if net1:  # None - опоры рисует сам тест
        m.zone(net1, pn.In1_Cu, GP)
        m.zone(net2, pn.In2_Cu, GP)
    return m


def four_layer():
    """Четыре слоя: земля на In1 и In2. Переходная сигнала (20, 20), земляная (23, 24) - ровно 5 мм.

    Второй сигнал пересекает границу GND/+3V3 на In1.
    """
    m = Maker(layers=4)
    m.track("DATA", (10, 20), (20, 20))
    m.track("DATA", (20, 20), (30, 20), layer=pn.B_Cu)
    m.via("DATA", 20, 20)
    m.via("GND", 23, 24)
    m.track("X1", (35, 30), (45, 30))
    m.zone("GND", pn.In1_Cu, (0.3, 0.3, 40, 39.7))
    m.zone("+3V3", pn.In1_Cu, (40.5, 0.3, 59.7, 39.7))
    m.zone("GND", pn.In2_Cu, (0.3, 0.3, 59.7, 39.7))
    return m


class Base(unittest.TestCase):
    """Общая обвязка: временная папка и запуск main() с разбором JSON."""

    def setUp(self):
        """Создаёт временную папку."""
        self.dir = tempfile.mkdtemp(prefix="emc_test_")

    def tearDown(self):
        """Удаляет временную папку."""
        shutil.rmtree(self.dir, ignore_errors=True)

    def run_it(self, maker, *args, fill=True):
        """Сохраняет плату, запускает замер. Возвращает (код выхода, отчёт)."""
        path = os.path.join(self.dir, "b.kicad_pcb")
        maker.save(path, fill)
        return self.run_path(path, *args)

    def run_path(self, path, *args):
        """Запускает main() на файле; вывод программы остаётся в self.text."""
        js = os.path.join(self.dir, "out.json")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = eb.main([path, "--json", js, *args])
        self.text = out.getvalue()
        rep = None
        if os.path.exists(js):
            with open(js, encoding="utf-8") as f:
                rep = json.load(f)
        return code, rep


class Known(Base):
    """Замеры против расстояний, посчитанных от руки по координатам."""

    def test_caps(self):
        """U1.1 -> C1: катет 3 и 4, по прямой 5, по дорожке 7; до переходной 1,5. C3 (DNP) не считается."""
        _, r = self.run_it(main_board(), "--only", "caps")
        rows = {x["pin"]: x for x in r["sections"]["caps"]["rows"]}
        a = rows["U1.1"]
        self.assertEqual((a["cap"], a["cap_mm"], a["path_mm"], a["path_vias"], a["gnd_via_mm"]), ("C1", 5.0, 7.0, 0, 1.5))
        self.assertEqual(r["sections"]["caps"]["rows"][0]["pin"], "U1.2")  # без конденсатора - первым
        self.assertIsNone(rows["U1.2"]["cap"])
        self.assertNotIn("U1.5", rows)  # земляной вывод power_in - не питание

    def test_caps_through_vias(self):
        """Путь через B.Cu: две переходные считаются, длина 2 + 6 + 2 = 10."""
        m = Maker()
        m.part("U1", "X", [("1", 10, 10, "+5V", "power_in", 0.6)])
        m.part("C1", "1u", [("1", 20, 10, "+5V", "passive", 0.6), ("2", 21, 10, "GND", "passive", 0.6)])
        m.track("+5V", (10, 10), (12, 10))
        m.track("+5V", (12, 10), (18, 10), layer=pn.B_Cu)
        m.track("+5V", (18, 10), (20, 10))
        m.via("+5V", 12, 10)
        m.via("+5V", 18, 10)
        code, r = self.run_it(m, "--only", "caps")
        a = r["sections"]["caps"]["rows"][0]
        self.assertEqual((a["path_mm"], a["path_vias"], a["gnd_via_mm"]), (10.0, 2, None))

    def test_sw_area(self):
        """Две площадки 2x2 и дорожка шириной 1 между ними: 4 + 4 + 4 = 12 мм2, без двойного счёта."""
        _, r = self.run_it(main_board(), "--only", "sw")
        rows = r["sections"]["sw"]["rows"]
        self.assertEqual([x["net"] for x in rows], ["SW"])  # VOUT с конденсатором на землю не предложен
        self.assertAlmostEqual(rows[0]["area_mm2"], 12.0, delta=0.05)

    def test_conn_tvs(self):
        """J1.1 -> D1 3 мм, до микросхемы 20 мм; у D1 переходные в 1,0 и 1,8 мм; голый вывод виден."""
        _, r = self.run_it(main_board(), "--only", "conn,tvs")
        rows = {x["pin"]: x for x in r["sections"]["conn"]["rows"]}
        a = rows["J1.1"]
        self.assertEqual((a["first"], a["kind"], a["first_path_mm"], a["ic"], a["ic_path_mm"]), ("D1", "защита", 3.0, "U1", 20.0))
        self.assertIsNone(rows["J1.2"]["first"])
        t = r["sections"]["tvs"]["rows"][0]
        self.assertEqual((t["part"], t["via_mm"], t["vias_in_2mm"]), ("D1", 1.0, 2))

    def test_gap(self):
        """Щель 1 мм, обход через конец y=36: от y=30 это 6 + 1 + 6 = 13 мм (сетка даёт до +8 %)."""
        _, r = self.run_it(main_board(), "--only", "gaps")
        rows = [x for x in r["sections"]["gaps"]["rows"] if x["net"] == "CLK"]
        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0]["gap_mm"], 1.0, delta=0.11)
        self.assertGreater(rows[0]["detour_mm"], 12.5)
        self.assertLess(rows[0]["detour_mm"], 14.3)
        self.assertAlmostEqual(rows[0]["x"], 30.5, delta=0.1)
        self.assertFalse([x for x in r["sections"]["gaps"]["rows"] if x["net"] == "SIG"])

    def test_gap_over_corner(self):
        """Излом дорожки внутри разрыва не делит его на два: один разрыв длиной 1,0 мм."""
        m = Maker()
        m.track("S", (10, 20), (20.5, 20))
        m.track("S", (20.5, 20), (30, 20))
        m.zone("GND", pn.B_Cu, (0.3, 0.3, 59.7, 39.7))
        m.zone("", pn.B_Cu, (20, 10, 21, 30), keepout=True)
        _, r = self.run_it(m, "--only", "gaps")
        rows = r["sections"]["gaps"]["rows"]
        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0]["gap_mm"], 1.0, delta=0.11)

    def test_stitch_and_split(self):
        """4 слоя: до сшивающей переходной 5 мм; граница GND/+3V3 названа сменой цепи опоры."""
        _, r = self.run_it(four_layer(), "--only", "stitch,gaps")
        s = r["sections"]["stitch"]["rows"]
        self.assertEqual([(x["net"], x["via_mm"]) for x in s], [("DATA", 5.0)])
        g = [x for x in r["sections"]["gaps"]["rows"] if x["net"] == "X1"]
        self.assertEqual(len(g), 1)
        self.assertIsNone(g[0]["detour_mm"])
        self.assertEqual(g[0]["ref_nets"], ["+3V3", "GND"])

    def test_narrow_slot(self):
        """Щель 0,2 мм уже порога --min-gap, но обход 2 * 10 + 0,2 мм: скрывать её нельзя."""
        m = Maker()
        m.track("S", (10, 20), (30, 20))
        m.zone("GND", pn.B_Cu, (0.3, 0.3, 59.7, 39.7))
        m.zone("", pn.B_Cu, (20, 10, 20.2, 30), keepout=True)
        _, r = self.run_it(m, "--only", "gaps")
        rows = r["sections"]["gaps"]["rows"]
        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0]["gap_mm"], 0.2, delta=0.11)
        self.assertTrue(20.0 <= rows[0]["detour_mm"] <= 22.5, rows[0]["detour_mm"])

    def test_islands(self):
        """Щель во всю высоту режет землю на два острова: обхода нет, причина названа."""
        m = Maker()
        m.track("S", (10, 20), (30, 20))
        m.zone("GND", pn.B_Cu, (0.3, 0.3, 59.7, 39.7))
        m.via("GND", 5, 5)
        m.via("GND", 50, 5)
        m.track("GND", (5, 5), (50, 5))  # связывает острова по F.Cu, иначе KiCad удалит один из них
        m.zone("", pn.B_Cu, (20, 0, 20.5, 40), keepout=True)
        _, r = self.run_it(m, "--only", "gaps")
        g = r["sections"]["gaps"]["rows"]
        self.assertEqual([(x["detour_mm"], x["detour_note"]) for x in g], [(None, "по краям разные острова опоры")])

    def test_antipad_hidden(self):
        """Вырез под чужой переходной рядом с дорожкой: обход короткий, в таблицу не попадает."""
        m = Maker()
        m.track("S", (10, 20), (30, 20))
        m.via("OTHER", 20, 20.45)  # вырез радиусом 0,5 мм, хорда под дорожкой 0,44 мм
        m.zone("GND", pn.B_Cu, (0.3, 0.3, 59.7, 39.7))
        code, r = self.run_it(m, "--only", "gaps")
        self.assertEqual((code, r["sections"]["gaps"]["rows"]), (0, []))
        self.assertIn("скрыто: 1", r["sections"]["gaps"]["notes"][-1])

    def test_edge(self):
        """CLKB идёт по y = 2 при ширине 0,2: до края 1,9 мм, вдоль края 10 мм."""
        _, r = self.run_it(main_board(), "--only", "edge", "--fast", "CLK")
        a = r["sections"]["edge"]["rows"][0]
        self.assertEqual((a["net"], a["edge_mm"]), ("CLKB", 1.9))
        self.assertAlmostEqual(a["len_within_2.3mm"], 10.0, delta=0.6)

    def test_source_untouched(self):
        """Замер не меняет плату и не оставляет файлов рядом с ней."""
        path = os.path.join(self.dir, "b.kicad_pcb")
        main_board().save(path)
        for f in os.listdir(self.dir):
            if f != "b.kicad_pcb":
                os.remove(os.path.join(self.dir, f))
        with open(path, "rb") as f:
            before = hashlib.sha256(f.read()).digest()
        self.run_path(path)
        with open(path, "rb") as f:
            self.assertEqual(before, hashlib.sha256(f.read()).digest())
        self.assertEqual(sorted(os.listdir(self.dir)), ["b.kicad_pcb", "out.json"])


class Broken(Base):
    """Неполные и испорченные входы: ответ "не проверено" и код 2, а не молчаливый успех."""

    def test_unfilled(self):
        """Полигоны без заливки: разрывы и сшивка не проверены."""
        code, r = self.run_it(main_board(), "--only", "gaps,stitch", fill=False)
        self.assertEqual(code, 2)
        self.assertEqual({x["status"] for x in r["sections"].values()}, {"не проверено"})
        self.assertIn("заливка", r["sections"]["gaps"]["reasons"][0])

    def test_no_ground(self):
        """Цепи земли по имени нет: развязка не проверена; с --gnd - измерена."""
        m = Maker()
        m.part("U1", "X", [("1", 10, 10, "+5V", "power_in", 0.6)])
        m.part("C1", "1u", [("1", 12, 10, "+5V", "passive", 0.6), ("2", 13, 10, "RETURN", "passive", 0.6)])
        m.track("+5V", (10, 10), (12, 10))
        m.track("RETURN", (13, 10), (14, 10))
        m.via("RETURN", 14, 10)
        code, r = self.run_it(m, "--only", "caps")
        self.assertEqual((code, r["sections"]["caps"]["status"]), (2, "не проверено"))
        code, r = self.run_it(m, "--only", "caps", "--gnd", "RETURN")
        self.assertEqual((code, r["sections"]["caps"]["rows"][0]["cap_mm"]), (0, 2.0))

    def test_no_plane(self):
        """Земля дорожкой, полигонов нет: опорного слоя нет - не проверено."""
        m = Maker()
        m.track("S", (10, 20), (30, 20))
        m.track("GND", (10, 22), (30, 22), layer=pn.B_Cu)
        code, r = self.run_it(m, "--only", "gaps")
        self.assertEqual((code, r["sections"]["gaps"]["status"]), (2, "не проверено"))

    def test_open_outline(self):
        """Незамкнутый контур: край и опорные слои не проверены."""
        code, r = self.run_it(main_board(outline=False), "--only", "edge,gaps")
        self.assertEqual(code, 2)
        self.assertEqual({x["status"] for x in r["sections"].values()}, {"не проверено"})

    def test_detour_cut(self):
        """Ограничение --max-detour сработало: раздел частичный, код 2, а не молчаливый успех."""
        code, r = self.run_it(main_board(), "--only", "gaps", "--max-detour", "0")
        self.assertEqual((code, r["sections"]["gaps"]["status"]), (2, "частично"))

    def test_unrouted(self):
        """Дорожка до конденсатора убрана: расстояние есть, путь по меди - нет, раздел частичный."""
        m = Maker()
        m.part("U1", "X", [("1", 10, 10, "+5V", "power_in", 0.6)])
        m.part("C1", "1u", [("1", 12, 10, "+5V", "passive", 0.6), ("2", 13, 10, "GND", "passive", 0.6)])
        code, r = self.run_it(m, "--only", "caps")
        self.assertEqual((code, r["sections"]["caps"]["status"]), (2, "частично"))
        self.assertIsNone(r["sections"]["caps"]["rows"][0]["path_mm"])

    def test_files(self):
        """Нет файла и мусор вместо платы: код 2."""
        self.assertEqual(self.run_path(os.path.join(self.dir, "none.kicad_pcb"))[0], 2)
        bad = os.path.join(self.dir, "bad.kicad_pcb")
        with open(bad, "w", encoding="utf-8") as f:
            f.write("(kicad_pcb (version 2024")
        self.assertEqual(self.run_path(bad)[0], 2)

    def test_limits(self):
        """Предел выдержан - 0, превышен - 1, сравнивать нечего - 2."""
        m = main_board()
        self.assertEqual(self.run_it(m, "--only", "sw", "--limit", "sw_mm2=13")[0], 0)
        self.assertEqual(self.run_it(m, "--only", "sw", "--limit", "sw_mm2=11")[0], 1)
        self.assertEqual(self.run_it(m, "--only", "conn", "--limit", "prot_mm=5")[0], 2)  # J1.2 без защиты
        self.assertEqual(self.run_it(m, "--only", "sw", "--limit", "cap_mm=5")[0], 2)     # раздел не запрошен

    def test_bad_keys(self):
        """Неизвестный предел, раздел и неверная регулярка: argparse выходит с кодом 2."""
        for args in (["--limit", "foo=1"], ["--limit", "cap_mm=x"], ["--limit", "sw_mm2=nan"],
                     ["--limit", "sw_mm2=inf"], ["--min-gap", "nan"], ["--only", "zzz"], ["--fast", "("]):
            with self.assertRaises(SystemExit) as e, contextlib.redirect_stderr(io.StringIO()):
                eb.main(["x.kicad_pcb", *args])
            self.assertEqual(e.exception.code, 2)


class Silent(Base):
    """Случаи, где замер раньше молча отвечал кодом 0 или числом не от того места."""

    def stitch(self, m):
        """Раздел stitch с пределом 5 мм: (код, [(via_mm, пояснение)])."""
        code, r = self.run_it(m, "--only", "stitch", "--limit", "stitch_mm=5")
        return code, [(x["via_mm"], x["note"]) for x in r["sections"]["stitch"]["rows"]]

    def test_stitch_foreign_ground(self):
        """Переходная CHASSIS в 1,2 мм опоры GND не сшивает: ближайшая своя - 15 мм."""
        m = two_planes()
        m.via("CHASSIS", 21.2, 20)
        m.via("GND", 35, 20)
        self.assertEqual(self.stitch(m), (1, [(15.0, "")]))
        m = two_planes(None, split=False)  # опоры обеих цепей на обоих слоях: CHASSIS сшита в 7 мм, но ток - в GND
        for layer in (pn.In1_Cu, pn.In2_Cu):
            m.zone("GND", layer, (0.3, 0.3, 25, 39.7))
            m.zone("CHASSIS", layer, (25.5, 0.3, 59.7, 39.7))
        m.via("CHASSIS", 27, 20)
        m.via("GND", 5, 20)
        m.track("DATA", (20, 10), (20, 20))
        self.assertEqual(self.stitch(m), (1, [(15.0, "")]))

    def test_stitch_different_planes(self):
        """In1 - GND, In2 - AGND или +3V3 в этом месте: одна переходная их не соединяет, значения нет."""
        m = two_planes("GND", "AGND")
        m.via("AGND", 21.2, 20)
        code, rows = self.stitch(m)
        self.assertEqual((code, rows), (2, [(None, "опоры - разные цепи: In1.Cu GND / In2.Cu AGND")]))
        m = Maker(layers=4)  # In2 - земля больше чем на 40 %, но под переходной там питание
        m.track("DATA", (10, 20), (20, 20))
        m.track("DATA", (20, 20), (20, 30), layer=pn.B_Cu)
        m.via("DATA", 20, 20)
        m.via("GND", 31, 20)
        m.zone("GND", pn.In1_Cu, GP)
        m.zone("+3V3", pn.In2_Cu, (0.3, 0.3, 29, 39.7))
        m.zone("GND", pn.In2_Cu, (29.5, 0.3, 59.7, 39.7))
        code, rows = self.stitch(m)
        self.assertEqual((code, rows), (2, [(None, "опоры - разные цепи: In1.Cu GND / In2.Cu +3V3")]))

    def test_stitch_via_outside_plane(self):
        """Земляная переходная в вырезе опоры (заливки не касается) сшивкой не считается."""
        m = two_planes()
        m.via("GND", 22, 20)
        m.via("GND", 32, 20)
        m.zone("", pn.In2_Cu, (21.2, 19.2, 22.8, 20.8), keepout=True)
        self.assertEqual(self.stitch(m), (1, [(12.0, "")]))

    def test_stitch_pad_segment_fill(self):
        """Смена слоя в площадке, посередине цельной дорожки и в полигоне своей цепи видна."""
        for how in ("pad", "middle", "fill"):
            with self.subTest(how):
                m = two_planes(split=False)
                m.via("GND", 40, 20)
                if how == "pad":
                    m.part("U1", "X", [("1", 20, 20, "DATA", "output", 0.6)])
                elif how == "middle":
                    m.track("DATA", (10, 20), (30, 20))
                else:
                    m.zone("DATA", pn.F_Cu, (15, 15, 25, 25))
                self.assertEqual(self.stitch(m), (1, [(20.0, "")]))

    def gap(self, x1, x2, *slot, **kw):
        """Дорожка от x1 до своей переходной в x2 и дальше до 40, щели slot на B.Cu: (код, строки gaps)."""
        m = Maker()
        m.track("S", (x1, 20), (x2, 20))
        m.via("S", x2, 20)
        if kw.get("on", True):
            m.track("S", (x2, 20), (40, 20))
        m.zone("GND", pn.B_Cu, GP)
        for box in slot:
            m.zone("", pn.B_Cu, box, keepout=True)
        code, r = self.run_it(m, "--only", "gaps")
        return code, r["sections"]["gaps"]["rows"]

    def test_gap_near_own_via(self):
        """Щель 30 мм вплотную к своей переходной, через неё и чуть мимо её оси: обход 30 мм."""
        for x2, on in ((20.75, True), (20.15, True), (20.15, False), (20.25, False), (20.05, False)):
            with self.subTest(x2=x2, on=on):
                _, rows = self.gap(10, x2, (20, 5, 20.3, 35), on=on)
                self.assertEqual(len(rows), 1)
                self.assertTrue(30 <= rows[0]["detour_mm"] <= 33, rows[0])
        _, rows = self.gap(30, 20.15, (20, 5, 20.3, 35), on=False)  # та же щель, подход справа
        self.assertTrue(len(rows) == 1 and 30 <= rows[0]["detour_mm"] <= 33, rows)
        self.assertEqual(self.gap(10, 20.15), (0, []))  # обычный вырез у своей переходной - не находка

    def test_gap_thinner_than_step(self):
        """Щель 0,1 мм уже сетки обхода 0,25 мм: поиск её не перепрыгивает, где бы она ни легла на сетку."""
        for x in (20, 20.03, 20.13, 20.17):
            with self.subTest(x):
                _, rows = self.gap(10, 30, (x, 5, x + 0.1, 35))
                self.assertEqual(len(rows), 1)
                self.assertTrue(30 <= rows[0]["detour_mm"] <= 33, rows[0])
        d = eb.detour(lambda x, y: not (abs(x - y) < 0.07 and abs(x) < 5), (-0.2, 0.2), (0.2, -0.2), 20)
        self.assertGreater(d, 14)  # косая щель 0,1 мм длиной 14,1 мм

    def conn_board(self, prot_value="SMBJ24A"):
        """Разъём, резистор в 2 мм, микросхема в 10 мм, диод D1 в 40 мм за двумя переходными."""
        m = Maker()
        m.part("J1", "C", [("1", 5, 20, "SIG", "passive", 0.6)])
        m.part("R1", "33", [("1", 7, 20, "SIG", "passive", 0.6), ("2", 7, 23, "Z", "passive", 0.6)])
        m.part("U1", "X", [("1", 15, 20, "SIG", "input", 0.6)])
        m.part("D1", prot_value, [("1", 45, 20, "SIG", "passive", 0.6), ("2", 45, 22, "GND", "passive", 0.6)])
        m.track("SIG", (5, 20), (7, 20), (15, 20), (20, 20))
        m.track("SIG", (20, 20), (30, 20), layer=pn.B_Cu)
        m.track("SIG", (30, 20), (45, 20))
        m.via("SIG", 20, 20)
        m.via("SIG", 30, 20)
        return m

    def test_prot_limit(self):
        """Предел prot_* сравнивается с защитой, а не с резистором; диод неизвестного типа его не проходит."""
        code, r = self.run_it(self.conn_board(), "--only", "conn", "--limit", "prot_mm=5", "--limit", "prot_path_mm=5")
        a = r["sections"]["conn"]["rows"][0]
        self.assertEqual((code, len(r["violations"])), (1, 2))
        self.assertEqual((a["first"], a["first_vias"], a["prot"], a["prot_mm"], a["prot_path_mm"], a["prot_vias"]),
                         ("R1", 0, "D1", 40.0, 40.0, 2))
        code, r = self.run_it(self.conn_board("1N4148"), "--only", "conn", "--limit", "prot_mm=50")
        self.assertEqual((code, r["sections"]["conn"]["rows"][0]["prot"]), (2, "D1?"))

    def test_caps_unknown_supply(self):
        """U2: power_in только у земли - вывод +3V3 в таблице; U3: питание не опознано - назван, код 2."""
        m = Maker()
        m.part("U1", "A", [("1", 10, 10, "+5V", "power_in", 0.6), ("2", 10, 12, "GND", "power_in", 0.6)])
        m.part("C1", "1u", [("1", 11, 10, "+5V", "passive", 0.6), ("2", 12, 10, "GND", "passive", 0.6)])
        m.track("+5V", (10, 10), (11, 10))
        m.track("GND", (12, 10), (13, 10))
        m.via("GND", 13, 10)
        self.assertEqual(self.run_it(m, "--only", "caps")[0], 0)
        m.part("U2", "B", [("1", 40, 10, "+3V3", "passive", 0.6), ("2", 40, 12, "GND", "power_in", 0.6)])
        code, r = self.run_it(m, "--only", "caps")
        self.assertEqual([(x["pin"], x["cap"]) for x in r["sections"]["caps"]["rows"]], [("U2.1", None), ("U1.1", "C1")])
        m.part("U3", "B", [("1", 50, 10, "VMOT_F", "passive", 0.6), ("2", 50, 12, "GND", "passive", 0.6)])
        code, r = self.run_it(m, "--only", "caps")
        self.assertEqual((code, r["sections"]["caps"]["status"]), (2, "частично"))
        self.assertIn("U3", r["sections"]["caps"]["reasons"][0])

    def test_caps_passive_supply(self):
        """У U1 тип power_in только у вывода 1: passive на питании (та же цепь и другая) тоже в таблице."""
        m = Maker()
        m.part("U1", "A", [("1", 10, 10, "+3V3", "power_in", 0.6), ("10", 40, 10, "+3V3", "passive", 0.6),
                           ("11", 40, 14, "+1V1", "passive", 0.6), ("12", 40, 18, "XIN", "passive", 0.6),
                           ("13", 40, 22, "+3V3", "input", 0.6)])
        m.part("C1", "1u", [("1", 11, 10, "+3V3", "passive", 0.6), ("2", 11, 9, "GND", "passive", 0.6)])
        m.track("+3V3", (10, 10), (40, 10))
        m.track("GND", (11, 9), (11, 8))
        m.via("GND", 11, 8)
        code, r = self.run_it(m, "--only", "caps", "--limit", "cap_mm=3")
        self.assertEqual((code, [(x["pin"], x["cap_mm"]) for x in r["sections"]["caps"]["rows"]]),
                         (1, [("U1.11", None), ("U1.10", 29.0), ("U1.1", 1.0)]))

    def test_gap_row_with_webs(self):
        """Ряд выводов с медью между вырезами - не щель; вырезы слились - щель."""
        def rows(pitch, size):
            """Строки gaps для ряда из 8 выводов; size = None - переходные 0,6 мм."""
            m = Maker()
            m.zone("GND", pn.B_Cu, GP)
            if size:
                m.header(20, 20, 8, pitch, size)
            else:
                for i in range(8):
                    m.via(f"S{i}", 20 + i * pitch, 20)
                    m.track(f"S{i}", (20 + i * pitch, 20), (20 + i * pitch, 28))
            code, r = self.run_it(m, "--only", "gaps", "--limit", "detour_mm=3")
            return code, [x for x in r["sections"]["gaps"]["rows"] if x["detour_mm"] is None or x["detour_mm"] >= 2]
        for pitch, size in ((1.2, None), (2.0, 1.35), (2.54, 1.7)):
            with self.subTest(pitch=pitch):
                self.assertEqual(rows(pitch, size), (0, []))
        code, got = rows(2.54, 2.3)
        self.assertEqual(code, 1)
        self.assertGreater(max(x["detour_mm"] for x in got), 15)

    def test_gap_narrow_web(self):
        """Перемычка 0,2 мм в щели мимо узлов сетки 0,25 мм: обход 2 * 1,8 + 0,3 через неё, а не 26 мм в конец щели."""
        _, rows = self.gap(10, 30, (20, 5, 20.3, 20 - 1.975), (20, 20 - 1.775, 20.3, 35))
        self.assertEqual(len(rows), 1)
        self.assertTrue(3.8 <= rows[0]["detour_mm"] <= 4.6, rows[0])
        # Перемычка - единственный путь: грубая сетка отвечала "обхода нет в окне".
        _, rows = self.gap(10, 30, (20, 0.5, 20.3, 20 - 1.975), (20, 20 - 1.775, 20.3, 39.5),
                           (19, 15, 19.2, 25), (19, 15, 22, 15.2), (22, 15, 22.2, 25), (19, 24.8, 22.2, 25))
        mid = [x for x in rows if abs(x["x"] - 20.15) < 0.1]
        self.assertTrue(len(mid) == 1 and mid[0]["detour_mm"] and mid[0]["detour_mm"] <= 4.6, mid)

    def ground_board(self, real):
        """Конденсатор и TVS с переходной в 0,8 мм без меди к ней; real - дорожка 48 мм к другой переходной."""
        m = Maker()
        m.part("U1", "A", [("1", 10, 10, "+5V", "power_in", 0.6)])
        m.part("C1", "1u", [("1", 11, 10, "+5V", "passive", 0.6), ("2", 12, 10, "GND", "passive", 0.6)])
        m.track("+5V", (10, 10), (11, 10))
        m.via("GND", 12.8, 10)
        m.zone("GND", pn.B_Cu, GP)
        if real:
            m.track("GND", (12, 10), (12, 30), (40, 30))
            m.via("GND", 40, 30)
        return m

    def test_ground_via_by_copper(self):
        """Расстояние до земли - по меди: 48 мм вместо 0,8 по прямой; меди нет - не проверено."""
        code, r = self.run_it(self.ground_board(True), "--only", "caps", "--limit", "cap_via_mm=2")
        self.assertEqual((code, r["sections"]["caps"]["rows"][0]["gnd_via_mm"]), (1, 48.0))
        code, r = self.run_it(self.ground_board(False), "--only", "caps")
        a = r["sections"]["caps"]
        self.assertEqual((code, a["status"], a["rows"][0]["gnd_via_mm"]), (2, "частично", None))
        self.assertIn("C1.2", a["reasons"][0])

    def test_tvs_ground_by_copper(self):
        """То же у TVS: переходная рядом без меди не считается ни в via_mm, ни в числе рядом."""
        m = Maker()
        m.part("D1", "SMBJ24A", [("1", 10, 20, "SIG", "passive", 0.6), ("2", 10, 22, "GND", "passive", 0.6)])
        m.via("GND", 10.8, 22)
        code, r = self.run_it(m, "--only", "tvs")
        a = r["sections"]["tvs"]["rows"][0]
        self.assertEqual((code, a["via_mm"], a["vias_in_2mm"]), (2, None, 0))
        m.via("GND", 10, 22.5)  # касается площадки краем: центр снаружи, медь общая
        code, r = self.run_it(m, "--only", "tvs")
        a = r["sections"]["tvs"]["rows"][0]
        self.assertEqual((code, a["via_mm"], a["vias_in_2mm"]), (0, 0.5, 1))

    def test_one_plane_unfilled(self):
        """Не залита одна плоскость из двух: опора выбрана без неё, поэтому gaps и stitch - частично."""
        m = Maker(layers=4)
        m.track("S", (10, 20), (30, 20), layer=pn.In2_Cu)
        m.zone("GND", pn.B_Cu, GP)
        m.zone("GND", pn.In1_Cu, GP)
        m.b.BuildConnectivity()
        pn.ZONE_FILLER(m.b).Fill([list(m.b.Zones())[0]])
        code, r = self.run_it(m, "--only", "gaps,stitch", fill=False)
        self.assertEqual(code, 2)
        for s in r["sections"].values():
            self.assertNotEqual(s["status"], "измерено")
            self.assertIn("In1.Cu: GND", s["reasons"][0])

    def test_limit_sees_hidden(self):
        """Скрытый из таблицы вырез 0,44 мм под предел попадает; пустой раздел предел не выдерживает."""
        m = Maker()
        m.track("S", (10, 20), (30, 20))
        m.via("OTHER", 20, 20.45)
        m.zone("GND", pn.B_Cu, GP)
        self.assertEqual(self.run_it(m, "--only", "gaps", "--limit", "gap_mm=0.3")[0], 1)
        self.assertEqual(self.run_it(m, "--only", "gaps", "--limit", "gap_mm=0.9")[0], 0)
        self.assertEqual(self.run_it(m, "--only", "sw")[0], 0)  # дросселей нет, предела нет
        code, r = self.run_it(m, "--only", "sw", "--limit", "sw_mm2=10")
        self.assertEqual((code, len(r["limits_unknown"])), (2, 1))


class Parts(unittest.TestCase):
    """Отдельные функции без платы."""

    def test_no_dialog(self):
        """Журнал KiCad идёт в stderr, а не в окно; шрифта нет - сообщение в отчёте, шум запуска отброшен."""
        import wx
        self.assertIsInstance(wx.Log.GetActiveTarget(), wx.LogStderr)
        got = []
        with eb.kicad_messages(got):
            wx.LogWarning("Adding duplicate image handler for 'PNG file'")
            wx.LogWarning("other message")
        self.assertEqual(len(got), 1)
        self.assertIn("other message", got[0])
        d = tempfile.mkdtemp(prefix="emc_test_")
        try:
            m = Maker()
            t = pn.PCB_TEXT(m.b)
            t.SetText("X")
            t.SetPosition(pt(5, 5))
            t.SetLayer(pn.F_SilkS)
            m.b.Add(t)
            path = os.path.join(d, "f.kicad_pcb")
            m.save(path, fill=False)
            with open(path, encoding="utf-8") as f:
                text = f.read()
            self.assertIn("(font", text)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text.replace("(font", '(font (face "No Such Font 123")', 1))
            self.assertTrue(any("No Such Font 123" in x for x in eb.Board(path).messages))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_detour(self):
        """Стенка |x| < 0,3 до y=5: из (-1, 0) в (1, 0) кратчайший путь 2*sqrt(0,49+25) + 0,6 = 10,70."""
        d = eb.detour(lambda x, y: not (abs(x) < 0.3 and y < 5), (-1, 0), (1, 0), 20)
        self.assertTrue(10.69 <= d <= 10.70 * 1.083, d)
        self.assertIsNone(eb.detour(lambda x, y: abs(x) >= 0.3, (-1, 0), (1, 0), 10))

    def test_outline(self):
        """Линия вокруг фигуры: все точки ровно в t мм от неё, длина = периметр + 2*pi*t, без пропусков."""
        for pts, per in (([(1, 2)], 0), (eb.hull([(0, 0), (2, 0), (2, 1), (1, 0.5), (0, 1)]), 6)):
            q = list(eb.outline(pts, 0.3))
            self.assertTrue(all(abs(eb.hull_dist(pts, p) - 0.3) < 1e-9 for p in q))
            d = [math.dist(a, b) for a, b in zip(q, q[1:] + q[:1])]
            self.assertLessEqual(max(d), 0.0501)
            self.assertAlmostEqual(sum(d), per + 0.6 * math.pi, delta=0.01)
        self.assertEqual(eb.hull_dist(eb.hull([(0, 0), (2, 0), (2, 1), (0, 1)]), (1, 0.5)), 0)

    def test_arc(self):
        """Полуокружность радиуса 5 в обе стороны: длина 15,71 (ломаная короче не больше 1 %)."""
        for m in ((0, 5), (0, -5)):
            p = eb.arc_points((-5, 0), m, (5, 0))
            self.assertAlmostEqual(sum(math.dist(a, b) for a, b in zip(p, p[1:])), 15.708, delta=0.05)

    def test_names(self):
        """Имена земли и быстрых цепей: нужные найдены, похожие - нет."""
        import re
        for n in ("GND", "AGND", "GNDA", "PGND", "GND_PWR", "VSSA", "0V", "PWR_GND"):
            self.assertTrue(re.match(eb.GND_RE, n, re.I), n)
        for n in ("PERST", "VDD", "NGND_OK_N", "PE0", "Net-(D1-K)"):
            self.assertFalse(re.match(eb.GND_RE, n, re.I), n)
        for n in ("SPI_CLK", "CLK", "SWCLK", "SCK", "XTAL1", "CLOCK-RB6", "PCIE.CLK_N"):
            self.assertTrue(re.search(eb.FAST_RE, n, re.I), n)
        for n in ("BLOCK", "CLOCKWISE_LED", "UNLOCK"):
            self.assertFalse(re.search(eb.FAST_RE, n, re.I), n)

    def test_fill_against_kicad(self):
        """На платах из аргументов 2000 случайных точек: наш ответ о меди совпадает с KiCad."""
        for path in EXTRA:
            brd = eb.Board(path)
            rnd = random.Random(1)
            box = brd.b.GetBoardEdgesBoundingBox()
            diff = hit = 0
            for _ in range(2000):
                name = rnd.choice(brd.layers)
                v = pn.VECTOR2I(rnd.randint(box.GetLeft(), box.GetRight()), rnd.randint(box.GetTop(), box.GetBottom()))
                truth = any(z.GetFilledPolysList(brd.lid[name]).Contains(v) for z in brd.b.Zones()
                            if not z.GetIsRuleArea() and z.IsOnLayer(brd.lid[name]) and z.HasFilledPolysForLayer(brd.lid[name]))
                mine = bool(brd.fills[name].at(v.x / 1e6, v.y / 1e6))
                hit += truth
                diff += truth != mine
            print(f"{os.path.basename(path)}: точек на меди {hit} из 2000, расхождений {diff}")
            self.assertLessEqual(diff, 2)  # точка на самом ребре может уйти в любую сторону


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
