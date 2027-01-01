/* The volume panel: stock's volume dialog, drawn over Now Playing's times or on its own. */
#include "navigation.h"

/* The volume dialog, its last polled level and timer, and the page dots it hid. */
static struct {
    widget_t *vol_dialog, *vol_dots;
    int vol_drawn;
    unsigned vol_timer;
} vd __attribute__((section(".scratch")));

/* A volume bar's end where the time it replaces sits: the speaker image name (tools/art.py) from x,
 * or ending at x when right, centred on bar's rows. */
static void vol_end(widget_t *top, canvas_t *canvas, const char *name, int x, int right,
                    const rect_t *bar) {
    unsigned bitmap[64]; /* bitmap_t: width @0, height @4 */
    if (widget_load_image(top, name, bitmap)) return;
    int w = (int)bitmap[0], h = (int)bitmap[1];
    rect_t src = { 0, 0, w, h }, dst = { right ? x - w : x, bar->y + (bar->h - h) / 2, w, h };
    canvas_draw_image(canvas, bitmap, &src, &dst);
}

/* Max Volume's triangle, tip up at x, its six rows from y: the Max Volume page's (classic_pages.c
 * slider_paint) and the limit's on the volume bar (limit_mark). */
void vol_mark(canvas_t *canvas, unsigned color, int x, int y) {
    for (int i = 0; i < 6; ++i) {
        int half = i ? i : 1;
        bar_rect(canvas, color, x - half, y + i, 2 * half, 1);
    }
}

/* Under a bar from x, w wide, from row y: the triangle where a fill of g_maxvolume (Max Volume, to
 * which the wheel and a headset's volume are held) ends. None at max:
 * none with no limit, nor while AirPlay lifts it to 100 (airplay.c). */
void limit_mark(canvas_t *canvas, unsigned color, int x, int w, int y, int max) {
    if (g_maxvolume < max) vol_mark(canvas, color, x + w * g_maxvolume / max, y);
}

/* Classic's page dots back where the volume's number was (vol_paint), if their window still holds
 * them. */
static void dots_back(void) {
    widget_t *dots = st.np_win ? widget_lookup(st.np_win, "slide_indicator1", 1) : (void *)0;
    if (dots && dots == vd.vol_dots) {
        widget_set_visible(dots, 1, 0);
        widget_invalidate_force(st.np_win, (void *)0);
    }
    vd.vol_dots = (void *)0;
}

/* Stock's slider invalidation is unreliable. Compare levels here every VOL_POLL_MS, since a
 * partial paint (such as a spinning cover) can miss the bar or its number. */
static int vol_poll(const void *info) {
    widget_t *top = window_manager_get_top_window(window_manager());
    widget_t *vol = top && top == vd.vol_dialog ? widget_lookup(top, "slider_vol", 1) : (void *)0;
    if (!vol) {
        vd.vol_timer = 0;
        vd.vol_dialog = (void *)0;
        dots_back();
        return 0; /* RET_OK: removed */
    }
    int level = widget_get_prop_int(vol, "value", 0);
    if (level != vd.vol_drawn) {
        vd.vol_drawn = level;
        widget_invalidate_force(top, (void *)0);
    }
    return 8; /* RET_REPEAT */
}

/* The part of w a volume of level fills, of max (0 with no max). */
static int vol_part(int w, int level, int max) {
    return max > 0 ? w * clamp_step(0, max, level) / max : 0;
}

/* A moved bar and times can be far apart. Restore just their boxes so the
 * volume does not erase the artwork or labels between them. */
static void clear_box(widget_t *top, canvas_t *canvas, const rect_t *r) {
    canvas_fill_rect(canvas, r->x, r->y, r->w, r->h);
    theme_pictures_volume(top, canvas, r);
}

/* Classic's panel in area: the rows painter's gloss between two speakers. */
static void vol_gloss(widget_t *top, canvas_t *canvas, const rect_t *area, int level, int max) {
    int L = ipod_light(), bx = 68, bw = 243, y = 271;
    paint_panel(top, canvas, area, "classic_light_panel_shadow", 0);
    paint_rows_bar(canvas, bx, y, bw, 17, vol_part(bw, level, max));
    limit_mark(canvas, RGBA(scheme()->ink), bx, bw, y + 17, max);
    paint_art(top, canvas, L ? "classic_light_spk_quiet_l" : "classic_light_spk_quiet_d", 52,
              y + 2);
    paint_art(top, canvas, L ? "classic_light_spk_loud_l" : "classic_light_spk_loud_d", 317, y + 2);
}

