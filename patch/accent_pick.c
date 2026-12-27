/* Appearance's Accent picker and Custom editor. A card theme's own list takes
 * precedence over the built-in order, including names and swatches. */
#include "navigation.h"

#define SWATCH "_accent"

enum { HUE, STRENGTH, HEX, APPLY };
widget_t *accent_editor __attribute__((section(".scratch")));
static struct {
    unsigned input, swatch, rgb, fill, ink;
    int hue, strength, editing, digit, pressed;
} draft __attribute__((section(".scratch")));

static void preview(unsigned rgb) {
    draft.rgb = rgb;
    draft.fill = custom_fill(rgb, &draft.ink);
}

/* Picker and editor share the same input. A retired preset remains the actual
 * scheme until the user replaces it, even though Custom carries its check. */
static void swatch(const theme_t *T) {
    unsigned ink;
    draft.input = accent_input(T);
    draft.swatch = custom_fill(draft.input, &ink);
}

static void refresh(int value) {
    setting_text(SETTING_ACCENT);
    widget_t *view = theme_view;
    for (unsigned i = 0; view && i < widget_count_children(view); ++i) {
        widget_t *row = widget_get_child(view, i);
        int on = widget_get_prop_int(row, SWATCH, 0) == value + 1;
        image_base_set_image(widget_get_child(widget_get_child(row, 0), 0),
                             on ? "select" : "unselect");
    }
    np_fill(0);
    image_manager_unload_all(image_manager());
    widget_invalidate_force(window_manager(), (void *)0);
}

static int accent_pick(void *ctx, event_t *event) {
    int value = (int)(long)ctx, own = card_theme_accents();
    const theme_t *T = theme();
    if (card_theme_sets(SETTING_ACCENT)) return 0;
    if (!own && value == CUSTOM_ACCENT) return display_open((void *)DISPLAY_CUSTOM, event);
    if (value == (own ? card_theme_accent() : accent())) return 0;
    int old = accent();
    if (own                         ? !card_theme_accent_pick(value)
        : accent_choice(old) != old ? !save_accent(T, value, accent_input(T))
                                    : write_int_config(value, "IPOD", T->accent_key)) {
        toast(tr("Could not save setting"));
        return 0;
    }
    if (!own) {
        *T->accent_slot = value;
        swatch(T);
    }
    refresh(value);
    return 0;
}

