/* net_test.c — сверка net_infer.c с эталоном Python (net_vectors.h) до бита: логиты и классы.
   Сборка на ПК: gcc -std=c99 -O2 -Wall -o net_test net_test.c net_infer.c
   Выход: 0 — все векторы совпали; 1 — есть расхождение (печатается первое). */
#include <stdio.h>
#include <stdint.h>
#include "net.h"
#include "net_vectors.h"

int net_predict(const uint8_t *in, int32_t *logits);

int main(void)
{
    int bad = 0;
    for (int t = 0; t < NET_TESTS; ++t) {
        int32_t logits[NET_OUTPUTS];
        int cls = net_predict(TEST_IN + (int32_t)t * NET_INPUTS, logits);
        int same = cls == TEST_CLASS[t];
        for (int j = 0; j < NET_OUTPUTS; ++j)
            if (logits[j] != TEST_LOGITS[(int32_t)t * NET_OUTPUTS + j]) same = 0;
        if (!same && bad++ == 0)
            printf("MISMATCH at test %d: class %d, expected %d\n", t, cls, (int)TEST_CLASS[t]);
    }
    printf("C vs Python reference: %d of %d vectors identical (logits and classes)\n", NET_TESTS - bad, NET_TESTS);
    return bad ? 1 : 0;
}
