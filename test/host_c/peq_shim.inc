
static struct { int parent, x, y, h, bg, px; char text[400]; handler click, destroy, keyup, change, focus, down, move, up, action; void *ctx; } w[4096];
static int count = 1, timers, removed, backs, chevrons[4096];
static int (*timer_fn)(const void *);
volatile unsigned char g_equalizer_flag, g_backlight_status = 1;
static int stock_eq_calls;
int stock_eq_trampoline(int mode) { ++stock_eq_calls; return mode; }
int shim_chained(void) { return stock_eq_calls; }
int client_h(void) { return 290; }
static void *make(void *parent, int h) {
    ++count; w[count].parent = (int)(long)parent; w[count].h = h; w[count].x = w[count].y = w[count].px = 0;
    w[count].text[0] = 0; chevrons[count] = 0; w[count].click = w[count].change = w[count].focus = w[count].down = w[count].action = 0; w[count].bg = 0; return (void *)(long)count;
}
/* The value menu's edit: its text, the keyboard it asks for, whether it took focus; its selection, as
 * start and end (stock's ufloat refuses "." where its text less this has one), and whether its focus
 * leaves the text unselected. */
static int edit_widget, edit_parent, edit_bottom, focused, keyboard_owner, select_none;
static unsigned selected[2];
static char at_focus[sizeof w->text]; /* the edit's text when it took focus */
#include "offsets.inc"
/* The input method's editing target (IM_WIDGET) and open keyboard (IM_KEYBOARD, stock's window 4000). */
static unsigned char im[32];
static char edit_name[16];
void *input_method(void) { return im; }
int input_method_request(void *x, void *edit) {
    keyboard_owner = (int)(long)edit;
    P(im, IM_WIDGET) = edit, P(im, IM_KEYBOARD) = edit ? (void *)4000L : 0;
    return 0;
}
int widget_set_name(void *x, const char *name) { if ((long)x == edit_widget) snprintf(edit_name, sizeof edit_name, "%s", name); return 0; }
const char *shim_edit_name(void) { return edit_name; }
int shim_keyboard_owner(void) { return keyboard_owner; }
void shim_dismiss_keyboard(void) { input_method_request(im, 0); }
static char keyboard[32], input_type[16];
void *widget_factory(void) { return 0; }
void *widget_factory_create_widget(void *f, const char *type, void *p, int x, int y, int ww, int h) {
    void *e = make(p, h);
    if (!strcmp(type, "edit")) { edit_name[0] = 0; edit_widget = (int)(long)e; edit_parent = (int)(long)p; edit_bottom = y + h; keyboard[0] = 0; focused = 0; select_none = selected[0] = selected[1] = 0; }
    return e;
}
/* The curve's vgcanvas drawing (peq_paint) only has to link here. Filled
   rectangles land in screen and captions in texts, for 3EQ's captures. */
