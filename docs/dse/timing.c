/* Standalone stereo-stage benchmark for the white paper. Build with the player
 * sources and PEQ_HOST for POSIX I/O. PEQ_ROOT is "" on a Q2 with the two WAVs. */
#include "peq.h"

enum { FRAMES = 1024 };

static struct timespec now(clockid_t clock) {
    struct timespec t;
    if (clock_gettime(clock, &t)) {
        perror("clock_gettime");
        exit(1);
    }
    return t;
}

static double seconds_since(clockid_t clock, struct timespec start) {
    struct timespec end = now(clock);
    return (long)(end.tv_sec - start.tv_sec) + (end.tv_nsec - start.tv_nsec) * 1e-9;
}

long long now_ns(void) {
    struct timespec t = now(CLOCK_MONOTONIC);
    return (long long)t.tv_sec * 1000000000 + t.tv_nsec;
}

static void measure(int rate) {
    stereo_dsp dsp;
    stereo_reset(&dsp, rate);
    dsp.room = room_prepare(room_key(rate, ROOM_CLASSIC));
    int settings = FEED_SURROUND | WIDTH_SMART | ((width_id(20) + 1) << WIDTH_SHIFT) |
                   (2 << DYNAMICS_SHIFT); /* Smart Width 150%, Dynamics High */
    float x[2 * FRAMES];
    unsigned seed = 1;
    int warmup = (rate + FRAMES - 1) / FRAMES;
    int blocks = (30 * rate + FRAMES - 1) / FRAMES;
    double cpu = 0, worst = 0, budget = (double)FRAMES / rate;
    int late = 0;
    for (int block = -warmup; block < blocks; ++block) {
        for (int i = 0; i < 2 * FRAMES; ++i) {
            seed = 1664525u * seed + 1013904223u;
            x[i] = (seed >> 8) * 0x1p-23f - 1;
        }
        struct timespec start_cpu = now(CLOCK_THREAD_CPUTIME_ID);
        struct timespec start = now(CLOCK_MONOTONIC);
        stereo_run(&dsp, x, FRAMES, settings);
        double elapsed = seconds_since(CLOCK_MONOTONIC, start);
        double used = seconds_since(CLOCK_THREAD_CPUTIME_ID, start_cpu);
        if (!dsp.room) {
            fprintf(stderr, "Room unavailable at %d Hz. Check WAV files and MSA support.\n", rate);
            exit(1);
        }
        if (block < 0) continue;
        cpu += used;
        if (elapsed > worst) worst = elapsed;
        if (elapsed > budget) ++late;
    }
    printf("%d,%d,%.3f,%.6f,%.6f,%.6f,%d\n", rate, blocks, 100 * cpu / (budget * blocks),
           1000 * budget, 1000 * worst, 1000 * (budget - worst), late);
    free(dsp.room);
}

int main(void) {
    const int rates[] = { 44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000 };
    puts("rate_hz,blocks,cpu_percent,budget_ms,max_wall_ms,min_spare_ms,over_budget");
    for (unsigned i = 0; i < sizeof rates / sizeof *rates; ++i) measure(rates[i]);
    return 0;
}
