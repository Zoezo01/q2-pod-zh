/* The background polls that keep the Q2 itself well: charge limit, Wi-Fi signal, watchdog and
 * the stall and state records, the standby limit and the boot logo. */
#include "card_paths.h"
#include "card_sync.h"
#include "navigation.h"

/* What the polls keep between passes. */
static struct {
    int standby_off; /* Standby limit's alarm ended a Standby, so the next pass powers off */
    int wdt;         /* the hardware watchdog's fd: 0 untried, -1 none or refused (wdt_poll) */
    int wdt_long;    /* counting WDT_LONG_MS for a long pass (ringnav_wdt_long) */
    int ended; /* a clean end began: no feed and no state record from here (ringnav_clean_end) */
    int suspended;  /* inside Standby's suspend (ringnav_standby), for the state record */
    int card_quiet; /* a Standby resumed at card_at: its card toasts are dropped (ringnav_cardmount)
                     */
    unsigned card_at;
    int card_read;  /* stock's free space is current for this mount */
    int usb_retry;  /* USB storage detached a busy card read-only */
    char state[96]; /* the state record last written (state_poll) */
    /* Only a repeat of the failed state record waits to retry. */
    unsigned state_failed, state_failed_at;
    /* the boot logo's poll: last check, card seen mounted, its sync thread, its failure to toast */
    unsigned logo_at;
    int logo_mounted;
    volatile int logo_busy;
    const char *volatile logo_err;
    widget_t *update; /* the update's modal dialog, compared only */
} pw __attribute__((section(".scratch")));

/* Standby unloads the card's driver and waits at most 1.55 s for the mount after reloading it, so
 * a slower mount reads as the card pulled and put back. Mounting goes on; only the toasts stop.
 * ponytail: a real swap inside CARD_QUIET_MS shows no toast either. */
int ringnav_cardmount(void) {
    int result = stock_cardmount_trampoline();
    if (pw.card_quiet && (unsigned)time_now_ms() - pw.card_at < CARD_QUIET_MS)
        *(volatile char *)CARD_TOAST = 0;
    else
        pw.card_quiet = 0;
    /* Stock just checked /tmp/mmc_add and saved the result, except during USB storage.
     * On its first poll it saves 1 even before the mount, so still wait for /proc/mounts
     * before refreshing the space for About and the cover worker. */
    if (g_usblink_status == 2 || I(CARD_STATUS, 0) != 1) {
        if (pw.card_read) station_card_away();
        pw.card_read = 0;
    } else if (!pw.card_read && card_mounted()) {
        get_tfcard_memory();
        pw.card_read = 1;
    }
    return result;
}

/* Stock's dialog_modal queues its dialog's close (0x65618c) on an idle holding the bare pointer
 * (build.py DIALOG_CLOSE), and a dialog freed before that idle ran was read from freed memory
 * (docs/internals.md#modal-dialog-close). The close goes ahead only while the dialog is still one
 * of the window manager's windows: widget_destroy takes a window out of there before freeing it.
 * ponytail: a window opened at a freed dialog's address before the idle runs is closed in its
 * place; also ask that it is a quit dialog if that shows. */
static int dialog_close(const void *idle) {
    widget_t *wm = window_manager(), *dialog = P(idle, IDLE_CTX);
    for (unsigned i = widget_count_children(wm); i--;)
        if (widget_get_child(wm, i) == dialog) return window_close(dialog);
    return 0;
}

static void wdt_set(int on);
int ringnav_dialog_close(void *close, void *dialog) {
    /* A refusal quits the update's modal loop. Resume here, even if the toolkit cannot
     * register a destroy handler or queue the idle. An accepted update reboots under it. */
    if (pw.update && pw.update == dialog) {
        pw.update = 0;
        pw.ended = 0;
        pw.state[0] = 0;
        wdt_set(1);
    }
    return (int)idle_add(dialog_close, dialog);
}

/* Charge limit (docs/internals.md#charge-limit): get_battery_capacity keeps g_power_capacity and
 * g_power_chargestate (1 Charging, 2 Full, the AXP2101's battery status); switch_charge_enable
 * drives the charge enable, as stock's USB mode does with g_usbdac_chargeflag. At CHARGE_STOP
 * charging stops, and again whenever something else (USB mode's exit, AirPlay) turned it back on,
 * until the level falls to CHARGE_RESUME; then, or with the limit off, charging is handed back as
 * stock would have it: USB mode's and AirPlay's own choice while their page is open, else on. */
static void charge_poll(void) {
    /* Check the cable every UI pass, even between battery readings. A full battery or a
     * paused USB DAC charge still belongs to this connection. */
    if (st.charge_once &&
        (g_usbdet_value != 1 || g_last_otgid || st.charge_unplugs != usb_unplugs())) {
        st.charge_once = 0;
        st.charge_at = 0;
        pod_text(POD_FULL_ONCE);
    }
    unsigned now = time_now_ms();
    if (st.charge_at && now - st.charge_at < CHARGE_POLL_MS) return;
    st.charge_at =
        now | !now; /* never 0, no poll yet; |1 would eat a millisecond when now is even */
    int level = I(g_power_capacity, 0), charging = (unsigned)I(g_power_chargestate, 0) - 1 < 2;
    int hold = st.charge_limit && !st.charge_once && level > CHARGE_RESUME &&
               (st.charge_held || level >= CHARGE_STOP);
    if (hold && (!st.charge_held || charging))
        switch_charge_enable(0);
    else if (!hold && st.charge_held)
        switch_charge_enable(usb_charge_wanted());
    st.charge_held = hold;
    battery_tick(level, g_usbdet_value != 0); /* Battery History's rows (battery.c) */
}

/* A row's switch off, as stock's handler reads it: Auto-standby's byte at 0, Auto-shutdown's mode
 * (a signed byte, 1 to SHUTDOWN_TIMES its times) at 0 or less */
static int switch_off(int row) { return row ? (signed char)g_savepower_mode <= 0 : !g_standbyflag; }

/* The question Auto-shutdown asks before it turns on while Charge Limit is on, shared by the
 * Standby page's row (ringnav_standby_row) and Setup's (setup.c): 1 when accepted. */
