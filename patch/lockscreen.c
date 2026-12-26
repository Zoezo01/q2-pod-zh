/* Lock screen (docs/internals.md#lock-screen): six built-in wallpapers, drawn here since the rootfs
 * has no room for image files, and the Large clock. */
#include "peq.h"

#define WALLS 6
#define WALL_BLACK (WALLS - 1) /* q2pod:black, the last: the window's own ground */
#define WALL_GRID 5            /* the colour field is evaluated every 5 pixels and interpolated */

typedef struct {
    float u, v, r, g, b;
} wall_point;

/* Inverse-distance-squared blend of the points: a mesh gradient with no edges. */
static void mesh(const wall_point *p, int n, float u, float v, float aspect, float *rgb) {
    float sum = 0, c[3] = { 0, 0, 0 };
    for (int i = 0; i < n; ++i) {
        float dx = (u - p[i].u) * aspect, dy = v - p[i].v, k = 1 / (0.06f + dx * dx + dy * dy);
        k *= k;
        sum += k, c[0] += k * p[i].r, c[1] += k * p[i].g, c[2] += k * p[i].b;
    }
    for (int i = 0; i < 3; ++i) rgb[i] = c[i] / sum;
}
static float clamp01(float x) { return x < 0 ? 0 : x > 1 ? 1 : x; }
/* A soft round falloff: 1 at the centre, 0 from radius r. */
static float glow(float dx, float dy, float r) {
    float t = clamp01(1 - (dx * dx + dy * dy) / (r * r));
    return t * t;
}
static void blend(float *rgb, float r, float g, float b, float t) {
    rgb[0] += (r - rgb[0]) * t, rgb[1] += (g - rgb[1]) * t, rgb[2] += (b - rgb[2]) * t;
}

/* The colour at (u, v), each 0..1 across the picture; aspect is width / height. */
static void wall_field(int id, float u, float v, float aspect, float *rgb) {
    static const wall_point aurora[] = {
        { 0.0f, 0.0f, 0.06f, 0.05f, 0.22f },   { 0.30f, 0.30f, 0.42f, 0.20f, 0.82f },
        { 0.80f, 0.20f, 0.08f, 0.62f, 0.70f }, { 0.62f, 0.78f, 0.80f, 0.22f, 0.58f },
        { 0.05f, 0.95f, 0.04f, 0.05f, 0.16f }, { 1.0f, 1.0f, 0.10f, 0.06f, 0.26f },
        { 1.0f, 0.0f, 0.05f, 0.18f, 0.35f },
    };
    static const wall_point sunrise[] = {
        { 0.82f, 0.10f, 1.00f, 0.74f, 0.38f }, { 0.08f, 0.05f, 0.96f, 0.56f, 0.46f },
        { 0.40f, 0.48f, 0.92f, 0.38f, 0.36f }, { 0.90f, 0.80f, 0.74f, 0.26f, 0.42f },
        { 0.12f, 0.98f, 0.36f, 0.12f, 0.32f }, { 0.55f, 1.05f, 0.50f, 0.16f, 0.36f },
    };
    float dx, dy;
    switch (id) {
    case 0: /* Aurora: indigo, violet, teal and magenta */
        mesh(aurora, sizeof aurora / sizeof *aurora, u, v, aspect, rgb);
        break;
    case 1: /* Sunrise: gold, coral and plum */
        mesh(sunrise, sizeof sunrise / sizeof *sunrise, u, v, aspect, rgb);
        break;
    case 2: { /* Graphite: dark machined aluminium with one soft diagonal sheen */
        float base = 0.19f - 0.10f * v, d = (u * aspect + 0.7f * v - 0.75f) / 0.42f;
        rgb[0] = rgb[1] = base, rgb[2] = base + 0.012f;
        float s = glow(d, 0, 1);
        rgb[0] += 0.11f * s, rgb[1] += 0.11f * s, rgb[2] += 0.12f * s;
        break;
    }
    case 3: { /* Tide: layered waves, deep navy into azure */
        static const float bands[][3] = { { 0.04f, 0.13f, 0.34f },
                                          { 0.06f, 0.24f, 0.52f },
                                          { 0.10f, 0.40f, 0.70f },
                                          { 0.30f, 0.62f, 0.86f } };
        rgb[0] = 0.02f, rgb[1] = 0.04f, rgb[2] = 0.12f + 0.06f * v;
        for (int k = 0; k < 4; ++k) {
            float crest =
                0.40f + 0.15f * (float)k +
                0.055f * sinf(6.2832f * (u * (0.9f + 0.15f * (float)k) + 0.27f * (float)k));
            float t = clamp01((v - crest + 0.02f) / 0.055f);
            t = t * t * (3 - 2 * t);
            blend(rgb, bands[k][0], bands[k][1], bands[k][2], t);
            float lip = clamp01(1 - (v - crest) * (v - crest) / 0.0009f); /* a faint bright crest */
            blend(rgb, 0.70f, 0.85f, 1.0f, 0.12f * lip * lip);
        }
        break;
    }
    case 4: /* Ember: Shanling red rising out of black */
        dx = (u - 0.5f) * aspect, dy = v - 1.15f;
        rgb[0] = 0.035f, rgb[1] = 0.02f, rgb[2] = 0.025f;
        blend(rgb, 0.62f, 0.04f, 0.08f, glow(dx, dy, 1.25f));
        blend(rgb, 0.98f, 0.30f, 0.12f, glow(dx, dy * 1.15f, 0.80f) * 0.85f);
        blend(rgb, 1.0f, 0.62f, 0.30f, glow(dx * 1.3f, dy * 1.5f, 0.55f) * 0.6f);
        break;
    default: /* Black */
        rgb[0] = rgb[1] = rgb[2] = 0;
        return;
    }
    /* A gentle vignette keeps the edges and the clock's top third calm. */
    dx = (u - 0.5f) * aspect, dy = v - 0.55f;
    float dark = 1 - 0.28f * clamp01((dx * dx + dy * dy) / 0.55f);
    for (int i = 0; i < 3; ++i) rgb[i] *= dark;
}

