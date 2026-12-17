/* Reset Settings: take player preferences to another Q2. The card supplies only bounded numbers.
 * All section and key names come from the firmware, all other lines from this player's config. */
#include "navigation.h"

#define CONFIG "/mnt/data/config.ini"
#define BACKUP "/mnt/mmc/Q2 Pod Settings.q2"
#define CONFIG_MAX 32768
#define BACKUP_MAGIC 0x31533251 /* Q2S1 */
extern int ringnav_reboot(void);

enum { PLAY, SYS, POD, IPOD, SECTIONS };
static const char *const headers[] = { "[PLAYSET]", "[SYSSET]", "[Q2POD]", "[IPOD]" };

typedef struct {
    const char *key;
    int section, count;
} option;

/* Numeric settings outside the Display and pod_rows tables. No volume, gain, output routing,
 * credentials, file paths, or settings that name an app or a device. */
static const option extra[] = {
    { "MEMORYPLAY", PLAY, 3 },
    { "GAPLESS", PLAY, 2 },
    { "JUMPFOLDER", PLAY, 2 },
    { "COVERMODE", PLAY, 2 },
    { "FOLDERCOVER", PLAY, 2 },
    { "ARTISTTYPE", PLAY, 2 },
    { "ALBUMTYPE", PLAY, 2 },
    { "KEYTONE", SYS, 2 },
    { "TIME24H", SYS, 2 },
    { "SCREENSAVER", SYS, 2 },
    { "SSAVERTIMESHOW", SYS, 2 },
    { "QSVOLUME", POD, 2 },
    { "WHEELSENSITIVITY", POD, 201 },
    { "RESUMEMIN", POD, 121 },
    { "XFADE", POD, 2 },
    { "XFADESEC", POD, 16 },
    { "MONO", POD, 2 },
    { "SWAPLR", POD, 2 },
    { "NIGHTSHIFT", POD, 3 },
    { "NIGHTK", POD, NS_COOL + 1 },
    { "NIGHTFROM", POD, 2360 },
    { "NIGHTUNTIL", POD, 2360 },
    { "LIGHTFROM", IPOD, 2360 },
    { "LIGHTUNTIL", IPOD, 2360 },
    { "MINIMAL_ACCENT", IPOD, ACCENT_N },
};

/* Power's warnings, output and connection policies and the Home app shortcut stay local. */
static const unsigned char portable[] = {
    POD_WAKE,          POD_ARTIST_CF,       POD_YEAR_OLD,       POD_LOCKCLOCK,
    POD_ARTIST_AZ,     POD_VOL_GUARD,       POD_HOLD_HOME,      POD_SMART_WIFI,
    POD_BIG_LIB,       POD_PL_CF,           POD_SCAN_DURATIONS, POD_CF_POSITION,
    POD_HIDE_STREAM,   POD_HIDE_FOLDER,     POD_REMIND_DAILY,   POD_HIDE_APPS,
    POD_HIDE_GAMES,    POD_HIDE_STORE,      POD_HIDE_HIRES,     POD_CF_ART_LOG,
    POD_CF_DUP_ALBUMS, POD_CF_DUP_SONGS,    POD_LOCKLAYOUT,     POD_LOCKGROUND,
    POD_LOCKSLIDER,    POD_LOCKRETURN,      POD_LOCKWHEEL,      POD_SAMPLERATE,
    POD_CROSSFEED,     POD_SPLIT_ARTISTS,   POD_SPLIT_GENRES,   POD_ALBUM_SKIP,
    POD_DISC_HEADS,    POD_HIDE_GENRES,     POD_HIDE_ERA,       POD_HIDE_RATINGS,
    POD_HIDE_ADDED,    POD_HIDE_RECENT,     POD_HIDE_PLAYED,    POD_HIDE_LONG,
    POD_HIDE_PODCASTS, POD_HIDE_AUDIOBOOKS, POD_HIDE_SCROBBLES, POD_ADDED_ALBUMS,
    POD_TIDAL_TITLE,   POD_NP_ANIM,
};
enum {
    EXTRA = sizeof extra / sizeof *extra,
    SLOTS = EXTRA + sizeof portable + SETTING_OWN - 1 + THEME_KEYS
};
/* A zero slot means the key was absent, otherwise the value plus one. Include the ordered key
 * names in the checksum so a build with a different table cannot apply a value to the wrong row. */
