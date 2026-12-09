/* tst.h : minimal header only test harness (no external dependency).
 * Each test executable: include once, call TST_RUN(fn) per case,
 * return TST_DONE() from main. Non zero exit on any failure. */
#ifndef TST_H
#define TST_H
#include <math.h>
#include <stdio.h>

static int tst_checks, tst_failed;

#define TST_ASSERT(c) do { tst_checks++; if (!(c)) { tst_failed++; \
    fprintf(stderr, "%s:%d: FAIL: %s\n", __FILE__, __LINE__, #c); } } while (0)
#define TST_EQ(a, b) do { long long _a = (long long)(a), _b = (long long)(b); tst_checks++; \
    if (_a != _b) { tst_failed++; fprintf(stderr, "%s:%d: FAIL: %s == %s (%lld != %lld)\n", \
    __FILE__, __LINE__, #a, #b, _a, _b); } } while (0)
#define TST_NEAR(a, b, tol) do { double _a = (double)(a), _b = (double)(b); tst_checks++; \
    if (!(fabs(_a - _b) <= (double)(tol))) { tst_failed++; fprintf(stderr, \
    "%s:%d: FAIL: %s ~ %s (%.9g vs %.9g, tol %.3g)\n", __FILE__, __LINE__, #a, #b, _a, _b, \
    (double)(tol)); } } while (0)
#define TST_RUN(fn) do { printf("  %s\n", #fn); fn(); } while (0)
#define TST_DONE() (printf("%d checks, %d failed\n", tst_checks, tst_failed), tst_failed ? 1 : 0)
#endif
