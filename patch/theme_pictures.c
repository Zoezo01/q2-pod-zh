/* A picked theme's pictures (FORMAT.md, level 4), from the pick's copies (theme_pick.c): bar.png
 * over the flat status bar, select.png behind the selected row, playing.png under Now Playing and
 * backdrop.png under the lists. card_theme_load turns them on (theme_pictures_on) only for a pick's
 * start the failed-start guard counts, and the first draw after it reads every one, so each decode
 * falls in the counted seconds. A copy is hostile: its head is checked before stock's decoder (stb,
 * through the image manager) sees it, then the picture is copied into a bitmap of our own and the
 * manager's let go, so nothing is decoded again: not after image_manager_unload_all, nor from a
 * copy theme_sync has since replaced. An opaque one (colour type 2, and the backdrop, its alpha
 * dropped) is turned to the screen's BGRA8888 in a bitmap flagged opaque (opaque_frame), which
 * lcd_mem copies a row at a time; one with alpha stays RGBA8888, blended. A frame of our own, not
 * the decoded bitmap swapped in place, costs a copy loop more but never meets a second decode.
 * motion.png's frames go over playing.png, and select2.png takes select.png's place in a blink's
 * off half (theme_motion.c).
 * ponytail: each one held for the run (docs/internals.md, Limits). */
#include "navigation.h"

enum { PIC_BAR, PIC_SELECT, PIC_PLAYING, PIC_BACKDROP, PIC_MOTION, PIC_SELECT2, PIC_MARKS, PIC_N };
static const char *const urls[PIC_N] = { "file://" CT_BAR,     "file://" CT_SELECT,
                                         "file://" CT_PLAYING, "file://" CT_BACKDROP,
                                         "file://" CT_MOTION,  "file://" CT_SELECT2,
                                         "file://" CT_MARKS };
/* each one's box, FORMAT.md's largest */
static const unsigned short box[PIC_N][2] = { { 375, 30 },  { 128, 64 }, { 375, 294 }, { 375, 320 },
                                              { 256, 128 }, { 128, 64 }, { 384, 48 } };
/* on: 0 none, 1 the pick's start with its pictures not read yet, 2 read; pic: each one, 0 none;
 * slide: playing slide X Y W H rect inside playing.png that slides with st.np_slide (w=0 none). */
static struct {
    int on, last_shift;
    unsigned slide_timer;
    short slide[4];
    int paired, other;
    unsigned *set[2][PIC_N]; /* bitmap_t, the pick and its partner */
} tp __attribute__((section(".scratch")));

/* card_rule_line: "playing slide X Y W H" (inside 375x294) into tp.slide; 1 if verb matched. */
int theme_pictures_words(const char *const *w, const unsigned *n, unsigned k) {
    if (k < 2 || n[0] != 7 || strncmp(w[0], "playing", 7) || n[1] != 5 || strncmp(w[1], "slide", 5))
        return 0;
    int v[4];
    if (k != 6) return 1;
    for (int i = 0; i < 4; ++i)
        if (!card_whole(w[2 + i], n[2 + i], v + i)) return 1;
    if (v[0] < 0 || v[1] < 0 || v[2] < 1 || v[3] < 1 || v[0] + v[2] > 375 || v[1] + v[3] > 294)
        return 1;
    for (int i = 0; i < 4; ++i) tp.slide[i] = (short)v[i];
    return 1;
}
/* card_theme.c's drop: clear playing slide rect. */
void theme_pictures_clear(void) { memset(tp.slide, 0, sizeof tp.slide), tp.last_shift = 0; }

/* card_theme_load, once its guard counts the start: on while it runs the pick's copy (ct.store),
 * after every drop of the start, so no drop has it to clear; card_theme_ran, 0 as the count goes
 * off: pictures not read by then never are, so each decode falls in the counted seconds, and ones
 * read stay. */
void theme_pictures_on(int on) {
    if (on || tp.on == 1) tp.on = on;
}

/* Slot k's copy as a bitmap of our own, w (a widget) loading it, or 0: a PNG of at most
 * CT_FILE_MAX bytes (motion.png, select2.png and marks.png CT_SMALL_MAX) whose IHDR comes first, 8
 * bits a channel, RGB or RGBA (no palette), not interlaced, within k's box (a tile 3 px at least
 * each way), and decoded to that size in a 32-bit format (BITMAP_RGBA_AT). */
