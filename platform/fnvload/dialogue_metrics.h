/* Dialogue-stage measurements (D6).
 *
 * The frame loop already reports whole-frame GPU/CPU numbers.  This module
 * records the parts that only exist while a conversation is open: time to the
 * first spoken line, time to the HQ body, and the dialogue frame-time
 * distribution.  It is deliberately platform-neutral and uses millisecond
 * timestamps supplied by the caller.
 */
#ifndef FNVLOAD_DIALOGUE_METRICS_H
#define FNVLOAD_DIALOGUE_METRICS_H

#include <stdbool.h>
#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define DLG_METRICS_SAMPLES 512

typedef struct DialogueMetricsReport
{
    int frames;
    double avg_ms;
    double p95_ms;
    double p99_ms;
    double worst_ms;
    u32 open_ms;
    u32 first_line_ms;      /* absolute ms, 0 = never shown */
    u32 hq_ms;              /* absolute ms, 0 = no HQ body */
    u32 total_ms;
    u32 hq_bytes;
    u32 hq_triangles;
    u32 hq_steps;
} DialogueMetricsReport;

typedef struct DialogueMetrics
{
    bool active;
    u32 open_ms;
    u32 first_line_ms;
    u32 hq_ms;
    u32 hq_bytes;
    u32 hq_triangles;
    u32 hq_steps;
    int frames;
    int overflow;
    float samples[DLG_METRICS_SAMPLES];
} DialogueMetrics;

void dialogue_metrics_reset(DialogueMetrics* metrics);
void dialogue_metrics_begin(DialogueMetrics* metrics, u32 now_ms);
void dialogue_metrics_first_line(DialogueMetrics* metrics, u32 now_ms);
void dialogue_metrics_hq(DialogueMetrics* metrics, u32 now_ms, u32 bytes,
                         u32 triangles, u32 steps);
void dialogue_metrics_frame(DialogueMetrics* metrics, float frame_ms);
/* Fills `report` and marks the session inactive.  Safe to call when no
 * session is active (returns false and zeroes the report). */
bool dialogue_metrics_end(DialogueMetrics* metrics, u32 now_ms,
                          DialogueMetricsReport* report);

#ifdef __cplusplus
}
#endif

#endif
