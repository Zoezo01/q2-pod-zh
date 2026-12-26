/* Night Shift (docs/internals.md#night-shift): Display's row (crossfade.c's page, xf.ctx 3) warms
 * the screen as f.lux does, red kept and green and blue scaled to a colour temperature, Q2POD
 * NIGHTSHIFT (0 Off, 1 On, 2 Auto) and NIGHTK (NS_WARM..NS_COOL in NS_STEPs) in config.ini. Auto is
 * on from NIGHTFROM's time to NIGHTUNTIL's by the clock (auto_within: 19:00 and 7:00 unless set;
 * Auto From and Auto Until on Display's Night Shift page set them, on the same slider page,
 * xf.ctx 4 and 5), and off while the clock cannot be read. Light Mode's Auto keeps its two times
 * here too (IPOD LIGHTFROM and LIGHTUNTIL, 7:00 and 19:00 unless set; Auto From and Auto Until on
 * Light Mode's page, xf.ctx 6 and 7), so one reader, test and save serve both;
 * clock_show applies it each minute
 * (night_clock). While it is on, the screen's lcd end_frame is night_end: before stock shows a
 * frame, the pixels drawn in it, those whose alpha is not NS_DONE, are warmed and given NS_DONE.
 * NS_DONE is an alpha stock's lcd never copies from a colour or an image: its fills and image and
 * glyph blends copy a source pixel, alpha and all, only above 0xf8, and blend any fainter one over
 * an opaque pixel (>= 0xf5) to alpha 0xff (fill_bgra8888_rect @0x6e34a4, the image pixel @0x6cc4d0
 * and @0x6c90f0, the glyph's @0x6a9be4), so a pixel drawn again is warmed once more and one left
 * alone is never warmed twice.
 *
 * ponytail: vgcanvas keeps a coverage above 0xf4 as the alpha (agge pixel_blend @0x73f0a4) and
 * clear_rect its colour's, so an edge pixel or a cleared colour at exactly NS_DONE stays unwarmed,
 * and vgcanvas blending over a pixel not drawn again leaves the mix unwarmed; 0xf7 is the rarest
 * of 0xf5-0xf8 in the shipped art and no payload colour has it. A shadow of the frame would close
 * it, at 480 KB and a compare a pixel. Off puts stock's end_frame back, so nothing runs per frame;
 * the lcd is found again on the next paint after On. The setting is read at boot (playback.c
 * ringnav_bootmode), so a paint reads none. */
#include "offsets.inc"
#include "peq.h"
#include "stock.h"

#define NS_DONE 0xf7u

/* Green and blue's scale, of 255, from NS_WARM to NS_COOL by NS_STEP: Tanner Helland's fit to the
 * black-body colours, where red stays 255 below 6600K. */
static const unsigned char ns_green[] = { 137, 142, 146, 151, 155, 159, 163, 167, 170, 174, 177,
                                          180, 184, 187, 190, 193, 195, 198, 201, 203, 206, 208,
                                          211, 213, 215, 218, 220, 222, 224, 226, 228 };
static const unsigned char ns_blue[] = { 14,  27,  39,  50,  61,  70,  79,  87,  95,  103, 110,
                                         117, 123, 129, 135, 141, 146, 151, 157, 161, 166, 171,
                                         175, 179, 183, 187, 191, 195, 199, 202, 206 };
_Static_assert(sizeof ns_green == (NS_COOL - NS_WARM) / NS_STEP + 1, "a scale per step");
_Static_assert(sizeof ns_blue == sizeof ns_green, "a blue per green");

static struct {
    int read, on, kelvin, built; /* on: 0 Off, 1 On, 2 Auto; built: the kelvin g and b are for */
    int dark;                    /* Auto's hours now (clock_night) */
    int saved_on, saved_kelvin;  /* as config.ini holds them */
    int at[4], saved[4];         /* the Autos' times (auto_time), and as config.ini holds them */
    void *lcd;                   /* the screen's, its end_frame night_end; 0 while off */
    int (*end)(void *);          /* stock's end_frame */
    unsigned char g[256], b[256];
    int msa; /* 0 unchecked, 1 available, -1 scalar only */
} ns __attribute__((section(".scratch")));

