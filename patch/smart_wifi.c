/* Smart Wi-Fi: the radio off while nothing uses the network, back for what needs it. */
#include "navigation.h"

/* Smart Wi-Fi (docs/internals.md#smart-wi-fi): with Power's row on and the user's Wi-Fi switch on,
 * the radio goes off once nothing has needed the network for SMART_IDLE_MS, and comes back as soon
 * as something does. Both go through stock's own switch, wifi_switch, as Quick Settings and the
 * Wi-Fi page call it: off clears its flags, stops SyncLink's server and runs networkStop
 * (network_checkstatus then sends ips=1), on runs networkStart's background wifi_connect.sh. Its
 * last act, the WIFI= write, is dropped for these (smart_config), so config.ini, a reboot and the
 * user's own switch stay stock's. off: Smart Wi-Fi turned the radio off; quiet: its own toggle
 * runs; busy_at: the last use; woke_at: its last wake, whose link smart_wifi_wait's callers wait
 * for; up: the link at the last poll; armed: the row was on then; hold_*: the action held for the
 * link (smart_hold), its argument, the page it was pressed on and that page's name, and the timer;
 * held: that action runs now, so it is never held again; lone: 1 from an automatic scrobble
 * upload's own wake (smart_wifi_auto) until anything else uses the radio or it is switched again,
 * 2 once that upload's try is over (smart_wifi_release): the radio goes SMART_RELEASE_MS after its
 * last use, not SMART_IDLE_MS; wlan_at: the last poll with a radio in use, or q2wlan's last run
 * (wlan_poll). */
static struct {
    unsigned at, busy_at, woke_at, hold_timer, wlan_at;
    int off, quiet, armed, up, held, lone;
    int (*hold_fn)(void *, event_t *);
    void *hold_ctx;
    widget_t *hold_win;
    char hold_name[32];
    int linked_at_sleep;
} sw __attribute__((section(".scratch")));

/* Stock's own conditions for its switch: the network module up for Wi-Fi (NET_TYPE 2; networkStart
 * and networkStop do nothing otherwise), its first scan taken (wifi_initstatus 0, which Quick
 * Settings and the Wi-Fi page require) and no connect half done (wifi_connectstatus 1, the Wi-Fi
 * page's); never in test mode, while powering off or in the first-boot guide, where
 * on_wm_timer_networkstatus also leaves the network alone. */
static int smart_ready(void) {
    return *(volatile int *)NET_TYPE == 2 && !wifi_initstatus && wifi_connectstatus != 1 &&
           !g_testmode_flag && g_poweroff_state != 2 && (signed char)g_guideflag <= 0;
}

/* wifi_switch(1) for Smart Wi-Fi: the radio off when g_wififlag is set, else back on. */
static void smart_switch(unsigned now) {
    int wake = !g_wififlag;
    /* The supplicant records the MHz of a completed join in /run. Only hand them to
     * the next automatic start, after switching off a working link. A failed wake
     * must not leave a hint for a second attempt. */
    if (wake) {
        unlink("/run/q2-wifi-first");
        if (sw.linked_at_sleep) rename("/run/q2-wifi-joined", "/run/q2-wifi-first");
        sw.linked_at_sleep = 0;
    } else
        sw.linked_at_sleep = sw.up;
    sw.quiet = 1;
    wifi_switch(1);
    sw.quiet = 0;
    sw.off = !g_wififlag;
    if (wake) sw.woke_at = now | !now; /* never 0; |1 would eat a millisecond when now is even */
    sw.busy_at = now;
    sw.lone = 0;
}

/* Streaming's page and the Wi-Fi page: Smart Wi-Fi's radio back at once. */
void smart_wake(void) {
    if (sw.off && smart_ready()) smart_switch(time_now_ms());
}

/* write_int_config's hook (ringnav_write_config): wifi_switch's last act writes SYSSET WIFI. Smart
 * Wi-Fi's own toggles skip it (1). Any other is the user's (Quick Settings, the Wi-Fi page, test
 * mode): Smart Wi-Fi forgets it had the radio off and counts SMART_IDLE_MS from now (0). */
int smart_config(const char *section, const char *key) {
    if (tk_strcmp(section, "SYSSET") || tk_strcmp(key, "WIFI")) return 0;
    if (!g_wififlag) unlink(WLAN_WANT); /* a wifi_connect.sh still waiting for the chip gives up */
    if (sw.quiet) return 1;
    sw.off = sw.linked_at_sleep = 0;
    unlink("/run/q2-wifi-first");
    sw.woke_at = 0;
    sw.busy_at = time_now_ms();
    sw.lone = 0;
    return 0;
}

/* systemset_wifi_page_init: the Wi-Fi page builds its switch from g_wififlag, so the radio comes
 * back first and the page shows the user's setting. */
