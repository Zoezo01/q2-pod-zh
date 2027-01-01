#!/usr/bin/env python3
"""Native check of the actual Xing parser, including seek bounds and CRC frames, the ID3v2 TXXX decoder,
id3_gain's walk of a tag's frames, a FLAC's comments, mp3_seek's place and time, forced_eof_c's end of a song and mixer_volume's curve."""
from pathlib import Path
import subprocess
import tempfile

patch = Path(__file__).resolve().parents[1] / 'patch'
source, gapless = ((patch / name).read_text() for name in ('peq_player.c', 'mp3_gapless.c'))
def cut(*names, source=source): return ''.join(source[(s := source.index(n)):source.index('\n}\n', s) + 2] for n in names)
parser = cut('int mp3_toc(', 'unsigned id3_txxx(', 'static unsigned flac_u32(', 'unsigned flac_comments(')
# id3_gain's world: the stream's fd reads tag[], and the stock calls (the vendor's walker, av_dict_set,
# av_dict_free, ff_replaygain_export) only note what they are given.
world = r'''
#include <assert.h>
#define AT(p, o, type) (*(type *)((char *)(p) + (o)))
static unsigned char tag[8192];
static long long tag_len, fd_at;
static unsigned tag_n, seeks, kept, exports;
static char pairs[4][2][32];
static long long fd_seek(int fd, long long off, int whence) {
    assert(fd == 3 && ++seeks < 64); /* a walk that has stopped moving ends here, not in a hang */
    return fd_at = whence ? fd_at + off : off;
}
static int fd_read(int fd, void *to, unsigned n) {
    long long left = fd_at < tag_len ? tag_len - fd_at : 0;
    if (n > left) n = left;
    memcpy(to, tag + fd_at, n);
    fd_at += n;
    return n;
}
static void stock_walker(void *s, int size) {}
static int dict_set(void **d, const char *key, const char *value, int flags) {
    assert(kept < 4);
    strcpy(pairs[kept][0], key);
    strcpy(pairs[kept++][1], value);
    *d = pairs;
    return 0;
}
static void dict_free(void **d) { *d = 0; }
static int export_gains(void *st, void *d) { exports++; return 0; }
#define lseek64 fd_seek
#define read fd_read
#define STOCK_ID3 stock_walker
#define AV_DICT_SET dict_set
#define AV_DICT_FREE dict_free
#define RG_EXPORT export_gains
'''
walker = cut('unsigned id3_int(', 'void id3_gain(')
# mp3_seek's and forced_eof_c's: stock's seek notes what it is given and sets a time of its own, as stock does.
player = r'''
static struct { int n, flags, start; float to; } sought;
static int hr_mp3_seek, dsd_file, full;
static void stock_seek(void *d, float to, float delay, int flags) {
    assert(delay == 0.25f);
    sought.n++, sought.to = to, sought.flags = flags;
    AT(AT(d, 0xc70, void *), 8, double) = 999;
}
static void mp3_gapless_seek(void *d, int at_start) { sought.start = at_start; }
typedef struct { int unused; } af_stream;
static void mixer_full(af_stream *s) { full++; }
static float soft_gain;
#define STOCK_SEEK stock_seek
#define HR_MP3_SEEK hr_mp3_seek
#define DSD_FILE dsd_file
#define AUDIO_DEMUXER 0x8a1230u
''' + ''.join(gapless[(s := gapless.index(n)):gapless.index(';\n', s) + 2] for n in ('const unsigned short mp3_rates', 'const unsigned short mp3_kbps')) \
    + cut('unsigned mp3_frame_bytes(', source=gapless) \
    + cut('void mp3_seek(', 'static int frames_follow(', 'int forced_eof_c(', 'int mixer_volume(').replace('*(const float *)0xafaf44u', '20.0f')
