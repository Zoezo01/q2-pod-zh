/* The Library's own list pages: Shuffle, Most Played, the card's songs (Tidal Downloads and a card
 * app's local rows), Era and Long Songs. */
#include "navigation.h"

/* Tidal Downloads' (or a card app's) songs page and its songs, its timer, and whether it shows
 * Clear All Downloads' confirmation; Tidal Downloads' first row's caption while its list shows;
 * the library generation Most Played's kept tracks are of (~library_gen once stale); the Library
 * Shuffle menu's page, kept across picks. */
static struct {
    widget_t *td_page;
    void *td_list;
    widget_t *td_all, *td_view;
    unsigned td_revision;
    unsigned td_timer;
    int td_asking;
    unsigned mp_gen;
    widget_t *sp_page;
} ll __attribute__((section(".scratch")));

/* songs_unsorted(0)'s rows whose path is one of paths, in its order, in a deque of their own; 0
 * without memory for the SQL. One IN list: one table scan (`not indexed`: songtable_time_create's
 * order would cost a row seek per song) for any n. A snapshot's 999 paths make at most about 2 MB
 * of SQL, which stock's SQLite 3.19.3 runs. Straight to stock's query, as library_query's rewrites
 * fit 2 KB. Shared with ratings.c's My Fav pages (rc_unfav). */
int path_query(void *sql) {
    return stock_dbquery_trampoline("/mnt/data/database.db", sql, (void *)db_song_row_callback, 0);
}
void *songs_by_path(const char *const *paths, unsigned n) {
    static const char head[] = "select * from songtable not indexed where fileurl in (";
    static const char tail[] = ") order by time_create desc"; /* getAllMusic(3)'s order */
    unsigned size = sizeof head + sizeof tail;
    for (unsigned i = 0; i < n; ++i) {
        /* One entry in the IN list matches every track of a CUE image. */
        if (i && !strcmp(paths[i - 1], paths[i])) continue;
        size += 3; /* the quotes and a comma */
        for (const char *c = paths[i]; *c; ++c) size += 1 + (*c == '\'');
    }
    char *sql = calloc(size, 1);
    if (!sql) return 0;
    memcpy(sql, head, sizeof head - 1);
    unsigned at = sizeof head - 1;
    for (unsigned i = 0; i < n; ++i) {
        if (i && !strcmp(paths[i - 1], paths[i])) continue;
        if (i) sql[at++] = ',';
        scan_quote(sql, size, &at, paths[i]); /* fits: tail's room follows, past its 3-byte guard */
    }
    memcpy(sql + at, tail, sizeof tail);
    int count;
    void *out = staged(path_query, sql, &count);
    free(sql);
    return out;
}
/* The same for the rows of n ids that are the Library's music (MUSIC_WHERE, its scope token
 * expanded here as library_query would, and without memory for that the whole library), a rowid
 * lookup each, in getAllMusic(3)'s order: its walk of songtable_time_create, equal stamps by id. */
static void *id_rows(const unsigned *ids, unsigned n, int scoped) {
    static const char head[] = "select * from songtable not indexed where id in (";
    static const char tail[] = ") and " MUSIC_WHERE " order by time_create desc,id";
    unsigned size = sizeof head + sizeof tail + 11 * n, at = sizeof head - 1;
    char *sql = calloc(size, 1);
    if (!sql) return 0;
    memcpy(sql, head, at);
    for (unsigned i = 0; i < n; ++i) /* 10 digits and a comma at most */
        at += (unsigned)tk_snprintf(sql + at, size - at, i ? ",%u" : "%u", ids[i]);
    if (scoped)
        memcpy(sql + at, tail, sizeof tail);
    else
        sql[at] = ')';
    char *expanded = scoped ? library_scope_query(sql) : 0;
    int count;
    void *out = staged(path_query, expanded ? expanded : sql, &count);
    if (count < 0) ++library_failed; /* path_query bypasses the hook that counts failed reads */
    free(expanded);
    free(sql);
    return out;
}
void *songs_by_id(const unsigned *ids, unsigned n) { return id_rows(ids, n, 1); }
/* Like songs_by_path, a restored queue includes songs outside the current Library scope. */
void *resume_by_id(const unsigned *ids, unsigned n) { return id_rows(ids, n, 0); }

/* Collection Shuffle is Shuffle Songs over the collection. */
int shuffle_play(void *all) {
    int size = (int)deque_size(all);
    if (size) {
        int at = (int)rand_below((unsigned)size);
        if (playback_keeps(all, at)) { /* not a pick of it: another song, or alone, Now Playing */
            if (size == 1) {
                playback_np();
                return size;
            }
            at = (at + 1 + (int)rand_below((unsigned)size - 1)) % size;
        }
        if (check_forbid_play_no_headset(0)) return size;
        unsigned loads = playback_loads;
        playback_pick_begin();
        int mode = playback_unshuffle();
        playback_clear(); /* stock Shuffle keeps Shuffle Albums/Folders otherwise */
        config_playmode(2, 1);
        play_folder(all, at, 0xf001);
        playback_pick_end();
        /* Now Playing checks Require Output again. Without a load this is still the old queue. */
        if (playback_loads == loads)
            config_playmode(mode, 1);
        else
            playback_shuffle(mode); /* an order Up Next can list, stock Shuffle as fallback */
    }
    return size;
}

/* The Library's Shuffle row opens these three actions on one page. A pick starts playback and
 * leaves the page open, as Most Played's rows do. Album and folder shuffles queue and group the
 * whole library, hence the note. */
static int sp_pick(void *ctx, event_t *event) {
    int n, k = (int)(long)ctx;
    void *all = staged(songs_unsorted, (void *)1, &n);
    if (!(k ? playback_groups(all, k - 1) : shuffle_play(all)))
        toast(k && deque_size(all) ? tr("Too many songs to shuffle") : tr("Update Library first"));
    deque_destroy(all);
    return 0;
}

static int sp_closed(void *ctx, event_t *event) {
    ll.sp_page = 0;
    return 0;
}

int shuffle_menu(void *ctx, event_t *event) {
    if (ll.sp_page || !(ll.sp_page = page_open("shuffle_page", sp_closed, page_keyup))) return 0;
    widget_t *view = page_list(ll.sp_page, ll.sp_page, 0, tr("Shuffle"), 3, 48);
    page_row_detail(view, 0, tr("Shuffle Songs"), 0, sp_pick);
    page_row_detail(view, 1, tr("Shuffle Albums"), 0, sp_pick);
    page_row_detail(view, 2, tr("Shuffle Folders"), 0, sp_pick);
    /* With the title in the bar: centred at the page's foot, its box clear of the glass. */
    widget_t *note = theme()->page_title_h ? text(ll.sp_page, 20, 200, 335, 24)
                                           : text(ll.sp_page, 46, 262, 283, 24);
    widget_set_prop_int(note, "style:normal:text_color", (int)0xffaaaaaau);
    widget_set_text_utf8(note, tr("Albums and folders take a moment to shuffle"));
    theme_font(note, ROLE_INFO, FONT_ROW);
    widget_set_prop_int(note, "style:normal:font_size", 16);
    return 0;
}

/* Most Played's row: the ranked list from that track, as a library (not folder) queue. */
static int mp_play(void *ctx, event_t *event) {
    play_folder(st.mp_list, (int)(long)ctx, 0xf001);
    return 0;
}

/* One index for the library pass and the ranking, rebuilt on each open since a play moves
 * its slot to the front. Chains hold slot + 1 (0 ends one), in the table's recency order. */
typedef struct {
    unsigned short head[PLAYS_SLOTS], next[PLAYS_SLOTS];
} play_index;
static int plays_index(play_index *ix) {
    int any = 0;
    memset(ix->head, 0, sizeof ix->head);
    if (!plays_load(0)) return 0;
    unsigned i = PLAYS_SLOTS;
    do {
        unsigned key = st.plays[i - 1].key;
        if (!key) continue;
        unsigned bucket = key % PLAYS_SLOTS;
        ix->next[i - 1] = ix->head[bucket];
        ix->head[bucket] = (unsigned short)i;
        any = 1;
    } while (--i);
    return any;
}
static unsigned play_slot(const play_index *ix, unsigned key) {
    for (unsigned i = ix->head[key % PLAYS_SLOTS]; i; i = ix->next[i - 1])
        if (st.plays[i - 1].key == key) return i - 1;
    return PLAYS_SLOTS;
}