/* Hashed noise in -k/2..k/2. */
static float noise(unsigned x, float k) {
    x ^= x >> 16, x *= 0x7feb352du, x ^= x >> 15, x *= 0x846ca68bu;
    return ((float)((x ^ x >> 16) & 255) - 127.5f) / 255 * k;
}

/* The wallpaper id (0..WALLS-1) into w x h RGBA8888 pixels, stride in pixels. */
int wall_render(unsigned *dst, int stride, int w, int h, int id) {
    static const unsigned char bayer[16] = { 0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5 };
    int gw = w / WALL_GRID + 2, gh = h / WALL_GRID + 2;
    float *grid = calloc((unsigned)(gw * gh * 3), sizeof(float)), aspect = (float)w / (float)h;
    if (!grid) return 0;
    for (int j = 0; j < gh; ++j)
        for (int i = 0; i < gw; ++i)
            wall_field(id, (float)(i * WALL_GRID) / (float)(w - 1),
                       (float)(j * WALL_GRID) / (float)(h - 1), aspect, grid + (j * gw + i) * 3);
    for (int y = 0; y < h; ++y) {
        int j = y / WALL_GRID;
        float fy = (float)(y % WALL_GRID) / WALL_GRID;
        /* Graphite's brushed grain: each row its own shade, drifting slowly along it. */
        float row = id == 2 ? noise((unsigned)y, 0.035f) : 0;
        for (int x = 0; x < w; ++x) {
            int i = x / WALL_GRID;
            float fx = (float)(x % WALL_GRID) / WALL_GRID;
            const float *a = grid + (j * gw + i) * 3, *b = a + 3, *c = a + gw * 3, *d = c + 3;
            float grain = id == 2 ? row + noise((unsigned)(y * 977 + x / 24), 0.012f) : 0;
            float dither = ((float)bayer[(y & 3) * 4 + (x & 3)] + 0.5f) / 16;
            unsigned px = 0xff000000u;
            for (int k = 0; k < 3; ++k) {
                /* NOLINTNEXTLINE(clang-analyzer-security.ArrayBound): i + 1 < gw, j + 1 < gh */
                float top = a[k] + (b[k] - a[k]) * fx, bottom = c[k] + (d[k] - c[k]) * fx;
                float value = (top + (bottom - top) * fy + grain) * 255 + dither;
                px |= (unsigned)(value < 0 ? 0 : value > 255 ? 255 : (int)value) << (8 * k);
            }
            dst[y * stride + x] = px;
        }
    }
    free(grid);
    return 1;
}

#include "offsets.inc"
#include "playback.h"
#include "stock.h"
#include "theme.h"

extern int stock_saver_trampoline(widget_t *, void *), stock_saverrows_trampoline(widget_t *),
    stock_saverlist_trampoline(void), stock_savercover_trampoline(widget_t *);

/* The built-ins' names in the picture list and SYSSET SCREENSAVERPATH, by id. None is a file:
 * stock's lock window falls back to the name as an asset, finds none and draws nothing, and these
 * paint over it. */
