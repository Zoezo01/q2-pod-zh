/* The setting editors: the slider pages, and the date, time and sleep timer fields. */
#include "navigation.h"

static struct {
    unsigned edit_press, edit_at; /* a slider or time editor's pending Centre (edit_key) */
} ed __attribute__((section(".scratch")));

/* The slider's value as a part of w px. */
int slider_part(widget_t *s, int w) {
    int min = widget_get_prop_int(s, "min", 0), max = widget_get_prop_int(s, "max", 100);
    return max > min ? w * (widget_get_prop_int(s, "value", 0) - min) / (max - min) : 0;
}
int slider_gone(void *win, event_t *event) {
    if (win == st.slider_win) st.slider_win = st.slider_w = st.slider_sw = (void *)0;
    return 0;
}
/* Crossfade's switch is hidden, so its image change repaints nothing: the tray, for crossfade.c. */
void slider_tray_dirty(widget_t *page) {
    rect_t tray = { 125, 28, 125, 44 };
    if (page && page == st.slider_win) widget_invalidate_force(page, &tray);
}
/* Max Volume's triangle moves past the slider's rect, inside the band. */
static int slider_moved(void *win, event_t *event) {
    rect_t band = { 28, 129, 322, 46 };
    widget_invalidate_force(win, &band);
    return 0;
}
/* The switch's parent is hidden, so it can't be hit: this does it, for stock's or crossfade.c's
 * handler. */
static int slider_switch_hit(void *win, event_t *event) {
    widget_t *sw = widget_lookup(win, "img_bootswitch", 1);
    char click[0x30];
    if (!sw || !widget_get_visible(sw)) return 0;
    stock_dispatch_trampoline(sw, pointer_event_init(click, EVT_CLICK, sw, 0, 0));
    widget_invalidate_force(win, (void *)0); /* stock may have hidden the band's view */
    return 0;
}

/* A page's label: box, face and white, in either half (Light Mode's style hook flips it back). */
void slider_label(widget_t *w, int x, int y, int ww, int h, int px, const char *face) {
    widget_move_resize(w, x, y, ww, h);
    widget_set_prop_str(w, "style:normal:font_name", face);
    widget_set_prop_int(w, "style:normal:font_size", px);
    widget_set_prop_str(w, "style:normal:text_align_h", "center");
    text_ink(w, 0xffffffffu, INK_LABEL);
}
/* The value's label, on the pages that show one, in the face its text has. Shared with crossfade.c.
 */
const char *number_face(widget_t *label, int *px) {
    *px = 32;
    const char *face = theme_face(widget_get_text(label), -1, px);
    return face ? face : "default";
}
void slider_number(widget_t *label) {
    if (!own_pages()) return;
    int px;
    widget_set_visible(label, 1, 0);
    st.number_face = number_face(label, &px);
    if (flat_pages())
        page_label(label, 0, 85, 375, 34, px, st.number_face, 0xffffff);
    else
        slider_label(label, 0, 85, 375, 34, px, st.number_face);
}
/* Stock's window as it loads, before its init. Every look-up it makes by name still finds its
 * widget: edit_key clicks img_dec and img_add, hidden here. */
/* The caption's text, which Classic's painter draws (slider_hint): a copy of our own, so stock
 * setting the widget's text can't move it. */
