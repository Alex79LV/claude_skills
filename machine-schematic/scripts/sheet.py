"""Листы схем станка кодом: электрическая (E), пневматическая (P), кинематическая (K). Только стандартный Python.

ПИШЕТ в папку save(): sheet_NN.svg, scheme.html (все листы, печать в PDF из браузера), wires.csv, parts.csv, check.txt.
Единицы — мм листа A3 (420 × 297), y вниз. Выводы символов стоят на сетке G = 5 мм, провод — ломаная из прямых углов.

    d = Doc('Станок 1', 'СХ-001'); s = d.sheet('Клапаны головы 1')
    q = s.sym('box', 60, 60, '-A1', 'Модуль выходов', pins=[('Y0.0', 'b', 10)], w=60, h=20)
    y = s.sym('valve_coil', 70, 150, '-Q1', 'Юстировка')
    s.wire(q['Y0.0'], y['1'], n='101'); s.wire(y['2'], (70, 200), n='0V'); s.ref(70, 200, '0V', 'd')
    errors = d.save('out')

Неизвестное (номер провода, автомат, сечение) — '?' в тексте или n='?': печатается красным и попадает в список «снять со станка».
Символы нарисованы по виду заводских схем; платные стандарты (IEC 60617, ISO 1219-1, ГОСТ 2.770) построчно не сверялись.
"""
import csv
import html
import os

G, W, H = 5, 420, 297                       # сетка выводов; лист A3
L, T, R, B = 10, 10, 410, 262               # рабочее поле: слева, сверху, справа, снизу (ниже — основная надпись)
COLS, ROWS = 10, 6                          # колонки 1…10 и ряды A…F — для ссылок «/лист.колонка»
THIN, MID, THICK = .18, .35, .7             # толщины линий: s/3…s/2, обычная, основная (валы, силовые цепи)


# ------------------------------------------------------------------ символы
class Shape:
    """Рисунок символа в своих координатах: фигуры, выводы {имя: (x, y)}, рамка для проверок наложения."""

    def __init__(self):
        self.a, self.pins, self.box, self.main = [], {}, [0, 0, 0, 0], True
        self.body = None                    # корпус без выводов — по нему провод идти не должен; None — вся рамка

    def _g(self, *p):
        """Расширить рамку точками."""
        for x, y in p:
            b = self.box
            self.box = [min(b[0], x), min(b[1], y), max(b[2], x), max(b[3], y)]

    def l(self, *p, w=MID, dash='', fill='none', close=False):
        """Ломаная по точкам (x, y); dash — штрих."""
        self._g(*p)
        d = 'M' + 'L'.join(f'{x:g} {y:g}' for x, y in p) + ('Z' if close else '')
        self.a.append(f'<path d="{d}" fill="{fill}" stroke="#000" stroke-width="{w}"' + (f' stroke-dasharray="{dash}"' if dash else '') + '/>')

    def r(self, x, y, w, h, sw=MID, fill='none', dash=''):
        """Прямоугольник."""
        self.l((x, y), (x + w, y), (x + w, y + h), (x, y + h), w=sw, fill=fill, close=True, dash=dash)

    def c(self, x, y, r, sw=MID, fill='#fff'):
        """Окружность."""
        self._g((x - r, y - r), (x + r, y + r))
        self.a.append(f'<circle cx="{x:g}" cy="{y:g}" r="{r:g}" fill="{fill}" stroke="#000" stroke-width="{sw}"/>')

    def t(self, x, y, s, z=2.2, a='middle'):
        """Надпись внутри символа."""
        self.a.append(f'<text x="{x:g}" y="{y:g}" font-size="{z}" text-anchor="{a}">{html.escape(str(s))}</text>')

    def arrow(self, x1, y1, x2, y2, w=MID):
        """Отрезок со стрелкой на конце 2."""
        n = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** .5
        ux, uy = (x2 - x1) / n, (y2 - y1) / n
        self.l((x1, y1), (x2, y2), w=w)
        self.l((x2, y2), (x2 - 2 * ux + .8 * uy, y2 - 2 * uy - .8 * ux), (x2 - 2 * ux - .8 * uy, y2 - 2 * uy + .8 * ux), w=.1, fill='#000', close=True)

    def pin(self, name, x, y, label=True, dx=1, dy=0):
        """Вывод на сетке G; label — печатать имя рядом."""
        self.pins[str(name)] = (x, y)
        self._g((x, y))
        if label:
            self.t(x + dx, y + dy, name, 1.8, 'start')


SYM = {}


def symbol(f):
    """Зарегистрировать символ: функция f(shape, **параметры) рисует в (0, 0) — первый вывод."""
    SYM[f.__name__.rstrip('_')] = f
    return f


# --- электрика: вертикальная цепь, ток сверху вниз
def _contact(s, a, b, nc):
    """Контакт: сверху вывод a, снизу b; размыкающий пересечён чертой."""
    s.l((0, 0), (0, 5)); s.l((0, 10), (0, 15)); s.l((0, 10), (2.6 if nc else -2.6, 4.6))
    if nc:
        s.l((0, 5), (3, 5))
    s.pin(a, 0, 0, dy=2.4); s.pin(b, 0, 15, dy=-.8); s.main = False


@symbol
def no(s, a='13', b='14'):
    """Замыкающий контакт реле или контактора."""
    _contact(s, a, b, False)


@symbol
def nc(s, a='21', b='22'):
    """Размыкающий контакт."""
    _contact(s, a, b, True)


def _act(s, k):
    """Привод контакта слева: button — кнопка, estop — грибок с фиксацией, reed — магнит (геркон), prox — бесконтактный, press — давление, door — ролик."""
    x = -2
    s.l((x, 7), (-7, 7), w=THIN, dash='1 .7')
    if k in ('button', 'estop'):
        s.l((-7, 5), (-7, 9)); s.l((-7, 5), (-8, 5)); s.l((-7, 9), (-8, 9))
        if k == 'estop':
            s.l((-8, 4.5), (-9.5, 5.5), (-9.5, 8.5), (-8, 9.5), close=True, fill='#000')
    elif k == 'reed':
        s.r(-9.5, 5.5, 2.5, 3, fill='#000')
    elif k == 'prox':
        s.l((-9, 5), (-7, 7), (-9, 9), (-11, 7), close=True)
    elif k == 'press':
        s.r(-10, 5, 3, 4); s.t(-8.5, 7.8, 'p', 2.4)
    elif k == 'door':
        s.c(-8.2, 7, 1.2)


@symbol
def switch(s, act='button', nc=False, a='13', b='14'):
    """Аппарат ручной или от механизма: act — см. _act; nc — размыкающий."""
    _contact(s, a, b, nc); _act(s, act); s.main = True


@symbol
def sensor3(s, plus='BN', out='BK', minus='BU', act='prox'):
    """Датчик трёхпроводный: сверху выход, снизу плюс и минус (подпись — цвет жилы)."""
    s.r(-4, 5, 13, 10); s.l((0, 0), (0, 5)); s.l((0, 15), (0, 20)); s.l((5, 15), (5, 20))
    s.l((-1.5, 10), (.5, 8), (2.5, 10), (.5, 12), close=True); s.l((4.5, 12.5), (6.5, 8)); s.l((4.5, 7), (4.5, 8))
    s.pin(out, 0, 0, dy=2.6); s.pin(plus, 0, 20, dy=-1.6); s.pin(minus, 5, 20, dy=-1.6)


