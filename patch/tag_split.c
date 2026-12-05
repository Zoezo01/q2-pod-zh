/* Split Artists and Split Genres (Playback → Library & Folders; docs/internals.md "Split artists
 * and genres"): a tag naming several artists ("A; B", "A feat. B") or genres ("Rock; Pop") is
 * listed under each name, and each name's songs and albums include the songs that name it. The
 * rules are fixed. Artists split on ";", on " / " (the spaces TagLib puts between values) and on
 * the words feat., ft. and featuring as whole words, case aside, also in brackets ("A (feat. B)").
 * Genres split on ";" and " / " only. So AC/DC, Simon & Garfunkel, Earth, Wind & Fire, Tyler, the
 * Creator and Florence + the Machine stay whole, and no exceptions file is read. Parts are trimmed,
 * an empty one is dropped, and a name equal to another in any case is one row.
 *
 * Off by default: then nothing here runs, and the lists and queries are stock's.
 * Threads: the list build runs on the UI thread (ringnav_localclass); the query widening on the
 * thread that runs the query (library_query).
 */
#include "navigation.h"

extern unsigned fnv_lower(unsigned h, const char *s); /* coverflow_albums.c */

extern void ringnav_name_cmp_pinyin(void *a, void *b,
                                    unsigned *out); /* name_sort.c: stock's comparator */

/* ponytail: a tag naming more than this many names is split at its first ones only. */
#define TAG_PARTS 16
/* ponytail: a name whose tags in the library come to more than this many bytes of SQL is looked
 * for anywhere in a tag instead (split_term), so a name with it inside brings its songs too. */
#define TAG_IN_MAX 65536

struct span {
    unsigned at, len;
};

static int alnum(unsigned char c) {
    return (unsigned)((c | 32) - 'a') < 26u || (unsigned)(c - '0') < 10u;
}
static int blank(char c) { return c == ' ' || c == '\t'; }
static int lower_ascii(int c) { return (unsigned)(c - 'A') < 26u ? c + 32 : c; }

int tag_split_artists(void) { return pod_value(POD_SPLIT_ARTISTS); }
static int tag_split_genres(void) { return pod_value(POD_SPLIT_GENRES); }

/* Adds [from, to) trimmed to spans[n] when it is not empty; the new count. */
static unsigned add_span(struct span *s, unsigned n, const char *tag, unsigned from, unsigned to) {
    while (from < to && blank(tag[from])) ++from;
    while (to > from && blank(tag[to - 1])) --to;
    if (from < to && n < TAG_PARTS) s[n].at = from, s[n].len = to - from, ++n;
    return n;
}

/* s starts a two-byte letter (U+00C0 to U+07FF: é, я). ponytail: a longer one counts as no letter,
 * as a CJK name may have the word right after it. */
static int letter2(const char *s) { return (unsigned)((unsigned char)*s - 0xc3) < 0x1du; }
/* The length of the whole word feat., ft. or featuring at tag[i], case aside; 0 when none. */
static unsigned feat_word(const char *tag, unsigned i) {
    static const char *const words[] = { "feat.", "ft.", "featuring" };
    if (i && (alnum((unsigned char)tag[i - 1]) || (i > 1 && letter2(tag + i - 2)))) return 0;
    for (unsigned k = 0; k < sizeof words / sizeof *words; ++k) {
        unsigned n = (unsigned)strlen(words[k]);
        if (!strncasecmp(tag + i, words[k], n) &&
            (words[k][n - 1] == '.' ||
             (!alnum((unsigned char)tag[i + n]) && !letter2(tag + i + n))))
            return n;
    }
    return 0;
}

/* The names in a tag, each trimmed and none empty, in spans; the count. A bracketed feat. word
 * ("A (feat. B)") ends its name at the bracket's own close ("A (feat. B [Live])" gives "B [Live]"),
 * and what follows that up to the next separator is dropped; "A (feat. B; C)" gives B and C, and
 * one within another ("A (feat. B (ft. C); D)") leaves the outer's close to end D. ponytail: past
 * TAG_PARTS - 1 of them one in another, a close may stay in a name. */
