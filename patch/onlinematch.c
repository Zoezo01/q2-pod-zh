/* Online match (docs/internals.md#scrub-ipod): Now Playing's ⋯ lyrics match asks
 * LRCLIB alone (no Kugou or NetEase), and its cover match MusicBrainz's Cover Art Archive and
 * iTunes before stock's Kugou search. */
#include "peq.h"
#include "card_sync.h"

/* part joined into out, the odd ones percent-encoded and, with lucene, a backslash before each "
 * and \ (MusicBrainz's query syntax); 0 if it does not fit in n. */
static int url_join(char *out, unsigned n, const char *const *part, int count, int lucene) {
    static const char hex[] = "0123456789ABCDEF";
    unsigned at = 0;
    for (int i = 0; i < count; ++i)
        for (const unsigned char *s = (const unsigned char *)part[i]; *s; ++s) {
            int keep = !(i & 1) || (*s >= '0' && *s <= '9') ||
                       ((*s | 32) >= 'a' && (*s | 32) <= 'z') || *s == '-' || *s == '.' ||
                       *s == '_' || *s == '~';
            int esc = (i & 1) && lucene && (*s == '"' || *s == '\\');
            if (at + (keep ? 1 : 3) + 3 * esc >= n) return 0;
            if (esc) out[at++] = '%', out[at++] = '5', out[at++] = 'C';
            if (keep)
                out[at++] = *s;
            else
                out[at++] = '%', out[at++] = hex[*s >> 4], out[at++] = hex[*s & 15];
        }
    out[at] = 0;
    return 1;
}

/* LRCLIB's search URL for title and artist; 0 if it does not fit in n. */
int lrclib_url(char *out, unsigned n, const char *title, const char *artist) {
    const char *part[] = { "https://lrclib.net/api/search?track_name=", title,
                           "&artist_name=", artist };
    return url_join(out, n, part, 4, 0);
}

/* MusicBrainz's release search, release:"ALBUM" AND artist:"ARTIST" (no artist clause without one).
 */
int mb_url(char *out, unsigned n, const char *album, const char *artist) {
    const char *part[] = {
        "https://musicbrainz.org/ws/2/release/?fmt=json&limit=10&query=release%3A%22", album,
        *artist ? "%22%20AND%20artist%3A%22" : "%22", artist, "%22"
    };
    return url_join(out, n, part, *artist ? 5 : 3, 1);
}

/* iTunes Search's albums for "ARTIST ALBUM". */
int itunes_url(char *out, unsigned n, const char *album, const char *artist) {
    const char *part[] = { "https://itunes.apple.com/search?entity=album&limit=5&term=", artist,
                           "%20", album };
    return url_join(out, n, part, 4, 0);
}

/* An iTunes artworkUrl100 rewritten in place to its 600 px JPEG (the last "100x100"); 0 if none. */
int itunes_art(char *url) {
    char *last = 0;
    for (char *s = url; (s = strstr(s, "100x100")); ++s) last = s;
    if (last) memcpy(last, "600x600", 7);
    return last != 0;
}

/* t past its opening credit lines ("[00:01.00] Mix Engineer : Name", NetEase's style, which LRCLIB
 * keeps): each line, up to the first sung one, whose text holds " : ", and any blank line before
 * one. A tag line such as [offset:...] ends the search, so it stays; lyrics with no sung line at
 * all come back empty. */
const char *lrc_body(const char *t) {
    const char *line = t;
    while (*line) {
        const char *text = line, *end = line;
        while (*end && *end != '\n') ++end;
        while (*text == '[' && text[1] >= '0' && text[1] <= '9') { /* the line's [mm:ss.xx] times */
            const char *c = text;
            while (c < end && *c != ']') ++c;
            if (c == end) break;
            text = c + 1;
        }
        int credit = 0, blank = 1;
        for (const char *c = text; c < end; ++c) {
            if (*c != ' ' && *c != '\r') blank = 0;
            if (c[0] == ' ' && c + 2 < end && c[1] == ':' && c[2] == ' ') credit = 1;
        }
        if (!credit && !blank) return t; /* the first sung line, or a tag */
        line = *end ? end + 1 : end;
        if (credit) t = line;
    }
    return line;
}

/* A track's lyrics fetch: written, none, or why not. LRC_BUSY: LRCLIB answered, but not with
 * results (its 503 "ServerOverloaded", Retry-After: 1, which uncached searches meet at times).
 * LRC_PLAIN: written from a result's plain lyrics, as no result had synced ones (LRC_SAVED). */
enum { LRC_CANCELLED = -4, LRC_CARD, LRC_OFFLINE, LRC_BUSY, LRC_NONE, LRC_SAVED, LRC_PLAIN };

/* path with its file name's extension (or none) replaced by ext: stock's .lrc beside a song; 0 if
 * it does not fit in n. */
int lrc_path(char *out, unsigned n, const char *path, const char *ext) {
    const char *name = strrchr(path, '/'), *dot;
    name = name ? name + 1 : path;
    dot = strrchr(name, '.');
    unsigned keep = (unsigned)(dot && dot > name ? dot - path : (long)strlen(path)),
             e = strlen(ext);
    if (keep + e >= n) return 0;
    /* NOLINTNEXTLINE(bugprone-not-null-terminated-result): the ext memcpy copies its NUL */
    memcpy(out, path, keep);
    memcpy(out + keep, ext, e + 1);
    return 1;
}

/* s without accents, to out: each Latin letter of U+00C0-U+017F and U+1E00-U+1EFF (Vietnamese's
 * among them) and Vietnamese's ơ and ư as its plain letter, a stroke or ligature too (ł l, ø o, đ
 * d, æ ae, ß ss, þ th), and combining marks dropped; other text as it is. LRCLIB's search folds é
 * but not ł or ø, so "Hataałii" misses its "Hataalii" entries. Never longer than s; 0 if it does
 * not fit in n. */
int lrc_fold(char *out, unsigned n, const char *s) {
    /* A letter for each code point; '.' kept, a digit a wide[] pair (tools: Python's NFD bases). */
    /* clang-format off */
    static const char latin[] = "AAAAAA0CEEEEIIIIDNOOOOO.OUUUUY24aaaaaa1ceeeeiiiidnooooo.ouuuuy3y"
                                "AaAaAaCcCcCcCcDdDdEeEeEeEeEeGgGgGgGgHhHhIiIiIiIiIi56JjKkkLlLlLlLlLlNnNnNnnNnOoOoOo78"
                                "RrRrRrSsSsSsSsTtTtTtUuUuUuUuUuUuWwYyYZzZzZzs"; /* U+00C0-U+017F */
    static const char ext[] = "AaBbBbBbCcDdDdDdDdDdEeEeEeEeEeFfGgHhHhHhHhHhIiIiKkKkKkLlLlLlLlMmMmMmNnNnNnNnOoOoOoOo"
                              "PpPpRrRrRrRrSsSsSsSsSsTtTtTtTtUuUuUuUuUuVvVvWwWwWwWwWwXxXxYyZzZzZzhtwy......AaAaAaAa"
                              "AaAaAaAaAaAaAaAaEeEeEeEeEeEeEeEeIiIiOoOoOoOoOoOoOoOoOoOoOoOoUuUuUuUuUuUuUuYyYyYyYy......"; /* U+1E00-U+1EFF */
    /* clang-format on */
    static const char wide[][3] = { "AE", "ae", "TH", "th", "ss", "IJ", "ij", "OE", "oe" };
    unsigned at = 0;
    for (const unsigned char *p = (const unsigned char *)s; *p;) {
        unsigned c = *p, len = 1;
        if (c >= 0xc0 && c < 0xe0 && (p[1] & 0xc0) == 0x80)
            c = (c & 0x1f) << 6 | (p[1] & 0x3f), len = 2;
        else if (c >= 0xe0 && c < 0xf0 && (p[1] & 0xc0) == 0x80 && (p[2] & 0xc0) == 0x80)
            c = (c & 0x0f) << 12 | (p[1] & 0x3f) << 6 | (p[2] & 0x3f), len = 3;
        char k = len == 1                    ? '.' /* ASCII, or a byte not decoded here */
                 : c >= 0xc0 && c < 0x180    ? latin[c - 0xc0]
                 : c >= 0x1e00 && c < 0x1f00 ? ext[c - 0x1e00]
                 : c == 0x1a0 || c == 0x1af  ? (c == 0x1a0 ? 'O' : 'U')
                 : c == 0x1a1 || c == 0x1b0  ? (c == 0x1a1 ? 'o' : 'u')
                 : c >= 0x300 && c < 0x370   ? 0 /* combining marks */
                                             : '.';
        const char *to = k >= '0' && k <= '8' ? wide[k - '0'] : 0;
        unsigned w = k == '.' ? len : to ? 2 : k != 0;
        if (at + w >= n) return 0;
        if (k == '.')
            memcpy(out + at, p, len);
        else if (to)
            memcpy(out + at, to, 2);
        else if (k)
            out[at] = k;
        at += w, p += len;
    }
    out[at] = 0;
    return 1;
}