static void slider_caption(widget_t *c, const char *s) {
    static unsigned text[112] __attribute__((section(".scratch")));
    wide_text(text, sizeof text / sizeof *text, s);
    st.slider_hint = (const __WCHAR_TYPE__ *)text;
    widget_set_text(c, text);
}
/* Crossfade's and Night Shift's Centre stays on the page (crossfade.c): what it does there. */
void slider_centre_hint(widget_t *page, int night) {
    widget_t *c = page && page == st.slider_win ? widget_lookup(page, "caption", 1) : (void *)0;
    if (!c) return;
    slider_caption(c, night ? tr("Press Centre to Change Mode")
                            : tr("Press Centre to Turn On or Off"));
}
void slider_open(widget_t *win) {
    static const char *const sliders[] = { "slider_backlight", "slider_maxvol", "slider_balance",
                                           "slider_bootvol" }, /* [SLIDER_*] */
        *const hide[] = { "img_dec",     "img_add",      "img_left",        "img_right",
                          "img_volleft", "img_volright", "label_backlight", "label_vol" };
    char key[32];
    widget_t *s = (void *)0, *c;
    unsigned kind = 0;
    for (; !s && kind < sizeof sliders / sizeof *sliders; ++kind)
        s = widget_lookup(win, sliders[kind], 1);
    if (!s) return;
    if (card_theme_glass() && flat_pages())
        slider_clear(s); /* glass draws the track between the marks */
    else
        slider_knobless(s);
    if (!own_pages()) return;
    --kind;
    /* the flat look's: its bar wider and taller, the number with L and R over the bar's ends */
    int flat = flat_pages();
    for (unsigned i = 0; i < sizeof hide / sizeof *hide; ++i)
        if ((c = widget_lookup(win, hide[i], 1))) widget_set_visible(c, 0, 0);
    /* the flat look's value over the bar on every page, as stock's; Classic's on Balance alone */
    if (flat && ((c = widget_lookup(win, "label_backlight", 1)) ||
                 (c = widget_lookup(win, "label_vol", 1))))
        slider_number(c);
    int maxvol = kind == SLIDER_MAX;
    widget_move_resize(P(s, W_PARENT), 0, 0, 375, 294);
    if (flat)
        widget_move_resize(s, 33, 115, 309, 70); /* its bar's rows 17..52 of a taller touch */
    else
        widget_move_resize(s, 81, maxvol ? 111 : 117, 204,
                           70); /* its bar's rows 31..38 of a wide touch */
    /* stock's slider fills its knob in this colour, then draws the theme's icon on it, and has no
     * knob with neither (slider_knobless) */
    for (unsigned i = 0; i < INK_BUTTON; ++i)
        widget_set_prop_int(s, style_key(key, ink_state[i], "border_color"), 0);
    st.slider_win = win;
    st.slider_w = s;
    st.slider_kind = (unsigned char)kind;
    st.slider_sw = (void *)0; /* stock's init makes it, after this: slider_paint finds it */
    widget_on(win, EVT_DESTROY, slider_gone, win);
    if (maxvol && !flat) { /* the triangle reaches past the slider's rect */
        widget_on(s, EVT_VALUE_CHANGING, slider_moved, win);
        widget_on(s, EVT_VALUE_CHANGED, slider_moved, win);
    }
    c = flat ? text(win, 16, 196, 343, 22) : text(win, 0, 228, 375, 32);
    widget_set_name(c, "caption");
    slider_caption(c, tr("Press Centre When Finished"));
    /* Stock's grey lets card_theme_muted pick the current glass palette on every paint. */
    unsigned quiet = card_theme_glass() ? 0xaaaaaa : flat_quiet[0];
    if (flat)
        page_label(c, 16, 196, 343, 22, 17, "default", quiet);
    else
        slider_label(c, 0, 228, 375, 32, 31, "classic-light");
    if ((c = widget_lookup(win, "label_balance", 1))) {
        static const short end[2][2] = { { 50, 306 }, { 37, 318 } }; /* [flat]: L's x, R's */
        slider_number(c);
        for (int k = 0; k < 2; ++k) {
            int x = end[flat][k], y = flat ? 89 : 139;
            c = text(win, x, y, 20, 26);
            widget_set_text_utf8(c, k ? "R" : "L");
            if (flat)
                page_label(c, x, y, 20, 26, 21, flat_face(), quiet);
            else
                slider_label(c, x, y, 20, 26, 24, "classic-light");
        }
    }
    if (kind != SLIDER_BOOT) return;
    /* the toolbar stays for img_bootswitch (tools/ipod.py TOOLBAR_SWITCHES); the bar has the title
     */
    if ((c = widget_lookup(win, "view_navbar", 1))) {
        widget_set_visible(c, 0, 0);
        widget_set_enable(c, 0);
    }
    c = image_create(win, 125, 28, 125, 44);
    widget_set_name(c, "switch_hit");
    widget_set_prop_str(c, "clickable", "true");
    glass_hit(win, c);
    widget_on(c, EVT_CLICK, slider_switch_hit, win);
}
/* The Off and On tray on its shadow, the recessed track, the lit cell in the scheme's selection. */
void slider_switch(widget_t *w, canvas_t *canvas, widget_t *sw) {
    rect_t tray = { 125, 28, 125, 44 }, track = { 138, 37, 100, 26 };
    rect_t left = { 138, 37, 50, 26 }, right = { 188, 37, 50, 26 };
    const char *image = widget_get_prop_str(sw, "image", "");
    /* stock's two names, switch_on and switch_off, first differ at [8] */
    const rect_t *cell = image[0] && image[8] == 'n' ? &right : &left;
    unsigned white = RGBA(flip_if(ipod_light(), 0xffffff));
    paint_art(w, canvas, "classic_light_tray_shadow", 117, 22);
    paint_round_rows(canvas, &tray, &confirm_tray, 9);
    paint_round_rows(canvas, &track, &confirm_well, 6);
    paint_art(w, canvas, "classic_light_track_inset", 138, 37);
    paint_round_rows(canvas, cell, scheme()->sel, 6);
    paint_art(w, canvas, "classic_light_lit_edge", cell->x - 1, 36);
    caption(canvas, tr("Off"), left.x, left.y, left.w, left.h, 21, white);
    caption(canvas, tr("On"), right.x, right.y, right.w, right.h, 21, white);
}

