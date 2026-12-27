/* The queue menu (docs/internals.md#queue-menu): Play/Pause held on a song, album, artist, composer
 * or genre, folder, playlist or Library Hi-Res row, a Cover Flow cover or Now Playing (stock's long
 * press fires once a press) opens stock's sortselect dialog rebuilt as that row's menu: the QA_*
 * actions, or the choices of a play mode, Sort, a card app or Hi-Res (qm_choice). */
#include "navigation.h"

/* The menu's row (qm_record): its kind (QM_*), the class its list holds, its record's and the
 * browsing state's hashes, Now Playing's queue and its hash; the action picked, the play mode
 * being chosen (qm_choice, 0 none), a playlist cover's name (the covers' own: the live list may be
 * older), the deferred open or run, the picked row's blink (qm_lit: its row and the touch mode
 * before it), the page under the menu, and g_local_classinfo_save before a Go to. navigation.h's st
 * has the hold's press, the row's place, the dialog and Play Next's forced pick. */
static struct {
    unsigned qm_timer, qm_cls, qm_hash, qm_browse, qm_blink;
    int qm_kind, qm_action, qm_choice, qm_row, qm_touch;
    int qm_search;     /* the row is a Search result's: its list is p_deque_searchshowlist */
    widget_t *qm_page; /* the page the menu is over: compared, never followed */
    char qm_name[96];
    void *qm_queue;
    unsigned qm_queue_hash;
    unsigned char qm_classinfo[912];
    void *qm_songs; /* the row's or range's songs for Add to Playlist's picker (qm_own_songs) */
} qm __attribute__((section(".scratch")));

enum {
    QM_SONG = 1,
    QM_ALBUM,
    QM_GROUP,
    QM_FOLDER,
    QM_COVERFLOW,
    QM_COVERALBUM,
    QM_PLAYING,
    QM_PLAYLIST
};
enum {
    QA_NEXT = 1,
    QA_ADD,
    QA_SHUFFLE,
    QA_FAV,
    QA_UNFAV,
    QA_PLAYLIST,
    QA_ALBUM,
    QA_ARTIST,
    QA_ADV_SHUFFLE,
    QA_REPEAT,
    QA_GROUP,
    QA_NEXT_GROUP,
    QA_PREV_GROUP,
    QA_RATE,
    QA_RESUME,
    QA_QUEUE,
    QA_FOLDER,
    QA_CHAPTERS,
    QA_MORE,
    QA_NEW_PLAYLIST,
    QA_EDIT_PLAYLISTS,
    QA_IMPORT_PLAYLISTS,
    QA_REPAIR_PLAYLIST,
    QA_SORT,
    QA_SAVE_QUEUE,
    QA_START_RANGE,
    QA_ADD_RANGE,
    QA_CANCEL_RANGE,
    QA_RANDOM_ALBUM,
    QA_RESTORE_QUEUE
};
#define QA_CHOICE 100 /* a choice's row 0 (qm_open), past every QA_* */

#define QM_SORTS 4 /* qm_choice: the held row's list's orders, after the play modes */
#define QM_APP 5   /* and a card app's options (addon.c): addon_menu_text's rows, none ticked */
#define QM_HIRES 6 /* the Library row's view, with no song record */

/* Everything a row's tracks are resolved from; a change while the menu is open cancels it. */
static unsigned browse_hash(void) { return local_hash(hash_bytes(FNV_SEED, g_folder_path, 1024)); }

/* Coverflow's or Most Played's tracks, when page is theirs. */
static void *page_tracks(widget_t *page) {
    return !page                ? (void *)0
           : page == st.mp_page ? st.mp_list
           : page == st.rt_page ? st.rt_list
                                : coverflow_tracks(page);
}

/* The page whose row the menu is for: the one it opened over while it or its Add to Playlist
 * picker is up (a blink keeps it on top as the row is read), else the top one, before it opens. */
static widget_t *qm_under(void) {
    return st.qm_dialog || st.qm_playlist ? qm.qm_page
                                          : window_manager_get_top_window(window_manager());
}

/* A row of more than a song, which the picker adds as Play Next queues it (qm_collect) on the UI
 * thread (playlists.c pl_add_songs), not as stock's add of the selected row would: that runs on a
 * thread of stock's (0x4b48c0), where batch_add_file (0x502d44) fills and reads the staging deque
 * staged_into points elsewhere from the UI thread, adds without a limit, and for an Albums row
 * takes every album of the name; a Coverflow cover has no showlist row at all. The class stock's
 * add takes the songs as: a folder's files 1, their tags read from each file as stock's folder
 * add reads them (0x503318), any other row's 0xf001. 0 for a song's own row, in a list or
 * playing, whose add stays stock's; but a Search song's is its own: stock's reads the showlist. */
int qm_own_songs(void) {
    if (qm.qm_action == QA_ADD_RANGE) return qm.qm_kind == QM_SONG && qm.qm_cls == 1 ? 1 : 0xf001;
    return (qm.qm_kind == QM_SONG && !qm.qm_search) || qm.qm_kind == QM_PLAYING ? 0
           : qm.qm_kind == QM_FOLDER                                            ? 1
                                                                                : 0xf001;
}

/* Add to Playlist's songs for such a row (qm_own_songs), kept from the menu until they are added
 * or the picker goes. */
void *qm_songs(void) { return qm.qm_songs; }
void qm_songs_free(void) {
    if (qm.qm_songs) deque_destroy(qm.qm_songs);
    qm.qm_songs = 0;
}

static void *qm_list(void) {
    if (qm.qm_kind == QM_PLAYING) return P(mcl_pdeqplaylist, 0);
    if (qm.qm_kind == QM_PLAYLIST) return P(p_deque_playlist, 0);
    if (qm.qm_search) return P(p_deque_searchshowlist, 0);
    return qm.qm_kind == QM_COVERFLOW ? page_tracks(qm_under()) : P(p_deque_showlist, 0);
}

/* Only folder and library queues have the hold menu on Now Playing. */
int qm_local_queue(void) {
    unsigned type = (unsigned)MCL(MCL_TYPE);
    return local_class(type) && airplayGetFlag() != 2;
}

void *qm_record(void) {
    if (qm.qm_kind == QM_PLAYING) {
        unsigned at, n;
        void *r = queue_now(&at, &n), *q = P(mcl_pdeqplaylist, 0);
        return r && q == qm.qm_queue && at == st.qm_idx && n == st.qm_rows && qm_local_queue() &&
                       rec_hash(r) == qm.qm_hash && queue_hash(q) == qm.qm_queue_hash
                   ? r
                   : 0;
    }
    if (qm.qm_kind == QM_COVERALBUM) {
        void *r = coverflow_album(qm_under());
        return r && rec_hash(r) == qm.qm_hash ? r : 0;
    }
    void *list = qm_list();
    if (!list || deque_size(list) != st.qm_rows || st.qm_idx >= st.qm_rows ||
        (qm.qm_kind < QM_COVERFLOW && browse_hash() != qm.qm_browse))
        return (void *)0;
    void *r = deque_at(list, st.qm_idx);
    return r && rec_hash(r) == qm.qm_hash ? r : (void *)0;
}

