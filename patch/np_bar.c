/* Now Playing's bar: Classic's times and bar fitted to the track, the bar's title, the theme's
 * progress bar and its fill. */
#include "navigation.h"

static int bar_bold __attribute__((section(".scratch"))); /* the bar's title set bold (bar_title) */

/* The times' boxes beside the bar, Classic's [0] and Centred's [1] (NP_IPOD_TIME_W*,
 * NP_CENT_TIME_W*, tools/ipod.py and tools/build.py measure them), and the bar's left end with the
 * build's */
static const int time_w[2][3] = { { NP_IPOD_TIME_W1, NP_IPOD_TIME_W2, NP_IPOD_TIME_W },
                                  { NP_CENT_TIME_W1, NP_CENT_TIME_W2, NP_CENT_TIME_W } },
                 bar_x0[2] = { NP_IPOD_BAR_X, NP_CENT_BAR_X };

/* Classic's or Centred's bar's left end for a track sec long: the times' boxes hold "-9:59" under
 * 10:00, "-59:59" under an hour, else "-9:59:59", their outer edges and the gap kept; the bar
 * takes the rest, mirrored. */
static int ipod_bar_x(int sec) {
    const int c = np_centred(), *w = time_w[c];
    if (c && card_theme_glass()) {
        /* The 16 px times keep their outer margins and the art's alignment
         * for a short song. Longer times take space from both ends equally. */
        return NP_CENT_BAR_X + (sec < 600 ? 0 : sec < 3600 ? 8 : 20);
    }
    return bar_x0[c] - w[0] + w[sec < 600 ? 0 : sec < 3600 ? 1 : 2];
}

/* Classic's elapsed and remaining times and bar fitted to a track sec long (ipod_bar_x); unknown
 * (0 or less) leaves them, so the page keeps the build's "-9:59" boxes and widest bar, or the last
 * track's, whose times hold the 0:00 an unknown length shows. Each keeps its y and height and
 * repaints where it was and where it goes, so the caller is outside a paint, which loses its
 * invalidates (#116). */
void ipod_times(widget_t *elapsed, widget_t *remain, widget_t *bar, int sec) {
    const int c = np_centred();
    int glass = c && card_theme_glass();
    if (sec <= 0 && !glass) return;
    int x = ipod_bar_x(sec), tw = x - (bar_x0[c] - time_w[c][0]), bw = 375 - 2 * x;
    if (glass) tw += 6;
    widget_t *w[] = { elapsed, remain, bar };
    const int to[3][2] = { { x - NP_IPOD_TIME_GAP - tw, tw },
                           { x + bw + NP_IPOD_TIME_GAP, tw },
                           { x, bw } };
    for (unsigned i = 0; i < 3; ++i) {
        if (!w[i] || (I(w[i], W_X) == to[i][0] && I(w[i], W_W) == to[i][1])) continue;
        widget_invalidate_force(w[i], (void *)0);
        widget_move_resize(w[i], to[i][0], I(w[i], W_Y), to[i][1], I(w[i], W_H));
        widget_invalidate_force(w[i], (void *)0);
    }
}

/* The remaining time, once after a frame whose paint np_sync wrote it in: its invalidate there is
 * lost with the frame's dirty rects (#116). Minimal's and Modern's sit in the rect the slider's and
 * the elapsed time's repaint takes each second; only times beside the bar (np_beside) need it. */
int remain_due(const void *info) {
    st.np_remain_timer = 0;
    if (st.np_remain) widget_invalidate_force(st.np_remain, (void *)0);
    return 0;
}

/* 1 when Now Playing's times sit on its bar's rows, beside it (Classic's iPod page and every
 * theme's Centred page; the other themes' iPod page puts them under the bar): outside the slider's
 * repaint. */
int np_beside(void) {
    if (!st.np_remain || !st.np_slider || !st.np_elapsed || card_rules_bar_moved()) return 0;
    int bh = widget_get_prop_int(st.np_slider, "bar_size", 8);
    return I(st.np_elapsed, W_Y) < I(st.np_slider, W_Y) + (I(st.np_slider, W_H) + bh) / 2;
}