/* The flat panel in area: the toast's box, a thin white bar between two white speakers. */
static void vol_flat(widget_t *top, canvas_t *canvas, rect_t *area, int level, int max) {
    rect_t track = { area->x + 40, area->y + area->h / 2 - 2, area->w - 92, 4 }, on = track;
    on.w = vol_part(track.w, level, max);
    if (on.w && on.w < 4) on.w = 4; /* the least it shows is its own round ends */
    if (card_theme_glass()) {
        glass_panel(top, canvas, area, area->h / 2);
        --track.y;
        track.h = 6;
        glass_track(canvas, &track, on.w, flat_on());
    } else {
        flat_box(canvas, area, TOAST_RGBA, 12);
        round_fill(canvas, &track, 0x6b6b6b, 2);
        if (on.w) round_fill(canvas, &on, 0xffffff, 2);
    }
    limit_mark(canvas, RGBA(0xffffff), track.x, track.w, track.y + track.h, max);
    paint_art(top, canvas, FLAT_ART "spk_quiet", area->x + 16, area->y + 17);
    paint_art(top, canvas, FLAT_ART "spk_loud", area->x + area->w - 38, area->y + 17);
}

/* The volume as a percentage where the page dots are: they are hidden, not papered over,
 * since the art's reflection runs under them, and vol_poll (the restore's only way back, so
 * not without it) repaints the page without them: a paint's own invalidate is lost. */
static void vol_percent(widget_t *top, canvas_t *canvas, int px, int level, int max) {
    unsigned s[4], k; /* "100%" */
    widget_t *dots = widget_lookup(st.np_win, "slide_indicator1", 1);
    if (!dots || !vd.vol_timer) return;
    if (dots != vd.vol_dots && !card_dots_hidden()) {
        if (!widget_get_visible(dots)) return;
        widget_set_visible(vd.vol_dots = dots, 0, 0);
        vd.vol_drawn = -1;
        return;
    }
    int dy = I(st.np_win, W_Y) - I(top, W_Y), cent = np_centred();
    if (!px) px = cent ? NP_CENT_PCT_PX : VOL_PCT_PX;
    int y = dy + I(P(dots, W_PARENT), W_Y) + I(dots, W_Y) + I(dots, W_H) / 2;
    rect_t pct = { 0, y - px / 2 - (cent ? 0 : 2), I(st.np_win, W_W), px + 4 };
    pct.y = clamp_step(dy, dy + I(st.np_win, W_H) - pct.h, pct.y);
    k = put_num(s, (unsigned)vol_part(100, level, max));
    s[k++] = '%';
    /* White, which the text setter (ui_ink) flips to the ink on Light Mode's paper, as the
     * image hook flips the speakers: flipped here too, it came back white on white. */
    draw_centred(canvas, s, k, &pct, px, RGBA(0xffffff));
}

#define VOL_CL_X 28 /* Classic's and the flat panel: its ring and corners clear the glass */
/* The volume, drawn by stock's dialog/volume_dialog itself: transparent and full-screen (its
 * dimming highlight removed at build time, tools/ipod.py), it opens on the wheel's volume and
 * sets its slider_vol. Over Now Playing, as on an iPod classic, the band from the progress bar to
 * the times shows the volume bar and "Volume N" on the page; with Classic's times beside
 * its bar, the bar shows the volume between the iPod's speakers in the times' place (vol_end) and
 * "N%" takes the page dots' place until vol_poll finds the dialog gone. Over any other window
 * (Quick Settings included) a VOL_PANEL_* rounded panel in the fast-scroll letter's style holds a
 * pill bar and the number alone; Classic's, VOL_CL_X in, the rows painter's gloss between two
 * speakers; the flat one's (VOL_FLAT), as wide, the toast's box in both halves with a thin white
 * bar between two white speakers. Over the flat look's Quick Settings it is that page's bar
 * (quick_vol_flat). slider_vol and label_vol are hidden, and slider_vol is moved onto the area
 * drawn, so stock's partial repaints land on it; vol_poll catches the changes those miss. */
