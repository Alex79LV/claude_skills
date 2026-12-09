# -*- coding: utf-8 -*-
"""Сверка оболочки APPTOOL (*.APP) с проектом ПЛК FPS: все ли метки ПЛК, на которые ссылается оболочка, существуют.

Что делает: собирает ссылки вида  %M "appi.an",  %C "byte0",  %S "…",  %Z "…",  %E/%A/%D/%T "…"
из всех *.APP папки APPLIS (закомментированное после # не считается), и ищет каждое имя в списках меток FPS1
(MERKER*.P01, COUNTER.P01, SOLLWRTE.P01, ZEITEN.P01, TIMER.P01, EINGANG*.P01, AUSGANG*.P01, DIAGMER*.P01,
TEXTE.P01). Печатает итог по видам, отсутствующие имена (с файлом и строкой), и для найденных — номер метки.
Также собирает ID действий, которые вызывает ПЛК (AKTION "…" <число> с числом < 1000), — для сверки с 8Eh.
Только читает файлы. Кодировка CP850.

Компилятор APPTOOL берёт номера меток из FPS-проекта (APP_PARA.CFG, [FPS-Projekt-Verzeichnis]) на момент
компиляции: если метку потом переименовали или удалили в ПЛК, старый .ACD будет обращаться к чужому номеру.

Запуск: python -X utf8 app_fps_labels.py ПАПКА_APPLIS ПАПКА_FPS1 [--csv вывод.csv]
"""
import sys, os, re, glob, csv

LISTS = {
    'M': ['MERKER*.P01'], 'C': ['COUNTER*.P01'], 'S': ['SOLLWRTE*.P01'], 'Z': ['ZEITEN*.P01'],
    'T': ['TIMER*.P01'], 'E': ['EINGANG*.P01'], 'A': ['AUSGANG*.P01'], 'D': ['DIAGMER*.P01'], 'X': ['TEXTE*.P01'],
}
REF = re.compile(r'%([MCSZTEADX])\s*"([^"]*)"')
AKT = re.compile(r'^\s*AKTION\s+"([^"]+)"\s+(\d+)', re.I)


def fps_labels(fps):
    """вид → {имя в нижнем регистре: (номер, имя, комментарий)}; номер = банк*256 + номер в файле."""
    res = {}
    for kind, pats in LISTS.items():
        d = {}
        for pat in pats:
            for fn in sorted(glob.glob(os.path.join(fps, pat))):
                m = re.search(r'(\d)\.P01$', fn.upper())
                bank = int(m.group(1)) if m else 0
                lines = open(fn, encoding='cp850').read().splitlines()
                for i in range(0, len(lines) - 2, 3):
                    try:
                        n = int(lines[i]) + 256 * bank
                    except ValueError:
                        continue
                    name = lines[i + 1].strip()
                    if name:
                        d.setdefault(name.lower(), (n, name, lines[i + 2].strip()))
        res[kind] = d
    return res


def main():
    applis, fps = sys.argv[1], sys.argv[2]
    csv_out = sys.argv[sys.argv.index('--csv') + 1] if '--csv' in sys.argv else None
    lab = fps_labels(fps)
    refs, actions = [], []
    for fn in sorted(glob.glob(os.path.join(applis, '*.APP'))):
        depth = 0                                  # глубина блочного комментария { … } (бывает многострочным)
        for ln, line in enumerate(open(fn, encoding='cp850'), 1):
            kept = []
            for ch in line:
                if ch == '{':
                    depth += 1
                elif ch == '}' and depth:
                    depth -= 1
                elif depth == 0:
                    kept.append(ch)
            code = ''.join(kept).split('#', 1)[0]  # в APPTOOL # — комментарий до конца строки
            if re.match(r'\s*REM\b', code, re.I):
                continue
            for kind, name in REF.findall(code):
                refs.append((os.path.basename(fn), ln, kind, name))
            m = AKT.match(code)
            if m and int(m.group(2)) < 1000:
                actions.append((int(m.group(2)), m.group(1), os.path.basename(fn), ln))
    stat, rows, missing = {}, [], []
    for f, ln, kind, name in refs:
        hit = lab[kind].get(name.strip().lower())
        s = stat.setdefault(kind, [0, 0])
        if hit:
            s[0] += 1
            rows.append((kind, name, f'{hit[0]:03X}h', hit[2], f, ln))
        else:
            s[1] += 1
            missing.append((kind, name, f, ln))
            rows.append((kind, name, 'НЕТ', '', f, ln))
    print('ссылок:', len(refs), ' по видам (найдено / нет):', {k: tuple(v) for k, v in sorted(stat.items())})
    uniq = sorted({(k, n) for k, n, _, _ in missing})
    print('нет в ПЛК (%d разных имён):' % len(uniq))
    for k, n in uniq:
        where = ', '.join(f'{f}:{ln}' for kk, nn, f, ln in missing if (kk, nn) == (k, n))
        print(f'  %{k} "{n}"  — {where}')
    print('действия для ПЛК (ID < 1000):')
    for a in sorted(actions):
        print(f'  {a[0]:4d} = {a[0]:02X}h  "{a[1]}"  {a[2]}:{a[3]}')
    if csv_out:
        with open(csv_out, 'w', newline='', encoding='utf-8-sig') as fh:
            w = csv.writer(fh, delimiter=';')
            w.writerow(['вид', 'имя', 'номер в ПЛК', 'комментарий ПЛК', 'файл APP', 'строка'])
            w.writerows(rows)


if __name__ == '__main__':
    main()
