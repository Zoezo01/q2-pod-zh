/* Centre + Return's DSP Panel. The same non-modal dialog as the hold menu,
 * with a wheel stop for each of four buttons, clockwise from EQ. */
#include "navigation.h"

enum { EQ, WIDTH, DYNAMICS, SURROUND, CELLS };
enum { TWO_LINE_TOP = 17, THREE_LINE_TOP = 9, VALUE_OFFSET = 18 };
static const int channels[] = { 0, POD_WIDTH_MODE, POD_DYNAMICS, POD_SURROUND };
/* The touch targets and the painted tiles share a 12 px margin and 8 px row gaps. */
static const rect_t places[] = {
    { 104, 12, 135, 76 }, { 196, 96, 135, 76 }, { 104, 180, 135, 76 }, { 12, 96, 135, 76 }
};
static const rect_t close_button = { 294, 1, 48, 48 }; /* its disc in line with the tiles */
#define IDLE_CLOSE_MS 5000

static struct {
    widget_t *dialog, *caller, *button[CELLS + 1], *value[CELLS], *percent; /* the last closes */
    int at, route, eq, active[CELLS], x, y, held;
    unsigned used, checked, touch;
} panel __attribute__((section(".scratch")));

int sound_panel_page(widget_t *top) { return top && panel.dialog == top; }
/* Stock cannot switch to a window behind an open dialog, even when a settings
 * page covers it. The panel may already be detached and awaiting destruction. */
int sound_panel_close(widget_t *wm) {
    if (!panel.dialog) return 0;
    for (unsigned i = widget_count_children(wm); i; --i)
        if (widget_get_child(wm, i - 1) == panel.dialog)
            return window_manager_close_window_force(wm, panel.dialog);
    return 0;
}
static int front(void) {
    return panel.dialog && panel.dialog == window_manager_get_top_window(window_manager());
}
static rect_t panel_box(void) {
    int h = card_theme_glass() ? 260 : 268;
    return (rect_t){ 16, BAR_ROWS + (client_h() - h) / 2, 343, h };
}

/* A stopped player can be set up before plugging in. Only the headphone effect
 * needs a particular output. */
enum { NORMAL, NO_HEADPHONES, MONO_AUDIO, DSD, OTHER_PLAYER, NO_ROOM };
static int route(int starting_dse) {
    if (media_owner() != OWNER_LOCAL || media_receiving() || airplay_on()) return OTHER_PLAYER;
    int status = mclGetPlayStatus(), mono = !starting_dse && opt_on(0);
    if (status == 2 || status == 3) {
        unsigned at, n;
        void *r = queue_now(&at, &n);
        if (r && dsd_path(P(r, REC_PATH))) return DSD;
        if (!mono && !headset_headphones()) return NO_HEADPHONES;
        if (!mono && room_unavailable()) return NO_ROOM;
    }
    return mono ? MONO_AUDIO : NORMAL;
}

static const char *blocked(int i) {
    if (panel.route == OTHER_PLAYER) return tr("Play music on the Q2");
    if (panel.route == DSD) return tr("DSD bypasses sound effects");
    if (panel.route == MONO_AUDIO && i != EQ) return tr("Turn off Mono Audio");
    if (panel.route == NO_HEADPHONES && i == SURROUND) return tr("Connect headphones");
    return 0;
}

/* Quick Settings' tile, at rest or on, as its flat page paints them. */
static unsigned tile_color(int on) {
    return on ? panel_color(QS_COL_TILE_ON, flat_on())
              : panel_color(QS_COL_TILE, qs_rest[ipod_light()]);
}
/* A label on a tile: what reads on a lit one, else the panel's text, softer when quiet. */
static void ink(widget_t *w, int on, int quiet) {
    unsigned tile = tile_color(on);
    unsigned rgb = on ? flat_over(tile) : panel_color(QS_COL_TEXT, flat_ink[ipod_light()]);
    if (quiet && !on) rgb = mix(rgb, tile, 1, 4);
    text_ink(w, 0xff000000u | rgb, INK_LABEL);
}
static void show(int i, const char *value, int on) {
    /* The room selection still applies to the next supported track. */
    int bypass = blocked(i) != 0 || (i == SURROUND && on && panel.route == NO_ROOM);
    widget_set_text_utf8(panel.value[i], bypass ? tr("Bypassed") : value);
    panel.active[i] = on && !bypass;
    for (unsigned k = 0; k < widget_count_children(panel.button[i]); ++k) {
        widget_t *label = widget_get_child(panel.button[i], k);
        ink(label, panel.active[i], bypass || label != panel.value[i]);
    }
}

