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

/* Modified for Spatial and Studio room responses, adaptive Dynamics, live delay changes,
 * 44.1 kHz conversion, recovery from missing rooms, natural endings and clean room input.
 * Keep plain width slides on the frames rendered by the room. Preview crossfaded peaks.
 * Split the long response into blocks so we can use the whole recording
 * without waiting for future samples. No allocation or file access in steady playback. */
#include "peq.h"

enum {
    BLOCK = 2048,
    N = 2 * BLOCK,
    BINS = BLOCK / 4 + 1,
    EARLY = BLOCK / 4,
    SHORT_BINS = EARLY / 4 + 1,
    SPLIT = BLOCK / EARLY,
    ROOM_BLOCKS = 5
};
/* 4096 = 4^6. Work on four complex values at once, keeping the real and imaginary
 * parts in separate registers. A spectrum stores just one group from each pair of
 * opposite frequencies, plus the two groups that are their own partners. */
typedef struct {
    float re[4], im[4];
} group;
typedef struct {
    group l, r;
} pair;
typedef struct {
    pair left, right;
} response;
typedef struct {
    response *h;
    pair *history;
    unsigned next, count, filled; /* write slot, number of partitions, history in use */
    group overlap[BLOCK / 4];
} bank;

/* At 2x, 4x and 8x the response rate, apply only the change made by the room to
 * a delayed full-rate signal. Frequencies above the transition pass through. Each 2:1
 * stage uses a symmetric half-band filter. Its centre tap is 1/2, every other
 * tap on that phase is zero. Store the outer half of the other phase at gain 2.
 * Remez, 4*k - 1 taps. Equal weights, grid density 64, stop edge at rate/2 - pass.
 * Normalize the nonzero phase to unity. The two outer stages serve both families. */
/* 88200 Hz, pass to 20000 Hz */
static const float half_88[] = {
    -3.00137259e-07f, 6.97700216e-07f,  -1.4878899e-06f,  2.8460795e-06f,   -5.05424987e-06f,
    8.49386015e-06f,  -1.36677236e-05f, 2.12273662e-05f,  -3.20005165e-05f, 4.70237501e-05f,
    -6.75747506e-05f, 9.5209034e-05f,   -0.000131795488f, 0.000179555456f,  -0.000241099697f,
    0.000319468003f,  -0.000418166106f, 0.000541204587f,  -0.000693135429f, 0.000879091327f,
    -0.00110482436f,  0.00137675053f,   -0.00170199829f,  0.00208847038f,   -0.00254491973f,
    0.00308105326f,   -0.00370766921f,  0.00443684915f,   -0.00528222555f,  0.00625935569f,
    -0.00738624902f,  0.00868411921f,   -0.010178457f,    0.011900587f,     -0.0138899535f,
    0.016197551f,     -0.0188911837f,   0.0220637619f,    -0.0258468967f,   0.0304341f,
    -0.0361225829f,   0.043393638f,     -0.0530806892f,   0.0667614192f,    -0.0878219455f,
    0.125074968f,     -0.21085006f,     0.636166513f,
};
/* 96000 Hz, pass to 20000 Hz */
static const float half_96[] = {
    -4.19057159e-07f, 1.77739412e-06f,  -5.38097765e-06f, 1.35259052e-05f,  -3.00778684e-05f,
    6.11436553e-05f,  -0.000115889248f, 0.000207484598f,  -0.000354144518f, 0.000580229564f,
    -0.000917367754f, 0.00140557566f,   -0.00209438894f,  0.00304408581f,   -0.00432719802f,
    0.00603070157f,   -0.0082595991f,   0.0111431852f,    -0.0148463426f,   0.0195903759f,
    -0.0256925188f,   0.0336443335f,    -0.0442782566f,   0.0591588654f,    -0.0816469714f,
    0.120518476f,     -0.208056211f,    0.635224998f,
};
/* 176400 Hz, pass to 23000 Hz */
static const float half_176[] = {
    2.86564027e-05f, -0.000271798024f, 0.00139128708f, -0.00505227922f, 0.0145682115f,
    -0.0357582495f,  0.0797048807f,    -0.179597244f,  0.624986529f,
};
/* 352800 Hz, pass to 23000 Hz */
static const float half_352[] = {
    0.000781576615f, -0.00776341325f, 0.0388473123f, -0.140274361f, 0.608408868f,
};

enum {
    HIGH_BLOCK = BLOCK * 2,
    BATCH = MIX_BATCH, /* stereo frames, two per MSA register */
    WING = sizeof half_88 / sizeof *half_88,
    LEVELS = 3,
    MAX_FACTOR = 1 << LEVELS,
    MAX_DELAY = (20 + WING * 4) * MAX_FACTOR
};
typedef struct {
    const float *coeff;
    unsigned k;
    float even[2 * (WING + BLOCK + 1)], odd[2 * (2 * WING + BLOCK + BATCH)];
    float low[2 * (2 * WING + BLOCK + BATCH)];
} halfband;
typedef struct {
    unsigned levels, delay, pending;
    float *dry;
} __attribute__((aligned(8))) high_rate;

enum {
    PEAK_DELAY = MIX_AHEAD,
    WING2 = sizeof half_176 / sizeof(float),
    WING4 = sizeof half_352 / sizeof(float),
    PEAK_LAG = (8 * WING + 4 * WING2 + 2 * WING4 + 7) / 8
};
typedef struct {
    float audio[2 * (PEAK_DELAY + BATCH)]; /* full-rate stereo, including the group being read */
    float twice[4 * (WING2 + BATCH)], quad[4 * (WING4 + 2 * BATCH)];
    struct {
        float level[4], curve[4];
    } bound[PEAK_DELAY / BATCH];
    float prev[4], from;
    peak_window peaks;
    int cold;
    unsigned at;
} true_peak;
static const float dse_gain = .5012f; /* 6 dB headroom, including Room Off */

/* Check the interleaved floats too. The two rooms have identical headers. */
typedef struct {
    const char *path;
    unsigned checksum;
} room_file;
static const room_file files[ROOM_LIMIT][2] = {
    [ROOM_SPATIAL] = { { PEQ_ROOT "/etc/spatial-48000.wav", 0x9d428656 },
                       { PEQ_ROOT "/etc/spatial-room-48000.wav", 0x697a9015 } },
    [ROOM_STUDIO] = { { PEQ_ROOT "/etc/studio-48000.wav", 0xab176a08 },
                      { PEQ_ROOT "/etc/studio-room-48000.wav", 0x480a794d } },
};

struct surround {
    int key;
    pair past[BINS], sum[BINS];
    group work[N / 4], phase[N / 4];
    unsigned rev[N / 4];
    bank front;
    struct spatial *spatial;
    unsigned have;
    float input[2 * BLOCK];
    /* Room output, also the four-channel WAVE buffer at open. Leave space for
     * the last reconstructed group and a partial vector. */
    float samples[2 * (HIGH_BLOCK + MAX_FACTOR + 2)];
    true_peak detector;
    int wet, soft;    /* frames into the switch, and left of the input's fade in */
    unsigned factor;  /* native frames per room frame */
    high_rate high[]; /* only allocated above 48 kHz */
};

typedef float four __attribute__((vector_size(16), aligned(4), may_alias));
typedef int words __attribute__((vector_size(16)));
#ifdef __mips_msa
/* Clang scalarizes ordinary vector loads and spills them to the stack on MIPS. */
#define LOAD(p) ((four)__builtin_msa_ld_w((void *)(p), 0))
#define STORE(p, v) __builtin_msa_st_w((words)(v), (p), 0)
#else
#define LOAD(p) (*(const four *)(p))
#define STORE(p, v) (*(four *)(p) = (v))
#endif

typedef struct {
    four re, im;
} vector;
static inline vector unpack(const group *a) { return (vector){ LOAD(a->re), LOAD(a->im) }; }
static inline void pack(group *a, vector b) {
    STORE(a->re, b.re);
    STORE(a->im, b.im);
}
static inline vector product(vector a, vector b) {
    return (vector){ a.re * b.re - a.im * b.im, a.re * b.im + a.im * b.re };
}
/* A quarter turn clockwise (multiply by -i). */
static inline vector turn(vector a) { return (vector){ a.im, -a.re }; }
static inline vector add(vector a, vector b) { return (vector){ a.re + b.re, a.im + b.im }; }
static inline vector sub(vector a, vector b) { return (vector){ a.re - b.re, a.im - b.im }; }

