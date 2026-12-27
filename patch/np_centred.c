/* Centred Now Playing (tools/ipod.py playing_stock): optional cover colour and fading controls.
 *
 * The ground is the cover's main colour. An 8 x 8 lattice of its pixels is read, as the lock
 * screen reads one for its average (lock_glance.c). Each coloured sample (its brightest channel
 * over GROUND_DARK, its saturation over GROUND_GREY of 255) votes its saturation into one of
 * GROUND_BINS hues, so a large dark field outvotes a small bright strip. The hue with the most
 * votes, counting half of each neighbour's, wins (red wraps from the last bin to the first). The
 * colour is the weighted mean of the winner's samples and its neighbours', brought to GROUND_V
 * with its saturation held to GROUND_SAT; in Light Mode the same hue, GROUND_TINT/255 of the way
 * from the paper. The hue wins only on a cover whose samples' saturations come to GROUND_VOTES
 * in all, over every hue. One with less (a grey or black-and-white cover, or a small logo on one)
 * has its own grey: its samples' average at GROUND_V/255, its lightness and its tint kept. A cover
 * not read leaves the theme's ground.
 * It is read as np_art_load loads a cover, and painted under the page (ringnav_paint_bg), the
 * art's rounded corners (paint_cover), the volume over the times (vol_paint) and full-screen
 * lyrics.
 *
 * The icons show for NP_ICONS_MS as the page opens, on a return to the art page and on a tap that
 * is neither the art's nor the bar's, then fade over NP_ICONS_STEPS steps and hide, so they take
 * no touch. On the other pages they hide at once. */
#include "navigation.h"

#define GROUND_BINS 12
#define GROUND_DARK 30
#define GROUND_GREY 40
#define GROUND_VOTES (64 * 13)
#define GROUND_V 61
#define GROUND_SAT 166
#define GROUND_LIGHT_V 245
#define GROUND_TINT 46
#define NP_ICONS_MS 2000
#define NP_ICONS_STEPS 10
#define NP_ICONS_STEP_MS 50
#define TAP_PX 10 /* AWTK's drag threshold */

/* The open page when it is Centred's, its view_buttons; the fade's timer and step; the touch's
 * start; the ground's colour (0xRRGGBB, dark), read or not */
static struct {
    widget_t *win, *icons;
    unsigned timer, step, colour;
    int x0, y0, read, options;
} nc __attribute__((section(".scratch")));

int np_centred(void) { return nc.win && nc.win == st.np_win; }

/* The ground for the half, a final color_t, or 0: the theme's own */
unsigned np_ground(void) {
    if (!np_centred() || !nc.read) return 0;
    unsigned c = nc.colour, full = 0;
    if (!ipod_paper()) return RGBA(c);
    for (int s = 0; s < 24; s += 8) full |= (c >> s & 255) * GROUND_LIGHT_V / GROUND_V << s;
    return RGBA(mix(flat_page(), full, GROUND_TINT, 255));
}

/* The canvas's fill: the ground g (np_ground's) at alpha a, or with none black at a, which Light
 * Mode turns to its paper */
void ground_fill(canvas_t *canvas, unsigned g, unsigned a) {
    if (g)
        stock_canvas_set_fill_color(canvas, (g & 0xffffffu) | a << 24);
    else
        canvas_set_fill_color(canvas, a << 24);
}

/* A sample's hue, 0 to 1535, 256 a sixth of the way round */
static unsigned hue(int r, int g, int b, int hi, int c) {
    if (c <= 0) return 0; /* a grey, which has none */
    int h = hi == r   ? (g - b) * 256 / c
            : hi == g ? 512 + (b - r) * 256 / c
                      : 1024 + (r - g) * 256 / c;
    return (unsigned)(h + 1536) % 1536;
}

