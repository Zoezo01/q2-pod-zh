/* Home (docs/ipod.md): its art and the pan, the pane beside the list, its lists and their layout;
 * and Classic's Now Playing art, slanted, which shares the pan's filter. */
#include "card_paths.h"
#include "coverflow.h"

/* Home's without a theme's pane (home_pane_paint), at 290px (stock's: 110) */
#define HOME_PLACEHOLDER "default_album_home"

#define HOME_PW (375 - HOME_SPLIT_W) /* Split's art panel, client_h() high */
#define HOME_COVER 128
#define HOME_COVER_X ((HOME_PW - HOME_COVER) / 2)
#define HOME_COVER_Y ((320 - HOME_COVER - 60) / 2) /* cover and two lines, centred */
/* iPod Home (docs/ipod.md): the playing track's art beside the list. */
static struct {
    widget_t *win, *art, *list, *sets; /* sets: the Settings list, in the list's place while open */
    widget_t *lib;         /* the Library's rows the same way: only a set with home_lib has it */
    widget_t *stream;      /* and Streaming's */
    widget_t *carousel[3]; /* Home: Carousel's slide_menu and its img_left, img_right */
    unsigned key, repaint; /* repaint: the timer of home_repaint */
    /* drift: home_drift's timer; drift_ms: the pan's phase, ms shown */
    unsigned drift, drift_ms, drift_last;
    /* what tex shows, 0 unknown: the player's file, held open, its cover_stamp and the paper
     * under it (cover_same), and the album (tags_key) */
    void *from;
    unsigned written, paper, album;
    /* home_tex's zoomed cover (tw 0: the still stock image, which never pans) and the panel's
     * frame, drawn from it at du dv (1/256 px, -1 for none yet); ring: home_render's rows */
    unsigned *tex;
    void *frame, *blur;
    int tw, rx, ry, u0, v0, du, dv;
    int pane;      /* no cover shows: coverflow_home_clip paints the theme's pane */
    widget_t *row; /* the highlighted row and what it shows in the pane (PANE_*) */
    widget_t *row_image,
        *row_label; /* a Streaming row's image and name widgets, found once per row */
    void *svc;      /* a card app's icon at the pane's size (pane_scaled), its name */
    char svc_name[72];
    /* a Home app's pane.png in the theme's look (pane_app), its file and look; look
     * -1: the file can't be drawn */
    void *app;
    char app_name[72];
    int app_look;
    int kind;
    /* the pane's captions, read off the wheel's path (home_counts), 0 unknown; counted: songs and
     * albums answer asked, the library_gen they were asked at; counting: 1 count_worker runs, 2 it
     * has answered in got_*; pane_read: when home_pane_read last ran, | 1, 0 never */
    int songs, albums, services, games, free_tenths, counted;
    volatile int counting;
    int got_songs, got_albums;
    unsigned long count_thread;
    unsigned asked, pane_read, count_timer, pane_timer;
    unsigned ring[4][HOME_PW];
    int clip[4]; /* the canvas clip while the art paints, restored after */
    int clipped;
    int playing;    /* Now Playing's row shown, as last laid out (queue_loaded) */
    widget_t *view; /* main list's scroll view */
    int content;    /* height of its shown rows only */
    int pin;        /* home.stream holds PIN_APPS, PIN_GAMES or 0 for Streaming */
    /* Tracks can share a cover, and the player can fill in the title after advancing. */
    unsigned caption_key;
} home __attribute__((section(".scratch")));
extern int ipod_home(void), ipod_home_shown(void), pinned_shown(void), shortcut_is_app(void),
    home_shortcut_open(void *, event_t *), home_pinned_open(void *, event_t *), home_lib_on(void),
    row_preview_on(void), show_q2pod(void);
extern void view_still(widget_t *w);
extern void library_rows(widget_t *list), home_app_rows(widget_t *list, int target, int previous);
extern void home_pane_read(int *services, int *games, int *free_tenths);
extern int msg_counting(void);
extern unsigned flat_ink[2]; /* flat.c */
extern const char *ipod_home_shortcut(void), *shortcut_app(void), *pinned_app(void);

/* player_parsecover_thd writes the playing track's cover and then sets g_playcover_type, as Now
 * Playing reads it: 1 embedded, 2 folder image, 4 downloaded; 0 while parsing or stopped, 3 none.
 * Tidal's (5) is keyed by its online URL, never a queue path, so Home leaves it out. */
static const char *const player_covers[] = { 0, "file://" PEQ_ROOT "/tmp/coverpic.jpg",
                                             "file://" PEQ_ROOT "/tmp/externpic.jpg", 0,
                                             "file://" PEQ_ROOT "/tmp/externpic.jpg" };

/* A file's size and modification time, of its o32 stat: st_size word 12, st_mtime word 16, its
 * nanoseconds 17. */
static unsigned cover_stamp(const unsigned st[36]) {
    return hash_bytes(hash_bytes(FNV_SEED, (const unsigned char *)&st[12], 4),
                      (const unsigned char *)&st[16], 8);
}

/* The player's file (now_cover's) as last written: its size and modification time, 0 for none. The
 * art's keys take it: a card app's URL queue has no path and a cover by URL leaves g_lastcover_url
 * empty, so type and path are the same for every song, and stock clears its request before the
 * download, so only the file tells one song's cover from the last, even one downloaded after the
 * next song's request. The cover thread waits 100 ms between covers, so two writes never share a
 * time.
 * ponytail: a stat of tmpfs each time a key is made. */
unsigned now_cover_written(const char *file) {
    unsigned st[36];
    if (!file || __xstat(3, file + 7, st)) return 0; /* past "file://" */
    return cover_stamp(st);
}

/* The player's cover of r: its type once the cover thread has parsed r (g_lastcover_url is its
 * path), else 0, and *file that type's file, or 0. */
unsigned char now_cover(void *r, const char **file) {
    const char *path = r ? P(r, REC_PATH) : (void *)0;
    unsigned char type =
        path && !tk_strcmp((const char *)g_lastcover_url, path) ? g_playcover_type : 0;
    *file = type < sizeof(player_covers) / sizeof(*player_covers) ? player_covers[type] : 0;
    return type;
}

/* Repaint every window once the paint that changed the art is over: AWTK drops what a paint
 * invalidates when the frame ends, so the new art would reach only regions repainted later. */
static int home_repaint(const void *unused) {
    home.repaint = 0;
    widget_invalidate_force(window_manager(), 0);
    return 0; /* RET_REMOVE */
}

/* One axis of the pan (an iPod classic's menu art): 0 to range px and back over 2 x period ms, in
 * 1/256 px. range is a tenth of a cover within DRIFT_TEXELS (under 100 px), so 32 bits hold it. */
static int drift_at(int range, unsigned period) {
    unsigned t = home.drift_ms % (2 * period);
    return (int)((unsigned)range * 256 * ((t < period ? t : 2 * period - t) >> 4) / (period >> 4));
}

/* Where the panel's top left is in home.tex, in 1/256 px: the old crop's place there (u0 v0: the
 * columns the pan never reaches are left out), then the pan. */
static int pan_u(void) { return home.u0 * 256 + drift_at(home.rx, DRIFT_X_MS); }
static int pan_v(void) { return home.v0 * 256 + drift_at(home.ry, DRIFT_Y_MS); }

/* A step repaints only the panel, once the pan has moved; coverflow_home_clip draws it. */
static void pane_invalidate(void) {
    int pane[4] = { HOME_SPLIT_W, 0, HOME_PW, client_h() }; /* rect_t, in the parent */
    widget_invalidate_force(P(home.art, W_PARENT), pane);
}

/* What a highlighted row shows in Split's pane (theme()->pane_icon_x): Now Playing's and the
 * Library's rows the cover, or with none the note and a count; the others their icon and
 * caption. */
enum {
    PANE_NOW,
    PANE_LIBRARY,
    PANE_SHUFFLE,
    PANE_COVERFLOW,
    PANE_FOLDER,
    PANE_GAMES,
    PANE_ROCKBOX,
    PANE_STREAM,
    PANE_SETTINGS,
    PANE_SERVICE, /* Streaming's list: home.row's icon and name */
    PANE_SLEEP,   /* the Shortcut's Sleep Timer: Settings' icon, no caption */
    PANE_PINNED   /* distinct from the Shortcut so moving between apps repaints */
};
static const char *const pane_icons[] = { "classic_light_note",        "classic_light_note",
                                          "classic_light_icon_note",   "classic_light_icon_stack",
                                          "classic_light_icon_folder", "classic_light_icon_game",
                                          "classic_light_icon_game",   "classic_light_icon_wave",
                                          "classic_light_icon_gear" };
static int pane_covers(void) { return home.kind <= PANE_LIBRARY && !home.pane; }
/* Continue a visible cover up behind the status bar, never over another page. */
void *home_blur(widget_t *win) {
    return win == home.win && home.blur && pane_covers() && widget_get_visible(home.art) ? home.blur
                                                                                         : 0;
}
void *bar_blur(widget_t *win, widget_t *playing) {
    if (!playing_blur() && !fx.blurred && !home.blur) return 0;
    if (!win) win = bar_page(window_manager_get_top_window(window_manager()));
    if (!win) return 0;
    if (win == playing) return playing_blur();
    if (win == cf.page && fx.blurred && (cf.screen == COVERS || (fl.panel && card_theme_glass())))
        return fx.blur;
    return home_blur(win);
}
/* A row's image: the theme's, or in the flat look the flat family's (tools/art.py flat_pane_*), the
 * ink's (_l) on the light half's pane; a flat pane that doesn't follow the rows shows the note. */
static const char *pane_art(unsigned kind, char *to, unsigned size) {
    if (kind == PANE_SLEEP) kind = PANE_SETTINGS;
    if (kind == PANE_PINNED) kind = PANE_GAMES;
    if (!flat_pages()) return pane_icons[kind];
    const char *name = pane_icons[kind] + sizeof "classic_light_" - 1;
    if (!theme()->pane_icon_x || !tk_strcmp(name, "icon_note"))
        name = "note"; /* the same drawing */
    tk_snprintf(to, (int)size, FLAT_ART "pane_%s%s", name, ipod_light() ? "_l" : "");
    return to;
}

/* The pan runs only while it shows: Home on top and not sliding (its snapshot would not move), the
 * screen lit, a cover that pans (the placeholder does not; Full never paints the art), on a row
 * that shows it. */
static int drift_live(void) {
    widget_t *wm = window_manager();
    return !home.blur && !pod_value(POD_REDUCE_MOTION) && home.tw && pane_covers() &&
           g_backlight_status && !g_lockscreen_pageflag &&
           window_manager_get_top_window(wm) == home.win && !window_manager_is_animating(wm);
}

/* The pan's step; once it no longer shows the timer goes, and the next Home paint arms it again
 * at the same phase. Steps are capped, so a stalled loop never jumps. */
