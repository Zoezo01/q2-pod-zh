#include <assert.h>
#include <dirent.h>
#include <errno.h>
#include <sys/wait.h>
#include <pthread.h>
#include <semaphore.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#define tk_snprintf snprintf
#define pthread_mutex_lock(m) pthread_mutex_lock((pthread_mutex_t *)(m))
#define pthread_mutex_unlock(m) pthread_mutex_unlock((pthread_mutex_t *)(m))
#define sem_wait(s) sem_wait((sem_t *)(s))
#define sem_post(s) sem_post((sem_t *)(s))
#define ringnav_dark_usleep usleep
#define I(p, o) (*(int *)((char *)(p) + (o)))
#define P(p, o) (*(void **)((char *)(p) + (o)))
#define REC_TIDAL_ID 0
#define REC_TITLE 0
#define REC_ARTIST 0
#define REC_ALBUM 0
#define REC_COVER 0
#define fork() (-1) /* tag's ffmpeg: no remux here, the copy stays as downloaded */
#define child_exit _exit
#define media_user() ((void)0)
static int thumb(const char *s, const char *d, int w, int h) { return 0; }
/* card apps' URL queues (app_urls_play, app_track): built here, not run */
#define REC_NAME 0
#define REC_PATH 0
#define REC_TYPE 0
#define tk_str_start_with(s, p) (!strncmp(s, p, strlen(p)))
static unsigned char savestartbt, transposition, tidalfurlstart, isFav_playing;
static unsigned playback_loads;
static int networkGetConnectStatus(void) { return 0; }
static int mclStop(void) { return 0; }
static void *song_list(void) { return 0; }
static void _deque_push_back(void *q, void *r) {}
static void deque_destroy(void *q) {}
static void play_folder(void *q, int i, int cls) {}
static int card_path(const char *s) { return 1; }
static long file_size(const char *p) { return -1; }
static int ff_reap(int pid, unsigned *left) { return -1; }
static int quality = 27; static void *queue;
#define tidalStreamingLevelNow (&quality)
#define tidalStreamingLevelNext (&quality)
/* Download All's (tidal_all, tidal_poll; test/fw/test_tidal.py runs them): what they reach, here only so tidal.c builds */
static unsigned char g_backlight_status, tidal_id_mutex[24];
static char tidal_song_id[0x400];
#define tidalmutex tidal_id_mutex
#define tidalsongid tidal_song_id
static void toast(const char *text) {}
#define tr(en) (en) /* language.c's, with no language: English */
static void reset_poweroptions_timer(int standby, int off, int screen) {}
static void tidal_all_show(void) {}
static void *cJSON_GetObjectItem(void *item, const char *name) { return NULL; }
static void *read_all(const char *path, unsigned max, unsigned *size) { *size = 0; return NULL; }
static int blob_io(const char *path, const char *tmp, void *buf, unsigned size, int write) { return 0; }
#define mcl_pdeqplaylist (&queue)
static void *queue_now(unsigned *pos, unsigned *n) { *pos = *n = 0; return 0; }
static int play_type;
#define MCL_TYPE (&play_type)
static int addon_fav(const char *id, const char *kind, const char *key, int on) { return 0; }
static int addon_wake(const char *id) { return 0; }
static int addon_answers(const char *id) { return 1; }
enum { OWNER_LOCAL = 1 };
static int media_owner(void) { return 1; }
static int media_playing(void) { return 0; }
static int addon_game_audio(void) { return 0; }
static _Atomic int status = 1, gate, performing, performs, ended, polls, hold, parked;
static _Atomic unsigned long long clk = 1000;
static char last[64];
static int mclGetPlayStatus(void) { ++polls; return status; }
static unsigned long long now_ms(void) { return clk; }
static unsigned time_now_ms(void) { return (unsigned)clk; }
static void sleep_ms(unsigned ms) { usleep(ms * 1000); }
/* stTidalTracks as on MIPS: total, limit, offset and the deque at byte 12, here rows' address. */
static unsigned char tracks[24], tidal_albuminfo_thread_run, tidal_collection_thread_run;
static unsigned char addplaylists_flag;
static int selection_collection[1];
static int rows, runs, fail_at, reopen_at;
#define stTidalTracks tracks
static int deque_size(void *q) { return q == &rows ? rows : 0; }
static void *deque_at(void *q, unsigned i) { return 0; }
/* a stock list thread only saves the reply; its page's parser appends what the file holds, so a
 * reply left from the last page would append that page again */
