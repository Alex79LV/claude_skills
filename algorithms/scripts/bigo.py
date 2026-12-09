#!/usr/bin/env python3
"""Estimate time complexity empirically: run a program on growing inputs and fit models.

  bigo.py --cmd "CMD" --gen "GEN" [--sizes 1000,2000,4000,8000,16000] [--repeat 3] [--timeout 30]

GEN is called as  GEN <n> <seed>  and must print an input of size n.
CMD reads that input on stdin. Time = best of --repeat runs minus the start-up time measured at n=1,
so the smallest size should still take well over ~50 ms.
Prints a timing table, the log-log slope (≈ exponent k in n^k) and the best-fitting model
among 1, log n, n, n log n, n^2, n^2 log n, n^3, 2^n.
"""
import argparse
import math
import os
import shlex
import subprocess
import sys
import time

MODELS = {
    "O(1)": lambda n: 1.0,
    "O(log n)": lambda n: math.log2(n),
    "O(n)": lambda n: n,
    "O(n log n)": lambda n: n * math.log2(n),
    "O(n^2)": lambda n: n ** 2,
    "O(n^2 log n)": lambda n: n ** 2 * math.log2(n),
    "O(n^3)": lambda n: n ** 3,
    "O(2^n)": lambda n: 2.0 ** n if n <= 1000 else float("inf"),
}


def split(cmd):
    return shlex.split(cmd, posix=os.name != "nt")


def fit(ns, ts, f):
    """Least squares t ≈ c*f(n) + b in relative terms; return relative RMS error."""
    try:
        xs = [float(f(n)) for n in ns]
        return _fit(xs, ts)
    except (OverflowError, ZeroDivisionError, ValueError):
        return float("inf")


def _fit(xs, ts):
    k = len(xs)
    mx, mt = sum(xs) / k, sum(ts) / k
    sxx = sum((x - mx) ** 2 for x in xs)
    if math.isinf(sxx):
        return float("inf")
    if sxx == 0:
        c, b = 0.0, mt
    else:
        c = sum((x - mx) * (t - mt) for x, t in zip(xs, ts)) / sxx
        b = mt - c * mx
    if c < 0:
        return float("inf")
    err = [((c * x + b) - t) / t for x, t in zip(xs, ts)]
    return math.sqrt(sum(e * e for e in err) / k)


def measure(a, n):
    """Best-of-repeat wall time for input size n; None on failure/timeout."""
    g = subprocess.run(split(a.gen) + [str(n), "1"], capture_output=True, text=True)
    if g.returncode != 0:
        print("generator failed:", g.stderr)
        return None
    best = float("inf")
    for _ in range(a.repeat):
        t0 = time.perf_counter()
        try:
            p = subprocess.run(split(a.cmd), input=g.stdout, capture_output=True,
                               text=True, timeout=a.timeout)
        except subprocess.TimeoutExpired:
            print(f"{n:>12} {'timeout':>12}")
            return None
        dt = time.perf_counter() - t0
        if p.returncode != 0:
            print(f"program failed at n={n}:\n{p.stderr[-1500:]}")
            return None
        best = min(best, dt)
    return best


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cmd", required=True)
    ap.add_argument("--gen", required=True)
    ap.add_argument("--sizes", default="1000,2000,4000,8000,16000")
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--timeout", type=float, default=30)
    a = ap.parse_args()
    sizes = [int(s) for s in a.sizes.split(",")]
    ns, ts = [], []
    base = measure(a, 1)
    if base is None:
        return 2
    print(f"start-up time (n=1, subtracted): {base:.4f} s")
    print(f"{'n':>12} {'time, s':>12} {'ratio':>8}")
    prev = None
    for n in sizes:
        best = measure(a, n)
        if best is None:
            break
        best = max(best - base, 1e-6)
        ratio = f"{best / prev:.2f}" if prev else ""
        print(f"{n:>12} {best:>12.4f} {ratio:>8}")
        prev = best
        ns.append(n)
        ts.append(best)
    if len(ns) < 3:
        print("need at least 3 completed sizes to fit")
        return 3
    slope = ((math.log(ts[-1]) - math.log(ts[0])) / (math.log(ns[-1]) - math.log(ns[0])))
    print(f"\nlog-log slope: {slope:.2f}  (≈1 linear, ≈2 quadratic, ≈1.1 n log n)")
    scores = sorted((fit(ns, ts, f), name) for name, f in MODELS.items())
    print("best fits (relative RMS error):")
    for e, name in scores[:3]:
        print(f"  {name:<14} {e:.3f}")
    if min(ts) < 0.05:
        print("warning: some timings < 50 ms after subtracting start-up are noisy; use larger sizes")
    print("note: n vs n log n are hard to separate over small ranges; trust the code analysis first")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    sys.exit(main())
