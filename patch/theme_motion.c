/* A picked theme's motion (FORMAT.md, Motion): its fade, blink, grow and motion lines, and one
 * timer that moves Now Playing's frames over playing.png, the selected row's text colour and size
 * on a wheel step and the selection tile's blink. A theme without the lines starts no timer. A
 * paint starts it; it ends itself once nothing moves. It keeps widgets only to compare, never to
 * read, and repaints rectangles of the top window, fetched fresh each time. */
#include "navigation.h"

#define TM_ROWS 4        /* the most rows a motion.png may have */
#define TM_TICK_MS 40    /* the timer */
#define TM_LOOP_MS 80    /* a loop row's frame */
#define TM_ONCE_MS 120   /* a once row's frame */
#define TM_TURN_MS 1000  /* a once row starts each second of play, in turn */
#define TM_IDLE_MS 15000 /* the blink stops this long after the last input */

enum { TM_LOOP, TM_ONCE, TM_STATE };

/* l, the lines (theme_motion_clear's): fade and blink in ms, cell the frames' side, each row its
 * frames, mode, places 0 (none), 1 or 2, and xy each place's top left in playing.png.
 * pic, play: motion.png and playing.png, theme_pictures.c's, held for the run (pic 0: no motion);
 * blink: l's while select.png and select2.png are there. loop, once: each kind's clock of play, in
 * ms; last: the last tick's time; frame: each row's; once_n: the once rows; off: the blink's half
 * last repainted; busy: a once row's run under way (np_tick's). list, win: the selected row's
 * surface and window; sel its id, left the id a fade takes back, left_w that id's widget in this
 * paint (all compared, never read). sel_r, list_r: the selected row and its surface, in the
 * window's coordinates. l.grow: the grow line's px. */
static struct {
    struct {
        unsigned short fade, blink, grow;
        unsigned char cell, frames[TM_ROWS], mode[TM_ROWS], places[TM_ROWS];
        short xy[TM_ROWS][4];
    } l;
    unsigned *pic, *play;
    unsigned timer, last, loop, once, blink, once_n;
    unsigned char frame[TM_ROWS], places[TM_ROWS], off, busy, interval;
    int sel, left;
    widget_t *list, *win, *left_w;
    rect_t sel_r, list_r;
} tm __attribute__((section(".scratch")));
unsigned theme_fade_at __attribute__((section(".scratch")));

/* w's n bytes as one of the lines' words: 0 fade, 1 blink, 2 grow, 3 motion, 4 cell, 5 loop,
 * 6 once, 7 state; else -1 */
static int word(const char *w, unsigned n) {
    static const char words[][7] = { "fade", "blink", "grow", "motion",
                                     "cell", "loop",  "once", "state" };
    for (int i = 0; i < 8; ++i)
        if (!strncmp(w, words[i], n) && !words[i][n]) return i;
    return -1;
}
/* card_rule_line, a line's words (k in all; w[i] n[i] bytes, the first 8 kept), as a rule's whole
 * numbers (card_whole): fade MS (40 to 200), blink MS (200 to 2000), motion cell N (8 to 48) and
 * motion R loop|once|state N X Y [X Y] (R under TM_ROWS; N 2 to 16, once 2 to 9, state 2; X 0 to
 * 374, Y 0 to 293) into tm.l, the last of each, and of each row, winning; a line out of shape or
 * bounds is skipped. And grow PX, 1 to 16. 1 for one of the four verbs, taken or not; 0 else. */
int theme_motion_words(const char *const *w, const unsigned *n, unsigned k) {
    int v[8], verb = word(w[0], n[0]);
    if ((unsigned)verb > 3) return 0;
    for (unsigned i = 1; i < 8; ++i)
        if (i >= k || !card_whole(w[i], n[i], v + i)) v[i] = -1;
    if (verb < 3) { /* fade MS, blink MS, grow PX */
        static const short lo[] = { 40, 200, 1 }, hi[] = { 200, 2000, 16 };
        unsigned short *to[] = { &tm.l.fade, &tm.l.blink, &tm.l.grow };
        if (k == 2 && v[1] >= lo[verb] && v[1] <= hi[verb]) *to[verb] = (unsigned short)v[1];
        return 1;
    }
    if (k == 3 && word(w[1], n[1]) == 4) {
        if (v[2] >= 8 && v[2] <= 48) tm.l.cell = (unsigned char)v[2];
        return 1;
    }
    static const unsigned char most[] = { 16, 9, 2 };
    int r = v[1], mode = k == 6 || k == 8 ? word(w[2], n[2]) - 5 : -1;
    if ((unsigned)r >= TM_ROWS || (unsigned)mode > TM_STATE || v[3] < 2 || v[3] > most[mode])
        return 1;
    for (unsigned i = 4; i < k; i += 2)
        if ((unsigned)v[i] > 374 || (unsigned)v[i + 1] > 293) return 1;
    tm.l.frames[r] = (unsigned char)v[3], tm.l.mode[r] = (unsigned char)mode;
    tm.l.places[r] = (unsigned char)(k / 2 - 2);
    for (int i = 0; i < 4; ++i) tm.l.xy[r][i] = (short)v[4 + i];
    return 1;
}
/* card_theme.c's drop: no lines. Only before the first frame, so no timer runs. */
void theme_motion_clear(void) { memset(&tm.l, 0, sizeof tm.l); }
/* tp_pic, its pictures read: motion.png (m) and playing.png (play), 0 none, and whether select.png
 * and select2.png are there. A row motion.png can't hold is dropped, every row without playing.png
 * or a cell line, and motion.png with no row left, so no timer runs with nothing to move; the
 * blink needs the two tiles. Keep the lines intact for a switch back to the other sheet.
 * ponytail: a pick's copies are made only at a pick and an App Store update, so a pick made under
 * firmware without motion has neither copy and stays still until picked again or updated. */