int shutdown_asked(void) {
    char ask[0x200];
    tk_snprintf(ask, sizeof ask, "%s\n%s", tr("Charge Limit is not enforced while the Q2 is off."),
                tr("Enable Auto-shutdown?"));
    return confirm_over(ask, tr("Accept"), 0) == 10;
}
/* The Standby page's two questions (docs/internals.md#standby-limit, #charge-limit). Waking from
 * Standby can leave a Q2 frozen, and the watchdog is stopped across the suspend. Charge Limit runs
 * only while demo does, so a Q2 that Auto-shutdown powered off charges to full on a charger. The
 * page's row click is stock's (0x4d24e8, by the button's name: row 0 Auto-standby, row 1
 * Auto-shutdown, then its times). The click that would turn Auto-standby on asks first, and so
 * does the one that would turn Auto-shutdown on while Charge Limit is on, before that handler has
 * changed anything. Accept runs the handler, once: the switch, the other one's turning off, the
 * saves, the idle counters and the rows are all its own. Any other answer (Cancel, Return, a hold
 * that cancels the prompt) leaves everything as it was. The prompt's loop ran in between, so the
 * click goes on only while the page is still one of the window manager's windows and the switch
 * is still off. ponytail: only these two switches ask; an Auto-standby already on is not asked
 * about, and Standby Limit, the Sleep Timer and a shutdown by hand also leave the Q2 off,
 * charging to 100%, and ask nothing. */
int ringnav_standby_row(widget_t *button, event_t *event) {
    const char *name = widget_get_prop_str(button, "name", "");
    int row = (name[0] == '0' || name[0] == '1') && !name[1] ? name[0] - '0' : -1;
    if (row >= 0 && (!row || st.charge_limit) && switch_off(row)) {
        widget_t *wm = window_manager(), *page = window_of(button);
        if (row) {
            if (!shutdown_asked()) return 0;
        } else {
            char ask[0x200];
            tk_snprintf(ask, sizeof ask, "%s\n%s", tr("Standby may leave the Q2 unresponsive."),
                        tr("Use Auto-shutdown instead. Enable Standby?"));
            if (confirm_over(ask, tr("Accept"), 0) != 10) return 0;
        }
        unsigned held = widget_count_children(wm);
        while (held && widget_get_child(wm, held - 1) != page) --held;
        if (!held || !switch_off(row)) return 0;
    }
    int r = stock_standby_row_trampoline(button, event);
    pod_text(POD_STANDBY); /* Power's Standby Limit row, under this page, reads Auto-standby */
    return r;
}

/* Auto-shutdown's times (docs/internals.md#auto-shutdown-times) in seconds, by its mode: stock's
 * four (setsavepower_time's table), then six more. The Standby page's row k picks mode k - 1. */
static const unsigned short shutdown_secs[SHUTDOWN_TIMES] = { 60,   180,  300,  600,  900,
                                                              1200, 1500, 1800, 2700, 3600 };
int ringnav_shutdown_time(int mode) {
    return (unsigned)mode - 1 < SHUTDOWN_TIMES ? shutdown_secs[mode - 1] : 0;
}

/* Auto-shutdown's times' keys in mode order, mode k at index k - 1. The first four are the keys
 * of stock's Standby rows 2 to 5 (standbyoff_1min to standbyoff_10min), so every pack translates
 * them the way the Standby page does: they are not marked for the language packs
 * (tools/langpack.py). The Standby page's time rows past 5 (ringnav_standby_label) and Setup's row
 * (setup.c, through tr_key) read these, as a label's tr_text does: tr() knows no stock key. */
const char *const shutdown_names[SHUTDOWN_TIMES] = {
    "standbyoff_1min", "standbyoff_3min", "standbyoff_5min", "standbyoff_10min", N_("15min"),
    N_("20min"),       N_("25min"),       N_("30min"),       N_("45min"),        N_("1h")
};
/* A Standby row's label (a tr key) for the row builder's strcpy: rows 0 to 5 are stock's own six
 * keys; a later row r is mode r - 1, shutdown_names[r - 2]. */
void ringnav_standby_label(char *dst, int row, const char (*stock)[64]) {
    tk_snprintf(dst, 64, "%s", row < 6 ? stock[row] : shutdown_names[row - 2]);
}

/* The Wi-Fi signal (docs/internals.md#battery), for networkGetWifiSignal's two pollers: the status
 * bar's bars (get_wifisignal) and the network monitor thread's connect status, each about once a
 * second. Stock asks with SIOCGIWSTATS, which the driver answers through get_station, whose TX
 * report takes the radio out of power save (LPS) every time. The driver keeps the same signal in
 * rx_signal, a percentage that get_station reports less 100 as dBm, and reading it touches no
 * hardware. Unreadable, it is 0, as stock's failed ioctl. Stock's unsigned level wraps the one
 * value 0 dBm (100%) to -256, one bar; here it is 0, four. */
#define WIFI_SIGNAL "/proc/net/rtl8733bs/wlan0/rx_signal"
static struct {
    unsigned at;
    int dbm;
} wifi __attribute__((section(".scratch")));

int ringnav_wifi_signal(void) {
    unsigned now = time_now_ms();
    if (wifi.at && now - wifi.at < WIFI_SIGNAL_MS) return wifi.dbm;
    char text[512];
    int fd = open(WIFI_SIGNAL, 0x80000); /* O_RDONLY | O_CLOEXEC, MIPS */
    int n = fd < 0 ? 0 : read(fd, text, sizeof text - 1);
    if (fd >= 0) close(fd);
    text[n > 0 ? n : 0] = 0;
    const char *s = strstr(text, "signal_strength:");
    int pct = 0;
    if (s) {
        s += sizeof "signal_strength:" - 1;
        while (*s == ' ' || *s == '\t') ++s;
        while (pct <= 100 && *s >= '0' && *s <= '9') pct = pct * 10 + *s++ - '0';
    }
    wifi.dbm = s && pct <= 100 ? pct - 100 : 0;
    wifi.at = now | !now; /* never 0, not read yet */
    return wifi.dbm;
}

/* Hardware watchdog (docs/internals.md#watchdog). Stock loads soc_watchdog.ko and never starts it,
 * so a Q2 whose UI loop or kernel stalls stays dark, every button dead, until a 15 s Centre hold
 * cuts the power. The first UI loop pass starts it counting WDT_MS and every pass feeds it, so a
 * stall that long reboots instead. It counts on the RTC clock, through a suspend, so Standby stops
 * it before and starts it again after (ringnav_standby). Its close is a no-op, so a clean end
 * (ringnav_clean_end: power-off, Restart, a firmware update, a takeover) stops it. libhardware2's
 * watchdog_start/stop/feed ioctls; no device, or a refused start, leaves stock's behaviour.
 * ponytail: the UI loop is the only feeder, so a stalled worker thread is not caught. */
