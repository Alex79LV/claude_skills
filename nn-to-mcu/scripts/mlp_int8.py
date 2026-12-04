"""Полносвязная сеть (MLP с ReLU) → int8 для микроконтроллера: квантование, эталонный вывод на целых,
заголовок Си и тестовые векторы для сверки Python и Си до бита.

Схема чисел (как в TFLite Micro / CMSIS-NN, упрощённо, симметрично):
  * вход — uint8 0..255, настоящее значение = x_q · in_scale (in_scale задаёт пользователь: 1/255 для
    яркостей 0..255, 1/16 для load_digits 0..16);
  * веса слоя — int8 −127..127, один масштаб s_w на слой (симметрично, без нулевой точки);
  * сдвиг слоя — int32 в масштабе накопителя s_in · s_w;
  * накопитель — int32 (сумма произведений int8 × uint8 + сдвиг); проверяется, что он не переполняется
    на калибровочных данных, и печатается запас до 2^31;
  * скрытые слои: ReLU, затем пересчёт в uint8 0..255: q = (acc · MULT + 2^(SHIFT−1)) >> SHIFT,
    MULT/2^SHIFT ≈ s_in · s_w / s_out, s_out = max(активация на калибровке) / 255;
  * последний слой — логиты int32 без пересчёта; ответ — argmax (при равенстве — меньший номер).

Функции (их можно импортировать из своего скрипта):
  quantize(layers, X_calib, in_scale, percentile=100) — layers: [(W (in, out) float, b (out,) float), ...];
  int_forward(q, X_u8)                  — эталон на целых numpy int64: (логиты int, классы);
  float_forward(layers, X_real)         — дробная сеть для сравнения;
  write_header(q, path)                 — net.h: веса, сдвиги, MULT/SHIFT, таблица слоёв;
  write_vectors(q, X_u8, path)          — net_vectors.h: входы, ожидаемые логиты и классы для net_test.c.

Демонстрация целиком (обучение на load_digits, квантование, сравнение, Си):
  python mlp_int8.py --demo <папка>     — пишет net.h, net_vectors.h, копирует net_infer.c и net_test.c;
                                          если найден gcc, собирает и запускает тест.
Ошибки: AssertionError с текстом, если накопитель переполнится или множитель не помещается в int32.
"""
import math
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent


def requant(m_real):
    """Множитель с плавающей точкой (0, 1) → (MULT, SHIFT): MULT/2^SHIFT ≈ m_real, MULT в [2^30, 2^31)."""
    assert 0 < m_real < 1, f"requantization multiplier must be in (0, 1), got {m_real}"
    shift = 30 - math.floor(math.log2(m_real))      # m_real * 2^shift лежит в [2^30, 2^31)
    mult = round(m_real * 2 ** shift)
    if mult == 2 ** 31:                              # округление дотянуло до границы
        mult //= 2
        shift -= 1
    assert 2 ** 29 < mult < 2 ** 31 and 0 < shift < 63
    return mult, shift


def float_forward(layers, X_real):
    """Дробная сеть: ReLU на скрытых слоях, логиты последнего слоя."""
    h = X_real
    for k, (W, b) in enumerate(layers):
        h = h @ W + b
        if k < len(layers) - 1:
            h = np.maximum(h, 0)
    return h


def quantize(layers, X_calib, in_scale, percentile=100.0):
    """Квантует слои; X_calib — настоящие (дробные) входы для калибровки масштабов активаций.

    percentile — какая активация скрытого слоя становится 255: 100 — наибольшая; 99.9 — если редкие
    выбросы растягивают масштаб и съедают точность (значения выше — обрезаются до 255).

    Возвращает dict: {"in_scale", "layers": [{"W": int8 (out, in), "B": int32, "mult", "shift", "s_w",
    "s_in", "s_out"}...]} — веса хранятся построчно по нейронам (W[out][in]), как их читает Си.
    """
    q_layers = []
    s_in = in_scale
    h = X_calib
    for k, (W, b) in enumerate(layers):
        s_w = float(np.abs(W).max()) / 127
        W_q = np.clip(np.round(W / s_w), -127, 127).astype(np.int64)
        B_q = np.round(b / (s_in * s_w)).astype(np.int64)
        h = h @ W + b
        last = k == len(layers) - 1
        entry = {"W": W_q.T.copy(), "B": B_q, "s_w": s_w, "s_in": s_in}
        if not last:
            h = np.maximum(h, 0)
            s_out = float(np.percentile(h, percentile)) / 255   # калибровка: активация → 255
            entry["mult"], entry["shift"] = requant(s_in * s_w / s_out)
            entry["s_out"] = s_out
            s_in = s_out
        else:
            entry["mult"] = entry["shift"] = 0       # логиты не пересчитываются
        q_layers.append(entry)
    return {"in_scale": in_scale, "layers": q_layers}


def int_forward(q, X_u8, check_overflow=True):
    """Эталонный вывод только на целых (numpy int64): (логиты int64 (n, classes), классы (n,)).

    Повторяет net_infer.c операция в операцию: сумма произведений, + сдвиг, ReLU, пересчёт с
    округлением, обрезка 0..255. check_overflow — проверить, что накопитель помещается в int32.
    """
    a = X_u8.astype(np.int64)
    assert a.min() >= 0 and a.max() <= 255, "inputs must be uint8 0..255"
    for L in q["layers"]:
        acc = a @ L["W"].T + L["B"]
        if check_overflow:
            peak = int(np.abs(acc).max())
            assert peak < 2 ** 31, f"int32 accumulator overflow: {peak}"
        if L["shift"]:
            acc = np.maximum(acc, 0)
            a = np.clip((acc * L["mult"] + (1 << (L["shift"] - 1))) >> L["shift"], 0, 255)
        else:
            return acc, acc.argmax(axis=1)           # argmax берёт первый максимум, как цикл в Си
    raise AssertionError("no output layer")


