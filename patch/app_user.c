/* Card apps without root (docs/internals.md#card-apps): a card app or a
 * card game runs as APP_UID, in groups video (the screen) and audio (ALSA,
 * and Bluetooth through bluealsa), unless its q2app says root=1 (addon.c). So a bug in an app's
 * server, which anyone on the same Wi-Fi can reach, can't read /mnt/data's secrets or change the
 * system. The card is the apps' (q2mount mounts it for APP_UID: tools/build.py Q2MOUNT), and every
 * app shares it, so this guards demo's and stock's files, not one app's from another. Under a card
 * mounted without that (q2mount's option refused), apps run as root as before, so they can still
 * write it.
 * ponytail: this guards against a buggy app, not a hostile one: root=1 is the app's own word, an
 * app can rewrite what root runs or flashes from the card (.rockbox/rockbox, a root=1 app's run, a
 * takeover=1 app's q2-<id>, Network Update's update.tar), and root kills the pid an app's own pid
 * file names when it is an APP_UID process with no other app's marker (addon.c may_stop). An app
 * that ran as root earlier in the same boot leaves /tmp files it can no longer replace until a
 * restart clears /tmp. */
#include "offsets.inc"
#include "peq.h"
#include "stock.h" /* APP_UID (tools/build.py) */

/* o32 numbers (arch/mips/kernel/syscalls/syscall_o32.tbl): demo imports none of these */
#define SYS_CHMOD 4015
#define SYS_LCHOWN 4016
#define SYS_SETUID 4023
#define SYS_SETGID 4046
#define SYS_SETGROUPS 4081
#define SYS_CHOWN 4202
#define GID_VIDEO 28 /* the stock rootfs's /etc/group */
#define GID_AUDIO 29 /* the ALSA nodes', the DAC's */

/* No mdev rule makes these: root:root 660. The DAC's is an audio=1 game's on the jack, its mute
 * and PCM mode cleared after the PCM's open (docs/librespot.md). */
static void dev_group(const char *dev, unsigned gid) {
    cf_syscall(SYS_CHOWN, (long)dev, 0, gid);
    cf_syscall(SYS_CHMOD, (long)dev, 0660, 0);
}

static void snd_group(void) {
    /* etc/mdev.conf's root:audio rules for these name snd/, which a rule with a / may never match
     * (the subsystem is sound/), and a USB DAC's come at its plug */
    char node[48];
    void *d = opendir("/dev/snd");
    for (struct dirent *e; d && (e = readdir(d));)
        if (e->d_name[0] != '.') {
            tk_snprintf(node, sizeof node, "/dev/snd/%s", e->d_name);
            dev_group(node, GID_AUDIO);
        }
    if (d) closedir(d);
}

/* Root's alone: stock's Wi-Fi passwords (wifi_connect.sh keeps that one 600 at each save as well:
 * tools/build.py WPA_HOOK), its Tidal and Baidu logins, and q2remote's key. */
static const char *const secrets[] = { "/mnt/data/wpa_supplicant.conf", "/mnt/data/tidal.conf",
                                       "/mnt/data/baidu_token.conf", "/mnt/data/q2remote.key" };

/* Each secret others can read is made root's: at a non-root start, ffmpeg's too, and while such an
 * app runs (addon.c poll_one), as stock writes a new Tidal or Baidu login 644. One that is 600
 * already is left alone, as a chmod writes the flash, and so is one not there yet. */
void app_secrets(void) {
    unsigned st[36]; /* o32 struct stat: st_mode is word 5 */
    for (unsigned i = 0; i < sizeof secrets / sizeof *secrets; ++i)
        if (!__xstat(3, secrets[i], st) && st[5] & 077)
            cf_syscall(SYS_CHMOD, (long)secrets[i], 0600, 0);
}

/* Whether the card is mounted for APP_UID, so an app can drop root and still write it. */
int app_card(void) {
    unsigned st[36] = { 0 }; /* o32 struct stat: st_uid is word 7 (st_mtime 16, addon.c changed) */
    return !__xstat(3, "/mnt/mmc", st) && st[7] == APP_UID;
}

