/* Tidal cache (docs/internals.md#tidal-cache): each stream stock's Tidal thread plays is also
 * downloaded to the card, and a track already there plays from the card instead. */
#include "peq.h"
#include "card_sync.h"

/* Take the extension (".flac", ".mp4") from the path, before any query or fragment. Return 0 for
 * a missing extension or ".tmp". A copy ending in ".tmp" would look like an unfinished download,
 * which trim neither counts nor removes. */
const char *tidal_ext(const char *url, char *out, unsigned n) {
    const char *end = url;
    while (*end && *end != '?' && *end != '#') ++end;
    const char *dot = end;
    while (dot > url && *dot != '.' && *dot != '/') --dot;
    if (*dot != '.' || end - dot >= (int)n || end - dot < 2) return 0;
    memcpy(out, dot, end - dot);
    out[end - dot] = 0;
    return strcmp(out, ".tmp") ? out : 0;
}

/* The cached file's name: "<key> <artist> - <title><ext>", the label left out when empty or cut to
 * fit n at a whole UTF-8 character, FAT's reserved characters as '_'. tidal_play finds it again by
 * key and ext, so the label only names it for Tidal Downloads and Now Playing. */
char *tidal_name(char *out, unsigned n, const char *key, const char *artist, const char *title,
                 const char *ext) {
    unsigned k = strlen(key), e = strlen(ext), i = 0;
    char label[512] = "";
    if (k + e >= n) return 0;
    if (title && *title)
        snprintf(label, sizeof label, artist && *artist ? " %s - %s" : " %s%s",
                 artist && *artist ? artist : "", title);
    for (; label[i] && k + i + e + 1 < n; ++i)
        out[k + i] =
            (unsigned char)label[i] < 32 || strrchr("/\\:*?\"<>|", label[i]) ? '_' : label[i];
    while (i && ((unsigned char)label[i] & 0xc0) == 0x80) --i; /* cut before a split character */
    /* NOLINTNEXTLINE(bugprone-not-null-terminated-result): the ext memcpy copies its NUL */
    memcpy(out, key, k);
    memcpy(out + k + i, ext, e + 1);
    return out;
}

#ifndef PEQ_HOST
#include "offsets.inc"
#include "stock.h"
#include "playback.h"

extern int stock_tidal_trampoline(const char *url);

#define TIDAL_STOP_MS 3000 /* stopped this long, the player was stopped, not between tracks */
/* One copy's bytes at most: a transfer said to be over this, or past it, ends and keeps nothing, so
 * one reply fills no more of the card, and trim no more of the cache. ponytail: a long 24-bit track
 * can be over it, and streams each time. */
#define TIDAL_COPY_MAX (1LL << 30)
/* tag()'s remux, killed after this (ff_reap): it copies a whole song on the card (a 24-bit album
 * track, 100 MB and more) on the download thread. ponytail: a guess, 5 minutes; FF_WAIT_MS is a
 * picture's. */
#define TIDAL_TAG_MS 300000
#define TIDAL_FFMPEG "/usr/bin/ffmpeg"
#define TIDAL_COVER "/tmp/.tidal_cover.jpg" /* the running download's cover, the worker's alone */
#define TIDAL_TAG 200                       /* a tag's bytes, with "artist=" and its NUL */

static struct {
    unsigned lock[16]; /* a zeroed pthread mutex, 24 bytes on MIPS glibc */
    int busy, job;     /* a download thread runs; tidal_play's job waits in id, url and path */
    volatile unsigned gen, want,
        job_gen;      /* tidal_play's count; the download's and the job's, from it */
    unsigned cleared; /* tidal_clear's count, under lock */
    unsigned long thread;
    char id[48], url[2048], path[296];
    /* the job's "title=", "artist=" and "album=" tags and cover file */
    char tags[3][TIDAL_TAG], cover[128];
    /* Download All (tidal_all): a copy of the queue's Tidal songs, 0 when none runs; the song it
     * has reached, those on the card, its seconds with nothing saved; its count to tell, plus 1,
     * of how many. asked: the id stock's stream thread fetches for it, not to play; tried: that
     * song has had its answer; misses: songs in a row that weren't saved. */
    void *all;
    unsigned at, saved, idle, polled, told, of;
    int job_all; /* the waiting job is Download All's */
    /* fav: the playing song's heart; starting: stock is asking for a song to play; dropped: one
     * was asked for after asked */
    unsigned char tried, misses, fav, starting, dropped;
    char asked[48];
    /* the oldest st_mtime of Download All's songs, saved or passed; 0 before; full: trim kept the
     * run's own songs */
    unsigned since;
    unsigned char full;
} td __attribute__((section(".scratch")));

/* The UI samples this only while Tidal Downloads is open. */
unsigned tidal_revision __attribute__((section(".scratch")));

/* mcl_tidalStartPlayer's only caller, the stream-URL thread (0x487ca8), keeps its own copy of the
 * song id it fetched in $s2 from 0x48739c until it frees it after the call, so a skip that has
 * already rewritten tidalsongid can't file one track's stream under another's id. $s4 is its first
 * reply's file. For a song Download All asked for (tidal_play returns 1) the thread goes on at its
 * id's free (TIDAL_ALL_RET), past its own ending for a song started: a paused start's pause,
 * transposition, which arms Now Playing's tick, and its flag's clear. One stub, a statement a line:
 * test/peq.py's host build leaves out the lines that start so. */
__asm__(".globl tidal_start\n.set push\n.set noreorder\ntidal_start:\n");
__asm__("addiu $sp, $sp, -24\nsw $ra, 20($sp)\nmove $a1, $s2\njal tidal_play\nmove $a2, $s4\n");
__asm__("lw $ra, 20($sp)\nbeqz $v0, 1f\naddiu $sp, $sp, 24\n");
__asm__("lw $gp, 0x20($sp)\nli $ra, " STR(TIDAL_ALL_RET) "\n");
__asm__("1: jr $ra\nnop\n.set pop\n");

/* path is one of Download All's songs, saved or passed: trim keeps every file as new as the oldest
 */
static void run_song(const char *path) {
    unsigned st[36];
    if (!__xstat(3, path, st) && (!td.since || st[16] < td.since)) td.since = st[16];
}

/* A download still being written, by the end of its name: "<copy>.tmp", or the remux's
 * "<copy>.tmp.tag.tmp". A finished copy is named for Tidal's title and artist, which may hold
 * ".tmp". */
static int unfinished(const char *name) {
    unsigned n = strlen(name);
    return n >= 4 && !strcmp(name + n - 4, ".tmp");
}

/* Deletes the oldest finished downloads until the rest fit Streaming's Configuration cap
 * (stream_cache, 2 GB unless changed). stat is o32's: st_size word 12, st_mtime word 16. ponytail:
 * a directory pass per deletion, fine for a few hundred files. Download All's own songs, saved or
 * passed so far (none older than td.since, the oldest of them: a FAT mtime against FAT mtimes),
 * never go: the run ends instead (td.full). ponytail: every file saved since the run's oldest song
 * is kept, the list's or not, before the press or during it, so a run can stop full while other
 * songs could have made room; a song further down the list already on the card but older than that
 * can go for the run's own downloads, and is saved again when the run reaches it; and each press
 * over a full cache goes one more song over the cap, which the next played song's trim takes back.
 * A cap chosen under TIDAL_CAP_S ago waits for the next song: Streaming Configuration's row saves
 * each size it steps through, 512 MB on the way from 8 GB to 1.
 */