typedef struct {
    unsigned index, score;
} ranked_song;

/* Each source occurs once. If an earlier swap displaced it, follow the recorded
 * destinations to its current slot. Move the whole owned row and let the deque
 * release only the rows below the cut. */
static void keep_ranked(void *songs, ranked_song *rank, unsigned top, unsigned size) {
    for (unsigned i = 0; i < top; ++i) {
        unsigned from = rank[i].index;
        while (from < i) from = rank[from].index;
        rank[i].index = from;
        if (from != i) song_swap(songs, i, deque_at(songs, from));
    }
    for (; size > top; --size) deque_pop_back(songs);
}

/* Keep the PLAYS_TOP most played songs in place, most played first and, among
 * equal counts, most recently counted first. Return how many remain. */
static int mp_rank(void *songs, ranked_song *rank, const play_index *ix) {
    unsigned top = 0, size = deque_size(songs);
    for (unsigned i = 0; i < size; i++) {
        unsigned j = play_slot(ix, listen_key(deque_at(songs, i)));
        if (j == PLAYS_SLOTS) continue;
        unsigned c = st.plays[j].n * PLAYS_SLOTS + PLAYS_SLOTS - j;
        if (!c || (top == PLAYS_TOP && rank[top - 1].score >= c)) continue;
        unsigned at = top < PLAYS_TOP ? top++ : PLAYS_TOP - 1;
        for (; at > 0 && rank[at - 1].score < c; at--) rank[at] = rank[at - 1];
        rank[at] = (ranked_song){ i, c };
    }
    keep_ranked(songs, rank, top, size);
    return (int)top;
}

/* Most Played's counted songs' ids. */
static struct {
    unsigned *v, n, cap;
    const play_index *ix;
} ids __attribute__((section(".scratch")));
/* id added to ids; 1 (and nothing added) out of memory. */
static int ids_add(unsigned id) {
    if (ids.n == ids.cap) {
        unsigned cap = ids.cap ? ids.cap * 2 : 1024, *p = realloc(ids.v, cap * sizeof *p);
        if (!p) return 1;
        ids.v = p, ids.cap = cap;
    }
    ids.v[ids.n++] = id;
    return 0;
}

/* The counted songs' ids, from one pass over every song's id, path and CUE start on stock's shared
 * connection (rank_query's toolsQueryDbTable), each row keyed as listen_key keys a record
 * (ratings.c's rc_row) and looked up among the table's keys (out of memory, the ids so far). */
static int counted_row(void *ctx, int n, char **v, char **c) {
    if (n != 3 || !v[0] || !v[1]) return 0;
    unsigned key = listen_path(v[1], library_number(v[2]));
    return play_slot(ids.ix, key) == PLAYS_SLOTS ? 0 : ids_add((unsigned)library_number(v[0]));
}
static int counted_query(void *unused) {
    return toolsQueryDbTable("/mnt/data/database.db", "select id,fileurl,time from songtable",
                             (void *)counted_row, 0);
}
/* The counted songs that are music in the Library's scope, the rows getAllMusic(3) gives for them
 * in its order, in a deque of their own; 0 without memory for the fetch's SQL. */
static void *counted_songs(const play_index *ix) {
    int count;
    ids.ix = ix;
    deque_destroy(staged(counted_query, 0, &count));
    ids.ix = 0;
    void *out = ids.n ? songs_by_id(ids.v, ids.n) : song_list();
    free(ids.v);
    ids.v = 0, ids.n = ids.cap = 0;
    return out;
}

/* Coverflow's Most Played order: every counted song's listens added to sum[album_of(song)], the
 * album's index in Coverflow's list (-1 none). One pass over the counted songs' rows (without
 * memory for their fetch, the library's).
 * ponytail: each sort by Most Played still hashes every song's path on the UI thread
 * (counted_songs' pass), as Most Played's first open does. */
void album_plays(int (*album_of)(void *), unsigned *sum) {
    play_index ix;
    if (!plays_index(&ix)) return;
    int n;
    void *songs = counted_songs(&ix);
    if (!songs) songs = staged(songs_unsorted, (void *)1, &n);
    for (unsigned i = 0, size = deque_size(songs); i < size; i++) {
        void *r = deque_at(songs, i);
        unsigned j = play_slot(&ix, listen_key(r)), c = j == PLAYS_SLOTS ? 0 : st.plays[j].n;
        int a = c ? album_of(r) : -1;
        if (a >= 0) sum[a] += c;
    }
    deque_destroy(songs);
}

/* Where key is among Most Played's tracks, -1 when not (or none are kept). */
static int mp_find(unsigned key) {
    if (!st.mp_list) return -1;
    for (unsigned i = 0, size = deque_size(st.mp_list); i < size; i++)
        if (listen_key(deque_at(st.mp_list, i)) == key) return (int)i;
    return -1;
}

/* resume.c's play_count: r's play counted (key), taking evicted's slot (0 for none). Most
 * Played's kept tracks take a newly counted song, unless its page shows them (its rows and song
 * menu match the deque); one that loses its count may have hidden the next best, which only the
 * library's counted songs show. */
void mp_counted(void *r, unsigned key, unsigned evicted) {
    if (evicted && mp_find(evicted) >= 0)
        ll.mp_gen = ~library_gen;
    else if (st.mp_list && mp_find(key) < 0) {
        if (!st.mp_page && deque_size(st.mp_list) < 2 * PLAYS_TOP)
            _deque_push_back(st.mp_list, r);
        else
            ll.mp_gen = ~library_gen;
    }
}

static int mp_closed(void *ctx, event_t *event) {
    st.mp_page = 0;
    return 0;
}

/* Most Played: a page of the PLAYS_TOP most played songs of the library. The library's counted
 * songs are read only when nothing is kept; otherwise the kept tracks are ranked again. Without
 * memory for that read, the whole library is.
 * ponytail: the first open after boot or a library change still hashes every song's path, and a
 * song first counted from stock's folder browser shows without its artist until then (no library
 * tags). */
int most_played(void *ctx, event_t *event) {
    if (st.mp_page || !(st.mp_page = page_open("mostplayed_page", mp_closed, page_keyup))) return 0;
    ranked_song rank[PLAYS_TOP];
    unsigned gen = library_gen;
    play_index ix;
    int any = plays_index(&ix);
    void *from = st.mp_list;
    if (!from || ll.mp_gen != gen) {
        /* A failed id pass or fetch can leave a partial list. Retry it on the next open. */
        unsigned failed = library_failed;
        int n = 0;
        from = any ? counted_songs(&ix) : song_list();
        if (!from) from = staged(songs_unsorted, (void *)1, &n);
        ll.mp_gen = st.plays_read && failed == library_failed && n >= 0 ? gen : ~gen;
    }
    int top = mp_rank(from, rank, &ix);
    if (st.mp_list && st.mp_list != from) deque_destroy(st.mp_list);
    st.mp_list = from;
    widget_t *view =
        page_list_or(st.mp_page, st.mp_page, tr("Most Played"), tr("No plays yet"), top, 64);
    char name[512], detail[300], count[64];
    for (int i = 0; i < top; i++) { /* the artist, if tagged, and the play count, under the title */
        void *t = deque_at(st.mp_list, (unsigned)i);
        const char *artist = P(t, REC_ARTIST);
        unsigned plays = (rank[i].score - 1) / PLAYS_SLOTS, a = artist && *artist;
        tk_snprintf(count, sizeof count, plays == 1 ? tr("%u play") : tr("%u plays"), plays);
        tk_snprintf(detail, sizeof detail, a ? "%s · %s" : "%s%s", a ? artist : "", count);
        page_row_detail(view, i, track_name(name, sizeof name, t), detail, mp_play);
    }
    return 0;
}

