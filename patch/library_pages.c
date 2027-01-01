/* The Library's pages: album art keys, an artist's pages, the lists' loads, and the folders. */
#include "navigation.h"

static struct {
    int empty_kind; /* the empty Library list empty_toast names and closes */
    widget_t *art_cf_win;
    void *art_cf_list;     /* the artist page given its Coverflow, the albums pending */
    void *art_cf_guests;   /* and the songs that credit the artist besides, or 0 */
    void *art_cf_favs;     /* the artist's own songs in My Fav, or 0 */
    widget_t *art_cf_veil; /* the artist page unseen until they show, and its anim_hint */
    char art_cf_hint[64];
    unsigned art_cf_timer;
    void *album; /* what an Albums row or Go to album opened (album_open), a one-record deque */
} lp __attribute__((section(".scratch")));

/* An Albums row (load_album_detaillist) or Go to album opens its name's songs, 0xff10 with
 * classinfo +0xd the name and +0x10d the artist: r is kept, a copy, to keep its album alone. */
void album_open(void *r) {
    if (lp.album) deque_destroy(lp.album);
    lp.album = 0;
    if (!r || I(r, REC_ID) < 0) return;
    lp.album = song_list();
    _deque_push_back(lp.album, r);
}
int ringnav_album_detail(int cls, void *r) {
    album_open(cls == CLASS_ALBUMS ? r : 0);
    albumskip_browsed(cls, P(p_deque_showlist, 0), r);
    return stock_detail_trampoline(cls, r);
}
/* The opened album, when the classinfo 0xff10 loads is still its name and artist. */
static void *album_opened(void) {
    const char *info = (const char *)g_local_classinfo_save;
    void *a = lp.album ? deque_at(lp.album, 0) : 0;
    const char *name = a ? P(a, REC_ALBUM) : 0, *artist = a ? P(a, REC_ARTIST) : 0;
    int same = name && artist && !info[9] && !strcasecmp(info + 0xd, name);
    return same && !strcmp(info + 0x10d, artist) ? a : 0;
}

/***************************************************************************************************
 * Album art keys and artist pages
 **************************************************************************************************/

/* Stock's album art cache, /mnt/mmc/.sldp/<md5 of the name>0.jpg (1.jpg big), keys by name, so
 * split Albums rows of a name shared a cover: theirs adds the album artist, else the album's
 * folder. A name of one album keeps its key and cached art. buf holds 256 bytes, as stock's. */
static int twin(void *o, void *r) {
    const char *x = P(o, REC_ALBUM), *y = P(r, REC_ALBUM);
    return x && !strcasecmp(x, y) && album_cmp(o, r);
}
static const char *art_key(char *buf, void *list, unsigned i) {
    void *r = deque_at(list, i);
    const char *name = P(r, REC_ALBUM), *aa = P(r, REC_ALBUM_ARTIST), *path = P(r, REC_PATH);
    if (!name || !(I(r, REC_TWIN) == -1 || (i && twin(deque_at(list, i - 1), r)) ||
                   (i + 1 < deque_size(list) && twin(deque_at(list, i + 1), r))))
        return name;
    if (aa && *aa)
        snprintf(buf, 256, "%s\x1f%s", name, aa);
    else
        snprintf(buf, 256, "%s\x1f%.*s", name, path ? (int)album_dir(path, 1) : 0,
                 path ? path : "");
    return buf;
}
/* An Albums list's rows of a name with more than one album marked, for album_sort.c: art_key finds
 * them next to each other in stock's order alone. */
void art_twins(void *list) {
    char buf[256];
    for (unsigned i = 0; i < deque_size(list); ++i)
        if (art_key(buf, list, i) == buf) I(deque_at(list, i), REC_TWIN) = -1;
}
/* The Albums row renderer's snprintf(buf, 0x100, "%s", album) (0x4a542c), a2 the row. */
int ringnav_art_name(char *buf, unsigned size, unsigned row, const char *album) {
    char key[256];
    void *list = P(p_deque_showlist, 0);
    return snprintf(buf, size, "%s", row < deque_size(list) ? art_key(key, list, row) : album);
}
/* A list's albumcoverinfo_init: the art thread hashes each cover task's copy of its row's name
 * (+4, read under aclist_mutex): key renames a row's, or returns 0 to keep it. */