static unsigned split_tag(const char *tag, int artists, struct span *spans) {
    unsigned len = (unsigned)strlen(tag), n = 0, start = 0;
    /* the feat. words' brackets open at i, their closes (0 in none), and the brackets like each
     * opened within it */
    char open[TAG_PARTS] = { 0 }, close[TAG_PARTS] = { 0 };
    int dropped = 0, in = 0, depth[TAG_PARTS] = { 0 };
    for (unsigned i = 0; i < len; ++i) {
        unsigned sep = 0, end = i;
        int opens = 0;
        if (tag[i] == open[in]) ++depth[in];
        if (tag[i] == close[in] && !depth[in]--) {
            if (!dropped) n = add_span(spans, n, tag, start, i);
            --in, dropped = 1, start = i + 1;
            continue;
        }
        if (tag[i] == ';') {
            sep = 1;
        } else if (tag[i] == ' ' && !strncmp(tag + i, " / ", 3)) {
            sep = 3;
        } else if (artists && (sep = feat_word(tag, i))) {
            unsigned j = i;
            while (j > start && blank(tag[j - 1])) --j;
            if (j > start && (tag[j - 1] == '(' || tag[j - 1] == '[')) end = j - 1, opens = 1;
        }
        if (!sep) continue;
        if (!dropped) n = add_span(spans, n, tag, start, end);
        dropped = 0;
        if (opens && in < TAG_PARTS - 1) {
            depth[in] -= tag[end] == open[in]; /* its own close ends this one */
            open[++in] = tag[end], close[in] = tag[end] == '(' ? ')' : ']', depth[in] = 0;
        }
        start = i + sep;
        i += sep - 1;
    }
    if (!dropped) n = add_span(spans, n, tag, start, len);
    return n;
}

/* 1 when name is one of tag's names, ASCII case aside. Both take the rule of artists. */
int tag_split_has(const char *tag, const char *name, int artists) {
    struct span spans[TAG_PARTS];
    if (!tag || !name || !*name) return 0;
    unsigned n = (unsigned)strlen(name);
    for (unsigned k = 0, m = split_tag(tag, artists, spans); k < m; ++k)
        if (spans[k].len == n && !strncasecmp(tag + spans[k].at, name, n)) return 1;
    return 0;
}

/* A name key for the set of names a list holds: its ASCII lower case, ordered by FNV-1a. */
struct seen {
    char **slot;
    unsigned mask;
};
/* 1 when s was not in t and is now (its own lower case copy), 0 when it was, -1 on no memory. */
static int seen_add(struct seen *t, const char *s) {
    unsigned h = fnv_lower(FNV_SEED, s), k = h & t->mask;
    for (; t->slot[k]; k = (k + 1) & t->mask) {
        const char *a = t->slot[k];
        unsigned i = 0;
        while (a[i] && (unsigned char)a[i] == (unsigned)lower_ascii((unsigned char)s[i])) ++i;
        if (!a[i] && !s[i]) return 0;
    }
    char *copy = calloc(1, strlen(s) + 1);
    if (!copy) return -1;
    for (unsigned i = 0; (copy[i] = (char)lower_ascii((unsigned char)s[i])); ++i) {}
    t->slot[k] = copy;
    return 1;
}

/* the rows' order: stock's name comparator (ringnav_name_cmp_pinyin, the one stock's list uses) */
static unsigned earlier(const void *a, const void *b) {
    unsigned out = 0;
    ringnav_name_cmp_pinyin((void *)a, (void *)b, &out);
    return out;
}
static int by_name(const void *a, const void *b) {
    void *x = *(void *const *)a, *y = *(void *const *)b;
    return earlier(x, y) ? -1 : earlier(y, x) ? 1 : 0;
}

/* The fields a row's name can sit in: each one equal to the whole tag takes the name's part. */
static const unsigned char name_fields[] = { REC_NAME, REC_TITLE, REC_ARTIST, REC_ALBUM_ARTIST,
                                             REC_GENRE };

/* A copy of the row, its name fields (those equal to tag) set to part; the deque copies the
 * strings, so the caller frees part after. Every field is tested before one is set. */
