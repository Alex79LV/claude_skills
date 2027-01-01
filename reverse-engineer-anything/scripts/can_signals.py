"""Поиск сигнала внутри кадров CAN по записи шины и независимому эталону (время, значение).

Команды:
  survey LOG                 обзор: ID, период и дрожание, DLC, меняющиеся биты, счётчики, суммы, мультиплексор
  diff   ПОКОЙ ДВИЖЕНИЕ      какие ID и биты ожили при движении
  search LOG ЭТАЛОН.csv      перебор полей (старт, длина 2–32, Intel/Motorola, знак, группы мультиплексора)
  verify LOG2 ЭТАЛОН2.csv    проверка найденного поля на ДРУГОЙ записи: ПОДТВЕРЖДЕНО / ОПРОВЕРГНУТО / НЕ ПРОВЕРЕНО
  dbc    ПОЛЕ.json ...       запись полей в файл DBC
  frames LOG --id X          данные кадров одного ID в hex для crc_guess.py

Только ЧИТАЕТ файлы и пишет JSON/DBC по явному ключу -o; к шине CAN не подключается и ничего не передаёт.
Форматы журнала: candump (-L/-l и экранный с -t a/z/A/d), Vector .asc, PEAK .trc 1.0–3.0, CSV.
Коды выхода: 0 — подтверждено / найдено, 1 — опровергнуто / не найдено, 2 — проверить не удалось
(мало точек, постоянный или монотонный эталон, та же запись, неоднозначность, ошибка входных данных).

Нумерация бит везде как в DBC: бит n = байт n//8, разряд n%8 (0 — младший). Стартовый бит Intel — младший
бит поля, Motorola — СТАРШИЙ. Физическое значение = сырое * масштаб + смещение.
Запаздывание (lag) положительно, когда поле в CAN отстаёт от эталона.
Пороги ниже (R2, g, t, число точек) — выбор автора скрипта, проверенный тестами на синтетике, а не норматив.
"""
from __future__ import annotations

import argparse
import base64
import bisect
import csv
import hashlib
import json
import math
import os
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone

MAX_LEN = 32            # наибольшая длина искомого поля, бит
MIN_R2 = 0.90           # ниже этого R2 кандидата не показываем как найденного
MIN_N_INTERP = 30       # наименьшее число кадров в режиме интерполяции эталона
MIN_N_POINTS = 15       # наименьшее число точек в режиме --points
MAX_SAMPLES = 3000      # больше кадров прореживаем: точности хватает, а время растёт линейно
MONOTONE_R2 = 0.90      # эталон, настолько похожий на прямую от времени, подходит к любому дрейфу
VERIFY_R2 = 0.95        # доля дисперсии нового эталона, объяснённая полем с ПРЕЖНИМ масштабом


class NotChecked(Exception):
    """Проверка невозможна на этих данных; main() превращает её в код выхода 2."""


@dataclass
class Frame:
    """Один кадр данных CAN: время в секундах, шина (строка), ID, признак 29-битного ID, байты данных."""
    t: float
    bus: str
    id: int
    ext: bool
    data: bytes


# ---------------------------------------------------------------- чтение журналов

RE_CANDUMP_LOG = re.compile(r"^\(([^)]+)\)\s+(\S+)\s+([0-9A-Fa-f]{3}|[0-9A-Fa-f]{8})#(\S*)")
RE_CANDUMP_SCR = re.compile(
    r"^\s*\(([^)]+)\)\s+(\S+)\s+(?:(?:TX|RX)\s+\S+(?:\s+\S+)?\s+)?"
    r"([0-9A-Fa-f]{3}|[0-9A-Fa-f]{8})\s+(?:\[(\d+)\]|\{([0-9A-Fa-f])\})\s*(.*)$")


