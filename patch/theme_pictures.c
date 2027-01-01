/* A picked theme's pictures (FORMAT.md, level 4), from the pick's copies (theme_pick.c): bar.png
 * over the flat status bar, select.png behind the selected row, playing.png under Now Playing and
 * backdrop.png under the lists. card_theme_load turns them on (theme_pictures_on) only for a pick's
 * start the failed-start guard counts, and the first draw after it reads every one, so each decode
 * falls in the counted seconds. A copy is hostile: its head is checked before stock's decoder (stb,
 * through the image manager) sees it. We keep a bitmap (just the alpha for mask.png) and let the
 * manager's copy go, so nothing is decoded again: not after image_manager_unload_all, nor from a
 * copy theme_sync has since replaced. An opaque one (colour type 2, and the backdrop, its alpha
 * dropped) is turned to the screen's BGRA8888 in a bitmap flagged opaque (opaque_frame), which
 * lcd_mem copies a row at a time; one with alpha stays RGBA8888, blended. A frame of our own, not
 * the decoded bitmap swapped in place, costs a copy loop more but never meets a second decode.
 * motion.png's frames go over playing.png, and select2.png takes select.png's place in a blink's
 * off half (theme_motion.c). mask.png's alpha shapes Now Playing's cover, overlay.png goes over it,
 * and marks.png holds Now Playing's marks (np_marks.c).
 * ponytail: each one held for the run (docs/internals.md, Limits). */
#include "navigation.h"

enum {
    PIC_BAR,
    PIC_SELECT,
    PIC_PLAYING,
    PIC_BACKDROP,
    PIC_OVERLAY,
    PIC_MASK,
    PIC_MOTION,
    PIC_SELECT2,
    PIC_MARKS,
    PIC_N
};
static const char *const urls[PIC_N] = { "file://" CT_BAR,     "file://" CT_SELECT,
                                         "file://" CT_PLAYING, "file://" CT_BACKDROP,
                                         "file://" CT_OVERLAY, "file://" CT_MASK,
                                         "file://" CT_MOTION,  "file://" CT_SELECT2,
                                         "file://" CT_MARKS };
/* each one's box, FORMAT.md's largest */
static const unsigned short box[PIC_N][2] = { { 375, 30 },  { 128, 64 },  { 375, 320 },
                                              { 375, 320 }, { 256, 256 }, { 256, 256 },
                                              { 256, 128 }, { 128, 64 },  { 384, 48 } };
/* on: 0 none, 1 the pick's start with its pictures not read yet, 2 read; set: each picture, 0 none,
 * the pick's and, while paired, its partner's; other: 1 while the partner's are in use.
 * slide: playing slide's X Y W H inside playing.png, the part that moves with st.np_slide (w 0
 * none); last_shift: how far across it was last drawn whole; slide_timer repaints it as the slide
 * moves. cover: the masked cover drawn, cover_key its track and file, turned cover_step;
 * st.np_spin: the cropped source, kept while spin (cover spin's ms a step, 0 none) runs;
 * spin_step: the turn, 2 degrees a step; spin_at: the last step's time. */
static struct {
    int on, last_shift, spin, spin_step, cover_step;
    unsigned slide_timer, spin_at;
    short slide[4];
    int paired, other;
    unsigned *cover, cover_key;
    void *set[2][PIC_N]; /* bitmap_t, or struct cover_mask for PIC_MASK, pick and partner */
} tp __attribute__((section(".scratch")));

/* card_rule_line: "playing slide X Y W H" (inside 375x320) into tp.slide, or "cover spin [MS]" (a
 * step every MS ms, 25 to 400, 33 without; another MS is no spin) into tp.spin; 1 if verb matched.
 */
