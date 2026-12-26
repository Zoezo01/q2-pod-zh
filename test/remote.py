#!/usr/bin/env python3
"""Host transport checks for q2remote (shell, shots, --prof, push and pull, the key). The input encoders are in test/unit/test_q2remote.py."""
import os
import contextlib
import hashlib
import io
import pathlib
import re
import shlex
import signal
import socket
import struct
import subprocess
import tarfile
import tempfile
import time
import zlib
from concurrent.futures import ThreadPoolExecutor, wait

import sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
import q2remote as q

# Preloaded into the host build of q2remote: /dev/fb0 is the file $Q2_FB, and its two screeninfo ioctls
# read $Q2_FB_INFO, the Q2 kernel's fb_var_screeninfo (160 bytes) then its 32-bit MIPS fb_fix_screeninfo (68).
# A counted build (test/coverage/cc) writes its gcov counts in exit(), but the server's forked children end
# in _exit and the test stops the server with SIGTERM: both end through exit() here. LD_PRELOAD goes at load,
# so the shells the server starts run without the shim.
SHIM = r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

static int fb = -1;

int flock(int fd, int op) {
    if (!access(FAIL_LOCK, F_OK)) { errno = ENOLCK; return -1; }
    return ((int (*)(int, int))dlsym(RTLD_NEXT, "flock"))(fd, op);
}

int open(const char *path, int flags, ...) {
    int (*real)(const char *, int, ...) = (int (*)(const char *, int, ...))dlsym(RTLD_NEXT, "open");
    mode_t mode = 0;
    if (flags & O_CREAT) { va_list ap; va_start(ap, flags); mode = va_arg(ap, mode_t); va_end(ap); }
    if (strcmp(path, "/dev/fb0")) return real(path, flags, mode);
    const char *mem = getenv("Q2_FB");
    if (!mem) { errno = ENOENT; return -1; }
    return fb = real(mem, flags, mode);
}

int ioctl(int fd, unsigned long request, ...) {
    va_list ap; va_start(ap, request); void *arg = va_arg(ap, void *); va_end(ap);
    if (fd < 0 || fd != fb) return ((int (*)(int, unsigned long, ...))dlsym(RTLD_NEXT, "ioctl"))(fd, request, arg);
    long at = request == 0x4600 ? 0 : request == 0x4602 ? 160 : -1; /* FBIOGET_VSCREENINFO, _FSCREENINFO */
    size_t n = at ? 68 : 160;
    const char *info = getenv("Q2_FB_INFO");
    FILE *f = at < 0 || !info ? 0 : fopen(info, "rb");
    int ok = f && !fseek(f, at, SEEK_SET) && fread(arg, 1, n, f) == n;
    if (f) fclose(f);
    if (!ok) errno = EINVAL;
    return ok ? 0 : -1;
}

