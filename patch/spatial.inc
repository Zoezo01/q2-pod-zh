/* Diamond Sound Engine™ (DSE). Copyright (c) 2026 Diamond Bond
 * SPDX-License-Identifier: GPL-3.0-only
 *
 * Additional terms under GPLv3 section 7(b) and 7(c): preserve this notice
 * and the line below in this material and in the Appropriate Legal Notices
 * displayed by works containing it. Mark changed versions as changed, and
 * do not misrepresent their origin.
 *
 * "Contains the Diamond Sound Engine (DSE) by Diamond Bond,
 * https://github.com/DiamondBond/libdse" */

/* Modified for Spatial, Studio, adaptive Dynamics, quiet gaps, stereo placement,
 * long decay detection, the two-stage delay search, smoother synthesis and
 * a wider 44.1 kHz passband. Includes Spatial depth, gap and chord beat history
 * and treble protection for the shared attack detector. Band edges and
 * detector time constants follow the room rate. Track separated stereo
 * notes across analysis bands for the reflected difference and short decay check.
 * Keep spectral flux and attack history for sustained chords and
 * track stereo motion before and after power normalisation.
 * Included by surround.c for its packed stereo FFT.
 * Separate the front and surrounding speakers before either room response.
 * Four overlapping window products sum to unity. One pair of hops
 * fills an early partition, giving a fixed delay even on single-frame reads. */
#include "width.h"

enum {
    WINDOW = 2 * EARLY,
    HOP = WINDOW / 4,
    FREQ = WINDOW / 2 + 1,
    PRE = WINDOW - HOP,
    SPATIAL_DELAY = PRE + EARLY,
    DIRECT = 20,
    UP = 147, DOWN = 160, LOBE = 48 * DOWN
};

typedef struct {
    float l, r, re, im;
} covariance;
typedef struct {
    covariance band;
    float energy, mid, side, width, width_power, rise, detail;
    float side_send, motion, last_phase, turning;
    float phase, turn, focus, rebound, falls, onset;
} spatial_bin;
typedef struct {
    float power, phase, cross, phase_turn, cross_turn, held;
} pair_meter;
/* Boundaries between FFT lines at 48 kHz. The copy detector covers
 * whole bands at both rates. Size its history for the finer grid. */
enum { COPY_FIRST = 11, COPY_END = 190, COPY_LIMIT = (COPY_END * DOWN + UP - 1) / UP };
static const unsigned short edges48[] = {
    0,  4,  6,  8,   COPY_FIRST, 14, 18, 23, 29, 36, 44, 54,
    65, 78, 93, 111, 133, 159, COPY_END, 227, 271, 324, 388, FREQ
};
enum { ROOM_BANDS = sizeof edges48 / sizeof *edges48 - 1, HOP_STEPS = 128 };
typedef struct {
    unsigned tick;
    int delay;
    float match, lag[ROOM_BANDS], delayed[ROOM_BANDS], pan[ROOM_BANDS];
    float similarity[ROOM_BANDS], slope[ROOM_BANDS];
    float cross[COPY_LIMIT - COPY_FIRST][2];
} copy_meter;
typedef struct {
    float low, high, fall;
} decay_sample;
typedef struct {
    float baseline, room, hold, articulation, ambience, depth;
    unsigned frames, gap;
    float centre[WINDOW / HOP], average, decay, trim;
    unsigned next;
    decay_sample recent, history[8];
    unsigned oldest;
} scene_state;

