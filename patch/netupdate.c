/* Network Update (docs/internals.md#network-update): System Update's second row fetches the latest
 * Q2 Pod release from GitHub to the card's update.tar, then hands over to stock's TF card update.
 */
#include "card_paths.h"
#include "peq.h"
#include "card_sync.h"

/* The tag in a releases/latest redirect, ".../releases/tag/1.3.4": what follows the last '/'. */
const char *netupdate_tag(const char *location) {
    const char *slash = location ? strrchr(location, '/') : 0;
    return slash && strstr(location, "/releases/tag/") && slash[1] ? slash + 1 : 0;
}

/* Q2 Shelf (docs/internals.md#q2-shelf): the apps in sources.list (fetched from q2-pod's repo,
 * cached on the card) from their GitHub releases' zips, unpacked by unzip into the card's staging
 * folder, then moved into place file by file. */
#ifdef PEQ_HOST
#include <sys/stat.h>
/* Info-ZIP's takes the same options; quiet, as it warns of -x patterns nothing matched. */
#define UNZIP "unzip 2>/dev/null"
#else
#define UNZIP "busybox unzip" /* lists as stock's 1.31.1 did (docs/third-party.md#busybox) */
#endif
#define CARD PEQ_ROOT "/mnt/mmc"
#define SH_DIR SD_STORE
#define STAGING SH_DIR "/staging"
#define SH_CAP (1u << 30) /* the most an install may unpack */
/* The list and the card have independent limits. Each slot takes 224 bytes in shelf_apps and
 * again in sh.next. The list's test checks that every published line fits. */
#define SH_LIST_MAX 128
#define SH_CUSTOM_MAX 16
#define SH_MAX (SH_LIST_MAX + SH_CUSTOM_MAX)

enum {
    SH_OK,
    SH_NET,
    SH_SPACE,
    SH_CARD,
    SH_MISSING,
    SH_BAD,
    SH_CANCELLED,
    SH_BUSY,
    SH_RECOVERY,
    SH_INCOMPLETE
};
/* repo: its GitHub owner/name; id: the repo's name less "q2-", for the card folder .<id>, the tag
 * and file list; keep: unzip -x patterns an update never writes (the user's); bin: the app's
 * binary, present without a tag file meaning a manual install, and moved after every other file:
 * a card app is there once its binary is. dropped: gone from the list but installed, so it can only
 * be removed. game: listed under [Games], so on the App Store's Games tab. lang: listed under
 * [Languages], the language pack Setup's More Languages… installs. */
typedef struct {
    char name[32], id[16], repo[80], dir[17], bin[40], latest[32], dropped, game, lang;
    const char *keep;
} shelf_app;
/* One slot past the page's for Setup to install a language pack before the UI takes its list. */
#define SH_PACK SH_MAX
extern shelf_app shelf_apps[SH_MAX + 1]; /* global: test/fw reads both by name */
extern int shelf_n;
shelf_app shelf_apps[SH_MAX + 1];
int shelf_n;
#define apps shelf_apps
/* The App Store's Themes tab: themes.list's themes (shelf_themes_read), theme t's row TH_ROW + t,
 * past the apps' and the page's own two (ROW_CHECK, ROW_ALL). */
#define TH_MAX 32 /* themes.list's most (its FORMAT.md) */
#define TH_ROW (SH_MAX + 2)
_Static_assert(TH_MAX <= SH_MAX, "sh.map and sh.row hold a tab of themes");
#define TH_UNPACK_MAX (1u << 20) /* one theme, mode or variant */
#define TH_FILES 8               /* tools/pack.py writes no folder entries */
typedef struct {
    char id[16], version[8], name[28];
    unsigned char level;
} shelf_theme;
extern shelf_theme shelf_themes[TH_MAX]; /* global, as shelf_apps */
extern int shelf_tn;
shelf_theme shelf_themes[TH_MAX];
int shelf_tn;

/* Row i's id: app i's, or theme row i's. */
static const char *sh_id(int i) { return i >= TH_ROW ? shelf_themes[i - TH_ROW].id : apps[i].id; }

/* Q2 Pod's own, whose folders, binaries and kept files differ from a card app's (addon.c: .<id>,
 * .<id>/q2-<id>, nothing kept); matched by the repo's name, so a fork is the same app. */
static const struct {
    const char *repo, *id, *dir, *keep, *bin;
} special[] = {
    { "q2-rockbox", "rockbox", ".rockbox", ".rockbox/config.cfg", ".rockbox/rockbox" },
    { "q2-rockbox-themes", "themes", ".rockbox", ".rockbox/config.cfg", "" },
};
static const char *const reserved[] = { CARD_RESERVED };

/* A fixed installation directory remains at the root even with a stray manifest. */
int shelf_fixed(const char *id) {
    for (unsigned k = 0; k < sizeof special / sizeof *special; ++k)
        if (!strcmp(special[k].dir + 1, id)) return 1;
    return 0;
}

/* A manifest alone can be left by a failed install. A nested app also needs its binary. */
static int relocatable(const char *raw) {
    char v[4];
    field(raw, "relocatable", v, sizeof v);
    return !strcmp(v, "1") || !strcmp(v, "1\r");
}
static int regular(const char *path) {
#ifdef PEQ_HOST
    struct stat st;
    return !stat(path, &st) && S_ISREG(st.st_mode);
#else
    return file_mode(path) == 0100000;
#endif
}
int card_app_at(const char *dir, const char *id, char raw[512]) {
    char path[sizeof SD_ROOT + 104];
    snprintf(path, sizeof path, "%s/q2-%s", dir, id);
    if (!regular(path)) return 0;
    snprintf(path, sizeof path, "%s/q2app", dir);
    return state_read(path, raw, 512) && relocatable(raw);
}
int card_app_dir(char *dir, const char *id) {
    char raw[512];
    snprintf(dir, APP_DIR_SIZE, SD_APPS "/%s", id);
    if (!shelf_fixed(id) && card_app_at(dir, id, raw)) return 1;
    snprintf(dir, APP_DIR_SIZE, SD_ROOT "/.%s", id);
    return 0;
}

/* Whether id is a special[] app's, which a remove never deletes whole. */
static int special_id(const char *id) {
    for (unsigned k = 0; k < sizeof special / sizeof *special; ++k)
        if (!strcmp(special[k].id, id)) return 1;
    return 0;
}

/* Whether s's n bytes are all a-z0-9- (kind 0, an id), or A-Z too (1, an owner), or ._ too (2). */
static int only(const char *s, unsigned n, int kind) {
    for (unsigned i = 0; i < n; ++i) {
        char c = s[i];
        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-' ||
              (kind && c >= 'A' && c <= 'Z') || (kind > 1 && (c == '.' || c == '_'))))
            return 0;
    }
    return n > 0;
}

/* sources.list's lines, "owner/repo [Name]" ("#" a comment, "-" before it a dropped app), into
 * out after its n entries, max in all, each owner, repo and id checked (they go into URLs and shell
 * commands; the id as addon.c's, 1 to 15 of a-z0-9-), a bad or repeated id's line skipped. A line
 * "[Games]" makes the apps after it games, "[Languages]" marks them lang, any other "[...]" line
 * apps again; firmware before the tabs skips both, as a bad owner. The count. */
static int append_sources(const char *text, shelf_app *out, int n, int max) {
    int game = 0, lang = 0;
    for (const char *p = text, *e; p && *p && n < max; p = *e ? e + 1 : e) {
        e = strstr(p, "\n") ?: p + strlen(p);
        while (p < e && (*p == ' ' || *p == '\t')) ++p;
        if (p < e && *p == '[') {
            game = e - p >= 7 && !memcmp(p, "[Games]", 7);
            lang = e - p >= 11 && !memcmp(p, "[Languages]", 11);
            continue;
        }
        int dropped = p < e && *p == '-';
        p += dropped;
        const char *end = e, *slash = p, *sp = p;
        while (end > p && (unsigned char)end[-1] <= ' ') --end; /* "\r" too */
        while (sp < end && *sp != ' ' && *sp != '\t') ++sp;
        while (slash < sp && *slash != '/') ++slash;
        const char *repo = slash + 1, *name = sp;
        while (name < end && (*name == ' ' || *name == '\t')) ++name;
        unsigned owner = slash - p, rn = sp < repo ? 0 : sp - repo, nn = end - name;
        if (p == end || *p == '#') continue;
        if (owner > 39 || !only(p, owner, 1) || !only(repo, rn, 2) ||
            owner + 1 + rn >= sizeof out->repo || nn >= sizeof out->name)
            continue;
        int bad = 0;
        for (const char *c = name; c < end; ++c) bad |= (unsigned char)*c < ' ' || *c == 127;
        shelf_app a = { .dropped = (char)dropped, .game = (char)game, .lang = (char)lang };
        memcpy(a.repo, p, owner + 1 + rn);
        snprintf(a.name, sizeof a.name, "%.*s", (int)(nn ? nn : rn), nn ? name : repo);
        const char *id = rn > 3 && !memcmp(repo, "q2-", 3) ? repo + 3 : repo;
        unsigned in = repo + rn - id;
        for (unsigned k = 0; k < sizeof special / sizeof *special; ++k) {
            if (strlen(special[k].repo) == rn && !memcmp(special[k].repo, repo, rn)) {
                snprintf(a.id, sizeof a.id, "%s", special[k].id);
                snprintf(a.dir, sizeof a.dir, "%s", special[k].dir);
                snprintf(a.bin, sizeof a.bin, "%s", special[k].bin);
                a.keep = special[k].keep;
            } else if (strlen(special[k].id) == in && !memcmp(special[k].id, id, in))
                bad = 1; /* another repo's "rockbox" is not Q2 Pod's */
        }
        if (!*a.id) {
            if (in > 15 || !only(id, in, 0)) continue;
            for (unsigned k = 0; k < sizeof reserved / sizeof *reserved; ++k)
                bad |= strlen(reserved[k]) == in && !memcmp(reserved[k], id, in);
            memcpy(a.id, id, in);
            snprintf(a.dir, sizeof a.dir, ".%s", a.id);
            snprintf(a.bin, sizeof a.bin, ".%s/q2-%s", a.id, a.id);
            a.keep = "";
        }
        for (int k = 0; k < n; ++k) bad |= !strcmp(out[k].id, a.id);
        if (!bad) out[n++] = a;
    }
    return n;
}

int shelf_sources(const char *text, shelf_app *out, int max) {
    return append_sources(text, out, 0, max);
}

/* GitHub's release JSON is read by hand, not with demo's cJSON (a pre-1.0 one: recursive, keys
 * matched without case, the whole reply parsed or none of it): only these keys are read, nothing is
 * allocated, and nothing else in a reply can fail them. */
/* The value after key in json, past its colon; 0 if none. */
static const char *json_at(const char *json, const char *key) {
    const char *p = json ? strstr(json, key) : 0;
    if (!p) return 0;
    for (p += strlen(key); *p == ' ' || *p == ':'; ++p) {}
    return p;
}

/* The JSON string at p into out: none with escapes, which GitHub's tags, names and URLs lack. */
static int json_string(const char *p, char *out, unsigned n) {
    unsigned i = 0;
    if (!p || *p++ != '"') return 0;
    for (; p[i] && p[i] != '"' && p[i] != '\\' && i + 1 < n; ++i) out[i] = p[i];
    out[i] = 0;
    return i && p[i] == '"';
}

static int sha_digits(const char *s) {
    for (int i = 0; i < 64; ++i)
        if (!((s[i] >= '0' && s[i] <= '9') || (s[i] >= 'a' && s[i] <= 'f'))) return 0;
    return 1;
}

/* The asset whose name is at p: its SHA-256 as 64 hex digits in sha (65 bytes), from its own
 * "digest": "sha256:…", GitHub's record of the bytes uploaded. 0 when it has none before its last
 * key, so never the next asset's (uploads before June 2025 have none). */
static int asset_sha(const char *p, char *sha) {
    char s[128];
    const char *end = strstr(p, "\"browser_download_url\""), *d = json_at(p, "\"digest\"");
    if (!end || !d || d > end || !json_string(d, s, sizeof s)) return 0;
    /* NOLINTNEXTLINE(clang-analyzer-unix.cstring.UninitializedRead): strlen(s) is 71 */
    if (strlen(s) != 71 || memcmp(s, "sha256:", 7) || !sha_digits(s + 7)) return 0;
    memcpy(sha, s + 7, 65);
    return 1;
}

/* GitHub's releases/latest JSON: the tag, and the first asset whose name ends in .zip, its URL,
 * size and SHA-256 (asset_sha's, sha "" for a zip GitHub gives none). 0 when another is missing. */
int shelf_release(const char *json, char *tag, unsigned tn, char *url, unsigned un, unsigned *size,
                  char *sha) {
    char name[128];
    if (!json_string(json_at(json, "\"tag_name\""), tag, tn)) return 0;
    for (const char *p = json_at(json, "\"assets\""); (p = json_at(p, "\"name\""));) {
        unsigned n = json_string(p, name, sizeof name) ? strlen(name) : 0;
        if (n > 4 && !strcmp(name + n - 4, ".zip")) {
            const char *s = json_at(p, "\"size\"");
            *size = s ? (unsigned)atoi(s) : 0;
            if (!asset_sha(p, sha)) *sha = 0;
            return *size && json_string(json_at(p, "\"browser_download_url\""), url, un);
        }
    }
    return 0;
}

/* ---- 中文版：中文语言包（.pod-zh，在 sources.list 的 [Languages] 下，repo Zoezo01/q2-pod-zh）的
 * 版本校对 ----
 * 语言包和固件发布在同一个 Release 里，Release 的 tag 每发一个固件就变。照 upstream 原样拿 tag 与
 * .tag 比，每次固件更新之后商店都会给语言包标「更新」。语言包改用自己的版本号：它的 zip 资产名叫
 * langs-zh-<版本>.zip（tools/langpack_zh.py 的 LANGPACK_VERSION，改译文或字体才 +1），安装后 .tag
 * 记 <版本>，检查更新也从最新 Release 的资产名里取 <版本> 来比。固件 tag 怎么变都不影响，只有资产名
 * 里的版本变了才提示更新。前两个函数给 test/fw/test_netupdate.py 调。 */
#define LANGPACK_ID "pod-zh"
static int langpack(const shelf_app *a) { return !strcmp(a->id, LANGPACK_ID); }

/* The version in a pack asset's name "langs-zh-<v>.zip" (v: digits, a-z, '.' and '-'), into out; 0
 * when the name isn't the pack's or the version doesn't fit. */
