/* Stock library query hooks, music scope and tag splitting. */
#include "navigation.h"

extern int stock_sorted_query_trampoline(const char *, const char *, void *, int);
extern int stock_content_query_trampoline(const char *, const char *, void *, void *, int);

int library_music __attribute__((section(".scratch")));
/* failed library reads: an Albums load or a Search query one touched isn't kept, library_lists.c */
unsigned library_failed __attribute__((section(".scratch")));
int library_first __attribute__((section(".scratch")));

/* V1.39's eight SQLite callbacks get their numbers as text. At the first prefix
 * whose next digit could exceed INT_MAX, leave the whole conversion to libc,
 * as for signs, spaces and other spellings. */
int ringnav_row_number(const char *s) {
    if (!s) return 0;
    unsigned n = 0;
    for (const char *p = s; *p; ++p) {
        unsigned digit = (unsigned)*p - '0';
        if (digit > 9 || n >= 0x7fffffffu / 10) return atoi(s);
        n = n * 10 + digit;
    }
    return (int)n;
}

/* Stock's album-artist queries (Artists, an artist's albums and songs, search) take a song without
 * an album artist by its artist, so an untagged album stays under its artist, not Unknown.
 * Coverflow's grouping (ifnull(albumsonger,'')) keeps the tag. Then restrict the Library's category
 * queries, including Unknown and split albums, before grouping. Coverflow and folder queries keep
 * their own scope. */
extern const char *cf_guests_where; /* coverflow_albums.c */
extern unsigned long cf_guests_thread;
extern int coverflow_guest_row(void *ctx, int n, char **v, char **c);

/* Use getAllHr's cutoff before grouping, including the artist's longer queries that
 * go straight to stock (coverflow_albums.c of_names). */
#define HIRES_RATE "samprate >= 88000"
const char *music_where(void) {
    return hires_active ? HIRES_RATE " and " MUSIC_WHERE : MUSIC_WHERE;
}

/* Split stock's filter from its ordering or grouping. A tag's grouping follows the last
 * quote, even for a name containing " group by ". */
static const char *filter_tail(const char *test) {
    static const char rate[] = HIRES_RATE;
    if (!strncmp(test, rate, sizeof rate - 1) &&
        !strcmp(test + sizeof rate - 1, " ORDER BY samprate DESC"))
        return test + sizeof rate - 1;
    static const char *const tags[] = { "songer", ALBUM_ARTIST_OR_ARTIST, "composer", "style" };
    for (unsigned i = 0; i < sizeof tags / sizeof *tags; ++i) {
        unsigned n = strlen(tags[i]);
        if (strncmp(test, tags[i], n)) continue;
        const char *p = test + n;
        if (!strncmp(p, " like '", 7)) {
            p = strrchr(p + 7, '\'');
            if (!p) return 0;
            ++p;
        } else if (!strncmp(p, "=\"\"", 3))
            p += 3;
        else
            return 0;
        return !*p || !strcmp(p, " group by album COLLATE NOCASE") ? p : 0;
    }
    return 0;
}

/* toolsQueryDbTable, or (content) toolsQueryContentDbTable, which an artist's albums tab
 * (getAlbumByAlbumArtist) runs with its row's arg and the name sort on the stack. */
