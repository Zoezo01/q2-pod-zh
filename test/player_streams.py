"""Run the installed player's stream lookup, format registration and FLAC parser for test/build.py."""
import struct
from unicorn import UC_HOOK_CODE
from unicorn.mips_const import UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_PC, UC_MIPS_REG_RA, UC_MIPS_REG_S1, UC_MIPS_REG_SP, UC_MIPS_REG_V0
from mips import machine, player, helpers, stub_calls, HEAP, STACK

LOOKUP, FOUND, NEXT, NONE = 0x4a5a80, 0x4a5bb0, 0x4a5b94, 0x4a5ba4  # open_stream_full: an entry in $s1 knows the scheme; the next one; no more
STRSTR, STRLEN, STRNCMP = 0xadc3d0, 0xadc690, 0xadc470


def opens(image, url):
    """The open function of each entry open_stream_full finds for an address, in turn."""
    u, found = machine(image, 0x2000000), []
    u.mem_write(0x2001000, url.encode() + b'\0')
    def text(at):
        b = bytes(u.mem_read(at, 256))
        return b[:b.index(0)]
    def stub(u, pc, size, _):
        a, b, n = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2))
        if pc == FOUND:  # as if its open had said the address isn't for it
            found.append(struct.unpack('<I', u.mem_read(u.reg_read(UC_MIPS_REG_S1) + 16, 4))[0])
            u.reg_write(UC_MIPS_REG_PC, NEXT)
            return
        if pc == STRLEN: r = len(text(a))
        elif pc == STRSTR: r = 0 if (i := text(a).find(text(b))) < 0 else a + i
        elif pc == STRNCMP: r = int(text(a)[:n] != text(b)[:n])
        else: return
        u.reg_write(UC_MIPS_REG_V0, r)
        u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
    u.hook_add(UC_HOOK_CODE, stub)
    u.reg_write(UC_MIPS_REG_A0, 0x2001000), u.reg_write(UC_MIPS_REG_SP, 0x2008000), u.reg_write(UC_MIPS_REG_RA, 0x2000000)
    u.emu_start(LOOKUP, NONE, count=100000)
    assert u.reg_read(UC_MIPS_REG_PC) == NONE
    return found


def check_streams(old, new, ps):
    for url, want in {'http://a/x.mp3': [0x4c15f4, 0x4c1730], 'http_proxy://a:80/http://b/x': [0x4c15f4, 0x4c1730], 'https://a/x.flac': [0x4b1880],
                      '/mnt/mmc/a:b/x.flac': [0x4aa5b0], 'file:///mnt/mmc/x.mp3': [0x4aa5b0]}.items():
        assert opens(new, url) == want and set(want) <= set(opens(old, url)), url
    for scheme in 'bd mms mmsu mmst mmsh mmshttp MMS unsv icyx noicyx pnm rtsp rtp udp ftp mpst ffmpeg rtmp cue null mf'.split():
        assert opens(old, scheme + '://a/x') and not opens(new, scheme + '://a/x'), scheme
    # lavf_hls: only a song from the web may be a playlist, and the network is started for that one alone
    u, begun = player(new), []
    w, _, _, _, cstr, call = helpers(u)
    stub_calls(u, (0x573300, ps['peq_lib_strncasecmp']), lambda at, a, b, n, _: begun.append(1) or 0 if at == 0x573300 else cstr(a)[:n].lower() != cstr(b)[:n].lower())
    w(HEAP + 0x5c, HEAP + 0x100)
    for url, web in {b'http://a/x.m3u8': 1, b'https://a/x': 1, b'HTTPS://a/x': 1, b'/mnt/mmc/x.m4a': 0, b'/mnt/mmc/http/x.mp3': 0, b'file:///x.mp3': 0,
                     b'http.m3u8': 0, b'httpx://a/x': 0, b'http://': 0, b'https:///x': 0, b'http://?x': 0, b'http://#x': 0, b'': 0}.items():
        begun.clear()
        u.mem_write(HEAP + 0x100, url + b'\0')
        assert (call(ps['lavf_hls'], HEAP), len(begun)) == (web, web), url
    w(HEAP + 0x5c, 0)
    begun.clear()
    assert not call(ps['lavf_hls'], HEAP) and not call(ps['lavf_hls'], 0) and not begun