/* Where stock's Download Cover & Lyrics saved lyrics: .downpic/<name>, which its loader tries
 * before the .lrc beside the song, so a copy there hides ours (docs/internals.md#scrub-ipod). */
#define DOWNPIC "/mnt/mmc/.downpic/"

/* stock's name there for a song's file name (modifystringtolrcsuffix @0x520558): its last '.' on
 * made ".lrc", as it is without one; 0 if it does not fit in n. */
int lrc_name(char *out, unsigned n, const char *name) {
    const char *dot = strrchr(name, '.');
    unsigned keep = dot ? (unsigned)(dot - name) : strlen(name), e = dot ? 4 : 0;
    if (keep + e >= n) return 0;
    memcpy(out, name, keep);
    memcpy(out + keep, ".lrc", e);
    out[keep + e] = 0;
    return 1;
}

/* Download Album Lyrics (docs/internals.md#scrub-ipod): the tracks it copies off stock's records,
 * and its job, which the row's timer reads while the worker runs. */
typedef struct {
    char path[0x200], title[0x200], artist[0x100]; /* keyinfo's sizes */
    char shadow[sizeof DOWNPIC + 0x200];           /* stock's .downpic copy of its lyrics, if any */
} lyr_track;
typedef struct {
    volatile int cancel, done; /* done: tracks finished */
    int total, saved, had, none, failed, state;
} lyr_job;
enum { LJ_DONE, LJ_OFFLINE, LJ_CARD, LJ_CANCELLED };
/* clang-format off */
#define LJ_OFFLINE_RUN 2 /* tracks in a row LRCLIB never answered for: likely offline, so it ends */
#define LJ_BUSY_TRIES 3  /* requests for a track while LRCLIB answers busy */
/* clang-format on */
#ifdef PEQ_HOST
#define LJ_RETRY_US 1000 /* test/peq.py: no real wait */
#define tr(en) (en)      /* test/peq.py builds this file alone: English */
#else
#define LJ_RETRY_US 2000000 /* before a retry: twice the moment LRCLIB's busy reply asks for */
#endif

/* Each of n tracks' lyrics beside it, each on its own, as Download Cover & Lyrics would find them:
 * a file gone from the card since the library's scan is passed over; one with a .lrc (or .LRC) is
 * left as it is; one LRCLIB has none for, or never answered for, is counted and the next tried.
 * fetch writes to <name>.lrc.part, renamed once whole, and then the track's shadow, a .downpic copy
 * that would hide it, goes (one LRCLIB lacks keeps its copy, and so does one it has only plain
 * lyrics for, which is left as it is: the copy may be timed). A busy reply is asked again after a
 * pause, up to LJ_BUSY_TRIES in all; an unanswered request is retried once after LRCLIB has
 * answered in this job (before, a failure likely means offline). LJ_OFFLINE_RUN tracks unanswered
 * (or still busy) in a row end the job, as does a card that can't be written. job->cancel ends it
 * between requests (fetch's transfer stops at it too). Returns job->state.
 * ponytail: a saved plain .lrc counts as had, so a later job never fetches LRCLIB's synced version
 * for that song; delete the .lrc to get it. Telling plain from synced needs the file read here. */
int album_lyrics(lyr_job *job, const lyr_track *t, int n,
                 int (*fetch)(const lyr_track *, const char *, volatile int *)) {
    char lrc[sizeof t->path + 8], upper[sizeof t->path + 8], part[sizeof t->path + 16];
    int unanswered = 0, answered = 0;
    job->total = n;
    job->state = LJ_DONE;
    for (int i = 0; i < n && !job->cancel; job->done = ++i) {
        int got = LRC_OFFLINE, busy = 0, lost = 0;
        if (!lrc_path(lrc, sizeof lrc, t[i].path, ".lrc") ||
            !lrc_path(upper, sizeof upper, t[i].path, ".LRC")) {
            ++job->failed;
            continue;
        }
        if (access(t[i].path, 0)) continue; /* F_OK */
        if (!access(lrc, 0) || !access(upper, 0)) {
            ++job->had;
            continue;
        }
        snprintf(part, sizeof part, "%s.part", lrc);
        while (!job->cancel) {
            got = fetch(&t[i], part, &job->cancel);
            if (got == LRC_BUSY) answered = 1; /* there, just busy */
            int again = got == LRC_BUSY ? ++busy < LJ_BUSY_TRIES
                                        : got == LRC_OFFLINE && answered && !lost++;
            if (!again) break;
            /* in steps, so USB storage's stop does not wait out the whole pause */
            for (unsigned us = 0; us < LJ_RETRY_US && !job->cancel; us += 100000) usleep(100000);
        }
        if (got == LRC_PLAIN && *t[i].shadow && !access(t[i].shadow, 0)) {
            unlink(part);
            ++job->had, answered = 1, unanswered = 0;
            continue;
        }
        if ((got == LRC_SAVED || got == LRC_PLAIN) && !rename(part, lrc) && sync_file(lrc)) {
            if (*t[i].shadow) unlink(t[i].shadow);
            ++job->saved, answered = 1, unanswered = 0;
            continue;
        }
        unlink(part); /* what a failed, cancelled or unrenamed write left */
        if (got == LRC_SAVED || got == LRC_PLAIN || got == LRC_CARD) {
            job->state = LJ_CARD;
            break;
        }
        if (got == LRC_CANCELLED || job->cancel) break;
        if (got == LRC_OFFLINE || got == LRC_BUSY) {
            ++job->failed;
            if (++unanswered < LJ_OFFLINE_RUN) continue;
            job->state = LJ_OFFLINE;
            break;
        }
        ++job->none, answered = 1, unanswered = 0; /* LRCLIB has no lyrics for it */
    }
    if (job->cancel && job->state == LJ_DONE) job->state = LJ_CANCELLED;
    return job->state;
}

/* The toast that sums up job, into out. */
void album_note(char *out, unsigned n, const lyr_job *job) {
    static const char *const head[] = { N_("Album lyrics"), N_("LRCLIB stopped answering"),
                                        N_("Can't write to the card"), N_("Cancelled") };
    static const char *const what[] = { N_("%d saved"), N_("%d not found"),
                                        N_("%d already had lyrics"), N_("%d failed") };
    const int count[] = { job->saved, job->none, job->had, job->failed };
    int answered = job->saved || job->none, any = answered || job->had || job->failed;
    if (!any && job->state == LJ_DONE) {
        snprintf(out, n, "%s", tr("Album lyrics: no songs on the card"));
        return;
    }
    unsigned at = (unsigned)snprintf(
        out, n, "%s",
        job->state == LJ_OFFLINE && !answered ? tr("Can't reach LRCLIB") : tr(head[job->state]));
    char item[96]; /* a count in any language */
    for (int i = 0, first = 1; i < 4 && at < n && (job->state != LJ_OFFLINE || answered); ++i)
        if (count[i])
            snprintf(item, sizeof item, tr(what[i]), count[i]),
                at += (unsigned)snprintf(out + at, n - at, "%s%s", first ? ": " : ", ", item),
                first = 0;
}

#ifndef PEQ_HOST
#include "offsets.inc"
#include "stock.h"

/* clang-format off */
#define LRCLIB_MAX (512 << 10)       /* up to 20 results, each with plain and synced text */
#define COVER_MAX (256 << 10)        /* 10 MusicBrainz releases or 5 iTunes albums: ~15 KB in all */
#define RESULTS_MAX 20               /* LRCLIB's most; MusicBrainz is asked for 10, iTunes for 5 */
#define JSON_DEPTH 32                /* a reply's levels; MusicBrainz's, the deepest, has under 10 */
#define COVER_FILL 10                /* our candidates stop at this list size; stock's sources fill to 12 */
/* clang-format on */

typedef struct {
    char *buf;
    unsigned len, max;
} body_t;

static unsigned got(const char *data, unsigned size, unsigned n, void *ctx) {
    body_t *b = ctx;
    unsigned add = size * n;
    if (b->len + add >= b->max) return 0; /* too big: the transfer fails */
    memcpy(b->buf + b->len, data, add);
    b->len += add;
    return add;
}

/* COVER_GET_CALL: stock's curl_http_request sets its 5 s timeout here. It fetches a cover by its
 * address (DLNA's, a card app's, an online match's) and other small replies into a file in /tmp, so
 * into RAM, and stock takes any kind of address and any size. Now http and https alone, a
 * redirect's too, and STOCK_GET_MAX for the file, which its three tries share. */
