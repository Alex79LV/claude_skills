# Packer for the PKWARE DCL "implode" format: the reverse of blast.py (CX-Programmer stores .cxp this way).
# Writes the simplest valid stream: every byte as an uncoded literal, then the end-of-stream code.
# The file is larger than an original .cxp (about 9/8 of the text size) but any DCL decompressor reads it.
# Usage: python -I dcl_pack.py <project text> <output.cxp>. The result is verified by decompressing it.
import os
import sys
# python -I does not put the script folder on sys.path, so add it explicitly to find blast.py next to us
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from blast import LENLEN, build, blast


class BitWriter:
    """Writes bits starting from the least significant bit of each byte (DCL bit order)."""
    def __init__(self):
        self.out, self.buf, self.cnt = bytearray(), 0, 0

    def bits(self, val, n):
        self.buf |= val << self.cnt
        self.cnt += n
        while self.cnt >= 8:
            self.out.append(self.buf & 0xFF)
            self.buf >>= 8
            self.cnt -= 8

    def flush(self):
        if self.cnt:
            self.out.append(self.buf & 0xFF)
            self.buf, self.cnt = 0, 0
        return bytes(self.out)


def canonical_codes(rep):
    """Canonical Huffman codes {symbol: (code, length)}, built the same way decode() in blast.py reads them."""
    count, symbol = build(rep)
    codes, code, index = {}, 0, 0
    for length in range(1, 14):
        for k in range(count[length]):
            codes[symbol[index + k]] = (code + k, length)
        index += count[length]
        code = (code + count[length]) << 1
    return codes


def put_code(bw, code, length):
    """Writes a code MSB first and inverted, as decode() reads it (bit = 1 - stored bit)."""
    for i in range(length - 1, -1, -1):
        bw.bits(((code >> i) & 1) ^ 1, 1)


def pack(data, dictbits=6):
    bw = BitWriter()
    bw.bits(0, 8)            # literals are not Huffman-coded
    bw.bits(dictbits, 8)     # dictionary size as in the original file (6 = 4K)
    for b in data:
        bw.bits(0, 1)        # 0 = literal
        bw.bits(b, 8)
    # End of stream: a pair with length 519 = length symbol 15 (base 264) + 8 extra bits of 255
    bw.bits(1, 1)
    code, length = canonical_codes(LENLEN)[15]
    put_code(bw, code, length)
    bw.bits(255, 8)
    return bw.flush()


if __name__ == '__main__':
    src = open(sys.argv[1], 'rb').read()
    packed = pack(src)
    if blast(packed) != src:            # check: decompressed data must match byte for byte
        raise SystemExit('ERROR: decompression check failed, file not written')
    open(sys.argv[2], 'wb').write(packed)
    print(len(src), '->', len(packed), 'bytes, decompression check: OK')