static unsigned fill_color, screen[290 * 375];
static struct { int r[4]; unsigned px, color; char s[32]; } texts[64];
static int ntexts;
int canvas_set_fill_color(void *c, unsigned v) { fill_color = v; return 0; }
int canvas_fill_rect(void *c, int x, int y, int ww, int h) {
    for (int j = y < 0 ? 0 : y; j < y + h && j < 290; ++j)
        for (int i = x < 0 ? 0 : x; i < x + ww && i < 375; ++i) screen[j * 375 + i] = fill_color;
    return 0;
}
void *canvas_get_vgcanvas(void *c) { return 0; }
#define VG(name, ...) int name(void *vg, ##__VA_ARGS__) { return 0; }
VG(vgcanvas_save) VG(vgcanvas_restore) VG(vgcanvas_begin_path) VG(vgcanvas_close_path) VG(vgcanvas_fill) VG(vgcanvas_stroke)
int vgcanvas_translate(void *vg, float x, float y) { return 0; }
int vgcanvas_move_to(void *vg, float x, float y) { return 0; }
int vgcanvas_line_to(void *vg, float x, float y) { return 0; }
int vgcanvas_arc(void *vg, float x, float y, float r, float a, float b, int ccw) { return 0; }
int vgcanvas_set_fill_color(void *vg, unsigned c) { return 0; }
int vgcanvas_set_stroke_color(void *vg, unsigned c) { return 0; }
int vgcanvas_set_line_width(void *vg, float w) { return 0; }
int vgcanvas_set_fill_linear_gradient(void *vg, float a, float b, float c, float d, unsigned e, unsigned f) {
    return 0;
}
void draw_centred(void *canvas, const unsigned *s, unsigned n, const void *r, unsigned px, unsigned color) {
    if (ntexts == 64) return;
    memcpy(texts[ntexts].r, r, sizeof texts[ntexts].r);
    texts[ntexts].px = px, texts[ntexts].color = color;
    for (unsigned i = 0; i < n && i < 31; ++i) texts[ntexts].s[i] = (char)s[i], texts[ntexts].s[i + 1] = 0;
    ++ntexts;
}
/* iPod builds' theme: Classic's Graphite light tone, or Minimal's fill. */
static int shim_classic_on = 1;
unsigned accent_tone(int tone) { return shim_classic_on ? 0x6e6e6e : 0xeeeeec; }
void shim_classic(int on) { shim_classic_on = on; }
int widget_set_prop_str(void *x, const char *k, const char *v) {
    if ((long)x == edit_widget && !strcmp(k, "keyboard")) snprintf(keyboard, sizeof(keyboard), "%s", v);
    if ((long)x == edit_widget && !strcmp(k, "input_type")) snprintf(input_type, sizeof(input_type), "%s", v);
    return 0;
}
const unsigned *widget_get_text(void *x) {
    static unsigned s[sizeof w->text];
    unsigned i = 0;
    for (; w[(long)x].text[i]; ++i) s[i] = (unsigned char)w[(long)x].text[i];
    s[i] = 0;
    return s;
}
int widget_get_text_utf8(void *x, char *s, unsigned size) {
    s[0] = 0;
    if (strlen(w[(long)x].text) < size) snprintf(s, size, "%s", w[(long)x].text);
    return 0;
}
int widget_set_focused(void *x, int v) {
    if ((long)x == edit_widget && focused != v) {
        focused = v;
        input_method_request(input_method(), v ? x : 0);
        if (v && !select_none) selected[0] = 0, selected[1] = strlen(w[edit_widget].text); /* stock's idle, 0x6263a0 */
        if (v) snprintf(at_focus, sizeof at_focus, "%s", w[edit_widget].text);
        if (v && w[edit_widget].focus) w[edit_widget].focus(0, 0);
    }
    return 0;
}
/* The stock keyboard window (4000) and its page panel (4001); the page it was switched to. */
static char page[16];
void *window_manager(void) { return (void *)3999L; }
void *widget_lookup(void *x, const char *name, int recursive) {
    if ((long)x == 3999 && !strcmp(name, "kb_default_t9")) return (void *)4000L;
    return (long)x == 4000 && !strcmp(name, "panel") ? (void *)4001L : 0;
}
int pages_set_active_by_name(void *x, const char *name) { if ((long)x == 4001) snprintf(page, sizeof(page), "%s", name); return 0; }
const char *shim_page(void) { return page; }
void shim_page_reset(void) { page[0] = 0; }
int edit_set_select(void *x, unsigned start, unsigned end) { selected[0] = start, selected[1] = end; return 0; }
unsigned shim_selected(int i) { return selected[i]; }
void shim_select_reset(void) { selected[0] = selected[1] = 0; }
const char *shim_edit(void) { return edit_widget ? w[edit_widget].text : ""; }
const char *shim_keyboard(void) { return keyboard; }
const char *shim_input_type(void) { return input_type; }
int shim_focused(void) { return focused; }
/* The edit on the page itself, its bottom in page y: T9's window starts at page y 30. */
int shim_edit_clear(void) { return edit_parent == 1 && edit_bottom <= 30; }
void shim_run(void);
/* Return with the keyboard up, as navigation.c's search_key does to an EDIT_NAME edit: emptied, then
 * blurred, which shuts the keyboard and reports EVT_VALUE_CHANGED. */
void shim_cancel(void) {
    w[edit_widget].text[0] = 0, focused = 0;
    input_method_request(im, 0);
    w[edit_widget].change(0, 0); shim_run();
}
/* Typing a value and closing the keyboard: the edit reports EVT_VALUE_CHANGED, as stock does only
 * for a text changed since the focus. */
