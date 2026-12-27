
#include <assert.h>
#include <signal.h>
#include <stdarg.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include "peq.h"
int scrobble_ready(int *), scrobble_start(void), scrobble_poll(int *), scrobble_flag(const char *);
int scrobble_append(const char *, unsigned);

static const char *cfg[7]; /* TOKEN, USER, PASSWORD, API_KEY, API_SECRET, ALBUM_ARTIST, AUTO */
int toolsReadConfig(const char *path, const char *section, const char *key, char *out, const char *def) {
    static const char *const keys[] = { "TOKEN", "USER", "PASSWORD", "API_KEY", "API_SECRET", "ALBUM_ARTIST", "AUTO" };
    static const char *const sections[] = { "LISTENBRAINZ", "LASTFM", "LASTFM", "LASTFM", "LASTFM", "SCROBBLE", "SCROBBLE" };
    assert(strstr(path, "/mnt/mmc/.q2/data/scrobble.ini"));
    for (int i = 0; i < 7; i++)
        if (!strcmp(key, keys[i]) && !strcmp(section, sections[i]) && cfg[i]) { strcpy(out, cfg[i]); return 1; }
    return -1; /* stock leaves out alone for a missing file or key */
}

/* libcurl: every request is dumped as url, headers, verify, body; replies are scripted. */
typedef unsigned (*writer)(const char *, unsigned, unsigned, void *);
typedef struct node { const char *s; struct node *next; } node;
static struct { const char *url, *body; node *h; writer w; void *ctx; long verify, code; } easy;
static int requests, fail_at = -1, no_key, append_at = -1;
static FILE *dump;
void *curl_easy_init(void) { memset(&easy, 0, sizeof easy); return &easy; }
void *curl_slist_append(void *list, const char *s) {
    node *n = calloc(1, sizeof *n), *l = list;
    n->s = s;
    if (!l) return n;
    while (l->next) l = l->next;
    l->next = n;
    return list;
}
void curl_slist_free_all(void *list) { for (node *n = list, *x; n; n = x) x = n->next, free(n); }
int curl_easy_setopt(void *c, int opt, ...) {
    va_list a;
    va_start(a, opt);
    assert(c == &easy);
    if (opt == 10002) easy.url = va_arg(a, const char *);
    else if (opt == 10015) easy.body = va_arg(a, const char *);
    else if (opt == 10023) easy.h = va_arg(a, node *);
    else if (opt == 20011) easy.w = va_arg(a, writer);
    else if (opt == 10001) easy.ctx = va_arg(a, void *);
    else if (opt == 64) { easy.verify = va_arg(a, long); assert(easy.verify == 1); }
    else if (opt == 81) assert(va_arg(a, long) == 2);
    else if (opt == 10065) assert(strstr(va_arg(a, const char *), "/etc/scrobble-ca.pem"));
    else assert(opt == 99 || opt == 13 || opt == 78 || opt == 81); /* no SSL_CTX_FUNCTION: libcurl checks no dates */
    va_end(a);
    return 0;
}
int curl_easy_perform(void *c) {
    int i = requests++;
    if (i == append_at) scrobble_append("New\tB\tListen\t\t100\tL\t1700009999\t\n", 33); /* a listen meanwhile */
    fprintf(dump, "%s\t", easy.url);
    for (node *n = easy.h; n; n = n->next) fprintf(dump, "%s|", n->s);
    fprintf(dump, "\t%ld\t%s\n", easy.verify, easy.body);
    const char *reply = !strstr(easy.url, "audioscrobbler") ? "{\"status\":\"ok\"}"
                        : strstr(easy.body, "auth.getMobileSession") ? (no_key ? "{\"session\":{}}" : "{\"session\":{\"name\":\"u\",\"key\":\"SK123\"}}")
                        : "{\"scrobbles\":{\"@attr\":{\"accepted\":1,\"ignored\":0}}}";
    easy.code = i == fail_at ? 500 : 200;
    easy.w(reply, 1, (unsigned)strlen(reply), easy.ctx);
    return 0;
}
int curl_easy_getinfo(void *c, int opt, ...) {
    va_list a;
    va_start(a, opt);
    assert(c == &easy && opt == 0x200002);
    *va_arg(a, long *) = easy.code;
    va_end(a);
    return 0;
}
void curl_easy_cleanup(void *c) { assert(c == &easy); }

static char *slurp(const char *path) {
    static char s[1 << 20];
    FILE *f = fopen(path, "rb");
    size_t n = f ? fread(s, 1, sizeof s - 1, f) : 0;
    if (f) fclose(f);
    s[n] = 0;
    return f ? s : 0;
}
static int lines(const char *s) { int n = 0; for (; s && *s; s++) n += *s == '\n'; return n; }
static int run(int *sent) {
    int r, started = scrobble_start();
    if (started <= 0) return started - 10;
    while (!(r = scrobble_poll(sent))) usleep(1000);
    assert(!scrobble_poll(sent)); /* reported once */
    return r;
}
static void write_log(int n) {
    FILE *f = fopen(ROOT "/mnt/mmc/.scrobbler.log", "wb");
    fputs("#AUDIOSCROBBLER/1.1\n#TZ/UTC\n#CLIENT/Q2 Pod\n", f);
    for (int i = 0; i < n; i++)
        fprintf(f, "Art \"%d\" \\ &=+%%\xc3\xa9\t%s\tTitle %d\t%d\t%d\tL\t%d\t\n", i, i % 10 ? "Alb/um" : "", i, i, 200 + i, 1700000000 + i);
    fputs("Skipped\tA\tT\t\t200\tS\t1700000000\t\njunk\n# a comment\n", f);
    fclose(f);
}
#define LOG ROOT "/mnt/mmc/.scrobbler.log"
#define HEADER "#AUDIOSCROBBLER/1.1\n#TZ/UTC\n#CLIENT/Q2 Pod\n"

