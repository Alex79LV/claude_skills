---
name: algorithms
description: Designing, analysing and testing algorithms and data structures - choosing an approach for given constraints, complexity (Big-O, recurrences, amortised), proving correctness with invariants, stress-testing a fast solution against brute force, measuring complexity empirically, and embedded-friendly variants (fixed-point, no heap, ring buffers, CRC, integer sqrt, filters). Use for "какой алгоритм", "оптимизируй", "сложность алгоритма", "почему медленно", "найди баг в алгоритме", "структура данных для", "algorithm", "complexity", "Big-O", "stress test", "leetcode/olympiad problem".
---

# algorithms - design, analyse, test

## Workflow

1. **Pin the constraints first**: input size n (and other parameters), time limit, memory limit, value ranges (overflow!), online vs offline, worst case vs typical. On a microcontroller also: RAM/flash, heap allowed or not, FPU present or not, ISR time budget.
2. **Pick the target complexity** from the size table in `references/cheatsheet.md` (≈10^8 simple operations/s on a PC, ≈10^6-10^7/s on a Cortex-M at tens of MHz).
3. **Choose the technique** - match the problem against the pattern list in the cheatsheet (two pointers, prefix sums, binary search on answer, greedy + exchange argument, DP, graphs, union-find, segment/Fenwick tree, hashing, etc.).
4. **Argue correctness**: state a loop invariant or the DP recurrence with its base cases; for greedy, give the exchange argument. Check edge cases: empty input, n=1, all equal, sorted/reverse-sorted, max values, negatives, duplicates.
5. **Analyse complexity** - time and memory, worst case. For recurrences use the Master theorem; check sums and recurrences with the math-calc skill (`sum`, `solve`, `limit`) rather than by hand.
6. **Write a brute-force version** (obviously correct, small n) alongside the fast one.
7. **Stress-test** with `scripts/stress.py` until hundreds of random tests pass. When a test fails, shrink the input with the generator (smaller n, smaller values) and fix the bug before anything else.
8. **Measure** with `scripts/bigo.py` when the real complexity is in doubt or the user says "slow".

## Scripts (in this skill's base directory; inside the plugin: `${CLAUDE_PLUGIN_ROOT}/skills/algorithms/scripts/`)

Language-agnostic: each program is a shell command that reads stdin and writes stdout (Python, compiled C/C++, Java ...). On Windows use `python` instead of `python3`.

```bash
# fast vs brute force on 500 random inputs; generator gets the seed as its last argument
python3 stress.py --fast "./fast" --slow "python3 brute.py" --gen "python3 gen.py" -n 500
# when several answers are valid, use a checker: CHECKER <input_file> <output_file>, exit 0 = OK
python3 stress.py --fast "python3 sol.py" --gen "python3 gen.py" --checker "python3 check.py"
# empirical complexity; generator gets "<n> <seed>"
python3 bigo.py --cmd "./fast" --gen "python3 gen.py" --sizes 100000,200000,400000,800000
```

stress.py exits 1 on the first mismatch, crash or timeout and saves `input.txt`, `fast.txt`, `expected.txt` to `./stress_fail`. bigo.py prints a timing table, the log-log slope and the best-fitting model.

Generator template (Python):

```python
import random, sys
seed = int(sys.argv[-1]); random.seed(seed)
n = random.randint(1, 8)                      # keep it small: brute force must be fast
print(n); print(*[random.randint(-5, 5) for _ in range(n)])
```

## Embedded specifics

- Prefer O(1) memory and no dynamic allocation; size static buffers from the worst case.
- Avoid division and floating point in ISRs on cores without FPU/divider; use shifts, fixed-point (Q15/Q31) and lookup tables.
- Watch integer overflow in intermediate products (use 64-bit accumulators, saturating arithmetic).
- Make timing deterministic: bounded loops, no recursion of unbounded depth.
- Ready patterns (ring buffer, CRC, moving average, median-of-3, EMA filter, integer sqrt, binary search on sorted table with interpolation, debouncing, PID with anti-windup) are in `references/cheatsheet.md`.

## Reporting

Give: idea in 1-3 sentences, complexity (time / memory), the code, the invariant or recurrence, and what was tested (stress-test count, sizes measured). Never claim a complexity or correctness that was not argued or tested.
