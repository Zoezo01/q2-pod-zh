/* Headset I/O stays on one bounded worker; only the UI loop controls players. */
#include "offsets.inc"
#include "peq.h"
#include "stock.h"

extern int stock_pause_trampoline(void);

/* libbtctl dispatches both callbacks on its control thread. Only it touches
 * addresses. Prompt 5 has no address. Bind only a single observed link
 * when the code arrives, before a disconnect can beat the UI timer. */
static struct {
    unsigned request, gone, shown;
    char link[2][18];
    char *owner;
    int overflow;
    widget_t *win;
} bt_pairing __attribute__((section(".scratch")));

/* V1.39 prompt 5, with the pending byte published after the digits. Keep
 * the serial odd until both are visible to the timer. */
int headset_pair_prompt(int type, const char *text) {
    unsigned char *info = (unsigned char *)promptinfo_bt;
    __atomic_add_fetch(&bt_pairing.request, 1, __ATOMIC_ACQ_REL);
    char *a = bt_pairing.link[0], *b = bt_pairing.link[1];
    bt_pairing.owner = 0;
    if (!bt_pairing.overflow && (!!*a != !!*b)) bt_pairing.owner = *a ? a : b;
    memcpy(info + 4, &type, sizeof type);
    memset(info + 8, 0, 32);
    snprintf((char *)info + 8, 32, "%s", text);
    __atomic_store_n(info, 1, __ATOMIC_RELEASE);
    __atomic_add_fetch(&bt_pairing.request, 1, __ATOMIC_RELEASE);
    return 1;
}

static void pair_status(int event, const char *address) {
    if ((event != 3 && event != 4) || !address || strlen(address) != 17) return;
    char *empty = 0;
    for (int i = 0; i < 2; i++) {
        char *link = bt_pairing.link[i];
        if (!*link) empty = link;
        if (strcmp(link, address)) continue;
        if (event == 3) return; /* repeated Connected */
        *link = 0;
        if (bt_pairing.owner == link) {
            bt_pairing.owner = 0;
            unsigned request = __atomic_load_n(&bt_pairing.request, __ATOMIC_RELAXED);
            __atomic_store_n(&bt_pairing.gone, request, __ATOMIC_RELEASE);
        }
        return;
    }
    if (event != 3) return;
    if (empty)
        memcpy(empty, address, sizeof bt_pairing.link[0]);
    else
        bt_pairing.overflow = 1; /* An untracked third link could still be present. */
}

/* Stock clears promptinfo_bt[0] before formatting the code. A set flag or a
 * new request means the agent's single reply slot belongs to the retry. */
static int pair_expired(unsigned request) {
    return __atomic_load_n((unsigned char *)promptinfo_bt, __ATOMIC_ACQUIRE) ||
           request != __atomic_load_n(&bt_pairing.request, __ATOMIC_ACQUIRE) ||
           request == __atomic_load_n(&bt_pairing.gone, __ATOMIC_ACQUIRE);
}

/* Run on libbtctl's own loop, alongside prompt publication and disconnects.
 * No callback can replace the agent's request between this test and the
 * synchronous reply. A published request is even, leaving bit zero for Yes. */
static int pair_reply(void *data) {
    unsigned choice = (unsigned long)data;
    if (!pair_expired(choice & ~1u)) btctl_reply(5, choice & 1 ? "yes" : "no");
    return 0; /* remove this idle source */
}

void headset_pair_code(const char *page, const void *ctx) {
    unsigned request = __atomic_load_n(&bt_pairing.request, __ATOMIC_ACQUIRE);
    if (request & 1) {
        /* Give the timer back the pending byte it consumed. Do not open or
         * answer a prompt until the callback has finished. */
        __atomic_store_n((unsigned char *)promptinfo_bt, 1, __ATOMIC_RELEASE);
        return;
    }
    if (pair_expired(request)) return;
    bt_pairing.shown = request;
    int answer = navigator_to_with_context(page, ctx);
    bt_pairing.win = 0;
    bt_pairing.shown = 0;
    /* Even a Cancel could answer a retry. Never fall back to a UI-thread reply. */
    if (!pair_expired(request))
        g_idle_add_alone(pair_reply, (void *)(unsigned long)(request | (answer == 10)));
}

