/* Appearance → Theme's installed themes (settings.c ringnav_display, after the built-ins): each
 * folder .q2/themes/<id> on the card (or Q2Pod/themes/<id>, until it is moved; id as a card app's,
 * valid_id) whose theme.txt is one to pick (card_theme_head: whole, a name, and a base that takes a
 * card theme's colours), by its name;
 * then "Theme" while the Studio's file applies, or is on the card beside a pick. The row ticked
 * is what this start runs (card_theme_on): the pick (IPOD THEME_ID names it), else "Theme", else
 * the built-in. A pick copies the theme's files to /mnt/data (copies), names it in THEME_ID, writes
 * its base as THEME with its preset, then its home and clock lines (pick_lines), and restarts
 * (card_theme_load reads the copy). "Theme" ends a pick and restarts. The App Store's worker
 * keeps the pick's copies in step with its theme (theme_sync, theme_removing).
 * Variant's rows (theme_variant_rows) pick among a collection's variants, merged over its theme.txt
 * (variant_text), and a pair's partner is copied beside the pick (CT_PAIR).
 * ponytail: rows in readdir's order, unsorted, as the Language page's. */
#include "card_paths.h"
#include "navigation.h"

#define TP_MAX 32
/* A pick's files, the theme folder's name and its copy: theme.txt, the one checked, the only one
 * required and CT_MAX at most, first, then the fonts and pictures, CT_FILE_MAX each but the last
 * three's CT_SMALL_MAX (LICENSE.txt is not copied). */
static const char *const copies[][3] = { { "theme.txt", CT_PICK, CT_PAIR },
                                         { "regular.ttf", CT_REGULAR },
                                         { "bold.ttf", CT_BOLD },
                                         { "bar.png", CT_BAR, CT_PAIR ".bar.png" },
                                         { "select.png", CT_SELECT, CT_PAIR ".select.png" },
                                         { "playing.png", CT_PLAYING, CT_PAIR ".playing.png" },
                                         { "backdrop.png", CT_BACKDROP, CT_PAIR ".backdrop.png" },
                                         { "overlay.png", CT_OVERLAY, CT_PAIR ".overlay.png" },
                                         { "mask.png", CT_MASK, CT_PAIR ".mask.png" },
                                         { "motion.png", CT_MOTION, CT_PAIR ".motion.png" },
                                         { "select2.png", CT_SELECT2, CT_PAIR ".select2.png" },
                                         { "marks.png", CT_MARKS, CT_PAIR ".marks.png" } };
#define TP_FILES (sizeof copies / sizeof *copies)
#define TP_LARGE (TP_FILES - 1 - 3) /* theme.txt first, three small sheets last */
/* Left free on /mnt/data (17.7 MB in all) after a pick's copies, for database.db and config.ini
 * to grow. */
#define TP_KEEP_MB 2
/* The rows' ids, a row's ctx its place; on, the ticked one's, -1 none. */
static struct {
    char id[TP_MAX][16];
    int on;
} tp __attribute__((section(".scratch")));

/* The first declared variant is the default. Keep the selected id in the staged copy
 * with its files, so a failed pick changes neither and a plain pick has no extra setting.
 * The App Store's copy uses its own list, separate from the open menu. */
struct variants {
    char id[TV_MAX][16], name[TV_MAX][CT_NAME];
    int n, on;
};
static struct variants menu __attribute__((section(".scratch")));

static void variants(struct variants *v, const char *text, const char *wanted) {
    v->n = v->on = 0;
    for (const char *q = text, *e; *q && v->n < TV_MAX; q = e + 1) {
        for (e = q; *e != '\n'; ++e)
            if (!*e) return;
        if (strncmp(q, "variant ", 8)) continue;
        const char *word = q + 8, *space = word;
        while (space < e && *space != ' ') ++space;
        char *id = v->id[v->n];
        if (space == e || space - word >= 16) continue;
        memcpy(id, word, space - word);
        id[space - word] = 0;
        unsigned len = (unsigned)(e - space - 1) - (e[-1] == '\r');
        if (!valid_id(id) || len >= CT_NAME || !card_words(v->name[v->n], space + 1, len)) continue;
        int i = 0;
        while (i < v->n && strcmp(id, v->id[i])) ++i;
        if (i != v->n) continue;
        if (wanted && !strcmp(id, wanted)) v->on = i;
        ++v->n;
    }
}