#define STOCK_GET_MAX (16 << 20)
static unsigned file_got(const void *data, unsigned size, unsigned n, void *f) {
    long at = ftell(f);
    if (at < 0 || at > STOCK_GET_MAX || !size || n > (STOCK_GET_MAX - (unsigned)at) / size)
        return 0;
    return fwrite(data, 1, size * n, f);
}
void ringnav_http_options(void *c, int option, long seconds) {
    curl_easy_setopt(c, option, seconds);
    curl_easy_setopt(c, 181, 3L);         /* PROTOCOLS: http and https */
    curl_easy_setopt(c, 182, 3L);         /* REDIR_PROTOCOLS */
    curl_easy_setopt(c, 20011, file_got); /* WRITEFUNCTION; WRITEDATA is stock's FILE */
}

/* A libcurl handle for url, verified with the bundled CA file (stock's curl_http_request turns
 * checks off), timed to keep stock's worker thread from hanging. */
static void *easy(const char *url) {
    void *c = tls_easy(url, 10, 20);             /* tls_easy's NOSIGNAL: stock's match threads */
    if (c) curl_easy_setopt(c, 10018, Q2POD_UA); /* USERAGENT, as LRCLIB and MusicBrainz ask */
    return c;
}

/* curl's progress callback: a nonzero *cancel stops the transfer. */
static int stopped(void *cancel, long long total, long long now, long long up, long long sent) {
    return *(volatile int *)cancel;
}

/* url's reply, NUL-terminated, under max bytes, to free; 0 if the transfer failed or *cancel (when
 * given) stopped it. With keep, the handle is *keep's, made there if none, and stays there for the
 * caller to clean up: the next request goes on its connection, or resumes its TLS session. */
static char *get(const char *url, unsigned max, volatile int *cancel, void **keep) {
    body_t b = { calloc(1, max), 0, max };
    void *c = !b.buf ? 0 : keep && *keep ? *keep : easy(url);
    int bad = !c;
    if (c) {
        curl_easy_setopt(c, 10002, url); /* URL: a kept handle has the last one */
        curl_easy_setopt(c, 20011, got); /* WRITEFUNCTION */
        curl_easy_setopt(c, 10001, &b);  /* WRITEDATA */
        if (cancel) {
            curl_easy_setopt(c, 20219, stopped);        /* XFERINFOFUNCTION */
            curl_easy_setopt(c, 10057, (void *)cancel); /* XFERINFODATA */
            curl_easy_setopt(c, 43, 0L);                /* NOPROGRESS off, for it */
        }
        bad = curl_easy_perform(c) != 0; /* an error reply parses to nothing we use */
        if (keep)
            *keep = c;
        else
            curl_easy_cleanup(c);
    }
    if (bad) free(b.buf), b.buf = 0;
    return b.buf;
}

/* 中文版补全封面：二进制下载（JPEG 有 NUL，不能用 strlen 量长度）；*len 是读到的字节数。 */
static char *get_bin(const char *url, unsigned max, volatile int *cancel, void **keep,
                     unsigned *len) {
    body_t b = { calloc(1, max), 0, max };
    void *c = !b.buf ? 0 : keep && *keep ? *keep : easy(url);
    int bad = !c;
    if (c) {
        curl_easy_setopt(c, 10002, url);
        curl_easy_setopt(c, 20011, got);
        curl_easy_setopt(c, 10001, &b);
        if (cancel) {
            curl_easy_setopt(c, 20219, stopped);
            curl_easy_setopt(c, 10057, (void *)cancel);
            curl_easy_setopt(c, 43, 0L);
        }
        bad = curl_easy_perform(c) != 0;
        if (keep)
            *keep = c;
        else
            curl_easy_cleanup(c);
    }
    if (bad) free(b.buf), b.buf = 0;
    if (len) *len = b.buf ? b.len : 0;
    return b.buf;
}

/* A reply as demo's cJSON reads it, in place of cJSON_Parse, for stock's own callers too. It calls
 * itself for each level: one nested deeper than any these services send would run through the match
 * thread's stack. And it steps over the character after a backslash, and over a \u's four digits,
 * unseen: past the text's end, and past its own copy of it. Either is no JSON here, 0. */
void *ringnav_json_parse(const char *body) {
    int depth = 0, quoted = 0;
    for (const char *p = body; p && *p; ++p) {
        if (*p == '"')
            quoted = !quoted;
        else if (quoted) {
            if (*p != '\\') continue;
            if (!*++p) return 0; /* an escape: the character after it too */
            if (*p == 'u')
                for (int k = 0; k < 4; ++k)
                    if (hex(*++p) < 0) return 0;
        } else if (*p == '[' || *p == '{') {
            if (++depth > JSON_DEPTH) return 0;
        } else if (*p == ']' || *p == '}')
            --depth;
    }
    return cJSON_ParseWithOpts(body, 0, 0);
}

/* How many of a cJSON array's items to read: a service's own limit at most, whatever it sent.
 * cJSON_GetArrayItem walks the list from its start each time, so a reply of nothing but commas and
 * digits would keep the match thread, and USB storage waiting for it, for minutes. */
static int results(void *list) {
    int n = list ? cJSON_GetArraySize(list) : 0;
    return n < RESULTS_MAX ? n : RESULTS_MAX;
}

/* A string member of a cJSON object, or 0. */
static const char *str(void *json, const char *name) {
    void *v = json ? cJSON_GetObjectItem(json, name) : 0;
    return v ? *(const char **)((char *)v + 16) : 0; /* cJSON valuestring, 0 unless a string */
}

/* Plain lyrics as they are saved: a '[' before a digit, and its ']' on that line, as '(' and ')'.
 * Stock's .lrc reader takes a '[' and a digit in any line for a time stamp, and it reads a saved
 * file first, so "Chorus [2x]" would show as a timed line. ponytail: a .lrc of the user's with one
 * is read as stock reads it, its stray lines and all. */
static void plain_put(void *f, const char *s) {
    char c[2] = { 0, 0 };
    int open = 0;
    for (; *s; ++s) {
        c[0] = *s;
        if (*s == '[' && s[1] >= '0' && s[1] <= '9')
            open = 1, c[0] = '(';
        else if (*s == ']' && open)
            open = 0, c[0] = ')';
        else if (*s == '\n')
            open = 0;
        fputs(c, f);
    }
}

/* The first result for title and artist with synced lyrics, less its opening credits, to out, UTF-8
 * with a BOM as Kugou's: LRC_SAVED. With plain, when no result has synced ones, the first result's
 * plain lyrics instead (LRC_PLAIN). Otherwise LRC_NONE, LRC_OFFLINE if LRCLIB never answered,
 * LRC_BUSY if it answered with no results array (an error object), LRC_CARD if out could not be
 * written, or LRC_CANCELLED once *cancel (when given) stopped the transfer. */
static int lrclib_search(const char *title, const char *artist, const char *out,
                         volatile int *cancel, void **keep, int plain) {
    char url[3 * 0x300 + 64]; /* keyinfo's title and artist; a byte encodes to at most 3 */
    char *body;
    int found = LRC_NONE;
    if (!*title || !lrclib_url(url, sizeof url, title, artist)) return LRC_NONE;
    if (!(body = get(url, LRCLIB_MAX, cancel, keep)))
        return cancel && *cancel ? LRC_CANCELLED : LRC_OFFLINE;
    if (*body != '[') { /* the search's results are an array, even when empty */
        free(body);
        return LRC_BUSY;
    }
    void *json = cJSON_Parse(body);
    const char *synced = 0, *words = 0;
    for (int i = 0, n = results(json); i < n && !synced; ++i) {
        void *r = cJSON_GetArrayItem(json, i);
        const char *s = str(r, "syncedLyrics");
        if (s && *(s = lrc_body(s)))
            synced = s;
        else if (plain && !words && (s = str(r, "plainLyrics")) && lrc_shows(s))
            words = s; /* kept whole: the credit lines are for synced lyrics, not plain text */
    }
    int is_plain = !synced && words != 0;
    const char *text = synced ? synced : words;
    void *f = text ? fopen(out, "w") : 0;
    if (text && !f) found = LRC_CARD;
    if (f) {
        fputs("\xef\xbb\xbf", f);
        if (is_plain)
            plain_put(f, text);
        else
            fputs(text, f);
        /* fclose tells only of its own last write: an earlier one that failed shows here */
        int bad = ferror(f);
        found = fclose(f) || bad ? LRC_CARD : is_plain ? LRC_PLAIN : LRC_SAVED;
    }
    cJSON_Delete(json);
    free(body);
    return found;
}

/* LRCLIB's lyrics for title and artist (lrclib_search; with plain, its plain ones when it has no
 * synced), else, when that finds none (or only plain ones) and taking their accents off changes
 * them, for those (lrc_fold): LRCLIB has some songs only under the plain names. Synced lyrics under
 * the folded names beat plain ones under the others: a folded search that finds none leaves the
 * plain file as it is. */
