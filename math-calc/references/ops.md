# calc.py operations reference

All commands: `python3 calc.py <op> [args] [--prec N]`. `--prec` sets digits of `numeric` (default 15).
Optional arguments in [brackets]. When the variable is omitted and the expression has exactly one free symbol, that symbol is used.

## Numbers
| op (aliases) | args | example | result |
|---|---|---|---|
| eval (calc, evaluate, n) | EXPR | `eval "1/3+1/6"` | `1/2`, numeric `0.5` |
| base (hex, bin) | VALUE (0x.., 0b.., 0o.., decimal) | `base 0x1F4` | 500 + dec/hex/bin/oct/bits |
| factor (factorint, prime_factors) | INTEGER | `factor 360` | `{2: 3, 3: 2, 5: 1}` |
| gcd / lcm | a b ... | `gcd 84 120` | `12` |
| isprime (is_prime) | n | `isprime 97` | `true` |
| prime (nth_prime) | k | `prime 10` | `29` |
| nextprime | n | `nextprime 100` | `101` |
| totient / divisors | n | `divisors 12` | `[1,2,3,4,6,12]` |
| binomial | n k | `binomial 10 3` | `120` |
| factorial | n | `factorial 20` | `2432902008176640000` |
| modinv | a m | `modinv 3 11` | `4` |
| powmod | a b m | `powmod 2 100 7` | `2` |

## Algebra
| op | args | example |
|---|---|---|
| simplify (simp) | EXPR | `simplify "(x^2-1)/(x-1)"` -> `x + 1` |
| expand | EXPR | `expand "(a+b)^3"` |
| factor | EXPR | `factor "x^2-5x+6"` -> `(x - 3)*(x - 2)` |
| together / cancel | EXPR | `together "1/x + 1/y"` |
| trigsimp | EXPR | `trigsimp "sin(x)^2+cos(x)^2"` -> `1` |
| apart | EXPR [var] | `apart "1/(s^2+3s+2)" s` |
| solve | "EQ" [vars] | `solve "x^2 = 2" x` -> `[-sqrt(2), sqrt(2)]`; several vars give a list of dicts |
| system (solve_system) | "eq1; eq2; ..." [x,y,..] | `system "2x+y=5; x-y=1" x,y` |
| nsolve | "EQ" var guess | `nsolve "x = cos(x)" x 1` |
| subs (substitute) | EXPR "a=1, b=2" | `subs "a*x+b" "a=2, b=3"` |
| compare (equal, eq) | A B | `compare "(x+1)^2" "x^2+2x+1"` -> `true` |
| latex | EXPR | `latex "sqrt(x)/2"` |

## Calculus
| op | args | example |
|---|---|---|
| diff (derivative, d) | EXPR [var] [order] | `diff "x^3" x 2` -> `6*x` |
| integrate (int, integral) | EXPR [var] [a b] | `integrate "x*exp(x)" x`, `integrate "1/(1+x^2)" x -oo oo` -> `pi` |
| limit | EXPR var point [+ or -] | `limit "1/x" x 0 +` -> `oo` |
| series (taylor) | EXPR [var] [point] [n] | `series "cos(x)" x 0 8` |
| sum | EXPR k a b | `sum "1/2^k" k 0 oo` -> `2` |
| product | EXPR k a b | `product "k" k 1 5` -> `120` |
| dsolve (ode) | "ODE" ["f(x)"] | `dsolve "f(x).diff(x) = -k*f(x)" "f(x)"` |
| laplace | EXPR [t] [s] | `laplace "sin(w*t)" t s` |
| ilaplace | EXPR [s] [t] | `ilaplace "1/(s*(s+1))" s t` |

## Linear algebra (matrices as "[[r1c1,r1c2],[r2c1,r2c2]]")
| op | args | notes |
|---|---|---|
| det, inv (inverse), transpose, rank | M | exact rationals / symbols allowed |
| rref | M | adds `pivots` |
| eigen (eig, eigenvalues) | M | `result` = {value: multiplicity}, plus `eigenvectors` |
| matmul (mul, matrix_mult) | A B | |
| linsolve | A b | solves A*x = b, unknowns x1..xn |

## Statistics (data as "1, 2, 3")
| op | result |
|---|---|
| stats | n, sum, mean, median, min, max, var_population, var_sample, std_population, std_sample |
| mean, median | single value |
| variance (var), std (std_dev, stdev) | sample value; population value in `population` |

## Engineering examples
- Parallel resistors: `subs "R1*R2/(R1+R2)" "R1=10000, R2=4700"`
- RC cutoff: `eval "1/(2*pi*10e3*100e-9)"` -> 159.15 Hz
- Timer reload: `eval "72e6/(7200*10) - 1"`
- First-order step response: `ilaplace "K/(s*(T*s+1))" s t`
- Discrete PI gains, filter poles: `solve`, `eigen` on the state matrix.