static void refresh(void) {
    int room = pod_value(POD_SURROUND), width = pod_value(POD_WIDTH_MODE),
        percent = width_percent(pod_value(POD_WIDTH)), level = pod_value(POD_DYNAMICS);
    int active = surround_active(pod_value(POD_CROSSFEED), room);
    panel.route = route(0);
    panel.eq = g_equalizer_flag;
    show(EQ, panel.eq ? tr("On") : tr("Off"), panel.eq);
    const char *choice = pod_value(POD_ROOM) == ROOM_DIRECT ? tr("On") : room_name();
    show(SURROUND, active ? choice : room ? tr("Paused") : tr("Off"), active);
    int automatic = width == SMART_AUTO;
    show(WIDTH, smart_width_name(width), automatic || (width && percent > 100));
    show(DYNAMICS, dynamics_name(level), level);
    char foot[48], bias[16];
    if (automatic) {
        width_text(bias, sizeof bias);
        tk_snprintf(foot, sizeof foot, tr("Hold · Bias %s"), bias);
    } else
        tk_snprintf(foot, sizeof foot, tr("Hold · %d%%"), percent);
    widget_set_text_utf8(panel.percent, foot);
    widget_invalidate_force(panel.dialog, 0);
}

/* A control here or in a running card app. A covered panel refreshes on foreground. */
void sound_panel_changed(void) {
    if (front()) refresh();
}

/* Button i in the theme's material and under a finger, as Quick Settings' buttons. */
static void cell(canvas_t *canvas, int i, const rect_t *r, int on) {
    widget_t *w = panel.button[i];
    int down = !tk_strcmp(widget_get_prop_str(w, "state_for_style", ""), "pressed");
    unsigned rgb = tile_color(on);
    if (card_theme_glass()) {
        glass_tile(canvas, r, rgb, on, glass_pressure(w, canvas, r, down));
        return;
    }
    if (down) rgb = mix(rgb, 0, 1, 6);
    if (card_theme_raised())
        raised_button(canvas, r, rgb, 13);
    else
        round_fill(canvas, r, rgb, 13);
}

/* What is on is lit, as in Quick Settings. A ring clear of the tile is the wheel's place. */
void sound_panel_paint(widget_t *w, canvas_t *canvas) {
    void *lcd = P(canvas, CANVAS_LCD);
    if (!lcd) return;
    unsigned fill = (unsigned)I(lcd, LCD_FILL_COLOR), stroke = (unsigned)I(lcd, LCD_STROKE_COLOR);
    int light = ipod_light();
    unsigned paper = panel_color(QS_COL_BG, qs_card[light]);
    unsigned text = panel_color(QS_COL_TEXT, flat_ink[light]);
    rect_t card = panel_box();
    if (card_theme_glass())
        glass_panel(w, canvas, &card, 44);
    else {
        if (!flat_dialogs() || !popup_blur(w, canvas, &card, 27))
            round_fill(canvas, &card, paper, 27);
        round_ring(canvas, &card, 27, 0xff000000u | mix(paper, text, 1, 6));
    }
    for (int i = 0; i < CELLS; ++i) {
        rect_t r = places[i];
        r.x += card.x;
        r.y += card.y;
        cell(canvas, i, &r, panel.active[i]);
        if (i != panel.at) continue;
        rect_t ring = { r.x - 4, r.y - 4, r.w + 8, r.h + 8 };
        unsigned raw = ui_ink_raw(1); /* final, as flat_box */
        frame_box(canvas, &ring, RGBA(panel_color(QS_COL_ACCENT, flat_on())), 17);
        ui_ink_raw(raw);
    }
    rect_t close = { card.x + close_button.x + 11, card.y + close_button.y + 11, 26, 26 };
    cell(canvas, CELLS, &close, 0);
    /* Drawn, as each theme's face has a × of its own size. */
    for (int i = -5; i <= 5; ++i)
        for (int side = -1; side <= 1; side += 2) {
            int x = close.x + 12 + side * i, y = close.y + 13 + i;
            scrub_row(canvas, 0xff000000u | text, x, y, 2);
            scrub_row(canvas, 0x40000000u | text, x - 1, y, 4);
        }
    stock_canvas_set_fill_color(canvas, fill);
    stock_canvas_set_stroke_color(canvas, stroke);
}

/* The slider page may already be in use behind the panel: then this says busy. */
static void width_slider(const char *busy) {
    xfade_open((void *)XFADE_WIDTH, 0);
    if (front()) shortcut_notice(panel.dialog, busy);
}

