/* Q2SPOT/1 (docs/librespot.md), the card apps' page protocol (addon.c) and secrets.c's: the
 * framing, the one-connection exchange, and the key=value status files and datagram sockets the
 * apps share with Q2 Pod. */
#include "offsets.inc"
#include "peq.h"
#ifndef PEQ_HOST
#include "stock.h"
#endif

/* s into out (size bytes) with %, tab, LF and CR as %25, %09, %0A and %0D (Q2SPOT/1,
 * docs/librespot.md); its length, or -1 when it doesn't fit. */
int spot_escape(const char *s, char *out, unsigned size) {
    unsigned k = 0;
    for (; *s; ++s) {
        unsigned char c = (unsigned char)*s;
        int esc = c == '%' || c == '\t' || c == '\n' || c == '\r';
        if (k + (esc ? 3u : 1u) >= size) return -1;
        if (esc)
            out[k++] = '%', out[k++] = "0123456789ABCDEF"[c >> 4],
            out[k++] = "0123456789ABCDEF"[c & 15];
        else
            out[k++] = (char)c;
    }
    if (k >= size) return -1;
    out[k] = 0;
    return (int)k;
}

/* "\t" and s escaped appended to out (size bytes); 0 when it doesn't fit. */
int spot_put(char *out, unsigned size, const char *s) {
    unsigned k = strlen(out);
    return k + 1 < size && (out[k] = '\t', spot_escape(s, out + k + 1, size - k - 1) >= 0);
}

int hex(char c) {
    return c >= '0' && c <= '9'                 ? c - '0'
           : (c | 32) >= 'a' && (c | 32) <= 'f' ? (c | 32) - 'a' + 10
                                                : -1;
}

/* A Q2SPOT/1 reply in buf (len bytes, a NUL after them) cut in place: f the header's 4 fields, then
 * each row's 6, unescaped. The rows' count; -1 when it is malformed (a bad escape, a NUL, a line of
 * the wrong width) or holds more than max rows. */
int spot_reply(char *buf, unsigned len, char **f, int max) {
    char *s = buf + 9, *end = buf + len;
    int k = 0;
    if (len < 9 || memcmp(buf, "Q2SPOT/1\n", 9) || strlen(buf) != len) return -1;
    while (s < end) {
        int width = k ? 6 : 4, got = 0;
        if (k + width > 4 + 6 * max) return -1;
        for (char c = 0; c != '\n';) {
            char *o = s;
            if (got == width) return -1;
            f[k + got++] = s;
            for (; s < end && *s != '\t' && *s != '\n'; ++o) {
                int v = *s != '%' ? (unsigned char)*s
                        : s + 2 < end && hex(s[1]) >= 0 && hex(s[2]) >= 0
                            ? hex(s[1]) << 4 | hex(s[2])
                            : 0;
                if (!v) return -1;      /* a NUL would cut the field */
                s += *s == '%' ? 3 : 1; /* before o, which may be s, is written */
                *o = (char)v;
            }
            c = s < end ? *s++ : '\n';
            *o = 0;
        }
        if (got != width) return -1;
        k += width;
    }
    return k ? (k - 4) / 6 : -1;
}

#ifndef PEQ_HOST

/* c to the datagram socket at path, *sock opened on first use. */
int dgram_send(int *sock, const char *path, const char *c, unsigned n) {
    if (*sock <= 0) *sock = socket(1, 1, 0); /* AF_UNIX, SOCK_DGRAM (MIPS numbering) */
    struct unix_addr to = { 1, { 0 } };
    memcpy(to.path, path, strlen(path) + 1);
    return sendto(*sock, c, n, 0x40, &to, sizeof to); /* MSG_DONTWAIT */
}

/* The value of key in raw into out (n bytes), "" without one. */
void field(const char *raw, const char *key, char *out, unsigned n) {
    char k[16];
    tk_snprintf(k, sizeof k, "\n%s=", key);
    const char *v = strstr(raw, k), *e;
    unsigned len = 0;
    if (v)
        for (v += strlen(k), e = v; *e && *e != '\n' && len + 1 < n; ++e) ++len;
    while (len && ((unsigned char)v[len] & 0xc0) == 0x80) --len;
    if (len) memcpy(out, v, len);
    out[len] = 0;
}

