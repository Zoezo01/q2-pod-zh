/* Coverflow (docs/internals.md): the stock Local Music albums on a stock slide_menu, the way
 * PictureFlow reads Rockbox's database. No tag reads: albums and tracks come from the stock library
 * queries, and the only thing Coverflow owns is a thumbnail cache, built on a modal screen by one
 * pthread that touches only files, the two stock art locks and the volatile counters below. */
#include "coverflow.h"
#include "playlist_art.h"

#define LAST_ALBUM ART_DIR "/album"  /* the centre album's key, so a reboot opens on it */
#define BUILDING ART_DIR "/building" /* the key and track of the album the worker is on */
#define CRASH_LOG PEQ_ROOT "/mnt/mmc/q2-crash.log"
#define MIN_FREE_MB 16 /* no new cache files below this much free space on the card */
#define ART_NEAR 3     /* real art only this many covers either side, like PictureFlow's cache */
/* Home's without a theme's pane (home_pane_paint), at 290px (stock's: 110) */
#define HOME_PLACEHOLDER "default_album_home"

extern int stock_home_trampoline(widget_t *win, void *ctx),
    stock_scan_folder_trampoline(void *, void *), stock_delete_song_trampoline(void *, void *),
    stock_file_created_trampoline(const char *),
    stock_album_cover_trampoline(const char *, const char *, int, int);

enum { PREPARING, COVERS, TRACKS };
cf_page_t cf __attribute__((section(".scratch")));

static int pick(void *ctx, event_t *event);

/* The album list is kept across opens until songtable changes. Only these three stock functions
 * write it; each moves the generation before and after it runs, so a list queried meanwhile is
 * never kept. The scans run on stock's scan thread, and first walk the card for folder markers. */
volatile unsigned library_gen __attribute__((section(".scratch"))); /* also Most Played's */
static int library_write(int (*stock)(void *, void *), void *a, void *b) {
    ++library_gen;
    int result = stock(a, b);
    ++library_gen;
    return result;
}
/* Stock's songtable has only its primary key, so an album's songs (getMusicByAlbum's like, on the
 * UI thread at each album open), a file's row (deleteMusicFromMusicDb, the folder scan's check and
 * refresh) and Recently Added each read the whole table. A full scan drops the table, and
 * its indexes with it, so a scan ends by adding them: on its own thread and stock's shared handle,
 * while the library still reads as scanning. A library no scan has run on since has none and reads
 * as before. A reader on another connection makes the create fail (after the 500 ms the shared
 * connection waits since playlist art, stock_db_open), until the next scan. time_create is desc:
 * an index keeps equal keys in rowid order, as stock's sort did,
 * so songs of one second (a CUE image's tracks) keep their order newest first (Recently Added,
 * getAllMusic(3)); oldest first (getAllMusic(4)) library_query adds id for it. ponytail: the album
 * groupings (getAllAlbum, ALBUM_SQL, an artist's albums) walk songtable_album too, a row lookup
 * each in album order: over twice a scan's page reads (docs/internals.md).
 *
 * A full scan (drops): toolsInitDatabase drops songtable and creates it again on the connection
 * the tools* functions share, which waits only 500 ms for a reader (stock_db_open). A count
 * still reading songtable on its own connection made the drop fail, then the create, and stock
 * skipped the update without a word.
 *
 * So the scan's thread waits for the counts first (library_counting), outside SQLite; Back ends
 * the wait and the scan. */
static int library_scan(int (*stock)(void *, void *), void *a, void *b, int drops) {
    if (drops) {
        while (library_counting() && !toolsGetUserStop()) usleep(100000);
        if (toolsGetUserStop()) return 1; /* as wait_scan skips a stopped scan: nothing changes */
    }
    library_scope_scan();
    int result = library_write(stock, a, b);
    toolsUpdateDbTable(
        "/mnt/data/database.db",
        "create index if not exists songtable_album on songtable(album collate nocase);"
        "create index if not exists songtable_filename on songtable(filename);"
        "create index if not exists songtable_time_create on songtable(time_create desc)");
    /* Scan Song Durations' pass after a whole scan: a stopped one leaves part of the library */
    if (!toolsGetUserStop()) durations_scanned();
    return result;
}
int coverflow_scan_all(void *a, void *b) { return library_scan(library_update, a, b, 1); }
/* toolsGetFileCreateTime (0x5d0954) dates a song (time_create, Recently Added's order) by stat's
 * st_ctime, on FAT32 the directory entry's creation time, but by st_atime on exFAT cards, where
 * stat has no creation time; every read moves that, so a full update dated the whole library to
 * its own day (#170, #188). statx reports the creation stamp exFAT keeps (stock's kernel has the
 * mainline driver); the o32 syscall itself, as demo imports no statx. docs/internals.md has the
 * rest. ponytail: a file whose filesystem reports no stamp takes stock's date and drifts as
 * before. */
#ifndef PEQ_HOST
__asm__(".globl ringnav_statx\nringnav_statx:\nli $v0, 4366\nsyscall\njr $ra\nnop\n");
int ringnav_file_created(const char *path) {
    unsigned sx[64]; /* struct statx: stx_mask first, stx_btime.tv_sec at byte 80 */
    if (ringnav_statx(-100, path, 0, 0x800, sx) == 0 && (sx[0] & 0x800) && sx[20])
        return (int)sx[20];
    return stock_file_created_trampoline(path);
}
#endif
int coverflow_scan_folder(void *a, void *b) {
    return library_scan(stock_scan_folder_trampoline, a, b, 0);
}
int coverflow_delete_song(void *a, void *b) {
    return library_write(stock_delete_song_trampoline, a, b);
}

/* The queue menu resolves the live track list again after its dialog closes. */
void *coverflow_tracks(widget_t *page) {
    return page == cf.page && cf.screen == TRACKS ? cf.tracks : 0;
}

/* The live cover at the centre, an album's or a playlist's: never a Sort or All albums card, nor
 * with a screen change due */
static void *centred(widget_t *page, int playlists) {
    if (page != cf.page || cf.screen != COVERS || !cf.slide || cf.timer ||
        (cf.scoped == PLAYLISTS) != playlists)
        return 0;
    unsigned i = (unsigned)I(cf.slide, SLIDE_INDEX);
    return cf.albums && i < deque_size(cf.albums) ? deque_at(cf.albums, i) : 0;
}
void *coverflow_album(widget_t *page) { return centred(page, 0); }
/* The playlist a hold is on (navigation.c), its container record, a copy of the list's */
void *coverflow_playlist(widget_t *page) { return centred(page, 1); }

/* FNV-1a, shared with navigation.c */
unsigned hash_bytes(unsigned h, const unsigned char *s, unsigned n) {
    for (unsigned i = 0; i < n; ++i) h = (h ^ s[i]) * 16777619u;
    return h;
}

unsigned fnv(unsigned h, const unsigned char *s) {
    for (; s && *s; ++s) h = (h ^ *s) * 16777619u; /* hash_bytes' step, with no call a byte */
    return h * 16777619u; /* a separator, so "ab"+"c" and "a"+"bc" differ */
}

unsigned tags_key(const char *artist, const char *album) {
    return fnv(fnv(FNV_SEED, (const unsigned char *)artist), (const unsigned char *)album);
}

unsigned album_key(void *r) { return tags_key(P(r, REC_ARTIST), P(r, REC_ALBUM)); }

/* An album's artist as Artists sets it: with Album Artist (artist_type 1), its album artist tag
 * when set, so a compilation reads "Various Artists" or its compiler, not its last track's artist.
 */
static const char *cover_artist(void *r) {
    const char *aa = P(r, REC_ALBUM_ARTIST);
    return I(artist_type, 0) == 1 && aa && *aa ? aa : P(r, REC_ARTIST);
}

/* Track selection uses ringnav's existing position memory, keyed by this album; a playlist's has
 * none. */
unsigned coverflow_scope(widget_t *page) {
    return coverflow_tracks(page) && cf.scoped != PLAYLISTS
               ? album_key(deque_at(cf.albums, (unsigned)cf.album))
               : 0;
}

/* ART_DIR/<key>.jpg<suffix>; out holds at least 512 bytes. */
char *art_path(char *out, unsigned key, const char *suffix) {
    tk_snprintf(out, 512, ART_DIR "/%08x.jpg%s", key, suffix);
    return out;
}
/* name's key when it is "<key>.jpg" as art_path spells it: a cover or a "no art" marker. */
static int art_name(const char *name, unsigned *key) {
    *key = 0;
    for (int i = 0; i < 8; ++i) {
        unsigned c = (unsigned char)name[i];
        if (c >= '0' && c <= '9')
            *key = *key << 4 | (c - '0');
        else if (c >= 'a' && c <= 'f')
            *key = *key << 4 | (c - 'a' + 10);
        else
            return 0;
    }
    return !strcmp(name + 8, ".jpg");
}
/* qsort's order of unsigned keys (library_lists.c's and ratings.c's too) */
int key_cmp(const void *a, const void *b) {
    unsigned x = *(const unsigned *)a, y = *(const unsigned *)b;
    return x < y ? -1 : x > y;
}

/* The keys of ART_DIR's covers and markers, sorted, *n of them; 0 when the folder can't be read or
 * memory runs out. Read once an open rather than asked album by album: exFAT keeps no index, and
 * with the dentry cache cold (after a reboot) a lookup scans the folder from where the last one
 * ended, so in another order than the covers were built in (Random, a changed Sort) a lookup
 * scanned about half of it, and one for an album not built yet all of it. ponytail: a readdir
 * makes no dentries, so after a reboot a cover's first check, as it comes on screen, still
 * scans: one lookup a cover shown, not one an album at open. With Fast Navigation the half-copy
 * walk (coverflow_halves) still looks up each album's .half, and the file of each marker and of
 * each cover still waiting for a half, cold, once a boot. */
static unsigned *art_keys(unsigned *n) {
    unsigned size = 1024, key, *keys = 0;
    void *d = opendir(ART_DIR);
    *n = 0;
    if (d) keys = calloc(size, sizeof *keys);
    for (struct dirent *e; keys && (e = readdir(d));) {
        if (!art_name(e->d_name, &key)) continue;
        if (*n == size) {
            unsigned *more = realloc(keys, 2 * size * sizeof *keys);
            if (!more) {
                free(keys);
                keys = 0;
                break;
            }
            keys = more, size *= 2;
        }
        keys[(*n)++] = key;
    }
    if (d) closedir(d);
    if (keys) qsort(keys, *n, sizeof *keys, key_cmp);
    return keys;
}

/* The first of keys[0..n), sorted, not below key; n when none is (ratings.c's kept hearts). */
unsigned key_at(const unsigned *keys, unsigned n, unsigned key) {
    unsigned lo = 0, hi = n;
    while (lo < hi)
        if (keys[(lo + hi) / 2] < key)
            lo = (lo + hi) / 2 + 1;
        else
            hi = (lo + hi) / 2;
    return lo;
}
/* Whether key is in keys[0..n), sorted (library_lists.c's and ratings.c's too). */
int has_key(const unsigned *keys, unsigned n, unsigned key) {
    unsigned i = key_at(keys, n, key);
    return i < n && keys[i] == key;
}

/* path's size, -1 when it can't be opened */
long file_size(const char *path) {
    void *f = fopen(path, "rb");
    long size = f && !fseek(f, 0, 2) ? ftell(f) : -1;
    if (f) fclose(f);
    return size;
}

/* Runs that never reached ffmpeg's own exit, from any thread (counted atomically, so none is
 * lost); build_art and photos.c compare before and after. */
volatile unsigned ff_kills __attribute__((section(".scratch")));
/* Child pid's wait status, -1 when there is none to reap, what it ran taken from *left: the ms its
 * request (one picture, every ffmpeg tried for it) has left. One still running when that is spent
 * is killed (SIGKILL: status 9). Polled every 20 ms, radio_halt's way; the clock (time_now_ms,
 * stock's CLOCK_MONOTONIC) is read only once the child has not ended at the first look, and each
 * poll counts at least the 20 ms slept before it, so no clock makes the wait endless. A killed
 * child still not reaped after FF_GRACE_MS of polls (uninterruptible I/O on a failing card) is
 * given up as killed and left unreaped: a zombie once its I/O ends, the lesser harm than holding
 * the caller. Shared with system.c's logo and tidal.c's tagger. ponytail: those children are not
 * capped, one a request at most, each holding its memory while stuck and a zombie until demo
 * exits; a short list of held pids, reaped without blocking at each run, and no new run while it
 * is full, would lift that. */
int ff_reap(int pid, unsigned *left) {
    int status = -1, got, killed = 0;
    unsigned start = 0, polls = 0, ran = 0;
    while (pid > 0 && (got = waitpid(pid, &status, 1)) != pid) { /* WNOHANG */
        if (got < 0 && *__errno_location() != 4) {               /* not EINTR: none to reap */
            status = -1;
            break;
        }
        if (got < 0) continue;
        unsigned now = time_now_ms();
        if (!polls++) start = now;
        ran = now - start > 20 * (polls - 1) ? now - start : 20 * (polls - 1);
        if (killed && ++killed > FF_GRACE_MS / 20) {
            status = 9; /* killed, not yet dead: left unreaped */
            break;
        }
        if (!killed && ran >= *left) chapter_kill(pid, 9), killed = 1;
        sleep_ms(20);
    }
    if (polls) { /* the last sleep too */
        unsigned now = time_now_ms() - start;
        ran = now > 20 * polls ? now : 20 * polls;
    }
    *left = ran < *left ? *left - ran : 0;
    return status;
}

/* The wait for ffmpeg's child pid, writing tmp, which is renamed onto dst on success; shared with
 * playlist_art.c's 2x2. */
int ff_wait(int pid, const char *tmp, const char *dst, int *exited, unsigned *left) {
    int status = ff_reap(pid, left);
    /* WIFEXITED, less execl's failure (127: out of memory, as ffmpeg is stock's); never for -1 */
    *exited = !(status & 0x7f) && ((status >> 8) & 0xff) != 127;
    if (!*exited) __atomic_fetch_add(&ff_kills, 1, __ATOMIC_RELAXED);
    if (!status && file_size(tmp) > 0 && !rename(tmp, dst)) return 1;
    unlink(tmp);
    return 0;
}

/* Stock ffmpeg's first picture of src (an image, or an audio file's embedded one) fitted into w x h
 * as a JPEG at dst: what stock's decoder refuses (WebP, a PNG over 1 MB, a JPEG over 6 MB). Uses no
 * lock: it writes only dst.ff, then renames it onto dst. ffmpeg creates its output before decoding,
 * so a picture it can't decode leaves an empty file, even on exit 0, and a killed run a partial
 * one; either is removed and dst is left alone, as stock's caches take any file for art.
 * -xerror stops at a picture's first decode error rather than demuxing the rest of the file.
 * *exited: ffmpeg ran to its own exit (no refused fork, no kill), so a failure is the picture's.
 * With under a poll's 20 ms left no ffmpeg starts: a refused fork's failure, a kill's.
 * ponytail: a process per cover; a resident decoder if first builds drag. */
static int ff_run(const char *src, const char *dst, int w, int h, int *exited, unsigned *left) {
    char vf[80], tmp[1040];
    tk_snprintf(vf, sizeof(vf), "scale=%d:%d:force_original_aspect_ratio=decrease", w, h);
    tk_snprintf(tmp, sizeof(tmp), "%s.ff", dst);
    int pid = *left >= 20 ? fork() : -1; /* less than a poll's: spent */
    if (!pid) {
        child_oom_first(); /* its one picture can need tens of MB (#169) */
        execl(ART_FFMPEG, ART_FFMPEG, "-nostdin", "-v", "quiet", "-xerror", "-i", src, "-frames:v",
              "1", "-vf", vf, "-pix_fmt", "yuvj420p", "-q:v", "3", "-f", "mjpeg", "-y", tmp,
              (char *)0);
        child_exit(127);
    }
    return ff_wait(pid, tmp, dst, exited, left);
}

/* shared with playlist_art.c, for a playlist's own picture, which stock's decoder never sees */
int ff_thumb(const char *src, const char *dst, int w, int h, unsigned *left) {
    int exited;
    return ff_run(src, dst, w, h, &exited, left);
}

static unsigned be16(const unsigned char *p) { return p[0] << 8 | p[1]; }

#define PICTURE_PNG 1
#define PICTURE_JPEG 0xd8 /* a JPEG whose frame header wasn't found: its size is unknown */

/* path's picture size in *w and *h, read from its header; 0 when it isn't a picture we know, else
 * PICTURE_PNG, a JPEG's frame marker (0xc2: progressive) or PICTURE_JPEG. A PNG's size past 16 bits
 * reads as 65536. Magic bytes as toolsGetPictureInfo tells them; the JPEG's frame header is looked
 * for in its first 64 segments, a fill byte (0xff before a marker) counting as one. Shared with
 * addon.c. */
int picture_size(const char *path, int *w, int *h) {
    unsigned char b[24];
    void *f = fopen(path, "rb");
    int got = f && fread(b, 1, sizeof b, f) == sizeof b, kind = 0;
    if (got && b[0] == 0x89 && b[1] == 'P' && !memcmp(b + 12, "IHDR", 4)) { /* its width, height */
        kind = PICTURE_PNG;
        *w = be16(b + 16) ? 65536 : (int)be16(b + 18);
        *h = be16(b + 20) ? 65536 : (int)be16(b + 22);
    } else if (got && b[0] == 0xff && b[1] == 0xd8) {
        kind = PICTURE_JPEG;
        for (long at = 2, n = 0; n < 64 && !fseek(f, at, 0) && fread(b, 1, 9, f) == 9 &&
                                 b[0] == 0xff && b[1] != 0xda; /* image data follows */
             ++n, at += b[1] == 0xff ? 1 : 2 + be16(b + 2))
            if (b[1] >> 4 == 0xc && b[1] != 0xc4 && b[1] != 0xc8 && b[1] != 0xcc) {
                /* a frame header, SOF0 to SOF15: SOF2 is the Huffman progressive one */
                kind = b[1], *h = (int)be16(b + 5), *w = (int)be16(b + 7);
                break;
            }
    }
    if (f) fclose(f);
    return kind;
}

/* Whether stock's decoder would hold path's whole picture in demo, which the OOM killer would then
 * take (#216): a PNG over 1024 px either way (its reader, 0x5c91bc, expands the image with
 * png_read_png before its own 1024 px test) or a progressive JPEG over 1024 px (libjpeg keeps a
 * full-size coefficient buffer at any scale), and a JPEG it can't size, which may be one
 * (GHSA-w54x-mvfw-c7v3).
 * ponytail: only SOF2, as ffmpeg 4.2 decodes no arithmetic (SOF10) or hierarchical frames; a
 * progressive cover ffmpeg's -xerror rejects (cut short) no longer falls back to stock. */
static int big_picture(const char *path) {
    int w = 0, h = 0, kind = picture_size(path, &w, &h);
    return kind == PICTURE_JPEG ||
           ((kind == PICTURE_PNG || kind == 0xc2) && (w > 1024 || h > 1024));
}

/* stock's thumbnailer, under the lock every stock caller holds, else ffmpeg within *left (ff_reap);
 * shared with photos.c (PH_FF_WAIT_MS a photo) and spotify.c (UI_FF_WAIT_MS a track's art). A
 * picture stock would decode whole in demo goes to ffmpeg alone, whose child the kernel kills
 * first. */
int thumb_within(const char *src, const char *dst, int w, int h, unsigned *left) {
    int ok = 0, exited;
    if (!big_picture(src)) {
        pthread_mutex_lock((void *)parse_cover_mutex);
        ok = toolsThumbSpecCover(src, dst, w, h) == 1;
        pthread_mutex_unlock((void *)parse_cover_mutex);
    }
    return ok || (!access(src, 4) && ff_run(src, dst, w, h, &exited, left)); /* none if missing */
}
/* one picture of its own, FF_WAIT_MS */
int thumb(const char *src, const char *dst, int w, int h) {
    unsigned left = FF_WAIT_MS;
    return thumb_within(src, dst, w, h, &left);
}

/* Which albums share a folder with another album (job_t.shared), one byte per album; 0 without
 * memory. Albums with a path are sorted by folder (its FNV hash, then the folder itself, then the
 * album key), so each folder's albums sit together, and a folder holding two keys marks all of
 * them. A scan of every album per album here was albums squared on the UI thread, the likely
 * (inferred, not reproduced) cause of a big library's first open stalling past the watchdog. */
typedef struct {
    unsigned hash, len, key, idx;
    const char *path;
} folder_t;
static int folder_before(const void *a, const void *b) {
    const folder_t *x = a, *y = b;
    int c = x->hash != y->hash ? (x->hash < y->hash ? -1 : 1)
            : x->len != y->len ? (x->len < y->len ? -1 : 1)
                               : memcmp(x->path, y->path, x->len);
    return c ? c : (x->key > y->key) - (x->key < y->key);
}
/* noinline: test/patch.py calls it */
__attribute__((noinline)) static unsigned char *folders_shared(void *albums, unsigned count) {
    folder_t *v = calloc(count + 1, sizeof *v);
    unsigned char *shared = calloc(count + 1, 1);
    unsigned n = 0;
    for (unsigned i = 0; v && shared && i < count; ++i) {
        void *r = deque_at(albums, i);
        const char *p = P(r, REC_PATH), *s = p ? strrchr(p, '/') : 0;
        if (s)
            v[n++] = (folder_t){ hash_bytes(FNV_SEED, (const unsigned char *)p, s - p), s - p,
                                 album_key(r), i, p };
    }
    if (n) qsort(v, n, sizeof *v, folder_before);
    for (unsigned a = 0, b; a < n; a = b) {
        for (b = a + 1; b < n && v[b].hash == v[a].hash && v[b].len == v[a].len &&
                        !memcmp(v[b].path, v[a].path, v[a].len);
             ++b);
        for (unsigned k = a; v[a].key != v[b - 1].key && k < b; ++k) shared[v[k].idx] = 1;
    }
    if (!v) free(shared), shared = 0;
    free(v);
    return shared;
}

/* The cover and folder images beside track through fit (none when shared: a folder shared with
 * other albums, whose cover.jpg would be theirs too). */
static int beside_art(const char *track, const char *dst, int w, int h, int shared, unsigned *left,
                      int (*fit)(const char *, const char *, int, int, unsigned *)) {
    char src[1024];
    const char *slash = strrchr(track, '/');
    int folder = slash ? (int)(slash - track) : 0, ok = 0;
    static const char *const names[] = { "cover.jpg",  "folder.jpg", "cover.png",
                                         "folder.png", "cover.webp", "folder.webp" };
    for (unsigned i = 0; i < sizeof(names) / sizeof(*names) && !ok && !shared; ++i) {
        if (snprintf(src, sizeof(src), "%.*s/%s", folder, track, names[i]) >= (int)sizeof src)
            continue; /* cut: a prefix of the name, another file's at best */
        ok = !access(src, 4) && fit(src, dst, w, h, left);
    }
    return ok;
}

/* Whether Coverflow marked the album of the track the player parsed (g_play_id3_info, keyed as
 * Home's art is) empty: its build found no art for the album's track. */
static int marked_empty(const char *track) {
    const char *id3 = (const char *)g_play_id3_info;
    if (tk_strcmp(id3, track)) return 0;
    char art[512];
    return !file_size(art_path(art, tags_key(id3 + ID3_ARTIST, id3 + ID3_ALBUM), ""));
}

/* player_parsecover_thd's folder-image call, after its embedded art failed, under
 * g_playcover_mutex: what stock refuses (a PNG over 1 MB or palette/greyscale, WebP) goes to
 * ffmpeg, so Now Playing gets the art Coverflow shows. ff_thumb takes no lock, so Coverflow's
 * parse-then-play order cannot deadlock with it. The folder images cost a process only when one
 * exists; the embedded probe, a process for every track without art, is skipped for an album
 * Coverflow marked empty. ponytail: the marker is one track's verdict, so another disc's or a
 * same-named album's embedded-only WebP or large PNG shows no art here; a per-track probe cache
 * if that matters. */
int coverflow_player_cover(const char *track, const char *dst, int w, int h) {
    unsigned left = FF_WAIT_MS; /* the lock is held FF_WAIT_MS at most for every ffmpeg in all */
    return toolsGetExternCover(track, dst, w, h) == 1 ||
           beside_art(track, dst, w, h, 0, &left, ff_thumb) ||
           (!marked_empty(track) && ff_thumb(track, dst, w, h, &left));
}

/* parse_albumcovertask_thd's embedded-art calls (Albums grids; Folder view's folder and track
 * rows), made on stock's one cover thread under parse_cover_mutex: stock reads no Ogg picture, so
 * an .opus or .ogg track's goes to ffmpeg. The lock is dropped for ffmpeg, as the UI thread takes
 * it for Library's online thumbnails and Spotify's art: the call's paths are the thread's own, and
 * stock's fallback after it runs with the lock held again. The Albums grid's call (album) reads the
 * folder image first, which stock would only after it, so an Ogg album whose art is a cover.jpg
 * costs no process; that also orders Ogg art as Coverflow does. Stock caches only a hit, so a track
 * ffmpeg found no picture in is remembered (not one gone with the card, nor a refused fork or a
 * killed ffmpeg). ponytail: 1024 misses until a reboot, oldest overwritten; a picture since added
 * to a track shows after a reboot. */
static int grid_cover(const char *track, const char *dst, int w, int h, int album) {
    static unsigned *miss __attribute__((section(".scratch"))),
        n __attribute__((section(".scratch")));
    const char *dot = strrchr(track, '.');
    if (toolsGetAlbumCover(track, dst, w, h) == 1) return 1;
    if (!dot || (strcasecmp(dot, ".opus") && strcasecmp(dot, ".ogg"))) return 0;
    unsigned key = fnv(FNV_SEED, (const unsigned char *)track);
    if (!miss) miss = calloc(1024, sizeof(*miss)); /* heap, as the scratch page is nearly full */
    for (unsigned i = 0; miss && i < n && i < 1024; ++i)
        if (miss[i] == key) return 0;
    if (album && toolsGetExternCover(track, dst, w, h) == 1) return 1;
    pthread_mutex_unlock((void *)parse_cover_mutex);
    unsigned left = FF_WAIT_MS;
    int exited, ok = ff_run(track, dst, w, h, &exited, &left);
    pthread_mutex_lock((void *)parse_cover_mutex);
    if (!ok && exited && miss && !access(track, 4)) miss[n++ % 1024] = key;
    return ok;
}

/* toolsGetAlbumCover's entry, so every embedded-art read: player_parsecover_thd's Now Playing art,
 * the GRID_COVER calls and build_art. libtag_c's taglib_album_picture gives an .ogg to
 * get_oggfile_albumpic, XiphComment::pictureList after TagLib's whole parse, about 4 times the
 * comment header (docs/internals.md#oversized-ogg-tags). One over OGG_TAGS_MAX gets none from
 * stock, so its caller's fallback (coverflow_player_cover, grid_cover, build_art) hands it to
 * ffmpeg, which the kernel kills before demo. Stock reads no .opus or .oga picture, so those are
 * not measured.
 * Stock's body writes the picture to /tmp/.tmp_picture, decodes that file and removes it, and its
 * two cover threads come here under a lock each (parse_albumcovertask_thd parse_cover_mutex,
 * player_parsecover_thd g_playcover_mutex): a list's cover read while a track's began could
 * decode the other's picture, half of each, or find the file gone. So the body runs under a lock
 * of its own, the last any caller takes (album_art holds both of stock's first): it nests with
 * none. */
#ifndef PEQ_HOST
int ringnav_album_cover(const char *track, const char *dst, int w, int h) {
    static int lock[6] __attribute__((section(".scratch"))); /* MIPS glibc's zeroed mutex */
    const char *dot = strrchr(track, '.');
    if (dot && !strcasecmp(dot, ".ogg") && ogg_tags(track, 0)) return 0;
    pthread_mutex_lock(lock);
    int ok = stock_album_cover_trampoline(track, dst, w, h);
    pthread_mutex_unlock(lock);
    return ok;
}

/* Stock's three libpng routines call _setjmp and never test what it returns: the reader for an
 * embedded PNG (0x5c91bc, under toolsGetAlbumCover), and toolsGrayPngConvRgbPng (0x5cb7b4), which
 * toolsGetExternCover gives every PNG cover file of up to 1 MB beside the music, at its read and
 * at its write of a gray one as RGB. A libpng error (a file cut short or damaged, a full card)
 * longjmps there with 1, and stock went on as if for the first time: png_init_io, the read, the
 * same error, forever, each round a line on stderr, which is a file in RAM
 * (docs/internals.md#png-errors). Each jalr png_init_io after a _setjmp comes to a guard ($v0
 * still _setjmp's, $t9 png_init_io, the call's own return in $ra): 0 goes on to png_init_io,
 * anything else to one of stock's own endings in that routine (patch/offsets.inc), which frees
 * what it took and returns without a picture. */
#define PNG_GUARD(name, ending)                                                                    \
    __asm__(".globl " #name "\n.set push\n.set noreorder\n" #name ":\n"                            \
            "beqz $v0, 1f\nnop\nli $t9, " STR(ending) "\n1: jr $t9\nnop\n.set pop\n")
PNG_GUARD(png_read_guard, PNG_READ_FAIL);
PNG_GUARD(png_rgb_guard, PNG_RGB_FAIL);
/* toolsGrayPngConvRgbPng's read has no ending that frees the rows it allocates before
 * png_read_image (the array at 0x4c($sp), one row for each line of the height at 0x54($sp)):
 * all of them are there once the array is, and no libpng call that can fail comes between. The
 * guard clears the array's slot on the way in, and frees them here on an error. */
void png_rows_free(void **rows, int n);
void png_rows_free(void **rows, int n) {
    if (!rows) return;
    while (n-- > 0) free(rows[n]);
    free(rows);
}
__asm__(".globl png_gray_guard\n.set push\n.set noreorder\npng_gray_guard:\n"
        "bnez $v0, 1f\nnop\njr $t9\nsw $zero, 0x4c($sp)\n"
        "1: lw $a0, 0x4c($sp)\nlw $a1, 0x54($sp)\n"
        "li $ra, " STR(PNG_GRAY_FAIL) "\nj png_rows_free\nnop\n.set pop\n");
#endif

int coverflow_grid_cover(const char *track, const char *dst, int w, int h) {
    return grid_cover(track, dst, w, h, 0);
}

int coverflow_album_cover(const char *track, const char *dst, int w, int h) {
    return grid_cover(track, dst, w, h, 1);
}

/* Folder view's folder row: stock tries the folder's songs in directory order, the order they
 * were copied to the card, and keeps the first one's embedded art, so an album copied out of
 * order showed a later song's cover. The folder's first song by name, as Folder view lists it,
 * is tried first (not a dot file: a Mac's ._ copies sort first). Stock calls once a song until
 * one has art, so the folder's first song, and whether it had none, are kept for the walk's
 * next call; a hit ends the walk, and the next one lists the folder again. ponytail: only songs
 * with the extension of stock's are compared, by strcasecmp rather than the list's own
 * comparator; a folder with no art at all keeps its listing until another folder is shown. */
int coverflow_folder_cover(const char *track, const char *dst, int w, int h) {
    static struct {
        char dir[512], first[512];
        int bare; /* first has no art */
    } *f __attribute__((section(".scratch")));
    const char *slash = strrchr(track, '/'), *ext = strrchr(track, '.');
    unsigned n = slash ? (unsigned)(slash - track) : 0;
    if (!f) f = calloc(1, sizeof *f); /* heap, as the scratch page is nearly full */
    if (!f || !n || n >= sizeof f->dir || !ext || ext < slash)
        return grid_cover(track, dst, w, h, 0);
    if (memcmp(f->dir, track, n) || f->dir[n]) {
        char low[256] = "";
        memcpy(f->dir, track, n), f->dir[n] = 0, f->first[0] = 0, f->bare = 0;
        void *d = opendir(f->dir);
        for (struct dirent *e; d && (e = readdir(d));) {
            const char *x = strrchr(e->d_name, '.');
            if ((e->d_type == 8 || !e->d_type) && e->d_name[0] != '.' && x && !strcasecmp(x, ext) &&
                (!low[0] || strcasecmp(e->d_name, low) < 0))
                tk_snprintf(low, sizeof low, "%s", e->d_name);
        }
        if (d) closedir(d);
        if (low[0] &&
            tk_snprintf(f->first, sizeof f->first, "%s/%s", f->dir, low) >= (int)sizeof f->first)
            f->first[0] = 0; /* too long: stock's song alone */
    }
    if (f->first[0] && !f->bare && grid_cover(f->first, dst, w, h, 0)) return f->dir[0] = 0, 1;
    f->bare = 1;
    if (!strcmp(f->first, track) || !grid_cover(track, dst, w, h, 0)) return 0;
    return f->dir[0] = 0, 1;
}

/* A track's album art at dst, ART_SIZE: embedded art, then beside_art, then ffmpeg's read of the
 * embedded art, last as it costs a process for every album without art; shared with
 * playlist_art.c. */
int album_art(const char *track, const char *dst, int shared, unsigned *left) {
    /* toolsGetAlbumCover goes through the shared /tmp/.tmp_picture, which stock guards with
     * either lock (parse_albumcovertask_thd, player_parsecover_thd); hold both, as before
     * ringnav_album_cover had its own for the file. Stock never nests them, so this order
     * cannot deadlock. */
    pthread_mutex_lock((void *)parse_cover_mutex);
    pthread_mutex_lock((void *)g_playcover_mutex);
    int ok = toolsGetAlbumCover(track, dst, ART_SIZE, ART_SIZE) == 1;
    pthread_mutex_unlock((void *)g_playcover_mutex);
    pthread_mutex_unlock((void *)parse_cover_mutex);
    return ok || beside_art(track, dst, ART_SIZE, ART_SIZE, shared, left, thumb_within) ||
           ff_thumb(track, dst, ART_SIZE, ART_SIZE, left);
}

/* head and track appended to the card's q2-crash.log, synced (art_strike says why) */
static void crash_log(const char *head, const char *track) {
    void *f = fopen(CRASH_LOG, "a");
    if (f) fputs(head, f), fputs(track, f), fputs("\n", f), fflush(f), fsync(fileno(f)), fclose(f);
}

/* One album's art, written to .tmp and renamed. An empty file marks "no art", so the placeholder
 * shows and the album is not retried until Refresh Cover Flow; a run ffmpeg did not finish leaves
 * none, and with Log Failed Artwork on, its track in q2-crash.log, at every open.
 * ponytail: an album whose ffmpeg is killed every time costs one kill per open; ff_kills is any
 * thread's, so the log can name an album whose picture was fine (a per-run flag from ff_thumb if
 * that misleads). */
static void build_art(const job_t *j) {
    char dst[512], tmp[512];
    if (access(j->track, 0)) return; /* storage gone: no marker, the next open retries */
    art_path(dst, j->key, "");
    art_path(tmp, j->key, ".tmp");
    unsigned kills = ff_kills, left = FF_WAIT_MS; /* the album's every ffmpeg, so a join's wait */
    if (album_art(j->track, tmp, j->shared, &left) && !rename(tmp, dst)) return;
    unlink(tmp);
    if (cf.cancel) return; /* stopped mid-album: no verdict, the next open retries */
    /* No marker when an ffmpeg run meanwhile never reached its own exit (a refused fork, or killed:
     * the kernel takes it first when memory runs out, #169; another thread's run counts too, a
     * retry at worst) or storage is gone: the next open retries. */
    if (kills != ff_kills) {
        if (pod_value(POD_CF_ART_LOG) && !access(j->track, 0))
            crash_log("== cover flow art stopped\n", j->track);
        return;
    }
    if (access(j->track, 0)) return;
    void *f = fopen(dst, "w");
    if (f) fclose(f);
}

/* note: the key and track of the album a worker is on, struck at its next start if this build
 * never ends; synced, see art_strike. Shared with playlist_art.c. */
void art_note(const char *note, unsigned key, const char *track) {
    void *f = fopen(note, "wb");
    if (f) {
        fwrite(&key, sizeof key, 1, f);
        fwrite(track, strlen(track), 1, f);
        fflush(f), fsync(fileno(f)), fclose(f);
    }
}

static unsigned art_counts[2]; /* crash_note's, every 50th album */
static void *worker(void *unused) {
    while (cf.done < cf.total && !cf.cancel) {
        crash_note(cf.jobs[cf.done].track, "/tmp/q2-art-file", "/tmp/q2-art.log", 50, art_counts);
        art_note(BUILDING, cf.jobs[cf.done].key, cf.jobs[cf.done].track);
        if (cf.cancel) break; /* a clean end since the loop's head: its note goes with the exit */
        build_art(&cf.jobs[cf.done]);
        ++cf.done;
    }
    unlink(BUILDING);
    return 0;
}

/* The album the last build never finished, the key in file (BUILDING, or playlist_art.c's
 * PL_BUILDING): demo died on it, or hung on it until the watchdog restarted the Q2, and nothing
 * marked it, so every open would try it again and end the same way. It takes the "no art" marker
 * (unless its cover is there: a death between the rename and the next note) until Refresh Cover
 * Flow. A clean end mid-build removes the note (coverflow_clean_end), as a power-off is no album's
 * fault. The note is synced in place, a sync per album, and not through a rename, whose directory
 * write a reset could lose: the restart it must outlive is the
 * watchdog's, demo still alive and nothing flushed, with no "last art" line, so the note carries
 * the track and the strike appends it to the card's q2-crash.log, that restart's own by now (the
 * boot hook moved it there). A torn note reads short and strikes nothing, or names part of a path.
 * ponytail: the battery running out mid-build strikes an innocent album; Refresh puts it back. */
void art_strike(const char *file) {
    struct {
        unsigned key;
        char track[512];
    } note = { 0 };
    char path[512];
    void *f = fopen(file, "rb");
    unsigned got = f ? fread(&note, 1, sizeof note - 1, f) : 0;
    if (f) fclose(f);
    if (got >= sizeof note.key && access(art_path(path, note.key, ""), 0)) {
        if ((f = fopen(path, "w"))) fclose(f);
        crash_log("== cover flow skipped\n", note.track);
    }
    unlink(file);
}
/* A clean end (power-off, Restart, an update, a takeover): the worker stops after the album it is
 * on, writing no note for the next, which the kill that follows would leave for art_strike, and
 * this one's goes; playlist_art.c's worker too. */
