"""Shared duration service: real C, fake card/TagLib/thread boundary, no stock ZIP needed."""
import ctypes as C
import random
import sqlite3
import struct

import pytest

import faults
from conftest import O, Files, claim
from test_coverflow import OGG_TAGS_MAX, ogg, style  # noqa: F401
from test_nav_library_pages import Config, LENGTHS, Probe, lengths, path_key, song, ui  # noqa: F401
from test_playlist_art import real_sqlite

DUR_SONGS = 100000
NR_SETPRIORITY, NR_IOPRIO_SET, IOPRIO_CLASS_IDLE = 4097, 4314, 3  # MIPS o32 (asm/unistd.h); linux/ioprio.h


class Job(C.Structure):
    _fields_ = [('path', C.c_void_p), ('tracks', C.c_uint), ('record', C.c_uint64 * 3)]


class Ds(C.Structure):
    _fields_ = [('blob', C.c_void_p), ('out', C.c_void_p), ('jobs', C.POINTER(Job)),
                *((k, C.c_uint) for k in ('n', 'out_n', 'writable', 'njobs', 'cap', 'total', 'fresh', 'pass_', 'whole')),
                ('thread', C.c_ulong),
                *((k, C.c_int) for k in ('running', 'done', 'cancel', 'exited', 'due'))]


def seconds(fw, record):
    return fw.fn('duration_seconds', C.c_int, C.c_void_p)(record)


def start(fw, ui, records):
    return fw.fn('durations_start', C.c_int, C.c_void_p)(ui.deques.new(records))


def busy(fw):
    return fw.fn('durations_busy', C.c_int, C.c_void_p, C.c_void_p)(None, None)


def finish(fw, probe):
    probe.run()
    assert busy(fw) == 0


def record(key, sec, stamp=(1000, 2000, 0)):
    return struct.pack('<Q3Ii', key, *stamp, sec)


def bare(path, keep):
    """A record of its path alone, every other field 0, for a path longer than song()'s texts may be."""
    p, r = C.create_string_buffer(path), C.create_string_buffer(O['REC_SIZE'])
    C.c_void_p.from_address(C.addressof(r) + O['REC_PATH']).value = C.addressof(p)
    keep += [p, r]
    return C.addressof(r)


def test_cache_is_looked_up_by_path_with_no_file_probes(fw, song):
    Files(fw, {LENGTHS: lengths((b'/m/a', 225), (b'/m/b', 3601))})
    assert [seconds(fw, song(p)) for p in (b'/m/a', b'/m/b', b'/m/c')] == [225, 3601, -1]
    assert not fw.calls('taglib_file_new') and not fw.calls('ringnav_statx')


@pytest.mark.parametrize('cue,end,want', [(0, 0, 1000), (30, 90, 60), (900, 0, 100), (1200, 0, 0), (-1, 0, 1000)])
def test_cue_duration_is_relative_to_the_track(fw, song, cue, end, want):
    Files(fw, {LENGTHS: lengths((b'/m/a', 1000))})
    assert seconds(fw, song(b'/m/a', cue=cue, end=end)) == want


