# -*- coding: utf-8 -*-
"""Поканальная сверка входов/выходов: электросхема (PDF из EPLAN) против подписей меток ПЛК.

Что делает: на страницах модулей шины схемы находит номера каналов («Input 8», «Eingang 3», «entrata 5»,
«Output 12»…) и привязывает к ним обозначения аппаратов (S…, B…, Y…, K…, H…) по координатам слов PDF.
Затем сравнивает с обозначениями в метках ПЛК того же адреса: из списков ferrocontrol FPS (папка FPS1,
EINGANG*/AUSGANG*.P01) или из CSV любого ПЛК (формат — csv_labels).
Только читает файлы. Нужен PyMuPDF (pip install pymupdf).

Адрес канала = (начало диапазона страницы «ddd-ddd» // 16) * 16 + номер канала 0–15 (hex). Страница без такого
диапазона пропускается — для схем с другой адресацией доработать page_channels.
Привязка: каналы на странице стоят в ряд (по x или по y — определяется по разбросу); аппарат относится
к ближайшему каналу, номер которого стоит перед ним по этой оси (окно смещения — в page_channels).
Перекрёстные ссылки вида «31.2/ S35» и клеммы X… не мешают: берётся только обозначение S/B/Y/K/H.

Запуск: python -X utf8 plan_io_channels.py ПАПКА_FPS1|МЕТКИ.csv СХЕМА.pdf [--csv вывод.csv]
Вывод: таблица по адресам — метка ПЛК, обозначение в ПЛК, обозначение в схеме, совпадение.
"""
import sys, os, re, glob, csv, warnings
import fitz  # PyMuPDF
warnings.filterwarnings('ignore')

TAG = re.compile(r'^[-+]?([SBYKH])(\d{1,3}(?:\.\d{1,2})?)$')
PLC_TAG = re.compile(r'(?<![A-Za-z0-9.])([SBYKH]) ?(\d{1,3}(?:\.\d{1,2})?)(?![\d.A-Za-z])')
RNG = re.compile(r'^([0-9A-F]{3})-([0-9A-F]{3})$')
IN_WORDS = {'input', 'eingang', 'entrata', 'entrée', 'entree'}
OUT_WORDS = {'output', 'ausgang', 'uscita', 'sortie'}


def plc_labels(fps, prefix):
    """адрес → (метка, множество обозначений, комментарий) из списков меток FPS (номера десятичные в банке)."""
    res = {}
    for fn in sorted(glob.glob(os.path.join(fps, prefix + '*.P01'))):
        m = re.search(r'(\d)\.P01$', fn.upper())
        bank = int(m.group(1)) if m else 0
        lines = open(fn, encoding='cp850').read().splitlines()
        for i in range(0, len(lines) - 2, 3):
            try:
                n = int(lines[i]) + 256 * bank
            except ValueError:
                continue
            com = lines[i + 2]
            # обозначение стоит в хвосте комментария: «… S 9.1», «… Y 4.1 / Y 4.2», «… "OK" K 0.1»;
            # ищем отдельно стоящие «буква [пробел] число» во второй половине (там нет слов вида Tool 9)
            tags = {a + b for a, b in PLC_TAG.findall(com[30:])}
            res[n] = (lines[i + 1].strip(), tags, com[:44].strip())
    return res


