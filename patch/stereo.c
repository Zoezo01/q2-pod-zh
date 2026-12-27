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

/* The stereo stage in hciplayer, after EQ, Mono Audio and Swap L/R. */
#include "peq.h"

void stereo_reset(stereo_dsp *d, int rate) {
    *d = (stereo_dsp){ 0 };
    xfeed_reset(&d->feed, rate);
    if (!d->feed.rate) return;
    /* A 150 Hz high shelf at 150% width has its pole at 150 * 1.5^(1/4) Hz.
     * The small-angle approximation to tan(pi * Hz / rate) suffices even at 8 kHz. */
    d->shelf = 3.14159265f * 166 / rate;
    d->norm = 1 / (1 + d->shelf * (1.41421356f + d->shelf));
    d->follow = 40.0f / rate; /* 25 ms */
}

static void slide(stereo_ramp *r, int choice, float to, int frames) {
    r->choice = choice;
    r->to = to;
    r->left = r->mix == to ? 0 : frames;
    if (r->left)
        r->step = (to - r->mix) / frames;
    else
        r->mix = to;
}

static inline float advance(stereo_ramp *r) {
    /* Counting back from the target avoids accumulating roundoff in long slides. */
    if (r->left) {
        --r->left;
        r->mix = r->to - r->step * r->left;
    }
    return r->mix;
}

static inline void widen(float *a, float own, float mix) {
    float l = a[0], r = a[1];
    if (!__builtin_isfinite(l)) l = 0;
    if (!__builtin_isfinite(r)) r = 0;
    a[0] = own * l + mix * r;
    a[1] = own * r + mix * l;
}

/* Scale the side (L-R) relative to the centre (L+R). Above 100%, attenuate the centre.
 * The absolute weights sum to at most one. Slide both weights, since deriving the cut
 * from the mix as it changes sign would bring a hard-panned instrument to full volume. */
static void width_run(stereo_dsp *d, float *a, unsigned frames) {
    for (; frames && (d->width.left || d->cross.left); --frames, a += 2)
        widen(a, 1 - advance(&d->width), advance(&d->cross));
    if (!d->width.mix) return;
    float own = 1 - d->width.mix, mix = d->cross.mix;
    for (float *end = a + 2 * frames; a < end; a += 2) widen(a, own, mix);
}

static inline float sample(float x) {
    float v = __builtin_fabsf(x);
    return v > 1e-20f && v < 1e6f ? x : 0;
}

static inline float peak(float l, float r) {
    l = __builtin_fabsf(l);
    r = __builtin_fabsf(r);
    return l > r ? l : r;
}

/* Follow a hit at once, then let its peak fall slowly for 30 ms and quickly after that, so a
 * softer hit in a roll stands out too. A note above about 33 Hz reaches its peak again before
 * then, so it stays on the slow release. */
static inline float dynamics_lift(stereo_dsp *d, float top, float amount) {
    stereo_history *h = &d->history;
    if (top < 0.001f) top = 0.001f; /* don't lift a noise floor */
    if (top > 1) top = 1;
    int fast = !h->wait;
    if (!fast) --h->wait;

    /* Above half scale, cap both the rise needed and the fall between bass peaks.
     * A small attack can then stand out on a loud master without lifting every cycle. */
    float fall = 0.5f * (h->peak > 0.5f ? 0.5f : h->peak);
    h->peak -= (fast ? 4 * h->peak : fall) * d->follow;
    if (top > h->peak) {
        h->peak = top;
        /* ponytail: fixed 30 ms, misses hits under 40 ms apart, can lift notes under 33 Hz */
        h->wait = 3 * d->feed.rate / 100;
    }
    if (h->body < 0.001f) h->body = 0.001f;
    float edge = h->body + 0.25f * (h->body > 0.5f ? 0.5f : h->body);
    h->body += (h->peak - h->body) * (fast ? 2 * d->follow : d->follow);

    /* Keep the tightest headroom until the attack ends. A full-scale hit mustn't
     * lift its own decay. For a peak p the output is at most p * (2 - p) <= 1. */
    if (h->peak <= edge) {
        h->hit = h->wide = 0;
        return 0;
    }
    if (h->peak > h->hit) h->hit = h->peak;
    if (h->peak < 2 * edge) amount *= 2 * (h->peak - edge) / h->peak;
    return amount > 1 - h->hit ? 1 - h->hit : amount;
}