int theme_pictures_words(const char *const *w, const unsigned *n, unsigned k) {
    if (k >= 2 && n[0] == 5 && !strncmp(w[0], "cover", 5) && n[1] == 4 &&
        !strncmp(w[1], "spin", 4)) {
        int ms = 33;
        tp.spin = 0; /* a later invalid interval cancels an earlier spin */
        if (k <= 3 && (k == 2 || card_whole(w[2], n[2], &ms)) && ms >= 25 && ms <= 400)
            tp.spin = ms;
        return 1;
    }
    if (k < 2 || n[0] != 7 || strncmp(w[0], "playing", 7) || n[1] != 5 || strncmp(w[1], "slide", 5))
        return 0;
    int v[4];
    if (k != 6) return 1;
    for (int i = 0; i < 4; ++i)
        if (!card_whole(w[2 + i], n[2 + i], v + i)) return 1;
    if (v[0] < 0 || v[1] < 0 || v[2] < 1 || v[3] < 1 || v[0] + v[2] > box[PIC_PLAYING][0] ||
        v[1] + v[3] > box[PIC_PLAYING][1])
        return 1;
    for (int i = 0; i < 4; ++i) tp.slide[i] = (short)v[i];
    return 1;
}
/* card_theme.c's drop: clear playing slide rect and cover spin. */
void theme_pictures_clear(void) {
    memset(tp.slide, 0, sizeof tp.slide);
    tp.last_shift = tp.spin = tp.spin_step = 0;
}

/* card_theme_load, once its guard counts the start: on while it runs the pick's copy (ct.store),
 * after every drop of the start, so no drop has it to clear; card_theme_ran, 0 as the count goes
 * off: pictures not read by then never are, so each decode falls in the counted seconds, and ones
 * read stay. */
void theme_pictures_on(int on) {
    if (on || tp.on == 1) tp.on = on;
}

/* The mask never goes to the canvas. Keep just its alpha, one byte per pixel. */
struct cover_mask {
    unsigned w, h;
    unsigned char alpha[];
};
static void *tp_copy(int k, const unsigned char *s, unsigned pw, unsigned ph, unsigned line,
                     const unsigned char *o, int opaque) {
    if (k == PIC_MASK) {
        struct cover_mask *mask = calloc(1, sizeof *mask + pw * ph);
        if (!mask) return 0;
        mask->w = pw, mask->h = ph;
        for (unsigned y = 0; y < ph; ++y)
            for (unsigned x = 0; x < pw; ++x) mask->alpha[y * pw + x] = s[y * line + 4 * x + o[3]];
        return mask;
    }
    unsigned swap = opaque ? 2 : 0;
    unsigned *out =
        opaque ? opaque_frame(pw, ph, LCD_BGRA8888) : bitmap_create_ex(pw, ph, pw * 4, 1);
    unsigned char *d = out ? bitmap_lock_buffer_for_write(out) : 0;
    for (unsigned y = 0; d && y < ph; ++y)
        for (unsigned x = 0; x < pw; ++x) {
            const unsigned char *p = s + y * line + 4 * x;
            unsigned char *q = d + 4 * (y * pw + x);
            q[0] = p[o[swap]], q[1] = p[o[1]], q[2] = p[o[2 - swap]], q[3] = opaque ? 255 : p[o[3]];
        }
    if (d)
        bitmap_unlock_buffer(out);
    else if (out)
        bitmap_destroy(out), out = 0;
    return out;
}

/* Card themes and the App Store sheet both go through stock's image manager. Check the file
 * size and IHDR first. Return the colour type (2 RGB, 6 RGBA) or zero. */
int png_header(const char *path, unsigned limit, unsigned *w, unsigned *h) {
    unsigned char b[29];
    void *f = fopen(path, "rb");
    int ok = f && fread(b, 1, sizeof b, f) == sizeof b && !fseek(f, 0, 2) &&
             (unsigned long)ftell(f) <= limit;
    if (f) fclose(f);
    if (!ok || memcmp(b, "\x89PNG\r\n\x1a\n\0\0\0\rIHDR\0\0", 18) || b[20] || b[21] || b[24] != 8 ||
        (b[25] != 2 && b[25] != 6) || b[26] || b[27] || b[28])
        return 0;
    *w = (unsigned)b[18] << 8 | b[19];
    *h = (unsigned)b[22] << 8 | b[23];
    return b[25];
}

