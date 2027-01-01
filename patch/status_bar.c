/* The status bar: the codec badge, the battery and the title. */
#include "navigation.h"
extern void coverflow_home_sync(void);

/* systembar_showface sets img_bt's image each second: a codec badge (BT_CODECS) while stock shows
 * the codec, else bar_bt or BT_GLYPH. A new badge shows CODEC_MS, then codec_fade fades it out and
 * BT_GLYPH in, and bar_sync keeps putting BT_GLYPH back over stock's badge before img_bt paints. */
static const char *const codecs[] = BT_CODECS;
static const int codec_reach[] = BT_CODEC_REACH;
_Static_assert(sizeof codecs / sizeof *codecs == sizeof codec_reach / sizeof *codec_reach,
               "one reach per codec");
int codec_badge(const char *image) {
    for (int i = 0; image && i < (int)(sizeof codecs / sizeof *codecs); ++i)
        if (!tk_strcmp(image, codecs[i])) return i + 1;
    return 0;
}

static int codec_fade(const void *info) {
    int n = ++st.codec_step, d = CODEC_STEPS - n;
    if (n == 1)
        st.codec_timer = timer_add(codec_fade, (void *)0, CODEC_STEP_MS); /* this one ends */
    if (n == CODEC_STEPS) image_base_set_image(st.bar_bt, BT_GLYPH);
    widget_set_opacity(st.bar_bt, 255u * (unsigned)(d < 0 ? -d : d) / CODEC_STEPS);
    if (n < 2 * CODEC_STEPS) return n == 1 ? 0 : 8; /* RET_REPEAT */
    st.codec_timer = 0;
    return 0;
}

/* The percentage's width at BATT_PX: digits are tabular; BATT_PCT_W until the first paint measures.
 */
static int pct_width(unsigned level) {
    if (!st.pct_digit) return BATT_PCT_W;
    return (level >= 100 ? 3 : level >= 10 ? 2 : 1) * st.pct_digit + st.pct_sign;
}

/* What the playing source reports: 2 playing, 3 paused. */
int bar_status(void) { return station_status() ?: source_status() ?: mclGetPlayStatus(); }
/* img_state follows whichever player plays, stock's, a station's or a source's, and
 * label_idle shows when neither it nor label_eq does. Returns whether a state image changed, or
 * Show EQ's hide took the label off. */
static int bar_state_sync(widget_t *bar) {
    int changed = 0;
    if (!st.bar_bt && bar) {
        st.bar_bt = widget_lookup(bar, "img_bt", 1);
        st.bar_wifi = widget_lookup(bar, "img_wifi", 1);
        st.bar_pct = widget_lookup(bar, "label_battery", 1);
        st.bar_slot = widget_lookup(bar, "view_battery", 1);
        st.bar_icon = widget_lookup(bar, "img_battery", 1);
        st.bar_idle = widget_lookup(bar, "label_idle", 1);
        st.bar_state = widget_lookup(bar, "img_state", 1);
        st.bar_eq = widget_lookup(bar, "label_eq", 1);
        st.bar_title = widget_lookup(bar, "label_title", 1);
    }
    int on = 0;
    if (st.bar_state) {
        int status = bar_status();
        on = status == 2 || status == 3;
        if (on != !!widget_get_visible(st.bar_state)) {
            widget_set_visible(st.bar_state, on, 0);
            changed = 1;
        }
        if (on) {
            /* BATT_CLASSIC_LIGHT's play state is its own art (tools/art.py), by state and half */
            static const char *const classic_light_icon[2][2] = {
                { "classic_light_play_d", "classic_light_pause_d" },
                { "classic_light_play_l", "classic_light_pause_l" }
            };
            const char *icon = bar_theme()->painter[PAINT_BATTERY] == BATT_CLASSIC_LIGHT
                                   ? classic_light_icon[ipod_light()][status != 2]
                               : status == 2 ? "bar_play"
                                             : "bar_pause";
            if (tk_strcmp(widget_get_prop_str(st.bar_state, "image", ""), icon)) {
                image_base_set_image(st.bar_state, icon);
                changed = 1;
            }
        }
    }
    /* Show EQ off: stock shows label_eq again each second the EQ is on, so it goes again after
     * each, before a paint. Lit only: dark, the label stays as stock left it and the wake's paint
     * hides it before it draws. ponytail: the pair of writes repaints the bar once a second
     * while lit; a hook on stock's write would not. */
    if (st.bar_eq && g_backlight_status && eq_hidden() && widget_get_visible(st.bar_eq)) {
        widget_set_visible(st.bar_eq, 0, 0);
        changed = 1;
    }
    if (st.bar_idle && st.bar_state && st.bar_eq)
        widget_set_visible(
            st.bar_idle,
            show_q2pod() && !widget_get_visible(st.bar_state) && !widget_get_visible(st.bar_eq), 0);
    return changed;
}

/* End of the left-hand icons, or the position just before the idle wordmark. */
int bar_left_end(widget_t *bar) {
    widget_t *const lefts[] = { st.bar_state, st.bar_eq, st.bar_idle, st.play_word };
    int left = st.bar_idle ? I(st.bar_idle, W_X) - STATUS_GAP : 0; /* the Q2 mark's column */
    for (unsigned k = 0; k < sizeof lefts / sizeof *lefts; ++k) {
        widget_t *w = lefts[k], *p = w ? P(w, W_PARENT) : (void *)0;
        int end =
            w && widget_get_visible(w) ? I(w, W_X) + I(w, W_W) + (p != bar ? I(p, W_X) : 0) : 0;
        if (end > left) left = end;
    }
    return left;
}

