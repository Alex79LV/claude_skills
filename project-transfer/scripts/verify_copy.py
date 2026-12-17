"""Сверка копии папки с исходной по содержимому (SHA-1). Только ЧИТАЕТ.

Запуск: python -X utf8 verify_copy.py <исходная> <копия> [--skip имя …]
Печатает файлы: нет в копии, отличаются, не прочитались (и на какой стороне). Лишние файлы копии — только числом.
Код выхода: 0 — совпало всё, 1 — есть расхождения, 2 — папка недоступна (носитель отключился) — сверку повторить целиком.
"""
import argparse
import hashlib
import os
import sys
from concurrent.futures import ThreadPoolExecutor


def long(p: str) -> str:
    """Абсолютный путь; на Windows с префиксом \\\\?\\ — пути длиннее 260 знаков."""
    p = os.path.abspath(p)
    return p if os.name != "nt" or p.startswith("\\\\") else "\\\\?\\" + p


def files(root: str, skip: set) -> set:
    """Относительные пути всех файлов, кроме лежащих в папках с именами из skip."""
    res = set()
    for d, dirs, names in os.walk(root):
        dirs[:] = [x for x in dirs if x not in skip]
        res.update(os.path.relpath(os.path.join(d, n), root) for n in names)
    return res


def digest(p: str) -> bytes:
    """SHA-1 файла, чтение по 1 МБ. Ошибка чтения — OSError."""
    h = hashlib.sha1()
    with open(p, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.digest()


def main() -> int:
    """Сравнивает папки и печатает итог."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--skip", nargs="*", default=[])
    a = ap.parse_args()
    src, dst = long(a.src), long(a.dst)
    for r in (src, dst):
        if not os.path.isdir(r):
            print("нет папки:", r)
            return 2
    left, right = files(src, set(a.skip)), files(dst, set(a.skip))

    def one(f: str):
        """None — совпало, иначе (что не так, путь)."""
        if f not in right:
            return "нет в копии", f
        got = []
        for side, root in (("исходном", src), ("копии", dst)):
            try:
                got.append(digest(os.path.join(root, f)))
            except OSError as e:
                return f"не читается в {side}: {e.strerror}", f
        return None if got[0] == got[1] else ("отличается", f)

    with ThreadPoolExecutor(8) as ex:
        bad = [x for x in ex.map(one, sorted(left)) if x]
    for why, f in bad[:50]:
        print(f"{why}: {f}")
    print(f"файлов {len(left)}, расхождений {len(bad)}, лишних в копии {len(right - left)}")
    if not os.path.isdir(dst):
        print("носитель отключился во время сверки — повторить целиком")
        return 2
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