#define TIDAL_CAP_S 10
static void trim(void) {
    unsigned st[36];
    /* Read first: a rename between the two checks must not pair an old date with a new size. */
    unsigned long long cap = (unsigned long long)(512u << stream_cache()) << 20;
    if (!__xstat(3, TIDAL_DIR "/.cache-size", st) &&
        (unsigned)time((void *)0) - st[16] < TIDAL_CAP_S)
        return;
    for (;;) {
        unsigned long long total = 0;
        long oldest = 0;
        char victim[300] = "", path[300];
        void *d = opendir(TIDAL_DIR);
        for (struct dirent *e; d && (e = readdir(d));) {
            if (e->d_name[0] == '.' || unfinished(e->d_name)) continue;
            tk_snprintf(path, sizeof path, TIDAL_DIR "/%s", e->d_name);
            if (__xstat(3, path, st)) continue;
            total += st[12];
            if (!*victim || (long)st[16] < oldest)
                oldest = (long)st[16], tk_snprintf(victim, sizeof victim, "%s", path);
        }
        if (d) closedir(d);
        if (total <= cap || !*victim) return;
        if (td.all && td.since && (unsigned)oldest >= td.since) {
            td.full = 1;
            return;
        }
        if (unlink(victim)) return; /* a read-only card must not trap the download worker */
    }
}

/* Stops the transfer once another track starts (tidal_play counts each) or the player has stayed
 * stopped for TIDAL_STOP_MS: a skip drops the copy within a second, a Stop within a few.
 * ponytail: Stop is inferred from stock's play status, not signalled, so a stream that sits stopped
 * longer than that before it plays drops its copy too. Hook stock's stop if that bites. */
static int progress(void *stopped_at, long long a, long long b, long long c, long long d) {
    unsigned *at = stopped_at,
             now = (unsigned)now_ms(); /* low 32 bits: the difference below wraps safely */
    if (a > TIDAL_COPY_MAX || b > TIDAL_COPY_MAX) return 1; /* its size as told, or so far */
    if (at[1]) return !td.all;   /* Download All's: nothing played stops it, only its own end */
    if (mclGetPlayStatus() != 1) /* 1 stopped */
        *at = 0;
    else if (!*at)
        *at = now | 1; /* 0 is not stopped */
    return td.gen != td.want || (*at && (int)(now - *at) >= TIDAL_STOP_MS);
}

/* tmp remuxed by stock ffmpeg with the queue row's tags and, into a FLAC, its cover: Tidal's files
 * carry none, so played from the card (Tidal Downloads) a copy showed Unknown Artist and no art.
 * The remux is synced before it replaces tmp, as tmp was. On any failure, a sync too, tmp stays as
 * downloaded. ponytail: no cover in an .m4a, as ffmpeg 4.2's mp4 muxer writes none; the remux
 * rewrites the whole file once more on the card. */
static void tag(const char *tmp, char (*tags)[TIDAL_TAG], int pic) {
    char out[sizeof td.path + 12];
    unsigned n = strlen(tmp);
    int flac = n >= 9 && !strcmp(tmp + n - 9, ".flac.tmp");
    tk_snprintf(out, sizeof out, "%s.tag.tmp", tmp);
    int pid = fork();
    if (!pid) {
        media_user();
        if (pic && flac)
            execl(TIDAL_FFMPEG, TIDAL_FFMPEG, "-nostdin", "-v", "quiet", "-i", tmp, "-i",
                  TIDAL_COVER, "-map", "0:a", "-map", "1:v", "-disposition:v", "attached_pic", "-c",
                  "copy", "-metadata", tags[0], "-metadata", tags[1], "-metadata", tags[2], "-f",
                  "flac", "-y", out, (char *)0);
        else
            execl(TIDAL_FFMPEG, TIDAL_FFMPEG, "-nostdin", "-v", "quiet", "-i", tmp, "-map", "0:a",
                  "-c", "copy", "-metadata", tags[0], "-metadata", tags[1], "-metadata", tags[2],
                  "-f", flac ? "flac" : "ipod", "-y", out, (char *)0);
        child_exit(127);
    }
    unsigned left = TIDAL_TAG_MS; /* a hung remux is killed: a failure, as any */
    if (!ff_reap(pid, &left) && file_size(out) > 0 && sync_file(out) && !rename(out, tmp)) return;
    if (!access(out, 0)) unlink(out);
}

/* The cover last thumbnailed into TIDAL_COVER: its source's path, and the size and mtime it had
 * then. Download All's songs of one album share their cover, so each song after the first keeps
 * the thumbnail as it is. Only the download thread reads or writes these. */
static char thumbed[sizeof td.cover];
static unsigned thumbed_st[2];

/* cover's thumbnail in TIDAL_COVER, 1 when there is one. A source that can't be statted, or whose
 * thumbnail failed, is never kept. */
static int cover_thumb(const char *cover) {
    unsigned st[36], now[2] = { 0, 0 };
    int seen = *cover == '/' && !__xstat(3, cover, st);
    if (seen) now[0] = st[12], now[1] = st[16];
    if (seen && !strcmp(cover, thumbed) && !memcmp(now, thumbed_st, sizeof now) &&
        !access(TIDAL_COVER, 0))
        return 1;
    *thumbed = 0;
    int pic = *cover == '/' && thumb(cover, TIDAL_COVER, 640, 640);
    if (pic && seen) {
        tk_snprintf(thumbed, sizeof thumbed, "%s", cover);
        memcpy(thumbed_st, now, sizeof now);
    }
    return pic;
}

/* download()'s libcurl handle, kept from one job to the next: a Download All run's songs each come
 * on a thread of their own, so the handle lives while the run does, and one TLS handshake serves
 * them all. It goes once no job waits and no run is on (download's exit, all_drop), and only the
 * download thread uses it, while td.busy is set. */
static void *dl_curl;

/* Downloads tidal_play's job, then the job a track started meanwhile left, until none waits. */
static void *download(void *unused) {
    char url[sizeof td.url], path[sizeof td.path], tmp[sizeof td.path + 4], tags[3][TIDAL_TAG],
        cover[sizeof td.cover];
    for (;;) {
        pthread_mutex_lock(td.lock);
        /* a later track's start drops it, unless it is Download All's */
        int all = td.job_all, job = td.job && (all || td.job_gen == td.gen);
        unsigned cleared = td.cleared;
        void *left = 0; /* the handle, when no job or run needs it */
        td.busy = job, td.job = 0;
        if (!job && !td.all) left = dl_curl, dl_curl = 0;
        if (job)
            memcpy(url, td.url, sizeof url), memcpy(path, td.path, sizeof path),
                td.want = td.job_gen;
        if (job) memcpy(tags, td.tags, sizeof tags), memcpy(cover, td.cover, sizeof cover);
        pthread_mutex_unlock(td.lock);
        if (left) curl_easy_cleanup(left);
        if (!job) return 0;
        /* now, while it's there: stock removes a page's covers as another opens */
        int pic = cover_thumb(cover);
        tk_snprintf(tmp, sizeof tmp, "%s.tmp", path);
        unsigned stopped_at[2] = { 0, (unsigned)all };
        long code = 0;
        int ok = 0;
        void *f = fopen(tmp, "wb");
        if (f && !dl_curl) dl_curl = curl_easy_init();
        void *c = f ? dl_curl : 0;
        if (c) {
            curl_easy_setopt(c, 10002, url);        /* CURLOPT_URL */
            curl_easy_setopt(c, 20011, curl_save);  /* WRITEFUNCTION */
            curl_easy_setopt(c, 10001, f);          /* WRITEDATA */
            curl_easy_setopt(c, 99, 1L);            /* NOSIGNAL: off the UI thread */
            curl_easy_setopt(c, 52, 1L);            /* FOLLOWLOCATION */
            curl_easy_setopt(c, 78, 15L);           /* CONNECTTIMEOUT */
            curl_easy_setopt(c, 19, 1024L);         /* LOW_SPEED_LIMIT: a stalled transfer ends, */
            curl_easy_setopt(c, 20, 30L);           /* LOW_SPEED_TIME   so busy always clears */
            curl_easy_setopt(c, 20219, progress);   /* XFERINFOFUNCTION */
            curl_easy_setopt(c, 10057, stopped_at); /* XFERINFODATA */
            curl_easy_setopt(c, 43, 0L);            /* NOPROGRESS off, for it */
            /* Tidal's CDN roots are not in the firmware's bundle; hciplayer streams the same URL
             * unverified (ffmpeg's tls_verify=0), so the copy is trusted exactly as the stream is.
             */
            curl_easy_setopt(c, 64, 0L); /* SSL_VERIFYPEER */
            curl_easy_setopt(c, 81, 0L); /* SSL_VERIFYHOST */
            ok = !curl_easy_perform(c) && !curl_easy_getinfo(c, 0x200002, &code) &&
                 code == 200; /* RESPONSE_CODE */
        }
        if (f) {
            ok = ok && !fflush(f) && !fsync(fileno(f)) && !ferror(f);
            ok = !fclose(f) && ok;
        }
        if (ok && tags[0][6]) tag(tmp, tags, pic); /* a title past "title=": a queue row named it */
        pthread_mutex_lock(td.lock);               /* a Clear All since the job began drops it */
        ok = ok && cleared == td.cleared && !rename(tmp, path);
        if (ok && all && td.all) run_song(path);
        pthread_mutex_unlock(td.lock);
        /* The rename onto the card: FAT gives the new name its size and first cluster only when the
         * file is written back, so the folder's sync alone would leave it there at 0 bytes. Neither
         * result changes what is kept: the data was synced before the rename. */
        if (ok) {
            sync_file(TIDAL_DIR), sync_file(path), trim();
            __atomic_fetch_add(&tidal_revision, 1, __ATOMIC_RELEASE);
        } else
            unlink(tmp);
    }
}