def check_registrations(old, new, decoders_out, formats_out):
    """The stock registration calls in order, minus the removed ones. Check the retained names as well as the call sites."""
    def registered(image, decoders):
        u, seen = player(image), []
        _, read, _, _, cstr, call = helpers(u)
        def register(address, entry, *_):
            seen.append((u.reg_read(UC_MIPS_REG_RA) - 8, cstr(read(entry)).decode()))
            return 0
        stub_calls(u, (0x413490 if decoders else 0x4f3e28,), register)
        if decoders:
            call(0x57fdd0)  # avcodec_register_all
        else:
            u.reg_write(UC_MIPS_REG_SP, STACK)
            u.emu_start(0x4cea6c, 0x4dcea0, count=100000)  # av_register_all, up to its first protocol registration
            assert u.reg_read(UC_MIPS_REG_PC) == 0x4dcea0
        return seen
    for decoders, edits, count in ((True, decoders_out, 69), (False, formats_out, 20)):
        was, now = (registered(image, decoders) for image in (old, new))
        removed = {a for a, _, _ in edits}
        assert len(now) == count and len(was) == count + len(removed)
        assert now == [d for d in was if d[0] not in removed]
        names = {name for _, name in now}
        if decoders:
            assert set('aac alac ape ac3 dca dsd_lsbf dsd_msbf flac mp2 mp3 opus pcm_s16le tak vorbis wavpack wmav1 wmav2 wmapro wmalossless wmavoice'.split()) <= names
        else:
            assert names == set('aac ac3 aiff ape asf dsf dts dtshd flac hls,applehttp iff loas mov,mp4,m4a,3gp,3g2,mj2 mp3 mpegts ogg spdif tak wav wv'.split())


def check_dsd(new, ps):
    """The library may have no size for a web stream, or return an SACD handle with an incomplete area."""
    from unicorn.mips_const import UC_MIPS_REG_V1
    u = player(new)
    w, _, _, _, _, call = helpers(u)
    def reply(address, *_):
        value = {0x4e403c: chunk, 0x4dfcdc: size, 0x4df8cc: pos}[address]
        u.reg_write(UC_MIPS_REG_V1, (value >> 32) & 0xffffffff)
        return value
    stub_calls(u, (0x4e403c, 0x4dfcdc, 0x4df8cc), reply)
    for chunk, size, pos, want in ((12, 100, 99, 1), (12, 100, 101, 0), (12, 100, -1, 0), (12, -1, 99, 12),
                                   (1 << 34, 1 << 35, 30, 1 << 34), (1 << 63, -1, 30, 0)):
        low = call(ps['iff_size'], HEAP)
        assert low | u.reg_read(UC_MIPS_REG_V1) << 32 == want, (chunk, size, pos)
    first, second, closed = HEAP + 0x8000, HEAP + 0x9000, []
    stub_calls(u, (0x46a500, 0x46a380), lambda at, handle, *_: HEAP if at == 0x46a500 else closed.append(handle) or 0)
    for index, a, b, want in ((1, first, second, 5), (1, first, 0, 0), (1, 0, second, 0), (2, first, second, 0)):
        w(HEAP + 0x50, 0xffffffff, index, 2)
        w(HEAP + 0x68, a), w(HEAP + 0x68 + 0x37f0, b)
        u.mem_write(first + 0x45, b'\x08'), u.mem_write(second + 0x45, b'\x05')
        closed.clear()
        assert call(ps['iso_open'], 0, 0) == (HEAP if want else 0)
        assert closed == ([] if want else [HEAP])
        if want: assert u.mem_read(first + 0x45, 1) == u.mem_read(second + 0x45, 1) == bytes([want])


def check_flac_parser(old, new):
    # flac_parse's choice of a header, run on chains of every mix of scores: stock's, but for the best of those that score 0 or less
    # when nothing was read, unless it's the flush at the end
    from itertools import product
    from unicorn.mips_const import UC_MIPS_REG_S1, UC_MIPS_REG_S2, UC_MIPS_REG_S3, UC_MIPS_REG_S7, UC_MIPS_REG_V0
    parsers, context, at = [machine(image, 0x2000000) for image in (old, new)], 0x2000000, lambda i: 0x2000100 + 64 * i
    for scores in (s for n in range(4) for s in product((-11, -4, 0, 3, 10), repeat=n)):
        for taken, size in product((0, 1), repeat=2):
            chosen = []
            for u in parsers:
                u.mem_write(context, bytes(0x400))
                for i, score in enumerate(scores):
                    u.mem_write(at(i) + 8, struct.pack('<i', score)), u.mem_write(at(i) + 0x38, struct.pack('<I', at(i + 1) if i + 1 < len(scores) else 0))
                for reg, v in (UC_MIPS_REG_V0, at(0) if scores else 0), (UC_MIPS_REG_S1, 4096 + taken), (UC_MIPS_REG_S2, 4096), (UC_MIPS_REG_S3, size), (UC_MIPS_REG_S7, context): u.reg_write(reg, v)
                u.emu_start(0x5b7138, 0x5b7178, count=1000)
                chosen.append(struct.unpack('<I', u.mem_read(context + 12, 4))[0])
            best = at(scores.index(max(scores))) if scores else 0
            assert chosen == ([best, best] if scores and max(scores) > 0 else [0, 0 if taken or not size else best]), (scores, taken, size)