/* Stock's setting editors, which have no list. Brightness, maximum and startup volume and balance
 * step with the wheel through their own +/- (limits and saving stay stock's), and Centre goes back.
 * Quick Settings' brightness slider has no +/-: its value is set, firing stock's change callback.
 * Set date and time and the sleep timer's Custom edit one text_selector at a time. The wheel
 * turns it and Centre moves on. A double Centre turns the screen off. */
int slider_page(widget_t *top) {
    const char *name = top ? widget_get_prop_str(top, "name", "") : "";
    return !tk_strcmp(name, "backlight_page") || !tk_strcmp(name, "maxvol_page") ||
           !tk_strcmp(name, "bootvol_page") || !tk_strcmp(name, "balance_page");
}

int fields(widget_t *top) {
    if (accent_editor && top == window_of(accent_editor))
        return 3; /* Hue, Strength, Hex, then Apply */
    const char *name = top ? widget_get_prop_str(top, "name", "") : "";
    if (!tk_strcmp(name, "sleepshutdown_page")) {
        widget_t *v = widget_lookup(top, "view_sleep", 1);
        return v && !widget_get_visible(v) ? 0 : 2;
    }
    return !tk_strcmp(name, "manualtime_page") ? 5 + (time_form(top) && !g_time24h_flag) : 0;
}

widget_t *field_widget(widget_t *top, int f) {
    static const char *const names[] = { "tselector_year", "tselector_month", "tselector_day",
                                         "tselector_hour", "tselector_min",   "btn_enter" };
    int n = fields(top);
    if (n == 3) return 0;                   /* drawn together by accent_preview */
    if (n == 6 && f == 5) return (void *)0; /* AM/PM */
    /* NOLINTNEXTLINE(clang-analyzer-security.ArrayBound): f is 0..n (field_at, time_rows) */
    return n ? widget_lookup(top, names[f == n ? 5 : n == 2 ? f + 3 : f], 1) : (void *)0;
}

/* The field the wheel edits. */
int field_at(widget_t *top) {
    int n = fields(top), f = clamp_step(widget_get_prop_int(top, "_edit_field", 0), n, 0);
    widget_t *slide = n >= 5 && f < n ? widget_lookup(top, "slide_view", 1) : (void *)0;
    return slide ? field_on_page(f, widget_get_prop_int(slide, "value", 0) == 1) : f;
}

void field_set(widget_t *top, int f) {
    prop(top, "_edit_field", f);
    int n = fields(top);
    widget_t *slide = n >= 5 && f < n ? widget_lookup(top, "slide_view", 1) : (void *)0;
    if (slide) widget_set_prop_int(slide, "value", f >= 3);
    widget_invalidate_force(top, (void *)0);
}

