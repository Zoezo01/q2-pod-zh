#!/usr/bin/env python3
"""Gapless parser and streaming PCM: synthetic boundaries and real LAME/FFmpeg files.
Requires host cc, ffmpeg, lame and libavcodec/libavutil/libmad development files.
No audio hardware or downloaded fixtures.
"""
import ctypes as C
from pathlib import Path
import random
import struct
import subprocess
import tempfile
import wave

ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    return subprocess.check_output(args, stderr=subprocess.PIPE)


def cut(name, *functions):
    """Keep diagnostics and gcov counts on the player's source lines."""
    path = ROOT/'patch'/name
    source, parts = path.read_text(), []
    for function in functions:
        start = source.index(function)
        line = source.count('\n', 0, start) + 1
        parts.append(f'#line {line} "{path}"\n' + source[start:source.index('\n}\n', start) + 3])
    return ''.join(parts)


with tempfile.TemporaryDirectory() as directory:
    tmp = Path(directory)
    src = tmp/'check.c'
    src.write_text(r'''
#define PEQ_HOST
#include "peq.h"
int fail_tail;
#define calloc(n, size) (fail_tail ? NULL : calloc(n, size))
#include "mp3_gapless.c"
#undef calloc
void *create(const unsigned char *h, unsigned n) {
    mp3_private *p = calloc(1, sizeof(*p));
    if (!mp3_gapless(h, n, &p->start, &p->padding, &p->rate, &p->channels)) { free(p); return 0; }
    p->skip = p->start;
    return p;
}
int process(mp3_private *p, unsigned char *a, unsigned n, unsigned bps, unsigned rate, unsigned channels) {
    af_data d = {a, n, rate, channels, 0, bps};
    if (p->start) mp3_trim(p, &d); /* mp3_filter stops trimming once the buffer allocation fails */
    memmove(a, d.audio, d.len);
    return d.len;
}
void destroy(mp3_private *p) { free(p->tail); free(p); }

/* Like id3_gain in test/mp3.py, the player-only tag reader gets a seekable in-memory file. */
#include <assert.h>
static const unsigned char *file;
static long long file_len, fd_at, fail_at;
static unsigned seeks;
static long long fd_seek(int fd, long long off, int whence) {
    assert(fd == 3 && !whence && off >= 0 && ++seeks < 100);
    if (off == fail_at) return -1;
    return fd_at = off;
}
static int fd_read(int fd, void *to, unsigned n) {
    assert(fd == 3);
    if (fd_at >= file_len) return 0;
    if (n > file_len - fd_at) n = file_len - fd_at;
    memcpy(to, file + fd_at, n);
    fd_at += n;
    return n;
}
static const char *mp3_smpb_text(int, long long, char *, unsigned);
const char *smpb_text(const unsigned char *h, unsigned n, long long end, long long fail) {
    static char text[256]; /* as mp3_filter's */
    file = h, file_len = n, fail_at = fail, fd_at = seeks = 0;
    return mp3_smpb_text(3, end, text, sizeof text);
}
#define lseek64 fd_seek
#define read fd_read
''' + cut('peq_player.c', 'unsigned id3_txxx(', 'unsigned id3_int(') + cut('mp3_gapless.c', 'static const char *mp3_smpb_text('))
    run('cc', '-Wall', '-Wextra', '-Werror', '-shared', '-fPIC', '-fsanitize=undefined',
        '-fno-sanitize-recover=undefined', '-I', ROOT/'patch', str(src), '-o', str(tmp/'check.so'))
    lib = C.CDLL(str(tmp/'check.so'))
    lib.create.argtypes, lib.create.restype = [C.c_char_p, C.c_uint], C.c_void_p
    lib.process.argtypes = [C.c_void_p, C.c_void_p] + [C.c_uint] * 4
    lib.destroy.argtypes = [C.c_void_p]
    lib.mp3_gapless.argtypes = [C.c_char_p, C.c_uint] + [C.POINTER(C.c_uint)] * 4
    decoder = tmp/'decode.c'
    decoder.write_text(r'''
#include <assert.h>
#include <stdio.h>
#include <libavcodec/avcodec.h>
#include <libavutil/samplefmt.h>
int main(void) {
    const AVCodec *codec = avcodec_find_decoder_by_name("mp3float");
    AVCodecContext *ctx = avcodec_alloc_context3(codec);
    AVPacket *pkt = av_packet_alloc();
    AVFrame *f = av_frame_alloc();
    unsigned n;
    assert(codec && ctx && pkt && f && avcodec_open2(ctx, codec, NULL) == 0);
    while (fread(&n, sizeof n, 1, stdin) == 1) {
        assert(av_new_packet(pkt, n) == 0 && fread(pkt->data, 1, n, stdin) == n);
        assert(avcodec_send_packet(ctx, pkt) == 0);
        while (avcodec_receive_frame(ctx, f) == 0) {
            int channels = f->ch_layout.nb_channels;
            assert(f->format == AV_SAMPLE_FMT_FLTP || f->format == AV_SAMPLE_FMT_FLT);
            for (int i = 0; i < f->nb_samples; ++i)
                for (int c = 0; c < channels; ++c) {
                    float v = f->format == AV_SAMPLE_FMT_FLTP ? ((float *)f->data[c])[i]
                              : ((float *)f->data[0])[i * channels + c];
                    assert(fwrite(&v, sizeof v, 1, stdout) == 1);
                }
        }
        av_packet_unref(pkt);
    }
    av_frame_free(&f);
    av_packet_free(&pkt);
    avcodec_free_context(&ctx);
    return 0;
}
''')
    run('cc', '-Wall', '-Wextra', '-Werror', str(decoder), '-o', str(tmp/'decode'),
        *run('pkg-config', '--cflags', '--libs', 'libavcodec', 'libavutil').decode().split())

    rates = (44100, 48000, 32000)
    bitrates = ((0,32,40,48,56,64,80,96,112,128,160,192,224,256,320),
                (0,8,16,24,32,40,48,56,64,80,96,112,128,144,160))

    def raw_decode(raw):
        packets, at = [], 0
        while at + 4 <= len(raw) and raw[at] == 255:
            h = raw[at:at+4]
            version = h[1] >> 3 & 3
            rate = rates[h[2] >> 2 & 3] >> (0 if version == 3 else 1 if version == 2 else 2)
            size = (144000 if version == 3 else 72000) * bitrates[version != 3][h[2] >> 4] // rate + (h[2] >> 1 & 1)
            assert size and at + size <= len(raw)
            packets.append(struct.pack('<I', size) + raw[at:at+size])
            at += size
        return subprocess.check_output([str(tmp/'decode')], input=b''.join(packets))

    mad = tmp/'mad.c'
    mad.write_text(r'''
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <mad.h>
int main(int argc, char **argv) {
    assert(argc == 2);
    FILE *f = fopen(argv[1], "rb");
    assert(f && !fseek(f, 0, SEEK_END));
    long n = ftell(f);
    unsigned char *data = calloc(1, n + MAD_BUFFER_GUARD);
    rewind(f);
    assert(data && fread(data, 1, n, f) == (unsigned long)n);
    fclose(f);
    struct mad_stream stream;
    struct mad_frame frame;
    struct mad_synth synth;
    mad_stream_init(&stream); mad_frame_init(&frame); mad_synth_init(&synth);
    mad_stream_buffer(&stream, data, n + MAD_BUFFER_GUARD);
    while (1) {
        if (mad_frame_decode(&frame, &stream)) {
            if (stream.error == MAD_ERROR_BUFLEN) break;
            assert(MAD_RECOVERABLE(stream.error));
            continue;
        }
        mad_synth_frame(&synth, &frame);
        for (unsigned i = 0; i < synth.pcm.length; ++i)
            for (unsigned c = 0; c < synth.pcm.channels; ++c) {
                float v = (float)synth.pcm.samples[c][i] / MAD_F_ONE;
                assert(fwrite(&v, sizeof v, 1, stdout) == 1);
            }
    }
    mad_frame_finish(&frame); mad_stream_finish(&stream); free(data);
    return 0;
}
''')
    run('cc', '-Wall', '-Wextra', '-Werror', str(mad), '-o', str(tmp/'mad'),
        *run('pkg-config', '--cflags', '--libs', 'mad').decode().split())

    def parse(h):
        fields = [C.c_uint() for _ in range(4)]
        return tuple(x.value for x in fields) if lib.mp3_gapless(h, len(h), *map(C.byref, fields)) else None

    def found(h):  # 1: the extension's trim. 2: the tag frame's samples only, and mp3_filter looks for an iTunSMPB.
        return lib.mp3_gapless(h, len(h), *(C.byref(C.c_uint()) for _ in range(4)))

    def header(version=3, mono=False, flags=15, crc=False, shifted=False, encoder=b'LAME3.100', delay=576, pad=1200):
        # 128 kbit/s MPEG1 or 64 kbit/s MPEG2/2.5, sampling frequency index 0.
        rate = 44100 >> (0 if version == 3 else 1 if version == 2 else 2)
        size = (144000 * 128 if version == 3 else 72000 * 64) // rate
        h = bytearray(size)
        h[:4] = bytes([255, 224 | version << 3 | 2 | (not crc), 0x90 if version == 3 else 0x80, 192 if mono else 0])
        at = 4 + ((17 if mono else 32) if version == 3 else (9 if mono else 17)) + 2 * shifted
        h[at:at+8] = b'Xing' + struct.pack('>I', flags)
        at += 8
        if flags & 1:
            h[at:at+4] = struct.pack('>I', 100)
            at += 4
        at += (4 if flags & 2 else 0) + (100 if flags & 4 else 0) + (4 if flags & 8 else 0)
        h[at:at+len(encoder)] = encoder
        h[at+21:at+24] = ((delay << 12) | pad).to_bytes(3, 'big')
        crc = 0
        for byte in h[:at+34]:
            crc ^= byte
            for _ in range(8):
                crc = crc >> 1 ^ 0xa001 if crc & 1 else crc >> 1
        h[at+34:at+36] = crc.to_bytes(2, 'big')
        return bytes(h)

    for version in (3, 2, 0):
        for mono in (False, True):
            for flags in range(1, 16, 2):
                for crc, shifted in ((False, False), (True, False), (True, True)):
                    h = header(version, mono, flags, crc, shifted)
                    expected = ((1152 if version == 3 else 576) + 1105, 671,
                                44100 >> (0 if version == 3 else 1 if version == 2 else 2), 1 if mono else 2)
                    assert parse(h) == expected, (version, mono, flags, crc, shifted, parse(h))
                    for n in range(len(h)):
                        assert parse(h[:n]) is None
    # LAME's and FFmpeg's names in any case, a nonzero revision nibble, and any other printable name whose CRC holds.
    for encoder in (b'Lavc61.1', b'Lavf61.1', b'lavf', b'L3.99r', b'L3.100', b'GOGO3.13', b'FhGIIS 4'):
        assert parse(header(encoder=encoder)) == parse(header()), encoder
    for encoder, kept in ((b'L3.99r', False), (b'GOGO3.13', False), (b'LAME3.100', True), (b'Lame3.100', True),
                          (b'Lavf61.1', True), (b'XAME3.100', False), (b'LAMX3.100', False)):
        h = bytearray(header(encoder=encoder))
        h[190] ^= 1  # the CRC, with all four optional fields in the frame
        assert parse(bytes(h)) == (parse(header()) if kept else (1152, 0, 44100, 2)), encoder
    assert parse(header(encoder=b'LAME3.100\x14')) == parse(header())
    # A real encoder's own spelling, valid CRC and all. FFmpeg's check is case-sensitive too and mpg123's isn't there.
    assert parse(header(encoder=b'Lame3.100')) == parse(header())
    # A tag frame without a usable extension (nothing, binary, a longer name running over the field bytes, or a
    # count missing): no delays to trim, but the frame's own silence goes.
    frame_only = (1152, 0, 44100, 2)
    # A Xing count occupies four big-endian bytes. A long track can have a zero low byte.
    # A short one has to leave at least one sample after the encoder delay and padding.
    for frames in (0, 1, 2, 256, 65536, 1 << 24):
        h = bytearray(header())
        h[44:48] = struct.pack('>I', frames)
        assert parse(bytes(h)) == (parse(header()) if frames >= 2 else frame_only), frames
    h = bytearray(header(delay=152, pad=1000))
    h[44:48] = struct.pack('>I', 1)
    assert parse(bytes(h)) == frame_only
    # One frame is enough when the delay and padding leave room in it.
    h = bytearray(header(delay=100, pad=100))
    h[44:48] = struct.pack('>I', 1)
    assert parse(bytes(h)) == (1781, 0, 44100, 2)
    assert parse(header(delay=0)) == (1681, 671, 44100, 2)
    assert parse(header(pad=0)) == (2257, 0, 44100, 2)
    # A reserved flag in any byte leaves the silent tag frame but gives no trim.
    for bit in (4, 8, 16, 24):
        assert parse(header(flags=15 | 1 << bit)) == frame_only
    h = bytearray(header())
    h[43] &= ~1  # plausible count bytes without the count flag
    assert parse(bytes(h)) == frame_only
    # At 24 kbit/s and 24 kHz the MPEG-2 frame is 72 bytes. With the byte-count field,
    # only a padded frame has room for all 36 bytes of the encoder extension.
    h = bytearray(header(version=2, flags=3))
    h[2] = 0x34
    assert parse(bytes(h)) == (576, 0, 24000, 2)
    h[2] |= 2
    assert parse(bytes(h)) == (1681, 671, 24000, 2)
    # Even a correct CRC cannot vouch for a non-printable encoder or a name filling the fields.
    for encoder, kept in ((b' ABC', True), (b'ABC~', True), (b'\x1fABC', False), (b'ABC\x7f', False),
                          (b'LAME3.100' + b'~' * 12, False), (b'LAME3.100' + b' ' * 11 + b'\x1f', True),
                          (b'LAME3.100' + b' ' * 11 + b'\x7f', True)):
        assert parse(header(encoder=encoder)) == (parse(header()) if kept else frame_only), encoder
    for h in (header(flags=0), header(flags=14), header(encoder=b''), header(encoder=bytes(range(200, 230))),
              header(encoder=b'Some Encoder Version 1.2.3 build 45'), header(delay=0, pad=0),
              header(delay=4095), header(pad=4095)):
        assert parse(h) == frame_only, h[36:60]
    assert parse(header(version=2, flags=0)) == (576, 0, 22050, 2)
    assert parse(header(mono=True, flags=0)) == (1152, 0, 44100, 1)
    # A protected frame's CRC is not side info; the side info is what says a frame has no audio.
    for crc_layout in (False, True):
        h = bytearray(header(flags=0, crc=True, shifted=crc_layout))
        h[4:6] = b'\x12\x34'
        assert parse(bytes(h)) == frame_only
        h[6] = 1
        assert parse(bytes(h)) is None
    for at in (4, 5, 20, 35):
        h = bytearray(header(flags=0))
        h[at] = 1
        assert parse(bytes(h)) is None, at
    vbri = bytearray(header(flags=0))
    vbri[36:48] = b'VBRI\0\1' + bytes(6)
    assert parse(bytes(vbri)) == frame_only
    assert parse(bytes(vbri[:417])) == frame_only
    # A frame too small to hold a tag has none, whatever follows it in the buffer. MPEG-2 at 8 kbit/s is 26 bytes
    # at 22.05 kHz and 36 at 16 kHz, one more with the padding bit.
    for head, at, name in ((b'\xf3\x12', 21, b'Xing'), (b'\xf2\x12', 23, b'Info'), (b'\xf3\x18', 36, b'VBRI\0\1'),
                           (b'\xf3\x1a', 36, b'VBRI\0\1')):
        h = bytearray(60)
        h[:4], h[at:at+len(name)] = b'\xff' + head + b'\0', name
        assert parse(bytes(h)) is None, head
    # VBRI's version, and a VBRI frame carrying audio or too short for its name, stay stock's.
    for at, value in ((41, 0), (41, 2), (40, 1), (10, 1)):
        h = bytearray(vbri)
        h[at] = value
        assert parse(bytes(h)) is None, at
    # The name takes exactly four bytes. Only a CRC-protected frame can shift it by two.
    for shifted in (False, True):
        for tag in (b'Xing', b'Info'):
            h = bytearray(header(crc=shifted, shifted=shifted))
            at = 38 if shifted else 36
            h[at:at+4] = tag
            assert parse(bytes(h)) == parse(header())
            h[at+3] = 0
            assert parse(bytes(h)) is None
    assert parse(header(shifted=True)) is None
    assert parse(bytes(vbri[:39] + b'X' + vbri[40:])) is None
    # Audio frames and non-frames stay stock's.
    assert parse(bytes(417)) is None and parse(b'') is None and parse(bytes(500)) is None
    audio = bytearray(header(flags=0))
    audio[36:40] = bytes(4)
    assert parse(bytes(audio)) is None
    # iTunSMPB, with the counts of the real iTunes 12.7.0.166 file measured in docs/internals.md: no tag frame at all there.
    lib.mp3_smpb.argtypes = [C.c_char_p, C.c_uint, C.c_char_p] + [C.c_void_p] * 4
    def smpb(h, text):
        fields = [C.c_uint() for _ in range(4)]
        return tuple(x.value for x in fields) if lib.mp3_smpb(h, len(h), text, *map(C.byref, fields)) else None
    def itunes(priming=0x210, remainder=0x86a, samples=0x66486):
        return b' 00000000 %08X %08X %016X 00000000 0002DA9D 00000000' % (priming, remainder, samples)
    audio = bytes.fromhex('fffba040') + bytes(16) + b'\x01' + bytes(501)  # 160 kbit/s, no tag name
    assert parse(audio) is None
    assert smpb(audio, itunes()) == (1057, 1625, 44100, 2)
    assert smpb(audio, itunes().lower()) == (1057, 1625, 44100, 2)
    assert smpb(audio, itunes(priming=0)) == (529, 1625, 44100, 2)
    assert smpb(audio, itunes(priming=16384))[0] == 16384 + 529
    assert smpb(audio, itunes(remainder=4095))[1] == 4095 - 529
    assert smpb(audio, itunes(remainder=100))[1] == 0
    # The decoder delay absorbs 529 samples. The next sample must still be held back.
    for remainder in (529, 530):
        assert smpb(audio, itunes(remainder=remainder))[1] == remainder - 529
    for bad in (b'H', b'h', b'`'):
        assert smpb(audio, itunes().replace(b'086A', b'086' + bad)) is None
    for text in (itunes(priming=16385), itunes(remainder=4096), itunes(samples=0), itunes(samples=1 << 40), b'', b' 0 210 86A',
                 b' 0 210 86A 66486'.replace(b'210', b'00000000000000210'), b'iTunSMPB'):
        assert smpb(audio, text) is None, text
    assert smpb(audio[:300], itunes()) is None and smpb(bytes(522), itunes()) is None
    # A tag frame: the sum has to come to its frames, which leave it out, and its own samples go too.
    def counted(frames, version=3, name=b'Info'):
        h = bytearray(header(version=version, flags=1, encoder=b''))
        h[36 if version == 3 else 21:48 if version == 3 else 33] = name + struct.pack('>II', 1, frames)
        return bytes(h)
    assert smpb(counted(366), itunes()) == (1152 + 1057, 1625, 44100, 2)
    assert smpb(counted(366, name=b'Xing'), itunes()) == (1152 + 1057, 1625, 44100, 2)
    assert smpb(counted(365, name=b'Xing'), itunes()) is None
    assert smpb(counted(732, version=2), itunes()) == (576 + 1057, 1625, 22050, 2)
    # Exercise all four bytes of a long recording's count, including totals above 32 bits.
    for frames in (0x010203, 0x01020304):
        samples = frames * 1152 - 0x210 - 0x86a
        assert smpb(counted(frames), itunes(samples=samples)) == (2209, 1625, 44100, 2)
        assert smpb(counted(frames), itunes(samples=samples + 1)) is None
    h = bytearray(header(flags=2))
    h[44:48] = struct.pack('>I', 200000)  # a byte count alone cannot check the sample total
    assert smpb(bytes(h), itunes()) == (2209, 1625, 44100, 2)
    assert smpb(counted(367), itunes()) is None and smpb(counted(365), itunes()) is None
    assert smpb(counted(366), itunes(remainder=0x86b)) is None
    assert smpb(counted(0), itunes()) == (1152 + 1057, 1625, 44100, 2)  # no count, nothing to check, as FFmpeg
    vbri_count = bytearray(vbri)
    vbri_count[50:54] = struct.pack('>I', 366)
    assert smpb(bytes(vbri_count), itunes()) == (1152 + 1057, 1625, 44100, 2)
    vbri_count[50:54] = struct.pack('>I', 365)
    assert smpb(bytes(vbri_count), itunes()) is None
    # At 16 kbit/s and 22.05 kHz the VBRI name fits, but its four-byte count
    # at offset 50 runs into the next frame. The demuxer can hand us both.
    for pad in (0, 1):
        frame = bytearray(52 + pad)
        frame[:4] = bytes([0xff, 0xf3, 0x20 | (pad << 1), 0])
        frame[36:42] = b'VBRI\0\1'
        following = bytes(frame[:4]) + bytes(len(frame) - 4)
        for data in (bytes(frame), bytes(frame) + following):
            assert found(data) == 2 and parse(data) == (576, 0, 22050, 2)
            assert smpb(data, itunes()) == (576 + 1057, 1625, 22050, 2)
        assert smpb(bytes(frame[:-1]), itunes()) is None  # the first frame itself is incomplete
    has_audio = bytearray(counted(366))
    has_audio[10] = 1
    assert smpb(bytes(has_audio), itunes()) is None
    # That text is a COMM or TXXX frame's, in the ID3v2 tags ahead of the audio, each version with a layout of its own.
    lib.smpb_text.argtypes, lib.smpb_text.restype = [C.c_char_p, C.c_uint, C.c_longlong, C.c_longlong], C.c_char_p
    def smpb_text(tags, end=None, fail_at=-1):
        return lib.smpb_text(tags, len(tags), len(tags) if end is None else end, fail_at)
    def syncsafe(n):
        return bytes(n >> s & 127 for s in (21, 14, 7, 0))
    def id3(version, *parts, flags=0):
        body = b''.join(parts)
        return b'ID3' + bytes((version, 0, flags)) + syncsafe(len(body)) + body
    def id3_frame(version, name, data, flags=b'\0\0', size=None):
        size = len(data) if size is None else size
        if version == 2:
            return name[:3] + size.to_bytes(3, 'big') + data
        return name + (syncsafe(size) if version == 4 else size.to_bytes(4, 'big')) + flags + data
    def comment(version, text=itunes(), name=b'iTunSMPB', **layout):
        return id3_frame(version, b'COMM', b'\0eng' + name + b'\0' + text, **layout)
    good, other = itunes(), itunes(priming=0x240)
    for version in (2, 3, 4):
        cover = id3_frame(version, b'PIC' if version == 2 else b'APIC', bytes(70000))
        for name, data in ((b'COMM', b'\0eng' + b'iTunSMPB\0' + good), (b'TXXX', b'\0' + b'iTunSMPB\0' + good),
                           (b'TXXX', b'\1\xfe\xff' + ('iTunSMPB\0' + good.decode()).encode('utf-16-be')),
                           (b'COMM', b'\1eng' + 'iTunSMPB'.encode('utf-16') + b'\0\0' + good.decode().encode('utf-16')),
                           (b'COMM', b'\2eng' + ('iTunSMPB\0' + good.decode()).encode('utf-16-be')),
                           (b'COMM', b'\3eng' + b'iTunSMPB\0' + good)):
            text = smpb_text(id3(version, cover, id3_frame(version, name, data)))
            assert text == good and smpb(audio, text) == (1057, 1625, 44100, 2), (version, name, data[0], text)
    title = id3_frame(3, b'TIT2', b'\0x')
    cover, cover4 = (id3_frame(version, b'APIC', bytes(200)) for version in (3, 4))  # a tag past 127 bytes, for its own size
    for case, tags, want in (
            ('2.3 extended header', id3(3, (200).to_bytes(4, 'big') + bytes(200), comment(3), flags=0x40), good),
            ('2.4 extended header, its size its own too', id3(4, syncsafe(200) + bytes(196), comment(4), flags=0x40), good),
            ('short extended header size', id3(4, bytes(3), flags=0x40), None),
            ('second tag', id3(4, cover4) + id3(2, comment(2)), good),
            ('second tag past a footer', id3(4, cover4, flags=0x10) + b'3DI' + bytes(7) + id3(4, comment(4)), good),
            ('no footer before 2.4', id3(3, cover, flags=0x10) + id3(3, comment(3)), good),
            # What isn't laid out as its sizes say is passed over, and the walk goes on behind it.
            ('unsynchronised tag', id3(3, comment(3, other), flags=0x80) + id3(3, comment(3)), good),
            ('compressed 2.2 tag', id3(2, comment(2, other), flags=0x40) + id3(3, comment(3)), good),
            ('compressed frame', id3(3, comment(3, other, flags=b'\0\x80'), comment(3)), good),
            ('unsynchronised 2.4 frame', id3(4, comment(4, other, flags=b'\0\2'), comment(4)), good),
            ('frame flags that leave the layout', id3(3, comment(3, flags=b'\xe0\0')), good),
            # A frame of 512 bytes is read, its text as far as the caller has room, and 64 frames are looked at.
            ('512 bytes', id3(3, comment(3, good.ljust(499))), good.ljust(246)),
            ('513 bytes', id3(3, comment(3, other.ljust(500)), comment(3)), good),
            ('64th frame', id3(3, title * 63, comment(3)), good),
            ('64th frame, in a second tag', id3(3, title * 63) + id3(2, comment(2)), good),
            ('65th frame', id3(3, title * 64, comment(3)), None),
            ('65th frame, in a second tag', id3(3, title * 64) + id3(3, comment(3)), None),
            ('another name', id3(3, comment(3, name=b'iTunNORM')), None),
            ('a longer name', id3(3, comment(3, name=b'iTunSMPBx')), None),
            # A name alone, not the text the comment before it left behind.
            ('no text', id3(3, comment(3, name=b'iTunNORM'), id3_frame(3, b'COMM', b'\0eng' + b'iTunSMPB')), None),
            ('empty text', id3(3, comment(3, b'')), None),
            ('empty TXXX', id3(3, id3_frame(3, b'TXXX', b''), comment(3)), good),
            ('unknown encoding', id3(4, id3_frame(4, b'COMM', b'\4engiTunSMPB\0' + other), comment(4)), good),
            # Its name would be read four bytes in, where the frame before it left iTunSMPB.
            ('too short a comment', id3(3, id3_frame(3, b'TXXX', b'\0' + b'my iTunSMPB\0' + good), id3_frame(3, b'COMM', b'\0e')), None),
            ('another frame', id3(3, id3_frame(3, b'COMR', b'\0eng' + b'iTunSMPB\0' + good)), None),
            ('another text frame', id3(3, id3_frame(3, b'TIT2', b'\0' + b'iTunSMPB\0' + good)), None),
            ('padding', id3(3, title, bytes(10), comment(3)), None),
            ('2.1', id3(1, comment(3)), None), ('2.5', id3(5, comment(3)), None),
            ('no tag at the start', b'\0' + id3(3, comment(3)), None), ('no ID3', b'ID4' + id3(3, comment(3))[3:], None),
            ('size past the tag', id3(3, id3_frame(3, b'TIT2', b'\0x', size=1000), comment(3, other)) + id3(3, comment(3)), good),
            # With its header the size comes to 1 << 32, which is 0 in 32 bits: the walk must still end.
            ('size that wraps', id3(3, id3_frame(3, b'TIT2', b'', size=0xfffffff6), comment(3)), None)):
        got = smpb_text(tags)
        assert got == want, (case, got)
    # A failed seek can leave the fd at exactly the offset requested, with valid bytes ready to read.
    tags = id3(3, comment(3, other)) + id3(3, comment(3))
    assert smpb_text(tags, fail_at=0) is None
    assert smpb_text(tags, fail_at=10) == good  # skip the first tag's frame, then resume at the second tag
    # Only the tags ahead of the audio, and nothing off a file that ends in one.
    tags = id3(3, title)
    assert smpb_text(tags + id3(3, comment(3)), len(tags)) is None
    tags += id3(3, comment(3))
    assert smpb_text(tags) == good
    for n in range(len(tags)):
        assert smpb_text(tags[:n], len(tags)) is None, n
    # Tail tags: what stays of the file is what the demuxer plays, an APEv2 tag's only if its footer is sane, and
    # says it has a header for the caller to find.
    lib.mp3_tail.argtypes, lib.mp3_tail.restype = [C.c_char_p, C.c_uint, C.c_void_p], C.c_longlong
    def tail(t):
        ape = C.c_longlong(-1)  # as mp3_tail's caller leaves it: unset
        return lib.mp3_tail(t, len(t), C.byref(ape)), ape.value
    def ape(size, flags=0x80000000, version=2000):
        return b'APETAGEX' + struct.pack('<IIII', version, size, 1, flags) + bytes(8)
    id3v1 = b'TAG' + b'Title'.ljust(125, b'\0')
    assert tail(id3v1) == (128, 0)
    assert tail(b'TAX' + id3v1[3:]) == (0, 0)
    assert tail(b'APETAGEY' + ape(32)[8:]) == (0, 0)
    assert tail(ape(32)) == (0, 64)
    assert tail(ape(0x01020304) + id3v1) == (128, 0x01020304 + 160)
    for version in (1 << 16, 1 << 24):
        assert tail(ape(32, version=version)) == (0, 0)
    for t, want in ((bytes(160), (0, 0)), (bytes(32) + id3v1, (128, 0)), (bytes(128) + ape(5000), (0, 5032)),
                    (ape(5000) + id3v1, (128, 5160)), (bytes(40), (0, 0)), (b'TAG', (0, 0)),
                    (bytes(128) + ape(5000, flags=0), (0, 0)),               # no header to confirm it
                    (ape(5000, flags=0) + id3v1, (128, 0)),
                    (bytes(128) + ape(5000, flags=0xa0000000), (0, 0)),      # this is a header, not a footer
                    (bytes(128) + ape(5000, version=2001), (0, 0)), (bytes(128) + ape(31), (0, 0))):
        assert tail(t) == want, (t[-32:], want)
    # The top bit is part of each unsigned field. Losing it turns a large Xing frame count
    # into zero, or an unknown APE version into version 2000 and a false cut at EOF.
    h = bytearray(header())
    h[44:48] = struct.pack('>I', 1 << 31)
    assert parse(bytes(h)) == (2257, 671, 44100, 2)
    assert tail(ape(5000, version=(1 << 31) | 2000)) == (0, 0)
    # Unrelated flags do not change whether the footer points to a header.
    assert tail(ape(5000, flags=0x81000000)) == (0, 5032)
    assert tail(ape(5000, flags=0xa1000000)) == (0, 0)
    assert parse(header(pad=100))[1] == 0
    h = bytearray(header())
    h[2] = 0  # free-format: no trustworthy first-frame boundary
    assert parse(bytes(h)) is None
    # Every Layer III bitrate and sampling rate: the first frame is whole at the format's size, 144 (MPEG1) or 72
    # bytes a kbit/s over the rate in kHz, one more with the padding bit, and not a byte short. Mono, whose tag still
    # fits the smallest of them, 24 bytes.
    for version in (3, 2, 0):
        for br in range(1, 15):
            for r in range(3):
                for padded in (0, 1):
                    rate = rates[r] >> (0 if version == 3 else 1 if version == 2 else 2)
                    h = bytearray((144000 if version == 3 else 72000) * bitrates[version != 3][br] // rate + padded)
                    h[:4] = bytes([255, 0xe3 | version << 3, br << 4 | r << 2 | padded << 1, 192])
                    at = 21 if version == 3 else 13
                    h[at:at+4] = b'Info'
                    assert parse(bytes(h)) == (1152 if version == 3 else 576, 0, rate, 1), (version, br, r, padded)
                    assert parse(bytes(h[:-1])) is None, (version, br, r, padded)
    # The mode is the fourth byte's top two bits, and only 3 is one channel: stereo, joint stereo and dual channel
    # (lame -m s, j and d) are two. Mode extension, copyright, original and emphasis are no channel.
    for mode, channels in ((0, 2), (64, 2), (128, 2), (192, 1)):
        h = bytearray(header(mono=channels == 1))
        h[3] = mode | 63
        assert parse(bytes(h)) == (2257, 671, 44100, channels), mode
    # Not a Layer III frame: a broken sync in either byte, the reserved version, the reserved layer, Layers II and I,
    # the reserved sampling rate and the forbidden bitrate. Neither a tag nor an iTunSMPB is read off one.
    for at, value in ((0, 254), (1, 0x1b), (1, 0xeb), (1, 0xf9), (1, 0xfd), (1, 0xff), (2, 0x9c), (2, 0xf0)):
        h, a = bytearray(header()), bytearray(audio) + bytes(2048 - len(audio))  # the 2048 bytes mp3_filter reads
        assert parse(bytes(h)) and smpb(bytes(a), itunes())
        h[at] = a[at] = value
        assert parse(bytes(h)) is None and smpb(bytes(a), itunes()) is None, (at, value)

    def trim(h, pcm, bps, chunks):
        p = lib.create(h, len(h))
        assert p
        _, _, rate, channels = parse(h)
        unit = channels * bps
        output, at, i = [], 0, 0
        while at < len(pcm):
            n = min(chunks[i % len(chunks)] * unit, len(pcm) - at)
            a = C.create_string_buffer(pcm[at:at+n])
            used = lib.process(p, a, n, bps, rate, channels)
            assert 0 <= used <= n and used % unit == 0
            output.append(a.raw[:used])
            at += n
            i += 1
        lib.destroy(p)
        return b''.join(output)

    rng = random.Random(529)
    for bps in (1, 2, 3, 4):
        for mono in (False, True):
            for pad in (100, 529, 1200):
                h = header(mono=mono, pad=pad)
                start, tail, _, channels = parse(h)
                unit = channels * bps
                pcm = rng.randbytes(20000 * unit)
                for chunks in ([1], [1, 17, 100, 3000, 7], [25000]):
                    assert trim(h, pcm, bps, chunks) == pcm[start*unit:len(pcm)-tail*unit]

    # Keep one decoder alive across a format transition. With three frames of
    # padding we can follow each held stereo frame by its bytes.
    h = header(pad=532)
    start, tail, rate, channels = parse(h)
    assert (tail, rate, channels) == (3, 44100, 2)
    p = lib.create(h, len(h))
    assert p
    def block(pcm, bps=2, hz=rate, nch=channels):
        buf = C.create_string_buffer(pcm)
        used = lib.process(p, buf, len(pcm), bps, hz, nch)
        assert 0 <= used <= len(pcm)
        return buf.raw[:used]
    try:
        # An incompatible block passes through without consuming any encoder delay.
        assert block(b'fast', hz=48000) == b'fast'
        assert block(b'mono', nch=1) == b'mono'
        assert block(b'part!') == b'part!'
        assert block(b'zero', bps=0) == b'zero'
        assert block(b'0123456789', bps=5) == b'0123456789'
        assert block(bytes((start - 1) * 4)) == b''
        assert block(b'skipAAAABBBBCCCC') == b''
        # An empty block does not discard the held 16-bit frames. A real switch
        # to 24-bit must discard them and hold exactly three frames at the new width.
        assert block(b'', bps=3) == b''
        assert block(b'DDDDEEEE') == b'AAAABBBB'
        assert block(b'111111222222333333444444', bps=3) == b'111111'
        assert block(b'555555', bps=3) == b'222222'
    finally:
        lib.destroy(p)

    # No tail buffer on the first block. Even after memory returns, trimming partway through would lose audio.
    fail_tail = C.c_int.in_dll(lib, 'fail_tail')
    p = lib.create(h, len(h))
    assert p
    try:
        fail_tail.value = 1
        assert block(b'keep') == b'keep'
        fail_tail.value = 0
        assert block(b'next') == b'next'
    finally:
        fail_tail.value = 0
        lib.destroy(p)

    cases = 0
    # 48 kHz stereo: FFmpeg's -q:a 2 puts its tag in a 64 kbit/s frame, 192 bytes, which the extension fills to the
    # last byte. lame -m d: dual channel, where the input has two.
    for rate, channels in ((44100, 1), (44100, 2), (22050, 2), (11025, 1), (48000, 2)):
        wav = tmp/'input.wav'
        with wave.open(str(wav), 'wb') as f:
            f.setparams((channels, 2, rate, 0, 'NONE', 'not compressed'))
            f.writeframes(b''.join(struct.pack('<h', rng.randrange(-12000, 12000))
                                   for _ in range((rate + 317) * channels)))
        for encoder, options in (('lame', ['-V', '2']), ('lame', ['-b', '128', '-p']),
                                 ('ffmpeg', ['-q:a', '2']), ('ffmpeg', ['-b:a', '128k']),
                                 ('lame', ['-b', '128', '-m', 'd'])):
            mp3 = tmp/'encoded.mp3'
            if encoder == 'lame':
                run('lame', '--silent', *options, str(wav), str(mp3))
            else:
                run('ffmpeg', '-v', 'error', '-y', '-i', str(wav), '-c:a', 'libmp3lame', *options, str(mp3))
            raw = mp3.read_bytes()
            at = 10 + sum((raw[6+i] & 127) << (21-7*i) for i in range(4)) if raw[:3] == b'ID3' else 0
            h = raw[at:at+2048]
            assert found(h) == 1, (encoder, options, rate, channels)
            def decode(path):
                return run('ffmpeg', '-v', 'error', '-i', str(path), '-f', 'f32le', '-acodec', 'pcm_f32le', '-')
            expected = decode(mp3)
            pcm = raw_decode(raw[at:])
            actual = trim(h, pcm, 4, [1, 31, 2048, 576, 17])
            assert actual == expected, (encoder, options, rate, channels, len(actual), len(expected))
            assert len(actual) == (rate + 317) * channels * 4
            bare = tmp/'bare.mp3'
            bare.write_bytes(raw[at:])
            mad_pcm = run(str(tmp/'mad'), str(bare))
            mad_actual = trim(h, mad_pcm, 4, [31, 1152, 17, 2048])
            assert len(mad_actual) == len(expected), ('libmad', encoder, options, rate, len(mad_actual), len(expected))
            error = sum((a[0] - b[0])**2 for a, b in zip(struct.iter_unpack('<f', mad_actual),
                                                       struct.iter_unpack('<f', expected))) / (len(expected)//4)
            assert error < 1e-8, ('libmad sample alignment', encoder, options, rate, error)
            cases += 1
            if encoder == 'lame':
                # No extension to read: iTunes writes no tag frame, and the trim in an iTunSMPB. lame -t writes the
                # same audio that way, its first frame audio with side info; LAME's 576 samples of delay and its
                # padding are that file's priming and remainder. ffmpeg -c copy of it puts an Info or Xing frame in
                # front, with a count and no delays: the iTunSMPB is still to be looked for, its sum has to come
                # to the count, and the frame's own samples go too.
                start, padding = parse(h)[:2]
                text = itunes(576, padding + 529, rate + 317)
                run('lame', '--silent', '-t', *options, str(wav), str(bare))
                h = bare.read_bytes()[:2048]
                assert parse(h) is None and smpb(h, text) == (576 + 529, padding, rate, channels), (options, rate, channels)
                run('ffmpeg', '-v', 'error', '-y', '-i', str(bare), '-c', 'copy', '-id3v2_version', '0', str(mp3))
                h = mp3.read_bytes()[:2048]
                assert found(h) == 2 and smpb(h, text) == (start, padding, rate, channels), (options, rate, channels)
    print(f'MP3 gapless: MPEG1/2/2.5, optional fields, CRC, malformed/truncated tags, PCM boundaries; {cases} real LAME/FFmpeg files match FFmpeg sample for sample, libmad lengths/alignment agree: OK')