typedef struct {
    scene_state scene;
    unsigned skip, quiet;
    float signal[2 * (DIRECT + PRE + EARLY)];
    float overlap[2][2 * PRE], side[2 * BLOCK], ready[2 * EARLY];
    spatial_bin bin[ROOM_BANDS];
    float floor[3], impact;
    float wet_early[2 * EARLY], wet_late[2 * BLOCK];
    float side_body;
    pair_meter bass_pair, full_pair;
    float bass_focus, pair_focus, separated;
    float flux, held, spectrum[FREQ / 2];
    unsigned pan_hold, closed;
    width_meter meter;
    dynamics_meter crest;
    copy_meter copies;
} spatial_stream;
typedef struct spatial {
    bank room, early;
    /* Both filtered channels fit in the angle workspace below. */
    struct {
        float sample;
        const float *right;
    } point[WINDOW / 4];
    unsigned direct, bass, body, top, lag_frames, width_end;
    unsigned short edges[ROOM_BANDS + 1];
    unsigned pan_hops, gap_hops;
    float hop, step[HOP_STEPS + 1];
    int automatic, dynamics;
    float window[WINDOW], taper[FREQ];
    float width, crest_step;
    double power[FREQ + 1][4];
    covariance dc;
    four gain[FREQ];
    float reflected_side[FREQ];
    /* The delay search finishes before studio_split fills every angle. */
    union {
        four angle[FREQ];
        struct {
            float left[WINDOW], right[WINDOW];
        };
    };
    const four *response;
    four contour[SHORT_BINS], presence[SHORT_BINS];
    union {
        spatial_stream stream;
        float kernel[LOBE + 1]; /* Only while loading the two responses. */
    };
} spatial;

#include "contrast.inc"

/* The files store full-precision 48 kHz taps. On the loader thread convert
 * all four paths together, centring frame 20 on frame 19. The Kaiser-windowed
 * sinc (beta 12) spans 48 output frames each way so its transition to the
 * new Nyquist leaves the top of the 20 kHz passband intact. */
static void spatial_kernel(float *h) {
    double sum = 0;
    for (int i = 0; i <= LOBE; ++i) {
        double t = (double)i / LOBE, z = 36 * (1 - t * t);
        double term = 1, win = 1;
        for (int j = 1; j <= 24; ++j) {
            term *= z / (j * j);
            win += term;
        }
        double a = 3.141592653589793 * i / DOWN;
        /* Exact sinc zeros avoid subnormal products with the quietest taps. */
        double v = !i ? win : i % DOWN ? win * sin(a) / a : 0;
        sum += i ? 2 * v : v;
        h[i] = (float)v;
    }
    for (int i = 0; i <= LOBE; ++i) h[i] *= (float)(UP / sum);
}

static void spatial_convert(const float *in, const float *kernel, float *out, unsigned at,
                            unsigned count, unsigned frames) {
    for (unsigned i = 0; i < count; ++i) {
        int centre = ((int)(at + i) - 19) * DOWN + DIRECT * UP;
        int j = (centre + UP - 1 - LOBE) / UP;
        if (j < 0) j = 0;
        four v = { 0 };
        for (int p = centre - j * UP; p >= -LOBE && (unsigned)j < frames; p -= UP, ++j)
            v += LOAD(in + 4 * j) * kernel[p < 0 ? -p : p];
        STORE(out + 4 * i, v);
    }
}

static float raised(float x) {
    if (x <= 0) return 0;
    if (x >= 1) return 1;
    return .5 - .5 * cos(3.141592653589793 * x);
}

static void spatial_prepare(spatial *x, unsigned rate, int id) {
    x->direct = direct_frame(rate);
    x->lag_frames = rate / 200;
    x->crest_step = 5.f * HOP / rate;
    x->bass = 240 * WINDOW / rate;
    x->body = 1100 * WINDOW / rate;
    x->top = 8000 * WINDOW / rate;
    /* An edge at k splits lines k-1 and k. Move that midpoint to
     * the nearest gap on this grid. The last band ends at Nyquist. */
    for (unsigned j = 1; j < ROOM_BANDS; ++j)
        x->edges[j] = (unsigned short)(((2 * edges48[j] - 1) * 24000 + rate - 1) / rate);
    x->edges[ROOM_BANDS] = FREQ;
    /* A hop at 44.1 kHz lasts 160/147 as long. Tabulate the equivalent
     * exponential weights here, outside the audio callback. */
    x->hop = 48000.f / rate;
    x->pan_hops = (48 * rate + 24000) / 48000;
    x->gap_hops = (96 * rate + 24000) / 48000;
    for (int i = 0; i <= HOP_STEPS; ++i) {
        double a = (double)i / HOP_STEPS;
        x->step[i] = rate == 48000 ? a : 1 - pow(1 - a, 48000. / rate);
    }
    for (unsigned i = 0; i < WINDOW; ++i)
        x->window[i] = .7071067811865475 * sin((i + .5) * 3.141592653589793 / WINDOW);
    for (unsigned k = 0; k < FREQ; ++k) {
        float f = (float)(k * rate) / WINDOW;
        x->taper[k] = raised((f - 190) / 265) * raised((17800 - f) / 5600);
        if (x->taper[k] > 0) x->width_end = k + 1;
        /* Keep the shape of each room's treble rise at 115% width. The
         * 10 kHz band needs less added width because the front and room
         * already lift it. The final ramp follows the existing roll-off. */
        if (id != ROOM_DIRECT) {
            int studio = id == ROOM_STUDIO;
            x->taper[k] *= 1 - (studio ? .655f : .312f) * smooth_level((f - 4500) / 1000)
                             - (studio ? .1508f : .2524f) * smooth_level((f - 8500) / 1500)
                             + (studio ? .538f : .465f) * smooth_level((f - 10500) / 6000);
        }
    }
    contrast_prepare(x, rate);
    x->stream.skip = PRE / HOP;
}

