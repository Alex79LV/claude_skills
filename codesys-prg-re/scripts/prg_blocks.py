# -*- coding: utf-8 -*-
"""Мини-декомпилятор POU CoDeSys 2.3 SP RTE (x86) → псевдокод в стиле ST по шагам. Ghidra не нужна.

Зачем: длинные автоматы шагов Ghidra не декомпилирует (тайм-аут), а компилятор CoDeSys 2.3 пишет однообразный код
(значение в eax, второе в edx, `setcc al / test al,1 / jnz конец_IF`) — хватает линейного символьного прохода
с восстановлением IF/ELSE/WHILE по адресам переходов.

ЧИТАЕТ DEFAULT.PRG, symbols.csv и locals.csv (prg_symbols.py, prg_locals.py), необязательный файл имён. ПИШЕТ --out (.md)
и рядом .json. Нужен ndisasm (NASM): ищется в PATH и C:\\msys64\\ucrt64\\bin, иначе --ndisasm ПУТЬ.

Запуск:
  python -X utf8 prg_blocks.py DEFAULT.PRG symbols.csv [locals.csv] --out blocks.md [--pou 365,366] [--alias alias.csv]
Без --pou разбираются все POU с цепочкой из 4 и более шагов.
alias.csv — имена, выведенные из кода (адрес hex):
  363CA;WText              переменная
  43B57;JobWKX;1;4;2       массив: адрес элемента 0, первый индекс, последний, размер элемента

Что знать о результате:
- нераспознанная команда остаётся строкой `(* asm … *)`, её число — в шапке POU: пробел виден, а не пропущен;
- `A := A + 100` в отдельной крошечной POU — действие «следующий шаг», показывается на месте вызова;
- vXXXXX — адрес без имени; `x^.N` — поле через указатель;
- arg1 у функционального блока — указатель на экземпляр, `arg1^.N` — его поле по смещению N (hex);
- REAL (fld/fstp…) не разбирается — остаётся asm.
"""
import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.setrecursionlimit(20000)  # цепочка ELSIF из сотен шагов = вложенность else
PROLOG = b"\x55\x8b\xec"
REG = {"ax": "eax", "al": "eax", "dx": "edx", "dl": "edx", "cx": "ecx", "cl": "ecx"}
REGS = ("eax", "edx", "ecx", "edi", "esi", "ebx")