static int rename_covers(void *list, const char *(*key)(char *, void *, unsigned)) {
    int result = albumcoverinfo_init(list);
    void *covers = P(pdeq_albumcoverlist, 0);
    char buf[256], *s;
    const char *k;
    pthread_mutex_lock((void *)aclist_mutex);
    for (unsigned i = 0; i < deque_size(list) && i < deque_size(covers); ++i) {
        void *r = deque_at(covers, i);
        char **name = (char **)((char *)r + 4);
        if ((k = key(buf, list, i)) && (s = strdup(k))) {
            if (strcmp(*name, s)) ((unsigned char *)r)[0] = ((unsigned char *)r)[1] = 0;
            free(*name), *name = s;
        }
    }
    pthread_mutex_unlock((void *)aclist_mutex);
    return result;
}
static const char *split_key(char *buf, void *list, unsigned i) {
    return art_key(buf, list, i) == buf ? buf : 0;
}
/* Whether the cover list already holds list's tasks as rename_covers would name them: a task a
 * row, its name the row's key, else its album. A ready flag says its name's cache file is made,
 * and a key is one album's (art_key), so such a list's flags hold for list. */
static int covers_hold(void *list, const char *(*key)(char *, void *, unsigned)) {
    void *covers = P(pdeq_albumcoverlist, 0);
    unsigned n = deque_size(list);
    char buf[256];
    pthread_mutex_lock((void *)aclist_mutex);
    int same = covers && n && deque_size(covers) == n;
    for (unsigned i = 0; same && i < n; ++i) {
        const char *k = key(buf, list, i) ?: P(deque_at(list, i), REC_ALBUM);
        const char *name = P(deque_at(covers, i), 4);
        same = k && name ? !strcmp(k, name) : k == name;
    }
    pthread_mutex_unlock((void *)aclist_mutex);
    return same;
}
/* Albums (0x4a5cf8) and an artist's grid both call albumcoverinfo_init on Return. Keep the
 * ready flags for the same keys in the same order so the covers show at once. A scan or
 * Refresh Cover Flow (which empties .sldp) steps library_gen and forces a rebuild.
 * ponytail: a cover file removed otherwise (over USB, with no scan) stays marked, its row on the
 * placeholder until another page's list replaces the cover tasks; a stat per row would see it. */
static unsigned covers_gen __attribute__((section(".scratch")));
static int album_covers(void *list, const char *(*key)(char *, void *, unsigned)) {
    if (covers_gen == library_gen && covers_hold(list, key)) return 0;
    covers_gen = library_gen;
    return rename_covers(list, key);
}
int ringnav_albumcovers(void *list) { return album_covers(list, split_key); }

/* A job can finish after navigation rebuilt the list: its row number now belongs to another
 * album. Compare the key copied by the worker before setting either cover-ready flag. */
void ringnav_cover_done(int row, int big, const char *key) {
    pthread_mutex_lock((void *)aclist_mutex);
    void *covers = P(pdeq_albumcoverlist, 0);
    if ((unsigned)row < deque_size(covers) && (big == 0 || big == 1)) {
        void *r = deque_at(covers, (unsigned)row);
        const char *name = P(r, 4);
        if (name && key && !strcmp(name, key)) ((unsigned char *)r)[big] = 1;
    }
    pthread_mutex_unlock((void *)aclist_mutex);
}

extern int coverflow_artist(void *albums, void *guests, void *favs, unsigned artist);
extern void coverflow_by_year(void *albums);
extern void *coverflow_artist_songs(int (*query)(void *), const char *name, void **guests);
static const char *artist_name(void) {
    return g_local_classinfo_save[0xa] ? (const char *)0
                                       : (const char *)g_local_classinfo_save + 0x10d;
}
static int artist_songs(void *unused) {
    return (I(artist_type, 0) == 1 ? getMusicByAlbumArtist : getMusicBySonger)(artist_name());
}
/* Split artwork keys use every album of the tab's names, other artists' too; the layout uses only
 * this artist's albums. Cover Flow's two cards take their songs from the same read. */
static void *artist_albums(void *all, int cards) {
    int n;
    void *songs = cards ? coverflow_artist_songs(artist_songs, artist_name(), &lp.art_cf_guests)
                        : staged_music(artist_songs, 0, &n),
         *out = coverflow_artist_albums(all, songs);
    /* Each album row carries just one track's path. Match hearts against every song. */
    if (cards && deque_size(out)) lp.art_cf_favs = favourites_of(songs);
    deque_destroy(songs);
    return out;
}
/* Link the grid rows for each album in mine's order, with one last chain for misses. Prepending
 * from the end preserves stock's order within each chain. A link is a row index plus one. */
