/* Backup & Reset: take player preferences to another Q2. The card supplies only bounded numbers.
 * All section and key names come from the firmware, all other lines from this player's config. */
#include "navigation.h"
#include "card_sync.h"

#define CONFIG "/mnt/data/config.ini"
#define BACKUP "/mnt/mmc/Q2 Pod Settings.q2"
#define CONFIG_MAX 32768
#define BACKUP_MAGIC 0x31533251 /* Q2S1 */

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
    { "MONO", POD, 4 },
    { "SWAPLR", POD, 2 },
    { "NIGHTSHIFT", POD, 3 },
    { "NIGHTK", POD, NS_COOL + 1 },
    { "NIGHTFROM", POD, 2360 },
    { "NIGHTUNTIL", POD, 2360 },
    { "LIGHTFROM", IPOD, 2360 },
    { "LIGHTUNTIL", IPOD, 2360 },
    { "MINIMAL_ACCENT", IPOD, ACCENT_N },
};

/* Power's warnings, output and connection policies, the Home app shortcut and pinned app,
 * Show Action Covers and each theme's blur choices stay local. */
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
/* Keep the original channels, even when the selection needs a slightly different fill. */
static const char *const channels[][3] = {
    { "ACCENT_R", "ACCENT_G", "ACCENT_B" },
    { "MINIMAL_ACCENT_R", "MINIMAL_ACCENT_G", "MINIMAL_ACCENT_B" },
    { "CLASSIC_LIGHT_ACCENT_R", "CLASSIC_LIGHT_ACCENT_G", "CLASSIC_LIGHT_ACCENT_B" }
};
static const char *const *rgb_keys(const theme_t *T) {
    return channels[T->accent_slot == &st.accent           ? 0
                    : T->accent_slot == &st.minimal_accent ? 1
                                                           : 2];
}
int saved_rgb(const theme_t *T) {
    const char *const *keys = rgb_keys(T);
    int rgb = 0;
    for (int i = 0; i < 3; ++i) {
        int c = config_value("IPOD", keys[i], 256, -1);
        if (c < 0) return -1;
        rgb = rgb * 256 + c;
    }
    return rgb;
}

enum {
    EXTRA = sizeof extra / sizeof *extra,
    OLD_SLOTS = EXTRA + sizeof portable + SETTING_OWN - 1 + THEME_KEYS - 1,
    RGB_SLOTS = OLD_SLOTS + sizeof channels / sizeof **channels,
    FAV_SLOTS = RGB_SLOTS + 1,
    NIGHT_SLOTS = FAV_SLOTS + 1,
    MOTION_SLOTS = NIGHT_SLOTS + 1,
    CLASSIC_SLOTS = MOTION_SLOTS + 1,
    TITLE_SLOTS = CLASSIC_SLOTS + 1,
    KEYBOARD_SLOTS = TITLE_SLOTS + 3,
    KB_LAYOUT_SLOTS = KEYBOARD_SLOTS + 1,
    CHANNEL_SLOTS = KB_LAYOUT_SLOTS + 2,
    SLOTS = CHANNEL_SLOTS + 2
};
/* Each table an export was made with: a new key goes at the end, as a layout of its own. */
enum {
    LAYOUT_OLD,
    LAYOUT_RGB,
    LAYOUT_FAV,
    LAYOUT_NIGHT,
    LAYOUT_MOTION,
    LAYOUT_CLASSIC,
    LAYOUT_TITLE,
    LAYOUT_KEYBOARD,
    LAYOUT_KB_LAYOUT,
    LAYOUT_CHANNELS,
    LAYOUT_DSP,
    LAYOUTS
};
static const unsigned char layouts[LAYOUTS] = { [LAYOUT_OLD] = OLD_SLOTS,
                                                [LAYOUT_RGB] = RGB_SLOTS,
                                                [LAYOUT_FAV] = FAV_SLOTS,
                                                [LAYOUT_NIGHT] = NIGHT_SLOTS,
                                                [LAYOUT_MOTION] = MOTION_SLOTS,
                                                [LAYOUT_CLASSIC] = CLASSIC_SLOTS,
                                                [LAYOUT_TITLE] = TITLE_SLOTS,
                                                [LAYOUT_KEYBOARD] = KEYBOARD_SLOTS,
                                                [LAYOUT_KB_LAYOUT] = KB_LAYOUT_SLOTS,
                                                [LAYOUT_CHANNELS] = CHANNEL_SLOTS,
                                                [LAYOUT_DSP] = SLOTS };
