/* Games (docs/internals.md#games), iPod: the Games chooser that the Library's Games row and Home's
 * Shortcut open, listing the card games (addon.c addon_games) by name, and the look of the pop-up a
 * card game's own menus get (popup_env, its Q2_POPUP). A card game runs over the whole screen from
 * the chooser (addon_game_start). The chooser's state is in the scratch. */
#include "navigation.h" /* the theme, its scheme and the final-colour rows */

#define POP_ROW 32 /* the title's rows, and a choice's */

/* the panel's chosen row, its row i of POP_ROW */
static unsigned pop_band(const scheme_t *S, int i) {
    return i == 0 && S->sel_top              ? S->sel_top
           : i == POP_ROW - 1 && S->sel_edge ? S->sel_edge
                                             : stops_row(S->sel, i, POP_ROW);
}

/* RRGGBB as the screen shows rgb through ui_ink, in either half */
static unsigned drawn(unsigned rgb) {
    unsigned c = ui_ink(rgba(rgb, 255));
    return (c & 255) << 16 | (c & 0xff00) | (c >> 16 & 255);
}

/* The look of a pop-up (a title, then a hint or two choices) for a card game's own menus, the value
 * of the Q2_POPUP that addon_game_start hands it: "<style> <box> <frame> <title> <text> <pick>
 * <pick_text>", RRGGBB as drawn in either half.
 * The style is minimal (a dot beside the chosen row, capitals), modern (the chosen row on an accent
 * bar) or classic (the panel: box its paper, frame its line, then its title strip's POP_ROW rows
 * and the chosen row's band). */
void popup_env(char *out, unsigned size) {
    const theme_t *T = theme();
    const scheme_t *S = scheme();
    /* The pop-up's own panel needs the scheme's gloss and band: fewer than two stops are none. */
    int own = T->painter[PAINT_CONFIRM] & CONFIRM_CLASSIC_LIGHT && S->bar->n > 1 && S->sel->n > 1,
        band = T->painter[PAINT_SELECTION] != SEL_CARD;
    unsigned paper = ipod_light() ? S->paper : 0, ink = ipod_light() ? S->ink : 0xffffff;
    /* a Custom fill is final, as its text is */
    unsigned fill =
        band && (S->flags & SCHEME_CUSTOM) ? S->tones[0] : drawn(band ? accent_tone(0) : 0xffffff);
    /* the band's stops are read only under own: a scheme without them divides by zero */
    const unsigned *c =
        own ? (const unsigned[6]){ paper,
                                   S->bar_line,
                                   ink,
                                   ink,
                                   pop_band(S, POP_ROW / 2),
                                   sel_text(S) ? sel_text(S) : 0xffffff }
            : (const unsigned[6]){ drawn(band ? 0x1c1c1c : 0),
                                   drawn(band ? 0x3a3a3a : 0x4a4a4a),
                                   drawn(0xffffff),
                                   drawn(band ? 0xaaaaaa : SUDO_MUTED),
                                   fill,
                                   band && sel_text(S)
                                       ? sel_text(S)
                                       : drawn(band ? unflip(0xff) * 0x010101u : 0xffffff) };
    int n = tk_snprintf(out, size, "%s %06x %06x %06x %06x %06x %06x",
                        own    ? "classic"
                        : band ? "modern"
                               : "minimal",
                        c[0], c[1], c[2], c[3], c[4], c[5]);
    for (int i = 0; own && i < 2 * POP_ROW && n > 0 && (unsigned)n + 8 <= size; ++i)
        n += tk_snprintf(out + n, size - n, " %06x",
                         i < POP_ROW ? stops_row(S->bar, i, POP_ROW) : pop_band(S, i - POP_ROW));
}

/* The chooser's state: its timer for Return's leave, and whether its page is open. */
static struct {
    unsigned timer, open;
} g __attribute__((section(".scratch")));

/* Return leaves the chooser for the Library, from the next loop pass (return_key). */
static int leave(const void *unused) {
    g.timer = 0;
    navigator_back();
    return 0;
}

static int keyup(void *ctx, event_t *event) { return return_key(event, &g.timer, leave); }

static int pick_card_game(void *ctx, event_t *event) { /* the card's, over the whole screen */
    addon_game_start((int)(long)ctx);
    return 0;
}

static int closed(void *ctx, event_t *event) {
    stop_timer(&g.timer);
    g.open = 0;
    return 0;
}

/* The Library's Games row and Home's Shortcut at Games: the card games by name, "No games" with
 * none. */
int games_open(void *ctx, event_t *event) {
    if (g.open) return 0;
    widget_t *page = page_open("games_page", closed, keyup);
    if (!page) return 0;
    g.open = 1;
    int h = widget_get_prop_int(page, "h", client_h());
    widget_t *list = widget_factory_create_widget(widget_factory(), "view", page, 0, 0, 375, h);
    int cards = addon_games();
    widget_t *view = page_list_or(page, list, tr("Games"), tr("No games"), cards, 48);
    for (int k = 0; k < cards; ++k) page_row_into(view, k, addon_game_name(k), pick_card_game);
    return 0;
}
