#!/usr/bin/env python3
"""Замеры платы KiCad, важные для ЭМС. Плату только ЧИТАЕТ, ничего в неё не пишет.

Запуск - Python из поставки KiCad (нужен модуль pcbnew):

    "C:/Program Files/KiCad/10.0/bin/python.exe" -X utf8 emc_board.py плата.kicad_pcb --json out.json

Разделы (ключ --only, через запятую):
    caps    вывод питания микросхемы -> ближайший конденсатор -> переходная на землю
    sw      площадь меди коммутационного узла преобразователя
    conn    вывод разъёма -> первая защита или фильтр на его цепи
    tvs     переходные на землю у защитных элементов
    gaps    дорожки над разрывами опорного слоя и длина обхода для обратного тока
    stitch  смена слоя сигналом -> ближайшая земляная переходная
    edge    быстрые цепи у края платы

Скрипт измеряет, а не выносит приговор: сравнение есть только с пределами,
которые задал пользователь (--limit ключ=число).

Код выхода: 0 - всё запрошенное измерено, заданные пределы выдержаны;
1 - превышен хотя бы один заданный предел;
2 - что-то не проверено (нет заливки, земли, опорного слоя, файл не открылся).

Внутри все координаты в миллиметрах, оси как в редакторе KiCad (Y вниз).
"""
import argparse
import contextlib
import heapq
import json
import math
import os
import re
import shutil
import sys
import tempfile
from collections import defaultdict

SECTIONS = ("caps", "sw", "conn", "tvs", "gaps", "stitch", "edge")

# Имена земли: GND, AGND, GNDA, PGND, VSS, 0V... Проверяется последняя часть имени (после "/").
# Якоря с обеих сторон нужны, чтобы PERST или GNDET_N не стали землёй.
GND_RE = r"^(?:[A-Z0-9]+[_\-])?(?:[A-Z]?GND[A-Z]?\d*(?:[_\-][A-Z0-9]+)?|VSS[A-Z]*\d*|0V|EARTH|CHASSIS|PE|SHIELD)$"
# Имена питания - запасной признак, основной - тип вывода power_in/power_out из схемы.
SUPPLY_RE = r"^(?:\+.*|-\d.*V.*|[AD]?V(?:CC|DD|EE|BUS|BAT|IN|SYS|AA|PP|REF)[A-Z0-9_.]*|\d+V\d*[A-Z_]*)$"
FAST_RE = r"(?:^|[^A-Z])(?:[A-Z]{0,3}CLK[A-Z]{0,3}|[A-Z]?SCK|SCLK|CLOCK|XTAL|XIN|XOUT|OSC|MCO|SWCLK|TCK)(?:$|[^A-Z])"
IC_RE = r"^(?:U|IC|DA|DD)\d"
CONN_RE = r"^(?:J|P|CN|CON|XP|XS|XT)\d"
# Защитные элементы по номиналу или имени посадочного места.
PROT_RE = (r"TVS|SM[ABCF]J\d|SMF\d|SMAJ|P[46](?:KE|SMB)|ESD|TPD\d|PUSB\d|USBLC|SRV05|SP05|RCLAMP|PRTR|"
           r"VARISTOR|\bMOV\b|SM712|CDSOT|NUP\d|BAV99|BAT54S|ZENER")

# Какой столбец сравнивает предел и в какую сторону ("max" - значение не больше предела).
LIMITS = {
    "cap_mm": ("caps", "cap_mm", "max"),
    "cap_path_mm": ("caps", "path_mm", "max"),
    "cap_via_mm": ("caps", "gnd_via_mm", "max"),
    "sw_mm2": ("sw", "area_mm2", "max"),
    "prot_mm": ("conn", "prot_mm", "max"),
    "prot_path_mm": ("conn", "prot_path_mm", "max"),
    "tvs_via_mm": ("tvs", "via_mm", "max"),
    "gap_mm": ("gaps", "gap_mm", "max"),
    "detour_mm": ("gaps", "detour_mm", "max"),
    "stitch_mm": ("stitch", "via_mm", "max"),
    "edge_mm": ("edge", "edge_mm", "min"),
}


# ---------------------------------------------------------------- геометрия без pcbnew

def seg_point(ax, ay, bx, by, px, py):
    """Ближайшая к точке P точка отрезка AB. Возвращает (расстояние, доля 0..1 вдоль AB)."""
    dx, dy = bx - ax, by - ay
    len2 = dx * dx + dy * dy
    t = 0.0 if len2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / len2))
    return math.hypot(px - ax - t * dx, py - ay - t * dy), t


def seg_seg(a, b, c, d):
    """Расстояние между отрезками AB и CD, мм; 0, если они пересекаются."""
    def side(p, q, r):
        """Знак площади треугольника PQR: с какой стороны от PQ лежит R."""
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    if side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0:
        return 0.0
    return min(seg_point(*a, *b, *c)[0], seg_point(*a, *b, *d)[0],
               seg_point(*c, *d, *a)[0], seg_point(*c, *d, *b)[0])


def in_poly(pts, x, y):
    """Лежит ли точка внутри простого многоугольника pts (чётность пересечений луча)."""
    inside = False
    for i in range(len(pts)):
        (x1, y1), (x2, y2) = pts[i - 1], pts[i]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def hull(pts):
    """Выпуклая оболочка точек, обход с положительной площадью; одна точка остаётся одной."""
    pts = sorted(set(pts))
    if len(pts) < 3:
        return pts
    out = []
    for seq in (pts, pts[::-1]):
        part = []
        for p in seq:
            while len(part) > 1 and ((part[-1][0] - part[-2][0]) * (p[1] - part[-2][1])
                                     - (part[-1][1] - part[-2][1]) * (p[0] - part[-2][0])) <= 0:
                part.pop()
            part.append(p)
        out += part[:-1]
    return out


def hull_dist(pts, q):
    """Расстояние от точки q до фигуры hull(), мм; внутри - 0."""
    if len(pts) > 2 and in_poly(pts, *q):
        return 0.0
    return min(seg_point(*pts[i - 1], *pts[i], *q)[0] for i in range(len(pts)))


def outline(pts, t, step=0.05):
    """Точки линии, отстоящей от фигуры hull() на t мм наружу, не реже чем через step мм."""
    def turn(a, b):
        """Угол внешней нормали к стороне AB."""
        return math.atan2(a[0] - b[0], b[1] - a[1])
    for i, b in enumerate(pts):
        a, c = pts[i - 1], pts[(i + 1) % len(pts)]
        w = turn(b, c)
        arc = (w - turn(a, b)) % (2 * math.pi) if len(pts) > 1 else 2 * math.pi
        n = max(1, math.ceil(arc * t / step))
        for k in range(n):
            yield b[0] + t * math.cos(w - arc + arc * k / n), b[1] + t * math.sin(w - arc + arc * k / n)
        n = max(1, math.ceil(math.dist(b, c) / step))
        for k in range(n + 1):
            yield (b[0] + (c[0] - b[0]) * k / n + t * math.cos(w), b[1] + (c[1] - b[1]) * k / n + t * math.sin(w))


class FillIndex:
    """Заливки одного слоя: быстрый ответ, какая медь полигонов лежит под точкой.

    Рёбра разложены по горизонтальным полосам BIN мм, поэтому запрос смотрит только свою полосу.
    KiCad хранит отверстия заливки через разрез туда и обратно; при подсчёте чётности эти два
    совпадающих ребра гасят друг друга, и отверстия учитываются сами.
    """
    BIN = 0.5

    def __init__(self):
        """Пустой индекс; медь добавляет add()."""
        self.rows = defaultdict(list)
        self.net_of = []
        self.cache = {}

    def add(self, contours, net):
        """Добавляет один кусок меди: contours - контур и его отверстия [(x, y)...], net - цепь."""
        k = len(self.net_of)
        self.net_of.append(net)
        for pts in contours:
            for i in range(len(pts)):
                (x1, y1), (x2, y2) = pts[i - 1], pts[i]
                if y1 == y2:
                    continue
                for r in range(math.floor(min(y1, y2) / self.BIN), math.floor(max(y1, y2) / self.BIN) + 1):
                    self.rows[r].append((x1, y1, x2, y2, k))

    def spans(self, y):
        """Отрезки меди на горизонтали y: список (x1, x2, номер куска). Результат запоминается.

        Один проход по полосе обслуживает все запросы с тем же y - поиск обхода и проверка
        горизонтальных дорожек спрашивают одну строку сотни раз.
        """
        got = self.cache.get(y)
        if got is None:
            xs = defaultdict(list)
            for x1, y1, x2, y2, k in self.rows.get(math.floor(y / self.BIN), ()):
                if (y1 > y) != (y2 > y):
                    xs[k].append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
            got = []
            for k, v in xs.items():
                v.sort()
                got += [(p, q, k) for p, q in zip(v[::2], v[1::2])]
            if len(self.cache) > 20000:
                self.cache.clear()  # иначе на большой плате память растёт без предела
            self.cache[y] = got
        return got

    def at(self, x, y):
        """Множество номеров кусков меди, накрывающих точку (пустое - меди нет)."""
        return {k for p, q, k in self.spans(y) if p <= x < q}

    def near(self, x, y):
        """То же, что at(), но y округлён до 0,01 мм: в разы меньше разных строк на плотной плате."""
        return self.at(x, round(y, 2))


