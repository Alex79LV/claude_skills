#!/usr/bin/env python3
"""Захват логическим анализатором Saleae по команде: снять, декодировать, выгрузить, проверить числами.

Режимы:
  capture  - снять захват устройством (или симулятором), сохранить .sal, декодировать, выгрузить CSV, проверить;
  open     - открыть готовый .sal и сделать то же без захвата;
  parse    - проверить уже выгруженные digital.csv и table.csv; библиотека Saleae и сервер не нужны;
  settings - показать известные анализаторы, имена настроек и допустимые значения.

Для capture и open нужны Python-пакет logic2-automation (не ниже 2.4.51) и сервер автоматизации:
окно Logic 2 или сервер без окна из самого пакета. Остальное - стандартная библиотека.

Железо: скрипт только СЛУШАЕТ линии (входы анализатора), на линии ничего не выдаёт.
Порядок подключения земли и пределы напряжений - в LOGIC2.md, раздел "До подключения щупов".

Коды выхода: 0 - всё проверенное подтверждено; 1 - найдено расхождение (ошибки кадра, NACK, не та скорость);
2 - не проверено (нет устройства, нет данных, симулятор, ошибка настройки или сервера).
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path

EXIT_OK, EXIT_BAD, EXIT_UNKNOWN = 0, 1, 2

# Погрешность опорного генератора Logic 8 / Pro 8 / Pro 16: +-50 ppm (статья Saleae "Time Measurement Error").
CLOCK_ERROR = 50e-6
# Серийные номера симуляторов из тестов репозитория logic2-automation (start_capture_test.py).
SIMULATORS = {"logic-8": "F4243", "logic-pro-8": "F4244", "logic-pro-16": "F4241"}
SAL_NAME, DIGITAL_NAME, TABLE_NAME, REPORT_NAME = "capture.sal", "digital.csv", "table.csv", "report.json"


class NotChecked(Exception):
    """Проверка невозможна; текст - причина для пользователя. Ведёт к коду выхода 2."""


# --------------------------------------------------------------------------- анализаторы и их настройки


@dataclass(frozen=True)
class Setting:
    """Одна настройка анализатора.

    kind: channel | int | bool | choice. short - короткое имя для командной строки.
    choices - короткое значение -> точный текст, который ждёт сервер. low/high - границы для int.
    """
    kind: str
    short: str
    required: bool = False
    choices: dict = field(default_factory=dict)
    low: int = 0
    high: int = 0


def _bits(one: str) -> dict:
    """Список значений "сколько бит в посылке" 1..64; one - текст для одного бита (у UART и SPI он разный)."""
    table = {str(n): f"{n} Bits per Transfer" for n in range(1, 65)}
    table["1"] = one
    table["8"] = "8 Bits per Transfer (Standard)"
    return table


# Имена и тексты взяты из исходников анализаторов github.com/saleae/{serial,i2c,spi,can,modbus}-analyzer,
# файлы src/*AnalyzerSettings.cpp. Сервер сверяет их буква в букву, включая регистр, поэтому таблица не "улучшается".
ANALYZERS: dict[str, tuple[str, dict[str, Setting]]] = {
    "uart": ("Async Serial", {
        "Input Channel": Setting("channel", "rx", True),
        "Bit Rate (Bits/s)": Setting("int", "baud", True, low=1, high=100_000_000),
        "Bits per Frame": Setting("choice", "bits", choices=_bits("1 Bit per Transfer")),
        "Stop Bits": Setting("choice", "stop", choices={
            "1": "1 Stop Bit (Standard)", "1.5": "1.5 Stop Bits", "2": "2 Stop Bits"}),
        "Parity Bit": Setting("choice", "parity", choices={
            "none": "No Parity Bit (Standard)", "even": "Even Parity Bit", "odd": "Odd Parity Bit"}),
        "Significant Bit": Setting("choice", "order", choices={
            "lsb": "Least Significant Bit Sent First (Standard)", "msb": "Most Significant Bit Sent First"}),
        "Signal inversion": Setting("choice", "invert", choices={
            "no": "Non Inverted (Standard)", "yes": "Inverted"}),
        "Mode": Setting("choice", "mode", choices={
            "normal": "Normal", "mp": "MP - Address indicated by MSB=0",
            "mdb": "MDB - Address indicated by MSB=1 (TX only)"}),
    }),
    "i2c": ("I2C", {
        "SDA": Setting("channel", "sda", True),
        "SCL": Setting("channel", "scl", True),
    }),
    "spi": ("SPI", {
        "MOSI": Setting("channel", "mosi"),
        "MISO": Setting("channel", "miso"),
        "Clock": Setting("channel", "clk", True),
        "Enable": Setting("channel", "cs"),
        "Significant Bit": Setting("choice", "order", choices={
            "msb": "Most Significant Bit First (Standard)", "lsb": "Least Significant Bit First"}),
        "Bits per Transfer": Setting("choice", "bits", choices=_bits("1 Bits per Transfer")),
        "Clock State": Setting("choice", "cpol", choices={
            "0": "Clock is Low when inactive (CPOL = 0)", "1": "Clock is High when inactive (CPOL = 1)"}),
        "Clock Phase": Setting("choice", "cpha", choices={
            "0": "Data is Valid on Clock Leading Edge (CPHA = 0)",
            "1": "Data is Valid on Clock Trailing Edge (CPHA = 1)"}),
        "Enable Line": Setting("choice", "cs_active", choices={
            "low": "Enable line is Active Low (Standard)", "high": "Enable line is Active High"}),
    }),
    "can": ("CAN", {
        "CAN": Setting("channel", "rx", True),
        "Bit Rate (Bits/s)": Setting("int", "baud", True, low=10_000, high=25_000_000),
        "Inverted (CAN High)": Setting("bool", "invert"),
    }),
    "modbus": ("Modbus", {
        "Modbus": Setting("channel", "rx", True),
        "Modbus Mode": Setting("choice", "mode", True, choices={
            "rtu-client": "RTU - Client", "rtu-server": "RTU - Server",
            "ascii-client": "ASCII - Client", "ascii-server": "ASCII - Server"}),
        "Bit Rate (Bits/s)": Setting("int", "baud", True, low=1, high=6_000_000),
        "Signal Inversion": Setting("choice", "invert", choices={
            "no": "Non Inverted (Standard)", "yes": "Inverted"}),
        "Parity Bit": Setting("choice", "parity", True, choices={
            "even": "Even Parity Bit (default)", "odd": "Odd Parity Bit",
            "none2": "No Parity Bit, 2 stop bits", "none1": "No Parity Bit, 1 stop bit"}),
    }),
}


@dataclass
class Analyzer:
    """Анализатор из командной строки: kind - ключ ANALYZERS, settings - точные имена и значения для сервера.

    hz - ожидаемая частота такта I2C/SPI в герцах; серверу не передаётся, нужна для выбора частоты захвата.
    """
    kind: str
    label: str
    settings: dict
    hz: float | None = None

    @property
    def name(self) -> str:
        """Имя анализатора, как его знает сервер."""
        return ANALYZERS[self.kind][0]

    def channels(self) -> dict[str, int]:
        """Каналы анализатора: имя настройки -> номер канала."""
        table = ANALYZERS[self.kind][1]
        return {key: value for key, value in self.settings.items() if table[key].kind == "channel"}

    @property
    def baud(self) -> int | None:
        """Заданная скорость, бит/с; None у I2C и SPI."""
        return self.settings.get("Bit Rate (Bits/s)")

    @property
    def frame_bits(self) -> int:
        """UART и Modbus: бит от начала старта до начала стопа (старт + данные + чётность)."""
        data_bits = int(self.settings.get("Bits per Frame", "8").split()[0])
        return 1 + data_bits + (not self.settings.get("Parity Bit", "No Parity").startswith("No Parity"))

    @property
    def idle(self) -> int:
        """UART и Modbus: уровень линии в покое."""
        return 0 if "Inverted" in (self.settings.get("Signal inversion"), self.settings.get("Signal Inversion")) else 1


def parse_number(text: str) -> float:
    """Число с приставкой: 10M -> 1e7, 115200, 100n -> 1e-7. Регистр важен: m - милли, M - мега.

    Ошибка - ValueError (argparse превращает её в код 2).
    """
    scale = {"n": 1e-9, "u": 1e-6, "m": 1e-3, "k": 1e3, "K": 1e3, "M": 1e6}
    text = text.strip()
    factor = 1.0
    if text and text[-1] in scale:
        factor, text = scale[text[-1]], text[:-1]
    value = float(text) * factor
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"нужно конечное неотрицательное число: {text}")
    return value


def parse_seconds(text: str) -> float:
    """Длительность в секундах. Приставка m отвергается: "5m" пишут, имея в виду минуты, а это 5 миллисекунд."""
    if text.strip().endswith("m"):
        raise argparse.ArgumentTypeError(f"{text}: m - это милли, а не минуты; пишите секундами: 300 или 0.3")
    return parse_number(text)


def _convert(analyzer: str, key: str, setting: Setting, text: str):
    """Перевести текст настройки в значение для сервера; NotChecked с причиной, если значение недопустимо."""
    where = f"{analyzer}: настройка '{key}'"
    if setting.kind == "channel":
        if not text.isdecimal():
            raise NotChecked(f"{where}: нужен номер канала, получено '{text}'")
        return int(text)
    if setting.kind == "int":
        try:
            value = parse_number(text)
        except ValueError:
            raise NotChecked(f"{where}: нужно число, получено '{text}'") from None
        if value != int(value) or not setting.low <= value <= setting.high:
            raise NotChecked(f"{where}: {text} вне диапазона {setting.low}..{setting.high}")
        return int(value)
    if setting.kind == "bool":
        if text.lower() in ("yes", "true", "1"):
            return True
        if text.lower() in ("no", "false", "0"):
            return False
        raise NotChecked(f"{where}: нужно yes или no, получено '{text}'")
    if text in setting.choices.values():
        return text
    if text in setting.choices:
        return setting.choices[text]
    shown = ", ".join(list(setting.choices)[:10])
    raise NotChecked(f"{where}: нет значения '{text}'; допустимы: {shown}")


def parse_analyzer(text: str, index: int) -> Analyzer:
    """Разобрать строку вида "uart;rx=0;baud=115200;parity=even;label=от привода".

    Ключ - точное имя настройки или короткое имя из команды settings. Разделитель - точка с запятой: в самих
    значениях бывают запятые и скобки. Любая неизвестная или повторная настройка - NotChecked с перечнем известных:
    иначе опечатка в чётности дала бы правдоподобный, но ложный разбор.
    """
    kind, *parts = [part.strip() for part in text.split(";")]
    if kind not in ANALYZERS:
        raise NotChecked(f"неизвестный анализатор '{kind}'; есть: {', '.join(ANALYZERS)}")
    table = ANALYZERS[kind][1]
    by_short = {setting.short: key for key, setting in table.items()}
    result = Analyzer(kind, f"{kind}{index}", {})
    seen: set[str] = set()
    for part in parts:
        if not part:
            continue
        key, separator, value = part.partition("=")
        key, value = key.strip(), value.strip()
        if not separator or not value:
            raise NotChecked(f"{kind}: '{part}' - нужно имя=значение")
        key = by_short.get(key, key)
        if key in seen:
            raise NotChecked(f"{kind}: настройка '{key}' задана дважды")
        seen.add(key)
        if key == "label":
            result.label = value
        elif key == "hz" and kind in ("i2c", "spi"):
            try:
                result.hz = parse_number(value)
            except ValueError:
                raise NotChecked(f"{kind}: hz - частота такта числом, получено '{value}'") from None
        elif key == "Use Autobaud":
            # В нынешнем исходнике анализатора эта настройка к тому же не показана. Автоподбор молча меняет заданную скорость, и ошибка в скорости перестаёт быть видна.
            raise NotChecked(f"{kind}: 'Use Autobaud' не принимается - он скрывает неверную скорость")
        elif key in table:
            result.settings[key] = _convert(kind, key, table[key], value)
        else:
            known = ", ".join(f"{s.short} ({k})" for k, s in table.items())
            raise NotChecked(f"{kind}: неизвестная настройка '{key}'; есть: {known}, label")
    missing = [f"{s.short} ({k})" for k, s in table.items() if s.required and k not in result.settings]
    if missing:
        raise NotChecked(f"{kind}: не задано: {', '.join(missing)}")
    if kind == "spi" and not {"MOSI", "MISO"} & result.settings.keys():
        raise NotChecked("spi: нужен хотя бы один из каналов mosi, miso")
    used = list(result.channels().values())
    if len(set(used)) != len(used):
        raise NotChecked(f"{kind}: один канал назначен двум линиям: {result.channels()}")
    return result


def parse_analyzers(texts: list[str]) -> list[Analyzer]:
    """Разобрать все --analyzer; метки обязаны различаться, по ним строки таблицы делятся между анализаторами."""
    result = [parse_analyzer(text, index) for index, text in enumerate(texts)]
    labels = [item.label for item in result]
    if len(set(labels)) != len(labels):
        raise NotChecked(f"метки анализаторов повторяются: {labels}")
    return result


def minimum_rate(analyzer: Analyzer) -> tuple[float, str]:
    """Наименьшая цифровая частота захвата (отсчётов/с) для шины и обоснование.

    Числа - GetMinimumSampleRateHz() в исходниках анализаторов и статья Saleae "What Sampling Rate Should I Use".
    NotChecked, если частота такта SPI не задана: без неё правило "4 отсчёта на такт" не проверить.
    """
    if analyzer.kind in ("uart", "modbus"):
        return 4.0 * analyzer.baud, "4 отсчёта на бит"
    if analyzer.kind == "can":
        return 8.0 * analyzer.baud, "8 отсчётов на бит"
    if analyzer.kind == "i2c":
        return max(2e6, 10.0 * (analyzer.hz or 0)), "не ниже 2 МГц и 10 отсчётов на такт SCL"
    if not analyzer.hz:
        raise NotChecked("spi: задайте ожидаемую частоту такта, например hz=1M, - без неё не выбрать частоту захвата")
    return 4.0 * analyzer.hz, "4 отсчёта на такт"


# --------------------------------------------------------------------------- чтение выгрузки


@dataclass
class Report:
    """Накопитель результатов: строки с уровнем ok | bad | unknown | info и числа для report.json."""
    lines: list = field(default_factory=list)
    numbers: dict = field(default_factory=dict)
    simulation: bool = False

    def add(self, level: str, text: str) -> None:
        """Добавить строку результата."""
        self.lines.append((level, text))

    def exit_code(self) -> int:
        """Итог: расхождение важнее непроверенного; симулятор никогда не даёт 0 и 1 - сигналы в нём выдуманные."""
        levels = {level for level, _ in self.lines}
        if self.simulation:
            return EXIT_UNKNOWN
        if "bad" in levels:
            return EXIT_BAD
        if "unknown" in levels or "ok" not in levels:
            return EXIT_UNKNOWN
        return EXIT_OK


def read_digital(path: Path, columns: dict[int, str]) -> dict[int, list[tuple[float, int | None]]]:
    """Прочитать digital.csv: столбец времени в секундах и состояния 0, 1 или X (нет данных) по каналам.

    columns: номер канала -> имя столбца. Возвращает переключения каждого канала [(время, 0/1/None)], повторы убраны.
    NotChecked: нет файла, столбца или строк, время не растёт, непонятное состояние.
    """
    result: dict[int, list] = {channel: [] for channel in columns}
    try:
        with path.open(newline="", encoding="utf-8-sig") as stream:
            reader = csv.reader(stream)
            header = next(reader, None)
            if not header or header[0] != "Time [s]":
                raise NotChecked(f"{path.name}: первый столбец должен быть 'Time [s]', заголовок: {header}")
            places = {}
            for channel, name in columns.items():
                if header.count(name) != 1:
                    raise NotChecked(f"{path.name}: столбец '{name}' не найден или повторяется; есть {header[1:]}. "
                                     "Своё имя канала задайте через --column НОМЕР=ИМЯ")
                places[channel] = header.index(name)
            previous = -math.inf
            for row in reader:
                time = float(row[0])
                if not time > previous:
                    raise NotChecked(f"{path.name}: время не растёт в строке {reader.line_num}")
                previous = time
                for channel, place in places.items():
                    state = {"0": 0, "1": 1, "X": None}[row[place]]
                    if not result[channel] or result[channel][-1][1] != state:
                        result[channel].append((time, state))
    except (OSError, UnicodeDecodeError) as error:
        raise NotChecked(f"{path.name} не прочитан: {error}") from None
    except (ValueError, KeyError, IndexError) as error:
        raise NotChecked(f"{path.name}: испорченная строка ({error!r})") from None
    if previous == -math.inf:
        raise NotChecked(f"{path.name}: нет ни одной строки данных")
    return result


def read_table(path: Path) -> dict[str, list[dict]]:
    """Прочитать таблицу данных: метка анализатора -> строки.

    Порядок столбцов данных у сервера не постоянный, поэтому доступ только по именам. В каждую строку добавлены
    числа '_start' и '_end' в секундах. NotChecked: нет файла, обязательных столбцов или испорчены числа.
    """
    result: dict[str, list[dict]] = {}
    try:
        with path.open(newline="", encoding="utf-8-sig", errors="replace") as stream:
            reader = csv.DictReader(stream)
            need = {"name", "type", "start_time", "duration"}
            if not need <= set(reader.fieldnames or []):
                raise NotChecked(f"{path.name}: нужны столбцы {sorted(need)}, есть {reader.fieldnames}")
            for row in reader:
                row["_start"] = float(row["start_time"])
                row["_end"] = row["_start"] + float(row["duration"])
                result.setdefault(row["name"], []).append(row)
    except OSError as error:
        raise NotChecked(f"{path.name} не прочитан: {error}") from None
    except (ValueError, TypeError) as error:
        raise NotChecked(f"{path.name}: испорченная строка ({error!r})") from None
    for rows in result.values():
        rows.sort(key=lambda row: row["_start"])
    return result


def _flag(row: dict, column: str) -> bool | None:
    """Логический столбец таблицы: true/false; пусто - None. NotChecked на незнакомом тексте."""
    text = (row.get(column) or "").strip().lower()
    if text in ("true", "1"):
        return True
    if text in ("false", "0"):
        return False
    if not text:
        return None
    raise NotChecked(f"столбец {column}: непонятное логическое значение '{text}'")


# --------------------------------------------------------------------------- измерение скорости UART


def pulse_widths(edges: list[tuple[float, int | None]]) -> list[float]:
    """Длительности импульсов, с: только между двумя настоящими переключениями, без краёв записи и разрывов X."""
    return [edges[i + 1][0] - edges[i][0] for i in range(1, len(edges) - 1)
            if None not in (edges[i - 1][1], edges[i][1], edges[i + 1][1])]


def _shortest_repeated(widths: list[float]) -> float | None:
    """Самая короткая ПОВТОРЯЮЩАЯСЯ ширина, с; одиночные иголки не в счёт. None - повторов нет."""
    widths = sorted(widths)
    need = max(3, len(widths) // 50)
    for index, width in enumerate(widths):
        group = [w for w in widths[index:] if w <= 1.25 * width]
        if len(group) >= need:
            return statistics.median(group)
    return None


def _fit_bit(edges: list, frame_bits: int, idle: int, bit: float) -> tuple[float, float, float, int] | None:
    """Уточнить длительность бита по спадам внутри кадров, начиная с оценки bit.

    Фронт номер k стоит на k*T от начала старта; T - наименьшие квадраты по всем кадрам.
    Возвращает (T, среднеквадратичный k, среднеквадратичный промах фронтов в долях бита, число кадров) или None.
    """
    for _ in range(3):
        moments: list[tuple[int, float]] = []
        frames, start = 0, None
        for (_, before), (time, state) in zip(edges, edges[1:]):
            if state is None or before is None:
                start = None
                continue
            if start is not None and time - start > (frame_bits + 0.5) * bit:
                start = None
            if state == idle:
                continue
            if start is None:
                start, frames = time, frames + 1
            else:
                steps = round((time - start) / bit)
                if 1 <= steps < frame_bits:
                    moments.append((steps, time - start))
        if len(moments) < 5:
            return None
        bit = sum(k * d for k, d in moments) / sum(k * k for k, _ in moments)
    miss = math.sqrt(sum((d / bit - k) ** 2 for k, d in moments) / len(moments))
    return bit, math.sqrt(sum(k * k for k, _ in moments) / len(moments)), miss, frames


def measure_bit(edges: list[tuple[float, int | None]], frame_bits: int, inverted: bool) -> tuple[float, float, int]:
    """Измерить длительность бита UART по фронтам; заданная скорость не используется.

    frame_bits - бит от начала старта до начала стопа (старт + данные + чётность).
    Возвращает (бит в секундах, среднеквадратичный номер фронта k, число кадров). NotChecked, если данных мало
    или фронты не ложатся на сетку бит.

    У спада и нарастания разная задержка (порог, RC линии), поэтому ширины импульсов врут: низкие длиннее, высокие
    короче или наоборот. Отсюда три начальные оценки - по высоким, по низким и средняя, где задержка сокращается, -
    а сама подгонка идёт только по спадам: расстояния между одинаковыми фронтами задержкой не искажены.
    Из подошедших берётся наибольший бит: вдвое меньший ложится на ту же сетку всегда.
    """
    parts: dict[int, list[float]] = {0: [], 1: []}
    for i in range(1, len(edges) - 1):
        if None not in (edges[i - 1][1], edges[i][1], edges[i + 1][1]):
            parts[edges[i][1]].append(edges[i + 1][0] - edges[i][0])
    low, high = _shortest_repeated(parts[0]), _shortest_repeated(parts[1])
    guesses = [guess for guess in (low, high, (low + high) / 2 if low and high else None) if guess]
    if not guesses:
        raise NotChecked(f"мало импульсов: {len(parts[0]) + len(parts[1])}; нужен поток с разными байтами")
    fits = [fit for fit in (_fit_bit(edges, frame_bits, 0 if inverted else 1, guess) for guess in guesses) if fit]
    if not fits:
        raise NotChecked("мало спадов внутри кадров; нужен поток с разными байтами")
    # Промах 0,15 бита: при 4 отсчётах на бит одно округление даёт около 0,1, неверная сетка - около 0,3.
    good = [fit for fit in fits if fit[2] < 0.15]
    if not good:
        raise NotChecked("фронты не ложатся на сетку бит: помеха, неверный формат кадра или два передатчика на линии")
    bit, factor, _, frames = max(good)
    return bit, factor, frames


def _after_idle(analyzer: Analyzer, edges: list, place: int) -> bool:
    """UART: с переключения place линия в покое не меньше посылки, значит, следующий спад - точно старт байта."""
    return (place + 1 < len(edges) and edges[place][1] == analyzer.idle
            and edges[place + 1][0] - edges[place][0] >= (analyzer.frame_bits + 1) / analyzer.baud)


def measure_bursts(analyzer: Analyzer, edges: list, rate: float) -> tuple[list[tuple[float, float, float]], int, int]:
    """Измерить скорость каждой пачки байт отдельно: на общей паре RS-485 среднее прячет узел с уходом.

    Граница пачки - покой от двух посылок: ответ, начатый раньше, сольётся с запросом. Подгонка идёт от заданной
    скорости. Возвращает ([(отклонение скорости в долях, точность, начало пачки в секундах)], всего пачек,
    пачек с фронтами не на сетке). В список не попадают пачки, где мало спадов, и пачки не после покоя (начало
    записи посреди байта, разрыв X): первый спад там может быть битом данных, и сетка от него ложная.
    """
    nominal, idle, bits = 1 / analyzer.baud, analyzer.idle, analyzer.frame_bits
    starts = [0] + [i for i in range(1, len(edges) - 1) if edges[i][1] is None
                    or edges[i][1] == idle and edges[i + 1][0] - edges[i][0] > 2 * (bits + 1) * nominal]
    found, strange = [], 0
    for begin, end in zip(starts, starts[1:] + [len(edges) - 1]):
        if not _after_idle(analyzer, edges, begin):
            continue
        fit = _fit_bit(edges[begin:end + 1], bits, idle, nominal)
        if fit and fit[2] < 0.15:
            bit, factor = fit[:2]
            found.append((nominal / bit - 1, 1 / (rate * factor * bit) + CLOCK_ERROR, edges[begin + 1][0]))
        elif fit:
            strange += 1
    return found, len(starts), strange


def check_baud(analyzer: Analyzer, edges: list, rate: float | None, tolerance: float, report: Report) -> None:
    """Сравнить измеренную скорость UART/Modbus с заданной и записать итог в report.

    rate - частота захвата, отсчётов/с (None - неизвестна, итог "не проверено"). tolerance - доля, 0.02 = 2%.
    Неопределённость: +-1 период отсчётов на расстояние до фронта плюс уход генератора. Если она не помещается
    в допуск, честный ответ - "не проверено", а не "совпало". Сошлось среднее - проверяется каждая пачка.
    """
    label = analyzer.label
    try:
        bit, factor, frames = measure_bit(edges, analyzer.frame_bits, analyzer.idle == 0)
    except NotChecked as reason:
        report.add("unknown", f"{label}: скорость не измерена - {reason}")
        return
    ratio = bit * analyzer.baud
    measured = 1 / bit
    report.numbers[f"{label}.measured_baud"] = round(measured, 1)
    text = f"{label}: измерено {measured:.0f} бит/с, задано {analyzer.baud}, отклонение {100 * (1 / ratio - 1):+.2f}%"
    if not rate:
        report.add("unknown", f"{text}; без --rate точность не оценить")
        return
    error = 1 / (rate * factor * bit) + CLOCK_ERROR
    text += f", точность +-{100 * error:.2f}%, кадров {frames}"
    whole = round(ratio)
    if abs(ratio - 1) + error <= tolerance:
        bursts, total, strange = measure_bursts(analyzer, edges, rate)
        wrong = [item for item in bursts if abs(item[0]) - item[1] > tolerance]
        if total > 1:
            text += f"; пачек измерено по отдельности {len(bursts)} из {total}"
        report.add("ok", text)
        if wrong:
            shift, _, moment = max(wrong, key=lambda item: abs(item[0]))
            report.add("bad", f"{label}: пачек не на той скорости {len(wrong)}, худшая на {moment:.6f} с: "
                              f"{analyzer.baud * (1 + shift):.0f} бит/с, {100 * shift:+.2f}% - один из узлов линии ушёл")
        if strange:
            report.add("unknown", f"{label}: пачек с фронтами не на сетке бит {strange} - помеха или чужая скорость")
    elif whole >= 2 and abs(ratio / whole - 1) <= tolerance + error:
        report.add("unknown", f"{text}. Самый короткий импульс - {whole} бита: либо скорость в {whole} раза ниже, "
                              "либо в данных нет одиночного бита. Решают ошибки кадра и поток с байтом 0x55")
    elif abs(ratio - 1) - error > tolerance:
        report.add("bad", text)
    else:
        report.add("unknown", f"{text}: точности не хватает для допуска {100 * tolerance:g}% - поднимите частоту захвата")


# --------------------------------------------------------------------------- проверка по протоколам


def _clean_phase(analyzer: Analyzer, edges: list, until: float) -> bool:
    """Есть ли начало отсчёта, с которого линия до момента until (с) читается без ошибок кадра и чётности.

    Нужно для записи, начатой посреди байта: анализатор принимает за старт первый же спад (SerialAnalyzer.cpp) и
    в потоке без пауз может не попасть в такт до конца записи. Настоящий старт - среди спадов первой посылки,
    поэтому каждый из них пробуется как начало, а биты берутся в серединах, как в анализаторе.
    True - ошибки таблицы объяснимы сбитым началом; False - ошибки есть при любом начале, они настоящие.
    Разрыв X и конец записи обрывают пробу без ошибки.
    """
    bit, bits, idle = 1 / analyzer.baud, analyzer.frame_bits, analyzer.idle
    parity = analyzer.settings.get("Parity Bit", "No Parity")
    stop = float(analyzer.settings.get("Stop Bits", "1").split()[0])
    until = min(until, edges[-1][0])

    def clean(place: int) -> bool:
        """Прочитать посылки подряд, начиная со спада номер place."""
        while place < len(edges) and edges[place][1] == 1 - idle:
            start = edges[place][0]
            if start + (bits + 0.5) * bit > until:
                break
            levels = []
            for number in range(1, bits + 1):
                while place + 1 < len(edges) and edges[place + 1][0] <= start + (number + 0.5) * bit:
                    place += 1
                levels.append(edges[place][1])
            if None in levels:
                break
            if levels.pop() != idle:
                return False
            # Фронт до середины последнего стопового бита анализатор тоже считает ошибкой кадра (stop=1.5 и 2)
            if (place + 1 < len(edges) and edges[place + 1][1] is not None
                    and edges[place + 1][0] <= start + (bits + stop - 0.5) * bit):
                return False
            # Логическая единица - уровень покоя; сумма данных и бита чётности чётна при even, нечётна при odd.
            if not parity.startswith("No") and levels.count(idle) % 2 != parity.startswith("Odd"):
                return False
            place += 1
        return True

    for place in range(1, len(edges)):
        if edges[place][1] == 1 - idle:
            if clean(place):
                return True
            if edges[place][0] - edges[0][0] > (bits + 1) * bit:
                break
    return False


def check_uart(analyzer: Analyzer, rows: list[dict], edges: list, max_gap: float | None, report: Report) -> None:
    """Байты, ошибки кадра и чётности, паузы UART. rows - строки таблицы анализатора, edges - переключения линии.

    Анализатор пишет одну ошибку на байт и чётность ставит раньше кадра, поэтому ошибки кадра могут быть занижены.
    Ошибка после первого покоя длиной в посылку - настоящая. До него запись могла начаться посреди байта, и тогда
    ошибка настоящая, только если она есть при любом начале отсчёта (_clean_phase).
    """
    label = analyzer.label
    data = [row for row in rows if row["type"] == "data"]
    framing = sum((row.get("error") or "") == "framing" for row in data)
    parity = sum((row.get("error") or "") == "parity" for row in data)
    other = sum((row.get("error") or "") not in ("", "framing", "parity") for row in data)
    report.numbers.update({f"{label}.bytes": len(data), f"{label}.framing_errors": framing,
                           f"{label}.parity_errors": parity})
    if not data:
        report.add("unknown", f"{label}: ни одного байта не декодировано")
        return
    bad = framing + parity + other
    sync = next((edges[i + 1][0] for i in range(len(edges)) if _after_idle(analyzer, edges, i)), math.inf)
    # Полбита - запас на округление времени старта в таблице.
    real = bad and (any(row.get("error") and row["_start"] > sync - 0.5 / analyzer.baud for row in data)
                    or not _clean_phase(analyzer, edges, sync))
    if bad and not real:
        report.add("unknown", f"{label}: запись началась не с паузы, и ошибки объяснимы стартом посреди байта; "
                              "повторите захват с покоем в начале (--trigger и --pre)")
    report.add("bad" if real else "info" if bad else "ok",
               f"{label}: байт {len(data)}, ошибок кадра {framing}, чётности {parity}, прочих {other}")
    # Порог 3,5 символа по 10 бит - привычная граница пачек; здесь это только справка, на итог не влияет.
    limit = 3.5 * 10 / analyzer.baud
    gaps = [(after["_start"] - before["_end"], before["_end"]) for before, after in zip(data, data[1:])]
    longest, moment = max(gaps, default=(0.0, 0.0))
    report.numbers[f"{label}.longest_gap_s"] = longest
    report.add("info", f"{label}: пачек (пауза больше {1e3 * limit:.3g} мс) {1 + sum(g > limit for g, _ in gaps)}, "
                       f"самая длинная пауза {1e3 * longest:.3g} мс на {moment:.6f} с")
    if max_gap is not None:
        report.add("bad" if longest > max_gap else "ok",
                   f"{label}: наибольшая пауза {longest:.6g} с при допуске {max_gap:g} с")


def crc16_modbus(data: bytes, crc: int = 0xFFFF) -> int:
    """CRC-16 Modbus (полином 0xA001 в отражённом виде); "123456789" -> 0x4B37. crc - сумма предыдущей части."""
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0xA001 if crc & 1 else 0)
    return crc


def _valid_rtu(frame: bytes) -> bool:
    """Целый кадр RTU: не короче 4 байт, CRC сходится."""
    return len(frame) >= 4 and crc16_modbus(frame) == 0


def split_rtu(data: bytes, cuts: list[tuple[int, bool]]) -> list[bytes]:
    """Разделить слипшиеся кадры RTU по местам коротких пауз так, чтобы у частей сошёлся CRC.

    cuts - (номер байта после паузы, пауза длиннее 2,5 символа). Что не сошлось, остаётся отдельными неверными
    кадрами с границами по 2,5 символа: испорченный кадр не должен ни пропасть, ни утянуть за собой целые соседние.
    """
    if _valid_rtu(data):
        return [data]
    bounds = [0, *(place for place, _ in cuts), len(data)]
    hard = {place for place, long in cuts if long}
    parts: list[bytes] = []
    index, spoiled = 0, False
    while index < len(bounds) - 1:
        begin, crc, end = bounds[index], 0xFFFF, None
        for number in range(index + 1, len(bounds)):
            if bounds[number] - begin > 256:  # предел длины кадра RTU по спецификации
                break
            crc = crc16_modbus(data[bounds[number - 1]:bounds[number]], crc)
            if crc == 0 and bounds[number] - begin >= 4:
                end = number
                break
        if end:
            parts.append(data[begin:bounds[end]])
            index, spoiled = end, False
            continue
        piece = data[begin:bounds[index + 1]]
        if spoiled and begin not in hard:
            parts[-1] += piece
        else:
            parts.append(piece)
        index, spoiled = index + 1, True
    return parts


def check_rtu(analyzer: Analyzer, rows: list[dict], report: Report) -> None:
    """Собрать из байтов UART кадры Modbus RTU по паузам и проверить CRC каждого.

    Нужно для RS-485, где запрос и ответ идут по одной паре: анализатор Modbus разбирает только одно направление
    и по паузам не пересинхронизируется. Порог паузы - середина между допустимым внутри кадра (1,5 символа) и
    между кадрами (3,5 символа); выше 19200 бит/с спецификация советует постоянные 0,75 и 1,75 мс, но многие узлы
    держат и там 3,5 символа, поэтому слипшееся делит split_rtu. Ответ-исключение (старший бит функции) - расхождение.
    Символ RTU - 11 бит. Обрезанный краем записи кадр тоже даст ошибку CRC: первый и последний названы отдельно.
    """
    label = analyzer.label
    limit = 1.25e-3 if analyzer.baud > 19200 else 2.5 * 11 / analyzer.baud
    symbol = 11 / analyzer.baud
    groups: list[bytearray] = []
    cuts: list[list[tuple[int, bool]]] = []
    previous = -math.inf
    try:
        for row in rows:
            if row["type"] != "data":
                continue
            pause = row["_start"] - previous
            if pause > limit:
                groups.append(bytearray())
                cuts.append([])
            elif pause > 1.5 * symbol:
                cuts[-1].append((len(groups[-1]), pause > 2.5 * symbol))
            groups[-1].append(int(row.get("data") or "", 16))
            previous = row["_end"]
    except ValueError:
        raise NotChecked(f"{label}: данные не в шестнадцатеричном виде - выгрузите таблицу с основанием 16") from None
    if not groups:
        report.add("unknown", f"{label}: кадров RTU нет")
        return
    frames = [frame for group, places in zip(groups, cuts) for frame in split_rtu(bytes(group), places)]
    if len(frames) > len(groups):
        report.add("info", f"{label}: пауза между кадрами короче 1,75 мс в {len(frames) - len(groups)} местах, "
                           "кадры разделены по CRC")
    wrong = [number for number, frame in enumerate(frames) if not _valid_rtu(frame)]
    refused = sum(_valid_rtu(frame) and frame[1] >= 0x80 for frame in frames)
    if refused:
        report.add("bad", f"{label}: ответов с исключением Modbus {refused}")
    edge = [number for number in wrong if number in (0, len(frames) - 1)]
    report.numbers.update({f"{label}.rtu_frames": len(frames), f"{label}.rtu_bad_crc": len(wrong),
                           f"{label}.rtu_exceptions": refused})
    text = f"{label}: кадров RTU {len(frames)}, неверных {len(wrong)}"
    if len(wrong) > len(edge):
        first = next(number for number in wrong if number not in edge)
        report.add("bad", f"{text}; первый внутри записи - номер {first}: {frames[first].hex(' ')}")
    elif wrong:
        report.add("unknown", f"{text}, все на краю записи - возможно, обрезаны; повторите захват")
    else:
        report.add("ok", text)


def check_i2c(analyzer: Analyzer, rows: list[dict], max_nack: int, report: Report) -> None:
    """Адреса и NACK на I2C.

    NACK адреса - никто не ответил. NACK байта записи - приёмник отказал. NACK последнего байта чтения ставит сам
    ведущий, это норма, он считается отдельно. max_nack - сколько отказов допустимо (опрос готовности EEPROM).
    """
    label = analyzer.label
    addresses: dict[str, int] = {}
    silent: dict[str, int] = {}
    write_nack = read_end = broken = count = 0
    reading = False
    for index, row in enumerate(rows):
        if row["type"] not in ("address", "data"):
            continue
        count += 1
        acknowledged = _flag(row, "ack")
        if row.get("error") or acknowledged is None:
            broken += 1
            continue
        if row["type"] == "address":
            reading = bool(_flag(row, "read"))
            address = row.get("address") or "?"
            addresses[address] = addresses.get(address, 0) + 1
            if not acknowledged:
                silent[address] = silent.get(address, 0) + 1
        elif not acknowledged:
            following = rows[index + 1]["type"] if index + 1 < len(rows) else "stop"
            if reading and following != "data":
                read_end += 1
            else:
                write_nack += 1
    report.numbers.update({f"{label}.bytes": count, f"{label}.address_nack": sum(silent.values()),
                           f"{label}.data_nack": write_nack, f"{label}.broken": broken})
    if not addresses:
        report.add("unknown", f"{label}: нет ни одного адреса (строк {len(rows)}, оборванных {broken})")
        return
    nack = sum(silent.values()) + write_nack
    report.add("bad" if nack > max_nack or broken else "ok",
               f"{label}: адреса {addresses}; NACK адреса {silent or 0}, NACK данных {write_nack}, "
               f"оборванных байт {broken}, допустимо NACK {max_nack}; конец чтения по NACK (норма) {read_end}")


def check_can(analyzer: Analyzer, rows: list[dict], report: Report) -> None:
    """Кадры CAN: идентификаторы, ошибки разбора, кадры без подтверждения.

    CRC анализатор Saleae только показывает, не сверяет, а оборванный кадр ошибкой не отмечает: у такого просто нет
    строки ack_field (CanAnalyzer.cpp).
    """
    label = analyzer.label
    identifiers: dict[str, int] = {}
    for row in rows:
        if row["type"] == "identifier_field":
            identifiers[row.get("identifier") or "?"] = identifiers.get(row.get("identifier") or "?", 0) + 1
    acks = [_flag(row, "ack") for row in rows if row["type"] == "ack_field"]
    errors = sum(row["type"] == "can_error" for row in rows)
    missed = sum(not ack for ack in acks)
    report.numbers.update({f"{label}.frames": len(acks), f"{label}.errors": errors, f"{label}.no_ack": missed})
    if not acks and not errors:
        report.add("unknown", f"{label}: ни одного целого кадра")
        return
    unfinished = sum(identifiers.values()) - len(acks)
    if unfinished > 0:
        report.add("unknown", f"{label}: кадров без поля ACK {unfinished} - оборваны или обрезаны краем записи")
    report.add("info", f"{label}: CRC кадров не сверена; целость подтверждает только ACK приёмника")
    report.add("bad" if errors or missed else "ok",
               f"{label}: кадров {len(acks)}, ошибок {errors}, без ACK {missed}, идентификаторы {identifiers}")


def check_spi(analyzer: Analyzer, rows: list[dict], report: Report) -> None:
    """Посылки SPI и ошибки. Строка error - при активном CS такт стоит не в том уровне покоя (не тот CPOL).

    Верность CPHA и смысла данных отсюда не видна: SPI не несёт ни подтверждений, ни контрольной суммы.
    """
    label = analyzer.label
    words = sum(row["type"] == "result" for row in rows)
    errors = sum(row["type"] == "error" for row in rows)
    report.numbers.update({f"{label}.words": words, f"{label}.errors": errors})
    if not words and not errors:
        report.add("unknown", f"{label}: ни одной посылки")
    elif errors:
        report.add("bad", f"{label}: посылок {words}, ошибок полярности такта {errors}")
    else:
        report.add("unknown", f"{label}: посылок {words}, ошибок полярности нет; данные сверьте сами "
                              "(известный ответ, например ID микросхемы)")


def check_modbus(analyzer: Analyzer, rows: list[dict], report: Report) -> None:
    """Кадры Modbus. У этого анализатора одна текстовая колонка value, поэтому признаки ищутся в тексте."""
    label = analyzer.label
    texts = [row.get("value") or "" for row in rows]
    frames = sum(text.startswith("DeviceID:") for text in texts)
    checksum = sum("Invalid Checksum" in text for text in texts)
    refused = sum("[NACK]" in text for text in texts)
    report.numbers.update({f"{label}.frames": frames, f"{label}.bad_checksum": checksum, f"{label}.exceptions": refused})
    if not frames:
        report.add("unknown", f"{label}: ни одного кадра (строк {len(rows)})")
        return
    report.add("bad" if checksum else "ok", f"{label}: кадров {frames}, неверных контрольных сумм {checksum}")
    if refused:
        report.add("bad", f"{label}: ответов с исключением Modbus {refused}")


def analyse(folder: Path, analyzers: list[Analyzer], report: Report, rate: float | None, columns: dict[int, str],
            tolerance: float, max_gap: float | None, max_nack: int, rtu: bool) -> None:
    """Проверить выгрузку из folder и дополнить report. ЧИТАЕТ digital.csv и table.csv, ничего не пишет."""
    channels = sorted({channel for item in analyzers for channel in item.channels().values()})
    digital = read_digital(folder / DIGITAL_NAME, {c: columns.get(c, f"Channel {c}") for c in channels})
    table = read_table(folder / TABLE_NAME)
    for channel in channels:
        edges = digital[channel]
        states = [state for _, state in edges]
        # X в последней строке - просто конец записи; X раньше - дыра, внутри которой могло быть что угодно.
        if None in states[:-1]:
            report.add("unknown", f"канал {channel}: в записи есть разрывы (X), часть обмена потеряна")
        if len([state for state in states if state is not None]) < 2:
            report.add("unknown", f"канал {channel}: линия не переключалась ни разу - щуп, земля, порог или нет обмена")
        narrow = sum(width < 1.5 / rate for width in pulse_widths(edges)) if rate else 0
        if narrow:
            report.add("unknown", f"канал {channel}: импульсов шириной в один отсчёт {narrow} - мала частота захвата, "
                                  "не тот порог или помеха")
    for item in analyzers:
        # SPI без hz не проверить, но SPI и так не даёт "подтверждено".
        if item.kind != "spi" or item.hz:
            lowest, rule = minimum_rate(item)
            if not rate:
                report.add("unknown", f"{item.label}: частота захвата неизвестна - задайте --rate")
            elif rate < lowest:
                report.add("unknown", f"{item.label}: снято с частотой {rate:g}, нужно от {lowest:g} ({rule})")
        rows = table.get(item.label, [])
        if not rows:
            report.add("unknown", f"{item.label}: в таблице нет строк с этой меткой; есть {sorted(table)}")
        elif item.kind == "uart":
            check_uart(item, rows, digital[item.channels()["Input Channel"]], max_gap, report)
            if rtu:
                check_rtu(item, rows, report)
        elif item.kind == "i2c":
            check_i2c(item, rows, max_nack, report)
        elif item.kind == "can":
            check_can(item, rows, report)
        elif item.kind == "spi":
            check_spi(item, rows, report)
        else:
            check_modbus(item, rows, report)
        if item.kind in ("uart", "modbus"):
            channel = next(iter(item.channels().values()))
            check_baud(item, digital[channel], rate, tolerance, report)


# --------------------------------------------------------------------------- работа с сервером Saleae


def load_library():
    """Подключить logic2-automation; NotChecked, если пакета нет или он старее 2.4.51 (нет срока у wait)."""
    try:
        import saleae.automation as automation
    except ImportError as error:
        raise NotChecked(f"нет пакета logic2-automation ({error}); поставьте его в отдельное venv") from None
    if not hasattr(automation, "WaitTimeoutError"):
        raise NotChecked("пакет logic2-automation старый: wait() без срока ждал бы триггер вечно; нужен 2.4.51+")
    return automation


def open_manager(automation, server: str, port: int):
    """Соединиться с сервером на этом ПК: connect - уже запущен, gui - запустить Logic 2, headless - без окна.

    gui и headless запускают программу и закрывают её вместе с Manager. NotChecked, если сервер не отвечает.
    """
    try:
        if server == "connect":
            return automation.Manager.connect(port=port, connect_timeout_seconds=5)
        return automation.Manager.launch(port=port, headless=server == "headless")
    except Exception as error:  # библиотека выпускает здесь и свои ошибки, и grpc.RpcError, и RuntimeError
        raise NotChecked(f"сервер автоматизации на порту {port} недоступен ({type(error).__name__}: {error}). "
                         "Включите его в настройках Logic 2 или дайте --server gui | headless") from None


def choose_device(automation, manager, wanted: str | None, simulate: str | None, threshold: float | None):
    """Выбрать устройство и проверить, что порог ему подходит. Возвращает DeviceDesc.

    Без --device берётся единственное настоящее устройство; если их несколько - отказ, а не "первое попавшееся".
    Симулятор - только по явному --simulate.
    """
    kinds = automation.DeviceType
    devices = manager.get_devices(include_simulation_devices=bool(simulate))
    if simulate:
        wanted = SIMULATORS[simulate]
    found = [d for d in devices if (d.device_id == wanted if wanted else not d.is_simulation)]
    if len(found) != 1:
        listed = [f"{d.device_id} ({d.device_type.name})" for d in devices] or "ничего"
        raise NotChecked(f"нужно ровно одно устройство, подошло {len(found)}; сервер видит: {listed}")
    device = found[0]
    if device.device_type == kinds.LOGIC_8:
        if threshold is not None:
            raise NotChecked("у Logic 8 порог постоянный (0,6/1,2 В), --threshold не применяется - уберите его")
    elif device.device_type in (kinds.LOGIC_PRO_8, kinds.LOGIC_PRO_16):
        if threshold is None:
            raise NotChecked("для Logic Pro задайте --threshold 1.2, 1.8 или 3.3 по уровню логики на линии")
    else:
        raise NotChecked(f"{device.device_type.name} этим скриптом не поддержан (только Logic 8, Pro 8, Pro 16)")
    return device


def build_configuration(automation, args, analyzers: list[Analyzer]):
    """Собрать настройки устройства и захвата из аргументов; проверяет всё, что видно до запуска.

    Возвращает (LogicDeviceConfiguration, CaptureConfiguration, срок ожидания конца захвата в секундах).
    NotChecked: мала частота, канал не записывается, фильтр иголок съедает полезный сигнал.
    """
    used = {channel for item in analyzers for channel in item.channels().values()}
    links = [parse_pair(text, "--link") for text in args.link]
    trigger = parse_pair(args.trigger, "--trigger") if args.trigger else None
    asked = used | {channel for channel, _ in links} | ({trigger[0]} if trigger else set())
    channels = sorted(set(args.channels) if args.channels else asked)
    if asked - set(channels):
        raise NotChecked(f"каналы {sorted(asked - set(channels))} нужны анализатору или триггеру, но не записываются")
    for item in analyzers:
        lowest, rule = minimum_rate(item)
        if args.rate < lowest:
            raise NotChecked(f"{item.label}: частота {args.rate:g} мала, нужно от {lowest:g} ({rule})")
    filters = []
    for text in args.glitch:
        channel, width_text = parse_pair(text, "--glitch")
        try:
            width = parse_number(width_text)
        except ValueError:
            raise NotChecked(f"--glitch {text}: ширина - время, например 0=100n") from None
        if channel not in channels:
            raise NotChecked(f"--glitch {text}: канал не записывается")
        for item in analyzers:
            speed = item.baud or item.hz
            # Полбита - самый короткий полезный импульс с запасом; фильтр такой ширины уже портит обмен.
            if channel in item.channels().values() and speed and width >= 0.5 / speed:
                raise NotChecked(f"--glitch {text}: фильтр не уже половины бита {item.label}, он сотрёт сам сигнал")
        filters.append(automation.GlitchFilterEntry(channel_index=channel, pulse_width_seconds=width))
    device = automation.LogicDeviceConfiguration(
        enabled_digital_channels=channels, digital_sample_rate=int(args.rate),
        digital_threshold_volts=args.threshold, glitch_filters=filters)
    if trigger:
        kinds = {"rising": automation.DigitalTriggerType.RISING, "falling": automation.DigitalTriggerType.FALLING}
        states = {"low": automation.DigitalTriggerLinkedChannelState.LOW,
                  "high": automation.DigitalTriggerLinkedChannelState.HIGH}
        if trigger[1] not in kinds or any(state not in states for _, state in links):
            raise NotChecked("--trigger КАНАЛ=rising|falling, --link КАНАЛ=low|high")
        mode = automation.DigitalTriggerCaptureMode(
            trigger_type=kinds[trigger[1]], trigger_channel_index=trigger[0],
            after_trigger_seconds=args.seconds, trim_data_seconds=args.pre,
            linked_channels=[automation.DigitalTriggerLinkedChannel(c, states[s]) for c, s in links])
        deadline = args.timeout + args.seconds
    elif links or args.pre is not None:
        raise NotChecked("--link и --pre работают только вместе с --trigger")
    else:
        mode = automation.TimedCaptureMode(duration_seconds=args.seconds)
        # Запас на передачу и обработку хвоста данных после конца захвата.
        deadline = args.seconds + 30
    capture = automation.CaptureConfiguration(buffer_size_megabytes=args.buffer_mb, capture_mode=mode)
    return device, capture, deadline


def parse_pair(text: str, option: str) -> tuple[int, str]:
    """Разобрать КАНАЛ=ЗНАЧЕНИЕ; NotChecked с именем ключа при ошибке."""
    channel, separator, value = text.partition("=")
    if not separator or not channel.strip().isdecimal() or not value.strip():
        raise NotChecked(f"{option} {text}: нужно КАНАЛ=ЗНАЧЕНИЕ")
    return int(channel), value.strip()


def export(automation, capture, folder: Path, analyzers: list[Analyzer]) -> None:
    """Добавить анализаторы и выгрузить digital.csv и table.csv в folder. ПИШЕТ файлы руками сервера.

    Ответ сервера "готово" не доказывает, что файл лежит у нас: сервер на другом ПК пишет на свой диск.
    Поэтому наличие и размер проверяются здесь.
    """
    handles = [capture.add_analyzer(item.name, label=item.label, settings=item.settings) for item in analyzers]
    channels = sorted({channel for item in analyzers for channel in item.channels().values()})
    capture.export_raw_data_csv(directory=str(folder), digital_channels=channels)
    hexadecimal = automation.RadixType.HEXADECIMAL
    capture.export_data_table(
        filepath=str(folder / TABLE_NAME),
        analyzers=[automation.DataTableExportConfiguration(handle, hexadecimal) for handle in handles])
    for name in (DIGITAL_NAME, TABLE_NAME):
        require_file(folder / name)


def require_file(path: Path) -> None:
    """NotChecked, если сервер не оставил непустой файл по этому пути."""
    if not path.is_file() or path.stat().st_size == 0:
        raise NotChecked(f"сервер ответил без ошибки, но файла {path} нет или он пуст (сервер на другом ПК?)")


def run_server(args, analyzers: list[Analyzer], folder: Path, report: Report) -> None:
    """Режимы capture и open: захват или открытие, сохранение .sal, выгрузка. ПИШЕТ файлы в folder.

    Захват закрывается в любом случае: открытые захваты держат память сервера. Сбой устройства - захват не
    сохраняется (так советует Saleae), NotChecked. Триггер не сработал - записанное сохраняется, NotChecked.
    """
    automation = load_library()
    with open_manager(automation, args.server, args.port) as manager:
        try:
            info = manager.get_app_info()
            report.numbers["server_version"] = info.app_version
            if args.mode == "open":
                source = args.file.resolve()
                if not source.is_file():
                    raise NotChecked(f"нет файла {source}")
                neighbour = source.parent / REPORT_NAME
                if neighbour.is_file():
                    # Сам .sal симулятора от настоящего не отличить; признак лежит в отчёте рядом с ним.
                    report.simulation = bool(json.loads(neighbour.read_text(encoding="utf-8")).get("simulation"))
                with manager.load_capture(str(source)) as capture:
                    export(automation, capture, folder, analyzers)
                report.add("info", "захват открыт из файла: устройство, порог и частота скрипту не видны")
                return
            device = choose_device(automation, manager, args.device, args.simulate, args.threshold)
            report.simulation = device.is_simulation
            report.numbers["device"] = f"{device.device_type.name} {device.device_id}"
            settings, mode, deadline = build_configuration(automation, args, analyzers)
            last = 15 if device.device_type == automation.DeviceType.LOGIC_PRO_16 else 7
            if max(settings.enabled_digital_channels) > last:
                raise NotChecked(f"у {device.device_type.name} каналы 0..{last}")
            with manager.start_capture(device_id=device.device_id, device_configuration=settings,
                                       capture_configuration=mode) as capture:
                fired = True
                try:
                    capture.wait(timeout_seconds=deadline)
                except automation.WaitTimeoutError:
                    fired = False
                    capture.stop()
                # Сначала запись на диск: сбой разбора или выгрузки не должен стоить повторного захвата.
                capture.save_capture(str(folder / SAL_NAME))
                require_file(folder / SAL_NAME)
                if not fired:
                    raise NotChecked(f"захват не закончился за {deadline:g} с (триггер не сработал?); "
                                     f"записанное лежит в {SAL_NAME}")
                export(automation, capture, folder, analyzers)
            report.numbers.update(seconds=args.seconds, threshold=args.threshold)
            report.add("info", f"записано {args.seconds:g} с{' после триггера' if args.trigger else ''}, частота "
                               f"{args.rate:g}, порог {args.threshold or 'постоянный'}")
        except NotChecked:
            raise
        except Exception as error:  # SaleaeError, grpc.RpcError при гибели сервера: причину - пользователю
            hint = ""
            if isinstance(error, automation.InvalidRequestError) and args.mode == "capture":
                hint = ". Проверьте, что частота доступна модели при таком числе каналов (LOGIC2.md, частоты)"
            raise NotChecked(f"сервер: {type(error).__name__}: {error}{hint}") from None


# --------------------------------------------------------------------------- командная строка


def print_settings() -> None:
    """Вывести таблицу анализаторов, настроек и значений."""
    for kind, (name, table) in ANALYZERS.items():
        print(f"{kind} - '{name}'")
        for key, setting in table.items():
            if setting.kind == "choice" and len(setting.choices) > 10:
                values = "1..64"
            elif setting.kind == "choice":
                values = " | ".join(f"{short} = '{text}'" for short, text in setting.choices.items())
            elif setting.kind == "int":
                values = f"{setting.low}..{setting.high}"
            else:
                values = {"channel": "номер канала", "bool": "yes | no"}[setting.kind]
            print(f"  {setting.short}{'*' if setting.required else ''} ('{key}'): {values}")
    print("* - обязательна. Ещё: label=метка; hz=частота такта у i2c и spi (серверу не передаётся)")


def channel_list(text: str) -> list[int]:
    """Список каналов "0,1,5" для argparse; ValueError при ошибке."""
    return [int(part) for part in text.split(",")]


def build_parser() -> argparse.ArgumentParser:
    """Описание командной строки. Ошибка аргументов у argparse - код 2, он же "не проверено"."""
    parser = argparse.ArgumentParser(description="Захват и проверка обмена анализатором Saleae (Logic 2)")
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("settings", help="показать анализаторы и их настройки")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--analyzer", action="append", required=True, metavar="'uart;rx=0;baud=115200'")
    common.add_argument("--tolerance", type=parse_number, default=0.02, help="допуск скорости, доля до 0.05 (0.02 = 2%%)")
    common.add_argument("--max-gap", type=parse_number, help="UART: наибольшая допустимая пауза, с")
    common.add_argument("--rtu", action="store_true", help="UART: собрать кадры Modbus RTU по паузам, проверить CRC")
    common.add_argument("--max-nack", type=int, default=0, help="I2C: сколько NACK допустимо")
    common.add_argument("--column", action="append", default=[], metavar="КАНАЛ=ИМЯ", help="своё имя столбца")
    server = argparse.ArgumentParser(add_help=False)
    server.add_argument("--out", type=Path, required=True, help="новая или пустая папка результата")
    server.add_argument("--server", choices=("connect", "gui", "headless"), default="connect")
    server.add_argument("--port", type=int, default=10430)
    capture = modes.add_parser("capture", parents=[common, server], help="снять захват")
    capture.add_argument("--rate", type=parse_number, required=True, help="цифровая частота, например 10M")
    capture.add_argument("--seconds", type=parse_seconds, required=True,
                         help="длительность в секундах (5 минут = 300); с --trigger - после него")
    capture.add_argument("--channels", type=channel_list, help="каналы через запятую; по умолчанию - нужные")
    capture.add_argument("--threshold", type=float, choices=(1.2, 1.8, 3.3), help="порог, только Logic Pro")
    capture.add_argument("--glitch", action="append", default=[], metavar="0=100n")
    capture.add_argument("--trigger", metavar="0=falling")
    capture.add_argument("--link", action="append", default=[], metavar="1=low")
    capture.add_argument("--pre", type=parse_number, help="сколько секунд до триггера оставить")
    capture.add_argument("--timeout", type=parse_seconds, default=30, help="сколько ждать триггер, в секундах")
    capture.add_argument("--buffer-mb", type=int, default=2000)
    who = capture.add_mutually_exclusive_group()
    who.add_argument("--device", help="серийный номер")
    who.add_argument("--simulate", choices=sorted(SIMULATORS), help="симулятор: проверка скрипта, не платы")
    opened = modes.add_parser("open", parents=[common, server], help="разобрать готовый .sal")
    opened.add_argument("file", type=Path)
    opened.add_argument("--rate", type=parse_number, help="частота, с которой снят файл")
    parsed = modes.add_parser("parse", parents=[common], help="проверить выгруженные CSV без сервера")
    parsed.add_argument("folder", type=Path)
    parsed.add_argument("--rate", type=parse_number, help="частота, с которой снято")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Точка входа. Возвращает код выхода 0/1/2; в режимах capture и open пишет report.json в папку результата."""
    args = build_parser().parse_args(argv)
    if args.mode == "settings":
        print_settings()
        return EXIT_OK
    report = Report()
    folder: Path | None = None
    try:
        if not 0 < args.tolerance <= 0.05:
            raise NotChecked(f"--tolerance {args.tolerance:g}: это доля, а не проценты (2% = 0.02); "
                             "больше 0.05 кадр 8N1 не держит")
        analyzers = parse_analyzers(args.analyzer)
        columns = dict(parse_pair(text, "--column") for text in args.column)
        rate = args.rate
        if args.mode == "parse":
            source = args.folder
            earlier = source / REPORT_NAME
            if earlier.is_file():
                # Без этого повторный разбор захвата симулятора выдал бы "подтверждено".
                saved = json.loads(earlier.read_text(encoding="utf-8"))
                report.simulation = bool(saved.get("simulation"))
                rate = rate or saved.get("rate")
        else:
            source = args.out.resolve()
            if source.exists() and (not source.is_dir() or any(source.iterdir())):
                raise NotChecked(f"{source} не пуста: старые файлы сошли бы за новые, дайте другую --out")
            source.mkdir(parents=True, exist_ok=True)
            folder = source
            run_server(args, analyzers, folder, report)
        analyse(source, analyzers, report, rate, columns, args.tolerance, args.max_gap, args.max_nack,
                args.rtu)
    except (NotChecked, json.JSONDecodeError, OSError) as reason:
        report.add("unknown", str(reason))
    if report.simulation:
        report.add("unknown", "источник - симулятор: сигналы выдуманы, о плате это не говорит ничего")
    code = report.exit_code()
    marks = {"ok": "ДА ", "bad": "НЕТ", "unknown": "?  ", "info": "   "}
    for level, text in report.lines:
        print(f"{marks[level]} {text}")
    print({EXIT_OK: "ИТОГ: подтверждено на записанном отрезке", EXIT_BAD: "ИТОГ: найдено расхождение",
           EXIT_UNKNOWN: "ИТОГ: не проверено"}[code])
    if folder is not None:
        (folder / REPORT_NAME).write_text(json.dumps({
            "exit_code": code, "simulation": report.simulation, "rate": args.rate, "analyzers": args.analyzer,
            "numbers": report.numbers, "lines": report.lines}, ensure_ascii=False, indent=1), encoding="utf-8")
    return code


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