/* Night Listening's reader ignores the final two bytes. Keep its checksum and put "rm" or
 * "RM" there so an older Q2 can still restore every setting it knows. */
enum { MOTION_OFF = 0x6d72, MOTION_ON = 0x4d52 };
/* A zero slot means the key was absent, otherwise the value plus one. Include the ordered key
 * names in the checksum so a build with a different table cannot apply a value to the wrong row. */
typedef struct {
    unsigned magic, checksum;
    unsigned short value[SLOTS];
} backup;

/* Every key in order, and the checksum of each layout's. */
static void options(option *keys, unsigned *sum) {
    memcpy(keys, extra, sizeof extra);
    int n = EXTRA;
    for (unsigned i = 0; i < sizeof portable; ++i) {
        int k = portable[i];
        keys[n++] = (option){ pod_key(k), POD, pod_choices(k) };
    }
    for (int i = 0; i < SETTING_OWN; ++i)
        if (i != SETTING_SHORTCUT) keys[n++] = (option){ setting_keys[i], IPOD, setting_counts[i] };
    /* ponytail: Show EQ stays on this player, as the shortcut does: a key here would move every
     * slot after it. To carry it, add it at the end as a layout of its own. */
    for (int i = 0; i < THEME_KEYS; ++i)
        if (i != OWN_SHOWEQ) keys[n++] = (option){ theme_keys[i].key, IPOD, theme_keys[i].n };
    for (unsigned i = 0; i < sizeof channels / sizeof *channels; ++i)
        for (int j = 0; j < 3; ++j) keys[n++] = (option){ channels[i][j], IPOD, 256 };
    /* CLASSIC_NP went into the backup between Reduce Motion and Show Both Ends. */
    for (int i = POD_HIDE_FAV; i <= POD_DYNAMICS; ++i) {
        if (i == POD_TITLE_ENDS) keys[n++] = (option){ CLASSIC_NP_KEY, IPOD, NP_CHOICES };
        keys[n++] = (option){ pod_key(i), POD, pod_choices(i) };
    }
    unsigned h = FNV_SEED;
    for (int i = 0; i < n; ++i) {
        h = fnv(h, (const unsigned char *)headers[keys[i].section]);
        h = fnv(h, (const unsigned char *)keys[i].key);
        for (int l = 0; l < LAYOUTS; ++l)
            if (i + 1 == layouts[l]) sum[l] = h;
    }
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
    for (int i = 0; keys[i].key; ++i) {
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
    for (int i = 0; keys[i].key; ++i)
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
        if (ok) sync_directory("/mnt/data");
    }
    pthread_mutex_unlock(config_mutex);
    free(out);
    return ok;
}

/* One replacement under the settings lock. A failed write cannot change even one channel
 * of a previously active Custom, or leave the preset without the retired colour it replaced. */
int save_accent(const theme_t *T, int value, unsigned rgb) {
    const char *const *names = rgb_keys(T);
    option keys[5] = { { T->accent_key, IPOD, ACCENT_N } };
    backup b = { .value = { (unsigned short)(value + 1) } };
    for (int i = 0; i < 3; ++i) {
        keys[i + 1] = (option){ names[i], IPOD, 256 };
        b.value[i + 1] = (unsigned short)((rgb >> (16 - 8 * i) & 255) + 1);
    }
    return config_transfer(keys, &b, 1);
}

static int load_backup(backup *b, const option *keys, const unsigned *sum) {
    if (file_mode(BACKUP) != 0100000) return 0;
    void *f = fopen(BACKUP, "rb");
    if (!f) return 0;
    char extra_byte;
    unsigned bytes = fread(b, 1, sizeof *b, f);
    int ok = !fread(&extra_byte, 1, 1, f) && !ferror(f);
    /* Q2S1 pads to four bytes. HIDEFAV occupies the RGB layout's padding,
     * so only the checksum distinguishes those two. Ignore any old padding. */
    int n = 0;
    for (int l = 0; l < LAYOUTS; ++l)
        if (bytes == 8 + ((layouts[l] + 1u) & ~1u) * 2 &&
            b->checksum ==
                hash_bytes(sum[l], (const unsigned char *)b->value, layouts[l] * sizeof *b->value))
            n = layouts[l];
    if (fclose(f) || !ok || !n || b->magic != BACKUP_MAGIC) return 0;
    int old = n == OLD_SLOTS;
    if (n == NIGHT_SLOTS) {
        unsigned tag = b->value[n];
        if (tag == MOTION_OFF || tag == MOTION_ON) b->value[n++] = tag == MOTION_ON ? 2 : 1;
    }
    if (n < SLOTS) memset(b->value + n, 0, sizeof b->value - n * sizeof *b->value);
    for (int i = 0; i < n; ++i)
        if (b->value[i] && (!valid(&keys[i], b->value[i] - 1) ||
                            (old && keys[i].count == ACCENT_N && b->value[i] > 12)))
            return 0;
    return 1;
}

