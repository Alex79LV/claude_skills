"""Мини-распаковщик ARJ (методы 0–3) на Python. python unarj.py ARCHIVE.ARJ OUTDIR"""
import struct, sys, os, zlib, datetime
NC, NP, NT, CBIT, PBIT, TBIT = 510, 17, 19, 9, 5, 5
DICSIZ = 26624

class Bits:
    def __init__(s, d): s.d = d + b'\0' * 8; s.p = 0
    def peek(s, n):
        i = s.p >> 3
        v = int.from_bytes(s.d[i:i + 4], 'big')
        return (v >> (32 - n - (s.p & 7))) & ((1 << n) - 1)
    def get(s, n):
        if n == 0: return 0
        v = s.peek(n); s.p += n; return v

def table(lens):
    L = max(lens) if lens else 0
    if L == 0: return None, 0
    tab = [0] * (1 << L); code = 0
    for ln in range(1, L + 1):
        for sym, l in enumerate(lens):
            if l == ln:
                span = 1 << (L - ln)
                start = code << (L - ln)
                tab[start:start + span] = [sym] * span
                code += 1
        code <<= 1
    return tab, L

def dec(b, tab, L, lens, const):
    if const is not None: return const
    s = tab[b.peek(L)]; b.p += lens[s]; return s

def read_pt(b, nn, nbit, special):
    n = b.get(nbit)
    if n == 0:
        return [0] * nn, b.get(nbit)
    lens = [0] * nn; i = 0
    while i < n:
        c = b.peek(3)
        if c == 7:
            q = b.p + 3
            while True:
                bit = (b.d[q >> 3] >> (7 - (q & 7))) & 1
                if not bit: break
                c += 1; q += 1
            b.p += 3 + (c - 7) + 1
        else:
            b.p += 3
        lens[i] = c; i += 1
        if i == special:
            k = b.get(2)
            for _ in range(k): lens[i] = 0; i += 1
    return lens, None

def decompress(data, size):
    b = Bits(data); out = bytearray(); blk = 0
    while len(out) < size:
        if blk == 0:
            blk = b.get(16)
            ptl, ptc = read_pt(b, NT, TBIT, 3)
            pt_tab, pt_L = table(ptl) if ptc is None else (None, 0)
            n = b.get(CBIT)
            if n == 0:
                cc = b.get(CBIT); cl = [0] * NC; c_tab = None; c_L = 0
            else:
                cc = None; cl = [0] * NC; i = 0
                while i < n:
                    c = dec(b, pt_tab, pt_L, ptl, ptc)
                    if c <= 2:
                        k = 1 if c == 0 else (b.get(4) + 3 if c == 1 else b.get(CBIT) + 20)
                        for _ in range(k): cl[i] = 0; i += 1
                    else:
                        cl[i] = c - 2; i += 1
                c_tab, c_L = table(cl)
            pl, pc = read_pt(b, NP, PBIT, -1)
            p_tab, p_L = table(pl) if pc is None else (None, 0)
        blk -= 1
        c = dec(b, c_tab, c_L, cl, cc)
        if c < 256:
            out.append(c)
        else:
            ln = c - 253
            j = dec(b, p_tab, p_L, pl, pc)
            if j: j = (1 << (j - 1)) + b.get(j - 1)
            st = len(out) - j - 1
            for k in range(ln): out.append(out[st + k])
    return bytes(out[:size])

def extract(path, outdir):
    d = open(path, 'rb').read(); i = d.find(b'\x60\xea'); first = True; n_ok = n_bad = 0
    while i >= 0 and d[i:i + 2] == b'\x60\xea':
        bs = struct.unpack_from('<H', d, i + 2)[0]
        if bs == 0: break
        h = d[i + 4:i + 4 + bs]; fhs = h[0]; method = h[5]; ftype = h[6]
        t = struct.unpack_from('<I', h, 8)[0]; csz, osz, crc = struct.unpack_from('<III', h, 12)
        name = h[fhs:].split(b'\0')[0].decode('cp850').replace('\\', '/')
        j = i + 4 + bs + 4
        while True:
            e = struct.unpack_from('<H', d, j)[0]; j += 2
            if e == 0: break
            j += e + 4
        if first: first = False; i = j; continue
        raw = d[j:j + csz]; i = j + csz
        if ftype == 3: continue
        data = raw if method == 0 else decompress(raw, osz)
        ok = (zlib.crc32(data) & 0xffffffff) == crc
        n_ok += ok; n_bad += (not ok)
        fp = os.path.join(outdir, name); os.makedirs(os.path.dirname(fp), exist_ok=True)
        open(fp, 'wb').write(data)
        try:
            dt = datetime.datetime(1980 + (t >> 25), (t >> 21) & 15, (t >> 16) & 31, (t >> 11) & 31, (t >> 5) & 63, (t & 31) * 2)
            os.utime(fp, (dt.timestamp(), dt.timestamp()))
        except Exception: pass
        if not ok: print('CRC ERROR', name)
    print(path, 'ok', n_ok, 'bad', n_bad)

if __name__ == '__main__':
    extract(sys.argv[1], sys.argv[2])
