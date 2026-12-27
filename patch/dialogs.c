/* Confirmation prompts, hold menus and toasts. */
#include "navigation.h"

/* Classic's dialogs (CONFIRM_CLASSIC_LIGHT), in screen pixels and final colours. A dialog
 * is full-screen (0, 0, 375, 320) and its background clear, so the bar and the page show through.
 */
/* The confirm's form: the tray for the prompt confirm_over asked it for, the page for any other.
 * The first confirm painted after the call takes its verb and form, so a prompt stock opens over it
 * (a held power key) keeps its own. None where the theme leaves its prompts stock's. */
int confirm_form(widget_t *win) {
    if (P(win, W_PARENT) != window_manager() ||
        tk_strcmp(widget_get_prop_str(win, "name", ""), "confirminfo_dialog"))
        return FORM_NONE;
    if (st.confirm_verb && !st.confirm_win) st.confirm_win = win;
    if (theme()->painter[PAINT_CONFIRM] == CONFIRM_STOCK) return FORM_NONE;
    return st.confirm_tray && win == st.confirm_win ? FORM_TRAY : FORM_PAGE;
}
/* The confirm's second cell names what it does, in every theme: the verb confirm_over gave
 * or a delete's (stock's context kind 3, the only one with msg_delcheckbutton). All others
 * keep their tr_text, set for Shut Down as its asset loads.
 * ponytail: stock's kind-1 prompts (its playlist Add and Delete, Remove from Playlist) and the
 * Line Out warning open with nothing to tell them by but their translated text; a hook on their
 * callers would name theirs. Runs in paints, so only if it differs. */
static void confirm_verb(widget_t *w) {
    const char *verb = w == st.confirm_win                         ? st.confirm_verb
                       : widget_lookup(w, "msg_delcheckbutton", 0) ? tr("Delete")
                                                                   : (const char *)0;
    if (!verb) return;
    widget_t *ok = widget_lookup(w, "img_enter", 0);
    char now[64] = "";
    if (!ok) return;
    widget_get_text_utf8(ok, now, sizeof now);
    if (strncmp(now, verb, sizeof now - 1)) widget_set_text_utf8(ok, verb);
}
/* An inset shadow from above (0, 2, blur 2): of its alpha a, what a gaussian leaves on each row. */
void inset_top(canvas_t *canvas, const rect_t *r, int R, unsigned a) {
    static const unsigned char part[] = { 239, 177, 79, 17 };
    for (int i = 0; i < 4; ++i) round_row(canvas, r, R, i, (a * part[i] >> 8) << 24);
}
/* A box's one-pixel light below it. */
void row_below(canvas_t *canvas, const rect_t *r, int R, unsigned c) {
    rect_t down = { r->x, r->y + 1, r->w, r->h };
    round_row(canvas, &down, R, r->h - 1, c);
}
/* Form A's track, its 30 rows on the light half */
static const unsigned confirm_light[30] = { 0x7389a5, 0x7b90a9, 0x8094ac, 0x8598af, 0x8a9cb2,
                                            0x8fa0b5, 0x94a4b9, 0x98a8bc, 0x9dacbf, 0xa2b0c1,
                                            0xa5b2c3, 0xa8b5c5, 0xaab7c7, 0xadb9c9, 0xb0bccb,
                                            0xb3becd, 0xb5c0ce, 0xb7c1cf, 0xb8c2d0, 0xb9c3d1,
                                            0xbbc4d2, 0xbcc5d3, 0xbec7d4, 0xbfc8d4, 0xbfc8d4,
                                            0xc0c8d5, 0xc0c8d5, 0xbfc8d5, 0xbfc7d4, 0xbec7d4 };