static int library_query(int content, const char *db, const char *sql, void *row, void *arg,
                         int sort) {
    char aa[2048], filtered[2048];
    int result = -1;
    const char *s = sql ? query_term(sql, "albumsonger") : 0, *p = sql;
    if (s && !query_term(sql, "ifnull(albumsonger")) {
        unsigned n = 0;
        for (; s; p = s + 11, s = query_term(p, "albumsonger")) {
            unsigned added = (unsigned)tk_snprintf(aa + n, sizeof aa - n,
                                                   "%.*s" ALBUM_ARTIST_OR_ARTIST, (int)(s - p), p);
            if (added >= sizeof aa - n) goto done;
            n += added;
        }
        if ((unsigned)tk_snprintf(aa + n, sizeof aa - n, "%s", p) >= sizeof aa - n) goto done;
        sql = aa;
    }
    const char *from = library_music && sql ? query_term(sql, " from songtable") : 0;
    if (from) { /* library_first: the Unknown row's check, which one song answers */
        const char *rest = from + 15, *limit = library_first ? " limit 1" : "";
        /* An Unknown row's check and its songs are stock's bare where <tag>="": a flattened
         * subquery's where comes ahead of stock's, and SQLite tests the terms in order, so the
         * music filter's three LIKEs, dearer a row than the tag test, go after it, not before it.
         * The tag's ="" is compared NOCASE: '' equals only '' as it does compared BINARY, so the
         * same songs in the same order, and Albums' check and songs search songtable_album
         * (coverflow.c) where they read the table. The other tags have no index: theirs read the
         * table, the check to the first such song. ponytail: this needs stock's where (Album
         * Artist's after its rewrite) to be one term with no space that ends ="" (the five NULL
         * queries are, internals.md Unknown rows); any other shape is wrapped as before. Albums'
         * search fetches each untagged song's row for the filter: dearer than the scan where most
         * songs have no album tag, or most untagged ones are spoken. */
        const char *test = !strncmp(rest, " where ", 7) ? rest + 7 : 0;
        int bare = test && !strstr(test, " ") && !strcmp(rest + strlen(rest) - 3, "=\"\"");
        /* an artist's songs read for Cover Flow: its guests' term after stock's where, their rows
         * through coverflow_albums.c's maker (coverflow_artist_songs); another thread's query,
         * stock's */
        const char *guests =
            !bare && cf_guests_where && pthread_self() == cf_guests_thread ? cf_guests_where : "";
        /* Test tags and Hi-Res's sample rate first too. Keep the guests' OR inside the test so the
         * path filter applies to both branches, before any grouping. */
        const char *tail = test && !bare ? filter_tail(test) : 0;
        /* All Songs already carries this test and its original order. */
        const char *music =
            tail && !strncmp(test, HIRES_RATE, sizeof HIRES_RATE - 1) ? MUSIC_WHERE : music_where();
        int n;
        if (bare)
            n = tk_snprintf(filtered, sizeof filtered, "%s collate nocase and (%s)%s", sql, music,
                            limit);
        else if (tail) {
            /* One artist's or composer's albums: reading the table in order and sorting the
             * matches saves a seek per song through songtable_album. Keep the index available
             * for broad groups (genres, Unknown and patterns), which can fill the sort. */
            int scan = *tail && strncmp(test, "style", 5) && strstr(test, " like '") &&
                       !strstr(test, "%") && !strstr(test, "_");
            n = tk_snprintf(filtered, sizeof filtered, "%.*s%s where (%.*s%s) and (%s)%s%s",
                            (int)(rest - sql), sql, scan ? " not indexed" : "", (int)(tail - test),
                            test, guests, music, tail, limit);
        } else
            n = tk_snprintf(filtered, sizeof filtered,
                            "%.*s from (select * from songtable where %s)%s%s%s", (int)(from - sql),
                            sql, music, rest, guests, limit);
        if (n < 0 || (unsigned)n >= sizeof filtered) goto done;
        if (*guests) row = (void *)coverflow_guest_row;
        sql = filtered;
    }
    if (sql && strstr(sql, "select * from playlist where id > 100 and cd_num=") == sql &&
        !strstr(sql, "order by")) {
        int n = tk_snprintf(filtered, sizeof filtered, "%s order by id asc", sql);
        if (n < 0 || (unsigned)n >= sizeof filtered) goto done;
        sql = filtered;
    }
    /* getAllPlayList's playlist headers: by name, not creation (stock Rename sets name too) */
    if (sql && !strcmp(sql, "select * from playlist where id <= 100")) {
        int n = tk_snprintf(filtered, sizeof filtered, "%s order by name collate nocase, id", sql);
        if (n < 0 || (unsigned)n >= sizeof filtered) goto done;
        sql = filtered;
    }
    /* Time added (ascending) would walk songtable_time_create backwards and reverse one second's
     * songs (a CUE image's tracks): id keeps stock's order. aa is free: this SQL has no
     * albumsonger. */
    const char *asc = sql ? query_term(sql, " ORDER BY time_create asc;") : 0;
    if (asc) {
        int n =
            tk_snprintf(aa, sizeof aa, "%.*s ORDER BY time_create asc, id", (int)(asc - sql), sql);
        if (n < 0 || (unsigned)n >= sizeof aa) goto done;
        sql = aa;
    }
    /* no memory to expand it: the token alone is SQL's 1, the whole library (library_scope.c) */
    char *expanded = sql && strstr(sql, LIBRARY_SCOPE_TOKEN) ? library_scope_query(sql) : 0;
    const char *query = expanded ? expanded : sql;
    /* Split Artists and Genres: tag_split.c. Widened, the row callback's own test of the tag
     * (strcmp with the page's name at 0x50abe8, which its arg is) is left out, as with no arg. */
    char *split = query ? tag_split_sql(query) : 0;
    if (split) query = split;
    result = content == 2 ? stock_sorted_query_trampoline(db, query, row, (int)arg)
             : content    ? stock_content_query_trampoline(db, query, row, split ? 0 : arg, sort)
                          : stock_dbquery_trampoline(db, query, row, (int)arg);
    free(split);
    free(expanded);
done:
    if (result < 0) ++library_failed;
    return result;
}
int ringnav_library_query(const char *db, const char *sql, void *row, int sort) {
    return library_query(0, db, sql, row, (void *)sort, 0);
}
int ringnav_sorted_query(const char *db, const char *sql, void *row, int sort) {
    return library_query(2, db, sql, row, (void *)sort, 0);
}
int ringnav_content_query(const char *db, const char *sql, void *row, void *arg, int sort) {
    return library_query(1, db, sql, row, arg, sort);
}

/* Scope music detail loads too: spoken tracks can share all their tags with music. */
void *staged_music(int (*query)(void *), void *arg, int *count) {
    int saved = library_music;
    library_music = 1;
    void *out = staged(query, arg, count);
    library_music = saved;
    return out;
}