class Prg:
    """Проект: код, имена, таблица POU. Только чтение."""

    def __init__(self, prg, csvs, alias=None, ndisasm=None):
        self.code = Path(prg).read_bytes()
        self.var, self.pou, self.ext, self.array, self.whole = {}, {}, {}, {}, {}
        for fn in csvs:                                   # поздний файл важнее: поле экземпляра точнее глобального имени
            seen = {}                                     # в одном файле первое имя — элемент, последнее — весь массив
            with open(fn, encoding="utf-8") as f:
                for r in csv.reader(f, delimiter=";"):
                    if r[0] == "VAR" and r[4]:
                        first = seen.setdefault(int(r[2], 16), r[4])
                        self.var[int(r[2], 16)] = first
                        if r[4] != first:
                            self.whole[first] = r[4]      # для копирования целиком (rep movsd)
                    elif r[0] == "POU":
                        self.pou[int(r[1])] = (int(r[2], 16), int(r[3], 16), r[4])
                    elif r[0] == "EXT":
                        self.ext[int(r[1])] = r[4]
        if alias:
            for line in Path(alias).read_text(encoding="utf-8").splitlines():
                p = [x.strip() for x in line.split("#")[0].split(";")]
                if len(p) >= 5:
                    self.array[int(p[0], 16)] = (p[1], int(p[2]), int(p[3]), int(p[4]))
                elif len(p) >= 2:
                    self.var[int(p[0], 16)] = p[1]
        # якорь: адрес POU — смещение от начала файла, там стоит пролог. Сдвиг на длину заголовка не роняет разбор,
        # а молча теряет начало каждой функции (первый шаг), поэтому проверка обязательна
        ok = sum(self.code[a:a + 3] == PROLOG for a, _, _ in self.pou.values())
        if not self.pou or ok < 0.9 * len(self.pou):
            raise SystemExit(f"пролог 55 8B EC стоит только у {ok} из {len(self.pou)} POU — symbols.csv не от этого PRG")
        self.ndisasm = ndisasm or shutil.which("ndisasm") or r"C:\msys64\ucrt64\bin\ndisasm.exe"
        if not os.path.exists(self.ndisasm):
            raise SystemExit("не найден ndisasm (ставится с NASM) — укажите --ndisasm")
        self.const = self._consts()
        self._next = {}

    def _consts(self):
        """Константы VAR_GLOBAL CONSTANT: адрес без имени, куда весь код пишет один раз и одно число."""
        cnt, writes = {}, {}
        for pat, size in ((rb"\xB0(.)(?:\x04\x00)*\xA2(....)", 1), (rb"\xB8(....)(?:\x04\x00)*\x66?[\xA3\xA2](....)", 4)):
            for m in re.finditer(pat, self.code, re.S):
                cnt.setdefault(int.from_bytes(m.group(2), "little"), set()).add(int.from_bytes(m.group(1), "little"))
        for m in re.finditer(rb"[\xA2\xA3](....)", self.code, re.S):
            a = int.from_bytes(m.group(1), "little")
            writes[a] = writes.get(a, 0) + 1
        lo, hi = (min(self.var), max(self.var)) if self.var else (0, 0)
        return {a: next(iter(v)) for a, v in cnt.items()
                if lo <= a <= hi and len(v) == 1 and writes.get(a) == 1 and a not in self.var}

    def name(self, a, write=False):
        """Имя по адресу; константа — её значением, но не там, где в неё пишут."""
        if a in self.var:
            return self.var[a]
        if a in self.const and not write:
            return str(self.const[a])
        for base, (nm, lo, hi, size) in self.array.items():
            if a == base:
                return nm
            if (a - base) % size == 0 and lo <= (a - base) // size <= hi:
                return f"{nm}[{(a - base) // size}]"
        return f"v{a:05X}"

    def disasm(self, addr, size):
        """[(адрес, команда)]. Строки внутри кода (`call` через данные) вырезаны, на их месте — `str "…"`."""
        b, strings, i = bytearray(self.code[addr:addr + size]), {}, 0
        while i < len(b) - 5:
            if b[i] == 0xE8:
                n = int.from_bytes(b[i + 1:i + 5], "little", signed=True)
                d = bytes(b[i + 5:i + 5 + n]) if 0 < n <= 260 else b""
                if d and i + 5 + n <= len(b) and d.endswith(b"\0") and all(32 <= c < 127 for c in d.rstrip(b"\0")):
                    strings[i] = d.rstrip(b"\0").decode("ascii")
                    b[i:i + 5 + n] = b"\x90" * (5 + n)
                    i += 5 + n
                    continue
            i += 1
        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as f:
            f.write(b)
        try:
            txt = subprocess.run([self.ndisasm, "-b", "32", f.name], capture_output=True, text=True, check=True).stdout
        finally:
            os.unlink(f.name)
        out = []
        for line in txt.splitlines():
            m = re.match(r"([0-9A-F]{8})\s+[0-9A-F]+\s+(.*)", line)
            if m:
                a, t = int(m.group(1), 16), m.group(2).strip()
                out.append((a, f'str "{strings[a]}"' if a in strings else "nop" if t in ("nop", "add al,0x0") else t))
        return out

    def step_action(self, slot):
        """(переменная, шаг), если POU slot — действие «следующий шаг» `A := A + N`; иначе None."""
        if slot not in self._next:
            self._next[slot] = None                        # от рекурсии
            if self.pou[slot][1] <= 64:
                t = Fn(self, slot).tree
                m = re.fullmatch(r"\((.+) \+ (\d+)\)", t[0][2]) if len(t) == 1 and t[0][0] == "set" else None
                if m and m.group(1) == t[0][1]:
                    self._next[slot] = (t[0][1], int(m.group(2)))
        return self._next[slot]