static int page(void) { /* the page at the offset, unless scripted to fail */
    if (++runs == reopen_at) I(tracks, 8) = 0;
    char p[32]; snprintf(p, sizeof p, "/tmp/tidal_%u", (unsigned)pthread_self());
    FILE *f = runs != fail_at ? fopen(p, "w") : 0;
    if (f) fputs("{}", f), fclose(f);
    return 0;
}
static int parse(const char *path) {
    char want[32]; snprintf(want, sizeof want, "/tmp/tidal_%u", (unsigned)pthread_self()); assert(!strcmp(path, want));
    if (access(path, 0)) return -1;
    rows = I(tracks, 8) + I(tracks, 4) < I(tracks, 0) ? I(tracks, 8) + I(tracks, 4) : I(tracks, 0);
    return 1;
}
#define parseTidalPlaylistDetailJson parse
#define parseTidalAlbumDetailJson parse
#define parseTidalColTracksJson parse
static int stubbed(void) { /* the page's own parse is left an empty reply; removes it */
    char p[32], b[32] = ""; snprintf(p, sizeof p, "/tmp/tidal_%u", (unsigned)pthread_self());
    FILE *f = fopen(p, "r"); if (!f) return 0;
    fgets(b, sizeof b, f); fclose(f); remove(p); return !strcmp(b, "{\"items\":[]}");
}
int stock_tidalplaylist_trampoline(void *id) { assert(id == &runs); return page(); }
int stock_tidalalbum_trampoline(void *id) { return page(); }
int stock_tidalfavs_trampoline(void *offset) { assert((long)offset == I(tracks, 8)); return page(); }
static void list(int total, int offset, int fail, int reopen) {
    I(tracks, 0) = total, I(tracks, 4) = 50, I(tracks, 8) = offset, P(tracks, 12) = &rows;
    rows = offset, runs = 0, fail_at = fail, reopen_at = reopen;
    tidal_albuminfo_thread_run = tidal_collection_thread_run = 1;
}
static void headset_manual(void) {}
static int card_space(const char *d) { return 1; }
static int stream_cache(void) { return 2; }
void stock_tidal_open_trampoline(void) {}
int stock_tidal_collection_trampoline(void) { return 0; }
int stock_tidal_trampoline(const char *u) { return 0; }
int stock_tidaltrack_trampoline(void *a, void *b, void *c, void *d) { return 0; }
static int __xstat(int v, const char *p, unsigned *st) {
    struct stat s; if (stat(p, &s)) return -1; st[12] = s.st_size, st[16] = s.st_mtime; return 0;
}
typedef unsigned (*sink_t)(const void *, unsigned, unsigned, void *);
typedef int (*prog_t)(void *, long long, long long, long long, long long);
static struct { sink_t sink; void *data; prog_t prog; void *pdata; const char *url; } h;
static void *curl_easy_init(void) { return &h; }
static int curl_easy_setopt(void *c, int o, ...) {
    va_list ap; va_start(ap, o);
    if (o == 10002) h.url = va_arg(ap, const char *);
    if (o == 20011) h.sink = va_arg(ap, sink_t);
    if (o == 10001) h.data = va_arg(ap, void *);
    if (o == 20219) h.prog = va_arg(ap, prog_t);
    if (o == 10057) h.pdata = va_arg(ap, void *);
    va_end(ap); return 0;
}
static int curl_easy_perform(void *c) {
    snprintf(last, sizeof last, "%s", h.url); ++performs; performing = 1;
    while (gate) {
        while (hold) { parked = 1; usleep(1000); } /* held between two progress calls (park) */
        parked = 0;
        if (h.prog(h.pdata, 0, 0, 0, 0)) { performing = 0; return 42; } else usleep(1000);
    }
    h.sink("data", 1, 4, h.data); performing = 0; return 0;
}
static int curl_easy_getinfo(void *c, int i, long *code) { *code = 200; return 0; }
static void curl_easy_cleanup(void *c) { }
static unsigned curl_save(const void *d, unsigned size, unsigned n, void *f) { return fwrite(d, size, n, f) * size; } /* netupdate.c's */
static int renamed(const char *a, const char *b) { int r = rename(a, b); ++ended; return r; }
static int unlinked(const char *p) { int r = unlink(p); ++ended; return r; }
#define rename renamed
#define unlink unlinked
#include "card_sync.h"
TIDAL_SOURCE
static void wait_for(_Atomic int *v, int want) { for (int i = 0; i < 3000 && *v != want; i++) usleep(1000); assert(*v == want); }
static int has(const char *id) { char p[300]; snprintf(p, sizeof p, TIDAL_DIR "/%s-27.flac", id); return !access(p, 0); }
static void play(const char *id) { char u[64]; snprintf(u, sizeof u, "https://x/%s.flac", id); tidal_play(u, id, 0); }
static void finish(int n) { usleep(20000); gate = 0; wait_for(&ended, n); usleep(20000); }
/* The transfer has asked the play status since this call. progress() reads the clock before it asks, so the stop it
 * stamps or measures then is at the clock as it was: no sleep is long enough for that on a loaded machine. */
