/* Startup Screen. One picker for pictures and MP4 clips in bootanimations. S11logo shows
 * the saved JPEG (a picture or a clip's first frame), then S90play runs q2startup for a clip.
 * Publish the inactive slot only when the whole selection is ready. */
#include "navigation.h"
#include "card_paths.h"
#include "card_sync.h"

#define SP_DIR "/mnt/mmc/bootanimations"
#define SP_ROWS 32
#define SP_NAME 96
#define SP_CLIP_MAX (1u << 20)
#define SP_IMAGE_MAX (5u << 19) /* 2.5 MB */
#define SP_W 376 /* 4:2:0 needs an even width. Drop the last column to fit the panel. */
#define SP_H 320
#define SP_FPS 25
#define SP_ROOM_MB 5 /* /mnt/data also holds the library, playlists and settings */
#define SP_WAIT_MS 30000
#define SP_POLL_MS 100

static struct {
    char names[SP_ROWS][SP_NAME]; /* the rows' files, a row's ctx its place (-1 Default) */
    char name[SP_NAME];           /* the job's file, for BOOT_PICK */
    unsigned timer, at;           /* the job's poll; when its child started, or was killed */
    int pid, killed;              /* pid is zero between picks */
    char slot;                    /* the job's slot, 'a' or 'b' */
} sp __attribute__((section(".scratch")));

static unsigned be32(const unsigned char *b) {
    return (unsigned)b[0] << 24 | (unsigned)b[1] << 16 | (unsigned)b[2] << 8 | b[3];
}

/* Follow four-byte box names (e.g. "mdiamdhd") within [b, *end). Return the payload and set
 * *end to its limit. A missing box or one extending past its parent fails the lookup. */
static const unsigned char *box(const unsigned char *b, const unsigned char **end,
                                const char *path) {
    for (; *path; path += 4) {
        for (;;) {
            unsigned left = (unsigned)(*end - b), head = 8;
            if (left < 8) return 0;
            unsigned size = be32(b);
            if (size == 1) { /* 64 bits */
                if (left < 16 || be32(b + 8)) return 0;
                size = be32(b + 12), head = 16;
            } else if (!size) /* to the end */
                size = left;
            if (size < head || size > left) return 0;
            if (!memcmp(b + 4, path, 4)) {
                *end = b + size;
                b += head;
                break;
            }
            b += size;
        }
    }
    return b;
}

/* Both the movie (mvhd) and media (mdhd) put their timescale after two timestamps. */
static unsigned timescale(const unsigned char *b, const unsigned char *end, const char *path) {
    b = box(b, &end, path);
    if (!b || end - b < 16 || b[0] > 1 || (b[0] && end - b < 24)) return 0;
    return be32(b + (b[0] ? 20 : 12));
}

static const char bad_clip[] = N_("Choose a complete H.264 MP4"),
                  too_long[] = N_("This video is over 5 seconds");

static const char *track_error(const unsigned char *t, const unsigned char *end,
                               unsigned movie_scale) {
    /* Edits can replay the same samples. Count their duration in movie time, including gaps. */
    const unsigned char *e = end, *b = box(t, &e, "edtselst");
    if (b) {
        if (e - b < 8 || b[0] > 1) return bad_clip;
        unsigned edits = be32(b + 4), stride = b[0] ? 20 : 12;
        if (edits > (unsigned)(e - b - 8) / stride) return bad_clip;
        unsigned long long left = (unsigned long long)movie_scale * BOOT_CLIP_S;
        for (b += 8; edits--; b += stride) {
            unsigned long long duration = be32(b);
            if (stride == 20) duration = duration << 32 | be32(b + 4);
            if (!duration || duration > left) return too_long;
            left -= duration;
        }
    }

    unsigned scale = timescale(t, end, "mdiamdhd");
    t = box(t, &end, "mdiaminfstbl");
    if (!scale || !t) return bad_clip;
    e = end, b = box(t, &e, "stsd");
    if (!b || e - b < 8 || be32(b + 4) != 1) return bad_clip;
    b = box(b + 8, &e, "avc1");
    if (!b || e - b < 78) return N_("Use H.264 video");
    if ((b[24] << 8 | b[25]) != SP_W || (b[26] << 8 | b[27]) != SP_H)
        return N_("Use a 376x320 video");
    b = box(b + 78, &e, "avcC");
    if (!b || e - b < 2 || (b[1] != 66 && b[1] != 77 && b[1] != 100)) /* Baseline, Main, High */
        return N_("Use 8-bit H.264 video");
    /* Check every run of samples. A slow ending mustn't hide a burst above SP_FPS. */
    e = end, b = box(t, &e, "stts");
    if (!b || e - b < 8) return bad_clip;
    unsigned n = be32(b + 4);
    if (!n || n > (unsigned)(e - b - 8) / 8) return bad_clip;
    unsigned long long units = 0;
    for (b += 8; n--; b += 8) {
        unsigned k = be32(b), delta = be32(b + 4);
        if (!k || !delta) return bad_clip;
        if ((unsigned long long)delta * SP_FPS < scale) return N_("This video is over 25 fps");
        if (k > SP_FPS * BOOT_CLIP_S) return too_long;
        units += (unsigned long long)k * delta;
        if (units > (unsigned long long)scale * BOOT_CLIP_S) return too_long;
    }
    return 0;
}

