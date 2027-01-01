/* Playlist art (docs/internals.md#playlist-art): a playlist's own picture,
 * _explaylist_data/<name>.jpg or .png, else a 2x2 of four of its albums' covers, as files in Cover
 * Flow's cache. A file's name holds a hash of what it shows (the picture's name, size and time; the
 * songs' files in id order), so changed songs or a new picture get a new name and the image cache
 * never shows stale art; a name is only given to a whole file. One worker pthread builds them, a
 * playlist at a time, touching only files, its own SQLite connection and Cover Flow's art calls. */
#include "playlist_art.h"
#include "coverflow.h"
#include "card_sync.h"

#define PL_DIR PEQ_ROOT "/mnt/mmc/_explaylist_data"
#define PL_SMALL 52  /* stock's playlist row image */
#define PL_JOBS 128  /* queued between two idle moments; playlists are ids 0 to 100 */
#define PL_TRIES 16  /* covers built for one 2x2 at most */
#define PL_LISTS 128 /* includes builds queued directly between refreshes */
#define PL_IDS 101   /* the refresh reads cd_num 0 to 100 */
/* ponytail: the 2x2 picks from a playlist's first 64 albums by id, which bounds the dedup and the
 * heap; a playlist whose first 64 albums have no art shows none */
#define PL_ALBUMS 64
#define PL_BATCH 4           /* queued jobs sharing the next read, never waiting for more */
#define PL_URLS (256 * 1024) /* bytes of album paths when jobs share a read */
/* The reads go PL_PAGE rows at a time from the last id read (rowid order: no sort, no index), a
 * statement each, so SQLite's shared lock is held for one page and a writer waits for one at most.
 * Each statement's first column is the id. */
#define PL_PAGE 1024
#define PL_HASHES "select id,cd_num,fileurl from playlist where id>%u order by id limit 1024"
#define PL_SONGS                                                                                   \
    "select id,fileurl,album,songer,albumsonger,cd_num from playlist where id>%u order by id "     \
    "limit 1024"
/* the user's own picture, decoded by ffmpeg, at most this many pixels: 12 MP as phones' 12 MP
 * photos are (a Pixel's 4080 x 3072, an iPhone's 4032 x 3024 within it), so they show; a bigger
 * one, or one whose size its header doesn't tell, shows the 2x2 */
#define PL_PICTURE_PX (4080 * 3072)
/* Each cover filled to 80x80 and cut square, so none is squashed; hstack and vstack, as ffmpeg 4.2
 * has no xstack. */
#define PL_FILL(i, o) "[" #i "]scale=80:80:force_original_aspect_ratio=increase,crop=80:80[" #o "];"
#define PL_STACK "[a][b]hstack[t];[c][d]hstack[u];[t][u]vstack"
#define PL_TILE PL_FILL(0, a) PL_FILL(1, b) PL_FILL(2, c) PL_FILL(3, d) PL_STACK

typedef struct {
    char *url;
    unsigned id, key; /* the album as album_cmp tells it apart; Cover Flow's key for its art */
} pl_album_t;
typedef struct {
    unsigned hash;
    unsigned n;
    pl_album_t *albums;
    unsigned songs;
    int cd_num;
} pl_songs_t;
typedef struct {
    pl_songs_t at[PL_BATCH];
    int n, next;
    unsigned left; /* PL_URLS */
    int oom;
} pl_batch_t;
typedef struct {
    char *name;
    int cd_num, made;
    unsigned asked;       /* the UI's hash for it when queued */
    int read;             /* the worker read its songs: */
    unsigned hash, songs; /* their hash and count */
} pl_job_t;
typedef struct {
    int cd_num;
    unsigned hash, songs;
} pl_list_t;
typedef struct {
    pl_list_t at[PL_LISTS];     /* first song order, then completed builds */
    unsigned char slot[PL_IDS]; /* index plus one, zero for none */
    int n;
} pl_lists_t;

