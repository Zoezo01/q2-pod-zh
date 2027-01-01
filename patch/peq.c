#include "peq.h"

#ifdef PEQ_HOST
#include <errno.h>
int __isoc99_sscanf(const char *, const char *,
                    ...); /* stdio.h may hide it behind C23's sscanf redirect */
#endif

static int between(double x, double lo, double hi) {
    return __builtin_isfinite(x) && x >= lo && x <= hi;
}

void peq_default(peq_preset *p) {
    static const double frequencies[10] = { 31, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000 };
    memset(p, 0, sizeof(*p));
    p->count = 10;
    p->bypass = 1;
    for (int i = 0; i < PEQ_BANDS; ++i) {
        p->bands[i].frequency = i < 10 ? frequencies[i] : 1000;
        p->bands[i].q = 1.41; /* one octave wide, as graphic EQs use */
    }
}

static int valid_band(const peq_band *b) {
    return b->enabled >= 0 && b->enabled <= 3 && b->type >= 0 && b->type <= 2 &&
           between(b->frequency, 20, 20000) && between(b->gain, -24, 24) && between(b->q, 0.1, 10);
}

int peq_valid(const peq_preset *p) {
    if (!p || p->count < 0 || p->count > PEQ_BANDS || (p->bypass != 0 && p->bypass != 1) ||
        !between(p->preamp, -60, 24) || !between(p->balance, -12, 12) || p->automatic > 2 ||
        (p->room && (p->room < ROOM_SPATIAL + 1 || p->room > ROOM_DIRECT + 1)) ||
        preset_smart(p) > SMART_MODES || preset_bias(p) > BIAS_STEPS ||
        (preset_bias(p) && !preset_auto(p)) || p->dynamics > DYNAMICS_LEVELS ||
        p->output_gain > 2 || p->crossfeed > 4 || p->width > WIDTH_STEPS || p->surround > 3 ||
        (p->surround == 3 && p->crossfeed < 2))
        return 0;
    for (int i = 0; i < p->count; ++i)
        if (!valid_band(&p->bands[i])) return 0;
    return 1;
}

static int error_at(peq_error *e, unsigned line, const char *reason) {
    if (e) {
        e->line = line;
        e->reason = reason;
    }
    return 0;
}

/* Decimal only (comma accepted as the mark, like APO); no hex floats, expressions, NaN or infinity.
 * libc reads the value, and the token must be consumed whole. demo's GOT carries __isoc99_sscanf,
 * not strtod (tools/peq.py LIBC). */
int peq_number(const char *s, double *out) {
    char buf[PEQ_LINE_LIMIT + 1];
    unsigned n = 0;
    while (s[n]) {
        if (n == PEQ_LINE_LIMIT) return 0;
        char c = s[n];
        if (!(c >= '0' && c <= '9') && c != '+' && c != '-' && c != '.' && c != ',' && c != 'e' &&
            c != 'E')
            return 0;
        buf[n] = c == ',' ? '.' : c;
        ++n;
    }
    buf[n] = 0;
    int len = 0;
    double v;
    if (__isoc99_sscanf(buf, "%lf%n", &v, &len) != 1 || len != (int)n || !__builtin_isfinite(v))
        return 0;
    *out = v;
    return 1;
}

/* s, a line, cut in place into tokens: a colon is one of its own, even in "Filter 1:" and
 * "Preamp:"; a '#' ends the line. How many, or -1 past 16. */
static int tokens(char *s, char *t[16]) {
    int n = 0;
    while (*s && *s != '#') {
        if (*s == ' ' || *s == '\t' || *s == '\r') {
            ++s;
            continue;
        }
        if (n == 16) return -1;
        if (*s == ':') {
            t[n++] = ":";
            ++s;
            continue;
        }
        t[n++] = s;
        while (*s && *s != ' ' && *s != '\t' && *s != '\r' && *s != ':' && *s != '#') ++s;
        char delimiter = *s;
        if (*s) *s++ = 0;
        if (delimiter == ':') {
            if (n == 16) return -1;
            t[n++] = ":";
        }
        if (delimiter == '#') break;
    }
    return n;
}

/* A Channel line's tokens into *scope: what is wrong with them, else 0. */
static const char *channel_line(char **t, int n, int *scope) {
    int l = 0, r = 0;
    if (n < 3 || strcmp(t[1], ":")) return N_("expected Channel: L, R or all");
    for (int i = 2; i < n; ++i) {
        if (!strcmp(t[i], "L"))
            l = 1;
        else if (!strcmp(t[i], "R"))
            r = 1;
        else if (!strcmp(t[i], "all"))
            l = r = 1;
        else
            return N_("only channels L, R and all are supported");
    }
    *scope = l && r ? 1 : l ? 2 : 3;
    return 0;
}

/* A Filter line's band into p, on scope's channels; none for a slot APO leaves empty. What is wrong
 * with the line, else 0. */
