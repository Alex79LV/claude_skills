"""Выбор формата Q для величин и генерация таблицы синуса для fixed-point на МК.

Запуск:
    python qformat.py --word 16 temp:-40:150:0.01 gain:0:4:0.001
        Для каждой величины «имя:мин:макс:нужный_шаг» печатает формат Qm.n в слове 16 или 32 бита:
        сколько битов уходит на целую часть (со знаком, если мин < 0), сколько остаётся на дробную,
        шаг (LSB) и запас: помещается ли нужный шаг. Затем — для каждой пары формат произведения
        (дробные биты складываются, ширина удваивается) и сдвиг, чтобы вернуться к формату результата.
    python qformat.py --sin 256 sin_table.h
        Таблица четверти периода синуса: 256 + 1 значений Q15 (последнее — sin 90° = 32767),
        округление к ближайшему. Таблицу читает fx_sweep.c (демо sin_q15 с интерполяцией).

Ничего не читает с устройства; пишет только указанный файл таблицы.
"""
import math
import sys


def choose(name, lo, hi, step, word):
    """Формат для величины в диапазоне [lo, hi] с нужным шагом step: (m, n, signed, lsb, ok)."""
    signed = lo < 0
    big = max(abs(lo), abs(hi))
    m = max(0, math.ceil(math.log2(big + 1e-300)) if big >= 1 else 0)   # битов целой части
    # граница: hi = 2^m ровно не помещается (наибольшее значение 2^m - LSB) — берём ещё бит
    if big >= 2 ** m:
        m += 1
    n = word - m - (1 if signed else 0)
    lsb = 2.0 ** -n
    return {"name": name, "m": m, "n": n, "signed": signed, "lsb": lsb, "ok": n >= 0 and lsb <= step,
            "step": step, "lo": lo, "hi": hi}


def ranges(args, word):
    rows = []
    for a in args:
        name, lo, hi, step = a.split(":")
        rows.append(choose(name, float(lo), float(hi), float(step), word))
    print(f"{'name':10} {'range':>20} {'format':>10} {'LSB':>12} {'need':>10}  ok")
    for r in rows:
        fmt = f"{'Q' if r['signed'] else 'UQ'}{r['m']}.{r['n']}"
        print(f"{r['name']:10} {('[%g, %g]' % (r['lo'], r['hi'])):>20} {fmt:>10} {r['lsb']:12.3g} {r['step']:10.3g}  "
              f"{'yes' if r['ok'] else 'NO: wider word or scale the unit'}")
    print()
    for i, a in enumerate(rows):
        for b in rows[i:]:
            frac = a["n"] + b["n"]
            print(f"{a['name']} * {b['name']}: product {2 * word} bit, {frac} fraction bits; "
                  f">> {frac - a['n']} gives {a['name']}'s format, >> {frac - b['n']} gives {b['name']}'s")
    print()
    for r in rows:
        print(f"#define {r['name'].upper()}_FRAC {r['n']}   /* {'Q' if r['signed'] else 'UQ'}{r['m']}.{r['n']}, LSB {r['lsb']:.3g} */")


def sin_table(size, path):
    vals = [min(32767, int(math.floor(math.sin(math.pi / 2 * i / size) * 32768 + 0.5))) for i in range(size + 1)]
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("/* Четверть периода синуса, Q15, %d + 1 значений; создано qformat.py --sin %d. */\n" % (size, size))
        f.write("#define SIN_TABLE_BITS %d\n" % (size.bit_length() - 1))
        f.write("static const int16_t sin_table[%d] = {\n" % (size + 1))
        for i in range(0, size + 1, 8):
            f.write("    " + ", ".join("%6d" % v for v in vals[i:i + 8]) + ",\n")
        f.write("};\n")
    print(f"wrote {path}: {size + 1} values")


def main():
    argv = sys.argv[1:]
    if not argv:
        print(__doc__)
        return
    if argv[0] == "--sin":
        size = int(argv[1])
        assert size & (size - 1) == 0, "table size must be a power of two"
        sin_table(size, argv[2] if len(argv) > 2 else "sin_table.h")
        return
    word = 16
    if argv[0] == "--word":
        word = int(argv[1])
        argv = argv[2:]
    ranges(argv, word)


if __name__ == "__main__":
    main()
