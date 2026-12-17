"""Таблицы из PDF без съехавших колонок: сетка ячеек — из линий таблицы (PyMuPDF), слова — из poppler.

Сплошной текст pdftotext теряет границы ячеек, а PyMuPDF в части PDF склеивает слова и отрывает точку от числа
(«6000 / .» вместо «60.00»). Здесь слово poppler кладётся в ту ячейку, в которую попадает его середина.

Запуск:  python pdf_tables.py файл.pdf [12-40] [-o tables.jsonl] [--show]
Строка вывода — таблица: {"page", "n", "rows": [[ячейки]], "y": [[верх, низ] строки]}. Ячейка: текст, "" — пустая,
null — продолжение объединённой (чьё — ищет cover). Страница, на которой PyMuPDF падает: {"page", "error"}.
--show — печатать таблицы для просмотра глазами.

Нужны PyMuPDF и pdftotext из poppler с ключом -bbox (у xpdf из Git for Windows его нет): путь — переменная
POPPLER_PDFTOTEXT, иначе первый подходящий в PATH и C:\\msys64. PDF только ЧИТАЕТСЯ.
"""
import argparse
import html
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pymupdf

WORD = re.compile(r'<word xMin="([-\d.]+)" yMin="([-\d.]+)" xMax="([-\d.]+)" yMax="([-\d.]+)">(.*?)</word>', re.S)
STEP = 12          # страниц в одном процессе


def find_poppler() -> str:
    """Путь к pdftotext, который понимает -bbox; нет такого — останов с объяснением."""
    dirs = os.environ.get("PATH", "").split(os.pathsep) + [r"C:\msys64\mingw64\bin", r"C:\msys64\ucrt64\bin"]
    cand = [os.environ.get("POPPLER_PDFTOTEXT", "")] + [str(Path(d) / n) for d in dirs if d for n in ("pdftotext.exe", "pdftotext")]
    for c in cand:
        if c and Path(c).is_file():
            r = subprocess.run([c, "-h"], capture_output=True, text=True, errors="replace")
            if "-bbox" in r.stdout + r.stderr:
                return c
    sys.exit("нужен pdftotext из poppler с ключом -bbox (переменная POPPLER_PDFTOTEXT)")


def words_by_page(pdf: str, first: int, last: int, poppler: str) -> dict[int, list]:
    """Слова страниц first…last: {страница: [(x0, y0, x1, y1, слово), …]}. Ошибка poppler — исключение."""
    out = subprocess.run([poppler, "-f", str(first), "-l", str(last), "-bbox", "-enc", "UTF-8", pdf, "-"],
                         capture_output=True, check=True).stdout.decode("utf-8", "replace")
    return {first + i: [(float(a), float(b), float(c), float(d), html.unescape(w)) for a, b, c, d, w in WORD.findall(part)]
            for i, part in enumerate(out.split("<page ")[1:])}


