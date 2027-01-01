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

/* Modified for adaptive width, peak holds, Dynamics outside DSE, room fallback
 * gain including mono, the inlined width matrix and separate dry processing on room changes.
 * Preserve a running room's plain width slide through neutral.
 * The stereo stage in hciplayer, after EQ, Mono Audio and Swap L/R. */
#include "peq.h"
#include "width.h"

void stereo_reset(stereo_dsp *d, int rate) {
    *d = (stereo_dsp){ 0 };
    xfeed_reset(&d->feed, rate);
    if (!d->feed.rate) return;
    /* A 150 Hz high shelf at 150% width has its pole at 150 * 1.5^(1/4) Hz.
     * The small-angle approximation to tan(pi * Hz / rate) suffices even at 8 kHz. */
    d->shelf = 3.14159265f * 166 / rate;
    d->norm = 1 / (1 + d->shelf * (1.41421356f + d->shelf));
    d->detector = 3.14159265f * 240 / rate;
    d->detector_norm = 1 / (1 + d->detector * (1.41421356f + d->detector));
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

static inline float peak(float l, float r) {
    l = __builtin_fabsf(l);
    r = __builtin_fabsf(r);
    return l > r ? l : r;
}

/* Give up only the extra gain a peak cannot fit. Recover over 100 ms,
 * linked across both ears. During a switch the matrix can run a block
 * ahead of Smart Width. Keep their peak holds on their own timelines. */
static inline float headroom(stereo_dsp *d, int smart, float top, float extra) {
    float held = d->history.reserve[smart], need = 0;
    float volume = 1 - d->cut;
    if (extra > 0 && (top + extra) * volume > 1) {
        float room = 1 - top * volume;
        need = room > 0 ? 1 - room / (extra * volume) : 1;
    }
    if (!held && !need) return 1;
    if (!held) d->history.peaks[smart] = (peak_window){ 0 };
    need = window_peak(&d->history.peaks[smart], need, d->feed.rate / 40, 1);
    held *= d->feed.release;
    if (need > held) held = need;
    d->history.reserve[smart] = held > 1e-6f ? held : 0;
    return 1 - held;
}

static inline __attribute__((always_inline)) void widen(stereo_dsp *d, float *a, float own,
                                                        float mix) {
    float l = a[0], r = a[1];
    if (!__builtin_isfinite(l)) l = 0;
    if (!__builtin_isfinite(r)) r = 0;
    a[0] = own * l + mix * r;
    a[1] = own * r + mix * l;
    /* Measure after the matrix. A loud centre or hard pan can still fit
     * the full makeup gain. Only a peak that needs it should hold it back. */
    if (mix < 0) {
        float top = peak(a[0], a[1]);
        float extra = -mix * headroom(d, 0, top, -mix * top);
        a[0] += a[0] * extra;
        a[1] += a[1] * extra;
    }
}

void width_run(stereo_dsp *d, float *a, unsigned frames) {
    for (; frames && (d->width.left || d->cross.left); --frames, a += 2)
        widen(d, a, 1 - advance(&d->width), advance(&d->cross));
    if (!d->width.mix) return;
    float own = 1 - d->width.mix, mix = d->cross.mix;
    for (float *end = a + 2 * frames; a < end; a += 2) widen(d, a, own, mix);
}

static inline float sample(float x) {
    float v = __builtin_fabsf(x);
    return v > 1e-20f && v < 1e6f ? x : 0;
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
    /* Keep Auto live through a slide. The next hit can have a very
     * different crest from the last one, even while turning Auto off. */
    if (h->auto_lift) amount += h->auto_lift * dynamics_auto(&h->crest);
    if (h->peak > h->hit) h->hit = h->peak;
    if (h->peak < 2 * edge) amount *= 2 * (h->peak - edge) / h->peak;
    return amount > 1 - h->hit ? 1 - h->hit : amount;
}

/* Two trapezoidal integrators keep the low corner accurate even at
 * 384 kHz. The detectors take just the high pass. The shelf adds some
 * band pass to give 1.5 s^2 + sqrt(3) s + 1 over s^2 + sqrt(2) s + 1. */
static inline float upper(stereo_filter *h, float in, float g, float norm, float mix) {
    float high = (in - h->bass - (1.41421356f + g) * h->band) * norm;
    float band = h->band + g * high;
    h->band = band + g * high;
    h->bass += 2 * g * band;
    h->band = sample(h->band), h->bass = sample(h->bass);
    return high + mix * band;
}

static inline void clear_image(stereo_history *h) {
    h->mid = h->side = (stereo_filter){ 0 };
    h->meter = (width_meter){ 0 };
    h->mid_power = h->side_power = 0;
    h->ll = h->rr = h->lr = 0;
    h->spread = h->want_spread = h->gap = 0;
    h->auto_spread = h->auto_want = 0;
    h->edge = h->want_edge = 0;
    h->measured = 0;
}

/* Use the room detector on one broadband signal every 5 ms without FFT delay.
 * Apply only its side weight here. A pan in one band must not pull the
 * whole centre to one side. Ease changes over 25 ms. */
static inline float ambience(stereo_dsp *d, float l, float r) {
    stereo_history *h = &d->history;
    float x = analysis_sample(l), y = analysis_sample(r);
    unsigned window = d->feed.rate / 200, quarter = window / 4;
    /* Decaying all three sums together preserves their ratios. After a full
     * window of silence start the next sound from rest. Allow one 16-bit
     * step of dither in the detector. Let the shelf ring out. */
    if (peak(l, r) > 1.f / 32768) {
        if (h->silent > quarter && h->silent < window) {
            /* Leave short zero crossings alone. Ease the old image out
             * before the full reset, including a partly measured hop. */
            float keep = smooth_level((float)(window - h->silent) / (window - quarter));
            h->spread *= keep;
            h->want_spread = sample(h->want_spread * keep);
            h->auto_spread *= keep;
            h->auto_want = sample(h->auto_want * keep);
            h->edge *= keep;
            h->want_edge = sample(h->want_edge * keep);
            h->ll = analysis_sample(h->ll * keep);
            h->rr = analysis_sample(h->rr * keep);
            h->lr = analysis_sample(h->lr * keep);
            h->mid_power = analysis_sample(h->mid_power * keep);
            h->side_power = analysis_sample(h->side_power * keep);
            h->mid.bass *= keep, h->mid.band *= keep;
            h->side.bass *= keep, h->side.band *= keep;
            h->measured = (unsigned short)(h->measured * keep);
            h->gap = 1 - (1 - h->gap) * keep;
        }
        h->silent = 0;
    } else {
        if (h->silent < window && ++h->silent == window) clear_image(h);
        if (h->silent > quarter) return 0;
    }
    h->ll += x * x;
    h->rr += y * y;
    h->lr += x * y;
    /* A centred kick can hide an already wide backing from the broadband
     * detector. As in the rooms, leave deep bass out of the width check. */
    float m = analysis_sample(upper(&h->mid, x + y, d->detector, d->detector_norm, 0));
    float s = analysis_sample(upper(&h->side, x - y, d->detector, d->detector_norm, 0));
    h->mid_power += m * m;
    h->side_power += s * s;
    if (++h->measured >= window) {
        width_image image = width_analyse(h->ll, h->rr, h->lr, 0);
        float total = .5f * (h->mid_power + h->side_power);
        width_measure(&h->meter, h->side_power, total, 2 * window, .10f, 1.f / 128);
        if (h->gap) {
            /* Interpolate with the same estimate a fresh entrance gets. */
            width_meter fresh = { 0 };
            width_measure(&fresh, h->side_power, total, 2 * window, .10f, 1.f / 128);
            h->meter.share += h->gap * (fresh.share - h->meter.share);
            h->meter.average += h->gap * (fresh.average - h->meter.average);
            h->gap = 0;
        }
        h->mid_power = h->side_power = 0;
        /* Hold the last target while sliding out. Otherwise leaving Auto
         * could briefly restore the full amount before the fade ends. */
        if (h->smart.choice) {
            float detail = image.detail * (1 - image.side);
            h->want_spread = detail * width_scale(&h->meter, 0, .20f);
            h->auto_want = detail * width_scale(&h->meter, 1, .20f);
            /* Leave side/mid = 1/2 (common = .60) unchanged.
             * Ease off before the wide-image guard would pull an
             * outward pan back towards the centre. */
            float room = unit(image.common - .25f);
            h->want_edge = room * (1 + 1.25f * room);
        }
        h->ll = analysis_sample(.75f * h->ll);
        h->rr = analysis_sample(.75f * h->rr);
        h->lr = analysis_sample(.75f * h->lr);
        h->measured = 0;
    }
    h->spread = sample(h->spread + d->follow * (h->want_spread - h->spread));
    h->auto_spread = sample(h->auto_spread + d->follow * (h->auto_want - h->auto_spread));
    /* Both modes follow the music. During a slide, blend the actual
     * widths so the new ceiling never multiplies the old setting. */
    float width = h->spread * (1 - h->auto_width) + h->auto_spread * h->auto_width;
    /* Follow the ceiling independently of the slider so moving it
     * cannot briefly apply a larger gain to the old setting. */
    h->edge = sample(h->edge + d->follow * (h->want_edge - h->edge));
    float ceiling = h->edge * h->edge_mix;
    if (width * h->smart.mix > ceiling) width = ceiling / h->smart.mix;
    /* The side and the closing width can both be near zero. */
    return .5f * analysis_sample(l - r) * width;
}

static inline void smart_frame(stereo_dsp *d, float *a, float *dry) {
    stereo_history *h = &d->history;
    unsigned left = h->smart.left;
    float before = h->smart.mix, amount = advance(&h->smart);
    int automatic = h->smart.choice == WIDTH_AUTO;
    /* Fade the edge limit with the effect, even if the slide reverses. */
    float on = h->smart.choice != 0;
    h->edge_mix = left > 1 ? h->edge_mix + (on - h->edge_mix) / left : on;
    /* Weight Auto by its share of the actual width. Fading to Off
     * keeps that share fixed, even when the old gain is exactly zero. */
    if (left <= 1 || !before)
        h->auto_width = automatic;
    else if (h->smart.choice)
        h->auto_width += (automatic - h->auto_width) * (h->smart.to / (left * amount));
    if (!amount) {
        if (dry) *dry = peak(a[0], a[1]);
        h->shelf = (stereo_filter){ 0 };
        h->silent = 0;
        clear_image(h);
        return;
    }
    float l = sample(a[0]), r = sample(a[1]);
    float top = peak(l, r);
    float side = ambience(d, l, r);
    /* 2 * (sqrt(3) - sqrt(2)) */
    float extra = amount * upper(&h->shelf, side, d->shelf, d->norm, .63567449f);
    extra *= headroom(d, 1, top, __builtin_fabsf(extra));
    if (dry) { *dry = amount < 0.04f && top > 1 ? 1 + (top - 1) * (1 - 25 * amount) : 0; }
    a[0] = l + extra, a[1] = r - extra;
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

/* Detect a hit on the input. Plain width budgets for the lifted peak.
 * Smart Width and Dynamics share the lift after widening. */
void stereo_shape(stereo_dsp *restrict d, float *restrict a, unsigned frames,
                  const stereo_output *out) {
    float *dry = out->dry;
    stereo_history *h = &d->history;
    for (; frames && (ramp_on(&h->dynamics) || ramp_on(&h->smart)); --frames, a += 2) {
        float lift = 0;
        if (ramp_on(&h->dynamics)) {
            stereo_ramp *r = &h->dynamics;
            int automatic = r->choice == DYNAMICS_AUTO;
            if (r->left && (automatic || h->auto_lift))
                h->auto_lift += (automatic - h->auto_lift) / r->left;
            float amount = advance(r);
            if (h->auto_lift || amount) {
                a[0] = sample(a[0]);
                a[1] = sample(a[1]);
                if (h->auto_lift) dynamics_measure(&h->crest, a, 1, .125f * d->follow);
                lift = dynamics_lift(d, peak(a[0], a[1]), amount);
            } else
                h->peak = h->body = h->hit = h->wide = h->wait = 0;
        }
        int smart = ramp_on(&h->smart);
        if (lift && !smart) {
            a[0] *= 1 + lift;
            a[1] *= 1 + lift;
        }
        if (!d->shared_width && ramp_on(&d->width))
            widen(d, a, 1 - advance(&d->width), advance(&d->cross));
        if (smart) {
            smart_frame(d, a, dry);
            if (dry) ++dry;
            if (lift) {
                float gain = shared_gain(h, lift, peak(a[0], a[1]));
                a[0] *= gain;
                a[1] *= gain;
            }
        }
    }
    if (!d->shared_width && ramp_on(&d->width)) width_run(d, a, frames);
    if (d->cross.mix >= 0) h->reserve[0] = 0;
    if (!ramp_on(&h->smart)) h->reserve[1] = 0;
}

/* Fade out the old room in 10 ms. Give the incoming room 80 ms to build its reflections
 * on the way back up. Both ends have zero slope. Off takes the short way
 * back from the current gain, even if the switch was interrupted. */
static void room_dip(stereo_dsp *d, float *a, unsigned frames, int room) {
    if (!room) d->hold = 0;
    int fade = 4 * (d->feed.rate / 50), release = room ? 1 : 4;
    float scale = 1.f / fade;
    for (; frames && (d->hold || d->dip); --frames, a += 2) {
        if (d->hold) {
            --d->hold;
            d->dip += 8;
            if (d->dip > fade) d->dip = fade;
        } else
            d->dip = d->dip > release ? d->dip - release : 0;
        float x = 1 - d->dip * scale;
        float gain = x * x * x * (4 - 3 * x);
        a[0] *= gain;
        a[1] *= gain;
    }
}

/* A slide from or to bypass can straddle a read. Only the final effect on
 * each frame applies the linked gain, after both paths of a switch have met. */
static void output(stereo_dsp *d, float *a, unsigned frames, int level, float *dry) {
    float *start = a;
    stereo_ramp *r = &d->history.smart;
    stereo_output out = { dry, r->choice, r->choice ? 0 : r->left, d->cut };
    int room = level == FEED_SURROUND;
    unsigned n = 0;
    if (d->room) n = surround_run(d, a, frames, level, &out);
    if (n < frames) stereo_shape(d, a + 2 * n, frames - n, &out);
    /* Keep the gain slide out of the Dynamics detector and the room input. */
    for (unsigned i = n; i < frames && ramp_on(&d->fallback); ++i) {
        float gain = 1 - advance(&d->fallback);
        a[2 * i] *= gain;
        a[2 * i + 1] *= gain;
    }
    /* Crossfeed plays on until the loader has the room. surround_run then blends the two. */
    if (room) level = d->room || d->unavailable || d->load_failed ? 0 : d->feed.to;
    if (n < frames && (level || d->feed.on))
        n += xfeed_run(&d->feed, a + 2 * n, frames - n, level, &out);
    for (a += 2 * n; n < frames; ++n, a += 2) {
        if (!out.smart && out.left <= 1) {
            d->feed.peak = 0;
            break;
        }
        stereo_limit(&d->feed, &out, a, 0, 1, out.left, 1, 0);
    }
    if (d->hold || d->dip) room_dip(d, start, frames, room);
    d->started = 1;
}

/* Match the rooms' typical level (-8 dB, -6 dB with Presets Off). */
static void fallback_level(stereo_dsp *d, int room, unsigned id) {
    float gain = id == ROOM_DIRECT ? .5012f : .39810717f;
    float cut = room ? 1 - gain : 0;
    if (!d->started || cut != d->fallback.to)
        slide(&d->fallback, room, cut, d->started ? d->feed.rate / 50 : 0);
}

void mono_run(stereo_dsp *d, float *a, unsigned frames, int setting) {
    unsigned id = room_id(setting);
    int room = (setting & ((1 << WIDTH_SHIFT) - 1)) == FEED_SURROUND;
    fallback_level(d, room && id < ROOM_LIMIT, id);
    for (unsigned i = 0; i < frames && ramp_on(&d->fallback); ++i)
        a[i] *= 1 - advance(&d->fallback);
    d->started = 1;
}

void stereo_run(stereo_dsp *d, float *a, unsigned frames, int setting) {
    unsigned id = room_id(setting);
    if (id >= ROOM_LIMIT || (id && (setting & ((1 << WIDTH_SHIFT) - 1)) != FEED_SURROUND))
        setting = 0;
    d->selection = room_id(setting);
    d->contrast = ((unsigned)setting >> CONTRAST_SHIFT) & CONTRAST_MASK;
    int bias = bias_points((unsigned)setting >> BIAS_SHIFT);
    setting &= (1 << ROOM_SHIFT) - 1;
    int level = setting & ((1 << WIDTH_SHIFT) - 1), width = (setting >> WIDTH_SHIFT) & WIDTH_MASK;
    int dynamics = setting >> DYNAMICS_SHIFT;
    if ((width > WIDTH_STEPS && !(width == WIDTH_AUTO && (setting & WIDTH_SMART))) ||
        level > FEED_SURROUND || (unsigned)dynamics >= DYNAMICS_LEVELS)
        width = level = dynamics = 0;
    int fade = d->started ? d->feed.rate / 50 : 0;
    stereo_history *h = &d->history;
    /* At half scale a point of bias moves the reference by one percentage point. */
    int percent = width == WIDTH_AUTO ? 130 + 2 * bias : width ? width_percent(width - 1) : 100;
    int smart = (setting & WIDTH_SMART) && percent > 100 ? width : 0;
    if (smart) width = 0;
    int room = level == FEED_SURROUND;
    if (!d->started) d->hold = d->dip = 0;
    if (!room && d->request) room_cancel(d);
    float extra = smart ? (percent - 100) * .01f : 0;
    /* Both rooms measure coherence and attacks before routing each band.
     * Let any previous controls slide out instead of applying them twice. */
    int controls = frames && (d->room || (room && !d->unavailable))
                       ? room_controls(d, room, extra, smart == WIDTH_AUTO, dynamics)
                       : 0;
    if (!room || d->room) d->load_failed = 0;
    /* During recovery surround_run keeps the cut until the room is audible. */
    if (d->unavailable || d->load_failed || ramp_on(&d->fallback)) fallback_level(d, room, id);
    if (room && d->request && d->started) {
        /* A new room's defaults must not lift the old signal during a slow read. */
        width = d->width.choice;
        smart = h->smart.choice;
        extra = h->smart.to;
        dynamics = h->dynamics.choice;
    } else if (controls) {
        smart = dynamics = 0;
        extra = 0;
    }
    if (dynamics != h->dynamics.choice) {
        /* Turned on mid-song. From rest, what already plays would count as a hit and be lifted, so
         * let the envelopes fall to it from full scale. */
        if (fade && !ramp_on(&h->dynamics)) h->peak = h->body = 1;
        int automatic = dynamics == DYNAMICS_AUTO;
        if (automatic && !h->auto_lift) h->crest = (dynamics_meter){ 0 };
        slide(&h->dynamics, dynamics, automatic ? 0 : .2f * dynamics, fade);
        /* Auto and Off both have zero fixed gain. They still need the
         * timer to slide Auto's share of the live gain. */
        if (!fade)
            h->auto_lift = automatic;
        else if (!h->dynamics.left && h->auto_lift != automatic) {
            h->dynamics.left = fade;
            h->dynamics.step = 0;
        }
    }

    /* A seek can interrupt a slide even when its target stays the same. */
    if (!d->started || width != d->width.choice) {
        int w = width ? percent : 100;
        float mix = (100 - w) / (2.0f * (w > 100 ? w : 100));
        slide(&d->width, width, __builtin_fabsf(mix), fade);
        slide(&d->cross, width, mix, fade);
    }
    /* Auto targets are .02 apart. Compare within half a step so extra precision
     * in an x87 register cannot restart the same 20 ms slide on every block. */
    if (smart != h->smart.choice || __builtin_fabsf(extra - h->smart.to) > .01f) {
        slide(&h->smart, smart, extra, fade);
        /* Manual and Auto can have the same nominal ceiling. */
        if (!h->smart.left && h->auto_width != (smart == WIDTH_AUTO)) {
            h->smart.left = fade;
            h->smart.step = 0;
        }
    }
    if (!d->started) d->feed.peak = h->reserve[0] = h->reserve[1] = 0; /* seek */
    /* Even 105% adds 0.05. Below 0.04, keep the original peaks for the part
     * of the slide that can still pass an overload through from the input. */
    while (frames && h->smart.left && (!smart || h->smart.mix < 0.04f)) {
        enum { BLOCK = 512 };
        float dry[BLOCK];
        unsigned n = h->smart.left;
        if (n > frames) n = frames;
        if (n > BLOCK) n = BLOCK;
        memset(dry, 0, sizeof *dry * n);
        output(d, a, n, level, dry);
        a += 2 * n;
        frames -= n;
    }
    if (frames) output(d, a, frames, level, 0);
}