void shim_type(const char *text) {
    assert(keyboard_owner == edit_widget);
    snprintf(w[edit_widget].text, sizeof w->text, "%s", text);
    input_method_request(input_method(), 0); /* stock Done closes T9 before reporting the value */
    if (strcmp(w[edit_widget].text, at_focus)) w[edit_widget].change(0, 0);
    if (w[edit_widget].action) w[edit_widget].action(0, 0); /* then EVT_IM_ACTION's own handler */
    shim_run();
}
/* The focus leaving the edit, as a tap on a row takes it: EVT_VALUE_CHANGED for a changed text. */
void shim_blur(void) {
    focused = 0;
    input_method_request(im, 0);
    if (strcmp(w[edit_widget].text, at_focus)) w[edit_widget].change(0, 0);
}
/* A T9 key: it replaces the selection, which here always runs to the end (stock's select-all), else
 * goes at the end, where stock's text setter leaves the cursor; "\b" deletes. */
void shim_key(const char *s) {
    char *t = w[edit_widget].text;
    unsigned n = strlen(t), at = selected[1] > selected[0] ? selected[0] : n && !strcmp(s, "\b") ? n - 1 : n;
    assert(keyboard_owner == edit_widget);
    t[at] = 0, selected[0] = selected[1] = 0;
    if (strcmp(s, "\b")) snprintf(t + at, sizeof w->text - at, "%s", s);
}
/* The rows: each one's y in the scroll view, and the last one's bottom. */
static int rows_bottom;
void *list_item_create(void *p, int x, int y, int ww, int h) { void *r = make(p, h); w[(long)r].y = y; rows_bottom = y + h; return r; }
int shim_row0_y(void) { for (int i = 2; i <= count; ++i) if (w[i].click) return w[i].y; return -1; }
int shim_rows_bottom(void) { return rows_bottom; }
void *label_create(void *p, int x, int y, int ww, int h) { void *r = make(p, h); w[(long)r].x = x; return r; }
void *hscroll_label_create(void *p, int x, int y, int ww, int h) { return label_create(p, x, y, ww, h); }
int hscroll_label_set_only_focus(void *x, int on) { return 0; }
int hscroll_label_set_ellipses(void *x, int on) { return 0; }
/* The theme's rows: a theme with its own pitch has its own text column and, as navigation.c's
 * theme_font, its own font size; the stock pitch's themes write none. */
static int shim_page_row = 48;
void shim_theme_rows(int h) { shim_page_row = h; }
int page_h(int h) { return h == 48 ? shim_page_row : h; }
int page_x(void) { return shim_page_row == 48 ? 36 : 20; }
int card_room(const char *dir, unsigned mb, unsigned pct) { return 1; }
int card_mounted(void) { return 0; }
int blob_io(const char *path, const char *tmp, void *buf, unsigned size, int write) { return 0; }
int blob_load(const char *path, void *buf, unsigned size, unsigned *fails) { return 1; } /* read faults: test/fw/test_peq_page.py */
void ringnav_wdt_long(void) {}
int theme_font(void *x, int role, int was) { if (shim_page_row != 48) w[(long)x].px = 27; return 0; }
/* The label starting with text on a row, or index i of the row reading it: x, px (0: the style's), height. */
int shim_label(const char *text, int i, int what) {
    for (int p = 2; p <= count; ++p)
        for (int k = p + 1; k <= count; ++k)
            if (w[p].click && w[k].parent == p && !strncmp(w[k].text, text, strlen(text))) {
                for (int l = k; l <= count; ++l)
                    if (w[l].parent == p && !i--) return what == 0 ? w[l].x : what == 1 ? w[l].px : w[l].h;
                return -1;
            }
    return -1;
}
/* coverflow.c's chevron: a textless child, marked. */
void row_into(void *item, int h) { chevrons[(long)make(item, h)] = 1; }
/* Whether the row reading text (as shim_click finds it) ends in list_into. */
int shim_chevron(const char *text) {
    for (int p = 2; p <= count; ++p) {
        char joined[400] = "";
        int into = 0;
        for (int i = p + 1; i <= count; ++i)
            if (w[i].parent == p) {
                into |= chevrons[i];
                if (w[i].text[0]) snprintf(joined + strlen(joined), sizeof(joined) - strlen(joined), "%s%s", *joined ? " " : "", w[i].text);
            }
        if (w[p].click && *joined && !strncmp(joined, text, strlen(text))) return into;
    }
    return -1;
}
/* settings.c's switch beside label: here a child after it reading On or Off, so a row reads
 * "Enabled On" as the value rows read. */