/* A variant can supply just pictures, a fragment of theme.txt, or a whole q2theme file.
 * Only a missing file falls back. Keep the root's base, partner and variant list. */
static char *variant_text(char *root, unsigned *n, const char *path, const char *id) {
    unsigned size = 0, end = *n;
    while (root[end - 1] == '\n' || root[end - 1] == '\r') --end;
    end -= 3; /* before the checked root's final end */
    char *file = 0;
    if (!card_absent(path) && !(file = read_all(path, CT_MAX, &size))) return 0;
    const char *s = file ? file : "";
    char *out = 0;
    if ((file && !size) || strlen(s) != size) goto done;
    if (!strncmp(s, "\xef\xbb\xbf", 3)) s += 3, size -= 3;
    while (size && (s[size - 1] == '\r' || s[size - 1] == '\n')) --size;
    int footer = size >= 3 && !memcmp(s + size - 3, "end", 3) && (size == 3 || s[size - 4] == '\n');
    if (footer) size -= 3;
    if (!strncmp(s, "q2theme", 7)) {
        if (!footer || strncmp(s, "q2theme 1", 9)) goto done;
        unsigned head = 9 + (s[9] == '\r');
        if (s[head] != '\n') goto done;
        size -= ++head;
        s += head;
    }
    for (unsigned i = 0; i < size; ++i) {
        if (i && s[i - 1] != '\n') continue;
        if (!strncmp(s + i, "variant ", 8) || !strncmp(s + i, "pair ", 5) ||
            !strncmp(s + i, "base ", 5))
            goto done;
    }
    unsigned total =
        end + size + (size && s[size - 1] != '\n') + strlen(id) + sizeof "variant-id \nend\n" - 1;
    if (total > CT_MAX || !(out = calloc(1, total + 1))) goto done;
    memcpy(out, root, end);
    memcpy(out + end, s, size);
    end += size;
    if (out[end - 1] != '\n') out[end++] = '\n';
    tk_snprintf(out + end, total + 1 - end, "variant-id %s\nend\n", id);
    *n = total;
done:
    free(file);
    return out;
}

/* Check the staged collection before replacing the installed one. Only the default
 * may live entirely in the root. Use the picker's reader without changing its menu. */
int theme_collection_ok(const char *folder) {
    struct variants v = { 0 };
    char path[128], name[CT_NAME];
    unsigned n = 0;
    tk_snprintf(path, sizeof path, "%s/theme.txt", folder);
    char *root = read_all(path, CT_MAX, &n);
    int base = root ? card_theme_head(root, n, name) : -1;
    if (base >= 0) variants(&v, root, 0);
    int ok = v.n >= 2;
    for (int i = 0; ok && i < v.n; ++i) {
        tk_snprintf(path, sizeof path, "%s/variants/%s", folder, v.id[i]);
        if (i && access(path, 0)) {
            ok = 0;
            break;
        }
        tk_snprintf(path, sizeof path, "%s/variants/%s/theme.txt", folder, v.id[i]);
        unsigned size = n;
        char *text = variant_text(root, &size, path, v.id[i]);
        ok = text && card_theme_head(text, size, name) == base;
        free(text);
    }
    free(root);
    return ok;
}

static void discard(int set) {
    for (unsigned k = 0; k < TP_FILES; ++k)
        if (copies[k][set]) unlink(copies[k][set]);
}

/* Copy the pick (column 1) or its partner (column 2, no fonts). A file the theme hasn't takes
 * its copy away. Return its base, or -1 with every copy as it was when its theme.txt is none to
 * pick, /mnt/data would keep less than TP_KEEP_MB free, a file there is past its cap, empty or
 * can't be read or written whole, or the card is gone after the reads (the bare mount point answers
 * ENOENT, as for a file the theme hasn't). Each file is staged beside its copy first; then the old
 * pick's theme.txt goes, the others move and the new theme.txt comes last, so while CT_PICK is
 * there every other copy is its theme's.
 * ponytail: a cut among the moves leaves no pick (this start runs the base) and copies of either
 * theme, read by nothing, which the next pick replaces or removes, as it does the .tmp files a cut
 * leaves (1232 KB at most, deleted before its room check); a failed rename there loses the old
 * pick, or leaves the new one without that file. */