/* The Autos' times' keys and what each is unset: Night Shift's hours are Light Mode's dark ones. */
static const char *const at_key[4][2] = { { "Q2POD", "NIGHTFROM" },
                                          { "Q2POD", "NIGHTUNTIL" },
                                          { "IPOD", "LIGHTFROM" },
                                          { "IPOD", "LIGHTUNTIL" } };
static const short at_unset[4] = { 19 * 60, 7 * 60, 7 * 60, 19 * 60 };
/* A time key of config.ini, the clock's digits and nothing else (1930 for 19:30, 0 for midnight),
 * as a minute of the day, else its default. */
static int time_key(int k) {
    char v[256] = "";
    toolsReadConfig("/mnt/data/config.ini", at_key[k][0], at_key[k][1], v, "");
    int n = 0, i = 0;
    for (; i < 4 && v[i] >= '0' && v[i] <= '9'; ++i) n = n * 10 + v[i] - '0';
    return i && !v[i] && n / 100 < 24 && n % 100 < 60 ? n / 100 * 60 + n % 100 : at_unset[k];
}
static void settings(void) {
    if (ns.read) return;
    char v[256] = "";
    ns.on = config_value("Q2POD", "NIGHTSHIFT", 3, 0);
    toolsReadConfig("/mnt/data/config.ini", "Q2POD", "NIGHTK", v, "0");
    int k = atoi(v);
    ns.kelvin = k >= NS_WARM && k <= NS_COOL && !(k % NS_STEP) ? k : NS_DEFAULT;
    for (int i = 0; i < 4; ++i) ns.at[i] = ns.saved[i] = time_key(i);
    ns.saved_on = ns.on, ns.saved_kelvin = ns.kelvin;
    ns.read = 1; /* before clock_night, which asks auto_within */
    ns.dark = clock_night();
}
/* Whether minute (of the day) is in an Auto's hours, Night Shift's or with light Light Mode's: from
 * its From to its Until, over midnight when the Until is the earlier; never when they are the same
 * time. */
int auto_within(int light, int minute) {
    settings();
    int from = ns.at[2 * light], until = ns.at[2 * light + 1];
    if (minute < 0 || minute >= NS_DAY) return 0;
    return from < until ? minute >= from && minute < until
                        : from > until && (minute >= from || minute < until);
}
/* Whether the screen is warmed now: On, or Auto in its hours. */
static int lit(void) { return ns.on == 1 || (ns.on == 2 && ns.dark); }
int night_on(void) {
    settings();
    return ns.on;
}
int night_kelvin(void) {
    settings();
    return ns.kelvin;
}
int auto_time(int i) {
    settings();
    return ns.at[i];
}

/* Four aligned pixels at a time. For a byte product v, (v + 127) / 255 is
 * (t + (t >> 8)) >> 8 where t = v + 128. Keep green in its byte and select
 * the original word for each pixel already marked NS_DONE. */
#ifdef __mips__
__attribute__((target("arch=mips32r5,msa"), noinline))
#endif
static void warm_four(unsigned *p, unsigned *end, unsigned g, unsigned b) {
    typedef unsigned pixels __attribute__((vector_size(16), may_alias));
    for (; p < end; p += 4) {
        pixels c = *(pixels *)p;
        pixels done = (pixels)((c >> 24) == NS_DONE);
        pixels green = ((c >> 8) & 255) * g + 128, blue = (c & 255) * b + 128;
        pixels out = (NS_DONE << 24) | (c & 0xff0000u) | ((green + (green >> 8)) & 0xff00u) |
                     ((blue + (blue >> 8)) >> 8);
        *(pixels *)p = (done & c) | (~done & out);
    }
}

static inline __attribute__((always_inline)) void warm_pixel(unsigned *p) {
    unsigned c = *p;
    if (c >> 24 != NS_DONE)
        *p = NS_DONE << 24 | (c & 0xff0000) | ns.g[c >> 8 & 255] << 8 | ns.b[c & 255];
}

/* The frame's new pixels warmed: its rect, the buffer's rows the canvas's width (stock's 375 x 320
 * lcd_mem, which the flush thread turns onto /dev/fb0); another layout is left as drawn. */