@pytest.fixture
def stock_clock(fw):
    """toolsTimeItoa with stock's own formats, %02d:%02d and %02d:%02d:%02d from an hour (the build rewrites them to %d:...)."""
    def itoa(out, sec, *_):
        text = b'%02d:%02d:%02d' % (sec // 3600, sec // 60 % 60, sec % 60) if sec >= 3600 else b'%02d:%02d' % (sec // 60, sec % 60)
        C.memmove(out, text + b'\0', len(text) + 1)
    fw.mock('toolsTimeItoa', itoa)


@pytest.mark.parametrize('sec,want', [(0, b''), (1, b'00:01'), (225, b'03:45'), (3599, b'59:59'), (3600, b'01:00:00'), (36001, b'10:00:01')])
def test_duration_labels_are_stock_s(fw, song, stock_clock, st, sec, want):
    Files(fw, {LENGTHS: lengths((b'/m/a', sec))})
    st('scan_durations').value = st('pod_read').value = 1
    out = C.create_string_buffer(b'junk', 24)
    fw.fn('duration_text', C.c_char_p, C.c_char_p, C.c_uint, C.c_void_p)(out, len(out), song(b'/m/a'))
    assert out.value == want and len(fw.calls('toolsTimeItoa')) == (sec > 0)


def test_a_label_reads_the_switch_itself(fw, song, stock_clock):
    """duration_text reads Scan Song Durations (pod_settings) before it looks, so the first label of a boot has it."""
    Files(fw, {LENGTHS: lengths((b'/m/a', 225))})
    Config(fw, SCANDURATIONS=b'1')
    out = C.create_string_buffer(b'junk', 24)
    fw.fn('duration_text', C.c_char_p, C.c_char_p, C.c_uint, C.c_void_p)(out, len(out), song(b'/m/a'))
    assert out.value == b'03:45'


def test_no_label_with_the_switch_off_though_long_songs_measured(fw, song, stock_clock):
    Config(fw, SCANDURATIONS=b'0')
    Files(fw, {LENGTHS: lengths((b'/m/a', 225))})
    out = C.create_string_buffer(b'junk', 24)
    fw.fn('duration_text', C.c_char_p, C.c_char_p, C.c_uint, C.c_void_p)(out, len(out), song(b'/m/a'))
    assert out.value == b'' and seconds(fw, song(b'/m/a')) == 225


A = path_key(b'/m/a')


@pytest.mark.parametrize('data', [b'', b'old hash-only cache', b'Q2DUR1\0\0' + record(A, 1),  # #347's first format
                                  lengths((b'/m/a', 1))[:-1], lengths((b'/m/a', 1)) + bytes(3),  # a record cut; a whole record, then 3 stray bytes
                                  b'Q2DUR2\0\0' + record(A, 1) + record(A, 2),
                                  b'Q2DUR2\0\0' + record(A + 1, 1) + record(A, 2), b'Q2DUR2\0\0' + record(A, -1)])
def test_bad_cache_is_rejected_whole(fw, song, data):
    Files(fw, {LENGTHS: data})
    assert seconds(fw, song(b'/m/a')) == -1
    assert fw.var('durations__ds', Ds).n == 0


def test_missing_cache_and_null_song(fw, song):
    Files(fw)
    assert seconds(fw, None) == -1 and seconds(fw, song(b'/m/a')) == -1
    assert fw.var('durations__ds', Ds).writable == 1


def test_a_record_with_no_path_has_no_length_and_gets_no_job(fw, ui, song):
    """duration_seconds, duration_path_ok and duration_all_known each guard a record whose path is NULL: it has no
    length, and the song beside it is measured as ever."""
    Files(fw)
    probe = Probe(fw, {b'/m/a': 225})
    none = C.create_string_buffer(O['REC_SIZE'])  # every field 0: no path, no CUE range
    assert seconds(fw, C.addressof(none)) == -1
    assert start(fw, ui, [C.addressof(none), song(b'/m/a')])
    finish(fw, probe)
    assert probe.opened == [b'/m/a'] and seconds(fw, C.addressof(none)) == -1 and seconds(fw, song(b'/m/a')) == 225


def test_arbitrary_cache_bytes_are_safe(fw, song):
    files, rng = Files(fw), random.Random(0x1e4)
    state, a = fw.var('durations__ds', Ds), song(b'/m/a')
    for _ in range(800):
        data = rng.randbytes(rng.randrange(128))
        files.files[LENGTHS] = b'Q2DUR2\0\0' + data if rng.random() < 0.5 else data
        state.writable, state.blob, state.n = 0, None, 0  # read again; the last load leaks, a test alone
        seconds(fw, a)


def test_long_songs_measures_with_the_switch_off_on_a_lowered_worker(fw, ui, song):
    Files(fw)
    Config(fw)
    probe = Probe(fw, {b'/m/a': 225})
    assert start(fw, ui, [song(b'/m/a')])
    probe.run()
    first = [name for name, _ in fw.calls() if name in ('cf_syscall', 'ringnav_statx')]
    assert first[:3] == ['cf_syscall'] * 3  # gettid, setpriority, ioprio_set: before the first stat
    asked = {}
    for name, a in fw.calls():
        if name == 'cf_syscall':
            asked.setdefault(a[0], a[3])  # each number's first call
    assert asked[NR_SETPRIORITY] == 19 and asked[NR_IOPRIO_SET] >> 13 == IOPRIO_CLASS_IDLE  # thread_lower(1): nice 19, idle I/O
    assert busy(fw) == 0 and seconds(fw, song(b'/m/a')) == 225


@pytest.mark.parametrize('sec', [225, 0])  # a file measured to no length is not opened again either
def test_unchanged_file_is_statted_once_not_reparsed_or_rewritten(fw, tmp_path, song, sec):
    up = Update(fw, tmp_path, [b'/m/a'], cache=lengths((b'/m/a', sec)))
    assert seconds(fw, song(b'/m/a')) == sec
    table = up.state.blob
    up.probe.seconds[b'/m/a'] = 999
    up.measure()
    assert seconds(fw, song(b'/m/a')) == sec and up.probe.opened == [] and len(fw.calls('ringnav_statx')) == 1
    assert up.state.blob == table  # no second table for an unchanged library
    assert not fw.calls('fw_fwrite') and up.files.files[LENGTHS] == lengths((b'/m/a', sec))


@pytest.mark.parametrize('stamp', [(1001, 2000, 0), (1000, 2001, 0), (1000, 2000, 1)])
def test_changed_file_replaces_old_duration(fw, tmp_path, song, stamp):
    up = Update(fw, tmp_path, [b'/m/a'], cache=lengths((b'/m/a', 225)))
    up.probe.seconds[b'/m/a'], up.probe.stamps[b'/m/a'] = 320, stamp
    up.measure()
    assert up.probe.opened == [b'/m/a'] and seconds(fw, song(b'/m/a')) == 320
    assert up.files.files[LENGTHS] == lengths((b'/m/a', 320), stamp=stamp)
    assert not up.toasts  # an edit is measured without the message


def test_a_file_that_changes_while_measured_keeps_its_old_length(fw, tmp_path, song):
    up = Update(fw, tmp_path, [b'/m/a'], cache=lengths((b'/m/a', 225)))
    probe = up.probe
    probe.seconds[b'/m/a'], probe.stamps[b'/m/a'] = 320, (1001, 2000, 0)
    opened = probe.open
    fw.mock('taglib_file_new', lambda *a: probe.stamps.update({b'/m/a': (1002, 2000, 0)}) or opened(*a))
    written = len(fw.calls('fw_fwrite'))
    up.measure()
    assert seconds(fw, song(b'/m/a')) == 225  # measured again at the next Update Library pass
    assert len(fw.calls('fw_fwrite')) == written  # the rejected probe changed no record, so the cache is not saved


def test_duplicate_cue_paths_are_probed_once_and_jobs_own_paths(fw, ui, song):
    Files(fw)
    probe = Probe(fw, {b'/m/a': 900})
    a, b = song(b'/m/a', cue=0), song(b'/m/a', cue=500)
    records = ui.deques.new([a, b])
    assert fw.fn('durations_start', C.c_int, C.c_void_p)(records)
    del ui.deques.lists[records]  # caller's snapshot can go before the worker runs
    finish(fw, probe)
    assert probe.opened == [b'/m/a'] and [seconds(fw, r) for r in (a, b)] == [900, 400]


def test_cue_runs_keep_one_path_each_and_count_every_track(fw, tmp_path):
    a, b = b'/m/disc.flac', b'/m/other.flac'
    paths = [a] * 1500 + [b] * 12 + [a] * 6
    up = Update(fw, tmp_path, paths)
    up.scanned(), up.poll(2)
    ds = up.state
    assert ds.njobs == 3 and ds.cap < len(paths)
    assert [ds.jobs[i].tracks for i in range(ds.njobs)] == [1500, 12, 6]
    assert ds.total == len(paths) and not ds.done
    up.probe.run()
    assert ds.done == ds.total and sorted(up.probe.opened) == [a, b]
    up.poll()
    assert up.files.files[LENGTHS] == lengths((a, 225), (b, 225))
    assert not ds.jobs and not ds.njobs and not ds.fresh
    up.measure()
    assert len(up.toasts) == 1  # the second pass has no missing length


def test_one_shared_worker_and_results_published_only_after_join(fw, ui, song):
    Files(fw)
    probe = Probe(fw, {b'/m/a': 225})
    a = song(b'/m/a')
    assert start(fw, ui, [a]) and start(fw, ui, [a])
    assert len(probe.threads) == 1 and seconds(fw, a) == -1
    probe.run()
    assert seconds(fw, a) == -1
    busy(fw)
    assert seconds(fw, a) == 225 and len(fw.calls('fw_pthread_join')) == 1


def test_a_start_just_after_the_worker_ends_joins_it(fw, ui, song):
    """No poll between: the start joins the ended worker itself and finds this library's pass complete."""
    Files(fw)
    probe = Probe(fw, {b'/m/a': 225})
    records = [song(b'/m/a')]
    assert start(fw, ui, records)
    probe.run()
    assert not start(fw, ui, records) and not fw.var('durations__ds', Ds).running
    assert len(probe.threads) == 1 and len(fw.calls('fw_pthread_join')) == 1 and seconds(fw, song(b'/m/a')) == 225


def test_a_complete_pass_is_not_walked_again_until_the_library_changes(fw, ui, song):
    Files(fw)
    probe = Probe(fw, {})
    probe.stamps[b'/m/a'] = None  # never statted: it stays without a length
    assert start(fw, ui, [song(b'/m/a')])
    finish(fw, probe)
    assert not start(fw, ui, [song(b'/m/a')]) and len(probe.threads) == 1
    fw.var('library_gen', C.c_uint).value += 2  # an update rewrote it
    assert start(fw, ui, [song(b'/m/a')]) and len(probe.threads) == 2


def test_long_songs_walks_nothing_when_every_song_has_a_length(fw, ui, song):
    """After a restart: the durations state is RAM, so no pass is on record, but the cache covers the library."""
    Files(fw, {LENGTHS: lengths((b'/m/a', 225))})
    probe = Probe(fw, {})
    assert not start(fw, ui, [song(b'/m/a')]) and not probe.threads and not fw.calls('ringnav_statx')
    state = fw.var('durations__ds', Ds)
    assert not state.jobs and not state.total


def test_a_walk_over_cached_songs_makes_no_job_and_an_uncached_one_still_gets_its_job(fw, ui, song):
    """Every song cached: no job is made, as before. The host build's malloc is libc's, so the copies it saves
    (strdup of each path) are not counted here; this pins the results alone."""
    Files(fw, {LENGTHS: lengths((b'/m/a', 225))})
    probe = Probe(fw, {})
    assert not start(fw, ui, [song(b'/m/a'), song(b'/m/a')]) and not probe.threads
    state = fw.var('durations__ds', Ds)
    assert not state.jobs and not state.total and not state.running
    assert start(fw, ui, [song(b'/m/a'), song(b'/m/b')]) and len(probe.threads) == 1
    assert state.total == 2 and state.running


def test_cancel_preserves_cached_records_and_does_not_join_a_running_worker(fw, ui, song):
    files = Files(fw, {LENGTHS: lengths((b'/m/a', 225))})
    probe = Probe(fw, {b'/m/b': 900})
    assert start(fw, ui, [song(b'/m/a'), song(b'/m/b')])
    fw.fn('durations_cancel', None)()
    assert busy(fw) == 1
    assert not fw.calls('fw_pthread_join')
    finish(fw, probe)
    assert probe.opened == [] and files.files[LENGTHS] == lengths((b'/m/a', 225))


def test_a_cancelled_pass_keeps_what_it_measured(fw, ui, song):
    files = Files(fw)
    probe = Probe(fw, {b'/m/a': 225, b'/m/b': 900})
    opened = probe.open
    fw.mock('taglib_file_new', lambda *a: fw.fn('durations_cancel', None)() or opened(*a))  # during the first file
    assert start(fw, ui, [song(b'/m/a'), song(b'/m/b')])
    finish(fw, probe)
    first, = probe.opened
    assert files.files[LENGTHS] == lengths((first, probe.seconds[first]))


def test_failed_stat_keeps_the_cached_duration(fw, tmp_path, song):
    """A card gone under the worker (Standby, USB storage, pulled) fails every stat: the cache stays."""
    up = Update(fw, tmp_path, [b'/m/a'], cache=lengths((b'/m/a', 225)))
    up.probe.seconds[b'/m/a'], up.probe.stamps[b'/m/a'] = 500, None
    up.measure()
    assert seconds(fw, song(b'/m/a')) == 225 and up.probe.opened == [] and not fw.calls('fw_fwrite')
    assert up.files.files[LENGTHS] == lengths((b'/m/a', 225))


def test_a_file_never_statted_rewrites_nothing(fw, ui, song):
    files = Files(fw, {LENGTHS: lengths((b'/m/a', 225))})
    probe = Probe(fw, {})
    probe.stamps[b'/m/gone'] = None  # deleted over USB while still in the library
    assert start(fw, ui, [song(b'/m/a'), song(b'/m/gone')])
    finish(fw, probe)
    assert not fw.calls('fw_fwrite') and files.files[LENGTHS] == lengths((b'/m/a', 225))


def moded(fw, probe, mode):
    """probe's statx with stx_mode mode for every file."""
    stat = probe.stat

    def other(dirfd, path, flags, mask, out, *_):
        got = stat(dirfd, path, flags, mask, out)
        (C.c_uint * 64).from_address(out)[7] = mode
        return got
    fw.mock('ringnav_statx', other)


@pytest.mark.parametrize('mode, measured', [(0o040755, 0), (0o010644, 0), (0o020660, 0), (0o060660, 0), (0o140755, 0),
                                            (0o100755, 1), (0o100000, 1), (0o100777, 1)],
                         ids=['a folder', 'a FIFO', 'a character device', 'a block device', 'a socket', 'executable', 'no bits', 'every bit'])
def test_only_a_regular_file_is_opened_to_measure_whatever_its_permission_bits(fw, ui, song, mode, measured):
    """A library row can outlive its file. With anything but a regular file at its path now, TagLib is not given it
    (a FIFO's open would not come back) and it has no length. The type alone decides."""
    Files(fw)
    probe = Probe(fw, {b'/m/a.flac': 300})
    moded(fw, probe, mode)
    assert start(fw, ui, [song(b'/m/a.flac')])
    finish(fw, probe)
    assert probe.opened == [b'/m/a.flac'] * measured and seconds(fw, song(b'/m/a.flac')) == (300 if measured else -1)


def test_an_ogg_file_whose_comment_header_is_oversized_gets_no_length_and_no_taglib(fw, ui, song):
    """docs/internals.md, Song durations: TagLib would read such a header whole (ogg_tags), so the file is tried and
    left with no length."""
    Files(fw, {'/m/a.ogg': ogg(OGG_TAGS_MAX + 1)})
    probe = Probe(fw, {b'/m/a.ogg': 225})
    assert start(fw, ui, [song(b'/m/a.ogg')])
    finish(fw, probe)
    assert probe.opened == [] and seconds(fw, song(b'/m/a.ogg')) == 0


def test_a_path_that_isn_t_absolute_gets_no_job(fw, ui, song):
    """Only an absolute path gets a job (duration_path_ok); a row with any other is passed over and never statted,
    and the rows beside it are measured as ever."""
    Files(fw)
    probe = Probe(fw, {b'm/a.flac': 300, b'/m/b.flac': 200})
    stat, statted = probe.stat, set()
    fw.mock('ringnav_statx', lambda dirfd, path, *rest: statted.add(C.string_at(path)) or stat(dirfd, path, *rest))
    assert start(fw, ui, [song(b'm/a.flac'), song(b'/m/b.flac')])
    finish(fw, probe)
    assert probe.opened == [b'/m/b.flac'] and statted == {b'/m/b.flac'}
    assert (seconds(fw, song(b'm/a.flac')), seconds(fw, song(b'/m/b.flac'))) == (-1, 200)


@pytest.mark.parametrize('size, sec', [(4095, 300), (4096, -1)])
def test_a_path_of_4095_bytes_is_measured_and_one_of_4096_is_not(fw, ui, size, sec):
    """The longest path that fits: PATH_MAX is 4096 with its NUL (duration_path_ok)."""
    Files(fw)
    path, keep = b'/' + b'a' * (size - 1), []
    probe = Probe(fw, {path: 300})
    assert bool(start(fw, ui, [bare(path, keep)])) == (sec > 0)  # 4096: no job started
    if sec > 0:
        finish(fw, probe)
    assert probe.opened == ([path] if sec > 0 else []) and seconds(fw, bare(path, keep)) == sec


def test_a_file_over_2_gib_is_measured(fw, ui, song):
    Files(fw)
    probe = Probe(fw, {b'/m/dsd.dsf': 900})
    stat = probe.stat
    def big(dirfd, path, flags, mask, out, *_):
        stat(dirfd, path, flags, mask, out)
        (C.c_uint * 64).from_address(out)[11] = 1  # stx_size's high word: 4 GiB more
    fw.mock('ringnav_statx', big)
    assert start(fw, ui, [song(b'/m/dsd.dsf')])
    finish(fw, probe)
    assert seconds(fw, song(b'/m/dsd.dsf')) == 900


def test_removed_files_are_pruned_after_a_complete_scan(fw, tmp_path, song):
    # Two tracks from one file: as many jobs as cached records, but one key is gone.
    up = Update(fw, tmp_path, [b'/m/a', b'/m/a'], cache=lengths((b'/m/a', 225), (b'/m/deleted', 900)))
    up.measure()
    assert seconds(fw, song(b'/m/deleted')) == -1 and up.files.files[LENGTHS] == lengths((b'/m/a', 225))


def test_a_failed_save_keeps_the_lengths_in_memory(fw, ui, song):
    files = Files(fw)
    fw.mock('fw_fwrite', lambda *_: 0)
    probe = Probe(fw, {b'/m/a': 700})
    assert start(fw, ui, [song(b'/m/a')])
    finish(fw, probe)
    assert seconds(fw, song(b'/m/a')) == 700 and not files.files  # no cache, and no temporary file left where it was written


@pytest.mark.parametrize('over, kept', [(1, False), (0, True)])
def test_a_cache_over_the_cap_is_replaced_and_one_that_failed_to_read_is_kept(fw, ui, song, over, kept):
    """#347's first format held every path in this file, up to 16 MB: over the cap nothing reads it, so the next
    pass writes over it. One within the cap whose read failed may read another time, and is left."""
    old = b'Q2DUR1\0\0' + bytes(DUR_SONGS * len(record(A, 1)) + over)
    files = Files(fw, {LENGTHS: old})
    if not over:
        fw.mock('fw_fread', lambda *_: 0)  # a read error
    probe = Probe(fw, {b'/m/a': 225})
    assert start(fw, ui, [song(b'/m/a')])
    finish(fw, probe)
    assert seconds(fw, song(b'/m/a')) == 225 and files.files[LENGTHS] == (old if kept else lengths((b'/m/a', 225)))


@pytest.mark.parametrize('kept', [b'Q', lengths((b'/m/a', 100))], ids=['a byte', 'a whole cache'])
def test_a_cache_that_failed_to_read_is_kept_and_its_pass_s_lengths_stay(fw, ui, song, kept):
    """A read error, then a pass: the file is left for a later try (a byte of it too), and the pass's lengths stay
    in memory, not read over by the old file once the card reads again."""
    files = Files(fw, {LENGTHS: kept})
    fread = files.fread
    fw.mock('fw_fread', lambda *_: 0)
    probe = Probe(fw, {b'/m/a': 225})
    assert start(fw, ui, [song(b'/m/a')])
    finish(fw, probe)
    fw.mock('fw_fread', fread)
    assert seconds(fw, song(b'/m/a')) == 225 and files.files[LENGTHS] == kept


def test_no_lookup_reads_the_cache_while_a_pass_runs(fw, ui, song):
    """While a pass runs a lookup reads nothing, though the file now reads (the worker reads n and writable until it
    is joined, so a read waits); the pass's lengths show once it is."""
    files = Files(fw, {LENGTHS: lengths((b'/m/a', 100))})
    fread = files.fread
    fw.mock('fw_fread', lambda *_: 0)
    probe = Probe(fw, {b'/m/a': 225})
    assert start(fw, ui, [song(b'/m/a')])
    fw.mock('fw_fread', fread)
    before = len(fw.calls('fw_fopen'))
    assert seconds(fw, song(b'/m/a')) == -1 and len(fw.calls('fw_fopen')) == before
    finish(fw, probe)
    assert seconds(fw, song(b'/m/a')) == 225


def test_a_thread_that_cannot_start_releases_its_jobs(fw, ui, song):
    Files(fw)
    fw.mock('fw_pthread_create', lambda *_: 11)
    assert not start(fw, ui, [song(b'/m/a')])
    state = fw.var('durations__ds', Ds)
    assert not state.jobs and not state.running and not state.total


class TestNoRoom(faults.NoRoom):
    """An allocation that fails, and what a pass leaves held: the firmware's calloc, realloc, strdup and free through
    faults.py's shim, each test failing the call the firmware makes for it today. A job is "0 when there is no room"
    (duration_job), and start drops every job when one can't be made; the worker writes its table only if it has one,
    and a pass is joined (probe.run, on this thread: the thread is mocked) before its table replaces the cache."""
    def test_no_room_for_a_job_list_starts_no_pass_and_holds_nothing(self, fw, ui, song):
        Files(fw)
        probe = Probe(fw, {b'/m/a': 225})
        held, failed = faults.held(fw), faults.failed(fw)
        faults.arm(fw, realloc=1)
        assert not start(fw, ui, [song(b'/m/a')])
        state = fw.var('durations__ds', Ds)
        assert faults.failed(fw) == failed + 1 and not state.jobs and not state.total and not probe.threads
        assert faults.held(fw) == held
        faults.arm(fw)
        assert start(fw, ui, [song(b'/m/a')])
        finish(fw, probe)
        assert seconds(fw, song(b'/m/a')) == 225

    def test_no_room_to_grow_the_job_list_starts_no_pass(self, fw, ui):
        """5,000 songs, more than any first list holds: its growth fails, and no pass starts over the jobs made."""
        Files(fw)
        probe, keep = Probe(fw, {}), []
        songs = [bare(b'/m/%05d' % i, keep) for i in range(5000)]
        held, failed = faults.held(fw), faults.failed(fw)
        faults.arm(fw, realloc=2)
        assert not start(fw, ui, songs)
        state = fw.var('durations__ds', Ds)
        assert faults.failed(fw) == failed + 1 and not state.jobs and not state.total and not probe.threads
        assert faults.held(fw) == held
        faults.arm(fw)
        assert start(fw, ui, songs) and len(probe.threads) == 1

    def test_a_path_that_cannot_be_kept_drops_every_job(self, fw, ui, song):
        Files(fw)
        probe = Probe(fw, {b'/m/a': 225, b'/m/b': 100})
        held, failed = faults.held(fw), faults.failed(fw)
        faults.arm(fw, strdup_of=b'/m/b')
        assert not start(fw, ui, [song(b'/m/a'), song(b'/m/b')])
        state = fw.var('durations__ds', Ds)
        assert faults.failed(fw) == failed + 1 and not state.jobs and not state.total and not probe.threads
        assert faults.held(fw) == held  # /m/a's job, path and list let go too
        faults.arm(fw)
        assert start(fw, ui, [song(b'/m/a'), song(b'/m/b')])
        finish(fw, probe)
        assert [seconds(fw, song(p)) for p in (b'/m/a', b'/m/b')] == [225, 100]

    def test_a_library_the_cache_covers_copies_no_path(self, fw, ui, song):
        """Every song has a length: nothing is measured, "and no path is copied" (duration_all_known). A copy of the
        first song's path would fail here, and nothing fails."""
        Files(fw, {LENGTHS: lengths((b'/m/a', 225), (b'/m/b', 100))})
        probe = Probe(fw, {})
        failed = faults.failed(fw)
        faults.arm(fw, strdup_of=b'/m/a')
        assert not start(fw, ui, [song(b'/m/a'), song(b'/m/b')]) and not probe.threads
        assert faults.failed(fw) == failed

    def test_a_pass_needs_table_space_only_for_distinct_files(self, fw, ui, song):
        files = Files(fw)
        a, b = sorted([b'/m/a', b'/m/b'], key=path_key)  # the duplicate precedes a file to keep
        probe = Probe(fw, {a: 900, b: 300})
        assert start(fw, ui, [song(a), song(a, cue=500), song(b)])
        expected = lengths((a, 900), (b, 300))
        faults.arm(fw, calloc_from=len(expected) + 1)
        finish(fw, probe)
        assert files.files[LENGTHS] == expected

    def test_no_room_for_a_pass_s_table_keeps_the_cache_it_had(self, fw, ui, song):
        files = Files(fw, {LENGTHS: lengths((b'/m/a', 100))})
        probe = Probe(fw, {b'/m/b': 300})
        assert seconds(fw, song(b'/m/a')) == 100
        assert start(fw, ui, [song(b'/m/a'), song(b'/m/b')])
        failed = faults.failed(fw)
        faults.arm(fw, calloc_from=1)
        probe.run()
        faults.arm(fw)
        assert faults.failed(fw) == failed + 1 and busy(fw) == 0  # the table, the one block the worker asks for
        assert seconds(fw, song(b'/m/a')) == 100 and seconds(fw, song(b'/m/b')) == -1
        assert files.files[LENGTHS] == lengths((b'/m/a', 100))
        assert start(fw, ui, [song(b'/m/a'), song(b'/m/b')])  # retry without another library scan
        finish(fw, probe)
        assert seconds(fw, song(b'/m/b')) == 300

    def test_a_pass_leaves_the_firmware_holding_its_table_alone(self, fw, ui, song):
        Files(fw, {LENGTHS: lengths((b'/m/a', 100))})
        probe = Probe(fw, {b'/m/b': 300, b'/m/c': 400})
        held = faults.held(fw)
        assert seconds(fw, song(b'/m/a')) == 100 and faults.held(fw) == held + 1  # the cache read: its table, one block
        assert start(fw, ui, [song(b'/m/a'), song(b'/m/b'), song(b'/m/c')])
        finish(fw, probe)
        assert seconds(fw, song(b'/m/c')) == 400 and faults.held(fw) == held + 1  # the new table in the old one's place


def test_a_missing_cache_is_looked_for_once(fw, song):
    Files(fw)
    assert seconds(fw, song(b'/m/a')) == -1
    looked = len(fw.calls('fw_fopen'))
    assert seconds(fw, song(b'/m/a')) == -1 and seconds(fw, song(b'/m/b')) == -1 and len(fw.calls('fw_fopen')) == looked


def test_a_one_second_file_measures_one(fw, ui, song):
    Files(fw)
    Config(fw)
    probe = Probe(fw, {b'/m/a': 1})
    assert start(fw, ui, [song(b'/m/a')])
    finish(fw, probe)
    assert seconds(fw, song(b'/m/a')) == 1 and probe.opened == [b'/m/a']
    assert len(fw.calls('taglib_file_free')) == 1  # TagLib's file, freed once


def test_a_cancel_with_nothing_running_does_not_stop_the_next_pass(fw, ui, song):
    Files(fw)
    Config(fw)
    probe = Probe(fw, {b'/m/a': 225})
    fw.fn('durations_cancel', None)()
    assert start(fw, ui, [song(b'/m/a')])
    finish(fw, probe)
    assert seconds(fw, song(b'/m/a')) == 225


# Update Library's pass: Scan Song Durations on.
class Update:
    """A songtable of paths in a real SQLite file over the given cache, the switch as given, the screen lit and
    the windows that exist (the update's dialog, USB mode's page) settable; scanned() is a library scan's end on
    its thread, toasts the texts toast() showed."""
    def __init__(self, fw, tmp_path, paths, switch=b'1', cache=None):
        self.fw, self.now, self.usb, self.windows, self.toasts = fw, 5000, 0, set(), []
        self.files = Files(fw, {LENGTHS: cache} if cache else None)
        self.db = sqlite3.connect(tmp_path/'database.db')
        self.db.execute('create table songtable(id integer primary key, fileurl text)')
        self.db.executemany('insert into songtable(fileurl) values (?)', [(p.decode(),) for p in paths])
        self.db.commit()
        _, self.sqls = real_sqlite(fw, tmp_path/'database.db')
        self.probe = Probe(fw, dict.fromkeys(paths, 225))
        Config(fw, SCANDURATIONS=switch)
        fw.fn('pod_settings', None)()
        fw.mock('time_now_ms', lambda *_: self.now)
        fw.mock('navigator_window_is_exist', lambda name, *_: C.string_at(name).decode() in self.windows)
        fw.mock('navigator_to_with_context', lambda name, ctx, *_: self.toasts.append(C.string_at(ctx + 8).decode()) or 0)
        fw.var('g_backlight_status', C.c_ubyte).value = 1
        self.state = fw.var('durations__ds', Ds)

    def scanned(self):
        self.fw.fn('durations_scanned', None)()

    def poll(self, n=1):
        for _ in range(n):
            self.now += 1000
            self.fw.fn('durations_poll', None)()

    def reads(self):
        return [s for s in self.sqls if s.startswith(b'select fileurl')]

    def measure(self):
        """The update's pass to its join: its paths read inside the dialog, the worker once it is gone."""
        self.scanned()
        self.poll(2)
        self.probe.run()
        self.poll()


def test_neither_boot_nor_the_switch_alone_measures(fw, tmp_path, st):
    up = Update(fw, tmp_path, [b'/m/a'], switch=b'0')
    up.poll(3)
    st('scan_durations').value = 1  # turned on
    up.poll(3)
    assert not up.probe.threads and not up.sqls and not fw.calls('sqlite3_open')


def test_with_the_switch_off_an_update_measures_nothing(fw, tmp_path):
    up = Update(fw, tmp_path, [b'/m/a'], switch=b'0')
    up.scanned()
    up.poll(3)
    assert not up.probe.threads and not up.sqls


@pytest.mark.parametrize('stop', (0, 1, 2))  # Back; /mnt/data full
def test_update_local_music_and_a_folder_scan_ask_for_a_pass_unless_stopped(fw, stop):
    Config(fw, SCANDURATIONS=b'1')
    Files(fw, {'/proc/mounts': b'/dev/mmcblk0p1 /mnt/mmc vfat rw 0 0\n'})
    fw.fn('pod_settings', None)()
    fw.mock('toolsGetUserStop', lambda *_: stop)
    state = fw.var('durations__ds', Ds)
    for scan in ('coverflow_scan_all', 'coverflow_scan_folder'):
        state.due = 0
        fw.fn(scan, C.c_int, C.c_void_p, C.c_void_p)(None, None)
        assert state.due == (not stop), scan
    fw.fn('coverflow_delete_song', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert state.due == (not stop)  # a song deleted asks nothing


def test_an_update_reads_paths_in_one_go_then_measures_once_its_dialog_is_gone(fw, tmp_path, song):
    paths = [b'/m/%04d.flac' % i for i in range(300)]
    up = Update(fw, tmp_path, paths, cache=lengths((paths[0], 100), stamp=(1, 2, 3)))  # changed since
    up.windows.add('updatemusic_dialog')
    up.scanned()
    up.poll()
    assert len(up.reads()) == 1 and b'audiobooks' in up.reads()[0] and up.state.total == len(paths)
    assert not fw.calls('getAllMusic')  # no whole-library record copy
    up.poll(3)
    assert not up.probe.threads and not up.toasts  # the dialog's still up
    up.windows.clear()
    up.poll()
    assert len(up.probe.threads) == 1 and up.toasts == ['Measuring song lengths…'] and len(up.reads()) == 1
    up.probe.run()
    assert seconds(fw, song(paths[0])) == 100  # published at the join
    up.poll()
    assert seconds(fw, song(paths[0])) == 225 and seconds(fw, song(paths[-1])) == 225
    up.poll(3)
    assert len(up.probe.threads) == 1 and len(up.toasts) == 1  # one pass, one message an update


def test_the_toast_s_own_poll_finds_the_pass_running(fw, tmp_path):
    up = Update(fw, tmp_path, [b'/m/a'])
    def toast(name, ctx, *_):
        up.toasts.append(C.string_at(ctx + 8).decode())
        fw.fn('durations_poll', None)()  # msginfo_dialog's loop, the worker not yet run
        return 0
    fw.mock('navigator_to_with_context', toast)
    up.scanned(), up.poll(2)
    up.probe.run(), up.poll()
    assert len(up.toasts) == 1 and len(up.probe.threads) == 1 and len(fw.calls('fw_pthread_join')) == 1
    assert up.state.total == 0


def test_a_scan_while_the_dialog_waits_is_measured_after_the_first_pass(fw, tmp_path):
    up = Update(fw, tmp_path, [b'/m/a'])
    up.windows.add('updatemusic_dialog')
    up.scanned(), up.poll()  # the read
    fw.var('library_gen', C.c_uint).value += 2  # a card app's scan, opened as the dialog closes
    up.scanned()
    up.windows.clear()
    up.poll()
    up.probe.run()
    up.poll(3)
    assert len(up.reads()) == 2 and len(up.probe.threads) == 2


def test_an_update_with_nothing_new_is_silent(fw, tmp_path):
    up = Update(fw, tmp_path, [b'/m/a', b'/m/b'], cache=lengths((b'/m/a', 225), (b'/m/b', 0)))
    up.scanned(), up.poll(2)
    assert len(up.probe.threads) == 1 and not up.toasts


@pytest.mark.parametrize('why', ['dark', 'toast', 'touch', 'shut down?'])
def test_the_message_is_dropped_not_deferred(fw, tmp_path, st, why):
    up = Update(fw, tmp_path, [b'/m/a'])
    if why == 'dark':
        fw.var('g_backlight_status', C.c_ubyte).value = 0
    elif why == 'toast':
        st('toasts').value = 1  # a card app's "Playlists updated", after the same dialog
    elif why == 'touch':
        fw.mock('window_manager_get_pointer_pressed', lambda *_: 1)
    else:  # a held power key's prompt, on top: usable() lets its wheel through
        fw.var('g_poweroff_state', C.c_ubyte).value = 1
        name = C.create_string_buffer(b'confirminfo_dialog')
        fw.mock('window_manager_get_top_window', lambda *_: 0x9000)
        fw.mock('widget_get_prop_str', lambda *_: C.addressof(name))
    up.scanned(), up.poll(2)
    assert len(up.probe.threads) == 1 and not up.toasts
    fw.var('g_backlight_status', C.c_ubyte).value, fw.var('g_poweroff_state', C.c_ubyte).value = 1, 0
    st('toasts').value = 0
    fw.mock('window_manager_get_pointer_pressed', lambda *_: 0)
    up.poll(3)
    assert not up.toasts


def test_no_message_when_the_pass_cannot_start(fw, tmp_path):
    up = Update(fw, tmp_path, [b'/m/a'])
    fw.mock('fw_pthread_create', lambda *_: 11)
    up.scanned(), up.poll(2)
    assert not up.toasts and not up.state.total


@pytest.mark.parametrize('window', ['updatemusic_dialog', 'usbmode_page'])
def test_the_pass_waits_for_the_dialog_and_usb_mode(fw, tmp_path, window):
    up = Update(fw, tmp_path, [b'/m/a'])
    up.windows.add(window)
    up.scanned(), up.poll(3)
    assert not up.probe.threads and up.state.total == 1 and not up.state.cancel
    up.windows.clear()
    up.poll()
    assert len(up.probe.threads) == 1


def test_a_library_over_the_cap_gets_no_pass(fw, tmp_path):
    up = Update(fw, tmp_path, [b'/m/%06d' % i for i in range(DUR_SONGS + 1)])
    up.scanned(), up.poll(3)
    assert not up.probe.threads and not up.state.jobs and not up.state.total and not up.toasts


def test_long_songs_starts_no_pass_over_the_cap_and_grows_only_to_the_cap(fw, ui, song):
    Files(fw)
    probe = Probe(fw, {})
    a, b = song(b'/m/a'), song(b'/m/b')
    assert not start(fw, ui, [a] * (DUR_SONGS + 1))  # even one file counts every track
    state = fw.var('durations__ds', Ds)
    assert not state.jobs and not state.total
    fw.fn('durations_poll', None)()
    assert not probe.threads
    assert start(fw, ui, [a, b] * (DUR_SONGS // 2))
    assert state.njobs == state.total == state.cap == DUR_SONGS
    fw.fn('durations_cancel', None)()
    finish(fw, probe)


def test_a_failed_read_drops_its_jobs(fw, tmp_path):
    up = Update(fw, tmp_path, [b'/m/a'])
    up.db.execute('drop table songtable')
    up.db.commit()
    up.scanned(), up.poll(3)
    assert not up.probe.threads and not up.state.jobs and not up.state.total


def test_a_running_pass_holds_standby_off(fw, tmp_path):
    up = Update(fw, tmp_path, [b'/m/a'])
    up.scanned(), up.poll()
    assert not fw.calls('reset_poweroptions_timer')
    up.poll(2)
    assert fw.calls('reset_poweroptions_timer')[-1][1][:3] == (1, 1, 0)
    up.probe.run()
    held = len(fw.calls('reset_poweroptions_timer'))
    up.poll(2)
    assert len(fw.calls('reset_poweroptions_timer')) == held


def test_the_power_poll_runs_the_durations_poll(fw, tmp_path):
    up = Update(fw, tmp_path, [b'/m/a'])
    up.scanned()
    fw.fn('power_poll', None)()
    assert up.state.total == 1


@pytest.mark.parametrize('running', [0, 1])
def test_the_switch_turned_off_cancels_a_pass_or_its_waiting_jobs(fw, tmp_path, running):
    up = Update(fw, tmp_path, [b'/m/a', b'/m/b'])
    up.windows.add('updatemusic_dialog')
    up.scanned(), up.poll()
    if running:
        up.windows.clear()
        up.poll()
    fw.fn('durations_cancel', None)()  # pod_click's, on turning it off (test_nav_painters.py)
    assert up.state.cancel and not up.state.due
    if running:
        up.probe.run()
        up.poll()
        assert up.probe.opened == [] and not up.state.running
    assert not up.state.jobs and not up.state.total
    up.windows.clear()
    up.poll(3)
    assert len(up.probe.threads) == running


def test_the_switch_off_leaves_long_songs_pass_running(fw, tmp_path, ui, song):
    up = Update(fw, tmp_path, [b'/m/a'], switch=b'0')
    assert start(fw, ui, [song(b'/m/a')])
    up.poll(2)
    assert up.state.running and not up.state.cancel and not up.reads()
    up.probe.run(), up.poll()
    assert seconds(fw, song(b'/m/a')) == 225


def test_long_songs_takes_an_update_s_waiting_jobs(fw, tmp_path, ui, song):
    up = Update(fw, tmp_path, [b'/m/a', b'/m/b'])
    up.windows.add('updatemusic_dialog')
    up.scanned(), up.poll()
    assert start(fw, ui, [song(b'/m/x')]) and up.state.total == 1 and len(up.probe.threads) == 1


def test_never_by_itself_after_a_library_change_or_usb_storage(fw, tmp_path):
    up = Update(fw, tmp_path, [b'/m/a'])
    fw.var('library_gen', C.c_uint).value += 1  # a song deleted, Refresh
    fw.fn('ringnav_usbmode', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p)(None, None, None, None)
    up.poll(3)
    assert not up.probe.threads and not up.reads()


def test_the_poll_skips_a_pass_long_songs_completed_meanwhile(fw, tmp_path, ui, song):
    up = Update(fw, tmp_path, [b'/m/a'])
    up.scanned()
    assert start(fw, ui, [song(b'/m/a')])
    up.probe.run(), busy(fw)
    up.poll(3)
    assert len(up.probe.threads) == 1 and not up.reads()


def test_one_changed_file_ahead_of_unchanged_ones_is_saved(fw, tmp_path, song):
    """The worker goes by key: the changed file is its first, so the last one measured changed nothing."""
    first, last = sorted([b'/m/a', b'/m/b'], key=path_key)
    up = Update(fw, tmp_path, [first, last], cache=lengths((first, 225), (last, 225)))
    up.probe.seconds[first], up.probe.stamps[first] = 320, (1001, 2000, 0)
    up.measure()
    assert up.files.files[LENGTHS] == b'Q2DUR2\0\0' + record(path_key(first), 320, (1001, 2000, 0)) + record(path_key(last), 225)


def test_long_songs_walks_nothing_after_an_update_s_whole_pass(fw, tmp_path, ui, song):
    up = Update(fw, tmp_path, [b'/m/a', b'/m/gone'])
    up.probe.stamps[b'/m/gone'] = None  # no such file: it stays without a length
    up.measure()
    assert seconds(fw, song(b'/m/a')) == 225 and len(up.probe.threads) == 1
    assert start(fw, ui, [song(b'/m/a'), song(b'/m/gone')]) == 0 and len(up.probe.threads) == 1


@pytest.fixture
def scanning():
    """Stock's library scan running, while the test says."""
    claim(O['SCAN_THREAD'])
    saved = C.string_at(O['SCAN_DONE'], 8)
    def set_(on):
        C.c_int.from_address(O['SCAN_THREAD']).value, C.c_int.from_address(O['SCAN_DONE']).value = on, 0
    yield set_
    C.memmove(O['SCAN_DONE'], saved, 8)


def test_an_update_s_read_waits_for_the_scan_s_end(fw, tmp_path, scanning):
    up = Update(fw, tmp_path, [b'/m/a'])
    scanning(1)
    up.scanned(), up.poll(2)
    assert not up.reads()
    scanning(0)
    up.poll(3)
    assert len(up.probe.threads) == 1


@pytest.mark.parametrize('away', ['usb', 'scan'])
def test_usb_storage_or_a_scan_cancels_a_running_pass(fw, tmp_path, scanning, song, away):
    up = Update(fw, tmp_path, [b'/m/a'])
    up.scanned(), up.poll(2)
    assert up.state.running
    if away == 'usb':
        up.windows.add('usbmode_page')
    else:
        scanning(1)
    up.poll()
    assert up.state.running and up.state.cancel
    up.probe.run()
    up.poll()
    assert not up.state.running
    if away == 'usb':
        assert seconds(fw, song(b'/m/a')) == -1  # stopped before it measured anything
        up.windows.clear()
        up.poll(3)
        assert len(up.probe.threads) == 1  # nothing starts again without a scan request


@pytest.mark.parametrize('away', ['usb', 'scan'])
def test_long_songs_starts_no_pass_under_usb_storage_or_a_scan_and_measures_once_it_is_over(fw, ui, song, scanning, away):
    Files(fw)
    probe = Probe(fw, {b'/m/a': 225})
    windows = {'usbmode_page'} if away == 'usb' else set()
    fw.mock('navigator_window_is_exist', lambda name, *_: C.string_at(name).decode() in windows)
    scanning(away == 'scan')
    assert not start(fw, ui, [song(b'/m/a')]) and not probe.threads
    windows.clear(), scanning(0)
    assert start(fw, ui, [song(b'/m/a')])
    finish(fw, probe)
    assert seconds(fw, song(b'/m/a')) == 225


def test_a_scan_ending_while_an_older_pass_is_cancelled_keeps_its_due(fw, tmp_path, scanning):
    up = Update(fw, tmp_path, [b'/m/a'])
    up.scanned(), up.poll(2)
    scanning(1)
    up.scanned()  # the new scan's hook end, before its SCAN_DONE store
    up.poll()
    assert up.state.cancel and up.state.due
    up.probe.run()
    scanning(0)
    up.poll(3)
    assert len(up.probe.threads) == 2


def test_usb_storage_stops_the_duration_worker_before_stock_hands_over_the_card(fw):
    """A pass may hold a card file open in TagLib: USB Storage joins the worker before stock's page, however
    long the current file takes."""
    state = fw.var('durations__ds', Ds)
    state.running, state.thread = 1, 0x78
    order: list = []
    sleeps = [0]
    def sleep(*_):
        sleeps[0] += 1
        state.exited = sleeps[0] >= 600  # the current file returns, past the clean end's 5 s
    fw.mock('fw_usleep', sleep)
    fw.mock('fw_pthread_join', lambda t, *_: order.append(('join', t, state.cancel)) and 0)
    fw.mock('stock_usbmode_trampoline', lambda *_: order.append(('stock', state.running)) or 3)
    assert fw.fn('ringnav_usbmode', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p)(None, None, None, None) == 3
    assert ('join', 0x78, 1) in order and order[-1] == ('stock', 0) and sleeps[0] == 600


def test_a_clean_end_waits_about_five_seconds_for_a_wedged_file(fw):
    state = fw.var('durations__ds', Ds)
    state.running, state.thread = 1, 0x78
    fw.fn('ringnav_clean_end', None)()
    assert len(fw.calls('fw_usleep')) == 500 and not fw.calls('fw_pthread_join') and state.running
    assert sum(a[0] for _, a in fw.calls('fw_usleep')) == 5_000_000  # 500 waits of 10 ms


# Minimal's and Modern's text track list: one row height a list, as stock's layouter forces item_height on each row.
# Scan Song Durations off: none, though Long Songs measured them.
@pytest.mark.parametrize('end,switch,want', [(200, 1, [('One', '03:20'), ('Two', '')]), (0, 1, [('One', None), ('Two', None)]),
                                             (200, 0, [('One', None), ('Two', None)])])
def test_a_track_list_with_any_length_gives_every_row_the_detail_height(fw, ui, song, stock_clock, st, end, switch, want):
    from test_coverflow import Cf
    Files(fw)
    st('scan_durations').value, st('pod_read').value = switch, 1
    tracks = [song(b'/m/a.flac', b'One', track=1, end=end), song(b'/m/a.flac', b'Two', track=2, cue=end)]
    directory = fw.var('fw_ctx_tools_pdeq_directory', C.c_uint)
    fw.mock('getMusicByAlbum', lambda *_: ui.deques[directory.value].extend(tracks) or 2)
    page = ui.new('window_create', 0, 0, 0, 0, 0)
    c = fw.var('cf', Cf)
    c.page, c.body, c.scoped, c.album = page, page, 2, 0  # Rated albums: no last-album note to write
    c.albums = ui.deques.new([song(id_=-1)])  # Unknown Album: every track getMusicByAlbum(NULL) has
    fw.fn('coverflow__to_tracks', C.c_int, C.c_void_p)(None)
    assert ui.rows(page) == want  # the last CUE track's file never measured: an empty detail
    items = ui.kids[ui.view(page)]
    boxes = [struct.unpack_from('<4i', ui.blocks[w]) for w in items]
    h = boxes[0][3]
    assert h == (fw.fn('page_h', C.c_int, C.c_int)(64 if want[0][1] else 48)) and [b[1] for b in boxes] == [0, h]
    assert all(b[3] == h for b in boxes)
    centre = {a[0] for _, a in fw.calls('widget_set_prop_str')
              if C.string_at(a[1]) == b'style:normal:text_align_h' and C.string_at(a[2]) == b'center'}
    details = [ui.kids[w][1] for w in items if len(ui.kids[w]) > 1]
    assert len(details) == (2 if want[0][1] else 0) and all(d in centre for d in details)  # under its centred title


# Minimal and Modern show the song's artist and length, with two short rules either side of the album name.
def album_list(fw, ui, song, tracks, theme, album_artist=None, title=b'Blue', canvas=True):
    from test_coverflow import Cf, themed
    Files(fw)
    themed(fw, theme)
    directory = fw.var('fw_ctx_tools_pdeq_directory', C.c_uint)
    fw.mock('getMusicByAlbum', lambda *_: ui.deques[directory.value].extend(tracks) or len(tracks))
    fw.mock('widget_get_canvas', lambda *_: 0x1000 if canvas else 0)
    held = []  # each title's wide text, as widget_get_text answers it

    def wide(w, *_):
        held.append((C.c_uint * (len(ui.text.get(w, '')) + 1))(*map(ord, ui.text.get(w, ''))))
        return C.addressof(held[-1])
    fw.mock('widget_get_text', wide)
    fw.mock('canvas_measure_text', lambda c, s, n, *_: 10.0 * n)  # a character 10 px
    page = ui.new('window_create', 0, 0, 0, 0, 0)
    c = fw.var('cf', Cf)
    c.page, c.body, c.scoped, c.album = page, page, 2, 0
    album = song(album=title, id_=-1)
    keep = C.create_string_buffer(album_artist or b'')
    if album_artist is not None:
        C.c_uint64.from_address(album + O['REC_ALBUM_ARTIST']).value = C.addressof(keep)
    c.albums = ui.deques.new([album])
    fw.fn('coverflow__to_tracks', C.c_int, C.c_void_p)(None)
    items = ui.kids[ui.view(page)]
    heights = {struct.unpack_from('<4i', ui.blocks[w])[3] for w in items}
    return page, ui.rows(page), heights, c


def rules(fw, ui, page):
    """The title rules shown, as (x, y, w, h) from their last move, and each one's colour."""
    named = {ui.name.get(k): k for k in ui.kids[page] if ui.name.get(k, '').startswith('title_rule')}
    moves = {}
    for _, a in fw.calls('widget_move_resize'):
        if a[0] in named.values():
            moves[a[0]] = tuple(C.c_int(v).value for v in a[1:5])
    return [(moves[w], ui.props[(w, 'style:normal:bg_color')]) for n, w in sorted(named.items()) if w not in ui.hidden]


@pytest.mark.parametrize('theme', [0, 2])  # Minimal, Modern
def test_a_centred_album_list_shows_each_song_s_artist_and_length(fw, ui, song, stock_clock, st, style, theme):
    st('scan_durations').value, st('pod_read').value = 1, 1
    C.c_short.from_address(C.addressof(fw.var('cfs', C.c_char)) + style['name_px']).value = 26
    tracks = [song(b'/m/a.flac', b'One', b'Band', track=1, end=200), song(b'/m/b.flac', b'Two', b'Band', track=2),
              song(b'/m/c.flac', b'Three', track=3, end=200)]
    page, rows, heights, c = album_list(fw, ui, song, tracks, theme)
    assert rows == [('One', 'Band · 03:20'), ('Two', 'Band'), ('Three', '03:20')]
    assert heights == {fw.fn('page_h', C.c_int, C.c_int)(64)}
    x = fw.fn('page_x', C.c_int)()
    box = 375 - 2 * x
    side = (box - 40) // 2 - 12  # 'Blue', 40 px, centred; each rule 12 px from it
    assert rules(fw, ui, page) == [((x + side - 75, 24, 75, 1), -1), ((x + box - side, 24, 75, 1), -1)]
    pair = [k for k in ui.kids[page] if ui.name.get(k, '').startswith('title_rule')]
    assert len(pair) == 2  # one pair, made once
    assert fw.calls('canvas_set_font')[-1][1][1:3] == (0, 26)  # the default face at cfs.name_px
    # a row's file gone: the title says so, and the rules move out to its width
    fw.mock('fw_access', lambda *_: -1)
    ui.handler(ui.kids[ui.view(page)][0], O['EVT_CLICK'])()
    assert ui.text[c.title] == 'Storage unavailable'
    side = (box - 190) // 2 - 12  # under 75: the rule runs from the box's edge
    assert rules(fw, ui, page) == [((x, 24, side, 1), -1), ((x + box - side, 24, side, 1), -1)]
    # a wider translation, 380 px over the box: it scrolls, and the same two rules hide
    fw.mock('canvas_measure_text', lambda c, s, n, *_: 20.0 * n)
    ui.handler(ui.kids[ui.view(page)][0], O['EVT_CLICK'])()
    assert rules(fw, ui, page) == [] and all(w in ui.hidden for w in pair)
    assert [k for k in ui.kids[page] if ui.name.get(k, '').startswith('title_rule')] == pair


@pytest.mark.parametrize('theme', [0, 2])
def test_a_centred_album_list_with_no_artist_or_length_keeps_single_rows(fw, ui, song, stock_clock, st, theme):
    st('scan_durations').value, st('pod_read').value = 0, 1
    page, rows, heights, _ = album_list(fw, ui, song, [song(b'/m/a.flac', b'One', end=200)], theme)
    assert rows == [('One', None)] and heights == {fw.fn('page_h', C.c_int, C.c_int)(48)}


def test_a_song_with_no_artist_shows_its_length_alone(fw, ui, song, stock_clock, st):
    st('scan_durations').value, st('pod_read').value = 1, 1
    one = song(b'/m/a.flac', b'One', end=200)
    C.c_uint64.from_address(one + O['REC_ARTIST']).value = 0  # NULL, not ''
    _, rows, heights, _ = album_list(fw, ui, song, [one], 2)
    assert rows == [('One', '03:20')] and heights == {fw.fn('page_h', C.c_int, C.c_int)(64)}


# Without lengths the rows stay one line, as many songs on a screen as before: no artist, the rules still drawn.
@pytest.mark.parametrize('theme', [0, 2])
def test_without_lengths_the_rows_stay_one_line_with_no_artist(fw, ui, song, stock_clock, st, theme):
    st('scan_durations').value, st('pod_read').value = 0, 1
    tracks = [song(b'/m/a.flac', b'One', b'Band', end=200), song(b'/m/b.flac', b'Two', b'Band')]
    page, rows, heights, _ = album_list(fw, ui, song, tracks, theme, b'Band')
    assert rows == [('One', None), ('Two', None)] and heights == {fw.fn('page_h', C.c_int, C.c_int)(48)}
    assert len(rules(fw, ui, page)) == 2


@pytest.mark.parametrize('theme', [0, 2])
@pytest.mark.parametrize('artist_type', [0, 1])
@pytest.mark.parametrize('album_artist', [None, b'', b'Various Artists'])
def test_a_compilation_prefers_each_song_s_artist(fw, ui, song, stock_clock, st, theme, artist_type, album_artist):
    st('scan_durations').value, st('pod_read').value = 1, 1
    fw.var('fw_ctx_artist_type', C.c_int).value = artist_type
    tracks = [song(b'/m/a.flac', b'One', b'X', track=1, end=200), song(b'/m/b.flac', b'Two', b'Y', track=2, end=200),
              song(b'/m/c.flac', b'Three', b'', track=3, end=200), song(b'/m/d.flac', b'Four', track=4, end=200)]
    C.c_uint64.from_address(tracks[3] + O['REC_ARTIST']).value = 0
    _, rows, heights, _ = album_list(fw, ui, song, tracks, theme, album_artist)
    fallback = 'Various Artists · 03:20' if album_artist else '03:20'
    assert rows == [('One', 'X · 03:20'), ('Two', 'Y · 03:20'), ('Three', fallback), ('Four', fallback)]
    assert heights == {fw.fn('page_h', C.c_int, C.c_int)(64)}


@pytest.mark.parametrize('title,canvas', [(b'A' * 34, True), (b'Blue', False)])  # scrolls, or no canvas: no rules
def test_no_title_rules_for_a_name_that_scrolls_or_no_canvas(fw, ui, song, stock_clock, st, title, canvas):
    st('scan_durations').value, st('pod_read').value = 0, 1
    page, *_ = album_list(fw, ui, song, [song(b'/m/a.flac', b'One', b'X')], 2, title=title, canvas=canvas)
    assert not rules(fw, ui, page)


@pytest.mark.parametrize('theme', [1, 3])  # Classic, Classic Modern
@pytest.mark.parametrize('switch,want,h', [(1, [('One', '03:20'), ('Two', '')], 64), (0, [('One', None), ('Two', None)], 48)])
def test_classic_s_album_list_shows_no_artist_and_no_rules(fw, ui, song, stock_clock, st, theme, switch, want, h):
    st('scan_durations').value, st('pod_read').value = switch, 1
    tracks = [song(b'/m/a.flac', b'One', b'Band', track=1, end=200), song(b'/m/b.flac', b'Two', b'Band', track=2)]
    page, rows, heights, _ = album_list(fw, ui, song, tracks, theme, b'Band')
    assert rows == want and heights == {fw.fn('page_h', C.c_int, C.c_int)(h)}
    assert not fw.calls('widget_get_canvas') and not rules(fw, ui, page)


def test_the_worker_frees_each_path_once_compared(fw, ui, song):
    Files(fw, {})
    probe = Probe(fw, {b'/m/%d' % i: 60 + i for i in range(3)})
    assert start(fw, ui, [song(b'/m/%d' % i) for i in range(3)]) == 1
    ds = fw.var('durations__ds', Ds)
    held = []

    def stat(dirfd, path, *rest, inner=probe.stat):
        held.append(sum(bool(ds.jobs[i].path) for i in range(ds.njobs)))
        return inner(dirfd, path, *rest)
    fw.mock('ringnav_statx', stat)
    finish(fw, probe)
    assert held == [3, 3, 3, 3, 2, 2]  # two stats a file: the last compared path is kept, those before it are gone
