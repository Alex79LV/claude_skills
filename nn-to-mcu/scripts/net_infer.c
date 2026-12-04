/* net_infer.c — вывод int8-сети из net.h только на целых числах (без float, без malloc).

   int net_predict(const uint8_t *in, int32_t *logits)
     in     — NET_INPUTS значений uint8 0..255 (масштаб входа задан при квантовании);
     logits — NET_OUTPUTS накопителей последнего слоя (можно NULL);
     возвращает номер наибольшего логита (при равенстве — меньший номер).

   Повторяет int_forward() из mlp_int8.py операция в операцию — поэтому ответы совпадают до бита:
     acc = b + Σ w·x (int32); скрытый слой: ReLU, затем (acc·MULT + 2^(SHIFT−1)) >> SHIFT, обрезка 0..255.
   Произведение acc·MULT считается в int64: MULT около 2^30, acc до 2^31.
   Память: два буфера uint8 по NET_MAX_WIDTH на стеке + логиты; веса читаются из флэш (const).
   Для Cortex-M с DSP быстрее CMSIS-NN (arm_fully_connected_s8) — этот файл служит эталоном и запасным путём. */
#include <stdint.h>
#include <string.h>
#include "net.h"

int net_predict(const uint8_t *in, int32_t *logits)
{
    uint8_t buf_a[NET_MAX_WIDTH], buf_b[NET_MAX_WIDTH];
    const uint8_t *x = in;
    uint8_t *y = buf_a;
    int32_t local_logits[NET_OUTPUTS];
    int32_t *out = logits ? logits : local_logits;

    for (int k = 0; k < NET_LAYERS; ++k) {
        const net_layer *L = &NET[k];
        for (int j = 0; j < L->n_out; ++j) {
            const int8_t *w = L->w + (int32_t)j * L->n_in;
            int32_t acc = L->b[j];
            for (int i = 0; i < L->n_in; ++i)
                acc += (int32_t)w[i] * (int32_t)x[i];
            if (L->mult == 0) {               /* выходной слой: логиты как есть */
                out[j] = acc;
                continue;
            }
            if (acc < 0) acc = 0;             /* ReLU */
            int64_t v = ((int64_t)acc * L->mult + ((int64_t)1 << (L->shift - 1))) >> L->shift;
            y[j] = (uint8_t)(v > 255 ? 255 : v);
        }
        if (L->mult != 0) {                   /* выход слоя становится входом следующего */
            x = y;
            y = (y == buf_a) ? buf_b : buf_a;
        }
    }
    int best = 0;
    for (int j = 1; j < NET_OUTPUTS; ++j)
        if (out[j] > out[best]) best = j;
    return best;
}