/* An invalidate made while another window paints is dropped with that frame's dirty rects, and
 * img_state keeps its dirty flag, so stock's own invalidates skip it until something else repaints
 * the bar: Now Playing, painting every 250 ms, sees a Play/Pause first and left a stale icon
 * (#116). Repaint the bar once, after the frame. */
int bar_repaint(const void *info) {
    st.bar_timer = 0;
    widget_invalidate_force(*(void *const *)system_bar, (void *)0);
    return 0;
}

void bar_background_changed(void) {
    if (!st.bar_timer) st.bar_timer = timer_add(bar_repaint, 0, 0);
}

/* The bar's title's place, where the lock screen's date sits on the bar: its text's first column
 * (an hscroll_label keeps 2 px each side of its box) and its row, set for bar_px. */
int bar_title_x(void) { return st.bar_title ? I(st.bar_title, W_X) + 2 : 0; }
int bar_title_y(void) { return st.bar_title ? I(st.bar_title, W_Y) : 0; }
/* w at x 16, 343 wide, y on the screen, unless it's there. */
void bar_place(widget_t *w, int y, int h) {
    int x = 16, ww = 343;
    void *p = P(w, W_PARENT);
    x -= I(p, W_X), y -= I(p, W_Y);
    if (I(w, W_X) != x || I(w, W_Y) != y || I(w, W_W) != ww || I(w, W_H) != h)
        widget_move_resize(w, x, y, ww, h);
}
/* The battery view_battery shows: the level from label_battery's "88%" (stock zeroes
 * progress_battery while charging), then under Classic full on power (get_battery_capacity's
 * status 2 and stock's cable flag, memory both, as stock shows the plain icon then), charging
 * (the bar's icon) and low (bar_lowcharge, or under 15% on a cable that charges nothing), as stock
 * picks the icon. Reads stock's widgets, no I/O. */
static unsigned battery_now(void) {
    int classic_light = bar_theme()->painter[PAINT_BATTERY] == BATT_CLASSIC_LIGHT;
    const char *icon = widget_get_prop_str(st.bar_icon, "image", "");
    const unsigned *t = widget_get_text(st.bar_pct);
    /* Charging, as the bar says it: stock's icon is bar_charge whenever a cable is in, the charge
     * enable held off or not (usb_charge.c's guard, Charge Limit), so a held one is not charging.
     */
    const char *bicon = st.bar_icon ? widget_get_prop_str(st.bar_icon, "image", "") : "";
    int level = 0, charging = bicon && !tk_strcmp(bicon, "bar_charge") && !usb_charge_held();
    while (t && *t >= '0' && *t <= '9') level = level * 10 + (int)(*t++ - '0');
    int held = !charging && icon && !tk_strcmp(icon, "bar_charge");
    return (unsigned)(level > 100 ? 100 : level) << 3 |
           (unsigned)(classic_light && I(g_power_chargestate, 0) == 2 && g_usbdet_value) << 2 |
           (unsigned)charging << 1 |
           (unsigned)((icon && !tk_strcmp(icon, "bar_lowcharge")) || (held && level < 15));
}
/* That key now, for a screen that repaints itself when it changes (the lock screen's tick). */
unsigned bar_battery_key(void) { return st.bar_icon && st.bar_pct ? battery_now() : 0; }
/* ---- 中文版：状态栏的「正在播放 / 播放暂停」词（从 1.9.9 迁来并适配 2.0.5 的顶栏） ---- */
#define PLAY_WORD_W 66
#define PLAY_WORD_PX 16
#define PLAY_WORD_WIDE 96

static void play_word_create(void *bar) {
    if (st.play_word || !st.bar_state || !bar) return;
    if (st.bar_title)
        st.play_word = hscroll_label_create(bar, I(st.bar_title, W_X) + 2, I(st.bar_title, W_Y),
                                            PLAY_WORD_WIDE, I(st.bar_title, W_H));
    else
        st.play_word = hscroll_label_create(bar, 0, 0, PLAY_WORD_W, I(bar, W_H));
    if (!st.play_word) return;
    widget_set_name(st.play_word, "label_playword");
    widget_use_style(st.play_word, "s_scrlabel_white20l");
    static const char *const states[] = { "normal", "focused", "disable" };
    char prop[48];
    for (unsigned i = 0; i < 3; ++i) {
        snprintf(prop, sizeof prop, "style:%s:text_align_h", states[i]);
        widget_set_prop_str(st.play_word, prop, "left");
        if (!st.bar_title) {
            snprintf(prop, sizeof prop, "style:%s:font_size", states[i]);
            widget_set_prop_int(st.play_word, prop, PLAY_WORD_PX);
        }
    }
    widget_set_prop_int(st.play_word, "style:normal:bg_color", 0);
    widget_set_visible(st.play_word, 0, 0);
}

