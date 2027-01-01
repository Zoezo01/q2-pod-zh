/* Tag reads and tag text: toolsGetMusicInfo (the library scan and the player), a card app's song's
 * tags and a CUE track's, GBK or Latin-1 tag text, CUE sheet text and the folder scan's refresh. */
#include "navigation.h"

extern int stock_music_info_trampoline(int, char *, const char *);
extern void stock_tag_text_trampoline(int, const char *, char *, char *, int);

/* toolsGetMusicInfo's genre strcpy (GENRE_COPY): TagLib joins multi-value genres with " / ",
 * but style has only 0x80 bytes before name. Keep whole entries that fit, or as many whole
 * characters of an oversized first one as fit 0x7f bytes; the tag file is untouched.
 * ponytail: only " / " is an entry boundary, so one value joined with ";" or "//" is cut at 127
 * bytes, and an empty first entry before an oversized one stores an empty genre. */
char *ringnav_genre_copy(char *dst, const char *joined) {
    const char *entry = joined;
    unsigned keep = 0;
    for (;;) {
        const char *end = entry;
        while (*end && (end[0] != ' ' || end[1] != '/' || end[2] != ' ')) ++end;
        unsigned n = end - joined;
        if (n > 0x7f) {
            if (entry == joined) keep = 0x7f;
            break;
        }
        keep = n;
        if (!*end) break;
        entry = end + 3;
    }
    while (keep && (joined[keep] & 0xc0) == 0x80) --keep; /* not inside a UTF-8 character */
    memcpy(dst, joined, keep);
    dst[keep] = 0;
    return dst;
}

/* The crash log's records (docs/boot.md), for a library scan's tag reads and Coverflow's art build:
 * file holds the path in progress, and every `every`th call appends "<count> <VmRSS kB> <path>" to
 * log, which each demo starts afresh and stops past CRASH_NOTE_MAX bytes, so an OOM kill names the
 * file and shows whether demo grew. n is the caller's {calls, bytes logged}. tmpfs, no locks: a
 * thread racing on n only shifts a line. */
#define CRASH_NOTE_MAX 65536
void crash_note(const char *path, const char *file, const char *log, unsigned every, unsigned *n) {
    int fd = open(file, 0x80301, 0644); /* O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC */
    if (fd >= 0) write(fd, path, strlen(path)), write(fd, "\n", 1), close(fd);
    if (++n[0] % every || n[1] >= CRASH_NOTE_MAX) return;
    char m[64], line[600];
    unsigned pages = 0;
    fd = open("/proc/self/statm", 0x80000); /* O_RDONLY | O_CLOEXEC: "size resident ..." in pages */
    int got = fd < 0 ? 0 : read(fd, m, sizeof m - 1);
    if (fd >= 0) close(fd);
    m[got > 0 ? got : 0] = 0;
    const char *p = m;
    while (*p && *p != ' ') ++p;
    while (*p == ' ') ++p;
    while (*p >= '0' && *p <= '9') pages = pages * 10 + (*p++ - '0');
    /* O_WRONLY | O_CREAT | O_CLOEXEC, and O_APPEND, or O_TRUNC for this demo's first line */
    fd = open(log, n[1] ? 0x80109 : 0x80301, 0644);
    if (fd < 0) return;
    int len = snprintf(line, sizeof line, "%u %u %.500s\n", n[0], pages * 4, path);
    if (write(fd, line, len) == len) n[1] += len;
    close(fd);
}
static unsigned scan_counts[2];

/* toolsGetMusicInfo's TagLib branch (0x5dcc8c-0x5dd0d8) for an Ogg file whose comment header is
 * over OGG_TAGS_MAX, from xiph.c's fields: each text field through stock's toolsFixId3ErrorCode as
 * libtag_c's pair of copies (Latin-1, UTF-8) and isLatin1 would reach it, then strcpy'd (the genre
 * through GENRE_COPY's ringnav_genre_copy); year, track() split into disc (high half, +0x684) and
 * track (+0x688), mqaflag into +0x68c's 0x100 bit; with a, the audio properties' sample rate and 16
 * bits. A header TagLib would find no tag in leaves info as stock does. */