@symbol
def coil(s, a='A1', b='A2'):
    """Катушка реле или контактора: под ней печатаются ссылки на контакты."""
    s.l((0, 0), (0, 5)); s.r(-5, 5, 10, 5); s.l((0, 10), (0, 15)); s.pin(a, 0, 0, dy=2.6); s.pin(b, 0, 15, dy=-1)


@symbol
def valve_coil(s, port='14', a='1', b='2'):
    """Катушка распределителя; port — управляющий порт (14 или 12, пусто — не обозначен); a, b — имена выводов."""
    s.l((0, 0), (0, 5)); s.r(-5, 5, 10, 5); s.t(0, 8.3, port); s.l((0, 10), (0, 15))
    s.l((5, 7.5), (7, 7.5), w=THIN, dash='1 .7'); s.l((7, 5.5), (10, 9.5), (7, 9.5), (10, 5.5), close=True, fill='#000')
    s.pin(a, 0, 0, dy=2.6); s.pin(b, 0, 15, dy=-1)


@symbol
def lamp(s, a='1', b='2'):
    """Лампа сигнальная; a, b — имена выводов."""
    s.l((0, 0), (0, 4.5)); s.c(0, 7.5, 3); s.l((-2.1, 5.4), (2.1, 9.6)); s.l((2.1, 5.4), (-2.1, 9.6)); s.l((0, 10.5), (0, 15)); s.pin(a, 0, 0, dy=2.6); s.pin(b, 0, 15, dy=-1)


@symbol
def fuse(s):
    """Предохранитель."""
    s.l((0, 0), (0, 15)); s.r(-1.7, 4, 3.4, 7); s.pin('1', 0, 0, dy=2.6); s.pin('2', 0, 15, dy=-1)


@symbol
def breaker(s, poles=1, kind='breaker', step=10, first=1):
    """Автомат (breaker), контактор (contactor) или мотор-автомат (motor) на poles полюсов, шаг step мм, номера выводов с first.
    Контактор — контакты: катушка с тем же именем на другом листе (coil) получает ссылки на них."""
    for i in range(poles):
        x = i * step
        s.l((x, 0), (x, 5), w=.5); s.l((x, 10), (x - 2.6, 4.6), w=.5); s.l((x, 10), (x, 15), w=.5)
        if kind == 'contactor':
            s.l((x - .9, 5), (x - .9, 4), (x + .9, 4), (x + .9, 5))
        else:
            s.l((x - 1, 4), (x + 1, 6)); s.l((x + 1, 4), (x - 1, 6))
        s.pin(first + 2 * i, x, 0, dy=2.6); s.pin(first + 2 * i + 1, x, 15, dy=-1)
    if poles > 1:
        s.l((-1.5, 7.5), (poles * step - step - 1.5, 7.5), w=THIN, dash='1 .7')
    s.main = kind != 'contactor'


@symbol
def motor(s, label='M', sub='3~', pins=('U', 'V', 'W')):
    """Двигатель: выводы сверху, шаг 10 мм."""
    x = (len(pins) - 1) * 5
    for i, p in enumerate(pins):
        s.l((i * 10, 0), (i * 10, 5), (x + (i * 10 - x) * .45, 9), w=.5); s.pin(p, i * 10, 0, dy=2.6)
    s.c(x, 15, 8); s.t(x, 15, label, 4); s.t(x, 19, sub, 3)


@symbol
def heater(s):
    """Нагреватель (резистор)."""
    s.l((0, 0), (0, 4)); s.r(-2.5, 4, 5, 12); [s.l((-2.5, 4 + k * 3), (2.5, 4 + k * 3), w=THIN) for k in (1, 2, 3)]; s.l((0, 16), (0, 20)); s.pin('1', 0, 0, False); s.pin('2', 0, 20, False)


@symbol
def tcouple(s):
    """Термопара: выводы '+' (0, 0) и '-' (10, 0)."""
    s.l((0, 0), (0, 5), (5, 13)); s.l((10, 0), (10, 5), (5, 13), w=.7); s.c(5, 13, .9, fill='#000'); s.pin('+', 0, 0, False); s.pin('-', 10, 0, False)


@symbol
def beam(s, plus='BN', out='WH', minus='BU'):
    """Световой барьер (приёмник или датчик с отражением): сверху выход, снизу плюс и минус."""
    s.r(-4, 5, 13, 10); s.l((0, 0), (0, 5)); s.l((0, 15), (0, 20)); s.l((5, 15), (5, 20)); s.arrow(-10, 7, -4.5, 9); s.arrow(-10, 10, -4.5, 12); s.l((1, 12), (3.5, 7.5)); s.l((3.5, 7), (3.5, 6)); s.l((1, 12), (1, 13.5))
    s.pin(out, 0, 0, dy=2.6); s.pin(plus, 0, 20, dy=-1.6); s.pin(minus, 5, 20, dy=-1.6)


@symbol
def diode(s):
    """Диод, ток сверху вниз."""
    s.l((0, 0), (0, 15)); s.l((-2, 5.5), (2, 5.5), (0, 9), close=True, fill='#000'); s.l((-2, 9), (2, 9)); s.pin('1', 0, 0, False); s.pin('2', 0, 15, False)


@symbol
def term(s):
    """Клемма: провод входит сверху, выходит снизу; номер — в имени (-X1:5)."""
    s.l((0, 0), (0, 1.6)); s.c(0, 2.5, .9); s.l((0, 3.4), (0, 5)); s.pin('1', 0, 0, False); s.pin('2', 0, 5, False)


@symbol
def pe(s):
    """Защитная земля."""
    s.l((0, 0), (0, 3)); s.l((-3, 3), (3, 3)); s.l((-2, 4), (2, 4)); s.l((-1, 5), (1, 5)); s.pin('PE', 0, 0, False)


@symbol
def box(s, w=60, h=20, pins=(), title=''):
    """Модуль, привод, блок питания: рамка w × h от (0, 0). pins: [(имя, сторона t/b/l/r, отступ), …]; третьим может быть подпись."""
    s.r(0, 0, w, h)
    s.t(w / 2, h / 2 + 1, title, 3)
    for p in pins:
        name, side, off = p[:3]
        x, y = {'t': (off, 0), 'b': (off, h), 'l': (0, off), 'r': (w, off)}[side]
        s.pin(name, x, y, False)
        s.c(x, y, .7)
        dy = {'t': 4, 'b': -2.2, 'l': .8, 'r': .8}[side]
        s.t(x + {'l': 2, 'r': -2}.get(side, 0), y + dy, name, 2.2, {'l': 'start', 'r': 'end'}.get(side, 'middle'))


