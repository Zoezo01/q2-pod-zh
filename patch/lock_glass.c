/* At a Glance's Glass style (docs/internals.md#lock-screen): a pill of glass over
 * what is behind it, and over a picture a soft shade behind the clock as strong as the picture
 * needs. Both are worked out once for each ground and kept; every later paint copies. lock_glance.c
 * draws the words over the track. */
#include "navigation.h"

#define GLASS_SOFT 3   /* px each side of a softened pixel, twice over */
#define GLASS_WHITE 33 /* the white in the glass, of 255; its rim, brightest along the top */
#define GLASS_RIM 34
#define GLASS_RIM_TOP 74
#define PALE_WHITE 150 /* ... under Light Mode's dark ink */
#define PALE_RIM 40
#define WHITE_READS 118 /* upper limit on the grey behind white text */
#define DARK_READS 130  /* the darkest Light Mode's ink reads on */
#define SHADE_LEAST 100 /* the clock's shade at the top, of 255 */
#define SHADE_MOST 215

/* How much of pixel x, y a w x h pill covers, of 255. In half pixels: the edge a pixel wide runs
 * from squared radius (h - 1)^2 to (h + 1)^2, as blur_circle's. */
static int pill_cover(int x, int y, int w, int h) {
    int px = 2 * x + 1, cx = px < h ? h : px > 2 * w - h ? 2 * w - h : px;
    int dx = px - cx, dy = 2 * y + 1 - h, out = dx * dx + dy * dy - (h - 1) * (h - 1);
    return out <= 0 ? 255 : out >= 4 * h ? 0 : 255 - 255 * out / (4 * h);
}

/* Only a clipped paint can be retried by invalidating the whole slider. A turned screen
 * or a missing framebuffer must not request a full repaint at every step of the shine. */
static unsigned *screen_box(canvas_t *canvas, int w, int h, int *partial) {
    void *lcd = P(canvas, CANVAS_LCD);
    int old[4], clip[4], x = I(canvas, CANVAS_X), y = I(canvas, CANVAS_Y);
    if (!lcd || I(lcd, LCD_W) != 375 || I(lcd, LCD_H) != 320 ||
        I(lcd, LCD_FORMAT) != LCD_BGRA8888 || I(lcd, LCD_LINE_LENGTH) != 375 * 4 || x < 0 ||
        y < 0 || w <= 0 || h <= 0 || x > 375 - w || y > 320 - h)
        return 0;
    unsigned *fb = P(lcd, LCD_OFFLINE_FB);
    if (!fb) return 0;
    if (!clip_within(canvas, old, clip, x, y, w, h) || clip[2] != w || clip[3] != h) {
        if (partial) *partial = 1;
        return 0;
    }
    return fb + y * 375 + x;
}
static int luma(unsigned c) {
    return (int)((c >> 16 & 255) * 54 + (c >> 8 & 255) * 183 + (c & 255) * 19) >> 8;
}

/* One row or column of n pixels, step apart, each the mean of those GLASS_SOFT either side. */
static void soften(unsigned *p, int n, int step, unsigned *old) {
    int sum[3] = { 0, 0, 0 }, wide = 2 * GLASS_SOFT + 1;
    for (int i = 0; i < n; ++i) old[i] = p[i * step];
    for (int i = -GLASS_SOFT - 1; i < n + GLASS_SOFT; ++i) {
        int in = i < 0 ? 0 : i >= n ? n - 1 : i, at = i - GLASS_SOFT;
        int gone = at - GLASS_SOFT - 1 < 0 ? 0 : at - GLASS_SOFT - 1;
        for (int c = 0; c < 3; ++c) {
            sum[c] += (int)(old[in] >> 8 * c & 255);
            if (at >= 0) sum[c] -= (int)(old[gone] >> 8 * c & 255);
        }
        if (at >= 0)
            p[at * step] = 0xff000000u | (unsigned)(sum[2] / wide) << 16 |
                           (unsigned)(sum[1] / wide) << 8 | (unsigned)(sum[0] / wide);
    }
}

/* The glass at the canvas's 0, 0, w x h: *kept, made anew from what is on the screen when again.
 * Over a picture (soft) that is softened, and darkened until white words read on it. 1 when it is
 * up to date; 0 while no paint has drawn the whole slider, a plain see-through pill meanwhile. */