static int home_drift(const void *unused) {
    if (!drift_live()) return (int)(home.drift = 0); /* RET_REMOVE */
    unsigned now = time_now_ms(), step = now - home.drift_last;
    home.drift_last = now;
    /* modulo a whole number of both axes' cycles, so it never wraps mid-cycle */
    home.drift_ms = (home.drift_ms + (step < DRIFT_MAX_STEP_MS ? step : DRIFT_MAX_STEP_MS)) %
                    (2u * DRIFT_X_MS * DRIFT_Y_MS);
    if (pan_u() != home.du || pan_v() != home.dv) pane_invalidate();
    return 8; /* RET_REPEAT */
}

/* Full Cover uses Split's usual pan. Glass otherwise keeps the square even without Blur. */
static int glass_cover(void) { return card_theme_glass() && !pod_value(POD_FULL_COVER); }
static int blurred_cover(void) { return pod_value(POD_BLUR) && !pod_value(POD_FULL_COVER); }

/* Fit the panel or its foreground square at the image's proportions. */
static void home_fit(unsigned w, unsigned h, int *fw, int *fh) {
    int pw = HOME_PW, ph = client_h();
    if (glass_cover()) pw = ph = HOME_COVER;
    *fw = pw, *fh = ph;
    if (w && h && w <= 8192 && h <= 8192) {
        if ((unsigned)pw * h > (unsigned)ph * w)
            *fh = (int)(((unsigned)pw * h + w - 1) / w);
        else
            *fw = (int)(((unsigned)ph * w + h - 1) / h);
    }
}

/* home_sharpen's green channel, shifted down to the low byte. */
HOT unsigned sharpened(unsigned prev, unsigned c, unsigned next) {
    int v = (6 * (int)(c & 255) - (int)(prev & 255) - (int)(next & 255) + 2) >> 2;
    return (unsigned)(v < 0 ? 0 : v > 255 ? 255 : v);
}

/* Sharpen red and blue together. Add 1024 before the two subtractions in each halfword.
 * The biased sum is 516..2556, so neither half can borrow from the other. Bit 10 marks
 * 1024..2047 (keep the rounded byte), bit 11 clips to 255, neither clips to 0. */
HOT unsigned sharpen_rb(unsigned prev, unsigned c, unsigned next) {
    unsigned mask = 0xff00ff;
    unsigned v = 6 * (c & mask) + 0x04020402u - (prev & mask) - (next & mask);
    unsigned keep = v & 0x04000400u, high = v & 0x08000800u;
    return ((v >> 2 & (keep - (keep >> 10))) | (high - (high >> 11))) & mask;
}

HOT unsigned sharpen_pixel(unsigned prev, unsigned c, unsigned next) {
    return 0xff000000u | sharpen_rb(prev, c, next) | sharpened(prev >> 8, c >> 8, next >> 8) << 8;
}

/* [-1,6,-1]/4 along n opaque texels step apart, in place, rounded and clamped a channel; the ends
 * are their own neighbours. Bilinear kept a whole-pixel frame's texels and mixed a half-pixel
 * one's 50/50, so the pan's sharpness pulsed as its phase turned. home_render's cubic B-spline
 * blurs every phase about alike but is soft on its own; this brings the detail back, about twice
 * the old [1,2,1]/4 and bilinear's, and the pulse stays small (a tenth of the sharpness on a
 * photo, a fifth on lettering).
 * ponytail: the frame costs more than bilinear, five a second while Home is lit. An exact
 * cubic-spline prefilter (an IIR each way) sharpens no more than this does here. */
void home_sharpen(unsigned *t, int n, int step) { /* test/coverflow.py */
    if (n <= 0) return;
    unsigned prev = *t, c = prev;
#pragma GCC unroll 2
    while (--n) {
        unsigned next = t[step];
        *t = sharpen_pixel(prev, c, next);
        prev = c, c = next;
        t += step;
    }
    *t = sharpen_pixel(prev, c, c);
}

/* The high word of sum * ceil(2^32 / n) gives sum / n exactly. The rounding adds
 * less than sum / 2^32, below 1/n since sum <= 255*n and n <= 16*255. */
HOT unsigned box_mean(unsigned sum, unsigned inv) {
    return (unsigned)(((unsigned long long)sum * inv) >> 32);
}

/* The decoded image (data, stride, channel order o, w x h) box filtered to aw x ah texels, the cols
 * columns from left alone at out, ostride texels a row, over paper (a texel, red low).
 * Alpha-weighted sums, so only the average divides; at most 4 x 4 samples a texel, so a huge
 * embedded cover filters as quickly as a small one. */
static void box_filter(const unsigned char *data, unsigned stride, const unsigned char *o,
                       unsigned w, unsigned h, unsigned *out, int ostride, int aw, int ah, int left,
                       int cols, unsigned paper) {
    /* The colours are consecutive in every supported bitmap, with alpha first or last. */
    unsigned first = o[3] == 0;
    int alpha = (int)o[3] - (int)first, reverse = o[0] > o[2];
    for (int y = 0; y < ah; ++y) {
        unsigned *px_out = out + y * ostride;
        unsigned y0 = (unsigned)y * h / (unsigned)ah, y1 = (unsigned)(y + 1) * h / (unsigned)ah;
        y1 += y1 == y0;
        unsigned ys = (y1 - y0 + 3) / 4, x0 = (unsigned)left * w / (unsigned)aw;
        for (int x = left; x < left + cols; ++x) {
            unsigned next = (unsigned)(x + 1) * w / (unsigned)aw, x1 = next + (next == x0);
            unsigned r = 0, g = 0, b = 0, a = 0, n = 0;
            /* Walk the row in bytes. Even when enlarging each box has 1..4 samples per axis. */
            unsigned xs = 4 * ((x1 - x0 + 3) / 4);
            unsigned sy = y0;
            do {
                const unsigned char *row = data + sy * stride + first;
                unsigned sx = 4 * x0;
#pragma GCC unroll 4
                do {
                    const unsigned char *px = row + sx;
                    unsigned k = px[alpha];
                    r += px[0] * k, g += px[1] * k, b += px[2] * k, a += k, n += 255;
                    sx += xs;
                } while (sx < 4 * x1);
                sy += ys;
            } while (sy < y1);
            x0 = next; /* when enlarging, adjacent boxes can start at the same pixel */
            if (reverse) {
                unsigned tmp = r;
                r = b, b = tmp;
            }
            unsigned m = n - a, inv = ~0u / n + 1;
            if (m) {
                r += (paper & 255) * m;
                g += (paper >> 8 & 255) * m;
                b += (paper >> 16 & 255) * m;
            }
            *px_out++ =
                0xff000000u | box_mean(r, inv) | box_mean(g, inv) << 8 | box_mean(b, inv) << 16;
        }
    }
}

static void *slant_image(widget_t *w, const char *url, int clear);

/* The landing and the way back take their own copy in screen order by columns.
 * Left can first need its frame and a texture twice the size in each direction.
 * slant_image frees that texture before we allocate the copy. */
unsigned *cf_player_art(widget_t *art, int size, int flat) {
    if (size <= ART_SIZE || size > NP_CENT_ART) return 0;
    const char *name = widget_get_prop_str(art, "image", "");
    if (!name || !*name || !tk_strcmp(name, "play_defaultcover")) return 0;
    unsigned need = (unsigned)size * (flat ? size : 4 * size + I(art, W_H));
    if (mem_available_kb() < MP4_SPARE_KB + (need + 255) / 256) return 0;
    unsigned original[64], *bitmap = original; /* bitmap_t */
    if (!flat) {
        bitmap = slant_image(art, name, 0);
        if (!bitmap) return 0;
    } else if (widget_load_image(art, name, bitmap))
        return 0;
    unsigned *tex = calloc((unsigned)(size * size), 4);
    if (tex && !cf_pixels(bitmap, tex, (unsigned)size, CF_CLEAR, !flat)) {
        free(tex);
        return 0;
    }
    return tex;
}

/* The cover at url, box filtered once to its fit zoomed DRIFT_ZOOM_PCT (home.tex: only the tw
 * columns the pan reaches, about two thirds of a square cover's) and
 * composited over the page as Coverflow's decode does, for the pan to draw from. It pans across
 * the zoom's margin only (rx ry), from the old crop (u0 v0), so its edges never show. 1 when it
 * pans, -1 when nothing loads, 0 for a 16-bit decode or a cover too long for DRIFT_TEXELS, which
 * the stock fill shows still. home.tex holds it inside a border of its edges, a texel left and
 * above and two right and below (tw + 3 texels a row): home_render reads that far past the panel.
 * ponytail: only the playing track's cover, no iPod slideshow of library covers or crossfades;
 * library thumbnails are too small for the panel, so each change would decode a full cover. Light
 * Mode's paper behind a transparent cover changes with the next cover. */
static int home_tex(const char *url) {
    static const unsigned char at[4][4] = BITMAP_RGBA_AT;
    unsigned bitmap[64]; /* bitmap_t */
    int blur = blurred_cover();
    /* Give the pan's memory back before the decode. */
    if (home.frame && (blur || glass_cover())) {
        free(home.tex);
        home.tex = 0;
        bitmap_destroy(home.frame);
        home.frame = 0;
    }
    if (!blur && glass_cover()) return 0; /* the widget's own image, decoded once */
    if (widget_load_image(home.art, url, bitmap)) return -1;
    unsigned w = bitmap[0], h = bitmap[1], format = ((unsigned short *)bitmap)[7] - 1u;
    int fw, fh;
    home_fit(w, h, &fw, &fh);
    int aw = fw * DRIFT_ZOOM_PCT / 100, ah = fh * DRIFT_ZOOM_PCT / 100;
    /* The pan starts at column crop and goes aw - fw right. home_render reads one column left of
     * the panel and two right of it, and home_sharpen one more a side. */
    int crop = (fw - HOME_PW) / 2, left = crop > 2 ? crop - 2 : 0;
    int cols = crop + aw - fw + HOME_PW + 3 - left;
    if (cols > aw - left) cols = aw - left;
    const unsigned char *data = 0;
    unsigned stride = bitmap_get_line_length(bitmap);
    if (blur && format < 4 && cover_rows(w, h, stride) &&
        (data = bitmap_lock_buffer_for_read(bitmap))) {
        /* Put the cover directly in the same native frame as the still background. */
        home.tw = 0;
        if (cover_blur(&home.blur, data, at[format], w, h, stride, BLUR_HOME)) {
            unsigned *dst = (unsigned *)bitmap_lock_buffer_for_write(home.blur);
            if (dst) {
                const unsigned char *o = at[format];
                unsigned char bgra[4] = { o[2], o[1], o[0], o[3] };
                int pitch = (int)bitmap_get_line_length(home.blur) / 4;
                dst += HOME_COVER_Y * pitch + ((int *)home.blur)[0] - HOME_PW + HOME_COVER_X;
                /* Centre-crop the foreground square. The blur still samples the whole cover. */
                unsigned side = w < h ? w : h;
                const unsigned char *square = data + (h - side) / 2 * stride + (w - side) / 2 * 4;
                box_filter(square, stride, bgra, side, side, dst, pitch, HOME_COVER, HOME_COVER, 0,
                           HOME_COVER, flat_page());
                bitmap_unlock_buffer(home.blur);
                home.tw = HOME_COVER;
            }
        }
        bitmap_unlock_buffer(bitmap);
        if (home.tw) {
            widget_unload_image(home.art, bitmap);
            return 1;
        }
        data = 0;
    }
    if (home.blur) bitmap_destroy(home.blur);
    home.blur = 0;
    /* With Blur off or the cache unavailable, keep the native image on
     * solid paper. A zoom texture would cost more than the failed cache. */
    if (glass_cover()) {
        widget_unload_image(home.art, bitmap);
        return 0;
    }
    if (!home.frame) home.frame = opaque_frame(HOME_PW, client_h(), 1);
    if (home.frame && format < 4 && cover_rows_fit(w, h, stride, 8192) && aw <= DRIFT_TEXELS / ah) {
        free(home.tex);
        home.tex = calloc((unsigned)(ah + 3) * (unsigned)(cols + 3), 4);
        data = home.tex ? bitmap_lock_buffer_for_read(bitmap) : 0;
    }
    if (data) {
        unsigned paper = RGBA(flat_page()) & 0xffffff;
        int ts = cols + 3;                 /* home.tex's row, its border included */
        unsigned *tex = home.tex + ts + 1; /* texel 0, 0 */
        box_filter(data, stride, at[format], w, h, tex, ts, aw, ah, left, cols, paper);
        bitmap_unlock_buffer(bitmap);
        for (int y = 0; y < ah; ++y) home_sharpen(tex + y * ts, cols, 1);
        for (int x = 0; x < cols; ++x) home_sharpen(tex + x, ah, ts);
        for (int y = 0; y < ah; ++y) {
            unsigned *row = tex + y * ts;
            row[-1] = row[0], row[cols] = row[cols + 1] = row[cols - 1];
        }
        /* then rows -1, ah and ah + 1, from the edge rows and their border */
        memcpy(home.tex, home.tex + ts, (unsigned)ts * 4);
        for (int y = ah + 1; y < ah + 3; ++y)
            memcpy(home.tex + y * ts, home.tex + ah * ts, (unsigned)ts * 4);
        home.tw = cols, home.rx = aw - fw, home.ry = ah - fh;
        home.u0 = crop - left, home.v0 = (fh - client_h()) / 2, home.du = -1;
    }
    widget_unload_image(home.art, bitmap);
    return data != 0;
}