static int has_hold(int i) { return i == EQ || i == WIDTH || i == SURROUND; }
static int hold_ready(void) {
    return usable() && !st.dark && !window_manager_is_animating(window_manager());
}

static void open_held(int i) {
    panel.at = i;
    panel.used = time_now_ms();
    widget_invalidate_force(panel.dialog, 0);
    if (i == EQ)
        peq_presets(panel.dialog);
    else if (i == WIDTH)
        width_slider(tr("Close the open slider first"));
    else
        playback_dse_open();
}

/* Take the release too, so it cannot act on the newly opened page. Dynamics
 * keeps Centre's usual hold for Shut Down. */
int sound_panel_hold(void) {
    if (!front() || !has_hold(panel.at) || pointer_down() || !hold_ready()) return 0;
    st.centre_rim = 1;
    open_held(panel.at);
    return 1;
}

static int hold_touch(void *ctx, event_t *event) {
    panel.touch = 0;
    if (I(event, EVENT_TYPE) == EVT_POINTER_DOWN && front() && hold_ready()) {
        panel.held = (int)(long)ctx;
        panel.touch = (unsigned)time_now_ms() | 1;
        panel.x = st.touch_x;
        panel.y = st.touch_y;
    }
    return 0;
}

/* A finger or a child page suspends dismissal. Returning from an editor
 * starts a fresh five seconds. The idle UI loop also follows output changes. */
void sound_panel_poll(void) {
    if (!front()) return;
    unsigned now = time_now_ms();
    if (pointer_down()) {
        panel.used = now;
        /* Same ten-pixel allowance as a Quick Settings hold. */
        if (panel.touch && (!hold_ready() || (unsigned)(st.touch_x - panel.x + 10) > 20 ||
                            (unsigned)(st.touch_y - panel.y + 10) > 20))
            panel.touch = 0;
        if (panel.touch && now - panel.touch + 1 >= RATE_HOLD_MS) {
            panel.touch = 0;
            unsigned abort_event[12];
            pointer_event_init(abort_event, EVT_POINTER_ABORT, panel.dialog, 0, 0);
            widget_dispatch_event_to_target_recursive(panel.dialog, (event_t *)abort_event);
            open_held(panel.held);
        }
        return;
    }
    panel.touch = 0;
    if (now - panel.used >= IDLE_CLOSE_MS && now - st.last_input >= IDLE_CLOSE_MS &&
        !window_manager_is_animating(window_manager())) {
        panel.used = now;
        window_close(panel.dialog);
        return;
    }
    if (now - panel.checked < 500) return;
    panel.checked = now;
    if (panel.route != route(0) || panel.eq != g_equalizer_flag) refresh();
}

static void activate(int i) {
    widget_t *page = panel.dialog;
    panel.at = i;
    panel.used = time_now_ms();
    int feed = pod_value(POD_CROSSFEED);
    int resume = i == SURROUND && !surround_active(feed, pod_value(POD_SURROUND));
    panel.route = route(resume);
    const char *reason = blocked(i);
    if (reason)
        shortcut_notice(page, reason);
    else if (i == EQ)
        sound_eq_toggle(page);
    else if (!(i == SURROUND && !resume ? room_step(0) : channel_step(channels[i])))
        shortcut_notice(page, tr("Could not save setting"));
    else if (resume && feed)
        shortcut_notice(page, tr("Crossfeed: Paused"));
    else if (i == WIDTH && pod_value(POD_WIDTH_MODE) == SMART_ON &&
             width_percent(pod_value(POD_WIDTH)) <= 100)
        width_slider(tr("Set Stereo Width above 100%"));
    sound_panel_changed();
}

static int tap(void *ctx, event_t *event) {
    if (front()) activate((int)(long)ctx);
    return 0;
}

int sound_panel_key(widget_t *top, unsigned key) {
    if (!sound_panel_page(top) || (key != KEY_CENTER && key != KEY_NEXT && key != KEY_PREV))
        return 0;
    if (pointer_down() || window_manager_is_animating(window_manager())) return 1;
    if (key == KEY_CENTER)
        activate(panel.at);
    else {
        panel.at = (panel.at + (key == KEY_NEXT ? 1 : CELLS - 1)) % CELLS;
        panel.used = time_now_ms();
        widget_invalidate_force(top, 0);
    }
    return 1;
}