static int copy_set(const char *id, const char *partner, int half, int theme, const char *wanted) {
    int set = partner ? 2 : 1;
    const char *dir = card_theme_dir(id);
    char path[96], vid[16] = "", tmp[TP_FILES][64], name[CT_NAME];
    int base = -1;
    /* a cut's, gone before the room is counted, and never to move in for a file not there */
    for (unsigned k = 0; k < TP_FILES; ++k)
        if (copies[k][set])
            tk_snprintf(tmp[k], sizeof *tmp, "%s.tmp", copies[k][set]), unlink(tmp[k]);
    /* Most sets fit in 1 MB. Check the reserve again after staging the actual files. */
    if (!card_room("/mnt/data", 1 + TP_KEEP_MB, 0)) return -1;
    unsigned k = 0;
    for (; k < TP_FILES; ++k) {
        if (!copies[k][set]) continue;
        unsigned n = 0;
        if (*vid)
            tk_snprintf(path, sizeof path, "%s/%s/variants/%s/%s", dir, id, vid, copies[k][0]);
        if (!*vid || card_absent(path)) {
            tk_snprintf(path, sizeof path, "%s/%s/%s", dir, id, copies[k][0]);
            if (k && card_absent(path)) continue;
        }
        unsigned cap = k <= TP_LARGE ? CT_FILE_MAX : CT_SMALL_MAX;
        char *b = read_all(path, k ? cap : CT_MAX, &n);
        if (!k) {
            base = b ? card_theme_head(b, n, name) : -1;
            if (!partner && base >= 0) {
                struct variants v;
                variants(&v, b, wanted);
                if (v.n) {
                    tk_snprintf(vid, sizeof vid, "%s", v.id[v.on]);
                    tk_snprintf(path, sizeof path, "%s/%s/variants/%s/theme.txt", dir, id, vid);
                    char *merged = variant_text(b, &n, path, vid);
                    free(b);
                    b = merged;
                    if (!b || card_theme_head(b, n, name) != base) base = -1;
                }
            }
            if (partner &&
                (base != theme || card_theme_pair(b, name) != 3 - half || strcmp(name, partner)))
                base = -1;
        }
        int ok = base >= 0 && b && blob_io(tmp[k], tmp[k], b, n, 1); /* renamed onto itself */
        free(b);
        if (!ok) break;
    }
    if (k < TP_FILES || !card_mounted() || !card_room("/mnt/data", TP_KEEP_MB, 0) ||
        (!card_absent(copies[0][set]) && unlink(copies[0][set]))) {
        for (k = 0; k < TP_FILES; ++k)
            if (copies[k][set]) unlink(tmp[k]);
        return -1;
    }
    if (!partner) discard(2); /* no old partner beside a new pick, even after a cut */
    for (k = TP_FILES; --k;)
        if (copies[k][set] && rename(tmp[k], copies[k][set])) unlink(copies[k][set]);
    /* pick_copy publishes the primary after saving its id. */
    return partner && rename(*tmp, copies[0][set]) ? -1 : base;
}
void theme_unpick(void) {
    discard(1);
    discard(2);
}

/* A second, optional set, sharing the pick's fonts and layout. Follow one reciprocal link only.
 * A missing partner or too little room for its copies leaves the pick usable on its own. */
