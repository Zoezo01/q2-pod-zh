/* The App Store's look (docs/internals.md#q2-shelf): its Apps, Games and Themes tabs over the list
 * (Era's page has two), and at each row's end its state, a word, drawn flat in every theme (no
 * gloss). Classic and Modern have a switch of a part a tab, the open one in the selected row's
 * colour, Classic's on a strip under its bar and Modern's in the page's title row; Minimal names
 * the tabs in its title row, the open one by a dot. A tab with rows that can be updated has a badge
 * with their count, red, or on the open part in its text colour (Minimal has none). netupdate.c
 * builds the page and keeps its state; this file draws it, in ringnav_paint after stock
 * (store_paint), and takes the tabs' taps. */
#include "card_paths.h"
#include "navigation.h" /* st: the selected row; theme(), scheme() */

#define STRIP_H 44 /* Classic's strip, its bar holding the title */
#define ICON_GAP 12
/* The state's room at a row's end: the row's labels end 8 px before it. */
#define STATE_X (375 - 16 - 84)
#define SEG_X 14 /* the switch's box, SEG_H high, centred in the strip */
#define SEG_H 30
#define RIM 0x717171 /* Classic's rims: #8E8E8E on its paper, Light Mode's flip */
#define BADGE 0xe0261b
#define DISC_W(n) ((n) > 9 ? 22 : 16) /* a count's disc: two digits wider */
#define GAMES_X                                                                                    \
    120 /* Minimal's Games name, Apps' from 36: its second name, or past a longer first */
#define NAME_GAP 34  /* Minimal: from a first name past GAMES_X to the second, its dot and room */
#define NAMES_GAP 24 /* Minimal's three names: from one's end to the next, its dot and room */

/* The open page with tabs (the App Store, Era), its names (tab_n, 2 or 3), the open one and its
 * pick. ponytail: one such page at a time; a strip per page if one ever opens over another. */
static widget_t *tabs_page __attribute__((section(".scratch")));
static const char *const *tab_names __attribute__((section(".scratch")));
static int tab_n __attribute__((section(".scratch")));
static int tab_at __attribute__((section(".scratch")));
static void (*tab_pick)(int) __attribute__((section(".scratch")));
static unsigned tab_timer __attribute__((section(".scratch")));
static int tab_want __attribute__((section(".scratch")));
static int tab_x[3]
    __attribute__((section(".scratch"))); /* where a tap picks each tab, as painted */
static const char *const badges[3] = { "_b0", "_b1", "_b2" }; /* each tab's count, the strip's */

static int strip_h(void) { return theme()->page_title_h ? theme()->page_title_h : STRIP_H; }

/* A size given for stock's face, in the theme's: Classic's draws 0.70 of its px where stock's
 * draws 0.86 (AWTK scales a face by its ascent to descent, not its em), so its rows are 27 px to
 * the others' 20 and a size takes the same step. At the plain px its words were unreadably small.
 */
static unsigned face_px(unsigned px) {
    return theme()->font[ROLE_TITLE] == FONT_CLASSIC_LIGHT ? (px * 27 + 10) / 20 : px;
}

static int tab_go(const void *unused) {
    tab_timer = 0;
    if (tab_pick) tab_pick(tab_want);
    return 0;
}

/* A tap on the strip picks the tab under it (Minimal's names, else the switch's parts, as the strip
 * was painted) from a timer: the new rows replace the strip, never inside its own event. */
static int tab_touch(void *ctx, event_t *event) {
    int xy[2] = { I(event, EVENT_X), I(event, EVENT_Y) };
    widget_to_local(ctx, xy);
    for (tab_want = 0; tab_want + 1 < tab_n && tab_want + 1 < (int)(sizeof tab_x / sizeof *tab_x) &&
                       xy[0] >= tab_x[tab_want + 1];
         ++tab_want) {}
    rearm(&tab_timer, tab_go, 0);
    return 0;
}

/* The tabs over view, page_list's on page (or none: the page closed), names' n (2 or 3), pick
 * taking a tap's or Previous and Next's tab; the strip, its tab and badges set by store_tabs_set.
 * With a title row (Minimal, Modern) the tabs take its place and its
 * label hides; under Classic, whose bar holds the title, the list moves down under the strip. */
