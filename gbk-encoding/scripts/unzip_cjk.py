"""Распаковка zip-архива с китайскими (и любыми не-ASCII) именами файлов без «кракозябр».

Зачем: старые архивы китайских вендоров (WCH, STC, WeAct и т. п.) пишут имена без флага
UTF-8 (бит 11 в заголовке). zipfile тогда читает их как cp437, и выходит «µ▒çτ╝û».
На деле байты имени бывают в GBK, а бывают в UTF-8 — оба варианта встречаются даже в одном архиве.

Как выбирается имя (для записи без флага UTF-8):
  байты имени (обратно из cp437) -> сначала строгий UTF-8 -> иначе GB18030 (надмножество GBK/GB2312)
  -> иначе остаётся как прочитал zipfile.

Использование:
  python -I -X utf8 unzip_cjk.py АРХИВ.zip ПАПКА_НАЗНАЧЕНИЯ [--list]
    --list  только показать, какие имена получатся, ничего не писать.

Безопасность: папка назначения не должна существовать (ничего не перезаписываем);
путь, выходящий за неё (../, абсолютный), — останов с ошибкой.
Вывод: строки «кодировка  имя», в конце число файлов и список одинаковых по MD5 файлов
(в таких архивах бывает один и тот же PDF дважды — с именем в GBK и в UTF-8).
Код выхода: 0 — успех, 1 — ошибка (папка есть, подозрительный путь).
"""
import hashlib
import os
import sys
import zipfile


def decode_name(info):
    """Вернуть (имя, кодировка) для записи архива. Ничего не пишет."""
    if info.flag_bits & 0x800:          # флаг UTF-8 стоит — zipfile уже прочитал верно
        return info.filename, 'utf-8(флаг)'
    try:
        raw = info.filename.encode('cp437')
    except UnicodeEncodeError:          # zipfile уже подставил другую кодировку
        return info.filename, 'как есть'
    if raw.isascii():
        return info.filename, 'ascii'
    # Строгий UTF-8 первым: у китайского текста в GBK почти не бывает валидных UTF-8 цепочек,
    # а вот UTF-8 при чтении как GBK часто «декодируется» без ошибки в мусор (姹囩紪…).
    for enc in ('utf-8', 'gb18030'):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            pass
    return info.filename, 'cp437?'


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    list_only = '--list' in sys.argv
    if len(args) != 2:
        sys.exit(__doc__)
    src, dst = args
    root = os.path.abspath(dst)
    if not list_only and os.path.exists(root):
        print(f'Папка уже есть, не трогаю: {root}', file=sys.stderr)
        sys.exit(1)

    hashes = {}                          # md5 -> [имена] для поиска дублей
    written = {}                         # итоговое имя -> md5, для совпавших после перекодировки имён
    n_files = 0
    with zipfile.ZipFile(src) as z:
        for info in z.infolist():
            name, enc = decode_name(info)
            target = os.path.abspath(os.path.join(root, name))
            if not target.startswith(root + os.sep):
                print(f'Подозрительный путь в архиве, останов: {name}', file=sys.stderr)
                sys.exit(1)
            print(f'{enc:12} {name}')
            if name.endswith('/'):
                if not list_only:
                    os.makedirs(target, exist_ok=True)
                continue
            data = z.read(info)
            md5 = hashlib.md5(data).hexdigest()
            hashes.setdefault(md5, []).append(name)
            n_files += 1
            # Совпадение имён после перекодировки (один файл лежал с именем в GBK и в UTF-8):
            # одинаковое содержимое — второй раз не пишем; разное — пишем рядом с суффиксом .2
            if name in written:
                if written[name] == md5:
                    print(f'{"":12} ^ то же имя и содержимое, что у файла выше — записан один раз')
                    continue
                name += '.2'
                target += '.2'
                print(f'{"":12} ^ имя занято другим файлом, записан как {name}')
            written[name] = md5
            if not list_only:
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with open(target, 'wb') as f:
                    f.write(data)

    print(f'Файлов: {n_files}' + (' (только список)' if list_only else ''))
    dups = [v for v in hashes.values() if len(v) > 1]
    for group in dups:
        print('Одинаковые по MD5: ' + ' | '.join(group))


if __name__ == '__main__':
    main()
