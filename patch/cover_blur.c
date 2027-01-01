/* Backgrounds made once from a decoded cover or the screen under a dialog. */
#include "navigation.h"
#include "theme.h"

/* A cover's colour as the ground behind white text, or a pale tint of it under Light Mode's ink.
 * ponytail: 3/8 and 1/4 of the cover are starting points; tune on the device. */
unsigned cover_tone(unsigned avg) {
    return ipod_paper() ? mix(avg, flat_page(), 3, 4) : mix(avg, 0, 5, 8);
}

/* Sample four points per cell, smooth twice, then expand once at screen resolution.
 * The lock screen keeps its 8 px grid. Backgrounds use 32 px cells and native
 * opaque pixels, so a repaint is a copy, including during visualizer playback. */
int cover_blur(void **out, const unsigned char *data, const unsigned char *o, unsigned w,
               unsigned h, unsigned stride, int kind) {
    int lock = kind == BLUR_LOCK, shelf = kind == BLUR_SHELF;
    int popup = kind == BLUR_POPUP;
    int light = ipod_light(), glass = !lock && card_theme_glass();
    /* glass: Home's menu side too, the first column under a veil of the paper */
    int menu = kind == BLUR_HOME && glass ? HOME_SPLIT_W : 0;
    int width = popup ? (int)w : kind == BLUR_HOME ? 375 - HOME_SPLIT_W + menu : 375;
    int height = popup ? (int)h : shelf ? BLUR_SHELF_H : 320;
    int gw = lock ? 47 : 12, gh = lock ? 40 : 10;
    if (*out && *(int *)*out != width) bitmap_destroy(*out), *out = 0;
    if (!lock && !*out &&
        mem_available_kb() < MP4_SPARE_KB + (unsigned)(width * height + 255) / 256)
        return 0;
    typedef unsigned char cell[3];
    cell *cells = calloc(2u * (unsigned)(gw * gh), sizeof *cells);
    cell *grid = cells, *t = cells ? cells + gw * gh : 0;
    if (grid && !*out) *out = opaque_frame(width, height, lock ? 1 : LCD_BGRA8888);
    unsigned *d = grid && *out ? (unsigned *)bitmap_lock_buffer_for_write(*out) : 0;
    if (!d) {
        free(cells);
        if (*out) bitmap_destroy(*out);
        *out = 0;
        return 0;
    }
    int px = lock ? 495 : 96; /* a square centred behind the screen */
    for (int j = 0; j < gh; ++j)
        for (int i = 0; i < gw; ++i) {
            unsigned sum[3] = { 0, 0, 0 };
            for (int k = 0; k < 4; ++k) { /* four points in the cell */
                int sx = i * 8 + 2 + (k & 1) * 4 + (lock ? 60 : 0), sy = j * 8 + 2 + (k >> 1) * 4 +
                                                                         (lock    ? 87
                                                                          : popup ? 0
                                                                                  : 8);
                unsigned u = (unsigned)sx * w / (unsigned)px;
                unsigned v = (unsigned)sy * h / (popup ? 80u : (unsigned)px);
                const unsigned char *p =
                    shelf ? data + u * stride + v * 4
                          : data + v * stride + u * 4; /* sx, sy < px: u < w, v < h */
                sum[0] += p[o[0]], sum[1] += p[o[1]], sum[2] += p[o[2]];
            }
            for (int c = 0; c < 3; ++c) grid[j * gw + i][c] = (unsigned char)(sum[c] / 4);
        }
    for (int pass = 0; pass < 2; ++pass) {
        for (int j = 0; j < gh; ++j)
            for (int i = 0; i < gw; ++i)
                for (int c = 0; c < 3; ++c) {
                    unsigned sum = 0, n = 0;
                    for (int y = j - 1; y <= j + 1; ++y)
                        for (int x = i - 1; x <= i + 1; ++x)
                            if (y >= 0 && y < gh && x >= 0 && x < gw)
                                sum += grid[y * gw + x][c], ++n;
                    t[j * gw + i][c] = (unsigned char)(sum / n);
                }
        cell *swap = grid;
        grid = t;
        t = swap;
    }
    unsigned line = bitmap_get_line_length(*out) / 4;
    unsigned page = popup ? (light ? 0xf0f1f4 : 0x1c2228) : flat_page();
    if (glass && popup) page = panel_color(QS_COL_BG, flat_page());
    page = panel_plain(page); /* no edge where one meets the plain page */
    /* Tint the grid before interpolation. Rounding a tint per row leaves bands. */
    for (int i = 0; lock && i < gw * gh; ++i) {
        unsigned rgb = cover_tone((unsigned)grid[i][0] << 16 | grid[i][1] << 8 | grid[i][2]);
        for (int c = 0; c < 3; ++c) grid[i][c] = (unsigned char)(rgb >> (16 - 8 * c));
    }
    int base = lock || popup ? -1 : card_theme_blur_dim();
    for (int j = 0; !lock && j < gh; ++j) {
        int dim = popup ? 72 : (light ? 76 : 64) + 2 * j;
        if (glass) dim = popup ? 84 : light ? 82 + j : 76 + 2 * j;
        if (base >= 0) dim = base + 2 * j;
        if (dim > 100) dim = 100;
        int fade = shelf && j > 2 ? (j < 6 ? j - 2 : 4) : 0;
        for (int i = 0; i < gw; ++i)
            for (int c = 0; c < 3; ++c) {
                unsigned paper = page >> (16 - 8 * c) & 255;
                unsigned char *v = &grid[j * gw + i][c];
                unsigned tint =
                    (*v * (100 - dim) + (light || popup || glass ? paper * dim : 0)) / 100;
                *v = (unsigned char)((tint * (4 - fade) + paper * fade) / 4);
            }
    }
    int dx = popup ? gw * 256 / width : lock ? 32 : kind == BLUR_HOME ? 16 : 8;
    int dy = popup ? gh * 256 / height : lock ? 32 : 8;
    for (int y = 0; y < height; ++y) {
        int gy = y * dy - 128, j = gy < 0 ? 0 : gy >> 8, fy = gy < 0 ? 0 : gy & 255;
        int j1 = j + 1 < gh ? j + 1 : gh - 1;
        for (int x = 0; x < width; ++x) {
            int gx = (x - menu) * dx - 128, i = gx < 0 ? 0 : gx >> 8, fx = gx < 0 ? 0 : gx & 255;
            int i1 = i + 1 < gw ? i + 1 : gw - 1;
            /* A smoothstep leaves no ledge at the split. */
            unsigned f = x < menu ? (unsigned)x * 256 / (unsigned)(menu - 1) : 256;
            int veil = 207 - (int)(207 * f * f * (768 - 2 * f) >> 24);
            unsigned rgb = 0;
            for (int c = 0; c < 3; ++c) {
                int top = grid[j * gw + i][c] * (256 - fx) + grid[j * gw + i1][c] * fx,
                    bottom = grid[j1 * gw + i][c] * (256 - fx) + grid[j1 * gw + i1][c] * fx;
                int v = top * (256 - fy) + bottom * fy, paper = page >> (16 - 8 * c) & 255;
                v += ((paper << 16) - v) / 256 * veil;
                rgb |= panel_level((unsigned)v, c == 1, x, y) << (16 - 8 * c);
            }
            d[(unsigned)y * line + (unsigned)x] = lock ? RGBA(rgb) : 0xff000000u | rgb;
        }
    }
    bitmap_unlock_buffer(*out);
    free(cells);
    return 1;
}