static void artist_order(void *list, void *mine) {
    unsigned n = deque_size(list), m = deque_size(mine);
    if (n < 2 || !m) return;
    unsigned *next = calloc(n + m + 1, sizeof *next);
    if (!next) return;
    unsigned *first = next + n, last = m;
    int ordered = 1;
    struct album_ref *names = artist_names(mine);
    for (unsigned i = n; i--;) {
        int j = artist_album(mine, names, deque_at(list, i));
        unsigned k = j < 0 ? m : (unsigned)j;
        if (k > last) ordered = 0;
        last = k;
        next[i] = first[k];
        first[k] = i + 1;
    }
    free(names);
    if (!ordered) {
        /* Each link is free for the row's destination as soon as we follow it. */
        unsigned at = 0;
        for (unsigned k = 0; k <= m; ++k)
            for (unsigned j = first[k]; j;) {
                unsigned i = j - 1;
                j = next[i];
                next[i] = ++at;
            }
        songs_order(list, next, n);
    }
    free(next);
}
static int artist_cf_gone(void *win, event_t *event) {
    if (win == lp.art_cf_win) lp.art_cf_win = (void *)0;
    if (win == lp.art_cf_veil) lp.art_cf_veil = (void *)0;
    return 0;
}
/* The page Coverflow is about to cover (an artist's, or Playlists from playlists.c) opens unseen
 * and without its slide, so the list cuts straight to the covers, as Home's Coverflow card does;
 * once they are up it is shown again under them, its slide back for its own Return. */
void cf_veil(widget_t *win, int on) {
    if (on) {
        tk_snprintf(lp.art_cf_hint, sizeof lp.art_cf_hint, "%s",
                    widget_get_prop_str(win, "anim_hint", ""));
        widget_set_prop_str(win, "anim_hint", "");
    } else
        widget_set_prop_str(win, "anim_hint", lp.art_cf_hint);
    widget_set_opacity(win, on ? 0 : 0xff);
}
static int artist_cf_open(const void *unused) {
    widget_t *top = window_manager_get_top_window(window_manager());
    void *all = lp.art_cf_list, *guests = lp.art_cf_guests, *favs = lp.art_cf_favs;
    widget_t *veiled = lp.art_cf_veil;
    lp.art_cf_timer = 0;
    lp.art_cf_list = lp.art_cf_veil = lp.art_cf_guests = lp.art_cf_favs = (void *)0;
    /* This timer runs after the artist load. Keep its fallback album queries in Hi-Res too,
     * and remember a separate cover for the artist's shorter list. */
    int saved = library_music;
    if (hires_active) library_music = 1;
    if (veiled && top == veiled &&
        coverflow_artist(all, guests, favs, artist_id(artist_name()) ^ (unsigned)hires_active))
        lp.art_cf_win = top;
    else {
        deque_destroy(all);
        if (favs) deque_destroy(favs);
    }
    library_music = saved;
    if (guests) deque_destroy(guests);
    if (veiled) cf_veil(veiled, 0);
    return 0;
}
/* Artist albums: Grid gives the artist page its stock toolbar back, for its multi-select
 * (s_img_mulsel), which iPod hides on the local pages; the tabs move down under it. A toolbar
 * already showing (a reload) is left alone. */