/* Classic's and Centred's times and bar fitted to the playing track's length (the slider's max),
 * off the paint whose np_sync found them stale. */
int np_fit_due(const void *info) {
    st.np_fit_timer = 0;
    if (np_beside())
        ipod_times(st.np_elapsed, st.np_remain, st.np_slider,
                   widget_get_prop_int(st.np_slider, "max", 0));
    return 0;
}

/* Now Playing's "3 of 12", album and remaining time (slider max less value, stock's seconds, so a
 * drag or scrub previews it). Labels are written only when their source changes; 1 when the
 * remaining time was. Classic's times beside the bar refit when the length's class changes: a
 * seek, a pause or a rate change keeps it. */
int np_sync(widget_t *top) {
    if (!top || top != st.np_win) return 0;
    /* Classic's face fits the shorter title box under the art at the box's height. */
    if (st.np_open_layout != NP_IPOD && classic_pages() && st.np_title)
        st.np_bold =
            font_as(st.np_title, theme()->font[ROLE_NP], I(st.np_title, W_H), ROLE_NP, st.np_bold);
    else
        st.np_bold = np_centred() ? font_as(st.np_title, FONT_BOLD, 0, ROLE_NP, st.np_bold)
                                  : theme_font(st.np_title, ROLE_NP, st.np_bold);
    unsigned at, n;
    void *r = queue_now(&at, &n);
    const char *album = now_tag(r, REC_ALBUM);
    char s[48] = "";
    unsigned pos[2] = { playback_place(at), n }; /* a shuffle's own count */
    unsigned h = hash_bytes(fnv(FNV_SEED, (const unsigned char *)album), (const unsigned char *)pos,
                            sizeof pos);
    if (h != st.np_hash) {
        st.np_hash = h;
        if (r) tk_snprintf(s, sizeof s, tr("%d of %d"), pos[0] + 1, n);
        widget_set_text_utf8(st.np_pos, st.private_session ? tr("Private") : s);
        widget_set_text_utf8(st.np_album, album ? album : "");
        st.np_off = 0;
        stop_timer(&st.np_marquee); /* the next paint restarts it if the album overflows */
    }
    int max = widget_get_prop_int(st.np_slider, "max", 0),
        left = max - widget_get_prop_int(st.np_slider, "value", 0);
    if (max > 0 && !st.np_fit_timer && np_beside() && I(st.np_slider, W_X) != ipod_bar_x(max))
        st.np_fit_timer = timer_add(np_fit_due, (void *)0, 0); /* mid-paint */
    if (left < 0) left = 0;
    if (left == st.np_left) return 0;
    st.np_left = left;
    clock_text(st.np_remain, 1, left);
    /* A moved remaining time can fall outside the slider's repaint too. */
    if (card_rules_bar_moved()) rearm(&st.np_remain_timer, remain_due, 0);
    return 1;
}

/* The page in front: top, or under a pop-up the window it is over, read from the window manager's
 * stack, so a page that went from under a pop-up (the lock screen, opened over Search and closed)
 * is not still the one in front. The scan's dialog counts: it names the bar it covers. */
widget_t *bar_page(widget_t *top) {
    widget_t *wm = window_manager();
    unsigned i = widget_count_children(wm);
    while (top && top != st.msg_win && tk_strcmp(widget_get_type(top), "window"))
        top = i ? widget_get_child(wm, --i) : (void *)0;
    return top;
}

/* Classic's bar with the clock beside its title: the title's box w, cut to end STATUS_GAP (4 px,
 * the bar's space between its items) short of the widest clock, four of its face's widest digit and
 * a colon (clock_show's two forms beside a title), centred in label_clock as stock centres it, so a
 * name cut to fit has its ellipsis clear of the clock. Only a pick's face (theme_fonts.c) drawing
 * the digits draws them wider than Classic's face, whose widest clock starts 4.75 px past the
 * title's text as built (tools/ipod.py status_metrics): w without one. */
