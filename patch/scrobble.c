/* Scrobble upload (docs/internals.md#scrobbling): the card's scrobble log goes to ListenBrainz
 * and Last.fm, with the accounts in scrobble.ini, on one pthread through demo's libcurl.
 * A batch leaves the log only once every configured service took it. */
#include "card_paths.h"
#include "peq.h"
#include "card_sync.h"
#ifndef PEQ_HOST
#include "stock.h"
#endif

/* supplied by the firmware, no card setup; netupdate.c and onlinematch.c verify by it too
 * (tls_easy): ISRG, GTS Root R4, DigiCert G2 and github.com's roots */
#define CA_FILE PEQ_ROOT "/etc/scrobble-ca.pem"
#define BATCH 50 /* Last.fm's limit; ListenBrainz takes 100 */
/* Rockbox's lastfm_scrobbler on this card: tags from its 2168-byte id3 buffer, a title from the
 * file name, the numbers */
#define LINE_BYTES 2560
#define BODY_MAX (384 << 10) /* 50 lines of LINE_BYTES, URL-encoded, and the names */
#define LOG_HEAD (1 << 20)   /* a window of the log: its whole lines; the rest waits for the next */
#define LB_URL "https://api.listenbrainz.org/1/submit-listens"
#define FM_URL "https://ws.audioscrobbler.com/2.0/"

enum { LB_TOKEN, FM_USER, FM_PASS, FM_KEY, FM_SECRET, FM_SK, CONFIG_N };
typedef struct {
    char *p;
    unsigned n, cap; /* n == cap: overflowed */
} buf_t;
typedef struct {
    char s[1024];
    unsigned n;
    void *curl; /* post's handle, kept for the next request on its connection */
} reply_t;
typedef struct {
    char *artist, *album, *title, *length, *time;
} entry_t;
typedef struct {
    char name[16];
    const char *value;
} param_t;

static struct {
    unsigned lock[16]; /* a zeroed pthread mutex, 24 bytes on MIPS glibc */
    unsigned long thread;
    volatile int running, done, ok, sent;
    char cfg[CONFIG_N][256];
    /* A secrets app (secrets.c) for this upload, by its id and name, or a SECRETS=1 in the file:
     * marks, by section bit (1 ListenBrainz, 2 Last.fm), the file's SECRETS=1; own its sections
     * with a login of the file's own; ask those the app now keeps (scrobble_ui.c offers them off
     * the card); missing: a marked section left without its logins, so nothing went, 2 when the
     * app didn't answer; refused: Last.fm turned the password down, so Upload Scrobbles opens Link
     * Last.fm */
    char app[16], name[32];
    int marks, own, ask, missing, refused;
} up __attribute__((section(".scratch")));

static const char header[] = "#AUDIOSCROBBLER/1.1\n#TZ/UTC\n#CLIENT/Q2 Pod\n";

static const char *const keys[] = { "TOKEN",   "USER",       "PASSWORD",
                                    "API_KEY", "API_SECRET", "SESSION_KEY" };
#define SECTION(i) ((i) ? "LASTFM" : "LISTENBRAINZ")
#define BIT(i) ((i) ? 2 : 1) /* a key's section, as up.marks' bits */
#define BLANK(c) ((unsigned char)(c) <= ' ')
/* the logins a secrets app keeps and Remove takes off the card; Last.fm's API pair names the API
 * application, not the account, and stays in the file (Link Last.fm reads it there, else takes Q2
 * Pod's) */
#define KEPT(i) ((i) == LB_TOKEN || (i) == FM_PASS || (i) == FM_SK)

/* Q2 Pod's own Last.fm API pair, for a card whose file has none: tools/build.py's lastfm_app.h,
 * made only from a file kept out of the repo, key and secret each XORed with the pad (row 0). That
 * keeps them out of a string search, no more: anything shipped can be read (docs/internals.md).
 * Without the header, as in every other build, the pair is empty. */
#if __has_include("lastfm_app.h")
#include "lastfm_app.h"
#else
static unsigned char fm_app[3][32];
#endif

static int fm_ready(char c[][256]) {
    return c[FM_KEY][0] && c[FM_SECRET][0] && (c[FM_SK][0] || (c[FM_USER][0] && c[FM_PASS][0]));
}

/* Bit 0 ListenBrainz, bit 1 Last.fm: its API pair with a session key (SESSION_KEY, which
 * Link Last.fm saves) or with the user and password that fetch one
 * at each upload. toolsReadConfig leaves the value alone for a missing file. A section the file
 * doesn't complete counts with SECRETS=1 too, its logins in a secrets app (*marks). *own: the file
 * has its own API pair; a file with neither half takes Q2 Pod's, which signs only a session key: a
 * password without a pair of the file's own was no Last.fm before it, and stays none. */