/* Songs on the card, played from it as a folder queue, without Wi-Fi: Tidal Downloads
 * (docs/internals.md#tidal-cache), Streaming's row listing tidal.c's complete downloads, and an
 * add-on's local rows (songs_open: q2-deezer's downloads). A folder lists its songs newest first,
 * or, an album's (q2-deezer's Artist/Album folders, their files "01 - Title [id].flac"), by name:
 * in track order. ponytail: newest download first, not last played; demo imports no utime to touch
 * a replay. */
typedef struct {
    long mtime;
    void *r;
} td_row;
static int td_newer(const void *a, const void *b) {
    long x = ((const td_row *)a)->mtime, y = ((const td_row *)b)->mtime;
    return (y > x) - (y < x);
}
static int td_named(const void *a, const void *b) {
    const char *x = P(((const td_row *)a)->r, REC_NAME), *y = P(((const td_row *)b)->r, REC_NAME);
    return strcmp(x ? x : "", y ? y : "");
}
/* tidal_name writes "<id>-<quality> [Artist - ]Title.ext". Compare the song titles, then
 * the displayed names and finally the files, so two versions keep a stable play order. */
static const char *td_label(const char *f) {
    const char *space = f ? strstr(f, " ") : 0;
    return space ? space + 1 : f ? f : "";
}
static const char *td_title(const char *s, unsigned *len) {
    const char *by = strstr(s, " - ");
    if (by) s = by + 3;
    const char *dot = strrchr(s, '.');
    *len = dot && dot != s ? (unsigned)(dot - s) : strlen(s);
    return s;
}
static int td_by_title(const void *a, const void *b) {
    const char *x = td_label(P(((const td_row *)a)->r, REC_NAME)),
               *y = td_label(P(((const td_row *)b)->r, REC_NAME));
    unsigned nx, ny;
    const char *tx = td_title(x, &nx), *ty = td_title(y, &ny);
    int d = strncasecmp(tx, ty, nx < ny ? nx : ny);
    if (!d) d = (int)nx - (int)ny;
    if (!d) d = strcasecmp(x, y);
    return d ? d : td_named(a, b);
}
/* A song's row: on Tidal Downloads the songs follow Download All's row. */
static int td_play(void *ctx, event_t *event) {
    int i = (int)(long)ctx - (ll.td_all != 0);
    void *t = deque_at(ll.td_list, (unsigned)i);
    if (t && !access(P(t, REC_PATH), 0)) play_folder(ll.td_list, i, 0xf001);
    return 0;
}
/* Tidal Downloads' first row, Download All (docs/internals.md#tidal-download-all): its caption is
 * tidal.c's, written again after a press, which starts or ends it, and as it moves on
 * (tidal_poll). The press may toast, and the page close under that. */
static void td_all_text(int press) {
    char s[160]; /* tidal.c's sentence, in any language */
    tidal_all(press, s, sizeof s);
    if (ll.td_all) widget_set_text_utf8(ll.td_all, s);
}
static int td_all(void *ctx, event_t *event) {
    td_all_text(1);
    return 0;
}
void tidal_all_show(void) { td_all_text(0); }
/* The same order for the page and playback. */
enum { TD_NEWEST, TD_ALBUM, TD_TITLE };
static void *card_songs(const char *dir, int order, int refreshing) {
    int n = 0;
    void *rows = staged(directory, (void *)dir, &n), *songs = 0;
    unsigned size = deque_size(rows), info[36];
    td_row *v = calloc(size + 1, sizeof *v);
    /* Stock can also return no rows for a missing directory. Keep the live page on an
     * incomplete read, but allow a genuinely empty directory to replace it. */
    if (refreshing && (n < 0 || (size ? !v : access(dir, 0)))) goto done;
    n = 0;
    for (unsigned i = 0; v && i < size; i++) { /* songs only: .tmp, .part, folders aren't audio */
        void *r = deque_at(rows, i);
        if (I(r, REC_TYPE) != 8 || !P(r, REC_PATH)) continue;
        if (__xstat(3, P(r, REC_PATH), info)) {
            if (refreshing) goto done;
            continue;
        }
        v[n++] = (td_row){ (long)info[16], r };
    }
    if (n)
        qsort(v, (unsigned)n, sizeof *v,
              order == TD_ALBUM   ? td_named
              : order == TD_TITLE ? td_by_title
                                  : td_newer);
    songs = song_list();
    for (int i = 0; i < n; i++) _deque_push_back(songs, v[i].r);
done:
    free(v);
    deque_destroy(rows);
    return songs;
}
/* A card app's stream folder's songs in play order (addon.c stream_poll), a deque the caller
 * destroys. */
void *app_album_songs(const char *dir) { return card_songs(dir, TD_ALBUM, 0); }

/* A song's label from its file: Tidal's after its "<id>-<quality> ", a card app's before a
 * trailing " [<id>]" (q2-deezer's, as OpenDeezer names them), either less its extension. */
static void song_label(const char *f, int tidal, char *out, unsigned size) {
    tk_snprintf(out, size, "%s", tidal ? td_label(f) : f ? f : "");
    char *dot = strrchr(out, '.'), *id;
    if (dot && dot != out) *dot = 0;
    if (!tidal && (id = strrchr(out, '[')) && id > out + 1 && id[-1] == ' ' &&
        id[strlen(id) - 1] == ']')
        id[-1] = 0;
}
static int td_show(const void *unused);
/* Clear All Downloads…, then on its confirmation Cancel or Remove (row 2: tidal_clear), each
 * through td_show, from a timer, as a row's click may not rebuild the list it is in. */
static int td_clear(void *ctx, event_t *event) {
    if (ll.td_asking && (long)ctx == 2) tidal_clear();
    ll.td_asking = !ll.td_asking;
    rearm(&ll.td_timer, td_show, 0);
    return 0;
}
/* The page's songs, read again; Tidal's (tidal 1) start with Download All's row and end with Clear
 * All Downloads…. Returns the list. */
static widget_t *songs_rows(const char *dir, const char *title, int tidal, int album) {
    unsigned revision = __atomic_load_n(&tidal_revision, __ATOMIC_ACQUIRE);
    void *next =
        card_songs(dir, tidal && pod_value(POD_TIDAL_TITLE) ? TD_TITLE : album, tidal && ll.td_all);
    if (!next) return 0;
    if (ll.td_list) deque_destroy(ll.td_list);
    ll.td_list = next;
    int n = (int)deque_size(ll.td_list);
    widget_t *view =
        tidal ? long_list(ll.td_page, title, n ? n + 2 : 1, 48)
              : page_list_or(ll.td_page, ll.td_page, title, tr("No downloads yet"), n, 48);
    char name[256];
    if (tidal) {
        ll.td_view = view;
        ll.td_all = widget_get_child(page_row_detail(view, 0, "", 0, td_all), 0);
        tidal_all_show();
    }
    for (int i = 0; i < n; i++) {
        song_label(P(deque_at(ll.td_list, (unsigned)i), REC_NAME), tidal, name, sizeof name);
        page_row_detail(view, i + tidal, name, 0, td_play);
    }
    if (tidal && n) page_row_detail(view, n + 1, tr("Clear All Downloads…"), 0, td_clear);
    ll.td_revision = revision; /* another save during the read still needs a refresh */
    return view;
}

/* Don't retry a failed directory read on every UI pass. Clear or closing cancels the wait. */
static int td_retry(const void *unused) {
    ll.td_timer = 0;
    return 0;
}

/* A completed save, on the UI thread. Wait until the list owns the screen and a press or
 * fling has finished before replacing the widgets. Row zero and the last row are actions. */
