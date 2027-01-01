#!/usr/bin/env python3
"""Расчёт схемы в ngspice с вердиктом: PASS / FAIL / НЕ ПРОВЕРЕНО.

Зачем: ngspice возвращает «успех» и тогда, когда схема не разобрана, измерение .meas не удалось или
анализ прерван. Скрипт считает успехом только число, которое получено и попало в заданные пределы.

Движок — ngspice.dll из KiCad (ctypes, установка и пакеты Python не нужны). Другая копия — переменная NGSPICE_DLL.

Запуск:   python -X utf8 spice_run.py схема.cir [--corners] [--mc N] [--refine] [--csv ФАЙЛ] [--plot ФАЙЛ.svg ...]
Коды выхода: 0 — все проверки PASS; 1 — есть FAIL; 2 — НЕ ПРОВЕРЕНО (ошибка схемы, анализа, измерения или самого файла).

Директивы в файле схемы (для ngspice это комментарии; до .end):
  *! check ИМЯ МИН МАКС [пояснение]     предел для измерения; «-» — граница не задана
  *! let АНАЛИЗ ИМЯ ВЫРАЖЕНИЕ           ИМЯ = последняя точка выражения после анализа (op, dc, tran, ac)
  *! tol ЧТО ПРОЦЕНТ                    разброс ±%: параметр из .param или элемент R, L, C, V, I (для --corners и --mc)
  *! range ЧТО МИН МАКС                 то же пределами (питание, нагрузка)
  *! sweep ЧТО МИН МАКС ТОЧЕК           параметр, худшее у которого внутри диапазона (момент, частота, нагрузка):
                                        с --corners все точки сочетаются с углами остальных
  *! temp T1 [T2 ...]                   температуры, °C: расчёт на каждой; номинал — ближайшая к 27
  *! netlist ФАЙЛ                       взять схему из файла (экспорт KiCad); его анализы, .meas и .control отбрасываются
  *! compat РЕЖИМ                       режим совместимости моделей: psa (PSpice), ltpsa (LTspice + PSpice), ...

ЧИТАЕТ файл схемы и подключённые модели. ПИШЕТ только файлы, указанные в --csv, --plot, --json.
"""
import argparse
import ctypes as C
import glob
import itertools
import json
import math
import os
import random
import re
import subprocess
import sys
import tempfile
import time

NOT = "НЕ ПРОВЕРЕНО"
FULL = 8            # до стольких параметров углы перебираются полностью (2^8 = 256 прогонов)
BENT = 6            # при большем числе: сколько немонотонных параметров ещё перебираем полностью

# Множители SPICE. M и m — милли; мега — MEG; A — атто, F — фемто. Буквы после множителя ngspice не читает.
SUFFIX = {"t": 1e12, "g": 1e9, "meg": 1e6, "k": 1e3, "mil": 25.4e-6, "m": 1e-3, "u": 1e-6, "n": 1e-9,
          "p": 1e-12, "f": 1e-15, "a": 1e-18}
NUM = re.compile(r"^([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)(meg|mil|[tgkmunpfa])?[a-z%]*$", re.I)
ARG = r"\{[^}]*\}|'[^']*'|[^\s,()]+"           # число или выражение в скобках/кавычках
ANALYSES = ("op", "dc", "ac", "tran", "noise", "tf", "sens", "pz", "disto", "sp")
TIMEFUN = re.compile(r"\b(pulse|sin|exp|pwl|sffm|am|trnoise|trrandom)\b", re.I)
# Строки движка, после которых результату нельзя верить, даже если числа напечатаны.
FATAL = re.compile(r"yyparse|syntax error|not parsed|aborted|timestep too small|no such vector|can't find|could not find|"
                   r"unknown (model|parameter|subckt|device)|fatal|undefined|cannot (open|find|parse|compute|recover)|"
                   r"no simulations run|iteration limit|doanalyses|^\s*error|singular matrix|no dc path|unrecogni[sz]ed|"
                   r"too few|too many|incomplete|formula\(\) error|not enough|expression err|not a valid .* instance line|"
                   r"non-existent node|has exceeded", re.I)
# Паспортные поля моделей производителей, которых в расчёте ngspice нет: только предупредить
RATING = re.compile(r"unrecogni[sz]ed parameter \((iave|vpk|bvcbo|bvceo|bvbe)\)", re.I)
RESULT = re.compile(r"^\s*\S+\s*=?\s+[-+]?\d[\d.]*(e[-+]?\d+)?\b", re.I)   # «имя = число» и таблица узлов
ATTO = re.compile(r"^[+-]?[\d.]+(e[+-]?\d+)?A(mp\w*)?$", re.I)
MEAS_FAIL = re.compile(r"\.?meas\S*\s+\S+\s+(\S+)\b.*fail", re.I)
COMPAT = re.compile(r"^(ps|lt|hs|spe|ki|eg|s3|ll|xs|a)+$")
OPTIONS = set("""temp tnom reltol abstol vntol chgtol trtol trtol gmin gminsteps srcsteps itl1 itl2 itl3 itl4 itl5 itl6 method maxord
 pivtol pivrel klu sparse noacct acct list node nopage nomod opts seed seedinfo savecurrents defl defw defad defas badmos3
 rshunt cshunt ramptime scale numdgt interp noinit noopiter warn maxwarns autostop minbreak trytocompact xmu keepopinfo
 indverbosity limpts limtim delmin post width optran nofreqmod cptime convlimit convstep convabsstep autopartial probe""".split())


class DeckError(Exception):
    """Ошибка в файле схемы или в директивах: расчёт не имеет смысла (код выхода 2)."""


def num(text):
    """Число SPICE («4.7k», «10uF», «1MEG») -> float. ValueError, если это не число."""
    m = NUM.match(text.strip())
    if not m:
        raise ValueError(text)
    return float(m.group(1)) * SUFFIX.get((m.group(2) or "").lower(), 1.0)


def strict(text):
    """Число в директиве «*!». Здесь запись наша, поэтому «2A», «1M» и «1F» — ошибка, а не атто, милли и фемто."""
    m = NUM.match(text)
    if m and m.group(2) and (m.group(2) in "aA" or m.group(2) in ("M", "F")):
        raise DeckError(f"«{text}»: SPICE прочтёт это как {fmt(num(text))}. Пишите число без единицы (2), милли — m, "
                        "мега — MEG, фемто — f")
    return num(text)


def fmt(x):
    """Число для таблицы: инженерный вид с приставкой, 5 значащих цифр."""
    if x is None:
        return "—"
    if isinstance(x, float) and not math.isfinite(x):
        return str(x)
    x = float(f"{x:.5g}")         # сначала округлить: иначе 0,999998 печатается как 1000m
    if x == 0:
        return "0"
    e = int(math.floor(math.log10(abs(x)) / 3)) * 3
    names = {12: "T", 9: "G", 6: "M", 3: "k", 0: "", -3: "m", -6: "µ", -9: "n", -12: "p"}
    if e in names:
        return f"{x / 10 ** e:.5g}{names[e]}"
    return f"{x:.5g}"


# ------------------------------------------------------------------------------------------ строки SPICE

def strip_comment(s, compat):
    """Снимает комментарий в конце строки так же, как ngspice: «;», «//», «$» после пробела или запятой.

    Это делается до склейки продолжений: иначе «$ текст» в середине карты съел бы все следующие строки «+».
    В режиме PSpice «$» без пробела — часть имени узла. Внутри двойных кавычек (пути) не режем.
    """
    dollar = r"(?:(?<=[\s,])|^)\$(?=\s|$)" if compat and "ps" in compat else r"(?:(?<=[\s,])|^)\$"
    for m in re.finditer(r'"[^"]*"|;|//|' + dollar, s):
        if not m.group().startswith('"'):
            return s[:m.start()].rstrip()
    return s.rstrip()


def join(lines, first, compat):
    """Склеивает строки продолжения «+», снимает комментарии. Отдаёт (номер строки, текст); строки «*…» — как есть."""
    out = []
    for n, s in enumerate(lines, first):
        s = s.strip()
        if s.startswith("*"):
            out.append((n, s))
            continue
        s = strip_comment(s, compat)
        if s.startswith("+"):
            # комментарии между строкой и её продолжением SPICE допускает — ищем последнюю не-комментарий
            k = next((i for i in range(len(out) - 1, -1, -1) if not out[i][1].startswith("*")), None)
            if k is not None:
                out[k] = (out[k][0], out[k][1] + " " + s[1:].strip())
                continue
        if s:
            out.append((n, s))
    return out


