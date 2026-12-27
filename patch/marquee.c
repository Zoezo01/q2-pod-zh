/* Selected row marquee and stock scrolling labels. */
#include "navigation.h"

static struct {
    widget_t *marq_row, *marq_label;
    unsigned marq_timer;
    int marq_id, marq_passes;
} mq __attribute__((section(".scratch")));

/* Fit a prefix or suffix in the label's own font. Prefer whole words, but a file name
 * without spaces can still show its extension. Bound the work even on a very long tag. */
#define EDGE_CHARS 64
static unsigned edge_chars(canvas_t *c, const unsigned *s, unsigned n, float room, int tail) {
    unsigned lo = 0, hi = n - 1 < EDGE_CHARS ? n - 1 : EDGE_CHARS;
    while (lo < hi) {
        unsigned k = (lo + hi + 1) / 2;
        if (canvas_measure_text(c, tail ? s + n - k : s, k) <= room)
            lo = k;
        else
            hi = k - 1;
    }
    for (unsigned k = lo; k; --k)
        if (s[tail ? n - k - 1 : k] == ' ' && s[tail ? n - k : k - 1] != ' ') return k;
    /* Don't cut between a letter and its combining accent (script.c). */
    while (lo) {
        unsigned cut = tail ? n - lo : lo;
        if (s[cut] - 0x300u > 0x6f && s[cut] != 0xfe0f && s[cut] != 0x200d && s[cut - 1] != 0x200d)
            break;
        --lo;
    }
    return lo;
}

/* Stock has measured the unabridged title and set the canvas font and clip. Change only
 * this draw, never the widget's text, range or the string a recycled row passes to a click. */
int ringnav_marquee_text(widget_t *w, canvas_t *c, const unsigned *text, unsigned length,
                         const rect_t *r, int ellipses) {
    /* Let a long title, artist or album read as a whole word during the
     * initial hold on Now Playing. Stock scrolls the original tag. */
    int preview = length >= 4 && !I(w, HSCROLL_XOFFSET) && I(w, HSCROLL_TEXT_W) > r->w;
    int metadata = preview && card_theme_glass() && st.np_win &&
                   (w == st.np_title || w == st.np_album ||
                    (!tk_strcmp(widget_get_prop_str(w, "name", ""), "scrlabel_artist") &&
                     window_of(w) == st.np_win));
    if (preview && (metadata || w == mq.marq_label || (ellipses && B(w, HSCROLL_ONLY_FOCUS)))) {
        /* Use stock's end ellipsis through the selected row's initial hold too. */
        if (!pod_value(POD_TITLE_ENDS)) return widget_draw_text_in_rect(w, c, text, length, r, 1);
        const unsigned *s = text;
        unsigned n = length;
        while (n && *s == ' ') ++s, --n;
        while (n && s[n - 1] == ' ') --n;
        if (n < 4) return widget_draw_text_in_rect(w, c, text, length, r, ellipses);
        unsigned title[2 * EDGE_CHARS + 2] = { 0x2026 };
        float room = r->w - canvas_measure_text(c, title, 1);
        /* Let either end word take more than half if both words fit together. */
        unsigned first = 0, last = 0;
        while (first < n && first < EDGE_CHARS && s[first] != ' ') ++first;
        while (last < n && last < EDGE_CHARS && s[n - 1 - last] != ' ') ++last;
        float head = room / 2;
        if (first && last && first + last < n) {
            float start = canvas_measure_text(c, s, first);
            float end = canvas_measure_text(c, s + n - last, last);
            if (start + end <= room) head = start > head ? start : end > head ? room - end : head;
        }
        unsigned a = edge_chars(c, s, n, head, 0);
        unsigned b = a ? edge_chars(c, s, n, room - canvas_measure_text(c, s, a), 1) : 0;
        if (a && b && a + b < n) {
            memcpy(title, s, a * sizeof *s);
            title[a] = 0x2026;
            memcpy(title + a + 1, s + n - b, b * sizeof *s);
            if (canvas_measure_text(c, title, a + b + 1) <= r->w) {
                /* Stock skips the label's alignment on overflow. Draw the shorter preview
                 * like a fitting title, even if the last draw centred the canvas. */
                int align = I(c, CANVAS_ALIGN_H);
                I(c, CANVAS_ALIGN_H) = style_get_int(P(w, W_ASTYLE), "text_align_h", ALIGN_H_LEFT);
                int ret = widget_draw_text_in_rect(w, c, title, a + b + 1, r, 0);
                I(c, CANVAS_ALIGN_H) = align;
                return ret;
            }
        }
    }
    return widget_draw_text_in_rect(w, c, text, length, r, ellipses);
}