int main(void) {
    int sent = -1;
    dump = fopen(ROOT "/requests", "w");
    setvbuf(dump, 0, _IONBF, 0);
    assert(!scrobble_ready(NULL) && run(&sent) == -11); /* no accounts: no row, and never an upload */
    assert(!scrobble_flag("ALBUM_ARTIST")); /* [SCROBBLE] flags: off unless 1 */
    cfg[5] = "0";
    assert(!scrobble_flag("ALBUM_ARTIST"));
    cfg[5] = "1";
    assert(scrobble_flag("ALBUM_ARTIST") && !scrobble_flag("AUTO") && !scrobble_ready(NULL)); /* not an account */
    cfg[6] = "1";
    assert(scrobble_flag("AUTO"));
    cfg[0] = "tok";
    assert(scrobble_ready(NULL) == 1);
    cfg[1] = "u", cfg[2] = "p&w", cfg[3] = "key";
    assert(scrobble_ready(NULL) == 1); /* Last.fm needs all four */
    cfg[4] = "sec";
    assert(scrobble_ready(NULL) == 3);
    assert(run(&sent) == 1 && !sent && !requests); /* no log: nothing to upload */

    write_log(120);
    append_at = 0;
    assert(run(&sent) == 1 && sent == 120 && requests == 7); /* 50, 50, 20 to each, one session */
    assert(!strcmp(slurp(LOG), HEADER "New\tB\tListen\t\t100\tL\t1700009999\t\n"));
    char *s = slurp(LOG ".sent");
    assert(lines(s) == 122 && !strstr(s, "#") && strstr(s, "junk\n"));

    write_log(60); /* ListenBrainz fails the second batch: the first leaves, the rest stays */
    append_at = -1, fail_at = 10;
    assert(run(&sent) == -1 && sent == 50);
    s = slurp(LOG);
    assert(!strncmp(s, HEADER "Art \"50\"", sizeof HEADER + 7) && lines(s) == 3 + 10 + 3);
    assert(lines(slurp(LOG ".sent")) == 172);

    char before[1 << 16];
    strcpy(before, slurp(LOG)); /* no session key: nothing changes */
    fail_at = -1, no_key = 1;
    assert(run(&sent) == -1 && !sent && !strcmp(slurp(LOG), before) && lines(slurp(LOG ".sent")) == 172);
    cfg[3] = 0, no_key = 0; /* An old card CA file is ignored: firmware supplies trust. */
    fclose(fopen(ROOT "/mnt/mmc/.scrobble.pem", "w"));
    assert(run(&sent) == 1 && sent == 10 && !strcmp(slurp(LOG), HEADER));
    /* A log rewrite that fails (a full card) keeps the listens to resend, and .sent gains none. */
    assert(!mkdir(LOG ".tmp", 0755));
    write_log(1); strcpy(before, slurp(LOG));
    assert(run(&sent) == -1 && sent == 1 && !strcmp(slurp(LOG), before) && lines(slurp(LOG ".sent")) == 184);
    rmdir(LOG ".tmp");
    /* A full archive must never discard the source listens after network success. */
    unlink(LOG ".sent"); assert(!symlink("/dev/full", LOG ".sent"));
    assert(run(&sent) == -1 && sent == 1 && !strcmp(slurp(LOG), before));
    unlink(LOG ".sent");
    /* A time that isn't 1-10 digits (a damaged line) is skipped with the junk, never sent raw into the JSON. */
    FILE *f = fopen(LOG, "wb");
    fputs(HEADER "Art \"2\" \\ &=+%\xc3\xa9\tAlb/um\tTitle 2\t2\t202\tL\t1700000002x\t\n"
                 "Art \"1\" \\ &=+%\xc3\xa9\tAlb/um\tTitle 1\t1\t201\tL\t1700000001\t\n", f);
    fclose(f);
    assert(run(&sent) == 1 && sent == 1 && !strcmp(slurp(LOG), HEADER));
    /* A full card on real stdio (a file size limit just past the log): fclose reports the write that
     * stopped short, and the log is cut back to what it was, or is gone when the listen started it. */
    struct rlimit was, full;
    assert(!getrlimit(RLIMIT_FSIZE, &was));
    full = was, full.rlim_cur = sizeof HEADER + 9;
    signal(SIGXFSZ, SIG_IGN);
    const char *listen = "Full\tB\tCard\t\t100\tL\t1700009999\t\n";
    assert(!setrlimit(RLIMIT_FSIZE, &full) && !scrobble_append(listen, (unsigned)strlen(listen)) && !strcmp(slurp(LOG), HEADER));
    unlink(LOG);
    assert(!scrobble_append(listen, (unsigned)strlen(listen)) && access(LOG, 0));
    assert(!setrlimit(RLIMIT_FSIZE, &was) && scrobble_append(listen, (unsigned)strlen(listen)) && !strcmp(slurp(LOG), HEADER "Full\tB\tCard\t\t100\tL\t1700009999\t\n"));
    fclose(dump);
    return 0;
}