void (*playlist_art_ready)(int cd_num) __attribute__((section(".scratch")));
static struct {
    pl_job_t *jobs;        /* PL_JOBS: the UI appends at total, the worker takes them in order */
    int total, done, told; /* told: the UI's, the jobs it reported */
    int idle;              /* the worker found none left, and ends */
    int running;
    volatile int cancel;
    unsigned long thread;
    unsigned timer;
    pl_lists_t *lists; /* the UI's, null until the first successful refresh */
    int want_lists;    /* the UI asks the worker for a read of every playlist's songs */
    pl_lists_t *fresh; /* the worker's read, whole, for the poll to take */
} pl __attribute__((section(".scratch")));

/* Repair can commit between two covers, before its UI poll asks for a refresh. */
static int pl_changed;
void playlist_art_changed(void) { __atomic_store_n(&pl_changed, 1, __ATOMIC_RELEASE); }

/* A song: the hash over its fileurl, and its album, once. Not its id, which an
 * import of the same songs again (stock's, a sync's) renews. */
static int song_row(void *ctx, int n, char **v, char **c) {
    pl_batch_t *b = ctx;
    if (pl.cancel) return 1; /* a join waits: the read stops, read 0, nothing named or marked */
    if (n < 6 || !v[5]) return 0;
    int cd = atoi(v[5]), i = 0;
    while (i < b->n && b->at[i].cd_num != cd) ++i;
    if (i == b->n) return 0;
    pl_songs_t *s = &b->at[i];
    ++s->songs;
    s->hash = fnv(s->hash, (const unsigned char *)v[1]);
    if (!v[1] || s->n == PL_ALBUMS) return 0;
    unsigned id = album_ident(v[2], v[4], v[1]);
    for (unsigned k = 0; k < s->n; ++k)
        if (s->albums[k].id == id) return 0;
    unsigned bytes = b->n > 1 ? strlen(v[1]) + 1 : 0;
    if (bytes > b->left) return b->oom = 1;
    pl_album_t *a = s->n & 15 ? s->albums : realloc(s->albums, (s->n + 16) * sizeof *a);
    char *url = a ? strdup(v[1]) : 0;
    if (a) s->albums = a;
    if (!url) return b->oom = 1;
    b->left -= bytes;
    a[s->n++] = (pl_album_t){ url, id, tags_key(v[3], v[2]) };
    return 0;
}

/* The refresh indexes every id it accepts. A direct build can also name a playlist outside
 * that range, so look up those jobs in the short list as before. */
static pl_list_t *pl_entry(pl_lists_t *t, int cd) {
    if (!t) return 0;
    if ((unsigned)cd < PL_IDS) return t->slot[cd] ? &t->at[t->slot[cd] - 1] : 0;
    for (int i = 0; i < t->n; ++i)
        if (t->at[i].cd_num == cd) return &t->at[i];
    return 0;
}
static pl_list_t *pl_append(pl_lists_t *t, int cd) {
    if (t->n == PL_LISTS) return 0;
    pl_list_t *s = &t->at[t->n++];
    if ((unsigned)cd < PL_IDS) t->slot[cd] = (unsigned char)t->n;
    *s = (pl_list_t){ cd, FNV_SEED, 0 };
    return s;
}

/* Rows in id order, so even interleaved playlists hash their songs in song_row's order. */
static int list_row(void *ctx, int n, char **v, char **c) {
    pl_lists_t *t = ctx;
    if (pl.cancel) return 1; /* a join waits: the read fails, nothing published */
    if (n < 3 || !v[1]) return 0;
    int cd = atoi(v[1]);
    if ((unsigned)cd >= PL_IDS) return 0;
    pl_list_t *s = pl_entry(t, cd);
    if (!s && !(s = pl_append(t, cd))) return 0;
    s->hash = fnv(s->hash, (const unsigned char *)v[2]);
    ++s->songs;
    return 0;
}

/* A page's row: its id (the first column) kept for the next page, then row's. */
typedef struct {
    int (*row)(void *, int, char **, char **);
    void *ctx;
    unsigned last, rows;
} pl_page_t;
static int page_row(void *ctx, int n, char **v, char **c) {
    pl_page_t *p = ctx;
    ++p->rows;
    if (n && v[0]) p->last = (unsigned)atoi(v[0]);
    return p->row(p->ctx, n, v, c);
}
/* sql (PL_HASHES, PL_SONGS) through row, a page at a time, on a connection of its own (era_sql's
 * way: the device's libsqlite3 is THREADSAFE=1); 0 when a page fails or a join waits. Between pages
 * it holds no lock, so a writer commits there; one committing meanwhile (its PENDING lock refuses
 * the next page) fails the read, which steps aside: the next rebuild reads again. */