void theme_motion_pictures(unsigned *m, unsigned *play, int select2) {
    int c = tm.l.cell, rows = 0;
    tm.once_n = 0;
    memcpy(tm.places, tm.l.places, sizeof tm.places);
    tm.pic = m && play && c ? m : (void *)0, tm.play = play;
    tm.blink = select2 ? tm.l.blink : 0;
    for (int r = 0; r < TM_ROWS; ++r) {
        if (!tm.pic || (r + 1) * c > (int)m[1] || tm.l.frames[r] * c > (int)m[0]) tm.places[r] = 0;
        rows |= tm.places[r];
        tm.once_n += tm.places[r] && tm.l.mode[r] == TM_ONCE;
    }
    if (!rows) tm.pic = (void *)0;
}
/* The top window, the screen lit; else 0. */
static widget_t *lit_top(void) {
    return g_backlight_status ? window_manager_get_top_window(window_manager()) : (void *)0;
}
/* Now Playing's art stays visible directly under its volume band. Only follow st.np_slide
 * while that window is live and the window manager is still. */
static int on_art(widget_t *top) {
    if (!top || !st.np_win) return 0;
    widget_t *wm = window_manager();
    return (top == st.np_win || top == vol_band(wm)) && !window_manager_is_animating(wm) &&
           card_playing_layout() && !(st.np_slide && widget_get_prop_int(st.np_slide, "value", 0));
}
static int tick(const void *unused);
/* Keep the fastest requested pace while an interaction runs. A playhead
 * alone needs far fewer wakeups than the brief glide or release. */
int theme_motion_arm(unsigned ms) {
    if (tm.timer && ms < tm.interval) stop_timer(&tm.timer);
    if (!tm.timer) {
        tm.last = time_now_ms();
        tm.interval = (unsigned char)ms;
        tm.timer = timer_add(tick, 0, ms);
    }
    return tm.timer != 0;
}
static void arm(void) { theme_motion_arm(TM_TICK_MS); }
/* Row r's place k (0, or 2 for its second) in w: a cell from playing.png's top left as tp_draw
 * centres it, in w's coordinates. */
static rect_t place(widget_t *w, int r, int k) {
    int c = tm.l.cell;
    return (rect_t){ (I(w, W_W) - (int)tm.play[0]) / 2 + tm.l.xy[r][k],
                     (I(w, W_H) - (int)tm.play[1]) / 2 + tm.l.xy[r][k + 1], c, c };
}
/* Now Playing's frames, dt ms on (late ticks catch up): a loop row on a clock of play time, a once
 * row on its own, which also runs to the end of a run after a Pause, a run starting only while a
 * song plays (a late tick can pass from one row's run into the next's). A state row follows Play
 * even on the last tick at Pause. Repaint only changed cells. 1 while something must move. */
