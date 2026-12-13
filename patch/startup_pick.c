/* Display → Appearance → Startup Screen's picker (settings.c ringnav_display, as Shortcut's):
 * Default, then the card's GIFs in bootanimations by file name, the one in use ticked. A GIF past
 * the limits (startup_fits) is refused with a toast as it is picked; one within them is copied as
 * it is (busybox cp) into the slot BOOT_GIF does not name, as SP_GIF, and S90play plays it at its
 * own rate, turned a quarter clockwise as the splash is stored (build.py BOOT_PLAY_GIF). A UI timer
 * watches the child (startup_poll): once the copy is whole a second child, busybox sync, puts it on
 * flash; then BOOT_GIF names the slot and the GIF (blob_io: a .tmp, fsync, rename) and the other
 * slot goes. Default removes BOOT_GIF, then both slots. A slot saved before this holds JPEG frames
 * (001.jpg on), which S90play still plays and slot_clear removes.
 * ponytail: the card file is read twice, by the check and by cp, so a file changed between them
 * is copied unchecked, killed past SP_GIF_MAX; the boot's ffmpeg plays whatever it holds, cropped
 * to the screen and cut at the boot's bound. */
#include "navigation.h"

#define SP_DIR "/mnt/mmc/bootanimations"
#define SP_ROWS 32
#define SP_NAME 96
#define SP_GIF_MAX (512u << 10)
#define SP_W 375
#define SP_H 320
#define SP_CS BOOT_GIF_CS /* 3 s in all, in a GIF's hundredths */
/* Each frame shown 1/30 s or more: 3.33 hundredths, so a 30 fps GIF's 3s and 4s pass */
#define SP_MIN_CS 3
#define SP_GIF BOOT_GIF_FILE /* the slot's copy, which BOOT_PLAY_GIF plays */
/* the JPEG frames a slot held before (001.jpg to 046.jpg), removed with it */
#define SP_FRAMES 46
/* /mnt/data's room (17.7 MB in all) for a copied GIF beside an old slot's frames: theme_pick.c's 2
 */
#define SP_ROOM_MB 5
/* cp's time, killed past it; sync's is FF_WAIT_MS */
#define SP_WAIT_MS 30000
#define SP_POLL_MS 100

enum { SP_IDLE, SP_CONVERT, SP_SYNC };
static struct {
    char names[SP_ROWS][SP_NAME]; /* the rows' GIFs, a row's ctx its place (-1 Default) */
    char name[SP_NAME];           /* the job's GIF, for BOOT_GIF */
    unsigned timer, at;           /* the job's poll; when its child started, or was killed */
    int step, pid, killed, big;   /* big: the copy passed SP_GIF_MAX, said as its own failure */
    char slot;                    /* the job's slot, 'a' or 'b' */
} sp __attribute__((section(".scratch")));

/* The GIF's sub-blocks from *i, which ends past their terminator: 0 when they run off its end. */
static int sub_blocks(const unsigned char *b, unsigned n, unsigned *i) {
    while (*i < n) {
        unsigned k = b[(*i)++];
        if (!k) return 1;
        if (k > n - *i) return 0;
        *i += k;
    }
    return 0;
}

/* A GIF the picker takes: whole to its trailer, a 375x320 screen, every frame in it, each shown
 * SP_MIN_CS or more and SP_CS in all. A delay under 2 hundredths reads as 10, and a frame without
 * a graphic control of its own is 10, as ffmpeg's GIF reader resets the delay after each frame. */
static int startup_fits(const unsigned char *b, unsigned n) {
    if (n < 13 || (memcmp(b, "GIF87a", 6) && memcmp(b, "GIF89a", 6)) ||
        (b[6] | b[7] << 8) != SP_W || (b[8] | b[9] << 8) != SP_H)
        return 0;
    unsigned i = 13, frames = 0, total = 0, delay = 10;
    if (b[10] & 0x80) i += 3u << ((b[10] & 7) + 1); /* the global colour table */
    while (i < n) {
        unsigned c = b[i++];
        if (c == 0x3b) return frames > 0;
        if (c == 0x21) { /* an extension: a graphic control's delay, the others passed */
            if (i >= n) return 0;
            if (b[i] == 0xf9 && n - i >= 6 && b[i + 1] == 4) delay = b[i + 3] | b[i + 4] << 8;
            ++i;
            if (!sub_blocks(b, n, &i)) return 0;
            continue;
        }
        if (c != 0x2c || n - i < 10) return 0;
        unsigned x = b[i] | b[i + 1] << 8, y = b[i + 2] | b[i + 3] << 8,
                 w = b[i + 4] | b[i + 5] << 8, h = b[i + 6] | b[i + 7] << 8, flags = b[i + 8];
        if (!w || !h || x + w > SP_W || y + h > SP_H) return 0;
        i += 9;
        if (flags & 0x80) i += 3u << ((flags & 7) + 1); /* a local colour table */
        if (i >= n) return 0;
        ++i; /* the LZW code size */
        if (!sub_blocks(b, n, &i)) return 0;
        unsigned shown = delay < 2 ? 10 : delay;
        delay = 10;
        if (shown < SP_MIN_CS || (total += shown) > SP_CS) return 0;
        ++frames;
    }
    return 0;
}

