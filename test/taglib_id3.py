#!/usr/bin/env python3
"""TagLib's ID3v2 reader, run under Unicorn: the built libtag_c and libtag (patched by tools/build.py's
patch_id3_frames) with libstdc++, from the build's rootfs.squashfs, libc as Python hooks, and tags built here. Each
case's title, artist, album and cover must read as written; the frame orders are the issue's (#685). --stock reads
the unpatched libraries from stock.squashfs, which must fail. Usage: test/taglib_id3.py BUILD_DIR [--stock]"""
import pathlib, struct, subprocess, sys
from unicorn import Uc, UC_ARCH_MIPS, UC_MODE_MIPS32, UC_MODE_LITTLE_ENDIAN, UC_HOOK_CODE, UC_PROT_ALL
from unicorn.mips_const import (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3, UC_MIPS_REG_V0,
                                UC_MIPS_REG_V1, UC_MIPS_REG_SP, UC_MIPS_REG_RA, UC_MIPS_REG_T9, UC_MIPS_REG_PC)

ARGS = [a for a in sys.argv[1:] if a != '--stock']
BUILD = pathlib.Path(ARGS[0]) if ARGS else None
STOCK = '--stock' in sys.argv
# libstdc++'s locale setup is not on the ID3 path and does not run under this model: a no-op.
NO_OP = {'_ZNSt8ios_base4InitC1Ev', '_ZNSt8ios_base4InitD1Ev'}
STUBS, HEAP, STACK, DONE = 0x10800000, 0x11000000, 0x12200000, 0x12f00000
PT_LOAD, PT_DYNAMIC = 1, 2
DT = dict(NULL=0, PLTRELSZ=2, PLTGOT=3, STRTAB=5, SYMTAB=6, REL=17, RELSZ=18, JMPREL=23, INIT_ARRAY=25,
          INIT_ARRAYSZ=27, MIPS_LOCAL_GOTNO=0x7000000a, MIPS_SYMTABNO=0x70000011, MIPS_GOTSYM=0x70000013)
A = (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3)


