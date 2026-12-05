#!/usr/bin/env python3
"""TagLib's ID3v2 reader, run by test/hci_emu.py's Emu: a small MIPS program reads each case's title, artist, album and
cover through the build's libtag_c and libtag, with the real ld.so and libc of the same image. The image is the build's
rootfs.squashfs, whose libraries carry tools/build.py's patch_id3_frames; --stock reads stock.squashfs instead, which must
fail. Each case's text and cover bytes must read as written; the frame orders are the issue's (#685). Usage:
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
    void *f = taglib_file_new(argv[1]), *t = taglib_file_tag(f);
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
    yield 'frame past the tag', tag(4, [text(4, 'TIT2', 'Song'), b'TPE1' + syncsafe(900) + b'\0\0\0Art']), dict(title='Song', artist='', album='', cover=b'')
    yield 'data length indicator, size 4', tag(4, [text(4, 'TIT2', 'Song'), b'TRCK' + syncsafe(4) + b'\0\x01' + bytes(4), text(4, 'TPE1', 'Art')]), dict(title='Song', artist='Art', album='', cover=b'')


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


def read(exe, root, work, data):
    """The title, artist, album and cover bytes the driver reads from one file, or None when its output is short."""
    mmc = work/'mmc'
    mmc.mkdir(exist_ok=True)
    (mmc/'a.mp3').write_bytes(data + AUDIO)
    log = work/'out.log'
    e = Emu(exe, root, work, log=log, fsmap={'/mnt/mmc': str(mmc)}, argv=('driver', '/mnt/mmc/a.mp3'), env=('LC_ALL=C',))
    e.until(lambda: e.exited is not None, 20)
    e.out.close()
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
                shown = None if got is None else got[:3] + (len(got[3]),)
                print(f'FAIL {name}: read {shown}, want {(want["title"], want["artist"], want["album"], len(want["cover"]))}')
    print('stock' if STOCK else 'patched', 'failures', failures, 'of', len(cs))
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