def check_packets(old, new):
    """A packet with side data at its end through avcodec_decode_audio4, a codec of 4096 samples a packet stood in for, and the
    object descriptors of an MPEG-TS program map."""
    MAGIC, (context, internal, codec, packet, frame, data, got) = bytes.fromhex('8c4d9d108e25e9fe'), (HEAP + 0x1000 * i for i in range(7))
    def side(kind, body, last=False):
        return body + struct.pack('>IB', len(body), kind | 0x80 * last)
    def decode(image, *bodies):
        """What the decoder is given of a packet, the samples left of its frame, and the frame's moves: from which sample, how many.
        The codec gives no frame of the packets before it."""
        u, given, moves, heap = player(image), [], [], [HEAP + 0x100000]
        w, r, _, _, _, call = helpers(u)
        def answer(at, a, b, c, d, count, *_):
            if at == 0xadc5e0: u.mem_write(a, bytes(u.mem_read(b, c)))
            if at == 0x7030e0: moves.append((struct.unpack('<i', struct.pack('<I', d))[0], count))
            if at == 0x2800000:
                given.append((r(d + 0x18) - data, r(d + 0x1c)))
                w(b + 0x4c, 4096), w(c, len(given) == len(bodies))
                return r(d + 0x1c)
            if at in (0x6f509c, 0x6f5494):
                heap[0] += 0x1000
                return heap[0]
            return a if at == 0xadc5e0 else 0
        # memcpy, av_samples_copy, the codec, av_malloc and av_mallocz; then av_frame_unref, av_log, the frame's own details and the packet's end
        stub_calls(u, (0xadc5e0, 0x7030e0, 0x2800000, 0x6f509c, 0x6f5494, 0x6ee540, 0x6f229c, 0x6eda90, 0x59500c), answer, 5)
        w(context + 12, codec), w(context + 0x1dc, 1), w(context + 0x40, internal), w(codec + 8, 1, 0, 0x20), w(codec + 0x58, 0x2800000)
        w(context + 0x1a0, 44100, 2)
        for body in bodies:
            w(packet + 0x18, data, len(body))
            u.mem_write(data - 16, bytes(16) + body)
            u.reg_write(UC_MIPS_REG_SP, STACK)
            size = call(0x6174ec, context, frame, got, packet)
            assert size == len(body), (hex(size), len(body))
        return given[-1], r(frame + 0x4c), moves
    song = bytes(range(200))
    for skip, left, moves in ((0, 4096, []), (1024, 3072, [(1024, 3072)]), (-4096, 4096, []), (-1, 4096, []), (-2**31, 4096, [])):
        body = song + side(70, struct.pack('<iIBB', skip, 0, 0, 0), True) + MAGIC
        assert decode(new, body) == ((0, 200), left, moves), skip
        stock = ((0, 200), left if skip >= 0 else 4096 - skip & 0xffffffff, moves if skip >= 0 else [(skip, 4096 - skip & 0xffffffff)])
        assert decode(old, body) == stock, skip
        assert decode(new, body, song) == ((0, 200), left, moves) and decode(old, body, song) == stock, skip  # it waits for the next frame
    two = song + side(70, struct.pack('<iIBB', 5, 0, 0, 0), True) + side(71, b'') + MAGIC
    assert decode(new, two) == decode(old, two) == ((0, 200), 4091, [(5, 4091)])
    assert decode(new, song) == decode(old, song) == ((0, 200), 4096, [])
    for ahead in range(1, 6):  # a list that goes on from 1 to 5 bytes before the packet's start is no list: the decoder gets the packet whole
        body = b'\0' * 4 + b'\x80' * 28
        body += struct.pack('>IB', len(body) - 5 + ahead, 70) + MAGIC
        assert decode(new, body) == ((0, len(body)), 4096, []), ahead
    def lists(image, *counts):
        """Where each object descriptor list of a program map is written, in entries of the array of 16, and the room it is told of."""
        u, seen = player(image), []
        w, r, _, _, _, _ = helpers(u)
        def parse(at, descr, *_):
            if at == 0x5250e4:
                seen.append(((r(descr + 0x98) - (STACK - 0x568 + 0x30)) // 68, r(descr + 0xa4)))
                w(descr + 0xa0, counts[len(seen) - 1])
            return 0
        stub_calls(u, (0x5250e4, 0xadd0c0, 0x6f229c, 0x4df0a8, 0x4df8cc), parse)
        w(context + 0x24, 0xffffffff), w(context + 0x3c, internal), w(internal + 4, codec), w(internal + 0x5c, 1, 1)
        about = bytes([0x1d, 4, 1, 2, 3, 4]) * len(counts)
        section = bytes([2, 0xb0, 0, 0, 1, 0xc1, 0, 0, 0xe1, 0]) + struct.pack('>H', 0xf000 | len(about)) + about + bytes(4)
        u.mem_write(data, section)
        for reg, v in (UC_MIPS_REG_A0, context), (UC_MIPS_REG_A1, data), (UC_MIPS_REG_A2, len(section)), (UC_MIPS_REG_SP, STACK): u.reg_write(reg, v)
        u.emu_start(0x5285d4, 0x5289e0, count=100000)
        assert u.reg_read(UC_MIPS_REG_PC) == 0x5289e0
        return seen
    assert lists(new, 16, 16) == lists(new, 1, 16) == [(0, 16)] and lists(old, 16, 16) == [(0, 16), (16, 16)]
    for counts in (1,), (16,), (0, 3), (0, 0): assert lists(new, *counts) == lists(old, *counts) == [(0, 16)] * len(counts)