/* Slot k's copy in memory of our own, w (a widget) loading it, or 0: a PNG of at most
 * CT_FILE_MAX bytes (motion.png, select2.png and marks.png CT_SMALL_MAX) whose IHDR comes first, 8
 * bits a channel, RGB or RGBA (no palette), not interlaced, within k's box (a tile 3 px at least
 * each way), and decoded to that size in a 32-bit format (BITMAP_RGBA_AT). */
static void *tp_read(widget_t *w, int k, int other) {
    static const unsigned char at[4][4] = BITMAP_RGBA_AT;
    unsigned bm[64]; /* bitmap_t */
    char path[64];
    const char *url = urls[k];
    if (other) {
        tk_snprintf(path, sizeof path, "file://" CT_PAIR "%s", url + sizeof("file://" CT_PICK) - 1);
        url = path;
    }
    unsigned pw, ph, least = k == PIC_SELECT || k == PIC_SELECT2 ? 3 : 1;
    int type = png_header(url + 7, k < PIC_MOTION ? CT_FILE_MAX : CT_SMALL_MAX, &pw, &ph);
    if (!type || pw < least || ph < least || pw > box[k][0] || ph > box[k][1] ||
        (k == PIC_MARKS && pw != 8 * ph) || (k == PIC_MASK && type != 6) ||
        widget_load_image(w, url, bm))
        return 0;
    unsigned fmt = ((unsigned short *)bm)[7] - 1u, line = bitmap_get_line_length(bm);
    int opaque = type == 2 || k == PIC_BACKDROP;
    const unsigned char *s =
        bm[0] == pw && bm[1] == ph && line >= 4 * pw && line <= ~0u / ph && fmt < 4
            ? bitmap_lock_buffer_for_read(bm)
            : 0;
    void *out = s ? tp_copy(k, s, pw, ph, line, at[fmt], opaque) : 0;
    if (s) bitmap_unlock_buffer(bm);
    widget_unload_image(w, bm);
    return out;
}
static void **pictures(void) { return tp.set[tp.other]; }
/* Bind the motion sheet and blink tiles to the same half as the page. Both sets are read
 * under the start guard, even when Auto won't show one until much later. */
static void bind_motion(void) {
    void **pic = pictures();
    theme_motion_pictures(pic[PIC_MOTION], pic[PIC_PLAYING], pic[PIC_SELECT] && pic[PIC_SELECT2]);
}
void theme_pictures_pair(int other) {
    if (tp.other != other) theme_cover_clear();
    tp.paired = 1;
    tp.other = other;
    if (tp.on == 2) bind_motion();
}
/* Picture k, every one read at the first ask (w loading them); 0 none. */
static void *tp_pic(widget_t *w, int k) {
    if (tp.on == 1) {
        tp.on = 2;
        for (int i = 0; i <= tp.paired; ++i)
            for (int j = 0; j < PIC_N; ++j) tp.set[i][j] = tp_read(w, j, i);
        bind_motion();
    }
    return pictures()[k];
}
/* Picture k on w's canvas at its own size, from the screen's top left or centred in w. */
static void tp_draw(widget_t *w, canvas_t *canvas, int k, int centre) {
    unsigned *b = tp_pic(w, k);
    if (!b) return;
    int pw = (int)b[0], ph = (int)b[1];
    rect_t src = { 0, 0, pw, ph }, dst = { centre ? (I(w, W_W) - pw) / 2 : 0,
                                           centre ? (I(w, W_H) - ph) / 2 : -I(w, W_Y), pw, ph };
    canvas_draw_image(canvas, b, &src, &dst);
}

/* ringnav_paint_bg, the flat status bar after its fill: bar.png, its alpha over the fill. */
void theme_pictures_bar(widget_t *bar, canvas_t *canvas) {
    unsigned *image = bar_blur(0, st.np_win);
    if (image) blur_draw(canvas, image, 375 - (int)image[0], 0, (int)image[0], I(bar, W_H));
    tp_draw(bar, canvas, PIC_BAR, 0);
}
int theme_pictures_has_select(widget_t *w) { return tp_pic(w, PIC_SELECT) != 0; }
/* paint_selection, a list row's (r): select.png by stock's nine-patch, its corners a third of the
 * smaller of the tile and the row each way (canvas_draw_image_patch9), in place of the theme's own
 * bar or card; 0 with none. */