/* key's cached file with ext in path (n bytes): "<key><ext>", or named as tidal_name names it.
 * ext "": with either extension, a .tmp aside (tidal_poll, which knows none yet). */
static int cached(const char *key, const char *ext, char *path, unsigned n) {
    unsigned k = strlen(key), e = strlen(ext), found = 0;
    void *d = opendir(TIDAL_DIR);
    for (struct dirent *f; d && !found && (f = readdir(d));) {
        unsigned len = strlen(f->d_name);
        found = len >= k + e && !memcmp(f->d_name, key, k) &&
                (f->d_name[k] == ' ' || len == k + e || (!e && f->d_name[k] == '.')) &&
                !strcmp(f->d_name + len - e, ext) && (e || !unfinished(f->d_name)) &&
                sizeof TIDAL_DIR + len < n;
        if (found) tk_snprintf(path, n, TIDAL_DIR "/%s", f->d_name);
    }
    if (d) closedir(d);
    return found;
}

/* Download All's songs go, under td.lock on the UI thread: its transfer ends (progress), and a
 * song it still has with stock's thread (td.asked) comes back to no job. */
static void all_drop(void) {
    if (td.all) deque_destroy(td.all);
    td.all = 0;
    /* no download running: the handle goes now, else the running download's exit takes it */
    if (!td.busy && dl_curl) curl_easy_cleanup(dl_curl), dl_curl = 0;
}

#define PAUSED_NAME ".paused"
#define PAUSED_IDS TIDAL_DIR "/" PAUSED_NAME

int tidal_paused(void) {
    void *f = td.all ? 0 : fopen(PAUSED_IDS, "rb"); /* a run's own list stays until it ends */
    if (!f) return 0;
    fclose(f);
    return 1;
}

/* Tidal Downloads' Clear All Downloads: every file in TIDAL_DIR, finished copies and .tmp ones;
 * .cache-size (a dot file, as trim and cached skip them) stays. There is no index: the list is the
 * folder. Under td.lock, with cleared counted: a download running or queued now renames nothing
 * into place after (download() checks cleared under the lock), and its .tmp is gone. A play after
 * caches as ever. Download All ends with it, untold. ponytail: on the UI thread, holding the lock,
 * a moment for a full 8 GB cache. */
void tidal_clear(void) {
    char path[300];
    pthread_mutex_lock(td.lock);
    ++td.cleared, td.job = 0, ++td.gen; /* gen: the running transfer stops (progress) */
    all_drop();
    void *d = opendir(TIDAL_DIR);
    for (struct dirent *e; d && (e = readdir(d));)
        if (e->d_name[0] != '.' || !strcmp(e->d_name, PAUSED_NAME) ||
            !strcmp(e->d_name, PAUSED_NAME ".tmp"))
            tk_snprintf(path, sizeof path, TIDAL_DIR "/%s", e->d_name), unlink(path);
    if (d) closedir(d);
    pthread_mutex_unlock(td.lock);
}

/* The player started on url, unless the song is Download All's, which is only saved; whether it
 * is. */
static int started(const char *url, int all) {
    if (!all) stock_tidal_trampoline(url);
    return all;
}

/* The stream thread's answer for the song id: url, or "" for none, as the build has it call here
 * even then (TIDAL_NO_URL). Returns 1 for a song Download All asked for (tidal_poll), which
 * tidal_start keeps from the thread's ending; reply is the thread's first reply's file. */
int tidal_play(const char *url, const char *id, const char *reply) {
    char ext[8], key[64], name[256], path[sizeof td.path];
    pthread_mutex_lock(td.lock);
    /* all: the song tidal_poll asked for. mine: and no song to play was asked for since
     * (ringnav_tidal_track's dropped), and it is still the song Download All has reached. An ask
     * dropped before the thread took it is over at the thread's next answer, this one. */
    int all = id && *td.asked && !strcmp(id, td.asked), mine = all && !td.dropped, start = 0;
    if (all || td.dropped) *td.asked = 0, td.dropped = 0;
    /* The thread's favourites check (tidalCheckIsUserFavorites, 0x487574) was of this song: the
     * heart is the playing one's again. Its reply file and its flag, which the ending passed over
     * would have seen to, go here; a song to play asked for since keeps the flag it set. */
    if (all) isFav_playing = td.fav, unlink(reply);
    if (mine) tidalfurlstart = 0;
    mine = mine && td.all && td.at < (unsigned)deque_size(td.all) &&
           !strcmp(id, P(deque_at(td.all, td.at), REC_TIDAL_ID));
    if (mine && (!url || !*url)) td.tried = 1;
    pthread_mutex_unlock(td.lock);
    /* no URL: nothing to start, as stock, which made no call; or Download All's no longer */
    if (!url || !*url || all != mine) return all;
    if (!all) {
        headset_manual();
        /* another track: cancels the download of the one before */
        if (!id || strcmp(id, td.id)) ++td.gen;
    }
    int level = I(tidalStreamingLevelNow, 0);
    if (!id || !*id || strstr(id, "/") || strlen(id) > 40 || !tidal_ext(url, ext, sizeof ext)) {
        if (all) td.tried = 1;
        return started(url, all);
    }
    /* AAC comes in an .mp4, which stock's file lists skip: kept as .m4a, so Tidal Downloads lists
     * it. */
    if (!strcmp(ext, ".mp4")) memcpy(ext, ".m4a", 5);
    /* Keyed by quality too, so a higher Streaming quality never gets a lower one's copy. */
    tk_snprintf(key, sizeof key, "%s-%d", id, level);
    if (cached(key, ext, path, sizeof path)) return started(path, all);
    /* One download at a time: while a skipped track's is still ending, this one waits as the job
     * its loop takes next; while this track's own runs (a re-fetch of its URL), nothing changes.
     * Download All's song waits for no other: tidal_poll asks for it again once none runs. */
    pthread_mutex_lock(td.lock);
    void *q = all ? td.all : P(mcl_pdeqplaylist, 0);
    if ((all ? q && !td.busy : !td.busy || td.want != td.gen) && strlen(url) < sizeof td.url &&
        (mkdir(TIDAL_DIR, 0755), card_space(TIDAL_DIR))) {
        /* The queue record this id came from (as get_tidal_trackurl finds it), or Download All's
         * copy of it, names the file. ponytail: read off the UI thread, as stock's URL thread reads
         * it; copied at once. */
        const char *title = 0, *artist = 0, *album = 0, *cover = 0;
        for (unsigned i = 0, n = q ? deque_size(q) : 0; i < n && !title; ++i) {
            void *r = deque_at(q, i);
            if (r && P(r, REC_TIDAL_ID) && !strcmp(P(r, REC_TIDAL_ID), id))
                title = P(r, REC_TITLE) ? P(r, REC_TITLE) : "", artist = P(r, REC_ARTIST),
                album = P(r, REC_ALBUM), cover = P(r, REC_COVER);
        }
        /* The download writes it as .tmp and the remux as .tmp.tag.tmp beside it, so all three fit
         * the 255 a name on the card may have (FAT's and exFAT's limit). ponytail: a copy an older
         * version saved untagged under a longer name (no room for the remux's) is still found by
         * its <id>-<quality> prefix and stays untagged, and a .tmp it left at a power-off under a
         * longer name is no longer overwritten (the new name differs; trim skips .tmp names), both
         * until Clear All Downloads. */
        tidal_name(name, sizeof name - (sizeof ".tmp.tag.tmp" - 1), key, artist, title, ext);
        tk_snprintf(td.tags[0], TIDAL_TAG, "title=%s", title ? title : "");
        tk_snprintf(td.tags[1], TIDAL_TAG, "artist=%s", artist ? artist : "");
        tk_snprintf(td.tags[2], TIDAL_TAG, "album=%s", album ? album : "");
        tk_snprintf(td.cover, sizeof td.cover, "%s", cover ? cover : "");
        tk_snprintf(td.id, sizeof td.id, "%s", id);
        tk_snprintf(td.url, sizeof td.url, "%s", url);
        tk_snprintf(td.path, sizeof td.path, TIDAL_DIR "/%s", name);
        td.job_gen = td.gen, td.job = 1, td.job_all = all;
        if (all) td.tried = 1; /* with busy: tidal_poll reads tried first */
        start = !td.busy, td.busy = 1;
    }
    pthread_mutex_unlock(td.lock);
    if (start && pthread_create(&td.thread, 0, download, 0))
        td.busy = td.job = 0;
    else if (start)
        pthread_detach(td.thread);
    return started(url, all);
}