/* Cubic B-spline weights at phase t/256, in 1/256: all >= 0, summing to 256. */
static void bspline_w(unsigned t, unsigned *w) {
    unsigned s = 256 - t;
    w[0] = (s * s * s + 196608) / 393216;
    w[3] = (t * t * t + 196608) / 393216;
    w[1] = (3 * t * t * t + 4 * 16777216u - 6 * 256 * t * t + 196608) / 393216;
    w[2] = 256 - w[0] - w[1] - w[3];
}

/* Four opaque texels weighted w, rounded. Weights >= 0 summing to 256 keep each channel within
 * its 16 bits, so red and blue blend in one word. Subtract their unrounded sum from the
 * weighted pixels to leave green in bits 8..23. Alpha and unsigned wrap affect only higher bits. */
HOT unsigned tap4(unsigned a, unsigned b, unsigned c, unsigned e, const unsigned *w) {
    unsigned rb = (a & 0xff00ffu) * w[0] + (b & 0xff00ffu) * w[1] + (c & 0xff00ffu) * w[2] +
                  (e & 0xff00ffu) * w[3];
    unsigned g = a * w[0] + b * w[1] + c * w[2] + e * w[3] - rb;
    return 0xff000000u | ((rb + 0x800080u) >> 8 & 0xff00ffu) | ((g + 0x8000u) >> 8 & 0xff00u);
}

/* The panel from the zoomed cover at u, v (1/256 px), so the pan moves by fractions of a pixel:
 * in whole pixels its 1.5 a second jerked. A separable cubic B-spline over 4 x 4 texels: each
 * cover row the panel needs is filtered across once into home.ring, and each frame row down from
 * the ring's last four. */
static void home_render(unsigned *d, int pitch, int u, int v) {
    unsigned wx[4], wy[4];
    bspline_w((unsigned)u & 255, wx), bspline_w((unsigned)v & 255, wy);
    int ts = home.tw + 3;
    const unsigned *s = home.tex + (v >> 8) * ts + (u >> 8); /* texel -1, -1 from u, v */
    for (int y = -3, h = client_h(); y < h; ++y, s += ts) {
        unsigned *o = home.ring[(y + 3) & 3];
        unsigned a = s[0], b = s[1], c = s[2];
#pragma GCC unroll 4
        for (int x = 0; x < HOME_PW; ++x) {
            unsigned e = s[x + 3];
            o[x] = tap4(a, b, c, e, wx);
            a = b, b = c, c = e;
        }
        if (y < 0) continue;
        const unsigned *r0 = home.ring[y & 3], *r1 = home.ring[(y + 1) & 3],
                       *r2 = home.ring[(y + 2) & 3], *r3 = home.ring[(y + 3) & 3];
#pragma GCC unroll 4
        for (int x = 0; x < HOME_PW; ++x) d[x] = tap4(r0[x], r1[x], r2[x], r3[x], wy);
        d += pitch;
    }
}

/* The foreground square in the coordinates of the panel or the fitted native image. */
static rect_t home_cover(void) {
    return (rect_t){ HOME_SPLIT_W + HOME_COVER_X - I(home.art, W_X),
                     HOME_COVER_Y - (320 - client_h()) - I(home.art, W_Y), HOME_COVER, HOME_COVER };
}

/* The pan's frame over the art (its image is empty), rendered again only once the pan moved. */
static void home_paint(canvas_t *canvas) {
    if (home.blur || glass_cover()) {
        rect_t art = home_cover();
        int y = art.y + HOME_COVER + 12;
        int glass = card_theme_glass();
        if (home.blur && !glass) /* glass: coverflow_home_clip drew it with the menu's side */
            blur_draw(canvas, home.blur, 0, 320 - client_h(), HOME_PW, client_h());
        if (glass && !ipod_square_art()) glass_art(canvas, home.blur, &art, 1);
        unsigned pos, n;
        void *track = queue_now(&pos, &n);
        for (int i = 0; i < 2; ++i) {
            const char *tag = now_tag(track, i ? REC_ARTIST : REC_TITLE);
            if (!tag || !*tag) continue;
            unsigned text[48], len = wide_text(text, 48, tag);
            int px = i ? 20 : 22;
            const char *face = !i && script_face(FONT_BOLD, text, (int)len, 0) ? "bold" : 0;
            canvas_set_font(canvas, face, (unsigned)px);
            int width = (int)canvas_measure_text(canvas, text, len);
            while (len > 1 && width > HOME_PW - HOME_COVER_X - 8) {
                text[--len - 1] = 0x2026;
                width = (int)canvas_measure_text(canvas, text, len);
            }
            text[len] = 0;
            int box[4] = { art.x, y + 23 * i, width, 24 };
            unsigned ink =
                glass ? 0xff000000u | (i ? flat_quiet[ipod_light()] : flat_page_ink())
                      : (i ? 0xd0000000u : 0xff000000u) | (ipod_light() ? 0x111215 : 0xffffff);
            final_text(canvas, face, text, box, (unsigned)px, ink);
        }
        return;
    }
    int u = pan_u(), v = pan_v(), r[4] = { 0, 0, HOME_PW, client_h() };
    if (u != home.du || v != home.dv) {
        unsigned *d = (unsigned *)bitmap_lock_buffer_for_write(home.frame);
        if (!d) return;
        home_render(d, (int)(bitmap_get_line_length(home.frame) / 4), u, v);
        bitmap_unlock_buffer(home.frame);
        home.du = u, home.dv = v;
    }
    canvas_draw_image(canvas, home.frame, r, r);
}

/* Two samples, halfway, rounding up. In each byte, OR minus half the differing
 * bits gives the rounded average without a carry or borrow between colours. */
HOT unsigned average(unsigned a, unsigned b) { return (a | b) - (((a ^ b) >> 1) & 0x7f7f7f7fu); }

/* a to b by k of 256, per channel */
HOT unsigned lerp(unsigned a, unsigned b, unsigned k) {
    const unsigned w[4] = { 256 - k, k, 0, 0 };
    return tap4(a, b, 0, 0, w);
}

/* The t x t texture at u, v (texels from its top-left corner), bilinear, its edge texels held. */
HOT unsigned bilerp(const unsigned *tex, int t, float u, float v) {
    int x = (int)(u * 256) - 128, y = (int)(v * 256) - 128, end = (t - 1) * 256 - 1;
    x = x < 0 ? 0 : x > end ? end : x, y = y < 0 ? 0 : y > end ? end : y;
    unsigned xf = (unsigned)x & 255, yf = (unsigned)y & 255,
             w[4] = { (256 - xf) * (256 - yf) >> 8, xf * (256 - yf) >> 8, (256 - xf) * yf >> 8, 0 };
    w[3] = 256 - w[0] - w[1] - w[2];
    const unsigned *p = tex + (y >> 8) * t + (x >> 8);
    return tap4(p[0], p[1], p[t], p[t + 1], w);
}

/* Classic's Now Playing art (docs/internals.md#slanted-art), an iPod classic's: the cover turned in
 * perspective, its near (left) edge the art's side high, its far edge SLANT_FAR/256 of that,
 * centred; under it the reflection, each column mirrored about its own bottom edge, from
 * SLANT_REFLECT_A/256 fading to the paper over SLANT_REFLECT_PCT of the column's height. Into d
 * (pitch pixels a row), side wide and rows high, from tex, the cover box filtered to t x t, twice
 * the art: each pixel is two half columns of two bilinear taps, the slanted edges by coverage.
 * CF_CLEAR blends against zero for premultiplied RGB. Its alpha is the cover's share and
 * the reflection's share after fading. */
void slant_render(unsigned *d, int pitch, int side, int rows, const unsigned *tex, int t,
                  unsigned paper) {
    unsigned bg = paper == CF_CLEAR ? 0 : 0xff000000u | paper * 0x010101u;
    float near = (float)side, far = side * SLANT_FAR / 256.f;
    for (int x = 0; x < side; ++x)
        for (int half = 0; half < 2; ++half) {
            /* u: the texture is linear in depth, so in 1 / h */
            float c = x + .25f + .5f * half, h = near - (near - far) * c / near,
                  top = (near - h) / 2, bot = top + h, fade = h * SLANT_REFLECT_PCT / 100,
                  u = t * (near - h) * far / (h * (near - far)), k = t / h;
            for (int y = 0; y < rows; ++y) {
                /* the pixel's shares of the cover, the reflection and the paper, of 256 */
                unsigned out, cover = bg, cw = 0;
                float a = y > top ? y : top, b = y + 1 < bot ? y + 1 : bot, q = (b - a) / 4;
                if (b > a) {
                    cover = average(bilerp(tex, t, u, (a + q - top) * k),
                                    bilerp(tex, t, u, (b - q - top) * k));
                    cw = (unsigned)((b - a) * 256);
                }
                if (cw == 256)
                    out = cover;
                else {
                    unsigned mirror = bg, mw = 0, alpha = 0;
                    a = y > bot ? y : bot, b = y + 1 < bot + fade ? y + 1 : bot + fade;
                    if (b > a) {
                        q = (b - a) / 4;
                        unsigned s = average(bilerp(tex, t, u, t - (a + q - bot) * k),
                                             bilerp(tex, t, u, t - (b - q - bot) * k));
                        alpha = (unsigned)(SLANT_REFLECT_A * (1 - ((a + b) / 2 - bot) / fade));
                        mirror = lerp(bg, s, alpha);
                        mw = (unsigned)((b - a) * 256);
                    }
                    const unsigned w[4] = { cw, mw, 256 - cw - mw, 0 };
                    out = mw == 256 ? mirror : tap4(cover, mirror, bg, bg, w);
                    if (!bg) {
                        unsigned opacity = (cw * 255 + mw * alpha + 128) >> 8;
                        out = (out & 0xffffffu) | (opacity << 24);
                    }
                }
                unsigned *px = d + y * pitch + x;
                *px = half ? average(*px, out) : out;
            }
        }
}

