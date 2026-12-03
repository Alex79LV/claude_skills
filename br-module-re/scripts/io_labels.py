"""Подписи входов/выходов к псевдокоду и сводке шагов.

Источник подписей — файл конфигурации железа визуализации в формате MatrixText
(строки «D:IoPoint[канал].Variable=имя;» и «D:IoPoint[канал].Description=текст;»),
например FlexVis/resources/BuRHardwareTreePresets.xml. Дописывает в конец строк псевдокода
комментарий «// имя = подпись» (до трёх имён на строку), в сводку — таблицу использованных IO.
Только ЧИТАЕТ исходные файлы; пишет <файл>.io.txt / .io.md рядом с ними.

Запуск: python -X utf8 io_labels.py <файл подписей> <псевдокод> [сводка.md]
"""
import re
import sys
from pathlib import Path

labels_path, st_path = sys.argv[1], Path(sys.argv[2])
md_path = Path(sys.argv[3]) if len(sys.argv) > 3 else None

text = open(labels_path, encoding="utf-8-sig", errors="replace").read()
var, desc = {}, {}
for ch, attr, val in re.findall(r"D:IoPoint\[([^\]]+)\]\.(Variable|Description)=([^;\r\n]*)", text):
    (var if attr == "Variable" else desc)[ch] = val.strip()
io = {v: (ch, desc.get(ch, "")) for ch, v in var.items() if v}
word = re.compile(r"\b([A-Za-z_]\w*)\b")


def known(line):
    """IO-имена строки в порядке появления, без повторов."""
    seen = []
    for n in word.findall(line):
        if n in io and n not in seen:
            seen.append(n)
    return seen


out = []
for ln in st_path.read_text(encoding="utf-8").splitlines():
    names = known(ln)
    out.append(ln + ("   // " + "; ".join(f"{n} = {io[n][1]}" for n in names[:3]) if names else ""))
st_out = st_path.with_suffix(".io.txt")
st_out.write_text("\n".join(out), encoding="utf-8")
print(f"подписей в файле {len(io)}; псевдокод -> {st_out}")

if md_path:
    md = md_path.read_text(encoding="utf-8")
    used = sorted(set(known(md)))
    md += ("\n\n## Входы и выходы\n\n| Переменная | Канал | Подпись |\n|---|---|---|\n"
           + "".join(f"| `{n}` | {io[n][0]} | {io[n][1]} |\n" for n in used))
    md_out = md_path.with_suffix(".io.md")
    md_out.write_text(md, encoding="utf-8")
    print(f"IO в сводке {len(used)}; сводка -> {md_out}")
