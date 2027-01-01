/* Now Playing's marks in the flat look (flat_pages): More, the play mode and the heart are stock's
 * images, which stay its state and take its touch but go unseen (opacity 0), and are drawn on
 * their parent, under its children (the heart's rating fill stays over it), in the flat look's
 * glyphs (tools/art.py np_*) or the active theme's eight-cell marks.png. An image with no glyph of
 * its own is drawn as it is. np_theme hands a local page's over (np_marks_page) as the page opens
 * and at a theme change, source.c a station's heart, and navigation.c's background paint draws
 * them. */
#include "navigation.h"

/* two local pages' three (one opens over another that stays) and a station's heart; past it a
 * page's marks all stay stock's, so no page is half flat */
#define NP_MARKS 7
static widget_t *np_mark[NP_MARKS];
static unsigned np_marked;   /* how many: with none a paint looks no further */
static unsigned np_disabled; /* only restore touch where the slide took it away */
static int np_mark_gone(void *w, event_t *event) {
    for (unsigned i = 0; i < NP_MARKS; ++i)
        if (np_mark[i] == w) {
            np_mark[i] = (void *)0, --np_marked;
            np_disabled &= ~(1u << i);
        }
    return 0;
}
static int np_held(const widget_t *image) {
    for (unsigned i = 0; i < NP_MARKS; ++i)
        if (np_mark[i] == image) return 1;
    return 0;
}
static int slide_icons(void) {
    return card_theme_slide_icons() && card_theme_keep_icons() && st.np_slide;
}
static int use_marks(void) { return flat_pages() || theme_pictures_has_marks() || slide_icons(); }
/* A page's images, n of them, all or none: those not held yet, if they all fit */
void np_mark_add(widget_t *const *image, unsigned n) {
    unsigned fresh = 0;
    if (!use_marks()) return;
    for (unsigned k = 0; k < n; ++k) fresh += image[k] && !np_held(image[k]);
    if (!fresh || np_marked + fresh > NP_MARKS) return; /* no room: they stay stock's, seen */
    for (unsigned k = 0, i = 0; k < n; ++k) {
        if (!image[k] || np_held(image[k])) continue;
        while (np_mark[i]) ++i;
        np_mark[i] = image[k], ++np_marked;
        widget_set_opacity(image[k], 0);
        widget_on(image[k], EVT_DESTROY, np_mark_gone, image[k]);
    }
}
/* Nested buttons already travel with the art. Only pinned window children need a shift. */
int np_mark_slides(widget_t *m) {
    if (!slide_icons() || !st.np_win || !m || P(m, W_PARENT) != st.np_win || !np_held(m)) return 0;
    const char *name = widget_get_prop_str(m, "name", "");
    return !tk_strcmp(name, "img_playmode") || !tk_strcmp(name, "img_fav");
}
static void restore_touch(unsigned i) {
    if (!(np_disabled & (1u << i))) return;
    np_disabled &= ~(1u << i);
    if (widget_get_visible(np_mark[i])) widget_set_sensitive(np_mark[i], 1);
}
/* The other pages must not take a tap at either button's old position. */
void np_marks_slide(widget_t *win) {
    int slide = slide_icons();
    if ((!slide && !np_disabled) || !win || win != st.np_win) return;
    int away = slide && widget_get_prop_int(st.np_slide, "value", 0);
    for (unsigned i = 0; i < NP_MARKS; ++i) {
        widget_t *m = np_mark[i];
        if (!m || (slide && !np_mark_slides(m))) continue;
        if (!away)
            restore_touch(i);
        else if (!(np_disabled & (1u << i)) && widget_get_visible(m)) {
            widget_set_sensitive(m, 0);
            np_disabled |= 1u << i;
        }
    }
}
/* Move both top buttons' faces and glyphs inside the 92 px bezel. Stock draws Return
 * with a 5 px lift, and takes its original offsets back if the theme changes. */
#define GLASS_CENT_DX 10
#define GLASS_CENT_DY 5
static void inset_return(widget_t *win) {
    int glass = card_theme_glass();
    if (!np_centred() || (!glass && !widget_get_prop_int(win, "_np_inset", 0))) return;
    widget_t *back = widget_lookup(win, "img_return", 1);
    if (!back) return;
    int x = glass ? 6 + GLASS_CENT_DX : 0, y = -5 + (glass ? GLASS_CENT_DY : 0);
    widget_set_prop_int(back, "style:normal:x_offset", x);
    widget_set_prop_int(back, "style:pressed:x_offset", x);
    widget_set_prop_int(back, "style:normal:y_offset", y);
    widget_set_prop_int(back, "style:pressed:y_offset", y);
    widget_set_prop_int(win, "_np_inset", glass);
}
/* Local Now Playing's More, play mode and heart */
void np_marks_page(widget_t *win) {
    static const char *const names[] = { "img_more", "img_playmode", "img_fav" };
    widget_t *image[3];
    if (!win) return;
    inset_return(win);
    if (use_marks()) {
        for (unsigned i = 0; i < 3; ++i) image[i] = widget_lookup(win, names[i], 1);
        np_mark_add(image, 3);
    }
    np_marks_slide(win);
}
/* Keep the artwork and the widgets' full hit areas. Centred's stock Return
 * glyph has an optical offset within its 60 px button (tools/ipod.py). */