static int ogg_music_info(int a, char *info, const char *path) {
    static const unsigned short at[] = { 0x280, 0x100, 0, 0x200, 0x480, MUSIC_INFO_ALBUM_ARTIST };
    xiph_tags t;
    if (!ogg_tags(path, &t)) return 0;
    for (unsigned k = 0; t.kind && k < sizeof at / sizeof *at; k++) {
        char latin1[XIPH_TEXT] = { 0 }, out[0x100] = { 0 }; /* utf8_latin1 ends no invalid text */
        int latin = utf8_latin1(t.text[k], latin1) == 2;
        toolsFixId3ErrorCode(latin, latin1, t.text[k], out, k + 1);
        if (at[k] == 0x200)
            ringnav_genre_copy(info + at[k], out);
        else
            memcpy(info + at[k], out, strlen(out) + 1);
    }
    if (t.kind) {
        unsigned track = (unsigned)t.disc << 16 | (unsigned)t.track;
        I(info, 0x680) = t.year, I(info, 0x684) = track >> 16, I(info, 0x688) = track & 0xffff;
        I(info, 0x68c) |= t.mqa << 8;
        if (a) I(info, 0x690) = t.rate, I(info, 0x68c) |= 16;
    }
    return 1;
}

#define TAGGED(info) ((info)[0] || (info)[0x100] || (info)[0x280]) /* album, artist or title */
/* toolsGetMusicInfo (the library scan and the player's tag reads): crash_note first, an Ogg file
 * with an oversized comment header read by ogg_music_info, then an empty album artist falls back
 * to flac_album_artist. A change in what it answers for a file raises library_scan.c's
 * SCAN_VERSION. */
int ringnav_music_info(int a, char *info, const char *path) {
    if (path) crash_note(path, "/tmp/q2-scan-file", "/tmp/q2-scan.log", 500, scan_counts);
    if (path && ogg_music_info(a, info, path)) {
        if (a && !TAGGED(info)) scan_untagged();
        return 1;
    }
    int r = stock_music_info_trampoline(a, info, path);
    if (path && !info[MUSIC_INFO_ALBUM_ARTIST])
        flac_album_artist(path, info + MUSIC_INFO_ALBUM_ARTIST);
    if (a && (r != 1 || !TAGGED(info))) scan_untagged();
    return r;
}
/* toolsGetMusicInfo's taglib_tag_year(tag) (TAG_YEAR in tools/build.py), file its TagLib file:
 * TagLib's year() keeps a DATE of 2022-05-10 as 2022, so the library's year column holds
 * tag_date's 20220510 instead. Its first four digits still read as the year (SONG_YEAR); the
 * full date orders one year's albums (ALBUM_DATE). The property call as lyrics.c finds it. */
unsigned ringnav_tag_year(void *tag, void *file) {
    unsigned year = taglib_tag_year(tag), at = (unsigned)I(TAGLIB_NEW_GOT, 0), lib, date;
    if (at == (unsigned)taglib_file_new) return year; /* an unbound entry still holds demo's stub */
    lib = at - TAGLIB_FILE_NEW;
    char **v = ((char **(*)(void *, const char *))(lib + TAGLIB_PROPERTY_GET))(file, "DATE");
    date = v && *v ? tag_date(*v) : 0;
    if (v) ((void (*)(char **))(lib + TAGLIB_PROPERTY_FREE))(v);
    return date ? date : year;
}
/* A card app's song (its folder's listing, or an .m3u, reads no tags) in a library queue: stock
 * parses only a folder play's file (player_get_id3info, MCL_TYPE 1) and copies any other queue's
 * record, so its title was its file's name and its artist Unknown. As it starts, the playing
 * record and the parsed tags take its file's, read as the library scan reads them
 * (toolsGetMusicInfo): title, artist, album, album artist, track and disc. A record with an album
 * is left, so a card app's song is read once a queue (a card song without an album tag, played from
 * a list, at each start, as stock reads every folder play's); one without tags keeps its record's,
 * and a CUE track its sheet's (ringnav_id3_path). ponytail: Up Next and an app's lists show the
 * songs not yet played by their file names, and an app's list has no Go to rows (Now Playing's
 * has). */