static int np_tick(widget_t *top, unsigned dt) {
    if (!tm.pic || !on_art(top)) return 0;
    int playing = mclGetPlayStatus() == 2, still = pod_value(POD_REDUCE_MOTION), state = 0,
        moving = playing || tm.busy;
    if (playing) tm.loop += dt;
    if (moving) tm.once += dt;
    tm.busy = 0;
    for (int r = 0, j = 0; r < TM_ROWS; ++r) {
        int n = tm.l.frames[r], f;
        if (!tm.places[r]) continue;
        if (tm.l.mode[r] == TM_STATE)
            f = playing, state = 1;
        else if (still) /* Reduce Motion: the first frame */
            f = 0;
        else if (tm.l.mode[r] == TM_LOOP)
            f = (int)(tm.loop / TM_LOOP_MS % (unsigned)n);
        else {
            int s = (int)(tm.once % (TM_TURN_MS * tm.once_n)) - TM_TURN_MS * j++,
                run = playing || tm.frame[r];
            f = run && s >= 0 && s < TM_ONCE_MS * (n - 1) ? 1 + s / TM_ONCE_MS : 0;
            tm.busy |= f != 0;
        }
        if (f == tm.frame[r]) continue;
        tm.frame[r] = (unsigned char)f;
        for (int k = 0; k < 2 * tm.places[r]; k += 2) {
            rect_t d = place(st.np_win, r, k);
            widget_invalidate_force(st.np_win, &d);
        }
    }
    return moving && (!still || state);
}
/* theme_pictures_paint, Now Playing's art page after playing.png: each row's frame at its places,
 * so a stopped row shows where it stopped; and the timer started while a row must move (Play, a
 * wake's repaint, the page back on top). */
void theme_motion_paint(widget_t *w, canvas_t *canvas, int page, int shift) {
    if (!tm.pic) return;
    int playing = mclGetPlayStatus() == 2, still = pod_value(POD_REDUCE_MOTION), watch = !still;
    for (int r = 0, c = tm.l.cell; r < TM_ROWS; ++r)
        for (int k = 0; k < 2 * tm.places[r]; k += 2) {
            /* Show the live state even before the first tick. A partial paint can reach only
             * part of a cell, so mark it for the tick (2 matches neither state), even if
             * playback switches back before then. */
            if (tm.l.mode[r] == TM_STATE)
                watch = 1; /* Play/Pause still changes with Reduce Motion on. */
            else if (still)
                tm.frame[r] = 0;
            int f = tm.l.mode[r] == TM_STATE ? playing : tm.frame[r];
            if (f != tm.frame[r]) tm.frame[r] = 2;
            rect_t src = { f * c, r * c, c, c }, dst = place(w, r, k);
            /* On the way back, only frames on the moving picture can show before page 0. */
            if (!theme_pictures_slides(tm.l.xy[r][k], tm.l.xy[r][k + 1])) {
                if (page) continue;
            } else if (shift) {
                dst.x += shift;
                if (dst.x < 0) src.x -= dst.x, src.w += dst.x, dst.w += dst.x, dst.x = 0;
                if (dst.x + dst.w > I(w, W_W)) src.w = dst.w = I(w, W_W) - dst.x;
                if (dst.w <= 0) continue;
            }
            canvas_draw_image(canvas, tm.pic, &src, &dst);
        }
    if ((tm.busy || (playing && watch)) && on_art(lit_top())) arm();
}
/* The blink's half now: 1 select2.png's, every other MS from MS after the last input
 * (st.last_input, ringnav_input's stamp: a key, a wheel tick or a touch) to TM_IDLE_MS after it, so
 * it is solid while the wheel turns and for MS after; 0 select.png's; -1 no blink, or TM_IDLE_MS
 * gone. */
int theme_motion_off(void) {
    unsigned b = tm.blink, t = time_now_ms() - st.last_input;
    return !b || t >= TM_IDLE_MS || pod_value(POD_REDUCE_MOTION) ? -1 : t >= b && (t / b & 1);
}
/* paint_selection, the selected row painted (r on w's canvas; st.sel_row its index in g_menu,
 * st.sel_accent the widget its ink follows): where it is, for the blink and the fade. On the same
 * surface a row of another id starts a fade, the last id taken back, and another surface ends one,
 * so no other list paints a row mixed. And that id's widget in this paint, if it is on screen:
 * rows are pooled, so an id's widget changes as the list moves.
 * ponytail: a second step within a fade snaps the earlier row; a touch hides the selection without
 * reaching here, so the first step after one fades back the row selected before it; a list made at
 * a freed one's address reads as the same surface, so its first paint can fade a row in; a blink
 * runs the timer on a surface that draws no tile too (a grid, Minimal's Home). */
