"""The takeover's best-effort silence: real caller, mocked child and stock audio boundaries."""
import ctypes as C
import os
from pathlib import Path
import signal
import subprocess
import time
from typing import Any

import pytest

from conftest import O, Files
from test_nav_loop import hand_over, toasts
from test_output_volume import bt_link

COMMAND = b'head -c 32768 /dev/zero | aplay -q -D bluealsa -t raw -f S16_LE -r 48000 -c 2'
PID = 4321


@pytest.mark.parametrize('enabled, linked, receiver, ways', [
    (0, 1, 0, [1]), (1, 0, 0, [1]), (1, 1, 1, [1]),
    (1, 1, 0, [0]), (1, 1, 0, [2]), (1, 1, 0, [0, 1]), (1, 1, 0, [1, 0]),
])
def test_handover_skips_quiet_without_the_same_connected_output(fw, power, enabled, linked, receiver, ways):
    Files(fw, {})
    bt_link(fw)
    fw.var('g_bluetoothflag', C.c_ubyte).value = enabled
    fw.var('bt_linkstatus', C.c_ubyte).value = linked
    fw.var('bt__recv_pageflag', C.c_ubyte).value = receiver
    route = iter(ways)
    fw.mock('mclGetOutputWay', lambda *_: next(route))
    hand_over(fw)
    assert not fw.calls('fw_fork') and power('ended').value == 1


@pytest.mark.parametrize('status', [0, 1 << 8, 127 << 8, 9, 14, 124 << 8])
def test_handover_waits_once_before_gain_and_exits_whatever_the_child_status(fw, st, power, status):
    Files(fw, {})
    seen = toasts(fw)
    bt_link(fw)
    st('charge_held').value = 1
    events: list[Any] = []
    fw.mock('player_stop', lambda *_: events.append('stop'))
    fw.mock('fw_fork', lambda *_: events.append('fork') or PID)
    fw.mock('btctl_transport_get_volume', lambda *_: events.append('get_volume') or 40)
    fw.mock('btctl_transport_set_volume', lambda *_: events.append('set_volume'))
    fw.mock('switch_charge_enable', lambda *_: events.append('charge'))
    fw.mock('fw_system', lambda cmd, *_: events.append(C.string_at(cmd)))
    errno = fw.fn('fw___errno_location', C.POINTER(C.c_int))()

    def wait(pid, out, options, *_):
        events.append(('wait', pid, options))
        C.c_int.from_address(out).value = status
        errno[0] = 99
        return pid
    fw.mock('fw_waitpid', wait)
    hand_over(fw)
    assert events[:6] == ['stop', 'fork', ('wait', PID, 1), 'charge', 'get_volume', 'set_volume']
    assert events[-1].endswith(b'kill -9 $PPID')
    assert len(fw.calls('fw_fork')) == 1 and len(fw.calls('fw_waitpid')) == 1
    assert [(C.c_int(c[1][0]).value, c[1][1]) for c in fw.calls('chapter_kill')] == ([(-PID, 9)] if status else [])
    assert not seen and power('ended').value == 1


@pytest.mark.parametrize('mode', ['fork', 'timeout', 'stuck', 'eintr', 'wait_error', 'no_child'])
def test_quiet_failures_are_bounded_and_still_hand_over(fw, power, mode):
    Files(fw, {})
    bt_link(fw)
    seen = toasts(fw)
    fw.mock('fw_fork', lambda *_: -1 if mode == 'fork' else PID)
    errno = fw.fn('fw___errno_location', C.POINTER(C.c_int))()
    slept, killed = [], []
    fw.mock('sleep_ms', lambda ms, *_: slept.append(ms))
    fw.mock('chapter_kill', lambda pid, sig, *_: killed.append((C.c_int(pid).value, sig)))

    def wait(pid, out, options, *_):
        if mode in ('wait_error', 'no_child', 'eintr'):
            errno[0] = {'wait_error': 5, 'no_child': 10, 'eintr': 4}[mode]
            return -1
        if killed and mode != 'stuck':
            C.c_int.from_address(out).value = 9
            return pid
        return 0
    fw.mock('fw_waitpid', wait)
    hand_over(fw)
    assert not seen and power('ended').value == 1
    assert sum(slept) <= 4000 and all(c[1][2] == 1 for c in fw.calls('fw_waitpid'))
    assert killed == ([] if mode in ('fork', 'no_child') else [(-PID, 9), (PID, 9)])
    if mode == 'fork':
        assert not fw.calls('fw_waitpid')
    if mode in ('timeout', 'stuck', 'eintr'):
        assert sum(slept) >= 3000


KILLS = [('kill', -PID, 9), ('kill', PID, 9)]  # its session, then the child itself (before setsid made one)


