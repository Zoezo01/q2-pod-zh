/* Album Skip (docs/internals.md#album-skip): Playback → Resume & Skip switch, off by default.
 * A queue that is one album, played from the Albums page, an artist's album grid or Cover Flow,
 * plays the next album of that page's order when it ends by itself in List Play. The idea is M1+
 * Music's Continue Playing (MIT); no code is taken from it.
 *
 * The order is taken when an album is opened: the ids of the rows on show, 4 bytes a row, so Sort,
 * Artist Album Order, Hide Duplicate Albums and what the page leaves out (spoken, hidden) hold
 * without a query. At the queue's end the next id's row is read by its key, then its songs by the
 * page's own getter. Everything here is on the UI thread, but for a load of another class
 * (albumskip_loaded).
 * ponytail: RAM only: after a restart, and after a scan (library_gen: ids move), the queue stops at
 * its end, as without the switch; keeping the next album's name with the snapshot would lift it. */
#include "navigation.h"

/* load_album_detaillist's class for an artist's albums, its songs' queue (a name's alone:
 * class_query), and an Albums row's queue and Cover Flow's, here Cover Flow's browse too */
#define GRID 0xff01
#define GRID_SONGS 0xff11
#define ALBUM_SONGS 0xff10
/* Albums looked at for one with a file, so a card taken out doesn't walk them all. */
#define TRIES 8

typedef struct {
    int cls, by_album_artist, unknown_artist, hires;
    char who[256]; /* a grid's artist */
    unsigned gen, n, id[];
} order_t;
/* Where an album is in an order, and its key (key_of); key 0 is nowhere. note: the album last
 * opened; live: the playing queue's, whose hash is live_hash, so an edited queue ends the chain. */
typedef struct {
    order_t *order;
    unsigned at, key;
} place_t;
static place_t note __attribute__((section(".scratch")));
static place_t live __attribute__((section(".scratch")));
static unsigned live_hash __attribute__((section(".scratch")));
static int joining __attribute__((section(".scratch"))); /* albumskip_next's own load */

extern void *songs_by_id(const unsigned *ids, unsigned n); /* library_lists.c */

/* One order can be both places': freed as the last of them leaves it. */
static void put(place_t *p, place_t v) {
    order_t *old = p->order;
    *p = v;
    if (old != note.order && old != live.order) free(old);
}
/* What tells an order's albums apart in a queue: the album, or on an artist's grid its name. */
static unsigned key_of(const order_t *o, void *r) {
    return o->cls == GRID ? artist_id(P(r, REC_ALBUM)) : album_id(r);
}
static int queue_class(const order_t *o) { return o->cls == GRID ? GRID_SONGS : ALBUM_SONGS; }
/* q, loaded as type, is p's album alone. */
static int plays(const place_t *p, void *q, int type) {
    unsigned n = q && p->key && type == queue_class(p->order) ? deque_size(q) : 0, i = 0;
    while (i < n && key_of(p->order, deque_at(q, i)) == p->key) ++i;
    return n && i == n;
}

/* A page opened (cls CLASS_ALBUMS, GRID: ringnav_album_detail) or Cover Flow plays (ALBUM_SONGS)
 * r, an element of list, the rows on show. Off: nothing is kept. Search opens its albums from a
 * list of its own in the showlist: not an order. */
void albumskip_browsed(int cls, void *list, void *r) {
    static const place_t none;
    place_t p = none;
    unsigned n = list ? deque_size(list) : 0;
    if (!pod_value(POD_ALBUM_SKIP)) {
        put(&note, none), put(&live, none);
        return;
    }
    if ((cls == CLASS_ALBUMS || cls == GRID || cls == ALBUM_SONGS) &&
        (cls == ALBUM_SONGS || !widget_lookup(window_manager(), "search_dialog", 0)) &&
        (p.order = calloc(1, sizeof *p.order + n * sizeof *p.order->id))) {
        order_t *o = p.order;
        o->cls = cls, o->gen = library_gen, o->n = n;
        o->hires = hires_active;
        o->by_album_artist = I(g_artist_type, 0) == 1;
        o->unknown_artist = g_local_classinfo_save[0xa];
        const char *who =
            cls == GRID ? P(r, REC_ARTIST) : 0; /* "": no album artist, its artist's */
        if (!who || !*who) who = (const char *)g_local_classinfo_save + 0x10d;
        tk_snprintf(o->who, sizeof o->who, "%s", who);
        for (unsigned i = 0; i < n; ++i) {
            void *x = deque_at(list, i);
            if (x == r) p.at = i, p.key = key_of(o, r);
            o->id[i] =
                (unsigned)I(x, REC_ID); /* no song's: the Unknown card, All Songs (below 0) */
        }
    }
    put(&note, p);
}