/* Stock's stream thread (docs/internals.md#tidal-cache) and Baidu's both polled a flag every 10 ms
 * from power-on. Now each parks on a semaphore with no timer: only get_tidal_trackurl sets Tidal's
 * flag, and ringnav_tidal_track posts once it has, so the thread wakes per track asked for and
 * parks again after it. A post never gets lost (it counts), so one made mid-fetch only adds a pass.
 * Baidu's is never posted, so it parks for good. A zeroed sem_t is a semaphore at 0. */
static unsigned stream_gate[8], baidu_gate[8];

int ringnav_tidal_poll(unsigned us) { return sem_wait(stream_gate); }
int ringnav_baidu_poll(unsigned us) { return sem_wait(baidu_gate); }

/* Tidal track lists (docs/internals.md#tidal-track-lists): stock's playlist, album and
 * favourite-tracks threads each fetch one page of stTidalTracks (total, limit 50, offset, deque)
 * into /tmp/tidal_<thread>, which the page parses once the done flag is 2; the build drops their
 * done store, so each runs here once per page, parsed here, until the list is whole. The page then
 * parses an empty reply, so the last page isn't added twice. A page that adds nothing (a failed
 * request) or an offset moved under it ends the run; a
 * failed first page is left for the page's own parse, as stock. ponytail: TIDAL_MAX_TRACKS caps a
 * list at 40 requests, the wait before it shows; raise it if long lists load quickly enough.
 * Closing a page leaves its thread running, and every page has the one list: a run whose list was
 * emptied, or that a newer run follows, drops its reply, and one its own page no longer waits for
 * leaves the done flag alone. */
#define TIDAL_MAX_TRACKS 2000
extern int stock_tidalplaylist_trampoline(void *id);
extern int stock_tidalalbum_trampoline(void *id);
extern int stock_tidalfavs_trampoline(void *offset);
extern void stock_tidal_open_trampoline(void);
extern int stock_tidal_collection_trampoline(void);

static unsigned list_lock[6];         /* MIPS glibc's zeroed mutex: stTidalTracks and these */
static unsigned list_run, list_of[2]; /* the newest run, and the newest an album's or playlist's
                                       * page (0) and My Collection (1) wait for */

/* The two that empty the list, as a page opens or loads again, before it starts its thread. */
void ringnav_tidal_open(void) {
    pthread_mutex_lock(list_lock);
    list_of[0] = ++list_run;
    stock_tidal_open_trampoline();
    pthread_mutex_unlock(list_lock);
}
int ringnav_tidal_collection(void) {
    pthread_mutex_lock(list_lock);
    list_of[1] = 0;
    /* Only Tracks clears the shared list (0x4df434). An album can finish after this clear
     * but before the new worker starts. Other tabs and Add to Playlist leave its run alone. */
    if (!addplaylists_flag && I(selection_collection, 0) == 3) ++list_run;
    int r = stock_tidal_collection_trampoline();
    pthread_mutex_unlock(list_lock);
    return r;
}

static void tidal_pages(int (*page)(void *), int (*parse)(const char *), void *arg, int favs,
                        volatile unsigned char *done) {
    int *t = (int *)stTidalTracks;
    char path[32];
    snprintf(path, sizeof path, "/tmp/tidal_%u", (unsigned)pthread_self());
    pthread_mutex_lock(list_lock);
    unsigned run = list_of[favs] = ++list_run;
    int offset = favs ? (int)(long)arg : t[2];
    unsigned first = P(t, 12) ? deque_size(P(t, 12)) : 0;
    for (unsigned had = first;;) {
        pthread_mutex_unlock(list_lock);
        unlink(path); /* a failed request must not leave the last page to parse again */
        page(favs ? (void *)(long)offset : arg);
        pthread_mutex_lock(list_lock);
        if (run != list_run || run != list_of[favs]) {
            unlink(path);
            break;
        }
        unsigned n = parse(path) > 0 && P(t, 12) ? deque_size(P(t, 12)) : 0;
        if (n <= had && had == first) break;
        if (n <= had || t[1] <= 0 || offset < 0 || t[0] <= offset || t[1] >= t[0] - offset ||
            n >= TIDAL_MAX_TRACKS || t[2] != offset) {
            void *f = fopen(path, "w");
            if (f) fputs("{\"items\":[]}", f), fclose(f);
            break;
        }
        had = n, t[2] = offset += t[1];
    }
    if (run == list_of[favs]) *done = 2;
    pthread_mutex_unlock(list_lock);
}

int ringnav_tidal_playlist(void *id) {
    tidal_pages(stock_tidalplaylist_trampoline, parseTidalPlaylistDetailJson, id, 0,
                &tidal_albuminfo_thread_run);
    return 0;
}
int ringnav_tidal_album(void *id) {
    tidal_pages(stock_tidalalbum_trampoline, parseTidalAlbumDetailJson, id, 0,
                &tidal_albuminfo_thread_run);
    return 0;
}
/* My Collection's Tracks: stock pages these on a touch scroll to the list's end, which the wheel
 * evidently doesn't reach (inferred from #101, not traced); after the whole list stTidalTracks'
 * offset is the last page's, so that check finds no more. */
int ringnav_tidal_favs(void *offset) {
    tidal_pages(stock_tidalfavs_trampoline, parseTidalColTracksJson, offset, 1,
                &tidal_collection_thread_run);
    return 0;
}

