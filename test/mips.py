"""The MIPS harness test/*.py's Unicorn runners share: an ELF's LOAD pages, a machine, words, a call, PLT stubs."""
import ctypes
import mmap
import pathlib
import re
import struct
import subprocess
import sys
import tempfile
import weakref

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]/'tools'))
from build import segments  # noqa: E402
from unicorn import Uc, UC_ARCH_MIPS, UC_MODE_MIPS32, UC_MODE_LITTLE_ENDIAN, UC_PROT_ALL, UC_PROT_EXEC, UC_PROT_READ  # noqa: E402
from unicorn.mips_const import (UC_CPU_MIPS32_24KF, UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2,  # noqa: E402
                                UC_MIPS_REG_A3, UC_MIPS_REG_CP0_STATUS, UC_MIPS_REG_F12, UC_MIPS_REG_PC, UC_MIPS_REG_RA,
                                UC_MIPS_REG_SP, UC_MIPS_REG_T9, UC_MIPS_REG_V0)

# The player runners' (xfade_player.py, bt_resample.py) return address, import stubs, heap and stack top.
DONE, STUBS, HEAP, STACK = 0x2000000, 0x2800000, 0x3000000, 0x50f0000


def elf_loader(*images, load=0, shared=False):
    """Prepare the LOAD pages and bytes once for any number of independent machines.

    A linker script may place text, rodata and data in separate LOAD segments sharing their boundary
    page. Mapping every segment independently rejects that valid ELF; skipping its mem_write would
    silently lose content.
    """
    pages, loads, code = set(), [], []
    for image in images:
        writable = False
        if shared:
            image = memoryview(image)
        for _, (kind, off, base, _, filesz, memsz, flags, _) in segments(image):
            if kind != 1 or not memsz:
                continue
            base += load
            assert filesz <= memsz and off + filesz <= len(image)
            assert all(base + memsz <= a or a + n <= base for a, n, _ in loads), 'overlapping LOAD data'
            pages.update(range(base & ~4095, (base + memsz + 4095) & ~4095, 4096))
            loads.append((base, memsz, image[off:off + filesz]))
            # A payload (build.py append_payload) is read-only here too. Stock's own code, before its data,
            # isn't: demo's theme code writes it, after an mprotect that these runners don't model.
            if writable and not flags & 2:
                code.append((base & ~4095, (base + memsz + 4095 & ~4095) - (base & ~4095)))
            writable = writable or bool(flags & 2)
    ranges = []
    ordered = sorted(pages)
    start = end = ordered[0]
    for page in ordered[1:] + [ordered[-1] + 8192]:
        if page != end + 4096:
            ranges.append((start, end + 4096 - start))
            start = page
        end = page
    if shared:
        # The UI suite keeps many machines live. Give each a private mapping of the
        # same prepared pages, so only pages it writes cost another copy.
        first = ordered[0]
        backing = tempfile.TemporaryFile()
        backing.truncate(ordered[-1] + 4096 - first)
        for base, _, data in loads:
            backing.seek(base - first)
            backing.write(data)
        backing.flush()

        def map_copy(u):
            view = mmap.mmap(backing.fileno(), 0, access=mmap.ACCESS_COPY)
            # Unicorn borrows the host pointer for the lifetime of the mapping.
            u.__dict__.setdefault('_q2_pages', []).append(view)
            ptr = ctypes.addressof(ctypes.c_char.from_buffer(view))
            for address, size in ranges:
                u.mem_map_ptr(address, size, UC_PROT_ALL, ptr + address - first)
            for address, size in code:
                u.mem_protect(address, size, UC_PROT_READ | UC_PROT_EXEC)
        weakref.finalize(map_copy, backing.close)
        return map_copy

    def apply(u):
        for address, size in ranges:
            u.mem_map(address, size)
        for base, _, data in loads:
            u.mem_write(base, data)  # Fresh mappings already zero each segment's BSS.
        for address, size in code:
            u.mem_protect(address, size, UC_PROT_READ | UC_PROT_EXEC)
    return apply


def load_elf(u, *images, load=0):
    elf_loader(*images, load=load)(u)


