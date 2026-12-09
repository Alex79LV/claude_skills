#!/usr/bin/env python3
"""Stress test: compare a fast solution against a brute-force one on random inputs.

  stress.py --fast "CMD" --slow "CMD" --gen "CMD" [-n 500] [--seed 1] [--timeout 5]
            [--float-tol 1e-9] [--checker "CMD"] [--keep DIR]

Each CMD is any shell command (python3 sol.py, ./a.out, java Main ...).
  gen     : called as  GEN <seed>  -> prints one test input to stdout
  fast/slow: read the input on stdin, print the answer to stdout
  checker : optional, called as  CHECKER <input_file> <fast_output_file> ; exit 0 = accept
            (use it when several answers are valid; then --slow is optional)
Outputs are compared token by token; numbers within --float-tol are equal.
On the first mismatch, crash or timeout the input and both outputs are saved to --keep
(default ./stress_fail) and the exit code is 1. All passed -> exit 0.
"""
import argparse
import os
import shlex
import subprocess
import sys
import tempfile
import time


def run(cmd, inp=None, timeout=5.0, extra=()):
    args = cmd if isinstance(cmd, list) else shlex.split(cmd, posix=os.name != "nt")
    t = time.perf_counter()
    p = subprocess.run(list(args) + list(extra), input=inp, capture_output=True,
                       text=True, timeout=timeout)
    return p, time.perf_counter() - t


def same(a, b, tol):
    ta, tb = a.split(), b.split()
    if len(ta) != len(tb):
        return False
    for x, y in zip(ta, tb):
        if x == y:
            continue
        try:
            fx, fy = float(x), float(y)
        except ValueError:
            return False
        if abs(fx - fy) > tol * max(1.0, abs(fx), abs(fy)):
            return False
    return True


def save(keep, name, text):
    os.makedirs(keep, exist_ok=True)
    path = os.path.join(keep, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text or "")
    return path


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fast", required=True)
    ap.add_argument("--slow")
    ap.add_argument("--gen", required=True)
    ap.add_argument("--checker")
    ap.add_argument("-n", type=int, default=500)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--timeout", type=float, default=5.0)
    ap.add_argument("--float-tol", type=float, default=1e-9)
    ap.add_argument("--keep", default="stress_fail")
    a = ap.parse_args()
    if not a.slow and not a.checker:
        ap.error("give --slow or --checker")

    t_fast = t_slow = 0.0
    for i in range(a.n):
        seed = a.seed + i
        g, _ = run(a.gen, timeout=a.timeout, extra=[str(seed)])
        if g.returncode != 0:
            print(f"generator failed on seed {seed}:\n{g.stderr}")
            return 2
        inp = g.stdout
        try:
            f, tf = run(a.fast, inp, a.timeout)
        except subprocess.TimeoutExpired:
            print(f"FAIL seed={seed}: fast solution timed out (> {a.timeout}s)")
            print("input saved:", save(a.keep, "input.txt", inp))
            return 1
        t_fast += tf
        if f.returncode != 0:
            print(f"FAIL seed={seed}: fast solution crashed (code {f.returncode})\n{f.stderr[-2000:]}")
            print("input saved:", save(a.keep, "input.txt", inp))
            return 1
        ok, expected = True, None
        if a.slow:
            try:
                s, ts = run(a.slow, inp, a.timeout * 10)
            except subprocess.TimeoutExpired:
                print(f"seed={seed}: brute force timed out; make generator inputs smaller")
                return 2
            t_slow += ts
            if s.returncode != 0:
                print(f"seed={seed}: brute force crashed:\n{s.stderr[-2000:]}")
                return 2
            expected = s.stdout
            if not a.checker:
                ok = same(f.stdout, expected, a.float_tol)
        if a.checker:
            with tempfile.TemporaryDirectory() as d:
                fi, fo = os.path.join(d, "in.txt"), os.path.join(d, "out.txt")
                open(fi, "w", encoding="utf-8").write(inp)
                open(fo, "w", encoding="utf-8").write(f.stdout)
                c, _ = run(a.checker, timeout=a.timeout, extra=[fi, fo])
                ok = c.returncode == 0
        if not ok:
            print(f"FAIL seed={seed} (test {i + 1}/{a.n})")
            print("--- input ---\n" + inp[:1500])
            print("--- fast ---\n" + f.stdout[:1500])
            if expected is not None:
                print("--- expected (slow) ---\n" + expected[:1500])
            save(a.keep, "input.txt", inp)
            save(a.keep, "fast.txt", f.stdout)
            if expected is not None:
                save(a.keep, "expected.txt", expected)
            print(f"saved to {os.path.abspath(a.keep)}")
            return 1
    print(f"OK: {a.n} random tests passed (fast {t_fast:.2f}s total"
          + (f", slow {t_slow:.2f}s" if a.slow else "") + ")")
    return 0


if __name__ == "__main__":
    sys.exit(main())