static const char *filter_line(char **t, int n, int scope, peq_preset *p) {
    int k = 1;
    if (n > 1 && strcmp(t[1], ":")) {
        for (char *s = t[1]; *s; ++s)
            if (*s < '0' || *s > '9') return N_("invalid filter label");
        ++k;
    }
    if (n <= k || strcmp(t[k++], ":")) return N_("expected Filter [number]:");
    if (n - k == 2 && !strcmp(t[k + 1], "None")) return 0; /* REW/APO empty slot */
    if (n - k != 8 && n - k != 10) return N_("unsupported filter form");
    peq_band b = { 0, 0, 0, 0, 0.7071067811865476 };
    if (!strcmp(t[k], "ON"))
        b.enabled = scope;
    else if (strcmp(t[k], "OFF"))
        return N_("expected ON or OFF");
    ++k;
    if (!strcmp(t[k], "PK") || !strcmp(t[k], "PEQ"))
        b.type = 0;
    else if (!strcmp(t[k], "LS") || !strcmp(t[k], "LSC"))
        b.type = 1;
    else if (!strcmp(t[k], "HS") || !strcmp(t[k], "HSC"))
        b.type = 2;
    else
        return N_("unsupported filter type");
    int corner = !t[k][2]; /* APO: LS/HS take a corner frequency, LSC/HSC the centre */
    ++k;
    if (strcmp(t[k], "Fc") || strcmp(t[k + 2], "Hz") || strcmp(t[k + 3], "Gain") ||
        strcmp(t[k + 5], "dB"))
        return N_("expected Fc <Hz> Hz Gain <dB> dB");
    if (!peq_number(t[k + 1], &b.frequency) || !peq_number(t[k + 4], &b.gain))
        return N_("invalid frequency or gain number");
    k += 6;
    if (k < n) {
        if (strcmp(t[k], "Q") || !peq_number(t[k + 1], &b.q)) return N_("expected Q <number>");
    } else if (!b.type)
        return N_("peaking filter requires Q");
    if (b.type && valid_band(&b)) {
        /* Match Equalizer APO: no Q means slope 0.9 at Fc; LS/HS with Q shift the corner to the
         * centre. */
        double a = pow(10, b.gain / 40), ab = a + 1 / a;
        if (k >= n)
            b.q = 1 / __builtin_sqrt(ab * (1 / 0.9 - 1) + 2);
        else if (corner) {
            double f = pow(10, __builtin_fabs(b.gain) / 80 * ((1 / (b.q * b.q) - 2) / ab + 1));
            b.frequency = b.type == 1 ? b.frequency * f : b.frequency / f;
            /* The shift can leave 20..20000 Hz; clamp instead of rejecting the whole file. */
            if (b.frequency > 20000) b.frequency = 20000;
            if (b.frequency < 20) b.frequency = 20;
        }
    }
    if (!valid_band(&b)) {
        if (!b.enabled)
            return 0; /* APO ignores OFF filters; exporters fill blank slots with Fc 0 Q 0 */
        return N_("range: 20..20000 Hz, -24..24 dB, Q 0.1..10");
    }
    if (p->count == PEQ_BANDS) return N_("more than 30 bands");
    p->bands[p->count++] = b;
    return 0;
}

int peq_parse(const char *text, unsigned size, peq_preset *out, peq_error *error) {
    peq_preset p;
    peq_default(&p);
    p.count = 0;
    p.bypass = 0;
    unsigned pos = 0, line = 0, preamp_line = 0;
    int scope = 1;          /* APO Channel: 1 both, 2 left, 3 right, as peq_band.enabled */
    double side[4] = { 0 }; /* Preamp under Channel: L or R */
    if (size > PEQ_FILE_LIMIT) return error_at(error, 1, N_("file exceeds 16384 bytes"));
    if (size >= 3 && (unsigned char)text[0] == 239 && (unsigned char)text[1] == 187 &&
        (unsigned char)text[2] == 191)
        pos = 3;
    while (pos < size) {
        char buf[PEQ_LINE_LIMIT + 1], *t[16];
        unsigned length = 0;
        ++line;
        while (pos < size && text[pos] != '\n') {
            if (length == PEQ_LINE_LIMIT)
                return error_at(error, line, N_("line exceeds 512 bytes"));
            if (!text[pos]) return error_at(error, line, N_("embedded NUL"));
            buf[length++] = text[pos++];
        }
        if (pos < size) ++pos;
        buf[length] = 0;
        int n = tokens(buf, t);
        if (!n) continue;
        if (n < 0) return error_at(error, line, N_("unsupported filter form"));
        if (!strcmp(t[0], "Preamp")) {
            double gain;
            if (n != 4 || strcmp(t[1], ":") || strcmp(t[3], "dB"))
                return error_at(error, line, N_("expected Preamp: <gain> dB"));
            if (!peq_number(t[2], &gain) || !between(gain, -60, 24))
                return error_at(error, line, N_("preamp outside -60..24 dB or invalid number"));
            if (scope == 1)
                p.preamp += gain;
            else
                side[scope] += gain;
            preamp_line = line;
            continue;
        }
        const char *bad = N_("unsupported command");
        if (!strcmp(t[0], "Channel"))
            bad = channel_line(t, n, &scope);
        else if (!strcmp(t[0], "Filter"))
            bad = filter_line(t, n, scope, &p);
        if (bad) return error_at(error, line, bad);
    }
    /* Per-channel preamps become the louder one's common preamp plus a balance that turns the other
     * down. */
    p.preamp += side[2] > side[3] ? side[2] : side[3];
    p.balance = side[3] - side[2];
    if (!between(p.preamp, -60, 24))
        return error_at(error, preamp_line, N_("summed preamp outside -60..24 dB"));
    if (!between(p.balance, -12, 12))
        return error_at(error, preamp_line, N_("L/R preamp differ by more than 12 dB"));
    p.automatic = preamp_line ? 2 : 1; /* the file's preamp, as if picked; without one, Auto */
    *out = p;                          /* Commit only after the complete file validates. */
    return 1;
}

int peq_import_file(const char *path, peq_preset *out, peq_error *error) {
    char *text = calloc(1, PEQ_FILE_LIMIT + 1);
    if (!text) return error_at(error, 1, N_("out of memory"));
    void *f = fopen(path, "rb");
    if (!f) {
        free(text);
        return error_at(error, 1, N_("cannot open file"));
    }
    unsigned n = fread(text, 1, PEQ_FILE_LIMIT + 1, f);
    int bad = ferror(f);
    if (fclose(f)) bad = 1;
    int ok = bad ? error_at(error, 1, N_("file read failed")) : peq_parse(text, n, out, error);
    /* A card file's Preamp: line is the exporter's, not a pick: Auto, until one is picked. A card
     * app's text (addon_eq.c) keeps it. */
    if (ok) out->automatic = 1;
    free(text);
    return ok;
}

