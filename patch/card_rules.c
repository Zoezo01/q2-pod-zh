/* A card theme's widget rules (docs/internals.md, Themes: Card themes): a Q2 Theme Studio file's
 * page, hide, move, size, font, align, color, text and volume rules, in card_theme_parse's pass
 * as the Studio's reader reads them, card_widgets.inc standing in for its catalogue; applied as Now
 * Playing and the lock screen open, and at each layout of Home, under a theme that takes
 * a card theme's look (card_theme_load drops them under any other). And its homeart line, Home's
 * pictures in Split. */
#include "card_paths.h"
#include "navigation.h"

enum {
    CR_ALIGN = 0, /* takes CR_FONT and stores the choice separately from the flags */
    CR_HIDE = 1,
    CR_MOVE = 2,
    CR_SIZE = 4,
    CR_FONT = 8,
    CR_SQUARE = 16,
    CR_TEXT = 32,
    CR_SHOW = 64,
    CR_COLOR = 128
};
#define CARD_WIDGET(page, name, acts, font, w, h) { name, page, acts, font, { w, h } },
static const struct {
    const char *name;
    unsigned char page, acts, font;
    short box[2]; /* from 0, 0 */
} rows[] = {
#include "card_widgets.inc"
};
#define ROWS (sizeof rows / sizeof *rows)
#define ART 0 /* rows[ART], the art: its glyph and spinner follow it */
#define POS 6 /* rows[POS], label_ipod_pos, which ends at More's x */
enum { ALBUM = 3, QUALITY = 7, ELAPSED, REMAIN, PLAY_BAR, VOL_BAR, DOTS, LYRICS, INFO, VIS };
/* rows[i]'s box on the set the theme boots: label_ipod_pos's 3 px narrower off the ipod set, on the
 * one other set a theme with card colours runs on (tools/theme.py: Compact's, its bar 4 px shorter,
 * More 3 px left). The theme's, not st.geom: the parse runs in settings_read, before theme_boot
 * writes it. */
static const short *box_of(unsigned i) {
    static const short pos[2] = { 300, 40 }, page_c[2] = { 375, 294 };
    if (!theme_geom(&themes[st.theme])) return rows[i].box;
    if (i == POS) return pos;
    return i >= ELAPSED && i <= VOL_BAR ? page_c : rows[i].box;
}
static const char *const pages[] = { "playing_page", "saverscreen_page", "home_page" }; /* CARD_* */
static const char *const aligns[] = { "left", "center", "right" }; /* cr.align is one-based */
/* rows[HOME] on: Home's main list, in HOME_ROWS' order */
#define HOME (ROWS - 8)
/* Room for either layout's Home picture. */
#define ART_URL "file://" SD_OLD "/images/art00.jpg"

/* Each row's rules, the last line of each kind winning: flags its CR_* rules, font its px (0:
 * none), ink its final text colour, box a move's x and y and a size's w and h, words a Home row's
 * (rows[HOME + i]); page: the parse's, its CARD_* + 1, 0 none. homeart's: secs a turn, art its
 * JPEGs' numbers (1 on), arts how many; and its turn: slot the one checked + 1, shown its
 * picture's number (0: refused), url its name. vol_px is the volume readout size, 0 for the
 * layout's default and -1 to hide it. All zero means no rules. */
static struct {
    unsigned char flags[ROWS], font[ROWS], align[ROWS], page, arts, art[24], shown, vol_beside;
    signed char vol_px;
    short box[ROWS][4], secs;
    char words[ROWS - HOME][41], url[sizeof ART_URL];
    unsigned slot, ink[ROWS];
} cr __attribute__((section(".scratch")));
int card_home __attribute__((section(".scratch")));

/* v held to lo..hi, lo when hi is less */
static int fit(int v, int lo, int hi) {
    v = v > hi ? hi : v;
    return v < lo ? lo : v;
}
static int is(const char *w, unsigned n, const char *s) { return !strncmp(w, s, n) && !s[n]; }
/* w's n bytes as -?[0-9]+, saturated at 30000 either way, into *v: 0 when they aren't one */
int card_whole(const char *w, unsigned n, int *v) {
    unsigned i = *w == '-', a = 0;
    if (i == n) return 0;
    for (; i < n; ++i) {
        if (w[i] < '0' || w[i] > '9') return 0;
        if (a < 30000) a = a * 10 + (unsigned)(w[i] - '0');
    }
    a = a < 30000 ? a : 30000;
    *v = *w == '-' ? -(int)a : (int)a;
    return 1;
}