int ringnav_wifi_page(widget_t *win, void *ctx) {
    /* The picker needs every channel, even if an automatic wake already left a hint. */
    sw.linked_at_sleep = 0;
    unlink("/run/q2-wifi-first");
    smart_wake();
    return stock_wifi_page_trampoline(win, ctx);
}

/* A page that uses the network, open anywhere in the window stack: Streaming and its services'
 * pages (a card app's, its QR code and a source's or station's Now Playing, Tidal's but Tidal
 * Downloads),
 * Library's App Store, AirPlay's, Network service, SyncLink, the Wi-Fi page, Wi-Fi transfer and
 * their dialogs, and the online lyrics and cover search. */
static int net_page_open(void) {
    static const char *const pages[] = {
        "stream_page",       "sourcenp_page",       "addon_page",      "qrcode_page",
        "apps_page",         "airplay_page",        "netservice_page", "synclink_page",
        "wifi_page",         "wifitransport_page",  "editwifi_dialog", "kbwifiadd_dialog",
        "kbwifipass_dialog", "onlinematching_page", "tidal_"
    };
    widget_t *wm = window_manager();
    for (unsigned i = 0, n = widget_count_children(wm); i < n; ++i) {
        const char *name = widget_get_prop_str(widget_get_child(wm, i), "name", "");
        if (!tk_strcmp(name, "tidal_downloads")) continue; /* the card's tracks */
        /* A wifi=0 app's page and the Now Playing it opens, unless showing a station. */
        if ((!tk_strcmp(name, "addon_page") ||
             (!tk_strcmp(name, "sourcenp_page") && !station_status())) &&
            addon_offline())
            continue;
        for (unsigned k = 0; k < sizeof pages / sizeof *pages; ++k)
            if (tk_str_start_with(name, pages[k])) return 1;
    }
    return 0;
}

/* Something needs the network: a USB cable in; AirPlay or DLNA on (Network service), SyncLink over
 * Wi-Fi or a SyncLink session, Wi-Fi transfer; a stock stream queue (Tidal's: the types
 * on_wm_timer_networkstatus stops once offline, whatever it is doing, as Play must fetch its URL at
 * once), a station playing, a card app running, Network Update's download or an Apps job,
 * Download Album Lyrics, a Tidal download or an action held for the link (smart_hold); music
 * playing with a card app on the card that asked for the radio then (q2app wifiplay=1,
 * addon_wifiplay); a running app asking via .state (wifi_hold=1, addon_wifi_hold), while the link
 * is up: its ask keeps a link, and never brings the radio back or holds one with no link; or a page
 * above. A scrobble upload and a time sync pending on a link need it too (smart_poll), and are an
 * automatic upload's own. */
static int smart_needed(void) {
    unsigned type = (unsigned)mclGetPlayType();
    return g_usbdet_value || g_airplayflag || g_dlnaflag || g_synclinkflag == 2 ||
           g_syncLink_status || g_wifitransport_flag || airplayGetFlag() == 2 || type - 2 < 2 ||
           type - 0xf1 < 2 || station_status() == 2 || addon_running() || netupdate_busy() ||
           album_lyrics_busy() || tidal_busy() || sw.hold_timer || addon_wifiplay() ||
           (sw.up && addon_wifi_hold()) || net_page_open();
}

/* With Wi-Fi off, the user's switch or Smart Wi-Fi's, stock only takes wlan0 down and the chip's
 * Wi-Fi side stays powered. Once Bluetooth has been off too for WLAN_OFF_MS, q2wlan (build.py)
 * switches it off in the background; wifi_connect.sh brings it back before the supplicant starts.
 * wlan0 is there again after a Standby, which reloads the drivers, so this looks each time. */
static void wlan_poll(unsigned now) {
    if (g_wififlag || g_bluetoothflag || !sw.wlan_at || !smart_ready()) {
        sw.wlan_at = now | !now;
    } else if (now - sw.wlan_at >= WLAN_OFF_MS) {
        sw.wlan_at = now | !now;
        if (!access("/sys/class/net/wlan0", 0)) system("/usr/bin/q2wlan off &");
    }
}

/* power_poll, every SMART_POLL_MS. The row off, or the user's Wi-Fi off: stock's, and a radio Smart
 * Wi-Fi had off comes back. Otherwise a use or a new link restarts the count, a use wakes the
 * radio, and SMART_IDLE_MS without one, associated or not, turns it off: SMART_RELEASE_MS once an
 * automatic upload that woke it for itself is over, unless anything else has needed it since. */