/* Require one video track and no audio. Reject fragments because stts omits their samples.
 * ponytail: the picker trusts the header. The boot timeout bounds FFmpeg on damaged frames. */
static const char *clip_error(const unsigned char *b, unsigned n) {
    const unsigned char *end = b + n, *e = end;
    const unsigned char *data = box(b, &e, "mdat");
    if (!data || data == e) return bad_clip;
    const unsigned char *t = box(b, &end, "moov");
    if (!t) return bad_clip;
    unsigned scale = timescale(t, end, "mvhd");
    e = end;
    if (!scale || box(t, &e, "mvex")) return bad_clip;
    int video = 0;
    while (t < end) {
        e = end;
        const unsigned char *track = box(t, &e, "trak");
        if (!track) break;
        t = e;
        const unsigned char *h = box(track, &e, "mdiahdlr");
        if (!h || e - h < 12) return bad_clip;
        if (!memcmp(h + 8, "soun", 4)) return N_("Remove the audio track");
        if (memcmp(h + 8, "vide", 4)) continue;
        if (video) return bad_clip;
        const char *err = track_error(track, t, scale);
        if (err) return err;
        video = 1;
    }
    return video ? 0 : bad_clip;
}

static int discard(const char *path) {
    return !unlink(path) || *__errno_location() == 2; /* ENOENT */
}

static int slot_clear(char s) {
    char path[48];
    tk_snprintf(path, sizeof path, BOOT_PICK "-%c.mp4", s);
    int ok = discard(path);
    tk_snprintf(path, sizeof path, BOOT_PICK "-%c.jpg", s);
    return discard(path) && ok;
}

/* Return the selected slot, 0 for none or '?' when a read error could hide a selection. */
static char mark_slot(char *name) {
    unsigned n = 0;
    char *b = read_all(BOOT_PICK, SP_NAME + 1, &n), s = 0;
    if (b && n >= 2 && (b[0] == 'a' || b[0] == 'b') && b[1] == '\n') s = b[0];
    if (name) tk_snprintf(name, SP_NAME, "%s", s ? b + 2 : "");
    if (!b) return card_absent(BOOT_PICK) ? 0 : '?';
    free(b);
    return s;
}

/* USB mode (navigation.c ringnav_usbmode, where the card's other jobs end): the job ends before
 * the card goes, its child killed and waited for, up to FF_GRACE_MS, its slot cleared, no toast. */
void startup_card_away(void) {
    if (!sp.pid) return;
    int pid = sp.pid, status;
    chapter_kill(pid, 9);
    stop_timer(&sp.timer);
    sp.pid = 0;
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
    char s = sp.slot;
    sp.pid = 0, sp.timer = 0; /* first: the toast's loop polls again */
    slot_clear(ok ? (s == 'a' ? 'b' : 'a') : s);
    /* The toast, under durations_poll's conditions: AWTK's nested loops quit newest first, so a
     * toast over a closing dialog would take its quit. A skipped toast is not queued. */
    if (!navigator_window_is_exist("updatemusic_dialog") &&
        !navigator_window_is_exist("usbmode_page") && usable() && !g_poweroff_state && !st.toasts &&
        !pointer_down())
        toast(ok ? tr("Startup screen saved") : tr("Could not save startup screen"));
    return 0;
}