typedef struct {
    unsigned magic, checksum;
    unsigned short value[SLOTS];
} backup;

static unsigned options(option *keys) {
    memcpy(keys, extra, sizeof extra);
    int n = EXTRA;
    for (unsigned i = 0; i < sizeof portable; ++i) {
        int k = portable[i];
        keys[n++] = (option){ pod_key(k), POD, pod_choices(k) };
    }
    for (int i = 0; i < SETTING_OWN; ++i)
        if (i != SETTING_SHORTCUT) keys[n++] = (option){ setting_keys[i], IPOD, setting_counts[i] };
    for (int i = 0; i < THEME_KEYS; ++i)
        keys[n++] = (option){ theme_keys[i].key, IPOD, theme_keys[i].n };
    unsigned h = FNV_SEED;
    for (int i = 0; i < n; ++i) {
        h = fnv(h, (const unsigned char *)headers[keys[i].section]);
        h = fnv(h, (const unsigned char *)keys[i].key);
    }
    return h;
}

static int valid(const option *k, int v) {
    if (v < 0 || v >= k->count) return 0;
    if (k->count == 2360) return v % 100 < 60;
    if (!strcmp(k->key, "NIGHTK")) return v >= NS_WARM && !(v % NS_STEP);
    if (!strcmp(k->key, "WHEELSENSITIVITY")) return v >= WHEEL_PCT_MIN && !(v % 10);
    if (!strcmp(k->key, "RESUMEMIN")) return !v || (v >= 20 && !(v % 5));
    if (!strcmp(k->key, "XFADESEC")) return v > 0;
    return 1;
}

/* Write the restored keys just under their header, skipping their old lines. An absent key
 * returns to its default. A section this player hasn't used yet is added only if needed. */
static int section_write(char *out, int at, int section, const option *keys, const backup *b) {
    int header = 0;
    for (int i = 0; i < SLOTS; ++i) {
        if (!b->value[i] || keys[i].section != section) continue;
        int n = snprintf(out + at, CONFIG_MAX - at, "%s%s%s=%u\n", header ? "" : headers[section],
                         header ? "" : "\n", keys[i].key, (unsigned)b->value[i] - 1);
        if (n < 0 || n >= CONFIG_MAX - at) return -1;
        at += n;
        header = 1;
    }
    return at;
}

/* toolsReadConfig trims both sides and ignores case. A second spelling of [IPOD]
 * left ahead of the restored one would keep this player's old choices at boot. */
static int blank(char c) { return c == ' ' || c == '\t' || c == '\r'; }
static int section_of(const char *line) {
    const char *end = line + strlen(line);
    while (end > line && blank(end[-1])) --end;
    if (end == line || end[-1] != ']') return -1;
    ++line;
    --end;
    while (line < end && blank(*line)) ++line;
    while (end > line && blank(end[-1])) --end;
    unsigned len = (unsigned)(end - line);
    for (int i = 0; i < SECTIONS; ++i)
        if (strlen(headers[i]) == len + 2 && !strncasecmp(line, headers[i] + 1, len)) return i;
    return -1;
}

/* Index of a portable key on this config line. Everything else belongs to this Q2. */
static int lookup(const option *keys, int section, const char *line, const char **value) {
    const char *eq = strstr(line, "=");
    if (!eq) return -1;
    *value = eq + 1;
    while (eq > line && blank(eq[-1])) --eq;
    unsigned len = (unsigned)(eq - line);
    for (int i = 0; i < SLOTS; ++i)
        if (keys[i].section == section && strlen(keys[i].key) == len &&
            !strncasecmp(line, keys[i].key, len))
            return i;
    return -1;
}