static rect_t glass_mark(widget_t *m, canvas_t *canvas, int h, int dx, int dy, int state) {
    rect_t box = { I(m, W_X) + (I(m, W_W) - 42) / 2 + dx, I(m, W_Y) + (I(m, W_H) - h) / 2 + dy, 42,
                   h };
    unsigned face = state > 0 ? flat_on() : flat_rest[ipod_light()];
    glass_np_button(canvas, &box, face, state,
                    glass_pressure(m, canvas, &box, state >= 0 && glass_down(m)));
    return box;
}
void np_marks(widget_t *w, canvas_t *canvas) {
    static const char *const glyphs[][2] = {
        { "play_more", "np_more" },    { "play_moredown", "np_more_q" },
        { "play_fav", "np_heart_on" }, { "play_unfav", "np_heart_off" },
        { "play_order", "np_order" },  { "play_random", "np_shuffle" },
        { "play_cycle", "np_repeat" }, { "play_cycle1", "np_repeat1" },
    };
    if (!np_marked || !w || !P(canvas, CANVAS_LCD)) return;
    int flat = flat_pages();
    int sliding = slide_icons();
    if (!flat && !theme_pictures_has_marks() && !sliding) {
        for (unsigned i = 0; i < NP_MARKS; ++i)
            if (np_mark[i]) {
                restore_touch(i);
                widget_set_opacity(np_mark[i], 255);
                np_mark[i] = (void *)0;
            }
        np_marked = 0;
        return;
    }
    if (np_disabled && !sliding) np_marks_slide(st.np_win);
    int shift = sliding && w == st.np_win ? theme_pictures_shift(canvas) : 0;
    unsigned *sheet = theme_pictures_marks();
    for (unsigned i = 0; i < NP_MARKS; ++i) {
        widget_t *m = np_mark[i];
        if (!m || P(m, W_PARENT) != w || !widget_get_visible(m)) continue;
        int moves = sliding && np_mark_slides(m);
        if (moves && shift <= -I(w, W_W)) continue;
        const char *image = widget_get_prop_str(m, "image", "");
        char name[40];
        unsigned bitmap[64]; /* bitmap_t: width @0, height @4 */
        /* An image that names none answers null, not the default. More is one: stock draws it as
         * its style's background, play_more or, pressed, play_moredown. Another, a station's heart
         * before its first state, has nothing to draw. */
        if (!image || !*image) {
            if (tk_strcmp(widget_get_prop_str(m, "name", ""), "img_more")) continue;
            image = tk_strcmp(widget_get_prop_str(m, "state_for_style", ""), "pressed")
                        ? "play_more"
                        : "play_moredown";
        }
        unsigned *art = bitmap;
        int glass = card_theme_glass() && st.np_win && window_of(m) == st.np_win;
        const char *key = glass ? widget_get_prop_str(m, "name", "") : "";
        int more = glass && !tk_strcmp(key, "img_more"), centred = glass && np_centred();
        /* With marks.png only Centred's top pair keeps its glass faces. */
        if (sheet && !(more && centred)) glass = 0;
        int sx = 0, state = 0;
        for (unsigned k = 0; k < sizeof glyphs / sizeof *glyphs; ++k)
            if (!tk_strcmp(image, glyphs[k][0])) {
                if (sheet) {
                    art = sheet;
                    sx = (int)(k * sheet[1]);
                    if (glass) state = glass_state(m, 0);
                } else if (flat) {
                    /* Favourites, shuffle and repeat stay lit independently of a press. */
                    if (glass) state = glass_state(m, k == 2 || k >= 5);
                    int dark_ink =
                        state > 0 ? bright_tone(flat_over(flat_on())) == 0 : ipod_light();
                    tk_snprintf(name, sizeof name, FLAT_ART "%s_%s",
                                glyphs[glass && k == 1 ? 0 : k][1], dark_ink ? "l" : "d");
                    image = name;
                }
                break;
            }
        if (art == bitmap && widget_load_image(m, image, bitmap)) continue;
        int bh = (int)art[1], bw = art == bitmap ? (int)art[0] : bh, src[4] = { sx, 0, bw, bh },
            dst[4] = { I(m, W_X) + (I(m, W_W) - bw) / 2, I(m, W_Y) + (I(m, W_H) - bh) / 2, bw, bh };
        int dx = moves ? shift : 0;
        if (dx) {
            int width = glass && bw < 42 ? 42 : bw;
            int x = I(m, W_X) + (I(m, W_W) - width) / 2 + dx;
            if (x + width <= 0 || x >= I(w, W_W)) continue;
        }
        rect_t box = { 0 };
        if (glass) {
            /* Centre the two flat glyphs on the same baseline. The stock
             * heart (and its rating overlay) sits 3 px below play mode. */
            if (more && centred) dx -= GLASS_CENT_DX;
            int dy = centred && !tk_strcmp(key, "img_playmode") ? 3
                     : more && centred                          ? GLASS_CENT_DY
                                                                : 0;
            dst[1] += dy;
            unsigned fill = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR);
            box = glass_mark(m, canvas, more ? (centred ? 30 : 26) : 42, dx, dy, state);
            if (more && centred) {
                widget_t *back = widget_lookup(w, "img_return", 0);
                if (back && widget_get_visible(back))
                    glass_mark(back, canvas, 30, GLASS_CENT_DX, -5 + GLASS_CENT_DY,
                               glass_state(back, 0));
            }
            stock_canvas_set_fill_color(canvas, fill);
        }
        dst[0] += dx;
        canvas_draw_image(canvas, art, src, dst);
        if (moves) rate_fill_mark(m, canvas, dx);
        if (state < 0) glass_mute(canvas, &box, box.h / 2);
    }
}