void coverflow_clean_end(void) {
    cf.cancel = 1;
    unlink(BUILDING);
    playlist_art_clean_end();
}

/* A running worker cancelled and joined, and its poll timer stopped; 1 when one ran. Shared with
 * photos.c. */
int worker_stop(unsigned long thread, int *running, volatile int *cancel, unsigned *timer) {
    int ran = *running;
    if (ran) {
        *cancel = 1;
        pthread_join(thread, 0);
        *running = 0;
    }
    stop_timer(timer);
    return ran;
}

/* Whether dir's file system has mb MB free and pct percent of its size free (statfs, MIPS o32
 * layout: f_bsize is word 1, f_blocks word 3, f_bavail word 7). */
int card_room(const char *dir, unsigned mb, unsigned pct) {
    unsigned fs[32] = { 0 };
    if (statfs(dir, fs)) return 0;
    unsigned long long room = (unsigned long long)fs[7] * fs[1];
    return room >= (unsigned long long)mb << 20 &&
           room * 100 >= (unsigned long long)fs[3] * fs[1] * pct;
}
/* Whether dir's file system has MIN_FREE_MB free; shared with photos.c. */
int card_space(const char *dir) { return card_room(dir, MIN_FREE_MB, 0); }

/* Cancel stops after the current album; finished thumbnails stay, so the next open resumes. */
static void stop(void) {
    worker_stop(cf.thread, &cf.running, &cf.cancel, &cf.timer);
    for (int i = 0; i < cf.total; ++i) free(cf.jobs[i].track);
    free(cf.jobs);
    cf.jobs = 0;
    cf.total = cf.done = 0;
}

static void fx_close(void);

/* A playlist's rows whose file is gone (a moved or renamed file's row, which stock's playlist table
 * keeps), one flag a row of cf.tracks, read once as its songs load (to_tracks): marked Missing and
 * left out of the queue a row plays. 0 for an album's tracks, or with no memory for it. */
static unsigned char *gone __attribute__((section(".scratch")));

static void drop(void) {
    land_drop(); /* its shelf is fx.frame */
    stop();
    fx_close();
    if (cf.tracks) deque_destroy(cf.tracks);
    cf.tracks = 0;
    free(gone), gone = 0;
}

/* The Year sort's years, 0 undated, album by album as years_of (the library's sorted() list) has
 * them. */
static unsigned short *years;
static void *years_of;
static void drop_albums(void) {
    if (cf.albums && cf.albums != cf.stock) deque_destroy(cf.albums);
    if (cf.stock) deque_destroy(cf.stock);
    cf.albums = cf.stock = 0;
    free(years), years = 0, years_of = 0; /* they go with their list */
}

/* A stock library query run into the caller's deque, the staging pointer on it so it leaves no
 * trace. No copies: two of a 47,000-song library's rows got demo OOM-killed, with 128 MB and no
 * swap. Stock writes the pointer only at init and reads it afresh at each use; every caller is on
 * the UI thread, as an overlap could leave the pointer on a deque its owner destroyed. */
int staged_into(void *into, int (*query)(void *), void *arg) {
    void *dir = P(tools_pdeq_directory, 0);
    P(tools_pdeq_directory, 0) = into;
    int n = query(arg);
    P(tools_pdeq_directory, 0) = dir;
    return n;
}

/* An empty song list: stock's stSongInfo deque, made and initialised. */
void *song_list(void) {
    void *d = _create_deque("stSongInfo");
    deque_init(d);
    return d;
}

/* Its rows (*count its result) in a deque of their own; shared with queue_menu.c. */
void *staged(int (*query)(void *), void *arg, int *count) {
    void *out = song_list();
    *count = staged_into(out, query, arg);
    return out;
}

/* getAllAlbum, as load_localclass_list 0xf003 runs it, or the album's getMusicByAlbum, as its row
 * opens it. Stock order, including the trailing "Unknown Album" (id -1) row. */
static int albums(void *album) {
    return album ? getMusicByAlbum(I(album, REC_ID) == -1 ? (const char *)0 : P(album, REC_ALBUM))
                 : getAllAlbum();
}

/* p's folder length; with disc, a CD1, Disc 2 or Disk_03 folder (cd/disc/disk, case aside, an
 * optional space, _ or -, digits) is its parent's, so a multi-disc album is one. */
unsigned album_dir(const char *p, int disc) {
    const char *e = strrchr(p, '/');
    unsigned n = e ? (unsigned)(e - p) : 0, i = n;
    while (disc && i && p[i - 1] >= '0' && p[i - 1] <= '9') --i;
    if (i == n) return n;
    i -= i && (p[i - 1] == ' ' || p[i - 1] == '_' || p[i - 1] == '-');
    if (i >= 3 && p[i - 3] == '/' && !strncasecmp(p + i - 2, "cd", 2)) return i - 3;
    if (i >= 5 && p[i - 5] == '/' && !strncasecmp(p + i - 4, "dis", 3) &&
        ((p[i - 1] | 32) == 'c' || (p[i - 1] | 32) == 'k'))
        return i - 5;
    return n;
}
static int dir_cmp(void *a, void *b, int disc) {
    const char *pa = P(a, REC_PATH) ? P(a, REC_PATH) : "",
               *pb = P(b, REC_PATH) ? P(b, REC_PATH) : "";
    unsigned na = album_dir(pa, disc), nb = album_dir(pb, disc);
    int d = memcmp(pa, pb, na < nb ? na : nb);
    return d ? d : na < nb ? -1 : na != nb;
}
/* Albums apart, as split groups them: the name, then the album artist, else the folder (disc
 * folders as one), ASCII case aside but the folder's, so a compilation stays one album; tagged
 * names first. Shuffle Folders' folder_cmp keeps disc folders apart. Both shared with playback.c.
 */
int folder_cmp(void *a, void *b) { return dir_cmp(a, b, 0); }
int album_cmp(void *a, void *b) {
    const char *x = P(a, REC_ALBUM), *y = P(b, REC_ALBUM);
    int tx = x && *x, d = (y && *y) - tx;
    if (d || (tx && (d = strcasecmp(x, y)))) return d;
    x = P(a, REC_ALBUM_ARTIST), y = P(b, REC_ALBUM_ARTIST);
    int ax = x && *x, ay = y && *y;
    if (tx && (ax || ay)) return ay != ax ? ay - ax : strcasecmp(x, y);
    return dir_cmp(a, b, 1);
}
/* r's album as album_cmp tells it apart, hashed for ratings.c's album ratings: the name and the
 * album artist, else the folder (disc folders as one), ASCII case aside but the folder's; the
 * Unknown card is one album. Never 0. */
unsigned fnv_lower(unsigned h, const char *s) { /* and tag_split.c's */
    for (; s && *s; ++s) {
        unsigned char c = (unsigned char)*s;
        c += (unsigned char)((unsigned)(c - 'A') < 26u) * 32;
        h = (h ^ c) * 16777619u; /* fnv's step */
    }
    return h * 16777619u;
}
/* The same from the album, album artist and path alone; shared with playlist_art.c. */
unsigned album_ident(const char *x, const char *y, const char *p) {
    unsigned h = fnv_lower(FNV_SEED, x);
    p = p ? p : "";
    h = x && *x && y && *y ? fnv_lower(h, y)
                           : hash_bytes(h, (const unsigned char *)p, album_dir(p, 1)) * 16777619u;
    return h | !h;
}
unsigned album_id(void *r) {
    unsigned unknown = fnv(FNV_SEED, (const unsigned char *)"?");
    if (I(r, REC_ID) == -1) return unknown | !unknown;
    return album_ident(P(r, REC_ALBUM), P(r, REC_ALBUM_ARTIST), P(r, REC_PATH));
}
/* An artist's name, ASCII case aside, hashed for ratings.c's artist ratings; 0 for no name. */
unsigned artist_id(const char *name) {
    unsigned h = fnv_lower(FNV_SEED, name);
    return name && *name ? h | !h : 0;
}

/* Sort, Cover Flow settings' Sort and the rated albums' card
 * (docs/internals.md#coverflow-sort): Album is the stock order;
 * Artist sorts by artist without a leading article, as every library list does (ringnav_sort_key),
 * then year, then album; Year in Playback settings' Year order (year_sql), undated last; Recently
 * Added by the newest song's time_create; Most Played by the album's listens (library_lists.c
 * album_plays); Random by playback.c's rand_below, reshuffled whenever the list is rebuilt. Ties
 * keep the stock order, and the Unknown row stays last. Ranks come from ALBUM_SQL with another
 * ORDER BY (toolsQueryDbTable without its name sort), matched back to the rows by album_cmp. */
#define SORT_FILE PEQ_ROOT "/mnt/data/ringnav-coversort"
/* The rated albums' Sort: most hearts first, Album, Artist, Year, then Most Played. */
#define RATED_SORT_FILE PEQ_ROOT "/mnt/data/ringnav-ratedsort"
static const unsigned char rated_sorts[] = { SORT_RATING, SORT_ALBUM, SORT_ARTIST, SORT_YEAR,
                                             SORT_PLAYED };
/* The library's Sort: Year after Artist; saved values are the enum's. */
static const unsigned char all_sorts[] = { SORT_ALBUM, SORT_ARTIST, SORT_YEAR,
                                           SORT_ADDED, SORT_PLAYED, SORT_RANDOM };
#define ALBUM_SQL "select id,album,songer," ALBUM_TRACK ",albumsonger from songtable" ALBUM_GROUP
#define MUSIC_ALBUM_SQL                                                                            \
    "select case when ifnull(album,'')='' then -1 else id end,"                                    \
    "case when ifnull(album,'')='' then 'Unknown Album' else album end,"                           \
    "songer," ALBUM_TRACK ",albumsonger from songtable where " MUSIC_WHERE ALBUM_GROUP
#define SORT_SQL ALBUM_SQL " order by "
/* ALBUM_SQL with each album's year after (split_row's REC_YEAR), by date, undated last. */
#define YEAR_SQL                                                                                   \
    "select id,album,songer," ALBUM_TRACK ",albumsonger," ALBUM_YEAR " from songtable" ALBUM_GROUP \
    " order by " ALBUM_YEAR "=0," ALBUM_DATE
/* Albums by year, Playback settings' Year order (navigation.c): newest or oldest first, undated
 * last. */
static const char *year_sql(void) {
    return pod_value(POD_YEAR_OLD) ? YEAR_SQL ",album COLLATE NOCASE"
                                   : YEAR_SQL " desc,album COLLATE NOCASE";
}
static const char *const sort_names[] = {
    N_("Sort: Album"),       N_("Sort: Artist"), N_("Sort: Recently Added"),
    N_("Sort: Most Played"), N_("Sort: Random"), N_("Sort: Rating"),
    N_("Sort: Year")
};
const char *sort_text(int sort) { return tr(sort_names[sort]); } /* "Sort: Album" */
/* The page's own orders. */
static const unsigned char *page_sorts(unsigned *n) {
    *n = cf.scoped ? sizeof rated_sorts : sizeof all_sorts;
    return cf.scoped ? rated_sorts : all_sorts;
}
/* The order step after cf.sort (dir 1), or cf.sort itself (0), in the page's own orders; an
 * order not among them is the first (Album, or the rated albums' Rating). */
static int sort_next(int dir) {
    unsigned n, i = 0;
    const unsigned char *o = page_sorts(&n);
    while (i < n && o[i] != cf.sort) ++i;
    return i == n ? o[0] : o[(i + (unsigned)dir) % n];
}
extern void album_plays(int (*album_of)(void *), unsigned *sum);
extern int rate_kept(int album, unsigned key); /* ratings.c: an album's kept hearts */
#define ARTIST_KEY 96

/* Unicode 16.0.0 number, punctuation and separator ranges. */
static const unsigned initial_misc[][2] = {
    /* clang-format off */
    { 0xa0, 0xa1 },
    { 0xa7, 0xa7 },
    { 0xab, 0xab },
    { 0xb2, 0xb3 },
    { 0xb6, 0xb7 },
    { 0xb9, 0xb9 },
    { 0xbb, 0xbf },
    { 0x37e, 0x37e },
    { 0x387, 0x387 },
    { 0x55a, 0x55f },
    { 0x589, 0x58a },
    { 0x5be, 0x5be },
    { 0x5c0, 0x5c0 },
    { 0x5c3, 0x5c3 },
    { 0x5c6, 0x5c6 },
    { 0x5f3, 0x5f4 },
    { 0x609, 0x60a },
    { 0x60c, 0x60d },
    { 0x61b, 0x61b },
    { 0x61d, 0x61f },
    { 0x660, 0x66d },
    { 0x6d4, 0x6d4 },
    { 0x6f0, 0x6f9 },
    { 0x700, 0x70d },
    { 0x7c0, 0x7c9 },
    { 0x7f7, 0x7f9 },
    { 0x830, 0x83e },
    { 0x85e, 0x85e },
    { 0x964, 0x970 },
    { 0x9e6, 0x9ef },
    { 0x9f4, 0x9f9 },
    { 0x9fd, 0x9fd },
    { 0xa66, 0xa6f },
    { 0xa76, 0xa76 },
    { 0xae6, 0xaf0 },
    { 0xb66, 0xb6f },
    { 0xb72, 0xb77 },
    { 0xbe6, 0xbf2 },
    { 0xc66, 0xc6f },
    { 0xc77, 0xc7e },
    { 0xc84, 0xc84 },
    { 0xce6, 0xcef },
    { 0xd58, 0xd5e },
    { 0xd66, 0xd78 },
    { 0xde6, 0xdef },
    { 0xdf4, 0xdf4 },
    { 0xe4f, 0xe5b },
    { 0xed0, 0xed9 },
    { 0xf04, 0xf12 },
    { 0xf14, 0xf14 },
    { 0xf20, 0xf33 },
    { 0xf3a, 0xf3d },
    { 0xf85, 0xf85 },
    { 0xfd0, 0xfd4 },
    { 0xfd9, 0xfda },
    { 0x1040, 0x104f },
    { 0x1090, 0x1099 },
    { 0x10fb, 0x10fb },
    { 0x1360, 0x137c },
    { 0x1400, 0x1400 },
    { 0x166e, 0x166e },
    { 0x1680, 0x1680 },
    { 0x169b, 0x169c },
    { 0x16eb, 0x16f0 },
    { 0x1735, 0x1736 },
    { 0x17d4, 0x17d6 },
    { 0x17d8, 0x17da },
    { 0x17e0, 0x17e9 },
    { 0x17f0, 0x17f9 },
    { 0x1800, 0x180a },
    { 0x1810, 0x1819 },
    { 0x1944, 0x194f },
    { 0x19d0, 0x19da },
    { 0x1a1e, 0x1a1f },
    { 0x1a80, 0x1a89 },
    { 0x1a90, 0x1a99 },
    { 0x1aa0, 0x1aa6 },
    { 0x1aa8, 0x1aad },
    { 0x1b4e, 0x1b60 },
    { 0x1b7d, 0x1b7f },
    { 0x1bb0, 0x1bb9 },
    { 0x1bfc, 0x1bff },
    { 0x1c3b, 0x1c49 },
    { 0x1c50, 0x1c59 },
    { 0x1c7e, 0x1c7f },
    { 0x1cc0, 0x1cc7 },
    { 0x1cd3, 0x1cd3 },
    { 0x2000, 0x200a },
    { 0x2010, 0x2029 },
    { 0x202f, 0x2043 },
    { 0x2045, 0x2051 },
    { 0x2053, 0x205f },
    { 0x2070, 0x2070 },
    { 0x2074, 0x2079 },
    { 0x207d, 0x207e },
    { 0x2080, 0x2089 },
    { 0x208d, 0x208e },
    { 0x2150, 0x2182 },
    { 0x2185, 0x2189 },
    { 0x2308, 0x230b },
    { 0x2329, 0x232a },
    { 0x2460, 0x249b },
    { 0x24ea, 0x24ff },
    { 0x2768, 0x2793 },
    { 0x27c5, 0x27c6 },
    { 0x27e6, 0x27ef },
    { 0x2983, 0x2998 },
    { 0x29d8, 0x29db },
    { 0x29fc, 0x29fd },
    { 0x2cf9, 0x2cff },
    { 0x2d70, 0x2d70 },
    { 0x2e00, 0x2e2e },
    { 0x2e30, 0x2e4f },
    { 0x2e52, 0x2e5d },
    { 0x3000, 0x3003 },
    { 0x3007, 0x3011 },
    { 0x3014, 0x301f },
    { 0x3021, 0x3029 },
    { 0x3030, 0x3030 },
    { 0x3038, 0x303a },
    { 0x303d, 0x303d },
    { 0x30a0, 0x30a0 },
    { 0x30fb, 0x30fb },
    { 0x3192, 0x3195 },
    { 0x3220, 0x3229 },
    { 0x3248, 0x324f },
    { 0x3251, 0x325f },
    { 0x3280, 0x3289 },
    { 0x32b1, 0x32bf },
    { 0xa4fe, 0xa4ff },
    { 0xa60d, 0xa60f },
    { 0xa620, 0xa629 },
    { 0xa673, 0xa673 },
    { 0xa67e, 0xa67e },
    { 0xa6e6, 0xa6ef },
    { 0xa6f2, 0xa6f7 },
    { 0xa830, 0xa835 },
    { 0xa874, 0xa877 },
    { 0xa8ce, 0xa8d9 },
    { 0xa8f8, 0xa8fa },
    { 0xa8fc, 0xa8fc },
    { 0xa900, 0xa909 },
    { 0xa92e, 0xa92f },
    { 0xa95f, 0xa95f },
    { 0xa9c1, 0xa9cd },
    { 0xa9d0, 0xa9d9 },
    { 0xa9de, 0xa9df },
    { 0xa9f0, 0xa9f9 },
    { 0xaa50, 0xaa59 },
    { 0xaa5c, 0xaa5f },
    { 0xaade, 0xaadf },
    { 0xaaf0, 0xaaf1 },
    { 0xabeb, 0xabeb },
    { 0xabf0, 0xabf9 },
    { 0xfd3e, 0xfd3f },
    { 0xfe10, 0xfe19 },
    { 0xfe30, 0xfe52 },
    { 0xfe54, 0xfe61 },
    { 0xfe63, 0xfe63 },
    { 0xfe68, 0xfe68 },
    { 0xfe6a, 0xfe6b },
    { 0xff01, 0xff03 },
    { 0xff05, 0xff0a },
    { 0xff0c, 0xff1b },
    { 0xff1f, 0xff20 },
    { 0xff3b, 0xff3d },
    { 0xff3f, 0xff3f },
    { 0xff5b, 0xff5b },
    { 0xff5d, 0xff5d },
    { 0xff5f, 0xff65 },
    { 0x10100, 0x10102 },
    { 0x10107, 0x10133 },
    { 0x10140, 0x10178 },
    { 0x1018a, 0x1018b },
    { 0x102e1, 0x102fb },
    { 0x10320, 0x10323 },
    { 0x10341, 0x10341 },
    { 0x1034a, 0x1034a },
    { 0x1039f, 0x1039f },
    { 0x103d0, 0x103d5 },
    { 0x104a0, 0x104a9 },
    { 0x1056f, 0x1056f },
    { 0x10857, 0x1085f },
    { 0x10879, 0x1087f },
    { 0x108a7, 0x108af },
    { 0x108fb, 0x108ff },
    { 0x10916, 0x1091b },
    { 0x1091f, 0x1091f },
    { 0x1093f, 0x1093f },
    { 0x109bc, 0x109bd },
    { 0x109c0, 0x109cf },
    { 0x109d2, 0x109ff },
    { 0x10a40, 0x10a48 },
    { 0x10a50, 0x10a58 },
    { 0x10a7d, 0x10a7f },
    { 0x10a9d, 0x10a9f },
    { 0x10aeb, 0x10af6 },
    { 0x10b39, 0x10b3f },
    { 0x10b58, 0x10b5f },
    { 0x10b78, 0x10b7f },
    { 0x10b99, 0x10b9c },
    { 0x10ba9, 0x10baf },
    { 0x10cfa, 0x10cff },
    { 0x10d30, 0x10d39 },
    { 0x10d40, 0x10d49 },
    { 0x10d6e, 0x10d6e },
    { 0x10e60, 0x10e7e },
    { 0x10ead, 0x10ead },
    { 0x10f1d, 0x10f26 },
    { 0x10f51, 0x10f59 },
    { 0x10f86, 0x10f89 },
    { 0x10fc5, 0x10fcb },
    { 0x11047, 0x1104d },
    { 0x11052, 0x1106f },
    { 0x110bb, 0x110bc },
    { 0x110be, 0x110c1 },
    { 0x110f0, 0x110f9 },
    { 0x11136, 0x11143 },
    { 0x11174, 0x11175 },
    { 0x111c5, 0x111c8 },
    { 0x111cd, 0x111cd },
    { 0x111d0, 0x111d9 },
    { 0x111db, 0x111db },
    { 0x111dd, 0x111df },
    { 0x111e1, 0x111f4 },
    { 0x11238, 0x1123d },
    { 0x112a9, 0x112a9 },
    { 0x112f0, 0x112f9 },
    { 0x113d4, 0x113d5 },
    { 0x113d7, 0x113d8 },
    { 0x1144b, 0x1145b },
    { 0x1145d, 0x1145d },
    { 0x114c6, 0x114c6 },
    { 0x114d0, 0x114d9 },
    { 0x115c1, 0x115d7 },
    { 0x11641, 0x11643 },
    { 0x11650, 0x11659 },
    { 0x11660, 0x1166c },
    { 0x116b9, 0x116b9 },
    { 0x116c0, 0x116c9 },
    { 0x116d0, 0x116e3 },
    { 0x11730, 0x1173e },
    { 0x1183b, 0x1183b },
    { 0x118e0, 0x118f2 },
    { 0x11944, 0x11946 },
    { 0x11950, 0x11959 },
    { 0x119e2, 0x119e2 },
    { 0x11a3f, 0x11a46 },
    { 0x11a9a, 0x11a9c },
    { 0x11a9e, 0x11aa2 },
    { 0x11b00, 0x11b09 },
    { 0x11be1, 0x11be1 },
    { 0x11bf0, 0x11bf9 },
    { 0x11c41, 0x11c45 },
    { 0x11c50, 0x11c6c },
    { 0x11c70, 0x11c71 },
    { 0x11d50, 0x11d59 },
    { 0x11da0, 0x11da9 },
    { 0x11ef7, 0x11ef8 },
    { 0x11f43, 0x11f59 },
    { 0x11fc0, 0x11fd4 },
    { 0x11fff, 0x11fff },
    { 0x12400, 0x1246e },
    { 0x12470, 0x12474 },
    { 0x12ff1, 0x12ff2 },
    { 0x16130, 0x16139 },
    { 0x16a60, 0x16a69 },
    { 0x16a6e, 0x16a6f },
    { 0x16ac0, 0x16ac9 },
    { 0x16af5, 0x16af5 },
    { 0x16b37, 0x16b3b },
    { 0x16b44, 0x16b44 },
    { 0x16b50, 0x16b59 },
    { 0x16b5b, 0x16b61 },
    { 0x16d6d, 0x16d79 },
    { 0x16e80, 0x16e9a },
    { 0x16fe2, 0x16fe2 },
    { 0x1bc9f, 0x1bc9f },
    { 0x1ccf0, 0x1ccf9 },
    { 0x1d2c0, 0x1d2d3 },
    { 0x1d2e0, 0x1d2f3 },
    { 0x1d360, 0x1d378 },
    { 0x1d7ce, 0x1d7ff },
    { 0x1da87, 0x1da8b },
    { 0x1e140, 0x1e149 },
    { 0x1e2f0, 0x1e2f9 },
    { 0x1e4f0, 0x1e4f9 },
    { 0x1e5f1, 0x1e5fa },
    { 0x1e5ff, 0x1e5ff },
    { 0x1e8c7, 0x1e8cf },
    { 0x1e950, 0x1e959 },
    { 0x1e95e, 0x1e95f },
    { 0x1ec71, 0x1ecab },
    { 0x1ecad, 0x1ecaf },
    { 0x1ecb1, 0x1ecb4 },
    { 0x1ed01, 0x1ed2d },
    { 0x1ed2f, 0x1ed3d },
    { 0x1f100, 0x1f10c },
    { 0x1fbf0, 0x1fbf9 },
    /* clang-format on */
};

/* Initial of the active alphabetic key; UTF-8 is decoded without losing non-ASCII names. */
static unsigned initial(int i) {
    void *r = deque_at(cf.albums, (unsigned)i);
    if (I(r, REC_ID) == -1) return '#';
    const char *name = cf.sort == SORT_ARTIST ? cover_artist(r) : P(r, REC_ALBUM);
    char key[ARTIST_KEY];
    snprintf(key, sizeof key, "%s", name ? name : "");
    ringnav_sort_key(key);
    const unsigned char *p = (const unsigned char *)key;
    unsigned c = *p++;
    if (c >= 0xc2 && c <= 0xf4) {
        unsigned n = c < 0xe0 ? 1 : c < 0xf0 ? 2 : 3;
        c &= (1u << (6 - n)) - 1;
        for (unsigned j = 0; j < n; ++j) {
            if ((*p & 0xc0) != 0x80) return '#';
            c = (c << 6) | (*p++ & 63);
        }
    }
    if (c >= 'a' && c <= 'z') c -= 32;
    if (c < 128) return c >= 'A' && c <= 'Z' ? c : '#';
    for (unsigned k = 0; k < sizeof initial_misc / sizeof *initial_misc; ++k)
        if (c >= initial_misc[k][0] && c <= initial_misc[k][1]) return '#';
    return c;
}

/* Album i's group: its initial, or in Year its year, CF_YEAR alone when undated. */
unsigned coverflow_group(int i) {
    if (cf.sort != SORT_YEAR) return initial(i);
    return CF_YEAR | (years && cf.albums == years_of ? years[i] : 0u);
}

/* Letters mean something on w: the whole library's covers, sorted by album or artist; years, by
 * year, with Fast Navigation on. */
int lettered(widget_t *w) {
    return w && w == cf.slide && cf.screen == COVERS &&
           (cf.sort <= SORT_ARTIST || (cf.sort == SORT_YEAR && pod_value(POD_BIG_LIB))) &&
           !cf.scoped;
}

/* Utility cards and wrap edges remain individual stops. Reverse lands at a group's start. */
int coverflow_jump(widget_t *w, int from, int dir, unsigned *letter) {
    int n = cf.albums ? (int)deque_size(cf.albums) : 0;
    *letter = 0;
    if (!lettered(w) || from < 0 || from >= n) return 1;
    unsigned c = coverflow_group(from);
    int to = from + dir;
    if (dir > 0) {
        while (to < n && coverflow_group(to) == c) ++to;
        if (to < n) *letter = coverflow_group(to);
    } else {
        while (to >= 0 && coverflow_group(to) == c) --to;
        if (to < 0) return from + 1; /* the last album, across the wrap */
        to = coverflow_letter_first(to, letter);
    }
    return dir > 0 ? to - from : from - to;
}

/* The first album of album i's letter, or the last letter's from past them, the letter in *letter:
 * where the thumb's letters land round the seam, the first letter's after the last and the last's
 * before the first. */
int coverflow_letter_first(int i, unsigned *letter) {
    int n = cf.albums ? (int)deque_size(cf.albums) : 0;
    *letter = 0;
    if (n < 1) return i;
    i = i < n ? i : n - 1;
    unsigned c = *letter = coverflow_group(i);
    while (i > 0 && coverflow_group(i - 1) == c) --i;
    return i;
}

/* The first album of the letter after album from's (dir 1) or before it (-1), of n, round the seam
 * as the albums wrap; its letter in *letter. */
int coverflow_letter_next(widget_t *w, int from, int dir, int n, unsigned *letter) {
    int to = from + dir * coverflow_jump(w, from, dir, letter);
    return *letter ? to : coverflow_letter_first(dir > 0 ? 0 : n - 1, letter);
}

typedef struct {
    void *r;
    const char *artist; /* Artist: the artist's sort key, without its article */
    unsigned rank;
    int idx;
    unsigned short year; /* Year: the query's, 0 undated or unranked */
} order_t;

static const char *album_name(void *r) {
    const char *s = P(r, REC_ALBUM);
    return s ? s : "";
}
/* Rows sorted to look up by binary search, ties in their list's order. */
typedef struct {
    void *a;
    unsigned j;
} row_t;
static int name_cmp(void *a, void *b) { return strcasecmp(album_name(a), album_name(b)); }
static int tie(int d, const row_t *p, const row_t *q) {
    return d ? d : (p->j > q->j) - (p->j < q->j);
}
/* The comparator album_rows sorts by, set before each sort (on the UI thread). */
static int (*row_key)(void *, void *);
static int by_key(const void *x, const void *y) {
    const row_t *p = x, *q = y;
    return tie(row_key(p->a, q->a), p, q);
}
/* The first of v's n rows not before r by cmp. */
static unsigned lower(row_t *v, unsigned n, void *r, int (*cmp)(void *, void *)) {
    unsigned lo = 0;
    while (n) {
        unsigned h = n / 2;
        if (cmp(v[lo + h].a, r) < 0)
            lo += h + 1, n -= h + 1;
        else
            n = h;
    }
    return lo;
}
/* list's rows sorted by cmp, *m of them, Unknown (REC_ID -1) only if all; 0 out of memory. */
static row_t *album_rows(void *list, unsigned *m, int (*cmp)(void *, void *), int all) {
    row_t *v = calloc(deque_size(list) + 1, sizeof *v);
    *m = 0;
    for (unsigned i = 0; v && i < deque_size(list); ++i)
        if (all || I(deque_at(list, i), REC_ID) != -1) v[*m].a = deque_at(list, i), v[(*m)++].j = i;
    if (v) row_key = cmp, qsort(v, *m, sizeof *v, by_key);
    return v;
}
/* The list row of r's album among album_rows' v, or -1: the Unknown row never matches. */
static int album_in(row_t *v, unsigned m, void *r) {
    unsigned k = lower(v, m, r, album_cmp);
    return k < m && !album_cmp(v[k].a, r) ? (int)v[k].j : -1;
}
/* list less each row cmp finds the same as one before it, in a new deque (list goes): the Hide
 * Duplicate switches. Rows sort by cmp, ties in the list's order, so the first of each stays; the
 * Unknown row (REC_ID -1) is never dropped unless all. Out of memory, list. */
static void *without_copies(void *list, int (*cmp)(void *, void *), int all) {
    unsigned m, n = deque_size(list);
    row_t *v = album_rows(list, &m, cmp, all);
    unsigned char *copy = v ? calloc(n + 1, 1) : 0;
    if (!copy) return free(v), list;
    for (unsigned k = 1; k < m; ++k) copy[v[k].j] = !cmp(v[k - 1].a, v[k].a);
    void *out = song_list();
    for (unsigned i = 0; i < n; ++i)
        if (!copy[i]) _deque_push_back(out, deque_at(list, i));
    free(v), free(copy);
    deque_destroy(list);
    return out;
}
/* Hide Duplicate Albums: the name, then the artist album_key takes (its cover's), ASCII case aside:
 * a copy in another folder with no album artist, or one tagged with an album artist the other
 * lacks, is a second card album_cmp keeps. ponytail: a song of a hidden card matches no cover
 * (album_cmp), so the covers neither open on it nor follow it (coverflow_tail); tags_cmp there
 * would find its card. */
static int tags_cmp(void *a, void *b) {
    const char *x = P(a, REC_ARTIST), *y = P(b, REC_ARTIST);
    int d = name_cmp(a, b);
    return d ? d : strcasecmp(x ? x : "", y ? y : "");
}
/* list less its copies under Hide Duplicate Albums, else list: the library's covers, an artist's
 * and the rated ones (after their hearts, so a rated copy stays when the first isn't). */
static void *album_copies(void *list) {
    return pod_value(POD_CF_DUP_ALBUMS) ? without_copies(list, tags_cmp, 0) : list;
}
/* The album_rows of the list ordered() ranks. */
static row_t *stock_rows;
static unsigned stock_n;
static int album_index(void *r) { return album_in(stock_rows, stock_n, r); }
/* album_row on the first four columns, then the fifth, the album artist, on the row it added, and
 * YEAR_SQL's sixth, the year; the stSongInfo copy (0x5c65ac) duplicates +0x24 as it does the other
 * strings. */
static int split_row(void *a, int n, char **v, char **c) {
    void *dir = P(tools_pdeq_directory, 0);
    unsigned k = deque_size(dir);
    album_row(a, 4, v, c);
    if (deque_size(dir) <= k) return 0;
    if (v[4]) P(deque_at(dir, k), REC_ALBUM_ARTIST) = strdup(v[4]);
    if (n > 5) I(deque_at(dir, k), REC_YEAR) = v[5] ? atoi(v[5]) : 0;
    return 0;
}
static int rank_query(void *sql) {
    return toolsQueryDbTable("/mnt/data/database.db", sql, split_row, 0);
}
extern int scan_quote(char *sql, unsigned cap, unsigned *n, const char *s); /* tags.c */
extern int stock_dbquery_trampoline(const char *, const char *, void *, int);
/* Straight to stock's query with the scope token expanded, as library_lists.c's songs_by_path:
 * library_query's 2 KB would hold only 40 to 60 names. No memory to expand it: the token alone is
 * SQL's 1, the whole library, as library_query. */
static int names_query(void *sql) {
    char *e = library_scope_query(sql);
    int n = stock_dbquery_trampoline("/mnt/data/database.db", e ? e : sql, split_row, 0);
    free(e);
    return n;
}
/* sql, a grouping of the whole library, over list's album names alone, all an artist page reads of
 * it. Its where (MUSIC_WHERE written in, as library_query's wrap has it, or MUSIC_ALBUM_SQL's own)
 * gains album collate nocase in the names, quoted: an index search (songtable_album), NOCASE as
 * album_cmp's names. ALBUM_GROUP groups by the name first, so its rows are the whole query's of
 * those names, in its order. 0 when the query returns -1 or there is no memory for the text: the
 * whole one, as before. */
static void *of_names(const char *sql, void *list, int *count) {
    static const char in[] = " where " MUSIC_WHERE " and (album collate nocase in (";
    const char *by = strstr(sql, ALBUM_GROUP), *where = strstr(sql, " where "), *end;
    unsigned n = deque_size(list), size = strlen(sql) + sizeof in + 24, at, k = 0;
    for (unsigned i = 0; i < n; ++i) {
        const char *s = P(deque_at(list, i), REC_ALBUM);
        for (size += 3; s && *s; ++s) size += 1 + (*s == '\''); /* the quotes and a comma */
    }
    char *q = by ? calloc(size, 1) : 0;
    if (!q) return 0;
    memcpy(q, sql, at = (unsigned)(by - sql));
    end = where && where < by ? in + sizeof " where " MUSIC_WHERE - 1 : in; /* MUSIC_ALBUM_SQL's */
    memcpy(q + at, end, strlen(end) + 1), at += strlen(end);
    for (unsigned i = 0; i < n; ++i) {
        void *r = deque_at(list, i);
        const char *s = P(r, REC_ALBUM);
        if (I(r, REC_ID) == -1 || !s || !*s) continue;
        if (k++) q[at++] = ',';
        scan_quote(q, size, &at, s); /* fits: sized above */
    }
    memcpy(q + at, "))", 3), at += 2;
    memcpy(q + at, by, strlen(by) + 1);
    void *rows = staged(names_query, q, count);
    free(q);
    if (*count >= 0) return rows;
    deque_destroy(rows);
    return 0;
}

/* list's albums with music, in a new deque (list goes), using a music track for their art even when
 * tags are shared with an audiobook. getAllAlbum's Unknown row (id -1), which stock appends
 * whenever any album exists, stays only when the grouping has an untagged music song (a -1 row of
 * its own, which album_rows leaves out of m); with artist, of list's names alone (of_names), and
 * its Unknown row kept as given: artist_albums keeps it only for an untagged music song of the
 * artist's. The card's files stay untouched. Out of memory, audiobooks and the Unknown row stay. */
static void *music_albums(void *list, int artist) {
    int n;
    void *rows = artist ? of_names(MUSIC_ALBUM_SQL, list, &n) : 0, *out;
    if (!rows) rows = staged(rank_query, MUSIC_ALBUM_SQL, &n);
    unsigned m;
    row_t *v = album_rows(rows, &m, album_cmp, 0);
    if (!v) return deque_destroy(rows), list;
    out = song_list();
    for (unsigned i = 0; i < deque_size(list); ++i) {
        void *r = deque_at(list, i);
        int k = I(r, REC_ID) == -1 ? -1 : album_in(v, m, r);
        if (k >= 0)
            _deque_push_back(out, deque_at(rows, (unsigned)k));
        else if (I(r, REC_ID) == -1 && (artist || m < deque_size(rows)))
            _deque_push_back(out, r);
    }
    free(v);
    deque_destroy(rows);
    deque_destroy(list);
    return out;
}

/* getAllAlbum groups by name alone, as stock's Albums list does: each of its rows becomes that
 * name's ALBUM_SQL rows, one per album_cmp album (the SQL keeps disc folders apart), in its place;
 * a row the query missed stays; with artist, only stock's names are queried (of_names). Out of
 * memory, the rows stay unsplit. ponytail: a scan of the name's albums so far per row, its albums
 * squared; fine unless one name has thousands. */
static void *split(void *stock, int artist) {
    int n;
    void *rows = artist ? of_names(ALBUM_SQL, stock, &n) : 0, *out;
    if (!rows) rows = staged(rank_query, ALBUM_SQL, &n);
    unsigned m;
    row_t *v = album_rows(rows, &m, name_cmp, 1);
    if (!v) return deque_destroy(rows), stock;
    out = song_list();
    for (unsigned i = 0; i < deque_size(stock); ++i) {
        void *r = deque_at(stock, i);
        unsigned from = deque_size(out), k;
        for (unsigned j = I(r, REC_ID) == -1 ? m : lower(v, m, r, name_cmp);
             j < m && !name_cmp(v[j].a, r); ++j) {
            void *a = v[j].a;
            for (k = from; k < deque_size(out) && album_cmp(deque_at(out, k), a); ++k) {}
            if (k == deque_size(out)) _deque_push_back(out, a);
        }
        if (from == deque_size(out)) _deque_push_back(out, r);
    }
    free(v);
    deque_destroy(rows);
    deque_destroy(stock);
    return out;
}
/* navigation.c's Albums list (load_localclass_list 0xf003), split in place as Coverflow's, or an
 * artist page's albums tab (artist_list), from its names' albums alone: its size. The list empties
 * once copied, not after the split: its rows, the copy's, the query's and the split's were four
 * album lists held at once. Out of memory the copy comes back, unsplit. */