int langpack_ver(const char *asset, char *out, unsigned n) {
    static const char pre[] = "langs-zh-";
    if (!asset || strncmp(asset, pre, sizeof pre - 1)) return 0;
    const char *v = asset + sizeof pre - 1, *e = strstr(v, ".zip");
    if (!e || strcmp(e, ".zip") || e == v || (unsigned)(e - v) >= n) return 0;
    for (const char *c = v; c < e; ++c)
        if (!((*c >= '0' && *c <= '9') || (*c >= 'a' && *c <= 'z') || *c == '.' || *c == '-'))
            return 0;
    memcpy(out, v, (unsigned)(e - v));
    out[e - v] = 0;
    return 1;
}

/* 中文版: 语言包要不要提示更新。语言包的版本是整数（LANGPACK_VERSION），按数值比；只有仓库里的
 * 版本比卡上新才提示。上游对普通应用按 tag 是否相同判断（不同即更新），语言包改用自己的版本号后，
 * 本地先装了还没发布的包（如 v5，仓库最新 v4）会被当成「有更新」，反向提示装回旧包。
 * latest 为空（还没检查过）或非纯数字（少见，按「不同即远端新」）时不下结论。 */
static int pack_digits(const char *s) {
    for (; *s; ++s)
        if (*s < '0' || *s > '9') return 0;
    return 1;
}
static int pack_update(const char *latest, const char *have) {
    if (!*latest || !strcmp(latest, have)) return 0;
    if (!*have) return 1;
    if (pack_digits(latest) && pack_digits(have)) {
        unsigned la = (unsigned)strlen(latest), lb = (unsigned)strlen(have);
        return la > lb || (la == lb && strcmp(latest, have) > 0);
    }
    return 1;
}

/* The name of the zip asset shelf_release takes (the first whose name ends in .zip and has room
 * for its bytes), from GitHub's releases/latest JSON; 0 when there is none. */
static int release_zipname(const char *json, char *out, unsigned n) {
    char name[128];
    for (const char *p = json_at(json, "\"assets\""); (p = json_at(p, "\"name\""));) {
        unsigned k = json_string(p, name, sizeof name) ? strlen(name) : 0;
        if (k > 4 && !strcmp(name + k - 4, ".zip")) {
            const char *s = json_at(p, "\"size\"");
            if (s && atoi(s) > 0) return k < n && (snprintf(out, n, "%s", name), 1);
        }
    }
    return 0;
}

/* GitHub's release JSON: the asset called name, its size and its SHA-256 (asset_sha's), from the
 * asset's own "size" and "digest". 0 when any is missing or not before the asset's last key, so
 * never the next asset's: a release without digests is not installed. */
int netupdate_asset(const char *json, const char *name, unsigned *size, char *sha) {
    char s[128];
    for (const char *p = json_at(json, "\"assets\""); (p = json_at(p, "\"name\""));) {
        if (!json_string(p, s, sizeof s) || strcmp(s, name)) continue;
        const char *end = strstr(p, "\"browser_download_url\""), *z = json_at(p, "\"size\"");
        if (!end || !z || z > end || !asset_sha(p, sha)) return 0;
        *size = (unsigned)atoi(z);
        return *size != 0;
    }
    return 0;
}

/* unzip -l's listing of what an install unpacks (busybox's and Info-ZIP's columns: the size, then
 * the name 21 bytes after it): the entries, *total their bytes; -1 for an absolute path, a ".."
 * component, or over cap bytes in all. busybox strips a leading "/" and "../" itself before both
 * listing and unpacking, so this catches only what it leaves. */
int shelf_unpacked(const char *listing, unsigned cap, unsigned *total) {
    unsigned long long sum = 0;
    int n = 0;
    for (const char *p = listing, *e; p && *p; p = *e ? e + 1 : e) {
        const char *s = p, *d;
        e = strstr(p, "\n") ?: p + strlen(p);
        while (*s == ' ') ++s;
        for (d = s; *d >= '0' && *d <= '9'; ++d) {}
        if (d == s || d[0] != ' ' || d[1] != ' ' || d[2] < '0' || d[2] > '9' || e - d <= 21)
            continue; /* the header, its rules and the total */
        sum += (unsigned)atoi(s);
        ++n;
        if (d[21] == '/') return -1;
        for (const char *c = d + 21, *q; c <= e; c = q + 1) {
            for (q = c; q < e && *q != '/'; ++q) {}
            if (q - c == 2 && c[0] == '.' && c[1] == '.') return -1;
        }
    }
    if (sum > cap) return -1;
    *total = (unsigned)sum;
    return n;
}

/* The line in list's n bytes of NUL-terminated lines, counting from 1, or 0 if absent. */
static int line_number(const char *list, unsigned n, const char *path) {
    int line = 1;
    for (const char *p = list; p && p < list + n; p += strlen(p) + 1, ++line)
        if (!strcmp(p, path)) return line;
    return 0;
}

int shelf_listed(const char *list, unsigned n, const char *path) {
    return line_number(list, n, path) != 0;
}

static void split_lines(char *p, unsigned n) {
    for (unsigned i = 0; i < n; ++i)
        if (p[i] == '\n') p[i] = 0;
}

/* A file of lines (find's), each NUL-terminated in place; n its bytes. */
static char *lines(const char *path, unsigned *n) {
    char *p = read_all(path, 4u << 20, n);
    if (p) split_lines(p, *n);
    return p;
}

/* unzip with opts (and the shell's redirect, after) on row i's download: only its folder (an app's,
 * or a theme's Q2Pod/themes/<id>), never macOS's ._ files or the kept paths. */
static int unzip(int i, const char *opts, const char *after) {
    char cmd[400], dir[32];
    int th = i >= TH_ROW;
    snprintf(dir, sizeof dir, "Q2Pod/themes/%s", sh_id(i));
    snprintf(cmd, sizeof cmd, UNZIP " %s " STAGING "/%s.part '%s/*' -x '*/._*' %s%s", opts,
             sh_id(i), th ? dir : apps[i].dir, th ? "" : apps[i].keep, after);
    return system(cmd);
}

static void staged(char *out, unsigned n, int i, const char *ext) {
    snprintf(out, n, STAGING "/%s%s", sh_id(i), ext);
}

/* Collections add up to TV_MAX variant folders. A bundle can have those and both modes. */
static unsigned theme_sets(int i) {
    if (i < TH_ROW) return 0;
    int level = shelf_themes[i - TH_ROW].level;
    return 1 + (level >= 5 ? TV_MAX : 0) + (level == 6 ? 2 : 0);
}

/* The most bytes row i's download may unpack to. */
static unsigned shelf_cap(int i) { return i < TH_ROW ? SH_CAP : theme_sets(i) * TH_UNPACK_MAX; }

int shelf_list(int i, unsigned *total) {
    char path[96], after[100];
    unsigned n = 0;
    staged(path, sizeof path, i, ".list");
    snprintf(after, sizeof after, " > %s", path);
    char *listing = unzip(i, "-l -qq", after) ? 0 : read_all(path, 1u << 20, &n);
    int sets = (int)theme_sets(i);
    int entries = listing ? shelf_unpacked(listing, shelf_cap(i), total) : -1;
    free(listing);
    unlink(path);
    return entries > 0 && (!sets || entries <= sets * TH_FILES) ? SH_OK : SH_BAD;
}

/* Unpacked into staging/<id>/. ponytail: the card is FAT32 or exFAT, neither holding symlinks or
 * special files: busybox fails on one (its own error), so nothing checks for them. */
int shelf_unpack(int i) {
    char dir[96], opts[112];
    staged(dir, sizeof dir, i, "");
    mkdir(dir, 0755);
    snprintf(opts, sizeof opts, "-o -qq -d %s", dir);
    return unzip(i, opts, "") ? SH_CARD : SH_OK;
}

static void app_file(char *out, unsigned n, const char *id, const char *ext) {
    char old[sizeof CARD + 48];
    snprintf(out, n, SH_DIR "/apps/%s%s", id, ext);
    snprintf(old, sizeof old, SD_APPS "/%s%s", id, ext);
    if (access(old, 0)) return;
    char first[3];
    if (!state_read(out, first, sizeof first)) snprintf(out, n, "%s", old);
}

/* Keep the ZIP names in the file list. Only the checked folder prefix can be remapped. */
static int installed_dir(int i, char *dir) {
    if (!special_id(apps[i].id)) return card_app_dir(dir, apps[i].id);
    snprintf(dir, APP_DIR_SIZE, CARD "/%s", apps[i].dir);
    return 0;
}
static const char *inside(int i, const char *rel) {
    unsigned n = strlen(apps[i].dir);
    return !strncmp(rel, apps[i].dir, n) && rel[n] == '/' && rel[n + 1] ? rel + n + 1 : 0;
}

/* dir is built from a checked id, never a line from the file list. */
static int remove_dir(const char *dir) {
    char cmd[128];
    snprintf(cmd, sizeof cmd, "rm -rf '%s'", dir);
    return system(cmd) || !card_absent(dir) ? SH_CARD : SH_OK;
}

/* Missing is fine on a retry. A failed lookup alone is no proof the file went. */
static int erase(const char *path) { return !unlink(path) || card_absent(path); }

#define APP_OLD SH_DIR "/%s.app-old"

static void parents(char *path) {
    for (char *s = path + strlen(CARD "/"); (s = strstr(s, "/")); *s++ = '/')
        *s = 0, mkdir(path, 0755);
}

/* Leave the original in place until rename succeeds. A card that refuses the destination
 * can refuse a rename back to the same name too. Copy only files the ZIP replaces. */
static int save_old(const char *path, char *old) {
    char buf[4096];
    if (!regular(path) || !card_absent(old)) return 0;
    void *in = fopen(path, "rb");
    if (!in) return 0;
    parents(old);
    void *out = fopen(old, "wb");
    int ok = out != 0;
    unsigned n;
    while (ok && (n = fread(buf, 1, sizeof buf, in))) ok = fwrite(buf, 1, n, out) == n;
    if (ferror(in)) ok = 0;
    if (fclose(in)) ok = 0;
    if (ok && (fflush(out) || fsync(fileno(out)))) ok = 0;
    if (out && fclose(out)) ok = 0;
    return ok;
}

/* One byte per find entry records completed renames. A second call undoes that change
 * without inferring that a file was new just because the backup can't be read. */
enum { ADDED = 1, REPLACED };
static int replace_file(const char *from, const char *to, char *old, unsigned char *change) {
    if (*change == ADDED) return !erase(to);
    if (*change == REPLACED) return rename(old, to);
    int added = card_absent(to);
    if (!added && !save_old(to, old)) return 1;
    if (rename(from, to)) return 1;
    *change = added ? ADDED : REPLACED;
    return 0;
}

static int move(int i, const char *rel, const char *dir, unsigned char *change) {
    const char *name = inside(i, rel);
    if (!name) return 1;
    char from[512], to[512], old[512];
    int a = snprintf(from, sizeof from, STAGING "/%s/%s", apps[i].id, rel),
        b = snprintf(to, sizeof to, "%s/%s", dir, name),
        c = snprintf(old, sizeof old, APP_OLD "/%s", apps[i].id, rel);
    /* rel comes from a card file. Only the checked suffix is used under either folder. */
    if ((unsigned)a >= sizeof from || (unsigned)b >= sizeof to || (unsigned)c >= sizeof old ||
        !card_path(to))
        return 1;
    if (!*change) parents(to);
    return replace_file(from, to, old, change);
}

/* The binary follows its assets. The list and tag are part of the same update. */
int shelf_place(int i) {
    if ((unsigned)i > SH_PACK || (i == SH_PACK && !apps[i].lang)) return SH_BAD;
    char cmd[256], list[96], files[96], backup[96], old_list[128];
    snprintf(backup, sizeof backup, APP_OLD, apps[i].id);
    if (!card_absent(backup)) return SH_RECOVERY;
    snprintf(old_list, sizeof old_list, "%s/%s.files", backup, apps[i].id);
    char dir[APP_DIR_SIZE], nested[APP_DIR_SIZE], stage[sizeof CARD + 80], raw[512];
    int moved = installed_dir(i, dir);
    snprintf(nested, sizeof nested, SD_APPS "/%s", apps[i].id);
    snprintf(stage, sizeof stage, STAGING "/%s/%s", apps[i].id, apps[i].dir);
    int compatible = !special_id(apps[i].id) && card_app_at(stage, apps[i].id, raw);
    staged(list, sizeof list, i, ".files");
    app_file(files, sizeof files, apps[i].id, ".files");
    snprintf(cmd, sizeof cmd, "cd " STAGING "/%s && find %s -type f > %s", apps[i].id, apps[i].dir,
             list);
    unsigned n = 0, count = 0;
    char *rel = system(cmd) ? 0 : lines(list, &n); /* FAT names hold no newline */
    const char *binary = 0;
    for (const char *p = rel; p && p < rel + n; p += strlen(p) + 1) {
        ++count;
        if (*apps[i].bin && !strcasecmp(p, apps[i].bin)) binary = p;
    }
    if (!count) {
        free(rel);
        return SH_CARD;
    }
    int relocate = compatible && !moved && card_absent(nested);
    int whole = relocate && card_absent(dir), back = moved && !compatible;
    unsigned char *changes = 0, listed = 0;
    int err = 0, result = SH_CARD;
    if (whole) {
        /* A fresh portable app can be published and withdrawn as a folder. */
        card_mkdir(SD_APPS);
        if (rename(stage, nested)) goto out;
    } else {
        changes = calloc(count, 1);
        if (!changes) goto out;
        if (back) {
            char file[sizeof stage + 32];
            snprintf(file, sizeof file, "%s/q2app", stage);
            if (!state_read(file, raw, sizeof raw) || !binary) {
                result = SH_BAD;
                goto out;
            }
            snprintf(dir, sizeof dir, CARD "/%s", apps[i].dir);
            if (!card_absent(dir) || rename(nested, dir)) goto out;
        }
        /* A new opt-in only follows the compatible binary. */
        for (int last = 0; last < 2 + relocate && !err; ++last) {
            const char *p = rel;
            for (unsigned k = 0; k < count && !err; ++k, p += strlen(p) + 1) {
                const char *name = inside(i, p);
                int order = relocate && name && !strcasecmp(name, "q2app") ? 2 : p == binary;
                if (order == last) err = move(i, p, dir, &changes[k]);
            }
        }
    }
    if (!err) err = replace_file(list, files, old_list, &listed);
#ifndef PEQ_HOST
    if (!err && *apps[i].latest) {
        char path[96], tmp[100];
        app_file(path, sizeof path, apps[i].id, ".tag");
        snprintf(tmp, sizeof tmp, "%s.tmp", path);
        err = !blob_io(path, tmp, apps[i].latest, strlen(apps[i].latest), 1);
    }
#endif
    if (err) {
        int lost = listed && replace_file(list, files, old_list, &listed);
        if (whole)
            lost |= rename(nested, stage);
        else {
            const char *p = rel;
            for (unsigned k = 0; k < count; ++k, p += strlen(p) + 1)
                if (changes[k]) lost |= move(i, p, dir, &changes[k]);
            if (back) lost |= rename(dir, nested);
        }
        if (lost && !card_absent(backup)) result = SH_RECOVERY;
    } else
        result = SH_OK;
    if (!err && relocate && !whole && card_absent(nested)) {
        card_mkdir(SD_APPS);
        rename(dir, nested); /* on failure this release still works in place */
    }
    system("sync");
    if (result != SH_RECOVERY && !card_absent(backup) && remove_dir(backup)) result = SH_RECOVERY;
out:
    free(changes);
    free(rel);
    return result;
}