const stops_t confirm_dark = { 4, { 0, 30, 85, 100 }, { 0x14171c, 0x1d2127, 0x2a2f36, 0x191c21 } },
              confirm_tray = { 8,
                               { 0, 8, 20, 34, 44, 49, 92, 100 },
                               { 0x6a707a, 0x565c66, 0x464b54, 0x343840, 0x22252c, 0x121419,
                                 0x111216, 0x1b1f26 } },
              confirm_well = { 5,
                               { 0, 25, 70, 90, 100 },
                               { 0x07090d, 0x0e1015, 0x15181e, 0x1c1f26, 0x0b0d12 } };
/* w's text in the theme's face where it has the characters, centred; px of that face. */
static void face_label(widget_t *w, int px) {
    const char *face = theme_face(widget_get_text(w), -1, &px);
    widget_set_prop_str(w, "style:normal:font_name", face ? face : "default");
    widget_set_prop_int(w, "style:normal:font_size", px);
    widget_set_prop_str(w, "style:normal:text_align_h", "center");
    widget_set_prop_str(w, "style:normal:text_align_v", "middle");
}
/* A prompt line wider than its 327 px box stops at the last space or comma that fits; the rest, a
 * label of its own under it. A line with nowhere to break keeps its marquee. */
static widget_t *confirm_wrap(widget_t *w, widget_t *line, canvas_t *canvas) {
    enum { CHARS = 96 };
    unsigned head[CHARS];
    const unsigned *s = widget_get_text(line);
    int n = (int)wide_len(s), px = 28, cut = 0;
    if (!n || n >= CHARS || !P(canvas, CANVAS_LCD)) return (void *)0;
    canvas_set_font(canvas, theme_face(s, n, &px), px);
    if (canvas_measure_text(canvas, s, n) <= 327) return (void *)0;
    for (int k = 1; k < n && canvas_measure_text(canvas, s, k) <= 327; ++k)
        if (s[k] == ' ' || s[k - 1] == ',') cut = k;
    if (!cut) return (void *)0;
    widget_t *rest = hscroll_label_create(w, 0, 0, 327, 30);
    widget_use_style(rest, widget_get_prop_str(line, "style", ""));
    widget_set_text(rest, s + cut + (s[cut] == ' '));
    memcpy(head, s, (unsigned)cut * sizeof *head);
    head[cut] = 0;
    widget_set_text(line, head);
    return rest;
}
/* The confirm's first paint, before its background: its background clear, the prompt placed or (the
 * tray: the selected row says what it's for) hidden, msg_delcheckbutton left where it is, the
 * buttons moved onto their cells, each max(76, text + 36) wide (the flat look's taller, in smaller
 * words, 8 apart). Stock binds them by name. Their ink goes: confirm_labels draws it over its
 * shadow (the flat look's with none). Once: the cells' height, the look's, says it is done. Stock's
 * asset holds the two buttons, and dialog_confirminfo_dialog_init adds only hscroll_labels, the
 * prompt's lines, and msg_delcheckbutton, so whatever else is here is a line. */