static int lrclib(const char *title, const char *artist, const char *out, volatile int *cancel,
                  void **keep, int plain) {
    char t[0x200], a[0x100]; /* keyinfo's sizes; folding never lengthens */
    int found = lrclib_search(title, artist, out, cancel, keep, plain);
    if ((found != LRC_NONE && found != LRC_PLAIN) || !lrc_fold(t, sizeof t, title) ||
        !lrc_fold(a, sizeof a, artist) || (!strcmp(t, title) && !strcmp(a, artist)))
        return found;
    int folded = lrclib_search(t, a, out, cancel, keep, plain && found == LRC_NONE);
    if (found == LRC_PLAIN && folded != LRC_SAVED)
        return folded == LRC_CARD || folded == LRC_CANCELLED ? folded : found;
    return folded;
}

/* kugou_obtainlyric(keyword, out), online_lyricthd's first source, in its place: LRCLIB alone, as
 * Kugou's often came back for another song, asked again while busy as Download Album Lyrics does.
 * Nonzero ends the thread's search, so NetEase, its next source, is skipped too (its search asks
 * for a phone-bound account and finds nothing); the page shows whatever out holds. No
 * plain lyrics: that page's reader (online_loadexlyric, 0x51d9c0) keeps lines with a time alone, so
 * it would show none, and its Done take the song's saved copy away (0x539efc). ponytail: LRCLIB's
 * first synced result by title and artist, no duration check. */
int ringnav_lyric_search(const char *keyword, const char *out) {
    /* stock's keyinfo, copied under its lock: file name, title (+0x200), album, artist (+0x500) */
    char key[0x600];
    void *keep = 0; /* one connection for the plain names' search and the tries */
    online_getkeyword_info(key);
    for (int k = 1;
         lrclib(key + 0x200, key + 0x500, out, 0, &keep, 0) == LRC_BUSY && k < LJ_BUSY_TRIES; ++k)
        usleep(LJ_RETRY_US);
    if (keep) curl_easy_cleanup(keep);
    return 1;
}

/* The queue's local song stock names name in .downpic (lrc_name of its REC_NAME), the playing one
 * first; not a CUE track, which shares its file's .lrc. 0 if none. */
static void *lrc_song(const char *name) {
    char own[0x200];
    void *q = P(mcl_pdeqplaylist, 0);
    unsigned n = q && (unsigned)(I(MCL_TYPE, 0) - 0xf1) >= 2 ? deque_size(q) : 0,
             pos = (unsigned)I(MCL_POS, 0);
    for (unsigned k = 0; k <= n; ++k) {
        unsigned i = k ? k - 1 : pos; /* 0xf1/0xf2 above: an online queue */
        void *r = i < n ? deque_at(q, i) : 0;
        const char *path = r && I(r, REC_TYPE) == 8 ? P(r, REC_PATH) : 0,
                   *file = r ? P(r, REC_NAME) : 0;
        if (path && *path == '/' && file && !I(r, REC_CUE_START) && !I(r, REC_CUE_END) &&
            lrc_name(own, sizeof own, file) && !strcmp(own, name))
            return r;
    }
    return 0;
}

/* tmp copied to lrc through lrc.part, renamed once whole and, on the card, synced, so lyrics
 * already at lrc stay until the new ones are safe. 1 on success, 0 before rename,
 * -1 if the final sync failed: leave any previous shadow copy alone. lrc may be as long as the
 * 0x400-byte snprintf stock names a picked cover's .downpic copy with (COPY_CALLS); a longer one
 * copies nothing. Whatever has the .part name is unlinked first and the .part made anew ("x"), so
 * no file or link left there is ever written. */
static int lrc_copy(const char *tmp, const char *lrc) {
    char part[0x400 + 8], buf[4096];
    unsigned got;
    if (snprintf(part, sizeof part, "%s.part", lrc) >= (int)sizeof part) return 0;
    unlink(part);
    void *in = fopen(tmp, "rb"), *out = in ? fopen(part, "wbx") : 0;
    int ok = out != 0;
    while (ok && (got = fread(buf, 1, sizeof buf, in))) ok = fwrite(buf, 1, got, out) == got;
    if (in && ferror(in)) ok = 0; /* cut short, not at its end */
    if (in) fclose(in);
    if (out && fclose(out)) ok = 0;      /* a failed write shows at close */
    int ram = !strncmp(lrc, "/tmp/", 5); /* nothing to sync */
    if (ok && (ram || sync_file(part)) && !rename(part, lrc)) return ram || sync_file(lrc) ? 1 : -1;
    unlink(part);
    return 0;
}

/* .downpic/<name> in out, 1 if it fits n; 0 too for a name with a '/', which no file name has, as
 * it could reach out of .downpic. */
static int downpic(char *out, unsigned n, const char *name) {
    return !strrchr(name, '/') && snprintf(out, n, DOWNPIC "%s", name) < (int)n;
}

/* Download Cover & Lyrics' accept (0x539a44) builds cp -rf /tmp/oslyric_N
 * "/mnt/mmc/.downpic/<name>" for system() with snprintf, whose call (LYRIC_SAVE_CALL) jumps here:
 * the lyrics (tmp) go beside the song instead, as <path less extension>.lrc, as Download Album
 * Lyrics saves them, and a .downpic copy that would hide them goes; cmd becomes ":", which system()
 * runs as nothing, and stock reloads the lyrics as before. When the song isn't in the queue (or is
 * a CUE track) or the card can't be written there, the lyrics go to stock's .downpic/<name>
 * instead, copied here too: stock's command would hand the song's name, a file name or a card app's
 * title, to the shell as root (GHSA-qp92-mq7c-6r64), so fmt is never used. A name with a '/', which
 * no file name has, saves nothing, as it could reach out of .downpic. */
int ringnav_lyric_save(char *cmd, unsigned n, const char *fmt, const char *tmp, const char *name) {
    char lrc[0x200 + 8], shadow[sizeof lrc];
    void *r = lrc_song(name);
    int named = downpic(shadow, sizeof shadow, name);
    int saved = r && lrc_path(lrc, sizeof lrc, P(r, REC_PATH), ".lrc") ? lrc_copy(tmp, lrc) : 0;
    if (named && saved > 0) unlink(shadow);
    if (named && !saved) lrc_copy(tmp, shadow);
    return snprintf(cmd, n, ":");
}

/* The same page's choice of no lyrics builds rm -rf "/mnt/mmc/.downpic/<name>" for the same
 * system(), whose snprintf (LYRIC_DROP_CALL) jumps here: .downpic's copy is unlinked here and cmd
 * is ":" again, so the name never reaches the shell (GHSA-qp92-mq7c-6r64). A name with a '/'
 * removes nothing, as in ringnav_lyric_save. */
int ringnav_lyric_drop(char *cmd, unsigned n, const char *fmt, const char *name) {
    char shadow[sizeof DOWNPIC + 0x200];
    if (downpic(shadow, sizeof shadow, name)) unlink(shadow);
    return snprintf(cmd, n, ":");
}

/* Now Playing's cover thread shows the cover picked here, .downpic/<file name>.jpg, by snprintfing
 * cp -f "<it>" '/tmp/externpic.jpg' for system(): the shell expanded a $ or backtick in the file
 * name, as root, and a name with a $ never showed its pick. That snprintf (COVER_PICK_CALL) jumps
 * here: the file is copied here and cmd is ":". The lyrics loader's copy of a .lrc to
 * /tmp/templyric and the JPEG and PNG thumbnailers' copy of a picture already small enough to its
 * thumbnail (COPY_CALLS) come here too: stock never reads system()'s answer to either. */
int ringnav_cover_copy(char *cmd, unsigned n, const char *fmt, const char *from, const char *to) {
    lrc_copy(from, to);
    return snprintf(cmd, n, ":");
}

/* Download Album Lyrics (docs/internals.md#scrub-ipod): a row under stock's Download Cover &
 * Lyrics on Now Playing's ⋯ page saves LRCLIB's lyrics beside every song of the playing song's
 * album, found as that search finds them, on a thread of its own that outlives the page. */
extern widget_t *list_row(widget_t *view, const char *icon, int (*click)(void *, event_t *),
                          void *ctx);
static const char AL_TITLE[] = N_("Download Album Lyrics");
static struct {
    lyr_job job;
    lyr_track *tracks;
    unsigned long thread; /* 0 once joined */
    volatile int running; /* the worker's, until it returns */
    widget_t *label;      /* the row's while the page is open */
    void *curl;           /* the worker's one handle for the job's searches */
} al;

static int al_fetch(const lyr_track *t, const char *out, volatile int *cancel) {
    return lrclib(t->title, t->artist, out, cancel, &al.curl, 1);
}