/* Classic's art over stock's flat cover, on the page's grey paper or clear over Blur, rendered
 * again only when the cover (its url, size and 8 x 8 of its pixels: the player writes every track's
 * cover to the same file, so its name tells none apart) or the ground changes. The one frame serves
 * local Now Playing and Classic's source page (now_playing.c stream_ipod): the
 * key says whose cover it holds, so a page coming back redraws its own. Its layout (fixed
 * while the page is open) makes the art's widget taller
 * than wide (tools/ipod.py np_ipod), room for the reflection under it, so a repaint of the bar
 * below repaints it too.
 * ponytail: stock still draws its flat cover under the frame each paint, as it always did; a 16-bit
 * decode, or no memory for the frame or texture, leaves stock's, scale_auto in the taller box. */
static struct {
    void *frame;
    unsigned key;
} slant;

void coverflow_slant_close(void) {
    if (slant.frame) bitmap_destroy(slant.frame);
    memset(&slant, 0, sizeof slant);
}

static void *slant_image(widget_t *w, const char *url, int clear) {
    static const unsigned char at[4][4] = BITMAP_RGBA_AT;
    unsigned bitmap[64]; /* bitmap_t */
    if (!url || !*url || widget_load_image(w, url, bitmap))
        return 0; /* stock's copy: kept loaded */
    unsigned bw = bitmap[0], bh = bitmap[1], format = ((unsigned short *)bitmap)[7] - 1u;
    unsigned stride = bitmap_get_line_length(bitmap);
    const unsigned char *data = format < 4 && cover_rows_fit(bw, bh, stride, 8192)
                                    ? bitmap_lock_buffer_for_read(bitmap)
                                    : 0;
    if (!data) return 0;
    int side = I(w, W_W), rows = I(w, W_H), t = 2 * side;
    unsigned paper = scheme()->paper & 255;
    unsigned key =
        hash_bytes(fnv(FNV_SEED, (const unsigned char *)url), (const unsigned char *)bitmap, 8) ^
        paper ^ ((unsigned)clear << 8);
    for (unsigned j = 1; j < 16; j += 2)
        for (unsigned i = 1; i < 16; i += 2)
            key = hash_bytes(key, data + bh * j / 16 * stride + bw * i / 16 * 4, 4);
    const unsigned *f = slant.frame; /* bitmap_t: width @0, height @4 */
    if (f && (f[0] != (unsigned)side || f[1] != (unsigned)rows)) coverflow_slant_close();
    if (!slant.frame) slant.frame = opaque_frame(side, rows, 1);
    unsigned *tex = slant.frame && key != slant.key ? calloc((unsigned)(t * t), 4) : 0;
    unsigned *d = tex ? (unsigned *)bitmap_lock_buffer_for_write(slant.frame) : 0;
    if (d) { /* fitted whole and centred on the paper */
        unsigned fit = bw > bh ? bw : bh;
        int aw = (int)(t * bw / fit), ah = (int)(t * bh / fit);
        if (aw != t || ah != t)
            for (int i = 0; i < t * t; ++i) tex[i] = 0xff000000u | paper * 0x010101u;
        box_filter(data, stride, at[format], bw, bh, tex + (t - ah) / 2 * t + (t - aw) / 2, t, aw,
                   ah, 0, aw, paper * 0x010101u);
        slant_render(d, (int)(bitmap_get_line_length(slant.frame) / 4), side, rows, tex, t,
                     clear ? CF_CLEAR : paper);
        unsigned short *flags = (unsigned short *)((char *)slant.frame + 0xc);
        *flags = (*flags & ~(1u | BITMAP_PREMULTI)) | (clear ? BITMAP_PREMULTI : 1);
        bitmap_unlock_buffer(slant.frame);
        slant.key = key;
    }
    free(tex);
    bitmap_unlock_buffer(bitmap);
    return slant.key == key ? slant.frame : 0;
}

void coverflow_slant(widget_t *w, canvas_t *canvas, void *blur) {
    if (coverflow_landing()) {
        land_art(w, canvas);
        return;
    }
    void *frame = slant_image(w, widget_get_prop_str(w, "image", (void *)0), blur != 0);
    if (frame) {
        int r[4] = { 0, 0, I(w, W_W), I(w, W_H) };
        if (blur) { /* Replace stock's flat cover with the visible part of the page. */
            int x = I(canvas, CANVAS_X), y = I(canvas, CANVAS_Y), old[4], src[4];
            if (!clip_within(canvas, old, src, x, y, r[2], r[3])) return;
            int dst[4] = { src[0] - x, src[1] - y, src[2], src[3] };
            canvas_draw_image(canvas, blur, src, dst);
        }
        canvas_draw_image(canvas, frame, r, r);
    }
}

/* The theme's pane shadow down the panel's left edge at x, y. */
static void pane_shadow(canvas_t *canvas, int x, int y, int h) {
    const theme_t *T = theme();
    int sw = T->pane_shadow_w;
    for (int i = 0; i < sw; ++i) {
        stock_canvas_set_fill_color(canvas, (RGBA(T->pane_shadow) & 0xffffff) |
                                                (unsigned)T->pane_shadow_a[i] << 24);
        canvas_fill_rect(canvas, x + i, y, 1, h);
    }
}

/* n of what the caption counts, in t: "1 Song", "12 Songs"; 0: unknown, none. */
static int pane_count(char *t, unsigned size, unsigned n, const char *one, const char *many) {
    return !n ? 0 : tk_snprintf(t, size, n == 1 ? one : many, n);
}

/* The caption of the row's pane in t, its length. */
static int pane_caption(char *t, unsigned size) {
    unsigned at, n;
    switch (home.kind) {
    case PANE_NOW:
        queue_now(&at, &n);
        return pane_count(t, size, n, tr("%u Song"), tr("%u Songs"));
    case PANE_LIBRARY:
    case PANE_SHUFFLE:
        return pane_count(t, size, (unsigned)home.songs, tr("%u Song"), tr("%u Songs"));
    case PANE_COVERFLOW:
        return pane_count(t, size, (unsigned)home.albums, tr("%u Album"), tr("%u Albums"));
    case PANE_GAMES:
        return pane_count(t, size, (unsigned)home.games, tr("%u Game"), tr("%u Games"));
    case PANE_STREAM:
        return pane_count(t, size, (unsigned)home.services, tr("%u Service"), tr("%u Services"));
    case PANE_SETTINGS:
        return home.free_tenths ? tk_snprintf(t, size, tr("%u.%u GB Free"), home.free_tenths / 10,
                                              home.free_tenths % 10)
                                : 0;
    default:
        break;
    }
    return 0;
}

/* A Streaming row's image widget for the pane: a card app's own file, or the build's copy of a
 * fixed service's icon at the pane's size (tools/build.py), in t. */
static const char *service_icon(widget_t *image, char *t, unsigned size) {
    const char *icon = image ? widget_get_prop_str(image, "image", "") : "";
    if (tk_str_start_with(icon, "file://")) return icon;
    tk_snprintf(t, size, "classic_light_%s", icon);
    return t;
}

/* f, a bilinear blend's 1/256 step between two source pixels, steepened when n source pixels grow
 * to px: an edge then blends over one drawn pixel, not px/n of them. A card app's 52 px icon
 * stretched to 96 px plain bilinear was soft (#303). */
static unsigned sharp(unsigned f, unsigned px, unsigned n) {
    if (px <= n) return f;
    int s = ((int)f - 128) * (int)px / (int)n + 128;
    return s < 0 ? 0u : s > 256 ? 256u : (unsigned)s;
}

/* bitmap, the icon named name, sharp bilinear at the theme's px (sharp()), once for a name, so the
 * paints after it only draw it: alpha-weighted, as its edge's transparent pixels hold no colour.
 * bitmap itself when that can't be done.
 *
 * ponytail: one icon's frame, kept once made; the row's next app scales again. */
static void *pane_scaled(void *bitmap, const char *name, unsigned px) {
    static const unsigned char at[4][4] = BITMAP_RGBA_AT;
    unsigned *b = bitmap, w = b[0], h = b[1], format = ((unsigned short *)bitmap)[7] - 1u;
    if (!tk_strcmp(home.svc_name, name)) return home.svc;
    if (format >= 4 || !w || !h || w > 512 || h > 512) return bitmap;
    if (!home.svc) home.svc = bitmap_create_ex(px, px, px * 4, 1 /* RGBA8888 */);
    const unsigned char *data = home.svc ? bitmap_lock_buffer_for_read(bitmap) : 0;
    unsigned *d = data ? (unsigned *)bitmap_lock_buffer_for_write(home.svc) : 0;
    if (!d) {
        if (data) bitmap_unlock_buffer(bitmap);
        return bitmap;
    }
    const unsigned char *o = at[format];
    unsigned stride = bitmap_get_line_length(bitmap), line = bitmap_get_line_length(home.svc) / 4;
    for (unsigned y = 0; y < px; ++y) {
        /* the pixels' centres, in 1/256 of a source pixel */
        unsigned sy = (2 * y + 1) * h * 128 / px, y0 = sy < 128 ? 0 : (sy - 128) >> 8;
        unsigned fy = sharp(sy < 128 ? 0 : (sy - 128) & 255, px, h), y1 = y0 + 1 < h ? y0 + 1 : y0;
        for (unsigned x = 0; x < px; ++x) {
            unsigned sx = (2 * x + 1) * w * 128 / px, x0 = sx < 128 ? 0 : (sx - 128) >> 8;
            unsigned xf = sharp(sx < 128 ? 0 : (sx - 128) & 255, px, w),
                     x1 = x0 + 1 < w ? x0 + 1 : x0;
            const unsigned char *r0 = data + y0 * stride, *r1 = data + y1 * stride;
            const unsigned char *s[4] = { r0 + x0 * 4, r0 + x1 * 4, r1 + x0 * 4, r1 + x1 * 4 };
            unsigned k[4] = { (256 - xf) * (256 - fy), xf * (256 - fy), (256 - xf) * fy, xf * fy };
            unsigned r = 0, g = 0, bl = 0, a = 0; /* each under 2^16 x 255 x 255 */
            for (int i = 0; i < 4; ++i) {
                unsigned v = k[i] * s[i][o[3]];
                r += v * s[i][o[0]], g += v * s[i][o[1]], bl += v * s[i][o[2]], a += v;
            }
            d[y * line + x] = a ? (a >> 16) << 24 | bl / a << 16 | g / a << 8 | r / a : 0;
        }
    }
    bitmap_unlock_buffer(home.svc);
    bitmap_unlock_buffer(bitmap);
    tk_snprintf(home.svc_name, sizeof home.svc_name, "%s", name);
    return home.svc;
}