int lock_glass(void **kept, canvas_t *canvas, int w, int h, int again, int soft, int pale) {
    int partial = 0;
    const unsigned *fb = again ? screen_box(canvas, w, h, &partial) : 0;
    unsigned *line = fb && soft ? calloc((unsigned)(w > h ? w : h), sizeof *line) : 0;
    unsigned *to = 0;
    if (fb && (!soft || line)) {
        if (!*kept) *kept = opaque_frame(w, h, LCD_BGRA8888);
        if (*kept) to = (unsigned *)bitmap_lock_buffer_for_write(*kept);
    }
    if (to) {
        int row = (int)bitmap_get_line_length(*kept) / 4, white = pale ? PALE_WHITE : GLASS_WHITE;
        for (int y = 0; y < h; ++y)
            for (int x = 0; x < w; ++x) to[y * row + x] = fb[y * 375 + x];
        for (int pass = 0; soft && pass < 2; ++pass) {
            for (int y = 0; y < h; ++y) soften(to + y * row, w, 1, line);
            for (int x = 0; x < w; ++x) soften(to + x, h, row, line);
        }
        /* A narrow highlight can fall between samples even after both blur passes. */
        int most = 0, keep = 256;
        for (int y = 0; !pale && y < h; ++y)
            for (int x = 0; x < w; ++x) {
                int l = luma(to[y * row + x]);
                if (l > most) most = l;
            }
        most = most * (255 - white) / 255;
        if (!pale && most > WHITE_READS - white) keep = (WHITE_READS - white) * 256 / most;
        for (int y = 0; y < h; ++y) {
            int rim = pale ? PALE_RIM
                           : GLASS_RIM_TOP + (GLASS_RIM - GLASS_RIM_TOP) * y / (h > 1 ? h - 1 : 1);
            for (int x = 0; x < w; ++x) {
                int a = pill_cover(x, y, w, h);
                int in =
                    x && y && x < w - 1 && y < h - 1 ? pill_cover(x - 1, y - 1, w - 2, h - 2) : 0;
                unsigned c = mix(0, to[y * row + x], keep, 256), under = fb[y * 375 + x];
                c = mix(c, 0xffffff, white, 255);
                c = mix(c, pale ? 0x101820 : 0xffffff, rim * (255 - in) / 255, 255);
                to[y * row + x] = 0xff000000u | mix(under & 0xffffff, c & 0xffffff, a, 255);
            }
        }
        bitmap_unlock_buffer(*kept);
    } else if (again && !partial) { /* plain pill until the ground changes */
        if (*kept) bitmap_destroy(*kept);
        *kept = 0;
    }
    free(line);
    rect_t r = { 0, 0, w, h };
    if (*kept && !partial)
        canvas_draw_image(canvas, *kept, &r, &r);
    else
        fill_box(canvas, &r, (unsigned)PALE_WHITE << 24 | (pale ? 0xffffffu : 0), (unsigned)h / 2);
    return !partial;
}

/* How strong the clock's shade is at the top, of 255, for the picture now on the screen: what
 * brings the brightest tenth behind the clock (the darkest, pale) to where its ink reads. 0 while
 * no paint has drawn the whole picture. */
static int lock_shade_need(canvas_t *canvas, int pale) {
    const unsigned *fb = screen_box(canvas, 375, 320, 0);
    unsigned char count[256];
    int level = pale ? 0 : 255, left = 29, a;
    if (!fb) return 0;
    memset(count, 0, sizeof count);
    for (int y = 24; y < 84; y += 6)
        for (int x = 40; x < 330;
             x += 10) { /* 290 points, so a count of 255 at most is near enough */
            unsigned char *n = &count[luma(fb[y * 375 + x])];
            if (*n < 255) ++*n;
        }
    while (level != (pale ? 255 : 0) && (left -= count[level]) >= 0) level += pale ? 1 : -1;
    if (pale)
        a = level < DARK_READS ? (DARK_READS - level) * 255 / (245 - level) : 0;
    else
        a = level > WHITE_READS ? (level - WHITE_READS) * 255 / level : 0;
    a = a * 3 / 2; /* the shade has eased by the clock's last row */
    return a < SHADE_LEAST ? SHADE_LEAST : a > SHADE_MOST ? SHADE_MOST : a;
}
/* Work out the strength once per picture. Until the first full paint, use the
 * strongest shade. The endpoints match the black and pale grey in lock_shade_need,
 * even for a card theme whose paper is close to middle grey. */
void lock_shade(canvas_t *canvas, int *cached, int pale, int h) {
    int old[4], clip[4], top = I(canvas, CANVAS_Y);
    if (h < 2 || !clip_within(canvas, old, clip, I(canvas, CANVAS_X), top, 375, h)) return;
    if (!*cached) *cached = lock_shade_need(canvas, pale);
    int a = *cached ? *cached : SHADE_MOST;
    for (int y = clip[1] - top; y < clip[1] - top + clip[3]; ++y) {
        int v = a - a * (y * y / 4) * (3 * h - 2 * y) / (h * h / 4 * h);
        if (v > 0) bar_rect(canvas, (pale ? 0xf5f5f5u : 0) | (unsigned)v << 24, 0, y, 375, 1);
    }
}

/* Glass's knob at x, y, alike in either half: white shaded to a cool grey, a soft line under it,
 * and an arrow, its slants' edges at half strength. */
void lock_glass_knob(canvas_t *canvas, int x, int y, int w, int h) {
    static const stops_t face = { 3, { 0, 40, 100 }, { 0xffffff, 0xf4f6f8, 0xcdd2da } };
    int cx = x + w / 2, cy = y + h / 2, old[4], clip[4];
    if (!clip_within(canvas, old, clip, I(canvas, CANVAS_X) + x, I(canvas, CANVAS_Y) + y, w, h + 1))
        return;
    for (int under = 1; under >= 0; --under)
        for (int j = 0; j < h; ++j) {
            unsigned a = under ? 72 : 255, rgb = under ? 0 : stops_row(&face, j, h);
            int n = 0;
            for (int c; n < w / 2 && (c = pill_cover(n, j, w, h)) < 255; ++n) {
                unsigned edge = (unsigned)c * a / 255 << 24 | rgb;
                if (!c) continue;
                scrub_row(canvas, edge, x + n, y + j + under, 1);
                scrub_row(canvas, edge, x + w - 1 - n, y + j + under, 1);
            }
            scrub_row(canvas, a << 24 | rgb, x + n, y + j + under, w - 2 * n);
        }
    bar_rect(canvas, RGBA(0x3a3f49), cx - 10, cy - 1, 19, 3);
    for (int i = 0; i < 8; ++i)
        for (int down = 0; down < 2; ++down) {
            int row = down ? cy + i : cy - i;
            scrub_row(canvas, 0x803a3f49u, cx + 5 - i, row, 5);
            scrub_row(canvas, 0xff3a3f49u, cx + 6 - i, row, 3);
        }
}