static int split_in_place(void *list, int artist) {
    void *copy = _create_deque("stSongInfo"), *out;
    deque_init_copy(copy, list);
    deque_clear(list);
    out = split(copy, artist);
    deque_assign(list, out);
    deque_destroy(out);
    return (int)deque_size(list);
}
int coverflow_split(void *list) { return split_in_place(list, 0); }
int coverflow_split_artist(void *list) { return split_in_place(list, 1); }
/* list down to r's album (album_cmp), in order and in place, unless none is; then at's index. An
 * untagged r keeps every untagged song the card lists (spoken and scoped-out ones left out, as
 * MUSIC_WHERE, which stock's getMusicByAlbum(NULL) skips at resume), and r: the Unknown Album card
 * is one album, whatever its folders. navigation.c's album pages and playback.c's stock resume. */
/* ponytail: keeps the list's (stock's) order, not the card's album_before order; sort here if
 * Next/Previous after a restart shows it. */
int album_only(void *list, void *r, int at) {
    void *out = song_list();
    const char *name = P(r, REC_ALBUM);
    int k = at, unknown = !name || !*name;
    for (unsigned i = 0; i < deque_size(list); ++i) {
        void *x = deque_at(list, i);
        const char *a = P(x, REC_ALBUM), *path = P(x, REC_PATH);
        if (unknown ? x == r || ((!a || !*a) && !spoken(path) && !library_scope_hidden(path))
                    : !album_cmp(x, r)) {
            if ((int)i == at) k = (int)deque_size(out);
            _deque_push_back(out, x);
        }
    }
    if (deque_size(out)) deque_clear(list), deque_assign(list, out);
    deque_destroy(out);
    return k;
}
static void rank_by(order_t *v, const char *sql) {
    int n;
    void *rows = staged(rank_query, (void *)sql, &n);
    for (unsigned j = 0; j < deque_size(rows); ++j) {
        int i = album_index(deque_at(rows, j));
        int y = I(deque_at(rows, j), REC_YEAR);
        if (i >= 0 && v[i].rank == ~0u) /* a year past 1-9999 is no year: undated */
            v[i].rank = j, v[i].year = y > 0 && y < 10000 ? (unsigned short)y : 0;
    }
    deque_destroy(rows);
}
static int by_rank(const void *a, const void *b) {
    const order_t *x = a, *y = b;
    int unknown = (I(x->r, REC_ID) == -1) - (I(y->r, REC_ID) == -1); /* the Unknown card last */
    if (unknown) return unknown;
    return x->rank != y->rank ? (x->rank < y->rank ? -1 : 1) : x->idx - y->idx;
}
static int by_artist(const void *a, const void *b) {
    const order_t *x = a, *y = b;
    int d = (I(x->r, REC_ID) == -1) - (I(y->r, REC_ID) == -1);
    if (!d) d = strcasecmp(x->artist, y->artist);
    return d ? d : by_rank(a, b);
}

/* list, its albums in stock's order, in sort's: a list of its own, or list itself for Album or out
 * of memory. Under Year *of, where asked for, is each row's year, 0 undated. */
static void *ordered(void *list, int sort, unsigned short **of) {
    unsigned n = deque_size(list);
    int artist = sort == SORT_ARTIST, played = sort == SORT_PLAYED;
    order_t *v = sort == SORT_ALBUM ? 0 : calloc(n + 1, sizeof *v);
    unsigned *sum = v && played ? calloc(n + 1, sizeof *sum) : 0;
    char *keys = v && artist ? calloc(n + 1, ARTIST_KEY) : 0;
    int ranked = sort != SORT_RATING && sort != SORT_RANDOM; /* uses album_index */
    stock_rows = v && ranked ? album_rows(list, &stock_n, album_cmp, 0) : 0;
    if (!v || (ranked && !stock_rows) || (played && !sum) || (artist && !keys)) {
        free(v), free(sum), free(keys), free(stock_rows), stock_rows = 0;
        return list;
    }
    for (unsigned i = 0; i < n; ++i) {
        void *r = v[i].r = deque_at(list, i);
        v[i].rank = ~0u, v[i].idx = (int)i;
        if (keys) {
            const char *a = cover_artist(r);
            snprintf(keys + i * ARTIST_KEY, ARTIST_KEY, "%s", a ? a : "");
            ringnav_sort_key(keys + i * ARTIST_KEY);
            v[i].artist = keys + i * ARTIST_KEY;
        }
    }
    if (sort == SORT_RATING)
        for (unsigned i = 0; i < n; ++i) v[i].rank = 5u - (unsigned)rate_kept(1, album_id(v[i].r));
    else if (sum) {
        album_plays(album_index, sum);
        for (unsigned i = 0; i < n; ++i)
            if (sum[i]) v[i].rank = ~sum[i]; /* most first; never played after, in stock order */
    } else if (sort == SORT_RANDOM)
        for (unsigned i = 0; i < n; ++i) v[i].rank = rand_below(~0u);
    else
        rank_by(v, sort == SORT_ADDED ? SORT_SQL "max(time_create) desc" : year_sql());
    qsort(v, n, sizeof *v, artist ? by_artist : by_rank);
    void *out = song_list();
    for (unsigned i = 0; i < n; ++i) _deque_push_back(out, v[i].r);
    if (of && sort == SORT_YEAR) {
        free(*of);
        *of = calloc(n + 1, sizeof **of); /* out of memory, all undated: one group */
        for (unsigned i = 0; *of && i < n; ++i) (*of)[i] = v[i].year;
    }
    free(v), free(sum), free(keys), free(stock_rows), stock_rows = 0;
    return out;
}
/* cf.stock in the Sort's order: cf.stock itself for Album. Out of memory, the Sort falls back to
 * Album too, so its card says what is shown. */
static void *sorted(void) {
    if (!cf.scoped) /* the rated page's sort is its own */
        cf.year_old = pod_value(POD_YEAR_OLD), cf.artists = I(artist_type, 0);
    void *out = ordered(cf.stock, cf.sort, cf.scoped ? 0 : &years);
    if (out == cf.stock)
        cf.sort = SORT_ALBUM;
    else if (!cf.scoped && cf.sort == SORT_YEAR)
        years_of = out;
    return out;
}
/* Library -> Albums' list in place, as the covers' (album_sort.c); 0, as it was, out of memory. */
int coverflow_sort(void *list, int sort) {
    void *out = ordered(list, sort, 0);
    if (out == list) return 0;
    deque_clear(list);
    deque_assign(list, out);
    deque_destroy(out);
    return 1;
}
/* albums (split's rows) in place by year, as year_sql, or by name (Playback's Artist album order
 * A-Z), ranked over their names alone (of_names): the query's order, then the albums it missed,
 * then the Unknown album. navigation.c's artist pages. Out of memory they keep their order. */
void coverflow_by_year(void *albums) {
    unsigned n = deque_size(albums), m = 0;
    char *taken = calloc(n + 1, 1);
    row_t *v = taken ? album_rows(albums, &m, album_cmp, 0) : 0;
    int found;
    if (!v) {
        free(taken);
        return;
    }
    const char *sql = pod_value(POD_ARTIST_AZ) ? SORT_SQL "album COLLATE NOCASE" : year_sql();
    void *rows = of_names(sql, albums, &found), *out;
    if (!rows) rows = staged(rank_query, (void *)sql, &found);
    out = song_list();
    for (unsigned j = 0; j < deque_size(rows); ++j) {
        int i = album_in(v, m, deque_at(rows, j));
        if (i >= 0 && !taken[i]) taken[i] = 1, _deque_push_back(out, deque_at(albums, (unsigned)i));
    }
    deque_destroy(rows);
    for (int unknown = 0; unknown < 2; ++unknown)
        for (unsigned i = 0; i < n; ++i)
            if (!taken[i] && (I(deque_at(albums, i), REC_ID) == -1) == unknown)
                _deque_push_back(out, deque_at(albums, i));
    free(taken), free(v);
    deque_clear(albums);
    deque_assign(albums, out);
    deque_destroy(out);
}

widget_t *text(widget_t *parent, int x, int y, int w, int h) { /* shared with photos.c */
    widget_t *label = hscroll_label_create(parent, x, y, w, h);
    widget_use_style(label, "s_scrlabel_white20c");
    set_hscroll_label_attribute(label);
    widget_set_prop_int(label, "loop", 1);
    return label;
}

/* A black page named name, with its destroy (given the page) and Return handlers; 0 when none.
 * Shared with photos.c. */
widget_t *page_open(const char *name, int (*closed)(void *, event_t *),
                    int (*keyup)(void *, event_t *)) {
    widget_t *page = window_create(0, 0, 0, 0, 0);
    if (!page) return 0;
    widget_set_name(page, name);
    widget_set_prop_int(page, "style:normal:bg_color", (int)0xff000000u);
    widget_on(page, EVT_DESTROY, closed, page);
    widget_on(page, EVT_KEY_UP, keyup, 0);
    motion_open(page, name);
    return page;
}

#define TITLE_ON_SHOW 0 /* page_title's n when the caller writes the title again */

/* A page's title row, the theme's height. 0: the bar holds the caption, and this hidden label is
 * what it reads, unless the page also needs it as a first line, a row high: with no rows (n 0),
 * when it's all the page says, or when it doesn't fit the bar's box (bar_title_fits). Shared with
 * photos.c. */
widget_t *page_title(widget_t *body, const char *caption, int n) {
    const theme_t *T = theme();
    int x = T->page_x, w = 375 - 2 * x;
    widget_t *title = text(body, x, 0, w, T->page_title_h);
    widget_set_text_utf8(title, caption);
    if (T->page_title_h) return title;
    widget_set_name(title, PAGE_TITLE);
    if (n && bar_title_fits(title)) {
        widget_set_visible(title, 0, 0);
    } else {
        widget_use_style(title, "s_scrlabel_white20l");
        widget_move_resize(title, x, 0, w, T->page_row);
        theme_font(title, ROLE_TITLE, FONT_ROW);
    }
    return title;
}

/* A list view in parent from y, w wide and at most h high, for n item_h rows; its scroll view. */
static widget_t *rows_view(widget_t *parent, int y, int w, int h, int n, int item_h) {
    int rows = n * item_h < h ? n * item_h : h;
    widget_t *lv = list_view_create(parent, 0, y, w, rows);
    widget_set_prop_int(lv, "item_height", item_h);
    /* The theme's default list_view is a light card; stock pages paint theirs black inline. */
    widget_set_prop_int(lv, "style:normal:bg_color", (int)0xff000000u);
    widget_set_prop_int(lv, "style:normal:border_color", 0);
    widget_t *view = scroll_view_create(lv, 0, 0, w, rows);
    widget_set_prop_int(view, "yslidable", 1);
    widget_set_prop_int(view, "xslidable", 0);
    widget_set_prop_int(view, "virtual_h", n * item_h);
    return view;
}

/* The peq_ui.c page: a title bar (*title, unless 0: its caller writes it again, so it stays on
 * show) over n item_h rows (page_h) in body, down to the page's bottom (the last row's selection
 * meets the screen's edge) or shrunk so the list's white background never shows below a short list.
 * Shared with photos.c. */
widget_t *page_list(widget_t *page, widget_t *body, widget_t **title, const char *caption, int n,
                    int item_h) {
    int h = widget_get_prop_int(page, "h", client_h());
    item_h = page_h(item_h);
    widget_destroy_children(body);
    widget_set_visible(body, 1, 0);
    widget_t *t = page_title(body, caption, title ? TITLE_ON_SHOW : n);
    if (title) *title = t;
    widget_t *view = rows_view(body, I(t, W_H), 375, h - I(t, W_H), n, item_h);
    if (!theme()->page_title_h) bar_title_sync(page);
    widget_invalidate_force(page, 0);
    return view;
}

/* page_list for a page with a name of its own and a message for no rows (page_empty): the bar still
 * reads the name. */
widget_t *page_list_or(widget_t *page, widget_t *body, const char *name, const char *none, int n,
                       int item_h) {
    widget_t *view = page_list(page, body, 0, n ? name : none, n, item_h);
    if (!n) page_empty(body, name);
    return view;
}

/* The stock page_list heights, 48 a row and 64 a row with a detail, as the theme's. */
int page_h(int h) {
    const theme_t *T = theme();
    return h == 64 ? T->page_detail : h == 48 ? T->page_row : h;
}

/* The theme's page rows' text column. */
int page_x(void) { return theme()->page_x; }

/* A page_list caption written again, and the bar's when it holds it. */
void page_retitle(widget_t *page, widget_t *title, const char *caption) {
    widget_set_text_utf8(title, caption);
    if (!theme()->page_title_h) bar_title_sync(page);
}

static widget_t *list(const char *title, int n) {
    return page_list(cf.page, cf.body, &cf.title, title, n, 48);
}

/* One row of a page_list (48px, the theme's page_h) or, with a detail (library_lists.c's Most
 * Played), a taller one: the caption over the detail in 16px #AAAAAA, stock's s_scrlabel_gray24l
 * grey, in the theme's boxes and fonts. Under a theme's separators an empty detail centres the
 * caption above them, its label kept for whoever writes it. iPod left-aligns them, as every stock
 * list. Returns the row. Shared with photos.c. */
widget_t *page_row_detail(widget_t *view, int index, const char *caption, const char *detail,
                          int (*click)(void *, event_t *)) {
    const theme_t *T = theme();
    int h = page_h(detail ? 64 : 48), x = T->page_x, w = 375 - 2 * x,
        sep = detail && !*detail ? T->sep[0].n : 0;
    widget_t *item = list_item_create(view, 0, index * h, 375, h);
    widget_use_style(item, "s_listitem_black");
    widget_t *label = text(item, x, !detail || sep ? 0 : T->page_cap_y, w,
                           !detail ? h
                           : sep   ? h - sep
                                   : T->page_cap_h);
    widget_use_style(label, "s_scrlabel_white20l");
    widget_set_text_utf8(label, caption);
    theme_font(label, detail ? ROLE_TALL : ROLE_TITLE, FONT_ROW);
    if (detail) {
        if (T->sep[0].n) widget_set_name(item, PAGE_TALL);
        label = text(item, x, T->page_det_y, w, T->page_det_h);
        widget_use_style(label, "s_scrlabel_white20l");
        widget_set_prop_int(label, "style:normal:text_color", (int)0xffaaaaaau);
        widget_set_prop_int(label, "style:normal:font_size", 16);
        widget_set_text_utf8(label, detail);
        theme_font(label, ROLE_META, FONT_ROW);
    }
    widget_on(item, EVT_CLICK, click, (void *)(long)index);
    return item;
}

/* Stock's list_into chevron at the right of a full-width row h high, as the Library's (its glyph
 * at x 322 to 332), the row's labels narrowed to end before it. Shared with peq_ui.c. */
void row_into(widget_t *item, int h) {
    for (unsigned i = 0, n = widget_count_children(item); i < n; ++i) {
        widget_t *label = widget_get_child(item, i);
        widget_move_resize(label, I(label, W_X), I(label, W_Y), 316 - I(label, W_X), I(label, W_H));
    }
    widget_t *into = image_create(item, 302, 0, 50, h);
    image_base_set_image(into, "list_into");
    if (theme()->chevron_sel) widget_set_visible(into, 0, 0); /* the selection's chevron instead */
}

/* A page_row_detail row that opens another page, with row_into's chevron. An empty detail centres
 * the caption in its 64px row, beside the chevron. */
widget_t *page_row_detail_into(widget_t *view, int index, const char *caption, const char *detail,
                               int (*click)(void *, event_t *)) {
    widget_t *item = page_row_detail(view, index, caption, detail, click);
    const theme_t *T = theme();
    int h = page_h(detail ? 64 : 48);
    if (detail && !*detail)
        widget_move_resize(widget_get_child(item, 0), T->page_x, 0, 375 - 2 * T->page_x,
                           h - T->sep[0].n);
    row_into(item, h);
    return item;
}

void page_row_into(widget_t *view, int index, const char *caption,
                   int (*click)(void *, event_t *)) {
    page_row_detail_into(view, index, caption, 0, click);
}

/* clip: the canvas clip, read into old, narrowed to x, y, w, h; false when nothing shows. Shared
 * with navigation.c. */
int clip_within(canvas_t *canvas, int *old, int *clip, int x, int y, int w, int h) {
    canvas_get_clip_rect(canvas, old);
    clip[0] = old[0] > x ? old[0] : x;
    clip[1] = old[1] > y ? old[1] : y;
    clip[2] = (old[0] + old[2] < x + w ? old[0] + old[2] : x + w) - clip[0];
    clip[3] = (old[1] + old[3] < y + h ? old[1] + old[3] : y + h) - clip[1];
    if (clip[2] < 0) clip[2] = 0;
    if (clip[3] < 0) clip[3] = 0;
    return clip[2] && clip[3];
}

/* Resume, play counts, the last album and Boot to: each file is written whole, to a .tmp, synced
 * and renamed. Shared with navigation.c. */
int blob_io(const char *path, const char *tmp, void *buf, unsigned size, int write) {
    void *f = fopen(write ? tmp : path, write ? "wb" : "rb");
    if (!f) return 0;
    int ok = write ? fwrite(buf, size, 1, f) == 1 : fread(buf, size, 1, f) == 1;
    if (write && (fflush(f) || fsync(fileno(f)))) ok = 0;
    if (fclose(f) || !ok) {
        if (!write) memset(buf, 0, size);
        return 0;
    }
    return !write || !rename(tmp, path);
}

/* A table kept whole in path (play counts, saved places, ratings) read into buf: 1 with what the
 * file holds and zeros after it, all zeros with no file; 0 when it could not be read (buf zeros),
 * so the caller keeps it unread, saves nothing over it and reads it again at the next use. A
 * save's read counts in fails when the fault is the file's own (a read error, or EIO at the
 * open; never EMFILE, ENOMEM or the like): the third sets the file aside as <path>.bad and
 * answers an empty table, so a file that stays unreadable does not stop the saves for good.
 * ponytail: a file set aside is never read back (the flash is not reachable to move it back),
 * and no copy is kept when the rename fails or a <path>.bad is already there (the first one is
 * kept): the next save then replaces the unreadable file. */
int blob_load(const char *path, void *buf, unsigned size, unsigned *fails) {
    memset(buf, 0, size);
    void *f = fopen(path, "rb");
    int e = f ? 0 : *__errno_location(), bad = f && (fread(buf, 1, size, f), ferror(f));
    int closed = !f || !fclose(f);
    if (f ? !bad && closed : e == 2) return 1; /* read, or ENOENT */
    memset(buf, 0, size);
    if (!fails || !(bad || e == 5) || ++*fails < 3) return 0; /* 5: EIO */
    char aside[64];
    tk_snprintf(aside, sizeof aside, "%s.bad", path);
    if (access(aside, 0)) rename(path, aside);
    return 1;
}

/* Stock pattern (album rows, Now Playing): load the file, set it, drop the load's reference, so the
 * next paint decodes the file again rather than a stale cached copy. Returns 0 when the load fails,
 * as for the empty "no art" marker. size, if given, gets the image's width and height (bitmap_t
 * w @0, h @4). Shared with spotify.c. */
int image_show(widget_t *img, const char *url, unsigned *size) {
    unsigned bitmap[64]; /* bitmap_t */
    if (widget_load_image(img, url, bitmap)) return 0;
    if (size) size[0] = bitmap[0], size[1] = bitmap[1];
    image_base_set_image(img, url);
    widget_unload_image(img, bitmap);
    widget_invalidate_force(img, 0); /* A reused file URL still contains new pixels. */
    return 1;
}

/* Depth (docs/internals.md#coverflow-depth), after PictureFlow's renderer: every cover within reach
 * of the visual position is projected column by column into one frame bitmap, farthest first, with
 * its reflection, then the frame is drawn over the slide_menu, whose own children stay empty. All
 * integer: 16.16 turns and rotations, geometry in 1/16 px, row spans in 1/256 px. */
/* the active theme's Cover Flow values, copied at page open (cf_restyle) */
cf_style_t cfs __attribute__((section(".scratch")));
/* with them, cf_restyle's: a side cover's sine, and its near edge's screen x (1/16 px), at t = 1;
 * the horizon's row (1/256 px) */
static int cf_s1 __attribute__((section(".scratch")));
static int cf_rest16 __attribute__((section(".scratch")));
static int cf_top256 __attribute__((section(".scratch")));
#define CF_SWING_T (CF_ONE * 45 / 100)
/* the horizon every cover shares, and a cover h high (1/256 px)'s top row on it */
#define CF_TOP256(h) (cf_top256 - (h) * cfs.horizon / 100)
/* A cover drawn off the shelf's line (back_pose): its top at cf_lift_y - h cf_lift_hz / 256, both
 * 1/256 px; cf_lift_hz 0, the shelf's. */
int cf_lift_y, cf_lift_hz;

int cf_floor(float x) {
    int i = (int)x;
    return i - (x < (float)i);
}
int cf_round(float x) { return cf_floor(x + .5f); }
float cf_smooth(float x) {
    x = x < 0 ? 0 : x > 1 ? 1 : x;
    return x * x * (3 - 2 * x);
}

/* cos and sin of 0 to CF_ANGLE (60) degrees in 16 steps, 16.16 */
static const int cf_cos[17] = { 65536, 65396, 64975, 64277, 63303, 62058, 60547, 58777, 56756,
                                54491, 51993, 49273, 46341, 43211, 39896, 36410, 32768 };
static const int cf_sin[17] = { 0,     4286,  8554,  12785, 16962, 21066, 25080, 28986, 32768,
                                36410, 39896, 43211, 46341, 49273, 51993, 54491, 56756 };
/* the same of 0 to 90 degrees, for a theme's other tilt */
const int cf_cos90[17] = { 65536, 65220, 64277, 62714, 60547, 57798, 54491, 50660, 46341,
                           41576, 36410, 30893, 25080, 19024, 12785, 6424,  0 };
static const int cf_sin90[17] = { 0,     6424,  12785, 19024, 25080, 30893, 36410, 41576, 46341,
                                  50660, 54491, 57798, 60547, 62714, 64277, 65220, 65536 };

/* p's c and s at a (16.16) of the way to CF_ANGLE, or of the way to 90 degrees if other. */
void turn(int a, int other, pose_t *p) {
    const int *cs = other ? cf_cos90 : cf_cos, *sn = other ? cf_sin90 : cf_sin;
    int i = a >> 12, f = a & 4095;
    p->c = cs[i] + (i < 16 ? (cs[i + 1] - cs[i]) * f >> 12 : 0);
    p->s = sn[i] + (i < 16 ? (sn[i + 1] - sn[i]) * f >> 12 : 0);
}

void pose(int t, pose_t *p) {
    int a = t < CF_ONE ? t : CF_ONE, other = cfs.tilt != CF_ANGLE;
    p->eye = CF_EYE16;
    turn(other ? a * cfs.tilt / 90 : a, other, p);
    if (t < CF_ONE) {
        /* xc = A t + B t^2: x1 at t = 1, arriving at the stack's xs slope, and quick at
         * first, so the covers turning in and out mid-step keep clear of each other. */
        int sq = (int)((unsigned)t * (unsigned)t >> 16);
        p->xc = (16 * (2 * cfs.x1 - cfs.xs) * t + 16 * (cfs.xs - cfs.x1) * sq) >> 16;
        p->zc = 16 * cfs.z1 * t >> 16;
        if (cfs.swing == 2) p->xc = 16 * cfs.x1 * t >> 16; /* straight out, as it turns */
        if (cfs.swing == 1) {
            /* Depth follows the turn, less a small swell of lift px mid-way. The near edge's screen
             * x is two parabolas meeting flat at 45% of the way, 3 px past its rest place, and xc
             * follows from it, so the far edge goes on swinging out with no corner in the path.
             * t = 1 lands on the rest pose below. */
            p->zc = 16 * cfs.z1 * (p->s >> 4) / (cf_s1 >> 4) - (16 * cfs.lift * (t - sq) >> 16);
            int den = CF_EYE16 + p->zc - (CF_HALF16 * p->s >> 16);
            int peak = cf_rest16 + 48, rising = t < CF_SWING_T;
            int q =
                ((rising ? CF_SWING_T - t : t - CF_SWING_T) << 12) /
                (rising ? CF_SWING_T : CF_ONE - CF_SWING_T); /* 0 at the peak, 4096 at each end */
            int near = peak - ((rising ? peak - CF_HALF16 : 48) * (q * q >> 12) >> 12);
            p->xc = near * den / CF_EYE16 - (CF_HALF16 * p->c >> 16);
            /* The eye draws back mid-turn, by eye_turn (1 - t^4), so the far edge is less steep.
             * Depth goes with it, which keeps the near edge's place and height; at t = 0 and 1 no
             * pixel moves. */
            p->eye += 16 * cfs.eye_turn * (CF_ONE - (int)((unsigned)sq * (unsigned)sq >> 16)) >> 16;
            p->zc = p->eye * den / CF_EYE16 - p->eye + (CF_HALF16 * p->s >> 16);
        }
        p->bright = 256 - ((256 - cfs.bright1) * t >> 16);
    } else {
        int e = t - CF_ONE;
        p->xc = 16 * cfs.x1 + (cfs.xs * e >> 12);
        p->zc = 16 * cfs.z1 + (cfs.zs * e >> 12);
        if (e < CF_ONE)
            p->bright = cfs.bright1 - ((cfs.bright1 - cfs.bright2) * e >> 16);
        else if (cfs.third) /* whole from the second on; with no thumb, seven covers, gone half a
                             * step past the third, where the ring's reach ends */
            p->bright = cfs.thumb || e < 2 * CF_ONE ? cfs.bright2
                        : e < 5 * CF_ONE / 2        ? cfs.bright2 * (5 * CF_ONE / 2 - e) >> 15
                                                    : 0;
        else
            p->bright = e < 2 * CF_ONE ? cfs.bright2 * (2 * CF_ONE - e) >> 16 : 0;
    }
}

/* Screen x (1/16 px right of the centre line) of the cover point u (1/16 px from its middle). */
int project(const pose_t *p, int u) {
    return (p->xc + (u * p->c >> 16)) * p->eye / (p->eye + p->zc - (u * p->s >> 16));
}
#ifdef PEQ_HOST /* host build only: the host tests' reach into this file's statics */
/* For test/coverflow.py: the follower's state, and a lead (< 0: none) to render at. */
void cf_thumb(float *out) {
    out[0] = th.pos, out[1] = th.vel, out[2] = th.goal, out[3] = th.lead, out[4] = th.rate;
    out[5] = (float)th.on, out[6] = (float)th.jump, out[7] = (float)th.lean;
    out[8] = (float)th.fold, out[9] = th.enter, out[10] = th.fold_off, out[11] = th.fold_vel;
    out[12] = th.arch;
}
void cf_thumb_lead(float lead) { th.on = lead >= 0, th.lead = lead >= 0 ? lead : 0; }
/* For test/coverflow.py: the arch formed so far (0: none), to render at. */
void cf_thumb_arch(float arch) { th.on = arch > 0, th.arch = arch; }
/* For test/coverflow.py: going by letters, the row leaning lean (0: not). */
void cf_thumb_lean(int lean) { th.on = th.jump = lean != 0, th.lean = lean; }
/* For test/coverflow.py: folding out of a row leaning lean since at (0: not). */
void cf_thumb_fold(int lean, unsigned at) {
    th.on = th.fold = lean != 0, th.jump = 0, th.lean = lean, th.fold_at = at;
    th.fold_off = th.fold_vel = 0;
}
/* For test/coverflow.py: a cover's brightness at rest, t (16.16) albums out. */
int cf_pose_bright(int t) {
    pose_t p;
    pose(t, &p);
    return p.bright;
}
/* For test/coverflow.py: an edge's path, finer than a frame's pixels. */
int cf_path_x(int t, int u) {
    pose_t p;
    pose(t, &p);
    return project(&p, u);
}
#endif

/* The cover point under screen x dx (1/16 px right of the centre line), the inverse of project;
 * 0 when the column misses the cover. *h gets the cover's projected height there (1/256 px). */
int unproject(const pose_t *p, int dx, int *u, int *h) {
    int den = (p->eye * p->c + dx * p->s) >> 16;
    if (den <= 0) return 0;
    *u = (dx * (p->eye + p->zc) - p->eye * p->xc) / den;
    if (*u < -CF_HALF16 || *u >= CF_HALF16) return 0;
    *h = ART_SIZE * 256 * p->eye / (p->eye + p->zc - (*u * p->s >> 16));
    return 1;
}

/* colour (alpha ignored) under what is already at px, covering cov (of 256) of the pixel */
HOT void put(unsigned *px, unsigned colour, unsigned cov) {
    unsigned a = *px >> 24, have = a + (a >> 7), w = cov * (256 - have) >> 8;
    if (!a && cov == 256) {
        *px = colour | 0xff000000u;
        return;
    }
    if (!w) return;
    have += w;
    *px = ((*px & 0xffffffu) + shade(colour, w)) | (have > 255 ? 255u : have) << 24;
}

/* What dimming washes towards: black, or Light Mode's paper (set per frame). */
static unsigned cf_paper;

/* One texture column (its texels adjacent: coverflow.h's CF_TEXELS) h high (1/256 px) on the
 * horizon at frame column col, its partial end rows by coverage, then its reflection fading out
 * below. */
static void column(shelf_t *f, int col, const unsigned *tex, int h, int bright, int inset) {
    if (h < 16) return;
    unsigned *d = f->d + col;
    int top = cf_lift_hz ? cf_lift_y - h * cf_lift_hz / 256 : CF_TOP256(h), bottom = top + h,
        step = (ART_SIZE << 20) / (h >> 4);
    int ins = h * inset / (ART_SIZE * 256), clipped_top = top + ins, clipped_bottom = bottom - ins;
    int solid_top = f->solid_top[col], solid_bottom = f->solid_bottom[col];
    int y = clipped_top >> 8, end = (clipped_bottom + 255) >> 8,
        last = end < cfs.view_h ? end : cfs.view_h;
    int first = y, final = end - 1; /* the rows the edges cross */
    int v = (((y << 8) + 128 - top) >> 4) * step >> 4, pitch = f->pitch; /* v: 16.16 texel row */
    if (y < 0) v -= y * step, y = 0;
    unsigned *px = d + y * pitch, wash = shade(cf_paper, 256u - (unsigned)bright);
    int whole = bright >= 256; /* the texel as it is: shade(t, 256) is its colour, and no wash */
    while (y < last) {
        if (y >= solid_top && y < solid_bottom) {
            int skip = solid_bottom - y;
            v += skip * step, px += skip * pitch, y = solid_bottom;
            continue;
        }
        int run = y < solid_top && solid_top < last ? solid_top : last; /* up to the opaque span */
        for (; y < run; ++y, v += step, px += pitch) {
            unsigned cov = 256, t;
            if (y == first || y == final) { /* only the edge rows' centres can fall off the art */
                int from = y << 8 > clipped_top ? y << 8 : clipped_top,
                    to = (y + 1) << 8 < clipped_bottom ? (y + 1) << 8 : clipped_bottom;
                cov = (unsigned)(to - from);
                t = tex[v < 0 ? 0 : v >> 16 >= ART_SIZE ? ART_SIZE - 1 : v >> 16];
            } else
                t = tex[v >> 16];
            put(px, whole ? t : shade(t, (unsigned)bright) + wash, cov); /* put ignores t's alpha */
        }
    }
    /* The reflection starts where the body ends, sharing the row the body only partly covers. */
    int reflect = h * cfs.reflect / ART_SIZE, stop = (bottom + reflect + 255) >> 8;
    int fade = (256 << 16) / reflect; /* fading per 1/256 px, 16.16 */
    unsigned dim = (unsigned)bright * cfs.reflect_top >> 8;
    wash = shade(cf_paper, 256u - dim);
    if (stop > cfs.view_h) stop = cfs.view_h;
    for (y = (bottom + ins) >> 8, px = d + y * pitch; y < stop; ++y, px += pitch) {
        int from = y << 8 > bottom + ins ? y << 8 : bottom + ins,
            dist = ((from + ((y + 1) << 8)) >> 1) - bottom;
        if (dist >= reflect) break;
        if (y < 0 || (y >= solid_top && y < solid_bottom)) continue;
        int mirrored = dist * step >> 8 >> 16; /* texel rows up from the bottom edge */
        int row = ART_SIZE - 1 - (mirrored >= ART_SIZE ? ART_SIZE - 1 : mirrored);
        unsigned cov =
            (unsigned)(((y + 1) << 8) - from) * (256u - (unsigned)(dist * fade >> 16)) >> 8;
        put(px, shade(tex[row], dim) + wash, cov);
    }
    /* The rows this body covers whole are opaque now: join them to the known span, or keep the
     * longer of the two. */
    int s0 = (clipped_top + 255) >> 8, s1 = clipped_bottom >> 8;
    s0 = s0 < 0 ? 0 : s0, s1 = s1 > cfs.view_h ? cfs.view_h : s1;
    if (s1 <= s0) return;
    if (solid_bottom > solid_top && s0 <= solid_bottom && s1 >= solid_top) {
        s0 = s0 < solid_top ? s0 : solid_top;
        s1 = s1 > solid_bottom ? s1 : solid_bottom;
    } else if (s1 - s0 <= solid_bottom - solid_top)
        return;
    f->solid_top[col] = (short)s0, f->solid_bottom[col] = (short)s1;
}

#ifdef PEQ_HOST /* host build only: the host tests' reach into this file's statics */
/* test/coverflow.py's column_fuzz: column() alone, on the caller's frame and solid span (solid[0]
 * its top, solid[1] its bottom, kept), the open page's values, the light half's paper as the
 * render takes it. */
void cf_column(unsigned *d, int pitch, short *solid, int col, const unsigned *tex, int h,
               int bright, int inset) {
    static shelf_t f;
    cf_paper = flat_page() & 0xffffff;
    f.d = d, f.pitch = pitch, f.solid_top[col] = solid[0], f.solid_bottom[col] = solid[1];
    column(&f, col, tex, h, bright, inset);
    solid[0] = f.solid_top[col], solid[1] = f.solid_bottom[col];
}
#endif

/* The cover t (16.16, signed) turns from the visual position, under what is drawn. */
static unsigned short cf_inset[ART_SIZE]
    __attribute__((section(".scratch"))); /* 1/256 texel, symmetric */

/* Copy the theme's Cover Flow values to cfs. */
void cf_restyle(void) {
    pose_t rest;
    cfs = theme()->cf;
    pose(CF_ONE, &rest);
    cf_s1 = rest.s, cf_rest16 = project(&rest, CF_HALF16);
    cf_top256 = 256 * cfs.top + 40960 * cfs.horizon / 100;
}
/* cf_inset follows the theme's radius, or none under square art. */
static void cf_corners(void) {
    static short filled __attribute__((section(".scratch")));
    int radius = ipod_square_art() ? 0 : cfs.radius;
    if (radius == filled) return;
    filled = (short)radius;
    int r = ART_SIZE * radius / 166;
    memset(cf_inset, 0, sizeof cf_inset);
    for (int k = 0; k < r; ++k)
        cf_inset[k] = cf_inset[ART_SIZE - 1 - k] = (unsigned short)(arc_out(r, k) * 16);
}

/* One mapping of the art across a cover, at rest (draw_cover) and in the row (draw_quad): the texel
 * (0 at the far edge) at x of n from the far edge, the near half q (of 256) times as wide as the
 * far half; 256 spaces them evenly. Unsigned, x q stays under 2^32 / ART_SIZE. */
static int cf_texel(int x, int n, int q) {
    unsigned k = (unsigned)x * (unsigned)q * ART_SIZE / (unsigned)((n - x) * 256 + x * q);
    return k >= ART_SIZE ? ART_SIZE - 1 : (int)k;
}
/* A cover's q, near and far heights hn and hf: on the screen (per hf), r, from 1 at
 * coverflow.shelf.art_persp 0 to the plane's own hn / hf at 100; over the plane's own spacing
 * (per hn), r / (hn / hf), so 100 leaves it exactly as it is. */
static int cf_art_q(int hn, int hf, int per) {
    return ((hf + (hn - hf) * cfs.art_persp / 100) << 8) / per;
}

/* A right-hand cover's pose p, mirrored to the left when side < 0. */
void draw_posed(shelf_t *f, const pose_t *p, int side, const unsigned *tex) {
    if (p->bright <= 0 || !tex) return;
    int a = project(p, -CF_HALF16), b = project(p, CF_HALF16);
    int lo = (16 * CF_CX + (a < b ? a : b)) >> 4, hi = (16 * CF_CX + (a < b ? b : a)) >> 4;
    /* the edges' depths: far over near is the near edge's height over the far edge's */
    int dn = p->eye + p->zc - (CF_HALF16 * p->s >> 16), df = dn + 2 * (CF_HALF16 * p->s >> 16);
    int q = cf_art_q(df, dn, df);
    for (int v = lo; v <= hi; ++v) { /* v: the column as if the cover were on the right */
        int col = side > 0 ? v : 2 * CF_CX - 1 - v, u, h;
        if (col < 0 || col >= CF_VIEW_W || !unproject(p, (2 * v + 1 - 2 * CF_CX) * 8, &u, &h))
            continue;
        int k = cf_texel(u + CF_HALF16, 2 * CF_HALF16, q);
        column(f, col, tex + (side > 0 ? k : ART_SIZE - 1 - k) * ART_SIZE, h, p->bright,
               cf_inset[k]);
    }
}

static void draw_cover(shelf_t *f, int t, const unsigned *tex) {
    pose_t p;
    int side = t < 0 ? -1 : 1;
    arch_pose(t * side, &p);
    if (!back_pose(f, t, &p, tex)) draw_posed(f, &p, side, tex);
}

/* A cover whose near and far edges have left its pose, between xl and xr (1/16 px right of the
 * centre line), its height hl to hr (1/256 px) straight across; the shorter edge is the far one. */
