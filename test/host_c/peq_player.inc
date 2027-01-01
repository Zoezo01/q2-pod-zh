
#include <assert.h>
#include <fenv.h>
#include <malloc.h>
#include "peq.h"
int mp3_toc(const unsigned char *h, unsigned n, double t, double *frac, double *length);
unsigned id3_txxx(const unsigned char *f, unsigned n, char *out, unsigned cap);
int peq_open(af_instance *af);

/* Compare two renders frame for frame with delivery on the same sample.
 * peq_rooms.inc exercises the real asynchronous handover and lifetime. */
static int claimed;
void room_setup(stereo_dsp *d, int continuing) {}
struct surround *room_request(stereo_dsp *d, int wait) {
    int key = d->request;
    if (wait || claimed == key) return NULL;
    claimed = key;
    return room_prepare(key);
}
void room_cancel(stereo_dsp *d) { claimed = d->request = 0; }
void room_retire(struct surround *s) { free(s); }

char *peq_mpctx; /* the player's MPContext pointer; null: no codec to check */
double peq_pts = -1; /* written_audio_pts: seconds decoded */
int peq_next_flag;   /* the next and stop flags, up at a press's uninit */
int peq_length;      /* {media-info}'s whole seconds */
float peq_volume = 1; /* a software volume after the filter */
int sought;          /* mp3_filter's: this block is the first since a seek */
static unsigned clock_reads;
static long clock_skew; /* seconds added: a pause without waiting for one */
int __real_clock_gettime(clockid_t clock, struct timespec *t);
int __wrap_clock_gettime(clockid_t clock, struct timespec *t) {
    ++clock_reads;
    int result = __real_clock_gettime(clock, t);
    t->tv_sec += clock_skew;
    return result;
}
static int left = -1; /* calloc calls before one fails; -1: never */
static void *xf_ring, *xf_extra;  /* allocations still held by Crossfade */
static float *kernel;  /* the AirPlay tap's resampler kernel (RS_PHASES floats a tap, and one), a NaN at each end */
void *test_calloc(size_t n, size_t size) {
    if (!left--) return 0;
    if (size == sizeof(float) && n % 512 == 1 && !kernel) { /* a read past either end comes out as NaN */
        float *p = malloc((n + 2) * sizeof(float));
        if (!p) return p;
        p[0] = p[n + 1] = __builtin_nanf("");
        return kernel = memset(p + 1, 0, n * size);
    }
    void *p = malloc(n * size);
    if (p && n * size == 6u << 20) {
        assert(!xf_extra);
        if (xf_ring) xf_extra = p;
        else xf_ring = p;
    }
    return p ? memset(p, 0, n * size) : p;
}
void __real_free(void *p);
void __wrap_free(void *p) {
    if (p && p == xf_ring) xf_ring = 0;
    if (p && p == xf_extra) xf_extra = 0;
    if (p && p == kernel) p = kernel - 1, kernel = 0;
    __real_free(p);
}

static peq_preset active(double preamp, double gain) {
    peq_preset p;
    peq_default(&p);
    p.bypass = 0; p.preamp = preamp; p.count = 1;
    p.automatic = 2; /* a set preamp: these check the gain as saved */
    p.bands[0] = (peq_band){1, 0, 1000, gain, 1};
    assert(peq_save(PEQ_ACTIVE, &p, 1) == 1);
    return p;
}

static int negotiate(af_instance *af, af_data *in) { return af->control(af, 0x10000100, in); }
static int command_thread; /* gettid is getpid but there */
int hci_id(int number) { return command_thread && number == 4222; }

