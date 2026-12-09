---
name: math-calc
description: Exact and symbolic math with SymPy instead of mental arithmetic. Use whenever an answer depends on a calculation - fractions, big numbers, roots of equations, systems, derivatives, integrals, limits, series, ODEs, Laplace transforms, matrices (det, inverse, eigenvalues, linear systems), number theory (gcd, primes, modular inverse), descriptive statistics, hex/bin conversion - or when the user says "посчитай", "вычисли", "реши уравнение", "найди производную/интеграл", "calculate", "solve", "integrate".
---

# math-calc - exact calculator

Never compute non-trivial numbers or symbolic results in your head. Run the bundled script and report its output.

## Running

The script is `scripts/calc.py` inside this skill's base directory (the path shown when the skill loads; inside a plugin it is `${CLAUDE_PLUGIN_ROOT}/skills/math-calc/scripts/calc.py`).

```bash
python3 <skill-dir>/scripts/calc.py <op> [args...] [--prec N]
python3 <skill-dir>/scripts/calc.py help      # list of all ops
```

On Windows use `python` or `py` instead of `python3`. Quote every expression argument.

Output is JSON: `result` (exact SymPy form), `latex`, and `numeric` when the result is a number. An `error` key means the call failed - fix the syntax and retry instead of guessing.

If SymPy is missing, install it once (`python -m pip install sympy`, add `--break-system-packages` on Debian-style Linux). If installing is impossible, say so, then fall back to Python's `fractions`/`decimal` for arithmetic and state that symbolic results were not machine-checked.

## Expression syntax

- Powers `x**2` or `x^2`; implicit multiplication `2x`, `3(x+1)`. Write `x*(y+1)`, not `x(y+1)` (that is read as a function call).
- Functions: `sqrt sin cos tan asin atan exp log ln Abs floor ceiling factorial`; `log(x, 2)` for base 2.
- Constants: `pi`, `E` or `e` (Euler's number, so do not use `e` as a variable), `I` or `j` (imaginary unit), `oo` (infinity).
- Equations use a single `=`: `"x^2 - 5x + 6 = 0"`. Exact fractions: `1/3 + 1/6` stays rational.
- Matrices: `"[[1,2],[3,4]]"`; vectors `"[1,2]"`. Data lists: `"1, 2, 3.5, 4"`.

## Most used ops

| Task | Command |
|---|---|
| Number, high precision | `eval "sqrt(2)*pi" --prec 40` |
| Simplify / expand / factor | `simplify "..."`, `expand "..."`, `factor "x^4-1"`, `factor 360` (prime factors) |
| Partial fractions | `apart "1/(s*(s+1))" s` |
| Solve equation | `solve "x^3 - 2x = 1" x` |
| Solve system | `system "x+y=3; x-y=1" x,y` |
| Numeric root | `nsolve "cos(x) = x" x 0.7` |
| Derivative | `diff "x^2*sin(x)" x 2` (2nd order) |
| Integral | `integrate "exp(-x^2)" x -oo oo`, indefinite: `integrate "1/x" x` |
| Limit / series | `limit "sin(x)/x" x 0`, `series "exp(x)" x 0 6` |
| Sum | `sum "1/k^2" k 1 oo` |
| ODE | `dsolve "f(x).diff(x,2) + f(x) = 0" "f(x)"` |
| Laplace | `laplace "exp(-a*t)" t s`, `ilaplace "1/(s+2)" s t` |
| Substitute | `subs "R1*R2/(R1+R2)" "R1=10e3, R2=4.7e3"` |
| Equality check | `compare "sin(x)^2" "1 - cos(x)^2"` |
| Matrices | `det`, `inv`, `rank`, `rref`, `eigen`, `transpose "[[..]]"`, `matmul A B`, `linsolve A "[b1,b2]"` |
| Number theory | `gcd 84 120`, `lcm 4 6 10`, `isprime 97`, `prime 100`, `modinv 3 11`, `powmod 2 100 7`, `binomial 10 3` |
| Statistics | `stats "2,4,4,4,5,5,7,9"` (mean, median, population and sample variance/std) |
| Bases | `base 0xFF`, `base 0b1011`, `base 255` |

Full reference with outputs: `references/ops.md`.

## Reporting

- Give the exact result first, then the decimal value with sensible precision and units if the problem has units.
- For multi-step problems, run each non-trivial step through the script; show the key formulas, not the JSON.
- If the user asks to double-check a derivation, use the verify-math skill.