class Fn:
    """Одна POU: .tree — дерево операторов, .unknown — число нераспознанных команд.
    Операторы: ('set',имя,выр) ('call',текст) ('next',перем,N) ('if',усл,[то],[иначе]) ('loop',усл,[тело]) ('asm',текст)."""

    OPS = {"setnz": "<>", "setz": "=", "setg": ">", "setng": "<=", "setl": "<", "setnl": ">=", "seta": ">",
           "setna": "<=", "setc": "<", "setnc": ">=", "setb": "<", "setae": ">="}
    # служебное: пролог и эпилог, чистка стека, проверка делителя, приведение BOOL к 0/1
    NOISE = re.compile(r"nop|ret|leave|test al,0x1|(add|sub) esp,.*|or ecx,ecx|and eax,0x1|mov ebp,esp|cdq|cwde")

    def __init__(self, prg, num):
        self.p, self.num = prg, num
        a, z, self.name = prg.pou[num]
        self.ins = prg.disasm(a, z)
        self.idx = {ad: k for k, (ad, _) in enumerate(self.ins)}
        self.unknown = 0
        # конец тела: эпилог — с него начинается хвост из pop/leave/ret, переход туда = RETURN
        k = len(self.ins)
        while k and re.match(r"nop|pop|leave|ret", self.ins[k - 1][1]):
            k -= 1
        self.end = k
        # пролог: push ebp / mov ebp,esp / push …
        k = 0
        while k < self.end and re.match(r"push (ebp|ebx|edx|edi|esi|ecx)$|mov ebp,esp$|nop$", self.ins[k][1]):
            k += 1
        self.tree = self.block(k, self.end)

    @staticmethod
    def split(e):
        """«(X AND Y)» → (X, 'AND', Y) по оператору верхнего уровня; иначе None."""
        if not (e.startswith("(") and e.endswith(")")):
            return None
        d = 0
        for k, ch in enumerate(e):
            d += (ch == "(") - (ch == ")")
            if d == 0 and k < len(e) - 1:
                return None
            if d == 1:
                for op in (" AND ", " OR "):
                    if e.startswith(op, k):
                        return e[1:k], op.strip(), e[k + len(op):-1]
        return None

    @classmethod
    def neg(cls, e):
        """Отрицание: сравнения разворачиваются, И/ИЛИ — по де Моргану."""
        if e.startswith("NOT "):
            return e[4:]
        s = cls.split(e)
        if s:
            return f"({cls.neg(s[0])} {'OR' if s[1] == 'AND' else 'AND'} {cls.neg(s[2])})"
        m = re.fullmatch(r"\((.+) (<>|=|<=|>=|<|>) (.+)\)", e)
        if m:
            inv = {"<>": "=", "=": "<>", "<": ">=", ">=": "<", ">": "<=", "<=": ">"}
            return f"({m.group(1)} {inv[m.group(2)]} {m.group(3)})"
        return f"NOT {e}"

    @staticmethod
    def target(ops):
        m = re.search(r"0x([0-9a-f]+)$", ops)
        return int(m.group(1), 16) if m else None

    @staticmethod
    def unadr(e):
        m = re.fullmatch(r"ADR\((.+)\)", e)
        return m.group(1) if m else e

    def block(self, k, end, regs=None):
        """Операторы команд [k, end). regs — регистры на входе: в ebx функционального блока лежит указатель на
        экземпляр (arg1), он загружен один раз в начале и нужен во всех ветках."""
        out, stack, cmp_, skip_copy = [], [], None, False
        r = dict(regs) if regs else dict.fromkeys(REGS, "?")

        def sub(a, b):
            """Вложенный кусок — со своей копией регистров; после ветвления eax/edx/ecx неизвестны."""
            return self.block(a, b, r)

        def forget():
            """После ветвления eax/edx/ecx неизвестны. Пустой IF — проверка делителя перед div: он ничего не портит."""
            last = out[-1]
            if last[2] or (last[0] == "if" and last[3]):
                r.update(eax="?", edx="?", ecx="?")
            else:
                out.pop()

        def mem(op, write=False):
            """Операнд в памяти → имя. Регистр с базой 0x1000 и выше — массив, меньше — поле через указатель."""
            m = re.fullmatch(r"\[0x([0-9a-f]+)\]", op)
            if m:
                return self.p.name(int(m.group(1), 16), write)
            m = re.fullmatch(r"\[ebp([+-])0x([0-9a-f]+)\]", op)
            if m:                                          # аргументы функции с ebp+8, локальные ниже ebp
                n = int(m.group(2), 16)
                return f"arg{(n - 4) // 4}" if m.group(1) == "+" else f"loc{n:X}"
            m = re.fullmatch(r"\[(e..)\+0x([0-9a-f]+)\]", op)
            if m:
                base, ix = int(m.group(2), 16), r.get(m.group(1), "?")
                if base in self.p.array:
                    nm, _, _, size = self.p.array[base]
                    i = ix if size == 1 else re.sub(rf"^\((.+) \* {size}\)$", r"\1", ix)
                    if size == 1 or i != ix:
                        return f"{nm}[{i}]"
                return f"{self.p.name(base)}[{ix}]" if base >= 0x1000 else f"{ix}^.{base:X}"
            m = re.fullmatch(r"\[(e..)\+(e..)(?:\*1)?\+0x([0-9a-f]+)\]", op)
            if m:                                          # массив внутри экземпляра: указатель + индекс + смещение
                return f"{r.get(m.group(1), '?')}^.{int(m.group(3), 16):X}[{r.get(m.group(2), '?')}]"
            if op == "[esp]":
                return "arg_out"                           # аргумент, который кладут на стек перед вызовом
            m = re.fullmatch(r"\[(e..)\]", op)
            return self.unadr(r.get(m.group(1), "?")) + ("" if r.get(m.group(1), "?").startswith("ADR(") else "^") if m else op

        def unk(t):
            out.append(("asm", t))
            self.unknown += 1

        while k < end:
            t = self.ins[k][1]
            k += 1
            if t.startswith("str "):                       # lea eax,[приёмник] / push eax / call через строку
                out.append(("set", self.unadr(stack.pop()) if stack else "?", "'" + t[5:-1] + "'"))
                skip_copy = True
                continue
            if self.NOISE.fullmatch(t):
                continue
            if skip_copy:                                  # копирование строки (rep movsd и хвост) уже учтено
                if t.split(" ")[0] in ("pop", "push", "mov", "rep", "movsb", "movsw", "movsd", "xor", "add") \
                        and not re.match(r"mov (al|ax|eax),\[|mov \[0x", t):
                    skip_copy = not (t.startswith("mov") and "[edi]" in t)
                    continue
                skip_copy = False
            mn, _, ops = t.partition(" ")
            ops = re.sub(r"\b(byte|dword|word) ", "", ops).strip()
            a, _, b = ops.partition(",")
            m = re.fullmatch(r"0x([0-9a-f]+)", b)
            imm = int(m.group(1), 16) if m else None
            ra, rb = REG.get(a, a), REG.get(b, b)
            if mn in ("mov", "movsx", "movzx") and ra in REGS:
                r[ra] = str(imm) if imm is not None else mem(b) if b.startswith("[") else r.get(rb, "?")
            elif mn == "mov" and a.startswith("["):
                out.append(("set", mem(a, True), str(imm) if imm is not None else r.get(rb, "?")))
            elif mn == "lea" and ra in REGS:
                mm = re.fullmatch(r"\[0x([0-9a-f]+)\]", b)
                r[ra] = "ADR(" + (self.p.name(int(mm.group(1), 16), True) if mm else mem(b, True)) + ")"
            elif mn in ("xor", "sub") and ra == rb and ra in REGS:
                r[ra] = "0"
            elif mn == "xor" and ra == "eax" and imm == 1:
                r["eax"] = self.neg(r["eax"])
            elif mn in ("and", "or", "xor") and ra in REGS and rb in REGS:
                r[ra] = f"({r[rb]} {mn.upper()} {r[ra]})"
            elif mn in ("and", "or", "xor") and ra in REGS and imm is not None:
                r[ra] = f"({r[ra]} {mn.upper()} {imm})"
            elif mn in ("and", "or", "xor") and a.startswith("[") and rb in REGS:
                out.append(("set", mem(a, True), f"({mem(a)} {mn.upper()} {r[rb]})"))
            elif mn == "not" and ops in REGS:
                r[ops] = self.neg(r[ops])
            elif mn == "add" and ra == "eax" and rb == "edx":
                x, y = r["eax"], r["edx"]
                r["eax"] = f"({y} + {x})" if x.isdigit() else f"({x} + {y})"
            elif mn in ("add", "sub") and ra in REGS and (rb in REGS or imm is not None):
                r[ra] = f"({r[ra]} {'+' if mn == 'add' else '-'} {imm if imm is not None else r[rb]})"
            elif mn == "shl" and ra in REGS and imm is not None:
                r[ra] = f"({r[ra]} * {1 << imm})"
            elif mn == "imul" and ra == "eax" and self.target(ops) is not None:
                r["eax"] = f"({r['eax']} * {self.target(ops)})"
            elif mn in ("mul", "imul") and ops in ("edx", "eax,edx"):
                r["eax"] = f"({r['eax']} * {r['edx']})"
            elif mn in ("div", "idiv") and ops == "ecx":
                r["eax"], r["edx"] = f"({r['eax']} / {r['ecx']})", f"({r['eax']} MOD {r['ecx']})"
            elif mn == "xchg" and ra in REGS and rb in REGS:
                r[ra], r[rb] = r[rb], r[ra]
            elif mn == "test" and ra == rb:                # test eax,eax — сравнение с нулём
                cmp_ = (r.get(ra, "?"), "0")
            elif mn == "push":
                stack.append(r.get(ops, mem(ops) if ops.startswith("[") else ops))
            elif mn == "pop" and ops in r:
                r[ops] = stack.pop() if stack else "?"
            elif mn == "cmp":
                cmp_ = (mem(a) if a.startswith("[") else r.get(ra, "?"),
                        str(imm) if imm is not None else mem(b) if b.startswith("[") else r.get(rb, "?"))
            elif mn in self.OPS and a == "al":
                r["eax"] = f"({cmp_[0]} {self.OPS[mn]} {cmp_[1]})" if cmp_ else "?"
            elif mn == "rep":
                x, y = self.unadr(r["edi"]), self.unadr(r["esi"])
                out.append(("set", self.p.whole.get(x, x), self.p.whole.get(y, y)))
            elif mn in ("movsb", "movsw", "movsd"):        # хвост копирования после rep movsd
                pass
            elif mn == "call" and re.search(r"\[0x[0-9a-f]+\]", ops):
                slot = int(re.search(r"\[0x([0-9a-f]+)\]", ops).group(1), 16) // 4
                act = self.p.step_action(slot) if slot in self.p.pou and slot != self.num else None
                nm = self.p.ext.get(slot) or (self.p.pou[slot][2] if slot in self.p.pou else f"slot{slot}")
                if act:
                    out.append(("next",) + act)
                else:
                    args = [x for x in stack[-3:] if x != "?"] if slot in self.p.ext else []
                    out.append(("call", f"{nm}({', '.join(args)})"))
                if slot in self.p.ext:
                    stack = []
                r["eax"] = nm + "()"
            elif mn in ("jnz", "jz") and self.target(ops) in self.idx:
                kt = self.idx[self.target(ops)]
                cond = self.neg(r["eax"]) if mn == "jnz" else r["eax"]
                if kt <= k:
                    unk(f"IF {cond}: переход назад {ops}")
                    continue
                if kt > end:                               # за конец куска: условие накрывает весь его остаток
                    out.append(("if", cond, sub(k, end), []))
                    forget()
                    k = end
                    continue
                j = kt - 1                                 # последняя команда тела: jmp вперёд = ELSE, назад = цикл
                while j > k and self.ins[j][1] == "nop":
                    j -= 1
                jt = self.ins[j][1]
                ke = self.idx.get(self.target(jt)) if j >= k and jt.startswith("jmp") else None
                if ke is not None and ke <= k:
                    out.append(("loop", cond, sub(k, j)))
                    k = kt
                elif ke is not None and ke > kt:
                    ke = min(ke, end)
                    out.append(("if", cond, sub(k, j), sub(kt, ke)))
                    k = ke
                else:
                    out.append(("if", cond, sub(k, j if ke == kt else kt), []))
                    k = kt
                forget()
            elif mn == "jmp":                              # jmp, не съеденный IF и циклом: RETURN, EXIT или пустой переход
                kt = self.idx.get(self.target(ops))
                if kt is not None and kt >= self.end:
                    if any(x[1] != "nop" for x in self.ins[k:end]) or end != self.end:
                        out.append(("call", "RETURN"))
                elif kt != k:
                    unk(t)
            else:
                unk(t)
        return out