static int read_config(char c[][256], int *marks, int *own) {
    const card_files *ini = card_ini();
    for (int i = 0; i < CONFIG_N; i++) {
        c[i][0] = 0;
        toolsReadConfig(ini->file, i ? "LASTFM" : "LISTENBRAINZ", keys[i], c[i], "");
    }
    *own = c[FM_KEY][0] && c[FM_SECRET][0];
    if (!c[FM_KEY][0] && !c[FM_SECRET][0]) {
        for (int i = 0; i < 32; i++)
            c[FM_KEY][i] = (char)(fm_app[1][i] ^ fm_app[0][i]),
            c[FM_SECRET][i] = (char)(fm_app[2][i] ^ fm_app[0][i]);
        c[FM_KEY][32] = c[FM_SECRET][32] = 0;
    }
    int on = (c[LB_TOKEN][0] != 0) | (fm_ready(c) && (*own || c[FM_SK][0])) << 1;
    *marks = 0;
    for (int bit = 1; bit < 4; bit <<= 1) {
        char v[256] = "";
        if (!(on & bit)) toolsReadConfig(ini->file, SECTION(bit >> 1), "SECRETS", v, "");
        if (!strcmp(v, "1")) *marks |= bit;
    }
    return on | *marks;
}

/* *linkable: 1 the file has Last.fm's API pair, 2 only Q2 Pod's own. Link Last.fm in Network
 * Services shows with either; the Library's Upload Scrobbles, before an upload is possible, only
 * with the file's (a press opens Link Last.fm). */
int scrobble_ready(int *linkable) {
    char c[CONFIG_N][256];
    int marks, own, ready = read_config(c, &marks, &own);
    if (linkable) *linkable = own ? 1 : c[FM_KEY][0] && c[FM_SECRET][0] ? 2 : 0;
    return ready;
}

/* Link Last.fm's API pair: the file's, else Q2 Pod's own; empty without either. */
void scrobble_pair(char *key, char *secret) {
    char c[CONFIG_N][256];
    int marks, own;
    read_config(c, &marks, &own);
    memcpy(key, c[FM_KEY], 256), memcpy(secret, c[FM_SECRET], 256);
}

/* [SCROBBLE] key's number, 0 when missing. PERCENT: the share of a song heard that logs a listen
 * (resume.c's resume_poll). */
int scrobble_value(const char *key) {
    char v[256] = "";
    toolsReadConfig(card_ini()->file, "SCROBBLE", key, v, "");
    return atoi(v);
}

/* [SCROBBLE] key=1, off unless 1. ALBUM_ARTIST: listens log the album artist in place of the
 * artist, for tags whose artist carries "feat." guests. AUTO: uploads start by themselves
 * (scrobble_ui.c's scrobble_auto). */
int scrobble_flag(const char *key) { return scrobble_value(key) == 1; }

/* [SCROBBLE] AUTO: Network Services → Automatic Uploads (netservice.c), and 0 when automatic
 * uploads failed too often (scrobble_ui.c); 1 once written. */
int scrobble_auto_set(int on) {
    const card_files *ini = card_ini();
    data_parent(ini);
    return !toolsWriteConfig(ini->file, "SCROBBLE", "AUTO", on ? "1" : "0");
}

/* Under up.lock, after close (which can still flush buffered bytes). Leave an existing empty
 * root log in place: it selects the desktop uploader's queue. */
static void undo_append(const char *path, long at, int discard_empty) {
    if (at < 0) return; /* no length, so no write was attempted */
    if (!at && discard_empty) {
        unlink(path);
        return;
    }
    void *f = fopen(path, "r+b");
    if (!f) return;
    if (!ftruncate(fileno(f), at)) fsync(fileno(f));
    fclose(f);
}

/* The UI thread's listen and the upload's rewrite hold the same lock. A log whose last line has no
 * end (a power cut's, or one saved so on a computer) gets it first, so the listen is a line of its
 * own. Return 0 when the card can't take the whole line. */
int scrobble_append(const char *line, unsigned n) {
    pthread_mutex_lock(up.lock);
    const card_files *paths = card_log();
    int missing = card_absent(paths->file);
    if (missing) data_parent(paths);
    void *f = fopen(paths->file, "a+b");
    long at = f && !fseek(f, 0, 2) ? ftell(f) : -1;
    char last; /* one that can't be read is taken as a line's end */
    int torn = at > 0 && !fseek(f, -1, 2) && fread(&last, 1, 1, f) == 1 && last != '\n';
    if (at > 0) fseek(f, 0, 2); /* C wants one between a read and a write */
    /* Only the open log's length tells us it is empty. A failed lookup can precede a good open. */
    int ok = at >= 0 && (at > 0 || fwrite(header, sizeof header - 1, 1, f) == 1) &&
             (!torn || fwrite("\n", 1, 1, f) == 1) && fwrite(line, n, 1, f) == 1;
    if (f && fclose(f)) ok = 0;
    if (!ok) undo_append(paths->file, at, missing || card_in_data(paths));
    pthread_mutex_unlock(up.lock);
    return ok;
}