static void *mapped_file(const char *path, size_t size) {
    int fd = open(path, O_RDWR | O_CREAT, 0644);
    assert(fd >= 0 && !ftruncate(fd, size));
    void *p = mmap(0, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    assert(p != MAP_FAILED && !close(fd));
    return p;
}
/* The visualizer's tap (demo creates the file before the player maps it). */
static vis_tap *tap_view(void) {
    static vis_tap *t;
    if (!t) t = mapped_file(VIS_FILE, sizeof(vis_tap));
    return t;
}

/* One block through the filter equals the same block through the reference DSP, and is filtered. */
static void same(af_instance *af, peq_dsp *ref, int rate, int nch) {
    float a[1024], b[1024], in[1024];
    unsigned frames = 1024 / nch;
    for (int i = 0; i < 1024; ++i) a[i] = b[i] = in[i] = 0.5f * sinf(i * 0.05f);
    af_data d = {a, (int)(frames * nch * 4), rate, nch, 0x1d, 4};
    ++tap_view()->want; /* the visualizer is watching */
    assert(af->play(af, &d) == &d);
    peq_process(ref, b, frames);
    assert(!memcmp(a, b, sizeof(a)) && memcmp(a, in, sizeof(a)));
    /* The tap ends with what played: the first two channels, every rate / 44100th frame above 48 kHz. */
    vis_tap *t = tap_view();
    unsigned step = rate > 48000 ? (unsigned)rate / 44100 : 1, n = (frames + step - 1) / step;
    assert(t->rate == (unsigned)rate / step && t->stamp > 0);
    for (unsigned i = 0; i < n; ++i)
        for (int ch = 0; ch < 2; ++ch)
            assert(t->ring[(t->seq - n + i) % VIS_RING][ch] == a[i * step * nch + (ch && nch > 1)]);
}

/* Crossfade (peq_player.c crossfade): demo's flag, one filter instance per track. */
static volatile int *xfade_view(int ms) {
    static volatile int *f;
    if (!f) f = mapped_file(XFADE_FILE, sizeof *f);
    *f = ms;
    return f;
}
static af_instance *track(af_instance *af, int rate) {
    memset(af, 0, sizeof(*af));
    assert(peq_open(af) == 1);
    af_data in = {0, 0, rate, 2, 0x1d, 4};
    assert(negotiate(af, &in) == 1);
    return af;
}
/* One stereo block: channel 0 a ramp from *n (the track's frame count), channel 1 level. Returns
 * the frames put out, into out. */
static float scale = 1; /* keep frame numbers below the peak guard when mixing them */
static unsigned block(af_instance *af, float *out, unsigned frames, unsigned *n, float level, int rate) {
    for (unsigned i = 0; i < frames; ++i) out[2 * i] = (*n + i) / scale, out[2 * i + 1] = level / scale;
    *n += frames;
    peq_pts = (double)*n / rate;
    af_data d = {out, (int)(frames * 8), rate, 2, 0x1d, 4};
    assert(af->play(af, &d) == &d && d.audio == out && d.len % 8 == 0);
    for (int i = 0; i < d.len / 4; ++i) out[i] *= scale;
    return (unsigned)d.len / 8;
}

/* Crossfeed in hciplayer's chain with the EQ bypassed (peq_player.c play, feed_leave and feed_adopt): what plays is
 * crossfeed.c's filter on the same signal (crossfeed_check holds that to bs2b) at the level in the file; Mono Audio
 * slides it out; a gapless join carries its memory, and nothing else does; Crossfade comes after it. */
static volatile int *feed_file, *mono_file;
static xfeed_dsp feed_want; /* the filter the blocks should come from */
static void feed_signal(float *a, unsigned *n) { /* one block of 1024 frames from frame *n */
    for (unsigned i = 0; i < 1024; ++i, ++*n) a[2 * i] = 0.5f * sinf(0.01f * *n), a[2 * i + 1] = 0.25f * cosf(0.0137f * *n);
}
static unsigned feed_play(af_instance *af, float *a, unsigned n, int rate) { /* the frames put out */
    peq_pts = (double)n / rate;
    af_data d = {a, 1024 * 8, rate, 2, 0x1d, 4};
    assert(af->play(af, &d) == &d && d.audio == a && d.len % 8 == 0);
    return (unsigned)d.len / 8;
}
/* Mono and Swap move over five milliseconds. */
static float route_fraction(unsigned i, int rate) {
    unsigned frames = rate / 200;
    if (i + 1 >= frames) return 1;
    float t = 1 - (float)(frames - 1 - i) / frames;
    return t * (t * (3 - 2 * t));
}
static void feed_block(af_instance *af, unsigned *n, int rate, int level) {
    static float in[2048], want[2048], out[2048];
    feed_signal(in, n);
    memcpy(out, in, sizeof in);
    static int mono;
    int next = *mono_file, moving = next != mono;
    for (int i = 0; i < 1024; ++i) {
        float l = in[2*i], r = in[2*i+1];
        float value[] = {0, (l+r)*.5f, l, r};
        if (next) in[2*i] = in[2*i+1] = value[next];
        if (moving && i + 1 < rate / 200) {
            float t = route_fraction(i, rate);
            float a = mono ? value[mono] : l, b = mono ? value[mono] : r;
            in[2*i] = a + t*(in[2*i]-a);
            in[2*i+1] = b + t*(in[2*i+1]-b);
        }
    }
    mono = next;
    memcpy(want, in, sizeof in);
    xfeed_run(&feed_want, want, 1024, level, &(stereo_output){0});
    assert(feed_play(af, out, *n, rate) == 1024);
    /* Interpolating samples here and channel weights in the player can
     * round differently on x87. Keep settled blocks bit-exact. */
    if (moving) {
        for (int i = 0; i < 2048; ++i) assert(fabsf(out[i]-want[i]) < 2e-7f);
    } else assert(!memcmp(out, want, sizeof out));
    assert(!feed_want.on || memcmp(out, in, sizeof out)); /* a level is heard */
}
static void feed_end(af_instance *af, unsigned *n) { /* a track from rest, played to its end: 9 s on of 10 */
    clock_skew += 4; /* past any memory left before */
    xfeed_reset(&feed_want, 48000);
    track(af, 48000);
    *n = 9 * 48000;
    for (int i = 0; i < 4; ++i) feed_block(af, n, 48000, 2);
}
static void feed_next(int rate, int carried) { /* the next track: carries on, or starts from rest */
    af_instance b;
    unsigned n = 0;
    if (!carried) xfeed_reset(&feed_want, rate);
    track(&b, rate);
    for (int i = 0; i < 4; ++i) feed_block(&b, &n, rate, 2);
    b.uninit(&b);
}
#define FEED_MIX 60 /* blocks of the next track: the 1 s mix, and after it */
static void feed_mix(float *out, int filtered) { /* a crossfade of two tracks, each crossfed before it plays, or by the player */
    static float a[2048];
    af_instance af;
    unsigned n = 5 * 48000;
    clock_skew += 4;
    xfeed_reset(&feed_want, 48000);
    *feed_file = filtered ? 0 : 2;
    xfade_view(1000);
    track(&af, 48000);
    while (n < 10 * 48000) {
        feed_signal(a, &n);
        if (filtered) xfeed_run(&feed_want, a, 1024, 2, &(stereo_output){0});
        feed_play(&af, a, n, 48000);
    }
    af.uninit(&af);
    xfade_view(0);
    xfeed_reset(&feed_want, 48000); /* the old track's last samples are still in the held tail */
    track(&af, 48000);
    for (unsigned i = 0; i < FEED_MIX; ++i, out += 2048) {
        feed_signal(a, &n);
        if (filtered) xfeed_run(&feed_want, a, 1024, 2, &(stereo_output){0});
        assert(feed_play(&af, a, (i + 1) * 1024, 48000) == 1024);
        memcpy(out, a, sizeof a);
    }
    af.uninit(&af);
}
static void feed_check(void) {
    static float mono[2048], as[2048], mix[2][FEED_MIX * 2048];
    af_instance a, p;
    unsigned n = 0;
    unlink(PEQ_ACTIVE); /* the EQ bypassed: the filter runs for Crossfeed alone */
    xfade_view(0);
    mono_file = mapped_file(MONO_FILE, sizeof(int));
    feed_file = mapped_file(CROSSFEED_FILE, sizeof(int));
    *mono_file = *feed_file = 0;
    /* the watch is shared by every instance: a second's audio maps the file, then all read it alike */
    peq_length = 1000;
    xfeed_reset(&feed_want, 48000);
    track(&a, 48000);
    for (int i = 0; i < 60; ++i) feed_block(&a, &n, 48000, 0);
    /* Low, Medium, High, then Mono Audio (the mono mean, once it has slid out), and Off */
    for (int level = 1; level < 4; ++level) {
        *feed_file = level;
        for (int i = 0; i < 3; ++i) feed_block(&a, &n, 48000, level);
    }
    *mono_file = 1;
    for (int i = 0; i < 4; ++i) feed_block(&a, &n, 48000, 0);
    assert(!feed_want.on);
    /* Mean to left only, then right only. Check the slide and settled block. */
    for (int mode = 2; mode <= 3; ++mode) {
        *mono_file = mode;
        feed_block(&a, &n, 48000, 0);
        feed_block(&a, &n, 48000, 0);
    }
    *mono_file = 1;
    feed_block(&a, &n, 48000, 0);
    *mono_file = 0;
    feed_block(&a, &n, 48000, 3);
    *feed_file = 0;
    for (int i = 0; i < 3; ++i) feed_block(&a, &n, 48000, 0);
    a.uninit(&a);

    /* Surround's room is kept for a gapless next track (feed_leave). A track that comes after a pause (clock_skew)
     * takes no carry and frees the room (feed_adopt): five rounds leave no more heap than two, and the new track
     * starts from silence, not from the tail of the last. */
    peq_length = 10;
    *feed_file = FEED_SURROUND;
    size_t heap[5];
    for (int round = 0; round < 5; ++round) {
        float x[2048], quiet[2048] = {0};
        track(&a, 48000);
        n = 9 * 48000; /* 9 s on of 10: the track ends within the carry's reach */
        for (int i = 0; i < 4; ++i) {
            feed_signal(x, &n);
            feed_play(&a, x, n, 48000);
        }
        assert(((player_state *)a.setup)->stereo.room); /* the room is on: a stale carry would have kept it */
        a.uninit(&a);
        clock_skew += 4;
        track(&a, 48000);
        feed_play(&a, quiet, 0, 48000);
        for (int i = 0; i < 2048; ++i) assert(quiet[i] == 0);
        a.uninit(&a);
        heap[round] = mallinfo2().uordblks;
    }
    assert(heap[4] == heap[1]);
    *feed_file = 2;
    *feed_file = 2;
    peq_length = 10;
    feed_end(&a, &n); /* a gapless join, the next instance negotiated with the last gone */
    a.uninit(&a);
    feed_next(48000, 1);
    feed_end(&a, &n); /* a seek to the start: the same instance, negotiated again, and again before it plays */
    af_data in = {0, 0, 48000, 2, 0x1d, 4};
    assert(negotiate(&a, &in) == 1 && negotiate(&a, &in) == 1);
    xfeed_reset(&feed_want, 48000);
    n = 0;
    feed_block(&a, &n, 48000, 2);
    a.uninit(&a);
    feed_end(&a, &n); /* Next pressed in the last two seconds is still a skip */
    peq_next_flag = 1;
    a.uninit(&a);
    peq_next_flag = 0;
    feed_next(48000, 0);
    feed_end(&a, &n); /* a pause: 3 s */
    a.uninit(&a);
    clock_skew += 4;
    feed_next(48000, 0);
    feed_end(&a, &n); /* another rate */
    a.uninit(&a);
    feed_next(44100, 0);
    feed_end(&a, &n); /* a track passed through in between, its instance still there */
    a.uninit(&a);
    track(&p, 7999);
    af_data d = {mono, sizeof mono, 7999, 2, 0x1d, 4};
    assert(p.play(&p, &d) == &d);
    feed_next(48000, 0);
    p.uninit(&p);
    feed_end(&a, &n); /* a mono track in between, untouched, to its end */
    a.uninit(&a);
    memset(&p, 0, sizeof p);
    in = (af_data){0, 0, 48000, 1, 0x1d, 4};
    assert(peq_open(&p) == 1 && negotiate(&p, &in) == 1);
    for (int i = 0; i < 4; ++i) {
        feed_signal(mono, &(unsigned){0});
        memcpy(as, mono, sizeof mono);
        d = (af_data){mono, 1024 * 4, 48000, 1, 0x1d, 4};
        assert(p.play(&p, &d) == &d && !memcmp(mono, as, sizeof mono));
    }
    p.uninit(&p);
    feed_next(48000, 0);
    feed_mix(mix[0], 1); /* Crossfade mixes what Crossfeed made of each track: the mix is not crossfed again */
    feed_mix(mix[1], 0);
    assert(!memcmp(mix[0], mix[1], sizeof mix[0]));
    *feed_file = 2; /* seek back into the track, then skip */
    feed_end(&a, &n);
    n = 48000;
    xfeed_reset(&feed_want, 48000);
    sought = 1;
    feed_block(&a, &n, 48000, 2);
    sought = 0;
    a.uninit(&a);
    feed_next(48000, 0);
    *feed_file = clock_skew = 0;
    puts("PEQ crossfeed: each level's filter, Mono Audio, only a gapless join carries it, Crossfade after it");
}

/* Frequencies above the room band pass through at full rate, aligned
 * with the direct sound, even across a partial block at a gapless join. */
static void high_room(int base, int factor, int delay, int setting) {
    int rate = base * factor;
    delay += 1280 * factor + 128; /* analysis and full-rate limiter lookahead */
    double w = 2 * M_PI * 30000 / rate;
    /* Room Off applies the same direct gain across the entire native bandwidth. */
    double gain = room_id(setting) == ROOM_DIRECT ? .5012 : 1;
    af_instance af;
    *feed_file = 0;
    track(&af, rate);
    static float a[2 * 4096];
    static const int sizes[] = {4096, 1, 137, 1920, 4095};
    int joined = 0;
    for (int at = 0, b = 0; at < rate + 8192; ++b) {
        int n = sizes[b % 5];
        for (int i = 0; i < n; ++i) {
            a[2 * i] = 0;
            a[2 * i + 1] = 0.125f * sin(w * (at + i));
        }
        if (b == 1) {
            *feed_file = setting;
            a[0] = NAN, a[1] = INFINITY;
        }
        peq_length = joined ? 100 : 1;
        peq_pts = (double)(at + n - joined) / rate;
        af_data d = {a, n * 8, rate, 2, 0x1d, 4};
        assert(af.play(&af, &d) == &d && d.audio == a && d.len == n * 8 && d.rate == rate);
        if (b == 1) assert(isfinite(a[0]) && isfinite(a[1]));
        for (int i = 0; i < n; ++i) {
            if (at + i < rate) continue;
            assert(fabs(a[2 * i]) < 1e-6);
            assert(fabs(a[2 * i + 1] - gain * .125 * sin(w * (at + i - delay))) < 1e-6);
        }
        at += n;
        if (!joined && at >= rate) { /* carry the partial block and both filter phases */
            af.uninit(&af);
            track(&af, rate);
            joined = at;
        }
    }
    memset(a, 0, sizeof a);
    sought = 1;
    feed_play(&af, a, 10 * rate, rate); /* a seek also clears the delay and filter history */
    sought = 0;
    for (int i = 0; i < 2048; ++i) assert(a[i] == 0);
    stereo_dsp *d = &((player_state *)af.setup)->stereo;
    assert(d->room && !d->feed.on);
    *feed_file = 2;
    for (int i = 0; i < rate / 50; i += 1024)
        feed_play(&af, a, 10 * rate + i + 1024, rate);
    assert(!d->room && d->feed.on);
    af.uninit(&af);
}

/* Play each speaker through a gapless join in a partial partition and
 * compare with an unbroken render. Also check EQ then plain 50% width. */
static void room_check(int rate, int id) {
    static float want[2 * 16384], a[2 * 4096];
    static const unsigned sizes[] = {1152, 1, 1360, 1488, 4096};
    int setting = FEED_SURROUND | (id << ROOM_SHIFT);
    high_room(rate, 2, rate == 44100 ? 230 : 152, setting);
    high_room(rate, 4, rate == 44100 ? 496 : 340, setting);
    high_room(rate, 8, rate == 44100 ? 1012 : 700, setting);
    for (int side = 0; side < 3; ++side) {
        af_instance af;
        stereo_dsp ref;
        stereo_reset(&ref, rate);
        memset(want, 0, sizeof want);
        if (side == 2) {
            active(-6.0206, 0);
            want[0] = .375f;
            want[1] = .125f;
        } else
            want[side] = 1;
        stereo_run(&ref, want, 16384, setting);
        assert(ref.room && fabsf(want[2 * (rate == 44100 ? 1427 : 1428) + (side == 1)]) > .01f);
        free(ref.room);
        *feed_file = setting | (side == 2 ? 1 << WIDTH_SHIFT : 0);
        track(&af, rate);
        for (unsigned at = 0, b = 0; at < 16384; ++b) {
            unsigned n = sizes[b % 5];
            if (n > 16384 - at) n = 16384 - at;
            memset(a, 0, n * 8);
            if (!at) a[side == 1] = 1;
            peq_length = at ? 100 : 10;
            peq_pts = at ? (double)(at + n - sizes[0]) / rate : 10;
            af_data d = {a, (int)(8 * n), rate, 2, 0x1d, 4};
            assert(af.play(&af, &d) == &d && d.audio == a && d.len == (int)(8 * n));
            for (unsigned i = 0; i < 2 * n; ++i) assert(fabsf(a[i] - want[2 * at + i]) < 1e-6f);
            if (!at) {
                af.uninit(&af);
                track(&af, rate);
            }
            at += n;
        }
        af.uninit(&af);
    }
    unlink(PEQ_ACTIVE);
}
/* Turned on and off while a song plays, each effect blends over 20 ms in both ears with what plays without it, across
 * blocks shorter than that. Repeat after a seek. The room's own delay,
 * soft start and handover are exercised in peq_rooms.inc. */
static void switch_block(af_instance *af, float *a, unsigned end, int effect) {
    *feed_file = effect;
    peq_pts = end / 48000.0;
    af_data d = {a, 512 * 8, 48000, 2, 0x1d, 4};
    assert(af->play(af, &d) == &d && d.audio == a && d.len == 512 * 8);
}
static void switch_check(int effect) {
    static float in[12][1024], wet[12][1024];
    af_instance af;
    float mix = 0, out[2048] = {0};
    peq_length = 100;
    track(&af, 48000);
    for (unsigned b = 0; b < 12; ++b) {
        for (int i = 0; i < 1024; ++i) in[b][i] = wet[b][i] = 0.4f * sinf((b * 1024 + i) * (i % 2 ? 0.0137f : 0.01f));
        switch_block(&af, wet[b], (b + 1) * 512, effect >> DYNAMICS_SHIFT ? 0 : effect);
    }
    af.uninit(&af);
    track(&af, 48000);
    switch_block(&af, out, 512, 0);
    memcpy(out + 1024, in[0], sizeof in[0]); /* the slide must leave the next 512 frames untouched */
    for (unsigned n = 0; n < 24; ++n) {
        unsigned b = n % 12;
        memcpy(out, in[b], sizeof in[b]);
        sought = n == 11;
        switch_block(&af, out, n / 12 * 48000 + (b + 2) * 512, b < 6 ? effect : 0);
        assert(!memcmp(out + 1024, in[0], sizeof in[0]));
        for (int i = 0; i < 1024; ++i) {
            if (i % 2 == 0) mix = fminf(1, fmaxf(0, mix + (b < 6 ? 1 : -1) / 960.0f));
            /* At plain 150% the matrix and its 1/6 makeup gain each ramp linearly. */
            float boost = effect == (11 << WIDTH_SHIFT) ? 1.0f / 6 : 0;
            float y = in[b][i] + (wet[b][i] / (1 + boost) - in[b][i]) * mix;
            assert(fabsf(out[i] - y * (1 + boost * mix)) < 1e-5f);
        }
    }
    af.uninit(&af);
}
enum { WIDE = 11 << WIDTH_SHIFT, SMART = WIDTH_SMART | WIDE, DYNAMICS_HIGH = 2 << DYNAMICS_SHIFT };

/* The extra side at 150%, against the filter's difference equation in double. */
static void smart_check(int rate) {
    stereo_dsp d;
    float in[2048], a[2048], b[2048];
    double g = M_PI * 166 / rate, k = (sqrt(3) - sqrt(2)) * g;
    double a0 = 1 + sqrt(2) * g + g * g, a1 = 2 * (g * g - 1), a2 = 1 - sqrt(2) * g + g * g;
    double x1 = 0, x2 = 0, y1 = 0, y2 = 0;
    /* Orthogonal centre and side with correlation 33/65. Every 5 ms
     * measurement has the same edge limit and no pan correction. */
    for (int i = 0; i < 1024; ++i) {
        float m = i & 1 ? .21875f : -.21875f, side = i & 2 ? .125f : -.125f;
        in[2*i] = m + side, in[2*i+1] = m - side;
    }
    memcpy(a, in, sizeof a);
    stereo_reset(&d, rate);
    stereo_run(&d, a, 1024, SMART);
    double spread = 0, room = 33.0 / 65 - .25, limit = 2 * room * (1 + 1.25 * room);
    for (int i = 0; i < 2048; i += 2) {
        if (i / 2 + 1 >= rate / 200) spread += (limit - spread) * 40 / rate;
        double side = spread * (in[i] - (double)in[i + 1]) / 2;
        double extra = ((0.5 + k) * side - x1 + (0.5 - k) * x2 - a1 * y1 - a2 * y2) / a0;
        x2 = x1, x1 = side, y2 = y1, y1 = extra;
        assert(fabs(a[i] - in[i] - extra) < 1e-6);
        assert(fabs(a[i] - in[i] + (a[i + 1] - in[i + 1])) < 1e-7);
    }
    memcpy(b, in, sizeof b);
    stereo_reset(&d, rate);
    stereo_run(&d, b, 1, SMART);
    stereo_run(&d, b + 2, 137, SMART);
    stereo_run(&d, b + 276, 886, SMART);
    for (int i = 0; i < 2048; ++i) assert(fabsf(a[i] - b[i]) < 1e-7f); /* x87 keeps more bits within a read */
    /* A bad sample in the middle of a read plays as silence and leaves nothing behind. */
    float bad[] = {NAN, INFINITY, -1e30f};
    for (int i = 0; i < 3; ++i) {
        memcpy(a, in, sizeof a);
        memcpy(b, in, sizeof b);
        a[1000] = bad[i], b[1000] = 0;
        stereo_reset(&d, rate);
        stereo_run(&d, a, 1024, SMART);
        stereo_reset(&d, rate);
        stereo_run(&d, b, 1024, SMART);
        for (int j = 0; j < 2048; ++j) assert(fabsf(a[j] - b[j]) < 1e-7f);
    }
    /* Measure the side over complete cycles after settling.
     * The wider 4/7 image still accepts 115% and 130% in full.
     * At 150% the side gain eases down before the edge. */
    int steps[] = {20, 20, 13, 16, 20};
    double gains[] = {1.496, 1, 1.15, 1.30, 1.340};
    for (int k = 0; k < 5; ++k) {
        int hz = k == 1 ? 60 : 1000;
        int mode = WIDTH_SMART | ((width_id(steps[k]) + 1) << WIDTH_SHIFT);
        double sum = 0;
        stereo_reset(&d, rate);
        for (int i = 0; i < rate / 2; ++i) {
            double t = 2 * M_PI * i / rate;
            float mid = (k < 2 ? .25 : .21875) * cos(400 * t), side = .125 * sin(hz * t);
            a[0] = mid + side, a[1] = mid - side;
            stereo_run(&d, a, 1, mode);
            assert(fabsf(a[0] + a[1] - 2 * mid) < 1e-6f);
            if (i >= 4 * rate / 10) sum += (a[0]-a[1]) * (a[0]-a[1]);
        }
        double gain = sqrt(2 * sum / (rate / 10)) / .25;
        assert(fabs(gain - gains[k]) < (k == 1 ? 0.012 : 0.001));
    }
    /* At the room default of 115%, a full-scale hit in either ear must leave
     * the following centre intact even when the backing is already widening. */
    int normal = WIDTH_SMART | ((width_id(13) + 1) << WIDTH_SHIFT);
    for (int ear = 0; ear < 2; ++ear) {
        stereo_reset(&d, rate);
        for (int i = 0; i < rate / 5; i += 1024) {
            memcpy(a, in, sizeof a);
            stereo_run(&d, a, 1024, normal);
        }
        assert(fabsf(a[2046] - a[2047]) > .27f);
        stereo_dsp gap = d;
        a[ear] = 1, a[!ear] = 0;
        for (int i = 2; i < 2048; ++i) a[i] = .125f;
        stereo_run(&d, a, 1024, normal);
        assert(a[ear] == 1 && a[!ear] == 0 && !d.feed.peak);
        for (int i = 2; i < 2048; i += 2) assert(fabsf(a[i] + a[i + 1] - .25f) < 1e-6f);
        /* Only a full 5 ms of silence forgets the backing, even across reads.
         * A hard pan then adds nothing to the other ear's existing shelf tail. */
        for (int i = 0; i < rate / 200; ++i) {
            assert(gap.history.spread > .9f);
            a[0] = a[1] = 0;
            stereo_run(&gap, a, 1, normal);
        }
        stereo_dsp tail = gap;
        for (int n = 0; n < rate / 50; n += 1024) {
            memset(b, 0, sizeof b);
            for (int i = 0; i < 2048; i += 2) a[i + ear] = in[i], a[i + !ear] = 0;
            stereo_run(&gap, a, 1024, normal);
            stereo_run(&tail, b, 1024, normal);
            for (int i = 0; i < 2048; i += 2) assert(fabsf(a[i + !ear] - b[i + !ear]) < 1e-7f);
        }
    }
    /* A single source stays put, including hard pans and reversed polarity. */
    for (int pan = -2; pan <= 2; ++pan) {
        stereo_reset(&d, rate);
        for (int i = 0; i < rate / 4; ++i) {
            float l = .5f * sinf(.08f * i), r = pan * .5f * l;
            a[0] = l, a[1] = r;
            stereo_run(&d, a, 1, SMART);
            assert(a[0] == l && a[1] == r);
        }
    }
    /* A preset change through 100% blends the two outputs without a level bump.
     * 80% and 125% have the same cut and opposite mixes. */
    for (int equal = 0; equal <= 1; ++equal) {
        int from = equal ? 6 : 0, to = equal ? 15 : 20, n = rate / 50;
        float start = equal ? 0.1f : 0.25f, end = equal ? 0.1f : 1.0f / 6;
        stereo_reset(&d, rate);
        a[0] = 1, a[1] = 0;
        stereo_run(&d, a, 1, (width_id(from) + 1) << WIDTH_SHIFT);
        float own = 1 - start, cross = start;
        /* Go there and back, then repeat with a change of direction halfway out. */
        for (int leg = 0; leg < 4; ++leg) {
            int target = leg % 2 ? from : to, frames = leg == 2 ? n / 2 : n;
            float left = own, right = cross, mix = leg % 2 ? start : -end;
            for (int i = 1; i <= frames; ++i) {
                float t = (float)i / n;
                a[0] = 1, a[1] = 0;
                stereo_run(&d, a, 1, (width_id(target) + 1) << WIDTH_SHIFT);
                own = left * (1 - t) + (1 - fabsf(mix)) * t;
                cross = right * (1 - t) + mix * t;
                float gain = 1 - fminf(0, cross);
                assert(fabsf(a[0] - own * gain) < 1e-6f && a[0] <= 1);
                assert(fabsf(a[1] - cross * gain) < 1e-6f);
            }
        }
    }
    /* Both ears get the same brief lift. Steady levels settle back to unity. */
    for (int level = 1; level <= 2; ++level) {
        stereo_reset(&d, rate);
        for (int n = 0; n < rate / 16; n += 1024) {
            for (int i = 0; i < 2048; i += 2) a[i] = 0.25f, a[i + 1] = -0.125f;
            stereo_run(&d, a, 1024, level << DYNAMICS_SHIFT);
            if (!n) assert(fabsf(a[0] - (0.25f + level * 0.05f)) < 0.001f);
            for (int i = 0; i < 2048; i += 2) assert(a[i] == -2 * a[i + 1]);
        }
        assert(a[2046] == 0.25f);
    }
}
static void dynamics_check(int rate) {
    int n = rate / 50; /* 20 ms */
    float a[2 * 7680], b[2 * 7680];
    stereo_dsp d, split;
    for (int level = 1; level <= 2; ++level) {
        int setting = level << DYNAMICS_SHIFT;
        stereo_reset(&d, rate);
        split = d;
        /* After a quiet lead-in, a roll of 3 ms hits 60 ms apart, the softer ones on the right.
         * Each should stand out on its own, even across a read ending on its first frame. */
        for (int block = -10; block < 36; ++block) {
            int ear = block / 3 & 1, start = block >= 0 && block % 3 == 0;
            float hit = ear ? 0.35f : 0.5f;
            for (int i = 0; i < n; ++i) {
                float v = start && i < 3 * rate / 1000 ? hit : 0.08f;
                a[2 * i + ear] = v;
                a[2 * i + !ear] = -0.5f * v;
            }
            memcpy(b, a, n * 2 * sizeof(float));
            stereo_run(&d, a, n, setting);
            stereo_run(&split, b, 1, setting);
            stereo_run(&split, b + 2, n - 1, setting);
            assert(!memcmp(a, b, n * 2 * sizeof(float)));
            if (start) assert(a[ear] > hit * (1 + level * 0.17f) && a[ear] == -2 * a[!ear]);
            if (block >= 0 && block % 3 == 2) assert(a[2 * (n - 1) + ear] == 0.08f);
        }
        for (int loud = 0; loud <= 1; ++loud) {
            stereo_reset(&d, rate);
            for (int i = 0; i < 2 * n; ++i) b[i] = loud ? 0.8f : 0.1f;
            for (int block = 0; block < 10; ++block) {
                memcpy(a, b, n * 2 * sizeof(float));
                stereo_run(&d, a, n, setting);
            }
            if (loud) { /* A hit less than 25% above a loud passage. */
                a[0] = 0.98f, a[1] = -0.49f;
                stereo_run(&d, a, 1, setting);
                assert(a[0] > 0.99f && a[0] <= 1 && a[0] == -2 * a[1]);
            }
            /* A 3 ms hit at or above full scale mustn't lift the sound after it. */
            for (int over = 0; over <= 1; ++over) {
                for (int i = 0; i < 3 * rate / 1000; ++i)
                    b[2 * i] = over ? 1.25f : 1.0f, b[2 * i + 1] = -b[2 * i] / 2;
                memcpy(a, b, n * 2 * sizeof(float));
                stereo_run(&d, a, n, setting);
                assert(!memcmp(a, b, n * 2 * sizeof(float)));
            }
        }
        /* A sustained bass note mustn't retrigger the lift at every peak, even with overtones
         * that make each peak stand out. */
        for (int overtones = 0; overtones <= 1; ++overtones) {
            stereo_reset(&d, rate);
            for (int k = 0; k < 16; ++k) {
                for (int i = 0; i < n; ++i) {
                    double t = 2 * M_PI * (k * n + i) / rate, v = overtones ? 0 : 0.98 * sin(20 * t);
                    for (int m = 1; overtones && m <= 8; ++m) v += 0.3 * cos(45 * m * t) / m;
                    a[2 * i] = a[2 * i + 1] = v;
                }
                memcpy(b, a, n * 2 * sizeof(float));
                stereo_run(&d, a, n, setting);
                if (k >= 8) assert(!memcmp(a, b, n * 2 * sizeof(float)));
            }
        }
    }
}
/* Turned on mid-song, Dynamics doesn't take what already plays for a hit. 60 ms on, a real one gets its lift. */
static void dynamics_on_check(int rate) {
    int n = rate / 50; /* 20 ms */
    float a[2 * 7680], b[2 * 7680];
    for (int smart = 0; smart <= SMART; smart += SMART) {
        stereo_dsp d, ref;
        stereo_reset(&d, rate);
        stereo_reset(&ref, rate);
        for (int block = 0; block < 7; ++block) {
            for (int i = 0; i < 2 * n; ++i) a[i] = 0.3f * sinf((block * n + i / 2) * (i % 2 ? 2700.0f : 700.0f) / rate);
            if (block == 6) a[0] = a[1] = 0.7f;
            memcpy(b, a, n * 2 * sizeof(float));
            stereo_run(&d, a, n, smart | (block < 3 ? 0 : DYNAMICS_HIGH));
            stereo_run(&ref, b, n, smart);
            for (int i = 0; block < 6 && i < 2 * n; ++i) assert(fabsf(a[i] - b[i]) < 1e-6f);
        }
        assert(fmaxf(a[0], a[1]) > 0.9f && fmaxf(a[0], a[1]) <= 1);
    }
}
/* Independent centre and side above the bass cut. A DC centre would leave
 * only the side in the part of the signal Smart Width measures. */
static void backing(float *a, int frames, float mid, float side) {
    for (int i = 0; i < frames; ++i) {
        float m = i & 2 ? mid : -mid, s = i & 1 ? side : -side;
        a[2*i] = m + s;
        a[2*i+1] = m - s;
    }
}
/* The first peak gets the larger of the two lifts, in the same L/R ratio as Smart Width.
 * Check each pan both ways, from 105% to 150%, before the headphone effect or limiter can help. */
static void shared_check(int rate) {
    stereo_dsp d, split;
    float input[][2] = {{0.4f, 0.4f}, {0.4f, 0}, {0, 0.4f}, {-0.4f, 0.4f}, {0.4f, -0.4f}, {0.75f, -0.1f}};
    for (int step = 11; step <= 20; ++step) {
        int smart = WIDTH_SMART | ((width_id(step) + 1) << WIDTH_SHIFT);
        for (int level = 1; level <= 2; ++level) {
            int dyn = level << DYNAMICS_SHIFT;
            for (unsigned i = 0; i < sizeof input / sizeof *input; ++i) {
                float hit[2], wide[2], both[2];
                memcpy(hit, input[i], sizeof hit);
                memcpy(wide, hit, sizeof hit);
                memcpy(both, hit, sizeof hit);
                stereo_reset(&d, rate);
                stereo_run(&d, hit, 1, dyn);
                stereo_reset(&d, rate);
                stereo_run(&d, wide, 1, smart);
                stereo_reset(&d, rate);
                stereo_run(&d, both, 1, smart | dyn);
                float wanted = fmaxf(fabsf(hit[0]), fabsf(hit[1]));
                float top = fmaxf(fabsf(wide[0]), fabsf(wide[1]));
                float gain = fmaxf(1, wanted / top);
                for (int j = 0; j < 2; ++j) assert(fabsf(both[j] - gain * wide[j]) < 2e-6f);
            }
        }
    }
    /* A hard left attack at 120%, Low. Its quieter centre samples mustn't get the full
     * lift between peaks. A read ending at the first peak makes no difference. */
    int mode = WIDTH_SMART | ((width_id(14) + 1) << WIDTH_SHIFT) | (1 << DYNAMICS_SHIFT);
    float a[512] = {0.5f, 0}, b[512];
    for (int i = 2; i < 512; ++i) a[i] = 0.125f;
    memcpy(b, a, sizeof a);
    stereo_reset(&d, rate);
    split = d;
    stereo_run(&d, a, 256, mode);
    stereo_run(&split, b, 1, mode);
    stereo_run(&split, b + 2, 255, mode);
    for (int i = 0; i < 512; ++i) assert(fabsf(a[i] - b[i]) < 2e-6f);
    assert(fabsf(a[0] - 0.6f) < 2e-6f);
    assert(fabsf(a[2] + a[3] - (a[0] + a[1]) / 2) < 2e-6f);
    /* Once the hit ends, a softer centred hit gets its own full lift. */
    for (int i = 0; i < rate / 8; i += 256) {
        memset(a, 0, sizeof a);
        stereo_run(&d, a, 256, mode);
    }
    a[0] = a[1] = 0.25f;
    stereo_run(&d, a, 1, mode);
    assert(fabsf(a[0] - 0.3f) < 2e-6f && a[0] == a[1]);
    /* Let the detector find a narrow backing first. A cold detector wouldn't
     * widen the hit and there would be no shared gain to release on the slide. */
    stereo_reset(&d, rate);
    stereo_reset(&split, rate);
    for (int i = 0; i < rate / 5; i += 256) {
        backing(a, 256, .04f, .02f);
        memcpy(b, a, sizeof a);
        stereo_run(&d, a, 256, SMART | DYNAMICS_HIGH);
        stereo_run(&split, b, 256, DYNAMICS_HIGH);
    }
    a[0] = b[0] = 0.5f;
    a[1] = b[1] = -0.5f;
    stereo_run(&d, a, 1, SMART | DYNAMICS_HIGH);
    stereo_run(&split, b, 1, DYNAMICS_HIGH);
    assert(a[0] > b[0]);
    int fade = rate / 50;
    float last = 0;
    for (int i = 0; i <= fade; ++i) {
        a[0] = a[1] = b[0] = b[1] = 0.375f;
        stereo_run(&d, a, 1, DYNAMICS_HIGH);
        stereo_run(&split, b, 1, DYNAMICS_HIGH);
        float sum = a[0] + a[1];
        if (!i) assert(sum < b[0] + b[1]);
        else assert(fabsf(sum - last) < 0.01f);
        if (i >= fade - 1) assert(a[0] == b[0] && a[1] == b[1]);
        last = sum;
    }
}
/* Plain width can spend only the headroom after software volume. A loud
 * side peak holds back the extra gain for 25 ms before the 100 ms release. */
static void width_gain_check(int rate) {
    stereo_dsp d;
    for (int step = 11; step <= 20; ++step) {
        int width = (width_id(step) + 1) << WIDTH_SHIFT;
        float w = .5f + .05f * step, extra = (w - 1) / (2 * w);
        /* The matrix leaves room for the full gain on a centre or a hard pan.
         * Neither should flatten the attack or duck the following voice. */
        float hot[] = {.99f, .99f, 1, 1, 1, 0, .25f, .25f, 1, -.75f};
        stereo_reset(&d, rate);
        stereo_run(&d, hot, 5, width);
        float centre = (1 + extra) / w;
        assert(fabsf(hot[0] - .99f * centre) < 1e-6f && hot[0] < hot[2]);
        assert(fabsf(hot[2] - centre) < 1e-6f && hot[2] == hot[3]);
        assert(fabsf(hot[4] - (1 - extra * extra)) < 1e-6f && fabsf(hot[5] + extra * (1 + extra)) < 1e-6f);
        assert(fabsf(hot[6] - .25f * centre) < 1e-6f && hot[6] == hot[7]);
        /* Only part of the gain fits on the last pair. Both ears must share it. */
        assert(hot[8] <= 1 && hot[8] > .999999f && fabsf(hot[9] + (.75f + .25f * extra) / (1 - .25f * extra)) < 1e-6f);
        float attack[] = {.9f, .9f};
        stereo_reset(&d, rate);
        stereo_run(&d, attack, 1, width | DYNAMICS_HIGH);
        assert(fabsf(attack[0] - .99f * centre) < 1e-6f && attack[0] == attack[1]);
        float a[] = {.99f, -.99f, .25f, .25f};
        stereo_reset(&d, rate);
        d.cut = .5f;
        stereo_run(&d, a, 2, width);
        assert(fabsf(a[0] - .99f * (1 + extra)) < 1e-6f && a[0] == -a[1]);
        assert(fabsf(a[2] - .25f * (1 + extra) / w) < 1e-6f && a[2] == a[3]);
        d.cut = 0;
        a[0] = 1, a[1] = -1;
        stereo_run(&d, a, 1, width);
        assert(a[0] == 1 && a[1] == -1);
        for (int i = 1; i <= rate / 10; ++i) {
            a[0] = a[1] = .25f;
            stereo_run(&d, a, 1, width);
            if (i == 1 || i == rate / 40 || i == rate / 10) {
                int elapsed = i > rate / 40 ? i - rate / 40 : 0;
                double recovered = 1 - exp(-10.0 * elapsed / rate);
                assert(fabs(a[0] - .25 * (1 + extra * recovered) / w) < 2e-5 && a[0] == a[1]);
            }
        }
        d.started = 0; /* seek clears the held reduction */
        a[0] = a[1] = .25f;
        stereo_run(&d, a, 1, width);
        assert(fabsf(a[0] - a[2]) < 1e-6f && a[0] == a[1]);
    }
}
static void shape_check(void) {
    stereo_dsp d;
    float a[4096], b[4096];
    int rates[] = {8000, 44100, 48000, 96000, 192000, 384000};
    for (unsigned i = 0; i < sizeof rates / sizeof *rates; ++i) {
        smart_check(rates[i]);
        dynamics_check(rates[i]);
        dynamics_on_check(rates[i]);
        shared_check(rates[i]);
        width_gain_check(rates[i]);
    }
    /* The shelf's stored energy can take the next peak past its steady gain.
     * Hold the centre still while switching to plain 120% or back to 100%. */
    enum { WARM = 128, CHANGE = WARM + 48, END = CHANGE + 960 + 1 };
    int width = (width_id(14) + 1) << WIDTH_SHIFT;
    for (int plain = 0; plain <= 1; ++plain) {
        stereo_reset(&d, 48000);
        for (int i = 0; i < WARM; ++i) a[2 * i] = 0.2f, a[2 * i + 1] = -0.2f;
        a[2 * WARM] = -0.5f, a[2 * WARM + 1] = 0.5f;
        for (int i = 2 * (WARM + 1); i < 2 * END; ++i) a[i] = 0.375f;
        stereo_run(&d, a, CHANGE, width | WIDTH_SMART | DYNAMICS_HIGH);
        stereo_run(&d, a + 2 * CHANGE, END - CHANGE, (plain ? width : 0) | DYNAMICS_HIGH);
        for (int i = 2 * CHANGE; i < 2 * END; i += 2)
            assert(fabsf(a[i] + a[i + 1] - (a[i - 2] + a[i - 1])) < 0.002f);
    }
    int bad[] = {SMART | 7, SMART | (1 << ROOM_SHIFT), DYNAMICS_HIGH | (22 << WIDTH_SHIFT),
                 DYNAMICS_HIGH | (31 << WIDTH_SHIFT), -1};
    feed_signal(a, &(unsigned){0});
    for (unsigned i = 0; i < sizeof bad / sizeof *bad; ++i) {
        stereo_reset(&d, 48000);
        memcpy(b, a, 2048 * sizeof(float));
        stereo_run(&d, b, 1024, bad[i]);
        assert(!memcmp(a, b, 2048 * sizeof(float)));
    }
    float peaks[] = {NAN, INFINITY, 0.0001f, 0.0001f, 1.25f, -1.1f, 1, 0, 0.99f, -0.99f};
    stereo_reset(&d, 48000);
    stereo_run(&d, peaks, 5, SMART | DYNAMICS_HIGH);
    assert(!peaks[0] && !peaks[1] && peaks[2] == 0.0001f && peaks[3] == peaks[2]);
    assert(peaks[4] > 0.999f && peaks[4] <= 1 && peaks[8] == -peaks[9]);
    for (int i = 4; i < 10; ++i) assert(fabsf(peaks[i]) <= 1);
    /* Restore centre level without changing the plain width ratio. */
    stereo_reset(&d, 48000);
    float plain[] = {.3f, .3f, .3f, -.3f};
    stereo_run(&d, plain, 2, WIDE);
    assert(fabsf(plain[0] - .3f * 7 / 9) < 1e-6f && plain[0] == plain[1]);
    assert(fabsf(plain[2] / plain[0] - 1.5f) < 1e-6f && plain[2] == -plain[3]);
    /* Only .01 of additional side fits. Keep the entire centre and avoid a linked cut. */
    stereo_reset(&d, 48000);
    for (int block = 0; block < 6; ++block) {
        backing(a, 2048, .75f, .24f);
        stereo_run(&d, a, 2048, SMART);
        for (int i = 0; i < 4096; i += 2) {
            assert(fabsf(a[i]) <= 1 && fabsf(a[i + 1]) <= 1);
            assert(fabsf(a[i] + a[i + 1] - (i & 4 ? 1.5f : -1.5f)) < 1e-6f);
            if (block) assert(fabsf(fabsf(a[i] - a[i + 1]) - .5f) < .001f);
        }
    }
    /* A hard-left hit after the detector has settled must not duck the following voice. */
    float hit[] = {1, 0, .1f, .1f};
    stereo_run(&d, hit, 2, SMART);
    assert(hit[0] == 1 && hit[1] == 0 && !d.feed.peak && fabsf(hit[2] + hit[3] - .2f) < 1e-6f);
    for (int step = 11; step <= 20; ++step) {
        /* No overshoot even while sliding in from full-scale stereo. */
        stereo_reset(&d, 48000);
        for (int block = 0; block < 3; ++block) {
            for (int i = 0; i < 4096; i += 2) a[i] = i % 4 ? 1 : -1, a[i + 1] = -a[i];
            stereo_run(&d, a, 2048, block == 1 ? WIDTH_SMART | (width_id(step) + 1) << WIDTH_SHIFT : 0);
            for (int i = 0; i < 4096; i += 2) assert(fabsf(a[i]) <= 1 && a[i] == -a[i + 1]);
        }
        /* Switching on or off while the song is over full scale eases the cut in and out. */
        float was = 0.625f;
        stereo_reset(&d, 48000);
        for (int block = 0; block < 6; ++block) {
            for (int i = 0; i < 4096; i += 2) a[i] = 1.25f, a[i + 1] = 0.625f;
            stereo_run(&d, a, 2048, block % 5 ? WIDTH_SMART | (width_id(step) + 1) << WIDTH_SHIFT : 0);
            for (int i = 1; i < 4096; was = a[i], i += 2) assert(fabsf(a[i] - was) < 0.005f);
            assert(block % 5 ? a[4094] <= 1 && a[4095] < 0.51f : a[4094] == 1.25f && a[4095] == 0.625f);
        }
    }
    /* A mode switch stays smooth as the detector acquires the image. */
    for (int from = WIDE; from <= (SMART | DYNAMICS_HIGH); from += from == SMART ? DYNAMICS_HIGH - WIDTH_SMART : WIDTH_SMART) {
        stereo_reset(&d, 48000);
        float last = 0;
        for (int block = 0; block < 8; ++block) {
            backing(a, 2048, .2f, .1f);
            stereo_run(&d, a, 2048, block < 2 ? from : from ^ WIDTH_SMART);
            for (int i = 0; block && i < 4096; i += 2) {
                float wide = 2 * fabsf((a[i] - a[i + 1]) / (a[i] + a[i + 1]));
                assert(wide >= .999f && wide < 1.57f);
                if (last) assert(fabsf(wide - last) < .002f);
                if (block == 7) assert(wide > 1.49f);
                last = wide;
            }
        }
    }
    /* Each Auto bias change finishes in 20 ms even across short reads. */
    stereo_reset(&d, 48000);
    backing(a, 2048, .2f, .1f);
    stereo_run(&d, a, 1, 0);
    for (int points = -BIAS_MAX; points <= BIAS_MAX; ++points) {
        int setting = WIDTH_SMART | (WIDTH_AUTO << WIDTH_SHIFT) | (bias_id(points) << BIAS_SHIFT);
        backing(a, 960, .2f, .1f);
        stereo_run(&d, a, 512, setting);
        assert(d.history.smart.left == 448);
        stereo_run(&d, a + 1024, 448, setting);
        assert(!d.history.smart.left && fabsf(d.history.smart.mix - (.30f + .02f * points)) < 1e-6f);
    }
    /* Auto has backed all the way off. Switching it off must not briefly
     * bring up the sides again during the 20 ms fade. */
    stereo_reset(&d, 48000);
    backing(b, 2048, .2f, .14f);
    for (int block = 0; block <= 64; ++block) {
        memcpy(a, b, sizeof a);
        stereo_run(&d, a, 2048, block < 64 ? WIDTH_SMART | (WIDTH_AUTO << WIDTH_SHIFT) : 0);
        if (block >= 63) assert(!memcmp(a, b, sizeof a));
    }
    /* Each hit out of a quieter passage gets the whole lift that fits, and a louder one stays louder. */
    for (int level = 1; level <= 2; ++level) {
        float last = 0;
        for (int hit = 26; hit <= 100; ++hit) {
            float x = hit * 0.01f, most = fminf(0.2f * level, 1 - x);
            stereo_reset(&d, 48000);
            for (int block = 0; block < 4; ++block) {
                for (int i = 0; i < 4096; ++i) a[i] = 0.1f;
                stereo_run(&d, a, 2048, level << DYNAMICS_SHIFT);
            }
            assert(a[4095] == 0.1f);
            a[0] = a[1] = x;
            stereo_run(&d, a, 1, level << DYNAMICS_SHIFT);
            assert(fabsf(a[0] - x * (1 + most)) < 1e-3f && a[0] >= last && a[0] <= 1);
            last = a[0];
        }
    }
    /* The lift starts 25% above the body and grows with the hit, to the whole of it at 2.5 times. A full-scale hit
     * shortly before, which gets none, leaves the next its own. */
    for (int level = 1; level <= 2; ++level)
        for (int after = 0; after <= 1; ++after) {
            float last = 0;
            for (int hit = 12; hit <= 25; ++hit) {
                stereo_reset(&d, 48000);
                for (int block = 0; block < 16; ++block) {
                    for (int i = 0; i < 4096; ++i) a[i] = after && !block && i > 4000 ? 1 : 0.1f;
                    stereo_run(&d, a, 2048, level << DYNAMICS_SHIFT);
                }
                assert(a[4095] == 0.1f);
                a[0] = a[1] = hit * 0.01f;
                stereo_run(&d, a, 1, level << DYNAMICS_SHIFT);
                float lift = a[0] / (hit * 0.01f) - 1;
                assert(hit == 12 ? !lift : hit == 25 ? fabsf(lift - 0.2f * level) < 1e-3f : lift > last && lift < 0.199f * level);
                last = lift;
            }
        }
}
static void shape_player(void) {
    af_instance af;
    float a[2048], want[2048];
    peq_length = 10;
    /* The room takes over width and Dynamics only once its filters are ready. */
    for (int level = 0; level <= FEED_SURROUND; level += 2) {
        stereo_dsp first, phones;
        stereo_reset(&first, 48000);
        stereo_reset(&phones, 48000);
        *feed_file = SMART | DYNAMICS_HIGH | (level ? level : FEED_SURROUND);
        peq_dsp eq;
        if (level) {
            peq_preset p = active(-3, 2);
            peq_reset(&eq, 48000, 2, &p);
        }
        track(&af, 48000);
        if (!level) left = 0;
        for (unsigned n = 0; n < 4096;) {
            feed_signal(a, &n);
            memcpy(want, a, sizeof a);
            if (level) peq_process(&eq, want, 1024);
            if (level == FEED_SURROUND)
                stereo_run(&phones, want, 1024, SMART | DYNAMICS_HIGH | level);
            else {
                stereo_run(&first, want, 1024, SMART | DYNAMICS_HIGH);
                stereo_run(&phones, want, 1024, level);
            }
            assert(feed_play(&af, a, n, 48000) == 1024);
            for (int i = 0; i < 2048; ++i) assert(fabsf(a[i] - want[i]) < 1e-7f); /* x87, as in smart_check */
        }
        if (!level) assert(left == -1); /* only one attempt */
        free(phones.room);
        af.uninit(&af);
        unlink(PEQ_ACTIVE);
    }
    *feed_file = SMART | DYNAMICS_HIGH;
    enum { JOIN, SKIP, RESUME, RATE, SEEK, BREAK, MONO };
    for (int kind = JOIN; kind <= MONO; ++kind) {
        stereo_dsp d;
        stereo_reset(&d, 48000);
        track(&af, 48000);
        feed_signal(a, &(unsigned){0});
        memcpy(want, a, sizeof a);
        stereo_run(&d, want, 1024, *feed_file);
        feed_play(&af, a, 480000, 48000);
        int rate = kind == RATE ? 44100 : 48000;
        if (kind == BREAK) {
            af_data bad = {a, sizeof a, 44100, 2, 0x1d, 4};
            assert(af.play(&af, &bad) == &bad);
        } else if (kind != SEEK && kind != MONO) {
            peq_next_flag = kind == SKIP;
            af.uninit(&af);
            peq_next_flag = 0;
            track(&af, rate);
        }
        *mono_file = kind == MONO;
        for (int i = 0; i < 2048; ++i) a[i] = want[i] = 0.125f;
        if (kind != JOIN) stereo_reset(&d, rate);
        stereo_run(&d, want, 1024, *mono_file ? 0 : *feed_file);
        unsigned end = kind == MONO || kind == BREAK ? 481024 : kind == RESUME ? 96000 : 1024;
        sought = kind == SEEK || kind == RESUME;
        feed_play(&af, a, end, rate);
        sought = 0;
        assert(!memcmp(a, want, sizeof a));
        af.uninit(&af);
    }
    *mono_file = 0;
}
/* Smart Width should open a narrow backing more than one already wide.
 * Crossfeed and a held voice or attacks must not move the centre. */
static void ambience_check(int rate, int level, int hits, int wide) {
    enum { BEFORE, CENTRE, AFTER = CENTRE + 4, SPANS };
    int sizes[] = {1, 127, 2048, 319, 4101}, on = rate / 4, length = rate / 6, end = on + length + rate / 6;
    double energy[SPANS] = {0}, change[SPANS] = {0};
    static float ref[2 * 4101], a[2 * 4101];
    unsigned random = 1;
    int width = wide ? SMART : WIDTH_SMART | (7 << WIDTH_SHIFT); /* 150% or 110% */
    stereo_dsp plain, smart;
    stereo_reset(&plain, rate);
    smart = plain;
    for (int at = 0, block = 0; at < end; ++block) {
        int n = sizes[block % 5];
        for (int i = 0; i < n; ++i) {
            double t = 2 * M_PI * (at + i) / rate, u = (double)(at + i - on) / length;
            double m = 0.06 * sin(521 * t) + 0.04 * cos(1139 * t), s = 0.021 * sin(877 * t) + 0.017 * cos(2273 * t);
            if (wide) { /* as much side as mid */
                m = 0x1p-35 * (int)(random = 1664525u * random + 1013904223u);
                s = 0x1p-35 * (int)(random = 1664525u * random + 1013904223u);
            }
            if (u >= 0 && u < 1)
                m += hits ? 0.6 * exp(-40 * fmod(u, 0.25)) * cos(180 * t) : 0.45 * cos(197 * t) + 0.18 * cos(591 * t);
            ref[2 * i] = m + s, ref[2 * i + 1] = m - s;
        }
        memcpy(a, ref, 8 * n);
        stereo_run(&plain, ref, n, level);
        stereo_run(&smart, a, n, level | width);
        for (int i = 0; i < n; ++i) {
            int j = at + i - on, span = j < 0 ? BEFORE : j < length ? CENTRE + 4 * j / length : AFTER;
            double before = ref[2*i] - ref[2*i+1], after = a[2*i] - a[2*i+1];
            assert(fabs(a[2*i] + a[2*i+1] - (ref[2*i] + ref[2*i+1])) < 1e-6);
            if (span == AFTER && j < length + rate / 8) continue; /* let the detector settle */
            energy[span] += before * before;
            change[span] += (after - before) * (after - before);
        }
        at += n;
    }
    assert(wide ? change[BEFORE] < .0001 * energy[BEFORE] : change[BEFORE] > .001 * energy[BEFORE]);
    if (!wide) {
        /* Ease off around a dominant lead and reopen the backing when it stops. */
        assert(change[CENTRE + 3] < .0001 * energy[CENTRE + 3]);
        assert(change[AFTER] > .001 * energy[AFTER]);
    }
    assert(change[AFTER] < .01 * energy[AFTER]);
    free(plain.room);
    free(smart.room);
}

/* The room answers a centred sound as it does without Smart Width, bit for bit, even over full
 * scale. Whatever is on or being switched, or after a seek, no sample leaves over full scale. */
static void centre_check(int rate) {
    int turns[] = {FEED_SURROUND, 0, 2, FEED_SURROUND, 1, 0};
    float a[2000], b[2000];
    stereo_dsp smart, plain;
    stereo_reset(&smart, rate);
    plain = smart;
    for (int block = 0; block < rate / 4000; ++block) {
        for (int i = 0; i < 2000; ++i) a[i] = b[i] = (block % 8 < 4 ? 1.1f : 0.5f) * sinf(1e-5f * (i / 2) * (i / 2));
        stereo_run(&smart, a, 1000, SMART | FEED_SURROUND);
        stereo_run(&plain, b, 1000, FEED_SURROUND);
        assert(!plain.room || !memcmp(a, b, sizeof a)); /* no room at 32 kHz */
    }
    free(smart.room);
    free(plain.room);
    stereo_reset(&smart, rate);
    for (int block = 0; block < 6 * rate / 20000; ++block) { /* 50 ms each */
        for (int i = 0; i < 1000; ++i) a[2 * i] = -(a[2 * i + 1] = 0.95f * cosf(0.05f * (1000 * block + i)));
        if (block % 5 == 3) xfeed_reset(&smart.feed, rate), smart.started = 0; /* a seek, as the player does it */
        stereo_run(&smart, a, 1000, SMART | turns[block * 20000 / rate]);
        for (int i = 0; i < 2000; ++i) assert(fabsf(a[i]) <= 1);
    }
    free(smart.room);
}
/* Widening takes these peaks over full scale and the headphone effect brings them back under it, so
 * the song plays as it does 12 dB down, whether Smart Width starts with the effect or joins it later. */
static void loud_check(int level, int late) {
    float a[2048], b[2048];
    stereo_dsp loud, quiet;
    stereo_reset(&loud, 48000);
    quiet = loud;
    for (int block = 0; block < 12; ++block) {
        for (int i = 0; i < 2048; ++i) {
            a[i] = block ? (i % 2 ? 0.24f : 0.95f) * sinf(0.04f * (1024 * block + i / 2)) : 0; /* the first 20 ms are limited */
            b[i] = a[i] / 4;
        }
        stereo_run(&loud, a, 1024, level | (late && block < 4 ? 0 : SMART));
        stereo_run(&quiet, b, 1024, level | (late && block < 4 ? 0 : SMART));
        for (int i = 0; i < 2048; ++i) assert(fabsf(a[i] - 4 * b[i]) < 1e-5f);
    }
    free(loud.room);
    free(quiet.room);
}
/* A song boosted past full scale is limited by Crossfeed. Switching Crossfeed off or to the room must
 * not limit it a second time, which would drop the level at once. */
static void handover_check(int level) {
    float a[2048], top = 0;
    stereo_dsp d;
    stereo_reset(&d, 48000);
    for (int block = 0; block < 21; ++block) {
        for (int i = 0; i < 2048; ++i) a[i] = 1.4f * sinf(0.13f * (1024 * block + i / 2));
        stereo_run(&d, a, 1024, (block < 20 ? 2 : level) | SMART);
    }
    for (int i = 0; i < 200; ++i) top = fmaxf(top, fabsf(a[i])); /* the switch's first 2 ms */
    assert(top > 0.8f && top <= 1); /* 0.74 when it is cut twice */
    free(d.room);
}
/* With Smart Width off, there is still no bypass between two active effects.
 * Start above full scale and switch both ways, including a change of mind. */
static void headphone_switch_check(void) {
    stereo_dsp d;
    float a[1920];
    int modes[] = {FEED_SURROUND, 2, FEED_SURROUND, 2, FEED_SURROUND};
    stereo_reset(&d, 48000);
    for (int block = 0, at = 0; block < 5; ++block) {
        int n = block == 3 ? 317 : 960;
        for (int i = 0; i < n; ++i)
            a[2 * i] = a[2 * i + 1] = 1.25f * sin(2 * M_PI * 2500 * (at + i) / 48000);
        stereo_run(&d, a, n, modes[block]);
        for (int i = 0; i < 2 * n; ++i) assert(fabsf(a[i]) <= 1);
        at += n;
    }
    free(d.room);
}
/* Neither the room nor Medium Crossfeed needs a cut here. Even during their
 * switch the pair must match a quiet copy, although width alone goes over. */
static void mix_level_check(int from, int to, int hz, float l, float r) {
    stereo_dsp loud, quiet;
    stereo_reset(&loud, 48000);
    quiet = loud;
    float a[2048], b[2048];
    int sizes[] = {1, 317, 1024, 741};
    for (int at = 0, block = 0; at < 9600; ++block) {
        int n = sizes[block % 4], setting = at < 3000 ? from : to;
        for (int i = 0; i < n; ++i) {
            float v = sin(2 * M_PI * hz * (at + i) / 48000);
            a[2 * i] = l * v, a[2 * i + 1] = r * v;
        }
        for (int i = 0; i < 2 * n; ++i) b[i] = 0.25f * a[i];
        stereo_run(&loud, a, n, setting);
        stereo_run(&quiet, b, n, setting);
        for (int i = 0; i < 2 * n; ++i) assert(fabsf(a[i] - 4 * b[i]) < 1e-5f && fabsf(a[i]) <= 1);
        at += n;
    }
    free(loud.room);
    free(quiet.room);
}
/* A read can straddle the last frame of either slide. A reversal just before
 * Off must keep limiting, then bypass must leave even a hot signal alone. */
static void mix_off_check(void) {
    stereo_dsp d;
    float a[2048];
    int mode[] = {SMART | FEED_SURROUND, 0, SMART | 2, 0};
    int size[] = {1024, 959, 317, 1024};
    stereo_reset(&d, 48000);
    for (int block = 0; block < 4; ++block) {
        for (int i = 0; i < 1024; ++i) a[2 * i] = -(a[2 * i + 1] = i % 2 ? 1 : -1);
        if (block == 3)
            for (int i = 2 * 959; i < 2048; ++i) a[i] = 1.25f;
        stereo_run(&d, a, size[block], mode[block]);
        for (int i = 0; i < 2 * size[block]; ++i)
            assert(block == 3 && i >= 2 * 959 ? a[i] == 1.25f : fabsf(a[i]) <= 1);
    }
    assert(!d.room && !d.feed.on && !d.feed.peak);
    /* Reverse a slide on a signal already over full scale. The dry contribution
     * mustn't disappear on the first frame of the room. */
    for (int i = 0; i < 26; ++i) a[i] = 1.25f;
    stereo_run(&d, a, 12, 2);
    stereo_run(&d, a + 24, 1, SMART | FEED_SURROUND);
    assert(fabsf(a[24] - a[22]) < 0.005f);
    free(d.room);
    /* A seek clears a held cut even when Crossfeed itself wasn't running. */
    stereo_reset(&d, 48000);
    a[0] = 1.5f, a[1] = -1.5f;
    stereo_run(&d, a, 1, SMART);
    assert(d.feed.peak);
    d.started = 0;
    d.history = (stereo_history){0};
    a[0] = a[1] = 0.5f;
    stereo_run(&d, a, 1, SMART);
    assert(a[0] == 0.5f && a[1] == 0.5f);
}
/* A song over full scale, one ear at half the other: the effect switched off on it, over what stays on (rest), eases
 * its cut out to the end of the slide, with no jump in level there. */
static void loud_off_check(int rate, int rest, int effect) {
    static float a[2 * 7680];
    float was = 0;
    stereo_dsp d;
    stereo_reset(&d, rate);
    for (int block = 0; block < 12; ++block) {
        for (int i = 0; i < 2 * 7680; i += 2) a[i] = 1.25f, a[i + 1] = 0.625f;
        stereo_run(&d, a, 7680, rest | (block < 10 ? effect : 0));
        for (int i = 0; block > 9 && i < 7680; was = a[2 * i++]) assert(fabsf(a[2 * i] - was) < 250.0f / rate);
        was = a[2 * 7679];
        assert(block > 9 ? was == 1.25f && a[2 * 7679 + 1] == 0.625f : was <= 1);
    }
    free(d.room);
}
/* Crossfeed off, or changed for the room, under Smart Width: the limiter is still in use, so its cut goes on coming
 * back over 100 ms where Crossfeed's slide ends. */
static void cut_stays_check(int level) {
    float a[2];
    stereo_dsp d;
    stereo_reset(&d, 48000);
    for (int i = 0; i < 9600 + 1024; ++i) {
        float was = d.feed.peak;
        a[0] = a[1] = i == 9600 ? 1.5f : 0.5f;
        stereo_run(&d, a, 1, (i <= 9600 ? 2 : level) | SMART);
        assert(i <= 9600 || (was > 0.2f && d.feed.peak > 0.999f * was));
    }
    free(d.room);
}
/* Dynamics changed while it lifts a hit slides to the new amount in 20 ms, and a hit after the change gets the whole of it. */
static void dynamics_change_check(int rate) {
    int quiet = rate / 10, on = rate / 1000, slide = rate / 50;
    for (int off = 0; off <= 1; ++off) {
        int from = (off ? 2 : 1) << DYNAMICS_SHIFT, to = off ? 0 : DYNAMICS_HIGH;
        float a[2], was = 0, top = 0;
        stereo_dsp d;
        stereo_reset(&d, rate);
        for (int i = 0; i < quiet + on + slide + 1; ++i, was = a[0]) {
            a[0] = a[1] = i < quiet ? 0.1f : 0.5f;
            stereo_run(&d, a, 1, i < quiet + on ? from : to);
            if (i < quiet + on) continue;
            assert(was - a[0] < 60.0f / rate && (!off || a[0] < was + 1e-6f));
            top = fmaxf(top, a[0]);
        }
        assert(off ? was == 0.5f : top > 0.6f);
    }
    float a[2];
    stereo_dsp d;
    stereo_reset(&d, rate);
    for (int i = 0; i <= quiet + slide; ++i) {
        a[0] = a[1] = i < quiet + slide ? 0.1f : 0.5f;
        stereo_run(&d, a, 1, i < quiet ? 1 << DYNAMICS_SHIFT : DYNAMICS_HIGH);
    }
    assert(fabsf(a[0] - 0.7f) < 1e-3f);
}
static void stereo_check(void) {
    af_instance af;
    float a[2048], in[2048];
    for (int id = ROOM_SPATIAL; id < ROOM_LIMIT; ++id) {
        room_check(44100, id);
        room_check(48000, id);
    }
    int rates[] = {32000, 44100, 48000, 88200, 96000, 192000, 384000};
    for (unsigned i = 0; i < sizeof rates / sizeof *rates; ++i) {
        for (int level = 0; level < FEED_SURROUND; ++level) ambience_check(rates[i], level, level & 1, level & 2);
        centre_check(rates[i]);
    }
    for (int i = 0; i < 4; ++i) ambience_check(48000, 0, i & 1, i & 2);
    for (int i = 0; i < 4; ++i) loud_check(i & 2 ? FEED_SURROUND : 2, i & 1);
    handover_check(0);
    handover_check(FEED_SURROUND);
    headphone_switch_check();
    mix_level_check(SMART | FEED_SURROUND, SMART | 2, 300, 0.95f, 0.24f);
    mix_level_check(2, SMART | FEED_SURROUND, 500, 0.84f, -0.84f);
    mix_level_check(0, SMART | FEED_SURROUND, 300, 0.84f, 0.24f);
    mix_level_check(2, 2 | WIDTH_SMART | ((width_id(11) + 1) << WIDTH_SHIFT), 400, 1, -1);
    mix_off_check();
    for (int rate = 48000; rate <= 96000; rate *= 2) {
        loud_off_check(rate, 0, FEED_SURROUND);
        loud_off_check(rate, DYNAMICS_HIGH, SMART);
        dynamics_change_check(rate);
    }
    cut_stays_check(0);
    cut_stays_check(FEED_SURROUND);
    shape_check();
    shape_player();
    switch_check(SMART);
    switch_check(DYNAMICS_HIGH);
    switch_check((width_id(0) + 1) << WIDTH_SHIFT);  /* 50% */
    switch_check((width_id(20) + 1) << WIDTH_SHIFT); /* 150% */
    for (int step = 0; step < WIDTH_STEPS; ++step) {
        *feed_file = (width_id(step) + 1) << WIDTH_SHIFT;
        track(&af, 48000);
        for (int i = 0; i < 1024; ++i) a[2 * i] = 1, a[2 * i + 1] = i % 2 ? -1 : 1;
        /* Measure the ratio before the first full-scale side peak limits the gain. */
        for (int i = 0; i < 4; ++i) a[i] *= .5f;
        assert(feed_play(&af, a, 1024, 48000) == 1024);
        assert(a[0] == a[1] && a[2] == -a[3] && a[4] == a[5] && a[6] == -a[7]);
        for (int i = 0; i < 2048; ++i) assert(fabsf(a[i]) <= 1);
        assert(fabsf(a[2] / a[0] - (0.5f + step * 0.05f)) < 1e-6f);
        *feed_file = 0;
        feed_signal(in, &(unsigned){0});
        memcpy(a, in, sizeof in);
        feed_play(&af, a, 2048, 48000);
        assert(!memcmp(a + 1920, in + 1920, 128 * sizeof(float))); /* settled at 20 ms */
        assert(!memcmp(a, in, sizeof in) == (step == 10));
        af.uninit(&af);
    }
    *feed_file = FEED_SURROUND;
    for (int rate = 96000; rate >= 24000; rate /= 2) {
        track(&af, rate);
        left = 0; /* unsupported rates allocate nothing, supported rates try just once */
        for (int i = 1; i <= 3; ++i) {
            memcpy(a, in, sizeof in);
            feed_play(&af, a, i * 1024, rate);
            assert(!memcmp(a, in, sizeof in) && left == (rate == 24000 ? 0 : -1));
        }
        left = -1;
        af.uninit(&af);
    }
    track(&af, 48000);
    stereo_dsp *d = &((player_state *)af.setup)->stereo;
    float top = 0;
    for (unsigned b = 0; b < 40; ++b) { /* this opposite-phase tone overloads the room */
        for (int i = 0; i < 1024; ++i) a[2 * i] = -(a[2 * i + 1] = 4 * sinf(0.08358f * (1024 * b + i)));
        if (!b) a[0] = NAN, a[1] = INFINITY;
        feed_play(&af, a, (b + 1) * 1024, 48000);
        for (int i = 0; i < 2048; ++i) {
            assert(fabsf(a[i]) <= 1);
            if (fabsf(a[i]) > top) top = fabsf(a[i]);
        }
    }
    assert(top > .88f && top <= .891251f && d->room && !d->feed.on);
    /* a volume change adds stock's filter from the command thread: the song's memory stays as it was */
    struct surround *room = d->room;
    af_data again = {0, 0, 48000, 2, 0x1d, 4};
    command_thread = 1;
    assert(negotiate(&af, &again) == 1 && d->room == room && !((player_state *)af.setup)->fresh);
    again = (af_data){0, 0, 48000, 2, 2, 2};
    assert(!negotiate(&af, &again) && again.format == 0x1d && again.bps == 4 && d->room == room);
    command_thread = 0;
    memset(a, 0, sizeof a);
    sought = 1;
    feed_play(&af, a, 480000, 48000); /* seek: none of that tone rings on */
    sought = 0;
    for (int i = 0; i < 2048; ++i) assert(a[i] == 0);
    *feed_file = 2;
    feed_play(&af, a, 481024, 48000);
    assert(!d->room && d->feed.on);
    *feed_file = FEED_SURROUND;
    feed_play(&af, a, 482048, 48000);
    assert(d->room && d->feed.on); /* Crossfeed plays until the room arrives and fades in. */
    feed_play(&af, a, 483072, 48000);
    feed_play(&af, a, 484096, 48000);
    assert(d->room && !d->feed.on);
    *mono_file = 1;
    feed_play(&af, a, 485120, 48000);
    assert(!d->room && !d->feed.on);
    af.uninit(&af);
    /* A hit at the end of the outgoing song must not ring in the incoming song
     * a second early. Crossfade has held the hit back for the end of the mix. */
    *mono_file = 0;
    *feed_file = FEED_SURROUND | SMART | DYNAMICS_HIGH;
    active(-3, 6);
    xfade_view(1000);
    peq_length = 10;
    track(&af, 48000);
    for (int i = 120; i > 0; --i) {
        memset(a, 0, sizeof a);
        if (i == 1) a[2046] = 1;
        feed_play(&af, a, 480000 - (i - 1) * 1024, 48000);
    }
    af.uninit(&af);
    assert(xf_ring);
    xfade_view(0);
    track(&af, 48000);
    for (int i = 1; i <= 50; ++i) {
        memset(a, 0, sizeof a);
        assert(feed_play(&af, a, i * 1024, 48000) == 1024);
        if (i < 30)
            for (unsigned j = 0; j < 2048; ++j) assert(a[j] == 0);
    }
    assert(!xf_ring);
    af.uninit(&af);
    assert(!unlink(PEQ_ACTIVE));
    *feed_file = *mono_file = 0;
    puts("Stereo Width, Dynamics and Listening Rooms: 8 to 384 kHz, stage order, gapless, EQ, bounds, seek, switches and bypass");
}
/* DSE 1.0 reference vectors. Adaptive width now leaves the two hard pans
 * in their original ear. Crossfeed settles after 20 ms. The limiter now
 * holds for 1200 frames before releasing over 4800. */
static void paper_check(void) {
    enum { CLICK, STEP, SIDE, LOUD, ROLL };
    const int wide = WIDTH_SMART | ((width_id(14) + 1) << WIDTH_SHIFT); /* 120% */
    const struct { int setting, sound; struct { int at; float l, r; } want[3]; } tests[] = {
        {SMART, CLICK, {{0, .5f, 0}, {10, 0, 0}, {100, 0, 0}}},
        {DYNAMICS_HIGH, STEP, {{0, 0.7f, 0.7f}, {1440, 0.5501f, 0.5501f}, {2000, 0.5f, 0.5f}}},
        {wide | DYNAMICS_HIGH, SIDE, {{0, .7f, 0}, {100, .7f, 0}, {2000, .5f, 0}}},
        {wide, LOUD, {{0, 1, 1}, {1200, 1.f/3, 1.f/3}, {4799, .40446f, .40446f}}},
        {2, CLICK, {{0, 0.40898f, 0.01462f}, {1, -0.0091f, 0.01334f}, {10, -0.00288f, 0.00585f}}},
        /* reference.py's own: 1 ms hits of 0.6 and then 0.4 over 0.1, 40 ms apart (Dynamics' release) */
        {DYNAMICS_HIGH, ROLL, {{0, 0.84f, 0.84f}, {1920, 0.47667f, 0.47667f}, {3840, 0.50758f, 0.50758f}}},
    };
    for (unsigned t = 0; t < sizeof tests / sizeof *tests; ++t) {
        static float a[2 * 4800];
        stereo_dsp d;
        int sound = tests[t].sound;
        stereo_reset(&d, 48000);
        memset(a, 0, sizeof a);
        if (tests[t].setting == 2) stereo_run(&d, a, 960, 2);
        for (int i = 0; i < 4800; ++i) a[2 * i] = sound == CLICK && i ? 0 : 0.5f, a[2 * i + 1] = sound == STEP || sound == LOUD ? 0.5f : 0;
        if (sound == LOUD) a[0] = a[1] = 1.5f;
        for (int i = 0; sound == ROLL && i < 4800; ++i) a[2 * i] = a[2 * i + 1] = i < 48 ? 0.6f : i % 1920 < 48 ? 0.4f : 0.1f;
        stereo_run(&d, a, 4800, tests[t].setting);
        for (int i = 0; i < 3; ++i) {
            const float *got = a + 2 * tests[t].want[i].at;
            assert(fabsf(got[0] - tests[t].want[i].l) < 2e-5f && fabsf(got[1] - tests[t].want[i].r) < 2e-5f);
        }
        free(d.room);
    }
}

/* WMA and old Monkey's Audio move the position a decoded packet (step blocks) at a time, and a WMA file's starts about
 * 3 s in. Without a seek that changes nothing: through a song, a gapless join and a mix it sounds as it does with the
 * position moving a block at a time (step 1). */
enum { PACKET_END = 469, PACKET_BLOCKS = 640 }; /* 10 s, then the next song */
static void packet_play(float *out, int step, int join, int fade) {
    af_instance af;
    unsigned n = 0;
    clock_skew += 4; /* nothing carried in */
    xfade_view(fade);
    track(&af, 48000);
    for (int b = 0; b < PACKET_BLOCKS; ++b, out += 2048) {
        int next = join && b >= PACKET_END, at = next ? b - PACKET_END : b;
        if (next && !at) {
            af.uninit(&af);
            track(&af, 48000);
            xfade_view(0);
        }
        int by = fade && !next ? 1 : step; /* the hold starts at the same block */
        feed_signal(out, &n);
        unsigned k = feed_play(&af, out, (at / by + 1) * by * 1024 + (next && step > 1 ? 120000 : 0), 48000);
        assert(k == 1024 || (fade && !next));
    }
    af.uninit(&af);
}
static void packet_check(void) {
    static float want[PACKET_BLOCKS * 2048], got[PACKET_BLOCKS * 2048];
    active(-3, 6);
    *feed_file = 2 | SMART | DYNAMICS_HIGH;
    peq_length = 10;
    packet_play(want, 1, 0, 0);
    packet_play(got, 28, 0, 0); /* 0.6 s */
    assert(!memcmp(got, want, sizeof got));
    packet_play(got, 28, 1, 0);
    assert(!memcmp(got, want, sizeof got));
    packet_play(want, 1, 1, 3000);
    for (int step = 28; step <= 80; step += 52) { /* and 1.7 s */
        packet_play(got, step, 1, 3000);
        assert(!memcmp(got, want, sizeof got));
    }
    assert(!unlink(PEQ_ACTIVE));
    *feed_file = clock_skew = 0;
    puts("PEQ long packets: a position 0.6 or 1.7 s on with no seek changes nothing in a song, a join or a mix");
}

/* Night Listening in hciplayer's chain with the EQ bypassed: what plays is night_listening.c's filter on the same signal
 * (night_check holds that to its curve) at the level in the file, one filter for every instance, and Crossfade comes after
 * it. */
static volatile int *lift_file;
static night_dsp lift_want;
static float lift_block(af_instance *af, unsigned *n, int rate, int level) {
    static float in[2048], want[2048], out[2048];
    float top = 0;
    for (int i = 0; i < 2048; ++i) in[i] = 0.01f * sinf(0.1f * (*n + i / 2));
    *n += 1024;
    memcpy(out, in, sizeof in), memcpy(want, in, sizeof in);
    night_run(&lift_want, want, 1024, 2, rate, level);
    assert(feed_play(af, out, *n, rate) == 1024 && !memcmp(out, want, sizeof out));
    for (int i = 0; i < 2048; ++i) if (fabsf(out[i]) > top) top = fabsf(out[i]);
    return top;
}
static void lift_check(void) {
    static float out[2048], want[2048];
    af_instance a, b;
    unsigned n = 0;
    unlink(PEQ_ACTIVE);
    xfade_view(0);
    peq_length = 1000;
    track(&a, 48000);
    for (int i = 0; i < 50; ++i) lift_block(&a, &n, 48000, 0); /* no file: exact */
    lift_file = mapped_file(NIGHT_LISTENING_FILE, sizeof(int));
    *lift_file = 0;
    for (int i = 0; i < 50; ++i) lift_block(&a, &n, 48000, 0); /* found within a second, and still Off */
    assert(!lift_want.on);
    float was = 0, got;
    for (int level = 1; level < 3; ++level) {
        *lift_file = level;
        for (int i = 0; i < 400; ++i) got = lift_block(&a, &n, 48000, level);
        assert(got > was * 1.5f && got > 0.0195f), was = got;
    }
    /* the next track, at another rate, carries on from the same lift */
    track(&b, 44100);
    got = lift_block(&b, &n, 44100, 2);
    assert(got > 0.99f * was && was > 0.037f);
    a.uninit(&a), b.uninit(&b);
    /* Crossfade holds what was lifted: the hold's first frames come out as the filter made them */
    xfade_view(1000);
    peq_length = 10;
    track(&a, 48000);
    n = 7 * 48000;
    for (int i = 0; i < 1024; ++i) want[2 * i] = want[2 * i + 1] = 0.01f * sinf(0.1f * i);
    memcpy(out, want, sizeof out);
    night_run(&lift_want, want, 1024, 2, 48000, 2);
    assert(feed_play(&a, out, n + 1024, 48000) == 512 && !memcmp(out, want, 512 * 8));
    a.uninit(&a);
    xfade_view(0);
    *lift_file = 0;
    clock_skew += 31; /* the held tail has gone stale */
    track(&a, 48000);
    for (int i = 0; i < 60; ++i) lift_block(&a, &n, 48000, 0);
    assert(!lift_want.on);
    a.uninit(&a);
    peq_length = peq_pts = clock_skew = 0;
    puts("PEQ night listening: each level, one lift across tracks, Crossfade after it");
}

/* Night Listening hears a song after the EQ and the stereo effects, so a hit that they raise is still held at -10 dBFS. */
static void lift_last_check(void) {
    static float out[2048], want[2048];
    int setting = 2 | SMART | DYNAMICS_HIGH;
    peq_preset p = active(-3, 6);
    peq_dsp eq;
    stereo_dsp stereo;
    night_dsp lift = {0};
    af_instance a;
    clock_skew += 31; /* carries on nothing */
    peq_length = 1000;
    *feed_file = setting, *lift_file = 2;
    peq_reset(&eq, 48000, 2, &p);
    stereo_reset(&stereo, 48000);
    track(&a, 48000);
    for (unsigned n = 0; n < 230 * 1024;) {
        float level = n < 200 * 1024 ? 0.01f : 0.25f;
        for (int i = 0; i < 1024; ++i, ++n) out[2 * i] = level * sinf(0.13f * n), out[2 * i + 1] = level * cosf(0.1f * n);
        memcpy(want, out, sizeof out);
        peq_process(&eq, want, 1024);
        stereo_run(&stereo, want, 1024, setting);
        night_run(&lift, want, 1024, 2, 48000, 2);
        feed_play(&a, out, n, 48000);
        assert(!memcmp(out, want, sizeof out));
    }
    a.uninit(&a);
    *feed_file = *lift_file = 0;
    unlink(PEQ_ACTIVE);
    peq_length = peq_pts = clock_skew = 0;
}
/* If the full decay won't fit, keep the delayed last note. The decoder
 * may have room for just that much, or no buffer to lend at all. */
static void short_drain(void) {
    xfade_view(0);
    for (int reuse = 0; reuse <= 1; ++reuse) {
        af_instance af;
        float buf[4096] = {0};
        *feed_file = FEED_SURROUND | (ROOM_SPATIAL << ROOM_SHIFT);
        track(&af, 48000);
        buf[2047] = .75f;
        assert(feed_play(&af, buf, 1024, 48000) == 1024);
        unsigned tail, direct = room_delay(&((player_state *)af.setup)->stereo, &tail);
        assert(tail && direct <= 2048);
        af_data end = {reuse ? buf : NULL, 0, 48000, 2, 0x1d, 4};
        left = 0;
        assert(peq_finish(&af, &end, sizeof buf, NULL) == &end);
        assert(left < 0 && end.audio && (end.audio == buf) == reuse);
        assert(end.len == (int)(8 * direct));
        assert(fabsf(((float *)end.audio)[2 * (1428 - 1) + 1]) > .1f);
        end.len = 0;
        assert(peq_finish(&af, &end, sizeof buf, NULL) == &end && !end.len);
        af.uninit(&af);
    }
    *feed_file = 0;
}

/* The last read can stop at any phase. Holding its last sample in the
 * detector used to put a steady quarter-rate tone over full scale. */
static void mix_edges(void) {
    const float wave[] = {.99f, 0, -.99f, 0};
    for (int nch = 1; nch <= 2; ++nch) {
        float buf[2 * 1024];
        for (int i = 0; i < 1024; ++i) {
            buf[nch*i] = .25f * wave[(i+1) % 4];
            buf[nch*i+nch-1] = wave[i % 4];
        }
        /* A short first read of a new mix must forget the old waveform.
         * Each channel is flat, so only the per-frame limiter is needed. */
        float flat[2 * 7];
        for (int i = 0; i < 7 * nch; ++i) flat[i] = i % nch ? -.5f : .25f;
        for (unsigned n = 1; n < 8; ++n) {
            mix_peak(buf, 1024, nch, 1);
            assert(mix_peak(flat, n, nch, 1) == 0);
        }
        unsigned at = 0;
        for (; at < 6 * MIX_BATCH; at += MIX_BATCH)
            mix_peak(buf + nch*at, 1024 - at, nch, !at);
        for (unsigned n = 1; n <= MIX_BATCH; ++n) {
            float peak = mix_peak(buf + nch*at, n, nch, 0);
            assert(fabsf(peak - .99f) < .001f);
            at += n;
        }
    }
}

/* Two identical loud tracks would overload halfway through. Preserve the pan
 * and get back to unity at the end of the mix, even within a short block. */
static void mix_peak_check(void) {
    af_instance a;
    float buf[2048];
    unlink(PEQ_ACTIVE);
    xfade_view(1000);
    peq_length = 10;
    for (int track_no = 0; track_no < 2; ++track_no) {
        track(&a, 48000);
        for (unsigned n = 0; n < (track_no ? 50000u : 480000u); n += 1024) {
            for (int i = 0; i < 2048; i += 2) buf[i] = 0.875f, buf[i+1] = -0.4375f;
            unsigned k = feed_play(&a, buf, n + 1024, 48000);
            for (unsigned i = 0; i < k; ++i) {
                float l = buf[2*i];
                assert(l <= 1 && buf[2*i+1] == -0.5f*l);
                if (track_no && n + i == 24000) assert(l > .9999f);
                if (!track_no || n + i >= 48000) assert(l == 0.875f);
            }
        }
        a.uninit(&a);
    }
    /* A quarter-rate cosine at 45 degrees peaks halfway between samples.
     * The two tracks separately fit, and even their mixed samples fit.
     * Check the reconstructed crest and the stereo gain at the midpoint. */
    xfade_view(1000);
    for (int track_no = 0; track_no < 2; ++track_no) {
        track(&a, 48000);
        for (unsigned n = 0; n < (track_no ? 50000u : 480000u); n += 1024) {
            for (int i = 0; i < 1024; ++i) {
                buf[2*i] = (i + 1) & 2 ? -.61f : .61f;
                buf[2*i+1] = -.5f * buf[2*i];
            }
            unsigned k = feed_play(&a, buf, n + 1024, 48000);
            for (unsigned i = 0; i < k; ++i) {
                float l = buf[2*i];
                assert(buf[2*i+1] == -.5f * l);
                if (track_no && n + i == 24000)
                    assert(fabsf(l) > .68f && fabsf(l) * sqrtf(2) <= 1);
                if (!track_no || n + i >= 48000) assert(fabsf(l) == .61f);
            }
        }
        a.uninit(&a);
    }
}
/* A fade of ms over a track of the given seconds: the hold's tail comes out in order, and the next track's first
 * ms mix it in at equal power. */
static void fade_check(float *buf, unsigned ms, unsigned seconds, int rate, int curve) {
    af_instance a, b;
    int length = peq_length;
    xfade_view(ms | curve);
    peq_length = seconds;
    /* Outgoing: untouched until the hold window (2 x fade + 2 s before the end), then half of each
     * block until the fade's length is held; what comes out is the track in order, nothing skipped. */
    track(&a, rate);
    unsigned n = 0, out = 0, held, m = 0, mixed = 0, hold = (seconds - 2 * ms / 1000 - 2) * rate;
    while (n < seconds * rate) {
        unsigned k = block(&a, buf, 1024, &n, 1, rate);
        /* Changing the curve after the first held block is for the next fade. */
        if (k < 1024 && n - 1024 == out) xfade_view(ms | (curve ^ XF_SMOOTH));
        if (n <= hold) assert(k == 1024);
        for (unsigned i = 0; i < k; ++i) assert(buf[2 * i] == (float)out++);
    }
    held = n - out;
    assert(held == (rate == 48000 ? ms * 48 : 720896)); /* 3.75 s at 192 kHz: what fits */
    a.uninit(&a);
    /* Incoming: its first fade mixed with the held tail, equal power (ch 1: 1 out, 0 in, so the
     * tail's gain), the tail's frames in order; then the track alone. Every frame comes out. */
    track(&b, rate);
    xfade_view(0); /* disabling the next fade must still finish the already held tail */
    while (m < held + rate) { /* the held tail, and a second of the track alone */
        unsigned start = m, k = block(&b, buf, 1024, &m, 0, rate);
        assert(k == 1024);
        for (unsigned i = 0; i < k; ++i, ++mixed) {
            if (mixed < held) {
                float p = (mixed + 0.5f) / held * 1.5707963f;
                float in = sinf(p), tail = cosf(p);
                if (curve) {
                    double power = sin(p) * sin(p);
                    power = power * power * (3 - 2 * power);
                    in = sqrt(power), tail = sqrt(1 - power);
                }
                assert(fabsf(buf[2 * i + 1] - tail) < 1e-5f);
                assert(fabsf(buf[2 * i] - ((start + i) * in + (out + mixed) * tail)) < rate / 96000.0f);
            } else
                assert(buf[2 * i] == (float)(start + i) && buf[2 * i + 1] == 0);
        }
    }
    /* Halfway the two are at equal power: cos^2 + sin^2 = 1, each at 0.707. */
    float p = (held / 2 + 0.5f) / held * 1.5707963f;
    assert(fabsf(cosf(p) - 0.70710678f) < 1e-3f);
    b.uninit(&b);
    peq_length = length;
}

/* A 12 s fade between a mono and a stereo track (from: the first one's channels), which wraps the ring too: stereo under
 * mono is each held frame's mean, mono under stereo is in both ears. */
static void mono_fade_check(float *buf, int from) {
    int length = peq_length, to = 3 - from;
    xfade_view(12000);
    peq_length = 60;
    for (unsigned next = 0, n = 0, out = 0; next < 2; ++next, n = 0) {
        int nch = next ? to : from;
        af_instance a = {0};
        af_data in = {0, 0, 48000, nch, 0x1d, 4};
        assert(peq_open(&a) == 1 && negotiate(&a, &in) == 1);
        while (n < (next ? 12u : 60u) * 48000) {
            for (int i = 0; i < 1000 * nch; ++i) buf[i] = next ? 0 : (n + i / nch) / scale; /* the ramp in each ear */
            n += 1000;
            peq_pts = n / 48000.0;
            af_data d = {buf, 1000 * nch * 4, 48000, nch, 0x1d, 4};
            assert(a.play(&a, &d) == &d);
            for (int i = 0; next && i < 1000 * nch; ++i) {
                unsigned at = n - 1000 + i / nch;
                assert(fabsf(buf[i] * scale - (out + at) * cosf((at + 0.5f) / (12 * 48000) * 1.5707963f)) < 1);
            }
            if (!next) out += d.len / 4 / nch;
        }
        assert(next || n - out == 12 * 48000);
        a.uninit(&a);
    }
    peq_length = length;
}

/* Change Mono Audio after Crossfade has stored stereo frames. Check both
 * the delayed part of the outgoing track and the overlap with the next. */
static void mono_tail(float *buf, int channels, volatile int *swap, int change) {
    af_instance a;
    xfade_view(1000);
    track(&a, 48000);
    unsigned n = 0, out = 0;
    while (n < 8 * 48000) out += block(&a, buf, 1024, &n, 1, 48000);
    *mono_file = 1;
    unsigned k = block(&a, buf, 1024, &n, 1, 48000);
    assert(k >= 240);
    for (unsigned i = 0; i < k; ++i) {
        float left = out + i, mid = (left + 1)*.5f, t = route_fraction(i, 48000);
        assert(fabsf(buf[2*i + *swap] - (left + (mid-left)*t)) < .1f);
        assert(fabsf(buf[2*i + !*swap] - (1 + (mid-1)*t)) < .1f);
        if (i >= 239) assert(buf[2*i] == mid && buf[2*i+1] == mid);
    }
    out += k;
    *mono_file = 0;
    while (n < 10 * 48000) {
        if (change && n == 440 * 1024) *swap ^= 1;
        out += block(&a, buf, 1024, &n, 1, 48000);
    }
    assert(n - out == 48000);
    a.uninit(&a);

    memset(&a, 0, sizeof a);
    af_data in = {0, 0, 48000, channels, 0x1d, 4};
    assert(peq_open(&a) == 1 && negotiate(&a, &in) == 1);
    for (n = 0; n < 48000; n += 1024) {
        int before = *swap;
        if (change) *swap ^= 1;
        int mode = *mono_file = 1 + n / 1024 % 3;
        for (int i = 0; i < 2048; ++i) buf[i] = i < channels * 1024 ? 0 : .75f;
        peq_pts = (n + 1024.0) / 48000;
        af_data data = {buf, 4096 * channels, 48000, channels, 0x1d, 4};
        assert(a.play(&a, &data) == &data && data.len == 4096 * channels);
        for (unsigned i = 0; i < 1024 && n + i < 48000; ++i) {
            unsigned at = n + i;
            float p = (at + .5f) / 48000 * 1.5707963f;
            float value = mode == 2 ? out + at : mode == 3 ? 1 : (out + at + 1) * .5f;
            float prev = mode == 1 ? 1 : mode == 2 ? (out + at + 1)*.5f : out + at;
            for (int c = 0; c < channels; ++c) {
                float from = n ? prev : channels == 1 ? value : c == before ? out + at : 1;
                float want = from + (value - from)*route_fraction(i, 48000);
                float tol = mode == 3 && i >= 239 ? 1e-5f : .5f;
                assert(fabsf(buf[channels*i+c]*scale - want*cosf(p)) < tol);
            }
            if (channels == 2 && (n || i >= 239)) assert(buf[2*i] == buf[2*i+1]);
            if (channels == 1) assert(buf[i + 1024] == .75f);
        }
    }
    *mono_file = 0;
    a.uninit(&a);
}

static void crossfade_check(void) {
    static float buf[2 * 1024];
    af_instance a, b;
    unlink(PEQ_ACTIVE); /* the defaults: bypass, so the filter leaves samples exact */
    fade_check(buf, 1000, 10, 48000, 0);
    fade_check(buf, 1000, 10, 48000, XF_SMOOTH);
    /* A 12 s fade holds 26 s of the track: more than the ring's 786,432 frames, so its head and reads wrap. */
    fade_check(buf, 12000, 60, 48000, 0);
    fade_check(buf, 5000, 30, 192000, 0);
    mono_fade_check(buf, 1);
    mono_fade_check(buf, 2);
    volatile int *swap = mapped_file(SWAP_FILE, sizeof *swap);
    for (int i = 0; i < 3; ++i) {
        *swap = i == 1;
        mono_tail(buf, 2, swap, i == 2);
        mono_tail(buf, 1, swap, i == 2);
    }
    *swap = 0;
    /* Night Listening was already following the left ear when the hold
     * began. Switching Mono off must reopen stereo once, on the delayed
     * samples, with the same gain in both ears throughout the slide. */
    clock_skew += 31;
    *lift_file = 1;
    *mono_file = 2;
    xfade_view(1000);
    track(&a, 48000);
    for (int b = 0; b < 4; ++b) {
        if (b == 1) *mono_file = 0;
        for (int i = 0; i < 1024; ++i) buf[2*i] = .04f, buf[2*i+1] = -.04f;
        assert(feed_play(&a, buf, 8*48000 + (b+1)*1024, 48000) == 512);
        for (int i = 0; i < 512; ++i) {
            float t = b < 2 ? 0 : b == 2 ? route_fraction(i, 48000) : 1;
            assert(buf[2*i] >= .04f && fabsf(buf[2*i+1] - buf[2*i]*(1-2*t)) < 1e-7f);
        }
    }
    a.uninit(&a);
    *lift_file = 0;
    clock_skew += 31;
    unsigned n = 0, out = 0, held, m = 0, mixed = 0;

    /* No fade asked (another album next, Crossfade off, Gapless off): every block whole. */
    xfade_view(0);
    track(&a, 48000);
    /* Let the unwatched visualizer tap settle before counting clock queries. */
    for (n = 0; n < 2 * 48000;) assert(block(&a, buf, 1024, &n, 1, 48000) == 1024);
    unsigned reads = clock_reads;
    for (n = 0; n < 10 * 48000;) assert(block(&a, buf, 1024, &n, 1, 48000) == 1024);
    assert(clock_reads == reads);
    a.uninit(&a);

    /* A seek while holding drops the held audio (it was left behind) and plays on whole. */
    xfade_view(1000);
    track(&a, 48000);
    for (n = 0; n < 9 * 48000;) block(&a, buf, 1024, &n, 1, 48000);
    n = 2 * 48000; /* back to 2 s */
    sought = 1;
    assert(block(&a, buf, 1024, &n, 1, 48000) == 1024 && buf[0] == 2 * 48000);
    sought = 0;
    a.uninit(&a);
    /* A seek from the last second to the start is no next track: nothing of the end is under it. */
    track(&a, 48000);
    for (n = 0; n < 465 * 1024;) block(&a, buf, 1024, &n, 1, 48000);
    n = 0;
    sought = 1;
    assert(block(&a, buf, 1024, &n, 0, 48000) == 1024 && buf[1] == 0 && buf[2 * 1023] == 1023 && buf[2 * 1023 + 1] == 0);
    sought = 0;
    a.uninit(&a);
    /* A tail followed by another rate plays at that rate, resampled: 48000 held frames
     * are 44100 frames out, the ramp 48000/44100 a frame, under the same equal-power gains.
     * Swap L/R must move both the held and the incoming track on the same block. */
    track(&a, 48000);
    for (n = out = 0; n < 10 * 48000;) {
        unsigned k = block(&a, buf, 1024, &n, 1, 48000);
        for (unsigned i = 0; i < k; ++i) assert(buf[2 * i] == (float)out++);
    }
    assert(n - out == 48000);
    a.uninit(&a);
    track(&b, 44100);
    for (m = mixed = 0; m < 2 * 44100;) {
        unsigned l = (m / 1024) & 1, r = 1 - l;
        *swap = (int)l;
        unsigned start = m, k = block(&b, buf, 1024, &m, 0, 44100);
        assert(k == 1024);
        for (unsigned i = 0; i < k; ++i, ++mixed) {
            if (start && i + 1 < 44100 / 200) {
                float x = start+i, y = 0, t = route_fraction(i, 44100);
                if (mixed < 44100) {
                    float p = (mixed + 0.5f) / 44100 * 1.5707963f;
                    y = cosf(p);
                    x = x*sinf(p) + (out + mixed*(48000.0f/44100))*y;
                }
                assert(fabsf(buf[2*i+l] - (y + (x-y)*t)) < .5f);
                assert(fabsf(buf[2*i+r] - (x + (y-x)*t)) < .5f);
                continue;
            }
            if (mixed < 44100) {
                float p = (mixed + 0.5f) / 44100 * 1.5707963f;
                assert(fabsf(buf[2 * i + r] - cosf(p)) < 1e-5f);
                assert(fabsf(buf[2 * i + l] - ((start + i) * sinf(p) + (out + mixed * (48000.0f / 44100)) * cosf(p))) < 0.5f);
            } else
                assert(buf[2 * i + l] == (float)(start + i) && buf[2 * i + r] == 0);
        }
    }
    *swap = 0;
    b.uninit(&b);
    /* A mono track next: each held frame's mean (ramp and level 1) under it, all of it. */
    track(&a, 48000);
    for (n = out = 0; n < 10 * 48000;) out += block(&a, buf, 1024, &n, 1, 48000);
    a.uninit(&a);
    memset(&b, 0, sizeof b);
    assert(peq_open(&b) == 1);
    af_data mono_in = {0, 0, 48000, 1, 0x1d, 4};
    assert(negotiate(&b, &mono_in) == 1);
    for (m = 0; m < 48000; m += 1024) {
        for (unsigned i = 0; i < 1024; ++i) buf[i] = 0;
        peq_pts = (m + 1024.0) / 48000;
        af_data d1 = {buf, 1024 * 4, 48000, 1, 0x1d, 4};
        assert(b.play(&b, &d1) == &d1 && d1.len == 1024 * 4);
        for (unsigned i = 0; i < 1024 && m + i < 48000; ++i)
            assert(fabsf(buf[i] * scale - (out + m + i + 1.0f) / 2 * cosf((m + i + 0.5f) / 48000 * 1.5707963f)) < 1);
    }
    b.uninit(&b);
    /* The flag clearing in the hold finishes it: in order, no jump, what is held mixed next. */
    xfade_view(1000);
    track(&a, 48000);
    for (n = out = 0; n < 10 * 48000;) {
        if (n >= 7 * 48000) xfade_view(0);
        unsigned k = block(&a, buf, 1024, &n, 1, 48000);
        for (unsigned i = 0; i < k; ++i) assert(buf[2 * i] == (float)out++);
    }
    a.uninit(&a);
    held = n - out;
    assert(held > 0 && held < 48000);
    track(&b, 48000);
    for (m = mixed = 0; mixed < held;) {
        unsigned k = block(&b, buf, 1024, &m, 0, 48000);
        for (unsigned i = 0; i < k && mixed < held; ++i, ++mixed) {
            float p = (mixed + 0.5f) / held * 1.5707963f;
            assert(fabsf(buf[2 * i + 1] - cosf(p)) < 1e-5f);
            assert(fabsf(buf[2 * i] - (mixed * sinf(p) + (out + mixed) * cosf(p))) < 1);
        }
    }
    b.uninit(&b);
    /* A stop since the hold began drops the tail, however soon the next track comes. */
    xfade_view(1000);
    track(&a, 48000);
    for (n = 0; n < 10 * 48000;) block(&a, buf, 1024, &n, 1, 48000);
    a.uninit(&a);
    xfade_view(1 << XF_STOPS);
    track(&b, 48000);
    m = 0;
    assert(block(&b, buf, 1024, &m, 0, 48000) == 1024 && buf[0] == 0 && buf[1] == 0);
    b.uninit(&b);
    xfade_view(1000);
    /* The same instance starting over at the end (a chain kept across the change) is the next track. */
    track(&a, 48000);
    for (n = 0; n < 10 * 48000;) block(&a, buf, 1024, &n, 1, 48000);
    peq_length = 30; /* the next track's, once the player has switched */
    m = 0;
    for (mixed = 0; m < 2 * 48000;) {
        unsigned start = m, k = block(&a, buf, 1024, &m, 0, 48000);
        assert(k == 1024);
        for (unsigned i = 0; i < k; ++i, ++mixed)
            if (mixed < 48000) assert(fabsf(buf[2 * i + 1] - cosf((mixed + 0.5f) / 48000 * 1.5707963f)) < 1e-5f);
            else assert(buf[2 * i] == (float)(start + i) && buf[2 * i + 1] == 0);
    }
    a.uninit(&a);
    peq_length = 10;
    /* Unknown length or position: no hold. */
    peq_length = 0;
    track(&a, 48000);
    for (n = 0; n < 10 * 48000;) assert(block(&a, buf, 1024, &n, 1, 48000) == 1024);
    a.uninit(&a);
    /* A 15 s fade, the longest: the hold wraps the ring; odd block sizes; order and the equal-power gain hold. */
    xfade_view(15000);
    peq_length = 60;
    static const unsigned sizes[] = {1024, 333, 17, 1000};
    unsigned j = 0;
    track(&a, 48000);
    for (n = out = 0; n < 60 * 48000;) {
        unsigned k = block(&a, buf, sizes[j++ % 4], &n, 1, 48000);
        for (unsigned i = 0; i < k; ++i) assert(buf[2 * i] == (float)out++);
    }
    held = n - out;
    a.uninit(&a);
    track(&b, 48000);
    for (m = mixed = 0; mixed < held;) {
        unsigned k = block(&b, buf, sizes[j++ % 4], &m, 0, 48000);
        for (unsigned i = 0; i < k && mixed < held; ++i, ++mixed)
            assert(fabsf(buf[2 * i + 1] - cosf((mixed + 0.5f) / held * 1.5707963f)) < 1e-5f);
    }
    block(&b, buf, 1024, &m, 0, 48000);
    assert(!xf_ring); /* the mix done: the ring goes back */
    b.uninit(&b);
    peq_length = 10;
    /* DSD (or a format the filter leaves alone) after a hold drops the tail and gives the ring back. */
    xfade_view(1000);
    track(&a, 48000);
    for (n = 0; n < 10 * 48000;) block(&a, buf, 1024, &n, 1, 48000);
    a.uninit(&a);
    assert(xf_ring);
    memset(&b, 0, sizeof b);
    assert(peq_open(&b) == 1);
    af_data raw = {0, 0, 48000, 2, 64, 4};
    assert(negotiate(&b, &raw) == 1 && !((player_state *)b.setup)->dsp.channels);
    af_data d = {buf, 1024 * 8, 48000, 2, 64, 4};
    assert(b.play(&b, &d) == &d && !xf_ring);
    b.uninit(&b);
    xfade_view(0);
    peq_pts = -1;
}

/* Mono Audio (peq_player.c play): demo's MONO_FILE, looked for once a second of audio; set, each
 * stereo frame plays the mean or the selected channel in both ears, even with Swap L/R. */
static void mono_check(void) {
    static float buf[2 * 1024];
    af_instance a;
    volatile int *f = mapped_file(MONO_FILE, sizeof *f), *swap = mapped_file(SWAP_FILE, sizeof *swap);
    *swap = 1;
    *f = 1;
    unlink(PEQ_ACTIVE); /* bypass */
    track(&a, 48000);
    unsigned n = 0, k = 0;
    for (int i = 0; i < 60; ++i) k = block(&a, buf, 1024, &n, -1, 48000); /* found within a second */
    for (unsigned i = 0; i < k; ++i) assert(buf[2 * i] == buf[2 * i + 1] && buf[2 * i] == (n - k + i - 1.0f) * 0.5f);
    for (int mode = 2; mode <= 3; ++mode) {
        *f = mode;
        k = block(&a, buf, 1024, &n, -1, 48000);
        assert(k == 1024);
        for (unsigned i = 0; i < k; ++i) {
            float l = n-k+i, want = mode == 2 ? l : -1;
            float from = mode == 2 ? (l-1)*.5f : l;
            assert(buf[2*i] == buf[2*i+1]);
            assert(fabsf(buf[2*i] - (from + (want-from)*route_fraction(i, 48000))) < .02f);
            if (i >= 239) assert(buf[2*i] == want);
        }
    }
    *f = 0;
    for (int flip = 1; flip >= 0; --flip) {
        *swap = flip;
        k = block(&a, buf, 1024, &n, -1, 48000);
        for (unsigned i = 0; i < k; ++i) {
            float t = route_fraction(i, 48000), l = n-k+i;
            assert(fabsf(buf[2*i+flip] - (-1 + (l+1)*t)) < .02f);
            assert(fabsf(buf[2*i+1-flip] - (flip ? -1 : l - (l+1)*t)) < .02f);
            if (i >= 239) assert(buf[2*i+flip] == l && buf[2*i+1-flip] == -1);
        }
    }
    a.uninit(&a);
    unlink(MONO_FILE);
    unlink(SWAP_FILE);
    peq_pts = -1;
}

/* What the tap says of the song (docs/internals.md#airplay-sender): four blocks from `from` seconds into it, a tone of
 * its own in each ear. After a jump the ring holds the new place alone, from jump_seq. */
static void cast_song(cast_tap *t, af_instance *af, int rate, double from, unsigned jump) {
    static float a[2048];
    unsigned at = t->seq, jumps = t->jumps + !!jump; /* jump 2: with no seek mark */
    int seek = jump == 1 && t->id == (unsigned)((player_state *)af->setup)->id; /* a skip has no mark */
    for (int b = 0; b < 4; ++b) {
        sought = seek && !b;
        for (int i = 0; i < 1024; ++i) {
            double s = 6.283185307179586 * (from + (double)(b * 1024 + i) / rate);
            a[2 * i] = 0.5f * (float)sin(441 * s), a[2 * i + 1] = 0.25f * (float)cos(1000 * s);
        }
        t->want = CAST_CLOCK(now_ns());
        peq_pts = from + (b + 1) * 1024.0 / rate;
        af_data d = {a, sizeof a, rate, 2, 0x1d, 4};
        assert(af->play(af, &d) == &d);
        assert(t->jumps == jumps && (!jump || t->jump_seq == at));
        assert(t->id == (unsigned)((player_state *)af->setup)->id && t->pts_ms == (int)(peq_pts * 1000) && !t->dsd);
    }
    assert(fabs(t->seq - at - 4096.0 * CAST_RATE / rate) < 64);
    for (unsigned i = rate == CAST_RATE ? 0 : 64; jump && i < t->seq - at; ++i) { /* past the resampler's run-in */
        double s = 6.283185307179586 * (from + (double)i / CAST_RATE);
        short *got = t->ring[(at + i) & (CAST_RING - 1)];
        assert(fabs(got[0] - 16384 * sin(441 * s)) < 8 && fabs(got[1] - 8192 * cos(1000 * s)) < 8);
    }
}
static void cast_song_check(cast_tap *t) {
    af_instance a;
    peq_length = 100;
    const int rates[] = {44100, 48000, 96000};
    for (unsigned r = 0; r < sizeof rates / sizeof *rates; ++r) {
        int rate = rates[r];
        double played = 4096.0 / rate;
        track(&a, rate);
        cast_song(t, &a, rate, 97.6, 1); /* a skip: the song before was not near its end */
        unsigned id = t->id;
        a.uninit(&a);
        track(&a, rate);
        cast_song(t, &a, rate, 0, 0); /* within 2.5 s of the end: it ran into this one */
        assert(t->id != id);
        id = t->id;
        cast_song(t, &a, rate, played + 0.6, 0); /* a long packet's position is no seek */
        cast_song(t, &a, rate, 50, 1);
        cast_song(t, &a, rate, 50 + played - 0.1, 1); /* back a little */
        /* The app quiet for a second, which hides any seek from it: its return is a jump. */
        static float quiet[2048];
        t->want = CAST_CLOCK(now_ns()) - CAST_STALE_PLAYER;
        for (int b = 0; b <= (rate + 1023) / 1024; ++b) feed_play(&a, quiet, 60 * rate + b * 1024, rate);
        cast_song(t, &a, rate, 70, 2);
        assert(t->id == id);
        cast_song(t, &a, rate, 97.4 - played, 1);
        a.uninit(&a);
        track(&a, rate);
        cast_song(t, &a, rate, 0, 1); /* more than 2.5 s before the end: a skip */
        a.uninit(&a);
    }
    unsigned seq = t->seq;
    track(&a, 7999); /* a song the filter leaves alone, as DSD */
    float pass[2] = {0.5f, 0.5f};
    af_data d = {pass, sizeof pass, 7999, 2, 0x1d, 4};
    assert(a.play(&a, &d) == &d && t->dsd == 1 && t->seq == seq);
    a.uninit(&a);
    /* Muted, the Q2 leaves the EQ out, so the speaker gets the song without it; with the sound back it starts from rest. */
    peq_preset p = active(-3, 6);
    peq_dsp ref;
    peq_reset(&ref, CAST_RATE, 2, &p);
    track(&a, CAST_RATE);
    t->mute = 0;
    same(&a, &ref, CAST_RATE, 2);
    t->mute = 1;
    cast_song(t, &a, CAST_RATE, 50, 1);
    t->mute = 0;
    peq_reset(&ref, CAST_RATE, 2, &p);
    same(&a, &ref, CAST_RATE, 2);
    a.uninit(&a);
    unlink(PEQ_ACTIVE);
}

/* Start casting with a full hold, or partway through its cross-rate mix.
 * A hard left source must reach the speaker in order at its original level,
 * even though the room has already put some of it in the right ear. */
static void cast_tail(cast_tap *t, int rate, int during_mix) {
    af_instance a;
    float buf[2048];
    t->mute = 0, t->volume = -1;
    *feed_file = FEED_SURROUND | (ROOM_SPATIAL << ROOM_SHIFT) | SMART;
    peq_length = 10;
    xfade_view(1000);
    track(&a, rate);
    unsigned held = 0;
    for (int blocks = 220; blocks; --blocks) {
        for (int i = 0; i < 1024; ++i) buf[2*i] = .25f, buf[2*i+1] = 0;
        t->want = CAST_CLOCK(now_ns());
        if (!during_mix && blocks == 10) t->mute = 1;
        unsigned seq = t->seq;
        unsigned k = feed_play(&a, buf, 10*rate - (blocks-1)*1024, rate);
        held += 1024 - k;
        if (blocks == 11) assert(fabsf(buf[1]) > .001f);
        if (!t->mute) continue;
        assert(t->seq > seq);
        for (unsigned i = 0; i < 2*k; ++i) assert(!buf[i]);
        unsigned run_in = rate != CAST_RATE && blocks == 10 ? 64 : 0;
        for (; seq != t->seq; ++seq) {
            short *p = t->ring[seq & (CAST_RING-1)];
            assert(!p[1]);
            if (run_in) --run_in;
            else assert(abs(p[0]-8192) <= 2);
        }
    }
    assert(held == (unsigned)rate);
    a.uninit(&a);
    xfade_view(0);
    track(&a, CAST_RATE);
    for (unsigned n = 0; n < CAST_RATE; n += 1024) {
        memset(buf, 0, sizeof buf);
        if (n == 10*1024) t->mute = 1;
        if (!during_mix && n == 30*1024) t->mute = 0; /* hear the part held while muted */
        t->want = CAST_CLOCK(now_ns());
        unsigned seq = t->seq;
        assert(feed_play(&a, buf, n + 1024, CAST_RATE) == 1024 && t->seq == seq + 1024);
        if (!t->mute) {
            if (n < 40*1024) assert(fabsf(buf[1]) > .001f);
            continue;
        }
        for (unsigned i = 0; i < 1024; ++i) {
            assert(!buf[2*i] && !buf[2*i+1]);
            short *p = t->ring[(seq+i) & (CAST_RING-1)];
            float gain = n+i < CAST_RATE ? cosf(1.5707963f*(n+i+.5f)/CAST_RATE) : 0;
            assert(!p[1] && fabsf(p[0]-8192*gain) <= 2);
        }
    }
    a.uninit(&a);
    assert(!xf_ring && !xf_extra);
    *feed_file = 0;
}

/* Mute before the hold and return on its second block. The first local
 * samples should be the room's delay, followed by its attenuated signal. */
static void cast_before_hold(cast_tap *t) {
    af_instance a;
    float buf[2048];
    *feed_file = FEED_SURROUND | (ROOM_DIRECT << ROOM_SHIFT);
    peq_length = 10;
    xfade_view(1000);
    track(&a, CAST_RATE);
    for (int i = 0; i < 14; ++i) {
        for (int j = 0; j < 1024; ++j) buf[2*j] = .25f, buf[2*j+1] = 0;
        t->mute = i == 1 || i == 2;
        t->want = CAST_CLOCK(now_ns());
        unsigned seq = t->seq;
        unsigned k = feed_play(&a, buf, 6*CAST_RATE + (i-1)*1024, CAST_RATE);
        assert(k == (i < 2 ? 1024 : 512));
        if (t->mute) assert(t->ring[seq & (CAST_RING-1)][0] == 8192);
        if (i == 3) for (unsigned j = 0; j < 2*k; ++j) assert(!buf[j]);
    }
    assert(fabsf(buf[0] - .1253f) < .0001f);
    xfade_view(0);
    sought = 1;
    feed_play(&a, buf, 1024, CAST_RATE);
    sought = 0;
    a.uninit(&a);
    *feed_file = 0;
}

/* Compare the returning headphones with uninterrupted playback. Both
 * a short mute and a mute longer than the hold end at the same sample. */
static void cast_return(cast_tap *t) {
    static float reference[48][2048];
    float buf[2048];
    af_instance a;
    active(-6, 3);
    *feed_file = FEED_SURROUND | (ROOM_DIRECT << ROOM_SHIFT);
    peq_length = 10;
    for (int pass = 0; pass < 3; ++pass) {
        *lift_file = 2;
        xfade_view(1000);
        track(&a, CAST_RATE);
        int start = pass == 1 ? 140 : pass == 2 ? 96 : 152;
        for (int i = 0; i < 200; ++i) {
            for (int j = 0; j < 1024; ++j) buf[2*j] = .03125f, buf[2*j+1] = 0;
            t->mute = i >= start && i < 152;
            t->want = CAST_CLOCK(now_ns());
            unsigned seq = t->seq;
            sought = !i;
            unsigned k = feed_play(&a, buf, 5*CAST_RATE + (i+1)*1024, CAST_RATE);
            if (t->mute) {
                assert(k && t->seq == seq+k && !buf[0] && !buf[1]);
                short *p = t->ring[seq & (CAST_RING-1)];
                assert(p[0] == 1024 && !p[1]);
            } else if (i >= 152) {
                assert(k == 1024 && buf[0] > 0 && buf[0] < .03125f);
                if (!pass) memcpy(reference[i-152], buf, sizeof buf);
                else assert(!memcmp(reference[i-152], buf, sizeof buf));
            }
        }
        xfade_view(0);
        *lift_file = 0;
        sought = 1;
        feed_play(&a, buf, 1024, CAST_RATE);
        sought = 0;
        a.uninit(&a);
    }
    *feed_file = 0;
    unlink(PEQ_ACTIVE);
}

/* Both versions of a short fade fit in one allocation. Lengthen it
 * after the ring wraps and check the position on both outputs. */
static void cast_storage(cast_tap *t) {
    af_instance a;
    float buf[2048];
    active(-6, 0);
    peq_length = 10;
    track(&a, CAST_RATE);
    t->mute = 0;
    xfade_view(10000);
    left = 1; /* no space for the second ring, play the whole block with EQ */
    for (int i = 0; i < 2048; ++i) buf[i] = .25f;
    assert(feed_play(&a, buf, 1024, CAST_RATE) == 1024 && !xf_ring && !xf_extra);
    assert(fabsf(buf[0] - .25f*powf(10, -.3f)) < 1e-6f);
    xfade_view(5000);
    unsigned out = 0;
    for (unsigned n = 0; n < 430*1024; n += 1024) {
        if (n == 400*1024) {
            assert(xf_ring && !xf_extra);
            xfade_view(10000);
            left = 0; /* cannot grow yet, retain the existing hold */
        }
        if (n == 410*1024) t->mute = 1;
        t->want = CAST_CLOCK(now_ns());
        unsigned seq = t->seq;
        for (unsigned i = 0; i < 2048; ++i) buf[i] = (n+i/2)*0x1p-20f;
        unsigned k = feed_play(&a, buf, n + 2048, CAST_RATE);
        if (n > 400*1024) assert(xf_extra);
        assert(t->seq == seq+k);
        for (unsigned i = 0; i < k; ++i, ++out) {
            float level = out*0x1p-20f;
            if (!t->mute) level *= powf(10, -.3f);
            assert(fabsf(t->ring[(seq+i) & (CAST_RING-1)][0] - 32768*level) <= 2);
        }
    }
    xfade_view(0);
    sought = 1;
    assert(feed_play(&a, buf, 1024, CAST_RATE) == 1024 && !xf_ring && !xf_extra);
    sought = 0;
    a.uninit(&a);
    unlink(PEQ_ACTIVE);
}

/* AirPlay's tap (peq_player.c cast_live, cast_copy): CAST_FILE found within a second of audio; while the
 * app beats, what plays goes to the ring at CAST_RATE, 16-bit, and mute silences the Q2's own output;
 * a stale beat gives the sound back and writes nothing; another rate is resampled at unity gain. */
static void cast_check(void) {
    static float buf[2 * 1024];
    af_instance a;
    cast_tap *t = mapped_file(CAST_FILE, sizeof(cast_tap));
    t->magic = CAST_MAGIC, t->size = sizeof *t, t->mute = 1, t->want = CAST_CLOCK(now_ns());
    unlink(PEQ_ACTIVE); /* bypass */
    track(&a, CAST_RATE);
    unsigned n = 0, k = 0;
    /* An incompatible tap or a truncated one must not mute the player. Check the
     * declared size independently of the file length, then repair both in place. */
    for (int cut = 0; cut < 3; ++cut) {
        t->size = cut ? sizeof *t : sizeof *t - 1;
        if (cut) assert(!truncate(CAST_FILE, cut == 1 ? 4096 : sizeof *t - 1));
        for (int i = 0; i < 60; ++i) k = block(&a, buf, 1024, &n, 0.25f, CAST_RATE);
        assert(!t->seq);
        for (unsigned i = 0; i < k; ++i) assert(buf[2 * i] == (float)(n - k + i) && buf[2 * i + 1] == 0.25f);
    }
    assert(!truncate(CAST_FILE, sizeof *t));
    for (int i = 0; i < 60; ++i) k = block(&a, buf, 1024, &n, 0.25f, CAST_RATE); /* found within a second */
    assert(t->seq && t->seq % 1024 == 0 && t->seq < n);
    for (unsigned i = 1; i <= 1024; ++i) assert(t->ring[(t->seq - i) & (CAST_RING - 1)][1] == 8192);
    for (unsigned i = 0; i < 2 * k; ++i) assert(buf[i] == 0); /* muted */
    /* Non-finite samples are silent. Large finite ones saturate, even past int range. */
    float extremes[] = {NAN, INFINITY, -INFINITY, -0.f, 1e20f, -1e20f, .5f, -.5f};
    const short expected[] = {0, 0, 0, 0, 32767, -32768, 16384, -16384};
    memcpy(buf, extremes, sizeof extremes);
    unsigned at = t->seq;
    feed_play(&a, buf, n += 1024, CAST_RATE);
    assert(!memcmp(t->ring[at], expected, sizeof expected));
    *feed_file = 2 | SMART | DYNAMICS_HIGH; /* a speaker gets the song without the stereo effects */
    for (int i = 0; i < 4; ++i) {
        for (unsigned j = 0; j < 1024; ++j) buf[2 * j] = 0.25f, buf[2 * j + 1] = 0;
        feed_play(&a, buf, n += 1024, CAST_RATE);
    }
    for (unsigned i = 1; i <= 1024; ++i) assert(t->ring[(t->seq - i) & (CAST_RING - 1)][0] == 8192 && !t->ring[(t->seq - i) & (CAST_RING - 1)][1]);
    /* The speaker takes the song with Surround and the stereo effects on. The muted block lets their room and
     * history go (stereo_reset), so when the speaker lets go the Q2 plays silence, not the tail of what played. */
    t->mute = 0, t->volume = -1;
    /* Until it mutes the Q2, the app hears the sound ahead of a software volume, whose room would clip its 16 bits. */
    peq_volume = 0.5f;
    for (int i = 0; i < 20; ++i) {
        for (unsigned j = 0; j < 1024; ++j) buf[2 * j] = -(buf[2 * j + 1] = 0.9f * sinf(0.3f * (n + j)));
        t->want = CAST_CLOCK(now_ns());
        feed_play(&a, buf, n += 1024, CAST_RATE);
        for (unsigned j = 0; j < 2048; ++j) assert(fabsf(buf[j]) <= 1);
    }
    active(0, 6); /* nor may the EQ's peaks: its limiter holds them at full scale too, not at the volume's room */
    *feed_file = 0;
    a.uninit(&a);
    track(&a, CAST_RATE);
    for (int i = 0; i < 20; ++i) {
        for (unsigned j = 0; j < 1024; ++j) buf[2 * j] = buf[2 * j + 1] = 0.9f * sinf(6.2831853f * 1000 / CAST_RATE * (n + j));
        t->want = CAST_CLOCK(now_ns());
        feed_play(&a, buf, n += 1024, CAST_RATE);
        float top = 0;
        for (unsigned j = 0; j < 2048; ++j) top = fmaxf(top, fabsf(buf[j]));
        assert(top <= 1 && top > 0.99f);
    }
    unlink(PEQ_ACTIVE);
    for (int i = 0; i < 100; ++i) { /* the limiter's release */
        memset(buf, 0, sizeof buf);
        t->want = CAST_CLOCK(now_ns());
        feed_play(&a, buf, n += 1024, CAST_RATE);
    }
    a.uninit(&a);
    track(&a, CAST_RATE);
    peq_volume = 1;
    *feed_file = FEED_SURROUND | SMART | DYNAMICS_HIGH;
    for (int i = 0; i < 20; ++i) {
        for (unsigned j = 0; j < 1024; ++j) buf[2 * j] = buf[2 * j + 1] = 0.5f * sinf(0.05f * (n + j));
        t->want = CAST_CLOCK(now_ns());
        feed_play(&a, buf, n += 1024, CAST_RATE);
    }
    assert(((player_state *)a.setup)->stereo.room); /* the room is on: its tail is what a kept room would play */
    t->mute = 1;
    for (unsigned j = 0; j < 1024; ++j) buf[2 * j] = buf[2 * j + 1] = 0.5f * sinf(0.05f * (n + j));
    t->want = CAST_CLOCK(now_ns());
    feed_play(&a, buf, n += 1024, CAST_RATE);
    for (unsigned j = 0; j < 2048; ++j) assert(buf[j] == 0);
    assert(!((player_state *)a.setup)->stereo.room);
    t->mute = 0;
    for (int i = 0; i < 2; ++i) {
        memset(buf, 0, sizeof buf);
        t->want = CAST_CLOCK(now_ns());
        feed_play(&a, buf, n += 1024, CAST_RATE);
        for (unsigned j = 0; j < 2048; ++j) assert(buf[j] == 0);
    }
    *feed_file = 0;
    memset(buf, 0, sizeof buf); /* the room fades out and goes */
    t->want = CAST_CLOCK(now_ns());
    feed_play(&a, buf, n += 1024, CAST_RATE);
    *lift_file = 2; /* nor lifted, from the block the mute starts in: 0.02 stays */
    for (int i = 0; i < 100; ++i) {
        for (unsigned j = 0; j < 2048; ++j) buf[j] = 0.0200042725f;
        t->mute = i == 99, t->volume = -1; /* until then the Q2 plays too, its lift up */
        t->want = CAST_CLOCK(now_ns());
        feed_play(&a, buf, n += 1024, CAST_RATE);
        assert(i != 98 || buf[0] > 0.03f);
    }
    assert(t->ring[(t->seq - 1) & (CAST_RING - 1)][0] >= 655 && t->ring[(t->seq - 1) & (CAST_RING - 1)][0] <= 656);
    *lift_file = 0;
    unsigned seq = t->seq;
    t->want = CAST_CLOCK(now_ns()) + 50; /* a beat landed after demo read the clock: still a live app */
    block(&a, buf, 1024, &n, 0.25f, CAST_RATE);
    assert(t->seq == seq + 1024);
    seq = t->seq;
    t->want = CAST_CLOCK(now_ns()) - CAST_STALE_PLAYER; /* the app stopped beating */
    t->volume = 40; /* demo still at the speaker's level: silent */
    k = block(&a, buf, 1024, &n, 0.25f, CAST_RATE);
    assert(t->seq == seq && buf[1] == 0 && buf[2 * k - 1] == 0);
    t->volume = -1; /* the earphones' level back */
    k = block(&a, buf, 1024, &n, 0.25f, CAST_RATE);
    assert(t->seq == seq && buf[1] == 0.25f && buf[2 * k - 1] == 0.25f);
    a.uninit(&a);
    t->want = CAST_CLOCK(now_ns());
    track(&a, 48000);
    n = 0;
    for (int i = 0; i < 60 && t->seq == seq; ++i) block(&a, buf, 1024, &n, 0.25f, 48000); /* idle: a second */
    assert(t->seq != seq);
    /* Growing the resampler buffer fails once. The missed block must
     * publish nothing and the retry must preserve the .25 history. */
    static float large[2 * 8192];
    seq = t->seq;
    left = 0;
    assert(block(&a, large, 8192, &n, .5f, 48000) == 8192 && left == -1 && t->seq == seq);
    unsigned from = n;
    assert(block(&a, large, 8192, &n, .25f, 48000) == 8192);
    for (int i = 8; i < 47; ++i) block(&a, buf, 1024, &n, 0.25f, 48000); /* 1 s */
    unsigned got = t->seq - seq, want = (n - from) * 441u / 480; /* at CAST_RATE */
    assert(got + 2 >= want && got <= want + 2);
    for (unsigned i = 0; i < got; ++i) { /* each frame of it: none took a tap past the kernel's ends */
        short level = t->ring[(seq + i) & (CAST_RING - 1)][1];
        assert(level >= 8192 - 2 && level <= 8192 + 2);
    }
    a.uninit(&a);
    /* No memory for a new rate's kernel. Local playback is unaffected,
     * and the speaker must not get samples at the old rate. */
    track(&a, 96000);
    t->mute = 0;
    t->want = CAST_CLOCK(now_ns());
    seq = t->seq;
    n = 0;
    left = 0;
    assert(block(&a, buf, 1024, &n, .25f, 96000) == 1024 && left == -1 && t->seq == seq);
    for (int i = 0; i < 1024; ++i) assert(buf[2*i] == (float)i && buf[2*i+1] == .25f);
    a.uninit(&a);
    track(&a, 48000);
    n = 0;
    assert(block(&a, buf, 1024, &n, .25f, 48000) == 1024 && t->seq > seq);
    a.uninit(&a);
    /* A speaker gets the crossfade as the jack does: while the last second is held only what is put out, at the song's own
     * speed, then the two songs mixed, and no jump between them. */
    unsigned jumps = 0;
    t->mute = 0, t->volume = -1;
    xfade_view(1000);
    peq_length = 10;
    for (int next = 0; next < 2; ++next) {
        track(&a, CAST_RATE);
        for (n = 0; n < (next ? 1u : 10u) * CAST_RATE;) {
            for (int i = 0; i < 2048; ++i) buf[i] = next ? 0 : 0.25f;
            t->want = CAST_CLOCK(now_ns());
            seq = t->seq;
            k = feed_play(&a, buf, n += 1024, CAST_RATE);
            if (n == 1024 && !next) jumps = t->jumps;
            assert(t->seq == seq + k && t->jumps == jumps);
            for (unsigned i = 0; i < k; ++i) assert(abs(t->ring[(seq + i) & (CAST_RING - 1)][0] - (int)lrintf(buf[2 * i] * 32768)) <= 1);
            assert(!next || n > 30000 || buf[0] > 0.1f);
        }
        a.uninit(&a);
    }
    cast_tail(t, CAST_RATE, 0);
    cast_tail(t, 48000, 0);
    cast_tail(t, 48000, 1);
    cast_before_hold(t);
    cast_return(t);
    cast_storage(t);
    cast_song_check(t);
    t->want = CAST_CLOCK(now_ns()) - CAST_STALE_PLAYER; /* the filter keeps its map: the app gone */
    munmap(t, sizeof *t);
    unlink(CAST_FILE);
    peq_pts = -1;
}

/* The 16-bit converter's rounding (peq_player.c s16, tools/peq.py PCM16): whole steps play as they are, what falls
 * between two averages out to where it was, which rounding alone doesn't, and full scale is held. */
short s16(float x);
static void s16_check(void) {
    for (int i = -32768; i < 32768; ++i) assert(s16(i / 32768.0f) == i);
    double sum = 0;
    for (int i = 0; i < 65536; ++i) sum += s16(100.25f / 32768);
    assert(fabs(sum / 65536 - 100.25) < 0.02);
    for (int i = 0; i < 4096; ++i) assert(s16(0.99999f) >= 32766 && s16(-0.99999f) <= -32766);
    assert(s16(1.5f) == 32767 && s16(-1.5f) == -32768 && !s16(__builtin_nanf("")));
}

/* One sample past any sound, as a damaged float file has, is silence and no more: every sample after it plays as if it
 * had been 0, whichever filter runs, through the EQ's memory, the limiters' and the next track's. */
static void past_sound_check(void) {
    enum { N = 44100, AT = 3000 };
    static float in[2 * N], got[2][2 * N];
    static const float bad[] = { 3.4e38f, -3.4e38f, 1e30f, 1e6f, INFINITY, -INFINITY, NAN };
    for (int i = 0; i < N; ++i) in[2 * i] = 0.9f * sinf(i * 0.1f), in[2 * i + 1] = in[2 * i] / 2;
    active(0, 6);
    for (unsigned b = 0; b < sizeof bad / sizeof *bad; ++b) {
        for (int k = 0; k < 2; ++k) {
            memcpy(got[k], in, sizeof in);
            got[k][2 * AT] = k ? bad[b] : 0;
            af_instance a;
            track(&a, 44100);
            for (int at = 0; at + 1024 <= N; at += 1024) {
                if (at == 20 * 1024) a.uninit(&a), track(&a, 44100); /* the next track */
                feed_play(&a, got[k] + 2 * at, 0, 44100);
            }
            for (int i = 0; i < 100; ++i) { /* the limiter's release, so the next play starts from rest */
                float quiet[2048] = {0};
                feed_play(&a, quiet, 0, 44100);
            }
            a.uninit(&a);
        }
        assert(!memcmp(got[0], got[1], sizeof got[0]));
    }
    unlink(PEQ_ACTIVE);
    /* Crossfade alone sees both tracks before any other filter checks the samples. */
    int length = peq_length;
    peq_length = 10;
    af_instance a;
    xfade_view(1000);
    track(&a, 48000);
    for (int k = 0; k < 2; ++k) {
        for (int i = 0; i < 1024; ++i) in[2 * i] = 3.4e38f, in[2 * i + 1] = 0;
        assert(feed_play(&a, in, 9 * 48000 + k * 1024, 48000) == 512);
    }
    a.uninit(&a);
    xfade_view(0);
    track(&a, 48000);
    for (int i = 0; i < 1024; ++i) in[2 * i] = 0, in[2 * i + 1] = -3.4e38f;
    feclearexcept(FE_INVALID | FE_OVERFLOW | FE_UNDERFLOW);
    assert(feed_play(&a, in, 1024, 48000) == 1024);
    assert(!fetestexcept(FE_INVALID | FE_OVERFLOW | FE_UNDERFLOW));
    for (int i = 0; i < 2048; ++i) assert(in[i] == 0);
    a.uninit(&a);
    peq_length = length;
    /* The shared gain lets go of any peak, including one whose reciprocal would be subnormal. */
    static const float tops[] = { 1.5f, 1e6f, 1e37f, 3.4e38f, INFINITY };
    for (unsigned t = 0; t < sizeof tops / sizeof *tops; ++t) {
        feclearexcept(FE_UNDERFLOW);
        float held = 0, release = 1 - 10.0f / 44100, gain = peak_gain(&held, tops[t], release, 0, 0);
        assert(!fetestexcept(FE_UNDERFLOW));
        if (tops[t] >= 0x1p126f) assert(gain == 0);
        else assert(gain > 0 && gain < 1 && tops[t] * gain <= 1);
        for (int i = 0; i < 2 * 44100; ++i) gain = peak_gain(&held, 0.25f, release, 0, 0);
        assert(gain > 0.99f);
    }
}

/* The EQ's limiter (peq_player.c eq_limit): a boosted tone stays under full scale with its shape and both
 * channels' ratio, however the blocks are cut; one that fits, or that the volume after the EQ brings under
 * it, plays as filtered; and with the EQ off what is over full scale is left alone. */
static void eq_limit_check(void) {
    enum { N = 44100 };
    static float in[2 * N], got[2][2 * N];
    static peq_dsp ref;
    af_instance a;
    for (int i = 0; i < N; ++i) in[2 * i] = 0.9f * sinf(i * 6.2831853f * 1000 / 44100), in[2 * i + 1] = in[2 * i] / 2;
    peq_preset p = active(0, 6);
    for (int cut = 0; cut < 2; ++cut) {
        memcpy(got[cut], in, sizeof in);
        track(&a, 44100);
        for (int at = 0, n; at < N; at += n) {
            n = cut ? 1 + at % 777 : 1024;
            if (n > N - at) n = N - at;
            af_data d = {got[cut] + 2 * at, n * 8, 44100, 2, 0x1d, 4};
            assert(a.play(&a, &d) == &d && d.len == n * 8);
        }
        /* Quiet for the limiter's release, so the next play starts from rest. */
        for (int i = 0; i < 100; ++i) {
            float quiet[2048] = {0};
            feed_play(&a, quiet, 0, 44100);
        }
        a.uninit(&a);
    }
    assert(!memcmp(got[0], got[1], sizeof got[0]));
    double sum = 0, peak = 0;
    for (int i = 0; i < N; ++i) {
        assert(fabsf(got[0][2 * i]) <= 1 && fabsf(got[0][2 * i + 1] * 2 - got[0][2 * i]) < 1e-5f);
        if (i >= N / 2) sum += got[0][2 * i] * (double)got[0][2 * i], peak = fmax(peak, fabsf(got[0][2 * i]));
    }
    assert(peak > 0.99 && fabs(sqrt(sum / (N - N / 2)) / peak - 0.7071) < 0.01); /* a sine still: a clipped one is 0.83 */
    for (int kind = 0; kind < 3; ++kind) { /* fits; brought under by the volume; the EQ off */
        if (kind == 2) unlink(PEQ_ACTIVE);
        track(&a, 44100);
        peq_volume = kind == 1 ? 0.5f : 1;
        peq_reset(&ref, 44100, 2, &p);
        for (int at = 0; at + 1024 <= N; at += 1024) {
            float x[2048], y[2048];
            for (int i = 0; i < 2048; ++i) x[i] = y[i] = in[2 * at + i] * (kind == 0 ? 0.5f : kind == 1 ? 1.0f : 1.5f);
            feed_play(&a, x, 0, 44100);
            if (kind < 2) peq_process(&ref, y, 1024);
            assert(!memcmp(x, y, sizeof x));
        }
        a.uninit(&a);
    }
    peq_volume = 1;
    /* A stack of valid boosts can exceed one million even with Auto
     * at its full cut. Limit both channels using the actual peak. */
    peq_default(&p);
    p.bypass = 0;
    p.automatic = 1;
    for (int i = 0; i < p.count; ++i) p.bands[i] = (peq_band){1, 0, 1000, 24, 1};
    assert(peq_save(PEQ_ACTIVE, &p, 1) == 1);
    track(&a, 44100);
    memcpy(got[0], in, sizeof in);
    for (int at = 0; at < 8 * 1024; at += 1024) feed_play(&a, got[0] + 2 * at, at, 44100);
    peak = 0;
    for (int i = 0; i < 8 * 1024; ++i) {
        assert(fabsf(got[0][2 * i]) <= 1 && got[0][2 * i + 1] * 2 == got[0][2 * i]);
        peak = fmax(peak, fabsf(got[0][2 * i]));
    }
    assert(peak > .99);
    a.uninit(&a);
    /* All the boost on the left. The shared cut must not send the quiet side into denormals. */
    p.automatic = 2;
    p.preamp = 0;
    p.count = PEQ_BANDS;
    for (int i = 0; i < p.count; ++i) p.bands[i] = (peq_band){2, 0, 1000, 24, 1};
    assert(peq_save(PEQ_ACTIVE, &p, 1) == 1);
    track(&a, 44100);
    for (int i = 0; i < 8 * 1024; ++i) in[2 * i + 1] = 1e-10f;
    feclearexcept(FE_UNDERFLOW);
    for (int at = 0; at < 8 * 1024; at += 1024) feed_play(&a, in + 2 * at, at, 44100);
    assert(!fetestexcept(FE_UNDERFLOW));
    /* A retained right sample starts at 1e-20 or more before the limiter's 1e-6 cut. */
    for (int i = 1; i < 2 * 8 * 1024; i += 2) assert(!in[i] || fabsf(in[i]) > 1e-27f);
    assert(fabsf(in[2 * 8000]) > .9f && in[2 * 8000 + 1] == 0);
    a.uninit(&a);
    /* Switched off inside a block: its 20 ms slide out lies in that block, and the limiter must hold the boosted
     * peaks there under full scale too, though the EQ is off by the time the slide has ended. */
    p = active(0, 6);
    track(&a, 44100);
    for (int i = 0; i < 100; ++i) {
        float quiet[2048] = {0};
        feed_play(&a, quiet, 0, 44100);
    }
    p.bypass = 1;
    assert(peq_save(PEQ_ACTIVE, &p, 1) == 1);
    float gains[10];
    struct { float *gain; int channel; } off = { gains, 0 };
    assert(a.control(&a, 0x40001d00, &off) == 1);
    static float burst[2 * 1360];
    for (int i = 0; i < 1360; ++i) burst[2 * i] = burst[2 * i + 1] = i < 400 ? 0.9f * sinf(i * 6.2831853f * 1000 / 44100) : 0;
    af_data d = {burst, 1360 * 8, 44100, 2, 0x1d, 4};
    assert(a.play(&a, &d) == &d && d.len == 1360 * 8);
    for (int i = 0; i < 2 * 1360; ++i) assert(fabsf(burst[i]) <= 1);
    for (int i = 0; i < 100; ++i) { /* the limiter's release, so the later checks start from rest */
        float quiet[2048] = {0};
        feed_play(&a, quiet, 0, 44100);
    }
    a.uninit(&a);
    /* A peak after the 882-frame slide belongs to bypass even when it
     * shares a decoder block with the last frames of the EQ. */
    active(0, 6);
    track(&a, 44100);
    memset(burst, 0, sizeof burst);
    assert(a.play(&a, &d) == &d);
    assert(peq_save(PEQ_ACTIVE, &p, 1) == 1 && a.control(&a, 0x40001d00, &off) == 1);
    burst[2 * 882] = 1.25f;
    assert(a.play(&a, &d) == &d && burst[2 * 882] == 1.25f);
    a.uninit(&a);
    /* The first overload is the unpaired last sample. Only its frame
     * gets the cut, including the two channels already checked. */
    active(0, 0);
    track(&a, 44100);
    float odd[] = {.5f, .5f, .5f, .5f, .5f, .5f, .5f, -.5f, 2};
    af_data three = {odd, sizeof odd, 44100, 3, 0x1d, 4};
    assert(negotiate(&a, &three) == 1 && a.play(&a, &three) == &three);
    for (int i = 0; i < 6; ++i) assert(odd[i] == .5f);
    assert(odd[8] > .99f && odd[8] <= 1 && odd[6] * 4 == odd[8] && odd[7] == -odd[6]);
    peq_next_flag = 1; /* Don't carry this cut into the gapless check. */
    a.uninit(&a);
    peq_next_flag = 0;
}

/* A steady bass overload in one ear must not modulate the other at twice
 * the bass frequency. Check the bottom octave and a non-integer period. */
static void bass_limit_check(void) {
    af_instance a;
    active(6, 0);
    for (int f = 20; f <= 50; f += 3) {
        track(&a, 48000);
        float x[2048], lo = 1, hi = 0;
        for (int n = 0; n < 24000; n += 1024) {
            for (int i = 0; i < 1024; ++i) {
                x[2*i] = .75f * sin(2 * M_PI * f * (n+i) / 48000);
                x[2*i+1] = .075f;
            }
            feed_play(&a, x, n, 48000);
            for (int i = 0; i < 1024; ++i) {
                assert(fabsf(x[2*i]) <= 1);
                if (n < 4800) continue;
                lo = fminf(lo, x[2*i+1]);
                hi = fmaxf(hi, x[2*i+1]);
            }
        }
        assert(lo > .09999f && hi < .10001f);
        a.uninit(&a);
    }
    unlink(PEQ_ACTIVE);
}

/* The EQ's cut outlives it: switched off on a loud song, the level comes back over the limiter's 100 ms, and the next
 * track of a gapless album starts under the cut the last one left. */
static void eq_release_check(void) {
    enum { CYCLE = 42, BLOCK = 24 * CYCLE, HALF = 40 }; /* 1050 Hz, whole cycles a block */
    static float whole[2 * HALF][2 * BLOCK];
    af_instance a;
    peq_preset p = active(0, 6);
    int length = peq_length;
    xfade_view(0);
    for (int pass = 0; pass < 3; ++pass) { /* one track, two joined, the EQ off halfway */
        float was = 1;
        peq_length = 1, peq_pts = 0.5; /* each track filtered to its end */
        track(&a, 44100);
        for (int at = 0; at < 2 * HALF; ++at) {
            float x[2 * BLOCK];
            for (int i = 0; i < 2 * BLOCK; ++i) x[i] = 0.9f * sinf(6.2831853f / CYCLE * (i / 2));
            if (at == HALF && pass == 1) a.uninit(&a), track(&a, 44100);
            if (at == HALF && pass == 2) {
                float gains[10];
                struct { float *gain; int channel; } off = { gains, 0 };
                p.bypass = 1;
                assert(peq_save(PEQ_ACTIVE, &p, 1) == 1 && a.control(&a, 0x40001d00, &off) == 1);
            }
            af_data d = {x, sizeof x, 44100, 2, 0x1d, 4};
            assert(a.play(&a, &d) == &d && d.len == sizeof x);
            if (!pass) memcpy(whole[at], x, sizeof x);
            if (pass == 1 || (pass && at < HALF)) assert(!memcmp(whole[at], x, sizeof x));
            for (int c = 0; pass == 2 && at >= HALF && c < 24; ++c) {
                float top = 0;
                for (int i = 0; i < 2 * CYCLE; ++i) top = fmaxf(top, fabsf(x[2 * CYCLE * c + i]));
                assert(top > 0.9f * was && top < 1.03f * was);
                was = top;
            }
        }
        assert(pass < 2 || fabsf(was - 0.9f) < 0.01f);
        for (int i = 0; i < 100; ++i) { /* the limiter's release, so the next pass and check start from rest */
            float quiet[2048] = {0};
            feed_play(&a, quiet, 0, 44100);
        }
        a.uninit(&a);
        clock_skew += 4; /* and none carries on the last one's filter */
    }
    unlink(PEQ_ACTIVE);
    peq_length = length, peq_pts = -1, clock_skew = 0;
}

/* A skip or seek starts at the new signal's gain, even with the EQ or
 * Night Listening switched off before the next block. */
static void level_reset_check(void) {
    af_instance a;
    float x[2048];
    peq_length = 10;
    for (int lift = 0; lift < 2; ++lift) for (int skip = 0; skip < 2; ++skip) {
        if (lift) *lift_file = 2;
        else active(12, 0);
        track(&a, 48000);
        for (int n = 0; n < (lift ? 300 : 1); ++n) {
            for (int i = 0; i < 2048; ++i) x[i] = lift ? .004f : .75f;
            feed_play(&a, x, (n + 1) * 1024, 48000);
        }
        assert(lift ? x[2047] > .014f : x[2047] > .99f && x[2047] <= 1);
        *lift_file = 0;
        unlink(PEQ_ACTIVE);
        if (skip) {
            peq_next_flag = 1;
            a.uninit(&a);
            peq_next_flag = 0;
            track(&a, 48000);
        } else sought = 1;
        for (int i = 0; i < 2048; ++i) x[i] = .0625f;
        feed_play(&a, x, 1024, 48000);
        float want = lift || skip ? .0625f : .0625f * powf(10, .6f);
        for (int i = 0; i < 2048; ++i) assert(fabsf(x[i] - want) < 1e-6f);
        sought = 0;
        a.uninit(&a);
    }
    peq_length = 0;
}

/* One limiter for both tracks. A steady boosted signal must stay at full
 * scale or, with room after the volume, follow the equal-power sum. */
static void fade_level_check(void) {
    float x[2048];
    af_instance a;
    peq_length = 10;
    active(12, 0);
    for (int soft = 0; soft < 2; ++soft) {
        peq_volume = soft ? .25f : 1;
        xfade_view(1000);
        track(&a, 48000);
        for (int n = 8 * 48000; n < 10 * 48000; n += 1024) {
            for (int i = 0; i < 2048; ++i) x[i] = .5f;
            feed_play(&a, x, n + 1024, 48000);
        }
        a.uninit(&a);
        xfade_view(0);
        track(&a, 48000);
        for (int n = 0; n < 49000; n += 1024) {
            for (int i = 0; i < 2048; ++i) x[i] = .5f;
            assert(feed_play(&a, x, n + 1024, 48000) == 1024);
            for (int i = 0; i < 1024; ++i) {
                float p = (n + i + .5f) * 1.5707963f / 48000;
                float want = .5f * powf(10, .6f) * (n+i < 48000 ? sinf(p) + cosf(p) : 1);
                if (soft) assert(fabsf(x[2*i] - want) < .0001f);
                else {
                    /* The single 100 ms release follows the falling sum. */
                    assert(x[2*i] <= 1 && x[2*i] > .85f);
                    if (n + i <= 24000) assert(x[2*i] > .999f);
                }
            }
        }
        peq_next_flag = 1;
        a.uninit(&a);
        peq_next_flag = 0;
    }
    peq_volume = 1;
    peq_length = 0;
    unlink(PEQ_ACTIVE);
}

/* A 96 kHz tail under silence at 48 kHz. Downsampling must keep the
 * 1 kHz right channel and reject the 30 kHz left that would fold to 18 kHz. */
static void fade_rate_check(int ms, int frames, int tail) {
    af_instance a;
    float x[2048];
    peq_length = 10;
    xfade_view(ms);
    track(&a, 96000);
    for (int n = 0; n < frames; n += 1024) {
        for (int i = 0; i < 1024; ++i) {
            double t = 2 * M_PI * (n + i) / 96000;
            x[2*i] = .5 * cos(30000 * t);
            x[2*i+1] = .5 * cos(1000 * t);
        }
        assert(feed_play(&a, x, 10 * 96000 - frames + n + 1024, 96000) == (n < 2 * tail ? 512 : 1024));
    }
    a.uninit(&a);
    xfade_view(0);
    track(&a, 48000);
    for (int n = 0; n < tail / 2; n += 1024) {
        memset(x, 0, sizeof x);
        assert(feed_play(&a, x, n + 1024, 48000) == 1024);
        for (int i = 0; i < 1024; ++i) {
            int m = n + i;
            if (m < 16 || m >= tail / 2 - 16) continue; /* filter endpoints */
            double gain = cos((m + .5) * M_PI / tail);
            assert(fabsf(x[2*i]) < .0005f);
            assert(fabs(x[2*i+1] - .5 * gain * cos(2 * M_PI * (frames - tail + 2*m) / 96)) < .0005);
        }
    }
    a.uninit(&a);
    peq_length = 0;
}

/* A software volume of a half leaves the stereo effects room up to twice full scale: nothing under that is turned down.
 * Turned up, the volume brings the limit back to full scale at once, also for what Crossfade held back before. */
static void volume_check(void) {
    af_instance a;
    stereo_dsp ref;
    float x[2048], y[2048];
    unlink(PEQ_ACTIVE);
    *feed_file = SMART | 2;
    xfade_view(1000);
    peq_length = 10;
    track(&a, 48000);
    stereo_reset(&ref, 48000);
    for (unsigned n = 5 * 48000; n < 10 * 48000; n += 1024) {
        /* An over-full-scale stereo signal with room to widen at half volume. */
        for (int i = 0; i < 2048; i += 2) {
            float t = (n + i / 2) * .3f, mid = 1.15f * sinf(t), side = .65f * cosf(t);
            y[i] = (x[i] = mid + side) / 2;
            y[i + 1] = (x[i + 1] = mid - side) / 2;
        }
        peq_volume = n < 8 * 48000 ? 0.5f : 1; /* the hold starts at 6 s */
        unsigned k = feed_play(&a, x, n + 1024, 48000);
        if (n < 6 * 48000 - 1024) {
            stereo_run(&ref, y, 1024, SMART | 2);
            for (int i = 0; i < 2048; ++i) assert(fabsf(x[i] - 2 * y[i]) < 1e-6f);
        }
        float top = 0;
        for (unsigned i = 0; i < 2 * k; ++i) top = fmaxf(top, fabsf(x[i]));
        assert(peq_volume == 1 ? top <= 1 : top > 1.04f);
    }
    a.uninit(&a);
    *feed_file = 0;
    xfade_view(0);
    clock_skew += 31; /* the held tail has gone stale */
    track(&a, 48000);
    for (int i = 0; i < 100; ++i) { /* the limiter's release, so the later checks start from rest */
        memset(x, 0, sizeof x);
        feed_play(&a, x, (i + 1) * 1024, 48000);
    }
    a.uninit(&a);
    peq_length = peq_pts = clock_skew = 0;
}

/* A gapless change (#137): the next instance, or this one renegotiated, carries on the last one's filter
 * memory, so a continuous signal comes out as one uninterrupted DSP puts it; another preset, a skip
 * mid-track, a pause and a passed-through track start from zero. */
static void sine(float *x, unsigned *n) {
    for (unsigned i = 0; i < 1024; ++i, ++*n) x[i] = 0.5f * sinf(*n / 2 * 0.05f);
}
static void continues(af_instance *af, peq_dsp *ref, unsigned *n) {
    float x[1024], y[1024];
    sine(x, n);
    memcpy(y, x, sizeof x);
    af_data d = {x, sizeof x, 44100, 2, 0x1d, 4};
    assert(af->play(af, &d) == &d);
    peq_process(ref, y, 512);
    assert(!memcmp(x, y, sizeof x));
}
static void carry_check(void) {
    xfade_view(0);
    peq_length = 1, peq_pts = 0.5; /* each track filtered to its end */
    peq_preset p = active(-3, 6);
    peq_dsp ref;
    peq_reset(&ref, 44100, 2, &p);
    af_instance a, b;
    unsigned n = 0;
    track(&a, 44100);
    continues(&a, &ref, &n);
    a.uninit(&a);
    track(&b, 44100);
    continues(&b, &ref, &n);
    af_data in = {0, 0, 44100, 2, 0x1d, 4};
    assert(negotiate(&b, &in) == 1); /* only a seek asks again: from zero, and so if a Next ends it first */
    peq_reset(&ref, 44100, 2, &p);
    continues(&b, &ref, &n);
    assert(negotiate(&b, &in) == 1);
    peq_next_flag = 1;
    b.uninit(&b);
    peq_next_flag = 0;
    track(&b, 44100);
    peq_reset(&ref, 44100, 2, &p);
    continues(&b, &ref, &n);
    p = active(-3, 3);
    peq_reset(&ref, 44100, 2, &p);
    track(&a, 44100); /* negotiated while b is still there */
    b.uninit(&b);
    continues(&a, &ref, &n);
    a.uninit(&a);
    track(&b, 44100);
    continues(&b, &ref, &n);
    p = active(-3, 6);
    peq_reset(&ref, 44100, 2, &p);
    assert(negotiate(&b, &in) == 1);
    continues(&b, &ref, &n);
    b.uninit(&b);
    /* The same EQ on a different rate or channel count starts from rest. */
    static const struct { int rate, nch; } changes[] = {{48000, 2}, {48000, 1}, {48000, 2}, {44100, 2}};
    for (unsigned i = 0; i < sizeof changes / sizeof *changes; ++i) {
        af_data format = {0, 0, changes[i].rate, changes[i].nch, 0x1d, 4};
        a = (af_instance){0};
        assert(peq_open(&a) == 1 && negotiate(&a, &format) == 1);
        peq_reset(&ref, format.rate, format.nch, &p);
        same(&a, &ref, format.rate, format.nch);
        a.uninit(&a);
    }
    /* A pause or stop before the next track: the old memory would ring into it, so it starts from zero. */
    clock_skew += 4;
    track(&a, 44100);
    peq_reset(&ref, 44100, 2, &p);
    continues(&a, &ref, &n);
    a.uninit(&a);
    /* A passed-through track in between (here a rate the EQ leaves alone): the next starts from zero. */
    track(&b, 7999);
    float pass[2] = {0.5f, 0.5f};
    af_data d = {pass, sizeof pass, 7999, 2, 0x1d, 4};
    assert(b.play(&b, &d) == &d && pass[0] == 0.5f);
    b.uninit(&b);
    track(&a, 44100);
    peq_reset(&ref, 44100, 2, &p);
    continues(&a, &ref, &n);
    a.uninit(&a);
    clock_skew = 0;
    /* A skip mid-track (or a stop): the next track starts from silence, so from zero. */
    peq_length = 60, peq_pts = 10;
    track(&b, 44100); /* a resume 10 s in, even after a track that ended */
    peq_reset(&ref, 44100, 2, &p);
    sought = 1;
    continues(&b, &ref, &n);
    sought = 0;
    b.uninit(&b);
    peq_length = 1, peq_pts = 0.5;
    track(&a, 44100);
    peq_reset(&ref, 44100, 2, &p);
    continues(&a, &ref, &n);
    a.uninit(&a);
    /* Mid-track with EQ on, once the unwatched tap settles: no clock reads. */
    peq_length = 60, peq_pts = 10;
    track(&a, 44100);
    peq_reset(&ref, 44100, 2, &p);
    for (int i = 0; i < 100; ++i) sought = !i, continues(&a, &ref, &n);
    unsigned reads = clock_reads;
    for (int i = 0; i < 20; ++i) continues(&a, &ref, &n);
    assert(clock_reads == reads);
    /* Seek into silence during a preset change. Both filters forget the old sound,
     * but the 20 ms slide continues and lands on the new gain. */
    p.preamp = -6;
    peq_dsp *dsp = &((player_state *)a.setup)->dsp;
    assert(peq_update(dsp, &p));
    float buf[1024] = {0};
    af_data data = {buf, sizeof buf, 44100, 2, 0x1d, 4};
    buf[1022] = 1;
    assert(a.play(&a, &data) == &data && dsp->ramp);
    peq_pts = 30, sought = 1;
    memset(buf, 0, sizeof buf);
    assert(a.play(&a, &data) == &data && !dsp->ramp);
    sought = 0;
    for (int i = 0; i < 1024; ++i) assert(buf[i] == 0);
    assert(fabs(dsp->current.gain[0] - pow(10, -6.0 / 20)) < 1e-12);
    a.uninit(&a);
    peq_length = 0, peq_pts = -1;
    assert(!unlink(PEQ_ACTIVE));
}

/* The tap before demo has made its file: looked for on the first block, then once a second of audio
 * has played since; the block that starts past that second finds it and writes what plays. */
static void tap_wait_check(void) {
    static float buf[1000];
    af_instance af;
    unlink(VIS_FILE);
    memset(&af, 0, sizeof af);
    assert(peq_open(&af) == 1);
    af_data in = {0, 0, 44100, 1, 0x1d, 4};
    assert(negotiate(&af, &in) == 1);
    af_data d = {buf, sizeof buf, 44100, 1, 0x1d, 4};
    assert(af.play(&af, &d) == &d); /* the first look: no file */
    vis_tap *t = tap_view();
    assert(!truncate(VIS_FILE, sizeof *t - 1)); /* a byte short: the look a second on leaves it alone */
    for (int i = 0; i < 46; ++i) assert(af.play(&af, &d) == &d && !t->seq);
    assert(!truncate(VIS_FILE, sizeof *t));     /* demo makes it now */
    unsigned since = 0;              /* frames played since that look */
    for (; since < 44100; since += 1000)
        assert(af.play(&af, &d) == &d && !t->seq); /* not looked for again within the second */
    for (int i = 0; i < 1000; ++i) buf[i] = (float)i / 1000;
    assert(af.play(&af, &d) == &d && t->seq == 1000 && t->rate == 44100);
    for (int i = 0; i < 1000; ++i) assert(t->ring[i][0] == buf[i] && t->ring[i][1] == buf[i]); /* mono: both sides */
    af.uninit(&af);
}

/* Mid-mix (the next track under the held tail): demo's stop drops what is left, as does another track
 * more than XF_STALE_NS after the last mixed block, while the mixing track's own pause only waits. A
 * track cut short hands the rest to the next, which plays it at its own rate: 96 kHz reads the 48 kHz
 * tail half a frame a frame, and the fade goes on from the same share of its second. */
static unsigned hold_tail(af_instance *a) { /* a 10 s track at 48 kHz holds its last second; its frames out */
    static float buf[2 * 1024];
    unsigned n = 0, out = 0;
    track(a, 48000);
    while (n < 10 * 48000) out += block(a, buf, 1024, &n, 1, 48000);
    a->uninit(a);
    assert(n - out == 48000);
    return out;
}
static void alone(const float *buf, unsigned k, unsigned m) { /* the track's own block, no tail under it */
    for (unsigned i = 0; i < k; ++i) assert(buf[2 * i] == (float)(m - k + i) && buf[2 * i + 1] == 0);
}
static void midmix_check(void) {
    static float buf[2 * 1024];
    af_instance a, b, c;
    unsigned m, k, out, mixed;
    unlink(PEQ_ACTIVE); /* bypass: exact samples */
    xfade_view(1000);
    peq_length = 10;
    /* A failed ring allocation plays the block whole. Retrying on the last
     * two frames leaves just one held, too short for a frame at 44.1 kHz. */
    track(&a, 48000);
    m = 10 * 48000 - 1026;
    left = 0;
    k = block(&a, buf, 1024, &m, 0, 48000);
    assert(k == 1024 && !xf_ring && left == -1);
    alone(buf, k, m);
    assert(block(&a, buf, 2, &m, 1, 48000) == 1 && xf_ring && buf[0] == (float)(m - 2));
    a.uninit(&a);
    track(&b, 44100);
    m = 0;
    k = block(&b, buf, 1024, &m, 0, 44100);
    assert(k == 1024 && !xf_ring);
    alone(buf, k, m);
    b.uninit(&b);

    hold_tail(&a);
    track(&b, 48000);
    for (m = 0; m < 10 * 1024;) assert(block(&b, buf, 1024, &m, 0, 48000) == 1024 && buf[2 * 1023 + 1] > 0.9f);
    xfade_view(1000 | 1 << XF_STOPS); /* a stop since the tail was held */
    k = block(&b, buf, 1024, &m, 0, 48000);
    assert(k == 1024);
    alone(buf, k, m);
    b.uninit(&b);

    xfade_view(1000);
    hold_tail(&a);
    track(&b, 48000);
    m = 0;
    assert(block(&b, buf, 1024, &m, 0, 48000) == 1024 && buf[1] > 0.9f);
    xfade_view(1000 | XF_RESUMED); /* Resume Songs' own jump: the outgoing track fades on under it */
    m = 5 * 48000;
    sought = 1;
    k = block(&b, buf, 1024, &m, 0, 48000);
    assert(k == 1024 && fabsf(buf[1] - cosf((1024 + 0.5f) / 48000 * 1.5707963f)) < 1e-5f);
    m = 2 * 48000; /* the Resume mark is still set when the listener seeks during the mix */
    k = block(&b, buf, 1024, &m, 0, 48000);
    sought = 0;
    assert(k == 1024 && !xf_ring);
    alone(buf, k, m);
    b.uninit(&b);

    xfade_view(1000);
    hold_tail(&a);
    track(&b, 48000);
    m = 0;
    block(&b, buf, 1024, &m, 0, 48000);
    m = 5 * 48000; /* no Resume mark: the listener's first seek drops the tail */
    sought = 1;
    k = block(&b, buf, 1024, &m, 0, 48000);
    sought = 0;
    assert(k == 1024 && !xf_ring);
    alone(buf, k, m);
    b.uninit(&b);

    xfade_view(1000);
    hold_tail(&a);
    track(&b, 48000);
    for (m = 0; m < 10 * 1024;) block(&b, buf, 1024, &m, 0, 48000);
    clock_skew += 4; /* the mixing track paused */
    k = block(&b, buf, 1024, &m, 0, 48000);
    assert(k == 1024 && fabsf(buf[1] - cosf((10240 + 0.5f) / 48000 * 1.5707963f)) < 1e-5f);
    b.uninit(&b);
    clock_skew += 4; /* the next track as long after */
    track(&c, 48000);
    m = 0;
    k = block(&c, buf, 1024, &m, 0, 48000);
    assert(k == 1024);
    alone(buf, k, m);
    c.uninit(&c);
    clock_skew = 0;

    out = hold_tail(&a);
    track(&b, 48000);
    for (m = 0; m < 10 * 1024;) block(&b, buf, 1024, &m, 0, 48000); /* 10240 of the tail's 48000 */
    b.uninit(&b);
    track(&c, 96000);
    for (m = mixed = 0; m < 2 * 96000;) {
        unsigned start = m;
        k = block(&c, buf, 1024, &m, 0, 96000);
        assert(k == 1024);
        for (unsigned i = 0; i < k; ++i, ++mixed)
            if (mixed < 2 * (48000 - 10240)) {
                float p = (2 * 10240 + mixed + 0.5f) / 96000 * 1.5707963f;
                assert(fabsf(buf[2 * i + 1] - cosf(p)) < 1e-5f);
                assert(fabsf(buf[2 * i] - ((start + i) * sinf(p) + (out + 10240 + mixed * 0.5f) * cosf(p))) < 0.5f);
            } else
                assert(buf[2 * i] == (float)(start + i) && buf[2 * i + 1] == 0);
    }
    c.uninit(&c);
    /* A tail its file's end left waits 30 s for a slow start, one that Next cut short 3 s. */
    static const struct { int next, wait, mixed; } starts[] = {{0, 28, 1}, {0, 31, 0}, {1, 2, 1}, {1, 4, 0}};
    for (unsigned i = 0; i < sizeof starts / sizeof *starts; ++i) {
        peq_next_flag = starts[i].next;
        hold_tail(&a);
        peq_next_flag = 0;
        clock_skew += starts[i].wait;
        track(&b, 48000);
        m = 0;
        assert((k = block(&b, buf, 1024, &m, 0, 48000)) == 1024);
        if (starts[i].mixed)
            assert(fabsf(buf[1] - 1) < 1e-5f && xf_ring);
        else
            alone(buf, k, m);
        b.uninit(&b);
        clock_skew += 4; /* what is left of the tail goes */
    }
    clock_skew = 0;
    xfade_view(0);
    peq_length = 10, peq_pts = -1;
}

/* An ID3v2 TXXX body as "description\0value" in ASCII: Latin-1 and UTF-8 a byte a character, UTF-16 by
 * its BOM, either order, or big-endian (2), BOMs dropped; past ASCII a '?'. Never past cap - 1
 * characters and the NUL; an empty body, an unknown encoding or no room gives nothing. */
static void txxx(const char *body, unsigned n, unsigned cap, const char *want, unsigned k) {
    char out[64];
    memset(out, 'x', sizeof out);
    assert(id3_txxx((const unsigned char *)body, n, out, cap) == k && !memcmp(out, want, k + 1));
}
static void txxx_check(void) {
    char out[4] = "xyz";
    txxx("\0RG\0-6.5 dB", 11, 64, "RG\0-6.5 dB", 10);
    txxx("\0Caf\xe9", 5, 64, "Caf?", 4);
    txxx("\x03" "Caf\xc3\xa9", 6, 64, "Caf??", 5);
    txxx("\x01" "\xff\xfe" "R\0" "G\0" "\0\0" "\xff\xfe" "-\0" "3\0", 15, 64, "RG\0-3", 5);
    txxx("\x01" "\xfe\xff" "\0R" "\0G" "\0\0" "\xfe\xff" "\0-" "\0" "3", 15, 64, "RG\0-3", 5);
    txxx("\x02" "\0R" "\0G" "\0\0" "\0-" "\0" "3", 11, 64, "RG\0-3", 5);
    txxx("\x02" "\x20\xac" "\0A", 5, 64, "?A", 2); /* the euro sign */
    txxx("\x02" "\0A" "\0", 4, 64, "A", 1);         /* half a character at the end */
    txxx("\0ABCDEF", 7, 4, "ABC", 3);
    assert(!id3_txxx((const unsigned char *)"\0AB", 0, out, 4) && !id3_txxx((const unsigned char *)"\x04" "AB", 3, out, 4));
    assert(!id3_txxx((const unsigned char *)"\0AB", 3, out, 0) && !strcmp(out, "xyz"));
}

int main(void) {
    af_instance af;
    tap_wait_check();
    tap_view();
    /* A failed open is cleaned up by af_create calling uninit on the partial state. */
    for (int n = 0; n < 2; ++n) {
        memset(&af, 0, sizeof(af));
        left = n;
        assert(peq_open(&af) == -2);
        af.uninit(&af);
        assert(!af.data && !af.setup);
    }
    left = -1;
    memset(&af, 0, sizeof(af));
    assert(peq_open(&af) == 1 && af.mul == 1 && !af.delay && af.data && af.setup);
    player_state *s = af.setup;

    /* Format negotiation: bad channel counts fail, unsupported rates and formats pass through as they
       come (never detach: af_add would hand back the freed filter), other formats are asked to convert
       to float, and float is accepted. */
    af_data in = {0, 0, 48000, 0, 0x1d, 4};
    assert(negotiate(&af, 0) == -2);
    assert(negotiate(&af, &in) == -2);
    float empty = 0;
    af_data unconfigured = {&empty, 4, 0, 0, 0x1d, 4};
    assert(af.play(&af, &unconfigured) == &unconfigured);
    in.nch = PEQ_CHANNELS + 1; assert(negotiate(&af, &in) == -2);
    in.nch = 2; in.rate = 7999; assert(negotiate(&af, &in) == 1 && af.data->rate == 7999);
    in.rate = 384001; assert(negotiate(&af, &in) == 1 && af.data->rate == 384001);
    in.rate = 48000; in.format = 64; assert(negotiate(&af, &in) == 1 && af.data->format == 64);
    /* DSD passes through untouched, by the vendor's dsdiff driver or an FFmpeg ffdsd codec; other codecs negotiate. */
    static char *mp[12], *sh[2], *codec[0x3e4 / 4];
    peq_mpctx = (char *)mp; mp[0x2c / 4] = (char *)sh; sh[1] = (char *)codec;
    in.format = 0x1d;
    float dop[4] = {0.5f, -0.5f, 0.25f, -0.25f};
    af_data pass = {dop, sizeof(dop), 48000, 2, 0x1d, 4};
    codec[0x3e0 / 4] = "dsdiff"; assert(negotiate(&af, &in) == 1 && !memcmp(af.data, &in, sizeof(in)));
    codec[0x3e0 / 4] = "ffmpeg"; codec[0x3d0 / 4] = "ffdsdmsbf"; assert(negotiate(&af, &in) == 1);
    codec[0x3d0 / 4] = "ffflac"; assert(negotiate(&af, &in) == 1 && s->dsp.channels == 2);
    codec[0x3e0 / 4] = "dsdiff"; assert(negotiate(&af, &in) == 1); /* after PCM, as a reinit would */
    assert(af.play(&af, &pass) == &pass && pass.len == sizeof(dop) && dop[0] == 0.5f && dop[3] == -0.25f);
    peq_mpctx = 0;
    peq_preset first = active(-6, 6);
    in.format = 0x11; in.bps = 2;
    assert(negotiate(&af, &in) == 0 && in.format == 0x1d && in.bps == 4);
    assert(in.rate == 48000 && in.nch == 2);
    assert(negotiate(&af, &in) == 1);
    assert(af.data->format == 0x1d && af.data->bps == 4);
    assert(af.data->rate == 48000 && af.data->nch == 2);
    assert(s->dsp.rate == 48000 && s->dsp.channels == 2);
    assert(!memcmp(&s->preset, &first, sizeof(first)));
    peq_dsp ref;
    peq_reset(&ref, 48000, 2, &first);
    same(&af, &ref, 48000, 2);

    /* Unexpected audio passes through untouched and breaks the signal.
     * An empty call, including one at the end of a gapless track, changes nothing. */
    float a[64] = {0.25f}, keep[64];
    memcpy(keep, a, sizeof(a));
    af_data bad[] = {
        {a, 256, 44100, 2, 0x1d, 4}, {a, 256, 48000, 1, 0x1d, 4}, {a, 256, 48000, 2, 0x11, 4},
        {a, 256, 48000, 2, 0x1d, 2}, {a, 252, 48000, 2, 0x1d, 4}, {a, 0, 48000, 2, 0x1d, 4},
        {0, 256, 48000, 2, 0x1d, 4},
    };
    for (unsigned i = 0; i < sizeof(bad) / sizeof(bad[0]); ++i) {
        assert(af.play(&af, &bad[i]) == &bad[i] && !memcmp(a, keep, sizeof(a)));
        if (bad[i].audio && bad[i].len) peq_reset(&ref, 48000, 2, &first);
        same(&af, &ref, 48000, 2);
    }
    assert(af.play(&af, 0) == 0);
    same(&af, &ref, 48000, 2);

    /* Live updates arrive through the stock gain query on the playback loop, channel 0 only. */
    float gains[10]; /* stock's graphic EQ array */
    struct { float *gain; int channel; } ext = {gains, 1};
    peq_preset second = active(-3, -4);
    /* A volume change between saving a preset and its gain command must not reset the filter. */
    command_thread = 1;
    assert(negotiate(&af, &in) == 1 && !memcmp(&s->preset, &first, sizeof(first)));
    command_thread = 0;
    assert(af.control(&af, 0x40001d00, &ext) == 1 && !memcmp(&s->preset, &first, sizeof(first)));
    same(&af, &ref, 48000, 2);
    ext.channel = 0;
    assert(af.control(&af, 0x40001d00, &ext) == 1 && !memcmp(&s->preset, &second, sizeof(second)));
    command_thread = 1;
    assert(negotiate(&af, &in) == 1 && s->dsp.waiting); /* the pending edit survives too */
    command_thread = 0;
    assert(peq_update(&ref, &second));
    for (int i = 0; i < 4; ++i) same(&af, &ref, 48000, 2); /* through the crossfade */
    /* An unchanged or unreadable active file keeps the current filter. */
    assert(af.control(&af, 0x40001d00, &ext) == 1);
    FILE *f = fopen(PEQ_ACTIVE, "wb");
    assert(f && fputs("junk", f) >= 0 && !fclose(f));
    assert(af.control(&af, 0x40001d00, &ext) == 1 && !memcmp(&s->preset, &second, sizeof(second)));
    same(&af, &ref, 48000, 2);
    /* The stock graphic gains read back as flat; malformed queries fail. */
    for (int i = 0; i < 10; ++i) gains[i] = 1;
    assert(af.control(&af, 0x40001d01, &ext) == 1);
    for (int i = 0; i < 10; ++i) assert(gains[i] == 0);
    assert(af.control(&af, 0x40001d00, 0) == -2);
    ext.channel = PEQ_CHANNELS; assert(af.control(&af, 0x40001d00, &ext) == -2);
    ext.channel = -1; assert(af.control(&af, 0x40001d00, &ext) == -2);
    ext.channel = 0; ext.gain = 0; assert(af.control(&af, 0x40001d00, &ext) == -2);
    assert(af.control(&af, 0x20000300, 0) == 1 && af.control(&af, 0x12345, 0) == -1);

    /* A new track renegotiates: new rate and channels, the active preset reread, fresh state. */
    peq_preset third = active(0, 3);
    in = (af_data){0, 0, 96000, 1, 0x1d, 4};
    assert(negotiate(&af, &in) == 1 && s->dsp.rate == 96000 && s->dsp.channels == 1);
    assert(!memcmp(&s->preset, &third, sizeof(third)));
    peq_reset(&ref, 96000, 1, &third);
    same(&af, &ref, 96000, 1);
    memcpy(a, keep, sizeof(a));
    af_data old = {a, 256, 48000, 2, 0x1d, 4};
    assert(af.play(&af, &old) == &old && !memcmp(a, keep, sizeof(a)));
    /* Auto (1, or never picked: 0) plays each rate's own cut, worked out as a track negotiates, the
     * editor never opened, whatever number was saved with it; a picked preamp (2) plays as set at
     * every rate. 50 kHz: not a standard rate, its own response all the same. */
    peq_preset hi;
    peq_default(&hi);
    hi.bypass = 0, hi.count = 2, hi.preamp = -1;
    hi.bands[0] = (peq_band){1, 2, 9000, 6, 0.707};
    hi.bands[1] = (peq_band){1, 0, 15000, 6, 2};
    static const int modes[] = {2, 0, 1}, rates[] = {32000, 44100, 48000, 96000, 50000};
    for (int m = 0; m < 3; ++m)
        for (unsigned i = 0; i < 5; ++i) {
            hi.automatic = modes[m];
            assert(peq_save(PEQ_ACTIVE, &hi, 1) == 1);
            in = (af_data){0, 0, rates[i], 2, 0x1d, 4};
            assert(negotiate(&af, &in) == 1 && s->preset.automatic == (modes[m] == 2 ? 2 : 1));
            double want = modes[m] == 2 ? -1 : peq_auto(&hi, rates[i]);
            assert(fabs(s->dsp.current.gain[0] - pow(10, want / 20)) < 1e-12 && s->dsp.current.gain[1] == s->dsp.current.gain[0]);
            /* Only the gain moves: the filters are the saved preamp's, and nothing is written back. */
            peq_engine e;
            peq_preset saved;
            assert(peq_compile(&hi, rates[i], &e) && !memcmp(e.c, s->dsp.current.c, sizeof(e.c)));
            assert(!memcmp(e.only, s->dsp.current.only, sizeof(e.only)) && e.used == s->dsp.current.used);
            assert(peq_load(PEQ_ACTIVE, &saved) && !memcmp(&saved, &hi, sizeof(hi)));
        }
    assert(peq_auto(&hi, 32000) < peq_auto(&hi, 96000) - 0.5); /* -12.0 against -11.4 dB */
    /* An applied edit: the new cut at the playing rate, through the update ramp. */
    peq_reset(&ref, 50000, 2, &s->preset);
    same(&af, &ref, 50000, 2);
    hi.bands[1].gain = 9;
    ext.gain = gains, ext.channel = 0;
    assert(peq_save(PEQ_ACTIVE, &hi, 1) == 1 && af.control(&af, 0x40001d00, &ext) == 1 && s->dsp.waiting);
    assert(fabs(s->dsp.pending.gain[0] - pow(10, peq_auto(&hi, 50000) / 20)) < 1e-12);
    assert(peq_update(&ref, &s->preset));
    for (int i = 0; i < 4; ++i) same(&af, &ref, 50000, 2);
    in = (af_data){0, 0, 96000, 1, 0x1d, 4};
    /* A 3EQ state record: the live update plays the 3EQ, then Off's held preamp alone, then nothing. */
    eq_state st;
    double g[3] = {3, -2, 1};
    assert(eq_load(&st) && st.mode == EQ_PEQ);
    eq3_bands(&st.eq3, g);
    st.eq3.preamp = -3, st.mode = EQ_3;
    ext.gain = gains;
    assert(eq_save(&st) && af.control(&af, 0x40001d00, &ext) == 1 && !memcmp(&s->preset, &st.eq3, sizeof(st.eq3)));
    assert(fabs(s->dsp.pending.gain[0] - pow(10, -3 / 20.0)) < 1e-12); /* 3EQ keeps its saved preamp */
    /* The hold keeps 3EQ's preamp though the PEQ beside it is on Auto, whose cut for no bands is 0 dB. */
    st.mode = EQ_OFF, st.hold = 1;
    assert(st.peq.automatic == 1 && eq_save(&st) && af.control(&af, 0x40001d00, &ext) == 1);
    assert(!s->preset.bypass && !s->preset.count && s->preset.preamp == -3);
    assert(fabs(s->dsp.pending.gain[0] - pow(10, -3 / 20.0)) < 1e-12);
    st.hold = 0;
    assert(eq_save(&st) && af.control(&af, 0x40001d00, &ext) == 1 && s->preset.bypass);
    /* Without an active file a track starts on the defaults. */
    assert(!unlink(PEQ_ACTIVE));
    in.rate = 44100;
    assert(negotiate(&af, &in) == 1);
    peq_preset defaults;
    peq_default(&defaults);
    assert(!memcmp(&s->preset, &defaults, sizeof(defaults)));

    /* With nobody watching for a second of audio, the tap stops copying; a bump resumes it. */
    vis_tap *t = tap_view();
    unsigned seq = t->seq;
    float block[2 * 1000] = {0};
    af_data idle = {block, (int)sizeof(block), 44100, 1, 0x1d, 4};
    for (int i = 0; i < 100; ++i) af.play(&af, &idle); /* 200000 frames, past 44100 */
    unsigned after = t->seq;
    assert(after != seq && after - seq < 50000);
    af.play(&af, &idle); assert(t->seq == after);
    ++t->want; af.play(&af, &idle); assert(t->seq == after + 2000);

    af.uninit(&af);
    assert(!af.data && !af.setup);
    lift_check();
    feed_check(); /* before mono_check, which unlinks the Mono file the player has mapped */
    lift_last_check();
    stereo_check();
    packet_check();
    short_drain();
    mix_edges();
    mix_peak_check();
    paper_check();
    scale = 0x1p24f;
    crossfade_check();
    midmix_check();
    scale = 1;
    mono_check();
    cast_check();
    s16_check();
    past_sound_check();
    eq_limit_check();
    eq_release_check();
    bass_limit_check();
    level_reset_check();
    fade_level_check();
    fade_rate_check(1000, 8192, 4096); /* the track ends before the hold fills */
    fade_rate_check(4000, 900 * 1024, 4 * 96000); /* the held audio wraps the ring */
    volume_check();
    carry_check();

    /* Exact VBR seeking: a 44.1 kHz stereo MPEG-1 Layer III Xing frame, 3600 s long, whose table
     * puts the first half of the time in the first quarter of the bytes. */
    unsigned char h[192] = {0xff, 0xfb, 0x90, 0x00};
    unsigned frames = 3600 * 44100 / 1152; /* 137812 frames, 3599.98 s */
    memcpy(h + 36, "Xing\0\0\0\x07", 8);
    h[44] = frames >> 24; h[45] = frames >> 16; h[46] = frames >> 8; h[47] = frames;
    for (int i = 0; i < 100; i++) h[52 + i] = i < 50 ? i * 64 / 50 : 64 + (i - 50) * 192 / 50;
    double frac, length;
    assert(mp3_toc(h, sizeof h, 0, &frac, &length) && frac == 0 && fabs(length - frames * 1152.0 / 44100) < 1e-9);
    assert(mp3_toc(h, sizeof h, length / 2, &frac, &length) && fabs(frac - 0.25) < 1e-9);
    assert(mp3_toc(h, sizeof h, length / 4, &frac, &length) && fabs(frac - 0.125) < 1e-9);
    assert(mp3_toc(h, sizeof h, length * 0.995, &frac, &length) && frac > 0.98 && frac < 1);
    assert(mp3_toc(h, sizeof h, length, &frac, &length) && frac == 1);
    h[1] = 0xfa;                                          /* a CRC frame: LAME keeps the header where it was */
    assert(mp3_toc(h, sizeof h, length / 2, &frac, &length) && fabs(frac - 0.25) < 1e-9);
    memmove(h + 38, h + 36, 120);                         /* and other encoders put it past the CRC */
    assert(mp3_toc(h, sizeof h, length / 2, &frac, &length) && fabs(frac - 0.25) < 1e-9);
    assert(!mp3_toc(h, 38 + 115, 10, &frac, &length));    /* cut short there too */
    memmove(h + 36, h + 38, 120); h[1] = 0xfb;
    assert(!mp3_toc(h, 100, 10, &frac, &length));        /* cut short */
    h[43] = 3;                                            /* no table */
    assert(!mp3_toc(h, sizeof h, 10, &frac, &length));
    h[43] = 7; memcpy(h + 36, "Info", 4);                 /* CBR: stock is already exact */
    assert(!mp3_toc(h, sizeof h, 10, &frac, &length));
    memcpy(h + 36, "Xing", 4); h[1] = 0xfd;               /* Layer III only */
    assert(!mp3_toc(h, sizeof h, 10, &frac, &length));
    h[1] = 0xf3; h[2] = 0x90;                             /* MPEG-2, 22.05 kHz: side info 17, 576 a frame */
    memmove(h + 21, h + 36, 120);
    assert(mp3_toc(h, sizeof h, 0, &frac, &length) && fabs(length - frames * 576.0 / 22050) < 1e-9);
    txxx_check();
    return 0;
}
