/* Update Library reads the tags of new and changed files only. Stock's walk lists the card as
 * before; a file the library holds is told unchanged by its size and time, kept from the last scan
 * in /mnt/data/q2-scan, and costs no tag read and no SQL. A missing or invalid cache makes the
 * scan full. A read error leaves the library for a retry. See docs/internals.md, "Quick scan". */
#include "navigation.h"

/* Raise SCAN_VERSION when what a scan stores for a song changes (tags.c, xiph.c, a stock rebase):
 * the next Update Library is then a full one. */
#define SCAN_VERSION "2"
#define SCAN_MAGIC "Q2SCAN" SCAN_VERSION /* and its NUL: 8 bytes, then the records */
#define SCAN_FILE "/mnt/data/q2-scan"
#define SCAN_DB "/mnt/data/database.db"
#define SCAN_BATCH 100 /* a commit's songs, as stock's insert */
#define STAMP_BATCH 64 /* 12 bytes a record */
#define SCAN_IDS 256   /* a lookup or delete's rows */

extern int stock_scan_all_trampoline(void *, void *);

typedef struct {
    unsigned long long key;
    unsigned stamp; /* 0: unknown */
    /* Only unseen rows need their id for deletion. A walked row uses that space for a second
     * hash of the file path, independent of the CUE times and the key's 32-bit path hash. */
    unsigned id_or_path : 30, seen : 1, changed : 1;
} song_t;
typedef struct {
    unsigned key[2], stamp; /* song_t's key, low half first */
} rec_t;
static struct {
    song_t *known, *added;                             /* known: the table's rows, by key */
    unsigned n, cap, added_n, added_cap, calls, moved; /* moved: as rows_moved counts */
    /* on: a walk runs; oom: added is not whole; failed: a write may have been rolled back */
    int on, quick, oom, failed, changed;
    char last[0x400]; /* the last song walked that has bytes to read */
    /* the rows of files gone */
    const char *root;
    unsigned root_len;
    unsigned *gone, gone_n;
    int fd;
} ls __attribute__((section(".scratch")));
static int untagged __attribute__((section(".scratch")));  /* set by any thread's read */
static int full_scan __attribute__((section(".scratch"))); /* the row's, taken by its scan */

/* Both halves must match for a row: a file's rows (a CUE image's tracks) share the high one, its
 * path's with ASCII case aside, as the card's. The row's name is left out: it is the path's last
 * part, or a CUE track's title (stock 0x5d7e34), whose edit keeps the row and its place in the
 * album. */
static unsigned long long song_key(const char *path, int start, int end, unsigned *file,
                                   unsigned *length) {
    unsigned long long h = FNV64_SEED;
    unsigned dir = FNV_SEED, hash = 5381;
    const char *p = path;
    for (; *p; ++p) {
        unsigned c = (unsigned char)*p;
        h = (h ^ c) * 0x100000001b3ull; /* the row key keeps case */
        if (c - 'A' < 26u) c += 32;
        dir = (dir ^ c) * 16777619u;
        hash = hash * 33 + c;
    }
    if (length) *length = (unsigned)(p - path);
    if (file) *file = hash & 0x3fffffff;
    h = (h ^ (unsigned)start) * 0x100000001b3ull;
    h = (h ^ (unsigned)end) * 0x100000001b3ull;
    return (unsigned long long)dir << 32 | (unsigned)(h ^ h >> 32);
}

/* A file's size and time, or a CUE track's tags as its sheet was just read; 0 for a file that can't
 * be asked about. ponytail: a file changed with its size and time kept keeps its row; Full scan and
 * Scan specified folders read it. */
static unsigned song_stamp(void *row, const char *path, unsigned len) {
    unsigned h = FNV_SEED, stat[3];
    if (!duration_stat(path, stat)) return 0;
    /* card_answers needs a private path after the walk. An empty file reads
     * the same without a card. Reuse the length from hashing the path. */
    if (stat[0]) {
        if (len >= sizeof ls.last) len = sizeof ls.last - 1;
        memcpy(ls.last, path, len);
        ls.last[len] = 0;
    }
    if (I(row, REC_CUE_START) || I(row, REC_CUE_END)) {
        static const unsigned char text[] = { REC_NAME,  REC_TITLE, REC_ALBUM,       REC_ARTIST,
                                              REC_GENRE, 0x20,      REC_ALBUM_ARTIST };
        for (unsigned i = 0; i < sizeof text; ++i)
            h = fnv(h, P(row, text[i])); /* 0: an empty one */
        /* tags_refresh writes the year, track and disc. Keep the year-only stamp when
         * neither number is set so unnumbered tracks need no update. */
        int track = I(row, REC_TRACK), disc = I(row, REC_DISC);
        int numbers[] = { I(row, 0x30), track, disc };
        h = hash_bytes(h, (const unsigned char *)numbers,
                       track || disc ? sizeof numbers : sizeof *numbers);
    } else
        h = hash_bytes(h, (unsigned char *)stat, sizeof stat);
    return h ? h : 1;
}