int theme_pictures_select(widget_t *w, canvas_t *canvas, const rect_t *r) {
    unsigned *b = tp_pic(w, PIC_SELECT), *off = pictures()[PIC_SELECT2];
    if (off && theme_motion_off() > 0) b = off; /* theme_motion.c: a blink's off half */
    return b && (canvas_draw_image_patch9(canvas, b, r), 1);
}
/* Cover Flow and the lock screen paint their own frame. A theme must opt in to Centred. */
static int tp_shown(widget_t *w) {
    return w && !tk_strcmp(widget_get_type(w), "window") &&
           !named_in("coverflow_page\0saverscreen_page\0", widget_get_prop_str(w, "name", "")) &&
           (w != st.np_win || card_playing_layout());
}
static void tp_blit(canvas_t *canvas, unsigned *b, int sx, int sy, int sw, int sh, int dx, int dy) {
    if (sw <= 0 || sh <= 0) return;
    rect_t src = { sx, sy, sw, sh }, dst = { dx, dy, sw, sh };
    canvas_draw_image(canvas, b, &src, &dst);
}
static int tp_np_shift(widget_t *win, int page, int xoff) {
    if (!st.np_slide) return 0;
    int sw = I(st.np_slide, W_W);
    if (sw <= 0) sw = I(win, W_W);
    /* Past the left edge all art positions look alike. Swiping between the other
     * pages needs no extra repaint of the window or its buttons. */
    int shift = -(page * sw + xoff);
    return shift < -I(win, W_W) ? -I(win, W_W) : shift;
}
/* A motion.png frame follows the part of playing.png under its top left. */
int theme_pictures_slides(int x, int y) {
    return x >= tp.slide[0] && y >= tp.slide[1] && x < tp.slide[0] + tp.slide[2] &&
           y < tp.slide[1] + tp.slide[3];
}
/* Repaint outside the slide's box while dragging or animating, until the slide
 * settles or the art has moved offscreen. */
static int tp_slide_tick(const void *info) {
    if (g_backlight_status && st.np_win && st.np_slide &&
        (tp.slide[2] || (card_theme_slide_icons() && card_theme_keep_icons())) &&
        window_manager_get_top_window(window_manager()) == st.np_win) {
        int page = widget_get_prop_int(st.np_slide, "value", 0);
        int xoff = widget_get_prop_int(st.np_slide, "xoffset", 0);
        int shift = tp_np_shift(st.np_win, page, xoff);
        if (shift != tp.last_shift) widget_invalidate_force(st.np_win, (void *)0);
        if (xoff && shift > -I(st.np_win, W_W)) return 8; /* RET_REPEAT */
    }
    tp.slide_timer = 0;
    return 7; /* RET_REMOVE */
}
/* A slide invalidates its own strip. Buttons below it need the same repaint as a picture
 * extending past it, even on a theme with no playing.png. */
static void slide_damage(widget_t *w, canvas_t *canvas, int shift, int y, int h) {
    if (shift == tp.last_shift) return;
    rect_t clip = { 0, I(w, W_Y), I(w, W_W), I(w, W_H) };
    canvas_get_clip_rect(canvas, &clip);
    y += I(w, W_Y);
    if (clip.x <= 0 && clip.x + clip.w >= I(w, W_W) && clip.y <= y && clip.y + clip.h >= y + h)
        tp.last_shift = shift;
    else if (!tp.slide_timer)
        tp.slide_timer = timer_add(tp_slide_tick, (void *)0, 16);
}
int theme_pictures_shift(canvas_t *canvas) {
    if (!st.np_win || !st.np_slide) return 0;
    int shift = tp_np_shift(st.np_win, widget_get_prop_int(st.np_slide, "value", 0),
                            widget_get_prop_int(st.np_slide, "xoffset", 0));
    slide_damage(st.np_win, canvas, shift, 0, I(st.np_win, W_H));
    return shift;
}
/* The player reuses the same file name for different tracks. Drop the masked copy with
 * the original, on a palette change and when the page goes away. */