static inline void butterfly(vector *a, vector *b, vector *c, vector *d) {
    vector e = add(*a, *c), f = sub(*a, *c), g = add(*b, *d), h = turn(sub(*b, *d));
    *a = add(e, g);
    *b = add(f, h);
    *c = sub(e, g);
    *d = sub(f, h);
}

/* The forward radix-4 FFT decimates in frequency. The inverse walks the same stages
 * backwards, so they can use the same order of bins without a separate shuffle. */
static __attribute__((noinline)) void stage(group *restrict x, const group *restrict phase,
                                            unsigned s, int inverse, unsigned size) {
    const group *p = phase + s;
    /* Reuse the same three rotations across every group at this offset. */
    for (unsigned j = 0; j < s; ++j, p += 3) {
        vector u = unpack(p), v = unpack(p + 1), w = unpack(p + 2);
        for (unsigned k = 0; k < size / 4; k += 4 * s) {
            group *o = &x[k + j];
            vector a = unpack(o), b = unpack(o + s), c = unpack(o + 2 * s), d = unpack(o + 3 * s);
            if (inverse) {
                b = product(b, u);
                c = product(c, v);
                d = product(d, w);
            }
            butterfly(&a, &b, &c, &d);
            if (!inverse) {
                b = product(b, u);
                c = product(c, v);
                d = product(d, w);
            }
            pack(o, a);
            pack(o + s, b);
            pack(o + 2 * s, c);
            pack(o + 3 * s, d);
        }
    }
}
/* Put the four lanes of each group in different registers for its last butterfly.
 * The MSA interleaves are the same 4 x 4 transpose as the host shuffles. */
static inline void transpose(four *a, four *b, four *c, four *d) {
#ifdef __mips_msa
    typedef long long wide __attribute__((vector_size(16)));
    wide w = (wide)__builtin_msa_ilvr_w((words)*b, (words)*a);
    wide x = (wide)__builtin_msa_ilvl_w((words)*b, (words)*a);
    wide y = (wide)__builtin_msa_ilvr_w((words)*d, (words)*c);
    wide z = (wide)__builtin_msa_ilvl_w((words)*d, (words)*c);
    *a = (four)__builtin_msa_ilvr_d(y, w);
    *b = (four)__builtin_msa_ilvl_d(y, w);
    *c = (four)__builtin_msa_ilvr_d(z, x);
    *d = (four)__builtin_msa_ilvl_d(z, x);
#else
    four w = __builtin_shufflevector(*a, *b, 0, 4, 1, 5),
         x = __builtin_shufflevector(*a, *b, 2, 6, 3, 7);
    four y = __builtin_shufflevector(*c, *d, 0, 4, 1, 5),
         z = __builtin_shufflevector(*c, *d, 2, 6, 3, 7);
    *a = __builtin_shufflevector(w, y, 0, 1, 4, 5);
    *b = __builtin_shufflevector(w, y, 2, 3, 6, 7);
    *c = __builtin_shufflevector(x, z, 0, 1, 4, 5);
    *d = __builtin_shufflevector(x, z, 2, 3, 6, 7);
#endif
}
static __attribute__((noinline)) void fft4(group *x, unsigned size) {
    for (unsigned k = 0; k < size / 4; k += 4) {
        vector a = unpack(&x[k]), b = unpack(&x[k + 1]), c = unpack(&x[k + 2]),
               d = unpack(&x[k + 3]);
        transpose(&a.re, &b.re, &c.re, &d.re);
        transpose(&a.im, &b.im, &c.im, &d.im);
        butterfly(&a, &b, &c, &d);
        transpose(&a.re, &b.re, &c.re, &d.re);
        transpose(&a.im, &b.im, &c.im, &d.im);
        pack(&x[k], a);
        pack(&x[k + 1], b);
        pack(&x[k + 2], c);
        pack(&x[k + 3], d);
    }
}

static inline vector ear(vector sum, vector l, vector a, vector r, vector b) {
    return (vector){ sum.re + l.re * a.re - l.im * a.im + r.re * b.re - r.im * b.im,
                     sum.im + l.re * a.im + l.im * a.re + r.re * b.im + r.im * b.re };
}

/* Add one block through all four paths. Keeping this loop separate and unrolling it
 * lets Clang hoist the large array offsets out of the inner loop on MIPS. */
static __attribute__((noinline)) void accumulate(pair *out, const pair *sum, const pair *x,
                                                 const response *h, unsigned bins) {
#ifdef __clang__
#pragma clang loop unroll_count(4)
#endif
    for (unsigned k = 0; k < bins; ++k) {
        const pair *p = &x[k], *prev = &sum[k];
        const pair *l = &h[k].left, *r = &h[k].right;
        pair *o = &out[k];
        vector u = unpack(&p->l), v = unpack(&p->r);
        vector left = ear(unpack(&prev->l), u, unpack(&l->l), v, unpack(&r->l));
        vector right = ear(unpack(&prev->r), u, unpack(&l->r), v, unpack(&r->r));
        pack(&o->l, left);
        pack(&o->r, right);
    }
}

#ifdef __mips_msa
#define REVERSE(v, dc)                                                                             \
    ((dc) ? (four)__builtin_msa_shf_w((words)(v), 108) : (four)__builtin_msa_shf_w((words)(v), 27))
#else
#define REVERSE(v, dc)                                                                             \
    ((dc) ? __builtin_shufflevector(v, v, 0, 3, 2, 1) : __builtin_shufflevector(v, v, 3, 2, 1, 0))
#endif

/* Deinterleave four stereo frames directly into the first butterfly. */
static inline vector stereo_pair(const float *a) {
    four l = LOAD(a), r = LOAD(a + 4);
    return (vector){ __builtin_shufflevector(l, r, 0, 2, 4, 6),
                     __builtin_shufflevector(l, r, 1, 3, 5, 7) };
}

/* A complex FFT of L+iR. Pair bins k and -k to recover both real transforms.
 * A group holds k, k+N/4, k+N/2 and k+3N/4. The group at N/4-k, reversed,
 * contains their negative frequencies (at DC, leave the first lane in place).
 * The 1024-point FFT drops one base-four digit from the reversal table. */
static void split_fft(struct surround *s, pair *out, unsigned size) {
    unsigned shift = size == N ? 0 : 2, mask = (N / 4 >> shift) - 1;
    group *x = s->work;
    for (unsigned step = size / 64; step; step /= 4) stage(x, s->phase, step, 0, size);
    fft4(x, size);
    for (unsigned k = 0; k < size / 8 + 1; ++k) {
        const group *first = &x[s->rev[k] >> shift], *last = &x[s->rev[-k & mask] >> shift];
        four ar = LOAD(first->re), ai = LOAD(first->im), br = LOAD(last->re), bi = LOAD(last->im);
        br = REVERSE(br, !k);
        bi = REVERSE(bi, !k);
        pair *o = &out[k];
        STORE(o->l.re, ar + br);
        STORE(o->l.im, ai - bi);
        STORE(o->r.re, ai + bi);
        STORE(o->r.im, br - ar);
    }
}

static __attribute__((noinline)) void forward(struct surround *s, const float *in, pair *out,
                                              unsigned size) {
    group *x = s->work;
    /* First stage: the other half of the block is all zero. */
    for (unsigned i = 0; i < size / 16; ++i) {
        const group *p = &s->phase[size / 16 + 3 * i];
        vector u = stereo_pair(in + 8 * i), v = stereo_pair(in + 8 * i + size / 2);
        pack(&x[i], add(u, v));
        pack(&x[i + size / 16], product(add(u, turn(v)), unpack(p)));
        pack(&x[i + 2 * size / 16], product(sub(u, v), unpack(p + 1)));
        pack(&x[i + 3 * size / 16], product(sub(u, turn(v)), unpack(p + 2)));
    }
    split_fft(s, out, size);
}