/* The queue menu's album's album_id, 0 when not an album it rates: a Coverflow cover's, a Library
 * Albums row's (split as Coverflow's), an artist's albums tab row's (ringnav_artist_list). */
unsigned qm_album_id(void *r) {
    /* not a Search album's: stock's row groups the name with no album artist (no albumsonger), so
     * its album_id is not the one Albums and Coverflow rate a tagged album by */
    if (qm.qm_kind == QM_COVERALBUM ||
        (qm.qm_kind == QM_ALBUM && qm.qm_cls == CLASS_ALBUMS && !qm.qm_search))
        return album_id(r);
    return qm.qm_kind == QM_ALBUM && qm.qm_cls == CLASS_ARTIST_ALBUMS && st.art_ids &&
                   st.art_n == st.qm_rows && st.qm_idx < st.art_n
               ? st.art_ids[st.qm_idx]
               : 0;
}
/* The queue menu's artist's artist_id, 0 when not an artist it rates: a Library Artists row by the
 * name it shows, not Unknown Artist's. */
unsigned qm_artist_id(void *r) {
    return qm.qm_kind == QM_GROUP && qm.qm_cls == 0xf004 && I(r, REC_ID) != -1
               ? artist_id(P(r, REC_ARTIST))
               : 0;
}

/* The orders of the list the row is in, their count and the one it has; 0 for a list without. */
static const unsigned char *qm_orders(unsigned *n, int *now) {
    if (qm.qm_kind == QM_COVERALBUM) return coverflow_sorts(n, now);
    return qm.qm_kind == QM_ALBUM && qm.qm_cls == CLASS_ALBUMS && !qm.qm_search
               ? album_orders(n, now)
               : 0;
}

/* A blink cut short, whichever way the menu goes: its timer, and the selection shown as before the
 * press, as qm_blinked puts it back at a blink's end. The change is made already. */
static void qm_unblink(void) {
    if (!qm.qm_blink) return;
    stop_timer(&qm.qm_blink);
    st.touch_mode = qm.qm_touch;
}
/* 1 while a blink runs: ringnav drops the wheel and Centre meanwhile. */
int qm_blinking(void) { return qm.qm_blink != 0; }

static void qm_close(void) {
    widget_t *dialog = st.qm_dialog;
    st.qm_dialog = (void *)0;
    qm_unblink(); /* Return mid-blink: the menu goes now */
    if (dialog) window_close(dialog);
}

/* Return and the title bar arrow dismiss without the stock sort-change flag. */
static int qm_back(void *dialog, event_t *event) {
    if (I(event, EVENT_TYPE) == EVT_KEY_UP && I(event, EVENT_KEY) != KEY_RETURN) return 0;
    qm_close();
    return STOP;
}

static int qm_gone(void *dialog, event_t *event) {
    if (st.qm_dialog == dialog) st.qm_dialog = (void *)0, qm_unblink();
    return 0;
}

/* A playlist's songs, as its row opens them (cd_num, as ple_open). */
static int qm_query(void *r) {
    return qm.qm_kind == QM_PLAYLIST ? getMusicByPlayList(I(r, REC_DISC))
                                     : class_query(qm.qm_cls, r);
}

/* A folder's songs and, in stock's listing order, its subfolders' (dot folders such as .tidal
 * left out), so a folder of albums queues them all.
 * ponytail: one toolsLoadDirectory per folder on the UI thread; a big tree takes a while. */
static void folder_tracks(const char *path, void *add, int depth) {
    int n;
    void *rows = staged(directory, (void *)path, &n);
    /* Add to Playlist takes PL_ADD_MAX at most: one past it, the rest of the tree isn't listed */
    unsigned most = qm.qm_action == QA_PLAYLIST ? PL_ADD_MAX : ~0u;
    for (unsigned i = 0; i < deque_size(rows) && deque_size(add) <= most; ++i) {
        void *t = deque_at(rows, i);
        const char *name = P(t, REC_NAME);
        if (I(t, REC_TYPE) == 8)
            _deque_push_back(add, t);
        else if (I(t, REC_TYPE) == 4 && depth < 8 && name && *name != '.') {
            char sub[1024];
            if ((unsigned)tk_snprintf(sub, sizeof sub, "%s/%s", path, name) < sizeof sub)
                folder_tracks(sub, add, depth + 1);
        }
    }
    deque_destroy(rows);
}

/* The tracks stock would play for that row, in its order; a folder's take in its subfolders. */
static void qm_tracks(void *r, void *add) {
    int n;
    if (qm.qm_kind == QM_FOLDER) {
        char path[1024];
        if ((unsigned)tk_snprintf(path, sizeof path, "%s/%s", (const char *)g_folder_path,
                                  (const char *)P(r, REC_NAME)) >= sizeof path)
            return; /* cut: a prefix is another folder's path, so nothing, as folder_tracks does */
        ringnav_wdt_long();
        folder_tracks(path, add, 0);
        return;
    }
    void *rows = staged_music(qm_query, r, &n);
    for (unsigned i = 0, count = deque_size(rows); i < count; ++i) {
        void *t = deque_at(rows, i);
        /* Leave spoken tracks out of a playlist as its opened list (0xff20) does. */
        if (I(t, REC_TYPE) == 8 && (qm.qm_kind != QM_PLAYLIST || !spoken(P(t, REC_PATH))))
            _deque_push_back(add, t);
    }
    deque_destroy(rows);
}

/* The row's tracks: the song itself, or what stock would play for the row; an Albums row's own
 * album alone (getMusicByAlbum finds every album of the name), in album order, as Coverflow's; a
 * cover's as its tracks list them (Hide Duplicate Songs). */
void *qm_collect(void *r) {
    if (qm.qm_kind == QM_COVERALBUM) return coverflow_cover_tracks(r);
    if (qm.qm_kind == QM_ALBUM && qm.qm_cls == CLASS_ALBUMS) return coverflow_album_tracks(r);
    void *add = song_list();
    if (qm.qm_kind == QM_SONG || qm.qm_kind == QM_COVERFLOW || qm.qm_kind == QM_PLAYING)
        _deque_push_back(add, r);
    else
        qm_tracks(r, add);
    return add;
}

void queue_force(int at) {
    /* Stock Shuffle's only: advanced Shuffle Songs (also MCL_MODE 2) plays its own order. */
    st.qm_forced = at >= 0 && MCL(MCL_MODE) == 2 && !playback_option(0) ? at + 1 : 0;
    if (at >= 0) st.qm_forced_hash = rec_hash(deque_at(P(mcl_pdeqplaylist, 0), (unsigned)at));
}
/* Insert at pos+1 or append; playback_queue_insert keeps every queue index right. Shuffle picks at
 * random, so the first inserted track is forced once (ringnav_shuffle). */
void qm_insert(void *queue, void *add, int next) {
    unsigned at = playback_queue_insert(queue, add, next);
    if (next) queue_force((int)at);
}

