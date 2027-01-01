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

/* Modified for shared analysis, quiet gaps, bright treble attacks, reflections,
 * stereo placement, Smart Width pan protection, close pitches and packed gain
 * and angle loads, Spatial depth, quiet treble decays and beats between
 * unequal or centred notes, including fast beats and repeated strikes.
 * Match detector frequencies and response times across room rates.
 * Keep unequal stereo pairs steady across two FFT lines and recognise
 * deep beats in sustained chords. Cover pairs near the hop rate and
 * taper the reflected side blend through the treble. Recognise fast
 * recoveries in the two lowest bands and pairs with bass harmonics.
 * Steady the reflections of separated notes across band boundaries
 * and follow slow beats across the harmonics of sustained notes.
 * Steady the bass pan and reflections of harmonically dense chords
 * and bass notes with a fixed phase difference. */

/* The bass drum needn't make the voice louder to count as an attack.
 * A decaying peak rejects repeated cycles. A note sliding between bands
 * carries some of its old threshold with it. Mean amplitude squared over
 * mean power approaches one for sustained sounds. Ask for a larger rise
 * there unless the broad bands also agree on an attack. */
static float studio_attack(const spatial *x, spatial_bin *b, float power, float total, int bass,
                           float impact, float adjacent) {
    float peak = b->detail;
    float guard = adjacent * .39f;
    if (guard > peak) peak = guard;
    float ref = b->energy > peak ? b->energy : peak;
    float stability = unit(b->side * b->side / (b->mid + 1e-15f));
    b->side = track_power(x, b->side, __builtin_sqrtf(power), .045f);
    b->mid = track_power(x, b->mid, power, .045f);
    float threshold = 1.43f + 2.25f * smooth_level((stability - .70f) / .15f);
    float floor = .0014f * total + 1e-12f;
    float rise = unit((power - threshold * ref) / (.82f * power + floor));
    float together = impact * unit((power - 1.34f * peak) / (.85f * power + floor));
    if (together > rise) rise = together;
    b->energy = track_power(x, b->energy, power, .24f);
    b->detail = (power > b->detail ? power : b->detail) * (1 - hop_step(x, bass ? .20f : .24f));
    if (b->detail < 1e-18f) b->detail = 0;
    b->rise = track_power(x, b->rise, rise, rise > b->rise ? 1 : .33f);
    return b->rise;
}

enum { WIDTH_HOLD = 30, WIDTH_FADE = 20 };

/* Stereo detail can enter under a steady centre without a rise in level.
 * Measure L-R power above the kick band and up to the end of the width
 * taper. A panned bass hit must not mask the next entrance. */
static float studio_side_rise(spatial *x) {
    const double *a = x->power[x->bass + 1], *z = x->power[x->width_end];
    double total = (z[0] - a[0]) + (z[1] - a[1]);
    double difference = total - 2 * (z[2] - a[2]);
    float side = difference > 1e-18 ? (float)difference : 0;
    /* The doubled one-sided spectra and sine window put the summed
     * stereo power at WINDOW squared times the mean channel power. */
    width_measure(&x->stream.meter, side, (float)total, WINDOW * WINDOW,
                  hop_step(x, .10f), hop_step(x, 1.f / 128));
    /* Count consecutive windows beyond the width limits. A loud hit
     * can keep the averaged meter there long after the backing returns. */
    if (x->automatic && (side <= .04f * total || side >= .80f * total)) {
        if (x->stream.closed < WIDTH_HOLD + WIDTH_FADE) ++x->stream.closed;
    } else
        x->stream.closed = 0;
    float extra = side - 1.8f * x->stream.side_body;
    float scale = .65f * side + .01f * (float)total + 1e-12f;
    x->stream.side_body = track_power(x, x->stream.side_body, side, .10f);
    /* The band envelope squares this result again. Drop tiny residuals
     * before either square can underflow on the player. */
    return extra > 1e-8f * scale ? smooth_level(extra / scale) : 0;
}

/* Leave a line on either side of peaks a hop rate (four lines) apart. */
enum { PAIR_RADIUS = 3, PAIR_LINES = 2 * PAIR_RADIUS + 1 };

/* Near two lines apart, opposite contributions to the cross spectrum
 * can hide the phase motion. The stereo covariance determinant divided
 * by total power squared still detects two distinct pans. It vanishes
 * for a single source with a fixed pan or phase. Cap this extra cue so
 * one hop alone stays below the .001 threshold. */
static float pair_split(double l, double r, double re, double im, float scale) {
    double split = (l * r - re * re - im * im) * scale * scale;
    if (split > .01) split = .01;
    return split > 1e-18 ? split : 0;
}

static float pair_change(const spatial *x, float *mean, float value, float step) {
    *mean = analysis_sample(*mean + hop_step(x, step) * (value - *mean));
    return __builtin_fabsf(value - *mean);
}

static float pair_turn(const spatial *x, float turn, float change, float split) {
    if (split > change) change = split;
    /* Keep the full response to a new attack but don't carry more
     * history than it takes to reach full separation in the bass. */
    if (turn > .005f) turn = .005f;
    return track_power(x, turn, change, change < turn ? .08f : .04f);
}