unsigned long long number(const char *raw, const char *key) {
    char v[24];
    unsigned long long x = 0;
    field(raw, key, v, sizeof v);
    for (const char *c = v; *c >= '0' && *c <= '9'; ++c) x = x * 10 + (unsigned)(*c - '0');
    return x;
}

/* path's bytes into raw behind a '\n', as field() reads; their count, 0 for no file. */
unsigned state_read(const char *path, char *raw, unsigned size) {
    void *f = fopen(path, "rb");
    unsigned n = f ? fread(raw + 1, 1, size - 2, f) : 0;
    if (f) fclose(f);
    raw[0] = '\n';
    raw[n + 1] = 0;
    return n;
}

/* A pid file's pid: its one decimal number, spaces, tabs and newlines around it allowed, above 1;
 * else 0 (no file, a sign, a second word, 0, 1, 10,000,000 or more). The file is an app's, a
 * non-root user's, and root's kill takes this int, never its words. */
int pid_of(const char *path) {
    char raw[24];
    int p = 0;
    state_read(path, raw, sizeof raw);
    const char *c = raw;
    while (*c == ' ' || *c == '\t' || *c == '\n') ++c;
    const char *d = c;
    for (; *c >= '0' && *c <= '9' && p < 10000000; ++c) p = p * 10 + *c - '0';
    while (*c == ' ' || *c == '\t' || *c == '\n') ++c;
    return c == d || *c || p < 2 || p >= 10000000 ? 0 : p;
}

/* shutdown(fd, SHUT_WR): demo imports no shutdown(), so the o32 syscall itself. */
__asm__(".globl spot_shut\nspot_shut:\nli $a1, 1\nli $v0, 4182\nsyscall\njr $ra\n");
void spot_shut(int fd);

/* One Q2SPOT/1 connection to the socket at path (addon.c's worker, secrets.c): buf's len
 * bytes written, shut for writing, and the reply read into buf from *n to EOF, failing past max
 * bytes, within wait_ms, 100 ms at a time so a cancel is joined at once. 0 (SPOT_OK) at EOF,
 * SPOT_NOSOCK with no connection, else SPOT_FAIL. */
int spot_exchange(const char *path, unsigned wait_ms, unsigned max, char *buf, unsigned len,
                  unsigned *n, volatile int *cancel) {
    struct unix_addr to = { 1, { 0 } };
    tk_snprintf(to.path, sizeof to.path, "%s", path);
    unsigned long long end = now_ms() + wait_ms;
    unsigned sent = 0;
    int fd = socket(1, 2, 0), k = 1, fail = SPOT_NOSOCK; /* AF_UNIX, SOCK_STREAM (MIPS numbering) */
    if (fd >= 0 && fd < 1024 && !fcntl(fd, 4, 0x80) &&
        !connect(fd, &to, sizeof to)) { /* F_SETFL, O_NONBLOCK (MIPS) */
        fail = SPOT_FAIL;
        while (!*cancel && now_ms() < end) {
            unsigned set[32] = { 0 }; /* fd_set */
            int tv[2] = { 0, 100000 };
            set[fd / 32] = 1u << fd % 32;
            int writing = sent < len;
            if ((k = select(fd + 1, writing ? 0 : set, writing ? set : 0, 0, tv)) <= 0) {
                if (k) break; /* not a timeout */
                continue;
            }
            if (writing) {
                k = send(fd, buf + sent, len - sent, 0x4000); /* MSG_NOSIGNAL */
                if (k <= 0) break;
                if ((sent += (unsigned)k) == len) spot_shut(fd);
                continue;
            }
            if ((k = recv(fd, buf + *n, max + 1 - *n, 0)) <= 0 || (*n += (unsigned)k) > max) {
                fail = k ? SPOT_FAIL : SPOT_OK;
                break;
            }
        }
    }
    if (fd >= 0) close(fd);
    return fail;
}

#endif