static int qm_apply(void *add, int next) {
    void *queue = P(mcl_pdeqplaylist, 0);
    if (!queue || airplayGetFlag() == 2) return 0;
    unsigned size = deque_size(queue), type = (unsigned)MCL(MCL_TYPE), n = deque_size(add);
    /* Only a local (folder or library) queue grows; streams keep theirs. */
    if (size && !local_class(type)) return 0;
    int album = qm.qm_kind == QM_COVERFLOW || qm.qm_kind == QM_COVERALBUM;
    if (n && !size) { /* loads without starting playback; only a real folder is class 1 */
        if (album) album_memory(deque_at(add, 0));
        mclLoadPlayList(add, 0, qm.qm_kind == QM_FOLDER ? 1 : album ? 0xff10 : (int)qm.qm_cls);
        playback_added();
    } else if (n)
        qm_insert(queue, add, next);
    return n != 0;
}

/* Go to album/artist reuse g_local_classinfo_save, which the pages underneath reload from when
 * they come back, so it is put back as the page opened here closes. */
static int qm_restore(void *page, event_t *event) {
    memcpy((void *)g_local_classinfo_save, qm.qm_classinfo, sizeof qm.qm_classinfo);
    return 0;
}
static void qm_restore_on(widget_t *page) {
    widget_t *top = window_manager_get_top_window(window_manager());
    if (top != page) widget_on(top, EVT_WINDOW_CLOSE, qm_restore, top);
}

/* Artist info's page for r: artistinfo_page with {class, record} (Ratings → Artists' rows too). */
void artist_page(unsigned cls, void *r) {
    widget_t *page = window_manager_get_top_window(window_manager());
    struct {
        int cls;
        void *r;
    } context = { (int)cls, r };
    memcpy(qm.qm_classinfo, (void *)g_local_classinfo_save, sizeof qm.qm_classinfo);
    navigator_to_with_context("localmusic/artistinfo_page", &context);
    qm_restore_on(page);
}
/* Go to Artist and More's Artist info name the page from a copy, leaving the track artist alone.
 * For Library playback player_get_id3info copies the artist but omits the album artist. Use the
 * row's album artist first, then the playing file's for a folder row without tags. */
static void *artist_row(void *r, unsigned *row) {
    if (!r || I(artist_type, 0) != 1) return r;
    const char *aa = P(r, REC_ALBUM_ARTIST);
    if (!aa || !*aa) aa = now_tag(r, REC_ALBUM_ARTIST);
    if (!aa || !*aa) return r;
    memcpy(row, r, REC_SIZE);
    P(row, REC_ARTIST) = (void *)aa;
    return row;
}
/* Artist info's playing row (tools/build.py MORE_ARTIST_ROW), as Go to Artist's. */
void *ringnav_more_artist(void *queue, unsigned i) {
    static unsigned row[REC_SIZE / 4];
    return artist_row(deque_at(queue, i), row);
}

/* Now Playing's More rows, for this record: Album info (0x53d2ec) fills the album query and opens
 * playerjumpinfo_page; Artist info opens artistinfo_page with {class, record}. A song played in
 * Coverflow, or with Artist albums: Coverflow, goes to the album's tracks in Coverflow instead, as
 * Go to Artist reaches its covers. A card app's song goes to the app's page when it offers one
 * (addon.c addon_goto). */
static void qm_goto(void *r, int album) {
    unsigned char *info = (unsigned char *)g_local_classinfo_save;
    widget_t *page = window_manager_get_top_window(window_manager());
    /* a card app's song (Qobuz's): the app's own page for its album or artist, when it says so */
    if (addon_goto(P(r, REC_PATH), P(r, album ? REC_ALBUM : REC_ARTIST), album)) return;
    if (album && (navigator_window_is_exist("coverflow_page") || pod_value(POD_ARTIST_CF)) &&
        coverflow_goto_album(r))
        return;
    if (!album) {
        unsigned row[REC_SIZE / 4];
        artist_page(qm.qm_cls, artist_row(r, row));
        return;
    }
    memcpy(qm.qm_classinfo, info, sizeof qm.qm_classinfo);
    info[9] = 0;
    tk_snprintf((char *)info + 0xd, 0x100, "%s", (const char *)P(r, REC_ALBUM));
    tk_snprintf((char *)info + 0x10d, 0x100, "%s", (const char *)P(r, REC_ARTIST));
    *(int *)info = 0xff10;
    album_open(r);
    navigator_to("playerjumpinfo_page");
    qm_restore_on(page);
}

static int qm_open(const void *info);

/* New Playlist (edit 0), Select Playlists… (1) and Import Playlists (2) run once the dialog is
 * destroyed, so the Playlists page is on top however its close animates (playlists.c's click acts
 * on the top page only), and from the pass after, so the covers never close inside the dialog's
 * destroy. */
static int qm_edit_run(const void *info) {
    playlists_edit((int)(long)P(info, TIMER_CTX));
    return 0;
}
static int qm_edit_due(void *edit, event_t *event) {
    timer_add(qm_edit_run, edit, 0);
    return 0;
}

/* Play Next and Add to Queue that worked: the chosen row blinks, dark from the press for half of
 * QM_BLINK_MS, then lit for the other half, and the menu closes, as an iPod's does. The queue has
 * changed at the press. Dark is touch mode's hidden selection, lit ringnav_light's, so every
 * theme's menu blinks as it draws its selection, on the row chosen. Meanwhile the blink owns the
 * menu: taps are dropped (qm_pick), and the wheel and Centre (ringnav, qm_blinking); Return
 * closes the menu at once (qm_close). ponytail: a feel number, to tune on a Q2. */
#define QM_BLINK_MS 280
static int qm_blinked(const void *unused) {
    qm.qm_blink = 0; /* this timer's id: removed by its 0 */
    st.touch_mode = qm.qm_touch;
    qm_close();
    return 0; /* RET_REMOVE */
}
static int qm_lit(const void *unused) {
    qm.qm_blink = timer_add(qm_blinked, (void *)0, QM_BLINK_MS / 2);
    widget_t *view = st.qm_dialog ? widget_lookup(st.qm_dialog, "scroll_view", 1) : (void *)0;
    if (view) ringnav_light(view, qm.qm_row);
    if (st.qm_dialog) widget_invalidate_force(st.qm_dialog, (void *)0);
    return 0; /* RET_REMOVE */
}