/* Interpolate changing weights too. A full attack is still immediate. */
static inline float hop_step(const spatial *x, float a) {
    if (a >= 1) return 1;
    float t = a * HOP_STEPS;
    int i = (int)t;
    return x->step[i] + (t - i) * (x->step[i + 1] - x->step[i]);
}

static inline four spatial_flush(four v, float minimum) {
    return (four)((words)v & ((v >= minimum) | (v <= -minimum)));
}

/* One-sided cross-power in frequency order. The upper two lanes are
 * conjugates. Wide prefix sums keep a large bass hit from erasing quiet
 * high-frequency detail in the difference between two sums. */
static void spatial_power(spatial *x, const pair *spectrum) {
    for (unsigned k = 0; k < FREQ; ++k) {
        unsigned i = k % HOP, lane = k / HOP;
        int flip = i > HOP / 2;
        if (flip) i = HOP - i, lane = 3 - lane;
        const pair *p = spectrum + i;
        float a = analysis_sample(p->l.re[lane]), b = analysis_sample(p->l.im[lane]);
        float c = analysis_sample(p->r.re[lane]), d = analysis_sample(p->r.im[lane]);
        covariance v = { a * a + b * b, c * c + d * d, a * c + b * d,
                         flip ? a * d - b * c : b * c - a * d };
        if (!k) x->dc = v;
        double *sum = x->power[k], *next = x->power[k + 1];
        next[0] = sum[0] + v.l;
        next[1] = sum[1] + v.r;
        next[2] = sum[2] + v.re;
        next[3] = sum[3] + v.im;
    }
}

/* Look for a simultaneous rise in two of the kick, body and attack bands.
 * Use the second strongest rise as a shared ceiling. Local onset evidence
 * limits the lift in each band equally in both ears and on both sends. */
static void spatial_impact(spatial *x) {
    spatial_stream *s = &x->stream;
    unsigned edge[] = { 1, x->bass + 1, x->body + 1, x->top + 1 };
    float top = 0, second = 0;
    double *end = x->power[edge[3]];
    /* When almost everything is above 8 kHz, window leakage alone can
     * rise in two bands at once. Keep the reference for Dynamics at
     * least 1% of the full spectrum, including the treble that leaked. */
    double power = end[0] + end[1];
    double minimum = .01 * (x->power[FREQ][0] + x->power[FREQ][1]);
    if (x->dynamics && power < minimum) power = minimum;
    float floor = .001f * power + 1e-10f;
    for (unsigned j = 0; j < 3; ++j) {
        double *a = x->power[edge[j]], *b = x->power[edge[j + 1]];
        float e = b[0] - a[0] + (b[1] - a[1]);
        float rise = unit((e - 1.65f * s->floor[j]) / (.84f * e + floor));
        s->floor[j] += hop_step(x, .17f) * (e - s->floor[j]);
        if (s->floor[j] < 1e-18f) s->floor[j] = 0;
        if (rise > top)
            second = top, top = rise;
        else if (rise > second)
            second = rise;
    }
    s->impact *= 1 - hop_step(x, .30f);
    if (second > s->impact) s->impact = second;
    if (s->impact < 1e-5f) s->impact = 0;
}

