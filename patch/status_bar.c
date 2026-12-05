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
int bar_status(void) {
    if (media_owner() == 1) return mclGetPlayStatus();
    return radio_status() ?: spot_status();
}
/* img_state follows whichever player plays, stock's, Spotify's or radio's, and
 * label_idle shows when neither it nor label_eq does. Returns whether a state image changed. */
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
    if (st.bar_idle && st.bar_state && st.bar_eq)
        widget_set_visible(st.bar_idle,
                           !widget_get_visible(st.bar_state) && !widget_get_visible(st.bar_eq), 0);
    return changed;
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

/* The status bar's codec badge, then the Battery setting (docs/ipod.md#status-bar-and-clock):
 * view_battery paints the charge-level icon, the percentage, both, or the percentage inside, sized
 * to its ink so every gap is STATUS_GAP, and the icon wherever the group's ink would reach more
 * than BATT_ROOM (a wide badge while it shows). widget_set_visible does nothing for an unchanged
 * state and relayouts the view for a new one. */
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
static unsigned battery_now(int classic_light) {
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
unsigned bar_battery_key(void) {
    return st.bar_icon && st.bar_pct
               ? battery_now(bar_theme()->painter[PAINT_BATTERY] == BATT_CLASSIC_LIGHT)
               : 0;
}
/* ---- 播放状态词（中文版）：从 1.9.7 的 navigation.c 迁来 ---- */
#define PLAY_WORD_W 66
#define PLAY_WORD_PX 16
/* Classic's word takes the page name's own box. 96, not the 84 four hanzi at the role's 21 px
 * would need: theme_font's CJK step-down keeps the word at BAR_CJK_PX, and the wide box rides out
 * any pass that wrote the role's own size first. */ 
#define PLAY_WORD_WIDE 96
/* The bar's CJK text steps down to the clock's ink height: default.ttf draws a hanzi 248/256 em
 * tall but a digit's cap 183/256 (theme_font), so at the same px the hanzi read a third taller
 * than the stock clock's 20 px digits — the page names looked their own size on the bar. */
#define BAR_CJK_PX 15

/* Whether the bar's left belongs to the play state alone: no page name there to show, so the glyph
 * and its word take that room. Home's list is one ("Q2 Pod" makes way for them while a player
 * plays) and Now Playing's page the other (bar_title_of names it none). Minimal's bar has no title
 * of its own: bar_title names the page in the clock instead. A dialog keeps the page under it
 * (bar_own), as it keeps that page's title. */
static int state_own_place(void) {
    if (!st.bar_title) return 1; /* Minimal/Modern: the word stands by the glyph wherever it plays */
    void *top = window_manager_get_top_window(window_manager());
    if (top && !tk_strcmp(widget_get_type(top), "window"))
        st.bar_own = home_menu(top) ||
                     tk_str_start_with(widget_get_prop_str(top, "name", ""), "playing_page");
    return st.bar_own;
}

/* The word's label, created once on the bar itself: a view's own flow would clip the word at the
 * left group's 145 px once the EQ badge's slot sits between it and the glyph, and would move it
 * under us on a relayout, so the word takes its place from bar_word_sync instead (its x there). */
static void play_word_create(void *bar) {
    if (st.play_word || !st.bar_state) return;
    if (st.bar_title) /* Classic: the glyph is by the battery on the right, so the word stands
                       * where the page's name would — two px in (hscroll_label's own margin) and
                       * on its baseline, so the bar reads as one line whether it shows a name or
                       * the state. */
        st.play_word = hscroll_label_create(bar, I(st.bar_title, W_X) + 2, I(st.bar_title, W_Y),
                                            PLAY_WORD_WIDE, I(st.bar_title, W_H));
    else
        st.play_word = hscroll_label_create(bar, 0, 0, PLAY_WORD_W, I(bar, W_H));
    if (!st.play_word) { /* the bar refused the child: the left view, which stock's own flow keeps */
        void *left = P(st.bar_state, W_PARENT);
        if (left)
            st.play_word = hscroll_label_create(left, 0, 0, PLAY_WORD_W, I(bar, W_H));
        if (!st.play_word) return;
    }
    widget_set_name(st.play_word, "label_playword");
    /* The page name's own widget and style (bar_title_sync's label_title): its white is the half
     * the style table states, so Light Mode turns it dark the way it does the page name's. A
     * plain label with the word's own style stayed white in either half — the style table has no
     * light value for it — and written inks fought the bar's own styling (V172Y..V172B). */
    widget_use_style(st.play_word, "s_scrlabel_white20l");
    /* The bar takes no input, so its children read the disable state's style: the align and — on
     * Minimal and Modern, whose themes give ROLE_BAR nothing and theme_font writes none — the
     * size must be written for every state, or the style's own 20 px read where 16 was meant and
     * the four hanzi outran their 66 px box (#V180A's clipped word). */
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
    widget_set_prop_int(st.play_word, "style:normal:bg_color", 0); /* the bar's own fill shows */
    widget_set_visible(st.play_word, 0, 0);
}

/* The word's x beside the glyph (Minimal's and Modern's): the left view's own, then the glyph's,
 * then the EQ badge's when it shows between them, then a gap — on the bar's own coordinates. */
static int word_x(void) {
    void *left = P(st.bar_state, W_PARENT);
    int x = left ? I(left, W_X) + I(st.bar_state, W_X) + I(st.bar_state, W_W) : I(st.bar_state, W_X);
    if (st.bar_eq && P(st.bar_eq, W_PARENT) == left && widget_get_visible(st.bar_eq)) {
        int ex = I(left, W_X) + I(st.bar_eq, W_X) + I(st.bar_eq, W_W);
        if (ex > x) x = ex;
    }
    return x + STATUS_GAP;
}

/* What the word should say, from the same status bar_state_sync applies, and its room: returns
 * whether what the bar shows moved, so bar_sync repaints it along with a moved glyph. The visible
 * flag and the place are written every pass, so stock's own moves of the bar's children come back
 * before the paint. */
static int bar_word_sync(void *bar) {
    int status = bar_status();
    play_word_create(bar);
    if (!st.play_word) return 0;
    /* Minimal/Modern: np_bar.c's bar_title put a page name in this very label.
     * It owns the text, the width and the visibility from then on; the play
     * state's word must not write over the name or hide it while stopped. */
    if (!st.bar_title && st.bar_named) return 0;
    /* Classic: this word is created in the page name's own box (play_word_create). A dialog
     * keeps the page under it (state_own_place), but Search and the playlist dialogs name
     * themselves in that very label (bar_title_sync, pl_box_due): never ink 播放暂停 over 搜索. */
    const unsigned *name = st.bar_title ? widget_get_text(st.bar_title) : (void *)0;
    int show = (status == 2 || status == 3) && state_own_place() && !(name && *name);
    if (!st.bar_title) { /* the word keeps the glyph's side whatever the bar's own relayouts do,
                          * and takes its 66 px back after a page name widened it (bar_title) */
        int x = word_x();
        if (I(st.play_word, W_X) != x || I(st.play_word, W_W) != PLAY_WORD_W)
            widget_move_resize(st.play_word, x, 0, PLAY_WORD_W, I(st.play_word, W_H));
    }
    /* What the bar shows: the glyph's state, the word's room (bit 3), the ink's half (bit 4). */
    int key = (status == 2 || status == 3 ? status : 0) | (show ? 8 : 0) | (ipod_light() ? 16 : 0);
    int was = widget_get_visible(st.play_word), changed = key != st.word_key;
    if (changed) {
        st.word_key = key, st.word = status;
        widget_set_text_utf8(st.play_word, status == 2 ? "正在播放" : status == 3 ? "播放暂停" : "");
        /* The face reads the text — the word was created empty, so its first answer kept the
         * classic face, which has no hanzi and painted the word as nothing (#V172Y). */
        theme_font(st.play_word, ROLE_BAR, FONT_ROW);
        /* Minimal/Modern: theme_font may take ROLE_BAR's size; the word keeps the bar's own. */
        if (!st.bar_title)
            for (unsigned i = 0; i < 3; ++i) {
                char size[48];
                snprintf(size, sizeof size, "style:%s:font_size",
                         i == 0 ? "normal" : i == 1 ? "focused" : "disable");
                widget_set_prop_int(st.play_word, size, PLAY_WORD_PX);
            }
    }
    if (was != show) widget_set_visible(st.play_word, show, 0);
    return changed || was != show;
}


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
    if (shortcut() == SHORTCUT_APP && st.home_app != shortcut_app_there()) coverflow_home_layout();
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
    int classic_row = T->painter[PAINT_BATTERY] == BATT_CLASSIC_LIGHT, /* the row's layout */
        classic_light = B->painter[PAINT_BATTERY] == BATT_CLASSIC_LIGHT,
        body =
            classic_light ? bar_geom_val(V_BATT_W) + 1 : BATT_BODY_W, /* its soft edge's column */
        inside = classic_light ? body : BATT_INSIDE_W;
    /* the widest the face in use draws it: Classic's 100% is 37 px, which fits beside Bluetooth,
     * Wi-Fi and the play state where BATT_PCT_W, the stand-in, did not */
    int full = pct_width(100), mode = st.battery, others = 0;
    if (widget_get_visible(st.bar_wifi)) others += I(st.bar_wifi, W_W) + STATUS_GAP;
    if (shown)
        others += STATUS_GAP +
                  (st.codec && st.codec_step < CODEC_STEPS ? codec_reach[st.codec - 1] : BT_REACH);
    /* Classic: the play state shares the group */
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

    unsigned key = battery_now(classic_light);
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
 * with Spotify or radio playing it went off here and back on at the next paint, two
 * relayouts a second and a frame with EQ drawn in the play icon's place. Correct it before paint,
 * dark or not, so a wake never shows stock's hidden icon; the badge waits for paint. Stock writes
 * the battery into label_battery and img_battery, which bar_sync hides, so their writes repaint
 * nothing and a new level showed only when something else painted the bar: a new level or charge
 * repaints the bar here, outside a paint, while lit (a wake paints it all). */
int ringnav_showface(widget_t *bar) {
    int result = stock_showface_trampoline(bar);
    bar_state_sync(bar); /* no I/O, and a relayout waits for a paint */
    if (st.bar_pct && st.bar_icon && g_backlight_status) {
        unsigned key = battery_now(bar_theme()->painter[PAINT_BATTERY] == BATT_CLASSIC_LIGHT);
        if (key != st.batt_key) {
            st.batt_key = key; /* what this repaint shows: bar_sync has nothing more to repaint */
            widget_invalidate_force(bar, (void *)0);
        }
    }
    /* Show Sample Rate's one read, so a new rate shows now, not at the clock's next minute */
    if (g_backlight_status && bar_rate_stale()) widget_invalidate_force(bar, (void *)0);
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
    paint_stops(canvas, x + 1, y + 1, iw, ih, &T->batt_empty);
    if (key & 1) /* low */
        bar_rect(canvas, RGBA(T->batt_low), x + 1, y + 1, f, ih);
    else
        paint_stops(canvas, x + 1, y + 1, f, ih, &T->batt);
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
/* Mode 1 is the percentage alone; mode 3 uses a compact solid battery with dark digits; mode 2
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
    unsigned color = RGBA(key & 2 ? BATT_CHARGE_RGB : key & 1 ? BATT_LOW_RGB : 0xffffff);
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
    const int bw = inside ? BATT_INSIDE_W : BATT_BODY_W, bh = inside ? BATT_INSIDE_H : BATT_BODY_H,
              nh = BATT_NUB_H, y = batt_top(w, bh);
    canvas_set_fill_color(canvas, color);
    if (inside) {
        rect_t body = { 0, y, bw, bh };
        fill_box(canvas, &body, color, 3);
        canvas_set_fill_color(canvas, color);
        canvas_fill_rect(canvas, bw, y + (bh - nh) / 2, BATT_NUB_W, nh);
        /* Digits have no descenders: lower their ink within the font's line box. */
        rect_t r = { 2, y + BATT_INSIDE_TEXT_DY, bw - 4, bh };
        draw_centred(canvas, s, n, &r, BATT_INSIDE_PX, RGBA(0));
        stock_canvas_set_fill_color(canvas, fill);
        return;
    }
    canvas_fill_rect(canvas, 1, y, bw - 2, 1);
    canvas_fill_rect(canvas, 1, y + bh - 1, bw - 2, 1);
    canvas_fill_rect(canvas, 0, y + 1, 1, bh - 2);
    canvas_fill_rect(canvas, bw - 1, y + 1, 1, bh - 2);
    canvas_fill_rect(canvas, bw, y + (bh - nh) / 2, BATT_NUB_W, nh);
    canvas_fill_rect(canvas, 2, y + 2, (bw - 4) * (key & 2 ? 100 : level) / 100, bh - 4);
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

/* The bar title for window win: Now Playing, Coverflow and EQ by name; else 0, and *label is
 * a stock page's (hidden) navbar title, else a payload page's 48 px caption row (page_title). */
const char *bar_title_of(widget_t *win, widget_t **label) {
    const char *name = widget_get_prop_str(win, "name", "");
    if (tk_str_start_with(name, "playing_page")) return "正在播放";
    if (!tk_strcmp(name, "coverflow_page")) return tr("Cover Flow");
    if (!tk_strcmp(name, "equalizer_page"))
        return "均衡器"; /* its 48 px row is the tabs' own label */
    if (!tk_strcmp(name, "spotify_page")) return "Spotify"; /* they hide their own name's label */
    if (!tk_strcmp(name, "radionp_page")) return "网络电台";
    /* no wordmark (bar_title: no clock); the lock screen's date has the bar */
    if (!tk_strcmp(name, "usbmode_page") || !tk_strcmp(name, "saverscreen_page")) return "";
    if (!tk_strcmp(name, "search_dialog")) return "搜索"; /* stock's toolbar has no label */
    if (!tk_strcmp(name, "updatemusic_dialog"))
        return "更新曲库"; /* the row that opens it */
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

/* The bar's title written as t, when it changes, in the face that has its characters. */
static void bar_title_write(const char *t) {
    char now[256]; /* stock writes nothing unless all of it fits */
    if (widget_get_text_utf8(st.bar_title, now, sizeof now) || tk_strcmp(now, t)) {
        widget_set_text_utf8(st.bar_title, t);
        theme_font(st.bar_title, ROLE_BAR, FONT_ROW);
        /* this runs mid-paint, where an invalidate is lost and the bar then redraws only the
         * clock's rect: a page's new caption under the same window would wait for a window's change
         */
        timer_add(title_due, (void *)0, 0);
    }
}

/* Classic's bar title (label_title, only its set's bar has one) names the top window win,
 * Home by the list it shows; a dialog keeps the window's title, but Search's and Update Library's,
 * which cover the bar. The title's source is found once
 * per top window; after that a paint compares only that label's text with the title's (none for a
 * title by name), and the title is written only when it changes, with the face that has its
 * characters (stock draws a character its face lacks as nothing). */
void bar_title_sync(widget_t *win) {
    /* Minimal/Modern: no title label, the page name and the play-state word go in label_playword
     * (np_bar.c bar_title). Classic has its own path below. */
    if (!st.bar_title) {
        if (win && win == window_manager_get_top_window(window_manager()))
            bar_title(*(void *const *)system_bar, win);
        return;
    }
    /* a page under the top window that writes its caption would flip the bar with each paint */
    if (!win || win != window_manager_get_top_window(window_manager())) return;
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
        t = !tk_strcmp(s, "Channel Balance") ? "声道平衡" /* English's only */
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