void theme_cover_clear(void) {
    if (st.np_spin) bitmap_destroy(st.np_spin), st.np_spin = 0;
    if (!tp.cover) return;
    bitmap_destroy(tp.cover);
    tp.cover = 0;
    if (st.np_cover) widget_set_opacity(st.np_cover, 255);
}

/* sin(2s degrees) << 10, the turn's 180 steps from a quarter's table. */
static int isin180(int s) {
    static const short q[46] = { 0,   36,  71,  107,  143,  178,  213,  248,  283,  316, 350, 384,
                                 416, 449, 481, 512,  543,  572,  602,  630,  658,  685, 711, 737,
                                 761, 784, 807, 828,  849,  868,  887,  904,  920,  935, 949, 962,
                                 974, 984, 993, 1002, 1009, 1014, 1018, 1022, 1023, 1024 };
    s %= 180;
    if (s <= 45) return q[s];
    if (s <= 90) return q[90 - s];
    if (s <= 135) return -q[s - 90];
    return -q[180 - s];
}
/* ringnav_sleep already checked for the lit art page and a cropped source. Take one step
 * on the first pass due, never waking the loop early or catching up after a stall. */
void theme_pictures_poll(void) {
    unsigned now = time_now_ms();
    if (pod_value(POD_REDUCE_MOTION)) return;
    if (now - tp.spin_at < (unsigned)tp.spin) return;
    tp.spin_at = now;
    widget_t *wm = window_manager();
    widget_t *c = st.np_cover;
    if (!c || !st.np_win || (window_manager_get_top_window(wm) != st.np_win && !vol_band(wm)) ||
        !widget_get_visible(c) || mclGetPlayStatus() != 2)
        return;
    widget_t *parent = P(c, W_PARENT);
    if (!parent) return;
    if (++tp.spin_step == 180) tp.spin_step = 0;
    rect_t r = { I(c, W_X), I(c, W_Y), I(c, W_W), I(c, W_H) };
    widget_invalidate_force(parent, &r);
}
/* The cover's middle in the widget's shape, fitted to its ww x wh as a bitmap of our own in RGBA
 * order, its own alpha; 0 on any failure, and stock keeps drawing. */
static unsigned *fit_cover(widget_t *w, const char *name, unsigned ww, unsigned wh) {
    static const unsigned char at[4][4] = BITMAP_RGBA_AT;
    unsigned bm[64];
    if (widget_load_image(w, name, bm)) return 0;
    unsigned sw = bm[0], sh = bm[1], fmt = ((unsigned short *)bm)[7] - 1u,
             line = bitmap_get_line_length(bm);
    const unsigned char *src =
        sw && sh && sw <= 8192 && sh <= 8192 && fmt < 4 && line >= 4 * sw && line <= ~0u / sh
            ? bitmap_lock_buffer_for_read(bm)
            : 0;
    unsigned *out = src ? bitmap_create_ex(ww, wh, ww * 4, 1) : 0;
    unsigned char *dst = out ? bitmap_lock_buffer_for_write(out) : 0;
    if (dst) {
        const unsigned char *o = at[fmt];
        unsigned cw = sw, ch = sh;
        if (sw * wh > sh * ww)
            cw = sh * ww / wh ? sh * ww / wh : 1;
        else
            ch = sw * wh / ww ? sw * wh / ww : 1;
        unsigned short sx[256];
        for (unsigned x = 0; x < ww; ++x) sx[x] = (unsigned short)((sw - cw) / 2 + x * cw / ww);
        for (unsigned y = 0; y < wh; ++y) {
            const unsigned char *row = src + ((sh - ch) / 2 + y * ch / wh) * line;
            for (unsigned x = 0; x < ww; ++x, dst += 4) {
                const unsigned char *p = row + 4 * sx[x];
                dst[0] = p[o[0]], dst[1] = p[o[1]], dst[2] = p[o[2]], dst[3] = p[o[3]];
            }
        }
        bitmap_unlock_buffer(out);
    } else if (out)
        bitmap_destroy(out), out = 0;
    if (src) bitmap_unlock_buffer(bm);
    widget_unload_image(w, bm);
    return out;
}
/* Exact floor(a*b/255) for two bytes. At -Oz the Q2 otherwise divides at every pixel. */
static inline unsigned char masked_alpha(unsigned a, unsigned b) {
    unsigned n = a * b;
    return (unsigned char)((n + 1 + (n >> 8)) >> 8);
}