class Module:
    def __init__(self, name, raw, base):
        self.name, self.base, self.raw = name, base, raw
        phoff, = struct.unpack_from('<I', raw, 0x1c)
        phentsize, phnum = struct.unpack_from('<HH', raw, 0x2a)
        loads = []
        for i in range(phnum):
            t, off, vaddr, _, filesz, memsz = struct.unpack_from('<6I', raw, phoff + i*phentsize)
            if t == PT_LOAD: loads.append((vaddr, off, filesz, memsz))
            if t == PT_DYNAMIC: self.dyn = vaddr
        self.lo = min(v for v, *_ in loads) & ~0xfff
        self.hi = (max(v + m for v, _, _, m in loads) + 0xfff) & ~0xfff
        self.image = bytearray(self.hi - self.lo)
        for v, off, fs, _ in loads: self.image[v - self.lo: v - self.lo + fs] = raw[off: off + fs]
        self.d, at = {}, self.dyn - self.lo
        while True:
            tag, val = struct.unpack_from('<II', self.image, at); at += 8
            if tag == DT['NULL']: break
            self.d.setdefault(tag, val)
        strtab, symtab = self.d[DT['STRTAB']] - self.lo, self.d[DT['SYMTAB']] - self.lo
        self.syms = []
        for k in range(self.d[DT['MIPS_SYMTABNO']]):
            name_o, value, _, info, _, shndx = struct.unpack_from('<IIIBBH', self.image, symtab + 16*k)
            end = self.image.index(b'\0', strtab + name_o)
            self.syms.append((self.image[strtab + name_o:end].decode(), value, shndx, info >> 4))

    def rels(self):
        for addr, size in ((DT['REL'], DT['RELSZ']), (DT['JMPREL'], DT['PLTRELSZ'])):
            if addr in self.d and size in self.d:
                for k in range(self.d[size] // 8):
                    off, info = struct.unpack_from('<II', self.image, self.d[addr] - self.lo + 8*k)
                    yield off, info >> 8, info & 0xff


class Runtime:
    def __init__(self, files, libs):
        u = self.u = Uc(UC_ARCH_MIPS, UC_MODE_MIPS32 | UC_MODE_LITTLE_ENDIAN)
        self.files, self.fds, self.allocs = files, {}, {}
        self.stub_at, self.stub_names, self.next_stub, self.heap = {}, {}, STUBS, HEAP
        for base, size in ((STUBS, 0x10000), (HEAP, 0x1000000), (STACK - 0x100000, 0x100000), (DONE & ~0xfff, 0x1000)):
            u.mem_map(base, size, UC_PROT_ALL)
        self.errno = self.alloc(16)
        self.mods = [Module(n, raw, b) for n, raw, b in libs]
        self.tls = {}
        for k, m in enumerate(self.mods):
            m.id = k + 1
            self.tls[m.id] = self.alloc(0x1000)
            u.mem_map(m.base + m.lo, m.hi - m.lo, UC_PROT_ALL)
            u.mem_write(m.base + m.lo, bytes(m.image))
        self.exported = {}
        for m in self.mods:
            for name, value, shndx, bind in m.syms:
                if shndx and name and bind in (1, 2): self.exported.setdefault(name, m.base + value)
        for m in self.mods: self.relocate(m)
        u.hook_add(UC_HOOK_CODE, self.on_code, begin=STUBS, end=STUBS + 0xffff)
        for m in self.mods:
            arr = m.d.get(DT['INIT_ARRAY'])
            for k in range(m.d.get(DT['INIT_ARRAYSZ'], 0) // 4 if arr else 0):
                fn, = struct.unpack('<I', u.mem_read(m.base + arr + 4*k, 4))
                if fn not in (0, 0xffffffff): self.call(fn)

    def alloc(self, n):
        p = self.heap; self.heap = (p + n + 15) & ~15; self.allocs[p] = n; return p

    def put(self, s):
        b = s.encode() + b'\0'; p = self.alloc(len(b)); self.u.mem_write(p, b); return p

    def cstr(self, p):
        out = bytearray()
        while (c := self.u.mem_read(p + len(out), 1)[0]): out.append(c)
        return bytes(out)

    def word(self, p): return struct.unpack('<I', self.u.mem_read(p, 4))[0]

    def resolve(self, name):
        if name in self.exported and name not in NO_OP: return self.exported[name]
        if name not in self.stub_names:
            self.stub_names[name] = self.next_stub; self.stub_at[self.next_stub] = name; self.next_stub += 8
        return self.stub_names[name]

    def relocate(self, m):
        u, got = self.u, m.d[DT['PLTGOT']]
        for k in range(m.d.get(DT['MIPS_LOCAL_GOTNO'], 0)):  # local GOT entries: the loader adds the base
            p = m.base + got + 4*k
            u.mem_write(p, struct.pack('<I', (self.word(p) + m.base) & 0xffffffff))
        gotsym = m.d[DT['MIPS_GOTSYM']]
        for idx in range(gotsym, len(m.syms)):  # global GOT entries hold each dynamic symbol's address
            name, value, shndx, _ = m.syms[idx]
            S = m.base + value if shndx else self.resolve(name)
            u.mem_write(m.base + got + 4*(m.d[DT['MIPS_LOCAL_GOTNO']] + idx - gotsym), struct.pack('<I', S & 0xffffffff))
        for off, sym, typ in m.rels():
            where = m.base + off
            if typ == 0: continue
            if sym:
                name, value, shndx, _ = m.syms[sym]
                S = m.base + value if shndx else self.resolve(name)
            else:
                S = m.base
            if typ == 3:  # REL32
                u.mem_write(where, struct.pack('<I', (S + self.word(where)) & 0xffffffff))
            elif typ in (127, 51):  # JUMP_SLOT, GLOB_DAT
                u.mem_write(where, struct.pack('<I', S & 0xffffffff))
            elif typ == 38:  # TLS_DTPMOD32: the module's id
                u.mem_write(where, struct.pack('<I', m.id))
            elif typ == 39:  # TLS_DTPREL32: an offset in the module's block
                v = m.syms[sym][1] if sym else 0
                u.mem_write(where, struct.pack('<I', (v + self.word(where)) & 0xffffffff))
            else:
                raise AssertionError(f'{m.name}: relocation type {typ} at {off:#x}')

    def call(self, fn, *args):
        u = self.u
        for reg, v in zip(A, args): u.reg_write(reg, v & 0xffffffff)
        u.reg_write(UC_MIPS_REG_SP, STACK - 0x100)
        u.reg_write(UC_MIPS_REG_RA, DONE)
        u.reg_write(UC_MIPS_REG_T9, fn)
        u.emu_start(fn, DONE, count=300_000_000)
        assert u.reg_read(UC_MIPS_REG_PC) == DONE, 'did not return'
        return u.reg_read(UC_MIPS_REG_V0)

    def arg(self, i):
        return self.u.reg_read(A[i]) if i < 4 else self.word(self.u.reg_read(UC_MIPS_REG_SP) + 16 + 4*(i-4))

    def ret(self, v):
        self.u.reg_write(UC_MIPS_REG_V0, v & 0xffffffff)

    def on_code(self, u, addr, size, _):
        name = self.stub_at.get(addr)
        if name is None: return
        HANDLERS[name](self)
        u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))