/* q2app's removes=: one more card folder of app i's own, ".<id>-<word>", deleted with it, as a
 * helper folder the app makes itself (Toolbox's .toolbox-apply). A name not under the app's id
 * and a dash, not one valid_id passes, or a listed app's is ignored, so no app names Music or
 * another app. Boot to's app gone, S90play starts Q2 Pod (build.py BOOT_HOOK). */
static int remove_extra(int i, const char *dir) {
    char path[96], raw[512], name[32];
    snprintf(path, sizeof path, "%s/q2app", dir);
    if (!state_read(path, raw, sizeof raw)) return 0;
    field(raw, "removes", name, sizeof name);
    for (char *c = name; *c; ++c)
        if (*c == '\r') *c = 0; /* a CRLF line's */
    unsigned n = strlen(apps[i].id);
    if (!valid_id(name) || strncmp(name, apps[i].id, n) || name[n] != '-') return 0;
    for (int j = 0; j < shelf_n; ++j)
        if (!strcmp(apps[j].dir + 1, name)) return 0;
    snprintf(path, sizeof path, CARD "/.%s", name);
    return remove_dir(path);
}

/* Only apps sharing a folder need their lists. Keep shared files and nonempty directories. */
static int remove_listed(int i, const char *dir) {
    char path[512];
    unsigned n = 0, m[SH_MAX] = { 0 };
    char *other[SH_MAX] = { 0 };
    app_file(path, sizeof path, apps[i].id, ".files");
    char *list = lines(path, &n);
    if (!list) return card_absent(path);
    int ok = 1;
    for (int j = 0; j < shelf_n && ok; ++j)
        if (j != i && !strcmp(apps[j].dir, apps[i].dir)) {
            app_file(path, sizeof path, apps[j].id, ".files");
            other[j] = lines(path, &m[j]);
            if (!other[j] && !card_absent(path)) ok = 0;
        }
    for (const char *p = list; ok && p < list + n; p += strlen(p) + 1) {
        int shared = 0;
        for (int j = 0; j < shelf_n; ++j) shared |= shelf_listed(other[j], m[j], p);
        const char *name = inside(i, p);
        if (shared || !name ||
            (unsigned)snprintf(path, sizeof path, "%s/%s", dir, name) >= sizeof path ||
            !card_path(path))
            continue; /* the list is a card file, an app's to write: nothing off the card */
        ok = erase(path);
        if (!ok) break;
        for (char *s; (s = strrchr(path, '/')) >= path + strlen(dir);) {
            *s = 0;
            if (rmdir(path)) break; /* not empty: nor is any folder above */
        }
    }
    free(list);
    for (int j = 0; j < shelf_n; ++j) free(other[j]);
    return ok;
}

#define APP_REMOVING SD_APPS "/%s.removing"

/* Keep the list and tag for a retry until the files are gone. A card app owns its folder
 * whole, including what it saved itself. */
int shelf_remove(int i) {
    char path[512], dir[APP_DIR_SIZE], pending[sizeof SD_APPS + 32];
    int nested = installed_dir(i, dir), shared = special_id(apps[i].id);
    /* Once its binary goes a nested app stops resolving. Park it until the tag goes too,
     * so a retry cannot remove a second installation at the root. */
    snprintf(pending, sizeof pending, APP_REMOVING, apps[i].id);
    int retry = !shared && !card_absent(pending);
    if (retry) {
        if (nested || access(pending, 0)) return SH_CARD;
        snprintf(dir, sizeof dir, SD_APPS "/%s", apps[i].id);
        nested = 1;
    }
    /* The folder may be the root copy's too: while there is one, its own Remove takes it. */
    snprintf(path, sizeof path, CARD "/%s", apps[i].dir);
    if (!shared && (!nested || card_absent(path)) && remove_extra(i, dir)) return SH_CARD;
    if (*apps[i].bin && !retry) { /* first: a part remove still boots Q2 Pod */
        snprintf(path, sizeof path, "%s/%s", dir, inside(i, apps[i].bin));
        if (nested ? rename(path, pending) : !erase(path)) return SH_CARD;
    }
    if (shared) {
        if (!remove_listed(i, dir)) return SH_CARD;
    } else if (remove_dir(dir))
        return SH_INCOMPLETE; /* already took the binary out of service */
    app_file(path, sizeof path, apps[i].id, ".files");
    if (!erase(path)) return SH_INCOMPLETE;
    app_file(path, sizeof path, apps[i].id, ".tag");
    return erase(path) && (!nested || erase(pending)) ? SH_OK : SH_INCOMPLETE;
}

#ifndef PEQ_HOST
#include "offsets.inc"
#include "stock.h"

/* path's SHA-256 as 64 hex digits in hex (65 bytes) and its bytes in *size, read back in SHA_CHUNK
 * pieces; 0 when it can't be read whole. */
#define SHA_CHUNK (1u << 14)
int netupdate_sha256(const char *path, char *hex, unsigned *size) {
    unsigned char *buf = calloc(1, SHA_CHUNK), digest[32] = { 0 };
    void *ctx = calloc(1, 128),
         *f = buf && ctx ? fopen(path, "rb") : 0; /* stock's sha256_t, 0x68 bytes */
    unsigned n = SHA_CHUNK, total = 0;
    if (f) tk_sha256_init(ctx);
    while (f && n == SHA_CHUNK) {
        total += n = fread(buf, 1, SHA_CHUNK, f);
        tk_sha256_hash(ctx, buf, n);
    }
    int ok = f && !ferror(f);
    if (f) {
        if (fclose(f)) ok = 0;
        tk_sha256_done(ctx, digest);
    }
    free(buf);
    free(ctx);
    for (int i = 0; i < 64; ++i) hex[i] = "0123456789abcdef"[digest[i / 2] >> (i & 1 ? 0 : 4) & 15];
    hex[64] = 0;
    *size = total;
    return ok;
}

#define NU_REPO                                                                                    \
    "https://github.com/" Q2POD_REPO "/releases/latest" /* tools/build.py --update-repo */
#define NU_API "https://api.github.com/repos/" Q2POD_REPO "/releases/tags/"
#define NU_GET "https://github.com/" Q2POD_REPO "/releases/download/"
#define NU_ASSET "update.tar"
#define NU_FILE "/mnt/mmc/update.tar"
#define NU_JSON "/tmp/q2-update.json"
#define NU_BATTERY 16 /* percent: under it, off a charger, stock's updater refuses to flash */
#define NU_TRIES 3    /* tries in a row that add nothing to the part, before a press gives up */
#define SH_RESERVE (64ull << 20) /* left free on the card beyond a download or what it unpacks */

enum {
    NU_IDLE,
    NU_RUNNING,
    NU_DONE,
    NU_LATEST,
    NU_NET,
    NU_MISSING,
    NU_CARD,
    NU_CANCELLED,
    NU_BUSY,
    NU_SPACE,
    NU_BAD
};

static struct {
    unsigned long thread;
    volatile int state, cancel, percent; /* cancel, percent: progress()'s pair */
    volatile int stage; /* for the label: 1 the tar is coming, 2 it is read back, 3 between tries */
    volatile int base;  /* the percentage the part held when this try began */
    unsigned need;      /* NU_SPACE's MB */
    widget_t *label;    /* the row's label while System Update is open, for the percentage */
} nu __attribute__((section(".scratch")));

extern int stock_fwupdate_trampoline(widget_t *win, void *ctx);

/* The notice (netupdate_poll): with Wi-Fi on, now and then the latest release's tag, kept when it
 * is newer than this build; Home tells of it once a release and System Update's row names it. */
#define NU_TOLD "/mnt/data/q2-update.told" /* the tag Home last told of */
#define NU_POLL_MS 2000u
#define NU_EVERY_MS (24u * 60 * 60 * 1000) /* between checks that reached GitHub */
#define NU_AGAIN_MS (60u * 60 * 1000)      /* after one that didn't */

static struct {
    unsigned at, polled; /* time_now_ms of the last check and the last poll; 0 none */
    volatile int busy;   /* the check's thread runs: tag is its */
    int ok, read;        /* the last check reached GitHub; told is NU_TOLD's */
    char tag[16], told[16];
} nc __attribute__((section(".scratch")));

#define NU_TOO_LONG 23 /* fetch_on: curl's WRITE_ERROR, with no ferror on the file */

/* curl's WRITEFUNCTION into a FILE; tidal.c's too */
unsigned curl_save(const void *data, unsigned size, unsigned n, void *file) {
    return fwrite(data, size, n, file) * size;
}

/* Stop even a response with no Content-Length before it can exceed the file's budget. A stalled
 * transfer can deliver data before its next progress call, even after the USB wait: not once
 * cancelled. */
typedef struct {
    void *file;
    unsigned left;
    volatile int *cancel;
} limited_file;

static unsigned save_limited(const void *data, unsigned size, unsigned n, void *ctx) {
    limited_file *out = ctx;
    if (*out->cancel || !size || n > out->left / size) return 0;
    out->left -= n * size;
    return curl_save(data, size, n, out->file);
}

/* xfer: a cancel flag followed by a percentage, nu's or the App Store's. */
static int progress(void *xfer, long long total, long long now, long long c, long long d) {
    volatile int *x = xfer;
    if (total >= 1024)
        x[1] = (unsigned)(now >> 10) * 100 / (unsigned)(total >> 10); /* KB: 32-bit math */
    return x[0];
}

/* One transfer: the latest tag (url without asset, headers only, no redirect) or the asset to file,
 * from its byte `from` on (HTTP Range) when the file holds those before it. With xfer, curl's
 * progress calls read its cancel, a header-only request's too, so a press ends one that hangs
 * (connecting, or waiting for an answer) at once rather than at its timeout. curl's own code. With
 * keep (header-only requests alone: a download's options would stay set), the handle is *keep's,
 * made there if none, and stays there for the caller to clean up, so the next request goes on its
 * connection, or resumes its TLS session on a new one. limit is the tag's capacity or the most
 * bytes the file may take: past them the transfer ends as NU_TOO_LONG, as a full card's does, which
 * ferror tells apart. secs is the whole transfer's deadline, 0 for none: a file takes as long as it
 * takes, but the optional artwork. */
static int fetch_on(void **keep, const char *url, void *file, char *tag, unsigned limit, long secs,
                    long *code, volatile int *xfer, long from) {
    limited_file out = { file, limit, xfer };
    void *c = keep && *keep ? *keep : tls_easy(url, 15, secs);
    char *location = 0;
    if (!c) return 1;
    curl_easy_setopt(c, 10002, url);     /* URL: a kept handle has the last one */
    curl_easy_setopt(c, 10018, "Q2Pod"); /* USERAGENT */
    /* xfer is nu's or sh's, both static, so the callback's pointer is good for every call */
    if (xfer) {
        curl_easy_setopt(c, 20219, progress); /* XFERINFOFUNCTION */
        curl_easy_setopt(c, 10057, xfer);     /* XFERINFODATA */
        curl_easy_setopt(c, 43, 0L);          /* NOPROGRESS off, for it */
    }
    if (file) {
        curl_easy_setopt(c, 52, 1L); /* FOLLOWLOCATION: to the asset host */
        /* REDIR_PROTOCOLS_STR: curl would follow one to plain http too, with no certificate */
        curl_easy_setopt(c, 10319, "https");
        /* WRITEFUNCTION and WRITEDATA */
        curl_easy_setopt(c, 20011, save_limited);
        curl_easy_setopt(c, 10001, &out);
        curl_easy_setopt(c, 19, 1024L); /* LOW_SPEED_LIMIT: a stalled transfer ends */
        curl_easy_setopt(c, 20, 30L);   /* LOW_SPEED_TIME */
        /* RESUME_FROM: curl fails a reply that isn't the range */
        if (from) {
            curl_easy_setopt(c, 21, from);
            curl_easy_setopt(
                c, 45, 1L); /* FAILONERROR: a 403/429/5xx keeps the part, not its error page */
        }
    } else {
        curl_easy_setopt(c, 44, 1L); /* NOBODY */
    }
    /* curl itself fails a body shorter than its Content-Length (PARTIAL_FILE). */
    int err = curl_easy_perform(c);
    if (!err) err = curl_easy_getinfo(c, 0x200002, code);            /* RESPONSE_CODE */
    if (!err && tag && !curl_easy_getinfo(c, 0x10001f, &location)) { /* REDIRECT_URL */
        const char *t = netupdate_tag(location);
        tk_snprintf(tag, limit, "%s", t ? t : "");
    }
    if (keep)
        *keep = c;
    else
        curl_easy_cleanup(c);
    return err;
}

/* url's body through the file tmp, NUL-terminated; 0 unless a whole 200 of 1 MB at most, or of the
 * artwork's limit, which has a deadline too. tmp is in RAM. */
static char *get_by(const char *url, long *code, const char *tmp, volatile int *xfer,
                    unsigned limit) {
    unsigned n = 0, most = limit ? limit : 1u << 20;
    void *f = fopen(tmp, "wb");
    int err = !f || fetch_on(0, url, f, 0, most, limit ? 15 : 0, code, xfer, 0);
    err = (f && fclose(f)) || err;
    char *body = err || *code != 200 ? 0 : read_all(tmp, most, &n);
    if (body && strlen(body) != n) free(body), body = 0; /* a NUL would hide the rest of the text */
    unlink(tmp);
    /* NOLINTNEXTLINE(clang-analyzer-security.ArrayBound): percent follows cancel in nu and sh */
    xfer[1] = 0;
    return body;
}

/* SH_OK when the card has bytes and SH_RESERVE free; else SH_SPACE and *need the MB short. */
static int room(unsigned long long bytes, unsigned *need) {
    unsigned fs[32] = { 0 }; /* statfs, MIPS o32: f_bsize word 1, f_bavail word 7 */
    if (statfs(CARD, fs)) return SH_CARD;
    unsigned long long have = (unsigned long long)fs[7] * fs[1], want = bytes + SH_RESERVE;
    if (have >= want) return SH_OK;
    *need = (unsigned)((want - have + (1u << 20) - 1) >> 20);
    return SH_SPACE;
}

/* A press's work, to the state it ends in. The old update.tar stays until the new one is whole:
 * only a part of the release's size and SHA-256, as the card gives it back, is renamed over it. */
