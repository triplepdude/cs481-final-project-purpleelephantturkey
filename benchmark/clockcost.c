/* Cost of one clock_gettime(CLOCK_MONOTONIC) call, as fsbench makes after every operation. */
#include <stdio.h>
#include <time.h>
static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1e9 + t.tv_nsec; }
int main(void) {
    const long n = 20000000;
    struct timespec t;
    volatile long sink = 0;
    for (int rep = 0; rep < 5; rep++) {
        double a = now();
        for (long i = 0; i < n; i++) { clock_gettime(CLOCK_MONOTONIC, &t); sink += t.tv_nsec; }
        double b = now();
        printf("rep %d: %.2f ns per call\n", rep, (b - a) / n);
    }
    return 0;
}