def step_numbers(cond):
    """(переменная, [N…]) для `(X = N)` и `((X = N) OR (X = M))`; иначе None."""
    s = Fn.split(cond)
    if s and s[1] == "OR":
        x, y = step_numbers(s[0]), step_numbers(s[2])
        return (x[0], x[1] + y[1]) if x and y and x[0] == y[0] else None
    m = re.fullmatch(r"\(([^()]+) = (\d+)\)", cond)
    return (m.group(1), [int(m.group(2))]) if m else None


def chain_len(stm, var):
    """Число шагов в самой длинной цепочке IF var = N … ELSIF внутри stm (тела шагов не в счёт)."""
    best = here = 0
    for s in stm:
        if s[0] == "if":
            n = step_numbers(s[1])
            if n and n[0] == var:
                here += len(n[1]) + chain_len(s[3], var)
            else:
                best = max(best, chain_len(s[2], var), chain_len(s[3], var))
        elif s[0] == "loop":
            best = max(best, chain_len(s[2], var))
    return max(best, here)


def step_var(tree):
    """(переменная шага, число шагов) — та, по которой идёт самая длинная цепочка."""
    names = set()

    def walk(stm):
        for s in stm:
            if s[0] == "if":
                n = step_numbers(s[1])
                if n:
                    names.add(n[0])
                walk(s[2])
                walk(s[3])
            elif s[0] == "loop":
                walk(s[2])
    walk(tree)
    return max(((v, chain_len(tree, v)) for v in sorted(names)), key=lambda x: x[1], default=(None, 0))