/* Minimal/Modern：词在播放图标右侧（与老版一致），EQ 标记出现时让位 */
static int word_x(void) {
    void *left = st.bar_state ? P(st.bar_state, W_PARENT) : 0;
    int x = left ? I(left, W_X) + I(st.bar_state, W_X) + I(st.bar_state, W_W)
                 : (st.bar_state ? I(st.bar_state, W_X) : 0);
    if (st.bar_eq && st.bar_eq != st.bar_state && widget_get_visible(st.bar_eq)) {
        void *p = P(st.bar_eq, W_PARENT);
        int ex = (p ? I(p, W_X) : 0) + I(st.bar_eq, W_X) + I(st.bar_eq, W_W);
        if (ex > x) x = ex;
    }
    return x + STATUS_GAP;
}

static int bar_word_sync(void *bar) {
    int status = bar_status();
    play_word_create(bar);
    if (!st.play_word) return 0;
    int playing = status == 2 || status == 3, show;
    if (st.bar_title) { /* Classic：页面名空着，或主页播放时让位给状态词 */
        void *top = window_manager_get_top_window(window_manager());
        int home = top && home_menu(top);
        const unsigned *name = widget_get_text(st.bar_title);
        show = playing && (!name || !*name || home);
        /* 词的位置跟页面名同一格 */
        int x = I(st.bar_title, W_X) + 2, w = I(st.bar_title, W_W) - 4;
        if (w > 0 && (I(st.play_word, W_X) != x || I(st.play_word, W_W) != w))
            widget_move_resize(st.play_word, x, I(st.bar_title, W_Y), w, I(st.bar_title, W_H));
        int vis = show;
        if (!!widget_get_visible(st.bar_title) != !vis) widget_set_visible(st.bar_title, !vis, 0);
    } else {
        show = playing;
        int x = word_x();
        if (I(st.play_word, W_X) != x || I(st.play_word, W_W) != PLAY_WORD_W)
            widget_move_resize(st.play_word, x, I(st.play_word, W_Y), PLAY_WORD_W,
                               I(st.play_word, W_H));
    }
    int key = (show ? status : 0) | (show ? 8 : 0) | (ipod_light() ? 16 : 0);
    int was_vis = widget_get_visible(st.play_word), changed = key != st.word_key;
    if (changed) {
        st.word_key = key, st.word = status;
        widget_set_text_utf8(st.play_word, status == 2   ? tr("Now Playing word")
                                           : status == 3 ? tr("Paused word")
                                                         : "");
        theme_font(st.play_word, ROLE_BAR, FONT_ROW);
        if (!st.bar_title) {
            static const char *const states[] = { "normal", "focused", "disable" };
            char prop[48];
            for (unsigned i = 0; i < 3; ++i) {
                snprintf(prop, sizeof prop, "style:%s:font_size", states[i]);
                widget_set_prop_int(st.play_word, prop, PLAY_WORD_PX);
            }
        }
    }
    if (was_vis != show) widget_set_visible(st.play_word, show, 0);
    return changed || was_vis != show;
}

/* Raised controls use a 24 x 14 body and a two-pixel terminal. */
#define ROUND_BATT_W 24

/* The status bar's codec badge, then the Battery setting (docs/ipod.md#status-bar-and-clock):
 * view_battery paints the charge-level icon, the percentage, both, or the percentage inside, sized
 * to its ink so every gap is STATUS_GAP, and the icon wherever the group's ink would reach more
 * than BATT_ROOM (a wide badge while it shows). widget_set_visible does nothing for an unchanged
 * state and relayouts the view for a new one. */