static void artist_bar(void) {
    widget_t *top = window_manager_get_top_window(window_manager()),
             *nav = top ? widget_lookup(top, "view_navbar", 0) : 0,
             *tab = top ? widget_lookup(top, "tab_control", 0) : 0,
             *pages = tab ? widget_lookup(tab, "pages_artistinfo", 0) : 0, *album;
    char h[12], y[12];
    pod_settings();
    if (st.artist_cf || !nav || !pages || widget_get_visible(nav) ||
        tk_strcmp(widget_get_prop_str(top, "name", ""), "artistinfo_page"))
        return;
    int height = I(tab, W_H) - I(nav, W_H), inner = height - I(pages, W_Y);
    widget_set_visible(nav, 1, 0);
    widget_set_enable(nav, 1);
    widget_move_resize(tab, I(tab, W_X), I(nav, W_H), I(tab, W_W), height);
    tk_snprintf(y, sizeof y, "%d", I(pages, W_Y));
    tk_snprintf(h, sizeof h, "%d", inner);
    widget_set_self_layout_params(pages, "0", y, "100%", h);
    if ((album = widget_lookup(pages, "list_view_album", 1))) /* its height is fixed, not 100% */
        widget_move_resize(album, I(album, W_X), I(album, W_Y), I(album, W_W), inner);
    widget_layout(tab);
}
static int artist_list(int tab) {
    int n = stock_artist_trampoline(tab);
    void *list = P(p_deque_showlist, 0), *all;
    /* An artist with no name: its title (the navbar's, the bar's) is the language's "Unknown
     * Artist", as Songs' rows say, not glibc's "(null)" */
    if (!strcmp((const char *)ARTIST_TITLE, "(null)"))
        getFormatString("player_unknown", (char *)ARTIST_TITLE, 0x200);
    artist_bar();
    for (unsigned i = 0; i < st.art_n; ++i) free(st.art_keys[i]);
    free(st.art_keys);
    free(st.art_ids);
    st.art_keys = 0, st.art_ids = 0, st.art_n = 0;
    if (tab != 1 || n <= 0 || !(st.art_keys = calloc((unsigned)n, sizeof(char *)))) return n;
    st.art_ids = calloc((unsigned)n, sizeof *st.art_ids);
    st.art_n = (unsigned)n;
    all = song_list();
    coverflow_split(list, all, 1);
    /* Artist albums: Coverflow: the albums go to Coverflow once the page is up, once per page,
     * so coming back from it shows the stock grid; the covers' Also Appears On… card's songs come
     * from the same read. */
    pod_settings();
    widget_t *top = window_manager_get_top_window(window_manager());
    int hand = st.artist_cf && !lp.art_cf_list && top && top != lp.art_cf_win &&
               !tk_strcmp(widget_get_prop_str(top, "name", ""), "artistinfo_page");
    /* The artist's albums by year (Playback settings' Year order) or A-Z, the grid's rows in
     * theirs. */
    void *mine = artist_albums(all, hand && st.artist_cf == 1);
    coverflow_by_year(mine);
    artist_order(list, mine);
    struct album_ref *names = artist_names(all);
    for (unsigned i = 0; i < st.art_n && i < deque_size(list); ++i) {
        void *r = deque_at(list, i);
        int j = artist_album(all, names, r);
        const char *k;
        char buf[256];
        if (j >= 0 && (k = split_key(buf, all, (unsigned)j))) st.art_keys[i] = strdup(k);
        if (j >= 0 && st.art_ids) st.art_ids[i] = album_id(deque_at(all, (unsigned)j));
    }
    free(names);
    if (hand) {
        lp.art_cf_list = mine, mine = 0;
        lp.art_cf_veil = top;
        cf_veil(top, 1);
        widget_on(top, EVT_DESTROY, artist_cf_gone, top);
        rearm(&lp.art_cf_timer, artist_cf_open, 0);
    }
    if (mine) deque_destroy(mine);
    deque_destroy(all);
    tag_split_rows(list, REC_ARTIST, artist_name(), 1); /* last: the covers match the tags */
    return n;
}
int ringnav_artist_list(int tab) {
    int saved = library_music;
    library_music = 1;
    int n = artist_list(tab);
    library_music = saved;
    return n;
}
static const char *artist_key(char *buf, void *list, unsigned i) {
    return st.art_keys && list == P(p_deque_showlist, 0) && st.art_n == deque_size(list) &&
                   i < st.art_n
               ? st.art_keys[i]
               : 0;
}
/* The artist page's albums renderer's snprintf of the name (0x4adcbc), a2 the row. */
int ringnav_artist_art_name(char *buf, unsigned size, unsigned row, const char *album) {
    const char *k = artist_key(0, P(p_deque_showlist, 0), row);
    return snprintf(buf, size, "%s", k ? k : album);
}
/* The artist page's albumcoverinfo_init calls. */
int ringnav_artist_covers(void *list) {
    return st.art_keys ? album_covers(list, artist_key) : albumcoverinfo_init(list);
}
/* Stock creates each tile with a placeholder. Apply the ready covers before the first paint,
 * as the artist page's timer would on the next cover notification. */
extern int stock_artist_grid_trampoline(widget_t *win);
int ringnav_artist_grid(widget_t *win) {
    int result = stock_artist_grid_trampoline(win);
    if (!result) artist_refresh_covers(win);
    return result;
}
/* The album page's big cover, snprintf of classinfo +0xd (0x4a927c): its Albums row's cover task
 * name, as the thread hashed it, when that is this album's key. */
int ringnav_art_header(char *buf, unsigned size, const char *fmt, const char *album) {
    void *covers = P(pdeq_albumcoverlist, 0);
    unsigned i = (unsigned)I(ALBUMINFO_ROW, 0), n = strlen(album);
    const char *key = covers && i < deque_size(covers) ? P(deque_at(covers, i), 4) : 0;
    return snprintf(buf, size, fmt,
                    key && !strncasecmp(key, album, n) && key[n] == 0x1f ? key : album);
}

/***************************************************************************************************
 * Library lists
 **************************************************************************************************/

/* An empty Library list (Albums, Artists, Composers, Genres): once stock marks its page opened
 * (the "stage" property the window manager sets after the open animation), the page is closed
 * again and the toast says so over the list it came from. Stock opened a black page, and an empty
 * Albums grid's Return then did nothing until a restart (Hold Return: Home, back_to_home, still
 * left it); the cause was not found in the window manager's close path, so the page goes before a
 * Return can reach it, with the forced close that path uses (its toast: "Update Library first" when
 * the library holds no song at all, else the class's "No …"). The page is its class's
 * (g_class_type), on top, whichever of the two list pages shows it, polled every EMPTY_POLL_MS
 * until it opens or stops being on top. */