static void *al_worker(void *unused) {
    album_lyrics(&al.job, al.tracks, al.job.total, al_fetch);
    if (al.curl) curl_easy_cleanup(al.curl), al.curl = 0;
    al.running = 0;
    return 0;
}

/* The playing song's record, a file on the card with an album tag; 0 otherwise. */
static void *al_playing(void) {
    void *q = P(mcl_pdeqplaylist, 0), *r;
    unsigned pos = (unsigned)I(MCL_POS, 0);
    if (!q || (unsigned)(I(MCL_TYPE, 0) - 0xf1) < 2 || pos >= deque_size(q) ||
        !(r = deque_at(q, pos)) || I(r, REC_TYPE) != 8)
        return 0; /* 0xf1/0xf2: an online queue */
    const char *path = P(r, REC_PATH), *album = P(r, REC_ALBUM);
    return path && *path == '/' && album && *album ? r : 0;
}

/* The row's label: its title, or the job's progress. */
static void al_show(void) {
    char s[96]; /* in any language */
    if (!al.label) return;
    if (!al.thread) {
        widget_set_text_utf8(al.label, tr(AL_TITLE));
        return;
    }
    if (al.job.cancel)
        snprintf(s, sizeof s, "%s", tr("Cancelling…"));
    else
        snprintf(s, sizeof s, tr("Downloading %d of %d"),
                 al.job.done + (al.job.done < al.job.total), al.job.total);
    widget_set_text_utf8(al.label, s);
}

/* The worker joined, its tracks freed and, with say, its job summed up in a toast; once. */
static void al_finish(int say) {
    char note[256]; /* album_note's sentence in any language */
    if (!al.thread) return;
    pthread_join(al.thread, 0);
    al.thread = 0;
    free(al.tracks);
    al.tracks = 0;
    album_note(note, sizeof note, &al.job);
    al_show();
    if (say) toast(note);
}

/* Every 500 ms while the job runs: its progress on the row, and standby and auto power-off held
 * off, as Network Update's; then its summary. */
static int al_wait(const void *unused) {
    if (!al.thread) return 0; /* stopped for USB storage */
    if (al.running) {
        reset_poweroptions_timer(1, 1, 0);
        al_show();
        return 8; /* RET_REPEAT */
    }
    al_finish(1);
    return 0;
}

/* USB storage takes the card: the job stops first (its transfer at the next progress call), the
 * lyrics it finished kept (navigation.c ringnav_usbmode). */
void album_lyrics_stop(void) {
    al.job.cancel = 1;
    al_finish(0);
}

static void al_put(char *to, unsigned n, const char *s) { snprintf(to, n, "%s", s ? s : ""); }

/* A press starts the job, copying the album's tracks off stock's records first (a CUE track
 * shares its file's .lrc, so it is left out); a press while it runs cancels it. */
static int al_click(void *ctx, event_t *event) {
    if (al.thread) { /* ended, not yet joined: the timer's */
        if (al.running) al.job.cancel = 1, al_show();
        return 0;
    }
    if (!need_link(al_click, ctx)) return 0; /* held for Smart Wi-Fi's link, or none */
    void *r = al_playing(), *list = r ? coverflow_album_tracks(r) : 0;
    unsigned n = list ? deque_size(list) : 0, k = 0;
    lyr_track *t = n ? calloc(n, sizeof *t) : 0;
    for (unsigned i = 0; t && i < n; ++i) {
        void *s = deque_at(list, i);
        const char *path = I(s, REC_TYPE) == 8 ? P(s, REC_PATH) : 0;
        if (!path || *path != '/' || strlen(path) >= sizeof t->path || I(s, REC_CUE_START) ||
            I(s, REC_CUE_END))
            continue;
        char name[0x200];
        const char *file = P(s, REC_NAME);
        if (file && lrc_name(name, sizeof name, file))
            snprintf(t[k].shadow, sizeof t->shadow, DOWNPIC "%s", name);
        al_put(t[k].path, sizeof t->path, path);
        al_put(t[k].title, sizeof t->title, P(s, REC_TITLE));
        al_put(t[k++].artist, sizeof t->artist, P(s, REC_ARTIST));
    }
    if (list) deque_destroy(list);
    if (!k) {
        free(t);
        toast(tr("No album songs on the card"));
        return 0;
    }
    memset(&al.job, 0, sizeof al.job);
    al.tracks = t, al.job.total = (int)k, al.running = 1;
    if (pthread_create(&al.thread, 0, al_worker, 0)) {
        al.thread = 0, al.running = 0;
        free(t), al.tracks = 0;
        toast(tr("Can't start the download"));
        return 0;
    }
    timer_add(al_wait, (void *)0, 500);
    al_show();
    return 0;
}

static int al_gone(void *ctx, event_t *event) {
    if (al.label == ctx) al.label = 0;
    return 0;
}

/* playermore_page_init: stock's PLAYMORE_COUNT rows (PLAYMORE_ROWS' kinds by position), then ours
 * under Download Cover & Lyrics, in stock's row widgets and 24 px label, and unnamed, so stock's
 * row click (an atoi of the name) never sees it. Only for a playing song on the card; a page
 * without stock's rows is left as it built it. Hide the hold menu's actions in place so stock's
 * button names still index PLAYMORE_ROWS. Delete on a song played from a playlist cover would
 * delete it from the library. AirPlay's row (airplay.c) goes over them all, for any song. */
extern int stock_playermore_trampoline(widget_t *win, void *ctx);
int ringnav_playermore(widget_t *win, void *ctx) {
    int result = stock_playermore_trampoline(win, ctx);
    if (win) stock_more_speed(win), stock_more_into(win);
    widget_t *view = win ? widget_lookup(win, "scroll_view_more", 1) : (void *)0;
    if (!view || widget_count_children(view) != PLAYMORE_COUNT) return result;
    unsigned at = PLAYMORE_COUNT;
    int local = qm_local_queue();
    for (unsigned i = 0; i < PLAYMORE_COUNT; ++i) {
        int kind = ((const int *)PLAYMORE_ROWS)[i];
        if (kind == PLAYMORE_SEARCH) at = i;
        if ((local && (kind == PLAYMORE_QUEUE || kind == PLAYMORE_PLAYLIST ||
                       kind == PLAYMORE_ALBUM || kind == PLAYMORE_ARTIST)) ||
            (kind == PLAYMORE_DELETE && coverflow_playlist_queue()))
            widget_set_visible(widget_get_child(view, i), 0, 0);
    }
    int added = airplay_more(view); /* first, over stock's rows, when the app is installed */
    if (local) qm_more_row(win, view, added++);
    if (at == PLAYMORE_COUNT || !al_playing()) return result;
    widget_t *label = list_row(view, "player_onlinesearch", al_click, 0);
    widget_use_style(label, "s_scrlabel_white24l");
    widget_resize(label, 253, I(label, W_H));
    widget_restack(P(P(label, W_PARENT), W_PARENT), at + 1 + (unsigned)added);
    widget_on(label, EVT_DESTROY, al_gone, label);
    al.label = label;
    al_show();
    return result;
}

/* The Cover Art Archive's 500 px front (a JPEG thumbnail) of release group id, as the archive.org
 * URL its 307 names, to out (0x200, online_addcoverlist's size); 0 without one (404). The handle is
 * *keep's, made there if none, and stays there for covers to clean up: the next group goes on its
 * connection. */
static int caa(const char *id, char *out, void **keep) {
    char url[128], *to = 0;
    long code = 0;
    int ok = 0;
    snprintf(url, sizeof url, "https://coverartarchive.org/release-group/%s/front-500", id);
    void *c = *keep ? *keep : easy(url);
    if (!c) return 0;
    *keep = c;
    curl_easy_setopt(c, 10002, url); /* URL: a kept handle has the last one */
    curl_easy_setopt(c, 44, 1L);     /* NOBODY: the redirect alone; stock's download follows it */
    curl_easy_setopt(c, 13, 5L); /* TIMEOUT: four of these at most, so a slow search stays short */
    if (!curl_easy_perform(c) && !curl_easy_getinfo(c, 0x200002, &code) &&
        code / 100 == 3 &&                                                /* RESPONSE_CODE */
        !curl_easy_getinfo(c, 0x10001f, &to) && to && strlen(to) < 0x200) /* REDIRECT_URL */
        memcpy(out, to, strlen(to) + 1), ok = 1;
    return ok;
}