static int clock_room(widget_t *clock, int w) {
    canvas_t *canvas = widget_get_canvas(clock);
    if (!canvas || !picked_face((const font_t *)"classic-light", '0')) return w;
    canvas_set_font(canvas, "classic-light", theme()->font_px[ROLE_BAR]); /* the clock's (asset) */
    unsigned c = ':';
    float digit = 0, colon = canvas_measure_text(canvas, &c, 1);
    for (c = '0'; c <= '9'; ++c) {
        float d = canvas_measure_text(canvas, &c, 1);
        if (d > digit) digit = d;
    }
    /* the title's text ends 2 px inside its box (hscroll_label's margin) */
    int text = (int)(4 * digit + colon + 0.5f),
        room = I(clock, W_X) + (I(clock, W_W) - text) / 2 - STATUS_GAP - I(st.bar_title, W_X) + 2;
    return room < 0 ? 0 : room < w ? room : w;
}

/* Only on Home uses the wordmark's left edge. Split Home keeps the clock
 * on the artwork side. Restore its original box on leaving Home. */
static void home_clock(widget_t *bar, int left, int right) {
    static int centre, was;
    int side = left ? 1 : right ? 2 : 0;
    if (!side && !was) return;
    widget_t *clock = widget_lookup(bar, "label_clock", 1);
    if (!clock) return;
    if (!was) centre = I(clock, W_X);
    int x = left    ? (st.bar_title ? I(st.bar_title, W_X) : bar_left_end(bar) + STATUS_GAP - 2)
            : right ? right - I(clock, W_W)
                    : centre;
    if (side != was) {
        was = side;
        const char *align = left ? "left" : right ? "right" : "center";
        widget_set_prop_str(clock, "style:normal:text_align_h", align);
        /* Stock disables system_bar, so its clock paints with the disabled style. */
        widget_set_prop_str(clock, "style:disable:text_align_h", align);
    }
    if (x != I(clock, W_X))
        widget_move_resize(clock, x, I(clock, W_Y), I(clock, W_W), I(clock, W_H));
}

/* The title of top, a page under a bar without its own label: Now Playing's, Cover Flow's or
 * Home's into named, else its hidden navbar's; 0 for none. */
static const unsigned *page_words(widget_t *top, unsigned named[48]) {
    widget_t *nav = widget_lookup(top, "view_navbar", 0), *t = (void *)0;
    if (nav && !widget_get_visible(nav)) {
        t = widget_lookup(nav, "scrlabel_title", 0);
        if (!t && widget_count_children(nav)) t = widget_get_child(nav, 0);
        if (t && tk_strcmp(widget_get_type(t), "hscroll_label")) t = (void *)0;
    }
    /* 中文版：正在播放页左侧已有“正在播放/播放暂停”状态词，居中不再重复标题，交回时钟 */
    const char *word = !tk_strcmp(widget_get_prop_str(top, "name", ""), "coverflow_page")
                           ? tr("Cover Flow")
                           : (const char *)0;
    if (word) wide_text(named, 48, word);
    const unsigned *title = word ? named : t ? widget_get_text(t) : (void *)0;
    if (title && !*title) title = (void *)0;
    static const unsigned null_name[] = { '(', 'n', 'u', 'l', 'l', ')', 0 };
    const unsigned *a = title, *b = null_name; /* stock's "%s" of a NULL name: no title */
    while (a && *a && *a == *b) ++a, ++b;
    if (a && !*a && !*b) title = (void *)0;
    if (home_menu(top)) {
        wide_text(named, 48, coverflow_home_title());
        title = named;
    }
    return title;
}

/* Time in Title off: the bar's centre names the page in front, as an iPod's, in Modern's bold:
 * Now Playing or Cover Flow, Home by coverflow_home_title (Q2 Pod; nothing with Show Wordmark off,
 * and no clock either way), else stock's title in the page's hidden navbar (scrlabel_title, or a
 * settings page's unnamed first child). A page showing its navbar and an untitled page keep the
 * clock; a pop-up or keyboard leaves the bar as it is. USB mode's page has neither title nor
 * clock, with Time in Title on or off, in every theme and Status Bar look; nor has Classic's lock
 * screen, whose date and clock are its own. The own pages' Set Time and Update Library (Classic's,
 * Modern's) have no clock either, so their titles take its room as a title does with Time in Title
 * off; under an installed theme with it on, Update Library's keeps its box beside the clock and
 * the clock shows, as the theme's bar.png may draw a box there that would be left empty. This runs
 * in a paint,
 * which drops the label's invalidate, so bar_repaint follows; the clock waits for its timer. */
