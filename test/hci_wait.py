#!/usr/bin/env python3
"""hciplayer's futex and network waits (patch/peq_player.c): the built player under Unicorn.

The command handler's wrapper wakes the stopped loop when a command set the play flag (set-songurl) and the
paused loop when one changed its state (mcl-play's resume), and wakes nothing for a status query; the
stopped loop waits on the flag while 0, the paused loop on cmd_gen only while no command moved it.
On a slow stream only the main thread keeps the heartbeat alive and reacts to Next and Stop.
Usage: test/hci_wait.py BUILD_DIR"""
import pathlib, struct, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]/'tools'))
from build import jal, symbols
from mips import machine, read, stub_calls, word
from peq import CMD_DONE, IDLE_WAIT, PAUSE_WAIT
from unicorn import UC_HOOK_CODE, UC_HOOK_INTR
from unicorn.mips_const import *

out = pathlib.Path(sys.argv[1])/'peq'
raw = (out/'hciplayer').read_bytes()
ps = symbols(out/'peq.elf')
for (address, _), want in ((IDLE_WAIT, jal(ps['hci_idle_wait'])), (PAUSE_WAIT, jal(ps['hci_pause_wait'])),
                           (CMD_DONE, jal(ps['hci_command']))):
    assert struct.unpack_from('<I', raw, address-0x400000)[0] == want, hex(address)
FLAG, STACK, DONE, HANDLER, MPCTX, GEN = 0xb12274, 0x2008000, 0x2000000, 0x42be80, 0x2001000, ps['cmd_gen']

def machine_with(handler=lambda u: None):
    """The built player with a stand-in command handler, its context, and syscalls recorded."""
    u = machine(raw, DONE)
    word(u, 0xafb270, MPCTX), word(u, MPCTX + 4, 2)  # paused
    seen = []
    def syscall(u, intno, unused):
        seen.append(tuple(u.reg_read(r) for r in (UC_MIPS_REG_V0, UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2)))
        u.reg_write(UC_MIPS_REG_V0, 0), u.reg_write(UC_MIPS_REG_7, 0)
    def stand_in(u, address, size, unused):
        handler(u)
        u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
    u.hook_add(UC_HOOK_INTR, syscall)
    u.hook_add(UC_HOOK_CODE, stand_in, begin=HANDLER, end=HANDLER)
    return u, seen
def call(u, fn, a0=0):
    u.reg_write(UC_MIPS_REG_29, STACK), u.reg_write(UC_MIPS_REG_31, DONE), u.reg_write(UC_MIPS_REG_4, a0)
    u.emu_start(ps[fn], DONE, count=10000)

# A status query changes nothing: no wake.
u, seen = machine_with()
call(u, 'hci_command', 0x2002000); assert seen == [] and read(u, GEN) == 0, seen
# set-songurl sets the play flag: both loops are woken.
u, seen = machine_with(lambda u: word(u, FLAG, 1))
call(u, 'hci_command'); assert seen == [(4238, GEN, 129, 1), (4238, FLAG, 129, 1)] and read(u, GEN) == 1, seen
# mcl-play only sets the context's state to playing: the paused loop is woken.
u, seen = machine_with(lambda u: word(u, MPCTX + 4, 1))
call(u, 'hci_command'); assert seen == [(4238, GEN, 129, 1)], seen
# Next and Stop while paused set only their flags: the paused loop is woken.
for address in (0xb122ac, 0xb122b0):
    u, seen = machine_with(lambda u: word(u, address, 1))
    call(u, 'hci_command'); assert seen == [(4238, GEN, 129, 1)], (hex(address), seen)