static void push_part(void *out, void *row, const char *tag, const char *part) {
    char rec[REC_SIZE];
    unsigned char whole[sizeof name_fields];
    memcpy(rec, row, REC_SIZE);
    for (unsigned k = 0; k < sizeof name_fields; ++k) {
        const char *s = P(rec, name_fields[k]);
        whole[k] = s && !strcmp(s, tag);
    }
    for (unsigned k = 0; k < sizeof name_fields; ++k)
        if (whole[k]) P(rec, name_fields[k]) = (void *)part;
    _deque_push_back(out, rec);
}

/* The Artists (0xf004) or Genres (0xf006) list stock loaded, in place: each row whose name splits
 * is replaced by its names, each name listed once, the list in stock's order and the Unknown row
 * last. Returns its size. Out of memory for the names the list stays as stock left it. The rows,
 * the copies and the new rows are three lists held at once; ponytail: a library's artist list is a
 * few thousand rows, so that is well under a megabyte, and the copies are made as split_in_place
 * makes them. */
int tag_split_list(int cls, void *list) {
    int genre = cls == 0xf006, artists = !genre;
    unsigned n = deque_size(list), rows = n, parts = 0, nn = 0, some = 0, i, j;
    if (!n || !(genre ? tag_split_genres() : tag_split_artists())) return (int)n;
    if (I(deque_at(list, n - 1), REC_ID) == -1) --rows;
    unsigned field = genre ? REC_GENRE : REC_ARTIST;
    char *split = calloc(rows, 1);
    struct seen t = { 0, 0 };
    void *news = 0, *out = 0, **arr = 0;
    struct span spans[TAG_PARTS];
    if (!split) return (int)n;
    for (i = 0; i < rows; ++i) { /* sized by the rows and their names' parts: one pass to count */
        const char *name = P(deque_at(list, i), field);
        unsigned m = name && *name ? split_tag(name, artists, spans) : 0;
        if (m == 1 && spans[0].at == 0 && spans[0].len == strlen(name)) m = 0;
        split[i] = m != 0, some |= m, parts += m ? m : 1;
    }
    if (!some) { /* a tag with no name in it (";") keeps its row too: its songs are in no other */
        free(split);
        return (int)n;
    }
    t.mask = 1;
    while (t.mask < 2 * parts) t.mask = t.mask * 2 + 1;
    t.slot = calloc(t.mask + 1, sizeof *t.slot);
    news = song_list(), out = song_list();
    if (!t.slot || !news || !out) goto done;
    for (i = 0; i < rows;
         ++i) /* a name that stays is in the set, so a part equal to it is dropped */
        if (!split[i] && seen_add(&t, P(deque_at(list, i), field) ?: "") < 0) goto done;
    for (i = 0; i < rows; ++i) {
        if (!split[i]) continue;
        const char *name = P(deque_at(list, i), field);
        unsigned m = split_tag(name, artists, spans);
        for (j = 0; j < m; ++j) {
            char *s = calloc(1, spans[j].len + 1);
            if (!s) goto done;
            memcpy(s, name + spans[j].at, spans[j].len), s[spans[j].len] = 0;
            int added = seen_add(&t, s);
            if (added > 0) {
                push_part(news, deque_at(list, i), name, s);
                ++nn;
            }
            free(s);
            if (added < 0) goto done;
        }
    }
    arr = calloc(1, (nn ? nn : 1) * sizeof *arr);
    if (!arr) goto done;
    for (j = 0; j < nn; ++j) arr[j] = deque_at(news, j);
    qsort(arr, nn, sizeof *arr, by_name);
    for (i = 0, j = 0;;) {
        while (i < rows && split[i]) ++i;
        if (i < rows && (j >= nn || !earlier(arr[j], deque_at(list, i))))
            _deque_push_back(out, deque_at(list, i++));
        else if (j < nn)
            _deque_push_back(out, arr[j++]);
        else
            break;
    }
    if (rows < n) _deque_push_back(out, deque_at(list, n - 1));
    deque_clear(list);
    deque_assign(list, out);
    n = deque_size(list);
done:
    if (t.slot) {
        for (unsigned k = 0; k <= t.mask; ++k) free(t.slot[k]);
        free(t.slot);
    }
    free(arr), free(split);
    if (news) deque_destroy(news);
    if (out) deque_destroy(out);
    return (int)n;
}

