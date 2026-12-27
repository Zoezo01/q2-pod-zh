/* Centre + Return's DSP Panel. The same non-modal dialog as the hold menu,
 * with a wheel stop for each of four buttons, clockwise from EQ. */
#include "navigation.h"

enum { EQ, WIDTH, DYNAMICS, SURROUND, CELLS };
static const int channels[] = { 0, POD_WIDTH_MODE, POD_DYNAMICS, POD_SURROUND };
/* The touch targets and the painted tiles share a 12 px margin and 8 px row gaps. */
static const rect_t places[] = {
    { 104, 12, 135, 76 }, { 196, 96, 135, 76 }, { 104, 180, 135, 76 }, { 12, 96, 135, 76 }
};
static const rect_t close_button = { 282, 9, 48, 48 };
#define IDLE_CLOSE_MS 5000

static struct {
    widget_t *dialog, *caller, *value[CELLS], *percent;
    int at, route, eq, active[CELLS], x, y, held;
    unsigned used, checked, touch;
} panel __attribute__((section(".scratch")));

int sound_panel_page(widget_t *top) { return top && panel.dialog == top; }
static int front(void) {
    return panel.dialog && panel.dialog == window_manager_get_top_window(window_manager());
}
static rect_t panel_box(void) {
    int h = 268;
    return (rect_t){ 16, BAR_ROWS + (client_h() - h) / 2, 343, h };
}

/* A stopped player can be set up before plugging in. Only the headphone effect
 * needs a particular output. */
