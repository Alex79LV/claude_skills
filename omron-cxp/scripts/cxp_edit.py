# Library for editing decompressed CX-Programmer project text (.cxp after blast.py).
# Import it from a per-project patch script:
#   sys.path.insert(0, r'<skill>/scripts'); from cxp_edit import Cxp
#   p = Cxp.load('orig.bin'); ...edits...; p.save('new.bin')   then dcl_pack.py new.bin out.cxp
# Text is cp1251 with mixed line endings: structure lines end with CRLF, mnemonic lines inside
# SL blocks end with LF only. Every edit checks the original first and raises SystemExit on mismatch,
# so a patch never silently applies to a different program version.
import re

RUNG_RE = re.compile(r'      R\[(\d+)\]:=\r\n      BEGIN\r\n.*?\r\n      END;\r\n', re.S)
SL_RE = re.compile(r'SL:=\r\n\$\?St\$Bk\?_#\[(\d+)\]\r\n(.*?)\n\$\?St\$Bk\?_#\[\1\]', re.S)


class Cxp:
    def __init__(self, text):
        self.t = text
        # Block delimiters $?St$Bk?_#[N] must stay unique: new ids continue after the highest one
        self.next_id = max(int(x) for x in re.findall(r'\$\?St\$Bk\?_#\[(\d+)\]', text)) + 1

    @classmethod
    def load(cls, path):
        return cls(open(path, 'rb').read().decode('cp1251'))

    def save(self, path, ascii_only=False):
        """Writes cp1251 text. ascii_only=True refuses to write if any non-ASCII character is left."""
        if ascii_only:
            bad = [i for i, ch in enumerate(self.t) if ord(ch) > 127]
            if bad:
                raise SystemExit(f'ERROR: non-ASCII characters left at positions {bad[:10]}')
        open(path, 'wb').write(self.t.encode('cp1251'))

    def _new_id(self):
        self.next_id += 1
        return self.next_id - 1

    # ---------- rungs ----------
    def rungs(self, section):
        """Returns (start, end, rungs) of a section's rung list: from 'RC:=' to the end of the last rung."""
        i = self.t.index(f'SecName:="{section}";')
        rc = self.t.index('RC:=', i)
        pos = self.t.index('\r\n', rc) + 2
        out = []
        while True:
            m = RUNG_RE.match(self.t, pos)
            if not m:
                break
            out.append(m.group(0))
            pos = m.end()
        return rc, pos, out

    @staticmethod
    def sl_of(rung):
        """Mnemonic lines of a rung joined by LF, or '' for an empty rung."""
        m = SL_RE.search(rung)
        return m.group(2) if m else ''

    @staticmethod
    def core(rung):
        """Mnemonic lines without the "'  R0" comment-marker line, as a list."""
        return [l for l in Cxp.sl_of(rung).split('\n') if l and not l.startswith("'")]

    def make_rung(self, lines, comment=''):
        """Text of a new rung. Rungs with a comment start with the line "'  R0" (as CX-Programmer writes)."""
        body = ("'  R0\n" if comment else '') + '\n'.join(lines)
        n = self._new_id()
        return ('      R[0]:=\r\n      BEGIN\r\n'
                f'       Com:="{comment}";\r\n       Flags:="1,0";\r\n       FBversion:="";\r\n'
                f'       SL:=\r\n$?St$Bk?_#[{n}]\r\n{body}\n$?St$Bk?_#[{n}]\r\n'
                '       AtchCmts:=\r\n       BEGIN\r\n        CC:=0;\r\n       END;\r\n      END;\r\n')

    @staticmethod
    def replace_sl(rung, expected, new_lines):
        """New mnemonics for an existing rung after checking the old ones equal expected (list of lines)."""
        old = Cxp.sl_of(rung)
        if Cxp.core(rung) != expected:
            raise SystemExit(f'ERROR: rung does not match the expected one:\n{old}')
        head = [l for l in old.split('\n') if l.startswith("'")]
        return rung.replace(old, '\n'.join(head + new_lines), 1)

    def write_rungs(self, section, rungs):
        """Writes a section's rung list back: renumbers R[i] and updates RC."""
        rc, end, _ = self.rungs(section)
        out = [re.sub(r'^      R\[\d+\]', f'      R[{i}]', r, count=1) for i, r in enumerate(rungs)]
        self.t = self.t[:rc] + f'RC:={len(out)};\r\n' + ''.join(out) + self.t[end:]

    @staticmethod
    def find(rungs, expected):
        """Index of the only rung whose mnemonics equal expected; SystemExit if none or several."""
        hits = [i for i, r in enumerate(rungs) if Cxp.core(r) == expected]
        if len(hits) != 1:
            raise SystemExit(f'ERROR: expected one rung {expected}, found {len(hits)}')
        return hits[0]

    # ---------- symbols ----------
    def add_symbols(self, lines):
        """Adds global symbols, each 'NAME,ADDRESS,TYPE,,Comment;'. Refuses names or addresses already used.
        New lines go before END_LIST without re-sorting: some symbols have multi-line comments
        ($?St$Bk?... blocks) that line sorting would break; CX-Programmer sorts the table itself."""
        gl = self.t.index(' GlobalVariables:=')
        start = self.t.index('BEGIN_LIST_$#[', gl)
        end = self.t.index('END_LIST_$#[', start)
        block = self.t[start:end]
        for s in lines:
            name, addr = s.split(',')[:2]
            for key in (name, addr):
                if re.search(rf'[\n,]{re.escape(key)},', block):
                    raise SystemExit(f'ERROR: {key} is already in the symbol table')
        ins = self.t.rindex('\r\n', start, end) + 2
        self.t = self.t[:ins] + ''.join('   ' + s + '\r\n' for s in lines) + self.t[ins:]
        vc = self.t.index('VariableCount:=', gl)
        cnt = int(re.match(r'VariableCount:=(\d+);', self.t[vc:]).group(1))
        self.t = self.t[:vc] + f'VariableCount:={cnt + len(lines)};' + self.t[self.t.index(';', vc) + 1:]

    # ---------- plain text ----------
    def replace_once(self, old, new):
        """Replaces exactly one occurrence; SystemExit if missing or not unique."""
        n = self.t.count(old)
        if n != 1:
            raise SystemExit(f'ERROR: expected exactly one {old!r}, found {n}')
        self.t = self.t.replace(old, new)
