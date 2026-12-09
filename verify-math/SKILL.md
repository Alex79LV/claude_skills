---
name: verify-math
description: Machine-checks mathematical claims and derivations step by step with SymPy (symbolic proof, then random numeric testing with counterexamples). Use when asked to check, verify or proof-read a derivation, formula, identity, simplification, derivative, integral, equation solution, limit or inequality - "проверь вывод", "проверь формулу", "правильно ли я упростил", "verify this derivation", "check my math" - and before presenting any multi-step derivation of your own.
---

# verify-math - check derivations

Do not judge correctness of algebra by eye. Turn each claim into a command for the bundled script and report its verdict.

## Running

The script is `scripts/verify.py` in this skill's base directory (inside a plugin: `${CLAUDE_PLUGIN_ROOT}/skills/verify-math/scripts/verify.py`).

```bash
python3 <skill-dir>/scripts/verify.py <command> [args...] [assumption flags]
```

On Windows use `python` or `py`. SymPy is required (`python -m pip install sympy`); if it cannot be installed, say the check was not run.

## Commands

| Claim | Command |
|---|---|
| Identity A = B | `eq "(a+b)^2" "a^2 + 2a*b + b^2"` |
| A chain of steps | `chain "E0" "E1" "E2" ...` - checks each consecutive pair, pinpoints the first wrong step |
| Derivative | `diff "x^2*sin(x)" x "2x*sin(x) + x^2*cos(x)"` |
| Antiderivative | `int "x*exp(x)" x "(x-1)*exp(x)"` (differentiates the claim, so any constant is fine) |
| Definite integral | `defint "exp(-x)" x 0 oo "1"` |
| Solutions of an equation | `solve "x^2 - 5x + 6 = 0" x "2, 3"` - also reports solutions that were missed |
| Limit | `limit "sin(x)/x" x 0 "1"` (optional `+` or `-` direction) |
| Inequality | `ineq "x + 1/x" ">=" "2" --positive x` - searches for counterexamples |

Assumption flags, combinable, comma-separated symbols: `--positive a,b`, `--nonnegative x`, `--negative x`, `--real x`, `--integer n`, `--nonzero k`. Add them whenever the derivation relies on them (e.g. `sqrt(x^2) = x` is only true for `x >= 0`, `log(a*b) = log(a)+log(b)` needs positive a, b).

Expression syntax is the same as math-calc: `x^2` or `x**2`, `2x`, `sqrt`, `exp`, `log`/`ln`, `pi`, `E`/`e`, `I`, `oo`; write `x*(y+1)`, not `x(y+1)`.

## Verdicts

- `✓` - proven symbolically under the stated assumptions.
- `≈` - agreed at 20+ random points: strong evidence, not a proof. Say so.
- `✗` - wrong; the script prints a counterexample point with both sides' values.
- `?` - undecided (e.g. expressions undefined on most samples). Try adding assumptions or splitting the step.

Exit code: 0 all good, 1 something wrong, 3 undecided, 2 usage error.

## Workflow

1. Extract each step of the derivation as plain expressions (convert LaTeX: `\frac{a}{b}` -> `(a)/(b)`, `\sqrt{x}` -> `sqrt(x)`, `\cdot` -> `*`, `e^{x}` -> `exp(x)`).
2. Prefer one `chain` call for a sequence of equalities; use the specific commands for derivatives, integrals and solutions.
3. Report a short table: step - verdict - note. For `✗`, show the counterexample and, using math-calc, what the correct expression is.
4. Never call a step proven when the verdict is `≈` or `?`.