static void confirm_dress(widget_t *w, canvas_t *canvas, int form) {
    static const char *const clear[] = { "style:normal:text_color", "style:pressed:text_color",
                                         "style:over:text_color", "style:focused:text_color",
                                         "style:pressed:bg_color" };
    widget_t *cell[2] = { widget_lookup(w, "img_cancel", 0), widget_lookup(w, "img_enter", 0) },
             *check = widget_lookup(w, "msg_delcheckbutton", 0);
    int flat = flat_dialogs(), cell_h = flat ? CONFIRM_FLAT_H : 30, gap = flat ? 8 : 0;
    if (!cell[0] || !cell[1] || I(cell[0], W_H) == cell_h) return;
    widget_set_prop_int(w, "style:normal:bg_color", 0);
    int line = 0, width[2];
    for (unsigned i = 0, n = widget_count_children(w); i < n; ++i) {
        widget_t *c = widget_get_child(w, i);
        if (c == check || !tk_strcmp(widget_get_type(c), "button")) continue;
        if (form == FORM_TRAY) {
            widget_set_visible(c, 0, 0);
            continue;
        }
        widget_move_resize(c, 24, 61 + 30 * line++, 327, 30);
        face_label(c, 28);
        widget_t *rest = confirm_wrap(w, c, canvas);
        if (rest) {
            widget_move_resize(rest, 24, 61 + 30 * line++, 327, 30);
            face_label(rest, 28);
        }
    }
    /* Keep the buttons and any deletion checkbox exactly where stock tests
     * them. A short question fits in the same sheet as its two actions. */
    if (flat && card_theme_glass() && !check && line > 0 && line <= 5) {
        int first = 226 - line * 30;
        widget_set_prop_int(w, "_question", first);
        for (unsigned i = 0, n = widget_count_children(w); i < n; ++i) {
            widget_t *c = widget_get_child(w, i);
            if (tk_strcmp(widget_get_type(c), "button"))
                widget_move_resize(c, 24, first + I(c, W_Y) - 61, 327, 30);
        }
    }
    for (int k = 0; k < 2; ++k) {
        const unsigned *s = widget_get_text(cell[k]);
        int px = flat ? CONFIRM_FLAT_PX : CONFIRM_CELL_PX, n = (int)wide_len(s);
        canvas_set_font(canvas, theme_face(s, n, &px), px);
        width[k] = (int)(canvas_measure_text(canvas, s, n) + 36.5f);
        if (width[k] < 76) width[k] = 76;
        for (unsigned j = 0; j < sizeof clear / sizeof *clear; ++j)
            widget_set_prop_int(cell[k], clear[j], 0);
    }
    int x = (375 - width[0] - width[1] - gap) / 2,
        y = form == FORM_TRAY ? (flat ? 258 : 265) : (flat ? 250 : 258);
    widget_move_resize(cell[0], x, y, width[0], cell_h);
    widget_move_resize(cell[1], x + width[0] + gap, y, width[1], cell_h);
}
/* Classic's tick for a checked row, 13 x 8 from x, y: dy, x, w of each 1 px line. */
void paint_tick(canvas_t *canvas, int x, int y) {
    static const unsigned char tick[][3] = { { 0, 11, 2 }, { 1, 10, 2 }, { 2, 9, 2 }, { 3, 8, 2 },
                                             { 4, 0, 2 },  { 4, 7, 2 },  { 5, 1, 2 }, { 5, 6, 2 },
                                             { 6, 2, 2 },  { 6, 5, 2 },  { 7, 3, 3 } };
    for (unsigned i = 0; i < sizeof tick / sizeof *tick; ++i)
        canvas_fill_rect(canvas, x + tick[i][1], y + tick[i][0], tick[i][2], 1);
}
/* Delete File's check_button under a set_text theme: its icons are stock's rings, emptied
 * (ringnav_image_add), so the box is drawn where the 26 px icon goes. Stock centres icon, its 10 px
 * spacer and text together (s_msg_checkbutton_style: icon_at 5). Under the button, whose icon is
 * clear; the button's own invalidate repaints this. */
