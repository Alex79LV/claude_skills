"""Распаковщик кабов InstallShield 5 (data1.hdr + data1.cab), по раскладке из проекта unshield.
Запуск: python is5x.py <путь к data1.hdr> <папка вывода>. Только читает исходные файлы."""
import os, struct, sys, zlib

hdr_path, out = sys.argv[1], sys.argv[2]
base = hdr_path[:-4]                      # 'data1' без расширения
hdr = open(hdr_path, 'rb').read()
cab = open(base + '.cab', 'rb').read()
u16 = lambda b, o: struct.unpack_from('<H', b, o)[0]
u32 = lambda b, o: struct.unpack_from('<I', b, o)[0]

cd = u32(hdr, 12)                         # смещение дескриптора каба
ft = cd + u32(hdr, cd + 0x0c)             # начало таблицы файлов
ndir = u32(hdr, cd + 0x1c)
nfile = u32(hdr, cd + 0x28)
cstr = lambda o: hdr[o:hdr.index(b'\0', o)].decode('cp1252')
dirs = [cstr(ft + u32(hdr, ft + 4 * i)) for i in range(ndir)]
for i in range(nfile):
    p = ft + u32(hdr, ft + 4 * (ndir + i))
    name_off, dir_i, flags = u32(hdr, p), u32(hdr, p + 4), u16(hdr, p + 8)
    exp, comp = u32(hdr, p + 10), u32(hdr, p + 14)
    data_off = u32(hdr, p + 18 + 0x14)
    name = cstr(ft + name_off)
    if flags & 8 or data_off == 0:        # 8 = файл отсутствует / недопустим
        continue
    raw = cab[data_off:data_off + comp]
    if flags & 4:                         # 4 = сжат: блоки «u16 длина + raw deflate»
        res, q = b'', 0
        while q < len(raw) and len(res) < exp:
            n = u16(raw, q); q += 2
            res += zlib.decompressobj(-15).decompress(raw[q:q + n]); q += n
    else:
        res = raw
    d = os.path.join(out, dirs[dir_i] if dir_i < ndir else '_')
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, name), 'wb').write(res)
    print(f'{len(res):9} {"OK " if len(res) == exp else "BAD"} {dirs[dir_i] if dir_i < ndir else "?"}\\{name}')
