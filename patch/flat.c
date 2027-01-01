/* The flat look's shared parts (a theme's pages.own painter flat, flat_pages): its colours, what is
 * on, its bar, a label on its paper, its prompts (confirm_*_flat) and the hold menu's card
 * (hold_card_flat). Every other screen's flat painter sits beside Classic's in that screen's
 * file. */
#include "navigation.h"

/* Final colours, [0] dark, [1] light: a control at rest, the ink, a quiet line; flat_ink and
 * flat_quiet are these two's (_0) as card_theme_load leaves them, a card theme's stated text and
 * muted its page's half's */
const unsigned flat_rest[2] = { 0x2c2c2e, 0xe9e9ec }, flat_ink0[2] = { 0xffffff, 0x1c1c1e },
               flat_quiet0[2] = { 0x98989d, 0x6e6e73 };
unsigned flat_ink[2] __attribute__((section(".scratch"))),
    flat_quiet[2] __attribute__((section(".scratch")));
/* Without a card page the shared scheme holds the light half's colours even in the dark. */
unsigned flat_page(void) { return ipod_paper() ? scheme()->paper : 0; }
unsigned flat_page_ink(void) { return ipod_paper() ? scheme()->ink : 0xffffff; }
/* What is on, final: the theme's selection bar, its middle row (paint_selection's SEL_BAR), so a
 * lit button matches the row that is chosen. A neutral accent's bar (Graphite's dark grey) is
 * about a button's grey at rest: it takes its red tone, the silver, as Classic's lit tiles do.
 * Over Classic's own pages (classic_pages) it is those tiles' colour (quick_page's qs_tile): the
 * theme's own scheme's blue (Classic Blue's), another accent's red tone. */
unsigned flat_on(void) {
    const scheme_t *S = scheme();
    if (card_theme_glass()) return S->tones[0];
    if (classic_pages() && theme()->schemes[accent()].label) return 0x207cde;
    return flip_if(ipod_light(), classic_pages() || neutral(S->tones[0])
                                     ? accent_tone(TONE_RED)
                                     : mix(S->tones[0], S->tones[1], 1, 2));
}
/* Text on what is on (on, flat_on's), final 0xRRGGBB: white, or the ink on a bright fill; a card
 * theme's selected text on its stated select (SCHEME_SEL), as its lit rows have it. */
unsigned flat_over(unsigned on) {
    const scheme_t *S = scheme();
    return S->flags & SCHEME_SEL && on == S->tones[0] ? S->sel_text
           : bright_tone(on)                          ? flat_ink[1]
                                                      : 0xffffff;
}
/* The flat look's headings and words: the theme's own face (theme_face's), or bold */
const char *flat_face(void) {
    return theme()->font[ROLE_TITLE] == FONT_CLASSIC_LIGHT ? "classic-light" : "bold";
}
/* A round box in a final colour: stock's, one call, as a row at a time costs a page's other parts
 * their share of a paint. Light Mode's ink is held off it, as flipping a colour back is not exact.
 */
void flat_box(canvas_t *canvas, rect_t *r, unsigned rgba, unsigned radius) {
    unsigned raw = ui_ink_raw(1);
    fill_box(canvas, r, rgba, radius);
    ui_ink_raw(raw);
}
/* A solid face with a one-pixel lip. Keep the control's bounds and hit area. */
void raised_button(canvas_t *canvas, const rect_t *r, unsigned rgb, int radius) {
    round_fill(canvas, r, rgb, radius);
    round_row(canvas, r, radius, 0, 0x38ffffff);
    round_row(canvas, r, radius, r->h - 1, 0x36000000);
    row_below(canvas, r, radius, 0x58000000);
}

/* The same 36 px control, with its marks outside the track. The thumb travels
 * between the two ends for the full range of the original bar. */
static void thumb_bar(canvas_t *canvas, const rect_t *r, int part, unsigned rest, unsigned on,
                      int marks) {
    int pad = marks == BAR_PLAIN ? 13 : 40;
    rect_t track = { r->x + pad, r->y + 13, r->w - 2 * pad, 10 };
    int pos = part <= r->h ? 0 : (part - r->h) * track.w / (r->w - r->h);
    if (card_theme_glass()) {
        ++track.y;
        track.h = 8;
        glass_thumb(canvas, &track, pos, on);
        return;
    }
    round_fill(canvas, &track, rest, 5);
    inset_top(canvas, &track, 5, 0x50);
    if (pos >= 10) {
        track.w = pos;
        round_fill(canvas, &track, on, 5);
    }
    raised_button(canvas, &(rect_t){ track.x + pos - 13, r->y + 5, 26, 26 }, 0xf4f5f7, 13);
}
/* A 36 px bar, flat: r at rest, its first part px in what is on (none at 0, never less than its own
 * round end), and its marks in its ends (BAR_SUNS, BAR_SPEAKERS, or none): the near one on the
 * fill, white, or dark on a bright fill, and the far one quiet until the fill reaches it, then the
 * near one's ink. */