enum { NORMAL, NO_HEADPHONES, MONO_AUDIO, DSD, OTHER_PLAYER };
static int route(void) {
    if (media_owner() != OWNER_LOCAL || media_receiving() || airplay_on()) return OTHER_PLAYER;
    int status = mclGetPlayStatus(), mono = opt_on(0);
    if (status == 2 || status == 3) {
        unsigned at, n;
        void *r = queue_now(&at, &n);
        if (r && dsd_path(P(r, REC_PATH))) return DSD;
        if (!mono && !headset_headphones()) return NO_HEADPHONES;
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

/* Quick Settings' text and card colours, including the card theme's overrides. */
static void ink(widget_t *w, int quiet) {
    int light = ipod_light();
    unsigned rgb = panel_color(QS_COL_TEXT, quiet ? flat_quiet[light] : flat_ink[light]);
    text_ink(w, 0xff000000u | rgb, INK_LABEL);
}
static void show(int i, const char *value, int on) {
    int bypass = blocked(i) != 0;
    widget_set_text_utf8(panel.value[i], bypass ? tr("Bypassed") : value);
    panel.active[i] = on && !bypass;
    ink(panel.value[i], bypass);
}

static void refresh(void) {
    int room = pod_value(POD_SURROUND), width = pod_value(POD_WIDTH_MODE),
        percent = width_percent(pod_value(POD_WIDTH)), level = pod_value(POD_DYNAMICS);
    int active = surround_active(pod_value(POD_CROSSFEED), room);
    panel.route = route();
    panel.eq = g_equalizer_flag;
    show(EQ, panel.eq ? tr("On") : tr("Off"), panel.eq);
    show(SURROUND, active ? tr("On") : room ? tr("Paused") : tr("Off"), active);
    show(WIDTH, width ? tr("On") : tr("Off"), width && percent > 100);
    show(DYNAMICS, level ? tr_key(level == 1 ? "gain_low" : "gain_high") : tr("Off"), level);
    char foot[48];
    tk_snprintf(foot, sizeof foot, tr("Hold · %d%%"), percent);
    widget_set_text_utf8(panel.percent, foot);
    widget_invalidate_force(panel.dialog, 0);
}

/* A control here or in a running card app. A covered panel refreshes on foreground. */
void sound_panel_changed(void) {
    if (front()) refresh();
}

/* One moving outline for focus. The short marks under enabled effects stay put. */
void sound_panel_paint(canvas_t *canvas) {
    void *lcd = P(canvas, CANVAS_LCD);
    if (!lcd) return;
    unsigned fill = (unsigned)I(lcd, LCD_FILL_COLOR);
    int light = ipod_light();
    unsigned paper = panel_color(QS_COL_BG, qs_card[light]);
    unsigned edge = panel_color(QS_COL_TEXT, flat_quiet[light]);
    unsigned accent = panel_color(QS_COL_ACCENT, flat_on());
    unsigned lit = panel_color(QS_COL_TILE_ON, accent);
    unsigned rest = panel_color(QS_COL_TILE, mix(paper, edge, 1, 10));
    rect_t card = panel_box();
    rect_t face = { card.x + 2, card.y + 2, card.w - 4, card.h - 4 };
    flat_box(canvas, &card, RGBA(edge), 24);
    flat_box(canvas, &face, RGBA(paper), 22);
    for (int i = 0; i < CELLS; ++i) {
        rect_t r = places[i];
        r.x += card.x;
        r.y += card.y;
        flat_box(canvas, &r, RGBA(i == panel.at ? accent : rest), 16);
        if (i == panel.at) {
            rect_t inside = { r.x + 2, r.y + 2, r.w - 4, r.h - 4 };
            flat_box(canvas, &inside, RGBA(mix(paper, accent, light ? 1 : 2, 10)), 14);
        }
        if (panel.active[i]) {
            rect_t mark = { r.x + r.w / 2 - 9, r.y + r.h - 10, 18, 3 };
            flat_box(canvas, &mark, RGBA(lit), 2);
        }
    }
    /* Four small arrows point out to the controls. The centre stays clear. */
    int cx = card.x + card.w / 2, cy = card.y + card.h / 2;
    for (int i = 0; i < 4; ++i) {
        int n = 2 * i + 1;
        bar_rect(canvas, RGBA(edge), cx - i, cy - 16 + i, n, 1);
        bar_rect(canvas, RGBA(edge), cx - i, cy + 16 - i, n, 1);
        bar_rect(canvas, RGBA(edge), cx - 16 + i, cy - i, 1, n);
        bar_rect(canvas, RGBA(edge), cx + 16 - i, cy - i, 1, n);
    }
    rect_t close = { card.x + close_button.x + 9, card.y + close_button.y + 9, 30, 30 };
    flat_box(canvas, &close, RGBA(mix(paper, edge, 1, 6)), 15);
    stock_canvas_set_fill_color(canvas, fill);
}

/* The slider page may already be in use behind the panel: then this says busy. */
static void width_slider(const char *busy) {
    xfade_open((void *)XFADE_WIDTH, 0);
    if (front()) shortcut_notice(panel.dialog, busy);
}

/* EQ holds for its presets, Smart Width for the Stereo Width slider. */
static void open_held(int i) {
    panel.at = i;
    panel.used = time_now_ms();
    widget_invalidate_force(panel.dialog, 0);
    if (i == EQ)
        peq_presets(panel.dialog);
    else
        width_slider(tr("Close the open slider first"));
}

/* Centre normally holds for Shut Down. Only a hold on EQ or Smart Width takes it, including
 * its release, so it cannot also act on the newly opened page. */
int sound_panel_hold(void) {
    if (!front() || panel.at > WIDTH || !usable() || pointer_down() || st.dark ||
        window_manager_is_animating(window_manager()))
        return 0;
    st.centre_rim = 1;
    open_held(panel.at);
    return 1;
}

static int hold_touch(void *ctx, event_t *event) {
    panel.touch = 0;
    if (I(event, EVENT_TYPE) == EVT_POINTER_DOWN) {
        panel.held = (int)(long)ctx;
        panel.touch = (unsigned)time_now_ms() | 1;
        panel.x = st.touch_x;
        panel.y = st.touch_y;
    }
    return 0;
}

/* A finger or a child page suspends dismissal. Returning from either editor
 * starts a fresh five seconds. The idle UI loop also follows output changes. */
void sound_panel_poll(void) {
    if (!front()) return;
    unsigned now = time_now_ms();
    if (pointer_down()) {
        panel.used = now;
        /* Same ten-pixel allowance as a Quick Settings hold. */
        if ((unsigned)(st.touch_x - panel.x + 10) > 20 ||
            (unsigned)(st.touch_y - panel.y + 10) > 20)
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
    if (panel.route != route() || panel.eq != g_equalizer_flag) refresh();
}

static void activate(int i) {
    widget_t *page = panel.dialog;
    panel.at = i;
    panel.used = time_now_ms();
    panel.route = route();
    const char *reason = blocked(i);
    if (reason)
        shortcut_notice(page, reason);
    else if (i == EQ)
        sound_eq_toggle(page);
    else if (!channel_step(channels[i]))
        shortcut_notice(page, tr("Could not save setting"));
    else if (i == SURROUND && pod_value(POD_CROSSFEED))
        shortcut_notice(page, pod_value(POD_SURROUND) == SURROUND_ON ? tr("Crossfeed: Paused")
                                                                     : tr("Crossfeed resumed"));
    else if (i == WIDTH && pod_value(POD_WIDTH_MODE) && width_percent(pod_value(POD_WIDTH)) <= 100)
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
        panel.used = time_now_ms();
        refresh();
    }
    return 0;
}

static widget_t *line(widget_t *parent, int y, int h, const char *s, int px, int bold) {
    widget_t *label = text(parent, 4, y, I(parent, W_W) - 8, h);
    widget_set_sensitive(label, 0);
    widget_set_text_utf8(label, s);
    panel_font(label, px, bold);
    ink(label, !bold);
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
    static const char *const titles[] = { N_("EQ"), N_("Smart Width"), N_("Dynamics"),
                                          N_("Surround") };
    for (int i = 0; i < CELLS; ++i) {
        const rect_t *r = &places[i];
        widget_t *b = button_create(card, r->x, r->y, r->w, r->h);
        if (!b) goto failed;
        widget_use_style(b, "s_btn_listitem");
        widget_set_prop_int(b, "style:normal:bg_color", 0);
        widget_on(b, EVT_CLICK, tap, (void *)(long)i);
        int y = i <= WIDTH ? 6 : 15;
        line(b, y, 19, tr(titles[i]), 16, 0);
        panel.value[i] = line(b, y + 18, 24, "", 20, 1);
        if (i > WIDTH) continue;
        widget_t *foot = line(b, 46, 18, i == EQ ? tr("Hold for presets") : "", 14, 0);
        if (i == WIDTH) panel.percent = foot;
        widget_on(b, EVT_POINTER_DOWN, hold_touch, (void *)(long)i);
        widget_on(b, EVT_POINTER_UP_BEFORE, hold_touch, 0);
        widget_on(b, EVT_POINTER_ABORT, hold_touch, 0);
    }
    widget_t *close =
        button_create(card, close_button.x, close_button.y, close_button.w, close_button.h);
    if (!close) goto failed;
    widget_use_style(close, "s_btn_listitem");
    widget_on(close, EVT_CLICK, dismiss, page);
    line(close, 0, 41, "×", 25, 1);
    panel.dialog = page;
    panel.caller = top;
    panel.at = EQ;
    panel.touch = 0;
    foreground(page, 0);
    return;
failed:
    window_close(page);
}