/* path's bytes in a calloc'd buffer of *size + 1 (NUL-terminated), or 0 and *size 0 when it can't
 * be opened or read or holds over max bytes. Shared with navigation.c. */
void *read_all(const char *path, unsigned max, unsigned *size) {
    void *f = fopen(path, "rb");
    char *p = 0;
    long n = f && !fseek(f, 0, 2) ? ftell(f) : -1;
    if (n >= 0 && (unsigned long)n <= max && !fseek(f, 0, 0) && (p = calloc(1, (unsigned)n + 1)) &&
        fread(p, 1, (unsigned)n, f) != (unsigned)n) {
        free(p);
        p = 0;
    }
    if (f) fclose(f);
    *size = p ? (unsigned)n : 0;
    return p;
}

/* path's first bytes, at most max, as read_all's (a file longer than max is no failure). */
static char *read_head(const char *path, unsigned max, unsigned *size) {
    void *f = fopen(path, "rb");
    long n = f && !fseek(f, 0, 2) ? ftell(f) : -1;
    unsigned want = (unsigned long)n > max ? max : (unsigned)n;
    char *p = n >= 0 && !fseek(f, 0, 0) ? calloc(1, want + 1) : 0;
    *size = p ? (unsigned)fread(p, 1, want, f) : 0;
    if (f) fclose(f);
    return p;
}

/* mode 0 raw, 1 URL-encoded, 2 a JSON string's contents (control bytes become spaces). */
static void put(buf_t *b, const char *s, int mode) {
    static const char hex[] = "0123456789ABCDEF";
    for (; s && *s; s++) {
        unsigned char c = (unsigned char)*s;
        char e[3] = { (char)c };
        unsigned k = 1;
        if (mode == 1 && !((c | 32) >= 'a' && (c | 32) <= 'z') && !(c >= '0' && c <= '9') &&
            c != '-' && c != '_' && c != '.' && c != '~')
            e[0] = '%', e[1] = hex[c >> 4], e[2] = hex[c & 15], k = 3;
        else if (mode == 2 && (c == '"' || c == '\\'))
            e[0] = '\\', e[1] = (char)c, k = 2;
        else if (mode == 2 && c < 32)
            e[0] = ' ';
        if (b->n + k >= b->cap) {
            b->n = b->cap;
            return;
        }
        for (unsigned i = 0; i < k; i++) b->p[b->n++] = e[i];
        b->p[b->n] = 0;
    }
}

/* A line's time: 1 to 10 digits (a 32-bit time_t's), from October 2002 on. The field goes raw into
 * the ListenBrainz JSON and Last.fm's form, so a damaged one (a byte of junk after the digits,
 * which atoi alone passed) would spoil the whole batch, and ListenBrainz refuses a whole batch for
 * one listen before LB_OLDEST (its LISTEN_MINIMUM_TS), such as one logged with the clock unset.
 * Such a line is skipped with the other junk.
 * ponytail: it refuses one over an hour ahead of its own clock too, which this Q2 can't tell. */
#define LB_OLDEST 1033430400u
static int epoch(const char *s) {
    unsigned long long v = 0;
    int n = 0;
    for (; *s; ++s, ++n) {
        if (*s < '0' || *s > '9' || n == 10) return 0;
        v = v * 10 + (unsigned)(*s - '0');
    }
    return v >= LB_OLDEST;
}

/* One Rockbox line: artist, album, title, track, length, rating, time, MusicBrainz ID. Only
 * listened (L) lines with an artist, a title and a time of digits (epoch) are scrobbled. The three
 * names are made UTF-8 first (utf8_mend): ListenBrainz refuses a body that isn't (400, so the batch
 * stayed and stopped every upload after it), and Last.fm's signature must cover what is sent. A tag
 * stock cut inside a character (it keeps 255 bytes) loses that character's bytes. */
static int parse(char *line, entry_t *e) {
    char *f[8] = { line };
    int n = 1;
    if (strlen(line) > LINE_BYTES) return 0; /* would overrun BODY_MAX, and block every upload */
    for (char *s = line; *s && n < 8; s++)
        if (*s == '\t') *s = 0, f[n++] = s + 1;
    e->artist = f[0], e->album = f[1], e->title = f[2], e->length = f[4], e->time = f[6];
    if (n < 7) return 0;
    utf8_mend(f[0]), utf8_mend(f[1]), utf8_mend(f[2]);
    return *f[0] && *f[2] && f[5][0] == 'L' && epoch(f[6]);
}