static int empty_toast(const void *unused) {
    static const char *const none[] = { N_("No albums"), N_("No artists"), N_("No composers"),
                                        N_("No genres") };
    widget_t *wm = window_manager(), *top = window_manager_get_top_window(wm);
    const char *name = top ? widget_get_prop_str(top, "name", "") : "";
    int mine = (!tk_strcmp(name, "album_page") || !tk_strcmp(name, "localclass_page")) &&
               I(g_class_type, 0) == CLASS_ALBUMS + lp.empty_kind;
    if (mine && widget_get_prop_int(top, "stage", 0) != WINDOW_STAGE_OPENED) {
        timer_add(empty_toast, (void *)0, EMPTY_POLL_MS);
        return 0;
    }
    if (mine) window_manager_close_window_force(wm, top);
    /* Albums and Artists leave out audiobooks and podcasts, so only a library with no song of any
     * kind (never scanned, or its table not there: -1) is told to update; one probe row, whatever
     * the library's size.
     * ponytail: a failed read (-1) counts as no songs, so a database busy under a scan says Update
     * Library first; era_sql returning sqlite's code would tell busy from no table. */
    toast(library_count("select 1 from songtable limit 1") > 0 ? tr(none[lp.empty_kind])
                                                               : tr("Update Library first"));
    return 0;
}

/* Library Artists rows have no head picture, so the name gets its width (compact_row_layout skips
 * hidden siblings). Composers and Genres share the rows, which are rebound, so they show theirs
 * again, and Classic's one-line rows show none. */
int ringnav_class_icon(widget_t *row, int i) {
    int artists = I(g_class_type, 0) == 0xf004;
    int shown = !artists && geom(G_TEXT_ART); /* no class icon on a one-line row */
    widget_set_visible(widget_lookup(row, "img_icon", 1), shown, 0);
    return shown ? class_icon(row, i) : 0;
}

/* load_localclass_list: stock fills p_deque_showlist and returns its size (Playlists and Baidu:
 * their own deque's). getAllAlbum,
 * getAllArtist (and its album-artist twin), getAllComposer and getAllGenre end with an Unknown row
 * (id -1) whenever the library has songs; it goes when the query its press runs finds none. Stock
 * clears the staging deque before returning, and so does this. Stock never sets g_artist_type,
 * which picks the album-artist queries for Artists and an artist's albums, so those lists always
 * went by the Artist tag; it follows artist_type, the setting the artist page itself uses.
 * getAllAlbum groups by name alone: Albums is split as Coverflow is (album artist, else folder),
 * and the name's songs an album row opens (0xff10) keep only that album (album_open). An empty
 * list toasts what it lacks. */
/* list_get_img_pic: a song row's format badge (img_flac, img_mp3, ...) by its extension. "null" is
 * stock's no badge, which hides it, as an iPod's rows carry none. */
int ringnav_badge(const char *path, char *out, int size) {
    tk_snprintf(out, (unsigned)size, "null");
    return 0;
}
/* A deque's songs by path and CUE start (listen_key), open addressing at most half full: slot j + 1
 * for record j, so a key's first record in deque order is met first. calloc'd, 0 if that fails. */
unsigned *rec_index(void *songs, unsigned *mask) {
    unsigned n = deque_size(songs), size = 2, *slot;
    while (size < 2 * n) size <<= 1;
    *mask = size - 1;
    if (!(slot = calloc(size, sizeof *slot))) return 0;
    for (unsigned j = 0; j < n; ++j) {
        void *s = deque_at(songs, j);
        if (!P(s, REC_PATH)) continue;
        unsigned h = listen_key(s);
        while (slot[h & *mask]) ++h;
        slot[h & *mask] = j + 1;
    }
    return slot;
}
/* The first of rec_index's songs with r's path and CUE start, else 0. */
void *rec_find(void *songs, const unsigned *slot, unsigned mask, void *r) {
    const char *path = P(r, REC_PATH);
    for (unsigned h = path ? listen_key(r) : 0; path && slot[h & mask]; ++h) {
        void *s = deque_at(songs, slot[h & mask] - 1);
        if (!strcmp(P(s, REC_PATH), path) && I(s, REC_CUE_START) == I(r, REC_CUE_START)) return s;
    }
    return 0;
}
/* My Fav's, Frequent's and Recent's rows are stock's copies of the songs as added or played, some
 * with an empty title though the library has the tag (a song played from Folder): an empty one
 * takes the library's, by path, so it reads as every other list's instead of falling back to its
 * file name and track number. Only the untitled rows' songs are read (songs_by_path).
 * ponytail: still a table scan (O(library)) per list load when any row is untitled; keep the titles
 * across loads if that shows. */