/* n bytes at s into to (41 bytes), a row's words: 1 only when they are as the Studio's cleanText
 * leaves words, which is how it writes them: valid UTF-8, none of the controls it drops (C0, DEL,
 * C1, U+2028 and U+2029) or the other spaces it makes one ' ' (JS's \s), no space at either end or
 * beside another, at most 24 characters and 40 bytes. Else 0: Q2 Pod doesn't clean them. */
int card_words(char *to, const char *s, unsigned n) {
    /* what cleanText drops or makes a space, but the space */
    static const unsigned short out[][2] = { { 0, 0x1f },        { 0x7f, 0xa0 },
                                             { 0x1680, 0x1680 }, { 0x2000, 0x200a },
                                             { 0x2028, 0x2029 }, { 0x202f, 0x202f },
                                             { 0x205f, 0x205f }, { 0x3000, 0x3000 },
                                             { 0xfeff, 0xfeff } };
    unsigned chars = 0;
    if (!n || n > 40 || *s == ' ' || s[n - 1] == ' ') return 0;
    memcpy(to, s, n), to[n] = 0;
    if (!utf8_text(to)) return 0;
    for (const unsigned char *p = (const unsigned char *)to; *p; ++chars) {
        unsigned c = *p++, k = (c >= 0xc0) + (c >= 0xe0) + (c >= 0xf0), v = k ? c & (0x3f >> k) : c;
        while (k--) v = v << 6 | (*p++ & 63);
        if (v == ' ' && *p == ' ') return 0;
        for (unsigned j = 0; j < sizeof out / sizeof *out; ++j)
            if (v >= out[j][0] && v <= out[j][1]) return 0;
    }
    return chars <= 24;
}

/* homeart's KINDS (n bytes) and SECONDS, as card_rule_line's comment has them */
static void homeart(const char *kinds, unsigned n, int secs) {
    unsigned i = 0;
    while (i < n && (kinds[i] == 'j' || kinds[i] == 'g')) ++i;
    if (!i || i < n || i > 24) return;
    cr.secs = (short)fit(secs, 3, 600), cr.arts = 0;
    for (unsigned j = 0; j < i; ++j)
        if (kinds[j] == 'j') cr.art[cr.arts++] = (unsigned char)(j + 1);
}

/* v, a size's W and H, held to rows[i]'s box */
static void hold_size(unsigned i, int v[2]) {
    const short *b = box_of(i);
    int bw = b[0], bh = b[1],
        least = rows[i].acts & CR_FONT            ? 12
                : (i == PLAY_BAR || i == VOL_BAR) ? 4
                                                  : 40;
    if (rows[i].acts & CR_SQUARE)
        v[0] = v[1] = v[0] < v[1] ? v[0] : v[1], bw = bh = bw < bh ? bw : bh;
    v[0] = fit(v[0], least, bw), v[1] = fit(v[1], least, bh);
}

/* card_theme_parse, each line at q: page NAME, hide W, move W X Y, size W W H, font W PX and text W
 * WORDS, as the Studio's reader takes them: words at each single space (its split(' ')) to the
 * line's end (an LF, or a CR and its LF), each verb its exact count of words (text at least
 * three), W a row of the page the last page line named that takes the verb, X, Y, W, H and PX
 * whole numbers; anything else is skipped. A page line out of shape names no page, so the lines
 * under it are skipped too. A size is held to the row's box (the art square, 40 up to its box's
 * smaller side; else text 12, a bar 4 and a page 40, up to the box's sides), and kept as written on
 * a row that moves but keeps its own size, the box it's centred in; a font to 8..120, 0 or the
 * row's own size clearing it; a move is kept as written, held to the box as it applies; WORDS, the
 * rest of the line, are the row's when clean, else it has none. And homeart SECONDS KINDS, on any
 * page: SECONDS a whole number held to 3..600, KINDS 1 to 24 of j (a JPEG) and g (a GIF, never
 * read), the turns going over the j letters, each keeping its number among them all.
 * theme_motion_words (fade, blink, grow, motion) and theme_pictures_words (playing slide, cover
 * spin) see each line first. Now Playing labels take color W #rrggbb and align W left|center|right.
 * On any page, volume font PX sets the readout's size (8 to 28, 0 hides it) and volume beside
 * uses the inline times for speakers. */