def read_text(path):
    """Текст файла: UTF-8, иначе cp1251. DeckError, если не читается ни так, ни так."""
    with open(path, "rb") as f:
        raw = f.read()
    for enc in ("utf-8-sig", "cp1251"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    raise DeckError(f"{path}: кодировка не UTF-8 и не cp1251")


LOOKALIKE = set("АВЕКМНОРСТУХаеорсухі")       # кириллица, неотличимая на вид от латиницы
UNIT = re.compile(r"^([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?(?:meg|[tgkmunpµμ])?)(Ω|Ω|Ом|Ф|Гн|В|А|Вт|Гц|F|H|V|A|Hz)?$", re.I)


# Сколько слов после имени элемента — узлы (имена); дальше идут номинал, модель, параметры
NODES = dict.fromkeys("RCLVIDBFHWK", 2) | dict.fromkeys("QJ", 3) | dict.fromkeys("EGSTM", 4)


def latin_values(where, s):
    """Числа с русскими единицами («4.7kОм», «10µF») переводит в запись SPICE; число с русским множителем — ошибка.

    Возвращает исправленную строку. Без этого «10к» стало бы 10 Ом без всякого сообщения.
    """
    if s.isascii():
        return s
    w = s.split()
    head = w[0][0].upper()
    last = NODES.get(head, 0) if head.isalpha() else 0
    for i, x in enumerate(w):
        if x.isascii():
            continue
        # Имя цепи может начинаться с цифры («+24В», «3В3»): в позициях узлов и внутри v(..), i(..) это не число
        name = 0 < i <= last or (head == "X" or w[0].lower() == ".subckt") and "=" not in x
        value = "" if name else re.sub(r"\b[vi][a-z]*\([^()]*\)", "", x, flags=re.I)
        m = UNIT.match(value) if re.match(r"^[+-]?\.?\d", value) else None
        if m:
            w[i] = m.group(1).replace("µ", "u").replace("μ", "u")
        elif re.match(r"^[+-]?\.?\d", value) or re.search(r"[={'(,][+-]?\.?\d[\d.]*[^\x00-\x7f]", value):
            raise DeckError(f"{where}: не-латинская буква в числе «{x}»; SPICE множитель не поймёт (10к станет 10): {s}")
        elif i == 0 and not x[0].isascii():
            raise DeckError(f"{where}: не-латинская буква в начале имени элемента «{x}»: {s}")
        elif i >= 4 and NUM.match(w[i - 1]) and w[0][0].upper() in "RCLVI":
            raise DeckError(f"{where}: не-латинская единица отдельным словом «{w[i - 1]} {x}»: пишите слитно и латиницей: {s}")
        else:
            for run in re.findall(r"[^\W\d_]+", x):
                odd = [c for c in run if not c.isascii()]
                if odd and len(odd) < len(run) and all(c in LOOKALIKE for c in odd):
                    raise DeckError(f"{where}: в имени «{x}» не-латинская «{odd[0]}» выглядит как латинская: {s}")
    return " ".join(w)


class Alias:
    """Латинские имена вместо русских: ngspice заменяет каждый байт кириллицы на «_», и цепи «вход» и «база» у него
    сливаются в одну. Первая латинская буква имени сохраняется — по ней SPICE узнаёт тип элемента."""
    NAME = re.compile(r"[^\s(),\"'{}=.@\[\]:]*[^\x00-\x7f][^\s(),\"'{}=.@\[\]:]*")                 # имя цепи, элемента, модели
    TERM = re.compile(r"[^\s(),\"'{}=.@\[\]:+\-*/^<>?&|!~]*[^\x00-\x7f][^\s(),\"'{}=.@\[\]:+\-*/^<>?&|!~]*")      # имя в формуле
    PROBE = re.compile(r"(\b[vi][a-z]*\([^()]*\))", re.I)

    def __init__(self):
        self.to, self.back = {}, {}

    def _one(self, m):
        k = m.group().lower()
        if k not in self.to:
            a = (k[0] if "a" <= k[0] <= "z" else "n") + f"zu{len(self.to) + 1}x"
            self.to[k], self.back[a] = a, m.group()
        return self.to[k]

    def formula(self, s):
        """Выражение: имена разделяют и знаки действий, но внутри v(..) и i(..) имя цепи «вход+» — целое."""
        return "".join((self.NAME if i % 2 else self.TERM).sub(self._one, x) for i, x in enumerate(self.PROBE.split(s)))

    def hide(self, s):
        """Строка схемы -> только ASCII. Пути в .include не трогаются."""
        if s.isascii() or re.match(r"^\s*\.(inc|lib)", s, re.I):
            return s
        if s.lower().startswith(".param"):
            return self.formula(s)
        a, eq, b = s.partition("=") if s[0] in "Bb" else (s, "", "")
        # формулы в {} и '' — по правилам выражения, остальное — имена
        out = "".join(self.formula(x) if i % 2 else self.NAME.sub(self._one, x)
                      for i, x in enumerate(re.split(r"(\{[^}]*\}|'[^']*')", a)))
        return out + eq + self.formula(b)

    def show(self, s):
        """Обратно: имена в сообщениях движка и в названиях векторов."""
        return re.sub(r"[a-z]zu\d+x", lambda m: self.back.get(m.group().lower(), m.group()), s, flags=re.I) if self.to else s


# ------------------------------------------------------------------------------------------ разбор файла схемы

class Deck:
    """Файл схемы: тело без анализов и измерений, отдельно — анализы, измерения и директивы «*!»."""

    def __init__(self, path):
        self.path = os.path.abspath(path)
        self.checks, self.lets, self.vars, self.temps, self.compat = {}, [], {}, [], None
        self.analyses, self.meas, self.body, self.warn = [], [], [], []
        self.defs, self.alias = {}, Alias()
        lines = read_text(self.path).splitlines()
        if not lines:
            raise DeckError("файл пуст")
        self.title = lines[0].strip()
        for s in lines:                       # режим нужен раньше разбора: от него зависит смысл «$»
            m = re.match(r"^\s*\*!\s*compat\s+(\S+)", s, re.I)
            if m:
                self.compat = m.group(1).lower()
                if not COMPAT.match(self.compat):
                    raise DeckError(f"compat {m.group(1)}: такого режима нет. PSpice — psa, LTspice — ltpsa, HSPICE — hsa")
        self._split(join(lines[1:], 2, self.compat))
        self._title(self.title, [s for _, s in self.body], "первая строка файла")
        self._files()
        self._look()
        self._validate()

    # ---- чтение строк

    def _title(self, t, body, where):
        """Первая строка SPICE — всегда заголовок. Элемент или директива там пропали бы без сообщения."""
        msg = f"{where} «{t}» — для SPICE это заголовок, она выбрасывается: вставьте перед ней строку с названием"
        if t.startswith("*!") or (t.startswith(".") and not t.lower().startswith(".title")):
            raise DeckError(msg)
        if t.startswith("*") or t.startswith("."):
            return
        w = t.lower().split()
        nodes = {x for s in body if s[0] != "." for x in s.lower().split()[1:]} | {"0", "gnd"}
        # Узнаём элемент по узлам: второе и третье слово встречаются в схеме. Если в первом слове нет цифры («Filter in out»),
        # нужно ещё, чтобы дальше шло число, формула, вид источника или имя модели
        models = {x.split()[1].lower() for x in body if x.lower().startswith((".model", ".subckt")) and len(x.split()) > 1}
        rest = any(NUM.match(x) or x[0] in "{'" or "=" in x or x in models or TIMEFUN.match(x) or x in ("dc", "ac") for x in w[3:])
        if len(w) >= 3 and re.match(r"^[a-z]\w*$", w[0]) and w[1] in nodes and w[2] in nodes and (rest or re.search(r"\d", w[0])):
            raise DeckError(msg + " (а если это и есть название, начните его с «* »)")
        if len(w) >= 4 and re.match(r"^[rclvidqmjxefghbkswt]\d+$", w[0]) and NUM.match(w[3]):
            raise DeckError(msg)

    def _split(self, lines):
        """Раскладывает строки своего файла: директивы, анализы, измерения, тело."""
        depth, ended = 0, False
        for n, s in lines:
            low = s.lower()
            if s.startswith("*"):
                if re.match(r"^\*+\s+!\s*(check|let|tol|range|temp|netlist|compat)\b|^\*\*+!", low):
                    raise DeckError(f"строка {n}: директива пишется слитно, «*!»: {s}")
                if s.startswith("*!"):
                    if ended:
                        raise DeckError(f"строка {n}: директива после .end не читается, перенесите её выше: {s}")
                    w = s[2:].split()
                    if w and w[0].lower() == "netlist":
                        self._netlist(n, s[2:].strip()[7:].strip())
                    else:
                        self._directive(n, w)
                continue
            if ended:
                continue
            if low == ".end":
                ended = True
                continue
            if low.startswith(".control"):
                raise DeckError(f"строка {n}: блок .control не поддерживается — его итог нельзя проверить. "
                                "Анализ — карточкой (.tran, .ac, .dc, .op), измерения — .meas и «*! let»")
            s = latin_values(f"строка {n}", s)
            depth += low.startswith(".subckt")
            word = low.split()[0]
            if depth == 0 and word[0] == "." and word[1:] in ANALYSES:
                self.analyses.append((n, word[1:], s))
            elif depth == 0 and word in (".meas", ".measure"):
                self._meas(n, s)
            elif word == ".step":
                raise DeckError(f"строка {n}: .step — команда LTspice, ngspice её не выполняет: "
                                "используйте «*! range» / «*! tol» с --corners")
            else:
                self.body.append((f"строка {n}", s))
            depth -= low.startswith(".ends")

    def _meas(self, n, s):
        """Одно .meas: приводит запись имён цепей к понятной ngspice и отсекает формы, которые молча дают не то."""
        p = s.split()
        if len(p) < 4:
            raise DeckError(f"строка {n}: неполное измерение: {s}")
        kind, name = p[1].lower(), p[2].lower()
        self._name(n, p[2])
        func = p[3].lower()
        if func in ("max", "min", "pp", "avg", "rms", "integ", "integral") and re.search(r"\btd\s*=", s, re.I):
            raise DeckError(f"строка {n}: TD= у {p[3]} ngspice молча пропускает; задайте окно FROM=.. TO=..: {s}")
        if "par(" not in s.lower():
            # Напряжение между узлами .meas не понимает; par('v("a","b")') — понимает, но в .ac даёт действительную часть
            pair = re.compile(r'\b(v[a-z]*)\(\s*"?([^\s"(),]+)"?\s*,\s*"?([^\s"(),]+)"?\s*\)', re.I)
            if pair.search(s):
                if kind in ("ac", "sp", "noise"):
                    raise DeckError(f"строка {n}: разность узлов в .meas {kind} не измеряется. Добавьте «Ed d 0 a b 1» "
                                    f"и измеряйте vm(d) или vdb(d): {s}")
                s = pair.sub(r"""par('v("\2","\3")')""", s)
            else:
                # кавычек в v("/net") .meas не понимает, а выражение par(...) — наоборот, без них не разберётся
                s = re.sub(r'\b(v[a-z]*)\(\s*"([^"]+)"\s*\)', r"\1(\2)", s, flags=re.I)
        if re.search(r"par\('[^']*'\)(?![\s=]|$)", s, re.I):
            raise DeckError(f"строка {n}: всё, что после par('...'), ngspice молча отбрасывает; внесите действие внутрь "
                            f"кавычек: {s}")
        if kind == "ac" and re.search(r"(?<![\w.])(v|i)\(", s, re.I):
            self.warn.append(f"строка {n}: в .meas ac запись v(..) и i(..) — действительная часть; модуль — vm(..), дБ — vdb(..)")
        m = re.search(r"@[\w.]+\[\w+\]", s)
        if m and not any(x.lower().startswith(".save") and m.group().lower() in x.lower() for _, x in self.body):
            raise DeckError(f"строка {n}: {m.group()} в .meas без строки «.save all {m.group()}» выше молча даёт 0")
        self.meas.append((n, kind, name, s))

    @staticmethod
    def _name(n, x):
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", x):
            raise DeckError(f"строка {n}: имя измерения «{x}»: нужны латинские буквы, цифры и «_», первой — буква")

    def _directive(self, n, w):
        try:
            k, a = w[0].lower(), w[1:]
            if k == "check":
                lo, hi = (None if x == "-" else strict(x) for x in a[1:3])
                if lo is None and hi is None or (lo is not None and hi is not None and lo > hi):
                    raise ValueError("пределы")
                if a[0].lower() in self.checks:
                    raise DeckError(f"строка {n}: второй check для {a[0]}")
                self.checks[a[0].lower()] = (lo, hi, " ".join(a[3:]))
            elif k == "let":
                if a[0].lower() not in ANALYSES or len(a) < 3:
                    raise ValueError("анализ")
                self._name(n, a[1])
                # в let имя цепи с «/», «-», «+» без кавычек читается как арифметика

                def quote(m):
                    return m.group(1) + "(" + ",".join(
                        x if re.match(r"^([A-Za-z_]\w*|\d+)$", x) else f'"{x}"' for x in re.split(r"\s*,\s*", m.group(2))) + ")"
                expr = re.sub(r'\b(v[a-z]*)\(\s*([^\s"(),]+(?:\s*,\s*[^\s"(),]+)?)\s*\)', quote, " ".join(a[2:]), flags=re.I)
                self.lets.append((n, a[0].lower(), a[1].lower(), expr))
            elif k in ("tol", "range", "sweep"):
                if a[0].lower() in self.vars:
                    raise DeckError(f"строка {n}: разброс {a[0]} задан дважды")
                if k == "tol":
                    p = float(a[1].rstrip("%"))
                    if not 0 < p < 100:
                        raise ValueError("процент")
                    self.vars[a[0].lower()] = ("tol", p)
                else:
                    lo, hi = strict(a[1]), strict(a[2])
                    if lo >= hi:
                        raise ValueError("мин не меньше макс")
                    self.vars[a[0].lower()] = ("range", lo, hi)
                    if k == "sweep":
                        c = int(a[3])
                        if not 3 <= c <= 200:
                            raise ValueError("точек от 3 до 200")
                        self.vars[a[0].lower()] = ("sweep", lo, hi, c)
            elif k == "temp":
                self.temps = sorted((float(x) for x in a), key=lambda t: abs(t - 27))
                if not self.temps:
                    raise ValueError("нет температур")
            elif k != "compat":
                raise ValueError("неизвестная директива")
        except (IndexError, ValueError) as e:
            raise DeckError(f"строка {n}: не понята директива «*! {' '.join(w)}» ({e})") from None

    def _netlist(self, n, name):
        """Вставляет чужую схему без заголовка, анализов, измерений, .control и .end: они задаются в своём файле."""
        p = os.path.join(os.path.dirname(self.path), name.strip("\"'"))
        if not name or not os.path.isfile(p):
            raise DeckError(f"строка {n}: нет файла схемы {p}")
        base, lines = os.path.basename(p), read_text(p).splitlines()
        depth, skip, control, mine = 0, [], None, []
        for k, s in join(lines[1:], 2, self.compat):
            low, where = s.lower(), f"{base}, строка {k}"
            if s.startswith("*"):
                if s.startswith("*!"):
                    raise DeckError(f"{where}: директивы «*!» пишутся в своём файле, здесь они не читаются: {s}")
                continue
            if control is not None:
                if low.startswith(".endc"):
                    skip.append(".control {" + "; ".join(control) + "}")
                    control = None
                else:
                    control.append(s)
                continue
            if low.startswith(".control"):
                control = []
                continue
            if low == ".end":
                break
            s = latin_values(where, s)
            word = low.split()[0]
            depth += low.startswith(".subckt")
            if depth == 0 and word[0] == "." and (word[1:] in ANALYSES or word in
                                                  (".meas", ".measure", ".probe", ".save", ".print", ".plot", ".step")):
                skip.append(s)
            else:
                mine.append((where, s))
            depth -= low.startswith(".ends")
        if control is not None:
            raise DeckError(f"{base}: блок .control не закрыт (.endc)")
        if lines:
            self._title(lines[0].strip(), [s for _, s in mine], f"{base}: первая строка")
        self.body += mine
        if skip:
            self.warn.append(f"из {base} не взято: " + "; ".join(skip))

    # ---- проверка содержимого

    def _files(self):
        """Собирает определения .model и .subckt из схемы и подключённых файлов; ищет в них то, что ломает расчёт молча."""
        seen = set()

        def scan(rows, folder):
            stack, buf = [], []
            for where, s in rows:
                w = s.split()
                low = w[0].lower()
                if low == ".subckt" and len(w) > 1:
                    if not stack:
                        buf = []
                    stack.append(w[1].lower())
                if stack:
                    buf.append(" ".join(s.lower().split()))
                if low == ".model" and not stack and len(w) > 2:
                    self._define(where, "model", w[1].lower(), " ".join(s.lower().split()))
                if low == ".ends" and stack:
                    name = stack.pop()
                    if not stack:
                        self._define(where, "subckt", name, "\n".join(buf))
                if low in (".include", ".inc", ".lib") and len(w) > 1:
                    m = re.match(r'^\S+\s+("[^"]+"|\'[^\']+\'|\S+)(.*)$', s)
                    name, section = m.group(1).strip("\"'"), m.group(2).strip()
                    p = next((x for x in (os.path.join(folder, name), os.path.join(os.path.dirname(self.path), name))
                              if os.path.isfile(x)), None)
                    section = section.strip("\"'").lower() if low == ".lib" else ""
                    if p and (os.path.abspath(p).lower(), section) not in seen:
                        seen.add((os.path.abspath(p).lower(), section))
                        b = os.path.basename(p)
                        rows2, on = [], not section
                        for k, t in join(read_text(p).splitlines(), 1, self.compat):
                            if t.startswith("*!"):
                                raise DeckError(f"{b}, строка {k}: директивы «*!» пишутся в своём файле: {t}")
                            f = t.lower().split()
                            if section and f[0] == ".lib" and len(f) == 2:       # начало раздела «.lib TT»
                                on = f[1].strip("\"'") == section
                            elif section and f[0] == ".endl":
                                on = False
                            elif on and not t.startswith("*"):
                                rows2.append((f"{b}, строка {k}", t))
                        for wh, t in rows2:
                            first = t.lower().split()[0]
                            if first == ".control" or (first[1:] in ANALYSES and first[0] == "."):
                                raise DeckError(f"{wh}: в подключённом файле {first}; подключается только модель. "
                                                "Для целой схемы — «*! netlist»")
                            # этот файл читает сам ngspice, исправить в нём ничего нельзя: любая не-латиница вне кавычек — ошибка
                            if not re.sub(r'"[^"]*"', "", t).isascii():
                                raise DeckError(f"{wh}: не-латинская буква в подключённом файле: {t}")
                            self._numbers(wh, t, foreign=True)
                        scan(rows2, os.path.dirname(p))
        scan(self.body, os.path.dirname(self.path))

    def _define(self, where, kind, name, text):
        old = self.defs.get((kind, name))
        if old and old != text:
            raise DeckError(f"{where}: .{kind} {name} определён дважды и по-разному; ngspice молча берёт первый")
        self.defs[(kind, name)] = text

    def _look(self):
        """Строки верхнего уровня: номиналы, которые SPICE читает не так, пропавшие значения, опечатки."""
        uic = any(k == "tran" and re.search(r"\buic\b", s, re.I) for _, k, s in self.analyses)
        tran = any(k == "tran" for _, k, _ in self.analyses)
        depth, count = 0, {}
        text = " ".join([s for _, s in self.body] + [m[3] for m in self.meas] + [x[3] for x in self.lets]).lower()
        for t in re.findall(r"[^\s(),\"'{}=]+", text):
            count[t] = count.get(t, 0) + 1
        for where, s in self.body:
            low, w = s.lower(), s.split()
            depth += low.startswith(".subckt")
            inside, k = depth > 0, w[0][0].upper()
            depth -= low.startswith(".ends")
            if low.startswith(".param"):
                for name, v in re.findall(r"([\w.]+)\s*=\s*([^\s{}'\"=]+)", s):
                    self._value(where, name, v, s)
            if low.startswith(".option"):
                for name in re.findall(r"(?:^|\s)([a-z]\w*)(?=\s*=|\s|$)", re.sub(r"=\s*\S+", "= ", low.split(None, 1)[-1])):
                    if name not in OPTIONS:
                        self.warn.append(f"{where}: неизвестная опция {name} — ngspice пропустит её молча: {s}")
            if s[0] != ".":
                self._numbers(where, s, foreign=inside)
            if k not in "RCLVIX" or inside or s[0] == ".":
                continue
            if k == "X":
                self._xparams(where, s)
                continue
            if k in "VI":
                m = re.search(r"\bpulse\s*\(?\s*((?:" + ARG + r"|[\s,])+)", s, re.I)
                a = re.findall(ARG, m.group(1)) if m else []
                if tran and m and any(NUM.match(x) and num(x) == 0 for x in a[3:5]):
                    self.warn.append(f"{where}: фронт PULSE равен 0 — ngspice возьмёт шаг .tran, и ширина импульса "
                                     f"вырастет; задайте фронты явно (10n): {s}")
            if k in "CL" and tran and not uic and re.search(r"\bic\s*=", low):
                self.warn.append(f"{where}: IC= без UIC в .tran не действует; нужен UIC или «.ic v(узел)=..»: {s}")
            for x in w[1:3]:
                if count.get(x.lower(), 0) < 2 and x.lower() not in ("0", "gnd") and "unconnected" not in x.lower():
                    self.warn.append(f"{where}: узел {x} встречается один раз — опечатка в имени?: {s}")

    def _numbers(self, where, s, foreign=False):
        """Все числа строки элемента. foreign — подсхема или подключённый файл: там атто и фемто у C бывают нарочно."""
        w, k = s.split(), s[0].upper()
        if k not in "RCLVIB" or not w[0][0].isalpha():
            return
        if k != "B" and len(w) < 4:
            raise DeckError(f"{where}: у элемента нет номинала (ngspice его выбросит или примет за 0): {s}")
        # Узлы и содержимое v(..), i(..) — имена, а не числа
        tail = re.sub(r"\b[vi]\([^)]*\)", " ", " ".join(w[3:]), flags=re.I)
        if k != "B" and re.match(r"^[+-]?\d+,\d", re.sub(r"^(dc|[rlc])\s*=?\s*(?=[+-]?\d)", "", tail, flags=re.I)):
            raise DeckError(f"{where}: десятичная запятая; SPICE прочтёт другое число, пишите точку: {s}")
        if k in "VI" and re.search(r"\d,\d", tail):
            self.warn.append(f"{where}: «,» между цифрами — для SPICE это разделитель чисел, а не десятичная запятая: {s}")
        if k == "I" and re.search(r"(?<=\s)m(?=\s|$)(?!\s*=)", tail, re.I):
            raise DeckError(f"{where}: «m» отдельным словом — ток пропадёт; множитель пишется слитно (5m): {s}")
        for v in re.findall(r"(?<![\w.])[+-]?[\d.]+[A-Za-z][\w.]*", tail):
            self._value(where, w[0], v, s, soft=foreign and k == "C")

    def _value(self, where, name, v, s, soft=False):
        """Одно значение: 2A — атто, 1M — милли, 1F — фемто, 4k7 — не 4,7k (кроме режима LTspice)."""
        if ATTO.match(v):
            text = f"{where}: «{v}» — это АТТО (2A = 2e-18); ток писать числом без единицы: {s}"
            if not soft:
                raise DeckError(text)
            self.warn.append(text)
        if re.match(r"^\d+[RKMUNP]\d+$", v, re.I) and "lt" not in (self.compat or ""):
            raise DeckError(f"{where}: запись «{v}» SPICE читает неверно, напишите через точку (4.7k): {s}")
        if re.match(r"^[\d.]+M([Oo][Hh][Mm]s?)?$", v):
            self.warn.append(f"{where}: {name}: {v} — это МИЛЛИ, а не мега (мега — MEG): {s}")
        if re.match(r"^[\d.]+F$", v):
            self.warn.append(f"{where}: {name}: {v} — это ФЕМТО (1e-15), а не фарады: {s}")

    def _xparams(self, where, s):
        """Параметр в вызове подсхемы, которого в ней нет, ngspice пропускает молча."""
        head = re.split(r"\bparams:", re.sub(r"\s*=\s*", "=", s), flags=re.I)
        w = [x for part in head for x in part.split()]
        sub = next((x.lower() for x in reversed(w) if "=" not in x), "")
        d = self.defs.get(("subckt", sub))
        if not d:
            return
        known = set(re.findall(r"([\w.]+)\s*=", d.split("\n")[0])) | {"m"}
        for x in w:
            if "=" in x and x.split("=")[0].lower() not in known:
                raise DeckError(f"{where}: у подсхемы {sub} нет параметра {x.split('=')[0]} "
                                f"(есть: {', '.join(sorted(known - {'m'})) or 'никаких'}): {s}")

    def _validate(self):
        if not self.analyses:
            raise DeckError("нет ни одного анализа (.op, .dc, .ac, .tran)")
        kinds = [k for _, k, _ in self.analyses]
        names = [m[2] for m in self.meas] + [x[2] for x in self.lets]
        for x in names:
            if names.count(x) > 1:
                raise DeckError(f"имя измерения «{x}» использовано дважды")
        for n, kind, name, _ in self.meas + self.lets:
            if kinds.count(kind) != 1:
                raise DeckError(f"строка {n}: измерение {name} относится к анализу .{kind}, а их в файле {kinds.count(kind)}: "
                                "нужен ровно один (второй такой же анализ — в отдельном файле)")
        for n, kind, name, s in self.meas:
            card = next(c for _, k, c in self.analyses if k == kind)
            if kind == "dc" and len(re.findall(r"\{[^}]*\}|'[^']*'|\S+", card)) > 5 and re.search(r"\b(find|when|trig)\b", s, re.I):
                raise DeckError(f"строка {n}: при двух источниках в .dc {name} берётся только с первой кривой; оставьте один, "
                                "а второй задайте «*! range» и --corners")
        if any(s.lower().startswith(".ic") for _, s in self.body) and set(kinds) - {"tran"}:
            self.warn.append(".ic удерживает узел только в начале .tran; в .op, .dc и .ac состояние выбирает .nodeset — проверьте его")
        for c in self.checks:
            if c not in names:
                raise DeckError(f"check {c}: нет измерения с таким именем (.meas или «*! let»)")
        if self.temps:
            t = [s for _, s in self.body if s.lower().startswith(".temp")]
            if t:
                self.body = [x for x in self.body if not x[1].lower().startswith(".temp")]
                self.warn.append(f"{'; '.join(t)} отброшено: температуры заданы в «*! temp»")
        # Номиналы изменяемых параметров: из последнего .param верхнего уровня (так читает ngspice) или из элемента
        self.nominal = {}
        for p in self.vars:
            v = self._param(p)
            self.nominal[p] = v
            r = self.vars[p]
            if r[0] != "tol" and not r[1] <= v <= r[2]:
                raise DeckError(f"номинал {p}={v:g} вне своего {r[0]} {r[1]:g}…{r[2]:g}")

    # ---- изменяемые параметры

    def _top(self, start=None):
        """Индексы строк вне подсхем; start — только начинающиеся так."""
        depth = 0
        for i, (_, s) in enumerate(self.body):
            low = s.lower()
            depth += low.startswith(".subckt")
            if depth == 0 and (start is None or low.startswith(start)):
                yield i
            depth -= low.startswith(".ends")

    @staticmethod
    def _param_re(name):
        return re.compile(rf"(?<![\w.])({re.escape(name)}\s*=\s*)([^\s{{}}='\"]+)(?=\s|$)", re.I)

    def _element(self, name):
        """(строка, начало, конец) числа-номинала элемента R/L/C/V/I верхнего уровня; None, если его нет."""
        for i in self._top():
            s = self.body[i][1]
            if name[0] not in "rlcvi" or s.lower().split()[0] != name:
                continue
            m = re.match(r"^\S+\s+\S+\s+\S+\s+(?:dc\s*=?\s*|[rlc]\s*=\s*)?(\S+)", s, re.I)
            if not m or not NUM.match(m.group(1)):
                return None       # «VCC vcc 0 {VCC}»: номинал берётся из одноимённого параметра
            # Число DC у источника с PULSE/SIN в .tran не действует: углы прошли бы вхолостую
            if name[0] in "vi" and TIMEFUN.search(s[m.end(1):]) and any(k == "tran" for _, k, _ in self.analyses):
                raise DeckError(f"{name} из tol/range: в .tran действует PULSE/SIN/PWL, а не число DC; "
                                f"вынесите уровни в .param: {s}")
            if any(k == "dc" and name in c.lower().split() for _, k, c in self.analyses):
                raise DeckError(f"{name} из tol/range: этот источник перебирает .dc, разброс не подействует")
            return i, m.start(1), m.end(1)
        return None

    def _param(self, name):
        val = None
        for i in self._top(".param"):
            for m in self._param_re(name).finditer(self.body[i][1]):
                if not re.match(r"\s*($|[\w.]+\s*(\([^)]*\))?\s*=)", self.body[i][1][m.end():]):
                    raise DeckError(f"{name} из tol/range задан формулой; вынесите число в отдельный .param")
                try:
                    val = num(m.group(2))
                except ValueError:
                    raise DeckError(f"{name} из tol/range задан формулой; вынесите число в отдельный .param") from None
        e = self._element(name)
        if val is not None and e:
            raise DeckError(f"{name} из tol/range — и параметр, и элемент: переименуйте параметр")
        if val is None and not e:
            raise DeckError(f"{name} из tol/range: нет такого числа ни в .param, ни у элемента R/L/C/V/I верхнего уровня "
                            "(формула не годится: вынесите число в .param)")
        return val if val is not None else num(self.body[e[0]][1][e[1]:e[2]])

    def limits(self, name):
        """Нижняя и верхняя граница изменяемого параметра."""
        v, r = self.nominal[name], self.vars[name]
        if r[0] != "tol":
            return r[1], r[2]
        d = abs(v) * r[1] / 100
        return v - d, v + d

    def points(self, name):
        """Значения параметра для перебора: края, у sweep — все точки."""
        lo, hi = self.limits(name)
        if self.vars[name][0] != "sweep":
            return [lo, hi]
        c = self.vars[name][3]
        return [lo + (hi - lo) * i / (c - 1) for i in range(c - 1)] + [hi]

    # ---- текст для ngspice

    @staticmethod
    def _inward(s, kind, card):
        """AT= на самом конце .ac или .dc сдвигает внутрь на 1e-8: последняя точка из-за округления чуть меньше конца,
        и ngspice отказал бы «out of interval»."""
        w, m = card.split(), re.search(r"\bat\s*=\s*(\S+)", s, re.I)
        a = {"ac": (3, 4), "dc": (2, 3)}.get(kind)
        if not m or not a or len(w) <= a[1] or not all(NUM.match(x) for x in (m.group(1), w[a[0]], w[a[1]])):
            return s
        at, lo, hi = num(m.group(1)), num(w[a[0]]), num(w[a[1]])
        if abs(at - hi) > 1e-6 * abs(hi - lo):
            return s
        return s[:m.start(1)] + f"{hi - 1e-8 * (hi - lo):.15g}" + s[m.end(1):]

    def reltol(self):
        """reltol для проверки сходимости: вдесятеро строже заданного, не слабее 1e-4 и не мельче 1e-7."""
        v = 1e-3
        for _, s in self.body:
            if s.lower().startswith(".option"):
                for m in re.finditer(r"\breltol\s*=\s*(\S+)", s, re.I):
                    try:
                        v = num(m.group(1))
                    except ValueError:
                        pass
        return max(1e-7, min(1e-4, v / 10))

    def render(self, analysis, override=None, temp=None, refine=False):
        """Текст схемы с ОДНИМ анализом и его измерениями: при нескольких анализах сразу ngspice молча теряет .meas."""
        body = [s for _, s in self.body]
        for name, val in (override or {}).items():
            e = self._element(name)
            if e:
                i, a, b = e
                body[i] = f"{body[i][:a]}{val:.12g}{body[i][b:]}"
                continue
            for i in self._top(".param"):
                body[i] = self._param_re(name).sub(lambda m: f"{m.group(1)}{val:.12g}", body[i])
        _, kind, card = analysis
        out = ["* circuit"] + body
        if temp is not None:
            out.append(f".options temp={temp:g}")
        if refine:
            out.append(f".options reltol={self.reltol():g}")
            card = finer(card, kind)
        out.append(card)
        if kind == "tran" and tran_stop(card) is None:       # конец формулой: значение посчитает ngspice
            w = re.findall(r"\{[^}]*\}|'[^']*'|\S+", card)
            if len(w) > 2:
                out.append(f".meas tran zz_stop PARAM='{bare(w[2])}'")
        for _, k, name, s in self.meas:
            if k == kind:
                out.append(self._inward(s, kind, card))
                # Границы окна, заданные формулой, считает сам ngspice — их значения нужны для проверки окна
                for tag, x in window(s).items():
                    if not NUM.match(x):
                        out.append(f".meas {kind} zz_{tag}_{name} PARAM='{bare(x)}'")
        return [self.alias.hide(x) for x in out] + [".end"]


def bare(x):
    """Формула без внешних {} или кавычек."""
    return x[1:-1] if x[0] in "{'" else x


def window(meas):
    """Окно измерения: {'from': текст, 'to': текст} — только то, что задано."""
    return {m.group(1).lower(): m.group(2)
            for m in re.finditer(r"\b(from|to)\s*=\s*(\{[^}]*\}|'[^']*'|\S+)", meas, re.I)}


def expr(x):
    """Аргумент карты анализа как текст для формулы в {}: снимает {} и '', число приводит к обычной записи."""
    return f"({x[1:-1]})" if x[0] in "{'" else repr(num(x))


def finer(card, kind):
    """Карта анализа с более мелкой сеткой: .tran — наибольший шаг вчетверо мельче, .dc — шаг вчетверо мельче,
    .ac — точек в 16 раз больше и не кратно исходному (иначе пик между точками снова окажется между точками)."""
    w = re.findall(r"\{[^}]*\}|'[^']*'|\S+", card)
    try:
        if kind == "tran":
            uic = [x for x in w[1:] if x.lower() == "uic"]
            a = [x for x in w[1:] if x.lower() != "uic"]
            step, stop = expr(a[0]), expr(a[1])
            start = expr(a[2]) if len(a) > 2 else "0"
            tmax = expr(a[3]) if len(a) > 3 else f"min({step},({stop}-{start})/50)"
            return " ".join([w[0], "{" + step + "}", "{" + stop + "}", "{" + start + "}", "{(" + tmax + ")/4}"] + uic)
        if kind == "dc":
            if len(w) not in (5, 9):
                raise ValueError(card)
            for i in range(4, len(w), 4):
                w[i] = "{" + expr(w[i]) + "/4}"
            return " ".join(w)
        if kind == "ac":
            n = int(num(w[2]))
            w[2] = str((n - 1) * 16 + 1 if w[1].lower() == "lin" else n * 16 + 1)
            return " ".join(w)
    except (IndexError, ValueError):
        raise DeckError(f"--refine: не понята карта анализа: {card}") from None
    return card


def tran_stop(card):
    """Конечное время .tran числом; None, если задано формулой."""
    w = re.findall(r"\{[^}]*\}|'[^']*'|\S+", card)
    try:
        return num(w[2])
    except (IndexError, ValueError):
        return None


# ------------------------------------------------------------------------------------------ движок (дочерний процесс)

def find_dll():
    """Путь к ngspice.dll: NGSPICE_DLL, затем самая новая версия KiCad. None, если нет."""
    env = os.environ.get("NGSPICE_DLL")
    if env:
        return env if os.path.isfile(env) else None
    found = []
    for var in ("ProgramFiles", "LOCALAPPDATA"):
        root = os.environ.get(var)
        if root:
            found += glob.glob(os.path.join(root, "KiCad", "*", "bin", "ngspice.dll"))
            found += glob.glob(os.path.join(root, "Programs", "KiCad", "*", "bin", "ngspice.dll"))

    def ver(p):
        v = os.path.basename(os.path.dirname(os.path.dirname(p)))
        return [int(x) for x in re.findall(r"\d+", v)]
    return max(found, key=ver) if found else None


class VecInfo(C.Structure):
    """vector_info из sharedspice.h."""
    _fields_ = [("name", C.c_char_p), ("type", C.c_int), ("flags", C.c_short), ("real", C.POINTER(C.c_double)),
                ("comp", C.POINTER(C.c_double)), ("length", C.c_int)]


class Engine:
    """ngspice.dll в этом процессе. Один экземпляр на процесс: после фатальной ошибки библиотека непригодна."""

    def __init__(self, dll, compat):
        os.add_dll_directory(os.path.dirname(dll))
        self.d = d = C.CDLL(dll)
        self.log, self.dead = [], False
        char = C.CFUNCTYPE(C.c_int, C.c_char_p, C.c_int, C.c_void_p)
        ext = C.CFUNCTYPE(C.c_int, C.c_int, C.c_bool, C.c_bool, C.c_int, C.c_void_p)
        bgr = C.CFUNCTYPE(C.c_int, C.c_bool, C.c_int, C.c_void_p)
        # Ссылки на обёртки держим в объекте: иначе Python их удалит, и библиотека вызовет мусор
        self.keep = (char(self._char), char(lambda s, i, u: 0), ext(self._exit), bgr(lambda r, i, u: 0))
        d.ngSpice_Init(self.keep[0], self.keep[1], self.keep[2], None, None, self.keep[3], None)
        d.ngSpice_Command.argtypes = [C.c_char_p]
        d.ngSpice_Circ.argtypes = [C.POINTER(C.c_char_p)]
        d.ngSpice_CurPlot.restype = C.c_char_p
        d.ngSpice_AllVecs.argtypes, d.ngSpice_AllVecs.restype = [C.c_char_p], C.POINTER(C.c_char_p)
        d.ngGet_Vec_Info.argtypes, d.ngGet_Vec_Info.restype = [C.c_char_p], C.POINTER(VecInfo)
        # Модули XSPICE (в том числе spice2poly для моделей с POLY) библиотека сама не подключает
        for cm in sorted(glob.glob(os.path.join(os.path.dirname(os.path.dirname(dll)), "lib", "ngspice", "*.cm"))):
            self.cmd(f"codemodel '{cm}'".replace("\\", "/"))
        if compat:
            self.cmd(f"set ngbehavior={compat}")
        self.take()

    def _char(self, s, i, u):
        self.log.append(s.decode("utf-8", "replace"))
        return 0

    def _exit(self, code, now, quit_, i, u):
        self.dead = True
        self.log.append(f"stderr Error: ngspice завершился аварийно, код {code}")
        return 0

    def cmd(self, s):
        return self.d.ngSpice_Command(s.encode("utf-8"))

    def take(self):
        """Накопленный вывод движка без префиксов потока."""
        out = [re.sub(r"^(stdout|stderr) ?", "", x) for x in self.log]
        self.log = []
        return out

    def names(self):
        p, out, i = self.d.ngSpice_AllVecs(self.d.ngSpice_CurPlot()), [], 0
        while p and p[i]:
            out.append(p[i].decode("utf-8", "replace"))
            i += 1
        return out

    def vectors(self, names):
        """Названные векторы текущего графика: имя -> список; комплексные — модуль."""
        plot, res = self.d.ngSpice_CurPlot(), {}
        for n in names:
            v = self.d.ngGet_Vec_Info(plot + b"." + n.encode())
            if not v or v.contents.length <= 0:
                continue
            v = v.contents
            if v.real:
                res[n] = v.real[:v.length]
            elif v.comp:
                c = C.cast(v.comp, C.POINTER(C.c_double))
                res[n] = [math.hypot(c[2 * k], c[2 * k + 1]) for k in range(v.length)]
        return res

    def run(self, lines, lets, want_vectors, wins):
        """Один анализ. Возвращает измерения, вывод движка, границы оси X и, если нужно, векторы."""
        arr = (C.c_char_p * (len(lines) + 1))(*[x.encode("utf-8") for x in lines], None)
        self.d.ngSpice_Circ(arr)
        log = self.take()
        if not self.dead:
            self.cmd("run")
            log += self.take()
        out = {"meas": {}, "log": log, "vec": {}, "points": 0, "axis": None, "inside": {}, "silent": False}
        for s in log:
            m = re.match(r"^\s*([A-Za-z_][\w.#]*)\s+=\s+([-+]?(?:\d[\d.]*(?:e[-+]?\d+)?|nan|inf\w*))", s, re.I)
            if m:
                out["meas"][m.group(1).lower()] = float(m.group(2).lower().replace("infinity", "inf"))
            m = re.match(r"No\. of Data Rows\s*:\s*(\d+)", s)
            if m:
                out["points"] = int(m.group(1))
        if not self.dead and self.d.ngSpice_CurPlot() != b"const":
            names = self.names()
            ax = [n for n in names if n in ("time", "frequency") or n.endswith("-sweep")]
            x = self.vectors(ax[:1])
            if x:
                v = x[ax[0]]
                out["axis"] = [min(v), max(v), v[-1]]
                # Сколько расчётных точек попало в окно каждого измерения: при нуле точек MAX и AVG молча дают 0
                for name, (a, b) in wins.items():
                    # граница формулой взята из печати ngspice, там 6 знаков; граница числом — точная
                    ea, eb = (1e-12 if isinstance(x, float) else 1e-5 for x in (a, b))
                    a, b = (x if isinstance(x, float) else out["meas"].get(x) for x in (a, b))
                    if a is not None and b is not None:
                        out["inside"][name] = sum(a - ea * abs(a) <= t <= b + eb * abs(b) for t in v)
                if ax[0] == "frequency":
                    # Без источника с AC все напряжения — нули, и верхний предел прошёл бы
                    out["silent"] = all(max(x, default=0) == 0 for n, x in self.vectors(names).items() if n != ax[0])
            if want_vectors:
                out["vec"] = self.vectors(names)
            for name, e in lets:
                self.cmd(f"let zz_{name} = {e}")
                v = self.vectors([f"zz_{name}"])
                if v:
                    out["meas"][name] = v[f"zz_{name}"][-1]
                out["log"] += self.take()
        if not self.dead:
            self.cmd("destroy all")
            self.cmd("remcirc")
            self.take()
        return out


def worker(job_path):
    """Дочерний процесс: выполняет задания из JSON и пишет ответы построчно — упавший движок не губит готовое."""
    with open(job_path, encoding="utf-8") as f:
        job = json.load(f)
    os.chdir(job["cwd"])          # относительные .include и .lib — от папки файла схемы
    eng = Engine(job["dll"], job["compat"])
    with open(job_path + ".out", "w", encoding="utf-8") as f:
        for t in job["tasks"]:
            if eng.dead:
                break
            f.write(json.dumps(eng.run(t["lines"], t["lets"], t["vec"], t["wins"])) + "\n")
            f.flush()
    sys.stdout.flush()
    os._exit(0)                   # мимо выгрузки DLL: она после расчётов иногда роняет процесс


def execute(deck, dll, tasks, deadline):
    """Запускает дочерний процесс, собирает ответы и пояснение. На задания без ответа — None."""
    fd, path = tempfile.mkstemp(suffix=".json", prefix="spice_")
    os.close(fd)
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"cwd": os.path.dirname(deck.path), "dll": dll, "compat": deck.compat, "tasks": tasks}, f)
        note, left = "", deadline - time.monotonic()
        late = "расчёт не уложился в --timeout и остановлен"
        if left <= 0:
            return [None] * len(tasks), late
        try:
            p = subprocess.run([sys.executable, "-X", "utf8", os.path.abspath(__file__), "--worker", path],
                               capture_output=True, timeout=left)
            if p.returncode:
                note = f"процесс ngspice упал, код {p.returncode}: {p.stderr.decode('utf-8', 'replace')[-400:]}"
        except subprocess.TimeoutExpired:
            note = late
        res = []
        if os.path.exists(path + ".out"):
            with open(path + ".out", encoding="utf-8") as f:
                for line in f:
                    try:
                        res.append(json.loads(line))
                    except ValueError:
                        break
        return res + [None] * (len(tasks) - len(res)), note
    finally:
        for x in (path, path + ".out"):
            if os.path.exists(x):
                os.remove(x)