void headset_pair_window(widget_t *win) {
    if (bt_pairing.shown && !bt_pairing.win) bt_pairing.win = win;
}

static void pair_poll(void) {
    if (bt_pairing.win && pair_expired(bt_pairing.shown) &&
        window_manager_get_top_window(window_manager()) == bt_pairing.win &&
        !dialog_quit(bt_pairing.win, 4)) /* same as Return */
        bt_pairing.win = 0;
}

/* Stock drops an unlisted device's Connected (3) while a link thread waits; adopt it when the wait
 * is for BTLINKMAC (0xa51d18), its Connect running (5); checkBluetoothStatus then judges it last.
 * ponytail: the target's Connect still runs; powered on within its page timeout, both may link. */
static void headset_bt_status(int event, char *address, char *name, void *data) {
    pair_status(event, address);
    char target[32] = { 0 };
    int status = 0;
    if (event == 3 && *(const volatile int *)bt_connectstatus == 1 && !getBtLinkStatus(address) &&
        checkPairDev(address)) {
        getBtLinkItem(getBtLinkSize() - 1, &status, target);
        if (status == 5 && !strcmp(target, (const char *)0xa51d18)) {
            addBtLinkItem(address, 3);
            updateBtLinkStatus(4, target);
            btmeta_refresh();
            return;
        }
    }
    ((void (*)(int, char *, char *, void *))0x4ffb80)(event, address, name, data);
    btmeta_refresh();
}
void headset_status_register(void) { btctl_device_status_callback(headset_bt_status, 0); }
/* The connected (3) link, its MAC in mac[32]. */
static int bt_connected(char *mac) {
    int status = 0;
    for (int i = getBtLinkSize(); status != 3 && i-- > 0;) getBtLinkItem(i, &status, mac);
    return status == 3;
}
/* Auto-link would append its target after a connected incoming link; its failure clears both.
 * Auto Reconnect off: no auto-link at all, as for an unpaired device; the saved device stays. */
int headset_bt_autolink(char *address) {
    char item[32];
    return pod_value(POD_BT_AUTO) && !bt_connected(item) && checkPairDev(address);
}

/* The UI thread judges a link before its receiver page is requested. A phone whose request
 * was declined is still connected, but it isn't a headset and mustn't own playback keys. */
static int receive_phone __attribute__((section(".scratch")));

int headset_phone_link(void) {
    return *(const volatile int *)bt_a2dp_direction == 2 || bt__recv_pageflag || receive_phone;
}

/* checkBluetoothStatus' two getBtService calls (tools/build.py BT_SERVICE): 1 the device only sends
 * (the Q2 receives), 2 it only plays (the Q2 sends), 3 both, judged by /mnt/data/bta2dpfile or by
 * who connected first. Receive Audio off: both is plays and sends-only is neither, so the receiver
 * page never opens and no record is written; the bluealsa2 launcher offers no Audio Sink then.
 * ponytail: a record from while it was on applies again once it is back on, until an Unpair. */
int headset_bt_service(char *address) {
    int service = getBtService(address);
    receive_phone = 0; /* a new link, even if the same phone reconnected during the prompt */
    if (pod_value(POD_BT_RECEIVE)) return service;
    return service == 3 ? 2 : service == 1 ? 0 : service;
}

static int receive_ready(char *mac) {
    return g_bluetoothflag && bt_linkstatus && pod_value(POD_BT_RECEIVE) && !g_poweroff_state &&
           g_usblink_status != 2 && airplayGetFlag() != 2 && bt_connected(mac) && strlen(mac) == 17;
}