def _memcpy(rt):
    d, s, n = rt.arg(0), rt.arg(1), rt.arg(2)
    if n: rt.u.mem_write(d, bytes(rt.u.mem_read(s, n)))
    rt.ret(d)


def _strlen(rt): rt.ret(len(rt.cstr(rt.arg(0))))


def _malloc(rt): rt.ret(rt.alloc(rt.arg(0)))


def _realloc(rt):
    p, n = rt.arg(0), rt.arg(1); q = rt.alloc(n)
    if p: rt.u.mem_write(q, bytes(rt.u.mem_read(p, min(n, rt.allocs.get(p, n)))))
    rt.ret(q)


def _fopen64(rt):
    path = rt.cstr(rt.arg(0)).decode()
    if path not in rt.files: rt.ret(0); return
    fp = rt.alloc(16); rt.fds[fp] = {'data': rt.files[path], 'pos': 0}; rt.ret(fp)


def _fread(rt):
    buf, size, n, fp = rt.arg(0), rt.arg(1), rt.arg(2), rt.arg(3)
    f = rt.fds[fp]; chunk = f['data'][f['pos']:f['pos'] + size * n]
    if chunk: rt.u.mem_write(buf, chunk)
    f['pos'] += len(chunk); rt.ret(len(chunk) // size if size else 0)


def _fseeko64(rt):
    fp, off, whence = rt.arg(0), rt.arg(2) | rt.arg(3) << 32, rt.arg(4)
    f = rt.fds[fp]
    f['pos'] = {0: 0, 1: f['pos'], 2: len(f['data'])}[whence] + off
    rt.ret(0)


def _ftello64(rt):  # a 64-bit offset: $v0 low, $v1 high
    pos = rt.fds[rt.arg(0)]['pos']
    rt.ret(pos & 0xffffffff); rt.u.reg_write(UC_MIPS_REG_V1, pos >> 32)


def _tls_get_addr(rt):
    ti = rt.arg(0); rt.ret(rt.tls[rt.word(ti)] + rt.word(ti + 4))


def _memcmp(rt):
    n = rt.arg(2); x, y = bytes(rt.u.mem_read(rt.arg(0), n)), bytes(rt.u.mem_read(rt.arg(1), n))
    rt.ret((x > y) - (x < y))


def _strcmp(rt):
    x, y = rt.cstr(rt.arg(0)), rt.cstr(rt.arg(1)); rt.ret((x > y) - (x < y))


def _strchr(rt):
    s, c = rt.arg(0), rt.arg(1) & 255
    i = (rt.cstr(s) + b'\0').find(bytes([c]))
    rt.ret(0 if i < 0 else s + i)


def _memchr(rt):
    s, c, n = rt.arg(0), rt.arg(1) & 255, rt.arg(2)
    i = bytes(rt.u.mem_read(s, n)).find(bytes([c]))
    rt.ret(0 if i < 0 else s + i)


def _memset(rt):
    d, c, n = rt.arg(0), rt.arg(1), rt.arg(2)
    if n: rt.u.mem_write(d, bytes([c & 255]) * n)
    rt.ret(d)


def _nop(rt): rt.ret(0)


HANDLERS = {
    '__tls_get_addr': _tls_get_addr, 'memcpy': _memcpy, 'memmove': _memcpy, 'memset': _memset,
    'memcmp': _memcmp, 'memchr': _memchr, 'strlen': _strlen, 'strcmp': _strcmp, 'strchr': _strchr,
    'malloc': _malloc, '_Znwj': _malloc, 'calloc': lambda rt: rt.ret(rt.alloc(rt.arg(0) * rt.arg(1))),
    'realloc': _realloc, 'free': _nop, '_ZdlPv': _nop, '_ZdlPvj': _nop,
    'fopen64': _fopen64, 'fread': _fread, 'fseeko64': _fseeko64, 'ftello64': _ftello64, 'fclose': _nop,
    'access': lambda rt: rt.ret(0 if rt.cstr(rt.arg(0)).decode() in rt.files else -1),
    '__errno_location': lambda rt: rt.ret(rt.errno), '__cxa_atexit': _nop, '__cxa_finalize': _nop,
    '_ZNSt8ios_base4InitC1Ev': _nop, '_ZNSt8ios_base4InitD1Ev': _nop, 'usleep': _nop,
    '__pthread_key_create': _nop, 'pthread_once': _nop, 'pthread_mutex_lock': _nop, 'pthread_mutex_unlock': _nop,
    'pthread_getspecific': _nop, 'pthread_setspecific': _nop, 'pthread_key_create': _nop,
}


def _wmemset(rt):
    d, c, n = rt.arg(0), rt.arg(1), rt.arg(2)
    for k in range(n): rt.u.mem_write(d + 4*k, struct.pack('<I', c & 0xffffffff))
    rt.ret(d)


def _wmemcpy(rt):
    d, s, n = rt.arg(0), rt.arg(1), rt.arg(2)
    if n: rt.u.mem_write(d, bytes(rt.u.mem_read(s, 4*n)))
    rt.ret(d)


def _wmemcmp(rt):
    n = rt.arg(2)
    x, y = bytes(rt.u.mem_read(rt.arg(0), 4*n)), bytes(rt.u.mem_read(rt.arg(1), 4*n))
    rt.ret((x > y) - (x < y))


def _wcslen(rt):
    p, n = rt.arg(0), 0
    while rt.word(p + 4*n): n += 1
    rt.ret(n)


def _strrchr(rt):
    s, c = rt.arg(0), rt.arg(1) & 255
    i = (rt.cstr(s) + b'\0').rfind(bytes([c]))
    rt.ret(0 if i < 0 else s + i)


def _strdup(rt):
    b = rt.cstr(rt.arg(0)); p = rt.alloc(len(b) + 1)
    rt.u.mem_write(p, b + b'\0'); rt.ret(p)


HANDLERS.update({
    'wmemset': _wmemset, 'wmemcpy': _wmemcpy, 'wmemmove': _wmemcpy, 'wmemcmp': _wmemcmp, 'wcslen': _wcslen,
    'strrchr': _strrchr, 'strdup': _strdup, 'strcasecmp': lambda rt: _strcmp(rt),
    'fileno': lambda rt: rt.ret(3), 'fflush': _nop, 'clearerr': _nop,
})
# Single-threaded: locks are free and once-controls do nothing.
for _n in ('pthread_mutex_init', 'pthread_mutex_destroy', 'pthread_mutexattr_init', 'pthread_mutexattr_settype',
           'pthread_mutexattr_destroy', 'pthread_self', 'pthread_attr_init', 'pthread_attr_destroy', 'sched_yield',
           'pthread_cond_broadcast', 'pthread_cond_signal', 'pthread_key_delete'):
    HANDLERS.setdefault(_n, _nop)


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


AUDIO = b'\xff\xfb\x90\0' + bytes(400)  # one MPEG frame: the file is an MP3, not just a tag


def read(data, libs):
    rt = Runtime({'/mnt/mmc/a.mp3': data + AUDIO}, libs)
    f = rt.call(rt.exported['taglib_file_new'], rt.put('/mnt/mmc/a.mp3'))
    t = rt.call(rt.exported['taglib_file_tag'], f)
    out = {k: rt.cstr(rt.call(rt.exported['taglib_tag_' + k], t)).decode('utf-8', 'replace') for k in ('title', 'artist', 'album')}
    prop = rt.call(rt.exported['taglib_complex_property_get'], f, rt.put('PICTURE'))
    out['cover'] = b''
    if prop:
        pd = rt.alloc(20)  # TagLib_Complex_Property_Picture_Data: mimeType, description, pictureType, data, size
        rt.call(rt.exported['taglib_picture_from_complex_property'], prop, pd)
        dp, n = rt.word(pd + 12), rt.word(pd + 16)
        out['cover'] = bytes(rt.u.mem_read(dp, n)) if dp and n else b''
    return out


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


def squash(path):
    """A file from the build's rootfs.squashfs, or from its stock.squashfs with --stock."""
    image = BUILD/('stock.squashfs' if STOCK else 'rootfs.squashfs')
    return subprocess.check_output(['unsquashfs', '-cat', str(image), path])


def main():
    if BUILD is None:
        print(__doc__); return 2
    raw = {n: squash(p) for n, p in (('libtag_c', 'usr/lib/libtag_c.so.2.0.1'), ('libtag', 'usr/lib/libtag.so.2.0.1'), ('libstdc++', 'lib/libstdc++.so.6.0.28'))}
    libs = [('libtag_c', raw['libtag_c'], 0x10000000), ('libtag', raw['libtag'], 0x10100000), ('libstdc++', raw['libstdc++'], 0x10400000)]
    failures = 0
    for name, data, want in cases():
        got = read(data, libs)
        cover = got.pop('cover')
        if got != {k: want[k] for k in ('title', 'artist', 'album')} or cover != want['cover']:
            failures += 1
            print(f'FAIL {name}: read {got}, cover {len(cover)} bytes; want {want["title"]!r}, {want["artist"]!r}, {want["album"]!r}, cover {len(want["cover"])} bytes')
    print('stock' if STOCK else 'patched', 'failures', failures, 'of', len(list(cases())))
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
