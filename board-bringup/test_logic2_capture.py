#!/usr/bin/env python3
"""Тесты logic2_capture.py: известные ответы, намеренно испорченные входы и поддельный сервер gRPC.

Запуск: python -X utf8 test_logic2_capture.py
Разбор CSV проверяется стандартной библиотекой. Тесты класса ServerTest требуют logic2-automation 2.4.51+
(его классы protobuf - те же, что у настоящего сервера); без пакета они ПРОПУСКАЮТСЯ, и это видно в выводе.
Настоящего Logic 2 и анализатора здесь нет: сервер подделан, сигналы построены программой.
"""
from __future__ import annotations

import contextlib
import csv
import io
import json
import random
import sys
import tempfile
import threading
import unittest
from concurrent import futures
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import logic2_capture as lc  # noqa: E402

try:
    import grpc
    from saleae.grpc import saleae_pb2 as pb
    from saleae.grpc import saleae_pb2_grpc as pb_grpc
    import saleae.automation as automation
    READY = hasattr(automation, "WaitTimeoutError")
    Base = pb_grpc.ManagerServicer
except ImportError:
    READY, Base = False, object

RATE = 10e6
UART = "uart;rx=0;baud=115200"
I2C = "i2c;sda=0;scl=1"


# --------------------------------------------------------------------------- построение сигналов


def uart_signal(data: bytes, baud: float, rate: float = RATE, low_shift: float = 0.0, parity: str = "none",
                gaps: dict | None = None) -> tuple[list, list]:
    """Сигнал UART 8N1/8E1/8O1. Возвращает (переключения [(время, уровень)], посылки [(начало, конец, байт)]).

    Время округлено до отсчётов rate. low_shift - задержка нарастаний, с (порог и RC линии).
    gaps: номер байта -> пауза перед ним, с.
    """
    bit, time = 1 / baud, 1e-3
    edges, frames, level = [(0.0, 1)], [], 1
    for index, value in enumerate(data):
        time += (gaps or {}).get(index, 0)
        bits = [0] + [value >> n & 1 for n in range(8)]
        if parity != "none":
            bits.append((value.bit_count() + (parity == "odd")) & 1)
        bits.append(1)
        for number, state in enumerate(bits):
            if state != level:
                moment = time + number * bit + (low_shift if state else 0)
                edges.append((round(moment * rate) / rate, state))
                level = state
        frames.append((time, time + (len(bits) - 0.1) * bit, value))
        time += len(bits) * bit
    return edges, frames


def write_digital(folder: Path, channels: dict[int, list], tail: str = "") -> None:
    """Записать digital.csv в виде, как у Logic 2: строка на каждое изменение любого канала. tail - добавка."""
    moments = sorted({time for edges in channels.values() for time, _ in edges})
    state = {channel: 1 for channel in channels}
    lookup = {channel: dict(edges) for channel, edges in channels.items()}
    with (folder / "digital.csv").open("w", newline="", encoding="utf-8") as stream:
        stream.write("Time [s]," + ",".join(f"Channel {c}" for c in channels) + "\n")
        for moment in moments:
            for channel in channels:
                state[channel] = lookup[channel].get(moment, state[channel])
            stream.write(f"{moment:.9f}," + ",".join("X" if state[c] is None else str(state[c]) for c in channels) + "\n")
        stream.write(tail)


