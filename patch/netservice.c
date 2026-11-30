/* System settings → Network's own rows: Link Last.fm, then card apps (row=network, addon.c), a
 * VPN's say, after stock's rows. */
#include "navigation.h"

/* Automatic Uploads: [SCROBBLE] AUTO (scrobble_ui.c's scrobble_auto). The switch reads the file
 * after each write, so it shows what was saved. */
static void auto_text(widget_t *label) {
    list_toggle(label, tr("Automatic Uploads"), scrobble_flag("AUTO"));
}
static int auto_click(void *label, event_t *event) {
    scrobble_auto_set(!scrobble_flag("AUTO"));
    auto_text(label);
    return 0;
}
/* The row shows while an upload is possible, so it appears when Link Last.fm comes back to Network
 * linked. AUTO is read again too: three failed uploads write it 0. */
static int auto_shown(void *label, event_t *event) {
    widget_t *item = P(P(label, W_PARENT), W_PARENT);
    auto_text(label);
    widget_set_visible(item, scrobble_ready(0) != 0, 0);
    widget_layout(P(item, W_PARENT));
    return 0;
}

/* Stock's DLNA, AirPlay and Wi-Fi File Transfer, then Link Last.fm while .scrobble.ini has
 * Last.fm's API pair or the build has Q2 Pod's own (lastfm_link.c), and Automatic Uploads, then
 * card apps whose q2app says row=network, by name, such as a VPN. A Q2 with neither shows stock's
 * page as is. Hooked on stock's systemset_netservice_page_init (tools/build.py). */
int ringnav_netservice(void *win, void *ctx) {
    int result = stock_netservice_trampoline(win, ctx), linkable = 0, ready = 0;
    void *view = win ? widget_lookup(win, "scroll_view_netservice", 1) : (void *)0;
    if (view) ready = scrobble_ready(&linkable);
    if (linkable)
        widget_set_text_utf8(list_row_core(view, "local_scrobble", lastfm_link, 0, 220, 1),
                             tr("Link Last.fm"));
    if (linkable || ready) {
        widget_t *label = list_row(view, "local_scrobble", 0, 0);
        widget_on(P(label, W_PARENT), EVT_CLICK, auto_click, label);
        widget_on(win, EVT_WINDOW_FOREGROUND, auto_shown, label);
        auto_text(label);
        widget_set_visible(P(P(label, W_PARENT), W_PARENT), ready != 0, 0);
    }
    for (int k = 0, n = view ? addon_network() : 0; k < n; ++k)
        widget_set_text_utf8(
            /* navigation.c list_row_into's settings row, its label clear of the chevron */
            list_row_core(view, addon_network_icon(k), addon_network_open, (void *)(long)k, 220, 1),
            addon_network_name(k));
    return result;
}