# --- пневматика: питание снизу, исполнительные механизмы сверху, показано исходное положение
def _spring(s, x, y, d=1):
    """Пружина длиной 5 от (x, y) в сторону d."""
    s.l(*[(x + d * i, y + (1.8 if i % 2 else -1.8)) for i in range(6)])


def _sol(s, x, y, port, d):
    """Электромагнит слева (d = -1) или справа (d = 1) от (x, y), с номером порта управления."""
    s.r(x if d > 0 else x - 7, y - 2.5, 7, 5); s.l((x if d > 0 else x - 7, y + 2.5), (x + 7 if d > 0 else x, y - 2.5), w=THIN); s.t(x + d * 3.5, y + 5, port, 2)


@symbol
def v52(s, bistable=False, act='12'):
    """Распределитель 5/2. (0, 0) — порт 4, порт 2 — (10, 0); снизу 5 (-5), 1 (5), 3 (15). Линии стоят у исходного квадрата (1→2, 4→5).
    bistable — две катушки 14 и 12, положение держится без питания; иначе справа пружина."""
    y = 15
    for x0 in (-10, -35):
        s.r(x0 + 5, 0, 25, y)
    s.l((0, 0), (0, 0)); s.arrow(5, y, 10, 0); s.arrow(0, 0, -3, y); s.l((15, y), (15, y - 3)); s.l((13.5, y - 3), (16.5, y - 3))       # исходное
    s.arrow(-20, y, -25, 0); s.arrow(-15, 0, -12, y); s.l((-28, y), (-28, y - 3)); s.l((-29.5, y - 3), (-26.5, y - 3))                  # включено 14
    _sol(s, -30, y / 2, '14', -1)
    _sol(s, 20, y / 2, '12', 1) if bistable else _spring(s, 20, y / 2)
    s.pin('4', 0, 0, dy=-1); s.pin('2', 10, 0, dy=-1); s.pin('5', -5, y, dx=-2, dy=2.4); s.pin('1', 5, y, dx=-2, dy=2.4); s.pin('3', 15, y, dx=-2, dy=2.4)
    s.l((-5, y), (-3, y))


@symbol
def v42(s, on=False, pilot=True, back='12'):
    """Распределитель 4/2 островной. (0, 0) — порт 4, (10, 0) — 2; снизу 1 (0) и 3 (10). on — в исходном положении станка катушка
    включена (1→4, 2→3), линии стоят у её квадрата; иначе 1→2, 4→3. pilot — выводы питания управления 14p и 12p снизу; back: '12' — возврат воздухом, 'spring' — пружиной, 'sol' — вторая катушка (положение держится без питания)."""
    y, x0 = 10, 0 if on else -15                       # x0 — левый край линий квадрата «включено»
    s.r(x0 - 2.5, 0, 15, y); s.r(x0 + 12.5, 0, 15, y)
    s.arrow(x0, y, x0, 0); s.arrow(x0 + 10, 0, x0 + 10, y); s.arrow(x0 + 15, y, x0 + 25, 0); s.arrow(x0 + 15, 0, x0 + 25, y)
    a, b = x0 - 2.5, x0 + 27.5
    s.r(a - 5, 2.5, 5, 5); s.l((a - 5, 2.5), (a, 5), (a - 5, 7.5), w=THIN); s.r(a - 10, 3.5, 5, 3); s.l((a - 10, 6.5), (a - 5, 3.5), w=THIN); s.t(a - 7.5, 10, '14', 1.8)
    if back == 'spring':
        _spring(s, b, 5)
    elif back == 'sol':                                 # бистабильный: вторая катушка с усилителем справа
        s.r(b, 2.5, 5, 5); s.l((b + 5, 2.5), (b, 5), (b + 5, 7.5), w=THIN); s.r(b + 5, 3.5, 5, 3); s.l((b + 5, 6.5), (b + 10, 3.5), w=THIN); s.t(b + 7.5, 10, '12', 1.8)
    else:
        s.r(b, 2.5, 5, 5); s.l((b + 5, 2.5), (b, 5), (b + 5, 7.5), w=THIN); s.t(b + 5.2, 10, '12', 1.8)
    if pilot:
        s.l((a - 2.5, 7.5), (a - 2.5, 15), w=THIN); s.pin('14p', a - 2.5, 15, False)
        if back != 'spring':
            s.l((b + 2.5, 7.5), (b + 2.5, 15), w=THIN); s.pin('12p', b + 2.5, 15, False)
    s.body = [a - 10, 0, b + (10 if back == 'sol' else 5), y]
    s.pin('4', 0, 0, dy=-1); s.pin('2', 10, 0, dx=2.4, dy=-1); s.pin('1', 0, y, dx=-2, dy=2.4); s.pin('3', 10, y, dx=-2, dy=2.4)


@symbol
def v32(s, nc=True, on=False, act='sol'):
    """Распределитель 3/2 с пружиной: порт 2 сверху (0, 0), снизу 1 (0) и 3 (5). nc — без питания закрыт (2→3). on — в исходном положении
    станка катушка включена: линии стоят у её квадрата. act: 'sol' — электромагнит, 'air' — управление воздухом, вывод '12p' слева (-20, 5)."""
    y, e = 10, 0 if on else -10                        # e — левый край квадрата «включено», квадрат покоя правее на 10
    closed = lambda x: (s.arrow(x, 0, x + 5, y), s.l((x, y), (x, y - 2.5)), s.l((x - 1.2, y - 2.5), (x + 1.2, y - 2.5)))
    opened = lambda x: (s.arrow(x, y, x, 0), s.l((x + 5, y), (x + 5, y - 2.5)), s.l((x + 3.8, y - 2.5), (x + 6.2, y - 2.5)))
    for x0 in (e, e + 10):
        s.r(x0 - 2.5, 0, 10, y)
    (opened if nc else closed)(e); (closed if nc else opened)(e + 10); _spring(s, e + 17.5, y / 2)
    if act == 'air':
        s.r(e - 7.5, 2.5, 5, 5); s.l((e - 7.5, 2.5), (e - 2.5, 5), (e - 7.5, 7.5), w=THIN); s.l((-20, 5), (e - 7.5, 5), w=THIN); s.pin('12p', -20, 5, False)
    else:
        _sol(s, e - 2.5, y / 2, '12' if nc else '10', -1)
    s.body = [e - 9.5, 0, e + 17.5, y]
    s.pin('2', 0, 0, dy=-1); s.pin('1', 0, y, dx=-2, dy=2.4); s.pin('3', 5, y, dx=.6, dy=2.4)


@symbol
def v22(s):
    """Распределитель 2/2 с электромагнитом, без питания закрыт: порт 2 сверху (0, 0), 1 снизу (0, 10); справа возврат воздухом."""
    s.r(-5, 0, 10, 10); s.r(-15, 0, 10, 10); s.arrow(-10, 10, -10, 0)
    for y, d in ((0, 2.5), (10, -2.5)):
        s.l((0, y), (0, y + d)); s.l((-1.5, y + d), (1.5, y + d))
    _sol(s, -15, 5, '12', -1); s.r(5, 2.5, 5, 5); s.l((10, 2.5), (5, 5), (10, 7.5), w=THIN)
    s.body = [-22, 0, 10, 10]; s.pin('2', 0, 0, dy=-1); s.pin('1', 0, 10, dy=2.4)