static int song_order(const void *a, const void *b) {
    const song_t *x = a, *y = b;
    return (x->key > y->key) - (x->key < y->key);
}
/* The first song of s[0..n) not below key. */
static unsigned song_at(const song_t *s, unsigned n, unsigned long long key) {
    unsigned lo = 0;
    while (lo < n) {
        unsigned mid = lo + (n - lo) / 2;
        if (s[mid].key < key)
            lo = mid + 1;
        else
            n = mid;
    }
    return lo;
}
static int song_add(song_t **s, unsigned *n, unsigned *cap, song_t song) {
    if (*n == *cap) {
        unsigned more = *cap ? *cap * 2 : 1024;
        song_t *grown = realloc(*s, more * sizeof song);
        if (!grown) return 0;
        *s = grown, *cap = more;
    }
    (*s)[(*n)++] = song;
    return 1;
}

static int row_known(void *ctx, int n, char **v, char **c) {
    for (int i = 0; i < 4; ++i)
        if (!v[i]) return 1;
    unsigned id = (unsigned)library_number(v[0]);
    if (id >> 30) return 1;
    unsigned long long key = song_key(v[1], library_number(v[2]), library_number(v[3]), 0, 0);
    return !song_add(&ls.known, &ls.n, &ls.cap, (song_t){ .key = key, .id_or_path = id });
}
#define SONG_ROWS "select id,fileurl,time,time_end from songtable"

/* The last scan's stamps put on the rows, both in key order. A row it has no stamp for stays
 * unknown; a stamp whose row is gone is left out. */
static int stamps_read(void *f) {
    rec_t batch[STAMP_BATCH];
    unsigned i = 0, got;
    unsigned long long last = 0;
    /* Read bytes so even a partial final record invalidates the file. */
    while ((got = fread(batch, 1, sizeof batch, f))) {
        if (got % sizeof *batch) return 0;
        for (unsigned j = 0; j < got / sizeof *batch; ++j) {
            const rec_t *r = batch + j;
            unsigned long long key = (unsigned long long)r->key[1] << 32 | r->key[0];
            if (key < last) return 0;
            last = key;
            while (i < ls.n && ls.known[i].key < key) ++i;
            if (i < ls.n && ls.known[i].key == key) ls.known[i++].stamp = r->stamp;
        }
    }
    return 1;
}
/* 1 quick, 0 rebuild, -1 stop without dropping the table. Check the header before reading and
 * sorting the library. A missing index means stock rebuilt it or a scan stopped too early. */
static int scan_load(void) {
    char magic[8];
    void *f = fopen(SCAN_FILE, "rb");
    if (!f) return *__errno_location() == 2 /* ENOENT */ ? 0 : -1;
    int ok = 0;
    if (fread(magic, 1, sizeof magic, f) == sizeof magic &&
        !memcmp(magic, SCAN_MAGIC, sizeof magic)) {
        int error = sqlite3_exec(P(SHARED_DB, 0),
                                 SONG_ROWS " where exists(select 1 from sqlite_master where "
                                           "name='songtable_album')",
                                 row_known, 0, 0);
        if (!error && ls.n) {
            qsort(ls.known, ls.n, sizeof *ls.known, song_order);
            ok = stamps_read(f);
        } else if (error && error != 4 /* row_known aborted */ && error != 11 /* corrupt */)
            ok = -1;
    }
    if (ferror(f)) ok = -1; /* even a short header or partial record can be an I/O error */
    return fclose(f) ? -1 : ok;
}

/* Every row's stamp for the next scan, by key; a stamp whose row was not kept is never used. A
 * quick scan that met nothing new leaves the file as it is. */