/* The ground from a decoded cover, w x h at stride, its channels at o (BITMAP_RGBA_AT) */
static void ground_of(const unsigned char *data, const unsigned char *o, unsigned w, unsigned h,
                      unsigned stride) {
    unsigned vote[GROUND_BINS] = { 0 }, sum[GROUND_BINS][3] = { { 0 } }, all[3] = { 0 }, seen = 0,
             votes = 0;
    for (unsigned j = 0; j < 8; ++j)
        for (unsigned i = 0; i < 8; ++i) {
            const unsigned char *p =
                data + h * (2 * j + 1) / 16 * stride + w * (2 * i + 1) / 16 * 4;
            int r = p[o[0]], g = p[o[1]], b = p[o[2]], hi = r > g ? r : g, lo = r < g ? r : g;
            hi = b > hi ? b : hi, lo = b < lo ? b : lo;
            unsigned s = hi ? (unsigned)(hi - lo) * 255 / (unsigned)hi : 0;
            if (p[o[3]] < 128) continue;
            all[0] += (unsigned)r, all[1] += (unsigned)g, all[2] += (unsigned)b, ++seen;
            if (hi <= GROUND_DARK || s <= GROUND_GREY) continue;
            unsigned k = hue(r, g, b, hi, hi - lo) * GROUND_BINS / 1536;
            vote[k] += s, votes += s;
            sum[k][0] += (unsigned)r * s, sum[k][1] += (unsigned)g * s,
                sum[k][2] += (unsigned)b * s;
        }
    unsigned best = 0, top = 0;
    for (unsigned k = 0; k < GROUND_BINS; ++k) {
        unsigned score =
            2 * vote[k] + vote[(k + GROUND_BINS - 1) % GROUND_BINS] + vote[(k + 1) % GROUND_BINS];
        if (score > top) top = score, best = k;
    }
    nc.read = seen > 0;
    if (!nc.read) return;
    if (votes < GROUND_VOTES) { /* the cover's own grey */
        nc.colour = 0;
        for (int i = 0; i < 3; ++i) nc.colour |= all[i] / seen * GROUND_V / 255 << (16 - 8 * i);
        return;
    }
    unsigned n = 0, c[3] = { 0 }, hi = 1, lo = 255;
    for (unsigned d = 0; d < 3; ++d) {
        unsigned k = (best + GROUND_BINS - 1 + d) % GROUND_BINS;
        n += vote[k];
        for (int i = 0; i < 3; ++i) c[i] += sum[k][i];
    }
    for (int i = 0; i < 3; ++i) {
        c[i] /= n;
        hi = c[i] > hi ? c[i] : hi;
    }
    for (int i = 0; i < 3; ++i) {
        c[i] = c[i] * GROUND_V / hi;
        lo = c[i] < lo ? c[i] : lo;
    }
    /* the saturation held: the low channels raised toward the high one */
    unsigned floor = GROUND_V - GROUND_SAT * GROUND_V / 255;
    if (lo < floor)
        for (int i = 0; i < 3; ++i)
            c[i] = floor + (c[i] - lo) * (GROUND_V - floor) / (GROUND_V - lo);
    nc.colour = c[0] << 16 | c[1] << 8 | c[2];
}

static void *blur __attribute__((section(".scratch")));

void *playing_blur(void) { return blur; }

static void background_changed(void) {
    if (st.np_win) widget_invalidate_force(st.np_win, 0);
    bar_background_changed();
}

void np_blur_clear(void) {
    if (!blur) return;
    bitmap_destroy(blur);
    blur = 0;
    background_changed();
}

/* np_art_load: the cover img_cover was just given, read for the ground; one that can't be read
 * leaves the theme's. Left in the image manager's cache, for img_cover's paint. */
void np_centred_cover(void) {
    static const unsigned char at[4][4] = BITMAP_RGBA_AT;
    int ground = np_centred() && !(nc.options & NP_PLAIN);
    int background = pod_value(POD_BLUR);
    const char *name =
        (ground || background) && st.np_cover ? widget_get_prop_str(st.np_cover, "image", "") : "";
    nc.read = 0;
    if (!name || !*name) {
        np_blur_clear();
        return;
    }
    int made = 0, had = blur != 0;
    unsigned bitmap[64]; /* bitmap_t: width @0, height @4, format @14 */
    memset(bitmap, 0, sizeof bitmap);
    if (!widget_load_image(st.np_cover, name, bitmap)) {
        unsigned w = bitmap[0], h = bitmap[1], format = ((unsigned short *)bitmap)[7] - 1u;
        unsigned stride = bitmap_get_line_length(bitmap);
        const unsigned char *data =
            format < 4 && cover_rows(w, h, stride) ? bitmap_lock_buffer_for_read(bitmap) : 0;
        if (data) {
            if (ground) ground_of(data, at[format], w, h, stride);
            if (background && tk_strcmp(name, "play_defaultcover"))
                made = cover_blur(&blur, data, at[format], w, h, stride, BLUR_PAGE);
            bitmap_unlock_buffer(bitmap);
        }
    }
    if (!made && blur)
        np_blur_clear();
    else if (made || had)
        background_changed();
    else
        widget_invalidate_force(st.np_win, (void *)0);
}

/* ringnav_paint_bg, after stock's: the ground under the page, and under full-screen lyrics'
 * column, which np_full makes black */
void np_centred_paint(widget_t *w, canvas_t *canvas) {
    if (w && w == st.np_win && blur) {
        blur_draw(canvas, blur, 0, 320 - I(w, W_H), I(w, W_W), I(w, W_H));
        return;
    }
    unsigned g = w && P(canvas, CANVAS_LCD) ? np_ground() : 0;
    if (!g || (w != nc.win && !(st.np_full && st.np_slide && w == P(st.np_slide, W_PARENT))))
        return;
    unsigned fill = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR);
    bar_rect(canvas, g, 0, 0, I(w, W_W), I(w, W_H));
    stock_canvas_set_fill_color(canvas, fill);
}

/* The icons shown or hidden, and taking taps or not: this AWTK's hit test skips an insensitive
 * widget, not a hidden one (card_rules.c), so hidden Return, heart and play mode still took them */
static void icons_set(int on) {
    widget_set_visible(nc.icons, on, 0);
    widget_set_sensitive(nc.icons, on);
}

/* The icons fade a step at a time, the hold's one-shot handing over to the steps' timer, and hide
 */