static void confirm_check(widget_t *w, canvas_t *canvas) {
    widget_t *check = theme()->set_text ? widget_lookup(w, "msg_delcheckbutton", 0) : (void *)0;
    void *lcd = check ? P(canvas, CANVAS_LCD) : (void *)0;
    if (!lcd) return;
    const unsigned *s = widget_get_text(check);
    canvas_set_font(canvas, (void *)0, 20);
    int text = (int)(canvas_measure_text(canvas, s, (int)wide_len(s)) + 0.5f);
    int x = I(check, W_X) + (I(check, W_W) - 26 - 10 - text) / 2 + 3,
        y = I(check, W_Y) + I(check, W_H) / 2 - 10;
    unsigned fill = (unsigned)I(lcd, LCD_FILL_COLOR), ink = RGBA(scheme()->ink);
    rect_t box = { x, y, 20, 20 };
    round_ring(canvas, &box, 6, ink);
    stock_canvas_set_fill_color(canvas, ink);
    if (widget_get_prop_int(check, "value", 0)) paint_tick(canvas, x + 4, y + 6);
    stock_canvas_set_fill_color(canvas, fill);
}
/* Under the selection: Form A's paper, or the tray with its shadow, then the track. */
static void confirm_track(widget_t *w, canvas_t *canvas, int form) {
    if (flat_dialogs()) {
        confirm_track_flat(w, canvas, form);
        return;
    }
    void *lcd = P(canvas, CANVAS_LCD);
    widget_t *cancel = widget_lookup(w, "img_cancel", 0), *enter = widget_lookup(w, "img_enter", 0);
    if (!lcd || !cancel || !enter) return;
    unsigned fill = (unsigned)I(lcd, LCD_FILL_COLOR);
    rect_t t = { I(cancel, W_X), I(cancel, W_Y), I(cancel, W_W) + I(enter, W_W), I(cancel, W_H) };
    int light = ipod_light();
    if (form == FORM_TRAY) {
        rect_t ring = { 37, 253, 301, 54 }, tray = { 38, 254, 299, 52 };
        paint_art(w, canvas, "classic_light_confirm_shadow", 30, 248);
        round_ring(canvas, &ring, 10, 0x66000000u);
        paint_round_rows(canvas, &tray, &confirm_tray, 9);
        paint_round_rows(canvas, &t, &confirm_well, 6);
        inset_top(canvas, &t, 6, 0xdd);
    } else {
        bar_rect(canvas, RGBA(scheme()->paper), 0, BAR_ROWS, 375, 320 - BAR_ROWS);
        paint_bar(w, canvas); /* over Quick Settings nothing else draws it */
        if (light) {
            /* an inset shadow from the right (-3, 0, blur 3, spread -2) */
            static const unsigned char right[] = { 0x02, 0x06, 0x0e, 0x18 };
            for (int i = 0; i < t.h; ++i) {
                int n = round_inset(6, i, t.h);
                round_row(canvas, &t, 6, i, 0xff000000u | confirm_light[i]);
                for (int c = 0; c < 4; ++c)
                    scrub_row(canvas, (unsigned)right[c] << 24, t.x + t.w - n - 4 + c, t.y + i, 1);
            }
        } else {
            paint_round_rows(canvas, &t, &confirm_dark, 6);
            inset_top(canvas, &t, 6, 0xaa);
        }
    }
    round_ring(canvas, &t, 6, form == FORM_TRAY || !light ? 0x88000000u : 0x1a000000u);
    row_below(canvas, &t, 6, form == FORM_PAGE && light ? 0xb0ffffffu : 0x29ffffffu);
    stock_canvas_set_fill_color(canvas, fill);
}
/* The pale form's lit cell, 30 rows: an inset light right edge, what its shape leaves a pixel left
 * of itself, and, with a cell to its right, a 4 px shade over that one, fading down the rows. Kept
 * a function of its own with one caller: test/patch.py calls it. */
__attribute__((noinline)) void pale_lit(canvas_t *canvas, const rect_t *c, int more) {
    static const unsigned char fade[30] = { 255, 255, 255, 255, 255, 242, 230, 217, 204, 191,
                                            178, 166, 153, 140, 127, 115, 102, 92,  83,  73,
                                            63,  53,  44,  34,  24,  15,  5,   0,   0,   0 },
                               part[4] = { 7, 5, 3, 1 };
    const unsigned char *cover = cover_of(6);
    int right = c->x + c->w - 1;
    lit_rows(canvas, c, ROUND_LEFT | ROUND_RIGHT);
    for (int i = 0; i < c->h; ++i) {
        int row = corner_row(c, 6, i);
        if (row < 0) scrub_row(canvas, 0x4dffffffu, right, c->y + i, 1);
        for (int n = 0; row >= 0 && n < 6; ++n) {
            unsigned a = (unsigned)(cover[row * 6 + n] - (n ? cover[row * 6 + n - 1] : 0));
            if (a) scrub_row(canvas, (a * 0x4d / 255) << 24 | 0xffffffu, right - n, c->y + i, 1);
        }
        for (int k = 0; more && k < 4; ++k) { /* 0x36 at the cell, 0 four pixels on */
            unsigned a = i < (int)sizeof fade ? 0x36u * part[k] / 8 * fade[i] / 255 : 0;
            if (a) scrub_row(canvas, a << 24, right + 1 + k, c->y + i, 1);
        }
    }
}
/* Over the selection: each cell's text over its shadow a row up. White, but for the dark half's
 * unlit cell. */
