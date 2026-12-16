/* Appearance → Theme's installed themes (settings.c ringnav_display, after the built-ins): each
 * folder Q2Pod/themes/<id> on the card (id as a card app's, valid_id) whose theme.txt is one to
 * pick (card_theme_head: whole, a name, and a base that takes a card theme's colours), by its name;
 * then Card Theme while the Studio's file applies, or is on the card beside a pick. The row ticked
 * is what this start runs (card_theme_on): the pick (IPOD THEME_ID names it), else Card Theme, else
 * the built-in. A pick copies the theme's files to /mnt/data (copies), names it in THEME_ID, writes
 * its base as THEME with its preset, then its home and clock lines (pick_lines), and restarts
 * (card_theme_load reads the copy); Card Theme ends a pick and restarts. The App Store's worker
 * keeps the pick's copies in step with its theme (theme_sync, theme_removing).
 * ponytail: rows in readdir's order, unsorted, as the Language page's. */
#include "navigation.h"
extern int ringnav_reboot(void);

#define TP_DIR "/mnt/mmc/Q2Pod/themes"
#define TP_MAX 32
/* A pick's files, the theme folder's name and its copy: theme.txt, the one checked, the only one
 * required and CT_MAX at most, first, then the fonts and pictures, CT_FILE_MAX each but the last
 * two's CT_SMALL_MAX (LICENSE.txt is not copied). */
static const char *const copies[][2] = {
    { "theme.txt", CT_PICK },        { "regular.ttf", CT_REGULAR }, { "bold.ttf", CT_BOLD },
    { "bar.png", CT_BAR },           { "select.png", CT_SELECT },   { "playing.png", CT_PLAYING },
    { "backdrop.png", CT_BACKDROP }, { "overlay.png", CT_OVERLAY }, { "mask.png", CT_MASK },
    { "motion.png", CT_MOTION },     { "select2.png", CT_SELECT2 }
};
#define TP_FILES (sizeof copies / sizeof *copies)
/* The room a pick asks of /mnt/data before TP_KEEP_MB's, in card_room's whole MB: every file at
 * its cap, staged beside the copy it replaces, 912 KB, so 1 MB, as one theme.txt alone is. */
#define TP_ROOM ((CT_MAX + (TP_FILES - 3) * CT_FILE_MAX + 2 * CT_SMALL_MAX + (1u << 20) - 1) >> 20)
/* Left free on /mnt/data (17.7 MB in all) after a pick's copies, for database.db and config.ini
 * to grow. */
#define TP_KEEP_MB 2
/* The rows' ids, a row's ctx its place; on, the ticked one's, -1 none. */
static struct {
    char id[TP_MAX][16];
    int on;
} tp __attribute__((section(".scratch")));

/* Theme id's files from the card into their copies, a file it hasn't taking its copy away, and the
 * count off (a new copy's): its base, or -1 with every copy as it was when its theme.txt is none to
 * pick, /mnt/data would keep less than TP_KEEP_MB free, a file there is past its cap, empty or
 * can't be read or written whole, or the card is gone after the reads (the bare mount point answers
 * ENOENT, as for a file the theme hasn't). Each file is staged beside its copy first; then the old
 * pick's theme.txt goes, the others move and the new theme.txt comes last, so while CT_PICK is
 * there every other copy is its theme's.
 * ponytail: a cut among the moves leaves no pick (this start runs the base) and copies of either
 * theme, read by nothing, which the next pick replaces or removes, as it does the .tmp files a cut
 * leaves (912 KB at most, deleted before its room check); a failed rename there loses the old pick,
 * or leaves the new one without that file. */
static int pick_copy(const char *id) {
    char path[64], tmp[TP_FILES][64], name[CT_NAME];
    int base = -1;
    /* a cut's, gone before the room is counted, and never to move in for a file not there */
    for (unsigned k = 0; k < TP_FILES; ++k)
        tk_snprintf(tmp[k], sizeof *tmp, "%s.tmp", copies[k][1]), unlink(tmp[k]);
    if (!card_room("/mnt/data", TP_ROOM + TP_KEEP_MB, 0)) return -1;
    unsigned k = 0;
    for (; k < TP_FILES; ++k) {
        unsigned n = 0;
        tk_snprintf(path, sizeof path, TP_DIR "/%s/%s", id, copies[k][0]);
        if (k && access(path, 0) && *__errno_location() == 2) continue; /* ENOENT */
        char *b = read_all(path, !k ? CT_MAX : k < TP_FILES - 2 ? CT_FILE_MAX : CT_SMALL_MAX, &n);
        if (!k) base = b ? card_theme_head(b, n, name) : -1;
        int ok = base >= 0 && b && blob_io(tmp[k], tmp[k], b, n, 1); /* renamed onto itself */
        free(b);
        if (!ok) break;
    }
    if (k < TP_FILES || !card_mounted()) {
        for (k = 0; k < TP_FILES; ++k) unlink(tmp[k]);
        return -1;
    }
    unlink(CT_PICK);
    for (k = TP_FILES; --k;)
        if (rename(tmp[k], copies[k][1])) unlink(copies[k][1]); /* none staged: the old goes */
    if (rename(*tmp, CT_PICK)) return -1;
    unlink(CT_TRY);
    return base;
}
void theme_unpick(void) {
    for (unsigned k = 0; k < TP_FILES; ++k) unlink(copies[k][1]);
}