static int update(void) {
    char tag[64] = "", url[256], want[65], got[65];
    unsigned size = 0, n = 0;
    long code = 0;
    if (fetch_on(0, NU_REPO, 0, tag, sizeof tag, 30, &code, &nu.cancel, 0) || code != 302 || !*tag)
        return nu.cancel ? NU_CANCELLED : NU_NET; /* a cancel ends this request itself */
    /* Tags are single-digit x.y.z, so strcmp orders them: nothing older than this build, which
     * stock's updater would flash. Q2POD_TAG is empty in --dev builds, which take any tag.
     * ponytail: a beta (BETA in tools/build.py) refuses its own version's release too, so its
     * testers install that from the card; take an equal tag under a beta if they shouldn't have to.
     */
    if (*Q2POD_TAG && strcmp(tag, Q2POD_TAG) <= 0) return NU_LATEST;
    if (nu.cancel) return NU_CANCELLED; /* pressed while checking, or the page was left */
    /* That tag's release, for what GitHub recorded of its update.tar; then the tar by the same tag,
     * so a release published meanwhile can't pair one's bytes with the other's digest. */
    snprintf(url, sizeof url, NU_API "%s", tag);
    char *json = get_by(url, &code, NU_JSON, &nu.cancel, 0);
    int found = json != 0, listed = netupdate_asset(json, NU_ASSET, &size, want);
    free(json);
    if (nu.cancel) return NU_CANCELLED;
    if (!found) /* 60 unauthenticated API requests an hour */
        return code == 403 || code == 429 ? NU_BUSY : code == 404 ? NU_MISSING : NU_NET;
    if (!listed) return NU_MISSING;
    /* Room for the tar and for stock's unpacking of it beside it. ponytail: an old update.tar the
     * new one replaces isn't counted as room. */
    long held = file_size(NU_FILE ".part"); /* its bytes are already out of the free room */
    unsigned long long left = 2ull * size - (held < 0 || (unsigned long)held > size ? 0 : held);
    int r = card_mounted() ? room(left, &nu.need) : SH_CARD;
    if (r) return r == SH_SPACE ? NU_SPACE : NU_CARD;
    snprintf(url, sizeof url, NU_GET "%s/" NU_ASSET, tag);
    /* The tar, each try carrying on from what the part holds: a try before it in this press, or
     * what a lost connection, a power cut or leaving the page left on the card. A part already
     * whole is only read back. Whatever a part holds (an older release's start, a card's stale
     * blocks), the read-back alone decides. ponytail: a part of another release costs the rest of
     * this one's download before it is found damaged and deleted. */
    int state = NU_RUNNING, tries = 0;
    while (state == NU_RUNNING) {
        long have = file_size(NU_FILE ".part");
        if (nu.cancel) {
            state = NU_CANCELLED;
            break;
        }
        if (have < 0 || (unsigned long)have > size) have = 0; /* none, or not this release's */
        if ((unsigned long)have == size) break;
        void *f = fopen(NU_FILE ".part", have ? "ab" : "wb");
        if (!f) return NU_CARD;
        nu.base = (int)((unsigned)(have >> 10) * 100 / ((size >> 10) + 1)); /* KB: 32-bit math */
        nu.percent = 0, nu.stage = 1;
        int err = fetch_on(0, url, f, 0, size - (unsigned)have, 0, &code, &nu.cancel, have),
            bad = ferror(f);
        bad =
            fflush(f) || fsync(fileno(f)) || bad; /* a part cut short too: it is carried on from */
        bad = fclose(f) || bad;
        if (nu.cancel)
            state = NU_CANCELLED;
        else if (bad)
            state = NU_CARD;
        else if (err == NU_TOO_LONG && !have) /* more than the release's size: not its tar */
            state = NU_BAD;
        else if (!err && code == (have ? 206 : 200))
            break;
        else if (!err && code == 404)
            state = NU_MISSING;
        else {
            /* A reply that wasn't the range asked for (curl's RANGE_ERROR, no 206, or more than
             * the range has) left the part unusable: the next try starts it again. */
            if (!err || err == 33 || err == NU_TOO_LONG) unlink(NU_FILE ".part");
            tries = file_size(NU_FILE ".part") > have ? 0 : tries + 1;
            nu.stage = 3;
            for (int i = 0; tries < NU_TRIES && i < 50 && !nu.cancel; ++i) usleep(100000); /* 5 s */
            if (tries == NU_TRIES || nu.cancel) state = nu.cancel ? NU_CANCELLED : NU_NET;
        }
    }
    if (state == NU_RUNNING) {
        nu.stage = 2;
        state = !netupdate_sha256(NU_FILE ".part", got, &n) ? NU_CARD
                : n != size || strcmp(got, want)            ? NU_BAD
                                                            : NU_DONE;
    }
    /* Read once, after the close and the check: a press while the card took the last bytes (the
     * fsync of the whole part, seconds on a slow card, the label at 100%) or gave them back is a
     * cancel too, not "Can't write". */
    if (nu.cancel) state = NU_CANCELLED;
    if (state == NU_DONE) {
        if (rename(NU_FILE ".part", NU_FILE) || !sync_file(NU_FILE)) state = NU_CARD;
        sync_file("/mnt/mmc"); /* the rename's directory entry, before stock flashes */
    }
    /* Kept for the next press to carry on from: what the network left, and what leaving the page
     * did (nu.cancel 2). A press's own cancel, a card error and a damaged part delete it. */
    if (state != NU_DONE && state != NU_NET && nu.cancel != 2) unlink(NU_FILE ".part");
    return state;
}

static void *worker(void *unused) {
    nu.state = update();
    return 0;
}

static void show(const char *text) {
    if (nu.label) theme_set_text(nu.label, text);
}

/* The row at rest: the newer release a check found, else its own name. */
static void named(void) {
    char s[96];
    if (!nc.busy && *nc.tag)
        tk_snprintf(s, sizeof s, tr("Update to %s"), nc.tag), show(s);
    else if (nu.label)
        widget_set_tr_text(nu.label, "update_online");
}

static int wait_done(const void *unused) {
    static const char *const said[] = {
        [NU_LATEST] = N_("Latest firmware installed"),
        [NU_NET] = N_("Can't reach GitHub"),
        [NU_MISSING] = N_("No update for this build"),
        [NU_CARD] = N_("Can't write to the card"),
        [NU_CANCELLED] = N_("Download cancelled"),
        [NU_BUSY] = N_("GitHub is busy, try later"),
        [NU_BAD] = N_("The download was damaged, try again"),
    };
    char s[112];
    if (nu.state == NU_RUNNING) {
        reset_poweroptions_timer(1, 1, 0); /* standby, auto power-off; not the screen's */
        int percent = nu.base + nu.percent * (100 - nu.base) / 100; /* of the whole tar */
        tk_snprintf(s, sizeof s, tr("Downloading %d%%"), percent);
        show(nu.cancel             ? tr("Cancelling…")
             : nu.stage == 3       ? tr("Reconnecting…")
             : nu.stage == 2       ? tr("Verifying…")
             : nu.stage && percent ? s
                                   : tr("Checking…"));
        return 8; /* RET_REPEAT */
    }
    pthread_join(nu.thread, 0);
    int state = nu.state;
    nu.state = NU_IDLE;
    if (state == NU_LATEST && !nc.busy) *nc.tag = 0; /* a press's answer is the newer */
    named();
    if (state == NU_SPACE)
        tk_snprintf(s, sizeof s, tr("Needs %u MB more space"), nu.need), toast(s);
    else if (state != NU_DONE)
        toast(tr(said[state]));
    else if (nu.label && !nu.cancel && card_mounted())
        fwupdate_tf(); /* stock's TF card update: its battery check and confirm */
    else
        /* USB storage may have taken the card and returned it since the worker finished. */
        toast(tr("Update downloaded: use TF card update"));
    return 0;
}

/* A second press cancels: the transfer ends at its next write or progress call. */
static int online_click(void *ctx, event_t *event) {
    if (nu.state == NU_RUNNING) {
        nu.cancel = 1;
        show(tr("Cancelling…"));
        /* NOLINTNEXTLINE(bugprone-branch-clone): empty, as need_link's below: each says why */
    } else if (nu.state != NU_IDLE) {
        /* ended, not yet joined by wait_done */
    } else if (I(g_power_capacity, 0) < NU_BATTERY && !g_usbdet_value) {
        /* before the download, as stock's updater after it */
        toast(tr("Charge the battery first"));
    } else if (!need_link(online_click, ctx)) {
        /* held for Smart Wi-Fi's link (a press while it waits takes its place), or none */
    } else {
        nu.cancel = nu.percent = nu.stage = nu.base = 0;
        nu.state = NU_RUNNING;
        if (pthread_create(&nu.thread, 0, worker, 0)) {
            nu.state = NU_IDLE;
            toast(tr("Can't start the download"));
        } else {
            show(tr("Checking…"));
            timer_add(wait_done, (void *)0, 500);
        }
    }
    return 0;
}

/* Leaving the page cancels: the card may be unmounted or shared over USB next. As 2, unless a press
 * cancelled already: the part, closed by then, stays for the next press to carry on from. */
static int label_gone(void *ctx, event_t *event) {
    if (nu.label == ctx) nu.label = 0, nu.cancel = nu.cancel ? nu.cancel : 2;
    return 0;
}

#define NU_AWAY_MS 10000 /* leave time for the other USB waits under the watchdog */

/* USB storage opens over System Update, so label_gone won't run. Keep the part unless a press
 * already cancelled it. Wait for the worker to close it and leave the join to wait_done.
 * ponytail: save_limited stops new chunks, but a stalled worker can still flush previously
 * buffered bytes when it closes the part after NU_AWAY_MS. */
void netupdate_card_away(void) {
    if (nu.state == NU_IDLE) return;
    if (!nu.cancel) nu.cancel = 2;
    for (int k = 0; nu.state == NU_RUNNING && k < NU_AWAY_MS / 100; ++k) usleep(100000);
}

/* systemset_fwupdate_page_init: stock's two rows (0x4c8760), each button named by its index, which
 * stock's click (0x4c85cc) reads with atoi: 0 TF card update, 1 Shanling's server. Renamed "2", the
 * second does nothing in stock's click and ours runs. */
int ringnav_fwupdate(widget_t *win, void *ctx) {
    static const char *const icons[] = { 0 };
    int result = stock_fwupdate_trampoline(win, ctx);
    widget_t *view = win ? widget_lookup(win, "scroll_view_fwupdate", 1) : (void *)0;
    widget_t *button = view && widget_count_children(view) == 2
                           ? widget_get_child(widget_get_child(view, 1), 0)
                           : 0;
    if (button) {
        widget_set_name(button, "2");
        widget_on(button, EVT_CLICK, online_click, 0);
        nu.label = widget_get_child(button, 0);
        widget_on(nu.label, EVT_DESTROY, label_gone, nu.label);
        if (nu.state == NU_RUNNING)
            show(tr("Downloading…"));
        else if (*nc.tag)
            named(); /* else stock's name, as it built the row */
        pod_rows(win, "scroll_view_fwupdate", POD_REMIND_DAILY, 1, icons);
    }
    return result;
}

static void *nc_worker(void *unused) {
    char tag[64] = "";
    long code = 0;
    int ok = !fetch_on(0, NU_REPO, 0, tag, sizeof tag, 30, &code, 0, 0) && code == 302 && *tag;
    if (ok) tk_snprintf(nc.tag, sizeof nc.tag, "%s", strcmp(tag, Q2POD_TAG) > 0 ? tag : "");
    nc.ok = ok;
    nc.busy = 0;
    return 0;
}

/* power_poll: a release newer than this build told without a press. Only while Wi-Fi is on anyway
 * (Smart Wi-Fi's radio isn't woken for it), Network Update's header-only request for the latest tag
 * (no API request), a day apart, an hour after one that failed. Once a release, on Home with the
 * screen on; the tag is recorded first, so a toast missed isn't shown again. --dev builds have no
 * tag to compare and check nothing. System Update's Update Notifications Off checks nothing either,
 * and takes back a tag found: its row stops reading "Update to X". */
void netupdate_poll(void) {
    unsigned now = time_now_ms();
    unsigned long tid;
    char s[224];
    if (!*Q2POD_TAG) return;
    if (!pod_value(POD_REMIND_DAILY)) { /* not while a check thread owns the tag, as named() */
        if (!nc.busy) *nc.tag = 0, nc.at = 0; /* back On: check at once */
        return;
    }
    if (nc.busy || (nc.polled && now - nc.polled < NU_POLL_MS)) return;
    nc.polled = now | !now;
    widget_t *top = window_manager_get_top_window(window_manager());
    if (*nc.tag && g_backlight_status && top &&
        !tk_strcmp(widget_get_prop_str(top, "name", ""), "home_page")) {
        if (!nc.read) nc.read = 1, BLOB_IO(NU_TOLD, nc.told, 0);
        if (strncmp(nc.told, nc.tag, sizeof nc.tag)) {
            memcpy(nc.told, nc.tag, sizeof nc.told);
            BLOB_IO(NU_TOLD, nc.told, 1);
            tk_snprintf(s, sizeof s, tr("Q2 Pod %s is out: System Update → Network update"),
                        nc.tag);
            toast(s);
            return;
        }
    }
    if ((nc.at && now - nc.at < (nc.ok ? NU_EVERY_MS : NU_AGAIN_MS)) || nu.state == NU_RUNNING ||
        get_wifisignal() <= 0)
        return;
    nc.at = now | !now, nc.busy = 1;
    if (pthread_create(&tid, 0, nc_worker, 0))
        nc.busy = 0;
    else
        pthread_detach(tid);
}

/* The App Store (Library's row): its Apps, Games and Themes tabs (app_store.c draws them), then
 * Check for Updates, Update All while an app offers Update, and a row per app or theme of the open
 * tab, by name: its name over its GitHub owner (a theme's, nothing), or what is
 * happening to it, and its state at the row's end. One job at a time on one thread: a check (the
 * list, then the latest tags) on opening or from Check for Updates, an install, a remove or Setup's
 * language pack (shelf_languages). An
 * install or update pressed while a job runs, and Update All's, wait their turn (sh.wait). Leaving
 * the page leaves them running; their progress shows when the page opens again. */
#define SH_JSON "/tmp/q2-shelf.json"
#define SH_LIST SH_DIR "/sources.list" /* the last list fetched, for the page offline */
/* 中文版：清单读本仓库的 sources.list —— 上游那份原样，只把 [Languages] 换成我们的中文语言包
 * （合并上游时 sources.list 跟着上游走，别整份取回 upstream 的 URL）。 */