void theme_motion_row(widget_t *w, canvas_t *canvas, const rect_t *r) {
    if (!(tm.l.fade | tm.blink | tm.l.grow)) return;
    widget_t *win = window_of(w), *at = g_menu.at[st.sel_row];
    if (!win) return;
    /* the canvas's origin is on the screen: the rects are kept in the window's coordinates */
    int x = I(canvas, CANVAS_X) - I(win, W_X), y = I(canvas, CANVAS_Y) - I(win, W_Y),
        id = g_menu.id[st.sel_row];
    if (w != tm.list)
        theme_fade_at = 0;
    else if (tm.l.fade && st.sel_accent && id != tm.sel && !pod_value(POD_REDUCE_MOTION))
        tm.left = tm.sel, theme_fade_at = time_now_ms() | 1, arm();
    tm.list = w, tm.win = win, tm.sel = id, tm.left_w = (void *)0;
    for (int k = 0; theme_fade_at && k < g_menu.n; ++k)
        if (g_menu.id[k] == tm.left && k != st.sel_row)
            tm.left_w = st.sel_accent == at ? g_menu.at[k] : P(g_menu.at[k], W_PARENT);
    tm.sel_r = (rect_t){ x + r->x, y + r->y, r->w, r->h };
    tm.list_r = (rect_t){ x, y, I(w, W_W), I(w, W_H) };
    if (theme_motion_off() >= 0) arm(); /* a blink: the tick ends it unless lit and in front */
    /* grow: on Home, the selected row grow px up by the fade's time gone (at once with no fade),
     * the row it takes back as much down, every other row at its size (card_rules_grow); each the
     * row its ink follows, as left_w: on Home's lists the tap image's parent, holding its label */
    unsigned f = tm.l.fade, t = theme_fade_at ? (time_now_ms() | 1) - theme_fade_at : f;
    int g = tm.l.grow, up = t < f ? g * (int)t / (int)f : g;
    for (int k = 0; g && home_menu(win) && k < g_menu.n; ++k)
        card_rules_grow(st.sel_accent == at ? g_menu.at[k] : P(g_menu.at[k], W_PARENT),
                        k == st.sel_row                            ? up
                        : theme_fade_at && g_menu.id[k] == tm.left ? g - up
                                                                   : 0);
}
/* ringnav_style_color while a fade runs, stock's text colour *c (a color_t) in the row it brings in
 * or the row it takes back: mixed between the colour that text has on a row not selected and ink
 * (the selected row's, 0xRRGGBB) by the fade's time gone, c's alpha kept; 1, else 0 (another row).
 * The unselected colour is a card page's: stock's grey as the stated muted, else accent_map's flip.
 * ponytail: a base's own muted grey, with no muted line, is left out; that text starts from the
 * flip and snaps to the muted grey as the fade ends. The row's images (a chevron, a switch) take
 * their colour as they load, so they snap. */
int theme_motion_ink(unsigned *c, unsigned ink) {
    int in = painting_in(st.sel_accent);
    if (!in && !painting_in(tm.left_w)) return 0;
    unsigned from = *c, f = tm.l.fade, t = (time_now_ms() | 1) - theme_fade_at; /* as stamped */
    if (!card_theme_muted(&from)) from = accent_map(*c, accent(), TONE_LIGHT);
    t = t < f ? t : f;
    *c = (*c & 0xff000000u) | mix(from, RGBA(ink), (int)(in ? t : f - t), (int)f);
    return 1;
}
/* The one timer, each TM_TICK_MS: Now Playing's frames, the fade and the blink, each on the time
 * gone (a pass that idles makes a tick late; two ticks at most, after a stall). The fade repaints
 * its surface while it runs and once at its end, every row of it, as the row it takes back may be
 * anywhere a scroll moved it; the blink the selected row as its half changes, while the screen is
 * lit and its window in front. Once none needs it it ends itself; a paint starts it again
 * (theme_motion_paint, theme_motion_row).
 * ponytail: the fade repaints the whole surface, 3 or 4 times a step; the two rows alone (bounds(),
 * exported) would be less. With the UI loop idling a tick is up to 25 ms late, so a frame holds 80
 * to 105 ms; ui_loop.c's np_animating would keep stock's 8 ms pace, at the visualizer's cost. */
static int tick(const void *unused) {
    unsigned now = time_now_ms(), dt = now - tm.last;
    widget_t *top = lit_top();
    int front = top && top == tm.win, half = theme_motion_off(),
        more = np_tick(top, dt < 2 * TM_TICK_MS ? dt : 2 * TM_TICK_MS) | (half >= 0 && front);
    tm.last = now;
    if (theme_fade_at) {
        if ((now | 1) - theme_fade_at >= tm.l.fade)
            theme_fade_at = 0;
        else
            more = 1;
        if (front) widget_invalidate_force(top, &tm.list_r);
    }
    if ((half > 0) != tm.off) {
        tm.off = half > 0;
        if (front) widget_invalidate_force(top, &tm.sel_r);
    }
    if (card_theme_glass()) {
        unsigned ms = glass_tick(top, now);
        if (more && (!ms || TM_TICK_MS < ms)) ms = TM_TICK_MS;
        if (ms && ms != tm.interval) {
            tm.timer = 0;
            theme_motion_arm(ms);
            return 7; /* the slower timer takes over */
        }
        more = ms != 0;
    }
    if (!more) tm.timer = 0;
    return more ? 8 : 7; /* RET_REPEAT, RET_REMOVE */
}
