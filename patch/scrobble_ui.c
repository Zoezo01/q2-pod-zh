/* Scrobbling's UI side: the automatic upload and Upload Scrobbles, which start and report
 * scrobble.c's upload thread. */
#include "navigation.h"

/* [SCROBBLE] AUTO=1 (docs/internals.md#scrobbling): on Wi-Fi the log goes up by itself, silently,
 * once its oldest unsent listen is SA_MAX_MIN old, SA_STEP_MIN sooner per listen since, at least
 * every SA_MIN_MIN: a listen on its own waits three hours, an afternoon's album goes within the
 * hour, and with no listens nothing goes. A failed upload tries again after SA_RETRY_MIN. Tries in
 * a row that send nothing (an upload that failed, a wake that brought no link) put the next wake of
 * Smart Wi-Fi's radio further off: SA_RETRY_MIN, doubled SA_WAKE_DOUBLINGS times at most, from the
 * last one; a link up anyway uploads on time, and any success starts over. SA_FAILS automatic
 * uploads in a row that fail turn AUTO off in the file, so a refused login isn't sent again and
 * again; any success between them starts the count over.
 * ponytail: only listens since boot and outside an upload count; any others stay in the log and
 * go with the next upload, so the loop never reads the card for them. */
#define SA_MAX_MIN 180
#define SA_MIN_MIN 60
#define SA_STEP_MIN 4
#define SA_RETRY_MIN 30
#define SA_WAKE_DOUBLINGS 2 /* the wake after tries that sent nothing: 30, 60, then 120 minutes */
#define SA_FAILS 3
static struct {
    unsigned pending, first_at, check_at;
    int running, woke; /* woke: Smart Wi-Fi's radio woken for this upload */
    /* tries in a row that sent nothing, and the last one's time */
    unsigned misses, missed_at;
    unsigned failed; /* automatic uploads in a row that failed */
} sa __attribute__((section(".scratch")));
unsigned scrobble_auto_ms(unsigned pending) {
    int min = SA_MAX_MIN - SA_STEP_MIN * (int)pending;
    return (unsigned)(min < SA_MIN_MIN ? SA_MIN_MIN : min) * 60000u;
}
void scrobble_listened(void) {
    if (!sa.pending++)
        sa.first_at = (unsigned)time_now_ms(), sa.woke = 0; /* a wake for the last batch's */
}
/* Due again SA_RETRY_MIN from now, sooner if more listens come; one more try that sent nothing. */
static void sa_retry(unsigned now) {
    sa.first_at = now - scrobble_auto_ms(sa.pending) + SA_RETRY_MIN * 60000u;
    sa.missed_at = now, ++sa.misses;
}
void scrobble_auto(void) {
    unsigned now = (unsigned)time_now_ms();
    if (sa.running) {
        int sent = 0, done = scrobble_poll(&sent);
        if (!done) return;
        sa.running = 0;
        smart_wifi_release();
        if (done > 0) {
            sa.pending = 0, sa.misses = 0, sa.failed = 0;
        } else {
            sa_retry(now);
            /* not while a computer has the card, which demo has taken out of /mnt/mmc */
            if (++sa.failed >= SA_FAILS && !navigator_window_is_exist("usbmode_page") &&
                scrobble_auto_set(0))
                sa.failed = 0, toast(tr("3 uploads failed: automatic uploads off"));
        }
        return;
    }
    if (!sa.pending || now - sa.first_at < scrobble_auto_ms(sa.pending) ||
        now - sa.check_at < 60000)
        return;
    sa.check_at = now; /* Wi-Fi at most once a minute; the card's settings only on Wi-Fi */
    /* not while a computer has the card. ponytail: one already uploading when the cable goes in
     * still reads and rewrites the log, a window at a time, until it ends; join it in
     * ringnav_usbmode if that ever bites. */
    if (navigator_window_is_exist("usbmode_page")) return;
    /* The bars can lag the switch. Only Smart Wi-Fi's own sleep permits a wake. */
    int asleep = smart_wifi_off();
    if (!g_wififlag && !asleep) {
        sa.woke = 0; /* the user cancelled any wake, not a failed connection */
        return;
    }
    if (asleep || get_wifisignal() <= 0) {
        /* after tries that sent nothing, no wake (nor card read) before the wait is over: from the
         * last of misses (1 or more) tries in a row that sent nothing, to the next wake */
        if (sa.misses && now - sa.missed_at < (SA_RETRY_MIN * 60000u
                                               << (sa.misses > SA_WAKE_DOUBLINGS ? SA_WAKE_DOUBLINGS
                                                                                 : sa.misses - 1)))
            return;
        /* Smart Wi-Fi's radio off: woken for an upload that is on (the card read now), which the
         * next check sends; a wake that brought no link, or AUTO off, again in SA_RETRY_MIN */
        if (sa.woke || (asleep && !scrobble_flag("AUTO")))
            sa.woke = 0, sa_retry(now), smart_wifi_release();
        else if (asleep)
            sa.woke = smart_wifi_auto();
        return;
    }
    sa.woke = 0;
    int started = scrobble_flag("AUTO") ? scrobble_start() : -1;
    if (started > 0)
        sa.running = 1;
    else if (started < 0) /* off, or no account: the card again in SA_RETRY_MIN */
        sa_retry(now), smart_wifi_release();
}

/* Upload Scrobbles: the log goes up on scrobble.c's thread, and a timer reports how it went. */
static int upload_wait(const void *unused) {
    int sent = 0, done = scrobble_poll(&sent);
    if (!done) return 8; /* RET_REPEAT */
    /* Last.fm refused the password: linked as with none, the listens kept */
    if (done == -2) return lastfm_link(0, 0);
    if (done > 0) sa.pending = 0, sa.misses = 0, sa.failed = 0;
    char s[96]; /* in any language */
    const char *app;
    int offered = scrobble_ask(&app), missing = scrobble_missing();
    if (missing == 2) /* the secrets app didn't answer, its copy unread */
        tk_snprintf(s, sizeof s, tr("%s didn't answer: try again"), app);
    else
        tk_snprintf(s, sizeof s, done < 0 ? tr("Upload failed, %d sent") : tr("Scrobbles sent: %d"),
                    sent);
    toast(done > 0 && !sent ? tr("Nothing to upload")
          : missing == 1    ? tr("Add your logins back to scrobble settings")
                            : s);
    /* the logins now in a secrets app (scrobble.c secrets_save), after an upload that sent some:
     * Remove takes them off the card; any other answer asks again after the next one */
    if (done > 0 && sent && offered) {
        char ask[160];
        tk_snprintf(ask, sizeof ask, tr("Logins saved in %s.\nRemove them from the card?"), app);
        if (confirm_over(ask, tr("Remove"), 0) == 10)
            toast(scrobble_strip() ? tr("Logins removed from the card")
                                   : tr("Couldn't save scrobble settings"));
    }
    return 0;
}

int upload_scrobbles(void *ctx, event_t *event) {
    if (!need_link(upload_scrobbles, ctx)) return 0; /* held for Smart Wi-Fi's link, or none */
    int started = scrobble_start();
    if (started == -2) return lastfm_link(ctx, event);
    if (!started && sa.running) sa.running = 0, started = 1; /* the automatic one: report it */
    if (started > 0) timer_add(upload_wait, (void *)0, 500);
    toast(started > 0 ? tr("Uploading scrobbles")
          : !started  ? tr("Already uploading")
                      : tr("Upload failed"));
    return 0;
}