/* After a queue load (playback.c's ringnav_load, type its class): the opened album's, then the
 * playing one's again (a song of it from its page, still open, or from Go to Album), else the
 * chain ends. A load of another class can be another thread's (DLNA): it stores one word. */
void albumskip_loaded(void *q, int type) {
    int album = type == ALBUM_SONGS || type == GRID_SONGS;
    if (joining) return;
    if (album && plays(&note, q, type))
        put(&live, note);
    else if (!album || !plays(&live, q, type))
        live.key = 0;
    if (live.key) live_hash = queue_hash(q);
}

/* r's songs as the page's row of its album plays them, in that order: its name's, as stock's album
 * pages read them (class_query), an Albums row's down to its album as ringnav_localclass does. */
static int name_songs(void *r) {
    const order_t *o = live.order;
    const char *name = P(r, REC_ALBUM), *who = 0;
    if (o->cls == CLASS_ALBUMS) return getMusicByAlbum(name);
    if (!o->unknown_artist) who = P(r, o->by_album_artist ? REC_ALBUM_ARTIST : REC_ARTIST);
    /* no album artist (its artist stands for it), or Split Artists' tag: the opened row's name */
    if (!o->unknown_artist &&
        (!who || !*who || (tag_split_artists() && tag_split_has(who, o->who, 1))))
        who = o->who;
    return (o->by_album_artist ? getMusicByAlbumAndAlbumSonger : getMusicByAlbumAndSonger)(name,
                                                                                           who, 0);
}
static void *songs_of(void *r) {
    int n, cls = live.order->cls;
    /* The listener may have left Hi-Res or opened it over a regular queue. */
    int saved = hires_active;
    hires_active = live.order->hires;
    void *t = cls == ALBUM_SONGS ? coverflow_cover_tracks(r) : staged_music(name_songs, r, &n);
    hires_active = saved;
    if (t && cls == CLASS_ALBUMS) album_only(t, r, 0);
    return t;
}
/* The first of q's songs with a file on the card; q's size when none has one. */
unsigned first_on_card(void *q) {
    unsigned i = 0, n = deque_size(q);
    while (i < n && access(P(deque_at(q, i), REC_PATH), 0)) ++i;
    return i;
}
/* The queue's natural end in List Play (playback.c next_song): with the queue still the album that
 * was loaded, the order's next album with a file on the card replaces it, from its first such
 * song, and 1 has the caller start it. 0 stops, as the end does. A try is one keyed read and one
 * album's query. */
int albumskip_next(void) {
    void *q = P(mcl_pdeqplaylist, 0);
    order_t *o = live.order;
    int ok = 0;
    if (!pod_value(POD_ALBUM_SKIP) || !live.key || !q || queue_hash(q) != live_hash ||
        o->gen != library_gen || library_scanning())
        return 0;
    for (unsigned i = live.at + 1, end = i + TRIES; !ok && i < o->n && i < end; ++i) {
        void *one = songs_by_id(&o->id[i], 1), *r = one && deque_size(one) ? deque_at(one, 0) : 0,
             *t = r ? songs_of(r) : 0;
        unsigned n = t ? deque_size(t) : 0, k = t ? first_on_card(t) : 0;
        if (k < n) {
            album_memory(r);
            joining = 1;
            mclLoadPlayList(t, (int)k, queue_class(o));
            joining = 0;
            live.at = i, live.key = key_of(o, r), live_hash = queue_hash(t);
            /* View Queue open over the queue just replaced: stock counts its rows once, as it
             * opens, and binds any row under that count, past a shorter queue's end too. */
            widget_t *page = widget_lookup(window_manager(), "playerqueue_page", 0),
                     *table = page ? widget_lookup(page, "table_client", 1) : 0;
            if (table) table_client_set_rows(table, n);
            ok = 1;
        }
        if (t) deque_destroy(t);
        if (one) deque_destroy(one);
    }
    return ok;
}
