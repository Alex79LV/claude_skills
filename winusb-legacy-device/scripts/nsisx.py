"""Грубый распаковщик установщиков NSIS: достаёт сжатые блоки (LZMA/deflate, solid и нет)
и сохраняет их как blob_NNN.bin, а PE-файлам даёт имя из VERSIONINFO (OriginalFilename).
Имён из скрипта NSIS не разбирает. Запуск: python nsisx.py <setup.exe> <папка вывода>."""
import lzma, os, re, struct, sys, zlib

exe, out = sys.argv[1], sys.argv[2]
b = open(exe, 'rb').read()
sig = b.find(b'\xef\xbe\xad\xdeNullsoftInst')
assert sig > 4, 'нет сигнатуры NSIS'
fh = sig - 4                                # firstheader: flags, siginfo, magic[12], hdr_len, arc_len
hdr_len, arc_len = struct.unpack_from('<II', b, fh + 20)
data = b[fh + 28: fh + arc_len]
os.makedirs(out, exist_ok=True)


def lzma_raw(buf):
    """Распаковать поток LZMA в формате NSIS: 5 байт свойств, без поля длины."""
    p = buf[0]; lc, lp, pb = p % 9, (p // 9) % 5, p // 45
    dic = struct.unpack_from('<I', buf, 1)[0]
    f = [{'id': lzma.FILTER_LZMA1, 'lc': lc, 'lp': lp, 'pb': pb, 'dict_size': dic}]
    d = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=f)
    return d.decompress(buf[5:])


def unpack(buf):
    if buf[:1] == b'\x5d':
        return lzma_raw(buf)
    return zlib.decompressobj(-15).decompress(buf)


blobs = []
first = struct.unpack_from('<I', data, 0)[0]
if first & 0x80000000 or first > len(data):  # не solid: каждый блок «u32 длина(бит31=сжат) + данные»
    q = 0
    while q + 4 <= len(data):
        n = struct.unpack_from('<I', data, q)[0]; q += 4
        comp, n = n & 0x80000000, n & 0x7fffffff
        if n == 0 or q + n > len(data):
            break
        chunk = data[q:q + n]; q += n
        blobs.append(unpack(chunk) if comp else chunk)
else:                                         # solid: один поток, внутри «u32 длина + данные»
    s = unpack(data)
    q = 0
    while q + 4 <= len(s):
        n = struct.unpack_from('<I', s, q)[0]; q += 4
        if q + n > len(s):
            break
        blobs.append(s[q:q + n]); q += n

for i, bl in enumerate(blobs):
    name = f'blob_{i:03}.bin'
    if bl[:2] == b'MZ':
        m = re.search('O\0r\0i\0g\0i\0n\0a\0l\0F\0i\0l\0e\0n\0a\0m\0e\0\0\0(?:\0\0)?((?:[^\0]\0)+)'.encode(), bl)
        if m:
            name = f'{i:03}_' + m.group(1).decode('utf-16-le').strip()
    open(os.path.join(out, name), 'wb').write(bl)
    print(f'{len(bl):9}  {name}')
