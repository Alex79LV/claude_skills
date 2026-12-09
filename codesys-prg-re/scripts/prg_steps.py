# -*- coding: utf-8 -*-
"""Сводка автоматов шагов программ-станций CoDeSys по псевдокоду второго прохода.

Станция — программа, которой передан указатель на глобальный счётчик шага (поле `<POU>.p_…Step…` в locals.csv).
Для каждой: какие коды задания она принимает (`if (*p_X == N) { *p_X = N+1; Step = S; }`) и по каждому шагу — что
пишет (константы), что сравнивает (условия ожидания и ветвления вместе, без И/ИЛИ), куда переходит.

ЧИТАЕТ псевдокод второго прохода и locals.csv, ПИШЕТ markdown. Разбор текста приблизительный: точную логику
шага смотреть в псевдокоде.
Запуск: python -X utf8 prg_steps.py decomp.c locals.csv steps.md
"""
import os
import re

import sys

from prg_locals import split_functions



def num(s):
    """Число из псевдокода: 0x.., десятичное, отрицательный байт (-6 -> 250), символ '\\x1d'."""
    s = s.strip()
    if s.startswith("'"):
        body = s[1:-1]
        return ord(body.encode().decode("unicode_escape")) if body else 0
    v = int(s, 0)
    return v & 0xFF if -128 <= v < 0 else v


def block_at(text, pos):
    """Тело блока { … }, первая '{' после pos, с учётом вложенности."""
    i = text.index("{", pos)
    depth = 0
    for j in range(i, len(text)):
        if text[j] == "{":
            depth += 1
        elif text[j] == "}":
            depth -= 1
            if depth == 0:
                return text[i + 1:j]
    return text[i + 1:]


def short(name, pou):
    """Убрать префикс своей программы из имени поля: POU_514_p_Job_usJob_Maschine -> p_Job_usJob_Maschine."""
    return name[len(pou) + 1:] if name.startswith(pou + "_") else name


NUM = r"(-?0x[0-9a-f]+|-?\d+|'[^']*')"


def step_helpers(funcs):
    """Действия «следующий шаг»: функции, тело которых только прибавляет число к шагу станции.
    Пример (AKS 6xxx, POU_444): `uVar1 = (uint)ST_Ablauf_Step; ST_Ablauf_Step = (word)(uVar1 + 100);`.
    Возвращает {имя функции: (метка шага, приращение)}; вызов такой функции в шаге S означает переход на S + приращение."""
    out = {}
    rx = re.compile(r"uVar\d+ = \(uint\)(\w+_Step);\s*\1 = \(word\)\(uVar\d+ \+ (\d+)\);")
    for name, body in funcs.items():
        m = rx.search(body)
        if m and body.count(";") < 12:
            out[name] = (m.group(1), int(m.group(2)))
    return out


def analyse(pou, body, helpers=None):
    step = f"{pou}_Step"
    # вызовы действий «следующий шаг» именно этой станции
    adds = {h: inc for h, (lbl, inc) in (helpers or {}).items() if lbl == step}
    out = {"jobs": [], "steps": []}
    # Приём заданий: if (*p_Job_X == N) { *p_Job_X = M; Step = S; }
    for m in re.finditer(r"if \(\*(\w+) == " + NUM + r"\) \{", body):
        b = block_at(body, m.start())
        ack = re.search(r"\*" + re.escape(m.group(1)) + r" = " + NUM + ";", b)
        st = re.search(re.escape(step) + r" = " + NUM + ";", b)
        if ack and st:  # любое поле-указатель с квитанцией и переходом на шаг — приём задания
            out["jobs"].append((short(m.group(1), pou), num(m.group(2)), num(ack.group(1)), num(st.group(1))))
    # Шаги
    seen = set()
    for m in re.finditer(r"(?:if|else if) \(" + re.escape(step) + r" == " + NUM + r"\) \{", body):
        s = num(m.group(1))
        if s in seen:
            continue
        seen.add(s)
        b = block_at(body, m.start())
        writes = []
        for w in re.finditer(r"^\s*(\*?)([A-Za-z_]\w*)\s*=\s*" + NUM + r";", b, re.M):
            name = w.group(2)
            if name == step or name.startswith(("uVar", "iVar", "bVar", "puVar", "cVar", "sVar", "DAT_", "_DAT_")):
                continue
            writes.append(f"{w.group(1)}{short(name, pou)}={num(w.group(3))}")
        waits = []
        for c in re.finditer(r"(\*?)([A-Za-z_]\w*) (==|!=) " + NUM, b):
            name = c.group(2)
            if name == step or name.startswith(("uVar", "iVar", "bVar", "cVar", "sVar", "DAT_", "_DAT_", "extraout")):
                continue
            waits.append(f"{c.group(1)}{short(name, pou)}{c.group(3)}{num(c.group(4))}")
        nxt = {num(x) for x in re.findall(re.escape(step) + r" = " + NUM + ";", b)}
        for h, inc in adds.items():  # переход через действие «следующий шаг»
            if "(*p" + h + ")" in b:
                nxt.add(s + inc)
        nxt = sorted(nxt)
        out["steps"].append((s, list(dict.fromkeys(writes)), list(dict.fromkeys(waits)), nxt))
    return out


def main():
    if len(sys.argv) < 4:
        raise SystemExit(__doc__)
    dec, loc, OUT = sys.argv[1:4]
    funcs = split_functions(open(dec, encoding="utf-8").read())
    stations = {}
    for line in open(loc, encoding="utf-8").read().splitlines()[1:]:
        # жадный \w* — берётся последнее вхождение «Step» (uiStep_X, а не StepCounter): имя станции = хвост после него
        m = re.search(r";(\w+)\.p_\w*(?:Step|Schritt)_?(\w*);", line)
        if m:
            stations.setdefault(m.group(1), []).append(m.group(2))
        # правило 2 prg_locals.py: поле шага найдено через глобальную структуру состояния (station=<имя>)
        m2 = re.search(r";(\w+)\.Step;\w*;station=(\w+)$", line)
        if m2:
            stations.setdefault(m2.group(1), []).append(m2.group(2))
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write("# Автоматы шагов программ-станций CoDeSys\n\n")
        f.write("Сделано prg_steps.py по псевдокоду. Номера шагов — те же, что в глобальных счётчиках шага. "
                "«Пишет» — присваивания констант в теле шага; "
                "«Сравнивает» — все сравнения в теле шага: условия ожидания и ветвления вместе, без И/ИЛИ. "
                "Приставка `p_` — поле-указатель на глобальную переменную, `in_` — входное значение, `*` — запись или "
                "чтение через указатель.\n\n")
        helpers = step_helpers(funcs)
        for pou in sorted(stations):
            if pou not in funcs:
                continue
            a = analyse(pou, funcs[pou], helpers)
            f.write(f"## {pou} — {', '.join(stations[pou])}\n\n")
            if a["jobs"]:
                f.write("Принимает задания: " + "; ".join(
                    f"{j} = {n} → ответ {k}, шаг {s}" for j, n, k, s in a["jobs"]) + "\n\n")
            f.write("| Шаг | Пишет | Сравнивает | Дальше |\n|---|---|---|---|\n")
            for s, w, c, n in sorted(a["steps"]):
                f.write(f"| {s} | {', '.join(w)} | {', '.join(c[:12])}{' …' if len(c) > 12 else ''} | "
                        f"{', '.join(map(str, n))} |\n")
            f.write("\n")
    print(f"станций: {len(stations)} -> {OUT}")


if __name__ == "__main__":
    main()