static int icons_fade(const void *unused) {
    unsigned n = ++nc.step;
    if (card_theme_glass() && (pod_value(POD_REDUCE_MOTION) || !g_backlight_status ||
                               window_manager_get_top_window(window_manager()) != nc.win))
        n = NP_ICONS_STEPS;
    if (n == 1) nc.timer = timer_add(icons_fade, (void *)0, NP_ICONS_STEP_MS);
    if (nc.icons) widget_set_opacity(nc.icons, 255u * (NP_ICONS_STEPS - n) / NP_ICONS_STEPS);
    if (n < NP_ICONS_STEPS) return n == 1 ? 0 : 8; /* RET_REPEAT */
    nc.timer = 0;
    if (nc.icons) icons_set(0);
    return 0;
}
static void icons_show(void) {
    if (!nc.icons) return;
    stop_timer(&nc.timer);
    nc.step = 0;
    widget_set_opacity(nc.icons, 255);
    icons_set(1);
    nc.timer = timer_add(icons_fade, (void *)0, NP_ICONS_MS);
}

/* The icons back after a tap, once its lift has gone to the page: shown before, the icon under the
 * finger would take it as a click, since stock's image keeps its pressed flag after a release (only
 * an abort clears it), so one tapped before clicks again on a release it never had the press of */
static int icons_back(const void *unused) {
    nc.timer = 0; /* this one, which the return ends */
    icons_show();
    return 0;
}

/* Touches use screen coordinates, including the status bar when shown. */
static int inside(widget_t *w, int x, int y) {
    int x0 = I(nc.win, W_X), y0 = I(nc.win, W_Y);
    for (widget_t *p = w; p && p != nc.win; p = P(p, W_PARENT)) x0 += I(p, W_X), y0 += I(p, W_Y);
    return w && x >= x0 && y >= y0 && x < x0 + I(w, W_W) && y < y0 + I(w, W_H);
}

/* The art page again shows the icons, another hides them */
static int slid(void *win, event_t *event) {
    if (win != nc.win || !st.np_slide) return 0;
    if (!widget_get_prop_int(st.np_slide, "value", 0))
        icons_show();
    else if (nc.icons)
        stop_timer(&nc.timer), icons_set(0);
    return 0;
}

/* A tap on the art page, not on the art (the full-screen art's) or the bar (a seek's), shows the
 * icons again, after its lift (icons_back). Returns 0: a STOP would keep a child's grab
 * (np_lyric_touch). */
static int touched(void *win, event_t *event) {
    int type = I(event, EVENT_TYPE), x = I(event, EVENT_X), y = I(event, EVENT_Y);
    if (win != nc.win) return 0;
    if (type == EVT_POINTER_DOWN) {
        nc.x0 = x, nc.y0 = y;
        return 0;
    }
    int tap = type == EVT_POINTER_UP_BEFORE && (unsigned)(x - nc.x0 + TAP_PX) <= 2 * TAP_PX &&
              (unsigned)(y - nc.y0 + TAP_PX) <= 2 * TAP_PX;
    nc.x0 = 1 << 20; /* used or aborted: a later lift is no tap */
    if (tap && st.np_slide && !widget_get_prop_int(st.np_slide, "value", 0) &&
        !inside(st.np_cover, x, y) && !inside(st.np_slider, x, y)) {
        stop_timer(&nc.timer);
        nc.timer = timer_add(icons_back, (void *)0, 0);
    }
    return 0;
}

static int gone(void *win, event_t *event) {
    if (win != nc.win) return 0;
    stop_timer(&nc.timer);
    nc.win = nc.icons = (void *)0;
    nc.read = 0;
    return 0;
}

/* A second Now Playing can cover this one. Leave the first one's switches with it until
 * it comes back. Fixed buttons leave with the art page and need no timer or touch handlers. */
void np_centred_open(widget_t *win) {
    if (nc.win) widget_set_prop_int(nc.win, "_np_centred", nc.options);
    stop_timer(&nc.timer);
    nc.win = nc.icons = (void *)0;
    nc.read = 0;
    if (!win || st.np_open_layout != NP_CENTRED) return;
    nc.win = win;
    nc.options = widget_get_prop_int(win, "_np_centred", 0);
    int opening = !nc.options;
    if (opening) {
        nc.options = np_options() | NP_CENTRED;
        if (card_theme_keep_icons()) nc.options |= NP_FIXED;
        widget_on(win, EVT_DESTROY, gone, win);
    }
    if (nc.options & NP_FIXED) return;
    nc.icons = widget_lookup(win, "view_buttons", 1);
    nc.x0 = 1 << 20;
    if (!opening) {
        slid(win, (void *)0);
        return;
    }
    static const unsigned touch[] = { EVT_POINTER_DOWN, EVT_POINTER_UP_BEFORE, EVT_POINTER_ABORT };
    for (unsigned i = 0; i < sizeof touch / sizeof *touch; ++i)
        widget_on(win, touch[i], touched, win);
    if (st.np_slide) widget_on(st.np_slide, EVT_VALUE_CHANGED, slid, win);
    icons_show();
}