void smart_poll(void) {
    unsigned now = time_now_ms();
    if (sw.at && now - sw.at < SMART_POLL_MS) return;
    sw.at = now | !now;
    wlan_poll(now);
    /* ponytail: while stock refuses its switch (smart_ready), a waiter that asks after this expiry
     * starts another SMART_CONNECT_MS: one more 15 s at most; keep each waiter's own start if it
     * bites. */
    if (sw.woke_at && now - sw.woke_at >= SMART_CONNECT_MS) sw.woke_at = 0;
    if (!st.smart_wifi || (!g_wififlag && !sw.off)) {
        sw.armed = sw.lone = 0;
        smart_wake();
        return;
    }
    int up = networkGetConnectStatus() > 0;
    if (!sw.armed || (up && !sw.up))
        sw.busy_at = now; /* turned on, or a new link: time sync first */
    sw.armed = 1;
    sw.up = up;
    int other = smart_needed();
    if (other || scrobble_busy() || (g_syncnettime_flag && up)) {
        sw.busy_at = now;
        if (other) sw.lone = 0;
        smart_wake();
    } else if (!sw.off && now - sw.busy_at >= (sw.lone == 2 ? SMART_RELEASE_MS : SMART_IDLE_MS) &&
               smart_ready())
        smart_switch(now);
}

/* Smart Wi-Fi has the radio off (the user's switch is on). */
int smart_wifi_off(void) { return sw.off; }

/* Something that needs the link starting (a card app's launch, a station, a press held
 * for it, an automatic scrobble upload through smart_wifi_auto): Smart Wi-Fi's radio woken now if
 * it is off, and 1 while that wake's link is not up yet, SMART_CONNECT_MS at most, so the caller
 * waits for it; then, or with the radio as the user left it, 0, and the caller goes on as stock's
 * would. Up is both the status bar's bars, which the payload's own actions check (get_wifisignal),
 * and the monitor thread's connect status, which stock's check (networkGetConnectStatus): each
 * comes from its own poll, about a second apart. Each ask is a use: the radio is no automatic
 * upload's alone (lone) after it. */
int smart_wifi_wait(void) {
    sw.lone = 0;
    if (!sw.off && !sw.woke_at) return 0;
    unsigned now = time_now_ms();
    sw.busy_at = now;
    if (sw.off && !sw.woke_at) sw.woke_at = now | !now; /* the wait counts from the ask */
    if (sw.off && smart_ready()) smart_switch(now);
    if (now - sw.woke_at < SMART_CONNECT_MS &&
        (sw.off || get_wifisignal() <= 0 || networkGetConnectStatus() <= 0))
        return 1;
    sw.woke_at = 0;
    return 0;
}

/* The automatic scrobble upload's smart_wifi_wait (scrobble_ui.c scrobble_auto): a radio this wakes
 * is the upload's alone (lone 1) until anything else uses it, and once the upload's try is over
 * (smart_wifi_release) it goes SMART_RELEASE_MS after its last use, not SMART_IDLE_MS. */
int smart_wifi_auto(void) {
    int off = sw.off, wait = smart_wifi_wait();
    if (off && !sw.off) sw.lone = 1;
    return wait;
}

/* The automatic upload's try is over: sent, failed, or no link after its wake. */
void smart_wifi_release(void) {
    if (sw.lone) sw.lone = 2;
}

/* The page in use: the top window, past stock's self-closing overlays: toasts (msginfo_dialog, ours
 * or stock's) and the volume (volume_dialog, which a wheel turn opens over a toast). */
static widget_t *page_in_use(void) {
    widget_t *wm = window_manager();
    for (int i = (int)widget_count_children(wm) - 1; i >= 0; --i) {
        widget_t *w = widget_get_child(wm, i);
        const char *name = widget_get_prop_str(w, "name", "");
        if (tk_strcmp(name, "msginfo_dialog") && tk_strcmp(name, "volume_dialog")) return w;
    }
    return (void *)0;
}

static int hold_link(const void *unused) {
    /* A page closing mid-slide is still the top window (iPod): the next tick looks again. */
    if (window_manager_is_animating(window_manager())) return 8; /* RET_REPEAT */
    widget_t *win = sw.hold_win;
    int held = page_in_use() == win; /* compared first: a closed page is never read */
    if (held && smart_wifi_wait()) return 8;
    int (*fn)(void *, event_t *) = sw.hold_fn;
    sw.hold_fn = 0;
    sw.hold_timer = 0;
    if (held && !tk_strcmp(widget_get_prop_str(win, "name", ""), sw.hold_name)) {
        sw.held = 1; /* a radio that could not come back fails it now, as without Smart Wi-Fi */
        fn(sw.hold_ctx, (void *)0);
        sw.held = 0;
    }
    return 0;
}