/* Near DC the two halves of a bass note overlap in the window. Its
 * power can pulse while the imaginary cross spectrum stays steady.
 * A shared swell does the reverse once normalised. Require motion
 * in both estimates, allowing their peaks to fall on different hops. */
static float pair_motion(const spatial *x, pair_meter *m, const double *p, float slope) {
    double l = p[0] - .5f * x->dc.l, r = p[1] - .5f * x->dc.r;
    float level = l + r, im = p[3];
    m->power = track_power(x, m->power, level, .06f);
    float phase = im / (level + 1e-12f);
    float relative = pair_change(x, &m->phase, phase, .06f);
    if (level > 4 * m->power) m->phase = phase;
    /* A deep beat must not magnify the change at the bottom of a dip. */
    float scale = 1 / ((level > m->power ? level : m->power) + 1e-12f);
    float absolute = pair_change(x, &m->cross, im, .10f) * scale;
    float split = pair_split(l, r, p[2] - .5f * x->dc.re, p[3], scale);
    m->phase_turn = pair_turn(x, m->phase_turn, relative, split);
    m->cross_turn = pair_turn(x, m->cross_turn, absolute, split);
    float turn = m->phase_turn < m->cross_turn ? m->phase_turn : m->cross_turn;
    /* Keep the original entry curve. Release a pair one decade lower
     * so a quiet second note can turn through the same pan. */
    float low = smooth_level((turn - .001f) * slope);
    float high = smooth_level((turn - .0001f) * slope * 10);
    if (m->held < low) m->held = low;
    if (m->held > high) m->held = high;
    return m->held;
}

/* Count FFT lines with at least 1/4096 of the power and a fraction for
 * quieter lines. A loud fundamental can otherwise hide a broad backing.
 * Also require distinct peaks. Noise in a narrow band can fit in the
 * same number of lines but spreads its power more evenly. */
static float harmonic_focus(const spatial *x, float total) {
    if (total < 1e-12f) return 0;
    float limit = total / 4096, used = 0;
    double squares = 0;
    for (unsigned k = 0; k < FREQ; ++k) {
        const double *a = x->power[k], *z = x->power[k + 1];
        double power = (z[0] - a[0]) + (z[1] - a[1]);
        squares += power * power;
        used += power > limit ? limit : power;
        if (used >= 72 * limit) return 0;
    }
    /* Six equally strong lines give full weight. A few more can still
     * contribute while the fundamentals cancel at the bottom of a beat. */
    float concentration = squares / ((double)total * total);
    return smooth_level((72 - used / limit) / 16) * unit(6 * concentration);
}

/* Look past the five bands that share the bass send. A wide backing
 * straddling the cutoff can look like a narrow pair below it. Count DC
 * only once in both channel powers and their cross spectrum. */
static float bass_pair(spatial *x) {
    spatial_stream *v = &x->stream;
    unsigned end = x->edges[7];
    const double *p = x->power[end];
    float rotation = pair_motion(x, &v->bass_pair, p, 250);
    float peak = 0;
    for (unsigned i = 0; i + PAIR_LINES <= end; ++i) {
        const double *a = x->power[i], *z = x->power[i + PAIR_LINES];
        float band = z[0] - a[0] + z[1] - a[1];
        if (band > peak) peak = band;
    }
    /* Overtones can spread a pair beyond seven consecutive lines.
     * The sum of squared power shares is 1/N for N equally strong
     * lines. Allow five effective lines across the wider bass range. */
    double squares = 0;
    for (unsigned i = 0; i < end; ++i) {
        const double *a = x->power[i], *z = x->power[i + 1];
        double power = (z[0] - a[0]) + (z[1] - a[1]);
        if (!i) power *= .5;
        squares += power * power;
    }
    float focus = peak / (p[0] + p[1] + 1e-15);
    float scale = 1 / (p[0] + p[1] - .5 * (x->dc.l + x->dc.r) + 1e-15);
    float sparse = unit(5 * squares * scale * scale);
    if (sparse > focus) focus = sparse;
    v->bass_focus = track_power(x, v->bass_focus, focus, .06f);
    if (v->bass_pair.power < 1e-12f) return 0;
    return rotation * smooth_level((v->bass_focus - .94f) * 25);
}

/* Require sustained motion or separation in a narrow group of lines.
 * Include the neighbouring bands because both gains contribute at a boundary. */
static float track_pair(spatial *x, spatial_bin *b, unsigned lo, unsigned hi, float peak) {
    const double *a = x->power[lo], *z = x->power[hi];
    double l = z[0] - a[0], r = z[1] - a[1];
    float scale = 1 / ((float)(l + r) + 1e-12f);
    /* A quieter note can take two seconds to turn through one cycle.
     * Compare against an 86 ms average so the change survives the turn. */
    double im = z[3] - a[3];
    float change = pair_change(x, &b->phase, (float)im * scale, .06f);
    float split = pair_split(l, r, z[2] - a[2], im, scale);
    b->turn = track_power(x, b->turn, change > split ? change : split, .04f);
    float focus = unit(peak * scale);
    b->focus = track_power(x, b->focus, focus, .06f);
    /* Release both the phase and envelope checks on a broadband attack. */
    return smooth_level((focus - .5f) * 4);
}