void bar_sync(widget_t *bar) {
    if (bar_state_sync(bar) && !st.bar_timer) st.bar_timer = timer_add(bar_repaint, (void *)0, 0);
    if (bar_word_sync(bar) && !st.bar_timer) st.bar_timer = timer_add(bar_repaint, (void *)0, 0);
    if (!st.bar_bt || !st.bar_wifi || !st.bar_pct || !st.bar_slot || !st.bar_icon) return;
    int shown = widget_get_visible(st.bar_bt);
    const char *image = shown ? widget_get_prop_str(st.bar_bt, "image", "") : "";
    int c = codec_badge(image);
    /* A new badge starts over; BT_GLYPH with a badge is the faded badge itself. */
    if (c != st.codec && (c || !image || tk_strcmp(image, BT_GLYPH))) {
        stop_timer(&st.codec_timer);
        st.codec = c;
        st.codec_step = 0;
        widget_set_opacity(st.bar_bt, 255);
        if (c) st.codec_timer = timer_add(codec_fade, (void *)0, CODEC_MS);
    } else if (c && st.codec_step >= CODEC_STEPS)
        image_base_set_image(st.bar_bt, BT_GLYPH);
    accent(); /* reads the settings */
    /* Now Playing's row on Home, as a song loads or the last goes */
    coverflow_home_sync();
    /* Classic's battery: the set's body, which Percent Inside keeps */
    const theme_t *T = theme(), *B = bar_theme();
    /* The look's rows off the row layout's, y 0 in every set's row. A relayout puts them back
     * there; this pass corrects them before the frame draws them. */
    if (I(st.bar_bt, W_Y) != B->bar_bt_dy)
        widget_move_resize(st.bar_bt, I(st.bar_bt, W_X), B->bar_bt_dy, I(st.bar_bt, W_W),
                           I(st.bar_bt, W_H));
    if (I(st.bar_wifi, W_Y) != B->bar_wifi_dy)
        widget_move_resize(st.bar_wifi, I(st.bar_wifi, W_X), B->bar_wifi_dy, I(st.bar_wifi, W_W),
                           I(st.bar_wifi, W_H));
    int classic_row = T->font_px[ROLE_BAR] != 0, /* the set's bar holds the title: its layout */
        classic_light = B->painter[PAINT_BATTERY] == BATT_CLASSIC_LIGHT,
        body = classic_light         ? bar_geom_val(V_BATT_W) + 1
               : card_theme_raised() ? ROUND_BATT_W
                                     : BATT_BODY_W, /* its soft edge's column */
        inside = classic_light ? body : BATT_INSIDE_W;
    /* the widest the face in use draws it: Classic's 100% is 37 px, which fits beside Bluetooth,
     * Wi-Fi and the play state where BATT_PCT_W, the stand-in, did not */
    int full = pct_width(100), mode = st.battery, others = 0;
    if (widget_get_visible(st.bar_wifi)) others += I(st.bar_wifi, W_W) + STATUS_GAP;
    if (shown)
        others += STATUS_GAP +
                  (st.codec && st.codec_step < CODEC_STEPS ? codec_reach[st.codec - 1] : BT_REACH);
    /* the bar with the title (Classic's sets): the play state shares the group */
    if (classic_row && st.bar_state && widget_get_visible(st.bar_state))
        others += I(st.bar_state, W_W) + STATUS_GAP;
    /* the group's reach in each mode (Icon, Percent, Icon + Percent, Percent Inside), and what a
     * card app's icon adds (addon_bar.c) */
    const int reach[4] = { others + body + BATT_NUB_W, others + full,
                           others + body + BATT_NUB_W + BATT_GAP + full,
                           others + inside + BATT_NUB_W };
    int app = addon_bar_width() ? addon_bar_width() + STATUS_GAP : 0;
    /* Past the room a number mode drops to the icon, or to Percent Inside from Classic's Icon +
     * Percent; Classic's Percent Inside is the icon's own width: the icon would win no room. For
     * the app's icon it drops only when the icon then fits; where it wouldn't, the number stays and
     * the app's icon hides, as it does in every mode it would push into the clock. */
    if (mode && !(classic_light && mode == 3) && reach[mode] + app > BATT_ROOM) {
        int fall = classic_light && mode == 2 ? 3 : 0;
        if (reach[mode] > BATT_ROOM || reach[fall] + app <= BATT_ROOM) mode = fall;
    }
    int app_shown = app && reach[mode] + app <= BATT_ROOM;
    bar_addon_sync(app_shown);
    /* Show Sample Rate's room ends where the group's ink starts */
    bar_rate_room(reach[mode] + (app_shown ? app : 0));
    widget_set_visible(st.bar_icon, 0, 0);
    widget_set_visible(st.bar_pct, 0, 0);
    widget_set_visible(st.bar_slot, 1, 0);

    unsigned key = battery_now();
    int pct = pct_width(key >> 3);
    int width = mode == 1
                    ? pct
                    : (mode == 3 ? inside : body) + BATT_NUB_W + (mode == 2 ? BATT_GAP + pct : 0);
    int resized = I(st.bar_slot, W_W) != width;
    /* the row's height, which the icons centre on: Classic's row is 4 px shorter than its bar, and
     * the digits, centred on the bar's, sat 2 px below the icons */
    widget_resize(st.bar_slot, width, I(P(st.bar_slot, W_PARENT), W_H));
    /* Resize only relayouts the slot's own children; the right-aligned row must
     * position it again even when Icon + Percent -> Icon keeps it visible. */
    if (resized) widget_layout_children(P(st.bar_slot, W_PARENT));
    if (key == st.batt_key && mode == st.batt_mode && !resized) return;
    st.batt_mode = mode;
    st.batt_key = key;
    /* bar_sync runs mid-paint: an invalidate now is lost, and this frame painted the slot only
     * where stock dirtied the bar (label_battery's new digit), so charging's colour reached one
     * digit until a wake. The whole bar again after this frame. */
    if (!st.bar_timer) st.bar_timer = timer_add(bar_repaint, (void *)0, 0);
}

/* systembar_showface, each second: stock hides img_state whenever its own player is stopped, so
 * with a source or a station playing it went off here and back on at the next paint, two
 * relayouts a second and a frame with EQ drawn in the play icon's place. Correct it before paint,
 * dark or not, so a wake never shows stock's hidden icon; the badge waits for paint. Stock writes
 * the battery into label_battery and img_battery, which bar_sync hides, so their writes repaint
 * nothing and a new level showed only when something else painted the bar: a new level or charge
 * repaints the bar here, outside a paint, while lit (a wake paints it all). */
