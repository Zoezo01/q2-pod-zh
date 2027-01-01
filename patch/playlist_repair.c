/* Repair Playlist: a playlist's song whose file is gone is pointed at the same song in the library,
 * the file on the card. Its row keeps its id, so its place, and its cd_num; the copied columns are
 * the ones stock's Add to Playlist stores, taken from the library's row. Nothing is deleted or
 * moved, and a row with no twin stays as it is. The matching follows M1+ Music's Clean Up Playlist
 * (docs/modules/playlists.md), not its code: tags match without case, and a song the library holds
 * several times is repaired only when one of them has its file name. A wrong song is worse than a
 * missing one, so what says less asks for more: a title alone must be the library's only song of it
 * and its file name must agree, and a row with no title takes an untagged song of its file name, or
 * a tagged one whose folder has the row's folder's name too. Track numbers, where both have one,
 * must agree.
 *
 * The pass is on a worker, as playlist_art's: the playlist's rows are read a page at a time (no
 * lock held between pages), each marked missing by access() as Cover Flow's Missing is, then
 * songtable is read once, a page at a time, and each of its rows is looked up by hash: no lookup
 * per song, and no index on the title. A matching library row is checked with access() after its
 * page is read, so no file is touched while a statement holds the database. The rows are written in
 * one transaction on the worker's own connection, which waits out stock's writers (busy timeout),
 * each while it still holds its song, and it counts what the database reports changed.
 * ponytail: the keys are 64-bit hashes of the strings, not the strings: a collision could pair two
 * songs at about 2^-38 for a 47,000 song library and a 999 song playlist. ponytail: the rows of the
 * playlist are held whole (about 110 bytes each, the paths only until they are marked) for the
 * duplicate check and the write. ponytail: no length is compared: a playlist row has none (its time
 * and time_end are a CUE track's start and end), and the durations cache is by path.
 *
 * My Fav (stock's myfav, the favourites: its rows a playlist's columns) is repaired the same way,
 * by itself and silently, once each Update Library or folder scan ends (RP_FAV). ponytail: its
 * write lock can make a heart's My Fav write in those moments fail, as Repair Playlist's can; a
 * card app's favdir isn't told of the new path, and 1-4 hearts and play counts, kept by the path's
 * hash, stay with the old one. */
#include "navigation.h"
#include "card_paths.h"
#include "playlist_art.h"

#define RP_CARD "/mnt/mmc/"
#define RP_PAGE 512
#define RP_PRIME 0x100000001b3ull
#define RP_FAV (-1) /* rp.cd: My Fav's rows (myfav), not a playlist's */
/* the playlist's (cd_num) rows, or for RP_FAV all of My Fav's */
#define RP_PLAYLIST_SQL                                                                            \
    "select id,fileurl,name,album,songer,time,time_end,track from %s where id>%u and "             \
    "(%d<0 or cd_num=%d) order by id limit %d"
#define RP_LIBRARY_SQL                                                                             \
    "select id,fileurl,name,album,songer,time,time_end,track from songtable where id>%u order by " \
    "id limit %d"
/* every column stock's Add to Playlist stores, as the songtable row has them; not id, nor cd_num
 * (the playlist) */
#define RP_COLS                                                                                    \
    "filename,fileurl,album,songer,style,name,composer,albumsonger,year,track,time,time_end,"      \
    "time_create,Initial,bitdepth,samprate"

typedef struct {
    char *text; /* the path, until the playlist's rows are marked */
    unsigned long long path, key, name, dir, first_path, same_path;
    int id, start, end, track, bare, missing, total, same, first, same_id, next;
} rp_row_t;

typedef struct {
    unsigned long long key;
    int head; /* 1 + the first row of the chain with this key; 0 free */
} rp_slot_t;

typedef struct {
    unsigned long long key, name, dir, path;
    int id, start, end, track, tagged, by_name; /* by_name: key is the file name's, not the tags' */
    char *text; /* the library row's path, checked with access() once its page is read */
} rp_hit_t;

static struct {
    rp_row_t *rows;
    rp_slot_t *slots;
    rp_hit_t *hits;
    unsigned mask;
    int cap, n, missing, repaired, cd, failed;
    int nhits, caphits, page_rows, page_last, last, same; /* last: the last row held's id */
    int cancel, done; /* atomic: the UI sets cancel, the worker sets done */
    /* the UI's */
    unsigned gen; /* library_gen as the repair starts */
    int running;
    unsigned timer;
    unsigned long thread;   /* as the workers' own handles */
    widget_t *owner, *page; /* page: the Playlists list the title is on, 0 once it is gone */
    int fav_due; /* atomic: a scan ended (its thread), so My Fav is repaired once it is over */
} rp __attribute__((section(".scratch")));