/* Deferred so the dialog is never closed under its own click dispatch. */
static int qm_run(const void *unused) {
    qm.qm_timer = 0;
    if (!st.qm_dialog) return 0;
    unsigned edit = qm.qm_action - QA_NEW_PLAYLIST; /* playlists_edit's: New, Select, Import */
    if (edit <= 2) widget_on(st.qm_dialog, EVT_DESTROY, qm_edit_due, (void *)(long)edit);
    if (qm.qm_action >= QA_CHOICE && qm.qm_choice == QM_SORTS) {
        /* before the close: Albums loads its list as it comes back, inside it */
        unsigned n;
        int now;
        const unsigned char *o = qm_orders(&n, &now);
        void *held = o ? qm_record() : 0;
        if (held)
            (qm.qm_kind == QM_ALBUM ? album_order_pick
                                    : coverflow_sort_pick)(o[qm.qm_action - QA_CHOICE], held);
        qm_close();
        return 0;
    }
    if (qm.qm_action >= QA_CHOICE && (qm.qm_choice == QM_APP || qm.qm_choice == QM_HIRES)) {
        void (*pick)(int) = qm.qm_choice == QM_HIRES ? hires_pick : addon_menu_pick;
        qm_close();
        qm.qm_choice = 0;
        pick(qm.qm_action - QA_CHOICE);
        return 0;
    }
    if (qm.qm_action != QA_NEXT && qm.qm_action != QA_ADD) qm_close(); /* they may blink first */
    void *r = qm_record();
    int a = qm.qm_action, cls = qm.qm_kind == QM_COVERFLOW ? 0xf001 : (int)qm.qm_cls;
    /* an album's or artist's own Favourites and Rate */
    unsigned artist = r ? qm_artist_id(r) : 0, aid = artist ? artist : r ? qm_album_id(r) : 0;
    int k = artist ? RATE_ARTISTS : RATE_ALBUMS;
    if (r && a >= QA_CHOICE) {
        if (!playback_set(qm.qm_choice - 1, a - QA_CHOICE)) toast(tr("Queue unchanged"));
        qm.qm_choice = 0;
    } else if (r && a == QA_CHAPTERS) {
        chapters_open(r);
    } else if (r && a == QA_SAVE_QUEUE) {
        playlist_save_queue(qm.qm_queue);
    } else if (r && a == QA_RESTORE_QUEUE) {
        if (!check_forbid_play_no_headset(0) && !playback_restore_previous())
            toast(tr("Could not restore previous queue"));
    } else if (r && a == QA_QUEUE) {
        /* The Shuffle button draws one song at a time. Show its history and held next song
         * without starting a new shuffle or consuming a Play Next pick. */
        if (playback_option(0) || playback_stock_shuffle())
            up_next();
        else
            navigator_to("playerqueue_page");
    } else if (a == QA_MORE && qm.qm_kind == QM_PLAYLIST) {
        if (r) navigator_to_with_context("localmusic/playlistsmore_page", (void *)(long)st.qm_idx);
    } else if (a == QA_REPAIR_PLAYLIST && r) {
        repair_playlist(qm.qm_page, I(r, REC_DISC));
    } else if (edit <= 2) {
        /* the page's own, not the playlist's: qm_edit_due */
    } else if (a == QA_MORE) {
        widget_t *more = np_more(); /* clicked as a tap would, so stock's own handler opens it */
        char click[0x30];
        if (more && !addon_more())
            stock_dispatch_trampoline(more, pointer_event_init(click, EVT_CLICK, more, 0, 0));
    } else if (r && (a == QA_NEXT_GROUP || a == QA_PREV_GROUP)) {
        if (!playback_group_skip(a == QA_NEXT_GROUP)) toast(tr("No other group"));
    } else if (aid && a == QA_RATE) {
        rate_show(window_manager_get_top_window(window_manager()), rate_kept(k, aid), k, aid);
    } else if (aid && (a == QA_FAV || a == QA_UNFAV)) {
        if (rate_saved(rate_keep(k, aid, a == QA_FAV ? 5 : 0)) && !artist)
            rate_album_favs(r, a == QA_FAV);
    } else if (r && a == QA_RATE) {
        rate_open();
    } else if (r && a >= QA_ADV_SHUFFLE && a <= QA_GROUP) {
        qm.qm_choice = a - QA_ADV_SHUFFLE + 1;
        qm_open(0);
    } else if (r && a == QA_SORT) {
        qm.qm_choice = QM_SORTS;
        qm_open(0);
    } else if (a == QA_RANDOM_ALBUM) {
        if (r) coverflow_random_album(1);
    } else if (r && (a == QA_FAV || a == QA_UNFAV)) {
        if (a == QA_FAV) /* tags a folder file as batch-select's Add to My Fav does */
            qm_select(), batch_add_file(cls, 0xf00a, qm_list(), P(p_vector_select_record, 0), 0);
        else
            deleteMusicFromFav(r);
        ratings_copy_due();
        fav_told(r, a == QA_FAV);
        st.np_seen = 0; /* the menu's close drew Now Playing's heart before the change: again */
        if (a == QA_UNFAV && cls == 0xf00a)
            g_delete_flag = 1; /* My Fav reloads, as Now Playing's heart (0x54061c) */
    } else if (a == QA_START_RANGE || a == QA_CANCEL_RANGE) {
        if (r && qm_under() == qm.qm_page)
            range_mark(qm.qm_page, qm_list(), qm.qm_browse, a == QA_START_RANGE);
    } else if (r && (a == QA_PLAYLIST || a == QA_ADD_RANGE)) {
        unsigned n = 1;
        qm_songs_free();
        /* a row of songs' own now: the picker covers its page, so its row can't be read at the
         * pick. None, or more than one add writes (PL_ADD_MAX), is refused before the picker. */
        if (a == QA_ADD_RANGE) {
            if (qm_under() != qm.qm_page) return 0;
            qm.qm_songs = range_songs(qm.qm_page, qm_list(), qm.qm_browse);
            if (!qm.qm_songs) return 0;
            n = deque_size(qm.qm_songs);
        } else if (qm_own_songs())
            n = deque_size(qm.qm_songs = qm_collect(r));
        else
            qm_select();
        if (!n || n > PL_ADD_MAX) {
            qm_songs_free();
            toast(n ? tr("Too many songs to add") : tr("No songs yet"));
            return 0;
        }
        navigator_to_with_context(
            "localmusic/playlist_page",
            (void *)(long)((qm.qm_kind == QM_PLAYING ? 0x20000 : 0x10000) | cls));
        widget_t *top = window_manager_get_top_window(window_manager());
        if ((qm.qm_kind != QM_SONG || qm.qm_search || a == QA_ADD_RANGE) &&
            !tk_strcmp(widget_get_prop_str(top, "name", ""), "playlist_page")) {
            st.qm_playlist = top;
            qm_playlist_bind(top, 0, qm_playlist_pick);
            widget_on(top, EVT_DESTROY, qm_playlist_gone, top);
        } else /* no picker came up to pick their playlist */
            qm_songs_free();
    } else if (r && a == QA_RESUME) { /* the list's songs from the chapter; the poll seeks */
        int at = 0, off = 0;
        void *list = qm_list(), *t = book_place(list, r, &at, &off), *songs;
        if (t && (songs = _create_deque("stSongInfo"))) {
            deque_init(songs);
            for (unsigned i = 0; i < deque_size(list); i++)
                if (I(deque_at(list, i), REC_TYPE) == 8) _deque_push_back(songs, deque_at(list, i));
            st.rs_go_key = listen_key(t);
            st.rs_go = off;
            st.rs_go_at = (unsigned)time_now_ms();
            play_folder(songs, at, 0xf001);
            deque_destroy(songs);
        } else
            toast(tr("Queue unchanged"));
    } else if (r && a == QA_FOLDER) {
        st.go_layer = song_folder(r, st.go_folder);
        if (st.go_layer)
            navigator_to("folder_page"); /* its init, ringnav_folder, opens there */
        else
            toast(tr("Folder not found"));
        st.go_layer = 0; /* never left for a later Folder visit */
    } else if (r && a >= QA_ALBUM)
        qm_goto(r, a == QA_ALBUM);
    else {
        void *add = r ? qm_collect(r) : (void *)0;
        int done = add && (a == QA_SHUFFLE ? shuffle_play(add) : qm_apply(add, a == QA_NEXT));
        if (done && (a == QA_NEXT || a == QA_ADD) &&
            (qm.qm_blink = timer_add(qm_lit, (void *)0, QM_BLINK_MS / 2))) {
            /* Centre's row, or a tap's */
            widget_t *view = widget_lookup(st.qm_dialog, "scroll_view", 1);
            qm.qm_row = view ? widget_get_prop_int(view, SEL, -1) : -1;
            qm.qm_touch = st.touch_mode;
            st.touch_mode = 1; /* dark */
            widget_invalidate_force(st.qm_dialog, (void *)0);
        } else
            qm_close();
        if (!done) toast(tr("Queue unchanged"));
        if (add) deque_destroy(add);
    }
    return 0;
}