void list_toggle(void *label, const char *title, int on) {
    int row = w[(long)label].parent, sw = (long)label + 1;
    if (sw > count || w[sw].parent != row) sw = (int)(long)make((void *)(long)row, 48);
    snprintf(w[(long)label].text, sizeof w->text, "%s", title);
    snprintf(w[sw].text, sizeof w->text, "%s", on ? "On" : "Off");
}
void *list_view_create(void *p, int x, int y, int ww, int h) { return make(p, h); }
void *scroll_view_create(void *p, int x, int y, int ww, int h) { return make(p, h); }
int widget_use_style(void *x, const char *s) { return 0; }
int widget_set_text_utf8(void *x, const char *s) { snprintf(w[(long)x].text, sizeof w->text, "%s", s); return 0; }
unsigned widget_on(void *x, unsigned type, handler f, void *ctx) {
    long i = (long)x;
    if (type == 0x10c) { w[i].click = f; w[i].ctx = ctx; }
    else if (type == 0x0c) w[i].destroy = f;
    else if (type == 0x0e) w[i].change = f;
    else if (type == 0x10e) w[i].focus = f;
    else if (type == 0x13a) w[i].action = f;
    else if (type == 0x100) w[i].down = f;
    else if (type == 0x102) w[i].move = f;
    else if (type == 0x104) w[i].up = f;
    else w[i].keyup = f;
    return 1;
}
static int selection, offset, virtual_h;
int widget_get_prop_int(void *x, const char *k, int d) {
    return (long)x == 1 && !strcmp(k, "h") ? 290 : !strcmp(k, "_ringnav_index") ? selection
           : !strcmp(k, "yoffset") ? offset : d;
}
int widget_set_prop_int(void *x, const char *k, int v) {
    if (!strcmp(k, "style:normal:bg_color")) w[(long)x].bg = v;
    if (!strcmp(k, "style:normal:font_size")) w[(long)x].px = v;
    if ((long)x == edit_widget && !strcmp(k, "select_none_when_focused")) select_none = v;
    if (!strcmp(k, "_ringnav_index")) selection = v;
    if (!strcmp(k, "virtual_h")) virtual_h = v;
    return 0;
}
int widget_destroy_children(void *x) { assert(!keyboard_owner); count = 1; return 0; }
int widget_resize(void *x, int ww, int h) { w[(long)x].h = h; return 0; }
int scroll_view_set_offset(void *x, int a, int b) { offset = b; return 0; }
int shim_selection(void) { return selection; }
int shim_offset(void) { return offset; }
int shim_virtual_h(void) { return virtual_h; }
void shim_select(int i) { selection = i; }
void shim_scroll(int y) { offset = y; } /* a touch scroll */
int shim_parent(int x) { return w[x].parent; }
int shim_h(int x) { return w[x].h; }
int widget_invalidate_force(void *x, void *y) { return 0; }
int window_manager_close_window_force(void *wm, void *w) { return 0; }
unsigned timer_add(int (*f)(const void *), void *ctx, unsigned ms) { timer_fn = f; return ++timers; }
int timer_remove(unsigned id) { timer_fn = 0; ++removed; return 0; }
int navigator_back(void) { return ++backs; }
int navigator_to_with_context(const char *page, const void *ctx) { return 0; }
void shortcut_notice(void *page, const char *text) {}
static int eqflag = -1;
int config_value(const char *s, const char *k, int n, int def) { return eqflag < 0 ? def : eqflag; }
int write_int_config(int v, const char *s, const char *k) { if (!strcmp(s, "PLAYSET") && !strcmp(k, "EQFLAG")) eqflag = v; return 0; }
int shim_eqflag(void) { return eqflag; }

int peq_page_init(void *page, void *context);
int shim_open(void) { count = 1; w[1].destroy = w[1].keyup = 0; return peq_page_init((void *)1, 0); }
int shim_pending(void) { return timer_fn != 0; }
int shim_removed(void) { return removed; }
unsigned char shim_flag(void) { return g_equalizer_flag; }
static int eq_following;
void shim_following(int on) { eq_following = on; }
int pod_value(int i) { return i == POD_EQ_OUTPUT ? eq_following : 0; } /* EQ per Output's, settings.c's */
const char *tr(const char *en) { return en; } /* language.c's, with no language: English */
const char *tr_key(const char *key) { return key; }
int ringnav_eq_output_toggle(void) { eq_following = !eq_following; return 1; }
const char *eq_preset_output(const peq_preset *p) { return 0; }
void shim_run(void) { int (*f)(const void *) = timer_fn; timer_fn = 0; if (f) f(0); }
/* Click the row whose labels, caption and value joined by a space, start with text; optionally let
 * the deferred render run (1), or only find it (2). */