check = r'''
#include <assert.h>
#include <math.h>
#include <string.h>
static void begin(int v) { memset(tag, 0, sizeof tag); memcpy(tag, "ID3", 3); tag[3] = v; tag_n = 10; }
static void add(const char *id, unsigned size, const void *body, unsigned n) { /* a frame, its size as its version writes it */
    unsigned char *o = tag + tag_n;
    memcpy(o, id, 4);
    for (int i = 0; i < 4; i++) o[4 + i] = tag[3] == 4 ? size >> (21 - 7 * i) & 127 : size >> (24 - 8 * i);
    memcpy(o + 10, body, n);
    tag_n += 10 + n;
}
static void walk(unsigned pad) { /* id3_gain on the tag, pad zero bytes after its frames; the fd is put back */
    long long stream[16] = {0};
    unsigned size = tag_n - 10 + pad;
    for (int i = 0; i < 4; i++) tag[6 + i] = size >> (21 - 7 * i) & 127;
    AT(stream, 0x14, int) = 3;
    AT(stream, 0x30, long long) = 10; /* MPlayer has read the tag's header */
    tag_len = tag_n + pad, fd_at = 1234, seeks = kept = exports = 0;
    id3_gain(stream, size);
    assert(fd_at == 1234 && exports == 1);
}
/* An MP3's demuxer at now seconds: its frames from tag[100] on, the stream's fd at 1234. */
static long long demuxer[0x190], stream[4], priv[2];
static void song(const unsigned char *head, unsigned n, double now) {
    memset(tag, 0, sizeof tag);
    memcpy(tag + 100, head, n);
    AT(stream, 0x14, int) = 3;
    AT(demuxer, 0, unsigned) = AUDIO_DEMUXER;
    AT(demuxer, 0x10, long long) = 100, AT(demuxer, 0x18, long long) = 1000100;
    AT(demuxer, 0x20, void *) = stream, AT(demuxer, 0xc70, void *) = priv;
    AT(priv, 0, int) = 1, AT(priv, 8, double) = now;
    tag_len = sizeof tag, fd_at = 1234, seeks = 0, sought.n = 0, sought.start = -1;
}
static double seek_to(float to, int flags) { /* where the player says it is after it */
    mp3_seek(demuxer, to, 0.25f, flags);
    assert(sought.n == 1 && fd_at == 1234);
    return AT(priv, 8, double);
}
static void seek_check(unsigned char *h, unsigned n, double length) { /* h: a frame with a Xing table */
    static const struct { float to; int flags; double at; } seeks_to[] = {
        { 60, 1, 60 }, { 10, 0, 40 }, { -10, 0, 20 }, { -100, 0, 0 }, { 0, 1, 0 }, { 1e6f, 1, -1 }, { 1e6f, 0, -1 } };
    double frac, whole;
    for (unsigned i = 0; i < sizeof seeks_to / sizeof *seeks_to; i++) {
        double at = seeks_to[i].at < 0 ? length : seeks_to[i].at;
        song(h, n, 30);
        assert(seek_to(seeks_to[i].to, seeks_to[i].flags) == at); /* its time is the second asked for, not stock's guess */
        assert(mp3_toc(h, n, at, &frac, &whole) && sought.to == (float)frac && sought.flags == 3); /* its place the table's */
        assert(sought.start == (at == 0));
    }
    /* stock's own seek, as it was asked: by a fraction, a file stock has walked, one of a constant bitrate, another format */
    for (int i = 0; i < 4; i++) {
        song(h, n, 30);
        if (i == 1) hr_mp3_seek = 1;
        if (i == 2) memcpy(tag + 100 + 36, "Info", 4);
        if (i == 3) AT(priv, 0, int) = 2;
        assert(seek_to(0.5f, i ? 1 : 3) == 999 && sought.to == 0.5f && sought.flags == (i ? 1 : 3));
        assert(sought.start == (i == 3 ? -1 : 0));
        hr_mp3_seek = 0;
    }
}
/* A song counted at 10 s (383 frames), the player at pos seconds, junk with a false sync in it at the file's cursor or,
 * when real, frames. */
static int ends(int pos, int real, long long left, const char *header) {
    static void *mp[6];
    static unsigned char h[64] = { 0xff, 0xfb, 0x90, 0 };
    AT(mp, 0x28, void *) = demuxer;
    memcpy(h + 36, header, 4);
    h[43] = 1, h[46] = 383 >> 8, h[47] = 383 & 255;
    song(h, sizeof h, 0);
    for (unsigned i = 200; i < sizeof tag; i++) tag[i] = i * 37 | 1;
    for (unsigned i = 1300; i + 4 <= sizeof tag; i += real ? 417 : sizeof tag) memcpy(tag + i, h, 4);
    tag_len = 1234 + left;
    int end = forced_eof_c((char *)mp, pos);
    assert(fd_at == 1234); /* asked once a pass: the player reads on where it was */
    return end;
}
static void end_check(void) {
    for (int xing = 0; xing < 2; xing++) {
        const char *header = xing ? "Xing" : "Info";
        assert(!ends(11, 0, 4096, header) && ends(12, 0, 4096, header)); /* over a second past its count */
        assert(!ends(12, 1, 4096, header) && !ends(600, 1, 4096, header)); /* joined files play on */
        assert(!ends(12, 0, 4095, header)); /* the file's own end is near */
    }
    assert(!ends(12, 0, 4096, "LAME")); /* no count: any length is a guess */
    dsd_file = 1;
    assert(ends(0, 1, 4096, "Xing"));
    dsd_file = 0;
}
static void volume_check(void) { /* the player's own volume, a level for each side: Balance's two may be on either side of 50 */
    for (int l = 0; l <= 100; l++)
        for (int r = 0; r <= 100; r++) {
            float level[2] = { l, r }, gain[8];
            int own = mixer_volume(0, level, gain);
            assert(own == !(l == 100 && r == 100) && full == !own);
            full = 0;
            if (!own) continue;
            for (int i = 0; i < 2; i++) {
                float v = level[i];
                assert(fabsf(gain[i] - (v < 50 ? 0.002f * v : 0.1f + 0.018f * (v - 50))) < 1e-6f);
            }
            assert(soft_gain == fmaxf(gain[0], gain[1]));
        }
}
int main(void) {
    unsigned char h[192] = {0xff, 0xfb, 0x90, 0};
    memcpy(h + 36, "Xing\0\0\0\x07", 8);
    h[46] = 0x10; /* 4096 frames */
    for (int i = 0; i < 100; i++) h[52+i] = i * 2;
    double frac, length;
    assert(mp3_toc(h, sizeof h, 0, &frac, &length) && frac == 0);
    assert(mp3_toc(h, sizeof h, -1, &frac, &length) && frac == 0);
    assert(mp3_toc(h, sizeof h, length * 2, &frac, &length) && frac == 1);
    assert(!mp3_toc(h, sizeof h, NAN, &frac, &length));
    assert(!mp3_toc(h, sizeof h, INFINITY, &frac, &length));
    assert(mp3_toc(h, sizeof h, length / 2, &frac, &length));
    double half = frac;
    seek_check(h, sizeof h, length);
    end_check();
    volume_check();
    memmove(h + 38, h + 36, 116);
    h[1] &= ~1; /* CRC after the MPEG header */
    assert(mp3_toc(h, sizeof h, length / 2, &frac, &length) && frac == half);
    for (unsigned n = 0; n < 154; n++)
        assert(!mp3_toc(h, n, 0, &frac, &length));

    char t[64];
    static const unsigned char latin[] = "\0REPLAYGAIN_TRACK_GAIN\0-6.50 dB";
    assert(id3_txxx(latin, sizeof latin - 1, t, sizeof t) == 30 && !strcmp(t, "REPLAYGAIN_TRACK_GAIN") &&
           !strcmp(t + 22, "-6.50 dB"));
    static const unsigned char le[] = {1, 0xff, 0xfe, 'K', 0, 0, 0, 0xff, 0xfe, '-', 0, '1', 0, 0xe9, 0};
    assert(id3_txxx(le, sizeof le, t, sizeof t) == 5 && !memcmp(t, "K\0-1?", 6));
    static const unsigned char be[] = {1, 0xfe, 0xff, 0, 'K', 0, 0, 0, '2'}, be2[] = {2, 0, 'K', 0, 0, 0, '2'};
    assert(id3_txxx(be, sizeof be, t, sizeof t) == 3 && !memcmp(t, "K\0002", 4));
    assert(id3_txxx(be2, sizeof be2, t, sizeof t) == 3 && !memcmp(t, "K\0002", 4));
    assert(id3_txxx(latin, sizeof latin - 1, t, 4) == 3 && !strcmp(t, "REP"));
    assert(!id3_txxx(latin, 0, t, sizeof t) && !id3_txxx((const unsigned char *)"\4x", 2, t, sizeof t));

    /* flac_comments counts the comments whole in the block, at every place it can be cut. What follows the cut is zeros,
     * which read as empty comments, so a read past the end counts too many. */
    static const char block[] = "\5\0\0\0maker" "\5\0\0\0" "\3\0\0\0A=b" "\0\0\0\0" "\1\0\0\0C" "\2\0\0\0D=";
    static const unsigned ends[] = {20, 24, 29, 35}; /* past each of the four: it says five */
    unsigned char room[64];
    for (unsigned cut = 0; cut < sizeof block; cut++) {
        unsigned whole = 0;
        for (unsigned i = 0; i < 4; i++) whole += cut >= ends[i];
        memset(room, 0, sizeof room), memcpy(room, block, cut);
        assert(flac_comments(room, room + cut) == whole);
    }
    /* one byte more than there is, and lengths that wrap a sum: the maker's, then the first comment's */
    static const unsigned lengths[] = {25, 0x7ffffff0, 0xfffffff8, 0xffffffff};
    memset(room, 0, sizeof room), room[4] = 9;
    assert(flac_comments(room, room + 32) == 6); /* it says nine, and six empty ones fit */
    for (unsigned i = 0; i < 4; i++) {
        memcpy(room, lengths + i, 4);
        assert(!flac_comments(room, room + 32));
        memset(room, 0, 4), memcpy(room + 8, lengths + i, 4);
        assert(!flac_comments(room, room + 36));
        memset(room + 8, 0, 4);
    }
    room[8] = 24; /* all there is */
    assert(flac_comments(room, room + 36) == 1);

    /* id3_gain's walk: every TXXX of a tag reaches the dictionary, in 2.3 and 2.4, past an extended header */
    static const char peak[] = "\0REPLAYGAIN_TRACK_PEAK\0" "0.988123", long_comment[200] = "\3eng";
    begin(3);
    add("TIT2", 5, "\0Song", 5), add("TXXX", sizeof latin - 1, latin, sizeof latin - 1), add("TXXX", sizeof peak - 1, peak, sizeof peak - 1);
    walk(64);
    assert(kept == 2 && !strcmp(pairs[0][0], "REPLAYGAIN_TRACK_GAIN") && !strcmp(pairs[0][1], "-6.50 dB") &&
           !strcmp(pairs[1][0], "REPLAYGAIN_TRACK_PEAK") && !strcmp(pairs[1][1], "0.988123"));
    begin(4); /* 2.4 writes 200 as 00 00 01 48: read plainly, the walk would step past the TXXX */
    add("COMM", sizeof long_comment, long_comment, sizeof long_comment), add("TXXX", sizeof latin - 1, latin, sizeof latin - 1);
    walk(64);
    assert(kept == 1 && !strcmp(pairs[0][1], "-6.50 dB"));
    begin(3);
    tag[5] = 0x40; /* 2.3's extended header: its size, 6, then that many bytes */
    tag[13] = 6, tag_n = 20;
    add("TXXX", sizeof latin - 1, latin, sizeof latin - 1);
    walk(64);
    assert(kept == 1 && !strcmp(pairs[0][1], "-6.50 dB"));

    /* a TXXX id3_txxx refuses (encoding byte 4) adds no pair */
    begin(3);
    add("TXXX", sizeof latin - 1, latin, sizeof latin - 1), add("TXXX", 4, "\4abc", 4);
    walk(64);
    assert(kept == 1 && !strcmp(pairs[0][0], "REPLAYGAIN_TRACK_GAIN"));

    /* A 2.3 frame's size is 32 bits, and 0xfffffff6 with its 10-byte header is 0 in 32: the walk read that
     * frame for ever. It ends there now, with what came before it; fd_seek's count stops a walk that doesn't. */
    begin(3);
    add("TXXX", sizeof latin - 1, latin, sizeof latin - 1), add("PRIV", 0xfffffff6u, "", 0), add("TXXX", sizeof peak - 1, peak, sizeof peak - 1);
    walk(64);
    assert(kept == 1 && !strcmp(pairs[0][1], "-6.50 dB"));
    begin(3);
    add("PRIV", 0xfffffff6u, "", 0);
    walk(0); /* the whole tag is that frame's header: 20 bytes */
    assert(!kept);
    begin(3);
    memset(tag + 10, 0xff, 1500), tag_n = 1510; /* any 10 of these read as a frame of size 0xffffffff: 9 bytes a step, in 32 bits */
    walk(0);
    assert(!kept && seeks == 4); /* the fd's place, the tag, that one frame, the fd's place again */
    return 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    src, exe = Path(tmp) / 'mp3.c', Path(tmp) / 'mp3'
    src.write_text('#include <string.h>\n' + parser + world + walker + player + check)
    subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter', '-fsanitize=undefined', '-fno-sanitize-recover=undefined',
                    str(src), '-lm', '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
print('Xing seek bounds, nonfinite input, CRC and truncated headers; TXXX encodings; the ID3v2 frame walk; seeks, early ends and Balance: OK')