void draw_quad(shelf_t *f, int xl, int xr, int hl, int hr, const unsigned *tex, int bright) {
    int lo = (16 * CF_CX + xl) >> 4, hi = (16 * CF_CX + xr) >> 4;
    int left = hr < hl, hf = left ? hr : hl, q = hf > 0 ? cf_art_q(hl + hr - hf, hf, hf) : 256;
    lo = lo < 0 ? 0 : lo, hi = hi >= CF_VIEW_W ? CF_VIEW_W - 1 : hi;
    for (int col = lo; xr > xl && col <= hi; ++col) {
        int dx = (2 * col + 1 - 2 * CF_CX) * 8 - xl;
        if (dx < 0 || dx >= xr - xl) continue;
        float p = (float)dx / (float)(xr - xl);
        int k = cf_texel(left ? xr - xl - dx : dx, xr - xl, q);
        k = left ? ART_SIZE - 1 - k : k;
        column(f, col, tex + k * ART_SIZE, (int)((float)hl + (float)(hr - hl) * p), bright,
               cf_inset[k]);
    }
}

/* Covers decoded either side: more under a thumb theme, whose row shows about 11. */
static int fx_reach(void) { return cfs.thumb ? CF_WIDE_REACH : CF_REACH; }

/* Whether the shelf draws its cover t (16.16) out. Still (nothing moving: cf_still, set only for
 * coverflow_paint's and flip_sides' own renders), the seven it always has. Moving, all of the
 * ring, fx_reach each side: the cover coming in at either edge is whole from its first pixel, its
 * reflection too, and the ring's ends add nothing to the frame. */
static int cf_still, fx_still; /* fx_still: the frame's, drawn */
#ifdef PEQ_HOST                /* host build only: the host tests' reach into this file's statics */
void cf_shelf_still(int still) { cf_still = still; }
#endif
static int shelf_draws(int t) { return !cf_still || ABS(t) <= CF_REACH * CF_ONE; }

/* The ring slot of the k-th nearest pair's nearer (i 0) or farther (i 1) cover at frac: the side
 * the position is moving away from is farther. */
static int slot(int frac, int k, int i) {
    return (i == 0) == (frac < 0) ? CF_REACH - k : CF_REACH + k;
}

/* The shelf at frac (16.16, -CF_ONE/2 to under CF_ONE/2) past its centre cover: ring[j] is the
 * texture of the cover j - CF_REACH from the centre, or 0 to leave it out, j from CF_REACH -
 * fx_reach to CF_REACH + fx_reach. Nearest first; nearer covers and their reflections overlap
 * farther ones. */
void coverflow_render(unsigned *d, int pitch, int frac, const unsigned *const *ring) {
    if (!cfs.eye) cf_restyle(); /* once, for callers which render without opening the page */
    cf_corners();
    cf_paper = flat_page() & 0xffffff; /* 0xRRGGBB: the texels' order, the screen's */
    shelf_t f;
    f.d = d, f.pitch = pitch;
    for (int x = 0; x < CF_VIEW_W; ++x) f.solid_top[x] = f.solid_bottom[x] = 0;
    for (int y = 0; y < cfs.view_h; ++y) memset(d + y * pitch, 0, CF_VIEW_W * 4);
    if (th.on && th.fold)
        draw_fold(&f, ring, fold_t16(), th.lean < 0 ? -1 : 1, (int)(th.fold_off * CF_ONE));
    else if (th.on && (th.jump || th.lead))
        draw_row(&f, frac, ring);
    else
        for (int k = 0; k <= fx_reach(); ++k)
            for (int i = 0; i < (k ? 2 : 1); ++i) {
                int j = slot(frac, k, i), t = (j - CF_REACH) * CF_ONE - frac;
                if (shelf_draws(t)) draw_cover(&f, t, ring[j]);
            }
    /* Over black, or Light Mode's paper as the page's black flips to it, opaque, as stock copies it
     * (opaque_frame): stock's blends and Night Shift read the alpha it leaves on the screen. The
     * texels are the screen's BGRA8888 already. */
    for (int y = 0; y < cfs.view_h; ++y) {
        unsigned *p = d + y * pitch;
        int x = CF_VIEW_W; /* count-down loops, which -Oz keeps tight */
        if (cf_paper) {
            do put(p, cf_paper, 256), ++p; /* put leaves every pixel's alpha 255 */
            while (--x);
        } else {
            do *p++ |= 0xff000000u;
            while (--x);
        }
    }
}

#define CF_MISS 99

/* The ring offset of the frontmost cover body (not its reflection) drawn at frame pixel x, y at
 * frac, or CF_MISS; nearest first, in the drawing order, rounded corners (iPod) left out, and only
 * the covers the frame on the screen draws (a still one, at rest, the seven). With no thumb, a
 * cover fading out at the edge, under a quarter bright, is no target. */
int coverflow_hit(int frac, int x, int y) {
    for (int k = 0; k <= (fx_still ? CF_REACH : fx_reach()); ++k)
        for (int i = 0; i < (k ? 2 : 1); ++i) {
            int j = slot(frac, k, i), t = (j - CF_REACH) * CF_ONE - frac, side = t < 0 ? -1 : 1;
            int v = side > 0 ? x : 2 * CF_CX - 1 - x, u, h;
            pose_t p;
            pose(t * side, &p);
            if (p.bright < 64 || !unproject(&p, (2 * v + 1 - 2 * CF_CX) * 8, &u, &h)) continue;
            int ins = h * cf_inset[(u + CF_HALF16) >> 4] / (ART_SIZE * 256), top = CF_TOP256(h);
            if ((y << 8) + 128 >= top + ins &&
                (y << 8) + 128 < top + h - ins) /* column()'s corners */
                return j - CF_REACH;
        }
    return CF_MISS;
}

/* The texture pool: fx_reach's either side (fx_base), then the placeholder; going by letters, up to
 * FX_POOL with fx.more's. */
int fx_base(void) { return 2 * fx_reach() + 1; }
static int fx_slots(void) { return fx.more ? FX_POOL : fx_base(); }
cf_depth_t fx __attribute__((section(".scratch")));
unsigned *fx_buf(int i) { /* slot i's texture */
    return i < fx_base() ? fx.tex + i * CF_TEXELS : fx.more + (i - fx_base()) * CF_TEXELS;
}

/* A decoded image copied into a texture: fitted whole and centred, nearest sampled to ART_SIZE,
 * over bar (a grey level: 0 black, the shelf's), so a non-square cover shows uncropped between
 * bars, as Now Playing shows it. By columns (CF_TEXELS): column() walks down one. In the screen's
 * BGRA8888, opaque, so a frame needs no swap.
 * Only 32-bit formats (BITMAP_RGBA_AT); stock decodes covers to RGBA8888 with straight alpha,
 * composited over the page (black or Light Mode's paper). The image manager's copy is only read,
 * and a cover's load is dropped again at once, as stock does. */
int cf_decode(const char *url, unsigned *out, int unload, unsigned bar) {
    static const unsigned char at[4][4] = BITMAP_RGBA_AT;
    unsigned bitmap[64]; /* bitmap_t */
    if (widget_load_image(cf.page, url, bitmap)) return 0;
    unsigned w = bitmap[0], h = bitmap[1], format = ((unsigned short *)bitmap)[7] - 1u;
    const unsigned char *data =
        format < 4 && w && h && w <= 4096 && h <= 4096 ? bitmap_lock_buffer_for_read(bitmap) : 0;
    if (data) {
        const unsigned char *o = at[format];
        unsigned stride = bitmap_get_line_length(bitmap), side = w > h ? w : h, xoff[ART_SIZE];
        unsigned paper = RGBA(flat_page());
        for (unsigned x = 0; x < ART_SIZE; ++x) { /* ~0u: a bar; left of the image wraps to one */
            unsigned sx = x * side / ART_SIZE - (side - w) / 2;
            xoff[x] = sx < w ? sx * 4 : ~0u;
        }
        for (unsigned y = 0; y < ART_SIZE; ++y) {
            unsigned sy = y * side / ART_SIZE - (side - h) / 2; /* wraps above the image */
            for (unsigned x = 0; x < ART_SIZE; ++x) {
                if (sy >= h || xoff[x] == ~0u) {
                    out[x * ART_SIZE + y] = 0xff000000u | bar * 0x010101u;
                    continue;
                }
                const unsigned char *px = data + sy * stride + xoff[x];
                unsigned a = px[o[3]], r = px[o[0]], g = px[o[1]], b = px[o[2]], k = 255 - a;
                /* over the page: black, or Light Mode's paper (the placeholder's corners) */
                if (a < 255)
                    r = (r * a + (paper & 255) * k) / 255,
                    g = (g * a + (paper >> 8 & 255) * k) / 255,
                    b = (b * a + (paper >> 16 & 255) * k) / 255;
                out[x * ART_SIZE + y] = 0xff000000u | r << 16 | g << 8 | b;
            }
        }
        bitmap_unlock_buffer(bitmap);
    }
    if (unload) widget_unload_image(cf.page, bitmap);
    return data != 0;
}

/* The n x n square t turned about its diagonal, in place: rows to columns and back. */
void cf_transpose(unsigned *t, int n) {
    for (int y = 0; y < n; ++y)
        for (int x = y + 1; x < n; ++x) {
            unsigned a = t[y * n + x];
            t[y * n + x] = t[x * n + y], t[x * n + y] = a;
        }
}

static void fx_close(void) {
    ld_quit();
    if (fx.frame) bitmap_destroy(fx.frame);
    free(fx.tex);
    free(fx.more);
    memset(&fx, 0, sizeof(fx));
}

static void fx_placeholder(void) {
    unsigned *placeholder = FX_PLACEHOLDER;
    if (!cf_decode(PLACEHOLDER, placeholder, 0, 0)) /* a theme image: the manager keeps it */
        for (int i = 0; i < CF_TEXELS; ++i) placeholder[i] = 0xff3a3a3au;
    fx.light = ipod_light();
}
/* A w x h bitmap of format (1 RGBA8888, or LCD_BGRA8888) the renderers fill whole, so flagged
 * opaque; 0 when out of memory. Stock's draw_image copies an opaque 1:1 image of the screen's own
 * format a row at a time (image_copy, 0x688f18) and blends any other, at 12 times the cost. */
static void *opaque_frame(int w, int h, int format) {
    void *b = bitmap_create_ex(w, h, w * 4, format);
    if (b) *(unsigned short *)((char *)b + 0xc) |= 1; /* BITMAP_FLAG_OPAQUE */
    return b;
}

/* The frame and every texture at once, or neither: the flat covers then stand in. Under a thumb
 * theme 16 slots, 1.6 MB. */
static int fx_open(void) {
    fx.frame = opaque_frame(CF_VIEW_W, cfs.view_h, LCD_BGRA8888);
    fx.tex = fx.frame ? calloc((unsigned)(fx_base() + 1), CF_TEXELS * 4) : 0;
    if (!fx.tex) {
        fx_close();
        return 0;
    }
    fx_placeholder();
    return 1;
}

/* Album a's art as a file:// url once its file exists (its cache file, a playlist's from
 * playlist_art.c, which queues a build until then), else 0: a card, or no art yet. */
static int art_url(char *url, unsigned a) {
    void *r = a < deque_size(cf.albums) ? deque_at(cf.albums, a) : 0;
    if (!r) return 0;
    if (cf.scoped == PLAYLISTS) return playlist_art(I(r, REC_DISC), P(r, REC_TITLE), 0, url, 600);
    art_path(url + 7, album_key(r), "");
    /* Asks the image cache for a cover only once its file exists, the worker having written it.
     * V1.32's cache kept a failed load until a reboot; V1.36's keeps none, so this only spares the
     * failed loads. url is "file://" + the path. */
    return !access(url + 7, 0);
}

/* Album a's art into pool slot i: its half copy when half will do and it has one (never a
 * playlist's: they have none), else its art_url decoded, else the placeholder (no art, or a
 * card). */
void fx_fill(int i, int a, int half) {
    unsigned *buf = fx_buf(i);
    char url[600] = "file://";
    fx.art[i] = FX_PLACEHOLDER, fx.half[i] = 0;
    if ((unsigned)a >= deque_size(cf.albums)) return;
    if (half && cf.scoped != PLAYLISTS &&
        half_read(album_key(deque_at(cf.albums, (unsigned)a)), buf))
        fx.art[i] = buf, fx.half[i] = 1;
    else if (art_url(url, (unsigned)a) && cf_decode(url, buf, 1, 0))
        fx.art[i] = buf;
}

/* want's k albums + 1 and album a (of n, round the ring) if it isn't one, while the pool has room;
 * fx_around: the window r either side of album c, nearest first. */
static int fx_want(int *want, int k, int a, int n) {
    a = (a % n + n) % n + 1;
    for (int i = 0; i < k; ++i)
        if (want[i] == a) return k;
    if (k < fx_slots()) want[k++] = a;
    return k;
}
static int fx_around(int *want, int k, int c, int n, int r) {
    for (int m = 0; m <= 2 * r; ++m) k = fx_want(want, k, c + (m & 1 ? (m + 1) / 2 : -m / 2), n);
    return k;
}
/* album + 1's pool slot, or a free one taken for it; -1 with none free */
int fx_slot(int album) {
    int i = 0, free = -1;
    for (; i < fx_slots() && fx.album[i] != album; ++i)
        if (!fx.album[i] && free < 0) free = i;
    if (i < fx_slots()) return i;
    if (free >= 0) fx.album[free] = album, fx.art[free] = 0, fx.half[free] = 0;
    return free;
}

/* With Fast Navigation on a frame's loads stop at FX_BUDGET_MS, FX_ENTER_MS in the entry and
 * FX_LETTERS_MS going by letters, or FX_SLACK_MS in a frame FX_LATE_MS or more after the last
 * (docs/internals.md#coverflow-thumb); off, 1.7.6's FX_DECODES a frame. */
#define FX_DECODES 2
#define FX_BUDGET_MS 8
#define FX_ENTER_MS 2   /* the entry's budget */
#define FX_LETTERS_MS 1 /* going by letters' */
#define FX_SLACK_MS 10  /* a late frame's going by letters */
#define FX_LATE_MS 30   /* two refreshes of 16.7 ms, less some jitter */
/* album a within r albums of album c, round the ring of n */
static int fx_near(int a, int c, int n, int r) {
    int d = ((a - c) % n + n) % n;
    return d <= r || n - d <= r;
}
/* Letters over (any landing on album c, painted or not, or a touch): the loader asked for nothing
 * more, so it parks after the read in hand and the UI thread never waits on it; the covers kept
 * away from c are dropped, so c's window, in fx.more's slots or not, takes the base slots, those in
 * fx.more's move to the free ones before it, and fx.more goes. ponytail: the thread and its stage
 * (LD_SLOTS half copies, 0.8 MB) stay until the page closes (fx_close joins it); join here once no
 * request is LD_READ if that memory is wanted back. */
void fx_unletter(int c) {
    if (fx.ld_on > 0)
        ld_ask(0, 0);
    else if (fx.ld_on < 0)
        ld_quit(); /* a start that failed: tried again by the next letters */
    if (!fx.more && !fx.no_more) return;
    int n = cf.albums ? (int)deque_size(cf.albums) : 0;
    for (int i = 0; n && i < FX_POOL; ++i)
        if (fx.album[i] && !fx_near(fx.album[i] - 1, c, n, fx_reach())) fx.album[i] = 0;
    for (int i = fx_base(), j = 0; fx.more && i < FX_POOL; ++i) {
        if (!fx.album[i]) continue;
        while (j < fx_base() && fx.album[j]) ++j;
        if (j < fx_base()) {
            fx.album[j] = fx.album[i], fx.half[j] = fx.half[i], fx.art[j] = fx.art[i];
            if (fx.art[i] == fx_buf(i)) fx.art[j] = memcpy(fx_buf(j), fx_buf(i), CF_TEXELS * 4);
        }
        fx.album[i] = 0;
    }
    free(fx.more);
    fx.more = 0, fx.no_more = 0;
}
/* The covers wanted around album c of n stay loaded, others are dropped as movement crosses albums;
 * ring gets each ring slot's texture: ring[j] the cover j - CF_REACH from the centre, so a thumb
 * theme's goes either side of the seven (the callers' wide). A small library repeats albums round
 * the ring, as the slide_menu wraps. Wanted: the window on the screen and, going by letters, the
 * window of the letter gone to, the albums ahead towards it and the letters' either side; half
 * copies from the loader (ld_ask) going by letters, the rest decoded, within a frame's budget, the
 * order and the rules in docs/internals.md#coverflow-thumb. A cover not loaded shows the
 * placeholder until a later frame (fx.todo) loads it. */
static void fx_window(int c, int n, const unsigned **ring) {
    int want[FX_POOL], r = fx_reach(), k = 0, at = 0, sh = 0, to = 0;
    unsigned t0 = (unsigned)time_now_ms();
    int lean = th.on && th.jump && th.enter <= 0, late = (int)(t0 - fx.paint_at) >= FX_LATE_MS;
    int half = th.on && (th.jump || th.fold), full = !th.on || (lean && th.pos == th.goal), any = 0;
    fx.paint_at = t0;
    /* With no room for the letters' windows, the screen's alone, which always fits. The calloc is
     * an mmap the kernel's overcommit grants whatever is free, so short of MemAvailable for it and
     * MP4_SPARE_KB more it is not tried: else its pages, filled, would bring the OOM killer. */
    if (half && !fx.more && !fx.no_more) {
        unsigned size = (unsigned)(FX_POOL - fx_base()) * CF_TEXELS * 4;
        fx.no_more = mem_available_kb() < size / 1024 + MP4_SPARE_KB ||
                     !(fx.more = calloc((unsigned)(FX_POOL - fx_base()), CF_TEXELS * 4));
    }
    if (half && !fx.more) lean = 0;
    if (lean) { /* each letter's window sh on from its first album, as it is with the row there */
        at = I(cf.slide, SLIDE_INDEX), sh = coverflow_window(0), to = at + cf_round(th.goal);
        k = fx_around(want, 0, to + sh, n, r);
    }
    k = fx_around(want, k, c, n, r);
    if (lean) {
        int go = cf_round(th.goal) - cf_round(th.pos), dir = go < 0 ? -1 : 1;
        for (int d = r + 1; d < ABS(go) - r && d <= r + CF_WIDE; ++d)
            k = fx_want(want, k, c + dir * d, n);
        to = (to % n + n) % n;
        if (fx.letters_at != to + 1) {
            unsigned letter;
            fx.letters_at = to + 1;
            fx.next = coverflow_letter_next(cf.slide, to, 1, n, &letter);
            fx.prev = coverflow_letter_next(cf.slide, to, -1, n, &letter);
        }
        k = fx_around(want, fx_around(want, k, fx.next + sh, n, r), fx.prev + sh, n, r);
    }
    for (int i = 0; i < fx_slots(); ++i) {
        int keep = 0;
        for (int j = 0; j < k; ++j) keep |= fx.album[i] == want[j];
        if (!keep) fx.album[i] = 0;
    }
    int budget = !lean  ? th.on && th.jump ? FX_ENTER_MS : FX_BUDGET_MS
                 : late ? FX_SLACK_MS
                        : FX_LETTERS_MS;
    int big = pod_value(POD_BIG_LIB), decodes = FX_DECODES;
    fx.todo = 0;
    if (half || fx.ld_on > 0) ld_ask(want, half ? k : 0);
    if (!half) fx_unletter(c);
    for (int up = 0; up < 2; ++up)
        for (int m = 0; m < k; ++m) {
            int i = fx_slot(want[m]), h = half && !up,
                s = h && fx.ld_on > 0 ? ld_find(want[m]) : -1;
            int near = fx_near(want[m] - 1, c, n, r);
            if (up ? !(near && full && fx.half[i]) : fx.art[i] != 0) continue;
            if (h && fx.ld_on > 0 && (s < 0 || ld_state(s) != LD_READY)) { /* still on the card */
                fx.todo = 1;
                continue;
            }
            unsigned t = (unsigned)time_now_ms();
            int spent = (int)(t - t0) + (h && (s < 0 || fx.ld[s].ok) ? fx.half_ms : fx.full_ms);
            /* Off the thumb and the scrub, the shelf's covers load at once */
            if ((!th.on && !coverflow_position_held() && !up && m <= 2 * CF_REACH) ||
                (big ? !any || spent <= budget : decodes-- > 0)) {
                if (s >= 0)
                    ld_take(s, i, want[m] - 1);
                else
                    fx_fill(i, want[m] - 1, h);
                if (fx.art[i] != FX_PLACEHOLDER) /* a copy wanted and none there: a decode's */
                    *(fx.half[i] ? &fx.half_ms : &fx.full_ms) = (int)((unsigned)time_now_ms() - t);
                any = 1;
                if (near) fx.drawn = 0;
            } else {
                fx.todo = 1;
            }
        }
    for (int j = -r; j <= r; ++j) {
        int i = fx_slot(((c + j) % n + n) % n + 1);
        ring[j + CF_REACH] = i >= 0 && fx.art[i] ? fx.art[i] : FX_PLACEHOLDER;
    }
}

#ifdef PEQ_HOST /* host build only: the host tests' reach into this file's statics */
/* For test/coverflow.py: album a's art in the pool: 0 none, 1 its half copy, 2 its own, 3 the
 * placeholder. */
int cf_fx_has(int a) {
    for (int i = 0; i < fx_slots(); ++i)
        if (fx.album[i] == a + 1 && fx.art[i])
            return fx.art[i] == FX_PLACEHOLDER ? 3 : fx.half[i] ? 1 : 2;
    return 0;
}
unsigned cf_album_key(int a) { return album_key(deque_at(cf.albums, (unsigned)a)); }
/* What letters hold: 1 fx.more, 2 the loader's stage, 4 its thread; 8 a slot past the pool's end
 * kept, or art in none of its own texture, the placeholder or nothing. */
int cf_fx_letters(void) {
    int bad = 0;
    for (int i = 0; i < FX_POOL; ++i)
        bad |= fx.album[i] && (i >= fx_slots() || (fx.art[i] && fx.art[i] != FX_PLACEHOLDER &&
                                                   fx.art[i] != fx_buf(i)));
    return (fx.more != 0) | (fx.stage != 0) << 1 | (fx.ld_on > 0) << 2 | bad << 3;
}
#endif

static int floor_div(int a, int b) { /* floor division, b > 0 */ return a / b - (a % b < 0); }

/* The visual position from the slide_menu's index and live offset (the wheel's animator): album c
 * (of n) at the centre and frac past it. Stock completion commits index - offset / stride. */
int visual(widget_t *s, int n, int *c, int *frac) { /* shared with photos.c */
    int stride = slide_menu_item_width(s) + I(s, SLIDE_SPACER), d = -I(s, SLIDE_OFFSET);
    if (n <= 0 || stride <= 0) return 0;
    int q = floor_div(2 * d + stride, 2 * stride);
    *frac = (d - q * stride) * CF_ONE / stride;
    *c = ((I(s, SLIDE_INDEX) + q) % n + n) % n;
    return stride;
}

/* An artist's albums and the playlists stop at both ends (home_step bounces there): a ring of one
 * or two would otherwise repeat round the shelf. */
int coverflow_bounded(widget_t *w) {
    return w && w == cf.slide && (cf.scoped == ARTIST_ALBUMS || cf.scoped == PLAYLISTS);
}
int coverflow_slide(widget_t *w) { return w && w == cf.slide; }

static int retitle(const void *unused);

/* The covers round album c of n for this frame, in Light Mode's colours. */
static void fx_ring(int c, int n, const unsigned **ring) {
    if (fx.light != ipod_light()) {
        fx_placeholder();
        memset(fx.album, 0, sizeof fx.album); /* decoded art may have transparent corners too */
        fx.drawn = 0;
    }
    fx_window(c, n, ring);
    if (coverflow_bounded(cf.slide)) /* no wrap: only the artist's real neighbours, never repeats */
        for (int j = -fx_reach(); j <= fx_reach(); ++j)
            if ((unsigned)(c + j) >= (unsigned)n) ring[j + CF_REACH] = 0;
}

/* The flip (docs/ipod.md#cover-flow), under Classic's painter: Centre on a cover turns it
 * about the vertical axis on the centre line, right edge toward the viewer, and it grows into the
 * tracks panel on its back, the side covers parting; Return runs the same path backwards. The
 * shelf's frame, rendered once without the centre cover, holds the side covers. fl.frame and
 * fl.back live only while a turn runs (about 776 KB): at rest the panel stands over the shelf's
 * frame, parted, drawn as it is. */
#define FLIP_MS 270
#define FLIP_EYE_Y 147 /* the row the eye looks along, the frame's middle */
#define PANEL_Y 9
#define PANEL_HEAD 57
#define PANEL_MUTED 0xffaaaaaau /* stock's second line: the theme's muted, white when selected */
#define PANEL_TWO 45 /* a playlist's rows, title over artist: five show, an album's seven */
/* Under the flat look (flat_pages) the panel wears the hold menu's card (hold_card_flat) a pixel
 * in, so the turn carries its ring: whole rows in CARD_ROWS, HOLD_FOOT of paper under them, the
 * ring no lower than QM_FOOT; below it the shelf's ground. */
#define CARD_ROWS (QM_FOOT - (320 - FLIP_H) - PANEL_Y - PANEL_HEAD - HOLD_FOOT)
cf_flip_t fl __attribute__((section(".scratch")));

/* The flip's turn, or the landing from its click until its motion ends (coverflow_land.c). */
int coverflow_turning(void) { return fl.dir != 0 || land_turning(); }

/* Where the turn stands (16.16, the cover's 0 to the panel's CF_ONE) at ms of FLIP_MS, dir 1 to
 * the panel and -1 back: the landing's cubic ease-out either way, so it moves from the press. */
int coverflow_flip_eased(int ms, int dir) {
    int e = (int)(land_ease((float)ms / FLIP_MS) * CF_ONE);
    return dir > 0 ? e : CF_ONE - e;
}

/* The frame at e (16.16, the cover's 0 to the panel's CF_ONE), BGRA8888 as the screen, from tex:
 * the side covers (CF_VIEW_W x view_h, the shelf's frame), the cover (a texture), the back. e sets
 * the turn (180 degrees), the parting and, linearly, the quad's size and place. A flat BACK_W wide
 * face seen from FLIP_EYE: the size shrinks x and y but not depth, so u (-1 to 1 across the face,
 * 12 bits) reaches 147 px towards the eye at any size. Each screen column is one texture column,
 * nearest, its slanted ends by row coverage. */
void coverflow_flip_render(unsigned *d, int pitch, int e, const unsigned *const tex[3]) {
    unsigned paper = bgra(ipod_light() ? scheme()->paper : 0);
    int part = FLIP_PART * e >> 16, right = CF_CX + part;
    for (int y = 0; y < FLIP_H; ++y) {
        unsigned *o = d + y * pitch;
        const unsigned *s = tex[0] + y * CF_VIEW_W;
        int shelf = y < cfs.view_h, from = shelf ? CF_CX - part : 0, to = shelf ? right : CF_VIEW_W;
        if (shelf) {
            memcpy(o, s + part, (unsigned)from * 4);
            memcpy(o + right, s + CF_CX, (unsigned)(CF_VIEW_W - right) * 4);
        }
        for (int x = from; x < to; ++x) o[x] = paper;
    }
    /* cos and sin of 180 e from the quarter's table, mirrored past 90 */
    int a = e <= CF_ONE / 2 ? e : CF_ONE - e, pos = a * 32, i = pos >> 16, f = (pos & 65535) >> 4;
    int c = cf_cos90[i] + (i < 16 ? (cf_cos90[i + 1] - cf_cos90[i]) * f >> 12 : 0);
    int sn = cf_sin90[i] + (i < 16 ? (cf_sin90[i + 1] - cf_sin90[i]) * f >> 12 : 0);
    int back = a != e, at = e >> 4; /* at: 12 bits */
    const unsigned *t = tex[back ? 2 : 1];
    if (!c || !t) return; /* edge on */
    int aw = back ? BACK_W : ART_SIZE, ah = back ? BACK_H : ART_SIZE;
    int half = 1280 + (16 * (BACK_W / 2 - ART_SIZE / 2) * at >> 12);  /* half the width, 1/16 px */
    int top = 256 * cfs.top + (256 * (PANEL_Y - cfs.top) * at >> 12); /* 1/256 px */
    int bottom = top + 40960 + (256 * (BACK_H - ART_SIZE) * at >> 12), eye_y = 256 * FLIP_EYE_Y;
    int depth = sn * (BACK_W / 2) / FLIP_EYE, cw = half * (back ? -c : c) >> 12;
    for (int x = 0; x < CF_VIEW_W; ++x) {
        int dx = (2 * x + 1 - 2 * CF_CX) * 8, den = cw + (dx * depth >> 12);
        if (!den) continue;
        int u = dx * 65536 / den;
        if (u < -4096 || u >= 4096) continue;
        int k = (1 << 28) / (65536 - (depth * u >> 12)); /* the eye's scale there, 12 bits */
        int y0 = eye_y + ((top - eye_y) * k >> 12), y1 = eye_y + ((bottom - eye_y) * k >> 12);
        int h = y1 - y0;
        if (h < 16) continue;
        int col = (back ? 4095 - u : u + 4096) * aw >> 13, step = (ah << 20) / (h >> 4);
        int ins = back ? 0 : h * cf_inset[col] / (ART_SIZE * 256), from = y0 + ins, to = y1 - ins;
        int first = from >> 8, last = (to - 1) >> 8, y = first < 0 ? 0 : first;
        unsigned *o = d + y * pitch + x;
        /* the texel column: the back is a capture, by rows; the front a texture, by columns */
        const unsigned *tc = back ? t + col : t + col * ART_SIZE;
        int down = back ? aw : 1;
        for (; y <= last && y < FLIP_H; ++y, o += pitch) {
            int v = (((y << 8) + 128 - y0) >> 4) * step >> 20; /* texel row */
            unsigned px = tc[(v < 0 ? 0 : v >= ah ? ah - 1 : v) * down];
            px |= 0xff000000u; /* both the screen's: the back a capture, the front a texture */
            if (y != first && y != last) {
                *o = px;
                continue;
            }
            int a0 = y << 8 > from ? y << 8 : from, a1 = (y + 1) << 8 < to ? (y + 1) << 8 : to;
            *o = tilt_mix(*o, px, (unsigned)(a1 - a0)) | 0xff000000u;
        }
    }
}

/* The side covers round cf.album, in the shelf's frame, which is drawn afresh back on the shelf;
 * the cover is the ring's middle: the no-art cover when it has no texture. */
static void flip_sides(void) {
    const unsigned *wide[CF_WIDE], **ring = wide + CF_WIDE_REACH - CF_REACH;
    fx_ring(cf.album, (int)widget_count_children(cf.slide), ring);
    fl.front = ring[CF_REACH];
    ring[CF_REACH] = 0;
    unsigned *d = (unsigned *)bitmap_lock_buffer_for_write(fx.frame);
    cf_still = 1; /* the flip turns a cover at rest */
    if (d) {
        coverflow_render(d, (int)(bitmap_get_line_length(fx.frame) / 4), 0, ring);
        bitmap_unlock_buffer(fx.frame);
    }
    cf_still = 0;
    fx.drawn = 0;
    fl.light = ipod_light();
}

/* White on the header in either half: the grey Light Mode turns white. On the card's paper stock's
 * raw white, which Light Mode turns to the ink, as the hold card's title. */
static void panel_ink(void) {
    unsigned white = fl.card ? 0xffffffu : unflip(255) * 0x010101u;
    widget_set_prop_int(fl.title, "style:normal:text_color", (int)(0xff000000u | white));
    widget_set_prop_int(fl.artist, "style:normal:text_color", (int)(0xc0000000u | white));
}

/* The panel BACK_W wide from (x, y), h rows, its header head: before its rows (over 0) its paper
 * and the header's fill, after them (over 1) the header's shadow over the rows and a 1 px border
 * just outside it, flat and opaque, so its four sides are one colour whatever lies under them
 * (a translucent ring took Cover Flow's sides under it). Shared with navigation.c's hold menu. */
void coverflow_panel_paint(canvas_t *canvas, int x, int y, int head, int h, int over) {
    if (!over) {
        stock_canvas_set_fill_color(canvas, (ipod_light() ? scheme()->paper : 0) | 0xff000000u);
        canvas_fill_rect(canvas, x, y, BACK_W, h);
        for (int j = 0; j < head; ++j) {
            unsigned rgb = RGBA(mix(0x6d8db2, 0x8bacd0, j, head - 1)) & 0xffffff;
            stock_canvas_set_fill_color(canvas, rgb | 0xf0000000u);
            canvas_fill_rect(canvas, x, y + j, BACK_W, 1);
        }
        return;
    }
    static const unsigned char shadow[8] = { 0, 28, 54, 50, 41, 27, 14, 0 };
    for (int j = 0; j < 8; ++j) {
        stock_canvas_set_fill_color(canvas, (unsigned)shadow[j] << 24);
        canvas_fill_rect(canvas, x, y + head - 2 + j, BACK_W, 1);
    }
    stock_canvas_set_fill_color(canvas, RGBA(ipod_light() ? 0xb4b9c0 : 0x333333));
    canvas_fill_rect(canvas, x - 1, y - 1, BACK_W + 2, 1);
    canvas_fill_rect(canvas, x - 1, y + h, BACK_W + 2, 1);
    canvas_fill_rect(canvas, x - 1, y, 1, h);
    canvas_fill_rect(canvas, x + BACK_W, y, 1, h);
}

/* The panel's paint (coverflow_panel_paint), or the card's on the shelf's ground (fl.card). */
static void panel_paint(canvas_t *canvas, int over) {
    rect_t card = { 1, 1, BACK_W - 2, fl.card };
    if (!fl.card) {
        coverflow_panel_paint(canvas, 0, 0, PANEL_HEAD, BACK_H, over);
        return;
    }
    if (!over) {
        stock_canvas_set_fill_color(canvas, (ipod_light() ? scheme()->paper : 0) | 0xff000000u);
        canvas_fill_rect(canvas, 0, 0, BACK_W, BACK_H);
    }
    hold_card_flat(canvas, &card, PANEL_HEAD - 1, over);
}

/* ringnav_paint over the panel's widgets; 1 when w was the frame's. */
static int flip_paint(widget_t *w, canvas_t *canvas) {
    if (w == fl.sheet || w == fl.panel) /* the sheet first in the panel, the panel last */
        panel_paint(canvas, w == fl.panel);
    if (w != cf.covers) return 0;
    if (fl.light != ipod_light()) {
        flip_sides();
        panel_ink();
        fl.drawn = -1;
    }
    if (!fl.frame) { /* at rest: the turn's last frame where the panel doesn't cover it */
        unsigned fill = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR);
        int h = cfs.view_h, side = CF_VIEW_W - CF_CX - FLIP_PART;
        int ls[4] = { FLIP_PART, 0, CF_CX - FLIP_PART, h }, ld[4] = { 0, 0, CF_CX - FLIP_PART, h };
        int rs[4] = { CF_CX, 0, side, h }, rd[4] = { CF_CX + FLIP_PART, 0, side, h };
        canvas_draw_image(canvas, fx.frame, ls, ld);
        canvas_draw_image(canvas, fx.frame, rs, rd);
        stock_canvas_set_fill_color(canvas, (ipod_light() ? scheme()->paper : 0) | 0xff000000u);
        canvas_fill_rect(canvas, CF_CX - FLIP_PART, 0, 2 * FLIP_PART, h);
        canvas_fill_rect(canvas, 0, h, CF_VIEW_W, FLIP_H - h);
        stock_canvas_set_fill_color(canvas, fill);
        return 1;
    }
    int ms = (int)((unsigned)time_now_ms() - fl.t0);
    int e = !fl.dir ? CF_ONE : coverflow_flip_eased(ms, fl.dir);
    if (e != fl.drawn) {
        unsigned *d = (unsigned *)bitmap_lock_buffer_for_write(fl.frame);
        const unsigned *tex[3] = { (const unsigned *)bitmap_lock_buffer_for_read(fx.frame),
                                   fl.front, fl.back };
        if (d && tex[0])
            coverflow_flip_render(d, (int)(bitmap_get_line_length(fl.frame) / 4), e, tex);
        if (tex[0]) bitmap_unlock_buffer(fx.frame);
        if (d) bitmap_unlock_buffer(fl.frame);
        fl.drawn = e;
    }
    int r[4] = { 0, 0, CF_VIEW_W, FLIP_H };
    canvas_draw_image(canvas, fl.frame, r, r);
    return 1;
}

#if Q2POD_DEV
/* --dev builds only (docs/internals.md#coverflow-step): each frame of a run in RAM, a store a
 * frame. They go to /tmp/q2-cf-gaps.log at the first paint after the run, if /tmp/q2-cf-gaps.on
 * exists. */
#define GAP_FRAMES 128
#define GAP_MAX_BYTES 262144
static struct {
    unsigned n, last;
    struct {
        unsigned short gap, decode, render;
        short offset;
    } row[GAP_FRAMES];
} gaps __attribute__((section(".scratch")));
static void gap_note(widget_t *w, unsigned t0, unsigned t1, unsigned t2) {
    unsigned i = gaps.n++ % GAP_FRAMES;
    gaps.row[i].gap = (unsigned short)(t0 - gaps.last);
    gaps.row[i].decode = (unsigned short)(t1 - t0);
    gaps.row[i].render = (unsigned short)(t2 - t1);
    gaps.row[i].offset = (short)I(w, SLIDE_OFFSET);
    gaps.last = t0;
    if (P(w, SLIDE_ANIMATOR) || th.on) return;
    void *on = gaps.n > 1 ? fopen("/tmp/q2-cf-gaps.on", "rb") : 0;
    void *f = on ? fopen("/tmp/q2-cf-gaps.log", "ab") : 0;
    if (on) fclose(on);
    if (f && !fseek(f, 0, 2) && ftell(f) < GAP_MAX_BYTES) {
        char s[64];
        tk_snprintf(s, sizeof s, "== run at %u ms: %u frames\n", t0, gaps.n);
        fputs(s, f);
        for (i = gaps.n > GAP_FRAMES ? gaps.n - GAP_FRAMES : 0; i < gaps.n; ++i) {
            unsigned k = i % GAP_FRAMES;
            tk_snprintf(s, sizeof s, "gap=%u decode=%u render=%u offset=%d\n", gaps.row[k].gap,
                        gaps.row[k].decode, gaps.row[k].render, gaps.row[k].offset);
            fputs(s, f);
        }
    }
    if (f) fclose(f);
    gaps.n = 0;
}
#endif
static int touched(void);