static int untitled(void *r) {
    const char *title = P(r, REC_TITLE);
    return I(r, REC_TYPE) == 8 && !(title && *title) && P(r, REC_PATH);
}
static void fav_titles(void *list, int n) {
    const char **paths = 0;
    unsigned k = 0, mask = 0, *slot = 0;
    for (int i = 0; i < n; ++i) {
        void *r = deque_at(list, (unsigned)i);
        if (!untitled(r)) continue;
        if (!paths && !(paths = calloc((unsigned)(n - i), sizeof *paths))) return;
        paths[k++] = P(r, REC_PATH);
    }
    if (!k) return;
    void *songs = songs_by_path(paths, k);
    free(paths);
    if (songs) slot = rec_index(songs, &mask);
    for (int i = 0; slot && i < n; ++i) {
        void *r = deque_at(list, (unsigned)i), *s;
        char **title = (char **)((char *)r + REC_TITLE), *t;
        if (!untitled(r) || !(s = rec_find(songs, slot, mask, r))) continue;
        const char *lib = P(s, REC_TITLE);
        if (lib && *lib && (t = strdup(lib))) free(*title), *title = t;
    }
    free(slot);
    if (songs) deque_destroy(songs);
}
/* Playlists keep hidden music. The stored history and favourites views follow Discovery. */
static int playlist_row(void *r) { return I(r, REC_TYPE) != 8 || !spoken(P(r, REC_PATH)); }
static int stored_row(void *r) {
    return I(r, REC_TYPE) != 8 || !library_scope_hidden(P(r, REC_PATH));
}
int music_records(void *list, int discovery) {
    return (int)songs_keep(list, deque_size(list), discovery ? stored_row : playlist_row);
}
static const char *genre_name(void) {
    return g_local_classinfo_save[0xc] ? (const char *)0
                                       : (const char *)g_local_classinfo_save + 0x30d;
}
/* V1.39 load_localclass_list: each top-level list through My Fav runs its query, sets its
 * title and copies the staging deque to the showlist (0x517190). Fill the showlist directly. */
static int class_rows(void *arg) {
    switch (*(int *)arg) {
    case 0xf001:
        return getAllMusic(I(g_sort_flag, 0));
    case 0xf002:
        return getAllHr();
    case 0xf004:
        return I(g_artist_type, 0) ? GetAllAlbumArtist() : getAllArtist();
    case 0xf005:
        return getAllComposer();
    case 0xf006:
        return getAllGenre();
    case 0xff03:
        return getAlbumByGenre(genre_name());
    case 0xf007:
        return getAllRecentRecord();
    case 0xf008:
        return getAllOftenRecord();
    case 0xf009:
        return getAllRecentAddRecord();
    case 0xf00a:
        return getAllFav();
    default:
        return 0;
    }
}
static int class_load(int cls) {
    void *list = P(p_deque_showlist, 0), *dir = P(tools_pdeq_directory, 0);
    deque_clear(list);
    if (cls == CLASS_ALBUMS) {
        deque_clear(dir);
        getAllAlbum(); /* 0x517208: stock's sorted names, including its Unknown row */
        if (deque_size(dir)) coverflow_split(dir, list, 0);
    } else
        staged_into(list, class_rows, &cls);
    deque_clear(dir); /* as stock leaves it */
    /* Stock writes the genre name for its songs class alone. */
    music_nagvation_title(cls == 0xff03 ? 0xff09 : hires_active ? 0xf002 : cls);
    return (int)deque_size(list);
}

int ringnav_localclass(int cls) {
    I(g_artist_type, 0) = I(artist_type, 0) == 1;
    int n = albums_again(cls); /* library_lists.c: Albums or Genres as last loaded */
    if (n) return n;
    unsigned gen = library_gen, failed = library_failed;
    int saved = library_music, stored = cls == 0xf00a || cls == 0xf008 || cls == 0xf007;
    library_music = 1;
    /* load_album_list saves the genre as 0xff03, but V1.39's dispatch at 0x5170c4
     * copies an empty staging deque for that class without running its query. */
    n = (cls >= 0xf001 && cls <= 0xf00a) || cls == 0xff03 ? class_load(cls)
                                                          : stock_localclass_trampoline(cls);
    void *list = P(p_deque_showlist, 0), *dir = P(tools_pdeq_directory, 0), *a = album_opened();
    if (n > 0 && cls == 0xff20) n = music_records(list, 0);
    /* These stored lists bypass songtable too. Keep Discovery out of their displayed copies,
     * without removing favourites/history or changing explicit playlist and folder queues. */
    if (n > 0 && stored) {
        n = music_records(list, 1);
        fav_titles(list, n);
    }
    if (n > 0 && cls == 0xff10 && a) album_only(list, a, 0), n = (int)deque_size(list);
    if (n > 0 && (cls == 0xf004 || cls == 0xf006)) n = tag_split_list(cls, list); /* tag_split.c */
    if (n > 0 && cls == 0xff01) tag_split_rows(list, REC_ARTIST, artist_name(), 1); /* albums */
    if (n > 0 && cls == 0xff03) tag_split_rows(list, REC_GENRE, genre_name(), 0);
    /* an untagged song's row reads its file name without the extension (track_name). Bounded by
     * list's own size: Playlists (0xf00b) counts p_deque_playlist's rows, Baidu's (0xff26) its own.
     */
    for (int i = 0, k = (int)deque_size(list); i < n && i < k; ++i) {
        void *r = deque_at(list, (unsigned)i);
        char buf[512], **title = (char **)((char *)r + REC_TITLE), *t;
        if (I(r, REC_TYPE) != 8 || (*title && **title) ||
            !(t = strdup(track_name(buf, sizeof buf, r) ?: "")))
            continue;
        free(*title), *title = t;
    }
    if (cls < CLASS_ALBUMS || cls > 0xf006) {
        library_music = saved;
        return n;
    }
    if (n > 0 && I(deque_at(list, (unsigned)n - 1), REC_ID) == -1) {
        library_first = 1; /* a song is enough: its query stops at the first (library_query) */
        class_query((unsigned)cls, deque_at(list, (unsigned)n - 1));
        library_first = 0;
        int empty = !deque_size(dir);
        deque_clear(dir);
        if (empty) deque_pop_back(list), n--;
    }
    /* A CD copy's year or play count must not decide the order of the Hi-Res albums. */
    library_music = hires_active ? 1 : saved;
    if (cls == CLASS_ALBUMS && albums_by_date) music_nagvation_title(0xf009);
    if (cls == CLASS_ALBUMS) album_sort(list, n);
    library_music = saved;
    if (cls == CLASS_ALBUMS || cls == 0xf006)
        albums_made(cls, n > 0 && failed == library_failed, gen);
    if (n <= 0) { /* say so, not a black page; once the page that loads it is up */
        lp.empty_kind = cls - CLASS_ALBUMS;
        timer_add(empty_toast, (void *)0, 0);
    }
    return n;
}