static const char *const walls[WALLS] = { "q2pod:aurora", "q2pod:sunrise", "q2pod:graphite",
                                          "q2pod:tide",   "q2pod:ember",   "q2pod:black" };
#define PICTURE ((char *)g_screensaver_picture) /* 256 bytes */
#define PICTURES P(p_deque_screensaverlist, 0)

static struct {
    widget_t *img;
    void *full; /* the lock window's picture and its wallpaper */
    /* Classic's info screen (info_screen): its widgets while img is its picture; no picture
     * (the page shows), Black and Large's clock; its timer and the state it last painted. */
    widget_t *date, *card, *title, *artist, *hint;
    int built_in, info, page, black, large; /* built_in: img is a built-in's, either theme */
    int clock;                              /* Show Time on: the clock's tray and face paint */
    unsigned timer, shown;
    unsigned full_key; /* full's id, width and height, kept between windows */
    unsigned titles;   /* the song's title and artist last written to a lock window (lock_titles) */
    widget_t *thumb[WALLS];
    void *small[WALLS]; /* the picker's built-in thumbnails and theirs */
} lk __attribute__((section(".scratch")));

#define INFO_DATE_PX (theme()->font_px[ROLE_BAR])
#define INFO_TITLE_PX 27
#define INFO_ARTIST_PX 21
static int wall_id(const char *name) {
    for (int i = 0; name && i < WALLS; ++i)
        if (!strcmp(name, walls[i])) return i;
    return -1;
}

/* Only stock's two wallpaper validation calls use this; ordinary missing files still fail. */
int lockscreen_access(const char *path, int mode) {
    return wall_id(path) >= 0 ? 0 : access(path, mode);
}

static void *wall_bitmap(int w, int h, int id) {
    void *bm = bitmap_create_ex((unsigned)w, (unsigned)h, (unsigned)w * 4, 1 /* RGBA8888 */);
    unsigned *d = bm ? (unsigned *)bitmap_lock_buffer_for_write(bm) : 0;
    int ok = d && wall_render(d, (int)(bitmap_get_line_length(bm) / 4), w, h, id);
    if (d) bitmap_unlock_buffer(bm);
    if (!ok) {
        if (bm) bitmap_destroy(bm);
        return 0;
    }
    *(unsigned short *)((char *)bm + 0xc) |= 1; /* BITMAP_FLAG_OPAQUE: every pixel is */
    return bm;
}

/* A picture widget (ctx) goes: its pointer must never match a later widget at the same address. A
 * widget already replaced by a newer one matches nothing here. */
static int forget(void *ctx, event_t *event) {
    if (ctx == lk.img) { /* full stays for the next lock window */
        lk.img = lk.date = lk.card = lk.title = lk.artist = lk.hint = 0;
        lk.info = 0;
        stop_timer(&lk.timer);
    }
    for (int i = 0; i < WALLS; ++i)
        if (ctx == lk.thumb[i]) {
            if (lk.small[i]) bitmap_destroy(lk.small[i]);
            lk.thumb[i] = lk.small[i] = 0;
        }
    return 0;
}

/* get_screensaver_image: stock lists screensaver_default and up to five card images, and resets a
 * picture that is neither the default nor a file. The built-ins go between them, and a built-in
 * that was picked is kept. */
int lockscreen_images(void) {
    char saved[256], cards[5][256];
    memcpy(saved, PICTURE, sizeof saved);
    saved[255] = 0;
    int result = stock_saverlist_trampoline();
    void *list = PICTURES;
    unsigned n = list ? deque_size(list) : 0, kept = 0;
    for (; n > 1; --n) { /* no pop_front in demo: take the card images off the back */
        const char *s = deque_at(list, n - 1);
        if (wall_id(s) < 0 && kept < 5) snprintf(cards[kept++], sizeof *cards, "%s", s);
        deque_pop_back(list);
    }
    if (n) {
        for (int i = 0; i < WALLS; ++i) _deque_push_back(list, walls[i]);
        while (kept) _deque_push_back(list, cards[--kept]);
    }
    if (wall_id(saved) >= 0 && strcmp(PICTURE, saved)) { memcpy(PICTURE, saved, sizeof saved); }
    return result;
}

/* The Large clock: the date (22 px) centred on a top line at y 14 with the battery percent at its
 * right end, wide enough for "100%", when the Battery setting shows a percentage (the icon hides;
 * stock never sets their visibility), the time (116 px)
 * across the screen under it, all above the now-playing card (y 190). */