int peq_load(const char *path, peq_preset *out) {
    struct {
        char magic[8];
        peq_preset preset;
    } file;
    void *f = fopen(path, "rb");
    if (!f) return 0;
    char extra;
    memset(file.magic, 0, sizeof(file.magic));
    peq_default(&file.preset); /* bands a v1 file lacks keep their defaults */
    unsigned n = fread(&file, 1, sizeof(file), f);
    int ok = fread(&extra, 1, 1, f) == 0 && !ferror(f);
    if (fclose(f)) ok = 0;
    /* Q2PEQ01 predates balance and held ten bands; Q2PEQ02 before 1.3.6 lacks automatic. */
    unsigned want =
        !memcmp(file.magic, "Q2PEQ01", 8) ? 8 + __builtin_offsetof(peq_preset, bands[10]) : 0;
    if (!memcmp(file.magic, "Q2PEQ02", 8)) want = n == sizeof(file) ? n : 8 + PEQ_PRESET_V2;
    if (!ok || !want || n != want || !peq_valid(&file.preset)) return 0;
    *out = file.preset;
    return 1;
}

/* magic (8 bytes) then data, fsynced under path.tmp and renamed over path. */
int peq_save_file(const char *path, const char *magic, const void *data, unsigned size) {
    char tmp[600];
    if (strlen(path) > 580) return 0;
    snprintf(tmp, sizeof(tmp), "%s.tmp", path);
    void *f = fopen(tmp, "wb");
    if (!f) return 0;
    int ok = fwrite(magic, 1, 8, f) == 8 && fwrite(data, 1, size, f) == size;
    if (fflush(f) || fsync(fileno(f))) ok = 0;
    if (fclose(f)) ok = 0;
    if (ok && !rename(tmp, path)) return 1;
    unlink(tmp);
    return 0;
}

int peq_save(const char *path, const peq_preset *p, int replace) {
    if (!peq_valid(p)) return 0;
    if (!replace) {
        if (!access(path, 0)) return 2;
        if (*__errno_location() != 2) return 0; /* only ENOENT means the name is free */
    }
    return peq_save_file(path, "Q2PEQ02", p, sizeof(*p));
}

/* The 3EQ's fixed filters at gain dB each: a 155 Hz low shelf, a peak at 900 Hz to cut or 1750 Hz
 * to boost (Listener's reading of Apple's AirPods EQ; Q 0.707 and the frequencies within its ranges
 * are Q2 Pod's choices), a 5 kHz high shelf. A zero gain is an identity band. */
void eq3_bands(peq_preset *p, const double gain[3]) {
    static const int types[3] = { 1, 0, 2 };
    static const double frequencies[3] = { 155, 1750, 5000 };
    memset(p, 0, sizeof(*p));
    p->count = 3;
    for (int i = 0; i < 3; ++i)
        p->bands[i] =
            (peq_band){ 1, types[i], i == 1 && gain[1] < 0 ? 900 : frequencies[i], gain[i], 0.707 };
}

static int eq_valid(const eq_state *s) {
    return s->mode >= EQ_OFF && s->mode <= EQ_PEQ && (s->hold == 0 || s->hold == 1) &&
           peq_valid(&s->peq) && peq_valid(&s->eq3) && s->eq3.count == 3;
}

/* Q2PEQ03, else a Q2PEQ01/02 preset from before 3EQ: its PEQ, on unless bypassed, and a flat 3EQ.
 */
int eq_load_from(const char *path, eq_state *s) {
    static const double flat[3];
    struct {
        char magic[8];
        eq_state s;
    } file;
    memset(s, 0, sizeof(*s));
    peq_default(&s->peq);
    eq3_bands(&s->eq3, flat);
    void *f = fopen(path, "rb");
    if (!f) return 0;
    char extra;
    memset(&file, 0, sizeof(file));
    unsigned n = fread(&file, 1, sizeof(file), f), v2 = 8 + 8 + 2 * PEQ_PRESET_V2;
    int ok = (n == sizeof(file) || n == v2) && fread(&extra, 1, 1, f) == 0 && !ferror(f);
    if (fclose(f)) ok = 0;
    /* 1.3.5's: presets without automatic, which the zeroed tail leaves 0. */
    if (n == v2) {
        peq_preset eq3;
        memcpy(&eq3, (char *)&file.s.peq + PEQ_PRESET_V2, sizeof(eq3));
        file.s.eq3 = eq3;
        memset((char *)&file.s.peq + PEQ_PRESET_V2, 0, sizeof(peq_preset) - PEQ_PRESET_V2);
    }
    if (ok && !memcmp(file.magic, "Q2PEQ03", 8) && eq_valid(&file.s)) {
        *s = file.s;
        return 1;
    }
    if (!peq_load(path, &s->peq)) return 0;
    s->mode = s->peq.bypass ? EQ_OFF : EQ_PEQ;
    return 1;
}
int eq_load(eq_state *s) { return eq_load_from(PEQ_ACTIVE, s); }

int eq_save_to(const char *path, const eq_state *s) {
    return eq_valid(s) && peq_save_file(path, "Q2PEQ03", s, sizeof(*s));
}
int eq_save(const eq_state *s) { return eq_save_to(PEQ_ACTIVE, s); }

/* What plays: the mode's preset, bypassed when Off, or with hold the 3EQ's preamp alone. Only PEQ
 * plays Auto (1: the player's per-rate cut), unless picked: never picked (0) is Auto, as the editor
 * takes it. 3EQ (0) and the hold keep their saved preamp. */
void eq_effective(const eq_state *s, peq_preset *out) {
    *out = s->mode == EQ_3 ? s->eq3 : s->peq;
    if (s->mode == EQ_PEQ ? !out->automatic : out->automatic == 1)
        out->automatic = s->mode == EQ_PEQ;
    out->bypass = s->mode == EQ_OFF && !s->hold;
    if (s->mode == EQ_OFF && s->hold) out->count = 0, out->preamp = s->eq3.preamp, out->balance = 0;
}

int peq_load_active(peq_preset *p) {
    eq_state s;
    int ok = eq_load(&s);
    eq_effective(&s, p);
    return ok;
}

/* The preamp, linear, on every channel, then balance turning one side down. */
static void level(peq_engine *e, double gain, double balance) {
    for (int ch = 0; ch < PEQ_CHANNELS; ++ch) e->gain[ch] = gain;
    if (balance > 0) e->gain[0] *= pow(10, -balance / 20);
    if (balance < 0) e->gain[1] *= pow(10, balance / 20);
}