void card_rule_line(const char *q) {
    static const struct {
        char verb[6];
        unsigned char words, act;
    } verbs[] = { { "hide", 2, CR_HIDE },  { "move", 4, CR_MOVE },   { "size", 4, CR_SIZE },
                  { "font", 3, CR_FONT },  { "color", 3, CR_COLOR }, { "text", 3, CR_TEXT },
                  { "align", 3, CR_ALIGN } };
    const char *w[8] = { 0 };
    unsigned n[8] = { 0 }, k = 0;
    for (const char *p = q;; ++p) {
        int end = !*p || *p == '\n' || (*p == '\r' && p[1] == '\n');
        if (*p != ' ' && !end) continue;
        if (k < 8) w[k] = q, n[k] = (unsigned)(p - q);
        ++k, q = p + 1;
        if (end) break;
    }
    if (theme_motion_words(w, n, k) || theme_pictures_words(w, n, k))
        return; /* theme_motion.c, theme_pictures.c */
    if (is(w[0], n[0], "page")) {
        cr.page = 0;
        for (unsigned p = 0; k == 2 && p < sizeof pages / sizeof *pages; ++p)
            if (is(w[1], n[1], pages[p])) cr.page = (unsigned char)(p + 1);
        return;
    }
    int v[2];
    if (is(w[0], n[0], "volume")) {
        if (k == 2 && is(w[1], n[1], "beside")) cr.vol_beside = 1;
        if (k == 3 && is(w[1], n[1], "font")) {
            if (is(w[2], n[2], "0"))
                cr.vol_px = -1;
            else if (card_whole(w[2], n[2], v) && v[0] >= 8 && v[0] <= 28)
                cr.vol_px = (signed char)v[0];
        }
        return;
    }
    if (k == 3 && is(w[0], n[0], "homeart")) {
        if (card_whole(w[1], n[1], v)) homeart(w[2], n[2], v[0]);
        return;
    }
    for (unsigned j = 0; j < sizeof verbs / sizeof *verbs; ++j) {
        unsigned act = verbs[j].act, i = 0;
        if ((act == CR_TEXT ? k < 3 : k != verbs[j].words) || !is(w[0], n[0], verbs[j].verb))
            continue;
        unsigned takes = act == CR_SIZE ? CR_SIZE | CR_MOVE : act; /* a size on a row that moves */
        if (act == CR_ALIGN) takes = CR_FONT;
        while (i < ROWS && (rows[i].page + 1 != cr.page || !(rows[i].acts & takes) ||
                            !is(w[1], n[1], rows[i].name)))
            ++i;
        if (i == ROWS) return;
        if (act == CR_ALIGN) {
            if (rows[i].page != CARD_PLAYING) return;
            for (unsigned a = 0; a < sizeof aligns / sizeof *aligns; ++a)
                if (is(w[2], n[2], aligns[a])) cr.align[i] = (unsigned char)(a + 1);
            return;
        }
        if (act == CR_COLOR) {
            unsigned c = card_colour(w[2], "#");
            if (c) cr.ink[i] = 0xff000000u | c, cr.flags[i] |= CR_COLOR;
            return;
        }
        if (act == CR_TEXT) { /* WORDS: from w[2] to the line's end, q - 1 */
            cr.flags[i] &= (unsigned char)~CR_TEXT;
            if (card_words(cr.words[i - HOME], w[2], (unsigned)(q - 1 - w[2])))
                cr.flags[i] |= CR_TEXT;
            return;
        }
        if ((k > 2 && !card_whole(w[2], n[2], v)) || (k > 3 && !card_whole(w[3], n[3], v + 1)))
            return;
        if (act == CR_FONT) {
            int px = v[0] ? fit(v[0], 8, 120) : 0;
            cr.font[i] = (unsigned char)(px == rows[i].font ? 0 : px);
            return;
        }
        if (act == CR_SIZE && rows[i].acts & CR_SIZE) hold_size(i, v);
        if (act != CR_HIDE) {
            short *at = cr.box[i] + (act == CR_SIZE ? 2 : 0);
            at[0] = (short)v[0], at[1] = (short)v[1];
        }
        cr.flags[i] |= (unsigned char)act;
        return;
    }
}

/* card_theme_parse's start, and card_theme_load wherever the file's rules don't apply: none. */
void card_rules_clear(void) {
    memset(&cr, 0, sizeof cr);
    st.card_rules = card_home = 0;
}
/* card_theme_load, the file applying: the pages that hold a rule, a bit per CARD_*, into
 * st.card_rules, which the hooks read first, and Home's into card_home, which coverflow_home.c
 * reads; both, 0 for none. */