static void card_tags(char *id3, const char *path) {
    static const unsigned from[] = { 0x280, 0x100, 0, MUSIC_INFO_ALBUM_ARTIST };
    static const unsigned to[] = { REC_TITLE, REC_ARTIST, REC_ALBUM, REC_ALBUM_ARTIST };
    unsigned pos, n;
    void *r = queue_now(&pos, &n);
    const char *album = r ? P(r, REC_ALBUM) : 0;
    char info[0x698] = { 0 };
    if (I(MCL_TYPE, 0) == 1 || mclGetCueFlag() || !r || !P(r, REC_PATH) ||
        strcmp(P(r, REC_PATH), path) || (album && *album) ||
        !tk_str_start_with(path, "/mnt/mmc/") || toolsGetMusicInfo(0, info, path) != 1)
        return;
    for (unsigned k = 0; k < sizeof to / sizeof *to; k++) {
        char *t, **field = (char **)((char *)r + to[k]);
        info[from[k] + 0xff] = 0;
        if (!info[from[k]] || !(t = strdup(info + from[k]))) continue;
        free(*field), *field = t;
        tk_snprintf(id3 + ID3_ALBUM + from[k], 0x100, "%s", t);
    }
    /* stock's layout, as ogg_music_info fills it: the disc at +0x684, the track at +0x688 */
    if (I(info, 0x688) > 0) I(r, REC_TRACK) = I(info, 0x688);
    if (I(info, 0x684) > 0) I(r, REC_DISC) = I(info, 0x684);
}
/* player_get_id3info's copy of the parsed path (ID3_PATH in tools/build.py), after the tags and
 * before Now Playing's lines. A CUE track's tags are its record's, the stock parser's TITLE and
 * PERFORMER (the track's, else the sheet's); a sheet without them takes the file's (issue #59).
 * ponytail: the playing track only; the database keeps the sheet's empty fields for Library. */
char *ringnav_id3_path(char *id3, const char *path) {
    static const int fields[] = { ID3_ALBUM, ID3_ARTIST, ID3_ALBUM_ARTIST };
    if (mclGetCueFlag() && (!id3[ID3_ALBUM] || !id3[ID3_ARTIST] || !id3[ID3_ALBUM_ARTIST])) {
        char info[0x698] = { 0 };
        if (toolsGetMusicInfo(0, info, path) == 1)
            for (unsigned i = 0; i < sizeof fields / sizeof *fields; i++) {
                char *f = id3 + fields[i];
                if (*f) continue;
                tk_snprintf(f, 0x100, "%s", info + fields[i] - ID3_ALBUM);
                toolsTrimLeft(f); /* as stock did to its fields before this copy */
            }
    }
    card_tags(id3, path);
    /* last: now_tag and marked_empty read a matching path as the tags being complete */
    tk_snprintf(id3, 0x400, "%s", path); /* +0x400: the CUE start */
    return id3;
}
/* The library scan's folder walk (SCAN_DIRS in tools/build.py): its first exclusion, strcmp(name,
 * "."), here skips every hidden folder, as Folder view's list does, so a card app's own
 * (q2-deezer's stream cache in .deezer/stream) never joins the Library. */
int ringnav_scan_dir(const char *name, const char *dot) {
    return name[0] == '.' ? 0 : strcmp(name, dot);
}

static int ascii_letter(unsigned c) { return (c | 32) >= 'a' && (c | 32) <= 'z'; }

/* Whether s reads as GBK rather than Latin-1 or Windows-1252: not UTF-8, and every byte from 0x80
 * a two-byte character's, lead 0x81-0xFE then trail 0x80-0xFE, none of them between two ASCII
 * letters. Western text has an accented letter beside an ASCII one ("mú-s-ica" is FA 73), or a
 * pair inside a word ("Can-çã-o", "Beyonc-é’-s"); Chinese text runs of high-byte pairs. ponytail: a
 * GBK character with an ASCII-range trail (0x40-0x7E, rarer GBK/3-4 ones), or one alone inside a
 * Latin word, reads as Latin-1, and accented pairs at a word's edge only ("ñó" alone) as GBK; a
 * real charset guesser if either shows up. */
static int gbk_text(const char *s) {
    int high = 0;
    for (const unsigned char *p = (const unsigned char *)s; *p; ++p) {
        if (*p < 0x80) continue;
        if (*p == 0x80 || *p == 0xff || p[1] < 0x80 || p[1] == 0xff ||
            (p > (const unsigned char *)s && ascii_letter(p[-1]) && ascii_letter(p[2])))
            return 0;
        high = 1, ++p;
    }
    return high && !utf8_text(s);
}

