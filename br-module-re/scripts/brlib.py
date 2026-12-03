"""Разбор модуля задачи B&R Automation Runtime (.br, SG4 x86: AR010, APC/PPC) — общая библиотека.

Читает таблицы, которые компилятор кладёт в модуль: переменные, типы (структуры с членами)
и таблицу ячеек (какая переменная стоит за каждым указателем ESI+N в машинном коде).
Формат и как он найден — в FORMAT.md навыка. Только ЧИТАЕТ файл.

    m = Module(путь)            # ValueError, если это не модуль задачи (заголовок не 0x5c)
    m.slot_name(0xb4, 2)        # -> 'Abl_auto.Step.Text'
"""

ALPH = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_"


def name_at(b, pos, field):
    """Имя из поля длиной field байт по адресу pos.

    Упакованное: старший полубайт — длина n, далее n символов по 6 бит (алфавит ALPH).
    Длинное: bf 00 00 xx LL 00 OO OO — LL байт открытого текста по адресу pos + OOOO.
    Не читается — '?<hex>' (так выглядят служебные записи b0/b1/b2, это не ошибка).
    """
    raw = b[pos:pos + field]
    if raw[0] == 0xBF and raw[1] == 0:
        ln, off = raw[4], int.from_bytes(raw[6:8], "big")
        try:
            return b[pos + off:pos + off + ln].decode("ascii")
        except UnicodeDecodeError:
            return "?" + raw.hex()
    n, val, total = raw[0] >> 4, int.from_bytes(raw, "big"), field * 8
    out = []
    for i in range(n):
        shift = total - 4 - 6 * (i + 1)
        if shift < 0:
            return "?" + raw.hex()
        c = (val >> shift) & 0x3F
        out.append(ALPH[c] if c < 63 else "~")
    return "".join(out) if out else "?" + raw.hex()