static const char *rp_table(void) { return rp.cd == RP_FAV ? "myfav" : "playlist"; }
/* the row ids before the songs': a playlist's songs have ids above 100, My Fav's rows are all songs
 */
static unsigned rp_floor(void) { return rp.cd == RP_FAV ? 0 : 100; }

/* Also once the library is updated, or a song deleted: the scan drops and refills songtable, so the
 * ids already read would name other songs. library_gen moves before such a write. */
static int rp_cancelled(void) {
    return __atomic_load_n(&rp.cancel, __ATOMIC_ACQUIRE) || rp.gen != library_gen;
}

/* ASCII case folded, as SQLite's NOCASE does. */
static unsigned long long rp_byte(unsigned long long h, unsigned c) {
    if (c >= 'A' && c <= 'Z') c += 'a' - 'A';
    return (h ^ c) * RP_PRIME;
}
/* s's first n bytes and a field end, so "ab" + "c" is not "a" + "bc". */
static unsigned long long rp_textn(unsigned long long h, const char *s, unsigned n) {
    for (; n--; ++s) h = rp_byte(h, (unsigned char)*s);
    return rp_byte(h, 0x1f);
}
static unsigned long long rp_text(unsigned long long h, const char *s) {
    return rp_textn(h, s, s ? (unsigned)strlen(s) : 0);
}
static const char *rp_leaf(const char *path) {
    const char *s = strrchr(path, '/');
    return s ? s + 1 : path;
}
/* The file name less its ending, which an untagged song's row is listed by and so was added with.
 */
static unsigned rp_stem(const char *path) {
    const char *leaf = rp_leaf(path), *dot = strrchr(leaf, '.');
    return dot ? (unsigned)(dot - leaf) : (unsigned)strlen(leaf);
}
/* A tag a match can use: stock's Unknown is none, as an empty or missing one is. */
static int rp_tag(const char *s) { return s && *s && strcasecmp(s, "Unknown"); }
static int rp_bare(const char *artist, const char *album) {
    return !rp_tag(artist) && !rp_tag(album);
}
/* The song has a title: not its file name's, unless an artist or an album says it is tagged. */
static int rp_tagged(const char *path, const char *title, const char *artist, const char *album) {
    if (!rp_tag(title)) return 0;
    return !rp_bare(artist, album) ||
           rp_text(FNV64_SEED, title) != rp_textn(FNV64_SEED, rp_leaf(path), rp_stem(path));
}
/* Its tags, the file name less its ending standing for a missing title: as Songs lists it. */
static unsigned long long rp_tag_key(const char *path, const char *title, const char *artist,
                                     const char *album) {
    unsigned long long h = rp_byte(FNV64_SEED, 'T');
    h = rp_tag(title) ? rp_text(h, title) : rp_textn(h, rp_leaf(path), rp_stem(path));
    return rp_text(rp_text(h, rp_tag(artist) ? artist : 0), rp_tag(album) ? album : 0);
}
/* Its folder's name. */
static unsigned long long rp_dir(const char *path) {
    unsigned end = (unsigned)(rp_leaf(path) - path), at;
    end -= end > 0;
    for (at = end; at && path[at - 1] != '/';) --at;
    return rp_textn(FNV64_SEED, path + at, end - at);
}
static unsigned long long rp_name_key(const char *path) {
    return rp_text(rp_byte(FNV64_SEED, 'N'), rp_leaf(path));
}

/* A playlist row: its path (the text kept for the check), its key, and its CUE start and end. */
static int rp_play_row(void *ctx, int n, char **v, char **c) {
    if (rp_cancelled()) return 1;
    ++rp.page_rows;
    rp.page_last = v[0] ? atoi(v[0]) : rp.page_last;
    if (n < 8 || !v[1] || !*v[1] || rp.n == rp.cap) return 0;
    rp_row_t *r = rp.rows + rp.n;
    r->text = strdup(v[1]);
    if (!r->text) return 1; /* out of memory: the read fails, and nothing is written */
    ++rp.n;
    rp.last = r->id = atoi(v[0]);
    r->start = v[5] ? atoi(v[5]) : 0;
    r->end = v[6] ? atoi(v[6]) : 0;
    r->track = v[7] ? atoi(v[7]) : 0;
    r->path = rp_text(FNV64_SEED, v[1]);
    r->name = rp_name_key(v[1]);
    r->dir = rp_dir(v[1]);
    int tagged = rp_tagged(v[1], v[2], v[4], v[3]);
    r->bare = tagged && rp_bare(v[4], v[3]);
    r->key = tagged ? rp_tag_key(v[1], v[2], v[4], v[3]) : r->name;
    return 0;
}