/* RBJ peaking and Q-form shelves. All design work is outside the PCM callback. */
int peq_compile(const peq_preset *p, int rate, peq_engine *out) {
    peq_engine e;
    memset(&e, 0, sizeof(e));
    if (!peq_valid(p) || rate < 8000 || rate > 384000) return 0;
    level(&e, pow(10, p->preamp / 20), p->balance);
    e.bypass = p->bypass;
    for (int i = 0; i < PEQ_BANDS; ++i) {
        e.c[i].b0 = 1;
        if (i >= p->count || !p->bands[i].enabled || !p->bands[i].gain) continue;
        e.used = i + 1;
        if (p->bands[i].enabled > 1) e.only[i] = p->bands[i].enabled - 1;
        const peq_band *b = &p->bands[i];
        if (b->frequency >= rate * 0.5)
            continue; /* not representable at this rate; skip only this band */
        double a = pow(10, b->gain / 40), w = 6.283185307179586 * b->frequency / rate;
        double c = cos(w), alpha = sin(w) / (2 * b->q), r = 2 * __builtin_sqrt(a) * alpha;
        double b0, b1, b2, a0, a1, a2;
        if (!b->type) {
            /* clang-format off */
            b0 = 1 + alpha * a; b1 = -2 * c; b2 = 1 - alpha * a;
            a0 = 1 + alpha / a; a1 = -2 * c; a2 = 1 - alpha / a;
            /* clang-format on */
        } else if (b->type == 1) {
            b0 = a * ((a + 1) - (a - 1) * c + r);
            b1 = 2 * a * ((a - 1) - (a + 1) * c);
            b2 = a * ((a + 1) - (a - 1) * c - r);
            a0 = (a + 1) + (a - 1) * c + r;
            a1 = -2 * ((a - 1) + (a + 1) * c);
            a2 = (a + 1) + (a - 1) * c - r;
        } else {
            b0 = a * ((a + 1) + (a - 1) * c + r);
            b1 = -2 * a * ((a - 1) + (a + 1) * c);
            b2 = a * ((a + 1) + (a - 1) * c - r);
            a0 = (a + 1) - (a - 1) * c + r;
            a1 = 2 * ((a - 1) - (a + 1) * c);
            a2 = (a + 1) - (a - 1) * c - r;
        }
        /* A fractional Hz just below Nyquist can round a pole onto the unit circle.
         * Leave that band at identity too. Test the coefficients that will actually run. */
        peq_coeff q = { b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0 };
        if (__builtin_fabs(q.a2) < 1 && __builtin_fabs(q.a1) < 1 + q.a2) e.c[i] = q;
    }
    *out = e;
    return 1;
}

/* |H|^2 of the engine's left and right chains, without preamp or balance. */
static void response_at(const peq_engine *e, double c1, double s1, double *l, double *r) {
    double c2 = 2 * c1 * c1 - 1, s2 = 2 * s1 * c1;
    *l = *r = 1;
    for (int i = 0; i < e->used; ++i) { /* bands past used are identity */
        const peq_coeff *q = &e->c[i];
        double nr = q->b0 + q->b1 * c1 + q->b2 * c2, ni = q->b1 * s1 + q->b2 * s2;
        double dr = 1 + q->a1 * c1 + q->a2 * c2, di = q->a1 * s1 + q->a2 * s2;
        double m = (nr * nr + ni * ni) / (dr * dr + di * di);
        if (e->only[i] != 2) *l *= m; /* only: 1 left, 2 right */
        if (e->only[i] != 1) *r *= m;
    }
}

void peq_response(const peq_engine *e, int rate, double f, double *l, double *r) {
    double w = 6.283185307179586 * f / rate;
    response_at(e, cos(w), sin(w), l, r);
}

typedef struct {
    double power, cosine;
} peq_peak;

static void check_peak(const peq_engine *e, peq_peak top[2], double c, double s) {
    double power[2];
    response_at(e, c, s, &power[0], &power[1]);
    for (int ch = 0; ch < 2; ++ch)
        if (power[ch] > top[ch].power) top[ch] = (peq_peak){ power[ch], c };
}

/* The loudest |H|^2 of e (p compiled at rate), either channel, at least 1 (Auto never boosts) and
 * at most 60 dB. Includes DC, Nyquist and each band's centre: near Nyquist a peak can be narrower
 * than the grid. shortcut: sampled steady-state peaks, not a transient or intersample bound. */
static double peak(const peq_engine *e, const peq_preset *p, int rate) {
    double nyquist = rate * 0.5;
    if (!e->used) return 1;
    peq_peak top[2] = { { 1, 1 }, { 1, 1 } };
    check_peak(e, top, 1, 0);
    check_peak(e, top, -1, 0);
    double low = 1, high = 1;
    for (int k = 0; k < e->used; ++k) {
        const peq_band *b = &p->bands[k];
        if (!b->enabled || !b->gain || b->frequency >= nyquist) continue;
        double w = 6.283185307179586 * b->frequency / rate, c = cos(w), s = sin(w);
        check_peak(e, top, c, s);
        if (!(s > 0)) continue;
        double t = c > 0 ? s / (1 + c) : (1 - c) / s;
        if (t < low) low = t;
        if (t > high) high = t;
    }
    /* Sweep in tan(w/2), the frequency axis of the biquad design. Equal
     * ratios here resolve bands just below Nyquist as well as near DC.
     * Include six octaves beyond the corners for broad low-Q shelves. */
    double t = low / 64;
    while (t < high * 64) {
        double scale = 1 / (1 + t * t);
        check_peak(e, top, (1 - t * t) * scale, 2 * t * scale);
        t *= 1.01;
    }
    /* A resonant shelf peaks away from its centre. In x = (tan(w/2) / tan(w0/2))^2
     * its two extrema solve x + 1/x = 2h. Check the whole chain at the maximum. */
    for (int i = 0; i < e->used; ++i) {
        const peq_band *b = &p->bands[i];
        if (!b->type || !b->enabled || !b->gain || b->frequency >= nyquist || b->q * b->q <= 0.5)
            continue;
        double a = pow(10, b->gain / 40), h = (a + 1 / a) / (2 - 1 / (b->q * b->q));
        double x = h + __builtin_sqrt(h * h - 1);
        if ((b->type == 1) == (b->gain > 0)) x = 1 / x; /* low boost or high cut */
        double c = cos(6.283185307179586 * b->frequency / rate), u = 1 + c, v = x * (1 - c);
        check_peak(e, top, (u - v) / (u + v), 2 * __builtin_sqrt(u * v) / (u + v));
    }
    /* Overlapping bands can peak between centres. Refine each channel's loudest point
     * in cos(w). A step proportional to sin²(w) narrows with the bands at both ends. */
    for (int ch = 0; ch < 2; ++ch) {
        if (ch && top[0].cosine == top[1].cosine) break;
        double c = top[ch].cosine, step = (1 - c * c) / 32;
        for (int k = 0; k < 12 && step > 0; ++k) {
            double lo = top[ch].cosine - step, hi = top[ch].cosine + step;
            check_peak(e, top, lo, __builtin_sqrt(1 - lo * lo));
            check_peak(e, top, hi, __builtin_sqrt(1 - hi * hi));
            step *= 0.5;
        }
    }
    double best = top[0].power > top[1].power ? top[0].power : top[1].power;
    return best < 1.0000230261 ? 1 : best > 1e6 ? 1e6 : best; /* under 0.0001 dB is none */
}