/* Conjugate the combined spectrum for the inverse. The final conjugation is the
 * minus sign on the right channel when reading the result. */
static __attribute__((noinline)) void inverse(struct surround *s, const pair *spectrum,
                                              unsigned size) {
    unsigned shift = size == N ? 0 : 2, mask = (N / 4 >> shift) - 1;
    group *x = s->work;
    for (unsigned k = 0; k < size / 8 + 1; ++k) {
        group *first = &x[s->rev[k] >> shift], *last = &x[s->rev[-k & mask] >> shift];
        const pair *p = &spectrum[k];
        four ar = LOAD(p->l.re), ai = LOAD(p->l.im), br = LOAD(p->r.re), bi = LOAD(p->r.im);
        STORE(first->re, ar - bi);
        STORE(first->im, -ai - br);
        if (k && k < size / 8) {
            STORE(last->re, REVERSE(ar + bi, 0));
            STORE(last->im, REVERSE(ai - br, 0));
        }
    }
    fft4(x, size);
    for (unsigned step = 1; step < size / 4; step *= 4) stage(x, s->phase, step, 1, size);
}

/* Base-four digit reversal and the three rotations per radix-four butterfly.
 * Compute the tables once, in double, before processing the impulse. */
static void prepare(struct surround *s) {
    for (unsigned i = 1; i < N / 4; ++i) s->rev[i] = s->rev[i / 4] / 4 + (i % 4) * (N / 16);
    for (unsigned n = 1; n < N / 4; n *= 4) {
        for (unsigned k = 1; k < 4; ++k) {
            double step = -6.283185307179586 * k / (16 * n);
            double a = cos(step), b = sin(step), r = 1, i = 0;
            for (unsigned j = 0; j < 4 * n; ++j) {
                group *w = &s->phase[n + 3 * (j / 4) + k - 1];
                /* Give a quarter turn an exact zero. Multiplying the
                 * accumulated roundoff by a fading bin can underflow. */
                w->re[j % 4] = k * j == 4 * n ? 0 : (float)r;
                w->im[j % 4] = (float)i;
                double next = a * r - b * i;
                i = b * r + a * i;
                r = next;
            }
        }
    }
}

/* Align the full-rate signal with the same-ear peak in the recording. */
static unsigned direct_frame(int rate) { return rate == 44100 ? 19 : 20; }

static void response_fft(struct surround *s, response *h, const float *raw, unsigned block,
                         float gain) {
    unsigned bins = block / 4 + 1;
    /* Take one speaker's pair from each of two consecutive four-channel frames.
     * Splitting the complex FFT doubles both real transforms. Fold 1/(2*2*N)
     * into the impulse for the two forward transforms and the unscaled inverse. */
    for (unsigned side = 0; side < 2; ++side) {
        for (unsigned i = 0; i < block; i += 2) {
            four a = LOAD(raw + 4 * i), b = LOAD(raw + 4 * i + 4);
            four v = side ? __builtin_shufflevector(a, b, 2, 3, 6, 7)
                          : __builtin_shufflevector(a, b, 0, 1, 4, 5);
            STORE(s->input + 2 * i, v * (gain / (8 * block)));
        }
        forward(s, s->input, side ? s->sum : s->past, 2 * block);
    }
    /* Plain struct copies here turn into single-word loads and stores on MIPS. */
    for (unsigned k = 0; k < bins; ++k) {
        pack(&h[k].left.l, unpack(&s->past[k].l));
        pack(&h[k].left.r, unpack(&s->past[k].r));
        pack(&h[k].right.l, unpack(&s->sum[k].l));
        pack(&h[k].right.r, unpack(&s->sum[k].r));
    }
}

static inline void interleave(float *a, four l, four r) {
#ifdef __mips_msa
    STORE(a, (four)__builtin_msa_ilvr_w((words)r, (words)l));
    STORE(a + 4, (four)__builtin_msa_ilvl_w((words)r, (words)l));
#else
    STORE(a, __builtin_shufflevector(l, r, 0, 4, 1, 5));
    STORE(a + 4, __builtin_shufflevector(l, r, 2, 6, 3, 7));
#endif
}

#include "spatial.inc"

/* Validate the original floats before changing either the rate or the gain. */
static int read_taps(int fd, float *raw, unsigned n, unsigned *checksum) {
    if (read(fd, raw, 16 * n) != (int)(16 * n)) return 0;
    unsigned value = *checksum;
    for (unsigned i = 0; i < 4 * n; ++i) {
        if (!(__builtin_fabsf(raw[i]) <= 1)) return 0;
        unsigned bits;
        __builtin_memcpy(&bits, raw + i, sizeof bits);
        value = 33 * value + bits;
    }
    *checksum = value;
    return 1;
}

/* Only the fixed IEEE float WAVE files in the read-only firmware. */
static int load(struct surround *s, int fd, int rate, unsigned expected, bank *room, bank *early,
                unsigned frames) {
    unsigned header[14], recorded = 48000;
    unsigned source_frames = frames, checksum = 0;
    if (read(fd, header, sizeof header) != sizeof header || memcmp(header, "RIFF", 4) ||
        memcmp(header + 2, "WAVEfmt ", 8) || header[4] != 16 || header[5] != 0x00040003 ||
        header[6] != recorded || header[8] != 0x00200010 || memcmp(header + 12, "data", 4) ||
        header[13] != frames * 16)
        return 0;
    if (header[1] != 48 + 16 * frames || header[7] != 16u * recorded ||
        memcmp(header + 9, "fact", 4) || header[10] != 4 || header[11] != frames)
        return 0;
    /* The histories are contiguous and empty until the first audio block. */
    float *source = 0;
    if (recorded != (unsigned)rate) {
        source = (void *)s->front.history;
        if (!read_taps(fd, source, frames, &checksum) || checksum != expected) return 0;
    }
    /* The same recording has more samples to add up at 48 kHz, 0.74 dB louder. Match the
     * quieter 44.1 kHz. 6 dB below that, the limiter has next to nothing to do even in loud
     * songs. */
    unsigned length = frames;
    float gain = dse_gain * 44100 / rate;
    while (frames) {
        int head = early->count < SPLIT;
        bank *part = head ? early : room;
        unsigned block = head ? EARLY : BLOCK;
        unsigned bins = block / 4 + 1;
        unsigned n = frames < BLOCK ? frames : BLOCK;
        float *raw = s->samples;
        if (source)
            spatial_convert(source, s->spatial->kernel, raw, length - frames, n, source_frames);
        else if (!read_taps(fd, raw, n, &checksum))
            return 0;
        if (n < BLOCK) memset(raw + 4 * n, 0, 16 * (BLOCK - n));
        for (unsigned i = 0; i < n; i += block)
            response_fft(s, part->h + bins * part->count++, raw + 4 * i, block, gain);
        frames -= n;
    }
    return checksum == expected;
}

static void high_reset(struct surround *s, int base);

/* The header is followed by one filter per 2:1 stage, then the dry delay.
 * room_rate only accepts factors of 1, 2, 4 and 8 after the MAX_FACTOR check. */
static halfband *high_filters(high_rate *h) { return (void *)(h + 1); }
static unsigned high_bytes(unsigned factor) {
    if (factor == 1) return 0;
    return sizeof(high_rate) + __builtin_ctz(factor) * sizeof(halfband) +
           8 * (MAX_DELAY + HIGH_BLOCK + 2 + SPATIAL_DELAY * factor);
}