int card_rules_used(void) {
    st.card_rules = cr.vol_px || cr.vol_beside || card_theme_keep_icons() ? 1 << CARD_PLAYING : 0;
    for (unsigned i = 0; i < ROWS; ++i)
        if (cr.flags[i] | cr.font[i] | cr.align[i]) st.card_rules |= 1 << rows[i].page;
    card_home = (st.card_rules >> CARD_HOME & 1) | (cr.arts ? CARD_HOME_ART : 0); /* CARD_HOME_* */
    return st.card_rules | card_home;
}

static void hide(widget_t *w) {
    if (!w) return;
    widget_set_visible(w, 0, 0);
    widget_set_opacity(w, 0);   /* unpainted (widget_paint) when stock shows it again */
    widget_set_sensitive(w, 0); /* a hidden widget keeps its taps */
}
/* px (0: none) as label w's text size, held to its height: on every state (the labels are
 * disabled) and in _card_px for paint_caps */
static void font(widget_t *w, int px) {
    static const char *const sizes[] = { "style:normal:font_size", "style:focused:font_size",
                                         "style:disable:font_size", "_card_px" };
    int h = I(w, W_H);
    for (unsigned s = 0; px && s < sizeof sizes / sizeof *sizes; ++s)
        widget_set_prop_int(w, sizes[s], px < h ? px : h);
}
/* w centred on art's box, dx, dy across from art's parent to w's */
static void centre(widget_t *w, widget_t *art, int dx, int dy) {
    if (w)
        widget_move_resize(w, dx + I(art, W_X) + (I(art, W_W) - I(w, W_W)) / 2,
                           dy + I(art, W_Y) + (I(art, W_H) - I(w, W_H)) / 2, I(w, W_W), I(w, W_H));
}

/* These widgets have a self-layout: keep their boxes on the next layout too. */
static void place(widget_t *w, rect_t r) {
    char x[12], y[12], width[12], height[12];
    tk_snprintf(x, sizeof x, "%d", r.x);
    tk_snprintf(y, sizeof y, "%d", r.y);
    tk_snprintf(width, sizeof width, "%d", r.w);
    tk_snprintf(height, sizeof height, "%d", r.h);
    widget_set_self_layout_params(w, x, y, width, height);
    widget_move_resize(w, r.x, r.y, r.w, r.h);
}

/* Available before ringnav_playing shifts Left's controls down in full screen. */
static int playing_height(widget_t *win) {
    if (st.np_open_layout == NP_CENTRED) return I(win, W_H);
    return np_options() & NP_LEFT_FULL ? 320 - NP_LEFT_PAD : box_of(ELAPSED)[1];
}

/* The slide indicator spans the column. Moving its box horizontally would clip the dots.
 * Anchor the group instead, leaving room for four 8 px dots at 16 px intervals. */
int card_dots_moved(void) { return cr.flags[DOTS] & CR_MOVE; }
int card_dots_hidden(void) { return (cr.flags[DOTS] & CR_HIDE) && card_playing_layout(); }
static void move_dots(widget_t *win, widget_t *dots) {
    widget_t *col = P(dots, W_PARENT);
    if (!col) return;
    char x[12];
    int top = fit(cr.box[DOTS][1], 0, playing_height(win) - I(col, W_Y) - 10);
    if (top + 10 > I(col, W_H)) widget_resize(col, I(col, W_W), top + 10);
    tk_snprintf(x, sizeof x, "%dpx", fit(cr.box[DOTS][0], 28, 375 - 28));
    widget_set_prop_str(dots, "anchor_x", x);
    widget_set_prop_str(dots, "anchor_y", "0px");
    place(dots, (rect_t){ 0, top, 375, 10 });
}

/* On the pages after the cover, a size alone gives equal side margins. A move sets
 * the top and left margins. Trim the other two edges to fit. */
static void page_box(unsigned i, rect_t *r, int w, int h, int min_w, int min_h) {
    const short *b = cr.box[i];
    if (cr.flags[i] & CR_SIZE) {
        r->w = fit(b[2], min_w, w), r->h = b[3];
        r->x = (w - r->w) / 2;
    }
    if (cr.flags[i] & CR_MOVE) r->x = b[0], r->y = b[1];
    r->x = fit(r->x, 0, w - min_w);
    r->y = fit(r->y, 0, h - min_h);
    r->w = fit(r->w, min_w, w - r->x);
    r->h = fit(r->h, min_h, h - r->y);
}

/* Keep view_lrc itself in place: the visualizer takes its top from there. The
 * scroll view's self-layout survives a relayout or a rebuild of the song's lines. */