double peq_auto(const peq_preset *p, int rate) {
    peq_engine e;
    if (!peq_compile(p, rate, &e)) return p->preamp;
    double v = peak(&e, p, rate);
    return v > 1 ? -decibels(v) : 0; /* no boost: +0, not -0.0 on screen */
}

/* The player's engine: Auto (1) takes the cut for this rate's own response, from the coefficients
 * just designed, in place of the saved number (the editor's 48 kHz figure). */
static int prepare(const peq_preset *p, int rate, peq_engine *e) {
    if (!peq_compile(p, rate, e)) return 0;
    if (p->automatic == 1) level(e, pow(peak(e, p, rate), -0.5), p->balance);
    return 1;
}

void peq_reset(peq_dsp *d, int rate, int channels, const peq_preset *p) {
    memset(d, 0, sizeof(*d));
    d->rate = rate;
    d->channels = channels;
    d->ramp_length = rate / 50; /* 20 ms */
    if (!prepare(p, rate, &d->current)) d->current.bypass = 1;
}

/* Identity coefficients: with zero memory the band passes x through unchanged. */
static inline __attribute__((always_inline)) int identity(const peq_coeff *c) {
    return c->b0 == 1 && !c->b1 && !c->b2 && !c->a1 && !c->a2;
}

/* Multiply the change in a band's input by H (or 1/H for an old section).
 * Work at cos(w) = c, storing the imaginary part divided by sin(w). This
 * cancels the small sin(w) in the state rotation near DC and Nyquist. */
static void transfer(const peq_coeff *p, double c, double s2, int undo, double *r, double *j) {
    double nr = p->b1 + (p->b0 + p->b2) * c, ni = p->b0 - p->b2;
    double dr = p->a1 + (1 + p->a2) * c, di = 1 - p->a2;
    double den = undo ? nr * nr + s2 * ni * ni : dr * dr + s2 * di * di;
    if (!(den > 0)) {
        *r = *j = 0;
        return;
    }
    double re = (nr * dr + s2 * ni * di) / den;
    double im = (undo ? nr * di - ni * dr : ni * dr - nr * di) / den;
    double out = re * *r - s2 * im * *j;
    *j = re * *j + im * *r;
    *r = out;
}

static const peq_coeff *applied(const peq_engine *e, int i, int ch) {
    return (e->only[i] && e->only[i] != ch + 1) || identity(&e->c[i]) ? 0 : &e->c[i];
}

/* Use the pending delays to plan how to carry each band's memory at
 * the start of the fade. Changed sections start at rest. After one
 * upstream edit, estimate the input change at a resonator's centre. */
static void plan_carry(const peq_engine *old, peq_engine *next, int ch) {
    const peq_coeff *from = 0, *to = 0;
    for (int i = 0; i < next->used && i < old->used; ++i) {
        const peq_coeff *a = applied(old, i, ch), *b = applied(next, i, ch);
        if (!a && !b) continue;
        if (!a || !b || a->b0 != b->b0 || a->b1 != b->b1 || a->b2 != b->b2 || a->a1 != b->a1 ||
            a->a2 != b->a2) {
            if (from || to) break; /* multiple edits: warm the rest in the fade */
            from = a, to = b;
            continue;
        }
        double *z = next->z[ch][i];
        if (!from && !to) {
            z[0] = 1; /* unchanged input, including a preamp-only edit */
            continue;
        }
        /* Only RBJ peaks have b1 == a1. Skip shelves, real poles and
         * peaks that decay as fast as either edited resonance. */
        if (a->b1 != a->a1 || a->a1 * a->a1 >= 4 * a->a2 || (from && from->a2 >= a->a2) ||
            (to && to->a2 >= a->a2))
            continue;
        double c = -a->a1 / (1 + a->a2), s2 = 1 - c * c, r = 1, j = 0;
        if (to) transfer(to, c, s2, 0, &r, &j);
        /* A notch starts cold. Let the following peak warm up with it
         * if its centre falls inside the notch's half-power band. */
        double cap = r * r + s2 * j * j;
        if (to && to->b1 == to->a1 && cap < 0.5) continue;
        /* Never amplify to undo a cut. Limit any boost to what the
         * new section supplies and the new preamp takes back. */
        double limit = old->gain[ch] / next->gain[ch];
        /* Keep the dip on the far side of a resonant shelf boost. */
        int dip = cap < 1 && to && to->b0 > 1 && to->b1 != to->a1;
        if (dip) {
            if (limit < 1) cap *= limit * limit;
        } else {
            if (cap > limit * limit) cap = limit * limit;
            if (cap < 1) cap = 1;
        }
        if (from) transfer(from, c, s2, 1, &r, &j);
        double power = r * r + s2 * j * j;
        if (!__builtin_isfinite(power)) continue;
        double scale = power > cap ? __builtin_sqrt(cap / power) : 1;
        z[0] = r * scale, z[1] = j * scale;
    }
}