/* Each component can decay alone. Keep its square in the normal float
 * range when computing coherence, even with one channel still playing. */
static inline float follow_component(const spatial *x, float old, float sample) {
    float a = hop_step(x, .27f);
    float v = (1 - a) * old + a * sample;
    return __builtin_fabsf(v) < 1e-18f ? 0 : v;
}

static inline void follow_power(const spatial *x, covariance *v, covariance a) {
    v->l = follow_component(x, v->l, a.l);
    v->r = follow_component(x, v->r, a.r);
    v->re = follow_component(x, v->re, a.re);
    v->im = follow_component(x, v->im, a.im);
}

static inline float track_power(const spatial *x, float old, float sample, float a) {
    float y = old + hop_step(x, a) * (sample - old);
    return y > 1e-18f ? y : 0;
}

/* In the mid/side check, compare two 1:2:1 averages four frames apart.
 * This rejects steady bass and softens the treble where half a sample
 * of delay after downsampling can hide a copy. Only the detector sees it. */
static inline four lag_samples(const float *p, int sides) {
    if (!sides) return LOAD(p) - .90f * LOAD(p - 2);
    return (LOAD(p) - LOAD(p - 8)) + 2 * (LOAD(p - 2) - LOAD(p - 10)) +
           (LOAD(p - 4) - LOAD(p - 12));
}

/* Filter both channels once. Overlap the last four frames to stay inside the window. */
static inline __attribute__((always_inline)) void lag_filter(spatial *x, const float *input,
                                                            int first, int sides) {
    for (int i = first; i < WINDOW; i += 4) {
        int at = i > WINDOW - 4 ? WINDOW - 4 : i;
        const float *p = input + 2 * at;
        four a = lag_samples(p, sides), b = lag_samples(p + 4, sides);
#ifdef __mips_msa
        four l = (four)__builtin_msa_pckev_w((words)b, (words)a);
        four r = (four)__builtin_msa_pckod_w((words)b, (words)a);
#else
        four l = __builtin_shufflevector(a, b, 0, 2, 4, 6);
        four r = __builtin_shufflevector(a, b, 1, 3, 5, 7);
#endif
        if (sides) {
            four sum = l + r;
            r -= l;
            l = sum;
        }
        STORE(x->left + at, spatial_flush(l, spatial_floor));
        STORE(x->right + at, spatial_flush(r, spatial_floor));
    }
}

typedef struct {
    float score;
    int lag, negative;
} lag_match;

static const float lag_floor = .55f; /* start of the zero-delay taper */

/* Recheck four neighbouring delays together. A single hit can otherwise
 * swing the score depending on its position in a group of eight. */
static lag_match lag_check(const float *fixed, const float *moving, int start, int end,
                           int offset, int spacing, float *zero) {
    four power = { 0 }, cross = { 0 };
    float left = 0;
    for (int i = start; i < end; i += spacing) {
        float a = fixed[i];
        four b = LOAD(moving + i + offset);
        left += a * a;
        power += b * b;
        cross += a * b;
    }
    if (left < 1e-15f) return (lag_match){ 1, 0, 0 };
    lag_match best = { 0 };
    for (int j = 0; j < 4; ++j) {
        float p = cross[j];
        if (__builtin_fabsf(p) < 8e-16f) continue;
        float score = p * p / (left * power[j] + 1e-30f);
        int d = offset + j;
        /* A centre matches L/R at zero delay, a hard pan matches mid/side. */
        if (!d) *zero = smooth_level((score - lag_floor) / .24f);
        if (score > best.score) best = (lag_match){ score, d, p < 0 };
    }
    return best;
}

/* Screen the remaining delays up to 5 ms either way. Lag zero
 * marks an empty result, since we already checked lags -1 to 2. */
