/* The keyboard's Wheel Typing, Korean syllables (kb_hangul_click) and trackpad. The space bar held
 * for KB_HOLD_MS fades the keys, and the finger, now anywhere on the screen, slides the cursor
 * through the text, a character every KB_STEP_PX. Its release types nothing. A shorter press is
 * stock's space.
 * ponytail: the cursor stops with the finger at the screen's edge; a text longer than one slide
 * takes a second. */
#include "navigation.h"

#define KB_HOLD_MS 400
#define KB_POLL_MS 25
#define KB_STEP_PX 10 /* a little under a letter at the boxes' size */
#define KB_FADE 90    /* the keys' opacity, of 255 */

/* kb: the keyboard whose space is down, 0 none. x: the finger's, from the slide's start the one the
 * cursor was last moved at. */
static struct {
    widget_t *kb;
    unsigned timer, at;
    int x, sliding;
} kc;

/* Controls → Keyboard → Wheel Typing. A page has four rows. Only the active page's keys
 * participate, and only while this keyboard is the top window. Stock handles the click,
 * including the open letter's timer, exactly as for a tap. */
widget_t *kb_wheel_win, *kb_focus;
static widget_t *page, *strip;
static unsigned row, col;

/* Pinyin's candidates sit above the four rows. Stock reuses the buttons, hiding
 * the unused ones. Look again on each move or click as a tap may have changed them. */
static unsigned candidates(void) {
    if (!strip || !widget_get_visible(strip)) return 0;
    unsigned n = widget_count_children(strip);
    for (unsigned i = 0; i < n; ++i) {
        widget_t *key = widget_get_child(strip, i);
        const unsigned *text = widget_get_text(key);
        if (!widget_get_visible(key) || !text || !*text) return i;
    }
    return n;
}

static void select_key(void) {
    widget_t *line = row == 4 ? strip : page ? widget_get_child(page, row) : 0;
    unsigned n = row == 4 ? candidates() : line ? widget_count_children(line) : 0;
    if (col >= n) col = n ? n - 1 : 0;
    kb_focus = n ? widget_get_child(line, col) : 0;
    if (row == 4 && kb_focus) {
        int left = I(kb_focus, W_X), right = left + I(kb_focus, W_W) - I(strip, W_W);
        int at = widget_get_prop_int(strip, "xoffset", 0);
        if (left < at || right > at)
            widget_set_prop_int(strip, "xoffset", left < at ? left : right);
    }
}

/* Continue the next turn from the key that was actually tapped. */
void kb_tap(widget_t *key) {
    widget_t *line = P(key, W_PARENT);
    if (!page || !line || P(line, W_PARENT) != page || key == kb_focus) return;
    row = widget_index_of(line);
    col = widget_index_of(key);
    kb_focus = key;
    widget_invalidate_force(page, (void *)0);
}

/* A tap or Centre can change all of the candidates, including the one under the
 * highlight. Leave the strip before stock updates it. */
static void leave_strip(void) {
    row = col = 0;
    select_key();
    widget_invalidate_force(kb_wheel_win, (void *)0);
}

/* pages_set_active emits EVT_VALUE_CHANGED for both a tap and a Centre click. */
static int new_page(void *panel, event_t *event) {
    page = widget_get_child(panel, widget_get_prop_int(panel, "active", 0));
    strip = page && !tk_strcmp(widget_get_prop_str(page, "name", ""), "chinese")
                ? widget_lookup(kb_wheel_win, "candidates", 1)
                : 0;
    row = col = 0;
    select_key();
    return 0;
}