/* Card apps' URL queues (docs/internals.md#card-apps, "urls" in addon.c's caps). The app names a
 * Q2URLS/1 file in its .play: "#Q2URLS/1\tstart=<i>", then a line a song,
 * "url-or-card-path\ttitle\tartist\talbum\tcover-url\tseconds[\titem\tfav]". app_urls_play
 * builds stock Tidal records from it as load_titaltracks_ex (0x48688c) does (REC_TYPE 8, +0x38
 * 0xf1), each REC_TIDAL_ID "app:<gen>:<n>", and plays them as a Tidal page does (play_folder 0xf1).
 * mclStartPlayer asks get_tidal_trackurl for a 0xf1 record; ringnav_tidal_track answers an app's
 * itself (app_track) with the URL kept here, so Tidal's API and stock's stream thread never see the
 * id. A record whose REC_PATH is a card path plays as a local file: mclStartPlayer does that after
 * the call. The URLs are one queue's (au), by its generation, and so is its lyrics folder
 * (app_lyrics). A song whose line names an item has its app's heart on Now Playing (app_fav). A
 * queue whose header says now=1 has its song playing told to its app (app_urls_at, addon.c
 * now_poll). */
#define AU_MAX (256 << 10) /* the file read this far, as addon.c's M3U_MAX */
#define AU_SONGS 5000 /* the songs a queue keeps, later lines passed over: records stay small */
/* A line's URL or card path this long, each } counted as stock's %0x7d, is passed over: stock
 * strcpys it into a 0x600 stack buffer (mclStartPlayer, mcl_tidalStartPlayer) and then expands
 * the } in place, unbounded. */
#define AU_PATH 1024
/* A string's length as stock's player holds it: each } becomes %0x7d. */
static unsigned player_len(const char *s) {
    unsigned len = strlen(s);
    for (; *s; ++s) len += (*s == '}') * 4;
    return len;
}
/* Whether a record's REC_PATH has no room in stock's player (playback.c: a track's start and its
 * gapless preload); a record with none never does. */
int player_no_room(const char *s) { return s && player_len(s) >= AU_PATH; }

/* Stock's stream thread copies the manifest's urls[0] into two 1,024-byte stack buffers with
 * strcpy, then mcl_tidalStartPlayer copies it into a 0x600 one. The build has the first copy
 * (0x487c48) call here: a URL under AU_PATH as the player holds it is copied, a longer one, or
 * none, becomes "", as a reply with no URL (tidal_play starts nothing). */
char *ringnav_tidal_url(char *dst, const char *src) {
    *dst = 0;
    if (src && player_len(src) < AU_PATH) memcpy(dst, src, strlen(src) + 1);
    return dst;
}
/* The manifest's urls, or none when it isn't JSON: stock looked in the 0 cJSON_Parse gives then. */
void *ringnav_tidal_urls(void *manifest, const char *name) {
    return manifest ? cJSON_GetObjectItem(manifest, name) : 0;
}
#define AU_ITEM 128     /* an item this long or longer is none: the song's heart stays stock's */
#define AU_WAKE_MS 5000 /* the most a song waits for its app, started for it, to answer */
/* stock's, at build.py APP_URL_CALLS (checked against the demo's symbols) */
#define mclSetPause ((int (*)(void))0x5c12f8u)
#define tidal_playurl ((int (*)(int))0x5c0414u)
#define toolsFreeStSongInfo ((void (*)(void *))0x5d6dc0u)
#define curl_stop_httpget ((int (*)(void))0x509c18u)
#define player_set_coverinfo ((int (*)(const char *, const char *, int))0x5212bcu)
static struct {
    unsigned lock[16];     /* a zeroed pthread mutex, as td.lock */
    char **urls;           /* the queue's URLs, 0 for a card path; n of them */
    unsigned n, gen, play; /* gen: the queue's; play: app_track's count, the latest start's */
    char lyr[64];          /* the queue's lyrics folder: its path with .lyrics for .urls */
    unsigned start[16]; /* app_start's mutex: one start at a time, as stock's one stream thread */
    char **items;       /* each song's item, its app's own id for it; 0 for none (app_fav) */
    unsigned char *fav; /* each song's heart, 1 a favourite: its line's, then the presses since */
    char app[16];       /* the queue's app, from its /tmp/q2-<id>.urls */
    int hearts;         /* isFav_playing is an app song's (app_track), until a queue loads */
    int now;            /* its header asked for now=1: addon.c tells the app what plays */
} au;

static int web(const char *s) {
    return tk_str_start_with(s, "http://") || tk_str_start_with(s, "https://");
}

/* Whether path held a Q2URLS/1 queue with a song, now playing. */
int app_urls_play(const char *path) {
    char *raw = calloc(1, AU_MAX + 1), *line, *end;
    void *f = raw ? fopen(path, "r") : 0;
    unsigned got = f ? fread(raw, 1, AU_MAX, f) : 0;
    if (f) fclose(f);
    if (got == AU_MAX) /* a cut last line goes */
        *(strrchr(raw, '\n') ? strrchr(raw, '\n') + 1 : raw) = 0;
    if (!raw || !tk_str_start_with(raw, "#Q2URLS/1")) return free(raw), 0;
    line = strstr(raw, "\n");
    char *s = strstr(raw, "start=");
    int start = s && (!line || s < line) ? atoi(s + 6) : 0;
    /* now=1, a header field of its own: a tab before it, a tab or the line's end after */
    char *o = strstr(raw, "\tnow=1");
    int now = o && (!line || o < line) && (!o[6] || o[6] == '\t' || o[6] == '\r' || o[6] == '\n');
    unsigned n = 0, gen = au.gen + 1;
    char **urls = calloc(AU_SONGS, sizeof *urls), **items = calloc(AU_SONGS, sizeof *items);
    unsigned char *fav = calloc(AU_SONGS, 1);
    void *q = song_list();
    for (line = line ? line + 1 : 0; urls && items && fav && line && *line && n < AU_SONGS;
         line = end) {
        if ((end = strstr(line, "\n"))) *end++ = 0;
        char *fld[8], *c = line;
        for (int k = 0; k < 8; ++k) { /* a field missing is empty */
            char *tab = strstr(c, "\t");
            fld[k] = c;
            if (tab)
                *tab = 0, c = tab + 1;
            else
                c += strlen(c);
        }
        if (!*fld[0] || player_len(fld[0]) >= AU_PATH) continue;
        /* a server's string reaches stock's player as a web URL or a card path, nothing else */
        if (!web(fld[0]) && !card_path(fld[0])) continue;
        char id[32];
        tk_snprintf(id, sizeof id, "app:%u:%u", gen, n);
        unsigned rec[0x58 / 4] = { 0 }; /* stSongInfo: _deque_push_back copies it */
        P(rec, REC_TIDAL_ID) = strdup(id);
        P(rec, REC_NAME) = strdup(*fld[1] ? fld[1] : "Unknown"); /* printed with %s: never NULL */
        P(rec, REC_PATH) = strdup(web(fld[0]) ? "" : fld[0]);
        P(rec, REC_TITLE) = strdup(*fld[1] ? fld[1] : "Unknown");
        if (*fld[2]) P(rec, REC_ARTIST) = strdup(fld[2]);
        if (*fld[3]) P(rec, REC_ALBUM) = strdup(fld[3]);
        if (web(fld[4])) P(rec, REC_COVER) = strdup(fld[4]); /* stock's cover thread curls it */
        I(rec, REC_TYPE) = 8;
        I(rec, 0x38) = 0xf1;
        _deque_push_back(q, rec);
        toolsFreeStSongInfo(rec);
        if (*fld[6] && strlen(fld[6]) < AU_ITEM) /* the app's heart: an item, and 1 a favourite */
            items[n] = strdup(fld[6]),
            fav[n] = fld[7][0] == '1' && (!fld[7][1] || fld[7][1] == '\r');
        urls[n++] = web(fld[0]) ? strdup(fld[0]) : 0;
    }
    free(raw);
    if (!n) return free(urls), free(items), free(fav), deque_destroy(q), 0;
    pthread_mutex_lock(au.lock);
    char **old = au.urls, **old_items = au.items;
    unsigned char *old_fav = au.fav;
    unsigned had = au.n;
    au.urls = urls, au.items = items, au.fav = fav, au.n = n, au.gen = gen, au.now = now;
    tk_snprintf(au.lyr, sizeof au.lyr, "%.*s.lyrics", (int)strlen(path) - 5, path);
    /* /tmp/q2-<id>.urls, the one path addon.c takes */
    tk_snprintf(au.app, sizeof au.app, "%.*s", (int)strlen(path) - 13, path + 8);
    pthread_mutex_unlock(au.lock);
    for (unsigned i = 0; old && i < had; ++i) free(old[i]), free(old_items[i]);
    free(old), free(old_items), free(old_fav);
    play_folder(q, start >= 0 && (unsigned)start < n ? start : 0,
                0xf1); /* playing_page copies it */
    deque_destroy(q);
    return 1;
}