void bar_title(widget_t *bar, widget_t *top) {
    static const unsigned none = 0;
    unsigned named[48]; /* page_words' title, read below */
    widget_t *page = bar_page(top);
    /* The pane or shelf can change under a stationary bar, including under a popup. */
    static unsigned long previous;
    unsigned long background = (unsigned long)bar_blur(page, st.np_win);
    if (background != previous) {
        previous = background;
        bar_background_changed();
    }
    static int bare; /* a page with no clock in front (above); the last one's with none found */
    if (page) {
        const char *name = widget_get_prop_str(page, "name", "");
        /* the scan's dialog under an installed theme with Time in Title: its clock, title beside */
        int held = page == st.msg_win && st.time_title == TIME_ON && card_theme_on() > 1;
        bare = !tk_strcmp(name, "usbmode_page") || time_form(page) ||
               (page == st.msg_win && !held) ||
               (classic_pages() && !tk_strcmp(name, "saverscreen_page"));
    }
    int home_only = st.time_title == TIME_HOME;
    int left = home_only && home_menu(page) && coverflow_home_main();
    int clock_on = st.time_title == TIME_ON || left;
    int right = bar_clock_end(!bare && st.time_title == TIME_ON && home_blur(page));
    if (st.bar_title) { /* this bar names the page in its own label: off, the clock makes way */
        const unsigned *own = widget_get_text(st.bar_title);
        static int home; /* Home in front: no clock under its title though it is empty */
        if (page) home = home_menu(page);
        int titled = bare || (!clock_on && (home_only || home || (own && *own)));
        static int title_w, beside; /* the title's box as built, and beside the clock */
        widget_t *clock =
            titled != st.bar_titled || !title_w ? widget_lookup(bar, "label_clock", 1) : (void *)0;
        if (!clock) {
            home_clock(bar, left, right);
            return;
        }
        if (!title_w) beside = clock_room(clock, title_w = I(st.bar_title, W_W));
        home_clock(bar, left, right);
        if (titled == st.bar_titled && beside == title_w) return;
        if (titled != st.bar_titled) {
            st.bar_titled = titled;
            st.clock_key = 0;
            if (titled)
                widget_set_text(clock, &none);
            else
                rearm(&st.clock_timer, clock_due, 0); /* clock_show writes it again */
        }
        /* the title takes the clock's room while it makes way, up to EQ's box, parked where the
         * right group's room starts (tools/ipod.py) */
        void *eq = st.bar_eq ? P(st.bar_eq, W_PARENT) : (void *)0;
        int wide = eq ? I(eq, W_X) + I(st.bar_eq, W_X) - I(st.bar_title, W_X) : title_w;
        widget_resize(st.bar_title,
                      !titled          ? beside
                      : wide > title_w ? wide
                                       : title_w,
                      I(st.bar_title, W_H));
        if (!st.bar_timer) st.bar_timer = timer_add(bar_repaint, (void *)0, 0);
        return;
    }
    home_clock(bar, 0, 0); /* 中文版：简约/现代主题左侧已常驻播放状态词，时钟始终居中 */
    if (clock_on && !st.bar_titled && !bare) return; /* the clock, every paint */
    if (!top || tk_strcmp(widget_get_type(top), "window")) return;
    widget_t *label = widget_lookup(bar, "label_clock", 1);
    if (!label) return;
    const unsigned *title = bare       ? &none /* USB's: an empty title, so no clock */
                            : clock_on ? (void *)0
                                       : page_words(top, named);
    if (!title && home_only && !clock_on && top != st.np_win) title = &none;
    if (!title) {
        if (!st.bar_titled) return;
        st.bar_titled = 0;
        st.clock_key = 0; /* clock_show writes it again */
        if (!st.bar_title) {
            /* 中文版：简约/现代主题的页面名与状态词同样大小（16 px）且不加粗；回到时钟同样处理 */
            face_states(label, "default", 16);
            font_weight_mark(label, 0);
        } else if (bar_bold)
            face_states(label, "default", 0);
        font_weight_mark(label, 0); /* a CJK title's mark, under bar_bold 0 too */
        bar_bold = 0;
        rearm(&st.clock_timer, clock_due, 0);
        return;
    }
    unsigned up[256]; /* a card theme's capitals (caps bar), compared as they show */
    if (card_theme_caps(up, 256, title, CAPS_BAR)) title = up;
    const unsigned *had = widget_get_text(label), *want = title;
    while (had && *had && *had == *want) ++had, ++want;
    int changed = !st.bar_titled || (had ? *had : 0u) != *want; /* Home's may be empty */
    if (changed) widget_set_text(label, title);
    st.bar_titled = 1;
    if (!st.bar_title) { /* 中文版：简约/现代主题页面名与状态词同样 16 px、常规字重 */
        if (changed || bar_bold) {
            face_states(label, "default", 16);
            font_weight_mark(label, 0);
            bar_bold = 0;
            if (!st.bar_timer) st.bar_timer = timer_add(bar_repaint, (void *)0, 0);
        }
        return;
    }
    int bold =
        theme_font(label, ROLE_NP, bar_bold); /* a new Theme can change it under the same title */
    if ((changed || bold != bar_bold) && !st.bar_timer)
        st.bar_timer = timer_add(bar_repaint, (void *)0, 0);
    bar_bold = bold;
}

