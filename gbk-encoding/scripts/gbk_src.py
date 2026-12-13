"""Исходники на C в кодировке GBK (китайские прошивки Keil C51/STC/WCH, IAR, старые примеры):
определить кодировку, перевести в UTF-8 без изменения байтов, которые получит компилятор, и проверить это.

Зачем: комментарии в UTF-8 читаются везде (и по-русски можно дописывать), но байты СТРОКОВЫХ
ЛИТЕРАЛОВ с иероглифами компилятор кладёт в прошивку как есть. Прошивка ищет иероглифы в таблице
шрифта по кодам GBK, поэтому «中文» в UTF-8 даст другие байты — надпись пропадёт или станет мусором.
Здесь не-ASCII символы внутри литералов заменяются на \\x-байты GBK, комментарии переводятся в UTF-8.

Команды (запуск: python -I -X utf8 gbk_src.py КОМАНДА ...):
  scan ПУТЬ...                 кодировка каждого .c/.h/.cpp/.a51/.asm/.inc/.txt (ascii, utf-8, utf-8-bom, gb18030,
                               ?) и число литералов с не-ASCII. Папки обходятся рекурсивно. Ничего не пишет.
  convert ФАЙЛ... [--backup]  GBK -> UTF-8 (без BOM, концы строк как были). --backup: рядом копия ФАЙЛ.gbk.
                               Файлы, уже в ascii/utf-8, пропускаются. Пишет файлы.
  check ОРИГИНАЛ НОВЫЙ        сравнить байты всех строковых/символьных литералов (с учётом escape-последовательностей
                               и склейки соседних строк): одинаковы — код 0, иначе список отличий и код 1.

Подвох \\x: в C \\x забирает ВСЕ следующие шестнадцатеричные цифры: "\\xE7A" — это один байт 0xE7A (ошибка),
а не 0xE7 и 'A'. Поэтому после \\x-байтов перед цифрой 0-9/a-f/A-F строка разрывается: "\\xB5\\xE7" "A".
В символьном литерале ('中') разрыв невозможен — такие места выводятся предупреждением.
Ассемблер (.a51/.asm/.inc) переводится целиком, литералы с не-ASCII вне комментария `;` — предупреждение.
"""
import os
import re
import shutil
import sys

C_EXT = {'.c', '.h', '.cpp', '.hpp', '.cc'}
ASM_EXT = {'.a51', '.asm', '.inc', '.s'}
TXT_EXT = {'.txt', '.md', '.ini', '.cfg'}
ALL_EXT = C_EXT | ASM_EXT | TXT_EXT
HEX = set('0123456789abcdefABCDEF')


def detect(raw):
    """Определить кодировку байтов файла. Возвращает имя: ascii | utf-8-bom | utf-8 | gb18030 | ?"""
    if raw.startswith(b'\xef\xbb\xbf'):
        return 'utf-8-bom'
    if raw.isascii():
        return 'ascii'
    try:
        raw.decode('utf-8')
        return 'utf-8'
    except UnicodeDecodeError:
        pass
    try:
        raw.decode('gb18030')     # надмножество GB2312 и GBK
        return 'gb18030'
    except UnicodeDecodeError:
        return '?'


def lex_c(text):
    """Разбить текст C на куски (вид, текст): code | comment | string | char.
    Учитывает // и /* */, экранирование \\ в литералах, продолжение строки. Препроцессор — как code."""
    out, i, n = [], 0, len(text)
    start = 0
    while i < n:
        c = text[i]
        two = text[i:i + 2]
        if two == '//' or two == '/*':
            if start < i:
                out.append(('code', text[start:i]))
            end = text.find('\n', i) if two == '//' else text.find('*/', i + 2)
            end = n if end < 0 else (end if two == '//' else end + 2)
            out.append(('comment', text[i:end]))
            i = start = end
        elif c == '"' or c == "'":
            if start < i:
                out.append(('code', text[start:i]))
            j = i + 1
            while j < n and text[j] != c and text[j] != '\n':
                j += 2 if text[j] == '\\' else 1
            j = min(j + 1, n)
            out.append(('string' if c == '"' else 'char', text[i:j]))
            i = start = j
        else:
            i += 1
    if start < n:
        out.append(('code', text[start:]))
    return out