# The command buffer reaches the handler.
got = []
u, seen = machine_with(lambda u: got.append(u.reg_read(UC_MIPS_REG_4)))
call(u, 'hci_command', 0x2002000); assert got == [0x2002000], got
# The stopped loop's wait: FUTEX_WAIT_PRIVATE on the flag while 0, with a timeout.
u, seen = machine_with()
call(u, 'hci_idle_wait', 10000); assert len(seen) == 1 and seen[0][:4] == (4238, FLAG, 128, 0), seen
# The pause loop: a wait while cmd_gen is as last seen; none once a command moved it.
u, seen = machine_with()
word(u, GEN, 5); call(u, 'hci_pause_wait')  # moved from the 0 last seen: no wait, 5 is seen
call(u, 'hci_pause_wait')                   # unchanged: waits while it is 5
word(u, GEN, 6); call(u, 'hci_pause_wait')  # a command while the loop checked: no wait
assert seen == [(4238, GEN, 128, 5)], seen
# A Pause undone with no PCM pause (the main thread never got there, on a double tap or inside a resume's write):
# no resume will come, so demo's mute(2) is released here, once. After a real pause, or Pause alone, resume's to do.
WAY, MUTED, DAC_FD, IOCTL = 0xb12294, 0xb12954, 0xb22964, 0xadd300
def tap(state, muted=0, way=0, fd=5, then=2):
    u, seen = machine_with(lambda u: word(u, MPCTX + 4, then))
    word(u, MPCTX + 4, state), word(u, MUTED, muted), word(u, WAY, way), word(u, DAC_FD, fd)
    released = []
    def ioctl(u, address, size, unused):
        released.append((u.reg_read(UC_MIPS_REG_4), u.reg_read(UC_MIPS_REG_5), read(u, u.reg_read(UC_MIPS_REG_6))))
        u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
    u.hook_add(UC_HOOK_CODE, ioctl, begin=IOCTL, end=IOCTL)
    call(u, 'hci_command')
    return released, read(u, MUTED)
assert tap(2, then=1) == ([(5, 0xc0044d1f, 0)], 0)
assert tap(2, muted=1, then=1) == ([], 1)           # a real pause: resume releases it, and its wait
assert tap(1, then=2) == ([], 0)                    # Pause alone
assert tap(2, then=2) == ([], 0)                    # a status query while paused
assert tap(2, way=1, then=1) == ([], 0)             # Bluetooth: demo's mute isn't this DAC's to hold
assert tap(2, fd=0, then=1) == ([], 0)
print('hciplayer futex waits: Play wakes the stopped loop, resume the paused one, status queries nothing; a Pause undone before the PCM paused releases the mute.')