static unsigned got(const char *data, unsigned size, unsigned n, void *ctx) {
    reply_t *r = ctx;
    for (unsigned i = 0; i < size * n && r->n < sizeof r->s - 1; i++) r->s[r->n++] = data[i];
    r->s[r->n] = 0;
    return size * n;
}

/* A libcurl handle for url, verified against CA_FILE (the rootfs's libcurl checks no certificate's
 * dates, docs/internals.md#2038), with no signals (off the UI thread) and these timeouts in
 * seconds; timeout_s 0 sets none. 0 when curl can't make one. */
void *tls_easy(const char *url, long connect_s, long timeout_s) {
    void *c = curl_easy_init();
    if (!c) return 0;
    curl_easy_setopt(c, 10002, url);                   /* CURLOPT_URL */
    curl_easy_setopt(c, 99, 1L);                       /* NOSIGNAL */
    curl_easy_setopt(c, 78, connect_s);                /* CONNECTTIMEOUT */
    if (timeout_s) curl_easy_setopt(c, 13, timeout_s); /* TIMEOUT */
    curl_easy_setopt(c, 10065, CA_FILE);               /* CAINFO */
    curl_easy_setopt(c, 64, 1L);                       /* SSL_VERIFYPEER */
    curl_easy_setopt(c, 81, 2L);                       /* SSL_VERIFYHOST */
    return c;
}

/* POST body; the HTTP status, 0 when no reply. Credentials are sent only over verified TLS;
 * the firmware's CA bundle supplies roots missing from the stock image. The handle is r's, made
 * here if it has none, and stays there for the caller to clean up. */
static long post(const char *url, const char *body, const char *auth, reply_t *r) {
    void *c = r->curl ? r->curl : tls_easy(url, 15, 60), *h = 0;
    long code = 0;
    if (!(r->curl = c)) return 0;
    if (auth) h = curl_slist_append(curl_slist_append(0, auth), "Content-Type: application/json");
    r->n = 0;
    r->s[0] = 0;
    curl_easy_setopt(c, 10002, url);  /* URL */
    curl_easy_setopt(c, 10015, body); /* POSTFIELDS */
    curl_easy_setopt(c, 10023, h);    /* HTTPHEADER, 0 for none: never the last host's token */
    curl_easy_setopt(c, 20011, got);  /* WRITEFUNCTION */
    curl_easy_setopt(c, 10001, r);    /* WRITEDATA */
    if (!curl_easy_perform(c)) curl_easy_getinfo(c, 0x200002, &code); /* RESPONSE_CODE */
    curl_slist_free_all(h);
    return code;
}

static int listenbrainz(const entry_t *e, int n, buf_t *b, reply_t *r) {
    char auth[300];
    b->n = 0;
    put(b, "{\"listen_type\":\"import\",\"payload\":[", 0);
    for (int i = 0; i < n; i++) {
        put(b, i ? ",{\"listened_at\":" : "{\"listened_at\":", 0);
        put(b, e[i].time, 0);
        put(b, ",\"track_metadata\":{\"artist_name\":\"", 0);
        put(b, e[i].artist, 2);
        put(b, "\",\"track_name\":\"", 0);
        put(b, e[i].title, 2);
        if (*e[i].album) {
            put(b, "\",\"release_name\":\"", 0);
            put(b, e[i].album, 2);
        }
        put(b, "\",\"additional_info\":{\"submission_client\":\"Q2 Pod\"}}}", 0);
    }
    put(b, "]}", 0);
    tk_snprintf(auth, sizeof auth, "Authorization: Token %s", up.cfg[LB_TOKEN]);
    return b->n < b->cap && post(LB_URL, b->p, auth, r) == 200;
}

static void add(param_t *p, int *n, const char *name, int i, const char *value) {
    if (!value || !*value) return;
    tk_snprintf(p[*n].name, sizeof p->name, i < 0 ? "%s" : "%s[%d]", name, i);
    p[(*n)++].value = value;
}

static int by_name(const void *a, const void *b) {
    return strcmp(((const param_t *)a)->name, ((const param_t *)b)->name);
}

/* A signed Last.fm call: api_sig is the MD5 of the sorted names and values, then the secret. */
static long signed_post(param_t *p, int n, buf_t *b, reply_t *r, const char *key,
                        const char *secret) {
    unsigned ctx[32];
    unsigned char d[16];
    char sig[33];
    add(p, &n, "api_key", -1, key);
    qsort(p, (unsigned)n, sizeof *p, by_name);
    MD5_Init(ctx);
    b->n = 0;
    for (int i = 0; i < n; i++) {
        MD5_Update(ctx, p[i].name, strlen(p[i].name));
        MD5_Update(ctx, p[i].value, strlen(p[i].value));
        put(b, p[i].name, 1);
        put(b, "=", 0);
        put(b, p[i].value, 1);
        put(b, "&", 0);
    }
    MD5_Update(ctx, secret, strlen(secret));
    MD5_Final(d, ctx);
    for (int i = 0; i < 16; i++) tk_snprintf(sig + 2 * i, 3, "%02x", d[i]);
    put(b, "api_sig=", 0);
    put(b, sig, 0);
    put(b, "&format=json", 0);
    return b->n < b->cap ? post(FM_URL, b->p, 0, r) : 0;
}

