#!/usr/bin/env python3
"""TagLib's readers of ID3v2, APEv2, DSDIFF, WavPack, FLAC and MP4 files, run by test/hci_emu.py's Emu: a small MIPS program reads each case's title, artist, album and
cover through the build's libtag_c and libtag, with the real ld.so and libc of the same image. The image is the build's
rootfs.squashfs, whose libraries carry tools/build.py's patch_id3_frames; --stock reads stock.squashfs instead, which must
fail. Each case's text and cover bytes must read as written; the frame orders are the issue's (#685), and an APEv2 tag over 30 MB is none.
A length that leads back to bytes already read ends the read (patch_lengths); stock never ends it, or copies the rest again and again. Usage:
test/taglib_id3.py BUILD_DIR [--stock]"""
import pathlib, struct, subprocess, sys, tempfile
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]/'tools'))
from build import FLAGS
from hci_emu import Emu

ARGS = [a for a in sys.argv[1:] if a != '--stock']
BUILD = pathlib.Path(ARGS[0]) if ARGS else None
STOCK = '--stock' in sys.argv
AUDIO = b'\xff\xfb\x90\0' + bytes(400)  # one MPEG frame: the file is an MP3, not just a tag
# Each tag's text, then the cover's bytes, one hex line each: hex keeps every byte exact through the emulator's log.
DRIVER = r'''
int printf(const char *, ...); int fflush(void *);
void *taglib_file_new(const char *); void *taglib_file_tag(void *);
char *taglib_tag_title(void *), *taglib_tag_artist(void *), *taglib_tag_album(void *);
void *taglib_complex_property_get(void *, const char *);
struct pic { char *mime, *desc, *type, *data; unsigned size; };
void taglib_picture_from_complex_property(void *, struct pic *);
static void hex(const unsigned char *p, unsigned n) {
    for (unsigned i = 0; i < n; i++) printf("%02x", p[i]);
    printf("\n");
}
static void text(const char *s) {
    unsigned n = 0;
    while (s[n]) n++;
    hex((const unsigned char *)s, n);
}
int main(int argc, char **argv) {
    void *f = taglib_file_new(argv[1]), *t = f ? taglib_file_tag(f) : 0;
    if (!t) return 3;
    void *p = taglib_complex_property_get(f, "PICTURE");
    struct pic d = { 0 };
    if (p) taglib_picture_from_complex_property(p, &d);
    text(taglib_tag_title(t));
    text(taglib_tag_artist(t));
    text(taglib_tag_album(t));
    hex((const unsigned char *)d.data, d.size);
    fflush(0);
    return 0;
}
'''


def syncsafe(n): return bytes([n >> 21 & 127, n >> 14 & 127, n >> 7 & 127, n & 127])
IMG = bytes(range(256)) * 8


def frame(v, fid, body):
    if v == 2: return fid + struct.pack('>I', len(body))[1:] + body
    return fid + (syncsafe(len(body)) if v == 4 else struct.pack('>I', len(body))) + b'\0\0' + body


def text(v, fid, s): return frame(v, fid.encode(), b'\0' + s.encode('latin-1'))


def pic(v): return frame(2, b'PIC', b'\0JPG\3cover\0' + IMG) if v == 2 else frame(v, b'APIC', b'\0image/jpeg\0\3cover\0' + IMG)


def tag(v, frames, flags=0, ext=b'', pad=64):
    body = ext + b''.join(frames) + bytes(pad)
    return b'ID3' + bytes([v, 0, flags]) + syncsafe(len(body)) + body