int ringnav_showface(widget_t *bar) {
    int result = stock_showface_trampoline(bar);
    bar_state_sync(bar); /* no I/O, and a relayout waits for a paint */
    /* Home's app rows as the card gains or loses their binaries. Each look reads the card, so once
     * a second here, not in bar_sync, which every frame of a moving screen runs. */
    if (g_backlight_status &&
        ((shortcut() == SHORTCUT_APP && st.home_app != shortcut_app_there(shortcut_app())) ||
         st.home_pin != shortcut_app_there(pinned_app())))
        coverflow_home_layout();
    if (st.bar_pct && st.bar_icon && g_backlight_status) {
        unsigned key = battery_now();
        if (key != st.batt_key) {
            st.batt_key = key; /* what this repaint shows: bar_sync has nothing more to repaint */
            widget_invalidate_force(bar, (void *)0);
        }
    }
    /* Show Sample Rate's one read, so a new rate shows now, not at the clock's next minute */
    if (g_backlight_status && bar_rate_stale()) widget_invalidate_force(bar, (void *)0);
    /* A still Split pane and an unchanged play icon can go a minute without a paint. */
    if (g_backlight_status) coverflow_home_art(window_manager_get_top_window(window_manager()));
    return result;
}

/* Classic's battery (BATT_CLASSIC_LIGHT), the body's top-left at x, y, the set's V_BATT_W x
 * V_BATT_H with the nub outside: the batt_line outline, its corners half covered, batt_edge along
 * the bottom and a hollow nub, the batt_empty rows inside, over them the level in the batt stops (a
 * batt_low sliver when low, full while charging), the last column shaded and, outside Percent
 * Inside, the classic_light_bolt image charging or classic_light_plug full on power. In the light
 * half a soft edge outside the body and an emboss under it. Final colours, never flipped; the
 * caller restores the fill. Returns the level's width. */
static int classic_light_battery(widget_t *w, canvas_t *canvas, int x, int y, unsigned key) {
    const theme_t *T = bar_theme();
    unsigned bitmap[64]; /* bitmap_t: width @0, height @4 */
    int L = ipod_light(), bw = bar_geom_val(V_BATT_W), bh = bar_geom_val(V_BATT_H), nh = BATT_NUB_H,
        iw = bw - 2, ih = bh - 2, r = x + bw - 1, ny = y + (bh - nh) / 2,
        f = key & 1 ? T->batt_low_w : iw * (int)(key & 2 ? 100 : key >> 3) / 100;
    unsigned line = RGBA(T->batt_line[L]);
    if (L) {
        bar_rect(canvas, (unsigned)T->batt_soft_a << 24, x - 1, y, 1, bh);
        bar_rect(canvas, (unsigned)T->batt_soft_top_a << 24, x, y - 1, bw, 1);
    }
    bar_rect(canvas, line, x + 1, y, iw, 1);
    canvas_fill_rect(canvas, x, y + 1, 1, ih);
    canvas_fill_rect(canvas, r, y + 1, 1, ih);
    canvas_fill_rect(canvas, x + bw, ny, BATT_NUB_W - 1, 1);
    canvas_fill_rect(canvas, x + bw, ny + nh - 1, BATT_NUB_W - 1, 1);
    canvas_fill_rect(canvas, x + bw + BATT_NUB_W - 1, ny + 1, 1, nh - 2);
    stock_canvas_set_fill_color(canvas, (line & 0xffffff) | (unsigned)T->batt_corner_a << 24);
    canvas_fill_rect(canvas, x, y, 1, 1);
    canvas_fill_rect(canvas, r, y, 1, 1);
    canvas_fill_rect(canvas, x + bw + BATT_NUB_W - 1, ny, 1, 1);
    canvas_fill_rect(canvas, x + bw + BATT_NUB_W - 1, ny + nh - 1, 1, 1);
    stock_canvas_set_fill_color(canvas, (line & 0xffffff) | (unsigned)T->batt_foot_a << 24);
    canvas_fill_rect(canvas, x, y + bh - 1, 1, 1);
    canvas_fill_rect(canvas, r, y + bh - 1, 1, 1);
    bar_rect(canvas, RGBA(T->batt_edge), x + 1, y + bh - 1, iw, 1);
    paint_stops(canvas, x + 1, y + 1, iw, ih, T->batt_empty);
    if (key & 1) /* low */
        bar_rect(canvas, RGBA(T->batt_low), x + 1, y + 1, f, ih);
    else
        paint_stops(canvas, x + 1, y + 1, f, ih, T->batt);
    bar_rect(canvas, (unsigned)T->batt_shade_a << 24, r - 1, y + 1, 1, ih);
    if (L) {
        bar_rect(canvas, 0xffffffu | (unsigned)T->batt_emboss_a << 24, x, y + bh + 1, bw - 1, 1);
        bar_rect(canvas, 0xffffffu | (unsigned)T->batt_emboss_nub_a << 24, x + bw, ny + nh,
                 BATT_NUB_W, 2);
    }
    if (key & 6 && st.batt_mode != 3 &&
        !widget_load_image(w, key & 2 ? "classic_light_bolt" : "classic_light_plug", bitmap)) {
        rect_t src = { 0, 0, (int)bitmap[0], (int)bitmap[1] },
               dst = { x + 1, y + 1, (int)bitmap[0], (int)bitmap[1] };
        canvas_draw_image(canvas, bitmap, &src, &dst);
    }
    return f;
}
/* The part of the digits in r that falls in columns x to x + w, in color (draw_centred's, which
 * Light Mode flips). */