/* No knob in any state on a plain slider (tools/ipod.py plain_slider): Now Playing's, Quick
 * Settings' brightness and the settings slider pages'. The asset's style name has no theme entry,
 * and stock then reads what the inline style leaves out from its default slider style (0x6b887c),
 * whose icon is the knob: rounded_n, rounded_o focused or over, rounded_p pressed. With one, stock
 * draws it, sizes the dragger to it and fills and seeks short of the ends by half of it. An icon
 * that's no string reads as none (value_str). An empty one in the asset would too, as on stock's
 * own brightness bar, but stock then looks the image up at every paint. */
void slider_knobless(widget_t *slider) {
    static const char *const knob[] = { "style:normal:icon", "style:pressed:icon",
                                        "style:over:icon", "style:focused:icon",
                                        "style:disable:icon" };
    for (unsigned i = 0; i < sizeof knob / sizeof *knob; ++i)
        widget_set_prop_int(slider, knob[i], 0);
}

/* A plain slider's fill in color, in every state a touch passes through, and no knob. */
void slider_fill(widget_t *slider, unsigned color) {
    static const char *const fill[] = { "style:normal:fg_color", "style:pressed:fg_color",
                                        "style:over:fg_color", "style:focused:fg_color" };
    for (unsigned i = 0; i < sizeof fill / sizeof *fill; ++i)
        widget_set_prop_int(slider, fill[i], (int)color);
    slider_knobless(slider);
}
/* Keep the native slider and all its events under a painted track. */
void slider_clear(widget_t *slider) {
    static const char *const track[] = { "style:normal:bg_color", "style:pressed:bg_color",
                                         "style:over:bg_color", "style:focused:bg_color" };
    slider_fill(slider, 0);
    for (unsigned i = 0; i < sizeof track / sizeof *track; ++i)
        widget_set_prop_int(slider, track[i], 0);
}
/* Keep even the thicker scrub inside a small slider. */
static int track_height(int h) {
    if (!card_rules_bar_moved()) return h;
    int limit = card_bar_limit(st.np_slider);
    return h < limit ? h : limit;
}
/* The accent's light tone (Minimal's own accent: MINIMAL_FILL) fills the progress bar in every
 * state a touch passes through; a white fill (Minimal: a thicker line) marks the scrub. */