/* 1 + the MEDIA folder s names (up to its end or a '/'), 0 for none. MEDIA is letters only. */
static int media_kind(const char *s) {
    for (int k = 0; k < AUDIOBOOKS; k++) {
        unsigned n = strlen(MEDIA[k]);
        if (!strncasecmp(s, MEDIA[k], n) && (!s[n] || s[n] == '/')) return k + 1;
    }
    return 0;
}

/* A track in the card's Podcasts folder: Previous and Next skip within it. Shared (peq.h). */
int podcast(const char *path) {
    return path && tk_str_start_with(path, "/mnt/mmc/") && media_kind(path + 9) == PODCASTS;
}

/* A track in Podcasts or Audiobooks: always resumed, never counted or scrobbled. Shared (peq.h). */
int spoken(const char *path) {
    const char *ext = path ? strrchr(path, '.') : 0;
    return (ext && !strcasecmp(ext, ".m4b")) ||
           (path && tk_str_start_with(path, "/mnt/mmc/") && media_kind(path + 9));
}

/* The chapter containing the saved file second, its index among list's songs (*at) and the
 * seconds into it (*off). A filtered list may have only the chapters before and after it. */
void *book_place(void *list, void *r, int *at, int *off) {
    if (!list || !r || !(I(r, REC_CUE_START) || I(r, REC_CUE_END)) || !spoken(P(r, REC_PATH)))
        return 0;
    const char *path = P(r, REC_PATH);
    int place = spot_at(fnv(FNV_SEED, (const unsigned char *)path)), j = 0;
    void *best = 0;
    for (unsigned i = 0, n = deque_size(list); place && i < n; i++) {
        void *t = deque_at(list, i);
        if (I(t, REC_TYPE) != 8) continue;
        int start = I(t, REC_CUE_START), end = I(t, REC_CUE_END);
        if ((start || end) && start <= place && (!end || place < end) &&
            (!best || start > I(best, REC_CUE_START)) && P(t, REC_PATH) &&
            !strcmp(P(t, REC_PATH), path))
            best = t, *at = j;
        j++;
    }
    if (best) *off = place - I(best, REC_CUE_START);
    return best;
}

/* The card's folder for kind into path (sizeof st.media_root, which a MEDIA name always fits); 0
 * when there is none. */
int media_find(int kind, char *path) {
    void *dir = opendir("/mnt/mmc");
    int found = 0;
    for (struct dirent *e; dir && !found && (e = readdir(dir));)
        if ((e->d_type == 4 || !e->d_type) && media_kind(e->d_name) == kind)
            found = tk_snprintf(path, sizeof st.media_root, "/mnt/mmc/%s", e->d_name) > 0;
    if (dir) closedir(dir);
    return found;
}

/* A Local Music row's, or Home's Shortcut's (Podcasts, Audiobooks): the folder found again, as the
 * card may have changed since; without it, a toast. */