static int lag_search(spatial *x, const float *fixed, const float *moving, int first, int step,
                      float stop) {
    int lag = x->lag_frames, count = 0;
    float left = 0;
    /* Vary the phase within each group of eight to cover steady tones. */
    for (int i = lag + first; i < WINDOW - lag; i += step) {
        int phase = step == 4 ? 0 : (count * (count + 1) / 2 ^ (count >> 3)) & 7;
        int at = i + phase < WINDOW - lag ? i + phase : i;
        float a = fixed[at];
        x->point[count].sample = a;
        x->point[count++].right = moving + at;
        left += a * a;
    }
    if (left < 1e-15f) return 0;
    float maximum = lag_floor;
    int best = 0;
    /* Share each point across five vectors of delays. At 44.1 and
     * 48 kHz each side is exactly 11 or 12 groups. */
    enum { GROUP = 5 };
    for (int k = 4; k <= 2 * lag; k += 4 * GROUP) {
        int d = k <= lag ? -k : k - lag - 3;
        int stride = k <= lag ? -4 : 4;
        four right[GROUP] = { 0 }, product[GROUP] = { 0 };
        for (int i = 0; i < count; ++i) {
            const float *p = x->point[i].right + d;
            for (int g = 0; g < GROUP; ++g) {
                four b = LOAD(p + stride * g);
                right[g] += b * b;
                product[g] += b * x->point[i].sample;
            }
        }
#ifdef __clang__
#pragma clang loop unroll(disable)
#endif
        for (int g = 0; g < GROUP; ++g) {
            for (int j = 0; j < 4; ++j) {
                /* Below either match threshold. Skip both tiny products. */
                float p = product[g][j];
                if (__builtin_fabsf(p) < 8e-16f) continue;
                float power = left * right[g][j] + 1e-30f;
                /* Divide only when the candidate beats the current best. */
                if (p * p > maximum * power) {
                    int offset = d + stride * g + j;
                    if (offset >= -1 && offset <= 2) continue;
                    maximum = p * p / power;
                    best = offset;
                }
            }
            if (maximum >= stop) return best;
        }
    }
    return best;
}

static float delay_score(spatial *x, const float *input, int sides, int step, float *zero) {
    int lag = x->lag_frames, first = sides ? 6 : 1;
    /* Specialise the filter loops so MIPS keeps both channels in vectors. */
    if (sides)
        lag_filter(x, input, first, 1);
    else
        lag_filter(x, input, first, 0);
    /* Anchor the search on the louder channel so swapping ears at
     * an onset gives the same result. Check zero and its neighbours first. */
    int swap = !sides && x->power[FREQ][1] > x->power[FREQ][0];
    const float *fixed = swap ? x->right : x->left, *moving = swap ? x->left : x->right;
    float stop = sides ? .84f : .98f;
    /* Keep the startup grid until the first window fills. Then check
     * the centre and the strongest candidate on every eligible frame. */
    int spacing = step == 4 ? 4 : 1;
    lag_match best = lag_check(fixed, moving, lag + first, WINDOW - lag, -1, spacing, zero);
    if (best.score < stop) {
        int peak = lag_search(x, fixed, moving, first, step, stop);
        if (peak) {
            int offset = peak - 1;
            if (offset < -lag) offset = -lag;
            if (offset > lag - 3) offset = lag - 3;
            lag_match match = lag_check(fixed, moving, lag + first, WINDOW - lag, offset,
                                        spacing, zero);
            if (match.score > best.score) best = match;
        }
    }
    if (sides) x->stream.copies.delay = 2 * best.lag + best.negative;
    /* A double between lags can peak below a whole-frame copy. */
    return sides ? raised((best.score - .72f) / .12f) : raised((best.score - .76f) / .22f);
}

/* A delayed mid in the sides rotates in phase across a band. Average
 * each bin in time before summing magnitudes, or the rotation can hide
 * a strong match. For M=L+R and S=L-R, the real and imaginary parts
 * of M S* are left minus right power and -2 Im(L R*). */