def cases():
    rows = [  # the issue's five frame orders, each with a v2.2 PIC among them
        ([('TT2', 'Song'), ('TP1', 'Art'), ('TAL', 'Album'), ('TYE', '2024'), 'PIC', ('TCO', 'Rock')], ('Song', 'Art', 'Album')),
        ([('TT2', 'Song'), ('TAL', 'Album'), ('TYE', '2024'), 'PIC', ('TP1', 'Art'), ('TCO', 'Rock')], ('Song', 'Art', 'Album')),
        ([('TCO', 'Rock'), ('TRK', '1'), ('COM', 'x'), 'PIC', ('TAL', 'Album'), ('TP1', 'Art')], ('', 'Art', 'Album')),
        ([('TT2', 'Song'), ('TCO', 'Rock'), 'PIC', ('TP1', 'Art'), ('TP2', 'Band')], ('Song', 'Art', '')),
        ([('TT2', 'Song'), ('TP1', 'Art'), ('TAL', 'Album'), ('TCO', 'Rock'), ('COM', 'x')], ('Song', 'Art', 'Album')),
    ]
    for k, (order, want) in enumerate(rows):
        frames = [pic(2) if x == 'PIC' else text(2, *x) for x in order]
        yield f'v2.2 issue row {k + 1}', tag(2, frames), dict(zip(('title', 'artist', 'album'), want), cover=IMG if 'PIC' in order else b'')
    v4 = [text(4, 'TIT2', 'Song'), frame(4, b'WCOM', b''), text(4, 'TPE1', 'Art'), text(4, 'TALB', 'Album')]
    yield 'v2.4 empty WCOM', tag(4, v4), dict(title='Song', artist='Art', album='Album', cover=b'')
    yield 'v2.4 empty WCOM then padding', tag(4, [text(4, 'TIT2', 'Song'), frame(4, b'WCOM', b'')], pad=200), dict(title='Song', artist='', album='', cover=b'')
    yield 'v2.4 empty WCOM, PIC after', tag(4, [text(4, 'TIT2', 'Song'), frame(4, b'WCOM', b''), pic(4), text(4, 'TPE1', 'Art')]), dict(title='Song', artist='Art', album='', cover=IMG)
    for n in range(5):
        yield f'v2.2 PIC of {n} bytes', tag(2, [text(2, 'TT2', 'Song'), frame(2, b'PIC', bytes(n)), text(2, 'TP1', 'Art')]), dict(title='Song', artist='Art', album='', cover=b'')
    body = b''.join([text(3, 'TIT2', 'Song'), text(3, 'TPE1', 'Art\xffist'), text(3, 'TALB', 'Album')]) + bytes(64)
    body = body.replace(b'\xff', b'\xff\x00')  # whole-tag unsynchronisation, flag 0x80
    yield 'v2.3 unsynchronised', b'ID3\x03\x00\x80' + syncsafe(len(body)) + body, dict(title='Song', artist='Art\xffist', album='Album', cover=b'')
    yield 'v2.4 extended header', tag(4, [text(4, 'TIT2', 'Song'), text(4, 'TPE1', 'Art'), text(4, 'TALB', 'Album')], flags=0x40, ext=syncsafe(6) + b'\x01\x00'), dict(title='Song', artist='Art', album='Album', cover=b'')
    part = frame(3, b'CHAP', b'c1\0' + bytes(16) + text(3, 'TIT2', 'Part'))
    contents = frame(3, b'CTOC', b'toc\0\3\1c1\0' + text(3, 'TIT2', 'Parts'))
    book = [text(3, 'TIT2', 'Song'), part, contents, text(3, 'TALB', 'Album'), pic(3)]
    yield 'chapters', tag(3, book), dict(title='Song', artist='', album='Album', cover=IMG)
    for fid, head in (b'CHAP', bytes(17)), (b'CTOC', b'\0\3\0'):  # each in the one before, 30,000 deep: the reader took a stack frame for each
        deep = b''.join(fid + struct.pack('>I', n * (10 + len(head)) - 10) + b'\0\0' + head for n in range(30000, 0, -1))
        yield f'{fid.decode()} in itself', tag(3, [text(3, 'TIT2', 'Song'), deep, text(3, 'TALB', 'Album')]), dict(title='Song', artist='', album='Album', cover=b'')
    yield 'frame past the tag', tag(4, [text(4, 'TIT2', 'Song'), b'TPE1' + syncsafe(900) + b'\0\0\0Art']), dict(title='Song', artist='', album='', cover=b'')
    yield 'data length indicator, size 4', tag(4, [text(4, 'TIT2', 'Song'), b'TRCK' + syncsafe(4) + b'\0\x01' + bytes(4), text(4, 'TPE1', 'Art')]), dict(title='Song', artist='Art', album='', cover=b'')


def ape(size=0):
    """An APEv2 tag at a file's end with one item, a title: of size bytes in all, its footer's 32 among them, or as few
    as it takes. A larger one has a second item, binary as a cover is, for the rest."""
    item = lambda key, value, kind=0: struct.pack('<2I', len(value), kind) + key + b'\0' + value
    items = [item(b'Title', b'Ape song')]
    if size: items.append(item(b'Rest', bytes(size - 32 - len(items[0]) - len(item(b'Rest', b''))), 2))
    body = b''.join(items)
    return body + b'APETAGEX' + struct.pack('<4I', 2000, len(body) + 32, len(items), 0) + bytes(8)


