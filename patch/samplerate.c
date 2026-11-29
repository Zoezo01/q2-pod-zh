/* Show Sample Rate (docs/internals.md#sample-rate-in-the-status-bar): the rate the Q2 sends to its
 * jacks or a USB DAC, read from the open playback PCM, as the status bar's small text: "44.1k",
 * "192k", "DSD64". The parsing and the text are plain C, which test/unit/test_samplerate.py
 * builds on the host (-DPEQ_HOST). */
#ifdef PEQ_HOST
#include "peq.h"
#else
#include "navigation.h"
#endif

typedef struct {
    unsigned rate, bits, dsd; /* dsd: 64, 128, 256, 512, else 0; bits: 0 when unknown */
} sr_out;

static unsigned sr_number(const char *s) {
    unsigned n = 0;
    while (*s >= '0' && *s <= '9') n = n * 10 + (unsigned)(*s++ - '0');
    return n;
}

/* The value after "key: " on its own line of an hw_params file, or 0. */
static const char *sr_field(const char *text, const char *key) {
    unsigned k = (unsigned)strlen(key);
    for (const char *line = text; *line;) {
        if (!strncmp(line, key, k) && line[k] == ':' && line[k + 1] == ' ') return line + k + 2;
        while (*line && *line != '\n') ++line; /* the next line (the payload imports no strchr) */
        if (*line) ++line;
    }
    return 0;
}

/* An ALSA sample format's bits, by name: S16_LE 16, S24_3LE 24, S32_LE 32, a DSD_U8/U16/U32's
 * container width as a negative (its DSD), 0 for one without a fixed integer width (FLOAT_LE,
 * MU_LAW). */
static int sr_format_bits(const char *f) {
    if (!strncmp(f, "DSD_U", 5)) return -(int)sr_number(f + 5);
    if ((*f == 'S' || *f == 'U') && f[1] >= '1' && f[1] <= '9') return (int)sr_number(f + 1);
    return 0;
}

/* An open PCM's rate and bits from its hw_params text: 1, else 0 (closed, or no rate). */
int sr_parse_hw_params(const char *text, sr_out *out) {
    const char *rate = sr_field(text, "rate"), *format = sr_field(text, "format");
    out->rate = rate ? sr_number(rate) : 0, out->bits = 0, out->dsd = 0;
    if (!out->rate) return 0;
    int bits = format ? sr_format_bits(format) : 0;
    if (bits < 0) /* native DSD: the rate counts containers of -bits one-bit samples */
        out->dsd = out->rate * (unsigned)-bits / 44100;
    else
        out->bits = (unsigned)bits;
    return 1;
}

/* DoP: a DSD song sent as 24-bit PCM at 176.4 kHz or more carries 16 DSD bits a frame. */
void sr_dop(sr_out *o, int song_is_dsd) {
    if (song_is_dsd && !o->dsd && o->rate >= 176400 && o->bits >= 24) o->dsd = o->rate * 16 / 44100;
}

/* The bar's text while mode is on, the rate alone as a USB DAC's display shows it (the bits are the
 * container's, not the music's), cut to size: its length, else 0. */
int sr_format(const sr_out *o, int mode, char *buf, unsigned size) {
    char t[32];
    unsigned n = 0;
    if (!size) return 0;
    if (mode && o->dsd)
        n = (unsigned)snprintf(t, sizeof t, "DSD%u", o->dsd);
    else if (mode && o->rate) {
        unsigned k = o->rate / 1000, frac = o->rate % 1000, digits = 3;
        while (frac && frac % 10 == 0) frac /= 10, --digits;
        n = frac ? (unsigned)snprintf(t, sizeof t, "%u.%0*uk", k, (int)digits, frac)
                 : (unsigned)snprintf(t, sizeof t, "%uk", k);
    }
    if (n >= size) n = size - 1;
    memcpy(buf, t, n);
    buf[n] = 0;
    return (int)n;
}

/***************************************************************************************************
 * The live reading
 **************************************************************************************************/

#define SR_EVERY_MS 500 /* a read at most this often while shown */
#define SR_CARDS 8

static struct {
    unsigned at; /* the last read's time, never 0 once read */
    int mode;
    char text[16];
} sr __attribute__((section(".scratch")));