void card_rules_lyrics(void) {
    if (!cr.flags[LYRICS]) return;
    widget_t *lrc = st.np_lrc, *msg = widget_lookup(st.np_win, "label_lyricmsg", 1);
    if (msg && cr.ink[LYRICS]) {
        if (st.np_full) {
            /* A song change can show “No lyrics”. Restore stock white and its Light Mode flip. */
            char key[STYLE_KEY];
            widget_set_prop_int(msg, "_final_n", 0);
            for (int i = 0; i < INK_BUTTON; ++i)
                widget_set_prop_int(msg, style_key(key, ink_state[i], "text_color"), -1);
        } else
            text_ink(msg, cr.ink[LYRICS], INK_BUTTON);
    }
    if (!lrc || !(cr.flags[LYRICS] & (CR_MOVE | CR_SIZE))) return;
    if (st.np_full) {
        widget_set_self_layout_params(lrc, "0", "0", "100%", "100%");
        return;
    }
    int h = st.np_open_layout == NP_CENTRED && st.np_slide ? I(st.np_slide, W_H) - 20 : 178;
    rect_t r = { 0, 0, 375, h };
    page_box(LYRICS, &r, 375, h, LYRIC_SLOT, LYRIC_SLOT);
    place(lrc, r);
    if (msg) {
        /* The message is a sibling of view_lrc. The cover can move independently. */
        if (st.np_open_layout == NP_CENTRED) r.y += I(P(lrc, W_PARENT), W_Y);
        r.y += (r.h - I(msg, W_H)) / 2;
        r.h = I(msg, W_H);
        place(msg, r);
    }
}
unsigned card_lyric_ink(void) { return st.np_full ? 0 : cr.ink[LYRICS]; }
int card_lyric_margin(void) {
    return !st.np_full && (cr.flags[LYRICS] & (CR_MOVE | CR_SIZE)) ? 0 : LYRIC_X;
}

/* Only stock's wrapped Location label needs the remaining space. Its scroller, like Album
 * and Genre, takes one row so the text stays at the top of the box. */
static void info_column(widget_t *view) {
    widget_t *slide = P(view, W_PARENT), *first = widget_get_child(view, 0);
    if (!slide || !first) return;
    int top = I(first, W_Y), pitch = I(first, W_H);
    rect_t r = { I(first, W_X), top, I(first, W_W), I(slide, W_H) - top };
    page_box(INFO, &r, 375, I(slide, W_H), 40, 9 * pitch);
    for (int i = 0, n = widget_count_children(view); i < n; ++i) {
        widget_t *w = widget_get_child(view, i);
        int dy = I(w, W_Y) - top;
        if (cr.flags[INFO] & (CR_MOVE | CR_SIZE)) {
            int h = dy == 8 * pitch && I(w, W_H) > pitch ? r.h - dy : pitch;
            widget_move_resize(w, r.x, r.y + dy, r.w, h);
        }
        if (cr.ink[INFO]) text_ink(w, cr.ink[INFO], INK_BUTTON);
    }
}

/* The visualizer's six drawings share a fixed height and fit the original 225 px
 * column through the full 375 px slide. Leave the slide and its tap target alone. */
unsigned card_rules_visualizer(rect_t *r, int h) {
    if (cr.flags[VIS] & (CR_MOVE | CR_SIZE)) page_box(VIS, r, r->w, h, 225, r->h);
    return cr.ink[VIS];
}
/* Move individual widgets between the window and slide. A window-sized view takes every swipe. */
static int reparent(widget_t *to, widget_t *w) {
    if (!w) return 0;
    widget_t *parent = P(w, W_PARENT);
    if (!parent || widget_remove_child(parent, w)) return 0;
    if (!widget_add_child(to, w)) return 1;
    widget_add_child(parent, w);
    return 0;
}
/* The art page is still 100x100 before layout. Use its slide's dimensions, keeping a
 * window label at its requested position if it crosses the edge or can't change parent. */
static void slide_with_art(widget_t *win, widget_t *w, int *x, int *y, int width, int h) {
    widget_t *slide = st.np_slide;
    if (!slide || P(w, W_PARENT) != win) return;
    widget_t *cover = widget_lookup(win, "img_cover", 1);
    widget_t *view = cover ? P(cover, W_PARENT) : (void *)0;
    if (!view || P(view, W_PARENT) != slide) return;
    int ox = 0, oy = 0;
    for (widget_t *p = slide; p && p != win; p = P(p, W_PARENT)) ox += I(p, W_X), oy += I(p, W_Y);
    if (*x >= ox && *x - ox + width <= I(slide, W_W) && *y >= oy && *y - oy + h <= I(slide, W_H) &&
        reparent(view, w))
        *x -= ox, *y -= oy;
}