/* U+3099 or U+309A, the marks a Mac's file names and some tags keep apart from their kana. */
static inline __attribute__((always_inline)) int kana_mark(const unsigned char *p) {
    return p[0] == 0xe3 && p[1] == 0x82 && (unsigned)(p[2] - 0x99) < 2;
}

/* The kana before o with mark n (1 U+3099, 2 U+309A) as the one letter Unicode has for the pair
 * (NFC), in place; 0, nothing written, for a pair it has none for. V1.39 added n to the last byte
 * whatever it was: right for most kana, but U+30BF (E3 82 BF) became E3 82 C0, which isn't UTF-8,
 * and U+30A6 another kana. */
static int kana_voice(unsigned char *o, unsigned n) {
    if (o[-3] != 0xe3) return 0;
    unsigned c = (o[-2] & 63u) << 6 | (o[-1] & 63u); /* past U+3000 */
    unsigned k = c - (c > 0xa0 ? 0xa0 : 0x40);       /* katakana's rows are hiragana's */
    int ha = k >= 0x2f && k <= 0x3b && k % 3 == 2;   /* the ha row, which takes either mark */
    if (!ha && n != 1) return 0;
    if (ha)
        c += n;
    else if ((k >= 0x0b && k <= 0x21 && k & 1) || k == 0x24 || k == 0x26 || k == 0x28 || k == 0x5d)
        c += 1;      /* ka to chi, tsu, te, to and the repeat mark */
    else if (k == 6) /* u */
        c += 0x4e;
    else if (c >= 0xef && c <= 0xf2) /* katakana wa to wo */
        c += 8;
    else
        return 0;
    o[-2] = (unsigned char)(0x80 | c >> 6), o[-1] = (unsigned char)(0x80 | (c & 63));
    return 1;
}

/* The writable tag or display name, never the directory entry. Leave an unmarked string alone.
 * After the first mark, close every gap in the same forward pass. A mark that no kana before it
 * takes stays, so UTF-8 stays UTF-8. */
void ringnav_kana(char *text) {
    unsigned char *p = (unsigned char *)text;
    while (*p && !kana_mark(p)) ++p;
    if (!*p) return;
    unsigned char *out = p;
    while (*p)
        if (kana_mark(p) && out - (unsigned char *)text >= 3 && kana_voice(out, p[2] - 0x98u))
            p += 3;
        else
            *out++ = *p++;
    *out = 0;
}

/* toolsFixId3ErrorCode allocates two copies and converts to UTF-8 and back even when it will
 * keep TagLib's UTF-8. Only plausible GBK needs stock's length and round-trip checks. Keep its
 * in-place kana composition and 256-byte copy on the direct path too. */
void ringnav_tag_text(int latin, const char *latin1, char *utf8, char *out, int field) {
    if (!latin1 || !utf8) return;
    if (latin && gbk_text(latin1)) {
        stock_tag_text_trampoline(latin, latin1, utf8, out, field);
        return;
    }
    if (!latin) ringnav_kana(utf8);
    snprintf(out, 0x100, "%s", utf8);
}

/* The CUE sheet parser's fields (CUE_TEXT in tools/build.py), up to 500 bytes each in buffers of
 * 512 or more: stock took any field that wasn't Chinese UTF-8 for GBK ("Café" became Chinese).
 * UTF-8 stays as it is, GBK (gbk_text) goes through stock's conversion as before; anything else is
 * Windows-1252, the code page Western rippers write, re-encoded as UTF-8 in place and cut at a
 * whole character to 511 bytes. Stock's returned 1 for kept text; so does this. */