static int stamps_write(void) {
    if (!ls.added_n && !ls.changed) return 1;
    /* not /mnt/data's last megabyte, where the settings are too */
    if (!toolsGetFreeSpace("/mnt/data")) return 0;
    void *f = fopen(SCAN_FILE ".tmp", "wb");
    if (!f) return 0;
    int ok = fwrite(SCAN_MAGIC, 8, 1, f) == 1;
    rec_t batch[STAMP_BATCH];
    unsigned n = 0;
    for (unsigned i = 0, j = 0; ok && (i < ls.n || j < ls.added_n);) {
        const song_t *s = j == ls.added_n || (i < ls.n && ls.known[i].key <= ls.added[j].key)
                              ? ls.known + i++
                              : ls.added + j++;
        batch[n++] = (rec_t){ { (unsigned)s->key, (unsigned)(s->key >> 32) },
                              s->changed && ls.failed ? 0 : s->stamp };
        if (n == STAMP_BATCH) {
            ok = fwrite(batch, sizeof batch, 1, f) == 1;
            n = 0;
        }
    }
    if (ok && n) ok = fwrite(batch, sizeof *batch, n, f) == n;
    if (ok && (fflush(f) || fsync(fileno(f)))) ok = 0;
    if (fclose(f)) ok = 0;
    return ok && toolsGetFreeSpace("/mnt/data") && !rename(SCAN_FILE ".tmp", SCAN_FILE);
}

/* 1 committed. BUSY leaves the transaction open, for the next COMMIT; any other error rolled it
 * back. */
static int commit(void) {
    int error = sqlite3_exec(P(SHARED_DB, 0), "COMMIT;", 0, 0, 0);
    if (error && error != 5 /* SQLITE_BUSY */) ls.failed = 1;
    return !error;
}
/* The changed row's UPDATE, in stock's own transaction of SCAN_BATCH songs. Not
 * toolsUpdateDbTable, which closes the shared connection on an error and the open songs with it. */
int scan_write(const char *sql) {
    void *db = P(SHARED_DB, 0);
    if (!I(SCAN_PENDING, 0)) sqlite3_exec(db, "BEGIN;", 0, 0, 0);
    if (sqlite3_exec(db, sql, 0, 0, 0)) {
        ls.failed = 1; /* SQLite may have rolled the whole transaction back */
        return 0;
    }
    if (++I(SCAN_PENDING, 0) >= SCAN_BATCH) {
        commit();
        I(SCAN_PENDING, 0) = 0;
        if (!toolsGetFreeSpace("/mnt/data")) B(SCAN_STOP, 0) = 2;
    }
    return 1;
}
/* What the walk wrote, committed. A transaction of stock's whose commit failed is still open, so
 * BEGIN may fail; a reader can make COMMIT fail for longer than the 500 ms the connection waits. */
static int scan_commit(void) {
    for (int i = 0; i < 10; ++i) {
        sqlite3_exec(P(SHARED_DB, 0), "BEGIN;", 0, 0, 0);
        if (commit()) {
            I(SCAN_PENDING, 0) = 0;
            return 1;
        }
        usleep(100000);
    }
    return 0;
}

/* toolsGetMusicInfo answered no title, artist or album: stock's insert can't tell a file without
 * tags from one it couldn't open (toolsGetMusicInfo returns 1 for both). The song just added is
 * read again by the next scan, whose tags_refresh can. */
void scan_untagged(void) { __atomic_store_n(&untagged, 1, __ATOMIC_RELEASE); }
static void untagged_take(void) {
    if (__atomic_exchange_n(&untagged, 0, __ATOMIC_ACQ_REL) && ls.added_n)
        ls.added[ls.added_n - 1].stamp = 0;
}

/* n rows put in, changed or taken away. Each writes a page or more of an index, so past 500 rows
 * and a 64th of the library a quick scan drops the indexes, as a full one does: building them
 * again, as library_scan (coverflow.c) does after every scan, a stopped one too, writes less.
 * ponytail: a drop that fails is not tried again: the scan goes on with the indexes there. */
static void rows_moved(unsigned n) {
    unsigned few = 500 + ls.n / 64, was = ls.moved;
    ls.moved += n;
    if (ls.quick && was <= few && ls.moved > few &&
        sqlite3_exec(P(SHARED_DB, 0),
                     "drop index if exists songtable_album;"
                     "drop index if exists songtable_filename;"
                     "drop index if exists songtable_time_create",
                     0, 0, 0))
        ls.failed = 1; /* as scan_write's: the transaction may be gone */
}