void tidal_refresh(void) {
    if (!ll.td_all || ll.td_asking || ll.td_timer ||
        ll.td_revision == __atomic_load_n(&tidal_revision, __ATOMIC_ACQUIRE))
        return;
    widget_t *wm = window_manager(), *view = ll.td_view;
    if (window_manager_get_top_window(wm) != ll.td_page || window_manager_is_animating(wm) ||
        pointer_down() || st.center_timer || P(view, VIEW_ANIMATOR) || library_scanning())
        return;
    int old = (int)deque_size(ll.td_list), id = widget_get_prop_int(view, SEL, -1);
    int top = I(view, SCROLL_Y), pitch = page_h(48);
    unsigned key = id > 0 && id <= old ? listen_key(deque_at(ll.td_list, (unsigned)id - 1)) : 0;
    view = songs_rows(TIDAL_DIR, tr("Tidal Downloads"), 1, 0);
    if (!view) {
        rearm(&ll.td_timer, td_retry, 1000);
        return;
    }
    int n = (int)deque_size(ll.td_list), rows = n ? n + 2 : 1;
    /* Trimming can evict an older download on the same save, leaving the count unchanged. */
    int found = key ? song_find(ll.td_list, key, 0, n) : -1;
    int shift = found < 0 ? 0 : found + 1 - id;
    if (found >= 0) {
        id += shift;
        top += shift * pitch;
    } else if (old && id == old + 1) {
        top += (rows - 1 - id) * pitch;
        id = rows - 1;
    } else if (key)
        id = -1; /* the song itself was evicted */
    top = clamp_step(top, rows * pitch - I(view, W_H), 0);
    if (id >= 0 && id < rows) {
        prop(view, COUNT, rows);
        prop(view, SEL, id);
    }
    scroll_view_set_offset(view, 0, top);
    new_above(view, shift, id * pitch - top);
}

/* Clear All Downloads' confirmation in the list's place, on Cancel;
 * or the list again, on its Clear row. */
static int td_show(const void *unused) {
    ll.td_timer = 0;
    if (!ll.td_page) return 0;
    unsigned n = deque_size(ll.td_list);
    if (!ll.td_asking) {
        widget_t *view = songs_rows(TIDAL_DIR, tr("Tidal Downloads"), 1, 0);
        if ((n = deque_size(ll.td_list))) ringnav_select(view, (int)n + 1, (int)n + 2);
        return 0;
    }
    char note[64];
    ll.td_all = 0; /* its row goes with the list */
    tk_snprintf(note, sizeof note, n == 1 ? tr("%u track") : tr("%u tracks"), n);
    widget_t *view = page_list(ll.td_page, ll.td_page, 0, tr("Remove Downloads?"), 3, 64);
    page_row_detail(view, 0, note, tr("Keeps settings"), 0);
    page_row_detail(view, 1, tr("Cancel"), "", td_clear);
    page_row_detail(view, 2, tr("Remove"), "", td_clear);
    ringnav_select(view, 1, 3);
    return 0;
}
static int td_closed(void *ctx, event_t *event) {
    ll.td_page = 0;
    ll.td_view = 0;
    ll.td_all = 0;
    ll.td_asking = 0;
    stop_timer(&ll.td_timer);
    if (ll.td_list) deque_destroy(ll.td_list);
    ll.td_list = 0;
    return 0;
}
/* Return on the confirmation is its Cancel. */
static int td_keyup(void *ctx, event_t *event) {
    if (!ll.td_asking || I(event, EVENT_KEY) != KEY_RETURN) return page_keyup(ctx, event);
    td_clear((void *)1, event);
    return STOP;
}
static int songs_page(const char *window, const char *dir, const char *title, int tidal,
                      int album) {
    if (ll.td_page || !(ll.td_page = page_open(window, td_closed, tidal ? td_keyup : page_keyup)))
        return 0;
    songs_rows(dir, title, tidal, album);
    return 0;
}
int tidal_downloads(void *ctx, event_t *event) {
    return songs_page("tidal_downloads", TIDAL_DIR, tr("Tidal Downloads"), 1, 0);
}
/* A card app's local row (addon.c): a folder ("/" last) lists its songs; a song plays its folder
 * from it, as Tidal Downloads does. album: the folder is an album's, listed and played in track
 * order. */
int songs_open(const char *path, const char *title, int album) {
    char dir[256];
    unsigned k = strlen(path);
    if (!k || k >= sizeof dir) return 0;
    tk_snprintf(dir, sizeof dir, "%s", path);
    if (dir[k - 1] == '/') {
        if (k > 1) dir[k - 1] = 0;
        return songs_page("app_songs", dir, title, 0, album);
    }
    char *slash = strrchr(dir, '/');
    if (!slash || slash == dir) return 0;
    *slash = 0;
    void *songs = card_songs(dir, album, 0);
    int at = -1;
    for (unsigned i = 0; at < 0 && i < deque_size(songs); i++) {
        const char *p = P(deque_at(songs, i), REC_PATH);
        if (p && !strcmp(p, path)) at = (int)i;
    }
    if (at >= 0)
        play_folder(songs, at, 0xf001); /* playing_page copies the queue at once */
    else
        toast(tr("It isn't on the card any more"));
    deque_destroy(songs);
    return 0;
}

/* Era (docs/internals.md#era): a row per decade with dated music, oldest first, or on its Years
 * tab a row per year, newest first, and a decade's or year's albums by year. An album's year is its
 * tracks' latest, as Coverflow's Year sort; undated albums and the untagged have none. ponytail: no
 * covers, and the album rows have no hold menu; the decade as a scoped Coverflow, if asked for. */
#define ERA_ROWS 128 /* a tab's rows: the oldest decades kept, or the newest years */
/* Albums counted per key (year/10*10 a decade, year a year), each album dated as the albums query
 * dates it. */
#define ERA_COUNT(key, order)                                                                      \
    "select " key ",count(*) from (select " ALBUM_YEAR " year from songtable where " MUSIC_WHERE   \
    " and ifnull(album,'')<>''" ALBUM_GROUP ") where year>0 group by 1 order by 1" order
#define ERA_ALBUMS                                                                                 \
    "select album,ifnull(nullif(albumsonger,''),songer)," ALBUM_YEAR                               \
    " as release_year," ALBUM_TRACK " from songtable "                                             \
    "where " MUSIC_WHERE " and ifnull(album,'')<>''"
/* Only a name with a song dated in the decade can make one of its groups, so era_open and
 * era_shuffle_songs group only those names' songs, as of_names does (coverflow_albums.c). SONG_YEAR
 * holds no '%', so it sits in the format; MUSIC_WHERE's like patterns do, so it stays an argument.
 * ponytail: the names' subquery reads the table once more, so a decade holding most of the library
 * groups nearly every song anyway and takes a little longer than with no filter; skip the filter
 * when the row's count shows the decade holds most of the albums. */
#define ERA_NAMES                                                                                  \
    " and album collate nocase in (select album from songtable where " SONG_YEAR                   \
    " between %d and %d)"
typedef struct {
    char *album, *artist, *path;
    int year;
} era_t;
/* A tab's rows: each decade's or year's first year (at) and its albums (count). */
typedef struct {
    int at[ERA_ROWS], count[ERA_ROWS], n;
} era_rows_t;
static struct {
    widget_t *page, *albums; /* the decades page, a decade's page */
    /* the Decades tab's, oldest first, read at the page's open; the Years tab's, newest first,
     * read at its first open */
    era_rows_t rows[2];
    era_t *v; /* the open decade's albums, oldest first, room for cap */
    unsigned m, cap;
    int tab, from, to; /* the page's tab (0 Decades, 1 Years); the open albums page's years */
} era __attribute__((section(".scratch")));

int era_sql(const char *sql, int (*row)(void *, int, char **, char **), void *ctx) {
    void *db = 0;
    /* Era uses SQLite directly rather than the stock library query wrappers. */
    char *expanded = library_scope_query(sql); /* none: the whole library, as library_query */
    /* Keep a full-library grouping query from competing with the player's song records for RAM. */
    int bad = lib_db_open(&db, "PRAGMA cache_size=64;PRAGMA temp_store=FILE") ||
              sqlite3_exec(db, expanded ? expanded : sql, row, ctx, 0);
    if (db) sqlite3_close(db);
    free(expanded);
    return !bad;
}
/* Home pane's counts: sql's one number, -1 when it can't be had. On coverflow_home.c count_worker's
 * thread, and on the UI thread for library_pages.c's empty_toast: era_sql opens its own connection,
 * and the device's libsqlite3 is THREADSAFE=1. */