#define SH_LIST_URL "https://raw.githubusercontent.com/Zoezo01/q2-pod-zh/main/sources.list"
#define SH_ICONS_URL "https://raw.githubusercontent.com/DiamondBond/q2-pod/main/assets/icons/store"
#define ICON_LIST_MAX (16u << 10) /* 199 repository lines and the sheet's digest */
#define ICON_SHEET_MAX (1u << 20)
#define SH_CUSTOM SD_POD "/custom-sources.list" /* the user's own, never fetched or copied */
#define TH_REPO "DiamondBond/q2-pod-themes"     /* the themes' list and their releases */
#define TH_URL "https://raw.githubusercontent.com/" TH_REPO "/main/themes.list"
#define TH_GET "https://github.com/" TH_REPO "/releases/download/"
#define TH_LIST SH_DIR "/themes.list" /* the last list fetched with a theme in it */
#define TH_CAP (1u << 16)             /* the most of it kept or read */
#define SH_STALE_MS (10 * 60 * 1000ull)
#define SH_RECHECK_MS (60 * 1000ull) /* Check for Updates' least gap: a request per tagged app */
#define SH_LOST 2 /* apps in a row with no answer from GitHub: a check ends there */
enum { JOB_CHECK = 1, JOB_INSTALL, JOB_REMOVE, JOB_LANG };
enum { ST_INSTALL, ST_UPDATE, ST_INSTALLED };
enum { ALL_WAITING = 1, ALL_UPDATED, ALL_FAILED };
/* map's rows that are no app: Check for Updates, the first, and Update All under it */
enum { ROW_CHECK = SH_MAX, ROW_ALL };

static struct {
    unsigned long thread;
    volatile int running, cancel, percent, stage, result; /* cancel, percent: progress()'s pair */
    int job, app, armed, rows, n, map[SH_MAX + 2];        /* map: app, theme or ROW_CHECK/ALL */
    int manual;                                           /* the check is Check for Updates' */
    unsigned need;                                        /* SH_SPACE's MB */
    unsigned long long checked;                           /* now_ms_on(7) of the last whole check */
    widget_t *page, *view, *row[SH_MAX + 2];
    char kept[sizeof apps->id];   /* selected row's sh_key, empty for none */
    int kept_at;                  /* and its place, kept if its row goes */
    int tab;                      /* open: 0 Apps, 1 Games, 2 Themes; kept while the Q2 is on */
    widget_t *strip;              /* the tabs (app_store.c store_tabs) */
    int clicks;                   /* sh_click's running, which a job's end waits for (sh_wait) */
    int queue[NEEDS_MAX], queued; /* the apps a finished install needs, not yet installed */
    int chained;                  /* the job running is one of those, not the user's */
    char needer[32];              /* the app that needs them */
    int wait[SH_MAX], waiting;    /* installs pressed while a job ran, and Update All's, in turn */
    int updates;                  /* the apps whose rows offer Update, both tabs' (sh_rows) */
    const char *note; /* the theme job's toast for the pick (theme_sync, theme_removing), else 0 */
    unsigned char batch[SH_MAX]; /* Update All's result per app, 0 for other jobs in sh.wait */
    unsigned char icons[SH_MAX]; /* square plus one (at most 200), zero without a sheet */
    /* The check's list (n apps), the page's once the check ends. Last, as at 32 KB it would put any
     * field after it past a load's 16-bit offset. */
    shelf_app next[SH_MAX];
} sh __attribute__((section(".scratch")));

/* Whether row i is app id's: a theme's row (sh.app, TH_ROW on) is none. */
static int is(int i, const char *id) {
    return (unsigned)i < TH_ROW && i < shelf_n && !strcmp(apps[i].id, id);
}

static int sh_find(const char *id) {
    for (int i = 0; i < shelf_n; ++i)
        if (is(i, id)) return i;
    return -1;
}

/* USB storage or a check can replace the sheet under an open page. Keep each row's state,
 * but give the labels their full width and forget both tabs' squares. */
static void icons_hide(void) {
    for (int r = 0; sh.page && r < sh.rows; ++r) {
        if (sh.map[r] >= SH_MAX || !sh.icons[sh.map[r]]) continue;
        widget_t *row = sh.row[r];
        int state = widget_get_prop_int(row, "_state", -1);
        widget_set_prop_int(row, "_icon", -1);
        widget_set_prop_int(row, "_state", -2);
        store_state(row, state);
    }
    memset(sh.icons, 0, sizeof sh.icons);
}

int shelf_working(void) { return sh.running; }
void shelf_card_away(void) {
    if (!sh.job && !sh.page) shelf_n = shelf_tn = 0;
    icons_hide();
    sh.checked = 0;
}

/* The folder (".<id>") an install or remove is replacing, else 0: addon.c starts no app there. The
 * language pack's job has no app (-1) until its list is in (languages); a theme's has none. */
const char *shelf_busy(void) {
    if (!sh.running || sh.job == JOB_CHECK || (unsigned)sh.app >= SH_MAX) return 0;
    return (sh.job == JOB_LANG ? sh.next : apps)[sh.app].dir;
}

/* Row i's name: app i's, or theme row i's. */
static const char *sh_name(int i) {
    return i >= TH_ROW ? shelf_themes[i - TH_ROW].name : apps[i].name;
}

/* The folder a remove is deleting or an install moving into place (stage 3 on), else 0: addon.c
 * opens no page there. */
const char *shelf_moving(void) { return sh.stage >= 3 ? shelf_busy() : 0; }

/* glibc 2.28 MIPS o32 stat v3: st_mode at byte 20; 0 when path is missing. */
unsigned file_mode(const char *path) {
    unsigned info[36];
    return __xstat(3, path, info) ? 0 : info[5] & 0170000;
}

static char *get(const char *url, long *code) { return get_by(url, code, SH_JSON, &sh.cancel, 0); }

/* The release's tag (also a->latest), its zip's URL and size, and its SHA-256, "" where GitHub
 * gives none. */
static int release(shelf_app *a, char *tag, char *url, unsigned *size, char *sha) {
    char api[160];
    long code = 0;
    snprintf(api, sizeof api, "https://api.github.com/repos/%s/releases/latest", a->repo);
    char *json = get(api, &code);
    int r = !json ? SH_NET : shelf_release(json, tag, 32, url, 256, size, sha) ? SH_OK : SH_MISSING;
    if (!r && langpack(a)) { /* 中文版: 语言包的版本是资产名 langs-zh-<版本>.zip 里的版本号，不是
                                Release tag */
        char asset[128], ver[32];
        if (release_zipname(json, asset, sizeof asset) && langpack_ver(asset, ver, sizeof ver))
            snprintf(tag, 32, "%s", ver);
        else
            r = SH_BAD; /* the zip's name carries no version: say so rather than record the firmware
                           tag */
    }
    if (code == 404) r = SH_MISSING;             /* no release */
    if (code == 403 || code == 429) r = SH_BUSY; /* 60 unauthenticated requests an hour */
    free(json);
    if (!r) snprintf(a->latest, sizeof a->latest, "%s", tag);
    return r;
}

/* A check's answer for a: the latest release's tag into a->latest from github.com's releases/latest
 * redirect, as Network Update's NU_REPO, so no API request. The API allows 60 an hour, and a check
 * of every app ran out part way: the list's end, the Games tab, kept no state until another check.
 * An install still asks the API (release) for its zip.
 * ponytail: the tag is the redirect's URL path segment, the .tag file the API's tag_name; a tag
 * with characters a URL escapes would read UPDATE after its install: decode it if one ever does.
 * A latest release with no zip reads UPDATE too, and its install says "No update for this build".
 */
static int latest(shelf_app *a, void **keep) {
    if (langpack(a)) { /* 中文版: ask the API for the release (its zip's asset name holds the pack's
                          version) */
        char tag[32], url[256], sha[65];
        unsigned size = 0;
        (void)keep;
        return release(a, tag, url, &size,
                       sha); /* latest becomes the pack's version, not the release tag */
    }
    char url[160], tag[32] = "";
    long code = 0;
    snprintf(url, sizeof url, "https://github.com/%s/releases/latest", a->repo);
    if (fetch_on(keep, url, 0, tag, sizeof tag, 30, &code, &sh.cancel, 0))
        return sh.cancel ? SH_CANCELLED : SH_NET; /* a row's press ends the request itself */
    /* refused: no word on a release, so the one known stays */
    if (code == 403 || code == 429 || code >= 500) return SH_BUSY;
    if (code != 302 || !*tag) return SH_MISSING; /* no release: a redirect to /releases */
    snprintf(a->latest, sizeof a->latest, "%s", tag);
    return SH_OK;
}

/* Start each file on Apps. Keep the list's ids (even dropped ones) ahead of the card's.
 * The count; *own, the list's. No custom apps without a list. */
static int custom_sources(const char *list, shelf_app *out, int *own) {
    unsigned m = 0;
    *own = shelf_sources(list, out, SH_LIST_MAX);
    if (!*own) return 0;
    char *mine = read_all(SH_CUSTOM, 1u << 16, &m);
    int n = append_sources(mine, out, *own, *own + SH_CUSTOM_MAX);
    free(mine);
    return n;
}

/* themes.list's lines (its FORMAT.md), "id  version  level  Name", the fields two or more spaces
 * apart, into out: at most max, a line any field fails skipped whole ("#" starts a comment); the
 * count. The id is valid_id's (it names a card folder and goes into a URL and unzip's command), the
 * version 1 to 7 of a-z, A-Z, 0-9 and ._- (in the release's tag), the level a digit from 1 to
 * THEME_LEVEL (so no row is a theme this firmware would draw in part), the name 1 to 27 bytes with
 * no control byte. ponytail: an id listed twice is two rows of one folder; the themes' checker
 * refuses such a list. */
int shelf_themes_read(const char *text, shelf_theme *out, int max) {
    int n = 0;
    for (const char *p = text, *e; p && *p && n < max; p = *e ? e + 1 : e) {
        e = strstr(p, "\n") ?: p + strlen(p);
        const char *end = e, *q = p, *w[3];
        unsigned len[3], bad = 0;
        while (end > p && (unsigned char)end[-1] <= ' ') --end; /* "\r" too */
        for (int k = 0; k < 3; ++k) {
            const char *gap;
            for (w[k] = q; q < end && *q != ' '; ++q) {}
            len[k] = q - w[k];
            for (gap = q; q < end && *q == ' '; ++q) {}
            bad |= q - gap < 2;
        }
        shelf_theme t = { 0 };
        unsigned nn = end - q;
        bad |= len[0] >= sizeof t.id || len[1] >= sizeof t.version || !only(w[1], len[1], 2) ||
               len[2] != 1 || *w[2] < '1' || *w[2] > '0' + THEME_LEVEL || nn >= sizeof t.name;
        for (const char *c = q; c < end; ++c) bad |= (unsigned char)*c < ' ' || *c == 127;
        if (bad) continue;
        t.level = *w[2] - '0';
        memcpy(t.id, w[0], len[0]), memcpy(t.version, w[1], len[1]), memcpy(t.name, q, nn);
        if (valid_id(t.id)) out[n++] = t;
    }
    return n;
}

static const char *cache_path(const char *pod, const char *old) {
    if (access(old, 0)) return pod;
    if (access(pod, 0)) return old;
    /* A truncated catalogue mustn't hide a usable older one on an offline card. */
    unsigned n;
    char *list = read_all(pod, TH_CAP, &n);
    shelf_theme theme;
    shelf_app app;
    int usable =
        !strcmp(pod, TH_LIST) ? shelf_themes_read(list, &theme, 1) : shelf_sources(list, &app, 1);
    free(list);
    return usable ? pod : old;
}
static void cache_save(const char *pod, const char *old, char *text, unsigned n) {
    char tmp[64];
    const char *path = cache_path(pod, old);
    if (path == pod) card_mkdir(SD_STORE);
    snprintf(tmp, sizeof tmp, "%s.tmp", path);
    if (blob_io(path, tmp, text, n, 1)) sync_file(path);
}

/* The card's copy of themes.list into the Themes tab's rows, on the UI thread with no theme's job
 * running (the page opened with none, a check's end). */
static void th_load(void) {
    unsigned n = 0;
    char *text = read_all(cache_path(TH_LIST, SD_POD "/themes.list"), TH_CAP, &n);
    shelf_tn = shelf_themes_read(text, shelf_themes, TH_MAX);
    free(text);
}

/* Theme row i's state in dir (the installed folder's parent, or a staged one): INSTALL without
 * <id>/theme.txt there, else INSTALLED when its version line (in the file's first 510 bytes, as
 * FORMAT.md keeps it) is the list's and UPDATE when it isn't or has none. */
static int th_state_in(const char *dir, int i) {
    char path[96], text[512], version[8];
    snprintf(path, sizeof path, "%s/%s/theme.txt", dir, sh_id(i));
    if (!state_read(path, text, sizeof text)) return ST_INSTALL;
    card_theme_words(text, "version ", version, sizeof version);
    return strcmp(version, shelf_themes[i - TH_ROW].version) ? ST_UPDATE : ST_INSTALLED;
}

/* Keep the old theme outside staging until the checked replacement is in place. A second
 * failure restoring it must leave the backup intact, even across the next install. */
static int th_move(int i, const char *from) {
    char cmd[64], old[64], staged_dir[96];
    const char *dir = card_theme_dir(sh_id(i));
    snprintf(cmd, sizeof cmd, "%s/%s", dir, sh_id(i));
    if (!from) return remove_dir(cmd);
    if (th_state_in(from, i) != ST_INSTALLED) return SH_BAD;
    snprintf(staged_dir, sizeof staged_dir, "%s/%s", from, sh_id(i));
    int level = shelf_themes[i - TH_ROW].level;
    if (level >= 5 && !theme_package_ok(staged_dir, level == 6 ? sh_id(i) : 0)) return SH_BAD;
    if (!strcmp(dir, SD_THEMES)) card_mkdir(SD_THEMES);
    snprintf(old, sizeof old, SH_DIR "/%s.theme-old", sh_id(i));
    if (!card_absent(old)) return SH_RECOVERY;
    int installed = th_state_in(dir, i) != ST_INSTALL;
    if (installed ? rename(cmd, old) : !card_absent(cmd)) return SH_CARD;
    int r = SH_OK;
    if (rename(staged_dir, cmd))
        r = installed && rename(old, cmd) ? SH_RECOVERY : SH_CARD;
    else {
        if (installed && rename(old, staged_dir)) r = SH_RECOVERY;
        sh.note = theme_sync(sh_id(i));
    }
    system("sync");
    return r;
}

/* ST_INSTALLED for a matching tag or unfinished removal, ST_UPDATE for an older tag, else -1. */
static int sh_tagged(const shelf_app *a) {
    char path[96], tag[40];
    app_file(path, sizeof path, a->id, ".tag");
    state_read(path, tag, sizeof tag); /* "\n" and the tag */
    /* 中文版：语言包只看仓库里的版本是否更新（本地装未发布的新包不该提示装回旧包）。 */
    if (tag[1] && (langpack(a) ? !pack_update(a->latest, tag + 1)
                               : !*a->latest || !strcmp(tag + 1, a->latest)))
        return ST_INSTALLED;
    /* A nested removal can fail even after deleting the tag. Keep Remove available then,
     * even if a check found an update or a separate root copy would offer one. */
    snprintf(path, sizeof path, APP_REMOVING, a->id);
    if (regular(path) && !special_id(a->id)) return ST_INSTALLED;
    return tag[1] ? ST_UPDATE : -1;
}