static void big_clock(widget_t *win) {
    widget_t *info = widget_lookup(win, "view_timeinfo", 1),
             *time = widget_lookup(win, "clock_time", 1),
             *date = widget_lookup(win, "clock_date", 1),
             *pct = widget_lookup(win, "label_battery", 1),
             *batt = widget_lookup(win, "img_battery", 1);
    if (!info || !time || !date || !pct || !batt) return;
    widget_move_resize(info, 0, 14, 375, 150);
    widget_move_resize(date, 0, 0, 375, 30);
    widget_move_resize(time, 0, 26, 375, 124);
    widget_move_resize(pct, 296, 3, 64, 24);
    widget_set_visible(batt, 0, 0);
    widget_set_visible(pct, ipod_battery() != 0, 0);
    widget_set_prop_int(date, "style:normal:font_size", 22);
    widget_set_prop_int(time, "style:normal:font_size", 116);
    widget_set_prop_str(date, "style:normal:text_align_h", "center");
    widget_set_prop_str(time, "style:normal:text_align_h", "center");
}

/* Classic's info screen: its hands, white on the dark face, and its pivot. */
static const clock_part_t info_hands[] = {
    { 0xffffff, 0, 5, 1, { { -15, 0 }, { -30, -70 }, { 0, -270 }, { 30, -70 }, { 15, 0 } } },
    { 0xffffff, 0, 5, 2, { { -13, 0 }, { -24, -80 }, { 0, -360 }, { 24, -80 }, { 13, 0 } } },
    { 0xffffff, 30, 0, 0, { { 0 } } },
    { 0x0c0f15, 12, 0, 0, { { 0 } } },
};
/* What the screen shows that no stock widget repaints: the minute, and the bar's battery and play
 * state, watched here so they never wait on the bar's own invalidates reaching a full-screen
 * window.
 *
 * ponytail: Bluetooth's and Wi-Fi's icons are not watched; one the bar's invalidate doesn't bring
 * shows at the next minute. Add them here if that is ever seen. */
static unsigned info_state(void) {
    return (unsigned)(clock_minutes() + 1) << 12 | bar_battery_key() << 2 |
           ((unsigned)bar_status() & 3);
}
/* Stock repaints its own labels. A look each second with the screen on, and a repaint only on a
 * change. With it off the timer stops, for the battery, and info_poll starts it again at the first
 * loop pass with it lit, the pass that repaints the whole screen. */
static int info_tick(const void *info) {
    if (!g_backlight_status) {
        lk.timer = 0;
        return 0; /* RET_OK: a timer's end */
    }
    unsigned now = lk.img ? info_state() : lk.shown;
    if (now != lk.shown) widget_invalidate_force(lk.img, 0);
    lk.shown = now;
    return 8; /* RET_REPEAT */
}
/* screen_action(0)'s disable_fb (tools/build.py LOCK_DARK_CALL). With the lock screen on and no
 * lock window up, the framebuffer is cleared first: stock's wake unblanks the panel on whatever the
 * framebuffer holds and opens the lock window after, so the page left at screen-off showed until
 * the lock window was painted. Both pages go black, so that moment is black. Stock's wake order is
 * untouched; a USB cable in or out is one of these wakes (check_usb_status). A wake that opens no
 * lock window (awake_screen: a prompt or message, a held Centre's Shut Down?) shows black until the
 * first lit loop pass repaints the whole screen.
 * ponytail: a screen-off and such a wake in one loop pass leave no pass dark, so the black stays
 * until something repaints; clearing at the lock wakes' enable_fb (0x4f38ac, 0x5060b8, and the
 * cable's 0x4f3e84 and 0x4f40b8) instead would spare them. */
int lockscreen_dark(void) {
    int fd = g_screensaver_mode && !g_lockscreen_pageflag ? open("/dev/fb0", 2) : -1; /* O_RDWR */
    if (fd >= 0) {
        unsigned v[40] = { 0 };                                   /* fb_var_screeninfo: 160 bytes */
        if (!ioctl(fd, 0x4600, v) && v[2] && v[3] && v[6] >= 8) { /* FBIOGET_VSCREENINFO */
            unsigned len =
                v[2] * v[3] * (v[6] / 8);        /* xres_virtual, yres_virtual, bits_per_pixel */
            void *p = mmap(0, len, 3, 1, fd, 0); /* PROT_READ | PROT_WRITE, MAP_SHARED */
            if (p != (void *)-1) memset(p, 0, len), munmap(p, len);
        }
        close(fd);
    }
    return disable_fb();
}

