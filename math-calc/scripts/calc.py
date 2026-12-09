#!/usr/bin/env python3
"""Exact / symbolic calculator built on SymPy.

Usage:  python calc.py <op> [args...] [--prec N]
        python calc.py help
Prints JSON: {"op", "result", "latex", "numeric"} (or {"error"}).
"""
import json
import sys

try:
    import sympy as sp
    from sympy.parsing.sympy_parser import (
        parse_expr, standard_transformations, implicit_multiplication, convert_xor)
except ImportError:
    print(json.dumps({"error": "SymPy is not installed. Install it: python -m pip install sympy "
                      "(add --break-system-packages on Debian-like Linux, or --user)."}))
    sys.exit(2)

PREC = 15
TRANSFORMS = standard_transformations + (implicit_multiplication, convert_xor)
LOCALS = {"ln": sp.log, "e": sp.E, "E": sp.E, "I": sp.I, "j": sp.I, "pi": sp.pi, "oo": sp.oo}


def P(s, extra=None):
    """Parse an expression. 'a = b' becomes Eq(a, b)."""
    s = str(s).strip()
    if "=" in s and not any(t in s for t in ("==", "<=", ">=", "!=")):
        lhs, rhs = s.split("=", 1)
        return sp.Eq(P(lhs, extra), P(rhs, extra))
    loc = dict(LOCALS)
    if extra:
        loc.update(extra)
    return parse_expr(s, local_dict=loc, transformations=TRANSFORMS)


def as_expr(x):
    """Eq(a, b) -> a - b (for solve etc.)."""
    return x.lhs - x.rhs if isinstance(x, sp.Equality) else x


def V(name):
    return sp.Symbol(name.strip())


def vars_of(expr, spec=None):
    if spec:
        return [V(v) for v in spec.split(",") if v.strip()]
    return sorted(as_expr(expr).free_symbols, key=str)


def one_var(expr, spec=None):
    vs = vars_of(expr, spec)
    if not vs:
        raise ValueError("expression has no variables; pass the variable explicitly")
    if len(vs) > 1 and not spec:
        raise ValueError(f"several variables {vs}; pass the variable explicitly")
    return vs[0]


def M(s):
    obj = P(s)
    return sp.Matrix(obj)


def nums(s):
    s = s.strip().strip("[]")
    return [P(t) for t in s.replace(";", ",").split(",") if t.strip()]


def conv(o):
    if isinstance(o, dict):
        return {str(k): conv(v) for k, v in o.items()}
    if isinstance(o, sp.MatrixBase):
        return [[str(o[i, j]) for j in range(o.cols)] for i in range(o.rows)]
    if isinstance(o, (list, tuple, set, frozenset, sp.FiniteSet)):
        return [conv(v) for v in o]
    if isinstance(o, (bool, int, str)) or o is None:
        return o
    return str(o)


def numeric(o):
    try:
        if isinstance(o, dict):
            d = {str(k): numeric(v) for k, v in o.items()}
            d = {k: v for k, v in d.items() if v is not None}
            return d or None
        if isinstance(o, (list, tuple, set, sp.FiniteSet)):
            lst = [numeric(v) for v in o]
            return None if all(v is None for v in lst) else lst
        if isinstance(o, sp.MatrixBase):
            return conv(o.evalf(PREC))
        if isinstance(o, sp.Basic) and not o.free_symbols and not o.is_Integer:
            return str(sp.N(o, PREC))
    except Exception:
        pass
    return None


def emit(op, res, extra=None):
    out = {"op": op, "result": conv(res)}
    try:
        if not isinstance(res, (str, bool, dict)):
            out["latex"] = sp.latex(res)
    except Exception:
        pass
    n = numeric(res)
    if n is not None and n != out["result"]:
        out["numeric"] = n
    if extra:
        out.update(extra)
    print(json.dumps(out, ensure_ascii=False, indent=1))


# ---------------- operations ----------------
def op_eval(e):
    x = P(e)
    return x, {"numeric": str(sp.N(x, PREC))}


def op_simplify(e): return sp.simplify(P(e))
def op_expand(e): return sp.expand(P(e))
def op_together(e): return sp.together(P(e))
def op_cancel(e): return sp.cancel(P(e))
def op_trigsimp(e): return sp.trigsimp(P(e))
def op_latex(e): return P(e), {"latex": sp.latex(P(e))}


def op_apart(e, var=None):
    x = P(e)
    return sp.apart(x, one_var(x, var))