# ------------------------------------------------------------------------------------------ прогоны и вердикт

def complaints(log):
    """(строки, после которых результат под вопросом; остальные предупреждения движка)."""
    bad, warn = [], []
    for i, s in enumerate(log):
        t = s.strip()
        # Строки с числами (результат, напряжения узлов) — не жалобы, даже если цепь зовут error
        if MEAS_FAIL.search(s) or s.startswith("Circuit:") or RESULT.match(s):
            continue
        if RATING.search(s):
            warn.append(t)
        elif FATAL.search(s):
            if t not in bad:
                bad.append(t)
                # Разбор выражения: какое именно место не понято, движок пишет следующей строкой
                if ("yyparse" in s.lower() or t.lower() == "error:") and i + 1 < len(log):
                    bad.append("    " + log[i + 1].strip())
        elif re.match(r"\s*warning", s, re.I) and "redefinition" not in s and t not in warn:
            warn.append(t)
    return bad, warn


def why_missing(log, name):
    """Почему нет измерения: строка отказа и предшествующее ей объяснение движка."""
    for i, s in enumerate(log):
        m = MEAS_FAIL.search(s)
        if m and m.group(1).lower() == name:
            return "ngspice: " + (log[i - 1].strip() + " — " if i else "") + s.strip()
    return ""