static int lastfm(param_t *p, int n, buf_t *b, reply_t *r) {
    /* A refusal is {"message":...,"error":9}. Only the key counts: track.scrobble's reply echoes
     * each listen's names, and a name is JSON-escaped (a quote is \"), so none reads as "error":.
     * ponytail: rests on Last.fm's compact JSON (no space before the colon); parse the reply if
     * that changes. */
    return signed_post(p, n, b, r, up.cfg[FM_KEY], up.cfg[FM_SECRET]) == 200 &&
           !strstr(r->s, "\"error\":");
}

/* The link worker uses its own credentials while an upload can be running. Last.fm sends the
 * reason for a refused token in the response body, including on HTTP 403. */
int scrobble_auth(const char *key, const char *secret, const char *token, char *json,
                  unsigned cap) {
    char body[1024];
    buf_t b = { body, 0, sizeof body };
    reply_t r = { 0 };
    param_t p[3];
    int n = 0;
    add(p, &n, "method", -1, *token ? "auth.getSession" : "auth.getToken");
    add(p, &n, "token", -1, token);
    long status = signed_post(p, n, &b, &r, key, secret);
    if (r.curl) curl_easy_cleanup(r.curl);
    tk_snprintf(json, cap, "%s", r.s);
    return status == 200;
}

/* auth.getMobileSession: the session key for the batches, once per upload, when the file has
 * none: the one call that carries the password. Any refusal but Last.fm's passing ones (8 try
 * again, 11 offline, 16 unavailable, 29 rate limit) is refused: a wrong password, or none taken
 * (the call is off Last.fm's 1 December 2026 list of methods free without Pro). */
static int session(char *sk, buf_t *b, reply_t *r) {
    param_t p[5];
    int n = 0;
    add(p, &n, "method", -1, "auth.getMobileSession");
    add(p, &n, "username", -1, up.cfg[FM_USER]);
    add(p, &n, "password", -1, up.cfg[FM_PASS]);
    r->s[0] = 0; /* post returns without clearing it when it gets no handle */
    const char *k = lastfm(p, n, b, r) ? strstr(r->s, "\"key\":\"") : 0;
    const char *e = k ? 0 : strstr(r->s, "\"error\":");
    int code = e ? atoi(e + 8) : 0;
    up.refused = code && code != 8 && code != 11 && code != 16 && code != 29;
    unsigned i = 0;
    for (; k && k[7 + i] && k[7 + i] != '"' && i < 63; i++) sk[i] = k[7 + i];
    sk[i] = 0;
    return i > 0;
}

static int scrobble_lastfm(const entry_t *e, int n, const char *sk, buf_t *b, reply_t *r) {
    param_t p[4 + 5 * BATCH];
    int m = 0;
    add(p, &m, "method", -1, "track.scrobble");
    add(p, &m, "sk", -1, sk);
    for (int i = 0; i < n; i++) {
        add(p, &m, "artist", i, e[i].artist);
        add(p, &m, "track", i, e[i].title);
        add(p, &m, "album", i, e[i].album);
        add(p, &m, "timestamp", i, e[i].time);
        if (atoi(e[i].length) > 0) add(p, &m, "duration", i, e[i].length);
    }
    return lastfm(p, m, b, r);
}

/* An upload may be waiting for a server when USB storage takes the card. Never retire its
 * prefix from the next card, even when the two logs have the same name. */
static volatile int away __attribute__((section(".scratch")));
static const card_files *upload_log __attribute__((section(".scratch")));
void scrobble_card_away(void) {
    pthread_mutex_lock(up.lock);
    away = 1;
    pthread_mutex_unlock(up.lock);
}

/* Moves the first done bytes' scrobbles to .sent and keeps the rest under the header. The log is
 * only appended to meanwhile, so those bytes are the ones uploaded. The new log is written first,
 * so a full card fails before .sent gains anything; .sent is synced before the rename drops them.
 * Copied through a small buffer, so a long backlog holds no memory. */