int count_row(void *ctx, int n, char **v, char **c) {
    if (n == 1 && v[0]) *(int *)ctx = atoi(v[0]);
    return 0;
}
int library_count(const char *sql) {
    int n = 0;
    return era_sql(sql, count_row, &n) ? n : -1;
}
/* A row of ERA_COUNT's into ctx, an era_rows_t. */
static int era_row(void *ctx, int n, char **v, char **c) {
    era_rows_t *r = ctx;
    if (n == 2 && v[0] && v[1] && r->n < ERA_ROWS)
        r->at[r->n] = atoi(v[0]), r->count[r->n++] = atoi(v[1]);
    return 0;
}
static int era_album_row(void *ctx, int n, char **v, char **c) {
    if (n != 4 || !v[0] || !v[2] || !v[3] || era.m == era.cap) return 0;
    era_t *e = &era.v[era.m];
    e->album = strdup(v[0]), e->artist = strdup(v[1] ? v[1] : ""), e->path = strdup(v[3]);
    e->year = atoi(v[2]);
    if (!e->album || !e->artist || !e->path) {
        free(e->album), free(e->artist), free(e->path);
        return 1;
    }
    ++era.m;
    return 0;
}
static void era_free(void) {
    for (unsigned i = 0; i < era.m; ++i)
        /* NOLINTNEXTLINE(clang-analyzer-core.NullDereference): m <= cap, which is 0 with no v */
        free(era.v[i].album), free(era.v[i].artist), free(era.v[i].path);
    free(era.v);
    era.v = 0, era.m = era.cap = 0;
}
static int era_closed(void *ctx, event_t *event) {
    if (ctx == era.page) era.page = store_tabs(0, 0, 0, 0, 0);
    if (ctx == era.albums) era.albums = 0, era_free();
    return 0;
}
/* A row's name: "60s" to "90s" for the 1900s, every other decade whole ("1820s", "2000s"), in the
 * language's words; a year on Years. */
static const char *era_name(char *buf, unsigned size, int at) {
    if (era.tab)
        tk_snprintf(buf, size, "%d", at);
    else if (at >= 1900 && at < 2000)
        tk_snprintf(buf, size, tr("%02ds"), at % 100);
    else
        tk_snprintf(buf, size, tr("%ds"), at);
    return buf;
}

/* Album i's record: the album name's songs, the one at its path. *songs holds it, the caller's;
 * *n is the query's count, -1 when it failed. */
static int era_by_name(void *name) { return getMusicByAlbum(name); }
static void *era_record(unsigned i, void **songs, int *n) {
    *songs = staged_music(era_by_name, era.v[i].album, n);
    for (unsigned k = 0; k < deque_size(*songs); ++k)
        if (!strcmp(P(deque_at(*songs, k), REC_PATH), era.v[i].path)) return deque_at(*songs, k);
    return 0;
}
/* era_record already has all the name's tracks. Keep the album's in order from that same query.
 * Skip a failed query even if it yielded some rows, and return 0 if every query failed. */
static void *era_songs(void) {
    void *all = song_list();
    unsigned failed = 0;
    /* a query an album: until a scan has made songtable_album, each reads the whole table */
    ringnav_wdt_long();
    for (unsigned i = 0; i < era.m; ++i) {
        int n;
        void *songs, *r = era_record(i, &songs, &n);
        failed += n < 0;
        /* a disc folder is its own row (ALBUM_GROUP), but its album's songs are queued already */
        for (unsigned j = 0; r && j < deque_size(all); ++j)
            if (!album_cmp(deque_at(all, j), r)) r = 0;
        if (r && n >= 0) {
            songs = album_tracks_in_order(songs, r);
            for (unsigned j = 0; j < deque_size(songs); ++j)
                _deque_push_back(all, deque_at(songs, j));
        }
        deque_destroy(songs);
    }
    if (era.m && failed == era.m) return deque_destroy(all), (void *)0;
    return all;
}
/* sql's rows as stock's select * fill makes records of them: 0, or -1 if it failed; none without
 * sql. */
static int era_song_rows(void *sql) {
    return !sql || era_sql(sql, db_song_row_callback, 0) ? 0 : -1;
}
/* Shuffle's songs: the Library's music in the open page's ALBUM_GROUP groups, matched on
 * ALBUM_GROUP's keys, in one query, so only the decade's records are made, not the library's. Its
 * order is about to be shuffled, so era_songs' query per album would only cost time. An empty
 * list without albums (no decade to ask for); 0 if the query failed. */
static void *era_shuffle_songs(void) {
    char sql[2048];
    int n;
    tk_snprintf(sql, sizeof sql,
                "select * from songtable where %s and id in (select s.id from songtable s join "
                "(select album a,ifnull(albumsonger,'') b,case ifnull(albumsonger,'') when '' then "
                "rtrim(fileurl,replace(fileurl,'/','')) end d,%s as y from songtable where %s and "
                "ifnull(album,'')<>''" ERA_NAMES "%s having y between %d and %d) g "
                "on s.album=g.a COLLATE NOCASE and ifnull(s.albumsonger,'')=g.b COLLATE NOCASE and "
                "(g.d is null or rtrim(s.fileurl,replace(s.fileurl,'/',''))=g.d))",
                MUSIC_WHERE, ALBUM_YEAR, MUSIC_WHERE, era.from, era.to, ALBUM_GROUP, era.from,
                era.to);
    void *out = staged(era_song_rows, era.m ? sql : 0, &n);
    if (n < 0) deque_destroy(out), out = 0; /* rows then an error: not the decade's songs */
    return out;
}
/* Play All from the first song with a file as a library queue, as Coverflow's All Albums; Shuffle
 * is Shuffle Songs over them; an album opens its tracks in Coverflow. */
static int era_pick(void *ctx, event_t *event) {
    int i = (int)(long)ctx;
    if (i < 2) {
        void *all = i ? era_shuffle_songs() : era_songs();
        if (!all) {
            toast(tr("Era unavailable")); /* as a decade's albums: not a card that's away */
            return 0;
        }
        unsigned at = first_on_card(all);
        if (at == deque_size(all))
            toast(tr("Storage unavailable"));
        else if (i)
            shuffle_play(all);
        else
            play_folder(all, (int)at, 0xf001);
        deque_destroy(all);
        return 0;
    }
    int n = 0;
    void *songs = 0, *r = (unsigned)(i - 2) < era.m ? era_record((unsigned)(i - 2), &songs, &n) : 0;
    if (n < 0) /* partial rows then an error: not an album to open */
        toast(tr("Era unavailable"));
    else if (!r || !coverflow_goto_album(r))
        toast(tr("Album not found"));
    if ((unsigned)(i - 2) < era.m) deque_destroy(songs);
    return 0;
}
/* The albums of the years from to to, count of them (the row's), on a page titled name. */
static void era_open(int from, int to, int count, const char *name) {
    if (era.albums) return;
    char sql[2048], detail[300];
    tk_snprintf(sql, sizeof sql,
                "%s" ERA_NAMES "%s having release_year between %d and %d order by " ALBUM_DATE
                ",album COLLATE NOCASE",
                ERA_ALBUMS, from, to, ALBUM_GROUP, from, to);
    era.from = from, era.to = to;
    era.v = calloc((unsigned)count + 1, sizeof *era.v);
    era.cap = era.v ? (unsigned)count : 0;
    if (!era.v || !era_sql(sql, era_album_row, 0)) { /* as era_menu: not a decade of no albums */
        era_free();
        toast(tr("Era unavailable"));
        return;
    }
    if (!(era.albums = page_open("era_albums_page", era_closed, page_keyup))) {
        era_free();
        return;
    }
    widget_t *view = long_list(era.albums, name, (int)era.m + 2, 64);
    tk_snprintf(detail, sizeof detail, era.m == 1 ? tr("%u album") : tr("%u albums"), era.m);
    page_row_detail(view, 0, tr("Play All"), detail, era_pick);
    page_row_detail(view, 1, tr("Shuffle"), tr("Every song, shuffled"), era_pick);
    for (unsigned i = 0; i < era.m; ++i) {
        tk_snprintf(detail, sizeof detail, *era.v[i].artist ? "%s \xe2\x80\xa2 %d" : "%s%d",
                    era.v[i].artist, era.v[i].year);
        page_row_detail_into(view, (int)i + 2, era.v[i].album, detail, era_pick);
    }
}
/* The open tab's row ctx: its decade's or year's albums. */
static int era_open_row(void *ctx, event_t *event) {
    char name[48];
    const era_rows_t *r = &era.rows[era.tab];
    int k = (int)(long)ctx, at = r->at[k];
    era_open(at, era.tab ? at : at + 9, r->count[k], era_name(name, sizeof name, at));
    return 0;
}
static const char *const era_tabs[2] = { N_("Decades"), N_("Years") };
static void era_tab(int tab);
/* The open tab's rows under the tabs: a decade's or a year's name, its album count under it. */
static void era_rows(void) {
    const era_rows_t *r = &era.rows[era.tab];
    widget_t *view = page_list(era.page, era.page, 0, tr("Era"), r->n, 64);
    static const int no_badges[2];
    store_tabs_set(store_tabs(era.page, view, era_tabs, 2, era_tab), era.tab, no_badges);
    char name[48], detail[64];
    for (int i = 0; i < r->n; ++i) {
        unsigned count = (unsigned)r->count[i];
        tk_snprintf(detail, sizeof detail, count == 1 ? tr("%u album") : tr("%u albums"), count);
        page_row_detail_into(view, i, era_name(name, sizeof name, r->at[i]), detail, era_open_row);
    }
}
/* 0 Decades, 1 Years: the tab's tap or Previous and Next (app_store.c). The years are read at the
 * Years tab's first open, so Era opens as fast as before. */