/* on_wm_timer_dialog's one open of bluetoothrecv_page. Its init stops the player, so ask
 * before opening it. Consume the request first: the modal dialog runs the UI loop too. */
int headset_bt_receive(const char *page) {
    if (bt__recv_pageflag != 1 || confirm_active()) return 0;
    if (receive_phone) { /* repeated request on a link we already handled */
        bt__recv_pageflag = 0;
        return 0;
    }
    receive_phone = 1;
    if (media_owner() != OWNER_LOCAL || mclGetPlayStatus() != 2 || !qm_local_queue())
        return navigator_to(page);
    bt__recv_pageflag = 0;
    char mac[32] = { 0 }, still[32] = { 0 };
    if (!receive_ready(mac)) return 0;
    int answer = confirm_over(tr("Receive Bluetooth audio?"), tr("Accept"), 0);
    /* A new request belongs to a later pass. Never give it this one's answer. */
    if (answer != 10 || !receive_phone || bt__recv_pageflag || !receive_ready(still) ||
        strcmp(mac, still))
        return 0;
    return navigator_to(page);
}

/* The control thread can discover a boot reconnect before openBluetooth powers the radio. */
int headset_bt_init(void *thread) {
    initBluetoothParam(); /* Lists must exist before callbacks; the later reset would erase links.
                           */
    btctl_set_prompt_callback((void *)0x4fd720, 0);
    headset_status_register();
    btctl_set_a2dp_callback((void *)btrecvA2dpFunc, (void *)0x01020304);
    return btctl_create_daemon_thread(thread);
}
static struct {
    volatile unsigned generation, running, head, tail, report;
    volatile int keys[16];
    unsigned worker_generation, checked, epoch, paused_epoch, paused_at, recent_at, recent_owner,
        recent_session;
    unsigned last_at, session, linked_at, eq_checked;
    int linked, known, ears, want, paused, owner, automatic, last_key;
    unsigned char address[14];
    int airpods;
    unsigned pods, request;
    int ignore_play;
    int heard; /* the link was what played at the last linked poll */
} hs __attribute__((section(".scratch")));

void headset_manual(void) {
    if (!hs.automatic) {
        ++hs.epoch;
        hs.recent_owner = 0;
    }
}
/* player_play_pause. Require Output with none to play to: nothing starts, as stock's own
 * Play key (playpause_quick_click, 0x4f3658), which toasts so; a pause always goes through.
 * ponytail: a card app's own player and a card app's song through player_start aren't asked
 * (docs/internals.md, Require Output); gate addon.c's starts if that matters. */
int ringnav_play_pause(void) {
    headset_manual();
    int status = mclGetPlayStatus();
    if (status != 2 && check_forbid_play_no_headset(0)) return 0;
    if (status == 1) press_stamp(); /* Play from a stop starts a track */
    if (status == 2) mute_stamp();  /* stock's next step is mclSetMute(2), then a pause */
    return stock_pause_trampoline();
}
int media_owner(void) {
    return station_status() ? OWNER_STATION : source_status() ? OWNER_SOURCE : OWNER_LOCAL;
}
int media_playing(void) { return bar_status() == 2; }
/* Local music, a station or a game is about to take the output: a card app's source lets it go
 * first. */
void media_yield(void) { source_yield(); }
static unsigned media_session(void) {
    int owner = media_owner();
    if (owner == OWNER_STATION) return station_session();
    if (owner == OWNER_SOURCE) return source_session();
    /* Both local and stock Tidal queues: changing the queue or its position ends this session. */
    return *(volatile unsigned *)MCL_POS ^ *(volatile unsigned *)MCL_TYPE ^
           *(volatile unsigned *)mcl_pdeqplaylist;
}
void media_set_playing(int playing) {
    if (playing && addon_game_audio())
        return; /* a card game with the sound: nothing of stock's
                   starts over its PCM; media_key too */
    hs.automatic = 1;
    int owner = media_owner();
    if (owner == OWNER_STATION)
        station_set_playing(playing);
    else if (owner == OWNER_SOURCE)
        source_set_playing(playing);
    else if (media_playing() != playing)
        player_play_pause();
    hs.automatic = 0;
}
/* The streaming page on top, which owns the playback keys: 3 Tidal, 4 a card app's source; 0
 * none. */