/* ringnav_input's, every event (e may be 0): 1 when it is taken here and stock never sees it. With
 * the lock screen up a finger down puts the wheel's volume panel away (stock's volume_dialog, a
 * full-screen window over the slider) and goes on to stock's lock window, or At a Glance's
 * (lockscreen_touch). With Return Unlocks off, Return does nothing on the lock window or its volume
 * panel: the panel is in front from navigator_to on but the key target only from its open event, so
 * its Return could still reach the lock window; a prompt (Shut Down?, a scan's) keeps Return. A
 * dropped Return doesn't hold the screen on. A dark Return is wake_gate's. */
int lockscreen_input(widget_t *wm, event_t *e) {
    if (!e || !g_lockscreen_pageflag) return 0;
    unsigned type = (unsigned)I(e, EVENT_TYPE), key = (unsigned)I(e, EVENT_KEY);
    widget_t *top = window_manager_get_top_window(wm);
    int vol = top && !tk_strcmp(widget_get_prop_str(top, "name", ""), "volume_dialog");
    int lock = top && !tk_strcmp(widget_get_prop_str(top, "name", ""), "saverscreen_page");
    if (type == EVT_POINTER_FIRST && vol) window_close(top);
    if (type >= EVT_POINTER_FIRST && type <= EVT_POINTER_ABORT)
        return lockscreen_touch(wm, e, type);
    int keyed = type == EVT_KEY_DOWN || type == EVT_KEY_UP || type == EVT_KEY_LONG;
    if (keyed && (key == KEY_PREV || key == KEY_NEXT) && pod_value(POD_LOCKWHEEL))
        return glance_wheel(wm, type, key); /* 0 under Default or dark: the volume, as ever */
    return keyed && key == KEY_RETURN && !pod_value(POD_LOCKRETURN) && (vol || lock);
}

/* The lock window's title and artist, as Now Playing's update draws them (g_song_name,
 * g_song_artist): stock writes them only as the window opens, so a song changed under it (a skip
 * from the side buttons, a headset or a car, a song's end) kept the last one's. Each loop pass with
 * the lock page lit, they are written again once the song's tags change. */
static void lock_titles(void) {
    if (!g_lockscreen_pageflag || !g_backlight_status) return;
    unsigned key = np_titles_key();
    widget_t *top = key != lk.titles ? window_manager_get_top_window(window_manager()) : 0;
    widget_t *t = top ? widget_lookup(top, "scrlabel_title", 1) : 0,
             *a = top ? widget_lookup(top, "scrlabel_artist", 1) : 0;
    if (!t && !a) return; /* not the lock window on top (a pop-up over it): the next pass */
    lk.titles = key;
    if (t && text_differs(t, (const char *)g_song_name))
        widget_set_text_utf8(t, (const char *)g_song_name);
    if (a && text_differs(a, (const char *)g_song_artist))
        widget_set_text_utf8(a, (const char *)g_song_artist);
}

void info_poll(void) {
    lock_titles();
    glance_poll();
    if (!lk.info || lk.timer || !g_backlight_status) return;
    lk.shown = info_state();
    rearm(&lk.timer, info_tick, 1000);
}
/* A label's face (0: the system font) and size, written again only when they change: stock writes
 * the text after the window loads, and the paint asks each time. Shared with lock_glance.c. */
void lock_face(widget_t *w, const char *face, int px) {
    /* a face is a literal: the payload's .rodata fits the low 24 bits */
    int key = px << 24 | (int)(long)face;
    if (w && widget_get_prop_int(w, "_ringnav_box", 0) != key) {
        widget_set_prop_int(w, "_ringnav_box", key);
        widget_set_prop_str(w, "style:normal:font_name", face ? face : "default");
        widget_set_prop_int(w, "style:normal:font_size", px);
    }
}
/* A label's face and size for its text, in any script: px, unless theme_face sets another size
 * for the text. */
static void info_face(widget_t *w, int px) {
    const char *face = theme_face(w ? widget_get_text(w) : 0, -1, &px);
    lock_face(w, face, px);
}
/* A label's box, face, size and colour, left unless it's centred. */
static void info_label(widget_t *w, int x, int y, int ww, int h, int px, const char *align) {
    if (!w) return;
    slider_label(w, x, y, ww, h, px, "classic-light");
    widget_set_prop_str(w, "style:normal:text_align_h", align);
}
/* A lock screen's battery percent, stock's label_battery or At a Glance's, at alpha a of 255: the
 * bar's charging colour while the bar shows charging (bar_battery_key: a cable Charge Limit holds
 * off is not), else white. Written and repainted only when its "_charging" changes; a layout that
 * writes the label white again clears that. */