int ringnav_cue_text(char *s, const char *to, const char *from) {
    if (!s || utf8_text(s)) return 1;
    /* stock's conversion writes back over s unbounded: GBK grows by half as UTF-8, so 340 bytes at
     * most fill the 512; a longer field reads as Windows-1252 */
    if (strlen(s) <= 340 && gbk_text(s))
        return ((int (*)(char *, const char *, const char *))0x5d37ec)(s, to, from);
    static const unsigned short cp1252[32] = {
        0x20ac, '?',    0x201a, 0x0192, 0x201e, 0x2026, 0x2020, 0x2021, 0x02c6, 0x2030, 0x0160,
        0x2039, 0x0152, '?',    0x017d, '?',    '?',    0x2018, 0x2019, 0x201c, 0x201d, 0x2022,
        0x2013, 0x2014, 0x02dc, 0x2122, 0x0161, 0x203a, 0x0153, '?',    0x017e, 0x0178
    };
    char out[512];
    unsigned n = 0;
    for (const unsigned char *p = (const unsigned char *)s; *p; ++p) {
        unsigned c = *p >= 0x80 && *p < 0xa0 ? cp1252[*p - 0x80] : *p, k = c < 0x80    ? 1
                                                                           : c < 0x800 ? 2
                                                                                       : 3;
        if (n + k >= sizeof out) break;
        if (k == 1)
            out[n++] = (char)c;
        else if (k == 2)
            out[n++] = (char)(0xc0 | c >> 6), out[n++] = (char)(0x80 | (c & 63));
        else
            out[n++] = (char)(0xe0 | c >> 12), out[n++] = (char)(0x80 | (c >> 6 & 63)),
            out[n++] = (char)(0x80 | (c & 63));
    }
    out[n] = 0;
    memcpy(s, out, n + 1);
    return 1;
}

/* Stock's toolsReplceQuote doubles apostrophes inside a field before formatting SQL. It called
 * strlen for every byte and cleared two 1050-byte copies even for a field without a quote.
 * Count once, then expand backwards in the caller's buffer (QUOTE_SIZES in tools/build.py).
 * Stock ignores the return, so leave an empty field if it won't fit, never a partial path. */
int ringnav_db_quote(char *s, unsigned cap) {
    unsigned n = 0, extra = 0;
    while (n < cap && s[n]) extra += s[n++] == '\'';
    if (n + extra >= cap) {
        if (cap) s[0] = 0;
        return 0;
    }
    if (!extra) return 1;
    unsigned end = n + extra;
    s[end] = 0;
    while (end > n) {
        char c = s[--n];
        s[--end] = c;
        if (c == '\'') s[--end] = c;
    }
    return 1;
}

/* The library's lookups by name copied it with strcpy into a field of 300 bytes on their stack, a
 * genre's 150 (QUOTE_SIZES in tools/build.py). SyncLink's phone sends such names, of any length:
 * one with no room leaves the field empty, as ringnav_db_quote does. */
static void name_copy(char *field, const char *name, unsigned cap) {
    unsigned n = 0;
    while (name && n < cap && name[n]) ++n;
    if (name && n < cap)
        memcpy(field, name, n + 1);
    else
        field[0] = 0;
}
void ringnav_name_300(char *field, const char *name) { name_copy(field, name, 300); }
void ringnav_name_150(char *field, const char *name) { name_copy(field, name, 150); }

/* Quote bounded scanner paths/tags into one UPDATE; never execute a truncated statement. */
int scan_quote(char *sql, unsigned cap, unsigned *n, const char *s) {
    if (*n + 3 >= cap) return 0;
    sql[(*n)++] = '\'';
    for (; s && *s; ++s) {
        if (*n + 3 >= cap) return 0;
        if (*s == '\'') sql[(*n)++] = '\'';
        sql[(*n)++] = *s;
    }
    sql[(*n)++] = '\'';
    sql[*n] = 0;
    return 1;
}
/* Only toolsLoadAllFile's duplicate check calls this: Update Library's songs are library_scan.c's
 * to answer. For a folder scan, keep the row's ID, CUE bounds, creation time and library count, so
 * saved queues/favourites still refer to the same song. */
int ringnav_scan_refresh(void *row, const char *table, int type) {
    int songs = table && !strcmp(table, "songtable"), known = songs ? scan_known(row) : -1;
    if (known >= 0) return known;
    int exists = toolsCheckItemExist(row, table, type);
    if (exists && songs) tags_refresh(row, 0);
    return exists;
}
/* Stock returns success even when TagLib cannot open/read a tag; keep the old tags then. An
 * oversized Ogg header is xiph.c's to read (ogg_music_info), not TagLib's. */
static int tags_valid(const char *path) {
    xiph_tags t;
    if (ogg_tags(path, &t)) return t.kind;
    void *file = taglib_file_new(path, 0);
    int valid = file && taglib_file_tag(file);
    if (file) taglib_file_free(file);
    return valid;
}
/* The row's tags read again: 1 when its UPDATE ran. id 0 is a folder scan's, its row found as stock
 * finds it. Update Library's names the row, whose creation time, depth and rate follow too, as a
 * full scan's would. */