widget_t *store_tabs(widget_t *page, widget_t *view, const char *const *names, int n,
                     void (*pick)(int)) {
    tabs_page = page, tab_names = names, tab_n = n, tab_pick = pick;
    if (!page) return 0;
    int h = strip_h();
    if (theme()->page_title_h) {
        widget_set_visible(widget_get_child(page, 0), 0, 0); /* page_title's label, the first */
    } else {
        widget_t *list = P(view, W_PARENT);
        int y = I(list, W_Y) + h, room = widget_get_prop_int(page, "h", client_h()) - y,
            rows = I(list, W_H) < room ? I(list, W_H) : room;
        widget_move_resize(list, 0, y, 375, rows);
        widget_move_resize(view, 0, 0, 375, rows);
    }
    widget_t *strip = widget_factory_create_widget(widget_factory(), "view", page, 0, 0, 375, h);
    widget_set_prop_int(strip, "_tab", 0);
    widget_on(strip, EVT_POINTER_DOWN, tab_touch, strip);
    return strip;
}

/* ringnav, before stock's song skip: on a page with tabs, Previous opens the tab before the open
 * one and Next the one after, none past either end. ponytail: a toast on top (msginfo_dialog,
 * 0x49b948) stops them for its time, as for field_key; looking past it (smart_wifi.c page_in_use)
 * would lift that. */
int store_tabs_key(widget_t *top, unsigned key) {
    if (!tabs_page || top != tabs_page || (key != KEY_BACK_BTN && key != KEY_FWD_BTN)) return 0;
    int to = key == KEY_FWD_BTN ? tab_at + 1 : tab_at - 1;
    if (to >= 0 && to < tab_n) tab_pick(to); /* set with tabs_page */
    return 1;
}

/* The open tab (the App Store's 0 Apps, 1 Games, 2 Themes) and each tab's updates (tab_n of them),
 * for the strip's next paint. */
void store_tabs_set(widget_t *strip, int tab, const int *updates) {
    tab_at = tab;
    if (!strip) return;
    widget_set_prop_int(strip, "_tab", tab);
    for (int i = 0; i < tab_n; ++i) widget_set_prop_int(strip, badges[i], updates[i]);
    widget_invalidate_force(strip, 0);
}

/* An app's row (page_row_detail's item) and its state for the row's end: 0 Install, 1 Update,
 * 2 Installed, -1 none (its second line says what is happening, and runs to the row's end). Its
 * name stays clear of the state's word. */
void store_state(widget_t *item, int state) {
    if (widget_get_prop_int(item, "_state", -2) == state) return; /* -2: none yet */
    const theme_t *T = theme(); /* page_row_detail's boxes for a row with a detail */
    int x = T->page_x + (widget_get_prop_int(item, "_icon", -1) >= 0 ? STORE_ICON + ICON_GAP : 0),
        w = STATE_X - 8 - x;
    widget_move_resize(widget_get_child(item, 0), x, T->page_cap_y, w, T->page_cap_h);
    widget_move_resize(widget_get_child(item, 1), x, T->page_det_y, state < 0 ? 375 - 16 - x : w,
                       T->page_det_h);
    widget_set_prop_int(item, "_state", state);
    widget_invalidate_force(item, 0);
}

/* The selected row's look, as paint_selection and ringnav_style_color (st.sel_accent) give it: its
 * colour, flat (Classic's band its middle stop, Modern's bar its tone), and in *ink its labels':
 * sel_text (else white) on a band or a coloured bar or card, near-black on Minimal's
 * light card, else white. *raw: both final (a card theme's stated select too, as paint_selection
 * has it), else in the dark half's terms, which Light Mode flips.
 */
static unsigned row_look(unsigned *ink, int *raw) {
    const scheme_t *S = scheme();
    int stops = theme()->painter[PAINT_SELECTION] == SEL_STOPS, card = S->flags & SCHEME_CARD;
    *raw = stops || S->flags & SCHEME_SEL || (!neutral(S->tones[0]) && !card);
    *ink = *raw ? sel_text(S) ? sel_text(S) : 0xffffff : card ? 0x171717 : 0xffffff;
    return stops ? S->sel->rgb[S->sel->n / 2] : card ? S->fill : S->tones[0];
}

/* A tab's count, ending at right: its part's far end, as beside the name it ran into "Games". On
 * the open part it is that part's colours turned round. */
static void badge(canvas_t *canvas, int right, int cy, int n, int open) {
    char d[12];
    snprintf(d, sizeof d, "%d", n);
    int w = DISC_W(n), raw = 1;
    unsigned ink = 0xffffff, fill = BADGE;
    if (open) ink = row_look(&fill, &raw); /* the digits in the row's colour, on its ink */
    rect_t r = { right - w, cy - 8, w, 16 };
    ui_ink_raw(raw);
    fill_box(canvas, &r, rgba(fill, 255), 8);
    caption(canvas, d, r.x, r.y, r.w, r.h, face_px(11), rgba(ink, 255));
    ui_ink_raw(0);
}

