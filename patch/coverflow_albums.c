/* The albums: the library's queries, their order and letters, copies, and an artist's guests. */
#include "coverflow.h"

/* An album's artist as Artists sets it: with Album Artist (artist_type 1), its album artist tag
 * when set, so a compilation reads "Various Artists" or its compiler, not its last track's artist.
 */
const char *cover_artist(void *r) {
    const char *aa = P(r, REC_ALBUM_ARTIST);
    return I(artist_type, 0) == 1 && aa && *aa ? aa : P(r, REC_ARTIST);
}

/* The Year sort's years, 0 undated, album by album as years_of (the library's sorted() list) has
 * them. */
static unsigned short *years;
static void *years_of;
void drop_albums(void) {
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
/* All 22 aligned words, including padding and owned pointers. The unroll limit
 * above the word count lets clang emit straight loads and stores at -Oz. */
typedef unsigned song_word __attribute__((may_alias));
void song_copy_words(void *dst, const void *src) {
    song_word *to = dst;
    const song_word *from = src;
#pragma GCC unroll 32
    for (unsigned k = 0; k < REC_SIZE / 4; ++k) to[k] = from[k];
}
void song_exchange(void *x, void *y) {
    if (x == y) return;
    song_word *a = x, *b = y;
#pragma GCC unroll 32
    for (unsigned k = 0; k < REC_SIZE / 4; ++k) {
        unsigned w = a[k];
        a[k] = b[k];
        b[k] = w;
    }
}

/* Each stSongInfo owns its strings. Move a kept row into the first gap and leave the
 * rejected one in its place for deque_pop_back to free after the pass. */
void *song_swap(void *list, unsigned at, void *row) {
    void *dst = deque_at(list, at);
    song_exchange(dst, row);
    return dst;
}
/* Move each row to its one-based destination. The list never grows, so the same
 * slot holds each displaced row until its cycle is complete. */
void songs_order(void *list, unsigned *to, unsigned n) {
    for (unsigned i = 0; i < n; ++i) {
        if (to[i] == i + 1) continue;
        void *slot = deque_at(list, i);
        do {
            unsigned j = to[i] - 1;
            song_swap(list, j, slot);
            to[i] = to[j];
            to[j] = j + 1;
        } while (to[i] != i + 1);
    }
}
/* A stock library query's rows (staged_into) in a deque of their own, *count its result. */
void *staged(int (*query)(void *), void *arg, int *count) {
    void *out = song_list();
    *count = staged_into(out, query, arg);
    return out;
}

/* getAllAlbum, as load_localclass_list 0xf003 runs it, or the album's getMusicByAlbum, as its row
 * opens it. Stock order, including the trailing "Unknown Album" (id -1) row. */
int albums(void *album) {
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
/* Albums apart, as split_rows groups them: the name, then the album artist, else the folder (disc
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
/* fnv of s, ASCII case aside; tag_split.c's too. */
unsigned fnv_lower(unsigned h, const char *s) {
    for (; s && *s; ++s) {
        unsigned char c = (unsigned char)*s;
        c += (unsigned char)((unsigned)(c - 'A') < 26u) * 32;
        h = (h ^ c) * 16777619u; /* fnv's step */
    }
    return h * 16777619u;
}
/* album_id from the album, album artist and path alone; playlist_art.c's and playback.c's too. */
unsigned album_ident(const char *x, const char *y, const char *p) {
    unsigned h = fnv_lower(FNV_SEED, x);
    p = p ? p : "";
    h = x && *x && y && *y ? fnv_lower(h, y)
                           : hash_bytes(h, (const unsigned char *)p, album_dir(p, 1)) * 16777619u;
    return h | !h;
}
/* r's album as album_cmp tells it apart, hashed for ratings.c's album ratings: the name and the
 * album artist, else the folder (disc folders as one), ASCII case aside but the folder's; the
 * Unknown card is one album. Never 0. */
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

#define ALBUM_SQL "select id,album,songer," ALBUM_TRACK ",albumsonger from songtable" ALBUM_GROUP
/* Keep every group's place. A NULL minimum means none of its tracks is music, but its bare
 * fileurl still tells split_rows which disc folders belong together. The scope markers' COLLATE
 * NOCASE inside the CASE would otherwise fold case in the path tie-break too. */
#define COVER_SQL                                                                                  \
    "select id,album,songer,substr(min(case when " MUSIC_WHERE " then " ALBUM_TRACK_KEY            \
    " end collate binary),9),albumsonger,fileurl from songtable" ALBUM_GROUP
#define MUSIC_ALBUM_SQL                                                                            \
    "select case when ifnull(album,'')='' then -1 else id end,"                                    \
    "case when ifnull(album,'')='' then 'Unknown Album' else album end,"                           \
    "songer," ALBUM_TRACK ",albumsonger from songtable where " MUSIC_WHERE ALBUM_GROUP
#define SORT_SQL ALBUM_SQL " order by "
/* ALBUM_SQL with each album's year after, by date, undated last. */
#define YEAR_SQL                                                                                   \
    "select id,album,songer," ALBUM_TRACK ",albumsonger," ALBUM_YEAR " from songtable" ALBUM_GROUP \
    " order by " ALBUM_YEAR "=0," ALBUM_DATE
/* Albums by year, Playback settings' Year order (settings.c): newest or oldest first, undated
 * last. */
static const char *year_sql(void) {
    return pod_value(POD_YEAR_OLD) ? YEAR_SQL ",album COLLATE NOCASE"
                                   : YEAR_SQL " desc,album COLLATE NOCASE";
}
extern void album_plays(int (*album_of)(void *), unsigned *sum);
#define ARTIST_KEY 96

/* Unicode 16.0.0 number, punctuation and separator ranges, each its first character and how many
 * follow it (fewer than 256) in one word. */
#define MISC(first, last) ((first) << 8 | ((last) - (first)))
static const unsigned initial_misc[] = {
    /* clang-format off */
    MISC(0xa0, 0xa1),
    MISC(0xa7, 0xa7),
    MISC(0xab, 0xab),
    MISC(0xb2, 0xb3),
    MISC(0xb6, 0xb7),
    MISC(0xb9, 0xb9),
    MISC(0xbb, 0xbf),
    MISC(0x37e, 0x37e),
    MISC(0x387, 0x387),
    MISC(0x55a, 0x55f),
    MISC(0x589, 0x58a),
    MISC(0x5be, 0x5be),
    MISC(0x5c0, 0x5c0),
    MISC(0x5c3, 0x5c3),
    MISC(0x5c6, 0x5c6),
    MISC(0x5f3, 0x5f4),
    MISC(0x609, 0x60a),
    MISC(0x60c, 0x60d),
    MISC(0x61b, 0x61b),
    MISC(0x61d, 0x61f),
    MISC(0x660, 0x66d),
    MISC(0x6d4, 0x6d4),
    MISC(0x6f0, 0x6f9),
    MISC(0x700, 0x70d),
    MISC(0x7c0, 0x7c9),
    MISC(0x7f7, 0x7f9),
    MISC(0x830, 0x83e),
    MISC(0x85e, 0x85e),
    MISC(0x964, 0x970),
    MISC(0x9e6, 0x9ef),
    MISC(0x9f4, 0x9f9),
    MISC(0x9fd, 0x9fd),
    MISC(0xa66, 0xa6f),
    MISC(0xa76, 0xa76),
    MISC(0xae6, 0xaf0),
    MISC(0xb66, 0xb6f),
    MISC(0xb72, 0xb77),
    MISC(0xbe6, 0xbf2),
    MISC(0xc66, 0xc6f),
    MISC(0xc77, 0xc7e),
    MISC(0xc84, 0xc84),
    MISC(0xce6, 0xcef),
    MISC(0xd58, 0xd5e),
    MISC(0xd66, 0xd78),
    MISC(0xde6, 0xdef),
    MISC(0xdf4, 0xdf4),
    MISC(0xe4f, 0xe5b),
    MISC(0xed0, 0xed9),
    MISC(0xf04, 0xf12),
    MISC(0xf14, 0xf14),
    MISC(0xf20, 0xf33),
    MISC(0xf3a, 0xf3d),
    MISC(0xf85, 0xf85),
    MISC(0xfd0, 0xfd4),
    MISC(0xfd9, 0xfda),
    MISC(0x1040, 0x104f),
    MISC(0x1090, 0x1099),
    MISC(0x10fb, 0x10fb),
    MISC(0x1360, 0x137c),
    MISC(0x1400, 0x1400),
    MISC(0x166e, 0x166e),
    MISC(0x1680, 0x1680),
    MISC(0x169b, 0x169c),
    MISC(0x16eb, 0x16f0),
    MISC(0x1735, 0x1736),
    MISC(0x17d4, 0x17d6),
    MISC(0x17d8, 0x17da),
    MISC(0x17e0, 0x17e9),
    MISC(0x17f0, 0x17f9),
    MISC(0x1800, 0x180a),
    MISC(0x1810, 0x1819),
    MISC(0x1944, 0x194f),
    MISC(0x19d0, 0x19da),
    MISC(0x1a1e, 0x1a1f),
    MISC(0x1a80, 0x1a89),
    MISC(0x1a90, 0x1a99),
    MISC(0x1aa0, 0x1aa6),
    MISC(0x1aa8, 0x1aad),
    MISC(0x1b4e, 0x1b60),
    MISC(0x1b7d, 0x1b7f),
    MISC(0x1bb0, 0x1bb9),
    MISC(0x1bfc, 0x1bff),
    MISC(0x1c3b, 0x1c49),
    MISC(0x1c50, 0x1c59),
    MISC(0x1c7e, 0x1c7f),
    MISC(0x1cc0, 0x1cc7),
    MISC(0x1cd3, 0x1cd3),
    MISC(0x2000, 0x200a),
    MISC(0x2010, 0x2029),
    MISC(0x202f, 0x2043),
    MISC(0x2045, 0x2051),
    MISC(0x2053, 0x205f),
    MISC(0x2070, 0x2070),
    MISC(0x2074, 0x2079),
    MISC(0x207d, 0x207e),
    MISC(0x2080, 0x2089),
    MISC(0x208d, 0x208e),
    MISC(0x2150, 0x2182),
    MISC(0x2185, 0x2189),
    MISC(0x2308, 0x230b),
    MISC(0x2329, 0x232a),
    MISC(0x2460, 0x249b),
    MISC(0x24ea, 0x24ff),
    MISC(0x2768, 0x2793),
    MISC(0x27c5, 0x27c6),
    MISC(0x27e6, 0x27ef),
    MISC(0x2983, 0x2998),
    MISC(0x29d8, 0x29db),
    MISC(0x29fc, 0x29fd),
    MISC(0x2cf9, 0x2cff),
    MISC(0x2d70, 0x2d70),
    MISC(0x2e00, 0x2e2e),
    MISC(0x2e30, 0x2e4f),
    MISC(0x2e52, 0x2e5d),
    MISC(0x3000, 0x3003),
    MISC(0x3007, 0x3011),
    MISC(0x3014, 0x301f),
    MISC(0x3021, 0x3029),
    MISC(0x3030, 0x3030),
    MISC(0x3038, 0x303a),
    MISC(0x303d, 0x303d),
    MISC(0x30a0, 0x30a0),
    MISC(0x30fb, 0x30fb),
    MISC(0x3192, 0x3195),
    MISC(0x3220, 0x3229),
    MISC(0x3248, 0x324f),
    MISC(0x3251, 0x325f),
    MISC(0x3280, 0x3289),
    MISC(0x32b1, 0x32bf),
    MISC(0xa4fe, 0xa4ff),
    MISC(0xa60d, 0xa60f),
    MISC(0xa620, 0xa629),
    MISC(0xa673, 0xa673),
    MISC(0xa67e, 0xa67e),
    MISC(0xa6e6, 0xa6ef),
    MISC(0xa6f2, 0xa6f7),
    MISC(0xa830, 0xa835),
    MISC(0xa874, 0xa877),
    MISC(0xa8ce, 0xa8d9),
    MISC(0xa8f8, 0xa8fa),
    MISC(0xa8fc, 0xa8fc),
    MISC(0xa900, 0xa909),
    MISC(0xa92e, 0xa92f),
    MISC(0xa95f, 0xa95f),
    MISC(0xa9c1, 0xa9cd),
    MISC(0xa9d0, 0xa9d9),
    MISC(0xa9de, 0xa9df),
    MISC(0xa9f0, 0xa9f9),
    MISC(0xaa50, 0xaa59),
    MISC(0xaa5c, 0xaa5f),
    MISC(0xaade, 0xaadf),
    MISC(0xaaf0, 0xaaf1),
    MISC(0xabeb, 0xabeb),
    MISC(0xabf0, 0xabf9),
    MISC(0xfd3e, 0xfd3f),
    MISC(0xfe10, 0xfe19),
    MISC(0xfe30, 0xfe52),
    MISC(0xfe54, 0xfe61),
    MISC(0xfe63, 0xfe63),
    MISC(0xfe68, 0xfe68),
    MISC(0xfe6a, 0xfe6b),
    MISC(0xff01, 0xff03),
    MISC(0xff05, 0xff0a),
    MISC(0xff0c, 0xff1b),
    MISC(0xff1f, 0xff20),
    MISC(0xff3b, 0xff3d),
    MISC(0xff3f, 0xff3f),
    MISC(0xff5b, 0xff5b),
    MISC(0xff5d, 0xff5d),
    MISC(0xff5f, 0xff65),
    MISC(0x10100, 0x10102),
    MISC(0x10107, 0x10133),
    MISC(0x10140, 0x10178),
    MISC(0x1018a, 0x1018b),
    MISC(0x102e1, 0x102fb),
    MISC(0x10320, 0x10323),
    MISC(0x10341, 0x10341),
    MISC(0x1034a, 0x1034a),
    MISC(0x1039f, 0x1039f),
    MISC(0x103d0, 0x103d5),
    MISC(0x104a0, 0x104a9),
    MISC(0x1056f, 0x1056f),
    MISC(0x10857, 0x1085f),
    MISC(0x10879, 0x1087f),
    MISC(0x108a7, 0x108af),
    MISC(0x108fb, 0x108ff),
    MISC(0x10916, 0x1091b),
    MISC(0x1091f, 0x1091f),
    MISC(0x1093f, 0x1093f),
    MISC(0x109bc, 0x109bd),
    MISC(0x109c0, 0x109cf),
    MISC(0x109d2, 0x109ff),
    MISC(0x10a40, 0x10a48),
    MISC(0x10a50, 0x10a58),
    MISC(0x10a7d, 0x10a7f),
    MISC(0x10a9d, 0x10a9f),
    MISC(0x10aeb, 0x10af6),
    MISC(0x10b39, 0x10b3f),
    MISC(0x10b58, 0x10b5f),
    MISC(0x10b78, 0x10b7f),
    MISC(0x10b99, 0x10b9c),
    MISC(0x10ba9, 0x10baf),
    MISC(0x10cfa, 0x10cff),
    MISC(0x10d30, 0x10d39),
    MISC(0x10d40, 0x10d49),
    MISC(0x10d6e, 0x10d6e),
    MISC(0x10e60, 0x10e7e),
    MISC(0x10ead, 0x10ead),
    MISC(0x10f1d, 0x10f26),
    MISC(0x10f51, 0x10f59),
    MISC(0x10f86, 0x10f89),
    MISC(0x10fc5, 0x10fcb),
    MISC(0x11047, 0x1104d),
    MISC(0x11052, 0x1106f),
    MISC(0x110bb, 0x110bc),
    MISC(0x110be, 0x110c1),
    MISC(0x110f0, 0x110f9),
    MISC(0x11136, 0x11143),
    MISC(0x11174, 0x11175),
    MISC(0x111c5, 0x111c8),
    MISC(0x111cd, 0x111cd),
    MISC(0x111d0, 0x111d9),
    MISC(0x111db, 0x111db),
    MISC(0x111dd, 0x111df),
    MISC(0x111e1, 0x111f4),
    MISC(0x11238, 0x1123d),
    MISC(0x112a9, 0x112a9),
    MISC(0x112f0, 0x112f9),
    MISC(0x113d4, 0x113d5),
    MISC(0x113d7, 0x113d8),
    MISC(0x1144b, 0x1145b),
    MISC(0x1145d, 0x1145d),
    MISC(0x114c6, 0x114c6),
    MISC(0x114d0, 0x114d9),
    MISC(0x115c1, 0x115d7),
    MISC(0x11641, 0x11643),
    MISC(0x11650, 0x11659),
    MISC(0x11660, 0x1166c),
    MISC(0x116b9, 0x116b9),
    MISC(0x116c0, 0x116c9),
    MISC(0x116d0, 0x116e3),
    MISC(0x11730, 0x1173e),
    MISC(0x1183b, 0x1183b),
    MISC(0x118e0, 0x118f2),
    MISC(0x11944, 0x11946),
    MISC(0x11950, 0x11959),
    MISC(0x119e2, 0x119e2),
    MISC(0x11a3f, 0x11a46),
    MISC(0x11a9a, 0x11a9c),
    MISC(0x11a9e, 0x11aa2),
    MISC(0x11b00, 0x11b09),
    MISC(0x11be1, 0x11be1),
    MISC(0x11bf0, 0x11bf9),
    MISC(0x11c41, 0x11c45),
    MISC(0x11c50, 0x11c6c),
    MISC(0x11c70, 0x11c71),
    MISC(0x11d50, 0x11d59),
    MISC(0x11da0, 0x11da9),
    MISC(0x11ef7, 0x11ef8),
    MISC(0x11f43, 0x11f59),
    MISC(0x11fc0, 0x11fd4),
    MISC(0x11fff, 0x11fff),
    MISC(0x12400, 0x1246e),
    MISC(0x12470, 0x12474),
    MISC(0x12ff1, 0x12ff2),
    MISC(0x16130, 0x16139),
    MISC(0x16a60, 0x16a69),
    MISC(0x16a6e, 0x16a6f),
    MISC(0x16ac0, 0x16ac9),
    MISC(0x16af5, 0x16af5),
    MISC(0x16b37, 0x16b3b),
    MISC(0x16b44, 0x16b44),
    MISC(0x16b50, 0x16b59),
    MISC(0x16b5b, 0x16b61),
    MISC(0x16d6d, 0x16d79),
    MISC(0x16e80, 0x16e9a),
    MISC(0x16fe2, 0x16fe2),
    MISC(0x1bc9f, 0x1bc9f),
    MISC(0x1ccf0, 0x1ccf9),
    MISC(0x1d2c0, 0x1d2d3),
    MISC(0x1d2e0, 0x1d2f3),
    MISC(0x1d360, 0x1d378),
    MISC(0x1d7ce, 0x1d7ff),
    MISC(0x1da87, 0x1da8b),
    MISC(0x1e140, 0x1e149),
    MISC(0x1e2f0, 0x1e2f9),
    MISC(0x1e4f0, 0x1e4f9),
    MISC(0x1e5f1, 0x1e5fa),
    MISC(0x1e5ff, 0x1e5ff),
    MISC(0x1e8c7, 0x1e8cf),
    MISC(0x1e950, 0x1e959),
    MISC(0x1e95e, 0x1e95f),
    MISC(0x1ec71, 0x1ecab),
    MISC(0x1ecad, 0x1ecaf),
    MISC(0x1ecb1, 0x1ecb4),
    MISC(0x1ed01, 0x1ed2d),
    MISC(0x1ed2f, 0x1ed3d),
    MISC(0x1f100, 0x1f10c),
    MISC(0x1fbf0, 0x1fbf9),
    /* clang-format on */
};
#undef MISC

/* Sorting and jumping both drop the article after taking the same byte prefix. */
static const char *album_sort_key(char *key, const char *name) {
    unsigned n = 0;
    if (name)
        for (; n < ARTIST_KEY - 1 && name[n]; ++n) key[n] = name[n];
    key[n] = 0;
    ringnav_sort_key(key);
    return key;
}
/* Initial of the active alphabetic key; UTF-8 is decoded without losing non-ASCII names. */
static unsigned initial(int i) {
    void *r = deque_at(cf.albums, (unsigned)i);
    if (I(r, REC_ID) == -1) return '#';
    const char *name = cf.sort == SORT_ARTIST ? cover_artist(r) : P(r, REC_ALBUM);
    char key[ARTIST_KEY];
    const unsigned char *p = (const unsigned char *)album_sort_key(key, name);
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
        if (c - (initial_misc[k] >> 8) <= (initial_misc[k] & 255)) return '#';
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

const char *album_name(void *r) {
    const char *s = P(r, REC_ALBUM);
    return s ? s : "";
}
/* Rows sorted to look up by binary search, ties in their list's order. */
typedef struct album_ref {
    void *a;
    unsigned j;
} row_t;
typedef struct {
    row_t row;
    const char *artist; /* Artist: the artist's sort key, without its article */
    unsigned rank;
    unsigned short year; /* Year: the query's, 0 undated or unranked */
} order_t;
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
/* Stock often returns albums in name order and tracks in play order. */
static void sort_if_needed(void *rows, unsigned n, unsigned size,
                           int (*cmp)(const void *, const void *)) {
    unsigned char *p = rows;
    for (unsigned i = 1; i < n; ++i, p += size)
        if (cmp(p, p + size) > 0) {
            qsort(rows, n, size, cmp);
            break;
        }
}
static void sort_rows(row_t *v, unsigned n, int (*cmp)(void *, void *)) {
    row_key = cmp;
    sort_if_needed(v, n, sizeof *v, by_key);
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
    unsigned n = deque_size(list);
    row_t *v = calloc(n + 1, sizeof *v);
    *m = 0;
    if (!v) return 0;
    for (unsigned i = 0; i < n; ++i) {
        void *r = deque_at(list, i);
        if (all || I(r, REC_ID) != -1) v[(*m)++] = (row_t){ r, i };
    }
    sort_rows(v, *m, cmp);
    return v;
}
/* The list row of r's album among album_rows' v, or -1: the Unknown row never matches. */
static int album_in(row_t *v, unsigned m, void *r) {
    unsigned k = lower(v, m, r, album_cmp);
    return k < m && !album_cmp(v[k].a, r) ? (int)v[k].j : -1;
}
/* The artist grid and its artwork both match stock's rows by name. Index every row, including
 * Unknown, in list order within each name. Short lists and allocation failures use a scan. */
row_t *artist_names(void *list) {
    unsigned n;
    return deque_size(list) < 8 ? 0 : album_rows(list, &n, name_cmp, 1);
}
/* Prefer the first matching folder (disc folders together), then the first matching album
 * artist. ponytail: an album across folders whose album artist isn't the row's keeps stock's
 * key. Look up its track's albumsonger by fileurl if that shows. */
int artist_album(void *list, row_t *names, void *r) {
    const char *name = P(r, REC_ALBUM), *artist = P(r, REC_ARTIST), *path = P(r, REC_PATH);
    if (!name) return -1;
    unsigned n = deque_size(list), dir = path ? album_dir(path, 1) : 0;
    int match = -1;
    for (unsigned i = names ? lower(names, n, r, name_cmp) : 0; i < n; ++i) {
        void *a = names ? names[i].a : deque_at(list, i);
        if (name_cmp(a, r)) {
            if (names) break;
            continue;
        }
        if (!P(a, REC_ALBUM)) continue;
        int j = (int)(names ? names[i].j : i);
        const char *p = P(a, REC_PATH), *aa = P(a, REC_ALBUM_ARTIST);
        if (dir && p && album_dir(p, 1) == dir && !memcmp(path, p, dir)) return j;
        if (match < 0 && aa && artist && !strcasecmp(aa, artist)) match = j;
    }
    return match;
}
/* The artist's albums in the split list's order. Mark every matching row in one pass over
 * the songs. The Unknown card takes all untagged songs, whatever their folders. */
void *coverflow_artist_albums(void *all, void *songs) {
    unsigned n = deque_size(all), count = deque_size(songs), m = 0;
    unsigned char *hit = n >= 8 ? calloc(n, 1) : 0;
    row_t *v = hit ? album_rows(all, &m, album_cmp, 0) : 0;
    int unknown = 0;
    for (unsigned i = 0; v && i < count; ++i) {
        void *s = deque_at(songs, i);
        if (!*album_name(s)) unknown = 1;
        for (unsigned j = lower(v, m, s, album_cmp); j < m && !album_cmp(v[j].a, s); ++j)
            hit[v[j].j] = 1;
    }
    void *out = song_list();
    for (unsigned i = 0; i < n; ++i) {
        void *a = deque_at(all, i);
        int unnamed = I(a, REC_ID) < 0;
        int found = v && (unnamed ? unknown : hit[i]);
        /* A short list or no memory for the index: look for each album's first song. */
        for (unsigned j = 0; !v && !found && j < count; ++j) {
            void *s = deque_at(songs, j);
            found = unnamed ? !*album_name(s) : !album_cmp(a, s);
        }
        if (found) _deque_push_back(out, a);
    }
    free(v), free(hit);
    return out;
}
/* Hide Duplicate Albums and Songs. Rows sort by cmp, ties in the list's order, so the first
 * of each stays. Keep Unknown (REC_ID -1) unless all. Out of memory leave the list alone. */
static void *without_copies(void *list, int (*cmp)(void *, void *), int all) {
    unsigned m, n = deque_size(list);
    if (n < 2) return list;
    row_t *v = album_rows(list, &m, cmp, all);
    unsigned char *copy = 0;
    for (unsigned k = 1; k < m; ++k)
        if (!cmp(v[k - 1].a, v[k].a)) {
            if (!copy && !(copy = calloc(n, 1))) break;
            copy[v[k].j] = 1;
        }
    free(v);
    if (!copy) return list;
    unsigned kept = 0;
    for (unsigned i = 0; i < n; ++i) {
        if (copy[i]) continue;
        if (kept != i) song_swap(list, kept, deque_at(list, i));
        ++kept;
    }
    free(copy);
    for (; n > kept; --n) deque_pop_back(list);
    return list;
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
void *album_copies(void *list) {
    return pod_value(POD_CF_DUP_ALBUMS) ? without_copies(list, tags_cmp, 0) : list;
}
/* The album_rows of the list ordered() ranks. */
static row_t *stock_rows;
static unsigned stock_n;
static int album_index(void *r) { return album_in(stock_rows, stock_n, r); }
/* album_row on the first four columns, then the album artist on the row it added.
 * The stSongInfo copy (0x5ca0ec) duplicates +0x24 as it does the other strings. */
static int split_row(void *a, int n, char **v, char **c) {
    void *dir = P(tools_pdeq_directory, 0);
    unsigned k = deque_size(dir);
    album_row(a, 4, v, c);
    if (v[4] && deque_size(dir) > k) P(deque_at(dir, k), REC_ALBUM_ARTIST) = strdup(v[4]);
    return 0;
}
static int split_query(void *sql) {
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
 * it. Its where (music_where(), as library_query's wrap has it, in place of MUSIC_ALBUM_SQL's own)
 * gains album collate nocase in the names, quoted: an index search (songtable_album), NOCASE as
 * album_cmp's names. ALBUM_GROUP groups by the name first, so its rows are the whole query's of
 * those names, in its order. 0 when the query returns -1 or there is no memory for the text: the
 * whole one, as before. */
static void *of_names(const char *sql, void *list, int *count) {
    static const char in[] = " where %s and (album collate nocase in (";
    const char *by = strstr(sql, ALBUM_GROUP), *where = strstr(sql, " where "),
               *music = music_where();
    unsigned n = deque_size(list), size = strlen(sql) + strlen(music) + sizeof in + 24, at, k = 0;
    for (unsigned i = 0; i < n; ++i) {
        const char *s = P(deque_at(list, i), REC_ALBUM);
        for (size += 3; s && *s; ++s) size += 1 + (*s == '\''); /* the quotes and a comma */
    }
    char *q = by ? calloc(size, 1) : 0;
    if (!q) return 0;
    /* Replace MUSIC_ALBUM_SQL's own where too: a CD copy must not supply the art or year. */
    memcpy(q, sql, at = (unsigned)((where && where < by ? where : by) - sql));
    at += (unsigned)tk_snprintf(q + at, size - at, in, music);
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
 * artist's. The card's files stay untouched. If the query or allocation fails, keep the
 * original list, including audiobooks and the Unknown row. */
void *music_albums(void *list, int artist) {
    int n = 0;
    void *rows = artist ? of_names(MUSIC_ALBUM_SQL, list, &n) : 0, *out;
    if (!rows) rows = staged(split_query, MUSIC_ALBUM_SQL, &n);
    if (n < 0) return deque_destroy(rows), list;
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

/* Stock's album_row skips a missing name. Mark an untagged music song as MUSIC_ALBUM_SQL does,
 * and a named group with no music as -2, a place only. */
static int cover_row(void *a, int n, char **v, char **c) {
    int unknown = !v[1] || !*v[1];
    if (unknown && !v[3]) return 0;
    char *id = unknown ? "-1" : v[3] ? v[0] : "-2";
    char *cols[] = { id, unknown ? "Unknown Album" : v[1], v[2], v[3] ? v[3] : v[5], v[4] };
    return split_row(a, 5, cols, c);
}
static int cover_query(void *sql) {
    return toolsQueryDbTable("/mnt/data/database.db", sql, cover_row, 0);
}

/* Within a single name, group disc folders with their album, keeping each album's first position.
 * Put those rows back in query order. The range still holds only that name, so lower() on
 * the whole index stays valid. */
static int by_position(const void *x, const void *y) { return tie(0, x, y); }
static unsigned distinct_albums(row_t *v, unsigned n) {
    if (n < 2) return n;
    if (n > 2) sort_rows(v, n, album_cmp);
    unsigned kept = 1;
    for (unsigned i = 1; i < n; ++i) {
        if (album_cmp(v[kept - 1].a, v[i].a))
            v[kept++] = v[i];
        else if (I(v[kept - 1].a, REC_ID) == -2)
            v[kept - 1].a = v[i].a; /* first disc with music, still in the first disc's place */
    }
    if (n > 2) sort_if_needed(v, kept, sizeof *v, by_position);
    return kept;
}

/* Fill the empty out in getAllAlbum name order, one row per album_cmp album. Cover Flow keeps
 * only albums with music, including stock's Unknown card only for an untagged music song (a -1
 * row of its own, left out of m). The Library keeps even a name the query missed. */
static int split_rows(void *stock, void *rows, void *out, int music) {
    unsigned m;
    row_t *v = album_rows(rows, &m, name_cmp, !music);
    if (!v) return 0;
    unsigned count = deque_size(stock);
    for (unsigned i = 0; i < count; ++i) {
        void *r = deque_at(stock, i);
        unsigned from = I(r, REC_ID) == -1 ? m : lower(v, m, r, name_cmp), end = from;
        while (end < m && !name_cmp(v[end].a, r)) ++end;
        unsigned kept = distinct_albums(v + from, end - from);
        if (!kept && (!music || (I(r, REC_ID) == -1 && m < deque_size(rows))))
            _deque_push_back(out, r);
        for (unsigned j = 0; j < kept; ++j)
            if (I(v[from + j].a, REC_ID) != -2) _deque_push_back(out, v[from + j].a);
    }
    free(v);
    return 1;
}
/* Cover Flow and Rated Albums: one grouping for the split and its music tracks. */
void *cover_albums(void *stock) {
    int n;
    void *rows = staged(cover_query, COVER_SQL, &n), *out = song_list();
    int ok = n >= 0 && split_rows(stock, rows, out, 1);
    deque_destroy(rows);
    if (!ok) { /* discard a partial read and try the music query on stock's rows */
        deque_destroy(out);
        return music_albums(stock, 0);
    }
    deque_destroy(stock);
    return out;
}
/* Library Albums borrows the staged names and writes straight to the showlist. An artist's
 * grid keeps the names, so its split uses a separate destination. */
void coverflow_split(void *names, void *out, int artist) {
    int n;
    void *rows = artist ? of_names(ALBUM_SQL, names, &n) : 0;
    if (!rows) rows = staged(split_query, ALBUM_SQL, &n);
    if (!split_rows(names, rows, out, 0)) deque_assign(out, names);
    deque_destroy(rows);
}
/* list down to r's album (album_cmp), in order and in place, unless none is; then at's index. An
 * untagged r keeps every untagged song the card lists (spoken and scoped-out ones left out, as
 * MUSIC_WHERE, which stock's getMusicByAlbum(NULL) skips at resume), and r: the Unknown Album card
 * is one album, whatever its folders. library_pages.c's album pages and playback.c's stock resume.
 */
/* ponytail: keeps the list's (stock's) order, not the card's album_before order; sort here if
 * Next/Previous after a restart shows it. */
int album_only(void *list, void *r, int at) {
    unsigned kept = 0, n = deque_size(list);
    const char *name = P(r, REC_ALBUM);
    int k = at, unknown = !name || !*name;
    for (unsigned i = 0; i < n; ++i) {
        void *x = deque_at(list, i);
        const char *a = P(x, REC_ALBUM), *path = P(x, REC_PATH);
        int keep = unknown ? x == r || ((!a || !*a) && !spoken(path) && !library_scope_hidden(path))
                           : !album_cmp(x, r);
        if (!keep) continue;
        if (kept != i) {
            void *dst = song_swap(list, kept, x);
            if (x == r) r = dst; /* stock resume compares against a row in this list */
            if ((int)i == at) k = (int)kept;
        }
        ++kept;
    }
    if (!kept) return at; /* no match: leave the original list intact */
    for (; n > kept; --n) deque_pop_back(list);
    return k;
}
/* Only the rank and year outlive SQLite's callback. Borrow the three fields album_cmp reads
 * here, leaving split_row and its owned strings to queries that keep the albums. */
static struct {
    order_t *v;
    unsigned next;
} ranks;
static int rank_row(void *a, int n, char **v, char **c) {
    if (n < 5 || !v[1] || !*v[1]) return 0; /* album_row skips a missing name */
    unsigned key[REC_SIZE / sizeof(unsigned)];
    P(key, REC_ALBUM) = v[1];
    P(key, REC_PATH) = v[3];
    P(key, REC_ALBUM_ARTIST) = v[4];
    int i = album_index(key);
    if (i >= 0 && ranks.v[i].rank == ~0u) {
        int y = n > 5 && v[5] ? atoi(v[5]) : 0;
        ranks.v[i].rank = ranks.next++;
        ranks.v[i].year = y > 0 && y < 10000 ? (unsigned short)y : 0;
    }
    return 0;
}
static int rank_query(void *sql) {
    return toolsQueryDbTable("/mnt/data/database.db", sql, rank_row, 0);
}
static void rank_by(order_t *v, const char *sql) {
    int n;
    ranks.v = v, ranks.next = 0;
    deque_destroy(staged(rank_query, (void *)sql, &n)); /* stock clears its staging deque */
    ranks.v = 0;
}
static int by_rank(const void *a, const void *b) {
    const order_t *x = a, *y = b;
    int unknown = (I(x->row.a, REC_ID) == -1) - (I(y->row.a, REC_ID) == -1); /* Unknown last */
    if (unknown) return unknown;
    return x->rank != y->rank ? (x->rank < y->rank ? -1 : 1) : tie(0, &x->row, &y->row);
}
static int by_artist(const void *a, const void *b) {
    const order_t *x = a, *y = b;
    int d = (I(x->row.a, REC_ID) == -1) - (I(y->row.a, REC_ID) == -1);
    if (!d) d = strcasecmp(x->artist, y->artist);
    return d ? d : by_rank(a, b);
}

/* The order of the list's albums. Cover Flow needs a view alongside the original, while
 * Library Albums can move the rows themselves. No order for Album or out of memory. */
static order_t *ordered(void *list, int sort, unsigned n) {
    int artist = sort == SORT_ARTIST, played = sort == SORT_PLAYED;
    order_t *v = sort == SORT_ALBUM ? 0 : calloc(n + 1, sizeof *v);
    unsigned *sum = v && played ? calloc(n + 1, sizeof *sum) : 0;
    char *keys = v && artist ? calloc(n + 1, ARTIST_KEY) : 0;
    int ranked = sort != SORT_RATING && sort != SORT_RANDOM; /* uses album_index */
    stock_rows = v && ranked ? calloc(n + 1, sizeof *stock_rows) : 0;
    if (!v || (ranked && !stock_rows) || (played && !sum) || (artist && !keys)) {
        free(v), free(sum), free(keys), free(stock_rows), stock_rows = 0;
        return 0;
    }
    stock_n = 0;
    for (unsigned i = 0; i < n; ++i) {
        void *r = deque_at(list, i);
        v[i].row = (row_t){ r, i };
        v[i].rank = ~0u;
        if (ranked && I(r, REC_ID) != -1) stock_rows[stock_n++] = v[i].row;
        if (keys) v[i].artist = album_sort_key(keys + i * ARTIST_KEY, cover_artist(r));
    }
    if (ranked) sort_rows(stock_rows, stock_n, album_cmp);
    if (sort == SORT_RATING)
        for (unsigned i = 0; i < n; ++i)
            v[i].rank = 5u - (unsigned)rate_kept(1, album_id(v[i].row.a));
    else if (sum) {
        album_plays(album_index, sum);
        for (unsigned i = 0; i < n; ++i)
            if (sum[i]) v[i].rank = ~sum[i]; /* most first; never played after, in stock order */
    } else if (sort == SORT_RANDOM)
        for (unsigned i = 0; i < n; ++i) v[i].rank = rand_below(~0u);
    else
        rank_by(v, sort == SORT_ADDED ? SORT_SQL "max(time_create) desc" : year_sql());
    sort_if_needed(v, n, sizeof *v, artist ? by_artist : by_rank);
    free(sum), free(keys), free(stock_rows), stock_rows = 0;
    return v;
}
/* cf.stock in the Sort's order: cf.stock itself for Album. Out of memory, the Sort falls back to
 * Album too, so its card says what is shown. */
void *sorted(void) {
    if (!cf.scoped) /* the rated page's sort is its own */
        cf.year_old = pod_value(POD_YEAR_OLD), cf.artists = I(artist_type, 0);
    unsigned n = deque_size(cf.stock);
    order_t *v = ordered(cf.stock, cf.sort, n);
    if (!v) {
        cf.sort = SORT_ALBUM;
        return cf.stock;
    }
    void *out = song_list();
    for (unsigned i = 0; i < n; ++i) _deque_push_back(out, v[i].row.a);
    if (!cf.scoped && cf.sort == SORT_YEAR) {
        free(years);
        years = calloc(n + 1, sizeof *years); /* out of memory, all undated: one group */
        for (unsigned i = 0; years && i < n; ++i) years[i] = v[i].year;
        years_of = out;
    }
    free(v);
    return out;
}
/* v[i] names the row wanted at i, by address and original index. Save it and
 * fill its old slot from the next row in the cycle, marking each slot done.
 * Only whole owning rows move. The deque stays put until all cycles finish. */
static void apply_rows(row_t *v, unsigned n) {
    unsigned saved[REC_SIZE / 4];
    for (unsigned i = 0; i < n; ++i) {
        row_t gap = v[i];
        if (gap.j == i) continue;
        if (v[gap.j].j == i) {
            song_exchange(gap.a, v[gap.j].a);
            v[gap.j].j = gap.j;
            continue;
        }
        song_copy_words(saved, gap.a);
        do {
            row_t next = v[gap.j];
            v[gap.j].j = gap.j;
            song_copy_words(gap.a, next.a);
            gap = next;
        } while (gap.j != i);
        song_copy_words(gap.a, saved);
    }
}
/* Library -> Albums' list in place, as the covers' (album_sort.c); 0, as it was, out of memory. */
int coverflow_sort(void *list, int sort) {
    unsigned n = deque_size(list);
    order_t *v = ordered(list, sort, n);
    if (!v) return 0;
    /* The sort keys are spent. Compact the references into the same allocation. */
    row_t *rows = (void *)v;
    for (unsigned i = 0; i < n; ++i) rows[i] = v[i].row;
    apply_rows(rows, n);
    free(v);
    return 1;
}
/* albums in place by year, as year_sql, or by name (Playback's Artist album order
 * A-Z), ranked over their names alone (of_names): the query's order, then the albums it missed,
 * then the Unknown album. library_pages.c's artist pages. Out of memory they keep their order. */
void coverflow_by_year(void *albums) {
    unsigned n = deque_size(albums), m = 0, at = 0;
    unsigned *to = calloc(n + 1, sizeof *to);
    row_t *v = to ? album_rows(albums, &m, album_cmp, 0) : 0;
    int found;
    if (!v) {
        free(to);
        return;
    }
    const char *sql = pod_value(POD_ARTIST_AZ) ? SORT_SQL "album COLLATE NOCASE" : year_sql();
    void *rows = of_names(sql, albums, &found);
    if (!rows) rows = staged(split_query, (void *)sql, &found);
    for (unsigned j = 0, count = deque_size(rows); j < count; ++j) {
        int i = album_in(v, m, deque_at(rows, j));
        if (i >= 0 && !to[i]) to[i] = ++at;
    }
    deque_destroy(rows);
    free(v);
    for (int unknown = 0; unknown < 2; ++unknown)
        for (unsigned i = 0; i < n; ++i)
            if (!to[i] && (I(deque_at(albums, i), REC_ID) == -1) == unknown) to[i] = ++at;
    songs_order(albums, to, n);
    free(to);
}

/* Album order starts with disc and track. Folder order starts at the path. Both keep a CUE
 * image's tracks in start order. A tag can use the full signed range. */
static int number_cmp(int a, int b) { return (a > b) - (a < b); }
int track_cmp(void *a, void *b, int folder) {
    int d = 0;
    if (!folder) {
        d = number_cmp(I(a, REC_DISC), I(b, REC_DISC));
        if (!d) d = number_cmp(I(a, REC_TRACK), I(b, REC_TRACK));
    }
    if (!d) d = strcmp(P(a, REC_PATH) ?: "", P(b, REC_PATH) ?: "");
    return d ? d : number_cmp(I(a, REC_CUE_START), I(b, REC_CUE_START));
}
static int album_before(const void *pa, const void *pb) {
    const row_t *a = pa, *b = pb;
    return tie(track_cmp(a->a, b->a, 0), a, b);
}

/* Keep just album's tracks, in album order. Rank before moving anything: Era's album is
 * itself one of these rows. A missed album goes to the tail for deque_pop_back to free.
 * Out of memory, return the original deque in stock's name order. */
void *album_tracks_in_order(void *tracks, void *album) {
    unsigned n = 0, count = deque_size(tracks), end = count;
    row_t *v = calloc(count + 1, sizeof *v);
    if (!v) return tracks;
    for (unsigned i = 0; i < count; ++i) {
        void *r = deque_at(tracks, i);
        if (I(album, REC_ID) == -1 || !album_cmp(r, album))
            v[n++] = (row_t){ r, i };
        else
            v[--end] = (row_t){ r, i };
    }
    sort_if_needed(v, n, sizeof *v, album_before);
    if (n) apply_rows(v, count);
    free(v);
    for (; count > n; --count) deque_pop_back(tracks);
    return tracks;
}

/* A track's tagged title, else its file name without the extension; CUE names stay whole.
 * Shared with library_lists.c's Most Played and resume.c's scrobbler. */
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

void *coverflow_album_tracks(void *r) {
    int n;
    return album_tracks_in_order(staged_music(albums, r, &n), r);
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
    return d ? d : number_cmp(I(a, REC_CUE_START), I(b, REC_CUE_START));
}
/* r's tracks as Cover Flow lists and plays them: its covers, All Albums, Go to Album and a cover's
 * hold menu (queue_menu.c), the first copy of each song alone under Hide Duplicate Songs; the
 * Unknown card (REC_ID -1), every untagged song of the card's, as it is. */
void *coverflow_cover_tracks(void *r) {
    void *t = coverflow_album_tracks(r);
    return pod_value(POD_CF_DUP_SONGS) && I(r, REC_ID) != -1 ? without_copies(t, song_cmp, 1) : t;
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
/* That read's where term, which library_query.c adds to stock's, and gives its rows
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
/* library_pages.c's artist_albums on the load that hands an artist's albums to its covers: query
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
void *appearances(void *guests, void *own) {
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