/* Touch and centre both arrive as the row's click; the first one wins. */
static int qm_pick(void *action, event_t *event) {
    if (st.qm_dialog && !qm.qm_timer && !qm.qm_blink) {
        qm.qm_action = (int)(long)action;
        qm.qm_timer = timer_add(qm_run, (void *)0, 0);
    }
    return 0;
}

/* Hold menu rows: stock sortselect's list is 210, so three whole rows and the reading margin
 * (SCROLL_MARGIN) show at every scroll, never a half row under the title. */
#define QM_ROW 66
/* Under Classic (classic_dialogs) the hold menu is Cover Flow's flip panel
 * (docs/ipod.md#cover-flow) centred under the bar, opaque: QM_HEAD rows of header holding the
 * navbar's title, then the theme's page rows, QM_ROWS at most (past them it scrolls), all clear of
 * the glass. Under the flat look (flat_dialogs) a round card as wide, HOLD_FOOT of paper under its
 * rows, and as many as keep its ring above QM_FOOT. No dim; hold_paint draws the panel or card. */
#define QM_HEAD 44
#define QM_ROWS 6
static int own_hold(void) { return classic_dialogs() || flat_dialogs(); }
static void hold_open(widget_t *dialog, int n) {
    widget_t *nav = widget_lookup(dialog, "view_navbar", 1),
             *list = widget_lookup(dialog, "list_view", 1);
    if (!nav || !list) return;
    int flat = flat_dialogs(), row = theme()->page_row, foot = flat ? HOLD_FOOT : 0,
        fit = (2 * QM_FOOT - 320 - BAR_ROWS - QM_HEAD - foot) / row,
        rows = n < QM_ROWS ? n : QM_ROWS;
    if (rows > fit) rows = fit;
    int h = QM_HEAD + rows * row + foot, y = BAR_ROWS + (320 - BAR_ROWS - h) / 2;
    widget_t *title = widget_lookup(nav, "scrlabel_title", 1);
    widget_set_prop_str(dialog, "highlight", "");
    widget_set_prop_int(dialog, "style:normal:bg_color", 0);
    widget_set_prop_int(nav, "style:normal:bg_color", 0);
    widget_move_resize(nav, PANEL_X, y, BACK_W, QM_HEAD);
    widget_set_visible(widget_lookup(nav, "img_return", 1), 0, 0);
    widget_move_resize(title, 12, (QM_HEAD - 33) / 2, BACK_W - 24, 33);
    if (flat) { /* the rows' size and ink: white, which Light Mode turns on the paper */
        if (card_theme_glass() && script_face(FONT_BOLD, widget_get_text(title), -1, 0))
            face_states(title, "bold", 22);
        else
            panel_font(title, 25, 1);
        widget_set_prop_int(title, "style:normal:text_color", (int)0xffffffffu);
    } else {
        panel_font(title, 31, 1);
        text_ink(title, 0xffffffffu, INK_LABEL); /* white on the header in either half */
    }
    widget_set_prop_int(list, "style:normal:bg_color", 0);
    widget_move_resize(list, PANEL_X, y + QM_HEAD, BACK_W, rows * row);
    widget_set_prop_str(widget_lookup(list, "scroll_view", 1), "self_layout",
                        "default(x=0,y=0,w=100%,h=100%)");
}
/* A row's label as the flip panel's track: the theme's face, left; Light Mode flips its white. */
static void hold_label(widget_t *item, widget_t *label) {
    widget_set_prop_int(item, "style:normal:bg_color", 0);
    widget_move_resize(label, 12, 0, BACK_W - 24, theme()->page_row);
    panel_font(label, 25, 1);
}
/* A "Sort: Album" text's value, or all of it where the language's has no ": ". */
const char *after_colon(const char *s) {
    for (const char *v = s; *v; ++v) {
        if (v[0] == ':') {
            v++;
            if (*v == ' ') v++;
            return v;
        }
        if ((unsigned char)v[0] == 0xEF && (unsigned char)v[1] == 0xBC &&
            (unsigned char)v[2] == 0x9A) { /* 全角冒号 ： */
            v += 3;
            if (*v == ' ') v++;
            return v;
        }
    }
    return s;
}
/* The title loops, as Now Playing's; stock's sortselect title doesn't. Its holds at its start and
 * end are every label's (ringnav_hscroll_start, ringnav_hscroll_lull). */
static void qm_title(widget_t *dialog, const char *s) {
    widget_t *title = widget_lookup(dialog, "scrlabel_title", 1);
    widget_set_prop_int(title, "loop", 1);
    widget_set_text_utf8(title, s);
}
/* Deferred out of the long-press dispatch. The sortselect init is synchronous and non-modal
 * (it clears to_modal), so the dialog is the top window once navigator_to returns. */