static int focus(void) {
    widget_t *top = window_manager_get_top_window(window_manager());
    const char *name = top ? widget_get_prop_str(top, "name", "") : "";
    return tk_str_start_with(name, "tidal_") ? 3 : !tk_strcmp(name, "sourcenp_page") ? 4 : 0;
}
int media_focused(void) { return focus() != 0; }
/* Stock's Bluetooth receive page is open (its init sets 2, its close 0): a phone plays to the Q2,
 * and the page, as the top window, sends Play/Pause, Previous and Next to the phone. */
int media_receiving(void) { return bt__recv_pageflag == 2; }
void media_key(unsigned key) {
    headset_manual();
    if (addon_game_audio()) { /* a card game with the sound: stock's player must not retake it;
                                 Play/Pause still pauses what plays (a source a phone resumed) */
        if (key == KEY_PLAY && media_playing()) media_set_playing(0);
        return;
    }
    /* a focused source that isn't running leaves them to the owner */
    int f = focus();
    if (f == 4 && source_media(key)) return;
    if (f != 3 && station_status())
        station_media(key);
    else if (f != 3 && source_status())
        source_media(key);
    else if (key == KEY_PLAY)
        player_play_pause();
    else if (check_forbid_play_no_headset(0)) /* Require Output: as stock's skip keys */
        ;
    else if (key == KEY_FWD_BTN)
        player_next_music();
    else if (key == KEY_BACK_BTN)
        player_prev_music();
}

/* The worker has a key or a new ear report for headset_poll: the UI loop's idle ends now
 * (loop_wake; up to a second, dark and quiet) and that pass takes it whatever the poll's own 100
 * ms pacing. Set after the key or the report is stored. */
static volatile int hs_woke;
static void headset_wake(void) {
    hs_woke = 1;
    loop_wake();
}

/* LibrePods' AAP Definitions: listening mode (control 0x0d) and battery components, which
 * can arrive separately and in either bud order. Publish only after checking the whole packet. */
int ringnav_aap_parse(const unsigned char *p, int n) {
    if (!p || n < 8 || p[0] != 4 || p[1] || p[2] != 4 || p[3] || p[5]) return 0;
    if (p[4] == 6 && n == 8 && p[6] <= 2 && p[7] <= 2) {
        hs.report = 4u | (p[6] == 0) | ((p[7] == 0) << 1);
        return 2;
    }
    airpods_t pods = { .word = __atomic_load_n(&hs.pods, __ATOMIC_RELAXED) };
    if (p[4] == 9 && n == 11 && p[6] == 0x0d && p[7] >= 1 && p[7] <= 4 && !p[8] && !p[9] && !p[10])
        pods.mode = p[7];
    else if (p[4] == 4 && p[6] <= 3 && n == 7 + 5 * p[6]) {
        for (int i = 7; i < n; i += 5) {
            int id = p[i], level = p[i + 2], status = p[i + 3];
            if ((id != 4 && id != 2 && id != 8) || p[i + 1] != 1 || p[i + 4] != 1) return 0;
            if (!status || status == 4) /* unknown or disconnected */
                level = -1;
            else if (level > 100 || (status != 1 && status != 2))
                return 0;
            pods.level[id == 4 ? 0 : id == 2 ? 1 : 2] = (unsigned char)(level + 1);
        }
    } else
        return 0;
    __atomic_store_n(&hs.pods, pods.word, __ATOMIC_RELAXED);
    return 1;
}
/* The worker alone writes the socket. The row follows the headset's reply, also sent for a
 * stem press, so a mode the headset refuses never looks selected. */