def quiet(fw, before, after=((0, 0),)):
    """bt_handover_quiet with the silence's child at PID. waitpid answers before, a (result, errno), until the child
    is killed, then after's answers in turn, the last for good; 'reaped' is the child's pid. The waits, kills and
    sleeps, in order."""
    bt_link(fw)
    events: list[Any] = []
    late: list[int] = []
    errno = fw.fn('fw___errno_location', C.POINTER(C.c_int))()
    fw.mock('fw_fork', lambda *_: PID)
    fw.mock('sleep_ms', lambda ms, *_: events.append('sleep'))
    fw.mock('chapter_kill', lambda pid, sig, *_: events.append(('kill', C.c_int(pid).value, sig)))

    def wait(pid, out, options, *_):
        if KILLS[1] in events:
            late.append(1)
            got, errno[0] = after[min(len(late), len(after)) - 1]
        else:
            got, errno[0] = before
        events.append('wait')
        C.c_int.from_address(out).value = 0
        return pid if got == 'reaped' else got
    fw.mock('fw_waitpid', wait)
    fw.fn('bt_handover_quiet', None, C.c_int)(1)
    assert not fw.calls('fw_execl') and not fw.calls('child_exit')  # the parent's side alone
    assert {(C.c_int(a[0]).value, a[2]) for _, a in fw.calls('fw_waitpid')} == {(PID, 1)}  # its child's, WNOHANG: never a blocking wait
    return events


def test_a_stale_echild_in_errno_is_not_the_child_being_gone(fw):
    """ECHILD counts only as waitpid's own answer. Left in errno by an earlier call while the child still runs, it
    must not end the wait early and leave the silence playing into the takeover."""
    events = quiet(fw, (0, 10))  # still running at each look
    assert [e for e in events if e not in ('wait', 'sleep')] == KILLS and events.index(KILLS[0]) > events.index('sleep')


def test_a_wait_that_fails_for_another_reason_ends_the_wait_at_once(fw):
    """An error other than EINTR and ECHILD (EIO here) gives up on the child there and then, with none of the 3 s spent."""
    events = quiet(fw, (-1, 5), after=[(-1, 5)])
    assert events[:3] == ['wait', *KILLS] and 'sleep' not in events


@pytest.mark.parametrize('after', [[(-1, 4), (0, 0), ('reaped', 0)], [('reaped', 0)], [(-1, 10)]],
                         ids=['interrupted, still dying, then reaped', 'reaped at once', 'gone'])
def test_the_child_killed_at_its_limit_is_looked_for_until_it_is_reaped_and_no_longer(fw, after):
    """After the kill the child is reaped, not left a zombie: looked at again through an interruption and while it
    still dies, and not again once it is reaped or waitpid says there is none."""
    events = quiet(fw, (0, 0), after)
    late = events[events.index(KILLS[1]) + 1:]
    assert events[events.index(KILLS[1]) - 1] == KILLS[0] and late.count('wait') == len(after)  # each answer asked for, none after the last
    assert ('wait', 'wait') not in zip(late, late[1:])  # a sleep between any two looks: no busy loop


def test_quiet_keeps_the_callers_errno(fw):
    bt_link(fw)
    errno = fw.fn('fw___errno_location', C.POINTER(C.c_int))()
    errno[0] = 17
    def refused_fork(*_):
        errno[0] = 99
        return -1
    fw.mock('fw_fork', refused_fork)
    fw.fn('bt_handover_quiet', None, C.c_int)(1)
    assert errno[0] == 17


def test_the_child_scores_itself_first_execs_the_silence_and_ends_there(fw):
    """With fork answering 0 this is the child: it makes itself the OOM killer's first choice (child_oom_first), execs
    the silence's pipeline once, and ends there if the exec fails, never going back into demo."""
    bt_link(fw)
    fw.mock('fw_fork', lambda *_: 0)
    fw.mock('fw_open', lambda path, *_: 9 if C.string_at(path) == b'/proc/self/oom_score_adj' else -1)
    fw.mock('fw_execl', lambda *_: -1)  # the exec failed
    fw.fn('bt_handover_quiet', None, C.c_int)(1)
    seen = ('fw_open', 'fw_write', 'fw_execl', 'child_exit', 'fw_waitpid', 'chapter_kill')
    calls = [(n, a) for n, a in fw.calls() if n in seen]
    assert [n for n, _ in calls] == ['fw_open', 'fw_write', 'fw_execl', 'child_exit']
    (_, opened), (_, wrote), (_, execd), (_, ended) = calls
    assert C.string_at(opened[0]) == b'/proc/self/oom_score_adj' and (wrote[0], C.string_at(wrote[1], wrote[2])) == (9, b'1000')
    assert [C.string_at(a) for a in execd[:5]] == [b'/usr/bin/setsid', b'setsid', b'/bin/sh', b'-c', COMMAND] and execd[5] == 0
    assert C.c_int(ended[0]).value == 127


def test_a_stuck_child_gets_the_whole_grace_after_its_kill(fw):
    """Stuck: the 3 s budget waited out in 20 ms steps (150), then the kill and FF_GRACE_MS more for it to go."""
    slept = []
    bt_link(fw)
    fw.mock('fw_fork', lambda *_: PID)
    fw.mock('sleep_ms', lambda ms, *_: slept.append(ms))
    killed = []
    fw.mock('chapter_kill', lambda pid, sig, *_: killed.append((C.c_int(pid).value, sig)))
    fw.mock('fw_waitpid', lambda *_: 0)  # never reaped
    fw.fn('bt_handover_quiet', None, C.c_int)(1)
    assert killed == [(-PID, 9), (PID, 9)]
    assert sum(slept) == 150 * 20 + O['FF_GRACE_MS'] and set(slept) == {20}


