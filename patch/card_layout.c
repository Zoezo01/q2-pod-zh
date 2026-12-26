/* Card layout (docs/internals.md). No migration flag: the files on this mount are the record.
 * Every move is a single rename within the card, with a reader for either side. */
#include "navigation.h"
#include "card_paths.h"
#include "card_sync.h"

int card_app_next(card_apps *it) {
    while (it->pass < 2) {
        if (!it->folder) it->folder = opendir(it->pass ? SD_ROOT : SD_APPS);
        struct dirent *e;
        while (it->folder && (e = readdir(it->folder))) {
            if (it->pass && e->d_name[0] != '.') continue;
            it->id = e->d_name + it->pass;
            if (!valid_id(it->id)) continue;
            if (!it->pass) {
                snprintf(it->dir, sizeof it->dir, SD_APPS "/%s", it->id);
                if (!shelf_fixed(it->id) && card_app_at(it->dir, it->id, it->raw)) return 1;
                continue;
            }
            if (card_app_dir(it->dir, it->id)) continue; /* already listed above */
            char path[64];
            snprintf(path, sizeof path, "%s/q2app", it->dir);
            if (state_read(path, it->raw, sizeof it->raw)) return 1;
        }
        if (it->folder) closedir(it->folder);
        it->folder = 0;
        ++it->pass;
    }
    return 0;
}

static int theme_valid(const char *dir, const char *id) {
    char path[64], name[CT_NAME];
    unsigned n;
    snprintf(path, sizeof path, "%s/%s/theme.txt", dir, id);
    char *text = read_all(path, CT_MAX, &n);
    int ok = text && card_theme_head(text, n, name) >= 0;
    free(text);
    return ok;
}

/* Only parse both when there is a collision. The Store can repair an outdated theme in place. */
const char *card_theme_dir(const char *id) {
    char path[64];
    snprintf(path, sizeof path, OLD_THEMES "/%s/theme.txt", id);
    if (access(path, 0)) return SD_THEMES;
    snprintf(path, sizeof path, SD_THEMES "/%s/theme.txt", id);
    return !access(path, 0) && (theme_valid(SD_THEMES, id) || !theme_valid(OLD_THEMES, id))
               ? SD_THEMES
               : OLD_THEMES;
}

/* On FAT a rename can leave the new entry's size and first cluster waiting for writeback
 * (card_sync.h). Sync once after all successful moves, before returning the card to the UI. */
static int unsynced __attribute__((section(".scratch")));
static int move(const char *from, const char *to) {
    if (rename(from, to)) return 0;
    unsynced = 1;
    return 1;
}

static int move_file(const char *from, const char *to, const char *parent) {
    if (file_mode(from) != 0100000 || !card_absent(to)) return 0;
    card_mkdir(parent);
    return move(from, to);
}

static void themes_move(void) {
    char from[64], to[64];
    void *d = opendir(OLD_THEMES);
    for (struct dirent *e; d && (e = readdir(d));) {
        const char *id = e->d_name;
        if (!valid_id(id) || !theme_valid(OLD_THEMES, id)) continue;
        snprintf(from, sizeof from, OLD_THEMES "/%s", id);
        snprintf(to, sizeof to, SD_THEMES "/%s", id);
        if (card_absent(to)) {
            card_mkdir(SD_THEMES);
            move(from, to);
        }
    }
    if (d) closedir(d), rmdir(OLD_THEMES);
    if (studio_valid(SD_OLD "/theme.txt"))
        move_file(SD_OLD "/theme.txt", SD_POD "/theme.txt", SD_POD);
    /* Studio's numbered pictures only. The folder may hold the owner's originals too. */
    d = opendir(SD_OLD "/images");
    for (struct dirent *e; d && (e = readdir(d));) {
        const char *s = e->d_name;
        if (strlen(s) != 9 || strncmp(s, "art", 3) || s[3] < '0' || s[3] > '2' || s[4] < '0' ||
            s[4] > '9' || !strncmp(s + 3, "00", 2) || (s[3] == '2' && s[4] > '4') ||
            (strcmp(s + 5, ".jpg") && strcmp(s + 5, ".gif")))
            continue;
        snprintf(from, sizeof from, SD_OLD "/images/%s", s);
        snprintf(to, sizeof to, SD_POD "/images/%s", s);
        move_file(from, to, SD_POD "/images");
    }
    if (d) closedir(d), rmdir(SD_OLD "/images");
    move_file(SD_OLD "/boot/boot-logo.jpg", SD_POD "/boot/boot-logo.jpg", SD_POD "/boot");
    rmdir(SD_OLD "/boot");
    rmdir(SD_OLD);
}