void headset_listen(int mode) {
    if (mode >= 1 && mode <= 4 && hs.linked && hs.airpods && hs.worker_generation == hs.generation)
        __atomic_store_n(&hs.request, mode, __ATOMIC_RELAXED);
}
static int wait_fd(int fd, int writing) {
    if (fd < 0 || fd >= 1024) return -1;
    unsigned set[32] = { 0 };
    long tv[2] = { 0, 200000 };
    set[fd / 32] = 1u << (fd % 32);
    return select(fd + 1, writing ? 0 : set, writing ? set : 0, 0, tv);
}
/* Up to 1 s for either fd (-1 for none) to read: bit 1 a, bit 2 b, -1 an error. */
static int wait_either(int a, int b) {
    if (a >= 1024 || b >= 1024) return -1;
    unsigned set[32] = { 0 };
    long tv[2] = { 1, 0 };
    if (a >= 0) set[a / 32] |= 1u << (a % 32);
    if (b >= 0) set[b / 32] |= 1u << (b % 32);
    int n = select((a > b ? a : b) + 1, set, 0, 0, tv);
    if (n <= 0) return n;
    return (a >= 0 && set[a / 32] >> (a % 32) & 1) | (b >= 0 && set[b / 32] >> (b % 32) & 1) << 1;
}
static int avrcp_open(void) {
    char path[32], name[80]; /* uinput's longest name, its NUL included (UINPUT_MAX_NAME_SIZE) */
    for (int i = 0; i < 32; ++i) {
        snprintf(path, sizeof path, "/dev/input/event%d", i);
        int fd = open(path, 0x80080); /* O_RDONLY | O_NONBLOCK | O_CLOEXEC, MIPS */
        if (fd < 0) continue;
        memset(name, 0, sizeof name);
        /* EVIOCGNAME(sizeof name): BlueZ keeps " (AVRCP)" at the end of a long name, which a
         * 64-byte read cut off, so a headset named past 55 characters never had its keys read */
        int got = ioctl(fd, 0x40504506u, name);
        name[sizeof name - 1] = 0;
        if (got > 0 && strstr(name, "(AVRCP)")) return fd;
        close(fd);
    }
    return -1;
}
static const unsigned char hello[16] = { 0, 0, 4, 0, 1, 0, 2, 0 };
static const unsigned char flags[14] = { 4, 0, 4, 0, 0x4d, 0, 0xd7 };
static const unsigned char notify[10] = { 4, 0, 4, 0, 0xf, 0, 255, 255, 255, 255 };
static int aap_open(const unsigned char *address, unsigned generation) {
    int aap = -1;
    if (hs.airpods && generation == hs.generation) {
        aap = socket(31, 5, 0);
        if (aap >= 0) {
            if (fcntl(aap, 4, 0x80) < 0) {
                close(aap);
                return -1;
            } /* F_SETFL, O_NONBLOCK: connect and send never block */
            int ready = connect(aap, address, 14) == 0;
            for (int i = 0; !ready && i < 5 && generation == hs.generation; ++i)
                if (wait_fd(aap, 1) > 0) {
                    int error = -1;
                    unsigned len = sizeof error;
                    ready = !getsockopt(aap, 0xffff, 0x1007, &error, &len) &&
                            !error; /* SOL_SOCKET, SO_ERROR */
                    break;
                }
            if (!ready || send(aap, hello, sizeof hello, 0x40) != sizeof hello ||
                send(aap, flags, sizeof flags, 0x40) != sizeof flags ||
                send(aap, notify, sizeof notify, 0x40) != sizeof notify)
                close(aap), aap = -1;
        }
    }
    return aap;
}
static void *headset_worker(void *arg) {
    unsigned generation = (unsigned)(long)arg;
    int aap = -1, input = -1, tries = 0;
    unsigned char address[14];
    memcpy(address, hs.address, sizeof address);
    while (generation == hs.generation) {
        /* A pass is up to 1 s. Retry throughout the connection, including late-created and
         * replaced uinput devices: each second for the first 10, then every 2 s; AACP every 5. */
        if (aap < 0 && hs.airpods) {
            __atomic_store_n(&hs.pods, 0, __ATOMIC_RELAXED);
            __atomic_store_n(&hs.request, 0, __ATOMIC_RELAXED);
            if (!(tries % 5)) aap = aap_open(address, generation);
        }
        if (aap >= 0 && generation == hs.generation) {
            unsigned mode = __atomic_exchange_n(&hs.request, 0, __ATOMIC_RELAXED);
            if (mode) {
                unsigned char command[11] = { 4, 0, 4, 0, 9, 0, 0x0d, (unsigned char)mode };
                send(aap, command, sizeof command, 0x40);
            }
        }
        if (input < 0 && (tries < 10 || !(tries % 2))) input = avrcp_open();
        if (aap < 0 && input < 0) {
            usleep(1000000); /* a stale worker exits at the loop head; headset_poll ignores it */
            ++tries;
            continue;
        }
        int ready = wait_either(aap, input);
        if (ready < 0) { /* which one: a closed fd shows as readable, so take each alone */
            if (aap >= 0 && wait_fd(aap, 0) < 0) close(aap), aap = -1;
            if (input >= 0 && wait_fd(input, 0) < 0) close(input), input = -1;
            ++tries;
            continue;
        }
        if (ready & 1) {
            unsigned char packet[256];
            /* Leave any reports past the 64th on the socket for the next select, so a busy
             * stream neither loses an ear report nor holds up the keys. */
            unsigned report = hs.report;
            for (int i = 0; i < 64 && generation == hs.generation; ++i) {
                int n = recv(aap, packet, sizeof packet, 0x40);
                if (n <= 0) {
                    if (!n || !i) close(aap), aap = -1; /* after data, EAGAIN ends the drain */
                    break;
                }
                if (generation != hs.generation) break;
                ringnav_aap_parse(packet, n);
            }
            if (hs.report != report) headset_wake();
        }
        if (ready & 2) {
            struct {
                unsigned sec, usec;
                unsigned short type, code;
                int value;
            } ev[8];
            int n = read(input, ev, sizeof ev);
            if (n <= 0)
                close(input), input = -1;
            else
                for (int i = 0; i < n / (int)sizeof ev[0] && generation == hs.generation; ++i)
                    if (ev[i].type == 1 && ev[i].value == 1 && hs.head - hs.tail < 16) {
                        hs.keys[hs.head % 16] = ev[i].code;
                        __sync_synchronize();
                        ++hs.head;
                        headset_wake();
                    }
        }
        ++tries;
    }
    if (input >= 0) close(input);
    if (aap >= 0) close(aap);
    __sync_synchronize();
    hs.running = 0;
    return 0;
}
static void headset_start(void) {
    char mac[64] = { 0 };
    int n = getBtLinkSize(), status = 0;
    if (n > 0) getBtLinkItem(n - 1, &status, mac);
    hs.airpods = 0;
    void *pairs = *(void *volatile *)0xa51cc0; /* stock pdeq_btpairlist */
    for (unsigned i = 0; pairs && i < deque_size(pairs) && i < 64; ++i) {
        const char *p = deque_at(pairs, i);
        if (p && !strcmp(p + 4, mac) && strstr(p + 0x24, "AirPods")) hs.airpods = 1;
    }
    memset(hs.address, 0, sizeof hs.address);
    hs.address[0] = 31;
    hs.address[2] = 1;
    hs.address[3] = 16;
    if (strlen(mac) != 17)
        hs.airpods = 0;
    else
        for (int i = 0; i < 6; ++i) {
            int hi = hex(mac[3 * i]), lo = hex(mac[3 * i + 1]);
            if (hi < 0 || lo < 0 || (i < 5 && mac[3 * i + 2] != ':')) hs.airpods = 0;
            hs.address[9 - i] = (unsigned char)(hi * 16 + lo);
        }
    hs.report = hs.head = hs.tail = 0;
    hs.pods = hs.request = 0;
    hs.known = hs.paused = 0;
    unsigned long tid;
    hs.worker_generation = hs.generation;
    hs.running = 1;
    if (pthread_create(&tid, 0, headset_worker, (void *)(long)hs.generation))
        hs.running = 0;
    else
        pthread_detach(tid);
}