/* FFmpeg can exit successfully with no picture. Check for a complete, displayable JPEG. */
static int picture_ready(char slot) {
    char path[48];
    tk_snprintf(path, sizeof path, BOOT_PICK "-%c.jpg", slot);
    unsigned n;
    unsigned char *b = read_all(path, 512 << 10, &n);
    int ok = b && n >= 2 && b[n - 2] == 0xff && b[n - 1] == 0xd9 &&
             jpeg_size(b, n) == (320u << 16 | 375) && sync_file(path);
    free(b);
    return ok;
}

/* Only a successful write, fsync and close may replace the active slot. */
static int startup_poll(const void *unused) {
    if (!sp.pid) return 0;
    int status = 0, got = waitpid(sp.pid, &status, 1); /* WNOHANG */
    unsigned ran = time_now_ms() - sp.at;
    if (!got || (got < 0 && *__errno_location() == 4)) { /* running, or EINTR */
        if (sp.killed && ran >= FF_GRACE_MS) return startup_end(0);
        if (!sp.killed && ran >= SP_WAIT_MS)
            chapter_kill(sp.pid, 9), sp.killed = 1, sp.at = time_now_ms();
        return 8; /* RET_REPEAT */
    }
    if (got != sp.pid || status || sp.killed || !picture_ready(sp.slot)) return startup_end(0);
    char mark[2 + SP_NAME];
    int n = tk_snprintf(mark, sizeof mark, "%c\n%s", sp.slot, sp.name);
    return startup_end(blob_io(BOOT_PICK, BOOT_PICK ".tmp", mark, (unsigned)n, 1));
}

/* One child writes the checked MP4, then makes its first frame, or fits a still to the
 * screen. Do this here so boot never has to wait for a second decoder or a first-frame cache. */
static int startup_save(const char *name, const char *path, const unsigned char *data, unsigned n) {
    char used = mark_slot(0);
    sp.slot = used == 'a' ? 'b' : 'a';
    if (used == '?' || !slot_clear(sp.slot)) return toast(tr("Could not save startup screen")), 0;
    if (!card_room("/mnt/data", SP_ROOM_MB, 0))
        return toast(tr("Not enough room for the startup screen")), 0;
    char clip[48], image[48];
    tk_snprintf(clip, sizeof clip, BOOT_PICK "-%c.mp4", sp.slot);
    tk_snprintf(image, sizeof image, BOOT_PICK "-%c.jpg", sp.slot);
    int pid = fork();
    if (!pid) {
        if (data) {
            /* Only file descriptors in the child. Another thread may hold a stdio lock. */
            int fd = open(clip, 0x501, 0644); /* MIPS O_WRONLY | O_CREAT | O_EXCL */
            int ok = fd >= 0 && write(fd, data, n) == (int)n && !fsync(fd);
            if (fd >= 0 && close(fd)) ok = 0;
            if (!ok) child_exit(1);
        }
        /* /mnt/data is root's: ffmpeg, which isn't root, writes the picture to its stdout. */
        int out = open(image, 0x501, 0644);
        if (out < 0 || dup2(out, 1) < 0) child_exit(1);
        media_user();
        /* Crop first so a panorama never needs a screen-height copy at full aspect ratio.
         * image2pipe reads the one file even when its name contains a sequence pattern. */
        const char *vf = data ? "transpose=clock,format=yuvj444p,crop=320:375:0:0"
                              : "format=yuvj444p,crop='min(iw,ih*375/320)':'min(ih,iw*320/375)',"
                                "scale=375:320,transpose=clock";
        execl("/usr/bin/ffmpeg", "/usr/bin/ffmpeg", "-nostdin", "-v", "quiet", "-xerror",
              "-threads", "1", "-noautorotate", "-f", data ? "mp4" : "image2pipe", "-i",
              data ? clip : path, "-frames:v", "1", "-vf", vf, "-q:v", "2", "-f", "mjpeg", "pipe:1",
              (char *)0);
        child_exit(127);
    }
    if (pid < 0) return toast(tr("Could not save startup screen")), 0;
    sp.pid = pid, sp.killed = 0, sp.at = time_now_ms();
    tk_snprintf(sp.name, sizeof sp.name, "%s", name);
    rearm(&sp.timer, startup_poll, SP_POLL_MS);
    if (!sp.timer) { /* as coverflow_land.c ends its job: no poll, so none to end this one */
        startup_card_away();
        return toast(tr("Could not save startup screen")), 0;
    }
    return 1;
}