/* The pane on a Streaming row: its icon, a card app's scaled to the theme's size, else the card
 * apps' own, and its name in the count's place. A name too wide for the count's column shrinks to
 * three quarters of its size, then loses its end. A card app's file, up to 512 px square, leaves
 * the image cache once drawn or scaled: its scaled copy is what stays.
 * ponytail: a card app highlighted again after another decodes its file again; a scaled copy per
 * app if that shows on the wheel. */
static void pane_service(canvas_t *canvas, int x, int y) {
    const theme_t *T = theme();
    unsigned bitmap[64], s[33], n = 0; /* bitmap_t */
    char t[72];
    if (!home.row) return;
    const char *icon = service_icon(home.row_image, t, sizeof t);
    int side = T->pane_svc_px, card = tk_str_start_with(icon, "file://");
    int src[4] = { 0, 0, side, side },
        dst[4] = { x + T->pane_svc_x, y + T->pane_svc_y, side, side };
    if (card && home.svc && !tk_strcmp(home.svc_name, icon)) {
        canvas_draw_image(canvas, home.svc, src, dst);
    } else {
        int own = !widget_load_image(home.art, icon, bitmap);
        if (own || !widget_load_image(home.art, "classic_light_stream_app", bitmap)) {
            void *art = own && (int)bitmap[0] != side && card
                            ? pane_scaled(bitmap, icon, (unsigned)side)
                            : bitmap;
            if (art == bitmap) src[2] = (int)bitmap[0], src[3] = (int)bitmap[1];
            canvas_draw_image(canvas, art, src, dst);
        }
        if (own && card) widget_unload_image(home.art, bitmap);
    }
    widget_t *label = home.row_label;
    const unsigned *name = label ? widget_get_text(label) : (const unsigned *)0;
    while (name && name[n] && n < 32) s[n] = name[n], ++n;
    if (!n) return;
    /* the flat look's: quiet in the system's face, final */
    int box[4] = { x, y + T->pane_count_y, T->pane_count_w, 24 }, px = T->pane_count_px, face = px,
        flat = flat_pages();
    canvas_set_font(canvas, flat ? (const char *)0 : theme_face(s, (int)n, &face), (unsigned)face);
    float w = canvas_measure_text(canvas, s, n);
    if (w > box[2]) {
        int fit = (int)((float)px * box[2] / w), least = px * 3 / 4;
        face = px = fit > least ? fit : least;
        canvas_set_font(canvas, flat ? (const char *)0 : theme_face(s, (int)n, &face),
                        (unsigned)face);
        while (n > 1 && canvas_measure_text(canvas, s, n) > box[2]) s[--n - 1] = 0x2026;
    }
    s[n] = 0;
    if (flat)
        final_text(canvas, (const char *)0, s, box, (unsigned)px,
                   0xff000000u | flat_quiet[ipod_light()]);
    else
        draw_centred(canvas, s, n, box, (unsigned)px, RGBA(ipod_light() ? 0u : 0xffffffu));
}

#define PANE_APP_PX 96 /* the pane's icons' box (tools/art.py ICON_BOX) */
/* t, 1/256 of the way along the Classic icons' gradient (tools/art.py ICON_GRADIENT, in their box
 * from 2, -2 to 80, 92), to its alpha out of 256: 1, .9 at .42, .5 at .52, .3 at the end. */
static unsigned pane_fade(unsigned t) {
    static const unsigned short at[] = { 0, 108, 133, 256 }, a[] = { 256, 230, 128, 77 };
    unsigned i = t < at[1] ? 0 : t < at[2] ? 1 : 2;
    return a[i] - (a[i] - a[i + 1]) * (t - at[i]) / (at[i + 1] - at[i]);
}

/* home.app from a card app's pane.png: its alpha drawn as the theme's own icons are (pane_art),
 * look 0 Classic's white gradient with a 1 px outline at .42, 1 the flat look's white, 2 its ink on
 * the light half's pane, centred in their box. 0 when the file isn't 32-bit or doesn't fit. */
static int pane_tint(void *bitmap, int look) {
    static const unsigned char at[4][4] = BITMAP_RGBA_AT;
    unsigned *b = bitmap, w = b[0], h = b[1], format = ((unsigned short *)bitmap)[7] - 1u,
             n = PANE_APP_PX;
    if (format >= 4 || !w || !h || w > n || h > n) return 0;
    if (!home.app) home.app = bitmap_create_ex(n, n, n * 4, 1 /* RGBA8888 */);
    const unsigned char *data = home.app ? bitmap_lock_buffer_for_read(bitmap) : 0;
    unsigned *d = data ? (unsigned *)bitmap_lock_buffer_for_write(home.app) : 0;
    if (!d) {
        if (data) bitmap_unlock_buffer(bitmap);
        return 0;
    }
    unsigned stride = bitmap_get_line_length(bitmap), line = bitmap_get_line_length(home.app) / 4;
    unsigned ox = (n - w) / 2, oy = (n - h) / 2, ink = look ? flat_ink[look - 1] : 0xffffffu;
    unsigned rgb = (ink & 255) << 16 | (ink & 0xff00) | (ink >> 16 & 255); /* its bytes r, g, b */
    const unsigned char *o = at[format];
#define PANE_A(x, y) ((x) < w && (y) < h ? data[(y) * stride + (x) * 4 + o[3]] : 0u)
    for (unsigned y = 0; y < n; ++y)
        for (unsigned x = 0; x < n; ++x) {
            unsigned sx = x - ox, sy = y - oy, a = PANE_A(sx, sy);
            if (a && !look) {
                /* along the gradient from the pixel's centre, of 2 * (78² + 94²) */
                int dot = (2 * (int)x - 3) * 78 + (2 * (int)y + 5) * 94;
                unsigned t = dot <= 0 ? 0 : dot >= 29840 ? 256 : (unsigned)dot * 256 / 29840;
                unsigned fill = a * pane_fade(t) >> 8;
                /* the outline: a pixel by the clear */
                if (PANE_A(sx - 1, sy) < 128 || PANE_A(sx + 1, sy) < 128 ||
                    PANE_A(sx, sy - 1) < 128 || PANE_A(sx, sy + 1) < 128)
                    fill += a * 107 / 255 * (255 - fill) / 255;
                a = fill;
            }
            d[y * line + x] = a ? a << 24 | rgb : 0;
        }
#undef PANE_A
    bitmap_unlock_buffer(home.app);
    bitmap_unlock_buffer(bitmap);
    return 1;
}

/* A Home app's own image in its pane: pane.png in its folder, white on clear and
 * at most PANE_APP_PX either way, in the theme's icons' look and place (pane_tint). Read once for
 * the app and look, and again after home_counts' card read; 0 when it has none, for the Games icon.
 * ponytail: a file that isn't there is looked for at each paint until that read. */
static int pane_app(canvas_t *canvas, int x, int y, const char *id) {
    const theme_t *T = theme();
    int flat = flat_pages(), look = flat ? 1 + ipod_light() : 0, w = 0, h = 0;
    unsigned bitmap[64];                   /* bitmap_t */
    if (flat && !T->pane_icon_x) return 0; /* a flat pane that doesn't follow the rows */
    if (!*id) return 0;
    if (tk_strcmp(home.app_name, id) || (home.app_look != look && home.app_look >= 0)) {
        char dir[APP_DIR_SIZE], name[APP_DIR_SIZE + 16];
        card_app_dir(dir, id);
        tk_snprintf(name, sizeof name, "file://%s/pane.png", dir);
        home.app_look = -1;
        tk_snprintf(home.app_name, sizeof home.app_name, "%s", id);
        if (picture_size(name + 7, &w, &h) && w && h && w <= PANE_APP_PX && h <= PANE_APP_PX &&
            !widget_load_image(home.art, name, bitmap)) {
            if (pane_tint(bitmap, look)) home.app_look = look;
            widget_unload_image(home.art, bitmap);
        }
    }
    if (home.app_look < 0) return 0;
    int src[4] = { 0, 0, PANE_APP_PX, PANE_APP_PX },
        dst[4] = { x + T->pane_icon_x, y + T->pane_icon_y, PANE_APP_PX, PANE_APP_PX };
    canvas_draw_image(canvas, home.app, src, dst);
    return 1;
}

/* Split's panel in the theme's home_pane, the half's: the stops, its light, a shadow down its left
 * edge, the row's image from the theme (tools/art.py) and its caption. Raw colours, but the
 * caption's: ui_ink flips black to the light half's white paper, and the dark half draws white as
 * it is. The flat look's (flat_pages) is its own note, white or the ink on the light half's pane,
 * and the caption quiet in the system's face, final. */
void home_pane_paint(canvas_t *canvas, int x, int y, int w, int h) {
    const theme_t *T = theme();
    unsigned fill = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR), bitmap[64]; /* bitmap_t */
    int glass = card_theme_glass();
    if (glass) {
        stock_canvas_set_fill_color(canvas, RGBA(flat_page()));
        canvas_fill_rect(canvas, x, y, w, h);
    } else
        paint_stops(canvas, x, y, w, h, &T->home_pane[ipod_light()]);
    /* the light: a band per alpha, as eight bits can tell no finer */
    for (int a = glass ? 0 : T->pane_light_a, n = a; a > 0; --a) {
        int x0 = w * (n - a) / n;
        stock_canvas_set_fill_color(canvas, 0xffffffu | (unsigned)a << 24);
        canvas_fill_rect(canvas, x + x0, y, w * (n - a + 1) / n - x0, h);
    }
    if (!glass) pane_shadow(canvas, x, y, h);
    if (home.kind == PANE_SERVICE) {
        pane_service(canvas, x, y);
        stock_canvas_set_fill_color(canvas, fill);
        return;
    }
    int flat = flat_pages(), light = ipod_light();
    char name[40];
    int app = home.kind == PANE_PINNED ? pane_app(canvas, x, y, pinned_app())
                                       : home.kind == PANE_ROCKBOX && shortcut_is_app() &&
                                             pane_app(canvas, x, y, shortcut_app());
    if (!app && !widget_load_image(home.art, pane_art(home.kind, name, sizeof name), bitmap)) {
        int note = home.kind <= PANE_SHUFFLE;
        int src[4] = { 0, 0, (int)bitmap[0], (int)bitmap[1] },
            dst[4] = { x + (note ? T->pane_note_x : T->pane_icon_x),
                       y + (note ? T->pane_note_y : T->pane_icon_y), src[2], src[3] };
        canvas_draw_image(canvas, bitmap, src, dst);
        if (note && glass) {
            stock_canvas_set_fill_color(canvas, 0x60000000u | (RGBA(flat_page()) & 0xffffff));
            canvas_fill_rect(canvas, dst[0], dst[1], dst[2], dst[3]);
        }
    }
    char t[80]; /* "%u Services" in any language */
    if (pane_caption(t, sizeof t) > 0) {
        unsigned s[40], len = wide_text(s, 40, t);
        int box[4] = { x, y + T->pane_count_y, T->pane_count_w, 24 }; /* rect_t */
        if (flat)
            final_text(canvas, (const char *)0, s, box, T->pane_count_px,
                       0xff000000u | flat_quiet[light]);
        else
            draw_centred(canvas, s, len, box, T->pane_count_px, RGBA(light ? 0u : 0xffffffu));
    }
    stock_canvas_set_fill_color(canvas, fill);
}

