/* Diamond Sound Engine™ (DSE). Copyright (c) 2026 Diamond Bond
 * SPDX-License-Identifier: GPL-3.0-only
 *
 * Additional terms under GPLv3 section 7(b) and 7(c): preserve this notice
 * and the line below in this material and in the Appropriate Legal Notices
 * displayed by works containing it. Mark changed versions as changed, and
 * do not misrepresent their origin.
 *
 * "Contains the Diamond Sound Engine (DSE) by Diamond Bond,
 * https://github.com/DiamondBond/q2-pod" */

/* Realistic Surround. Joe0Bloggs' four speaker-to-ear responses, as used in JamesDSP
 * (assets/surround/surround-notice.txt). One stereo FFT per direction per block, with
 * the long impulse split into blocks so we can use the whole recording without waiting
 * for a block of future samples. No allocation or file access in steady playback. */
#include "peq.h"

enum {
    BLOCK = 2048,
    N = 2 * BLOCK,
    PARTS = 32768 / BLOCK,
    BINS = BLOCK / 4 + 1,
    EARLY = BLOCK / 4,
    SHORT_BINS = EARLY / 4 + 1,
    SPLIT = BLOCK / EARLY,
    TOTAL_BINS = BINS * (PARTS - 1) + SPLIT * SHORT_BINS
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
    BATCH = 32, /* stereo frames, two per MSA register */
    WING = sizeof half_88 / sizeof *half_88,
    LEVELS = 3,
    MAX_FACTOR = 1 << LEVELS,
    MAX_DELAY = (20 + WING * 4) * MAX_FACTOR
};
typedef struct {
    float coeff[WING][4];
    unsigned k;
    float even[2 * (WING + BLOCK + 1)], odd[2 * (2 * WING + BLOCK + BATCH)];
    float low[2 * (2 * WING + BLOCK + BATCH)];
} halfband;
typedef struct {
    float late[2 * BLOCK];
    halfband filter[LEVELS];
    unsigned levels, delay, pending;
    float dry[2 * (MAX_DELAY + HIGH_BLOCK + 2)];
} high_rate;