static int dismiss(void *ctx, event_t *event) {
    if (I(event, EVENT_TYPE) == EVT_KEY_UP && I(event, EVENT_KEY) != KEY_RETURN) return 0;
    if (sound_panel_page(ctx) && front()) window_close(ctx);
    return STOP;
}

static int closed(void *ctx, event_t *event) {
    if (sound_panel_page(ctx)) {
        panel.dialog = 0;
        /* Report once on the screen behind the panel. Output polling can
         * retry quietly. shortcut_notice checks that the caller still exists. */
        if (!sound_eq_close())
            shortcut_notice(panel.caller, tr("EQ off. Level may still be reduced"));
        panel.caller = 0;
    }
    return 0;
}

static int foreground(void *ctx, event_t *event) {
    if (sound_panel_page(ctx)) {
        panel.touch = 0;
        panel.used = time_now_ms();
        refresh();
    }
    return 0;
}

/* A button whose face the panel paints: stock's square press stays clear. */
static widget_t *button(widget_t *card, int i, const rect_t *r) {
    widget_t *b = panel.button[i] = button_create(card, r->x, r->y, r->w, r->h);
    if (!b) return 0;
    widget_use_style(b, "s_btn_listitem");
    widget_set_prop_int(b, "style:normal:bg_color", 0);
    widget_set_prop_int(b, "style:pressed:bg_color", 0);
    return b;
}
static widget_t *line(widget_t *parent, int y, int h, const char *s, int px, int bold) {
    widget_t *label = text(parent, 4, y, I(parent, W_W) - 8, h);
    widget_set_sensitive(label, 0);
    widget_set_text_utf8(label, s);
    panel_font(label, px, bold);
    return label;
}

void sound_panel_open(widget_t *top) {
    if (panel.dialog) {
        if (sound_panel_page(top)) window_close(top);
        return;
    }
    navigator_to("dialog/sortselect_dialog");
    widget_t *page = window_manager_get_top_window(window_manager());
    if (page == top || !page) return;
    if (tk_strcmp(widget_get_prop_str(page, "name", ""), "sortselect_dialog")) {
        window_close(page);
        return;
    }
    if (!widget_on(page, EVT_DESTROY, closed, page)) {
        window_close(page);
        return;
    }
    widget_off_by_func(page, EVT_KEY_UP, (void *)SORTSELECT_KEYUP, page);
    widget_on(page, EVT_KEY_UP, dismiss, page);
    widget_on(page, EVT_WINDOW_FOREGROUND, foreground, page);
    for (unsigned n = widget_count_children(page); n; --n)
        widget_set_visible(widget_get_child(page, n - 1), 0, 0);
    widget_set_prop_str(page, "highlight", "");
    widget_set_prop_int(page, "style:normal:bg_color", 0x60000000);
    widget_t *outside = image_create(page, 0, 0, 375, 320);
    if (!outside) goto failed;
    widget_set_prop_int(outside, "clickable", 1);
    widget_on(outside, EVT_CLICK, dismiss, page);
    rect_t box = panel_box();
    widget_t *card =
        widget_factory_create_widget(widget_factory(), "view", page, box.x, box.y, box.w, box.h);
    if (!card) goto failed;
    static const char *const titles[] = { N_("EQ"), N_("Smart Width"), N_("Dynamics"), N_("DSE") };
    for (int i = 0; i < CELLS; ++i) {
        widget_t *b = button(card, i, &places[i]);
        if (!b) goto failed;
        widget_on(b, EVT_CLICK, tap, (void *)(long)i);
        int y = i <= WIDTH ? THREE_LINE_TOP : TWO_LINE_TOP;
        line(b, y, 19, tr(titles[i]), 16, 0);
        panel.value[i] = line(b, y + VALUE_OFFSET, 24, "", 20, 1);
        if (i == EQ) line(b, y + 40, 18, tr("Hold for presets"), 14, 0);
        if (i == WIDTH) panel.percent = line(b, y + 40, 18, "", 14, 0);
        if (!has_hold(i)) continue;
        widget_on(b, EVT_POINTER_DOWN, hold_touch, (void *)(long)i);
        widget_on(b, EVT_POINTER_UP_BEFORE, hold_touch, 0);
        widget_on(b, EVT_POINTER_ABORT, hold_touch, 0);
    }
    widget_t *close = button(card, CELLS, &close_button);
    if (!close) goto failed;
    widget_on(close, EVT_CLICK, dismiss, page);
    panel.dialog = page;
    panel.caller = top;
    panel.at = EQ;
    foreground(page, 0);
    return;
failed:
    window_close(page);
}
