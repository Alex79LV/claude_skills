/*
 * fx.h — операции с фиксированной точкой для МК без FPU (заголовок без .c, C99).
 *
 * Число в формате Qm.n хранится целым v; значение = v / 2^n. Q15 — int16_t, n = 15, диапазон [-1, 1).
 * Q16.16 — int32_t, n = 16, диапазон [-32768, 32768).
 *
 * Правила всех функций:
 *  - произведение считается в типе вдвое шире (int32_t для 16-битных, int64_t для 32-битных),
 *    затем сдвигается на n с округлением к ближайшему (прибавка 2^(n-1) до сдвига);
 *  - результат, который не помещается, НАСЫЩАЕТСЯ до наибольшего или наименьшего значения
 *    (а не заворачивается через переполнение — заворот превращает +1 в -1, опасно для уставок);
 *  - сдвиг вправо отрицательного числа в Си зависит от реализации; gcc, clang, armcc и IAR делают
 *    арифметический сдвиг (знак сохраняется) — на это опирается fx_mul_*. Для экзотического
 *    компилятора проверьте fx_selftest() из fx_sweep.c.
 *
 * Функции ничего не читают и не пишут в периферию; побочных эффектов нет, все static inline.
 */
#ifndef FX_H
#define FX_H

#include <stdint.h>

#define FX_Q15_ONE   32767          /* наибольшее Q15, почти 1.0 */
#define FX_Q15_MIN   (-32768)       /* -1.0 ровно */

/* Насыщение 32-битного промежуточного значения до int16_t. */
static inline int16_t fx_sat16(int32_t x)
{
    if (x > INT16_MAX)
        return INT16_MAX;
    if (x < INT16_MIN)
        return INT16_MIN;
    return (int16_t)x;
}

/* Насыщение 64-битного промежуточного значения до int32_t. */
static inline int32_t fx_sat32(int64_t x)
{
    if (x > INT32_MAX)
        return INT32_MAX;
    if (x < INT32_MIN)
        return INT32_MIN;
    return (int32_t)x;
}

/* Сложение Q15 с насыщением: 0.75 + 0.5 даёт почти 1.0, а не -0.75. */
static inline int16_t fx_add_q15(int16_t a, int16_t b)
{
    return fx_sat16((int32_t)a + b);
}

/* Умножение Q15 * Q15 -> Q15 с округлением и насыщением (единственный случай насыщения: -1 * -1). */
static inline int16_t fx_mul_q15(int16_t a, int16_t b)
{
    int32_t p = (int32_t)a * b;                 /* Q30, помещается в int32_t */
    return fx_sat16((p + (1L << 14)) >> 15);
}

/* Умножение двух 32-битных чисел с n дробными битами -> n дробных битов (Q16.16: n = 16). */
static inline int32_t fx_mul_q(int32_t a, int32_t b, int n)
{
    int64_t p = (int64_t)a * b;                 /* 2n дробных битов */
    return fx_sat32((p + ((int64_t)1 << (n - 1))) >> n);
}

/* Деление a / b для чисел с n дробными битами -> n дробных битов; b != 0 проверяет вызывающий.
   Округление к ближайшему для любых знаков: делимое сдвигается до деления, половина делителя прибавляется
   с учётом знака частного. */
static inline int32_t fx_div_q(int32_t a, int32_t b, int n)
{
    int64_t num = (int64_t)a * ((int64_t)1 << n);
    int64_t half = (b < 0 ? -(int64_t)b : b) / 2;
    num += ((num < 0) != (b < 0)) ? -half : half;
    return fx_sat32(num / b);
}

/* Перевод из double — только для тестов на ПК и констант при сборке, не для прошивки. */
static inline int32_t fx_from_double(double x, int n)
{
    double v = x * (double)((int64_t)1 << n);
    v += v < 0 ? -0.5 : 0.5;                    /* к ближайшему, половина — от нуля */
    if (v >= 2147483647.0)
        return INT32_MAX;
    if (v <= -2147483648.0)
        return INT32_MIN;
    return (int32_t)v;
}

/* Обратный перевод для печати и сверки на ПК. */
static inline double fx_to_double(int32_t v, int n)
{
    return (double)v / (double)((int64_t)1 << n);
}

/* Целый квадратный корень по битам: floor(sqrt(x)) для 32-битного x, без деления и float.
   Для Q16.16: sqrt в Q16.16 = fx_isqrt64(v << 16) — нужен 64-битный вариант; здесь — 32 бита. */
static inline uint16_t fx_isqrt32(uint32_t x)
{
    uint32_t res = 0, bit = 1UL << 30;          /* наибольшая степень четырёх в 32 битах */
    while (bit > x)
        bit >>= 2;
    while (bit != 0) {
        if (x >= res + bit) {
            x -= res + bit;
            res = (res >> 1) + bit;
        } else {
            res >>= 1;
        }
        bit >>= 2;
    }
    return (uint16_t)res;
}

#endif /* FX_H */