def op_factor(e):
    x = P(e)
    if x.is_Integer:
        return sp.factorint(x)
    return sp.factor(x)


def op_solve(e, var=None):
    x = as_expr(P(e))
    vs = vars_of(x, var)
    return sp.solve(x, *vs, dict=len(vs) > 1)


def op_system(eqs, var=None):
    es = [as_expr(P(t)) for t in eqs.split(";") if t.strip()]
    vs = [V(v) for v in var.split(",")] if var else sorted(set().union(*[q.free_symbols for q in es]), key=str)
    return sp.solve(es, vs, dict=True)


def op_nsolve(e, var, guess):
    x = as_expr(P(e))
    return sp.nsolve(x, V(var), P(guess), prec=PREC)


def op_diff(e, var=None, order="1"):
    x = P(e)
    return sp.diff(x, one_var(x, var), int(order))


def op_integrate(e, var=None, a=None, b=None):
    x = P(e)
    v = one_var(x, var)
    if a is not None and b is not None:
        return sp.integrate(x, (v, P(a), P(b)))
    return sp.integrate(x, v)


def op_limit(e, var, point, direction="+-"):
    x = P(e)
    pt = P(point)
    if pt in (sp.oo, -sp.oo):
        return sp.limit(x, V(var), pt)
    return sp.limit(x, V(var), pt, dir=direction)


def op_series(e, var=None, point="0", n="6"):
    x = P(e)
    return sp.series(x, one_var(x, var), P(point), int(n))


def op_sum(e, var, a, b):
    return sp.summation(P(e), (V(var), P(a), P(b)))


def op_product(e, var, a, b):
    return sp.product(P(e), (V(var), P(a), P(b)))


def op_dsolve(e, func="f(x)"):
    """ODE: e.g. "f(x).diff(x,2) + f(x) = 0"."""
    import re
    names = set(re.findall(r"([A-Za-z_]\w*)\(", func + " " + e))
    funcs = {n: sp.Function(n) for n in names
             if n not in LOCALS and not callable(getattr(sp, n, None)) and n not in ("diff", "Derivative")}
    x = P(e, funcs)
    eq = x if isinstance(x, sp.Equality) else sp.Eq(x, 0)
    return sp.dsolve(eq, P(func, funcs))


def op_laplace(e, t="t", s="s"):
    return sp.laplace_transform(P(e), V(t), V(s), noconds=True)


def op_ilaplace(e, s="s", t="t"):
    return sp.inverse_laplace_transform(P(e), V(s), V(t))


def op_subs(e, assigns):
    x = P(e)
    pairs = {}
    for part in assigns.split(","):
        k, v = part.split("=", 1)
        pairs[V(k)] = P(v)
    return sp.simplify(x.subs(pairs))


def op_compare(a, b):
    A, B = P(a), P(b)
    d = sp.simplify(A - B)
    if d == 0:
        return True, {"method": "symbolic"}
    if not d.free_symbols:
        return bool(abs(sp.N(d, 30)) < 1e-25), {"difference": str(d)}
    return False, {"difference": str(d), "note": "not proven equal; use verify-math for a numeric check"}


def op_det(m): return M(m).det()
def op_inv(m): return M(m).inv()
def op_transpose(m): return M(m).T
def op_rank(m): return M(m).rank()
def op_rref(m):
    r, piv = M(m).rref()
    return r, {"pivots": list(piv)}
def op_eigen(m):
    mm = M(m)
    vals = mm.eigenvals()
    vecs = [{"value": str(v), "multiplicity": k, "vectors": [[str(t) for t in x] for x in vs]}
            for v, k, vs in mm.eigenvects()]
    return vals, {"eigenvectors": vecs}
def op_matmul(a, b): return M(a) * M(b)
def op_linsolve(a, b):
    A, B = M(a), M(b)
    syms = sp.symbols(f"x1:{A.cols + 1}")
    return sp.linsolve((A, B), *syms)


def op_gcd(*a): return sp.gcd_list([P(x) for x in a])
def op_lcm(*a): return sp.lcm_list([P(x) for x in a])
def op_isprime(n): return bool(sp.isprime(int(P(n))))
def op_prime(n): return sp.prime(int(P(n)))
def op_nextprime(n): return sp.nextprime(int(P(n)))
def op_totient(n): return sp.totient(int(P(n)))
def op_divisors(n): return sp.divisors(int(P(n)))
def op_binomial(n, k): return sp.binomial(P(n), P(k))
def op_factorial(n): return sp.factorial(P(n))
def op_modinv(a, m): return sp.mod_inverse(int(P(a)), int(P(m)))
def op_powmod(a, b, m): return sp.Integer(pow(int(P(a)), int(P(b)), int(P(m))))