/* An artist's or a genre's page: list's rows whose tag at field names it among others take its
 * name, which what opens from a row, its hold menu and Album Skip ask by: the tag a grouped row
 * shows is one of its songs', and by that the album's other songs of the name would be left out.
 * The album's identity (album_cmp) has neither field. A row without memory keeps its tag. */
void tag_split_rows(void *list, unsigned field, const char *name, int artists) {
    char *s;
    if (!name || !*name || !(artists ? tag_split_artists() : tag_split_genres())) return;
    for (unsigned i = 0, n = deque_size(list); i < n; ++i) {
        char **tag = (char **)((char *)deque_at(list, i) + field);
        if (tag_split_has(*tag, name, artists) && strcasecmp(*tag, name) && (s = strdup(name)))
            free(*tag), *tag = s;
    }
}

struct buf {
    char *s;
    unsigned n, cap;
    int bad;
};
static void put(struct buf *b, const char *s, unsigned n) {
    if (b->bad) return;
    if (!b->s || b->n + n + 1 > b->cap) { /* no s is cap 0: said for clang-tidy */
        unsigned cap = (b->n + n + 1) * 2;
        char *s2 = realloc(b->s, cap);
        if (!s2) {
            b->bad = 1;
            return;
        }
        b->s = s2, b->cap = cap;
    }
    memcpy(b->s + b->n, s, n), b->n += n, b->s[b->n] = 0;
}

/* The library's tags that name a name among others, each as "'A; B'," in b. */
struct tags {
    const char *name;
    int artists;
    struct buf b;
};
static int tag_row(void *ctx, int argc, char **v, char **c) {
    struct tags *t = ctx;
    const char *tag = argc > 0 ? v[0] : 0;
    if (!tag || !strcasecmp(tag, t->name) || !tag_split_has(tag, t->name, t->artists)) return 0;
    if (t->b.n + 2 * (unsigned)strlen(tag) > TAG_IN_MAX) return 1;
    put(&t->b, "'", 1);
    for (; *tag; ++tag) put(&t->b, *tag == '\'' ? "''" : tag, *tag == '\'' ? 2 : 1);
    put(&t->b, "',", 2);
    return t->b.bad;
}
/* The SQL term for the songs whose tag in lhs's column names name among others ("lhs in ('A; B',
 * ...)"), freed by the caller; 0 when the library has none. lhs is the expression the stock term
 * compares: songer, the album artist's, or style. The tags are the library's own, so a name's songs
 * read from every spelling in it, and the exact test is the rule above, not LIKE's wildcards. Where
 * they come to more than TAG_IN_MAX, or could not all be read (no memory, the database busy), the
 * term is the query's own where, the name anywhere in the tag: never an empty page for want of room
 * (with no memory even for that, stock's query runs). The last name's term is kept until
 * library_gen moves: a page, its albums and Album Skip's tries ask for one name again and again, on
 * the UI thread. */
static char *split_term(const char *lhs, unsigned lhs_len, const char *name, int artists) {
    static struct {
        char *sql, *term; /* sql is the key: the column, its rule with it, and the name */
        unsigned gen;
    } last __attribute__((section(".scratch")));
    static int lock[6] __attribute__((section(".scratch"))); /* MIPS glibc's zeroed mutex */
    unsigned nlen = (unsigned)strlen(name), at = 0, gen = library_gen, known = 0;
    char *lit = calloc(1, 2 * nlen + 1), *sql = calloc(1, 2 * lhs_len + 2 * nlen + 128), *term = 0;
    struct tags t = { name, artists, { 0, 0, 0, 0 } };
    if (!lit || !sql) goto out;
    for (unsigned i = 0; i < nlen; ++i) { /* the name's ASCII lower case, quotes doubled */
        int c = lower_ascii((unsigned char)name[i]);
        if (c == '\'') lit[at++] = '\'';
        lit[at++] = (char)c;
    }
    lit[at] = 0;
    tk_snprintf(sql, 2 * lhs_len + 2 * nlen + 128,
                "select distinct %.*s from songtable where instr(lower(%.*s),'%s')>0", (int)lhs_len,
                lhs, (int)lhs_len, lhs, lit);
    pthread_mutex_lock(lock);
    if (last.sql && last.gen == gen && !strcmp(last.sql, sql)) {
        term = last.term ? strdup(last.term) : 0;
        known = term || !last.term;
    }
    pthread_mutex_unlock(lock);
    if (known) goto out;
    put(&t.b, lhs, lhs_len), put(&t.b, " in (", 5);
    if (!era_sql(sql, tag_row, &t)) { /* its own connection: no stock query is open yet */
        term = strdup(strstr(sql, " where ") + 7);
        goto out;
    }
    if (t.b.n > lhs_len + 5) {
        t.b.s[t.b.n - 1] = ')'; /* the last comma */
        term = t.b.s, t.b.s = 0;
    }
    pthread_mutex_lock(lock);
    free(last.sql), free(last.term);
    last.term = term ? strdup(term) : 0;
    last.sql = 0, last.gen = gen;
    if (last.term || !term) last.sql = sql, sql = 0;
    pthread_mutex_unlock(lock);
out:
    free(lit), free(sql), free(t.b.s);
    return term;
}