def page_channels(page):
    """Список (вид 'IN'/'OUT', адрес, обозначение) для одной страницы модуля, либо []."""
    words = page.get_text('words')
    text = page.get_text()
    if 'modul' not in text.lower():
        return []
    rng = [w for w in words if RNG.match(w[4]) and int(RNG.match(w[4]).group(2), 16) - int(RNG.match(w[4]).group(1), 16) == 7]
    if not rng:
        return []
    base = int(RNG.match(rng[0][4]).group(1), 16) // 16 * 16
    # якоря каналов: слово Input/Eingang…, рядом (≤ 16 пт) число 0–15
    anchors = []
    for w in words:
        lw = w[4].lower()
        kind = 'IN' if lw in IN_WORDS else 'OUT' if lw in OUT_WORDS else None
        if not kind:
            continue
        cx, cy = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
        best = None
        for v in words:
            if v[4].isdigit() and int(v[4]) <= 15:
                vx, vy = (v[0] + v[2]) / 2, (v[1] + v[3]) / 2
                dist = abs(vx - cx) + abs(vy - cy)
                if dist < 22 and (best is None or dist < best[0]):
                    best = (dist, int(v[4]), vx, vy)
        if best:
            anchors.append((kind, best[1], best[2], best[3]))
    if len(anchors) < 4:
        return []
    kinds = {a[0] for a in anchors}
    if len(kinds) != 1:
        return []
    kind = kinds.pop()
    xs = [a[2] for a in anchors]; ys = [a[3] for a in anchors]
    axis = 3 if (max(ys) - min(ys)) > (max(xs) - min(xs)) else 2   # вдоль чего идут каналы
    other = 2 if axis == 3 else 3
    pos = sorted(a[axis] for a in anchors)
    step = min(b - a for a, b in zip(pos, pos[1:]) if b - a > 5) if len(pos) > 1 else 100
    lane = sum(a[other] for a in anchors) / len(anchors)            # линия якорей поперёк оси
    out = []
    for w in words:
        t = TAG.match(w[4])
        if not t:
            continue
        c = ((w[0] + w[2]) / 2, (w[1] + w[3]) / 2)
        tpos, toth = c[axis - 2], c[other - 2]
        if toth < lane:            # обозначения аппаратов — по другую сторону от модуля
            continue
        # окно смещения «аппарат − номер канала» вдоль ряда каналов (координаты PyMuPDF — в неповёрнутой
        # системе страницы; схемы EPLAN повёрнуты на 90°): на листах URBAN аппарат рисуют левее своего
        # канала, это +5…+95 пт при шаге каналов ~94 пт. Смещение около 0 означает соседний канал справа
        # (например, S6 у Input 3 стоит прямо под номером Input 2), его отбрасываем.
        cand = [a for a in anchors if 5 < tpos - a[axis] <= 1.05 * step]
        if cand:
            a = min(cand, key=lambda a: tpos - a[axis])
            out.append((kind, base + a[1], t.group(1) + t.group(2)))
    return out


def csv_labels(path):
    """Метки любого ПЛК из CSV (разделитель «;», первая строка — заголовок):
    вид (E/IN или A/OUT); адрес канала в hex (как в номерах страниц схемы); метка; обозначения через пробел; комментарий.
    Возвращает тот же вид, что plc_labels: {'IN'|'OUT': {адрес: (метка, {обозначения}, комментарий)}}."""
    res = {'IN': {}, 'OUT': {}}
    with open(path, encoding='utf-8-sig') as f:
        rows = list(csv.reader(f, delimiter=';'))
    for r in rows[1:]:
        if len(r) < 4 or not r[1].strip():
            continue
        kind = 'IN' if r[0].strip().upper() in ('E', 'IN', 'I') else 'OUT'
        tags = {t.replace(' ', '') for t in r[3].split() if TAG.match(t.replace(' ', ''))}
        res[kind][int(r[1].strip(), 16)] = (r[2].strip(), tags, r[4].strip() if len(r) > 4 else '')
    return res


def main():
    fps, pdf = sys.argv[1], sys.argv[2]
    csv_out = sys.argv[sys.argv.index('--csv') + 1] if '--csv' in sys.argv else None
    if fps.lower().endswith('.csv'):
        lab = csv_labels(fps)
    else:
        lab = {'IN': plc_labels(fps, 'EINGANG'), 'OUT': plc_labels(fps, 'AUSGANG')}
    plan = {}
    for page in fitz.open(pdf):
        for kind, addr, tag in page_channels(page):
            plan.setdefault((kind, addr), set()).add(tag)
    rows = []
    keys = sorted(set(plan) | {(k, a) for k in lab for a in lab[k] if (k, a // 16 * 16) in {(kk, aa // 16 * 16) for kk, aa in plan}})
    stat = {'совпало': 0, 'разное': 0, 'только ПЛК': 0, 'только схема': 0}
    for kind, addr in keys:
        name, ptags, com = lab[kind].get(addr, ('', set(), ''))
        stags = plan.get((kind, addr), set())
        if ptags and stags:
            st = 'совпало' if ptags & stags else 'разное'
        elif ptags:
            st = 'только ПЛК'
        elif stags:
            st = 'только схема'
        else:
            continue
        stat[st] += 1
        rows.append((('E' if kind == 'IN' else 'A') + f' {addr:03X}', name, ' '.join(sorted(ptags)), ' '.join(sorted(stags)), st, com))
    for r in rows:
        print(f'{r[0]}  {r[1]:9s} ПЛК={r[2]:12s} схема={r[3]:12s} {r[4]:12s} {r[5]}')
    print('ИТОГ', stat)
    if csv_out:
        with open(csv_out, 'w', newline='', encoding='utf-8-sig') as f:
            w = csv.writer(f, delimiter=';')
            w.writerow(['адрес', 'метка', 'обозначение ПЛК', 'обозначение схема', 'итог', 'комментарий ПЛК'])
            w.writerows(rows)


if __name__ == '__main__':
    main()