/* The extra side for a second-order shelf. Two trapezoidal integrators keep the
 * low corner accurate even at 384 kHz. At full width the numerator is
 * 1.5 s^2 + sqrt(3) s + 1 over s^2 + sqrt(2) s + 1. Blend in just the difference. */
static inline float extra_side(stereo_dsp *d, float side) {
    stereo_history *h = &d->history;
    float g = d->shelf;
    float high = (side - h->bass - (1.41421356f + g) * h->band) * d->norm;
    float band = h->band + g * high;
    h->band = sample(band + g * high);
    h->bass = sample(h->bass + 2 * g * band);
    return high + 0.63567449f * band; /* 2 * (sqrt(3) - sqrt(2)) */
}

static inline void smart_frame(stereo_dsp *d, float *a, float *dry) {
    stereo_history *h = &d->history;
    float amount = advance(&h->smart);
    if (!amount) {
        if (dry) *dry = peak(a[0], a[1]);
        h->bass = h->band = 0;
        return;
    }
    float l = sample(a[0]), r = sample(a[1]), side = 0.5f * (l - r);
    side = amount * extra_side(d, side);
    if (dry) {
        float top = peak(l, r);
        *dry = amount < 0.04f && top > 1 ? 1 + (top - 1) * (1 - 25 * amount) : 0;
    }
    a[0] = l + side, a[1] = r - side;
}

/* Spend only the part of the attack lift that widening hasn't supplied already.
 * Hold both peaks across zero crossings. Keep the full width even when the wider
 * peak alone exceeds the target, leaving overloads to the final linked limiter. */
static inline float shared_gain(stereo_history *h, float lift, float top) {
    /* Stored energy in the shelf can push a hit past its steady gain. Release
     * the measured excess over the remaining slide, including this frame. */
    if (!h->smart.choice && h->wide > h->hit) h->wide -= (h->wide - h->hit) / (h->smart.left + 1);
    if (top > h->wide) h->wide = top;
    if (h->wide <= h->hit) return 1 + lift;
    float target = h->hit * (1 + lift);
    return target > h->wide ? target / h->wide : 1;
}

/* Smart Width on its own, including the rest of a block after Dynamics slides off. */
static void smart_run(stereo_dsp *d, float *a, unsigned frames, float *dry) {
    stereo_history *h = &d->history;
    for (float *end = a + 2 * frames; a < end; a += 2) {
        /* Settled: keep the filter in registers. One range check on the result also catches a bad
         * sample before it reaches the state. The careful frame below handles that one. */
        if (!h->smart.left && h->smart.mix) {
            const float amount = h->smart.mix, g = d->shelf, norm = d->norm;
            float bass = h->bass, band = h->band;
            /* Stop every 128 frames, so sample() below drops a decaying tail before denormals. */
            float *stop = end - a > 2 * 128 ? a + 2 * 128 : end;
            for (; a < stop; a += 2) {
                float l = a[0], r = a[1];
                float high = (0.5f * (l - r) - bass - (1.41421356f + g) * band) * norm;
                float mid = band + g * high, side = amount * (high + 0.63567449f * mid);
                float left = l + side, right = r - side, top = peak(left, right);
                if (!(top < 1e6f)) break;
                band = mid + g * high, bass += 2 * g * mid;
                a[0] = left, a[1] = right;
            }
            h->bass = sample(bass), h->band = sample(band);
            if (a == end) break;
        }
        smart_frame(d, a, dry);
        if (dry) ++dry;
        if (!h->smart.mix) break;
    }
}

/* Detect a hit on the input. Plain width only cuts, so it can follow the lift.
 * Smart Width can add level, so apply the shared gain after widening instead. */