static float band_copy(spatial *x, unsigned j, float ms, float relief, float *motion) {
    unsigned lo = x->edges[j], hi = x->edges[j + 1];
    copy_meter *m = &x->stream.copies;
    m->pan[j] = 0;
    if (lo < COPY_FIRST || hi > COPY_LIMIT) return ms;
    const double *a = x->power[lo], *z = x->power[hi];
    double power = (z[0] - a[0]) + (z[1] - a[1]), common = 2 * (z[2] - a[2]);
    /* Normalise first so a loud passage cannot outweigh a quiet one. */
    float mid = power + common, side = power - common;
    float norm = mid > 1e-15f && side > 1e-15f ? 1 / __builtin_sqrtf(mid * side) : 0;
    float coherence = 0, balance = 0, real = 0;
    float similarity = 0, slope = 0, energy = 0, prev_re = 0, prev_im = 0;
    for (unsigned k = lo; k < hi; ++k) {
        const double *u = x->power[k], *v = x->power[k + 1];
        float *c = m->cross[k - COPY_FIRST];
        float re = analysis_sample(norm * (float)((v[0] - u[0]) - (v[1] - u[1])));
        float im = analysis_sample(norm * (float)(2 * (u[3] - v[3])));
        /* A moving copy can lose phase coherence between windows.
         * Within one window its magnitudes still match, and the phase
         * turns the same way between neighbouring frequency bins. */
        float p = re * re + im * im;
        similarity += __builtin_sqrtf(p);
        energy += p;
        slope += prev_im * re - prev_re * im;
        prev_re = re;
        prev_im = im;
        c[0] = follow_component(x, c[0], re);
        c[1] = follow_component(x, c[1], im);
        coherence += __builtin_sqrtf(c[0] * c[0] + c[1] * c[1]);
        balance += __builtin_fabsf(c[0]);
        real += c[0];
    }
    /* Sum the magnitudes after averaging each line over time. Two
     * instruments panned apart can cancel in the signed band sum. */
    m->pan[j] = smooth_level((balance - .26f) / .24f);
    m->similarity[j] = follow_component(x, m->similarity[j], similarity);
    m->slope[j] = follow_component(x, m->slope[j], slope / (energy + 1e-12f));
    if (!norm) return ms;
    if (hi - lo >= 4) {
        float match = smooth_level((m->similarity[j] - .86f) / .04f) *
                      smooth_level((__builtin_fabsf(m->slope[j]) - .09f) / .08f);
        *motion = m->slope[j] < 0 ? -match : match;
    }
    /* One pan keeps the same louder ear. Opposite pans alone can
     * alternate ears but have little energy out of phase. Require both
     * cues before a local match can withhold added width. */
    float reversal = balance - __builtin_fabsf(real);
    float phase = coherence - balance;
    float local = smooth_level((coherence - .65f) / .15f) *
                  smooth_level((reversal - .025f) / .05f) * smooth_level((phase - .025f) / .10f);
    ms -= relief * smooth_level((.50f - coherence) / .25f);
    return local > ms ? local : ms;
}

static void delayed_copy(spatial *x, const float *input) {
    copy_meter *m = &x->stream.copies;
    if (!x->width) {
        if (m->tick) memset(m, 0, sizeof *m);
        return;
    }
    if (m->tick++ % 4) return;
    /* At startup only the last hop has audio. Keep the denser L/R
     * check until there is enough history to compare mid and side. */
    int ready = x->stream.meter.share != 0;
    float lr0 = 0, ms0 = 0;
    float lr = delay_score(x, input, 0, ready ? 8 : 4, &lr0);
    int delay = m->delay;
    float ms = ready && lr < 1 ? delay_score(x, input, 1, 8, &ms0) : 0;
    /* A moving copy can lose coherence within each band. Only release
     * unrelated backing while the delay and polarity both stay put. */
    if (delay != m->delay) m->match = 0;
    m->match = follow_component(x, m->match, ms);
    float relief = ms * smooth_level((m->match - .65f) / .23f);
    float motion[ROOM_BANDS] = { 0 };
    for (unsigned j = 0; j < ROOM_BANDS; ++j) {
        float local = band_copy(x, j, ms, relief, &motion[j]);
        m->lag[j] = lr > local ? lr : local;
        /* All matches limit new width. Only a delay needs fast release.
         * A strong centre in L/R can coexist with a quiet M/S double. */
        float a = lr * (1 - lr0), b = local * (1 - ms0);
        m->delayed[j] = a > b ? a : b;
        /* Unrelated instruments can agree in one narrow band. A signed
         * sum above three requires four neighbours with the same slope sign. */
        if (j < 3 || !motion[j]) continue;
        float sum = motion[j] + motion[j - 1] + motion[j - 2] + motion[j - 3];
        float copy = smooth_level((__builtin_fabsf(sum) - 3) / .75f);
        if (!copy) continue;
        for (unsigned k = j - 3; k <= j; ++k) {
            if (copy > m->lag[k]) m->lag[k] = copy;
            if (copy > m->delayed[k]) m->delayed[k] = copy;
        }
    }
}