void vol_paint(widget_t *top, canvas_t *canvas) {
    widget_t *wm = window_manager();
    void *lcd = P(canvas, CANVAS_LCD);
    if (!lcd || tk_strcmp(widget_get_prop_str(top, "name", ""), "volume_dialog")) return;
    unsigned n = widget_count_children(wm);
    widget_t *vol = widget_lookup(top, "slider_vol", 1),
             *label = widget_lookup(top, "label_vol", 1);
    if (n < 2 || !vol) return;
    widget_t *under = widget_get_child(wm, n - 2);
    int np = under == st.np_win && st.np_slider && st.np_elapsed;
    int art = under && under == st.bc[2]; /* full-screen art always gets the numbered panel */
    const theme_t *T = theme();
    int gloss = !np && !art && T->painter[PAINT_VOLUME] == VOL_CLASSIC_LIGHT,
        /* On either lock layout use the numbered panel instead of the flat speakers. */
        flat = !np && !art && T->painter[PAINT_VOLUME] == VOL_FLAT &&
               (!under || tk_strcmp(widget_get_prop_str(under, "name", ""), "saverscreen_page"));
    /* over the flat Quick Settings: its bar's card, how far down from the dialog */
    widget_t *qs = !np && qs_flat() ? under : (void *)0;
    if (qs && tk_strcmp(widget_get_prop_str(qs, "name", ""), "statusbar_dialog")) qs = (void *)0;
    int qs_dy = qs ? I(qs, W_Y) - I(top, W_Y) : 0;
    rect_t area, bar, text, lo, hi, progress;
    int beside = 0, custom = 0, px = np ? card_volume_px() : VOL_PANEL_PX;
    if (np) {
        widget_t *slider = st.np_slider, *times = st.np_elapsed;
        int dy = I(st.np_win, W_Y) - I(top, W_Y), y = dy + I(slider, W_Y),
            bh = widget_get_prop_int(slider, "bar_size", 8), ty = dy + I(times, W_Y);
        bar = (rect_t){ I(slider, W_X), y + (I(slider, W_H) - bh) / 2, I(slider, W_W), bh };
        text = (rect_t){ 0, ty, I(st.np_win, W_W), I(times, W_H) };
        area = (rect_t){ 0, y, text.w, ty + text.h - y };
        /* Classic's times share the bar's rows: their boxes, and the bar with its reflection */
        beside = np_beside();
        progress = bar;
        custom = card_rules_vol(&bar, dy) || card_rules_bar_moved();
        if (beside || custom) {
            lo = (rect_t){ I(times, W_X), ty, I(times, W_W), text.h };
            widget_t *remain = st.np_remain;
            hi = remain ? (rect_t){ I(remain, W_X), dy + I(remain, W_Y), I(remain, W_W),
                                    I(remain, W_H) }
                        : lo;
            /* A card theme can place both times beside progress. Use the speakers here
             * without letting np_fit_due refit the theme's track. */
            if (!beside && remain && card_volume_beside())
                beside = lo.y < progress.y + bh && lo.y + lo.h > progress.y &&
                         hi.y < progress.y + bh && hi.y + hi.h > progress.y;
        }
        if (!beside && px > text.h) {
            text.y = clamp_step(dy, dy + I(st.np_win, W_H) - px - 2, ty + (text.h - px - 2) / 2);
            text.h = px + 2;
            area.h = text.y + text.h - y;
        }
        if (custom) {
            /* The touch: 12 to 44 rows each way from the bar's middle, as far as the number's row.
             * A theme's times can be anywhere, and over the whole page a swipe set the volume. */
            int from = bar.y + bar.h / 2 - 44, to = from + 56;
            from += clamp_step(0, 32, text.y - from);
            to += clamp_step(0, 32, text.y + text.h - to);
            area = (rect_t){ bar.x, from, bar.w, to - from };
        } else if (beside) {
            int end = bar.y + bh + SCRUB_REFLECT_ROWS;
            area.y = ty < bar.y ? ty : bar.y;
            area.h = (ty + text.h > end ? ty + text.h : end) - area.y;
        }
    } else if (qs) {
        area = qs_bar_card;
        area.y += qs_dy;
    } else {
        int ax = gloss || flat || card_theme_glass() ? VOL_CL_X : VOL_PANEL_X;
        area = (rect_t){ ax, VOL_PANEL_Y, I(top, W_W) - 2 * ax, VOL_PANEL_H };
        int x = area.x + VOL_PANEL_PAD, bw = area.w - 2 * VOL_PANEL_PAD - VOL_PANEL_TEXT;
        bar = (rect_t){ x, area.y + (area.h - VOL_PANEL_BAR) / 2, bw, VOL_PANEL_BAR };
        text = (rect_t){ x + bw, area.y, VOL_PANEL_TEXT, area.h };
    }
    if (I(vol, W_Y) != area.y || I(vol, W_H) != area.h || I(vol, W_W) != area.w)
        widget_move_resize(vol, area.x, area.y, area.w, area.h);
    widget_set_visible(vol, 0, 0);
    if (label) widget_set_visible(label, 0, 0);
    int max = widget_get_prop_int(vol, "max", 100), level = widget_get_prop_int(vol, "value", 0);
    vd.vol_dialog = top;
    if (!vd.vol_timer) {
        vd.vol_drawn = level;
        vd.vol_timer = timer_add(vol_poll, (void *)0, VOL_POLL_MS);
    } else if (level != vd.vol_drawn)
        vd.vol_drawn = -1; /* this paint may show a step the wheel undoes before the next poll */
    if (!beside || px < 0) dots_back();
    unsigned fill = (unsigned)I(lcd, LCD_FILL_COLOR);
    if (qs || gloss || flat) { /* no number */
        if (qs)
            quick_vol_flat(top, canvas, qs_dy, level, max);
        else if (gloss)
            vol_gloss(top, canvas, &area, level, max);
        else
            vol_flat(top, canvas, &area, level, max);
        stock_canvas_set_fill_color(canvas, fill);
        return;
    }
    int w = vol_part(bar.w, level, max);
    if (np) ground_fill(canvas, np_ground(), 255);
    if (beside || custom) {
        clear_box(top, canvas, &lo);
        if (st.np_remain) clear_box(top, canvas, &hi);
        /* Centred's track is translucent. A moved volume bar can leave progress uncovered. */
        if (card_theme_glass()) {
            progress.y -= (20 - progress.h) / 2;
            progress.h = 20;
            clear_box(top, canvas, &progress);
        } else if (custom || np_centred())
            clear_box(top, canvas, &progress);
        else if (playing_blur()) { /* Remove the progress reflection under the volume's. */
            progress.y += progress.h;
            progress.h = SCRUB_REFLECT_ROWS;
            theme_pictures_volume(top, canvas, &progress);
        }
    } else if (np) {
        clear_box(top, canvas, &area);
    } else {
        /* unsigned, as draw_letter's: 0xd9 << 24 is past INT_MAX */
        if (card_theme_glass())
            glass_panel(top, canvas, &area, area.h / 2);
        else
            fill_box(canvas, &area, ((unsigned)LETTER_ALPHA << 24) | FILL_RGB, LETTER_RADIUS);
    }
    /* Pills, like the progress capsule: a non-zero fill is at least round, never a sliver. Over
     * Classic's Now Playing, its own bar. */
    if (card_theme_glass()) {
        bar.y += (bar.h - 6) / 2;
        bar.h = 6;
        glass_track(canvas, &bar, w, flat_on());
    } else if (!np || st.np_open_layout != NP_IPOD ||
               !ipod_bar(canvas, bar.x, bar.y, bar.w, w, 0, playing_blur() != 0)) {
        fill_box(canvas, &bar,
                 np && np_centred() ? NP_CENT_TRACK : RGBA(np ? TRACK_COLOR : VOL_PANEL_TRACK),
                 bar.h / 2);
        rect_t on = { bar.x, bar.y, w < bar.h ? bar.h : w, bar.h };
        if (on.w > bar.w) on.w = bar.w;
        /* Over Now Playing it is the progress bar's own: the accent's fill */
        if (w) fill_box(canvas, &on, RGBA(np ? accent_tone(TONE_LIGHT) : 0xffffff), bar.h / 2);
    }
    /* Classic's times' paper under the bar, else the times' own colour in a theme that gives one,
     * or the band's or panel's white, as the setter shows it */
    unsigned ink = np ? card_volume_ink() : 0, own = RGBA(ink & 0xffffff);
    limit_mark(canvas,
               beside ? RGBA(scheme()->ink)
               : ink  ? own
                      : ui_ink(0xffffffffu),
               bar.x, bar.w, bar.y + bar.h, max);
    stock_canvas_set_fill_color(canvas, fill);
    if (beside) {
        vol_end(top, canvas, "classic_light_vol_lo", lo.x + lo.w, 1, &bar);
        vol_end(top, canvas, "classic_light_vol_hi", hi.x, 0, &bar);
        if (px >= 0) vol_percent(top, canvas, px, level, max);
        return;
    }
    if (px < 0) return; /* volume font 0 leaves just the track */
    unsigned s[40], k = 0;
    if (np) k = wide_text(s, 32, tr("Volume")), s[k++] = ' ';
    k += put_num(s + k, (unsigned)clamp_step(0, 999, level));
    unsigned raw = ui_ink_raw(st.raw_ink | !!ink);
    draw_centred(canvas, s, k, &text, px ? px : NP_TIMES_PX, ink ? own : 0xffffffff);
    ui_ink_raw(raw);
}
