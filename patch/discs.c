/* Disc headings: "Disc N" on the first song of each disc in a list of one album's songs: the album
 * page's, Go to Album's (stock's rows), Cover Flow's track list and Classic's turned panel
 * (coverflow.c). The idea is M1+ Music's ab_discs (albumpage.c, MIT License, Copyright (c) 2026
 * m1plus-mod contributors). Every such list is sorted by disc, then track (stock's comparator
 * 0x509ea0, coverflow_albums.c album_before), so a row needs the one before it and the last disc's
 * alone: no list is kept, and nothing goes stale when one reloads. Runs on the UI thread. */
#include "navigation.h"

/* ponytail: a tag's disc above this is garbage here, so no heading; raise it if a real album has
 * more. */
#define DISC_MAX 999
#define DISC_GAP 8  /* between a title's box and the caption's */
#define DISC_W 72   /* a caption's box when its text can't be measured */
#define DISC_CAP 96 /* its widest: a longer translation ends in "…" */

static int disc_of(void *list, unsigned i) { return I(deque_at(list, i), REC_DISC); }

/* 1 when row i of an album's songs starts a disc, where the album has two or more (Disc Headings
 * on). Songs with no
 * disc number sort before the first disc: they have no heading and take none away, and with no
 * disc 1 they are it, so the first disc after them has one. O(1), but for the discs over DISC_MAX,
 * which sort last and count for nothing. */
int disc_head(void *list, unsigned i) {
    void *r = deque_at(list, i);
    const char *album = P(r, REC_ALBUM);
    int d = I(r, REC_DISC), before = i ? disc_of(list, i - 1) : 0;
    if (d < 1 || d > DISC_MAX || !album || !*album || !pod_value(POD_DISC_HEADS))
        return 0; /* the Unknown album is no one album */
    if (before > 0) return before != d;
    if (i && d > 1) return 1;
    unsigned last = deque_size(list);
    while (last > 1 && disc_of(list, last - 1) > DISC_MAX) --last;
    return disc_of(list, last - 1) != d;
}

/* A caption on parent, as high as it: a row's second line in its look, at the right of its box. */
static widget_t *disc_label(widget_t *parent) {
    widget_t *label = text(parent, 0, 0, DISC_W, I(parent, W_H));
    widget_set_name(label, "disc");
    widget_use_style(label, "s_scrlabel_white20l");
    widget_set_prop_int(label, "style:normal:text_color", (int)SPOT_GREY);
    widget_set_prop_int(label, "style:normal:font_size", 16);
    widget_set_prop_str(label, "style:normal:text_align_h", "right");
    hscroll_label_set_only_focus(label, 1); /* an ellipsis, never a marquee */
    return label;
}

/* "Disc N" for r in label, its box cut to the text: the width, hscroll_label's two 2 px margins
 * and 4 px for a theme's own face in it. ponytail: measured in stock's face at the row's px. */
static int disc_set(widget_t *label, void *r) {
    char s[64];
    tk_snprintf(s, sizeof s, tr("Disc %d"), I(r, REC_DISC));
    widget_set_text_utf8(label, s);
    int px = theme_font(label, ROLE_META, FONT_ROW) >> 2, w = 0;
    const unsigned *t = widget_get_text(label);
    canvas_t *canvas = widget_get_canvas(label);
    if (canvas && t) {
        canvas_set_font(canvas, (const char *)0, px ? px : 16);
        w = (int)(canvas_measure_text(canvas, t, wide_len(t)) + 0.5f);
    }
    w = w <= 0 ? DISC_W : w + 8 > DISC_CAP ? DISC_CAP : w + 8;
    widget_resize(label, w, I(label, W_H));
    return w;
}

/* The caption of r, which starts a disc, on item, a row of ours, ending at right; what stands left
 * of it ends DISC_GAP before it, both ends alike where the row's text is centred. The caption is
 * the last child, so no index moves. */
void disc_caption(widget_t *item, void *r, int right, int centred) {
    unsigned n = widget_count_children(item);
    widget_t *label = disc_label(item);
    int w = disc_set(label, r), x = right - w;
    widget_move_resize(label, x, 0, w, I(item, W_H));
    for (unsigned i = 0; i < n; ++i) {
        widget_t *c = widget_get_child(item, i);
        int cut = I(c, W_X) + I(c, W_W) - (x - DISC_GAP);
        if (cut <= 0 || I(c, W_X) >= x) continue;
        widget_move_resize(c, I(c, W_X) + (centred ? cut : 0), I(c, W_Y),
                           I(c, W_W) - (centred ? 2 * cut : cut), I(c, W_H));
    }
}

/* Stock's rows show one album's songs: its class, and no artist's, genre's or composer's All row
 * (classinfo +8). Search's genres open the album page too (0xff09), a playlist's class (0xff13) has
 * a page of its own. */
int one_album(void) {
    const unsigned char *info = (const unsigned char *)g_local_classinfo_save;
    int cls = I(info, 0);
    return cls == 0xff10 || ((cls == 0xff11 || cls == 0xff12 || cls == 0xff14) && !info[8]);
}

/* The album page's row i, which stock builds in item once and never reuses. The row's layouter
 * (compact_row_layout) ends the text before whatever shows after it. */
int ringnav_album_row(widget_t *item, int i) {
    int ret = albuminfo_row(item, i);
    void *list = P(p_deque_showlist, 0);
    widget_t *button = widget_get_child(item, 0);
    if (button && one_album()) {
        if (disc_head(list, (unsigned)i)) disc_set(disc_label(button), deque_at(list, (unsigned)i));
        if (card_theme_album_header())
            album_number(button, deque_at(list, (unsigned)i), (unsigned)i);
    }
    return ret;
}

/* Go to Album's row i bound to a pooled button: its caption is written or hidden on each bind.
 * Where the set leaves the row to stock's layouter, the text's boxes give up what the caption
 * takes: 41 px are free after them (stock's 335 px button less 8, a 50 px cover, 14, the 200 px
 * text, 14 and 8). */
int ringnav_songlist_row(widget_t *button, int i) {
    static const struct {
        const char *name;
        int w; /* stock's */
    } boxes[] = { { "view_info", 200 },
                  { "scrlabel_name", 200 },
                  { "view_artist", 200 },
                  { "scrlabel_artist", 151 } };
    int ret = songlist_row(button, i);
    void *list = P(p_deque_showlist, 0);
    widget_t *label = widget_lookup(button, "disc", 0);
    int head = one_album() && disc_head(list, (unsigned)i);
    if (!head && !label) return ret;
    if (!label) label = disc_label(button);
    int cut = head ? disc_set(label, deque_at(list, (unsigned)i)) - 41 : 0;
    if (cut < 0) cut = 0;
    widget_set_visible(label, head, 0);
    for (unsigned k = 0; geom_val(V_STOCK_ROW) == SET_STOCK_ROW && k < sizeof boxes / sizeof *boxes;
         ++k) {
        widget_t *c = widget_lookup(button, boxes[k].name, 1);
        if (c) widget_resize(c, boxes[k].w - cut, I(c, W_H));
    }
    widget_layout_children(button);
    return ret;
}