static int retire(unsigned done) {
    pthread_mutex_lock(up.lock);
    const card_files *paths = upload_log ? upload_log : card_log();
    char chunk[4096];
    void *in = away || paths != card_log() ? 0 : fopen(paths->file, "rb");
    long size = in && !fseek(in, 0, 2) ? ftell(in) : -1;
    void *f = size >= (long)done && !fseek(in, (long)done, 0) ? fopen(paths->tmp, "wb") : 0;
    int ok = f != 0;
    if (f) {
        /* Count under the lock, including listens appended while the server replied.
         * Even a clean EOF must account for all of them before .sent gains anything.
         * A retry can send an accepted batch again, as on any failed log rewrite. */
        unsigned long left = (unsigned long)size - done;
        ok = fwrite(header, sizeof header - 1, 1, f) == 1;
        for (unsigned k; ok && (k = (unsigned)fread(chunk, 1, sizeof chunk, in));) {
            ok = k <= left && fwrite(chunk, k, 1, f) == 1;
            if (ok) left -= k;
        }
        if (left || ferror(in) || fflush(f) || fsync(fileno(f))) ok = 0;
        if (fclose(f)) ok = 0;
    }
    int missing = ok && card_absent(paths->backup);
    void *sent = ok && !fseek(in, 0, 0) ? fopen(paths->backup, "ab") : 0;
    long at = sent && !fseek(sent, 0, 2) ? ftell(sent) : -1;
    ok = at >= 0;
    int start = 1, skip = 0; /* a line may end in a later piece: a comment's rest is dropped too */
    for (unsigned left = done, k; ok && left; left -= k) {
        k = (unsigned)fread(chunk, 1, left < sizeof chunk ? left : sizeof chunk, in);
        ok = k > 0;
        for (unsigned i = 0, j; ok && i < k; i = j) {
            if (start) skip = chunk[i] == '#';
            for (j = i; j < k && chunk[j++] != '\n';) {}
            start = chunk[j - 1] == '\n';
            if (!skip) ok = fwrite(chunk + i, j - i, 1, sent) == 1;
        }
    }
    if (in) fclose(in);
    if (sent) {
        if (fflush(sent) || fsync(fileno(sent))) ok = 0;
        if (fclose(sent)) ok = 0;
    }
    if (ok) ok = !rename(paths->tmp, paths->file);
    if (ok)
        sync_file(paths->file); /* already submitted and committed, never resend on a late error */
    else {
        /* Until the rename the same listens are pending. A later chunk can fail in mid-line. */
        undo_append(paths->backup, at, missing);
        if (f) unlink(paths->tmp); /* a full card gets its room back */
    }
    pthread_mutex_unlock(up.lock);
    return ok;
}

/* The secrets app's copy: KEY=value lines (keys[]' names, which no two sections share) of the
 * KEPT logins and Last.fm's USER of the sections in bits, Last.fm's PASSWORD only until a session
 * key replaces it; the same logins, the same bytes. */
static unsigned copy_write(char *o, unsigned cap, int bits) {
    unsigned n = 0;
    for (int i = 0; i < CONFIG_N; i++)
        if ((KEPT(i) || i == FM_USER) && bits & BIT(i) && up.cfg[i][0] &&
            (i != FM_PASS || !up.cfg[FM_SK][0]) && n < cap)
            n += (unsigned)tk_snprintf(o + n, cap - n, "%s=%s\n", keys[i], up.cfg[i]);
    return n < cap ? n : 0;
}

/* Before the batches: the copy fills a marked section's KEPT logins the file lacks, the file's own
 * winning (a SESSION_KEY Link Last.fm saved, a PASSWORD typed again, which then signs in as without
 * the app); another Last.fm USER in the file takes none of the old account's session or password.
 * -1, nothing sent and the log kept, when a marked section is still without its logins. */
static int secrets_load(void) {
    char copy[SECRETS_MAX], b[CONFIG_N][256] = { { 0 } };
    up.own = 0;
    for (int i = 0; i < CONFIG_N; i++)
        if (KEPT(i) && up.cfg[i][0]) up.own |= BIT(i);
    int got = up.marks && up.app[0] ? secrets_get(up.app, copy, sizeof copy) : 0;
    if (got > 0)
        for (char *line = copy, *next; *line; line = next) {
            for (next = line; *next && *next != '\n'; ++next) {}
            if (*next) *next++ = 0;
            for (int i = 0; i < CONFIG_N; i++) {
                unsigned k = (unsigned)strlen(keys[i]);
                if (!strncmp(line, keys[i], k) && line[k] == '=')
                    tk_snprintf(b[i], 256, "%s", line + k + 1);
            }
        }
    if (b[FM_USER][0] && up.cfg[FM_USER][0] && strcmp(b[FM_USER], up.cfg[FM_USER]))
        b[FM_PASS][0] = b[FM_SK][0] = 0;
    if (up.cfg[FM_PASS][0]) b[FM_SK][0] = 0;
    for (int i = 0; i < CONFIG_N; i++)
        if (KEPT(i) && up.marks & BIT(i) && !up.cfg[i][0]) memcpy(up.cfg[i], b[i], 256);
    memset(copy, 0, sizeof copy), memset(b, 0, sizeof b);
    int unfilled = (up.marks & 1 && !up.cfg[LB_TOKEN][0]) || (up.marks & 2 && !fm_ready(up.cfg));
    up.missing = unfilled ? 1 + (got < 0) : 0; /* 2: no answer, so the copy may well be there */
    return up.missing ? -1 : 0;
}

