"""Машинный код задачи B&R (.br, SG4 x86) -> читаемый псевдокод ST с именами переменных.

Поток: вырезает секцию кода, дизассемблирует её objdump (GNU binutils, i386), затем
символически исполняет простые шаблоны компилятора Automation Basic/ST (стековые выражения
через EAX/EDX, переменные через таблицу указателей ESI) и печатает IF/присваивания/вызовы.
Что не распознано, остаётся строкой ';; адрес: команда'. Шаблоны — в FORMAT.md навыка.
Только ЧИТАЕТ модуль; пишет <вывод> и рядом <вывод>.asm (полный дизассемблер).

Запуск: python -X utf8 br2st.py <модуль.br> <вывод.st.txt> [путь к objdump]
objdump ищется в аргументе, в переменной BR_OBJDUMP, затем в PATH (на Windows — из MinGW/MSYS2).
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brlib import Module  # noqa: E402


def disassemble(m, objdump):
    """Секция кода -> список (адрес, команда AT&T). Адрес = смещение в файле модуля."""
    with tempfile.TemporaryDirectory() as td:
        binp = Path(td) / "code.bin"
        binp.write_bytes(m.data[m.code0:m.code1])
        res = subprocess.run([objdump, "-D", "-b", "binary", "-m", "i386",
                              f"--adjust-vma=0x{m.code0:x}", str(binp)],
                             capture_output=True, text=True, check=True)
    ins = []
    for line in res.stdout.splitlines():
        mm = re.match(r"\s*([0-9a-f]+):\t([0-9a-f ]+)\t(.*)", line)
        if mm:
            ins.append((int(mm.group(1), 16), mm.group(3).strip()))
    return res.stdout, ins


SETCC = {"sete": "=", "setne": "<>", "setl": "<", "setg": ">", "setle": "<=", "setge": ">=",
         "setb": "<", "seta": ">", "setbe": "<=", "setae": ">="}
NOISE = ("push   %ebp", "mov    %esp,%ebp", "push   %ebx", "push   %edi", "push   %esi",
         "pop    %ebx", "pop    %edi", "pop    %esi", "leave", "ret", "nop")


def translate(m, ins):
    """Символическое исполнение. Возвращает строки псевдокода.

    Регистры хранят выражения-строки; EBX — ('SLOT', N) после mov N(%esi),%ebx;
    EDI — ('IDX', индекс, масштаб) для обращений к элементам массива."""
    B = m.data
    labels = {int(x, 16) for _, t in ins for x in re.findall(r"j\w+\s+0x([0-9a-f]+)", t)}
    out, stack = [], []
    reg = {"eax": "?", "edx": "?", "ebx": None, "edi": None}
    last_cmp = skip_until = pending_str = last_adr = edge = None

    def name(off):
        """Имя по текущему EBX и смещению члена."""
        if reg["ebx"][0] == "SLOT":
            return m.slot_name(reg["ebx"][1], off)
        return f"{reg['ebx'][1]}^+{off}"  # разыменование указателя (ACCESS)

    for i, (a, t) in enumerate(ins):
        # Выражение длиннее 2000 символов — признак кода не того компилятора (системные модули
        # на C): строки растут без предела. Обрезаем, чтобы перевод оставался линейным.
        for r in ("eax", "edx"):
            if isinstance(reg[r], str) and len(reg[r]) > 2000:
                reg[r] = reg[r][:200] + "…"
        if skip_until is not None:
            if a < skip_until:
                continue
            skip_until = None
        if a in labels and edge is None:
            # на границе операторов стек компилятора пуст; метку внутри шаблона фронта
            # (je внутри EDGEPOS) пропускаем — там стек ещё держит операнды выражения
            out.append(f"L{a:x}:")
            stack = []
        # --- строковая константа: call через текст+\0, затем развёрнутый strcpy (rep movsb) ---
        if pending_str is not None:
            mm = re.match(r"lea\s+(?:0x([0-9a-f]+))?\(%ebx\),%eax", t)
            if mm and reg["ebx"]:
                last_adr = name(int(mm.group(1) or "0", 16))
            elif (mm := re.match(r"mov\s+(?:0x([0-9a-f]+))?\(%esi\),%ebx", t)):
                reg["ebx"] = ("SLOT", int(mm.group(1) or "0", 16))
            elif t.startswith("rep movsb"):
                out.append(f"    {last_adr} := {pending_str};")
            elif t.startswith("lea    -0x1(%edi),%eax"):
                pending_str = None
            continue
        # --- фронты: and $0xff ... mov %cl,(%edx); 'not %al' внутри — спадающий фронт ---
        if t == "test   %eax,%eax":
            last_cmp = (reg["eax"], "0")
            continue
        if t.startswith("and    $0xff,%eax"):
            edge = [reg["eax"], "EDGEPOS"]
            continue
        if edge is not None:
            if t.startswith("not    %al"):
                edge[1] = "EDGENEG"
            if t.startswith("mov    %cl,(%edx)"):
                reg["eax"], edge = f"{edge[1]}({edge[0]})", None
            continue
        mm = re.match(r"call\s+0x([0-9a-f]+)$", t)
        if mm:
            tgt = int(mm.group(1), 16)
            blob = B[a + 5:tgt] if 0 < tgt - a - 5 < 96 else b""
            if blob.endswith(b"\0") and blob.count(b"\0") == 1 and \
                    all(32 <= c < 127 or c >= 0xC0 for c in blob[:-1]):
                pending_str, skip_until = f"'{blob[:-1].decode('latin-1')}'", tgt
                continue
        # --- загрузки констант и пересылки ---
        if (mm := re.match(r"mov\s+\$0x([0-9a-f]+),%eax", t)):
            reg["eax"] = str(int(mm.group(1), 16)); continue
        if t == "xor    %eax,%eax":
            reg["eax"] = "0"; continue
        if t == "inc    %eax":
            e = reg["eax"]
            reg["eax"] = str(int(e) + 1) if isinstance(e, str) and e.isdigit() else f"({e}+1)"; continue
        if t == "mov    %eax,%edx":
            reg["edx"] = reg["eax"]; continue
        if t == "mov    %edx,%eax":
            reg["eax"] = reg["edx"]; continue
        if t == "xchg   %eax,%edx":
            reg["eax"], reg["edx"] = reg["edx"], reg["eax"]; continue
        if t.startswith("and    $0x1,%eax"):
            continue  # маска BOOL, значение не меняет
        if t == "mov    %eax,%ebx":
            reg["ebx"] = ("PTR", reg["eax"]); continue
        if (mm := re.match(r"mov\s+(?:0x([0-9a-f]+))?\(%esi\),%ebx", t)):
            reg["ebx"] = ("SLOT", int(mm.group(1) or "0", 16)); continue
        if (mm := re.match(r"(movzbl|movzwl|movsbl|movswl|mov)\s+(?:0x([0-9a-f]+))?\(%ebx\),%eax", t)) and reg["ebx"]:
            reg["eax"] = name(int(mm.group(2) or "0", 16)); continue
        if (mm := re.match(r"lea\s+(?:0x([0-9a-f]+))?\(%ebx\),%eax", t)) and reg["ebx"]:
            reg["eax"] = f"ADR({name(int(mm.group(1) or '0', 16))})"; continue
        if (mm := re.match(r"mov\s+%(al|ax|eax),(?:0x([0-9a-f]+))?\(%ebx\)", t)) and reg["ebx"]:
            out.append(f"    {name(int(mm.group(2) or '0', 16))} := {reg['eax']};"); continue
        if t in ("push   %edx", "push   %eax"):
            stack.append(reg[t[-3:]]); continue
        if t in ("pop    %edx", "pop    %eax"):
            reg[t[-3:]] = stack.pop() if stack else "?"; continue
        # --- сравнения и логика ---
        if re.match(r"cmp\s+%(edx|dl|dx),%(eax|al|ax)", t):
            last_cmp = (reg["eax"], reg["edx"]); continue
        if (mm := re.match(r"(set\w+)\s+%al", t)) and last_cmp:
            op, (x, y) = SETCC.get(mm.group(1), mm.group(1)), last_cmp
            reg["eax"] = x if (op == "<>" and y == "0") else \
                f"NOT {x}" if (op == "=" and y == "0") else f"({x} {op} {y})"
            continue
        if t == "and    %edx,%eax":
            reg["eax"] = f"({reg['edx']} AND {reg['eax']})"; continue
        if t == "or     %edx,%eax":
            reg["eax"] = f"({reg['edx']} OR {reg['eax']})"; continue
        if t == "xor    $0x1,%al":
            e = str(reg["eax"])
            reg["eax"] = e[4:] if e.startswith("NOT ") else f"NOT {e}"; continue
        if t == "test   %al,%al":
            continue
        # IF: компилятор инвертирует условие (xor $1) и прыгает, если оно ложно
        if (mm := re.match(r"jne\s+0x([0-9a-f]+)", t)):
            c = str(reg["eax"])
            c = c[4:] if c.startswith("NOT ") else f"NOT {c}"
            mn = re.fullmatch(r"NOT \((.*) <> (\w+)\)", c)
            if mn and "(" not in mn.group(1):
                c = f"({mn.group(1)} = {mn.group(2)})"
            out.append(f"IF {c} THEN   (иначе -> L{mm.group(1)})"); continue
        if (mm := re.match(r"jmp\s+0x([0-9a-f]+)", t)):
            out.append(f"    GOTO L{mm.group(1)}"); continue
        # --- вызов через ячейку; число аргументов — из следующей add $N,%esp ---
        if t.startswith("call   *%ebx") and reg["ebx"] and reg["ebx"][0] == "SLOT":
            fn = m.slot_name(reg["ebx"][1], 0)
            n = 0
            if i + 1 < len(ins) and (mn := re.match(r"add\s+\$0x([0-9a-f]+),%esp", ins[i + 1][1])):
                n = int(mn.group(1), 16) // 4
            args = stack[len(stack) - n:] if n else []
            del stack[len(stack) - n:]
            if fn == "CheckBounds" and len(args) == 3:
                reg["eax"] = args[-1]  # CheckBounds(индекс, мин, макс) возвращает индекс
                continue
            if fn == "CheckReadAccess":
                continue  # проверка указателя, на логику не влияет
            out.append(f"    CALL {fn}({', '.join(str(x) for x in args)})"); continue
        if t.startswith("pusha"):
            stack.append("|"); continue
        if t.startswith("popa"):
            while stack and stack.pop() != "|":
                pass
            continue
        if t.startswith(("add    $0x", "sub    $0x")) and "%esp" in t:
            continue
        # --- элемент массива: cwtl; shl $k; mov %eax,%edi; ... OFF(%ebx,%edi,1) ---
        if t.startswith("cwtl"):
            continue
        if (mm := re.match(r"shl\s+\$0x([0-9a-f]+),%eax", t)):
            reg["eax"] = ("IDX", reg["eax"], 1 << int(mm.group(1), 16)); continue
        if t == "mov    %eax,%edi":
            e = reg["eax"]
            reg["edi"] = e if isinstance(e, tuple) else ("IDX", e, 1); continue
        idx_load = re.match(r"(movzbl|movzwl|movsbl|movswl|mov|lea)\s+(?:0x([0-9a-f]+))?\(%ebx,%edi,1\),%eax", t)
        idx_store = re.match(r"mov\s+%(al|ax|eax),(?:0x([0-9a-f]+))?\(%ebx,%edi,1\)", t)
        if (idx_load or idx_store) and reg["ebx"] and reg["ebx"][0] == "SLOT" and isinstance(reg["edi"], tuple):
            _, ix, sc = reg["edi"]
            mm = idx_load or idx_store
            off = int(mm.group(2) or "0", 16)
            nm = m.slot_name(reg["ebx"][1], off + int(ix) * sc) if str(ix).isdigit() else \
                m.slot_name(reg["ebx"][1], off) + f"<[{ix}]>"
            if idx_store:
                out.append(f"    {nm} := {reg['eax']};")
            else:
                reg["eax"] = f"ADR({nm})" if mm.group(1) == "lea" else nm
            continue
        # --- арифметика ---
        if t in ("mul    %edx", "imul   %edx,%eax"):
            reg["eax"] = f"({reg['eax']} * {reg['edx']})"; continue
        if t == "add    %edx,%eax":
            reg["eax"] = f"({reg['eax']} + {reg['edx']})"; continue
        if t == "sub    %edx,%eax":
            reg["eax"] = f"({reg['eax']} - {reg['edx']})"; continue
        if t.startswith(NOISE):
            continue
        out.append(f"    ;; {a:x}: {t}")
    return out


if __name__ == "__main__":
    mod_path, out_path = sys.argv[1], Path(sys.argv[2])
    objdump = (sys.argv[3] if len(sys.argv) > 3 else None) or os.environ.get("BR_OBJDUMP") \
        or shutil.which("objdump")
    if not objdump:
        sys.exit("objdump не найден: укажите третьим аргументом или в BR_OBJDUMP")
    try:
        mod = Module(mod_path)
    except ValueError as e:
        sys.exit(str(e))  # модуль ФБ/библиотеки — другой формат, см. FORMAT.md
    asm, ins = disassemble(mod, objdump)
    out_path.with_suffix(".asm").write_text(asm, encoding="utf-8")
    lines = translate(mod, ins)
    out_path.write_text("\n".join(lines), encoding="utf-8")
    raw = sum(1 for x in lines if x.startswith("    ;;"))
    print(f"строк {len(lines)}, нераспознанных команд {raw}, ячеек {len(mod.slots)}, структур {len(mod.structs)}")
