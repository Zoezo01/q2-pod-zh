#!/usr/bin/env python3
"""Drive a --dev Q2 over Wi-Fi (Q2_HOST, and Q2_KEY or a key file; see docs/remote.md)."""
import argparse
import bisect
import concurrent.futures
import contextlib
import functools
import hashlib
import ipaddress
import os
import pathlib
import posixpath
import re
import secrets
import shlex
import socket
import struct
import subprocess
import sys
import tarfile
import time
import zlib

PORT = 2302
W, H = 320, 375
# md-gpio-keys codes; Centre is KEY_POWER (hold 5 s for the shutdown prompt), Return is KEY_UP.
KEYS = {"centre": 116, "center": 116, "return": 103, "play": 108, "next": 163, "prev": 165}
EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
BTN_TOUCH, ABS_X, ABS_Y, ABS_PRESSURE = 0x14a, 0, 1, 0x18
WHEEL_UNITS, WHEEL_STEP, WHEEL_SETTLE, SAMPLE_US = 28, 11, 4, 20000
TIMEOUT = 30
KEY_FILE = pathlib.Path(__file__).resolve().parents[1] / "q2remote.key"  # git-ignored
CARD = "/mnt/mmc"
LOG = "/tmp/q2-demo.log"  # --dev builds' demo output (tools/build.py LOG_HOOK)
TRAILER = re.compile(rb"\n\0q2rc=(\d+)\n\Z")  # run()'s last line: the exit status
SETTLE_S, SETTLE_POLL_S, REBOOT_WAIT_S = 5, .15, 360
# demo's byte globals at stock V1.39's addresses, as build/*/peq_platform.h has them; test/remote.py checks them.
GLOBALS = {"backlight": ("g_backlight_status", 0x9b8854), "usb": ("g_usblink_status", 0xa5269f),
           "keylock": ("g_keylock_flag", 0xa527e5), "lockscreen": ("g_lockscreen_pageflag", 0xa526bf),
           "volume": ("g_volume", 0xa527f5)}


def event(kind, code, value):
    return struct.pack("<IIHHi", 0, 0, kind, code, value)


def load_key():
    if key := os.environ.get("Q2_KEY"):
        return key
    try:
        return pathlib.Path(os.environ.get("Q2_KEY_FILE") or KEY_FILE).read_text().strip()
    except FileNotFoundError:
        raise ValueError("set Q2_KEY or Q2_KEY_FILE, or put q2remote.key in the repo root") from None


def shell(cmd, data=b"", timeout=TIMEOUT, host=None, sink=None, done=None):
    """Run cmd with data on its stdin; its output, or streamed to sink. timeout=None waits forever.

    done(reply) ends the read early: a backgrounded job may keep the connection open."""
    host = host or os.environ.get("Q2_HOST")
    if not host:
        raise ValueError("set Q2_HOST (`find` lists the Q2s on this network)")
    key = load_key()
    try:
        with socket.create_connection((host, PORT), timeout or TIMEOUT) as s:
            s.settimeout(timeout)
            s.sendall(key.encode() + b"\n" + cmd.encode() + b"\n" + data)
            s.shutdown(socket.SHUT_WR)
            out = bytearray()
            while part := s.recv(65536):
                out.extend(part)
                if sink and len(out) >= 3:
                    if out[:3] != b"OK\n":
                        break
                    sink.write(out[3:]); sink.flush(); del out[3:]
                if done and done(out):
                    break
    except socket.timeout as e:
        raise TimeoutError(f"no answer from the Q2 for {timeout or TIMEOUT:g} s") from e
    except OSError as e:
        raise ConnectionError(f"cannot reach Q2 at {host}:{PORT}: {e}") from e
    # The helper answers ERR and closes, or OK and then the output.
    if not out:
        raise ConnectionError("no reply from q2remote")
    if not out.startswith(b"OK\n"):
        raise PermissionError("authentication rejected (check Q2_KEY and /mnt/mmc/q2remote.key)")
    return bytes(out[3:])