/* The walk's question for each song: -1 no library scan asks (a folder's), 0 stock inserts it, 1
 * the library holds it. */
int scan_known(void *row) {
    if (!ls.on) return -1;
    const char *path = P(row, REC_PATH);
    ++ls.calls;
    untagged_take();
    if (!path) {
        ls.oom = 1; /* no key to know it by: no stamps */
        return 0;
    }
    unsigned file, len;
    unsigned long long key =
        song_key(path, I(row, REC_CUE_START), I(row, REC_CUE_END), &file, &len);
    song_t song = {
        .key = key, .id_or_path = file, .seen = 1, .stamp = song_stamp(row, path, len)
    };
    unsigned i = song_at(ls.known, ls.n, song.key);
    /* N equal songs (two sheets for one image) keep N rows, as a full scan */
    while (i < ls.n && ls.known[i].key == song.key && ls.known[i].seen) ++i;
    if (i < ls.n && ls.known[i].key == song.key) {
        song_t *k = ls.known + i;
        if (!song.stamp || k->stamp != song.stamp) {
            ls.changed = k->changed = 1;
            k->stamp = song.stamp && tags_refresh(row, k->id_or_path) ? song.stamp : 0;
            rows_moved(k->stamp != 0);
        }
        k->id_or_path = file;
        k->seen = 1;
        ++I(SCAN_SONGS, 0);
        return 1;
    }
    if (!ls.oom && !song_add(&ls.added, &ls.added_n, &ls.added_cap, song)) ls.oom = 1;
    rows_moved(1);
    return 0;
}

/* Whether the walk met key's file, in this row or another (a sheet added, edited or removed). */
static int file_seen(const song_t *songs, unsigned n, unsigned long long key, unsigned file) {
    unsigned i = song_at(songs, n, key >> 32 << 32);
    for (; i < n && songs[i].key >> 32 == key >> 32; ++i)
        if (songs[i].seen && songs[i].id_or_path == file) return 1;
    return 0;
}
/* A row the walk never met goes only when its file is gone or was met as another row. A file that
 * is there but was not met, or that can't be asked about, keeps its row: the listing of its folder
 * may have failed. ponytail: on a card that ignores case, a rename that changes only an accented
 * letter's case keeps the old row too, until Full scan. */
static int row_gone(void *ctx, int n, char **v, char **c) {
    if (toolsGetUserStop() || !v[0] || !v[1] || !v[2] || !v[3]) return 1;
    unsigned file;
    unsigned long long key = song_key(v[1], library_number(v[2]), library_number(v[3]), &file, 0);
    unsigned i = song_at(ls.known, ls.n, key), id = (unsigned)library_number(v[0]);
    unsigned sx[64], len = ls.root_len;
    while (i < ls.n && ls.known[i].key == key && (ls.known[i].seen || ls.known[i].id_or_path != id))
        ++i;
    if (i == ls.n || ls.known[i].key != key) return 0;
    if (strncmp(v[1], ls.root, len) || v[1][len] != '/') return 0;
    int error = ringnav_statx(ls.fd, v[1] + len + 1, 0, 1 /* TYPE */, sx); /* the errno itself */
    if (error == 2 /* ENOENT */ || error == 20 /* ENOTDIR */ ||
        (!error && !ls.failed &&
         (file_seen(ls.known, ls.n, key, file) || file_seen(ls.added, ls.added_n, key, file))))
        ls.gone[ls.gone_n++] = id;
    return 0;
}
/* The card under ls.fd still answers: the last song walked, read past the page cache, through the
 * folder the rows were asked in, so a card pulled, or swapped for another, meanwhile fails it. */
static int card_answers(void) {
    char path[0x440], *buf = calloc(2, 4096);
    if (!buf) return 0;
    tk_snprintf(path, sizeof path, "/proc/self/fd/%d%s", ls.fd, ls.last + ls.root_len);
    int fd = open(path, 0x88000);         /* O_RDONLY | O_DIRECT | O_CLOEXEC */
    if (fd < 0) fd = open(path, 0x80000); /* a filesystem without it */
    int ok = fd >= 0 && read(fd, (void *)(((unsigned long)buf + 4095) & ~4095ul), 4096) > 0;
    if (fd >= 0) close(fd);
    free(buf);
    return ok;
}
/* One batch of at most SCAN_IDS rows. The ids are all in the SQL before row_gone starts
 * filling ls.gone with the ones to delete. */