int peq_update(peq_dsp *d, const peq_preset *p) {
    if (d->channels < 1 || d->channels > PEQ_CHANNELS || !prepare(p, d->rate, &d->pending))
        return 0;
    const peq_engine *old = d->ramp ? &d->next : &d->current;
    if (!old->bypass && !d->pending.bypass)
        for (int ch = 0; ch < d->channels; ++ch) plan_carry(old, &d->pending, ch);
    d->waiting = 1; /* Latest complete update wins; never interrupt an in-flight crossfade. */
    return 1;
}

/* One band's step, transposed direct form II. Flush |y| < ~2e-34 to zero: decaying tails would
 * otherwise reach denormals, which MIPS FPUs trap on. */
static inline __attribute__((always_inline)) double biquad(const peq_coeff *c, double *z,
                                                           double x) {
    double y = c->b0 * x + z[0] + 1e-18 - 1e-18;
    z[0] = c->b1 * x - c->a1 * y + z[1];
    z[1] = c->b2 * x - c->a2 * y;
    return y;
}

/* Identity bands with zero memory stay idle until an update. Either side
 * of a slide can set draining when a band could fall idle mid-block. */
static int live(peq_engine *e, int *list, int *draining, int channels) {
    if (e->bypass) return 0;
    int n = 0;
    for (int i = 0; i < e->used; ++i) {
        if (identity(&e->c[i])) {
            int ch = 0;
            while (ch < PEQ_CHANNELS && !e->z[ch][i][0] && !e->z[ch][i][1]) ++ch;
            if (ch == PEQ_CHANNELS) continue;
            *draining = 1;
        }
        /* Drop delays carried from a shared version once per block. */
        if (e->only[i])
            for (int ch = 0; ch < channels; ++ch)
                if (ch + 1 != e->only[i]) e->z[ch][i][0] = e->z[ch][i][1] = 0;
        list[n++] = i;
    }
    return n;
}

/* A single frame or the last two samples of an identity's memory. */
static double sample(peq_engine *e, double x, int ch) {
    if (e->bypass) return x;
    for (int i = 0; i < e->used; ++i) {
        const peq_coeff *c = &e->c[i];
        double *z = e->z[ch][i];
        /* The other channel's band: drop memory carried from a both-channel version. */
        if (e->only[i] && e->only[i] != ch + 1) {
            z[0] = z[1] = 0;
            continue;
        }
        /* Still checked per sample: a band can drain to idle mid-block. */
        if (identity(c) && !z[0] && !z[1]) continue;
        x = biquad(c, z, x);
    }
    return x * e->gain[ch]; /* after the cascade, so filter memory is independent of preamp */
}

/* One band's coefficients and two adjacent channels' delays. */
typedef struct {
    peq_coeff c;
    double z[2][2];
} pair;

static inline __attribute__((always_inline)) pair take(const peq_engine *e, int i, int start) {
    return (pair){ e->c[i],
                   { { e->z[start][i][0], e->z[start][i][1] },
                     { e->z[start + 1][i][0], e->z[start + 1][i][1] } } };
}

static inline __attribute__((always_inline)) void keep(peq_engine *e, int i, int start,
                                                       const pair *p) {
    for (int ch = 0; ch < 2; ++ch)
        e->z[start + ch][i][0] = p->z[ch][0], e->z[start + ch][i][1] = p->z[ch][1];
}

/* The band's step on the stereo frame at t. */
static inline __attribute__((always_inline)) void frame(pair *p, double *t) {
    t[0] = biquad(&p->c, p->z[0], t[0]), t[1] = biquad(&p->c, p->z[1], t[1]);
}

/* Stacked high-Q shelves can exceed float range even after Auto's cut.
 * Keep the whole frame within play()'s input range before narrowing it.
 * The room measures products of powers, so even large finite floats can
 * overflow. Ordinary peaks above full scale still reach the final limiter. */
static const double pcm_peak = 1e6 - 1;
static void trim_frame(float *audio, double *v, int channels) {
    double peak = 0;
    for (int i = 0; i < channels; ++i) {
        if (!__builtin_isfinite(v[i])) v[i] = 0;
        if (__builtin_fabs(v[i]) > peak) peak = __builtin_fabs(v[i]);
    }
    double gain = peak > pcm_peak ? pcm_peak / peak : 1;
    for (int i = 0; i < channels; ++i) {
        double x = v[i] * gain;
        /* A one-sided boost can take its quiet companion into denormals.
         * Allow for interpolation and FFT coefficients in the room
         * and the final limiter, whose gain can fall to 1e-6. */
        audio[i] = gain < 1 && __builtin_fabs(x) < 1e-20 ? 0 : (float)x;
    }
}

static inline __attribute__((always_inline)) void pcm_frame(float *audio, double *v, int channels) {
    for (int ch = 0; ch < channels; ++ch) {
        if (!(__builtin_fabs(v[ch]) <= pcm_peak)) {
            trim_frame(audio, v, channels);
            return;
        }
        audio[ch] = (float)v[ch];
    }
}

/* One channel at a time. Keep the coefficients and delays in registers.
 * With a second band, run it a frame behind the first on the previous result. */
static void channel_bands(peq_engine *e, int i, int j, double *t, unsigned run, int channels,
                          int ch) {
    double *z = e->z[ch][i];
    peq_coeff c = e->c[i];
    double state[2] = { z[0], z[1] };
    double *x = t + ch;
    if (j < 0) {
        for (unsigned k = 0; k < run; ++k) {
            double *v = x + k * channels;
            *v = biquad(&c, state, *v);
        }
    } else {
        peq_coeff b = e->c[j];
        double *w = e->z[ch][j];
        double second[2] = { w[0], w[1] };
        double prev = biquad(&c, state, *x);
        for (unsigned k = 1; k < run; ++k) {
            double *v = x + k * channels;
            double y = biquad(&c, state, *v);
            v[-channels] = biquad(&b, second, prev);
            prev = y;
        }
        x[(run - 1) * channels] = biquad(&b, second, prev);
        w[0] = second[0], w[1] = second[1];
    }
    z[0] = state[0], z[1] = state[1];
}