void kb_wheel_key(unsigned key) {
    if (!kb_focus || pointer_down()) return;
    if (key == KEY_CENTER) {
        widget_t *target = kb_focus;
        if (row == 4) {
            select_key();
            if (target != kb_focus) target = 0;
            leave_strip();
            if (!target) return;
        }
        unsigned click[12];
        *(volatile unsigned char *)KEY_LOCKOUT = 0;
        if (kb_hangul_click(target)) return;
        stock_dispatch_trampoline(target, pointer_event_init(click, EVT_CLICK, target, 0, 0));
        return; /* Done may have closed the keyboard */
    }
    /* One continuous turn through the rows, including any live pinyin suggestions. */
    if (key == KEY_NEXT) {
        unsigned n = row == 4 ? candidates() : widget_count_children(P(kb_focus, W_PARENT));
        if (++col >= n) {
            row = (row + 1) % (candidates() ? 5 : 4);
            col = 0;
        }
    } else if (col) {
        --col;
    } else {
        row = row ? row - 1 : candidates() ? 4 : 3;
        col = ~0u; /* select_key clamps to this row's last key */
    }
    select_key();
    if (row == 4 && !kb_focus) return leave_strip();
    widget_invalidate_force(strip ? kb_wheel_win : page, (void *)0);
}

void kb_wheel_exit(void) {
    if (!search_key(KEY_RETURN)) input_method_request(input_method(), (void *)0);
}

/* Stock paints its 50 px function glyphs into the background. Put the
 * same glyph above the tint. A page key with a label keeps that label. */
static const char *key_icon(widget_t *w) {
    const char *name = widget_get_prop_str(w, "name", "");
    if (!name) return 0;
    if (!tk_strcmp(name, "action")) return "keyboard_enter"; /* its text is transparent */
    const unsigned *label = widget_get_text(w);
    if (label && *label) return 0;
    if (!tk_strcmp(name, "key:backspace")) return "keyboard_del";
    if (!tk_strcmp(name, "space")) return "keyboard_space";
    if (!strncmp(name, "page:lower", 10)) return "keyboard_upper";
    if (!strncmp(name, "page:upper", 10)) return "keyboard_lower";
    return 0;
}

/* Glass tints the key under stock's label. The other themes outline it
 * over the stock or Classic face. */
void kb_wheel_paint(widget_t *w, canvas_t *canvas) {
    void *lcd = P(canvas, CANVAS_LCD);
    if (!lcd) return;
    unsigned fill = (unsigned)I(lcd, LCD_FILL_COLOR);
    if (card_theme_glass()) {
        rect_t r = { 0, 0, I(w, W_W), I(w, W_H) };
        int down = !tk_strcmp(widget_get_prop_str(w, "state_for_style", ""), "pressed");
        glass_button(canvas, &r, 8, flat_on(), 1, glass_pressure(w, canvas, &r, down));
        const char *icon = key_icon(w);
        if (icon) paint_art(w, canvas, icon, (r.w - 50) / 2, (r.h - 50) / 2);
    } else {
        for (int i = 0; i < 3; ++i) {
            rect_t r = { i, i, I(w, W_W) - 2 * i, I(w, W_H) - 2 * i };
            round_ring(canvas, &r, 6 - i, 0xffff951au);
        }
    }
    stock_canvas_set_fill_color(canvas, fill);
}

static void fade(widget_t *kb, int opacity) {
    widget_t *panel = widget_lookup(kb, "panel", 1);
    if (panel) widget_set_opacity(panel, (unsigned)opacity);
}

/* The text box being typed in, 0 for none. */
widget_t *kb_edit(void) {
    input_method_t *im = input_method();
    widget_t *edit = im ? P(im, IM_WIDGET) : (void *)0;
    return edit && !tk_strcmp(widget_get_type(edit), "edit") ? edit : (void *)0;
}

/* Beyond either end of the results the wheel steps to the adjacent tab, with the field
 * before Songs and after Genres. An empty list takes the turn straight away, Centre opens
 * the field. The side buttons step tabs from any row. Stock binds clicks on list_item_search
 * (the edit itself is disabled) and on the four tab buttons. */