static unsigned *tp_read(widget_t *w, int k, int other) {
    static const unsigned char at[4][4] = BITMAP_RGBA_AT;
    unsigned char h[29] = { 0 };
    unsigned bm[64]; /* bitmap_t */
    char path[64];
    const char *url = urls[k];
    if (other) {
        tk_snprintf(path, sizeof path, "file://" CT_PAIR "%s", url + sizeof("file://" CT_PICK) - 1);
        url = path;
    }
    void *f = fopen(url + 7, "rb");
    int ok = f && fread(h, 1, sizeof h, f) == sizeof h && !fseek(f, 0, 2) &&
             (unsigned long)ftell(f) <= (k < PIC_MOTION ? CT_FILE_MAX : CT_SMALL_MAX);
    if (f) fclose(f);
    unsigned pw = (unsigned)h[18] << 8 | h[19], ph = (unsigned)h[22] << 8 | h[23],
             least = k == PIC_SELECT || k == PIC_SELECT2 ? 3 : 1;
    if (!ok || memcmp(h, "\x89PNG\r\n\x1a\n\0\0\0\rIHDR\0\0", 18) || h[20] || h[21] || pw < least ||
        ph < least || pw > box[k][0] || ph > box[k][1] || (k == PIC_MARKS && pw != 8 * ph) ||
        h[24] != 8 || (h[25] != 2 && h[25] != 6) || h[28] || widget_load_image(w, url, bm))
        return 0;
    unsigned fmt = ((unsigned short *)bm)[7] - 1u, line = bitmap_get_line_length(bm);
    int opaque = h[25] == 2 || k == PIC_BACKDROP, swap = opaque ? 2 : 0;
    const unsigned char *s =
        bm[0] == pw && bm[1] == ph && fmt < 4 ? bitmap_lock_buffer_for_read(bm) : 0;
    unsigned *out = !s       ? 0
                    : opaque ? opaque_frame(pw, ph, LCD_BGRA8888)
                             : bitmap_create_ex(pw, ph, pw * 4, 1);
    unsigned char *d = out ? bitmap_lock_buffer_for_write(out) : 0;
    for (unsigned y = 0; d && y < ph; ++y)
        for (unsigned x = 0; x < pw; ++x) {
            const unsigned char *p = s + y * line + 4 * x, *o = at[fmt];
            unsigned char *q = d + 4 * (y * pw + x);
            q[0] = p[o[swap]], q[1] = p[o[1]], q[2] = p[o[2 - swap]], q[3] = opaque ? 255 : p[o[3]];
        }
    if (d)
        bitmap_unlock_buffer(out);
    else if (out)
        bitmap_destroy(out), out = 0;
    if (s) bitmap_unlock_buffer(bm);
    widget_unload_image(w, bm);
    return out;
}
static unsigned **pictures(void) { return tp.set[tp.other]; }
/* Bind the motion sheet and blink tiles to the same half as the page. Both sets are read
 * under the start guard, even when Auto won't show one until much later. */
