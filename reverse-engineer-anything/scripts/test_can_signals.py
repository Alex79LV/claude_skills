"""Тесты can_signals.py на известных ответах и намеренно испорченных данных.

Запуск: python -X utf8 test_can_signals.py
Записи синтетические: настоящих журналов CAN в наборе нет. Ловушки: счётчик, XOR и CRC-8, шум вплотную к полю,
похожий чужой сигнал, запаздывание, потерянные кадры, мультиплексор, постоянный и монотонный эталон.
Строки форматов составлены по исходникам can-utils (candump.c, lib.h, log2asc.c, asc2log.c) и описанию PEAK TRC.
"""
import contextlib
import io
import json
import math
import os
import random
import sys
import tempfile
import unittest
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import can_signals as cs  # noqa: E402


def put(data: bytearray, bits: list, value: int) -> None:
    """Записывает младшие len(bits) разрядов value в data; bits — номера бит от младшего."""
    for k, n in enumerate(bits):
        data[n // 8] = data[n // 8] & ~(1 << n % 8) | (value >> k & 1) << n % 8


def profile(points):
    """Кусочно-линейное движение по точкам (время, положение): удержания и проходы с реверсом."""
    def at(t):
        if t <= points[0][0]:
            return points[0][1]
        for (t0, p0), (t1, p1) in zip(points, points[1:]):
            if t <= t1:
                return p0 + (p1 - p0) * (t - t0) / (t1 - t0)
        return points[-1][1]
    return at


MOVE1 = profile([(0, 0), (3, 0), (9, 300), (12, 300), (20, -110), (23, -110), (27, 60), (30, 60), (38, 340), (40, 340)])
MOVE2 = profile([(0, 40), (2, 40), (10, -90), (12, -90), (18, 250), (21, 250), (24, 130), (28, 130), (36, -60), (40, -60)])


class Scene:
    """Синтетическая запись: signal — (start, length, order, signed, scale, offset), величина запаздывает на lag."""

    def __init__(self, move, seed, signal=(16, 16, "intel", True, 0.05, 0.0), lag=0.12, noise_below=8,
                 check="xor", lost=0.03, mux=False, dur=40.0, ext=False, rival=True, twin=False, wander=12.0):
        """noise_below — сколько шумных бит вплотную под полем; check — "xor", "crc" или None (байт 7)."""
        rnd = random.Random(seed)
        self.move, self.rnd, self.signal = move, rnd, signal
        start, length, order, signed, scale, offset = signal
        bits = cs.field_bits(start, length, order)
        below, cur = [], bits[0]
        for _ in range(noise_below):
            cur = cs.next_down(cur, order)
            below.append(cur)
        self.frames, n = [], 0
        t = 100.0
        while t < 100.0 + dur:
            n += 1
            t += 0.01 + rnd.uniform(-0.0004, 0.0004)
            d = bytearray(8)
            pos = move(t - 100.0 - lag)
            if mux:
                d[0] = n % 4
                body = [b for b in range(8, 56)]
                if n % 4 == 2:
                    put(d, bits, round((pos - offset) / scale))
                else:                            # другие величины на тех же местах, медленные
                    put(d, body, int(5000 * (1 + math.sin(t / 7 + n % 4))) * (1 + n % 4 * 65537))
            else:
                put(d, bits, round((pos - offset) / scale))
                for b in below:
                    put(d, [b], rnd.getrandbits(1))
                free = [b for b in range(52, 56)]
                if not set(free) & set(bits + below):
                    put(d, free, n)              # счётчик кадров 4 бита
            if check == "xor":
                d[7] = cs._xor(bytes(d[:7]))
            elif check == "crc":
                d[7] = cs.crc8(bytes(d[:7]), *cs.CRC8S["CRC-8/SAE-J1850"])
            if rnd.random() >= lost:
                self.frames.append(cs.Frame(t, "can0", 0x18FF0210 if ext else 0x181, ext, bytes(d)))
            if twin and n % 2:
                e = bytearray(4)
                put(e, cs.field_bits(0, 16, "intel"), round((pos - offset) / scale))
                self.frames.append(cs.Frame(t + 0.001, "can0", 0x333, False, bytes(e)))
            if rival and n % 2 == 0:             # похожий сигнал: то же движение плюс собственный медленный уход
                e = bytearray(8)
                put(e, cs.field_bits(8, 16, "intel"), round((pos + wander * math.sin(t / 3.1) + 200) * 10))
                self.frames.append(cs.Frame(t + 0.002, "can0", 0x2A0, False, bytes(e)))
            if n % 10 == 0:
                self.frames.append(cs.Frame(t + 0.003, "can0", 0x701, False, b"\x05"))

    def ref(self, rate=20.0, noise=0.05, t0=0.5, t1=39.5):
        """Эталон: отсчёты положения с частотой rate, Гц, и шумом noise (СКО, единицы положения)."""
        out, t = [], t0
        while t < t1:
            out.append((100.0 + t, self.move(t) + self.rnd.gauss(0, noise)))
            t += 1.0 / rate
        return out

    def log(self):
        """Текст candump -L."""
        return "".join(f"({f.t:017.6f}) {f.bus} {f.id:0{8 if f.ext else 3}X}#{f.data.hex().upper()}\n" for f in self.frames)


def params(**kw):
    """Параметры поиска по умолчанию, как у командной строки."""
    a = cs.build_parser().parse_args(["search", "x", "y"])
    a.max_gap, a.min_n = 0.3, 30
    for k, v in kw.items():
        setattr(a, k, v)
    return a


class Files(unittest.TestCase):
    """Общая временная папка и запуск команд."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def put(self, name, text):
        """Пишет текст во временный файл, возвращает путь."""
        p = os.path.join(self.dir.name, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def putref(self, name, ref):
        """Пишет эталон CSV."""
        return self.put(name, "t,mm\n" + "".join(f"{t:.4f},{v:.4f}\n" for t, v in ref))

    def run_cli(self, *argv):
        """Запускает main; возвращает (код, вывод)."""
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = cs.main(list(argv))
        return code, buf.getvalue()


class TestBits(unittest.TestCase):
    """Нумерация бит и разбор значения."""

    def test_motohawk_known_answer(self):
        """Пример из документации cantools (файл motohawk.dbc): C0 01 40 = 250.1 K, 3.2 м, Enable 1."""
        d = bytes.fromhex("C001400000000000")
        temp = cs.extract(d, cs.field_bits(0, 12, "motorola"), True)
        self.assertEqual(cs.field_bits(0, 12, "motorola")[::-1], [0, 15, 14, 13, 12, 11, 10, 9, 8, 23, 22, 21])
        self.assertAlmostEqual(temp * 0.01 + 250, 250.1)
        self.assertEqual(cs.extract(d, cs.field_bits(6, 6, "motorola"), False), 32)
        self.assertEqual(cs.extract(d, cs.field_bits(7, 1, "motorola"), False), 1)

    def test_bytes(self):
        """Целые байты: 7|16@0 — big-endian, 0|16@1 — little-endian; знак и короткий кадр."""
        d = bytes.fromhex("FF38")
        self.assertEqual(cs.extract(d, cs.field_bits(7, 16, "motorola"), True), -200)
        self.assertEqual(cs.extract(d, cs.field_bits(0, 16, "intel"), False), 0x38FF)
        self.assertIsNone(cs.extract(d, cs.field_bits(8, 16, "intel"), False))

    def test_up_down(self):
        """next_up и next_down взаимно обратны."""
        for order in ("intel", "motorola"):
            for n in range(16, 40):
                self.assertEqual(cs.next_down(cs.next_up(n, order), order), n)

    def test_crc8_check(self):
        """Контрольные значения каталога CRC для «123456789»."""
        want = {"CRC-8/SAE-J1850": 0x4B, "CRC-8/AUTOSAR-8H2F": 0xDF, "CRC-8": 0xF4, "CRC-8/MAXIM": 0xA1}
        for k, v in want.items():
            self.assertEqual(cs.crc8(b"123456789", *cs.CRC8S[k]), v, k)


class TestReaders(Files):
    """Чтение журналов: правильные строки, ловушки формата, испорченные файлы."""

    def read(self, name, text, **kw):
        """Читает текст как файл журнала."""
        return cs.read_log(self.put(name, text), **kw)

    def test_candump_log(self):
        """Журнал -L: 11/29 бит, FD, запрос, ошибка, сырой DLC, хвост направления."""
        fr, sk, fmt = self.read("a.log", "(1594172461.968006) vcan0 123#1122334455667788 R\n"
                                "(1594172461.968106) vcan0 12345678#112233\n(1594172461.968206) vcan0 123##1AABBCC\n"
                                "(1594172461.968306) vcan0 123#R4\n(1594172461.968406) vcan0 20000080#0000000000000000\n"
                                "(1594172461.968506) vcan0 123#1122334455667788_E\n(1594172461.968606) vcan0 123#\n")
        self.assertEqual(fmt, "candump")
        self.assertEqual([(f.id, f.ext, len(f.data)) for f in fr],
                         [(0x123, False, 8), (0x12345678, True, 3), (0x123, False, 3), (0x123, False, 8), (0x123, False, 0)])
        self.assertEqual(sk, Counter({"удалённый запрос": 1, "кадр ошибки": 1}))

    def test_candump_screen(self):
        """Экранный вид с -t z и -t A, -a (ASCII справа не данные), -8, -x."""
        fr, _, _ = self.read("a.log", " (000.000000)  vcan0  0C8   [8]  F0 00 00 00 00 00 00 01   '........'\n"
                             " (002.047817)  vcan0  00000123   [2]  AA BB\n (002.1)  vcan0  123   [0]  remote request\n"
                             " (002.2)  vcan0  321   {B}  11 22 33 44 55 66 77 88\n (002.3)  vcan0  RX - -  123  [03]  01 02 03\n")
        self.assertEqual([f.data.hex() for f in fr], ["f000000000000001", "aabb", "1122334455667788", "010203"])
        self.assertTrue(fr[1].ext)
        fr, _, _ = self.read("b.log", " (2020-12-19 12:04:45.485261)  vcan0  123   [1]  AA\n"
                             " (2020-12-19 12:04:46.485261)  vcan0  123   [1]  AB\n")
        self.assertAlmostEqual(fr[1].t - fr[0].t, 1.0, places=5)

    def test_candump_delta(self):
        """-t d без ключа — отказ, а не неверное время; с ключом разности складываются."""
        rnd = random.Random(1)
        text = "".join(f" ({rnd.uniform(0.001, 0.02):010.6f})  can0  123   [1]  {i % 256:02X}\n" for i in range(100))
        with self.assertRaises(cs.NotChecked):
            self.read("d.log", text)
        fr, _, _ = self.read("d.log", text, delta=True)
        self.assertTrue(0.3 < fr[-1].t - fr[0].t < 2.0)

    def test_candump_dropcount(self):
        """Строка DROPCOUNT (candump -d) — счёт потерянных кадров, а не неразобранная строка."""
        _, sk, _ = self.read("a.log", "(1.0) can0 123#AA\nDROPCOUNT: dropped 7 CAN frames on 'can0' socket (total drops 7)\n"
                             "(1.1) can0 123#AB\n")
        self.assertEqual(sk, Counter({"потеряно при записи (DROPCOUNT)": 7}))

    def test_candump_swapped(self):
        """Ключ -S переставляет байты: отказ."""
        with self.assertRaises(cs.NotChecked):
            self.read("s.log", " (0.1)  can0  123   [2]  BB`AA\n")

    def test_asc(self):
        """Классические кадры, 29 бит, запрос, ErrorFrame, CANFD с именем и без."""
        fr, sk, fmt = self.read("a.asc", "date Mon Jan 1 00:00:00 2024\nbase hex  timestamps absolute\n"
                                "no internal events logged\n   0.002367 1  390x           Rx   d 8 17 00 14 00 C0 00 08 00\n"
                                "   0.003 1  123             Tx   d 2 0A 0B\n   0.004 1  123  Rx   r 4\n   0.005 1  ErrorFrame\n"
                                "  21.671796 CANFD   1 Tx         11  msgName    1 0 a 16 00 01 02 03 04 05 06 07 08 09 0A "
                                "0B 0C 0D 59 c0 100000  214   223040 0 0 0 0 0\n"
                                "  21.7 CANFD   1 Rx         12x     0 0 2  2 AA BB   130000  130     1000 0 0 0 0 0\n")
        self.assertEqual(fmt, "asc")
        self.assertEqual([(f.id, f.ext, len(f.data)) for f in fr],
                         [(0x390, True, 8), (0x123, False, 2), (0x11, False, 16), (0x12, True, 2)])
        self.assertEqual(fr[2].data[-2:], b"\x59\xc0")
        self.assertEqual(sk["удалённый запрос"] + sk["кадр ошибки"], 2)

    def test_asc_dec_relative(self):
        """base dec меняет ID и данные, relative — метки складываются."""
        fr, _, _ = self.read("a.asc", "base dec  timestamps relative\n 0.5 1  291  Rx   d 2 10 255\n 0.5 1  291  Rx   d 2 11 255\n")
        self.assertEqual((fr[1].t, fr[1].id, fr[1].data), (1.0, 0x123, b"\x0b\xff"))

    def test_trc_versions(self):
        """Один и тот же кадр 0300 во всех версиях; ошибки и запросы пропущены; время в мс."""
        rows = {"1.0": ["1)  1059  0300  7  00 00 00 00 04 00 00", "2)  1842  0008  4  ERROR 00 19 08 08",
                        "3)  1843  FFFFFFFF  4  00 00 00 04 -- -- -- --  BUSLIGHT", "4)  1844  0100  3  RTR"],
                "1.1": ["1)  1059.0  Rx  0300  7  00 00 00 00 04 00 00", "5)  1346.8  Warng  FFFFFFFF  4  00 00 00 04  BUSLIGHT",
                        "7)  1352.7  Rx  0100  3  RTR"],
                "1.2": ["1)  1059.000  1  Rx  0300  7  00 00 00 00 04 00 00", "6)  1349.222  1  Error  0008  4  00 19 08 08"],
                "1.3": ["1)  1059.000 1  Rx  0300 -  7  00 00 00 00 04 00 00"],
                "2.0": ["1  1059.000 DT  0300 Rx 7  00 00 00 00 04 00 00", "6  1334.522 ER  Rx  04 00 02 00 00",
                        "10  1336.543 RR  0100 Rx 3"],
                "2.1": ["1  1059.000 DT 1  0300 Rx -  7  00 00 00 00 04 00 00", "7  1334.224 EV 1  User-defined event"],
                "3.0": ["1  1059.000 DT 1  300 Rx -  -  -  -  - - 7  00 00 00 00 04 00 00",
                        "14  2131.122 XL 1  100 Tx -  00 03 00000456 0 0 3  03 11 22 33"]}
        cols = {"2.0": "N,O,T,I,d,l,D", "2.1": "N,O,T,B,I,d,R,L,D", "3.0": "N,O,T,B,I,d,R,V,S,A,r,s,L,D"}
        for v, body in rows.items():
            head = ("" if v == "1.0" else f";$FILEVERSION={v}\n") + (f";$COLUMNS={cols[v]}\n" if v in cols else "")
            fr, sk, fmt = self.read("a.trc", head + ";comment\n" + "\n".join(body) + "\n")
            self.assertEqual((fmt, len(fr), fr[0].id, fr[0].data.hex(), fr[0].ext), ("trc", 1, 0x300, "00000000040000", False), v)
            self.assertAlmostEqual(fr[0].t, 1.059)
            self.assertEqual(sk["строка не разобрана"], 0, v)

    def test_trc_fd_dlc_code(self):
        """Столбец L у CAN FD — код длины: 9 означает 12 байт; 8 цифр ID — 29 бит."""
        fr, _, _ = self.read("a.trc", ";$FILEVERSION=2.1\n;$COLUMNS=N,O,T,B,I,d,R,L,D\n"
                             "5  1334.416 FD 1  0500 Tx -  9  01 02 03 04 05 06 07 08 09 0A 0B 0C\n"
                             "12  1335.156 DT 1  18EFC034 Tx -  8  01 02 03 04 05 06 07 08\n")
        self.assertEqual((len(fr[0].data), fr[1].ext, fr[1].id), (12, True, 0x18EFC034))

    def test_csv(self):
        """CSV с hex, CSV python-can (base64) и столбцы d0..d1."""
        fr, _, _ = self.read("a.csv", "Timestamp,Arbitration_ID,DLC,Data\n2.1,CF00400,2,FF 10\n2.2,123,1,0A\n")
        self.assertEqual([(f.id, f.ext, f.data) for f in fr], [(0xCF00400, True, b"\xff\x10"), (0x123, False, b"\x0a")])
        fr, _, _ = self.read("b.csv", "timestamp,arbitration_id,extended,remote,error,dlc,data\n1.0,0xdada,1,0,0,6,WzQyLCA5XQ==\n"
                             "1.1,0xdada,1,1,0,6,\n")
        self.assertEqual((len(fr), fr[0].ext, fr[0].data), (1, True, b"[42, 9]"))
        fr, _, _ = self.read("c.csv", "time_ms;id;d0;d1\n1500;0x10;01;ff\n")
        self.assertEqual((fr[0].t, fr[0].data), (1.5, b"\x01\xff"))
        fr, _, _ = self.read("d.csv", "time;id;data\n1,25;10;01\n")
        self.assertEqual(fr[0].t, 1.25)

    def test_broken(self):
        """Мусор, пустой файл, candump без времени, доля битых строк больше 5%."""
        for name, text in (("a.log", "hello\nworld\n"), ("b.log", ""), ("c.log", "  can0  123   [1]  AA\n"),
                           ("d.log", "(1.0) can0 123#AA\n(1.1) can0 123#ABC\n"), ("e.csv", "a,b\n1,2\n")):
            with self.assertRaises(cs.NotChecked, msg=name):
                self.read(name, text)

    def test_reference(self):
        """Десятичная запятая через «;», повтор времени усредняется, битая строка в середине — ошибка."""
        self.assertEqual(cs.read_reference(self.put("r", "t;v\n0,5;1,5\n1;2\n1;4\n"), 1.0), [(1.5, 1.5), (2.0, 3.0)])
        for bad in ("0,1\n1,oops\n2,3\n", "0,1\n1,nan\n", "0,1\n"):
            with self.assertRaises(cs.NotChecked):
                cs.read_reference(self.put("r", bad))


class TestStructure(unittest.TestCase):
    """Счётчики, контрольные суммы, мультиплексор."""

    def test_counter_and_sums(self):
        """Счётчик 4 бита при 3% потерь и обе суммы находятся на своих местах."""
        for check, algo in (("xor", "xor8"), ("crc", "CRC-8/SAE-J1850")):
            fs = [f for f in Scene(MOVE1, 3, check=check).frames if f.id == 0x181]
            self.assertEqual([sorted(c["bits"]) for c in cs.find_counters(cs.bit_columns(fs), len(fs))], [[52, 53, 54, 55]])
            self.assertEqual([(c["byte"], c["algo"], c["certain"]) for c in cs.find_checksums(fs)], [(7, algo, True)])

    def test_counters_hard(self):
        """Счёт 0..14, счёт вниз и 12-битный Motorola; движение и шум счётчиками не считаются."""
        mk = lambda vals: [cs.Frame(i, "", 1, False, v.to_bytes(2, "big")) for i, v in enumerate(vals)]
        for vals, want in (([i % 15 for i in range(200)], [8, 9, 10, 11]), ([-i & 0xFF for i in range(600)], list(range(8, 16))),
                           ([i & 0xFFF for i in range(9000)], [0, 1, 2, 3] + list(range(8, 16)))):
            fs = mk(vals)
            self.assertEqual([sorted(c["bits"]) for c in cs.find_counters(cs.bit_columns(fs), len(fs))], [want])
        # Равномерный ход на единицу за кадр — не доказанный счётчик (встретилось в настоящем журнале J1939)
        fs = mk([120 - i for i in range(26)])
        self.assertEqual([c["certain"] for c in cs.find_counters(cs.bit_columns(fs), len(fs))], [False])
        rnd = random.Random(5)
        fs = mk([rnd.getrandbits(16) for _ in range(500)])
        self.assertEqual(cs.find_counters(cs.bit_columns(fs), len(fs)), [])

    def test_duplicate_is_not_checksum(self):
        """Копия байта в резервном канале удовлетворяет XOR, но исключать её нельзя."""
        fs = [cs.Frame(i, "", 1, False, bytes([i * 7 % 200, 0, i * 7 % 200])) for i in range(100)]
        self.assertFalse(cs.find_checksums(fs)[0]["certain"])
        # Дублированное 16-битное значение: так устроен PGN 61450 в настоящем журнале J1939, где ошибка и нашлась
        fs = [cs.Frame(i, "", 1, False, (i * 977 % 60000).to_bytes(2, "little") * 2) for i in range(100)]
        self.assertFalse(cs.find_checksums(fs)[0]["certain"])

    def test_mux(self):
        """Селектор находится в байте 0; у записи со счётчиком кадров его нет."""
        fs = [f for f in Scene(MOVE1, 4, mux=True, check=None).frames if f.id == 0x181]
        m = cs.find_mux(fs)
        self.assertEqual((m["start"], m["values"]), (0, [0, 1, 2, 3]))
        self.assertIsNone(cs.find_mux([f for f in Scene(MOVE1, 4).frames if f.id == 0x181]))


class TestSearch(unittest.TestCase):
    """Поиск поля: раскладка должна восстановиться точно."""

    def check(self, signal, **kw):
        """Ищет сигнал в сцене и сверяет ID, раскладку, знак, масштаб, смещение и запаздывание."""
        lag = kw.get("lag", 0.12)
        sc = Scene(MOVE1, kw.pop("seed", 11), signal=signal, **kw)
        c, _ = cs.search(sc.frames, sc.ref(), params())
        top = c[0]
        start, length, order, signed, scale, offset = signal
        self.assertEqual(top["id"], 0x18FF0210 if kw.get("ext") else 0x181)
        self.assertEqual(top["order"], order)
        # Старшие биты, которые на записи не работали, восстановить нельзя: программа обязана назвать диапазон
        true_bits, got = cs.field_bits(start, length, order), cs.field_of(top)
        self.assertEqual(got, true_bits[:len(got)])
        self.assertGreaterEqual(top["length_max"], length)
        self.assertEqual(top["signed"], signed)
        self.assertAlmostEqual(top["scale"] / scale, 1.0, delta=0.002)
        self.assertAlmostEqual(top["offset"], offset, delta=0.3)
        self.assertAlmostEqual(top["lag"], lag, delta=0.02)
        return c

    def test_intel_signed_noise_xor(self):
        """Intel со знаком, байт шума снизу, счётчик, XOR, 3% потерь, запаздывание 120 мс."""
        self.check((16, 16, "intel", True, 0.05, 0.0))

    def test_motorola_crc(self):
        """Motorola 13 бит со смещением, шум снизу через границу байта, CRC-8."""
        self.check((12, 13, "motorola", False, 0.1, -150.0), noise_below=5, check="crc")

    def test_motorola_signed_ext(self):
        """Motorola 16 бит со знаком в 29-битном ID, отрицательный масштаб."""
        self.check((15, 16, "motorola", True, -0.02, 0.0), ext=True)

    def test_negative_lag(self):
        """Поле опережает эталон (эталон снят с медленного дисплея)."""
        self.check((16, 16, "intel", True, 0.05, 0.0), lag=-0.3)

    def test_mux_value(self):
        """Сигнал есть только при селекторе 2."""
        sc = Scene(MOVE1, 12, signal=(24, 16, "intel", True, 0.05, 0.0), mux=True, check=None)
        c, _ = cs.search(sc.frames, sc.ref(), params())
        self.assertEqual((c[0]["mux"]["value"], c[0]["start"], c[0]["id"]), (2, 24, 0x181))
        self.assertGreaterEqual(c[0]["length_max"], 16)

    def test_slow_reference(self):
        """Эталон 2 Гц при кадрах 100 Гц и шуме втрое грубее шага поля."""
        sc = Scene(MOVE1, 13)
        c, _ = cs.search(sc.frames, sc.ref(rate=2.0, noise=0.15), params(max_gap=1.0))
        self.assertEqual((c[0]["id"], c[0]["start"]), (0x181, 16))

    def test_wide_field_scores_lower(self):
        """Поле с 8 битами шума снизу: R2 почти прежнее, а оценка ниже — за неподдержанные биты."""
        sc = Scene(MOVE1, 14)
        fs = [f for f in sc.frames if f.id == 0x181]
        smp, ys = cs.align(fs, sc.ref(), [0.12], False, 0, 0.3)
        s = cs.Samples(smp, ys, set(range(64)))
        good, wide = cs.field_bits(16, 16, "intel"), cs.field_bits(8, 24, "intel")
        self.assertLess(abs(s.r2(good, True, 0.12) - s.r2(wide, True, 0.12)), 1e-4)
        self.assertEqual(s.support(good, True, 0.12, 16, 1.0), "yes")
        for b in range(8, 16):
            self.assertNotEqual(s.support(wide, True, 0.12, b, 2.0 ** (b - 8)), "yes", b)
        self.assertEqual(cs.score_field(s, good, True, 0.12)[2], 0)
        self.assertGreater(cs.score_field(s, good, True, 0.12)[0], cs.score_field(s, wide, True, 0.12)[0] + 0.01)

    def test_samples_match_direct(self):
        """R2 через ковариации бит равно прямому МНК по значениям поля."""
        sc = Scene(MOVE1, 15)
        smp, ys = cs.align([f for f in sc.frames if f.id == 0x2A0], sc.ref(), [0.0], False, 0, 0.3)
        s = cs.Samples(smp, ys, set(range(64)))
        for bits, sg in ((cs.field_bits(8, 16, "intel"), False), (cs.field_bits(10, 9, "intel"), True)):
            direct = cs.linfit([cs.extract(f.data, bits, sg) for f in smp], ys[0.0])[2]
            self.assertAlmostEqual(s.r2(bits, sg, 0.0), direct, places=9)

    def test_points(self):
        """Режим --points: 24 удержания, по одному кадру на точку."""
        rnd = random.Random(7)
        steps = [rnd.uniform(-100, 300) for _ in range(24)]
        mv = profile([p for i, v in enumerate(steps) for p in ((i * 2, v), (i * 2 + 1.5, v))])
        sc = Scene(mv, 16, dur=48.0)
        ref = [(100 + i * 2 + 1.0, v) for i, v in enumerate(steps)]
        c, _ = cs.search(sc.frames, ref, params(points=True, min_n=15))
        self.assertEqual((c[0]["id"], c[0]["order"]), (0x181, "intel"))
        self.assertAlmostEqual(c[0]["scale"] * 2.0 ** (16 - c[0]["start"]), 0.05, delta=0.001)

    def test_refusals(self):
        """Постоянный эталон, мало точек, непересекающееся время, четыре уровня — «не проверено»."""
        sc = Scene(MOVE1, 17)
        ref = sc.ref()
        for bad in ([(t, 5.0) for t, _ in ref], ref[:4], [(t + 1000, v) for t, v in ref], [(t, int(t) % 4) for t, _ in ref]):
            with self.assertRaises(cs.NotChecked):
                cs.search(sc.frames, bad, params())


class TestCli(Files):
    """Команды целиком: коды выхода, вторая запись, DBC."""

    @classmethod
    def setUpClass(cls):
        """Две независимые записи одного «станка» с разным движением."""
        cls.a, cls.b = Scene(MOVE1, 21), Scene(MOVE2, 22)

    def found(self):
        """Ищет поле в записи A, возвращает пути и JSON."""
        la, ra = self.put("a.log", self.a.log()), self.putref("a.csv", self.a.ref())
        out = os.path.join(self.dir.name, "f.json")
        code, text = self.run_cli("search", la, ra, "-o", out, "--name", "Pos", "--unit", "mm")
        self.assertEqual(code, 0, text)
        with open(out, encoding="utf-8") as f:
            return la, ra, out, json.load(f)

    def test_full_path(self):
        """Поиск, подтверждение на второй записи, DBC, проверка уже по DBC."""
        la, ra, js, c = self.found()
        lb, rb = self.put("b.log", self.b.log()), self.putref("b.csv", self.b.ref())
        ok = os.path.join(self.dir.name, "ok.json")
        code, text = self.run_cli("verify", lb, rb, "--field", js, "-o", ok)
        self.assertEqual(code, 0, text)
        self.assertNotIn("тоже проходит", text)
        dbc = os.path.join(self.dir.name, "o.dbc")
        code, text = self.run_cli("dbc", ok, "-o", dbc, "--length", "16", "--scale", "0.05", "--offset", "0")
        self.assertEqual(code, 0, text)
        self.assertIn(' SG_ Pos : 16|16@1- (0.05,0) [0|0] "mm" Vector__XXX', text)
        # Подтверждались другие числа: пометка снята, пока не повторён verify по DBC
        self.assertIn("EDITED after", text)
        self.assertNotIn("verified on a second recording", text)
        self.assertEqual(self.run_cli("verify", lb, rb, "--dbc", dbc, "--signal", "Pos", "-o", ok)[0], 0)
        self.assertIn("verified on a second recording", self.run_cli("dbc", ok, "-o", dbc, "--force")[1])
        self.assertEqual(self.run_cli("dbc", ok, "-o", dbc)[0], 2)          # существующий файл цел
        # Та же запись подтверждением не считается
        self.assertEqual(self.run_cli("verify", la, ra, "--field", js)[0], 2)

    def test_verify_refutes(self):
        """Неверный масштаб, чужое поле и похожий сигнал опровергаются."""
        _, _, js, c = self.found()
        lb, rb = self.put("b.log", self.b.log()), self.putref("b.csv", self.b.ref())
        rival = {"id": 0x2A0, "start": 8, "length": 16, "signed": False, "scale": 0.1, "offset": -200.0}
        for change in ({"scale": c["scale"] * 1.1}, {"offset": c["offset"] + 20}, {"start": 8, "length": 8}):
            p = self.put("bad.json", json.dumps(dict(c, **change)))
            code, text = self.run_cli("verify", lb, rb, "--field", p)
            self.assertEqual(code, 1, f"{change}: {text}")
        # Похожий сигнал (R2 около 0.995): без допуска — «не проверено», с допуском по погрешности эталона — опровергнут
        p = self.put("bad.json", json.dumps(dict(c, **rival)))
        self.assertEqual(self.run_cli("verify", lb, rb, "--field", p)[0], 2)
        self.assertEqual(self.run_cli("verify", lb, rb, "--field", p, "--tol", "1")[0], 1)

    def test_verify_not_checked(self):
        """Постоянный, монотонный, узкий эталон и отсутствующий ID — код 2, а не 1."""
        _, _, js, c = self.found()
        lb = self.put("b.log", self.b.log())
        ref = self.b.ref()
        for name, r in (("const", [(t, 3.0) for t, _ in ref]), ("mono", [x for x in ref if 102.5 < x[0] < 109.5]),
                        ("small", [(t, 130 + math.sin(t * 9)) for t, _ in ref])):
            code, text = self.run_cli("verify", lb, self.putref("r.csv", r), "--field", js)
            self.assertEqual(code, 2, f"{name}: {text}")
        p = self.put("noid.json", json.dumps(dict(c, id=0x555)))
        self.assertEqual(self.run_cli("verify", lb, self.putref("r.csv", ref), "--field", p)[0], 2)
        self.assertEqual(self.run_cli("verify", "нет.log", "нет.csv", "--field", js)[0], 2)

    def test_search_codes(self):
        """Чужой эталон — 1; монотонный — 2; два одинаковых поля — 2."""
        la = self.put("a.log", self.a.log())
        rnd = random.Random(9)
        alien = [(t, 50 * math.sin(t * 1.7) + 30 * math.sin(t * 2.9) + rnd.gauss(0, 1)) for t, _ in self.a.ref()]
        self.assertEqual(self.run_cli("search", la, self.putref("x.csv", alien))[0], 1)
        ramp = [x for x in self.a.ref() if 103.5 < x[0] < 108.5]
        self.assertEqual(self.run_cli("search", la, self.putref("m.csv", ramp))[0], 2)
        tw = Scene(MOVE1, 23, twin=True)
        code, text = self.run_cli("search", self.put("t.log", tw.log()), self.putref("t.csv", tw.ref()))
        self.assertEqual(code, 2, text)
        self.assertIn("НЕОДНОЗНАЧНО", text)

    def test_survey_diff_frames(self):
        """Обзор называет счётчик и сумму; сравнение — ожившие биты; одинаковые записи — код 1."""
        rest = Scene(lambda t: 10.0, 24, rival=False)
        la, lr = self.put("a.log", self.a.log()), self.put("r.log", rest.log())
        code, text = self.run_cli("survey", la)
        self.assertEqual(code, 0)
        for s in ("счётчик? биты 52-55", "байт 7: xor8", "heartbeat узла 1"):
            self.assertIn(s, text)
        code, text = self.run_cli("diff", lr, la)
        self.assertEqual(code, 0)
        self.assertIn("2A0: есть только в движении", text)
        self.assertRegex(text, r"181: ожили биты 16-31")
        self.assertEqual(self.run_cli("diff", lr, lr)[0], 1)
        code, text = self.run_cli("frames", la, "--id", "701")
        self.assertEqual((code, text.strip()), (0, "05"))


def simple(move, seed, layout=(16, 16, "intel", False, 1.0, 0.0), jitter=0, check=None, dur=40.0):
    """Кадры ID 123 с одним полем layout (jitter — дрожание ±единиц сырого) и эталон 20 Гц; запаздывания нет.

    Байт 0 — медленная величина, чтобы контрольная сумма байта 7 (check: "xor", "crc") была доказуема.
    """
    rnd, frames, ref = random.Random(seed), [], []
    start, length, order, _, scale, offset = layout
    for i in range(int(dur * 100)):
        t, d = i / 100, bytearray(8)
        d[0] = int(60 + 50 * math.sin(t / 9))
        raw = round((move(t) - offset) / scale) + (rnd.randint(-jitter, jitter) if jitter else 0)
        put(d, cs.field_bits(start, length, order), raw)
        if check:
            d[7] = cs._xor(bytes(d[:7])) if check == "xor" else cs.crc8(bytes(d[:7]), *cs.CRC8S["CRC-8/SAE-J1850"])
        frames.append(cs.Frame(t, "can0", 0x123, False, bytes(d)))
        if i % 5 == 0:
            ref.append((t, move(t) + rnd.gauss(0, 0.02)))
    return frames, ref


def scaled(move, lo, hi):
    """То же движение, растянутое на размах lo…hi (MOVE1 и MOVE2 лежат в пределах −110…340)."""
    return lambda t: lo + (move(t) + 110) * (hi - lo) / 450


class TestUnprovenParts(Files):
    """Поле верно, но запись поиска или часы чего-то не показали: код 2, а не 1; оговорки доходят до DBC."""

    def field(self, move, layout, seed=31):
        """Ищет поле в простой записи; возвращает кандидата."""
        frames, ref = simple(move, seed, layout)
        return cs.search(frames, ref, params())[0][0]

    def judge(self, c, frames, ref, **kw):
        """Приговор verdict; «не проверено» — код 2 и текст причины."""
        try:
            return cs.verdict(frames, ref, c, params(**{"tol": None, **kw}))[:2]
        except cs.NotChecked as e:
            return 2, str(e)

    def test_noisy_signal_is_not_mux(self):
        """Младшие биты шумного сигнала рядом с суммой похожи на селектор: поле не должно разорваться."""
        for check in ("xor", "crc"):
            frames, ref = simple(scaled(MOVE1, 10, 60), 30, (16, 8, "intel", False, 1.0, 0.0), 1, check)
            self.assertIsNotNone(cs.find_mux(frames), "ловушка не сработала: селектор не заподозрен")
            c, notes = cs.search(frames, ref, params())
            good = [(x["start"], x["length"], x["mux"]) for x in c if x["score"] >= 0.9]
            self.assertEqual(good, [(16, 6, None)], notes)
            self.assertTrue(any("мультиплексор отвергнут" in n for n in notes))

    def test_wider_range_on_second_log(self):
        """Размах Б больше, отрицательный или ниже постоянной единицы: поле шире найденного, а не опровергнуто."""
        for order, start in (("intel", 16), ("motorola", 23)):
            layout = (start, 16, order, True, 1.0, 0.0)
            for a, b in (((10, 60), (10, 140)), ((10, 60), (-60, 60)), ((300, 400), (20, 400)), ((-60, -10), (-60, 60))):
                c = self.field(scaled(MOVE1, *a), layout)
                code, why = self.judge(c, *simple(scaled(MOVE2, *b), 32, layout))
                self.assertEqual(code, 2, f"{order} {a} {b}: {why}")
                # Через DBC — то же: границы незнания хранятся в комментарии сигнала
                back = cs.parse_dbc(cs.make_dbc([dict(c, name="X")]))[0]
                self.assertEqual(len(cs.variants(simple(scaled(MOVE2, *b), 32, layout)[0], back)),
                                 len(cs.variants(simple(scaled(MOVE2, *b), 32, layout)[0], c)))
                self.assertIn("с прежним масштабом подходит", why)
        # Неверный масштаб более широкое поле не спасает (c — последний случай, −60…60)
        code, why = self.judge(dict(c, scale=c["scale"] * 1.2), *simple(scaled(MOVE2, *b), 32, layout))
        self.assertNotIn("с прежним масштабом подходит", why)
        self.assertNotEqual(code, 0)

    def test_sign_and_constant_bits_reported(self):
        """Знак и постоянная единица над полем названы недоказанными; у знакового поля оговорки о знаке нет."""
        layout = (16, 16, "intel", True, 1.0, 0.0)
        self.assertIn("знак не доказан", cs.describe(self.field(scaled(MOVE1, 10, 60), layout)))
        self.assertIn("постоянная 1", cs.describe(self.field(scaled(MOVE1, 300, 400), layout)))
        self.assertNotIn("знак не доказан", cs.describe(self.field(scaled(MOVE1, -60, 60), layout)))

    def test_clock_shift(self):
        """Эталон сдвинут на 3 с и на 1.3 с: «не проверено» с величиной сдвига."""
        layout = (16, 16, "intel", True, 0.05, 0.0)
        c = self.field(MOVE1, layout)
        frames, ref = simple(MOVE2, 33, layout)
        self.assertEqual(self.judge(c, frames, ref)[0], 0)
        for shift in (3.0, -1.3):
            code, why = self.judge(c, frames, [(t + shift, v) for t, v in ref])
            self.assertEqual(code, 2, why)
            self.assertIn(f"добавьте {-shift:.1f} к --ref-shift", why)
        # Та же ошибка часов при заданном допуске: форма почти сошлась на краю --max-lag, но поле не опровергнуто
        self.assertEqual(self.judge(c, frames, [(t - 1.3, v) for t, v in ref], tol=1.0)[0], 2)

    def test_low_bit_not_silently_dropped(self):
        """Бит с весом 1 при погрешности 0.2…0.25 — «неизвестно», а не «шум»; настоящий шум — «нет»."""
        s = cs.Samples.__new__(cs.Samples)
        n = 103
        # Два независимых бита с дисперсией 0.25; эталон = 2*b1 + g*b0 + остаток, дающий погрешность g около 0.22
        s.n, s.n_ref, s.varies, s.vary, s.cby = n, n, [True, True], {}, {}
        s.cov = lambda a, b: 0.25 if a == b else 0.0
        for g, want in ((1.0, "yes"), (0.8, "unknown"), (0.0, "no")):
            rss = (0.22 ** 2) * 0.25 * (n - 3)
            s.cby[0.0] = [g * 0.25, 2 * 0.25]
            s.vary[0.0] = 0.25 * (4 + g * g) + rss
            self.assertEqual(s.support([0, 1], False, 0.0, 0, 1.0), want, g)
        # Точек эталона вчетверо меньше, чем кадров: погрешность вдвое больше, и g = 0 уже не исключает бит
        s.n_ref = n / 4
        self.assertEqual(s.support([0, 1], False, 0.0, 0, 1.0), "unknown")

    def test_same_recording_by_content(self):
        """Та же запись узнаётся через DBC и после пересохранения; чужой DBC — с предупреждением."""
        layout = (16, 16, "intel", True, 0.05, 0.0)
        frames, ref = simple(MOVE1, 34, layout)
        text = "".join(f"({f.t:.6f}) can0 123#{f.data.hex()}\n" for f in frames)
        la, ra, js, dbc = self.put("a.log", text), self.putref("a.csv", ref), self.put("f.json", ""), self.put("f.dbc", "")
        self.assertEqual(self.run_cli("search", la, ra, "-o", js, "--name", "Pos")[0], 0)
        self.assertEqual(self.run_cli("dbc", js, "-o", dbc, "--force")[0], 0)
        lb, rb = self.put("b.log", text + "\n"), self.put("b.csv", "".join(f"{t:.4f};{v:.4f}\n" for t, v in ref) + "\n")
        for how in (("--field", js), ("--dbc", dbc, "--signal", "Pos")):
            for log, r in ((la, ra), (lb, rb)):
                code, out = self.run_cli("verify", log, r, *how)
                self.assertEqual(code, 2, out)
                self.assertIn("та же запись", out)
        with open(dbc, encoding="ascii") as f:
            bare = self.put("bare.dbc", "".join(x for x in f if not x.startswith("CM_")))
        self.assertIn("скрипт не проверял", self.run_cli("verify", la, ra, "--dbc", bare, "--signal", "Pos")[1])

    def test_doubts_reach_dbc(self):
        """Грубый эталон: подтверждение печатает оговорки, DBC хранит их, чтение DBC возвращает."""
        js, ok, dbc = (os.path.join(self.dir.name, n) for n in ("f.json", "ok.json", "o.dbc"))
        layout = (16, 16, "intel", True, 0.05, 0.0)
        files = []
        for name, move, seed in (("a", MOVE1, 35), ("b", MOVE2, 36)):
            frames, ref = simple(move, seed, layout)
            rnd = random.Random(seed)
            files.append((self.put(name + ".log", "".join(f"({f.t:.6f}) can0 123#{f.data.hex()}\n" for f in frames)),
                          self.putref(name + ".csv", [(t, v + rnd.uniform(-6, 6)) for t, v in ref])))
        self.assertEqual(self.run_cli("search", *files[0], "-o", js, "--name", "Pos")[0], 0)
        code, text = self.run_cli("verify", *files[1], "--field", js, "-o", ok)
        self.assertEqual(code, 0, text)
        self.assertRegex(text, "подтверждены значения в пределах допуска, но не: .*младшая граница не доказана")
        self.assertEqual(self.run_cli("dbc", ok, "-o", dbc)[0], 0)
        with open(dbc, encoding="ascii") as f:
            text = f.read()
        self.assertRegex(text, "verified on a second recording, n=.*not distinguished; low boundary not proven")
        back = cs.parse_dbc(text)[0]
        with open(ok, encoding="utf-8") as f:
            c = json.load(f)
        for k in ("length_min", "length_max", "low_bits_unknown", "log_fp", "ref_fp"):
            self.assertEqual(back[k], c[k], k)


class TestDbc(unittest.TestCase):
    """Запись и обратное чтение DBC."""

    F = {"id": 0x18FF0210, "ext": True, "bus": "", "dlc": 8, "start": 12, "length": 13, "order": "motorola", "signed": False,
         "scale": 0.1, "offset": -150.0, "name": "A", "unit": "mm", "mux": None}

    def test_round_trip(self):
        """29-битный ID с битом 31, Motorola = @0, мультиплексор; чтение возвращает то же."""
        mx = {"start": 0, "length": 4, "order": "intel"}
        f1 = dict(self.F, mux=dict(mx, value=1))
        f2 = dict(self.F, mux=dict(mx, value=2), name="B", order="intel", signed=True, start=16)
        text = cs.make_dbc([f1, f2])
        self.assertIn(f"BO_ {0x98FF0210} MSG_18FF0210: 8 Vector__XXX", text)
        self.assertIn(" SG_ A m1 : 12|13@0+ (0.1,-150)", text)
        got = {c["name"]: c for c in cs.parse_dbc(text)}
        for f in (f1, f2):
            for k in ("id", "ext", "start", "length", "order", "signed", "scale", "offset", "mux", "dlc"):
                self.assertEqual(got[f["name"]][k], f[k], k)

    def test_errors(self):
        """Имя с пробелом или кириллицей, нулевой масштаб, выход за данные, пересечение — ошибка."""
        for bad in ([dict(self.F, name="a b")], [dict(self.F, name="Ось")], [dict(self.F, scale=0)],
                    [dict(self.F, dlc=2)], [self.F, dict(self.F, name="B")]):
            with self.assertRaises(ValueError):
                cs.make_dbc(bad)
        with self.assertRaises(cs.NotChecked):
            cs.parse_dbc("SIG_VALTYPE_ 100 X 1;\n")


if __name__ == "__main__":
    unittest.main()