void confirm_labels(widget_t *w, canvas_t *canvas) {
    widget_t *cell[2] = { widget_lookup(w, "img_cancel", 0), widget_lookup(w, "img_enter", 0) };
    int light = ipod_light(), lit = st.sel_w == w ? st.sel_row : -1;
    if (!cell[0] || !cell[1] || !P(canvas, CANVAS_LCD)) return;
    if (flat_dialogs()) {
        confirm_labels_flat(w, canvas, confirm_form(w));
        return;
    }
    for (int k = 0; k < 2; ++k) {
        const unsigned *s = widget_get_text(cell[k]);
        unsigned n = wide_len(s);
        rect_t r = { I(cell[k], W_X), I(cell[k], W_Y), I(cell[k], W_W), I(cell[k], W_H) },
               up = { r.x, r.y - 1, r.w, r.h };
        draw_centred(canvas, s, n, &up, CONFIRM_CELL_PX, flip_if(light, 0x4d000000u));
        draw_centred(canvas, s, n, &r, CONFIRM_CELL_PX,
                     RGBA(light                                      ? flip(0xffffff)
                          : k == lit || confirm_form(w) == FORM_TRAY ? 0xffffff
                                                                     : 0xcfd6dc));
    }
}
/* The hold menu's panel, Cover Flow's flip panel (coverflow_panel_paint), or the flat look's card
 * (hold_card_flat): the navbar its header, the list its rows. over: 0 before the dialog's
 * children, 1 after them. */
void hold_paint(widget_t *w, canvas_t *canvas, int over) {
    int flat = flat_dialogs();
    widget_t *nav = w && w == st.qm_dialog && (flat || classic_dialogs())
                        ? widget_lookup(w, "view_navbar", 1)
                        : (void *)0,
             *list = nav ? widget_lookup(w, "list_view", 1) : (void *)0;
    if (!list || !P(canvas, CANVAS_LCD)) return;
    unsigned fill = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR);
    rect_t card = { I(nav, W_X), I(nav, W_Y), BACK_W, I(nav, W_H) + I(list, W_H) + HOLD_FOOT };
    if (!over && flat && card_theme_raised())
        bar_rect(canvas, card_theme_glass() ? 0x99000000 : 0x70000000, 0, 0, 375, 320);
    if (flat) {
        int blurred = !over && popup_blur(w, canvas, &card, card_theme_raised() ? 13 : 10);
        hold_card_flat(canvas, &card, I(nav, W_H), over, blurred);
    } else
        coverflow_panel_paint(canvas, I(nav, W_X), I(nav, W_Y), I(nav, W_H),
                              I(nav, W_H) + I(list, W_H), over);
    stock_canvas_set_fill_color(canvas, fill);
}
/* The toast (msginfo_dialog) and the update's dialog: stock's full-screen dialog, clear, under a
 * box sized to its lines, whichever half. The serial's QR takes the box's colour on its own rect.
 * Since V1.34 the plain toast (kind 1) is one word-wrapping label, sized here to its wrapped lines;
 * V1.32's and its kinds 2 and 4 are hscroll_labels, a line each.
 */