/* ringnav_paint (the border hook, after stock painted the slide_menu's empty children) calls this
 * for every widget: over Coverflow's slide_menu it draws the frame, rendered again only when the
 * position or a texture has changed. */
void coverflow_paint(widget_t *w, canvas_t *canvas) {
    land_paint(w, canvas);
    coverflow_position_paint(w, canvas);
    int c, frac, n;
    if (fl.panel && w && flip_paint(w, canvas)) return;
    if (!w || w != cf.slide || !fx.frame || cf.screen != COVERS ||
        !visual(w, n = (int)widget_count_children(w), &c, &frac))
        return;
    int lead = (int)(th.lead * CF_ONE), arch = (int)(th.arch * CF_ONE), sh = 0,
        mode = !th.on || (!th.fold && !th.jump) ? FX_SHELF
               : th.fold                        ? FX_FOLD
               : th.enter > 0                   ? FX_ENTRY
               : th.lean < 0                    ? FX_HELD_LEFT
                                                : FX_HELD;
    if (th.on) { /* finer than the offset's whole px */
        int q = cf_round(th.pos);
        frac = (int)((th.pos - (float)q) * CF_ONE);
        c = ((I(w, SLIDE_INDEX) + q) % n + n) % n;
        /* draw_row's: the window round the covers that show; by letters it goes on with the row */
        if (mode != FX_FOLD && (mode || th.lead)) sh = coverflow_window(frac);
    }
    const unsigned *wide[CF_WIDE], **ring = wide + CF_WIDE_REACH - CF_REACH;
#if Q2POD_DEV
    unsigned gap_t0 = (unsigned)time_now_ms();
#endif
    fx_ring(c + sh, n, ring);
#if Q2POD_DEV
    unsigned gap_t1 = (unsigned)time_now_ms();
#endif
    /* the way back's clock read before the test, which a changed frame cuts short */
    int still = !th.on && !P(w, SLIDE_ANIMATOR) && !touched(), back = back_frame();
    if (!fx.drawn || c != fx.c || frac != fx.frac || lead != fx.lead || arch != fx.arch ||
        mode != fx.mode || still != fx_still || mode == FX_FOLD || mode == FX_ENTRY ||
        back) { /* the fold and the way back: the clock, the entry: passes */
        unsigned *d = (unsigned *)bitmap_lock_buffer_for_write(fx.frame);
        if (!d) return;
        cf_still = still;
        coverflow_render(d, (int)(bitmap_get_line_length(fx.frame) / 4), frac, ring);
        cf_still = 0;
        bitmap_unlock_buffer(fx.frame);
        fx.c = c, fx.frac = frac, fx.lead = lead, fx.arch = arch, fx.mode = mode, fx.drawn = 1,
        fx_still = still;
    }
#if Q2POD_DEV
    gap_note(w, gap_t0, gap_t1, (unsigned)time_now_ms());
#endif
    if (!th.on && c + 1 != cf.titled && !cf.title_timer) cf.title_timer = timer_add(retitle, 0, 0);
    int r[4] = { 0, 0, CF_VIEW_W, cfs.view_h };
    canvas_draw_image(canvas, fx.frame, r, r);
}

/* Touch (docs/internals.md#coverflow-depth). The slide_menu stays insensitive: the covers' view
 * takes the touch and moves the offset itself, so stock's drag and throw never run. A drag follows
 * the finger, CF_DRAG_PX an album; the release glides on at the finger's speed, decelerating,
 * through the wheel's own animator (carousel_glide), to the cover that speed reaches; a tap brings
 * a side cover to the centre or opens the centre one. A touch while the covers move stops them.
 * The press is the covers' view's; the moves and the release are the page's, so a release off the
 * covers still ends the touch, and one never seen ends at the next key (coverflow_lost_touch). */
#define CF_SAMPLES 8

/* EASE_FOLLOW (docs/internals.md#coverflow-step): a step follows its goal, critically damped, so a
 * tick moves the goal and never the speed. Over s time constants from the live offset, d px short
 * of the goal with speed v, what is left is (d + (d - v tau) s) e^-s, and the animator's share is
 * 1 - (1 + a s) e^-s with a = 1 - v tau / d. Run by stock's animator, as a float easing. */
static struct {
    int d, tau;
    float a, span; /* span: the run's length, in time constants */
} ff __attribute__((section(".scratch")));

/* e^-s, s under 256: (e^(-s/256))^256, smooth and falling, about .1% over at s = 7. */
float ff_decay(float s) {
    float x = 1 - s / 256 + s * s / 131072;
    for (int i = 0; i < 8; ++i) x *= x;
    return x;
}
float coverflow_follow(float k) {
    if (k >= 1) return 1;
    float s = k * ff.span;
    return 1 - (1 + ff.a * s) * ff_decay(s);
}
/* A run d px long at time constant tau ms, picking up the speed elapsed ms into the last one (< 0:
 * from rest). Returns its ms: until within half a px of the goal, as stock's update truncates, so
 * the share's jump to 1 is one whole px at most. A goal right ahead of a cover too fast to stop for
 * it (a < 0) gives up the speed it can't use. */
int coverflow_follow_aim(int d, int tau, int elapsed) {
    float a = 1, e = 1, s = 0, size = (float)ABS(d);
    if (elapsed >= 0 && d) {
        s = (float)elapsed / (float)ff.tau;
        float v = (float)ff.d * (1 - ff.a + ff.a * s) * ff_decay(s) / (float)ff.tau;
        a = 1 - v * (float)tau / (float)d;
        if (a < 0) a = 0;
    }
    s = 0;
    do {
        s += .25f;
        e *= .7788008f; /* e^-1/4 */
    } while (size * (1 + a * s) * e > .5f);
    ff.d = d, ff.tau = tau, ff.a = a, ff.span = s;
    return (int)(s * (float)tau);
}
static struct {
    int down, drag, caught, x, y, from, n; /* from: the offset at the press, or the drag's start */
    int sx[CF_SAMPLES];
    unsigned st[CF_SAMPLES];
} tc __attribute__((section(".scratch")));

/* A finger on the covers: they move with it, or are held where it caught them, or follow the
 * position bar's scrub */
static int touched(void) { return tc.down || coverflow_position_held(); }

int stride_of(widget_t *s) { return slide_menu_item_width(s) + I(s, SLIDE_SPACER); }
static int round_stride(int off, int stride) {
    return floor_div(2 * off + stride, 2 * stride) * stride;
}

/* An artist's albums give past an end as iOS's rubber band, x * 0.55 / (1 + x * 0.55 / D) with
 * D 2/5 of a stride, so the centre never reaches past half a cover (visual() would wrap there);
 * not rubber: they stop at the end. mode 0 clamps, 1 gives the rubber band, -1 bound's inverse past
 * an end: a touch catching the rubber band (or a wheel bounce) drags on from where it shows, not
 * from a band stretched again. */
static int bound(int off, int stride, int mode) {
    widget_t *s = cf.slide;
    if (!coverflow_bounded(s)) return off;
    int i = I(s, SLIDE_INDEX), hi = i * stride,
        lo = (i + 1 - (int)widget_count_children(s)) * stride;
    int edge = off > hi ? hi : off < lo ? lo : off, x = off - edge, a = ABS(x), d = 2 * stride / 5;
    if (!x || mode == 0) return edge;
    if (mode > 0) {
        a = a * 11 * d / (a * 11 + 20 * d);
        return edge + (x < 0 ? -a : a);
    }
    if (a >= d) return off;
    a = 20 * d * a / (11 * (d - a));
    return edge + (x < 0 ? -a : a);
}

/* px/s over the last 100 ms of moves; 0 if the finger rested CF_STILL_MS before lifting. */
static int velocity(unsigned now) {
    int last = (tc.n - 1) % CF_SAMPLES, first = last;
    if (!tc.n || now - tc.st[last] > CF_STILL_MS) return 0;
    for (int k = 1; k < (tc.n < CF_SAMPLES ? tc.n : CF_SAMPLES); ++k) {
        int j = (tc.n - 1 - k) % CF_SAMPLES;
        if (tc.st[last] - tc.st[j] > 100) break;
        first = j;
    }
    int dt = (int)(tc.st[last] - tc.st[first]),
        v = dt ? (tc.sx[last] - tc.sx[first]) * 1000 / dt : 0;
    return v > CF_VMAX ? CF_VMAX : v < -CF_VMAX ? -CF_VMAX : v; /* a burst of queued moves */
}

static void sample(int x, unsigned t) {
    tc.sx[tc.n % CF_SAMPLES] = x, tc.st[tc.n % CF_SAMPLES] = t;
    ++tc.n;
}

/* When the event was posted: moves queued behind a frame are dispatched together, but keep their
 * own times. 0 (unstamped) takes the dispatch time. */
static unsigned stamp(event_t *event) {
    unsigned t = (unsigned)I(event, EVENT_TIME);
    return t ? t : time_now_ms();
}

/* The covers glide on from the release (v px/s, 0 to settle) to a whole cover: where the speed
 * carries them in CF_PROJECT_MS, never back against a flick, starting at the finger's speed. */
static void release(int v) {
    widget_t *s = cf.slide;
    int stride = stride_of(s), live = I(s, SLIDE_OFFSET);
    if (stride <= 0) return;
    int vo = v * stride / CF_DRAG_PX, goal = round_stride(live + vo * CF_PROJECT_MS / 1000, stride);
    int flick = ABS(v) >= CF_FLICK;
    if (flick && v > 0 && goal < -floor_div(-live, stride) * stride)
        goal = -floor_div(-live, stride) * stride;
    if (flick && v < 0 && goal > floor_div(live, stride) * stride)
        goal = floor_div(live, stride) * stride;
    goal = bound(goal, stride, 0);
    if (goal == live && !live && !P(s, SLIDE_ANIMATOR)) { /* at rest already: the still frame */
        widget_invalidate_force(s, 0);
        return;
    }
    int d = ABS(goal - live), a = ABS(vo), ahead = (goal > live && v > 0) || (goal < live && v < 0);
    unsigned ms = ahead ? (unsigned)(3000 * d / a) : CF_SETTLE_MS; /* cubic out: 3 d / v */
    carousel_glide(s, goal,
                   ms < CF_SETTLE_MS   ? CF_SETTLE_MS
                   : ms > CF_GLIDE_MAX ? CF_GLIDE_MAX
                                       : ms,
                   EASE_CUBIC_OUT);
}

/* A tap at rest: the cover drawn under it comes to the centre, or opens if it is there. */
static void tap(int x, int y) {
    widget_t *s = cf.slide;
    int n = (int)widget_count_children(s), c, frac, xy[2] = { x, y };
    int stride = visual(s, n, &c, &frac);
    if (!stride) return;
    widget_to_local(s, xy);
    int j = fx.frame ? coverflow_hit(frac, xy[0], xy[1])
            : ABS(xy[0] - CF_CX) < ART_SIZE / 2 && xy[1] >= 0 && xy[1] < ART_SIZE
                ? 0
                : CF_MISS; /* the flat fallback: the centre cover only */
    if (j == CF_MISS || (coverflow_bounded(s) && (unsigned)(c + j) >= (unsigned)n)) return;
    if (!j && !frac)
        pick((void *)(long)c, 0);
    else
        carousel_glide(s, round_stride(I(s, SLIDE_OFFSET), stride) - j * stride, CF_TAP_MS,
                       SLIDE_EASING);
}

int covers_live(void) { return cf.slide && cf.screen == COVERS && !cf.timer; }

/* The touch ends at now: a drag glides on (thrown unless aborted), a stopped glide settles, a
 * still touch is a tap. Off the covers (a screen change mid-touch) they still settle on a whole
 * cover. */
static void lift(int aborted, unsigned now) {
    if (!tc.down) return;
    tc.down = 0;
    if (!cf.slide) return;
    if (tc.drag || tc.caught || !covers_live())
        release(tc.drag && !aborted && covers_live() ? velocity(now) : 0);
    else if (!aborted)
        tap(tc.x, tc.y);
}

static int touch(void *ctx, event_t *event) {
    int type = I(event, EVENT_TYPE), x = I(event, EVENT_X), y = I(event, EVENT_Y);
    if (type == EVT_POINTER_DOWN) {
        lift(1, 0); /* a release the input queue dropped */
        coverflow_position_lift();
        if (!covers_live() || th.on) return 0;        /* the thumb's covers settle first */
        if (coverflow_position_press(x, y)) return 0; /* the position bar's scrub */
        widget_animator_t *a = P(cf.slide, SLIDE_ANIMATOR);
        if (a) widget_animator_pause(a); /* caught where it is */
        tc = (typeof(tc)){ .down = 1,
                           .caught = a != 0,
                           .x = x,
                           .y = y,
                           .from = bound(I(cf.slide, SLIDE_OFFSET), stride_of(cf.slide), -1) };
        return 0;
    }
    if (coverflow_position_touch(type, x, y)) return 0;
    if (!tc.down) return 0;
    if (type == EVT_POINTER_UP_BEFORE || type == EVT_POINTER_ABORT) {
        lift(type == EVT_POINTER_ABORT, stamp(event));
        return 0;
    }
    if (type != EVT_POINTER_MOVE_BEFORE || !covers_live()) return 0;
    int dx = x - tc.x, dy = y - tc.y;
    if (!tc.drag) {
        if (ABS(dx) < CF_SLOP && ABS(dy) < CF_SLOP) return 0;
        if (ABS(dy) > ABS(dx)) { /* up or down: stock's (the Quick Settings pull-down) */
            lift(1, 0);
            return 0;
        }
        tc.drag = 1, tc.x = x, dx = 0; /* from here, so the covers don't jump the slop */
    }
    sample(x, stamp(event));
    int stride = stride_of(cf.slide);
    I(cf.slide, SLIDE_OFFSET) = bound(tc.from + dx * stride / CF_DRAG_PX, stride, 1);
    widget_invalidate_force(cf.slide, 0);
    return 0;
}

/* ringnav, at a key with no finger down: a touch whose release went unseen ends, so the wheel
 * and Centre act on the cover the covers settle on. */
void coverflow_lost_touch(void) {
    lift(1, 0);
    coverflow_position_lift();
}

static void cover(widget_t *img, unsigned i, int near) {
    char url[600] = "file://";
    near = near && art_url(url, i);
    if (tk_strcmp(widget_get_prop_str(img, "image", ""), near ? url : PLACEHOLDER) &&
        (!near || !image_show(img, url, 0)))
        image_base_set_image(img, PLACEHOLDER);
}

/* Classic's caption: both lines in its face, Now Playing's title's. */
static int caption_bold(void) { return theme()->font[ROLE_TITLE] == FONT_CLASSIC_LIGHT; }

/* A playlist's count, in buf of size: "1 song", "N songs". */
static const char *songs_text(char *buf, unsigned size, unsigned k) {
    tk_snprintf(buf, size, k == 1 ? tr("%u song") : tr("%u songs"), k);
    return buf;
}

/* The captions name album c (or a card's), once each time it changes; a playlist's are its name
 * and its count. */
void titles(unsigned c) {
    unsigned n = widget_count_children(cf.slide);
    if ((int)c + 1 == cf.titled) return;
    cf.titled = (int)c + 1;
    void *r = c + CARDS < n ? deque_at(cf.albums, c) : (void *)0;
    const char *name = r ? P(r, REC_ALBUM) : 0, *by = r ? cover_artist(r) : "";
    char songs[64];
    if (r && cf.scoped == PLAYLISTS)
        name = P(r, REC_TITLE),
        by = songs_text(songs, sizeof songs, playlist_songs(I(r, REC_DISC)));
    const char *card = ALSO_CARD && c == deque_size(cf.albums) ? N_("Also Appears On\xe2\x80\xa6")
                                                               : N_("All albums");
    widget_set_text_utf8(cf.name, r                            ? name ?: ""
                                  : cf.scoped == ARTIST_ALBUMS ? tr(card)
                                                               : tr(sort_names[cf.sort]));
    widget_set_text_utf8(cf.artist, by); /* NULL leaves the old one */
    if (caption_bold()) {                /* by its text */
        theme_font(cf.name, ROLE_NP, FONT_ROW);
        theme_font(cf.artist, ROLE_NP, FONT_ROW);
    }
    /* Stock draws even a centred caption at -xoffset: a long one's scroll would shift the next
     * left. */
    widget_set_prop_int(cf.name, "xoffset", 0);
    widget_set_prop_int(cf.artist, "xoffset", 0);
}

static int changed(void *ctx, event_t *event) {
    unsigned n = widget_count_children(cf.slide), c = (unsigned)I(cf.slide, SLIDE_INDEX);
    for (unsigned i = 0; !fx.frame && i < n; ++i) { /* the flat fallback's own images */
        unsigned d = i > c ? i - c : c - i;
        cover(widget_get_child(cf.slide, i), i, d <= ART_NEAR || n - d <= ART_NEAR);
    }
    void *r = c + CARDS < n ? deque_at(cf.albums, c) : (void *)0;
    if (r && !cf.scoped) cf.saved_album = album_key(r);
    cf.titled = 0; /* a commit always writes them */
    titles(c);
    return 0;
}

/* The centre cover the frame last drew, named outside the paint. */
static int retitle(const void *unused) {
    cf.title_timer = 0;
    if (cf.slide && cf.screen == COVERS && !th.on) titles((unsigned)fx.c);
    return 0;
}

static void home_show(widget_t *w, int on);
/* One child per album plus the cards (CARDS), moved by the wheel and by touch on the covers' view
 * (touch); the slide_menu itself takes no touch. With depth it spans the frame, so every step
 * repaints all of it, and its cfs.view_h square items with a negative spacer move one album per
 * the theme's stride in px; the children stay empty under the frame. The flat fallback is the
 * stock images, 160 px, as before. ponytail: one child per album; if large libraries lag,
 * virtualize to a recycled window of children. */
static void covers(int dir) {
    cf.screen = COVERS;
    if (cf.text_albums) {
        unsigned n = deque_size(cf.albums);
        widget_t *view = list(tr("Albums"), (int)n);
        for (unsigned i = 0; i < n; ++i)
            page_row_into(view, (int)i, P(deque_at(cf.albums, i), REC_ALBUM), pick);
        page_push(view, dir);
        return;
    }
    widget_set_visible(cf.body, 0, 0);
    if (!cf.covers) {
        coverflow_position_reset();
        widget_factory_t *f = widget_factory();
        int depth = fx_open();
        cf.covers = widget_factory_create_widget(f, "view", cf.page, 0, 0, 375, client_h());
        cf.slide = widget_factory_create_widget(f, "slide_menu", cf.covers, 0, depth ? 0 : 24, 375,
                                                depth ? cfs.view_h : ART_SIZE);
        if (depth) slide_menu_set_spacer(cf.slide, cfs.stride - cfs.view_h);
        widget_set_sensitive(cf.slide, 0);
        for (unsigned i = 0, n = deque_size(cf.albums); i < n + CARDS; ++i) {
            widget_t *img = image_create(cf.slide, 0, 0, 0, 0);
            image_set_draw_type(img, 4); /* scale_auto, as the stock cover rows */
            if (!depth) image_base_set_image(img, PLACEHOLDER);
            widget_set_prop_int(img, "clickable", 1);
            widget_on(img, EVT_CLICK, pick, (void *)(long)i);
        }
        /* Album over artist under the frame, white and larger, then grey, clear of the rounded
         * glass (docs/ipod.md#cover-flow). */
        cf.name = text(cf.covers, CF_EDGE, cfs.text_y, 375 - 2 * CF_EDGE, CF_NAME_H);
        widget_set_prop_int(cf.name, "style:normal:font_size", cfs.name_px);
        cf.artist =
            text(cf.covers, CF_EDGE, cfs.text_y + cfs.artist_y, 375 - 2 * CF_EDGE, CF_ARTIST_H);
        widget_set_prop_int(cf.artist, "style:normal:font_size", cfs.artist_px);
        widget_set_prop_int(cf.artist, "style:normal:text_color",
                            !caption_bold() ? (int)CF_GREY
                            : ipod_light()  ? (int)0xffffffffu /* the ink, as the album's */
                                            : (int)CF_GREY_BOLD);
        slide_menu_set_value(cf.slide, cf.album);
        widget_on(cf.slide, EVT_VALUE_CHANGED, changed, 0);
        tc.down = th.on = 0; /* a touch or thumb on the covers these replace */
        changed(0, 0);
        widget_on(cf.covers, EVT_POINTER_DOWN, touch, 0); /* the rest: open_page */
    }
    home_show(cf.covers, 1);
    widget_invalidate_force(cf.page, 0);
}

static int playlists_again(const void *unused);
static unsigned pl_again __attribute__((section(".scratch"))); /* playlists_again's own */
static int to_covers(const void *unused) {
    cf.timer = 0;
    stop();
    covers(-1); /* the text list's only way back here is from its tracks */
    if (cf.scoped == PLAYLISTS) rearm(&pl_again, playlists_again, 0); /* edits from the panel */
    return 0;
}

static int cancel_row(void *ctx, event_t *event) {
    rearm(&cf.timer, to_covers, 0);
    return 0;
}

static int poll(const void *unused) {
    cf.timer = 0;
    if (cf.done == cf.total) return to_covers(0); /* stop() joins the thread's last steps */
    char progress[128];
    tk_snprintf(progress, sizeof(progress), tr("Preparing artwork\xe2\x80\xa6 %d/%d"), cf.done,
                cf.total);
    page_retitle(cf.page, cf.title, progress);
    cf.timer = timer_add(poll, 0, 250);
    return 0;
}

/* A cold open's progress (docs/internals.md#watchdog): a line per phase, synced to /mnt/data and
 * removed when load() ends, so one left at boot names the phase a stalled open reached. Only an
 * open that queries the albums or finds albums without art writes it (cf_cold); a warm one, the
 * usual, writes nothing. A few lines per open: flash, never per album. */
#define CF_TRACE PEQ_ROOT "/mnt/data/q2-cf-trace"
static int cf_traced; /* this open is a cold one */
static void cf_trace(unsigned t0, const char *what, unsigned a, unsigned b) {
    if (!cf_traced) return;
    char line[96];
    int n = b ? snprintf(line, sizeof line, "%s%u/%u %u ms\n", what, a, b, time_now_ms() - t0)
              : snprintf(line, sizeof line, "%s%u %u ms\n", what, a, time_now_ms() - t0);
    void *f = fopen(CF_TRACE, "a");
    if (!f) return;
    fwrite(line, 1, n, f);
    fflush(f);
    fsync(fileno(f));
    fclose(f);
}
/* From here this open traces, from a fresh file's "start". */
static void cf_cold(unsigned t0) {
    if (cf_traced) return;
    cf_traced = 1;
    unlink(CF_TRACE);
    cf_trace(t0, "start albums=", cf.stock ? deque_size(cf.stock) : 0, 0);
}

/* On open: the albums, then art for the ones with no cache file (PictureFlow's first-launch build;
 * later opens resume). The albums are queried again only after the library changed (or Refresh
 * Cover Flow): stock's sort converts both names to pinyin on every comparison. */
static void load_albums(unsigned t0);
static void load(void) {
    unsigned t0 = time_now_ms();
    cf_traced = 0;
    load_albums(t0);
    if (cf_traced) unlink(CF_TRACE);
}
void *queue_now(unsigned *pos, unsigned *n);
/* The queue's song coverflow_tail last saw, and its album's index in albums, or -1. */
static struct {
    void *song;
    int at;
} tail __attribute__((section(".scratch")));
/* Hide Duplicate Albums as cf.stock was built: a change builds it again at the next open. */
static int stock_dups;
static void load_albums(unsigned t0) {
    int on_sort = cf.on_sort, held = cf.held_id; /* taken whatever this load shows */
    cf.on_sort = cf.held_id = 0;
    if (cf.resort && !cf.scoped) { /* Sort changed: its order read again */
        cf.resort = cf.sort_read = 0;
        if (cf.albums && cf.albums != cf.stock) deque_destroy(cf.albums);
        cf.albums = 0;
    }
    drop();
    coverflow_position_reset();
    widget_destroy_children(cf.page);
    cf.covers = cf.slide = cf.name = cf.artist = 0; /* destroyed with the page's children */
    if (cf.scoped != PLAYLISTS) cf.album = 0;       /* the playlists' read again keep their place */
    cf.body =
        widget_factory_create_widget(widget_factory(), "view", cf.page, 0, 0, 375, client_h());
    int n = 0;
    unsigned gen = library_gen;
    if ((cf.albums_gen != gen || stock_dups != pod_value(POD_CF_DUP_ALBUMS)) && !cf.scoped)
        drop_albums();
    if (cf.scoped)
        n = (int)deque_size(cf.scoped == RATED_ALBUMS ? cf.stock : cf.albums);
    else if (cf.stock)
        n = (int)deque_size(cf.stock);
    else if (!library_scanning()) {
        cf_cold(t0);
        cf.stock = staged(albums, 0, &n);
        cf_trace(t0, "staged albums=", n, 0);
        if (n > 0) {
            void *v = split(cf.stock, 0);
            cf_trace(t0, "split albums=", deque_size(v), 0);
            cf.stock = album_copies(music_albums(v, 0));
            cf_trace(t0, "music_albums albums=", deque_size(cf.stock), 0);
        }
        cf.albums_gen = gen, stock_dups = pod_value(POD_CF_DUP_ALBUMS);
        n = (int)deque_size(cf.stock);
    }
    if (cf.albums && !cf.scoped && (cf.sort == SORT_YEAR || cf.sort == SORT_ARTIST) &&
        (cf.year_old !=
             pod_value(POD_YEAR_OLD) || /* Year order changed, or Artists for its names */
         (cf.sort == SORT_ARTIST && cf.artists != I(artist_type, 0)))) {
        if (cf.albums != cf.stock) deque_destroy(cf.albums);
        cf.albums = 0;
    }
    if (n > 0 && !cf.albums) {
        if (!cf.sort_read) BLOB_IO(SORT_FILE, cf.sort, 0), cf.sort_read = 1;
        cf.sort = sort_next(0);
        cf.albums = sorted();
        cf_trace(t0, "sorted albums=", deque_size(cf.albums), 0);
    }
    if (n <= 0) {
        drop_albums();      /* only a real list is kept */
        cf.screen = COVERS; /* Return goes Home */
        list(tr("Update Library first"), 0);
        return;
    }
    unsigned count = deque_size(cf.albums);
    if (cf.text_albums || cf.scoped == PLAYLISTS) {
        covers(0); /* a text list needs no art; playlist_art.c builds a playlist's */
        return;
    }
    if (!cf.saved_album) BLOB_IO(LAST_ALBUM, cf.saved_album, 0); /* outlives a reboot */
    /* The covers open on the queue's song's album, playing or not, when the list has it (#350),
     * else on the album they last centred. ponytail: a song with no album tag (a folder play's
     * records carry none) is never looked for, so those open on the last centre. */
    unsigned at, queued;
    void *now =
        P(mcl_pdeqplaylist, 0) && !on_sort && !held && !cf.scoped ? queue_now(&at, &queued) : 0;
    tail.song = now, tail.at = -1;
    if (now && !(P(now, REC_ALBUM) && *(const char *)P(now, REC_ALBUM))) now = 0;
    int playing = 0;
    art_strike(BUILDING);
    mkdir(ART_DIR, 0755);
    unsigned have, *keys = art_keys(&have); /* 0: nothing is built this open, the next retries */
    cf_trace(t0, "keys=", have, 0);
    cf.jobs = calloc(count, sizeof(job_t));
    unsigned char *shared = folders_shared(cf.albums, count);
    for (unsigned i = 0; i < count; ++i) {
        if (i && !(i % 1000)) cf_trace(t0, "jobs ", i, count);
        void *r = deque_at(cf.albums, i);
        unsigned key = album_key(r);
        if (held ? I(r, REC_ID) == held : now && !album_cmp(r, now))
            cf.album = (int)i, playing = 1, now = 0;
        else if (key == cf.saved_album && !on_sort && !cf.scoped && !playing)
            cf.album = (int)i;
        job_t *j = cf.jobs ? &cf.jobs[cf.total] : 0;
        if (j && keys && P(r, REC_PATH) && !has_key(keys, have, key) &&
            (j->track = strdup(P(r, REC_PATH)))) {
            cf_cold(t0);
            j->key = key;
            j->shared = shared ? shared[i] : 1; /* no memory: no cover.jpg that may be another's */
            ++cf.total;
        }
    }
    free(shared);
    free(keys);
    cf_trace(t0, "done jobs=", cf.total, count);
    if (playing && !held) tail.at = cf.album;
    if (on_sort) cf.album = (int)count; /* the Sort card, pressed again and again */
    cf.done = cf.cancel = 0;
    if (cf.total && card_space(ART_DIR) && !pthread_create(&cf.thread, 0, worker, 0)) {
        cf.running = 1;
        cf.screen = PREPARING;
        page_row_detail(list("", 1), 0, tr("Cancel"), 0, cancel_row);
        poll(0);
    } else
        to_covers(0);
}

/* Every UI pass: the queue's song moved to another album (Next, Previous, a track's end) while
 * the covers rest on its last one, so the covers follow it, a few albums at a tap's glide, farther
 * at once. Covers moved, held or showing another album are left alone, and so are the scoped
 * lists, the panel and the tracks; a song with no album tag is never looked for, as at open. */
void coverflow_tail(void) {
    if (!covers_live() || cf.scoped || fl.panel || th.on || touched() || !cf.albums) return;
    unsigned at, n;
    void *now = P(mcl_pdeqplaylist, 0) ? queue_now(&at, &n) : 0;
    if (now == tail.song) return;
    int was = tail.at, c = I(cf.slide, SLIDE_INDEX);
    tail.song = now, tail.at = -1;
    if (!now || !P(now, REC_ALBUM) || !*(const char *)P(now, REC_ALBUM)) return;
    for (unsigned i = 0, k = deque_size(cf.albums); i < k && tail.at < 0; ++i)
        if (!album_cmp(deque_at(cf.albums, i), now)) tail.at = (int)i;
    if (was < 0 || tail.at < 0 || tail.at == was || c != was || I(cf.slide, SLIDE_OFFSET) ||
        P(cf.slide, SLIDE_ANIMATOR))
        return;
    int d = tail.at - c, near = ABS(d) <= TAIL_GLIDE;
    carousel_glide(cf.slide, -d * stride_of(cf.slide), near ? CF_TAP_MS : 0, SLIDE_EASING);
    if (!near) widget_invalidate_force(cf.slide, 0);
}

/* Album queues use stock's album class (0xff10), never folder class 1: Folder Skip only acts on
 * class 1 and would load the next directory's untagged files. Stock resume rebuilds 0xff10 with
 * getMusicByAlbum from the resume record's album, which player_load_songlist fills for stock lists.
 */
void album_memory(void *r) {
    const char *album = P(r, REC_ALBUM);
    unsigned char *m = (unsigned char *)g_memory_info;
    m[0x60d] = !album || !*album; /* Unknown album */
    tk_snprintf((char *)m + 0x611, 0x100, "%s", album ? album : "");
}

/* Start a queue at idx with its playback class; playing_page copies dq synchronously. */
void play_folder(void *dq, int idx, int cls) {
    if (cls == 0xff10) album_memory(deque_at(dq, (unsigned)idx));
    struct {
        void *dq;
        int idx, cls, mode;
    } context = { dq, idx, cls, 2 };
    navigator_to_with_context("playing_page", &context);
}

static unsigned cover_load __attribute__((section(".scratch"))); /* playback_loads at its play */
/* A track row plays its queue (cf.tracks) from there: a playlist's songs as a song list
 * (0xf001), as 0xff10 would resume the first song's album and its own list's 0xff13 needs stock's
 * playlist set (docs/internals.md, Cover Flow scope), its load marked for Now Playing's More
 * (coverflow_playlist_queue). A playlist's gone rows stay out of it, the row itself aside (its file
 * was there at the press); play_folder's copy is made before the filtered deque goes. */
extern void albumskip_browsed(int, void *, void *); /* albumskip.c */
void coverflow_play(int row) {
    int cls = cf.scoped == PLAYLISTS ? 0xf001 : 0xff10, at = row;
    void *q = gone ? song_list() : cf.tracks;
    for (int i = 0, n = gone ? (int)deque_size(cf.tracks) : 0; i < n; ++i)
        if (gone[i] && i != row)
            at -= i < row;
        else
            _deque_push_back(q, deque_at(cf.tracks, (unsigned)i));
    /* Album Skip's order: the covers' */
    if (cf.scoped != PLAYLISTS && cf.scoped != ALBUM_TRACKS && cf.albums &&
        (unsigned)cf.album < deque_size(cf.albums))
        albumskip_browsed(0xff10, cf.albums, deque_at(cf.albums, (unsigned)cf.album));
    play_folder(q, at, cls);
    if (q != cf.tracks) deque_destroy(q);
    if (cls == 0xf001) cover_load = playback_loads; /* its load, play_folder's */
    back_arm();
}

/* Minimal's and Modern's album name over its songs (a page_title_h), between two short 1 px rules
 * at the text's mid-line: each at most TITLE_RULE_W long, TITLE_RULE_GAP from the text, inside the
 * title's box. None for a side shorter than TITLE_RULE_MIN, a name that scrolls (wider than its
 * box less hscroll_label's two 2 px margins), or no canvas. White, which the style hook paints as
 * the half's ink, the name's. Placed again whenever cf.title's text changes. Measured in the
 * default face at cfs.name_px, as panel_fit measures. ponytail: the logical string is measured, so
 * a right-to-left name, drawn joined and mostly narrower, gets its rules further out than
 * TITLE_RULE_GAP, or none. */
#define TITLE_RULE_W 75
#define TITLE_RULE_GAP 12
#define TITLE_RULE_MIN 16
static void title_rules(void) {
    if (!theme()->page_title_h) return;
    canvas_t *canvas = widget_get_canvas(cf.title);
    const unsigned *s = widget_get_text(cf.title);
    int box = I(cf.title, W_W), w = 0;
    unsigned n = 0;
    while (s && s[n]) ++n;
    if (canvas && n) {
        canvas_set_font(canvas, (const char *)0, cfs.name_px);
        w = (int)(canvas_measure_text(canvas, s, n) + 0.5f);
    }
    int side = (box - w) / 2 - TITLE_RULE_GAP, len = side < TITLE_RULE_W ? side : TITLE_RULE_W,
        show = w > 0 && w + 4 <= box && len >= TITLE_RULE_MIN, x = I(cf.title, W_X);
    for (int i = 0; i < 2; ++i) {
        const char *name = i ? "title_rule_r" : "title_rule_l";
        widget_t *rule = widget_lookup(cf.body, name, 0);
        if (!rule && !show) continue;
        if (!rule) {
            rule = widget_factory_create_widget(widget_factory(), "view", cf.body, 0, 0, 0, 0);
            widget_set_name(rule, name);
            widget_set_prop_int(rule, "style:normal:bg_color", (int)0xffffffffu);
        }
        widget_set_visible(rule, show, 0);
        if (show)
            widget_move_resize(rule, i ? x + box - side : x + side - len, I(cf.title, W_H) / 2, len,
                               1);
    }
}

static int play(void *ctx, event_t *event) {
    unsigned t0 = (unsigned)time_now_ms();
    if (coverflow_landing()) return 0; /* picked already: its press runs */
    int i = (int)(long)ctx;
    void *t = deque_at(cf.tracks, (unsigned)i);
    if (!t || access(P(t, REC_PATH), 0)) { /* a gone file, or the card */
        page_retitle(cf.page, cf.title,
                     t && !access("/tmp/mmc_add", 0) ? tr("File not found")
                                                     : tr("Storage unavailable"));
        title_rules();
        return 0;
    }
    if (!land_start(t, i, t0)) coverflow_play(i);
    return 0;
}
/* The queue is a playlist's songs played from its cover, no queue loaded since: Now Playing's More
 * drops Delete (onlinematch.c), whose 0xf001 delete takes the song out of the library, not the
 * playlist. ponytail: RAM only, so after a restart the resumed queue's Delete shows and removes
 * from the library, as any song list's; a flag in the queue's snapshot would keep the mark. */
int coverflow_playlist_queue(void) { return cover_load && cover_load == playback_loads; }

/* Album order: disc, then track, then path, so an untagged album keeps its file-name order and a
 * CUE image's tracks (one path) their start times. */
int album_before(const void *pa, const void *pb) {
    void *a = *(void *const *)pa, *b = *(void *const *)pb;
    int d = I(a, REC_DISC) - I(b, REC_DISC);
    if (!d) d = I(a, REC_TRACK) - I(b, REC_TRACK);
    if (!d) d = strcmp(P(a, REC_PATH), P(b, REC_PATH));
    return d ? d : I(a, REC_CUE_START) - I(b, REC_CUE_START);
}

/* album's tracks (getMusicByAlbum finds every album of its name) in album order, in a new deque;
 * all of them in stock's name order when out of memory. */
static void *in_order(void *tracks, void *album) {
    unsigned n = 0;
    void **v = calloc(deque_size(tracks) + 1, sizeof *v);
    if (!v) return tracks;
    for (unsigned i = 0; i < deque_size(tracks); ++i)
        if (I(album, REC_ID) == -1 || !album_cmp(deque_at(tracks, i), album))
            v[n++] = deque_at(tracks, i);
    qsort(v, n, sizeof *v, album_before);
    void *out = song_list();
    for (unsigned i = 0; i < n; ++i) _deque_push_back(out, v[i]);
    free(v);
    deque_destroy(tracks);
    return out;
}

/* A track's tagged title, else its file name without the extension; CUE names stay whole.
 * Shared with library_lists.c's Most Played and navigation.c's scrobbler. */
const char *track_name(char *buf, unsigned size, void *t) {
    const char *title = P(t, REC_TITLE);
    if (title && *title) return title;
    const char *name = P(t, REC_NAME), *path = P(t, REC_PATH), *ext = 0;
    if (!name || !path) return name;
    for (; *path; ++path)
        if (*path == '.')
            ext = path;
        else if (*path == '/')
            ext = 0;
    if (!ext) return name;
    unsigned n = strlen(name), e = strlen(ext);
    if (n <= e || strcmp(name + n - e, ext)) return name;
    snprintf(buf, size, "%.*s", (int)(n - e), name);
    return buf;
}