APE_MAX = (30 << 20) + 32  # a tag's items and its footer


def ape_cases():
    yield 'APEv2 tag', ape(), 'Ape song'
    yield 'APEv2 tag of the most', ape(APE_MAX), 'Ape song'
    yield 'APEv2 tag a byte over', ape(APE_MAX + 1), ''


def chunk(name, body, size=None):
    """A DSDIFF chunk: a 64-bit size, body's unless given."""
    return name + struct.pack('>q', len(body) if size is None else size) + body


def dff(*chunks): return chunk(b'FRM8', b'DSD ' + b''.join(chunks))


def wavpack(size, samples=0):
    """A WavPack block of size bytes after its first 8: samples of 16-bit stereo at 44.1 kHz, the first and last of its frame."""
    return b'wvpk' + struct.pack('<IHBBIIIII', size & 0xffffffff, 0x410, 0, 0, samples, 0, samples, 9 << 23 | 0x1801, 0) + bytes(max(size - 24, 0))


def flac(*fields, first=34):
    """A FLAC of a STREAMINFO and a comment block of 4 KB: (length, text) fields and a count of 1,000. first: the size
    its STREAMINFO is said to be."""
    body = (struct.pack('<II', 0, 1000) + b''.join(struct.pack('<I', n) + text for n, text in fields)).ljust(4096, b'\0')
    info = struct.pack('>HH', 4096, 4096) + bytes(6) + bytes([0x0a, 0xc4, 0x42, 0xf0]) + struct.pack('>I', 44100) + bytes(16)
    return b'fLaC' + struct.pack('>I', first) + info + struct.pack('>I', 0x84 << 24 | len(body)) + body


def m4a(title):
    """An M4A whose title item holds title, with a freeform item of a 3-letter name (its name atom is 15 bytes) and an artist."""
    box = lambda name, body: struct.pack('>I', len(body) + 8) + name + body
    data = lambda text: box(b'data', struct.pack('>II', 1, 0) + text)
    free = box(b'----', box(b'mean', bytes(4) + b'com.apple.iTunes') + box(b'name', bytes(4) + b'BPM') + data(b'120'))
    ilst = box(b'ilst', box(b'\xa9nam', title(data)) + free + box(b'\xa9ART', data(b'Art')))
    meta = box(b'meta', bytes(4) + box(b'hdlr', bytes(8) + b'mdirappl' + bytes(9)) + ilst)
    return box(b'ftyp', b'M4A \0\0\0\0M4A mp42isom') + box(b'moov', box(b'mvhd', bytes(100)) + box(b'udta', meta)) + box(b'mdat', bytes(16))


SHORT_ATOM = struct.pack('>I', 12) + b'data' + struct.pack('>I', 1)  # a data atom without its last 4 bytes


def length_cases():
    """(name, file, bytes, title and artist), with None where the file is refused: a true length of each kind, then one that leads back."""
    prop = chunk(b'PROP', b'SND ' + chunk(b'FS  ', struct.pack('>I', 2822400)))
    diin = chunk(b'DIIN', chunk(b'DITI', struct.pack('>I', 4) + b'Song') + chunk(b'DIAR', struct.pack('>I', 3) + b'Art') + b'\0')
    back, data = chunk(b'ABCD', b'', -12), chunk(b'DSD ', bytes(64))
    yield 'DSDIFF', 'a.dff', dff(prop, diin, data), ('Song', 'Art')
    for name, body in (('root', dff(diin, back)), ('PROP', dff(diin, chunk(b'PROP', b'SND ' + back + bytes(40)), data)),
                       ('DIIN', dff(prop, chunk(b'DIIN', back + bytes(40)), data)), ('DST', dff(prop, diin, chunk(b'DST ', back + bytes(40))))):
        yield f'DSDIFF, a negative size in {name}', 'a.dff', body, None
    yield 'WavPack', 'a.flac', wavpack(24) + wavpack(64, 44100) + ape(), ('Ape song', '')
    yield 'WavPack, a size that wraps to 0', 'a.flac', wavpack(-8) + ape(), ('Ape song', '')
    song, art = (10, b'TITLE=Song'), (10, b'ARTIST=Art')
    yield 'FLAC', 'a.flac', flac(song, art), ('Song', 'Art')
    yield 'FLAC, a first block of 16 MB', 'a.flac', flac(song, art, first=0xffffff), None
    yield 'FLAC, a length that wraps', 'a.flac', flac(song, art, (0xfffffffc, b'TITLE=Again')), ('Song', 'Art')
    yield 'MP4', 'a.m4a', m4a(lambda data: data(b'Song') + data(b'')), ('Song, ', 'Art')
    yield 'MP4, a data atom of 12 bytes', 'a.m4a', m4a(lambda data: data(b'Song') + SHORT_ATOM * 2), ('Song, , ', 'Art')