/* A bud's report and the headset's own pause for it come in either order: this close, one event. */
#define EAR_KEY_MS 1500
/* Counts, not a bud mask: the report's bytes are the primary and secondary bud, which swap when
 * the primary leaves an ear, so a mask can miss the returning bud (one worn AirPod) or see a swap
 * as a removal. A worn bud coming out pauses, as on iOS; as many buds back as were worn resume. */
void headset_ears(unsigned report) {
    unsigned now = time_now_ms();
    int owner = media_owner();
    unsigned session = media_session();
    /* playing 1.5 s after the pause: started again since; sooner, the player is slow to say so */
    if (hs.paused && (hs.epoch != hs.paused_epoch || owner != hs.owner || session != hs.session ||
                      (media_playing() && now - hs.paused_at > 1500)))
        hs.paused = 0;
    if (report & 4) {
        int ears = report & 3, in = (ears & 1) + (ears >> 1), was = (hs.ears & 1) + (hs.ears >> 1);
        if (hs.known && in < was &&
            (media_playing() ||
             (hs.recent_owner == (unsigned)owner && hs.recent_session == session &&
              now - hs.recent_at < EAR_KEY_MS))) {
            if (!hs.paused) hs.want = was;
            hs.owner = owner;
            hs.session = session;
            hs.paused = 1;
            hs.paused_epoch = hs.epoch;
            hs.paused_at = now;
            if (media_playing()) media_set_playing(0);
        } else if (hs.known && hs.paused && in >= hs.want) {
            media_set_playing(1);
            hs.paused = 0;
        }
        hs.known = 1;
        hs.ears = ears;
    }
    if (hs.known && !hs.ears && media_playing())
        media_set_playing(0); /* hs.paused isn't set: a first report never grants auto-resume */
}
/* Resume on Connect off: a car can send PLAY as soon as A2DP comes up. Drop the first start
 * only, so the driver's next press works even inside the window. Keep the full window for
 * AirPods, which can send more than one start. A Play/Pause that pauses is never a start. */