static void era_tab(int tab) {
    if (!era.page || tab == era.tab) return;
    if (tab && !era.rows[1].n && !era_sql(ERA_COUNT("year", " desc"), era_row, &era.rows[1])) {
        toast(tr("Era unavailable"));
        return;
    }
    era.tab = tab;
    era_rows();
}
int era_menu(void *ctx, event_t *event) {
    if (era.page) return 0;
    era.rows[0].n = era.rows[1].n = era.tab = 0;
    if (!era_sql(ERA_COUNT("year/10*10", ""), era_row, &era.rows[0])) {
        toast(tr("Era unavailable"));
        return 0;
    }
    if (!era.rows[0].n) {
        toast(tr("No dated albums yet"));
        return 0;
    }
    if (!(era.page = page_open("era_page", era_closed, page_keyup))) return 0;
    era_rows();
    return 0;
}

/* Long Songs shares durations.c's cache and worker with Cover Flow. With Scan Song Durations off,
 * closing the page stops its pass as Cancel does, keeping what was measured; on, the pass goes on
 * and Cover Flow shows what it measures. */
static struct {
    unsigned timer;
    void *songs;
    widget_t *title;
} ls __attribute__((section(".scratch")));

static int by_length(const void *a, const void *b) {
    unsigned x = ((const ranked_song *)a)->score, y = ((const ranked_song *)b)->score;
    return (x < y) - (x > y);
}

/* The page's list: the songs over LONG_SONG_S, longest first, each row's artist and length under
 * its title, a row playing the list from itself as Most Played's. */
static void ls_show(void) {
    void *list = ls.songs;
    unsigned size = deque_size(list), n = 0;
    ranked_song *rank = calloc(size, sizeof *rank);
    for (unsigned i = 0; rank && i < size; i++) {
        int sec = duration_seconds(deque_at(list, i));
        if (sec > LONG_SONG_S) rank[n++] = (ranked_song){ i, (unsigned)sec };
    }
    if (n > 1) qsort(rank, n, sizeof *rank, by_length);
    keep_ranked(list, rank, n, size);
    ls.songs = 0;
    st.rt_list = list;
    widget_t *view = long_list(st.rt_page, tr("Long Songs"), n ? (int)n : 1, 64);
    char name[512], detail[300], t[16];
    for (unsigned i = 0; i < n; i++) {
        void *r = deque_at(list, i);
        const char *artist = P(r, REC_ARTIST);
        toolsTimeItoa(t, (int)rank[i].score);
        tk_snprintf(detail, sizeof detail, artist && *artist ? "%s · %s" : "%s%s",
                    artist && *artist ? artist : "", t);
        page_row_detail(view, (int)i, track_name(name, sizeof name, r), detail, rt_play);
    }
    if (!n) {
        const char *empty =
            size && !rank ? tr("Not enough memory") : tr("No songs over 10 minutes");
        page_row_detail(view, 0, empty, 0, 0);
    }
    free(rank);
}

/* The page gone: what was probed is kept. Its list is ratings.c's slot, whose rows play it
 * (rt_play). */
static int ls_page_closed(void *ctx, event_t *event) {
    rt_closed(ctx, event);
    stop_timer(&ls.timer);
    if (!st.scan_durations) durations_cancel(); /* switch off: the pass is the page's own */
    durations_busy(0, 0); /* harvest if finished; with the switch on a pass goes on */
    if (ls.songs) deque_destroy(ls.songs);
    ls.songs = 0;
    return 0;
}

static int ls_done(const void *unused) {
    ls.timer = 0;
    if (st.rt_page && ls.songs) ls_show();
    return 0;
}

static int ls_cancel(void *ctx, event_t *event) {
    durations_cancel(); /* publish completed jobs when the worker exits */
    return 0;
}

static int ls_poll(const void *unused) {
    int done, total;
    if (!durations_busy(&done, &total)) return ls_done(0);
    char t[128];
    tk_snprintf(t, sizeof t, tr("Measuring songs\xe2\x80\xa6 %d/%d"), done, total);
    page_retitle(st.rt_page, ls.title, t);
    return 8; /* RET_REPEAT */
}

/* Long Songs' row: every song measured first, whatever Scan Song Durations is, unless a whole pass
 * already covered this library or every song already has a length; a pass running is observed,
 * never duplicated. */
int long_songs(void *ctx, event_t *event) {
    if (st.rt_page || !(st.rt_page = page_open("longsongs_page", ls_page_closed, page_keyup)))
        return 0;
    int n;
    ls.songs = staged(songs_unsorted, (void *)1, &n);
    if (durations_start(ls.songs)) {
        page_row_detail(
            page_list(st.rt_page, st.rt_page, &ls.title, tr("Measuring songs\xe2\x80\xa6"), 1, 48),
            0, tr("Cancel"), 0, ls_cancel);
        ls.timer = timer_add(ls_poll, (void *)0, 250);
    } else
        ls_show();
    return 0;
}

/* Library & Folders' Album View (settings.c pod_click): Albums as stock's list or its grid of
 * covers. Stock's switch is on Albums' toolbar, which the themes hide, so a grid chosen on stock
 * firmware had no way back. On an Albums page that is open (under the settings, when Quick
 * Settings opened them over it) the switch's own click runs: it flips album_modetype, saves
 * PLAYSET ALBUMTYPE and rebuilds the table at the other row height from its top. It does nothing
 * without its button (the toolbar's batch-select state), and with no page open there is none to
 * rebuild: the value and the key alone, which Albums' next open builds from. */
int album_view_toggle(void) {
    int was = I(album_modetype, 0);
    widget_t *page = widget_lookup(window_manager(), "album_page", 0);
    if (page) album_covermode(page, (void *)0);
    if (I(album_modetype, 0) != was) return 0;
    if (write_int_config(!was, "PLAYSET", "ALBUMTYPE")) return -1;
    I(album_modetype, 0) = !was;
    return 0;
}