extern void *staged_music(int (*query)(void *), void *arg, int *count);
void *coverflow_album_tracks(void *r) {
    int n;
    return in_order(staged_music(albums, r, &n), r);
}
/* Hide Duplicate Songs: the title tag, then the artist (ASCII case aside), so a card's copies of a
 * song list it once, whatever their disc and track numbers (one copy's DISCNUMBER missing, or its
 * number a playlist's position). A song with no title is never a copy (its path and CUE start tell
 * it apart): disc folders' 01.flac are two. */
static int song_cmp(void *a, void *b) {
    const char *x = P(a, REC_TITLE), *y = P(b, REC_TITLE), *s = P(a, REC_ARTIST),
               *t = P(b, REC_ARTIST);
    int d = strcasecmp(x ? x : "", y ? y : "");
    if (!d && x && *x) d = strcasecmp(s ? s : "", t ? t : "");
    if (d || (x && *x)) return d;
    d = strcmp(P(a, REC_PATH) ? P(a, REC_PATH) : "", P(b, REC_PATH) ? P(b, REC_PATH) : "");
    return d ? d : I(a, REC_CUE_START) - I(b, REC_CUE_START);
}
/* r's tracks as Cover Flow lists and plays them: its covers, All albums, Go to Album and a cover's
 * hold menu (queue_menu.c), the first copy of each song alone under Hide Duplicate Songs; the
 * Unknown card (REC_ID -1), every untagged song of the card's, as it is. */
void *coverflow_cover_tracks(void *r) {
    void *t = coverflow_album_tracks(r);
    return pod_value(POD_CF_DUP_SONGS) && I(r, REC_ID) != -1 ? without_copies(t, song_cmp, 1) : t;
}

/* A label's face at px, in every state the labels style: bold, the theme's (bold itself), by its
 * text as theme_font has it; else stock's regular, as the theme's rows' second lines. */
void panel_font(widget_t *label, int px, int bold) { /* shared with navigation.c */
    const char *face = bold ? theme_face(widget_get_text(label), -1, &px) : (const char *)0;
    font_weight_mark(label, bold && !face && caption_bold());
    face_states(label, face ? face : "default", px);
}

static widget_t *panel_label(widget_t *parent, int x, int y, int w, int h, const char *s, int px,
                             int bold) {
    widget_t *label = text(parent, x, y, w, h);
    widget_use_style(label, "s_scrlabel_white20l");
    widget_set_text_utf8(label, s);
    panel_font(label, px, bold);
    return label;
}

/* A row's title runs to its length's own text, not to the box reserved for the widest length: the
 * length is cut to its measured width plus hscroll_label's two 2 px margins (it scrolls a text
 * wider than its width less those), at the right margin, and the title ends PANEL_TIME_GAP before
 * it. No canvas, or a text that doesn't measure or fit the reserve: the reserve stands. ponytail:
 * measured once at the build, in the default face at 20 px, which is the label's. */
#define PANEL_TIME_GAP 8
static void panel_fit(widget_t *title, widget_t *time, unsigned n) {
    canvas_t *canvas = widget_get_canvas(time);
    if (!canvas) return;
    canvas_set_font(canvas, (const char *)0, 20);
    int w = (int)(canvas_measure_text(canvas, widget_get_text(time), n) + 0.5f);
    if (w <= 0 || w + 4 > I(time, W_W)) return;
    w += 4;
    widget_move_resize(time, BACK_W - 12 - w, 0, w, I(time, W_H));
    widget_resize(title, BACK_W - 12 - w - PANEL_TIME_GAP - 12, I(title, W_H));
}

/* The panel as it stands into fl.back, hidden after: painted by stock on an offline canvas of the
 * screen's size and format, at its screen place, as stock's window snapshots are, so the paint
 * hooks' coordinates hold. The screen's lcd is BGRA8888, as the frame. No canvas, or a layout not
 * the screen's: the paper, so the turn still runs; whether it was painted. */
int flip_capture(void) {
    canvas_t *c = canvas_offline_create(CF_VIEW_W, 320, LCD_BGRA8888);
    const unsigned *fb = 0;
    if (c) {
        canvas_offline_begin_draw(c);
        int sy = I(cf.page, W_Y);
        canvas_translate(c, I(cf.page, W_X), sy);
        widget_set_visible(fl.panel, 1, 0);
        widget_layout(fl.panel);
        widget_paint(fl.panel, c);
        canvas_offline_end_draw(c);
        void *lcd = P(c, CANVAS_LCD);
        if (I(lcd, LCD_W) == CF_VIEW_W && I(lcd, LCD_H) == 320 &&
            I(lcd, LCD_LINE_LENGTH) == CF_VIEW_W * 4 && I(lcd, LCD_FORMAT) == LCD_BGRA8888 &&
            sy + PANEL_Y + BACK_H <= 320)
            fb = (const unsigned *)P(lcd, LCD_OFFLINE_FB);
        if (fb) fb += (sy + PANEL_Y) * CF_VIEW_W + PANEL_X + I(cf.page, W_X);
    }
    unsigned *o = fl.back, paper = bgra(ipod_light() ? scheme()->paper : 0);
    for (int y = 0; y < BACK_H; ++y)
        for (int x = 0; x < BACK_W; ++x) *o++ = fb ? fb[y * CF_VIEW_W + x] | 0xff000000u : paper;
    if (c) canvas_offline_destroy(c);
    widget_set_visible(fl.panel, 0, 0);
    return fb != 0;
}

static int flip_tick(const void *unused);
static void flip_start(int dir) {
    fl.dir = dir, fl.drawn = -1;
    fl.t0 = (unsigned)time_now_ms();
    if (!(fl.timer = timer_add(flip_tick, 0, FLIP_TICK_MS))) flip_done();
    widget_invalidate_force(cf.covers, 0);
}

static int flip_tick(const void *unused) {
    if ((unsigned)time_now_ms() - fl.t0 < FLIP_MS) {
        widget_invalidate_force(cf.covers, 0);
        return 8; /* RET_REPEAT */
    }
    fl.timer = 0;
    flip_done();
    return 0;
}

/* The turn's buffers go, as each turn ends. */
static void flip_drop(void) {
    if (fl.frame) bitmap_destroy(fl.frame);
    free(fl.back);
    fl.frame = 0, fl.back = 0;
}

/* A turn's buffers, both or neither. */
int flip_alloc(void) {
    fl.frame = opaque_frame(CF_VIEW_W, FLIP_H, LCD_BGRA8888);
    fl.back = fl.frame ? calloc(BACK_W * BACK_H, 4) : 0;
    if (!fl.back) flip_drop();
    return fl.back != 0;
}

/* Everything goes; the widgets are the page's, or flip_done's. */
static void flip_free(void) {
    stop_timer(&fl.timer);
    flip_drop();
    memset(&fl, 0, sizeof fl);
}

/* Captions and the wheel's surface: off for the panel, on again for the shelf. */
static void flip_shelf(int on) {
    widget_set_visible(cf.slide, on, 0);
    widget_set_visible(cf.name, on, 0);
    widget_set_visible(cf.artist, on, 0);
}

/* Row i's length, as duration_text has it, or Missing for a gone row. */
static const char *row_time(char *buf, unsigned size, int i) {
    if (!gone || !gone[i]) return duration_text(buf, size, deque_at(cf.tracks, (unsigned)i));
    tk_snprintf(buf, size, "%s", tr("Missing"));
    return buf;
}

/* The album's panel and its first turn, or 0: not this theme or page, or no room, so the text list.
 * Nothing starts until the panel is built and painted: a slow album waits at the cover. Stock's
 * hit test skips insensitive widgets, and the wheel a hidden slide_menu. A playlist's: its name
 * over its count, and each song's artist under its title, as a playlist mixes artists. */
static int flip_open(void *r, int n) {
    if (fl.panel) return 1; /* Centre before flip_close's timer: the panel stands */
    if (!classic_pages() || !cf.covers || !fx.frame || !flip_alloc()) return 0;
    widget_factory_t *f = widget_factory();
    fl.panel = widget_factory_create_widget(f, "view", cf.page, PANEL_X, PANEL_Y, BACK_W, BACK_H);
    fl.sheet = widget_factory_create_widget(f, "view", fl.panel, 0, 0, BACK_W, BACK_H);
    /* Font sizes are AWTK's, a face's whole height: 1.43 of its em in the theme's face. */
    int pl = cf.scoped == PLAYLISTS, row = pl ? PANEL_TWO : theme()->page_row,
        rows = flat_pages() ? CARD_ROWS / row * row : BACK_H - PANEL_HEAD;
    fl.card = flat_pages() ? PANEL_HEAD - 1 + rows + HOLD_FOOT : 0;
    widget_t *view = rows_view(fl.panel, PANEL_HEAD, BACK_W, rows, n, row);
    char name[512];
    int total = 0, timed = n > 0; /* the header's total: only when every song has a length */
    for (int i = 0; i < n; ++i) {
        void *t = deque_at(cf.tracks, (unsigned)i);
        widget_t *item = list_item_create(view, 0, i * row, BACK_W, row);
        widget_use_style(item, "s_listitem_black");
        char duration[24];
        row_time(duration, sizeof duration, i);
        int sec =
            *duration ? duration_seconds(t) : 0; /* empty: switch off, unmeasured or unreadable */
        timed &= sec > 0, total += sec;
        int time_w = strlen(duration) > 5 ? 88 : 66; /* h:mm:ss */
        int end = BACK_W - 12;                       /* a disc caption's (discs.c) */
        widget_t *title = panel_label(item, 12, 0, *duration ? 260 - time_w : 270, pl ? 26 : row,
                                      track_name(name, sizeof name, t), 25, 1);
        if (gone && gone[i])
            widget_set_prop_int(title, "style:normal:text_color", (int)PANEL_MUTED);
        if (*duration) {
            widget_t *label =
                panel_label(item, BACK_W - 12 - time_w, 0, time_w, pl ? 26 : row, duration, 20, 0);
            widget_set_prop_str(label, "style:normal:text_align_h", "right");
            widget_set_prop_int(label, "style:normal:text_color", (int)PANEL_MUTED);
            panel_fit(title, label, (unsigned)strlen(duration));
            end = I(label, W_X) - PANEL_TIME_GAP;
        }
        if (!pl && disc_head(cf.tracks, (unsigned)i)) disc_caption(item, t, end, 0);
        if (pl) {
            const char *by = P(t, REC_ARTIST);
            widget_t *artist = panel_label(item, 12, 25, 270, 20, by ? by : "", 18, 0);
            widget_set_prop_int(artist, "style:normal:text_color", (int)PANEL_MUTED);
        }
        widget_on(item, EVT_CLICK, play, (void *)(long)i);
    }
    /* cf.title: where a row's "File not found" or "Storage unavailable" goes */
    char songs[64], sub[300];
    const char *by = pl ? songs_text(songs, sizeof songs, (unsigned)n) : cover_artist(r);
    if (timed && by) { /* ponytail: a long artist's ellipsis hides the total; a separate label would
                          keep it */
        char time[16];
        toolsTimeItoa(time, total);
        tk_snprintf(sub, sizeof sub, "%s · %s", by, time);
        by = sub;
    }
    cf.title = fl.title =
        panel_label(fl.panel, 12, 1, 270, 33, pl ? P(r, REC_TITLE) : album_name(r), 31, 1);
    fl.artist = panel_label(fl.panel, 12, 30, 270, 20, by, 18, 0);
    panel_ink();
    widget_set_sensitive(cf.covers, 0);
    flip_shelf(0);
    flip_sides();
    flip_capture();
    flip_start(1);
    return 1;
}

/* Return on the panel, once a click's handling is over: its selection and scroll as they stand. */
static int flip_close(const void *unused) {
    cf.timer = 0;
    if (!flip_alloc()) { /* no room to turn back: straight to the covers */
        flip_done();
        return 0;
    }
    flip_capture();
    flip_start(-1);
    return 0;
}

void flip_done(void) {
    int to_panel = fl.dir > 0;
    fl.dir = 0;
    if (to_panel) {
        flip_drop();
        widget_set_visible(fl.panel, 1, 0);
        widget_invalidate_force(cf.page, 0);
        return;
    }
    widget_destroy(fl.panel);
    flip_free();
    cf.title = 0;
    flip_shelf(1);
    to_covers(0);
}

static int playlist_query(void *r) { return getMusicByPlayList(I(r, REC_DISC)); }
extern int music_records(void *list, int discovery); /* navigation.c: spoken tracks left out */
static widget_t *page_under(void);
/* ponytail: Classic's panel builds every row at once (about 3 KB each), so a longer playlist opens
 * in stock's list. 500, under navigation's MAX_ENTRIES (512) for the wheel to reach every row, as
 * Photos' and Up Next's; past it ringnav would need rows it doesn't build. */
#define PANEL_ROWS 500
static int to_tracks(const void *unused) {
    cf.timer = 0;
    int n = 0;
    char name[512];
    void *r = deque_at(cf.albums, (unsigned)cf.album);
    widget_t *under;
    if (cf.tracks) deque_destroy(cf.tracks), cf.tracks = 0;
    free(gone), gone = 0;
    if (cf.scoped == PLAYLISTS) {
        /* Classic's turn: the songs as the playlist's own list shows them, spoken ones left out.
         * Minimal's and Modern's Centre, or a longer playlist (by its count, or, not read yet, by
         * the songs loaded), opens the playlist's own list over the covers, as its row on the
         * Playlists page under them does: Return comes back to them, as from an album's */
        if (classic_pages() && playlist_songs(I(r, REC_DISC)) <= PANEL_ROWS) {
            cf.tracks = staged(playlist_query, r, &n);
            n = music_records(cf.tracks, 0);
        }
        if (!cf.tracks || n > PANEL_ROWS) {
            if (cf.tracks) deque_destroy(cf.tracks), cf.tracks = 0;
            if ((under = page_under())) playlist_open(under, I(r, REC_DISC));
            return 0;
        }
        if ((gone = calloc((unsigned)n + 1, 1))) /* an access() a row, here alone */
            for (int i = 0; i < n; ++i)
                gone[i] = !!access(P(deque_at(cf.tracks, (unsigned)i), REC_PATH), 0);
    } else {
        if (!cf.scoped) {
            cf.saved_album = album_key(r);
            BLOB_IO(LAST_ALBUM, cf.saved_album, 1); /* a power-off on the tracks keeps it too */
        }
        cf.tracks = coverflow_cover_tracks(r);
        n = (int)deque_size(cf.tracks);
    }
    cf.screen = TRACKS;
    if (flip_open(r, n)) return 0;
    /* none in the text list; stock's hit test skips insensitive, not hidden, widgets, and the
     * covers' view over the list would take its taps and swipes */
    if (cf.covers) home_show(cf.covers, 0);
    /* the album over its tracks, all centred, but under a theme's own rows; there, in a list with
     * lengths, each track's artist (the album artist when the album has one) leads its line */
    int centred = theme()->page_title_h;
    const char *aa = centred ? P(r, REC_ALBUM_ARTIST) : "";
    if (!aa) aa = "";
    /* one row height a list, as stock's layouter forces item_height on every row: 64 px with a
     * line under each title once any track has a length, an unknown's left empty but for its
     * artist; without lengths the rows stay one line, so a screen holds as many songs */
    int tall = 0;
    for (int i = 0; i < n && !tall; ++i)
        /* NOLINTNEXTLINE(bugprone-signed-char-misuse): only tested for 0, an empty text */
        tall = *row_time(name, sizeof name, i);
    const char *title = P(r, cf.scoped == PLAYLISTS ? REC_TITLE : REC_ALBUM);
    widget_t *view = tall ? page_list(cf.page, cf.body, &cf.title, title, n, 64) : list(title, n);
    if (centred) widget_set_prop_int(cf.title, "style:normal:font_size", cfs.name_px);
    title_rules();
    /* ponytail: every row is built at once, each with a second label once any song has a length; a
     * recycled pool of rows if a long album or the Unknown Album card drags or runs short of
     * memory. */
    for (int i = 0; i < n; ++i) {
        char duration[24], detail[300];
        void *song = deque_at(cf.tracks, (unsigned)i);
        /* A centred track list's artist for song: aa, the album artist, when set, else the song's
         * own; "" for none, and under a theme's own rows (centred 0). */
        const char *by = *aa || !centred ? aa : P(song, REC_ARTIST), *line = duration;
        by = by ? by : "";
        row_time(duration, sizeof duration, i);
        if (*by && tall) {
            tk_snprintf(detail, sizeof detail, "%s%s%s", by, *duration ? " · " : "", duration);
            line = detail;
        }
        widget_t *row =
            page_row_detail(view, i, track_name(name, sizeof name, song), tall ? line : 0, play);
        if (centred) widget_use_style(widget_get_child(row, 0), "s_scrlabel_white20c");
        if (centred && tall)
            widget_set_prop_str(widget_get_child(row, 1), "style:normal:text_align_h", "center");
        if (cf.scoped != PLAYLISTS && disc_head(cf.tracks, (unsigned)i))
            disc_caption(row, song, 355, centred);
    }
    page_push(view, cf.text_albums && cf.scoped == ARTIST_ALBUMS); /* from a list, not the covers */
    return 0;
}

/* The All albums card: every album's tracks, the covers' order and each album's in album order,
 * from the first, as a library queue (0xff10 would resume one album of the name). ponytail: a
 * query per album; one artist query split back into albums if a large artist drags. */
static int play_all(const void *unused) {
    cf.timer = 0;
    void *all = song_list();
    for (unsigned i = 0; i < deque_size(cf.albums); ++i) {
        void *t = coverflow_cover_tracks(deque_at(cf.albums, i));
        for (unsigned j = 0; j < deque_size(t); ++j) _deque_push_back(all, deque_at(t, j));
        deque_destroy(t);
    }
    if (deque_size(all) && !access(P(deque_at(all, 0), REC_PATH), 0))
        play_folder(all, 0, 0xf001);
    else
        widget_set_text_utf8(cf.name, tr("Storage unavailable"));
    deque_destroy(all);
    return 0;
}

/* The Also Appears On… card and Return from its albums: the albums it appears on (cf.also,
 * coverflow_artist's) and the artist's own trade places, the own centred on the card again. */
static int appears(const void *unused) {
    void *shown = cf.albums;
    cf.timer = 0;
    cf.albums = cf.also, cf.also = shown;
    cf.appearing = !cf.appearing;
    cf.on_sort = !cf.appearing;
    load();
    return 0;
}

/* Display settings' Refresh Cover Flow (navigation.c): the art cache emptied and the albums queried
 * again, both at Coverflow's next open (a page open under Settings keeps what it shows). Stock's
 * Library covers (.sldp, made once per album name, which only a settings reset clears) go too,
 * and AWTK's cached bitmaps with them, as the cover thread writes them again at the same names as
 * rows show. The library generation's step is a songtable write's, which Most Played reads
 * again too. */
void coverflow_refresh_art(void) {
    static const char *const dirs[] = { ART_DIR, PEQ_ROOT "/mnt/mmc/.sldp" };
    /* Playlists open under Settings: its build stopped first, or a 2x2 whose cover goes here would
     * fail and mark the playlist as having none */
    playlist_art_stop();
    for (unsigned i = 0; i < 2; ++i) {
        void *dir = opendir(dirs[i]);
        for (struct dirent *e; dir && (e = readdir(dir));) {
            char path[600];
            snprintf(path, sizeof(path), "%s/%s", dirs[i], e->d_name);
            unlink(path); /* "." and ".." fail harmlessly */
        }
        if (dir) closedir(dir);
    }
    image_manager_unload_all(image_manager());
    ++library_gen;
}

/* The library's order as SORT_FILE holds it, Album when it holds none of all_sorts. */
static int sort_saved(void) {
    int sort = SORT_ALBUM;
    BLOB_IO(SORT_FILE, sort, 0);
    for (unsigned i = 0; i < sizeof all_sorts; ++i)
        if (all_sorts[i] == sort) return sort;
    return SORT_ALBUM;
}

/* Cover Flow settings' Sort: its label ("Sort: Album"), and a press's next order, saved,
 * which Coverflow takes at its next open (load). */
const char *coverflow_sort_name(void) { return sort_text(sort_saved()); }
void coverflow_sort_step(void) {
    int sort = sort_saved();
    unsigned i = 0;
    while (all_sorts[i] != sort) ++i;
    sort = all_sorts[(i + 1) % sizeof all_sorts];
    BLOB_IO(SORT_FILE, sort, 1);
    cf.resort = 1;
}

static void sort_save(void) {
    if (cf.scoped)
        BLOB_IO(RATED_SORT_FILE, cf.sort, 1);
    else
        BLOB_IO(SORT_FILE, cf.sort, 1);
}
/* The covers again in cf.sort. The stock list is kept, so nothing is queried but the order's own
 * ranking. */
static int resorted(const void *unused) {
    cf.timer = 0;
    if (cf.albums != cf.stock) deque_destroy(cf.albums);
    cf.albums = 0;
    load();
    return 0;
}
/* The rated albums' Sort card: the next order, saved, still on the Sort card. */
static int resort(const void *unused) {
    cf.sort = sort_next(1);
    sort_save();
    cf.on_sort = 1;
    return resorted(0);
}
/* The hold menu's Sort on a cover of the library's or the rated albums (queue_menu.c): the page's n
 * orders and the one it has, the library's as saved (Display may have changed it since); 0 for an
 * artist's covers, which have their own order. */
const unsigned char *coverflow_sorts(unsigned *n, int *now) {
    if (cf.scoped && cf.scoped != RATED_ALBUMS) return 0;
    *now = cf.scoped ? cf.sort : sort_saved();
    return page_sorts(n);
}
/* One of them picked on the cover r, saved: the covers again in it, r still at the centre, by the
 * id the kept list has for it in every order (the Unknown card's is -1). The order shown already
 * is left as it is, but Random, dealt again. */
void coverflow_sort_pick(int sort, void *r) {
    if (sort == cf.sort && (cf.scoped || sort == sort_saved()) && sort != SORT_RANDOM) return;
    cf.sort = sort;
    sort_save();
    cf.held_id = I(r, REC_ID);
    if (!cf.scoped) cf.resort = 1; /* a page closed before the load reads it at its next open */
    rearm(&cf.timer, resorted, 0);
}

/* Clicks only schedule: a screen change never destroys the widget whose click is running. */
static int pick(void *ctx, event_t *event) {
    if (cf.held_id) return 0; /* a Sort picked loads first, on the same timer */
    int i = (int)(long)ctx, n = (int)deque_size(cf.albums);
    if (i >= n && cf.scoped == ARTIST_ALBUMS)
        rearm(&cf.timer, i == n && ALSO_CARD ? appears : play_all, 0);
    else if (i == n)
        rearm(&cf.timer, resort, 0);
    else {
        cf.album = i;
        rearm(&cf.timer, to_tracks, 0);
    }
    return 0;
}

/* The page right under an artist's covers or the playlists', the artist's or Playlists, which they
 * close with them (keyup, coverflow_artist, coverflow_playlists), or 0. */
static widget_t *page_under(void) {
    widget_t *wm = window_manager(), *under = 0;
    int mine = cf.scoped == ARTIST_ALBUMS || cf.scoped == PLAYLISTS;
    for (unsigned i = 1, n = mine ? widget_count_children(wm) : 0; i < n; ++i)
        if (widget_get_child(wm, i) == cf.page) under = widget_get_child(wm, i - 1);
    if (under && tk_strcmp(widget_get_prop_str(under, "name", ""),
                           cf.scoped == PLAYLISTS ? "playlist_page" : "artistinfo_page"))
        under = 0;
    return under;
}

/* Return: tracks -> covers (the slide_menu kept its album), preparing -> cancel and covers,
 * covers or the message -> Home, or back out of a scoped page (one album's tracks too). A page
 * opened over this one (Now Playing from a pick) takes keys only from its open event, after the
 * pass's input: a Return before then is dropped, not this page's. Under a dialog or a toast, it
 * is this page's, as before. ponytail: so is one under a dialog over such a page (a volume pop-up
 * a landing's wheel tick opens, then a Return, in one pass); the topmost page under the dialogs
 * would cover it. */
static int keyup(void *ctx, event_t *event) {
    if (I(event, EVENT_KEY) != KEY_RETURN) return 0;
    widget_t *top = window_manager_get_top_window(window_manager());
    if (top && top != cf.page && !tk_strcmp(widget_get_type(top), "window"))
        return 11;  /* RET_STOP */
    if (fl.panel) { /* the panel's way back; during a turn, nothing */
        if (!coverflow_turning()) rearm(&cf.timer, flip_close, 0);
        return 11; /* RET_STOP */
    }
    if ((cf.screen == TRACKS && cf.scoped != ALBUM_TRACKS) || cf.screen == PREPARING)
        rearm(&cf.timer, to_covers, 0);
    else if (cf.appearing)
        rearm(&cf.timer, appears, 0);
    else if (cf.scoped) {
        /* An artist's covers: the unseen artist page under them closes first, unanimated (its
         * own Return is navigator_back too; its cleanup runs on EVT_WINDOW_CLOSE), so Return
         * lands on the Artists list; the playlists' on Library, with Playlists. */
        widget_t *under = page_under();
        if (under) window_manager_close_window_force(window_manager(), under);
        navigator_back();
    } else
        navigator_back_to_home();
    return 11; /* RET_STOP */
}

/* A playlist's art made, or its songs read again: its covers decode again and the captions name
 * its count again. The rows under them, hidden, ask again as the page comes back to the front. */
static void playlist_ready(int cd_num) {
    if (!cf.slide || cf.scoped != PLAYLISTS) return;
    cf.titled = 0; /* the next frame, or changed below, names the centre's count again */
    for (int i = 0; i < fx_slots(); ++i) {
        void *r = fx.album[i] ? deque_at(cf.albums, (unsigned)fx.album[i] - 1) : 0;
        if (r && I(r, REC_DISC) == cd_num) fx.art[i] = 0, fx.drawn = 0;
    }
    if (!fx.frame) changed(0, 0); /* the flat covers' images, by name */
    widget_invalidate_force(cf.page, 0);
}

static int closed(void *ctx, event_t *event) {
    if (ctx != cf.page) return 0; /* a page scoped_open closed already */
    coverflow_position_reset();
    stop_timer(&cf.title_timer);
    stop_timer(&pl_again);
    tc.down = 0;
    th.on = 0; /* the poll kept the album named (the page may be part-destroyed here) */
    coverflow_letter(0, 0, 0); /* a held letter has no lift left to end it, and its surface goes */
    if (cf.saved_album) BLOB_IO(LAST_ALBUM, cf.saved_album, 1);
    flip_free();
    drop();
    cf.held_id = 0; /* a Sort picked whose load the close took (coverflow_sort_pick) */
    cf.page = cf.body = cf.covers = cf.slide = 0;
    if (cf.scoped == RATED_ALBUMS) {
        if (cf.albums != cf.stock) deque_destroy(cf.albums);
        deque_destroy(cf.stock);
        cf.stock = cf.all_stock;
        cf.sort = cf.all_sort;
    } else if (cf.scoped)
        deque_destroy(cf.albums);
    if (cf.also) deque_destroy(cf.also), cf.also = 0;
    cf.appearing = 0;
    if (cf.scoped) cf.albums = cf.all_albums;
    if (cf.scoped == PLAYLISTS && playlist_art_ready == playlist_ready) playlist_art_ready = 0;
    cf.scoped = 0;
    cf.text_albums = 0;
    return 0;
}

/* A Coverflow page: the covers' moves and release are taken here (touch). */
static widget_t *open_page(void) {
    cf_restyle();
    widget_t *page = page_open("coverflow_page", closed, keyup);
    static const unsigned short kinds[] = { EVT_POINTER_MOVE_BEFORE, EVT_POINTER_UP_BEFORE,
                                            EVT_POINTER_ABORT };
    for (unsigned k = 0; page && k < sizeof kinds / sizeof *kinds; ++k)
        widget_on(page, kinds[k], touch, 0);
    return page;
}

static int coverflow_open(void *ctx, event_t *event) {
    if (cf.page || !(cf.page = open_page())) return 0;
    load();
    return 0;
}

/* A scoped page: a Coverflow already open (played from, under Now Playing's Go to Artist, issue
 * #73) closes once the new one is up, with an artist page under it: there is one page's state.
 * ponytail: Return then skips it; stack the state if that is missed. */
static int scoped_open(void) {
    widget_t *old = cf.page, *under = page_under(), *page = open_page();
    if (!page) return 0; /* the old page and its state stay */
    if (old) {
        closed(old, 0);
        window_manager_close_window_force(window_manager(), old);
        if (under) window_manager_close_window_force(window_manager(), under);
    }
    cf.page = page;
    return 1;
}

/* An artist's and the playlists' covers open over their page, which opened unseen and shows again
 * under them at once (navigation.c's cf_veil): an open animation's snapshot of the page underneath
 * would be that page, never seen, not the list they were picked from. So they cut in, and take the
 * theme's hint back once open, for their close. */
static int cut_in_done(void *page, event_t *event) {
    motion_open(page, "coverflow_page");
    return 7; /* RET_REMOVE: once */
}
static void cut_in(void) {
    const char *hint = widget_get_prop_str(cf.page, "anim_hint", (void *)0); /* a window's: 0 */
    if (!hint || !*hint) return;
    widget_set_prop_str(cf.page, "open_anim_hint", "");
    widget_on(cf.page, EVT_WINDOW_OPEN, cut_in_done, cf.page);
}

/* The words and marks that join the names an Artist tag credits: "A, B & C feat. D", "E / F",
 * "G (with H)", "I、J". ponytail: a name that is part of a duo's ("Hall" in "Hall & Oates") reads
 * as credited too, and "and", "x" and "vs" join nothing, so "A and B" credits neither. */
static const char *const joins[] = {
    ",", "&", ";", "/", "(", ")", "\xe3\x80\x81", "feat.", "feat", "ft.", "ft", "featuring", "with"
};
static int letter(int c) { return (unsigned)((c | 32) - 'a') < 26u; }
/* Tag's start, or a join, before p (after 0), or its end, or a join, from p (after 1), spaces
 * aside. A word's join ("feat", "with") has no letter on its far side from the name: the near side
 * is not checked here; the GLOB term (coverflow_artist_songs) keeps the name a whole word. */
static int joined(const char *tag, const char *p, int after) {
    if (after)
        while (*p == ' ') ++p;
    else
        while (p > tag && p[-1] == ' ') --p;
    if (after ? !*p : p == tag) return 1;
    for (unsigned k = 0; k < sizeof joins / sizeof *joins; ++k) {
        unsigned n = strlen(joins[k]);
        const char *at = after ? p : p - n;
        if ((after || (unsigned)(p - tag) >= n) && !strncasecmp(at, joins[k], n) &&
            (!letter(joins[k][0]) || (after ? !letter(at[n]) : at == tag || !letter(at[-1]))))
            return 1;
    }
    return 0;
}
/* Tag credits name: all of it, or one of the names it joins (joins), ASCII case aside, so "A feat.
 * B" credits B and neither "Avalanche" Ava nor "Queen Latifah" Queen. */
static int credits(const char *tag, const char *name) {
    unsigned n = strlen(name);
    for (const char *p = tag; tag && (p = strcasestr(p, name)); ++p)
        if (joined(tag, p, 0) && joined(tag, p + n, 1)) return 1;
    return 0;
}
/* An artist's songs as coverflow_artist_songs reads them: its name, as Album Artist's (artist_type
 * 1) or Artist's, and the deque of the songs that credit it besides. */
static struct {
    const char *name;
    int album_artist;
    void *songs;
} guest;
/* That read's where term, which navigation.c's library_query adds to stock's, and gives its rows
 * to coverflow_guest_row, while set, on the reading thread alone: stock's Add to Playlist thread
 * (batch_add_file) runs its own queries through library_query meanwhile. */
const char *cf_guests_where;
unsigned long cf_guests_thread;
/* That read's rows (select *'s: songer the fifth column, albumsonger the ninth): the artist's own,
 * as stock's where matches them (its Artist, under Album Artist its album artist else its Artist,
 * the name ASCII case aside, as LIKE), to stock's row maker, as before; a song whose Artist tag
 * credits the name (credits) the same into guest.songs; any other, nothing. */
int coverflow_guest_row(void *ctx, int n, char **v, char **c) {
    if (n < 9) return db_song_row_callback(ctx, n, v, c);
    const char *own = guest.album_artist && v[8] && *v[8] ? v[8] : v[4];
    if (own && (!strcasecmp(own, guest.name) ||
                (tag_split_artists() && tag_split_has(own, guest.name, 1))))
        return db_song_row_callback(ctx, n, v, c);
    if (!credits(v[4], guest.name)) return 0;
    void *dir = P(tools_pdeq_directory, 0);
    P(tools_pdeq_directory, 0) = guest.songs;
    n = db_song_row_callback(ctx, n, v, c);
    P(tools_pdeq_directory, 0) = dir;
    return n;
}
/* The longest name with guests: past it the where could outgrow library_query's 2 KB. */
#define GUEST_NAME 160
/* name for a LIKE (glob 0) or a GLOB, in lower case as lower() puts the tag and its * ? [ in
 * brackets; ' doubled for SQL. */
static void pattern(char *q, const char *name, int glob) {
    for (const unsigned char *s = (const void *)name; *s; ++s) {
        unsigned c = *s;
        if (glob && (c == '*' || c == '?' || c == '['))
            *q++ = '[', *q++ = (char)c, c = ']';
        else if (c == '\'')
            *q++ = '\'';
        *q++ = (char)(glob && c - 'A' < 26u ? c + 32 : c);
    }
    *q = 0;
}
/* navigation.c's artist_albums on the load that hands an artist's albums to its covers: query
 * (artist_songs, stock's name query) staged as staged_music, and in *guests (the caller's) the
 * songs whose Artist tag credits name besides (coverflow_guest_row), from the same read. There is
 * no songer index, so stock's where reads the whole table already; ORed onto it, a LIKE and a
 * whole-word GLOB, the GLOB only past the LIKE, pass C only the tags that could credit it, so a
 * one-letter name makes no row of every tag with its letter in. *guests 0, and stock's query
 * alone, for an empty name, one past GUEST_NAME, or one with % or _, which stock's where matches as
 * LIKE's wildcards, so the songs it calls the artist's would not be those it names. ponytail: such
 * an artist has no Also Appears On… card, and case is ASCII's alone, as LIKE's: "BJÖRK" is not
 * "Björk"; escaping the wildcards (LIKE … ESCAPE) in stock's where would give those names one. */
void *coverflow_artist_songs(int (*query)(void *), const char *name, void **guests) {
    char like[GUEST_NAME * 2 + 1], glob[GUEST_NAME * 3 + 1], where[GUEST_NAME * 5 + 80];
    unsigned n = name ? strlen(name) : 0;
    int count;
    *guests = 0;
    if (n && n <= GUEST_NAME && !strrchr(name, '%') && !strrchr(name, '_')) {
        pattern(like, name, 0), pattern(glob, name, 1);
        tk_snprintf(where, sizeof where,
                    " or (songer like '%%%s%%' and ' '||lower(songer)||' ' glob "
                    "'*[^a-z0-9]%s[^a-z0-9]*')",
                    like, glob);
        guest.name = name, guest.album_artist = I(artist_type, 0) == 1;
        guest.songs = *guests = song_list();
        cf_guests_where = where, cf_guests_thread = pthread_self();
    }
    void *songs = staged_music(query, 0, &count);
    cf_guests_where = 0;
    return songs;
}
/* The Also Appears On… card's albums: guests' albums with no song in own (the artist's albums,
 * album_cmp), one each, as Coverflow's rows less copies (music_albums, album_copies), in the
 * artist page's order (coverflow_by_year); 0 for none, so no card. */
static void *appearances(void *guests, void *own) {
    unsigned m = 0, k = 0;
    row_t *v = guests && deque_size(guests) ? album_rows(own, &m, album_cmp, 0) : 0,
          *w = v ? album_rows(guests, &k, album_cmp, 0) : 0;
    void *out = song_list();
    for (unsigned i = 0; w && i < k; ++i)
        if ((!i || album_cmp(w[i - 1].a, w[i].a)) && album_in(v, m, w[i].a) < 0)
            _deque_push_back(out, w[i].a);
    free(v), free(w);
    if (deque_size(out)) out = album_copies(music_albums(out, 1));
    if (deque_size(out)) return coverflow_by_year(out), out;
    deque_destroy(out);
    return 0;
}

/* Display settings' Artist albums: Coverflow (navigation.c): albums, coverflow_split's, as the
 * covers, which the page owns, with the albums of guests (coverflow_artist_songs', or 0; the
 * caller's) as its Also Appears On… card's; 0 when there are none, and albums is the caller's. */
int coverflow_artist(void *albums, void *guests) {
    if (!deque_size(albums)) return 0;
    void *music = _create_deque("stSongInfo");
    deque_init_copy(music, albums);
    music = album_copies(music_albums(music, 1));
    if (!deque_size(music) || !scoped_open()) {
        deque_destroy(music);
        return 0;
    }
    cf.text_albums = pod_value(POD_ARTIST_CF) == 2;
    if (cf.text_albums) /* List: rows, never the flow, so no split in or out (empties both hints) */
        widget_set_prop_str(cf.page, "anim_hint", "");
    else
        cut_in();
    cf.also = appearances(guests, albums);
    deque_destroy(albums);
    albums = music;
    cf.all_albums = cf.albums;
    cf.albums = albums;
    cf.scoped = ARTIST_ALBUMS;
    load();
    return 1;
}

/* Go to Album from a Coverflow song (queue_menu.c's qm_goto) and Era's albums: r's tracks alone, no
 * covers under them, so Return closes the page; 0 when it has none. */
int coverflow_goto_album(void *r) {
    void *t = coverflow_album_tracks(r), *one;
    unsigned n = deque_size(t);
    deque_destroy(t);
    if (!n || !(one = _create_deque("stSongInfo"))) return 0;
    deque_init(one);
    _deque_push_back(one, r);
    if (!scoped_open()) {
        deque_destroy(one);
        return 0;
    }
    /* no covers, so no split in or out: an empty anim_hint is both hints */
    widget_set_prop_str(cf.page, "anim_hint", "");
    cf.all_albums = cf.albums;
    cf.albums = one;
    cf.scoped = ALBUM_TRACKS;
    cf.covers = cf.slide = cf.name = cf.artist = 0;
    cf.album = 0;
    cf.body =
        widget_factory_create_widget(widget_factory(), "view", cf.page, 0, 0, 375, client_h());
    to_tracks(0);
    return 1;
}