#define CONNECT_HOLD_MS 5000
static int ignore_connect_play(int code, unsigned now) {
    if (!hs.ignore_play || now - hs.linked_at >= CONNECT_HOLD_MS || pod_value(POD_RESUME) ||
        (code == HK_PLAYPAUSE && media_playing()))
        return 0;
    hs.ignore_play = hs.airpods;
    return 1;
}
void headset_command(int code) {
    if (headset_button_test(code)) return;
    unsigned now = time_now_ms();
    if (hs.last_key == code && now - hs.last_at < 150) return;
    hs.last_key = code;
    hs.last_at = now;
    if (code == HK_NEXT || code == HK_PREVIOUS)
        media_key(code == HK_NEXT ? KEY_FWD_BTN : KEY_BACK_BTN);
    else if (code == HK_PLAYPAUSE) {
        if (hs.paused && now - hs.paused_at < EAR_KEY_MS) return;
        if (ignore_connect_play(code, now)) return;
        media_key(KEY_PLAY);
    } else if (code == HK_PAUSE || code == HK_PAUSECD || code == HK_STOP) {
        if (hs.paused && now - hs.paused_at < EAR_KEY_MS) return;
        headset_manual();
        if (media_playing()) {
            hs.recent_at = now;
            hs.recent_owner = media_owner();
            hs.recent_session = media_session();
            media_set_playing(0);
        }
    } else if (code == HK_PLAYCD || code == HK_PLAY) {
        if (hs.paused || ignore_connect_play(code, now))
            return; /* the ear count governs insertion */
        headset_manual();
        if (!hs.known || hs.ears) media_set_playing(1);
    }
}
/* The volume key of the Bluetooth device that is connected (bt_volume.c's level for each
 * device): BTV and its address's 12 digits, "" with none. */