/* Adds MusicBrainz's and iTunes's covers for the playing album (or title) to stock's cover list. */
static void covers(void) {
    char key[0x600], url[3 * 0x300 + 128], seen[4][37];
    int groups = 0, n;
    online_getkeyword_info(key);
    const char *album = key[0x400] ? key + 0x400 : key + 0x200, *artist = key + 0x500;
    if (!*album) return;
    int mb = mb_url(url, sizeof url, album, artist);
    char *body = mb ? get(url, COVER_MAX, 0, 0) : 0;
    /* ponytail: MusicBrainz unreachable means likely offline, so iTunes isn't tried either (one
     * timeout, not two, before stock's sources); ask iTunes anyway if one service is down alone. */
    if (mb && !body) return;
    void *json = cJSON_Parse(body), *list = json ? cJSON_GetObjectItem(json, "releases") : 0;
    n = results(list);
    /* a release group's chosen front once; at most 4 groups asked, on one handle */
    void *caa_curl = 0;
    for (int i = 0; i < n && groups < 4 && online_getsize_coverlist() < COVER_FILL; ++i) {
        const char *id =
            str(cJSON_GetObjectItem(cJSON_GetArrayItem(list, i), "release-group"), "id");
        int j = 0;
        if (!id || strlen(id) != 36) continue;
        while (j < groups && strcmp(seen[j], id)) ++j;
        if (j < groups) continue;
        memcpy(seen[groups++], id, 37);
        if (caa(id, url, &caa_curl)) online_addcoverlist(url);
    }
    if (caa_curl) curl_easy_cleanup(caa_curl);
    cJSON_Delete(json);
    free(body);
    body = itunes_url(url, sizeof url, album, artist) ? get(url, COVER_MAX, 0, 0) : 0;
    json = body ? cJSON_Parse(body) : 0;
    list = json ? cJSON_GetObjectItem(json, "results") : 0;
    n = results(list);
    for (int i = 0; i < n && online_getsize_coverlist() < COVER_FILL; ++i) {
        const char *art = str(cJSON_GetArrayItem(list, i), "artworkUrl100");
        if (!art || strlen(art) >= 0x200) continue;
        memcpy(url, art, strlen(art) + 1);
        if (itunes_art(url)) online_addcoverlist(url);
    }
    cJSON_Delete(json);
    free(body);
}

/* ---- Library fill: every album's lyrics, then every album's cover, then the songs without an
 album

 * Playback settings' 补全封面与歌词 (navigation.c) runs this over the whole card: no thread may
 touch
 * stock's song records, so the UI thread hands the worker one item at a time (ringnav_album_tracks'
 * copies in lf.tracks, or a lone song from ringnav_fill_songs) and the worker only does network and
 * file work. Each pass of library_fill_tick, from ringnav_sleep, joins the finished item and starts
 * the next, so the UI stays responsive and a cancel lands between two items. A song or folder that
 * already has what it needs is skipped, which is also what makes a second press resume: lyrics
 * already beside a track (album_lyrics' `had`) and any cover already in the folder are left alone.
 * The card's songs without an album tag (stock's Unknown Album, one record each, no folder cover)
 * have a pass of their own, searched by their own title and artist. */
extern int ringnav_fill_albums(int (*row)(void *ctx, const char *album, const char *artist,
                                          const char *path),
                               void *ctx);
extern void *ringnav_album_tracks(const char *album, int *n);
extern int ringnav_fill_songs(int (*row)(void *ctx, const char *title, const char *artist,
                                         const char *path),
                              void *ctx);
extern void coverflow_refresh_art(void);

#define LF_MAX 4096            /* albums kept; a bigger library fills its first LF_MAX and stops */
#define LF_COVER_MAX (1 << 19) /* a 500 or 600 px JPEG; anything larger is not a cover */
#define LF_SONG_MAX                                                                                \
    4096 /* songs without an album, kept: a bigger set fills its first LF_SONG_MAX */
#define LF_PULSE_MS                                                                                \
    300 /* the spinner's turn: faster than stock's 120 ms bump, slower than a pass */
enum { LF_OFFLINE = 1, LF_CARD }; /* why the fill ended before the card was walked */

typedef struct {
    char *album, *artist, *dir;
} lf_album;

/* A song without an album tag: what LRCLIB is asked for and where its lyrics go. */
typedef struct {
    char *path, *title, *artist;
} lf_song;

static struct {
    lf_album *v;    /* the albums, from stock's database, one row each */
    unsigned n, at; /* how many, and the one being worked */
    lf_song *song;  /* the albumless songs, likewise */
    unsigned sn;
    int phase; /* 0 idle, 1 albums' lyrics, 2 albums' covers, 3 albumless songs' lyrics */
    volatile int cancel;
    unsigned long thread;
    volatile int running; /* the worker's, until it returns */
    lyr_track *tracks;    /* the current album's or song's, collected on the UI thread */
    unsigned tn;
    unsigned pulse; /* the spinner's frame, turned by library_fill_tick */
    unsigned pulse_at;
    unsigned unanswered; /* items in a row LRCLIB never answered for */
    int stop;            /* LF_OFFLINE, LF_CARD: why the fill ended, for the toast */
    unsigned lyric_saved, cover_written, skipped;
    int diag; /* bit 0: the albums query failed, bit 1: the songs query failed */
} lf;

/* What the last start read: albums, songs, and the queries' failures (bit 0 albums, bit 1 songs).
 */
void library_fill_counts(int *albums, int *songs, int *diag) {
    if (albums) *albums = (int)lf.n;
    if (songs) *songs = (int)lf.sn;
    if (diag) *diag = lf.diag;
}

static lyr_job lf_job;

/* stock's albums: album, artist and one track's path, for lf_take. */
static int lf_take(void *ctx, const char *album, const char *artist, const char *path) {
    if (!album || !*album || !path || lf.n >= LF_MAX) return 0;
    const char *slash = strrchr(path, '/');
    if (!slash || slash == path) return 0;
    unsigned d = (unsigned)(slash - path);
    lf_album *a = &lf.v[lf.n];
    a->album = strdup(album);
    a->artist = strdup(artist ? artist : "");
    a->dir = calloc(d + 1, 1); /* malloc is not among the imports the payload links */
    if (!a->album || !a->artist || !a->dir) {
        free(a->album), free(a->artist), free(a->dir);
        return 1;
    }
    memcpy(a->dir, path, d), a->dir[d] = 0;
    ++lf.n;
    return 0;
}

/* file's name without its last extension, into out: an untagged song is searched by what its name
 * says, as stock's list shows it. */
static void lf_stem(char *out, unsigned n, const char *file) {
    unsigned len = (unsigned)strlen(file), keep = len;
    for (unsigned i = len; i; --i)
        if (file[i - 1] == '.') {
            keep = i - 1;
            break;
        }
    if (!keep) keep = len; /* ".mp3" or no dot at all */
    if (keep >= n) keep = n - 1;
    memcpy(out, file, keep), out[keep] = 0;
}

/* A song without an album tag: title, artist and path, for lf_song. Its name stands in for a
 * missing title (many albumless files never had one), which also keeps album_lyrics from passing
 * it over as unsearchable. */
static int lf_song_take(void *ctx, const char *title, const char *artist, const char *path) {
    if (!path || !*path || lf.sn >= LF_SONG_MAX) return 0;
    const char *slash = strrchr(path, '/');
    if (!slash || !slash[1]) return 0;
    char stem[0x200];
    lf_stem(stem, sizeof stem, slash + 1);
    if (!*stem) return 0;
    lf_song *s = &lf.song[lf.sn];
    s->path = strdup(path);
    s->artist = strdup(artist ? artist : "");
    s->title = strdup(title && *title ? title : stem);
    if (!s->path || !s->artist || !s->title) {
        free(s->path), free(s->artist), free(s->title);
        return 1;
    }
    ++lf.sn;
    return 0;
}

/* The covers a folder may already hold (stock's own art file names), cover.jpg written last. */
static const char *const lf_cover_names[] = { "cover.jpg",  "cover.jpeg",  "cover.png",
                                              "folder.jpg", "folder.jpeg", "folder.png" };

/* data's len bytes at path through path.part, renamed once whole; 1 if it was. */
static int lf_write(const char *path, const char *data, unsigned len) {
    char part[0x300 + 8];
    snprintf(part, sizeof part, "%s.part", path);
    void *f = fopen(part, "wb");
    if (!f) return 0;
    int ok = fwrite(data, 1, len, f) == len;
    if (fclose(f)) ok = 0; /* a failed write shows at close */
    if (ok && !rename(part, path)) return 1;
    unlink(part);
    return 0;
}

/* Kugou's song search for the album; its hits carry the album id, and an album's info an imgurl
 * whose {size} stands for the width asked for. The Chinese catalogue has the releases MusicBrainz
 * usually has none of, so this is asked before it. */
static int kg_url(char *out, unsigned n, const char *album, const char *artist) {
    const char *part[] = {
        "http://mobilecdn.kugou.com/api/v3/search/song?format=json&pagesize=3&keyword=",
        *artist ? artist : album, "%20", *artist ? album : ""
    };
    return url_join(out, n, part, 4, 0);
}