def write_table(folder: Path, columns: list[str], rows: list[dict]) -> None:
    """Записать table.csv; columns - столбцы данных после name,type,start_time,duration."""
    with (folder / "table.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, ["name", "type", "start_time", "duration", *columns], restval="")
        writer.writeheader()
        writer.writerows(rows)


def uart_rows(frames: list, label: str = "uart0", errors: dict | None = None) -> list[dict]:
    """Строки таблицы для посылок UART; errors: номер байта -> framing | parity."""
    return [{"name": label, "type": "data", "start_time": f"{start:.9f}", "duration": f"{end - start:.9f}",
             "data": f"0x{value:02X}", "error": (errors or {}).get(index, "")}
            for index, (start, end, value) in enumerate(frames)]


def i2c_rows(items: list[tuple]) -> list[dict]:
    """Строки I2C из сокращений: ("start",), ("address", 0x50, чтение, ack), ("data", 0x12, ack), ("stop",)."""
    rows = []
    for index, item in enumerate(items):
        row = {"name": "i2c0", "type": item[0], "start_time": f"{index * 1e-4:.9f}", "duration": "0.00008"}
        if item[0] == "address":
            row.update(address=f"0x{item[1]:02X}", read=str(item[2]).lower(), ack=str(item[3]).lower())
        elif item[0] == "data":
            row.update(data=f"0x{item[1]:02X}", ack=str(item[2]).lower())
        rows.append(row)
    return rows


RANDOM_BYTES = random.Random(7).randbytes(300)


class Case(unittest.TestCase):
    """Общая часть: временная папка и запуск main с перехватом вывода."""

    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.folder = Path(holder.name)

    def run_main(self, *argv: str) -> tuple[int, str]:
        """Вернуть (код выхода, весь вывод); отказ argparse - тоже код."""
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            try:
                code = lc.main([str(item) for item in argv])
            except SystemExit as stop:
                code = stop.code
        return code, output.getvalue()

    def check(self, code: int, text: str, *argv: str) -> str:
        """Проверить код выхода и присутствие text в выводе."""
        got, output = self.run_main(*argv)
        self.assertEqual(got, code, output)
        self.assertIn(text, output)
        return output


class SettingsTest(Case):
    """Разбор --analyzer: точные тексты для сервера и отказ на всём незнакомом."""

    def test_exact_server_texts(self):
        item = lc.parse_analyzer("uart;rx=3;baud=9600;parity=even;stop=2;bits=8;label=от привода", 0)
        self.assertEqual(item.name, "Async Serial")
        self.assertEqual(item.label, "от привода")
        self.assertEqual(item.settings, {
            "Input Channel": 3, "Bit Rate (Bits/s)": 9600, "Parity Bit": "Even Parity Bit",
            "Stop Bits": "2 Stop Bits", "Bits per Frame": "8 Bits per Transfer (Standard)"})
        full = lc.parse_analyzer("can;CAN=1;Bit Rate (Bits/s)=500k;Inverted (CAN High)=yes", 0)
        self.assertEqual(full.settings, {"CAN": 1, "Bit Rate (Bits/s)": 500000, "Inverted (CAN High)": True})

    def test_one_bit_text_differs(self):
        """У UART и SPI текст для одного бита разный - так в исходниках анализаторов."""
        self.assertEqual(lc.parse_analyzer("uart;rx=0;baud=1;bits=1", 0).settings["Bits per Frame"],
                         "1 Bit per Transfer")
        self.assertEqual(lc.parse_analyzer("spi;miso=0;clk=1;bits=1", 0).settings["Bits per Transfer"],
                         "1 Bits per Transfer")

    def test_rejections(self):
        for text, reason in {
            "usart;rx=0": "неизвестный анализатор",
            "uart;rx=0;baud=9600;pairity=even": "неизвестная настройка 'pairity'",
            "can;rx=0;baud=500k;Inverted=yes": "неизвестная настройка 'Inverted'",
            "uart;rx=0;baud=9600;parity=Even": "нет значения 'Even'",
            "uart;rx=0": "не задано: baud",
            "uart;rx=0;baud=9600;baud=19200": "задана дважды",
            "uart;rx=0;baud=9600;Bit Rate (Bits/s)=19200": "задана дважды",
            "uart;rx=D0;baud=9600": "нужен номер канала",
            "uart;rx=0;baud=fast": "нужно число",
            "can;rx=0;baud=5k": "вне диапазона",
            "uart;rx=0;baud=9600;Use Autobaud=yes": "скрывает неверную скорость",
            "i2c;sda=1;scl=1": "один канал назначен двум",
            "spi;clk=1": "хотя бы один из каналов",
            "uart;rx": "нужно имя=значение",
            "uart;rx=0;baud=9600;hz=5": "неизвестная настройка 'hz'",
        }.items():
            with self.subTest(text), self.assertRaises(lc.NotChecked) as caught:
                lc.parse_analyzer(text, 0)
            self.assertIn(reason, str(caught.exception))

    def test_equal_labels(self):
        with self.assertRaises(lc.NotChecked):
            lc.parse_analyzers(["uart;rx=0;baud=9600;label=a", "uart;rx=1;baud=9600;label=a"])

    def test_numbers(self):
        self.assertEqual(lc.parse_number("10M"), 1e7)
        self.assertAlmostEqual(lc.parse_number("100n"), 1e-7)
        for text in ("", "-1", "nan", "inf", "5x"):
            with self.assertRaises(ValueError):
                lc.parse_number(text)

    def test_minutes_are_not_milliseconds(self):
        for extra in (["--seconds", "5m"], ["--seconds", "5", "--timeout", "5m"]):
            self.check(2, "m - это милли", "capture", "--out", self.folder / "x", "--rate", "10M",
                       "--analyzer", UART, *extra)

    def test_settings_mode(self):
        self.check(0, "'Bit Rate (Bits/s)'", "settings")


class UartTest(Case):
    """Скорость, ошибки, паузы UART по готовым CSV."""

    def make(self, data=RANDOM_BYTES, real=115200.0, errors=None, tail="", **signal):
        edges, frames = uart_signal(data, real, **signal)
        write_digital(self.folder, {0: edges}, tail)
        write_table(self.folder, ["data", "error"], uart_rows(frames, errors=errors))

    def parse(self, code, text, *extra, analyzer=UART):
        return self.check(code, text, "parse", self.folder, "--analyzer", analyzer, *extra)

    def test_good(self):
        self.make()
        self.parse(0, "байт 300, ошибок кадра 0", "--rate", "10M")

    def test_measured_value(self):
        """Известный ответ: передатчик ушёл на +1,5% - измерено 116928 с точностью лучше 0,2%."""
        edges, _ = uart_signal(RANDOM_BYTES, 116928)
        bit, _, frames = lc.measure_bit(edges, 9, False)
        self.assertAlmostEqual(1 / bit, 116928, delta=230)
        self.assertEqual(frames, 300)

    def test_edge_delay_does_not_shift_result(self):
        """Нарастания запаздывают на 20% бита - ширины импульсов врут, а скорость измерена верно."""
        edges, _ = uart_signal(RANDOM_BYTES, 115200, low_shift=0.2 / 115200)
        bit, _, _ = lc.measure_bit(edges, 9, False)
        self.assertAlmostEqual(bit * 115200, 1, delta=0.002)

    def test_edges_off_grid(self):
        """Случайные переключения не похожи на UART: измеренной скорости быть не должно."""
        source, time, edges = random.Random(3), 0.0, [(0.0, 1)]
        for index in range(600):
            time += source.uniform(5e-6, 60e-6)
            edges.append((time, index & 1))
        with self.assertRaises(lc.NotChecked):
            lc.measure_bit(edges, 9, False)

    def test_inverted_line(self):
        edges, _ = uart_signal(RANDOM_BYTES, 115200)
        bit, _, frames = lc.measure_bit([(t, 1 - s) for t, s in edges], 9, True)
        self.assertAlmostEqual(bit * 115200, 1, delta=0.002)
        self.assertEqual(frames, 300)

    def test_wrong_speed(self):
        self.make(real=119000)
        self.parse(1, "отклонение +3.30%", "--rate", "10M")

    def test_faster_line(self):
        self.make(real=230400)
        self.parse(1, "НЕТ uart0: измерено 230", "--rate", "10M")

    def test_double_bit_is_ambiguous(self):
        """В кадре 0x66 уровни меняются только через два бита: скорость одними фронтами не доказать."""
        self.make(data=b"\x66" * 200, real=57600)
        self.parse(2, "в 2 раза ниже", "--rate", "10M")

    def test_low_rate_is_not_proof(self):
        self.make(rate=500e3)
        self.parse(2, "точности не хватает", "--rate", "500k")

    def test_unknown_rate(self):
        self.make()
        self.parse(2, "частота захвата неизвестна")

    def test_framing_and_parity(self):
        self.make(errors={5: "framing", 9: "parity", 10: "parity"})
        self.parse(1, "ошибок кадра 1, чётности 2", "--rate", "10M")

    def cut_start(self, errors, broken_stop=None, data=RANDOM_BYTES, **signal):
        """Запись, начатая посреди потока: первая строка digital.csv уже внутри обмена, покоя в начале нет.

        broken_stop - номер байта, у которого стоп-бит 8N1 в середине провален: настоящая ошибка кадра на линии.
        """
        edges, frames = uart_signal(data, 115200, **signal)
        if broken_stop is not None:
            stop = frames[broken_stop][0] + 9 / 115200
            edges = sorted(edges + [(stop + 0.3 / 115200, 0), (stop + 0.7 / 115200, 1)])
        write_digital(self.folder, {0: edges[2:]})
        write_table(self.folder, ["data", "error"], uart_rows(frames, errors=errors))

    def test_start_inside_byte(self):
        """Ошибки до синхронизации - не проверено; поздние и после паузы - настоящие."""
        self.cut_start({0: "framing", 3: "framing"})
        self.parse(2, "началась не с паузы", "--rate", "10M")
        self.cut_start({0: "framing", 200: "framing"}, broken_stop=200)
        self.parse(1, "ошибок кадра 2", "--rate", "10M")
        self.cut_start({6: "framing"}, gaps={5: 1e-3})
        self.parse(1, "ошибок кадра 1", "--rate", "10M")

    def test_wrong_parity_in_busy_stream(self):
        """Поток без пауз, снятый с середины, с неверной чётностью: ошибки при любом начале - код 1, а не 2."""
        errors = {n: "parity" for n in range(0, 300, 2)}
        for real, chosen in (("none", "even"), ("even", "odd"), ("odd", "even")):
            with self.subTest(real=real, chosen=chosen):
                self.cut_start(errors, parity=real)
                self.parse(1, "чётности 150", "--rate", "10M", analyzer=f"{UART};parity={chosen}")

    def test_healthy_stream_never_in_step(self):
        """Повтор блока без пауз: анализатор может не попасть в такт до конца записи, но линия исправна - код 2."""
        self.cut_start({n: "framing" for n in range(0, 300, 3)}, data=b"\x12\xA5\x3C" * 100, parity="even")
        self.parse(2, "объяснимы стартом посреди байта", "--rate", "10M", analyzer=UART + ";parity=even")

    def test_first_burst_from_mid_byte_is_not_measured(self):
        """Исправный обмен с паузами между байтами, снятый с середины байта или с разрывом: узел не обвиняется."""
        source, seen = random.Random(11), 0
        analyzer = lc.parse_analyzer(UART + ";parity=even", 0)
        for _ in range(300):
            gaps = {n: source.uniform(0, 0.5) / 115200 + (1e-3 if n % 8 == 0 else 0) for n in range(1, 40)}
            edges, _ = uart_signal(source.randbytes(40), 115200, parity="even", gaps=gaps)
            first = source.randrange(2, 16)
            cut = edges[first:]
            hole = edges[:first + 30] + [(edges[first + 30][0], None)] + edges[first + 31:]
            for record in (cut, hole):
                found, total, strange = lc.measure_bursts(analyzer, record, RATE)
                self.assertEqual(strange, 0)
                self.assertEqual([item for item in found if abs(item[0]) - item[1] > 0.02], [])
                seen += total > len(found) >= 3
        self.assertGreater(seen, 300)  # остальные пачки при этом измерены

    def test_first_byte_error_after_idle_is_real(self):
        self.make(errors={0: "framing"})
        self.parse(1, "ошибок кадра 1", "--rate", "10M")

    def test_tolerance_is_fraction(self):
        self.make(real=150000)
        for value in ("2", "0.06", "0"):
            self.parse(2, "это доля, а не проценты", "--rate", "10M", "--tolerance", value)

    def two_nodes(self, second):
        """Запросы ведущего на 115200 и ответы второго узла на скорости second по одной паре."""
        edges, frames, shift = [(0.0, 1)], [], 0.0
        for turn in range(20):
            for count, baud in ((12, 115200), (6, second)):
                part, sent = uart_signal(RANDOM_BYTES[turn:turn + count], baud)
                edges += [(round((t + shift) * RATE) / RATE, s) for t, s in part[1:]]
                frames += [(a + shift, b + shift, v) for a, b, v in sent]
                shift = frames[-1][1] + 1e-3
        write_digital(self.folder, {0: edges})
        write_table(self.folder, ["data", "error"], uart_rows(frames))

    def test_node_hidden_in_average(self):
        self.two_nodes(120384)
        output = self.parse(1, "один из узлов линии ушёл", "--rate", "10M")
        self.assertIn("ДА  uart0: измерено", output)  # среднее при этом в допуске
        self.assertRegex(output, r"худшая на .*\+4\.[3-7]")
        self.two_nodes(116000)
        self.parse(0, "пачек измерено по отдельности", "--rate", "10M")

    def test_parity_frame_length(self):
        self.make(parity="even")
        self.parse(0, "кадров 300", "--rate", "10M", analyzer=UART + ";parity=even")

    def test_gap(self):
        self.make(gaps={100: 0.25})
        self.parse(1, "наибольшая пауза 0.25", "--rate", "10M", "--max-gap", "0.1")
        self.parse(0, "пачек (пауза больше 0.304 мс) 2", "--rate", "10M", "--max-gap", "0.3")

    def test_silent_line(self):
        write_digital(self.folder, {0: [(0.0, 1)]})
        write_table(self.folder, ["data"], [])
        self.parse(2, "линия не переключалась", "--rate", "10M")

    def test_few_bytes(self):
        self.make(data=b"\x55")
        self.parse(2, "скорость не измерена", "--rate", "10M")

    def test_recording_hole(self):
        edges, frames = uart_signal(RANDOM_BYTES, 115200)
        middle = edges[500][0]
        write_digital(self.folder, {0: edges[:500] + [(middle, None)] + edges[520:]})
        write_table(self.folder, ["data", "error"], uart_rows(frames))
        self.parse(2, "разрывы (X)", "--rate", "10M")

    def test_final_x_is_just_end(self):
        self.make(tail="9.0,X\n")
        self.parse(0, "подтверждено", "--rate", "10M")

    def test_one_sample_spikes(self):
        edges, frames = uart_signal(RANDOM_BYTES, 115200)
        end = edges[-1][0] + 1e-3
        edges += [(end, 0), (end + 1e-7, 1), (end + 1e-3, 0)]
        write_digital(self.folder, {0: edges})
        write_table(self.folder, ["data", "error"], uart_rows(frames))
        self.parse(2, "шириной в один отсчёт 1", "--rate", "10M")

    def test_label_missing(self):
        self.make()
        self.parse(2, "нет строк с этой меткой; есть ['uart0']", "--rate", "10M", analyzer=UART + ";label=другая")

    def test_simulation_mark_survives(self):
        self.make()
        (self.folder / "report.json").write_text('{"simulation": true, "rate": 1e7}', encoding="utf-8")
        self.parse(2, "симулятор")


class RtuTest(Case):
    """Кадры Modbus RTU из байтов UART."""
    REQUEST = bytes.fromhex("01030000000ac5cd")  # чтение 10 регистров, CRC C5 CD
    ANSWER = bytes.fromhex("010302002a")

    def make(self, frames, baud=19200, pause=5e-3):
        data, gaps = b"", {}
        for frame in frames:
            if data:
                gaps[len(data)] = pause
            data += frame
        edges, sent = uart_signal(data, baud, parity="even", gaps=gaps)
        write_digital(self.folder, {0: edges})
        write_table(self.folder, ["data", "error"], uart_rows(sent))

    def parse(self, code, text, baud=19200):
        return self.check(code, text, "parse", self.folder, "--rate", "10M", "--rtu",
                          "--analyzer", f"uart;rx=0;baud={baud};parity=even")

    def test_crc(self):
        self.assertEqual(lc.crc16_modbus(b"123456789"), 0x4B37)
        self.assertEqual(lc.crc16_modbus(self.REQUEST), 0)

    def test_both_directions(self):
        answer = self.ANSWER + lc.crc16_modbus(self.ANSWER).to_bytes(2, "little")
        self.make([self.REQUEST, answer] * 10)
        self.parse(0, "кадров RTU 20, неверных 0")

    def test_short_pause_above_19200(self):
        """Пауза 3,5 символа вместо 1,75 мс: верные кадры не объявляются неверными, испорченный не теряется."""
        answer = self.ANSWER + lc.crc16_modbus(self.ANSWER).to_bytes(2, "little")
        for baud, pause in ((115200, 0.5e-3), (115200, 1e-3), (38400, 1.1e-3)):
            with self.subTest(baud=baud, pause=pause):
                self.make([self.REQUEST, answer] * 20, baud, pause)
                self.parse(0, "кадров RTU 40, неверных 0", baud)
                self.make([self.REQUEST, answer, self.ANSWER + b"\0\0", answer] * 5, baud, pause)
                self.parse(1, "кадров RTU 20, неверных 5", baud)
        self.make([self.ANSWER + b"\0\0"] * 20, 115200, 0.5e-3)
        self.parse(1, "кадров RTU 20, неверных 20", 115200)

    def test_long_glued_stream(self):
        """Тысячи кадров без длинной паузы: разделение не рекурсивное и не упирается в предел стека."""
        cuts = [(8 * n, True) for n in range(1, 3000)]
        self.assertEqual(lc.split_rtu(self.REQUEST * 3000, cuts), [self.REQUEST] * 3000)

    def test_exception_answers(self):
        refusal = b"\x01\x83\x02"
        self.make([self.REQUEST, refusal + lc.crc16_modbus(refusal).to_bytes(2, "little")] * 10)
        self.parse(1, "исключением Modbus 10")

    def test_bad_crc_inside(self):
        self.make([self.REQUEST, b"\x01\x03\x02\x00\x2a\x00\x00", self.REQUEST] * 4)
        self.parse(1, "номер 1: 01 03 02 00 2a 00 00")

    def test_cut_edge_frame(self):
        self.make([self.REQUEST[3:]] + [self.REQUEST] * 9)
        self.parse(2, "все на краю записи")


class OtherProtocolsTest(Case):
    """I2C, CAN, SPI, Modbus по строкам таблицы."""

    def judge(self, code, text, analyzer, columns, rows, *extra):
        wave = [(n * 1e-4, n & 1) for n in range(40)]
        channels = lc.parse_analyzer(analyzer, 0).channels().values()
        write_digital(self.folder, {channel: wave for channel in channels})
        write_table(self.folder, columns, rows)
        return self.check(code, text, "parse", self.folder, "--rate", "10M", "--analyzer", analyzer, *extra)

    def i2c(self, code, text, items, *extra):
        return self.judge(code, text, I2C, ["address", "read", "ack", "data", "error"], i2c_rows(items), *extra)

    def test_sample_rate_rule(self):
        """parse и open тоже не подтверждают обмен, снятый слишком редко или с неизвестной частотой."""
        good = i2c_rows([("address", 0x50, False, True), ("data", 1, True), ("stop",)])
        columns = ["address", "read", "ack", "data", "error"]
        self.judge(0, "подтверждено", I2C, columns, good)
        self.judge(2, "нужно от 2e+06", I2C, columns, good, "--rate", "1M")
        self.judge(2, "нужно от 1.2e+07", I2C + ";hz=1.2M", columns, good)
        self.check(2, "частота захвата неизвестна", "parse", self.folder, "--analyzer", I2C)

    def test_i2c_good_read(self):
        """NACK последнего прочитанного байта ставит ведущий - это норма."""
        self.i2c(0, "конец чтения по NACK (норма) 1", [
            ("start",), ("address", 0x50, False, True), ("data", 0, True), ("start",),
            ("address", 0x50, True, True), ("data", 1, True), ("data", 2, False), ("stop",)])

    def test_i2c_absent_device(self):
        silent = [("start",), ("address", 0x3C, False, False), ("stop",)]
        self.i2c(1, "NACK адреса {'0x3C': 2}", silent * 2)
        self.i2c(0, "допустимо NACK 2", silent * 2 + [("address", 0x3C, False, True), ("stop",)], "--max-nack", "2")

    def test_i2c_write_refused(self):
        self.i2c(1, "NACK данных 1", [("address", 0x50, False, True), ("data", 1, False), ("stop",)])

    def test_i2c_broken_and_empty(self):
        rows = i2c_rows([("address", 0x50, False, True), ("data", 1, True)])
        rows[1].update(ack="", error="missing ack/nak")
        self.judge(1, "оборванных байт 1", I2C, ["address", "read", "ack", "data", "error"], rows)
        self.i2c(2, "нет ни одного адреса", [("start",), ("stop",)])

    def test_i2c_strange_flag(self):
        rows = i2c_rows([("address", 0x50, False, True)])
        rows[0]["ack"] = "ACK"
        self.judge(2, "непонятное логическое значение", I2C, ["address", "read", "ack", "data"], rows)

    def test_can(self):
        def rows(ack, error=False):
            kinds = [("identifier_field", {"identifier": "0x00000000000001A0"}), ("ack_field", {"ack": ack})]
            kinds += [("can_error", {})] if error else []
            return [{"name": "can0", "type": kind, "start_time": n * 1e-3, "duration": 1e-4, **more}
                    for n, (kind, more) in enumerate(kinds)]
        spec = "can;rx=0;baud=500k"
        self.judge(0, "кадров 1, ошибок 0, без ACK 0", spec, ["identifier", "ack"], rows("true"))
        self.judge(1, "без ACK 1", spec, ["identifier", "ack"], rows("false"))
        self.judge(1, "ошибок 1", spec, ["identifier", "ack"], rows("true", True))
        self.assertIn("CRC кадров не сверена", self.judge(0, "", spec, ["identifier", "ack"], rows("true")))
        broken = [dict(rows("true")[0], start_time=n * 1e-3) for n in (-2, -1)] + rows("true")
        self.judge(2, "без поля ACK 2", spec, ["identifier", "ack"], broken)

    def test_spi_never_confirms_alone(self):
        def rows(kind):
            return [{"name": "spi0", "type": kind, "start_time": 0, "duration": 1e-6}]
        self.judge(2, "данные сверьте сами", "spi;miso=0;clk=1", ["miso"], rows("result"))
        self.judge(1, "ошибок полярности такта 1", "spi;miso=0;clk=1", ["miso"], rows("error"))

    def test_modbus(self):
        def rows(value):
            return [{"name": "modbus0", "type": "v1frame", "start_time": 0, "duration": 1e-3, "value": value}]
        spec = "modbus;rx=0;mode=rtu-client;baud=19200;parity=even"
        self.judge(1, "неверных контрольных сумм 1", spec, ["value"],
                   rows("DeviceID: 0x01, Func: Read Holding Registers (0x03), ChkSum: 0x1 (Invalid Checksum!)"))
        self.judge(1, "исключением Modbus 1", spec, ["value"], rows("DeviceID: 0x01, Func: Read Coils [NACK] (0x01)"))

    def test_damaged_files(self):
        good = "Time [s],Channel 0,Channel 1\n0.0,1,1\n"
        table = "name,type,start_time,duration\n"
        for digital, text in {
            "": "первый столбец", "Time [s],Channel 0\n0.0,1\n": "столбец 'Channel 1' не найден",
            good + "0.0,0,1\n": "время не растёт", good + "0.1,2,1\n": "испорченная строка",
            good + "0.1,0\n": "испорченная строка", "Time [s],Channel 0,Channel 1\n": "ни одной строки",
        }.items():
            with self.subTest(text):
                (self.folder / "digital.csv").write_text(digital, encoding="utf-8")
                (self.folder / "table.csv").write_text(table, encoding="utf-8")
                self.check(2, text, "parse", self.folder, "--analyzer", I2C)
        (self.folder / "digital.csv").write_text(good, encoding="utf-8")
        (self.folder / "table.csv").write_text("a,b\n", encoding="utf-8")
        self.check(2, "нужны столбцы", "parse", self.folder, "--analyzer", I2C)
        (self.folder / "table.csv").unlink()
        self.check(2, "table.csv не прочитан", "parse", self.folder, "--analyzer", I2C)


# --------------------------------------------------------------------------- поддельный сервер


class FakeServer(Base):
    """Сервер с настоящим протоколом saleae.proto. Запоминает запросы, пишет CSV, умеет отказывать.

    faults: имя вызова -> (код ошибки, текст) в том виде, как их шлёт Logic 2 (статус ABORTED, "код: текст");
    "silent_export" - ответить успехом, не записав файлы; "hang" - захват не кончается до StopCapture.
    """

    def __init__(self):
        self.calls: list[tuple[str, object]] = []
        self.faults: dict = {}
        self.stopped = threading.Event()
        self.devices = [pb.Device(device_id="REAL8", device_type=pb.DEVICE_TYPE_LOGIC_PRO_8)]
        self.labels: list[str] = []

    def _enter(self, name, request, context):
        """Записать вызов и, если заказано, оборвать его ошибкой."""
        self.calls.append((name, request))
        if name in self.faults:
            code, text = self.faults[name]
            context.abort(grpc.StatusCode.ABORTED, f"{code}: {text}")

    def names(self):
        return [name for name, _ in self.calls]

    def request(self, name):
        return next(request for called, request in self.calls if called == name)

    def GetAppInfo(self, request, context):
        return pb.GetAppInfoReply(app_info=pb.AppInfo(
            api_version=pb.Version(major=pb.THIS_API_VERSION_MAJOR), application_version="fake", launch_pid=1))

    def GetDevices(self, request, context):
        self._enter("GetDevices", request, context)
        devices = list(self.devices)
        if request.include_simulation_devices:
            devices.append(pb.Device(device_id="F4241", device_type=pb.DEVICE_TYPE_LOGIC_PRO_16, is_simulation=True))
        return pb.GetDevicesReply(devices=devices)

    def StartCapture(self, request, context):
        self._enter("StartCapture", request, context)
        return pb.StartCaptureReply(capture_info=pb.CaptureInfo(capture_id=77))

    def WaitCapture(self, request, context):
        self._enter("WaitCapture", request, context)
        if "hang" in self.faults:
            self.stopped.wait(10)
        return pb.WaitCaptureReply()

    def StopCapture(self, request, context):
        self._enter("StopCapture", request, context)
        self.stopped.set()
        return pb.StopCaptureReply()

    def LoadCapture(self, request, context):
        self._enter("LoadCapture", request, context)
        return pb.LoadCaptureReply(capture_info=pb.CaptureInfo(capture_id=78))

    def SaveCapture(self, request, context):
        self._enter("SaveCapture", request, context)
        Path(request.filepath).write_bytes(b"fake sal")
        return pb.SaveCaptureReply()

    def CloseCapture(self, request, context):
        self._enter("CloseCapture", request, context)
        return pb.CloseCaptureReply()

    def AddAnalyzer(self, request, context):
        self._enter("AddAnalyzer", request, context)
        self.labels.append(request.analyzer_label)
        return pb.AddAnalyzerReply(analyzer_id=500 + len(self.labels))

    def ExportRawDataCsv(self, request, context):
        self._enter("ExportRawDataCsv", request, context)
        if "silent_export" not in self.faults:
            self.edges, self.frames = uart_signal(RANDOM_BYTES, 115200)
            write_digital(Path(request.directory), {c: self.edges for c in request.logic_channels.digital_channels})
        return pb.ExportRawDataCsvReply()

    def ExportDataTableCsv(self, request, context):
        self._enter("ExportDataTableCsv", request, context)
        write_table(Path(request.filepath).parent, ["data", "error"],
                    [row for label in self.labels for row in uart_rows(self.frames, label)])
        return pb.ExportDataTableCsvReply()


@unittest.skipUnless(READY, "нет logic2-automation 2.4.51+: обмен с сервером НЕ проверен")
class ServerTest(Case):
    """Полный путь через настоящий клиент Saleae и протокол gRPC к поддельному серверу."""

    def setUp(self):
        super().setUp()
        self.fake = FakeServer()
        self.server = grpc.server(futures.ThreadPoolExecutor(4))
        pb_grpc.add_ManagerServicer_to_server(self.fake, self.server)
        self.port = self.server.add_insecure_port("127.0.0.1:0")
        self.server.start()
        self.addCleanup(lambda: self.server.stop(None).wait())
        self.out = self.folder / "out"

    def capture(self, code, text, *extra, analyzer=UART):
        return self.check(code, text, "capture", "--out", self.out, "--port", self.port, "--rate", "10M",
                          "--seconds", "0.5", "--analyzer", analyzer, *extra)

    def test_timed_capture(self):
        self.capture(0, "записано 0.5 с, частота 1e+07, порог 3.3", "--threshold", "3.3", "--glitch", "0=200n")
        start = self.fake.request("StartCapture")
        device = start.logic_device_configuration
        self.assertEqual(start.device_id, "REAL8")
        self.assertEqual(list(device.logic_channels.digital_channels), [0])
        self.assertEqual(device.digital_sample_rate, 10_000_000)
        self.assertEqual(device.digital_threshold_volts, 3.3)
        self.assertEqual(device.glitch_filters[0].channel_index, 0)
        self.assertAlmostEqual(device.glitch_filters[0].pulse_width_seconds, 2e-7)
        self.assertEqual(start.capture_configuration.timed_capture_mode.duration_seconds, 0.5)
        added = self.fake.request("AddAnalyzer")
        self.assertEqual((added.capture_id, added.analyzer_name, added.analyzer_label), (77, "Async Serial", "uart0"))
        self.assertEqual(added.settings["Bit Rate (Bits/s)"].int64_value, 115200)
        table = self.fake.request("ExportDataTableCsv")
        self.assertEqual([(a.analyzer_id, a.radix_type) for a in table.analyzers], [(501, pb.RADIX_TYPE_HEXADECIMAL)])
        self.assertTrue(Path(table.filepath).is_absolute())
        # .sal сохраняется до анализаторов, захват закрывается последним.
        self.assertEqual(self.fake.names(), ["GetDevices", "StartCapture", "WaitCapture", "SaveCapture", "AddAnalyzer",
                                             "ExportRawDataCsv", "ExportDataTableCsv", "CloseCapture"])
        report = json.loads((self.out / "report.json").read_text(encoding="utf-8"))
        self.assertEqual((report["exit_code"], report["numbers"]["uart0.bytes"]), (0, 300))

    def test_trigger_request(self):
        self.capture(0, "подтверждено", "--threshold", "1.8", "--trigger", "0=falling", "--link", "1=low",
                     "--pre", "0.01")
        mode = self.fake.request("StartCapture").capture_configuration.digital_capture_mode
        self.assertEqual((mode.trigger_type, mode.trigger_channel_index), (pb.DIGITAL_TRIGGER_TYPE_FALLING, 0))
        self.assertEqual((mode.after_trigger_seconds, mode.trim_data_seconds), (0.5, 0.01))
        self.assertEqual([(link.channel_index, link.state) for link in mode.linked_channels],
                         [(1, pb.DIGITAL_TRIGGER_LINKED_CHANNEL_STATE_LOW)])

    def test_trigger_never_fires(self):
        self.fake.faults["hang"] = True
        self.capture(2, "триггер не сработал", "--threshold", "3.3", "--trigger", "0=rising", "--timeout", "0.3")
        self.assertEqual(self.fake.names()[-3:], ["StopCapture", "SaveCapture", "CloseCapture"])
        self.assertTrue((self.out / "capture.sal").is_file())

    def test_simulator_is_never_proof(self):
        self.capture(2, "симулятор", "--threshold", "3.3", "--simulate", "logic-pro-16")
        self.assertEqual(self.fake.request("StartCapture").device_id, "F4241")
        self.check(2, "симулятор", "parse", self.out, "--analyzer", UART)
        self.check(2, "симулятор", "open", self.out / "capture.sal", "--out", self.folder / "again", "--port",
                   self.port, "--analyzer", UART, "--rate", "10M")

    def test_server_errors(self):
        """Ошибка любого вызова - код 2, её текст виден, открытый захват закрыт."""
        for call, number, text in (("StartCapture", 51, "USB read timeout"), ("WaitCapture", 52, "buffer filled"),
                                   ("AddAnalyzer", 10, "Invalid setting: Foo"), ("ExportDataTableCsv", 21, "disk full")):
            with self.subTest(call):
                self.fake.calls.clear()
                self.fake.faults = {call: (number, text)}
                self.out = self.folder / call
                self.capture(2, text, "--threshold", "3.3")
                self.assertEqual("CloseCapture" in self.fake.names(), call != "StartCapture")
                # После сбоя захвата файл .sal не создаётся, после сбоя разбора - уже лежит на диске.
                self.assertEqual((self.out / "capture.sal").exists(), call in ("AddAnalyzer", "ExportDataTableCsv"))

    def test_files_on_other_computer(self):
        self.fake.faults["silent_export"] = True
        self.fake.frames = []
        self.capture(2, "нет или он пуст", "--threshold", "3.3")

    def test_refused_before_start(self):
        """Всё, что видно заранее, отвергается до запуска захвата."""
        for text, extra in {
            "задайте --threshold": [],
            "мала, нужно от 4e+08": ["--threshold", "3.3", "--analyzer", "uart;rx=1;baud=100M"],
            "задайте ожидаемую частоту такта": ["--threshold", "3.3", "--analyzer", "spi;miso=1;clk=2"],
            "не записываются": ["--threshold", "3.3", "--channels", "1,2"],
            "сотрёт сам сигнал": ["--threshold", "3.3", "--glitch", "0=5u"],
            "только вместе с --trigger": ["--threshold", "3.3", "--link", "1=low"],
            "каналы 0..7": ["--threshold", "3.3", "--channels", "0,9"],
            "подошло 0": ["--threshold", "3.3", "--device", "NONE"],
        }.items():
            with self.subTest(text):
                self.out = self.folder / str(len(text))
                self.capture(2, text, *extra)
                self.assertNotIn("StartCapture", self.fake.names())

    def test_device_choice(self):
        self.fake.devices.append(pb.Device(device_id="B", device_type=pb.DEVICE_TYPE_LOGIC_8))
        self.capture(2, "подошло 2", "--threshold", "3.3")
        self.out = self.folder / "second"
        self.capture(2, "порог постоянный", "--threshold", "3.3", "--device", "B")
        self.out = self.folder / "third"
        self.capture(0, "подтверждено", "--device", "B")
        self.fake.devices = [pb.Device(device_id="M", device_type=pb.DEVICE_TYPE_LOGIC_MSO)]
        self.out = self.folder / "mso"
        self.capture(2, "LOGIC_MSO этим скриптом не поддержан")

    def test_old_files_are_not_reused(self):
        self.out.mkdir()
        (self.out / "digital.csv").write_text("старое", encoding="utf-8")
        self.capture(2, "не пуста", "--threshold", "3.3")
        self.assertEqual(self.fake.names(), [])

    def test_open_sal(self):
        source = self.folder / "old.sal"
        arguments = ("open", source, "--out", self.out, "--port", self.port, "--analyzer", UART, "--rate", "10M")
        self.check(2, "нет файла", *arguments)
        source.write_bytes(b"x")
        self.out = self.folder / "again"
        self.check(0, "подтверждено", "open", source, "--out", self.out, "--port", self.port, "--analyzer", UART,
                   "--rate", "10M")
        self.assertEqual(Path(self.fake.request("LoadCapture").filepath), source.resolve())
        self.assertEqual(self.fake.names()[-1], "CloseCapture")

    def test_no_server(self):
        self.server.stop(None).wait()
        self.capture(2, "недоступен", "--threshold", "3.3")


if __name__ == "__main__":
    unittest.main(verbosity=2)
