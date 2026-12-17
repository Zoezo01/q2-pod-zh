/* Appearance's Accent picker: the theme's schemes, or a card theme's own accents where it lists
 * any (card_theme.c). The checked row follows the live choice until Return. */
#include "navigation.h"

#define SWATCH "_accent"

static int accent_pick(void *ctx, event_t *event) {
    int value = (int)(long)ctx, own = card_theme_accents();
    const theme_t *T = theme();
    if (card_theme_sets(SETTING_ACCENT) || value == (own ? card_theme_accent() : accent()))
        return 0;
    if (own)
        card_theme_accent_pick(value);
    else
        write_int_config(*T->accent_slot = value, "IPOD", T->accent_key);
    setting_text(SETTING_ACCENT);
    widget_t *win = window_manager_get_top_window(window_manager());
    widget_t *view = win ? widget_lookup(win, "scroll_view_display", 1) : 0;
    for (unsigned i = 0; view && view == theme_view && i < widget_count_children(view); ++i) {
        widget_t *row = widget_get_child(view, i);
        int on = widget_get_prop_int(row, SWATCH, 0) == value + 1;
        image_base_set_image(widget_get_child(widget_get_child(row, 0), 0),
                             on ? "select" : "unselect");
    }
    np_fill(0);
    image_manager_unload_all(image_manager());
    widget_invalidate_force(window_manager(), (void *)0);
    return 0;
}

void accent_rows(widget_t *view) {
    /* The shared colours, then Classic Blue or Ivory, then any extra schemes. */
    static const unsigned char order[] = { 0, 1, 2, 3, 4, 5, 6, 8, 10, 11, 9, MINIMAL_ACCENT };
    _Static_assert(sizeof order == ACCENT_N, "one per ACCENTS row");
    const theme_t *T = theme();
    const option_t *o = option_of(T, SETTING_ACCENT);
    int own = card_theme_accents(), on = own ? card_theme_accent() : accent();
    for (int k = 0; k < (own ? own : T->n_schemes); ++k) {
        int v = own || k >= ACCENT_N ? k : order[k];
        if (!own && o && o->values && !(o->values >> v & 1)) continue;
        const char *name = own ? card_theme_accent_name(v) : T->schemes[v].label;
        widget_t *label = list_row_core(view, v == on ? "select" : "unselect", accent_pick,
                                        (void *)(long)v, 215, 0);
        widget_set_text_utf8(label, own    ? name /* the theme's words, as it wrote them */
                                    : name ? tr(name)
                                           : after_colon(tr(accent_names[v])));
        prop(P(P(label, W_PARENT), W_PARENT), SWATCH, v + 1);
    }
}

/* On sets without leading icons the check is on the right, just past the swatch. */
void accent_paint(widget_t *row, canvas_t *canvas) {
    int v = widget_get_prop_int(row, SWATCH, 0) - 1, own = card_theme_accents();
    if (v < 0 || v >= (own ? own : theme()->n_schemes) || !P(canvas, CANVAS_LCD)) return;
    const theme_t *T = theme();
    const scheme_t *s = &(ipod_light() ? T->light : T->schemes)[own ? 0 : v];
    unsigned rgb = own                      ? card_theme_accent_rgb(v)
                   : s->sel && s->sel->n    ? s->sel->rgb[s->sel->n / 2]
                   : s->flags & SCHEME_CARD ? s->fill
                                            : s->tones[0];
    int x = I(row, W_W) - (geom_val(V_SET_ICON) ? 34 : 86), y = I(row, W_H) / 2;
    rect_t edge = { x - 12, y - 12, 24, 24 }, ring = { x - 11, y - 11, 22, 22 },
           dot = { x - 9, y - 9, 18, 18 };
    unsigned raw = ui_ink_raw(1);
    if (ipod_light()) fill_box(canvas, &edge, RGBA(0xbcbcbc), 12);
    fill_box(canvas, &ring, RGBA(0xffffff), 11);
    fill_box(canvas, &dot, RGBA(rgb), 9);
    ui_ink_raw(raw);
}