def run(script, timeout=TIMEOUT):
    """(output, exit status) of script, run with sh in its own process group.

    Ctrl-C kills that group; a timeout leaves it running (a silent cp may still be writing) and names it."""
    pid = f"/tmp/q2remote-{secrets.token_hex(4)}.pid"
    # As a script on stdin: newlines and over 4 KB (or the 128 KB an exported variable may hold).
    inner = (f'q2remote_script=$(cat); echo $$ >{pid}; (eval "$q2remote_script") </dev/null; r=$?; rm -f {pid}; '
             'printf "\\n\\0q2rc=%d\\n" $r')
    try:
        out = shell(f"exec setsid sh -c {shlex.quote(inner)}", script.encode(), timeout,
                    done=lambda reply: TRAILER.search(reply, max(0, len(reply) - 32)))  # it is last, and under 32 bytes
    except KeyboardInterrupt:
        with contextlib.suppress(OSError):
            shell(f"p=$(cat {pid} 2>/dev/null) && kill -- -$p; rm -f {pid}", timeout=5)
        raise
    except TimeoutError as e:
        group = ""
        with contextlib.suppress(OSError):
            group = shell(f"cat {pid} 2>/dev/null", timeout=5).strip().decode()
        if group:
            raise TimeoutError(f"{e}; still running as process group {group} (`sh 'kill -- -{group}'` stops it)") from None
        raise
    m = TRAILER.search(out)
    if not m:
        raise ConnectionError("the Q2 closed the connection before the command finished")
    return out[:m.start()], int(m.group(1))


def parse_devices(text):
    """Parse /proc/bus/input/devices; each result includes name, handlers, and capability bitsets."""
    result = []
    for block in re.split(r"\n\s*\n", text.strip()):
        name = re.search(r'^N: Name="(.*)"$', block, re.M)
        handlers = re.search(r"^H: Handlers=(.*)$", block, re.M)
        if not name or not handlers:
            continue
        caps = {}
        for kind in ("KEY", "ABS"):
            m = re.search(rf"^B: {kind}=(.*)$", block, re.M)
            # Kernel prints unpadded words, most significant first; the Q2 kernel's long is 32-bit.
            caps[kind] = sum(int(w, 16) << 32 * i for i, w in enumerate(reversed(m.group(1).split()))) if m else 0
        events = re.findall(r"event(\d+)", handlers.group(1))
        if events:
            result.append({"name": name.group(1), "event": int(events[0]), "handlers": handlers.group(1), **caps})
    return result


def bits(bitmap):
    return {n for n in range(bitmap.bit_length()) if bitmap >> n & 1}


def decode_events(data):
    if len(data) % 16:
        raise ValueError("truncated input-event stream")
    return list(struct.iter_unpack("<IIHHi", data))


def key_events(code):
    return [event(EV_KEY, code, 1) + event(EV_SYN, 0, 0),
            event(EV_KEY, code, 0) + event(EV_SYN, 0, 0)]


def touch_xy(x, y):
    if not 0 <= x < H or not 0 <= y < W:
        raise ValueError(f"coordinates must be x=0..{H-1}, y=0..{W-1}")
    return W - 1 - y, x


def touch_batches(points):
    """Press at the first upright point, move through the rest, then lift."""
    (px, py), *moves = [touch_xy(x, y) for x, y in points]
    # The touchscreen axes follow the 320x375 portrait panel, while CLI coordinates are upright.
    return ([event(EV_ABS, ABS_X, px) + event(EV_ABS, ABS_Y, py) + event(EV_ABS, ABS_PRESSURE, 1) + event(EV_KEY, BTN_TOUCH, 1) + event(EV_SYN, 0, 0)] +
            [event(EV_ABS, ABS_X, x) + event(EV_ABS, ABS_Y, y) + event(EV_SYN, 0, 0) for x, y in moves] +
            [event(EV_ABS, ABS_PRESSURE, 0) + event(EV_KEY, BTN_TOUCH, 0) + event(EV_SYN, 0, 0)])