#define WDT_DEV "/dev/jz_watchdog"
#define WDT_START 0x8004570d /* an int of milliseconds, by pointer */
#define WDT_STOP 0x2000570e
#define WDT_FEED 0x2000570f
/* Stall record (docs/internals.md#watchdog): after the watchdog's reset q2-crash.log says only that
 * demo did not end. A thread started with the watchdog wakes every STALL_POLL_MS; once the UI loop
 * has not passed for STALL_MS, and again at STALL_AGAIN_MS, it writes /mnt/data/q2-stall and syncs
 * it: the time since the pass, toast()'s dialogs open, the UI thread's state, wchan and syscall
 * line (sp and pc), MemAvailable, pgmajfault and workingset_refault_file, then the stack words from
 * that sp as a q2remote --prof line (ra 0). The time counts from the thread's first wake after the
 * pass, so up to STALL_POLL_MS short. The UI loop is demo's main thread, whose stat, wchan and
 * syscall /proc/self has. A pass marks a recovery so a later reset still shows the last stall.
 * Standby, a clean end and a long pass (ringnav_wdt_long) write nothing. Only open, read, write,
 * fsync and close on its own buffers, and the stack read in place: no stock call, no
 * allocation, no lock the UI thread takes. S90play puts it in q2-crash.log as "== stall". */
#define STALL_FILE "/mnt/data/q2-stall"
#define STALL_WORDS 160 /* q2remote --prof's STACK_WORDS */
#define STALL_IN 4096   /* a /proc file's start, read; the record's buffers are the thread's own */
static struct {
    volatile unsigned passes; /* the UI loop's, counted by wdt_poll */
    unsigned seen, at;        /* the thread's: passes at its last wake, and since when (now_ms) */
    int level;                /* records written since that pass */
} stall __attribute__((section(".scratch")));
static void stall_read(char *in, const char *path) { /* the file's start, NUL-terminated */
    int fd = open(path, 0x80000), n = 0, got;        /* O_RDONLY | O_CLOEXEC */
    while (fd >= 0 && n < STALL_IN - 1 && (got = read(fd, in + n, STALL_IN - 1 - n)) > 0) n += got;
    if (fd >= 0) close(fd);
    in[n] = 0;
}
/* in's line that starts with key */
static const char *stall_find(const char *in, const char *key) {
    for (const char *s = strstr(in, key); s; s = strstr(s + 1, key))
        if (s == in || s[-1] == '\n') return s;
    return 0;
}
static char *stall_add(char *p, char *end, const char *label, const char *s) { /* s's first line */
    if (!s || p >= end) return p;
    while (*label && p < end) *p++ = *label++;
    while (*s && *s != '\n' && p < end) *p++ = *s++;
    *p++ = '\n';
    return p;
}
static int stall_save(const char *data, unsigned n) {
    /* O_WRONLY | O_CLOEXEC. Only the first sample creates the file. A recovery racing a
     * clean end must not put it back after ringnav_clean_end removes it. */
    int fd = open(STALL_FILE, stall.level ? 0x80009 : 0x80301, 0644);
    if (fd < 0) return 0;
    int saved = write(fd, data, n) == (int)n;
    fsync(fd);
    close(fd);
    return saved;
}
static void stall_write(unsigned age) {
    char in[STALL_IN], out[2560], *p = out, *last = out + sizeof out - 1, *end = last - 11;
    char state = '?';
    unsigned long tid = 0, top = 0, sp = 0, pc = 0, d;
    p += snprintf(p, 64, "age %u ms\ntoasts %d\n", age, st.toasts);
    stall_read(in, "/proc/self/stat"); /* "pid (comm) S ...": the comm may hold ") " */
    const char *s = strrchr(in, ')');
    if (s && s[1] == ' ' && s[2]) state = s[2];
    for (int field = 2; s && *s; ++s) /* 28, startstack: the main stack's top */
        if (*s == ' ' && ++field == 28) {
            for (++s; *s >= '0' && *s <= '9'; ++s) top = top * 10 + *s - '0';
            break;
        }
    for (s = in; *s >= '0' && *s <= '9'; ++s) tid = tid * 10 + *s - '0';
    p += snprintf(p, 16, "state %c\n", state);
    stall_read(in, "/proc/self/wchan");
    p = stall_add(p, last, "wchan ", in);
    stall_read(in, "/proc/self/syscall"); /* "nr args sp pc", "-1 sp pc" or "running" */
    p = stall_add(p, last, "syscall ", in);
    unsigned arg = 0;
    for (s = in; (s = strstr(s, "0x"));) {
        unsigned long v = 0;
        for (s += 2; (d = *s >= '0' && *s <= '9' ? *s - '0' : (*s | 32) - 'a' + 10) < 16; ++s)
            v = v << 4 | d;
        /* o32 ioctl's second argument. Match the sample to i2c5 timeouts in the kernel log. */
        if (++arg == 2 && !strncmp(in, "4054 ", 5) && p + 64 < last) {
            const char *op = v == 0xc0044d00   ? "volume"
                             : v == 0xc0044d0d ? "gain"
                             : v == 0xc0044d19 ? "filter"
                             : v == 0xc0044d1a ? "power"
                             : v == 0xc0044d1f ? "mute"
                                               : 0;
            if (op) p += snprintf(p, 64, "DAC %s at %u ms monotonic\n", op, stall.at + age);
        }
        sp = pc, pc = v; /* the last two */
    }
    stall_read(in, "/proc/meminfo");
    p = stall_add(p, last, "", stall_find(in, "MemAvailable:"));
    stall_read(in, "/proc/vmstat");
    p = stall_add(p, last, "", stall_find(in, "pgmajfault "));
    p = stall_add(p, last, "", stall_find(in, "workingset_refault_file "));
    /* The stack's words that could be code, as --prof's, read in place: from a blocked thread's sp
     * up to the main stack's top is its own stack, mapped; no other is within 8 MB of that top. */
    if (sp && !(sp & 3) && sp < top && top - sp < 0x800000 && p + 40 < end) {
        p += snprintf(p, 40, "%lu %c %lx 0", tid, state, pc);
        for (unsigned long a = sp; a < sp + 4 * STALL_WORDS && a + 4 <= top && p < end; a += 4) {
            unsigned w = *(const volatile unsigned *)a;
            if (w >= 0x400000 && w < 0x80000000 && !(w & 3)) p += snprintf(p, 10, " %x", w);
        }
        *p++ = '\n';
    }
    if (stall_save(out, (unsigned)(p - out))) ++stall.level;
}
static void stall_step(void) {
    unsigned now = (unsigned)now_ms(), passes = stall.passes;
    int stopped = pw.ended || pw.suspended || pw.wdt_long;
    if (passes != stall.seen || stopped) {
        if (!stopped && stall.level) {
            stall_save("UI resumed\n", sizeof "UI resumed\n" - 1);
            stall.level = 0;
        }
        stall.seen = passes, stall.at = now;
        return;
    }
    unsigned age = now - stall.at;
    if (stall.level < 2 && age >= (stall.level ? STALL_AGAIN_MS : STALL_MS)) stall_write(age);
}
static void *stall_watch(void *arg) {
    for (;;) usleep(STALL_POLL_MS * 1000), stall_step();
    return arg;
}
static void wdt_set(int on) { /* Standby's suspend and the resume after it; a clean end */
    int ms = WDT_MS;
    if (pw.wdt > 0) ioctl(pw.wdt, on ? WDT_START : WDT_STOP, &ms);
}
static void wdt_span(int ms) {
    ioctl(pw.wdt, WDT_STOP, 0);
    ioctl(pw.wdt, WDT_START, &ms);
}
/* A known long pass is starting (an import's tag reads, a folder add's loads): WDT_LONG_MS for it,
 * and the next pass, once it has returned, WDT_MS again */