/* A paint can't invalidate (AWTK drops it with the frame), so the frame after. */
static int pane_after(const void *unused) {
    home.pane_timer = 0;
    pane_invalidate();
    return 0; /* RET_REMOVE */
}

/* The row now highlighted on Home's surface: the pane follows it. No I/O: its image is in the image
 * cache (home_counts) and its caption in home. On a wheel move (painting 0) the pane joins the
 * row's frame; a paint catches every other way a row changes (Return's first row, a tap, a list
 * sliding in). Names are compared only when the row changes. */
void coverflow_home_row(widget_t *surface, widget_t *row, int id, int painting) {
    if (row == home.row || !home.art || !theme()->pane_icon_x || ipod_home()) return;
    home.row = row;
    void *list = P(surface, W_PARENT);
    const char *name = widget_get_prop_str(row, "name", "");
    int kind = PANE_LIBRARY;
    if (!row_preview_on())
        kind = PANE_NOW; /* Row Preview off: Now Playing's on every row */
    else if (list == home.sets)
        kind = PANE_SETTINGS;
    else if (list == home.lib)
        kind = id == 1 ? PANE_SHUFFLE : PANE_LIBRARY; /* after Search */
    else if (list == home.stream) {
        kind = PANE_SERVICE;
        home.row_image = widget_lookup_by_type(row, "image", 0);
        home.row_label = widget_lookup_by_type(row, "hscroll_label", 0);
    } else {
        static const char *const names[] = { "img_playing",    "img_library",  0,
                                             "img_cover_flow", "img_folder",   0,
                                             "img_rockbox",    "img_services", "img_settings" };
        for (unsigned i = 0; i < sizeof names / sizeof *names; ++i)
            if (names[i] && !tk_strcmp(name, names[i])) kind = (int)i;
        /* a set without home_lib: stock's name */
        if (!tk_strcmp(name, "img_stream")) kind = PANE_STREAM;
        if (!tk_strcmp(name, "img_pinned")) {
            int target = pinned_target();
            kind = target == PIN_APP ? PANE_PINNED : target == PIN_GAMES ? PANE_GAMES : PANE_NOW;
        }
        if (kind == PANE_ROCKBOX) { /* the Shortcut row: the Games icon, its count only for Games;
                                     * the Podcasts and Audiobooks folders, Folder's icon */
            const char *s = ipod_home_shortcut();
            kind = shortcut_is_app()                                          ? PANE_ROCKBOX
                   : !tk_strcmp(s, "Games")                                   ? PANE_GAMES
                   : !tk_strcmp(s, "Shuffle")                                 ? PANE_SHUFFLE
                   : !tk_strcmp(s, "Podcasts") || !tk_strcmp(s, "Audiobooks") ? PANE_FOLDER
                   : !tk_strcmp(s, "Sleep Timer")                             ? PANE_SLEEP
                                                                              : PANE_LIBRARY;
        }
    }
    if (kind == home.kind && kind != PANE_SERVICE) return;
    home.kind = kind;
    if (painting)
        rearm(&home.pane_timer, pane_after, 0);
    else
        pane_invalidate();
}

#define PANE_COUNT_MS 400  /* once Home has slid back */
#define PANE_BOOT_MS 1500  /* once boot's first paints are over */
#define PANE_READ_MS 60000 /* the card's I/O, at most this often */
/* The two counts, a whole library's grouping among them, take seconds on a large one: off the UI
 * thread, and home_counts publishes them. -1: no answer. */
static void *count_worker(void *unused) {
    home.got_songs = library_count("select count(*) from songtable where " MUSIC_WHERE);
    /* Coverflow's rows: a row per album, and one for all the songs with no album */
    if (home.got_albums < 0)
        home.got_albums = library_count("select sum(e=0)+max(e) from (select ifnull(album,'')='' e "
                                        "from songtable where " MUSIC_WHERE ALBUM_GROUP ")");
    home.counting = 2;
    return 0;
}

/* The pane's captions and images, once Home's window is back on top and after boot: not on a wheel
 * move, and at most one query per library change, or per Home after one that failed. A scan
 * running: the counts it will change are unknown, and this looks again until it ends. Home in Full
 * or Carousel, or Row Preview off, shows no count and asks nothing; the next foreground asks.
 * ponytail: home_pane_read's card I/O stays on the UI thread (addon_scan's table is the UI's) at
 * most once a PANE_READ_MS, so a fresh app or the free space can lag that long. */
static int home_counts(const void *unused) {
    int answered = home.counting == 2;
    if (answered) {
        pthread_join(home.count_thread, 0);
        home.counting = 0;
        home.counted = home.got_songs >= 0 && home.got_albums >= 0;
        if (home.counted) home.songs = home.got_songs, home.albums = home.got_albums;
        pane_invalidate();
    }
    if (home.counting) return 8; /* RET_REPEAT */
    unsigned gen = library_gen;
    if (library_scanning()) {
        if (home.songs || home.albums) pane_invalidate();
        home.songs = home.albums = home.counted = 0;
        return 8;
    }
    int pane = !ipod_home() && row_preview_on(); /* the counts' only reader */
    if (pane && (gen != home.asked || (!home.counted && !answered))) {
        home.asked = gen;
        /* Coverflow's own list when it has one */
        home.got_albums = coverflow_count(gen);
        home.counting = 1;
        if (!pthread_create(&home.count_thread, 0, count_worker, 0)) return 8;
        home.counting = 0;
    }
    home.count_timer = 0;
    if (!pane) return 0; /* RET_REMOVE */
    unsigned now = time_now_ms();
    if (!home.pane_read || now - home.pane_read >= PANE_READ_MS) {
        home.pane_read = now | 1;
        home_pane_read(&home.services, &home.games, &home.free_tenths);
        home.app_name[0] = home.svc_name[0] = 0; /* the apps' pane.png and icon, read again */
        unsigned bitmap[64]; /* bitmap_t: decoded once, so no row's first show reads it */
        char name[40];
        for (unsigned i = 0; i < sizeof pane_icons / sizeof *pane_icons; ++i)
            widget_load_image(home.art, pane_art(i, name, sizeof name), bitmap);
        pane_invalidate();
    }
    return 0;
}

static int home_foreground(void *ctx, event_t *event) {
    rearm(&home.count_timer, home_counts, PANE_COUNT_MS);
    /* The pane's kind again: Row Preview may have changed in Settings. A service's pane paints
     * before its list names the row again, so its row stays unless the preview went off. */
    if (home.kind != PANE_SERVICE || !row_preview_on()) home.row = 0;
    return 0;
}

/* Limit both the unlinked file kept in /tmp and the bytes compared on the UI thread.
 * Larger covers load as usual. */
#define HOME_KEEP_BYTES (128u * 1024)

/* The cover thread unlinks the old file before writing the next. Compare the open files
 * only if the old one still matches the texture and their sizes agree. */
static int cover_same(void *f, unsigned left) {
    unsigned old[36];
    if (!home.from || __fxstat(3, fileno(home.from), old) || old[12] != left ||
        cover_stamp(old) != home.written || fseek(home.from, 0, 0))
        return 0;
    char was[2048], now[2048];
    for (unsigned n; left; left -= n) {
        n = left < sizeof now ? left : sizeof now;
        if (fread(now, 1, n, f) != n || fread(was, 1, n, home.from) != n || memcmp(was, now, n))
            return 0;
    }
    return 1;
}

/* tex is no longer of home.from, or of an album. */
static void cover_forget(void) {
    if (home.from) fclose(home.from);
    home.from = 0;
    home.album = 0;
}

/* The player's cover, else the Coverflow cache of the track's album (now_tag), else the theme's
 * pane or the placeholder. The player's files belong to the track whose path it copies to
 * g_lastcover_url after writing them, so right after a track change they count only once that is
 * this track. Runs when a window or the status bar paints and on the lit status bar tick, for Home
 * in Split, and reloads only when the track, the cover it can use or its parsed tags change;
 * home_repaint then shows the new art whole. A cover that pans is kept when the player's new file
 * holds the same picture (cover_same), and until that file is written when the new track is of the
 * same album. */
void coverflow_home_art(widget_t *top) {
    if (!home.art || top != home.win || !widget_get_visible(home.art)) return;
    if (!home.drift && drift_live()) {
        home.drift_last = time_now_ms();
        home.drift = timer_add(home_drift, (void *)0, DRIFT_TICK_MS);
    }
    unsigned pos, n;
    void *r = queue_now(&pos, &n);
    const char *path = r ? P(r, REC_PATH) : (void *)0;
    const char *cover;
    unsigned char type = now_cover(r, &cover);
    const char *name = now_tag(r, REC_ALBUM);
    unsigned album = tags_key(now_tag(r, REC_ARTIST), name), written = now_cover_written(cover);
    unsigned key = hash_bytes(hash_bytes(fnv(FNV_SEED, (const unsigned char *)path), &type, 1),
                              (const unsigned char *)&album, sizeof(album)) ^
                   written;
    const char *player = cover;
    if (card_home & CARD_HOME_ART) key = card_rules_art(&cover, key); /* a card theme's turn */
    /* A blurred panel also bakes in Light Mode, even on the same paper. */
    unsigned paper = flat_page(), caption = 0;
    int blur = blurred_cover();
    if (blur) paper |= 1u << (24 + ipod_light());
    if (blur || glass_cover())
        caption = fnv(album ^ pos, (const unsigned char *)now_tag(r, REC_TITLE));
    int same_paper = home.paper == paper;
    if (key == home.key && same_paper) goto retained;
    home.key = key;
    unsigned held = cover == player && name && *name ? album : 0;
    if (!cover && !type && home.tw && held && held == home.album && same_paper) goto retained;
    /* A new song can replace the file between the stat and the open. Check the file we got. */
    unsigned info[36];
    void *from = cover && cover == player && written ? fopen(cover + 7, "rbe") : 0;
    if (from && (__fxstat(3, fileno(from), info) || !info[12] || info[12] > HOME_KEEP_BYTES ||
                 cover_stamp(info) != written)) {
        fclose(from);
        from = 0;
    }
    int same = same_paper && from && cover_same(from, info[12]);
    cover_forget();
    home.album = held, home.paper = paper;
    home.from = from, home.written = written;
    if (same) goto retained;
    home.pane = 0;
    char url[600] = "file://";
    if (r) art_path(url + 7, album, "");
    unsigned size[2] = { 0, 0 };
    int ch = client_h(), fw = HOME_PW, fh = ch;
    home.tw = 0;
    const char *src = cover;
    /* the player writes every track's cover to the same file: drop AWTK's cached bitmap of the
     * last track's, or the new track shows it (Enlarged Art does the same) */
    if (cover) image_manager_unload_bitmap_by_name(image_manager(), cover);
    int pans = cover ? home_tex(cover) : -1;
    if (pans < 0 && r) pans = home_tex(url), src = url;
    if (pans <= 0 && home.blur) {
        bitmap_destroy(home.blur);
        home.blur = 0;
    }
    /* Only retain the source of a panning cover that stayed put throughout the decode. */
    if (from && (pans <= 0 || src != cover || now_cover_written(cover) != written)) {
        fclose(from);
        home.from = 0;
    }
    if (pans > 0) {
        image_base_set_image(home.art, ""); /* home_paint draws it */
    } else {
        int shown = pans == 0 && image_show(home.art, src, size);
        if (!shown && pans == 0 && src != url && r && glass_cover()) /* not tried in home_tex */
            shown = image_show(home.art, url, size);
        if (!shown && (theme()->home_pane[ipod_light()].n || card_theme_glass())) {
            image_base_set_image(home.art, ""); /* home_pane_paint draws it, the whole panel */
            home.pane = 1;
        } else {
            /* still, sized to the image's fit and centred, so the native fill draws it whole and
             * the clip crops it evenly */
            if (!shown && !image_show(home.art, HOME_PLACEHOLDER, size))
                image_base_set_image(home.art, HOME_PLACEHOLDER);
            home_fit(size[0], size[1], &fw, &fh);
        }
    }
    int y = glass_cover() && !home.pane && !home.blur
                ? HOME_COVER_Y - (320 - ch) - (fh - HOME_COVER) / 2
                : (ch - fh) / 2;
    widget_move_resize(home.art, HOME_SPLIT_W + (HOME_PW - fw) / 2, y, fw, fh);
    home.caption_key = caption;
    rearm(&home.repaint, home_repaint, 0);
    return;
retained:
    /* The title and artist can change even when we reuse the same pixels. */
    if (caption != home.caption_key && (home.blur || glass_cover()) && pane_covers()) {
        if (!home.pane_timer) rearm(&home.pane_timer, pane_after, 0);
        if (home.pane_timer) home.caption_key = caption;
    }
}