int media_click(void *ctx, event_t *event) {
    int kind = (int)(long)ctx;
    char root[sizeof st.media_root], t[128];
    if (!media_find(kind, root)) {
        /* NOLINTNEXTLINE(clang-analyzer-security.ArrayBound): every caller's kind is a MEDIA's */
        tk_snprintf(t, sizeof t, tr("No %s folder on the card"), MEDIA[kind - 1]);
        toast(t);
    } else {
        memcpy(st.media_root, root, sizeof root);
        st.media_open = 1;
        navigator_to("folder_page");
    }
    return 0;
}

/* Go to Folder: a card song's folder into path (sizeof st.go_folder) and its g_folder_layer, as
 * folder_enter counts (the card 2), so stock Back climbs to the card; 0 when off the card, too
 * long, holding a name stock's enter never builds ("", "." or "..") or no longer a directory. */
int song_folder(void *r, char *path) {
    const char *p = P(r, REC_PATH);
    unsigned info[36], layer = 2;
    if (!p || strlen(p) <= 9 || memcmp(p, "/mnt/mmc/", 9)) return 0;
    unsigned n = (unsigned)(strrchr(p, '/') - p);
    if (n >= sizeof st.go_folder) return 0;
    memcpy(path, p, n);
    path[n] = 0;
    for (unsigned i = 8, j; i < n; i = j) { /* path[i] is the '/' before a name */
        for (j = i + 1; j < n && path[j] != '/'; ++j) {}
        unsigned len = j - i - 1;
        if (!len || (path[i + 1] == '.' && (len == 1 || (len == 2 && path[i + 2] == '.'))) ||
            ++layer > 255) /* g_folder_layer is a byte */
            return 0;
    }
    return !__xstat(3, path, info) && (info[5] & 0170000) == 0040000 ? (int)layer : 0;
}

/* folder_page_init lists the storage roots at g_folder_layer 1, a root's folders at 2 and deeper
 * folders at 3 on (folder_enter). A media root becomes a layer-3 folder, so stock's reload, title
 * (its name, folder_reinit_navbarname) and entering all treat it as one. Each open starts a fresh
 * visit (folder_reset_variable): folder_back pops the enter history kept for each layer and leaves
 * an M3U before stepping up, and a visit left without Back (Home, playing) keeps both. */
int ringnav_folder(widget_t *win, void *ctx) {
    int result = stock_folder_trampoline(win, ctx), layer = 3;
    char root[265];
    const char *path = st.media_root;
    if (!st.media_open || !win) {
        int card = win && !access("/tmp/mmc_add", 0);
        st.media_root[0] = 0;
        /* No drive and a card (stock's check_tfstatus): the card is the only root, so open it. */
        if (card && !g_otg_status) memcpy(st.media_root, "/mnt/mmc", 9), layer = 2;
        /* Folder Root: an ordinary folder below the card, so Back walks up to it, then as above. */
        if (card && root_dir(root)) path = root, layer = 3;
        /* Go to Folder, checked as it was picked (song_folder) */
        if (card && st.go_layer) path = st.go_folder, layer = st.go_layer;
    }
    if (path[0]) {
        folder_reset_variable();
        memcpy((char *)g_folder_path, path, strlen(path) + 1);
        g_folder_layer = (unsigned char)layer;
        folder_reload_data();
        folder_reinit_navbarname();
        folder_refresh(win);
    }
    st.media_open = st.go_layer = 0;
    return result;
}

/* folder_load_top: stock lists SD and OTG whatever is plugged in, and OTG alone opens a full
 * page saying there is none; without a drive (g_otg_status) the card is the only root. */
void ringnav_folder_top(void) {
    stock_folder_top_trampoline();
    void *roots = P(p_deque_showlist, 0);
    if (!g_otg_status && deque_size(roots) == 2) deque_pop_back(roots);
}

/* A folder level's list, stock's table on the open page, pushes in as a page_list level does. */
static void folder_push(int dir) {
    if (!motion_theme()->motion[MOTION_INPLACE].ms) return;
    widget_t *table =
        widget_lookup(window_manager_get_top_window(window_manager()), "tableview_folder", 1);
    if (table) page_push(widget_get_child(table, 0), dir);
}

/* Back at a shortcut or bypassed SD root (media_root, each its own layer) leaves the page (stock's
 * layer 0). */
int ringnav_folder_back(void *yoffset, void *index) {
    if (st.media_root[0] && !tk_strcmp((const char *)g_folder_path, st.media_root)) {
        g_folder_layer = 1;
        st.media_root[0] = 0;
    }
    int layer = g_folder_layer, result = stock_folder_back_trampoline(yoffset, index);
    if (g_folder_layer < layer && g_folder_layer) folder_push(-1);
    return result;
}

/* folder_page's row click (stock's, 0x535f14): a row that enters a folder pushes its list in. */
int ringnav_folder_click(void *ctx, event_t *event) {
    int layer = g_folder_layer, result = stock_folder_click_trampoline(ctx, event);
    if (g_folder_layer > layer) folder_push(1);
    return result;
}