void ringnav_wdt_long(void) {
    if (pw.ended || pw.wdt <= 0 || pw.wdt_long) return;
    pw.wdt_long = 1;
    wdt_span(WDT_LONG_MS);
}
static void wdt_poll(void) {
    if (pw.ended || pw.wdt < 0) return;
    ++stall.passes;
    if (pw.wdt && pw.wdt_long) {
        pw.wdt_long = 0;
        wdt_span(WDT_MS);
    } else if (pw.wdt)
        ioctl(pw.wdt, WDT_FEED, 0);
    if (pw.wdt) return;
    int fd = open(WDT_DEV, 0x80002), ms = WDT_MS; /* O_RDWR, as libhardware2, | O_CLOEXEC (MIPS) */
    pw.wdt = fd > 0 && !ioctl(fd, WDT_START, &ms) ? fd : -1;
    if (fd > 0 && pw.wdt < 0) close(fd);
    unsigned long tid;
    if (pw.wdt > 0 && !pthread_create(&tid, 0, stall_watch, 0)) pthread_detach(tid);
}
/* The state record (docs/internals.md#watchdog): /mnt/data/q2-state says what the Q2 is doing, one
 * line rewritten whole (blob_io) whenever it changes: the screen, Standby's suspend, the cable, the
 * battery, playback and its output. A clean end removes it; one still there at boot means a
 * forced restart (or the battery), and S90play puts it in q2-crash.log (docs/boot.md). */
#define STATE_FILE "/mnt/data/q2-state"
static void state_poll(void) {
    static const char *const play[] = { "?", "stopped", "playing", "paused" };
    static const char *const out[] = { "jack", "bluetooth", "usb" };
    if (pw.ended) return;
    unsigned ps = (unsigned)mclGetPlayStatus(), ow = (unsigned)mclGetOutputWay();
    unsigned pct = (unsigned)I(g_power_capacity, 0);
    char s[sizeof pw.state];
    int n = snprintf(s, sizeof s, "screen:%s power:%s cable:%s battery:%u play:%s out:%s\n",
                     g_backlight_status ? "on" : "off", pw.suspended ? "suspending" : "running",
                     g_usbdet_value ? "in" : "out", pct > 100 ? 100 : pct, play[ps < 4 ? ps : 0],
                     out[ow < 3 ? ow : 0]);
    if (!tk_strcmp(s, pw.state)) {
        pw.state_failed = 0;
        return;
    }
    /* Back off only for the same record. A change, including suspend, goes at once. */
    unsigned key = fnv(FNV_SEED, (const unsigned char *)s) | 1;
    if (pw.state_failed == key && (unsigned)time_now_ms() - pw.state_failed_at < 30000) return;
    if (blob_io(STATE_FILE, STATE_FILE ".tmp", s, (unsigned)n, 1)) {
        memcpy(pw.state, s, n + 1);
        pw.state_failed = 0;
    } else {
        pw.state_failed = key;
        pw.state_failed_at = (unsigned)time_now_ms();
    }
}

/* Before each clean end and Standby's suspend, which the battery may not outlast. A long track's
 * place first, when it moved since its last save (a paused one's may be older than one a card app
 * set since), and once: a later clean end can be the update's, off the UI thread. */
static void flush_saves(void) {
    volume_save_flush();
    if (!pw.ended && st.rs_sec != st.rs_saved) resume_checkpoint();
    ringnav_places_save();
    playback_flush();
    xfade_save(); /* the slider page's, open as Power is held */
}

/* A clean end: power-off, Restart, a firmware update, a takeover. Nothing to report at the next
 * boot.
 */
void ringnav_clean_end(void) {
    /* every call's: an update's dialog is a clean end as it opens, and its reboot one more */
    flush_saves();
    shelf_settle(); /* the App Store's job, never cut placing: at the update's reboot too */
    if (pw.ended) return;
    pw.ended = 1;
    wdt_set(0);
    durations_shutdown(1);
    unlink(STATE_FILE);
    unlink(STALL_FILE); /* the next demo starts with no record of this session */
    card_theme_ran();
    coverflow_clean_end();
}
/* into_poweroff is stock's only save_memoryplay_info call, so a reboot (device_reboot: Restart, a
 * Bluetooth recovery) or a firmware update came back to the queue and second of the last power-off.
 * Both save first. The update's dialog (dialog_checkfw_dialog_init, the TF card update's and
 * Network Update's) stops the player before its thread flashes and reboots, so it saves on open.
 * Stopped, nothing is saved: stock's save skips it and the snapshot keeps its second. */
