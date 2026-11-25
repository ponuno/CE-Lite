/* Host unit tests for the unified performance report.
 *
 *   make -C platform/fnvload/tests run
 */
#include <stdio.h>
#include <string.h>

#include "perf_report.h"

static int s_failures;
static int s_checks;

#define CHECK(cond) do { \
    ++s_checks; \
    if (!(cond)) { \
        ++s_failures; \
        printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
    } \
} while (0)

static PerfFrameSample sample(float frame_ms)
{
    PerfFrameSample s;
    memset(&s, 0, sizeof s);
    s.frame_ms = frame_ms;
    s.update_ms = 2.0f;
    s.draw_ms = 3.0f;
    s.submit_ms = 2.0f;
    s.world_ms = 1.0f;
    s.actors_ms = 0.5f;
    s.hud_ms = 0.25f;
    s.characters = 6;
    s.char_verts = 9000;
    s.char_skinned = 3000;
    s.gpu_ms = 4.0f;
    s.gpu_proc_ms = 1.0f;
    s.physics_ms = 0.5f;
    s.ui_update_ms = 0.25f;
    s.ui_draw_ms = 0.75f;
    s.draws = 40;
    s.triangles = 50000;
    s.meshes = 60;
    s.culled = 20;
    s.state_changes = 12;
    s.state_changes_unsorted = 30;
    s.tev_updates = 10;
    s.tex_binds = 8;
    s.lod_transitions = 0;
    s.streaming_stalls = 0;
    s.command_buffer_pct = 9;
    return s;
}

static void test_profile_names(void)
{
    CHECK(strcmp(perf_profile_name(PERF_PROFILE_SAFE), "safe") == 0);
    CHECK(strcmp(perf_profile_name(PERF_PROFILE_BALANCED), "balanced") == 0);
    CHECK(strcmp(perf_profile_name(PERF_PROFILE_PERFORMANCE),
                 "performance") == 0);
    CHECK(strcmp(perf_profile_name(PERF_PROFILE_COUNT), "unknown") == 0);
    CHECK(perf_profile_parse("balanced") == PERF_PROFILE_BALANCED);
    CHECK(perf_profile_parse("BALANCED") == PERF_PROFILE_BALANCED);
    CHECK(perf_profile_parse("Performance") == PERF_PROFILE_PERFORMANCE);
    CHECK(perf_profile_parse("safe") == PERF_PROFILE_SAFE);
    CHECK(perf_profile_parse("turbo") == PERF_PROFILE_COUNT);
    CHECK(perf_profile_parse(NULL) == PERF_PROFILE_COUNT);
}

static void test_window_average(void)
{
    PerfReport r;
    perf_report_init(&r, "b1", "base1", "goodsprings", "new3ds", "804mhz",
                     PERF_PROFILE_BALANCED);
    CHECK(strcmp(r.build_id, "b1") == 0);
    CHECK(strcmp(r.baseline_id, "base1") == 0);
    CHECK(strcmp(r.region, "goodsprings") == 0);
    CHECK(strcmp(r.console, "new3ds") == 0);
    CHECK(strcmp(r.cpu_mode, "804mhz") == 0);
    CHECK(r.profile == PERF_PROFILE_BALANCED);

    PerfWindow w;
    CHECK(!perf_report_window(&r, &w));   /* nothing recorded yet */

    for (int i = 0; i < 10; ++i)
    {
        PerfFrameSample s = sample(20.0f);
        perf_report_frame(&r, &s);
    }
    CHECK(perf_report_window(&r, &w));
    CHECK(w.frames == 10);
    CHECK(w.avg_frame_ms > 19.9f && w.avg_frame_ms < 20.1f);
    CHECK(w.avg_fps > 49.9f && w.avg_fps < 50.1f);
    CHECK(w.worst_frame_ms > 19.9f && w.worst_frame_ms < 20.1f);
    CHECK(w.avg_draws > 39.9f && w.avg_draws < 40.1f);
    CHECK(w.avg_submit_ms > 1.9f && w.avg_submit_ms < 2.1f);
    CHECK(w.avg_world_ms > 0.9f && w.avg_world_ms < 1.1f);
    CHECK(w.avg_triangles > 49999.0f && w.avg_triangles < 50001.0f);
    CHECK(w.avg_state_changes > 11.9f && w.avg_state_changes < 12.1f);
    CHECK(w.command_buffer_pct == 9);
    CHECK(r.total_frames == 10);

    /* The window resets, the run totals do not. */
    CHECK(!perf_report_window(&r, &w));
    CHECK(r.total_frames == 10);
}

