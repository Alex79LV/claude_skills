"""Быстрые находки в 32-битной программе Delphi (PE x86) без Ghidra: имена обработчиков и строки у вызовов.

Режимы:
  names  ADDR...   для каждого адреса кода найти начало функции (пролог 55 8B EC) и имя published-метода
                   формы Delphi (Button1Click, bStopClick…), если функция — обработчик события.
                   Запись таблицы методов Delphi: word размер, dword адрес, shortstring имя; ищется
                   dword с адресом функции, за которым идёт короткая строка-идентификатор.
  calls  TARGET    найти все вызовы `call TARGET` и для каждого показать до --ctx предыдущих инструкций,
                   расшифровав строковые литералы Delphi по адресам из `mov reg,0x…`.
                   Литерал Delphi (AnsiString) лежит прямо после кода функции: dword счётчик ссылок = -1,
                   dword длина, затем текст и 0. Длина берётся из заголовка, поэтому управляющие байты
                   (0x03, 0x19…) тоже видны.
  import NAME      адрес переходника `jmp [IAT]` для импортированной функции NAME (Delphi вызывает импорт
                   через такой переходник) — его потом передают в режим calls.

Нужны: pefile (pip), objdump с поддержкой pei-i386 (MinGW/binutils) — для режимов calls и import.
Запуск:   python -I delphi_pe.py <exe> names 5cd3db 5da1f2
          python -I delphi_pe.py <exe> import TxCnc
          python -I delphi_pe.py <exe> calls 4f3ca4 [--ctx 10]
          python -I delphi_pe.py --selftest
Только ЧИТАЕТ exe (и запускает objdump на нём); ничего не пишет. Адреса — шестнадцатеричные VA без 0x.
Ограничения: обработчик без записи в таблице методов (вызывается напрямую) остаётся без имени; литерал,
собранный в программе по частям, в режиме calls не виден — смотрите код перед вызовом.
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys


def load(path):
    """Открыть PE; вернуть (pefile.PE, образ в памяти как bytes, базу образа). Ошибка pefile — наружу."""
    import pefile
    pe = pefile.PE(path)
    return pe, pe.get_memory_mapped_image(), pe.OPTIONAL_HEADER.ImageBase


def func_start(img: bytes, base: int, va: int, back: int = 0x4000) -> int | None:
    """Ближайший пролог `push ebp; mov ebp,esp` (55 8B EC) не дальше `back` байт назад от va.

    Delphi выравнивает функции, поэтому перед прологом стоит конец прошлой функции (ret C3/C2)
    или заполнитель (8B C0 = mov eax,eax; 90; 00; 40; 8D …). Без этой проверки находятся ложные
    прологи внутри кода."""
    off = va - base
    for o in range(off, max(off - back, 1), -1):
        if img[o:o + 3] == b'\x55\x8b\xec' and img[o - 1] in (0xC3, 0xC2, 0x90, 0xC0, 0x00, 0x40, 0x8D, 0x8B):
            return base + o
    return None


def method_name(img: bytes, start: int) -> str | None:
    """Имя published-метода по адресу функции: dword адреса + shortstring (длина 3…63, символы идентификатора)."""
    key = start.to_bytes(4, 'little')
    for m in re.finditer(re.escape(key), img):
        p = m.start()
        n = img[p + 4] if p + 4 < len(img) else 0
        name = img[p + 5:p + 5 + n]
        if 3 <= n < 64 and re.fullmatch(rb'[A-Za-z_][A-Za-z0-9_]*', name):
            return name.decode()
    return None


def delphi_literal(img: bytes, base: int, va: int) -> str | None:
    """Строковый литерал Delphi по адресу текста: перед ним -1 (счётчик ссылок) и длина. Иначе None.

    Непечатаемые байты выводятся как \\xNN, CR — как \\r."""
    off = va - base
    if off < 8 or off >= len(img):
        return None
    if img[off - 8:off - 4] != b'\xff\xff\xff\xff':
        return None
    n = int.from_bytes(img[off - 4:off], 'little')
    if not 0 < n < 4096 or img[off + n:off + n + 1] != b'\x00':
        return None
    out = []
    for c in img[off:off + n]:
        out.append('\\r' if c == 13 else chr(c) if 32 <= c < 127 else f'\\x{c:02x}')
    return ''.join(out)


def objdump_lines(path: str) -> list[str]:
    """Дизассемблер всего файла через objdump (синтаксис Intel). Нет objdump — SystemExit с подсказкой."""
    exe = shutil.which('objdump')
    if not exe:
        sys.exit('objdump не найден в PATH (нужен binutils/MinGW с поддержкой pei-i386)')
    r = subprocess.run([exe, '-d', '-M', 'intel', path], capture_output=True, text=True, errors='replace')
    return r.stdout.splitlines()


def cmd_import(path: str, name: str) -> None:
    """Печатает адрес IAT и адрес переходника `jmp DWORD PTR ds:IAT` для импорта name."""
    pe, img, base = load(path)
    iat = [i.address for e in getattr(pe, 'DIRECTORY_ENTRY_IMPORT', []) for i in e.imports
           if i.name and i.name.decode(errors='replace') == name]
    if not iat:
        sys.exit(f'импорт {name} не найден')
    for a in iat:
        pat = f'ds:{a:#x}'
        thunks = [ln.split(':')[0].strip() for ln in objdump_lines(path) if 'jmp' in ln and ln.rstrip().endswith(pat)]
        print(f'{name}: IAT {a:#x}, переходник(и): {", ".join(thunks) or "нет (вызов call [IAT] напрямую)"}')


def cmd_calls(path: str, target: str, ctx: int) -> None:
    """Для каждого `call target` печатает адрес, начало функции, имя метода и предыдущие mov/push с литералами."""
    pe, img, base = load(path)
    lines = objdump_lines(path)
    pat = re.compile(rf'\bcall\s+0x{target.lower().lstrip("0")}\b')
    for i, ln in enumerate(lines):
        if not pat.search(ln):
            continue
        at = int(ln.split(':')[0], 16)
        st = func_start(img, base, at)
        print(f'== {at:x}  функция {st and hex(st)}  {st and method_name(img, st) or ""}')
        for prev in lines[max(i - ctx, 0):i]:
            ins = prev.split('\t')[-1].strip()
            if not re.match(r'(mov|push|lea)\b', ins):
                continue
            lits = [delphi_literal(img, base, int(h, 16)) for h in re.findall(r'0x([0-9a-f]{5,8})\b', ins)]
            lits = [f'"{s}"' for s in lits if s is not None]
            print(f'     {ins}' + (f'   ; {" ".join(lits)}' if lits else ''))


def cmd_names(path: str, addrs: list[str]) -> None:
    """Для каждого адреса: начало функции и имя published-метода (или «—»)."""
    pe, img, base = load(path)
    for a in addrs:
        st = func_start(img, base, int(a, 16))
        print(f'{a}: функция {st and hex(st)}, метод {st and method_name(img, st) or "—"}')


def selftest() -> None:
    """Проверка разбора на синтетическом образе: литерал, пролог, запись таблицы методов."""
    base = 0x400000
    img = bytearray(0x200)
    img[0x40:0x43] = b'\x55\x8b\xec'; img[0x3F] = 0xC3                      # функция по 0x400040
    img[0x80:0x88] = b'\xff\xff\xff\xff\x03\x00\x00\x00'; img[0x88:0x8C] = b'M10\x00'
    img[0x90:0x98] = b'\xff\xff\xff\xff\x01\x00\x00\x00'; img[0x98:0x9A] = b'\x03\x00'
    img[0x100:0x104] = (base + 0x40).to_bytes(4, 'little'); img[0x104] = 10; img[0x105:0x10F] = b'bStopClick'
    img = bytes(img)
    assert func_start(img, base, base + 0x60) == base + 0x40
    assert delphi_literal(img, base, base + 0x88) == 'M10'
    assert delphi_literal(img, base, base + 0x98) == '\\x03'
    assert delphi_literal(img, base, base + 0x60) is None
    assert method_name(img, base + 0x40) == 'bStopClick'
    print('selftest OK')


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('exe', nargs='?')
    ap.add_argument('mode', nargs='?', choices=['names', 'calls', 'import'])
    ap.add_argument('args', nargs='*')
    ap.add_argument('--ctx', type=int, default=10, help='сколько инструкций перед call смотреть (calls)')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not (a.exe and a.mode and a.args):
        ap.error('нужны: exe, режим и аргументы')
    if a.mode == 'names':
        cmd_names(a.exe, a.args)
    elif a.mode == 'calls':
        cmd_calls(a.exe, a.args[0], a.ctx)
    else:
        cmd_import(a.exe, a.args[0])


if __name__ == '__main__':
    main()
