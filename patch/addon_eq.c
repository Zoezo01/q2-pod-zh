/* Card apps' EQ (addon.c's apps, the caps word "eq"): a running app sets the EQ, or reads it, in
 * /tmp/q2-<id>.eq, written whole (temp + rename): "<seq>" on its first line (1 to EQ_SEQ - 1 bytes
 * of [0-9A-Za-z], new for every request), then "get" (nothing changes), "on" (the PEQ plays, as the
 * EQ page's Advanced switch turned on), "off" (no EQ plays; the PEQ is kept), each with a line end
 * after it or none, or else a preset in the card EQ folder's text (peq_parse, PEQ_FILE_LIMIT bytes
 * at most), which plays at once as the EQ page's Apply does (peq_ui.c eq_set: what EQ per Output
 * files for the output playing). The answer goes to .eq.done, written whole: "<seq> ok", then
 * "mode off|3eq|peq" (what plays) and the PEQ as text (eq_text), whether it plays or not; or
 * "<seq> error <why>", a preset's "line N: <peq_parse's reason>", and nothing changed.
 * addon_eq_poll, in a running app's poll (addon.c poll_one, every ADDON_POLL_MS), reads the file's
 * first EQ_SEQ bytes, and the whole file once when those are new for the app's slot; a seq the
 * .done answers already (demo restarted, /tmp kept) is taken as done, and a first line that isn't a
 * seq is never answered. One request at a time: one replaced before it was read is never answered.
 * ponytail: each change saves PEQ_ACTIVE on the data partition, fsynced, as the page's Apply does,
 * since the player reads only that file: at most once an ADDON_POLL_MS for each app, so a phone's
 * drag of a minute writes it 120 times. A RAM-only preview would need the player to read another
 * file.
 * "dsp get" and "dsp set" (the caps word "dsp") share the file and its answers: dsp_request. */
#include "navigation.h"

#define EQ_SEQ 24 /* a seq's bytes and its line end */
/* The whole request as state_read keeps it: the seq's line, then enough for peq_parse to see a
 * preset over PEQ_FILE_LIMIT, with state_read's newline before and NUL after. The answer is built
 * there after: under 4 KB (30 bands' lines of 107 bytes at most, a Channel line before each). */
#define EQ_RAW (EQ_SEQ + PEQ_FILE_LIMIT + 3)
#define EQ_TMP "/tmp/q2-eq.tmp"

/* Each app's request as last read, its first EQ_SEQ bytes hashed; 0 none. */
static unsigned eq_seen[APPS_MAX] __attribute__((section(".scratch")));

/* body is word, a line end after it or none */
static int is(const char *body, const char *word) {
    unsigned k = strlen(word);
    return !strncmp(body, word, k) &&
           (!body[k] || !strcmp(body + k, "\n") || !strcmp(body + k, "\r\n"));
}

/* v in the fewest digits that read back as v (peq_number), so the text holds the preset exactly:
 * 17 always do. */
static void num(char *out, unsigned size, double v) {
    double back;
    for (int digits = 15; digits <= 17; ++digits) {
        snprintf(out, size, "%.*g", digits, v);
        if (peq_number(out, &back) && back == v) return;
    }
}

/* p as the card EQ folder's text, which peq_parse reads back to the same preset: no Preamp line is
 * Auto; a balance is Channel: L and R preamps after the common one, the side turned down below 0
 * and the other at 0; a band on one side comes under its Channel:, and every band has its Q, so a
 * shelf (LSC, HSC) keeps its frequency as it stands. ponytail: Auto with a balance has no text of
 * its own, as any Preamp line is a picked preamp, so it is written as its 48 kHz cut, the EQ page's
 * figure, and reads back picked; a word for Auto in the format would keep it. */
static int eq_text(const peq_preset *p, char *out, unsigned size) {
    static const char *const types[] = { "PK", "LSC", "HSC" };
    static const char *const sides[] = { 0, "all", "L", "R" }; /* by peq_band.enabled */
    char a[32], b[32], c[32];
    int n = 0, scope = 1;
    if (p->automatic == 2 || p->balance) {
        num(a, sizeof a, p->automatic == 2 ? p->preamp : peq_auto(p, 48000));
        n += snprintf(out + n, size - n, "Preamp: %s dB\n", a);
    }
    if (p->balance) {
        num(a, sizeof a, p->balance > 0 ? -p->balance : 0);
        num(b, sizeof b, p->balance < 0 ? p->balance : 0);
        n += snprintf(out + n, size - n,
                      "Channel: L\nPreamp: %s dB\nChannel: R\nPreamp: %s dB\nChannel: all\n", a, b);
    }
    for (int i = 0; i < p->count; ++i) {
        const peq_band *x = &p->bands[i];
        if (x->enabled && x->enabled != scope) /* an OFF band is no side's */
            n += snprintf(out + n, size - n, "Channel: %s\n", sides[scope = x->enabled]);
        num(a, sizeof a, x->frequency), num(b, sizeof b, x->gain), num(c, sizeof c, x->q);
        n += snprintf(out + n, size - n, "Filter %d: %s %s Fc %s Hz Gain %s dB Q %s\n", i + 1,
                      x->enabled ? "ON" : "OFF", types[x->type], a, b, c);
    }
    return n;
}

/* The "dsp" capability shares the request file and seq with EQ. Its own commands never
 * replace the curve or change the EQ switch. Use the same choices as a saved preset:
 * zero keeps the current value, a choice is its Playback value plus one. */
static const char *const smart[] = { "off", "on", "auto", 0 };
static const char *const dynamics[] = { "off", "low", "high", "auto", 0 };
static const char *const crossfeed[] = { "off", "low", "medium", "high", 0 };
static const char *const surround[] = { "off", "on", "paused", 0 };