/* The art paints only inside its panel and the lists only left of it, so a sliding list
 * never covers the art: ringnav_paint_bg narrows the canvas clip (screen coordinates; the canvas
 * origin is the widget's) before stock draws it, and ringnav_paint puts the old clip back after its
 * children, the pan's frame painted inside it first. */
void coverflow_home_clip(widget_t *w, canvas_t *canvas, int begin) {
    /* Paint the whole pane, including any space below a short menu. */
    if (begin && w && w == home.win && card_theme_glass() && home_blur(w))
        blur_draw(canvas, home.blur, 0, 320 - client_h(), 375, client_h());
    if (!w ||
        (w != home.art && w != home.list && w != home.sets && w != home.lib && w != home.stream))
        return;
    int native = w == home.art && !home.blur && pane_covers() && glass_cover();
    if (!begin) {
        if (native && home.clipped) { /* the captions sit below the crop */
            canvas_set_clip_rect(canvas, home.clip);
            home.clipped = 0;
        }
        int covers = pane_covers();
        if (w == home.art && covers && (home.tw || native)) home_paint(canvas);
        /* The art's box is the image's fit, so the panel's edge and rows are measured from it. */
        else if (w == home.art && !covers)
            home_pane_paint(canvas, HOME_SPLIT_W - I(w, W_X), -I(w, W_Y), HOME_PW, client_h());
        /* a cover: the pane's own shadow over it, where the left column meets it */
        if (w == home.art && covers && theme()->pane_shadow_w) {
            unsigned fill = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR);
            pane_shadow(canvas, HOME_SPLIT_W - I(w, W_X), -I(w, W_Y), client_h());
            stock_canvas_set_fill_color(canvas, fill);
        }
        if (home.clipped) canvas_set_clip_rect(canvas, home.clip);
        home.clipped = 0;
        return;
    }
    /* A native list layout counts hidden children again. Keep touch and wheel bounds equal. */
    if (w == home.list && home.view) I(home.view, VIEW_CONTENT_H) = home.content;
    int clip[4], art = w == home.art, x = HOME_SPLIT_W,
                 pane = widget_get_visible(home.art) ? x : 375;
    if (native) {
        rect_t r = home_cover();
        clip_within(canvas, home.clip, clip, I(canvas, CANVAS_X) + r.x, I(canvas, CANVAS_Y) + r.y,
                    r.w, r.h);
    } else {
        clip_within(canvas, home.clip, clip, I(canvas, CANVAS_X) - I(w, W_X) + (art ? x : 0),
                    I(canvas, CANVAS_Y) - I(w, W_Y) + (art ? 0 : I(w, W_Y)), art ? 375 - x : pane,
                    art ? client_h() : I(w, W_H));
    }
    canvas_set_clip_rect(canvas, clip);
    home.clipped = 1;
}

/* Whether w is in one of Home's menus (Minimal draws their labels, paint_caps). */
int coverflow_home_owns(widget_t *w) {
    for (; w && home.list; w = P(w, W_PARENT))
        if (w == home.list || w == home.sets || w == home.lib || w == home.stream) return 1;
    return 0;
}

/* Both menus' lists span outer, their rows and tap targets inner; labels start at x and end end
 * before the row's edge (Classic: before the chevron). */
static void home_width(widget_t *w, int outer, int inner, int x, int end, int depth) {
    int y = I(w, W_Y);
    if (!depth) {
        int mark = card_theme_home_mark();
        y = theme()->home_top;
        if (mark == HOME_MARK_CHEVRON || mark == HOME_MARK_NONE) {
            if (x > 18) x = 18;
            if (mark == HOME_MARK_CHEVRON && end < 22) end = 22;
        } else if (mark == HOME_MARK_PROMPT && w == home.list && x < 35) {
            x = 35;
        } else if (mark == HOME_MARK_DOT && x < 39) {
            x = 39;
        }
        /* home_list already caps the list and its scroll view at eight rows. */
        if (compact_glass()) {
            y = GLASS_MENU_TOP;
            if (outer == HOME_SPLIT_W) {
                /* Keep one column across palette changes. With the label's 2 px margins,
                 * 125 px fit from x 36, leaving 4 px before the chevron at x 165. */
                x = GLASS_MENU_TEXT - 2;
                end = 24;
            } else if (x < GLASS_MENU_TEXT)
                x = GLASS_MENU_TEXT;
        }
    }
    if (depth == 2 && P(w, W_PARENT) == home.view) {
        y = home.content;
        if (widget_get_visible(w)) home.content += I(w, W_H);
    }
    widget_move_resize(w, I(w, W_X), y, depth < 2 ? outer : inner, I(w, W_H));
    for (unsigned i = 0, n = widget_count_children(w); i < n; ++i) {
        widget_t *child = widget_get_child(w, i);
        if (!tk_strcmp(widget_get_type(child), "hscroll_label")) {
            widget_move_resize(child, x, I(child, W_Y), inner - x - end, I(child, W_H));
            /* Classic's face; Minimal paints its own (paint_caps) */
            theme_font(child, ROLE_HOME, -1);
        } else
            home_width(child, outer, inner, x, end, depth + 1);
    }
}

/* Shown, or hidden and taking no taps: hidden widgets keep theirs. */
void home_show(widget_t *w, int on) {
    widget_set_visible(w, on, 0);
    widget_set_sensitive(w, on);
    /* Opening or closing Settings also changes the backdrop below the list. */
    if (w == home.sets && card_theme_menu_backdrop()) widget_invalidate_force(home.win, 0);
}

/* Stored HOME=0/1/2 is Split/Full/Carousel in every theme: Split halves the screen, the art in the
 * right panel; Full hides the art and widens the list, its rows to the theme's home_full_row;
 * Carousel hides the art and shows stock's cards (tools/ipod.py ipod_home) in the
 * lists' place, and leaving it, the main list. Now Playing with no song loaded (queue_loaded, as an
 * iPod's), a card app's Shortcut without the app, and Folder and Streaming hidden in Home Screen,
 * are restacked last, as the native layout includes hidden rows, and made insensitive, as hidden
 * rows keep their taps. Now Playing's row moves the list's count and selection with it
 * (list_row_show): it comes and goes while Home shows (bar_sync). */
void coverflow_home_layout(void) {
    int mode = ipod_home(), full = mode == 1, carousel = mode == 2;
    const theme_t *T = theme();
    /* The art goes back to the panel; Split's next paint resumes the pan. */
    stop_timer(&home.drift);
    if (!home.list) return;
    /* Now Playing, Folder, both shortcuts and Streaming in their places (HOME_ROWS), then the
     * hidden ones last, as the native layout includes hidden rows; hidden, they take no taps (the
     * Shortcut would take Streaming's). ponytail: Carousel keeps Now Playing's, Folder's and
     * Streaming's cards, as it keeps the Shortcut's (below); Now Playing's card with nothing loaded
     * opens nothing (ringnav_playing). Building the carousel's cards again would take it out. */
    static const char *const rows[] = { "btn_playing", "btn_folder", "btn_rockbox", "btn_pinned",
                                        "btn_stream" };
    static const unsigned char at[] = { 0, 3, 4, 5, 6 };
    int shown[] = { home.playing = queue_loaded(), !pod_value(POD_HIDE_FOLDER), ipod_home_shown(),
                    pinned_shown(), !pod_value(POD_HIDE_STREAM) };
    for (int pass = 0; pass < 2; ++pass)
        for (unsigned i = 0; i < sizeof at; ++i) {
            widget_t *row = widget_lookup(home.list, rows[i], 1); /* not the carousel's cards */
            if (!row || (pass && shown[i])) continue;
            widget_restack(row, pass ? 7 : at[i]);
            if (!i && !pass) list_row_show(row, shown[i]); /* in its place: the selection's row */
            home_show(row, shown[i]);
        }
    widget_t *rockbox = widget_lookup(home.win, "btn_rockbox", 1);
    if (rockbox) {
        widget_set_text_utf8(widget_lookup(home.win, "label_rockbox", 1), tr(ipod_home_shortcut()));
        /* ponytail: the Shortcut card stays when the row hides (a card app's, not on the card; its
         * tap says so), as the slide_menu lays out hidden cards too; removing it would mean
         * re-adding it once the card has the app */
        if (home.carousel[0])
            widget_set_text_utf8(widget_lookup(home.carousel[0], "label_rockbox", 1),
                                 tr(ipod_home_shortcut()));
    }
    if (shown[3]) {
        int pin = pinned_target();
        widget_set_text_utf8(widget_lookup(home.list, "label_pinned", 1),
                             pin == PIN_APPS ? tr("Apps") : pinned_name(pin));
    }
    if (card_home & CARD_HOME_ROWS) card_rules_home(home.list); /* a card theme's, before widths */
    int split = HOME_SPLIT_W, outer = full ? 375 : split, inner = !full ? split : T->home_full_row,
        x = T->home_text_x, end = T->home_label_end[full];
    home.content = 0;
    home_width(home.list, outer, inner, x, end, 0);
    if (home.view) {
        int end_y = home.content - I(home.view, W_H);
        I(home.view, VIEW_CONTENT_H) = home.content;
        /* A row can disappear during a fling or with Settings scrolled into view. */
        view_still(home.view);
        if (end_y < 0) end_y = 0;
        int top = I(home.view, SCROLL_Y);
        if (top < 0 || top > end_y) scroll_view_set_offset(home.view, 0, top < 0 ? 0 : end_y);
    }
    if (home.sets) home_width(home.sets, outer, inner, x, end, 0);
    widget_move_resize(home.art, split, 0, 375 - split, client_h());
    widget_set_visible(home.art, !mode, 0);
    for (int i = 0; mode && i < 2; ++i) { /* Split's alone */
        widget_t *open = i ? home.stream : home.lib;
        if (!open || !widget_get_visible(open)) continue;
        home_show(open, 0);
        home_show(home.list, 1);
    }
    if (home.carousel[0] && carousel != widget_get_visible(home.carousel[0])) {
        for (int i = 0; i < 3; ++i) home_show(home.carousel[i], carousel);
        home_show(home.list, !carousel);
        if (home.sets) home_show(home.sets, 0);
    }
    home.key = ~0u; /* Split shows the current cover again, next frame if laid out mid-paint */
    cover_forget();
    rearm(&home.repaint, home_repaint, 0);
}

