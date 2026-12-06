"""Механический первый проход поиска дрейфа: имена и значения в документе против кода.

Запуск:
    python drift_scan.py <документ.md> <код: файлы или папки…> [--ignore файл] [--ext .py,.c,.h]

Три списка (каждая строка — кандидат, а не приговор; решает агент по коду):
  1. НЕТ_В_КОДЕ   — имя в `обратных кавычках` документа, которого нет ни в одном файле кода
                    (переименовали, удалили или опечатка в документе);
  2. НЕТ_В_ДОКУМЕНТЕ — строковый ключ из кода ("имя": …, ["имя"], == "имя"), которого нет в документе
                    (новая команда, поле, параметр, состояние, код ошибки не описаны);
  3. ЗНАЧЕНИЕ     — строка таблицы документа `имя` | … | число, а в коде то же имя присвоено другому
                    числу ("имя": число или имя = число). Ловит устаревшие умолчания и пределы.
--ignore — файл со словами, которые не показывать (по одному в строке, # — комментарий): шум вроде
`utf-8`, имён файлов и т. п. Имена короче 3 символов и числа не рассматриваются.

Печатает по-русски, код выхода всегда 0 (это поиск кандидатов, а не проверка).
"""
import argparse
import re
from pathlib import Path

IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,}")
# Ключи-строки в коде: словари, индексация, сравнения, case/switch.
KEY_PATTERNS = [
    re.compile(r"""["']([a-z_][a-z0-9_]{2,})["']\s*:"""),
    re.compile(r"""\[\s*["']([a-z_][a-z0-9_]{2,})["']\s*\]"""),
    re.compile(r"""[=!]=\s*["']([a-z_][a-z0-9_]{2,})["']"""),
    re.compile(r"""["']([a-z_][a-z0-9_]{2,})["']\s*[=!]="""),
    re.compile(r"""\bcase\s+["']([a-z_][a-z0-9_]{2,})["']"""),
    re.compile(r"""\bin\s*\(\s*((?:["'][a-z_][a-z0-9_]{2,}["']\s*,?\s*)+)\)"""),
]
NUM = r"(-?\d[\d_]*(?:\.\d+)?)"


def read_code(paths, exts):
    files = []
    for p in map(Path, paths):
        files += [p] if p.is_file() else [f for f in p.rglob("*") if f.suffix in exts and ".venv" not in f.parts]
    return {f: f.read_text(encoding="utf-8", errors="replace") for f in files}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("doc")
    ap.add_argument("code", nargs="+")
    ap.add_argument("--ignore")
    ap.add_argument("--ext", default=".py,.c,.h,.cpp,.hpp,.st,.js,.ts")
    a = ap.parse_args()

    doc = Path(a.doc).read_text(encoding="utf-8")
    code = read_code(a.code, set(a.ext.split(",")))
    alltext = "\n".join(code.values())
    code_words = set(IDENT.findall(alltext))
    ignore = set()
    if a.ignore:
        ignore = {w.strip() for w in Path(a.ignore).read_text(encoding="utf-8").splitlines()
                  if w.strip() and not w.startswith("#")}
    print(f"документ: {a.doc}; файлов кода: {len(code)}")

    # 1. Имена из документа, которых нет в коде. Берём только содержимое `…` вне блоков ```.
    doc_inline = re.sub(r"```.*?```", "", doc, flags=re.S)
    doc_names = {}
    for ln, line in enumerate(doc_inline.splitlines(), 1):
        for chunk in re.findall(r"`([^`]+)`", line):
            for w in IDENT.findall(chunk):
                doc_names.setdefault(w, ln)
    def in_code(w):
        """Имя есть в коде словом или частью составного имени через «_» (list_set в _cmd_list_set)."""
        if w in code_words:
            return True
        return re.search(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(w), alltext) is not None

    missing = sorted((ln, w) for w, ln in doc_names.items()
                     if w not in ignore and not w.endswith("_") and not in_code(w))
    print(f"\nНЕТ_В_КОДЕ ({len(missing)}): имя в документе — не найдено в коде")
    for ln, w in missing:
        print(f"  стр. {ln}: {w}")

    # 2. Ключи кода, которых нет в документе (ни в кавычках, ни просто словом).
    doc_words = set(IDENT.findall(doc))
    keys = {}
    for f, text in code.items():
        for ln, line in enumerate(text.splitlines(), 1):
            if line.lstrip().startswith(("#", "//")):
                continue
            for pat in KEY_PATTERNS:
                for m in pat.finditer(line):
                    for k in re.findall(r"[a-z_][a-z0-9_]{2,}", m.group(1)):
                        keys.setdefault(k, f"{f.name}:{ln}")
    undoc = sorted((where, k) for k, where in keys.items() if k not in doc_words and k not in ignore)
    print(f"\nНЕТ_В_ДОКУМЕНТЕ ({len(undoc)}): строковый ключ в коде — не упомянут в документе")
    for where, k in undoc:
        print(f"  {where}: {k}")

    # 3. Значения из таблиц документа против присваиваний в коде.
    print("\nЗНАЧЕНИЕ: число в таблице документа ≠ число в коде")
    n = 0
    for ln, line in enumerate(doc.splitlines(), 1):
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        m = re.fullmatch(r"`([A-Za-z_][A-Za-z0-9_]*)`", cells[0]) if cells else None
        if not m:
            continue
        name = m.group(1)
        doc_nums = {c.replace(" ", "").replace(" ", "") for c in cells[1:]
                    if re.fullmatch(r"-?\d[\d  ]*(?:[.,]\d+)?", c)}
        if not doc_nums:
            continue
        code_vals = {}
        for f, text in code.items():
            for cm in re.finditer(r"""(?:["']%s["']\s*:|\b%s\s*=(?!=))\s*%s""" % (name, name, NUM), text):
                code_vals.setdefault(cm.group(1).replace("_", ""), f"{f.name}:{text[:cm.start()].count(chr(10)) + 1}")
        if code_vals and not (doc_nums & set(code_vals)):
            n += 1
            got = ", ".join(f"{v} ({w})" for v, w in code_vals.items())
            print(f"  стр. {ln}: {name} — в документе {', '.join(sorted(doc_nums))}, в коде {got}")
    if not n:
        print("  расхождений не найдено")


if __name__ == "__main__":
    main()