struct surround *room_prepare(int key) {
    int native = key / ROOM_LIMIT, id = key % ROOM_LIMIT;
    int rate = room_rate(native);
    if (id < ROOM_SPATIAL || !rate || native > rate * MAX_FACTOR) return 0;
    const room_file *file = files[id];
    int direct = id == ROOM_DIRECT;
    int fd = direct ? -1 : open(file->path, 0);
    if (!direct && fd < 0) return 0;
    /* One short partition for the front, five blocks for the room with
     * the first split in four. Resample in the empty histories at 44.1 kHz. */
    enum { LATE = (ROOM_BLOCKS - 1) * BINS, TOTAL = (1 + SPLIT) * SHORT_BINS + LATE };
    _Static_assert(TOTAL * sizeof(pair) >= 4 * ROOM_BLOCKS * BLOCK * sizeof(float),
                   "room resampling workspace");
    unsigned factor = native / rate, high = high_bytes(factor);
    unsigned banks = direct ? 0 : TOTAL * (sizeof(response) + sizeof(pair));
    struct surround *s = calloc(1, sizeof *s + high + sizeof(spatial) + banks);
    if (!s) {
        if (fd >= 0) close(fd);
        return 0;
    }
    s->key = key;
    s->factor = factor;
    spatial *x = s->spatial = (void *)((char *)s->high + high);
    spatial_prepare(x, rate, id);
    prepare(s);
    if (factor > 1) high_reset(s, rate);
    if (direct) return s;
    if (rate == 44100) spatial_kernel(x->kernel);
    response *h = (void *)(x + 1);
    pair *history = (void *)(h + TOTAL);
    s->front.h = h;
    s->front.history = history;
    x->room.h = h + SHORT_BINS;
    x->room.history = history + SHORT_BINS;
    x->early.h = x->room.h + LATE;
    x->early.history = x->room.history + LATE;
    int ok = load(s, fd, rate, file[0].checksum, &x->room, &s->front, EARLY);
    close(fd);
    if (ok) {
        fd = open(file[1].path, 0);
        ok = fd >= 0 &&
             load(s, fd, rate, file[1].checksum, &x->room, &x->early, ROOM_BLOCKS * BLOCK);
        if (fd >= 0) close(fd);
    }
    if (!ok) {
        free(s);
        return 0;
    }
    if (rate == 44100) {
        memset(x->kernel, 0, sizeof x->kernel);
        x->stream.skip = PRE / HOP;
    }
    return s;
}

static void clean(float *in, const float *a, unsigned n) {
    /* A finite EQ tail can still underflow when multiplied by an FFT
     * or sample-rate filter coefficient. Flush below -217 dBFS. */
    const float floor = 0x1p-36f;
    unsigned i = 0;
    for (; i + 4 <= 2 * n; i += 4) {
        words v = (words)LOAD(a + i);
        four finite = (four)(v & ((v & 0x7f800000) != 0x7f800000));
        STORE(in + i, spatial_flush(finite, floor));
    }
    for (; i < 2 * n; ++i)
        in[i] = __builtin_isfinite(a[i]) && __builtin_fabsf(a[i]) >= floor ? a[i] : 0;
}

static void clear(bank *b) {
    b->next = b->filled = 0;
    memset(b->overlap, 0, sizeof b->overlap);
}

/* Older partitions already have all their samples. Work on any range
 * of bins independently, in the same order for every bin. */
static void history_sum(const bank *b, pair *past, unsigned bins, unsigned first, unsigned count) {
    pair *sum = past + first;
    for (unsigned i = 0; i < count; ++i) {
        vector z = { 0 };
        pack(&sum[i].l, z);
        pack(&sum[i].r, z);
    }
    unsigned j = b->next;
    for (unsigned k = 1; k <= b->filled; ++k) {
        j = j ? j - 1 : b->count - 1;
        accumulate(sum, sum, b->history + j * bins + first, b->h + k * bins + first, count);
    }
}

/* spatial_block has already summed the upper bins of the long bank.
 * Short transforms only touch the first SHORT_BINS entries of past. */
static void convolve(struct surround *s, bank *b, const float *input, float *out, unsigned block) {
    unsigned bins = block / 4 + 1;
    history_sum(b, s->past, bins, 0, SHORT_BINS);
    pair *p = b->history + b->next * bins;
    forward(s, input, p, 2 * block);
    accumulate(s->sum, s->past, p, b->h, bins);
    inverse(s, s->sum, 2 * block);
    for (unsigned k = 0; k < block / 4; ++k) {
        vector v = add(unpack(&s->work[k]), unpack(&b->overlap[k]));
        interleave(out + 8 * k, v.re, -v.im);
        pack(&b->overlap[k], unpack(&s->work[k + block / 4]));
    }
    if (++b->next == b->count) b->next = 0;
    if (b->filled + 1 < b->count) ++b->filled;
}

static void spatial_block(struct surround *s, unsigned at) {
    spatial *x = s->spatial;
    spatial_stream *r = &x->stream;
    for (unsigned i = 0; i < EARLY; i += HOP) spatial_hop(s, at + i, i);
    /* High-rate playback adds the delayed native signal after interpolation.
     * Remove the original, equally delayed room-rate signal exactly once. */
    const float *dry = r->signal + 2 * (DIRECT - x->direct);
    if (s->key % ROOM_LIMIT == ROOM_DIRECT) {
        /* No speaker filters, cross-ear feed or reflections. At high rates
         * add just the change to the attenuated native signal. */
        for (unsigned i = 0; i < 2 * EARLY; i += 4) {
            four v = LOAD(s->input + 2 * at + i);
            if (s->factor > 1) v -= LOAD(dry + i);
            STORE(r->ready + i, v * dse_gain);
        }
        memmove(r->signal, r->signal + 2 * EARLY, 8 * (DIRECT + PRE));
        return;
    }
    convolve(s, &s->front, s->input + 2 * at, r->ready, EARLY);
    float *send = r->side + 2 * at;
    pair *history = x->early.history + x->early.next * SHORT_BINS;
    convolve(s, &x->early, send, r->wet_early, EARLY);
    /* Keep the first 512 taps intact. For the remaining reflections,
     * scale this input in both histories before it is used again.
     * A change in level cannot cut off an echo already on its way. */
    if (r->scene.trim > 1e-6f) {
        four gain = (four){ 0 } + (1 - r->scene.trim);
        for (unsigned i = 0; i < SHORT_BINS; ++i) {
            pack(&history[i].l, spatial_scale(unpack(&history[i].l), gain));
            pack(&history[i].r, spatial_scale(unpack(&history[i].r), gain));
        }
        for (unsigned i = 0; i < 2 * EARLY; i += 4) STORE(send + i, LOAD(send + i) * gain);
    }
    for (unsigned i = 0; i < 2 * EARLY; i += 4) {
        four v = LOAD(r->ready + i);
        v += LOAD(r->wet_early + i) + LOAD(r->wet_late + 2 * at + i);
        if (s->factor > 1) v -= LOAD(dry + i);
        STORE(r->ready + i, v);
    }
    memmove(r->signal, r->signal + 2 * EARLY, 8 * (DIRECT + PRE));
    /* The short transforms leave upper bins free. Spread the long history
     * over the first three reads to avoid a burst on the fourth. */
    if (at + EARLY < BLOCK)
        history_sum(&x->room, s->past, BINS, SHORT_BINS + at / 4, EARLY / 4);
    else
        convolve(s, &x->room, r->side, r->wet_late, BLOCK);
}

/* Buffer partial reads up to the next early partition. */
static void room(struct surround *s, const float *in, float *out, unsigned n) {
    unsigned at = s->have;
    s->have = (at + n) % BLOCK;
    spatial_stream *r = &s->spatial->stream;
    while (n) {
        unsigned pos = at % EARLY, count = EARLY - pos;
        if (count > n) count = n;
        clean(r->signal + 2 * (DIRECT + PRE + pos), in, count);
        memcpy(out, r->ready + 2 * pos, 8 * count);
        at += count;
        if (!(at % EARLY)) spatial_block(s, at - EARLY);
        in += 2 * count, out += 2 * count, n -= count;
    }
}

/* Work from the outside in. Reuse each symmetric tap across 32 stereo frames.
 * The arrays have room for a partial last group, whose unused outputs are ignored. */