@pytest.mark.parametrize('mode', ['ok', 'failed', 'hung', 'shell_killed', 'exec_failed'])
def test_real_pipeline_has_finite_silence_and_cleans_up_its_process_group(tmp_path, mode):
    """Compile the real module with host calls; a fake aplay receives bytes without opening audio.
    Unlike firmware mocks this exercises fork, stock command arguments, session setup, wait and kill."""
    header = tmp_path/'host.h'
    header.write_text('''
#define Q2_NAVIGATION_H
#include <errno.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <signal.h>
#include <sys/wait.h>
#define FF_GRACE_MS 1000
#define child_exit _exit
#define chapter_kill kill
#define execl handover_execl
extern int g_bluetoothflag, bt_linkstatus;
int headset_phone_link(void);
int mclGetOutputWay(void), handover_execl(const char *, const char *, ...);
void child_oom_first(void), sleep_ms(unsigned), bt_handover_quiet(int);
''')
    harness = tmp_path/'main.c'
    harness.write_text('''
int g_bluetoothflag = 1, bt_linkstatus = 1;
int headset_phone_link(void) { return 0; }
int mclGetOutputWay(void) { return 1; }
void child_oom_first(void) {}
void sleep_ms(unsigned ms) { usleep(ms * 1000); }
int handover_execl(const char *file, const char *arg, ...) {
    char *argv[6] = {(char *)arg};
    va_list ap;
    va_start(ap, arg);
    for (int i = 1; i < 5; ++i) argv[i] = va_arg(ap, char *);
    va_end(ap);
    FILE *f = fopen(getenv("PID_FILE"), "w");
    if (!f) _exit(126);
    fprintf(f, "%d", getpid()); fclose(f);
    f = fopen(getenv("EXEC_FILE"), "w");
    if (!f) _exit(126);
    fprintf(f, "%s\\n%s\\n%s\\n%s\\n%s\\n%s\\n", file, arg, argv[1], argv[2], argv[3], argv[4] ? "BAD" : "NULL");
    fclose(f);
    if (!strcmp(getenv("MODE"), "exec_failed")) { errno = ENOENT; return -1; }
    return execv(file, argv);
}
int main(void) { errno = 17; bt_handover_quiet(1); return errno != 17; }
''')
    executable = tmp_path/'handover'
    source = Path(__file__).resolve().parents[2]/'patch/bt_handover.c'
    flags = ['-fsanitize=address,undefined', '-fno-sanitize-recover=undefined', '-fno-omit-frame-pointer'] if os.environ.get('Q2_FW_SANITIZE') else []
    subprocess.run(['cc', '-O0', *flags, '-include', str(header), str(source), str(harness), '-o', str(executable)], check=True)
    aplay = tmp_path/'aplay'
    aplay.write_text('''#!/bin/sh
printf '%s\n' "$*" > "$ARGS_FILE"
cat > "$DATA_FILE"
case "$MODE" in
  failed) exit 1 ;;
  hung) exec sleep 30 ;;
  shell_killed) kill -KILL "$PPID"; exec sleep 30 ;;
esac
''')
    aplay.chmod(0o755)
    pid_file, args_file, data_file, exec_file = (tmp_path/n for n in ('pid', 'args', 'data', 'exec'))
    env = dict(os.environ, PATH=str(tmp_path)+os.pathsep+os.environ['PATH'], MODE=mode,
               PID_FILE=str(pid_file), ARGS_FILE=str(args_file), DATA_FILE=str(data_file), EXEC_FILE=str(exec_file))
    start = time.monotonic()
    try:
        result = subprocess.run([str(executable)], env=env, timeout=6, capture_output=True)
        elapsed = time.monotonic() - start
        assert result.returncode == 0, result.stderr
        assert exec_file.read_text().splitlines() == ['/usr/bin/setsid', 'setsid', '/bin/sh', '-c', COMMAND.decode(), 'NULL']
        if mode == 'exec_failed':
            assert not data_file.exists() and not args_file.exists()
            assert not Path('/proc', pid_file.read_text()).exists()  # real _exit(127), reaped
        else:
            assert data_file.read_bytes() == bytes(32768)
            assert args_file.read_text().strip() == '-q -D bluealsa -t raw -f S16_LE -r 48000 -c 2'
        if mode == 'hung':
            assert 2.8 <= elapsed < 5
        group = int(pid_file.read_text())
        # A killed grandchild can await container init's reap, but none may still be running.
        alive = []
        for p in Path('/proc').glob('[0-9]*/stat'):
            try:
                fields = p.read_text().rsplit(')', 1)[1].split()
                if int(fields[2]) == group and fields[0] != 'Z': alive.append(p)
            except (FileNotFoundError, ProcessLookupError):
                pass
        assert not alive
    finally:
        if pid_file.exists():
            try:
                os.killpg(int(pid_file.read_text()), signal.SIGKILL)
            except ProcessLookupError:
                pass