static int scan_ids(const unsigned *ids, unsigned count, int deleting) {
    char sql[sizeof(SONG_ROWS " where id in ()") + SCAN_IDS * 11];
    unsigned n = tk_snprintf(sql, sizeof sql, "%s where id in(",
                             deleting ? "delete from songtable" : SONG_ROWS);
    for (unsigned i = 0; i < count && i < SCAN_IDS; ++i)
        n += tk_snprintf(sql + n, sizeof sql - n, i ? ",%u" : "%u", ids[i]);
    sql[n++] = ')';
    sql[n] = 0;
    return sqlite3_exec(P(SHARED_DB, 0), sql, deleting ? 0 : row_gone, 0, 0);
}

/* The gone rows deleted, a batch a statement in id order, if the card still answers; -1 when it
 * doesn't, 0 when a delete failed. Back leaves the rest to the next scan. */
static int scan_purge(void) {
    unsigned unseen = 0;
    int ok = 1;
    ls.root_len = strlen(ls.root);
    if (ls.root_len >= sizeof ls.last) return -1;
    for (unsigned i = 0; i < ls.n; ++i) unseen += !ls.known[i].seen;
    ls.fd = open(ls.root, 0x80000); /* O_RDONLY | O_CLOEXEC */
    if (ls.fd < 0) return -1;
    ls.gone = unseen ? calloc(unseen, sizeof *ls.gone) : 0;
    if (ls.gone && unseen <= SCAN_IDS) {
        /* A few missing files: look up just their rows by primary key. */
        for (unsigned i = 0, k = 0; i < ls.n && k < unseen; ++i)
            if (!ls.known[i].seen) ls.gone[k++] = ls.known[i].id_or_path;
        if (scan_ids(ls.gone, unseen, 0)) ls.gone_n = 0;
    } else if (ls.gone && sqlite3_exec(P(SHARED_DB, 0), SONG_ROWS, row_gone, 0, 0))
        ls.gone_n = 0;
    if (!card_answers())
        ok = -1;
    else if (ls.gone_n) {
        rows_moved(ls.gone_n);
        for (unsigned i = 0; ok && i < ls.gone_n && !toolsGetUserStop(); i += SCAN_IDS)
            ok = !scan_ids(ls.gone + i, ls.gone_n - i, 1);
    }
    close(ls.fd);
    free(ls.gone);
    return ok;
}

/* scanAllMusicFile's body (0x50ada8) with the songs the library holds asked for first. A full scan
 * drops the table as stock's does, and asks for none: no index is there for the lookups. */
int library_update(void *path, void *drop) {
    int full = __atomic_exchange_n(&full_scan, 0, __ATOMIC_ACQ_REL);
    if (!path || !drop) return stock_scan_all_trampoline(path, drop);
    memset(&ls, 0, sizeof ls);
    ls.root = path;
    if (!full) {
        if (toolsInitDatabase(SCAN_DB, "songtable", 0, 0) != 1) return 1;
        ls.quick = scan_load();
    }
    if (ls.quick < 0 || toolsGetUserStop()) { /* toolsClearDbCount would forget Back */
        if (!full) toolsDatabaseCommit();
        free(ls.known);
        return 1;
    }
    if (!ls.quick) {
        free(ls.known), ls.known = 0, ls.n = ls.cap = 0;
        unlink(SCAN_FILE); /* before its rows go */
        if (toolsInitDatabase(SCAN_DB, "songtable", 1, 0) != 1) return 1;
    }
    toolsClearDbCount();
    __atomic_store_n(&untagged, 0, __ATOMIC_RELEASE);
    ls.on = 1;
    toolsLoadAllFile(path, "songtable", 1);
    ls.on = 0;
    untagged_take();
    /* A failed insert of stock's counts no song and rolls back its whole transaction, our updates
     * with it: they are done again next time. */
    if (I(SCAN_SONGS, 0) != (int)ls.calls) ls.failed = 1;
    /* An empty walk cannot confirm the card. Keep the stamps too, or another empty
     * walk would start by dropping the table. */
    int whole = scan_commit() && !toolsGetUserStop() && ls.calls, bad = 0;
    if (whole) {
        qsort(ls.added, ls.added_n, sizeof *ls.added, song_order);
        int purged = scan_purge();
        bad = !purged;
        whole = purged >= 0; /* else what it read may be a missing card's */
    }
    toolsDatabaseCommit();
    /* The stamps are of rows already committed, or of none. A scan stopped in its walk, or whose
     * card is gone by its end, leaves the last ones (a full one has none): a file is read again
     * unless its stamp is the one its row was read under. */
    if (whole && !bad) bad = ls.oom || !stamps_write();
    if (bad || toolsGetUserStop() == 2) { /* 2: /mnt/data is full */
        unlink(SCAN_FILE ".tmp");
        unlink(SCAN_FILE);
    }
    free(ls.known), free(ls.added);
    ls.known = ls.added = 0, ls.n = ls.added_n = 0;
    return 1;
}