static void test_worst_and_low(void)
{
    PerfReport r;
    perf_report_init(&r, NULL, NULL, NULL, NULL, NULL, PERF_PROFILE_SAFE);
    /* 100 frames: 99 at 10 ms, one at 100 ms.  The 1% low must catch the
     * hitch instead of hiding it in the average. */
    for (int i = 0; i < 99; ++i)
    {
        PerfFrameSample s = sample(10.0f);
        perf_report_frame(&r, &s);
    }
    PerfFrameSample hitch = sample(100.0f);
    perf_report_frame(&r, &hitch);

    PerfWindow w;
    CHECK(perf_report_window(&r, &w));
    CHECK(w.frames == 100);
    CHECK(w.worst_frame_ms > 99.9f && w.worst_frame_ms < 100.1f);
    CHECK(w.fps_1pct_low > 9.9f && w.fps_1pct_low < 10.1f);
    CHECK(w.avg_frame_ms > 10.8f && w.avg_frame_ms < 11.0f);
    CHECK(w.avg_fps > 90.0f && w.avg_fps < 93.0f);
}

static void test_unknown_measurements(void)
{
    PerfReport r;
    perf_report_init(&r, NULL, NULL, NULL, NULL, NULL, PERF_PROFILE_SAFE);
    PerfFrameSample s = sample(16.0f);
    s.gpu_ms = -1.0f;
    s.submit_ms = -1.0f;
    s.physics_ms = -1.0f;
    s.command_buffer_pct = -1;
    perf_report_frame(&r, &s);
    PerfWindow w;
    CHECK(perf_report_window(&r, &w));
    CHECK(w.avg_gpu_ms == 0.0f);
    CHECK(w.avg_submit_ms == 0.0f);
    CHECK(w.avg_physics_ms == 0.0f);
    CHECK(w.command_buffer_pct == -1);
    /* A measured value still averages normally. */
    CHECK(w.avg_draw_ms > 2.9f && w.avg_draw_ms < 3.1f);
}

static void test_ring_wraps(void)
{
    PerfReport r;
    perf_report_init(&r, NULL, NULL, NULL, NULL, NULL, PERF_PROFILE_SAFE);
    for (int i = 0; i < PERF_REPORT_RING + 50; ++i)
    {
        PerfFrameSample s = sample(10.0f + (float)(i % 5));
        perf_report_frame(&r, &s);
    }
    PerfWindow w;
    CHECK(perf_report_window(&r, &w));
    CHECK(w.frames == PERF_REPORT_RING + 50);
    CHECK(w.worst_frame_ms > 13.9f && w.worst_frame_ms < 14.1f);
    CHECK(w.avg_frame_ms > 11.5f && w.avg_frame_ms < 12.5f);
}

static void test_memory_trend(void)
{
    PerfReport r;
    perf_report_init(&r, NULL, NULL, NULL, NULL, NULL, PERF_PROFILE_SAFE);
    PerfMemory m;
    memset(&m, 0, sizeof m);
    m.linear_free = 6u * 1024u * 1024u;
    m.linear_largest = 4u * 1024u * 1024u;
    m.vram_free = 1024u * 1024u;
    m.texture_vram = 2u * 1024u * 1024u;
    m.texture_linear = 512u * 1024u;
    m.vertex_bytes = 3u * 1024u * 1024u;
    m.index_bytes = 1024u * 1024u;
    m.heap_free = 40u * 1024u * 1024u;
    perf_report_memory(&r, &m);
    CHECK(r.memory_valid);
    CHECK(r.memory_first.linear_free == m.linear_free);

    m.linear_free -= 1024u * 1024u;
    m.linear_largest -= 512u * 1024u;
    perf_report_memory(&r, &m);
    CHECK(r.memory_last.linear_free == m.linear_free);
    CHECK(r.memory_first.linear_free == 6u * 1024u * 1024u);

    char buf[1024];
    int n = perf_report_format_summary(&r, buf, sizeof buf);
    CHECK(n > 0);
    CHECK(strstr(buf, "perf_summary:") == buf);
    CHECK(strstr(buf, "linear_free=6291456->5242880") != NULL);
    CHECK(strstr(buf, "delta=-1048576") != NULL);
    CHECK(strstr(buf, "linear_largest=3670016") != NULL);
}