void reboot_save(widget_t *win) {
    pw.update = win;
    ringnav_clean_end();
    if (mclGetPlayStatus() != 1) save_memoryplay_info(); /* ringnav_savequeue */
}
/* Reboot record (docs/internals.md#bluetooth-boot-reconnect): when its Bluetooth controller never
 * answers rtk_hciattach, stock's openBluetooth sets bt_rtk_error, checkBluetoothStatus makes that
 * bt_initstatus BT_ABNORMAL, and on_wm_idle_status, on its next pass, shows "Bluetooth abnormal"
 * and calls device_reboot (0x4f4aa8 and 0x4f4cbc, its only direct callers). A Q2 whose radio
 * module is dead reboots at every boot, and each was a clean end: nothing on the card said why.
 * So ringnav_reboot has this leave S90play's q2-crash.log first, as a crash would, whole then
 * renamed: the date, the reason with the status, the uptime and the caller, dmesg's tail and, when
 * S90play keeps demo's stderr (/tmp/q2-demo.err), its tail, where rtk_hciattach says what failed,
 * and as there no web address, which can hold a login.
 * The next boot moves it to the card. Restart, a factory reset, the power-off page's long press and
 * a firmware update's countdown reboot through device_reboot on purpose: nothing for them. Through
 * system(), as S90play's shell writes the log; device_reboot follows with the reboot itself. */
#define BT_ABNORMAL (-102)
void reboot_record(void *caller) {
    int status = I(bt_initstatus, 0);
    if (status != BT_ABNORMAL) return;
    char cmd[512];
    int n = snprintf(
        cmd, sizeof cmd,
        "{ echo \"== date\"; date; echo \"== reboot\"; "
        "echo \"bluetooth abnormal: bt_initstatus %d, "
        "$(cut -d' ' -f1 /proc/uptime) s after boot, from %p\"; "
        "echo \"== dmesg\"; dmesg | tail -n 200; "
        "[ -f /tmp/q2-demo.err ] && { echo \"== stderr\"; tail -n 60 /tmp/q2-demo.err; }; } 2>&1 | "
        "sed 's#://.*#://...#' > /mnt/data/q2-crash.log.tmp; "
        "mv /mnt/data/q2-crash.log.tmp /mnt/data/q2-crash.log; sync",
        status, caller);
    if (n > 0 && n < (int)sizeof cmd) system(cmd);
}
/* Settings writer (docs/internals.md#settings-writer): every save, stock's and the payload's, is
 * stock's toolsWriteConfig. It rebuilds the file in /tmp/tmp.cfg, then toolsCopyFile reopens the
 * settings file with "w" and copies that over it, checking no write. A crash, a forced restart or
 * an empty battery between that truncate and the last write (the flash is mounted sync), or a
 * full /tmp, left config.ini empty or cut short, and config_init copies the default file in only
 * when there is none: every setting read as its default from then on.
 * Hooked, stock rewrites a copy beside the file, <path>.new, which takes the file's place by
 * rename once it is on the flash and holds every line the file did. Anything else leaves the file
 * as it was and fails the save. A file not there yet has nothing to lose and is stock's to
 * create. A value the file already reads as is not written again: stock saves the play mode at
 * every boot, and ringnav_output the volume at each Bluetooth connect and disconnect. An empty one
 * always is, as it reads like a missing key.
 * One save runs at a time: /tmp/tmp.cfg and the copy are one name each. Every save is the UI
 * thread's today, so the mutex is for the first one a worker makes. */
int config_mutex[6] __attribute__((section(".scratch"))); /* MIPS glibc's zeroed mutex */

/* Next line stock keeps, skipping blank and NUL lines: 1 with a newline, 2 without (the
 * last line or a full buffer), 0 at EOF, -1 on a read error. */
int config_line(config_reader *r) {
    unsigned n = 0;
    int nul = 0;
    for (;;) {
        if (r->at == r->end) {
            r->at = 0;
            r->end = fread(r->buf, 1, sizeof r->buf, r->f);
            if (!r->end && ferror(r->f)) return -1;
        }
        int c = r->end ? (unsigned char)r->buf[r->at++] : '\n';
        if (c == '\n') {
            if (n && r->line[n - 1] == '\r') n--;
            if (n && !nul) {
                r->line[n] = 0;
                return r->end ? 1 : 2;
            }
            if (!r->end) return 0;
            n = nul = 0;
        } else if (!c) {
            if (r->strict) return -1;
            nul = 1;
        } else if (!nul && (n || c > ' ')) {
            if (n == sizeof r->line - 1) {
                r->at--;
                r->line[n] = 0;
                return 2;
            }
            r->line[n++] = (char)c;
        }
    }
}

/* Walk both files in order. Stock's writer matches "[section]" and "key=" with strncmp,
 * replaces the first match, inserts before the next section or appends a new section. */
static int config_matches(config_reader *old, config_reader *copy, const char *section,
                          const char *key, const char *value) {
    char header[256], entry[256];
    if ((unsigned)snprintf(header, sizeof header, "[%s]", section) >= sizeof header ||
        (unsigned)snprintf(entry, sizeof entry, "%s=%s", key, value) >= sizeof entry)
        return 0;
    int inside = 0, written = 0;
    for (;;) {
        int have = config_line(old);
        if (have < 0) return 0;
        int boundary = !have || old->line[0] == '[';
        if (!written && inside && (boundary || !strncmp(old->line, entry, strlen(key) + 1))) {
            if (config_line(copy) != 1 || strcmp(copy->line, entry)) return 0;
            written = 1;
            if (!boundary) continue;
        }
        if (!have) break;
        if (boundary) inside = !strncmp(old->line, header, strlen(header));
        /* Only EOF gets a newline. A full buffer in the middle of a line stays intact. */
        if (have == 2 && !old->end) have = 1;
        if (config_line(copy) != have || strcmp(old->line, copy->line)) return 0;
    }
    if (!written && (config_line(copy) != 1 || strcmp(copy->line, header) ||
                     config_line(copy) != 1 || strcmp(copy->line, entry)))
        return 0;
    return config_line(copy) == 0;
}

static int config_whole(const char *path, const char *fresh, const char *section, const char *key,
                        const char *value) {
    config_reader old = { .f = fopen(path, "rb") }, copy = { .f = fopen(fresh, "rb") };
    int ok = old.f && copy.f && !fsync(fileno(copy.f)) &&
             config_matches(&old, &copy, section, key, value);
    if (old.f && fclose(old.f)) ok = 0;
    if (copy.f && fclose(copy.f)) ok = 0;
    return ok;
}
/* Stock adds a key or section straight after the last byte: a last line without its newline
 * (a scrobble.ini written by hand) would run into it, and config_matches refuse every save. */
