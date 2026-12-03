"""Перевод всех модулей задач из папки (USERROM) в псевдокод и индекс задач — для поиска
переменной по всему проекту: кто её пишет, кто читает.

Для каждого .br с заголовком задачи (0x5c) пишет <имя>.st.txt и <имя>.st.asm в папку вывода;
модули ФБ/библиотек и системные (без таблиц) пропускает с причиной. Индекс index.md: файл, размер,
переменная шага, число разных имён шагов, первые имена, глобальные структуры, которые пишет задача.
Только ЧИТАЕТ модули.

Запуск: python -X utf8 br_all.py <папка с .br> <папка вывода> [objdump]
Затем поиск: grep -n "Имя :=" <вывод>/*.st.txt  — кто пишет;  grep -n "Имя" — кто читает.
"""
import os
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brlib import Module  # noqa: E402
from br2st import disassemble, translate  # noqa: E402

src, out = Path(sys.argv[1]), Path(sys.argv[2])
objdump = (sys.argv[3] if len(sys.argv) > 3 else None) or os.environ.get("BR_OBJDUMP") \
    or shutil.which("objdump")
if not objdump:
    sys.exit("objdump не найден: укажите третьим аргументом или в BR_OBJDUMP")
out.mkdir(parents=True, exist_ok=True)

rows, skipped = [], []
for f in sorted(src.glob("*.br")):
    try:
        m = Module(str(f))
    except (ValueError, IndexError) as e:  # ФБ/библиотека или модуль без таблиц задачи
        skipped.append((f.name, str(e).split(": ", 1)[-1][:60]))
        continue
    if not m.vars:
        # заголовок как у задачи, но таблиц переменных нет — системный модуль B&R на C
        skipped.append((f.name, "нет таблицы переменных (системный модуль)"))
        continue
    try:
        asm, ins = disassemble(m, objdump)
        lines = translate(m, ins)
    except Exception as e:  # модуль задачи с нераспознаваемым кодом — в индекс с причиной
        skipped.append((f.name, f"ошибка перевода: {e}"[:60]))
        continue
    (out / f"{f.stem}.st.asm").write_text(asm, encoding="utf-8")
    (out / f"{f.stem}.st.txt").write_text("\n".join(lines), encoding="utf-8")
    # переменная шага — самая частая X в «IF (X.Nr = N)», имена шагов — строковые константы *.Step.Text
    cnt = Counter(mm.group(1) for ln in lines if (mm := re.match(r"IF \((\S+\.Nr) = \d+\) THEN", ln)))
    stepvar = cnt.most_common(1)[0][0] if cnt else ""
    names = [mm.group(1) for ln in lines if (mm := re.search(r"Step\.Text := '([^']*)'", ln))]
    writes = Counter(mm.group(1).split(".")[0] for ln in lines
                     if (mm := re.match(r"\s+([A-Z]\w*\.\w+)\S* := ", ln)))
    raw = sum(1 for x in lines if x.startswith("    ;;"))
    rows.append((f.name, len(m.data), stepvar, len(set(names)), ", ".join(dict.fromkeys(names))[:90],
                 ", ".join(n for n, _ in writes.most_common(4)), raw))

with open(out / "index.md", "w", encoding="utf-8") as fo:
    fo.write(f"# Задачи из `{src}`\n\n| Файл | Байт | Переменная шага | Имён шагов | Первые шаги | Пишет в | Нераспозн. |\n"
             "|---|---|---|---|---|---|---|\n")
    for r in rows:
        fo.write("| " + " | ".join(str(x) for x in r) + " |\n")
    fo.write("\n## Пропущены\n\n" + "".join(f"- `{n}` — {why}\n" for n, why in skipped))
print(f"задач {len(rows)}, пропущено {len(skipped)}; индекс {out / 'index.md'}")