void headset_volume_key(char *key) {
    char mac[32] = { 0 };
    *key = 0;
    if (!bt_connected(mac) || strlen(mac) != 17) return;
    memcpy(key, "BTV", 3);
    for (int i = 0; i < 6; ++i) key[3 + 2 * i] = mac[3 * i], key[4 + 2 * i] = mac[3 * i + 1];
    key[15] = 0;
}
/* EQ per Output's name for what plays (stock's config_bal_output and config_po_output: the jack
 * last plugged in; unplugging 4.4 mm leaves output 0, so a jack must be in to count). None, nothing
 * to hear: the EQ stays with its output until another takes over. */
static const char *eq_output_key(char *mac) {
    int way = mclGetOutputWay();
    if (way == 2) return "usb";
    if (way == 1) return bt_connected(mac) && strlen(mac) == 17 ? mac : 0;
    return g_headset_output == 1 && g_bal_status  ? "4.4mm"
           : g_headset_output == 0 && g_po_status ? "3.5mm"
                                                  : 0;
}
/* Crossfeed's output (docs/internals.md#crossfeed): Bluetooth, or a jack that is not Line Out, the
 * jack last plugged in (as eq_output_key names it) with it plugged in. */
int headset_headphones(void) {
    int way = mclGetOutputWay();
    if (way == 1) return 1;
    if (way != 0 || g_output_way == 1) return 0;
    return g_headset_output == 1 ? g_bal_status != 0 : g_headset_output == 0 && g_po_status != 0;
}
void headset_eq_poll(void) {
    unsigned now = time_now_ms();
    if (now - hs.eq_checked < 500) return;
    hs.eq_checked = now;
    crossfeed_sync(); /* the output it follows, at this poll too */
    night_listening_sync();
    if (!pod_value(POD_EQ_OUTPUT)) return;
    char mac[32] = { 0 };
    const char *key = eq_output_key(mac);
    if (key) eq_output(key);
}
void headset_poll(void) {
    pair_poll();
    unsigned now = time_now_ms();
    if (now - hs.checked < 100 && !hs_woke) return;
    hs.checked = now;
    hs_woke = 0;
    /* Direction 2 while A2DP comes up, then pageflag 1 when ready. Neither the request
     * nor its cancellation is a headset disconnect, even if we saw the link first. */
    int phone = headset_phone_link();
    if (!g_bluetoothflag || !bt_linkstatus) receive_phone = 0;
    int on = g_bluetoothflag && bt_linkstatus && !phone;
    if (on != hs.linked) {
        ++hs.generation;
        airpods_update((airpods_t){ 0 });
        headset_volume_reset();
        hs.known = hs.paused = hs.recent_owner = 0;
        hs.linked = on;
        hs.linked_at = now;
        hs.ignore_play = on;
        hs.last_key = 0; /* a new link's first key cannot be a repeat of the old one's */
        if (!on && !phone && hs.heard && media_playing()) media_set_playing(0);
    }
    bt_options_poll();
    if (!on) return;
    hs.heard = mclGetOutputWay() == 1 && !airplay_on();
    if (!hs.running) headset_start();
    if (hs.worker_generation != hs.generation) return;
    if (hs.airpods)
        airpods_update((airpods_t){ .word = __atomic_load_n(&hs.pods, __ATOMIC_RELAXED) });
    while (hs.tail != hs.head) {
        __sync_synchronize();
        int code = hs.keys[hs.tail % 16];
        ++hs.tail;
        headset_command(code);
    }
    /* Off Bluetooth, the next report back on it is a first one: it never resumes a pause. */
    if (hs.heard)
        headset_ears(hs.report);
    else
        hs.known = hs.paused = 0;
}