def c_array(name, ctype, values, per_line=16):
    vals = [str(int(v)) for v in values]
    rows = [", ".join(vals[i:i + per_line]) for i in range(0, len(vals), per_line)]
    return f"static const {ctype} {name}[{len(vals)}] = {{\n    " + ",\n    ".join(rows) + "\n};"


def write_header(q, path):
    """net.h — константы сети для net_infer.c (компилятор кладёт их во флэш)."""
    L = q["layers"]
    parts = ["/* net.h: int8 MLP, generated by nn-to-mcu/scripts/mlp_int8.py. Do not edit by hand. */",
             "#ifndef NET_H", "#define NET_H", "#include <stdint.h>", "",
             "typedef struct {", "    int n_in, n_out;", "    const int8_t *w;      /* [n_out][n_in] */",
             "    const int32_t *b;", "    int32_t mult;          /* 0 for the output layer */",
             "    int shift;", "} net_layer;", ""]
    for k, layer in enumerate(L):
        parts.append(c_array(f"NET_W{k}", "int8_t", layer["W"].ravel()))
        parts.append(c_array(f"NET_B{k}", "int32_t", layer["B"]))
    n_max = max(max(l["W"].shape) for l in L)
    parts += ["", f"#define NET_LAYERS {len(L)}", f"#define NET_INPUTS {L[0]['W'].shape[1]}",
              f"#define NET_OUTPUTS {L[-1]['W'].shape[0]}", f"#define NET_MAX_WIDTH {n_max}",
              "static const net_layer NET[NET_LAYERS] = {"]
    for k, layer in enumerate(L):
        n_out, n_in = layer["W"].shape
        parts.append(f"    {{{n_in}, {n_out}, NET_W{k}, NET_B{k}, {layer['mult']}, {layer['shift']}}},")
    parts += ["};", "#endif", ""]
    Path(path).write_text("\n".join(parts), encoding="utf-8", newline="\n")


def write_vectors(q, X_u8, path):
    """net_vectors.h — входы и ожидаемые ответы эталона для net_test.c."""
    logits, classes = int_forward(q, X_u8)
    parts = ["/* net_vectors.h: test inputs and the expected integer outputs (Python reference). */",
             "#include <stdint.h>", f"#define NET_TESTS {len(X_u8)}",
             c_array("TEST_IN", "uint8_t", X_u8.astype(np.int64).ravel()),
             c_array("TEST_LOGITS", "int32_t", logits.ravel()),
             c_array("TEST_CLASS", "int32_t", classes), ""]
    Path(path).write_text("\n".join(parts), encoding="utf-8", newline="\n")


def budget(q):
    """Байты констант во флэш и буферов в ОЗУ (оценка для net_infer.c)."""
    flash = sum(l["W"].size + 4 * l["B"].size + 8 for l in q["layers"])
    width = max(max(l["W"].shape) for l in q["layers"])
    ram = 2 * width + 4 * q["layers"][-1]["W"].shape[0]
    return flash, ram


def demo(out_dir):
    """Полный путь на load_digits: обучение MLPClassifier → int8 → сравнение → Си (если есть gcc)."""
    from sklearn.datasets import load_digits
    from sklearn.model_selection import train_test_split
    from sklearn.neural_network import MLPClassifier

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    X, y = load_digits(return_X_y=True)                 # яркости 0..16 — уже целые
    X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.25, random_state=0, stratify=y)
    clf = MLPClassifier(hidden_layer_sizes=(32,), max_iter=2000, random_state=0).fit(X_tr / 16, y_tr)
    layers = list(zip(clf.coefs_, clf.intercepts_))
    q = quantize(layers, X_tr / 16, in_scale=1 / 16)
    f_pred = float_forward(layers, X_te / 16).argmax(axis=1)
    _, i_pred = int_forward(q, X_te.astype(np.int64))
    print(f"accuracy: float {(f_pred == y_te).mean():.3f}, int8 {(i_pred == y_te).mean():.3f}, "
          f"answers differ on {(f_pred != i_pred).sum()} of {len(y_te)}")
    flash, ram = budget(q)
    print(f"flash ~{flash} bytes, RAM ~{ram} bytes")
    write_header(q, out / "net.h")
    write_vectors(q, X_te.astype(np.int64), out / "net_vectors.h")
    for name in ("net_infer.c", "net_test.c"):
        shutil.copy(HERE / name, out / name)
    gcc = shutil.which("gcc")
    if not gcc:
        print("gcc not found: compile net_test.c net_infer.c yourself and run it")
        return
    exe = out / "net_test.exe"
    subprocess.run([gcc, "-std=c99", "-O2", "-Wall", "-Wextra", "-o", str(exe),
                    str(out / "net_test.c"), str(out / "net_infer.c")], check=True)
    r = subprocess.run([str(exe)], capture_output=True, text=True)
    print(r.stdout.strip())
    sys.exit(r.returncode)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--demo":
        demo(sys.argv[2])
    else:
        print(__doc__)