def machine(raw, scratch, load=0):
    """A little-endian MIPS Unicorn with raw's LOAD segments (at +load) and 64 KB of scratch at scratch."""
    u = Uc(UC_ARCH_MIPS, UC_MODE_MIPS32 | UC_MODE_LITTLE_ENDIAN)
    load_elf(u, raw, load=load)
    u.mem_map(scratch, 0x10000)
    return u


def word(u, address, value): u.mem_write(address, struct.pack('<I', value & 0xffffffff))
def read(u, address): return struct.unpack('<I', u.mem_read(address, 4))[0]


def stub_calls(u, addresses, answer, nargs=4):
    """Return answer(address, *args) from each stub. o32 puts arguments after a3 at sp + 16."""
    from unicorn import UC_HOOK_CODE

    def hook(u, address, size, _):
        args = [u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3)]
        sp = u.reg_read(UC_MIPS_REG_SP)
        args.extend(read(u, sp + 4 * i) for i in range(4, nargs))
        u.reg_write(UC_MIPS_REG_V0, answer(address, *args) & 0xffffffff)

    for address in addresses:
        u.mem_write(address, struct.pack('<2I', 0x03e00008, 0))  # jr $ra, nop
        u.hook_add(UC_HOOK_CODE, hook, None, address, address)


def player(raw):
    """The built hciplayer on a 24KF with its FPU on (CU1, FR), and DONE, STUBS, HEAP and the stack mapped."""
    u = Uc(UC_ARCH_MIPS, UC_MODE_MIPS32 | UC_MODE_LITTLE_ENDIAN)
    u.ctl_set_cpu_model(UC_CPU_MIPS32_24KF)
    load_elf(u, raw)
    for base, size in ((DONE, 0x10000), (STUBS, 0x1000), (HEAP, 0x2000000), (STACK - 0xf0000, 0x100000)):
        u.mem_map(base, size)
    u.reg_write(UC_MIPS_REG_CP0_STATUS, u.reg_read(UC_MIPS_REG_CP0_STATUS) | 1 << 29 | 1 << 26)  # CU1, FR
    return u


def call(u, fn, *args, sp=STACK, done=DONE, count=100_000_000):
    """fn(*args) on sp (player()'s stack by default), returning to done: its v0."""
    for i, value in enumerate(args): u.reg_write((UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3)[i], value & 0xffffffff)
    u.reg_write(UC_MIPS_REG_SP, sp), u.reg_write(UC_MIPS_REG_RA, done), u.reg_write(UC_MIPS_REG_T9, fn)
    u.emu_start(fn, done, count=count)
    assert u.reg_read(UC_MIPS_REG_PC) == done, 'did not return'
    return u.reg_read(UC_MIPS_REG_V0)


def helpers(u):
    """w, r, a, f12, cstr and call on u: the closures the player runners share."""
    def w(p, *v): u.mem_write(p, struct.pack('<' + 'I'*len(v), *v))
    def r(p): return struct.unpack('<I', u.mem_read(p, 4))[0]
    def a(n): return u.reg_read((UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3)[n])
    def f12(): return struct.unpack('<d', struct.pack('<Q', u.reg_read(UC_MIPS_REG_F12)))[0]
    def cstr(p): return bytes(u.mem_read(p, 256)).split(b'\0')[0]
    return w, r, a, f12, cstr, lambda fn, *args: call(u, fn, *args)


def peq_lib(imports_s):
    """Each peq_lib_* stub's GOT word in the build's peq_imports.S: {name: address}."""
    return {name: int(hi) << 16 | int(lo) for name, hi, lo in
            re.findall(r'peq_lib_(\w+):\nlui \$gp.*\nori \$gp.*\nlui \$t8, (\d+)\nori \$t8, \$t8, (\d+)', imports_s)}


def stubs(u, binary, base):
    """Each R_MIPS_JUMP_SLOT of binary (a path) bound to base + 4i, the way the loader binds it to libc: {base + 4i: name}."""
    names = {}
    for line in subprocess.check_output(['readelf', '-rW', binary], text=True).splitlines():
        s = line.split()
        if len(s) >= 5 and s[2] == 'R_MIPS_JUMP_SLOT':
            names[base + 4*len(names)] = s[4].split('@')[0]
            u.mem_write(int(s[0], 16), struct.pack('<I', base + 4*(len(names)-1)))
    return names