def escape_literal(lit, kind, warn):
    """Заменить не-ASCII символы литерала на \\x-байты GBK. lit — литерал с кавычками.
    Возвращает новый литерал; при невозможном разрыве (символьный литерал) — пишет в warn."""
    q = lit[0]
    body = lit[1:-1] if len(lit) > 1 and lit[-1] == q else lit[1:]
    res, after_x = [], False
    for ch in body:
        if ord(ch) < 128:
            if after_x and ch in HEX:
                if kind == 'string':
                    res.append('" "')       # разрыв строки: соседние литералы склеит компилятор
                else:
                    warn.append(f'символьный литерал {lit!r}: шестнадцатеричная цифра сразу после \\x')
            res.append(ch)
            after_x = False
        else:
            res.append(''.join(f'\\x{b:02X}' for b in ch.encode('gb18030')))
            after_x = True
    if kind == 'char' and any(ord(c) >= 128 for c in body):
        warn.append(f'символьный литерал с не-ASCII {lit!r} — проверьте вручную')
    return q + ''.join(res) + q


def literal_bytes(lit, enc):
    """Байты, которые компилятор положит в память для литерала lit (с кавычками), если файл в кодировке enc.
    Разбирает \\n \\t \\\\ \\" \\' \\0..\\777 \\xHH..; неизвестные \\c — как c."""
    body = lit[1:-1] if len(lit) > 1 and lit[-1] == lit[0] else lit[1:]
    out, i = bytearray(), 0
    simple = {'n': 10, 't': 9, 'r': 13, 'a': 7, 'b': 8, 'f': 12, 'v': 11, '\\': 92, '"': 34, "'": 39, '?': 63}
    while i < len(body):
        ch = body[i]
        if ch != '\\':
            out += ch.encode(enc)
            i += 1
            continue
        i += 1
        if i >= len(body):
            break
        e = body[i]
        if e == 'x':
            m = re.match(r'[0-9a-fA-F]+', body[i + 1:])
            val = int(m.group(0), 16) if m else 0
            out.append(val & 0xFF)
            if val > 0xFF:
                out += b'<OVERFLOW>'     # \x с лишними цифрами — ошибка, пусть check её покажет
            i += 1 + (len(m.group(0)) if m else 0)
        elif e in '01234567':
            m = re.match(r'[0-7]{1,3}', body[i:])
            out.append(int(m.group(0), 8) & 0xFF)
            i += len(m.group(0))
        else:
            out += bytes([simple[e]]) if e in simple else e.encode(enc)
            i += 1
    return bytes(out)


def literals(text, enc):
    """Список байтов всех литералов файла; соседние строки (через пробелы) склеиваются как в компиляторе."""
    res, pending = [], None
    for kind, piece in lex_c(text):
        if kind == 'string':
            b = literal_bytes(piece, enc)
            pending = b if pending is None else pending + b
            continue
        if kind == 'code' and piece.strip() == '' and pending is not None:
            continue                      # пробелы между соседними строками — склейка продолжается
        if pending is not None:
            res.append(('string', pending))
            pending = None
        if kind == 'char':
            res.append(('char', literal_bytes(piece, enc)))
    if pending is not None:
        res.append(('string', pending))
    return res


def convert_text(text, ext, warn):
    """Текст файла (уже декодирован из GBK) -> текст для записи в UTF-8."""
    if ext in C_EXT:
        parts = []
        for kind, piece in lex_c(text):
            if kind in ('string', 'char') and any(ord(c) >= 128 for c in piece):
                parts.append(escape_literal(piece, kind, warn))
            else:
                parts.append(piece)
        return ''.join(parts)
    if ext in ASM_EXT:
        # Keil A51 пропускает исходник через препроцессор C: кроме `;` бывают /* */ и //.
        # Комментарии C заменяем пробелами (переводы строк оставляем, чтобы номера строк совпали).
        stripped = ''.join(re.sub(r'[^\n]', ' ', p) if k == 'comment' else p for k, p in lex_c(text))
        for no, line in enumerate(stripped.split('\n'), 1):
            code = line.split(';', 1)[0]
            if any(ord(c) >= 128 for c in code):
                warn.append(f'строка {no}: не-ASCII вне комментария ассемблера — проверьте вручную')
    return text