int shim_click(const char *text, int run) {
    for (int p = 2; p <= count; ++p) {
        char joined[400] = "";
        for (int i = p + 1; i <= count; ++i)
            if (w[i].parent == p && w[i].text[0]) snprintf(joined + strlen(joined), sizeof(joined) - strlen(joined), "%s%s", *joined ? " " : "", w[i].text);
        if (w[p].click && *joined && !strncmp(joined, text, strlen(text))) {
            if (run == 2) return 1; /* only look */
            w[p].click(w[p].ctx, 0);
            if (run) shim_run();
            return 1;
        }
    }
    return 0;
}
int shim_row_y(const char *text) {
    for (int p = 2; p <= count; ++p)
        for (int i = p + 1; i <= count; ++i)
            if (w[p].click && w[i].parent == p && !strncmp(w[i].text, text, strlen(text))) return w[p].y;
    return -1;
}
void shim_return(void) { int event[8] = {0}; event[6] = 170; w[1].keyup(0, event); shim_run(); }
void shim_close(void) { w[1].destroy((void *)1L, 0); } /* ctx: the page, as widget_on's */
const char *shim_title(void) { /* past the list, 48 high with one row */
    for (int i = 3; i <= count; ++i) if (w[i].parent == 1 && w[i].h == 48) return w[i].text;
    return "";
}
int shim_list_height(void) { return w[2].h; } /* the list view is the page's first child */
/* The Simple tab: its view the page's child with a press handler, the tab bar the 48px one. Centre's
 * single press runs at once; a double press is the screen's. */
static int offs;
static int child(int bar) {
    for (int i = count; i > 1; --i) if (w[i].parent == 1 && w[i].down && (w[i].h == 48) == bar) return i;
    return 0;
}
void stop_timer(unsigned *t) { if (*t) timer_remove(*t); *t = 0; }
void rearm(unsigned *t, int (*fn)(const void *), unsigned ms) { stop_timer(t); *t = timer_add(fn, 0, ms); }
int center_press(unsigned *timer, unsigned *at, int (*single)(const void *), int scrubbing) {
    single(0); return 1;
}
int on_wm_keyup_fun(void *a, void *b) { return ++offs; }
void screen_off(void) { on_wm_keyup_fun(0, 0); }
int widget_to_local(void *x, void *xy) { return 0; }
int eq_key(void *top, unsigned key);
int shim_e3_key(int k) { return eq_key((void *)1, (unsigned[]){KEY_PREV, KEY_NEXT, KEY_CENTER}[k]); }
void shim_e3_return(void) { int event[8] = {0}; event[EVENT_KEY / 4] = KEY_RETURN; w[1].keyup(0, event); }
int shim_e3_touch(int type, int x, int y) {
    int event[8] = {0}, view = child(0);
    event[EVENT_TYPE / 4] = type; event[EVENT_X / 4] = x; event[EVENT_Y / 4] = y;
    handler f = type == EVT_POINTER_DOWN ? w[view].down : type == EVT_POINTER_UP_BEFORE ? w[1].up : w[1].move;
    return f ? f(0, event) : -1;
}
/* A tap on the tab bar at x, and the render it asks for. */
int shim_tab_touch(int x) {
    int event[8] = {0}, bar = child(1);
    event[EVENT_X / 4] = x;
    if (!bar) return 0;
    w[bar].down(0, event); shim_run(); return 1;
}
const char *shim_e3_title(void) {
    for (int i = count; i > 1; --i) if (w[i].parent == 1 && w[i].h == 48) return w[i].text;
    return "";
}
int shim_timers(void) { return timers; }
/* 3EQ's page painted black first, as the window's background is; then its rectangles and captions. */
void peq_paint(void *w, void *canvas);
const unsigned *shim_e3_paint(void) {
    static char canvas[0x100], lcd[0x100];
    *(void **)(canvas + CANVAS_LCD) = lcd;
    for (int i = 0; i < 290 * 375; ++i) screen[i] = 0xff000000u;
    ntexts = 0;
    peq_paint((void *)(long)child(0), canvas);
    peq_paint((void *)(long)child(1), canvas); /* the tabs, at the page's origin as the view is */
    return screen;
}
int shim_texts(void) { return ntexts; }
const char *shim_text(int i, int *r, unsigned *px, unsigned *color) {
    memcpy(r, texts[i].r, sizeof texts[i].r); *px = texts[i].px; *color = texts[i].color; return texts[i].s;
}
int shim_backs(void) { return backs; }
unsigned shim_list_bg(void) { return (unsigned)w[2].bg; }