/* Library -> Albums as its last whole load made it (library_pages.c ringnav_localclass), with the
 * library_gen that load read. Stock's album page loads its list again each time it comes back on
 * top (0x4a5cf8): after an album's songs, and after Now Playing, the hold menu or a toast closes
 * over it, grouping the whole library twice and sorting it each time. With songtable unchanged and
 * no scan running, that load would make the same list, so the rows still on show serve again: a row
 * owns its strings, and nothing writes them after the load. Their size, and at an Albums load an
 * FNV-1a hash of every byte of them, pointers included, catch another list written over the shared
 * deque by code that doesn't come through here; the hash is 32 bits, so a list of the same size
 * could match by chance. An album's songs (0xff10) take the shared list, so while an Albums page is
 * open under them the Albums list's deque waits aside for its Return and p_deque_showlist names a
 * new one, nothing copied: as staged_into points tools_pdeq_directory elsewhere, since stock reads
 * that pointer afresh at each use and keeps it nowhere (its 124 loads, docs/internals.md). The
 * deque aside goes when that page closes or another list loads, Playlists' excepted. A load during
 * a scan, or one a failed query touched, is not kept, and a writer's step of library_gen retires
 * any list kept. ponytail: the list aside is held while pages opened over the album's songs are
 * up, as much memory again (internals.md).
 * Genres (0xf006) lends the showlist to a genre's albums (0xff03) and their songs (0xff12)
 * the same way. Its rows depend on Split Genres. */
static struct {
    void *aside;
    widget_t *page; /* the page the deque aside waits for: its EVT_DESTROY frees it */
    unsigned gen, n, hash;
    int cls, order, hires;
} al __attribute__((section(".scratch")));
static int list_order(int cls) {
    return cls == 0xf006 ? pod_value(POD_SPLIT_GENRES) : album_order_state();
}
static unsigned albums_hash(void *list) {
    unsigned h = FNV_SEED;
    for (unsigned i = 0, n = deque_size(list); i < n; ++i)
        h = hash_bytes(h, deque_at(list, i), REC_SIZE);
    return h;
}
static int albums_gone(void *page, event_t *event) {
    if (page != al.page) return 0;
    if (al.aside) deque_destroy(al.aside);
    al.aside = 0, al.page = 0;
    return 0;
}
static int kept_list(int cls) {
    if (cls == 0xf00b) return 0; /* Playlists: stock fills p_deque_playlist, not the showlist */
    void **show = &P(p_deque_showlist, 0);
    int genres = al.cls == 0xf006, detail = cls == (genres ? 0xff03 : 0xff10);
    /* a scan rereads the card's folder markers before its writer moves library_gen */
    int same = al.n && al.gen == library_gen && al.hires == hires_active &&
               al.order == list_order(al.cls) && !library_scanning();
    if (al.aside) { /* the parent list back on show (read below if stale), or gone */
        if (same && (detail || (genres && cls == 0xff12))) return 0;
        if (cls == al.cls)
            deque_destroy(*show), *show = al.aside;
        else
            deque_destroy(al.aside);
        al.aside = 0;
    }
    if (!same || (cls != al.cls && !detail) || deque_size(*show) != al.n ||
        (cls != 0xff10 && albums_hash(*show) != al.hash))
        return 0;
    if (detail) {
        widget_t *page =
            widget_lookup(window_manager(), genres ? "localclass_page" : "album_page", 0);
        if (!page) return 0; /* none to come back to: stock's load frees it */
        if (page != al.page) widget_on(al.page = page, EVT_DESTROY, albums_gone, page);
        al.aside = *show, *show = song_list();
        return 0;
    }
    return (int)al.n;
}
int albums_again(int cls) {
    int n = kept_list(cls);
    /* Genres comes back through ringnav_class_front. An explicit reload reads it afresh. */
    if (!n || cls == 0xf006) return 0;
    /* as stock's load leaves them: the staging deque empty, the page's title its own again */
    deque_clear(P(tools_pdeq_directory, 0));
    music_nagvation_title(albums_by_date ? 0xf009 : hires_active ? 0xf002 : cls);
    return n;
}
/* Kept at gen, the generation it was read from: one a writer ran across never matches again. */
void albums_made(int cls, int whole, unsigned gen) {
    void *list = P(p_deque_showlist, 0);
    al.n = whole && !library_scanning() ? deque_size(list) : 0;
    if (al.n) {
        al.cls = cls, al.gen = gen, al.hash = albums_hash(list), al.order = list_order(cls);
        al.hires = hires_active;
    }
}

/* The next page takes the showlist at init. Stock stops the old page's 500 ms timer only
 * when the slide ends. Leave the cover and playback flags for the new page and keep the
 * old rows intact for Return, even if the table asks for a row between timer ticks. */
extern int stock_album_timer_trampoline(const void *info);
int ringnav_album_timer(const void *info) {
    if (!album_list_class(I(g_class_type, 0))) return 8; /* RET_REPEAT */
    return stock_album_timer_trampoline(info);
}
extern int stock_album_bind_trampoline(void *ctx, unsigned index, widget_t *row);
int ringnav_album_bind(void *ctx, unsigned index, widget_t *row) {
    if (!album_list_class(I(g_class_type, 0))) return 0;
    return stock_album_bind_trampoline(ctx, index, row);
}

/* An artist's separate grid refreshes its covers with widget_foreach. Switching tabs changes
 * classinfo but leaves g_class_type at Songs on first open and Albums after a return. */
extern int stock_artist_timer_trampoline(const void *info);
int ringnav_artist_timer(const void *info) {
    int cls = I(g_class_type, 0);
    if (cls != 0xff07 && cls != CLASS_ARTIST_ALBUMS) return 8;
    return stock_artist_timer_trampoline(info);
}

static int class_list_active(void) {
    return group_list_class(I(g_class_type, 0)) && !(al.cls == 0xf006 && al.aside);
}
extern int stock_class_timer_trampoline(const void *info);
int ringnav_class_timer(const void *info) {
    if (!class_list_active()) return 8;
    return stock_class_timer_trampoline(info);
}
extern int stock_class_row_trampoline(void *ctx, unsigned index, widget_t *row);
int ringnav_class_row(void *ctx, unsigned index, widget_t *row) {
    if (!class_list_active()) return 0;
    if (index >= deque_size(P(p_deque_showlist, 0))) return 0;
    return stock_class_row_trampoline(ctx, index, row);
}

/* Put Genres back before stock compares the classes (0x4b311c). It then refreshes the live
 * table in place, keeping its scroll and selection instead of rebuilding it after the slide. */
extern int stock_class_front_trampoline(widget_t *win, event_t *event);
int ringnav_class_front(widget_t *win, event_t *event) {
    if (al.cls == 0xf006 && al.aside && al.page == win && kept_list(0xf006))
        I(g_class_type, 0) = 0xf006;
    return stock_class_front_trampoline(win, event);
}

/* Search's rows as its last query left them (ringnav_search_foreground below). A tab's
 * builder destroys the tab's rows, runs stock's search_load_results for the tab and the box's text,
 * and makes a row for each record of p_deque_searchshowlist: a widget tree a record, about half of
 * what a search costs, the query and the name sort the rest. Stock's foreground handler runs the
 * builder each time the dialog comes back on top: after an album's or artist's page or Now Playing,
 * when a toast closes over it, and when the keyboard closes inside a confirm, whose own build
 * follows, so every search is built twice. With the tab, the text, Artists' source and songtable
 * unchanged and no scan running, the query would leave the same list and the builder the same rows,
 * so they stay. The list's size and albums_hash's hash catch another list in the deque, and the
 * tab's row count rows that are not this list's (a new dialog has none): a row's click reads its
 * record from the list by the row's number. With no text there is nothing to ask for: stock's
 * like '%%' is every song, which that handler builds when a window closes over an empty box (the
 * keyword toast does). Rows that are still their query's are then left, as stock's own tab click
 * leaves them, but as no text's rows: a text that comes back without a query (Tidal's search shares
 * the buffer) builds. Rows that are no longer their query's go with their list, since nothing can
 * be asked in their place. A query during a scan, or one a failed read touched, is not noted, and a
 * writer's step of library_gen retires the note. */