static void warm(void *lcd) {
    unsigned *fb = P(lcd, LCD_OFFLINE_FB), w = I(lcd, LCD_W), h = I(lcd, LCD_H);
    if (!fb || (unsigned)I(lcd, LCD_LINE_LENGTH) != 4 * w) return;
    int x = I(lcd, LCD_DIRTY), y = I(lcd, LCD_DIRTY + 4);
    long long right = (long long)x + I(lcd, LCD_DIRTY + 8);
    long long bottom = (long long)y + I(lcd, LCD_DIRTY + 12);
    x = x < 0 ? 0 : x, y = y < 0 ? 0 : y;
    if (right <= x || bottom <= y || x >= (int)w || y >= (int)h) return;
    int x1 = right > w ? (int)w : (int)right, y1 = bottom > h ? (int)h : (int)bottom;
    unsigned i = (unsigned)(ns.kelvin - NS_WARM) / NS_STEP;
    if (ns.built != ns.kelvin) {
        for (unsigned v = 0; v < 256; ++v)
            ns.g[v] = (unsigned char)((v * ns_green[i] + 127) / 255),
            ns.b[v] = (unsigned char)((v * ns_blue[i] + 127) / 255);
        ns.built = ns.kelvin;
    }
    int wide = x1 - x >= 32;
    if (wide && !ns.msa) ns.msa = have_msa() ? 1 : -1;
    for (; y < y1; ++y) {
        unsigned *p = fb + y * w + x, *end = p + (x1 - x);
        if (wide && ns.msa == 1) {
            while ((unsigned long)p & 15) warm_pixel(p++);
            unsigned *tail = p + ((end - p) & ~3);
            warm_four(p, tail, ns_green[i], ns_blue[i]);
            p = tail;
        }
        while (p < end) warm_pixel(p++);
    }
}

/* The screen's end_frame while on. Window snapshots are drawn on canvas_offline's own lcd, so
 * they reach this screen as images, warmed when shown. */
static int night_end(void *lcd) {
    warm(lcd);
    return ns.end(lcd);
}

/* ringnav_paint, each widget: once on, the screen's lcd takes night_end; a normal frame's canvas
 * is the screen's, an offline one draws into a bitmap. Off (or not yet read), a flag test. */
void night_paint(canvas_t *canvas) {
    if (ns.lcd || !lit()) return;
    void *lcd = canvas ? P(canvas, CANVAS_LCD) : 0;
    if (!lcd || I(lcd, LCD_DRAW_MODE) != LCD_DRAW_NORMAL || I(lcd, LCD_FORMAT) != LCD_BGRA8888 ||
        !P(lcd, LCD_END_FRAME))
        return;
    ns.end = (int (*)(void *))P(lcd, LCD_END_FRAME);
    P(lcd, LCD_END_FRAME) = (void *)night_end;
    ns.lcd = lcd;
}

/* The page's: on and the temperature, shown at once (a drag's every step), saved by night_save;
 * off gives stock's end_frame back. The whole screen draws again, in the new colours. */
void night_set(int on, int kelvin) {
    settings();
    ns.on = on, ns.kelvin = kelvin;
    if (!lit() && ns.lcd) {
        P(ns.lcd, LCD_END_FRAME) = (void *)ns.end;
        ns.lcd = 0;
    }
    widget_invalidate_force(window_manager(), 0);
}

/* clock_show, each minute: Auto's hours, a crossing shown as the page's change is. */
void night_clock(int dark) {
    settings();
    if (dark == ns.dark) return;
    ns.dark = dark;
    if (ns.on == 2) night_set(2, ns.kelvin);
}

/* The times' pages: an Auto's time, shown at once as the clock's crossing is, saved by
 * night_save. */
void auto_set(int i, int minute) {
    settings();
    ns.at[i] = minute;
    if (i < 2)
        night_clock(clock_night());
    else
        light_now();
}

/* The page's save (crossfade.c xfade_save): what night_set and auto_set showed, into config.ini. */
void night_save(void) {
    settings();
    /* A failed Standby save can be retried when the editor closes. */
    if (ns.on != ns.saved_on && !write_int_config(ns.on, "Q2POD", "NIGHTSHIFT"))
        ns.saved_on = ns.on;
    if (ns.kelvin != ns.saved_kelvin && !write_int_config(ns.kelvin, "Q2POD", "NIGHTK"))
        ns.saved_kelvin = ns.kelvin;
    for (int i = 0; i < 4; ++i) {
        int minute = ns.at[i];
        if (minute != ns.saved[i] &&
            !write_int_config(minute / 60 * 100 + minute % 60, at_key[i][0], at_key[i][1]))
            ns.saved[i] = minute;
    }
}