static int copy_pair(const char *id, const char *changed, int removing) {
    unsigned n = 0;
    char *b = read_all(CT_PICK, CT_MAX, &n), other[16], name[CT_NAME];
    int base = b ? card_theme_head(b, n, name) : -1;
    int half = base >= 0 ? card_theme_pair(b, other) : 0;
    free(b);
    if (!half || !strcmp(id, other) || (changed && strcmp(changed, other))) return 0;
    if (removing)
        discard(2);
    else if (copy_set(other, id, half, base, 0) < 0)
        return -1;
    unlink(CT_TRY);
    return half;
}
static int pick_copy(const char *id, const char *wanted, int selecting) {
    int base = copy_set(id, 0, 0, 0, wanted);
    if (base < 0) return -1;
    if (selecting) theme_remember(); /* still the running pick's id */
    /* A cut while changing ids leaves no pick, never the new theme with the old theme's
     * preferences, even on the same base. Variants and store refreshes keep the id. */
    char old[256];
    int change = selecting && !wanted;
    if (change) {
        theme_id(old);
        if (toolsWriteConfig("/mnt/data/config.ini", "IPOD", "THEME_ID", id)) {
            unlink(CT_PICK ".tmp");
            return -1;
        }
    }
    if (rename(CT_PICK ".tmp", CT_PICK)) {
        if (change) toolsWriteConfig("/mnt/data/config.ini", "IPOD", "THEME_ID", old);
        return -1;
    }
    unlink(CT_TRY);
    copy_pair(id, 0, 0);
    return base;
}

/* IPOD THEME_ID, the pick's theme, into id (256 bytes, a config line): 1 when it names one. */
int theme_id(char *id) {
    *id = 0; /* stock leaves it alone when the key is missing */
    toolsReadConfig("/mnt/data/config.ini", "IPOD", "THEME_ID", id, "");
    return *id != 0;
}
/* The App Store's worker, after theme id's install or update: the pick's copies taken again while
 * it is the pick, or just its partner when that changed, and the toast for the next start.
 * ponytail: no lock with the mount's sync, whose new Studio file ends a pick; the two at once can
 * keep the pick. */
const char *theme_sync(const char *id) {
    char was[256];
    if (!theme_id(was) || access(CT_PICK, 0)) return 0;
    if (strcmp(was, id)) {
        int copied = copy_pair(was, id, 0);
        if (!copied) return 0;
        if (copied < 0) return N_("Could not save theme");
    } else {
        unsigned n = 0;
        char *b = read_all(CT_PICK, CT_MAX, &n), vid[16];
        if (!b) return N_("Could not save theme");
        card_theme_words(b, "variant-id ", vid, sizeof vid);
        free(b);
        if (pick_copy(id, vid, 0) < 0) return N_("Could not save theme");
    }
    return N_("Theme saved. Restart to apply");
}
/* The App Store's worker, after theme id's remove: while it is the pick, its copies and count go,
 * its base shows from the next start, and the toast that says so; else 0. THEME_ID stays
 * (config.ini is the UI thread's to write): without its copy it names no pick. */
const char *theme_removing(const char *id) {
    char was[256];
    if (!theme_id(was) || access(CT_PICK, 0)) return 0;
    if (!strcmp(was, id))
        theme_unpick(), unlink(CT_TRY);
    else if (!copy_pair(was, id, 1))
        return 0;
    return N_("Theme removed. Restart to finish");
}

/* After its base's preset, a pick's own (FORMAT.md): its copy's last "home split|full" line as
 * Home, "clock off|on" as Time in Title, and "playing left|centred|centred 1.x" as Now Playing
 * layout, written whatever the preset left (it compares with the running values); a last line out
 * of shape, or none, writes nothing. A last "corners R X Y" line turns Rounded Corners on, which
 * its shape shows under. A returning pick (palette >= 0) already has its saved layout and starts on
 * its own saved accent. */