/* The open page shows r's album alone (coverflow_goto_album): Go to Album has nowhere new to go. */
int coverflow_shows_album(void *r) {
    return cf.page && cf.scoped == ALBUM_TRACKS && !album_cmp(deque_at(cf.albums, 0), r);
}

/* Library Ratings' Albums (ratings.c): the albums rate_kept gives 1 to 5 hearts, as covers with the
 * rated Sort card alone; 0 when none is. */
int coverflow_rated(void) {
    int n;
    void *all = staged(albums, 0, &n), *rated = _create_deque("stSongInfo");
    if (n > 0) all = split(all, 0);
    all = music_albums(all, 0);
    deque_init(rated);
    for (unsigned i = 0; i < deque_size(all); ++i)
        if (rate_kept(1, album_id(deque_at(all, i)))) _deque_push_back(rated, deque_at(all, i));
    deque_destroy(all);
    rated = album_copies(rated);
    if (!deque_size(rated) || !scoped_open()) {
        deque_destroy(rated);
        return 0;
    }
    if (!cf.sort_read) BLOB_IO(SORT_FILE, cf.sort, 0), cf.sort_read = 1;
    cf.all_sort = cf.sort, cf.all_stock = cf.stock, cf.all_albums = cf.albums;
    cf.sort = SORT_RATING; /* unless saved */
    BLOB_IO(RATED_SORT_FILE, cf.sort, 0);
    cf.stock = rated, cf.albums = 0;
    cf.scoped = RATED_ALBUMS;
    load();
    return 1;
}

/* The playlists read again (stock's getAllPlayList, the page under them keeping its own list) as
 * the covers come back to the front or from a playlist's songs, as after More's Rename or Delete,
 * Edit Playlist or Add to Playlist made from them: changed, the covers again, the centre on its
 * playlist or, deleted, the one in its place; none left, the covers close for the list. Their
 * songs too, by the art's worker: a changed count or art names and decodes its cover again
 * (playlist_ready). ponytail: a header query and a songs' read per return to the covers; a hook on
 * every playlist write would save them. */
static int all_playlists(void *unused) { return getAllPlayList(); }
static int playlists_again(const void *unused) {
    pl_again = 0;
    if (cf.scoped != PLAYLISTS || cf.screen != COVERS || !cf.slide || cf.timer) return 0;
    int n;
    void *now = staged(all_playlists, 0, &n), *was = centred(cf.page, 1);
    unsigned k = deque_size(now), c = (unsigned)I(cf.slide, SLIDE_INDEX),
             same = k == deque_size(cf.albums);
    for (unsigned i = 0; same && i < k; ++i) {
        void *a = deque_at(now, i), *b = deque_at(cf.albums, i);
        same = I(a, REC_DISC) == I(b, REC_DISC) && !tk_strcmp(P(a, REC_TITLE), P(b, REC_TITLE));
    }
    if (same || n < 0) {
        deque_destroy(now);
    } else if (!k) {
        deque_destroy(now);
        window_manager_close_window_force(window_manager(), cf.page);
    } else {
        unsigned at = 0;
        while (was && at < k && I(deque_at(now, at), REC_DISC) != I(was, REC_DISC)) ++at;
        cf.album = (int)(at < k ? at : c < k ? c : k - 1);
        deque_destroy(cf.albums);
        cf.albums = now;
        load();
    }
    if (cf.scoped != PLAYLISTS) return 0; /* closed */
    /* covers left on the placeholder by a stop of the art's builds under them (USB Storage,
     * Refresh Cover Flow) ask again: a build, or the known none from playlist_art's table */
    for (int i = 0; fx.tex && i < fx_slots(); ++i)
        if (fx.art[i] == FX_PLACEHOLDER) fx.art[i] = 0, fx.drawn = 0;
    if (!fx.frame) changed(0, 0); /* the flat covers' images, by name */
    widget_invalidate_force(cf.page, 0);
    playlist_art_refresh();
    return 0;
}
static int playlists_front(void *ctx, event_t *event) {
    if (cf.scoped == PLAYLISTS) rearm(&pl_again, playlists_again, 0);
    return 0;
}

/* Playlists, when Display's Playlist View is Cover Flow (playlists.c opens them over the Playlists
 * page): lists (p_deque_playlist), the containers, as covers, which the page copies; their art
 * playlist_art.c's, each cover filled in as its file is made. 0 when there are none. */
int coverflow_playlists(void *lists) {
    void *mine = lists && deque_size(lists) ? _create_deque("stSongInfo") : 0;
    if (!mine) return 0;
    deque_init_copy(mine, lists);
    if (!scoped_open()) {
        deque_destroy(mine);
        return 0;
    }
    cut_in();
    cf.all_albums = cf.albums;
    cf.albums = mine;
    cf.scoped = PLAYLISTS;
    cf.album = 0;
    widget_on(cf.page, EVT_WINDOW_FOREGROUND, playlists_front, 0);
    playlist_art_ready = playlist_ready;
    load(); /* the songs' hashes and counts: playlists.c asked for them as the list was built */
    return 1;
}

/* The playlists' covers closed, unanimated, for their hold's New Playlist and Select Playlists…:
 * the Playlists page under them, or 0 when they aren't up. */
widget_t *coverflow_playlists_close(void) {
    widget_t *under = cf.scoped == PLAYLISTS ? page_under() : 0;
    if (under) window_manager_close_window_force(window_manager(), cf.page);
    return under;
}

/* The queue's playing record, or 0; *pos and *n get its index and the queue length. */
void *queue_now(unsigned *pos, unsigned *n) {
    void *queue = P(mcl_pdeqplaylist, 0);
    *pos = *(volatile unsigned *)MCL_POS;
    *n = queue ? deque_size(queue) : 0;
    return *pos < *n ? deque_at(queue, *pos) : (void *)0;
}
/* 1 while the queue has a song at its place, playing, paused or stopped: what Now Playing shows
 * (np_sync), so Home lists its row (coverflow_home_layout) and the page opens to look
 * (ringnav_playing). Internet Radio, Spotify and stock's AirPlay receiver have their own pages. */
int queue_loaded(void) {
    unsigned at, n;
    return queue_now(&at, &n) != 0;
}

/* r's REC_ALBUM, REC_ARTIST, REC_ALBUM_ARTIST or REC_TITLE as the player parsed it from the file,
 * once it has parsed r's; else the record's own. Folder plays' records, and those of the next
 * folder, which stock queues when a folder play ends (on_player_autochange), carry no tags (issue
 * #7). */
const char *now_tag(void *r, int field) {
    if (!r) return (void *)0;
    if (!tk_strcmp((const char *)g_play_id3_info, P(r, REC_PATH)))
        return (const char *)g_play_id3_info + (field == REC_ALBUM          ? ID3_ALBUM
                                                : field == REC_TITLE        ? ID3_TITLE
                                                : field == REC_ALBUM_ARTIST ? ID3_ALBUM_ARTIST
                                                                            : ID3_ARTIST);
    return P(r, field);
}

#define HOME_PW (375 - HOME_SPLIT_W) /* Split's art panel, client_h() high */
/* iPod Home (docs/ipod.md): the playing track's art beside the list. */
static struct {
    widget_t *win, *art, *list, *sets; /* sets: the Settings list, in the list's place while open */
    widget_t *lib;         /* the Library's rows the same way: only a set with home_lib has it */
    widget_t *stream;      /* and Streaming's */
    widget_t *carousel[3]; /* Home: Carousel's slide_menu and its img_left, img_right */
    unsigned key, repaint; /* repaint: the timer of home_repaint */
    /* drift: home_drift's timer; drift_ms: the pan's phase, ms shown */
    unsigned drift, drift_ms, drift_last;
    /* home_tex's zoomed cover (tw 0: the still stock image, which never pans) and the panel's
     * frame, drawn from it at du dv (1/256 px, -1 for none yet); ring: home_render's rows */
    unsigned *tex;
    void *frame;
    int tw, rx, ry, u0, v0, du, dv;
    int pane;      /* no cover shows: coverflow_home_clip paints the theme's pane */
    widget_t *row; /* the highlighted row and what it shows in the pane (PANE_*) */
    widget_t *row_image,
        *row_label; /* a Streaming row's image and name widgets, found once per row */
    void *svc;      /* a card app's icon at the pane's size (pane_scaled), its name */
    char svc_name[72];
    /* the Shortcut's card app's pane.png in the theme's look (pane_app), its file and look; look
     * -1: the file can't be drawn */
    void *app;
    char app_name[72];
    int app_look;
    int kind;
    /* the pane's captions, read off the wheel's path (home_counts), 0 unknown; counted: songs and
     * albums answer asked, the library_gen they were asked at; counting: 1 count_worker runs, 2 it
     * has answered in got_*; pane_read: when home_pane_read last ran, | 1, 0 never */
    int songs, albums, services, games, free_tenths, counted;
    volatile int counting;
    int got_songs, got_albums;
    unsigned long count_thread;
    unsigned asked, pane_read, count_timer, pane_timer;
    unsigned ring[4][HOME_PW];
    int clip[4]; /* the canvas clip while the art paints, restored after */
    int clipped;
    int playing; /* Now Playing's row shown, as last laid out (queue_loaded) */
} home __attribute__((section(".scratch")));
extern int ipod_home(void), ipod_home_shown(void), shortcut_is_app(void),
    home_shortcut_open(void *, event_t *), home_lib_on(void), row_preview_on(void),
    show_q2pod(void), library_search(void);
extern void library_rows(widget_t *list), stream_rows(widget_t *list);
extern void home_pane_read(int *services, int *games, int *free_tenths);
extern int msg_counting(void);
extern const unsigned flat_ink[2]; /* flat.c */
extern const char *ipod_home_shortcut(void), *shortcut_app(void);
/* Split's menu width; the art fills the rest. */

/* player_parsecover_thd writes the playing track's cover and then sets g_playcover_type, as Now
 * Playing reads it: 1 embedded, 2 folder image, 4 downloaded; 0 while parsing or stopped, 3 none.
 * Tidal's (5) is keyed by its online URL, never a queue path, so Home leaves it out. */
static const char *const player_covers[] = { 0, "file://" PEQ_ROOT "/tmp/coverpic.jpg",
                                             "file://" PEQ_ROOT "/tmp/externpic.jpg", 0,
                                             "file://" PEQ_ROOT "/tmp/externpic.jpg" };

/* The player's file (now_cover's) as last written: its size and modification time, 0 for none. The
 * art's keys take it: a card app's URL queue has no path and a cover by URL leaves g_lastcover_url
 * empty, so type and path are the same for every song, and stock clears its request before the
 * download, so only the file tells one song's cover from the last, even one downloaded after the
 * next song's request. The cover thread waits 100 ms between covers, so two writes never share a
 * time. o32 stat: st_size word 12, st_mtime word 16, its nanoseconds 17.
 * ponytail: a stat of tmpfs each time a key is made. */
unsigned now_cover_written(const char *file) {
    unsigned st[36];
    if (!file || __xstat(3, file + 7, st)) return 0; /* past "file://" */
    return hash_bytes(hash_bytes(FNV_SEED, (const unsigned char *)&st[12], 4),
                      (const unsigned char *)&st[16], 8);
}

/* The player's cover of r: its type once the cover thread has parsed r (g_lastcover_url is its
 * path), else 0, and *file that type's file, or 0. */
unsigned char now_cover(void *r, const char **file) {
    const char *path = r ? P(r, REC_PATH) : (void *)0;
    unsigned char type =
        path && !tk_strcmp((const char *)g_lastcover_url, path) ? g_playcover_type : 0;
    *file = type < sizeof(player_covers) / sizeof(*player_covers) ? player_covers[type] : 0;
    return type;
}

/* Repaint every window once the paint that changed the art is over: AWTK drops what a paint
 * invalidates when the frame ends, so the new art would reach only regions repainted later. */
static int home_repaint(const void *unused) {
    home.repaint = 0;
    widget_invalidate_force(window_manager(), 0);
    return 0; /* RET_REMOVE */
}

/* One axis of the pan (an iPod classic's menu art): 0 to range px and back over 2 x period ms, in
 * 1/256 px. range is a tenth of a cover within DRIFT_TEXELS (under 100 px), so 32 bits hold it. */
static int drift_at(int range, unsigned period) {
    unsigned t = home.drift_ms % (2 * period);
    return (int)((unsigned)range * 256 * ((t < period ? t : 2 * period - t) >> 4) / (period >> 4));
}

/* Where the panel's top left is in the zoomed cover, in 1/256 px: the old crop, then the pan. */
static int pan_u(void) { return home.u0 * 256 + drift_at(home.rx, DRIFT_X_MS); }
static int pan_v(void) { return home.v0 * 256 + drift_at(home.ry, DRIFT_Y_MS); }

/* A step repaints only the panel, once the pan has moved; coverflow_home_clip draws it. */
static void pane_invalidate(void) {
    int pane[4] = { HOME_SPLIT_W, 0, HOME_PW, client_h() }; /* rect_t, in the parent */
    widget_invalidate_force(P(home.art, W_PARENT), pane);
}

/* What a highlighted row shows in Split's pane (theme()->pane_icon_x): Now Playing's and the
 * Library's rows the cover, or with none the note and a count; the others their icon and
 * caption. */
enum {
    PANE_NOW,
    PANE_LIBRARY,
    PANE_SHUFFLE,
    PANE_COVERFLOW,
    PANE_FOLDER,
    PANE_GAMES,
    PANE_ROCKBOX,
    PANE_STREAM,
    PANE_SETTINGS,
    PANE_SERVICE /* Streaming's list: home.row's icon and name */
};
static const char *const pane_icons[] = { "classic_light_note",        "classic_light_note",
                                          "classic_light_icon_note",   "classic_light_icon_stack",
                                          "classic_light_icon_folder", "classic_light_icon_game",
                                          "classic_light_icon_game",   "classic_light_icon_wave",
                                          "classic_light_icon_gear" };
static int pane_covers(void) { return home.kind <= PANE_LIBRARY && !home.pane; }
/* A row's image: the theme's, or in the flat look the flat family's (tools/art.py flat_pane_*), the
 * ink's (_l) on the light half's pane; a flat pane that doesn't follow the rows shows the note. */
static const char *pane_art(unsigned kind, char *to, unsigned size) {
    if (!flat_pages()) return pane_icons[kind];
    const char *name = pane_icons[kind] + sizeof "classic_light_" - 1;
    if (!theme()->pane_icon_x || !tk_strcmp(name, "icon_note"))
        name = "note"; /* the same drawing */
    tk_snprintf(to, (int)size, FLAT_ART "pane_%s%s", name, ipod_light() ? "_l" : "");
    return to;
}

/* The pan runs only while it shows: Home on top and not sliding (its snapshot would not move), the
 * screen lit, a cover that pans (the placeholder does not; Full never paints the art), on a row
 * that shows it. */
static int drift_live(void) {
    widget_t *wm = window_manager();
    return home.tw && pane_covers() && g_backlight_status && !g_lockscreen_pageflag &&
           window_manager_get_top_window(wm) == home.win && !window_manager_is_animating(wm);
}

/* The pan's step; once it no longer shows the timer goes, and the next Home paint arms it again
 * at the same phase. Steps are capped, so a stalled loop never jumps. */
static int home_drift(const void *unused) {
    if (!drift_live()) return (int)(home.drift = 0); /* RET_REMOVE */
    unsigned now = time_now_ms(), step = now - home.drift_last;
    home.drift_last = now;
    /* modulo a whole number of both axes' cycles, so it never wraps mid-cycle */
    home.drift_ms = (home.drift_ms + (step < DRIFT_MAX_STEP_MS ? step : DRIFT_MAX_STEP_MS)) %
                    (2u * DRIFT_X_MS * DRIFT_Y_MS);
    if (pan_u() != home.du || pan_v() != home.dv) pane_invalidate();
    return 8; /* RET_REPEAT */
}

/* A w x h image's size just covering the panel at its proportions; unknown sizes fill it. */
static void home_fit(unsigned w, unsigned h, int *fw, int *fh) {
    int pw = HOME_PW, ph = client_h();
    *fw = pw, *fh = ph;
    if (w && h && w <= 8192 && h <= 8192) {
        if ((unsigned)pw * h > (unsigned)ph * w)
            *fh = (int)(((unsigned)pw * h + w - 1) / w);
        else
            *fw = (int)(((unsigned)ph * w + h - 1) / h);
    }
}

/* home_sharpen's kernel on one channel, the low byte of each texel given: inlined a channel, as a
 * loop over the three would shift by a variable and branch for every one. */
HOT unsigned sharpened(unsigned prev, unsigned c, unsigned next) {
    int v = (6 * (int)(c & 255) - (int)(prev & 255) - (int)(next & 255) + 2) >> 2;
    return (unsigned)(v < 0 ? 0 : v > 255 ? 255 : v);
}

/* [-1,6,-1]/4 along n opaque texels step apart, in place, rounded and clamped a channel; the ends
 * are their own neighbours. Bilinear kept a whole-pixel frame's texels and mixed a half-pixel
 * one's 50/50, so the pan's sharpness pulsed as its phase turned. home_render's cubic B-spline
 * blurs every phase about alike but is soft on its own; this brings the detail back, about twice
 * the old [1,2,1]/4 and bilinear's, and the pulse stays small (a tenth of the sharpness on a
 * photo, a fifth on lettering).
 * ponytail: the frame costs about 2.3x the bilinear's, five a second while Home is lit; an exact
 * cubic-spline prefilter (an IIR each way) sharpens no more than this does here. */
void home_sharpen(unsigned *t, int n, int step) { /* test/coverflow.py */
    unsigned prev = t[0];
    for (int i = 0; i < n; ++i) {
        unsigned c = t[i * step], next = i + 1 < n ? t[(i + 1) * step] : c;
        t[i * step] = 0xff000000u | sharpened(prev, c, next) |
                      sharpened(prev >> 8, c >> 8, next >> 8) << 8 |
                      sharpened(prev >> 16, c >> 16, next >> 16) << 16;
        prev = c;
    }
}

/* The decoded image (data, stride, channel order o, w x h) box filtered to aw x ah texels at out,
 * ostride texels a row, over paper (a texel, red low). Alpha-weighted sums, so only the average
 * divides; at most 4 x 4 samples a texel, so a huge embedded cover filters as quickly as a small
 * one. */
static void box_filter(const unsigned char *data, unsigned stride, const unsigned char *o,
                       unsigned w, unsigned h, unsigned *out, int ostride, int aw, int ah,
                       unsigned paper) {
    for (int y = 0; y < ah; ++y) {
        unsigned *px_out = out + y * ostride;
        unsigned y0 = (unsigned)y * h / (unsigned)ah, y1 = (unsigned)(y + 1) * h / (unsigned)ah;
        y1 += y1 == y0;
        for (int x = 0; x < aw; ++x) {
            unsigned x0 = (unsigned)x * w / (unsigned)aw, x1 = (unsigned)(x + 1) * w / (unsigned)aw;
            x1 += x1 == x0;
            unsigned r = 0, g = 0, b = 0, a = 0, n = 0, xs = (x1 - x0 + 3) / 4 * 4,
                     ys = (y1 - y0 + 3) / 4;
            for (unsigned sy = y0; sy < y1; sy += ys)
                for (const unsigned char *px = data + sy * stride + x0 * 4,
                                         *end = data + sy * stride + x1 * 4;
                     px < end; px += xs, n += 255) {
                    unsigned k = px[o[3]];
                    r += px[o[0]] * k, g += px[o[1]] * k, b += px[o[2]] * k, a += k;
                }
            unsigned m = n - a;
            /* NOLINTNEXTLINE(clang-analyzer-core.DivideZero): n >= 255: x1 > x0, y1 > y0 */
            *px_out++ = 0xff000000u | (r + (paper & 255) * m) / n |
                        (g + (paper >> 8 & 255) * m) / n << 8 |
                        (b + (paper >> 16 & 255) * m) / n << 16;
        }
    }
}

/* The cover at url, box filtered once to its fit zoomed DRIFT_ZOOM_PCT (home.tex, tw x th) and
 * composited over the page as Coverflow's decode does, for the pan to draw from. It pans across
 * the zoom's margin only (rx ry), from the old crop (u0 v0), so its edges never show. 1 when it
 * pans, -1 when nothing loads, 0 for a 16-bit decode or a cover too long for DRIFT_TEXELS, which
 * the stock fill shows still. home.tex holds it inside a border of its edges, a texel left and
 * above and two right and below (aw + 3 texels a row): home_render reads that far past the panel.
 * ponytail: only the playing track's cover, no iPod slideshow of library covers or crossfades;
 * library thumbnails are too small for the panel, so each change would decode a full cover. Light
 * Mode's paper behind a transparent cover changes with the next cover. */
static int home_tex(const char *url) {
    static const unsigned char at[4][4] = BITMAP_RGBA_AT;
    unsigned bitmap[64]; /* bitmap_t */
    if (widget_load_image(home.art, url, bitmap)) return -1;
    unsigned w = bitmap[0], h = bitmap[1], format = ((unsigned short *)bitmap)[7] - 1u;
    int fw, fh;
    home_fit(w, h, &fw, &fh);
    int aw = fw * DRIFT_ZOOM_PCT / 100, ah = fh * DRIFT_ZOOM_PCT / 100;
    const unsigned char *data = 0;
    if (!home.frame) home.frame = opaque_frame(HOME_PW, client_h(), 1);
    if (home.frame && format < 4 && w && h && w <= 8192 && h <= 8192 && aw <= DRIFT_TEXELS / ah) {
        free(home.tex);
        home.tex = calloc((unsigned)(ah + 3) * (unsigned)(aw + 3), 4);
        data = home.tex ? bitmap_lock_buffer_for_read(bitmap) : 0;
    }
    if (data) {
        unsigned stride = bitmap_get_line_length(bitmap), paper = RGBA(flat_page()) & 0xffffff;
        int ts = aw + 3;                   /* home.tex's row, its border included */
        unsigned *tex = home.tex + ts + 1; /* texel 0, 0 */
        box_filter(data, stride, at[format], w, h, tex, ts, aw, ah, paper);
        bitmap_unlock_buffer(bitmap);
        for (int y = 0; y < ah; ++y) home_sharpen(tex + y * ts, aw, 1);
        for (int x = 0; x < aw; ++x) home_sharpen(tex + x, ah, ts);
        for (int y = 0; y < ah; ++y) {
            unsigned *row = tex + y * ts;
            row[-1] = row[0], row[aw] = row[aw + 1] = row[aw - 1];
        }
        /* then rows -1, ah and ah + 1, from the edge rows and their border */
        memcpy(home.tex, home.tex + ts, (unsigned)ts * 4);
        for (int y = ah + 1; y < ah + 3; ++y)
            memcpy(home.tex + y * ts, home.tex + ah * ts, (unsigned)ts * 4);
        home.tw = aw, home.rx = aw - fw, home.ry = ah - fh;
        home.u0 = (fw - HOME_PW) / 2, home.v0 = (fh - client_h()) / 2, home.du = -1;
    }
    widget_unload_image(home.art, bitmap);
    return data != 0;
}

/* Cubic B-spline weights at phase t/256, in 1/256: all >= 0, summing to 256. */
static void bspline_w(unsigned t, unsigned *w) {
    unsigned s = 256 - t;
    w[0] = (s * s * s + 196608) / 393216;
    w[3] = (t * t * t + 196608) / 393216;
    w[1] = (3 * t * t * t + 4 * 16777216u - 6 * 256 * t * t + 196608) / 393216;
    w[2] = 256 - w[0] - w[1] - w[3];
}

/* Four opaque texels weighted w, rounded. Weights >= 0 summing to 256 keep each channel within
 * its 16 bits, so red and blue blend in one word. */
HOT unsigned tap4(unsigned a, unsigned b, unsigned c, unsigned e, const unsigned *w) {
    unsigned rb = (a & 0xff00ffu) * w[0] + (b & 0xff00ffu) * w[1] + (c & 0xff00ffu) * w[2] +
                  (e & 0xff00ffu) * w[3] + 0x800080u,
             g = (a & 0xff00u) * w[0] + (b & 0xff00u) * w[1] + (c & 0xff00u) * w[2] +
                 (e & 0xff00u) * w[3] + 0x8000u;
    return 0xff000000u | (rb >> 8 & 0xff00ffu) | (g >> 8 & 0xff00u);
}

/* The panel from the zoomed cover at u, v (1/256 px), so the pan moves by fractions of a pixel:
 * in whole pixels its 1.5 a second jerked. A separable cubic B-spline over 4 x 4 texels: each
 * cover row the panel needs is filtered across once into home.ring, and each frame row down from
 * the ring's last four. */
static void home_render(unsigned *d, int pitch, int u, int v) {
    unsigned wx[4], wy[4];
    bspline_w((unsigned)u & 255, wx), bspline_w((unsigned)v & 255, wy);
    int ts = home.tw + 3;
    const unsigned *s = home.tex + (v >> 8) * ts + (u >> 8); /* texel -1, -1 from u, v */
    for (int y = -3, h = client_h(); y < h; ++y, s += ts) {
        unsigned *o = home.ring[(y + 3) & 3];
        for (int x = 0; x < HOME_PW; ++x) o[x] = tap4(s[x], s[x + 1], s[x + 2], s[x + 3], wx);
        if (y < 0) continue;
        const unsigned *r0 = home.ring[y & 3], *r1 = home.ring[(y + 1) & 3],
                       *r2 = home.ring[(y + 2) & 3], *r3 = home.ring[(y + 3) & 3];
        for (int x = 0; x < HOME_PW; ++x) d[x] = tap4(r0[x], r1[x], r2[x], r3[x], wy);
        d += pitch;
    }
}

/* The pan's frame over the art (its image is empty), rendered again only once the pan moved. */
static void home_paint(canvas_t *canvas) {
    int u = pan_u(), v = pan_v(), r[4] = { 0, 0, HOME_PW, client_h() };
    if (u != home.du || v != home.dv) {
        unsigned *d = (unsigned *)bitmap_lock_buffer_for_write(home.frame);
        if (!d) return;
        home_render(d, (int)(bitmap_get_line_length(home.frame) / 4), u, v);
        bitmap_unlock_buffer(home.frame);
        home.du = u, home.dv = v;
    }
    canvas_draw_image(canvas, home.frame, r, r);
}

/* a to b by k of 256, per channel */
HOT unsigned lerp(unsigned a, unsigned b, unsigned k) {
    const unsigned w[4] = { 256 - k, k, 0, 0 };
    return tap4(a, b, 0, 0, w);
}

/* The t x t texture at u, v (texels from its top-left corner), bilinear, its edge texels held. */
HOT unsigned bilerp(const unsigned *tex, int t, float u, float v) {
    int x = (int)(u * 256) - 128, y = (int)(v * 256) - 128, end = (t - 1) * 256 - 1;
    x = x < 0 ? 0 : x > end ? end : x, y = y < 0 ? 0 : y > end ? end : y;
    unsigned xf = (unsigned)x & 255, yf = (unsigned)y & 255,
             w[4] = { (256 - xf) * (256 - yf) >> 8, xf * (256 - yf) >> 8, (256 - xf) * yf >> 8, 0 };
    w[3] = 256 - w[0] - w[1] - w[2];
    const unsigned *p = tex + (y >> 8) * t + (x >> 8);
    return tap4(p[0], p[1], p[t], p[t + 1], w);
}

/* Classic's Now Playing art (docs/internals.md#slanted-art), an iPod classic's: the cover turned in
 * perspective, its near (left) edge the art's side high, its far edge SLANT_FAR/256 of that,
 * centred; under it the reflection, each column mirrored about its own bottom edge, from
 * SLANT_REFLECT_A/256 fading to the paper over SLANT_REFLECT_PCT of the column's height. Into d
 * (pitch pixels a row), side wide and rows high, from tex, the cover box filtered to t x t, twice
 * the art: each pixel is two half columns of two bilinear taps, the slanted edges by coverage.
 * test/coverflow.py */
void slant_render(unsigned *d, int pitch, int side, int rows, const unsigned *tex, int t,
                  unsigned paper) {
    unsigned bg = 0xff000000u | paper * 0x010101u;
    float near = (float)side, far = side * SLANT_FAR / 256.f;
    for (int x = 0; x < side; ++x)
        for (int half = 0; half < 2; ++half) {
            /* u: the texture is linear in depth, so in 1 / h */
            float c = x + .25f + .5f * half, h = near - (near - far) * c / near,
                  top = (near - h) / 2, bot = top + h, fade = h * SLANT_REFLECT_PCT / 100,
                  u = t * (near - h) * far / (h * (near - far)), k = t / h;
            for (int y = 0; y < rows; ++y) {
                /* the pixel's shares of the cover, the reflection and the paper, of 256 */
                unsigned cover = bg, mirror = bg, w[4] = { 0, 0, 256, 0 };
                float a = y > top ? y : top, b = y + 1 < bot ? y + 1 : bot, q = (b - a) / 4;
                if (b > a) {
                    cover = lerp(bilerp(tex, t, u, (a + q - top) * k),
                                 bilerp(tex, t, u, (b - q - top) * k), 128);
                    w[0] = (unsigned)((b - a) * 256);
                }
                a = y > bot ? y : bot, b = y + 1 < bot + fade ? y + 1 : bot + fade, q = (b - a) / 4;
                if (b > a) {
                    unsigned s = lerp(bilerp(tex, t, u, t - (a + q - bot) * k),
                                      bilerp(tex, t, u, t - (b - q - bot) * k), 128);
                    mirror =
                        lerp(bg, s, (unsigned)(SLANT_REFLECT_A * (1 - ((a + b) / 2 - bot) / fade)));
                    w[1] = (unsigned)((b - a) * 256);
                }
                w[2] = 256 - w[0] - w[1];
                unsigned out = tap4(cover, mirror, bg, bg, w), *px = d + y * pitch + x;
                *px = half ? lerp(*px, out, 128) : out;
            }
        }
}

/* Classic's art over stock's flat cover, on the page's grey paper (a byte): slant.frame, rendered
 * again only when the cover (its url, size and 8 x 8 of its pixels: the player writes every track's
 * cover to the same file, so its name tells none apart) or the paper changes. The one frame serves
 * local Now Playing and Classic's Spotify and Internet Radio pages (navigation.c stream_ipod): the
 * key says whose cover it holds, so a page coming back redraws its own. Its layout (fixed
 * while the page is open) makes the art's widget taller
 * than wide (tools/ipod.py np_ipod), room for the reflection under it, so a repaint of the bar
 * below repaints it too.
 * ponytail: stock still draws its flat cover under the frame each paint, as it always did; a 16-bit
 * decode, or no memory for the frame or texture, leaves stock's, scale_auto in the taller box. */
static struct {
    void *frame;
    unsigned key;
} slant;

void coverflow_slant_close(void) {
    if (slant.frame) bitmap_destroy(slant.frame);
    memset(&slant, 0, sizeof slant);
}

void coverflow_slant(widget_t *w, canvas_t *canvas, unsigned paper) {
    static const unsigned char at[4][4] = BITMAP_RGBA_AT;
    unsigned bitmap[64];       /* bitmap_t */
    if (coverflow_landing()) { /* the landing's art, not rendered under it */
        land_art(w, canvas);
        return;
    }
    const char *url = widget_get_prop_str(w, "image", (void *)0);
    if (!url || !*url || widget_load_image(w, url, bitmap)) return; /* stock's copy: kept loaded */
    unsigned bw = bitmap[0], bh = bitmap[1], format = ((unsigned short *)bitmap)[7] - 1u;
    const unsigned char *data = format < 4 && bw && bh && bw <= 8192 && bh <= 8192
                                    ? bitmap_lock_buffer_for_read(bitmap)
                                    : 0;
    if (!data) return;
    int side = I(w, W_W), rows = I(w, W_H), t = 2 * side;
    unsigned stride = bitmap_get_line_length(bitmap),
             key = hash_bytes(fnv(FNV_SEED, (const unsigned char *)url),
                              (const unsigned char *)bitmap, 8) ^
                   paper;
    for (unsigned j = 1; j < 16; j += 2)
        for (unsigned i = 1; i < 16; i += 2)
            key = hash_bytes(key, data + bh * j / 16 * stride + bw * i / 16 * 4, 4);
    const unsigned *f = slant.frame; /* bitmap_t: width @0, height @4 */
    if (f && (f[0] != (unsigned)side || f[1] != (unsigned)rows)) coverflow_slant_close();
    if (!slant.frame) slant.frame = opaque_frame(side, rows, 1);
    unsigned *tex = slant.frame && key != slant.key ? calloc((unsigned)(t * t), 4) : 0;
    unsigned *d = tex ? (unsigned *)bitmap_lock_buffer_for_write(slant.frame) : 0;
    if (d) { /* fitted whole and centred on the paper */
        unsigned fit = bw > bh ? bw : bh;
        int aw = (int)(t * bw / fit), ah = (int)(t * bh / fit);
        for (int i = 0; i < t * t; ++i) tex[i] = 0xff000000u | paper * 0x010101u;
        box_filter(data, stride, at[format], bw, bh, tex + (t - ah) / 2 * t + (t - aw) / 2, t, aw,
                   ah, paper * 0x010101u);
        slant_render(d, (int)(bitmap_get_line_length(slant.frame) / 4), side, rows, tex, t, paper);
        bitmap_unlock_buffer(slant.frame);
        slant.key = key;
    }
    free(tex);
    bitmap_unlock_buffer(bitmap);
    int r[4] = { 0, 0, side, rows };
    if (slant.frame && slant.key == key) canvas_draw_image(canvas, slant.frame, r, r);
}

/* The theme's pane shadow down the panel's left edge at x, y. */
static void pane_shadow(canvas_t *canvas, int x, int y, int h) {
    const theme_t *T = theme();
    int sw = T->pane_shadow_w;
    for (int i = 0; i < sw; ++i) {
        stock_canvas_set_fill_color(canvas, (RGBA(T->pane_shadow) & 0xffffff) |
                                                (unsigned)T->pane_shadow_a[i] << 24);
        canvas_fill_rect(canvas, x + i, y, 1, h);
    }
}

/* n of what the caption counts, in t: "1 Song", "12 Songs"; 0: unknown, none. */
static int pane_count(char *t, unsigned size, unsigned n, const char *one, const char *many) {
    return !n ? 0 : tk_snprintf(t, size, n == 1 ? one : many, n);
}

/* The caption of the row's pane in t, its length. */
static int pane_caption(char *t, unsigned size) {
    unsigned at, n;
    switch (home.kind) {
    case PANE_NOW:
        queue_now(&at, &n);
        return pane_count(t, size, n, tr("%u Song"), tr("%u Songs"));
    case PANE_LIBRARY:
    case PANE_SHUFFLE:
        return pane_count(t, size, (unsigned)home.songs, tr("%u Song"), tr("%u Songs"));
    case PANE_COVERFLOW:
        return pane_count(t, size, (unsigned)home.albums, tr("%u Album"), tr("%u Albums"));
    case PANE_GAMES:
        return pane_count(t, size, (unsigned)home.games, tr("%u Game"), tr("%u Games"));
    case PANE_STREAM:
        return pane_count(t, size, (unsigned)home.services, tr("%u Service"), tr("%u Services"));
    case PANE_SETTINGS:
        return home.free_tenths ? tk_snprintf(t, size, tr("%u.%u GB Free"), home.free_tenths / 10,
                                              home.free_tenths % 10)
                                : 0;
    default:
        break;
    }
    return 0;
}

/* A Streaming row's image widget for the pane: a card app's own file, or the build's copy of a
 * fixed service's icon at the pane's size (tools/build.py), in t. */
static const char *service_icon(widget_t *image, char *t, unsigned size) {
    const char *icon = image ? widget_get_prop_str(image, "image", "") : "";
    if (tk_str_start_with(icon, "file://")) return icon;
    tk_snprintf(t, size, "classic_light_%s", icon);
    return t;
}

/* f, a bilinear blend's 1/256 step between two source pixels, steepened when n source pixels grow
 * to px: an edge then blends over one drawn pixel, not px/n of them. A card app's 52 px icon
 * stretched to 96 px plain bilinear was soft (#303). */
static unsigned sharp(unsigned f, unsigned px, unsigned n) {
    if (px <= n) return f;
    int s = ((int)f - 128) * (int)px / (int)n + 128;
    return s < 0 ? 0u : s > 256 ? 256u : (unsigned)s;
}

/* bitmap, the icon named name, sharp bilinear at the theme's px (sharp()), once for a name, so the
 * paints after it only draw it: alpha-weighted, as its edge's transparent pixels hold no colour.
 * bitmap itself when that can't be done.
 *
 * ponytail: one icon's frame, kept once made; the row's next app scales again. */
static void *pane_scaled(void *bitmap, const char *name, unsigned px) {
    static const unsigned char at[4][4] = BITMAP_RGBA_AT;
    unsigned *b = bitmap, w = b[0], h = b[1], format = ((unsigned short *)bitmap)[7] - 1u;
    if (!tk_strcmp(home.svc_name, name)) return home.svc;
    if (format >= 4 || !w || !h || w > 512 || h > 512) return bitmap;
    if (!home.svc) home.svc = bitmap_create_ex(px, px, px * 4, 1 /* RGBA8888 */);
    const unsigned char *data = home.svc ? bitmap_lock_buffer_for_read(bitmap) : 0;
    unsigned *d = data ? (unsigned *)bitmap_lock_buffer_for_write(home.svc) : 0;
    if (!d) {
        if (data) bitmap_unlock_buffer(bitmap);
        return bitmap;
    }
    const unsigned char *o = at[format];
    unsigned stride = bitmap_get_line_length(bitmap), line = bitmap_get_line_length(home.svc) / 4;
    for (unsigned y = 0; y < px; ++y) {
        /* the pixels' centres, in 1/256 of a source pixel */
        unsigned sy = (2 * y + 1) * h * 128 / px, y0 = sy < 128 ? 0 : (sy - 128) >> 8;
        unsigned fy = sharp(sy < 128 ? 0 : (sy - 128) & 255, px, h), y1 = y0 + 1 < h ? y0 + 1 : y0;
        for (unsigned x = 0; x < px; ++x) {
            unsigned sx = (2 * x + 1) * w * 128 / px, x0 = sx < 128 ? 0 : (sx - 128) >> 8;
            unsigned xf = sharp(sx < 128 ? 0 : (sx - 128) & 255, px, w),
                     x1 = x0 + 1 < w ? x0 + 1 : x0;
            const unsigned char *r0 = data + y0 * stride, *r1 = data + y1 * stride;
            const unsigned char *s[4] = { r0 + x0 * 4, r0 + x1 * 4, r1 + x0 * 4, r1 + x1 * 4 };
            unsigned k[4] = { (256 - xf) * (256 - fy), xf * (256 - fy), (256 - xf) * fy, xf * fy };
            unsigned r = 0, g = 0, bl = 0, a = 0; /* each under 2^16 x 255 x 255 */
            for (int i = 0; i < 4; ++i) {
                unsigned v = k[i] * s[i][o[3]];
                r += v * s[i][o[0]], g += v * s[i][o[1]], bl += v * s[i][o[2]], a += v;
            }
            d[y * line + x] = a ? (a >> 16) << 24 | bl / a << 16 | g / a << 8 | r / a : 0;
        }
    }
    bitmap_unlock_buffer(home.svc);
    bitmap_unlock_buffer(bitmap);
    tk_snprintf(home.svc_name, sizeof home.svc_name, "%s", name);
    return home.svc;
}