int tags_refresh(void *row, unsigned id) {
    const char *path = P(row, REC_PATH), *name = P(row, REC_NAME);
    if (!path || !name) return 0;
    char info[0x698] = { 0 }, sql[8192];
    int cue = I(row, REC_CUE_START) || I(row, REC_CUE_END);
    if (!cue) {
        /* A folder scan's row reads tags without the audio-properties probe; an Update Library's
         * row takes its depth and rate, as its insert does. A read that gives no tags is checked
         * once more by TagLib: a card pulled since the first look keeps the row as it is. */
        if (!tags_valid(path) || toolsGetMusicInfo(id != 0, info, path) != 1 ||
            (!TAGGED(info) && !tags_valid(path)))
            return 0;
    }
    static const char *const fields[] = { "album", "songer",   "style",
                                          "name",  "composer", "albumsonger" };
    static const unsigned offsets[] = { 0, 0x100, 0x200, 0x280, 0x480, 0x580 };
    static const unsigned records[] = { REC_ALBUM, REC_ARTIST, 0x1c,
                                        REC_TITLE, 0x20,       REC_ALBUM_ARTIST };
    unsigned n = tk_snprintf(sql, sizeof sql, "update songtable set ");
    for (unsigned i = 0; i < sizeof fields / sizeof *fields; ++i) {
        n += tk_snprintf(sql + n, sizeof sql - n, "%s%s=", i ? "," : "", fields[i]);
        if (n >= sizeof sql ||
            !scan_quote(sql, sizeof sql, &n, cue ? P(row, records[i]) : info + offsets[i]))
            return 0;
    }
    /* Stock indexes the trimmed title's pinyin initial, falling back to the filename. */
    char title[128] = "", key[128] = "";
    tk_snprintf(title, 31, "%s",
                cue && P(row, REC_TITLE) ? (char *)P(row, REC_TITLE) : info + 0x280);
    toolsTrimLeft(title);
    toolsTrimRight(title);
    if (!*title || !strcmp(title, "(null)")) tk_snprintf(title, 31, "%s", name);
    toolsHanziToPinyin(title, key);
    unsigned initial = (unsigned char)*key;
    if (initial >= 'a' && initial <= 'z') initial -= 'a' - 'A';
    initial = initial >= 'A' && initial <= 'Z'   ? initial
              : initial >= '0' && initial <= '9' ? '*'
                                                 : '#';
    n += tk_snprintf(sql + n, sizeof sql - n, ",Initial=%u,year=%d,track=%d,cd_num=%d", initial,
                     cue ? I(row, 0x30) : I(info, 0x680), cue ? I(row, REC_TRACK) : I(info, 0x688),
                     cue ? I(row, REC_DISC) : I(info, 0x684));
    if (n >= sizeof sql) return 0;
    if (id) {
        n += tk_snprintf(sql + n, sizeof sql - n, ",time_create=%d", I(row, REC_CREATED));
        if (n < sizeof sql)
            n += cue ? tk_snprintf(sql + n, sizeof sql - n, ",filename=")
                     : tk_snprintf(sql + n, sizeof sql - n, ",bitdepth=%d,samprate=%d",
                                   I(info, 0x68c), I(info, 0x690));
        /* a CUE track's name is its title */
        if (cue && (n >= sizeof sql || !scan_quote(sql, sizeof sql, &n, name))) return 0;
        if (n < sizeof sql) n += tk_snprintf(sql + n, sizeof sql - n, " where id=%u", id);
        return n < sizeof sql && scan_write(sql);
    }
    n += tk_snprintf(sql + n, sizeof sql - n, " where filename=");
    if (n >= sizeof sql || !scan_quote(sql, sizeof sql, &n, name)) return 0;
    n += tk_snprintf(sql + n, sizeof sql - n, " and fileurl=");
    if (n >= sizeof sql || !scan_quote(sql, sizeof sql, &n, path)) return 0;
    n += tk_snprintf(sql + n, sizeof sql - n, " and time=%d and time_end=%d", I(row, REC_CUE_START),
                     I(row, REC_CUE_END));
    return n < sizeof sql && scan_write(sql); /* scanSpecFolder commits the last of them */
}