int search_controls(widget_t *top, unsigned key) {
    if (!st.search_tabs || !top || window_of(st.search_tabs) != top) return 0;
    if (pointer_down() || window_manager_is_animating(window_manager())) return 1;
    widget_t *target = 0;
    if (key != KEY_CENTER && widget_get_visible(P(st.search_tabs, W_PARENT))) {
        widget_t *pages = widget_lookup(top, "pages", 1);
        if (!pages) return 1;
        int at = widget_get_prop_int(pages, "active", 0);
        int to = at + (key == KEY_FWD_BTN || key == KEY_NEXT ? 1 : -1);
        if ((unsigned)to < widget_count_children(st.search_tabs))
            target = widget_get_child(st.search_tabs, to);
        else if (key == KEY_FWD_BTN)
            return 1;
    }
    drop_input(); /* a pending Centre on the old results must not follow the tab change */
    st.touch_mode = 0;
    if (target) {
        /* A tap sets the button (and its page) before the dialog queries the new tab. */
        widget_set_prop_int(target, "value", 1);
    } else {
        target = widget_lookup(top, "list_item_search", 1);
        if (!target) return 1;
        *(volatile unsigned char *)KEY_LOCKOUT = 0;
    }
    unsigned click[12];
    stock_dispatch_trampoline(target, pointer_event_init(click, EVT_CLICK, target, 0, 0));
    return 1;
}

/* The last character typed in this field, while it is still open to composition. Never
 * combine into a prefilled name or into the text at a new cursor position. */
static struct {
    widget_t *kb, *edit;
    unsigned pos, last;
} ko;

void kb_end_composition(void) { ko.last = 0; }

int kb_hangul_click(widget_t *w) {
    if (!ko.kb || window_of(w) != ko.kb) return 0;
    const char *name = widget_get_prop_str(w, "name", "");
    if (!strcmp(name, "page:upper_ko") || !strcmp(name, "page:lower_ko")) return 0;
    const unsigned *label = widget_get_text(w);
    unsigned key = label && *label && !label[1] ? *label : 0;
    unsigned last = ko.last;
    ko.last = 0;
    if (!strcmp(name, "key:backspace"))
        key = 0;
    else if (key < 0x3131 || key > 0x3163)
        return 0;
    widget_t *edit = kb_edit();
    if (!edit) return 0;
    unsigned at = edit_get_cursor(edit);
    const unsigned *text = widget_get_text(edit);
    int out[2], n = 0;
    if (last && ko.edit == edit && at && at == ko.pos && text && at <= wide_len(text) &&
        text[at - 1] == last)
        n = hangul_step((int)last, (int)key, out);
    if (n == 1 || n == 2) {
        edit_set_select(edit, at - 1, at);
    } else {
        if (!key) return 0;
        out[0] = (int)key;
        n = 1;
    }
    /* Both compatibility jamo and complete syllables occupy three UTF-8 bytes. Use
     * the keyboard's own commit so stock applies its selection and length rules. */
    char bytes[7] = { 0 };
    for (int i = 0; i < n; ++i) {
        bytes[3 * i] = (char)(0xe0 | (out[i] >> 12));
        bytes[3 * i + 1] = (char)(0x80 | (out[i] >> 6 & 63));
        bytes[3 * i + 2] = (char)(0x80 | (out[i] & 63));
    }
    if (!input_method_commit_text(input_method(), bytes) && ko.kb && edit == kb_edit()) {
        ko.edit = edit;
        ko.pos = edit_get_cursor(edit);
        ko.last = (unsigned)out[n - 1];
    }
    return 1;
}

void kb_move_cursor(widget_t *edit, int at) {
    edit_set_cursor(edit, (unsigned)at);
    /* or the next key replaces what focus selected */
    edit_set_select(edit, (unsigned)at, (unsigned)at);
    text_edit_set_caret_visible(P(edit, EDIT_MODEL), 1); /* not in its blink's dark half */
    widget_invalidate_force(edit, (void *)0);
}

static void end(void) {
    if (kc.timer) timer_remove(kc.timer);
    if (kc.sliding) fade(kc.kb, 255);
    memset(&kc, 0, sizeof kc);
}

static int hold_due(const void *info) {
    if (time_now_ms() - kc.at < KB_HOLD_MS) return 8; /* RET_REPEAT */
    /* A letter key's letter is open to the key's next press for 800 ms, which would replace
     * whatever is left of the cursor by then. Its own timer, due now, settles it, and the next
     * poll slides. */
    unsigned letter = (unsigned)I(kc.kb, KB_LETTER_TIMER);
    if (letter) {
        timer_modify(letter, 1);
        return 8;
    }
    kc.timer = 0;
    widget_t *edit = kb_edit();
    if (!edit) return 0;
    kc.sliding = 1;
    fade(kc.kb, KB_FADE);
    kb_move_cursor(edit, (int)edit_get_cursor(edit));
    return 0;
}

