/* Up Next (docs/internals.md#queue-menu): View Queue's list while a shuffle is on, the tracks
 * played, the one playing and those after it, in play order. The hold menu's View Queue opens it
 * (queue_menu.c qm_run, up_next). ringnav_keylong hands a Play/Pause hold on a row to un_hold. */
#include "navigation.h"

/* Up Next's snapshot cap, at most half of it played rows. ponytail: ringnav navigates at most
 * MAX_ENTRIES (512) rows; a table_client page for more */
#define UP_NEXT_ROWS 500
static struct {
    widget_t *page;             /* Up Next's page, one at a time */
    unsigned idx[UP_NEXT_ROWS]; /* its rows' queue indices */
    widget_t *view;             /* its list */
    unsigned n, hash;           /* its rows and the queue_hash they were taken from */
    unsigned row, timer;        /* a hold's row while its move is pending */
    unsigned now, pos;          /* the playing row, the MCL_POS the rows were taken at */
    int held, kind;             /* the Shuffle button's next, and playback_option(0), they show */
} un __attribute__((section(".scratch")));

/* The rows: what played before (playback_played, at most half the cap), the playing track, then
 * what plays after it, under the Shuffle button the one next held (playback_held); *now gets the
 * playing row. None without a playing track. */
static unsigned un_rows(unsigned *idx, unsigned *now) {
    void *q = P(mcl_pdeqplaylist, 0);
    unsigned at = (unsigned)MCL(MCL_POS), p = *now = playback_played(idx, UP_NEXT_ROWS / 2);
    if (!q || at >= deque_size(q)) return 0;
    idx[p] = at;
    int next = playback_held(); /* the Shuffle button's, which has no order after it */
    if (next < 0) return p + 1 + playback_upcoming(idx + p + 1, UP_NEXT_ROWS - p - 1);
    idx[p + 1] = (unsigned)next;
    return p + 2;
}

/* View Queue while a shuffle is on (Up Next): the tracks in the order they play, which a shuffle's
 * order differs from the queue's that stock's playerqueue_page lists. A row plays its track as
 * stock's does (player_start_queue, unless Require Output forbids it), a played one again from
 * there, the order going on after it (playback_move, as a hold's), and the page closes, as its
 * snapshot is then stale. A folder change can replace the queue at the same playing position
 * between polls. Check the snapshot before acting on its index, as a hold does. */
static int un_play(void *ctx, event_t *event) {
    void *q = P(mcl_pdeqplaylist, 0);
    unsigned row = (unsigned)(long)ctx;
    if (!un.page || row >= un.n) return 0;
    unsigned at = un.idx[row];
    int stale = !q || at >= deque_size(q) || queue_hash(q) != un.hash;
    int keeps = !stale && playback_keeps(q, (int)at);
    if (!stale && !keeps && !check_forbid_play_no_headset(0)) {
        if (row < un.now) playback_move(at);
        press_stamp(), player_start_queue((int)at);
    }
    navigator_back();
    if (stale)
        toast(tr("Queue changed"));
    else if (keeps)
        playback_np();
    return 0;
}
/* The rows, taken again; the playing one's title after a ▶ (U+25B6), as stock's queue marks it
 * (row_layout.c stock_row_style). */
static void un_fill(void) {
    void *q = P(mcl_pdeqplaylist, 0);
    unsigned *idx = un.idx, n = un.n = un_rows(idx, &un.now);
    un.hash = q ? queue_hash(q) : 0;
    un.pos = (unsigned)MCL(MCL_POS);
    un.held = playback_held(), un.kind = playback_option(0);
    widget_t *view = un.view =
        page_list_or(un.page, un.page, tr("View Queue"), tr("Nothing to play next"), n, 64);
    char name[512], mark[516];
    for (unsigned i = 0; i < n; i++) { /* the title over the artist, if tagged */
        void *t = deque_at(q, idx[i]);
        const char *artist = P(t, REC_ARTIST), *title = track_name(name, sizeof name, t);
        if (i == un.now) {
            tk_snprintf(mark, sizeof mark, "\xe2\x96\xb6 %s", title ? title : "");
            title = mark;
        }
        page_row_detail(view, i, title, artist ? artist : "", un_play);
    }
}
static void un_select(unsigned row) {
    if (un.n) ringnav_select(un.view, (int)(row < un.n ? row : un.n - 1), (int)un.n);
}
/* Each UI pass (playback_poll, after Crossfade's draw): the playing track, the Shuffle button's
 * next or the shuffle (a card app's Play Next can switch it) changed under the page, the rows are
 * taken again, the selection staying on the playing row if it was there, else on its row. */
void up_next_poll(void) {
    if (!un.page || un.timer || /* a hold's move first, on the rows it was held on */
        ((unsigned)MCL(MCL_POS) == un.pos && playback_held() == un.held &&
         playback_option(0) == un.kind))
        return;
    int sel = widget_get_prop_int(un.view, SEL, -1);
    int now = sel < 0 || (unsigned)sel == un.now;
    un_fill();
    un_select(now ? un.now : (unsigned)sel);
}
/* A deferred hold belongs to this page, even if View Queue opens again before the next pass. */
static int un_closed(void *ctx, event_t *event) {
    stop_timer(&un.timer);
    un.page = 0;
    return 0;
}
void up_next(void) {
    if (un.page || !(un.page = page_open("upnext_page", un_closed, page_keyup))) return;
    un_fill();
    un_select(un.now);
}
/* A Play/Pause hold on a row (un_hold, deferred out of its dispatch; up_next_poll keeps the rows it
 * was held on till then, as over 250 played rows a change moves every row up one): the row's track
 * plays next (playback_move) and the rows are taken again, the selection on it after the playing
 * row. The playing row, or the one already next, stays. A queue changed under the page, or a row
 * no longer listed, takes the rows again and says "Queue changed"; a page gone or a row out of
 * range does nothing. */
static int un_move(const void *unused) {
    if (!un.timer) return 0;
    un.timer = 0;
    unsigned row = un.row, rows[UP_NEXT_ROWS], now, n = un_rows(rows, &now), i = 0;
    void *q = P(mcl_pdeqplaylist, 0);
    if (!un.page || row >= un.n || !q) return 0;
    unsigned at = un.idx[row];
    while (i < n && rows[i] != at) ++i;
    int stale = queue_hash(q) != un.hash || i == n, playing = !stale && at == rows[now];
    if (!stale && !playing && !(now + 1 < n && rows[now + 1] == at)) stale = playback_move(at) < 0;
    un_fill();
    un_select(un.now + (!stale && !playing));
    if (stale) toast(tr("Queue changed"));
    return 0;
}
int un_hold(widget_t *top) {
    int row = top && top == un.page ? widget_get_prop_int(un.view, SEL, -1) : -1;
    if (row < 0) return 0;
    /* the Shuffle button's list (no advanced shuffle): taken, so its release neither plays nor
     * pauses, and nothing moves */
    if (!playback_option(0) || un.timer) return 1;
    un.timer = timer_add(un_move, (void *)0, 0);
    if (!un.timer) return 0;
    un.row = (unsigned)row;
    return 1;
}