def op_base(value):
    v = str(value).strip().lower().replace("_", "")
    n = int(v, 0)
    return n, {"dec": str(n), "hex": hex(n), "bin": bin(n), "oct": oct(n),
               "bits": n.bit_length()}


def op_stats(data):
    xs = nums(data)
    n = len(xs)
    mean = sp.Add(*xs) / n
    var_p = sp.Add(*[(x - mean) ** 2 for x in xs]) / n
    var_s = sp.Add(*[(x - mean) ** 2 for x in xs]) / (n - 1) if n > 1 else sp.nan
    srt = sorted(xs, key=lambda t: float(t))
    med = srt[n // 2] if n % 2 else (srt[n // 2 - 1] + srt[n // 2]) / 2
    res = {"n": n, "sum": sp.Add(*xs), "mean": mean, "median": med,
           "min": srt[0], "max": srt[-1], "var_population": var_p, "var_sample": var_s,
           "std_population": sp.sqrt(var_p), "std_sample": sp.sqrt(var_s)}
    return res


def op_mean(data): return op_stats(data)["mean"]
def op_median(data): return op_stats(data)["median"]
def op_variance(data): return op_stats(data)["var_sample"], {"population": str(op_stats(data)["var_population"])}
def op_std(data): return op_stats(data)["std_sample"], {"population": str(op_stats(data)["std_population"])}


OPS = {k[3:]: v for k, v in globals().items() if k.startswith("op_")}
ALIASES = {"calc": "eval", "evaluate": "eval", "n": "eval", "derivative": "diff", "d": "diff",
           "integral": "integrate", "int": "integrate", "taylor": "series", "inverse": "inv",
           "eigenvalues": "eigen", "eig": "eigen", "mul": "matmul", "matrix_mult": "matmul",
           "prime_factors": "factor", "factorint": "factor", "is_prime": "isprime",
           "nth_prime": "prime", "var": "variance", "std_dev": "std", "stdev": "std",
           "solve_system": "system", "simp": "simplify", "hex": "base", "bin": "base",
           "ode": "dsolve", "substitute": "subs", "equal": "compare", "eq": "compare"}

HELP = """calc.py <op> [args] [--prec N]   (expressions: x**2 or x^2, 2x, sqrt, sin, exp, log/ln, pi, E/e, I/j, oo)
 numbers : eval EXPR | base 0xFF | gcd a b.. | lcm a b.. | factor N | isprime N | prime k | nextprime N
           totient N | divisors N | binomial n k | factorial n | modinv a m | powmod a b m
 algebra : simplify | expand | factor | together | cancel | trigsimp | apart EXPR [var] | latex EXPR
           solve "EQ" [vars] | system "eq1; eq2" [x,y] | nsolve "EQ" var guess | subs EXPR "x=1,y=2"
           compare A B
 calculus: diff EXPR [var] [order] | integrate EXPR [var] [a b] | limit EXPR var point [+|-]
           series EXPR [var] [point] [n] | sum EXPR k a b | product EXPR k a b
           dsolve "f(x).diff(x,2)+f(x)=0" ["f(x)"] | laplace EXPR [t s] | ilaplace EXPR [s t]
 matrices: det|inv|transpose|rank|rref|eigen "[[1,2],[3,4]]" | matmul A B | linsolve A "[b1,b2]"
 stats   : stats "1,2,3" | mean | median | variance | std
"""


def main(argv):
    global PREC
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(HELP)
        return 0
    if "--prec" in argv:
        i = argv.index("--prec")
        PREC = int(argv[i + 1])
        del argv[i:i + 2]
    op = argv[0].lower()
    op = ALIASES.get(op, op)
    fn = OPS.get(op)
    if fn is None:
        print(json.dumps({"error": f"unknown op '{argv[0]}'", "ops": sorted(OPS)}))
        return 1
    try:
        r = fn(*argv[1:])
        extra = None
        if isinstance(r, tuple) and len(r) == 2 and isinstance(r[1], dict):
            r, extra = r
        emit(op, r, extra)
        return 0
    except Exception as ex:  # report, don't crash
        print(json.dumps({"op": op, "error": f"{type(ex).__name__}: {ex}"}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    sys.exit(main(sys.argv[1:]))