/* id's song in the latest queue (app:<gen>:<n>), its n; -1 for an older queue's or no app's.
 * Under au.lock. */
static int au_at(const char *id) {
    if (!id || !tk_str_start_with(id, "app:")) return -1;
    char *c;
    unsigned gen = (unsigned)strtol(id + 4, &c, 10);
    unsigned n = *c == ':' ? (unsigned)strtol(c + 1, 0, 10) : ~0u;
    return gen == au.gen && n < au.n ? (int)n : -1;
}

/* Now Playing's heart on a card app's streamed song (ratings.c rate_fav_click): -1 when the song
 * playing isn't an app's, and the heart is stock's; -3 for an app's whose line named no item (or a
 * queue replaced since), which has no heart at all: stock's would call Tidal with no id. Else the
 * press goes to the app's fav.log (addon_fav), the song's heart flips, and stock's own flag for
 * the playing Tidal track (isFav_playing, which Now Playing's update draws for a 0xf1 queue) with
 * it; its new state, or -2 when the card didn't take the press, the heart left as it was. */
int app_fav(void) {
    unsigned pos, n;
    void *r = *(volatile int *)MCL_TYPE == 0xf1 ? queue_now(&pos, &n) : 0;
    const char *id = r ? P(r, REC_TIDAL_ID) : 0;
    char item[AU_ITEM] = "", app[sizeof au.app];
    pthread_mutex_lock(au.lock);
    int at = au_at(id), on = at >= 0 && au.items[at] && !au.fav[at];
    if (at >= 0 && au.items[at])
        tk_snprintf(item, sizeof item, "%s", au.items[at]),
            tk_snprintf(app, sizeof app, "%s", au.app);
    pthread_mutex_unlock(au.lock);
    if (!*item) return id && tk_str_start_with(id, "app:") ? -3 : -1; /* never Tidal's API */
    if (!addon_fav(app, "item", item, on)) return -2; /* a card write: outside the lock */
    pthread_mutex_lock(au.lock);
    if (au_at(id) == at) au.fav[at] = (unsigned char)on; /* the same queue still */
    pthread_mutex_unlock(au.lock);
    isFav_playing = (unsigned char)on;
    return on;
}

/* A queue loading (playback.c ringnav_load): an app song's heart, left in stock's isFav_playing,
 * goes with it. Stock sets the flag only when a Tidal page checks its favourites
 * (get_tidal_fav_flag, from the Tidal page and More), not per track, so a Tidal queue played next
 * would show the last app song's heart. Stock's own value is left alone. */
void app_fav_load(void) {
    pthread_mutex_lock(au.lock);
    if (au.hearts) au.hearts = 0, isFav_playing = 0;
    pthread_mutex_unlock(au.lock);
}

/* The song playing's place among the songs kept (its id's n, as start= counts) while the queue
 * playing is the latest URL queue and its header said now=1 (addon.c now_poll); -1 otherwise: a
 * Tidal or local queue, an older one, or one that didn't ask. The record is the 0xf1 queue's at
 * MCL_POS, as get_tidal_trackurl finds it. */
int app_urls_at(void) {
    unsigned pos, n;
    void *r = I(MCL_TYPE, 0) == 0xf1 ? queue_now(&pos, &n) : 0;
    pthread_mutex_lock(au.lock);
    int at = au.now ? au_at(r ? P(r, REC_TIDAL_ID) : 0) : -1;
    pthread_mutex_unlock(au.lock);
    return at;
}

/* The .lrc a card app leaves for a track of its latest queue (id app:<gen>:<n>), in out:
 * /tmp/q2-<id>.lyrics/<n>.lrc beside its /tmp/q2-<id>.urls (lyrics.c ringnav_lyric reads it).
 * Whether it is that queue's. */
int app_lyrics(const char *id, char *out, unsigned size) {
    if (!id || !tk_str_start_with(id, "app:")) return 0;
    char *c;
    unsigned gen = (unsigned)strtol(id + 4, &c, 10);
    if (*c != ':') return 0;
    unsigned n = (unsigned)strtol(c + 1, 0, 10);
    pthread_mutex_lock(au.lock);
    int ok = gen == au.gen;
    if (ok) tk_snprintf(out, size, "%s/%u.lrc", au.lyr, n);
    pthread_mutex_unlock(au.lock);
    return ok;
}

/* A track's URL to the player, off the caller's thread as stock's stream thread does it (the player
 * waits there), one at a time as that thread's are; a later start, or a queue loaded since, drops
 * one still waiting. Then what the stream thread does after mcl_tidalStartPlayer (0x487ca8): a
 * start that was to stay paused pauses, and transposition arms Now Playing's tick
 * (get_onlineid3info, auto-advance). The trampoline is stock's own, past tidal_start's hook. */
typedef struct {
    unsigned play, loads;
    char app[16]; /* the queue's app when it started for this song (addon_wake), else "" */
    char url[];
} au_job;

/* Something other than stock's player plays: a station or a source app (paused doesn't
 * count), or a card game has the sound. The trampoline passes ringnav_start_player's checks, so a
 * job started meanwhile (the app's wait) mustn't take the PCM from it; one that didn't wait
 * goes as before. Stock's own player isn't asked: an earlier URL still inside stock's start lands
 * after app_track's mclStop. */
static int au_other(void) {
    return (media_owner() > OWNER_LOCAL && media_playing()) || addon_game_audio();
}

static void *app_start(void *arg) {
    au_job *j = arg;
    /* the app started for it: its socket takes a connection once it serves, AU_WAKE_MS at most; a
     * later start, a queue loaded since or anything else playing (au_other) ends the wait. Outside
     * au.start: a card song's start, on the UI thread, waits for that. ponytail: Stop Streaming
     * Services and USB storage (addon_stop, addon_card_away) don't touch au, so the wait runs on
     * and the URL fails; a call from them raising au.play would end it. */
    for (unsigned t = 0; *j->app && t < AU_WAKE_MS && j->play == au.play &&
                         j->loads == playback_loads && !au_other() && !addon_answers(j->app);
         t += 100)
        usleep(100000);
    pthread_mutex_lock(au.start);
    if (j->play == au.play && j->loads == playback_loads && !(*j->app && au_other())) {
        stock_tidal_trampoline(j->url);
        if (j->play == au.play && j->loads == playback_loads) { /* else a later one's or queue's */
            if (savestartbt) savestartbt = 0, mclSetPause();
            transposition = 1;
        }
    }
    pthread_mutex_unlock(au.start);
    free(j);
    return 0;
}