static struct {
    int type, made;
    unsigned artists, gen, n, hash;
    char text[256]; /* g_historical_record's size */
} sr __attribute__((section(".scratch")));
static void search_made(int type, int whole, unsigned gen) {
    void *list = P(p_deque_searchshowlist, 0);
    const char *text = (const char *)g_historical_record;
    unsigned len = strlen(text);
    sr.made = whole && !library_scanning() && len < sizeof sr.text && (unsigned)(type - 0xff15) < 4;
    if (!sr.made) return;
    sr.type = type, sr.artists = (unsigned)I(artist_type, 0), sr.gen = gen;
    sr.n = deque_size(list), sr.hash = albums_hash(list);
    memcpy(sr.text, text, len + 1);
}
/* by type, 0xff15 on: Songs, Albums, Artists, Genres */
static const char *const search_views[] = { "scroll_view_track", "scroll_view_album",
                                            "scroll_view_artist", "scroll_view_genre" };
/* The noted query's tab view in the dialog win while its rows are still that query's list, a row a
 * record in order; else 0. */
static widget_t *noted_rows(widget_t *win) {
    void *list = P(p_deque_searchshowlist, 0);
    widget_t *view = 0;
    return sr.made && sr.artists == (unsigned)I(artist_type, 0) && sr.gen == library_gen &&
                   !library_scanning() && deque_size(list) == sr.n &&
                   albums_hash(list) == sr.hash &&
                   (view = widget_lookup(win, search_views[sr.type - 0xff15], 1)) &&
                   (unsigned)widget_count_children(view) == sr.n
               ? view
               : 0;
}
/* The queue menu's Search row (queue_menu.c qm_hold): the noted query's type, 0xff15 Songs to
 * 0xff18 Genres, when view, the tab on show, holds its rows still, row i the list's record i as
 * the row's click reads it; else 0. */
int search_rows(widget_t *win, widget_t *view) {
    return view && view == noted_rows(win) ? sr.type : 0;
}
/* Whether the dialog win's rows are still what a new query would list: 0 no, 1 the Songs tab's,
 * 2 another tab's or no text to ask for */
static int search_kept(widget_t *win) {
    void *list = P(p_deque_searchshowlist, 0);
    const char *text = (const char *)g_historical_record;
    widget_t *view = noted_rows(win);
    if (*text && (!view || strcmp(sr.text, text))) return 0;
    if (!view) { /* no text to ask for, and rows that are no longer their query's: they go */
        for (unsigned i = 0; i < 4; ++i)
            if ((view = widget_lookup(win, search_views[i], 1)) && widget_count_children(view))
                widget_destroy_children(view);
        deque_clear(list);
        albumcoverinfo_init(list); /* as stock's builder leaves the cover list for no results */
        return 2;
    }
    if (!*text) *sr.text = 0;
    /* The art of the Songs and Albums rows comes through one cover list for whichever page is on
     * show: stock's builder sets it up for the search list (albumcoverinfo_init) and asks for the
     * first rows' covers, and a page opened over Search has since set it up for its own rows. As
     * the builder, for the rows on show: 78 px a row, stock's own division at its scroll end
     * (search_scroll_on_scroll_end, 0x49e62c). */
    if (sr.n && sr.type <= 0xff16) {
        int y = widget_get_prop_int(view, "yoffset", 0), first = y > 0 ? y / 78 : 0;
        albumcoverinfo_init(list);
        if (first < get_albumcover_listsize()) {
            if (sr.type == 0xff15)
                local_songercover_task(first, 9);
            else
                local_albumsmallcover_task(first, 9);
        }
    }
    return sr.type == 0xff15 ? 1 : 2;
}

/* Search's hooks. A tab's query (stock's search_load_results, 0x49caa4) is noted with what it was
 * asked and left. The dialog's foreground handler (search_dialog_on_foreground, 0x49faa4) builds
 * the tab on show again each time the dialog comes back on top; while that would list the same
 * records the rows stay (search_kept), and stock's two steps after a build run as they do: the
 * playing song's row marked, on the Songs tab alone as in stock, and the dialog's refresh timer,
 * which its background handler stops, started again. Stock's confirm (search_run_query, 0x49fde8,
 * the keyboard's OK) closes the keyboard and then builds the tab and marks the playing row; the
 * close brings the dialog to the foreground first, so that handler built the same tab a moment
 * earlier. While the confirm runs the build and the mark are left to it; the timer is started
 * here, which the confirm itself never does. */
extern int stock_search_query_trampoline(int type),
    stock_search_foreground_trampoline(widget_t *win, event_t *event),
    stock_search_confirm_trampoline(void *ctx, event_t *event);
static int search_confirming __attribute__((section(".scratch")));
int ringnav_search_confirm(void *ctx, event_t *event) {
    search_confirming = 1;
    int result = stock_search_confirm_trampoline(ctx, event);
    search_confirming = 0;
    return result;
}
int ringnav_search_query(int type) {
    /* Artists asks by artist_type, the queue menu's class_query by g_artist_type: one setting, as
     * ringnav_localclass keeps it */
    I(g_artist_type, 0) = I(artist_type, 0) == 1;
    unsigned gen = library_gen, failed = library_failed;
    int n = stock_search_query_trampoline(type);
    search_made(type, failed == library_failed, gen);
    return n;
}
int ringnav_search_foreground(widget_t *win, event_t *event) {
    int kept = search_confirming ? 2 : search_kept(win);
    if (!kept) return stock_search_foreground_trampoline(win, event);
    if (kept == 1) search_track_highlight_playing(win);
    search_timer_start(win);
    return 0;
}

/* 中文版：补全封面与歌词的两个入口（onlinematch.c 的 library_fill_* 调用）：stock 的专辑（每张
 * 带表演者与一首歌的路径）和一张专辑的曲目。都在 UI 线程跑（只有它能碰 stock 的记录），worker
 * 只处理交给它的副本。 */
static int (*fill_take)(void *, const char *, const char *, const char *);
static void *fill_take_ctx;
static int fill_take_row(void *unused, int n, char **v, char **c) {
    (void)unused, (void)c;
    /* ERA_ALBUMS asks album, artist, year and the art track: the path is the last column, whatever
     * the query's shape, and a row without one is skipped. */
    if (n < 4 || !v[0] || !v[1] || !v[n - 1] || !fill_take) return 0;
    return fill_take(fill_take_ctx, v[0], v[1], v[n - 1]);
}
int ringnav_fill_albums(int (*row)(void *, const char *, const char *, const char *), void *ctx) {
    /* One row per album: ERA_ALBUMS alone carries no ALBUM_GROUP, so SQLite answers the whole
     * table as one aggregate row (album 1, every song's min path). The fill needs the groups
     * the Era pages group by — album, album artist, or the folder when that is empty. */
    static const char *const per_album = ERA_ALBUMS ALBUM_GROUP;
    fill_take = row, fill_take_ctx = ctx;
    int ok = era_sql(per_album, fill_take_row, 0);
    fill_take = 0, fill_take_ctx = 0;
    return ok;
}
void *ringnav_album_tracks(const char *album, int *n) {
    return staged_music(era_by_name, (void *)album, n);
}
/* 第三段：没有专辑标签的散歌（stock 归到 Unknown Album，那个目录没有封面可取），每首一行。
 * CUE 分段与有声书、播客、M4B 都跳过（MUSIC_WHERE）。 */
static int (*fill_song_take)(void *, const char *, const char *, const char *);
static void *fill_song_ctx;
static int fill_song_row(void *unused, int n, char **v, char **c) {
    (void)unused, (void)c;
    if (n != 3 || !v[2] || !*v[2] || !fill_song_take) return 0;
    return fill_song_take(fill_song_ctx, v[0] ? v[0] : "", v[1] ? v[1] : "", v[2]);
}
int ringnav_fill_songs(int (*row)(void *, const char *, const char *, const char *), void *ctx) {
    fill_song_take = row, fill_song_ctx = ctx;
    int ok = era_sql("select name,songer,fileurl from songtable where " MUSIC_WHERE
                     " and ifnull(album,'')='' and ifnull(time,0)=0 and ifnull(time_end,0)=0",
                     fill_song_row, 0);
    fill_song_take = 0, fill_song_ctx = 0;
    return ok;
}