void np_fill(int scrub) {
    if (!st.np_slider) return;
    if (card_theme_glass())
        slider_clear(st.np_slider);
    else
        slider_fill(st.np_slider, scrub ? 0xffffffff : RGBA(accent_tone(TONE_LIGHT)));
    /* Minimal's fill is near white already: its scrub thickens the line to Classic's, as
     * Centred's does. */
    const theme_t *T = theme();
    if (np_centred())
        widget_set_prop_int(st.np_slider, "bar_size",
                            track_height(scrub ? NP_BAR_CLASSIC : NP_BAR_MINIMAL));
    else if (T->np_scrub != T->np_bar)
        widget_set_prop_int(st.np_slider, "bar_size",
                            track_height(scrub ? T->np_scrub : T->np_bar));
    widget_invalidate_force(st.np_slider, (void *)0);
}

/* One part of Classic's bar, w wide at x, y: the stops' rows h high, then mirrored under them from
 * SCRUB_REFLECT_A/256 to the paper over SCRUB_REFLECT_ROWS. Over Blur let the canvas blend
 * each row with the picture under it. */
static void bar_part(canvas_t *canvas, const stops_t *s, int x, int y, int w, int h,
                     const scheme_t *ground) {
    paint_stops(canvas, x, y, w, h, s);
    for (int k = 0; k < SCRUB_REFLECT_ROWS; ++k) {
        int a = SCRUB_REFLECT_A * (SCRUB_REFLECT_ROWS - k) / SCRUB_REFLECT_ROWS;
        unsigned c = stops_row(s, h - 1 - k, h);
        unsigned color = ground ? RGBA(mix(ground->paper, c, a, 256)) : rgba(c, (unsigned)a);
        bar_rect(canvas, color, x, y + h + k, w, 1);
    }
}

/* Classic's bar (playing.scrubber.stops), an iPod classic's, bw wide and the theme's np_bar high at
 * x, y: the fill (the theme's own scheme's np_fill, another accent's band) over the first `on`
 * columns, the track's rows after them, a column at each end in the track's bottom line's colour
 * whatever the fill reaches, each mirrored under it. With mark, a scrub's cue on the gloss: a
 * diamond in the ink, NP_SCRUB_MARK each side of its middle row and column, at the fill's end, kept
 * inside the bar. 0 when the theme has none. The canvas's fill colour is left as it was. */
int ipod_bar(canvas_t *canvas, int x, int y, int bw, int on, int mark, int blur) {
    const theme_t *T = theme();
    const stops_t *track = &T->np_track[ipod_light()];
    if (track->n < 2) return 0;
    unsigned saved = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR),
             line = track->rgb[track->n - 1];
    const stops_t side = { 2, { 0, 100 }, { line, line } };
    const scheme_t *ground = blur ? 0 : scheme();
    /* Leave the end columns to the sides so their reflections blend only once. */
    int edge = blur && bw > 1;
    int split = on < edge ? edge : on > bw - edge ? bw - edge : on;
    bar_part(canvas, T->np_fill->n && T->schemes[accent()].label ? T->np_fill : progress_band(),
             x + edge, y, split - edge, T->np_bar, ground);
    bar_part(canvas, track, x + split, y, bw - edge - split, T->np_bar, ground);
    bar_part(canvas, &side, x, y, 1, T->np_bar, ground);
    bar_part(canvas, &side, x + bw - 1, y, 1, T->np_bar, ground);
    stock_canvas_set_fill_color(canvas, RGBA(scheme()->ink));
    int end = bw - 1 - NP_SCRUB_MARK, cx = on < NP_SCRUB_MARK ? NP_SCRUB_MARK : on,
        cy = y + (T->np_bar - 1) / 2;
    if (cx > end) cx = end;
    for (int j = -NP_SCRUB_MARK; mark && j <= NP_SCRUB_MARK; ++j) {
        int half = NP_SCRUB_MARK - (j < 0 ? -j : j);
        canvas_fill_rect(canvas, x + cx - half, cy + j, 2 * half + 1, 1);
    }
    stock_canvas_set_fill_color(canvas, saved);
    return 1;
}

/* Classic's progress bar over stock's plain one, centred in the slider as stock's, the scrub's cue
 * on it while a scrub runs; the times sit beside it (tools/ipod.py np_ipod). */