/* Without spin, apply the mask to fit_cover's bitmap in place (flat is null). With spin, turn
 * flat by step * 2 degrees about its middle into out, nearest pixel, then apply the fixed mask.
 * A point turned past an edge takes the edge's pixel.
 * ponytail: a square mask shows those smeared corners as it turns; a round one hides them. */
static int mask_cover(unsigned *out, unsigned *flat, const struct cover_mask *mask, int step) {
    unsigned ww = out[0], wh = out[1], mw = mask->w, mh = mask->h;
    const unsigned *src = flat ? (const unsigned *)bitmap_lock_buffer_for_read(flat) : 0;
    if (flat && !src) return 0;
    unsigned *dst = (unsigned *)bitmap_lock_buffer_for_write(out);
    if (dst) {
        int cs = flat ? isin180(step + 45) : 0, sn = flat ? isin180(step) : 0;
        int hw = (int)ww / 2, hh = (int)wh / 2;
        unsigned char mx[256];
        for (unsigned x = 0; x < ww; ++x) mx[x] = (unsigned char)(x * mw / ww);
        for (unsigned y = 0; y < wh; ++y) {
            const unsigned char *a = mask->alpha + y * mh / wh * mw;
            if (!flat) {
                unsigned char *d = (unsigned char *)dst;
                for (unsigned x = 0; x < ww; ++x, d += 4) d[3] = masked_alpha(d[3], a[mx[x]]);
                dst += ww;
                continue;
            }
            /* A round mask hides most points outside the crop. Skip those reads and
             * copy a whole RGBA word wherever the mask lets the cover through. */
            int dy = (int)y - hh;
            for (unsigned x = 0; x < ww; ++x, ++dst) {
                unsigned opacity = a[mx[x]];
                if (!opacity) {
                    *dst = 0;
                    continue;
                }
                int dx = (int)x - hw;
                int ux = ((hw << 10) + dx * cs + dy * sn) >> 10,
                    uy = ((hh << 10) + dy * cs - dx * sn) >> 10;
                if ((unsigned)ux >= ww || (unsigned)uy >= wh) {
                    ux = ux < 0 ? 0 : ux < (int)ww ? ux : (int)ww - 1;
                    uy = uy < 0 ? 0 : uy < (int)wh ? uy : (int)wh - 1;
                }
                unsigned pixel = src[(unsigned)uy * ww + (unsigned)ux];
                *dst = pixel;
                if (opacity != 255) ((unsigned char *)dst)[3] = masked_alpha(pixel >> 24, opacity);
            }
        }
        bitmap_unlock_buffer(out);
    }
    if (src) bitmap_unlock_buffer(flat);
    return dst != 0;
}

/* The parent paints the masked image instead of stock's square, keeping its touch target.
 * Without a usable mask the cover's own border hook draws the overlay after its corners. */