struct surround {
    response h[TOTAL_BINS];
    pair history[TOTAL_BINS], past[BINS], sum[BINS];
    group work[N / 4], phase[N / 4];
    unsigned rev[N / 4];
    bank room, early;
    unsigned have;
    float input[2 * BLOCK];
    /* Room output, also the four-channel WAVE buffer at open. Leave space for
     * the last reconstructed group and a partial vector. */
    float samples[2 * (HIGH_BLOCK + MAX_FACTOR + 2)];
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
static __attribute__((noinline)) void forward(struct surround *s, const float *in, pair *out,
                                              unsigned size) {
    unsigned shift = size == N ? 0 : 2;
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
    for (unsigned step = size / 64; step; step /= 4) stage(x, s->phase, step, 0, size);
    fft4(x, size);
    for (unsigned k = 0; k < size / 8 + 1; ++k) {
        const group *first = &x[s->rev[k] >> shift],
                    *last = &x[s->rev[(size / 4 - k) & (size / 4 - 1)] >> shift];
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
/* Conjugate the combined spectrum for the inverse. The final conjugation is the
 * minus sign on the right channel when reading the result. */
static __attribute__((noinline)) void inverse(struct surround *s, unsigned size) {
    unsigned shift = size == N ? 0 : 2;
    group *x = s->work;
    for (unsigned k = 0; k < size / 8 + 1; ++k) {
        group *first = &x[s->rev[k] >> shift],
              *last = &x[s->rev[(size / 4 - k) & (size / 4 - 1)] >> shift];
        const pair *p = &s->sum[k];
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
                w->re[j % 4] = (float)r;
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

/* Only the two fixed IEEE float WAVE files in the read-only firmware.
 * A missing or short file leaves the input alone. */
static int load(struct surround *s, int fd, int rate) {
    unsigned header[14], frames = rate == 44100 ? 30106 : 32768;
    if (read(fd, header, sizeof header) != sizeof header || memcmp(header, "RIFF", 4) ||
        memcmp(header + 2, "WAVEfmt ", 8) || header[4] != 16 || header[5] != 0x00040003 ||
        header[6] != (unsigned)rate || header[8] != 0x00200010 || memcmp(header + 12, "data", 4) ||
        header[13] != frames * 16)
        return 0;
    prepare(s);
    /* The same recording has more samples to add up at 48 kHz, 0.74 dB louder. Match the
     * quieter 44.1 kHz. 6 dB below that, the limiter has next to nothing to do even in loud
     * songs. */
    float gain = 0.5012f * 44100 / rate;
    /* The four short partitions occupy the space after the long ones. */
    s->room.h = s->h;
    s->room.history = s->history;
    if (s->factor > 1) {
        bank *early = &s->early;
        early->h = s->h + (PARTS - 1) * BINS;
        early->history = s->history + (PARTS - 1) * BINS;
    }
    while (frames) {
        int head = s->factor > 1 && s->early.count < SPLIT;
        bank *part = head ? &s->early : &s->room;
        unsigned block = head ? EARLY : BLOCK;
        unsigned bins = block / 4 + 1;
        unsigned n = frames < block ? frames : block;
        float *raw = s->samples;
        response *h = part->h + bins * part->count++;
        if (read(fd, raw, 16 * n) != (int)(16 * n)) return 0;
        if (n < block) memset(raw + 4 * n, 0, 16 * (block - n));
        /* At higher rates the delayed direct signal is already present. Subtract
         * its unit impulse from the two same-ear paths to get just the change. */
        if (head && part->count == 1) {
            unsigned i = 4 * direct_frame(rate);
            raw[i] -= 1 / gain;
            raw[i + 3] -= 1 / gain;
        }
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
        frames -= n;
    }

    return 1;
}

static struct surround *start(int rate) {
    unsigned factor = 1;
    while (rate > 48000 && !(rate & 1) && factor < MAX_FACTOR) {
        rate /= 2;
        factor *= 2;
    }
    if (rate != 44100 && rate != 48000) return 0;
    int fd = open(
        rate == 44100 ? PEQ_ROOT "/etc/surround-44100.wav" : PEQ_ROOT "/etc/surround-48000.wav", 0);
    if (fd < 0) return 0;
    struct surround *s = calloc(1, sizeof *s + (factor > 1 ? sizeof(high_rate) : 0));
    if (s) {
        s->factor = factor;
        if (!load(s, fd, rate)) free(s), s = 0;
    }
    close(fd);
    return s;
}

static void clean(float *in, const float *a, unsigned n) {
    /* Clear NaNs and infinities before they can poison the whole response. */
    unsigned i = 0;
    for (; i + 4 <= 2 * n; i += 4) {
        words v = (words)LOAD(a + i);
        STORE(in + i, (four)(v & ((v & 0x7f800000) != 0x7f800000)));
    }
    for (; i < 2 * n; ++i) in[i] = __builtin_isfinite(a[i]) ? a[i] : 0;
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

static void clear(bank *b) {
    b->next = b->filled = 0;
    memset(b->overlap, 0, sizeof b->overlap);
}

/* Earlier blocks contribute the same sum to every part of this block. On a short
 * decoder read, redo just the current partition with its newly available samples.
 * Return exactly the requested frames, including the first and last of a track. */
static void convolve(struct surround *s, bank *b, const float *input, float *out, unsigned block,
                     unsigned at, unsigned n) {
    unsigned bins = block / 4 + 1;
    if (!at) {
        for (unsigned i = 0; i < bins; ++i) {
            vector z = { 0 };
            pack(&s->past[i].l, z);
            pack(&s->past[i].r, z);
        }
        unsigned j = b->next;
        for (unsigned k = 1; k <= b->filled; ++k) {
            j = j ? j - 1 : b->count - 1;
            accumulate(s->past, s->past, b->history + j * bins, b->h + k * bins, bins);
        }
    }
    pair *p = b->history + b->next * bins;
    forward(s, input, p, 2 * block);
    accumulate(s->sum, s->past, p, b->h, bins);
    inverse(s, 2 * block);
    unsigned i = 0;
    if (!(at % 4)) {
        for (; i + 4 <= n; i += 4) {
            unsigned k = (at + i) / 4;
            vector v = add(unpack(&s->work[k]), unpack(&b->overlap[k]));
            interleave(out + 2 * i, v.re, -v.im);
        }
    }
    for (; i < n; ++i) {
        unsigned k = at + i;
        const group *x = &s->work[k / 4], *q = &b->overlap[k / 4];
        out[2 * i] = x->re[k % 4] + q->re[k % 4];
        out[2 * i + 1] = -x->im[k % 4] - q->im[k % 4];
    }
    if (at + n < block) return;
    for (unsigned k = 0; k < block / 4; ++k) pack(&b->overlap[k], unpack(&s->work[k + block / 4]));
    if (++b->next == b->count) b->next = 0;
    if (b->filled + 1 < b->count) ++b->filled;
}

/* The high-rate player often supplies only ten milliseconds at a time. Divide the
 * first 2048 taps into short partitions. Everything later can wait until the whole
 * input block is ready. The short and long partitions end together, so the two
 * transforms can also share the sum from past partitions. */
static void room(struct surround *s, const float *in, float *out, unsigned n) {
    unsigned at = s->have;
    if (!at && n < BLOCK) memset(s->input + 2 * n, 0, 8 * (BLOCK - n));
    clean(s->input + 2 * at, in, n);
    s->have = (at + n) % BLOCK;
    if (s->factor == 1) {
        convolve(s, &s->room, s->input, out, BLOCK, at, n);
        return;
    }
    for (unsigned i = 0; i < n;) {
        unsigned pos = (at + i) % EARLY, m = EARLY - pos;
        if (m > n - i) m = n - i;
        convolve(s, &s->early, s->input + 2 * (at + i - pos), out + 2 * i, EARLY, pos, m);
        i += m;
    }
    float *v = s->high->late + 2 * at;
    unsigned i = 0;
    for (; i + 4 <= 2 * n; i += 4) STORE(out + i, LOAD(out + i) + LOAD(v + i));
    for (; i < 2 * n; ++i) out[i] += v[i];
    if (!s->have) convolve(s, &s->room, s->input, s->high->late, BLOCK, 0, BLOCK);
}

/* Work from the outside in. Reuse each symmetric tap across 32 stereo frames.
 * The arrays have room for a partial last group, whose unused outputs are ignored. */
static void interpolate(const halfband *f, const float *restrict x, float *restrict y, unsigned n) {
    const float *end = x + 4 * f->k;
    for (unsigned i = 0; i < 2 * n; i += 2 * BATCH) {
        four sum[BATCH / 2] = { 0 };
        for (unsigned j = 0; j < f->k; ++j) {
            const float *a = x + i + 2 * j, *b = end + i - 2 * j - 2;
            four tap = LOAD(f->coeff[j]);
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
    interpolate(f, f->odd + 2, lo, n);
    for (unsigned i = 0; i < n; i += 2)
        STORE(lo + 2 * i, (LOAD(f->even + 2 * i) + LOAD(lo + 2 * i)) * 0.5f);
    memmove(f->odd, f->odd + 2 * n, 16 * k);
    memmove(f->even, f->even + 2 * n, 8 * k);
    return lo;
}

/* The even frame passes through the centre tap, the odd one is interpolated. */
static void expand_rate(halfband *restrict f, float *restrict x, unsigned n) {
    float *v = f->odd + 4 * f->k; /* reuse the space after the input history */
    interpolate(f, f->low + 2, v, n);
    for (unsigned i = 0; i < n; i += 2) {
        four even = LOAD(f->low + 2 * (i + f->k)), odd = LOAD(v + 2 * i);
        STORE(x + 4 * i, __builtin_shufflevector(even, odd, 0, 1, 4, 5));
        STORE(x + 4 * i + 4, __builtin_shufflevector(even, odd, 2, 3, 6, 7));
    }
    memmove(f->low, f->low + 2 * n, 16 * f->k);
}

static void high_reset(struct surround *s, int base) {
    high_rate *h = s->high;
    if (h->levels) memset(h, 0, sizeof *h); /* already clear at allocation */
    clear(&s->early);
    const float *filters[] = { base == 48000 ? half_96 : half_88, half_176, half_352 };
    const unsigned lengths[] = { base == 48000 ? sizeof half_96 : sizeof half_88, sizeof half_176,
                                 sizeof half_352 };
    h->delay = direct_frame(base);
    for (unsigned m = 1; m < s->factor; m *= 2) {
        unsigned i = h->levels++;
        halfband *f = &h->filter[i];
        f->k = lengths[i] / sizeof(float);
        /* Broadcast once, outside the audio loop. */
        for (unsigned j = 0; j < f->k; ++j) STORE(f->coeff[j], (four){ 0 } + filters[i][j]);
        /* Each filter delays by 2*k frames including the phase alignment. */
        h->delay = 2 * h->delay + 4 * f->k;
    }
}

/* One room sample returns factor frames. Keep up to factor-1 for the next call,
 * so an odd decoder read neither drops samples nor moves the filter phase. */
static void high_run(struct surround *s, const float *a, unsigned n) {
    high_rate *h = s->high;
    float *in = h->dry + 2 * h->delay;
    clean(in, a, n);
    if (n > h->pending) {
        unsigned count = (n - h->pending + s->factor - 1) / s->factor;
        /* End the first group at the next frame due. The dry delay holds the prefix. */
        float *p = in + 2 * (h->pending + 1) - 2 * s->factor;
        for (unsigned i = h->levels; i--;) p = reduce_rate(&h->filter[i], p, count << i);
        room(s, p, p, count);
        for (unsigned i = 0; i < h->levels; ++i) {
            halfband *next = &h->filter[i + 1];
            float *out = i + 1 == h->levels ? s->samples + 2 * h->pending : next->low + 4 * next->k;
            expand_rate(&h->filter[i], out, count << i);
        }
        h->pending += count * s->factor;
    }
    h->pending -= n;
}

static inline int above_limit(four l, four r) {
    words above = (l > 1.0f) | (r > 1.0f) | (l < -1.0f) | (r < -1.0f);
#ifdef __mips_msa
    typedef unsigned char bytes __attribute__((vector_size(16)));
    return __builtin_msa_bnz_v((bytes)above);
#else
    return above[0] | above[1] | above[2] | above[3];
#endif
}

/* Take the wet and dry signals from the same input. During the 20 ms switch the dry
 * path can be Crossfeed, but its output never goes through the room or vice versa. */
unsigned surround_run(stereo_dsp *d, float *a, unsigned frames, int level, stereo_output *out) {
    int on = level == FEED_SURROUND, fade = d->feed.rate / 50;
    struct surround *s = d->room;
    if (!s || !d->started) {
        if (!s) s = d->room = start(d->feed.rate);
        if (!s) {
            d->unavailable = 1;
            return 0;
        }
        /* A new track or seek starts with the selected effect. A live switch fades in. */
        clear(&s->room);
        s->have = 0;
        s->wet = d->started ? 0 : fade;
        /* Every echo would repeat the edge of a song cut in mid-wave as a tick. So the room's own
         * input fades in as well, over the first quarter of the switch. */
        s->soft = d->started ? fade / 4 : 0;
        if (s->factor > 1) high_reset(s, d->feed.rate / (int)s->factor);
    }
    high_rate *h = s->factor > 1 ? s->high : 0;
    /* Only a slide to or from Off can pass an existing input overload. Track
     * that slide across both effects, even if a switch reverses halfway. */
    float active = d->started ? d->feed.mix : 1;
    unsigned used = 0;
    while (frames) {
        /* Return the first fully dry frame to Crossfeed or Smart Width. */
        if (!on && s->wet <= 1) {
            if (!d->feed.on) active = 0;
            free(s);
            d->room = 0;
            break;
        }
        unsigned n = BLOCK - s->have;
        if (h) {
            n = n * s->factor + h->pending;
            if (n > HIGH_BLOCK) n = HIGH_BLOCK;
        }
        if (n > frames) n = frames;
        if (!on && n >= (unsigned)s->wet) n = s->wet - 1;
        const float *in = a;
        if (s->soft) {
            float *b = memcpy(s->work, a, 8 * n);
            for (unsigned i = 0; i < n && s->soft; ++i) {
                float gain = 1 - (float)s->soft-- / (fade / 4);
                b[2 * i] *= gain, b[2 * i + 1] *= gain;
            }
            in = b;
        }
        if (h)
            high_run(s, in, n);
        else
            room(s, in, s->samples, n);
        unsigned i = 0;
        if (on && s->wet == fade && !d->feed.peak && !d->feed.on && !out->dry) {
            for (; i + 4 <= n; i += 4, a += 8) {
                four u = LOAD(s->samples + 2 * i), v = LOAD(s->samples + 2 * i + 4);
                if (h) {
                    u += LOAD(h->dry + 2 * i);
                    v += LOAD(h->dry + 2 * i + 4);
                }
                if (above_limit(u, v)) break;
                STORE(a, u);
                STORE(a + 4, v);
            }
        }
        for (; i < n; ++i, a += 2) {
            float l = s->samples[2 * i], r = s->samples[2 * i + 1];
            if (h) {
                l += h->dry[2 * i];
                r += h->dry[2 * i + 1];
            }
            float x = __builtin_fabsf(a[0]), y = __builtin_fabsf(a[1]);
            float dry = x > y ? x : y;
            if (d->feed.on || (!on && level)) xfeed_run(&d->feed, a, 1, on ? 0 : level, 0);
            if (on && s->wet == fade) {
                a[0] = l, a[1] = r;
            } else {
                s->wet += on ? 1 : -1;
                float mix = (float)s->wet / fade;
                if (!__builtin_isfinite(a[0])) a[0] = 0;
                if (!__builtin_isfinite(a[1])) a[1] = 0;
                a[0] += (l - a[0]) * mix;
                a[1] += (r - a[1]) * mix;
            }
            int left = s->wet > d->feed.ramp ? s->wet : d->feed.ramp;
            if (active != !!level) active += (!!level - active) / (1 + (on ? fade - s->wet : left));
            stereo_limit(&d->feed, out, a, dry, 1 - active, level ? 0 : left);
        }
        frames -= n;
        used += n;
        if (h) {
            memmove(h->dry, h->dry + 2 * n, 8 * h->delay);
            if (h->pending) memmove(s->samples, s->samples + 2 * n, 8 * h->pending);
        }
    }
    d->feed.mix = active;
    return used;
}