static void classic_light_digits(canvas_t *canvas, const unsigned *s, unsigned n, const rect_t *r,
                                 int x, int w, unsigned color) {
    int old[4], clip[4];
    if (!clip_within(canvas, old, clip, I(canvas, CANVAS_X) + x, I(canvas, CANVAS_Y) + r->y, w,
                     r->h))
        return;
    canvas_set_clip_rect(canvas, clip);
    draw_centred(canvas, s, n, r, (unsigned)r->h, color);
    canvas_set_clip_rect(canvas, old);
}

/* A battery body bh rows high, either look's: its top in the slot w, which is its row's height
 * (bar_sync), centred on it as the icons beside it are. Beside the percentage it rises
 * BATT_PCT_DY, to the digits' ink. */
static int batt_top(widget_t *w, int bh) {
    return (I(w, W_H) + 1 - bh) / 2 - BATT_PCT_DY * (st.batt_mode == 2);
}
/* Mode 1 is the percentage alone; mode 3 puts digits over the charge level; mode 2
 * puts the percentage beside the charge-level icon. Under Classic the battery is
 * classic_light_battery's, its digits in the bar's size. Restore canvas state. */
void paint_battery(widget_t *w, canvas_t *canvas) {
    void *lcd = P(canvas, CANVAS_LCD);
    if (!lcd) return;
    const theme_t *T = bar_theme();
    int classic_light = T->painter[PAINT_BATTERY] == BATT_CLASSIC_LIGHT,
        bar_px = theme()->font_px[ROLE_BAR], /* the row's, as the room bar_sync gave it */
        px = classic_light && bar_px ? bar_px : BATT_PX;
    unsigned fill = (unsigned)I(lcd, LCD_FILL_COLOR);
    unsigned key = st.batt_key, level = key >> 3, s[4], n = put_num(s, level);
    int inside = st.batt_mode == 3;
    if (!inside) s[n++] = '%';
    unsigned normal = inside ? BATT_INSIDE_RGB : 0xffffff;
    unsigned rgb = key & 2 ? BATT_CHARGE_RGB : key & 1 ? BATT_LOW_RGB : normal;
    unsigned color = RGBA(rgb);
    if (!inside && !st.pct_digit) {
        unsigned c = '0';
        canvas_set_font(canvas, theme_face(&c, 1, 0), px); /* draw_centred's face */
        st.pct_digit = (int)(canvas_measure_text(canvas, &c, 1) + 0.5f);
        c = '%';
        st.pct_sign = (int)(canvas_measure_text(canvas, &c, 1) + 0.5f);
        /* bar_sync fitted the mode to BATT_PCT_W: again, with these */
        if (!st.bar_timer) st.bar_timer = timer_add(bar_repaint, (void *)0, 0);
    }
    if (st.batt_mode == 1) {
        rect_t r = { 0, 0, I(w, W_W), I(w, W_H) };
        draw_centred(canvas, s, n, &r, px, color);
        return;
    }
    if (classic_light) { /* the body's soft edge at 0; on Classic's own row batt_top is the middle
                            of the bar's rows above its two lines (tools/ipod.py sizes the row) */
        int bw = bar_geom_val(V_BATT_W), bh = bar_geom_val(V_BATT_H), y = batt_top(w, bh);
        int f = classic_light_battery(w, canvas, 1, y, key);
        if (st.batt_mode == 2) {
            int x = 1 + bw + BATT_NUB_W + BATT_GAP;
            rect_t r = { x, 0, I(w, W_W) - x, I(w, W_H) };
            draw_centred(canvas, s, n, &r, px, color);
        } else if (inside) {
            /* dark on the level, whatever its colour; past it white, on the dark rows. White flips
             * to the light half's black and black to its white, so that half passes the other. */
            rect_t r = { 2, y + 1, bw - 2, bh - 2 };
            classic_light_digits(canvas, s, n, &r, r.x, f, RGBA(ipod_light() ? 0xffffffu : 0));
            classic_light_digits(canvas, s, n, &r, r.x + f, r.w - f,
                                 RGBA(ipod_light() ? 0 : 0xffffffu));
        }
        stock_canvas_set_fill_color(canvas, fill);
        return;
    }
    int rounded = !inside && card_theme_raised();
    const int bw = inside    ? BATT_INSIDE_W
                   : rounded ? ROUND_BATT_W
                             : BATT_BODY_W,
              bh = inside    ? BATT_INSIDE_H
                   : rounded ? 14
                             : BATT_BODY_H,
              nh = BATT_NUB_H, y = batt_top(w, bh);
    if (inside) {
        /* Clip the fill and its digits together. Both halves use final colours, so a
         * light page has a light empty interior and dark digits over it. */
        rect_t body = { 0, y, bw - 1, bh }, inner = { 1, y + 1, bw - 3, bh - 2 };
        int filled = (body.w * (int)level + 50) / 100;
        if (level && filled < 3) filled = 3;
        unsigned paper = flat_page(), ink = ipod_paper() ? scheme()->ink : normal;
        unsigned edge = mix(paper, ink, 45, 100), lit = key & 3 ? rgb : ink;
        s[n] = 0;
        for (int part = 0; part < 2; ++part) {
            int x = part ? filled : 0, width = part ? body.w - filled : filled;
            int old[4], clip[4];
            if (!clip_within(canvas, old, clip, I(canvas, CANVAS_X) + x, I(canvas, CANVAS_Y) + y,
                             width, bh))
                continue;
            canvas_set_clip_rect(canvas, clip);
            round_fill(canvas, &body, part ? edge : lit, 5);
            if (part) round_fill(canvas, &inner, mix(paper, ink, 14, 100), 4);
            unsigned text = part ? ink : key & 3 ? 0 : paper;
            final_text(canvas, "bold", s, &body, BATT_INSIDE_PX, 0xff000000u | text);
            canvas_set_clip_rect(canvas, old);
        }
        int ny = y + (bh - nh) / 2;
        stock_canvas_set_fill_color(canvas, RGBA(level == 100 ? lit : edge));
        canvas_fill_rect(canvas, bw, ny, 1, nh);
        canvas_fill_rect(canvas, bw + 1, ny + 1, 1, nh - 2);
        stock_canvas_set_fill_color(canvas, fill);
        return;
    }
    if (rounded) {
        unsigned ink = ipod_light() ? 0 : 0xffffff, edge = 0x90u << 24 | ink;
        int width = ((bw - 6) * (key & 2 ? 100 : level) + 50) / 100;
        round_ring(canvas, &(rect_t){ 0, y, bw, bh }, 4, edge);
        bar_rect(canvas, edge, bw + 1, y + 5, 1, 4);
        if (level || key & 2) {
            if (width < 2) width = 2;
            round_fill(canvas, &(rect_t){ 3, y + 3, width, bh - 6 }, key & 3 ? rgb : ink,
                       width < 4 ? 0 : 2);
        }
    } else {
        canvas_set_fill_color(canvas, color);
        canvas_fill_rect(canvas, 1, y, bw - 2, 1);
        canvas_fill_rect(canvas, 1, y + bh - 1, bw - 2, 1);
        canvas_fill_rect(canvas, 0, y + 1, 1, bh - 2);
        canvas_fill_rect(canvas, bw - 1, y + 1, 1, bh - 2);
        canvas_fill_rect(canvas, bw, y + (bh - nh) / 2, BATT_NUB_W, nh);
        canvas_fill_rect(canvas, 2, y + 2, (bw - 4) * (key & 2 ? 100 : level) / 100, bh - 4);
    }
    if (st.batt_mode == 2) {
        int x = bw + BATT_NUB_W + BATT_GAP;
        rect_t r = { x, 0, I(w, W_W) - x, I(w, W_H) };
        draw_centred(canvas, s, n, &r, BATT_PX, color);
    }
    stock_canvas_set_fill_color(canvas, fill);
}