@symbol
def shuttle(s):
    """Клапан «ИЛИ»: входы слева '1' (-10, 0) и справа '1b' (10, 0), выход '2' сверху (0, -5) — проходит большее давление."""
    s.r(-7, -4, 14, 8); s.c(-3, 0, 1.5); s.l((-4.5, -2.5), (-6, 0), (-4.5, 2.5)); s.l((4.5, -2.5), (6, 0), (4.5, 2.5)); s.l((-1.5, 0), (6, 0)); s.l((0, 0), (0, -5))
    s.l((-10, 0), (-6, 0)); s.l((6, 0), (10, 0)); s.pin('1', -10, 0, False); s.pin('1b', 10, 0, False); s.pin('2', 0, -5, False)


@symbol
def qexh(s):
    """Клапан быстрого выхлопа: '1' снизу (0, 15) — питание, '2' слева (-10, 5) — линия, '3' сверху (0, -5) — выхлоп, когда питание снято."""
    s.r(-4, -2, 8, 14); s.l((0, 15), (0, 11)); s.l((-2, 10.5), (0, 8.5), (2, 10.5)); s.c(0, 7, 1.5); s.l((0, 5.5), (0, 1)); s.l((-2, 2.5), (0, .5), (2, 2.5)); s.l((0, .5), (0, -5)); s.l((-10, 5), (0, 5))
    s.pin('1', 0, 15, False); s.pin('2', -10, 5, False); s.pin('3', 0, -5, False)


@symbol
def cyl3(s, w=60):
    """Цилиндр на три положения (два поршня в одном корпусе): порты снизу A (0, 0), B (20, 0), C (w - 10, 0)."""
    s.r(-5, -15, w, 15); s.r(1, -15, 3, 15, fill='#000'); s.r(22, -15, 3, 15, fill='#000'); s.l((15, -15), (15, -11)); s.l((15, -4), (15, 0))
    for y in (-8.4, -6.6):
        s.l((4, y), (22, y)); s.l((25, y), (w + 5, y))
    s.pin('A', 0, 0, dx=-3.5, dy=-1); s.pin('B', 20, 0, dy=-1); s.pin('C', w - 10, 0, dy=-1)


@symbol
def pbrake(s):
    """Пневматический тормоз направляющей: давление снизу (0, 0) прижимает колодку."""
    s.r(-6, -13, 12, 11); s.l((0, 0), (0, -5)); s.l((-3.5, -5), (3.5, -5)); s.l((0, -5), (0, -7)); s.r(-3.5, -9, 7, 2, fill='#000'); s.r(-10, -12, 20, 2.5); s.pin('1', 0, 0, False)


@symbol
def cyl(s, double=True, ext=False, spring=False, w=40, sens=(), back=False):
    """Цилиндр лёжа: порты снизу A (0, 0) у крышки и B (w - 10, 0) у штока. ext — шток выдвинут в исходном; spring — возврат пружиной;
    back — одностороннего действия наоборот: пружина у крышки, воздух в порт B втягивает шток (ставить вместе с ext);
    sens — датчики на корпусе: [(x от порта A, обозначение), …], сам датчик — на электрической схеме."""
    s.r(-5, -15, w, 15); px = w - 15 if ext else 3; s.body = [-5, -15, w - 5, 0]
    s.r(px - 1.5, -15, 3, 15, fill='#000'); s.l((px + 1.5, -8.4), (w + (20 if ext else 8), -8.4)); s.l((px + 1.5, -6.6), (w + (20 if ext else 8), -6.6))
    if spring:
        s.l(*[(px + 2 + i * (w - 7 - px) / 8, -11 if i % 2 else -4) for i in range(9)], w=THIN)
    for x, n in sens:
        s.r(x - .7, -20, 1.4, 4, fill='#000'); s.t(x, -21, n, 2); s._g((x, -23.5))
    if back:                                           # одностороннего действия, воздух втягивает шток, пружина в поршневой полости выдвигает
        s.l(*[(-3 + i * (px - 1) / 8, -11 if i % 2 else -4) for i in range(9)], w=THIN); s.l((0, 0), (0, 2)); s.l((-1.5, 2), (1.5, 2), (0, 4.5), close=True)
        s.pin('B', w - 10, 0, dy=-1)
        return
    s.pin('A', 0, 0, dx=-3.5, dy=-1)
    if double:
        s.pin('B', w - 10, 0, dy=-1)


@symbol
def throttle(s, kind='B'):
    """Дроссель с обратным клапаном в вертикальной линии, 15 мм; цилиндр сверху. kind: 'B' — к цилиндру воздух идёт свободно, дросселируется выхлоп;
    'A' — дросселируется подача, выхлоп свободный."""
    s.l((0, 0), (0, 15)); s.l((-2.5, 4), (-1, 7.5), (-2.5, 11)); s.l((2.5, 4), (1, 7.5), (2.5, 11)); s.arrow(-3, 11, 3, 4, THIN)
    s.l((0, 2), (7, 2), (7, 5)); s.l((7, 9.5), (7, 13), (0, 13))
    if kind == 'B':
        s.c(7, 6.3, 1.2); s.l((5.3, 7), (7, 8.6), (8.7, 7)); s.l((7, 8.6), (7, 9.5))
    else:
        s.l((7, 5), (7, 6)); s.l((5.3, 7.6), (7, 6), (8.7, 7.6)); s.c(7, 8.3, 1.2)
    s.t(10.6, 8.2, kind, 2); s.pin('2', 0, 0, False); s.pin('1', 0, 15, False)


@symbol
def regulator(s, gauge=True):
    """Редуктор давления; вход снизу (0, 15), выход сверху (0, 0)."""
    s.l((0, 0), (0, 3)); s.r(-4, 3, 8, 8); s.arrow(0, 11, 0, 3); s.l((0, 11), (0, 15)); _spring(s, -4, 7, -1); s.arrow(-11, 10, -5, 3.5, THIN)
    s.body = [-4, 3, 4, 11]
    if gauge:
        s.l((0, 1.5), (7, 1.5)); s.c(10, 1.5, 3); s.arrow(8.5, 3, 11.8, 0, THIN)
    s.pin('2', 0, 0, False); s.pin('1', 0, 15, False)


@symbol
def frl(s):
    """Подготовка воздуха (фильтр с редуктором): вход слева (0, 0), выход справа (20, 0)."""
    s.l((0, 0), (5, 0)); s.r(5, -7, 10, 14, dash='2 1'); s.l((5, 0), (10, -4), (15, 0), (10, 4), close=True); s.l((10, -4), (10, 4), w=THIN, dash='1 .7'); s.l((15, 0), (20, 0)); s.pin('1', 0, 0, False); s.pin('2', 20, 0, False)


@symbol
def air(s):
    """Источник сжатого воздуха; вывод сверху."""
    s.l((0, 0), (0, 3)); s.l((-3, 7), (3, 7), (0, 3), close=True); s.pin('1', 0, 0, False)