static void interpolate(const float *coeff, unsigned wing, const float *restrict x,
                        float *restrict y, unsigned n) {
    const float *end = x + 4 * wing;
    for (unsigned i = 0; i < 2 * n; i += 2 * BATCH) {
        four sum[BATCH / 2] = { 0 };
        for (unsigned j = 0; j < wing; ++j) {
            const float *a = x + i + 2 * j, *b = end + i - 2 * j - 2;
            four tap = (four){ 0 } + coeff[j];
            for (unsigned k = 0; k < BATCH / 2; ++k)
                sum[k] += (LOAD(a + 4 * k) + LOAD(b + 4 * k)) * tap;
        }
        for (unsigned k = 0; k < BATCH / 2; ++k) STORE(y + i + 4 * k, sum[k]);
    }
}

/* Each pair ends on the sample we retain. Separating the phases means the centre
 * tap is a single lookup. The input buffers allow a final padded pair. */
static float *reduce_rate(halfband *restrict f, const float *restrict x, unsigned n) {
    unsigned k = f->k;
    float *lo = f->low + 4 * k;
    for (unsigned i = 0; i < n; i += 2) {
        four u = LOAD(x + 4 * i), v = LOAD(x + 4 * i + 4);
        STORE(f->odd + 4 * k + 2 * i, __builtin_shufflevector(u, v, 0, 1, 4, 5));
        STORE(f->even + 2 * k + 2 * i, __builtin_shufflevector(u, v, 2, 3, 6, 7));
    }
    /* Discarded lanes still multiply the previous expansion's scratch
     * samples. A short final group must not carry them to underflow. */
    if (n % BATCH) memset(f->odd + 4 * k + 2 * n, 0, 8 * (BATCH - n % BATCH));
    interpolate(f->coeff, k, f->odd + 2, lo, n);
    for (unsigned i = 0; i < n; i += 2)
        STORE(lo + 2 * i, (LOAD(f->even + 2 * i) + LOAD(lo + 2 * i)) * 0.5f);
    memmove(f->odd, f->odd + 2 * n, 16 * k);
    memmove(f->even, f->even + 2 * n, 8 * k);
    return lo;
}

/* The even frame passes through the centre tap, the odd one is interpolated. */
static void expand(const float *coeff, unsigned k, const float *low, float *v, float *x,
                   unsigned n) {
    interpolate(coeff, k, low + 2, v, n);
    for (unsigned i = 0; i < n; i += 2) {
        four even = LOAD(low + 2 * (i + k)), odd = LOAD(v + 2 * i);
        STORE(x + 4 * i, __builtin_shufflevector(even, odd, 0, 1, 4, 5));
        STORE(x + 4 * i + 4, __builtin_shufflevector(even, odd, 2, 3, 6, 7));
    }
}

static void expand_rate(halfband *restrict f, float *restrict x, unsigned n) {
    if (n % BATCH) memset(f->low + 4 * f->k + 2 * n, 0, 8 * (BATCH - n % BATCH));
    expand(f->coeff, f->k, f->low, f->odd + 4 * f->k, x, n);
    memmove(f->low, f->low + 2 * n, 16 * f->k);
}

static void high_reset(struct surround *s, int base) {
    high_rate *h = s->high;
    if (h->levels) memset(h, 0, high_bytes(s->factor));
    halfband *stages = high_filters(h);
    const float *filters[] = { base == 48000 ? half_96 : half_88, half_176, half_352 };
    const unsigned lengths[] = { base == 48000 ? sizeof half_96 : sizeof half_88, sizeof half_176,
                                 sizeof half_352 };
    h->delay = direct_frame(base) + SPATIAL_DELAY;
    for (unsigned m = 1; m < s->factor; m *= 2) {
        unsigned i = h->levels++;
        halfband *f = &stages[i];
        f->k = lengths[i] / sizeof(float);
        f->coeff = filters[i];
        /* Each filter delays by 2*k frames including the phase alignment. */
        h->delay = 2 * h->delay + 4 * f->k;
    }
    h->dry = (void *)(stages + h->levels);
}

/* One room sample returns factor frames. Keep up to factor-1 for the next call,
 * so an odd decoder read neither drops samples nor moves the filter phase. */
static void high_run(struct surround *s, const float *a, unsigned n) {
    high_rate *h = s->high;
    halfband *stages = high_filters(h);
    float *in = h->dry + 2 * h->delay;
    clean(in, a, n);
    if (n > h->pending) {
        unsigned count = (n - h->pending + s->factor - 1) / s->factor;
        /* End the first group at the next frame due. The dry delay holds the prefix. */
        float *p = in + 2 * (h->pending + 1) - 2 * s->factor;
        for (unsigned i = h->levels; i--;) p = reduce_rate(&stages[i], p, count << i);
        room(s, p, p, count);
        clean(p, p, count); /* The last reflection can be tiny before interpolation. */
        for (unsigned i = 0; i < h->levels; ++i) {
            float *out = s->samples + 2 * h->pending;
            if (i + 1 < h->levels) {
                halfband *next = &stages[i + 1];
                out = next->low + 4 * next->k;
            }
            expand_rate(&stages[i], out, count << i);
        }
        h->pending += count * s->factor;
    }
    h->pending -= n;
    if (s->key % ROOM_LIMIT == ROOM_DIRECT)
        for (unsigned i = 0; i < 2 * n; ++i) h->dry[i] *= dse_gain;
}

/* Keep the vectors local. The 32-bit host tests have no SSE calling convention. */
#ifdef __mips_msa
#define MAX4(x, y) __builtin_msa_fmax_w((x), (y))
#else
#define MAX4(x, y)                                                                                 \
    ({                                                                                             \
        four a_ = (x), b_ = (y);                                                                   \
        words mask_ = a_ > b_;                                                                     \
        (four)((mask_ & (words)a_) | (~mask_ & (words)b_));                                        \
    })
#endif
#define MAGNITUDE(x) ((four)((words)(x) & 0x7fffffff))

/* Skip the FIRs only if every phase fits. Subtract the straight line between
 * samples from each phase (including the slope adjustment) and sum the taps
 * cumulatively twice. Their absolute sum is under .58, so the error is at most
 * .58 times the largest second difference. The two alternating averages
 * each contain one first difference at half gain, allowing another .25. */
static int quiet_block(true_peak *p) {
    const float *x = p->audio;
    /* Consecutive checks share four batches. Finish the last two frames
     * of the previous batch now that their right neighbour is known. */
    enum { LAST = PEAK_DELAY / BATCH - 1 };
    const float *end = x + 2 * (PEAK_DELAY - 1);
    four tail = LOAD(end);
    four level = MAX4(LOAD(p->bound[LAST].level), MAGNITUDE(tail));
    four change =
        MAX4(LOAD(p->bound[LAST].curve), MAGNITUDE(2 * tail - LOAD(end - 2) - LOAD(end + 2)));
    four top = level, curve = change;
    for (int j = LAST - 1; j >= 0; --j) {
        four a = LOAD(p->bound[j].level), b = LOAD(p->bound[j].curve);
        STORE(p->bound[j].level, level);
        STORE(p->bound[j].curve, change);
        level = a;
        change = b;
        top = MAX4(top, level);
        curve = MAX4(curve, change);
    }
    level = change = (four){ 0 };
    for (unsigned i = 2 * (PEAK_DELAY + 1); i < 2 * (PEAK_DELAY + BATCH) - 2; i += 4) {
        four v = LOAD(x + i);
        level = MAX4(level, MAGNITUDE(v));
        change = MAX4(change, MAGNITUDE(2 * v - LOAD(x + i - 2) - LOAD(x + i + 2)));
    }
    STORE(p->bound[LAST].level, level);
    STORE(p->bound[LAST].curve, change);
    top = MAX4(top, level);
    curve = MAX4(curve, change);
    top = MAX4(top, __builtin_shufflevector(top, top, 2, 3, 0, 1));
    curve = MAX4(curve, __builtin_shufflevector(curve, curve, 2, 3, 0, 1));
    four bound = top + .85f * curve;
    return bound[0] < .89f && bound[1] < .89f;
}

/* Both rooms use the three 2:1 filters to measure at 8x the source rate.
 * Keep two more phases for the slope across a batch boundary. */
