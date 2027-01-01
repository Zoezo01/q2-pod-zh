/* Crossfeed (docs/internals.md#crossfeed): each channel of a stereo block gets the other,
 * low-passed and attenuated, and its own highs boosted, the sum scaled back. That is Boris
 * Mikhaylov's bs2b (libbs2b 3.1.0, MIT): its one-pole designs, level arithmetic and three settings.
 * The float-block form is M1+ Music's patch/stereo.c (MIT, Copyright (c) 2026 Xin), which this
 * follows. The state is double here, the gain is folded into the coefficients, and transitions
 * take 20 ms when the level changes, so a change or Mono Audio's switch does not click. Off
 * is the identity (a0hi 1, the rest 0): a settled Off block is not touched.
 *
 * Built into hciplayer's payload with peq_player.c (tools/peq.py); demo writes the level, see
 * crossfade.c's crossfeed_sync.
 *
 * The design's and that form's notice:
 * Copyright (c) 2005 Boris Mikhaylov
 * Copyright (c) 2026 Xin; Copyright (c) 2026 m1plus-mod contributors
 *
 * Permission is hereby granted, free of charge, to any person obtaining a copy of this software
 * and associated documentation files (the "Software"), to deal in the Software without
 * restriction, including without limitation the rights to use, copy, modify, merge, publish,
 * distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the
 * Software is furnished to do so, subject to the following conditions:
 *
 * The above copyright notice and this permission notice shall be included in all copies or
 * substantial portions of the Software.
 *
 * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING
 * BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
 * NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM,
 * DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 * OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
 */
#include "peq.h"

#define XF_TWO_PI 6.283185307179586
#define XF_E 2.718281828459045
#define XF_RAMP_HZ 50 /* the slide is rate / 50 frames: 20 ms */
#define XF_BLOCK 1024 /* frames between flushes (a power of two) */
#define XF_FLUSH                                                                                   \
    1e-30 /* a state under this is zeroed: a decaying tail would reach denormals,                  \
             which MIPS FPUs trap on (peq.c's biquad, 1e-18 a sample there). */

/* bs2b's Fc_lo (Hz) and feed level (tenths of dB) per level: Low jmeier 650 / 9.5, Medium cmoy 700
 * / 6.0, High default 700 / 4.5. */
static const int fcut[4] = { 0, 650, 700, 700 }, feed[4] = { 0, 95, 60, 45 };

/* c: a0lo, b1lo, a0hi, a1hi, b1hi, with the output gain in a0lo, a0hi and a1hi (the low-pass and
 * the high boost are both scaled by it, and the sum is theirs). Level 0 is the identity. */
static void design(double *c, int level, int rate) {
    if (!level) {
        c[0] = 0, c[1] = 0, c[2] = 1, c[3] = 0, c[4] = 0;
        return;
    }
    double lvl = feed[level] / 10.0, GB_lo = lvl * -5.0 / 6.0 - 3.0, GB_hi = lvl / 6.0 - 3.0;
    double G_lo = pow(10, GB_lo / 20.0), G_hi = 1.0 - pow(10, GB_hi / 20.0);
    double Fc_hi = fcut[level] * pow(2.0, GB_lo / 12.0) * pow(G_hi, -0.50171665943996);
    double xl = pow(XF_E, -XF_TWO_PI * fcut[level] / rate);
    double xh = pow(XF_E, -XF_TWO_PI * Fc_hi / rate);
    double gain = 1.0 / (1.0 - G_hi + G_lo);
    c[0] = G_lo * (1.0 - xl) * gain, c[1] = xl;
    c[2] = (1.0 - G_hi * (1.0 - xh)) * gain, c[3] = -xh * gain, c[4] = xh;
}

/* Out of 8 to 384 kHz (or never reset) the filter is never run: rate 0. */
void xfeed_reset(xfeed_dsp *d, int rate) {
    memset(d, 0, sizeof *d);
    d->rate = rate >= 8000 && rate <= 384000 ? rate : 0;
    if (d->rate) d->release = 1 - 10.0f / rate;
    design(d->c, 0, rate);
    memcpy(d->to_c, d->c, sizeof d->c);
}