/* Kugou's imgurl as its 480 px JPEG, into out (0x200, a cover URL's size); 0 if it does not fit. */
static int kg_art(const char *img, char *out) {
    const char *at = strstr(img, "{size}");
    int head = at ? (int)(at - img) : 0, tail = at ? (int)strlen(at + 6) : (int)strlen(img);
    if (head + 3 + tail >= 0x200) return 0;
    if (!at) {
        memcpy(out, img, tail + 1);
        return 1;
    }
    memcpy(out, img, head);
    /* NOLINTNEXTLINE(bugprone-not-null-terminated-result): the rest follows, NUL included */
    memcpy(out + head, "480", 3);
    memcpy(out + head + 3, at + 6, tail + 1);
    return 1;
}

/* The cover Kugou has for the album, saved to path: one search names the album ids, one info
 * request per id gives the picture, the first that downloads wins. 1 if written. */
static int kg_cover_save(const char *album, const char *artist, const char *path,
                         volatile int *cancel) {
    char url[3 * 0x300 + 128];
    int ids[3], n = 0;
    char *body = kg_url(url, sizeof url, album, artist) ? get(url, COVER_MAX, cancel, 0) : 0;
    void *json = body ? cJSON_Parse(body) : 0;
    void *info = json ? cJSON_GetObjectItem(cJSON_GetObjectItem(json, "data"), "info") : 0;
    for (int i = 0, hits = info ? cJSON_GetArraySize(info) : 0; i < hits && n < 3; ++i) {
        void *v = cJSON_GetObjectItem(cJSON_GetArrayItem(info, i), "album_id");
        int id = v ? *(int *)((char *)v + 20) : 0; /* cJSON's valueint */
        int j = 0;
        while (id > 0 && j < n && ids[j] != id) ++j;
        if (id > 0 && j == n) ids[n++] = id;
    }
    cJSON_Delete(json);
    free(body);
    for (int i = 0; i < n && !*cancel; ++i) {
        unsigned len = 0;
        char art[0x200];
        snprintf(url, sizeof url,
                 "http://mobilecdn.kugou.com/api/v3/album/info?format=json&albumid=%d", ids[i]);
        body = get(url, COVER_MAX, cancel, 0);
        json = body ? cJSON_Parse(body) : 0;
        const char *img = json ? str(cJSON_GetObjectItem(json, "data"), "imgurl") : 0;
        int got = 0;
        if (img && kg_art(img, art)) {
            char *pic = get_bin(art, LF_COVER_MAX, cancel, 0, &len);
            if (pic && len) got = lf_write(path, pic, len);
            free(pic);
        }
        cJSON_Delete(json);
        free(body);
        if (got) return 1;
    }
    return 0;
}

/* The album's cover saved to path: Kugou's first, since it has the Chinese releases MusicBrainz
 * usually lacks; else the Cover Art Archive's front of one of MusicBrainz's first four release
 * groups, else iTunes' first 600 px artwork. 1 if written, 0 otherwise. */
static int lf_cover_save(const char *album, const char *artist, const char *path,
                         volatile int *cancel) {
    char url[3 * 0x300 + 128];
    static void *caa_curl; /* the Cover Art Archive's connection, kept for the covers after */
    if (kg_cover_save(album, artist, path, cancel)) return 1;
    char *body = mb_url(url, sizeof url, album, artist) ? get(url, COVER_MAX, cancel, 0) : 0;
    void *json = body ? cJSON_Parse(body) : 0,
         *list = json ? cJSON_GetObjectItem(json, "releases") : 0;
    int n = list ? cJSON_GetArraySize(list) : 0, done = 0;
    for (int i = 0; i < n && i < 4 && !done && !*cancel; ++i) {
        const char *id =
            str(cJSON_GetObjectItem(cJSON_GetArrayItem(list, i), "release-group"), "id");
        char art[0x200];
        if (!id || strlen(id) != 36 || !caa(id, art, &caa_curl)) continue;
        unsigned len = 0;
        char *img = get_bin(art, LF_COVER_MAX, cancel, 0, &len);
        if (img && len) done = lf_write(path, img, len);
        free(img);
    }
    cJSON_Delete(json);
    free(body);
    if (done || *cancel) return done;
    body = itunes_url(url, sizeof url, album, artist) ? get(url, COVER_MAX, cancel, 0) : 0;
    json = body ? cJSON_Parse(body) : 0, list = json ? cJSON_GetObjectItem(json, "results") : 0;
    n = list ? cJSON_GetArraySize(list) : 0;
    for (int i = 0; i < n && !done && !*cancel; ++i) {
        const char *art = str(cJSON_GetArrayItem(list, i), "artworkUrl100");
        unsigned len = 0;
        char *img;
        if (!art || strlen(art) >= 0x200) continue;
        memcpy(url, art, strlen(art) + 1);
        if (!itunes_art(url) || !(img = get_bin(url, LF_COVER_MAX, cancel, 0, &len))) continue;
        if (len) done = lf_write(path, img, len);
        free(img);
    }
    cJSON_Delete(json);
    free(body);
    return done;
}

/* A cover for the album already in its folder, or written into it; 1 if one was written. */
static int lf_cover(const lf_album *a, volatile int *cancel) {
    char path[0x300];
    for (unsigned i = 0; i < sizeof lf_cover_names / sizeof *lf_cover_names; ++i) {
        snprintf(path, sizeof path, "%s/%s", a->dir, lf_cover_names[i]);
        if (!access(path, 0)) return 0; /* F_OK: it has one */
    }
    snprintf(path, sizeof path, "%s/cover.jpg", a->dir);
    return lf_cover_save(a->album, a->artist, path, cancel);
}

/* The current album's or song's lyrics (album_lyrics, as Download Album Lyrics runs it). An item
 * nothing answered for (a song saved, absent or already there) counts towards the offline run, so a
 * card whose Wi-Fi went away ends the fill after two of them — as album_lyrics ends one album —
 * instead of asking about the thousands of songs left. */
static void *lf_lyrics_worker(void *unused) {
    album_lyrics(&lf_job, lf.tracks, (int)lf.tn, al_fetch);
    lf.lyric_saved += (unsigned)lf_job.saved;
    lf.unanswered = lf_job.saved || lf_job.none || lf_job.had
                        ? 0
                        : lf.unanswered + (unsigned)(lf_job.failed ? lf_job.failed : 1);
    if (lf_job.state == LJ_CARD)
        lf.stop = LF_CARD; /* the card can't be written: nothing left to do */
    lf.running = 0;
    return 0;
}

/* The album lf_step handed over: its cover, if it has none. */
static void *lf_cover_worker(void *album) {
    if (lf_cover(album, &lf.cancel)) lf.cover_written++;
    lf.running = 0;
    return 0;
}

/* The album at's tracks into lf.tracks (the UI thread's: stock's records are not the worker's to
 * touch); 1 with lf.tn set, 0 if the album has none left. */
static int cf_busy(void); /* defined below; lf_collect asks it before taking the shared list */
static int lf_collect(unsigned at) {
    int n = 0;
    if (cf_busy()) return 0; /* a page took the shared list between lf_step and here */
    void *list = ringnav_album_tracks(lf.v[at].album, &n);
    free(lf.tracks), lf.tracks = 0, lf.tn = 0;
    if (!list) return 0;
    lyr_track *t = n ? calloc((unsigned)n, sizeof *t) : 0;
    for (int i = 0; t && i < n; ++i) {
        void *s = deque_at(list, i);
        const char *path = I(s, REC_TYPE) == 8 ? P(s, REC_PATH) : 0;
        if (!path || *path != '/' || strlen(path) >= sizeof t->path || I(s, REC_CUE_START) ||
            I(s, REC_CUE_END))
            continue;
        char name[0x200];
        const char *file = P(s, REC_NAME);
        if (file && lrc_name(name, sizeof name, file))
            snprintf(t[lf.tn].shadow, sizeof t->shadow, DOWNPIC "%s", name);
        al_put(t[lf.tn].path, sizeof t->path, path);
        al_put(t[lf.tn].title, sizeof t->title, P(s, REC_TITLE));
        al_put(t[lf.tn++].artist, sizeof t->artist, P(s, REC_ARTIST));
    }
    deque_destroy(list);
    lf.tracks = t;
    return t != 0;
}

/* The albumless song at as lf.tracks' one track, as lf_collect builds an album's; 1 if it is. A
 * song has no folder of its own to be covered, so only its lyrics are fetched. */
static int lf_song_collect(unsigned at) {
    free(lf.tracks), lf.tracks = 0, lf.tn = 0;
    const lf_song *s = &lf.song[at];
    lyr_track *t = calloc(1, sizeof *t);
    if (!t) return 0;
    const char *slash = strrchr(s->path, '/');
    char name[0x200];
    if (slash && lrc_name(name, sizeof name, slash + 1))
        snprintf(t->shadow, sizeof t->shadow, DOWNPIC "%s", name);
    al_put(t->path, sizeof t->path, s->path);
    al_put(t->title, sizeof t->title, s->title);
    al_put(t->artist, sizeof t->artist, s->artist);
    lf.tracks = t, lf.tn = 1;
    return 1;
}