static int query(const char *sql, int (*row)(void *, int, char **, char **), void *ctx) {
    char page[sizeof PL_SONGS + 32];
    void *db = 0;
    pl_page_t p = { row, ctx, 100, PL_PAGE };
    int bad = lib_db_open(&db, "PRAGMA cache_size=64"); /* era_sql's: a heap of KBs */
    while (!bad && p.rows == PL_PAGE) {
        tk_snprintf(page, sizeof page, sql, p.last);
        p.rows = 0;
        bad = pl.cancel || sqlite3_exec(db, page, page_row, &p, 0);
    }
    if (db) sqlite3_close(db);
    return !bad;
}

static void pl_drop(pl_batch_t *b) {
    for (int i = 0; i < b->n; ++i) {
        pl_songs_t *s = &b->at[i];
        for (unsigned k = 0; k < s->n; ++k) free(s->albums[k].url);
        free(s->albums);
    }
    b->n = 0;
}

/* Take jobs already waiting in queue order. Filter in song_row because a WHERE on cd_num
 * could read the whole table under one page's lock on cards without the scan's playlist_cd
 * index. If the paths don't fit together, release them before trying the first job alone. */
static int songs(pl_batch_t *b, const pl_job_t *jobs, int waiting) {
    int n = waiting < PL_BATCH ? waiting : PL_BATCH;
    for (;;) {
        *b = (pl_batch_t){ .n = n, .left = PL_URLS };
        for (int i = 0; i < n; ++i) b->at[i] = (pl_songs_t){ FNV_SEED, 0, 0, 0, jobs[i].cd_num };
        if (query(PL_SONGS, song_row, b)) return 1;
        pl_drop(b);
        if (!b->oom || n == 1 || pl.cancel) return 0;
        n = 1;
    }
}

/* The worker's: every playlist's songs hash, in one read, published whole for the poll (one not
 * taken yet is replaced); a failed read publishes none, so the UI keeps the table it has. */
static void pl_lists(void) {
    pl_lists_t *t = calloc(1, sizeof *t);
    if (t && query(PL_HASHES, list_row, t)) t = __atomic_exchange_n(&pl.fresh, t, __ATOMIC_ACQ_REL);
    free(t);
}

/* cd_num's songs as the last refresh, or a build since, counted them */
unsigned playlist_songs(int cd_num) {
    const pl_list_t *s = pl_entry(pl.lists, cd_num);
    return s ? s->songs : 0;
}

/* name as a file name: the characters FAT refuses become _ */
static void fat_name(char *out, unsigned size, const char *name) {
    unsigned i = 0;
    for (; name && name[i] && i + 1 < size; ++i)
        out[i] = (unsigned char)name[i] < 32 || strrchr("\\/:*?\"<>|", name[i]) ? '_' : name[i];
    if (size) out[i] = 0;
}

/* M3U_NAME_CALL: stock's export makes its path from the playlist's name with this snprintf, then
 * says it exported whether or not the file opened. ponytail: names that differ only in the
 * characters FAT refuses share a file, the last one exported. */
int ringnav_m3u_name(char *out, unsigned size, const char *fmt, const char *dir, const char *name) {
    char fat[256];
    fat_name(fat, sizeof fat, name);
    return tk_snprintf(out, size, fmt, dir, fat);
}

/* EXPORT_CALL: stock writes the playlists over the last export's and says they are exported with
 * them still in RAM, and a card is often exported to so it can be pulled. One sync for them all;
 * what waits to be written is bounded (S90play's vm.dirty_bytes). */
int ringnav_export(int all, void *lists, void *songs) {
    int made = exportPlayList(all, lists, songs);
    system("sync");
    return made;
}