static int config_end_line(const char *path) {
    char last;
    void *f = fopen(path, "rb+");
    if (!f) return 0;
    long size = fseek(f, 0, 2) ? -1 : ftell(f);
    int ok = size == 0;
    if (size > 0 && !fseek(f, -1, 2) && fread(&last, 1, 1, f) == 1)
        ok = last == '\n' || (!fseek(f, 0, 2) && fwrite("\n", 1, 1, f) == 1);
    return !fclose(f) && ok;
}
void sync_directory(const char *path) {
    void *dir = fopen(path, "rb");
    if (dir) fsync(fileno(dir)), fclose(dir);
}
int ringnav_config_write(const char *path, const char *section, const char *key,
                         const char *value) {
    char fresh[300], held[256] = ""; /* toolsReadConfig's line: 255 bytes at most */
    int result = -1;
    pthread_mutex_lock(config_mutex);
    if (*value) toolsReadConfig(path, section, key, held, "");
    if (*value && !strcmp(held, value))
        result = 0; /* what toolsReadConfig's callers read already */
    else if (access(path, 0)) {
        /* Only a missing file is safe for stock to open with "w". */
        if (*__errno_location() == 2 /* ENOENT */)
            result = stock_config_write_trampoline(path, section, key, value);
    } else if ((unsigned)snprintf(fresh, sizeof fresh, "%s.new", path) < sizeof fresh) {
        if (toolsCopyFile(path, fresh) >= 0 && config_end_line(fresh) &&
            !stock_config_write_trampoline(fresh, section, key, value) &&
            config_whole(path, fresh, section, key, value) && !rename(fresh, path)) {
            char *slash = strrchr(fresh, '/');
            result = 0;
            sync_file(path); /* scrobble.ini: the card gets its new name only then */
            if (slash) {
                *slash = 0;
                sync_directory(fresh);
            }
        } else
            unlink(fresh);
    }
    pthread_mutex_unlock(config_mutex);
    return result;
}
/* Standby limit (docs/internals.md#standby-limit): device_standby puts the radios, the card and the
 * DAC down, then toolsIntoStandby suspends to RAM ("mem" to /sys/power/state) and returns once
 * something resumes it. With a limit, the RTC's wake alarm is set that far ahead first and cleared
 * after. A resume at or past the alarm is the alarm's, and the next UI loop pass powers off as
 * stock's Auto power-off does (poweroff_page), unless a cable is in or the music plays. A key or
 * anything else that resumes it sooner leaves it on, and the next Standby counts from zero.
 * Without the RTC's time, or with an alarm it refuses, Standby is stock's. */
#define RTC_NOW "/sys/class/rtc/rtc0/since_epoch"
#define RTC_ALARM "/sys/class/rtc/rtc0/wakealarm"
static unsigned rtc_now(void) { /* the RTC's seconds since 1970 (UTC, RTC_WRITE); 0 unreadable */
    char s[16];
    void *f = fopen(RTC_NOW, "rb");
    if (!f) return 0;
    unsigned n = fread(s, 1, sizeof s, f), t = 0;
    fclose(f);
    for (unsigned i = 0; i < n && s[i] >= '0' && s[i] <= '9'; ++i) t = t * 10 + s[i] - '0';
    return t;
}
static int rtc_alarm(unsigned at) { /* 0 clears it; one already set refuses another (EBUSY) */
    char s[16];
    void *f = fopen(RTC_ALARM, "w");
    if (!f) return 0;
    unsigned n = (unsigned)tk_snprintf(s, sizeof s, "%u", at);
    int ok = fwrite(s, 1, n, f) == n;
    return !fclose(f) && ok;
}
int ringnav_standby(void) {
    pod_settings();
    unsigned start = st.standby_limit ? rtc_now() : 0;
    unsigned alarm = start + standby_hours[st.standby_limit] * 3600;
    int armed = start && rtc_alarm(0) && rtc_alarm(alarm);
    flush_saves();
    pw.suspended = 1;
    state_poll(); /* the record a resume that never comes leaves behind */
    wdt_set(0);   /* it would count through the suspend */
    int result = stock_standby_trampoline();
    /* Never start a count the UI loop won't feed. */
    if (!pw.ended) wdt_set(1);
    pw.suspended = 0; /* the next pass records the resume */
    pw.card_quiet = 1, pw.card_at = (unsigned)time_now_ms();
    if (armed) {
        unsigned now = rtc_now();
        rtc_alarm(0);
        pw.standby_off = now >= alarm;
    }
    return result;
}
static void standby_poll(void) {
    if (!pw.standby_off) return;
    pw.standby_off = 0;
    if (!g_usbdet_value && mclGetPlayStatus() != 2) navigator_to("poweroff_page");
}
/* The card's unmount (docs/internals.md#standby-limit): device_standby runs
 * system("umount /mnt/mmc") 100 ms after it stops the player, ignores the result and removes the
 * card's driver (rmmod soc_msc) next. A file still open on the card (the player letting go of its
 * track, a cover read, an app's download) fails that umount, and the driver's removal leaves the
 * volume marked dirty: the resume's "Volume was not properly unmounted", and whatever was still to
 * be written lost. USB storage's page (usbmode_page_init) runs and ignores the same command with
 * the card exported already, so there the Q2 and the computer would both write to the volume.
 * CARD_UMOUNTS (tools/build.py) has both calls come here, with stock's command:
 * a sync, then the command again every UMOUNT_WAIT_US while /proc/mounts still has the card
 * (card_mounted: one that worked takes off only the last of two partitions mounted there), up to
 * UMOUNT_TRIES. Still mounted, what holds it goes to UMOUNT_LOG (/mnt/data:
 * the card is going), the volume is remounted read-only, which writes it out and marks a FAT volume
 * clean only when no file on it is open for writing (readers don't matter; with a writer the kernel
 * refuses, EBUSY, and the refusal is in UMOUNT_LOG), and detached (umount -l). */
#define UMOUNT_TRIES 20 /* tries, UMOUNT_WAIT_US apart: 2 s at most */
#define UMOUNT_WAIT_US 100000
#define UMOUNT_LOG "/mnt/data/q2-card-busy"
int ringnav_card_umount(const char *cmd) {
    system("sync");
    for (int i = 0; i < UMOUNT_TRIES; ++i) {
        if (i) usleep(UMOUNT_WAIT_US);
        system(cmd);
        if (!card_mounted()) return 0;
        /* an upload past q2cgi's last card check when ringnav_usbmode ended the others had no head
         * yet; it may by now, and would write for as long as the browser sends. Ended before the
         * wait, so its page can remove the work file first */
        if (g_usblink_status == 2) system("killall -q head");
    }
    /* each process with a file or its directory on the card: pid, name, the links */
    system("for p in /proc/[0-9]*; do l=$(ls -l $p/fd $p/cwd 2>/dev/null | grep /mnt/mmc) && "
           "echo \"${p#/proc/} $(cat $p/comm) $l\"; done > " UMOUNT_LOG " 2>&1");
    int readonly = !system("mount -o remount,ro /mnt/mmc 2>>" UMOUNT_LOG);
    /* ponytail: a file still open for writing after 2 s leaves the volume dirty, as stock did, and
     * under USB storage goes on being written; stop that writer before the unmount if reports show
     * it. */
    system("sync"); /* the first sync is up to 2 s old; the remount may have been refused */
    int result = system("umount -l /mnt/mmc");
    pw.usb_retry = g_usblink_status == 2 && readonly && !result;
    return result;
}

