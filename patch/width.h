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

/* Modified for shared analysis, dithered pauses, the Smart Width taper and room timing. */
#ifndef Q2_WIDTH_H
#define Q2_WIDTH_H

static inline float unit(float x) { return x > 0 ? (x < 1 ? x : 1) : 0; }

/* Keep the power detectors clear of subnormals on the MIPS FPU.
 * The room filters its input separately before windowing. */
static const float spatial_floor = 1e-15f;
static inline float analysis_sample(float v) { return __builtin_fabsf(v) < spatial_floor ? 0 : v; }
static inline float smooth_level(float y) {
    y = unit(y);
    return y * y * (3 - 2 * y);
}

/* Follow input power and its peak with the same 200 ms decay. Using both
 * channels together keeps the ratio independent of gain and pan. */
static inline void dynamics_measure(dynamics_meter *m, const float *a, unsigned n, float decay) {
    float sum = 0, top = 0;
    for (unsigned i = 0; i < n; ++i) {
        float l = analysis_sample(a[2 * i]), r = analysis_sample(a[2 * i + 1]);
        float p = l * l + r * r;
        sum += p;
        if (p > top) top = p;
    }
    float p = sum / n, short_step = 14 * decay;
    if (n > 1) {
        /* Match the 14 and 200 ms detectors to the sample path. At
         * one update per hop, x alone overstates 1 - exp(-x). */
        short_step /= 1 + short_step * (.5f + short_step / 12);
        decay /= 1 + .5f * decay;
    }
    /* Fade the old powers together before adding the new input.
     * As fast as 12.5 ms, then ease back over at most 100 ms. */
    if (m->drop > 0) {
        float x = 16 * decay * m->drop;
        float keep = 1 - x * (1 - .5f * x);
        m->mean *= keep;
        m->peak *= keep;
        m->recent *= keep;
        if (m->recent < 1e-24f) m->recent = 0; /* avoid subnormals on long fades */
        m->drop = unit(m->drop - 2 * decay);
    }
    m->mean += decay * (p - m->mean);
    m->peak += decay * (p - m->peak);
    m->recent += short_step * (p - m->recent);
    /* Below one eighth of the average, retire more history as the
     * gap deepens. A hop boundary mustn't decide the whole lift. */
    if (m->recent < .125f * m->mean) {
        float depth = 1 - 8 * m->recent / m->mean;
        if (depth > m->drop) m->drop = depth;
    }
    if (m->peak < top) m->peak = top;
    if (m->peak < 1e-18f) *m = (dynamics_meter){ 0 };
}

/* Scale the lift alone. Ease from Low at an 8 dB crest to one quarter
 * of Low at 16 dB. The ratio is squared, so no logarithm is needed. */
static inline float dynamics_auto(const dynamics_meter *m) {
    float ratio = m->mean / (m->peak + 1e-20f);
    return .05f + .15f * smooth_level((ratio - .025f) / .135f);
}

/* Mean power per channel at -93 dBFS, just above 16-bit dither.
 * Scale by the weight of the time or frequency sum. */
static const float quiet_power = 5e-10f;

/* Measure the whole mix above the bass. (L-R)^2 / (L^2+R^2) is zero
 * for mono, .40 for a side half as loud as the centre, one for equal
 * mid and side power. Normalise each hop first so a loud passage can't
 * set the width of a quiet one that follows. Start Auto at half scale.
 * A dithered pause must leave the next entrance at that same setting. */
static inline void width_measure(width_meter *m, float difference, float total, float weight,
                                 float fast, float slow) {
    if (!(total > quiet_power * weight)) {
        *m = (width_meter){ 0 };
        return;
    }
    /* Keep even a long mono passage clear of subnormals. */
    float share = difference > 1e-7f * total ? difference / total : 1e-7f;
    if (!m->share) m->share = share, m->average = .40f;
    m->share += fast * (share - m->share);
    m->average += slow * (share - m->average);
}

/* Ease off near mono and before the sides reach the centre's level.
 * Auto uses the slower average to choose a fraction of the room's limit.
 * The faster check applies to both choices, before per-band protection. */
static inline float width_scale(const width_meter *m, int automatic, float taper) {
    float scale = smooth_level((m->share - .04f) / .06f) * smooth_level((.80f - m->share) / taper);
    if (automatic)
        scale *=
            smooth_level((m->average - .04f) / .16f) * smooth_level((.60f - m->average) / .40f);
    /* Don't carry vanishing products of the two curves into the FFT. */
    return scale > 1e-6f ? scale : 0;
}

/* One coherent source in a diffuse stereo bed. Normalise by total power
 * before squaring. A single pan has rank one, even at the left or right
 * edge. An already wide recording has little common signal left. */
typedef struct {
    float common, rank, detail;
    float side, pan, phase;
} width_image;

static inline width_image width_analyse(float ll, float rr, float re, float im) {
    float scale = 1 / (ll + rr + 1e-15f);
    float a = analysis_sample(2 * re * scale);
    float b = analysis_sample((ll - rr) * scale);
    float c = analysis_sample(2 * im * scale);
    float r = unit(__builtin_sqrtf(a * a + b * b + c * c));
    float detail = smooth_level((.96f - r) / .38f) * smooth_level((a - .08f) / .40f);
    /* The source estimate stays defined for equal independent inputs. */
    float k = 1 / (1 + r);
    return (width_image){ a, r, detail, (r - a) * k, b * k, c * k };
}

#endif