/* Slot s's folder, with frame > 0 an old JPEG frame of it, with frame < 0 its GIF. */
static void slot_path(char *out, unsigned size, char s, int frame) {
    if (frame > 0)
        tk_snprintf(out, size, BOOT_GIF "-%c/%03d.jpg", s, frame);
    else if (frame < 0)
        tk_snprintf(out, size, BOOT_GIF "-%c/" SP_GIF, s);
    else
        tk_snprintf(out, size, BOOT_GIF "-%c", s);
}
static void slot_clear(char s) {
    char path[48];
    for (int k = -1; k <= SP_FRAMES; ++k)
        if (k) slot_path(path, sizeof path, s, k), unlink(path);
}
/* Slot s's GIF: 1 when it is there, 0 when it isn't (or is empty), -1 past SP_GIF_MAX. */
static int slot_gif(char s) {
    char path[48];
    slot_path(path, sizeof path, s, -1);
    long size = file_size(path);
    return size > (long)SP_GIF_MAX ? -1 : size > 0;
}

/* The slot BOOT_GIF names, 0 for none; its GIF's name into name (SP_NAME), when given. */
static char mark_slot(char *name) {
    unsigned n = 0;
    char *b = read_all(BOOT_GIF, SP_NAME + 1, &n), s = 0;
    if (b && n >= 2 && (b[0] == 'a' || b[0] == 'b') && b[1] == '\n') s = b[0];
    if (name) tk_snprintf(name, SP_NAME, "%s", s ? b + 2 : "");
    free(b);
    return s;
}

/* USB mode (navigation.c ringnav_usbmode, where the card's other jobs end): the job ends before
 * the card goes, its child killed and waited for, up to FF_GRACE_MS, its slot cleared, no toast. */
void startup_card_away(void) {
    if (sp.step == SP_IDLE) return;
    int pid = sp.pid, status;
    chapter_kill(pid, 9);
    stop_timer(&sp.timer);
    sp.step = SP_IDLE, sp.pid = 0;
    /* as bt_handover.c's grace: a kill is not death. ponytail: uninterruptible I/O can outlast
     * FF_GRACE_MS, as in ff_reap; the child is then left, a zombie once its I/O ends */
    for (unsigned n = 0; n < FF_GRACE_MS / 20; ++n) {
        int got = waitpid(pid, &status, 1); /* WNOHANG */
        if (got == pid || (got < 0 && *__errno_location() != 4))
            break; /* reaped, or none to reap */
        sleep_ms(20);
    }
    slot_clear(sp.slot);
}

static int startup_end(int ok) {
    static const char *const said[] = { N_("Could not save startup animation"),
                                        N_("Startup animation saved"),
                                        N_("Startup animation is too large") };
    char s = sp.slot;
    sp.step = SP_IDLE, sp.pid = 0, sp.timer = 0; /* first: the toast's loop polls again */
    slot_clear(ok ? (s == 'a' ? 'b' : 'a') : s);
    /* The toast, under durations_poll's conditions: AWTK's nested loops quit newest first, so a
     * toast over a closing dialog would take its quit. A skipped toast is not queued. */
    if (!navigator_window_is_exist("updatemusic_dialog") &&
        !navigator_window_is_exist("usbmode_page") && usable() && !g_poweroff_state && !st.toasts &&
        !pointer_down())
        toast(tr(said[ok ? 1 : sp.big ? 2 : 0]));
    return 0;
}

/* The job's child, every SP_POLL_MS: cp, then sync, then BOOT_GIF. A child past its time is
 * killed; one not dead FF_GRACE_MS after is given up unreaped, as ff_reap gives one up. */
static int startup_poll(const void *unused) {
    if (sp.step == SP_IDLE) return 0;                  /* again inside the toast's loop */
    int status = 0, got = waitpid(sp.pid, &status, 1); /* WNOHANG */
    unsigned ran = time_now_ms() - sp.at;
    if (!got || (got < 0 && *__errno_location() == 4)) { /* running, or EINTR */
        if (sp.killed && ran >= FF_GRACE_MS) return startup_end(0);
        /* a copy past SP_GIF_MAX (a card file that grew after the check) is killed at once */
        if (!sp.killed && sp.step == SP_CONVERT && slot_gif(sp.slot) < 0) sp.big = 1;
        if (!sp.killed && (sp.big || ran >= (sp.step == SP_CONVERT ? SP_WAIT_MS : FF_WAIT_MS)))
            chapter_kill(sp.pid, 9), sp.killed = 1, sp.at = time_now_ms();
        return 8; /* RET_REPEAT */
    }
    int ok = got == sp.pid && !status && !sp.killed;
    if (ok && sp.step == SP_CONVERT) {
        int kept = slot_gif(sp.slot), pid = kept > 0 ? fork() : -1;
        sp.big = kept < 0;
        if (!pid) {
            execl("/bin/sync", "sync", (char *)0);
            child_exit(127);
        }
        if (pid > 0) return sp.step = SP_SYNC, sp.pid = pid, sp.at = time_now_ms(), 8;
        ok = 0;
    }
    char mark[2 + SP_NAME];
    int n = tk_snprintf(mark, sizeof mark, "%c\n%s", sp.slot, sp.name);
    return startup_end(ok && blob_io(BOOT_GIF, BOOT_GIF ".tmp", mark, (unsigned)n, 1));
}