/* A state under XF_FLUSH, or not a number, goes to 0 (the comparisons are false for NaN). */
static void flush(xfeed_dsp *d) {
    for (int ch = 0; ch < 2; ++ch) {
        if (!(d->lo[ch] > XF_FLUSH || d->lo[ch] < -XF_FLUSH)) d->lo[ch] = 0;
        if (!(d->hi[ch] > XF_FLUSH || d->hi[ch] < -XF_FLUSH)) d->hi[ch] = 0;
    }
}

/* One stereo block at the level asked (want, 0 Off, 1 Low .. 3 High). Between active levels,
 * slide the coefficients. At Off, blend the filtered output with the input instead.
 * Sliding poles to zero would squeeze the bass change into the last few frames at high rates.
 * The slide to Off ends on the identity and drops the memory. Playback loop, from play()
 * in peq_player.c, after the EQ, Mono Audio and Swap L/R, before crossfade() (so a held tail is
 * not crossfed a second time). */
unsigned xfeed_run(xfeed_dsp *restrict d, float *restrict a, unsigned frames, int want,
                   stereo_output *restrict out) {
    if (!d->rate || !a) return 0;
    if (want < 0 || want > 3) want = 0;
    int length = d->rate / XF_RAMP_HZ;
    if (want != d->to) {
        d->to = want;
        if (want) design(d->to_c, want, d->rate);
        if (!d->on) memcpy(d->c, d->to_c, sizeof d->c);
        /* A fully wet room already starts us at zero gain. */
        if (out || d->on || d->mix != 1) {
            d->from = d->on ? d->mix : 0;
            memcpy(d->from_c, d->c, sizeof d->c);
            d->ramp = length;
        }
        d->on = 1;
    }
    if (!d->on) return 0; /* Off and settled: bit-exact */
    /* Without a Smart Width slide, only a peak above full scale or a
     * cut still releasing needs stereo_limit to advance its state. */
    int fixed = out && !out->dry && !out->left;
    for (unsigned i = 0; i < frames; ++i, a += 2) {
        if (!(i & (XF_BLOCK - 1))) flush(d);
        if (d->ramp) {
            if (--d->ramp) {
                float t = 1 - (float)d->ramp / length;
                float w = t * t * (3 - 2 * t);
                d->mix = d->from + (!!d->to - d->from) * w;
                if (d->to)
                    for (int k = 0; k < 5; ++k)
                        d->c[k] = d->from_c[k] + (d->to_c[k] - d->from_c[k]) * w;
            } else {
                if (!d->to) {
                    float over = d->peak;
                    xfeed_reset(d, d->rate);
                    if (!out || out->smart || out->left) d->peak = over;
                    return i; /* identity from this frame on */
                }
                memcpy(d->c, d->to_c, sizeof d->c);
                d->mix = 1;
            }
        }
        double l = a[0], r = a[1];
        if (!__builtin_isfinite(l)) l = 0;
        if (!__builtin_isfinite(r)) r = 0;
        double lo_l = d->c[0] * l + d->c[1] * d->lo[0], lo_r = d->c[0] * r + d->c[1] * d->lo[1];
        double hi_l = d->c[2] * l + d->c[3] * d->prev[0] + d->c[4] * d->hi[0];
        double hi_r = d->c[2] * r + d->c[3] * d->prev[1] + d->c[4] * d->hi[1];
        d->lo[0] = lo_l, d->lo[1] = lo_r, d->hi[0] = hi_l, d->hi[1] = hi_r;
        d->prev[0] = l, d->prev[1] = r;
        double left = hi_l + lo_r, right = hi_r + lo_l;
        if (d->mix != 1) {
            left = l + (left - l) * d->mix;
            right = r + (right - r) * d->mix;
        }
        /* A tail can fall below the smallest normal float between state flushes.
         * Drop it while still in double precision, before the conversion traps. */
        a[0] = (float)(__builtin_fabs(left) < 0x1p-126 ? 0 : left);
        a[1] = (float)(__builtin_fabs(right) < 0x1p-126 ? 0 : right);
        if (!out) continue; /* the room limits its mix */
        if (fixed && !d->peak && __builtin_fabsf(a[0]) <= 1 && __builtin_fabsf(a[1]) <= 1) continue;
        float dry = 0;
        if (d->ramp)
            dry = __builtin_fabs(l) > __builtin_fabs(r) ? __builtin_fabs(l) : __builtin_fabs(r);
        stereo_limit(d, out, a, dry, 1 - d->mix, d->to ? 0 : d->ramp + 1, 1, 0);
    }
    return frames;
}