@symbol
def silencer(s):
    """Выхлоп через глушитель; вывод сверху."""
    s.l((0, 0), (0, 2)); s.r(-1.5, 2, 3, 4); s.l((-1.5, 3.3), (1.5, 3.3), w=THIN); s.l((-1.5, 4.6), (1.5, 4.6), w=THIN); s.pin('1', 0, 0, False)


@symbol
def plug(s, up=False):
    """Заглушка; up — вывод снизу, сама заглушка над ним."""
    d = -1 if up else 1
    s.l((0, 0), (0, 2 * d)); s.l((-2, 2 * d), (2, 2 * d), w=.5); s.pin('1', 0, 0, False)


@symbol
def pswitch(s):
    """Реле давления на линии: вывод снизу; контакт рисуется на электрической схеме тем же именем."""
    s.r(-4, -9, 8, 8); s.l((0, -1), (0, 0)); s.t(-1, -4, 'p', 3); s.l((1, -3), (3, -7), w=THIN); s.pin('1', 0, 0, False)


# --- кинематика: вал горизонтально, движение слева направо от двигателя (ГОСТ 2.703-2011: валы — линия s, остальное — s/2)
@symbol
def k_motor(s, rear=False):
    """Двигатель на схеме; вал справа (0, 0); rear — вывод '0' заднего конца вала (-20, 0)."""
    if rear:
        s.l((-20, 0), (-17, 0), w=THICK); s.pin('0', -20, 0, False)
    s.c(-10, 0, 7); s.t(-10, 1.5, 'M', 4.5); s.l((-3, 0), (0, 0), w=THICK); s.pin('1', 0, 0, False)


@symbol
def k_gear(s, i=''):
    """Редуктор покупной (одним блоком, с передаточным отношением): вход слева (0, 0), выход справа (25, 0)."""
    s.l((0, 0), (3, 0), w=THICK); s.r(3, -7, 19, 14); s.l((22, 0), (25, 0), w=THICK); s.t(12.5, 1.2, i, 2.6); s.pin('1', 0, 0, False); s.pin('2', 25, 0, False)


@symbol
def k_coupling(s):
    """Муфта."""
    s.l((0, 0), (4, 0), w=THICK); s.l((4, -4), (4, 4)); s.l((6, -4), (6, 4)); s.l((6, 0), (10, 0), w=THICK); s.pin('1', 0, 0, False); s.pin('2', 10, 0, False)


@symbol
def k_bearing(s):
    """Опора вала."""
    for d in (-1, 1):
        s.l((-3, d * 2), (3, d * 2)); s.l((0, d * 2), (0, d * 4), w=THIN); s.l((-3, d * 4), (3, d * 4), w=THIN)
    s.l((-5, 0), (5, 0), w=THICK); s.pin('1', -5, 0, False); s.pin('2', 5, 0, False)


