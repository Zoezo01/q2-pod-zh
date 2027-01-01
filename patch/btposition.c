/* V1.39 bluetoothd target. The GLib loop owns at most one source per
 * controller, from RegisterNotification until CHANGED, reset or teardown. */
typedef unsigned char byte;
typedef unsigned word;
typedef int (*handler)(byte *, byte *, word);
typedef int (*send_fn)(void *, word, word, word, byte *, word);
typedef word (*add_fn)(word, int (*)(byte *), byte *);
typedef int (*remove_fn)(word);

struct position {
    word timer, base, interval, start, event;
};

static inline __attribute__((always_inline)) word load(const byte *p) {
    return (word)p[0] << 24 | (word)p[1] << 16 | (word)p[2] << 8 | p[3];
}

static inline __attribute__((always_inline)) void store(byte *p, word v) {
    p[0] = v >> 24;
    p[1] = (byte)(v >> 16);
    p[2] = (byte)(v >> 8);
    p[3] = (byte)(v);
}

/* p's timeout, if one waits: g_source_remove through the daemon's GOT. */
static inline __attribute__((always_inline)) void cancel(word base, const struct position *p) {
    if (p->timer) (*(remove_fn *)(base + 0x137604))(p->timer);
}

/* Ask the same live player as GetPlayStatus. Stock reports zero without a player. */
static inline __attribute__((always_inline)) word current(word base, byte *session, byte *status) {
    byte reply[16];
    reply[5] = reply[6] = 0;
    byte **target = *(byte ***)(session + 12);
    if (!target || !*target || ((handler)(base + 0x37324))(session, reply, 0) != 12) {
        *status = 0;
        return ~0u;
    }
    *status = reply[15];
    return load(reply + 11);
}

/* Re-arm a single GLib source. A player event interrupts a distant deadline.
 * Defer the read until the stock dispatch has finished updating the player. */
static inline __attribute__((always_inline)) void arm(struct position *p, byte *session, word ms) {
    cancel(p->base, p);
    p->timer =
        (*(add_fn *)(p->base + 0x13749c))(ms, (int (*)(byte *))(p->base + 0x140500), session);
}

__attribute__((section(".change"))) void change(byte *session, word event) {
    struct position *p = (void *)(session + 0x44);
    if (!(session[0x2e] & 32) || !p->interval || event > 5 || !event) return;
    if (event == 5) {
        /* Stock rejects the old label on player reset. Even if that send fails,
         * never answer it from the replacement player. */
        cancel(p->base, p);
        p->timer = p->interval = 0;
    } else if (!p->event) {
        /* Stock reports a seek as a status change.
         * Status, track and either boundary all need the position after dispatch. */
        arm(p, session, 50);
        p->event = 1;
    }
}

/* Both the disconnect tail call and the adapter's g_slist_free_full callback
 * release a session here. Cancel its timeout before passing it to g_free. */
__attribute__((section(".disconnect"))) void disconnect(byte *session) {
    word entry;
    __asm__ volatile("move %0, $25" : "=r"(entry));
    word base = entry - 0x140000;
    struct position *p = (void *)(session + 0x44);
    cancel(base, p);
    (*(void (**)(void *))(base + 0x1379d0))(session);
}

__attribute__((section(".subscribe"))) int subscribe(byte *session, byte *packet, word label) {
    word entry;
    __asm__ volatile("move %0, $25" : "=r"(entry));
    word base = entry - 0x140100;
    if (packet[5] || packet[6] != 5 || packet[7] != 5 || !(session[0x2c] & 32))
        return ((handler)(base + 0x38c14))(session, packet, label);

    struct position *p = (void *)(session + 0x44);
    word seconds = load(packet + 8);
    if (!seconds) {
        packet[6] = packet[7] = 1; /* invalid parameter */
        return 10;
    }
    /* Re-registration replaces the saved label and baseline, never adds a second source. */
    cancel(base, p);
    p->base = base;
    p->timer = p->event = 0;
    byte status;
    p->start = current(base, session, &status);
    p->interval = seconds > ~0u / 1000 ? ~0u : seconds * 1000;
    if (status == 1 && p->start != ~0u) arm(p, session, p->interval);
    /* Stock clears this bit and rejects the original label on addressed-player reset. */
    session[0x36] = (byte)label;
    session[0x2e] |= 32;
    store(packet + 8, p->start);
    return 15; /* interim */
}

__attribute__((section(".tick"))) int tick(byte *session) {
    struct position *p = (void *)(session + 0x44);
    p->timer = 0;
    if (!(session[0x2e] & 32)) return 0;
    byte status;
    word now = current(p->base, session, &status);
    word distance = now > p->start ? now - p->start : p->start - now;
    if (!p->event && distance < p->interval) {
        if (status == 1 && now != ~0u) arm(p, session, p->interval - distance);
        return 0;
    }
    p->event = 0;
    send_fn send = (send_fn)(p->base + 0x351f0);
    byte response[12];
    store(response, 0x00195831);
    store(response + 4, 0x00000505);
    store(response + 8, now);
    /* As in stock, leave the subscription for the next player event on failure. */
    if (send(*(void **)(session + 4), session[0x36], 13, 9, response, sizeof response) >= 0)
        session[0x2e] &= (byte)~32u;
    return 0;
}

/* What another player says of its song (tools/build.py patch_avrcp). Of count attributes, how many
 * lie in the room bytes that came: 8 of header, the value's length in the last two, then the value,
 * cut to what came when the last one is longer. */
static inline __attribute__((always_inline)) byte whole(byte *p, word room, word count) {
    for (word n = 0; n < count; n++) {
        if (room < 8) return (byte)n;
        room -= 8;
        word length = (word)p[6] << 8 | p[7];
        if (length > room) {
            length = room;
            p[6] = (byte)(length >> 8);
            p[7] = (byte)length;
        }
        room -= length;
        p += 8 + length;
    }
    return (byte)count;
}

/* The answers to GetElementAttributes and, on the browsing channel, GetItemAttributes, before
 * stock's own handlers (0x3ba14 and 0x3b90c), which took the count and each length as they were
 * told. */
__attribute__((section(".elements"))) int elements(void *link, word code, word unit, word label,
                                                   byte *packet, word size, void *session) {
    word entry;
    __asm__ volatile("move %0, $25" : "=r"(entry));
    if (code != 10) { /* rejected, or no answer: stock reads nothing */
        if (!packet || size < 8) return 0;
        packet[7] = whole(packet + 8, size - 8, packet[7]);
    }
    return ((int (*)(void *, word, word, word, byte *, word, void *))(entry - 0x140d00 + 0x3ba14))(
        link, code, unit, label, packet, size, session);
}

__attribute__((section(".items"))) int items(void *link, byte *packet, word size, void *session) {
    word entry;
    __asm__ volatile("move %0, $25" : "=r"(entry));
    if (size < 5)
        packet = 0; /* as no answer: stock asks on the control channel */
    else if (packet && packet[3] == 4)
        packet[4] = whole(packet + 5, size - 5, packet[4]);
    return ((int (*)(void *, byte *, word, void *))(entry - 0x140f00 + 0x3b90c))(link, packet, size,
                                                                                 session);
}