/* The server and each q2cgi it starts have the card apps' rights, not root's: thttpd leaves root
 * once it has its port. ponytail: on a card not mounted for APP_UID they stay root, or no upload
 * could be written. */
void ringnav_transfer_open(const char *cmd) {
    if (app_card()) {
        app_secrets();
        cmd = "thttpd -C /etc/thttpd.conf -u app";
    }
    toolsSystemd(cmd);
}

/* Stop thttpd first so it starts no more uploads. Each q2cgi runs head with its work file on
 * stdout. Leave other uses of head alone, including Bluetooth handover's pipe to aplay. */
int ringnav_transfer_close(const char *cmd) {
    int result = system(cmd);
    system("for p in $(pidof head); do case $(readlink /proc/$p/fd/1) in " SD_ROOT
           "/.q2upload/out.*) kill \"$p\";; esac; done");
    return result;
}

/* User boot logo (docs/boot.md): the card's LOGO_SRC is kept as LOGO_DST, which the splash shows at
 * power-on, each time the card is mounted (boot, the end of USB storage). A 375x320 one is turned
 * upright by stock ffmpeg; anything but a 320x375 baseline JPEG is refused and LOGO_DST kept. No
 * card file, no LOGO_DST: the stock logo again. The thread keeps ffmpeg and flash off the UI; the
 * poll toasts its failure. */
#define LOGO_SRC SD_POD "/boot/boot-logo.jpg"
#define LOGO_OLD SD_OLD "/boot/boot-logo.jpg"
#define LOGO_DST "/mnt/data/boot-logo.jpg"
#define LOGO_ROT "/tmp/boot-logo.jpg"
#define LOGO_MAX (512 * 1024)
#define LOGO_SEEN "/mnt/data/boot-logo.bad" /* the refused card file: size, mtime */
/* logo_sync's texts, a thread's: translated where logo_poll toasts them */
static const char logo_refused[] = N_("Boot logo must be a 320x375 JPEG");
/* tools/build.py's jpeg_size: w << 16 | h of a baseline 8-bit three-component JPEG, the only kind
 * stock display_logo draws right; 0 for anything else. */
unsigned jpeg_size(const unsigned char *b, unsigned n) {
    unsigned i = 2, m, size;
    if (n < 2 || b[0] != 0xff || b[1] != 0xd8) return 0;
    while (i < n) {
        if (b[i] != 0xff) return 0;
        while (i < n && b[i] == 0xff) i++;
        if (i >= n) return 0;
        m = b[i++];
        if (m == 0xd9 || m == 0xda || m == 0 || m == 0xd8) return 0;
        if (m == 1 || (m >= 0xd0 && m <= 0xd7)) continue;
        if (i + 2 > n || (size = b[i] << 8 | b[i + 1]) < 2 || i + size > n) return 0;
        if (m >= 0xc0 && m <= 0xcf && m != 0xc4 && m != 0xc8 && m != 0xcc) {
            if (size < 8 || size != 8 + 3u * b[i + 7] || m != 0xc0 || b[i + 2] != 8 ||
                b[i + 7] != 3)
                return 0;
            unsigned h = b[i + 3] << 8 | b[i + 4], w = b[i + 5] << 8 | b[i + 6];
            return w && h ? w << 16 | h : 0;
        }
        i += size;
    }
    return 0;
}
/* 1 when the refused file src was told of at an earlier mount, as seen (size and mtime) records;
 * else it is recorded now, through tmp. A failed stat records nothing.
 * ponytail: the key is size + mtime (2 s on FAT), so another bad file of the same size and time
 * stays silent; the record is written before the toast shows, so a power cut or a missed 2 s toast
 * leaves the file recorded as told. */
int told_once(const char *src, const char *seen, const char *tmp) {
    unsigned sb[36], was[2], key[2];
    if (__xstat(3, src, sb)) return 0;
    key[0] = sb[12], key[1] = sb[16]; /* size, mtime */
    if (blob_io(seen, tmp, was, sizeof was, 0) && !memcmp(was, key, sizeof key)) return 1;
    blob_io(seen, tmp, key, sizeof key, 1);
    return 0;
}
static void *logo_sync(void *unused) {
    unsigned n = 0;
    unsigned char *b = 0;
    const char *err = logo_refused;
    const char *src = LOGO_SRC;
    if (card_absent(src)) src = LOGO_OLD;
    if (access(src, 0)) {
        /* Only two definite absences clear the internal copy. */
        err = 0;
        if (*__errno_location() == 2 && card_mounted()) unlink(LOGO_DST);
    } else {
        b = read_all(src, LOGO_MAX, &n);
        unsigned size = b ? jpeg_size(b, n) : 0;
        if (strcmp(src, LOGO_OLD) && size != (320u << 16 | 375) && size != (375u << 16 | 320) &&
            !access(LOGO_OLD, 0)) {
            free(b);
            src = LOGO_OLD;
            b = read_all(src, LOGO_MAX, &n);
        }
    }
    if (b && jpeg_size(b, n) == (375u << 16 | 320)) {
        free(b),
            b = 0; /* landscape: ffmpeg turns it a quarter clockwise (coverflow_art.c's ff_thumb) */
        int pid = fork();
        if (!pid) {
            media_user();
            execl("/usr/bin/ffmpeg", "/usr/bin/ffmpeg", "-nostdin", "-v", "quiet", "-i", src, "-vf",
                  "transpose=1", "-pix_fmt", "yuvj444p", "-q:v", "2", "-f", "mjpeg", "-y", LOGO_ROT,
                  (char *)0);
            child_exit(127);
        }
        unsigned left = FF_WAIT_MS;
        int status = ff_reap(pid, &left); /* -1: a refused fork */
        if (!status) b = read_all(LOGO_ROT, LOGO_MAX, &n);
        if (status == 9)
            err = 0; /* killed (hung, or memory short): the file's no fault, the old stays */
        unlink(LOGO_ROT);
    }
    if (b && jpeg_size(b, n) == (320u << 16 | 375)) {
        if (file_holds(LOGO_DST, b, n, LOGO_MAX) || blob_io(LOGO_DST, LOGO_DST ".tmp", b, n, 1))
            err = 0; /* the same bytes are not written again each boot */
        else
            err = N_("Could not save boot logo");
    }
    free(b);
    if (err == logo_refused && told_once(src, LOGO_SEEN, LOGO_SEEN ".tmp"))
        err = 0; /* said at an earlier mount: once a file, not each power-on */
    else if (err != logo_refused)
        unlink(LOGO_SEEN); /* a good logo, or none: the same bad file put back is told again */
    pw.logo_err = err;
    language_sync(); /* the card's language pack, as its logo */
    card_theme_sync();
    pw.logo_busy = 0;
    return 0;
}
static int card_mount(void) {
    char m[4096]; /* ponytail: the Q2's few mounts fit (remote.c's card_mounted) */
    if (!state_read("/proc/mounts", m, sizeof m)) return 0;
    char *p = strstr(m, " /mnt/mmc ");
    if (!p) return 0;
    p += sizeof " /mnt/mmc " - 1;
    while (*p && *p != ' ') ++p;
    return !strncmp(p, " ro", 3) ? 1 : 2;
}
int card_mounted(void) { return card_mount() != 0; }

