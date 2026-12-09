#!/usr/bin/env python3
"""Check math claims with SymPy: symbolic proof first, random numeric testing second.

  verify.py eq    LHS RHS                      is LHS == RHS ?
  verify.py chain E0 E1 E2 ...                 is every step E(i) == E(i+1) ?
  verify.py diff  EXPR VAR CLAIMED             is d/dVAR EXPR == CLAIMED ?
  verify.py int   EXPR VAR CLAIMED             is CLAIMED an antiderivative of EXPR ?
  verify.py defint EXPR VAR A B CLAIMED        is the definite integral == CLAIMED ?
  verify.py solve "EQ" VAR "s1, s2"            are s1, s2 solutions, and are any missing ?
  verify.py limit EXPR VAR POINT CLAIMED [+|-] is the limit == CLAIMED ?
  verify.py ineq  LHS OP RHS                   numeric search for counterexamples to LHS OP RHS
Assumptions (combinable): --positive a,b --nonnegative x --real x --integer n --nonzero k
Verdicts: ✓ proven symbolically | ≈ agrees at 20+ random points (evidence, not proof)
          ✗ counterexample found  | ? could not decide
Exit code: 0 all ✓/≈, 1 any ✗, 3 any ? (and no ✗), 2 usage/parse error.
"""
import math
import random
import sys

try:
    import sympy as sp
    from sympy.parsing.sympy_parser import (
        parse_expr, standard_transformations, implicit_multiplication, convert_xor)
except ImportError:
    print("ERROR: SymPy is not installed. Install it: python -m pip install sympy "
          "(add --break-system-packages on Debian-like Linux, or --user).")
    sys.exit(2)

TRANSFORMS = standard_transformations + (implicit_multiplication, convert_xor)
FLAGS = {"--positive": "positive", "--nonnegative": "nonnegative", "--real": "real",
         "--integer": "integer", "--nonzero": "nonzero", "--negative": "negative"}
LOCALS = {"ln": sp.log, "e": sp.E, "E": sp.E, "I": sp.I, "pi": sp.pi, "oo": sp.oo}
N_POINTS = 20
RNG = random.Random(12345)


def parse_flags(argv):
    assume = {}
    rest = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in FLAGS:
            for name in argv[i + 1].split(","):
                if name.strip():
                    assume.setdefault(name.strip(), {})[FLAGS[a]] = True
            i += 2
        else:
            rest.append(a)
            i += 1
    for name, kw in assume.items():
        LOCALS[name] = sp.Symbol(name, **kw)
    return rest


def P(s):
    s = str(s).strip()
    if "=" in s and not any(t in s for t in ("==", "<=", ">=", "!=")):
        lhs, rhs = s.split("=", 1)
        return sp.Eq(P(lhs), P(rhs))
    return parse_expr(s, local_dict=dict(LOCALS), transformations=TRANSFORMS)


def V(name):
    name = name.strip()
    return LOCALS.get(name) if isinstance(LOCALS.get(name), sp.Symbol) else sp.Symbol(name)


def sample(sym):
    if sym.is_integer:
        lo = 1 if sym.is_positive else (0 if sym.is_nonnegative else -12)
        hi = -1 if sym.is_negative else 12
        v = RNG.randint(lo, hi)
        if sym.is_nonzero and v == 0:
            v = 1
        return sp.Integer(v)
    if sym.is_positive:
        return sp.Float(RNG.uniform(0.05, 6.0), 30)
    if sym.is_nonnegative:
        return sp.Float(RNG.uniform(0.0, 6.0), 30)
    if sym.is_negative:
        return sp.Float(-RNG.uniform(0.05, 6.0), 30)
    return sp.Float(RNG.uniform(-6.0, 6.0), 30)


def cval(expr, point):
    v = expr.subs(point).evalf(30)
    v = complex(v)
    if any(math.isnan(t) or math.isinf(t) for t in (v.real, v.imag)):
        raise ValueError("non-finite")
    return v


def symbolic_zero(d):
    for f in (lambda e: e, sp.simplify, sp.expand, sp.trigsimp,
              lambda e: sp.simplify(sp.expand_log(e, force=False)),
              lambda e: sp.simplify(sp.powsimp(sp.expand_power_base(e)))):
        try:
            r = f(d)
            if r == 0 or r.is_zero is True:
                return True
        except Exception:
            pass
    return False


def check_equal(a, b):
    """Return (verdict, detail)."""
    if isinstance(a, sp.Equality):
        a, b = a.lhs, a.rhs
    d = a - b
    if symbolic_zero(d):
        return "✓", "simplify(lhs - rhs) = 0"
    syms = sorted(d.free_symbols, key=str)
    if not syms:
        try:
            v = complex(sp.N(d, 40))
            if abs(v) < 1e-25:
                return "≈", f"numerically zero (|diff| = {abs(v):.2e})"
            return "✗", f"lhs - rhs = {sp.N(d, 15)}"
        except Exception:
            return "?", "could not evaluate"
    good = 0
    for _ in range(N_POINTS * 15):
        pt = {s: sample(s) for s in syms}
        try:
            va, vb = cval(a, pt), cval(b, pt)
        except Exception:
            continue
        tol = 1e-9 * max(1.0, abs(va), abs(vb))
        if abs(va - vb) > tol:
            p = ", ".join(f"{k}={sp.N(v, 6)}" for k, v in pt.items())
            return "✗", f"counterexample {p}: lhs={va:.10g}, rhs={vb:.10g}"
        good += 1
        if good >= N_POINTS:
            return "≈", f"agrees at {good} random points (not a proof)"
    return "?", f"only {good} usable random points; neither proven nor refuted"