static int transfer(config_reader *r, const option *keys, backup *b, char *out) {
    int section = -1, seen = 0, at = 0, got;
    while ((got = config_line(r)) > 0) {
        char *line = r->line;
        if (got != 1 && r->end) return -1; /* a line past stock's limit */
        if (line[0] == '[') {
            section = section_of(line);
            if (section >= 0) {
                if (seen & (1 << section)) return -1;
                seen |= 1 << section;
                if (out) {
                    int start = at;
                    at = section_write(out, at, section, keys, b);
                    if (at < 0) return -1;
                    if (at > start) continue;
                }
            }
        } else {
            const char *value;
            int i = lookup(keys, section, line, &value);
            if (i >= 0) {
                if (out) continue;
                while (blank(*value)) ++value;
                if (!*value || b->value[i]) return -1;
                int v = 0;
                for (; *value && !blank(*value); ++value) {
                    if (*value < '0' || *value > '9' || v >= 1000) return -1;
                    v = v * 10 + *value - '0';
                }
                while (blank(*value)) ++value;
                if (*value || !valid(&keys[i], v)) return -1;
                b->value[i] = (unsigned short)(v + 1);
            }
        }
        if (out) {
            int n = snprintf(out + at, CONFIG_MAX - at, "%s\n", line);
            if (n < 0 || n >= CONFIG_MAX - at) return -1;
            at += n;
        }
    }
    if (got < 0 || !(seen & (1 << PLAY)) || !(seen & (1 << SYS))) return -1;
    for (int i = 0; out && i < SECTIONS; ++i)
        if (!(seen & (1 << i)) && (at = section_write(out, at, i, keys, b)) < 0) return -1;
    return at;
}

/* Hold the settings writer's lock across the one read and (for import) the one replacement.
 * Never hold it across a dialog or reboot, which can each save settings of their own. */
static int config_transfer(const option *keys, backup *b, int restore) {
    char *out = restore ? calloc(1, CONFIG_MAX) : 0;
    if (restore && !out) return 0;
    pthread_mutex_lock(config_mutex);
    config_reader r = { .f = fopen(CONFIG, "rb"), .strict = 1 };
    int n = r.f ? transfer(&r, keys, b, out) : -1;
    if (r.f && fclose(r.f)) n = -1;
    int ok = n >= 0;
    if (restore && ok) {
        ok = n && blob_io(CONFIG, CONFIG ".new", out, n, 1);
        if (ok)
            sync_directory("/mnt/data");
        else
            unlink(CONFIG ".new");
    }
    pthread_mutex_unlock(config_mutex);
    free(out);
    return ok;
}

static int load_backup(backup *b, const option *keys, unsigned schema) {
    if (file_mode(BACKUP) != 0100000) return 0;
    void *f = fopen(BACKUP, "rb");
    if (!f) return 0;
    char extra_byte;
    int ok = fread(b, 1, sizeof *b, f) == sizeof *b && !fread(&extra_byte, 1, 1, f) && !ferror(f);
    if (fclose(f) || !ok || b->magic != BACKUP_MAGIC ||
        b->checksum != hash_bytes(schema, (const unsigned char *)b->value, sizeof b->value))
        return 0;
    for (int i = 0; i < SLOTS; ++i)
        if (b->value[i] && !valid(&keys[i], b->value[i] - 1)) return 0;
    return 1;
}

int settings_transfer(void *ctx, event_t *event) {
    if (g_usblink_status == 2 || !card_mounted()) {
        toast(tr("SD card unavailable"));
        return 0;
    }
    option keys[SLOTS] = { 0 };
    unsigned schema = options(keys);
    backup b = { .magic = BACKUP_MAGIC };
    if (ctx) {
        if (shelf_hold_restart()) return 0;
        if (!load_backup(&b, keys, schema)) {
            toast(tr("No valid settings backup"));
            return 0;
        }
        if (confirm_over(tr("Import settings and restart?"), tr("Import"), 0) != 10) return 0;
        if (g_usblink_status != 2 && card_mounted() && config_transfer(keys, &b, 1))
            ringnav_reboot();
        else
            toast(tr("Could not import settings"));
    } else {
        int missing = access(BACKUP, 0);
        if (!missing && confirm_over(tr("Replace the settings backup?"), tr("Replace"), 0) != 10)
            return 0;
        int ok =
            (!missing || *__errno_location() == 2 /* ENOENT */) && config_transfer(keys, &b, 0);
        b.checksum = hash_bytes(schema, (const unsigned char *)b.value, sizeof b.value);
        if (ok && card_mounted() && g_usblink_status != 2) {
            if (BLOB_IO(BACKUP, b, 1)) {
                sync_directory("/mnt/mmc");
                toast(tr("Settings saved to SD card"));
                return 0;
            }
            unlink(BACKUP ".tmp");
        }
        toast(tr("Could not export settings"));
    }
    return 0;
}
