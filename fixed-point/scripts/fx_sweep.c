/*
 * fx_sweep.c — сверка fixed-point с эталоном double на ПК, до запуска на плате.
 *
 * Сборка и запуск (sin_table.h — из `python qformat.py --sin 256 sin_table.h`):
 *     gcc -std=c99 -O2 -Wall -Wextra -o fx_sweep fx_sweep.c -lm && ./fx_sweep
 *
 * Что делает:
 *  1. fx_selftest() — проверяет сам fx.h на этом компиляторе: арифметический сдвиг отрицательных,
 *     fx_mul_q15 и fx_div_q на миллионе случайных пар (ошибка не больше 0,5 LSB), насыщение,
 *     fx_isqrt32 на краях и случайных числах (точно floor(sqrt)).
 *  2. sweep() — проходит ВЕСЬ диапазон входа своей функции (здесь демо sin_q15 по 16-битному углу:
 *     все 65536 значений) и сравнивает с эталоном double: наибольшая ошибка в LSB, где она достигнута,
 *     сколько результатов упёрлись в насыщение. Свою функцию — вместо sin_q15/ref_sin, свой предел — LIMIT_LSB.
 *
 * Код выхода 0 — всё в пределах, 1 — есть нарушение (печатается, какое). Периферию не трогает.
 */
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include "fx.h"
#include "sin_table.h"

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

static int failures;

/* Простой ГПСЧ (LCG), чтобы прогон был одинаков на любом компиляторе. */
static uint32_t rng_state = 12345u;
static uint32_t rnd(void)
{
    rng_state = rng_state * 1664525u + 1013904223u;
    return rng_state;
}

static void check(int ok, const char *what)
{
    if (!ok) {
        printf("FAIL %s\n", what);
        failures++;
    }
}

static void fx_selftest(void)
{
    int32_t neg = -5;
    check((neg >> 1) == -3, "arithmetic right shift of negative numbers (fx.h relies on it)");

    double worst_mul = 0, worst_div = 0;
    for (long i = 0; i < 1000000L; i++) {
        int16_t a = (int16_t)(rnd() >> 16), b = (int16_t)(rnd() >> 16);
        double exact = (double)a * b / 32768.0;          /* в LSB результата Q15 */
        if (exact < 32767.0) {                           /* -1 * -1 насыщается, его проверяем отдельно */
            double e = fabs(fx_mul_q15(a, b) - exact);
            if (e > worst_mul)
                worst_mul = e;
        }
        int32_t x = (int32_t)rnd(), y = (int32_t)(rnd() >> 8) | 1;   /* делитель не 0 */
        double q = (double)x * 65536.0 / y;                          /* Q16.16, в LSB */
        if (fabs(q) < 2147483647.0) {
            double e = fabs(fx_div_q(x, y, 16) - q);
            if (e > worst_div)
                worst_div = e;
        }
    }
    printf("fx_mul_q15: max error %.3f LSB; fx_div_q: max error %.3f LSB\n", worst_mul, worst_div);
    check(worst_mul <= 0.5, "fx_mul_q15 rounding");
    check(worst_div <= 0.5, "fx_div_q rounding");
    check(fx_mul_q15(INT16_MIN, INT16_MIN) == INT16_MAX, "fx_mul_q15(-1, -1) saturates");
    check(fx_add_q15(24576, 16384) == INT16_MAX, "fx_add_q15 saturates instead of wrapping");
    check(fx_mul_q(fx_from_double(300.0, 16), fx_from_double(300.0, 16), 16) == INT32_MAX, "fx_mul_q saturates");

    static const uint32_t edge[] = { 0, 1, 2, 3, 4, 15, 16, 17, 65535, 65536, 4294836225u, 4294967295u };
    for (size_t i = 0; i < sizeof edge / sizeof edge[0]; i++)
        check(fx_isqrt32(edge[i]) == (uint16_t)floor(sqrt((double)edge[i])), "fx_isqrt32 on edge values");
    for (long i = 0; i < 1000000L; i++) {
        uint32_t x = rnd();
        if (fx_isqrt32(x) != (uint16_t)floor(sqrt((double)x))) {
            check(0, "fx_isqrt32 on random values");
            break;
        }
    }
}

/* ---- Демо: синус по 16-битному углу (65536 = полный оборот), четверть таблицы + интерполяция. ---- */
#define LIMIT_LSB 2.0                       /* допустимая ошибка в LSB Q15 */

static int16_t sin_q15(uint16_t angle)
{
    unsigned quadrant = angle >> 14;        /* 0..3 */
    unsigned pos = angle & 0x3FFFu;         /* 14 бит внутри четверти */
    if (quadrant & 1u)
        pos = 0x4000u - pos;                /* вторая и четвёртая четверти — зеркально */
    unsigned shift = 14 - SIN_TABLE_BITS;
    unsigned idx = pos >> shift;            /* при pos = 0x4000 — последний элемент таблицы */
    int32_t frac = (int32_t)(pos & ((1u << shift) - 1u));
    int32_t v = sin_table[idx];
    if (frac != 0)                          /* линейная интерполяция между соседями */
        v += ((sin_table[idx + 1] - v) * frac + (1 << (shift - 1))) >> shift;
    return (int16_t)(quadrant >= 2 ? -v : v);
}

static double ref_sin(uint16_t angle)
{
    return sin(2.0 * M_PI * angle / 65536.0) * 32768.0;   /* в LSB Q15 */
}

static void sweep(void)
{
    double worst = 0;
    long worst_at = 0, saturated = 0;
    for (long a = 0; a < 65536L; a++) {
        int16_t got = sin_q15((uint16_t)a);
        double ref = ref_sin((uint16_t)a);
        if (got == INT16_MAX || got == INT16_MIN)
            saturated++;
        double e = fabs(got - (ref > 32767.0 ? 32767.0 : ref));   /* +1.0 в Q15 не представимо */
        if (e > worst) {
            worst = e;
            worst_at = a;
        }
    }
    printf("sin_q15: max error %.2f LSB at angle %ld (limit %.1f), %ld results at the Q15 limits\n",
           worst, worst_at, LIMIT_LSB, saturated);
    check(worst <= LIMIT_LSB, "sin_q15 error over the whole input range");
}

int main(void)
{
    fx_selftest();
    sweep();
    printf(failures ? "%d check(s) failed\n" : "all checks passed\n", failures);
    return failures ? 1 : 0;
}
