#!/usr/bin/env python3
"""Расчёт схемы в ngspice с вердиктом: PASS / FAIL / НЕ ПРОВЕРЕНО.

Зачем: ngspice возвращает «успех» и тогда, когда схема не разобрана, измерение .meas не удалось или
анализ прерван. Скрипт считает успехом только число, которое получено и попало в заданные пределы.

Движок — ngspice.dll из KiCad (ctypes, установка и пакеты Python не нужны). Другая копия — переменная NGSPICE_DLL.

Запуск:   python -X utf8 spice_run.py схема.cir [--corners] [--mc N] [--refine] [--csv ФАЙЛ] [--plot ФАЙЛ.svg ...]
Коды выхода: 0 — все проверки PASS; 1 — есть FAIL; 2 — НЕ ПРОВЕРЕНО (ошибка схемы, анализа, измерения или самого файла).

Директивы в файле схемы (для ngspice это комментарии):
  *! check ИМЯ МИН МАКС [пояснение]     предел для измерения; «-» — граница не задана
  *! let АНАЛИЗ ИМЯ ВЫРАЖЕНИЕ           ИМЯ = последняя точка выражения после анализа (op, dc, tran, ac)
  *! tol ЧТО ПРОЦЕНТ                    разброс ±%: параметр из .param или элемент R, L, C, V, I (для --corners и --mc)
  *! range ЧТО МИН МАКС                 то же пределами (питание, нагрузка)
  *! netlist ФАЙЛ                       взять схему из файла (экспорт KiCad); его анализы и .meas отбрасываются
  *! temp T1 [T2 ...]                   температуры, °C: расчёт повторяется на каждой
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

# Множители SPICE. M и m — милли; мега — MEG. Буквы после множителя (10uF, 5kOhm) ngspice не читает.
SUFFIX = {"t": 1e12, "g": 1e9, "meg": 1e6, "k": 1e3, "mil": 25.4e-6, "m": 1e-3, "u": 1e-6, "n": 1e-9,
          "p": 1e-12, "f": 1e-15, "a": 1e-18}
NUM = re.compile(r"^([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)(meg|mil|[tgkmunpfa])?[a-zµω°%]*$", re.I)
ANALYSES = ("op", "dc", "ac", "tran", "noise", "tf", "sens", "pz", "disto", "sp")
# Строки движка, после которых результату нельзя верить, даже если числа напечатаны.
FATAL = re.compile(r"yyparse|syntax error|not parsed|aborted|timestep too small|no such vector|can't find|could not find|unknown (model|parameter|"
                   r"subckt|device)|fatal|undefined|cannot (open|find|parse|compute)|no simulations run|iteration limit|"
                   r"doanalyses|^\s*error|singular matrix|no dc path|unrecogni[sz]ed|too few|too many|incomplete|"
                   r"formula\(\) error|not enough|has no value|expression err", re.I)
# Из них безобидны сами по себе: неудача одного измерения показывается у самого измерения.
MEAS_FAIL = re.compile(r"\.?meas\S*\s+\S+\s+(\S+)\b.*fail", re.I)


class DeckError(Exception):
    """Ошибка в файле схемы или в директивах: расчёт не имеет смысла (код выхода 2)."""


def num(text):
    """Число SPICE («4.7k», «10uF», «1MEG») -> float. ValueError, если это не число."""
    m = NUM.match(text.strip())
    if not m:
        raise ValueError(text)
    return float(m.group(1)) * SUFFIX.get((m.group(2) or "").lower(), 1.0)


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


# ------------------------------------------------------------------------------------------ разбор файла схемы

class Deck:
    """Файл схемы: строки без анализов и измерений, отдельно — анализы, измерения и директивы «*!»."""

    def __init__(self, path):
        self.path = os.path.abspath(path)
        with open(self.path, "rb") as f:
            raw = f.read()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1251")
        self.checks, self.lets, self.vars, self.temps, self.compat = {}, [], {}, [], None
        self.analyses, self.meas, self.body, self.warn = [], [], [], []
        lines = text.splitlines()
        if not lines:
            raise DeckError("файл пуст")
        self.title = lines[0].strip()
        self._check_title()
        self._split(self._join(lines[1:]))
        self._validate()

    def _check_title(self):
        """Первая строка SPICE — всегда заголовок. Элемент или директива там пропали бы без сообщения."""
        t = self.title
        if t.startswith("*!"):
            raise DeckError("первая строка файла — заголовок, директива «*!» в ней не читается: вставьте строку названия")
        if t.startswith("*") or t.lower().startswith(".title"):
            return
        w = t.split()
        if t.startswith(".") or (len(w) >= 4 and re.match(r"^[RCLVIDQMJXEFGHBKSWTAZ]\w*$", w[0], re.I)
                                 and any(NUM.match(x) for x in w[3:])):
            raise DeckError(f"первая строка «{t}» похожа на элемент схемы, а SPICE считает её заголовком и "
                            "выбрасывает: вставьте первой строкой название")

    def _join(self, lines):
        """Склеивает строки продолжения «+» и снимает комментарии в конце строки. Отдаёт (номер, строка)."""
        out = []
        for n, s in enumerate(lines, 2):
            s = s.rstrip()
            if s.lstrip().startswith("+") and out:
                # комментарии между строкой и её продолжением SPICE допускает — ищем последнюю не-комментарий
                k = next((i for i in range(len(out) - 1, -1, -1) if not out[i][1].startswith("*")), None)
                if k is not None:
                    out[k] = (out[k][0], out[k][1] + " " + s.lstrip()[1:].split(";")[0].strip())
                    continue
            s = s.strip()
            if not s.startswith("*"):
                s = re.split(r";|\s\$\s", s)[0].rstrip()
            if s:
                out.append((n, s))
        return out

    def _split(self, lines):
        depth = 0
        for n, s in lines:
            low = s.lower()
            if s.startswith("*!"):
                w = s[2:].split()
                if w and w[0].lower() == "netlist":
                    self._netlist(n, s.split(None, 2)[2] if len(w) > 1 else "")
                else:
                    self._directive(n, w)
                continue
            if s.startswith("*"):
                continue
            if low.startswith(".control"):
                raise DeckError(f"строка {n}: блок .control не поддерживается — его итог нельзя проверить. "
                                "Анализ — карточкой (.tran, .ac, .dc, .op), измерения — .meas и «*! let»")
            if low == ".end":
                break
            if not s.isascii():
                raise DeckError(f"строка {n}: не-латинские символы вне комментария (кириллическая С, К, µ?): {s}")
            if low.startswith(".subckt"):
                depth += 1
            word = low.split()[0]
            if depth == 0 and word[1:] in ANALYSES and word[0] == ".":
                self.analyses.append((n, word[1:], s))
            elif depth == 0 and word in (".meas", ".measure"):
                p = s.split()
                if len(p) < 4:
                    raise DeckError(f"строка {n}: неполное измерение: {s}")
                # .meas не понимает кавычек в v("/net"), а выражение par(...) — наоборот, без них не разберётся
                if "par(" not in low:
                    s = re.sub(r'\b(v[a-z]*)\(\s*"([^"]+)"\s*\)', r"\1(\2)", s, flags=re.I)
                self.meas.append((n, p[1].lower(), p[2].lower(), s))
            else:
                if word == ".step":
                    raise DeckError(f"строка {n}: .step — команда LTspice, ngspice её не выполняет: "
                                    "используйте «*! range» / «*! tol» с --corners")
                self.body.append((n, s))
            if low.startswith(".ends"):
                depth -= 1
            self._lint(n, s)

    def _netlist(self, n, name):
        """Вставляет чужую схему без заголовка, анализов, измерений и .end: они задаются в этом файле."""
        p = os.path.join(os.path.dirname(self.path), name.strip().strip('"'))
        try:
            with open(p, encoding="utf-8-sig") as f:
                lines = f.read().splitlines()
        except (OSError, UnicodeDecodeError) as e:
            raise DeckError(f"строка {n}: не читается схема {p}: {e}") from None
        depth, skip = 0, []
        for k, s in self._join(lines[1:]):
            low = s.lower()
            if low == ".end":
                break
            if s.startswith("*"):
                continue
            word = low.split()[0]
            if low.startswith(".control"):
                raise DeckError(f"{os.path.basename(p)}, строка {k}: блок .control не поддерживается")
            depth += low.startswith(".subckt")
            if depth == 0 and word[0] == "." and (word[1:] in ANALYSES or word in
                                                  (".meas", ".measure", ".probe", ".save", ".print", ".plot", ".step")):
                skip.append(s)
            else:
                self.body.append((k, s))
                self._lint(k, s)
            depth -= low.startswith(".ends")
        if skip:
            self.warn.append(f"из {os.path.basename(p)} не взято: " + "; ".join(skip))

    def _lint(self, n, s):
        """Числа, которые SPICE читает не так, как инженер: 1M — милли, 1F — фемто, 4k7 — не 4,7k."""
        w = s.split()
        if w[0][0].upper() not in "RCL" or len(w) < 4:
            return
        v, k = w[3], w[0][0].upper()
        if k in "RL" and re.match(r"^[\d.]+M(ohm)?$", v):
            self.warn.append(f"строка {n}: «{v}» — это МИЛЛИ, а не мега (мега — MEG): {s}")
        if k == "C" and re.match(r"^[\d.]+F$", v, re.I):
            self.warn.append(f"строка {n}: «{v}» — это ФЕМТОфарады, а не фарады: {s}")
        if re.match(r"^\d+[RKMUNP]\d+$", v, re.I):
            raise DeckError(f"строка {n}: запись «{v}» неоднозначна для SPICE, напишите через точку (4.7k): {s}")

    def _directive(self, n, w):
        try:
            k, a = w[0].lower(), w[1:]
            if k == "check":
                lo, hi = (None if x == "-" else num(x) for x in a[1:3])
                if lo is None and hi is None or (lo is not None and hi is not None and lo > hi):
                    raise ValueError("пределы")
                if a[0].lower() in self.checks:
                    raise DeckError(f"строка {n}: второй check для {a[0]}")
                self.checks[a[0].lower()] = (lo, hi, " ".join(a[3:]))
            elif k == "let":
                if a[0].lower() not in ANALYSES or len(a) < 3:
                    raise ValueError("анализ")
                # а в let имя цепи с «/», «-», «+» без кавычек читается как арифметика
                expr = re.sub(r'\b(v[a-z]*)\(\s*([^\s"(),]*[^\w\s"(),.#][^\s"(),]*)\s*\)', r'\1("\2")',
                              " ".join(a[2:]), flags=re.I)
                self.lets.append((n, a[0].lower(), a[1].lower(), expr))
            elif k == "tol":
                p = float(a[1].rstrip("%"))
                if not 0 < p < 100:
                    raise ValueError("процент")
                self.vars[a[0].lower()] = ("tol", p)
            elif k == "range":
                lo, hi = num(a[1]), num(a[2])
                if lo > hi:
                    raise ValueError("мин > макс")
                self.vars[a[0].lower()] = ("range", lo, hi)
            elif k == "temp":
                self.temps = [float(x) for x in a]
                if not self.temps:
                    raise ValueError("нет температур")
            elif k == "compat":
                self.compat = a[0].lower()
            else:
                raise ValueError("неизвестная директива")
        except (IndexError, ValueError) as e:
            raise DeckError(f"строка {n}: не понята директива «*! {' '.join(w)}» ({e})") from None

    def _validate(self):
        if not self.analyses:
            raise DeckError("нет ни одного анализа (.op, .dc, .ac, .tran)")
        kinds = [k for _, k, _ in self.analyses]
        names = [m[2] for m in self.meas] + [x[2] for x in self.lets]
        for x in names:
            if names.count(x) > 1:
                raise DeckError(f"имя измерения «{x}» использовано дважды")
        for n, kind, name, _ in self.meas:
            if kinds.count(kind) != 1:
                raise DeckError(f"строка {n}: измерение {name} относится к анализу .{kind}, а их в файле {kinds.count(kind)}: "
                                "нужен ровно один (второй такой же анализ — в отдельном файле)")
        for n, kind, name, _ in self.lets:
            if kinds.count(kind) != 1:
                raise DeckError(f"строка {n}: «let {name}» относится к анализу .{kind}, а их в файле {kinds.count(kind)}")
        for c in self.checks:
            if c not in names:
                raise DeckError(f"check {c}: нет измерения с таким именем (.meas или «*! let»)")
        # Номиналы изменяемых параметров: берутся из .param верхнего уровня
        self.nominal = {}
        for p in self.vars:
            v = self._param(p)
            if v is None:
                raise DeckError(f"{p} из tol/range: нет такого числа ни в .param, ни у элемента R/L/C/V/I верхнего уровня "
                                "(формула не годится: вынесите число в .param)")
            self.nominal[p] = v
            r = self.vars[p]
            if r[0] == "range" and not r[1] <= v <= r[2]:
                raise DeckError(f"номинал {p}={v:g} вне своего range {r[1]:g}…{r[2]:g}")

    def _param_lines(self):
        """Индексы строк .param вне подсхем."""
        depth = 0
        for i, (_, s) in enumerate(self.body):
            low = s.lower()
            depth += low.startswith(".subckt")
            if depth == 0 and low.startswith(".param"):
                yield i
            depth -= low.startswith(".ends")

    @staticmethod
    def _param_re(name):
        return re.compile(rf"(?<![\w.])({re.escape(name)}\s*=\s*)([^\s{{}}='\"]+)(?=\s|$)", re.I)

    def _element(self, name):
        """(строка, начало, конец) числа-номинала элемента R/L/C/V/I верхнего уровня; None, если его нет."""
        depth = 0
        for i, (_, s) in enumerate(self.body):
            low = s.lower()
            depth += low.startswith(".subckt")
            if depth == 0 and name[0] in "rlcvi" and low.split()[0] == name:
                m = re.match(r"^\S+\s+\S+\s+\S+\s+(?:dc\s+)?(\S+)", s, re.I)
                if m and NUM.match(m.group(1)):
                    return i, m.start(1), m.end(1)
                return None
            depth -= low.startswith(".ends")
        return None

    def _param(self, name):
        for i in self._param_lines():
            m = self._param_re(name).search(self.body[i][1])
            if m:
                try:
                    return num(m.group(2))
                except ValueError:
                    return None
        e = self._element(name)
        return num(self.body[e[0]][1][e[1]:e[2]]) if e else None

    def limits(self, name):
        """Нижняя и верхняя граница изменяемого параметра."""
        v, r = self.nominal[name], self.vars[name]
        if r[0] == "range":
            return r[1], r[2]
        d = abs(v) * r[1] / 100
        return v - d, v + d

    def render(self, analysis, override=None, temp=None, refine=False):
        """Текст схемы с ОДНИМ анализом и его измерениями: при нескольких анализах сразу ngspice молча теряет .meas."""
        body = [s for _, s in self.body]
        for name, val in (override or {}).items():
            for i in self._param_lines():
                body[i], k = self._param_re(name).subn(lambda m: f"{m.group(1)}{val:.12g}", body[i])
                if k:
                    break
            else:
                i, a, b = self._element(name)
                body[i] = f"{body[i][:a]}{val:.12g}{body[i][b:]}"
        _, kind, card = analysis
        out = [self.title or "circuit"] + body
        if temp is not None:
            out.append(f".options temp={temp:g}")
        if refine:
            out.append(".options reltol=1e-4")
            if kind == "tran":
                card = self._finer(card)
        out.append(card)
        out += [s for _, k, _, s in self.meas if k == kind]
        return out + [".end"]

    @staticmethod
    def tran_stop(card):
        """Конечное время .tran числом; None, если задано формулой."""
        w = re.findall(r"\{[^}]*\}|'[^']*'|\S+", card)
        try:
            return num(w[2])
        except (IndexError, ValueError):
            return None

    @staticmethod
    def _finer(card):
        """.tran с наибольшим шагом вчетверо меньше исходного."""
        w = re.findall(r"\{[^}]*\}|'[^']*'|\S+", card)
        uic = [x for x in w[1:] if x.lower() == "uic"]
        a = [x for x in w[1:] if x.lower() != "uic"]

        def val(x):
            return x.strip("{}'") if x[0] in "{'" else repr(num(x))
        step, stop = val(a[0]), val(a[1])
        start = val(a[2]) if len(a) > 2 else "0"
        tmax = val(a[3]) if len(a) > 3 else f"min({step},(({stop})-({start}))/50)"
        return " ".join([w[0], "{" + step + "}", "{" + stop + "}", "{" + start + "}", "{(" + tmax + ")/4}"] + uic)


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
        self.startup = self.take()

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

    def vectors(self, names=None):
        """Все (или названные) векторы текущего графика: имя -> список; комплексные — модуль."""
        plot = self.d.ngSpice_CurPlot()
        if plot == b"const":
            return {}
        res = {}
        if names is None:
            p, names, i = self.d.ngSpice_AllVecs(plot), [], 0
            while p and p[i]:
                names.append(p[i].decode("utf-8", "replace"))
                i += 1
        for n in names:
            v = self.d.ngGet_Vec_Info(plot + b"." + n.encode())
            if not v or v.contents.length <= 0:
                continue
            v = v.contents
            if v.real:
                res[n] = [v.real[k] for k in range(v.length)]
            elif v.comp:
                res[n] = [math.hypot(v.comp[2 * k], v.comp[2 * k + 1]) for k in range(v.length)]
        return res

    def run(self, lines, lets, want_vectors):
        """Один анализ. Возвращает измерения, жалобы движка и, если нужно, векторы."""
        arr = (C.c_char_p * (len(lines) + 1))(*[x.encode("utf-8") for x in lines], None)
        self.d.ngSpice_Circ(arr)
        log = self.take()
        if not self.dead:
            self.cmd("run")
            log += self.take()
        out = {"meas": {}, "log": log, "vec": {}, "points": 0, "last": None}
        for s in log:
            m = re.match(r"^\s*([A-Za-z_][\w.#]*)\s+=\s+([-+]?(?:\d[\d.]*(?:e[-+]?\d+)?|nan|inf\w*))", s, re.I)
            if m:
                out["meas"][m.group(1).lower()] = float(m.group(2).lower().replace("infinity", "inf"))
            m = re.match(r"No\. of Data Rows\s*:\s*(\d+)", s)
            if m:
                out["points"] = int(m.group(1))
        if not self.dead and self.d.ngSpice_CurPlot() != b"const":
            t = self.d.ngGet_Vec_Info(self.d.ngSpice_CurPlot() + b".time")
            if t and t.contents.length > 0 and t.contents.real:
                out["last"] = t.contents.real[t.contents.length - 1]
            if want_vectors:
                out["vec"] = self.vectors()
            for name, expr in lets:
                self.cmd(f"let zz_{name} = {expr}")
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
        f.write(json.dumps({"startup": eng.startup}) + "\n")
        for t in job["tasks"]:
            if eng.dead:
                break
            f.write(json.dumps(eng.run(t["lines"], t["lets"], t["vec"])) + "\n")
            f.flush()
    sys.stdout.flush()
    os._exit(0)                   # мимо выгрузки DLL: она после расчётов иногда роняет процесс


def execute(deck, dll, tasks, timeout):
    """Запускает дочерний процесс, собирает ответы. На задания без ответа — None."""
    fd, path = tempfile.mkstemp(suffix=".json", prefix="spice_")
    os.close(fd)
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"cwd": os.path.dirname(deck.path), "dll": dll, "compat": deck.compat, "tasks": tasks}, f)
        note = ""
        try:
            p = subprocess.run([sys.executable, "-X", "utf8", os.path.abspath(__file__), "--worker", path],
                               capture_output=True, timeout=timeout)
            if p.returncode:
                note = f"процесс ngspice упал, код {p.returncode}: {p.stderr.decode('utf-8', 'replace')[-400:]}"
        except subprocess.TimeoutExpired:
            note = f"расчёт не уложился в {timeout:g} с и остановлен"
        res = []
        if os.path.exists(path + ".out"):
            with open(path + ".out", encoding="utf-8") as f:
                for line in f:
                    try:
                        res.append(json.loads(line))
                    except ValueError:
                        break
        start = res.pop(0)["startup"] if res else []
        return start, res + [None] * (len(tasks) - len(res)), note
    finally:
        for x in (path, path + ".out"):
            if os.path.exists(x):
                os.remove(x)


# ------------------------------------------------------------------------------------------ прогоны и вердикт

def complaints(log):
    """Строки движка, после которых результат под вопросом."""
    out = []
    for i, s in enumerate(log):
        if MEAS_FAIL.search(s):
            continue
        if FATAL.search(s) and s.strip() not in out:
            out.append(s.strip())
            # Разбор выражения: какое именно место не понято, движок пишет следующей строкой
            if "yyparse" in s.lower() and i + 1 < len(log):
                out.append("    место: " + log[i + 1].strip())
    return out


def why_missing(log, name):
    """Почему нет измерения: строка отказа и предшествующее ей объяснение движка."""
    for i, s in enumerate(log):
        m = MEAS_FAIL.search(s)
        if m and m.group(1).lower() == name:
            return (log[i - 1].strip() + " — " if i else "") + s.strip()
    return ""


def simulate(deck, dll, cases, timeout, vec_first=False):
    """Каждый случай (переопределения, температура, refine) — все анализы файла. Возвращает список итогов."""
    tasks = []
    for i, c in enumerate(cases):
        for a in deck.analyses:
            tasks.append({"lines": deck.render(a, c.get("override"), c.get("temp"), c.get("refine", False)),
                          "lets": [(n, e) for _, k, n, e in deck.lets if k == a[1]], "vec": vec_first and i == 0})
    start, res, note = execute(deck, dll, tasks, timeout)
    out, k = [], len(deck.analyses)
    for i, c in enumerate(cases):
        r = {"case": c, "meas": {}, "bad": [], "vec": {}, "points": {}, "why": {}}
        for a, x in zip(deck.analyses, res[i * k:(i + 1) * k]):
            if x is None:
                r["bad"].append(f".{a[1]}: {note or 'нет ответа от ngspice'}")
                continue
            r["bad"] += [f".{a[1]}: {s}" for s in complaints(x["log"])]
            if not x["points"]:
                r["bad"].append(f".{a[1]}: анализ не дал ни одной точки")
            r["points"][a[1]] = x["points"]
            stop = deck.tran_stop(a[2]) if a[1] == "tran" else None
            if stop is not None and x["points"] and (x["last"] is None or x["last"] < stop * (1 - 1e-6)):
                r["bad"].append(f".tran: расчёт дошёл только до {fmt(x['last'])}с из {fmt(stop)}с")
            want = {m[2] for m in deck.meas if m[1] == a[1]} | {m[2] for m in deck.lets if m[1] == a[1]}
            r["meas"].update({n: v for n, v in x["meas"].items() if n in want})
            r["why"].update({n: why_missing(x["log"], n) for n in want if n not in r["meas"]})
            if x["vec"]:
                r["vec"][a[1]] = x["vec"]
        out.append(r)
    return start, out


def judge(deck, name, value):
    """PASS / FAIL / НЕ ПРОВЕРЕНО для одного числа; без check — «измерено»."""
    if value is None or not math.isfinite(value):
        return "НЕ ПРОВЕРЕНО"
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
    """Список прогонов: номинал первым, затем углы и случайные наборы, каждый — на всех температурах."""
    temps = deck.temps or [None]
    sets = [None]
    names = list(deck.vars)
    if corners and names:
        lim = {n: deck.limits(n) for n in names}
        if len(names) <= 7:
            sets += [dict(zip(names, c)) for c in itertools.product(*[lim[n] for n in names])]
        else:
            # Много параметров: по одному к каждому краю; худшее сочетание достраивает worst_sets()
            sets += [{n: lim[n][k]} for n in names for k in (0, 1)]
    rnd = random.Random(seed)
    for _ in range(mc):
        sets.append({n: rnd.uniform(*deck.limits(n)) for n in names})
    return [{"override": s, "temp": t} for s in sets for t in temps]


def worst_sets(deck, res):
    """Для >7 параметров: по знаку влияния каждого собирает сочетание, худшее для каждого измерения вверх и вниз."""
    names, out = list(deck.vars), []
    one = {(next(iter(r["case"]["override"])), next(iter(r["case"]["override"].values()))): r for r in res
           if r["case"]["override"] and len(r["case"]["override"]) == 1}
    for m in deck.checks:
        up = {}
        for n in names:
            lo, hi = deck.limits(n)
            a, b = (one.get((n, x), {}).get("meas", {}).get(m) for x in (lo, hi))
            up[n] = (lo, hi) if a is None or b is None or b >= a else (hi, lo)
        out += [{n: up[n][1] for n in names}, {n: up[n][0] for n in names}]
    return [s for i, s in enumerate(out) if s not in out[:i]]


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
            f.write(",".join(keys) + "\n")
            for i in range(n):
                f.write(",".join(repr(v[k][i]) if i < len(v[k]) else "" for k in keys) + "\n")
        done.append(p)
    return done


def write_plot(path, deck, vec, want):
    """График SVG (по полосе на вектор) и рядом PNG, если есть PySide6. want — имена вида v(out), i(v1)."""
    def key(n):
        n = n.lower()
        m = re.match(r"^v\((.+)\)$", n)
        if m:
            return m.group(1)
        m = re.match(r"^i\((.+)\)$", n)
        return m.group(1) + "#branch" if m else n
    kind = next((k for k in ("tran", "ac", "dc") if k in vec), None)
    if not kind:
        raise DeckError("--plot: нужен анализ .tran, .ac или .dc")
    v = vec[kind]
    xs_name = {"tran": "time", "ac": "frequency"}.get(kind) or next((k for k in v if k.endswith("-sweep")), None)
    if xs_name not in v:
        raise DeckError("--plot: не найдена ось X")
    xs = v[xs_name]
    if kind == "ac":
        xs = [math.log10(x) for x in xs]
    names = want or [n for n in v if n != xs_name and "#" not in n][:6]
    for n in names:
        if key(n) not in v:
            raise DeckError(f"--plot: нет вектора {n}; есть: {', '.join(sorted(v))}")
    w, h, ml, mr, gap = 1000, 190, 90, 20, 34
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{(h + gap) * len(names) + 30}" '
           'font-family="Segoe UI, Arial" font-size="13">' f'<rect width="{w}" height="{(h + gap) * len(names) + 30}" fill="white"/>']
    x0, x1 = xs[0], xs[-1]
    for i, n in enumerate(names):
        ys = v[key(n)]
        if kind == "ac":
            ys = [20 * math.log10(max(y, 1e-15)) for y in ys]
        top = 24 + i * (h + gap)
        lo, hi = min(ys), max(ys)
        pad = (hi - lo) * 0.06 or abs(hi) * 0.1 or 1
        lo, hi = lo - pad, hi + pad
        # Прореживание: на каждый столбец пикселей — минимум и максимум, чтобы выбросы не пропали
        cols = {}
        for x, y in zip(xs, ys):
            c = int((x - x0) / ((x1 - x0) or 1) * (w - ml - mr))
            a = cols.setdefault(c, [y, y, y, y])
            a[1], a[2], a[3] = min(a[1], y), max(a[2], y), y
        pts = []
        for c in sorted(cols):
            for y in dict.fromkeys(cols[c]):
                pts.append(f"{ml + c},{top + h - (y - lo) / (hi - lo) * h:.1f}")
        for k in range(5):
            y = top + h * k / 4
            svg.append(f'<path d="M{ml} {y}H{w - mr}" stroke="#ddd"/><text x="{ml - 6}" y="{y + 4}" '
                       f'text-anchor="end">{fmt(hi - (hi - lo) * k / 4)}</text>')
            x = ml + (w - ml - mr) * k / 4
            xv = x0 + (x1 - x0) * k / 4
            svg.append(f'<path d="M{x} {top}V{top + h}" stroke="#eee"/><text x="{x}" y="{top + h + 15}" '
                       f'text-anchor="middle">{fmt(10 ** xv if kind == "ac" else xv)}</text>')
        unit = ", дБ" if kind == "ac" else ""
        svg.append(f'<text x="{ml}" y="{top - 6}" font-weight="bold">{n}{unit}</text>'
                   f'<polyline points="{" ".join(pts)}" fill="none" stroke="#0a58ca" stroke-width="1.5"/>')
    svg.append(f'<text x="{w - mr}" y="{(h + gap) * len(names) + 22}" text-anchor="end">'
               f'{ {"tran": "время, с", "ac": "частота, Гц"}.get(kind, xs_name) }</text></svg>')
    with open(path, "w", encoding="utf-8") as f:
        f.write("".join(svg))
    done = [path]
    try:
        from PySide6.QtCore import QByteArray
        from PySide6.QtGui import QGuiApplication, QImage, QPainter
        from PySide6.QtSvg import QSvgRenderer
        QGuiApplication.instance() or QGuiApplication([])
        r = QSvgRenderer(QByteArray("".join(svg).encode("utf-8")))
        img = QImage(r.defaultSize(), QImage.Format.Format_RGB32)
        p = QPainter(img)
        r.render(p)
        p.end()
        png = os.path.splitext(path)[0] + ".png"
        if img.save(png):
            done.append(png)
    except ImportError:
        pass
    return done


# ------------------------------------------------------------------------------------------ запуск

def report(deck, args):
    dll = find_dll()
    if not dll:
        raise DeckError("не найдена ngspice.dll: установите KiCad или задайте NGSPICE_DLL")
    if (args.corners or args.mc) and not deck.vars:
        raise DeckError("--corners и --mc: нечего менять, в файле нет «*! tol» и «*! range»")
    cases = build_cases(deck, args.corners, args.mc, args.seed)
    print(f"{deck.title.lstrip('* ')}\nngspice: {dll}   прогонов: {len(cases)}"
          + (f"   совместимость: {deck.compat}" if deck.compat else ""))
    start, res = simulate(deck, dll, cases, args.timeout, bool(args.csv or args.plot is not None))
    if args.corners and len(deck.vars) > 7:
        more = [{"override": s, "temp": t} for s in worst_sets(deck, res) for t in (deck.temps or [None])]
        print(f"параметров {len(deck.vars)} > 7: углы по чувствительности, ещё {len(more)} прогонов "
              "(верно, если влияние каждого параметра монотонно)")
        res += simulate(deck, dll, more, args.timeout)[1]

    for w in deck.warn:
        print(f"  ВНИМАНИЕ {w}")
    nom = res[:len(deck.temps or [None])]
    names = [m[2] for m in deck.meas] + [x[2] for x in deck.lets]
    rows, worst = [], "PASS"
    rank = {"измерено": 0, "PASS": 0, "FAIL": 1, "НЕ ПРОВЕРЕНО": 2}
    for n in names:
        vals = [(r["meas"].get(n), r["case"]) for r in res]
        ver = max((judge(deck, n, v) for v, _ in vals), key=rank.get)
        good = [(v, c) for v, c in vals if v is not None and math.isfinite(v)]
        lo, hi, why = deck.checks.get(n, (None, None, ""))
        miss = len(vals) - len(good)
        rows.append({"name": n, "nominal": nom[0]["meas"].get(n), "min": min(good, key=lambda x: x[0]) if good else None,
                     "max": max(good, key=lambda x: x[0]) if good else None, "lo": lo, "hi": hi, "why": why,
                     "verdict": ver, "missing": miss})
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
            print(f"{'':{wn}}  ngspice: {why}")
        if len(res) > 1 and r["min"] and r["verdict"] != "измерено":
            print(f"{'':{wn}}  мин при: {label(r['min'][1])};  макс при: {label(r['max'][1])}")
    if not deck.checks:
        worst = "НЕ ПРОВЕРЕНО"
        print("\nВ файле нет ни одного «*! check»: числа получены, но ничего не проверено.")

    bad = {}
    for r in res:
        for s in r["bad"]:
            bad.setdefault(s, []).append(label(r["case"]))
    if bad:
        worst = "НЕ ПРОВЕРЕНО"
        print("\nngspice жалуется — результату верить нельзя, пока причина не устранена:")
        for s, where in list(bad.items())[:15]:
            print(f"  {s}" + (f"   [{len(where)} из {len(res)} прогонов, первый: {where[0]}]" if len(res) > 1 else ""))
        if not deck.compat and re.search(r"yyparse|no such function|syntax error", " ".join(bad), re.I):
            print("  Похоже на модель PSpice или LTspice: добавьте в файл «*! compat psa» или «*! compat ltpsa»")
        if len(bad) > 15:
            print(f"  … и ещё {len(bad) - 15}")

    if args.refine:
        _, fine = simulate(deck, dll, [dict(nom[0]["case"], refine=True)], args.timeout)
        print("\nСходимость (шаг вчетверо мельче, reltol 1e-4):")
        for n in names:
            a, b = nom[0]["meas"].get(n), fine[0]["meas"].get(n)
            if a is None or b is None:
                print(f"  {n}: НЕ ПРОВЕРЕНО")
                worst = "НЕ ПРОВЕРЕНО"
                continue
            d = abs(a - b) / max(abs(a), abs(b), 1e-30) * 100
            ok = d <= args.refine_limit and judge(deck, n, a) == judge(deck, n, b)
            print(f"  {n}: {fmt(a)} -> {fmt(b)}, разница {d:.2g} %" + ("" if ok else "  НЕ СОШЛОСЬ: уменьшите шаг .tran"))
            if not ok:
                worst = "НЕ ПРОВЕРЕНО"
        for s in fine[0]["bad"]:
            worst = "НЕ ПРОВЕРЕНО"
            print(f"  {s}")

    if args.csv or args.plot is not None:
        vec = res[0]["vec"]
        if not vec:
            print("\nГрафики не записаны: векторов нет.")
        else:
            files = write_csv(args.csv, vec) if args.csv else []
            if args.plot is not None:
                files += write_plot(args.plot[0], deck, vec, args.plot[1:])
            print("\nзаписано: " + ", ".join(files))
    if args.verbose:
        _, one = simulate(deck, dll, [cases[0]], args.timeout)
        st, raw, _ = execute(deck, dll, [{"lines": deck.render(a), "lets": [], "vec": False} for a in deck.analyses],
                             args.timeout)
        print("\nвывод ngspice (номинал):")
        for x in raw:
            for s in (x or {}).get("log", []):
                print("  | " + s)
    print(f"\nИТОГ: {worst}")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump({"verdict": worst, "rows": rows, "complaints": bad, "runs": len(res)}, f, ensure_ascii=False, indent=1)
    return {"PASS": 0, "FAIL": 1}.get(worst, 2)


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        worker(sys.argv[2])
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("deck", help="файл схемы .cir")
    ap.add_argument("--corners", action="store_true", help="все сочетания крайних значений tol/range")
    ap.add_argument("--mc", type=int, default=0, metavar="N", help="N случайных наборов (равномерно в пределах tol/range)")
    ap.add_argument("--seed", type=int, default=1, help="начальное число для --mc")
    ap.add_argument("--refine", action="store_true", help="повторить номинал с мелким шагом и сравнить")
    ap.add_argument("--refine-limit", type=float, default=1.0, metavar="%", help="допустимая разница, %% (1)")
    ap.add_argument("--csv", help="записать векторы номинального прогона")
    ap.add_argument("--plot", nargs="+", metavar="ФАЙЛ.svg", help="график: файл и, если нужно, имена v(out) i(v1)")
    ap.add_argument("--json", help="итог в JSON")
    ap.add_argument("--timeout", type=float, default=300, help="предел времени на все прогоны, с")
    ap.add_argument("-v", "--verbose", action="store_true", help="показать вывод ngspice")
    args = ap.parse_args()
    try:
        return report(Deck(args.deck), args)
    except (DeckError, OSError) as e:
        print(f"ОШИБКА: {e}\n\nИТОГ: НЕ ПРОВЕРЕНО")
        return 2


if __name__ == "__main__":
    sys.exit(main())