void lock_battery_ink(widget_t *w, unsigned a) {
    int charging = !!(bar_battery_key() & 2);
    if (!w || widget_get_prop_int(w, "_charging", 0) == charging) return;
    widget_set_prop_int(w, "_charging", charging);
    widget_set_prop_int(w, "style:normal:text_color",
                        (int)(a << 24 | (RGBA(charging ? BATT_CHARGE_RGB : 0xffffff) & 0xffffffu)));
    widget_invalidate_force(w, 0);
}
/* saverscreen_battery_timer's one format for the lock clock (tools/build.py LOCK_CLOCK_FORMAT),
 * stock's hh:mm: with 24-Hour off, H:mm, the 12-hour hour without a leading zero. Stock calls it
 * after each write of its battery percent, beside the clock in view_timeinfo, which takes its ink
 * here. */
int lock_clock_format(widget_t *clock, const char *format) {
    if (clock) lock_battery_ink(widget_lookup(P(clock, W_PARENT), "label_battery", 0), 0xff);
    return digit_clock_set_format(clock, g_time24h_flag ? format : "H:mm");
}
/* Stock's window, stock's widgets, in screen pixels: over the picture or the page, the status bar
 * with the date, a tray with the clock, a tray with the song. A digit_clock formats itself each
 * second, so the date's format is all there is to set; both clocks keep stock's format otherwise.
 */
static void info_screen(widget_t *win, widget_t *img, int id) {
    int large = pod_value(POD_LOCKCLOCK);
    widget_t *info = widget_lookup(win, "view_timeinfo", 1),
             *time = widget_lookup(win, "clock_time", 1),
             *date = widget_lookup(win, "clock_date", 1),
             *pct = widget_lookup(win, "label_battery", 1),
             *batt = widget_lookup(win, "img_battery", 1),
             *bar = widget_lookup(win, "pgbar_battery", 1),
             *shade = widget_lookup(win, "view_shade", 1),
             *card = widget_lookup(win, "view_playinfo", 1),
             *cover = widget_lookup(win, "img_playcover", 1),
             *hint = widget_lookup(win, "img_slide", 1);
    /* Large's clock box holds its font, over the card's top rows: stock's card is above it, and
     * AWTK looks through the children from the last, so those taps stay the card's */
    if (info) widget_move_resize(info, 0, 0, 375, large ? 192 : 172);
    if (shade) widget_set_visible(shade, 0, 0);
    /* the bar's title: in its place, as far as the bar's middle (centred, a date would reach the
     * icons of a full bar), in its ink: white, which Light Mode's style hook flips */
    if (date) {
        info_label(date, bar_title_x(), bar_title_y(), 375 / 2 - bar_title_x(), 25, INFO_DATE_PX,
                   "left");
        widget_set_prop_int(date, "_final_n", 0);
        widget_set_prop_int(date, "style:normal:text_color", (int)RGBA(0xffffff));
        widget_set_prop_str(date, "format", "MMM D, Y");
    }
    if (time) {
        if (large)
            info_label(time, 16, 24, 343, 168, 166, "center");
        else
            info_label(time, 134, 44, 219, 116, 112, "center");
    }
    /* the bar has the battery. Hidden, not emptied: stock's battery timer (0x542874) writes its
     * image again */
    if (pct) widget_set_visible(pct, 0, 0);
    if (batt) widget_set_visible(batt, 0, 0);
    if (bar) widget_set_visible(bar, 0, 0);
    if (card) { /* its box holds the tray's ring and the row under it, so a hidden card takes them
                 */
        widget_move_resize(card, 15, 185, 345, 87);
        widget_set_prop_int(card, "style:normal:bg_color", 0);
    }
    if (cover) widget_move_resize(cover, 13, 13, 60, 60);
    widget_t *title = widget_lookup(win, "scrlabel_title", 1),
             *artist = widget_lookup(win, "scrlabel_artist", 1);
    info_label(title, 85, 17, 245, 28, INFO_TITLE_PX, "left");
    info_label(artist, 85, 44, 245, 22, INFO_ARTIST_PX, "left");
    if (artist) text_ink(artist, 0xc8ffffffu, 1);
    if (hint) { /* stock's 30 x 16 >>> flat, at 21 x 7, its white at 85% */
        widget_move_resize(hint, 177, 288, 21, 7);
        image_set_draw_type(hint, IMAGE_DRAW_FILL);
        widget_set_opacity(hint, 216);
    }
    lk.date = date, lk.card = card, lk.title = title, lk.artist = artist;
    lk.hint = hint;
    lk.large = large;
    lk.clock = !info || widget_get_visible(info); /* Show Time: stock hid view_timeinfo for off */
    lk.black = id == WALL_BLACK;
    lk.page = id < 0 && (!*PICTURE || !tk_strcmp(PICTURE, "screensaver_default"));
    if (lk.page) image_base_set_image(img, ""); /* the page paints here */
    lk.img = img;
    if (id < 0) widget_on(img, EVT_DESTROY, forget, img);
    lk.info = 1;
    lk.shown = info_state();
    rearm(&lk.timer, info_tick, 1000);
}
/* The screen's own paint, in img's border hook: under the clocks, the song and the hint. */
static void info_paint(widget_t *w, canvas_t *canvas) {
    void *lcd = P(canvas, CANVAS_LCD);
    if (!lcd) return;
    info_face(lk.title, INFO_TITLE_PX);
    info_face(lk.artist, INFO_ARTIST_PX);
    info_face(lk.date, INFO_DATE_PX);
    unsigned fill = (unsigned)I(lcd, LCD_FILL_COLOR);
    if (lk.page) paint_page(w, canvas, 26);
    if (lk.black) { /* whichever half: the window's own black flips */
        stock_canvas_set_fill_color(canvas, RGBA(0));
        canvas_fill_rect(canvas, 0, 26, 375, 294);
    }
    paint_bar(w, canvas); /* a full-screen window has none: the real one, under the date */
    stock_canvas_set_fill_color(canvas, fill);
    if (lk.clock) paint_tray(canvas, 16, 44, 343, lk.large ? 128 : 116);
    if (lk.card && widget_get_visible(lk.card)) paint_tray(canvas, 16, 186, 343, 84);
    if (lk.hint && widget_get_visible(lk.hint)) /* its box's 177, 288 less the image's pad */
        paint_art(w, canvas, "classic_light_hint_shadow", 173, 284);
    if (!lk.large && lk.clock) {
        int minutes = clock_minutes();
        paint_clock(w, canvas, 29, 54, 96, "classic_light_clock_dark", minutes / 60, minutes % 60,
                    info_hands, minutes < 0 ? 0 : (int)(sizeof info_hands / sizeof *info_hands));
    }
}