#ifdef PEQ_HOST
static unsigned sr_clock(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (unsigned)(t.tv_sec * 1000 + t.tv_nsec / 1000000);
}
static int sr_bluetooth(void) { return 0; }
static int sr_song_is_dsd(void) { return 0; }
#else
#define sr_clock time_now_ms
/* Bluetooth shows nothing, as a USB DAC's display shows only what comes over its cable. */
static int sr_bluetooth(void) { return mclGetOutputWay() == 1; }
/* The playing song's file is a DSF or DSDIFF, so a fast enough PCM is DoP (crossfade.c's test). */
static int sr_song_is_dsd(void) {
    void *q = P(mcl_pdeqplaylist, 0);
    unsigned pos = (unsigned)I(MCL_POS, 0);
    const char *p = q && pos < deque_size(q) ? P(deque_at(q, pos), REC_PATH) : 0,
               *e = p ? strrchr(p, '.') : 0;
    return e && (!strcasecmp(e, ".dsf") || !strcasecmp(e, ".dff"));
}

#endif

/* The open playback PCM's: one RUNNING, else the first open (prepared or paused), cards 0 to 7. */
static int sr_alsa(sr_out *o) {
    int found = 0;
    for (int card = 0; card < SR_CARDS && found < 2; ++card)
        for (int dev = 0; dev < 8 && found < 2; ++dev) {
            char path[96], text[512];
            snprintf(path, sizeof path, PEQ_ROOT "/proc/asound/card%d/pcm%dp/sub0/hw_params", card,
                     dev);
            int fd = open(path, 0x80000); /* O_RDONLY | O_CLOEXEC, MIPS */
            if (fd < 0) {
                if (!dev) break; /* no such card: the next */
                continue;
            }
            int n = (int)read(fd, text, sizeof text - 1);
            close(fd);
            text[n > 0 ? n : 0] = 0;
            sr_out here;
            if (!sr_parse_hw_params(text, &here)) continue;
            memcpy(path + strlen(path) - 9, "status", 7); /* hw_params -> status */
            fd = open(path, 0x80000);
            n = fd < 0 ? 0 : (int)read(fd, text, sizeof text - 1);
            if (fd >= 0) close(fd);
            text[n > 0 ? n : 0] = 0;
            int running = strstr(text, "state: RUNNING") != 0;
            if (!found || running) *o = here;
            found = running ? 2 : 1;
        }
    return found != 0;
}

/* Forget the last read, so the next sr_now reads again (a setting change, the tests). */
void sr_forget(void) { sr.at = 0, sr.text[0] = 0; }

/* The bar's text now while mode (Show Sample Rate) is on, none on Bluetooth: read at most every
 * SR_EVERY_MS. Its length, 0 for none. */
int sr_now(int mode, char *buf, unsigned size) {
    if (!size) return 0;
    buf[0] = 0;
    if (!mode) return 0;
    unsigned now = sr_clock();
    if (!sr.at || now - sr.at >= SR_EVERY_MS || mode != sr.mode) {
        sr_out o = { 0, 0, 0 };
        int ok = !sr_bluetooth() && sr_alsa(&o);
        if (ok) sr_dop(&o, sr_song_is_dsd());
        if (!ok) o.rate = 0, o.dsd = 0;
        sr_format(&o, mode, sr.text, sizeof sr.text);
        sr.at = now | !now, sr.mode = mode;
    }
    unsigned n = (unsigned)strlen(sr.text);
    if (n >= size) n = size - 1;
    memcpy(buf, sr.text, n);
    buf[n] = 0;
    return (int)n;
}

/***************************************************************************************************
 * The status bar's label
 **************************************************************************************************/

int sr_setting
    __attribute__((section(".scratch"))); /* POD_SAMPLERATE's value, pod_settings reads it */

#ifndef PEQ_HOST
static char painted_rate[16] __attribute__((section(".scratch")));

int bar_rate_stale(void) {
    char text[16];
    sr_now(pod_value(POD_SAMPLERATE), text, sizeof text);
    return strcmp(text, painted_rate) != 0;
}