typedef struct {
    const char *digest;
    unsigned squares;
} icon_sheet;

/* Only the last line names the sheet. Each line before it needs a square after the fallback. */
static icon_sheet icons_index(const char *list, unsigned n) {
    if (n && list[n - 1] == '\n') --n;
    if (n < 64 || !sha_digits(list + n - 64)) return (icon_sheet){ 0 };
    const char *digest = list + n - 64;
    unsigned squares = 1;
    for (const char *p = list, *e; p < digest; p = e + 1) {
        e = strstr(p, "\n");
        const char *slash = strstr(p, "/");
        if (!e || e >= digest || !slash || slash >= e || !only(p, slash - p, 1) ||
            !only(slash + 1, e - slash - 1, 2))
            return (icon_sheet){ 0 };
        ++squares;
    }
    return (icon_sheet){ digest, squares };
}

/* How many 40 px squares the named sheet holds, zero for a different or unusable sheet.
 * Bound the read on the UI thread and the whole image demo decodes. */
static unsigned sheet_squares(const char *path, const char *digest) {
    char hex[65];
    unsigned n, w, h;
    if (png_header(path, ICON_SHEET_MAX, &w, &h) != 6 || w != STORE_COLS * STORE_ICON || !h ||
        h > 1024 || h % STORE_ICON || !netupdate_sha256(path, hex, &n) || memcmp(hex, digest, 64))
        return 0;
    return h / STORE_ICON * STORE_COLS;
}

/* Verify the pair even offline. A cut can leave either file older than the other.
 * Keep the indexes for both tabs so changing tabs needs no card read or new decode. */
static void icons_load(void) {
    unsigned n;
    memset(sh.icons, 0, sizeof sh.icons);
    image_manager_unload_bitmap_by_name(image_manager(), "file://" STORE_ART ".png");
    char *list = read_all(STORE_ART ".list", ICON_LIST_MAX, &n);
    if (!list) return;
    icon_sheet sheet = icons_index(list, n);
    if (sheet.digest && sheet_squares(STORE_ART ".png", sheet.digest) >= sheet.squares) {
        n = sheet.digest - list;
        split_lines(list, n);
        for (int i = 0; i < shelf_n; ++i)
            sh.icons[i] = (unsigned char)(line_number(list, n, apps[i].repo) + 1);
    }
    free(list);
}

/* Use a matching copy. Otherwise move the list aside until the sheet is in place.
 * A failed restore leaves the backup alone and the rows without icons until the next check. */
static int icons_ready(icon_sheet sheet) {
    unsigned have = sheet_squares(STORE_ART ".png", sheet.digest);
    if (have) return have >= sheet.squares;
    long code = 0;
    card_mkdir(SD_STORE);
    void *f = fopen(STORE_ART ".tmp", "wb");
    if (!f) return 0;
    int ok = !fetch_on(0, SH_ICONS_URL ".png", f, 0, ICON_SHEET_MAX, 15, &code, &sh.cancel, 0) &&
             code == 200 && !ferror(f) && !fflush(f) && !fsync(fileno(f));
    if (fclose(f) || !ok || sh.cancel ||
        sheet_squares(STORE_ART ".tmp", sheet.digest) < sheet.squares)
        return 0;
    int saved = !card_absent(STORE_ART ".list");
    if (saved && rename(STORE_ART ".list", STORE_ART ".list.old")) return 0;
    if ((saved && !sync_file(SD_STORE)) || rename(STORE_ART ".tmp", STORE_ART ".png")) {
        if (saved && !rename(STORE_ART ".list.old", STORE_ART ".list")) sync_file(SD_STORE);
        return 0;
    }
    unlink(STORE_ART ".list.old");
    sync_file(STORE_ART ".png");
    sync_file(SD_STORE);
    /* The rename took effect even if a final sync failed. Check what reads back. */
    return sheet_squares(STORE_ART ".png", sheet.digest) >= sheet.squares;
}

/* Each fresh catalogue gets store.list. Leave an unchanged pair alone. */
static void icons_fetch(void) {
    long code = 0;
    char *list = get_by(SH_ICONS_URL ".list", &code, SH_JSON, &sh.cancel, ICON_LIST_MAX);
    if (!list) return;
    unsigned n = strlen(list);
    icon_sheet sheet = icons_index(list, n);
    if (!sheet.digest || sh.cancel || !icons_ready(sheet)) {
        unlink(STORE_ART ".tmp");
        free(list);
        return;
    }
    if (!file_holds(STORE_ART ".list", list, n, ICON_LIST_MAX) &&
        blob_io(STORE_ART ".list", STORE_ART ".list.tmp", list, n, 1)) {
        sync_file(STORE_ART ".list");
        sync_file(SD_STORE);
    }
    free(list);
}

/* Both a check and Setup's language pack can bring a new list. Keep known releases and a
 * removal row for each installed app the list dropped, within the offline list's limit. */
static int keep_installed(int own, int n) {
    for (int k = 0; k < n; ++k) {
        int i = sh_find(sh.next[k].id);
        if (i >= 0 && !sh.next[k].dropped && !strcmp(apps[i].repo, sh.next[k].repo))
            memcpy(sh.next[k].latest, apps[i].latest, sizeof sh.next[k].latest);
    }
    for (int i = 0; i < shelf_n && own < SH_LIST_MAX; ++i) {
        int listed = 0;
        for (int k = 0; k < n; ++k) listed |= !strcmp(sh.next[k].id, apps[i].id);
        if (!listed && sh_tagged(&apps[i]) >= 0) {
            sh.next[n] = apps[i], sh.next[n].dropped = 1, *sh.next[n++].latest = 0;
            ++own;
        }
    }
    return n;
}

/* A check: the list fetched into sh.next with SH_CUSTOM's (custom_sources), kept as SH_LIST without
 * SH_CUSTOM's and with any app it dropped that is still installed (so it can be removed), else the
 * page's own; then the latest releases for apps with an installed tag. A dropped app is never asked
 * or installed: dropping it is what stops a taken-over repo's releases reaching a Q2
 * (GHSA-8wpr-pmqx-538x).
 * A listed app keeps the latest release the page knew for it, from the same repo, until this check
 * asks again: a check stopped part way (a row's press, or SH_LOST) or turned away (GitHub out of
 * reach, or refusing) leaves an UPDATE row as it was: read INSTALLED, its press would offer
 * removal. Whether every installed tag was checked: a list that failed is fetched again with the
 * next check. */
static int check(void) {
    char text[SH_LIST_MAX * 120 + sizeof "[Languages]\n[Games]\n"];
    unsigned m = 0;
    long code = 0;
    char *list = get(SH_LIST_URL, &code);
    int own, n = custom_sources(list, sh.next, &own), mine = n, fresh = n > 0, ok = 1;
    free(list);
    if (fresh)
        n = keep_installed(own, n);
    else
        memcpy(sh.next, apps, sizeof sh.next), n = shelf_n; /* a bad list never replaces one */
    for (int g = 0; fresh && g < 3; ++g) {
        const char *header = g == 1 ? "[Languages]\n" : g == 2 ? "[Games]\n" : "";
        for (int k = 0; k < n; ++k) {
            const shelf_app *a = &sh.next[k];
            if ((a->game ? 2 : a->lang) != g || (k >= own && k < mine)) continue;
            m += snprintf(text + m, sizeof text - m, "%s%s%s %s\n", header, a->dropped ? "-" : "",
                          a->repo, a->name);
            header = "";
        }
    }
    if (fresh) cache_save(SH_LIST, SD_POD "/sources.list", text, m);
    /* then the themes' list, kept as fetched when a line of it is a theme's (a bad list never
     * replaces one), for the UI thread to read at the check's end (th_load) */
    char *themes = fresh ? get(TH_URL, &code) : 0;
    shelf_theme one;
    m = themes ? strlen(themes) : 0;
    if (m < TH_CAP && shelf_themes_read(themes, &one, 1))
        cache_save(TH_LIST, SD_POD "/themes.list", themes, m);
    free(themes);
    sh.n = n;
    /* one handle for the apps' requests, all to github.com */
    void *head = 0;
    for (int k = 0, lost = 0; k < n && !sh.cancel && lost < SH_LOST; ++k) {
        if (sh.next[k].dropped || sh_tagged(&sh.next[k]) < 0) continue;
        int r = latest(&sh.next[k], &head);
        lost = r == SH_NET ? lost + 1 : 0;
        if (r == SH_MISSING) { /* checked: no release yet */
            *sh.next[k].latest = 0;
            continue;
        }
        ok &= !r;
        if (!sh.result) sh.result = r; /* SH_NET or SH_BUSY, for sh_told */
    }
    if (head)
        curl_easy_cleanup(head);
    else if (!fresh) /* no list fetched and no installed tag checked: let the next press retry */
        sh.result = SH_NET, ok = 0;
    if (fresh && !sh.cancel) icons_fetch(); /* optional artwork comes after the version checks */
    return ok;
}

/* Whether the list as it is now, fetched for this install, still names app i's repo: SH_OK, SH_NET
 * with no list to be had, SH_MISSING once the repo is dropped or gone from it, SH_CANCELLED when
 * cancelled meanwhile. The page's list may be the card's of days ago (opened with no Wi-Fi, the
 * opening check stopped by a press, or the list out of reach while GitHub's API answered;
 * GHSA-8wpr-pmqx-538x).
 * ponytail: an install needs raw.githubusercontent.com as well as the API; a network that blocks
 * only the list's host installs nothing. */
static int listed(int i) {
    shelf_app *now = sh.next; /* only the worker uses this table during an install */
    long code = 0;
    char *list = get(SH_LIST_URL, &code);
    int own, n = custom_sources(list, now, &own), r = n ? SH_MISSING : SH_NET;
    free(list);
    for (int k = 0; k < n; ++k)
        if (!now[k].dropped && !strcmp(now[k].repo, apps[i].repo)) r = SH_OK;
    return sh.cancel ? SH_CANCELLED : r;
}

/* The same for theme row i: its line gone from themes.list withdraws it. By id alone, as a version
 * the list has moved on from still installs if its release is there, and reads UPDATE after. */
static int th_listed(int i) {
    shelf_theme now[TH_MAX];
    long code = 0;
    char *list = get(TH_URL, &code);
    int n = shelf_themes_read(list, now, TH_MAX), r = list ? SH_MISSING : SH_NET;
    free(list);
    for (int k = 0; k < n; ++k)
        if (!strcmp(now[k].id, sh_id(i))) r = SH_OK;
    return sh.cancel ? SH_CANCELLED : r;
}

/* Cancel lands during the download, else after the step it was pressed in; never once moving
 * starts. The zip is unpacked only when it is, as the card gives it back, of the size and SHA-256
 * GitHub recorded for the release's (Network Update's check of its tar). ponytail: a zip uploaded
 * before GitHub recorded digests (June 2025) has none and is checked by TLS and curl's length check
 * alone; unzip's CRCs are the only checks in a zip. */
static int install(int i) {
    char tag[32], url[256], part[96], path[96], want[65] = "", got[65];
    unsigned size = 0, total = 0, n = 0;
    long code = 0;
    int th = i >= TH_ROW, r = SH_OK;
    if (th) /* the zip its list line names (FORMAT.md): no API request, so no size or digest */
        snprintf(url, sizeof url, TH_GET "%s-%s/%s.zip", sh_id(i), shelf_themes[i - TH_ROW].version,
                 sh_id(i));
    else
        r = apps[i].dropped ? SH_MISSING : release(&apps[i], tag, url, &size, want);
    if (sh.cancel) return SH_CANCELLED;
    if (r) return r;
    if (system("rm -rf " STAGING)) return SH_CARD; /* never mix two downloads */
    card_mkdir(SH_DIR);
    mkdir(STAGING, 0755);
    if (!th) mkdir(SH_DIR "/apps", 0755);
    if ((r = room(size, &sh.need))) return r;
    staged(part, sizeof part, i, ".part");
    void *f = fopen(part, "wb");
    if (!f) return SH_CARD;
    sh.stage = 1;
    /* its release's size, or what a theme may unpack to; 1 MB over for a server's error page */
    unsigned most = (th ? shelf_cap(i) : size) + (1u << 20);
    int err = fetch_on(0, url, f, 0, most, 0, &code, &sh.cancel, 0), bad = ferror(f);
    bad = fclose(f) || bad;
    r = sh.cancel            ? SH_CANCELLED
        : bad                ? SH_CARD
        : err == NU_TOO_LONG ? SH_BAD
        : err                ? SH_NET
        : code == 404        ? SH_MISSING
        : code != 200        ? SH_BUSY
                             : SH_OK;
    if (!r) sh.stage = 2;
    if (!r && *want)
        r = !netupdate_sha256(part, got, &n) ? SH_CARD
            : n != size || strcmp(got, want) ? SH_BAD
                                             : SH_OK;
    if (!r) r = shelf_list(i, &total);
    if (!r) r = room(total, &sh.need);
    if (!r) r = shelf_unpack(i);
    if (!r && !th && *apps[i].bin) {
        /* Require a regular file before stopping the installed app. Let the card match the case. */
        char bin[sizeof STAGING + 64];
        snprintf(bin, sizeof bin, STAGING "/%s/%s", apps[i].id, apps[i].bin);
        if (!regular(bin)) r = SH_BAD;
    }
    if (!r && i == SH_PACK) {
        char raw[512];
        snprintf(path, sizeof path, STAGING "/%s/%s/q2app", apps[i].id, apps[i].dir);
        if (!state_read(path, raw, sizeof raw) || number(raw, "lang") != 1) r = SH_BAD;
    }
    if (!r && sh.cancel) r = SH_CANCELLED;
    if (!r && th) { /* its folder whole, as unzip staged it */
        sh.stage = 3;
        snprintf(path, sizeof path, STAGING "/%s/Q2Pod/themes", sh_id(i));
        r = th_move(i, path);
    } else if (!r) {
        sh.stage = 3;
        if (!addon_quit(apps[i].dir)) r = SH_CARD;
        if (!r) r = shelf_place(i);
        if (!r) language_sync(); /* a language pack's update, copied for the next start */
    }
    system("rm -rf " STAGING);
    return r;
}

/* Install only the list's own [Languages] entry. The Store may be open: install reads a
 * private slot and the list stays in sh.next until sh_wait joins the worker. */
static int languages(void) {
    long code = 0;
    char *list = get(SH_LIST_URL, &code);
    int own, n = custom_sources(list, sh.next, &own), k = 0;
    free(list);
    while (k < own && !sh.next[k].lang) ++k;
    if (k == own) return n ? SH_MISSING : SH_NET;
    if (special_id(sh.next[k].id)) return SH_BAD;
    sh.n = keep_installed(own, n);
    apps[SH_PACK] = sh.next[k], sh.app = k;
    int r = install(SH_PACK);
    memcpy(sh.next[k].latest, apps[SH_PACK].latest, sizeof sh.next[k].latest);
    return r;
}