/* The playlist's own picture in src (600 bytes), and a hash of its name, size and time; 0: none.
 * stat is o32's: st_mode word 5, st_size word 12, st_mtime word 16. */
static unsigned picture(const char *name, char *src) {
    static const char *const ext[] = { ".jpg", ".png" };
    char fat[256];
    unsigned st[36];
    fat_name(fat, sizeof fat, name);
    for (unsigned i = 0; i < 2; ++i) {
        tk_snprintf(src, 600, PL_DIR "/%s%s", fat, ext[i]);
        if (__xstat(3, src, st) || (st[5] & 0170000) != 0100000) continue;
        unsigned h = hash_bytes(fnv(FNV_SEED, (const unsigned char *)src),
                                (const unsigned char *)&st[12], 4);
        h = hash_bytes(h, (const unsigned char *)&st[16], 4);
        return h | !h;
    }
    return 0;
}

/* ART_DIR/<kind>_<cd_num>_<hash>, the stem of a playlist's files (out: 512 bytes) */
static char *stem(char *out, const char *kind, int cd_num, unsigned hash) {
    tk_snprintf(out, 512, ART_DIR "/%s_%d_%08x", kind, cd_num, hash);
    return out;
}
static char *named(char *out, const char *at, const char *suffix) {
    tk_snprintf(out, 540, "%s%s", at, suffix);
    return out;
}

/* The 2x2's cell i (left to right, top to bottom) of k covers: a b / b a, a b / c a, a b / c d. */
static unsigned quad(unsigned k, unsigned i) {
    static const unsigned char cells[4][4] = {
        { 0, 0, 0, 0 }, { 0, 1, 1, 0 }, { 0, 1, 2, 0 }, { 0, 1, 2, 3 }
    };
    return cells[(k - 1) & 3][i & 3];
}

/* at.tmp.jpg, whole, as at.jpg, its small copy at_s.jpg named first, so at.jpg means both. */
static int publish(const char *at, unsigned *left) {
    char big[540], tmp[540], small[540], stmp[540];
    named(tmp, at, ".tmp.jpg"), named(stmp, at, "_s.tmp.jpg");
    int ok = thumb_within(tmp, stmp, PL_SMALL, PL_SMALL, left) &&
             !rename(stmp, named(small, at, "_s.jpg"));
    if (ok) sync_file(small); /* before at.jpg, which means both */
    if (ok && !rename(tmp, named(big, at, ".jpg"))) {
        sync_file(big);
        return 1;
    }
    if (ok) unlink(small);
    unlink(tmp), unlink(stmp);
    return 0;
}

/* An empty at.jpg: no art from it, so it is not built again until its hash changes. */
static void mark(const char *at) {
    char path[540];
    void *f = fopen(named(path, at, ".jpg"), "w");
    if (f) fclose(f);
}

/* The 2x2 of k 160 px covers into at.tmp.jpg; one cover alone, whole. */
static int tile(char (*cover)[540], unsigned k, const char *at, unsigned *left) {
    char tmp[540], ff[548];
    if (k == 1) return thumb_within(cover[0], named(tmp, at, ".tmp.jpg"), ART_SIZE, ART_SIZE, left);
    const char *in[4] = { cover[quad(k, 0)], cover[quad(k, 1)], cover[quad(k, 2)],
                          cover[quad(k, 3)] };
    tk_snprintf(ff, sizeof ff, "%s.ff", named(tmp, at, ".tmp.jpg"));
    int exited, pid = *left >= 20 ? fork() : -1; /* none with its time spent: as a kill */
    if (!pid) {
        media_user();
        execl(ART_FFMPEG, ART_FFMPEG, "-nostdin", "-v", "quiet", "-xerror", "-i", in[0], "-i",
              in[1], "-i", in[2], "-i", in[3], "-filter_complex", PL_TILE, "-frames:v", "1",
              "-pix_fmt", "yuvj420p", "-q:v", "3", "-f", "mjpeg", "-y", ff, (char *)0);
        child_exit(127);
    }
    return ff_wait(pid, ff, tmp, &exited, left);
}