/* get_tidal_trackurl for an app's record r (id "app:<gen>:<n>"): as stock does around it (0x4840d4,
 * 0x484178), offline gives up, and the player stops before the URL. A queue replaced since (gen)
 * has no URL: the player stays stopped. Any start here drops an earlier URL still waiting and, as
 * stock (0x4840dc), clears the stream thread's flag, so it fetches nothing more. ponytail: stock's
 * curl_stop_httpget (0x509c18) only sets a flag httpRequest never reads, so a Tidal fetch in
 * flight runs on, at most httpRequest's 7 s timeout a request, and its answer can start over this
 * one. A card file arms mclAutoChange's flag itself (-0x426c > 0, which the stream thread's
 * transposition sets for a URL, so a queue of card files advances): only the idle tick reads it, on
 * the thread that runs nearly every start, so it can't pass a start before stock has it running.
 * ponytail: a start on another thread (player_save_start's jack and Bluetooth restarts) could be
 * passed by that tick while the player is stopped; arm after ringnav_start_player's start if a
 * double skip is ever seen there.
 * A URL on 127.0.0.1 is the app's own server's: an app that ended (idle, or stopped) is started
 * here (addon_wake) and app_start waits for its socket, so the song doesn't fail. */
static int app_track(void *r, const char *id) {
    pthread_mutex_lock(au.lock);
    unsigned play = ++au.play;
    int at = au_at(id);
    /* Now Playing's heart (app_fav), and the one a dropped Download All answer puts back
     * (tidal_play) */
    td.fav = isFav_playing = at >= 0 && au.items[at] ? au.fav[at] : 0;
    au.hearts = 1;
    pthread_mutex_unlock(au.lock);
    if (tidalfurlstart) tidalfurlstart = 0, curl_stop_httpget();
    /* NOLINTNEXTLINE(clang-analyzer-core.NullPointerArithm): only called for an app: id */
    const char *path = P(r, REC_PATH);
    if (path && *path) { /* mclStartPlayer plays it after this */
        tidal_playurl(1);
        /* it writes its own play command after this returns, with no mclStop: a stream still
         * inside stock's start (100 or 150 ms asleep before it writes, 0x5c3410) must land first */
        pthread_mutex_lock(au.start);
        pthread_mutex_unlock(au.start);
        return 1;
    }
    int net = networkGetConnectStatus();
    if (net <= 0) return net;
    tidal_playurl(0);
    mclStop();
    pthread_mutex_lock(au.lock);
    int k = au_at(id);
    const char *url = k >= 0 ? au.urls[k] : 0;
    au_job *j = url ? calloc(1, sizeof *j + strlen(url) + 1) : 0;
    /* NOLINTNEXTLINE(bugprone-not-null-terminated-result): calloc'd a byte more: a NUL ends it */
    if (j) memcpy(j->url, url, strlen(url)), j->play = play, j->loads = playback_loads;
    /* a song the app serves itself, on 127.0.0.1 (q2-jellyfin's relay): the app, ended since,
     * starts first, and the job waits for it */
    if (j && tk_str_start_with(url, "http://127.0.0.1") && (url[16] == ':' || url[16] == '/'))
        tk_snprintf(j->app, sizeof j->app, "%s", au.app);
    pthread_mutex_unlock(au.lock);
    if (j && *j->app && !addon_wake(j->app)) *j->app = 0; /* running: no wait */
    unsigned long t = 0;
    if (j && pthread_create(&t, 0, app_start, j))
        free(j);
    else if (j)
        pthread_detach(t);
    return 1;
}

/* get_onlineid3info's cover request (build.py COVERINFO_CALL, r the record from $s1): an app's
 * REC_COVER is a URL, so type 2 (curl to /tmp/dlnadownpic.jpg on stock's cover thread, scaled to
 * 320 px), not a Tidal image id (type 4: Tidal's server and session). */
int app_coverinfo(const char *cover, const char *name, int type, void *r) {
    const char *id = r ? P(r, REC_TIDAL_ID) : 0;
    if (id && tk_str_start_with(id, "app:")) type = 2;
    return player_set_coverinfo(cover, name, type);
}
__asm__(".globl app_coverinfo_call\napp_coverinfo_call:\nmove $a3, $s1\nj app_coverinfo\n");

extern int stock_tidaltrack_trampoline(void *a, void *b, void *c, void *d);
/* get_tidal_trackurl: any Tidal track asked for (a queue restored at power-on, a pick in Now
 * Playing) wakes the stream thread, after stock has set its flag (0x484198); a card app's is
 * answered here (app_track) and never reaches stock's. */
int ringnav_tidal_track(void *a, void *b, void *c, void *d) {
    unsigned pos, n;
    void *r = queue_now(&pos, &n);
    const char *id = r ? P(r, REC_TIDAL_ID) : 0;
    /* A song to play comes before one Download All asked for: the fetch in flight's answer
     * tidal_play passes over (dropped), its flag is cleared, which stock raises again for its own
     * song (0x484198) and offline leaves down, so the thread doesn't fetch that song again, and
     * tidal_poll asks for nothing while stock sets up its own (starting), then for that song
     * again. ponytail: stock's curl_stop_httpget (0x509c18) only sets a flag httpRequest never
     * reads, so the song to play waits for the fetch in flight, at most httpRequest's 7 s
     * timeout a request. */
    pthread_mutex_lock(td.lock);
    td.dropped = *td.asked != 0, td.starting = !(id && tk_str_start_with(id, "app:"));
    if (*td.asked) tidalfurlstart = 0;
    pthread_mutex_unlock(td.lock);
    if (!td.starting) return app_track(r, id);
    int ret = stock_tidaltrack_trampoline(a, b, c, d);
    td.starting = 0;
    sem_post(stream_gate);
    return ret;
}

/* Power can go away immediately after the final warning. Save only track IDs on this
 * card, never URLs or credentials. The current song may finish during the save: the
 * normal cache check on resume skips it. Stop the worker as Clear All does, leaving
 * completed files alone. */
static int track_id(const char *id) {
    unsigned n = 0;
    while (id && n < 40 && id[n] >= '0' && id[n] <= '9') ++n;
    return n && !id[n];
}

void tidal_pause_downloads(void) {
    pthread_mutex_lock(td.lock);
    unsigned n = td.all ? deque_size(td.all) : 0;
    unsigned left = n > td.at ? n - td.at : 0;
    if (!td.all && td.busy && !tidal_paused()) left = 1;
    char *ids = left && left <= TIDAL_MAX_TRACKS ? calloc(left, 41) : 0;
    unsigned len = 0;
    for (unsigned i = 0; ids && i < left; ++i) {
        const char *id = td.all ? P(deque_at(td.all, td.at + i), REC_TIDAL_ID) : td.id;
        if (!track_id(id)) continue;
        while (*id) ids[len++] = *id++;
        ids[len++] = '\n';
    }
    ++td.cleared, ++td.gen, td.job = 0;
    all_drop();
    pthread_mutex_unlock(td.lock);
    /* the folder and the new name synced too, as a kept copy's: the power may go now */
    if (len && blob_io(PAUSED_IDS, PAUSED_IDS ".tmp", ids, len, 1))
        sync_file(TIDAL_DIR), sync_file(PAUSED_IDS);
    free(ids);
}

/* Rebuild Download All's private list, not the playing queue. As for app_urls_play,
 * the deque copies each record, including its strings. Reject a partial list as a unit. */
static int paused_songs(void *all) {
    unsigned size;
    char *ids = read_all(PAUSED_IDS, TIDAL_MAX_TRACKS * 41, &size);
    if (!ids) {
        /* Keep the list after a transient read failure, but never offer an oversized one again. */
        if (file_size(PAUSED_IDS) > TIDAL_MAX_TRACKS * 41) unlink(PAUSED_IDS);
        return 0;
    }
    unsigned count = 0;
    for (char *p = ids, *end; p < ids + size; p = end + 1) {
        end = strstr(p, "\n");
        if (!end || ++count > TIDAL_MAX_TRACKS) goto bad;
        *end = 0;
        if (!track_id(p)) goto bad;
        unsigned rec[0x58 / 4] = { 0 };
        P(rec, REC_TIDAL_ID) = p;
        _deque_push_back(all, rec);
    }
    if (!count) goto bad;
    free(ids);
    return (unsigned)deque_size(all) == count;
bad:
    free(ids);
    unlink(PAUSED_IDS); /* a damaged list must not block the normal download row */
    return 0;
}

