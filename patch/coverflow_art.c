/* The covers' files: stock's and ffmpeg's thumbnails, and Coverflow's art cache. */
#include "coverflow.h"
#include "card_sync.h"
#include "playlist_art.h"

#define CRASH_LOG PEQ_ROOT "/mnt/mmc/q2-crash.log"
#define MIN_FREE_MB 16 /* no new cache files below this much free space on the card */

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
/* qsort's order of unsigned keys (ratings.c's too) */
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
unsigned *art_keys(unsigned *n) {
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
/* Whether key is in keys[0..n), sorted (ratings.c's too). */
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

/* Runs that never reached ffmpeg's own exit, or whose picture the card refused to rename, from any
 * thread (counted atomically, so none is lost); build_art compares before and after. */
volatile unsigned ff_kills __attribute__((section(".scratch")));
/* Child pid's wait status, -1 when there is none to reap, what it ran taken from *left: the ms its
 * request (one picture, every ffmpeg tried for it) has left. One still running when that is spent
 * is killed (SIGKILL: status 9). Polled every 20 ms; the clock (time_now_ms,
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
 * playlist_art.c's 2x2. A whole picture the card refuses to rename counts as a kill: the failure
 * isn't the picture's. */
int ff_wait(int pid, const char *tmp, const char *dst, int *exited, unsigned *left) {
    int status = ff_reap(pid, left), whole = !status && file_size(tmp) > 0;
    if (whole && !rename(tmp, dst)) return *exited = 1;
    /* WIFEXITED, less execl's failure (127: out of memory, as ffmpeg is stock's); never for -1 */
    *exited = !whole && !(status & 0x7f) && ((status >> 8) & 0xff) != 127;
    if (!*exited) __atomic_fetch_add(&ff_kills, 1, __ATOMIC_RELAXED);
    unlink(tmp);
    return 0;
}

/* Stock ffmpeg's first picture of src (an image, or an audio file's embedded one) fitted into w x h
 * as a JPEG at dst: what stock's decoder refuses (WebP, a PNG over 1 MB, a JPEG over 6 MB). Uses no
 * lock: it writes only dst.ff, then renames it onto dst. ffmpeg creates its output before decoding,
 * so a picture it can't decode leaves an empty file, even on exit 0, and a killed run a partial
 * one; either is removed and dst is left alone, as stock's caches take any file for art.
 * -xerror stops at a picture's first decode error rather than demuxing the rest of the file.
 * *exited: ffmpeg ran to its own exit (no refused fork, no kill) and the card refused no rename, so
 * a failure is the picture's.
 * With under a poll's 20 ms left no ffmpeg starts: a refused fork's failure, a kill's.
 * ponytail: a process per cover; a resident decoder if first builds drag. */
static int ff_run(const char *src, const char *dst, int w, int h, int *exited, unsigned *left) {
    char vf[80], tmp[1040];
    tk_snprintf(vf, sizeof(vf), "scale=%d:%d:force_original_aspect_ratio=decrease", w, h);
    tk_snprintf(tmp, sizeof(tmp), "%s.ff", dst);
    int pid = *left >= 20 ? fork() : -1; /* less than a poll's: spent */
    if (!pid) {
        media_user();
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
#define PICTURE_UNSIZED 0xd8 /* a JPEG with no frame header found, a PNG not begun by its IHDR */

/* path's picture size in *w and *h, read from its header; 0 when it isn't a picture we know, else
 * PICTURE_PNG, a JPEG's frame marker (0xc2: progressive) or PICTURE_UNSIZED. PNG sizes past 16 bits
 * read as 65536. Magic bytes as toolsGetPictureInfo tells them; the JPEG's frame header, and then
 * its first scan's, are looked for in its first 64 segments, a fill byte (0xff before a marker)
 * counting as one. *one is 1 for a JPEG libjpeg decodes in one pass, in colour: a SOF0 or SOF1
 * frame of more than one component, every one of them in its first scan. The walk ends, the size
 * unknown if no frame header came first, at a marker the walk can't step over (below 0xc0, RSTn,
 * SOI, EOI): libjpeg steps over a TEM, an RSTn or a stuffed 0xff00 as two bytes, so a length read
 * after one would take this walk to a small frame header put where no decoder looks. ponytail: the
 * walk stops at a TEM or RSTn before the frame header, where libjpeg steps over it, so such a
 * (rare) JPEG goes to ffmpeg, or shows no art where an unknown size is refused; step over the two
 * bytes if one turns up. */
static int picture_scan(const char *path, int *w, int *h, int *one) {
    unsigned char b[24];
    void *f = fopen(path, "rb");
    int got = f && fread(b, 1, sizeof b, f) == sizeof b, kind = 0, parts = 0;
    *one = 0;
    if (got && b[0] == 0x89 && b[1] == 'P') {
        kind = memcmp(b + 12, "IHDR", 4) ? PICTURE_UNSIZED : PICTURE_PNG;
        if (kind == PICTURE_PNG) { /* its width, height */
            *w = be16(b + 16) ? 65536 : (int)be16(b + 18);
            *h = be16(b + 20) ? 65536 : (int)be16(b + 22);
        }
    } else if (got && b[0] == 0xff && b[1] == 0xd8) {
        kind = PICTURE_UNSIZED;
        for (long at = 2, n = 0; n < 64 && !fseek(f, at, 0) && fread(b, 1, 10, f) == 10 &&
                                 b[0] == 0xff && b[1] >= 0xc0 && (b[1] < 0xd0 || b[1] > 0xd9);
             ++n, at += b[1] == 0xff ? 1 : 2 + be16(b + 2)) {
            /* the first scan's header, its component count; image data follows */
            if (b[1] == 0xda) {
                *one = (kind == 0xc0 || kind == 0xc1) && parts > 1 && b[4] == parts;
                break;
            }
            /* the frame header, SOF0 to SOF15: SOF2 is the Huffman progressive one */
            if (kind == PICTURE_UNSIZED && b[1] >> 4 == 0xc && b[1] != 0xc4 && b[1] != 0xc8 &&
                b[1] != 0xcc)
                kind = b[1], *h = (int)be16(b + 5), *w = (int)be16(b + 7), parts = b[9];
        }
    }
    if (f) fclose(f);
    return kind;
}
/* shared with addon.c */
int picture_size(const char *path, int *w, int *h) {
    int one;
    return picture_scan(path, w, h, &one);
}

/* Whether stock's decoder would hold path's whole picture in demo, which the OOM killer would then
 * take (#216): a PNG over 1024 px either way (its reader, 0x5ccf8c, expands the image with
 * png_read_png before its own 1024 px test), a JPEG over 1024 px but one libjpeg decodes in one
 * pass in colour (picture_scan: libjpeg keeps full-size coefficient planes of any other at any
 * scale, and toolsGetExternCover's greyscale reader, 0x5cc6bc, decodes a one-component one
 * unscaled), and a PNG or a JPEG it can't size, which may be one (GHSA-w54x-mvfw-c7v3).
 * ponytail: ffmpeg 4.2 decodes no arithmetic or hierarchical frames, so such a JPEG over 1024 px
 * shows no art; a progressive cover ffmpeg's -xerror rejects (cut short) no longer falls back to
 * stock. */
static int big_picture(const char *path) {
    int w = 0, h = 0, one, kind = picture_scan(path, &w, &h, &one);
    return kind == PICTURE_UNSIZED || (kind && !one && (w > 1024 || h > 1024));
}

/* stock's thumbnailer, under the lock every stock caller holds, else ffmpeg within *left (ff_reap);
 * shared with source.c (UI_FF_WAIT_MS a track's art). A picture stock would decode whole in demo
 * goes to ffmpeg alone, whose child the kernel kills first. */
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
__attribute__((noinline)) unsigned char *folders_shared(void *albums, unsigned count) {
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

/* Try the original six names first. A shared folder's pictures could belong to another album. */
static int beside_art(const char *track, const char *dst, int w, int h, int shared, unsigned *left,
                      int (*fit)(const char *, const char *, int, int, unsigned *)) {
    char src[1024];
    const char *slash = strrchr(track, '/');
    int folder = slash ? (int)(slash - track) : 0, ok = 0;
    static const char *const names[] = {
        "cover.jpg",     "folder.jpg",   "cover.png",    "folder.png",    "cover.webp",
        "folder.webp",   "cover.jpeg",   "folder.jpeg",  "front.jpg",     "front.jpeg",
        "front.png",     "front.webp",   "albumart.jpg", "albumart.jpeg", "albumart.png",
        "albumart.webp", "album.jpg",    "album.jpeg",   "album.png",     "album.webp",
        "artwork.jpg",   "artwork.jpeg", "artwork.png",  "artwork.webp"
    };
    for (unsigned i = 0; i < sizeof(names) / sizeof(*names) && !ok && !shared; ++i) {
        if (snprintf(src, sizeof(src), "%.*s/%s", folder, track, names[i]) >= (int)sizeof src)
            continue; /* cut: a prefix of the name, another file's at best */
        if (!access(src, 4)) ok = fit(src, dst, w, h, left);
    }
    return ok > 0; /* ff_big stops at a picture it leaves to stock */
}

/* Whether Coverflow marked the album of the track the player parsed (g_play_id3_info, keyed as
 * Home's art is) empty: its build found no art for the album's track. */
static int marked_empty(const char *track) {
    const char *id3 = (const char *)g_play_id3_info;
    if (tk_strcmp(id3, track)) return 0;
    char art[512];
    return !file_size(art_path(art, tags_key(id3 + ID3_ARTIST, id3 + ID3_ALBUM), ""));
}

/* Ahead of stock's finder, give a picture stock would hold whole to ffmpeg. Stop on a small
 * picture so a later, large fallback cannot take its place before stock sees it. */
static int ff_big(const char *src, const char *dst, int w, int h, unsigned *left) {
    return big_picture(src) ? ff_thumb(src, dst, w, h, left) : -1;
}

/* player_parsecover_thd's folder-image call, after its embedded art failed, under
 * g_playcover_mutex: what stock refuses (a PNG over 1 MB or palette/greyscale, WebP, or an embedded
 * picture or folder image kept_from_stock) goes to ffmpeg, so Now Playing gets the art Coverflow
 * shows. ff_thumb takes no lock, so Coverflow's parse-then-play order cannot deadlock with it. The
 * folder images cost a process only when one exists; the embedded probe, a process for every track
 * without art, is skipped for an album Coverflow marked empty. ponytail: the marker is one track's
 * verdict, so another disc's or a same-named album's embedded-only WebP or large PNG shows no art
 * here; a per-track probe cache if that matters. A big cover ffmpeg fails on is tried again after
 * stock's finder, in the same budget. */
int coverflow_player_cover(const char *track, const char *dst, int w, int h) {
    unsigned left = FF_WAIT_MS; /* the lock is held FF_WAIT_MS at most for every ffmpeg in all */
    return beside_art(track, dst, w, h, 0, &left, ff_big) ||
           toolsGetExternCover(track, dst, w, h) == 1 ||
           beside_art(track, dst, w, h, 0, &left, ff_thumb) ||
           (!marked_empty(track) && ff_thumb(track, dst, w, h, &left));
}

/* Pictures kept from stock (kept_from_stock, below: embedded art at the thumbnailers, the others at
 * the probe): a track whose read moved it goes to ffmpeg in grid_cover whatever its type. Another
 * thread's read can move it too: an ffmpeg run to no purpose at worst. */
static volatile unsigned art_refused __attribute__((section(".scratch")));

/* parse_albumcovertask_thd's embedded-art calls (Albums grids; Folder view's folder and track
 * rows), made on stock's one cover thread under parse_cover_mutex: stock reads no Ogg picture, so
 * an .opus or .ogg track's goes to ffmpeg, as does one whose embedded picture embedded_big kept
 * from stock. The lock is dropped for ffmpeg, as the UI thread takes it for Library's online
 * thumbnails and a source's art: the call's paths are the thread's own, and stock's fallback after
 * it runs with the lock held again. The Albums grid's call (album) gives a cover or folder image
 * stock would hold whole to ffmpeg (ff_big) and then reads the folder's pictures with stock's
 * finder, both before stock would, so an Ogg album whose art is a cover.jpg costs no process; that
 * also orders Ogg art as Coverflow does. Stock caches only a hit, so a track ffmpeg found no
 * picture in is remembered (not one gone with the card, nor a refused fork or a killed ffmpeg),
 * for its track rows and its album row apart, as the album row tries its folder too, and the row
 * asks no further process. A picture the finder's probe refused takes an album row on to
 * ffmpeg's read of the track as well, so a big cover ffmpeg can't decode is a miss after one show.
 * ponytail: 1024 misses until a reboot, oldest overwritten; a picture since added to a track shows
 * after a reboot. An album row without art has its folder read twice, here and by stock's
 * fallback; a patched stock call if that shows. Only beside_art's names go to ffmpeg first. */
static int grid_cover(const char *track, const char *dst, int w, int h, int album) {
    static unsigned *miss __attribute__((section(".scratch"))),
        n __attribute__((section(".scratch")));
    const char *dot = strrchr(track, '.');
    int ogg = dot && (!strcasecmp(dot, ".opus") || !strcasecmp(dot, ".ogg")), exited = 0, ok;
    unsigned refused = art_refused, left = FF_WAIT_MS;
    if (toolsGetAlbumCover(track, dst, w, h) == 1) return 1;
    if (!album && refused == art_refused && !ogg) return 0;
    unsigned key = fnv(FNV_SEED, (const unsigned char *)track) + album; /* an album row's apart */
    if (!miss) miss = calloc(1024, sizeof(*miss)); /* heap, as the scratch page is nearly full */
    for (unsigned i = 0; miss && i < n && i < 1024; ++i)
        if (miss[i] == key) return 0;
    if (album) {
        pthread_mutex_unlock((void *)parse_cover_mutex);
        ok = beside_art(track, dst, w, h, 0, &left, ff_big);
        pthread_mutex_lock((void *)parse_cover_mutex);
        if (ok || toolsGetExternCover(track, dst, w, h) == 1) return 1;
        if (refused == art_refused && !ogg) return 0;
    }
    pthread_mutex_unlock((void *)parse_cover_mutex);
    ok = ff_run(track, dst, w, h, &exited, &left);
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

/* A picture stock would hold whole in demo (big_picture), counted in art_refused. */
static int kept_from_stock(const char *src) {
    if (!big_picture(src)) return 0;
    __atomic_fetch_add(&art_refused, 1, __ATOMIC_RELAXED);
    return 1;
}

/* toolsGetAlbumCover gives a track's embedded picture (/tmp/.tmp_picture) to stock's PNG or JPEG
 * thumbnailer (0x5cf170, 0x5cdc58) by a call of its own (0x5db0f0), not through
 * toolsThumbSpecCover, so each is hooked at its entry. A picture there that stock would hold whole
 * in demo (big_picture) is none from stock, as an oversized .ogg's is, and its caller's fallback
 * (coverflow_player_cover, grid_cover, build_art) hands the track to ffmpeg, whose child the
 * kernel kills first. Another caller's picture (a folder image, an online cover) was checked
 * before stock read it (ringnav_picture_info, ringnav_picture_probe). */
static int embedded_big(const char *src) {
    return !strcmp(src, "/tmp/.tmp_picture") && kept_from_stock(src);
}
int ringnav_png_thumb(const char *src, const char *dst, int w, int h) {
    return embedded_big(src) ? 0 : stock_png_thumb_trampoline(src, dst, w, h);
}
int ringnav_jpeg_thumb(const char *src, const char *dst, int w, int h) {
    return embedded_big(src) ? 0 : stock_jpeg_thumb_trampoline(src, dst, w, h);
}

/* toolsGetTidalPictureInfo's entry: stock's folder-image finder (toolsGetExternCover: Now
 * Playing's, the Albums grid's, Folder view's) and its online covers (toolsTidalSpecCover:
 * Tidal's, AirPlay's) read each picture's type and size here before any decoder has it, a JPEG's
 * with jpeg_start_decompress, which already holds the whole of one libjpeg reads in passes. A
 * picture stock would hold whole in demo is none: the finder goes on to the folder's next, and an
 * online cover shows none. Now Playing (coverflow_player_cover) and the Albums grid (grid_cover)
 * give such a cover or folder image to ffmpeg before they ask the finder (ff_big). */
int ringnav_picture_info(const char *path, int *type, int *w, int *h, int *size, int *parts) {
    return kept_from_stock(path) ? 0 : stock_picture_info_trampoline(path, type, w, h, size, parts);
}
/* toolsGetPictureInfo's entry, the same probe with a jpeg_start_decompress of its own, before
 * toolsThumbSpecCover's decoders (Folder view's folder row reading the folder's own images with
 * Folder Album Cover on, Library's online thumbnails, thumb) and in stock's readers of the lock
 * screen's pictures and of Now Playing's cover file: a picture stock would hold whole is none. */
int ringnav_picture_probe(const char *path, int *type, int *w, int *h, int *size) {
    return kept_from_stock(path) ? 0 : stock_picture_probe_trampoline(path, type, w, h, size);
}
/* toolsGetExternCover's entry: it copies the song's file name, all after the path's last /, into
 * 512 bytes of its stack, to look for a picture of that name. A playlist's line can give a longer
 * one, and so can a card's 255 characters of 3 bytes. Such a name is cut to fit: its song still has
 * the folder's cover.jpg and the like. */
extern int stock_extern_cover_trampoline(const char *track, const char *dst, int w, int h);
int ringnav_extern_cover(const char *track, const char *dst, int w, int h) {
    char cut[1024];
    const char *slash = track ? strrchr(track, '/') : 0;
    /* Stock walks its 1024-byte copy back to a slash. Keep the actual folder or skip the search. */
    if (!slash || (unsigned)(slash - track) >= sizeof cut - 1) return 0;
    if (strlen(slash) > 512) {
        tk_snprintf(cut, sizeof cut, "%.*s", (int)(slash - track) + 512, track);
        track = cut;
    }
    return stock_extern_cover_trampoline(track, dst, w, h);
}

/* airplaySetArtcoverInfo's entry: stock's now_playing reader (0x5bd460) gives it each artwork=
 * line's text, which it keeps as /tmp/dirairplay/<name>, the AirPlay page's cover for the cover
 * thread (type 1). A name goes on to stock only as the receiver (/usr/bin/shairport) writes its
 * covers, cover- then 32 lower-case hex digits then .jpg or .png; any other leaves the cover as it
 * was. ponytail: that shape alone; a receiver that names its covers otherwise shows no AirPlay
 * cover until this test follows it. */
extern void stock_airplay_art_trampoline(const char *name);
void ringnav_airplay_art(const char *name) {
    unsigned i = 6; /* past cover- */
    if (!name || strncmp(name, "cover-", 6)) return;
    while (i < 38 && ((unsigned)(name[i] - '0') < 10 || (unsigned)(name[i] - 'a') < 6)) ++i;
    if (i == 38 && (!strcmp(name + i, ".jpg") || !strcmp(name + i, ".png")))
        stock_airplay_art_trampoline(name);
}

/* COVER_NAME_CALL: get_ablumcover_info copies the name of a cover task, a folder row's or an
 * album's, into the cover thread's 256 bytes. The next 160 are scratch the thread writes before it
 * reads, then come its pointers. All 416 are kept, so a longer album title keeps the cached cover
 * it is hashed into. */
void ringnav_cover_name(char *out, const char *name) { tk_snprintf(out, 416, "%s", name); }

/* Stock's three libpng routines call _setjmp and never test what it returns: the reader for an
 * embedded PNG (0x5ccf8c, under toolsGetAlbumCover), and toolsGrayPngConvRgbPng (0x5cf74c), which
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
void build_art(const job_t *j) {
    char dst[512], tmp[512];
    if (access(j->track, 0)) return; /* storage gone: no marker, the next open retries */
    art_path(dst, j->key, "");
    art_path(tmp, j->key, ".tmp");
    unsigned kills = ff_kills, left = FF_WAIT_MS; /* the album's every ffmpeg, so a join's wait */
    if (album_art(j->track, tmp, j->shared, &left)) {
        if (rename(tmp, dst))
            unlink(tmp); /* the picture exists: retry saving it on the next open */
        else
            sync_file(dst); /* its size too: an empty file is the no-art marker */
        return;
    }
    unlink(tmp);
    if (cf.cancel) return; /* stopped mid-album: no verdict, the next open retries */
    /* Retry a refused fork, a kill (the kernel takes ffmpeg first when memory runs out, #169)
     * or a failed rename in ff_wait. Another thread's run counts too, a retry at worst. */
    if (kills != ff_kills) {
        if (pod_value(POD_CF_ART_LOG) && !access(j->track, 0))
            crash_log("== cover flow art stopped\n", j->track);
        return;
    }
    /* Space may have run out since the worker started this album. Leave it for the next open. */
    if (access(j->track, 0) || !card_space(ART_DIR)) return;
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

/* A running worker cancelled and joined, and its poll timer stopped; 1 when one ran. */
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
/* Whether dir's file system has MIN_FREE_MB free. */
int card_space(const char *dir) { return card_room(dir, MIN_FREE_MB, 0); }