# The player's network read, through its single-socket select and reconnect loop.
# A timeout clears the descriptor set and uses up the time slice. Sample and clear the heartbeat like the command thread.
def stream(late, command=0, preload=False, header=False, fd=37, pending=0):
    u, _ = machine_with()
    s, ctrl, beat = DONE + 0x2000, DONE + 0x3000, 0xb122a8
    if pending: word(u, pending, 1)
    for off, value in ((0x14, fd), (0x18, 2), (0x30, 4096), (0x40, 8192), (0x60, ctrl)):
        word(u, s + off, value)
    word(u, ctrl + 4, 1), word(u, ctrl + 0x20, 0x4c2a4c)
    waits = pulses = retries = 0
    def answer(pc, a, b, c, d, t):
        nonlocal waits, pulses, retries
        if pc == ps['hci_id']:
            return 2 if preload and a == 4222 else 1
        if pc == ps['peq_lib_select']:
            assert (a, c, d, read(u, t), read(u, t + 4)) == (fd + 1, 0, 0, 1, 0)
            assert u.mem_read(b, 128) == (1 << fd).to_bytes(128, 'little')
            if waits == late: return 1
            waits += 1
            word(u, b + 4 * (fd // 32), 0)
            word(u, t, 0)
            if command: word(u, command, 1)
        elif pc in (0xadccb0, 0xadcb20):  # stock heartbeat's mutex lock and unlock
            assert a == 0xb121f4 and read(u, beat) == (pc == 0xadcb20)
            if pc == 0xadcb20:
                word(u, beat, 0)
                pulses += 1
        elif pc in (0xadd130, ps['peq_lib_recv']):
            assert a == fd and waits == late and d == 0
            return 128
        elif pc == 0x4a6118:
            retries += 1
            word(u, 0xb122ac, 1)  # Next during a failed reconnect stops another retry
        else:
            assert pc in (0xadd0c0, ps['peq_lib_memset']) and b == 0 and c == 128
            u.mem_write(a, bytes(c))
        return 0
    stub_calls(u, (0xadd0c0, 0xadd130, 0x4a6118, 0xadccb0, 0xadcb20, ps['hci_id'], ps['peq_lib_memset'],
                   ps['peq_lib_select'], ps['peq_lib_recv']), answer, nargs=5)
    u.reg_write(UC_MIPS_REG_SP, STACK), u.reg_write(UC_MIPS_REG_RA, DONE)
    if header:
        u.reg_write(UC_MIPS_REG_S1, fd)
        start, end = 0x4c2564, 0x4c2578
    else:
        u.reg_write(UC_MIPS_REG_A0, s), u.reg_write(UC_MIPS_REG_A1, DONE + 0x4000)
        u.reg_write(UC_MIPS_REG_A2, 4096)
        start, end = 0x4a6234, DONE
    u.emu_start(start, end, count=20000)
    assert u.reg_read(UC_MIPS_REG_PC) == end
    return waits, pulses, retries, u.reg_read(UC_MIPS_REG_V0)

assert stream(0) == (0, 1, 0, 128)  # short reads with no full second of waiting
assert stream(8) == (8, 9, 0, 128)
assert stream(8, 0xb12080) == (8, 9, 0, 128)  # another seek still needs this stream
assert stream(8, 0xb122ac, preload=True) == (8, 0, 0, 128)
# The final one-second slice still accepts data. Check both sides of a word boundary and the last socket.
assert stream(9, fd=31) == (9, 10, 0, 128)
assert stream(10, fd=32) == (10, 10, 1, 0)
assert stream(5, header=True, fd=1023) == (5, 6, 0, 128)
assert stream(6, header=True, fd=0) == (6, 6, 0, 0xffffffff)
assert stream(11) == (10, 10, 1, 0)
assert stream(11, MPCTX + 0x14) == (10, 10, 0, 0)  # stock stop_play prevents a retry
assert stream(5, header=True) == (5, 6, 0, 128)
assert stream(5, 0xb12080, header=True) == (5, 6, 0, 128)
assert stream(5, 0xb122b0, preload=True, header=True) == (5, 0, 0, 128)
assert stream(7, header=True) == (6, 6, 0, 0xffffffff)
for kind in (0, 2):
    u, _ = machine_with()
    word(u, 0xb122ac, 1)
    stub_calls(u, (ps['hci_id'],), lambda *args: 1)
    call(u, 'hci_stream_end', kind)
    assert u.reg_read(UC_MIPS_REG_V0) == (kind == 2)  # only network retries heed Next
for cmd in (0xb122ac, 0xb122b0):  # Next, Stop
    assert stream(8, pending=cmd) == (0, 0, 0, 0)
    assert stream(5, header=True, pending=cmd) == (0, 0, 0, 0xffffffff)
    assert stream(1, preload=True, pending=cmd) == (1, 0, 0, 128)
    assert stream(8, cmd) == (1, 1, 0, 0)
    assert stream(5, cmd, header=True) == (1, 1, 0, 0xffffffff)

# An interrupted FLAC seek has no packet. Run stock's ds_get_packet and the probe
# through its bad-header exit, or up to the frame parser for both valid sync words.
for data, sync in ((None, None), (b'', None), (b'\xff', None), (b'\xff\xf8ab', 0), (b'\xff\xfa\xff\xf9ab', 2)):
    u, _ = machine_with()
    ds, buf = DONE + 0x2000, DONE + 0x3000
    if data:
        word(u, ds + 4, len(data)), word(u, ds + 8, buf)
        u.mem_write(buf, data)
    stub_calls(u, (0x48537c,), lambda *args: int(data is not None))  # failed refill or empty packet
    u.reg_write(UC_MIPS_REG_SP, STACK), u.reg_write(UC_MIPS_REG_RA, DONE)
    u.reg_write(UC_MIPS_REG_A0, ds)
    end = 0x48c4cc if sync is None else 0x48c45c
    u.emu_start(0x48c3cc, end, count=200)
    assert u.reg_read(UC_MIPS_REG_PC) == end
    if sync is None: assert u.reg_read(UC_MIPS_REG_V0) == 0x880000  # base of -1.0f
    else: assert u.reg_read(UC_MIPS_REG_A0) == buf + sync
print('hciplayer network waits: late data, timeout, Next, Stop, seek, preload and an interrupted FLAC probe passed.')