/* Download All (docs/internals.md#tidal-download-all) ends, on the UI thread: its count is told
 * once the screen is on (tidal_poll). */
static void all_end(void) {
    pthread_mutex_lock(td.lock);
    td.told = td.saved + 1, td.of = deque_size(td.all);
    td.full = td.full && td.at < td.of; /* a run that reached its last song wasn't stopped */
    all_drop();
    pthread_mutex_unlock(td.lock);
}

/* A run over, or Stop Streaming Services (settings.c sc_click): no list left to finish. */
void tidal_all_stop(void) {
    if (td.all) all_end();
    unlink(PAUSED_IDS);
}

/* USB Storage takes the card (navigation.c ringnav_usbmode): every transfer ends, Download All's
 * first (so no answer queues it a job meanwhile), its count told later, then a played song's (gen,
 * progress), and its .tmp goes before stock's umount. ponytail: a download still in its ffmpeg tag
 * remux 3 s after USB Storage starts writes as USB takes the card: the remux, then its renames and
 * trim; kill the child if that bites. */
void tidal_card_away(void) {
    if (td.all) all_end(); /* leave a paused list on the card */
    pthread_mutex_lock(td.lock);
    ++td.gen, td.job = 0;
    pthread_mutex_unlock(td.lock);
    for (unsigned start = time_now_ms(); td.busy && time_now_ms() - start < 3000;) sleep_ms(50);
}

/* Tidal Downloads' first row (library_lists.c): its caption in out. A press starts Download All on
 * the Tidal songs of the queue playing (0xf1, as get_tidal_trackurl's; a card app's ids are
 * "app:"), kept as a copy, so another queue played meanwhile changes nothing; or ends it. */
void tidal_all(int press, char *out, unsigned size) {
    void *q = I(MCL_TYPE, 0) == 0xf1 ? P(mcl_pdeqplaylist, 0) : 0;
    int paused = tidal_paused();
    if (press && td.all)
        tidal_all_stop();
    else if (press) {
        void *all = song_list();
        if (paused) {
            if (!paused_songs(all)) {
                deque_destroy(all);
                toast(tr("Could not read paused downloads"));
                tk_snprintf(out, size, "%s",
                            tidal_paused() ? tr("Finish Paused Downloads")
                                           : tr("Download Playing Songs"));
                return;
            }
        }
        for (unsigned i = 0, n = !paused && q ? deque_size(q) : 0; i < n; ++i) {
            void *r = deque_at(q, i);
            const char *id = P(r, REC_TIDAL_ID);
            if (id && *id && strlen(id) < sizeof td.asked && !tk_str_start_with(id, "app:"))
                _deque_push_back(all, r);
        }
        pthread_mutex_lock(td.lock);
        if (deque_size(all))
            td.all = all, td.at = td.saved = td.idle = td.told = td.since = 0,
            td.tried = td.misses = td.full = 0;
        pthread_mutex_unlock(td.lock);
        if (!td.all) deque_destroy(all), toast(tr("Play a Tidal album or playlist first"));
        /* The folder, as tidal_play makes it before its card_space: tidal_poll's statfs of a
         * missing one fails, which reads as a full card and ends the run at once. */
        else
            mkdir(TIDAL_DIR, 0755);
    }
    unsigned n = td.all ? deque_size(td.all) : 0;
    if (n)
        tk_snprintf(out, size, tr("Downloading %u of %u. Press to stop"), td.at < n ? td.at + 1 : n,
                    n);
    else
        tk_snprintf(out, size, "%s",
                    paused ? tr("Finish Paused Downloads") : tr("Download Playing Songs"));
}

/* ringnav_sleep, every UI loop pass, paced to a second while Download All runs or has its count to
 * tell. It holds off standby and auto power-off (not the screen's), and while no download runs it
 * passes the songs already on the card at the Streaming quality (stock's thread caps it at 3, as
 * here) and those that had their answer and weren't saved, then has stock's stream thread fetch
 * the next one's URL as it does a song's to play: the id in tidalsongid under stock's mutex, its
 * flag, the thread woken. tidal_play takes the answer. It ends after the last song, three in a
 * row not saved (Wi-Fi or the sign-in gone), TIDAL_ALL_IDLE seconds with nothing saved or asked,
 * a full card, or Tidal Cache full of its own songs (td.full). ponytail: a directory pass for each
 * song passed, on the UI thread, at most 8 a second. */
#define TIDAL_ALL_IDLE 120
void tidal_poll(void) {
    if (!td.all && !td.told) return;
    unsigned now = (unsigned)time_now_ms();
    if (now - td.polled < 1000) return;
    td.polled = now;
    if (!td.all) {
        char s[160]; /* a sentence in any language */
        if (!g_backlight_status) return;
        /* td.full: the run's next song would have deleted one of its own (trim) */
        const char *fmt = td.full      ? td.of == 1 ? tr("Tidal Cache full: %u of %u song saved")
                                                    : tr("Tidal Cache full: %u of %u songs saved")
                          : td.of == 1 ? tr("Downloaded %u of %u song")
                                       : tr("Downloaded %u of %u songs");
        tk_snprintf(s, sizeof s, fmt, td.told - 1, td.of);
        td.told = 0;
        toast(s);
        return;
    }
    reset_poweroptions_timer(1, 1, 0);
    int tried = td.tried; /* before busy: tidal_play sets the two together */
    if (td.busy) {
        td.idle = 0;
        return;
    }
    char key[64], path[300];
    unsigned n = deque_size(td.all), was = td.at;
    int level = I(tidalStreamingLevelNext, 0);
    const char *id = 0;
    for (unsigned steps = 0; !*td.asked && td.at < n && td.misses < 3;) {
        if (steps++ == 8) { /* the rest the next second: the UI thread never waits on many passes */
            id = 0;
            break;
        }
        id = P(deque_at(td.all, td.at), REC_TIDAL_ID);
        tk_snprintf(key, sizeof key, "%s-%d", id, level > 3 ? 3 : level);
        /* passed is the run's own too: trim keeps it (trim runs only after a whole transfer) */
        if (cached(key, "", path, sizeof path))
            run_song(path), ++td.saved, td.misses = 0;
        else if (tried)
            ++td.misses;
        else
            break;
        ++td.at, td.tried = tried = 0, td.idle = 0;
    }
    if (td.at >= n || td.misses >= 3 || (td.full && id) || ++td.idle > TIDAL_ALL_IDLE ||
        !card_space(TIDAL_DIR))
        tidal_all_stop();
    if (!td.all || td.at != was) tidal_all_show();
    if (!td.all || *td.asked || !id) return;
    pthread_mutex_lock(td.lock);
    if (!td.busy && !td.starting && !tidalfurlstart && networkGetConnectStatus() > 0) {
        pthread_mutex_lock((void *)tidalmutex);
        tk_snprintf((char *)tidalsongid, 0x400, "%s", id);
        pthread_mutex_unlock((void *)tidalmutex);
        tk_snprintf(td.asked, sizeof td.asked, "%s", id);
        td.fav = isFav_playing;
        tidalfurlstart = 1;
        sem_post(stream_gate);
    }
    pthread_mutex_unlock(td.lock);
}

/* Smart Wi-Fi (smart_wifi.c smart_needed): a download in progress, or Download All between two,
 * keeps the radio on. */
int tidal_busy(void) { return td.busy || td.all; }
#endif