def steps_of(tree, var):
    """(код вне цепочки, [(N, тело)]). Цепочка может лежать внутри условия — оно остаётся в коде вне цепочки пометкой.
    Код после цепочки тоже сохраняется: он выполняется на каждом шаге. Цепочек по одной переменной бывает несколько
    (по режимам): повторный шаг дописывается к первому с пометкой, под каким условием он стоит."""
    steps, at = [], {}

    def walk(stm, ctx=""):
        rest = []
        for s in stm:
            n = step_numbers(s[1]) if s[0] == "if" else None
            if n and n[0] == var:
                new = not steps
                for x in n[1]:
                    if x in at:
                        at[x] += [("asm", f"ещё одна ветка шага{': ' + ctx if ctx else ''}")] + s[2]
                    else:
                        at[x] = list(s[2])
                        steps.append((x, at[x]))
                other = walk(s[3], ctx)
                if new:
                    rest.append(("asm", f"шаги по {var}"))
                if other:
                    rest.append(("if", f"({var} — другой шаг)", other, []) if new else other[0])
                    rest.extend(other[1:] if not new else [])
            elif s[0] == "if" and max(chain_len(s[2], var), chain_len(s[3], var)) >= 2:
                rest.append(("if", s[1], walk(s[2], s[1]), walk(s[3], Fn.neg(s[1]))))
            elif s[0] == "loop" and chain_len(s[2], var) >= 2:
                rest.append(("loop", s[1], walk(s[2], ctx)))
            else:
                rest.append(s)
        return rest
    return walk(tree), steps