/* The selected row's long title scrolls, as an iPod's does, MARQUEE_PASSES times as soon as the
 * selection settles, through stock's scroller with every label's holds and pace
 * (ringnav_hscroll_start); every other row keeps its ellipsis. Only a title stock would scroll on
 * focus alone (only_focus; no row is focused): stock's timer stops such a label on its first tick
 * unless it is focused (0x5ff75c), so only_focus is off while this one runs. It loops, so each pass
 * ends on its lull (ringnav_hscroll_lull), which counts it and stops it after the last, or once the
 * row isn't the selected one on a lit, usable screen: a dark screen or a covered page costs at most
 * the rest of one pass. A row is its widget and its id, as a table's pool can hold the selection in
 * one widget (paint_selection; a paint would drop hscroll_label_stop's invalidate, so marq_moved
 * stops it from a timer). */
static int marq_gone(void *ctx, event_t *event) {
    mq.marq_label = (void *)0;
    return 0;
}
static void marq_stop(void) {
    widget_t *label = mq.marq_label;
    if (!label) return;
    mq.marq_label = (void *)0;
    widget_off_by_func(label, EVT_DESTROY, marq_gone, (void *)0);
    hscroll_label_stop(label);
    hscroll_label_set_only_focus(label, 1);
}
static widget_t *row_scroller(widget_t *w, int depth) {
    unsigned n = widget_count_children(w);
    for (unsigned i = 0; i < n; ++i) {
        widget_t *c = widget_get_child(w, i);
        if (!widget_get_visible(c)) continue;
        if (!tk_strcmp(widget_get_type(c), "hscroll_label")) return c;
        widget_t *in = depth ? row_scroller(c, depth - 1) : (void *)0;
        if (in) return in;
    }
    return (void *)0;
}
/* The marquee's row while it is the selected one on a usable screen; else 0. */
static widget_t *marq_row(void) {
    widget_t *w = usable() ? surface((void *)0, (void *)0) : (void *)0;
    int i = st.sel_row;
    widget_t *row = w && w == st.sel_w && load_rows(&g_menu, w) && i >= 0 && i < g_menu.n &&
                            g_menu.id[i] == mq.marq_id
                        ? g_menu.at[i]
                        : (void *)0;
    return row == mq.marq_row ? row : (void *)0;
}
/* The row's title was rewritten in place (addon.c relabel): if it is the marquee's, the next paint
 * re-arms it for the new text's width. */
void marq_restart(widget_t *row) {
    if (row == mq.marq_row) mq.marq_row = (void *)0;
}
static int marq_moved(const void *info) {
    mq.marq_timer = 0;
    marq_stop();
    mq.marq_passes = 0;
    widget_t *row = marq_row();
    if (!row) {
        mq.marq_row = (void *)0; /* the next paint with a selection starts over */
        return 0;
    }
    widget_t *label = row_scroller(row, 2);
    /* stock's two margins (2 px each by default, 0x5ff1ec) count towards its ellipsis */
    int over = label ? I(label, HSCROLL_TEXT_W) + 4 - I(label, W_W) : 0;
    if (over <= 0 || !B(label, HSCROLL_ONLY_FOCUS)) return 0; /* until it moves */
    B(label, HSCROLL_LOOP) = 1;
    mq.marq_label = label;
    widget_on(label, EVT_DESTROY, marq_gone, (void *)0);
    hscroll_label_set_only_focus(label, 0);
    hscroll_label_start(label);
    /* Running, stock paints it without its ellipsis, but its start paints nothing: a repaint of
     * only part of it before it moves would show its text over the ellipsis. */
    widget_invalidate_force(label, (void *)0);
    return 0;
}