void accent_rows(widget_t *view) {
    static const unsigned char order[] = { CUSTOM_ACCENT, 0, 1, 2, 3, 4, 5, 12, 13, 9,
                                           MINIMAL_ACCENT };
    const theme_t *T = theme();
    const option_t *o = option_of(T, SETTING_ACCENT);
    int own = card_theme_accents(), on = own ? card_theme_accent() : accent_choice(accent());
    if (!own) swatch(T);
    int n = own ? own : (int)sizeof order + T->n_schemes - ACCENT_N;
    for (int k = 0; k < n; ++k) {
        int v = own ? k : k < (int)sizeof order ? order[k] : k - (int)sizeof order + ACCENT_N;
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
                   : v == CUSTOM_ACCENT     ? draft.swatch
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

/* The fill stays at its previewed contrast even while Centre is down. */
void custom_selection(canvas_t *canvas, const scheme_t *s, rect_t *r, int radius, int pressed) {
    int edge = pressed ? 3 : !!s->sel_edge;
    rect_t inner = { r->x + edge, r->y + edge, r->w - 2 * edge, r->h - 2 * edge };
    if (edge) fill_box(canvas, r, RGBA(s->sel_text), radius);
    fill_box(canvas, &inner, RGBA(s->tones[0]), radius > edge ? radius - edge : 0);
}

/* A turn sets HSV hue in six-degree steps (ten ticks per sector)
 * and saturation in tenths, at full value. Hex keeps its exact value until
 * the next turn of Hue or Strength. */
static unsigned wheel_rgb(int hue, int strength) {
    unsigned rgb = 0;
    for (int i = 0; i < 3; ++i) {
        int k = (hue + 60 - i * 20) % 60;
        int d = clamp_step((k < 30 ? k : 60 - k) - 10, 10, 0);
        rgb = rgb * 256 + 255 - (unsigned)(255 * strength * d + 50) / 100;
    }
    return rgb;
}

static void from_hex(unsigned rgb) {
    int r = rgb >> 16, g = rgb >> 8 & 255, b = rgb & 255;
    int hi = r > g ? r : g, lo = r < g ? r : g;
    if (b > hi) hi = b;
    if (b < lo) lo = b;
    int span = hi - lo;
    if (span) {
        int h = hi == r ? g - b : hi == g ? b - r + 2 * span : r - g + 4 * span;
        draft.hue = ((10 * (h + 6 * span) + span / 2) / span) % 60;
    }
    draft.strength = hi ? (10 * span + hi / 2) / hi : 1;
    if (!draft.strength) draft.strength = 1;
    preview(rgb);
}

static void apply(void) {
    const theme_t *T = theme();
    if (!save_accent(T, CUSTOM_ACCENT, draft.rgb)) {
        toast(tr("Could not save setting"));
        return;
    }
    for (int i = 0; i < THEME_N; ++i)
        if (themes[i].accent_slot == T->accent_slot) custom_cache(&themes[i], draft.rgb);
    *T->accent_slot = CUSTOM_ACCENT;
    draft.input = draft.rgb;
    draft.swatch = draft.fill;
    refresh(CUSTOM_ACCENT);
    navigator_back();
}

/* setting_edit.c delivers a single Centre as dir 0, after its double-press timer. */
void accent_turn(widget_t *win, int dir) {
    int f = field_at(win);
    if (!dir) {
        if (f == APPLY) return apply();
        if (f != HEX || !draft.editing || ++draft.digit == 6) {
            draft.editing = !draft.editing;
            draft.digit = 0;
        }
    } else if (!draft.editing)
        f = clamp_step(f, APPLY, dir);
    else if (f == HEX) {
        int shift = 20 - 4 * draft.digit;
        unsigned next = ((draft.rgb >> shift) + dir) & 15;
        from_hex((draft.rgb & ~(15u << shift)) | next << shift);
    } else {
        if (f == HUE)
            draft.hue = (draft.hue + 60 + dir) % 60;
        else
            draft.strength = 1 + clamp_step(draft.strength - 1, 9, dir);
        preview(wheel_rgb(draft.hue, draft.strength));
    }
    field_set(win, f);
}

#define STEP 56
#define START 119
#define WIDTH 240
static int inset(void) {
    int h = I(accent_editor, W_H);
    return h > 4 * STEP ? (h - 4 * STEP) / 2 : 0;
}

static int touch(void *ctx, event_t *event) {
    if (!accent_editor) return 0;
    int xy[2] = { I(event, EVENT_X), I(event, EVENT_Y) };
    widget_to_local(accent_editor, xy);
    int x = xy[0] - START, y = xy[1] - inset(), f = y / STEP;
    int inside = xy[0] >= 12 && x < WIDTH && y >= 0 && f <= APPLY;
    if (I(event, EVENT_TYPE) != EVT_POINTER_DOWN) {
        int hit =
            draft.pressed && inside && f == APPLY && I(event, EVENT_TYPE) == EVT_POINTER_UP_BEFORE;
        draft.pressed = 0;
        if (hit) apply();
        return 0;
    }
    if (!inside) return 0;
    draft.pressed = f == APPLY;
    if (f == HEX && x >= 0) {
        int digit = x / 40;
        if (field_at(ctx) == HEX && draft.editing && digit == draft.digit) {
            accent_turn(ctx, 1);
            return 0;
        }
        draft.digit = digit;
    } else if (f < HEX && x >= 0) {
        if (f == HUE)
            draft.hue = x / 4;
        else
            draft.strength = 1 + x / 24;
        preview(wheel_rgb(draft.hue, draft.strength));
    } else
        draft.digit = 0;
    draft.editing = f != APPLY;
    field_set(ctx, f);
    return 0;
}

static int gone(void *ctx, event_t *event) {
    if (ctx == accent_editor) accent_editor = 0;
    return 0;
}

void accent_edit(widget_t *win, widget_t *view) {
    accent_editor = view;
    draft.editing = draft.digit = draft.hue = draft.pressed = 0;
    from_hex(draft.input);
    widget_on(view, EVT_DESTROY, gone, view);
    widget_on(view, EVT_POINTER_DOWN, touch, win);
    widget_on(win, EVT_POINTER_UP_BEFORE, touch, win);
    widget_on(win, EVT_POINTER_ABORT, touch, win);
}

static void box(canvas_t *canvas, int x, int y, int w, int h, int r, unsigned rgb) {
    rect_t rect = { x, y, w, h };
    fill_box(canvas, &rect, RGBA(rgb), r);
}

/* Four fixed touch rows. The frame moves with focus, the filled label marks edit
 * mode. The button uses the same final fill and ink as the selected list row. */
void accent_preview(canvas_t *canvas) {
    static const char *const names[] = { N_("Hue"), N_("Strength"), N_("Hex"), N_("Apply") };
    if (!P(canvas, CANVAS_LCD)) return;
    unsigned saved = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR), raw = ui_ink_raw(1);
    int light = ipod_light(), at = field_at(window_of(accent_editor));
    unsigned ink = flat_ink[light], rest = flat_rest[light], paper = flat_page();
    char text[16];
    for (int f = 0; f <= APPLY; ++f) {
        int y = inset() + f * STEP, edit = f == at && draft.editing;
        if (f == at) box(canvas, 9, y + 1, 357, 54, 13, ink);
        box(canvas, 12, y + 4, 351, 48, 10, f == APPLY ? draft.fill : rest);
        if (f == APPLY) {
            int adjusted = draft.fill != draft.rgb;
            caption(canvas, tr(names[f]), 12, y, adjusted ? 188 : 351, STEP, 23, RGBA(draft.ink));
            if (adjusted) {
                tk_snprintf(text, sizeof text, "#%06X", draft.fill);
                caption(canvas, text, 200, y, 150, STEP, 21, RGBA(draft.ink));
            }
            continue;
        }
        if (edit) box(canvas, 16, y + 8, f == HEX ? 80 : 99, 40, 7, ink);
        caption(canvas, tr(names[f]), 16, y, f == HEX ? 80 : 99, STEP, 19,
                RGBA(edit ? paper : ink));
        if (f == HEX) {
            tk_snprintf(text, sizeof text, "%06X", draft.rgb);
            caption(canvas, "#", 100, y, 22, STEP, 20, RGBA(ink));
            for (int i = 0; i < 6; ++i) {
                int x = START + 40 * i, active = edit && draft.digit == i;
                char digit[2] = { text[i], 0 };
                if (active) box(canvas, x + 2, y + 8, 36, 40, 7, ink);
                caption(canvas, digit, x, y, 40, STEP, 24, RGBA(active ? paper : ink));
            }
        } else {
            int n = f == HUE ? 12 : 10, w = WIDTH / n;
            for (int i = 0; i < n; ++i)
                box(canvas, START + i * w + 1, y + 10, w - 2, 20, 4,
                    f == HUE ? wheel_rgb(i * 5, 10) : wheel_rgb(draft.hue, i + 1));
            int tick = f == HUE ? draft.hue * 4 : (draft.strength - 1) * 24 + 10;
            box(canvas, START + tick, y + 33, 4, 12, 2, ink);
        }
    }
    stock_canvas_set_fill_color(canvas, saved);
    ui_ink_raw(raw);
}