static int pick(unsigned char *choice, const char *value, const char *const names[]) {
    if (*choice) return 0; /* duplicate */
    for (int i = 0; names[i]; ++i)
        if (!strcmp(value, names[i])) {
            *choice = (unsigned char)(i + 1);
            return 1;
        }
    return 0;
}

static int dsp_setting(peq_preset *p, char *key) {
    char *value = strstr(key, "=");
    if (!value) return 0;
    *value++ = 0;
    if (!strcmp(key, "smart")) return pick(&p->width_mode, value, smart);
    if (!strcmp(key, "dynamics")) return pick(&p->dynamics, value, dynamics);
    if (!strcmp(key, "crossfeed")) return pick(&p->crossfeed, value, crossfeed);
    if (!strcmp(key, "surround")) return pick(&p->surround, value, surround);
    if (strcmp(key, "width") || p->width || *value < '1' || *value > '9') return 0;
    char *end;
    long percent = strtol(value, &end, 10);
    if (*end || percent < 50 || percent > 150 || percent % 5) return 0;
    p->width = (unsigned char)(width_id((percent - 50) / 5) + 1);
    return 1;
}

static const char *dsp_request(char *body, unsigned len, peq_preset *p) {
    const char *bad = "Invalid DSP request";
    if (line_end(body) != body + len) return bad; /* extra line or embedded NUL */
    if (!strcmp(body, "dsp get")) return 0;
    if (strncmp(body, "dsp set ", 8)) return bad;
    *p = (peq_preset){ 0 }; /* output_gain always stays at Keep current */
    for (char *key = body + 8, *next; key; key = next) {
        next = strstr(key, " ");
        if (next) *next++ = 0;
        if (!dsp_setting(p, key)) return bad;
    }
    if (p->surround == SURROUND_PAUSED + 1 &&
        !(p->crossfeed ? p->crossfeed - 1 : pod_value(POD_CROSSFEED)))
        return bad;
    if (width_editing() && (p->width || p->width_mode == SMART_AUTO + 1 ||
                            (p->width_mode && pod_value(POD_WIDTH_MODE) == SMART_AUTO)))
        return "The Q2 is editing Stereo Width";
    /* The settings save separately. Even a partial save updates the player and panel. */
    const char *error = eq_preset_output(p);
    sound_panel_changed();
    return error ? "Could not save all DSP settings" : 0;
}

static int dsp_text(char *out, unsigned size, const char *seq) {
    int level = pod_value(POD_CROSSFEED), room = pod_value(POD_SURROUND);
    if (surround_active(level, room)) room = SURROUND_ON;
    return snprintf(out, size,
                    "%s ok\ndsp width=%d smart=%s dynamics=%s crossfeed=%s surround=%s\n", seq,
                    width_percent(pod_value(POD_WIDTH)), smart[pod_value(POD_WIDTH_MODE)],
                    dynamics[pod_value(POD_DYNAMICS)], crossfeed[level], surround[room]);
}

void addon_eq_poll(int slot, const char *id) {
    char path[48], done[56], head[EQ_SEQ + 2], old[EQ_SEQ + 2], seq[EQ_SEQ], why[96], *raw;
    snprintf(path, sizeof path, "/tmp/q2-%s.eq", id);
    unsigned n = state_read(path, head, sizeof head),
             key = hash_bytes(FNV_SEED, (const unsigned char *)head + 1, n) | 1, k = 0;
    if (!n || key == eq_seen[slot] || !(raw = calloc(1, EQ_RAW))) return; /* no memory: next poll */
    eq_seen[slot] = key;
    n = state_read(path, raw, EQ_RAW);
    while (k < EQ_SEQ - 1 &&
           ((raw[1 + k] >= '0' && raw[1 + k] <= '9') || (raw[1 + k] >= 'A' && raw[1 + k] <= 'Z') ||
            (raw[1 + k] >= 'a' && raw[1 + k] <= 'z')))
        ++k;
    snprintf(seq, sizeof seq, "%.*s", (int)k, raw + 1);
    snprintf(done, sizeof done, "%s.done", path);
    state_read(done, old, sizeof old);
    if (!k || raw[1 + k] != '\n' || (!strncmp(old + 1, seq, k) && old[1 + k] == ' ')) {
        free(raw);
        return;
    }
    char *body = raw + 2 + k;
    const char *bad = 0;
    int on = is(body, "on"), get = is(body, "get"), dsp = !strncmp(body, "dsp ", 4);
    peq_preset p;
    peq_error e = { 0, 0 };
    if (dsp)
        bad = dsp_request(body, n - 1 - k, &p);
    else if (on || is(body, "off"))
        bad = eq_set(0, on ? EQ_PEQ : EQ_OFF);
    else if (!get && !peq_parse(body, n - 1 - k, &p, &e))
        snprintf(why, sizeof why, "line %u: %s", e.line, e.reason), bad = why;
    else if (!get)
        bad = eq_set(&p, EQ_PEQ);
    int m;
    if (bad)
        m = snprintf(raw, EQ_RAW, "%s error %s\n", seq, bad);
    else if (dsp)
        m = dsp_text(raw, EQ_RAW, seq);
    else {
        eq_state s;
        eq_load(&s);
        static const char *const modes[] = { "off", "3eq", "peq" }; /* by EQ_ */
        /* the flag set: the mode saved plays (peq_ui.c load) */
        m = snprintf(raw, EQ_RAW, "%s ok\nmode %s\n", seq,
                     modes[g_equalizer_flag ? s.mode : EQ_OFF]);
        m += eq_text(&s.peq, raw + m, EQ_RAW - m);
    }
    blob_io(done, EQ_TMP, raw, m, 1); /* /tmp full: the app's wait runs out */
    free(raw);
}