def detour(covered, a, b, window, step=0.25):
    """Кратчайший обход разрыва по меди опорного слоя от точки A до точки B, мм.

    covered(x, y) -> bool - есть ли медь опоры. Поиск A* по сетке step мм от точки A внутри окна
    window мм от середины AB. Возвращает длину или None, если в окне обхода нет. Сетка на
    8 направлений завышает длину косых участков не больше чем на 8 %, но перемычку уже ~1,4 step
    может не найти: тогда обход завышен сильнее или не найден. Каждый шаг проверяется
    по всей длине (через 0,06 мм и чаще): иначе поиск перепрыгивал бы щель уже шага сетки.
    """
    mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2

    def clear(p, q):
        """Есть ли медь вдоль всего отрезка PQ, включая конец Q."""
        n = max(1, math.ceil(math.dist(p, q) / 0.06))
        return all(covered(p[0] + (q[0] - p[0]) * i / n, p[1] + (q[1] - p[1]) * i / n) for i in range(1, n + 1))

    # Отрезок проверяется, когда узел вынут из очереди, а не при постановке: так проверок в разы меньше.
    last = (10 ** 9, 0)  # условный номер узла для самой точки B: она не на сетке
    heap, done = [(math.dist(a, b), 0.0, (0, 0), a)], set()
    while heap:
        _, c, n, prev = heapq.heappop(heap)
        if n == last:
            if clear(prev, b):
                return c
            continue
        p = (a[0] + n[0] * step, a[1] + n[1] * step)
        if n in done or not (p == prev or clear(prev, p)):
            continue
        done.add(n)
        if math.dist(p, b) <= step:
            d = c + math.dist(p, b)
            heapq.heappush(heap, (d, d, last, p))
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                m = (n[0] + dx, n[1] + dy)
                q = (a[0] + m[0] * step, a[1] + m[1] * step)
                if m not in done and abs(q[0] - mx) <= window and abs(q[1] - my) <= window:
                    d = c + math.hypot(dx, dy) * step
                    heapq.heappush(heap, (d + math.dist(q, b), d, m, p))
    return None


# ---------------------------------------------------------------- модель платы

class Seg:
    """Прямой участок дорожки: концы a, b (мм), ширина w, слой, цепь."""
    __slots__ = ("a", "b", "w", "layer", "net")

    def __init__(self, a, b, w, layer, net):
        """Запоминает поля; размеры в мм."""
        self.a, self.b, self.w, self.layer, self.net = a, b, w, layer, net

    @property
    def length(self):
        """Длина участка по оси, мм."""
        return math.dist(self.a, self.b)


class Via:
    """Переходное отверстие: центр, внешний радиус (мм), множество слоёв меди, цепь."""
    __slots__ = ("p", "r", "layers", "net")

    def __init__(self, p, r, layers, net):
        """Запоминает поля."""
        self.p, self.r, self.layers, self.net = p, r, layers, net


class Pad:
    """Площадка: центр, контуры по слоям, тип вывода из схемы, признак металлизированного отверстия."""
    __slots__ = ("p", "num", "net", "layers", "poly", "pth", "ptype", "ref", "r")

    def __init__(self, p, num, net, layers, poly, pth, ptype, ref):
        """Запоминает поля; r - радиус описанной окружности, мм."""
        self.p, self.num, self.net, self.layers = p, num, net, layers
        self.poly, self.pth, self.ptype, self.ref = poly, pth, ptype, ref
        self.r = max((math.dist(p, q) for pts in poly.values() for q in pts), default=0.0)


class Part:
    """Элемент платы: обозначение, номинал, посадочное место, площадки, признак DNP."""
    __slots__ = ("ref", "value", "fpname", "pads", "dnp")

    def __init__(self, ref, value, fpname, pads, dnp):
        """Запоминает поля."""
        self.ref, self.value, self.fpname, self.pads, self.dnp = ref, value, fpname, pads, dnp

    def nets(self):
        """Множество цепей элемента без пустых."""
        return {p.net for p in self.pads if p.net}


def read_stackup(path):
    """ЧИТАЕТ толщины диэлектрика между слоями меди из раздела (stackup) файла платы.

    Возвращает {(верхний слой, нижний слой): мм}; пустой словарь, если стек в файле не описан.
    """
    with open(path, encoding="utf-8", errors="replace") as f:
        head = f.read(200_000)
    start = head.find("(stackup")
    if start < 0:
        return {}
    depth, end = 0, start
    for end in range(start, len(head)):
        depth += {"(": 1, ")": -1}.get(head[end], 0)
        if depth == 0:
            break
    gaps, top, acc = {}, None, 0.0
    # Внутри (layer ...) у составного диэлектрика бывает несколько толщин - складываем все.
    for block in re.split(r'\(layer\s+(?=")', head[start:end])[1:]:
        name = re.match(r'"([^"]*)"', block).group(1)
        thick = sum(float(v) for v in re.findall(r"\(thickness\s+([\d.]+)", block))
        if name.endswith(".Cu"):
            if top:
                gaps[(top, name)] = round(acc, 4)
            top, acc = name, 0.0
        elif top:
            acc += thick
    return gaps


def silence_dialogs():
    """Переводит журнал KiCad из модальных окон в stderr. Вызывать ДО первой загрузки платы.

    Без этого pcbnew на плате с отсутствующим шрифтом открывает на рабочем столе окно "Font ... not
    found", и LoadBoard ждёт нажатия OK. Действует на весь процесс. wx импортируется раньше pcbnew.
    Нет wx - ImportError: без приёмника журнала плату не открываем, чтобы не вывесить окно.
    """
    import wx
    if not isinstance(wx.Log.GetActiveTarget(), wx.LogStderr):
        wx.Log.SetActiveTarget(wx.LogStderr())


@contextlib.contextmanager
def kicad_messages(got):
    """Собирает в список got то, что KiCad пишет в stderr, пока выполняется блок with.

    Перехват на уровне дескриптора 2: журнал wx пишет туда из C++ мимо sys.stderr. Строки о повторной
    регистрации обработчиков картинок ("duplicate image handler") - шум запуска, они отброшены.
    """
    sys.stderr.flush()
    saved = os.dup(2)
    with tempfile.TemporaryFile() as f:
        os.dup2(f.fileno(), 2)
        try:
            yield got
        finally:
            sys.stderr.flush()
            os.dup2(saved, 2)
            os.close(saved)
            f.seek(0)
            for line in f.read().decode("utf-8", "replace").splitlines():
                if line.strip() and "duplicate image handler" not in line.lower():
                    got.append(line.strip())


