/* bluetoothd, GetItemAttributes on the browsing channel. Stock answers Now Playing
 * from a second copy of the tags. Use the same player and formatter as the control
 * channel. Like stock, accept the current item with a zero UID. */
typedef unsigned char byte;
typedef void *(*prepend_fn)(void *, unsigned);
typedef void (*free_fn)(void *);
typedef void *(*pack_fn)(void *, void *, byte *, unsigned short *, unsigned short *);

void btitem(void *session, byte *p, unsigned transaction, unsigned bytes) {
    unsigned entry;
    __asm__ volatile("move %0, $25" : "=r"(entry)); /* dispatcher calls through t9 */
    unsigned base = entry - 0x3bf74;
    unsigned error = 1;
    if (bytes < 15 || bytes != 3u + p[1] * 256u + p[2] || p[3] != 3 || bytes != 15u + 4u * p[14])
        goto reject;
    unsigned minimum = 8 + (bytes == 15); /* omit empty fields only in an all-fields reply */
    unsigned want = p[14] ? 0 : 0xfe;
    for (unsigned i = 15; i < bytes; i += 4)
        if (!(p[i] | p[i + 1] | p[i + 2]) && p[i + 3] < 8) want |= 1u << p[i + 3];

    if (!(want & 0xfe)) goto reject; /* no recognized attribute */

    error = 3;
    byte *avctp = ((byte **)session)[1];
    void **target = ((void ***)session)[3];
    if (!avctp || !target || !*target) goto reject;
    byte *channel = *(byte **)(avctp + 0x24);
    if (!channel) goto reject;
    unsigned mtu = *(unsigned short *)(channel + 0x12);

    prepend_fn prepend = *(prepend_fn *)(base + 0x137570);
    free_fn release = *(free_fn *)(base + 0x1378a0);
    pack_fn pack = (pack_fn)(base + 0x36f38);
    unsigned used = 5, count = 0;
    for (unsigned id = 1; id <= 7; id++) {
        if (!(want & (1u << id))) continue;
        /* The formatter consumes a GList. Keep its 502-byte continuation buffer
         * private and send only whole attributes within the peer's MTU. */
        byte field[502];
        unsigned short n = 0, offset = 0;
        void *rest = pack(*target, prepend(0, id), field, &n, &offset);
        if (rest) {
            release(rest);
            continue;
        }
        /* Explicit requests can clear a cached field with an empty UTF-8 value. */
        if (n < minimum || used + n + 3 > mtu) continue;
        for (unsigned j = 0; j < n; j++) p[used++] = field[j];
        count++;
    }
    if (count) {
        p[1] = (byte)((used - 3) >> 8);
        p[2] = (byte)(used - 3);
        p[3] = 4;
        p[4] = (byte)count;
        return;
    }
reject:
    p[1] = 0;
    p[2] = 1;
    p[3] = (byte)error;
}