/* bar_sync, at each bar paint: Home laid out again when a song loads or the last goes, on screen or
 * under a page. */
void coverflow_home_sync(void) {
    if (home.list && home.playing != queue_loaded()) coverflow_home_layout();
}

/* Home's Settings row, as an iPod's submenu: the Settings list (stock's Playback and System
 * setting rows, which stock binds) slides in from the right over the list's place, the art staying;
 * Return (coverflow_home_back) slides the list back in from the left. Each list keeps its row. */
static void home_swap(widget_t *from, widget_t *to, int dx) {
    home_show(from, 0); /* only the shown list takes taps */
    /* A list still sliding goes to its rest first: push_x's goal, and where no push leaves it. */
    if (I(to, W_X)) widget_move_resize(to, 0, I(to, W_Y), I(to, W_W), I(to, W_H));
    push_x(to, dx, &motion_theme()->motion[MOTION_SWAP]);
    home_show(to, 1);
    bar_title_sync(home.win); /* the bar's text follows the list at once, not at its next second */
}

static int home_settings(void *ctx, event_t *event) {
    if (home.sets && !widget_get_visible(home.sets))
        home_swap(home.list, home.sets, I(home.list, W_W));
    return 0;
}

/* A list its page's constructor just filled, slid in in Home's rows' shape. service: Streaming's,
 * whose 70 px rows take Home's row height, and the build's icons are decoded now, not on the
 * wheel's path (coverflow_home_row). */
static void home_fill(widget_t *list, int service) {
    const theme_t *T = theme();
    home_width(list, HOME_SPLIT_W, HOME_SPLIT_W, T->home_text_x, T->home_label_end[0], 0);
    widget_t *view = widget_count_children(list) ? widget_get_child(list, 0) : (void *)0;
    widget_t *first = service ? widget_get_child(widget_get_child(home.list, 0), 0) : (void *)0;
    for (unsigned i = 0, n = view ? widget_count_children(view) : 0; i < n; ++i) {
        widget_t *row = widget_get_child(view, i);
        widget_t *b = widget_count_children(row) ? widget_get_child(row, 0) : (void *)0;
        if (!b) continue;
        int h = service ? I(first, W_H) : I(b, W_H);
        widget_move_resize(b, 0, service ? 0 : I(b, W_Y), HOME_SPLIT_W, h);
        if (service) {
            widget_t *label = widget_lookup_by_type(b, "hscroll_label", 0);
            unsigned bitmap[64]; /* bitmap_t */
            char t[72];
            const char *icon = service_icon(widget_lookup_by_type(b, "image", 0), t, sizeof t);
            if (label) widget_move_resize(label, I(label, W_X), 0, I(label, W_W), I(b, W_H));
            /* the build's icons; a card app's file waits for the pane (pane_service) */
            if (!tk_str_start_with(icon, "file://")) widget_load_image(home.art, icon, bitmap);
        }
    }
    widget_layout(list);
    home_swap(home.list, list, I(home.list, W_W));
}

/* Home's Library row in Split (a set with home_lib, Library on Home on): its rows slide in as
 * Settings' do, each filled by the page's own constructor (home.c library_rows) in Home's rows'
 * shape, and open what they open from the page. Full and Carousel keep the page. */
static int home_library(void *ctx, event_t *event) {
    if (ipod_home() || !home.lib || !home_lib_on()) return on_home_music_onclick(ctx, event);
    if (widget_get_visible(home.lib)) return 0;
    library_rows(home.lib);
    home_fill(home.lib, 0);
    return 0;
}

/* Streaming and the pinned Apps and Games lists share one surface. Leave PANE_SERVICE
 * before rebuilding, as it reads the old row. Zero asks the caller to open the full page. */
int coverflow_home_apps(int target) {
    if (ipod_home() || !home.stream) return 0;
    if (widget_get_visible(home.stream)) return 1;
    /* An empty pinned list has no selectable row to replace its preview. */
    home.kind = !target                                   ? PANE_STREAM
                : target == PIN_GAMES && row_preview_on() ? PANE_GAMES
                                                          : PANE_NOW;
    home.row = (void *)0;
    home_app_rows(home.stream, target, home.pin);
    home.pin = target;
    home_fill(home.stream, 1);
    return 1;
}
static int home_streaming(void *ctx, event_t *event) {
    return coverflow_home_apps(0) ? 0 : on_home_stream_onclick(ctx, event);
}

/* The list open on Home, 0: its main list. */
static widget_t *home_open(void) {
    return home.lib && widget_get_visible(home.lib)         ? home.lib
           : home.stream && widget_get_visible(home.stream) ? home.stream
           : home.sets && widget_get_visible(home.sets)     ? home.sets
                                                            : (void *)0;
}

/* Return on Home with a list open: 1 when it went back to the main list. */
int coverflow_home_back(widget_t *top) {
    widget_t *open = top == home.win ? home_open() : (void *)0;
    if (!open) return 0;
    home_swap(open, home.list, -I(home.list, W_W));
    return 1;
}

/* A hold going Home (navigation.c compact_now_playing) from under a list open there: the main list,
 * with no slide, as the windows over it are about to close. Only while this Home is the bottom
 * window but the bar (application_init's first), so its lists are alive. */
void coverflow_home_top(void) {
    widget_t *wm = window_manager();
    unsigned n = widget_count_children(wm),
             bottom = n && widget_get_child(wm, 0) == *(void *const *)system_bar;
    if (!home.win || bottom >= n || widget_get_child(wm, bottom) != home.win) return;
    widget_t *open = home_open();
    if (!open) return;
    home_show(open, 0);
    home_show(home.list, 1);
}

int coverflow_home_main(void) { return !home_open(); }

int coverflow_home_settings(widget_t *win) {
    return win == home.win && home.sets && widget_get_visible(home.sets);
}

/* Classic's bar title on Home (status_bar.c bar_title_sync). */
const char *coverflow_home_title(void) {
    widget_t *open = home_open();
    return !open                 ? show_q2pod() ? "Q2 Pod" : ""
           : open == home.lib    ? tr("Library")
           : open == home.stream ? home.pin == PIN_APPS    ? tr("Apps")
                                   : home.pin == PIN_GAMES ? tr("Games")
                                                           : tr("Streaming")
                                 : tr("Settings");
}

/* home_page_init: stock binds the name-matched img_* cards, then the Coverflow card binds here,
 * on its image as stock does, whatever stock returned. */
int coverflow_home(widget_t *win, void *ctx) {
    g_guideflag = 0; /* stock's first-boot guide stays off: Setup replaces it (setup.c) */
    int result = stock_home_trampoline(win, ctx);
    widget_on(widget_lookup(win, "img_cover_flow", 1), EVT_CLICK, coverflow_open, 0);
    widget_on(widget_lookup(win, "img_rockbox", 1), EVT_CLICK, home_shortcut_open, 0);
    widget_on(widget_lookup(win, "img_pinned", 1), EVT_CLICK, home_pinned_open, 0);
    widget_on(widget_lookup(win, "img_settings", 1), EVT_CLICK, home_settings, 0);
    home.win = win;
    widget_t *art = widget_lookup(win, "img_homeart", 1);
    home.art = art;
    home.clipped = 0;
    /* The fitted cover reaches under the list; taps there must still find the rows. */
    if (art) widget_set_sensitive(art, 0);
    widget_t *list = widget_lookup(win, "list_view_home", 1);
    home.list = list; /* a new Home window's own, so still the asset's width */
    home.view = widget_lookup(list, "scroll_view_home", 1);
    home.sets = widget_lookup(win, "list_view_homeset", 1);
    if (home.sets) widget_set_sensitive(home.sets, 0);
    home.lib = widget_lookup(win, "list_view_homelib", 1);
    if (home.lib) {
        widget_set_sensitive(home.lib, 0);
        widget_on(widget_lookup(win, "img_library", 1), EVT_CLICK, home_library, win);
    }
    home.stream = widget_lookup(win, "list_view_homestream", 1);
    home.pin = 0;
    if (home.kind == PANE_SERVICE) home.kind = PANE_STREAM; /* the last Home's rows */
    if (home.stream) {
        widget_set_sensitive(home.stream, 0);
        widget_on(widget_lookup(win, "img_services", 1), EVT_CLICK, home_streaming, win);
    }
    static const char *const carousel[] = { "slide_menu", "img_left", "img_right" };
    for (int i = 0; i < 3; ++i) home.carousel[i] = widget_lookup(win, carousel[i], 1);
    /* The carousel's own Coverflow and Shortcut cards; the lists' come first in the window. */
    widget_on(widget_lookup(home.carousel[0], "img_cover_flow", 1), EVT_CLICK, coverflow_open, 0);
    widget_on(widget_lookup(home.carousel[0], "img_rockbox", 1), EVT_CLICK, home_shortcut_open, 0);
    coverflow_home_layout();
    /* Home's Library list's Apps row, after an App Store install or remove (addon.c) */
    if (home.lib) widget_on(win, EVT_WINDOW_FOREGROUND, addon_apps_sync, win);
    if (theme()->pane_icon_x) {
        widget_on(win, EVT_WINDOW_FOREGROUND, home_foreground, 0);
        rearm(&home.count_timer, home_counts, PANE_BOOT_MS);
    }
    return result;
}

/* A song count reads songtable on its own connection: Home's count_worker or the scan dialog's
 * msg_count (classic_pages.c). Each flag is set on the UI thread before its thread starts:
 * msg_count's as the dialog loads, before stock's init starts the scan's thread, and Home starts no
 * count while a scan runs. So a scan that finds neither can drop the table. */
int library_counting(void) { return home.counting == 1 || msg_counting(); }