static void test_format_line(void)
{
    PerfReport r;
    perf_report_init(&r, "build-42", "baseline-7", "goodsprings-centre",
                     "new3ds", "804mhz", PERF_PROFILE_BALANCED);
    PerfMemory m;
    memset(&m, 0, sizeof m);
    m.linear_free = 5u * 1024u * 1024u;
    m.linear_largest = 3u * 1024u * 1024u;
    m.vram_free = 100u * 1024u;
    perf_report_memory(&r, &m);
    for (int i = 0; i < 30; ++i)
    {
        PerfFrameSample s = sample(33.3f);
        perf_report_frame(&r, &s);
    }
    PerfWindow w;
    CHECK(perf_report_window(&r, &w));
    char buf[PERF_REPORT_LINE_MAX];
    int n = perf_report_format(&r, &w, buf, sizeof buf);
    CHECK(n > 0);
    CHECK((size_t)n == strlen(buf));
    CHECK(strstr(buf, "perf: build=build-42") == buf);
    CHECK(strstr(buf, "baseline=baseline-7") != NULL);
    CHECK(strstr(buf, "profile=balanced") != NULL);
    CHECK(strstr(buf, "region=goodsprings-centre") != NULL);
    CHECK(strstr(buf, "console=new3ds") != NULL);
    CHECK(strstr(buf, "cpu=804mhz") != NULL);
    CHECK(strstr(buf, "frames=30") != NULL);
    CHECK(strstr(buf, "fps=30.0") != NULL);
    CHECK(strstr(buf, "worst_ms=33.3") != NULL);
    CHECK(strstr(buf, "low1_fps=30.0") != NULL);
    CHECK(strstr(buf, "draws=40.0") != NULL);
    CHECK(strstr(buf, "cpu_submit_ms=2.00") != NULL);
    CHECK(strstr(buf, "cpu_world_ms=1.00") != NULL);
    CHECK(strstr(buf, "cpu_actors_ms=0.50") != NULL);
    CHECK(strstr(buf, "cpu_hud_ms=0.25") != NULL);
    CHECK(strstr(buf, "chars=6.0") != NULL);
    CHECK(strstr(buf, "char_verts=9000") != NULL);
    CHECK(strstr(buf, "char_skinned=3000") != NULL);
    CHECK(strstr(buf, "state_changes=12.0") != NULL);
    CHECK(strstr(buf, "state_changes_unsorted=30.0") != NULL);
    CHECK(strstr(buf, "linear_free=5242880") != NULL);
    CHECK(strstr(buf, "linear_largest=3145728") != NULL);
    CHECK(strstr(buf, "cmd_pct=9") != NULL);
    /* The line must fit the documented buffer with every field populated. */
    CHECK((size_t)n < PERF_REPORT_LINE_MAX);
}

static void test_format_truncation(void)
{
    PerfReport r;
    perf_report_init(&r, "b", "base", "region", "console", "cpu",
                     PERF_PROFILE_SAFE);
    PerfFrameSample s = sample(16.0f);
    perf_report_frame(&r, &s);
    PerfWindow w;
    CHECK(perf_report_window(&r, &w));
    char small[16];
    CHECK(perf_report_format(&r, &w, small, sizeof small) == 0);
    CHECK(small[0] == '\0');
    CHECK(perf_report_format(&r, &w, NULL, 0) == 0);
    CHECK(perf_report_format(NULL, &w, small, sizeof small) == 0);
}