static int startup_convert(const char *name) {
    char path[sizeof SP_DIR + SP_NAME], dir[48], out[64];
    unsigned n = 0;
    tk_snprintf(path, sizeof path, SP_DIR "/%s", name);
    unsigned char *b = read_all(path, SP_GIF_MAX, &n);
    int fits = b && startup_fits(b, n);
    free(b);
    if (!fits) return toast(tr("Startup GIF must be 375x320, up to 512 KB, 3 s and 30 fps")), 0;
    sp.slot = mark_slot(0) == 'a' ? 'b' : 'a';
    slot_clear(sp.slot); /* a cut job's, before the room is counted */
    if (!card_room("/mnt/data", SP_ROOM_MB, 0))
        return toast(tr("Not enough room for the startup animation")), 0;
    slot_path(dir, sizeof dir, sp.slot, 0);
    mkdir(dir, 0755);
    tk_snprintf(out, sizeof out, "%s/%s", dir, SP_GIF);
    char *const args[] = { "/bin/cp", path, out, 0 };
    int pid = fork();
    if (!pid) {
        child_oom_first();
        chapter_execv(args[0], args);
        child_exit(127);
    }
    if (pid < 0) return toast(tr("Could not save startup animation")), 0;
    sp.step = SP_CONVERT, sp.pid = pid, sp.killed = sp.big = 0, sp.at = time_now_ms();
    tk_snprintf(sp.name, sizeof sp.name, "%s", name);
    rearm(&sp.timer, startup_poll, SP_POLL_MS);
    if (!sp.timer) { /* as coverflow_land.c ends its job: no poll, so none to end this one */
        startup_card_away();
        return toast(tr("Could not save startup animation")), 0;
    }
    return 1;
}

/* A row's press: Default, or a GIF to convert; either goes back as Shortcut's does. */
static int startup_pick(void *ctx, event_t *event) {
    int k = (int)(long)ctx;
    if (sp.step) return toast(tr("Preparing startup animation")), 0;
    /* Default: BOOT_GIF first, as a save names its slot last; the frames only once it's gone */
    if (k < 0) {
        if (unlink(BOOT_GIF) && *__errno_location() != 2) /* ENOENT: none was set */
            return toast(tr("Could not save startup animation")), 0;
        slot_clear('a'), slot_clear('b');
    } else if (!startup_convert(sp.names[k]))
        return 0;
    navigator_back();
    return 0;
}

static int by_name(const void *a, const void *b) { return strcasecmp(a, b); }

/* A file the picker lists: a .gif, not hidden, a name BOOT_GIF's line can keep. */
static int listed(const char *name) {
    const char *dot = strrchr(name, '.');
    return name[0] != '.' && dot && !strcasecmp(dot, ".gif") && !strrchr(name, '\n') &&
           strlen(name) < SP_NAME;
}

/* Appearance's Startup Screen row shows while there is a pick: a GIF in the card's folder, or one
 * in use, which Default takes away. */
int startup_offered(void) {
    if (mark_slot(0)) return 1;
    int found = 0;
    void *d = opendir(SP_DIR);
    for (struct dirent *e; d && !found && (e = readdir(d));) found = listed(e->d_name);
    if (d) closedir(d);
    return found;
}

void startup_rows(widget_t *view) {
    char in_use[SP_NAME], mark = mark_slot(in_use);
    int on = mark != 0, k = 0;
    /* an orphaned cp's GIF (demo ended mid-job) sits in the slot nobody names. ponytail: an
     * orphan still running refills it until the next page open */
    if (sp.step == SP_IDLE) {
        if (mark != 'a') slot_clear('a');
        if (mark != 'b') slot_clear('b');
    }
    void *d = opendir(SP_DIR);
    for (struct dirent *e; d && k < SP_ROWS && (e = readdir(d));) {
        if (!listed(e->d_name)) continue;
        tk_snprintf(sp.names[k++], SP_NAME, "%s", e->d_name);
    }
    if (d) closedir(d);
    qsort(sp.names, (unsigned)k, SP_NAME, by_name);
    pick_row(view, !on, tr("Default"), startup_pick, -1);
    for (int i = 0; i < k; ++i)
        pick_row(view, on && !strcmp(sp.names[i], in_use), sp.names[i], startup_pick, i);
}