void flat_bar_on(widget_t *w, canvas_t *canvas, const rect_t *r, int part, unsigned rest, int marks,
                 unsigned on, int custom_rest) {
    static const struct {
        const char *near, *far;
        signed char nx, ny, fx, fy; /* the near one's place from r's corner, the far one's in */
    } mark[] = { [BAR_SUNS] = { "drop_dim", "drop_bright", 6, 6, 33, 3 },
                 [BAR_SPEAKERS] = { "spk_quiet", "spk_loud", 12, 11, 34, 11 } };
    const char *dark = bright_tone(on) ? "_l" : "";
    rect_t f = { r->x, r->y, part < r->h ? r->h : part, r->h };
    char name[32];
    int raised = card_theme_raised() && r->w > 90;
    if (raised) {
        thumb_bar(canvas, r, part, rest, on, marks);
        dark = ipod_light() ? "_l" : "";
    } else {
        round_fill(canvas, r, rest, 18);
        if (part > 0) round_fill(canvas, &f, on, 18);
    }
    if (marks != BAR_SUNS && marks != BAR_SPEAKERS) return;
    /* ponytail: the near mark is the fill's ink even with no fill; every caller fills at least the
     * round end, a mark quiet in the half there would take images of its own */
    int reached = raised || part > r->w - r->h / 2;
    /* over Classic's own pages the speakers are Classic's (tools/art.py SPEAKER_INKS): white or _l
     * on the fill, the far one unreached the half's _l or _d, not the quiet greys */
    int classic = marks == BAR_SPEAKERS && classic_pages();
    const char *on_ink = classic ? (*dark ? "_l" : "_w") : dark;
    tk_snprintf(name, sizeof name, "%s%s%s", classic ? "classic_light_" : FLAT_ART,
                mark[marks].near, on_ink);
    paint_art(w, canvas, name, r->x + mark[marks].nx, r->y + mark[marks].ny);
    tk_snprintf(name, sizeof name, "%s%s%s", classic ? "classic_light_" : FLAT_ART, mark[marks].far,
                reached        ? on_ink
                : classic      ? (ipod_light() ? "_l" : "_d")
                : custom_rest  ? (bright_tone(rest) ? "_l" : "")
                : ipod_light() ? "_ql"
                               : "_qd");
    paint_art(w, canvas, name, r->x + r->w - mark[marks].fx, r->y + mark[marks].fy);
}
void flat_bar(widget_t *w, canvas_t *canvas, const rect_t *r, int part, unsigned rest, int marks) {
    flat_bar_on(w, canvas, r, part, rest, marks, flat_on(), 0);
}
/* A page's label on the half's paper: slider_label's box and face, its ink the dark half's
 * 0xRRGGBB, no longer final, so Light Mode's style hook turns it with the page. */
void page_label(widget_t *w, int x, int y, int ww, int h, int px, const char *face, unsigned rgb) {
    slider_label(w, x, y, ww, h, px, face);
    widget_set_prop_int(w, "_final_n", 0);
    widget_set_prop_int(w, "style:normal:text_color", (int)(0xff000000u | (RGBA(rgb) & 0xffffffu)));
}

/* The flat look's prompts (dialog.confirm painter flat): dialogs.c's confirm_track,
 * paint_selection and confirm_labels hand over to these. */
/* confirm_track's, flat: Form A's paper, or the tray, the toast's box, then each cell at rest, the
 * pages' grey, or a lighter one on the tray's dark box. */