/* The X2000 takes five cycles for a multiply or add. Step two channels
 * together, with a second band a frame behind, for four independent
 * chains. Inlining keeps the stride constant for ordinary stereo. */
static inline __attribute__((always_inline)) void
together(peq_engine *e, int i, int other, double *t, unsigned run, int channels, int ch) {
    pair p = take(e, i, ch);
    double *x = t + ch;
    if (other < 0) {
        for (unsigned j = 0; j < run; ++j) frame(&p, x + j * channels);
    } else {
        pair q = take(e, other, ch);
        frame(&p, x);
        for (unsigned j = 1; j < run; ++j) {
            frame(&p, x + j * channels);
            frame(&q, x + (j - 1) * channels);
        }
        frame(&q, x + (run - 1) * channels);
        keep(e, other, ch, &q);
    }
    keep(e, i, ch, &p);
}

/* On a single stream a third section can run two frames behind the
 * first. This keeps three independent chains busy and saves a pass. */
static __attribute__((noinline)) void mono_three(peq_engine *e, int i, int j, int k, double *t,
                                                 unsigned run) {
    pair a = take(e, i, 0), b = take(e, j, 0), c = take(e, k, 0);
    double x = biquad(&a.c, a.z[0], t[0]);
    double y = biquad(&b.c, b.z[0], x);
    x = biquad(&a.c, a.z[0], t[1]);
    for (unsigned m = 2; m < run; ++m) {
        t[m - 2] = biquad(&c.c, c.z[0], y);
        y = biquad(&b.c, b.z[0], x);
        x = biquad(&a.c, a.z[0], t[m]);
    }
    t[run - 2] = biquad(&c.c, c.z[0], y);
    t[run - 1] = biquad(&c.c, c.z[0], biquad(&b.c, b.z[0], x));
    keep(e, i, 0, &a);
    keep(e, j, 0, &b);
    keep(e, k, 0, &c);
}

/* Pair consecutive bands without changing any channel's filter order.
 * On mono, left and shared bands form one cascade and right bands do
 * nothing. On a wider stream, pair channels and handle any odd one last. */
static void cascade(peq_engine *e, const int *list, int n, double *t, unsigned run, int channels) {
    for (int k = 0; k < n;) {
        int i = list[k++], only = e->only[i];
        if (channels == 1) {
            if (only == 2) continue;
            while (k < n && e->only[list[k]] == 2) ++k;
            /* With four bands left, two pairs avoid a final pass for just one. */
            if (run >= 3 && n - k != 3 && k + 1 < n && e->only[list[k + 1]] != 2) {
                mono_three(e, i, list[k], list[k + 1], t, run);
                k += 2;
            } else
                channel_bands(e, i, k < n ? list[k++] : -1, t, run, 1, 0);
            continue;
        }
        int other = k < n ? list[k] : -1;
        if (other >= 0 && only == e->only[other]) {
            ++k;
        } else if (only && other >= 0 && e->only[other]) {
            /* Adjacent bands on opposite ears run independently. */
            ++k;
            int left = only == 1 ? i : other, right = only == 1 ? other : i;
            pair l = take(e, left, 0), r = take(e, right, 0);
            for (unsigned m = 0; m < run; ++m) {
                t[channels * m] = biquad(&l.c, l.z[0], t[channels * m]);
                t[channels * m + 1] = biquad(&r.c, r.z[1], t[channels * m + 1]);
            }
            keep(e, left, 0, &l);
            keep(e, right, 0, &r);
            continue;
        } else {
            other = -1;
        }
        if (only)
            channel_bands(e, i, other, t, run, channels, only - 1);
        else if (channels == 2)
            together(e, i, other, t, run, 2, 0);
        else {
            int ch = 0;
            for (; ch + 1 < channels; ch += 2) together(e, i, other, t, run, channels, ch);
            if (ch < channels) channel_bands(e, i, other, t, run, channels, ch);
        }
    }
}

static inline double input_sample(double x) { return __builtin_isfinite(x) ? x : 0; }

static inline __attribute__((always_inline)) double progress(int length, int left, int fade) {
    double mix = (double)(length - left + 1) / length;
    if (fade) mix *= mix * (3 - 2 * mix);
    return mix;
}

static inline double blend(double y, double z, double mix, int fade) {
    return fade ? (1 - mix) * y + z : y + (z - y) * mix;
}

/* The active engines stay the same through this block. Keep both sides
 * of a slide in double until after the mix and common peak check. */