static void pick_lines(int palette) {
    static const struct {
        int setting;
        const char *key, *values[3];
    } says[] = { { SETTING_HOME, "home ", { "split", "full" } },
                 { SETTING_TIMETITLE, "clock ", { "off", "on" } },
                 { SETTING_NPCENTRED, "playing ", { "left", "centred", "centred 1.x" } } };
    unsigned n = 0;
    char *b = read_all(CT_PICK, CT_MAX, &n), words[12];
    for (unsigned k = 0; palette < 0 && b && k < sizeof says / sizeof *says; ++k) {
        if (!card_theme_words(b, says[k].key, words, sizeof words)) continue;
        for (int v = 0; v < 3 && says[k].values[v]; ++v)
            if (!strcmp(words, says[k].values[v]))
                /* Installed themes use the shared keys even when picked from Classic. */
                write_int_config(v, "IPOD", setting_keys[says[k].setting]);
    }
    unsigned char round[3];
    if (palette < 0 && b && card_theme_words(b, "corners ", words, sizeof words) &&
        card_theme_corners(words, round))
        write_int_config(1, "IPOD", option_key(theme(), SETTING_ROUNDED));
    card_theme_accent_restore(palette < 0 ? 0 : palette);
    /* A manual pick shows the selected half. Auto keeps the owner's schedule. */
    char other[16];
    int half = b && st.light != 2 && !access(CT_PAIR, 0) ? card_theme_pair(b, other) : 0;
    if (half) write_int_config(half - 1, "IPOD", "LIGHT");
    free(b);
}
static int save_pick(const char *id, const char *vid) {
    int base;
    /* held for an App Store job (shelf_hold_restart), as every restart asked for: its theme_sync
     * shares pick_copy's files, and a check writes none */
    if (shelf_hold_restart() || !restart_asked()) return 0;
    if ((base = pick_copy(id, vid, 1)) < 0) {
        toast(tr("Could not save theme"));
        return 0;
    }
    pick_lines(restart_into(SETTING_THEME, base, id));
    ringnav_reboot();
    return 0;
}
static int store_pick(void *ctx, event_t *event) {
    int i = (int)(long)ctx;
    return i == tp.on ? 0 : save_pick(tp.id[i], 0);
}

const char *theme_variant_name(void) {
    if (card_theme_on() != 2) return 0;
    unsigned n = 0;
    char *b = read_all(CT_PICK, CT_MAX, &n), id[16];
    if (!b) return 0;
    card_theme_words(b, "variant-id ", id, sizeof id);
    variants(&menu, b, id);
    free(b);
    return menu.n ? menu.name[menu.on] : 0;
}
static int variant_pick(void *ctx, event_t *event) {
    int i = (int)(long)ctx;
    char id[256];
    if (i < 0 || i >= menu.n || i == menu.on || !theme_id(id) || !valid_id(id)) return 0;
    return save_pick(id, menu.id[i]);
}
void theme_variant_rows(widget_t *view) {
    for (int i = 0; i < menu.n; ++i) pick_row(view, menu.on == i, menu.name[i], variant_pick, i);
}

static int studio_pick(void *ctx, event_t *event) {
    if (card_theme_on() == 2) restart_confirm(SETTING_THEME, st.theme);
    return 0;
}

void theme_pick_rows(widget_t *view) {
    char was[256] = "", path[64], name[CT_NAME];
    int on = card_theme_on(), k = 0;
    if (on == 2) theme_id(was);
    tp.on = -1;
    static const char *const dirs[] = { SD_THEMES, OLD_THEMES };
    for (int pass = 0; pass < 2 && k < TP_MAX; ++pass) {
        void *d = opendir(dirs[pass]);
        for (struct dirent *e; d && k < TP_MAX && (e = readdir(d));) {
            unsigned n = 0;
            if (!valid_id(e->d_name) || strcmp(card_theme_dir(e->d_name), dirs[pass])) continue;
            tk_snprintf(path, sizeof path, "%s/%s/theme.txt", dirs[pass], e->d_name);
            char *b = read_all(path, CT_MAX, &n);
            int base = b ? card_theme_head(b, n, name) : -1;
            free(b);
            if (base < 0) continue;
            tk_snprintf(tp.id[k], sizeof tp.id[k], "%s", e->d_name);
            if (!strcmp(was, tp.id[k])) tp.on = k;
            pick_row(view, tp.on == k, name, store_pick, k);
            ++k;
        }
        if (d) closedir(d);
    }
    /* What runs is ticked with no row listed too (the card out, its folder gone): the pick by its
     * name, a row a press leaves (ctx -1, tp.on's), and "Theme" while the Studio file applies. Show
     * "Theme" otherwise only beside a running pick while the Studio's file is on the card, where a
     * press ends the pick (elsewhere a press would do nothing). */
    if (on == 2 && tp.on < 0) pick_row(view, 1, card_theme_name(), store_pick, -1);
    if (on == 1 || (on == 2 && !access(studio_file(), 0)))
        pick_row(view, on == 1, tr("Theme"), studio_pick, 0);
}