@symbol
def k_pulley(s, belt=25, d1=6, d2=6, tooth=True):
    """Ременная передача: ведущий шкив на валу (0, 0), ведомый ниже на belt; tooth — зубчатый ремень."""
    for y, r in ((0, d1), (belt, d2)):
        s.r(3, y - r, 4, 2 * r); s.l((0, y), (10, y), w=THICK)
    s.l((3, -d1), (3, belt + d2)); s.l((7, -d1), (7, belt + d2))
    if tooth:
        for k in range(int(belt + d1 + d2) // 2):
            s.l((7, -d1 + 2 * k + .5), (8, -d1 + 2 * k + .5), w=THIN)
    s.pin('1', 0, 0, False); s.pin('1a', 10, 0, False); s.pin('2', 0, belt, False); s.pin('2a', 10, belt, False)


@symbol
def k_rack(s, w=80):
    """Реечная передача: шестерня на валу (0, 0), рейка под ней длиной w; вывод '2' — узел на рейке."""
    s.r(5, -7, 5, 14); s.l((0, 0), (10, 0), w=THICK); s.l((5, 0), (10, 0), w=THICK)
    s.r(-10, 7, w, 4); [s.l((-10 + k * 2.5, 7), (-8.8 + k * 2.5, 8.6), w=THIN) for k in range(int(w / 2.5))]
    s.pin('1', 0, 0, False); s.pin('2', w - 10, 10, False)


@symbol
def k_beltline(s, w=100):
    """Линейный ремень: ведущий шкив (0, 0), натяжной (w, 0), каретка на нижней ветви — вывод '2' (w / 2, 10)."""
    s.c(0, 0, 5); s.c(w, 0, 5); s.l((0, -5), (w, -5)); s.l((0, 5), (w, 5)); s.r(w / 2 - 8, 3.5, 16, 6.5, fill='#fff'); s.c(0, 0, .8, fill='#000'); s.c(w, 0, .8, fill='#000'); s.pin('1', 0, 0, False); s.pin('2', w / 2, 10, False); s.pin('1b', w, 0, False)


@symbol
def k_screw(s, w=80, ball=True):
    """Винт — гайка: вал винта (0, 0), гайка посередине, вывод '2' снизу гайки. ball — шариковая."""
    s.l((0, 0), (w, 0), w=THICK); [s.l((8 + k * 4, 2), (10 + k * 4, -2), w=THIN) for k in range(int((w - 16) / 4))]
    m = round(w / 2 / 5) * 5; s.r(m - 7, -4, 14, 8, fill='#fff'); s.l((m - 7, -4), (m + 7, 4), w=THIN); s.l((m - 7, 4), (m + 7, -4), w=THIN)
    if ball:
        s.c(m - 3, -5, .9); s.c(m + 3, -5, .9)
    s.pin('1', 0, 0, False); s.pin('2', m, 5, False)


@symbol
def k_slide(s, w=80):
    """Направляющая с ползуном: рельс от (0, 0) длиной w, вывод '1' — сверху ползуна."""
    m = round(w / 2 / 5) * 5; s.l((0, 5), (w, 5), w=.5); [s.l((k * 4, 8), (k * 4 + 3, 5), w=THIN) for k in range(int(w / 4))]; s.r(m - 8, 0, 16, 5, fill='#fff'); s.pin('1', m, 0, False)


@symbol
def k_encoder(s):
    """Датчик положения на валу; вал слева (0, 0)."""
    s.l((0, 0), (3, 0), w=THICK); s.c(8, 0, 5); s.t(8, 1, 'E', 3.4); s.pin('1', 0, 0, False)


@symbol
def k_brake(s):
    """Тормоз на валу: колодки с двух сторон; вал проходит (0, 0) — (10, 0)."""
    s.l((0, 0), (10, 0), w=THICK); s.l((5, -5), (5, 5), w=.5)
    for d in (-1, 1):
        s.r(3.2, d * 5 if d > 0 else -7, 3.6, 2, fill='#000')
    s.pin('1', 0, 0, False); s.pin('2', 10, 0, False)


# ------------------------------------------------------------------ листы
def _w(s, z):
    """Ширина надписи, мм (оценка с запасом)."""
    return len(str(s)) * z * .56


class Part:
    """Символ, поставленный на лист; part['A1'] — точка вывода."""

    def __init__(self, sheet, kind, x, y, name, text, side, src, kw):
        self.sheet, self.kind, self.x, self.y, self.name, self.text, self.side, self.src = sheet, kind, x, y, name, text, side, src
        self.sh = Shape()
        SYM[kind](self.sh, **kw)

    def __getitem__(self, pin):
        px, py = self.sh.pins[str(pin)]
        return self.x + px, self.y + py

    @property
    def bbox(self):
        b = self.sh.box
        return b[0] + self.x, b[1] + self.y, b[2] + self.x, b[3] + self.y


class Sheet:
    """Один лист. kind: E — электрическая (у провода обязателен номер), P — пневматическая, K — кинематическая."""

    def __init__(self, doc, title, kind):
        self.doc, self.title, self.kind, self.no = doc, title, kind, len(doc.sheets) + 1
        self.parts, self.wires, self.refs, self.texts, self.frames, self.nc = [], [], [], [], [], set()

    def sym(self, kind, x, y, /, name='', text='', side='l', src='', lab=(0, 0), **kw):
        """Поставить символ. side — где подпись: l, r, t, b. src — откуда взяты данные (файл, лист, «осмотр»)."""
        p = Part(self, kind, x, y, name, text, side, src, kw)
        p.lab = lab                                    # сдвиг подписи, мм: когда обычное место занято
        self.parts.append(p)
        return p

    def wire(self, *pts, n='', w=None, dash='', src='', label=True, at=.5):
        """Провод или труба: точки по порядку, повороты — прямым углом (сначала по вертикали). n — номер, at — где он на самом длинном отрезке (0…1). Кинематика: вал, w=THICK."""
        q = [tuple(pts[0])]
        for x, y in pts[1:]:
            if x != q[-1][0] and y != q[-1][1]:
                q.append((q[-1][0], y))
            q.append((x, y))
        self.wires.append(dict(p=q, n=str(n), w=w or (MID if self.kind != 'K' else THICK), dash=dash, src=src, label=label, at=at))

    def frame(self, x, y, w, h, text=''):
        """Граница узла (клапанный остров, пульт, голова): штрихпунктирная рамка с подписью в левом верхнем углу."""
        self.frames.append((x, y, w, h, text))

    def ref(self, x, y, name, d='r', ext=''):
        """Переход на другой лист: стрелка в точке (x, y) в сторону d (l, r, u, d); парная стрелка с тем же name печатается адресом.
        ext — адрес вне комплекта (лист другой схемы) вместо пары."""
        self.refs.append(dict(x=x, y=y, name=str(name), d=d, ext=ext))

    def text(self, x, y, s, z=2.5, a='start', bold=False):
        """Надпись; строки через \\n."""
        self.texts.append((x, y, str(s), z, a, bold))

    def unused(self, part, *pins):
        """Выводы, которые нарочно не подключены."""
        self.nc |= {part[p] for p in pins}

    def col(self, x):
        """Номер колонки точки листа."""
        return min(COLS, max(1, int((x - L) / (R - L) * COLS) + 1))

    def labels(self, p):
        """Подпись символа: [(x, y, строка, размер, якорь, жирно)]."""
        x0, y0, x1, y1 = p.bbox
        rows = ([(p.name, 2.8, True)] if p.name else []) + [(t, 2.2, False) for t in str(p.text).split('\n') if t] + [(t, 1.9, False) for t in self.doc.xref(p)]
        h = sum(z * 1.25 for _, z, _ in rows)
        x, a, y = {'l': (x0 - 1.5, 'end', (y0 + y1 - h) / 2), 'r': (x1 + 1.5, 'start', (y0 + y1 - h) / 2), 't': ((x0 + x1) / 2, 'middle', y0 - 1.5 - h), 'b': ((x0 + x1) / 2, 'middle', y1 + .5)}[p.side]
        out = []
        for t, z, b in rows:
            y += z * 1.25
            out.append((x + p.lab[0], y - z * .25 + p.lab[1], t, z, a, b))
        return out

    def ref_label(self, r):
        """Текст перехода: имя и адреса парных стрелок."""
        to = list(dict.fromkeys(f'/{o.no}.{o.col(q["x"])}' for o in self.doc.sheets for q in o.refs if q['name'] == r['name'] and q is not r))
        to = [r['ext']] if r['ext'] else to
        k = 1 if r['d'] == 'l' else 2                # больше адресов не помещается: дальше — по спискам wires.csv
        return r['name'] + (' ' + ' '.join(to[:k]) + ('…' if len(to) > k else '') if to else '')

    def all_texts(self):
        """Все надписи листа с рамками — для рисования и проверки наложений."""
        o = [t for p in self.parts for t in self.labels(p)]
        o += [(x + 2, y + 5, t, 2.8, 'start', True) for x, y, w, h, t in self.frames if t]
        for x, y, s, z, a, b in self.texts:
            o += [(x, y + i * z * 1.3, t, z, a, b) for i, t in enumerate(s.split('\n'))]
        for r in self.refs:
            s, d = self.ref_label(r), r['d']
            o.append({'r': (r['x'] + 5, r['y'] + .8, s, 2.2, 'start', False), 'l': (r['x'] - 5, r['y'] + .8, s, 2.2, 'end', False), 'u': (r['x'], r['y'] - 6, s, 2.2, 'middle', False), 'd': (r['x'], r['y'] + 7.5, s, 2.2, 'middle', False)}[d])
        for w in self.wires:
            if w['n'] and w['label']:
                i = max(range(len(w['p']) - 1), key=lambda k: abs(w['p'][k][0] - w['p'][k + 1][0]) + abs(w['p'][k][1] - w['p'][k + 1][1]))
                (x1, y1), (x2, y2) = w['p'][i], w['p'][i + 1]
                o.append((x1 + (x2 - x1) * w['at'] + (.8 if x1 == x2 else 0), y1 + (y2 - y1) * w['at'] + (.8 if x1 == x2 else -.8), w['n'], 2.2, 'start' if x1 == x2 else 'middle', False))
        return o

    @staticmethod
    def tbox(t):
        """Рамка надписи."""
        x, y, s, z, a, _ = t
        w = _w(s, z)
        x0 = x - {'start': 0, 'middle': w / 2, 'end': w}[a]
        return x0, y - z * .75, x0 + w, y + z * .2

    def dots(self):
        """Точки соединения: конец одного провода лежит на другом или сошлись три конца. Простое пересечение — не соединение."""
        ends, out = {}, set()
        for i, w in enumerate(self.wires):
            for e in (w['p'][0], w['p'][-1]):
                ends[e] = ends.get(e, 0) + 1
                if any(on(e, a, b) and e not in (o['p'][0], o['p'][-1]) for j, o in enumerate(self.wires) if j != i for a, b in zip(o['p'], o['p'][1:])):
                    out.add(e)
        return out | {e for e, c in ends.items() if c > 2}

    def svg(self):
        """Лист в SVG."""
        o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}mm" height="{H}mm" font-family="Arial, sans-serif"><rect width="{W}" height="{H}" fill="#fff"/>']
        ln = lambda x1, y1, x2, y2, w=THIN: o.append(f'<path d="M{x1:g} {y1:g}L{x2:g} {y2:g}" stroke="#000" stroke-width="{w}"/>')
        tx = lambda x, y, s, z=2.5, a='start', b=False: o.append(f'<text x="{x:g}" y="{y:g}" font-size="{z}" text-anchor="{a}"' + (' font-weight="700"' if b else '') + (' fill="#d00000"' if '?' in str(s) else '') + f'>{html.escape(str(s))}</text>')
        o.append(f'<rect x="{L}" y="{T}" width="{R - L}" height="{H - 2 * T}" fill="none" stroke="#000" stroke-width=".5"/>')
        for i in range(COLS):
            c = (R - L) / COLS
            tx(L + c * (i + .5), T - 2, i + 1, 3, 'middle')
            ln(L + c * i, T - 5, L + c * i, T)
        for i in range(ROWS):
            tx(L - 3.5, T + (B - T) / ROWS * (i + .5), 'ABCDEF'[i], 3, 'middle')
        ln(L, B, R, B, .5)
        d, n = self.doc, len(self.doc.sheets)
        for x in (150, 300, 370):
            ln(x, B, x, H - T)
        tx(L + 3, B + 9, d.name, 4.5, b=True); tx(L + 3, B + 17, f'{d.words[0]}: {d.rev}   {d.date}', 3); tx(L + 3, B + 22, d.note, 2.4)
        tx(153, B + 9, self.title, 4.2, b=True); tx(153, B + 17, d.words[1 + 'EPK'.index(self.kind)], 3)
        tx(303, B + 9, d.number, 4.2); tx(373, B + 9, f'{d.words[4]} {self.no} / {n}', 4)
        for x, y, w, h, _ in self.frames:
            o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="none" stroke="#000" stroke-width=".5" stroke-dasharray="8 1.5 1.5 1.5"/>')
        for w in self.wires:
            q = 'L'.join(f'{x:g} {y:g}' for x, y in w['p'])
            o.append(f'<path d="M{q}" fill="none" stroke="#000" stroke-width="{w["w"]}"' + (f' stroke-dasharray="{w["dash"]}"' if w['dash'] else '') + '/>')
        if self.kind != 'K':
            o += [f'<circle cx="{x:g}" cy="{y:g}" r=".9"/>' for x, y in sorted(self.dots())]
        for p in self.parts:
            o.append(f'<g transform="translate({p.x:g} {p.y:g})">' + ''.join(p.sh.a) + '</g>')
        for r in self.refs:
            a = {'r': 0, 'd': 90, 'l': 180, 'u': 270}[r['d']]
            o.append(f'<path transform="translate({r["x"]:g} {r["y"]:g}) rotate({a})" d="M0 -1.5H2.5L4 0L2.5 1.5H0Z" fill="#fff" stroke="#000" stroke-width=".25"/>')
        for t in self.all_texts():
            tx(*t)
        return '\n'.join(o) + '</svg>'