static int qm_open(const void *info) {
    qm.qm_timer = 0;
    widget_t *wm = window_manager(), *page = window_manager_get_top_window(wm);
    if (!usable() || window_manager_is_animating(wm)) return 0;
    /* Keep the choice that determined whether we have a record across the dialog's open. */
    int choice = qm.qm_choice;
    if (choice == QM_HIRES && page != qm.qm_page) return 0;
    int standalone = choice == QM_APP || choice == QM_HIRES;
    void *r = standalone ? 0 : qm_record();
    if (!standalone && !r) return 0;
    /* Song Options replaces the ⋯ page after its click returns. Rate needs Now Playing
     * underneath, and the menu's own More… can then open the dots again. */
    if (info && P(info, TIMER_CTX)) {
        if (page != P(info, TIMER_CTX) || !st.np_win) return 0;
        window_manager_close_window_force(wm, page);
        page = window_manager_get_top_window(wm);
        if (page != st.np_win) return 0;
    }
    int range = !choice && (qm.qm_kind == QM_SONG || qm.qm_kind == QM_COVERFLOW) && st.qm_rows > 1;
    int marked = range && range_marked(page, qm_list(), qm.qm_browse);
    navigator_to("dialog/sortselect_dialog");
    widget_t *dialog = window_manager_get_top_window(wm);
    if (dialog == page) return 0;
    qm.qm_page = page;
    if (tk_strcmp(widget_get_prop_str(dialog, "name", ""), "sortselect_dialog")) {
        window_close(dialog);
        return 0;
    }
    /* The Play hold is a button, as Centre and Return: it ends a click's touch hiding
     * (hide_outline). A choice opens from a row's click, which may be a tap. */
    if (!choice || standalone) st.touch_mode = 0;
    widget_t *back = widget_lookup(dialog, "img_return", 1),
             *view = widget_lookup(dialog, "scroll_view", 1);
    widget_off_by_func(dialog, EVT_KEY_UP, (void *)SORTSELECT_KEYUP, dialog);
    widget_off_by_func(back, EVT_CLICK, (void *)SORTSELECT_CLOSE, dialog);
    widget_on(dialog, EVT_KEY_UP, qm_back, dialog);
    widget_on(back, EVT_CLICK, qm_back, dialog);
    widget_on(dialog, EVT_DESTROY, qm_gone, dialog);
    if (choice) {
        /* stock's play modes, its category named as Group by sets it (album or folder) */
        static const char *const shuffle[2][5] = {
            { N_("Off"), N_("All Songs"), N_("Songs in Album"), N_("Albums"),
              N_("Albums and Songs") },
            { N_("Off"), N_("All Songs"), N_("Songs in Folder"), N_("Folders"),
              N_("Folders and Songs") }
        };
        static const char *const repeat[2][6] = {
            { N_("Play One Song"), N_("Play One Album"), N_("Play All"), N_("Repeat Song"),
              N_("Repeat Album"), N_("Repeat All") },
            { N_("Play One Song"), N_("Play One Folder"), N_("Play All"), N_("Repeat Song"),
              N_("Repeat Folder"), N_("Repeat All") }
        };
        static const char *const groups[] = { N_("Album"), N_("Folder") };
        int kind = choice - 1,
            count = kind == 0   ? 5
                    : kind == 1 ? 6
                                : 2,
            folder = playback_option(2), now = playback_option(kind);
        const char *const *names = kind == 0   ? shuffle[folder]
                                   : kind == 1 ? repeat[folder]
                                               : groups;
        const char *title = kind == 0 ? tr("Shuffle") : kind == 1 ? tr("Repeat") : tr("Group by");
        const unsigned char *orders = 0;
        char head[64];
        if (choice == QM_SORTS) {
            unsigned n = 0;
            int sort = 0;
            orders = qm_orders(&n, &sort);
            count = orders ? (int)n : 0;
            for (now = 0; now < count - 1 && orders[now] != sort;) ++now;
            const char *text = sort_text(sort), *word = after_colon(text);
            tk_snprintf(head, sizeof head, "%.*s", word == text ? 0 : (int)(word - text) - 2, text);
            title = head;
        }
        if (choice == QM_APP) {
            for (count = 0; addon_menu_text(count);) ++count;
            now = -1, title = addon_menu_text(-1);
        }
        if (choice == QM_HIRES) {
            static const char *const views[] = { N_("Artists"), N_("Albums"), N_("All Songs") };
            names = views, count = 3, now = hires_view(), title = tr_key("local_hr");
        }
        qm_title(dialog, title);
        widget_destroy_children(view);
        int painted = own_hold(), row = painted ? theme()->page_row : QM_ROW,
            w = painted ? BACK_W : 375;
        for (int i = 0; i < count; ++i) {
            widget_t *item = list_item_create(view, 0, i * row, w, row);
            widget_use_style(item, "s_listitem_black");
            widget_t *label = hscroll_label_create(item, 30, 0, 310, row);
            widget_use_style(label, "s_scrlabel_white24l");
            widget_set_text_utf8(label, choice == QM_APP ? addon_menu_text(i)
                                        : orders         ? after_colon(sort_text(orders[i]))
                                                         : tr(names[i]));
            if (painted) hold_label(item, label);
            if (i == now) image_base_set_image(image_create(item, w - 35, 0, 24, row), "select");
            widget_on(item, EVT_CLICK, qm_pick, (void *)(long)(QA_CHOICE + i));
        }
        widget_set_prop_int(view, "virtual_h", count * row);
        if (painted) hold_open(dialog, count);
        st.qm_dialog = dialog;
        ringnav_select(view, now < 0 ? 0 : now, count);
        return 0;
    }
    unsigned cls = qm.qm_cls;
    int song = qm.qm_kind == QM_SONG || qm.qm_kind == QM_COVERFLOW || qm.qm_kind == QM_PLAYING;
    unsigned copy[REC_SIZE / 4];
    const char *album = P(r, REC_ALBUM), *artist = P(artist_row(r, copy), REC_ARTIST);
    /* a song by its title: the player's parse names a folder play's untagged record */
    char name[512];
    const char *tag = song ? now_tag(r, REC_TITLE) : (void *)0;
    const char *title = (qm.qm_kind == QM_ALBUM || qm.qm_kind == QM_COVERALBUM) ? album
                        : qm.qm_kind == QM_GROUP ? P(r, qm_by[(cls & 0xf) - 4])
                        : tag && *tag            ? tag
                        : song                   ? track_name(name, sizeof name, r)
                                                 : P(r, REC_NAME);
    if (qm.qm_kind == QM_PLAYLIST && *qm.qm_name) title = qm.qm_name;
    qm_title(dialog, title ? title : "");
    widget_destroy_children(view);
    /* Songs favourite, as stock's heart, and go to their album and artist; collections shuffle.
     * Go to is left out where its single-instance page is already open, or the album is the page.
     */
    unsigned char acts[20], n = 0;
    /* Put the selection ahead of the single song's Add to Playlist. */
    if (marked) acts[n++] = QA_ADD_RANGE, acts[n++] = QA_CANCEL_RANGE;
    /* Shuffle Albums/Folders only: skipping the group comes first */
    int group_first = qm.qm_kind == QM_PLAYING && playback_option(0) >= 3;
    /* Rate (the heart's hold) follows Next/Previous album */
    if (group_first) acts[n++] = QA_NEXT_GROUP, acts[n++] = QA_PREV_GROUP;
    if (group_first && st.rate_win) acts[n++] = QA_RATE;
    int at, off; /* a spoken CUE book's saved place, from any of its tracks */
    if (qm.qm_kind == QM_SONG && book_place(qm_list(), r, &at, &off)) acts[n++] = QA_RESUME;
    acts[n++] = QA_NEXT;
    acts[n++] = QA_ADD;
    if (qm.qm_kind == QM_PLAYING) {
        if (chapter_file(r)) acts[n++] = QA_CHAPTERS;
        acts[n++] = QA_QUEUE;
        acts[n++] = QA_SAVE_QUEUE;
        if (playback_has_previous()) acts[n++] = QA_RESTORE_QUEUE;
    }
    if (!song) acts[n++] = QA_SHUFFLE;
    if (song) acts[n++] = checkFavExist(r) ? QA_UNFAV : QA_FAV;
    /* an album's or artist's own hearts, 5 its favourite */
    unsigned by_artist = song ? 0 : qm_artist_id(r);
    unsigned aid = by_artist ? by_artist : song ? 0 : qm_album_id(r);
    int album_hearts = aid ? rate_kept(by_artist ? RATE_ARTISTS : RATE_ALBUMS, aid) : 0;
    if (aid) acts[n++] = album_hearts == 5 ? QA_UNFAV : QA_FAV, acts[n++] = QA_RATE;
    if (qm.qm_kind < QM_COVERFLOW || qm.qm_kind == QM_PLAYING || qm.qm_kind == QM_COVERALBUM)
        acts[n++] = QA_PLAYLIST;
    /* a card app's song isn't in the Library: Go to only to the app's own page */
    int hidden = song && !addon_goes(P(r, REC_PATH));
    if ((qm.qm_kind == QM_SONG || qm.qm_kind == QM_PLAYING) && album && *album && !hidden &&
        (cls & 0xfff0) != 0xff10 && !navigator_window_is_exist("playerjumpinfo_page") &&
        !coverflow_shows_album(r))
        acts[n++] = QA_ALBUM;
    if ((song || cls == CLASS_ALBUMS) && artist && *artist && !hidden &&
        !navigator_window_is_exist("artistinfo_page"))
        acts[n++] = QA_ARTIST;
    /* ponytail: hidden while a folder_page is open (as Go to's single-instance pages), so a folder
     * play's Now Playing has none; Back reaches that folder_page instead. */
    if (song && !navigator_window_is_exist("folder_page") && song_folder(r, st.go_folder))
        acts[n++] = QA_FOLDER;
    if (qm.qm_kind == QM_PLAYING) {
        acts[n++] = QA_ADV_SHUFFLE;
        acts[n++] = QA_REPEAT;
        acts[n++] = QA_GROUP;
        if (!group_first && st.rate_win) acts[n++] = QA_RATE;
        if (np_more()) acts[n++] = QA_MORE; /* last: Now Playing's own menu */
    }
    /* a user playlist's (cd_num 0-100): Repair Playlist, above its dots' page */
    if (qm.qm_kind == QM_PLAYLIST && I(r, REC_DISC) >= 0 && I(r, REC_DISC) <= 100)
        acts[n++] = QA_REPAIR_PLAYLIST;
    if (qm.qm_kind == QM_PLAYLIST) acts[n++] = QA_MORE; /* its dots' page */
    /* the list's own rows, which its covers hide: Select Playlists… is Classic's select mode */
    if (qm.qm_kind == QM_PLAYLIST && coverflow_playlist(page)) {
        acts[n++] = QA_NEW_PLAYLIST;
        if (!geom_val(V_TOOLBAR)) acts[n++] = QA_EDIT_PLAYLISTS;
        acts[n++] = QA_IMPORT_PLAYLISTS;
    }
    if (range && !marked) acts[n++] = QA_START_RANGE;
    if (qm.qm_kind == QM_COVERALBUM && coverflow_random_album(0)) acts[n++] = QA_RANDOM_ALBUM;
    unsigned orders_n;
    int order;
    if (qm_orders(&orders_n, &order)) acts[n++] = QA_SORT; /* last: the list's, not the album's */
    static const char *const rows[] = { N_("Play Next"),
                                        N_("Add to Queue"),
                                        N_("Shuffle"),
                                        N_("Add to Favourites"),
                                        N_("Remove from Favourites"),
                                        N_("Add to Playlist"),
                                        N_("Go to Album"),
                                        N_("Go to Artist"),
                                        N_("Shuffle"),
                                        N_("Repeat"),
                                        N_("Group by"),
                                        N_("Next Album"),
                                        N_("Previous Album"),
                                        N_("Rate"),
                                        N_("Resume"),
                                        N_("View Queue"),
                                        N_("Go to Folder"),
                                        N_("Chapters"),
                                        N_("More…"),
                                        N_("New Playlist"),
                                        N_("Select Playlists…"),
                                        N_("Import Playlists"),
                                        N_("Repair Playlist"),
                                        0,
                                        N_("Save Queue as Playlist"),
                                        N_("Start Selection"),
                                        N_("Add Selection to Playlist"),
                                        N_("Cancel Selection"),
                                        N_("Random Album"),
                                        N_("Restore Previous Queue") };
    char rated[128];
    /* stock sortselect row styles */
    int painted = own_hold(), pitch = painted ? theme()->page_row : QM_ROW;
    for (int i = 0; i < n; ++i) {
        widget_t *item = list_item_create(view, 0, i * pitch, painted ? BACK_W : 375, pitch);
        widget_use_style(item, "s_listitem_black");
        widget_t *label = hscroll_label_create(item, 30, 0, 266, pitch);
        widget_use_style(label, "s_scrlabel_white24l");
        if (acts[i] == QA_RATE) {
            int h = aid ? album_hearts : checkFavExist(r) ? 5 : rate_kept(0, listen_key(r));
            const char *row = by_artist ? tr("Rate Artist") : aid ? tr("Rate Album") : tr("Rate");
            char hs[16];
            tk_snprintf(rated, sizeof rated, h ? "%s  %s" : "%s", row, hearts_text(hs, h));
        }
        widget_set_text_utf8(
            label, acts[i] == QA_RATE   ? rated
                   : acts[i] == QA_SORT ? sort_text(order)
                   : acts[i] == QA_GROUP
                       ? (playback_option(2) ? tr("Group by: Folder") : tr("Group by: Album"))
                   : acts[i] == QA_NEXT_GROUP && playback_option(2) ? tr("Next Folder")
                   : acts[i] == QA_PREV_GROUP && playback_option(2) ? tr("Previous Folder")
                                                                    : tr(rows[acts[i] - 1]));
        if (painted) hold_label(item, label);
        widget_on(item, EVT_CLICK, qm_pick, (void *)(long)acts[i]);
    }
    widget_set_prop_int(view, "virtual_h", n * pitch);
    if (painted) hold_open(dialog, n);
    st.qm_dialog = dialog;
    return 0;
}