static void store_move(void) {
    move_file(SD_POD "/sources.list", SD_STORE "/sources.list", SD_STORE);
    move_file(SD_POD "/themes.list", SD_STORE "/themes.list", SD_STORE);
    if (file_mode(SD_POD "/staging") == 0040000 && card_absent(SD_STORE "/staging")) {
        card_mkdir(SD_STORE);
        move(SD_POD "/staging", SD_STORE "/staging");
    }
    void *d = opendir(SD_APPS);
    for (struct dirent *e; d && (e = readdir(d));) {
        const char *ext = strrchr(e->d_name, '.');
        char id[16], from[64], to[64];
        if (!ext || (strcmp(ext, ".tag") && strcmp(ext, ".files")) ||
            ext - e->d_name >= (int)sizeof id)
            continue;
        memcpy(id, e->d_name, ext - e->d_name);
        id[ext - e->d_name] = 0;
        if (!valid_id(id)) continue;
        snprintf(from, sizeof from, SD_APPS "/%s", e->d_name);
        snprintf(to, sizeof to, SD_STORE "/apps/%s", e->d_name);
        if (file_mode(from) != 0100000 || !card_absent(to)) continue;
        card_mkdir(SD_STORE);
        mkdir(SD_STORE "/apps", 0755);
        move(from, to);
    }
    if (d) closedir(d), rmdir(SD_APPS);
}

static void apps_move(void) {
    void *d = opendir(SD_ROOT);
    for (struct dirent *e; d && (e = readdir(d));) {
        const char *id = e->d_name + 1;
        char from[64], to[64];
        if (*e->d_name != '.' || !valid_id(id) || shelf_fixed(id)) continue;
        snprintf(from, sizeof from, SD_ROOT "/.%s", id);
        snprintf(to, sizeof to, SD_APPS "/%s", id);
        char raw[512];
        if (!card_absent(to) || !card_app_at(from, id, raw) || addon_busy(id)) continue;
        card_mkdir(SD_APPS);
        move(from, to);
    }
    if (d) closedir(d);
}

static void data_move(void) {
    /* Sync the backup under its new name before moving the live file, so both renames
     * never depend on the same final sync. Undo the move if the live file can't follow. */
    const char *old = SD_ROOT "/.ratings.tsv", *backup = SD_ROOT "/.ratings.tsv.1";
    const char *live = SD_DATA "/ratings.tsv", *saved = SD_DATA "/ratings.tsv.1";
    if (card_absent(old))
        move_file(backup, saved, SD_DATA);
    else if (card_absent(live)) {
        if (move_file(backup, saved, SD_DATA)) {
            if ((!sync_file(saved) || !move_file(old, live, SD_DATA)) && card_absent(backup))
                move(saved, backup);
        } else if (card_absent(backup) &&
                   (card_absent(saved) || (file_mode(saved) == 0100000 && sync_file(saved))))
            move_file(old, live, SD_DATA);
    }
    if (scrobble_busy()) return;
    move_file(SD_ROOT "/.scrobble.ini", SD_DATA "/scrobble.ini", SD_DATA);
    if (card_absent(SD_ROOT "/.scrobbler.log"))
        move_file(SD_ROOT "/.scrobbler.log.sent", SD_DATA "/scrobbler.log.sent", SD_DATA);
}

void card_layout(void) {
    if (!shelf_working()) {
        if (!access(SD_OLD, 0)) themes_move();
        store_move();
        apps_move();
    }
    data_move();
    if (unsynced) system("sync");
    unsynced = 0;
}