static void shape_run(stereo_dsp *d, float *a, unsigned frames, float *dry) {
    stereo_history *h = &d->history;
    for (; frames && ramp_on(&h->dynamics); --frames, a += 2) {
        float amount = advance(&h->dynamics);
        if (!amount) {
            h->peak = h->body = h->hit = h->wide = h->wait = 0;
            break;
        }
        a[0] = sample(a[0]);
        a[1] = sample(a[1]);
        float lift = dynamics_lift(d, peak(a[0], a[1]), amount);
        if (ramp_on(&h->smart)) {
            /* Both width modes run during a switch between them. */
            if (ramp_on(&d->width)) widen(a, 1 - advance(&d->width), advance(&d->cross));
            smart_frame(d, a, dry);
            if (dry) ++dry;
            if (lift) {
                float gain = shared_gain(h, lift, peak(a[0], a[1]));
                a[0] *= gain;
                a[1] *= gain;
            }
        } else {
            a[0] *= 1 + lift;
            a[1] *= 1 + lift;
            if (ramp_on(&d->width)) widen(a, 1 - advance(&d->width), advance(&d->cross));
        }
    }
    if (ramp_on(&d->width)) width_run(d, a, frames);
    if (ramp_on(&h->smart)) smart_run(d, a, frames, dry);
}

/* A slide from or to bypass can straddle a read. Only the final effect on
 * each frame applies the linked gain, after both paths of a switch have met. */
static void output(stereo_dsp *d, float *a, unsigned frames, int level, float *dry) {
    stereo_ramp *r = &d->history.smart;
    stereo_output out = { dry, r->choice, r->choice ? 0 : r->left, d->cut };
    shape_run(d, a, frames, dry);
    int room = level == FEED_SURROUND;
    unsigned n = 0;
    if (d->room || (room && !d->unavailable)) n = surround_run(d, a, frames, level, &out);
    if (n < frames && ((!room && level) || d->feed.on))
        n += xfeed_run(&d->feed, a + 2 * n, frames - n, room ? 0 : level, &out);
    for (a += 2 * n; n < frames; ++n, a += 2) {
        if (!out.smart && out.left <= 1) {
            d->feed.peak = 0;
            break;
        }
        stereo_limit(&d->feed, &out, a, 0, 1, out.left);
    }
    d->started = 1;
}

void stereo_run(stereo_dsp *d, float *a, unsigned frames, int setting) {
    int level = setting & ((1 << WIDTH_SHIFT) - 1), width = (setting >> WIDTH_SHIFT) & WIDTH_MASK;
    int dynamics = setting >> DYNAMICS_SHIFT;
    if (width > WIDTH_STEPS || level > FEED_SURROUND || (unsigned)dynamics >= DYNAMICS_LEVELS)
        width = level = dynamics = 0;
    int fade = d->started ? d->feed.rate / 50 : 0;
    stereo_history *h = &d->history;
    if (dynamics != h->dynamics.choice) {
        /* Turned on mid-song. From rest, what already plays would count as a hit and be lifted, so
         * let the envelopes fall to it from full scale. */
        if (fade && !ramp_on(&h->dynamics)) h->peak = h->body = 1;
        slide(&h->dynamics, dynamics, 0.2f * dynamics, fade);
    }

    int percent = width ? width_percent(width - 1) : 100;
    int smart = (setting & WIDTH_SMART) && percent > 100 ? width : 0;
    if (smart) width = 0;
    if (width != d->width.choice) {
        int w = width ? percent : 100;
        float mix = (100 - w) / (2.0f * (w > 100 ? w : 100));
        slide(&d->width, width, __builtin_fabsf(mix), fade);
        slide(&d->cross, width, mix, fade);
    }
    if (smart != h->smart.choice)
        slide(&h->smart, smart, smart ? (percent - 100) * 0.01f : 0, fade);
    int room = level == FEED_SURROUND;
    if (!room) d->unavailable = 0;
#ifdef __mips__
    if (room && !d->room && !d->unavailable) d->unavailable = !have_msa();
#endif
    if (!d->started) d->feed.peak = 0; /* seek, including when Crossfeed was off */
    /* Even 105% adds 0.05. Below 0.04, keep the original peaks for the part
     * of the slide that can still pass an overload through from the input. */
    while (frames && h->smart.left && (!smart || h->smart.mix < 0.04f)) {
        enum { BLOCK = 512 };
        float dry[BLOCK];
        unsigned n = h->smart.left;
        if (n > frames) n = frames;
        if (n > BLOCK) n = BLOCK;
        output(d, a, n, level, dry);
        a += 2 * n;
        frames -= n;
    }
    if (frames) output(d, a, frames, level, 0);
}