static void *sh_worker(void *unused) {
    int i = sh.app, t = sh_find("themes");
    if (sh.job == JOB_CHECK) {
        /* the boot clock, CLOCK_BOOTTIME, counts Standby: a check's age is real time */
        if (check() && !sh.cancel) sh.checked = now_ms_on(7);
    } else if (sh.job == JOB_INSTALL) {
        int r = i < TH_ROW ? listed(i) : th_listed(i);
        sh.result = r ? r : install(i);
    } else if (sh.job == JOB_LANG) {
        sh.result = languages();
    } else {
        int theme = i >= TH_ROW, lang = 0;
        if ((!theme && !addon_quit(apps[i].dir)) || !card_mounted())
            sh.result = SH_CARD;
        else if (theme)
            sh.result = th_move(i, 0);
        else {
            lang = language_pack(apps[i].dir);
            if (is(i, "rockbox") && t >= 0) sh.result = shelf_remove(t);
            if (!sh.result) sh.result = shelf_remove(i);
        }
        system("sync");
        if (!sh.result && !card_mounted()) sh.result = SH_CARD;
        if (!sh.result && theme) sh.note = theme_removing(sh_id(i));
        if (!sh.result && lang) language_removed();
    }
    sh.running = 0;
    return 0;
}

/* sh_tagged's state, else ST_UPDATE for a manual install; a theme's, th_state_in's on the card. */
static int sh_state(int i) {
    char path[96];
    if (i >= TH_ROW) return th_state_in(card_theme_dir(sh_id(i)), i);
    int s = sh_tagged(&apps[i]);
    if (s >= 0) return s;
    if (*apps[i].bin) {
        char dir[APP_DIR_SIZE];
        installed_dir(i, dir);
        snprintf(path, sizeof path, "%s/%s", dir, inside(i, apps[i].bin));
        if (file_mode(path) == 0100000) return ST_UPDATE;
    }
    return ST_INSTALL;
}

/* Whether row i has a row: a theme always, Rockbox Themes only with Rockbox on the card, a dropped
 * app only while installed. */
static int sh_shown(int i) {
    return i >= TH_ROW || ((!is(i, "themes") || rockbox_available()) &&
                           (!apps[i].dropped || sh_tagged(&apps[i]) >= 0));
}

/* Whether row i offers Update. The tabs' counts and a check's toast count these, a manual
 * install's too (no tag, so its version is unknown), so the numbers are the rows'. */
static int sh_updatable(int i) { return sh_shown(i) && sh_state(i) == ST_UPDATE; }

/* Row i's place in sh.wait, else -1. */
static int sh_waits(int i) {
    for (int k = 0; k < sh.waiting; ++k)
        if (sh.wait[k] == i) return k;
    return -1;
}

/* The running job's stage, a download's percent into s (96 bytes). */
static const char *sh_stage(char *s) {
    static const char *const stages[] = { N_("Checking…"), N_("Downloading"), N_("Unpacking…"),
                                          N_("Installing…"), N_("Removing…") };
    if (sh.cancel) return tr("Cancelling…");
    if (sh.stage == 1 && sh.percent) return snprintf(s, 96, tr("Downloading %d%%"), sh.percent), s;
    return tr(stages[sh.stage]);
}

/* Update All's run (sh.batch): which of its apps is updating, counted from 1, of *of, those
 * updated or failed, the one updating and those still waiting; one cancelled or taken off the
 * queue (sh_next's skipped) counts in neither. -1 while another app's job runs before its next, 0
 * with none of them updating or waiting. */
static int sh_updating(int *of) {
    int done = 0, left = 0,
        now = sh.job == JOB_INSTALL && (unsigned)sh.app < SH_MAX && sh.batch[sh.app];
    for (int k = 0; k < sh.waiting; ++k)
        left += (unsigned)sh.wait[k] < SH_MAX && sh.batch[sh.wait[k]];
    for (int i = 0; i < SH_MAX; ++i)
        done += sh.batch[i] == ALL_UPDATED || sh.batch[i] == ALL_FAILED;
    *of = done + 1 + left;
    return now ? done + 1 : left ? -1 : 0;
}

static void sh_text(int r) {
    int i = sh.map[r], armed = sh.armed == r + 1, app = i != ROW_CHECK && i != ROW_ALL,
        busy = (sh.job == JOB_INSTALL || sh.job == JOB_REMOVE) && sh.app == i,
        waits = app && sh_waits(i) >= 0, of = 0, run = i == ROW_ALL ? sh_updating(&of) : 0;
    char s[96];
    const char *t = s;
    unsigned min =
        i == ROW_CHECK ? (unsigned)(now_ms_on(7) - sh.checked) / 60000 : 0; /* no __udivdi3 */
    if (i == ROW_CHECK && sh.job == JOB_CHECK)
        t = tr("Checking…");
    else if (i == ROW_CHECK && !shelf_n) /* with no list yet, the press loads it */
        t = tr("Connect to Wi-Fi to load the list");
    else if ((i == ROW_CHECK && !sh.checked) ||
             (i >= TH_ROW && !busy && !waits && !armed)) /* themes.list names no author */
        t = theme()->sep[0].n ? " " : "";
    else if (i == ROW_CHECK && !min) /* ponytail: said as the page is drawn, not each minute */
        t = tr("Checked just now");
    else if (i == ROW_CHECK)
        snprintf(s, sizeof s, min < 60 ? tr("Checked %u min ago") : tr("Checked %u h ago"),
                 min < 60 ? min : min / 60);
    else if (!app && run > 0) /* Update All's run: the one updating of N */
        snprintf(s, sizeof s, tr("Updating %d/%d"), run, of);
    else if (!app && !run)
        snprintf(s, sizeof s, sh.updates == 1 ? tr("%d update") : tr("%d updates"), sh.updates);
    else if (busy)
        t = sh_stage(s);
    else if (waits || !app) /* Update All's run: another app's job first */
        t = tr("Waiting…");
    else if (armed)
        t = i < SH_MAX && !special_id(apps[i].id) ? tr("Press again to delete app and data")
                                                  : tr("Press again to remove");
    else { /* its GitHub owner, as an app's developer: 39 bytes at most, as GitHub's names are */
        int k = (int)(strstr(apps[i].repo, "/") - apps[i].repo);
        snprintf(s, sizeof s, "%.*s", k < 39 ? k : 39, apps[i].repo);
    }
    theme_set_text(widget_get_child(sh.row[r], 1), t);
    if (app) store_state(sh.row[r], busy || armed || waits ? -1 : sh_state(i));
    /* 中文版：没有副文字的行（检查更新还没有结果、主题行没有作者）把标题在行内上下居中；
     * 有副文字时仍是原厂的两行布局（标题在上、说明在下）。应用行带图标与状态，由 store_state 排。
     */
    int blank = !t || !*t || (t[0] == ' ' && !t[1]);
    if (blank || !app) {
        const theme_t *T = theme();
        widget_move_resize(widget_get_child(sh.row[r], 0), T->page_x, blank ? 0 : T->page_cap_y,
                           375 - 2 * T->page_x, blank ? page_h(64) - T->sep[0].n : T->page_cap_h);
    }
}

static void sh_rows(void), sh_keep(void);
static void sh_refresh(void) {
    for (int r = 0; sh.page && r < sh.rows; ++r) sh_text(r);
}

/* A check's toast: how many apps' rows offer Update (sh_updatable); with none, from Check for
 * Updates (manual), why it failed or that none have. */
static void sh_told(int manual, const char *failed) {
    char s[96];
    int n = 0;
    for (int i = 0; i < shelf_n; ++i) n += sh_updatable(i);
    if (n)
        snprintf(s, sizeof s, n == 1 ? tr("%d app can be updated") : tr("%d apps can be updated"),
                 n),
            toast(s);
    else if (manual && failed)
        toast(failed);
    else if (manual)
        toast(tr("All apps are up to date"));
}

static void sh_start(int job, int i);

/* The shelf indexes into out of app i's needed apps (its q2app's needs=) that are listed and not
 * installed, each once; how many, NEEDS_MAX at most. */
static int needs_missing(int i, int *out) {
    char path[96], raw[512], ids[NEEDS_MAX][16]; /* 16: addon.c's APP_ID */
    int n = 0;
    char dir[APP_DIR_SIZE];
    installed_dir(i, dir);
    snprintf(path, sizeof path, "%s/q2app", dir);
    if (!state_read(path, raw, sizeof raw)) return 0;
    for (int k = 0, found = needs_ids(raw, ids); k < found; ++k) {
        int j = sh_find(ids[k]), seen = 0;
        for (int m = 0; m < n; ++m) seen |= out[m] == j;
        if (j >= 0 && j != i && !seen && sh_shown(j) && sh_state(j) == ST_INSTALL) out[n++] = j;
    }
    return n;
}

/* The next app waiting (sh.wait), unless a job runs: the first that still offers Install or
 * Update, its row saying so at once. One that fails to start takes the rest with it. */
static void sh_next(void) {
    while (sh.waiting > 0 && !sh.job) {
        int i = sh.wait[0];
        memmove(sh.wait, sh.wait + 1, --sh.waiting * sizeof *sh.wait);
        if (!sh_shown(i) || sh_state(i) == ST_INSTALLED) continue; /* installed by now */
        sh_start(JOB_INSTALL, i);
        if (!sh.job) {
            if ((unsigned)i < SH_MAX && sh.batch[i]) sh.batch[i] = ALL_FAILED;
            sh.waiting = 0;
        }
        sh_refresh();
    }
    if (sh.job) return;
    /* A later success can hide an earlier failure. Anything still waiting was cancelled,
     * taken out of the queue or skipped when the connection failed. Clear before the toast. */
    int done = 0, failed = 0, skipped = 0;
    for (int i = 0; i < SH_MAX; ++i) {
        done += sh.batch[i] == ALL_UPDATED;
        failed += sh.batch[i] == ALL_FAILED;
        skipped += sh.batch[i] == ALL_WAITING;
        sh.batch[i] = 0;
    }
    if ((failed || skipped) && done + failed + skipped > 1) {
        char s[96];
        snprintf(s, sizeof s, tr("%d updated, %d failed, %d skipped"), done, failed, skipped);
        toast(s);
    }
}

/* Update All: every app on either tab whose row offers Update, after those already waiting and
 * not the one installing, then the first of them unless a job runs. */
static void sh_all(void) {
    for (int i = 0; i < shelf_n && sh.waiting < SH_MAX; ++i) {
        if (!sh_updatable(i)) continue;
        sh.batch[i] = ALL_WAITING;
        if (sh_waits(i) < 0 && !(sh.job == JOB_INSTALL && sh.app == i)) sh.wait[sh.waiting++] = i;
    }
    sh_next();
}

static int sh_wait(const void *unused) {
    static const char *const said[] = {
        [SH_NET] = N_("Can't reach GitHub"),
        [SH_CARD] = N_("Can't write to the card"),
        [SH_RECOVERY] = N_("Check backup in .q2/store"),
        [SH_INCOMPLETE] = N_("Removal incomplete. Try again"),
        [SH_MISSING] = N_("No update for this build"),
        [SH_BAD] = N_("The download is not a usable app"),
        [SH_CANCELLED] = N_("Download cancelled"),
        [SH_BUSY] = N_("GitHub is busy, try later"),
    };
    char s[192];
    if (sh.running) {
        if (sh.job != JOB_CHECK) reset_poweroptions_timer(1, 1, 0); /* standby, auto power-off */
        /* The job's row, Check for Updates and Update All: the rest change with a press or the
         * job's end, and each asks the card for its state and repaints. */
        for (int r = 0; sh.page && r < sh.rows; ++r)
            if (sh.map[r] == sh.app || sh.map[r] == ROW_CHECK || sh.map[r] == ROW_ALL) sh_text(r);
        return 8; /* RET_REPEAT */
    }
    /* A press's toast ("Stopped checking for updates", "Wait for the one in progress") runs this
     * timer in its 2 s loop, inside the press: the rows built again then would free the pressed row
     * under its own click, so the end waits until the press has returned. */
    if (sh.clicks) return 8;
    pthread_join(sh.thread, 0);
    int job = sh.job, r = sh.result, i = sh.app, manual = sh.manual, lang = job == JOB_LANG;
    sh.job = 0;
    if (job == JOB_INSTALL && i < TH_ROW && r != SH_CANCELLED) {
        if ((unsigned)i >= SH_MAX)
            r = SH_BAD;
        else if (sh.batch[i])
            sh.batch[i] = r ? ALL_FAILED : ALL_UPDATED;
    }
    if (job == JOB_CHECK || (lang && !r)) {
        /* Keep the selection before replacing the lists. The indexes in sh.wait may now
         * name other apps if the check started during a toast between jobs. */
        sh_keep();
        memcpy(apps, sh.next, sizeof sh.next), shelf_n = sh.n, sh.rows = -1, sh.waiting = 0;
        if (lang)
            sh.checked = 0;
        else
            th_load();
    }
    if (lang) job = JOB_INSTALL, setup_languages(r != SH_OK);
    /* a user's install that ended well queues the apps it needs, before the toasts below that a
     * press can run inside and clear it */
    if (job == JOB_INSTALL && r == SH_OK && !lang && !sh.chained && i < TH_ROW) {
        sh.queued = needs_missing(i, sh.queue);
        snprintf(sh.needer, sizeof sh.needer, "%s", apps[i].name);
    }
    if (job == JOB_INSTALL && (r == SH_NET || r == SH_BUSY || r == SH_CANCELLED))
        sh.queued = 0; /* no Wi-Fi, GitHub busy, or stopped: not a failure toast for each app left.
                        * ponytail: the apps left are installed from their rows */
    if (job == JOB_INSTALL && (r == SH_NET || r == SH_BUSY))
        sh.waiting = 0; /* those waiting would fail the same */
    sh.chained = 0;
    /* its files replaced or gone: an update that failed or was cancelled before it stopped its app
     * leaves it running, still tracked, and a remove cut off by USB storage leaves it marked to
     * start again with the card */
    if (r == SH_OK && (job == JOB_REMOVE || job == JOB_INSTALL) && i < TH_ROW)
        addon_forget(apps[i].dir);
    sh_rows();
    if (r == SH_OK && (job == JOB_REMOVE || job == JOB_INSTALL))
        addon_apps_sync(0, 0); /* Library's Apps row or page, if on top */
    /* an app that is running needs this one, installed after it started (a chained install, or the
     * user's install or update, whose stage 3 stopped the old one): the card is read again for its
     * slot, then it starts. ponytail: an app started less than ADDON_START_MS ago has no pid file
     * yet (addon_needed), so what it needs waits for its next start; the scan can shift the rows
     * of an open Network or Streaming page. */
    if (job == JOB_INSTALL && r == SH_OK && i < TH_ROW && addon_needed(apps[i].id))
        addon_scan(), addon_wake(apps[i].id);
    if (job == JOB_CHECK && !sh.cancel && sh.page &&
        window_manager_get_top_window(window_manager()) == sh.page) /* not left or covered */
        sh_told(manual, r ? tr(said[r]) : 0);
    else if (job == JOB_INSTALL && r == SH_SPACE)
        snprintf(s, sizeof s, tr("Needs %u MB more space"), sh.need), toast(s);
    else if ((job == JOB_INSTALL || job == JOB_REMOVE) && r)
        toast(tr(said[r]));
    else if (sh.note) /* the running theme's update or remove: applied by a restart */
        toast(tr(sh.note));
    else if (job == JOB_INSTALL && is(i, "themes"))
        toast(tr("Rockbox Themes are ready in Rockbox's Theme Settings"));
    else if (job == JOB_INSTALL) { /* addon_where's place, translated there; none: no row */
        const char *where = i >= TH_ROW ? tr("Appearance") : addon_where(apps[i].id);
        if (where)
            snprintf(s, sizeof s, tr("%s is ready in %s"), sh_name(i), where);
        else
            snprintf(s, sizeof s, tr("%s is ready"), sh_name(i));
        toast(s);
    } else if (job == JOB_REMOVE)
        snprintf(s, sizeof s, tr("%s removed"), sh_name(i)), toast(s);
    /* the next needed app, one at a time and whatever the last one's result (but SH_NET,
     * SH_BUSY and SH_CANCELLED, above); not if a press during a toast started a job (which also
     * cleared the queue, sh_start) */
    while (job == JOB_INSTALL && sh.queued > 0 && !sh.job) {
        int j = sh.queue[0];
        memmove(sh.queue, sh.queue + 1, --sh.queued * sizeof *sh.queue);
        if (sh_state(j) != ST_INSTALL) continue; /* installed by now */
        snprintf(s, sizeof s, tr("Also installing %s, which %s needs"), sh_name(j), sh.needer);
        toast(s);
        if (sh.job) break;
        sh.chained = 1;
        sh_start(JOB_INSTALL, j);
        if (!sh.job) sh.chained = 0; /* none started */
    }
    sh_next(); /* then those waiting */
    return 0;
}