static void oversample(true_peak *p, const float *x, float *hi) {
    float tmp[8 * BATCH];
    STORE(hi, LOAD(p->prev));
    expand(half_88, WING, x, tmp, p->twice + 4 * WING2, BATCH);
    expand(half_176, WING2, p->twice, tmp, p->quad + 4 * WING4, 2 * BATCH);
    expand(half_352, WING4, p->quad, tmp, hi + 4, 4 * BATCH);
    STORE(p->prev, LOAD(hi + 16 * BATCH));
    memmove(p->twice, p->twice + 4 * BATCH, 16 * WING2);
    memmove(p->quad, p->quad + 8 * BATCH, 16 * WING4);
}

static float measure_peak(true_peak *p, int mix) {
    if (!mix && quiet_block(p)) {
        p->cold = 1;
        return 0;
    }
    float hi[16 * BATCH + 4];
    const float *x = p->audio + 2 * (PEAK_DELAY - 2 * WING);
    /* One previous batch supplies all the 2x and 4x history. */
    four seam = { 0 };
    if (p->cold) {
        oversample(p, x - 2 * BATCH, hi);
        if (mix && p->cold == 1) {
            /* The previous read may have ended between the two
             * samples of a crest. Recheck that interval with real PCM. */
            for (unsigned k = 16 * BATCH - 14; k < 16 * BATCH + 2; k += 4) {
                four level = MAGNITUDE(LOAD(hi + k));
                four slope = MAGNITUDE(LOAD(hi + k - 2) - LOAD(hi + k + 2));
                seam = MAX4(seam, level + .13f * slope);
            }
        }
    }
    p->cold = 0;
    oversample(p, x, hi);
    /* Reconstruction filters disagree most near Nyquist. Estimate the local
     * amplitude there with two 24-frame averages of the alternating signal.
     * Include half a batch to either side for the wider interpolation wings. */
    enum { SPAN = 24, STEPS = 1 + 2 * BATCH / 8 };
    const float *a = p->audio + 2 * (PEAK_DELAY - PEAK_LAG - BATCH / 2);
    /* Share each triangular weight across all nine windows. Keep the
     * centre tap first, followed by the outermost pair moving inwards. */
    four sum[STEPS], edge = { 0 };
    for (int j = 0; j < STEPS; ++j) sum[j] = -SPAN * LOAD(a + 16 * j);
    for (int i = 0; i < SPAN - 1; ++i) {
        float w = i & 1 ? -i - 1 : i + 1;
        int dist = 2 * (SPAN - 1 - i);
        for (int j = 0; j < STEPS; ++j) {
            const float *centre = a + 16 * j;
            sum[j] += w * (LOAD(centre - dist) + LOAD(centre + dist));
        }
    }
    for (int j = 0; j < STEPS; ++j) edge = MAX4(edge, MAGNITUDE(sum[j]));
    four top = seam;
    /* Allow for that uncertainty between samples, up to 15%. The weights
     * are sin(pi * phase / 8), starting one phase after a native sample. */
    static const float weight[4][4] = { { .382683f, .382683f, .707107f, .707107f },
                                        { .92388f, .92388f, 1, 1 },
                                        { .92388f, .92388f, .707107f, .707107f },
                                        { .382683f, .382683f, 0, 0 } };
    four reserve = edge * (1.0f / (SPAN * SPAN));
#ifdef __clang__
#pragma clang loop unroll_count(4)
#endif
    for (unsigned i = 2; i < 16 * BATCH + 2; i += 4) {
        four level = MAGNITUDE(LOAD(hi + i));
        /* At a local maximum a quadratic fit adds at most 1/8 of the
         * difference between neighbours. Round up slightly for sinusoids. */
        four slope = MAGNITUDE(LOAD(hi + i - 2) - LOAD(hi + i + 2));
        four add = reserve * LOAD(weight[i / 4 % 4]);
        four allowed = level * .15f;
        add = -MAX4(-add, -allowed);
        top = MAX4(top, level + .13f * slope + add);
    }
    float peak = 0;
    for (int j = 0; j < 4; ++j)
        if (top[j] > peak) peak = top[j];
    return peak;
}

/* A flat extension of a steady tone rings at a decoder boundary.
 * When eight frames follow a sinusoid, continue it in the detector
 * only. This works in either direction, including at the first read. */
static void mix_edge(float *tail, const float *last, int step, int frames) {
    /* x[n-1] + x[n+1] = 2 cos(w) x[n]. Avoid zero crossings and
     * nearly repeated roots, where extrapolation is ill-conditioned. */
    const float *p = last - step;
    if (__builtin_fabsf(*p) < __builtin_fabsf(p[-step])) p -= step;
    float size = __builtin_fabsf(*p);
    float c = size > .01f ? (p[-step] + p[step]) / *p : 2;
    if (__builtin_fabsf(c) < 1.99f) {
        int i;
        for (i = 1; i < 7; ++i) {
            const float *x = last - step * i;
            if (__builtin_fabsf(x[-step] + x[step] - c * *x) >= .002f * size) break;
        }
        if (i == 7) {
            float u = last[-step], v = *last;
            for (i = 0; i < frames; ++i) {
                tail[step * i] = c * v - u;
                u = v, v = tail[step * i];
            }
            return;
        }
    }
    for (int i = 0; i < frames; ++i) tail[i * step] = *last;
}

static true_peak mix_meter;

/* Crossfade already has the mixed samples in hand. Centre the same 8x
 * detector on the next batch without delaying playback or allocating
 * a room. Keep the original, unattenuated history across decoder reads. */
float mix_peak(const float *a, unsigned frames, int nch, int start) {
    enum { PAST = PEAK_DELAY - PEAK_LAG, AHEAD = BATCH + PEAK_LAG };
    float *next = mix_meter.audio + 2 * PAST;
    unsigned n = frames < AHEAD ? frames : AHEAD;
    if (nch == 2)
        memcpy(next, a, 2 * n * sizeof(float));
    else
        for (unsigned i = 0; i < n; ++i) next[2 * i] = next[2 * i + 1] = a[i];
    if (start) {
        for (int c = 0; c < 2; ++c) {
            if (n >= 8)
                mix_edge(next + c - 2, next + c, -2, PAST);
            else
                for (int i = 1; i <= PAST; ++i) next[c - 2 * i] = next[c];
        }
        mix_meter.cold = 2; /* no real previous interval to recheck */
    }
    if (n < AHEAD) {
        float *tail = next + 2 * n;
        mix_edge(tail, tail - 2, 2, AHEAD - n);
        mix_edge(tail + 1, tail - 1, 2, AHEAD - n);
    }
    /* A flat or slowly rising mix already has its crest at the samples.
     * Let the per-frame limiter follow it without stepping ahead. */
    unsigned i = 0;
    while (i < 2 * n && __builtin_fabsf(next[i] - (next - 2)[i]) < .0001f) ++i;
    float top = i < 2 * n ? measure_peak(&mix_meter, 1) : 0;
    mix_meter.cold = n < AHEAD || i == 2 * n;
    unsigned done = n < BATCH ? n : BATCH;
    memmove(mix_meter.audio, mix_meter.audio + 2 * done, 2 * PAST * sizeof(float));
    return top;
}

static void next_peak(true_peak *p, int fade) {
    float peak = measure_peak(p, 0);
    if (peak < x_ceiling) peak = x_ceiling;
    memmove(p->audio, p->audio + 2 * BATCH, 8 * PEAK_DELAY);
    p->from = p->peaks.goal;
    window_peak(&p->peaks, peak, fade * 5 / 2, BATCH);
}

static inline float preview_at(const true_peak *p, unsigned i, float cut) {
    float goal = p->peaks.goal, from = p->from, t = (float)(i + 1) / BATCH;
    if (goal <= from || goal * (1 - cut) <= x_ceiling) return from + (goal - from) * t;
    /* A linear peak ramp can take most of a deep cut on the first frame.
     * Ramp the linked gain instead. Start at the effective ceiling and
     * soften the onset in proportion to the gain lost. */
    if (i + 1 == BATCH) return goal;
    if (from * (1 - cut) < x_ceiling) from = x_ceiling / (1 - cut);
    float drop = 1 - from / goal;
    t -= drop * t * (1 - t) * (1 - t);
    return from / (1 - drop * t);
}

