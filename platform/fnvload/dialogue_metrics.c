/* Dialogue-stage measurements; see dialogue_metrics.h. */

#include <stdlib.h>
#include <string.h>

#include "dialogue_metrics.h"

static int cmp_float(const void* a, const void* b)
{
    float x = *(const float*)a;
    float y = *(const float*)b;
    return x < y ? -1 : (x > y ? 1 : 0);
}

static double percentile(const float* sorted, int count, double p)
{
    double pos;
    int index;
    if (count <= 0)
        return 0.0;
    pos = (double)(count - 1) * p;
    index = (int)pos;
    if (index < 0) index = 0;
    if (index >= count) index = count - 1;
    return sorted[index];
}

void dialogue_metrics_reset(DialogueMetrics* metrics)
{
    if (metrics)
        memset(metrics, 0, sizeof *metrics);
}

void dialogue_metrics_begin(DialogueMetrics* metrics, u32 now_ms)
{
    if (!metrics)
        return;
    dialogue_metrics_reset(metrics);
    metrics->active = true;
    metrics->open_ms = now_ms;
}

void dialogue_metrics_first_line(DialogueMetrics* metrics, u32 now_ms)
{
    if (metrics && metrics->active && metrics->first_line_ms == 0)
        metrics->first_line_ms = now_ms ? now_ms : 1;
}

void dialogue_metrics_hq(DialogueMetrics* metrics, u32 now_ms, u32 bytes,
                         u32 triangles, u32 steps)
{
    if (!metrics || !metrics->active)
        return;
    metrics->hq_ms = now_ms ? now_ms : 1;
    metrics->hq_bytes = bytes;
    metrics->hq_triangles = triangles;
    metrics->hq_steps = steps;
}

void dialogue_metrics_frame(DialogueMetrics* metrics, float frame_ms)
{
    if (!metrics || !metrics->active || frame_ms <= 0.0f)
        return;
    if (metrics->frames < DLG_METRICS_SAMPLES)
        metrics->samples[metrics->frames++] = frame_ms;
    else
        ++metrics->overflow;
}

bool dialogue_metrics_end(DialogueMetrics* metrics, u32 now_ms,
                          DialogueMetricsReport* report)
{
    float sorted[DLG_METRICS_SAMPLES];
    int count;
    double sum = 0.0;
    if (!report)
        return false;
    memset(report, 0, sizeof *report);
    if (!metrics || !metrics->active)
        return false;
    count = metrics->frames;
    if (count > 0)
    {
        memcpy(sorted, metrics->samples, (size_t)count * sizeof(float));
        qsort(sorted, (size_t)count, sizeof(float), cmp_float);
        for (int i = 0; i < count; ++i)
            sum += sorted[i];
        report->frames = count;
        report->avg_ms = sum / (double)count;
        report->p95_ms = percentile(sorted, count, 0.95);
        report->p99_ms = percentile(sorted, count, 0.99);
        report->worst_ms = sorted[count - 1];
    }
    report->open_ms = metrics->open_ms;
    report->first_line_ms = metrics->first_line_ms;
    report->hq_ms = metrics->hq_ms;
    report->total_ms = now_ms >= metrics->open_ms
                           ? now_ms - metrics->open_ms
                           : 0;
    report->hq_bytes = metrics->hq_bytes;
    report->hq_triangles = metrics->hq_triangles;
    report->hq_steps = metrics->hq_steps;
    metrics->active = false;
    return true;
}
