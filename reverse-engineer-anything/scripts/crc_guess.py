"""Подбор контрольной суммы неизвестного протокола по захваченным кадрам.

Берёт кадры (hex, по одному на строку; пробелы и двоеточия допускаются) и ищет алгоритм,
который даёт хвост кадра из остальных байт для ВСЕХ кадров сразу. Проверяет:
  - простые суммы: sum8, xor8, дополнение суммы до 0 (two's complement), sum16;
  - каталог CRC-8/16/32 (параметры Rocksoft: width, poly, init, refin, refout, xorout);
  - с ключом --brute: перебор всех полиномов CRC-8 и CRC-16 при init 0/FF..FF,
    xorout 0/FF..FF и обоих порядках битов.
Сумма может стоять в конце кадра в прямом (big-endian) или обратном (little-endian) порядке байт;
--skip N исключает из расчёта первые N байт (стартовый байт, преамбула).

Запуск:   python -I crc_guess.py frames.txt [--skip N] [--brute]
          python -I crc_guess.py --selftest
Только ЧИТАЕТ файл кадров и печатает найденные варианты; ничего не пишет и не отправляет.
Совпадение на одном-двух кадрах может быть случайным — давайте 5+ разных кадров.
"""
from __future__ import annotations

import argparse
import re
import sys

# Каталог: имя -> (width, poly, init, refin, refout, xorout, check для "123456789")
CATALOG = {
    "CRC-8":            (8, 0x07, 0x00, False, False, 0x00, 0xF4),
    "CRC-8/MAXIM":      (8, 0x31, 0x00, True,  True,  0x00, 0xA1),
    "CRC-8/SAE-J1850":  (8, 0x1D, 0xFF, False, False, 0xFF, 0x4B),
    "CRC-16/MODBUS":    (16, 0x8005, 0xFFFF, True, True, 0x0000, 0x4B37),
    "CRC-16/ARC":       (16, 0x8005, 0x0000, True, True, 0x0000, 0xBB3D),
    "CRC-16/CCITT-FALSE": (16, 0x1021, 0xFFFF, False, False, 0x0000, 0x29B1),
    "CRC-16/XMODEM":    (16, 0x1021, 0x0000, False, False, 0x0000, 0x31C3),
    "CRC-16/KERMIT":    (16, 0x1021, 0x0000, True, True, 0x0000, 0x2189),
    "CRC-16/X-25":      (16, 0x1021, 0xFFFF, True, True, 0xFFFF, 0x906E),
    "CRC-16/DNP":       (16, 0x3D65, 0x0000, True, True, 0xFFFF, 0xEA82),
    "CRC-32":           (32, 0x04C11DB7, 0xFFFFFFFF, True, True, 0xFFFFFFFF, 0xCBF43926),
    "CRC-32/MPEG-2":    (32, 0x04C11DB7, 0xFFFFFFFF, False, False, 0x00000000, 0x0376E6E7),
}


def reflect(v: int, n: int) -> int:
    """Зеркально переставляет n младших бит v."""
    r = 0
    for _ in range(n):
        r = (r << 1) | (v & 1)
        v >>= 1
    return r


def crc(data: bytes, width: int, poly: int, init: int, refin: bool, refout: bool, xorout: int) -> int:
    """Побитовый CRC по модели Rocksoft (медленно, но без таблиц и без ошибок индексации)."""
    top, mask = 1 << (width - 1), (1 << width) - 1
    reg = init
    for b in data:
        if refin:
            b = reflect(b, 8)
        reg ^= b << (width - 8)
        for _ in range(8):
            reg = ((reg << 1) ^ poly) & mask if reg & top else (reg << 1) & mask
    if refout:
        reg = reflect(reg, width)
    return reg ^ xorout


def simple_sums(data: bytes) -> dict[str, tuple[int, int]]:
    """Простые суммы: имя -> (значение, ширина в байтах)."""
    s = sum(data)
    x = 0
    for b in data:
        x ^= b
    return {"sum8": (s & 0xFF, 1), "xor8": (x, 1), "twos-complement8": ((-s) & 0xFF, 1),
            "ones-complement8": ((~s) & 0xFF, 1), "sum16": (s & 0xFFFF, 2)}