/* The 2x2 of s's albums, named at: the first four with art in song id order, so songs added after
 * them leave the picture as it is; each album's Cover Flow art when built, else its song's art
 * found as Cover Flow's build finds it (as Now Playing does, its folder's cover.jpg taken even when
 * other albums share the folder). Mark missing art or failed tiling unless the page closed, the
 * card went away or filled up, or ff_kills changed. If publish fails, leave the finished 2x2
 * unmarked so the next open retries it. Skip albums Cover Flow marked empty to save an ffmpeg.
 * ponytail: PL_TRIES builds, so a big playlist without art costs a bounded wait; a shared
 * folder's cover.jpg Cover Flow refused is not looked for. */
/* ponytail: an album Cover Flow hasn't built is decoded in demo (album_art, toolsGetAlbumCover
 * under stock's art locks), so a bad embedded cover can take demo down, once per album (the note
 * and strike). Building those with ffmpeg alone (ff_thumb, then beside_art(..., ff_thumb)) would
 * keep them out of demo, let the worker hold no stock lock, and delete PL_BUILDING, the shared note
 * and strike, the album_art split and playlist_art_clean_end, for one or two processes per such
 * album. */
static int four(pl_songs_t *s, const char *at, unsigned kills) {
    char cover[4][540];
    unsigned k = 0, tries = 0, temp = 0;
    for (unsigned i = 0; i < s->n && k < 4 && !pl.cancel; ++i) {
        const pl_album_t *a = &s->albums[i];
        long n = file_size(art_path(cover[k], a->key, ""));
        if (n > 0) {
            ++k;
            continue;
        }
        if (!n || access(a->url, 0)) continue; /* Cover Flow found none; gone: no ffmpeg, no try */
        if (tries++ == PL_TRIES) break;
        tk_snprintf(cover[k], 540, "%s_%u.tmp.jpg", at, k);
        art_note(PL_BUILDING, a->key, a->url); /* an album that kills demo is struck, not retried */
        unsigned left = FF_WAIT_MS; /* each album's own, as Cover Flow's: a hung one costs one */
        int got =
            !pl.cancel && album_art(a->url, cover[k], 0, &left); /* a clean end since: not begun */
        unlink(PL_BUILDING);
        if (got)
            temp |= 1u << k++;
        else if (unlink(cover[k]), pl.cancel || access(ART_DIR, 0))
            break; /* stopped, or the card is gone */
    }
    /* stopped (the page closed, a join waits): nothing named, no marker; the 2x2 its own time */
    unsigned left = FF_WAIT_MS;
    int whole = k && !pl.cancel && tile(cover, k, at, &left), made = whole && publish(at, &left);
    /* a card that filled up meanwhile, or refused a whole 2x2 its name, is no answer either: the
     * next open with room tries again */
    if (!whole && !pl.cancel && kills == ff_kills && !access(ART_DIR, 0) && card_space(ART_DIR))
        mark(at);
    for (unsigned i = 0; i < 4; ++i)
        if (temp & 1u << i) unlink(cover[i]);
    return made;
}

/* One playlist's art; 1 when a file was made. Its picture first; one over PL_PICTURE_PX, of a size
 * its header doesn't tell, or that won't decode, is marked and its 2x2 shown until the picture
 * changes; one whose ffmpeg is killed (memory short just then) is tried again at the next ask. The
 * 2x2 is named by the songs this read, so songs changed meanwhile never show it: their own hash
 * names a file still to build. */