static int rp_find(unsigned long long key) {
    for (unsigned i = key & rp.mask;; i = (i + 1) & rp.mask) {
        if (!rp.slots[i].head) return -1;
        if (rp.slots[i].key == key) return rp.slots[i].head - 1;
    }
}
static void rp_insert(int row) {
    unsigned long long key = rp.rows[row].key;
    unsigned i = key & rp.mask;
    while (rp.slots[i].head && rp.slots[i].key != key) i = (i + 1) & rp.mask;
    rp.rows[row].next = rp.slots[i].head ? rp.slots[i].head - 1 : -1;
    rp.slots[i].key = key;
    rp.slots[i].head = row + 1;
}
/* The missing rows, hashed by key: at most half the table full. */
static int rp_index(void) {
    unsigned size = 2;
    while (size < 2u * (unsigned)rp.missing) size <<= 1;
    rp.slots = calloc(size, sizeof *rp.slots);
    if (!rp.slots) return 0;
    rp.mask = size - 1;
    for (int i = 0; i < rp.n; ++i)
        if (rp.rows[i].missing) rp_insert(i);
    return 1;
}

static int rp_pages(void *db, int library, int (*row)(void *, int, char **, char **));
/* The playlist's rows, read whole, and the ones whose file is gone marked. 0 when the read fails.
 */
static int rp_read(void *db) {
    char sql[160];
    int n = -1;
    tk_snprintf(sql, sizeof sql, "select count(*) from %s where id>%u and (%d<0 or cd_num=%d)",
                rp_table(), rp_floor(), rp.cd, rp.cd);
    if (sqlite3_exec(db, sql, count_row, &n, 0) || n < 0) return 0;
    rp.cap = n;
    rp.rows = calloc(n ? (unsigned)n : 1, sizeof *rp.rows);
    if (!rp.rows) return 0;
    if (!rp_pages(db, 0, rp_play_row) || rp_cancelled()) return 0;
    for (int i = 0; i < rp.n; ++i) {
        if (rp_cancelled()) return 0;
        rp_row_t *r = rp.rows + i;
        if (!strncmp(r->text, RP_CARD, sizeof RP_CARD - 1)) {
            int present = card_present(r->text);
            if (present < 0) return 0;
            r->missing = !present;
        }
        free(r->text), r->text = 0;
        rp.missing += r->missing;
    }
    return rp_index();
}

/* A library row whose key some missing row has: queued for its file's check, once a key, so a page
 * queues twice its rows at most however many missing rows share a file name. */
static int rp_queue(const rp_hit_t *hit, const char *text) {
    if (rp.nhits == rp.caphits) {
        int cap = rp.caphits ? rp.caphits * 2 : 64;
        rp_hit_t *h = realloc(rp.hits, (unsigned)cap * sizeof *h);
        if (!h) return 0;
        rp.hits = h, rp.caphits = cap;
    }
    rp_hit_t *h = rp.hits + rp.nhits;
    *h = *hit;
    h->text = strdup(text);
    if (!h->text) return 0;
    ++rp.nhits;
    return 1;
}
/* A library row on the card counts for each missing row it matches: the first as the match, the
 * first with its file name as the one that name picks. */
static void rp_match(const rp_hit_t *h) {
    for (int i = rp_find(h->key); i >= 0; i = rp.rows[i].next) {
        rp_row_t *m = rp.rows + i;
        int same = m->name == h->name;
        if (m->start != h->start || m->end != h->end) continue;
        if (m->track > 0 && h->track > 0 && m->track != h->track) continue;
        /* by its tags an untagged song needs the file name too; by that, a tagged one the folder's
         */
        if (h->by_name ? h->tagged && m->dir != h->dir : !h->tagged && !same) continue;
        if (m->total++ == 0) m->first = h->id, m->first_path = h->path;
        if (same && m->same++ == 0) m->same_id = h->id, m->same_path = h->path;
    }
}
static int rp_flush(void) {
    for (int k = 0; k < rp.nhits; ++k) {
        rp_hit_t *h = rp.hits + k;
        int present = card_present(h->text);
        if (present < 0) return 0; /* skipping it could make another match look unique */
        if (present) rp_match(h);
        free(h->text), h->text = 0;
    }
    rp.nhits = 0;
    return 1;
}