/* sql with each artist's or genre's "LHS like 'name'" term widened to
 *   (LHS like 'name' or LHS in ('tag', ...))
 * for the tags that name it among others (split_term). LHS is songer, the album artist expression
 * (ALBUM_ARTIST_OR_ARTIST, as library_query writes it) or style, and only with its switch on; any
 * other term is stock's, and so is one whose name starts with % (Search's and Also Appears On…'s:
 * the name anywhere in the tag already). The new text is a copy, freed by the caller, or 0 when no
 * term changes or there is no memory: stock then runs the SQL it has. Widening only adds songs, so
 * the rows a stock term matches are the same. ponytail: a name's first term reads songtable's
 * column once more, all of it (neither column has an index, where an album's songs are found by
 * theirs); a table of the split names would lift it. */
char *tag_split_sql(const char *sql) {
    static const char like[] = " like '";
    unsigned alen = (unsigned)strlen(ALBUM_ARTIST_OR_ARTIST);
    struct buf b = { 0, 0, 0, 0 };
    const char *from = sql, *p = sql, *k;
    int changed = 0;
    if (!sql || !strstr(sql, like) || (!tag_split_artists() && !tag_split_genres())) return 0;
    while ((k = strstr(p, like))) {
        const char *ls = 0, *q, *end;
        int artists = 0;
        if (k - sql >= (long)alen && k - alen >= from &&
            !strncmp(k - alen, ALBUM_ARTIST_OR_ARTIST, alen))
            ls = k - alen, artists = 1;
        else {
            const char *w = k;
            while (w > from && (alnum((unsigned char)w[-1]) || w[-1] == '_')) --w;
            if (k - w == 6 && !strncmp(w, "songer", 6))
                ls = w, artists = 1;
            else if (k - w == 5 && !strncmp(w, "style", 5))
                ls = w;
        }
        p = k + 1;
        if (!ls || k[sizeof like - 1] == '%' ||
            (artists ? !tag_split_artists() : !tag_split_genres()))
            continue;
        char *name = calloc(1, strlen(k) + 1), *term;
        unsigned nl = 0;
        int closed = 0;
        if (!name) {
            b.bad = 1;
            break;
        }
        for (q = k + sizeof like - 1; *q; ++q) {
            if (*q != '\'')
                name[nl++] = *q;
            else if (q[1] == '\'')
                name[nl++] = '\'', ++q;
            else {
                closed = 1;
                break;
            }
        }
        name[nl] = 0;
        if (!closed || !nl || !(q[1] == 0 || q[1] == ' ' || q[1] == ')')) {
            free(name);
            continue;
        }
        end = q + 1;
        term = split_term(ls, (unsigned)(k - ls), name, artists);
        free(name);
        if (!term) continue;
        put(&b, from, (unsigned)(ls - from));
        put(&b, "(", 1);
        put(&b, ls, (unsigned)(end - ls));
        put(&b, " or ", 4);
        put(&b, term, (unsigned)strlen(term));
        put(&b, ")", 1);
        free(term);
        if (b.bad) break;
        from = end, p = end, changed = 1;
    }
    if (changed) put(&b, from, (unsigned)strlen(from));
    if (!changed || b.bad) return free(b.s), (char *)0;
    return b.s;
}
