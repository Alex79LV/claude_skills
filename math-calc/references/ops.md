# Справочник операций calc.py

Все команды: `python3 calc.py <операция> [аргументы] [--prec N]`. `--prec` — число знаков в `numeric` (по умолчанию 15).
Необязательные аргументы — в [скобках]. Если переменная не указана, а в выражении ровно одна свободная переменная, берётся она.

## Числа
| операция (синонимы) | аргументы | пример | результат |
|---|---|---|---|
| eval (calc, evaluate, n) | ВЫРАЖЕНИЕ | `eval "1/3+1/6"` | `1/2`, numeric `0.5` |
| base (hex, bin) | ЧИСЛО (0x.., 0b.., 0o.., десятичное) | `base 0x1F4` | 500 и dec/hex/bin/oct/bits |
| factor (factorint, prime_factors) | ЦЕЛОЕ | `factor 360` | `{2: 3, 3: 2, 5: 1}` |
| gcd / lcm | a b ... | `gcd 84 120` | `12` |
| isprime (is_prime) | n | `isprime 97` | `true` |
| prime (nth_prime) | k | `prime 10` | `29` |
| nextprime | n | `nextprime 100` | `101` |
| totient / divisors | n | `divisors 12` | `[1,2,3,4,6,12]` |
| binomial | n k | `binomial 10 3` | `120` |
| factorial | n | `factorial 20` | `2432902008176640000` |
| modinv | a m | `modinv 3 11` | `4` |
| powmod | a b m | `powmod 2 100 7` | `2` |

## Алгебра
| операция | аргументы | пример |
|---|---|---|
| simplify (simp) | ВЫРАЖЕНИЕ | `simplify "(x^2-1)/(x-1)"` → `x + 1` |
| expand | ВЫРАЖЕНИЕ | `expand "(a+b)^3"` |
| factor | ВЫРАЖЕНИЕ | `factor "x^2-5x+6"` → `(x - 3)*(x - 2)` |
| together / cancel | ВЫРАЖЕНИЕ | `together "1/x + 1/y"` |
| trigsimp | ВЫРАЖЕНИЕ | `trigsimp "sin(x)^2+cos(x)^2"` → `1` |
| apart | ВЫРАЖЕНИЕ [перем.] | `apart "1/(s^2+3s+2)" s` |
| solve | "УРАВНЕНИЕ" [перем.] | `solve "x^2 = 2" x` → `[-sqrt(2), sqrt(2)]`; при нескольких переменных — список словарей |
| system (solve_system) | "ур1; ур2; ..." [x,y,..] | `system "2x+y=5; x-y=1" x,y` |
| nsolve | "УРАВНЕНИЕ" перем. начальное | `nsolve "x = cos(x)" x 1` |
| subs (substitute) | ВЫРАЖЕНИЕ "a=1, b=2" | `subs "a*x+b" "a=2, b=3"` |
| compare (equal, eq) | A B | `compare "(x+1)^2" "x^2+2x+1"` → `true` |
| latex | ВЫРАЖЕНИЕ | `latex "sqrt(x)/2"` |

## Анализ
| операция | аргументы | пример |
|---|---|---|
| diff (derivative, d) | ВЫРАЖЕНИЕ [перем.] [порядок] | `diff "x^3" x 2` → `6*x` |
| integrate (int, integral) | ВЫРАЖЕНИЕ [перем.] [a b] | `integrate "x*exp(x)" x`, `integrate "1/(1+x^2)" x -oo oo` → `pi` |
| limit | ВЫРАЖЕНИЕ перем. точка [+ или -] | `limit "1/x" x 0 +` → `oo` |
| series (taylor) | ВЫРАЖЕНИЕ [перем.] [точка] [n] | `series "cos(x)" x 0 8` |
| sum | ВЫРАЖЕНИЕ k a b | `sum "1/2^k" k 0 oo` → `2` |
| product | ВЫРАЖЕНИЕ k a b | `product "k" k 1 5` → `120` |
| dsolve (ode) | "ОДУ" ["f(x)"] | `dsolve "f(x).diff(x) = -k*f(x)" "f(x)"` |
| laplace | ВЫРАЖЕНИЕ [t] [s] | `laplace "sin(w*t)" t s` |
| ilaplace | ВЫРАЖЕНИЕ [s] [t] | `ilaplace "1/(s*(s+1))" s t` |

## Линейная алгебра (матрица — "[[r1c1,r1c2],[r2c1,r2c2]]")
| операция | аргументы | примечание |
|---|---|---|
| det, inv (inverse), transpose, rank | M | можно точные дроби и символы |
| rref | M | добавляет `pivots` |
| eigen (eig, eigenvalues) | M | `result` = {значение: кратность}, плюс `eigenvectors` |
| matmul (mul, matrix_mult) | A B | |
| linsolve | A b | решает A·x = b, неизвестные x1..xn |

## Статистика (данные — "1, 2, 3")
| операция | результат |
|---|---|
| stats | n, sum, mean, median, min, max, var_population, var_sample, std_population, std_sample |
| mean, median | одно значение |
| variance (var), std (std_dev, stdev) | выборочное значение; генеральное — в `population` |

## Инженерные примеры
- Параллельные резисторы: `subs "R1*R2/(R1+R2)" "R1=10000, R2=4700"`
- Частота среза RC: `eval "1/(2*pi*10e3*100e-9)"` → 159,15 Гц
- Перезагрузка таймера: `eval "72e6/(7200*10) - 1"`
- Переходная характеристика звена первого порядка: `ilaplace "K/(s*(T*s+1))" s t`
- Коэффициенты дискретного ПИ, полюса фильтра: `solve`, `eigen` для матрицы состояния.