void blur_draw(canvas_t *canvas, void *image, int x, int sy, int w, int h) {
    int src[4] = { 0, sy, w, h }, dst[4] = { x, 0, w, h };
    canvas_draw_image(canvas, image, src, dst);
}

/* Only the unrotated, native screen has these pixel coordinates and stride. */
static unsigned *screen_pixels(canvas_t *canvas) {
    void *lcd = P(canvas, CANVAS_LCD);
    if (!lcd || I(lcd, LCD_W) != 375 || I(lcd, LCD_H) != 320 ||
        I(lcd, LCD_FORMAT) != LCD_BGRA8888 || I(lcd, LCD_LINE_LENGTH) != 375 * 4)
        return 0;
    return P(lcd, LCD_OFFLINE_FB);
}

/* Keep Halo's inscribed circle. At pixel centres in half pixels, the one-pixel
 * edge runs from squared radius (size - 1)^2 to (size + 1)^2. */
int blur_circle(canvas_t *canvas, void *image, int x, int y, int size) {
    if (!image) return 0;
    unsigned *fb = screen_pixels(canvas);
    int old[4], clip[4];
    x += I(canvas, CANVAS_X);
    y += I(canvas, CANVAS_Y);
    if (!fb || x < 0 || y < 0 || x + size > 375 || y + size > 320) return 0;
    if (!clip_within(canvas, old, clip, x, y, size, size)) return 1;
    const unsigned *bg = (const unsigned *)bitmap_lock_buffer_for_read(image);
    if (!bg) return 0;
    int stride = (int)bitmap_get_line_length(image) / 4;
    for (int j = clip[1]; j < clip[1] + clip[3]; ++j) {
        int dy = 2 * (j - y) + 1 - size;
        for (int i = clip[0]; i < clip[0] + clip[2]; ++i) {
            int dx = 2 * (i - x) + 1 - size;
            int a = dx * dx + dy * dy - (size - 1) * (size - 1);
            if (a <= 0) { /* inside, and so is the row up to its mirror */
                if (dx < 0) i = 2 * x + size - 1 - i;
                continue;
            }
            unsigned *pixel = fb + j * 375 + i, c = bg[j * stride + i];
            *pixel = a >= 4 * size ? c : 0xff000000u | mix(*pixel, c, a, 4 * size);
        }
    }
    bitmap_unlock_buffer(image);
    return 1;
}