def check_window(name, s, got, axis, inside):
    """Окно FROM/TO обязано лежать внутри расчёта и содержать точки: иначе MAX, MIN, PP, AVG молча дают 0.

    Возвращает (беда, предупреждение).
    """
    lim = {}
    for tag, x in window(s).items():
        lim[tag] = num(x) if NUM.match(x) else got.get(f"zz_{tag}_{name}")
        if lim[tag] is None:
            return f"не вычислена граница окна {tag.upper()}={x}", ""
    if not lim or not axis:
        return "", ""
    lo, hi = axis[:2]
    eps = 1e-5 * max(abs(lo), abs(hi), hi - lo)
    if any(v < lo - eps or v > hi + eps for v in lim.values()):
        return f"окно {' '.join(f'{k.upper()}={fmt(v)}' for k, v in lim.items())} выходит за расчёт {fmt(lo)} … {fmt(hi)}", ""
    if "from" in lim and "to" in lim and lim["from"] >= lim["to"]:
        return "окно пустое: FROM не меньше TO", ""
    if re.search(r"\b(max|min|pp|avg|rms|integ|integral)\b", s, re.I) and name in inside:
        if inside[name] == 0 or inside[name] == 1 and re.search(r"\bpp\b", s, re.I):
            return f"в окно попало расчётных точек: {inside[name]}; нужен мельче шаг анализа", ""
        if inside[name] < 5:
            return "", f"{name}: в окне всего {inside[name]} точек, результат груб; нужен мельче шаг анализа"
    return "", ""


