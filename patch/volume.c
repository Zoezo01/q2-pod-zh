/* The volume panel: stock's volume dialog, drawn over Now Playing's times or on its own. */
#include "navigation.h"

/* The dialog vol_paint last drew, its value and the redraw timer; the page dots and clear-mode
 * Now Playing widgets it hid. */
static struct {
    widget_t *vol_dialog, *vol_dots, *vol_hid[3];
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

/* Now Playing's progress bar and times back after a volume clear overlay (vol_paint). */
static void np_clear_back(void) {
    int any = 0;
    for (int i = 0; i < 3; ++i)
        if (vd.vol_hid[i]) {
            if (st.np_win) widget_set_visible(vd.vol_hid[i], 1, 0), any = 1;
            vd.vol_hid[i] = (void *)0;
        }
    if (any && st.np_win) widget_invalidate_force(st.np_win, (void *)0);
}

/* Every VOL_POLL_MS while the dialog vol_paint drew is still on top: a changed volume repaints it
 * whole. Stock's own invalidation of the hidden slider does not reliably reach the screen, so the
 * bar would stop following the wheel after a tick or two. */
static int vol_poll(const void *info) {
    widget_t *top = window_manager_get_top_window(window_manager());
    widget_t *vol = top && top == vd.vol_dialog ? widget_lookup(top, "slider_vol", 1) : (void *)0;
    if (!vol) {
        vd.vol_timer = 0;
        vd.vol_dialog = (void *)0;
        dots_back();
        np_clear_back();
        return 0; /* RET_OK: removed */
    }
    if (widget_get_prop_int(vol, "value", 0) != vd.vol_drawn)
        widget_invalidate_force(top, (void *)0);
    return 8; /* RET_REPEAT */
}

/* The part of w a volume of level fills, of max (0 with no max). */
static int vol_part(int w, int level, int max) {
    return max > 0 ? w * clamp_step(0, max, level) / max : 0;
}

#define VOL_CL_X 28 /* Classic's and the flat panel: its ring and corners clear the glass */
/* The volume, drawn by stock's dialog/volume_dialog itself: transparent and full-screen (its
 * dimming highlight removed at build time, tools/ipod.py), it opens on the wheel's volume and
 * sets its slider_vol. Over Now Playing, as on an iPod classic, the band from the progress bar to
 * the times turns black with a white bar over the track and "Volume N"; with Classic's times beside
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
    int np = widget_get_child(wm, n - 2) == st.np_win && st.np_slider && st.np_elapsed;
    const theme_t *T = theme();
    int gloss = !np && T->painter[PAINT_VOLUME] == VOL_CLASSIC_LIGHT,
        flat = !np && T->painter[PAINT_VOLUME] == VOL_FLAT;
    /* over the flat Quick Settings: its bar's card, how far down from the dialog */
    widget_t *qs = !np && flat_pages() ? widget_get_child(wm, n - 2) : (void *)0;
    if (qs && tk_strcmp(widget_get_prop_str(qs, "name", ""), "statusbar_dialog")) qs = (void *)0;
    int qs_dy = qs ? I(qs, W_Y) - I(top, W_Y) : 0;
    rect_t area, bar, text, lo, hi;
    int beside = 0;
    if (np) {
        widget_t *slider = st.np_slider, *times = st.np_elapsed;
        int dy = I(st.np_win, W_Y) - I(top, W_Y), y = dy + I(slider, W_Y),
            bh = widget_get_prop_int(slider, "bar_size", 8), ty = dy + I(times, W_Y);
        bar = (rect_t){ I(slider, W_X), y + (I(slider, W_H) - bh) / 2, I(slider, W_W), bh };
        text = (rect_t){ 0, ty, I(st.np_win, W_W), I(times, W_H) };
        area = (rect_t){ 0, y, text.w, ty + text.h - y };
        /* Classic's times share the bar's rows: their boxes, and the bar with its reflection */
        beside = np_beside();
        if (beside) {
            lo = (rect_t){ I(times, W_X), ty, I(times, W_W), text.h };
            hi = (rect_t){ I(st.np_remain, W_X), dy + I(st.np_remain, W_Y), I(st.np_remain, W_W),
                           I(st.np_remain, W_H) };
            int end = bar.y + bh + SCRUB_REFLECT_ROWS;
            area.y = ty < bar.y ? ty : bar.y;
            area.h = (ty + text.h > end ? ty + text.h : end) - area.y;
        }
    } else if (qs) {
        area = qs_bar_card;
        area.y += qs_dy;
    } else {
        int ax = gloss || flat ? VOL_CL_X : VOL_PANEL_X;
        area = (rect_t){ ax, VOL_PANEL_Y, I(top, W_W) - 2 * ax, VOL_PANEL_H };
        int x = area.x + VOL_PANEL_PAD, bw = area.w - 2 * VOL_PANEL_PAD - VOL_PANEL_TEXT;
        bar = (rect_t){ x, area.y + (area.h - VOL_PANEL_BAR) / 2, bw, VOL_PANEL_BAR };
        text = (rect_t){ x + bw, area.y, VOL_PANEL_TEXT, area.h };
    }
    if (I(vol, W_Y) != area.y) widget_move_resize(vol, area.x, area.y, area.w, area.h);
    widget_set_visible(vol, 0, 0);
    if (label) widget_set_visible(label, 0, 0);
    int max = widget_get_prop_int(vol, "max", 100), level = widget_get_prop_int(vol, "value", 0);
    vd.vol_dialog = top;
    vd.vol_drawn = level;
    if (!vd.vol_timer) vd.vol_timer = timer_add(vol_poll, (void *)0, VOL_POLL_MS);
    int clear = np && !beside;
    if (!beside) dots_back();
    if (!clear) np_clear_back();
    if (clear && vd.vol_timer) {
        widget_t *under[3] = { st.np_slider, st.np_elapsed, st.np_remain };
        int hid = 0;
        for (int i = 0; i < 3; ++i)
            if (under[i] && under[i] != vd.vol_hid[i] && widget_get_visible(under[i])) {
                widget_set_visible(vd.vol_hid[i] = under[i], 0, 0);
                hid = 1;
            }
        if (hid) {
            vd.vol_drawn = -1;
            return;
        }
    }
    unsigned fill = (unsigned)I(lcd, LCD_FILL_COLOR), s[12] = { 'V', 'o', 'l', 'u', 'm', 'e', ' ' },
             k = np ? 7 : 0;
    if (qs) { /* no number */
        quick_vol_flat(top, canvas, qs_dy, level, max);
        stock_canvas_set_fill_color(canvas, fill);
        return;
    }
    if (gloss) { /* no number */
        int L = ipod_light(), bx = 68, bw = 243, y = 271;
        paint_panel(top, canvas, &area, "classic_light_panel_shadow", 0);
        paint_rows_bar(canvas, bx, y, bw, 17, vol_part(bw, level, max));
        limit_mark(canvas, RGBA(scheme()->ink), bx, bw, y + 17, max);
        paint_art(top, canvas, L ? "classic_light_spk_quiet_l" : "classic_light_spk_quiet_d", 52,
                  y + 2);
        paint_art(top, canvas, L ? "classic_light_spk_loud_l" : "classic_light_spk_loud_d", 317,
                  y + 2);
        stock_canvas_set_fill_color(canvas, fill);
        return;
    }
    if (flat) { /* no number */
        rect_t track = { area.x + 40, area.y + area.h / 2 - 2, area.w - 92, 4 }, on = track;
        on.w = vol_part(track.w, level, max);
        if (on.w && on.w < 4) on.w = 4; /* the least it shows is its own round ends */
        flat_box(canvas, &area, TOAST_RGBA, 12);
        round_fill(canvas, &track, 0x6b6b6b, 2);
        if (on.w) round_fill(canvas, &on, 0xffffff, 2);
        limit_mark(canvas, RGBA(0xffffff), track.x, track.w, track.y + track.h, max);
        paint_art(top, canvas, FLAT_ART "spk_quiet", area.x + 16, area.y + 17);
        paint_art(top, canvas, FLAT_ART "spk_loud", area.x + area.w - 38, area.y + 17);
        stock_canvas_set_fill_color(canvas, fill);
        return;
    }
    int w = vol_part(bar.w, level, max);
    if (beside) { /* paper over the times alone; ponytail: the elapsed time's box also takes the
                   * reflection's faint last rows (internals.md) */
        ground_fill(canvas, np_ground(), 255);
        canvas_fill_rect(canvas, lo.x, lo.y, lo.w, lo.h);
        canvas_fill_rect(canvas, hi.x, hi.y, hi.w, hi.h);
        if (np_centred()) /* and Centred's bar, whose track shows what is under it */
            canvas_fill_rect(canvas, bar.x, bar.y, bar.w, bar.h);
    } else if (np) {
        /* progress bar and times are hidden above so the volume bar floats over the page */
    } else {
        /* unsigned, as draw_letter's: 0xd9 << 24 is past INT_MAX */
        fill_box(canvas, &area, ((unsigned)LETTER_ALPHA << 24) | FILL_RGB, LETTER_RADIUS);
    }
    /* Pills, like the progress capsule: a non-zero fill is at least round, never a sliver. Over
     * Classic's Now Playing, its own bar. */
    if (!np || !ipod_bar(canvas, bar.x, bar.y, bar.w, w, 0)) {
        fill_box(canvas, &bar,
                 np && np_centred() ? NP_CENT_TRACK : RGBA(np ? TRACK_COLOR : VOL_PANEL_TRACK),
                 bar.h / 2);
        rect_t on = { bar.x, bar.y, w < bar.h ? bar.h : w, bar.h };
        /* Over Now Playing it is the progress bar's own: the accent's fill */
        if (w) fill_box(canvas, &on, RGBA(np ? accent_tone(TONE_LIGHT) : 0xffffff), bar.h / 2);
    }
    /* Classic's times' paper under the bar, else the band's or panel's white, as the setter shows
     * it */
    limit_mark(canvas, beside || clear ? RGBA(scheme()->ink) : ui_ink(0xffffffffu), bar.x, bar.w,
               bar.y + bar.h, max);
    stock_canvas_set_fill_color(canvas, fill);
    if (beside) {
        vol_end(top, canvas, "classic_light_vol_lo", lo.x + lo.w, 1, &bar);
        vol_end(top, canvas, "classic_light_vol_hi", hi.x, 0, &bar);
        /* The volume as a percentage where the page dots are: they are hidden, not papered over,
         * since the art's reflection runs under them, and vol_poll (the restore's only way back, so
         * not without it) repaints the page without them: a paint's own invalidate is lost. */
        widget_t *dots = widget_lookup(st.np_win, "slide_indicator1", 1);
        if (!dots || !vd.vol_timer) return;
        if (dots != vd.vol_dots) {
            if (!widget_get_visible(dots)) return; /* another's hiding (none today) stays its */
            widget_set_visible(vd.vol_dots = dots, 0, 0);
            vd.vol_drawn = -1;
            return;
        }
        int dy = I(st.np_win, W_Y) - I(top, W_Y) + I(P(dots, W_PARENT), W_Y);
        int cent = np_centred(), px = cent ? NP_CENT_PCT_PX : VOL_PCT_PX;
        rect_t pct = { 0, dy + I(dots, W_Y) + I(dots, W_H) / 2 - px / 2 - (cent ? 0 : 2),
                       I(st.np_win, W_W), px + 4 },
               clip;
        k = put_num(s, (unsigned)vol_part(100, level, max));
        s[k++] = '%';
        /* White, which the text setter (ui_ink) flips to the ink on Light Mode's paper, as the
         * image hook flips the speakers: flipped here too, it came back white on white. */
        draw_centred(canvas, s, k, &pct, px, RGBA(0xffffff));
        /* A repaint of the bar's rows alone (stock's, or the page's of its times) leaves the old
         * number above them: vol_poll then repaints it whole, so the number follows the bar. */
        canvas_get_clip_rect(canvas, &clip);
        if (clip.y > pct.y || clip.y + clip.h < pct.y + pct.h) vd.vol_drawn = -1;
        return;
    }
    k += put_num(s + k, (unsigned)clamp_step(0, 999, level));
    draw_centred(canvas, s, k, &text, np ? NP_TIMES_PX : VOL_PANEL_PX, 0xffffffff);
}