def tail_matches(frame: bytes, value: int, nbytes: int) -> list[str]:
    """Совпадает ли хвост кадра с value в порядке BE и/или LE."""
    tail = frame[-nbytes:]
    hits = []
    if tail == value.to_bytes(nbytes, "big"):
        hits.append("BE")
    if nbytes > 1 and tail == value.to_bytes(nbytes, "little"):
        hits.append("LE")
    return hits


def parse_frames(text: str) -> list[bytes]:
    """Строка кадра: hex-байты; пробелы, двоеточия, запятые и префиксы 0x игнорируются."""
    frames = []
    for line in text.splitlines():
        line = line.split("#")[0].strip()
        if not line:
            continue
        h = re.sub(r"0x|[\s:,;-]", "", line, flags=re.I)
        if len(h) % 2:
            raise ValueError(f"нечётное число hex-цифр: {line!r}")
        frames.append(bytes.fromhex(h))
    return frames


def search(frames: list[bytes], skip: int, brute: bool) -> list[str]:
    """Алгоритмы, которые сходятся на всех кадрах сразу (одинаковый порядок байт)."""
    found = []

    def check(name: str, fn, nbytes: int) -> None:
        orders = None
        for f in frames:
            if len(f) <= skip + nbytes:
                return
            hits = set(tail_matches(f, fn(f[skip:-nbytes]), nbytes))
            orders = hits if orders is None else orders & hits
            if not orders:
                return
        found.extend(f"{name} ({o}, последние {nbytes} байт)" for o in sorted(orders))

    for name in ("sum8", "xor8", "twos-complement8", "ones-complement8", "sum16"):
        nb = 2 if name == "sum16" else 1
        check(name, lambda d, n=name: simple_sums(d)[n][0], nb)
    for name, (w, p, i, ri, ro, xo, _) in CATALOG.items():
        check(name, lambda d, a=(w, p, i, ri, ro, xo): crc(d, *a), w // 8)
    if brute:
        for w in (8, 16):
            full = (1 << w) - 1
            for p in range(1, 1 << w, 2):          # полином CRC всегда нечётный
                for i in (0, full):
                    for r in (False, True):
                        for xo in (0, full):
                            check(f"CRC-{w} poly=0x{p:0{w // 4}X} init=0x{i:X} ref={r} xorout=0x{xo:X}",
                                  lambda d, a=(w, p, i, r, r, xo): crc(d, *a), w // 8)
    return found


def selftest() -> None:
    """Проверка реализации по контрольным значениям каталога и известному кадру Modbus RTU."""
    msg = b"123456789"
    bad = [n for n, (w, p, i, ri, ro, xo, ch) in CATALOG.items() if crc(msg, w, p, i, ri, ro, xo) != ch]
    assert not bad, f"контрольные значения не сошлись: {bad}"
    # Modbus RTU: чтение 10 регистров с адреса 0 у устройства 1; CRC младшим байтом вперёд
    hits = search([bytes.fromhex("01030000000AC5CD")], 0, False)
    assert any(h.startswith("CRC-16/MODBUS (LE") for h in hits), hits
    print("selftest: ok,", len(CATALOG), "алгоритмов каталога сходятся с эталоном")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("frames", nargs="?", help="файл: кадры в hex, по одному на строку")
    ap.add_argument("--skip", type=int, default=0, help="не включать в расчёт первые N байт кадра")
    ap.add_argument("--brute", action="store_true", help="перебор всех полиномов CRC-8/16 (долго)")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest()
        return
    if not a.frames:
        ap.error("нужен файл кадров или --selftest")
    frames = parse_frames(open(a.frames, encoding="utf-8").read())
    if len(frames) < 3:
        print("предупреждение: меньше 3 кадров — совпадения вероятно случайны", file=sys.stderr)
    hits = search(frames, a.skip, a.brute)
    print("\n".join(hits) if hits else "ничего не подошло: попробуйте --skip, --brute или другую длину суммы")


if __name__ == "__main__":
    main()