def unpack(image, root):
    """The image's lib and usr/lib: the dynamic loader, libc and the TagLib libraries as the device has them."""
    subprocess.run(['unsquashfs', '-no-progress', '-d', str(root), '-f', str(image), 'lib', 'usr/lib'], check=True,
                   stdout=subprocess.DEVNULL)


def driver(build, root, work):
    """The driver, compiled and linked as the device's programs are, against the image's libtag_c and libc."""
    flags = [f for f in FLAGS if f not in ('-mno-abicalls', '-G0')] + ['-mnan=2008', '-mabs=2008', '-mabicalls']
    (work/'driver.c').write_text(DRIVER)
    subprocess.run(['clang', *flags, '-c', str(work/'driver.c'), '-o', str(work/'driver.o')], check=True)
    libs = [root/'usr/lib/libtag_c.so.2.0.1', root/'lib/libc-2.28.so']
    subprocess.run(['ld.lld', '-m', 'elf32ltsmip', '-e', '__start', '--image-base=0x400000', '--allow-shlib-undefined', '--dynamic-linker',
                    '/lib/ld-linux-mipsn8.so.1', str(work/'driver.o'), str(build/'start.o'), *map(str, libs),
                    '-o', str(work/'driver')], check=True)
    return work/'driver'


def read(exe, root, work, data, tail=b'', name=None):
    """The title, artist, album and cover bytes the driver reads from one file, data before its frame and tail after it,
    or data alone as name; None when its output is short, 'no end' when it is still reading after 20 s, or how
    it crashed."""
    mmc = work/'mmc'
    mmc.mkdir(exist_ok=True)
    (mmc/(name or 'a.mp3')).write_bytes(data if name else data + AUDIO + tail)
    log, mem = work/'out.log', work/'meminfo'
    mem.write_text('MemTotal:         118000 kB\nMemFree:           20480 kB\n')  # Shanling's FLAC reader asks for it
    e = Emu(exe, root, work, log=log, fsmap={'/mnt/mmc': str(mmc), '/proc/meminfo': str(mem)}, argv=('driver', f'/mnt/mmc/{name or "a.mp3"}'), env=('LC_ALL=C',))
    try:
        e.until(lambda: e.exited is not None, 20)
    except RuntimeError as crash:
        return str(crash)
    finally:
        e.out.close()
    if e.exited is None: return 'no end'
    lines = log.read_bytes().decode('utf-8', 'replace').split('\n')
    if len(lines) < 5: return None
    try:
        title, artist, album, cover = (bytes.fromhex(x) for x in lines[:4])
    except ValueError:
        return None
    return title.decode('utf-8', 'replace'), artist.decode('utf-8', 'replace'), album.decode('utf-8', 'replace'), cover


def main():
    if BUILD is None:
        print(__doc__); return 2
    cs = list(cases())
    failures = 0
    with tempfile.TemporaryDirectory(prefix='q2-taglib-') as scratch:
        work = pathlib.Path(scratch)
        root = work/'root'
        unpack(BUILD/('stock.squashfs' if STOCK else 'rootfs.squashfs'), root)
        exe = driver(BUILD, root, work)
        for name, data, want in cs:
            got = read(exe, root, work, data)
            if got != (want['title'], want['artist'], want['album'], want['cover']):
                failures += 1
                shown = got[:3] + (len(got[3]),) if isinstance(got, tuple) else got
                print(f'FAIL {name}: read {shown}, want {(want["title"], want["artist"], want["album"], len(want["cover"]))}')
        artist = tag(4, [text(4, 'TPE1', 'Art')])  # the file's ID3v2 tag still reads
        for name, tail, title in ape_cases():
            cs.append(name)
            got = read(exe, root, work, artist, tail)
            if got != (title, 'Art', '', b''):
                failures += 1
                print(f'FAIL {name}: read {got and got[:3]}, want {(title, "Art", "")}')
        for name, file, data, want in length_cases():
            cs.append(name)
            got = read(exe, root, work, data, name=file)
            if got != (want and (*want, '', b'')):
                failures += 1
                print(f'FAIL {name}: read {got}, want {want}')
    print('stock' if STOCK else 'patched', 'failures', failures, 'of', len(cs))
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