/* An action that needs the link, pressed while Smart Wi-Fi brings the radio back (smart_wifi_wait),
 * on page (any page when 0): 1, "Connecting to Wi-Fi…", and fn(ctx, 0) runs from a 500 ms timer
 * once the link is up, or SMART_CONNECT_MS on (to fail as it would have), if the page it was
 * pressed on is still the one in use past toasts and the volume overlay; otherwise it is dropped.
 * 0: it runs now, as without Smart Wi-Fi: the radio as the user left it, the link up, another page,
 * or no timer. One waits at a time: a press while one waits takes its place, link or not, so it
 * never runs beside the held one. fn reads no event. */
int smart_hold(int (*fn)(void *, event_t *), void *ctx, const char *page) {
    widget_t *win = page_in_use();
    const char *name = win ? widget_get_prop_str(win, "name", "") : "";
    if (sw.held || !win || (page && tk_strcmp(name, page)) || strlen(name) >= sizeof sw.hold_name)
        return 0;
    if (!sw.hold_timer &&
        (!smart_wifi_wait() || !(sw.hold_timer = timer_add(hold_link, (void *)0, 500))))
        return 0;
    sw.hold_fn = fn;
    sw.hold_ctx = ctx;
    sw.hold_win = win;
    tk_snprintf(sw.hold_name, sizeof sw.hold_name, "%s", name);
    toast(tr("Connecting to Wi-Fi\xe2\x80\xa6"));
    return 1;
}

/* A press of the payload's that needs the link, fn(ctx, event) itself: 1, it goes on; 0, it waits
 * for Smart Wi-Fi's link (smart_hold) or, with none coming, "Connect to Wi-Fi first". Held first,
 * so a second press after the link is up but before the held one runs joins it rather than running
 * beside it (and cancelling it). */
int need_link(int (*fn)(void *, event_t *), void *ctx) {
    if (smart_hold(fn, ctx, 0)) return 0;
    if (get_wifisignal() > 0) return 1;
    toast(tr("Connect to Wi-Fi first"));
    return 0;
}

/* Stock actions that check the link once (networkGetConnectStatus) and say msg_notnetwork without
 * it, held the same way: Streaming's Tidal row, Network service's Wi-Fi transfer and Now Playing
 * More's online lyrics and cover match. None reads its event, and the rows are found again by name
 * (stock names each row's list_item and button by its index and reads only that name), so nothing
 * pressed is kept but the page. */
static int row_of(widget_t *button) {
    const char *name = widget_get_prop_str(button, "name", "");
    return name[0] >= '0' && name[0] <= '9' && !name[1] ? name[0] - '0' : -1;
}
static widget_t *held_row(widget_t *view, void *ctx) {
    char name[2] = { (char)('0' + (int)(long)ctx), 0 };
    return view ? widget_lookup(view, name, 1) : (void *)0; /* its list_item */
}
static int stream_row_again(void *ctx, event_t *unused) {
    /* in the rows' own view: Home's Library list, beside its Streaming list, names its rows so too
     */
    widget_t *row = held_row(widget_lookup(sw.hold_win, "scroll_view_streamsset", 1), ctx);
    return row ? stock_stream_row_trampoline(row, (void *)0) : 0;
}
static int netservice_row_again(void *ctx, event_t *unused) {
    widget_t *row = held_row(sw.hold_win, ctx);
    return row ? stock_netservice_row_trampoline(row, (void *)0) : 0;
}
static int online_match_again(void *win, event_t *unused) {
    return stock_online_match_trampoline(win);
}

/* Streaming's stock row (stream_page_init binds 0x544a7c): Tidal (0), a login page with the link
 * and msg_notnetwork without; on Streaming's page or Home's Split Streaming list (home.c
 * stream_rows), both waking the radio. ponytail: on Home it runs while Home is still the page in
 * use, as a card app's row does, the Streaming list gone to another of Home's lists or not; drop it
 * there too if that surprises. */
int ringnav_stream_row(widget_t *button, event_t *event) {
    int row = row_of(button);
    return row >= 0 && smart_hold(stream_row_again, (void *)(long)row, 0)
               ? 0
               : stock_stream_row_trampoline(button, event);
}

/* Network service's rows (0x4ccf64): DLNA (0) and AirPlay (1) switch at once (stock starts their
 * services once the link is up); Wi-Fi transfer (2) opens its page with the link. */
int ringnav_netservice_row(widget_t *button, event_t *event) {
    return row_of(button) == 2 && smart_hold(netservice_row_again, (void *)2, "netservice_page")
               ? 0
               : stock_netservice_row_trampoline(button, event);
}

/* Now Playing More's Download Cover & Lyrics (0x53d134, its row's case, given More's window): More
 * itself is no network page, so the radio wakes only for this press. */
int ringnav_online_match(void *win) {
    return win == page_in_use() && smart_hold(online_match_again, win, "playermore_page")
               ? 0
               : stock_online_match_trampoline(win);
}