/* Compare the exact export, including any Reduce Motion tag in an older layout's padding.
 * One extra byte detects a longer file. Close the reader before replacing the last backup. */
static int save_backup(backup *b, unsigned bytes) {
    const char *tmp = BACKUP ".tmp";
    if (!blob_io(tmp, tmp, b, bytes, 1)) return 0;
    void *f = fopen(tmp, "rb");
    if (!f) return 0;
    unsigned char copy[sizeof *b + 1];
    int ok = fread(copy, 1, bytes + 1, f) == bytes && !ferror(f) && !memcmp(copy, b, bytes);
    return !fclose(f) && ok && !rename(tmp, BACKUP);
}

int settings_transfer(void *ctx, event_t *event) {
    if (g_usblink_status == 2 || !card_mounted()) {
        toast(tr("SD card unavailable"));
        return 0;
    }
    option keys[SLOTS + 1] = { 0 };
    unsigned sum[LAYOUTS];
    options(keys, sum);
    backup b = { .magic = BACKUP_MAGIC };
    if (ctx) {
        if (shelf_hold_restart()) return 0;
        if (!load_backup(&b, keys, sum)) {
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
        int ok =
            (!missing || *__errno_location() == 2 /* ENOENT */) && config_transfer(keys, &b, 0);
        /* Keep the oldest compatible export unless a non-default setting needs a newer slot. */
        int layout = b.value[CLASSIC_SLOTS] > 1  ? LAYOUT_TITLE
                     : b.value[MOTION_SLOTS] > 1 ? LAYOUT_CLASSIC
                                                 : LAYOUT_NIGHT;
        for (int i = TITLE_SLOTS; i < KEYBOARD_SLOTS; ++i)
            if (b.value[i] > 1) layout = LAYOUT_KEYBOARD;
        /* An explicit Off also overrides a Russian switch from an older build. */
        if (b.value[KEYBOARD_SLOTS]) layout = LAYOUT_KB_LAYOUT;
        if ((b.value[KB_LAYOUT_SLOTS] && b.value[KB_LAYOUT_SLOTS] != WIDTH_NORMAL + 1) ||
            b.value[KB_LAYOUT_SLOTS + 1] > 1)
            layout = LAYOUT_CHANNELS;
        if (b.value[CHANNEL_SLOTS] > 1 || b.value[CHANNEL_SLOTS + 1] > 1) layout = LAYOUT_DSP;
        if (ok && !missing) {
            const char *ask = layout >= LAYOUT_TITLE /* 2.0.7 and earlier refuse these */
                                  ? tr("Replace backup?\nOlder versions can't import it.")
                                  : tr("Replace the settings backup?");
            if (confirm_over(ask, tr("Replace"), 0) != 10) return 0;
        }
        unsigned slots = layouts[layout];
        unsigned bytes = 8 + ((slots + 1u) & ~1u) * sizeof *b.value;
        b.checksum =
            hash_bytes(sum[layout], (const unsigned char *)b.value, slots * sizeof *b.value);
        if (slots == NIGHT_SLOTS && b.value[NIGHT_SLOTS])
            b.value[NIGHT_SLOTS] = b.value[NIGHT_SLOTS] == 2 ? MOTION_ON : MOTION_OFF;
        if (ok && card_mounted() && g_usblink_status != 2) {
            if (save_backup(&b, bytes)) {
                int synced = sync_file(BACKUP);
                sync_directory("/mnt/mmc");
                toast(synced ? tr("Settings saved to SD card") : tr("Could not export settings"));
                return 0;
            }
            unlink(BACKUP ".tmp");
        }
        toast(tr("Could not export settings"));
    }
    return 0;
}