static inline vector spatial_scale(vector v, four g) { return (vector){ v.re * g, v.im * g }; }

static void spatial_synthesize(struct surround *s, const pair *spectrum, float *overlap,
                               float *out) {
    inverse(s, spectrum, WINDOW);
    /* A cubed sine brings the slope to zero at the edges, reducing hop-rate
     * sidebands from spectral gains. For a = sin(t)/sqrt(2), four hops
     * sum a^4 to 3/8. Include 8/3 in the inverse scale of 1/(2*WINDOW)
     * since split_fft doubles both real spectra. The inverse stores L - iR. */
    for (unsigned i = 0; i < WINDOW; i += 4) {
        four a = LOAD(s->spatial->window + i);
        four w = a * a * a * (4.f / (3 * WINDOW));
        vector v = unpack(s->work + i / 4);
        four l = v.re * w, r = -v.im * w;
        if (i < PRE) {
            l += LOAD(overlap + i);
            r += LOAD(overlap + PRE + i);
        }
        if (i < HOP)
            interleave(out + 2 * i, l, r);
        else {
            STORE(overlap + i - HOP, l);
            STORE(overlap + PRE + i - HOP, r);
        }
    }
}

#include "studio.inc"

static float centre_power(const spatial *x, unsigned lo, unsigned hi) {
    const double *a = x->power[lo], *z = x->power[hi];
    return (z[0] - a[0]) + (z[1] - a[1]) + 2 * (z[2] - a[2]);
}

/* A long tail can fall less in one window than the power fluctuates
 * between windows. Smooth each band over about 65 ms. Once per window,
 * compare with eight windows ago (171-186 ms), keeping the eight
 * overlapping comparisons independent of one another. */
static float long_decay(spatial *x, float low, float high) {
    scene_state *s = &x->stream.scene;
    decay_sample *now = &s->recent;
    now->low = track_power(x, now->low, low, .08f);
    now->high = track_power(x, now->high, high, .08f);
    if (!s->next) {
        decay_sample *past = &s->history[s->oldest];
        float fall = 0;
        /* Both bands must fall together. Reject a cut in either one,
         * and ease off near a constant level or a steep drop. */
        if (now->low < .96f * past->low && now->high < .96f * past->high &&
            now->low > .20f * past->low && now->high > .20f * past->high) {
            float ratio = (now->low + now->high) / (past->low + past->high);
            fall = smooth_level((.975f - ratio) / .16f) * smooth_level((ratio - .26f) / .28f);
        }
        /* One drop can only reach .5, two can reach .75. A break in
         * the run leaves the release to the existing trim envelope. */
        float run = fall ? .5f * (past->fall + fall) : 0;
        *past = (decay_sample){ now->low, now->high, run };
        s->oldest = (s->oldest + 1) % (sizeof s->history / sizeof *s->history);
        now->fall = .40f * smooth_level((run - .80f) / .125f);
    }
    return now->fall;
}

/* Look for exposed decays in the centre. Leave a gap between the two
 * bands so even a note at their boundary cannot pose as a broad tail.
 * Compare non-overlapping windows to reject silence and held notes. */