/* A forked child's drop to APP_UID, in these groups alone. Fails closed: one that doesn't take ends
 * the child, so nothing runs as root by mistake. */
static void drop(int n, const unsigned *groups) {
    if (cf_syscall(SYS_SETGROUPS, n, (long)groups, 0) || cf_syscall(SYS_SETGID, APP_UID, 0, 0) ||
        cf_syscall(SYS_SETUID, APP_UID, 0, 0))
        child_exit(126);
}

/* In a forked child, still root: the secrets and the screen set, then APP_UID and its groups. */
void app_user(void) {
    static const unsigned groups[] = { GID_VIDEO, GID_AUDIO };
    app_secrets();
    dev_group("/dev/fb0", GID_VIDEO);
    dev_group("/dev/shanling_dac", GID_AUDIO);
    snd_group();
    drop(2, groups);
}

/* In a forked child, before its ffmpeg reads a picture or a song: the first to go when memory runs
 * out, none of demo's files, and APP_UID in no group, so a fault in one of ffmpeg's decoders can't
 * change demo, the system or /mnt/data, nor read a login there. It writes the card, a name of its
 * own in /tmp, or an fd up to 2 opened before this. Root still, as the apps are, on a card not
 * mounted for APP_UID. */
void media_user(void) {
    child_oom_first();
    for (int fd = 3; fd < 1024; ++fd) close(fd);
    if (app_card()) app_secrets(), drop(0, 0);
}

/* system(cmd) as APP_UID (a card app's run): none of demo's files, waited for as
 * system() waits (a run backgrounds its loop and ends); as root, system() itself, under a card not
 * mounted for APP_UID. */
void app_system(const char *cmd) {
    if (!app_card()) {
        system(cmd);
        return;
    }
    int status, pid = fork();
    if (!pid) {
        /* Out of memory, the app goes before demo, whose end reboots the Q2: its loop and program
         * inherit this. Under child_oom_first's 1000, so a cover's ffmpeg goes before a stream. */
        int adj = open("/proc/self/oom_score_adj", 1); /* O_WRONLY; closed with demo's */
        if (adj >= 0) write(adj, "900", 3);
        for (int fd = 3; fd < 1024; ++fd)
            close(fd); /* demo's: the watchdog, the database, sockets */
        app_user();
        execl("/bin/sh", "sh", "-c", cmd, (char *)0);
        child_exit(127);
    }
    if (pid > 0) waitpid(pid, &status, 0);
}

/* A reply demo renames over an app's request in /tmp (.view's open, .audio's device line), the
 * app's to replace or remove again: /tmp is sticky, so one of root's would refuse APP_UID. Root
 * replaces it either way. lchown: a link left at the .tmp is renamed there, never followed. */
void app_own(const char *path) { cf_syscall(SYS_LCHOWN, (long)path, APP_UID, APP_UID); }

/* AirPlay's receiver, which reads what anyone on the network sends it, as APP_UID in group audio
 * alone, on any card or none, as it uses none (docs/internals.md#airplay): in place of
 * airplayStartService's toolsSystemd(cmd), once stock has made the folder for the receiver's pipe
 * and covers. */
void ringnav_airplay_start(const char *cmd) {
    static const unsigned audio = GID_AUDIO;
    app_own("/tmp/dirairplay");
    int status, pid = fork();
    if (!pid) {
        for (int fd = 3; fd < 1024; ++fd) close(fd); /* demo's */
        app_secrets();
        snd_group();
        drop(1, &audio);
        execl("/bin/sh", "sh", "-c", cmd, (char *)0);
        child_exit(127);
    }
    if (pid > 0) waitpid(pid, &status, 0);
}

/* airplaySendOutput's entry: demo tells the receiver where to play before it lets it open that. A
 * USB DAC (2) plugged in since the receiver started has nodes of root's alone. */
extern int stock_airplay_output_trampoline(int way);
int ringnav_airplay_output(int way) {
    if (way == 2) snd_group();
    return stock_airplay_output_trampoline(way);
}