def fmt(stm, ind=0, next_text=None):
    """Псевдокод ST с отступами. next_text: {(переменная, N): текст} для действий «шаг + N»: у проекта бывают
    и +100, и +10, и +1 (подшаг), поэтому N виден всегда, если текст не задан явно."""
    pad, out = "  " * ind, []
    for s in stm:
        if s[0] == "set":
            out.append(f"{pad}{s[1]} := {s[2]};")
        elif s[0] == "call":
            out.append(f"{pad}{s[1]};")
        elif s[0] == "next":
            out.append(pad + ((next_text or {}).get((s[1], s[2])) or f"{s[1]} := ({s[1]} + {s[2]});"))
        elif s[0] == "if":
            then, other = fmt(s[2], ind + 1, next_text), fmt(s[3], ind + 1, next_text)
            if then or other:                              # пустой IF — след проверки делителя
                out += [f"{pad}IF {s[1] if then else Fn.neg(s[1])} THEN"] + (then or other)
                if then and other:
                    out += [f"{pad}ELSE"] + other
                out.append(f"{pad}END_IF")
        elif s[0] == "loop":
            out += [f"{pad}WHILE {s[1]} DO"] + fmt(s[2], ind + 1, next_text) + [f"{pad}END_WHILE"]
        else:
            out.append(f"{pad}(* {s[1]} *)")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("prg")
    ap.add_argument("csv", nargs="+", help="symbols.csv [locals.csv]")
    ap.add_argument("--out", required=True)
    ap.add_argument("--pou", help="номера через запятую")
    ap.add_argument("--alias")
    ap.add_argument("--ndisasm")
    q = ap.parse_args()
    p = Prg(q.prg, q.csv, q.alias, q.ndisasm)
    nums = [int(x) for x in q.pou.split(",")] if q.pou else sorted(p.pou)
    bad = [n for n in nums if n not in p.pou]
    if bad:
        raise SystemExit(f"нет таких POU: {bad}")
    res, md = {}, ["# Шаги POU (псевдокод)\n", "Собрано `prg_blocks.py` из машинного кода, вручную не править.\n"]
    for n in nums:
        if not q.pou and p.pou[n][1] < 120:                # в такую POU цепочка из 4 шагов не влезет
            continue
        f = Fn(p, n)
        var, cnt = step_var(f.tree)
        if not q.pou and cnt < 4:
            continue
        pre, steps = steps_of(f.tree, var) if cnt >= 2 else (f.tree, [])
        res[f.name] = dict(pou=n, stepvar=var if steps else None, unknown=f.unknown, pre=fmt(pre),
                           steps=[[s, fmt(b)] for s, b in steps])
        md.append(f"\n## {f.name} (POU {n}, шаг — `{var if steps else 'нет'}`, шагов {len(steps)}, "
                  f"нераспознано команд {f.unknown})\n")
        if pre:
            md.append("### вне шагов (каждый цикл)\n```\n" + "\n".join(res[f.name]["pre"]) + "\n```")
        for s, b in res[f.name]["steps"]:
            md.append(f"### шаг {s}\n```\n" + "\n".join(b) + "\n```")
    out = Path(q.out)
    out.write_text("\n".join(md) + "\n", encoding="utf-8", newline="\n")
    out.with_suffix(".json").write_text(json.dumps(res, ensure_ascii=False, indent=0), encoding="utf-8", newline="\n")
    print(f"POU {len(res)}, шагов {sum(len(x['steps']) for x in res.values())}, "
          f"нераспознано команд {sum(x['unknown'] for x in res.values())} -> {out}")


if __name__ == "__main__":
    main()