static unsigned process_block(peq_dsp *d, float *audio, unsigned frames) {
    int channels = d->channels, ramp = d->ramp;
    int cur[PEQ_BANDS], nxt[PEQ_BANDS], draining = 0;
    int single = frames == 1 && !ramp;
    int nc = single ? 0 : live(&d->current, cur, &draining, channels);
    int nn = ramp ? live(&d->next, nxt, &draining, channels) : 0;
    /* An identity can drain mid-run. At the 60 dB preamp limit a cold
     * cascade can ring above full scale, so fade into its input instead. */
    int fade = d->fade_input && nn > 1;
    if (draining || single) {
        /* An identity shifts its last two delays out in two frames.
         * Keep a cold input fade on the same curve for the whole block. */
        if (!fade && frames > 2) frames = 2;
        for (unsigned i = 0; i < frames; ++i, audio += channels) {
            double v[PEQ_CHANNELS];
            double mix = ramp ? progress(d->ramp_length, ramp - i, fade) : 0;
            for (int ch = 0; ch < channels; ++ch) {
                double x = input_sample(audio[ch]);
                double y = sample(&d->current, x, ch);
                if (ramp) {
                    double z = sample(&d->next, fade ? x * mix : x, ch);
                    y = blend(y, z, mix, fade);
                }
                v[ch] = y;
            }
            pcm_frame(audio, v, channels);
        }
        return frames;
    }
    unsigned processed = frames;

    /* Fit 64 stereo frames, or both halves of a slide. A cold start also
     * stores one weight per frame for the input fade and the final mix. */
    enum { SAMPLES = 128 };
    double t[SAMPLES];
    peq_engine *e = &d->current;
    double left = e->gain[0], right = e->gain[1];
    unsigned limit = (ramp ? SAMPLES / 2 : SAMPLES) / channels;
    double *next = t + SAMPLES / 2, weight[SAMPLES / 2];
    for (unsigned run; frames; frames -= run, audio += run * channels) {
        run = frames < limit ? frames : limit;
        if (channels == 2) {
            for (unsigned i = 0; i < run; ++i) {
                t[2 * i] = input_sample(audio[2 * i]);
                t[2 * i + 1] = input_sample(audio[2 * i + 1]);
            }
        } else if (channels > 2) {
            for (unsigned i = 0; i < run; ++i)
                for (int ch = 0; ch < channels; ++ch)
                    t[i * channels + ch] = input_sample(audio[i * channels + ch]);
        } else {
            for (unsigned i = 0; i < run; ++i) t[i] = input_sample(audio[i]);
        }
        if (fade) {
            for (unsigned i = 0; i < run; ++i) {
                weight[i] = progress(d->ramp_length, ramp - i, 1);
                for (int ch = 0; ch < channels; ++ch)
                    next[i * channels + ch] = t[i * channels + ch] * weight[i];
            }
        } else if (ramp)
            memcpy(next, t, sizeof(*t) * run * channels);
        if (nc) cascade(e, cur, nc, t, run, channels);
        if (ramp) {
            if (nn) cascade(&d->next, nxt, nn, next, run, channels);
            for (unsigned i = 0; i < run; ++i) {
                double mix = fade ? weight[i] : progress(d->ramp_length, ramp, 0);
                --ramp;
                double *v = t + i * channels;
                for (int ch = 0; ch < channels; ++ch) {
                    double y = v[ch], z = next[i * channels + ch];
                    if (!e->bypass) y *= e->gain[ch];
                    if (!d->next.bypass) z *= d->next.gain[ch];
                    v[ch] = blend(y, z, mix, fade);
                }
                pcm_frame(audio + i * channels, v, channels);
            }
        } else if (channels == 2) {
            for (unsigned i = 0; i < run; ++i) {
                double l = t[i * 2] * left, r = t[i * 2 + 1] * right;
                if (__builtin_fabs(l) <= pcm_peak && __builtin_fabs(r) <= pcm_peak)
                    audio[i * 2] = (float)l, audio[i * 2 + 1] = (float)r;
                else
                    trim_frame(audio + 2 * i, (double[]){ l, r }, 2);
            }
        } else if (channels == 1) {
            for (unsigned i = 0; i < run; ++i) {
                double v = t[i] * left;
                pcm_frame(audio + i, &v, 1);
            }
        } else {
            for (unsigned i = 0; i < run; ++i) {
                double *v = t + i * channels;
                for (int ch = 0; ch < channels; ++ch) {
                    double x = v[ch] * e->gain[ch];
                    if (!(__builtin_fabs(x) <= pcm_peak)) {
                        /* Only an overload needs the whole frame at double precision. */
                        for (int j = 0; j < channels; ++j) v[j] *= e->gain[j];
                        trim_frame(audio + i * channels, v, channels);
                        break;
                    }
                    audio[i * channels + ch] = (float)x;
                }
            }
        }
    }
    return processed;
}

void peq_process(peq_dsp *d, float *audio, unsigned frames) {
    if (!audio || d->channels < 1 || d->channels > PEQ_CHANNELS) return;
    while (frames) {
        if (!d->ramp && d->waiting) {
            d->next = d->pending;
            d->waiting = 0;
            d->ramp = d->ramp_length;
            /* The old path keeps playing until this frame, even for a
             * queued edit. Rotate its latest delays by the planned change.
             * For a peak at its centre z0 is the resonant sample and -z1
             * the preceding one. Other frequencies give an estimate. */
            d->fade_input = !d->next.bypass && d->next.gain[0] <= .001 && d->next.gain[1] <= .001;
            for (int b = 0; b < d->next.used; ++b) {
                const peq_coeff *q = &d->next.c[b];
                double c = -q->a1 / (1 + q->a2);
                for (int ch = 0; ch < d->channels; ++ch) {
                    double *z = d->next.z[ch][b], r = z[0], j = z[1];
                    const double *v = d->current.z[ch][b];
                    if (!r && !j) continue;
                    d->fade_input = 0;
                    z[0] = r * v[0] + j * (v[1] + c * v[0]);
                    z[1] = r * v[1] - j * (v[0] + c * v[1]);
                }
            }
        }
        if (!d->ramp && d->current.bypass) return; /* bit-exact steady bypass */
        /* A queued edit starts on the very next frame, even in this read. */
        unsigned ramp = d->ramp, n = ramp && ramp < frames ? ramp : frames;
        n = process_block(d, audio, n);
        audio += n * d->channels;
        frames -= n;
        if (ramp) {
            d->ramp -= n;
            if (!d->ramp) d->current = d->next;
        }
    }
}

double decibels(double power) {
    return 10 * log(power) / 2.302585092994046;
} /* no log10 in demo's GOT */

long long now_ns(void) {
    struct {
        long s, ns;
    } t;                          /* struct timespec */
    clock_gettime(1, (void *)&t); /* CLOCK_MONOTONIC: the same clock in hciplayer and demo */
    return t.s * 1000000000LL + t.ns;
}
unsigned long long now_ms_on(int clock) { /* not now_ns() / 1e6: no __udivdi3 here */
    struct {
        long s, ns;
    } t = { 0 }; /* struct timespec */
    clock_gettime(clock, (void *)&t);
    return (unsigned long long)(unsigned)t.s * 1000 + (unsigned)t.ns / 1000000;
}
/* CLOCK_MONOTONIC, a source's at= clock and the press stamp's on both sides */
unsigned long long now_ms(void) { return now_ms_on(1); }