/* Queue both ears of the room together. The detector lags by 48 + 9/2 + 5/4 frames.
 * 128 frames leave a full batch to lower the gain before its earliest peak,
 * even on single-frame reads. */
static float anticipate(true_peak *p, float *a, int fade, float cut) {
    unsigned i = p->at;
    if (!i) next_peak(p, fade);
    p->audio[2 * (PEAK_DELAY + i)] = a[0];
    p->audio[2 * (PEAK_DELAY + i) + 1] = a[1];
    a[0] = p->audio[2 * i];
    a[1] = p->audio[2 * i + 1];
    p->at = (i + 1) % BATCH;
    return preview_at(p, i, cut);
}

/* The next mixed read is not available yet. Take its first samples
 * from the incoming room's delay line. Only the trailing edge of the
 * detector needs extrapolation. Leave the live gain and queue alone. */
int room_preview(const stereo_dsp *d, float *a) {
    int fade = d->feed.rate / 50;
    if (!d->room || d->room->wet != fade || d->dip) return 0;
    true_peak p = d->room->detector;
    const float *end = p.audio + 2 * ((p.at ? p.at : BATCH) + PEAK_DELAY);
    mix_edge(a, end - 2, 2, MIX_AHEAD);
    mix_edge(a + 1, end - 1, 2, MIX_AHEAD);
    xfeed_dsp feed = d->feed;
    stereo_output out = { .cut = d->cut };
    for (unsigned i = 0; i < MIX_AHEAD; ++i, a += 2) {
        float preview = anticipate(&p, a, fade, d->cut);
        stereo_limit(&feed, &out, a, 0, 0, 0, x_ceiling, preview);
    }
    return 1;
}

/* Approach the next crest over the preceding batch. With an active
 * room we can span a short read. Without the queued audio, take the
 * last partial batch now and measure the next one when it arrives. */
float mix_advance(const float *a, unsigned frames, const float *ahead, float cut, int start,
                  unsigned *batch) {
    true_peak *p = &mix_meter;
    unsigned left = frames;
    if (start) p->at = 0;
    unsigned i = p->at;
    if (!i) {
        float joined[2 * MIX_AHEAD];
        if (ahead && frames < MIX_AHEAD) {
            memcpy(joined, a, 8 * frames);
            memcpy(joined + 2 * frames, ahead, 8 * (MIX_AHEAD - frames));
            a = joined;
            frames = MIX_AHEAD;
        }
        float prev = p->peaks.goal;
        if (start || prev < 0) prev = mix_peak(a, frames, 2, start);
        p->from = prev;
        p->peaks.goal = frames > BATCH ? mix_peak(a + 2 * BATCH, frames - BATCH, 2, 0) : -1;
        if (!ahead && frames <= BATCH) i = BATCH - frames;
    }
    /* Only a rising overload needs a new demand on every frame. */
    int rising = p->peaks.goal > p->from && p->peaks.goal * (1 - cut) > x_ceiling;
    *batch = rising ? 1 : left < BATCH - i ? left : BATCH - i;
    p->at = (i + *batch) % BATCH;
    return rising ? preview_at(p, i, cut) : p->from;
}

static inline int above_limit(four l, four r, float ceiling) {
    words above = (l > ceiling) | (r > ceiling) | (l < -ceiling) | (r < -ceiling);
#ifdef __mips_msa
    typedef unsigned char bytes __attribute__((vector_size(16)));
    return __builtin_msa_bnz_v((bytes)above);
#else
    return above[0] | above[1] | above[2] | above[3];
#endif
}

/* A settled batch often has one held peak. If it covers both ears and
 * needs no release, the linked gain is identical for all 32 frames. */
static void limit_batch(struct surround *s, xfeed_dsp *d, stereo_output *out, float *a,
                        unsigned start, int fade) {
    true_peak *p = &s->detector;
    next_peak(p, fade);
    four top = { 0 };
    for (unsigned i = 0; i < 2 * BATCH; i += 4) {
        four v = LOAD(s->samples + 2 * start + i);
        if (s->factor > 1) v += LOAD(s->high->dry + 2 * start + i);
        STORE(p->audio + 2 * PEAK_DELAY + i, v);
        top = MAX4(top, MAGNITUDE(LOAD(p->audio + i)));
    }
    float goal = p->peaks.goal;
    float demand = goal * ((1 - out->cut) / x_ceiling);
    if (p->from == goal && (!d->peak || demand - 1 >= d->peak) && !above_limit(top, top, goal)) {
        float gain =
            goal <= x_ceiling && !d->peak ? 1 : peak_gain(&d->peak, demand, d->release, 0, 0);
        for (unsigned i = 0; i < 2 * BATCH; i += 4) STORE(a + i, LOAD(p->audio + i) * gain);
    } else {
        for (unsigned i = 0; i < BATCH; ++i) {
            float preview = preview_at(p, i, out->cut);
            a[0] = p->audio[2 * i];
            a[1] = p->audio[2 * i + 1];
            stereo_limit(d, out, a, 0, 0, 0, x_ceiling, preview);
            a += 2;
        }
    }
}

static unsigned arrival(const struct surround *s, int rate) {
    if (s->factor > 1) return s->high->delay;
    return direct_frame(rate) + SPATIAL_DELAY;
}

static void reset_room(struct surround *s, int rate, int live) {
    s->detector = (true_peak){ .peaks.goal = x_ceiling };
    /* Each echo would repeat a mid-wave cut as a tick. Ease in the room's
     * own input over the first quarter of a live switch. */
    s->soft = live ? rate / 200 : 0;
    s->wet = live ? -(int)arrival(s, rate) - s->soft : rate / 50;
    memset(&s->spatial->stream, 0, sizeof s->spatial->stream);
    s->spatial->stream.skip = PRE / HOP;
    clear(&s->front);
    clear(&s->spatial->early);
    clear(&s->spatial->room);
    s->have = 0;
    if (s->factor > 1) high_reset(s, rate / (int)s->factor);
}

static unsigned available(const struct surround *s) {
    unsigned n = BLOCK - s->have;
    if (s->factor > 1) {
        n = n * s->factor + s->high->pending;
        if (n > HIGH_BLOCK) n = HIGH_BLOCK;
    }
    return n;
}

static void render(struct surround *s, const float *in, unsigned n, int fade) {
    /* Count trailing silence before buffering or downsampling. Even one
     * last frame in a partial partition can restart the entire decay. */
    unsigned end = room_audible(in, n);
    spatial_stream *v = &s->spatial->stream;
    if (end)
        v->quiet = n - end;
    else if (v->quiet < ROOM_BLOCKS * BLOCK * s->factor)
        v->quiet += n;
    if (s->soft) {
        int quarter = fade / 4;
        /* A spatial hop can reuse the FFT workspace before this read ends. */
        float *b = memcpy(s->factor == 1 ? (void *)s->samples : (void *)s->work, in, 8 * n);
        for (unsigned i = 0; i < n && s->soft; ++i) {
            float gain = 1 - (float)s->soft-- / quarter;
            b[2 * i] = analysis_sample(b[2 * i]) * gain;
            b[2 * i + 1] = analysis_sample(b[2 * i + 1]) * gain;
        }
        in = b;
    }
    if (s->factor > 1)
        high_run(s, in, n);
    else
        room(s, in, s->samples, n);
}

static void consume(struct surround *s, unsigned n) {
    if (s->factor == 1) return;
    high_rate *h = s->high;
    memmove(h->dry, h->dry + 2 * n, 8 * h->delay);
    if (h->pending) memmove(s->samples, s->samples + 2 * n, 8 * h->pending);
}

static void replace_room(stereo_dsp *d, struct surround *s) {
    room_retire(d->room);
    d->room = s;
    d->shared_width = 0;
    d->incoming = 0;
}

/* Finish a handover before preparing another. Until publication the old room
 * keeps playing, including when a read or allocation failed. A seek or a held
 * Crossfade tail resets the chosen history, never a half-finished blend. */