void theme_cover_overlay(widget_t *w, canvas_t *canvas) {
    if (!tp.cover && pictures()[PIC_OVERLAY] && card_playing_layout())
        tp_draw(w, canvas, PIC_OVERLAY, 1);
}
static void paint_mask(widget_t *w, canvas_t *canvas, const struct cover_mask *mask) {
    int ww = I(w, W_W), wh = I(w, W_H);
    const char *name = widget_get_prop_str(w, "image", "");
    if (!name || !*name || ww < 1 || wh < 1 || ww > 256 || wh > 256 || !card_playing_layout()) {
        theme_cover_clear();
        return;
    }
    unsigned key = fnv(np_track(), (const unsigned char *)name);
    if (pod_value(POD_REDUCE_MOTION)) tp.spin_step = 0; /* upright */
    if (tp.cover &&
        (key != tp.cover_key || tp.cover[0] != (unsigned)ww || tp.cover[1] != (unsigned)wh))
        theme_cover_clear();
    if (!tp.cover) {
        unsigned *out = fit_cover(w, name, (unsigned)ww, (unsigned)wh);
        if (!out) return;
        unsigned *flat = 0;
        if (tp.spin) {
            unsigned *frame = bitmap_create_ex((unsigned)ww, (unsigned)wh, (unsigned)ww * 4, 1);
            if (frame) flat = out, out = frame; /* short of memory: keep a still cover */
        }
        if (!mask_cover(out, flat, mask, tp.spin_step)) {
            bitmap_destroy(out);
            if (flat) bitmap_destroy(flat);
            return;
        }
        tp.cover = out, st.np_spin = flat, tp.cover_key = key, tp.cover_step = tp.spin_step;
        widget_set_opacity(w, 0);
    } else if (st.np_spin && tp.cover_step != tp.spin_step &&
               mask_cover(tp.cover, st.np_spin, mask, tp.spin_step))
        tp.cover_step = tp.spin_step; /* the same cover, a step on: no load, no new bitmap */
    int x = I(w, W_X), y = I(w, W_Y);
    tp_blit(canvas, tp.cover, 0, 0, ww, wh, x, y);
    unsigned *b = pictures()[PIC_OVERLAY];
    if (b) {
        int bw = (int)b[0], bh = (int)b[1];
        tp_blit(canvas, b, 0, 0, bw, bh, x + (ww - bw) / 2, y + (wh - bh) / 2);
    }
}
/* Settings shares Home's window. Keep the same ground under the window and its visible list. */
static int backdrop(widget_t *w) {
    if (!pictures()[PIC_BACKDROP]) return 0;
    if (!card_theme_menu_backdrop()) return 1;
    return named_in("home_page\0localmusic_page\0", widget_get_prop_str(w, "name", "")) &&
           !coverflow_home_settings(w);
}
/* A solid corner painted in the cover's sampled colour would show over the picture or the blur;
 * glass_art takes the blur's own pixels. A mask, when supplied, already gives the art its shape. */
int theme_cover_square(void) {
    return (playing_blur() && !card_theme_glass()) ||
           (np_centred() && card_playing_layout() &&
            (pictures()[PIC_PLAYING] || backdrop(st.np_win)));
}
/* A window gets the backdrop and, on Now Playing's art page, the centred picture. */
static void paint_ground(widget_t *w, canvas_t *canvas) {
    unsigned *play = pictures()[PIC_PLAYING];
    if (backdrop(w)) tp_draw(w, canvas, PIC_BACKDROP, 0);
    if (w == st.np_win && play) {
        int page = st.np_slide ? widget_get_prop_int(st.np_slide, "value", 0) : 0;
        if (tp.slide[2] > 0) {
            int pw = (int)play[0], ph = (int)play[1], ww = I(w, W_W);
            int ox = (ww - pw) / 2, oy = (I(w, W_H) - ph) / 2;
            int rx = tp.slide[0], ry = tp.slide[1], rw = tp.slide[2], rh = tp.slide[3];
            if (rx > pw) rx = pw;
            if (ry > ph) ry = ph;
            if (rx + rw > pw) rw = pw - rx;
            if (ry + rh > ph) rh = ph - ry;
            /* Static parts of playing.png outside [rx, ry, rw, rh]: stay pinned on all pages. */
            tp_blit(canvas, play, 0, 0, pw, ry, ox, oy);
            tp_blit(canvas, play, 0, ry + rh, pw, ph - (ry + rh), ox, oy + ry + rh);
            tp_blit(canvas, play, 0, ry, rx, rh, ox, oy + ry);
            tp_blit(canvas, play, rx + rw, ry, pw - (rx + rw), rh, ox + rx + rw, oy + ry);
            /* Sliding rect [rx, ry, rw, rh]: shifts horizontally with st.np_slide. */
            int xoff = st.np_slide ? widget_get_prop_int(st.np_slide, "xoffset", 0) : 0;
            int shift = tp_np_shift(w, page, xoff);
            if (!card_theme_slide_icons() || !card_theme_keep_icons())
                slide_damage(w, canvas, shift, oy + ry, rh);
            int dx = ox + rx + shift, sx = rx, cw = rw;
            if (dx < 0) sx -= dx, cw += dx, dx = 0;
            if (dx + cw > ww) cw = ww - dx;
            tp_blit(canvas, play, sx, ry, cw, rh, dx, oy + ry);
            if (!page || cw > 0) theme_motion_paint(w, canvas, page, shift);
        } else if (!page) {
            tp_draw(w, canvas, PIC_PLAYING, 1);
            theme_motion_paint(w, canvas, 0, 0);
        }
    }
}
/* The first draw reads every picture inside the start guard. Paint the masked cover
 * above the background on its own slide, before the play-state glyph and other children. */
