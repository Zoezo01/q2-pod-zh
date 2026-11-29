/* System settings → Network's own rows: Link Last.fm, then card apps (row=network, addon.c), a
 * VPN's say, after stock's rows. */
#include "navigation.h"

/* Stock's DLNA, AirPlay and Wi-Fi File Transfer, then Link Last.fm while .scrobble.ini has
 * Last.fm's API pair or the build has Q2 Pod's own (lastfm_link.c), then card apps whose q2app says
 * row=network, by name, such as a VPN. A Q2 with neither shows stock's page as is. Hooked on
 * stock's systemset_netservice_page_init (tools/build.py). */
int ringnav_netservice(void *win, void *ctx) {
    int result = stock_netservice_trampoline(win, ctx), linkable = 0;
    void *view = win ? widget_lookup(win, "scroll_view_netservice", 1) : (void *)0;
    if (view) scrobble_ready(&linkable);
    if (linkable)
        widget_set_text_utf8(list_row_core(view, "local_scrobble", lastfm_link, 0, 220, 1),
                             tr("Link Last.fm"));
    for (int k = 0, n = view ? addon_network() : 0; k < n; ++k)
        widget_set_text_utf8(
            /* navigation.c list_row_into's settings row, its label clear of the chevron */
            list_row_core(view, addon_network_icon(k), addon_network_open, (void *)(long)k, 220, 1),
            addon_network_name(k));
    return result;
}