#define CONFIRM_TRAY_REST 0x48484a
void confirm_track_flat(widget_t *w, canvas_t *canvas, int form) {
    void *lcd = P(canvas, CANVAS_LCD);
    widget_t *cell[2] = { widget_lookup(w, "img_cancel", 0), widget_lookup(w, "img_enter", 0) };
    if (!lcd || !cell[0] || !cell[1]) return;
    unsigned fill = (unsigned)I(lcd, LCD_FILL_COLOR);
    int light = ipod_light();
    unsigned grey = form == FORM_TRAY && !card_theme_glass() ? CONFIRM_TRAY_REST : flat_rest[light];
    if (form == FORM_TRAY) {
        rect_t tray = { 38, 248, 299, 56 };
        if (card_theme_glass())
            glass_panel(w, canvas, &tray, 12);
        else if (!popup_blur(w, canvas, &tray, 12))
            flat_box(canvas, &tray, TOAST_RGBA, 12);
    } else if (card_theme_glass()) {
        /* 20 px above the first line and below Shut Down's buttons, 8 below other buttons. */
        rect_t sheet = { 16, 41, 343, 253 };
        bar_rect(canvas, 0xa0000000, 0, 0, 375, 320);
        glass_panel(w, canvas, &sheet, 40);
    } else {
        bar_rect(canvas, RGBA(flat_page()), 0, BAR_ROWS, 375, 320 - BAR_ROWS);
        paint_bar(w, canvas); /* over Quick Settings nothing else draws it */
    }
    for (int k = 0; k < 2; ++k) {
        rect_t r = { I(cell[k], W_X), I(cell[k], W_Y), I(cell[k], W_W), I(cell[k], W_H) };
        if (card_theme_glass())
            glass_button(canvas, &r, 18, grey, glass_state(cell[k], 0),
                         glass_pressure(cell[k], canvas, &r, glass_down(cell[k])));
        else if (card_theme_raised())
            raised_button(canvas, &r, grey, 18);
        else
            round_fill(canvas, &r, grey, 18);
    }
    stock_canvas_set_fill_color(canvas, fill);
}
/* The flat look's cell that holds, flat in what is on, from paint_selection's confirm branch. */
void confirm_lit(canvas_t *canvas, const rect_t *c) {
    unsigned on = flat_on();
    if (card_theme_raised())
        raised_button(canvas, c, on, 18);
    else
        round_fill(canvas, c, on, 18);
}
/* confirm_labels', flat: no shadow; on the cell that holds flat_over's; on the other the half's
 * ink, or white on the tray's dark box. */
void confirm_labels_flat(widget_t *w, canvas_t *canvas, int form) {
    widget_t *cell[2] = { widget_lookup(w, "img_cancel", 0), widget_lookup(w, "img_enter", 0) };
    int light = ipod_light(), lit = st.sel_w == w ? st.sel_row : -1;
    if (!cell[0] || !cell[1]) return;
    unsigned over = flat_over(flat_on());
    unsigned plain = form == FORM_TRAY && !card_theme_glass() ? 0xffffff : flat_ink[light];
    unsigned raw = ui_ink_raw(1); /* final, as flat_box */
    for (int k = 0; k < 2; ++k) {
        const unsigned *s = widget_get_text(cell[k]);
        rect_t r = { I(cell[k], W_X), I(cell[k], W_Y), I(cell[k], W_W), I(cell[k], W_H) };
        draw_centred(canvas, s, wide_len(s), &r, CONFIRM_FLAT_PX, RGBA(k == lit ? over : plain));
    }
    ui_ink_raw(raw);
}

int raised_hold(widget_t *view) {
    return st.qm_dialog && card_theme_raised() && flat_dialogs() && window_of(view) == st.qm_dialog;
}

/* The hold menu's card, flat (hold_paint): its header and rows on the half's paper, then HOLD_FOOT
 * rows of it, the height of its corners, so the last row's band stays inside them. over: 0 before
 * the dialog's children (the card, and a line under its header), 1 after them (a hairline round the
 * card, a pixel outside it, over whatever lies there). Final colours. */
void hold_card_flat(canvas_t *canvas, const rect_t *card, int head, int over, int blurred) {
    unsigned line = ipod_light() ? 0xd1d1d6 : 0x38383a, paper = flat_page();
    if (card_theme_glass()) {
        glass_frame(canvas, card, over, blurred);
        if (!over)
            scrub_row(canvas, ipod_light() ? 0x24000000 : 0x27ffffff, card->x + 14,
                      card->y + head - 2, card->w - 28);
        return;
    }
    if (card_theme_raised()) {
        unsigned base = ipod_light() ? 0xf0f1f4 : 0x22272c;
        if (over)
            round_ring(canvas, card, 13, ipod_light() ? 0x30000000 : 0x35ffffff);
        else if (!blurred)
            round_fill(canvas, card, base, 13);
        return;
    }
    if (over) {
        rect_t ring = { card->x - 1, card->y - 1, card->w + 2, card->h + 2 };
        round_ring(canvas, &ring, 11, 0xff000000u | line);
        return;
    }
    if (!blurred) round_fill(canvas, card, paper, 10);
    bar_rect(canvas, RGBA(line), card->x, card->y + head - 1, card->w, 1);
}