void _exit(int status) { exit(status); }
static void term(int sig) { (void)sig; exit(0); }
__attribute__((constructor)) static void init(void) { unsetenv("LD_PRELOAD"); signal(SIGTERM, term); }
'''

# --prof's target. It lets any process trace it (Yama's ptrace_scope 1 allows only ancestors) and says
# ready; then it pauses, or with an argument signals itself without a break. SIGUSR2 ends it, printing
# how many SIGUSR1 it sent and how many reached its handler.
TARGET = r'''
#include <signal.h>
#include <stdio.h>
#include <sys/prctl.h>
#include <unistd.h>
static volatile sig_atomic_t handled, stop;
static void on_usr1(int sig) { (void)sig; ++handled; }
static void on_usr2(int sig) { (void)sig; stop = 1; }
int main(int argc, char **argv) {
    (void)argv;
    prctl(PR_SET_PTRACER, PR_SET_PTRACER_ANY, 0, 0, 0);
    signal(SIGUSR1, on_usr1);
    signal(SIGUSR2, on_usr2);
    puts("ready");
    fflush(stdout);
    long sent = 0;
    while (!stop)
        if (argc > 1) { kill(getpid(), SIGUSR1); ++sent; }
        else pause();
    printf("%ld %ld\n", sent, (long)handled);
    return 0;
}
'''


def fb_info(w=320, h=375, vh=750, y=375, bpp=32, stride=1280, length=None):
    """What the Q2's kernel answers for its panel: fb_var_screeninfo's 40 words (xres, yres, xres_virtual,
    yres_virtual, xoffset, yoffset, bits_per_pixel, ...), then the 32-bit fb_fix_screeninfo: id, smem_start,
    smem_len (the mapped bytes), type, type_aux, visual, x/y pan and wrap steps, line_length (the stride), ..."""
    var = struct.pack("<40I", w, h, w, vh, 0, y, bpp, *[0] * 33)
    fix = struct.pack("<16s5I3H2x4IH6x", b"fake", 0, vh * stride if length is None else length, 0, 0, 2, 0, 1, 0,
                      stride, 0, 0, 0, 0)
    assert len(var) == 160 and len(fix) == 68
    return var + fix


def corners(stride):
    """A 320x375 page of BGRA pixels, stride bytes a row: red, green, blue and white in its corners."""
    page = bytearray(stride * 375)
    for x, y, bgra in ((0, 0, bytes((0, 0, 255, 255))), (319, 0, bytes((0, 255, 0, 255))),
                       (0, 374, bytes((255, 0, 0, 255))), (319, 374, bytes((255, 255, 255, 255)))):
        page[y * stride + x * 4:y * stride + x * 4 + 4] = bgra
    return page


def upright_corners(png):
    """The RGBA corners of framebuffer_png's upright 375x320 image: top left, top right, bottom left, bottom right."""
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert struct.unpack_from(">II", png, 16) == (375, 320)
    at, compressed = 8, bytearray()
    while at < len(png):
        n = struct.unpack_from(">I", png, at)[0]; tag = png[at + 4:at + 8]; body = png[at + 8:at + 8 + n]
        if tag == b"IDAT": compressed.extend(body)
        at += n + 12
    decoded = zlib.decompress(compressed)
    def pixel(x, y): return decoded[y * (1 + 375 * 4) + 1 + x * 4:y * (1 + 375 * 4) + 1 + x * 4 + 4]
    return [pixel(0, 0), pixel(374, 0), pixel(0, 319), pixel(374, 319)]


# The portrait panel turned counterclockwise: its top right is the shot's top left, its top left the bottom left.
UPRIGHT = [bytes((0, 255, 0, 255)), bytes((255, 255, 255, 255)), bytes((255, 0, 0, 255)), bytes((0, 0, 255, 255))]

# demo's global addresses match the newest generated platform header in build/ that has them: an older one may be of
# another stock base.
headers = [h for h in pathlib.Path(__file__).resolve().parents[1].glob("build/*/peq_platform.h")
           if "(*(volatile unsigned char *)0x" in h.read_text()]
for header in sorted(headers, key=lambda h: h.stat().st_mtime)[-1:]:
    for symbol, addr in q.GLOBALS.values():
        for found in re.findall(rf"^#define {symbol} \(\*\(volatile unsigned char \*\)(0x[0-9a-f]+)u\)$", header.read_text(), re.M):
            assert int(found, 16) == addr, (header, symbol)
with tempfile.TemporaryDirectory(prefix="q2-remote-") as td:
    root = pathlib.Path(td); keyfile = root / "key"; keyfile.write_text("0123456789abcdef\n")
    mounts, cache = root / "mounts", root / "cache"
    # Away, only a mount whose path starts with the card's is left: it isn't the card.
    card = lambda on: mounts.write_text(f"/dev/mmcblk4p1 {root} vfat rw 0 0\n" if on else f"tmpfs {root}-x tmpfs rw 0 0\n")
    card(False)
    port = 32000 + os.getpid() % 20000
    q.PORT = port
    exe = root / "q2remote"
    def build(exe, keyfile, cache, port):
        subprocess.run(["cc", "-DREMOTE_HOST", f'-DKEY_FILE="{keyfile}"', f'-DCARD="{root}"', f'-DMOUNTS="{mounts}"',
                        f'-DCACHE_FILE="{cache}"', f"-DPORT={port}",
                        str(pathlib.Path(__file__).resolve().parents[1] / "patch/remote.c"), "-o", str(exe)], check=True)
    build(exe, keyfile, cache, port)
    shim = root / "shim.so"; (root / "shim.c").write_text(SHIM)
    fail_lock = root / "fail-lock"
    subprocess.run(["cc", "-shared", "-fPIC", f'-DFAIL_LOCK="{fail_lock}"', str(root / "shim.c"), "-o", str(shim), "-ldl"], check=True)

    # --shot writes Q2FB\0, the width, height, stride and size, little-endian, then the page the panel
    # shows: yoffset rows into its double-buffered framebuffer (docs/remote.md, Protocol).
    fb, info = root / "fb", root / "fb.info"
    def shot(geometry, memory=fb, stdout=subprocess.PIPE):
        info.write_bytes(geometry)
        env = {**os.environ, "LD_PRELOAD": str(shim), "Q2_FB_INFO": str(info)}
        if memory: env["Q2_FB"] = str(memory)
        r = subprocess.run([exe, "--shot"], env=env, stdout=stdout, timeout=10)
        return r.returncode, r.stdout
    for stride, y in ((1280, 375), (1288, 0)):  # unpadded rows showing the second page; padded, the first
        fb.write_bytes(bytes(stride * 375) + corners(stride))  # a black page, then the corners
        shown = fb.read_bytes()[y * stride:(y + 375) * stride]
        assert shot(fb_info(y=y, stride=stride)) == (0, b"Q2FB\0" + struct.pack("<4I", 320, 375, stride, len(shown)) + shown)
    assert upright_corners(q.framebuffer_png(shot(fb_info(y=375, stride=1288))[1])) == UPRIGHT
    # Only the Q2's panel is taken: 320x375 at 32 bits in two pages or more, rows of whole pixels, the shown
    # page inside them and the mapped memory. Anything else, or a framebuffer missing, silent or unmappable,
    # fails with nothing written for the client to decode; so does a shot that can't be written out.
    for geometry in (fb_info(w=321, stride=1284), fb_info(h=376, vh=752), fb_info(bpp=16), fb_info(vh=749, y=0),
                     fb_info(stride=1279), fb_info(y=376), fb_info(length=750 * 1280 - 1), fb_info()[:160], b""):
        assert shot(geometry) == (1, b""), geometry[:28]
    assert shot(fb_info(), memory=None) == shot(fb_info(), memory=pathlib.Path("/dev/null")) == (1, b"")
    with open("/dev/full", "wb") as full:
        assert shot(fb_info(), stdout=full)[0] == 1

    # --prof MS N TID...: N rounds, MS ms apart, of a line per thread, "TID STATE PC RA [STACK...]" in hex,
    # as tools/q2remote.py profile reads them. A thread that's gone or can't be traced (the helper itself)
    # has none; one sampled is left as it was, sleeping, untraced and answering signals.
    target = root / "target"; (root / "target.c").write_text(TARGET)
    subprocess.run(["cc", str(root / "target.c"), "-o", str(target)], check=True)
    sleeper = subprocess.Popen([target], stdout=subprocess.PIPE)
    raiser = subprocess.Popen([target, "raise"], stdout=subprocess.PIPE)
    gone = subprocess.Popen(["true"]); gone.wait()
    try:
        assert sleeper.stdout.readline() == raiser.stdout.readline() == b"ready\n"
        # q2remote traces threads it didn't start, and prints nothing for one it can't trace. That takes Yama's
        # ptrace_scope 0, or 1 with the target's PR_SET_PTRACER_ANY, and no container rule against ptrace: a
        # sibling seizes the sleeper (its exit detaches it) to tell this host apart from a broken --prof.
        probe = ("import ctypes, sys; libc = ctypes.CDLL(None, use_errno=True); "
                 "sys.exit(libc.ptrace(0x4206, int(sys.argv[1]), None, None) and (ctypes.get_errno() or 255))")
        denied = subprocess.run([sys.executable, "-c", probe, str(sleeper.pid)], timeout=10).returncode
        scope = pathlib.Path("/proc/sys/kernel/yama/ptrace_scope")
        assert not denied, (f"this host can't run --prof: PTRACE_SEIZE of a sibling fails ({os.strerror(denied)}); "
                            f"kernel.yama.ptrace_scope is {scope.read_text().strip() if scope.exists() else 'absent'} "
                            "(it has to be 0 or 1) and a container has to allow ptrace")
        started = time.monotonic()
        out = subprocess.run(["sh", "-c", f'exec "$0" --prof 30 3 {sleeper.pid} {gone.pid} $$', exe],
                             capture_output=True, timeout=20, check=True).stdout.decode()
        assert time.monotonic() - started >= .09
        lines = [line.split() for line in out.splitlines()]
        assert [line[:2] for line in lines] == [[str(sleeper.pid), "S"]] * 3, out
        assert all(len(line) >= 4 and all(re.fullmatch("[0-9a-f]+", v) for v in line[2:]) for line in lines), out
        status = pathlib.Path(f"/proc/{sleeper.pid}/status").read_text()
        assert re.search(r"^State:\s+S ", status, re.M) and re.search(r"^TracerPid:\s+0$", status, re.M), status
        # A signal that arrives while a thread is held goes on to it: sampling loses none. On CPUs of their
        # own, the target signals itself during a good share of the instants the sampler holds it.
        cpus = sorted(os.sched_getaffinity(0))[:2]
        os.sched_setaffinity(raiser.pid, cpus[:1])
        out = subprocess.run([exe, "--prof", "0", "1000", str(raiser.pid)], capture_output=True, timeout=20, check=True,
                             preexec_fn=lambda: os.sched_setaffinity(0, cpus[-1:])).stdout.decode()
        assert [line.split()[0] for line in out.splitlines()] == [str(raiser.pid)] * 1000
        for p in (sleeper, raiser): p.send_signal(signal.SIGUSR2)
        assert sleeper.communicate(timeout=5)[0] == b"0 0\n"
        sent, handled = map(int, raiser.communicate(timeout=5)[0].split())
        assert sent == handled > 0, (sent, handled)
    finally:
        for p in (sleeper, raiser): p.kill(); p.wait()

    start = lambda exe: subprocess.Popen([exe], start_new_session=True, env={**os.environ, "LD_PRELOAD": str(shim)})  # forked children die with its group
    servers = [start(exe)]
    try:
        # The card mounts after q2remote starts at boot: its key is kept once it does, before any client.
        time.sleep(.5)
        assert not cache.exists()
        card(True)
        for _ in range(100):  # a forked child writes it: up to 5 s on a loaded host
            if cache.exists() and cache.read_text(): break
            time.sleep(.05)
        assert cache.read_text() == "0123456789abcdef\n"
        # A second copy can't have the port and exits; the first still answers.
        assert subprocess.run([exe], timeout=10).returncode == 1
        os.environ.update(Q2_HOST="127.0.0.1", Q2_KEY="0123456789abcdef")
        assert q.shell("cat", b"\x00binary\xff") == b"\x00binary\xff"
        for _ in range(3): assert q.shell("printf repeated") == b"repeated"
        # The CLI transports long/multiline scripts without sharing script text as command stdin.
        for command, expected in (("printf first; read x; printf done", b"firstdone"),
                                  ("read x\nprintf done", b"done"),
                                  ("#" + "x" * 5000 + "\nprintf long", b"long")):
            output = io.TextIOWrapper(io.BytesIO())
            with contextlib.redirect_stdout(output): assert q.main(["sh", command]) == 0
            assert output.buffer.getvalue() == expected
        # sh reports the exit status, keeps output without a trailing newline, and kills what outlives its timeout.
        assert q.run("false") == (b"", 1) and q.run("printf x; exit 3") == (b"x", 3) and q.run("printf '\\0a'") == (b"\0a", 0)
        assert q.main(["sh", "--timeout", "5", "exit 4"]) == 4
        try: q.run("sleep 37", timeout=1)
        except TimeoutError as e: group = re.search(r"process group (\d+)", str(e)).group(1)
        else: raise AssertionError("timeout ignored")
        # A timeout leaves the command running (it may be writing a file); kill stops its group.
        assert subprocess.run(["pgrep", "-f", "sleep 37"], capture_output=True).returncode == 0, "timed-out command killed"
        assert q.run(f"kill -- -{group}")[1] == 0; time.sleep(.3)
        assert subprocess.run(["pgrep", "-f", "sleep 37"], capture_output=True).returncode == 1, "process group survived kill"
        # A job left in the background holding the output doesn't hold the reply; nor is a big script too big.
        started = time.monotonic()
        assert q.run("sleep 38 & printf bg") == (b"bg", 0) and time.monotonic() - started < 5
        subprocess.run(["pkill", "-f", "sleep 38"])
        assert q.run("#" + "x" * 200000 + "\nprintf big") == (b"big", 0)
        # push and pull: binary data, a checked MD5, and no write to an unmounted card.
        blob = root / "blob"; blob.write_bytes(b"\0" + bytes(range(256)) * 300)
        assert q.push(blob, str(root / "pushed")) == hashlib.md5(blob.read_bytes()).hexdigest()
        assert (root / "pushed").read_bytes() == blob.read_bytes() and not (root / "pushed.part").exists()
        q.pull(str(root / "pushed"), str(root / "pulled"))
        assert (root / "pulled").read_bytes() == blob.read_bytes()
        try: q.pull(str(root / "absent"), str(root / "pulled"))
        except ValueError: pass
        else: raise AssertionError("missing file pulled")
        try: q.push(blob, q.CARD + "/x")
        except ValueError as e: assert "not mounted" in str(e)
        else: raise AssertionError("pushed to an unmounted card")
        assert q.find(["127.0.0.1", "192.0.2.1"]) == ["127.0.0.1"]
        # End to end, the client's shot: --shot through the server's shell and gzip, saved upright. The
        # client runs the Q2's /usr/bin/q2remote; here it is the host build on the fake panel.
        fb.write_bytes(bytes(1280 * 375) + corners(1280)); info.write_bytes(fb_info())
        helper = (f"Q2_FB={shlex.quote(str(fb))} Q2_FB_INFO={shlex.quote(str(info))} "
                  f"LD_PRELOAD={shlex.quote(str(shim))} {shlex.quote(str(exe))}")
        device_shell = q.shell
        q.shell = lambda cmd, *a, **k: device_shell(cmd.replace("/usr/bin/q2remote", helper), *a, **k)
        try: q.screenshot(root / "shot.png", settle=True)
        finally: q.shell = device_shell
        assert upright_corners((root / "shot.png").read_bytes()) == UPRIGHT

        os.environ["Q2_KEY"] = "ffffffffffffffff"
        try: q.shell("printf should-not-run")
        except PermissionError: pass
        else: raise AssertionError("wrong key accepted")
        # Strict xfail. BUG: q2remote refuses with the request's stdin unread, so closing resets the connection
        # after its ERR, and the client reports the reset as a network failure: a wrong key with sh, push or
        # pull says "cannot reach Q2", which docs/remote.md reads as the Q2 off the network. The errno it names
        # depends on where the reset lands: ENOTCONN at the client's shutdown, ECONNRESET at a read.
        try: q.run("true")
        except PermissionError: raise AssertionError("XPASS: a wrong key with stdin now reads as rejected; make it a plain check")
        except ConnectionError: pass
        else: raise AssertionError("wrong key accepted with stdin")
        os.environ["Q2_KEY"] = "0123456789abcdef"
        keyfile.write_text("fedcba9876543210\n")
        try: q.shell("printf stale")
        except PermissionError: pass
        else: raise AssertionError("rotated key accepted old key")
        os.environ["Q2_KEY"] = "fedcba9876543210"
        assert q.shell("printf rotated") == b"rotated"
        for invalid_key in ("short\n", "bad key with spaces\n", "x" * 128):
            keyfile.write_text(invalid_key)
            try: q.shell("printf invalid")
            except PermissionError: pass
            else: raise AssertionError("malformed card key accepted")
        keyfile.write_text("fedcba9876543210\n")
        keyfile.unlink()
        try: q.shell("printf removed")
        except PermissionError: pass
        else: raise AssertionError("missing key accepted")
        keyfile.write_text("fedcba9876543210\n")
        # Partial and malformed request lines are rejected without running the command; split reads still work.
        with socket.create_connection(("127.0.0.1", port), 2) as s:
            s.sendall(b"fedcba98")
        with socket.create_connection(("127.0.0.1", port), 2) as s:
            for part in (b"fedcba98", b"76543210\n", b"\n"):
                s.sendall(part); time.sleep(.01)
            assert s.recv(16) == b"ERR\n"
        with socket.create_connection(("127.0.0.1", port), 2) as s:
            for part in (b"fedcba98", b"76543210\n", b"true\n"):
                s.sendall(part); time.sleep(.01)
            assert s.recv(16).startswith(b"OK\n")
        # The whole key has to match, and the command line hold no NUL or CR and fit q2remote's 4 KB line.
        def ask(request):
            with socket.create_connection(("127.0.0.1", port), 2) as s:
                s.sendall(request)
                with contextlib.suppress(OSError): s.shutdown(socket.SHUT_WR)
                reply = bytearray()
                with contextlib.suppress(ConnectionResetError):  # what it didn't read resets the connection
                    while part := s.recv(4096): reply += part
            return bytes(reply)
        marker = root / "ran"; touch = f"touch {marker}".encode()
        for request in (b"fedcba987654321\n" + touch + b"\n", b"fedcba98765432100\n" + touch + b"\n",
                        b"fedcba9876543210\n" + touch + b"\0\n", b"fedcba9876543210\n" + touch + b"\r\n",
                        b"fedcba9876543210\n" + touch + b" #" + b"x" * 5000 + b"\n"):
            assert ask(request) == b"ERR\n" and not marker.exists(), request[:40]
        assert ask(b"fedcba9876543210\n" + touch + b" #" + b"x" * 4000 + b"\n") == b"OK\n" and marker.exists()
        # The card's key: 16-126 characters from A-Z a-z 0-9 _ -, on a line of its own (docs/remote.md). One
        # malformed on the card revokes the copy, as a missing one does.
        def accepted(key): return ask(f"{key}\nprintf in\n".encode()) == b"OK\nin"
        for text, key in (("azAZ09_-" * 2 + "\n", "azAZ09_-" * 2), ("k" * 126 + "\n", "k" * 126),
                          ("0123456789abcdef\r\n", "0123456789abcdef")):
            keyfile.write_text(text)
            assert accepted(key) and cache.read_text() == key + "\n", text
        keyfile.write_text("k" * 127)
        assert not accepted("k" * 127)
        for key in ("0123456789abcde", *(f"0123456789abcde{c}" for c in "`{@[/:")):
            keyfile.write_text("fedcba9876543210\n")
            assert accepted("fedcba9876543210") and cache.exists()
            keyfile.write_text(key + "\n")
            assert not accepted(key) and not cache.exists(), key
        keyfile.write_text("fedcba9876543210\n")
        # A link is no key, whatever it leads to: the Wi-Fi transfer page refuses the key's own name, not that file's.
        assert accepted("fedcba9876543210") and cache.exists()
        linked = keyfile.rename(root/"linked"); keyfile.symlink_to(linked)
        assert not accepted("fedcba9876543210") and not cache.exists()
        linked.replace(keyfile)
        # Without the lock a connection must neither use the card's key nor write a copy.
        fail_lock.touch()
        assert not accepted("fedcba9876543210") and not cache.exists()
        fail_lock.unlink()
        # Connections take turns at the key: one that read it just before its removal doesn't put the copy back after
        # another has revoked it. A FIFO in the copy's place holds the first right there.
        os.mkfifo(cache)
        with ThreadPoolExecutor() as pool:
            first = pool.submit(ask, b"fedcba9876543210\nprintf in\n")
            with open(cache, "wb"):  # opens once the first has read the key
                keyfile.unlink()
                second = pool.submit(ask, b"fedcba9876543210\nprintf in\n")
                wait([second], .2)
            assert first.result() == b"OK\nin" and second.result() == b"ERR\n" and not cache.exists()
        keyfile.write_text("fedcba9876543210\n")
        # Shared over USB storage the card is unmounted: the last key read from it still works, until
        # the card is back without its key.
        assert q.shell("printf cached") == b"cached" and cache.read_text() == "fedcba9876543210\n"
        card(False); keyfile.unlink()
        assert q.shell("printf away") == b"away"
        card(True)
        try: q.shell("printf revoked")
        except PermissionError: pass
        else: raise AssertionError("key removed from the card still accepted")
        card(False)
        try: q.shell("printf revoked-away")
        except PermissionError: pass
        else: raise AssertionError("revoked cache accepted")
        assert not cache.exists()
        card(True); keyfile.write_text("fedcba9876543210\n")
        # The copy follows the card's key at the first connection that reads it, through a temporary file:
        # one that can't be written, as on a full disk, leaves the last copy whole and the card's key working.
        tmp = pathlib.Path(f"{cache}.tmp")
        assert q.shell("printf copied") == b"copied" and cache.read_text() == "fedcba9876543210\n"
        keyfile.write_text("rotated_key-0123\n"); tmp.symlink_to("/dev/full")
        os.environ["Q2_KEY"] = "rotated_key-0123"
        assert q.shell("printf full") == b"full"
        assert cache.read_text() == "fedcba9876543210\n" and not os.path.lexists(tmp)
        assert q.shell("printf follows") == b"follows" and cache.read_text() == "rotated_key-0123\n"
        # The start reads the card's key too, under a connection's time limit: a read that never returns, here from a
        # FIFO, would keep the lock and shut out everyone, even with the card away and a copy to use.
        stuck, copy = root/"stuck", root/"stuck.copy"; os.mkfifo(stuck); copy.write_text("rotated_key-0123\n")
        build(root/"q2remote-stuck", stuck, copy, port - 20000); servers.append(start(root/"q2remote-stuck"))
        with socket.create_connection(("127.0.0.1", port), 2) as s:
            s.sendall(b"fedcba9876543210\n")
            s.settimeout(12)
            assert s.recv(16) == b""  # 10-second handshake timeout, and the stuck start's
        card(False); port -= 20000
        assert accepted("rotated_key-0123")
    finally:
        for proc in servers:
            with contextlib.suppress(ProcessLookupError): os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(timeout=2)


def flash_script(spoil=lambda card: None):
    """FLASH_SCRIPT run on a card holding an update, spoil(card) first: its status, output, the flash tools' calls and the
    card's files after. The gauge and the flash tools are stand-ins."""
    with tempfile.TemporaryDirectory(prefix="q2-flash-") as td:
        root = pathlib.Path(td)
        mmc, parts, tools, log = root/"mmc", root/"recovery-update", root/"bin", root/"log"
        for d in (mmc, parts, tools): d.mkdir()
        (parts/"xImage").write_bytes(b"kernel"); (parts/"rootfs.squashfs").write_bytes(b"rootfs")
        (root/"firmware_v20.info").write_text("Shanling Q2\nV001i\n" + "".join(
            f"{hashlib.md5((parts/n).read_bytes()).hexdigest()}  recovery-update/{n}\n" for n in ("xImage", "rootfs.squashfs")))
        (root/"gauge").write_text("57\n"); log.touch()
        (mmc/"recovery-update").mkdir(); (mmc/"recovery-update/old").touch()  # an unpack before
        for name, body in (("flash_erase", ""), ("nandwrite", f"; cat >>{log}")):
            (tools/name).write_text(f'#!/bin/sh\necho "{name} $*" >>{log}{body}\n'); (tools/name).chmod(0o755)
        spoil(root)
        with tarfile.open(mmc/"update.tar", "w") as t:
            for p in (root/"firmware_v20.info", parts): t.add(p, p.name)
        script = q.FLASH_SCRIPT
        for real, stand_in in ((q.CARD, mmc), (q.GAUGE, root/"gauge"), ("/proc/sys/vm/drop_caches", "/dev/null")):
            assert real in script
            script = script.replace(real, str(stand_in))
        r = subprocess.run(["sh", "-c", script], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                           env={"PATH": f"{tools}:/usr/bin:/bin"})
        return r.returncode, r.stdout, log.read_text().splitlines(), sorted(str(p.relative_to(mmc)) for p in mmc.rglob("*"))


assert flash_script() == (0, "", ["flash_erase /dev/mtd6 0 1", "nandwrite -s 0 -p /dev/mtd6 -", f"{'ota:kernel2':<256}"],
                          ["recovery-update", "recovery-update/rootfs.squashfs", "recovery-update/xImage", "update.tar"])
MD5S = "the unpacked update does not match its MD5s"
for spoil, said in ((lambda c: (c/"firmware_v20.info").write_text((c/"firmware_v20.info").read_text().replace("Q2", "M0")), "not a Q2 update"),
                    (lambda c: (c/"recovery-update/rootfs.squashfs").write_bytes(b"other"), MD5S),
                    (lambda c: (c/"recovery-update/xImage").unlink(), MD5S),
                    (lambda c: (c/"firmware_v20.info").write_text("Shanling Q2\nV001i\n"), MD5S),
                    (lambda c: (c/"gauge").write_text("15\n"), "charge the battery first"),
                    (lambda c: (c/"gauge").unlink(), "charge the battery first")):
    assert flash_script(spoil) == (1, said + "\n", [], ["update.tar"])  # nothing left unpacked, the flag untouched
assert flash_script(lambda c: (c/"bin/nandwrite").write_text("#!/bin/sh\nexit 1\n")) == (
    1, "the update flag was not written\n", ["flash_erase /dev/mtd6 0 1"], ["update.tar"])
print("Remote auth and key format, rotation/removal, USB-storage key cache and its writes, request limits, binary stdin/output, "
      "timeout, devices, --shot, --prof, framebuffer and flash script checks passed.")