static void bind_motion(void) {
    unsigned **pic = pictures();
    theme_motion_pictures(pic[PIC_MOTION], pic[PIC_PLAYING], pic[PIC_SELECT] && pic[PIC_SELECT2]);
}
void theme_pictures_pair(int other) {
    tp.paired = 1;
    tp.other = other;
    if (tp.on == 2) bind_motion();
}
/* Picture k, every one read at the first ask (w loading them); 0 none. */
static unsigned *tp_pic(widget_t *w, int k) {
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
void theme_pictures_bar(widget_t *bar, canvas_t *canvas) { tp_draw(bar, canvas, PIC_BAR, 0); }
/* paint_selection, a list row's (r): select.png by stock's nine-patch, its corners a third of the
 * smaller of the tile and the row each way (canvas_draw_image_patch9), in place of the theme's own
 * bar, card or dot; 0 with none. */
int theme_pictures_select(widget_t *w, canvas_t *canvas, const rect_t *r) {
    unsigned *b = tp_pic(w, PIC_SELECT), *off = pictures()[PIC_SELECT2];
    if (off && theme_motion_off() > 0) b = off; /* theme_motion.c: a blink's off half */
    return b && (canvas_draw_image_patch9(canvas, b, r), 1);
}
/* 1 when window w shows the backdrop: a window (not a dialog or the bar) but Cover Flow and
 * the lock screen, which paint their own whole frame, and Centred Now Playing, whose ground
 * np_centred_paint paints next. */
static int tp_shown(widget_t *w) {
    return w && !tk_strcmp(widget_get_type(w), "window") &&
           !named_in("coverflow_page\0saverscreen_page\0", widget_get_prop_str(w, "name", "")) &&
           (w != st.np_win || np_layout() == NP_IPOD);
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
    return -(page * sw + xoff);
}
/* A motion.png frame follows the part of playing.png under its top left. */
int theme_pictures_slides(int x, int y) {
    return x >= tp.slide[0] && y >= tp.slide[1] && x < tp.slide[0] + tp.slide[2] &&
           y < tp.slide[1] + tp.slide[3];
}
/* Runs outside paint while st.np_slide is dragging/animating so parts of the sliding rect above or
 * below st.np_slide's box (e.g. cloud top) repaint cleanly on every frame; stops once xoffset==0.
 */
static int tp_slide_tick(const void *info) {
    if (g_backlight_status && st.np_win && st.np_slide && tp.slide[2] &&
        window_manager_get_top_window(window_manager()) == st.np_win) {
        int page = widget_get_prop_int(st.np_slide, "value", 0);
        int xoff = widget_get_prop_int(st.np_slide, "xoffset", 0);
        if (tp_np_shift(st.np_win, page, xoff) != tp.last_shift)
            widget_invalidate_force(st.np_win, (void *)0);
        if (xoff) return 8; /* RET_REPEAT */
    }
    tp.slide_timer = 0;
    return 7; /* RET_REMOVE */
}
/* ringnav_paint_bg, any widget over stock's ground: the first, whatever it is, reads every picture,
 * inside the guard's 15 s; a window, before its widgets, gets backdrop.png from the screen's top
 * left, the bar over its top; then Now Playing (in its iPod layout) on its art page gets
 * playing.png, centred in the window. A pick with neither of the two asks no more of a widget. */
void theme_pictures_paint(widget_t *w, canvas_t *canvas) {
    if (!tp.on || !w) return;
    tp_pic(w, PIC_BAR);
    if (!(pictures()[PIC_BACKDROP] || pictures()[PIC_PLAYING])) return;
    unsigned *play = pictures()[PIC_PLAYING];
    if (!tp_shown(w)) return;
    tp_draw(w, canvas, PIC_BACKDROP, 0);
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
            int shift = tp_np_shift(w, page, xoff), wy = I(w, W_Y);
            rect_t clip = { 0, wy, ww, I(w, W_H) };
            canvas_get_clip_rect(canvas, &clip);
            int full = clip.y <= wy + oy + ry && clip.y + clip.h >= wy + oy + ry + rh;
            if (full) {
                tp.last_shift = shift;
            } else if (shift != tp.last_shift && !tp.slide_timer) {
                tp.slide_timer = timer_add(tp_slide_tick, (void *)0, 16);
            }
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
/* The volume dialog has covered the progress bar and times with the page colour. Put the
 * page's pictures back inside that band, at the window's origin, before drawing the volume. */
void theme_pictures_volume(widget_t *top, canvas_t *canvas, const rect_t *area) {
    if (!pictures()[PIC_BACKDROP] && !pictures()[PIC_PLAYING]) return;
    int old[4], clip[4], dy = I(st.np_win, W_Y) - I(top, W_Y);
    if (!clip_within(canvas, old, clip, I(canvas, CANVAS_X) + area->x,
                     I(canvas, CANVAS_Y) + area->y, area->w, area->h))
        return;
    canvas_set_clip_rect(canvas, clip);
    I(canvas, CANVAS_Y) += dy;
    theme_pictures_paint(st.np_win, canvas);
    I(canvas, CANVAS_Y) -= dy;
    canvas_set_clip_rect(canvas, old);
}
/* visualizer.c's slid: playing.png reaches past the slide's box, so repaint the whole window. */
void theme_pictures_page(widget_t *win) {
    if (pictures()[PIC_PLAYING] && win) widget_invalidate_force(win, (void *)0);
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
    return pictures()[PIC_BACKDROP] && st.paint_w &&
           !tk_strcmp(widget_get_type(st.paint_w), "list_view") && tp_shown(window_of(st.paint_w));
}