static void sh_start(int job, int i) {
    if (!sh.chained) sh.queued = 0; /* a job of its own, not the chain's: nothing is waiting */
    sh.job = job, sh.app = i, sh.cancel = sh.percent = sh.result = sh.manual = 0, sh.running = 1;
    sh.stage = job == JOB_REMOVE ? 4 : 0, sh.note = 0;
    if (pthread_create(&sh.thread, 0, sh_worker, 0)) {
        sh.job = sh.running = 0;
        toast(tr("Can't start the download"));
    } else {
        if (job == JOB_CHECK) icons_hide();
        timer_add(sh_wait, (void *)0, 500);
    }
}

/* Install and Update at once, or while a job runs after it (sh.wait: pressed again, it stops
 * waiting); Installed's Remove on a second press of the same row. Pressed again, the running
 * install cancels. Update All waits every update its turn (sh_all). Check for Updates checks now
 * (loading the list, with none yet), unless the last whole check is under SH_RECHECK_MS old: then
 * it says that check's count again. */
static int sh_click(void *ctx, event_t *event);

/* A press held for Smart Wi-Fi's link (need_link) by its app, ROW_CHECK for Check for Updates: made
 * again on that app's row, or dropped with the row gone (another tab, or the page closed). */
static int sh_held(void *ctx, event_t *unused) {
    for (int r = 0; r < sh.rows; ++r)
        if (sh.map[r] == (int)(long)ctx) return sh_click((void *)(long)r, 0);
    return 0;
}

static int sh_click(void *ctx, event_t *event) {
    int r = (int)(long)ctx, i = sh.map[r], armed = sh.armed == r + 1,
        app = i != ROW_CHECK && i != ROW_ALL, k = app ? sh_waits(i) : -1;
    int can_queue = sh.job != JOB_LANG; /* the pack's new list can change every index */
    ++sh.clicks; /* a count: a held press (sh_held) can run inside another's toast */
    sh.armed = 0;
    if (!sh.job) sh.queued = 0; /* a press of its own: the apps still to install are not wanted */
    if (i == ROW_CHECK && sh.job == JOB_CHECK) {
        sh.manual = 1; /* checking already, the opening check maybe: its end answers the press */
    } else if (sh.job == JOB_CHECK) { /* needs no answer: stopped, so the next press acts */
        sh.cancel = 1;
        toast(tr("Stopped checking for updates"));
    } else if (sh.job == JOB_INSTALL && sh.app == i) {
        if (sh.stage < 3) sh.cancel = 1, sh.queued = 0; /* not once moving */
    } else if (can_queue && k >= 0) {                   /* waiting no more */
        memmove(sh.wait + k, sh.wait + k + 1, (--sh.waiting - k) * sizeof *sh.wait);
    } else if (can_queue && i == ROW_ALL) {
        /* Update All: after the job running, else once Wi-Fi's link is up */
        if (sh.job || need_link(sh_held, (void *)(long)i)) sh_all();
    } else if (can_queue && sh.job && app && sh.app != i && sh_state(i) != ST_INSTALLED &&
               sh.waiting < SH_MAX) {
        sh.wait[sh.waiting++] = i; /* its turn when the jobs before it end */
    } else if (sh.job) {
        toast(tr("Wait for the one in progress"));
    } else if (app && sh_state(i) == ST_INSTALLED) {
        if (!armed)
            sh.armed = r + 1;
        else
            sh_start(JOB_REMOVE, i);
    } else if (!need_link(sh_held, (void *)(long)i)) {
        /* held for Smart Wi-Fi's link (a press while it waits takes its place), or none */
    } else if (i == ROW_CHECK && sh.checked && now_ms_on(7) - sh.checked < SH_RECHECK_MS)
        sh_told(1, 0);
    else if (i == ROW_CHECK)
        sh_start(JOB_CHECK, 0), sh.manual = 1;
    else if (is(i, "themes") && !rockbox_available())
        toast(tr("Install Rockbox first"));
    else
        sh_start(JOB_INSTALL, i);
    /* A retry replaces the previous result, whether queued or started during a failure toast. */
    if ((unsigned)i < SH_MAX && sh.batch[i] &&
        ((sh.job == JOB_INSTALL && sh.app == i) || sh_waits(i) >= 0))
        sh.batch[i] = ALL_WAITING;
    sh_refresh();
    --sh.clicks;
    return 0;
}

static int sh_closed(void *ctx, event_t *event) {
    sh.page = sh.view = sh.strip = store_tabs(0, 0, 0, 0, 0), sh.rows = sh.armed = 0;
    return 0;
}

static const char *const sh_tabs[3] = { N_("Apps"), N_("Games"), N_("Themes") };

/* Map entry i's id, which a new list keeps: its app's or theme's, "\1" for Check for Updates and
 * "\2" for Update All. */
static const char *sh_key(int i) { return i == ROW_CHECK ? "\1" : i == ROW_ALL ? "\2" : sh_id(i); }

/* The selected row (sh.kept), for sh_rows to select again once the rows are built: their app or
 * theme by id, else where it was. None on a new tab (shelf_tab drops sh.view), so it starts at the
 * top. */
static void sh_keep(void) {
    int r = sh.view ? widget_get_prop_int(sh.view, "_ringnav_index", -1) : -1;
    if (r < 0 || r >= sh.rows) r = -1;
    snprintf(sh.kept, sizeof sh.kept, "%s", r < 0 ? "" : sh_key(sh.map[r]));
    sh.kept_at = r;
}

/* The rows: Check for Updates, Update All on Apps and Games while an app on either offers Update,
 * then the open tab's apps (sh_shown) or themes by name; built again when a job's end
 * or the tab changes which. The tabs' badges and Update All's count are counted here too: only a
 * job's end changes them. */
static void sh_rows(void) {
    int map[SH_MAX + 2] = { ROW_CHECK }, n = 1, updates[3] = { 0, 0, 0 };
    if (sh.rows >= 0) sh_keep(); /* not built again for a new list, whose check kept it (sh_wait) */
    for (int i = 0; i < shelf_n; ++i) updates[(int)apps[i].game] += sh_updatable(i);
    for (int i = TH_ROW; i < TH_ROW + shelf_tn; ++i) updates[2] += sh_updatable(i);
    if ((sh.updates = updates[0] + updates[1]) && sh.tab != 2) map[n++] = ROW_ALL; /* not themes' */
    int first = n;
    for (int i = 0; i < shelf_n; ++i)
        if (sh_shown(i) && apps[i].game == sh.tab) map[n++] = i;
    for (int i = TH_ROW; sh.tab == 2 && i < TH_ROW + shelf_tn; ++i) map[n++] = i;
    for (int r = first; r < n; ++r) /* by name, as Library's Apps and Games are: an insertion */
        for (int k = r, i = map[r]; k > first && strcasecmp(sh_name(map[k - 1]), sh_name(i)) > 0;
             --k)
            map[k] = map[k - 1], map[k - 1] = i;
    if (sh.page && (n != sh.rows || memcmp(map, sh.map, sizeof map))) {
        int keep = sh.kept_at;
        for (int r = 0; *sh.kept && r < n; ++r)
            if (!strcmp(sh_key(map[r]), sh.kept)) keep = r;
        /* First open (0) or a new list (-1). A check can replace the sheet until it ends. */
        if (sh.rows <= 0 && sh.job != JOB_CHECK) icons_load();
        memcpy(sh.map, map, sizeof map);
        sh.rows = sh.armed = 0; /* a removal confirmation belongs to the old row */
        widget_t *view = sh.view = page_list(sh.page, sh.page, 0, tr("App Store"), n, 64);
        sh.strip = store_tabs(sh.page, view, sh_tabs, 3, shelf_tab);
        for (int r = 0; r < n; ++r) {
            int i = map[r];
            /* sh_text writes the detail: a blank one, or a theme would centre the name over it */
            sh.row[r] = page_row_detail(view, r,
                                        i == ROW_CHECK ? tr("Check for Updates")
                                        : i == ROW_ALL ? tr("Update All")
                                                       : sh_name(i),
                                        theme()->sep[0].n ? " " : "", sh_click);
            if (i < SH_MAX && sh.icons[i]) widget_set_prop_int(sh.row[r], "_icon", sh.icons[i] - 1);
        }
        sh.rows = n;
        if (keep > 0) ringnav_select(view, keep < n ? keep : n - 1, n);
    }
    *sh.kept = 0, sh.kept_at = -1;
    store_tabs_set(sh.strip, sh.tab, updates);
    sh_refresh();
}

/* The open tab, 0 Apps, 1 Games or 2 Themes: the strip's tap, or Previous and Next (store_tabs_key
 * in app_store.c). */
void shelf_tab(int tab) {
    if (!sh.page || tab == sh.tab) return;
    sh.tab = tab, sh.armed = 0, sh.view = 0;
    sh_rows();
}

static void load_apps(void) {
    if (shelf_n) return;
    unsigned n = 0;
    int own;
    char *list = read_all(cache_path(SH_LIST, SD_POD "/sources.list"), 1u << 16, &n);
    shelf_n = custom_sources(list, apps, &own);
    free(list);
}

/* Setup's More Languages… (setup.c): with start, the language pack installed (languages) unless a
 * job is running; the job's stage while it runs (into s, 96 bytes), else 0. */
const char *shelf_languages(int start, char *s) {
    if (start && sh.job)
        toast(tr("Wait for the one in progress"));
    else if (start) {
        load_apps(); /* Setup may be first to need the previous list's installed apps */
        sh_start(JOB_LANG, -1);
    }
    return sh.job == JOB_LANG ? sh_stage(s) : 0;
}

/* A restart the user asks for (settings.c restart_confirm, language.c language_pick): 1, the user
 * told to wait, while a job other than a check runs, as the restart would cancel it (shelf_settle);
 * Setup's language pack too, before its list names its app. A check is only stopped. */
int shelf_hold_restart(void) {
    if (sh.job && sh.job != JOB_CHECK) return toast(tr("Wait until the App Store finishes")), 1;
    return 0;
}

#define SH_SETTLE_MS 30000 /* shelf_settle's wait at most, under the watchdog's WDT_MS */

/* A clean end (system.c ringnav_clean_end: power-off, any restart, a firmware update, a takeover):
 * the job cancelled and its worker waited for, so the end never lands while an install moves files
 * into place or writes its list and tag, or a remove deletes. Cancel ends a download at once, else
 * the step it is in, and never lands once moving starts: the job stops before placing or finishes.
 * Polled, not joined: the join is the UI thread's (sh_wait), which this may be. ponytail:
 * SH_SETTLE_MS a call, so a stalled job doesn't hold the end; one still placing then is cut. The
 * apps waiting go with it: each would start in its turn with the card gone, or behind the update's
 * dialog. */
void shelf_settle(void) {
    sh.cancel = 1, sh.waiting = sh.queued = 0;
    for (int k = 0; sh.running && k < SH_SETTLE_MS / 100; ++k) usleep(100000);
}

/* The opening check, held for Smart Wi-Fi's link (smart_hold). */
static int sh_check(void *ctx, event_t *event) {
    if (!sh.job && get_wifisignal() > 0) sh_start(JOB_CHECK, 0), sh_refresh();
    return 0;
}

/* Library's App Store row. The card's last list, until a check fetches the list again: with Wi-Fi
 * when the last whole check is over SH_STALE_MS old (or none), a request per tagged app; while
 * Smart Wi-Fi brings the radio back, once its link is up. */
int shelf_open(void *ctx, event_t *event) {
    card_prepare();
    if (sh.page || !(sh.page = page_open("apps_page", sh_closed, page_keyup))) return 0;
    if (sh.job != JOB_CHECK && sh.job != JOB_LANG) load_apps();
    if (!shelf_tn) th_load(); /* so no theme's job runs */
    int stale = !sh.job && (!sh.checked || now_ms_on(7) - sh.checked > SH_STALE_MS);
    int online = stale && get_wifisignal() > 0;
    if (online) sh_start(JOB_CHECK, 0); /* skip loading the old sheet just to hide it */
    sh_rows();
    if (stale && !online)
        /* once Smart Wi-Fi's link is up; a row pressed while it waits takes its place and acts
         * on the list shown (an install fetches the list first), and the next open checks */
        smart_hold(sh_check, 0, "apps_page");
    return 0;
}

/* Smart Wi-Fi (smart_wifi.c smart_needed): Network Update's download or an Apps job keeps the radio
 * on. */
int netupdate_busy(void) { return nu.state == NU_RUNNING || sh.job; }
#endif
