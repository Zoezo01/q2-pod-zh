#ifndef Q2_CARD_PATHS_H
#define Q2_CARD_PATHS_H
#include "peq.h"
#ifdef PEQ_HOST
#include <errno.h>
#include <sys/stat.h>
#endif

#define SD_ROOT PEQ_ROOT "/mnt/mmc"
#define SD_POD SD_ROOT "/.q2"
#define SD_OLD SD_ROOT "/Q2Pod"
#define SD_APPS SD_POD "/apps"
#define SD_STORE SD_POD "/store"
#define STORE_ART SD_STORE "/icons" /* .png, .list: netupdate.c icons_fetch */
#define SD_DATA SD_POD "/data"
#define SD_THEMES SD_POD "/themes"
#define OLD_THEMES SD_OLD "/themes"

/* A lookup error other than ENOENT isn't permission to replace a destination. */
static inline int card_absent(const char *path) {
    return access(path, 0) && *__errno_location() == 2;
}

/* An existing track, a missing one, or -1 when a card error leaves its status unknown. */
static inline int card_present(const char *path) {
    if (!access(path, 0)) return 1;
    int e = *__errno_location();
    return e == 2 /* ENOENT */ || e == 20 /* ENOTDIR */ ? 0 : -1;
}

static inline void card_mkdir(const char *dir) {
    mkdir(SD_POD, 0755);
    if (strcmp(dir, SD_POD)) mkdir(dir, 0755);
}

/* Resolve a family once, including the names used to publish or roll back a write. */
typedef struct {
    const char *file, *tmp, *backup;
} card_files;
static inline int card_in_data(const card_files *paths) {
    return !strncmp(paths->file, SD_DATA "/", sizeof SD_DATA);
}
static inline void data_parent(const card_files *paths) {
    if (card_in_data(paths)) card_mkdir(SD_DATA);
}
#define CARD_FILES(path, ext) { path, path ".tmp", path ext }
static inline const card_files *card_ratings(void) {
    static const card_files old = CARD_FILES(SD_ROOT "/.ratings.tsv", ".1"),
                            pod = CARD_FILES(SD_DATA "/ratings.tsv", ".1");
    if (!access(pod.file, 0)) return &pod;
    return !access(old.file, 0) || (access(pod.backup, 0) && !access(old.backup, 0)) ? &old : &pod;
}
static inline const card_files *card_log(void) {
    static const card_files old = CARD_FILES(SD_ROOT "/.scrobbler.log", ".sent"),
                            pod = CARD_FILES(SD_DATA "/scrobbler.log", ".sent");
    /* A desktop uploader may still be draining the root log. Never alternate between two queues. */
    if (!access(old.file, 0)) return &old;
    return access(pod.file, 0) && !access(old.backup, 0) ? &old : &pod;
}
static inline const card_files *card_ini(void) {
    static const card_files old = CARD_FILES(SD_ROOT "/.scrobble.ini", ""),
                            pod = CARD_FILES(SD_DATA "/scrobble.ini", "");
    return access(pod.file, 0) && !access(old.file, 0) ? &old : &pod;
}

#define APP_DIR_SIZE (sizeof SD_APPS + 16)
int shelf_fixed(const char *id);
int card_app_at(const char *dir, const char *id, char raw[512]);
int card_app_dir(char *dir, const char *id);

#ifndef PEQ_HOST
/* One manifest per id, even on a card holding both installations. */
typedef struct {
    void *folder;
    int pass;
    char dir[APP_DIR_SIZE], raw[512];
    const char *id;
} card_apps;
int card_app_next(card_apps *it);
void card_prepare(void);
int card_ready(void);
void card_layout(void);
void card_away(void);
int addon_busy(const char *id);
int shelf_working(void);
void shelf_card_away(void);
const char *card_theme_dir(const char *id);
const char *studio_file(void);
int studio_valid(const char *path);
void scrobble_card_away(void);
void ratings_card_away(void);
#endif
#endif