static void lf_clear(void) {
    for (unsigned i = 0; i < lf.n; ++i)
        free(lf.v[i].album), free(lf.v[i].artist), free(lf.v[i].dir);
    for (unsigned i = 0; i < lf.sn; ++i)
        free(lf.song[i].path), free(lf.song[i].title), free(lf.song[i].artist);
    free(lf.v), lf.v = 0;
    free(lf.song), lf.song = 0;
    free(lf.tracks), lf.tracks = 0;
    lf.n = lf.sn = lf.at = lf.tn = 0;
    lf.phase = 0, lf.cancel = 0, lf.thread = 0, lf.running = 0;
    lf.unanswered = 0, lf.stop = 0;
    lf.lyric_saved = lf.cover_written = lf.skipped = 0;
}

/* The job's end: the summary, and Cover Flow told to rebuild if a cover went in. */
extern void library_fill_close(void); /* settings.c: the fill's own screen */
static void lf_finish(void) {
    char note[96];
    int saved = (int)lf.lyric_saved, covers = (int)lf.cover_written;
    if (lf.stop == LF_CARD)
        snprintf(note, sizeof note, tr("Fill stopped (cannot write to card): lyrics %d"), saved);
    else if (lf.stop == LF_OFFLINE)
        snprintf(note, sizeof note, tr("Fill stopped (cannot reach LRCLIB): lyrics %d, covers %d"),
                 saved, covers);
    else if (lf.cancel)
        snprintf(note, sizeof note, tr("Fill stopped: lyrics %d, covers %d"), saved, covers);
    else
        snprintf(note, sizeof note, tr("Fill finished: lyrics %d, covers %d"), saved, covers);
    if (lf.cover_written) coverflow_refresh_art();
    library_fill_close(); /* the fill's own screen goes with the job */
    lf_clear();
    toast(note);
}

/* One item a pass: the finished one joined, then the next started. Runs between UI loop passes
 * (ringnav_sleep), so the worker never sees a pointer the UI thread has freed. */
/* Cover Flow, an album's songs or Albums hold stock's shared song list (staged_music): a collect
 * here would take it from under them, and the page then draws freed records (a reset). Wait a
 * frame at a time until those pages close. */
static int cf_busy(void) {
    widget_t *top = window_manager_get_top_window(window_manager());
    const char *n = top ? widget_get_prop_str(top, "name", "") : "";
    return n && (tk_str_start_with(n, "coverflow") || !tk_strcmp(n, "album_page") ||
                 !tk_strcmp(n, "artist_page") || !tk_strcmp(n, "localclass_page") ||
                 !tk_strcmp(n, "home_page"));
}
static void lf_step(void) {
    if (cf_busy()) return;
    if (lf.phase == 1 && lf.at >= lf.n)
        lf.phase = 2, lf.at = 0;
    else if (lf.phase == 2 && lf.at >= lf.n)
        lf.phase = 3, lf.at = 0;
    else if (lf.phase == 3 && lf.at >= lf.sn)
        return lf_finish();
    if (lf.phase == 1) {
        if (!lf_collect(lf.at) || !lf.tn) {
            free(lf.tracks), lf.tracks = 0, lf.tn = 0;
            ++lf.at;
            return;
        }
        memset(&lf_job, 0, sizeof lf_job);
        lf.running = 1;
        if (pthread_create(&lf.thread, 0, lf_lyrics_worker, 0)) lf.running = 0, lf.thread = 0;
        ++lf.at;
        return;
    }
    if (lf.phase == 3) {
        if (!lf_song_collect(lf.at)) {
            ++lf.at;
            return;
        }
        memset(&lf_job, 0, sizeof lf_job);
        lf.running = 1;
        if (pthread_create(&lf.thread, 0, lf_lyrics_worker, 0)) lf.running = 0, lf.thread = 0;
        ++lf.at;
        return;
    }
    lf.running = 1;
    if (pthread_create(&lf.thread, 0, lf_cover_worker, &lf.v[lf.at])) lf.running = 0, lf.thread = 0;
    ++lf.at;
}

void library_fill_tick(void) {
    if (!lf.phase) return;
    unsigned now = time_now_ms();
    if (now - lf.pulse_at >= LF_PULSE_MS)
        lf.pulse_at = now, ++lf.pulse; /* the row turns while it works */
    if (lf.running) return;
    if (lf.thread) {
        pthread_join(lf.thread, 0);
        lf.thread = 0;
        if (lf.cancel) return lf_finish();
        /* Covers ask MusicBrainz, so only the lyrics passes' silence means LRCLIB is gone. */
        if (lf.stop == LF_CARD || (lf.phase != 2 && lf.unanswered >= LJ_OFFLINE_RUN)) {
            if (!lf.stop) lf.stop = LF_OFFLINE;
            return lf_finish();
        }
    }
    lf_step();
}

int library_fill_active(void) { return lf.phase != 0; }

/* 真的在跑：phase 合法、而且两张表也在（patch 的 .bss 在加载时不一定清零，光看 phase 会把
 * 垃圾值当成在跑，点了补全就只回一句「已停止」）。 */
int library_fill_running(void) { return lf.phase >= 1 && lf.phase <= 3 && lf.v; }

void library_fill_cancel(void) { lf.cancel = 1; }

/* The spinner beside the progress, a quarter turn a frame: a row waiting on the network still shows
 * that something is going on. All four frames come from the packaged font (test/chinese.py). */
static const char *lf_spinner(void) {
    static const char *const frame[] = { "◐", "◓", "◑", "◒" };
    return frame[lf.pulse & 3];
}

/* The row's label: its name, or how far the job has got. The counts say what they count — albums
 * (张) while it walks them, songs (首) in the albumless pass — as a library's cover and song counts
 * differ tenfold; the spinner trails them. */
void library_fill_text(char *out, unsigned n) {
    if (!lf.phase) return (void)snprintf(out, n, tr("Fill Covers & Lyrics"));
    if (lf.cancel) return (void)snprintf(out, n, tr("Stopping…"));
    {
        char head[64];
        snprintf(head, sizeof head,
                 lf.phase == 3   ? tr("Single lyrics %u/%u")
                 : lf.phase == 1 ? tr("Album lyrics %u/%u")
                                 : tr("Album covers %u/%u"),
                 lf.at, lf.phase == 3 ? lf.sn : lf.n);
        snprintf(out, n, "%s %s", head, lf_spinner());
    }
}

/* Start over the whole card; 0 with nothing to do (no tagged album and no albumless song, or no
 * room for the lists). */
int library_fill_start(void) {
    if (library_fill_running()) return 1;
    /* Not running: drop whatever a load left here (patch's .bss isn't cleared by the loader) —
     * pointers as they are, not freed: they never were ours. */
    lf.v = 0, lf.song = 0, lf.tracks = 0;
    lf.n = lf.sn = lf.at = lf.tn = 0, lf.phase = 0, lf.cancel = 0, lf.running = 0;
    lf.unanswered = 0, lf.stop = 0, lf.lyric_saved = lf.cover_written = lf.skipped = 0;
    if (!(lf.v = calloc(LF_MAX, sizeof *lf.v)) ||
        !(lf.song = calloc(LF_SONG_MAX, sizeof *lf.song))) {
        lf_clear();
        return 0;
    }
    lf.n = lf.sn = lf.at = 0, lf.cancel = 0, lf.lyric_saved = lf.cover_written = 0;
    int a_ok = ringnav_fill_albums(lf_take, 0), s_ok = ringnav_fill_songs(lf_song_take, 0);
    lf.diag = (a_ok ? 0 : 1) | (s_ok ? 0 : 2);
    if (!lf.n && !lf.sn) {
        lf_clear();
        return 0;
    }
    if (lf.n == LF_MAX || lf.sn == LF_SONG_MAX) lf.skipped = 1; /* as many as the lists hold */
    lf.phase = lf.n ? 1 : 3;
    return 1;
}

/* Smart Wi-Fi (smart_wifi.c smart_needed): Download Album Lyrics running keeps the radio on. */
int album_lyrics_busy(void) { return al.running; }

/* kugou_obtaincover(keyword), online_coverthd's first source, then com163's and Baidu's: each adds
 * image URLs to stock's list (online_addcoverlist), which the page downloads and shows. 中文版：
 * 酷狗优先（中文曲库它最全），找不到再用 MusicBrainz / iTunes 补充。 */
extern void stock_kugoucover_trampoline(const char *keyword);
void ringnav_cover_search(const char *keyword) {
    stock_kugoucover_trampoline(keyword);
    covers();
}
#endif
