/* System settings → Power → Sleep Timer and the shortcuts to the same page. */
#include "navigation.h"

/* Stock's check_to_poweroption counts down g_sleep_time once per second while g_sleepflag is on,
 * then clears the flag and powers off. Round up so a minute still reads 1 min a second later. */
static int time_left(char *t, unsigned size) {
    int s = I(g_sleep_time, 0);
    if (!g_sleepflag || s <= 0) return 0;
    int left = (s + 59) / 60;
    if (left < 60)
        tk_snprintf(t, size, tr("Sleep Timer: %d min"), left);
    else
        tk_snprintf(t, size, tr("Sleep Timer: %d:%02d"), left / 60, left % 60);
    return 1;
}

/* The row is the one systemset_powermanager_page_init builds first: its list_item and
 * button both named "0" (its index), the title the button's hscroll_label with tr_text
 * powerm_sleep. Running, the title reads "Sleep Timer: 45 min", from an hour "Sleep Timer: 1:30".
 * The longest, "59 min" and "23:59", are 176 and 163 px at Classic's 27, 181 and 171 at the
 * others' 24. Otherwise stock's tr_text again, translated.
 * ponytail: read as Power opens and comes back to the front, it doesn't tick while Power stays
 * open; the page's timer would. */
static int sleep_text(void *ctx, event_t *event) {
    widget_t *view = widget_lookup(ctx, "scroll_view_powermanager", 1),
             *item = view ? widget_lookup(view, "0", 0) : (void *)0,
             *button = item ? widget_lookup(item, "0", 0) : (void *)0;
    widget_t *title = button ? widget_lookup_by_type(button, "hscroll_label", 0) : (void *)0;
    if (!title) return 0;
    char t[96];
    if (time_left(t, sizeof t))
        widget_set_text_utf8(title, t);
    else
        widget_set_tr_text(title, "powerm_sleep");
    return 0;
}

void sleep_row(widget_t *win) {
    if (!win) return;
    sleep_text(win, (void *)0);
    widget_on(win, EVT_WINDOW_FOREGROUND, sleep_text, win);
}

enum { STEP = 15, PRESETS = 8 };
#define LAST "_sleep_minutes"

/* Insert the saved duration before the next longer preset. Zero means it is a preset. */
static int extra_row(int last) {
    if (last > PRESETS * STEP) return PRESETS + 1;
    return last % STEP ? last / STEP + 1 : 0;
}

static int minutes_at(int row, int last) {
    int extra = extra_row(last);
    if (!extra || row < extra) return row * STEP;
    return row == extra ? last : (row - 1) * STEP;
}

/* Only an explicit choice changes the countdown. Off leaves the last duration to start again. */
static int start(widget_t *win, int minutes) {
    int save = minutes && minutes != widget_get_prop_int(win, LAST, 0);
    I(g_sleep_time, 0) = minutes * 60;
    g_sleepflag = minutes != 0;
    navigator_back();
    if (save && write_int_config(minutes, "Q2POD", "SLEEPMIN"))
        toast(tr("Timer started. Could not save duration"));
    return 0;
}

static int pick(void *ctx, event_t *event) {
    int i = (int)(long)ctx;
    widget_t *win = window_manager_get_top_window(window_manager());
    return start(win, minutes_at(i, widget_get_prop_int(win, LAST, 30)));
}

static int custom_start(void *ctx, event_t *event) {
    if (!fields(ctx)) return 0; /* a release after Return has hidden the fields */
    int minutes =
        I(field_widget(ctx, 0), SELECTOR_INDEX) * 60 + I(field_widget(ctx, 1), SELECTOR_INDEX);
    if (minutes) return start(ctx, minutes);
    toast(tr("Choose at least one minute"));
    return 0;
}

static void custom_show(widget_t *win, int show) {
    widget_set_visible(widget_lookup(win, "_sleep_list", 1), !show, 0);
    widget_set_visible(widget_lookup(win, "view_sleep", 1), show, 0);
    if (show) {
        int last = widget_get_prop_int(win, LAST, 30);
        text_selector_set_selected_index(field_widget(win, 0), last / 60);
        text_selector_set_selected_index(field_widget(win, 1), last % 60);
        field_set(win, 0);
    }
}

static int custom(void *ctx, event_t *event) {
    custom_show(window_manager_get_top_window(window_manager()), 1);
    return 0;
}

static int back(void *ctx, event_t *event) {
    if (I(event, EVENT_KEY) != KEY_RETURN || !fields(ctx)) return page_keyup(ctx, event);
    custom_show(ctx, 0);
    return STOP;
}

/* Use the page's empty navbar for the standard list. Its sibling view_sleep already holds the
 * exact-time selectors. Stock's init would bind Return to OK and its switch would zero the timer.
 */
extern int stock_sleeptimer_trampoline(widget_t *win, void *ctx);
int ringnav_sleeptimer(widget_t *win, void *ctx) {
    widget_t *body = win ? widget_lookup(win, "view_navbar", 1) : 0;
    widget_t *panel = win ? widget_lookup(win, "view_sleep", 1) : 0;
    widget_t *button = panel ? widget_lookup(panel, "btn_enter", 1) : 0;
    if (!body || !button || !widget_lookup(panel, "tselector_hour", 1) ||
        !widget_lookup(panel, "tselector_min", 1))
        return stock_sleeptimer_trampoline(win, ctx);
    int last = config_value("Q2POD", "SLEEPMIN", 24 * 60, 30);
    if (!last) last = 30;
    prop(win, LAST, last);
    widget_on(win, EVT_KEY_UP, back, win);
    widget_set_visible(panel, 0, 0);
    widget_set_text_utf8(button, tr("Start"));
    widget_on(button, EVT_CLICK, custom_start, win);
    widget_move_resize(body, 0, 0, 375, client_h());
    widget_set_enable(body, 1);
    char t[96];
    int running = time_left(t, sizeof t);
    int extra = extra_row(last), n = PRESETS + (extra != 0);
    int selected = extra ? extra : last / STEP;
    widget_t *view = page_list(win, body, 0, running ? t : tr("Sleep Timer"), n + 2, 48);
    widget_set_name(P(view, W_PARENT), "_sleep_list");
    page_row_detail(view, 0, tr("Off"), 0, pick);
    for (int i = 1; i <= n; ++i) {
        int minutes = minutes_at(i, last);
        tk_snprintf(t, sizeof t, tr("%d min"), minutes);
        page_row_detail(view, i, t, 0, pick);
    }
    page_row_into(view, n + 1, tr("Custom"), custom);
    ringnav_select(view, running ? 0 : selected, n + 2);
    return 0;
}