/* Centred notes beat without changing phase between ears. Count repeated
 * recoveries from below the slow mean in a sustained narrow band. A fresh
 * attack well above the slow mean clears the history at once. */
static float beat_recovery(const spatial *x, spatial_bin *b, float power, float match, int dip,
                           float peak, float adjacent) {
    /* A chord can exceed the two-note bound of 1.76 times the fast
     * average. Look for repeated steep falls as well as rises. Ignore
     * the end of a decay once the fast average has fallen away too. */
    int falling = power < .55f * b->energy && b->energy > .1f * b->mid;
    b->falls = track_power(x, b->falls, falling, .02f);
    float deep = smooth_level((b->falls - .04f) * 15);
    if (deep) {
        /* Other harmonics can fill the neighbouring bands. Require a
         * narrow peak within this band so a broadband hit still passes. */
        float local = deep * smooth_level((peak / (power + 1e-12f) - .70f) * 5);
        if (local > match) match = local;
    }
    int strike = power > 3 * b->mid || (dip && power > 1.8f * b->energy);
    /* Closely spaced bass harmonics can spill across the band edge.
     * Use the same share of the neighbour as the attack detector. */
    if (!match || power > 4.5f * (b->mid + .39f * adjacent) || (strike && !deep)) {
        b->rebound = 0;
        return 0;
    }
    /* With a dip already established, even a shallow recovery counts
     * when one of the two notes is much quieter than the other. */
    float rising = dip ? power > 1.01f * b->energy
                       : power > 1.10f * b->energy && power < b->mid;
    b->rebound = track_power(x, b->rebound, rising, .01f);
    return smooth_level((b->rebound - .01f) * 40) * match;
}

/* Use repeated broad attacks as evidence of a dry recording only while
 * exposed tails are scarce. Follow both over about 450 ms, relaxing to
 * neutral in gaps. Change the reflected residual by at most half a dB,
 * leaving the projected source, direct sound and echoes in flight alone. */
static float spatial_depth(spatial *x, float power) {
    spatial_stream *v = &x->stream;
    scene_state *s = &v->scene;
    int active = power > quiet_power * WINDOW * WINDOW;
    /* Keep the normal decay across short rests. After half a second of
     * silence or dither, retire the previous room before the next track.
     * Count analysis hops, independent of the player's read sizes. */
    if (active)
        s->gap = 0;
    else if (s->gap < x->gap_hops)
        ++s->gap;
    else {
        s->hold = track_power(x, s->hold, 0, .03f);
        s->trim = track_power(x, s->trim, 0, .03f);
    }
    s->articulation = track_power(x, s->articulation, active ? v->impact : 0, .012f);
    s->ambience = track_power(x, s->ambience, active ? s->hold + s->trim : 0, .012f);
    float dry = smooth_level((s->articulation - .012f) * 20);
    float wet = smooth_level((s->ambience - .035f) * 6);
    /* A hard edit can register as a single large impact. Smooth the
     * combined request for another 40 ms before it reaches the send. */
    float target = dry * (1 - wet) - wet;
    s->depth = analysis_sample(s->depth + hop_step(x, .12f) * (target - s->depth));
    return .38f * (1 + .055f * s->depth);
}

/* A chord can fill too many lines for harmonic_focus yet stay in the
 * same bands. Count pairs of lines whose power changes by more than
 * a factor of 1.5, capping each vote so one fundamental can't hide
 * a changing backing. Overlapping harmonics can beat within a pair,
 * so give those changes less weight when the peaks are distinct. */
static float sustained_chord(spatial *x, float total) {
    spatial_stream *v = &x->stream;
    float weight = 0, moving = 0;
    float bound = total / (FREQ / 2);
    for (unsigned k = 0; k < FREQ / 2; ++k) {
        const double *a = x->power[2 * k], *z = x->power[2 * (k + 1)];
        float here = (z[0] - a[0]) + (z[1] - a[1]);
        float past = v->spectrum[k];
        v->spectrum[k] = here;
        float energy = past + here;
        float level = energy > bound ? bound : energy;
        weight += level;
        moving += __builtin_fabsf(here - past) > .2f * energy ? level : 0;
    }
    float flux = moving / (weight + 1e-12f);
    flux *= 1 - .7f * smooth_level((v->pair_focus - .05f) / .45f);
    v->flux = !v->scene.frames || total < 1e-12f ? 1 : track_power(x, v->flux, flux, .055f);
    /* Let small fluctuations at the edge pass without moving the pan. */
    float low = smooth_level((.32f - v->flux) / .10f);
    float high = smooth_level((.40f - v->flux) / .10f);
    if (v->held < low) v->held = low;
    if (v->held > high) v->held = high;
    return v->held;
}

