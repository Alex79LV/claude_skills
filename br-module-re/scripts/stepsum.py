"""Сводка шагов последовательности (CASE по номеру шага) из псевдокода br2st.py.

Для каждого шага: имя (присваивание *.Step.Text), переходы (присваивания переменной шага)
с условиями и все прочие присваивания с условиями. Условие — цепочка вложенных IF, каждое
действует до своей метки «иначе». GOTO не прослеживаются: условие ELSE-ветки в редких местах
показывается неточно — сверяйте с псевдокодом. Только ЧИТАЕТ псевдокод, пишет Markdown.

Запуск: python -X utf8 stepsum.py <псевдокод> <вывод.md> [переменная шага]
Переменная шага по умолчанию — самая частая X в строках «IF (X = N) THEN», где X кончается на .Nr.
"""
import re
import sys
from collections import Counter

src, out = sys.argv[1], sys.argv[2]
lines = open(src, encoding="utf-8").read().splitlines()
stepvar = sys.argv[3] if len(sys.argv) > 3 else None
if not stepvar:
    cnt = Counter(m.group(1) for ln in lines
                  if (m := re.match(r"IF \((\S+\.Nr) = \d+\) THEN", ln)))
    if not cnt:
        sys.exit("переменная шага не найдена: укажите её третьим аргументом")
    stepvar = cnt.most_common(1)[0][0]

head_re = re.compile(r"IF \(" + re.escape(stepvar) + r" = (\d+)\) THEN\s+\(иначе -> (L[0-9a-f]+)\)")
zero_re = re.compile(r"IF NOT " + re.escape(stepvar) + r" THEN\s+\(иначе -> (L[0-9a-f]+)\)")
steps, cur, conds = [], None, []
for li, ln in enumerate(lines):
    m, z = head_re.match(ln), zero_re.match(ln)
    # Ветка CASE пишет имя шага в первых строках (иногда после короткого IF); проверка номера
    # шага вне CASE (например, выбор номера для экрана) имени не пишет — её заголовком не считаем.
    if m or z:
        named = False
        for x in lines[li + 1:li + 16]:
            if head_re.match(x) or zero_re.match(x):
                break
            if x.lstrip().split(" ")[0].endswith("Step.Text"):
                named = True
                break
        if not named:
            m = z = None
    if m or z:  # шаг 0 компилятор проверяет как «NOT шаг»
        cur = {"n": int(m.group(1)) if m else 0, "end": (m or z).group(2 if m else 1),
               "name": "", "trans": [], "acts": []}
        steps.append(cur)
        conds = []
        continue
    if cur is None:
        continue
    if (lab := re.match(r"(L[0-9a-f]+):$", ln)):
        if lab.group(1) == cur["end"]:
            cur = None
        else:
            conds = [(c, l) for c, l in conds if l != lab.group(1)]
        continue
    if (mi := re.match(r"IF (.*) THEN\s+\(иначе -> (L[0-9a-f]+)\)", ln)):
        conds.append((mi.group(1), mi.group(2)))
        continue
    if (ma := re.match(r"\s+(\S+) := (.*);", ln)):
        dst, val = ma.groups()
        c = " И ".join(x for x, _ in conds) or "—"
        if dst == stepvar:
            cur["trans"].append((val, c))
        elif dst.endswith("Step.Text"):
            cur["name"] = val.strip("'")
        else:
            cur["acts"].append((dst, val, c))

with open(out, "w", encoding="utf-8") as f:
    f.write(f"# Шаги последовательности `{stepvar}`\n\n"
            "Из псевдокода br2st.py. Условие — вложенные IF над действием; «—» — каждый цикл, "
            "пока шаг активен.\n\n")
    for s in sorted(steps, key=lambda x: x["n"]):
        f.write(f"## {s['n']} {s['name']}\n\n")
        if s["trans"]:
            f.write("**Переходы:**\n\n" + "".join(f"- → **{v}** при `{c}`\n" for v, c in s["trans"]) + "\n")
        if s["acts"]:
            f.write("**Действия:**\n\n" + "".join(
                f"- `{d} := {v}`" + ("" if c == "—" else f" при `{c}`") + "\n" for d, v, c in s["acts"]) + "\n")
print(f"переменная шага {stepvar}, шагов {len(steps)}")