/* The side keys move between the fields and OK, where there's one: Next on, Previous back, stopping
 * at the ends. */
int field_key(widget_t *top, unsigned key) {
    int n = fields(top);
    if (n == 2 && key == KEY_RETURN) stop_timer(&ed.edit_press); /* cancel Custom */
    if (!n || n == 3 || (key != KEY_FWD_BTN && key != KEY_BACK_BTN)) return 0;
    /* A pending Centre would step (or start the timer) on the new field. */
    stop_timer(&ed.edit_press);
    field_set(top, clamp_step(field_at(top), n - (n == 2 || time_form(top)),
                              key == KEY_FWD_BTN ? 1 : -1));
    return 1;
}

static int edit_single(const void *info) {
    ed.edit_press = 0;
    widget_t *wm = window_manager(), *top = window_manager_get_top_window(wm);
    if (!usable() || window_manager_is_animating(wm) || pointer_down()) return 0;
    *(volatile unsigned char *)KEY_LOCKOUT = 0; /* stock's wheel lockout after the centre key */
    int n = fields(top), f = field_at(top);
    if (n == 3)
        accent_turn(top, 0);
    else if (!n) {
        if (slider_page(top)) navigator_back();
    } else if (f < n - (n == 2 || time_form(top)))
        field_set(top, f + 1);
    else {
        widget_t *ok = field_widget(top, n);
        char click[0x30];
        if (ok) time_click(ok, pointer_event_init(click, EVT_CLICK, ok, 0, 0));
    }
    return 0;
}

int edit_key(widget_t *top, unsigned key) {
    int qs = top && !tk_strcmp(widget_get_prop_str(top, "name", ""), "statusbar_dialog");
    int n = fields(top);
    if (!qs && !n && !slider_page(top)) return 0;
    if (key == KEY_CENTER) {
        if (qs) return 0;
        int press = center_press(&ed.edit_press, &ed.edit_at, edit_single, 0);
        if (!press)
            press = center_press(&ed.edit_press, &ed.edit_at, edit_single,
                                 0); /* after an overdue one */
        if (press == 2) screen_off();
        return 1;
    }
    if (key != KEY_PREV && key != KEY_NEXT) return 0;
    /* sliding open or shut (quick_stuck's states, or its slide timer): the wheel waits for it */
    if (qs && ((unsigned)(I(g_dropdown_menu_state, 0) - 1) < 2 ||
               widget_get_prop_int(top, "timer_idex", -1) != -1))
        return 1;
    if (qs && quick_volume()) return 0; /* stock's wheel volume */
    widget_t *wm = window_manager();
    if (window_manager_is_animating(wm) || pointer_down()) return 1;
    int dir = key == KEY_NEXT ? 1 : -1;
    if (qs) {
        widget_t *slider = widget_lookup(top, "slider_backlight", 1);
        if (!slider || !widget_get_visible(slider)) return 1;
        int value = widget_get_prop_int(slider, "value", 0);
        int min = widget_get_prop_int(slider, "min", 0),
            max = widget_get_prop_int(slider, "max", 100);
        int next = min + clamp_step(value - min, max - min, dir);
        if (next != value) widget_set_prop_int(slider, "value", next);
    } else if (n == 3) {
        accent_turn(top, dir);
    } else if (!n) {
        widget_t *button = widget_lookup(top, dir > 0 ? "img_add" : "img_dec", 1);
        char click[0x30];
        if (button && widget_get_prop_bool(button, "enable", 1))
            stock_dispatch_trampoline(button, pointer_event_init(click, EVT_CLICK, button, 0, 0));
    } else {
        int f = field_at(top);
        widget_t *sel = field_widget(top, f);
        unsigned options = f < n && sel ? text_selector_count_options(sel) : 0;
        if (time_form(top))
            time_wheel(top, f, dir);
        else if (f == n)
            field_set(top, dir > 0 ? 0 : n - 1);
        else if (options && options <= 0x7fffffff) {
            int index = I(sel, SELECTOR_INDEX), next = clamp_step(index, (int)options - 1, dir);
            if (next != index) text_selector_set_selected_index(sel, (unsigned)next);
            field_set(top, f);
        }
    }
    return 1;
}
