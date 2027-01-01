/* System → Network Services: after stock's rows, Link Last.fm, Automatic Uploads, Private Session,
 * then card apps (row=network, addon.c), such as a VPN's. And the DLNA receiver's stop on a lost
 * link, on a worker (dlna_disconnect). */
#include "navigation.h"

/* On loss of the link, dmr_mainscheduling calls dmrStopService on the UI thread. Its
 * stopRenderer joins the old receiver, which can outlast the watchdog. Let stock clear
 * dmr_serverflag first so it sends no more notifications, then do the join on a worker.
 * The DLNA switch, Standby and power-off still run their own stops in place. */
extern int stock_dmr_poll_trampoline(void);
static struct {
    int pending, busy;
} dlna __attribute__((section(".scratch")));

void dlna_disconnect(void) { dlna.pending = 1; }

static void *dlna_stop(void *unused) {
    dmrStopService();
    __atomic_store_n(&dlna.busy, 0, __ATOMIC_RELEASE);
    return 0;
}

/* A new link can arrive before the old receiver has stopped. Only stock's next poll
 * after the join may start another. A failed thread start leaves the stop pending. */
int ringnav_dmr_poll(void) {
    if (__atomic_load_n(&dlna.busy, __ATOMIC_ACQUIRE)) return 0;
    int action = dlna.pending ? 0 : stock_dmr_poll_trampoline();
    if (dlna.pending) {
        unsigned long tid;
        __atomic_store_n(&dlna.busy, 1, __ATOMIC_RELAXED);
        if (pthread_create(&tid, 0, dlna_stop, 0))
            __atomic_store_n(&dlna.busy, 0, __ATOMIC_RELAXED);
        else {
            dlna.pending = 0;
            pthread_detach(tid);
        }
    }
    return action;
}

/* QPlay's InsertTracks and RemoveTracks, sent over DLNA: stock checks the place against the queue
 * when the request comes, but changes the queue at a later poll, one request each, when those
 * before it may have shortened it. dmr_mainscheduling's two calls come here, on the thread that
 * alone changes it. An insert past its end adds nothing, a removal takes the tracks still there. */
void ringnav_qplay_insert(int start) {
    if (start >= 0 && start <= dmrRenderQplayQueueSize())
        dmrRenderQplayQueueInsert(start);
    else
        dmrRenderClearQPlayList(); /* the tracks waiting to go in */
}
void ringnav_qplay_remove(int start, int end) {
    int size = dmrRenderQplayQueueSize();
    if (start < 0) start = 0; /* as stock's */
    if (end > size) end = size;
    if (start < end) dmrRenderQplayQueueRemoveRange(start, end);
}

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

/* SyncLink's browse reply makes a C++ string of each row's name and path. The rows it is asked for
 * can be an artist list's, which have none: those read as empty, where the constructor throws. */
void ringnav_text(void *string, const char *text) { synclink_string(string, text ? text : ""); }

/* Stock's DLNA, AirPlay and Wi-Fi File Transfer, then Link Last.fm while .scrobble.ini has
 * Last.fm's API pair or the build has Q2 Pod's own (lastfm_link.c), and Automatic Uploads.
 * Private Session applies even without an account: the card log can be uploaded later.
 * Card apps whose q2app says row=network follow by name. */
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
    pod_rows(win, "scroll_view_netservice", POD_PRIVATE, 1, (const char *[]){ "local_scrobble" });
    for (int k = 0, n = view ? addon_network() : 0; k < n; ++k)
        widget_set_text_utf8(
            /* settings.c list_row_into's settings row, its label clear of the chevron */
            list_row_core(view, addon_network_icon(k), addon_network_open, (void *)(long)k, 220, 1),
            addon_network_name(k));
    return result;
}
