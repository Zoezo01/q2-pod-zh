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
    unsigned rate, bits,
        dsd; /* dsd: the DSD multiple (64 for DSD64), 0 for none; bits: 0 when unknown */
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
        while (*line && *line != '\n') ++line; /* the next line */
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

/* DoP carries 16 DSD bits per frame. The CS43131 driver switches to DoP at just two rates. */
void sr_dop(sr_out *o, int song_is_dsd, int usb) {
    if (!song_is_dsd || o->dsd || o->bits < 24) return;
    if (o->rate == 176400 || o->rate == 352800 ||
        (usb && (o->rate == 705600 || o->rate == 1411200)))
        o->dsd = o->rate * 16 / 44100;
}

/* The bar's text, the rate alone as a USB DAC's display shows it (the bits are the
 * container's, not the music's), cut to size: its length, else 0. */
int sr_format(const sr_out *o, char *buf, unsigned size) {
    char t[32];
    unsigned n = 0;
    if (!size) return 0;
    if (o->dsd)
        n = (unsigned)snprintf(t, sizeof t, "DSD%u", o->dsd);
    else if (o->rate) {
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

#define SR_CARDS 8

#ifdef PEQ_HOST
static int sr_way(void) { return 0; }
static int sr_song_is_dsd(void) { return 0; }
#else
static int sr_way(void) { return mclGetOutputWay(); }
/* The active queue's song is a DSF, DSDIFF or SACD ISO.
 * ponytail: no lock on the queue, as queue_now's other readers on the UI thread
 * (np_sync) take none. */
static int sr_song_is_dsd(void) {
    int status = mclGetPlayStatus();
    if ((status != 2 && status != 3) || media_owner() != OWNER_LOCAL) return 0;
    unsigned at, n;
    void *r = queue_now(&at, &n);
    return r && dsd_path(P(r, REC_PATH));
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

/* The bar's text now while mode (Show Sample Rate) is on, none on Bluetooth: its length, 0 for
 * none. It reads the PCMs each call; bar_rate_stale calls it on the tick (status_bar.c) and on the
 * switch's click (settings.c); paints never do. */
int sr_now(int mode, char *buf, unsigned size) {
    sr_out o = { 0, 0, 0 };
    if (mode) {
        int way = sr_way();
        if (way != 1 && sr_alsa(&o) && o.bits >= 24) sr_dop(&o, sr_song_is_dsd(), way == 2);
    }
    return sr_format(&o, buf, size);
}

/***************************************************************************************************
 * The status bar's text
 **************************************************************************************************/

int sr_setting
    __attribute__((section(".scratch"))); /* POD_SAMPLERATE's value, pod_settings reads it */

#ifndef PEQ_HOST
/* The text the tick read and how far bar_sync's right-hand group reaches; the widths drawn by,
 * measured again only when key (the text, Classic's title, their faces, the clock's form) changes:
 * the text's, the widest clock's and the title's; at, the x + 1 the last paint drew it at, 0 none.
 */
static struct {
    char text[16];
    int used, at, w, clock, title, clock_end;
    unsigned key;
} rb __attribute__((section(".scratch")));

/* ringnav_showface's tick while lit, and the switch: the rate read now, 1 when the bar's text
 * changes. Paints draw what this read. */
int bar_rate_stale(void) {
    char text[sizeof rb.text] = { 0 }; /* whole, as memcpy copies all of it */
    sr_now(pod_value(POD_SAMPLERATE), text, sizeof text);
    if (!strcmp(text, rb.text)) return 0;
    memcpy(rb.text, text, sizeof text);
    return 1;
}
void bar_rate_room(int used) { rb.used = used; }

/* On blurred Split Home, put the clock just before the live icon group. */
int bar_clock_end(int split) {
    widget_t *slot = st.bar_slot, *row = split && slot ? P(slot, W_PARENT) : (void *)0;
    int end = row ? I(row, W_X) + I(slot, W_X) + I(slot, W_W) - rb.used - STATUS_GAP : 0;
    if (end < HOME_SPLIT_W + 48) end = 0;
    /* An icon can move the clock during a paint clipped to the icon's old box. */
    if (end != rb.clock_end) bar_background_changed();
    rb.clock_end = end;
    return rb.clock_end;
}

/* s's width at px in the face draw_centred draws it in. */
static int measure(canvas_t *canvas, const unsigned *s, unsigned n, int px) {
    canvas_set_font(canvas, theme_face(s, (int)n, &px), px);
    return (int)(canvas_measure_text(canvas, s, n) + 0.5f);
}

/* The bar's background paint: the text at the battery number's size and ink, in the room nothing
 * else takes, never over the widest clock or a title in its place. Minimal and Modern try after
 * the play state and EQ (or the Q2 mark) first, Classic left of its icons, then after its title's
 * ink. A new place repaints the bar after this frame, which may still show the old one.
 * ponytail: the clock's room is its widest text in English's 12-hour form: a language whose PM
 * or AM is wider may reach the text. */
void bar_rate_paint(widget_t *bar, canvas_t *canvas) {
    if (!*rb.text && !rb.at) return;
    unsigned label[sizeof rb.text], n = wide_text(label, sizeof label / sizeof *label, rb.text);
    widget_t *row = st.bar_slot ? P(st.bar_slot, W_PARENT) : (void *)0, *t = st.bar_title;
    int at = 0;
    if (n && row && rb.used) {
        static const unsigned none = 0;
        const unsigned *title = t && widget_get_visible(t) ? widget_get_text(t) : (void *)0;
        if (!title) title = &none;
        /* clock_show's forms: AM or PM only under Minimal and Modern's 12-hour clock */
        int bar_px = theme()->font_px[ROLE_BAR], full = g_time24h_flag || t;
        unsigned tn = wide_len(title),
                 form[3] = { (unsigned)bar_px, (unsigned)full,
                             (unsigned)theme()->font[ROLE_TITLE] },
                 key = hash_bytes(fnv(FNV_SEED, (const unsigned char *)rb.text),
                                  (const unsigned char *)title, tn * sizeof *title);
        key = hash_bytes(key, (const unsigned char *)form, sizeof form);
        if (key != rb.key) {
            char s[48];
            unsigned wide[48];
            tk_snprintf(s, sizeof s, full ? "%d:%02d" : tr("%d:%02d PM"), 12, 59);
            rb.key = key;
            rb.w = measure(canvas, label, n, BATT_PX);
            /* label_clock's own size: Classic's bar size, else the 16 tools/ipod.py gives it */
            rb.clock = measure(canvas, wide, wide_text(wide, 48, s), bar_px ? bar_px : 16);
            /* a right-to-left title: all of its box, wherever AWTK puts the text */
            rb.title = !tn ? 0 : bidi_rtl(title, tn) ? 1 << 16 : measure(canvas, title, tn, bar_px);
        }
        int left, mid = I(bar, W_W) / 2, c0 = mid - rb.clock / 2, c1 = c0 + rb.clock;
        if (t) { /* Classic: the title's ink, 2 px into its box, or all of a box it overflows */
            left = I(t, W_X) + (!tn ? 0 : rb.title + 4 > I(t, W_W) ? I(t, W_W) : 2 + rb.title);
            if (st.bar_titled) c0 = c1 = left; /* the clock made way for the title */
        } else {
            left = bar_left_end(bar);
            /* Time in Title off: the page's title in the clock's box */
            widget_t *clock = st.bar_titled ? widget_lookup(bar, "label_clock", 1) : (void *)0;
            if (clock) c0 = I(clock, W_X), c1 = c0 + I(clock, W_W);
        }
        /* Only on Home puts the clock where the wordmark starts. */
        if (rb.clock_end) {
            c1 = rb.clock_end;
            c0 = c1 - rb.clock;
        } else if (st.time_title == TIME_HOME && !st.bar_titled) {
            left += rb.clock + (t ? 2 : STATUS_GAP);
            c0 = c1 = left;
        }
        int lx = left + STATUS_GAP,
            rx = I(row, W_X) + I(st.bar_slot, W_X) + I(st.bar_slot, W_W) - rb.used - STATUS_GAP -
                 rb.w,
            fit_l = lx + rb.w + STATUS_GAP <= c0,
            fit_r = rx - STATUS_GAP >= (c1 > left ? c1 : left);
        if (fit_l || fit_r) {
            /* 中文版：右侧（电池一侧）优先，左侧留给播放状态词和页面名 */
            int x = fit_r ? rx : lx;
            rect_t r = { x, I(row, W_Y), rb.w, I(row, W_H) };
            draw_centred(canvas, label, n, &r, BATT_PX, RGBA(0xffffff)); /* as paint_battery */
            at = x + 1;
        }
    }
    if (at != rb.at && !st.bar_timer) st.bar_timer = timer_add(bar_repaint, (void *)0, 0);
    rb.at = at;
}
#endif