/* IPOD THEME_ID, the pick's theme, into id (256 bytes, a config line): 1 when it names one. */
int theme_id(char *id) {
    toolsReadConfig("/mnt/data/config.ini", "IPOD", "THEME_ID", id, "");
    return *id != 0;
}
/* Theme id the pick: THEME_ID names it and its copy is there. */
static int picked(const char *id) {
    char was[256];
    theme_id(was);
    return !strcmp(was, id) && !access(CT_PICK, 0);
}
/* The App Store's worker, after theme id's install or update: the pick's copies taken again while
 * it is the pick, and the toast that says so (sh_wait's, for the start that applies it), else 0.
 * ponytail: no lock with the mount's sync, whose new Studio file ends a pick; the two at once can
 * keep the pick. */
const char *theme_sync(const char *id) {
    if (!picked(id)) return 0;
    return pick_copy(id) < 0 ? N_("Could not save card theme")
                             : N_("Card theme saved. Restart to apply");
}
/* The App Store's worker, before theme id's remove: while it is the pick, its copies and count go,
 * its base shows from the next start, and the toast that says so; else 0. THEME_ID stays
 * (config.ini is the UI thread's to write): without its copy it names no pick. */
const char *theme_removing(const char *id) {
    if (!picked(id)) return 0;
    theme_unpick(), unlink(CT_TRY);
    return N_("Card theme removed. Restart to finish");
}

/* After its base's preset, a pick's own (FORMAT.md): its copy's last "home split|full" line as Home
 * and "clock off|on" as Time in Title, written whatever the preset left (it compares with the
 * running values); a last line out of shape, or none, writes nothing. */
static void pick_lines(void) {
    static const char *const says[][3] = { { "home ", "split", "full" },
                                           { "clock ", "off", "on" } };
    unsigned n = 0;
    char *b = read_all(CT_PICK, CT_MAX, &n), w[6];
    for (int k = 0; b && k < 2; ++k) {
        card_theme_words(b, says[k][0], w, sizeof w);
        for (int v = 0; v < 2; ++v)
            if (!strcmp(w, says[k][1 + v]))
                write_int_config(v, "IPOD",
                                 option_key(theme(), k ? SETTING_TIMETITLE : SETTING_HOME));
    }
    free(b);
}
static int store_pick(void *ctx, event_t *event) {
    int i = (int)(long)ctx, base;
    if (i == tp.on) return 0;
    /* held for an App Store job (shelf_hold_restart), as every restart asked for: its theme_sync
     * shares pick_copy's files, and a check writes none */
    if (shelf_hold_restart() || !restart_asked()) return 0;
    if ((base = pick_copy(tp.id[i])) < 0) {
        toast(tr("Could not save card theme"));
        return 0;
    }
    toolsWriteConfig("/mnt/data/config.ini", "IPOD", "THEME_ID", tp.id[i]);
    restart_into(SETTING_THEME, base);
    pick_lines();
    ringnav_reboot();
    return 0;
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
    void *d = opendir(TP_DIR);
    for (struct dirent *e; d && k < TP_MAX && (e = readdir(d));) {
        unsigned n = 0;
        if (!valid_id(e->d_name)) continue;
        tk_snprintf(path, sizeof path, TP_DIR "/%s/theme.txt", e->d_name);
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
    /* What runs is ticked with no row listed too (the card out, its folder gone): the pick by its
     * name, a row a press leaves (ctx -1, tp.on's), and Card Theme while it applies; else Card
     * Theme only beside a running pick while the Studio's file is on the card, where a press ends
     * the pick (elsewhere a press would do nothing). */
    if (on == 2 && tp.on < 0) pick_row(view, 1, card_theme_name(), store_pick, -1);
    if (on == 1 || (on == 2 && !access(CT_SRC, 0)))
        pick_row(view, on == 1, tr("Card Theme"), studio_pick, 0);
}