/* The page dots' rules; a theme made for Left gives Centred (shared) only the move. */
static void apply_dots(widget_t *win, widget_t *dots, int shared) {
    unsigned f = cr.flags[DOTS];
    if (f & CR_MOVE) move_dots(win, dots);
    if (card_dots_hidden()) hide(dots);
    if (shared || !(f & CR_COLOR)) return;
    char key[STYLE_KEY];
    unsigned ink = RGBA(cr.ink[DOTS] & 0xffffff);
    for (int s = 0; s < INK_BUTTON; ++s) {
        widget_set_prop_int(dots, style_key(key, ink_state[s], "selected_fg_color"), (int)ink);
        widget_set_prop_int(dots, style_key(key, ink_state[s], "fg_color"),
                            (int)(ink & 0x4dffffff));
    }
}

/* Stock centres the track in the slider and takes a drag anywhere inside it. Restore as
 * much of the asset's touch height as fits equally above and below a thin track. A bar
 * below the sliding pages must leave their swipes and the cover's buttons alone. */
static int seek_pad(widget_t *w, int y, int h, int bottom) {
    int pad = fit((I(w, W_H) - h) / 2, 0, bottom - y - h);
    widget_t *slide = st.np_slide, *col = slide ? P(slide, W_PARENT) : (void *)0;
    if (col) {
        int end = I(col, W_Y) + I(slide, W_Y) + I(slide, W_H);
        if (y >= end) y -= end;
    }
    return pad < y ? pad : y;
}

/* The track, including the thicker scrub, still fits the theme's unpadded box. */
int card_bar_limit(widget_t *w) {
    int width = I(w, W_W), h = I(w, W_H);
    if ((cr.flags[PLAY_BAR] & CR_SIZE) && card_playing_layout()) h = fit(h, 0, cr.box[PLAY_BAR][3]);
    return width < h ? width : h;
}

/* ringnav_playing, before rate_bind (so the heart's rating fill goes where the heart is), and
 * lockscreen_init, after big_clock: page's rules on its window, once. A size is the rule's,
 * or, on a row that keeps its own, the box the Studio drew it in, the widget centred in
 * it; a move, or the place a size alone leaves, is held to the row's box, its parent's laid-out
 * size (the art's parent is still 100x100 here, before the first layout), but down to the open
 * window's foot for a widget on Centred's window, and the slide's for the art, the quality line and
 * the rest of Centred's; a font is held to the label's height, on every state (the labels are
 * disabled) and in _card_px for paint_caps; a move or size shows a row the asset hides (CR_SHOW); a
 * hide is unseen and untouchable. The art's glyph (its tap) and spinner follow it: centred on it
 * again, the spinner a child of the window, and the glyph hidden with it. */