static int rp_library_row(void *ctx, int n, char **v, char **c) {
    if (rp_cancelled()) return 1;
    ++rp.page_rows;
    rp.page_last = v[0] ? atoi(v[0]) : rp.page_last;
    if (n < 8 || !v[1] || strncmp(v[1], RP_CARD, sizeof RP_CARD - 1)) return 0;
    rp_hit_t h = { 0 };
    h.id = atoi(v[0]);
    h.start = v[5] ? atoi(v[5]) : 0, h.end = v[6] ? atoi(v[6]) : 0;
    h.track = v[7] ? atoi(v[7]) : 0;
    h.tagged = rp_tagged(v[1], v[2], v[4], v[3]);
    h.name = rp_name_key(v[1]), h.dir = rp_dir(v[1]), h.path = rp_text(FNV64_SEED, v[1]);
    /* by its tags for the tagged missing rows, and by its file name for the untagged ones; an empty
     * name matches no row */
    h.key = rp_tag_key(v[1], v[2], v[4], v[3]);
    if (rp_find(h.key) >= 0 && !rp_queue(&h, v[1])) return 1;
    h.key = h.name, h.by_name = 1;
    return *rp_leaf(v[1]) && rp_find(h.key) >= 0 && !rp_queue(&h, v[1]);
}

/* sql's rows through row, a page of RP_PAGE rows a statement from the last id read on: the
 * playlist's (rp.cd) or every library row's. A library page's matches are checked after its
 * statement. 0 when a statement fails, or the read is stopped. */
static int rp_pages(void *db, int library, int (*row)(void *, int, char **, char **)) {
    unsigned last = library ? 0 : rp_floor();
    char sql[200];
    for (;;) {
        if (rp_cancelled()) return 0;
        if (library)
            tk_snprintf(sql, sizeof sql, RP_LIBRARY_SQL, last, RP_PAGE);
        else
            tk_snprintf(sql, sizeof sql, RP_PLAYLIST_SQL, rp_table(), last, rp.cd, rp.cd, RP_PAGE);
        rp.page_rows = 0;
        if (sqlite3_exec(db, sql, row, 0, 0)) return 0;
        if (library && !rp_flush()) return 0;
        if (rp.page_rows < RP_PAGE) return 1;
        last = (unsigned)rp.page_last;
    }
}

/* Whether the row m was read from still holds its song: a reorder (ple_move) swaps rows' ids. */
static int rp_is(void *ctx, int n, char **v, char **c) {
    const rp_row_t *m = ctx;
    rp.same = n > 2 && v[0] && rp_text(FNV64_SEED, v[0]) == m->path &&
              (v[1] ? atoi(v[1]) : 0) == m->start && (v[2] ? atoi(v[2]) : 0) == m->end;
    return 0;
}
/* m's playlist row (of cd) takes song's columns, as stock's Add to Playlist writes them. 1 when
 * one row changed: a row or a song gone, or moved, since the read changes none, nor does one whose
 * song was added to the playlist since (a row past the last one held). ponytail: a song added and
 * moved up among those rows meanwhile is not seen, as the move gives it an id below that; a look at
 * every row would read the playlists once a repaired song, the write lock held. -1 on an error. */
static int rp_update(void *db, int cd, rp_row_t *m, int song) {
    char sql[1024];
    int changed = 0;
    const char *table = rp_table();
    tk_snprintf(sql, sizeof sql,
                "select fileurl,time,time_end from %s where id=%d and (%d<0 or cd_num=%d)", table,
                m->id, cd, cd);
    rp.same = 0;
    if (sqlite3_exec(db, sql, rp_is, m, 0)) return -1;
    if (!rp.same) return 0;
    tk_snprintf(
        sql, sizeof sql,
        "update %s set (%s)=(select %s from songtable where id=%d) where id=%d and (%d<0 or "
        "cd_num=%d) and exists(select 1 from songtable where id=%d) and not exists(select 1 "
        "from %s n join songtable s on s.id=%d where n.id>%d and (%d<0 or n.cd_num=%d) and "
        "n.fileurl=s.fileurl collate nocase and ifnull(n.time,0)=%d and "
        "ifnull(n.time_end,0)=%d)",
        table, RP_COLS, RP_COLS, song, m->id, cd, cd, song, table, song, rp.last, cd, cd, m->start,
        m->end);
    if (sqlite3_exec(db, sql, 0, 0, 0)) return -1;
    sqlite3_exec(db, "select changes()", count_row, &changed, 0);
    return changed == 1;
}