static int space_down(void *kb, event_t *event) {
    ko.last = 0;
    end();
    kc.kb = kb;
    kc.x = I(event, EVENT_X);
    kc.at = time_now_ms();
    kc.timer = timer_add(hold_due, 0, KB_POLL_MS);
    return 0;
}

/* The keyboard's own, before its keys': the space bar keeps its grab, so a finger that has left it,
 * or the keyboard, still comes here. */
static int slide(void *kb, event_t *event) {
    unsigned type = I(event, EVENT_TYPE);
    if (type == EVT_POINTER_UP_BEFORE && kb == kb_wheel_win && row == 4) leave_strip();
    if (type == EVT_DESTROY && kb == kb_wheel_win) kb_wheel_win = kb_focus = page = strip = 0;
    if (type == EVT_DESTROY && kb == ko.kb) ko.kb = 0;
    if (type == EVT_DESTROY) typing_closed(kb);
    if (kb != kc.kb) return 0;
    if (type == EVT_POINTER_MOVE_BEFORE) {
        int x = I(event, EVENT_X);
        if (!kc.sliding) {
            kc.x = x;
            return 0;
        }
        widget_t *edit = kb_edit();
        int by = (x - kc.x) / KB_STEP_PX;
        if (edit && by) {
            const unsigned *text = widget_get_text(edit);
            int at = (int)edit_get_cursor(edit) + by, n = text ? (int)wide_len(text) : 0;
            kc.x += by * KB_STEP_PX;
            kb_move_cursor(edit, at < 0 ? 0 : at > n ? n : at);
        }
        return STOP;
    }
    int slid = kc.sliding;
    if (type == EVT_DESTROY) kc.sliding = 0; /* its panel is going too */
    /* first: the abort comes back here */
    end();
    if (!slid || type != EVT_POINTER_UP_BEFORE) return 0;
    unsigned abort_event[12];
    pointer_event_init(abort_event, EVT_POINTER_ABORT, kb, 0, 0);
    widget_dispatch_event_to_target_recursive(kb, (event_t *)abort_event);
    return STOP;
}

/* ringnav_ui_load: a keyboard as it loads, its every page's space. */
void kb_cursor(widget_t *kb) {
    if (tk_strcmp(widget_get_type(kb), "keyboard")) return;
    static const unsigned short kinds[] = { EVT_POINTER_MOVE_BEFORE, EVT_POINTER_UP_BEFORE,
                                            EVT_POINTER_ABORT, EVT_DESTROY };
    widget_t *panel = widget_lookup(kb, "panel", 1);
    if (panel && widget_lookup(panel, "lower_ko", 0)) {
        ko.kb = kb;
        ko.last = 0;
    }
    /* Library Search accepts touch and wheel together, however the field opened. */
    widget_t *search = st.search_tabs ? window_of(st.search_tabs) : 0;
    if (search && search != window_manager_get_top_window(window_manager())) {
        widget_t *edit = kb_edit();
        if (!edit || window_of(edit) != search) search = 0;
    }
    if (panel && !tk_strcmp(widget_get_prop_str(kb, "name", ""), "kb_default_t9") &&
        (search || pod_value(POD_KB_WHEEL))) {
        kb_wheel_win = kb;
        new_page(panel, 0);
        widget_on(panel, EVT_VALUE_CHANGED, new_page, panel);
    }
    for (unsigned p = 0, n = panel ? widget_count_children(panel) : 0; p < n; ++p) {
        widget_t *space = widget_lookup(widget_get_child(panel, p), "space", 1);
        if (space) widget_on(space, EVT_POINTER_DOWN, space_down, kb);
    }
    for (unsigned i = 0; i < sizeof kinds / sizeof *kinds; ++i) widget_on(kb, kinds[i], slide, kb);
}