/* Add a visible widget's footprint, in bar coordinates, to the appropriate side. The Classic
 * layout parks the stock EQ and other unused widgets off-screen. */
static void occupy(widget_t *bar, widget_t *w, int *left, int *right) {
    if (!w || !widget_get_visible(w)) return;
    widget_t *parent = P(w, W_PARENT);
    int x = I(w, W_X), y = I(w, W_Y), width = I(w, W_W);
    if (parent != bar) {
        x += I(parent, W_X);
        y += I(parent, W_Y);
    }
    if (y + I(w, W_H) <= 0 || y >= I(bar, W_H) || x < 0 || x + width > I(bar, W_W)) return;
    if (x + width / 2 < I(bar, W_W) / 2) {
        if (x + width > *left) *left = x + width;
    } else if (x < *right) {
        *right = x;
    }
}

void bar_rate_paint(widget_t *bar, canvas_t *canvas) {
    char text[sizeof painted_rate];
    int n = sr_now(pod_value(POD_SAMPLERATE), text, sizeof text);
    memcpy(painted_rate, text, n + 1);
    if (!n || !st.bar_slot) return;

    widget_t *clock = widget_lookup(bar, "label_clock", 1), *row = P(st.bar_slot, W_PARENT);
    if (!clock) return;
    int left = 24, right = I(bar, W_W) - 24;
    occupy(bar, st.bar_idle, &left, &right);
    occupy(bar, st.bar_state, &left, &right);
    occupy(bar, st.bar_eq, &left, &right);
    int bar_px = theme()->font_px[ROLE_BAR];
    widget_t *title = st.bar_title;
    const unsigned *caption = title ? widget_get_text(title) : (const unsigned *)0;
    if (caption && *caption && widget_get_visible(title)) {
        /* Classic's left-aligned title has two 2 px margins. Short captions never scroll,
         * so their unused box can take the rate. Keep the full box for scrolling and RTL. */
        int width = I(title, W_W), px = bar_px;
        unsigned len = wide_len(caption);
        if (!bidi_rtl(caption, len)) {
            const char *face = theme_face(caption, (int)len, &px);
            canvas_set_font(canvas, face, px);
            int ink = (int)canvas_measure_text(canvas, caption, len) + 5;
            if (ink < width) width = ink;
        }
        int end = I(title, W_X) + width;
        if (end > left) left = end;
    }
    for (unsigned i = 0; i < widget_count_children(row); ++i)
        occupy(bar, widget_get_child(row, i), &left, &right);

    const char *clock_face = bar_px ? "classic-light" : "default";
    int clock_w = I(clock, W_W);
    /* A page title can scroll inside the clock widget. Give it the entire box. The time is
     * centred. Reserve its widest form so a tick can't move the rate out of the dirty region. */
    if (!st.bar_titled) {
        static const unsigned widest[] = { '0', '0', ':', '0', '0', ' ', 'P', 'M', 0 };
        canvas_set_font(canvas, clock_face, bar_px ?: 16);
        int ink =
            (int)canvas_measure_text(canvas, widest, st.bar_title || g_time24h_flag ? 5 : 8) + 2;
        if (ink < clock_w) clock_w = ink;
    }
    int clock_x = I(clock, W_X) + (I(clock, W_W) - clock_w) / 2;
    int clock_end = clock_x + clock_w;
    const int gap = STATUS_GAP, px = 15;
    int classic = bar_theme()->painter[PAINT_BAR] == BAR_GLOSS;
    const char *face = classic ? "classic-light" : "default";
    unsigned label[sizeof text];
    wide_text(label, sizeof label / sizeof *label, text);
    canvas_set_font(canvas, face, px);
    int w = (int)canvas_measure_text(canvas, label, n) + 2;
    int fits_left = left + 2 * gap + w <= clock_x;
    int fits_right = clock_end + 2 * gap + w <= right;
    int prefer_right = bar_px != 0;
    if (!fits_left && !fits_right) return;
    int x = fits_right && (prefer_right || !fits_left) ? right - gap - w : left + gap;
    final_text(canvas, face, label, &(rect_t){ x, 0, w, I(bar, W_H) }, px,
               ipod_light() ? 0xff000000u : 0xffffffffu);
}
#endif