/* saverscreen_page_init: stock builds the lock window; a built-in picture then paints in place of
 * stock's (lockscreen_paint), Large lays the clock out again, and a card theme's rules apply. At a
 * Glance (Layout's other choice) lays the window out itself, in every theme, and takes no card
 * theme's rules. */
int lockscreen_init(widget_t *win, void *ctx) {
    int result = stock_saver_trampoline(win, ctx);
    widget_t *img = widget_lookup(win, "img_screensaver", 1);
    int id = wall_id(PICTURE);
    int glance = img && pod_value(POD_LOCKLAYOUT);
    int info = img && classic_pages() && !glance;
    lk.built_in = id >= 0;
    if (img && id >= 0) {
        image_base_set_image(img, ""); /* nothing to look up on every paint */
        /* rendered once per picture and size, not per lock window: each screen-on shows one.
         * ponytail: about 470 KB kept for the life of demo; drop it on the next pick if RAM is
         * short. */
        unsigned key = (unsigned)id << 24 | (unsigned)I(img, W_W) << 12 | (unsigned)I(img, W_H);
        lk.img = img;
        if (!lk.full || lk.full_key != key) {
            if (lk.full) bitmap_destroy(lk.full);
            lk.full = id == WALL_BLACK
                          ? 0
                          : wall_bitmap(I(img, W_W), I(img, W_H), id); /* Black: the window's own */
            lk.full_key = key;
        }
        widget_on(img, EVT_DESTROY, forget, img);
    }
    if (glance) {
        /* a picture of the user's, or a built-in but Black; stock's default counts as none */
        int picture =
            id >= 0 ? id != WALL_BLACK : *PICTURE && tk_strcmp(PICTURE, "screensaver_default");
        if (id < 0 && !picture) image_base_set_image(img, ""); /* the clock on black */
        glance_init(win, img, picture, id >= 0 ? lk.full : (void *)0);
        return result;
    }
    if (info)
        info_screen(win, img, id);
    else if (pod_value(POD_LOCKCLOCK))
        big_clock(win);
    card_rules_apply(win, CARD_LOCK); /* after big_clock's layout */
    return result;
}

/* The lock window's cover (stock 0x542c2c, from the window's timer once a new track's cover is
 * parsed, and from its init): stock sets img_playcover to the same file name and never invalidates
 * it, so the old art stayed until something else repainted over it. */