def cell_text(ws: list) -> str:
    """Текст ячейки: слова собираются в строки по высоте, строки — через \\n."""
    lines = []
    for w in sorted(ws, key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        y = (w[1] + w[3]) / 2
        if lines and abs(lines[-1][0] - y) < max(3.0, (w[3] - w[1]) * 0.4):
            lines[-1][1].append(w)
        else:
            lines.append([y, [w]])
    return "\n".join(" ".join(x[4] for x in sorted(l, key=lambda w: w[0])) for _, l in lines)


def page_tables(page, words: list) -> list[tuple]:
    """Таблицы страницы: [(строки ячеек, [(верх, низ) строки])]. Колонки, пустые во всей таблице, убираются."""
    res = []
    for t in page.find_tables().tables:
        boxes = [(ri, ci, c) for ri, r in enumerate(t.rows) for ci, c in enumerate(r.cells) if c]
        got = defaultdict(list)
        for w in words:
            x, y = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
            inside = [((c[2] - c[0]) * (c[3] - c[1]), ri, ci) for ri, ci, c in boxes if c[0] <= x <= c[2] and c[1] <= y <= c[3]]
            if inside:                                    # вложенные ячейки: слово — самой маленькой
                got[min(inside)[1:]].append(w)
        rows = [[None if c is None else cell_text(got[(ri, ci)]) for ci, c in enumerate(r.cells)] for ri, r in enumerate(t.rows)]
        if rows:
            width = max(map(len, rows))
            rows = [r + [None] * (width - len(r)) for r in rows]
            keep = [c for c in range(width) if any(r[c] for r in rows)]
            res.append(([[r[c] for c in keep] for r in rows], [(r.bbox[1], r.bbox[3]) for r in t.rows]))
    return res


def cover(rows: list, ys: list, k: int, c: int) -> int | None:
    """Номер строки, чья ячейка колонки c стоит напротив строки k: своя или объединённая, охватывающая k по высоте.

    Правило «null — взять из строки выше» неверно: номер бывает во вложенной ячейке внутри высокой строки, и тогда ему
    достаётся описание соседа. Нет такой строки — None.
    """
    if rows[k][c] is not None:
        return k
    mid = (ys[k][0] + ys[k][1]) / 2
    return next((i for i in range(k - 1, -1, -1) if rows[i][c] is not None and ys[i][0] <= mid <= ys[i][1]), None)


def job(pdf: str, first: int, last: int) -> list[str]:
    """Таблицы страниц first…last строками JSON; исключение на странице — запись error."""
    ws, res = words_by_page(pdf, first, last, find_poppler()), []
    with pymupdf.open(pdf) as d:
        for n in range(first, last + 1):
            try:
                res += [json.dumps({"page": n, "n": i, "rows": r, "y": y}, ensure_ascii=False) for i, (r, y) in enumerate(page_tables(d[n - 1], ws.get(n, [])))]
            except Exception as e:
                res.append(json.dumps({"page": n, "error": repr(e)}, ensure_ascii=False))
    return res


def run(pdf: str, first: int, last: int, limit: int = 300) -> list[str]:
    """Кусок страниц отдельным процессом: PyMuPDF бывает падает целиком, исключением это не ловится.

    Упал или завис — тот же кусок по одной странице; страница, упавшая в одиночку, даёт запись error.
    """
    try:
        r = subprocess.run([sys.executable, "-X", "utf8", "-W", "ignore", __file__, pdf, f"{first}-{last}", "--job"], capture_output=True, timeout=limit)
        if r.returncode == 0:
            return r.stdout.decode("utf-8").splitlines()
        why = f"код {r.returncode}: {r.stderr.decode('utf-8', 'replace').strip()[-200:]}"
    except subprocess.TimeoutExpired:
        why = "зависание"
    if first == last:
        return [json.dumps({"page": first, "error": why}, ensure_ascii=False)]
    return [x for n in range(first, last + 1) for x in run(pdf, n, n, 60)]


def main() -> None:
    """Разбирает ключи, раздаёт страницы процессам, пишет результат по порядку страниц."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdf")
    ap.add_argument("pages", nargs="?", default="")
    ap.add_argument("-o", "--out")
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--job", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    with pymupdf.open(a.pdf) as d:
        total = len(d)
    first, _, last = a.pages.partition("-")
    first, last = int(first or 1), min(int(last or first or total), total)
    if a.job:
        print("\n".join(job(a.pdf, first, last)))
        return
    find_poppler()                                        # понятная ошибка сразу, а не из каждого процесса
    with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 2)) as ex:
        res = [x for part in ex.map(lambda n: run(a.pdf, n, min(n + STEP - 1, last)), range(first, last + 1, STEP)) for x in part if x]
    if a.out:
        Path(a.out).write_bytes(("\n".join(res) + "\n").encode("utf-8"))
    recs = [json.loads(x) for x in res]
    for t in recs if a.show or not a.out else []:
        print(f"== с. {t['page']}" + (f", таблица {t['n']}" if "n" in t else f": {t['error']}"))
        for r in t.get("rows", []):
            print("  " + " | ".join("^" if c is None else c.replace("\n", " / ") for c in r))
    bad = [t["page"] for t in recs if "error" in t]
    print(f"таблиц: {sum('rows' in t for t in recs)}, страниц с ошибкой: {len(bad)} {bad}", file=sys.stderr)


if __name__ == "__main__":
    main()