def _candump_time(s: str) -> float:
    """Метка candump -> секунды: «1594172461.968006» либо «2020-12-19 12:04:45.485261» (ключ -t A).

    Дата переводится как UTC: важны только разности, местный пояс записи в файле не указан.
    """
    if "-" in s:
        head, _, frac = s.partition(".")
        dt = datetime.strptime(head.strip(), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        return dt.timestamp() + (float("0." + frac) if frac else 0.0)
    return float(s)


def read_candump(lines, skipped: Counter, delta: bool = False) -> list[Frame]:
    """Читает candump в формате журнала (ID#данные) и экранном (ID [длина] байты).

    delta=True: метки — разности (candump -t d), они складываются. Формат строк у -t d и -t z одинаков,
    поэтому убывание меток без этого ключа считается ошибкой: иначе время было бы неверным молча.
    Кадры ошибок, удалённого запроса и CAN XL пропускаются со счётом в skipped.
    """
    out, acc, last = [], 0.0, None
    for line in lines:
        if not line.strip():
            continue
        m = re.match(r"DROPCOUNT: dropped (\d+) ", line)
        if m:                                   # candump -d: кадры потерял ПК
            skipped["потеряно при записи (DROPCOUNT)"] += int(m[1])
            continue
        m = RE_CANDUMP_LOG.match(line)
        n = None
        if m:
            ts, bus, sid, body = m.groups()
            if "R" in body.upper():
                skipped["удалённый запрос"] += 1
                body = None
            elif body.startswith("#"):          # CAN FD: после ## один hex-разряд флагов
                body = body[2:]
            if body is not None:
                body = body.split("_")[0].replace(".", "")
        else:
            m = RE_CANDUMP_SCR.match(line)
            if not m:
                skipped["строка не разобрана"] += 1
                continue
            ts, bus, sid, n, _dlc, tail = m.groups()
            n = int(n) if n is not None else 8   # {B} — «сырой» DLC 9..15, данных всё равно 8 байт
            if "`" in tail:
                raise NotChecked("candump записан с -S (байты переставлены): перепишите журнал с ключом -L")
            if tail.startswith("remote"):
                skipped["удалённый запрос"] += 1
                body = None
            else:
                body = "".join(tail.split()[:n])
        try:
            t = _candump_time(ts)
            data = bytes.fromhex(body) if body is not None else None
        except ValueError:
            skipped["строка не разобрана"] += 1
            continue
        if n is not None and data is not None and len(data) != n:
            skipped["данных меньше, чем длина"] += 1
            continue
        # Накопление -t d идёт по всем строкам, включая пропущенные ниже кадры
        if delta:
            acc += t
            t = acc
        elif last is not None and t < last - 1.0 - abs(last) * 1e-12:
            raise NotChecked("метки времени убывают: это candump -t d (добавьте --delta) или склейка записей")
        elif last is not None and t < last:
            skipped["метка времени меньше предыдущей"] += 1
        last = t
        if data is None:
            continue
        cid, ext = int(sid, 16), len(sid) == 8
        if ext and cid & 0x20000000:
            skipped["кадр ошибки"] += 1
            continue
        out.append(Frame(t, bus, cid & 0x1FFFFFFF, ext, data))
    # Мелкие разности (-t d) могут не убывать резко; признак — почти все метки меньше секунды и не растут
    if not delta and len(out) > 20:
        down = sum(b.t < a.t for a, b in zip(out, out[1:]))
        if down > len(out) * 0.1:
            raise NotChecked("метки времени не растут: похоже на candump -t d, добавьте ключ --delta")
    return out


def read_asc(lines, skipped: Counter) -> list[Frame]:
    """Читает текстовый журнал Vector .asc: классические кадры и строки CANFD.

    Основание чисел и вид меток берутся из строки «base hex|dec timestamps absolute|relative»;
    relative — разности, их складываем. ID с хвостом x — 29-битный. DLC всегда hex.
    """
    base, relative, acc, out = 16, False, 0.0, []
    for line in lines:
        s = line.split()
        if not s:
            continue
        if s[0].lower() == "base" and len(s) >= 2:
            base = 10 if s[1].lower() == "dec" else 16
            relative = len(s) >= 4 and s[3].lower() == "relative"
            continue
        try:
            t = float(s[0])
        except ValueError:
            continue                            # шапка, комментарии, Begin/End Triggerblock
        if relative:
            acc += t
            t = acc
        try:
            if s[1].upper() == "CANFD":
                bus, sid = s[2], s[4]
                if sid.lower().startswith("errorframe"):
                    skipped["кадр ошибки"] += 1
                    continue
                k = 5 if s[5] in ("0", "1") and s[6] in ("0", "1") else 6   # между ними бывает имя кадра
                n, data = int(s[k + 3]), s[k + 4:]
                if n == 0:
                    skipped["кадр без данных"] += 1
                    continue
                payload = bytes(int(x, 16) for x in data[:n])
            else:
                bus, sid = s[1], s[2]
                if sid.lower().startswith("errorframe"):
                    skipped["кадр ошибки"] += 1
                    continue
                if s[4].lower() == "r":
                    skipped["удалённый запрос"] += 1
                    continue
                if s[4].lower() != "d" or not bus.isdigit():
                    raise ValueError
                n = min(8, int(s[5], 16))
                payload = bytes(int(x, base) for x in s[6:6 + n])
            if len(payload) != n:
                raise ValueError
            ext = sid[-1] in "xX"
            cid = int(sid.rstrip("xX"), base if s[1].upper() != "CANFD" else 16)
        except (ValueError, IndexError):
            skipped["строка не разобрана"] += 1
            continue
        out.append(Frame(t, bus, cid, ext, payload))
    return out


def read_trc(lines, skipped: Counter) -> list[Frame]:
    """Читает PEAK .trc версий 1.0–1.3 и 2.0–3.0. Смещение времени в файле — миллисекунды.

    Версия — из ;$FILEVERSION (нет строки — 1.0), порядок столбцов 2.x/3.0 — из ;$COLUMNS.
    Берутся только кадры данных; ошибки, состояния, события и CAN XL пропускаются со счётом.
    """
    ver, cols, out = "1.0", None, []
    for line in lines:
        s = line.strip()
        if s.startswith(";"):
            if s.upper().startswith(";$FILEVERSION="):
                ver = s.split("=", 1)[1].strip()
            elif s.upper().startswith(";$COLUMNS="):
                cols = s.split("=", 1)[1].strip().split(",")
            continue
        if not s:
            continue
        p = s.split()
        try:
            bus = "1"
            if ver.startswith("1."):
                t = float(p[1]) / 1000.0
                k = 2
                if ver in ("1.2", "1.3"):
                    bus = p[k]
                    k += 1
                if ver != "1.0":
                    kind = p[k]
                    k += 1
                    if kind not in ("Rx", "Tx"):
                        skipped["ошибка или состояние"] += 1
                        continue
                sid = p[k]
                k += 1
                if ver == "1.3":
                    k += 1                      # столбец Reserved
                n, data = int(p[k]), p[k + 1:]
                if sid.upper() == "FFFFFFFF" or data[:1] == ["ERROR"]:
                    skipped["ошибка или состояние"] += 1
                    continue
            else:
                if not cols:
                    raise NotChecked(f".trc версии {ver} без строки ;$COLUMNS")
                pos = {c: i for i, c in enumerate(cols)}
                kind = p[pos["T"]]
                if kind not in ("DT", "FD", "FB", "FE", "BI"):
                    skipped["удалённый запрос" if kind == "RR" else "ошибка, событие или CAN XL"] += 1
                    continue
                t, sid = float(p[pos["O"]]) / 1000.0, p[pos["I"]]
                bus = p[pos["B"]] if "B" in pos else "1"
                n, data = int(p[pos["l" if "l" in pos else "L"]]), p[pos["D"]:]
                if "l" not in pos and kind != "DT":       # L — код длины CAN FD, а не число байт
                    n = (0, 1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 20, 24, 32, 48, 64)[n]
            if data[:1] == ["RTR"]:
                skipped["удалённый запрос"] += 1
                continue
            payload = bytes(int(x, 16) for x in data[:n])
            if len(payload) != n:
                raise ValueError
            out.append(Frame(t, bus, int(sid, 16), len(sid) == 8, payload))
        except (ValueError, IndexError, KeyError):
            skipped["строка не разобрана"] += 1
    return out


def read_csv_log(lines, skipped: Counter) -> list[Frame]:
    """Читает CSV с заголовком. Имена столбцов без учёта регистра:

    время — timestamp/time/t (секунды) или time_ms (миллисекунды); ID — arbitration_id/can_id/id (hex);
    данные — data (байты hex слитно или через пробел) либо d0..d7/b0..b7 (hex); необязательные —
    bus/channel, extended/ext, remote, error, dlc. Данные base64 (python-can) распознаются, если в файле
    есть столбцы extended, remote и error: этот набор пишет CSVWriter python-can.
    Без столбца extended 29-битным считается ID из 8 цифр или больше 0x7FF.
    """
    lines = list(lines)
    if not lines:
        return []
    sep = ";" if lines[0].count(";") > lines[0].count(",") else ","
    rows = csv.reader(lines, delimiter=sep)
    head = [h.strip().lower() for h in next(rows)]

    def col(*names):
        """Номер первого найденного столбца из names или None."""
        return next((head.index(n) for n in names if n in head), None)

    ct, cms = col("timestamp", "time", "t", "time_s"), col("time_ms", "timestamp_ms")
    ci, cd, cb = col("arbitration_id", "can_id", "id"), col("data"), col("bus", "channel")
    ce, cr, cx = col("extended", "ext"), col("remote"), col("error")
    cols_b = [i for i, h in enumerate(head) if re.fullmatch(r"[db]\d+", h)]
    if (ct is None and cms is None) or ci is None or (cd is None and not cols_b):
        raise NotChecked(f"CSV: нужны столбцы времени, id и data (или d0..d7); есть: {', '.join(head)}")
    b64 = cd is not None and ce is not None and cr is not None and cx is not None
    true = ("1", "true")
    out = []
    for r in rows:
        if not r:
            continue
        try:
            if cr is not None and r[cr].strip().lower() in true or cx is not None and r[cx].strip().lower() in true:
                skipped["удалённый запрос или ошибка"] += 1
                continue
            # При разделителе «;» дробная часть может быть через запятую (Excel с русскими настройками)
            t = float(r[cms if ct is None else ct].replace(",", ".")) / (1000.0 if ct is None else 1.0)
            sid = re.sub(r"^0x|h$|x$", "", r[ci].strip().lower())
            cid = int(sid, 16)
            if cd is not None:
                data = base64.b64decode(r[cd], validate=True) if b64 else bytes.fromhex(r[cd].replace(" ", ""))
            else:
                data = bytes(int(r[i], 16) for i in cols_b if i < len(r) and r[i].strip())
            ext = r[ce].strip().lower() in true if ce is not None else (len(sid) == 8 or cid > 0x7FF)
            out.append(Frame(t, r[cb].strip() if cb is not None else "1", cid, ext, data))
        except (ValueError, IndexError):
            skipped["строка не разобрана"] += 1
    return out


def read_log(path: str, delta: bool = False, rel: bool = False) -> tuple[list[Frame], Counter, str]:
    """ЧИТАЕТ журнал, определяя формат по содержимому. Возвращает (кадры по времени, пропуски, формат).

    rel=True вычитает время первого кадра. NotChecked — формат не опознан или не разобрано больше 5% строк:
    выводы по такому журналу относились бы к его случайной части.
    """
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        lines = f.read().splitlines()
    probe = [s for s in lines[:200] if s.strip()]
    skipped: Counter = Counter()
    if path.lower().endswith(".trc") or any(s.startswith(";$FILEVERSION") for s in probe):
        fmt, frames = "trc", read_trc(lines, skipped)
    elif any(re.match(r"\s*base\s+(hex|dec)", s, re.I) for s in probe):
        fmt, frames = "asc", read_asc(lines, skipped)
    elif any(RE_CANDUMP_LOG.match(s) or RE_CANDUMP_SCR.match(s) for s in probe):
        fmt, frames = "candump", read_candump(lines, skipped, delta)
    elif probe and ("," in probe[0] or ";" in probe[0]):
        fmt, frames = "csv", read_csv_log(lines, skipped)
    else:
        raise NotChecked(f"{path}: формат не опознан (нужен candump с метками времени, .asc, .trc или CSV)")
    bad = skipped["строка не разобрана"]
    if not frames:
        raise NotChecked(f"{path}: нет ни одного кадра данных")
    if bad > 0.05 * (len(frames) + bad):
        raise NotChecked(f"{path}: не разобрано строк: {bad} из {len(frames) + bad}")
    frames.sort(key=lambda f: f.t)
    if rel:
        t0 = frames[0].t
        for f in frames:
            f.t -= t0
    return frames, skipped, fmt


def read_reference(path: str, shift: float = 0.0) -> list[tuple[float, float]]:
    """ЧИТАЕТ эталон: CSV «время_с, значение»; строка заголовка и строки с # допустимы.

    Разделитель — запятая, точка с запятой или табуляция; десятичная запятая допустима при двух последних.
    shift прибавляется ко времени. Повторные моменты времени усредняются. Битая строка — ошибка, а не пропуск.
    """
    acc: dict[float, list[float]] = defaultdict(list)
    with open(path, encoding="utf-8-sig") as f:
        for no, line in enumerate(f, 1):
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            p = re.split(r"[;\t]", s) if re.search(r"[;\t]", s) else s.split(",")
            try:
                t, v = (float(x.strip().replace(",", ".")) for x in p[:2])
                if not (math.isfinite(t) and math.isfinite(v)):
                    raise ValueError
            except ValueError:
                if not acc and no <= 3:
                    continue                    # заголовок
                raise NotChecked(f"{path}: строка {no} не «время, значение»: {s[:60]!r}") from None
            acc[t + shift].append(v)
    if len(acc) < 2:
        raise NotChecked(f"{path}: в эталоне меньше двух точек")
    return sorted((t, sum(v) / len(v)) for t, v in acc.items())


# ---------------------------------------------------------------- биты и поля

def field_bits(start: int, length: int, order: str) -> list[int]:
    """Номера бит поля в нумерации DBC от МЛАДШЕГО к старшему.

    order «intel»: start — младший бит, дальше вверх подряд. order «motorola»: start — старший бит; вниз
    до разряда 0 байта, затем к разряду 7 СЛЕДУЮЩЕГО байта («пила»).
    """
    if order == "intel":
        return list(range(start, start + length))
    bits, n = [], start
    for _ in range(length):
        bits.append(n)
        n = n + 15 if n % 8 == 0 else n - 1
    return bits[::-1]


def next_up(n: int, order: str) -> int:
    """Следующий более старший бит поля: Intel — n+1; Motorola — n+1 внутри байта, из разряда 7 в разряд 0
    предыдущего байта (может вернуть отрицательное — поле вышло за начало данных)."""
    return n + 1 if order == "intel" or n % 8 != 7 else n - 15


def next_down(n: int, order: str) -> int:
    """Следующий более младший бит поля (обратная операция к next_up)."""
    return n - 1 if order == "intel" or n % 8 != 0 else n + 15


def extract(data: bytes, bits: list[int], signed: bool) -> int | None:
    """Сырое целое поля или None, если кадр короче поля. signed — дополнительный код."""
    v = 0
    for k, n in enumerate(bits):
        if n // 8 >= len(data):
            return None
        v |= (data[n // 8] >> (n % 8) & 1) << k
    return v - (1 << len(bits)) if signed and bits and v >> (len(bits) - 1) else v


def group_frames(frames: list[Frame], only: set[int] | None = None) -> dict[tuple, list[Frame]]:
    """Кадры по ключу (шина, ID, ext). В группе остаётся самая частая длина данных: у полей единая раскладка."""
    g = defaultdict(list)
    for f in frames:
        if only is None or f.id in only:
            g[(f.bus, f.id, f.ext)].append(f)
    res = {}
    for k, fs in g.items():
        n = Counter(len(f.data) for f in fs).most_common(1)[0][0]
        res[k] = [f for f in fs if len(f.data) == n]
    return dict(sorted(res.items(), key=lambda kv: (kv[0][0], kv[0][1])))


def bit_columns(fs: list[Frame]) -> list[int]:
    """Столбцы бит: элемент n — большое целое, где разряд i равен биту n кадра i.

    Так совместная встречаемость двух бит считается одной операцией & и подсчётом единиц — быстро без numpy.
    """
    nbits = 8 * len(fs[0].data)
    txt = [bin(int.from_bytes(f.data, "little") | 1 << nbits)[3:] for f in reversed(fs)] if nbits else []
    # Строка кадра начинается со старшего бита; zip транспонирует матрицу кадры x биты
    return [int("".join(c), 2) for c in zip(*txt)][::-1]


def flips(col: int, n: int) -> int:
    """Сколько раз бит изменился между соседними кадрами из n."""
    return ((col ^ (col >> 1)) & ((1 << (n - 1)) - 1)).bit_count() if n > 1 else 0


# ---------------------------------------------------------------- счётчики, суммы, мультиплексор

def find_counters(cols: list[int], n: int) -> list[dict]:
    """Счётчики кадров: младший бит меняется почти каждый кадр, следующий — на переносе из предыдущего.

    Порог 90% оставляет место потерянным кадрам и счёту 0..14. Ищет оба порядка байт, счёт вверх и вниз,
    шаг 1, длину от 2 бит; медленные счётчики (раз в несколько кадров) не находит.
    certain=False, если счёт не обернулся через край хотя бы дважды: так же выглядит равномерный ход
    (остывание, движение с постоянной скоростью), и поиск такое поле не исключает.
    """
    if n < 20:
        return []
    mask = (1 << (n - 1)) - 1
    found, used = [], set()
    for lsb in range(len(cols)):
        if lsb in used or flips(cols[lsb], n) < 0.9 * (n - 1):
            continue
        best = None
        for order in ("intel", "motorola"):
            for up in (True, False):
                bits, cur = [lsb], lsb
                while True:
                    nx = next_up(cur, order)
                    if not 0 <= nx < len(cols) or len(bits) >= MAX_LEN:
                        break
                    a, b = cols[cur], cols[nx]
                    # разряд i столбца — кадр i; перенос: бит был 1, стал 0 (счёт вниз — наоборот)
                    carry = (a & ~(a >> 1) if up else ~a & (a >> 1)) & mask
                    flip = (b ^ (b >> 1)) & mask
                    total = (carry | flip).bit_count()
                    if flip.bit_count() == 0 or total == 0 or (carry & flip).bit_count() < 0.8 * total:
                        break
                    bits.append(nx)
                    cur = nx
                # Цепочка переносов ещё не счёт: на коротких записях её даёт и дрожание. Проверяем сам шаг ±1
                vals = [sum((cols[b] >> i & 1) << k for k, b in enumerate(bits)) for i in range(n)]
                step = 1 if up else -1
                good = sum((y - x - step) % (1 << len(bits)) == 0 for x, y in zip(vals, vals[1:]))
                if len(bits) >= 2 and good >= 0.8 * (n - 1) and (best is None or len(bits) > len(best["bits"])):
                    wraps = sum((y < x) == up for x, y in zip(vals, vals[1:]) if x != y)
                    best = {"bits": bits, "order": order, "up": up, "certain": wraps >= 2}
        if best:
            found.append(best)
            used.update(best["bits"])
    return found


def crc8(data: bytes, poly: int, init: int, refl: bool, xorout: int) -> int:
    """CRC-8 по модели Rocksoft, побитово."""
    reg = init
    for b in data:
        reg ^= int(f"{b:08b}"[::-1], 2) if refl else b
        for _ in range(8):
            reg = (reg << 1 ^ poly) & 0xFF if reg & 0x80 else reg << 1 & 0xFF
    return (int(f"{reg:08b}"[::-1], 2) if refl else reg) ^ xorout


CRC8S = {"CRC-8/SAE-J1850": (0x1D, 0xFF, False, 0xFF), "CRC-8/AUTOSAR-8H2F": (0x2F, 0xFF, False, 0xFF),
         "CRC-8": (0x07, 0x00, False, 0x00), "CRC-8/MAXIM": (0x31, 0x00, True, 0x00)}


def find_checksums(fs: list[Frame]) -> list[dict]:
    """Байты, которые на ВСЕХ кадрах равны сумме остальных байт (XOR, суммы, CRC-8; с байтами ID и без).

    У XOR и суммы до нуля каждый байт кадра выражается через остальные, поэтому из нескольких подходящих
    берётся последний меняющийся, затем первый. Копия сигнала (резервный канал) тоже даёт XOR = 0: если байт
    с точностью до постоянной повторяет другой или меняется всего один другой байт, certain=False, и поиск
    такой байт не исключает.
    """
    uniq = list({(f.id, f.data) for f in fs})[:400]
    if len(uniq) < 5 or not uniq[0][1]:
        return []
    size = len(uniq[0][1])
    varying = [i for i in range(size) if len({d[i] for _, d in uniq}) > 1]
    # Проверяем сначала концы кадра: контрольный байт обычно там
    order = sorted(varying, key=lambda i: (i != size - 1, i != 0, -i))

    def algos():
        """Пары (имя, функция от байт без проверяемого)."""
        yield "xor8", lambda d: _xor(d)
        yield "sum8", lambda d: sum(d) & 0xFF
        yield "сумма до 0", lambda d: -sum(d) & 0xFF
        yield "инверсия суммы", lambda d: ~sum(d) & 0xFF
        for name, par in CRC8S.items():
            yield name, lambda d, p=par: crc8(d, *p)

    for i in order:
        for name, fn in algos():
            for with_id in (False, True):
                ok = True
                for cid, d in uniq:
                    rest = (cid.to_bytes(4, "big").lstrip(b"\0") if with_id else b"") + d[:i] + d[i + 1:]
                    if fn(rest) != d[i]:
                        ok = False
                        break
                if ok:
                    copy = any(len({d[i] ^ d[j] for _, d in uniq}) == 1 for j in varying if j != i)
                    return [{"byte": i, "algo": name + (" с байтами ID" if with_id else ""),
                             "certain": len(varying) >= 3 and not (copy and name == "xor8")}]
    return []


def _xor(d: bytes) -> int:
    """XOR всех байт."""
    x = 0
    for b in d:
        x ^= b
    return x


def find_mux(fs: list[Frame]) -> dict | None:
    """Селектор мультиплексора: байт или полубайт, при постоянном значении которого остальные биты почти не меняются.

    Сравнивает долю изменений остальных бит между соседними кадрами вообще и между соседними кадрами с тем же
    значением селектора. Обычный счётчик проверку не проходит: внутри его групп кадры дальше друг от друга,
    и данные меняются сильнее, а не слабее. Возвращает {"start","length","values"} (Intel) или None.
    """
    n = len(fs)
    if n < 40 or not fs[0].data:
        return None
    ints = [int.from_bytes(f.data, "little") for f in fs]
    width = 8 * len(fs[0].data)
    best = None
    for start, length in [(8 * b, 8) for b in range(width // 8)] + [(4 * b, 4) for b in range(width // 4)]:
        mask = (1 << length) - 1 << start
        sel = [v & mask for v in ints]
        cnt = Counter(sel)
        if not 2 <= len(cnt) <= 64 or min(cnt.values()) < 5:
            continue
        if sum(a != b for a, b in zip(sel, sel[1:])) < 0.3 * (n - 1):
            continue                            # селектор переключается часто, режим работы — редко
        rest = ~mask
        glob = sum(((a ^ b) & rest).bit_count() for a, b in zip(ints, ints[1:])) / (n - 1)
        last, tot, k = {}, 0, 0
        for v, s in zip(ints, sel):
            if s in last:
                tot += ((v ^ last[s]) & rest).bit_count()
                k += 1
            last[s] = v
        ratio = tot / k / glob if glob and k else 1.0
        if ratio <= 0.5 and (best is None or ratio < best["ratio"] - 0.02):
            best = {"start": start, "length": length, "order": "intel",
                    "values": sorted(s >> start for s in cnt), "ratio": ratio}
    return best


# ---------------------------------------------------------------- поиск поля

class Samples:
    """Кадры одной группы, совмещённые с эталоном, и статистика их бит.

    Корреляция любого поля выражается через ковариации бит: V = сумма 2^k*b_k. Поэтому достаточно один раз
    посчитать ковариации пар бит и, для каждого запаздывания, ковариацию каждого бита с эталоном.
    """

    def __init__(self, fs: list[Frame], ys: dict[float, list[float]], allowed: set[int], n_ref: int | None = None):
        """fs — кадры-отсчёты; ys — эталон на этих кадрах для каждого запаздывания; allowed — разрешённые биты;
        n_ref — сколько точек эталона на этом участке (независимых ошибок не больше, чем точек)."""
        self.fs, self.n = fs, len(fs)
        self.n_ref = min(self.n, n_ref or self.n)
        self.cols = bit_columns(fs)
        self.allowed = allowed
        self.mean = [c.bit_count() / self.n for c in self.cols]
        self.varies = [0 < m < 1 for m in self.mean]
        self._cov: dict[tuple[int, int], float] = {}
        self.ys: dict[float, list[float]] = {}
        self.vary, self.cby = {}, {}
        # Список кадров с единицей в бите: сумма эталона по нему даёт ковариацию
        self.ones = [[i for i, ch in enumerate(reversed(f"{c:0{self.n}b}")) if ch == "1"] if v else []
                for c, v in zip(self.cols, self.varies)]
        for lag, y in ys.items():
            self.add_lag(lag, y)

    def add_lag(self, lag: float, y: list[float]) -> None:
        """Добавляет запаздывание: значения эталона на тех же кадрах и ковариации бит с ним."""
        m = sum(y) / self.n
        yc = [v - m for v in y]
        self.ys[lag] = y
        self.vary[lag] = sum(v * v for v in yc) / self.n
        self.cby[lag] = [sum(map(yc.__getitem__, o)) / self.n for o in self.ones]

    def cov(self, a: int, b: int) -> float:
        """Ковариация бит a и b (с запоминанием)."""
        key = (a, b) if a < b else (b, a)
        if key not in self._cov:
            self._cov[key] = (self.cols[a] & self.cols[b]).bit_count() / self.n - self.mean[a] * self.mean[b]
        return self._cov[key]

    def stats(self, bits: list[int], signed: bool, lag: float) -> tuple[float, float]:
        """(дисперсия поля, ковариация поля с эталоном) при запаздывании lag."""
        w = weights(len(bits), signed)
        var = sum(w[i] * w[j] * self.cov(a, b) for i, a in enumerate(bits) for j, b in enumerate(bits))
        return var, sum(wi * self.cby[lag][b] for wi, b in zip(w, bits))

    def r2(self, bits: list[int], signed: bool, lag: float) -> float:
        """Доля дисперсии эталона, объяснённая линейной функцией поля."""
        var, c = self.stats(bits, signed, lag)
        return min(1.0, c * c / var / self.vary[lag]) if var > 1e-12 and self.vary[lag] > 0 else 0.0

    def support(self, bits: list[int], signed: bool, lag: float, bit: int, weight: float) -> str:
        """Работает ли бит с тем весом, который ему положен в поле.

        Регрессия эталона на (поле без этого бита) и (вес*бит): у настоящего бита отношение коэффициентов g
        близко к 1, у примыкающего шума — к 0. R2 этого не показывает: лишние младшие биты почти не меняют его.
        Возвращает "yes", "no" (g достоверно не 1) или "unknown" (бит неотличим от остальных или точности не хватает).
        """
        w = weights(len(bits), signed)
        pairs = [(wi, b) for wi, b in zip(w, bits) if b != bit]
        if not pairs or not self.varies[bit]:
            return "unknown"
        v11 = sum(wi * wj * self.cov(a, b) for wi, a in pairs for wj, b in pairs)
        v22 = weight * weight * self.cov(bit, bit)
        v12 = weight * sum(wi * self.cov(b, bit) for wi, b in pairs)
        c1 = sum(wi * self.cby[lag][b] for wi, b in pairs)
        c2 = weight * self.cby[lag][bit]
        det = v11 * v22 - v12 * v12
        if v11 <= 0 or det <= 1e-9 * v11 * v22:
            return "unknown"
        b1, b2 = (c1 * v22 - c2 * v12) / det, (c2 * v11 - c1 * v12) / det
        rss = max(self.vary[lag] - b1 * c1 - b2 * c2, 0.0)
        se2 = math.sqrt(rss * v11 / det / max(self.n - 3, 1))
        if b1 == 0:
            return "no"
        g, se = b2 / b1, se2 / abs(b1)
        if se > 0.25:
            return "unknown"
        if 0.5 < g < 1.5 and g > 4 * se:
            return "yes"
        # Кадры между двумя точками эталона делят его ошибку: настоящая погрешность g больше se. «Нет» — только по ней
        return "unknown" if abs(g - 1) <= 3 * se * math.sqrt(self.n / self.n_ref) else "no"


def weights(length: int, signed: bool) -> list[float]:
    """Веса бит от младшего; у знакового старший бит отрицательный."""
    w = [float(1 << k) for k in range(length)]
    if signed:
        w[-1] = -w[-1]
    return w


def interpolator(ref: list[tuple[float, float]], max_gap: float):
    """Функция эталона от времени: линейная интерполяция; None вне эталона и внутри разрыва больше max_gap, с."""
    ts, vs = [r[0] for r in ref], [r[1] for r in ref]

    def at(t: float) -> float | None:
        """Значение эталона в момент t, с, или None."""
        i = bisect.bisect_right(ts, t)
        if i == 0 or i == len(ts):
            return vs[-1] if i and t == ts[-1] else None
        a, b = ts[i - 1], ts[i]
        return None if b - a > max_gap else vs[i - 1] + (vs[i] - vs[i - 1]) * (t - a) / (b - a)
    return at


def default_gap(ref: list[tuple[float, float]]) -> float:
    """Допустимый разрыв эталона: три медианных интервала между точками."""
    d = sorted(b[0] - a[0] for a, b in zip(ref, ref[1:]))
    return 3.0 * d[len(d) // 2]


def check_reference(ref: list[tuple[float, float]]) -> None:
    """NotChecked, если эталон не может ничего доказать: постоянен или имеет меньше пяти разных значений."""
    vals = {v for _, v in ref}
    if len(vals) == 1:
        raise NotChecked("эталон постоянен: ему соответствует любое поле. Нужно движение с остановками и реверсом")
    if len(vals) < 5:
        raise NotChecked(f"в эталоне всего {len(vals)} разных значения: нужно не меньше 5 уровней")


def time_r2(pts: list[tuple[float, float]]) -> float:
    """Квадрат корреляции значения со временем: близко к 1 — эталон неотличим от дрейфа и медленных счётчиков."""
    return linfit([t for t, _ in pts], [v for _, v in pts])[2]


def linfit(x: list[float], y: list[float]) -> tuple[float, float, float, float]:
    """МНК y = a*x + b. Возвращает (a, b, R2, СКО остатка); постоянный x или y даёт R2 = 0."""
    n = len(x)
    mx, my = sum(x) / n, sum(y) / n
    sxx = sum((v - mx) ** 2 for v in x)
    syy = sum((v - my) ** 2 for v in y)
    sxy = sum((u - mx) * (v - my) for u, v in zip(x, y))
    if sxx == 0 or syy == 0:
        return 0.0, my, 0.0, math.sqrt(syy / n)
    a = sxy / sxx
    return a, my - a * mx, min(1.0, sxy * sxy / sxx / syy), math.sqrt(max(syy - a * sxy, 0.0) / n)


def align(fs: list[Frame], ref, lags: list[float], points: bool, window: float, max_gap: float):
    """Совмещает кадры с эталоном. Возвращает (кадры-отсчёты, {lag: значения эталона}).

    Обычный режим: эталон интерполируется на моменты кадров; берутся кадры, покрытые при ВСЕХ запаздываниях,
    чтобы они сравнивались на одном наборе. points: эталон — отсчёты на удержаниях; к каждому берётся один
    ближайший кадр не дальше window секунд, запаздывание не ищется.
    """
    if points:
        ts = [f.t for f in fs]
        sel, y = [], []
        for t, v in ref:
            i = bisect.bisect_left(ts, t)
            near = min((j for j in (i - 1, i) if 0 <= j < len(ts)), key=lambda j: abs(ts[j] - t), default=None)
            if near is not None and abs(ts[near] - t) <= window:
                sel.append(fs[near])
                y.append(v)
        return sel, {0.0: y}
    at = interpolator(ref, max_gap)
    lo, hi = ref[0][0], ref[-1][0]
    span = [f for f in fs if lo + max(lags) <= f.t <= hi + min(lags)]
    if len(span) > MAX_SAMPLES:
        step = len(span) / MAX_SAMPLES
        span = [span[int(i * step)] for i in range(MAX_SAMPLES)]
    sel, ys = [], {lag: [] for lag in lags}
    for f in span:
        row = [at(f.t - lag) for lag in lags]
        if None not in row:
            sel.append(f)
            for lag, v in zip(lags, row):
                ys[lag].append(v)
    return sel, ys


def score_field(s: Samples, bits: list[int], signed: bool, lag: float) -> tuple[float, float, int]:
    """(оценка, R2, число бит с неверным весом). Оценка = R2 - 0.02 за каждый бит, опровергнутый эталоном."""
    odd = sum(s.support(bits, signed, lag, b, wi) == "no"
              for wi, b in zip(weights(len(bits), signed), bits) if s.varies[b])
    r2 = s.r2(bits, signed, lag)
    return r2 - 0.02 * odd, r2, odd


def polish_lag(at, times: list[float], raw: list[int], lag: float, step: float, cost) -> float:
    """Уточняет запаздывание внутри шага сетки до step/125, сравнивая cost(raw, y) — меньше лучше.

    Без этого ошибка в половину шага, умноженная на скорость движения, больше младших бит поля, и проверка
    этих бит теряет смысл. Моменты, где эталон не покрывает кадры, не рассматриваются.
    """
    if step <= 0:
        return lag
    skip = max(1, len(times) // 800)
    times, raw = times[::skip], raw[::skip]
    best = None
    for h in (step / 5, step / 25, step / 125):
        center = lag
        for k in range(-5, 6):
            g = center + k * h
            y = [at(t - g) for t in times]
            if None in y:
                continue
            c = cost(raw, y)
            if best is None or c < best:
                best, lag = c, g
    return lag


def scan(s: Samples) -> dict[tuple, dict[int, tuple[float, float]]]:
    """Перебор всех полей. Ключ (порядок, знак, старший бит) -> {длина: (лучшее R2, запаздывание)}.

    Поля с постоянным старшим или младшим битом пропускаются: они неотличимы от более короткого. Motorola
    внутри одного байта совпадает с Intel и отдельно не считается.
    """
    res: dict[tuple, dict[int, tuple[float, float]]] = defaultdict(dict)
    nb = len(s.cols)
    lags = list(s.ys)
    for order in ("intel", "motorola"):
        for lsb in range(nb):
            if lsb not in s.allowed or not s.varies[lsb]:
                continue
            bits, var, covy = [lsb], s.cov(lsb, lsb), [s.cby[g][lsb] for g in lags]
            cur = lsb
            while len(bits) < MAX_LEN:
                cur = next_up(cur, order)
                if not 0 <= cur < nb or cur not in s.allowed:
                    break
                w = float(1 << len(bits))
                cvb = sum((1 << k) * s.cov(b, cur) for k, b in enumerate(bits)) if s.varies[cur] else 0.0
                vb = s.cov(cur, cur) if s.varies[cur] else 0.0
                cby = [s.cby[g][cur] for g in lags]
                crossing = cur // 8 != lsb // 8
                if s.varies[cur] and (order == "intel" or crossing):
                    for signed in (False, True):
                        sw = -w if signed else w
                        v = var + 2 * sw * cvb + w * w * vb
                        if v > 1e-9:
                            r, g = max(((c + sw * cb) ** 2 / v / s.vary[lag] if s.vary[lag] > 0 else 0.0, -abs(lag), lag)
                                       for c, cb, lag in zip(covy, cby, lags))[::2]
                            res[(order, signed, cur)][len(bits) + 1] = (min(r, 1.0), g)
                var += 2 * w * cvb + w * w * vb
                covy = [c + w * cb for c, cb in zip(covy, cby)]
                bits.append(cur)
    return res


def best_length(lengths: dict) -> tuple[int, float]:
    """(длина, запаздывание) с наибольшим R2; при равенстве — короче."""
    length, (_, lag) = max(lengths.items(), key=lambda kv: (round(kv[1][0], 9), -kv[0]))
    return length, lag


def down_from(msb: int, length: int, order: str) -> list[int]:
    """Биты поля от младшего к старшему по старшему биту и длине."""
    bits = [msb]
    while len(bits) < length:
        bits.append(next_down(bits[-1], order))
    return bits[::-1]


def refine(s: Samples, order: str, signed: bool, msb: int, length: int, lag: float) -> dict | None:
    """Уточняет нижнюю границу поля с данным старшим битом.

    Начинает с длины наибольшего R2, расширяет вниз, пока биты поддержаны эталоном, затем срезает
    неподдержанные. Штраф за лишнюю ширину — это срез: за примыкающий шум поле длиннее не станет.
    """
    bits = down_from(msb, length, order)
    # Знаковое поле, где два старших бита всегда равны, неотличимо от более короткого: оставляем короткое
    if signed and len(bits) > 2 and s.cols[bits[-1]] == s.cols[bits[-2]]:
        return None
    unknown_low = False
    pending, cur = [], bits[0]
    while len(bits) + len(pending) < MAX_LEN:
        cur = next_down(cur, order)
        if not 0 <= cur < len(s.cols) or cur not in s.allowed:
            break
        pending.append(cur)
        if not s.varies[cur]:
            continue                            # постоянный бит: решат биты ниже него
        v = s.support(bits, signed, lag, cur, 2.0 ** -len(pending))
        if v != "yes":
            unknown_low = v == "unknown"
            break
        bits = pending[::-1] + bits
        pending = []
    while len(bits) > 2:
        v = s.support(bits, signed, lag, bits[0], 1.0) if s.varies[bits[0]] else "const"
        if v == "yes":
            break
        unknown_low = v == "unknown" or (v == "const" and unknown_low)
        bits = bits[1:]
    score, r2, odd = score_field(s, bits, signed, lag)
    return {"bits": bits, "order": order, "signed": signed, "lag": lag, "r2": r2, "unsupported": odd,
            "score": score, "low_unknown": unknown_low}


def width_limits(s: Samples, c: dict) -> tuple[int, int]:
    """(наибольшая неотличимая длина вверх, число постоянных бит под полем).

    Вверх поле можно продлить битами, которые не меняют значения: всегда 0 у беззнакового, копия знака у
    знакового. Их принадлежность полю эта запись не решает.
    """
    bits, n = c["bits"], len(c["bits"])
    top, cur = s.cols[bits[-1]], bits[-1]
    while n < MAX_LEN:
        cur = next_up(cur, c["order"])
        if not 0 <= cur < len(s.cols) or cur not in s.allowed:
            break
        if s.cols[cur] != (top if c["signed"] else 0):
            break
        n += 1
    low, cur = 0, bits[0]
    while True:
        cur = next_down(cur, c["order"])
        if not 0 <= cur < len(s.cols) or cur not in s.allowed or s.varies[cur]:
            break
        low += 1
    return n, low


def high_const(s: Samples, c: dict) -> list[int]:
    """Значения постоянных бит вплотную над беззнаковым полем, от младшего; пусто, если среди них нет единиц.

    Постоянная 1 над полем (сырое 300…400: бит 8 всегда 1) может быть его старшим битом, ушедшим в смещение.
    Нули учитывает length_max, здесь они нужны только вместе с единицами.
    """
    vals, cur = [], c["bits"][-1]
    while not c["signed"] and len(c["bits"]) + len(vals) < MAX_LEN:
        cur = next_up(cur, c["order"])
        if not 0 <= cur < len(s.cols) or cur not in s.allowed or s.varies[cur]:
            break
        vals.append(int(s.mean[cur]))
    return vals if 1 in vals else []


def finish(c: dict, s: Samples) -> dict:
    """Дополняет кандидата масштабом, смещением и границами ширины; поля готовы для JSON."""
    raw = [extract(f.data, c["bits"], c["signed"]) for f in s.fs]
    lag = c["lag"]
    scale, offset, r2, sigma = linfit(raw, s.ys[lag])
    wide, low = width_limits(s, c)
    high = high_const(s, c)
    same_byte = len({b // 8 for b in c["bits"]}) == 1
    # Поле в одном байте продолжается вверх по-разному: запоминаем постоянные биты и по другому порядку байт
    other = []
    if same_byte:
        o = dict(c, order="motorola" if c["order"] == "intel" else "intel")
        other = high_const(s, o) or [0] * (width_limits(s, o)[0] - len(c["bits"]))
    y = s.ys[c["lag"]]
    return {"start": c["bits"][0] if c["order"] == "intel" else c["bits"][-1], "length": len(c["bits"]),
            "order": c["order"], "signed": c["signed"], "scale": scale, "offset": offset, "lag": round(lag, 6),
            "r2": r2, "score": r2 - 0.02 * c["unsupported"], "sigma": sigma, "n": s.n,
            "ref_min": min(y), "ref_max": max(y), "raw_min": min(raw), "raw_max": max(raw),
            "length_min": len(c["bits"]), "length_max": wide, "high_const": high, "other_high": other, "const_low_bits": low,
            "order_proven": not same_byte, "sign_proven": c["signed"] or (wide == len(c["bits"]) and not high),
            "unsupported_bits": c["unsupported"], "low_bits_unknown": c["low_unknown"]}


def field_of(c: dict) -> list[int]:
    """Биты поля из словаря кандидата (JSON)."""
    return field_bits(c["start"], c["length"], c["order"])


def search(frames: list[Frame], ref, a) -> tuple[list[dict], list[str]]:
    """Ищет поля по эталону во всех группах ID. Возвращает (кандидаты по убыванию оценки, замечания).

    a — параметры: max_lag, lag_step, max_gap, window, points, min_n, mux, include_suspects.
    NotChecked — ни в одной группе не хватило кадров, покрытых эталоном.
    """
    check_reference(ref)
    k = int(round(a.max_lag / a.lag_step)) if a.lag_step > 0 and not a.points else 0
    lags = [round(i * a.lag_step, 9) for i in range(-k, k + 1)]
    cands, notes, enough, best_n = [], [], 0, 0
    for key, fs in group_frames(frames, a.ids).items():
        if not fs[0].data or len({f.data for f in fs}) < 2:
            continue
        banned: set[int] = set()
        if not a.include_suspects:
            for cn in find_counters(bit_columns(fs), len(fs)):
                if not cn["certain"]:
                    continue
                banned.update(cn["bits"])
                notes.append(f"{fmt_id(key)}: исключён счётчик, биты {bits_text(cn['bits'])}")
            for cs in find_checksums(fs):
                if cs["certain"]:
                    banned.update(range(8 * cs["byte"], 8 * cs["byte"] + 8))
                    notes.append(f"{fmt_id(key)}: исключена контрольная сумма, байт {cs['byte']} ({cs['algo']})")
        mux = parse_mux(a.mux, fs)
        groups = [(None, fs)]
        if mux:
            sel = field_bits(mux["start"], mux["length"], mux["order"])
            # Селектор мог быть принят за счётчик кадров: для групп это не важно, он в них постоянен
            by = defaultdict(list)
            for f in fs:
                by[extract(f.data, sel, False)].append(f)
            groups += [(v, by[v]) for v in sorted(by)]
            notes.append(f"{fmt_id(key)}: мультиплексор, старт {mux['start']} длина {mux['length']}, "
                         f"значения {', '.join(map(str, sorted(by)))}")
            if a.mux != "auto":
                banned.update(sel)              # угаданный селектор может оказаться самим сигналом: не исключаем
        whole = False
        for mv, gfs in groups:
            if mv is not None and whole:
                break
            smp, ys = align(gfs, ref, lags, a.points, a.window, a.max_gap)
            best_n = max(best_n, len(smp))
            if len(smp) < a.min_n:
                continue
            if max(ys[lags[len(lags) // 2]]) == min(ys[lags[len(lags) // 2]]):
                continue
            enough += 1
            s = Samples(smp, ys, set(range(8 * len(smp[0].data))) - banned - (set() if mv is None else set(sel)),
                        sum(smp[0].t - a.max_lag <= t <= smp[-1].t + a.max_lag for t, _ in ref))
            anchors = scan(s)
            tops = sorted(((max(r for r, _ in L.values()), key2) for key2, L in anchors.items()),
                          key=lambda t: -t[0])
            tops = [t for t in tops if t[0] >= max(0.5, tops[0][0] - 0.15)][:80] if tops else []
            local, fine = [], []
            at = None if a.points else interpolator(ref, a.max_gap)
            for _, (order, signed, msb) in tops:
                length, lag = best_length(anchors[(order, signed, msb)])
                mine = set(down_from(msb, length, order))
                # Точное запаздывание ищется один раз на семейство перекрывающихся полей, по лучшему из них
                known = next((g for b, g in fine if b & mine), None)
                if known is None and at:
                    bits = down_from(msb, length, order)
                    known = polish_lag(at, [f.t for f in smp], [extract(f.data, bits, signed) for f in smp],
                                       lag, a.lag_step, lambda r, y: -linfit(r, y)[2])
                    y = [at(f.t - known) for f in smp]
                    if None in y:
                        known = lag
                    elif known not in s.ys:
                        s.add_lag(known, y)
                    fine.append((mine, known))
                c = refine(s, order, signed, msb, length, lag if known is None else known)
                if c:
                    local.append(c)
            # В группе с общими битами оставляем лучшего: остальные — его обрезки и продления
            local.sort(key=lambda c: (-round(c["score"], 6), c["signed"], c["order"], -len(c["bits"])))
            kept: list[dict] = []
            for c in local:
                if all(not set(c["bits"]) & set(o["bits"]) for o in kept):
                    kept.append(c)
            for c in kept[:10]:
                d = finish(c, s)
                d.update(bus=key[0], id=key[1], ext=key[2], dlc=len(smp[0].data),
                         mux=dict(mux, value=mv, values=None) if mv is not None else None)
                cands.append(d)
                # У шумного сигнала младшие биты похожи на селектор: при их постоянстве почти стоят и остальные биты,
                # и контрольная сумма. Деление на группы разорвало бы такое поле на обрывки по 2 бита
                if mv is None and mux and a.mux == "auto" and d["score"] >= MIN_R2 and set(sel) & set(c["bits"]):
                    whole = True
                    notes.append(f"{fmt_id(key)}: мультиплексор отвергнут: его биты — часть найденного поля")
    if not enough:
        raise NotChecked(f"мало данных: лучший ID дал {best_n} отсчётов, покрытых эталоном, нужно {a.min_n}. "
                         "Проверьте общее начало времени (--ref-shift, --rel), разрывы (--max-gap), длину записи")
    cands.sort(key=lambda c: (-round(c["score"], 4), c["mux"] is not None, -c["n"]))
    # Поле, видимое во всём ID, не повторяем для каждого значения мультиплексора
    out: list[dict] = []
    for c in cands:
        if not any(o["id"] == c["id"] and o["bus"] == c["bus"] and set(field_of(o)) & set(field_of(c))
                   and (o["mux"] is None or c["mux"] is None) for o in out):
            out.append(c)
    return out, notes


def parse_mux(spec: str, fs: list[Frame]) -> dict | None:
    """«auto» — find_mux; «none» — нет; «СТАРТ:ДЛИНА[:motorola]» — заданный пользователем селектор."""
    if spec == "none":
        return None
    if spec == "auto":
        return find_mux(fs)
    try:
        p = spec.split(":")
        m = {"start": int(p[0]), "length": int(p[1]), "order": p[2] if len(p) > 2 else "intel"}
        if m["order"] not in ("intel", "motorola") or not 1 <= m["length"] <= 16:
            raise ValueError
    except (ValueError, IndexError):
        raise NotChecked(f"--mux: ожидается auto, none или СТАРТ:ДЛИНА[:motorola], получено {spec!r}") from None
    bits = field_bits(m["start"], m["length"], m["order"])
    return m if 0 <= min(bits) and max(bits) < 8 * len(fs[0].data) else None


# ---------------------------------------------------------------- проверка поля

def evaluate(frames: list[Frame], ref, c: dict, a) -> dict:
    """Применяет поле c с ПРЕЖНИМИ масштабом и смещением к другой записи; подбирает только запаздывание.

    Возвращает r2_fixed (1 - SSE/SST при прежнем масштабе), p95 (95-й процентиль модуля ошибки, единицы
    эталона), lag, n, lag_edge (лучшее запаздывание на краю --max-lag: совмещение не достигнуто) и свободную
    подгонку (refit_scale, refit_offset, refit_r2) для диагноза.
    """
    key = (c["id"], c["ext"])
    bits = field_of(c)
    fs = [f for f in frames if (f.id, f.ext) == key]
    if not fs:
        raise NotChecked(f"во второй записи нет кадров с ID {fmt_id(('', c['id'], c['ext']))}")
    buses = {f.bus for f in fs}
    if len(buses) > 1:
        if c["bus"] not in buses:
            raise NotChecked("ID есть на нескольких шинах, а имя шины из поиска не совпало: оставьте в журнале одну")
        fs = [f for f in fs if f.bus == c["bus"]]
    if c.get("mux"):
        m = c["mux"]
        sel = field_bits(m["start"], m["length"], m["order"])
        fs = [f for f in fs if extract(f.data, sel, False) == m["value"]]
    fs = [f for f in fs if max(bits) // 8 < len(f.data)]
    k = int(round(a.max_lag / a.lag_step)) if a.lag_step > 0 and not a.points else 0
    lags = [i * a.lag_step for i in range(-k, k + 1)]
    smp, ys = align(fs, ref, lags, a.points, a.window, a.max_gap)
    if len(smp) < a.min_n:
        raise NotChecked(f"мало данных: {len(smp)} отсчётов поля, покрытых эталоном, нужно {a.min_n}")
    raw = [extract(f.data, bits, c["signed"]) for f in smp]
    best = None
    for lag, y in ys.items():
        err = [r * c["scale"] + c["offset"] - v for r, v in zip(raw, y)]
        sse = sum(e * e for e in err)
        if best is None or sse < best[0]:
            best = (sse, lag, y, err)
    if not a.points:
        at = interpolator(ref, a.max_gap)
        g = polish_lag(at, [f.t for f in smp], raw, best[1], a.lag_step,
                       lambda r, y: sum((x * c["scale"] + c["offset"] - v) ** 2 for x, v in zip(r, y)))
        y = [at(f.t - g) for f in smp]
        if None not in y:
            err = [r * c["scale"] + c["offset"] - v for r, v in zip(raw, y)]
            best = min(best, (sum(e * e for e in err), g, y, err), key=lambda t: t[0])
    sse, lag, y, err = best
    my = sum(y) / len(y)
    sst = sum((v - my) ** 2 for v in y)
    fits = [(*linfit(raw, yy), g) for g, yy in ys.items()]
    fit = max(fits, key=lambda t: t[2])
    e = sorted(abs(v) for v in err)
    return {"n": len(smp), "lag": lag, "r2_fixed": 1 - sse / sst if sst > 0 else 0.0,
            "p95": e[min(len(e) - 1, int(0.95 * len(e)))], "span": max(y) - min(y),
            "levels": len(set(y)), "raw_range": (min(raw), max(raw)), "refit_scale": fit[0], "refit_offset": fit[1], "refit_r2": fit[2],
            "time_r2": time_r2([(f.t, v) for f, v in zip(smp, y)]),
            "lag_edge": k > 0 and abs(lag) >= a.max_lag - a.lag_step / 2}


def variants(frames, c: dict) -> list[dict]:
    """То же поле другой ширины, знака или порядка байт в пределах, не решённых поиском, — только отличимые здесь.

    Поиск не видел бит, которые на его записи не менялись (length_min…length_max, high_const, а у поля в одном
    байте — и other_high). Масштаб прежний; смещение исправляется на постоянные единицы, которые поиск отнёс к нему.
    """
    fs = [f for f in frames if (f.id, f.ext) == (c["id"], c["ext"]) and max(field_of(c)) // 8 < len(f.data)]
    fs = fs[::max(1, len(fs) // 500)]
    base, out, seen = field_of(c), [], set()
    low, high = c.get("length_min", c["length"]), c.get("high_const") or []
    # (порядок, биты наименьшего поля, наибольшая длина, значения постоянных бит сразу над нынешней длиной)
    ways = [(c["order"], base[:low], max(c.get("length_max", c["length"]), low + len(high)), high[c["length"] - low:])]
    if c.get("other_high") and c["length"] == low:
        ways.append(("motorola" if c["order"] == "intel" else "intel", base, low + len(c["other_high"]), c["other_high"]))
    for order, bits, top, above in ways:
        while True:
            for sg in ((True,) if c["signed"] else (False, True)):
                # Вклад постоянных единиц: у знакового поля старший бит весит отрицательно
                w = weights(len(bits), sg)
                add = sum(v * w[len(base) + i] for i, v in enumerate(above[:max(0, len(bits) - len(base))]))
                sig = tuple(None if (v := extract(f.data, bits, sg)) is None else v - add for f in fs)
                if sig not in seen:
                    seen.add(sig)
                    if (bits, sg) != (base, c["signed"]):
                        out.append(dict(c, length=len(bits), signed=sg, order=order, offset=c["offset"] - add * c["scale"],
                                        start=bits[0] if order == "intel" else bits[-1]))
            nx = next_up(bits[-1], order)
            if len(bits) >= top or nx < 0 or any(nx // 8 >= len(f.data) for f in fs):
                break
            bits = bits + [nx]
    return out


def clock_shift(frames, ref, c: dict, a) -> float | None:
    """Запаздывание вне --max-lag, с, при котором форма поля совпадает с эталоном (R2 >= VERIFY_R2), или None.

    Грубый перебор по 300 кадрам с шагом 0.1 с. Общий участок — не меньше половины кадров и не монотонный: на
    коротком участке два разных прохода совпадают случайно.
    """
    if a.points:
        return None
    bits, at = field_of(c), interpolator(ref, a.max_gap)
    fs = [f for f in frames if (f.id, f.ext) == (c["id"], c["ext"]) and max(bits) // 8 < len(f.data)]
    if c.get("mux"):
        m = c["mux"]
        sel = field_bits(m["start"], m["length"], m["order"])
        fs = [f for f in fs if extract(f.data, sel, False) == m["value"]]
    fs = fs[::max(1, len(fs) // 300)]
    pts = [(f.t, extract(f.data, bits, c["signed"])) for f in fs]
    reach = int((fs[-1].t - fs[0].t) * 10) if fs else 0
    best = (VERIFY_R2, None)
    for i in range(-reach, reach + 1):
        lag = i / 10
        if abs(lag) <= a.max_lag:
            continue
        on = [(t, r, y) for t, r in pts if (y := at(t - lag)) is not None]
        if len(on) < max(20, len(pts) / 2):
            continue
        r2 = linfit([r for _, r, _ in on], [y for _, _, y in on])[2]
        if r2 > best[0] and time_r2([(t, y) for t, _, y in on]) <= MONOTONE_R2:
            best = (r2, lag)
    return best[1]


def verdict(frames, ref, c: dict, a) -> tuple[int, str, dict]:
    """Приговор полю на новой записи: (код выхода, текст, числа).

    Не проверено: эталон постоянен, монотонен или прошёл меньше 30% размаха, на котором поле найдено.
    Подтверждено: R2 с прежним масштабом не ниже VERIFY_R2 и 95% ошибок не больше допуска.
    Опровержение выносится, только если расхождение не объясняют ширина или знак, которых поиск не видел, и
    несовмещённые часы: иначе это «не проверено».
    Допуск по умолчанию — 2% размаха эталона при поиске. СКО поиска в допуск не входит намеренно: иначе похожий
    чужой сигнал с большим остатком сам расширил бы себе допуск. Если форма и масштаб сошлись, а ошибка больше
    допуска ПО УМОЛЧАНИЮ, это «не проверено»: виноват либо грубый эталон, либо похожий сигнал — решает --tol.
    """
    check_reference(ref)
    e = evaluate(frames, ref, c, a)
    span0 = c.get("ref_max", 0) - c.get("ref_min", 0)
    if e["span"] == 0 or e["levels"] < 5:
        raise NotChecked("эталон на покрытом участке постоянен или имеет меньше 5 значений")
    if span0 > 0 and e["span"] < 0.3 * span0:
        raise NotChecked(f"эталон прошёл {e['span']:.4g} — меньше 30% размаха поиска ({span0:.4g})")
    if e["time_r2"] > MONOTONE_R2:
        raise NotChecked("эталон почти линеен по времени: ему соответствует любой дрейф. Нужен реверс")
    tol = a.tol if a.tol is not None else 0.02 * (span0 or e["span"])
    e["tol"] = tol
    if e["r2_fixed"] >= VERIFY_R2 and e["p95"] <= tol:
        return 0, "ПОДТВЕРЖДЕНО", e
    # Ширину перебираем по прореженным кадрам, полный расчёт — только для похожих: иначе перебор идёт десятки секунд
    own = [f for f in frames if (f.id, f.ext) == (c["id"], c["ext"])]
    thin = own[::max(1, len(own) // 400)]
    for w in variants(frames, c):
        try:
            if evaluate(thin, ref, w, a)["r2_fixed"] < MIN_R2:
                continue
            x = evaluate(frames, ref, w, a)
        except NotChecked:
            continue
        if x["r2_fixed"] >= VERIFY_R2 and x["p95"] <= tol:
            raise NotChecked(f"поле {c['start']}|{c['length']} не подходит, но {w['start']}|{w['length']} {w['order']}"
                             f"{' со знаком' if w['signed'] else ''} с прежним масштабом подходит: на записи поиска эти биты "
                             "не менялись. Повторите search на этой записи, verify — на третьей")
    if e["refit_r2"] < VERIFY_R2 or e["lag_edge"]:
        lag = clock_shift(frames, ref, c, a)
        if lag is not None:
            raise NotChecked(f"форма совпадает при запаздывании около {lag:.1f} с, вне --max-lag: часы журнала и эталона "
                             f"не совмещены. Если это сдвиг часов — добавьте {lag:.1f} к --ref-shift")
        # Слабая связь на самом краю — признак сдвига, которого перебор не достал; у чужого поля её нет
        if e["lag_edge"] and e["refit_r2"] >= 0.1:
            raise NotChecked(f"лучшее запаздывание {e['lag']:.3f} с — на краю --max-lag: сначала совместите часы (--ref-shift)")
    # Расхождение прямых «прежний масштаб» и «новая подгонка» на краях пройденного диапазона сырых значений
    drift = max(abs((e["refit_scale"] - c["scale"]) * r + e["refit_offset"] - c["offset"]) for r in e["raw_range"])
    if a.tol is None and e["r2_fixed"] >= VERIFY_R2 and drift <= tol:
        raise NotChecked(f"форма и масштаб сошлись (R2={e['r2_fixed']:.4f}), но 95% ошибок до {e['p95']:.4g} при допуске "
                         f"{tol:.4g}: это грубый эталон или похожий чужой сигнал. Задайте --tol по погрешности эталона")
    why = []
    if e["refit_r2"] >= VERIFY_R2 and drift <= tol:
        why.append("форма и масштаб сошлись, ошибка велика")
    elif e["refit_r2"] >= VERIFY_R2:
        why.append(f"форма совпала, но масштаб или смещение другие: {e['refit_scale']:.6g} и {e['refit_offset']:.6g} "
                   f"вместо {c['scale']:.6g} и {c['offset']:.6g}")
    else:
        why.append(f"форма не совпала: R2 даже со свободным масштабом {e['refit_r2']:.3f}")
    if e["p95"] > tol:
        why.append(f"95% ошибок до {e['p95']:.4g}, допуск {tol:.4g}")
    return 1, "ОПРОВЕРГНУТО: " + "; ".join(why), e


# ---------------------------------------------------------------- DBC

def num(x: float) -> str:
    """Число для DBC: до 10 значащих цифр, точка, без «-0»."""
    s = f"{x:.10g}"
    return "0" if s == "-0" else s


def doubts(c: dict) -> str:
    """Оговорки поля для комментария DBC: подтверждение значений их не снимает. parse_dbc читает их обратно."""
    low, top = c.get("length_min", c["length"]), c.get("length_max", c["length"])
    return ((f"; length {low}..{top} not distinguished" if top > low else "")
            + (f"; constant bits {''.join(map(str, c['high_const']))} above, length and offset not proven"
               if c.get("high_const") else "")
            + (f"; byte order not proven, other order bits {''.join(map(str, c['other_high']))}" if c.get("other_high") else "")
            + ("; low boundary not proven" if c.get("low_bits_unknown") else ""))


def make_dbc(fields: list[dict]) -> str:
    """Текст DBC из полей (словари search/verify с ключом name, необязательными unit и message).

    ValueError: плохое имя, нулевой масштаб, поле вне данных, одинаковые имена или пересечение полей,
    которые могут встретиться в одном кадре. Диапазон [0|0] — «не задан»: наблюдаемый размах не предел сигнала.
    """
    msgs = defaultdict(list)
    for c in fields:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,31}", c.get("name") or ""):
            raise ValueError(f"имя сигнала {c.get('name')!r}: латиница, цифры и _, до 32 знаков (ключ --name)")
        if not c["scale"]:
            raise ValueError(f"{c['name']}: масштаб 0 в DBC запрещён")
        bits = field_of(c)
        if min(bits) < 0 or max(bits) >= 8 * c["dlc"]:
            raise ValueError(f"{c['name']}: поле выходит за {c['dlc']} байт данных")
        msgs[(c["id"], c["ext"])].append(c)
    out = ['VERSION ""', "", "NS_ :", "", "BS_:", "", "BU_:", ""]
    notes = []
    for (cid, ext), cs in sorted(msgs.items()):
        did = cid | (1 << 31 if ext else 0)
        names = [c["name"] for c in cs]
        if len(set(names)) != len(names):
            raise ValueError(f"ID {cid:X}: повторяются имена сигналов")
        for i, x in enumerate(cs):
            for y in cs[i + 1:]:
                apart = x.get("mux") and y.get("mux") and x["mux"]["value"] != y["mux"]["value"]
                if set(field_of(x)) & set(field_of(y)) and not apart:
                    raise ValueError(f"ID {cid:X}: поля {x['name']} и {y['name']} пересекаются")
        muxes = {(c["mux"]["start"], c["mux"]["length"], c["mux"]["order"]) for c in cs if c.get("mux")}
        if len(muxes) > 1:
            raise ValueError(f"ID {cid:X}: больше одного селектора мультиплексора")
        out.append(f"BO_ {did} {cs[0].get('message') or f'MSG_{cid:X}'}: {max(c['dlc'] for c in cs)} Vector__XXX")
        for st, ln, order in muxes:
            out.append(f' SG_ Mux M : {st}|{ln}@{int(order == "intel")}+ (1,0) [0|0] "" Vector__XXX')
        for c in cs:
            m = f" m{c['mux']['value']}" if c.get("mux") else ""
            unit = (c.get("unit") or "").replace('"', "'")
            out.append(f" SG_ {c['name']}{m} : {c['start']}|{c['length']}@{int(c['order'] == 'intel')}"
                       f"{'-' if c['signed'] else '+'} ({num(c['scale'])},{num(c['offset'])}) [0|0] "
                       f'"{unit}" Vector__XXX')
            k = c.get("check") or {}
            if c.get("edited"):
                state = "EDITED after the search or verification, run verify --dbc"
            elif c.get("verified"):
                state = f"verified on a second recording, n={k.get('n', 0)}, p95 error {k.get('p95', 0):.3g}, tolerance {k.get('tol', 0):.3g}"
            else:
                state = "CANDIDATE, not verified"
            fp = f"; search data {c['log_fp']} {c['ref_fp']}" if c.get("log_fp") and c.get("ref_fp") else ""
            notes.append(f'CM_ SG_ {did} {c["name"]} "{state}{doubts(c)}{fp}";')
        out.append("")
    return "\n".join(out + notes) + "\n"


def parse_dbc(text: str) -> list[dict]:
    """Читает из DBC целочисленные сигналы (BO_ и SG_) в словари полей; из комментариев, записанных make_dbc, —
    оговорки и отпечатки данных поиска. Расширенное мультиплексирование
    (SG_MUL_VAL_) и сигналы float/double (SIG_VALTYPE_) не поддержаны: о них — NotChecked."""
    if re.search(r"^\s*(SG_MUL_VAL_|SIG_VALTYPE_)\s+\d", text, re.M):
        raise NotChecked("DBC с расширенным мультиплексором или float: используйте cantools")
    out, cur, mux = [], None, {}
    for line in text.splitlines():
        m = re.match(r"\s*BO_\s+(\d+)\s+(\w+)\s*:\s*(\d+)", line)
        if m:
            did = int(m[1])
            cur = {"id": did & 0x1FFFFFFF, "ext": bool(did >> 31), "message": m[2], "dlc": int(m[3])}
            continue
        m = re.match(r"\s*SG_\s+(\w+)\s*(M|m\d+)?\s*:\s*(\d+)\|(\d+)@([01])([+-])\s*\(([^,]+),([^)]+)\)"
                     r'\s*\[[^]]*\]\s*"([^"]*)"', line)
        if m and cur:
            c = dict(cur, bus="", name=m[1], start=int(m[3]), length=int(m[4]),
                     order="intel" if m[5] == "1" else "motorola", signed=m[6] == "-",
                     scale=float(m[7]), offset=float(m[8]), unit=m[9], mux=None)
            if m[2] == "M":
                mux[(cur["id"], cur["ext"])] = {"start": c["start"], "length": c["length"], "order": c["order"]}
            elif m[2]:
                c["mux"] = {"value": int(m[2][1:])}
            out.append(c)
    notes = {(int(m[1]), m[2]): m[3] for m in re.finditer(r'^CM_ SG_ (\d+) (\w+) "([^"]*)"', text, re.M)}
    for c in out:
        if c["mux"]:
            c["mux"] |= mux[(c["id"], c["ext"])]
        note = notes.get((c["id"] | (1 << 31 if c["ext"] else 0), c["name"]), "")
        if m := re.search(r"length (\d+)\.\.(\d+) not distinguished", note):
            c["length_min"], c["length_max"] = int(m[1]), int(m[2])
        if m := re.search(r"constant bits ([01]+) above", note):
            c["length_min"], c["high_const"] = c.get("length_min", c["length"]), [int(x) for x in m[1]]
        if m := re.search(r"byte order not proven, other order bits ([01]+)", note):
            c["order_proven"], c["other_high"] = False, [int(x) for x in m[1]]
        c["low_bits_unknown"] = "low boundary not proven" in note
        if m := re.search(r"search data ([0-9a-f]{16}) ([0-9a-f]{16})", note):
            c["log_fp"], c["ref_fp"] = m[1], m[2]
    return out


# ---------------------------------------------------------------- печать и команды

def fmt_id(key: tuple) -> str:
    """ID для вывода: 3 или 8 hex-цифр, перед ним шина, если она названа."""
    bus, cid, ext = key
    return (f"{bus}:" if bus else "") + (f"{cid:08X}" if ext else f"{cid:03X}")


def bits_text(bits: list[int]) -> str:
    """Список номеров бит диапазонами: 0-3, 12."""
    b, out = sorted(bits), []
    for n in b:
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(f"{x}-{y}" if x != y else str(x) for x, y in out)


def protocol_hint(cid: int, ext: bool, fs: list[Frame]) -> str:
    """Подсказка известного протокола по ID: J1939 (PGN и адрес) для 29 бит, CANopen для 11 бит. Не доказательство."""
    if ext:
        pf, ps = cid >> 16 & 0xFF, cid >> 8 & 0xFF
        pgn = (cid >> 24 & 3) << 16 | pf << 8 | (ps if pf >= 240 else 0)
        return f"J1939? PGN {pgn} SA {cid & 0xFF}" + (f" DA {ps}" if pf < 240 else "")
    node = cid & 0x7F
    if 0x701 <= cid <= 0x77F and all(len(f.data) == 1 and f.data[0] & 0x7F in (0, 4, 5, 0x7F) for f in fs):
        return f"CANopen? heartbeat узла {node}"
    if 0x581 <= cid <= 0x67F and node and len(fs[0].data) == 8:
        return f"CANopen? SDO {'ответ' if cid < 0x600 else 'запрос'}, узел {node}"
    return ""


def cmd_survey(a) -> int:
    """Печатает обзор журнала. Всегда 0, если журнал прочитан."""
    frames, skipped, fmt = read_log(a.log, a.delta, a.rel)
    dur = frames[-1].t - frames[0].t
    print(f"формат {fmt}, кадров {len(frames)}, {dur:.3f} с, пропущено: {dict(skipped) or 'нет'}")
    full = defaultdict(list)
    for f in frames:
        full[(f.bus, f.id, f.ext)].append(f)
    for key, fs in group_frames(frames, a.ids).items():
        every = full[key]
        d = sorted(y.t - x.t for x, y in zip(every, every[1:]))
        per = (f"период {d[len(d) // 2] * 1e3:.2f} мс (5–95%: {d[len(d) // 20] * 1e3:.2f}…"
               f"{d[len(d) * 19 // 20] * 1e3:.2f})" if d else "один кадр")
        dl = Counter(len(f.data) for f in every)
        print(f"\n{fmt_id(key)}  n={len(every)}  {per}  DLC {', '.join(f'{k}×{v}' for k, v in sorted(dl.items()))}"
              f"  {protocol_hint(key[1], key[2], every)}")
        cols, n = bit_columns(fs), len(fs)
        ch = [i for i, c in enumerate(cols) if 0 < c.bit_count() < n]
        print(f"  меняются биты: {bits_text(ch) or 'нет'}")
        for c in find_counters(cols, n):
            print(f"  счётчик? биты {bits_text(c['bits'])}, {c['order']}, {'вверх' if c['up'] else 'вниз'}"
                  + ("" if c["certain"] else " — или равномерный ход: счёт не обернулся дважды"))
        for c in find_checksums(fs):
            print(f"  контрольная сумма? байт {c['byte']}: {c['algo']}"
                  + ("" if c["certain"] else " — или копия другого байта (резервный канал)"))
        m = find_mux(fs)
        if m:
            print(f"  мультиплексор? старт {m['start']} длина {m['length']}, значения {', '.join(map(str, m['values']))}")
    return 0


def cmd_diff(a) -> int:
    """Сравнивает покой и движение: 0 — есть отличия, 1 — нет, 2 — кадров слишком мало."""
    r, m = (group_frames(read_log(p, a.delta, a.rel)[0], a.ids) for p in (a.rest, a.move))
    hit, thin = False, []
    for key in sorted(set(r) | set(m), key=lambda k: (k[0], k[1])):
        if key not in r or key not in m:
            hit = True
            print(f"{fmt_id(key)}: есть только в {'движении' if key in m else 'покое'}, кадров {len((m if key in m else r)[key])}")
            continue
        x, y = r[key], m[key]
        if len(x[0].data) != len(y[0].data):
            hit = True
            print(f"{fmt_id(key)}: длина данных {len(x[0].data)} -> {len(y[0].data)}")
            continue
        if min(len(x), len(y)) < 20:
            thin.append(fmt_id(key))
        cx, cy = bit_columns(x), bit_columns(y)
        fx = [flips(c, len(x)) / max(len(x) - 1, 1) for c in cx]
        fy = [flips(c, len(y)) / max(len(y) - 1, 1) for c in cy]
        new = [i for i in range(len(cx)) if fx[i] == 0 and fy[i] > 0]
        lvl = [i for i in range(len(cx)) if fx[i] == fy[i] == 0 and (cx[i] & 1) != (cy[i] & 1)]
        more = [i for i in range(len(cx)) if fx[i] > 0 and fy[i] > 2 * fx[i] + 0.02]
        if new or lvl or more:
            hit = True
            print(f"{fmt_id(key)}:" + (f" ожили биты {bits_text(new)};" if new else "")
                  + (f" другой уровень: {bits_text(lvl)};" if lvl else "")
                  + (f" меняются чаще: {bits_text(more)};" if more else ""))
    if thin:
        print(f"меньше 20 кадров, вывод по ним слабый: {', '.join(thin)}")
    if not hit:
        print("отличий нет")
        return 2 if thin else 1
    return 0


def describe(c: dict) -> str:
    """Одна строка о кандидате."""
    m = f" mux={c['mux']['value']}" if c.get("mux") else ""
    s = (f"{fmt_id((c['bus'], c['id'], c['ext']))}{m}  {c['start']}|{c['length']}@{int(c['order'] == 'intel')}"
         f"{'-' if c['signed'] else '+'} {c['order']}  R2={c['r2']:.5f}  масштаб {c['scale']:.6g}  смещение "
         f"{c['offset']:.6g}  СКО {c['sigma']:.3g}  lag {c['lag']:.3f} с  n={c['n']}")
    return s + "".join(f"\n      {t}" for t in [open_questions(c)] if t)


def open_questions(c: dict) -> str:
    """Что поиск в поле не доказал; пустая строка — оговорок нет. Ключей поиска у поля из чужого DBC может не быть."""
    tail = []
    low, top = c.get("length_min", c["length"]), c.get("length_max", c["length"])
    if top > low:
        tail.append(f"длина {low}…{top} неразличима")
    if c.get("high_const"):
        tail.append("над полем постоянная 1: длина и смещение не доказаны")
    if not c.get("sign_proven", True):
        tail.append("знак не доказан: отрицательных значений не было")
    if not c.get("order_proven", True):
        tail.append("порядок байт не доказан (поле в одном байте)")
    if c.get("low_bits_unknown"):
        tail.append("младшая граница не доказана")
    if c.get("unsupported_bits"):
        tail.append(f"бит с неверным весом: {c['unsupported_bits']}")
    return "; ".join(tail)


def log_fp(frames: list[Frame]) -> str:
    """Отпечаток записи (16 hex) по ID и данным всех кадров: не зависит от формата файла, его хвоста и --rel."""
    h = hashlib.sha256()
    for f in frames:
        h.update(b"%d %d %s\n" % (f.id, f.ext, f.data.hex().encode()))
    return h.hexdigest()[:16]


def ref_fp(ref: list[tuple[float, float]]) -> str:
    """Отпечаток эталона (16 hex) по значениям и времени от первой точки, мс: сдвиг --ref-shift его не меняет."""
    return hashlib.sha256(" ".join(f"{t - ref[0][0]:.3f},{v:.9g}" for t, v in ref).encode()).hexdigest()[:16]


def cmd_search(a) -> int:
    """0 — один явный кандидат, 1 — ни одного выше порога, 2 — данных мало или кандидатов несколько."""
    ref = read_reference(a.ref, a.ref_shift)
    a.max_gap = a.max_gap or default_gap(ref)
    a.min_n = a.min_n or (MIN_N_POINTS if a.points else MIN_N_INTERP)
    frames, skipped, _ = read_log(a.log, a.delta, a.rel)
    cands, notes = search(frames, ref, a)
    if skipped:
        print(f"пропущено в журнале: {dict(skipped)}")
    for s in notes:
        print(s)
    for i, c in enumerate(cands[:a.top], 1):
        print(f"{i:3}. {describe(c)}")
    good = [c for c in cands if c["score"] >= a.min_r2]
    if not good:
        print(f"НЕ НАЙДЕНО: ни одно поле не дало R2 >= {a.min_r2}")
        return 1
    lead = good[0]
    # Соперник — поле, чей остаток не больше полутора остатков лидера: запись их не различает
    rivals = [c for c in good[1:] if 1 - c["score"] <= 1.5 * (1 - lead["score"]) + 1e-6]
    if a.out:
        lead = dict(lead, name=a.name, unit=a.unit, log_fp=log_fp(frames), ref_fp=ref_fp(ref),
                    alternatives=good[1:6])
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(lead, f, ensure_ascii=False, indent=1)
        print(f"записан кандидат: {a.out}")
    t2 = time_r2(ref)
    if t2 > MONOTONE_R2:
        print(f"НЕ ПРОВЕРЕНО: эталон почти линеен по времени (R2={t2:.3f}), ему подойдёт любой дрейф. Нужен реверс")
        return 2
    if rivals:
        print(f"НЕОДНОЗНАЧНО: {len(rivals) + 1} полей объясняют эталон одинаково. Нужна запись, где они расходятся")
        return 2
    print("КАНДИДАТ найден. Подтверждает его только verify на второй записи")
    return 0


def cmd_verify(a) -> int:
    """0 — подтверждено, 1 — опровергнуто, 2 — не проверено. С -o пишет поле с пометкой verified."""
    if a.field:
        with open(a.field, encoding="utf-8") as f:
            c = json.load(f)
    elif a.dbc and a.signal:
        with open(a.dbc, encoding="latin-1") as f:
            found = [x for x in parse_dbc(f.read()) if x["name"] == a.signal]
        if len(found) != 1:
            raise NotChecked(f"сигналов {a.signal} в DBC: {len(found)}, нужен ровно один")
        c = found[0]
    else:
        raise NotChecked("укажите --field ПОЛЕ.json либо --dbc ФАЙЛ и --signal ИМЯ")
    ref = read_reference(a.ref, a.ref_shift)
    a.max_gap = a.max_gap or default_gap(ref)
    a.min_n = a.min_n or (MIN_N_POINTS if a.points else MIN_N_INTERP)
    frames, _, _ = read_log(a.log, a.delta, a.rel)
    if c.get("log_fp") == log_fp(frames) or c.get("ref_fp") == ref_fp(ref):
        raise NotChecked("это та же запись или тот же эталон, по которым поле нашли: нужна вторая, независимая")
    if not c.get("log_fp"):
        print("в поле нет отпечатка данных поиска: что это другая запись, скрипт не проверял")
    code, text, e = verdict(frames, ref, c, a)
    print(f"n={e['n']}  R2 с прежним масштабом {e['r2_fixed']:.5f}  95% ошибок до {e['p95']:.4g} (допуск {e['tol']:.4g})"
          f"  lag {e['lag']:.3f} с  размах эталона {e['span']:.4g}")
    for alt in c.get("alternatives", []):
        # Соперник, прошедший ту же проверку, значит: величина есть в двух полях, выбор — за вами
        try:
            if verdict(frames, ref, alt, argparse.Namespace(**dict(vars(a), tol=e["tol"])))[0] == 0:
                print(f"тоже проходит проверку: {describe(alt)}")
        except NotChecked:
            pass
    print(text)
    if code == 0 and open_questions(c):
        print(f"подтверждены значения в пределах допуска, но не: {open_questions(c)}")
    if a.out:
        c["verified"] = code == 0
        c["check"] = {"n": e["n"], "p95": e["p95"], "tol": e["tol"]}
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(c, f, ensure_ascii=False, indent=1)
    return code


def cmd_dbc(a) -> int:
    """ПИШЕТ DBC из файлов полей. Существующий файл не трогает без --force. 0 — записан, 2 — ошибка."""
    fields = []
    for p in a.fields:
        with open(p, encoding="utf-8") as f:
            fields.append(json.load(f))
    if a.name:
        if len(fields) != 1:
            raise NotChecked("--name применим к одному полю")
        fields[0]["name"] = a.name
    for c in fields:
        if len(fields) == 1:
            # Подтверждались прежние числа, поэтому пометка verified к новым не относится
            c["edited"] = any(v is not None for v in (a.scale, a.offset, a.length))
            c["scale"] = a.scale if a.scale is not None else c["scale"]
            c["offset"] = a.offset if a.offset is not None else c["offset"]
            if a.length:
                # Продление вверх: у Motorola старт (старший бит) при этом переезжает
                bits = field_of(c)
                while len(bits) < a.length:
                    bits.append(next_up(bits[-1], c["order"]))
                if a.length < c["length"] or a.length > c.get("length_max", MAX_LEN):
                    raise NotChecked(f"--length {a.length}: допустимо {c['length']}…{c.get('length_max', MAX_LEN)}")
                c["length"] = a.length
                c["start"] = bits[0] if c["order"] == "intel" else bits[-1]
        if c.get("edited"):
            print(f"{c.get('name')}: числа изменены вручную, подтверждение снято: повторите verify --dbc")
        elif not c.get("verified"):
            print(f"{c.get('name')}: поле НЕ подтверждено второй записью, в DBC так и отмечено")
    text = make_dbc(fields)
    if os.path.exists(a.out) and not a.force:
        raise NotChecked(f"{a.out} уже есть; другой файл или --force")
    with open(a.out, "w", encoding="ascii", errors="replace", newline="\r\n") as f:
        f.write(text)
    print(text)
    return 0


def cmd_frames(a) -> int:
    """Печатает данные кадров выбранных ID в hex, по одному разному кадру на строку, — вход crc_guess.py."""
    seen = set()
    for fs in group_frames(read_log(a.log, a.delta, a.rel)[0], a.ids).values():
        for f in fs:
            if f.data and f.data not in seen:
                seen.add(f.data)
                print(f.data.hex(" ").upper())
    return 0 if seen else 1


def build_parser() -> argparse.ArgumentParser:
    """Описание командной строки."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    log = argparse.ArgumentParser(add_help=False)
    log.add_argument("--delta", action="store_true", help="candump -t d: метки — разности")
    log.add_argument("--rel", action="store_true", help="отсчитывать время от первого кадра журнала")
    log.add_argument("--id", dest="ids", action="append", type=lambda s: int(s, 16), help="только этот ID (hex), можно повторять")
    fit = argparse.ArgumentParser(add_help=False)
    fit.add_argument("ref", help="эталон: CSV «время_с, значение»")
    fit.add_argument("--ref-shift", type=float, default=0.0, help="прибавить к времени эталона, с")
    fit.add_argument("--max-lag", type=float, default=1.0, help="искать запаздывание в пределах ±, с")
    fit.add_argument("--lag-step", type=float, default=0.05, help="шаг запаздывания, с")
    fit.add_argument("--max-gap", type=float, help="не интерполировать эталон через разрыв длиннее, с")
    fit.add_argument("--points", action="store_true", help="эталон — отсчёты на удержаниях, без интерполяции")
    fit.add_argument("--window", type=float, default=0.2, help="--points: кадр не дальше, с")
    fit.add_argument("--min-n", type=int, help="наименьшее число отсчётов")
    fit.add_argument("-o", "--out", help="записать поле в JSON")
    p = sub.add_parser("survey", parents=[log])
    p.add_argument("log")
    p.set_defaults(fn=cmd_survey)
    p = sub.add_parser("diff", parents=[log])
    p.add_argument("rest")
    p.add_argument("move")
    p.set_defaults(fn=cmd_diff)
    p = sub.add_parser("frames", parents=[log])
    p.add_argument("log")
    p.set_defaults(fn=cmd_frames)
    p = sub.add_parser("search", parents=[log, _with_log(fit)])
    p.add_argument("--mux", default="auto", help="auto, none или СТАРТ:ДЛИНА[:motorola]")
    p.add_argument("--include-suspects", action="store_true", help="не исключать счётчики и суммы")
    p.add_argument("--min-r2", type=float, default=MIN_R2)
    p.add_argument("--top", type=int, default=10)
    p.add_argument("--name", default="Signal_1", help="имя сигнала для DBC")
    p.add_argument("--unit", default="", help="единица эталона")
    p.set_defaults(fn=cmd_search)
    p = sub.add_parser("verify", parents=[log, _with_log(fit)])
    p.add_argument("--field", help="JSON от search")
    p.add_argument("--dbc")
    p.add_argument("--signal")
    p.add_argument("--tol", type=float, help="допуск ошибки в единицах эталона")
    p.set_defaults(fn=cmd_verify)
    p = sub.add_parser("dbc")
    p.add_argument("fields", nargs="+")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--name")
    p.add_argument("--scale", type=float, help="округлённый масштаб вместо подогнанного")
    p.add_argument("--offset", type=float)
    p.add_argument("--length", type=int, help="длина в пределах неразличимого диапазона")
    p.add_argument("--force", action="store_true")
    p.set_defaults(fn=cmd_dbc)
    return ap


def _with_log(fit: argparse.ArgumentParser) -> argparse.ArgumentParser:
    """Родитель с позиционным log ПЕРЕД ref: argparse берёт позиционные в порядке объявления."""
    p = argparse.ArgumentParser(add_help=False, parents=[])
    p.add_argument("log")
    return argparse.ArgumentParser(add_help=False, parents=[p, fit])


def main(argv: list[str] | None = None) -> int:
    """Точка входа. Ошибки данных и файлов — текст в stderr и код 2, чтобы их не приняли за «опровергнуто»."""
    for st in (sys.stdout, sys.stderr):
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")
    a = build_parser().parse_args(argv)
    try:
        return a.fn(a)
    except NotChecked as e:
        print(f"НЕ ПРОВЕРЕНО: {e}", file=sys.stderr)
    except (OSError, ValueError, KeyError) as e:
        print(f"НЕ ПРОВЕРЕНО: ошибка входных данных: {type(e).__name__}: {e}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