static void test_identity_defaults(void)
{
    PerfReport r;
    perf_report_init(&r, NULL, NULL, NULL, NULL, NULL, PERF_PROFILE_COUNT);
    CHECK(r.build_id[0] == '\0');
    CHECK(r.profile == PERF_PROFILE_BALANCED);
    PerfFrameSample s = sample(16.0f);
    perf_report_frame(&r, &s);
    PerfWindow w;
    CHECK(perf_report_window(&r, &w));
    char buf[PERF_REPORT_LINE_MAX];
    CHECK(perf_report_format(&r, &w, buf, sizeof buf) > 0);
    CHECK(strstr(buf, "build=-") != NULL);
    CHECK(strstr(buf, "baseline=-") != NULL);
    CHECK(strstr(buf, "region=-") != NULL);
    CHECK(strstr(buf, "console=-") != NULL);
    CHECK(strstr(buf, "cpu=-") != NULL);
}

static void test_long_identity_truncates(void)
{
    char long_id[PERF_REPORT_ID_MAX * 2];
    memset(long_id, 'x', sizeof long_id - 1);
    long_id[sizeof long_id - 1] = '\0';
    PerfReport r;
    perf_report_init(&r, long_id, NULL, NULL, NULL, NULL, PERF_PROFILE_SAFE);
    CHECK(strlen(r.build_id) == PERF_REPORT_ID_MAX - 1);
}

/* The runtime logs this line through plat_vlog(), which used to truncate at
 * 512 bytes and cut the memory fields off the end.  A realistic line with
 * maximum-length identity fields must fit the 1024-byte runtime buffer. */
static void test_line_fits_runtime_buffer(void)
{
    char id[PERF_REPORT_ID_MAX];
    memset(id, 'i', sizeof id - 1);
    id[sizeof id - 1] = '\0';
    PerfReport r;
    perf_report_init(&r, id, id, id, id, id, PERF_PROFILE_PERFORMANCE);
    PerfMemory m;
    memset(&m, 0, sizeof m);
    m.linear_free = 4217472u;
    m.linear_largest = 0u;
    m.vram_free = 989312u;
    m.texture_vram = 4181216u;
    m.texture_linear = 1048576u;
    m.vertex_bytes = 2097152u;
    m.index_bytes = 524288u;
    m.heap_free = 16777216u;
    perf_report_memory(&r, &m);
    for (int i = 0; i < 40; ++i)
    {
        PerfFrameSample s = sample(55.08f);
        s.draws = 76;
        s.triangles = 94943;
        s.meshes = 166;
        s.culled = 90;
        s.state_changes = 215;
        s.state_changes_unsorted = 431;
        s.tev_updates = 41;
        s.tex_binds = 56;
        s.command_buffer_pct = 11;
        perf_report_frame(&r, &s);
    }
    PerfWindow w;
    CHECK(perf_report_window(&r, &w));
    /* The documented buffer, not a literal: the line has outgrown 1024. */
    char buf[PERF_REPORT_LINE_MAX];
    int n = perf_report_format(&r, &w, buf, sizeof buf);
    CHECK(n > 0);
    CHECK((size_t)n < sizeof buf);
    /* Every field group must survive to the end of the line. */
    CHECK(strstr(buf, "state_changes_unsorted=431.0") != NULL);
    CHECK(strstr(buf, "tex_linear=1048576") != NULL);
    CHECK(strstr(buf, "vbuf=2097152") != NULL);
    CHECK(strstr(buf, "ibuf=524288") != NULL);
    CHECK(strstr(buf, "heap_free=16777216") != NULL);
    CHECK(buf[n - 1] != '=');
}

int main(void)
{
    test_profile_names();
    test_window_average();
    test_worst_and_low();
    test_unknown_measurements();
    test_ring_wraps();
    test_memory_trend();
    test_format_line();
    test_format_truncation();
    test_identity_defaults();
    test_long_identity_truncates();
    test_line_fits_runtime_buffer();
    printf("%d checks, %d failed\n", s_checks, s_failures);
    return s_failures ? 1 : 0;
}