#define TOAST_LABEL_W 331
#define TOAST_LINE 24
#define TOAST_PX 22

/* Centre + Return must remain usable while its result is showing. One label on the page,
 * replaced on the next press, with no modal loop or input of its own. */
static widget_t *notice;
static unsigned notice_timer;
static int notice_gone(void *ctx, event_t *event) {
    if (notice == ctx) {
        notice = 0;
        stop_timer(&notice_timer);
    }
    return 0;
}
static int notice_end(const void *unused) {
    notice_timer = 0;
    widget_t *w = notice;
    notice = 0;
    if (w) widget_destroy(w);
    return 7; /* RET_REMOVE */
}
void shortcut_notice(widget_t *page, const char *text) {
    /* A preset's caller may have closed while the picker was open. */
    widget_t *wm = window_manager();
    unsigned i = widget_count_children(wm);
    while (i && widget_get_child(wm, i - 1) != page) --i;
    if (!i) return;
    if (notice && P(notice, W_PARENT) != page) {
        stop_timer(&notice_timer);
        notice_end(0);
    }
    if (!notice) {
        notice = label_create(page, 22, 0, TOAST_LABEL_W, TOAST_LINE);
        if (!notice) return;
        if (!widget_on(notice, EVT_DESTROY, notice_gone, notice)) {
            notice_end(0);
            return;
        }
        widget_set_sensitive(notice, 0);
        widget_use_style(notice, "s_label_white20c");
        widget_set_prop_int(notice, "line_wrap", 1);
        widget_set_prop_int(notice, "word_wrap", 1);
        widget_set_prop_int(notice, "style:normal:round_radius", 10);
    }
    widget_set_text_utf8(notice, text);
    face_label(notice, 20);
    text_ink(notice, 0xffffffffu, INK_LABEL);
    widget_set_prop_int(notice, "style:normal:bg_color", (int)flip_if(ipod_light(), TOAST_RGBA));
    label_resize_to_content(notice, TOAST_LABEL_W, TOAST_LABEL_W, TOAST_LINE, 4 * TOAST_LINE);
    int h = I(notice, W_H) + 12;
    widget_move_resize(notice, 22, I(page, W_H) - 12 - h, TOAST_LABEL_W, h);
    rearm(&notice_timer, notice_end, 1600);
    if (!notice_timer) notice_end(0);
}

static void toast_paint(widget_t *w, canvas_t *canvas) {
    if (!w || P(w, W_PARENT) != window_manager() || !classic_dialogs()) return;
    const char *name = widget_get_prop_str(w, "name", "");
    int qr = !tk_strcmp(name, "showsn_dialog");
    if (!qr && tk_strcmp(name, "msginfo_dialog") && tk_strcmp(name, "checkfw_dialog")) return;
    int light = ipod_light();
    if (!widget_get_prop_int(w, "_toast", 0)) {
        widget_set_prop_int(w, "_toast", 1);
        widget_set_prop_int(w, "style:normal:bg_color", qr ? (int)flip_if(light, TOAST_RGBA) : 0);
        widget_set_prop_int(w, "style:normal:border_color", 0);
        if (qr) widget_set_prop_int(w, "style:normal:round_radius", 12);
    }
    if (qr || !P(canvas, CANVAS_LCD)) return;
    int high = 0, widest = 0;
    for (unsigned i = 0, n = widget_count_children(w); i < n; ++i) {
        widget_t *c = widget_get_child(w, i);
        int wrap = !tk_strcmp(widget_get_type(c), "label");
        if (!wrap && tk_strcmp(widget_get_type(c), "hscroll_label")) continue;
        if (I(c, W_W) != TOAST_LABEL_W) {
            widget_move_resize(c, 22, 145 + high, TOAST_LABEL_W, TOAST_LINE);
            face_label(c, TOAST_PX);
            text_ink(c, 0xffffffffu, INK_LABEL);
            if (wrap) /* stock's 120 px: five lines */
                label_resize_to_content(c, TOAST_LABEL_W, TOAST_LABEL_W, TOAST_LINE, 120);
        }
        const unsigned *s = widget_get_text(c);
        int px = TOAST_PX, chars = (int)wide_len(s);
        canvas_set_font(canvas, theme_face(s, chars, &px), px);
        int text = (int)(canvas_measure_text(canvas, s, chars) + 0.5f);
        if (text > widest) widest = text;
        high += I(c, W_H);
    }
    if (!high) return;
    unsigned fill = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR);
    /* a line too long scrolls or wraps inside its label: never a box wider than that */
    int bw = widest + 44 < TOAST_LABEL_W ? widest + 44 : TOAST_LABEL_W;
    rect_t box = { (375 - bw) / 2, 138, bw, high + 15 };
    if (flat_dialogs() && card_theme_glass())
        glass_panel(w, canvas, &box, 12);
    else if (!flat_dialogs() || !popup_blur(w, canvas, &box, 12))
        fill_box(canvas, &box, flip_if(light, TOAST_RGBA), 12);
    stock_canvas_set_fill_color(canvas, fill);
}