static void studio_split(spatial *x, pair *front, pair *room, const float *in, int id) {
    /* About two auditory bands per interval. The first four FFT lines
     * share a detector. Interpolate between centres before synthesis. */
    const unsigned short *edges = x->edges;
    enum { TREBLE = 13, COUNT = ROOM_BANDS };
    spatial_stream *v = &x->stream;
    scene_state *s = &v->scene;
    delayed_copy(x, in);
    if (!s->frames) s->room = 1;
    float total = x->power[FREQ][0] + x->power[FREQ][1];
    float lift_limit = .2f * x->dynamics;
    if (x->dynamics == DYNAMICS_AUTO) {
        /* Only the last hop is new. Measure before either send changes. */
        dynamics_measure(&v->crest, in + 2 * PRE, HOP, x->crest_step);
        lift_limit = dynamics_auto(&v->crest);
    } else
        v->crest = (dynamics_meter){ 0 };
    float new_side = studio_side_rise(x);
    /* Ease off before the band and whole-mix guards close together.
     * Auto already rolls off with the slower average above .20. */
    float strength = width_scale(&v->meter, x->automatic, x->automatic ? .28f : .44f);
    /* Let a hit pass before forcing out the stored width. Apply the
     * remaining fraction of a smooth fade to the gain, squared for
     * the power average. If interrupted it resumes from that level. */
    float release = 0;
    float elapsed = v->closed * x->hop;
    if (elapsed >= WIDTH_HOLD + WIDTH_FADE)
        release = 1;
    else if (elapsed > WIDTH_HOLD) {
        float left = WIDTH_HOLD + WIDTH_FADE - elapsed;
        float keep = smooth_level(left / WIDTH_FADE) / smooth_level((left + x->hop) / WIDTH_FADE);
        release = 1 - keep * keep;
    }
    const float settle = 1.f / 80;
    float retreat = settle + .065f * smooth_level((v->meter.average - .40f) * 5);
    float spread = x->width * strength;
    /* A few bands can lean to one side by chance. Between five and eight
     * bands with evidence of panning, ease in Auto's per-band protection
     * for the part of manual width above 115%. */
    float protect = x->automatic;
    if (!x->automatic && x->width > .15f) {
        float pans = 0;
        for (unsigned j = 0; j < COUNT; ++j) pans += v->copies.pan[j];
        protect = smooth_level((pans - 5) / 3) * (1 - .15f / x->width);
    }
    /* A wide passage can keep the slow meter closed into the next phrase.
     * In Spatial's midrange, also try the recent mix through both guards.
     * Ignore small differences and ease the backing in faster when the
     * two estimates are far apart. Keep the slow meter for bass and treble. */
    float bias = 0, recover = 0, centre_limit = x->width;
    if (x->automatic && id == ROOM_SPATIAL) {
        width_meter now = { v->meter.share, v->meter.share };
        float recent = width_scale(&now, 1, .28f);
        float extra = unit((recent - strength - .05f) / .95f);
        float mid = strength + extra;
        /* Keep the centre check at 130%. Above half scale, taper a positive
         * bias back to the original 150% midrange ceiling at full scale. */
        centre_limit = 30 * .01f;
        bias = x->width * extra + .20f * mid * (2 - mid);
        if (x->width > centre_limit && mid > .5f)
            bias -= (x->width - centre_limit) * (2 * mid - 1);
        recover = .15f * smooth_level(2 * extra);
    }
    float treble = 1.f / x->top;
    float residual = id == ROOM_SPATIAL ? spatial_depth(x, total) : .38f;
    float projected = 1 - residual;
    /* Per-band power at -60 dBFS plus 0.2% of the 200 ms mix power.
     * The crest meter sums both channels, the FFT uses their mean. */
    float detail_floor = (1e-6f + .001f * v->crest.mean) * (WINDOW * WINDOW);
    float sum = 0, roots = 0, diffuse = 0, attacks = 0;
    four last = { 0 }, prior = { 0 };
    unsigned at = 0;
    float left = 0, solo = 0, prior_pan = 0, prior_send = 0;
    int check_pairs = id != ROOM_DIRECT || x->dynamics;
    float pair_gain = check_pairs ? bass_pair(x) : 0;
    /* Find each narrow peak once and share it across adjacent bands.
     * The bass detector already covers the first two bands. */
    float peaks[COUNT + 1] = { 0 };
    if (check_pairs) {
        for (unsigned j = 1; j < COUNT; ++j) {
            unsigned end = j + 1 < COUNT ? edges[j + 1] : FREQ - PAIR_RADIUS;
            for (unsigned k = edges[j]; k < end; ++k) {
                const double *a = x->power[k - PAIR_RADIUS], *z = x->power[k + PAIR_RADIUS + 1];
                float p = (z[0] - a[0]) + (z[1] - a[1]);
                if (p > peaks[j]) peaks[j] = p;
            }
        }
    }
    float treble_lift = 1;
    if (id == ROOM_SPATIAL && x->dynamics == DYNAMICS_AUTO) {
        /* A low crest across the mix can hide a sharp treble hit.
         * Exclude the strongest narrow peak so a repeated high note
         * keeps its attack. Include the full peak at either boundary. */
        const double *a = x->power[edges[TREBLE] - PAIR_RADIUS];
        const double *z = x->power[edges[COUNT - 1] + PAIR_RADIUS];
        float upper = (z[0] - a[0]) + (z[1] - a[1]);
        float peak = 0;
        for (unsigned j = TREBLE; j + 1 < COUNT; ++j)
            if (peaks[j] > peak) peak = peaks[j];
        float threshold = .00125f * WINDOW * WINDOW + .025f * total;
        treble_lift = 1 - smooth_level((upper - peak - threshold) / threshold);
    }
    /* Wait for sustained notes but release on the first broad attack.
     * Only a persistent stereo split can change the width or reflections. */
    float tonal = 0, rotation = 0;
    if (check_pairs || x->width) {
        rotation = pair_motion(x, &v->full_pair, x->power[FREQ], 1000);
        float focus = harmonic_focus(x, total);
        v->pair_focus = track_power(x, v->pair_focus, focus, .02f);
        tonal = smooth_level((v->pair_focus - .60f) / .12f) * smooth_level((focus - .12f) / .18f);
    } else {
        v->pair_focus = 0;
        v->full_pair = (pair_meter){ 0 };
    }
    v->separated = rotation * tonal;
    float chord = id != ROOM_DIRECT ? rotation * sustained_chord(x, total) : 0;
    for (unsigned j = 0; j < COUNT; ++j) {
        unsigned lo = edges[j], hi = edges[j + 1];
        const double *a = x->power[lo], *z = x->power[hi];
        covariance band = { z[0] - a[0], z[1] - a[1], z[2] - a[2], z[3] - a[3] };
        spatial_bin *b = v->bin + j;
        follow_power(x, &b->band, band);
        float power = band.l + band.r;
        /* DC has no negative-frequency partner. */
        float p = j ? power : power - .5f * (x->dc.l + x->dc.r);
        float right = j + 1 < COUNT ? b[1].energy : 0;
        float adjacent = left > right ? left : right;
        left = b->energy;
        /* A fast beat can jump past both averages in one hop, even in
         * the bass. Check for a dip before updating them. beat_recovery
         * compares the rise with the updated averages to let kicks through. */
        int dip = b->energy < b->mid;
        float rise = studio_attack(x, b, p, total, !j, v->impact, j > 1 ? adjacent : 0);
        float narrow = 1;
        if (check_pairs && j >= 2) {
            float peak = peaks[j - 1] > peaks[j] ? peaks[j - 1] : peaks[j];
            if (peak < peaks[j + 1]) peak = peaks[j + 1];
            unsigned end = j + 2 < COUNT ? edges[j + 2] + PAIR_RADIUS : FREQ;
            narrow = track_pair(x, b, edges[j - 1] - PAIR_RADIUS, end, peak);
        }
        /* Only Dynamics needs the envelope check. A shared beat alone
         * says nothing about the stereo image or the bass pan. */
        float focus = j < 2 ? v->bass_focus : b->focus;
        float match = check_pairs ? smooth_level((focus - .87f) * 14) : 0;
        float steady = j < 2 ? 0 : smooth_level((b->turn - .001f) * 250) * match * narrow;
        float peak = hi - lo <= PAIR_LINES ? p : peaks[j];
        /* Protect a partial recovering below its own average. A narrow
         * peak here keeps the guard off a cymbal under a held note. */
        float partial = tonal ? tonal * smooth_level((peak / (power + 1e-12f) - .4f) * 5) : 0;
        float beat = beat_recovery(x, b, p, match * narrow, dip, peak, partial * adjacent);
        float sustain = beat > steady ? beat : steady;
        float onset_guard = p < b->mid && partial > sustain ? partial : sustain;
        float onset_gain = analysis_sample(rise * (1 - onset_guard));
        if (id == ROOM_DIRECT) steady = 0;
        /* The width onset below squares the remaining rise. */
        rise = analysis_sample(rise * (1 - steady));
        width_image image = width_analyse(b->band.l, b->band.r, b->band.re, b->band.im);
        float common = image.common, rank = image.rank;
        /* A single pan can straddle two bands. Count only adjacent
         * contributions leaning to the same ear, each capped at its own
         * difference power. A phase-only lead contributes nothing. */
        float here = 0;
        if (id == ROOM_SPATIAL && x->automatic && lo > x->bass && hi <= x->width_end &&
            rank > .90f && power > 1e-12f) {
            float pan = 2 * (band.l - band.r) * image.pan;
            float difference = power - 2 * band.re;
            if (pan > difference) pan = difference;
            pan *= smooth_level((rank - .90f) / .08f);
            if (pan > 0) {
                here = image.pan < 0 ? -pan : pan;
                if (pan > solo) solo = pan;
                if (prior_pan && (here < 0) == (prior_pan < 0)) {
                    /* Use only the bin on each side of this boundary. */
                    const double *u = x->power[lo - 1], *w = x->power[lo + 1];
                    float edge = (w[0] - u[0]) + (w[1] - u[1]) - 2 * (w[2] - u[2]);
                    float both = pan + __builtin_fabsf(prior_pan);
                    if (both > edge) both = edge;
                    if (both > solo) solo = both;
                }
            }
        }
        prior_pan = here;
        /* Spatial's longer reflections can reinforce a cymbal attack. Ease
         * both ears' new reflections and the direct lift from 4 to 8 kHz. */
        float taper = smooth_level((lo + hi) * treble - 1);
        float high = id != ROOM_DIRECT && x->dynamics == DYNAMICS_AUTO ? taper : 0;
        float attack = id == ROOM_SPATIAL ? high : 0;
        /* Stop before squaring a vanishing release at the foot of the ramp. */
        float wet = 1 - .18f * attack * smooth_level(onset_gain > 1e-6f ? 8 * onset_gain : 0);
        /* A new sound fills the long average gradually. For a steady note,
         * squared mean amplitude over mean power estimates the fraction filled.
         * Allow a gentler early fade once the first part of the note has passed.
         * Use one curve for both feeds, up to 0.49 dB, leaving old echoes alone. */
        float trim = 1;
        if (high && b->mid > 0) {
            /* A steady chord can fade as a whole. Require local phase
             * motion, recoveries or deep dips before protecting its treble. */
            partial *= smooth_level((b->turn + b->rebound - .001f) * 500 + 50 * b->falls);
            if (partial > sustain) sustain = partial;
            float fill = b->side * b->side / (b->mid + 1e-15f);
            if (fill < .40f) fill = .40f;
            float early = .70f * (.88f * b->mid - fill * b->energy);
            float fall = .92f * b->mid - b->energy;
            if (early > fall) fall = early;
            fall /= .47f * b->mid + .0007f * total + 1e-12f;
            if (fall > 1e-5f) {
                float cut = .055f * high * (1 - onset_gain) * smooth_level(fall) * (1 - sustain);
                /* Back off the cut as quiet detail fades under the mix.
                 * Use the slow band power so individual windows cannot
                 * open and close the gain. Keep the attack path intact. */
                if (id == ROOM_SPATIAL && b->mid < detail_floor) {
                    float level = b->mid / detail_floor;
                    cut *= .25f + .75f * smooth_level(level > 1e-5f ? level : 0);
                }
                trim -= cut;
            }
        }
        four source = { wet * trim, image.side, image.pan, image.phase };
        if (j && j + 2 < COUNT) {
            float level = b->band.l + b->band.r;
            sum += level;
            roots += __builtin_sqrtf(level);
            diffuse += level * (1 - rank);
            /* Keep the product normal as the last rise dies away. */
            if (power > 1e-18f) attacks += power * rise;
        }
        /* Only widen the residual. Leave space for the lead where the
         * two speakers overlap most, and back off on attacks and delays. */
        /* Most protection from about 1 to 4.5 kHz at either base rate. */
        float centre = edges48[j] + edges48[j + 1];
        float guard = smooth_level(centre / 28.f - .6f) * smooth_level(3.05f - centre / 99.f);
        /* Spatial uses less contrast between the vocal range and the sides. */
        float amount = id == ROOM_SPATIAL ? .68f - .05f * guard : 1 - .78f * guard;
        /* A strong centre elsewhere can hide a wide band. Reserve the
         * part above 130% for bands with a clear centre of their own. */
        float limit = spread + bias * guard;
        if (limit > centre_limit)
            limit = centre_limit + (limit - centre_limit) * smooth_level((common - .50f) / .20f);
        float lag = v->copies.lag[j], delayed = v->copies.delayed[j];
        /* A moving double can disappear between checks. Withhold the
         * pan discount for about a quarter second after a strong band matches. */
        if (delayed > .24f && power > .03f * total) v->pan_hold = x->pan_hops;
        float width = limit * image.detail * (1 - lag) * (1 - rise) * amount;
        width *= 1 - protect * v->copies.pan[j];
        /* In an unbalanced band the source estimate can put some of a
         * centred voice into the residual. Ease only the extra width. */
        float imbalance = __builtin_fabsf(image.pan);
        width *= 1 - .70f * smooth_level((imbalance - .10f) / .15f);
        /* Follow new sounds promptly, then let small changes settle.
         * Keep the fast retreat for a coherent source or a delayed copy. */
        float onset = smooth_level(3 * rise + new_side);
        float follow = width > b->width ? .11f + .29f * onset
                                        : (!width || lag ? .52f : .39f) + .20f * onset;
        b->width = track_power(x, b->width, width, follow);
        /* Auto follows the RMS of the added gain in each band. Keep the
         * fast estimate for attacks and shed the stored gain more quickly
         * on a coherent source or copy. Manual width uses the fast path. */
        float applied = b->width;
        float squared = applied * applied;
        if (x->automatic) {
            float step = squared > b->width_power ? settle + guard * recover : retreat;
            /* Ease into the faster response as the band loses its
             * common signal or resolves into one source. A strong pan
             * can also expose old width before the estimate settles. */
            float fixed = smooth_level((rank - .92f) / .06f);
            float wide = smooth_level((.16f - common) / .16f);
            float pan = smooth_level((imbalance - .24f) / .14f);
            step += .25f * delayed + .16f * (fixed > wide ? fixed : wide) + .10f * pan;
            step = hop_step(x, step);
            step += release * (1 - step);
            b->width_power += step * (squared - b->width_power);
            if (b->width_power < 1e-18f) b->width_power = 0;
            float held = __builtin_sqrtf(b->width_power);
            applied = held > applied ? applied + (held - applied) * (1 - rise) : held;
        } else
            b->width_power = squared;
        float lift = 1 + lift_limit * onset_gain *
                         (j < 4 ? 1.09f : j < TREBLE ? .94f : (.66f - .26f * attack) * treble_lift);
        /* Stabilise the pan correction and both uses of the projection
         * without withholding the attack of a note in another band. */
        if (v->separated > steady) steady = v->separated;
        /* Release the chord guard for a fresh strike and its body.
         * Leave Smart Width and the direct transient lift independent. */
        float held = 0;
        if (id != ROOM_DIRECT) {
            b->onset = track_power(x, b->onset, rise, rise > b->onset ? 1 : .075f);
            held = chord * (1 - unit(3 * v->impact + 3 * b->onset));
        }
        /* Restore bass lost to crossfeed. For a pan, compensate both
         * components equally. A wide backing under a centred source
         * needs the correction on the difference component alone. */
        static const float bass[] = { .19f, .16f, .139f, .115f, .086f, .042f, .007f };
        float mid = lift * trim, side = mid;
        if (id != ROOM_DIRECT && j < sizeof bass / sizeof *bass) {
            /* Two close notes can rotate in phase at equal ear power.
             * In a coherent band take the phase term out of rank - |common|.
             * What remains is the squared level imbalance / (rank + |common|). */
            float real = __builtin_fabsf(common);
            float phase = image.phase * (1 + rank);
            float coherent = smooth_level((rank - .86f) / .08f);
            float pan = unit(rank - real - coherent * phase * phase / (rank + real + 1e-15f)) * rank;
            pan *= (1 - pair_gain) * (1 - (steady > held ? steady : held));
            mid *= 1 + bass[j] * pan;
            side *= 1 + bass[j] * (1.4f - .4f * pan);
        }
        /* A fixed out-of-phase source needs less reflected difference.
         * Two nearby notes also cross through opposite phase once a beat.
         * Watch both axes of the cross spectrum so that turning through
         * either extremum doesn't pump the send at the beat frequency. */
        width_image instant = width_analyse(band.l, band.r, band.re, band.im);
        /* When the backing cuts to a single source the old projection
         * can still point elsewhere. Keep its width off the new note. */
        if (x->automatic) applied *= smooth_level((.9999f - instant.rank) / .001f);
        float coherent = smooth_level((instant.rank - .80f) / .18f);
        float shift = __builtin_fabsf(instant.phase - image.phase);
        float turn = 2 * shift + __builtin_fabsf(instant.common - common);
        float moving = coherent * smooth_level((turn - .002f) / .013f);
        float send = (1 - .50f * unit(-common) * (1 - moving)) * (rank + (1 - rank) * s->room);
        /* When nearby pitches move the phase between ears, the changing
         * projection can add tones. Blend at most half of the reflected
         * difference toward a steadier gain with the same estimated power.
         * Leave the direct sound and reflections already in flight alone. */
        float phase = __builtin_fabsf(instant.phase);
        if (phase < 1e-8f) phase = 0;
        float motion = phase * coherent * smooth_level((shift - 1e-5f) * 14);
        float present = smooth_level((__builtin_fabsf(instant.phase - b->last_phase) +
                                      phase - .002f) / .012f);
        b->last_phase = instant.phase;
        float rate = .065f + (1 - present) * (.8f - .065f);
        b->motion = power > 1e-14f ? track_power(x, b->motion, motion * present, rate) : 0;

        /* For side S and projected source P, fraction is the real part
         * of their cross power divided by the power of S. Match the
         * power of P + residual * (S - P) before smoothing the gain. */
        float fraction = common < .9999999f ? unit((rank - common) / (1 - common)) : 1;
        float target = send * __builtin_sqrtf(residual * residual +
            (2 * residual * projected + projected * projected * 2 * rank / (1 + rank)) * fraction);
        b->side_send = b->side_send > 0 && power > 1e-14f
                     ? track_power(x, b->side_send, target, .045f) : target;
        float blend = smooth_level((centre - 14.f) / 12.f) *
                      (1 - taper) *
                      smooth_level((b->motion - .025f) / .05f) * .5f;
        /* Even the smoothed send follows slow beats. Use the original
         * difference across the same five bands as the pair detector. */
        if (id != ROOM_DIRECT && j < 5 && pair_gain > steady) steady = pair_gain;
        if (blend < 1e-6f) blend = 0;
        send *= 1 - blend;
        float stable_send = b->side_send * blend;
        /* Widening the changing projection can add the same extra pitches
         * to the direct sound as to the reflections. */
        applied *= 1 - steady;
        /* Between the bass and treble, two close notes can stay coherent
         * while their relative phase rotates. After sustained rotation,
         * reflect the original difference so the gain stops beating. */
        if (id != ROOM_DIRECT && lo >= edges[5] && hi <= x->top) {
            b->turning = power > 1e-14f ? track_power(x, b->turning, moving * present, .035f) : 0;
            float turning = smooth_level((b->turning - .50f) / .25f);
            if (turning > steady) steady = turning;
        }
        if (held > steady) steady = held;
        send *= 1 - steady;
        stable_send += (1 - stable_send) * steady;
        if (!j) prior_send = stable_send;
        four next = { send, mid, applied, side };
        if (!j) last = next, prior = source;
        unsigned end = j + 1 < COUNT ? (lo + hi) / 2 : FREQ;
        float scale = 1.f / (end - at);
        four step = (next - last) * scale, change = (source - prior) * scale;
        for (unsigned k = at; k < end; ++k) {
            /* The offset is at most one FFT wide. A signed conversion
             * avoids the MIPS unsigned-to-float fixup in every bin. */
            float offset = (float)(int)(k - at);
            four g = last + step * offset;
            g[2] *= x->taper[k];
            STORE(&x->gain[k], g);
            STORE(&x->angle[k], prior + change * offset);
            x->reflected_side[k] = prior_send + (stable_send - prior_send) * scale * offset;
        }
        at = end;
        prior_send = stable_send;
        prior = source;
        last = next;
    }
    /* Ease the strongest pan out of this hop's contribution to Auto's
     * slow average only when the mix leans to one ear. Keep the
     * fast whole-mix veto, including for two opposing pans. */
    if (v->pan_hold)
        --v->pan_hold;
    else if (solo > 0 && v->meter.share) {
        const double *a = x->power[x->bass + 1], *z = x->power[x->width_end];
        float l = z[0] - a[0], r = z[1] - a[1];
        float balance = __builtin_fabsf(l - r) / (l + r);
        v->meter.average -= .70f * hop_step(x, 1.f / 128) * (solo / (l + r)) *
                            smooth_level((balance - .08f) / .12f);
    }
    /* Repeated diffuse decays suggest the recording already has a room.
     * Keep the two ears linked and allow the last reflection to die away. */
    if (sum > 1e-12f && total > quiet_power * WINDOW * WINDOW) {
        float busy = smooth_level((roots * roots / ((COUNT - 3) * sum) - .45f) / .39f);
        float space = smooth_level((diffuse / sum - .17f) / .54f);
        float decay = space * smooth_level((.72f - sum / (s->baseline + 1e-12f)) / .55f);
        s->baseline = track_power(x, s->baseline, sum, s->frames ? .035f : 1);
        s->hold = track_power(x, s->hold, decay, decay > s->hold ? .08f : .004f);
        float hit = unit(attacks / sum);
        float target = (1 - .145f * busy) * (1 - .31f * space) * (1 - .34f * s->hold) - .09f * hit * busy;
        s->room = track_power(x, s->room, target, target < s->room ? .22f : .04f);
        s->frames = 1;
    } else {
        /* Use the normal releases through silence. */
        s->baseline = track_power(x, s->baseline, 0, .035f);
        s->hold = track_power(x, s->hold, 0, .004f);
        s->room = track_power(x, s->room, 1, .04f);
    }

    for (unsigned k = 0; k < SHORT_BINS; ++k) {
        four wet = LOAD(&x->angle[k]), d = LOAD(&x->angle[HOP + k]);
        four re = LOAD(&x->angle[2 * HOP - k]), im = LOAD(&x->angle[HOP - k]);
        transpose(&wet, &d, &re, &im);
        /* The last two lanes represent negative frequencies. */
        im *= (four){ k ? 1.f : 0, 1, k ? -1.f : 0, -1 };
        four send = LOAD(&x->gain[k]), body = LOAD(&x->gain[HOP + k]);
        four width = LOAD(&x->gain[2 * HOP - k]), edge = LOAD(&x->gain[HOP - k]);
        transpose(&send, &body, &width, &edge);
        vector l = unpack(&front[k].l), r = unpack(&front[k].r);
        if (x->response) {
            four response_gain = LOAD(&x->response[k]);
            l = spatial_scale(l, response_gain);
            r = spatial_scale(r, response_gain);
        }
        vector mid = spatial_scale(add(l, r), (four){ .5f, .5f, .5f, .5f });
        vector side = spatial_scale(sub(l, r), (four){ .5f, .5f, .5f, .5f });
        vector ps = add(spatial_scale(side, d), product(mid, (vector){ re, im }));
        /* Only the side send uses the diffuse estimate, before widening
         * or transient lift. A change in the backing must not change
         * the response to a held centre. */
        vector ambient = sub(side, ps);
        if (id != ROOM_DIRECT) {
            four gain = (four){ 0 } + residual;
            vector ws = spatial_scale(add(ps, spatial_scale(ambient, gain)), send);
            four stable = { x->reflected_side[k], x->reflected_side[HOP + k],
                            x->reflected_side[2 * HOP - k], x->reflected_side[HOP - k] };
            ws = add(ws, spatial_scale(side, stable));
            pack(&room[k].l, spatial_scale(add(mid, ws), wet));
            pack(&room[k].r, spatial_scale(sub(mid, ws), wet));
        }
        side = add(side, spatial_scale(ambient, width));
        mid = spatial_scale(mid, body);
        side = spatial_scale(side, edge);
        pack(&front[k].l, add(mid, side));
        pack(&front[k].r, sub(mid, side));
    }
}