class Board:
    """Плата, прочитанная через pcbnew в простые объекты Python. Исходный файл не изменяется."""

    def __init__(self, path):
        """ЧИТАЕТ плату из временной копии (рядом с исходником ничего не появляется).

        Исключения: FileNotFoundError - нет файла; RuntimeError - KiCad не смог его открыть;
        ImportError - Python не из поставки KiCad. Сообщения KiCad остаются в self.messages.
        """
        if not os.path.isfile(path):
            raise FileNotFoundError(path)
        silence_dialogs()
        self.messages = []
        with kicad_messages(self.messages):
            self._load(path)

    def _load(self, path):
        """Копирует плату во временную папку, открывает копию и читает её; папку удаляет."""
        import pcbnew
        self.pn = pcbnew
        self.stackup = read_stackup(path)
        self.tmp = tempfile.mkdtemp(prefix="emc_board_")
        try:
            # Проект рядом нужен KiCad для классов цепей; без него он берёт значения по умолчанию.
            base = os.path.splitext(path)[0]
            for src in (path, base + ".kicad_pro"):
                if os.path.isfile(src):
                    shutil.copy(src, self.tmp)
            try:
                self.b = pcbnew.LoadBoard(os.path.join(self.tmp, os.path.basename(path)))
            except Exception as e:  # pcbnew бросает разные типы в разных версиях
                raise RuntimeError(f"KiCad не открыл файл: {e}") from e
            if self.b is None:
                raise RuntimeError("KiCad не открыл файл платы")
            self._read()
        finally:
            shutil.rmtree(self.tmp, ignore_errors=True)

    def _pts(self, chain):
        """Точки замкнутой линии SHAPE_LINE_CHAIN в мм."""
        return [(chain.CPoint(i).x / 1e6, chain.CPoint(i).y / 1e6) for i in range(chain.PointCount())]

    def _contours(self, poly):
        """Список кусков SHAPE_POLY_SET; каждый кусок - [контур, отверстие, ...] в мм."""
        return [[self._pts(poly.Outline(i))] + [self._pts(poly.Hole(i, h)) for h in range(poly.HoleCount(i))]
                for i in range(poly.OutlineCount())]

    def _read(self):
        """Заполняет layers, parts, segs, vias, fills, outline из загруженной платы."""
        pn, b = self.pn, self.b
        mm = lambda v: (v.x / 1e6, v.y / 1e6)
        self.layers = [b.GetLayerName(i) for i in b.GetEnabledLayers().CuStack()]
        std = {b.GetLayerName(i): b.GetStandardLayerName(i) for i in b.GetEnabledLayers().CuStack()}
        self.std = std
        lid = {i: b.GetLayerName(i) for i in b.GetEnabledLayers().CuStack()}
        self.lid = {n: i for i, n in lid.items()}

        self.parts, self.pads = [], defaultdict(list)
        for fp in b.GetFootprints():
            pads = []
            for p in fp.Pads():
                ls = {lid[i] for i in p.GetLayerSet().CuStack() if i in lid}
                if not ls:
                    continue  # площадка только из пасты или маски - не медь
                poly = {}
                for name in ls:
                    c = self._contours(p.GetEffectivePolygon(self.lid[name], pn.ERROR_INSIDE))
                    if c:
                        poly[name] = c[0][0]
                pth = p.GetAttribute() == pn.PAD_ATTRIB_PTH
                pads.append(Pad(mm(p.GetPosition()), p.GetNumber(), p.GetNetname(), ls, poly, pth,
                                p.GetPinType(), fp.GetReference()))
            part = Part(fp.GetReference(), fp.GetValue(), str(fp.GetFPID().GetLibItemName()), pads, fp.IsDNP())
            self.parts.append(part)
            for p in pads:
                if p.net:
                    self.pads[p.net].append(p)

        self.segs, self.vias = defaultdict(list), defaultdict(list)
        for t in b.GetTracks():
            net = t.GetNetname()
            if isinstance(t, pn.PCB_VIA):
                ls = {lid[i] for i in t.GetLayerSet().CuStack() if i in lid}
                self.vias[net].append(Via(mm(t.GetPosition()), t.GetWidth(t.TopLayer()) / 2e6, ls, net))
            elif t.GetLayer() in lid:
                pts = [mm(t.GetStart()), mm(t.GetEnd())]
                if isinstance(t, pn.PCB_ARC):
                    pts = arc_points(pts[0], mm(t.GetMid()), pts[1])
                for p, q in zip(pts, pts[1:]):
                    self.segs[net].append(Seg(p, q, t.GetWidth() / 1e6, lid[t.GetLayer()], net))

        # Заливки: по слоям; отдельно - зоны меди без сохранённой заливки.
        self.fills = {n: FillIndex() for n in self.layers}
        self.fill_area = defaultdict(float)   # (слой, цепь) -> мм2
        self.unfilled, self.zone_count = [], 0
        zones = list(b.Zones()) + [z for fp in b.GetFootprints() for z in fp.Zones()]
        for z in zones:
            if z.GetIsRuleArea():
                continue
            for i in z.GetLayerSet().CuStack():
                if i not in lid:
                    continue
                self.zone_count += 1
                poly = z.GetFilledPolysList(i) if z.HasFilledPolysForLayer(i) else None
                if poly is None or poly.OutlineCount() == 0:
                    self.unfilled.append((lid[i], z.GetNetname()))
                    continue
                self.fill_area[(lid[i], z.GetNetname())] += poly.Area() / 1e12
                for piece in self._contours(poly):
                    self.fills[lid[i]].add(piece, z.GetNetname())

        out = pn.SHAPE_POLY_SET()
        self.outline = []
        if b.GetBoardPolygonOutlines(out, False) and out.OutlineCount():
            self.outline = [c for piece in self._contours(out) for c in piece]
        self.area = out.Area() / 1e12 if self.outline else 0.0


def arc_points(a, m, b, max_step=0.2):
    """Дуга через три точки -> ломаная с шагом не больше max_step мм (длина занижена < 1 %)."""
    ax, ay, bx, by, cx, cy = *a, *m, *b
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-9:
        return [a, b]
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    r = math.dist((ux, uy), a)
    ta, tm, tb = (math.atan2(p[1] - uy, p[0] - ux) for p in (a, m, b))
    sweep = (tb - ta) % (2 * math.pi)
    if (tm - ta) % (2 * math.pi) > sweep:
        sweep -= 2 * math.pi  # средняя точка по другую сторону - дуга идёт в обратном направлении
    n = max(8, math.ceil(abs(sweep) * r / max_step))
    mid = [(ux + r * math.cos(ta + sweep * i / n), uy + r * math.sin(ta + sweep * i / n)) for i in range(1, n)]
    return [a] + mid + [b]


class NetGraph:
    """Граф меди одной цепи: длина пути по дорожкам, переходным и заливке между площадками.

    Внутри заливки путь считается по прямой - это нижняя оценка: вырезы в полигоне не учтены,
    такой путь помечается. Высота переходных в длину не входит, их число выдаётся отдельно.
    """

    def __init__(self, brd, net):
        """Строит узлы (площадки, переходные, концы дорожек) и рёбра для цепи net."""
        self.node, self.pos, self.edges = {}, [], defaultdict(list)
        self.is_via, self.fill_nodes, self.node_fill = set(), defaultdict(list), defaultdict(list)
        self.exit = {}  # узел, где медь меняет слой -> его имя: "" у переходной, "J1.2" у сквозного вывода
        pads, vias, segs = brd.pads[net], brd.vias[net], brd.segs[net]
        # Сетка 1 мм: на каждом слое - какие узлы рядом. Без неё перебор квадратичный.
        grid = defaultdict(list)

        def new(key, p, layers):
            """Создаёт узел один раз и кладёт его в сетку на всех его слоях; возвращает номер."""
            if key not in self.node:
                self.node[key] = len(self.pos)
                self.pos.append(p)
                for name in layers:
                    grid[(name, math.floor(p[0]), math.floor(p[1]))].append(self.node[key])
            return self.node[key]

        def near(name, x1, y1, x2, y2):
            """Номера узлов слоя в прямоугольнике (мм), с запасом до целой клетки."""
            for gx in range(math.floor(min(x1, x2)), math.floor(max(x1, x2)) + 1):
                for gy in range(math.floor(min(y1, y2)), math.floor(max(y1, y2)) + 1):
                    yield from grid.get((name, gx, gy), ())

        for p in pads:
            n = new(id(p), p.p, p.layers)
            if p.pth:
                self.exit[n] = f"{p.ref}.{p.num}"
        radius = {}
        for v in vias:
            n = new(id(v), v.p, v.layers)
            self.is_via.add(n)
            self.exit[n], radius[n] = "", v.r
        rmax = max(radius.values(), default=0.0)
        ends = {}
        for s in segs:
            for e in (s.a, s.b):
                key = (s.layer, round(e[0], 4), round(e[1], 4))
                ends[key] = new(key, e, [s.layer])

        for s in segs:
            on = []
            m = s.w / 2 + 0.001
            for n in set(near(s.layer, min(s.a[0], s.b[0]) - m, min(s.a[1], s.b[1]) - m,
                              max(s.a[0], s.b[0]) + m, max(s.a[1], s.b[1]) + m)):
                d, t = seg_point(*s.a, *s.b, *self.pos[n])
                if d <= m:
                    on.append((t, n))
            on.sort()
            for (t1, n1), (t2, n2) in zip(on, on[1:]):
                self._link(n1, n2, (t2 - t1) * s.length, s.layer)
        for v in vias:
            n = self.node[id(v)]
            for name in v.layers:
                for k in set(near(name, v.p[0] - v.r, v.p[1] - v.r, v.p[0] + v.r, v.p[1] + v.r)):
                    d = math.dist(v.p, self.pos[k])
                    if k != n and d <= v.r:
                        self._link(n, k, d, name)
        for p in pads:
            n = self.node[id(p)]
            for name, poly in p.poly.items():
                m = p.r + rmax
                for k in set(near(name, p.p[0] - m, p.p[1] - m, p.p[0] + m, p.p[1] + m)):
                    # Переходная касается площадки краем, даже если её центр снаружи.
                    if k != n and (in_poly(poly, *self.pos[k]) or k in radius and min(
                            seg_point(*q, *r, *self.pos[k])[0] for q, r in zip(poly, poly[1:] + poly[:1])) <= radius[k]):
                        self._link(n, k, math.dist(p.p, self.pos[k]), name)

        # К заливке площадка бывает подключена тепловыми мостиками: центр тогда вне полигона,
        # поэтому проверяется и контур площадки, и кольцо вокруг переходной.
        for p in pads:
            for name, poly in p.poly.items():
                probe = [p.p] + [(q[0] + (r[0] - q[0]) * i / 20, q[1] + (r[1] - q[1]) * i / 20)
                                 for q, r in zip(poly, poly[1:] + poly[:1]) for i in range(0, 20, 1 if len(poly) < 9 else 5)]
                self._in_fill(brd, net, self.node[id(p)], name, probe)
        for v in vias:
            ring = [(v.p[0] + v.r * math.cos(i * math.pi / 12), v.p[1] + v.r * math.sin(i * math.pi / 12)) for i in range(24)]
            for name in v.layers:
                self._in_fill(brd, net, self.node[id(v)], name, [v.p] + ring)
        for (name, x, y), n in ends.items():
            self._in_fill(brd, net, n, name, [(x, y)])

    def _link(self, a, b, d, layer):
        """Добавляет двустороннее ребро длиной d мм на слое layer."""
        self.edges[a].append((b, d, layer))
        self.edges[b].append((a, d, layer))

    def _in_fill(self, brd, net, n, layer, probe):
        """Приписывает узел n к кускам заливки своей цепи, которых касается любая из точек probe."""
        idx = brd.fills[layer]
        hit = {k for q in probe for k in idx.at(*q) if idx.net_of[k] == net}
        for k in hit:
            self.fill_nodes[(layer, k)].append(n)
            self.node_fill[n].append((layer, k))

    def exits(self, a, reach=0.0):
        """Переходные и сквозные выводы, до которых медь доходит от площадки a, не меняя слоя.

        Поиск не идёт дальше первой переходной на каждой ветви: за ней ток уже ушёл с этого слоя.
        Возвращает [(мм по меди, имя из self.exit)] по возрастанию: ближайшую и все до reach мм.
        """
        s = self.node[id(a)]
        best, done, heap, out = {s: 0.0}, set(), [(0.0, s)], []
        while heap:
            d, n = heapq.heappop(heap)
            if out and d > reach:
                break
            if n in done:
                continue
            done.add(n)
            if n in self.exit and n != s:
                out.append((d, self.exit[n]))
                continue
            nxt = [(k, w) for k, w, _ in self.edges[n]]
            for fk in self.node_fill[n]:
                nxt += [(k, math.dist(self.pos[n], self.pos[k])) for k in self.fill_nodes[fk] if k != n]
            for k, w in nxt:
                if d + w < best.get(k, 1e18):
                    best[k] = d + w
                    heapq.heappush(heap, (d + w, k))
        return out

    def plane_layers(self, o):
        """Слои, на которых переходная или площадка o касается заливки своей цепи."""
        return {name for name, _ in self.node_fill[self.node[id(o)]]}

    def path(self, a, b):
        """Кратчайший путь по меди между площадками a и b.

        Возвращает (длина мм, число переходных, есть ли участок по заливке) или None, если
        по меди a и b не соединены (недоразведено либо заливка не сохранена).
        """
        s, g = self.node[id(a)], self.node[id(b)]
        best, prev, done = {s: 0.0}, {}, set()
        heap = [(0.0, s)]
        while heap:
            d, n = heapq.heappop(heap)
            if n in done:
                continue
            done.add(n)
            if n == g:
                break
            nxt = [(k, w, lay, False) for k, w, lay in self.edges[n]]
            for fk in self.node_fill[n]:
                nxt += [(k, math.dist(self.pos[n], self.pos[k]), fk[0], True) for k in self.fill_nodes[fk] if k != n]
            for k, w, lay, fill in nxt:
                if d + w < best.get(k, 1e18):
                    best[k] = d + w
                    prev[k] = (n, lay, fill)
                    heapq.heappush(heap, (d + w, k))
        if g not in done:
            return None
        vias, fill, n, out_layer = 0, False, g, None
        while n != s:
            p, lay, f = prev[n]
            # Переходная считается, только если путь вошёл в неё одним слоем, а вышел другим.
            if n in self.is_via and out_layer is not None and out_layer != lay:
                vias += 1
            fill, out_layer, n = fill or f, lay, p
        return best[g], vias, fill