RESULTS = []


def report(label, verdict, detail):
    RESULTS.append(verdict)
    print(f"{verdict} {label}\n    {detail}")


def cmd_eq(lhs, rhs):
    report(f"{lhs}  ==  {rhs}", *check_equal(P(lhs), P(rhs)))


def cmd_chain(*steps):
    exprs = [P(s) for s in steps]
    for i in range(len(exprs) - 1):
        report(f"step {i + 1}: {steps[i]}  ->  {steps[i + 1]}", *check_equal(exprs[i], exprs[i + 1]))


def cmd_diff(expr, var, claimed):
    actual = sp.diff(P(expr), V(var))
    v, d = check_equal(actual, P(claimed))
    report(f"d/d{var} [{expr}] = {claimed}", v, d + f"; sympy gives {sp.simplify(actual)}")


def cmd_int(expr, var, claimed):
    v, d = check_equal(sp.diff(P(claimed), V(var)), P(expr))
    report(f"∫ {expr} d{var} = {claimed} + C", v, "checked by differentiating the claim; " + d)


def cmd_defint(expr, var, a, b, claimed):
    actual = sp.integrate(P(expr), (V(var), P(a), P(b)))
    v, d = check_equal(actual, P(claimed))
    report(f"∫_{a}^{b} {expr} d{var} = {claimed}", v, d + f"; sympy gives {actual}")


def cmd_solve(eq, var, claimed):
    e = P(eq)
    expr = e.lhs - e.rhs if isinstance(e, sp.Equality) else e
    x = V(var)
    sols = [P(s) for s in claimed.split(",") if s.strip()]
    for s in sols:
        v, d = check_equal(expr.subs(x, s), sp.Integer(0))
        report(f"{var} = {s} satisfies {eq}", v, d)
    try:
        ref = sp.solve(expr, x)
        missing = [r for r in ref if not any(check_equal(r, s)[0] in "✓≈" for s in sols)]
        if missing:
            report("completeness", "✗", f"sympy also finds: {missing}")
        else:
            report("completeness", "✓", f"sympy solutions {ref} are all covered")
    except Exception as ex:
        report("completeness", "?", f"sympy.solve failed: {ex}")


def cmd_limit(expr, var, point, claimed, direction="+-"):
    pt = P(point)
    if pt in (sp.oo, -sp.oo):
        actual = sp.limit(P(expr), V(var), pt)
    else:
        actual = sp.limit(P(expr), V(var), pt, dir=direction)
    v, d = check_equal(actual, P(claimed))
    report(f"lim {var}->{point} {expr} = {claimed}", v, d + f"; sympy gives {actual}")


def cmd_ineq(lhs, op, rhs):
    a, b = P(lhs), P(rhs)
    ops = {"<": lambda x, y: x < y, "<=": lambda x, y: x <= y + 1e-12,
           ">": lambda x, y: x > y, ">=": lambda x, y: x + 1e-12 >= y}
    if op not in ops:
        raise ValueError("op must be one of < <= > >=")
    syms = sorted((a - b).free_symbols, key=str)
    good = 0
    for _ in range(4000):
        pt = {s: sample(s) for s in syms}
        try:
            va, vb = cval(a, pt), cval(b, pt)
        except Exception:
            continue
        if abs(va.imag) > 1e-12 or abs(vb.imag) > 1e-12:
            continue
        if not ops[op](va.real, vb.real):
            p = ", ".join(f"{k}={sp.N(v, 6)}" for k, v in pt.items())
            return report(f"{lhs} {op} {rhs}", "✗", f"counterexample {p}: lhs={va.real:.10g}, rhs={vb.real:.10g}")
        good += 1
        if good >= 500:
            break
    if good == 0:
        return report(f"{lhs} {op} {rhs}", "?", "no usable sample points")
    report(f"{lhs} {op} {rhs}", "≈", f"holds at {good} random points (not a proof)")


CMDS = {"eq": cmd_eq, "chain": cmd_chain, "steps": cmd_chain, "diff": cmd_diff, "int": cmd_int,
        "defint": cmd_defint, "solve": cmd_solve, "limit": cmd_limit, "ineq": cmd_ineq}


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    argv = parse_flags(argv)
    cmd = CMDS.get(argv[0].lower())
    if cmd is None:
        print(f"unknown command '{argv[0]}'. Commands: {', '.join(CMDS)}")
        return 2
    try:
        cmd(*argv[1:])
    except Exception as ex:
        print(f"ERROR: {type(ex).__name__}: {ex}")
        return 2
    if "✗" in RESULTS:
        return 1
    if "?" in RESULTS:
        return 3
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