static int pl_build(pl_job_t *j, pl_batch_t *b, int waiting) {
    char src[600], at[512], path[540];
    if (access(ART_DIR, 0) || !card_space(ART_DIR)) return 0;
    unsigned kills = ff_kills, pic = picture(j->name, src), left = FF_WAIT_MS; /* its picture's */
    long n = pic ? file_size(named(path, stem(at, "plc", j->cd_num, pic), ".jpg")) : 0;
    if (n > 0) return 0;
    int w = 0, h = 0;
    if (n < 0 && (!picture_size(src, &w, &h) || !w || !h || (long long)w * h > PL_PICTURE_PX)) {
        if (access(src, 4)) return 0; /* gone meanwhile */
        mark(at);
    } else if (n < 0) {
        /* by ffmpeg alone: any file the user drops there, which stock's decoder in demo could die
         * on at every open */
        int whole = ff_thumb(src, named(path, at, ".tmp.jpg"), ART_SIZE, ART_SIZE, &left);
        if (whole && !pl.cancel && publish(at, &left)) return 1;
        unlink(path);
        if (whole || pl.cancel || access(src, 4) || access(ART_DIR, 0) || !card_space(ART_DIR) ||
            kills != ff_kills)
            return 0; /* decoded but not saved, stopped, gone, the card full, or ffmpeg killed */
        mark(at);
    }
    if (__atomic_exchange_n(&pl_changed, 0, __ATOMIC_ACQUIRE)) pl_drop(b);
    if (pl.cancel || (!b->n && !songs(b, j, waiting))) return 0;
    pl_songs_t *s = &b->at[b->next];
    j->hash = s->hash, j->songs = s->songs, j->read = 1;
    return file_size(named(path, stem(at, "pl", j->cd_num, s->hash), ".jpg")) < 0 &&
           four(s, at, kills);
}

static void *pl_worker(void *unused) {
    thread_lower(0);         /* below the player and the UI, as the ffmpeg runs it forks */
    art_strike(PL_BUILDING); /* the album the last build died on, demo with it */
    pl_batch_t batch = { 0 };
    for (;;) {
        if (__atomic_exchange_n(&pl.want_lists, 0, __ATOMIC_ACQUIRE)) {
            pl_drop(&batch); /* the waiting jobs need the songs after this refresh */
            pl_lists();
        }
        int i = pl.done, total = __atomic_load_n(&pl.total, __ATOMIC_ACQUIRE);
        if (pl.cancel || i >= total) break;
        pl.jobs[i].made = pl_build(&pl.jobs[i], &batch, total - i);
        if (batch.n && ++batch.next == batch.n) pl_drop(&batch);
        if (access(ART_DIR, 0) || !card_space(ART_DIR)) pl.cancel = 1; /* the card gone or full */
        __atomic_store_n(&pl.done, i + 1, __ATOMIC_RELEASE);
    }
    pl_drop(&batch);
    __atomic_store_n(&pl.idle, 1, __ATOMIC_RELEASE);
    return 0;
}

static int pl_tick(const void *unused);
static void pl_start(void) {
    /* none while USB Storage has, or is taking, the card (ringnav_usbmode stopped the last) */
    if (navigator_window_is_exist("usbmode_page")) return;
    mkdir(ART_DIR, 0755);
    pl.idle = 0;
    if (pthread_create(&pl.thread, 0, pl_worker, 0)) return;
    pl.running = 1;
    if (!pl.timer) pl.timer = timer_add(pl_tick, 0, 250);
}

static void pl_reset(void) {
    for (int i = 0; i < pl.total; ++i) free(pl.jobs[i].name);
    pl.total = pl.done = pl.told = pl.cancel = 0;
}

/* A finished job's songs, as its worker read them, into the UI's table, in place of a read of
 * every playlist's on the UI thread; not when a refresh since it was queued has newer ones. */
static void pl_note(const pl_job_t *j) {
    if (!j->read || !pl.lists) return;
    pl_list_t *s = pl_entry(pl.lists, j->cd_num);
    if ((s ? s->hash : FNV_SEED) != j->asked) return;
    if (!s) s = pl_append(pl.lists, j->cd_num);
    if (s) s->hash = j->hash, s->songs = j->songs;
}

/* The worker's read of every playlist's songs in place of the UI's table; each playlist it changed
 * (new, gone, or its hash or count another) is told, as its rows and cover ask again. */
static void pl_take(pl_lists_t *t) {
    int changed[2 * PL_LISTS], k = 0;
    for (int i = 0; i < t->n; ++i) {
        const pl_list_t *s = &t->at[i], *old = pl_entry(pl.lists, s->cd_num);
        if (!old || old->hash != s->hash || old->songs != s->songs) changed[k++] = s->cd_num;
    }
    for (int i = 0; pl.lists && i < pl.lists->n; ++i) {
        int cd = pl.lists->at[i].cd_num;
        if (!pl_entry(t, cd)) changed[k++] = cd;
    }
    free(pl.lists);
    pl.lists = t;
    for (int i = 0; i < k && playlist_art_ready; ++i) playlist_art_ready(changed[i]);
}