def swipe_points(x1, y1, x2, y2, ms):
    """One point every SAMPLE_US from (x1, y1) to (x2, y2) over ms."""
    n = max(1, ms * 1000 // SAMPLE_US)
    return [(x1 + (x2 - x1) * i // n, y1 + (y2 - y1) * i // n) for i in range(n + 1)]


def wheel_positions(ticks, units=WHEEL_UNITS, start=100):
    """x samples (1-200 a turn) for `ticks` firmware ticks; positive falls, which is next/down.

    Travel overshoots by half a tick so rounding never loses one, and the final x repeats
    WHEEL_SETTLE times: tslib's dejitter averages small moves, so a gesture that lifts straight
    after its last step lands short."""
    travel = round((abs(ticks) + .5) * units)
    n = -(-travel // WHEEL_STEP)
    sign = -1 if ticks > 0 else 1
    points = [(start + sign * (travel * i // n) - 1) % 200 + 1 for i in range(1, n + 1)]
    return points + points[-1:] * WHEEL_SETTLE


def wheel_units(config):
    """Travel per tick from config.ini's Q2POD WHEELSENSITIVITY, as playback.c reads it: in sixteenths
    of a unit, rounded as its wheel_apply rounds them, so `wheel N` gives N ticks at every setting."""
    m = re.search(r"^WHEELSENSITIVITY=(\d+)\s*$", config, re.M)
    pct = int(m.group(1)) if m and m.group(1) == str(int(m.group(1))) else 50
    pct = pct if 10 <= pct <= 200 and pct % 10 == 0 else 50
    return (WHEEL_UNITS * 16 * 50 + pct // 2) // pct / 16


def event_writer(path, batches, delay_us=SAMPLE_US):
    """A script writing each batch delay_us apart; 0 writes them all at once."""
    if not delay_us:
        batches = [b"".join(batches)]
    commands = []
    for i, batch in enumerate(batches):
        if i:
            commands.append(f"usleep {delay_us}")
        octets = "".join(f"\\{byte:03o}" for byte in batch)
        commands.append(f"printf '%b' {shlex.quote(octets)} > {shlex.quote(path)}")
    return "; ".join(commands)


def devices():
    return parse_devices(shell("cat /proc/bus/input/devices").decode("utf-8", "replace"))


def input_path(kind):
    need = {"key": "md-gpio-keys", "tap": "hyn_ts", "wheel": "hyn_sliderbar"}[kind]
    for d in devices():
        if d["name"] == need:
            return f"/dev/input/event{d['event']}"
    raise ValueError(f"no {need} input device; inspect `devices`")


def config():
    return shell("cat /mnt/data/config.ini 2>/dev/null").decode("utf-8", "replace")


def parse_state(text):
    lines = text.split()
    if len(lines) != 2 + len(GLOBALS):
        raise ValueError("demo is not running")
    values = {k: None if v == "-" else int(v, 16) for k, v in zip(GLOBALS, lines[2:])}
    return {"demo": int(lines[0]), "uptime": float(lines[1]), **values}


def state():
    """demo's pid, the uptime and GLOBALS, read from demo's memory."""
    reads = "".join(f'v=$(dd if=/proc/$p/mem bs=1 skip={addr} count=1 2>/dev/null | xxd -p); echo "${{v:--}}"; '
                    for _, addr in GLOBALS.values())
    return parse_state(shell(f'p=$(pidof -s demo) && echo $p && cut -d" " -f1 /proc/uptime && {{ {reads}}}').decode())


def wake():
    """Light the screen with Centre unless it is already on, twice with Wake: Double Press; False if it was on."""
    lit = state()["backlight"]
    if lit is None:
        raise RuntimeError("cannot read the backlight byte; see `state`")
    if lit:
        return False
    presses = 2 if re.search(r"^WAKEDOUBLE=1\s*$", config(), re.M) else 1
    shell("sh", event_writer(input_path("key"), key_events(KEYS["centre"]) * presses, 80000).encode())
    for _ in range(20):
        time.sleep(.1)
        if state()["backlight"]:
            return True
    raise RuntimeError("the screen stayed off")


def framebuffer_png(data):
    # helper emits Q2FB\0, little-endian width/height/stride/size, then the displayed page.
    if len(data) < 21 or data[:5] != b"Q2FB\0":
        raise ValueError("invalid framebuffer response")
    w, h, stride, size = struct.unpack_from("<IIII", data, 5)
    pixels = data[21:]
    if (w, h) != (W, H) or stride < w * 4 or size != stride * h or len(pixels) != size:
        raise ValueError("invalid or truncated framebuffer data")
    rows = [pixels[y * stride:y * stride + w * 4] for y in range(h)]
    # FB pixels are BGRA; rotate portrait framebuffer counterclockwise to upright 375x320.
    raw = bytearray(b"".join(r[(w - 1 - y) * 4:(w - y) * 4] for y in range(w) for r in rows))
    raw[0::4], raw[2::4] = raw[2::4], raw[0::4]  # BGRA to RGBA
    # its own PNG writer, not art.png: q2remote needs only the standard library, art.py fontTools and the build
    png = bytearray(b"\x89PNG\r\n\x1a\n")
    def chunk(tag, body):
        payload = tag + body
        png.extend(struct.pack(">I", len(body)) + payload + struct.pack(">I", zlib.crc32(payload) & 0xffffffff))
    chunk(b"IHDR", struct.pack(">2I5B", H, W, 8, 6, 0, 0, 0))
    chunk(b"IDAT", zlib.compress(b"".join(b"\0" + raw[y * H * 4:(y + 1) * H * 4] for y in range(W))))
    chunk(b"IEND", b"")
    return bytes(png)


def frame():
    try:  # gzip: about 16 KB instead of 480 KB on the network
        return zlib.decompress(shell("/usr/bin/q2remote --shot | gzip -1"), 31)
    except zlib.error as e:
        raise ValueError("invalid framebuffer response") from e


def screenshot(out, settle=False):
    """Save the displayed frame; with settle, once two frames SETTLE_POLL_S apart match (SETTLE_S at most)."""
    shown, end = frame(), time.monotonic() + SETTLE_S
    while settle:
        time.sleep(SETTLE_POLL_S)
        shown, last = frame(), shown
        if shown == last:
            break
        if time.monotonic() > end:
            print(f"q2remote: the screen kept changing for {SETTLE_S} s", file=sys.stderr)
            break
    png = framebuffer_png(shown)  # no empty file left on an error
    with open(out, "wb") as f:
        f.write(png)
    with contextlib.suppress(ValueError, OSError):
        if state()["backlight"] == 0:
            print("q2remote: the screen is off, so this is the last frame it showed; `wake` first", file=sys.stderr)


def card_mounted():
    if run(f"mountpoint -q {CARD}")[1]:
        raise ValueError(f"{CARD} is not mounted: USB storage has the card (`key return` ends it)")


def push(local, remote, timeout=120):
    """Copy local to remote through remote.part, synced; its MD5."""
    data = pathlib.Path(local).read_bytes()
    md5 = hashlib.md5(data).hexdigest()
    remote = posixpath.normpath(remote)
    q, part = shlex.quote(remote), shlex.quote(remote + ".part")
    # Under USB storage the card is unmounted, and a write would land in the bare mount point. Checked
    # first: a command that exits without reading the upload resets the connection, losing its reply.
    if (remote + "/").startswith(CARD + "/"):
        card_mounted()
    out = shell(f"cat >{part} && sync && mv {part} {q} && sync && md5sum {q} || {{ rm -f {part}; echo failed; }}", data, timeout)
    if out.split()[:1] != [md5.encode()]:
        raise ValueError(f"push failed: {out.decode('utf-8', 'replace').strip()}")
    return md5


def pull(remote, local):
    out, rc = run(f"cat {shlex.quote(remote)}")
    if rc:
        raise ValueError(out.decode("utf-8", "replace").strip())
    with open(local + ".part", "wb") as f:
        f.write(out)
    os.replace(local + ".part", local)


def install(tar):
    if not tarfile.is_tarfile(tar):
        raise ValueError(f"{tar} is not a tar file")
    md5 = push(tar, f"{CARD}/update.tar")
    # Read back from the card, not the page cache.
    out, _ = run(f"sync; echo 3 >/proc/sys/vm/drop_caches; md5sum {CARD}/update.tar", 120)
    if out.split()[:1] != [md5.encode()]:
        raise ValueError("update.tar reads back differently from the card; check the card")


# stock's TF card update by hand (update_firmware, 0x506304, then its dialog's timer, 0x499714): the card's update.tar
# unpacked and checked against its firmware_v20.info, then the flag that boots the recovery system, which flashes
# recovery-update/. Stock's battery gate asks for this much or a cable; here a cable is not enough.
FLASH_BATTERY, GAUGE = 16, "/sys/devices/i2c-0/0-0062/cw2015_capacity"
FLASH_SCRIPT = f"""\
die() {{ rm -rf {CARD}/recovery-update {CARD}/firmware_v20.info; echo "$1"; exit 1; }}
cd {CARD} && rm -rf recovery-update firmware_v20.info && tar xf update.tar && sync || die 'update.tar does not unpack'
echo 3 >/proc/sys/vm/drop_caches
[ "$(head -n 1 firmware_v20.info)" = 'Shanling Q2' ] || die 'not a Q2 update'
[ "$(tail -n +3 firmware_v20.info)" = "$(md5sum recovery-update/xImage recovery-update/rootfs.squashfs)" ] ||
    die 'the unpacked update does not match its MD5s'
[ "$(tr -dc 0-9 <{GAUGE})" -ge {FLASH_BATTERY} ] || die 'charge the battery first'
rm firmware_v20.info && sync && flash_erase /dev/mtd6 0 1 &&
    printf '%-256s' ota:kernel2 | nandwrite -s 0 -p /dev/mtd6 - || die 'the update flag was not written'
"""


def flash(tar, wait):
    install(tar)
    out, rc = run(FLASH_SCRIPT, 180)
    if rc:
        raise ValueError(f"not flashed: {out.decode('utf-8', 'replace').strip()}")
    reboot(wait)


def local_addrs():
    """This PC's IPv4 addresses: every interface's, by Linux's `ip` (a Q2 on a hotspot while the default
    route is Ethernet's), else the default route's alone."""
    try:
        out = subprocess.run(["ip", "-4", "-o", "addr", "show", "scope", "global"], capture_output=True, text=True).stdout
    except OSError:
        out = ""
    if addrs := re.findall(r"inet ([\d.]+)", out):
        return addrs
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("8.8.8.8", 80))  # picks the route's local address; sends nothing
        return [s.getsockname()[0]]


def find(hosts=None):
    """Addresses of this PC's /24s (local_addrs) where q2remote answers. The probe sends no key: a
    q2remote answers ERR to any wrong one."""
    if hosts is None:
        nets = {ipaddress.ip_network(f"{a}/24", strict=False) for a in local_addrs()}
        hosts = [str(h) for net in sorted(nets) for h in net.hosts()]
    def probe(host):
        try:
            with socket.create_connection((host, PORT), 2) as s:
                s.sendall(b"q2remote-find\n\n")
                return host if s.recv(4) == b"ERR\n" else None
        except OSError:
            return None
    with concurrent.futures.ThreadPoolExecutor(64) as pool:
        return [h for h in pool.map(probe, hosts) if h]


def reboot(wait):
    boot = shell("cat /proc/sys/kernel/random/boot_id") if wait else None
    # Detached so the reply arrives before the network drops; the PMIC's 10-15 s Centre power-off can't be injected.
    shell("(sleep 1; sync; reboot) </dev/null >/dev/null 2>&1 &")
    if not wait:
        return
    start = time.monotonic()
    for _ in range(REBOOT_WAIT_S // 5):
        time.sleep(5)
        with contextlib.suppress(ConnectionError, TimeoutError):
            now = shell("cat /proc/sys/kernel/random/boot_id", timeout=5)
            if now and now != boot:  # empty: cut off while shutting down
                print(f"back after {time.monotonic() - start:.0f} s")
                return
    raise TimeoutError(f"the Q2 did not answer within {REBOOT_WAIT_S} s")


def symbol_table(path):
    """(sorted addresses, names) of path's defined functions, dynamic and static."""
    table = {}
    for flags in (["-D"], []):
        out = subprocess.run(["llvm-nm", *flags, "--defined-only", path], capture_output=True, text=True).stdout
        for line in out.splitlines():
            w = line.split()
            if len(w) == 3 and w[1] in "tTwW":
                table[int(w[0], 16)] = w[2]
    keys = sorted(table)
    return keys, [table[k] for k in keys]


def cache_file(cache, base):
    """cache/base when base is one plain file name, else None: base is the Q2's word, and a separator or a
    drive/stream colon in it would name a file outside cache on Windows."""
    # ponytail: Windows device names (CON, NUL, COM1...) still pass; only a reply from something posing as the Q2 sends one
    if base in ("", ".", "..") or set(base) & set(':/\\'): return None
    return cache / base


def profile(seconds, all_threads, build):
    """Sample demo's threads with q2remote --prof; the most frequent functions by thread state."""
    import collections
    out, rc = run("p=$(pidof demo); echo $p; ls /proc/$p/task; cat /proc/$p/maps")
    if rc: raise RuntimeError(out.decode())
    lines = out.decode().split("\n")
    pid = lines[0].strip()
    tids = [l for l in lines[1:] if l.strip().isdigit()]
    maps = []
    for l in lines:
        w = l.split()
        if len(w) >= 6 and "x" in w[1] and "-" in w[0] and w[5].startswith("/"):
            lo, hi = (int(x, 16) for x in w[0].split("-"))
            maps.append((lo, hi, int(w[2], 16), w[5]))
    if not all_threads: tids = [pid]
    hz = 100 if not all_threads else 20
    n = int(seconds * hz)
    raw, rc = run(f"{os.environ.get('Q2_PROF_BIN', 'q2remote')} --prof {1000 // hz} {n} {' '.join(tids)}", timeout=TIMEOUT + seconds * 3)
    if rc: raise RuntimeError(raw.decode() or "q2remote --prof failed")
    cache = pathlib.Path.home() / ".cache/q2-prof"
    cache.mkdir(parents=True, exist_ok=True)
    tables = {}
    def name(addr):
        for lo, hi, off, path in maps:
            if lo <= addr < hi:
                base = posixpath.basename(path)
                cands = []
                if base == "demo" and build:
                    cands = [(pathlib.Path(build) / "patch.elf", 0), (pathlib.Path(build) / "demo", 0)]
                elif local := cache_file(cache, base):
                    if not local.exists(): pull(path, str(local))
                    cands = [(local, lo - off)]
                for f, bias in cands:
                    if f not in tables: tables[f] = symbol_table(str(f))
                    keys, names = tables[f]
                    i = bisect.bisect_right(keys, addr - bias) - 1
                    if i >= 0 and addr - bias - keys[i] < 0x20000:
                        return f"{names[i]}+{addr - bias - keys[i]:#x}"[:60]
                return f"{base}+{addr - lo + off:#x}"
        return f"{addr:#x}"
    counts = collections.defaultdict(collections.Counter)
    total = collections.Counter()
    for l in raw.decode().split("\n"):
        w = l.split()
        if len(w) < 4: continue
        tid, state = w[0], w[1]
        key = "running" if state == "R" else "blocked" if state == "D" else "sleeping"
        total[(tid, key)] += 1
        # pc, ra, then the stack's words that fall in code: a heuristic, so a stale word may show
        frames = []
        for x in w[2:]:
            a = int(x, 16)
            if not any(lo <= a < hi for lo, hi, _, _ in maps): continue
            f = name(a).split("+")[0]
            if not frames or frames[-1] != f: frames.append(f)
            if len(frames) == 6: break
        counts[(tid, key)]["  <- ".join(frames)] += 1
    for (tid, key), c in sorted(counts.items(), key=lambda kv: -sum(kv[1].values())):
        print(f"== thread {tid} {key}: {total[(tid, key)]} of {n} samples")
        for k, v in c.most_common(15):
            print(f"{v:6d}  {k}")


def input_action(kind, a):
    """key, tap, swipe or wheel, from main()'s parsed arguments."""
    if kind == "key":
        if not 1 <= a.ms <= 60000: raise ValueError("key duration must be 1..60000 ms")
        shell("sh", event_writer(input_path(kind), key_events(KEYS[a.name]), a.ms * 1000).encode())
    elif kind == "tap":
        shell("sh", event_writer(input_path(kind), touch_batches([(a.x, a.y)])).encode())
    elif kind == "swipe":
        if not 20 <= a.ms <= 10000: raise ValueError("swipe duration must be 20..10000 ms")
        x1, y1, x2, y2 = a.points
        shell("sh", event_writer(input_path("tap"), touch_batches(swipe_points(x1, y1, x2, y2, a.ms))).encode())
    elif kind == "wheel":
        if not 0 <= a.step_ms <= 1000: raise ValueError("--step-ms must be 0..1000")
        if not -1000 <= a.ticks <= 1000: raise ValueError("wheel travel must be -1000..1000 ticks")
        if a.ticks == 0: return
        path, units = input_path(kind), wheel_units(config())
        # Settle frames alternate y so the input core does not drop them as unchanged.
        batches = [event(EV_ABS, ABS_X, 100) + event(EV_ABS, ABS_Y, 100) +
                   event(EV_ABS, ABS_PRESSURE, 1) + event(EV_KEY, BTN_TOUCH, 1) + event(EV_SYN, 0, 0)]
        batches.extend(event(EV_ABS, ABS_X, x) + event(EV_ABS, ABS_Y, 100 + i % 2) + event(EV_SYN, 0, 0)
                       for i, x in enumerate(wheel_positions(a.ticks, units)))
        batches.append(event(EV_ABS, ABS_PRESSURE, 0) + event(EV_KEY, BTN_TOUCH, 0) + event(EV_SYN, 0, 0))
        shell("sh", event_writer(path, batches, a.step_ms * 1000).encode())  # stdin: a long turn outgrows the 4 KB command line


def parser():
    ap = argparse.ArgumentParser(prog="q2remote.py", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", metavar="COMMAND")
    add = functools.partial(sub.add_parser, allow_abbrev=False)  # no "log --cl" for --clear
    p = add("sh", help="run COMMAND as root; exits with its status")
    p.add_argument("--timeout", type=float, default=TIMEOUT, metavar="S", help="give up after S seconds without output")
    p.add_argument("command")
    p = add("shot", help="save the screen as a PNG")
    p.add_argument("--settle", action="store_true", help="first wait until the screen stops changing")
    p.add_argument("out", metavar="OUT.png")
    for name, text in (("state", "print demo's pid, the uptime and its globals"), ("wake", "light the screen if it is off"),
                       ("devices", "list the input devices"), ("find", "list the addresses where q2remote answers")):
        add(name, help=text)
    p = add("key", help="press a button for MS ms (default 80)")
    p.add_argument("name", type=str.lower, choices=KEYS, metavar="NAME", help=", ".join(KEYS))
    p.add_argument("ms", type=int, nargs="?", default=80, metavar="MS")
    p = add("wheel", help="turn the wheel N ticks")
    p.add_argument("ticks", type=int, metavar="N")
    p.add_argument("--step-ms", type=int, default=SAMPLE_US // 1000, metavar="MS")
    p = add("tap", help="tap at upright screenshot coordinates")
    p.add_argument("x", type=int)
    p.add_argument("y", type=int)
    p = add("swipe", help="drag from X1 Y1 to X2 Y2 over MS ms (default 300)")
    p.add_argument("points", type=int, nargs=4, metavar=("X1", "Y1", "X2", "Y2"))
    p.add_argument("ms", type=int, nargs="?", default=300, metavar="MS")
    p = add("push", help="copy a file to the Q2")
    p.add_argument("local")
    p.add_argument("remote")
    p = add("pull", help="copy a file from the Q2")
    p.add_argument("remote")
    p.add_argument("local")
    p = add("install", help="put UPDATE.TAR on the card")
    p.add_argument("tar", metavar="UPDATE.TAR")
    p = add("flash", help="put UPDATE.TAR on the card and flash it")
    p.add_argument("tar", metavar="UPDATE.TAR")
    p.add_argument("--wait", action="store_true", help="return once q2remote answers again")
    p = add("log", help="print, follow (-f) or empty (--clear) demo's output")
    g = p.add_mutually_exclusive_group()
    g.add_argument("lines", type=int, nargs="?", metavar="LINES")
    g.add_argument("-f", action="store_true")
    g.add_argument("--clear", action="store_true")
    p = add("events", help="print raw events from /dev/input/eventN for S seconds (default 5)")
    p.add_argument("n", type=int, metavar="N")
    p.add_argument("seconds", type=float, nargs="?", default=5, metavar="S")
    p = add("reboot", help="sync and reboot")
    p.add_argument("--wait", action="store_true", help="return once q2remote answers again")
    p = add("prof", help="sample demo's stacks for S seconds")
    p.add_argument("seconds", type=float, metavar="S")
    p.add_argument("--all", action="store_true", help="every thread")
    p.add_argument("--build", default=os.environ.get("Q2_BUILD"), metavar="DIR", help="the installed build (or Q2_BUILD)")
    return ap


def main(argv):
    ap = parser()
    a = ap.parse_args(argv)
    cmd = a.cmd
    if cmd is None:
        ap.print_help(); return 0
    if cmd == "sh":
        if a.timeout <= 0: raise ValueError("--timeout must be positive")
        if not a.command: raise ValueError("sh requires a non-empty command")
        out, rc = run(a.command, a.timeout)
        sys.stdout.buffer.write(out); return rc
    if cmd == "shot":
        screenshot(a.out, a.settle); return 0
    if cmd == "state":
        print(" ".join(f"{k}={v}" for k, v in state().items())); return 0
    if cmd == "wake":
        print("woke the screen" if wake() else "the screen is already on"); return 0
    if cmd == "devices":
        for d in devices():
            print(f"event{d['event']} {d['name']} handlers={d['handlers']} keys={sorted(bits(d['KEY']))} abs={sorted(bits(d['ABS']))}")
        return 0
    if cmd in ("key", "tap", "swipe", "wheel"):
        input_action(cmd, a); return 0
    if cmd == "push":
        print(push(a.local, a.remote)); return 0
    if cmd == "pull":
        pull(a.remote, a.local); return 0
    if cmd == "install":
        install(a.tar)
        print("update.tar is on the card: System settings → System Update → TF card update"); return 0
    if cmd == "flash":
        flash(a.tar, a.wait); return 0
    if cmd == "log":
        if a.f:
            shell(f"tail -f {LOG}", timeout=None, sink=sys.stdout.buffer); return 0
        if a.clear:
            shell(f": >{LOG}"); return 0
        if a.lines is not None and a.lines < 0: raise ValueError("usage: log [LINES|-f|--clear]")
        out, rc = run(f"tail -n {100 if a.lines is None else a.lines} {LOG}")
        sys.stdout.buffer.write(out); return rc
    if cmd == "find":
        print("\n".join(find())); return 0
    if cmd == "reboot":
        reboot(a.wait); return 0
    if cmd == "prof":
        if not 0 <= a.seconds < float("inf"): raise ValueError("prof requires S>=0")
        profile(a.seconds, a.all, a.build); return 0
    # events
    if a.n < 0 or a.seconds <= 0 or a.seconds > 3600: raise ValueError("events requires EVENT>=0 and 0<S<=3600")
    # Device busybox has no timeout(1); the stream may be silent for the whole window.
    out = shell(f"cat /dev/input/event{a.n} 2>/dev/null & p=$!; sleep {a.seconds:g}; kill $p", timeout=TIMEOUT + a.seconds)
    for sec, usec, typ, code, value in decode_events(out):
        print(f"{sec}.{usec:06d} type={typ} code={code} value={value}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(130)
    except (ValueError, OSError, RuntimeError) as e:
        print(f"q2remote: {e}", file=sys.stderr)
        sys.exit(2)