def simulate(deck, dll, cases, deadline, vec_first=False):
    """Каждый случай (переопределения, температура, refine) — все анализы файла. Возвращает список итогов."""
    tasks, wins = [], {}
    for _, kind, _ in deck.analyses:
        wins[kind] = {}
        for _, k, name, s in deck.meas:
            w = window(s)
            if k == kind and w:
                wins[kind][name] = [(num(w[t]) if NUM.match(w[t]) else f"zz_{t}_{name}") if t in w else far
                                    for t, far in (("from", -1e300), ("to", 1e300))]
    plan = []
    for i, c in enumerate(cases):
        plan.append([a for a in deck.analyses if a[1] in c.get("only", ANALYSES)])
        for a in plan[-1]:
            tasks.append({"lines": deck.render(a, c.get("override"), c.get("temp"), c.get("refine", False)),
                          "lets": [(n, deck.alias.formula(e)) for _, k, n, e in deck.lets if k == a[1]],
                          "wins": wins[a[1]], "vec": vec_first and i == 0})
    res, note = execute(deck, dll, tasks, deadline)
    out, pos = [], 0
    for i, c in enumerate(cases):
        r = {"case": c, "meas": {}, "bad": [], "warn": [], "vec": {}, "why": {}, "log": []}
        part, pos = res[pos:pos + len(plan[i])], pos + len(plan[i])
        for a, x in zip(plan[i], part):
            kind = a[1]
            if x is None:
                r["bad"].append(f".{kind}: {note or 'нет ответа от ngspice'}")
                continue
            x["log"] = [deck.alias.show(t) for t in x["log"]]
            r["log"] += x["log"]
            bad, warn = complaints(x["log"])
            r["bad"] += [f".{kind}: {s}" for s in bad]
            r["warn"] += [f".{kind}: {s}" for s in warn]
            if not x["points"]:
                r["bad"].append(f".{kind}: анализ не дал ни одной точки")
            if x["silent"]:
                r["bad"].append(".ac: все напряжения равны нулю — нет источника с «AC 1»")
            # Температура: .temp в подключённом файле сильнее нашей опции, и подпись T= врала бы
            if c.get("temp") is not None:
                for s in x["log"]:
                    m = re.match(r"Doing analysis at TEMP = ([-\d.]+)", s)
                    if m and abs(float(m.group(1)) - c["temp"]) > 0.01:
                        r["bad"].append(f".{kind}: посчитано при {m.group(1)} °C вместо {c['temp']:g}: мешает .temp в модели")
            stop = None
            if kind == "tran":
                stop = tran_stop(a[2]) if tran_stop(a[2]) is not None else x["meas"].get("zz_stop")
            if kind == "dc" and x["axis"]:
                w = a[2].split()
                if len(w) > 4 and all(NUM.match(v) for v in w[2:5]):
                    end, step = num(w[3]), abs(num(w[4]))
                    if min(abs(end - x["axis"][0]), abs(end - x["axis"][1])) > 0.01 * step:
                        r["warn"].append(f".dc: шаг {w[4]} не попадает в конец {w[3]}, край не посчитан")
            if stop is not None and x["points"] and (x["axis"] is None or x["axis"][2] < stop * (1 - 1e-5)):
                r["bad"].append(f".tran: расчёт дошёл только до {fmt(x['axis'] and x['axis'][2])}с из {fmt(stop)}с")
            want = {m[2]: m[3] for m in deck.meas + deck.lets if m[1] == kind}
            for n, s in want.items():
                v = x["meas"].get(n)
                trouble, note2 = check_window(n, s, x["meas"], x["axis"], x["inside"]) if s.lower().startswith(".meas") else ("", "")
                if note2:
                    r["warn"].append(note2)
                if v is None or trouble:
                    r["why"][n] = trouble or why_missing(x["log"], n)
                    continue
                r["meas"][n] = v
                if v < 0 and re.search(r"\btrig\b", s, re.I):
                    r["warn"].append(f"{n}: время TRIG→TARG отрицательное — событие TARG случилось раньше, проверьте смысл")
            if x["vec"]:
                r["vec"][kind] = {deck.alias.show(k2): v2 for k2, v2 in x["vec"].items()}
        out.append(r)
    return out