void card_rules_apply(widget_t *win, int page) {
    if (!win || !(st.card_rules >> page & 1)) return;
    int centred = page == CARD_PLAYING && st.np_open_layout == NP_CENTRED;
    int shared = centred && !card_playing_layout();
    if (centred && card_theme_keep_icons()) {
        widget_t *buttons = widget_lookup(win, "view_buttons", 1);
        for (unsigned n = buttons ? widget_count_children(buttons) : 0; n; --n)
            if (!reparent(win, widget_get_child(buttons, 0))) break;
    }
    for (unsigned i = 0; i < ROWS; ++i) {
        if (i == VOL_BAR || i == LYRICS || i == VIS || (shared && i < DOTS)) continue;
        unsigned f = cr.flags[i];
        int px = cr.font[i], al = cr.align[i];
        widget_t *w = (f || px || al) && rows[i].page == page ? widget_lookup(win, rows[i].name, 1)
                                                              : (void *)0;
        if (!w) continue;
        if (i == DOTS) {
            apply_dots(win, w, shared);
            continue;
        }
        if (i == INFO) {
            info_column(w);
            continue;
        }
        const short *b = box_of(i), *r = cr.box[i];
        int ww = I(w, W_W), h = I(w, W_H), x = f & CR_MOVE ? r[0] : I(w, W_X),
            y = f & CR_MOVE ? r[1] : I(w, W_Y);
        if (f & CR_SIZE && rows[i].acts & CR_SIZE)
            ww = r[2], h = r[3];
        else if (f & CR_SIZE) /* a size it can't take: centred in the Studio's box */
            x += (r[2] - ww) / 2, y += (r[3] - h) / 2;
        if (f & (CR_MOVE | CR_SIZE)) {
            int bottom = b[1];
            if (centred && P(w, W_PARENT) == win)
                bottom = I(win, W_H);
            else if ((centred || i == ART || i == QUALITY) && st.np_slide) {
                bottom = I(st.np_slide, W_H);
                /* Left's quality line starts in the art page. Keep its origin if it leaves. */
                if (i == QUALITY && y + h > bottom && reparent(win, w)) {
                    y += I(P(st.np_slide, W_PARENT), W_Y);
                    bottom = playing_height(win);
                    widget_set_sensitive(w, 0);
                }
            }
            if (h > bottom) {
                h = bottom;
                if (i == ART) ww = h;
            }
            y = fit(y, 0, bottom - h);
            x = fit(x, 0, b[0] - ww);
            if (centred && i > ART && i <= ALBUM && card_theme_slide_icons())
                slide_with_art(win, w, &x, &y, ww, h);
            int pad = i == PLAY_BAR ? seek_pad(w, y, h, bottom) : 0;
            widget_move_resize(w, x, y - pad, ww, h + 2 * pad);
        }
        font(w, px);
        if (al) {
            widget_set_prop_str(w, "style:normal:text_align_h", aligns[al - 1]);
            widget_set_prop_str(w, "style:focused:text_align_h", aligns[al - 1]);
            widget_set_prop_str(w, "style:disable:text_align_h", aligns[al - 1]);
            if (i == ALBUM) widget_set_prop_int(w, "_card_align", al);
        }
        /* A label over playing.png can have a different background from the page. */
        if (f & CR_COLOR) {
            text_ink(w, cr.ink[i], INK_BUTTON);
            widget_set_prop_int(w, "_card_ink", (int)cr.ink[i]); /* np_centred_inks keeps it */
        }
        if (f & (CR_MOVE | CR_SIZE) && rows[i].acts & CR_SHOW) widget_set_visible(w, 1, 0);
        if (f & CR_HIDE) hide(w);
        if (i != ART) continue;
        widget_t *glyph = widget_lookup(win, "img_playstate", 1);
        int dx = 0, dy = 0;
        for (widget_t *p = P(w, W_PARENT); p && p != win; p = P(p, W_PARENT))
            dx += I(p, W_X), dy += I(p, W_Y);
        if (f & (CR_MOVE | CR_SIZE))
            centre(glyph, w, 0, 0), centre(widget_lookup(win, "image_wait", 1), w, dx, dy);
        if (f & CR_HIDE) hide(glyph);
    }
}

/* coverflow_home_layout, while a Home row has a rule (card_home), after its own hides and the
 * shortcut labels and before home_width lays the labels out for their words: list's rows in
 * HOME_ROWS' order, then each hidden one last (Folder, either shortcut and Streaming hidden there,
 * or by a rule), so the order holds across layouts; a rule's words and font on a row's label (its
 * first child), and its hide on the row. Settings' font (rows[ROWS - 1]) also sizes the list
 * Settings opens, Playback and System, by their labels' names (the Carousel's cards share their
 * rows'), in Home's window, list's parent. */
void card_rules_home(widget_t *list) {
    static const char *const sets[] = { "label_playback", "label_system" };
    for (unsigned i = 0; cr.font[ROWS - 1] && i < 2; ++i) {
        widget_t *label = widget_lookup(P(list, W_PARENT), sets[i], 1);
        if (label) font(label, cr.font[ROWS - 1]);
    }
    widget_t *row[ROWS - HOME];
    for (unsigned i = 0; i < ROWS - HOME; ++i) {
        unsigned f = cr.flags[HOME + i];
        row[i] = widget_lookup(list, rows[HOME + i].name, 1); /* not the Carousel's cards */
        widget_t *label = row[i] ? widget_get_child(row[i], 0) : (void *)0;
        if (!label) continue;
        widget_restack(row[i], i);
        if (f & CR_TEXT) widget_set_text_utf8(label, cr.words[i]);
        unsigned up[64]; /* a card theme's capitals (caps home) */
        if (card_theme_caps(up, 64, widget_get_text(label), CAPS_HOME)) widget_set_text(label, up);
        font(label, cr.font[HOME + i]);
        if (f & CR_HIDE) hide(row[i]);
    }
    for (unsigned i = 0; i < ROWS - HOME; ++i)
        if (row[i] && !widget_get_visible(row[i])) widget_restack(row[i], ROWS - HOME - 1);
}