enum { LEFT, MID, RIGHT }; /* text_at's align */
/* s (UTF-8, its first 40 characters) in the theme's face at px, h rows from 0: from x, centred on
 * it or ending at it. A theme with capitals on Home (Minimal) takes them here too, SUDO_TRACK
 * apart. Returns its width.
 * ponytail: capitals of a to z alone; a translation's other letters stay as written.
 */
static int text_at(canvas_t *canvas, const char *s, int x, int h, unsigned px, unsigned color,
                   int align) {
    unsigned wide[41], n = wide_text(wide, 41, s);
    int cw[40], w = 0, caps = theme()->caps_home, fpx = (int)px;
    for (unsigned k = 0; caps && k < n; ++k)
        if (wide[k] >= 'a' && wide[k] <= 'z') wide[k] -= 32;
    if (!n) return 0;
    unsigned step = caps ? 1 : n; /* capitals a letter at a time, to space them */
    int track = caps ? SUDO_TRACK : 0;
    canvas_set_font(canvas, theme_face(wide, (int)n, &fpx), (unsigned)fpx);
    for (unsigned k = 0; k < n; k += step)
        w += cw[k] = (int)(canvas_measure_text(canvas, &wide[k], step) + 0.5f) + track;
    w -= track;
    x -= w * align / 2;
    for (unsigned k = 0; k < n; x += cw[k], k += step) {
        int r[4] = { x - 1, 0, cw[k] - track + 2, h };
        draw_centred(canvas, &wide[k], step, r, px, color);
    }
    return w;
}

static void paint_strip(widget_t *w, canvas_t *canvas) {
    const theme_t *T = theme();
    int h = I(w, W_H), tab = widget_get_prop_int(w, "_tab", 0), n[3] = { 0 };
    for (int i = 0; i < tab_n; ++i) n[i] = widget_get_prop_int(w, badges[i], 0);
    canvas_set_fill_color(canvas, rgba(0, 255)); /* the paper */
    canvas_fill_rect(canvas, 0, 0, 375, h);
    if (T->painter[PAINT_SELECTION] == SEL_CARD) { /* Minimal: the names, the open one dotted */
        int x = 36;
        for (int i = 0; i < tab_n; ++i) {
            tab_x[i] = x - 20;
            if (i == tab) {
                rect_t dot = { x - 14, h / 2 - 2, 5, 5 };
                fill_box(canvas, &dot, rgba(0xffffff, 255), 3);
            }
            /* on a card theme's page another name is quiet as the switch's below */
            unsigned quiet = i != tab && st.card_page ? card_theme_quiet() : 0;
            ui_ink_raw(quiet != 0);
            int tw = text_at(canvas, tr(tab_names[i]), x, h, 17,
                             rgba(i == tab       ? 0xffffff
                                  : quiet        ? quiet & 0xffffff
                                  : st.card_page ? SUDO_MUTED
                                                 : 0x5c5c5c,
                                  255),
                             LEFT);
            ui_ink_raw(0);
            int next = x + tw + (tab_n > 2 ? NAMES_GAP : NAME_GAP);
            x = tab_n > 2 || next > GAMES_X ? next : GAMES_X;
        }
        return;
    }
    /* Classic and Modern: the switch, its open part the selected row's colour; Classic's rim grey
     * under a hairline, Modern's the row's colour */
    int classic = T->painter[PAINT_SELECTION] == SEL_STOPS, y = (h - SEG_H) / 2,
        seg = (375 - 2 * SEG_X) / tab_n, last = tab == tab_n - 1, raw;
    unsigned ink, band = row_look(&ink, &raw), quiet = card_theme_quiet();
    rect_t box = { SEG_X, y, 375 - 2 * SEG_X, SEG_H },
           in = { SEG_X + 1, y + 1, box.w - 2, SEG_H - 2 },
           open = { tab ? SEG_X + seg * tab : SEG_X + 1, y + 1, 0, SEG_H - 2 };
    open.w = (last ? SEG_X + box.w - 1 : SEG_X + seg * (tab + 1)) - open.x;
    if (classic) {
        canvas_set_fill_color(canvas, rgba(0x2f2f2f, 255));
        canvas_fill_rect(canvas, 0, h - 1, 375, 1);
    }
    ui_ink_raw(!classic && raw);
    fill_box(canvas, &box, rgba(classic ? RIM : band, 255), 7);
    ui_ink_raw(0);
    fill_box(canvas, &in, rgba(0, 255), 6);
    ui_ink_raw(raw);
    fill_box(canvas, &open, rgba(band, 255), 6);
    canvas_set_fill_color(canvas, rgba(band, 255)); /* fill_box's vgcanvas leaves it as it was */
    if (tab) canvas_fill_rect(canvas, open.x, open.y, 8, open.h); /* square inside */
    if (!last) canvas_fill_rect(canvas, open.x + open.w - 8, open.y, 8, open.h);
    ui_ink_raw(0);
    /* on a card theme's page another name is quiet: its muted, as a row's detail, or paint_row's */
    for (int i = 0; i < tab_n; ++i) {
        int other = i != tab && st.card_page;
        unsigned c = i == tab  ? ink
                     : classic ? 0xffffff
                     : other   ? quiet ? quiet & 0xffffff : SUDO_MUTED
                               : band;
        tab_x[i] = SEG_X + seg * i + 1;
        ui_ink_raw(other ? quiet != 0 : (i == tab || !classic) && raw);
        /* with a count, centred in the part left of its disc */
        caption(canvas, tr(tab_names[i]), SEG_X + seg * i, y, n[i] ? seg - 10 - DISC_W(n[i]) : seg,
                SEG_H, face_px(classic ? 17 : 16), rgba(c, 255));
        ui_ink_raw(0);
        if (n[i]) badge(canvas, SEG_X + seg * (i + 1) - 10, y + SEG_H / 2, n[i], i == tab);
    }
}