def judge(deck, name, value):
    """PASS / FAIL / НЕ ПРОВЕРЕНО для одного числа; без check — «измерено»."""
    if value is None or not math.isfinite(value):
        return NOT
    if name not in deck.checks:
        return "измерено"
    lo, hi, _ = deck.checks[name]
    return "PASS" if (lo is None or value >= lo) and (hi is None or value <= hi) else "FAIL"


def label(c):
    s = [f"{k}={fmt(v)}" for k, v in (c.get("override") or {}).items()]
    if c.get("temp") is not None:
        s.append(f"T={c['temp']:g}°C")
    return ", ".join(s) or "номинал"


def build_cases(deck, corners, mc, seed):
    """Список прогонов: номинал первым, затем углы (или по одному параметру к краям) и случайные наборы — на всех
    температурах. Одиночные сдвиги нужны и для --mc: по ним видно, действует ли параметр вообще."""
    sets, names = [None], list(deck.vars)
    lim = {n: deck.limits(n) for n in names}
    if any(v[0] == "sweep" for v in deck.vars.values()) and not corners:
        raise DeckError("«*! sweep» работает с --corners")
    if corners and len(names) <= FULL:
        sets += [dict(zip(names, c)) for c in itertools.product(*[deck.points(n) for n in names])]
        if len(sets) > 20000:
            raise DeckError(f"{len(sets)} прогонов — слишком много: уменьшите число точек sweep или число параметров")
    elif corners and any(v[0] == "sweep" for v in deck.vars.values()):
        raise DeckError(f"sweep вместе с разбросом — не больше {FULL} параметров: уберите несущественные")
    elif corners or mc:
        sets += [{n: lim[n][k]} for n in names for k in (0, 1)]
    rnd = random.Random(seed)
    cases = [{"override": s, "temp": t} for s in sets for t in (deck.temps or [None])]
    return cases + [{"override": {n: rnd.uniform(*lim[n]) for n in names}, "temp": t, "mc": True}
                    for _ in range(mc) for t in (deck.temps or [None])]


def idle(deck, res):
    """Параметры, которые не изменили ни одного измерения: их переопределение, скорее всего, не подействовало."""
    at = {}
    for r in res:
        o = r["case"]["override"] or {}
        at[(frozenset(o.items()), r["case"]["temp"])] = r["meas"]
    out = []
    for n in deck.vars:
        first, *rest = deck.points(n)
        moved = known = False
        for (key, t), m in at.items():
            o = dict(key)
            if o.get(n) != first:
                continue
            for x in rest:
                m2 = at.get((frozenset(dict(o, **{n: x}).items()), t))
                if m2 is not None and m and m2:
                    known = True
                    moved |= any(m.get(k) != m2.get(k) for k in set(m) | set(m2))
        if known and not moved:
            out.append(n)
    return out


def worst_sets(deck, res):
    """Много параметров: худшее сочетание для каждого check вверх и вниз, отдельно на каждой температуре.

    Знак влияния берётся из сдвигов по одному параметру. Если оба края сдвигают измерение в одну сторону, знака нет:
    такие параметры перебираются полностью. Возвращает (случаи, пояснение беды или '').
    """
    names, out, trouble = list(deck.vars), [], ""
    at = {(next(iter(o.items())), r["case"]["temp"]): r["meas"] for r in res
          for o in [r["case"]["override"]] if o and len(o) == 1}
    for t in deck.temps or [None]:
        base = next(r["meas"] for r in res if not r["case"]["override"] and r["case"]["temp"] == t)
        for m in deck.checks:
            d = {}
            for n in names:
                v = [at.get(((n, x), t), {}).get(m) for x in deck.limits(n)]
                d[n] = (0, 0) if None in v or base.get(m) is None else (v[0] - base[m], v[1] - base[m])
            span = sum(max(abs(a), abs(b)) for a, b in d.values())
            bent = [n for n in names if d[n][0] * d[n][1] > 0 and max(map(abs, d[n])) > 0.05 * span]
            if len(bent) > BENT:
                trouble = f"{m}: немонотонное влияние у {len(bent)} параметров ({', '.join(bent)}) — худший случай не найден"
                continue
            for up in (True, False):
                s = {n: deck.limits(n)[(d[n][1] >= d[n][0]) == up] for n in names}
                for c in itertools.product(*[deck.limits(n) for n in bent]):
                    x = {"override": dict(s, **dict(zip(bent, c))), "temp": t}
                    if x not in out:
                        out.append(x)
    return out, trouble


