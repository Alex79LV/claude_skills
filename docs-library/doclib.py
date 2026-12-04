"""Обслуживание папки с руководствами (PDF, справки CHM, текстовые копии) и ссылок на их страницы.

Только стандартный Python + pdftotext (есть в Git for Windows). Запуск: python -X utf8 doclib.py <команда> …

  check    ПАПКА [--db индекс.db]          — проверка папки: копии по MD5, битые PDF, PDF без текста (сканы),
                                              CHM без текстовой копии, расхождения с индексом library_index.py.
                                              Только читает файлы и базу.
  compare  СТАРЫЙ.pdf НОВЫЙ.pdf            — какая редакция новее: страницы, даты в истории редакций,
                                              слова-обозначения и заголовки разделов, которые есть только в одной.
  map      СТАРЫЙ.pdf НОВЫЙ.pdf N [N …]    — для страниц старой редакции найти страницы новой по сходству текста.
  renumber --tag "AS PM" --map 39:41,42:44 [--old-name X --new-name Y] ФАЙЛ.md [ФАЙЛ.md …]
                                           — ПИШЕТ: заменяет номера страниц в ссылках «[TAG, с. …]» по таблице.
                                              Сначала проверяет все файлы; если хоть одного номера нет в таблице —
                                              не меняет ничего. Окончания строк файлов сохраняет как были.

Номера страниц везде — страницы файла PDF с 1 (страница = число \\f перед ней + 1), не печатные номера.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

INDEX_EXTS = {".pdf", ".md", ".txt"}          # какие файлы берёт в индекс library_index.py


def find_pdftotext() -> str:
    """Путь к pdftotext: из PATH или из Git for Windows. Нет — завершение с сообщением."""
    p = shutil.which("pdftotext")
    for c in (p, r"C:\Program Files\Git\mingw64\bin\pdftotext.exe", r"C:\Program Files\Git\ucrt64\bin\pdftotext.exe"):
        if c and os.path.exists(c):
            return c
    sys.exit("pdftotext не найден (ставится с Git for Windows)")


def pdf_pages(path: Path, first: int | None = None, last: int | None = None) -> list[str]:
    """Текст PDF по страницам (UTF-8). first/last — диапазон страниц файла, иначе весь файл."""
    cmd = [find_pdftotext(), "-enc", "UTF-8", "-q"]
    if first:
        cmd += ["-f", str(first)]
    if last:
        cmd += ["-l", str(last)]
    r = subprocess.run(cmd + [str(path), "-"], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    pages = r.stdout.decode("utf-8", "replace").split("\f")
    if pages and not pages[-1].strip():            # после последней страницы pdftotext ставит \f
        pages.pop()
    return pages


def md5(path: Path) -> str:
    """MD5 файла (читается кусками по 1 МБ)."""
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ------------------------------------------------------------------ check
def cmd_check(a) -> None:
    """Проверка папки. Печатает только проблемы и итог; ничего не меняет."""
    root = Path(a.root).resolve()
    files = sorted(p for p in root.rglob("*") if p.is_file())
    size = sum(p.stat().st_size for p in files)
    print(f"файлов: {len(files)}, объём: {size / 2**20:.0f} МБ")

    # Одинаковые файлы: сначала группируем по размеру, MD5 считаем только у совпавших по размеру.
    by_size: dict[int, list[Path]] = {}
    for p in files:
        by_size.setdefault(p.stat().st_size, []).append(p)
    by_hash: dict[str, list[Path]] = {}
    for group in by_size.values():
        if len(group) > 1:
            for p in group:
                by_hash.setdefault(md5(p), []).append(p)
    dups = [g for g in by_hash.values() if len(g) > 1]
    for g in dups:
        print("  ОДИНАКОВЫЕ:", " == ".join(str(p.relative_to(root)) for p in g))

    for p in (p for p in files if p.suffix.lower() == ".pdf"):
        with open(p, "rb") as f:
            head = f.read(5)
            f.seek(max(0, p.stat().st_size - 2048))
            tail = f.read()
        if head != b"%PDF-" or b"%%EOF" not in tail:   # недокачанный или не PDF
            print(f"  БИТЫЙ PDF? {p.relative_to(root)}")
            continue
        text = "".join(pdf_pages(p, 1, 5))
        if len(text.strip()) < 200:                    # первые 5 страниц почти без текста — скан
            print(f"  БЕЗ ТЕКСТА (скан, нужен OCR): {p.relative_to(root)}")

    for p in (p for p in files if p.suffix.lower() == ".chm"):
        if not p.with_name(p.name + ".txt").exists():
            print(f"  CHM без текстовой копии {p.name}.txt: {p.relative_to(root)}")

    if a.db:
        check_index(root, files, a.db)
    print(f"копий: {sum(len(g) - 1 for g in dups)}")


def check_index(root: Path, files: list[Path], db: str) -> None:
    """Сверка с индексом library_index.py: нет в индексе / изменён после индексации / в индексе, но файла нет."""
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)       # только чтение
    rows = {r[0]: r[1:] for r in con.execute("SELECT path, mtime, size, chars FROM docs")}
    mine = {k: v for k, v in rows.items() if k.lower().startswith(str(root).lower())}
    want = [p for p in files if p.suffix.lower() in INDEX_EXTS]
    print(f"для индекса: {len(want)}, в индексе из этой папки: {len(mine)}")
    for p in want:
        v, st = rows.get(str(p)), p.stat()
        if not v:
            print(f"  НЕТ В ИНДЕКСЕ: {p.relative_to(root)}")
        elif abs(v[0] - st.st_mtime) >= 1 or v[1] != st.st_size:
            print(f"  ИЗМЕНЁН после индексации: {p.relative_to(root)}")
    present = {str(p) for p in want}
    for k in mine:
        if k not in present:
            print(f"  в индексе, файла нет: {k}")


# ------------------------------------------------------------------ compare
def headings(text: str) -> set[str]:
    """Заголовки разделов «6.12.3 Название» (номер + начало названия) — для сравнения оглавлений."""
    return {f"{m.group(1)} {m.group(2).strip()}" for m in
            # номер главы с 1: строки вида «0.5 Hz» — числа из таблиц, а не заголовки
            re.finditer(r"^([1-9]\d*\.\d+(?:\.\d+)*)\s+([A-Za-zА-Яа-я][^\n·.]{3,60})", text, re.M)}


def cmd_compare(a) -> None:
    """Сравнение двух редакций. Решение «какая новее» — по содержанию, а не по имени файла и не по
    истории редакций: у Delta и других бывает одинаковая история при разном содержании."""
    po, pn = pdf_pages(Path(a.old)), pdf_pages(Path(a.new))
    to, tn = "\f".join(po), "\f".join(pn)
    print(f"страниц: {len(po)} -> {len(pn)}")
    date = r"(?:19|20)\d\d[/.-]\d{1,2}[/.-]\d{1,2}"
    for name, pages in (("старая", po), ("новая", pn)):
        ds = sorted(set(re.findall(date, "".join(pages[:40]))))
        print(f"даты на первых 40 стр. ({name}): {' '.join(ds[-6:]) or '—'}")
    # Слова-обозначения (инструкции, модели, регистры): заглавные 3–8 символов.
    wo, wn = (set(re.findall(r"\b[A-Z][A-Z0-9-]{2,9}\b", t)) for t in (to, tn))
    print("обозначения только в новой:", " ".join(sorted(wn - wo))[:1500] or "—")
    print("обозначения только в старой:", " ".join(sorted(wo - wn))[:800] or "—")
    ho, hn = headings(to), headings(tn)
    print(f"заголовков только в новой: {len(hn - ho)}, только в старой: {len(ho - hn)}")
    for h in sorted(hn - ho)[:40]:
        print("   +", h)


# ------------------------------------------------------------------ map
def grams(t: str) -> set[tuple]:
    """Четвёрки подряд идущих слов страницы (без регистра) — «отпечаток» текста для сравнения."""
    w = re.findall(r"\w+", t.lower())
    return {tuple(w[i:i + 4]) for i in range(len(w) - 3)}


def cmd_map(a) -> None:
    """Для каждой страницы старой редакции — лучшая и вторая по сходству страница новой (Жаккар по 4-граммам).
    Сходство ниже 0,7 или близкое второе место — сверять по самому факту, на который ссылаются."""
    po, pn = pdf_pages(Path(a.old)), pdf_pages(Path(a.new))
    gn = [grams(p) for p in pn]
    for n in a.pages:
        if not 1 <= n <= len(po):
            print(f"{n:5d}: нет такой страницы в старой редакции ({len(po)} стр.)")
            continue
        go = grams(po[n - 1])
        ranked = sorted(((len(go & g) / (len(go | g) or 1), i + 1) for i, g in enumerate(gn)), reverse=True)
        (s1, p1), (s2, p2) = ranked[0], ranked[1]
        flag = "  ПРОВЕРИТЬ" if s1 < 0.7 or s2 > s1 * 0.6 else ""
        head = re.sub(r"\s+", " ", po[n - 1])[:60]
        print(f"{n:5d} -> {p1:5d}  сходство {s1:.2f} (второе: {p2} {s2:.2f}){flag}  | {head}")


# ------------------------------------------------------------------ renumber
def cmd_renumber(a) -> None:
    """ПИШЕТ файлы: номера страниц в «[TAG, с. 39, 42–45]» → по таблице. Меняются только числа сразу после
    «с.» (до «;» или «]»), поэтому «табл. 7-3» и другие числа в ссылке не трогаются."""
    table = {int(x): int(y) for x, y in (p.split(":") for p in a.map.split(","))}
    cite = re.compile(r"(\[" + re.escape(a.tag) + r", с\. )([\d\s,–-]+)")

    def fix(m: re.Match) -> str:
        return m.group(1) + re.sub(r"\d+", lambda d: str(table[int(d.group())]), m.group(2))

    # Проход 1 — только чтение: все файлы и все номера. Байты, а не текст: окончания строк (LF/CRLF) не меняются.
    raws = {f: f.read_bytes().decode("utf-8") for f in map(Path, a.files)}
    missing = [f"{f}: с. {d}" for f, raw in raws.items() for m in cite.finditer(raw)
               for d in re.findall(r"\d+", m.group(2)) if int(d) not in table]
    if missing:                                        # хоть один номер без соответствия — не пишем ничего
        sys.exit("нет в таблице, ничего не изменено:\n  " + "\n  ".join(missing))
    # Проход 2 — замена и запись.
    out = {}
    for f, raw in raws.items():
        new = cite.sub(fix, raw)
        if a.old_name and a.new_name:
            new = new.replace(a.old_name, a.new_name)
        out[f] = (new, len(cite.findall(raw)))
    for f, (text, n) in out.items():
        f.write_bytes(text.encode("utf-8"))
        print(f"{f}: ссылок {n}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Обслуживание папки с руководствами")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check"); c.add_argument("root"); c.add_argument("--db")
    c = sub.add_parser("compare"); c.add_argument("old"); c.add_argument("new")
    c = sub.add_parser("map"); c.add_argument("old"); c.add_argument("new"); c.add_argument("pages", nargs="+", type=int)
    c = sub.add_parser("renumber"); c.add_argument("--tag", required=True)
    c.add_argument("--map", required=True, help="старая:новая через запятую, 39:41,42:44")
    c.add_argument("--old-name"); c.add_argument("--new-name"); c.add_argument("files", nargs="+")
    a = ap.parse_args()
    {"check": cmd_check, "compare": cmd_compare, "map": cmd_map, "renumber": cmd_renumber}[a.cmd](a)


if __name__ == "__main__":
    main()