/* After an upload that sent something: the working logins (a sign-in's session key in the
 * password's place) put in the app when its copy differs, and read back; ask is then the sections
 * whose lines the file still holds. ponytail: a section gone from the file leaves the copy at the
 * next put, but with none left the copy stays until the app's own Remove. */
static void secrets_save(const char *got) {
    char now[SECRETS_MAX], was[SECRETS_MAX];
    if (got[0]) tk_snprintf(up.cfg[FM_SK], 256, "%s", got);
    int bits = (up.cfg[LB_TOKEN][0] ? 1 : 0) | (fm_ready(up.cfg) ? 2 : 0);
    unsigned n = copy_write(now, sizeof now, bits);
    int have = n ? secrets_get(up.app, was, sizeof was) : -1;
    if (have >= 0 && (have && !strcmp(was, now) ? 1 : secrets_put(up.app, now, n)))
        up.ask = up.own & bits;
    memset(now, 0, sizeof now), memset(was, 0, sizeof was);
}

/* The section bit (BIT) a trimmed header line p[s..e) names, in any case; 0 another section. */
static int strip_section(const char *p, unsigned s, unsigned e) {
    ++s, --e; /* the brackets */
    while (s < e && BLANK(p[s])) ++s;
    while (e > s && BLANK(p[e - 1])) --e;
    return e - s == 6 && !strncasecmp(p + s, "LASTFM", 6)           ? 2
           : e - s == 12 && !strncasecmp(p + s, "LISTENBRAINZ", 12) ? 1
                                                                    : 0;
}
/* Whether the trimmed line p[s..e), in section in, goes: a login of a section in up.ask, or that
 * section's SECRETS line, written anew under its header. */
static int strip_drops(const char *p, unsigned s, unsigned e, int in) {
    unsigned k = s;
    while (k < e && p[k] != '=') ++k;
    while (k > s && BLANK(p[k - 1])) --k;
    for (int i = 0; in & up.ask && i <= CONFIG_N; i++) { /* CONFIG_N: SECRETS */
        const char *key = i < CONFIG_N ? keys[i] : "SECRETS";
        if ((i == CONFIG_N || (in == BIT(i) && KEPT(i))) && k - s == strlen(key) &&
            !strncasecmp(p + s, key, k - s))
            return 1;
    }
    return 0;
}
/* path read back as stock reads it: none of up.ask's logins left, each of its sections marked. */
static int strip_checked(const char *path) {
    for (int i = 0; i < CONFIG_N; i++) {
        char v[256] = "";
        toolsReadConfig(path, SECTION(i), keys[i], v, "");
        if (BIT(i) & up.ask && KEPT(i) && v[0]) return 0;
    }
    for (int bit = 1; bit < 4; bit <<= 1) {
        if (!(bit & up.ask)) continue;
        char v[256] = "";
        toolsReadConfig(path, SECTION(bit >> 1), "SECRETS", v, "");
        if (strcmp(v, "1")) return 0;
    }
    return 1;
}
/* Remove (scrobble_ui.c): scrobble.ini again without the login lines of the sections in up.ask,
 * one SECRETS=1 under each of their headers, every other line as it was. Lines are
 * matched as stock's toolsReadConfig reads them (trimmed, any case), and the new file is read back
 * with it before it is renamed over the old one: 1 only when none of those logins is left. Written
 * beside it and synced, so a power cut leaves the old file or the new one; 0 on any failure, with
 * the old file, or the new one if only its last sync failed. ponytail: the old bytes can stay in
 * the card's free space. */
int scrobble_strip(void) {
    if (!up.ask) return 0; /* an automatic upload started under the prompt */
    unsigned size;
    const card_files *ini = card_ini();
    char *p = read_all(ini->file, 64 << 10, &size);
    void *f = p ? fopen(ini->tmp, "wb") : 0;
    int ok = f != 0, in = 0; /* the section's bit, 0 another */
    for (unsigned at = 0, end; ok && at < size; at = end) {
        for (end = at; end < size && p[end++] != '\n';) {}
        unsigned s = at, e = end;
        while (s < e && BLANK(p[s])) ++s;
        while (e > s && BLANK(p[e - 1])) --e;
        if (e > s && p[s] == '[' && p[e - 1] == ']') {
            in = strip_section(p, s, e);
            ok = fwrite(p + at, end - at, 1, f) == 1 &&
                 (p[end - 1] == '\n' || fwrite("\n", 1, 1, f));
            if (ok && in & up.ask) ok = fwrite("SECRETS=1\n", 10, 1, f) == 1;
        } else if (!strip_drops(p, s, e, in))
            ok = fwrite(p + at, end - at, 1, f) == 1;
    }
    if (f) {
        if (fflush(f) || fsync(fileno(f))) ok = 0;
        if (fclose(f)) ok = 0;
    }
    if (ok) ok = strip_checked(ini->tmp) && !rename(ini->tmp, ini->file);
    if (ok) ok = sync_file(ini->file);
    if (f && !ok) unlink(ini->tmp);
    if (p) memset(p, 0, size), free(p);
    if (ok) up.ask = 0;
    return ok;
}