/* The card's sheet (netupdate.c icons_fetch), eight icons across. The repo's line in its list picks
 * the square, with square zero for unlisted artwork, and a row has no _icon while the card has no
 * sheet. Load by path to keep the site's colours in every theme. */
static void paint_icon(widget_t *w, canvas_t *canvas, int h) {
    int i = widget_get_prop_int(w, "_icon", -1);
    unsigned bitmap[64];
    if (i < 0 || widget_load_image(w, "file://" STORE_ART ".png", bitmap) ||
        bitmap[0] != STORE_COLS * STORE_ICON || (unsigned)i / STORE_COLS >= bitmap[1] / STORE_ICON)
        return;
    rect_t src = { i % STORE_COLS * STORE_ICON, i / STORE_COLS * STORE_ICON, STORE_ICON,
                   STORE_ICON },
           dst = { page_x(), (h - STORE_ICON) / 2, STORE_ICON, STORE_ICON };
    canvas_draw_image(canvas, bitmap, &src, &dst);
}

/* An app's row: its state, a word at the row's end, after stock drew its labels. Update is in the
 * accent (Minimal: white) and the others muted; on the selected row, the row's ink (row_look). The
 * accent goes through Light Mode's flip, which keeps a colour and turns a neutral accent dark. */
static void paint_row(widget_t *w, canvas_t *canvas, int state) {
    static const char *const words[3] = { N_("INSTALL"), N_("UPDATE"), N_("INSTALLED") };
    int h = I(w, W_H), card = theme()->painter[PAINT_SELECTION] == SEL_CARD,
        lit = st.sel_w == P(w, W_PARENT) && st.sel_row == I(w, W_Y) / h, raw = 0;
    unsigned ink = state != 1 ? SUDO_MUTED : card ? 0xffffff : accent_tone(0);
    if (lit) row_look(&ink, &raw);
    if (raw) ui_ink_raw(1);
    text_at(canvas, tr(words[state]), card ? 375 - 16 : 375 - 20, h, face_px(12), rgba(ink, 255),
            RIGHT);
    if (raw) ui_ink_raw(0);
}

/* ringnav_paint, every widget after stock painted it: the App Store's strip and its apps' rows. */
void store_paint(widget_t *w, canvas_t *canvas) {
    if (!tabs_page || !P(canvas, CANVAS_LCD)) return;
    int h = I(w, W_H);
    if (h != strip_h() && h != page_h(64)) return; /* no prop lookups for other widgets */
    unsigned fill = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR);
    int state = widget_get_prop_int(w, "_state", -2);
    if (state != -2) {
        paint_icon(w, canvas, h);
        if (state >= 0) paint_row(w, canvas, state);
    } else if (widget_get_prop_int(w, "_tab", -1) >= 0)
        paint_strip(w, canvas);
    stock_canvas_set_fill_color(canvas, fill);
}