def walk(paths):
    """Все файлы с известными расширениями по списку путей (папки — рекурсивно)."""
    for p in paths:
        if os.path.isdir(p):
            for r, _, fs in os.walk(p):
                for f in sorted(fs):
                    if os.path.splitext(f)[1].lower() in ALL_EXT:
                        yield os.path.join(r, f)
        else:
            yield p


def cmd_scan(paths):
    """Печать: кодировка, число литералов с не-ASCII, путь. Ничего не пишет."""
    for p in walk(paths):
        raw = open(p, 'rb').read()
        enc = detect(raw)
        n_lit = ''
        if enc in ('gb18030', 'utf-8', 'utf-8-bom') and os.path.splitext(p)[1].lower() in C_EXT:
            text = raw.decode('utf-8-sig' if enc.startswith('utf') else enc)
            n = sum(1 for k, s in lex_c(text) if k in ('string', 'char') and any(ord(c) >= 128 for c in s))
            n_lit = f'литералов с не-ASCII: {n}' if n else ''
        print(f'{enc:10} {n_lit:24} {p}')


def cmd_convert(paths, backup):
    """Перевод GBK -> UTF-8 на месте. Возвращает код выхода (1, если были предупреждения)."""
    rc = 0
    for p in walk(paths):
        raw = open(p, 'rb').read()
        enc = detect(raw)
        if enc != 'gb18030':
            print(f'пропуск ({enc}): {p}')
            continue
        # newline='' при чтении/записи: концы строк (CRLF у Keil) сохраняются как были
        text = raw.decode('gb18030')
        warn = []
        new = convert_text(text, os.path.splitext(p)[1].lower(), warn)
        if backup:
            shutil.copy2(p, p + '.gbk')
        with open(p, 'w', encoding='utf-8', newline='') as f:
            f.write(new)
        print(f'GBK -> UTF-8: {p}')
        for w in warn:
            print(f'  ВНИМАНИЕ: {w}')
            rc = 1
    return rc


def cmd_check(orig, new):
    """Сравнить байты литералов оригинала (в его кодировке) и нового файла. Код 0 — совпали."""
    ro, rn = open(orig, 'rb').read(), open(new, 'rb').read()
    eo, en = detect(ro), detect(rn)
    py = lambda e: 'utf-8-sig' if e.startswith('utf') else ('ascii' if e == 'ascii' else e)
    lo = literals(ro.decode(py(eo)), 'gb18030')       # в оригинале символы кодирует компилятор «как есть» (GBK)
    ln = literals(rn.decode(py(en)), 'utf-8')         # в новом не-ASCII в литералах быть не должно
    bad = [(i, a, b) for i, (a, b) in enumerate(zip(lo, ln)) if a != b]
    if len(lo) != len(ln):
        print(f'Разное число литералов: {len(lo)} и {len(ln)}')
    for i, a, b in bad[:20]:
        print(f'литерал {i}: {a[1]!r} != {b[1]!r}')
    ok = not bad and len(lo) == len(ln)
    print(f'{"OK" if ok else "РАЗЛИЧИЯ"}: литералов {len(lo)}, кодировки {eo} -> {en}')
    return 0 if ok else 1


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    cmd, rest = sys.argv[1], sys.argv[2:]
    if cmd == 'scan':
        cmd_scan(rest)
    elif cmd == 'convert':
        sys.exit(cmd_convert([a for a in rest if a != '--backup'], '--backup' in rest))
    elif cmd == 'check' and len(rest) == 2:
        sys.exit(cmd_check(*rest))
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