static void spatial_decay(spatial *x) {
    scene_state *s = &x->stream.scene;
    float low = centre_power(x, x->bass + 1, x->body + 1);
    float high = centre_power(x, x->body + x->bass + 1, 4 * x->body + 1);
    /* A nearly cancelling L+R can leave roundoff in the power sums. */
    float power = x->power[FREQ][0] + x->power[FREQ][1];
    float centre = centre_power(x, 0, FREQ);
    float floor = .005f * centre + 1e-8f;
    float mid = low + high > 1e-8f + 3e-7f * power ? low + high : 0;
    /* A dithered gap can look like repeated falls below a loud passage.
     * The power of L+R is twice the stereo sum for a centred source. */
    if (centre <= 2 * quiet_power * WINDOW * WINDOW) mid = 0;
    s->average = track_power(x, s->average, mid, .035f);
    float slow = long_decay(x, mid ? low : 0, mid ? high : 0);
    /* A coherent source fading in both bands can look like a long tail.
     * Require diffuse stereo energy for this slow estimate. Short, exposed
     * decays still count even in a mono recording. */
    if (slow > 0) {
        const double *a = x->power[x->bass + 1], *z = x->power[4 * x->body + 1];
        width_image field = width_analyse(z[0] - a[0], z[1] - a[1], z[2] - a[2], z[3] - a[3]);
        slow *= smooth_level((.95f - field.rank) / .35f);
    }
    float past = s->centre[s->next], tail = 0;
    if (low > floor && high > floor && mid > .0001f * s->average && mid < past) {
        float depth = mid / s->average;
        float fall = mid / past;
        /* A short decay needs at least a 3 dB drop below the running
         * average. Shallow fluctuations also occur during a slow fade. */
        tail = smooth_level((.50f - depth) / .25f) * smooth_level((fall - .10f) / .20f) *
               smooth_level((1 - fall) / .30f);
        /* A chord and its harmonics can dip in both ranges together.
         * Use the previous hop's beat history and slow power so the dip
         * itself cannot hide the notes responsible for it. */
        if (tail) {
            float beats = 0, total = 0;
            for (unsigned j = 0; x->edges[j] <= 4 * x->body; ++j) {
                if (x->edges[j + 1] <= x->bass + 1) continue;
                const spatial_bin *b = x->stream.bin + j;
                total += b->mid;
                if ((b->falls > .04f && b->rebound > .01f) ||
                    (x->stream.separated > .5f && b->turn > .001f))
                    beats += b->mid;
            }
            if (beats > .5f * total) tail = 0;
        }
    }
    if (low > floor && high > floor && mid && mid < .90f * s->average && slow > tail) tail = slow;
    s->centre[s->next] = mid;
    s->next = (s->next + 1) % (WINDOW / HOP);
    /* Ease in over about half a second and out over two. */
    s->decay = track_power(x, s->decay, tail, .03f);
    float trim = .20f * smooth_level((s->decay - .12f) / .20f);
    s->trim = track_power(x, s->trim, trim, trim > s->trim ? .010f : .0025f);
}

static void spatial_hop(struct surround *s, unsigned at, unsigned start) {
    spatial *x = s->spatial;
    spatial_stream *v = &x->stream;
    int id = s->key % ROOM_LIMIT;
    /* With no speaker FIR, take its arrival delay from the input history. */
    unsigned delay = id == ROOM_DIRECT ? x->direct : 0;
    const float *in = v->signal + 2 * (DIRECT + start - delay);
    for (unsigned i = 0; i < WINDOW; i += 4) {
        vector a = stereo_pair(in + 2 * i);
        pack(s->work + i / 4, spatial_scale(a, LOAD(x->window + i)));
    }
    /* Unlike a convolution partition, the full analysis window is populated. */
    stage(s->work, s->phase, WINDOW / 16, 0, WINDOW);
    split_fft(s, s->sum, WINDOW);
    spatial_power(x, s->sum);
    if (id == ROOM_SPATIAL) spatial_decay(x);
    spatial_impact(x);
    studio_split(x, s->sum, s->past, in, id);
    const pair *paths[] = { s->sum, s->past };
    float *inputs[] = { s->input, v->side };
    unsigned paths_used = id == ROOM_DIRECT ? 1 : 2;
    for (unsigned i = 0; i < paths_used; ++i) {
        float *out = inputs[i] + 2 * at;
        spatial_synthesize(s, paths[i], v->overlap[i], out);
        if (v->skip) memset(out, 0, 2 * HOP * sizeof *out);
    }
    if (v->skip) --v->skip;
}