def climb(deck, dll, res, deadline, rounds=4):
    """Уточняет худший случай при многих параметрах: от найденного худшего переставляет по одному параметру на другой край,
    пока становится хуже. Нужен, когда знак влияния одного параметра зависит от другого. Возвращает новые прогоны."""
    seen = {(frozenset((r["case"]["override"] or {}).items()), r["case"]["temp"]) for r in res}
    out = []
    for _ in range(rounds):
        todo = []
        for t in deck.temps or [None]:
            for m in deck.checks:
                full = [r for r in res + out if r["case"]["temp"] == t and m in r["meas"]
                        and len(r["case"]["override"] or {}) == len(deck.vars)]
                for best in (max, min):
                    if not full:
                        continue
                    o = best(full, key=lambda r: r["meas"][m])["case"]["override"]
                    for n in deck.vars:
                        lo, hi = deck.limits(n)
                        x = dict(o, **{n: lo if o[n] == hi else hi})
                        k = (frozenset(x.items()), t)
                        if k not in seen:
                            seen.add(k)
                            todo.append({"override": x, "temp": t})
        if not todo:
            break
        out += simulate(deck, dll, todo, deadline)
    return out


# ------------------------------------------------------------------------------------------ графики

def write_csv(path, vec):
    """Векторы номинального прогона: <имя>.csv, при нескольких анализах — <имя>_<анализ>.csv. Возвращает пути."""
    base, ext = os.path.splitext(path)
    done = []
    for kind, v in vec.items():
        p = path if len(vec) == 1 else f"{base}_{kind}{ext}"
        keys = sorted(v, key=lambda n: (n not in ("time", "frequency"), n))
        n = max(len(v[k]) for k in keys)
        with open(p, "w", encoding="utf-8") as f:
            f.write(",".join(f'"{k}"' if "," in k else k for k in keys) + "\n")
            for i in range(n):
                f.write(",".join(repr(v[k][i]) if i < len(v[k]) else "" for k in keys) + "\n")
        done.append(p)
    return done


def ticks(lo, hi, n=5):
    """Круглые деления шкалы внутри [lo, hi]."""
    raw = (hi - lo) / n
    p = 10 ** math.floor(math.log10(raw))
    step = next(k * p for k in (1, 2, 5, 10) if k * p >= raw * 0.999)
    a = math.ceil(lo / step - 1e-9)
    return [(a + i) * step for i in range(int((hi / step - a) + 1e-9) + 1)]


def write_plot(path, vec, want, rng):
    """График SVG (полоса на вектор) и рядом PNG, если есть PySide6. В .ac — дБ. Возвращает (пути, пояснение)."""
    def key(n):
        m = re.match(r'^(?:v|vdb|vm)\("?(.+?)"?\)$', n.lower())
        if m:
            return m.group(1)
        m = re.match(r"^i\((.+)\)$", n.lower())
        return m.group(1) + "#branch" if m else n.lower()
    kind = next((k for k in ("tran", "ac", "dc") if k in vec), None)
    if not kind:
        raise DeckError("--plot: нужен анализ .tran, .ac или .dc")
    # имя, начинающееся с цифры, библиотека отдаёт как «v(3v3)», остальные — без скобок
    v = {re.sub(r"^v\((.+)\)$", r"\1", k.lower()): x for k, x in vec[kind].items()}
    xs_name = {"tran": "time", "ac": "frequency"}.get(kind) or next((k for k in v if k.endswith("-sweep")), None)
    if xs_name not in v:
        raise DeckError("--plot: не найдена ось X")
    log = kind == "ac"
    keep = [i for i, x in enumerate(v[xs_name]) if (not log or x > 0) and (not rng or rng[0] <= x <= rng[1])]
    if len(keep) < 2:
        raise DeckError("--plot: в выбранном промежутке меньше двух точек")
    xs = [math.log10(v[xs_name][i]) if log else v[xs_name][i] for i in keep]
    names = want or [n for n in v if n != xs_name and not re.search(r"[#.$]", n)][:6]
    for n in names:
        if n.lower().startswith("vp("):
            raise DeckError("--plot: фаза на графике не поддерживается, измеряйте её .meas ac … vp(..)")
        if key(n) not in v:
            have = ", ".join(sorted(x for x in v if not re.search(r"[#.$]", x)))
            raise DeckError(f"--plot: нет вектора {n}; узлы: {have}; токи — i(V1), i(L1)")
    w, h, ml, mr, gap = 1000, 190, 90, 20, 34
    full = (h + gap) * len(names) + 30
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{full}" font-family="Segoe UI, Arial" '
           f'font-size="13"><rect width="{w}" height="{full}" fill="white"/>']
    x0, x1 = min(xs), max(xs)
    span = (x1 - x0) or 1
    xt = [x for x in range(math.ceil(x0 - 1e-9), math.floor(x1 + 1e-9) + 1)] if log and span >= 2 else ticks(x0, x0 + span)
    for i, n in enumerate(names):
        ys = [v[key(n)][k] for k in keep]
        if log:
            ys = [20 * math.log10(max(y, 1e-15)) for y in ys]
        top = 24 + i * (h + gap)
        lo, hi = min(ys), max(ys)
        pad = (hi - lo) * 0.06 or abs(hi) * 0.1 or 1
        lo, hi = lo - pad, hi + pad
        # Вложенный .dc: ось X прыгает назад — каждая кривая рисуется отдельно
        forward = xs[1] >= xs[0]
        parts, cur = [], []
        for k, x in enumerate(xs):
            if k and x != xs[k - 1] and (x > xs[k - 1]) != forward:
                parts.append(cur)
                cur = []
            cur.append((x, ys[k]))
        parts.append(cur)
        lines = []
        for part in parts:
            # Прореживание: на каждый столбец пикселей — первая, наименьшая, наибольшая и последняя точка, чтобы выбросы
            # не пропали; кривую с небольшим числом точек рисуем целиком
            cols = {}
            for x, y in part:
                a = cols.setdefault(int((x - x0) / span * (w - ml - mr)), [y, y, y, y])
                a[1], a[2], a[3] = min(a[1], y), max(a[2], y), y
            lines.append(" ".join(f"{ml + c},{top + h - (y - lo) / (hi - lo) * h:.1f}"
                                  for c in cols for y in dict.fromkeys(cols[c])))
        for yv in ticks(lo, hi, 4):
            y = top + h - (yv - lo) / (hi - lo) * h
            svg.append(f'<path d="M{ml} {y:.1f}H{w - mr}" stroke="#ddd"/><text x="{ml - 6}" y="{y + 4:.1f}" '
                       f'text-anchor="end">{fmt(yv)}</text>')
        for xv in xt:
            x = ml + (w - ml - mr) * (xv - x0) / span
            svg.append(f'<path d="M{x:.1f} {top}V{top + h}" stroke="#eee"/><text x="{x:.1f}" y="{top + h + 15}" '
                       f'text-anchor="middle">{fmt(10.0 ** xv if log else xv)}</text>')
        name = n.replace("&", "&amp;").replace("<", "&lt;") + (", дБ" if log else "")
        svg.append(f'<rect x="{ml}" y="{top}" width="{w - ml - mr}" height="{h}" fill="none" stroke="#999"/>'
                   f'<text x="{ml}" y="{top - 6}" font-weight="bold">{name}</text>'
                   + "".join(f'<polyline points="{p}" fill="none" stroke="#0a58ca" stroke-width="1.5"/>' for p in lines))
    axis = {"tran": "время, с", "ac": "частота, Гц"}.get(kind, xs_name)
    svg.append(f'<text x="{w - mr}" y="{full - 8}" text-anchor="end">{axis}</text></svg>')
    with open(path, "w", encoding="utf-8") as f:
        f.write("".join(svg))
    try:
        from PySide6.QtCore import QByteArray
        from PySide6.QtGui import QGuiApplication, QImage, QPainter
        from PySide6.QtSvg import QSvgRenderer
    except ImportError:
        return [path], "PNG не сделан: в этом Python нет PySide6, запустите тем, где он есть"
    app = QGuiApplication.instance() or QGuiApplication([])
    r = QSvgRenderer(QByteArray("".join(svg).encode("utf-8")))
    img = QImage(r.defaultSize(), QImage.Format.Format_RGB32)
    p = QPainter(img)
    r.render(p)
    p.end()
    png = os.path.splitext(path)[0] + ".png"
    ok = img.save(png)
    del app
    return [path] + [png] * ok, "" if ok else f"PNG не записан: {png}"


# ------------------------------------------------------------------------------------------ запуск

def write_json(path, data):
    if path:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)


