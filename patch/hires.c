/* Library -> Hi-Res uses the usual artist, album and song pages. Its filter belongs to the
 * page opened here, including its first load inside navigator_to_with_context and all the
 * detail pages above it. The saved choice only decides which page to open next time. */
#include "navigation.h"

int hires_active __attribute__((section(".scratch")));

int hires_view(void) { return config_value("Q2POD", "HIRESVIEW", 3, 0); }
void hires_pick(int view) {
    if (view != hires_view() && write_int_config(view, "Q2POD", "HIRESVIEW"))
        toast(tr("Save failed; settings unchanged"));
}

static int hires_closed(void *ctx, event_t *event) {
    hires_active = 0;
    return 0;
}

int hires_open(void *ctx, event_t *event) {
    int view = hires_view();
    widget_t *wm = window_manager(), *before = window_manager_get_top_window(wm);
    hires_active = 1;
    if (view == 2)
        navigator_to_with_context("localmusic/allmusic_page", (void *)0xf002);
    else
        shortcut_open(SHORTCUT_ARTISTS + view, 0, ctx, event); /* Home's Artists, then Albums */
    widget_t *page = window_manager_get_top_window(wm);
    if (!page || page == before)
        hires_active = 0;
    else if (!widget_on(page, EVT_DESTROY, hires_closed, page)) {
        hires_active = 0;
        window_manager_close_window_force(wm, page);
    }
    return 0;
}

/* Keep stock's row, icon, translated caption and position, on Home's list too. The hold
 * recognises the button by this binding, independent of which rows are hidden. */
void hires_bind(widget_t *row) {
    if (!widget_count_children(row)) return;
    widget_t *button = widget_get_child(row, 0);
    void *item = click_bound(button, 0);
    if (item && widget_on(button, EVT_CLICK, hires_open, button))
        widget_off_by_func(button, EVT_CLICK, P(item, 12), P(item, 0));
}