/* A line of the confirm's prompt: not a button or the delete check, and above the rows. */
static int confirm_line(widget_t *c, widget_t *check) {
    return c != check && tk_strcmp(widget_get_type(c), "button") &&
           I(c, W_Y) + I(c, W_H) <= CONFIRM_TOP;
}
/* The confirm pop-up's prompt (stock's own child, "Shut Down?"): CONFIRM_PROMPT_PX, centred in the
 * space above its rows, or above Delete File's "Also delete source file" (stock's check_button
 * msg_delcheckbutton at y 124, centred 20px), which keeps its stock place and style. Stock's
 * two-line prompt (a card put in: "TF Card Inserted", "Scan music?", at y 79 and 124) keeps
 * stock's 45 px between its lines, the pair centred.
 * ponytail: by position, any other non-button child above CONFIRM_TOP. */
static void confirm_prompt(widget_t *w, canvas_t *canvas) {
    if (tk_strcmp(widget_get_prop_str(w, "name", ""), "confirminfo_dialog")) return;
    int form = confirm_form(w);
    confirm_verb(w); /* before the dressing, which measures the cells */
    if (form) {
        confirm_dress(w, canvas, form);
        return;
    }
    widget_t *check = widget_lookup(w, "msg_delcheckbutton", 0);
    unsigned n = widget_count_children(w);
    int bottom = check ? I(check, W_Y) : CONFIRM_TOP, lines = 0;
    for (unsigned i = 0; i < n; ++i) lines += confirm_line(widget_get_child(w, i), check);
    int h = lines > 1 ? 45 : bottom, y = (bottom - lines * h) / 2;
    for (unsigned i = 0; i < n; ++i) {
        widget_t *c = widget_get_child(w, i);
        if (!confirm_line(c, check)) continue;
        int top = y;
        y += h;
        if (!I(c, W_X) && I(c, W_Y) == top && I(c, W_W) == I(w, W_W)) continue;
        widget_move_resize(c, 0, top, I(w, W_W), h);
        widget_set_prop_int(c, "style:normal:font_size", CONFIRM_PROMPT_PX);
        widget_set_prop_str(c, "style:normal:text_align_h", "center");
        widget_set_prop_str(c, "style:normal:text_align_v", "middle");
    }
}

/* Run before the widget's own background, including stock's prompt text. */
void dialog_prepare(widget_t *w, canvas_t *canvas) {
    confirm_prompt(w, canvas);
    toast_paint(w, canvas);
}

/* The track goes under the selection. Its labels go over it. */
int confirm_background(widget_t *w, canvas_t *canvas) {
    int form = w ? confirm_form(w) : FORM_NONE;
    if (form) {
        confirm_track(w, canvas, form);
        confirm_check(w, canvas);
    }
    return form;
}