def report(deck, args):
    """Все прогоны и печать. Возвращает вердикт."""
    dll = find_dll()
    if not dll:
        raise DeckError("не найдена ngspice.dll: установите KiCad или задайте NGSPICE_DLL")
    if (args.corners or args.mc) and not deck.vars:
        raise DeckError("--corners и --mc: нечего менять, в файле нет «*! tol» и «*! range»")
    if args.plot_range and args.plot is None:
        raise DeckError("--plot-range без --plot")
    deadline = time.monotonic() + args.timeout
    cases = build_cases(deck, args.corners, args.mc, args.seed)
    print(f"{deck.title.lstrip('* ')}\nngspice: {dll}   прогонов: {len(cases)}"
          + (f"   совместимость: {deck.compat}" if deck.compat else "")
          + (f"   номинал при {deck.temps[0]:g} °C" if deck.temps else ""))
    res = simulate(deck, dll, cases, deadline, bool(args.csv or args.plot is not None))
    nom, doubt = res[0], []
    if args.corners and len(deck.vars) > FULL:
        more, trouble = worst_sets(deck, res)
        print(f"параметров {len(deck.vars)} > {FULL}: худшее сочетание — по знаку влияния каждого, ещё {len(more)} прогонов")
        res += simulate(deck, dll, more, deadline)
        res += climb(deck, dll, res, deadline)
        deck.warn.append(f"параметров больше {FULL}: худший случай найден поиском и может быть не самым плохим")
        if trouble:
            doubt.append(trouble)
    if args.corners or args.mc:
        for n in idle(deck, res):
            doubt.append(f"разброс {n} не изменил ни одного измерения: его перекрывает другое определение (в модели, "
                         ".include, .if, вызове подсхемы), или он здесь не участвует — тогда уберите его tol/range")

    # Худшее нашёл случайный набор — значит, оно внутри диапазона, и настоящее худшее ещё дальше
    for m in deck.checks:
        v = [(r["meas"][m], bool(r["case"].get("mc"))) for r in res if m in r["meas"]]
        if args.mc and v and (max(v)[1] and deck.checks[m][1] is not None or min(v)[1] and deck.checks[m][0] is not None):
            deck.warn.append(f"{m}: крайнее значение дал случайный набор, настоящее худшее может быть хуже. Параметр, у которого "
                             "оно внутри диапазона, задайте «*! sweep» и запустите --corners")
    warn = list(dict.fromkeys(deck.warn + [s for r in res for s in r["warn"]]))
    for w in warn[:20]:
        print(f"  ВНИМАНИЕ {w}")
    if len(warn) > 20:
        print(f"  … и ещё {len(warn) - 20} предупреждений")
    names = [m[2] for m in deck.meas] + [x[2] for x in deck.lets]
    rows, worst = [], "PASS"
    rank = {"измерено": 0, "PASS": 0, "FAIL": 1, NOT: 2}
    for n in names:
        vals = [(r["meas"].get(n), r["case"]) for r in res]
        ver = max((judge(deck, n, v) for v, _ in vals), key=rank.get)
        good = [(v, c) for v, c in vals if v is not None and math.isfinite(v)]
        lo, hi, why = deck.checks.get(n, (None, None, ""))
        rows.append({"name": n, "nominal": nom["meas"].get(n), "min": min(good, key=lambda x: x[0]) if good else None,
                     "max": max(good, key=lambda x: x[0]) if good else None, "lo": lo, "hi": hi, "why": why,
                     "verdict": ver, "missing": len(vals) - len(good)})
        if rank[ver] > rank[worst]:
            worst = ver
    wn = max([len(r["name"]) for r in rows] + [9])
    print(f"\n{'измерение':{wn}}  {'номинал':>9}  {'мин':>9}  {'макс':>9}  {'предел':>19}  итог")
    for r in rows:
        lim = "" if r["lo"] is None and r["hi"] is None else f"{fmt(r['lo'])} … {fmt(r['hi'])}"
        extra = f"  ({r['why']})" if r["why"] else ""
        if r["missing"]:
            extra += f"  — нет числа в {r['missing']} из {len(res)} прогонов"
        print(f"{r['name']:{wn}}  {fmt(r['nominal']):>9}  {fmt(r['min'] and r['min'][0]):>9}  "
              f"{fmt(r['max'] and r['max'][0]):>9}  {lim:>19}  {r['verdict']}{extra}")
        why = next((x["why"][r["name"]] for x in res if x["why"].get(r["name"])), "")
        if why:
            print(f"{'':{wn}}  {why}")
        if len(res) > 1 and r["min"] and r["verdict"] != "измерено":
            print(f"{'':{wn}}  мин при: {label(r['min'][1])};  макс при: {label(r['max'][1])}")
    if not deck.checks:
        doubt.append("в файле нет ни одного «*! check»: числа получены, но ничего не проверено")

    bad = {}
    for r in res:
        for s in r["bad"]:
            bad.setdefault(s, []).append(label(r["case"]))
    if bad:
        worst = NOT
        print("\nngspice жалуется — результату верить нельзя, пока причина не устранена:")
        for s, where in list(bad.items())[:15]:
            print(f"  {s}" + (f"   [{len(where)} из {len(res)} прогонов, первый: {where[0]}]" if len(res) > 1 else ""))
        text = " ".join(bad).lower()
        sub_ok = any(name in text for kind, name in deck.defs if kind == "subckt") and "unknown subckt" in text
        lib = any(re.match(r"^\.lib\s+(\"[^\"]+\"|\S+)\s*$", s, re.I) for _, s in deck.body) and "find model" in text
        if not deck.compat and "pperror" not in text and "rhs" not in text and (sub_ok or lib or re.search(
                r"yyparse|no such function '?(if|limit|table|stp|pwr)|syntax error|undefined parameter", text)):
            print("  Если модель от PSpice или LTspice: добавьте в файл «*! compat psa» или «*! compat ltpsa»")
        for x in dict.fromkeys(re.findall(r"undefined parameter \[([^\]]+)\]", text)):
            for where, s in deck.body + [(f"строка {n}", s) for n, _, _, s in deck.meas]:
                if re.search(rf"(?<![\w.]){re.escape(x)}(?![\w.])", s.lower()):
                    print(f"  {x} — {where}: {s}")
            if any(m[2] == x for m in deck.meas):
                print(f"  {x} — результат .meas: его можно подставить только в PARAM='..', но не в VAL или AT")
        if re.search(r"\bline\b", text):
            print("  Номера строк в сообщениях ngspice внутренние, с вашим файлом не совпадают.")
        if len(bad) > 15:
            print(f"  … и ещё {len(bad) - 15}")

    if args.refine and nom["bad"]:
        print("\nСходимость не проверялась: номинал посчитан с ошибками.")
    elif args.refine:
        # Пик или порог в .ac и .dc попадает между точками в каждом углу по-своему, поэтому их проверяем на всех прогонах.
        # .tran мельче считать долго: номинал и прогоны, давшие крайние значения проверяемых измерений
        kinds = {m[2]: m[1] for m in deck.meas + deck.lets}
        have = {k for _, k, _ in deck.analyses}
        grid, slow = have & {"ac", "dc"}, have - {"ac", "dc"}
        pick = [0]
        for m in deck.checks:
            v = [(x["meas"][m], i) for i, x in enumerate(res) if m in x["meas"]]
            if v and kinds[m] in slow:
                pick += [max(v)[1], min(v)[1]]
        pick = list(dict.fromkeys(pick))
        todo = [(i, grid) for i in range(len(res)) if grid] + [(i, slow) for i in pick if slow]
        fine = simulate(deck, dll, [{"override": res[i]["case"]["override"], "temp": res[i]["case"]["temp"],
                                     "refine": True, "only": only} for i, only in todo], deadline)
        how = {"tran": "наибольший шаг .tran вчетверо мельче", "ac": "точек .ac в 16 раз больше", "dc": "шаг .dc вчетверо мельче"}
        print(f"\nСходимость ({', '.join([how[k] for k in how if k in have] + [f'reltol {deck.reltol():g}'])}):")
        if len(res) > 1:
            print("  проверено прогонов: " + ", ".join([f".{k} — все {len(res)}" for k in sorted(grid)]
                                                       + [f".{k} — {len(pick)} (номинал и крайние)" for k in sorted(slow)]))
        for n in names:
            worst_d, fails, seen = None, [], 0
            for (i, only), x in zip(todo, fine):
                if kinds[n] not in only:
                    continue
                a, b = res[i]["meas"].get(n), x["meas"].get(n)
                if a is None or b is None:
                    fails.append((i, a, b))
                    continue
                seen += 1
                d = abs(a - b) / max(abs(a), abs(b), 1e-30) * 100
                # Для величины около нуля доля от неё самой ничего не значит: сравниваем с расстоянием до предела
                far = [abs(p - q) for p in (a, b) for q in deck.checks.get(n, (None, None))[:2] if q is not None]
                if not ((d <= args.refine_limit or max(abs(a), abs(b)) < 1e-12 or (far and abs(a - b) <= 0.05 * min(far)))
                        and judge(deck, n, a) == judge(deck, n, b)):
                    fails.append((i, a, b))
                if worst_d is None or d > worst_d[0]:
                    worst_d = (d, i, a, b)
            if worst_d:
                d, i, a, b = worst_d
                print(f"  {n}: {fmt(a)} -> {fmt(b)}, разница {d:.2g} %" + (f"   [{label(res[i]['case'])}]" if seen > 1 else ""))
            if fails:
                worst = NOT
                i, a, b = fails[0]
                print(f"  {n}: НЕ СОШЛОСЬ в {len(fails)} прогонах, первый [{label(res[i]['case'])}]: {fmt(a)} -> {fmt(b)}; "
                      f"мельче шаг .{kinds[n]} в самом файле")
        for t in dict.fromkeys(t for x in fine for t in x["bad"]):
            worst = NOT
            print(f"  {t}")

    if doubt:
        worst = NOT
        print()
        for s in doubt:
            print(f"{NOT}: {s}")
    if args.csv or args.plot is not None:
        if not nom["vec"]:
            worst = NOT
            print("\nГрафики не записаны: векторов нет.")
        else:
            files, note = write_csv(args.csv, nom["vec"]) if args.csv else [], ""
            if args.plot is not None:
                f, note = write_plot(args.plot[0], nom["vec"], args.plot[1:], args.plot_range)
                files += f
            print("\nзаписано: " + ", ".join(files) + (f"\n{note}" if note else ""))
    if args.verbose:
        print("\nвывод ngspice (номинал):")
        for s in nom["log"]:
            print("  | " + s)
    print(f"\nИТОГ: {worst}")
    write_json(args.json, {"verdict": worst, "rows": rows, "complaints": bad, "doubts": doubt, "warnings": warn,
                           "runs": len(res)})
    return worst


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        worker(sys.argv[2])
    sys.stdout.reconfigure(encoding="utf-8")

    def count(x):
        if int(x) < 1:
            raise argparse.ArgumentTypeError("нужно целое больше нуля")
        return int(x)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("deck", help="файл схемы .cir")
    ap.add_argument("--corners", action="store_true", help="все сочетания крайних значений tol/range")
    ap.add_argument("--mc", type=count, default=0, metavar="N", help="N случайных наборов (равномерно в пределах tol/range)")
    ap.add_argument("--seed", type=int, default=1, help="начальное число для --mc")
    ap.add_argument("--refine", action="store_true", help="повторить номинал на мелкой сетке и сравнить")
    ap.add_argument("--refine-limit", type=float, default=1.0, metavar="%", help="допустимая разница, %% (1)")
    ap.add_argument("--csv", help="записать векторы номинального прогона (.ac — модуль)")
    ap.add_argument("--plot", nargs="+", metavar="ФАЙЛ.svg", help="график: файл и, если нужно, v(out) i(V1); .ac рисуется в дБ")
    ap.add_argument("--plot-range", nargs=2, type=num, metavar=("ОТ", "ДО"), help="участок оси X графика (например 4.9m 5.1m)")
    ap.add_argument("--json", help="итог в JSON")
    ap.add_argument("--timeout", type=float, default=300, help="предел времени на все прогоны вместе, с")
    ap.add_argument("-v", "--verbose", action="store_true", help="показать вывод ngspice для номинала")
    args = ap.parse_args()
    # Сначала «не проверено»: если скрипт прервут, в файле не останется зелёный итог прошлого запуска
    write_json(args.json, {"verdict": NOT, "error": "расчёт не закончен"})
    try:
        return {"PASS": 0, "FAIL": 1}.get(report(Deck(args.deck), args), 2)
    except (DeckError, OSError) as e:
        text = str(e)
    except Exception as e:        # ошибка самого скрипта не должна выйти с кодом 1, он занят под FAIL
        text = f"сбой скрипта, {type(e).__name__}: {e}"
    write_json(args.json, {"verdict": NOT, "error": text})
    print(f"ОШИБКА: {text}\n\nИТОГ: {NOT}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
