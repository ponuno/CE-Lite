/* Host tests for the dialogue-stage metrics. */
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "dialogue_metrics.h"

static int s_checks;
static int s_failures;

#define CHECK(cond) do { \
    ++s_checks; \
    if (!(cond)) { \
        ++s_failures; \
        printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
    } \
} while (0)

static void test_report(void)
{
    DialogueMetrics m;
    DialogueMetricsReport r;
    dialogue_metrics_reset(&m);
    CHECK(!dialogue_metrics_end(&m, 10, &r));
    dialogue_metrics_begin(&m, 100);
    CHECK(m.active);
    dialogue_metrics_frame(&m, 10.0f);
    dialogue_metrics_first_line(&m, 110);
    dialogue_metrics_frame(&m, 20.0f);
    dialogue_metrics_frame(&m, 30.0f);
    dialogue_metrics_hq(&m, 300, 1234, 567, 4);
    dialogue_metrics_frame(&m, 40.0f);
    CHECK(dialogue_metrics_end(&m, 500, &r));
    CHECK(!m.active);
    CHECK(r.frames == 4);
    CHECK(fabs(r.avg_ms - 25.0) < 0.001);
    CHECK(fabs(r.p95_ms - 30.0) < 0.001);
    CHECK(fabs(r.p99_ms - 30.0) < 0.001);
    CHECK(fabs(r.worst_ms - 40.0) < 0.001);
    CHECK(r.open_ms == 100);
    CHECK(r.first_line_ms == 110);
    CHECK(r.hq_ms == 300);
    CHECK(r.total_ms == 400);
    CHECK(r.hq_bytes == 1234);
    CHECK(r.hq_triangles == 567);
    CHECK(r.hq_steps == 4);

    /* A new session clears the previous values. */
    dialogue_metrics_begin(&m, 1000);
    CHECK(m.first_line_ms == 0 && m.hq_ms == 0 && m.frames == 0);
    dialogue_metrics_end(&m, 1000, &r);
    CHECK(r.frames == 0 && r.avg_ms == 0.0);
}

static void test_bounds(void)
{
    DialogueMetrics m;
    DialogueMetricsReport r;
    dialogue_metrics_begin(&m, 1);
    for (int i = 0; i < DLG_METRICS_SAMPLES + 7; ++i)
        dialogue_metrics_frame(&m, (float)(i + 1));
    CHECK(m.frames == DLG_METRICS_SAMPLES);
    CHECK(m.overflow == 7);
    dialogue_metrics_end(&m, 1000, &r);
    CHECK(r.frames == DLG_METRICS_SAMPLES);
    CHECK(r.worst_ms == (double)DLG_METRICS_SAMPLES);

    /* A zero timestamp is stored as a non-sentinel value. */
    dialogue_metrics_begin(&m, 0);
    dialogue_metrics_first_line(&m, 0);
    dialogue_metrics_hq(&m, 0, 1, 2, 3);
    CHECK(m.first_line_ms == 1);
    CHECK(m.hq_ms == 1);
}

int main(void)
{
    test_report();
    test_bounds();
    printf("test_dialogue_metrics: %d checks, %d failures\n", s_checks,
           s_failures);
    return s_failures ? 1 : 0;
}