static void select_room(stereo_dsp *d, int on, int fade) {
    int key = room_key(d->feed.rate, d->selection);
    if (!d->started && d->incoming) {
        if (on && d->incoming->key == key)
            replace_room(d, d->incoming);
        else {
            room_retire(d->incoming);
            d->incoming = 0;
        }
    }
    if (!on && d->incoming) {
        /* The outgoing room has stayed fully wet. Begin a normal power-off
         * from there, even if the listener reverses the switch again. */
        room_retire(d->incoming);
        d->incoming = 0;
        d->room->wet = fade;
    }
    if (!on || d->incoming) return;
    if (d->room && key == d->room->key) {
        if (d->request) room_cancel(d);
        return;
    }
    if (key != d->request) {
        d->request = key;
        d->pending_frames = 0;
    }
    int wait = d->room && (d->pending_frames < (unsigned)fade || d->room->wet < fade);
    struct surround *s = room_request(d, wait);
    if (!s) return;
    if (s->key != key) {
        room_retire(s);
        return;
    }
    /* A quick A-B-A can satisfy the last request with the first A. */
    room_cancel(d);
    reset_room(s, d->feed.rate, 1);
    if (!d->room) {
        d->room = s;
        return;
    }
    /* Run one renderer at a time. Stay muted through the new room's
     * input ramp, direct delay and limiter lookahead. */
    d->incoming = s;
    d->hold = fade - 1 - s->wet + PEAK_DELAY;
}

/* Always let the direct pulse reach both ears. The fitted reflections end
 * at 206 ms. Allow another 4 ms for the taper, less any quiet frames already
 * rendered. During a switch either room can have echoes outstanding. */
static unsigned end_delay(const struct surround *s, int rate, unsigned *tail) {
    if (!s) return 0;
    if (s->key % ROOM_LIMIT != ROOM_DIRECT) {
        unsigned span = rate * 210 / 1000, quiet = s->spatial->stream.quiet;
        if (span > quiet + *tail) *tail = span - quiet;
    }
    return arrival(s, rate) + PEAK_DELAY + rate / 1000;
}
unsigned room_delay(const stereo_dsp *d, unsigned *tail) {
    *tail = 0;
    unsigned a = end_delay(d->room, d->feed.rate, tail);
    unsigned b = end_delay(d->incoming, d->feed.rate, tail);
    return a > b ? a : b;
}

/* Poll once before choosing the input controls. Only hand them to the spatial renderer
 * when its filters are ready. A pending or failed load keeps the old path. */
int room_controls(stereo_dsp *d, int on, float width, int automatic, int dynamics) {
    select_room(d, on, d->feed.rate / 50);
    if (d->room && !d->started) {
        if (on)
            reset_room(d->room, d->feed.rate, 0);
        else
            replace_room(d, 0);
    }
    struct surround *s = d->incoming ? d->incoming : d->room;
    if (!on || !s) return 0;
    if (s->key != room_key(d->feed.rate, d->selection)) return 1;
    spatial *x = s->spatial;
    x->width = width;
    x->automatic = automatic;
    x->dynamics = dynamics;
    x->response = d->contrast == SPECTRAL_FULL       ? x->contour
                  : d->contrast == SPECTRAL_PRESENCE ? x->presence
                                                     : 0;
    return 1;
}

/* Take the wet and dry signals from the same input. During the 20 ms switch the dry
 * path can be Crossfeed, but its output never goes through the room or vice versa. */
unsigned surround_run(stereo_dsp *d, float *a, unsigned frames, int level, stereo_output *out) {
    int on = level == FEED_SURROUND, fade = d->feed.rate / 50;
    struct surround *s = d->room;
    /* Only a slide to or from Off can pass an existing input overload. Track
     * that slide across both effects, even if a switch reverses halfway. */
    float active = d->started ? d->feed.mix : 1;
    unsigned used = 0;
    while (frames) {
        int toward = on && !d->incoming;
        /* Return the first fully dry frame to Crossfeed or Smart Width. */
        if (!toward && s->wet <= 1) {
            if (on) {
                replace_room(d, d->incoming);
                s = d->room;
                s->wet = fade;
                continue;
            }
            room_retire(d->incoming);
            replace_room(d, 0);
            if (!d->feed.on) active = 0;
            break;
        }
        high_rate *h = s->factor > 1 ? s->high : 0;
        unsigned n = available(s);
        if (n > frames) n = frames;
        if (!toward && n >= (unsigned)s->wet) n = s->wet - 1;
        int settled = toward && s->wet == fade;
        /* Finish a plain width slide on both paths only if the room
         * already heard it. Leave the dry frames after the switch to
         * stereo_shape, which detects attacks before the matrix. */
        d->shared_width = d->width.to || (d->shared_width && d->width.left);
        if (d->shared_width) width_run(d, a, n);
        render(s, a, n, fade);
        /* The renderer has taken its input. Only the dry side of the
         * blend should hear the broadband Smart Width and Dynamics ramps. */
        stereo_shape(d, a, n, out);
        unsigned i = 0;
        int batch = settled && active == 1 && !d->feed.on && !out->dry && !out->left;
        while (i < n) {
            if (batch && !s->detector.at && n - i >= BATCH) {
                limit_batch(s, &d->feed, out, a, i, fade);
                i += BATCH;
                a += 2 * BATCH;
                continue;
            }
            float *wet = s->samples + 2 * i;
            if (h) {
                wet[0] += h->dry[2 * i];
                wet[1] += h->dry[2 * i + 1];
            }
            float preview = anticipate(&s->detector, wet, fade, out->cut);
            float x = __builtin_fabsf(a[0]), y = __builtin_fabsf(a[1]);
            float dry = x > y ? x : y;
            /* Crossfade the two processed signals. Fading Crossfeed itself
             * to unity first would briefly expose the unfiltered bass. */
            if (d->feed.on && on && s->wet == fade) {
                float peak = d->feed.peak;
                xfeed_reset(&d->feed, d->feed.rate);
                d->feed.peak = peak;
            } else if (d->feed.on || (!on && level))
                xfeed_run(&d->feed, a, 1, on ? d->feed.to : level, 0);
            float mix = 1;
            if (d->incoming)
                --s->wet;
            else if (!toward || s->wet < fade) {
                s->wet += toward ? 1 : -1;
                /* Keep bypass on the current frame. Blend once, after lookahead,
                 * over the middle 10 ms to shorten any phase cancellation. */
                mix = smooth_level(2.f * s->wet / fade - .5f);
            }
            if (mix == 1) {
                a[0] = wet[0], a[1] = wet[1];
            } else {
                if (!__builtin_isfinite(a[0])) a[0] = 0;
                if (!__builtin_isfinite(a[1])) a[1] = 0;
                /* A recovered room takes full input while its delay fills.
                 * Keep just the audible dry path at the fallback level. */
                if (d->fallback.mix) {
                    a[0] *= 1 - d->fallback.mix;
                    a[1] *= 1 - d->fallback.mix;
                }
                a[0] += analysis_sample(wet[0] - a[0]) * mix;
                a[1] += analysis_sample(wet[1] - a[1]) * mix;
                preview *= mix;
            }
            /* A warm-up can be cancelled on any frame. Until the room is
             * audible, follow Crossfeed's own slide all the way to Off. */
            active = d->feed.on ? d->feed.mix : mix;
            /* Bring in the lower room ceiling with the room itself. Only
             * the remaining dry signal may carry an existing overload. */
            float bypass = (1 - mix) * (d->feed.on ? 1 - active : 1);
            float ceiling = 1 + (x_ceiling - 1) * mix;
            int left = s->wet > d->feed.ramp ? s->wet : d->feed.ramp;
            if (d->feed.to || (on && s->wet > 0)) left = 0;
            stereo_limit(&d->feed, out, a, dry, bypass, left, ceiling, preview);
            ++i;
            a += 2;
        }
        frames -= n;
        used += n;
        consume(s, n);
    }
    if (d->request && d->pending_frames < (unsigned)fade) d->pending_frames += used;
    if (d->room && d->room->wet == fade && ramp_on(&d->fallback)) d->fallback = (stereo_ramp){ 0 };
    d->feed.mix = active;
    return used;
}
