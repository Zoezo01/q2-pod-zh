/* Library -> Albums in another order (docs/internals.md#albums-sort): an Albums row's hold menu
 * ends with Sort (queue_menu.c), Cover Flow's orders less Random, saved as Q2POD ALBUMSORT, an
 * index of orders. Stock's load stays as it is; ringnav_localclass then has the list ordered in
 * place as the covers are (coverflow_albums.c ordered), so whatever reads the showlist (the page,
 * its songs, the cover tasks, the hold menu) reads it in that order. ponytail: Most Played is as of
 * the list's last load (albums_again keeps it), as Cover Flow's is; loading again after a count
 * would follow it. */
#include "navigation.h"

static const unsigned char orders[] = { SORT_ALBUM, SORT_ARTIST, SORT_YEAR, SORT_ADDED,
                                        SORT_PLAYED };
/* The order's index, + 1 once read; the album held as another was picked, by its row's id, 0 none.
 */
static int at_read __attribute__((section(".scratch")));
static int held __attribute__((section(".scratch")));

/* Recently Added shares Albums' page, list/grid setting and track actions. Its order is fixed
 * for the life of that window, including the first load inside navigator_to_with_context. */
int albums_by_date __attribute__((section(".scratch")));
static int added_closed(void *ctx, event_t *event) {
    albums_by_date = 0;
    return 0;
}
int added_albums_open(void *ctx, event_t *event) {
    struct {
        int cls;
        void *record;
    } album = { CLASS_ALBUMS, 0 };
    albums_by_date = 1;
    int result = navigator_to_with_context("localmusic/album_page", &album);
    widget_t *page = widget_lookup(window_manager(), "album_page", 0);
    if (!page) {
        albums_by_date = 0;
        return result;
    }
    widget_on(page, EVT_DESTROY, added_closed, page);
    return result;
}

int album_order(void) {
    if (albums_by_date) return SORT_ADDED;
    if (!at_read) at_read = 1 + config_value("Q2POD", "ALBUMSORT", (int)sizeof orders, 0);
    return orders[at_read - 1];
}
const unsigned char *album_orders(unsigned *n, int *now) {
    if (albums_by_date) return 0;
    *n = sizeof orders, *now = album_order();
    return orders;
}
/* What a list in the order was made from, as albums_again compares it: 0 for Album, stock's order;
 * else the order, with Year Order and Artists, whose names and years it goes by. */
int album_order_state(void) {
    int o = album_order();
    return o == SORT_ALBUM ? 0 : o | pod_value(POD_YEAR_OLD) << 3 | (I(artist_type, 0) == 1) << 4;
}
/* Picked on the row r, before the menu closes: the page loads its list again as it comes back. */
void album_order_pick(int sort, void *r) {
    int i = 0;
    while (orders[i] != sort) ++i;
    if (orders[i] == album_order()) return;
    if (write_int_config(i, "Q2POD", "ALBUMSORT")) {
        toast(tr("Could not save setting"));
        return;
    }
    at_read = i + 1;
    held = I(r, REC_ID);
}
/* The held album's row lit and in view, once the page has its table over the new list. */
static int held_due(const void *info) {
    widget_t *page = window_manager_get_top_window(window_manager()),
             *table = page && !tk_strcmp(widget_get_prop_str(page, "name", ""), "album_page")
                          ? widget_lookup(page, "table_client", 1)
                          : (widget_t *)0;
    void *list = P(p_deque_showlist, 0);
    unsigned n = list ? deque_size(list) : 0, i = 0;
    while (i < n && I(deque_at(list, i), REC_ID) != held) ++i;
    held = 0;
    if (table && i < n) {
        ringnav_select_kept(table, (int)i, (int)n);
        widget_invalidate_force(table, (void *)0);
    }
    return 0;
}
/* A whole Albums load's list, stock's, n rows or none, into the order. */
void album_sort(void *list, int n) {
    if (n <= 0) { /* no rows to find the held album among, nor a page's next load to find it in */
        held = 0;
        return;
    }
    if (album_order() != SORT_ALBUM) {
        art_twins(list); /* while a name's albums are still together */
        /* out of memory, not the order's: not kept (albums_made), so the next load tries again */
        if (!coverflow_sort(list, album_order())) ++library_failed;
    }
    if (held) timer_add(held_due, (void *)0, 0);
}