# ---------------------------------------------------------------- замеры

def r2(v):
    """Округляет до 0,01 (мм, мм2); None остаётся None."""
    return None if v is None else round(v, 2)


class Meter:
    """Замеры по прочитанной плате. Разделы возвращают {"status", "reasons", "rows", "notes"}.

    status: "измерено", "частично" (часть не проверена), "не проверено", "нет объекта".
    """

    def __init__(self, brd, opt):
        """brd - Board, opt - разобранные ключи командной строки. Классифицирует цепи."""
        self.b, self.o = brd, opt
        self.graphs = {}
        nets = set(brd.pads) | set(brd.segs) | set(brd.vias) | {n for _, n in brd.fill_area}
        # Свободные выводы KiCad держит отдельными цепями unconnected-(...): они никуда не ведут.
        nets = {n for n in nets if n and not n.startswith("unconnected-")}
        if opt.gnd:
            want = {g.strip() for g in opt.gnd.split(",")}
            self.gnd = {n for n in nets if n in want or self.leaf(n) in want}
        else:
            self.gnd = {n for n in nets if re.match(GND_RE, self.leaf(n), re.I)}
        powered = {p.net for part in brd.parts for p in part.pads if "power_in" in p.ptype or "power_out" in p.ptype}
        self.supply = {n for n in nets - self.gnd if n in powered or re.match(SUPPLY_RE, self.leaf(n), re.I)}
        fast = opt.fast or FAST_RE
        self.fast = {n for n in nets - self.gnd - self.supply if re.search(fast, self.leaf(n), re.I)}
        self.types_known = any(p.ptype for part in brd.parts for p in part.pads)
        self.live = [p for p in brd.parts if not p.dnp]

    @staticmethod
    def leaf(net):
        """Последняя часть иерархического имени: /power/GND -> GND."""
        return net.rsplit("/", 1)[-1]

    def graph(self, net):
        """Граф меди цепи; строится один раз."""
        if net not in self.graphs:
            self.graphs[net] = NetGraph(self.b, net)
        return self.graphs[net]

    def ground_drop(self, pad):
        """Путь по меди от земляной площадки до первой переходной (или сквозного вывода) её цепи.

        Возвращает (мм, пояснение, проверено ли). Сквозной вывод сам является переходом: 0. Внутри
        заливки путь взят по прямой. Переходная рядом, не соединённая с площадкой медью, не считается.
        """
        if pad.pth:
            return 0.0, "сквозной вывод", True
        got = self.graph(pad.net).exits(pad)
        if got:
            return got[0][0], f"через вывод {got[0][1]}" if got[0][1] else "", True
        ds = [math.dist(pad.p, o.p) for o in self.b.vias[pad.net] + [p for p in self.b.pads[pad.net] if p.pth]]
        if not ds:
            return None, "на цепи земли нет переходных", True
        return None, f"переходная в {min(ds):.1f} мм по прямой, но медь к ней не найдена", False

    def result(self, rows, reasons=(), notes=(), partial=False):
        """Собирает ответ раздела: есть строки - измерено или частично, нет - не проверено."""
        status = ("частично" if partial else "измерено") if rows else "не проверено"
        return {"status": status, "reasons": list(reasons), "notes": list(notes), "rows": rows}

    @staticmethod
    def _loose(pads):
        """Причина "не проверено" для земляных площадок без найденной меди до переходной; [] - таких нет."""
        pads = sorted(pads)
        return [f"земля не доведена до переходной по меди: {', '.join(pads[:8])}{'...' if len(pads) > 8 else ''} "
                "(недоразведено или заливка не сохранена)"] if pads else []

    # ---- caps
    def caps(self):
        """Вывод питания микросхемы -> ближайший конденсатор питание-земля -> переходная на землю."""
        if not self.gnd:
            return self.result([], ["не найдена цепь земли: задайте --gnd ИМЯ"])
        bank = defaultdict(list)
        for part in self.live:
            if not re.match(r"^C\d", part.ref, re.I):
                continue
            for pw in part.pads:
                for g in part.pads:
                    if pw.net and pw.net not in self.gnd and g.net in self.gnd:
                        bank[pw.net].append((part, pw, g))
        rows, named, silent, loose = [], 0, [], set()
        for part in self.live:
            if not re.match(self.o.ic, part.ref, re.I):
                continue
            # У импортированных схем все выводы бывают passive: тогда питание узнаём по имени цепи.
            # Земля типа power_in ничего не говорит о типах остальных выводов, поэтому не в счёт.
            typed = any("power_in" in p.ptype and p.net and p.net not in self.gnd for p in part.pads)
            before = len(rows)
            for pin in part.pads:
                if not pin.net or pin.net in self.gnd or pin.net.startswith("unconnected-"):
                    continue
                # В библиотеках KiCad из группы выводов одной цепи power_in бывает только один, остальные passive.
                if not ("power_in" in pin.ptype or pin.net in self.supply and (not typed or "passive" in pin.ptype)):
                    continue
                named += not typed
                row = {"pin": f"{part.ref}.{pin.num}", "net": pin.net, "x": r2(pin.p[0]), "y": r2(pin.p[1]),
                       "cap": None, "value": None, "cap_mm": None, "side": None, "path_mm": None,
                       "path_vias": None, "path_note": "", "gnd_via_mm": None, "gnd_note": ""}
                best = sorted(bank[pin.net], key=lambda c: math.dist(pin.p, c[1].p))
                if best:
                    cap, pw, g = best[0]
                    row.update(cap=cap.ref, value=cap.value, cap_mm=r2(math.dist(pin.p, pw.p)),
                               side="та же" if pin.layers & pw.layers else "другая",
                               cap_x=r2(pw.p[0]), cap_y=r2(pw.p[1]))
                    w = self.graph(pin.net).path(pin, pw)
                    if w:
                        row.update(path_mm=r2(w[0]), path_vias=w[1], path_note="по заливке, не меньше" if w[2] else "")
                    else:
                        row["path_note"] = "медь не соединена"
                    d, note, ok = self.ground_drop(g)
                    row.update(gnd_via_mm=r2(d), gnd_note=note)
                    if not ok:
                        loose.add(f"{cap.ref}.{g.num}")
                else:
                    row["path_note"] = "нет конденсатора на землю на этой цепи"
                rows.append(row)
            if len(rows) == before:
                silent.append(part.ref)
        # Сверху - выводы без конденсатора, дальше по убыванию расстояния.
        rows.sort(key=lambda r: -(1e9 if r["cap_mm"] is None else r["cap_mm"]))
        notes = [f"у {named} выводов питание определено по имени цепи: у микросхемы нет выводов типа power_in"] if named else []
        why = [] if rows else [f"не найдено выводов питания у элементов {self.o.ic}: задайте --ic"]
        bad = [r["pin"] for r in rows if r["path_note"] == "медь не соединена"]
        if bad:
            why.append(f"путь по меди не найден: {', '.join(bad[:8])}{'...' if len(bad) > 8 else ''} "
                       "(недоразведено или заливка не сохранена)")
        if rows and silent:
            why.append(f"вывод питания не опознан у {', '.join(silent[:12])}{'...' if len(silent) > 12 else ''}: "
                       "проверьте вручную или сузьте --ic")
        why += self._loose(loose)
        return self.result(rows, why, notes, partial=bool(bad or silent or loose))

    # ---- sw
    def sw(self):
        """Площадь меди коммутационного узла по слоям, мм2 (площадки, дорожки, переходные, заливка)."""
        coils = [p for p in self.live if re.match(r"^L\d", p.ref, re.I)]
        if self.o.sw:
            want = [s.strip() for s in self.o.sw.split(",")]
            known = set(self.b.pads) | set(self.b.segs)
            nets = {n: "задана" for n in known for w in want if w in (n, self.leaf(n))}
            lost = [w for w in want if not any(w in (n, self.leaf(n)) for n in nets)]
            why = [f"нет цепи {w}" for w in lost]
        else:
            if not coils:
                return {"status": "нет объекта", "reasons": ["дросселей L* нет, --sw не задан"], "notes": [], "rows": []}
            # Признак узла: дроссель + ключ или микросхема и нет конденсатора с этой цепи на землю
            # (у входного и выходного фильтра такой конденсатор есть).
            capped, active = set(), defaultdict(set)
            for part in self.live:
                if re.match(r"^C\d", part.ref, re.I) and part.nets() & self.gnd:
                    capped |= part.nets()
                if re.match(self.o.ic, part.ref, re.I) or re.match(r"^(Q|VT|T)\d", part.ref, re.I):
                    for n in part.nets():
                        active[n].add(part.ref)
            nets = {n: f"предположение: {c.ref} + {', '.join(sorted(active[n]))}" for c in coils for n in c.nets()
                    if n not in self.gnd and n not in capped and active[n]}
            why = [] if nets else ["дроссели есть, но узел по ним не опознан: задайте --sw ЦЕПЬ"]
        rows = []
        for net, how in sorted(nets.items()):
            if any(n == net for _, n in self.b.unfilled):
                why.append(f"{net}: полигон без сохранённой заливки")
                continue
            by = self._copper(net)
            pts = [p.p for p in self.b.pads[net]] + [e for s in self.b.segs[net] for e in (s.a, s.b)]
            rows.append({"net": net, "how": how, "area_mm2": r2(sum(by.values())),
                         "by_layer": {k: r2(v) for k, v in by.items() if v > 0}, "vias": len(self.b.vias[net]),
                         "x": r2(sum(p[0] for p in pts) / len(pts)), "y": r2(sum(p[1] for p in pts) / len(pts))})
        rows.sort(key=lambda r: -r["area_mm2"])
        return self.result(rows, why, partial=bool(why))

    def _copper(self, net):
        """Площадь объединённой меди цепи по слоям, мм2 (наложения дорожек и площадок не двоятся)."""
        pn, b = self.b.pn, self.b.b
        items = [t for t in b.GetTracks() if t.GetNetname() == net]
        items += [p for fp in b.GetFootprints() for p in fp.Pads() if p.GetNetname() == net]
        zones = [z for z in b.Zones() if z.GetNetname() == net and not z.GetIsRuleArea()]
        out = {}
        for name in self.b.layers:
            i, poly = self.b.lid[name], pn.SHAPE_POLY_SET()
            for it in items:
                if it.IsOnLayer(i):
                    it.TransformShapeToPolygon(poly, i, 0, 5000, pn.ERROR_INSIDE)
            for z in zones:
                if z.IsOnLayer(i) and z.HasFilledPolysForLayer(i):
                    poly.Append(z.GetFilledPolysList(i))
            poly.Simplify()
            out[name] = poly.Area() / 1e12
        return out

    # ---- защита и фильтры
    def kind(self, part, net):
        """Роль элемента на цепи net: "защита", "защита?", "фильтр C", "фильтр L", "резистор", "предохранитель", None.

        "защита?" - диод с цепи на землю, номинал которого не похож на TVS: тип проверяет человек.
        """
        ref, others = part.ref.upper(), part.nets() - {net}
        text = f"{part.value} {part.fpname}"
        grounded = bool(others & self.gnd)
        if re.match(r"^(TVS|RV|VR|ESD)\d", ref) or (re.search(PROT_RE, text, re.I) and re.match(r"^(D|VD|ZD|U|Z|DA|IC)\d", ref)):
            return "защита" if grounded else None
        if re.match(r"^(D|VD|ZD|Z)\d", ref):
            return "защита?" if grounded and "LED" not in text.upper() else None
        if re.match(r"^C\d", ref):
            return "фильтр C" if grounded else None
        if re.match(r"^(FB|L|FL)\d", ref):
            return "фильтр L" if others - self.gnd else None
        if re.match(r"^F\d", ref):
            return "предохранитель" if others else None
        if re.match(r"^R\d", ref) and len(part.pads) == 2 and others and not grounded and not others & self.supply:
            return "резистор"
        return None

    def conn(self):
        """Вывод разъёма -> ближайшие по меди защита/фильтр и микросхема на той же цепи."""
        if not self.gnd:
            return self.result([], ["не найдена цепь земли: задайте --gnd ИМЯ"])
        on_net = defaultdict(list)
        for part in self.live:
            for p in part.pads:
                if p.net:
                    on_net[p.net].append((part, p))
        rows, lost = [], 0
        for part in self.live:
            if not re.match(self.o.conn, part.ref, re.I):
                continue
            for pin in part.pads:
                if not pin.net or pin.net in self.gnd:
                    continue
                if all(o is part for o, _ in on_net[pin.net]):
                    continue  # свободный вывод или лепестки крепления: цепь не уходит с разъёма
                row = {"pin": f"{part.ref}.{pin.num}", "net": pin.net, "x": r2(pin.p[0]), "y": r2(pin.p[1]),
                       "first": None, "kind": None, "first_mm": None, "first_path_mm": None, "first_vias": None,
                       "prot": None, "prot_mm": None, "prot_path_mm": None, "prot_vias": None, "behind": "",
                       "ic": None, "ic_path_mm": None}
                found, ics = [], []
                for other, pad in on_net[pin.net]:
                    if other is part:
                        continue
                    k = self.kind(other, pin.net)
                    if not k and not re.match(self.o.ic, other.ref, re.I):
                        continue
                    w = self.graph(pin.net).path(pin, pad)
                    # Без пути по меди сравнивать нечем: берём расстояние по прямой и помечаем.
                    item = (w[0] if w else 1e6 + math.dist(pin.p, pad.p), other, pad, k, w)
                    (found if k else ics).append(item)
                if found:
                    _, o, pad, k, w = min(found, key=lambda t: t[0])
                    row.update(first=o.ref, kind=k, first_mm=r2(math.dist(pin.p, pad.p)),
                               first_path_mm=r2(w[0]) if w else None, first_vias=w[1] if w else None)
                    lost += w is None
                    prot = [t for t in found if t[3].startswith("защита")]
                    if prot:
                        # Опознанная защита важнее диода неизвестного типа, у того в столбце знак "?".
                        t = min(prot, key=lambda t: (t[3] != "защита", t[0]))
                        row.update(prot=t[1].ref + t[3][len("защита"):], prot_mm=r2(math.dist(pin.p, t[2].p)),
                                   prot_path_mm=r2(t[4][0]) if t[4] else None, prot_vias=t[4][1] if t[4] else None)
                        lost += t[4] is None and w is not None
                    elif k in ("фильтр L", "резистор", "предохранитель"):
                        # Защита часто стоит за предохранителем или ферритом - смотрим на одну цепь дальше.
                        nxt = [q.ref for n in o.nets() - {pin.net} - self.gnd for q, _ in on_net[n]
                               if (self.kind(q, n) or "").startswith("защита")]
                        row["behind"] = ", ".join(sorted(set(nxt))[:3])
                if ics:
                    t = min(ics, key=lambda t: t[0])
                    row.update(ic=t[1].ref, ic_path_mm=r2(t[4][0]) if t[4] else None)
                rows.append(row)
        rows.sort(key=lambda r: -(1e9 if r["first_mm"] is None else r["first_mm"]))
        why = [] if rows else [f"не найдено разъёмов {self.o.conn} с разведёнными цепями: задайте --conn"]
        if lost:
            why.append(f"путь по меди не найден у {lost} выводов (недоразведено или заливка не сохранена)")
        return self.result(rows, why, ["какие разъёмы внешние (кабель наружу), скрипт не знает: отберите --conn"],
                           partial=bool(lost))

    def tvs(self):
        """Защитные элементы: расстояние от земляной площадки до переходной и число переходных рядом."""
        if not self.gnd:
            return self.result([], ["не найдена цепь земли: задайте --gnd ИМЯ"])
        rows, loose, rad = [], [], self.o.tvs_radius
        for part in self.live:
            kinds = {self.kind(part, n) for n in part.nets() - self.gnd}
            k = next((v for v in ("защита", "защита?") if v in kinds), None)
            if not k:
                continue
            for g in (p for p in part.pads if p.net in self.gnd):
                near = [d for d, _ in self.graph(g.net).exits(g, rad) if d <= rad]
                d, note, ok = self.ground_drop(g)
                if not ok:
                    loose.append(f"{part.ref}.{g.num}")
                idx = [self.b.fills[name] for name in g.layers]
                probe = [g.p] + [q for poly in g.poly.values() for q in poly]
                fill = any(ix.net_of[i] == g.net for ix in idx for q in probe for i in ix.at(*q))
                rows.append({"part": part.ref, "value": part.value, "kind": k, "pad": g.num, "net": g.net,
                             "x": r2(g.p[0]), "y": r2(g.p[1]), "via_mm": r2(d), f"vias_in_{rad:g}mm": len(near),
                             "pad_in_fill": fill, "note": note})
        rows.sort(key=lambda r: -(1e9 if r["via_mm"] is None else r["via_mm"]))
        if not rows:
            return self.result([], ["защитных элементов с выводом на землю не найдено: либо их нет, либо "
                                    "номинал не распознан - сверьте со схемой"])
        return self.result(rows, self._loose(loose), partial=bool(loose))

    # ---- опорный слой
    def planes(self):
        """Выбирает опорный слой для каждого слоя меди: соседний, с наибольшей близостью к плоскости земли.

        Возвращает ({слой: описание опоры или None}, причины). Опора - соседний слой, где заливка
        земли занимает не меньше --plane-min площади платы; если земли нет - заливка питания.
        Из двух соседей берётся тот, до которого тоньше диэлектрик (если стек описан), иначе
        с большей заливкой.
        """
        b, ref = self.b, {}
        if b.zone_count and len(b.unfilled) == b.zone_count:
            return {}, ["полигоны есть, но заливка в файле не сохранена: в KiCad нажать B и сохранить"]
        if not b.area:
            return {}, ["контур платы (Edge.Cuts) не замкнут: долю заливки не посчитать"]
        for i, name in enumerate(b.layers):
            cand = []
            for j in (i - 1, i + 1):
                if not 0 <= j < len(b.layers):
                    continue
                other = b.layers[j]
                g = sum(a for (l, n), a in b.fill_area.items() if l == other and n in self.gnd) / b.area
                s = sum(a for (l, n), a in b.fill_area.items() if l == other and n in self.supply) / b.area
                key = (b.std[b.layers[min(i, j)]], b.std[b.layers[max(i, j)]])
                h = b.stackup.get(key)
                if g >= self.o.plane_min or g + s >= self.o.plane_min:
                    cand.append((g < self.o.plane_min, h if h else 0, -g - s, other, g, s, h))
            if cand:
                c = min(cand)
                ref[name] = {"ref": c[3], "gnd_share": round(c[4], 2), "supply_share": round(c[5], 2),
                             "h_mm": c[6], "kind": "питание" if c[0] else "земля"}
            else:
                ref[name] = None
        return ref, []

    def unfilled_planes(self):
        """Причина "не проверено", если часть полигонов земли или питания без заливки; иначе []."""
        holes = sorted({f"{l}: {n}" for l, n in self.b.unfilled if n in self.gnd | self.supply})
        return ["плоскости без сохранённой заливки, опора выбрана без них: " + ", ".join(holes[:6])] if holes else []

    def signal_nets(self, where):
        """Цепи из словаря where, для которых важен обратный ток: всё, кроме земли, питания и безымянных."""
        return [n for n in where if n and n not in self.gnd and n not in self.supply
                and not n.startswith("unconnected-")]

    def gaps(self):
        """Дорожки сигналов над местами без меди опорного слоя.

        gap_mm - длина дорожки над разрывом; detour_mm - обход разрыва по меди опоры. Отверстие
        вокруг чужой переходной даёт обход почти вровень с разрывом, щель - в разы длиннее.
        """
        ref, why = self.planes()
        if why:
            return self.result([], why)
        if not any(ref.values()):
            return self.result([], [f"нет опорного слоя: нигде заливка земли или питания не занимает "
                                    f"{self.o.plane_min:.0%} соседнего слоя (--plane-min)"])
        plane_nets = self.gnd | self.supply
        rows, blind, step, total = [], defaultdict(float), 0.05, 0.0
        for net in self.signal_nets(self.b.segs):
            # Свои переходные и сквозные выводы: центр, радиус с вырезом, контур меди и его припуск.
            # Вырез повторяет форму площадки: круг вокруг квадратной задел бы вырез соседнего вывода.
            own = [(v.p, v.r + 0.5, [v.p], v.r) for v in self.b.vias[net]]
            own += [(p.p, p.r + 0.5, hull([q for c in p.poly.values() for q in c]), 0.0)
                    for p in self.b.pads[net] if p.pth and p.poly]
            whole = {}  # слой опоры -> свои вырезы, вокруг которых опора сплошная: щель к ним не подходит
            pieces = defaultdict(list)
            for s in self.b.segs[net]:
                info = ref[s.layer]
                if not info:
                    blind[s.layer] += s.length
                    continue
                total += s.length
                idx = self.b.fills[info["ref"]]
                if info["ref"] not in whole:
                    # Берётся наименьшее сплошное кольцо меди: вырез соседа за перемычкой ему не мешает.
                    whole[info["ref"]] = [(c, r + 0.1, pts, t) for c, r, pts, r0 in own for t in [next((
                        r0 + 0.05 * k for k in range(1, 13)
                        if self._ringed(idx, pts, r0 + 0.05 * k, plane_nets)), None)] if t]
                n = max(1, math.ceil(s.length / step))
                run = None
                for i in range(n + 1):
                    q = (s.a[0] + (s.b[0] - s.a[0]) * i / n, s.a[1] + (s.b[1] - s.a[1]) * i / n)
                    nets = {idx.net_of[k] for k in idx.near(*q)} & plane_nets
                    # Вырез опоры вокруг своей же переходной или сквозного вывода неизбежен - не разрыв.
                    # Но если он слился со щелью или соседними вырезами, место меряется как обычное.
                    hole = not nets and not any(math.dist(q, c) <= r and hull_dist(pts, q) <= t
                                                for c, r, pts, t in whole[info["ref"]])
                    if hole:
                        run = run or [q, q, i == 0, False]
                        run[1] = q
                        run[3] = i == n
                    elif run:
                        pieces[s.layer].append(run)
                        run = None
                if run:
                    pieces[s.layer].append(run)
            for layer, runs in pieces.items():
                for group in join_runs(runs):
                    length = sum(math.dist(r[0], r[1]) + (not r[2]) * step / 2 + (not r[3]) * step / 2 for r in group)
                    rows.append(self._gap_row(net, layer, ref[layer]["ref"], group, length, plane_nets, own))
        rows.sort(key=lambda r: (not r["fast"], -r["gap_mm"]))
        for r in rows[:self.o.max_detour]:
            self._detour(r)
        for r in rows[self.o.max_detour:]:
            r["detour_note"] = "обход не считался (--max-detour)"
        found, late = len(rows), max(0, len(rows) - self.o.max_detour)
        # Ширина разрыва сама по себе не отличает щель от отверстия: щель 0,2 мм во всю плату хуже
        # выреза 1 мм под переходной. Поэтому короткий разрыв скрывается, только если и обход короткий.
        # Под заданным пределом не скрывается ничего: иначе нарушение пропало бы до сравнения.
        rows = [r for r in rows if {"gap_mm", "detour_mm"} & set(self.o.limit)
                or r["gap_mm"] >= self.o.min_gap or r["detour_mm"] is None
                or r["detour_mm"] >= self.o.min_detour]
        small = found - len(rows)
        for r in rows:
            r.pop("_ends", None)
        # Быстрые цепи первыми, дальше по длине обхода: неизвестный обход (нет пути) - хуже всего.
        rows.sort(key=lambda r: (not r["fast"], -(1e9 if r["detour_mm"] is None else r["detour_mm"]), -r["gap_mm"]))
        why = [f"слой {k}: соседней плоскости нет, не проверено {v:.0f} мм дорожек" for k, v in blind.items()]
        why += self.unfilled_planes()
        if late:
            why.append(f"обход не посчитан для {late} разрывов из {found}: увеличьте --max-detour")
        notes = [f"опора: {k} -> " + (f"{v['ref']} ({v['kind']}, земля {v['gnd_share']:.0%}, питание "
                 f"{v['supply_share']:.0%}, диэлектрик {v['h_mm'] if v['h_mm'] else '?'} мм)" if v else "нет")
                 for k, v in ref.items()]
        notes.append(f"проверено {total:.0f} мм дорожек; мелких разрывов (короче {self.o.min_gap} мм и с обходом короче {self.o.min_detour} мм) скрыто: {small}")
        if not total:
            return self.result([], why or ["нет сигнальных дорожек над опорным слоем"], notes)
        res = self.result(rows, why, notes, partial=bool(why))
        if not rows:  # разрывов нет - это результат, а не отсутствие проверки
            res["status"] = "частично" if why else "измерено"
        return res

    @staticmethod
    def _ringed(idx, pts, t, nets):
        """Есть ли медь цепей nets по всей линии в t мм от контура pts (шаг 0,05 мм - уже любой щели)."""
        return all({idx.net_of[k] for k in idx.near(*q)} & nets for q in outline(pts, t))

    def _gap_row(self, net, layer, refl, group, length, plane_nets, own):
        """Строка таблицы для одного разрыва; сети опоры по краям берутся в шаге от его концов.

        own - вырезы своих переходных [(центр, радиус, ...)]. Из меди вокруг конца берётся самая дальняя
        от другого конца: иначе у разрыва уже шага замера или у переходной посреди щели обе точки
        легли бы на один берег, и обход вышел бы нулевым.
        """
        mid = group[len(group) // 2]
        idx, out, ends = self.b.fills[refl], [], open_ends(group)
        for e in ends:
            away = out[0][0] if len(ends) == 2 and out else max(ends, key=lambda p: math.dist(p, e))
            # Медь рядом с концом ищем кольцами: у своей переходной её край отстоит на вырез опоры.
            found, last = [], 10
            for ring in range(1, 11):
                if ring > last:
                    break
                for k in range(16):
                    q = (e[0] + ring * 0.15 * math.cos(k * math.pi / 8), e[1] + ring * 0.15 * math.sin(k * math.pi / 8))
                    nets = {idx.net_of[i] for i in idx.near(*q)} & plane_nets
                    if nets:
                        found.append((q, sorted(nets)[0]))
                if found and last == 10:
                    # Переходная редко стоит ровно по оси щели: второй берег бывает чуть дальше первого.
                    last = ring + (2 if any(math.dist(e, c) <= r for c, r, *_ in own) else 0)
            if found:
                out.append(max(found, key=lambda f: math.dist(f[0], away)))
        return {"net": net, "fast": net in self.fast, "layer": layer, "ref": refl, "gap_mm": r2(length),
                "detour_mm": None, "detour_note": "", "x": r2((mid[0][0] + mid[1][0]) / 2),
                "y": r2((mid[0][1] + mid[1][1]) / 2), "ref_nets": sorted({n for _, n in out}), "_ends": out}

    def _detour(self, row):
        """Дописывает в строку длину обхода разрыва; поясняет, если посчитать её нельзя."""
        ends = row["_ends"]
        if len(ends) < 2:
            row["detour_note"] = "опоры нет до конца дорожки"
            return
        if len(ends) > 2:  # дорожка ветвится над разрывом: берём два самых удалённых конца
            ends = max(((p, q) for p in ends for q in ends), key=lambda t: math.dist(t[0][0], t[1][0]))
            row["detour_note"] = "ветвится"
        (a, na), (b, nb) = ends
        if na != nb:
            row["detour_note"] = f"по краям разные цепи опоры: {na} / {nb}"
            return
        idx, rows = self.b.fills[row["ref"]], {}

        def covered(x, y):
            """Есть ли под точкой медь опоры цепи na; отрезки строки отобраны по цепи один раз."""
            y = round(y, 2)
            if y not in rows:
                rows[y] = [(p, q) for p, q, k in idx.spans(y) if idx.net_of[k] == na]
            return any(p <= x < q for p, q in rows[y])

        d = detour(covered, a, b, self.o.window)
        # Грубая сетка не находит перемычку уже ~0,35 мм между вырезами: обход до 12 мм ищется ещё раз мелкой.
        # Путь длиной d не отходит от середины дальше d / 2. Короткий обход ни на что не влияет - не уточняется.
        if (idx.at(*a) & idx.at(*b) if d is None else
                d >= min(self.o.min_detour, self.o.limit.get("detour_mm", math.inf))):
            fine = detour(covered, a, b, min(6, self.o.window, (d or math.inf) / 2) + 0.1, 0.1)
            d = min((v for v in (d, fine) if v is not None), default=None)
        row["detour_mm"] = r2(d)
        if d is None:
            # Разные куски одной цепи на слое - ток перейдёт только через другой слой по переходным.
            split = not idx.at(*a) & idx.at(*b)
            row["detour_note"] = ("по краям разные острова опоры" if split else
                                  f"обхода нет в окне ±{self.o.window:g} мм")

    def _plane_nets_at(self, layer, p, reach=3.0):
        """Цепи ближайшей к точке p меди опоры на слое layer, кольцами до reach мм; пусто - не нашлось."""
        idx, all_nets = self.b.fills[layer], self.gnd | self.supply
        for i in range(int(reach / 0.15) + 1):
            nets = {idx.net_of[j] for k in range(16 if i else 1)
                    for j in idx.at(p[0] + 0.15 * i * math.cos(k * math.pi / 8), p[1] + 0.15 * i * math.sin(k * math.pi / 8))}
            if nets & all_nets:
                return nets & all_nets
        return set()

    def stitch(self):
        """Переходные сигналов со сменой опорного слоя -> ближайшая переходная, сшивающая опоры."""
        ref, why = self.planes()
        if why:
            return self.result([], why)
        if not any(ref.values()):
            return self.result([], ["нет опорного слоя (--plane-min)"])
        # Сшивает только та земля, которая касается заливки: слои касания у каждой переходной и вывода.
        ground = [(o.p, self.graph(n).plane_layers(o), n) for n in self.gnd
                  for o in self.b.vias[n] + [p for p in self.b.pads[n] if p.pth]]
        rows, same, blind, lost = [], 0, 0, 0
        for net in self.signal_nets(self.b.vias):
            for v in self.b.vias[net]:
                used = {s.layer for s in self.b.segs[net] if s.layer in v.layers
                        and seg_point(*s.a, *s.b, *v.p)[0] <= v.r}
                # Слой занят и тогда, когда переходная стоит в площадке или в полигоне своей цепи.
                used |= {l for p in self.b.pads[net] for l, poly in p.poly.items() if l in v.layers and in_poly(poly, *v.p)}
                used |= {l for l in v.layers if any(self.b.fills[l].net_of[k] == net for k in self.b.fills[l].at(*v.p))}
                if len(used) < 2:
                    continue
                if any(ref[l] is None for l in used):
                    blind += 1
                    continue
                refs = {ref[l]["ref"] for l in used}
                if len(refs) == 1:
                    same += 1  # обратный ток остаётся на том же слое, сшивать нечего
                    continue
                row = {"net": net, "fast": net in self.fast, "x": r2(v.p[0]), "y": r2(v.p[1]),
                       "layers": " -> ".join(l for l in self.b.layers if l in used),
                       "refs": " / ".join(l for l in self.b.layers if l in refs), "via_mm": None, "note": ""}
                if any(ref[l]["kind"] != "земля" for l in used):
                    row["note"] = "одна из опор - питание: нужен конденсатор, переходной нет"
                else:
                    # Одна переходная соединяет опоры, только если у переходной сигнала они одной цепи.
                    at = {l: self._plane_nets_at(l, v.p) for l in refs}
                    common = set.intersection(*at.values()) & self.gnd
                    if not common:
                        lost += not all(at.values())
                        row["note"] = "опоры - разные цепи: " + " / ".join(
                            f"{l} {'+'.join(sorted(at[l])) or '?'}" for l in self.b.layers if l in at)
                    else:
                        ds = [math.dist(v.p, p) for p, ls, n in ground if refs <= ls and n in common]
                        row["via_mm"] = r2(min(ds)) if ds else None
                        row["note"] = "" if ds else "нет переходной этой земли между слоями"
                rows.append(row)
        rows.sort(key=lambda r: (not r["fast"], -(1e9 if r["via_mm"] is None else r["via_mm"])))
        why = [f"у {blind} переходных нет опоры на одном из слоёв"] if blind else []
        why += [f"у {lost} переходных рядом не найдена медь опоры"] if lost else []
        why += self.unfilled_planes()
        notes = [f"переходных без смены опорного слоя: {same}"]
        res = self.result(rows, why, notes, partial=bool(why))
        if not rows and not why:
            res["status"] = "измерено"
        return res

    def edge(self):
        """Быстрые цепи: зазор от края дорожки до контура платы (и вырезов в ней), мм."""
        if not self.b.outline:
            return self.result([], ["контур платы (Edge.Cuts) не замкнут"])
        if not self.fast:
            return self.result([], ["быстрых цепей по именам не найдено: задайте --fast 'РЕГУЛЯРКА'"])
        sides = [(c[i - 1], c[i]) for c in self.b.outline for i in range(len(c)) if c[i - 1] != c[i]]
        rows, band = [], self.o.edge_band
        for net in sorted(self.fast):
            best, near = None, 0.0
            for s in self.b.segs[net]:
                n = max(1, math.ceil(s.length / 0.5))
                pts = [(s.a[0] + (s.b[0] - s.a[0]) * i / n, s.a[1] + (s.b[1] - s.a[1]) * i / n) for i in range(n + 1)]
                for p, q in zip(pts, pts[1:]):
                    d = min(seg_seg(p, q, *e) for e in sides) - s.w / 2
                    near += math.dist(p, q) if d < band else 0.0
                    if best is None or d < best[0]:
                        best = (d, p, s.layer)
            if best:
                rows.append({"net": net, "edge_mm": r2(best[0]), f"len_within_{band:g}mm": r2(near),
                             "layer": best[2], "x": r2(best[1][0]), "y": r2(best[1][1])})
        rows.sort(key=lambda r: r["edge_mm"])
        return self.result(rows, [] if rows else ["у быстрых цепей нет дорожек"])


def join_runs(runs, tol=0.02):
    """Склеивает куски разрыва, которые переходят с одного участка дорожки на следующий.

    runs - [начало, конец, упёрся_в_начало_участка, упёрся_в_конец_участка]. Соединяются только
    куски, дошедшие до конца своего участка, при совпадении концов (tol мм). Возвращает группы.
    """
    parent = list(range(len(runs)))

    def find(i):
        """Корень группы (с укорочением пути)."""
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    tips = defaultdict(list)
    for i, r in enumerate(runs):
        for p, open_ in ((r[0], r[2]), (r[1], r[3])):
            if open_:
                tips[(round(p[0] / tol), round(p[1] / tol))].append(i)
    for group in tips.values():
        for i in group[1:]:
            parent[find(i)] = find(group[0])
    out = defaultdict(list)
    for i, r in enumerate(runs):
        out[find(i)].append(r)
    return list(out.values())


def open_ends(group, tol=0.02):
    """Концы цепочки кусков разрыва: точки, которых нет у других кусков той же группы.

    У куска короче шага замера начало и конец совпадают - такая точка возвращается дважды,
    чтобы медь искалась с двух сторон.
    """
    tips = [p for r in group for p in (r[0], r[1])]
    if len(group) == 1:
        return tips
    return [p for i, p in enumerate(tips)
            if not any(j // 2 != i // 2 and math.dist(p, q) <= tol for j, q in enumerate(tips))]


# ---------------------------------------------------------------- вывод и запуск

TITLES = {"caps": "Выводы питания и развязка", "sw": "Коммутационные узлы", "conn": "Разъёмы: первая защита или фильтр",
          "tvs": "Земля защитных элементов", "gaps": "Дорожки над разрывами опоры", "stitch": "Смена слоя и сшивка земли",
          "edge": "Быстрые цепи у края"}


def table(rows, limit):
    """Печатает строки таблицей (не больше limit; 0 - все). Пустые значения показаны прочерком."""
    cols = list(rows[0])
    show = rows[:limit] if limit else rows
    text = [[("-" if r.get(c) in (None, "", []) else
              ", ".join(f"{k} {v}" for k, v in r[c].items()) if isinstance(r[c], dict) else
              "/".join(r[c]) if isinstance(r[c], list) else
              ("да" if r[c] else "нет") if isinstance(r[c], bool) else str(r[c])) for c in cols] for r in show]
    width = [max(len(c), *(len(t[i]) for t in text)) for i, c in enumerate(cols)]
    for line in [cols] + text:
        print("  " + "  ".join(v.ljust(w) for v, w in zip(line, width)).rstrip())
    if len(show) < len(rows):
        print(f"  ... ещё {len(rows) - len(show)} строк (--top 0 или --json)")


def check_limits(report, limits):
    """Сравнивает строки с пределами пользователя. Возвращает (нарушения, непроверяемые).

    Строка без измеренного значения под пределом не считается выдержавшей его.
    """
    bad, unknown = [], []
    for key, lim in limits.items():
        sec, col, way = LIMITS[key]
        if sec not in report:
            unknown.append(f"{key}: раздел {sec} не запрошен")
            continue
        if not report[sec]["rows"] and report[sec]["status"] != "измерено":
            unknown.append(f"{key}: в разделе {sec} ничего не измерено")
        for r in report[sec]["rows"]:
            who = r.get("pin") or r.get("part") or r.get("net")
            v = r[col]
            if v is None:
                unknown.append(f"{key}: {who} - значения нет")
            elif (v > lim) if way == "max" else (v < lim):
                bad.append(f"{key}: {who} = {v} ({'больше' if way == 'max' else 'меньше'} {lim:g}) в точке {r['x']}; {r['y']}")
            elif col.startswith("prot") and r["prot"].endswith("?"):
                unknown.append(f"{key}: {who} - {r['prot'][:-1]} не опознан как защита, проверьте тип")
    return bad, unknown


def finite(text):
    """Число из ключа командной строки; nan и inf - ошибка: с ними любое сравнение выглядит выдержанным."""
    v = float(text)
    if not math.isfinite(v):
        raise ValueError(text)
    return v


def parse(argv):
    """Разбирает ключи командной строки; при ошибке argparse завершает программу с кодом 2."""
    ap = argparse.ArgumentParser(description="Замеры платы KiCad для ЭМС (только чтение)")
    ap.add_argument("board")
    ap.add_argument("--only", default=",".join(SECTIONS), help="разделы через запятую: " + ", ".join(SECTIONS))
    ap.add_argument("--json", help="записать полный отчёт с координатами в этот файл")
    ap.add_argument("--top", type=int, default=15, help="строк таблицы на раздел, 0 - все")
    ap.add_argument("--gnd", help="цепи земли через запятую (по умолчанию - по именам)")
    ap.add_argument("--sw", help="коммутационные узлы через запятую (по умолчанию - догадка по дросселям)")
    ap.add_argument("--fast", help="регулярное выражение имён быстрых цепей")
    ap.add_argument("--ic", default=IC_RE, help="регулярное выражение обозначений микросхем")
    ap.add_argument("--conn", default=CONN_RE, help="регулярное выражение обозначений разъёмов")
    ap.add_argument("--plane-min", type=finite, default=0.4, help="доля площади платы, с которой слой считается опорным")
    ap.add_argument("--min-gap", type=finite, default=1.0, help="разрыв короче этого, мм, скрывается, если короток и обход")
    ap.add_argument("--min-detour", type=finite, default=2.0, help="обход короче этого, мм, считается коротким")
    ap.add_argument("--window", type=finite, default=20.0, help="окно поиска обхода разрыва, мм")
    ap.add_argument("--max-detour", type=int, default=400, help="для скольких самых длинных разрывов считать обход")
    ap.add_argument("--tvs-radius", type=finite, default=2.0, help="радиус подсчёта переходных у защиты, мм")
    ap.add_argument("--edge-band", type=finite, default=2.3, help="полоса у края для длины дорожки, мм")
    ap.add_argument("--limit", action="append", default=[], metavar="КЛЮЧ=ЧИСЛО", help="предел: " + ", ".join(LIMITS))
    opt = ap.parse_args(argv)
    opt.only = [s.strip() for s in opt.only.split(",") if s.strip()]
    for s in opt.only:
        if s not in SECTIONS:
            ap.error(f"нет раздела {s}")
    lim = {}
    for item in opt.limit:
        k, _, v = item.partition("=")
        try:
            lim[k] = finite(v)
        except ValueError:
            ap.error(f"предел {item}: нужно КЛЮЧ=ЧИСЛО")
        if k not in LIMITS:
            ap.error(f"нет предела {k}")
    opt.limit = lim
    for name in ("ic", "conn", "fast"):
        try:
            re.compile(getattr(opt, name) or "")
        except re.error as e:
            ap.error(f"--{name}: {e}")
    return opt


def main(argv=None):
    """Читает плату, печатает таблицы, по --json ПИШЕТ отчёт. Возвращает код выхода 0, 1 или 2."""
    opt = parse(argv)
    try:
        brd = Board(opt.board)
    except ImportError:
        print("НЕ ПРОВЕРЕНО: нет модуля pcbnew или wx. Запускайте Python из папки bin KiCad.")
        return 2
    except (OSError, RuntimeError) as e:
        print(f"НЕ ПРОВЕРЕНО: {e}")
        return 2
    m = Meter(brd, opt)
    head = {"board": os.path.basename(opt.board), "layers": brd.layers, "ground": sorted(m.gnd),
            "supply": sorted(m.supply), "fast": sorted(m.fast), "stackup_mm": {f"{a}-{b}": h for (a, b), h in brd.stackup.items()},
            "unfilled_zones": [f"{l}: {n or 'без цепи'}" for l, n in brd.unfilled], "pin_types": m.types_known,
            "dnp_skipped": [p.ref for p in brd.parts if p.dnp]}
    print(f"Плата {head['board']}: слоёв меди {len(brd.layers)}, элементов {len(brd.parts)}")
    for label, key in (("земля", "ground"), ("питание", "supply"), ("быстрые", "fast")):
        v = head[key]
        print(f"  {label}: {', '.join(v[:12]) or 'не найдено'}{f' ... всего {len(v)}' if len(v) > 12 else ''}")
    if brd.unfilled:
        print(f"  полигонов без сохранённой заливки: {len(brd.unfilled)} из {brd.zone_count}")
    for t in brd.messages:
        print(f"  KiCad: {t}")
    report = {s: getattr(m, s)() for s in opt.only}
    for s, res in report.items():
        print(f"\n== {s}: {TITLES[s]} - {res['status']}")
        for t in res["reasons"]:
            print(f"  ! {t}")
        for t in res["notes"]:
            print(f"  . {t}")
        if res["rows"]:
            table(res["rows"], opt.top)
        elif res["status"] == "измерено":
            print("  таких мест не найдено")
    bad, unknown = check_limits(report, opt.limit)
    open_ = [s for s, r in report.items() if r["status"] in ("не проверено", "частично")]
    code = 1 if bad else 2 if open_ or unknown else 0
    print()
    for t in bad:
        print(f"ПРЕДЕЛ ПРЕВЫШЕН  {t}")
    for t in unknown[:20]:
        print(f"ПРЕДЕЛ НЕ ПРОВЕРЕН  {t}")
    if not opt.limit:
        print("Пределы не заданы: это замеры, а не заключение.")
    if open_:
        print("Не проверено полностью: " + ", ".join(open_))
    print(f"Код выхода {code}")
    if opt.json:
        with open(opt.json, "w", encoding="utf-8") as f:
            json.dump({**head, "sections": report, "limits": opt.limit, "violations": bad,
                       "limits_unknown": unknown, "exit_code": code}, f, ensure_ascii=False, indent=1)
    return code


if __name__ == "__main__":
    sys.exit(main())