/* Selection is a widget and its row id, since a table reuses its widgets. */
void marq_select(widget_t *row, int id) {
    if (row == mq.marq_row && id == mq.marq_id) return;
    mq.marq_row = row;
    mq.marq_id = id;
    rearm(&mq.marq_timer, marq_moved, 0);
}

/* A scrolling label tags focus and blur handlers on its parent and grandparent with its
 * address. When Search replaces a history row, stock detaches the row first. By the time
 * the label detaches it can no longer reach the list to remove those two handlers. */
extern int stock_detach_parent_trampoline(widget_t *, widget_t *);
int ringnav_detach_parent(widget_t *w, widget_t *parent) {
    if (w && parent && P(parent, W_EMITTER)) {
        for (unsigned i = 0, n = widget_count_children(w); i < n; ++i) {
            widget_t *child = widget_get_child(w, i);
            if (hscroll_label_cast(child)) widget_off_by_tag(parent, (unsigned)child);
        }
    }
    return stock_detach_parent_trampoline(w, parent);
}

/* Every hscroll_label's holds and pace. Stock's start (hscroll_label_start, which its focus, its
 * paint on a new text, its lull and the payload all call) waits the label's delay, 0 unless set,
 * before the first step, and a looping label ends a pass on its lull (2000 or 3000 ms) with its end
 * in view, then starts again: most labels raced off their start at once and parked on their end.
 * Every start now waits MARQUEE_HOLD_MS, showing where the text is (its start, or a yoyo label's
 * end), and runs at HSCROLL_PACE at most (or at it, for a label with no speed, which would cover
 * any length in its duration). Stock's start does nothing for a running label. */
int ringnav_hscroll_start(widget_t *w) {
    unsigned speed = (unsigned)I(w, HSCROLL_SPEED);
    I(w, HSCROLL_DELAY) = MARQUEE_HOLD_MS;
    if (!speed || speed > HSCROLL_PACE) I(w, HSCROLL_SPEED) = HSCROLL_PACE;
    return stock_hscroll_start_trampoline(w);
}
/* Stock's Albums rows since V1.36 (ALBUM_LABELS in tools/build.py): the list row's artist line and
 * a grid cell's title take stock's attributes here, then the focus flag V1.34 gave them, which
 * stock now sets in Menu Mode alone. No row's parent has the focus under ringnav, so they stay
 * still. */
void ringnav_album_label(widget_t *label) {
    set_hscroll_label_attribute(label);
    hscroll_label_set_only_parent_focus(label, 1);
}
/* The end-of-pass widget_add_timer comes here (HSCROLL_LULL in tools/build.py): the lull holds the
 * end MARQUEE_HOLD_MS, then puts the start back before stock's callback restarts the label, so its
 * delay holds there. A looping yoyo label scrolls back from its end, which that delay holds: its
 * lull is 0. A label that doesn't loop comes here too (HSCROLL_ONCE): its lull's end stops it, back
 * on its start, as stock's lull callback ends (the timer id cleared, so hscroll_label_stop leaves
 * this firing timer to RET_REMOVE). An only_focus label stock won't restart (unfocused) rests on
 * its start, not its end. */
static int (*hscroll_lulled)(const void *);
static int hscroll_lull_end(const void *info) {
    widget_t *w = P(info, TIMER_CTX);
    if (!B(w, HSCROLL_LOOP)) {
        I(w, HSCROLL_TIMER) = 0;
        hscroll_label_stop(w);
        return 7; /* RET_REMOVE */
    }
    if (!B(w, HSCROLL_YOYO)) hscroll_label_set_xoffset(w, 0);
    int ret = hscroll_lulled(info);
    if (w == mq.marq_label && !marq_row())
        mq.marq_row = (void *)0, marq_stop(); /* the next paint with a selection starts over */
    else if (w == mq.marq_label && ++mq.marq_passes >= MARQUEE_PASSES)
        marq_stop(); /* passes spent: nothing until the selection moves */
    return ret;
}
unsigned ringnav_hscroll_lull(widget_t *w, int (*lulled)(const void *), unsigned ms) {
    hscroll_lulled = lulled;
    return widget_add_timer(w, hscroll_lull_end,
                            B(w, HSCROLL_YOYO) && B(w, HSCROLL_LOOP) ? 0 : MARQUEE_HOLD_MS);
}