static void polled(void) { int n = polls; for (int i = 0; i < 3000 && polls == n; i++) usleep(1000); assert(polls != n); }
/* The transfer held between two progress calls until hold = 0, so the test's calls all run before its next progress() call. */
static void park(void) { hold = 1; wait_for(&parked, 1); }
int main(void) {
    gate = 1; play("A"); wait_for(&performing, 1); /* stopped 2.5 s between tracks, then playing: kept */
    polled(); clk += 2500; polled(); polled(); status = 2; finish(1); assert(has("A"));
    gate = 1; play("B"); wait_for(&performing, 1); /* stopped 3 s: Stop, dropped */
    status = 1; polled(); clk += 3001; wait_for(&ended, 2); assert(!has("B"));
    status = 2; gate = 1; play("C"); wait_for(&performing, 1); /* the same id again: one transfer */
    play("C"); finish(3); assert(has("C") && performs == 3);
    gate = 1; play("D"); wait_for(&performing, 1); /* a skip: D dropped, the same worker takes E */
    play("E"); wait_for(&ended, 4); wait_for(&performing, 1); assert(!strcmp(last, "https://x/E.flac"));
    finish(5); assert(!has("D") && has("E"));
    gate = 1; play("F"); wait_for(&performing, 1); /* G's job overtaken by a cached play: dropped */
    park(); play("G"); play("A"); hold = 0; /* both before the transfer looks: else it may start G's first */
    finish(6); usleep(50000); assert(!has("F") && !has("G") && performs == 6);
    /* Clear All under a running download: every file but .cache-size goes, and the copy that then
     * finishes is dropped, not renamed into place. */
    FILE *f = fopen(TIDAL_DIR "/.cache-size", "w"); fputs("2048M", f); fclose(f);
    gate = 1; play("H"); wait_for(&performing, 1);
    park(); tidal_clear(); int e = ended; hold = 0; /* read before the transfer's own drop is counted */
    wait_for(&performing, 0); /* Clear All stopped it itself */
    finish(e + 1);
    int left = 0; DIR *d = opendir(TIDAL_DIR);
    for (struct dirent *x; (x = readdir(d));) left += strcmp(x->d_name, ".") && strcmp(x->d_name, "..");
    closedir(d); assert(left == 1 && !access(TIDAL_DIR "/.cache-size", 0) && !has("H"));
    /* Track lists: every page, then the done flag; a failed page or a re-open ends the run. */
    list(120, 0, 0, 0); ringnav_tidal_playlist(&runs);
    assert(rows == 120 && runs == 3 && I(tracks, 8) == 100 && tidal_albuminfo_thread_run == 2 && stubbed());
    list(50, 0, 0, 0); ringnav_tidal_album(0); assert(rows == 50 && runs == 1 && I(tracks, 8) == 0 && stubbed());
    list(300, 0, 2, 0); ringnav_tidal_album(0); assert(rows == 50 && runs == 2 && tidal_albuminfo_thread_run == 2 && stubbed());
    list(300, 0, 1, 0); ringnav_tidal_album(0); assert(rows == 0 && runs == 1 && !stubbed()); /* stock's own error */
    list(300, 0, 0, 2); ringnav_tidal_playlist(&runs); assert(runs == 2 && stubbed());
    list(5000, 0, 0, 0); ringnav_tidal_playlist(&runs); assert(rows == 2000 && runs == 40 && stubbed());
    /* favourites from the scroll handler's second page: the offset is the thread's argument */
    list(175, 50, 0, 0); ringnav_tidal_favs((void *)50L);
    assert(rows == 175 && runs == 3 && I(tracks, 8) == 150 && tidal_collection_thread_run == 2 && stubbed());
    return 0;
}