/* A payload page's caption, 48 px or page_title's: a child of win, or the first in one of its
 * children. The one on show, else the first: a hidden caption still names the page. */
static widget_t *page_caption(widget_t *win) {
    widget_t *first = 0;
    for (unsigned i = 0, n = widget_count_children(win); i < n; ++i) {
        widget_t *c = widget_get_child(win, i);
        int shown = widget_get_visible(c);
        if (widget_count_children(c) && tk_strcmp(widget_get_type(c), "hscroll_label"))
            c = widget_get_child(c, 0);
        if (tk_strcmp(widget_get_type(c), "hscroll_label") ||
            (I(c, W_H) != 48 && tk_strcmp(widget_get_prop_str(c, "name", ""), PAGE_TITLE)))
            continue;
        if (shown) return c;
        if (!first) first = c;
    }
    return first;
}

/* The bar title for window win: its own for a page named here, "" for no title and no clock; else
 * 0, and *label is a stock page's (hidden) navbar title, else a payload page's 48 px caption row
 * (page_title). */
const char *bar_title_of(widget_t *win, widget_t **label) {
    const char *name = widget_get_prop_str(win, "name", "");
    /* 中文版：正在播放页的标题交给状态栏的「正在播放 / 播放暂停」词 */
    if (tk_str_start_with(name, "playing_page")) return "";
    if (!tk_strcmp(name, "coverflow_page")) return tr("Cover Flow");
    if (!tk_strcmp(name, "equalizer_page"))
        return tr("EQ"); /* its 48 px row is the tabs' own label */
    if (!tk_strcmp(name, "sourcenp_page")) return source_name(); /* it hides its own name's label */
    /* no wordmark (bar_title: no clock); the lock screen's date has the bar */
    if (!tk_strcmp(name, "usbmode_page") || !tk_strcmp(name, "saverscreen_page")) return "";
    if (!tk_strcmp(name, "search_dialog")) return tr("Search"); /* stock's toolbar has no label */
    if (!tk_strcmp(name, "updatemusic_dialog"))
        return tr("Update Library"); /* the row that opens it */
    widget_t *nav = widget_lookup(win, "view_navbar", 1);
    if (nav) {
        for (int i = 0, k = widget_count_children(nav); i < k && !*label; ++i) {
            widget_t *c = widget_get_child(nav, i);
            const char *t = widget_get_type(c);
            if (!tk_strcmp(t, "hscroll_label") || !tk_strcmp(t, "label")) *label = c;
        }
    } else {
        *label = page_caption(win);
    }
    return 0;
}

/* Either of st.title_win and st.title_lbl going (page_list rebuilds a caption under a live window)
 * drops both, so the next paint finds them again. */
