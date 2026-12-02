# Decompressor for the PKWARE DCL "implode" format (CX-Programmer stores .cxp projects this way).
# Port of the blast.c algorithm from zlib/contrib (Mark Adler).
# Usage: python -I blast.py <input> <output>. A malformed stream raises ValueError.
import sys

class Bits:
    """Reads stream bits starting from the least significant bit of each byte (DCL bit order)."""
    def __init__(self, data):
        self.d, self.pos, self.buf, self.cnt = data, 0, 0, 0
    def bits(self, need):
        val = self.buf
        while self.cnt < need:
            if self.pos >= len(self.d):
                raise ValueError('unexpected end of data')
            val |= self.d[self.pos] << self.cnt
            self.pos += 1
            self.cnt += 8
        self.buf = val >> need
        self.cnt -= need
        return val & ((1 << need) - 1)

def build(rep):
    """Builds a canonical Huffman code from the compact length table (byte = (repeat-1)<<4 | length)."""
    lengths = []
    for b in rep:
        lengths += [b & 15] * ((b >> 4) + 1)
    count = [0] * 14
    for l in lengths:
        count[l] += 1
    offs = [0] * 14
    for l in range(1, 13):
        offs[l + 1] = offs[l] + count[l]
    symbol = [0] * len(lengths)
    for s, l in enumerate(lengths):
        if l:
            symbol[offs[l]] = s
            offs[l] += 1
    return count, symbol

def decode(br, h):
    """Decodes one symbol. DCL stores codes inverted, so each bit is taken as 1 - bit."""
    count, symbol = h
    code = first = index = 0
    for l in range(1, 14):
        code |= br.bits(1) ^ 1
        c = count[l]
        if code < first + c:
            return symbol[index + (code - first)]
        index += c
        first = (first + c) << 1
        code <<= 1
    raise ValueError('invalid Huffman code')

LITLEN = bytes([11, 124, 8, 7, 28, 7, 188, 13, 76, 4, 10, 8, 12, 10, 12, 10, 8, 23, 8, 9, 7, 6, 7, 8, 7, 6, 55, 8, 23, 24, 12, 11, 7, 9, 11, 12, 6, 7, 22, 5, 7, 24, 6, 11, 9, 6, 7, 22, 7, 11, 38, 7, 9, 8, 25, 11, 8, 11, 9, 12, 8, 12, 5, 38, 5, 38, 5, 11, 7, 5, 6, 21, 6, 10, 53, 8, 7, 24, 10, 27, 44, 253, 253, 253, 252, 252, 252, 13, 12, 45, 12, 45, 12, 61, 12, 45, 44, 173])
LENLEN = bytes([2, 35, 36, 53, 38, 23])
DISTLEN = bytes([2, 20, 53, 230, 247, 151, 248])
BASE = [3, 2, 4, 5, 6, 7, 8, 9, 10, 12, 16, 24, 40, 72, 136, 264]
EXTRA = [0, 0, 0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8]

def blast(data):
    br = Bits(data)
    lit = br.bits(8)          # 0 = uncoded literals, 1 = Huffman-coded literals
    dictbits = br.bits(8)     # 4..6 -> 1K/2K/4K dictionary
    if lit > 1 or not 4 <= dictbits <= 6:
        raise ValueError(f'invalid header: lit={lit} dict={dictbits}')
    hlit, hlen, hdist = build(LITLEN), build(LENLEN), build(DISTLEN)
    out = bytearray()
    while True:
        if br.bits(1):
            # (length, distance) pair: copy from already decompressed output
            sym = decode(br, hlen)
            length = BASE[sym] + br.bits(EXTRA[sym])
            if length == 519:  # end-of-stream code
                return bytes(out)
            sb = 2 if length == 2 else dictbits
            dist = (decode(br, hdist) << sb) + br.bits(sb) + 1
            if dist > len(out):
                raise ValueError('distance beyond output start')
            for _ in range(length):
                out.append(out[-dist])
        else:
            out.append(decode(br, hlit) if lit else br.bits(8))

if __name__ == '__main__':
    src = open(sys.argv[1], 'rb').read()
    res = blast(src)
    open(sys.argv[2], 'wb').write(res)
    print(len(src), '->', len(res), 'bytes')