void theme_pictures_paint(widget_t *w, canvas_t *canvas) {
    if (!tp.on || !w) return;
    const struct cover_mask *mask = tp_pic(w, PIC_MASK);
    if ((pictures()[PIC_BACKDROP] || pictures()[PIC_PLAYING]) && tp_shown(w))
        paint_ground(w, canvas);
    if (mask && st.np_cover && P(st.np_cover, W_PARENT) == w && widget_get_visible(st.np_cover))
        paint_mask(st.np_cover, canvas, mask);
}
/* The volume dialog has covered the progress bar and times with the page colour. Put the
 * page's pictures back inside that band, at the window's origin, before drawing the volume. */
void theme_pictures_volume(widget_t *top, canvas_t *canvas, const rect_t *area) {
    if (!playing_blur() && !pictures()[PIC_BACKDROP] && !pictures()[PIC_PLAYING]) return;
    int old[4], clip[4], dy = I(st.np_win, W_Y) - I(top, W_Y);
    if (!clip_within(canvas, old, clip, I(canvas, CANVAS_X) + area->x,
                     I(canvas, CANVAS_Y) + area->y, area->w, area->h))
        return;
    canvas_set_clip_rect(canvas, clip);
    I(canvas, CANVAS_Y) += dy;
    if (playing_blur())
        blur_draw(canvas, playing_blur(), 0, 320 - I(st.np_win, W_H), I(st.np_win, W_W),
                  I(st.np_win, W_H));
    if (tp_shown(st.np_win)) paint_ground(st.np_win, canvas);
    I(canvas, CANVAS_Y) -= dy;
    canvas_set_clip_rect(canvas, old);
}
/* visualizer.c's slid: playing.png reaches past the slide's box, so repaint the whole window. */
void theme_pictures_page(widget_t *win) {
    np_marks_slide(win);
    if (win && (pictures()[PIC_PLAYING] || (card_theme_slide_icons() && card_theme_keep_icons())))
        widget_invalidate_force(win, (void *)0);
}
/* Keep the controls bound across Auto switches, even if only one half has a sheet. */
int theme_pictures_has_marks(void) {
    if (tp.on == 1 && st.np_win) tp_pic(st.np_win, PIC_MARKS);
    return tp.set[0][PIC_MARKS] || tp.set[1][PIC_MARKS];
}
unsigned *theme_pictures_marks(void) { return pictures()[PIC_MARKS]; }
/* ringnav_style_gradient, a bg_color: 1 while a list_view paints its ground over a backdrop, which
 * it then clears so the backdrop shows under its rows (Settings' pages, playlists and an album's
 * songs paint it black). */
int theme_pictures_ground(void) {
    if ((!pictures()[PIC_BACKDROP] && !card_theme_glass()) || !st.paint_w ||
        tk_strcmp(widget_get_type(st.paint_w), "list_view"))
        return 0;
    widget_t *win = window_of(st.paint_w);
    if (card_theme_glass() && home_blur(win)) return 1;
    return tp_shown(win) && backdrop(win);
}