int lockscreen_cover(widget_t *win) {
    int result = stock_savercover_trampoline(win);
    widget_t *img = widget_lookup(win, "img_playcover", 1);
    if (img) widget_invalidate_force(img, 0), glance_cover(img);
    return result;
}

/* Layout's list item, and the page whose rows go again a loop pass after its click. */
static widget_t *layout_row __attribute__((section(".scratch")));
static widget_t *rows_win __attribute__((section(".scratch")));

/* settings.c's row pod added to view as its child at, 78 high as stock's rows. */
static widget_t *pod_row(widget_t *win, widget_t *view, int pod, int at) {
    static const char *const icons[] = { 0 };
    pod_rows(win, "scroll_view", pod, 1, icons);
    widget_t *row = widget_get_child(view, widget_count_children(view) - 1);
    widget_resize(row, I(row, W_W), 78);
    widget_restack(row, at);
    return row;
}
/* The Lock screen page's list (stock 0x4d05a0), rebuilt whole when its switch turns: Time show and
 * About, then the picture grid with the switch on. Layout (settings.c's POD_LOCKLAYOUT) follows
 * Time show, then Clock under Default, or Background and Slider under At a Glance, then
 * Return Unlocks, and Wheel Unlocks under At a Glance, 78 high as stock's rows, and the built-ins'
 * thumbnails are found for lockscreen_paint.
 */
int lockscreen_rows(widget_t *win) {
    int result = stock_saverrows_trampoline(win);
    widget_t *view = widget_lookup(win, "scroll_view", 1);
    layout_row = 0;
    if (!view || widget_count_children(view) < 2) return result;
    int at = 1;
    layout_row = pod_row(win, view, POD_LOCKLAYOUT, at++);
    if (!pod_value(POD_LOCKLAYOUT))
        pod_row(win, view, POD_LOCKCLOCK, at++);
    else
        pod_row(win, view, POD_LOCKGROUND, at++), pod_row(win, view, POD_LOCKSLIDER, at++);
    pod_row(win, view, POD_LOCKRETURN, at++);
    if (pod_value(POD_LOCKLAYOUT)) pod_row(win, view, POD_LOCKWHEEL, at);
    void *list = PICTURES;
    for (unsigned i = 0, n = list ? deque_size(list) : 0; i < n; ++i) {
        int id = wall_id(deque_at(list, i));
        char name[16];
        tk_snprintf(name, sizeof name, "image_%u", i);
        widget_t *img = id >= 0 ? widget_lookup(view, name, 1) : (void *)0;
        if (!img) continue;
        image_base_set_image(img, "");
        lk.thumb[id] = img; /* a rebuilt grid's thumbnails are the same size: small[id] stays */
        widget_on(img, EVT_DESTROY, forget, img);
    }
    switch_row(win, view);
    return result;
}
static int rows_again(const void *info) {
    widget_t *win = rows_win;
    (void)info;
    rows_win = 0;
    if (win && win == window_manager_get_top_window(window_manager())) {
        lockscreen_rows(win);
        ringnav_keep_row(layout_row); /* the wheel stays on Layout, not the top row */
    }
    return 0; /* RET_OK: a timer's end */
}
/* pod_click on Layout's row: the rows again with Clock's, or At a Glance's own, a loop pass
 * later, not inside the row's own click. */
void lockscreen_layout_turned(widget_t *win) {
    rows_win = win;
    timer_add(rows_again, (void *)0, 0);
}

/* ringnav_paint (the border hook, after stock painted the widget) calls this for every widget:
 * over a built-in picture it draws the wallpaper; thumbnails render on first sight. Stock painted
 * the children (a thumbnail's img_choice, the check badge) first, so they are painted again on top.
 */
void lockscreen_paint(widget_t *w, canvas_t *canvas) {
    void *bm = 0;
    if (!w || glance_paint(w, canvas)) return;
    if (w == lk.img && lk.built_in) bm = lk.full;
    for (int i = 0; !bm && i < WALLS; ++i)
        if (w == lk.thumb[i])
            bm = lk.small[i] ? lk.small[i] : (lk.small[i] = wall_bitmap(I(w, W_W), I(w, W_H), i));
    if (bm) {
        int r[4] = { 0, 0, I(w, W_W), I(w, W_H) };
        canvas_draw_image(canvas, bm, r, r);
        widget_on_paint_children(w, canvas);
    }
    if (w == lk.img && lk.info) info_paint(w, canvas);
}