/* Another row already holds this path and CUE track: repointing this one would make a second copy.
 */
static int rp_held(int self, unsigned long long path, const rp_row_t *m) {
    for (int j = 0; j < rp.n; ++j)
        if (j != self && rp.rows[j].path == path && rp.rows[j].start == m->start &&
            rp.rows[j].end == m->end)
            return 1;
    return 0;
}

/* Each missing row with one match, or with several of which exactly one has its file name, is
 * pointed at it; several with the same name are left, and so is a title alone (bare) unless its one
 * match has the file name. One transaction, so no reorder comes between
 * a row's look and its write, and one that waits (500 ms) waits for one commit: one a row took the
 * lock back at once and left it no moment. A stop keeps what was done; an error keeps nothing. 0
 * when nothing was saved. */
static int rp_fix(void *db) {
    int bad = 0;
    if (sqlite3_exec(db, "begin immediate", 0, 0, 0)) return 0;
    for (int i = 0; i < rp.n && !bad && !rp_cancelled(); ++i) {
        rp_row_t *m = rp.rows + i;
        if (!m->missing) continue;
        int one = m->total == 1 && (m->same || !m->bare);
        int song = one ? m->first : m->total > 1 && m->same == 1 && !m->bare ? m->same_id : 0;
        unsigned long long path = one ? m->first_path : m->same_path;
        if (!song || rp_held(i, path, m)) continue;
        int got = rp_update(db, rp.cd, m, song);
        bad = got < 0;
        if (got <= 0) continue;
        m->path = path;
        ++rp.repaired;
    }
    if (!bad && !sqlite3_exec(db, "commit", 0, 0, 0)) {
        if (rp.repaired && rp.cd != RP_FAV) playlist_art_changed();
        return 1;
    }
    sqlite3_exec(db, "rollback", 0, 0, 0);
    return rp.repaired = 0;
}

static void rp_free(void) {
    for (int i = 0; i < rp.n; ++i) free(rp.rows[i].text);
    for (int k = 0; k < rp.nhits; ++k) free(rp.hits[k].text);
    free(rp.rows), free(rp.slots), free(rp.hits);
    rp.rows = 0, rp.slots = 0, rp.hits = 0, rp.nhits = rp.caphits = rp.n = 0;
}

static void *rp_worker(void *unused) {
    thread_lower(0); /* below the player and the UI, as the art worker's */
    void *db = 0;
    int ok = !lib_db_open(&db, "PRAGMA busy_timeout=500"), saved = 1;
    if (ok) ok = rp_read(db);
    if (ok && rp.missing) ok = rp_pages(db, 1, rp_library_row);
    if (ok && rp.missing) saved = rp_fix(db);
    if (db) sqlite3_close(db);
    rp.failed = !saved || (!ok && !rp_cancelled()); /* a read a library write stops is no failure */
    rp_free();
    __atomic_store_n(&rp.done, 1, __ATOMIC_RELEASE);
    return 0;
}

/* The page's Missing count and repairs, or the failure, in one toast. */
static void rp_say(void) {
    if (rp.failed) {
        toast(tr("Could not save playlist"));
        return;
    }
    if (!rp.missing) {
        toast(tr("No missing songs"));
        return;
    }
    int still = rp.missing - rp.repaired;
    char mended[96] = "", left[96] = "", line[200];
    if (rp.repaired)
        tk_snprintf(mended, sizeof mended,
                    rp.repaired == 1 ? tr("%u song repaired") : tr("%u songs repaired"),
                    rp.repaired);
    if (still)
        tk_snprintf(left, sizeof left,
                    still == 1 ? tr("%u song still missing") : tr("%u songs still missing"), still);
    utf8_mend(mended), utf8_mend(left); /* a longer translation, cut */
    tk_snprintf(line, sizeof line, *mended && *left ? "%s, %s" : "%s%s", mended, left);
    toast(line);
}