/* paint_caps, for Minimal's capitals over label w (Now Playing's album, Home's labels, Centred's
 * times under glass): the px a font rule gave it, 0 when a rule hid it, else def. */
int card_rule_px(widget_t *w, int def) {
    if (!st.card_rules) return def;
    return widget_get_visible(w) ? widget_get_prop_int(w, "_card_px", def) : 0;
}
/* theme_motion_row, at each paint of Home's lists under a grow line: row's label at its font line's
 * px plus add, held to its height as font() holds it, written only when that changes. A row that
 * isn't one of Home's main list, or has no font line, keeps its size. */
void card_rules_grow(widget_t *row, int add) {
    widget_t *label = widget_get_child(row, 0);
    const char *name = widget_get_prop_str(row, "name", "");
    for (unsigned i = HOME; label && i < ROWS; ++i) {
        int px = cr.font[i] + add, h = I(label, W_H);
        if (cr.font[i] && !tk_strcmp(name, rows[i].name) &&
            widget_get_prop_int(label, "_card_px", 0) != (px < h ? px : h))
            font(label, px);
    }
}

/* A track length change must not refit a theme's own times and bar. */
int card_rules_bar_moved(void) {
    return card_playing_layout() &&
           ((cr.flags[ELAPSED] | cr.flags[REMAIN] | cr.flags[PLAY_BAR]) & (CR_MOVE | CR_SIZE));
}
int card_volume_px(void) { return card_playing_layout() ? cr.vol_px : 0; }
/* The volume's number, in the times' place, takes the elapsed time's colour: 0xffRRGGBB, 0 none */
unsigned card_volume_ink(void) { return card_playing_layout() ? cr.ink[ELAPSED] : 0; }
int card_volume_beside(void) { return cr.vol_beside && card_playing_layout(); }
/* The volume track follows the progress track, including its thickness. A rule
 * can give it its own origin and width in Now Playing's coordinates. */
int card_rules_vol(rect_t *bar, int dy) {
    int f = cr.flags[VOL_BAR];
    if (!f || !card_playing_layout()) return 0;
    const short *r = cr.box[VOL_BAR], *bounds = box_of(VOL_BAR);
    int h = st.np_open_layout == NP_CENTRED ? I(st.np_win, W_H) : bounds[1];
    if (f & CR_MOVE) bar->x = r[0], bar->y = dy + r[1];
    if (f & CR_SIZE) bar->w = r[2];
    bar->x = fit(bar->x, 0, bounds[0] - bar->w);
    bar->y = fit(bar->y, dy, dy + h - bar->h);
    return 1;
}

/* np_theme, as Now Playing opens and at a Theme change: 1 while a rule hides the open page's art,
 * so its glyph stays clear. */
int card_rules_art_hidden(void) {
    return cr.flags[ART] & CR_HIDE && st.np_cover && !widget_get_visible(st.np_cover);
}

/* coverflow_home_art, on each paint of Home in Split while homeart names a JPEG (card_home): this
 * turn's picture in *cover and its own key, or key while the turn's is refused. A turn is secs of
 * the clock (time_now_ms), and the turns go round the JPEGs. As a turn starts its picture is
 * checked, once: a JPEG frame header with each side at most 1024 (picture_size) and at most 1 MB,
 * so nothing else reaches the decoder; and the last turn's, when another or none shows now, is
 * unloaded by name, so one picture is held. */
unsigned card_rules_art(const char **cover, unsigned key) {
    unsigned slot = time_now_ms() / 1000 / (unsigned)cr.secs, item = cr.art[slot % cr.arts];
    if (slot + 1 != cr.slot) {
        char url[sizeof ART_URL];
        static const char *const dirs[] = { SD_POD, SD_OLD };
        int pass;
        for (pass = 0; pass < 2; ++pass) {
            int w = 0, h = 0;
            snprintf(url, sizeof url, "file://%s/images/art%02u.jpg", dirs[pass], item);
            if (picture_size(url + 7, &w, &h) >> 4 == 0xc && w && h && w <= 1024 && h <= 1024 &&
                (unsigned long)file_size(url + 7) <= 1 << 20)
                break;
        }
        if (pass == 2) item = 0;
        if (cr.shown && (cr.shown != item || strcmp(cr.url, url)))
            image_manager_unload_bitmap_by_name(image_manager(), cr.url);
        memcpy(cr.url, url, sizeof url);
        cr.slot = slot + 1, cr.shown = (unsigned char)item;
    }
    if (!cr.shown) return key;
    *cover = cr.url;
    return 1u << 31 | cr.shown;
}
