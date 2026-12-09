# Algorithms cheat sheet

## Input size -> target complexity (≈1 s on a PC, ~10^8 simple ops)
| n | acceptable |
|---|---|
| ≤ 10-12 | O(n!), permutations |
| ≤ 20-25 | O(2^n · n), bitmask DP, meet-in-the-middle up to 40 |
| ≤ 100-500 | O(n^3) (Floyd, interval DP) |
| ≤ 5·10^3 | O(n^2) |
| ≤ 10^6 | O(n log n) (sort, heaps, segment tree, binary search) |
| ≤ 10^8 | O(n) with small constant |
| larger | O(log n) / O(1): math formula, binary exponentiation |

On a 48-170 MHz Cortex-M divide the budgets by ~10-100 and count the ISR period, not 1 s.

## Recognise the pattern
| Signal in the problem | Technique |
|---|---|
| subarray / window with sum or count condition | prefix sums, two pointers, sliding window, monotonic deque |
| "minimum maximum", "smallest x such that" with monotone check | binary search on the answer |
| sorted data, pairs with sum | two pointers, binary search |
| next greater / smaller element, histogram | monotonic stack |
| intervals, scheduling | sort by end (greedy), sweep line, difference array |
| optimal substructure, count ways | DP (knapsack, LIS O(n log n), LCS, edit distance, interval DP, bitmask DP, digit DP) |
| shortest path, unit weights | BFS; 0/1 weights - deque BFS |
| shortest path, non-negative weights | Dijkstra with heap, O((V+E) log V) |
| negative edges / all pairs | Bellman-Ford O(VE) / Floyd O(V^3) |
| connectivity, merging groups | union-find (path compression + union by rank), DFS |
| dependency order, cycle detection | topological sort (Kahn), DFS colours |
| minimum spanning tree | Kruskal + DSU, Prim |
| range queries with updates | Fenwick tree (sums), segment tree (any associative op), lazy propagation for range updates |
| static range min | sparse table O(1) query |
| k-th / top-k, streaming | heap O(n log k), quickselect O(n) average |
| string matching | KMP / Z-function O(n+m), rolling hash, trie, Aho-Corasick for many patterns |
| big modular arithmetic | binary exponentiation, modular inverse (Fermat / ext. Euclid), sieve of Eratosthenes O(n log log n) |
| geometry | cross product orientation, convex hull (monotone chain) O(n log n) |

## Complexity tools
- Master theorem for T(n) = a·T(n/b) + Θ(n^d): d > log_b a -> Θ(n^d); d = log_b a -> Θ(n^d log n); d < log_b a -> Θ(n^{log_b a}).
- Examples: merge sort 2T(n/2)+n -> n log n; binary search T(n/2)+1 -> log n; Karatsuba 3T(n/2)+n -> n^1.585.
- Amortised: dynamic array push O(1), DSU ~O(α(n)), splay/monotonic stack O(1) per element overall.
- Check sums with math-calc: `sum "k*log(k)" k 1 n`, compare growth with `limit "f(n)/g(n)" n oo`.

## Correctness checklist
- Loop invariant: true before the loop, preserved by each iteration, gives the answer at exit.
- Binary search: define the half-open interval [lo, hi) and the predicate; `mid = lo + (hi - lo) / 2` (no overflow); verify termination for hi - lo = 1.
- DP: state meaning in one sentence, transition, base cases, iteration order, answer cell.
- Greedy: exchange argument - any optimal solution can be transformed into the greedy one without getting worse.
- Edge cases: n = 0, 1, 2; all equal; max values (overflow of int32: 2^31-1 ≈ 2.1·10^9); negatives; duplicates; already sorted / reverse sorted.

## Embedded patterns (C)
```c
/* Ring buffer, power-of-two size, single producer / single consumer, lock-free */
#define RB_SIZE 256u                      /* must be 2^k */
typedef struct { volatile uint16_t head, tail; uint8_t buf[RB_SIZE]; } rb_t;
static inline bool rb_put(rb_t *r, uint8_t b) {
    uint16_t h = r->head;
    if ((uint16_t)(h - r->tail) == RB_SIZE) return false;   /* full */
    r->buf[h & (RB_SIZE - 1)] = b; r->head = h + 1; return true;
}
static inline bool rb_get(rb_t *r, uint8_t *b) {
    uint16_t t = r->tail;
    if (t == r->head) return false;                         /* empty */
    *b = r->buf[t & (RB_SIZE - 1)]; r->tail = t + 1; return true;
}

/* Integer square root, floor(sqrt(x)), no FPU, O(16) iterations */
static uint16_t isqrt32(uint32_t x) {
    uint32_t r = 0, bit = 1uL << 30;
    while (bit > x) bit >>= 2;
    while (bit) {
        if (x >= r + bit) { x -= r + bit; r = (r >> 1) + bit; } else r >>= 1;
        bit >>= 2;
    }
    return (uint16_t)r;
}

/* Exponential moving average in fixed point: y += (x - y) >> k  (alpha = 1/2^k).
   Arithmetic shift truncates: output may settle 1 LSB low; keep more fraction bits if that matters. */
static int32_t ema_q8;                         /* state scaled by 2^8 */
static inline int16_t ema(int16_t x, uint8_t k) {
    ema_q8 += (((int32_t)x << 8) - ema_q8) >> k; return (int16_t)(ema_q8 >> 8);
}

/* Moving average over N samples with running sum: O(1) per sample */
/* sum += x - win[i]; win[i] = x; i = (i + 1) % N; avg = sum / N  (N = 2^k -> shift) */

/* Median of 3 - cheap spike filter */
static inline int16_t med3(int16_t a, int16_t b, int16_t c) {
    if (a > b) { int16_t t = a; a = b; b = t; }
    if (b > c) b = c;
    return a > b ? a : b;
}

/* CRC-16/MODBUS bitwise (poly 0xA001 reflected, init 0xFFFF); table version is ~8x faster */
static uint16_t crc16_modbus(const uint8_t *p, size_t n) {
    uint16_t crc = 0xFFFF;
    while (n--) { crc ^= *p++; for (int i = 0; i < 8; i++) crc = (crc & 1) ? (crc >> 1) ^ 0xA001 : crc >> 1; }
    return crc;
}
```
- Q15 multiply: `(int16_t)(((int32_t)a * b + (1 << 14)) >> 15)`, saturate before narrowing.
- PID: discrete form u = Kp·e + Ki·Σe·Ts + Kd·Δe/Ts; clamp the integral (anti-windup) and differentiate the measurement, not the setpoint.
- Lookup table + linear interpolation instead of sin/log/NTC equations; binary search the table if it is not uniform.
- Debounce: counter or shift-register (`state = (state << 1) | pin; if (state == 0xFF) pressed`).