def on(p, a, b):
    """Точка p лежит на отрезке ab (отрезок по сетке, горизонтальный или вертикальный)."""
    return min(a[0], b[0]) <= p[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= p[1] <= max(a[1], b[1])


class Doc:
    """Комплект листов: общие имена аппаратов, ссылки и проверки."""

    def __init__(self, name, number='', rev='A', date='', note='', lang='ru'):
        self.name, self.number, self.rev, self.date, self.note, self.sheets = name, number, rev, date, note, []
        self.words = {'ru': ['Изм.', 'Схема электрическая принципиальная', 'Схема пневматическая принципиальная', 'Схема кинематическая принципиальная', 'Лист'],
                      'en': ['Rev.', 'Electrical circuit diagram', 'Pneumatic circuit diagram', 'Kinematic diagram', 'Sheet']}[lang]

    def sheet(self, title, kind='E'):
        """Новый лист."""
        self.sheets.append(Sheet(self, title, kind))
        return self.sheets[-1]

    def same(self, p):
        """Остальные изображения того же аппарата на всех листах."""
        return [q for s in self.sheets for q in s.parts if q is not p and p.name and q.name == p.name]

    def xref(self, p):
        """Ссылки: у катушки — где контакты («13-14 /3.4»), у контакта и второго изображения — где главное."""
        at = lambda q: f'/{q.sheet.no}.{q.sheet.col(q.x)}'
        o = [] if p.kind == 'term' or p.sheet.kind == 'K' and p.name.isdigit() else self.same(p)      # номера звеньев кинематики на каждом листе свои
        if p.sh.main and any(not q.sh.main for q in o):
            return [f'{"-".join(q.sh.pins)} {at(q)}' for q in o if not q.sh.main] + [at(q) for q in o if q.sh.main]
        return [at(q) for q in o if q.sh.main][:2]

    def check(self):
        """Проверки. Возвращает (ошибки, список «снять со станка»)."""
        e, todo, by_n, used = [], [], {}, {}
        for s in self.sheets:
            w0, pre = s.wires, f'лист {s.no}: '
            pins = {}
            for p in s.parts:
                for n in p.sh.pins:
                    pins.setdefault(p[n], []).append((p, n))
                    if p[n][0] % G or p[n][1] % G:
                        e.append(pre + f'{p.name or p.kind}:{n} не на сетке {G} мм {p[n]}')
                    if p.name and not p.sh.main:
                        used.setdefault((p.name, n), []).append(s.no)
                x0, y0, x1, y1 = p.bbox
                if x0 < L or y0 < T or x1 > R or y1 > B:
                    e.append(pre + f'{p.name or p.kind} выходит за рамку')
                if s.kind != 'K' and not p.name and p.kind not in ('pe', 'air', 'silencer', 'plug', 'throttle') and p.sh.pins:
                    e.append(pre + f'{p.kind} в {p.x, p.y} без обозначения')
            refs = {(r['x'], r['y']) for r in s.refs}
            for w in w0:
                a, b = w['p'][0], w['p'][-1]
                if s.kind == 'E' and not w['n']:
                    e.append(pre + f'провод {a}…{b} без номера')
                for q in (a, b):
                    if q not in pins and q not in refs and not any(o is not w and any(on(q, i, j) for i, j in zip(o['p'], o['p'][1:])) for o in w0):
                        e.append(pre + f'провод {w["n"] or a} висит в точке {q}')
                for i, j in zip(w['p'], w['p'][1:]):
                    for q, pp in pins.items():
                        if on(q, i, j) and q not in (a, b) and not any(q in (o['p'][0], o['p'][-1]) for o in w0 if o is not w):
                            e.append(pre + f'провод {w["n"] or a} проходит через вывод {pp[0][0].name}:{pp[0][1]} — соединён или нет?')
                    for p in s.parts:
                        k = p.sh.body or p.sh.box
                        x0, y0, x1, y1 = k[0] + p.x, k[1] + p.y, k[2] + p.x, k[3] + p.y
                        if min(i[0], j[0]) < x1 - 1 and max(i[0], j[0]) > x0 + 1 and min(i[1], j[1]) < y1 - 1 and max(i[1], j[1]) > y0 + 1 and s.kind != 'K':
                            e.append(pre + f'провод {w["n"] or a} идёт по символу {p.name or p.kind}')
            if s.kind != 'K':
                live = lambda q: q in refs or len(pins[q]) > 1 or any(on(q, i, j) for w in w0 for i, j in zip(w['p'], w['p'][1:]))
                e += [pre + f'вывод {p.name or p.kind}:{n} не подключён' for q, pp in pins.items() if q not in s.nc and not live(q) for p, n in pp]
            # цепи листа: провода, сошедшиеся в точке; у одной цепи — один номер, один номер — одна цепь (на листе)
            net = list(range(len(w0)))
            find = lambda k: k if net[k] == k else find(net[k])
            for i, w in enumerate(w0):
                for j, o in enumerate(w0[:i]):
                    if any(on(q, a, b) for q in (w['p'][0], w['p'][-1]) for a, b in zip(o['p'], o['p'][1:])) or any(on(q, a, b) for q in (o['p'][0], o['p'][-1]) for a, b in zip(w['p'], w['p'][1:])):
                        net[find(i)] = find(j)
            for p in s.parts:                       # клемма не меняет цепь: провода по обе её стороны — одна цепь
                if p.kind == 'term':
                    k = [i for i, w in enumerate(w0) if any(on(p[n], a, b) for n in ('1', '2') for a, b in zip(w['p'], w['p'][1:]))]
                    for i in k[1:]:
                        net[find(i)] = find(k[0])
            names = {}
            for i, w in enumerate(w0):
                if w['n'] and w['n'] != '?' and not w['n'].startswith('ø'):      # один диаметр трубки — ещё не одна линия
                    names.setdefault(find(i), set()).add(w['n'])
                    by_n.setdefault(w['n'], {}).setdefault(s.no, set()).add(find(i))
            e += [pre + f'на одной цепи разные номера: {", ".join(sorted(v))}' for v in names.values() if len(v) > 1]
            ref_nets = {r['name'] for r in s.refs}
            e += [pre + f'номер {n} у двух несвязанных цепей (связать, дать переход или другой номер)' for n, m in by_n.items() if len(m.get(s.no, ())) > 1 and n not in ref_nets]
            tt = s.all_texts()
            bb = [s.tbox(t) for t in tt]
            hit = lambda a, b, m=.15: a[0] < b[2] - m and b[0] < a[2] - m and a[1] < b[3] - m and b[1] < a[3] - m
            for i, t in enumerate(tt):
                if bb[i][0] < L or bb[i][2] > R or bb[i][1] < T or bb[i][3] > B:
                    e.append(pre + f'надпись «{t[2]}» выходит за рамку')
                e += [pre + f'надписи «{t[2]}» и «{tt[j][2]}» наложены' for j in range(i) if hit(bb[i], bb[j])]
                e += [pre + f'надпись «{t[2]}» на символе {p.name or p.kind}' for p in s.parts if hit(bb[i], p.bbox, .5)]
                e += [pre + f'надпись «{t[2]}» на проводе {w["n"]}' for w in w0 for a, b in zip(w['p'], w['p'][1:]) if hit(bb[i], (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])), -.05)]
                e += [pre + f'надпись «{t[2]}» на рамке узла «{f[4]}»' for f in s.frames for a, b in (((f[0], f[1]), (f[0] + f[2], f[1])), ((f[0], f[1] + f[3]), (f[0] + f[2], f[1] + f[3])), ((f[0], f[1]), (f[0], f[1] + f[3])), ((f[0] + f[2], f[1]), (f[0] + f[2], f[1] + f[3]))) if hit(bb[i], (a[0], a[1], b[0], b[1]), -.05)]
                if '?' in t[2] and t[2] != '?':
                    todo.append(f'лист {s.no}.{s.col(t[0])}: {t[2]}')
            at = {p[n]: f'{p.name}:{n}' for p in s.parts for n in p.sh.pins if p.name} | {(r['x'], r['y']): r['name'] for r in s.refs}
            todo += [f'лист {s.no}.{s.col(w["p"][0][0])}: номер провода {at.get(w["p"][0], "узел")} — {at.get(w["p"][-1], "узел")}' for w in w0 if w['n'] == '?' and w['label']]
            for r in s.refs:
                if not r['ext'] and sum(q['name'] == r['name'] for o in self.sheets for q in o.refs) < 2:
                    e.append(pre + f'переход «{r["name"]}» без пары')
        e += [f'контакт {n[0]}:{n[1]} занят дважды (листы {v})' for n, v in used.items() if len(v) > 1]
        for s in self.sheets:
            e += [f'лист {s.no}: у контакта {p.name} нет катушки или аппарата' for p in s.parts if not p.sh.main and not any(q.sh.main for q in self.same(p))]
        return e, todo

    def save(self, out):
        """Записать все файлы в папку out; вернуть список ошибок."""
        os.makedirs(out, exist_ok=True)
        svgs = [s.svg() for s in self.sheets]
        for s, v in zip(self.sheets, svgs):
            open(os.path.join(out, f'sheet_{s.no:02}.svg'), 'w', encoding='utf-8').write(v)
        open(os.path.join(out, 'scheme.html'), 'w', encoding='utf-8').write(
            f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>{html.escape(self.name)}</title><style>@page{{size:A3 landscape;margin:0}}body{{margin:0}}svg{{display:block;width:100%;height:auto;page-break-after:always}}@media screen{{svg{{border-bottom:3px solid #888}}}}</style></head><body>' + '\n'.join(svgs) + '</body></html>')
        with open(os.path.join(out, 'wires.csv'), 'w', encoding='utf-8-sig', newline='') as f:
            c = csv.writer(f, delimiter=';')
            c.writerow(['номер', 'лист', 'откуда', 'куда', 'источник'])
            for s in self.sheets:
                at = {}
                [at.setdefault(p[n], f'{p.name}:{n}') for p in s.parts for n in p.sh.pins]
                [at.setdefault((r['x'], r['y']), 'переход ' + r['name']) for r in s.refs]
                c.writerows([w['n'], s.no, at.get(w['p'][0], 'узел'), at.get(w['p'][-1], 'узел'), w['src']] for w in s.wires if s.kind != 'K')
        with open(os.path.join(out, 'parts.csv'), 'w', encoding='utf-8-sig', newline='') as f:
            c = csv.writer(f, delimiter=';')
            c.writerow(['обозначение', 'символ', 'что это', 'лист', 'колонка', 'источник'])
            c.writerows(sorted([p.name, p.kind, p.text.replace('\n', ' '), s.no, s.col(p.x), p.src] for s in self.sheets for p in s.parts if p.name))
        e, todo = self.check()
        nosrc = sorted({p.name for s in self.sheets for p in s.parts if p.name and not p.src})
        open(os.path.join(out, 'check.txt'), 'w', encoding='utf-8').write('\n'.join(
            [f'Ошибок: {len(e)}'] + e + ['', f'Снять со станка: {len(todo)}'] + todo + ['', f'Без источника данных: {len(nosrc)}'] + nosrc) + '\n')
        return e