static int prepare(const char *name) {
    char path[sizeof SP_DIR + SP_NAME];
    tk_snprintf(path, sizeof path, SP_DIR "/%s", name);
    unsigned n = 0;
    unsigned char *data = 0;
    const char *err = 0;
    if (!strcasecmp(strrchr(name, '.'), ".mp4")) {
        data = read_all(path, SP_CLIP_MAX, &n);
        if (data)
            err = clip_error(data, n);
        else
            err = file_size(path) > (long)SP_CLIP_MAX ? N_("This video is over 1 MB")
                                                      : N_("Could not read this file");
    } else {
        int w = 0, h = 0;
        long size = file_size(path);
        if (size < 0)
            err = N_("Could not read this file");
        else if (size > (long)SP_IMAGE_MAX)
            err = N_("This picture is over 2.5 MB");
        else if (!picture_size(path, &w, &h) || !w || !h)
            err = N_("Pick a JPEG or PNG");
        else if (w > 720 || h > 540)
            err = N_("This picture is over 720x540");
    }
    int ok = !err && startup_save(name, path, data, n);
    free(data);
    if (err) toast(tr(err));
    return ok;
}

static int startup_pick(void *ctx, event_t *event) {
    int k = (int)(long)ctx;
    if (sp.pid) return toast(tr("Preparing startup screen")), 0;
    if (k < 0) {
        /* Default removes the marker first. A failed removal must leave its slot intact. */
        if (!discard(BOOT_PICK) || !slot_clear('a') || !slot_clear('b'))
            return toast(tr("Could not save startup screen")), 0;
    } else if (!prepare(sp.names[k]))
        return 0;
    navigator_back();
    return 0;
}

static int by_name(const void *a, const void *b) { return strcasecmp(a, b); }

/* Only files in bootanimations, with names that fit the marker's second line. */
static int listed(const struct dirent *e) {
    const char *name = e->d_name, *dot = strrchr(name, '.');
    return (!e->d_type || e->d_type == 8) && name[0] != '.' && dot && !strrchr(name, '\n') &&
           strlen(name) < SP_NAME &&
           (!strcasecmp(dot, ".mp4") || !strcasecmp(dot, ".jpg") || !strcasecmp(dot, ".jpeg") ||
            !strcasecmp(dot, ".png"));
}

int startup_offered(void) {
    /* Default can remove a pick after its card file has gone. */
    char slot = mark_slot(0);
    if (slot == 'a' || slot == 'b') return 1;
    int found = 0;
    void *d = opendir(SP_DIR);
    for (struct dirent *e; d && !found && (e = readdir(d));) found = listed(e);
    if (d) closedir(d);
    return found;
}

void startup_rows(widget_t *view) {
    char in_use[SP_NAME], mark = mark_slot(in_use);
    int on = mark != 0, k = 0;
    /* Clear an interrupted copy only when we know which slot the boot uses. */
    if (!sp.pid && mark != '?') {
        if (mark != 'a') slot_clear('a');
        if (mark != 'b') slot_clear('b');
    }
    void *d = opendir(SP_DIR);
    for (struct dirent *e; d && k < SP_ROWS && (e = readdir(d));) {
        if (!listed(e)) continue;
        tk_snprintf(sp.names[k++], SP_NAME, "%s", e->d_name);
    }
    if (d) closedir(d);
    qsort(sp.names, (unsigned)k, SP_NAME, by_name);
    pick_row(view, !on, tr("Default"), startup_pick, -1);
    for (int i = 0; i < k; ++i)
        pick_row(view, on && !strcmp(sp.names[i], in_use), sp.names[i], startup_pick, i);
}