class Module:
    """Таблицы одного модуля задачи. Поля: data, sec, code0/code1, vars, types, structs,
    member_type, slots. Размеры и коды — как в FORMAT.md."""

    def __init__(self, path):
        self.path = path
        b = self.data = open(path, "rb").read()
        first = int.from_bytes(b[0x20:0x24], "big")
        if first != 0x5C:
            # 0x78 — модуль функционального блока/библиотеки: другой формат таблиц (FORMAT.md)
            raise ValueError(f"{path}: заголовок 0x{first:x}, ожидался 0x5c (модуль задачи)")
        s = self.sec = [int.from_bytes(b[0x20 + 4 * i:0x24 + 4 * i], "big") for i in range(14)]
        self.code0, self.code1 = s[1], s[2]
        self._read_vars(s[4], s[5])
        self._read_types(s[6], s[7])
        self._read_slots(s[12], s[13])

    # --- переменные: записи по 12 байт; за производным типом — служебная запись b0/b1/b2 ---
    def _read_vars(self, a, z):
        b = self.data
        self.vars = []
        for pos in range(a, z - 11, 12):
            rec = b[pos:pos + 12]
            self.vars.append({"pos": pos, "name": name_at(b, pos, 8), "kind": rec[8:10].hex(),
                              "val": int.from_bytes(rec[10:12], "big"), "raw": rec,
                              "type_id": None, "size": None})
        for i, v in enumerate(self.vars[:-1]):
            nxt = self.vars[i + 1]["raw"]
            if nxt[0] in (0xB0, 0xB1, 0xB2):
                v["type_id"] = int.from_bytes(nxt[6:8], "big")
                v["size"] = int.from_bytes(nxt[8:12], "big")

    # --- типы: записи по 16 байт; заголовок структуры — смещение 0x8000, код = размер ---
    def _read_types(self, a, z):
        b = self.data
        self.types = []
        for pos in range(a, z - 15, 16):
            rec = b[pos:pos + 16]
            nm = name_at(b, pos, 10)
            if nm.startswith("?"):
                break  # дальше — пул длинных имён, не записи
            self.types.append({"name": nm, "code": int.from_bytes(rec[10:12], "big"),
                               "off": int.from_bytes(rec[12:14], "big"),
                               "size": int.from_bytes(rec[14:16], "big")})
        self.structs, cur = {}, None
        for i, t in enumerate(self.types):
            if t["off"] == 0x8000:
                cur = i
                self.structs[i] = {"name": t["name"], "size": t["code"], "members": []}
            elif cur is not None:
                self.structs[cur]["members"].append(t)
        # Тип члена-структуры в записи не хранится. Описания вложенных типов лежат перед
        # структурой в порядке членов, поэтому сопоставляем с конца: последний член —
        # ближайшее предыдущее описание его размера, следующий с конца — ближайшее перед ним.
        self.member_type = {}
        for hi, st in self.structs.items():
            bound = hi
            for m in reversed(st["members"]):
                if m["code"] >> 12 != 0xF:
                    continue
                cnt = max(m["code"] & 0xFF, 1)
                ti, guess = self._struct_by_size(m["size"] // cnt, bound)
                self.member_type[(hi, m["name"])] = (ti, guess)
                if ti is not None and not guess:
                    bound = ti

    def _struct_by_size(self, size, before):
        """Ближайшая предыдущая структура этого размера; иначе любая (догадка=True)."""
        best = None
        for i, s in self.structs.items():
            if s["size"] == size and i < before:
                best = i
        if best is not None:
            return best, False
        for i, s in self.structs.items():
            if s["size"] == size:
                return i, True
        return None, True

    # --- таблица ячеек: заголовок 0x28 байт, затем по 2 байта на ячейку (k-я запись = ESI+4k);
    #     байт 0x87 + имя + \0 (выравнивание до чётного) — ячейка внешней функции ---
    def _read_slots(self, a, z):
        b, pos = self.data, a + 0x28
        self.slots = []
        while pos < z - 1:
            if b[pos] == 0x87:
                e = b.index(b"\0", pos + 1)
                self.slots.append(("FN", b[pos + 1:e].decode("latin-1")))
                pos = e + 1 + ((e + 1) % 2)
                continue
            self.slots.append(("V", int.from_bytes(b[pos:pos + 2], "big")))
            pos += 2

    def member_path(self, ti, off, depth=0):
        """'.A.B[3]' — член структуры ti по смещению off; '?' после имени — тип взят догадкой."""
        if ti not in self.structs or depth > 8:
            return f"+0x{off:x}"
        for m in self.structs[ti]["members"]:
            base, cnt = m["code"] >> 12, max(m["code"] & 0xFF, 1)
            el = m["size"] // cnt or m["size"]
            if m["off"] <= off < m["off"] + m["size"]:
                rel = off - m["off"]
                idx, sub = rel // el if el else 0, rel % el if el else 0
                s = "." + m["name"] + (f"[{idx}]" if cnt > 1 else "")
                if base == 0xF:
                    nti, guess = self.member_type.get((ti, m["name"]), (None, True))
                    if nti is None:
                        return s + f"+0x{sub:x}"
                    return s + ("?" if guess else "") + self.member_path(nti, sub, depth + 1)
                return s + (f"+{sub}" if sub else "")
        return f"+0x{off:x}"

    def slot_name(self, slot_off, mem_off=0):
        """Имя для обращения N(%esi) -> ebx, затем mem_off(%ebx)."""
        k = slot_off // 4
        if k >= len(self.slots):
            return f"slot{slot_off:x}+{mem_off:x}"
        kind, v = self.slots[k]
        if kind == "FN":
            return v
        if v >= len(self.vars):
            return f"var#{v}+{mem_off:x}"
        var = self.vars[v]
        if var["type_id"] is not None and (var["type_id"] - 0x4000) in self.structs:
            return var["name"] + self.member_path(var["type_id"] - 0x4000, mem_off)
        return var["name"] + (f"+{mem_off}" if mem_off else "")