void paint_scrubber(widget_t *w, canvas_t *canvas) {
    if (!w || w != st.np_slider || !P(canvas, CANVAS_LCD)) return;
    int glass = card_theme_glass();
    if (!glass && st.np_open_layout != NP_IPOD) return;
    int bw = I(w, W_W), lo = widget_get_prop_int(w, "min", 0),
        n = widget_get_prop_int(w, "max", 100) - lo,
        v = clamp_step(0, n, widget_get_prop_int(w, "value", 0) - lo);
    int part = n > 0 ? bw * v / n : 0;
    if (glass)
        glass_progress(w, canvas, part);
    else
        ipod_bar(canvas, 0, (I(w, W_H) - theme()->np_bar) / 2, bw, part, st.scrub,
                 playing_blur() != 0);
}

/* The rows painter's bar (the volume panel, a card app's progress): the track's rows, then the
 * fill's, the theme's own scheme's (Classic Blue) or another accent's band, as Now Playing's bar
 * (ipod_bar). */
void paint_rows_bar(canvas_t *canvas, int x, int y, int w, int h, int fill_w) {
    const theme_t *T = theme();
    const unsigned (*rows)[NP_ROWS] = T->np_rows + 2 * ipod_light();
    const stops_t *band = T->schemes[accent()].label ? (const stops_t *)0 : progress_band();
    unsigned fill = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR);
    for (int j = 0; j < h && j < NP_ROWS; ++j) {
        scrub_row(canvas, rows[0][j], x, y + j, w);
        if (fill_w > 0)
            scrub_row(canvas, band ? 0xff000000u | stops_row(band, j, h) : rows[1][j], x, y + j,
                      fill_w < w ? fill_w : w);
    }
    stock_canvas_set_fill_color(canvas, fill);
}
/* Glass's muted ink on Centred's label w, or the theme's own color line for it. */
static void centred_ink(widget_t *w) {
    unsigned quiet = 0xff000000u | flat_quiet[ipod_light()];
    if (w) text_ink(w, (unsigned)widget_get_prop_int(w, "_card_ink", (int)quiet), INK_BUTTON);
}
/* Resolve the muted colour again when Auto changes the palette under an open page. */
void np_centred_inks(void) {
    if (!np_centred()) return;
    centred_ink(st.np_elapsed);
    centred_ink(st.np_remain);
    centred_ink(widget_lookup(st.np_win, "scrlabel_artist", 1));
}

/* The Theme's progress bar over the asset's (Minimal's square 4px line): its np_bar, Modern's
 * NP_BAR_CLASSIC capsule or Classic's NP_BAR_IPOD (paint_scrubber draws it), Centred's
 * NP_BAR_MINIMAL line in every theme, and stock's play-state
 * glyph, which Minimal and Classic hide (playing.state.opacity), as does a card theme's rule hiding
 * the art. */
void np_theme(void) {
    static const char *const radius[] = { "style:normal:round_radius", "style:pressed:round_radius",
                                          "style:over:round_radius", "style:disable:round_radius",
                                          "style:focused:round_radius" };
    widget_t *glyph = st.np_win ? widget_lookup(st.np_win, "img_playstate", 1) : (void *)0;
    const theme_t *T = theme();
    int h = np_centred() ? NP_BAR_MINIMAL : T->np_bar;
    if (st.np_slider) h = track_height(h);
    for (unsigned i = 0; st.np_slider && i < sizeof radius / sizeof *radius; ++i)
        widget_set_prop_int(st.np_slider, radius[i], h / 2);
    if (st.np_slider) widget_set_prop_int(st.np_slider, "bar_size", h);
    if (glyph)
        widget_set_opacity(glyph,
                           card_rules_art_hidden() ? 0 : card_theme_state_op(T->np_state_op));
    if (np_centred() && card_theme_glass()) {
        if (st.np_elapsed) face_states(st.np_elapsed, "default", card_rule_px(st.np_elapsed, 16));
        if (st.np_remain) face_states(st.np_remain, "default", card_rule_px(st.np_remain, 16));
        np_centred_inks();
    }
    /* Minimal: the album is paint_caps' capitals. */
    if (st.np_album) widget_set_opacity(st.np_album, T->np_album_op);
    np_marks_page(st.np_win); /* the flat look's marks, as the page opens or the theme changes */
}