/* The worker joined once it found nothing left to do; a read asked or jobs queued as it ended
 * start another. */
static void playlist_art_poll(void) {
    if (pl.running && __atomic_load_n(&pl.idle, __ATOMIC_ACQUIRE)) {
        pthread_join(pl.thread, 0);
        pl.running = 0;
    }
    pl_lists_t *t = __atomic_exchange_n(&pl.fresh, 0, __ATOMIC_ACQUIRE);
    if (t) pl_take(t);
    int done = __atomic_load_n(&pl.done, __ATOMIC_ACQUIRE);
    while (pl.told < done) {
        const pl_job_t *j = &pl.jobs[pl.told++];
        pl_note(j);
        if (j->made && playlist_art_ready) playlist_art_ready(j->cd_num);
    }
    if (pl.running) return;
    if ((pl.done < pl.total || pl.want_lists) && !pl.cancel)
        pl_start();
    else
        pl_reset();
}

/* Every playlist's songs read again, by the worker: once per Playlists rebuild, no SQLite here. */
void playlist_art_refresh(void) {
    __atomic_store_n(&pl.want_lists, 1, __ATOMIC_RELEASE);
    if (!pl.running) pl_start();
}

static int pl_tick(const void *unused) {
    pl.timer = 0;
    if (pl.running) reset_poweroptions_timer(1, 1, 0); /* standby, auto power-off: not mid-build */
    playlist_art_poll();
    if (pl.running && !pl.timer) pl.timer = timer_add(pl_tick, 0, 250);
    return 0; /* RET_REMOVE */
}

void playlist_art_stop(void) {
    worker_stop(pl.thread, &pl.running, &pl.cancel, &pl.timer);
    pl_reset();
}

/* A clean end (coverflow_clean_end): the worker stops after the cover it is on, beginning no other,
 * so no note outlives demo to strike an album the kill that follows interrupts, and this one's
 * goes. */
void playlist_art_clean_end(void) {
    pl.cancel = 1;
    unlink(PL_BUILDING);
}

/* cd_num queued once (one being built counts: a change meanwhile waits for the next ask). */
static void pl_queue(int cd_num, const char *name, unsigned asked) {
    int i = __atomic_load_n(&pl.done, __ATOMIC_ACQUIRE);
    while (i < pl.total && pl.jobs[i].cd_num != cd_num) ++i;
    if (i == pl.total && i < PL_JOBS && (pl.jobs || (pl.jobs = calloc(PL_JOBS, sizeof *pl.jobs))) &&
        (pl.jobs[i].name = strdup(name ? name : ""))) {
        pl.jobs[i].cd_num = cd_num, pl.jobs[i].made = pl.jobs[i].read = 0;
        pl.jobs[i].asked = asked;
        __atomic_store_n(&pl.total, i + 1, __ATOMIC_RELEASE);
    }
    if (!pl.running && pl.done < pl.total) pl_start();
}

/* Its picture's file when that decoded, else the 2x2 of its songs as the last refresh read them
 * (none before the first read: the poll that brings it asks again); a marker (empty) is none. No
 * SQLite: the UI thread asks per row. */
int playlist_art(int cd_num, const char *name, int small, char *url, int size) {
    char src[600], at[512], path[540];
    const pl_list_t *s = pl_entry(pl.lists, cd_num);
    unsigned pic = picture(name, src), hash = s ? s->hash : FNV_SEED;
    long n = pic ? file_size(named(path, stem(at, "plc", cd_num, pic), ".jpg")) : 0;
    if (!n && pl.lists) n = file_size(named(path, stem(at, "pl", cd_num, hash), ".jpg"));
    if (n > 0) {
        tk_snprintf(url, size, "file://%s", named(path, at, small ? "_s.jpg" : ".jpg"));
        return 1;
    }
    if (n < 0) pl_queue(cd_num, name, hash);
    return 0;
}