/* The UI thread runs this before the first app scan or the mount's sync, whichever comes first.
 * USB can unmount and remount between logo polls. Forget the edge explicitly then too. */
static int prepared __attribute__((section(".scratch")));
static void prepare(int mounted) {
    if (mounted && !prepared && !pw.logo_busy) {
        prepared = 1;
        if (mounted == 2) card_layout();
    }
}
int card_ready(void) {
    int mounted = g_usblink_status == 2 ? 0 : card_mount();
    prepare(mounted);
    return mounted && prepared;
}
void card_prepare(void) {
    if (!prepared) card_ready();
}
void card_away(void) {
    prepared = pw.logo_mounted = pw.logo_at = 0;
    if (g_usbmode != 1) station_card_away(); /* USB DAC keeps the card */
    scrobble_card_away();
    ratings_card_away();
    shelf_card_away();
}
/* The card's volume (stock's get_mountdev, for USB storage's export and the mount at its end): its
 * largest partition, the one q2mount mounts (tools/build.py Q2MOUNT_SH). Stock took the first, on a
 * card formatted on a Mac (GUID scheme) its 200 MB EFI partition: the computer was shown that, and
 * the Q2 mounted it after. No partition (an unpartitioned card): stock's own search. */
int ringnav_mountdev(char *dev) {
    char raw[4096], name[16], best[16] = ""; /* ponytail: the Q2's few block devices fit */
    unsigned long long kb, most = 0;
    state_read("/proc/partitions", raw, sizeof raw);
    for (char *l = raw; (l = strstr(l, "\n"));)
        if (__isoc99_sscanf(++l, "%*u %*u %llu %15s", &kb, name) == 2 &&
            !strncmp(name, "mmcblk4p", 8) && kb > most)
            most = kb, memcpy(best, name, sizeof best);
    if (!most) return stock_mountdev_trampoline(dev);
    snprintf(dev, 32, "/dev/%s", best); /* each caller supplies at least 64 bytes */
    return 1;
}
static void logo_poll(void) {
    unsigned now = time_now_ms();
    const char *said = pw.logo_err;
    if (said) pw.logo_err = 0, toast(tr(said)); /* first: a toast's dialog polls here again */
    /* Mount edges (boot, USB storage's end) come lit; dark it keeps its edge for the first lit
     * poll. */
    if (!g_backlight_status || pw.logo_busy || (pw.logo_at && now - pw.logo_at < CHARGE_POLL_MS))
        return;
    pw.logo_at = now | !now;
    int mounted = g_usblink_status == 2 ? 0 : card_mount();
    /* A reader can keep the detached volume read-only past USB exit. Retry stock's mount
     * on the card poll until it succeeds or the card goes. Never remount the old volume rw. */
    if (pw.usb_retry && (g_usblink_status == 0 || g_usblink_status == 3)) {
        char cmd[80] = "q2mount ";
        if (mounted || access("/tmp/mmc_add", 0))
            pw.usb_retry = 0;
        else if (ringnav_mountdev(cmd + strlen(cmd)) && !system(cmd))
            pw.usb_retry = 0, mounted = card_mount();
    }
    if (!mounted) prepared = 0;
    unsigned long tid;
    if (mounted && !pw.logo_mounted) {
        prepare(mounted);
        ratings_copy_due(); /* another card, or the copy gone over USB storage */
        pw.logo_busy = 1;
        if (pthread_create(&tid, 0, logo_sync, 0)) {
            pw.logo_busy = 0; /* the edge is tried again next poll */
            return;
        }
        pthread_detach(tid);
    }
    pw.logo_mounted = mounted != 0;
}

/* V1.39 calls this dialog only after confirming a critically low battery. The next
 * page powers off. Keep the watchdog running and let stock finish its own shutdown. */
int ringnav_low_battery(const char *page, const void *ctx) {
    playback_save();
    resume_checkpoint();
    tidal_pause_downloads();
    return navigator_to_with_context(page, ctx);
}

/* The pending list is on the card, so a new boot on the charger can offer it too.
 * Leave the decision to the listener on Tidal Downloads, without starting Wi-Fi. */
static void offer_downloads(void) {
    static int offered;
    if (g_usbdet_value != 1 || g_last_otgid || !pw.logo_mounted || g_usblink_status == 2) {
        offered = 0;
    } else if (!offered && !pw.ended && !g_poweroff_state && !st.confirm_win &&
               !addon_game_front() && usable()) {
        offered = 1;
        if (tidal_paused()) toast(tr("Finish paused downloads in Tidal Downloads"));
    }
}

/* Every UI loop pass (ui_loop.c ringnav_sleep): Power's settings, then each poll. */
void power_poll(void) {
    pod_settings();
    durations_poll();
    favourites_poll();
    coverflow_tail();
    charge_poll();
    standby_poll();
    card_theme_poll();
    logo_poll();
    offer_downloads();
    ratings_copy_poll();
    wdt_poll();
    state_poll();
    smart_poll();
    netupdate_poll();
    setup_poll(); /* Setup, the first start of Q2 Pod 2.0 (setup.c) */
}
