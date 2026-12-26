/* A song's hold marks one end on its own page. The page owns the mark, never a
 * pointer to a row, so closing the page forgets it. */
#include "navigation.h"

#define RANGE_START "_pl_from"
#define RANGE_KEY "_pl_key"

/* A folder change can reuse a window and its list. Check the browsing state, length
 * and first song (including its CUE bounds) before offering the second hold and again
 * before taking the songs. The other end is checked by qm_record. */
static unsigned range_key(void *list, unsigned scope, unsigned at) {
    unsigned id[] = { scope, deque_size(list), rec_hash(deque_at(list, at)) };
    return hash_bytes(FNV_SEED, (const unsigned char *)id, sizeof id);
}

int range_marked(widget_t *page, void *list, unsigned scope) {
    int at = widget_get_prop_int(page, RANGE_START, -1);
    if (at < 0) return 0;
    if ((unsigned)at < deque_size(list) && I(deque_at(list, at), REC_TYPE) == 8 &&
        (unsigned)widget_get_prop_int(page, RANGE_KEY, 0) == range_key(list, scope, at))
        return 1;
    prop(page, RANGE_START, -1);
    return 0;
}

void range_mark(widget_t *page, void *list, unsigned scope, int start) {
    if (start) widget_set_prop_int(page, RANGE_KEY, (int)range_key(list, scope, st.qm_idx));
    prop(page, RANGE_START, start ? (int)st.qm_idx : -1);
    if (start) toast(tr("On the last song, hold Play/Pause"));
}

/* Either direction selects in list order. Skip folder rows without descending.
 * Leave an overlong range marked so the user can choose a nearer end. */
void *range_songs(widget_t *page, void *list, unsigned scope) {
    if (!range_marked(page, list, scope)) {
        toast(tr("List changed"));
        return 0;
    }
    unsigned at = widget_get_prop_int(page, RANGE_START, -1), end = st.qm_idx;
    if (at > end) end = at, at = st.qm_idx;
    void *songs = song_list();
    for (; at <= end; ++at) {
        void *r = deque_at(list, at);
        if (I(r, REC_TYPE) != 8) continue;
        if (deque_size(songs) == PL_ADD_MAX) {
            deque_destroy(songs);
            toast(tr("Too many songs to add"));
            return 0;
        }
        _deque_push_back(songs, r);
    }
    prop(page, RANGE_START, -1);
    return songs;
}