int title_gone(void *w, event_t *event) {
    if (st.title_win) widget_off_by_func(st.title_win, EVT_DESTROY, title_gone, st.title_win);
    if (st.title_lbl) widget_off_by_func(st.title_lbl, EVT_DESTROY, title_gone, st.title_lbl);
    st.title_win = st.title_lbl = st.action_view = (void *)0;
    return 0;
}

static int title_due(const void *info) {
    widget_invalidate_force(st.bar_title, (void *)0);
    return 0;
}

/* The bar's title written as t, when it changes, in the face that has its characters; in a card
 * theme's capitals (caps bar), compared as they show. */
static void bar_title_write(const char *t) {
    char now[256]; /* stock writes nothing unless all of it fits */
    unsigned up[256];
    if (card_theme_caps(up, 0, 0, CAPS_BAR)) {
        wide_text(up, 256, t), card_theme_caps(up, 256, up, CAPS_BAR);
        const unsigned *a = widget_get_text(st.bar_title), *b = up;
        while (a && *a && *a == *b) ++a, ++b;
        if (a && *a == *b) return;
        widget_set_text(st.bar_title, up);
    } else if (!widget_get_text_utf8(st.bar_title, now, sizeof now) && !tk_strcmp(now, t))
        return;
    else
        widget_set_text_utf8(st.bar_title, t);
    theme_font(st.bar_title, ROLE_BAR, FONT_ROW);
    /* this runs mid-paint, where an invalidate is lost and the bar then redraws only the clock's
     * rect: a page's new caption under the same window would wait for a window's change */
    timer_add(title_due, (void *)0, 0);
}

/* Classic's bar title (label_title, only its set's bar has one) names the top window win,
 * Home by the list it shows; a dialog keeps the window's title, but Search's and Update Library's,
 * which cover the bar. The title's source is found once
 * per top window; after that a paint compares only that label's text with the title's (none for a
 * title by name), and the title is written only when it changes, with the face that has its
 * characters (stock draws a character its face lacks as nothing). */
void bar_title_sync(widget_t *win) {
    /* a page under the top window that writes its caption would flip the bar with each paint */
    if (!st.bar_title || !win || win != window_manager_get_top_window(window_manager())) return;
    static const unsigned none = 0;
    char s[256]; /* stock writes nothing unless all of it fits */
    const char *t = home_menu(win) ? coverflow_home_title() : (const char *)0;
    if (t)
        ;
    else if (win != st.title_win) {
        if (coverflow_turning()) return; /* Cover Flow's landing: Now Playing's as it lands */
        title_gone(0, 0);
        st.title_win = win;
        widget_on(win, EVT_DESTROY, title_gone, win);
        /* Search's and the scan's dialogs cover the bar and paint it (paint_bar): theirs to name */
        if (tk_strcmp(widget_get_type(win), "window") && win != st.search_win && win != st.msg_win)
            return;
        t = bar_title_of(win, &st.title_lbl);
        /* a page may have Songs' action bar: only a set with action_row looks */
        if (geom_val(V_ACTION_ROW)) st.action_view = widget_lookup(win, "view_navbar_allplay", 0);
        if (st.action_view && card_theme_album_header() && album_header(win, st.action_view)) {
            t = tr("Album");
            st.title_lbl = (void *)0;
        }
        if (st.title_lbl) widget_on(st.title_lbl, EVT_DESTROY, title_gone, st.title_lbl);
    } else {
        if (!st.title_lbl) return;
        const unsigned *a = widget_get_text(st.title_lbl) ?: &none,
                       *b = widget_get_text(st.bar_title) ?: &none;
        while (*a && *a == *b) ++a, ++b;
        if (*a == *b) return;
    }
    if (!t) {
        *s = 0;
        if (st.title_lbl) widget_get_text_utf8(st.title_lbl, s, sizeof s);
        t = !tk_strcmp(s, "Channel Balance") ? tr("Balance") /* English's only */
            : !tk_strcmp(s, "(null)")        ? "" /* stock's "%s" of a NULL name: no title */
                                             : s;
    }
    bar_title_write(t);
}

/* The bar named for win by its name alone (Now Playing), on top or not: a dialog that ends Cover
 * Flow's landing keeps the bar's title, which bar_title_sync left to the landing (land_tick). */
void bar_title_name(widget_t *win) {
    widget_t *label = 0;
    const char *t = st.bar_title && win ? bar_title_of(win, &label) : (const char *)0;
    if (t) bar_title_write(t);
}

/* Whether label's text fits the bar's title box: measured on the bar's canvas in the face and size
 * the title would take, against the box less hscroll_label's two 2 px margins. A bar not found yet
 * fits nothing. */
int bar_title_fits(widget_t *label) {
    canvas_t *canvas = st.bar_title ? widget_get_canvas(st.bar_title) : (void *)0;
    const unsigned *s = widget_get_text(label);
    unsigned n = wide_len(s);
    if (!canvas) return 0;
    int px = theme()->font_px[ROLE_BAR];
    const char *face = theme_face(s, (int)n, &px);
    canvas_set_font(canvas, face, px);
    return canvas_measure_text(canvas, s, n) <= I(st.bar_title, W_W) - 4;
}