/* The pane on a Streaming row: its icon, a card app's scaled to the theme's size, else the card
 * apps' own, and its name in the count's place. A name too wide for the count's column shrinks to
 * three quarters of its size, then loses its end. A card app's file, up to 512 px square, leaves
 * the image cache once drawn or scaled: its scaled copy is what stays.
 * ponytail: a card app highlighted again after another decodes its file again; a scaled copy per
 * app if that shows on the wheel. */
static void pane_service(canvas_t *canvas, int x, int y) {
    const theme_t *T = theme();
    unsigned bitmap[64], s[33], n = 0; /* bitmap_t */
    char t[72];
    if (!home.row) return;
    const char *icon = service_icon(home.row_image, t, sizeof t);
    int side = T->pane_svc_px, card = tk_str_start_with(icon, "file://");
    int src[4] = { 0, 0, side, side },
        dst[4] = { x + T->pane_svc_x, y + T->pane_svc_y, side, side };
    if (card && home.svc && !tk_strcmp(home.svc_name, icon)) {
        canvas_draw_image(canvas, home.svc, src, dst);
    } else {
        int own = !widget_load_image(home.art, icon, bitmap);
        if (own || !widget_load_image(home.art, "classic_light_stream_app", bitmap)) {
            void *art = own && (int)bitmap[0] != side && card
                            ? pane_scaled(bitmap, icon, (unsigned)side)
                            : bitmap;
            if (art == bitmap) src[2] = (int)bitmap[0], src[3] = (int)bitmap[1];
            canvas_draw_image(canvas, art, src, dst);
        }
        if (own && card) widget_unload_image(home.art, bitmap);
    }
    widget_t *label = home.row_label;
    const unsigned *name = label ? widget_get_text(label) : (const unsigned *)0;
    while (name && name[n] && n < 32) s[n] = name[n], ++n;
    if (!n) return;
    /* the flat look's: quiet in the system's face, final */
    int box[4] = { x, y + T->pane_count_y, T->pane_count_w, 24 }, px = T->pane_count_px, face = px,
        flat = flat_pages();
    canvas_set_font(canvas, flat ? (const char *)0 : theme_face(s, (int)n, &face), (unsigned)face);
    float w = canvas_measure_text(canvas, s, n);
    if (w > box[2]) {
        int fit = (int)((float)px * box[2] / w), least = px * 3 / 4;
        face = px = fit > least ? fit : least;
        canvas_set_font(canvas, flat ? (const char *)0 : theme_face(s, (int)n, &face),
                        (unsigned)face);
        while (n > 1 && canvas_measure_text(canvas, s, n) > box[2]) s[--n - 1] = 0x2026;
    }
    s[n] = 0;
    if (flat)
        final_text(canvas, (const char *)0, s, box, (unsigned)px,
                   0xff000000u | flat_quiet[ipod_light()]);
    else
        draw_centred(canvas, s, n, box, (unsigned)px, RGBA(ipod_light() ? 0u : 0xffffffu));
}

#define PANE_APP_PX 96 /* the pane's icons' box (tools/art.py ICON_BOX) */
/* t, 1/256 of the way along the Classic icons' gradient (tools/art.py ICON_GRADIENT, in their box
 * from 2, -2 to 80, 92), to its alpha out of 256: 1, .9 at .42, .5 at .52, .3 at the end. */
static unsigned pane_fade(unsigned t) {
    static const unsigned short at[] = { 0, 108, 133, 256 }, a[] = { 256, 230, 128, 77 };
    unsigned i = t < at[1] ? 0 : t < at[2] ? 1 : 2;
    return a[i] - (a[i] - a[i + 1]) * (t - at[i]) / (at[i + 1] - at[i]);
}

/* home.app from a card app's pane.png: its alpha drawn as the theme's own icons are (pane_art),
 * look 0 Classic's white gradient with a 1 px outline at .42, 1 the flat look's white, 2 its ink on
 * the light half's pane, centred in their box. 0 when the file isn't 32-bit or doesn't fit. */
static int pane_tint(void *bitmap, int look) {
    static const unsigned char at[4][4] = BITMAP_RGBA_AT;
    unsigned *b = bitmap, w = b[0], h = b[1], format = ((unsigned short *)bitmap)[7] - 1u,
             n = PANE_APP_PX;
    if (format >= 4 || !w || !h || w > n || h > n) return 0;
    if (!home.app) home.app = bitmap_create_ex(n, n, n * 4, 1 /* RGBA8888 */);
    const unsigned char *data = home.app ? bitmap_lock_buffer_for_read(bitmap) : 0;
    unsigned *d = data ? (unsigned *)bitmap_lock_buffer_for_write(home.app) : 0;
    if (!d) {
        if (data) bitmap_unlock_buffer(bitmap);
        return 0;
    }
    unsigned stride = bitmap_get_line_length(bitmap), line = bitmap_get_line_length(home.app) / 4;
    unsigned ox = (n - w) / 2, oy = (n - h) / 2, ink = look ? flat_ink[look - 1] : 0xffffffu;
    unsigned rgb = (ink & 255) << 16 | (ink & 0xff00) | (ink >> 16 & 255); /* its bytes r, g, b */
    const unsigned char *o = at[format];
#define PANE_A(x, y) ((x) < w && (y) < h ? data[(y) * stride + (x) * 4 + o[3]] : 0u)
    for (unsigned y = 0; y < n; ++y)
        for (unsigned x = 0; x < n; ++x) {
            unsigned sx = x - ox, sy = y - oy, a = PANE_A(sx, sy);
            if (a && !look) {
                /* along the gradient from the pixel's centre, of 2 * (78² + 94²) */
                int dot = (2 * (int)x - 3) * 78 + (2 * (int)y + 5) * 94;
                unsigned t = dot <= 0 ? 0 : dot >= 29840 ? 256 : (unsigned)dot * 256 / 29840;
                unsigned fill = a * pane_fade(t) >> 8;
                /* the outline: a pixel by the clear */
                if (PANE_A(sx - 1, sy) < 128 || PANE_A(sx + 1, sy) < 128 ||
                    PANE_A(sx, sy - 1) < 128 || PANE_A(sx, sy + 1) < 128)
                    fill += a * 107 / 255 * (255 - fill) / 255;
                a = fill;
            }
            d[y * line + x] = a ? a << 24 | rgb : 0;
        }
#undef PANE_A
    bitmap_unlock_buffer(home.app);
    bitmap_unlock_buffer(bitmap);
    return 1;
}

/* The Shortcut row's card app's own image in its pane: pane.png in its folder, white on clear and
 * at most PANE_APP_PX either way, in the theme's icons' look and place (pane_tint). Read once for
 * the app and look, and again after home_counts' card read; 0 when it has none, for the Games icon.
 * ponytail: a file that isn't there is looked for at each paint until that read. */
static int pane_app(canvas_t *canvas, int x, int y) {
    const theme_t *T = theme();
    int flat = flat_pages(), look = flat ? 1 + ipod_light() : 0, w = 0, h = 0;
    unsigned bitmap[64]; /* bitmap_t */
    char name[72];
    if (flat && !T->pane_icon_x) return 0; /* a flat pane that doesn't follow the rows */
    tk_snprintf(name, sizeof name, "file:///mnt/mmc/.%s/pane.png", shortcut_app());
    if (tk_strcmp(home.app_name, name) || (home.app_look != look && home.app_look >= 0)) {
        home.app_look = -1;
        tk_snprintf(home.app_name, sizeof home.app_name, "%s", name);
        if (picture_size(name + 7, &w, &h) && w && h && w <= PANE_APP_PX && h <= PANE_APP_PX &&
            !widget_load_image(home.art, name, bitmap)) {
            if (pane_tint(bitmap, look)) home.app_look = look;
            widget_unload_image(home.art, bitmap);
        }
    }
    if (home.app_look < 0) return 0;
    int src[4] = { 0, 0, PANE_APP_PX, PANE_APP_PX },
        dst[4] = { x + T->pane_icon_x, y + T->pane_icon_y, PANE_APP_PX, PANE_APP_PX };
    canvas_draw_image(canvas, home.app, src, dst);
    return 1;
}

/* Split's panel in the theme's home_pane, the half's: the stops, its light, a shadow down its left
 * edge, the row's image from the theme (tools/art.py) and its caption. Raw colours, but the
 * caption's: ui_ink flips black to the light half's white paper, and the dark half draws white as
 * it is. The flat look's (flat_pages) is its own note, white or the ink on the light half's pane,
 * and the caption quiet in the system's face, final. */
void home_pane_paint(canvas_t *canvas, int x, int y, int w, int h) {
    const theme_t *T = theme();
    unsigned fill = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR), bitmap[64]; /* bitmap_t */
    paint_stops(canvas, x, y, w, h, &T->home_pane[ipod_light()]);
    /* the light: a band per alpha, as eight bits can tell no finer */
    for (int a = T->pane_light_a, n = a; a > 0; --a) {
        int x0 = w * (n - a) / n;
        stock_canvas_set_fill_color(canvas, 0xffffffu | (unsigned)a << 24);
        canvas_fill_rect(canvas, x + x0, y, w * (n - a + 1) / n - x0, h);
    }
    pane_shadow(canvas, x, y, h);
    if (home.kind == PANE_SERVICE) {
        pane_service(canvas, x, y);
        stock_canvas_set_fill_color(canvas, fill);
        return;
    }
    int flat = flat_pages(), light = ipod_light();
    char name[40];
    int app = home.kind == PANE_ROCKBOX && shortcut_is_app() && pane_app(canvas, x, y);
    if (!app && !widget_load_image(home.art, pane_art(home.kind, name, sizeof name), bitmap)) {
        int note = home.kind <= PANE_SHUFFLE;
        int src[4] = { 0, 0, (int)bitmap[0], (int)bitmap[1] },
            dst[4] = { x + (note ? T->pane_note_x : T->pane_icon_x),
                       y + (note ? T->pane_note_y : T->pane_icon_y), src[2], src[3] };
        canvas_draw_image(canvas, bitmap, src, dst);
    }
    char t[80]; /* "%u Services" in any language */
    if (pane_caption(t, sizeof t) > 0) {
        unsigned s[40], len = wide_text(s, 40, t);
        int box[4] = { x, y + T->pane_count_y, T->pane_count_w, 24 }; /* rect_t */
        if (flat)
            final_text(canvas, (const char *)0, s, box, T->pane_count_px,
                       0xff000000u | flat_quiet[light]);
        else
            draw_centred(canvas, s, len, box, T->pane_count_px, RGBA(light ? 0u : 0xffffffu));
    }
    stock_canvas_set_fill_color(canvas, fill);
}

/* A paint can't invalidate (AWTK drops it with the frame), so the frame after. */
static int pane_after(const void *unused) {
    home.pane_timer = 0;
    pane_invalidate();
    return 0; /* RET_REMOVE */
}

/* The row now highlighted on Home's surface: the pane follows it. No I/O: its image is in the image
 * cache (home_counts) and its caption in home. On a wheel move (painting 0) the pane joins the
 * row's frame; a paint catches every other way a row changes (Return's first row, a tap, a list
 * sliding in). Names are compared only when the row changes. */
void coverflow_home_row(widget_t *surface, widget_t *row, int id, int painting) {
    if (row == home.row || !home.art || !theme()->pane_icon_x || ipod_home()) return;
    home.row = row;
    void *list = P(surface, W_PARENT);
    const char *name = widget_get_prop_str(row, "name", "");
    int kind = PANE_LIBRARY;
    if (!row_preview_on())
        kind = PANE_NOW; /* Row Preview off: Now Playing's on every row */
    else if (list == home.sets)
        kind = PANE_SETTINGS;
    else if (list == home.lib)
        kind = id == library_search() ? PANE_SHUFFLE : PANE_LIBRARY;
    else if (list == home.stream) {
        kind = PANE_SERVICE;
        home.row_image = widget_lookup_by_type(row, "image", 0);
        home.row_label = widget_lookup_by_type(row, "hscroll_label", 0);
    } else {
        static const char *const names[] = { "img_playing",    "img_library",  0,
                                             "img_cover_flow", "img_folder",   0,
                                             "img_rockbox",    "img_services", "img_settings" };
        for (unsigned i = 0; i < sizeof names / sizeof *names; ++i)
            if (names[i] && !tk_strcmp(name, names[i])) kind = (int)i;
        /* a set without home_lib: stock's name */
        if (!tk_strcmp(name, "img_stream")) kind = PANE_STREAM;
        if (kind == PANE_ROCKBOX) { /* the Shortcut row: the Games icon, its count only for Games;
                                     * the Podcasts and Audiobooks folders, Folder's icon */
            const char *s = ipod_home_shortcut();
            kind = shortcut_is_app()                                          ? PANE_ROCKBOX
                   : !tk_strcmp(s, "Games")                                   ? PANE_GAMES
                   : !tk_strcmp(s, "Shuffle")                                 ? PANE_SHUFFLE
                   : !tk_strcmp(s, "Podcasts") || !tk_strcmp(s, "Audiobooks") ? PANE_FOLDER
                                                                              : PANE_LIBRARY;
        }
    }
    if (kind == home.kind && kind != PANE_SERVICE) return;
    home.kind = kind;
    if (painting)
        rearm(&home.pane_timer, pane_after, 0);
    else
        pane_invalidate();
}

#define PANE_COUNT_MS 400  /* once Home has slid back */
#define PANE_BOOT_MS 1500  /* once boot's first paints are over */
#define PANE_READ_MS 60000 /* the card's I/O, at most this often */
/* The two counts, a whole library's grouping among them, take seconds on a large one: off the UI
 * thread, and home_counts publishes them. -1: no answer. */
static void *count_worker(void *unused) {
    home.got_songs = library_count("select count(*) from songtable where " MUSIC_WHERE);
    /* Coverflow's rows: a row per album, and one for all the songs with no album */
    if (home.got_albums < 0)
        home.got_albums = library_count("select sum(e=0)+max(e) from (select ifnull(album,'')='' e "
                                        "from songtable where " MUSIC_WHERE ALBUM_GROUP ")");
    home.counting = 2;
    return 0;
}

/* The pane's captions and images, once Home's window is back on top and after boot: not on a wheel
 * move, and at most one query per library change, or per Home after one that failed. A scan
 * running: the counts it will change are unknown, and this looks again until it ends. Home in Full
 * or Carousel, or Row Preview off, shows no count and asks nothing; the next foreground asks.
 * ponytail: home_pane_read's card I/O stays on the UI thread (addon_scan's table is the UI's) at
 * most once a PANE_READ_MS, so a fresh app or the free space can lag that long. */
static int home_counts(const void *unused) {
    int answered = home.counting == 2;
    if (answered) {
        pthread_join(home.count_thread, 0);
        home.counting = 0;
        home.counted = home.got_songs >= 0 && home.got_albums >= 0;
        if (home.counted) home.songs = home.got_songs, home.albums = home.got_albums;
        pane_invalidate();
    }
    if (home.counting) return 8; /* RET_REPEAT */
    unsigned gen = library_gen;
    if (library_scanning()) {
        if (home.songs || home.albums) pane_invalidate();
        home.songs = home.albums = home.counted = 0;
        return 8;
    }
    int pane = !ipod_home() && row_preview_on(); /* the counts' only reader */
    if (pane && (gen != home.asked || (!home.counted && !answered))) {
        home.asked = gen;
        /* Coverflow's own list when it has one */
        home.got_albums = cf.stock && !cf.scoped && cf.albums_gen == gen && !stock_dups
                              ? (int)deque_size(cf.stock)
                              : -1;
        home.counting = 1;
        if (!pthread_create(&home.count_thread, 0, count_worker, 0)) return 8;
        home.counting = 0;
    }
    home.count_timer = 0;
    if (!pane) return 0; /* RET_REMOVE */
    unsigned now = time_now_ms();
    if (!home.pane_read || now - home.pane_read >= PANE_READ_MS) {
        home.pane_read = now | 1;
        home_pane_read(&home.services, &home.games, &home.free_tenths);
        home.app_name[0] = 0; /* the Shortcut app's pane.png, read again */
        unsigned bitmap[64];  /* bitmap_t: decoded once, so no row's first show reads it */
        char name[40];
        for (unsigned i = 0; i < sizeof pane_icons / sizeof *pane_icons; ++i)
            widget_load_image(home.art, pane_art(i, name, sizeof name), bitmap);
        pane_invalidate();
    }
    return 0;
}

static int home_foreground(void *ctx, event_t *event) {
    rearm(&home.count_timer, home_counts, PANE_COUNT_MS);
    home.row = 0; /* the pane's kind again: Row Preview may have changed in Settings */
    return 0;
}

/* The player's cover, else the Coverflow cache of the track's album (now_tag), else the theme's
 * pane or the placeholder. The player's files belong to the track whose path it copies to
 * g_lastcover_url after writing them, so right after a track change they count only once that is
 * this track. Runs whenever a window or the status bar paints (at least once a second), for Home
 * in Split, and reloads only when the track, the cover it can use or its parsed tags change;
 * home_repaint then shows the new art whole. */
void coverflow_home_art(widget_t *top) {
    if (!home.art || top != home.win || !widget_get_visible(home.art)) return;
    if (!home.drift && drift_live()) {
        home.drift_last = time_now_ms();
        home.drift = timer_add(home_drift, (void *)0, DRIFT_TICK_MS);
    }
    unsigned pos, n;
    void *r = queue_now(&pos, &n);
    const char *path = r ? P(r, REC_PATH) : (void *)0;
    const char *cover;
    unsigned char type = now_cover(r, &cover);
    unsigned album = tags_key(now_tag(r, REC_ARTIST), now_tag(r, REC_ALBUM));
    unsigned key = hash_bytes(hash_bytes(fnv(FNV_SEED, (const unsigned char *)path), &type, 1),
                              (const unsigned char *)&album, sizeof(album)) ^
                   now_cover_written(cover);
    if (card_home & CARD_HOME_ART) key = card_rules_art(&cover, key); /* a card theme's turn */
    if (key == home.key) return;
    home.key = key;
    home.pane = 0;
    char url[600] = "file://";
    if (r) art_path(url + 7, album, "");
    unsigned size[2] = { 0, 0 };
    int ch = client_h(), fw = HOME_PW, fh = ch;
    home.tw = 0;
    const char *src = cover;
    /* the player writes every track's cover to the same file: drop AWTK's cached bitmap of the
     * last track's, or the new track shows it (Enlarged Art does the same) */
    if (cover) image_manager_unload_bitmap_by_name(image_manager(), cover);
    int pans = cover ? home_tex(cover) : -1;
    if (pans < 0 && r) pans = home_tex(url), src = url;
    if (pans > 0) {
        image_base_set_image(home.art, ""); /* home_paint draws it */
    } else {
        int shown = pans == 0 && image_show(home.art, src, size);
        if (!shown && theme()->home_pane[ipod_light()].n) {
            image_base_set_image(home.art, ""); /* home_pane_paint draws it, the whole panel */
            home.pane = 1;
        } else {
            /* still, sized to the image's fit and centred, so the native fill draws it whole and
             * the clip crops it evenly */
            if (!shown && !image_show(home.art, HOME_PLACEHOLDER, size))
                image_base_set_image(home.art, HOME_PLACEHOLDER);
            home_fit(size[0], size[1], &fw, &fh);
        }
    }
    widget_move_resize(home.art, HOME_SPLIT_W + (HOME_PW - fw) / 2, (ch - fh) / 2, fw, fh);
    rearm(&home.repaint, home_repaint, 0);
}

/* The art paints only inside its panel and the lists only left of it, so a sliding list
 * never covers the art: ringnav_paint_bg narrows the canvas clip (screen coordinates; the canvas
 * origin is the widget's) before stock draws it, and ringnav_paint puts the old clip back after its
 * children, the pan's frame painted inside it first. */
void coverflow_home_clip(widget_t *w, canvas_t *canvas, int begin) {
    if (!w ||
        (w != home.art && w != home.list && w != home.sets && w != home.lib && w != home.stream))
        return;
    if (!begin) {
        int covers = pane_covers();
        if (w == home.art && covers && home.tw) home_paint(canvas);
        /* The art's box is the image's fit, so the panel's edge and rows are measured from it. */
        else if (w == home.art && !covers)
            home_pane_paint(canvas, HOME_SPLIT_W - I(w, W_X), -I(w, W_Y), HOME_PW, client_h());
        /* a cover: the pane's own shadow over it, where the left column meets it */
        if (w == home.art && covers && theme()->pane_shadow_w) {
            unsigned fill = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR);
            pane_shadow(canvas, HOME_SPLIT_W - I(w, W_X), -I(w, W_Y), client_h());
            stock_canvas_set_fill_color(canvas, fill);
        }
        if (home.clipped) canvas_set_clip_rect(canvas, home.clip);
        home.clipped = 0;
        return;
    }
    int clip[4], art = w == home.art, x = HOME_SPLIT_W,
                 pane = widget_get_visible(home.art) ? x : 375;
    clip_within(canvas, home.clip, clip, I(canvas, CANVAS_X) - I(w, W_X) + (art ? x : 0),
                I(canvas, CANVAS_Y) - I(w, W_Y) + (art ? 0 : I(w, W_Y)), art ? 375 - x : pane,
                art ? client_h() : I(w, W_H));
    canvas_set_clip_rect(canvas, clip);
    home.clipped = 1;
}

/* Whether w is in one of Home's menus (Minimal draws their labels, paint_caps). */
int coverflow_home_owns(widget_t *w) {
    for (; w && home.list; w = P(w, W_PARENT))
        if (w == home.list || w == home.sets || w == home.lib || w == home.stream) return 1;
    return 0;
}

/* Both menus' lists span outer, their rows and tap targets inner; labels start at x and end end
 * before the row's edge (Classic: before the chevron). */
static void home_width(widget_t *w, int outer, int inner, int x, int end, int depth) {
    widget_move_resize(w, I(w, W_X), depth ? I(w, W_Y) : theme()->home_top,
                       depth < 2 ? outer : inner, I(w, W_H));
    for (unsigned i = 0, n = widget_count_children(w); i < n; ++i) {
        widget_t *child = widget_get_child(w, i);
        if (!tk_strcmp(widget_get_type(child), "hscroll_label")) {
            widget_move_resize(child, x, I(child, W_Y), inner - x - end, I(child, W_H));
            /* Classic's face; Minimal paints its own (paint_caps) */
            theme_font(child, ROLE_HOME, -1);
        } else
            home_width(child, outer, inner, x, end, depth + 1);
    }
}

/* Shown, or hidden and taking no taps: hidden widgets keep theirs. */
static void home_show(widget_t *w, int on) {
    widget_set_visible(w, on, 0);
    widget_set_sensitive(w, on);
}

/* Stored HOME=0/1/2 is Split/Full/Carousel in every theme: Split halves the screen, the art in the
 * right panel; Full hides the art and widens the list, its rows to the theme's home_full_row;
 * Carousel hides the art and shows stock's cards (tools/ipod.py ipod_home) in the
 * lists' place, and leaving it, the main list. Now Playing with no song loaded (queue_loaded, as an
 * iPod's), a card app's Shortcut without the app, and Folder and Streaming hidden in Appearance,
 * are restacked last, as the native layout includes hidden rows, and made insensitive, as hidden
 * rows keep their taps. Now Playing's row moves the list's count and selection with it
 * (list_row_show): it comes and goes while Home shows (bar_sync). */
void coverflow_home_layout(void) {
    int mode = ipod_home(), full = mode == 1, carousel = mode == 2;
    const theme_t *T = theme();
    /* The art goes back to the panel; Split's next paint resumes the pan. */
    stop_timer(&home.drift);
    if (!home.list) return;
    /* Now Playing, Folder, the Shortcut and Streaming in their places (HOME_ROWS), then the hidden
     * ones last, as the native layout includes hidden rows; hidden, they take no taps (the Shortcut
     * would take Streaming's). ponytail: Carousel keeps Now Playing's, Folder's and Streaming's
     * cards, as it keeps the Shortcut's (below); Now Playing's card with nothing loaded opens
     * nothing (ringnav_playing). Building the carousel's cards again would take it out. */
    static const char *const rows[] = { "btn_playing", "btn_folder", "btn_rockbox", "btn_stream" };
    static const unsigned char at[] = { 0, 3, 4, 5 };
    int shown[] = { home.playing = queue_loaded(), !pod_value(POD_HIDE_FOLDER), ipod_home_shown(),
                    !pod_value(POD_HIDE_STREAM) };
    for (int pass = 0; pass < 2; ++pass)
        for (int i = 0; i < 4; ++i) {
            widget_t *row = widget_lookup(home.list, rows[i], 1); /* not the carousel's cards */
            if (!row || (pass && shown[i])) continue;
            widget_restack(row, pass ? 6 : at[i]);
            if (!i && !pass) list_row_show(row, shown[i]); /* in its place: the selection's row */
            home_show(row, shown[i]);
        }
    widget_t *rockbox = widget_lookup(home.win, "btn_rockbox", 1);
    if (rockbox) {
        widget_set_text_utf8(widget_lookup(home.win, "label_rockbox", 1), tr(ipod_home_shortcut()));
        /* ponytail: the Shortcut card stays when the row hides (a card app's, not on the card; its
         * tap says so), as the slide_menu lays out hidden cards too; removing it would mean
         * re-adding it once the card has the app */
        if (home.carousel[0])
            widget_set_text_utf8(widget_lookup(home.carousel[0], "label_rockbox", 1),
                                 tr(ipod_home_shortcut()));
    }
    if (card_home & CARD_HOME_ROWS) card_rules_home(home.list); /* a card theme's, before widths */
    int split = HOME_SPLIT_W, outer = full ? 375 : split, inner = !full ? split : T->home_full_row,
        x = T->home_text_x, end = T->home_label_end[full];
    home_width(home.list, outer, inner, x, end, 0);
    if (home.sets) home_width(home.sets, outer, inner, x, end, 0);
    widget_move_resize(home.art, split, 0, 375 - split, client_h());
    widget_set_visible(home.art, !mode, 0);
    for (int i = 0; mode && i < 2; ++i) { /* Split's alone */
        widget_t *open = i ? home.stream : home.lib;
        if (!open || !widget_get_visible(open)) continue;
        home_show(open, 0);
        home_show(home.list, 1);
    }
    if (home.carousel[0] && carousel != widget_get_visible(home.carousel[0])) {
        for (int i = 0; i < 3; ++i) home_show(home.carousel[i], carousel);
        home_show(home.list, !carousel);
        if (home.sets) home_show(home.sets, 0);
    }
    home.key = ~0u; /* Split shows the current cover again, next frame if laid out mid-paint */
    rearm(&home.repaint, home_repaint, 0);
}

/* bar_sync, at each bar paint: Home laid out again when a song loads or the last goes, on screen or
 * under a page. */
void coverflow_home_sync(void) {
    if (home.list && home.playing != queue_loaded()) coverflow_home_layout();
}

/* w from x+dx to its x over m's ms and easing. Returns 0 without touching w when m->ms is 0;
 * returns 0 with w back at its x when no animator can be made; else 1. */
static int push_x(widget_t *w, int dx, const motion_t *m) {
    if (!m->ms) return 0;
    int x = I(w, W_X);
    widget_move_resize(w, x + dx, I(w, W_Y), I(w, W_W), I(w, W_H));
    widget_animator_t *a = widget_animator_prop_create(w, m->ms, 0, m->easing, "x");
    if (!a) {
        widget_move_resize(w, x, I(w, W_Y), I(w, W_W), I(w, W_H));
        return 0;
    }
    widget_animator_prop_set_params(a, x + dx, x);
    widget_animator_start(a);
    return 1;
}

/* After page_list rebuilt a level: its list (view's list_view parent; the title is the bar's under
 * Classic) slides in from the right (dir 1, deeper) or the left (-1, back) over the theme's
 * inplace motion. No window animates, so keys and the wheel act on the new list at once. 0 for a
 * null view or dir 0, when the theme keeps levels still (push_x touches nothing), or when no
 * animator could be made: the list is at x 0. */
int page_push(widget_t *view, int dir) {
    if (!theme()->motion[MOTION_INPLACE].ms) return 0;
    widget_t *w = view ? P(view, W_PARENT) : (void *)0;
    if (!w || !dir) return 0;
    /* A kept level (Photos', a folder's table) still sliding goes to its rest first. */
    if (I(w, W_X)) widget_move_resize(w, 0, I(w, W_Y), I(w, W_W), I(w, W_H));
    return push_x(w, dir * I(w, W_W), &theme()->motion[MOTION_INPLACE]);
}

/* Home's Settings row, as an iPod's submenu: the Settings list (stock's Playback and System
 * setting rows, which stock binds) slides in from the right over the list's place, the art staying;
 * Return (coverflow_home_back) slides the list back in from the left. Each list keeps its row. */
static void home_swap(widget_t *from, widget_t *to, int dx) {
    home_show(from, 0); /* only the shown list takes taps */
    /* A list still sliding goes to its rest first: push_x's goal, and where no push leaves it. */
    if (I(to, W_X)) widget_move_resize(to, 0, I(to, W_Y), I(to, W_W), I(to, W_H));
    push_x(to, dx, &theme()->motion[MOTION_SWAP]);
    home_show(to, 1);
    bar_title_sync(home.win); /* the bar's text follows the list at once, not at its next second */
}

static int home_settings(void *ctx, event_t *event) {
    if (home.sets && !widget_get_visible(home.sets))
        home_swap(home.list, home.sets, I(home.list, W_W));
    return 0;
}

/* A list its page's constructor just filled, slid in in Home's rows' shape. service: Streaming's,
 * whose 70 px rows take Home's row height, and the build's icons are decoded now, not on the
 * wheel's path (coverflow_home_row). */
static void home_fill(widget_t *list, int service) {
    const theme_t *T = theme();
    home_width(list, HOME_SPLIT_W, HOME_SPLIT_W, T->home_text_x, T->home_label_end[0], 0);
    widget_t *view = widget_count_children(list) ? widget_get_child(list, 0) : (void *)0;
    widget_t *first = service ? widget_get_child(widget_get_child(home.list, 0), 0) : (void *)0;
    for (unsigned i = 0, n = view ? widget_count_children(view) : 0; i < n; ++i) {
        widget_t *row = widget_get_child(view, i);
        widget_t *b = widget_count_children(row) ? widget_get_child(row, 0) : (void *)0;
        if (!b) continue;
        int h = service ? I(first, W_H) : I(b, W_H);
        widget_move_resize(b, 0, service ? 0 : I(b, W_Y), HOME_SPLIT_W, h);
        if (service) {
            widget_t *label = widget_lookup_by_type(b, "hscroll_label", 0);
            unsigned bitmap[64]; /* bitmap_t */
            char t[72];
            const char *icon = service_icon(widget_lookup_by_type(b, "image", 0), t, sizeof t);
            if (label) widget_move_resize(label, I(label, W_X), 0, I(label, W_W), I(b, W_H));
            /* the build's icons; a card app's file waits for the pane (pane_service) */
            if (!tk_str_start_with(icon, "file://")) widget_load_image(home.art, icon, bitmap);
        }
    }
    widget_layout(list);
    home_swap(home.list, list, I(home.list, W_W));
}

/* Home's Library row in Split (a set with home_lib, Library on Home on): its rows slide in as
 * Settings' do, each filled by the page's own constructor (home.c library_rows) in Home's rows'
 * shape, and open what they open from the page. Full and Carousel keep the page. */
static int home_library(void *ctx, event_t *event) {
    if (ipod_home() || !home.lib || !home_lib_on()) return on_home_music_onclick(ctx, event);
    if (widget_get_visible(home.lib)) return 0;
    library_rows(home.lib);
    home_fill(home.lib, 0);
    return 0;
}

/* Home's Streaming row, the same way (home.c stream_rows). The rebuild frees the rows, and
 * home.row is read only under PANE_SERVICE, so that goes first. */
static int home_streaming(void *ctx, event_t *event) {
    if (ipod_home() || !home.stream) return on_home_stream_onclick(ctx, event);
    if (widget_get_visible(home.stream)) return 0;
    home.kind = PANE_STREAM;
    home.row = (void *)0;
    stream_rows(home.stream);
    home_fill(home.stream, 1);
    return 0;
}

/* The list open on Home, 0: its main list. */
static widget_t *home_open(void) {
    return home.lib && widget_get_visible(home.lib)         ? home.lib
           : home.stream && widget_get_visible(home.stream) ? home.stream
           : home.sets && widget_get_visible(home.sets)     ? home.sets
                                                            : (void *)0;
}

/* Return on Home with a list open: 1 when it went back to the main list. */
int coverflow_home_back(widget_t *top) {
    widget_t *open = top == home.win ? home_open() : (void *)0;
    if (!open) return 0;
    home_swap(open, home.list, -I(home.list, W_W));
    return 1;
}

/* A hold going Home (navigation.c compact_now_playing) from under a list open there: the main list,
 * with no slide, as the windows over it are about to close. Only while this Home is the bottom
 * window but the bar (application_init's first), so its lists are alive. */
void coverflow_home_top(void) {
    widget_t *wm = window_manager();
    unsigned n = widget_count_children(wm),
             bottom = n && widget_get_child(wm, 0) == *(void *const *)system_bar;
    if (!home.win || bottom >= n || widget_get_child(wm, bottom) != home.win) return;
    widget_t *open = home_open();
    if (!open) return;
    home_show(open, 0);
    home_show(home.list, 1);
}

/* Classic's bar title on Home (navigation.c bar_title_sync). */
const char *coverflow_home_title(void) {
    widget_t *open = home_open();
    return !open                 ? show_q2pod() ? "Q2 Pod" : ""
           : open == home.lib    ? tr("Library")
           : open == home.stream ? tr("Streaming")
                                 : tr("Settings");
}

/* home_page_init: stock binds the name-matched img_* cards, then the Coverflow card binds here,
 * on its image as stock does, whatever stock returned. */
int coverflow_home(widget_t *win, void *ctx) {
    int result = stock_home_trampoline(win, ctx);
    widget_on(widget_lookup(win, "img_cover_flow", 1), EVT_CLICK, coverflow_open, 0);
    widget_on(widget_lookup(win, "img_rockbox", 1), EVT_CLICK, home_shortcut_open, 0);
    widget_on(widget_lookup(win, "img_settings", 1), EVT_CLICK, home_settings, 0);
    home.win = win;
    widget_t *art = widget_lookup(win, "img_homeart", 1);
    home.art = art;
    home.clipped = 0;
    /* The fitted cover reaches under the list; taps there must still find the rows. */
    if (art) widget_set_sensitive(art, 0);
    widget_t *list = widget_lookup(win, "list_view_home", 1);
    home.list = list; /* a new Home window's own, so still the asset's width */
    home.sets = widget_lookup(win, "list_view_homeset", 1);
    if (home.sets) widget_set_sensitive(home.sets, 0);
    home.lib = widget_lookup(win, "list_view_homelib", 1);
    if (home.lib) {
        widget_set_sensitive(home.lib, 0);
        widget_on(widget_lookup(win, "img_library", 1), EVT_CLICK, home_library, win);
    }
    home.stream = widget_lookup(win, "list_view_homestream", 1);
    if (home.kind == PANE_SERVICE) home.kind = PANE_STREAM; /* the last Home's rows */
    if (home.stream) {
        widget_set_sensitive(home.stream, 0);
        widget_on(widget_lookup(win, "img_services", 1), EVT_CLICK, home_streaming, win);
    }
    static const char *const carousel[] = { "slide_menu", "img_left", "img_right" };
    for (int i = 0; i < 3; ++i) home.carousel[i] = widget_lookup(win, carousel[i], 1);
    /* The carousel's own Coverflow and Shortcut cards; the lists' come first in the window. */
    widget_on(widget_lookup(home.carousel[0], "img_cover_flow", 1), EVT_CLICK, coverflow_open, 0);
    widget_on(widget_lookup(home.carousel[0], "img_rockbox", 1), EVT_CLICK, home_shortcut_open, 0);
    coverflow_home_layout();
    /* Home's Library list's Apps row, after an App Store install or remove (addon.c) */
    if (home.lib) widget_on(win, EVT_WINDOW_FOREGROUND, addon_apps_sync, win);
    if (theme()->pane_icon_x) {
        widget_on(win, EVT_WINDOW_FOREGROUND, home_foreground, 0);
        rearm(&home.count_timer, home_counts, PANE_BOOT_MS);
    }
    return result;
}

/* A library scan is running: its thread has started and not finished. Card apps (addon.c) wait for
 * it as Coverflow does, since the scan rewrites the records and directory lists they would read. */
int library_scanning(void) { return *(volatile int *)SCAN_THREAD && !*(volatile int *)SCAN_DONE; }
/* A song count reads songtable on its own connection: Home's count_worker or the scan dialog's
 * msg_count (classic_pages.c). Each flag is set on the UI thread before its thread starts:
 * msg_count's as the dialog loads, before stock's init starts the scan's thread, and Home starts no
 * count while a scan runs. So a scan that finds neither can drop the table. */
int library_counting(void) { return home.counting == 1 || msg_counting(); }