int scrobble_ask(const char **name) {
    *name = up.name;
    return up.ask;
}
int scrobble_missing(void) { return up.missing; }

static void *worker(void *unused) {
    reply_t r;
    r.curl = 0;
    entry_t e[BATCH];
    char got[64] = "";
    int loaded = up.app[0] || up.marks ? secrets_load() : 0; /* -1: a marked section unfilled */
    const char *sk = up.cfg[FM_SK][0] ? up.cfg[FM_SK] : got; /* the file's key, else session()'s */
    unsigned size;
    int lb = !!up.cfg[LB_TOKEN][0], fm = !!up.cfg[FM_KEY][0], sent = 0;
    buf_t b = { calloc(1, BODY_MAX), 0, BODY_MAX };
    int ok = b.p && loaded >= 0;
    /* A window at a time, each retired before the next is read, until one comes back short. A full
     * window always retires something (whole lines, or the junk), so the passes end. ponytail: each
     * pass rewrites the rest of the log under the lock, so card writes grow with the square of the
     * backlog (a 3 MB log writes about 3 MB extra, 10 MB about 45 MB); carrying an offset across
     * windows and rewriting once would remove it. */
    for (int more = 1; ok && more;) {
        unsigned done = 0;
        pthread_mutex_lock(up.lock);
        size = 0;
        char *log = away ? 0 : read_head(upload_log->file, LOG_HEAD, &size);
        if (away) ok = 0;
        pthread_mutex_unlock(up.lock);
        for (unsigned at = 0; ok && log;) {
            int n = 0;
            while (n < BATCH && at < size) { /* complete lines only */
                unsigned j = at;
                while (j < size && log[j] != '\n') j++;
                if (j == size) break;
                log[j] = 0;
                if (log[at] != '#' && parse(log + at, &e[n])) n++;
                at = j + 1;
            }
            /* a cut line waits; in a full window, one longer than any real line is junk */
            if (!n) {
                done = size == LOG_HEAD && size - at > LINE_BYTES ? size : at;
                break;
            }
            ok = (!fm || *sk || session(got, &b, &r)) && (!lb || listenbrainz(e, n, &b, &r)) &&
                 (!fm || scrobble_lastfm(e, n, sk, &b, &r));
            if (ok) done = at, sent += n;
        }
        free(log);
        more = size == LOG_HEAD && done;
        if (done && !retire(done)) ok = 0;
    }
    if (r.curl) curl_easy_cleanup(r.curl);
    free(b.p);
    if (up.app[0] && ok && sent) secrets_save(got);
    up.sent = sent;
    up.ok = ok;
    up.done = 1;
    return 0;
}

/* 1 started, 0 already running, -1 no thread, -2 awaiting Last.fm approval. */
int scrobble_start(void) {
    if (up.running) return 0;
    int marks, own, on = read_config(up.cfg, &marks, &own);
    /* The file's API pair awaiting approval keeps the backlog for both services; Q2 Pod's own
     * alone, with no Last.fm login, is no Last.fm at all. */
    if (!(on & 2) && own) return -2;
    if (!on) return -1;
    if (!(on & 2)) up.cfg[FM_KEY][0] = 0; /* an incomplete Last.fm is off */
    away = 0;
    upload_log = card_log();
    up.done = 0;
    /* with no secrets app on the card and no SECRETS=1, none of secrets.c runs: the upload as ever
     */
    up.marks = marks, up.ask = up.missing = up.refused = 0;
    /* woken here, on the UI thread, which owns addon.c's table; the upload's tries wait for it */
    if (!addon_secrets(up.app, up.name, marks))
        up.app[0] = 0;
    else
        addon_wake(up.app);
    if (pthread_create(&up.thread, 0, worker, 0)) return -1;
    up.running = 1;
    return 1;
}

/* Smart Wi-Fi (smart_wifi.c smart_needed): an upload in progress, the user's or the automatic one,
 * keeps the radio on. */
int scrobble_busy(void) { return up.running; }

/* 0 while running or idle; when it ends, once, with the scrobbles sent: 1, -1 (a batch failed) or
 * -2 (Last.fm refused the password). */
int scrobble_poll(int *sent) {
    if (!up.running || !up.done) return 0;
    pthread_join(up.thread, 0);
    up.running = 0;
    *sent = up.sent;
    return up.ok ? 1 : up.refused ? -2 : -1;
}
