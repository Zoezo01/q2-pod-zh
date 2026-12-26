/* The stereo stage in hciplayer, after EQ, Mono Audio and Swap L/R. */
#include "peq.h"

void stereo_reset(stereo_dsp *d, int rate) {
    *d = (stereo_dsp){ 0 };
    xfeed_reset(&d->feed, rate);
    if (!d->feed.rate) return;
    /* A bilinear one-pole, k / (1 + k) with k = tan(pi * Hz / rate).
     * At 150 Hz the small-angle approximation suffices even at 8 kHz. */
    const float pi = 3.14159265f;
    d->low = (pi * 150) / (rate + pi * 150);
    d->release = 1 - 20.0f / rate; /* 50 ms */
    d->follow = 40.0f / rate;      /* 25 ms */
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
    if (r->left) r->mix = --r->left ? r->mix + r->step : r->to;
    return r->mix;
}

static inline void widen(float *a, float mix) {
    float l = a[0], r = a[1], own = 1 - __builtin_fabsf(mix);
    if (!__builtin_isfinite(l)) l = 0;
    if (!__builtin_isfinite(r)) r = 0;
    a[0] = own * l + mix * r;
    a[1] = own * r + mix * l;
}

/* Scale the side (L-R) relative to the centre (L+R). Above 100%, attenuate the centre
 * instead of boosting the sides. The absolute weights sum to one, so a full-scale pair
 * can't overload the next stage. The wheel and preset changes slide over 20 ms. */
static void width_run(stereo_ramp *r, float *a, unsigned frames) {
    for (; frames && r->left; --frames, a += 2) widen(a, advance(r));
    if (!r->mix) return;
    float mix = r->mix;
    for (float *end = a + 2 * frames; a < end; a += 2) widen(a, mix);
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

/* Follow a hit at once. Once its body catches up the lift vanishes, even on a loud
 * sustained note. One gain for both ears, at most 20% or 40%, reached once the hit is
 * 2.5 times its body. Never lift by more than the room left below full scale: p * (2 - p)
 * can't pass 1, and a louder hit still comes out louder. */
static void dynamics_run(stereo_dsp *d, float *a, unsigned frames) {
    stereo_history *h = &d->history;
    for (float *end = a + 2 * frames; a < end; a += 2) {
        float l = sample(a[0]), r = sample(a[1]), top = peak(l, r);
        float amount = advance(&h->dynamics);
        if (!amount) {
            h->peak = h->body = 0;
            break;
        }
        if (top < 0.001f) top = 0.001f; /* don't lift a noise floor */
        h->peak *= d->release;
        if (top > h->peak) h->peak = top;
        h->body += (h->peak - h->body) * d->follow;
        if (h->body < 0.001f) h->body = 0.001f;
        float rise = h->peak - 1.25f * h->body;
        if (rise > 0 && h->peak < 1) {
            float room = 1 - h->peak, lift = 2 * rise / h->peak;
            lift = (amount < room ? amount : room) * (lift < 1 ? lift : 1);
            l *= 1 + lift;
            r *= 1 + lift;
        }
        a[0] = l;
        a[1] = r;
    }
}

static inline float lowpass(float x, float *z, float k) {
    float step = k * (x - *z), y = *z + step, next = *z + 2 * step;
    *z = __builtin_fabsf(next) > 1e-20f ? next : 0; /* no denormal tails */
    return y;
}

/* Filter only the extra side signal. Equal and opposite corrections preserve the
 * centre. One gain for both ears catches what no longer fits below full scale, as after
 * Crossfeed and Realistic Surround, so a loud song is widened as much as a quiet one. */
static void smart_run(stereo_dsp *d, float *a, unsigned frames) {
    stereo_history *h = &d->history;
    for (float *end = a + 2 * frames; a < end; a += 2) {
        float amount = advance(&h->smart);
        if (!amount) {
            h->bass = h->over = 0;
            break;
        }
        float l = sample(a[0]), r = sample(a[1]), side = 0.5f * (l - r);
        side = amount * (side - lowpass(side, &h->bass, d->low));
        l += side;
        r -= side;
        float gain = peak_gain(&h->over, peak(l, r), d->feed.release, 0);
        /* 105% adds 0.05. Below that it is switching on or off, so ease the cut with it. */
        if (amount < 0.04f) gain = 1 + (gain - 1) * (25 * amount);
        a[0] = l * gain;
        a[1] = r * gain;
    }
}

void stereo_run(stereo_dsp *d, float *a, unsigned frames, int setting) {
    int level = setting & ((1 << WIDTH_SHIFT) - 1), width = (setting >> WIDTH_SHIFT) & WIDTH_MASK;
    int dynamics = setting >> DYNAMICS_SHIFT;
    if (width > WIDTH_STEPS || level > FEED_SURROUND || (unsigned)dynamics >= DYNAMICS_LEVELS)
        width = level = dynamics = 0;
    int fade = d->started ? d->feed.rate / 50 : 0;
    stereo_history *h = &d->history;
    if (dynamics != h->dynamics.choice) slide(&h->dynamics, dynamics, 0.2f * dynamics, fade);
    if (ramp_on(&h->dynamics)) dynamics_run(d, a, frames);

    int percent = width ? width_percent(width - 1) : 100;
    int smart = (setting & WIDTH_SMART) && percent > 100 ? width : 0;
    if (smart) width = 0;
    if (width != d->width.choice) {
        int w = width ? percent : 100;
        slide(&d->width, width, (100 - w) / (2.0f * (w > 100 ? w : 100)), fade);
    }
    if (smart != h->smart.choice)
        slide(&h->smart, smart, smart ? (percent - 100) * 0.01f : 0, fade);
    if (ramp_on(&d->width)) width_run(&d->width, a, frames);
    int room = level == FEED_SURROUND;
    if (!room) d->unavailable = 0;
#ifdef __mips__
    if (room && !d->room && !d->unavailable) d->unavailable = !have_msa();
#endif
    if (d->room || (room && !d->unavailable))
        surround_run(d, a, frames, level);
    else if ((!room && level) || d->feed.on)
        xfeed_run(&d->feed, a, frames, room ? 0 : level);
    if (ramp_on(&h->smart)) smart_run(d, a, frames);
    d->started = 1;
}