/* A playlist's hold, from its row or its cover: the list's own menu, at its index in the live list
 * (p_deque_playlist), which its More page takes. A cover's title is the name the covers show: the
 * live list keeps a renamed one's old name until its page is on top again. */
static int qm_list_hold(unsigned at, char *key, void *cover) {
    void *lists = P(p_deque_playlist, 0);
    void *r = lists && at < deque_size(lists) ? deque_at(lists, at) : 0;
    if (!key || !r || !(qm.qm_timer = timer_add(qm_open, (void *)0, 0))) return 0;
    qm.qm_kind = QM_PLAYLIST;
    const char *name = cover ? P(cover, REC_TITLE) : 0;
    tk_snprintf(qm.qm_name, sizeof qm.qm_name, "%s", name ? name : "");
    qm.qm_cls = 0xf001; /* its songs load as a song list, as Shuffle's (play_folder) */
    st.qm_idx = at;
    st.qm_rows = deque_size(lists);
    qm.qm_hash = rec_hash(r);
    return hold_taken(key);
}

/* A card app's options (addon.c: an action's reply gave them): the hold menu as a choice's, over
 * the page that is up, its title and rows addon_menu_text's and a pick addon_menu_pick's. */
void qm_app(void) {
    if (st.qm_dialog || qm.qm_timer) return;
    qm.qm_choice = QM_APP;
    qm.qm_timer = timer_add(qm_open, (void *)0, 0);
}