static int rp_poll(const void *unused) {
    if (!__atomic_load_n(&rp.done, __ATOMIC_ACQUIRE)) return 8; /* RET_REPEAT */
    rp.timer = 0;
    pthread_join(rp.thread, 0);
    rp.running = 0, rp.owner = 0;
    if (rp.page) pl_title(rp.page, 0);
    rp.page = 0;
    if (rp.repaired && rp.cd == RP_FAV)
        ratings_copy_due(); /* the card's copy names the files again */
    else if (rp.repaired)
        playlist_art_refresh(); /* the 2x2s and the covers name their files again */
    /* not My Fav's, nor once the page closed, nor when the library's write stopped it before it
     * saved any; a failed save is said */
    if (rp.cd != RP_FAV && !__atomic_load_n(&rp.cancel, __ATOMIC_ACQUIRE) &&
        (rp.failed || rp.repaired || !rp_cancelled()))
        rp_say();
    return 0; /* RET_REMOVE */
}

/* The page the repair runs over closed (Return, or the covers shut): the worker stops at its next
 * row, and what it wrote stands. */
static int rp_gone(void *owner, event_t *event) {
    if (owner == rp.owner) {
        __atomic_store_n(&rp.cancel, 1, __ATOMIC_RELEASE);
        rp.owner = 0, rp.page = 0;
    }
    return 0;
}

/* Repair Playlist from a playlist's hold, for the playlist cd_num: over page, the Playlists list
 * (its title reads Working… meanwhile) or the covers (no title); or RP_FAV, from no page. One at a
 * time, My Fav's giving way to a playlist's and going again after; the card must be in, and the
 * library not being updated, as its songtable is dropped and rebuilt then. */
void repair_playlist(widget_t *page, int cd_num) {
    if (rp.running && rp.cd == RP_FAV && cd_num >= 0) {
        __atomic_store_n(&rp.cancel, 1, __ATOMIC_RELEASE);
        pthread_join(rp.thread, 0);          /* at its next row; what it wrote stands */
        if (rp.repaired) ratings_copy_due(); /* rp_poll, which says so, never runs for it */
        stop_timer(&rp.timer);
        rp.running = 0;
        __atomic_store_n(&rp.fav_due, 1, __ATOMIC_RELEASE);
    }
    if (rp.running || cd_num < RP_FAV || cd_num > 100) return;
    if (access("/tmp/mmc_add", 0)) {
        toast(tr("Storage unavailable"));
        return;
    }
    if (library_scanning()) {
        toast(tr("Updating Library"));
        return;
    }
    rp.cd = cd_num, rp.cancel = rp.done = rp.failed = rp.repaired = rp.missing = 0;
    rp.gen = library_gen;
    rp.owner = page;
    rp.page = page && !tk_strcmp(widget_get_prop_str(page, "name", ""), "playlist_page") ? page : 0;
    rp.timer = timer_add(rp_poll, 0, 250);
    if (!rp.timer || pthread_create(&rp.thread, 0, rp_worker, 0)) {
        stop_timer(&rp.timer);
        rp.owner = rp.page = 0;
        if (cd_num != RP_FAV) toast(tr("Could not save playlist"));
        return;
    }
    rp.running = 1;
    if (page) widget_on(page, EVT_DESTROY, rp_gone, page);
    if (rp.page) pl_title(rp.page, 1);
}

/* Update Library's or a folder scan's end, on stock's scan thread (library_scan). */
void favourites_scanned(void) { __atomic_store_n(&rp.fav_due, 1, __ATOMIC_RELEASE); }
/* Before a deleted song or Refresh Cover Flow steps library_gen, which stops My Fav's repair: it
 * goes again after, unless a scan stopped it first (one the user stops leaves half a library). */
void favourites_again(void) {
    if (rp.running && rp.cd == RP_FAV && !rp_cancelled()) favourites_scanned();
}
/* Every UI pass: My Fav repaired once a scan that ended is over, with the card in and no repair
 * running; else it waits. */
void favourites_poll(void) {
    if (!__atomic_load_n(&rp.fav_due, __ATOMIC_ACQUIRE) || rp.running || library_scanning() ||
        access("/tmp/mmc_add", 0))
        return;
    rp.fav_due = 0;
    repair_playlist(0, RP_FAV);
}
