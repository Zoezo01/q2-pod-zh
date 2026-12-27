/* Night Listening (docs/internals.md#night-listening): quiet passages are lifted towards the loud
 * ones, which stay as they are but for their first moment, so a solo is heard at a volume where the
 * orchestra doesn't wake the house. Nothing is turned down, so what can't be filtered (DSD, a
 * station, a source app) is never suddenly louder than a song that was.
 *
 * Under NL_KNEE the lift is 2:1 (half of what is missing), up to the level's most. One gain goes to
 * every channel, so the stereo image stays. It is worked out once a step, about 1.4 ms, and slides
 * between steps. No sample is lifted past NL_LOUD: in the step a hit lands in, while the gain still
 * slides down, each frame is limited to it, and from the next on the gain is under the peak's.
 *
 * Built into hciplayer's payload with peq_player.c (tools/peq.py), whose play() runs it; demo
 * writes the level, see crossfade.c's night_listening_sync. */
#include "peq.h"

#define NL_KNEE 0.01     /* -20 dBFS as mean square: what is louder is left alone */
#define NL_QUIET 3.16e-7 /* -65 dBFS: under it the lift holds; a fade's end and hiss don't rise */
#define NL_HEAR_S 0.05   /* the level is heard over this long, or bass would ripple the gain */
#define NL_ONSET_S 0.01  /* but a louder passage this fast */
#define NL_DOWN_S 0.01   /* the lift goes */
#define NL_UP_S 1.5      /* and comes back */
#define NL_PEAK_S 0.2    /* what one sharp peak took comes back */
#define NL_OFF_S 0.05    /* a lower level, or Off */
#define NL_LOUD 0.31623f /* -10 dBFS: no peak is lifted past it, nor one over it at all */

/* The most each level lifts: Off, Low 6 dB, High 12 dB. */
static const float most[NL_LEVELS] = { 1, 1.99526f, 3.98107f };

/* The lift for a mean square. */
static double lift_for(double heard, int level) {
    if (!level || heard >= NL_KNEE) return 1;
    double lift = pow(heard / NL_KNEE, -0.25); /* a fourth root of a power: 2:1 */
    return lift > most[level] ? most[level] : lift;
}

/* One step's level into d, m frames of a; returns its peak. A sample that isn't a number, or is
 * past any sound, goes to 0. */
static float listen(night_dsp *d, float *a, unsigned m, int nch, int level, double part) {
    float peak = 0;
    double sum = 0;
    for (float *end = a + m * nch; a < end; ++a) {
        float x = __builtin_fabsf(*a);
        if (!(x < 1e6f)) x = *a = 0;
        if (x > peak) peak = x;
        sum += (double)x * x; /* a float's would be a denormal in an EQ's tail: a MIPS FPU trap */
    }
    /* two channels' worth, so a surround file's silent ones don't make it quieter */
    double now = sum / (m * (nch > 1 ? 2 : 1));
    double t = part / (now > d->heard ? NL_ONSET_S : NL_HEAR_S);
    d->heard += (now - d->heard) * (t / (1 + t));
    if (d->heard < 1e-12) d->heard = 1e-12;
    double want = lift_for(d->heard, level);
    if (want < d->lift)
        t = part / (d->lift > most[level] ? NL_OFF_S : NL_DOWN_S);
    else
        t = d->heard > NL_QUIET ? part / NL_UP_S : 0;
    d->lift += (want - d->lift) * (t / (1 + t));
    float cap = most[NL_LEVELS - 1];
    if (peak * cap > NL_LOUD) cap = peak < NL_LOUD ? NL_LOUD / peak : 1;
    t = part / NL_PEAK_S;
    d->room += (most[NL_LEVELS - 1] - d->room) * (t / (1 + t));
    if (d->room > cap) d->room = cap;
    return peak;
}

/* One block at the level asked (0 Off, 1 Low, 2 High), from play() in peq_player.c. */
void night_run(night_dsp *d, float *a, unsigned frames, int nch, int rate, int level) {
    if (!a || nch < 1 || rate < 1) return;
    if (level < 0 || level >= NL_LEVELS) level = 0;
    if (!d->on) {
        if (!level) return; /* Off and settled: bit-exact */
        d->heard = NL_KNEE, d->lift = d->gain = 1, d->on = 1;
        d->room = most[NL_LEVELS - 1];
    }
    unsigned step = 8;
    while (step * 750 < (unsigned)rate) step *= 2; /* 64 at 44.1 and 48 kHz, 256 at 192 */
    while (frames) {
        unsigned m = frames < step ? frames : step;
        float peak = listen(d, a, m, nch, level, (double)m / rate);
        double g = d->gain; /* accumulating in float can slide past the peak's cap */
        int limit = peak * g > NL_LOUD;
        d->gain = d->lift < d->room ? d->lift : d->room;
        double slide = (d->gain - g) / m;
        for (float *end = a + m * nch; a < end; a += nch) {
            float now = g += slide;
            if (limit) { /* by its loudest channel */
                float top = 0;
                for (int c = 0; c < nch; ++c)
                    if (__builtin_fabsf(a[c]) > top) top = __builtin_fabsf(a[c]);
                if (top * now > NL_LOUD) now = top < NL_LOUD ? NL_LOUD / top : 1;
            }
            for (int c = 0; c < nch; ++c) a[c] *= now;
        }
        frames -= m;
    }
    if (!level && d->gain < 1.0005f) d->on = 0;
}