/* The same playing song for a Play/Pause hold and the ⋯ page's Song Options row. */
static int qm_playing(widget_t *more) {
    unsigned at, n;
    void *r = queue_now(&at, &n), *q = P(mcl_pdeqplaylist, 0);
    if (!r || !(qm.qm_timer = timer_add(qm_open, more, 0))) return 0;
    qm.qm_choice = qm.qm_search = 0;
    qm.qm_kind = QM_PLAYING;
    qm.qm_cls = 0xf001;
    qm.qm_queue = q;
    st.qm_idx = at;
    st.qm_rows = n;
    qm.qm_hash = rec_hash(r);
    qm.qm_queue_hash = queue_hash(q);
    return 1;
}

static int song_options(void *win, event_t *event) {
    if (!st.qm_dialog && !qm.qm_timer && !st.qm_playlist && qm_local_queue()) qm_playing(win);
    return 0;
}

void qm_more_row(widget_t *win, widget_t *view, int at) {
    widget_t *label = list_row_core(view, "player_playlist", song_options, win, 220, 1);
    widget_set_text_utf8(label, tr("Song Options"));
    widget_restack(P(P(label, W_PARENT), W_PARENT), at);
}

/* The hold: the same gates and row as a centre press, over the stock showlist or Coverflow's
 * own tracks (row count checked), or the album at the centre of Coverflow's covers. A Search
 * result's row is its Library list's (search_cls): stock's queries fill its records through the
 * same row callbacks, and its clicks open them as those lists' rows. Everything else stays
 * stock. */
int qm_hold(void) {
    widget_t *wm = window_manager(), *top = window_manager_get_top_window(wm);
    const char *name = top ? widget_get_prop_str(top, "name", "") : "";
    int playing = !tk_strcmp(name, "playing_page");
    if (st.rate_on && top == st.rate_on) { /* the picker's: the hold and its release do nothing */
        return hold_taken(play_key());
    }
    if (st.qm_dialog || qm.qm_timer || st.qm_playlist || !usable() ||
        (!playing && !allowed_top(top)) || window_manager_is_animating(wm) || pointer_down() ||
        (playing ? !qm_local_queue() : airplayGetFlag() == 2) || g_navbar_status)
        return 0;
    if (playing) {
        char *key = play_key();
        return key && qm_playing(0) ? hold_taken(key) : 0;
    }
    qm.qm_choice = qm.qm_search = 0; /* here: the open menu or its picker still reads its list */
    int kind = contexts[context_id(name)].kind;
    void *album = coverflow_album(top), *cover = coverflow_playlist(top);
    char *key = play_key();
    if (cover)
        return qm_list_hold(playlist_index(P(p_deque_playlist, 0), I(cover, REC_DISC)), key, cover);
    if (album) {
        if (!key || !(qm.qm_timer = timer_add(qm_open, (void *)0, 0))) return 0;
        qm.qm_kind = QM_COVERALBUM;
        qm.qm_cls = CLASS_ALBUMS;
        qm.qm_hash = rec_hash(album);
        return hold_taken(key);
    }
    void *list = page_tracks(top);
    int coverflow = list != 0;
    widget_t *w = surface_under(top, (void *)0, (void *)0, 0);
    int library = w && !tk_strcmp(widget_get_prop_str(w, "name", ""), "scroll_view_localmusic");
    /* Search's tab on show, while its rows are still its query's list; no position memory */
    int search = !tk_strcmp(name, "search_dialog") ? search_rows(top, w) : 0;
    if ((!coverflow && !search && !library && kind < CTX_FOLDER) || !w || !load(&g_menu, w, 1) ||
        (g_menu.ctx < 0 && !search && !library) || g_menu.kind == 3)
        return 0;
    int cur = reconcile(&g_menu, !moving(&g_menu));
    if (cur < 0) return 0;
    if (library) {
        if (!key || !click_bound(g_menu.at[cur], hires_open)) return 0;
        qm.qm_choice = QM_HIRES;
        qm.qm_page = top;
        qm.qm_timer = timer_add(qm_open, (void *)0, 0);
        return hold_taken(key);
    }
    /* A playlist row's hold queues its songs; More… opens the page its trailing dots do. The Add
     * to Playlist picker shares playlist_page's name and keeps stock's hold: its add mode tells
     * the two apart, as the showlist under it is another page's. */
    if (!tk_strcmp(name, "playlist_page") && widget_get_prop_int(top, PL_MODE, 0)) return 0;
    if (!tk_strcmp(name, "playlist_page")) {
        /* The row's index counts Import and Export; its dots' name carries the playlist's. */
        widget_t *more = more_image(g_menu.at[cur]);
        return qm_list_hold((unsigned)atoi(more ? widget_get_prop_str(more, "name", "") + 8 : "-1"),
                            key, 0);
    }
    if (!coverflow) list = search ? P(p_deque_searchshowlist, 0) : P(p_deque_showlist, 0);
    /* Search's rows are its list's (search_rows), past the wheel's MAX_ENTRIES too */
    if (!list || (!search && deque_size(list) != (unsigned)g_menu.rows) ||
        (unsigned)g_menu.id[cur] >= deque_size(list))
        return 0;
    void *r = deque_at(list, g_menu.id[cur]);
    /* Search's tabs, 0xff15 on: Songs, Albums, Artists, Genres. Songs as Local Songs', not
     * stock's 0xff15, which Go to Album leaves out as an album's own list. */
    static const unsigned short search_cls[] = { 0xf001, CLASS_ALBUMS, 0xf004, 0xf006 };
    /* An artist's tabs reload the showlist with load_localartist_list, which sets classinfo +0
     * (0xff07 songs, 0xff01 albums) but not g_class_type. */
    unsigned cls =
        search ? search_cls[search - 0xff15]
               : (unsigned)(tk_strcmp(name, "artistinfo_page") ? I(g_class_type, 0)
                                                               : I(g_local_classinfo_save, 0));
    if (!r || !key) return 0;
    qm.qm_kind = I(r, REC_TYPE) == 8 ? QM_SONG : 0;
    if (coverflow) {
        if (qm.qm_kind) qm.qm_kind = QM_COVERFLOW;
    } else if (kind == CTX_FOLDER) {
        if (I(r, REC_TYPE) == 4) qm.qm_kind = QM_FOLDER;
    } else if (cls == CLASS_ALBUMS || (cls >= CLASS_ARTIST_ALBUMS && cls <= 0xff03))
        qm.qm_kind = QM_ALBUM; /* all albums, and an artist's, composer's or genre's */
    else if (cls >= 0xf004 && cls <= 0xf006)
        qm.qm_kind = QM_GROUP; /* artist, composer and genre lists */
    if (!qm.qm_kind || !(qm.qm_timer = timer_add(qm_open, (void *)0, 0))) return 0;
    qm.qm_cls = cls;
    st.qm_idx = (unsigned)g_menu.id[cur];
    st.qm_rows = deque_size(list);
    qm.qm_search = search != 0;
    qm.qm_hash = rec_hash(r);
    qm.qm_browse = browse_hash();
    return hold_taken(key);
}