/* One snapshot per dialog. Never sample the previous paint of the dialog itself.
 * Nested dialogs and a tight memory budget use their normal solid fill. */
static widget_t *owner;
static int panel_light;
static void *panel;
static int panel_gone(void *ctx, event_t *event) {
    if (ctx == owner) {
        if (panel) bitmap_destroy(panel);
        panel = owner = 0;
    }
    return 0;
}

/* In screen coordinates. Quick Settings starts above the screen, so cache
 * its landing area before the first moving frame covers the page. */
void popup_capture(widget_t *w, canvas_t *canvas, const rect_t *r) {
    if (owner || !pod_value(POD_BLUR) || !pod_value(POD_POPUP_BLUR)) return;
    unsigned *fb = screen_pixels(canvas);
    if (!fb || r->x < 0 || r->y < 0 || r->w < 1 || r->h < 1 || r->x > 375 - r->w ||
        r->y > 320 - r->h || !widget_on(w, EVT_DESTROY, panel_gone, w))
        return;
    owner = w;
    panel_light = ipod_light();
    static const unsigned char bgra[] = { 2, 1, 0 };
    cover_blur(&panel, (const unsigned char *)(fb + r->y * 375 + r->x), bgra, r->w, r->h, 375 * 4,
               BLUR_POPUP);
}

int popup_blur(widget_t *w, canvas_t *canvas, const rect_t *r, int radius) {
    if (!pod_value(POD_BLUR) || !pod_value(POD_POPUP_BLUR)) return 0;
    if (!owner) {
        if (r->w < 2 * radius || r->h < 2 * radius) return 0;
        rect_t screen = *r;
        screen.x += I(canvas, CANVAS_X);
        screen.y += I(canvas, CANVAS_Y);
        popup_capture(w, canvas, &screen);
    }
    unsigned *b = panel;
    if (w != owner || !b || (int)b[0] != r->w || (int)b[1] != r->h) return 0;
    /* Auto can change the ink while the popup is open. Use its new opaque paper
     * until the next capture, without blurring the popup into itself. */
    if (card_theme_glass() && panel_light != ipod_light()) return 0;
    rect_t src = { 0, radius, r->w, r->h - 2 * radius };
    rect_t dst = { r->x, r->y + radius, src.w, src.h };
    if (src.h) canvas_draw_image(canvas, panel, &src, &dst);
    for (int i = 0; i < radius; ++i) {
        int n = (arc_out(radius, i) + 8) >> 4;
        for (int j = 0; j < 2; ++j) {
            int y = j ? r->h - 1 - i : i;
            src = (rect_t){ n, y, r->w - 2 * n, 1 };
            dst = (rect_t){ n + r->x, y + r->y, src.w, 1 };
            canvas_draw_image(canvas, panel, &src, &dst);
        }
    }
    return 1;
}