/* navigator_to_with_context returns once the dialog has closed (it ends in dialog_modal, 0x4f5c54),
 * and the dialog closes only after its scan thread has ended. So the flag is the thread's, if it
 * got that far, and is then cleared for a scan Back stopped first or that never opened. */
static int full_click(void *ctx, event_t *event) {
    int scan[4] = { 0 }; /* as Scan music now (stock 0x545e28) */
    __atomic_store_n(&full_scan, 1, __ATOMIC_RELEASE);
    navigator_to_with_context("dialog/updatemusic_dialog", scan);
    __atomic_store_n(&full_scan, 0, __ATOMIC_RELEASE);
    return 0;
}
/* Update Library's page: Full scan, after stock's three rows, in their box and their style
 * (s_scrlabel_white24l, which stock's bind gives them at 0x545bd0). */
int ringnav_updatemusic(void *win, void *ctx) {
    int result = stock_updatemusic_trampoline(win, ctx);
    void *view = win ? widget_lookup(win, "scroll_view", 1) : (void *)0;
    if (view) {
        widget_t *label = list_row_core(view, 0, full_click, 0, 266, 1);
        widget_set_text_utf8(label, tr("Full scan"));
    }
    return result;
}

/* 中文版：忽略专辑格式后缀（Q2POD ALBUMSTRIP，设置页 Library & Folders）：专辑名末尾的 [flac]、
 * [mp3] 这类后写上去的格式词去掉，末尾匹配、只去一次，别的括号不动。返回 1 表示 UPDATE 跑了；
 * 关掉开关后重扫曲库即恢复原标签（stock 的 insert 从文件重读）。 */
int album_strip_apply(void) {
    static const char *const sql =
        "update songtable set album = case"
        " when lower(album) like '%[flac]' then substr(album,1,length(album)-6)"
        " when lower(album) like '%[mp3]' then substr(album,1,length(album)-5)"
        " when lower(album) like '%[wav]' then substr(album,1,length(album)-5)"
        " when lower(album) like '%[ape]' then substr(album,1,length(album)-5)"
        " when lower(album) like '%[dsf]' then substr(album,1,length(album)-5)"
        " when lower(album) like '%[dff]' then substr(album,1,length(album)-5)"
        " when lower(album) like '%[m4a]' then substr(album,1,length(album)-5)"
        " when lower(album) like '%[aac]' then substr(album,1,length(album)-5)"
        " when lower(album) like '%[ogg]' then substr(album,1,length(album)-5)"
        " when lower(album) like '%[wv]' then substr(album,1,length(album)-4)"
        " when lower(album) like '%[320k]' then substr(album,1,length(album)-6)"
        " when lower(album) like '%[128k]' then substr(album,1,length(album)-6)"
        " when lower(album) like '%[192k]' then substr(album,1,length(album)-6)"
        " else album end"
        " where lower(album) like '%[flac]' or lower(album) like '%[mp3]'"
        " or lower(album) like '%[wav]' or lower(album) like '%[ape]'"
        " or lower(album) like '%[dsf]' or lower(album) like '%[dff]'"
        " or lower(album) like '%[m4a]' or lower(album) like '%[aac]'"
        " or lower(album) like '%[ogg]' or lower(album) like '%[wv]'"
        " or lower(album) like '%[320k]' or lower(album) like '%[128k]'"
        " or lower(album) like '%[192k]';";
    void *db = P(SHARED_DB, 0);
    if (!db || sqlite3_exec(db, sql, 0, 0, 0)) return 0;
    return 1;
}
