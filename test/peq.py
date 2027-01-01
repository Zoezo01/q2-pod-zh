#!/usr/bin/env python3
"""Run the actual C parser/storage and PCM DSP checks."""
import array
import cmath
import ctypes as C
import math
import pathlib
import random
import re
import subprocess
import tempfile
import sys; sys.path.insert(0, sys.path[0] + '/../tools')  # tools/ first
from build import FUNCTIONS, ROOT
from peq import LIBC
sys.path.insert(0, str(ROOT/'test/fw'))  # the EQ structs, one copy: test/fw/test_peq.py's
from test_peq import Band, Dsp as DSP, Engine, EqState as State, EQ_OFF, EQ_3, EQ_PEQ, Error, Preset, V2  # noqa: E402

PROTOTYPES = {**FUNCTIONS, **LIBC}  # the stock calls the host shims stand in for
HERE = pathlib.Path(__file__).resolve().parent  # the C programs below are test/host_c/*.inc

def compile_host(tmp, name, *sources):
    path = tmp/name
    subprocess.run(['cc', '-DPEQ_HOST', f'-DPEQ_ROOT="{tmp}/root"', '-O2', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                    '-Wno-unused-result', '-shared', '-fPIC', *map(str, sources), '-lm', '-o', str(path)], check=True)  # glibc's fortified system()
    return C.CDLL(str(path))

def library(tmp):
    lib = compile_host(tmp, 'peq.so', ROOT/'patch/peq.c')
    signatures = {
        'peq_default': [C.POINTER(Preset)], 'peq_valid': [C.POINTER(Preset)],
        'peq_number': [C.c_char_p, C.POINTER(C.c_double)],
        'peq_parse': [C.c_char_p, C.c_uint, C.POINTER(Preset), C.POINTER(Error)],
        'peq_import_file': [C.c_char_p, C.POINTER(Preset), C.POINTER(Error)],
        'peq_save': [C.c_char_p, C.POINTER(Preset), C.c_int],
        'peq_load': [C.c_char_p, C.POINTER(Preset)],
        'peq_compile': [C.POINTER(Preset), C.c_int, C.POINTER(Engine)],
        'peq_reset': [C.POINTER(DSP), C.c_int, C.c_int, C.POINTER(Preset)],
        'peq_update': [C.POINTER(DSP), C.POINTER(Preset)],
        'peq_process': [C.POINTER(DSP), C.POINTER(C.c_float), C.c_uint],
        'eq3_bands': [C.POINTER(Preset), C.POINTER(C.c_double * 3)],
        'eq_load': [C.POINTER(State)], 'eq_save': [C.POINTER(State)],
        'eq_effective': [C.POINTER(State), C.POINTER(Preset)], 'peq_load_active': [C.POINTER(Preset)],
        'peq_auto': [C.POINTER(Preset), C.c_int],
    }
    for name, args in signatures.items(): getattr(lib, name).argtypes = args
    lib.peq_auto.restype = C.c_double
    return lib

def parse(lib, text):
    data = text.encode() if isinstance(text, str) else text
    p, error = Preset(), Error()
    assert lib.peq_parse(data, len(data), C.byref(p), C.byref(error)), (error.line, error.reason, data)
    return p

def parser_check(lib, tmp):
    value = C.c_double()
    for text in (b" 0x1p0", b"\t+0x1p0", b" 1", b"1 "):
        assert not lib.peq_number(text, C.byref(value)), text
    for text, want in ((b"1e3", 1000), (b"-1,5", -1.5), (b"+.7", .7)):
        assert lib.peq_number(text, C.byref(value)) and value.value == want, text
    source = '\ufeff # comment\r\nPreamp : -3 dB # inline\r\nPreamp:\t-2 dB\n'
    aliases = ['PK', 'PEQ', 'LS', 'LSC', 'HS', 'HSC']
    for i, alias in enumerate(aliases):
        source += f'Filter {99-i}: {"ON" if i%2 else "OFF"}\t{alias} Fc {100+i*100} Hz Gain -6 dB'
        source += ' Q 1.3\n' if i < 2 else '\n'
    p = parse(lib, source)
    assert p.count == 6 and p.preamp == -5 and p.bypass == 0
    assert [b.type for b in p.bands[:6]] == [0, 0, 1, 1, 2, 2]
    assert [b.enabled for b in p.bands[:6]] == [0, 1, 0, 1, 0, 1]
    assert [b.frequency for b in p.bands[:6]] == [100, 200, 300, 400, 500, 600]
    a = 10 ** (-6 / 40)  # APO: shelf without Q is slope 0.9 at Fc
    assert abs(p.bands[2].q - 1 / math.sqrt((a + 1/a) * (1/0.9 - 1) + 2)) < 1e-15
    # APO: LS/HS with Q give a corner frequency (S=1 at Q 0.7071 -> shift 10^(gain/80)); LSC/HSC the centre.
    shelves = parse(lib, 'Filter: ON LS Fc 100 Hz Gain 12 dB Q 0.7071067811865476\n'
                         'Filter: ON HS Fc 8000 Hz Gain -12 dB Q 0.7071067811865476\n'
                         'Filter: ON LSC Fc 100 Hz Gain 12 dB Q 0.7\n'
                         'Filter 11: OFF None\nFilter: ON PK Fc 1000,5 Hz Gain -3,5 dB Q 1,41\n')
    assert abs(shelves.bands[0].frequency - 100 * 10**(12/80)) < 1e-9
    assert abs(shelves.bands[1].frequency - 8000 / 10**(12/80)) < 1e-9
    assert shelves.bands[2].frequency == 100 and shelves.count == 4
    assert (shelves.bands[3].frequency, shelves.bands[3].gain, shelves.bands[3].q) == (1000.5, -3.5, 1.41)
    edges = parse(lib, 'Filter: ON LS Fc 19000 Hz Gain 12 dB Q 0.7\nFilter: ON HS Fc 21 Hz Gain -12 dB Q 0.7\n')
    assert (edges.bands[0].frequency, edges.bands[1].frequency) == (20000, 20)
    single = 'Filter: ON PK Fc 1e3 Hz Gain +6.0 dB Q .7\n'
    assert parse(lib, single).preamp == 0
    assert parse(lib, 'Preamp: 24 dB\nPreamp: 24 dB\nPreamp: -48 dB').preamp == 0
    assert parse(lib, single * 30).count == 30
    assert parse(lib, single + 'Filter 2: OFF PK Fc 0 Hz Gain 0.0 dB Q 0.000').count == 1  # blank slot
    assert parse(lib, '').count == 0
    # Import is pure. Saving succeeds only after validation and explicit collision confirmation.
    active, saved = tmp/'active', tmp/'preset'
    for path in (active, saved): assert lib.peq_save(bytes(path), C.byref(p), 0) == 1
    baseline = bytes(p)
    failures = [
        (single * 30 + single.replace('ON', 'OFF'), 31, '30 bands'),
        ('Preamp: 24 dB\nPreamp: 1 dB', 2, 'summed'),
        ('Preamp: -61 dB', 1, 'preamp'),
        ('Preamp: -3', 1, 'expected'),
        ('\nGraphicEQ: 20 0; 20000 0', 2, 'unsupported'),
        ('Include: other.txt', 1, 'unsupported'), ('Channel: C', 1, 'only channels'), ('Channel:', 1, 'expected Channel'),
        ('Channel: L\nPreamp: -13 dB', 2, 'differ'),
        ('Eval: x=1', 1, 'unsupported'), ('garbage', 1, 'unsupported'),
        (single.replace(' Q .7', ''), 1, 'requires Q'),
        (single.replace('PK', 'HP'), 1, 'type'),
        (single.replace('PK', 'LS 6dB'), 1, 'form'),
        (single.replace('Q .7', 'BW Oct 1'), 1, 'form'),
        (single.replace('1e3', '`1000`'), 1, 'number'),
        (single.replace('Filter:', 'Filter x:'), 1, 'label'),
        (single + 'Filter: ON PK Fc 19 Hz Gain 0 dB Q 1', 2, 'range'),
        (b'\0', 1, 'NUL'), (b'#' * 513, 1, 'line'), (b'#' * 16385, 1, 'file'),
    ]
    for old, values in [('1e3', ['nan', 'inf', '-inf', '1e999', '20junk', '0x100', '20001', '-20']),
                        ('+6.0', ['nan', '25', '-25']), ('.7', ['NaN', '0', '-1', '10.1'])]:
        failures += [(single.replace(old, value), 1, 'number' if value in ('nan', 'inf', '-inf', '1e999', '20junk', '0x100', 'NaN') else 'range') for value in values]
    for text, line, reason in failures:
        data = text.encode() if isinstance(text, str) else text
        error = Error()
        assert not lib.peq_parse(data, len(data), C.byref(p), C.byref(error)), data
        assert error.line == line and reason in error.reason.decode(), (data, error.line, error.reason)
        assert bytes(p) == baseline
        assert active.read_bytes() == saved.read_bytes()
    q = parse(lib, single)
    before = saved.read_bytes()
    assert lib.peq_save(bytes(saved), C.byref(q), 0) == 2
    assert saved.read_bytes() == before  # cancel
    assert lib.peq_save(bytes(saved), C.byref(q), 1) == 1  # confirm
    assert active.read_bytes() == before  # never auto-activate
    source_file = tmp/'input.txt'
    source_file.write_text(single)
    assert lib.peq_import_file(bytes(source_file), C.byref(p), C.byref(Error()))
    source_file.unlink()
    assert lib.peq_load(bytes(saved), C.byref(p)) and bytes(p) == bytes(q)
    unchanged = bytes(p)
    for path in (source_file, tmp):
        e = Error()
        assert not lib.peq_import_file(bytes(path), C.byref(p), C.byref(e))
        assert e.line and e.reason and bytes(p) == unchanged
    saved.write_bytes(saved.read_bytes()[:-1])
    assert not lib.peq_load(bytes(saved), C.byref(p)) and bytes(p) == unchanged
    # APO Channel scopes: bands follow it, per-channel preamps become preamp + balance.
    scoped = parse(lib, 'Preamp: -3 dB\nChannel: L\nPreamp: -1.5 dB\n' + single + 'Channel: R\nPreamp: -0.5 dB\n'
                        + single + 'Channel: L R\n' + single + 'Channel: all\n' + single.replace('ON', 'OFF'))
    assert [b.enabled for b in scoped.bands[:4]] == [2, 3, 1, 0]
    assert parse(lib, single * 30 + 'Filter: OFF PK Fc 0 Hz Gain 0 dB Q 0').count == 30  # blank slots do not count
    assert scoped.preamp == -3.5 and scoped.balance == 1  # left 1 dB below right
    # peq_parse keeps a Preamp line as picked (2), a card app's; without one Auto (1). A card import is Auto either way.
    assert scoped.automatic == 2 and parse(lib, single).automatic == 1
    # v1 files (no balance) still load, with the balance centred.
    v1 = tmp/'v1'
    q.automatic = 0  # older files lack it; parse sets 2
    v1.write_bytes(b'Q2PEQ01\0' + bytes(q)[:16 + 10*32])
    assert lib.peq_load(bytes(v1), C.byref(p)) and bytes(p) == bytes(q)  # q's bands 11-30 are the defaults
    v1.write_bytes(b'Q2PEQ02\0' + bytes(q)[:V2])  # no automatic field: unknown (0)
    assert lib.peq_load(bytes(v1), C.byref(p)) and bytes(p) == bytes(q) and p.automatic == 0
    v1.write_bytes(b'Q2PEQ02\0' + bytes(q)[:V2 - 8])
    assert not lib.peq_load(bytes(v1), C.byref(p))
    v1.write_bytes(b'')
    assert not lib.peq_load(bytes(v1), C.byref(p))
    assert not lib.peq_save(bytes(tmp/'missing'/'preset'), C.byref(q), 1)
    print('PEQ parser/storage: syntax, limits, transaction failures, confirmation and persistence passed.')

def response(engine, rate, frequency, ch=0):
    if engine.bypass: return 1
    z = cmath.exp(-2j * math.pi * frequency / rate)
    result = complex(engine.gain[ch])
    for c, only in zip(engine.c, engine.only):
        if not only or only == ch + 1: result *= (c.b0 + c.b1*z + c.b2*z*z)/(1 + c.a1*z + c.a2*z*z)
    return abs(result)

def process(lib, d, values, channels=1):
    audio = (C.c_float * len(values))(*values)
    lib.peq_process(C.byref(d), audio, len(values)//channels)
    return list(audio)

def dsp_check(lib):
    p = parse(lib, 'Preamp: -6 dB\nFilter: ON PK Fc 1000 Hz Gain 6 dB Q 1')
    # The manual and imported representation use exactly the same compiler.
    manual = Preset(); lib.peq_default(C.byref(manual))
    manual.count, manual.bypass, manual.preamp = 1, 0, -6
    manual.bands[0] = Band(1, 0, 1000, 6, 1)
    for rate in (8000, 11025, 16000, 22050, 32000, 44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000):
        a, b = Engine(), Engine()
        assert lib.peq_compile(C.byref(p), rate, C.byref(a))
        assert lib.peq_compile(C.byref(manual), rate, C.byref(b))
        assert bytes(a) == bytes(b)
        assert abs(20 * math.log10(response(a, rate, 1000))) < 1e-7
        d = DSP(); lib.peq_reset(C.byref(d), rate, 1, C.byref(p))
        samples = [0.05*math.sin(2*math.pi*1000*i/rate) for i in range(rate//5)]
        out = process(lib, d, samples)
        gain = math.sqrt(sum(x*x for x in out[rate//10:])/sum(x*x for x in samples[rate//10:]))
        assert abs(20*math.log10(gain)) < .01, (rate, gain)
    # Every band, both shelf endpoints, gain/Q limits and low-rate fallback.
    for index in range(10):
        p = Preset(); lib.peq_default(C.byref(p)); p.bypass = 0
        p.bands[index].enabled = 1; p.bands[index].gain = -6
        e = Engine(); assert lib.peq_compile(C.byref(p), 48000, C.byref(e))
        assert abs(20*math.log10(response(e, 48000, p.bands[index].frequency)) + 6) < 1e-7
    for kind in (1, 2):
        for q in (0.1, 1/math.sqrt(2), 10):
            for gain in (-24, 24):
                p.bands[9] = Band(1, kind, 1000, gain, q)
                e = Engine(); assert lib.peq_compile(C.byref(p), 48000, C.byref(e))
                assert abs(20*math.log10(response(e, 48000, 0 if kind == 1 else 24000))-gain) < 1e-7
                for c in e.c:
                    assert abs(c.a2) < 1 and 1+c.a1+c.a2 > 0 and 1-c.a1+c.a2 > 0
    p.bands[9] = Band(1, 0, 16000, 6, 1)
    e = Engine(); assert lib.peq_compile(C.byref(p), 8000, C.byref(e)) and not e.bypass
    assert (e.c[9].b0, e.c[9].a1) == (1, 0)  # only the unrepresentable band is skipped
    p = parse(lib, '\n'.join(f'Filter: ON PK Fc {100+i*1000} Hz Gain 6 dB Q 1' for i in range(10)))
    p.automatic = 2  # a picked 0 dB preamp, not the file's Auto: the boosts pass full scale unclamped
    d = DSP(); lib.peq_reset(C.byref(d), 48000, 2, C.byref(p))
    boosted = process(lib, d, [1., -1.] * 20000, 2)
    assert all(math.isfinite(x) for x in boosted) and max(boosted) > 1 and min(boosted) < -1
    # Block splitting and stereo independence; no file I/O or allocation in process.
    a, b = DSP(), DSP()
    for d in (a, b): lib.peq_reset(C.byref(d), 48000, 2, C.byref(p))
    signal = [x for i in range(10000) for x in (0.02*math.sin(i*.13), 0.)]
    entire = process(lib, a, signal, 2)
    split = process(lib, b, signal[:2346], 2) + process(lib, b, signal[2346:], 2)
    assert entire == split and all(x == 0 for x in entire[1::2])
    p.bypass = 1
    assert lib.peq_update(C.byref(a), C.byref(p))
    process(lib, a, [0., 0.] * 960, 2)
    assert process(lib, a, signal, 2) == list((C.c_float * len(signal))(*signal))
    # A settled bypass preserves every bit, even NaNs, signed zero and out-of-range input.
    bits = (C.c_uint32 * 6)(0x7fc00001, 0x80000000, 0x7f800000, 0xff800000, 0x40000000, 0xc0000000)
    before = bytes(bits), bytes(a)
    lib.peq_process(C.byref(a), C.cast(bits, C.POINTER(C.c_float)), 3)
    assert (bytes(bits), bytes(a)) == before
    # Rapid updates queue the latest target without restarting the current fade.
    p.bypass = 0
    assert lib.peq_update(C.byref(a), C.byref(p))
    process(lib, a, [0., 0.] * 100, 2)
    old_ramp = a.ramp
    p.preamp = -24
    assert lib.peq_update(C.byref(a), C.byref(p)) and a.ramp == old_ramp
    process(lib, a, [0., 0.] * 2000, 2)
    assert not a.ramp and not a.waiting and abs(a.current.gain[0]-10**(-24/20)) < 1e-12
    lib.peq_reset(C.byref(a), 96000, 1, C.byref(p))
    assert process(lib, a, [0.] * 1000) == [0.] * 1000
    # Decaying tails settle at a ~-590 dB normal-float residue, never in the denormal range.
    tail = process(lib, a, [0.5] + [0.] * 96000)
    state = [abs(a.current.z[0][i][j]) for i in range(30) for j in range(2)]
    assert all(z < 1e-28 and (z == 0 or z > 1e-300) for z in state) and abs(tail[-1]) < 1e-28
    # A preamp-only change carries filter memory: the crossfade is a pure gain ramp.
    lib.peq_reset(C.byref(a), 48000, 1, C.byref(p))
    tone = [0.1*math.sin(2*math.pi*100*i/48000) for i in range(20000)]
    process(lib, a, tone[:10000])
    p.preamp = -30; assert lib.peq_update(C.byref(a), C.byref(p))
    after = process(lib, a, tone[10000:])
    b = DSP(); p.preamp = -24; lib.peq_reset(C.byref(b), 48000, 1, C.byref(p))
    reference = process(lib, b, tone)[10000:]
    fade = [1 - (1 - 10**(-6/20)) * min(i + 1, 960) / 960 for i in range(10000)]
    assert max(abs(x - r*f) for x, r, f in zip(after, reference, fade)) < 1e-6
    # The same resonator follows a changing shelf. Auto gives the 12 dB back
    # when the shelf goes. Copying the old state would overload it,
    # while clearing it loses half the bass. Only the right input changes.
    shelf = parse(lib, 'Filter: ON LSC Fc 400 Hz Gain 12 dB Q 0.7071\nFilter: ON PK Fc 50 Hz Gain 12 dB Q 8')
    shelf.automatic, shelf.bands[0].enabled = 1, 3
    flat = Preset.from_buffer_copy(shelf)
    flat.bands[0].enabled = 0
    cycle = [0.6*math.sin(math.tau*i/960 + ph) for i in range(960) for ph in (math.pi/2, 0)]
    for d, preset in ((a, shelf), (b, flat)):
        lib.peq_reset(C.byref(d), 48000, 2, C.byref(preset))
        process(lib, d, cycle * 60, 2)
    old = process(lib, DSP.from_buffer_copy(a), cycle, 2)
    new = process(lib, b, cycle, 2)
    assert lib.peq_update(C.byref(a), C.byref(flat))
    out = process(lib, a, cycle[:960], 2)
    assert lib.peq_update(C.byref(a), C.byref(shelf))  # queued halfway through
    out += process(lib, a, cycle[960:] + cycle*2, 2)
    for j, (start, end) in enumerate(((old, new), (new, old), (old, old))):
        want = [x + (y-x)*(i//2+1)/960 for i, (x, y) in enumerate(zip(start, end))]
        assert max(abs(x-y) for x, y in zip(out[j*1920:], want)) < 0.004
    # Raising an already active shelf must also retain the resonator.
    step = Preset.from_buffer_copy(shelf)
    step.bands[0].gain = 3
    assert lib.peq_update(C.byref(a), C.byref(step))
    process(lib, a, cycle*4, 2)
    assert lib.peq_update(C.byref(a), C.byref(shelf))
    assert max(abs(x-y) for x, y in zip(process(lib, a, cycle*2, 2)[1920:], old)) < 0.004
    # An overlapping boost and cut can hide a large internal signal.
    # Retuning the first band must not release it into the new path.
    for kind, hz, q, freq, first, second, revised in [
            ('LSC', 125, 8, 87.5, 12, -12, 6),
            ('PK', 20, 4, 20, 24, -24, 18),
            ('PK', 50, 3, 50, 3, 24, -6)]:
        pair = parse(lib, f'Filter: ON {kind} Fc {hz} Hz Gain {first} dB Q {q}\n'
                          f'Filter: ON {kind} Fc {hz} Hz Gain {second} dB Q {q}')
        pair.automatic = 1
        lib.peq_reset(C.byref(a), 48000, 1, C.byref(pair))
        x = [0.9*math.sin(math.tau*freq*i/48000) for i in range(26400)]
        process(lib, a, x[:24000])
        pair.bands[0].gain = revised
        assert lib.peq_update(C.byref(a), C.byref(pair))
        assert max(map(abs, process(lib, a, x[24000:]))) < 1
    # A treble cut's state in a new bass cut used to ring above full scale, even into silence.
    treble = parse(lib, 'Filter: ON PK Fc 8500 Hz Gain -8 dB Q 3')
    bass = parse(lib, 'Filter: ON PK Fc 50 Hz Gain -4 dB Q 2')
    for rate in (44100, 48000, 96000, 384000):
        high_tone = [.25*math.cos(math.tau*8500*i/rate) for i in range(1024)]
        for d in (a, b):
            lib.peq_reset(C.byref(d), rate, 1, C.byref(treble))
            process(lib, d, high_tone)
        assert lib.peq_update(C.byref(a), C.byref(bass))
        silence = [0.] * (a.ramp_length * 2)
        tail, old = process(lib, a, silence), process(lib, b, silence)
        assert max(abs(y - x*max(0, 1 - (i+1)/a.ramp_length))
                   for i, (y, x) in enumerate(zip(tail, old))) < 1e-6
    # A band switched off mid-play fades out on the old path and leaves no memory.
    p = parse(lib, 'Filter: ON PK Fc 100 Hz Gain 6 dB Q 1'); p.automatic = 2  # 0 dB picked, as below
    lib.peq_reset(C.byref(a), 48000, 1, C.byref(p))
    process(lib, a, tone[:10000])
    p.bands[0].gain = 0; assert lib.peq_update(C.byref(a), C.byref(p))
    process(lib, a, tone[:2000])
    assert all(a.current.z[0][i][j] == 0 for i in range(30) for j in range(2)) and a.current.used == 0
    assert process(lib, a, tone) == list((C.c_float * len(tone))(*tone))
    # One-channel bands and balance: left gets the band and 2 dB less, right neither.
    p = parse(lib, 'Channel: L\nFilter: ON PK Fc 1000 Hz Gain 6 dB Q 1'); p.balance, p.automatic = 2, 2
    e = Engine(); assert lib.peq_compile(C.byref(p), 48000, C.byref(e))
    assert abs(20*math.log10(response(e, 48000, 1000, 0)) - 4) < 1e-7
    assert abs(20*math.log10(response(e, 48000, 1000, 1))) < 1e-12
    lib.peq_reset(C.byref(a), 48000, 2, C.byref(p))
    out = process(lib, a, [x for v in tone for x in (v, v)], 2)
    assert out[1::2] == list((C.c_float * len(tone))(*tone))
    gain = math.sqrt(sum(x*x for x in out[10000::2])/sum(x*x for x in tone[5000:]))
    assert abs(20*math.log10(gain) + 2) < .1, gain  # 100 Hz: the band barely reaches it
    # A both-channel band narrowed to the left drops the right's carried memory.
    p.bands[0].enabled = 1; lib.peq_reset(C.byref(a), 48000, 2, C.byref(p)); process(lib, a, [.5, .5] * 100, 2)
    p.bands[0].enabled = 2; assert lib.peq_update(C.byref(a), C.byref(p)); process(lib, a, [0., 0.] * 2000, 2)
    assert a.current.z[1][0][0] == a.current.z[1][0][1] == 0 and a.current.z[0][0][0]
    # Non-finite input is still sanitized while EQ is on.
    p = parse(lib, 'Preamp: 6 dB')
    lib.peq_reset(C.byref(a), 48000, 1, C.byref(p))
    assert process(lib, a, [math.nan, math.inf, -math.inf, 0.25]) == [0, 0, 0, C.c_float(.25*10**(.3)).value]
    # A preamp/bypass transition also retains float headroom, with no flattened peaks.
    bypass = parse(lib, 'Preamp: 0 dB'); bypass.bypass = 1
    assert lib.peq_update(C.byref(a), C.byref(bypass))
    ramp = process(lib, a, [1.5] * 1000)
    assert min(ramp) == 1.5 and max(ramp) > 2.9
    print('PEQ DSP: C PCM response, 30 bands, shelves, rates, bypass, float headroom, channels, balance and updates passed.')

REPORTED_PRESET = """Channel: L
Preamp: -2.2 dB
Filter 1: ON LSC Fc 3936 Hz Gain -0.40 dB Q 0.509
Filter 2: ON HSC Fc 15939 Hz Gain 2.88 dB Q 2.916
Filter 3: ON PK Fc 12705 Hz Gain 6.92 dB Q 2.292
Filter 4: ON PK Fc 13150 Hz Gain -4.65 dB Q 4.000
Filter 5: ON PK Fc 15172 Hz Gain 9.66 dB Q 2.078
Filter 6: ON PK Fc 15331 Hz Gain -4.33 dB Q 0.569
Filter 7: ON PK Fc 10160 Hz Gain 6.86 dB Q 1.401
Filter 8: ON PK Fc 15627 Hz Gain -5.71 dB Q 0.577
Channel: R
Preamp: -2.2 dB
Filter 1: ON LSC Fc 3936 Hz Gain 0.40 dB Q 0.509
Filter 2: ON HSC Fc 15939 Hz Gain -2.88 dB Q 2.916
Filter 3: ON PK Fc 12705 Hz Gain -6.92 dB Q 2.292
Filter 4: ON PK Fc 13150 Hz Gain 4.65 dB Q 4.000
Filter 5: ON PK Fc 15172 Hz Gain -9.66 dB Q 2.078
Filter 6: ON PK Fc 15331 Hz Gain 4.33 dB Q 0.569
Filter 7: ON PK Fc 10160 Hz Gain -6.86 dB Q 1.401
Filter 8: ON PK Fc 15627 Hz Gain 5.71 dB Q 0.577
Channel: all
Preamp: -6.3 dB
Filter 1: ON LSC Fc 32 Hz Gain 6.17 dB Q 0.552
Filter 2: ON PK Fc 51 Hz Gain 2.04 dB Q 0.867
Filter 3: ON PK Fc 204 Hz Gain -3.35 dB Q 0.804
Filter 4: ON PK Fc 385 Hz Gain -0.65 dB Q 1.986
Filter 5: ON PK Fc 787 Hz Gain 1.48 dB Q 1.224
Filter 6: ON PK Fc 1689 Hz Gain -2.24 dB Q 0.890
Filter 7: ON PK Fc 3076 Hz Gain 2.87 dB Q 1.327
Filter 8: ON HSC Fc 5562 Hz Gain 1.14 dB Q 2.018
Filter 9: ON PK Fc 9530 Hz Gain 4.19 dB Q 1.446
Filter 10: ON PK Fc 13560 Hz Gain -0.62 dB Q 2.940
"""

def headroom_check(lib, ui):
    """The reported preset stays linear; PEQ's Auto plays each rate's own cut, and 3EQ's saved headroom covers every
    standard rate, neither changing a set gain or the filters."""
    p = parse(lib, REPORTED_PRESET)
    before = bytes(p)
    assert p.count == 26 and p.preamp == -8.5 and p.balance == 0
    for rate in (44100, 48000, 96000):
        for f in (20, 50, 9840, 15000):
            a, b = DSP(), DSP()
            for d in (a, b): lib.peq_reset(C.byref(d), rate, 2, C.byref(p))
            signal = [x for i in range(rate//5) for x in (0.999*math.sin(2*math.pi*f*i/rate),)*2]
            loud = process(lib, a, signal, 2)
            quiet = process(lib, b, [x/16 for x in signal], 2)
            # Later volume can recover the waveform only if EQ hasn't clipped it first.
            assert max(abs(x/16-y) for x, y in zip(loud, quiet)) < 2e-7, (rate, f)
            if f == 9840 and rate in (44100, 48000):
                assert max(loud[::2]) > 1 and min(loud[::2]) < -1 and max(map(abs, loud[1::2])) < 1
    # PEQ's Auto as the player prepares it (peq_reset, peq_update): the rate's own response, against a
    # denser scan than the engine's 1024 points (8192, with DC, Nyquist and the band centres): within 0.005 dB, the
    # grid's sampling error here (0.003 dB at 44.1 kHz). A steady-state peak, not a transient or intersample bound.
    p.automatic = 1
    for rate, want in ((32000, -12.3492), (44100, -9.2466), (48000, -8.8120), (96000, -7.8743)):
        assert abs(lib.peq_auto(C.byref(p), rate) - want) < 0.005, (rate, lib.peq_auto(C.byref(p), rate))
    assert '%.1f %.1f' % (lib.peq_auto(C.byref(p), 44100), lib.peq_auto(C.byref(p), 48000)) == '-9.2 -8.8'
    for rate in (8000, 32000, 44100, 48000, 50000, 96000, 384000):
        cut = lib.peq_auto(C.byref(p), rate)
        manual = Preset.from_buffer_copy(p); manual.automatic, manual.preamp = 2, cut
        a, b = DSP(), DSP()
        lib.peq_reset(C.byref(a), rate, 2, C.byref(p)); lib.peq_reset(C.byref(b), rate, 2, C.byref(manual))
        e = a.current
        assert bytes(e.c) == bytes(b.current.c) and bytes(e.only) == bytes(b.current.only) and e.used == b.current.used
        assert all(abs(e.gain[ch] - 10**(cut/20)) < 1e-12 and abs(e.gain[ch] - b.current.gain[ch]) < 1e-12 for ch in range(8))
        nyquist = rate / 2
        grid = [0, nyquist] + [nyquist**(i/8191) for i in range(8192)] + [b.frequency for b in p.bands[:p.count]]
        peak = max(response(e, rate, f, ch) for f in grid if f <= nyquist for ch in range(2))**2
        assert 10*math.log10(peak) < 0.005, (rate, peak)
        signal = [0.5*math.sin(i*0.37) for i in range(2048)]
        assert max(abs(x-y) for x, y in zip(process(lib, a, signal, 2), process(lib, b, signal, 2))) < 1e-6, rate
        # A set preamp plays as set at every rate, though it is the saved preset's -8.5 dB.
        manual.preamp = -8.5; lib.peq_reset(C.byref(b), rate, 2, C.byref(manual))
        assert all(b.current.gain[ch] == 10**(-8.5/20) for ch in range(2)) and bytes(b.current.c) == bytes(e.c)
    p.automatic = 2  # as parsed
    assert bytes(p) == before
    ui.check_headroom.argtypes = [C.POINTER(Preset)]
    ui.check_headroom.restype = C.c_double
    auto = ui.check_headroom(C.byref(p))  # 3EQ's: the loudest standard rate's
    assert -12.37 < auto < -12.34, auto  # strongest response is at 32 kHz
    assert bytes(p) == before and ui.check_headroom(C.byref(p)) == auto
    p.preamp = auto
    for rate in (8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100,
                 48000, 64000, 88200, 96000, 176400, 192000, 352800, 384000):
        e = Engine(); assert lib.peq_compile(C.byref(p), rate, C.byref(e))
        peak = max(response(e, rate, f, ch)
                   for f in [0] + [(rate/2)**(i/4095) for i in range(4096)] for ch in range(2))
        assert peak <= 1.00001, (rate, peak, auto)
    # Flat/cut-only Auto stays +0; shelves include DC and Nyquist, outside 20 Hz..20 kHz.
    for source, want in (('', 0), ('Filter: ON PK Fc 1000 Hz Gain -12 dB Q 1', 0),
                         ('Filter: ON LSC Fc 20 Hz Gain 6 dB Q 0.707', -6),
                         ('Filter: ON HSC Fc 20000 Hz Gain 6 dB Q 0.707', -6),
                         ('Filter: ON PK Fc 3999 Hz Gain 12 dB Q 10', -12)):
        p = parse(lib, source); actual = ui.check_headroom(C.byref(p))
        assert abs(actual-want) < .0001, (source, actual)
        if not want: assert math.copysign(1, actual) == 1
    print('PEQ headroom: reported 26-band preset, unclipped float output, per-rate Auto and 3EQ across standard PCM rates passed.')

# Host stand-ins for the stock services peq_platform.h maps on the device.
SHIM_H = r"""
/* The shim's stock objects are records of its own behind void *: patch/stock_types.h's names are void here,
 * so every stub keeps the signature it was written with. tools/tidy.sh and the Q2's build hold the types. */
#define Q2_STOCK_TYPES_H
typedef void widget_t, event_t, canvas_t, vgcanvas_t, widget_animator_t, widget_factory_t, image_manager_t,
    input_method_t;
#include <assert.h>
#include <dirent.h>
#include <sys/stat.h>
typedef int (*handler)(void *, void *);
extern volatile unsigned char g_equalizer_flag, g_backlight_status;
""" + ''.join(f'{r} {n}({a});\n' for n in """
list_item_create label_create hscroll_label_create hscroll_label_set_only_focus hscroll_label_set_ellipses list_view_create scroll_view_create widget_use_style
widget_set_text_utf8 widget_on widget_get_prop_int widget_set_prop_int widget_destroy_children
widget_resize scroll_view_set_offset widget_invalidate_force timer_add timer_remove
navigator_back navigator_to_with_context write_int_config widget_factory widget_factory_create_widget widget_set_prop_str
widget_get_text widget_get_text_utf8 widget_set_focused widget_lookup window_manager pages_set_active_by_name edit_set_select
input_method input_method_request widget_set_name
canvas_set_fill_color canvas_fill_rect canvas_get_vgcanvas vgcanvas_save vgcanvas_restore vgcanvas_translate
vgcanvas_begin_path vgcanvas_close_path vgcanvas_move_to vgcanvas_line_to vgcanvas_arc vgcanvas_fill vgcanvas_stroke
vgcanvas_set_fill_color vgcanvas_set_stroke_color vgcanvas_set_fill_linear_gradient vgcanvas_set_line_width
widget_to_local on_wm_keyup_fun window_manager_close_window_force
""".split() for r, a in [PROTOTYPES[n]]) + r"""
/* peq_ui.c paints through the stock wrapper, which firmware maps to the real call. */
#define stock_canvas_set_fill_color canvas_set_fill_color
"""
SHIM = (HERE/'host_c/peq_shim.inc').read_text()

def editor_check(lib, tmp):
    """The editor's promises, driven through its real click and render paths."""
    (tmp/'shim.h').write_text(SHIM_H)
    (tmp/'shim.c').write_text('#include "peq.h"\n' + SHIM)
    (tmp/'peq_ui_checks.c').write_text('#include <stdlib.h>\nstatic int calloc_fails;\n'  # the preset list's calloc, refused on demand
                                       'static void *check_calloc(size_t n, size_t size) { return calloc_fails ? 0 : calloc(n, size); }\n'
                                       '#define calloc check_calloc\n#include "peq_ui.c"\n#undef calloc\n'
                                       'void check_calloc_fails(int on) { calloc_fails = on; }\n'
                                       'double check_headroom(const peq_preset *p) { return headroom(p); }\n'
                                       'int check_view(void) { return (int)(long)ui.view; }\nint check_graph(void) { return (int)(long)ui.graph; }\n')
    ui = compile_host(tmp, 'peq_ui.so', tmp/'peq_ui_checks.c', ROOT/'patch/peq.c', tmp/'shim.c',
                      '-I', ROOT/'patch', '-include', tmp/'shim.h')
    headroom_check(lib, ui)
    ui.shim_title.restype = C.c_char_p
    data, saved = tmp/'root/mnt/data', tmp/'root/mnt/data/peq-presets'
    saved.mkdir(parents=True); (tmp/'root/mnt/mmc/EQ').mkdir(parents=True)
    active = data/'peq-active'
    def preset(**band):
        p = Preset(); lib.peq_default(C.byref(p)); p.bypass = 0
        for k, v in band.items(): setattr(p.bands[0], k, v)
        return p
    def read():  # what plays: the PEQ, bypassed unless it is the mode
        p = Preset(); assert lib.peq_load_active(C.byref(p)); return p
    def click(text): assert ui.shim_click(text.encode(), 1), (text, ui.shim_title())
    title = lambda: ui.shim_title().decode()
    def auto(p):  # the Preamp row's and picker's Auto: the 44.1 and 48 kHz cuts
        return 'Auto (44.1: %.1f / 48: %.1f)' % (lib.peq_auto(C.byref(p), 44100), lib.peq_auto(C.byref(p), 48000))
    def advanced():  # the EQ page opens on Simple; its tab bar's right half is Advanced
        r = ui.shim_open(); assert ui.shim_tab_touch(300); return r
    named = lambda name: ui.shim_click(b'Presets ' + name.encode(), 2)  # the draft's preset, on its row

    assert lib.peq_save(bytes(active), C.byref(preset(enabled=1)), 1) == 1
    # With the stock flag clear no filter runs, so the saved ON reads OFF.
    assert advanced() == 0 and title() == ''
    # The visualizer's attach puts the filter in the chain with PEQ off: the saved ON becomes OFF, so it stays silent.
    ui.shim_close(); ui.peq_attach(); assert read().bypass == 1 and ui.shim_flag() == 0; advanced()
    assert lib.peq_save(bytes(active), C.byref(preset(enabled=1)), 1) == 1
    # The switch writes the stock config key, so boot restores it; the flag follows the preset.
    # EQ per Output: directly below Enabled, with the EQ off or on.
    below = lambda: ui.shim_row_y(b'EQ per Output') == ui.shim_row_y(b'Enabled') + 48
    assert below(); click('EQ per Output Off'); assert below(); click('EQ per Output On'); assert below()
    click('Enabled Off'); assert ui.shim_eqflag() == 1 and ui.shim_flag() == 1 and below()
    click('Enabled On'); assert ui.shim_eqflag() == 0 and ui.shim_flag() == 0 and below()
    ui.shim_close(); assert advanced() == 0; click('Enabled Off')
    full = ui.shim_list_height()
    # iPod rows are transparent, so the list itself must paint black, not the theme's light card.
    ui.shim_list_bg.restype = C.c_uint; assert ui.shim_list_bg() == 0xff000000
    # Bypass switches at once but keeps unapplied band edits out of the active preset.
    click('1  '); click('Gain +0.0 dB'); assert title() == 'Band 1 Gain'; click('+1.0 dB'); ui.shim_return()
    click('Enabled On')
    assert read().bypass == 1 and read().bands[0].gain == 0 and ui.shim_flag() == 0
    click('Apply changes')
    assert read().bands[0].gain == 1 and read().bypass == 1 and title() == 'Applied'
    # A band edit sets the preamp to minus the combined response's peak: here the one +1 dB band.
    assert abs(read().preamp + 1) < 0.01, read().preamp
    # A message takes the title bar; the list keeps every row.
    assert ui.shim_list_height() == full == 240  # 5 rows, the curve's two among them at the top
    # The curve heads the list, in its scroll view with the rows under it and in its height, so it
    # scrolls off with them; a render on the same screen keeps the offset. A turn up from row 0 on
    # the main screen reaches the tabs, not from a lower row or on a band.
    graph = ui.check_graph(); assert ui.shim_parent(graph) == ui.check_view() and ui.shim_h(graph) == 96
    assert ui.shim_row0_y() == 96 and ui.shim_virtual_h() == ui.shim_rows_bottom() > 96
    ui.shim_scroll(150); click('Enabled Off'); assert ui.shim_offset() == 150; click('Enabled On')
    ui.shim_select(3); assert ui.shim_e3_key(0) == 0  # the list's turn
    ui.shim_select(0); assert ui.shim_e3_key(0) == 1 and ui.shim_selection() == -1
    assert ui.shim_e3_key(1) == 1 and ui.shim_selection() == 0
    click('1  '); assert ui.shim_row0_y() == 96 and ui.shim_e3_key(0) == 0; ui.shim_return()
    # Loading into the editor does not activate it.
    assert lib.peq_save(bytes(saved/'HD650.peq'), C.byref(preset(enabled=1, gain=-3.0)), 1) == 1
    before = active.read_bytes()
    click('Presets'); assert ui.shim_row0_y() == 0 and ui.shim_virtual_h() == ui.shim_rows_bottom()  # no curve
    click('HD650.peq')
    assert active.read_bytes() == before and title() == 'Preset loaded; choose Apply to activate'
    click('Enabled Off'); click('Enabled On')  # any action clears the message
    assert named('HD650') and read().bands[0].gain == 1  # the draft's name; still the applied preset
    # A failed apply or switch leaves the active preset untouched.
    before = active.read_bytes()
    (data/'peq-active.tmp').mkdir()
    click('Apply changes')
    assert title() == 'Apply failed; active EQ unchanged' and active.read_bytes() == before
    click('Enabled Off')
    assert title() == 'Switch failed; EQ unchanged' and active.read_bytes() == before
    (data/'peq-active.tmp').rmdir()
    click('Apply changes'); assert read().bands[0].gain == -3
    # Closing cancels the pending render.
    assert ui.shim_click(b'Presets', 0) and ui.shim_pending()
    removed = ui.shim_removed()
    ui.shim_close()
    assert not ui.shim_pending() and ui.shim_removed() == removed + 1
    advanced()
    assert named('HD650')  # the applied preset's name survives the page
    # Renaming: a pick opens the name with the keyboard up and nothing selected, so a key edits its
    # end (stock's focus selected it all, so a key replaced it). Return with the keyboard up goes back
    # to the list and keeps the name and the file.
    ui.shim_edit.restype = C.c_char_p; name = lambda: ui.shim_edit().decode()
    click('Presets'); click('Rename a preset'); click('HD650.peq')
    assert name() == 'HD650' and ui.shim_focused() and ui.shim_keyboard_owner() and title() == ''
    ui.shim_key(b'\b'); ui.shim_key(b'X'); assert name() == 'HD65X'
    ui.shim_cancel()  # back on the list: its preset, no Rename row
    assert ui.shim_click(b'HD650.peq', 2) and not ui.shim_click(b'Rename', 2) and (saved/'HD650.peq').exists()
    # Done on the name unchanged (no EVT_VALUE_CHANGED) keeps it; the Rename row on a cleared name
    # goes back to the list, as Return does.
    click('HD650.peq'); ui.shim_type(name().encode())
    assert title() == 'Presets' and ui.shim_click(b'Rename a preset', 2) and (saved/'HD650.peq').exists()
    click('Rename a preset'); click('HD650.peq')
    for _ in range(5): ui.shim_key(b'\b')
    ui.shim_dismiss_keyboard(); click('Rename')
    assert title() == 'Presets' and not ui.shim_click(b'Rename', 2) and (saved/'HD650.peq').exists()
    # Done renames, a name past 3 bytes too (once read as empty, a cancel); so does a tap on the
    # Rename row, its blur first, the row's click then keeping the message. The editor's name follows.
    click('HD650.peq'); ui.shim_key(b' v2'); ui.shim_type(name().encode())
    assert title() == 'Renamed to HD650 v2' and (saved/'HD650 v2.peq').exists() and not (saved/'HD650.peq').exists()
    click('Rename a preset'); click('HD650 v2.peq')
    for _ in range(3): ui.shim_key(b'\b')
    ui.shim_blur(); click('Rename')
    assert title() == 'Renamed to HD650' and (saved/'HD650.peq').exists()
    # The internal preset directory can hold two independent spellings.
    original = (saved/'HD650.peq').read_bytes()
    (saved/'hd650.peq').write_bytes(b'other curve')
    click('Rename a preset'); click('HD650.peq'); ui.shim_type(b'hd650')
    assert title() == 'Name taken; preset kept'
    assert (saved/'HD650.peq').read_bytes() == original and (saved/'hd650.peq').read_bytes() == b'other curve'
    (saved/'hd650.peq').unlink()
    # A name of any length a list shows (to 255 bytes) opens whole, so Done keeps it; one too long
    # to read back is refused, not taken as a cancel.
    long = 'L' * 250
    (saved/f'{long}.peq').write_bytes((saved/'HD650.peq').read_bytes())
    click('Rename a preset'); click(long[:50]); assert name() == long
    ui.shim_type(name().encode()); assert title() == 'Presets' and (saved/f'{long}.peq').exists()
    click('Rename a preset'); click(long[:50]); ui.shim_type(b'M' * 300)
    assert title() == 'Name not allowed; preset kept' and (saved/f'{long}.peq').exists()
    click('Rename a preset'); click(long[:50]); ui.shim_type(b' . ')  # all trimmed away: typed, not a cancel
    assert title() == 'Name not allowed; preset kept' and (saved/f'{long}.peq').exists()
    (saved/f'{long}.peq').unlink()
    ui.shim_return(); assert named('HD650')
    # Deleting asks first, removes only the saved copy and leaves the active EQ alone.
    before = active.read_bytes()
    click('Presets'); click('Delete a preset'); click('HD650.peq'); click('Cancel')
    assert (saved/'HD650.peq').exists()
    click('HD650.peq'); click('Delete HD650.peq? Confirm')
    assert not (saved/'HD650.peq').exists() and active.read_bytes() == before
    assert title() == 'Deleted HD650.peq; active EQ unchanged' and not ui.shim_click(b'HD650.peq', 0)
    # Stock presets are built in: picking one loads stock's curve, writes nothing until Apply.
    files, before = sorted(saved.iterdir()), active.read_bytes()
    ui.shim_return(); click('Stock presets'); click('Rock')
    assert title() == 'Preset loaded; choose Apply to activate' and active.read_bytes() == before
    assert sorted(saved.iterdir()) == files
    click('Apply changes'); p = read()
    assert [p.bands[k].gain for k in range(10)] == [-2, 0, 2, 4, -2, -2, 0, 0, 4, 4]
    assert [p.bands[k].enabled for k in range(10)] == [1, 0, 1, 1, 1, 1, 0, 0, 1, 1] and p.preamp < -4
    # Overlapping boosts add up (+6.5 and +6 dB at 1 kHz); cuts alone leave 0 dB.
    p = preset(enabled=1, gain=6.0); p.count = 2; p.bands[1] = p.bands[0]; p.preamp, p.automatic = -1, 2
    assert lib.peq_save(bytes(active), C.byref(p), 1) == 1
    ui.shim_close(); advanced(); click('1  '); click('Gain +6.0 dB'); click('+6.5 dB'); ui.shim_return(); click('Apply changes')
    assert read().preamp == -1, read().preamp  # a picked preamp sticks through band edits
    click('Preamp -1.0 dB'); assert title() == 'Preamp' and ui.shim_selection() == 27  # opens on -1.0
    assert auto(read()) == 'Auto (44.1: -12.5 / 48: -12.5)'
    click(auto(read())); click('Apply changes')
    assert abs(read().preamp + 12.5) < 0.05 and read().automatic == 1, read().preamp
    # Rows that open a screen or picker end in list_into; the switches and cyclers don't.
    got = [ui.shim_chevron(t) for t in (b'Balance', b'Preamp', b'Presets', b'1  ', b'Enabled', b'Reset')]; assert got == [1, 1, 1, 1, 0, 0], got
    click('1  ')
    assert [ui.shim_chevron(t) for t in (b'Band', b'Type', b'Frequency', b'Gain', b'Q ')] == [0, 0, 1, 1, 1]
    click('Band On'); ui.shim_return(); click('2  '); click('Band On'); ui.shim_return(); click('Apply changes')
    assert math.copysign(1, read().preamp) == 1 and read().preamp == 0, read().preamp  # +0: shown as 0.0
    # Channels cycle on enabled bands; headroom takes the louder side, balance only turns one down.
    click('1  Peaking 31 Hz Off'); click('Gain +6.5 dB'); click('+7.5 dB'); click('Channels Both')  # picking a gain turns the band on
    assert title() == 'Band 1'
    click('Channels Left'); ui.shim_return()
    # Balance one row opens a picker, L 12 to R 12 dB in 0.5 dB steps, on the current value.
    click('Balance Centre'); assert title() == 'Balance'
    assert (ui.shim_selection(), ui.shim_offset()) == (24, 24 * 48 - 96)  # 5 rows of 48 shown
    click('R 12.0 dB'); assert title() == ''; click('Balance R 12.0 dB')
    assert (ui.shim_selection(), ui.shim_offset()) == (48, 49 * 48 - 240)  # clamped to the end
    ui.shim_return(); assert title() == ''; click('Balance R 12.0 dB'); click('L 0.5 dB'); click('Apply changes')
    r = read(); assert (r.bands[0].enabled, r.balance) == (3, -0.5) and abs(r.preamp + 7.5) < 0.05, (r.bands[0].enabled, r.balance)
    assert ui.shim_click(b'1  Peaking 31 Hz R +7.5 dB', 0) and ui.shim_click(b'Balance L 0.5 dB', 0)
    # Frequency and Q open a value menu: an edit with the value (keyboard on tap or centre), then Raise/Lower.
    ui.shim_edit.restype = ui.shim_keyboard.restype = ui.shim_input_type.restype = C.c_char_p
    edit = lambda: ui.shim_edit().decode()
    def type_value(text):
        click('Band 1 '); assert ui.shim_keyboard_owner()  # row 0, the caption
        ui.shim_type(text)
    ui.shim_close(); advanced(); click('1  Peaking 31 Hz R'); click('Frequency 31 Hz')
    assert ui.shim_click(b'Band 1 Frequency (Hz)', 2) and edit() == '31' and ui.shim_keyboard() == b'kb_default_t9'
    assert ui.shim_edit_clear() and title() == ''  # over the title, above T9: what is typed shows, the page stays put
    assert ui.shim_input_type() == b'text'  # keep unfinished input out of stock's numeric auto-fix
    click('Lower 1 Hz'); click('Lower 1 Hz'); assert edit() == '29'
    click('Step 1 Hz'); click('Lower 10 Hz'); assert edit() == '20'  # clamped at 20 Hz
    click('Step 10 Hz'); click('Raise 100 Hz'); assert edit() == '120'
    ui.shim_page.restype = C.c_char_p
    assert not ui.shim_focused(); click('Band 1 '); assert ui.shim_focused()  # the centre button opens the keyboard
    assert ui.shim_keyboard_owner()
    ui.shim_dismiss_keyboard(); assert ui.shim_focused()  # stock keeps focus after T9 closes
    ui.shim_page_reset(); ui.shim_select_reset()
    click('Band 1 '); assert ui.shim_keyboard_owner()  # reopen the same focused field, no EVT_FOCUS
    assert ui.shim_page() == b'symnum' and (ui.shim_selected(0), ui.shim_selected(1)) == (0, 3)  # numbers, value selected
    type_value(b'2500'); assert edit() == '2500'
    ui.shim_edit_name.restype = C.c_char_p; assert ui.shim_edit_name() == b'q2_edit'  # search_key's cancel
    click('Band 1 '); ui.shim_cancel()  # Return with the keyboard up: the value and the screen stay
    assert edit() == '2500' and ui.shim_click(b'Band 1 Frequency (Hz)', 2) and not ui.shim_keyboard_owner()
    type_value(b'abc'); assert edit() == '2500'      # not a number: unchanged
    type_value('\u0131'.encode()); assert edit() == '2500'  # low wchar byte is ASCII '1', still not a number
    type_value(b'9'*16); assert edit() == '2500'    # stock conversion refuses a value that cannot fit
    type_value(b'99999'); assert edit() == '20000'   # clamped like Raise
    type_value(b'1000.5'); assert edit() == '1000'   # kept exactly, shown whole
    type_value(b'0'); assert edit() == '20'  # zero is entered, then clamped to the frequency minimum
    type_value(b'1000.5')
    ui.shim_return(); assert title() == 'Band 1'
    click('Q 1.41'); assert ui.shim_click(b'Band 1 Q', 2) and edit() == '1.41'
    assert ui.shim_input_type() == b'text'
    click('Raise 0.05'); assert edit() == '1.46'
    click('Band 1 '); assert (ui.shim_selected(0), ui.shim_selected(1)) == (0, 4)  # selected: a key replaces it, "." too
    type_value(b'0.7'); assert edit() == '0.70'
    for text, want in ((b'0.05', '0.10'), (b'0', '0.10'), (b'10', '10.00'),
                       (b'0,70', '0.70'), (b'NaN', '0.70'), (b'', '0.70')):
        type_value(text); assert edit() == want, (text, edit())
    ui.shim_return(); ui.shim_return(); click('Apply changes')
    r = read(); assert (r.bands[0].frequency, round(r.bands[0].q, 9)) == (1000.5, 0.7), (r.bands[0].frequency, r.bands[0].q)
    click('1  Peaking 1000 Hz R'); click('Frequency 1000 Hz'); click('Band 1 ')
    assert ui.shim_keyboard_owner()
    ui.shim_close(); assert not ui.shim_keyboard_owner() and not ui.shim_pending()
    advanced()  # reopen the EQ page after closing it with its keyboard attached
    # Reset replaces the draft with peq_default's ten flat bands and leaves what plays alone until
    # Apply changes; Advanced's On/Off is live state and stays as it was.
    before = active.read_bytes()
    click('Reset to defaults'); click('Reset all bands? Confirm')
    assert title() == 'Reset; choose Apply to activate' and active.read_bytes() == before
    assert ui.shim_click(b'Preamp Auto (44.1: 0.0 / 48: 0.0)', 2) and ui.shim_click(b'Balance Centre', 2)
    assert not ui.shim_click(b'Presets ', 2)  # the draft is no longer a named preset
    click('Apply changes')
    r = read()
    assert (r.count, r.preamp, r.balance, r.bypass) == (10, 0, 0, 0)
    assert [round(b.frequency) for b in r.bands[:10]] == [31, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
    assert all(not b.enabled and b.gain == 0 and b.q == 1.41 and b.type == 0 for b in r.bands[:10])
    # Off stays Off.
    click('Enabled On')  # turns PEQ off
    before = active.read_bytes()
    click('Reset to defaults'); click('Reset all bands? Confirm')
    assert active.read_bytes() == before
    click('Apply changes')
    r = read()
    assert (r.count, r.preamp, r.balance, r.bypass) == (10, 0, 0, 1)
    s = State(); assert lib.eq_load(C.byref(s)) and s.mode == EQ_OFF
    # Auto is saved (automatic), so it survives a restart; the player works out each rate's cut, so the
    # number saved with it (the 48 kHz cut, or another version's) is never applied again. A set preamp stays set.
    p = preset(enabled=1, gain=6.0); want = lib.peq_auto(C.byref(p), 48000); assert want < -5
    shown = lambda a: ui.shim_click(f'Preamp {auto(p) if a else f"{want:.1f} dB"}'.encode(), 2)
    def reopen(preamp, automatic, v2=False):
        p.preamp, p.automatic, s.peq, s.mode = preamp, automatic, p, EQ_PEQ; assert lib.eq_save(C.byref(s))
        if v2: active.write_bytes(b'Q2PEQ03\0' + bytes(s)[:8] + bytes(s.peq)[:V2] + bytes(s.eq3)[:V2])  # V2-sized presets, no automatic field
        ui.shim_close(); advanced()
    reopen(-1, 1)  # Auto saved with another number: Auto, plays as Auto, and opening writes nothing
    before = active.read_bytes()
    assert shown(True) and ui.shim_click(b'Nothing to apply', 2) and active.read_bytes() == before
    assert read().automatic == 1 and read().preamp == -1
    assert lib.peq_save(bytes(saved/'Auto.peq'), C.byref(p), 1) == 1  # presets carry it too
    reopen(0, 2); click('Presets'); click('Auto.peq'); assert shown(True)
    click('Apply changes')  # Auto saves its 48 kHz cut
    t = State(); assert lib.eq_load(C.byref(t)) and t.peq.automatic == 1 and t.peq.preamp == want
    reopen(want, 2)  # set to exactly the 48 kHz cut: still set, through a band edit
    assert shown(False) and not shown(True)
    click('1  '); click('Gain +6.0 dB'); click('+7.0 dB'); ui.shim_return(); click('Apply changes')
    assert read().preamp == want and read().automatic == 2 and lib.eq_load(C.byref(t)) and t.peq.automatic == 2
    reopen(-1, 0, v2=True)  # a state with V2-sized presets loads; never picked, so Auto, in the editor and playing
    assert lib.eq_load(C.byref(t)) and t.peq.automatic == 0 and bytes(t.eq3) == bytes(s.eq3) and shown(True)
    assert ui.shim_click(b'Nothing to apply', 2) and read().automatic == 1
    # An import is on Auto, its file's Preamp: line unused; a pick sticks to the saved preset, not the card's file.
    (tmp/'root/mnt/mmc/EQ').mkdir(parents=True, exist_ok=True)
    text = 'Preamp: -2 dB\nFilter 1: ON PK Fc 1000 Hz Gain 6 dB Q 1.41\n'
    (tmp/'root/mnt/mmc/EQ/Imp.txt').write_text(text)
    click('Presets'); click('Import from SD /EQ'); click('Imp.txt'); ui.shim_close(); advanced()
    r = Preset(); assert lib.peq_load(bytes(saved/'Imp.peq'), C.byref(r)) and r.automatic == 1
    click('Presets'); click('Imp.peq'); assert ui.shim_click(f'Preamp {auto(r)}'.encode(), 2)
    click(f'Preamp {auto(r)}'); click('-3.0 dB')
    assert lib.peq_load(bytes(saved/'Imp.peq'), C.byref(r)) and r.automatic == 2 and r.preamp == -3
    assert (tmp/'root/mnt/mmc/EQ/Imp.txt').read_text() == text
    click('Presets'); click('Imp.peq'); click('Apply changes')
    ui.shim_close(); advanced(); assert ui.shim_click(b'Preamp -3.0 dB', 2) and not shown(True)
    (tmp/'root/mnt/mmc/EQ/Imp.txt').unlink(); (saved/'Imp.peq').unlink()
    # The reported preset: the Preamp row and its picker label the 44.1 and 48 kHz cuts; an edit refreshes them.
    rep = parse(lib, REPORTED_PRESET); assert rep.automatic == 2  # a card app's Preamp: line is a pick
    rep.automatic = 1; assert lib.peq_save(bytes(saved/'Rep.peq'), C.byref(rep), 1) == 1
    click('Presets'); click('Rep.peq'); assert ui.shim_click(b'Preamp Auto (44.1: -9.2 / 48: -8.8)', 2)
    click('Preamp Auto'); assert ui.shim_selection() == 0 and ui.shim_click(b'Auto (44.1: -9.2 / 48: -8.8)', 2)
    ui.shim_return(); click('7  Peaking 10160 Hz L'); click('Band On'); ui.shim_return()
    rep.bands[6].enabled = 0; assert auto(rep) != 'Auto (44.1: -9.2 / 48: -8.8)'
    assert ui.shim_click(f'Preamp {auto(rep)}'.encode(), 2)
    (saved/'Rep.peq').unlink()
    print('EQ Advanced tab: bypass, apply, the scrolling curve, auto preamp, channels, balance, frequency and Q, load, rename, failed saves, delete, reset and close passed.')
    # A full pack stays sorted and reachable, with bounded widget counts and page-local action IDs.
    imports = tmp/'root/mnt/mmc/EQ'
    for i in reversed(range(8850)):
        (imports/f'Headphone {i:04}.txt').write_text('Preamp: -3 dB\nFilter: ON PK Fc 1000 Hz Gain -2 dB Q 1\n')
    (imports/'ignored.txt').mkdir()
    (imports/'ignored.wav').write_bytes(b'')
    before = active.read_bytes()
    click('Presets'); click('Import from SD /EQ')
    for start in range(0, 8850, 128):
        assert ui.shim_click(f'Headphone {start:04}.txt'.encode(), 2)
        assert ui.shim_click(f'Headphone {min(start + 127, 8849):04}.txt'.encode(), 2)
        assert not ui.shim_click(f'Headphone {start + 128:04}.txt'.encode(), 2)
        assert title() == f'Presets {start // 128 + 1}/70'
        assert ui.shim_selection() == 1 and ui.shim_offset() == 0  # the first file: Import all is a tick up
        if start < 8832: click('Next page')
    assert not ui.shim_click(b'Next page', 2)
    click('Headphone 8849.txt')
    imported = Preset()
    assert lib.peq_load(bytes(saved/'Headphone 8849.peq'), C.byref(imported)) and imported.preamp == -3
    assert active.read_bytes() == before  # importing only saves a copy
    click('Previous page'); assert title() == 'Presets 69/70'
    ui.shim_return(); click('Import from SD /EQ')
    assert title() == 'Presets 1/70' and not ui.shim_click(b'Previous page', 2)
    click('Headphone 0000.txt'); assert (saved/'Headphone 0000.peq').exists()
    click('Headphone 0000.txt'); assert title() == 'Presets'  # existing preset asks before replacement
    assert ui.shim_click(b'Replace existing preset? Confirm', 2)
    click('Cancel replacement'); ui.shim_return()
    # Saved presets and deletion use the same paging.
    for i in range(257):
        assert lib.peq_save(bytes(saved/f'Batch {i:04}.peq'), C.byref(imported), 1) == 1
    ui.shim_return(); click('Presets')
    click('Next page'); click('Batch 0128.peq'); assert named('Batch 0128')
    click('Presets'); click('Delete a preset'); click('Next page'); click('Next page')
    click('Batch 0256.peq'); click('Delete Batch 0256.peq? Confirm')
    assert not (saved/'Batch 0256.peq').exists() and active.read_bytes() == before
    ui.shim_return(); ui.shim_return()
    # Under a theme's 28 px rows: the rows step 28 on its text column, the curve's head is whole rows
    # (the last row at the top of the list is not clipped), the list stays under the 48 px caption,
    # and every label's box holds its font.
    ui.shim_close(); ui.shim_theme_rows(28); advanced()
    assert ui.shim_list_height() == 224 and ui.shim_h(ui.check_graph()) == ui.shim_row0_y() == 112
    assert ui.shim_row_y(b'EQ per Output') == ui.shim_row_y(b'Enabled') + 28
    assert ui.shim_row_y(b'2  ') == ui.shim_row_y(b'1  ') + 28 == 112 + 28 * 8
    assert ui.shim_virtual_h() == ui.shim_rows_bottom() and (ui.shim_rows_bottom() - 112) % 28 == 0
    px = lambda text, i=0: ui.shim_label(text, i, 1)
    assert ui.shim_label(b'Balance', 0, 0) == ui.shim_label(b'1  ', 0, 0) == 20
    assert px(b'Reset to defaults') == px(b'Balance') == px(b'Balance', 1) == 27
    assert (px(b'1  '), px(b'1  ', 1)) == (16, 20)  # the longest caption leaves room for the gain
    assert ui.shim_label(b'Balance', 0, 2) == ui.shim_label(b'1  ', 1, 2) == 28
    # The long texts stay at the style's 20 px, Auto's value at 15 beside the wider caption.
    assert px(b'Presets', 1) == 20
    click('Preamp'); assert title() == 'Preamp' and ui.shim_label(b'Auto (', 0, 1) == 20
    click('Auto ('); assert title() == '' and px(b'Preamp', 1) == 15
    # A picker opens centred on the pitch: its list 224 high, 8 rows.
    click('Balance'); assert (ui.shim_selection() * 28 - 98) == ui.shim_offset() > 0
    ui.shim_return(); ui.shim_close(); ui.shim_theme_rows(48); advanced()
    # No memory for the list's names: said, and no rows to pick a wrong preset from; the next look lists them.
    ui.check_calloc_fails(1); click('Presets')
    assert title() == 'Out of memory; cannot list presets' and not ui.shim_click(b'Batch 0000.peq', 2)
    assert ui.shim_click(b'Stock presets', 2)
    ui.check_calloc_fails(0); ui.shim_return(); click('Presets')
    assert title().startswith('Presets 1/') and ui.shim_click(b'Batch 0000.peq', 2)
    ui.shim_return()
    print('EQ preset pages: all 8,850 imports, sorting, page boundaries, navigation, save/replace, load and deletion passed.')
    eq3_editor_check(lib, ui, tmp)

def output_check(tmp):
    """EQ per Output (peq_ui.c): each output keeps the EQ set on it, through the real file paths."""
    tmp = tmp/'outputs'; tmp.mkdir()
    (tmp/'shim.h').write_text(SHIM_H)
    (tmp/'shim.c').write_text('#include "peq.h"\n' + SHIM)
    (tmp/'checks.c').write_text('#include "peq_ui.c"\nvoid check_page(long p) { ui.page = (void *)p; }\n'
                                'void check_boot(void) { eq_owner[0] = 0; }\n'
                                'void check_edit(long p) { ui.edit = (void *)p; }\n'
                                'void check_slider(double g) { e3_set(0, g); }\n'
                                'double check_gain(void) { return e3.gain[0]; }\n'
                                'void check_draft(double b) { ui.dirty = 1; ui.draft.balance = b; }\n'
                                'double check_balance(void) { return ui.draft.balance; }\n')
    ui = compile_host(tmp, 'outputs.so', tmp/'checks.c', ROOT/'patch/peq.c', tmp/'shim.c',
                      '-I', ROOT/'patch', '-include', tmp/'shim.h')
    ui.eq_output.argtypes = [C.c_char_p]
    ui.eq_load.argtypes = ui.eq_save.argtypes = [C.POINTER(State)]
    ui.eq_load_from.argtypes = [C.c_char_p, C.POINTER(State)]
    ui.eq3_bands.argtypes = [C.POINTER(Preset), C.POINTER(C.c_double * 3)]
    data = tmp/'root/mnt/data'; data.mkdir(parents=True); slots = data/'peq-outputs'
    def state(gain, mode=EQ_3):
        s = State(); ui.eq_load(C.byref(s))
        ui.eq3_bands(C.byref(s.eq3), C.byref((C.c_double * 3)(gain, 0, 0))); s.mode, s.hold = mode, 0
        return s
    def setting(gain, mode=EQ_3): assert ui.eq_save(C.byref(state(gain, mode)))
    def playing():
        s = State(); assert ui.eq_load(C.byref(s)); return s.eq3.bands[0].gain, s.mode
    def slot(name):
        s = State(); assert ui.eq_load_from(str(slots/name).encode(), C.byref(s)); return s.eq3.bands[0].gain
    # The first output adopts what plays; nothing else is written.
    setting(1); ui.eq_output(b'3.5mm')
    assert playing() == (1, EQ_3) and sorted(p.name for p in slots.iterdir()) == ['owner']
    # A new output keeps what plays, and each edit stays with the output it was made on.
    setting(2); ui.eq_output(b'4.4mm'); assert playing() == (2, EQ_3) and slot('3.5mm') == 2
    setting(3); ui.eq_output(b'3.5mm'); assert playing() == (2, EQ_3) and slot('4.4mm') == 3
    ui.eq_output(b'4.4mm'); assert playing() == (3, EQ_3)
    # Off is remembered too, and the status bar's flag follows.
    ui.eq_output(b'3.5mm'); setting(2, EQ_OFF); ui.eq_output(b'4.4mm'); assert playing() == (3, EQ_3) and ui.shim_flag() == 1
    ui.eq_output(b'3.5mm'); assert playing() == (2, EQ_OFF) and ui.shim_flag() == 0 and ui.shim_eqflag() == 0
    # Same output: nothing moves.
    before = slot('4.4mm'); setting(4); ui.eq_output(b'3.5mm'); assert playing() == (4, EQ_3) and slot('4.4mm') == before
    ui.eq_output(b'4.4mm'); assert playing() == (3, EQ_3) and slot('3.5mm') == 4
    # Power lost with an unsaved edit: owner on disk still files it under the right output.
    setting(5); ui.check_boot(); ui.eq_output(b'3.5mm'); assert slot('4.4mm') == 5 and playing() == (4, EQ_3)
    # The comparison's hold never goes into a slot.
    s = state(6); s.hold = 1; assert ui.eq_save(C.byref(s)); ui.eq_output(b'usb')
    t = State(); assert ui.eq_load_from(str(slots/'3.5mm').encode(), C.byref(t)) and t.hold == 0
    # A slot that cannot be saved keeps the EQ and the owner, to try again; an unreadable one counts as new.
    (slots/'usb.tmp').mkdir(); setting(7); ui.eq_output(b'3.5mm'); assert playing() == (7, EQ_3) and not (slots/'usb').exists()
    (slots/'usb.tmp').rmdir(); (slots/'3.5mm').write_bytes(b'junk'); ui.eq_output(b'3.5mm'); assert playing() == (7, EQ_3) and slot('usb') == 7
    # Forgetting ends the following: what plays stays, and a next output with no slot adopts it.
    ui.eq_output_forget(); assert not (slots/'owner').exists(); setting(8); ui.eq_output(b'2A:00:00:00:00:00'); assert playing() == (8, EQ_3)
    # Turned on again where a slot exists, that output's EQ comes back and what played is filed nowhere.
    ui.eq_output_forget(); setting(9); ui.eq_output(b'usb'); assert playing() == (7, EQ_3) and slot('usb') == 7 and slot('4.4mm') != 9
    # EQ_DEVICES: past it a new headset is not remembered; one already remembered, and jacks, still are.
    good = (slots/'usb').read_bytes()
    for i in range(32): (slots/('%02X:00:00:00:00:00' % i)).write_bytes(good)
    ui.eq_output_forget(); ui.eq_output(b'28:00:00:00:00:00'); setting(9); ui.eq_output(b'29:00:00:00:00:00')
    assert not (slots/'28:00:00:00:00:00').exists() and playing() == (9, EQ_3)
    ui.eq_output(b'00:00:00:00:00:00'); assert not (slots/'29:00:00:00:00:00').exists()
    setting(11); ui.eq_output(b'3.5mm'); assert slot('00:00:00:00:00:00') == 11
    # Off to Off leaves the filter out of the chain, while the file still changes.
    ui.eq_output(b'4.4mm'); setting(1, EQ_OFF); ui.eq_output(b'3.5mm'); setting(2, EQ_OFF); chained = ui.shim_chained()
    ui.eq_output(b'4.4mm'); assert playing() == (1, EQ_OFF) and ui.shim_chained() == chained
    # The page says whose EQ it is, only with the setting on.
    ui.shim_title.restype = C.c_char_p; ui.eq_output(b'4.4mm'); ui.shim_open()
    assert b'EQ for' not in (ui.shim_title() or b''); ui.check_page(0)
    ui.shim_following(1); ui.shim_open(); assert ui.shim_title() == b'EQ for 4.4 mm', ui.shim_title()
    ui.shim_e3_key(1); assert ui.shim_title() != b'EQ for 4.4 mm', ui.shim_title(); ui.check_page(0)
    # Turned off, the output keeps its latest EQ; what's set while off is replaced when turned on.
    ui.eq_output(b'usb'); setting(3); ui.eq_output(b'3.5mm'); ui.eq_output(b'usb'); setting(5)
    ui.eq_output_forget(); assert slot('usb') == 5 and not (slots/'owner').exists() and playing() == (5, EQ_3)
    setting(6); ui.eq_output(b'usb'); assert playing() == (5, EQ_3)
    # An unreadable PEQ_ACTIVE isn't filed over a good slot, swapping or turning off.
    active = data/'peq-active'
    ui.eq_output(b'3.5mm'); before = slot('3.5mm'); good = active.read_bytes(); active.write_bytes(b'junk')
    ui.eq_output(b'4.4mm'); assert slot('3.5mm') == before
    active.write_bytes(b'junk'); before = slot('4.4mm'); ui.eq_output_forget(); assert slot('4.4mm') == before
    active.write_bytes(good); ui.eq_output(b'3.5mm')
    # The page follows a swap, open or covered: unsaved sliders go to the output they were set on, the
    # new output's gains and the caption come up, and unapplied Advanced edits stay in the draft.
    setting(2); ui.eq_output(b'usb'); setting(4); ui.eq_output(b'3.5mm'); assert playing() == (2, EQ_3)
    ui.shim_open(); assert ui.shim_title() == b'EQ for 3.5 mm'
    ui.check_slider.argtypes = ui.check_draft.argtypes = [C.c_double]
    ui.check_gain.restype = ui.check_balance.restype = C.c_double
    ui.check_slider(1); ui.check_draft(1.5); ui.eq_output(b'usb')
    assert slot('3.5mm') == 1 and playing() == (4, EQ_3) and ui.check_gain() == 4 and ui.check_balance() == 1.5
    ui.shim_run(); assert ui.shim_title() == b'EQ for USB', ui.shim_title()
    # A keyboard's up: its render would close it, so the swap waits, and nothing moves.
    setting(3); ui.check_edit(1); ui.eq_output(b'3.5mm'); assert playing() == (3, EQ_3) and slot('usb') == 4
    ui.check_edit(0); ui.eq_output(b'3.5mm'); assert playing() == (1, EQ_3) and slot('usb') == 3
    ui.check_page(0)
    print('EQ per Output: each output keeps its own EQ, off too; open page, turning off, power loss, full slots')


def eq3_check(lib, tmp):
    """3EQ's filters on the shared engine, and the one state record PEQ and 3EQ share."""
    def eq3(low, mid, high):
        p = Preset(); lib.eq3_bands(C.byref(p), C.byref((C.c_double * 3)(low, mid, high))); return p
    def db(p, f, rate=48000):
        e = Engine(); assert lib.peq_compile(C.byref(p), rate, C.byref(e)); return 20*math.log10(response(e, rate, f))
    p = eq3(6, -6, 6)
    assert [(b.enabled, b.type, b.frequency, b.q) for b in p.bands[:3]] == [(1, 1, 155, .707), (1, 0, 900, .707), (1, 2, 5000, .707)]
    assert p.count == 3 and p.bypass == 0 and p.preamp == 0 and lib.peq_valid(C.byref(p))
    assert eq3(0, 6, 0).bands[1].frequency == eq3(0, 0, 0).bands[1].frequency == 1750  # Mid boosts higher than it cuts
    # Shelves reach their gain at the ends and leave the other end alone; Mid peaks at its own frequency.
    for g in (-6, -0.5, 0.5, 6):
        assert abs(db(eq3(g, 0, 0), 20) - g) < .15 and abs(db(eq3(g, 0, 0), 20000)) < .01
        assert abs(db(eq3(0, 0, g), 20000) - g) < .15 and abs(db(eq3(0, 0, g), 20)) < .01
        f = 900 if g < 0 else 1750
        assert abs(db(eq3(0, g, 0), f) - g) < 1e-7 and abs(db(eq3(0, g, 0), 20)) < .01
        grid = [20 * 1000 ** (k / 400) for k in range(401)]
        peak = max(grid, key=lambda x: g * db(eq3(0, g, 0), x))
        assert abs(math.log2(peak / f)) < .05, (g, peak)
    # Flat is identity: no band runs, and the PCM passes unchanged while 3EQ is on.
    e = Engine(); assert lib.peq_compile(C.byref(eq3(0, 0, 0)), 48000, C.byref(e)) and e.used == 0 and not e.bypass
    d = DSP(); lib.peq_reset(C.byref(d), 48000, 2, C.byref(eq3(0, 0, 0)))
    signal = [0.7*math.sin(i*.031) for i in range(4000)]
    assert process(lib, d, signal, 2) == list((C.c_float * len(signal))(*signal))
    # Finite, stable coefficients at every supported rate; a shelf above Nyquist is skipped.
    for rate in (8000, 11025, 22050, 44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000):
        for gains in ((6, -6, 6), (-6, 6, -6)):
            e = Engine(); assert lib.peq_compile(C.byref(eq3(*gains)), rate, C.byref(e))
            for c in e.c:
                assert all(math.isfinite(getattr(c, k)) for k in ('b0', 'b1', 'b2', 'a1', 'a2'))
                assert abs(c.a2) < 1 and 1+c.a1+c.a2 > 0 and 1-c.a1+c.a2 > 0
        assert (e.c[2].b0, e.c[2].a1) == ((1, 0) if rate <= 10000 else (e.c[2].b0, e.c[2].a1))
    # Mid crossing zero changes frequency through the engine's 20 ms crossfade: no step in the output.
    d = DSP(); lib.peq_reset(C.byref(d), 48000, 1, C.byref(eq3(0, -6, 0)))
    tone = [0.25*math.sin(2*math.pi*1300*i/48000) for i in range(9600)]
    out = process(lib, d, tone[:4800])
    assert lib.peq_update(C.byref(d), C.byref(eq3(0, 6, 0)))
    out += process(lib, d, tone[4800:])
    step = max(abs(a - b) for a, b in zip(out[1:], out))
    assert step < 2.2 * 0.25 * 2 * math.pi * 1300 / 48000, step  # at most twice the tone's own slope
    # The state: one Q2PEQ03 record. None yet: Off, PEQ's defaults, 3EQ flat.
    active, s = tmp/'root/mnt/data/peq-active', State()
    active.parent.mkdir(parents=True, exist_ok=True)
    if active.exists(): active.unlink()
    assert not lib.eq_load(C.byref(s)) and (s.mode, s.hold) == (EQ_OFF, 0) and s.peq.bypass == 1
    assert bytes(s.eq3) == bytes(eq3(0, 0, 0))
    # Upgrade: a Q2PEQ02 (or 01) preset keeps its bands, on unless it was bypassed; 3EQ starts flat and off.
    q = parse(lib, 'Preamp: -3 dB\nFilter: ON PK Fc 1000 Hz Gain 3 dB Q 1')
    for bypass, mode in ((0, EQ_PEQ), (1, EQ_OFF)):
        q.bypass = bypass; assert lib.peq_save(bytes(active), C.byref(q), 1) == 1
        assert lib.eq_load(C.byref(s)) and s.mode == mode and bytes(s.peq) == bytes(q) and bytes(s.eq3) == bytes(eq3(0, 0, 0))
    active.write_bytes(b'Q2PEQ01\0' + bytes(q)[:8 + 10 * 32 + 8])
    assert lib.eq_load(C.byref(s)) and s.mode == EQ_OFF and s.peq.count == 1
    # Saved whole, read back as saved; the effective preset follows the mode.
    s.eq3 = eq3(3, -2, 1); s.eq3.preamp = -3; s.mode = EQ_3
    assert lib.eq_save(C.byref(s)) and active.read_bytes()[:8] == b'Q2PEQ03\0' and len(active.read_bytes()) == 8 + C.sizeof(State)
    t, e = State(), Preset()
    assert lib.eq_load(C.byref(t)) and bytes(t) == bytes(s)
    assert lib.peq_load_active(C.byref(e)) and bytes(e) == bytes(s.eq3)
    for mode, hold, want in ((EQ_PEQ, 0, s.peq), (EQ_OFF, 0, s.peq), (EQ_OFF, 1, None)):
        t.mode, t.hold = mode, hold; lib.eq_effective(C.byref(t), C.byref(e))
        if want is None:  # 3EQ's Off on its page: the preamp alone, no bands
            assert (e.bypass, e.count, e.preamp, e.balance) == (0, 0, -3, 0)
        else:
            assert e.bypass == (mode == EQ_OFF) and bytes(e.bands) == bytes(want.bands) and e.preamp == want.preamp
    # A corrupt, truncated or overlong record reads as no state; a failed write keeps the last one.
    good = active.read_bytes()
    for bad in (good[:-1], good + b'\0', b'Q2PEQ09' + good[7:], good[:8] + b'\7' + good[9:], b''):
        active.write_bytes(bad); assert not lib.eq_load(C.byref(t)) and t.mode == EQ_OFF and t.peq.bypass == 1
    active.write_bytes(good)
    (active.parent/'peq-active.tmp').mkdir()
    s.mode = EQ_PEQ; assert not lib.eq_save(C.byref(s)) and active.read_bytes() == good
    (active.parent/'peq-active.tmp').rmdir()
    s.mode = 3; assert not lib.eq_save(C.byref(s)) and active.read_bytes() == good  # never an invalid record
    active.unlink()
    print('3EQ: filters, asymmetric Mid, identity, rates, smooth updates, state upgrade, effective preset, corrupt and failed writes passed.')

def eq3_captures(tmp, out, font):
    """EQ's Simple tab in the iPod build's two themes, as e3_paint and tabs_paint draw it (rectangles exact, captions set in the
    stock font at their sizes, centred in their boxes): illustrations for review, not AWTK captures."""
    from ipod import imagemagick
    (tmp/'shim.h').write_text(SHIM_H)
    (tmp/'shim.c').write_text('#include "peq.h"\n' + SHIM)
    ui = compile_host(tmp, 'peq_ui_ipod.so', ROOT/'patch/peq_ui.c', ROOT/'patch/peq.c', tmp/'shim.c',
                      '-I', ROOT/'patch', '-include', tmp/'shim.h')
    ui.shim_e3_paint.restype = C.POINTER(C.c_uint32 * (290 * 375))
    ui.shim_text.restype = C.c_char_p
    (tmp/'root/mnt/data').mkdir(parents=True)
    def shot(name):
        rgba = bytes(ui.shim_e3_paint().contents)
        args = ['-size', '375x290', '-depth', '8', 'rgba:-']
        for i in range(ui.shim_texts()):
            r, px, color = (C.c_int * 4)(), C.c_uint(), C.c_uint()
            text, c = ui.shim_text(i, r, C.byref(px), C.byref(color)).decode(), color.value
            args += ['(', '-size', f'{r[2]}x{r[3]}', 'xc:none', '-font', str(font), '-pointsize', str(px.value),
                     '-fill', f'#{c & 255:02x}{c >> 8 & 255:02x}{c >> 16 & 255:02x}', '-gravity', 'center',
                     '-annotate', '+0+0', text, ')', '-gravity', 'NorthWest', '-geometry', f'+{r[0]}+{r[1]}', '-composite']
        (out/f'3eq-{name}.png').write_bytes(imagemagick(*args, '-alpha', 'off', 'png:-', data=rgba))
    PREV, NEXT, CENTRE = range(3)
    for classic, theme in ((1, 'classic'), (0, 'minimal')):
        ui.shim_classic(classic)
        (tmp/'root/mnt/data/peq-active').unlink(missing_ok=True)
        ui.peq_attach()  # EQ off, the flag clear, 3EQ flat
        ui.shim_open()
        keys = lambda *k: [ui.shim_e3_key(x) for x in k]
        keys(CENTRE, *[NEXT] * 6, CENTRE, NEXT, CENTRE, *[PREV] * 4, CENTRE, NEXT, CENTRE, *[NEXT] * 8, CENTRE, PREV, PREV)
        shot(f'{theme}-off')  # Low +3, Mid -2, High +4; Low selected; 3EQ off
        keys(PREV, PREV, PREV, CENTRE, *[NEXT] * 4, CENTRE, PREV)
        shot(f'{theme}-on-adjusting')  # 3EQ on, Mid being turned to -2.5 dB
        keys(CENTRE, PREV, PREV)
        shot(f'{theme}-on-reset-selected')
        keys(PREV)
        shot(f'{theme}-on-presets-selected')
        keys(PREV, PREV)
        shot(f'{theme}-tabs-selected')
        keys(NEXT, NEXT, CENTRE); ui.shim_run(); assert ui.shim_click(b'Rock', 1)
        shot(f'{theme}-preset')  # Rock picked from Presets: PEQ plays, the sliders dimmed
        ui.shim_close()

def eq3_editor_check(lib, ui, tmp):
    """3EQ's page through its real keys, touch and timers, against the state PEQ shares."""
    active = tmp/'root/mnt/data/peq-active'
    ui.shim_e3_title.restype = C.c_char_p
    title = lambda: ui.shim_e3_title().decode()
    PREV, NEXT, CENTRE = range(3)
    def state():
        s = State(); assert lib.eq_load(C.byref(s)); return s
    def gains(s=None): return [b.gain for b in (s or state()).eq3.bands[:3]]
    def keys(*k):
        for x in k: assert ui.shim_e3_key(x)
    # PEQ playing; opening 3EQ changes nothing.
    ui.shim_close(); ui.shim_open(); assert ui.shim_tab_touch(300)
    if ui.shim_flag() == 0: assert ui.shim_click(b'Enabled Off', 1)
    ui.shim_close(); assert ui.shim_open() == 0 and ui.shim_click(b'Enabled', 2)  # reopens on the tab it was last on
    assert ui.shim_tab_touch(50); ui.shim_close()  # back to Simple, where the page opens after a boot
    before = active.read_bytes(); peq = bytes(state().peq)
    assert state().mode == EQ_PEQ and ui.shim_flag() == 1
    assert ui.shim_open() == 0 and title() == '' and active.read_bytes() == before
    # The wheel picks Mid (from Low) and Centre takes it: over a playing PEQ, 3EQ takes over at once
    # and PEQ's preset is kept. The wheel turns it in 0.5 dB steps: one save timer for the run, and
    # nothing written until it fires.
    keys(NEXT, CENTRE); s = state()
    assert s.mode == EQ_3 and bytes(s.peq) == peq and ui.shim_flag() == 1
    before, timers = active.read_bytes(), ui.shim_timers()
    keys(NEXT, NEXT, NEXT, NEXT)
    assert ui.shim_timers() == timers + 1 and active.read_bytes() == before and ui.shim_pending()
    ui.shim_run(); s = state()
    assert gains(s) == [0, 2, 0] and s.eq3.bands[1].frequency == 1750 and s.mode == EQ_3 and bytes(s.peq) == peq
    assert abs(s.eq3.preamp + 2) < .05 and ui.shim_flag() == 1  # headroom for the boost
    # Below zero Mid moves to 900 Hz; Centre ends the adjustment and saves at once.
    keys(*[PREV] * 7); assert gains() == [0, 2, 0]
    keys(CENTRE); s = state(); assert not ui.shim_pending() and gains(s) == [0, -1.5, 0] and s.eq3.bands[1].frequency == 900
    assert s.eq3.preamp == 0  # cuts need no headroom
    keys(NEXT); assert gains() == [0, -1.5, 0]  # the wheel moves the selection again: High
    # Return ends the adjustment without leaving; the limits hold.
    backs = ui.shim_backs(); keys(CENTRE, *[NEXT] * 20); ui.shim_e3_return()
    assert gains() == [0, -1.5, 6] and ui.shim_backs() == backs and title() == ''
    # The switch, from High past R and Presets: 3EQ is on, PEQ off and kept; the indicator stays on.
    keys(*[PREV] * 5)
    s = state(); assert s.mode == EQ_3 and bytes(s.peq) == peq and ui.shim_flag() == 1 and title() == ''
    e = Preset(); assert lib.peq_load_active(C.byref(e)) and bytes(e) == bytes(s.eq3) and e.bypass == 0
    # While on, adjustments are heard as they are saved (here at the Centre that ends one).
    keys(NEXT, NEXT, NEXT, CENTRE, NEXT, CENTRE); assert gains() == [0.5, -1.5, 6] and state().mode == EQ_3
    # Off from here keeps the 3EQ's preamp playing until the page closes; the indicator goes off.
    keys(PREV, PREV, PREV, CENTRE); s = state()
    assert (s.mode, s.hold) == (EQ_OFF, 1) and ui.shim_flag() == 0 and ui.shim_eqflag() == 0
    assert lib.peq_load_active(C.byref(e)) and (e.bypass, e.count) == (0, 0) and e.preamp == s.eq3.preamp < 0
    keys(CENTRE); s = state(); assert (s.mode, s.hold) == (EQ_3, 0) and ui.shim_flag() == 1 and ui.shim_eqflag() == 1
    # Reset (R, past Presets) zeroes the gains and keeps the mode.
    keys(NEXT, NEXT, CENTRE); s = state(); assert gains(s) == [0, 0, 0] and s.mode == EQ_3 and s.eq3.preamp == 0
    # Touch: a press on a slider takes it and sets the gain under the finger; the drag follows in
    # 0.5 dB steps; lifting saves. The page is 290 high: travel 138..230, 0 dB at 184.
    assert ui.shim_e3_touch(0x100, 62, 138) == 0 and ui.shim_e3_touch(0x102, 62, 100) == 0
    assert gains() == [0, 0, 0] and ui.shim_pending()
    ui.shim_e3_touch(0x102, 187, 176); ui.shim_e3_touch(0x104, 187, 176)  # the press chose Low; x no longer matters
    assert gains() == [1, 0, 0] and not ui.shim_pending()
    ui.shim_e3_touch(0x100, 312, 230); ui.shim_e3_touch(0x104, 312, 230); assert gains() == [1, 0, -6]
    ui.shim_e3_touch(0x102, 312, 138); assert gains() == [1, 0, -6]  # no drag after the lift
    ui.shim_e3_touch(0x100, 340, 70); assert gains() == [0, 0, 0]  # Reset
    ui.shim_e3_touch(0x100, 50, 70); assert state().mode == EQ_OFF  # the switch
    ui.shim_e3_touch(0x100, 50, 70); assert state().mode == EQ_3
    # A failed save says so and keeps the last good record; the next one writes the pending gains.
    good = active.read_bytes(); (active.parent/'peq-active.tmp').mkdir()
    keys(NEXT, NEXT, NEXT, CENTRE, NEXT, CENTRE)
    assert title() == 'Save failed; EQ unchanged' and active.read_bytes() == good
    ui.shim_tab_touch(300)
    assert title() == 'Save failed; EQ unchanged' and active.read_bytes() == good
    (active.parent/'peq-active.tmp').rmdir()
    keys(CENTRE, CENTRE); assert gains() == [0.5, 0, 0] and title() == ''
    # Return leaves; leaving with Off held lets the preamp go.
    keys(PREV, PREV, PREV, CENTRE); assert state().hold == 1
    backs = ui.shim_backs(); ui.shim_e3_return(); assert ui.shim_backs() == backs + 1
    ui.shim_close(); s = state(); assert (s.mode, s.hold) == (EQ_OFF, 0)
    assert lib.peq_load_active(C.byref(e)) and e.bypass == 1 and ui.shim_flag() == 0
    # PEQ's switch selects PEQ again; the 3EQ settings stay.
    ui.shim_open(); assert ui.shim_tab_touch(300) and ui.shim_click(b'Enabled Off', 1); s = state()
    assert s.mode == EQ_PEQ and bytes(s.peq) == peq and gains(s) == [0.5, 0, 0] and ui.shim_flag() == 1
    assert ui.shim_tab_touch(50); ui.shim_close()
    ui.shim_open(); assert ui.shim_e3_touch(0x100, 50, 70) == 0 and (state().mode, state().hold) == (EQ_OFF, 0)  # shown on: off
    assert ui.shim_e3_touch(0x100, 50, 70) == 0 and state().mode == EQ_3  # and back
    ui.shim_close(); assert state().mode == EQ_3 and ui.shim_flag() == 1
    # The tabs: the wheel reaches the bar above Simple's switch, Centre opens Advanced with the wheel
    # still on the bar; past it the list's first row, and back. Neither tab changes what plays.
    before = active.read_bytes()
    ui.shim_open(); keys(*[PREV] * 4, CENTRE); ui.shim_run()
    assert ui.shim_click(b'Enabled Off', 2) and ui.shim_selection() == -1 and title() == ''
    keys(NEXT); assert ui.shim_selection() == 0
    assert not ui.shim_e3_key(NEXT)  # the list's own
    keys(PREV); assert ui.shim_selection() == -1
    keys(CENTRE); ui.shim_run(); assert not ui.shim_click(b'Enabled', 2)  # Simple: no list
    keys(NEXT, CENTRE); assert state().mode == EQ_OFF; keys(CENTRE)  # the switch, from the bar
    assert active.read_bytes() == before and state().mode == EQ_3
    ui.shim_close()
    # Restarting with the Simple page still open must not keep its temporary Off attenuation.
    before = active.read_bytes(); ui.peq_boot(); assert active.read_bytes() == before  # 3EQ stays on
    ui.shim_open(); ui.shim_e3_touch(0x100, 50, 70)
    s = state(); assert (s.mode, s.hold) == (EQ_OFF, 1) and s.eq3.preamp < 0
    ui.peq_stock_eq(1); assert state().hold == 1  # live player updates keep the comparison
    before = active.read_bytes(); (active.parent/'peq-active.tmp').mkdir()
    ui.peq_boot(); assert active.read_bytes() == before  # a failed reset preserves the good state
    (active.parent/'peq-active.tmp').rmdir()
    ui.peq_boot(); after = state()
    assert (after.mode, after.hold) == (EQ_OFF, 0)
    assert bytes(after.peq) == bytes(s.peq) and bytes(after.eq3) == bytes(s.eq3)
    assert lib.peq_load_active(C.byref(e)) and e.bypass == 1
    ui.shim_close()
    after.mode = EQ_PEQ; assert lib.eq_save(C.byref(after))
    before = active.read_bytes(); ui.peq_boot(); assert active.read_bytes() == before  # PEQ stays on
    # Simple's Presets, between the switch and R: saved files above the stock presets, Return back to Simple.
    # A pick plays at once as PEQ, 3EQ off and its gains kept; the switch shows it on under its name and
    # the sliders dim. A slider then turns 3EQ back on, PEQ's preset kept; the switch over a playing
    # PEQ turns the EQ off, holding nothing. Leaving from Presets reopens on Simple.
    ui.shim_text.restype = C.c_char_p
    def label(i=1):
        ui.shim_e3_paint(); r, px, c = (C.c_int * 4)(), C.c_uint(), C.c_uint()
        return [ui.shim_text(i, r, C.byref(px), C.byref(c)).decode('latin-1') for i in range(ui.shim_texts())][i]  # code points < 256, a byte each
    simple = lambda: not ui.shim_click(b'Enabled', 2) and not ui.shim_click(b'Rock', 2)  # no list
    eq3 = gains(); after.mode = EQ_3; assert lib.eq_save(C.byref(after)); before = active.read_bytes()
    ui.shim_open(); assert label() == 'Presets'
    keys(PREV, PREV, CENTRE); ui.shim_run(); assert ui.shim_click(b'Rock', 2) and not ui.shim_click(b'Stock presets', 2)
    assert 0 <= ui.shim_row_y(b'Batch 0000.peq') < ui.shim_row_y(b'Pop')
    ui.shim_return(); assert simple() and active.read_bytes() == before
    keys(CENTRE); ui.shim_run(); assert ui.shim_click(b'Next page', 1) and ui.shim_click(b'Batch 0128.peq', 1)
    assert simple() and state().mode == EQ_PEQ and label(0) == 'Batch 0128' and gains() == eq3
    keys(CENTRE); ui.shim_run(); assert ui.shim_click(b'Rock', 1)
    s = state(); assert simple() and (s.mode, s.hold) == (EQ_PEQ, 0) and s.peq.bands[0].gain == -2
    assert gains(s) == eq3 and ui.shim_flag() == 1 and label(0) == 'Rock' and label() == 'Presets' and title() == ''
    keys(NEXT, NEXT, CENTRE); s = state()  # Low
    assert s.mode == EQ_3 and s.peq.bands[0].gain == -2 and label(0) == 'Enabled: On'
    keys(CENTRE, PREV, PREV, CENTRE); ui.shim_run(); assert ui.shim_click(b'Classical', 1) and label(0) == 'Classical'
    ui.shim_e3_touch(0x100, 50, 70); s = state()  # the switch
    assert (s.mode, s.hold) == (EQ_OFF, 0) and label(0) == 'Enabled: Off' and ui.shim_flag() == 0
    ui.shim_e3_touch(0x100, 230, 70); ui.shim_run(); assert ui.shim_click(b'Rock', 2)  # a tap on Presets
    ui.shim_close(); ui.shim_open(); assert simple(); ui.shim_close()
    # A saved preset applied in Advanced: the switch's name cut on a character boundary (byte 12 is ä's second).
    presets = active.parent/'peq-presets'
    for f in presets.glob('Batch *.peq'): f.unlink()
    assert lib.peq_save(bytes(presets/'Kopfhörerbässe.peq'), C.byref(state().peq), 1) == 1
    ui.shim_open(); assert ui.shim_tab_touch(300)
    assert ui.shim_click(b'Presets', 1) and ui.shim_click('Kopfhörerbässe.peq'.encode(), 1) and ui.shim_click(b'Apply changes', 1)
    assert ui.shim_click(b'Enabled Off', 1) and state().mode == EQ_PEQ and ui.shim_tab_touch(50)
    assert label(0) == 'Kopfhörerb'; ui.shim_close()
    print('EQ Simple tab: entry without change, tabs, wheel and touch adjustment, coalesced saves, switch, held Off, reset, failed save and indicator passed.')

# Drives patch/peq_player.c the way hciplayer's af chain does. Built 32-bit like the device,
# so the file's ABI asserts hold; checked against the shared DSP driven directly.
PLAYER = (HERE/'host_c/peq_player.inc').read_text()

class Xfeed(C.Structure):  # crossfeed.c's xfeed_dsp, as peq.h lays it out
    _fields_ = [('rate', C.c_int), ('to', C.c_int), ('ramp', C.c_int), ('on', C.c_int),
                ('c', C.c_double * 5), ('to_c', C.c_double * 5), ('from_c', C.c_double * 5),
                ('lo', C.c_double * 2), ('hi', C.c_double * 2), ('prev', C.c_double * 2),
                ('peak', C.c_float), ('release', C.c_float), ('mix', C.c_float), ('start', C.c_float),
                ('goal', C.c_float), ('recent', C.c_float), ('hold', C.c_int)]

def crossfeed_check(tmp):
    """crossfeed.c (bs2b): Off is bit-exact, a settled level is bs2b's impulse response, a level change or Mono Audio's
    switch is a slide with no jump, carry holds the whole filter, every rate 8-384 kHz is stable, and a NaN burst does not
    poison the state."""
    so = compile_host(tmp, 'crossfeed.so', ROOT/'patch/crossfeed.c')
    so.xfeed_reset.argtypes = [C.POINTER(Xfeed), C.c_int]
    so.xfeed_run.argtypes = [C.POINTER(Xfeed), C.POINTER(C.c_float), C.c_uint, C.c_int, C.c_void_p]
    class Output(C.Structure):
        _fields_ = [('dry', C.c_void_p), ('smart', C.c_int), ('left', C.c_int), ('cut', C.c_float)]
    solo = C.byref(Output())
    def reset(rate):
        d = Xfeed(); so.xfeed_reset(C.byref(d), rate); return d
    def run(d, values, want):  # interleaved stereo in, out
        buf = (C.c_float * len(values))(*values)
        so.xfeed_run(C.byref(d), buf, len(values) // 2, want, solo)
        return list(buf)
    def bs2b(level, rate, values):  # bs2b's own arithmetic (libbs2b 3.1.0, as M1+'s stereo.c), from zero memory
        fc, feed = {1: (650, 9.5), 2: (700, 6.0), 3: (700, 4.5)}[level]
        gb_lo, gb_hi = feed * -5 / 6 - 3, feed / 6 - 3
        g_lo, g_hi = 10 ** (gb_lo / 20), 1 - 10 ** (gb_hi / 20)
        fc_hi = fc * 2 ** (gb_lo / 12) * g_hi ** -0.50171665943996
        x_lo, x_hi = math.exp(-2 * math.pi * fc / rate), math.exp(-2 * math.pi * fc_hi / rate)
        a0lo, a0hi, gain = g_lo * (1 - x_lo), 1 - g_hi * (1 - x_hi), 1 / (1 - g_hi + g_lo)
        lo, hi, px, out = [0.0, 0.0], [0.0, 0.0], [0.0, 0.0], []
        for n in range(0, len(values), 2):
            l, r = values[n], values[n + 1]
            lo = [a0lo * l + x_lo * lo[0], a0lo * r + x_lo * lo[1]]
            hi = [a0hi * l - x_hi * px[0] + x_hi * hi[0], a0hi * r - x_hi * px[1] + x_hi * hi[1]]
            px = [l, r]
            out += [(hi[0] + lo[1]) * gain, (hi[1] + lo[0]) * gain]
        return out
    rng = random.Random(7)
    noise = [rng.uniform(-0.9, 0.9) for _ in range(2 * 4800)]
    f32 = lambda values: [C.c_float(v).value for v in values]
    # Off, and a level's slide to Off, leave the block as it was: bit for bit once settled
    d = reset(48000)
    assert run(d, noise, 0) == f32(noise) and not d.on
    run(d, noise, 2); assert run(d, noise, 0)[-2 * 100:] == f32(noise)[-2 * 100:] and not d.on
    rest = lambda d: not any((*d.lo, *d.hi, *d.prev))
    assert rest(d)  # and nothing remembered for the next time it is on
    # Reaching Off partway through a block must also leave signed zeros and NaNs alone.
    run(d, noise, 2)
    tail = (C.c_uint32 * 1924)(*([0] * 1918 + [0x80000000, 0x7fc00001] * 3))
    so.xfeed_run(C.byref(d), C.cast(tail, C.POINTER(C.c_float)), 962, 0, solo)
    assert tail[1918:] == [0x80000000, 0x7fc00001] * 3 and rest(d)
    for level in (-1, 4): assert run(d, noise, level) == f32(noise)
    for rate in (7999, 384001): assert run(reset(rate), noise, 2) == f32(noise)
    # Decay between state flushes must not produce subnormal float samples.
    for level in (1, 2, 3):
        tail = run(reset(48000), [.1, 0] + [0.0]*2046, level)
        assert any(tail[2:]) and all(x == 0 or abs(x) >= 2**-126 for x in tail)
    # The audible contribution, including the bass, reaches half at 10 ms
    # in both directions. Interpolating a pole from zero barely got there at 20 ms.
    for rate in (8000, 44100, 48000, 192000, 384000):
        n = rate // 50
        left = [.25, 0.] * n
        wet = bs2b(2, rate, left)[1::2]
        d = reset(rate)
        up = run(d, left, 2)[1::2]
        down = run(d, left, 0)[1::2]
        for i in range(n):
            t = (i + 1) / n
            w = t * t * (3 - 2 * t)
            assert abs(up[i] - wet[i] * w) < 1e-6, (rate, i)
            assert abs(down[i] - wet[-1] * (1 - w)) < 1e-6, (rate, i)
        # Reverse halfway from the current mix and settle on untouched stereo.
        half = run(d, left[:n], 2)[-1]
        back = run(d, left, 0)
        assert abs(back[1] - half) < .0001 and back[-2:] == left[-2:]
    # a settled level is bs2b's impulse response from rest (the slide ends in 20 ms: silence first)
    for level in (1, 2, 3):
        d = reset(48000)
        run(d, [0.0] * 2 * 4800, level)
        impulse = [1.0, 0.0] + [0.0] * (2 * 1999)
        got, want = run(d, impulse, level), bs2b(level, 48000, impulse)
        assert max(abs(g - w) for g, w in zip(got, want)) < 1e-6, level
        # and each channel is, with a sound of its own in both
        d = reset(48000)
        run(d, [0.0] * 2 * 4800, level)
        assert max(abs(g - w) for g, w in zip(run(d, noise, level), bs2b(level, 48000, noise))) < 1e-6, level
        # A reversal on the left adds its high-pass overshoot to the other ear's bass.
        hot = [-1., 1.] * 4800 + [1., 1.]
        l, r = bs2b(level, 48000, hot)[-2:]
        d = reset(48000)
        left, right = run(d, hot, level)[-2:]
        assert l > 1 and .99999 < left <= 1 and abs(right - r/l) < 1e-6
        assert run(d, noise, 0)[2*960:] == f32(noise)[2*960:]
        # Switched on or off while the song is over full scale, the cut comes and goes with the slide. A change of level
        # keeps it, and a song within full scale never leaves it.
        d, loud = reset(48000), [1.25, .625] * 2000
        parts = [run(d, loud, want) for want in (level, level % 3 + 1, 0)]
        right = [.625] + [v for part in parts for v in part[1::2]]
        assert max(abs(b - a) for a, b in zip(right, right[1:])) < .005 and parts[2][-2:] == [1.25, .625]
        assert max(parts[0][2*960:]) <= 1 and max(parts[1]) <= 1
        d = reset(48000)
        assert max(abs(v) for want in (level, 0) for v in run(d, [-1., 1.] * 1200 + [1., 1.] * 1200, want)) <= 1
    # a level change or Mono Audio's switch is a slide: no step beyond what bs2b's steady output steps by
    sine = [0.5 * math.sin(2 * math.pi * 1000 * n / 48000) for n in range(4 * 9600)]
    stereo = [v for v in sine for _ in (0, 1)]
    steady = max(max(abs(b - a) for a, b in zip(ref, ref[1:])) for ref in (bs2b(lv, 48000, stereo)[0::2] for lv in (1, 2, 3)))
    d, out, at = reset(48000), [], 0
    for want, frames in ((0, 9600), (1, 9600), (3, 9600), (0, 9600)):
        out += run(d, stereo[2 * at:2 * (at + frames)], want); at += frames
    left = out[0::2]
    assert max(abs(b - a) for a, b in zip(left, left[1:])) < 1.05 * max(steady, 0.0654), 'a jump'
    # a carried filter, cut mid-slide, gives the same samples as one run
    one = reset(48000); whole = run(one, noise, 1)
    first = reset(48000); head = run(first, noise[:600], 1)
    second = Xfeed(); C.memmove(C.byref(second), C.byref(first), C.sizeof(Xfeed))
    assert head + run(second, noise[600:], 1) == whole
    # every rate 8-384 kHz: finite, bounded; then a NaN and inf burst is gone after a second of silence
    for rate in (8000, 11025, 22050, 32000, 44100, 88200, 96000, 192000, 384000):
        d = reset(rate)
        rng = random.Random(rate)
        body = [rng.uniform(-0.9, 0.9) for _ in range(2 * 1000)]
        out = run(d, body, 3)
        assert all(math.isfinite(v) for v in out) and max(abs(v) for v in out) < 4, rate
        poison = [math.nan, math.inf, -math.inf, math.nan] * 8
        assert all(math.isfinite(v) for v in run(d, poison, 3)), rate
        tail = run(d, [0.0] * (2 * rate), 3)
        assert all(v == 0 for v in tail[-2 * 1000:]), rate
        assert rest(d), rate  # not a tail of denormals
    print('crossfeed: Off bit-exact, bs2b impulse response, slide with no jump, carry, 8-384 kHz and a NaN burst')


class Night(C.Structure):  # night_listening.c's night_dsp, as peq.h lays it out
    _fields_ = [('heard', C.c_double), ('lift', C.c_double), ('room', C.c_double), ('gain', C.c_float), ('on', C.c_int),
                ('sum', C.c_double), ('cap', C.c_float), ('used', C.c_uint)]

def width_tail_check(tmp):
    """Smart Width's filter must not decay into denormals when a song stops: a MIPS FPU traps on each. Built apart from
    the player's test, whose x87 registers would hold them without a sign."""
    harness = tmp/'width_tail.c'
    harness.write_text(r"""
#include <fenv.h>
#include <math.h>
#include "peq.h"
unsigned surround_run(stereo_dsp *d, float *a, unsigned frames, int level, stereo_output *out) {
    (void)d, (void)a, (void)frames, (void)level, (void)out;
    return 0;
}
int room_controls(stereo_dsp *d, int on, float width, int automatic, int dynamics) {
    (void)d, (void)on, (void)width, (void)automatic, (void)dynamics;
    return 0;
}
void room_cancel(stereo_dsp *d) { d->request = 0; }
float after_auto(int mode) {
    stereo_dsp d;
    stereo_reset(&d, 48000);
    float a[2 * 960];
    for (int n = 0; n < 20; ++n) {
        for (int i = 0; i < 2 * 960; ++i) a[i] = .08f;
        if (n == 12) a[0] = a[1] = .14f;
        stereo_run(&d, a, 960, DYNAMICS_AUTO << DYNAMICS_SHIFT);
    }
    float hit[2 * 96] = { 0 };
    hit[190] = hit[191] = .5f;
    stereo_run(&d, hit, 96, mode << DYNAMICS_SHIFT);
    return hit[190];
}
int preview_width(float *a, int frames, int at, int before, int after) {
    stereo_dsp d;
    stereo_reset(&d, 48000);
    feclearexcept(FE_UNDERFLOW);
    stereo_run(&d, a, at, WIDTH_SMART | (before << WIDTH_SHIFT));
    stereo_run(&d, a + 2 * at, frames - at, WIDTH_SMART | (after << WIDTH_SHIFT));
    return fetestexcept(FE_UNDERFLOW);
}
int underflows(int rate, int read, float rest, int dynamics, int room, int width) {
    static float a[2 * 3840];
    int bad = 0;
    stereo_dsp d;
    stereo_reset(&d, rate);
    for (int at = 0; at < 2 * rate; at += read) {
        for (int i = 0; i < read; ++i) {
            float t = .05f * (at + i);
            a[2 * i] = at + i < rate / 2 ? .3f * sinf(t) : rest;
            a[2 * i + 1] = at + i < rate / 2 ? .3f * sinf(t + 1) : -.5f * rest;
        }
        feclearexcept(FE_UNDERFLOW);
        int flags = room ? FEED_SURROUND | (ROOM_SPATIAL << ROOM_SHIFT) : 0;
        stereo_run(&d, a, read, flags | WIDTH_SMART | (width << WIDTH_SHIFT) | (dynamics << DYNAMICS_SHIFT));
        bad += !!fetestexcept(FE_UNDERFLOW);
    }
    return bad;
}
""")
    lib = compile_host(tmp, 'width_tail.so', harness, ROOT/'patch/stereo.c', ROOT/'patch/crossfeed.c', '-I', ROOT/'patch')
    # Auto gave the soft tap full lift. A louder hit 2 ms into the 20 ms
    # slide still needs Auto's current headroom on 90% of the mix.
    lib.after_auto.restype = C.c_float
    for mode, amount in enumerate((0, .2, .4, .05)):
        assert abs(lib.after_auto(mode)-.5*(1 + .9*.05 + .1*amount)) < 1e-6
    def image(side, hops):
        mid = [.12*math.sin(math.tau*9*i/240) for i in range(240)]
        return array.array('f', (m+s*side*math.sin(math.tau*5*i/240)
                                 for i, m in enumerate(mid) for s in (1, -1))) * hops

    def preview(x, at, start, end):
        pcm = (C.c_float * len(x)).from_buffer(x)
        assert not lib.preview_width(pcm, len(x)//2, at, start, end)
        return x[2*at:]

    # As Auto closes on a wide passage, the decaying gain and the
    # near-zero samples at each crossing must not multiply into denormals.
    preview(image(.054, 100) + image(.12, 400), 100*240, 31, 31)

    # Smart 105% and Auto are nearly equal here. A slide must not pair
    # the 130% ceiling with 105%'s full weight, even for one hop.
    for start, end in ((17, 31), (31, 17)):
        y = preview(image(.12*.58, 816), 800*240, start, end)
        assert max(abs(l-r) for l, r in zip(y[::2], y[1::2])) < 2*.12*.58*1.06

    # Sweep the side/mid ratio out and back. A wider input must not
    # make the output collapse near the edge, even at maximum width.
    x = image(.12*.45, 100)
    for i in range(401):
        x.extend(image(.12*(.90 - .45*abs(i-200)/200), 1))
    for width in (9, 11, 31):  # 130%, 150%, Auto
        y = preview(x[:], 100*240, width, width)
        side = [math.sqrt(sum((l-r)**2 for l, r in zip(y[i:i+480:2], y[i+1:i+480:2]))/120)/.24
                for i in range(0, len(y), 480)]
        for leg in (side[:200], side[:200:-1]):
            high = 0
            for ratio in leg:
                high = max(high, ratio)
                assert high - ratio < .003, (width, high, ratio)

    # A click every 5 ms can keep interrupting the next measurement.
    preview(image(.06, 1) + array.array('f', [.05, 0.] + [0.]*478)*24, 240, 31, 31)

    # One frame around a 5 ms pause must not decide whether a new
    # hard-left note sends a large inverted copy to the right ear.
    def entrance(gap, width):
        x = image(.06, 100)
        x.extend([0.] * (2*gap))
        at = len(x)//2
        x.extend(v for i in range(2400) for v in (.12*math.cos(math.tau*i/48), 0))
        return preview(x, at, width, width)[1::2]

    for width in (11, 31):
        a, b = entrance(239, width), entrance(240, width)
        assert max(abs(x-y) for x, y in zip(a, b)) < .0001

    lib.underflows.argtypes = [C.c_int, C.c_int, C.c_float, C.c_int, C.c_int, C.c_int]
    for rate in (8000, 22050, 44100, 96000, 384000):
        for read in (1376, 3840):
            for rest in (0, 0.01):  # silence, and a constant offset
                for dynamics in (0, 2, 3):
                    for room in range(1 + (rate >= 44100)):
                        for width in (11, 31):  # 150% and Auto
                            args = rate, read, rest, dynamics, room, width
                            assert lib.underflows(*args) == 0, args
    print('Smart Width: no denormals when a song stops, 8-384 kHz')

def night_check(tmp):
    """night_listening.c: Off is bit-exact, the lift's curve at both levels, loud passages left alone, no sample lifted past
    -10 dBFS wherever a hit lands in a block and its channels in their ratio, and NaN, infinity and silence."""
    so = compile_host(tmp, 'night.so', ROOT/'patch/night_listening.c')
    so.night_run.argtypes = [C.POINTER(Night), C.POINTER(C.c_float), C.c_uint, C.c_int, C.c_int, C.c_int]
    so.night_run.restype = None
    def run(d, values, level, rate=48000, nch=2, block=1152):
        out = array.array('f', values)
        whole = (C.c_float * len(out)).from_buffer(out)
        for at in range(0, len(out) // nch, block):
            part = C.cast(C.byref(whole, 4 * at * nch), C.POINTER(C.c_float))
            so.night_run(C.byref(d), part, min(block, len(out) // nch - at), nch, rate, level)
        return out
    def sine(db, frames, rate=48000, f=1000, nch=2):  # its mean square at db, on every channel
        top = math.sqrt(2) * 10 ** (db / 20)
        return array.array('f', [v for i in range(frames) for v in [top * math.sin(2 * math.pi * f * i / rate)] * nch])
    def db(values): return 10 * math.log10(sum(v * v for v in values) / len(values))
    rng = random.Random(4)
    noise = array.array('f', [rng.uniform(-1, 1) for _ in range(2 * 4800)])

    # Off, a level that isn't one, and Off again once the lift has gone: bit for bit
    soft = sine(-45, 48000)
    for level in (0, -1, 3, 1 << 30): assert run(Night(), noise, level) == noise and run(Night(), soft, level) == soft, level
    d = Night()
    assert run(d, sine(-45, 3 * 48000), 2) != sine(-45, 3 * 48000) and d.lift > 2
    run(d, sine(-45, 48000), 0)
    assert not d.on and run(d, noise, 0) == noise
    # At the end of the slide to Off, a one-frame step can be below a float's resolution.
    d = Night(.01, 1.0009, 3, 1.0009, 1)
    run(d, [0.] * 19200, 0, rate=384000, nch=1, block=1)
    assert not d.on

    # 2:1 under -20 dBFS, up to 6 and 12 dB; nothing above it is touched
    for level, most in ((1, 6), (2, 12)):
        for at in (-55, -45, -36, -30, -24, -15, -6):
            got = db(run(Night(), sine(at, 8 * 48000), level)[-2 * 4800:]) - at
            assert abs(got - min(most, max(0, (-20 - at) / 2))) < 0.15, (level, at, got)
    loud = sine(-10, 48000)
    assert run(Night(), loud, 2) == loud
    def loudest(x, y):  # the most a sample came out over the louder of itself and -10 dBFS
        return max(abs(b) - max(abs(a), 0.31623) for a, b in zip(x, y))
    # A slow fall lets the peak cap rise a little over each 512-frame step.
    falling = [0.29 - i * .000009 for i in range(16) for _ in range(512)]
    d = Night(.001, 3, 3, 3, 1)
    assert max(run(d, falling, 2, rate=384000, nch=1, block=512)) < .316231
    # a hit after a quiet passage, wherever it lands in a block: never louder than it was, its channels in their ratio while
    # it is limited, and as it was within two steps
    quiet = Night(); run(quiet, sine(-45, 8 * 48000), 2); assert quiet.lift > 3.9
    for block in (64, 1152, 4096):
        for hit in range(0, 2 * block, max(1, 2 * block // 41)):
            for top in (0.9, 0.2):
                d = Night.from_buffer_copy(quiet)
                part = sine(-45, hit) + array.array('f', [v for i in range(1152) for v in (top / 9 * math.cos(0.05 * i), top * math.cos(0.05 * i))])
                out = run(d, part, 2, block=block)
                assert loudest(part, out) < 1e-6, (block, hit, top, loudest(part, out))
                assert all(abs(r / 9 - l) < 1e-6 for l, r in zip(out[2 * hit::2], out[2 * hit + 1::2])), (block, hit, top)
                assert top < 0.3 or out[2 * (hit + 128):] == part[2 * (hit + 128):], (block, hit)
    # A short hit at the start of a step must not restore the old lift on the next frame.
    for rate, step in ((44100, 64), (48000, 64), (192000, 256), (384000, 512)):
        for hit in (0, 1, step // 2, step - 2):
            part = array.array('f', [.05, -.025] * step)
            part[2 * hit] = .8
            out = run(Night.from_buffer_copy(quiet), part, 2, rate=rate)
            assert out[2 * hit:] == part[2 * hit:], (rate, hit)
    # A detector step can span reads and a gapless track boundary.
    passage = sine(-45, 2459) + sine(-9, 2048) + noise
    for rate in (44100, 48000, 192000):
        reference = run(Night.from_buffer_copy(quiet), passage, 2, rate, block=1024)
        for block in (1, 33, 511):
            assert run(Night.from_buffer_copy(quiet), passage, 2, rate, block=block) == reference
    # one sharp peak takes the lift, and it comes back over about 0.2 s
    d = Night.from_buffer_copy(quiet)
    part = sine(-45, 48000); part[0] = part[1] = 0.2
    out = run(d, part, 2)
    def lift(ms): return db(out[96 * ms:96 * ms + 960]) - db(part[96 * ms:96 * ms + 960])  # over 10 ms
    assert lift(10) < 5 and 7 < lift(200) < 11 and lift(800) > 10, (lift(10), lift(200), lift(800))
    # a passage that starts just over -20 dBFS may be louder at first, and is as it was within about 40 ms
    d = Night.from_buffer_copy(quiet)
    part = sine(-19, 9600)
    out = run(d, part, 2)
    def louder(ms, end): return db(out[96 * ms:96 * end]) - db(part[96 * ms:96 * end])
    assert louder(0, 5) < 7.5 and louder(40, 60) < 1 and louder(100, 200) < 0.2, (louder(0, 5), louder(40, 60), louder(100, 200))
    # what the EQ already took past full scale is not lifted, nor pulled back
    d = Night.from_buffer_copy(quiet)
    over = sine(3, 4800); out = run(d, over, 2)
    assert loudest(over, out) < 1e-6 and max(map(abs, out)) > 1.39 and out[-960:] == over[-960:]
    # NaN, infinities and absurd samples, at every rate and channel count: finite, and the filter goes on working
    poison = (math.nan, math.inf, -math.inf, 1e30, -1e7, 1e-42)
    for rate in (8000, 44100, 192000, 384000):
        for nch in (1, 2, 8):
            d = Night()
            out = run(d, [v for i in range(400) for v in [poison[i % 6]] * nch], 2, rate, nch)
            assert all(map(math.isfinite, out)) and max(map(abs, out)) <= 1, (rate, nch)
            run(d, sine(-40, rate // 4, rate, nch=nch), 2, rate, nch)
            assert 1 < d.lift < 3.99, (rate, nch, d.lift)
    # under -65 dBFS the lift stays about where it was, so a fade's end and hiss don't come up, and silence is silence
    d = Night()
    run(d, sine(-35, 6 * 48000), 2); was = d.lift
    assert not any(run(d, [0.0] * 2 * 4800, 2))
    run(d, sine(-80, 10 * 48000), 2); assert d.lift - was < 0.6, (was, d.lift)
    # an EQ's tail (peq.c lets 2e-34 through) is squared as a double: a float's square would be a denormal, which a MIPS FPU traps on
    fenv = C.CDLL('libm.so.6'); fenv.feclearexcept(0x10)  # FE_UNDERFLOW on x86
    run(d, [1e-25] * 2 * 4800, 2); assert not fenv.fetestexcept(0x10)
    print('night listening: Off bit-exact, the curve, no hit lifted or pulled to one side, bad samples and silence')


def copy_rooms(root):
    (root/'etc').mkdir()
    for room in ('studio', 'spatial'):
        for suffix in ('-48000.wav', '-room-48000.wav'):
            wav = ROOT/'assets/surround'/(room + suffix)
            (root/'etc'/wav.name).write_bytes(wav.read_bytes())

def player_check(tmp):
    """hciplayer's filter: negotiation, track changes, live updates and cleanup."""
    root = tmp/'player'
    (root/'mnt/data').mkdir(parents=True)
    (root/'tmp').mkdir()
    copy_rooms(root)
    (tmp/'player_test.c').write_text(PLAYER)
    binary = tmp/'player_test'
    sources = [ROOT/'patch/peq_player.c', ROOT/'patch/peq.c', ROOT/'patch/crossfeed.c', ROOT/'patch/stereo.c',
               ROOT/'patch/surround.c', ROOT/'patch/night_listening.c', tmp/'player_test.c']
    # spatial_flush returns four floats in an SSE register. Enabling SSE2 as well changes
    # GCC 13's rounding across block sizes in eq_limit_check.
    subprocess.run(['cc', '-m32', '-msse', '-DPEQ_HOST', f'-DPEQ_ROOT="{root}"', '-Dcalloc=test_calloc',
                    '-O2', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter', '-I', str(ROOT/'patch'),
                    *map(str, sources), '-Wl,--wrap=clock_gettime', '-Wl,--wrap=free', '-lm', '-o', str(binary)], check=True)
    subprocess.run([str(binary)], check=True)
    print('PEQ player: negotiation, pass-through, the visualizer tap and its wait, live updates, track changes, carried filter memory, cleanup, crossfade and its mid-mix stop, wait and rate change, mono, the Xing seek table and TXXX bodies passed.')

def room_player_check(tmp):
    """Drive the filter and its real loader with a private copy of every room."""
    root = tmp/'rooms'
    (root/'mnt/data').mkdir(parents=True)
    (root/'tmp').mkdir()
    copy_rooms(root)
    binary = tmp/'room_test'
    sources = [ROOT/'patch'/name for name in ('peq_player.c', 'peq.c', 'crossfeed.c', 'stereo.c', 'night_listening.c')]
    # Round scalar gains to float on x87 too. Otherwise an inlined multiply
    # can keep an 80-bit gain while the Q2 and the vector path use 32 bits.
    subprocess.run(['cc', '-m32', '-msse', '-DPEQ_HOST', f'-DPEQ_ROOT="{root}"', '-O2', '-fexcess-precision=standard',
                    '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter', '-I', ROOT/'patch',
                    *sources, '-xc', HERE/'host_c/peq_rooms.inc', '-pthread', '-lm', '-o', binary], check=True)
    subprocess.run([binary], check=True, timeout=30)
    print('DSE room changes, dry fallback, failed loads, seek, gapless, Crossfade and stereo effects passed.')

def visualizer_check(tmp):
    """The visualizer's analysis (patch/visualizer.c vis_bands): a sine lands in its band at full scale."""
    lib = compile_host(tmp, 'visualizer.so', ROOT/'patch/visualizer.c', ROOT/'patch/peq.c', '-I', ROOT/'patch')
    rate, n, bands = 44100, 1024, 64
    def levels(pcm):
        out = (C.c_float * bands)()
        lib.vis_bands((C.c_float * (2 * n))(*pcm), rate, out)
        return list(out)
    assert levels([0.0] * (2 * n)) == [0.0] * bands  # silence rests
    edge = lambda b: int(40 * 400 ** (b / bands) * n / rate + 0.5)  # visualizer.c's vis_bands edge
    for k in (12, 100, 300):  # a sine exactly on bin k, in both channels
        pcm = [math.sin(2 * math.pi * k * i / n) for i in range(n) for _ in (0, 1)]
        got, want = levels(pcm), max(b for b in range(bands) if edge(b) <= k)
        assert got[want] > 0.99 and got.index(max(got)) <= want, (k, want, got)
        assert all(v == 0 for b, v in enumerate(got) if edge(b) > k + 1 or edge(b + 1) < k - 1), (k, got)
        assert abs(levels([v / 2 for v in pcm])[want] - (1 - 6.0206 / 60)) < 0.01  # half scale: 6 dB down
    harness = tmp/'visualizer_checks.c'
    harness.write_text(r"""
#include <assert.h>
#include "visualizer.c"
void check_styles(void) {
    for (int style = 0; style < STYLES; ++style) {
        memset(&vz, 0, sizeof vz);
        for (int i = 0; i < VIS_N; ++i) {
            vz.pcm[i][0] = sinf(TAU * 12 * i / VIS_N);
            vz.pcm[i][1] = 0;
        }
        vz.re[0] = 123; /* FFT scratch stays untouched by time-domain styles. */
        vis_analyze(style, 44100, 0.04f, 100);
        if (style == SCOPE || style == METERS) {
            assert(vz.re[0] == 123 && vz.bin_rate == 0);
            for (int i = 0; i < VIS_HALO; ++i) assert(vz.level[i] == 0);
        } else {
            assert(vz.bin_rate == 44100 && vz.re[0] != 123);
            float max = 0;
            for (int i = 0; i < VIS_HALO; ++i) if (vz.level[i] > max) max = vz.level[i];
            assert(max > 0.5f);
        }
        if (style == SCOPE) assert(vz.wave[0][10] != 0 && vz.wave[1][10] == 0);
        else for (int ch = 0; ch < 2; ++ch)
            for (int i = 0; i < VIS_W; ++i) assert(vz.wave[ch][i] == 0);
        if (style == METERS) assert(vz.vu[0] > 0 && vz.vu[1] == 0 && vz.lit[0] == 500);
        else assert(vz.vu[0] == 0 && vz.vu[1] == 0);
        if (style != SPECTRUM)
            for (int i = 0; i < VIS_BARS; ++i) assert(vz.peak[i] == 0);
        vis_reset();
        for (int i = 0; i < VIS_HALO; ++i) assert(vz.level[i] == 0);
        for (int i = 0; i < VIS_BARS; ++i) assert(vz.peak[i] == 0);
        assert(vz.vu[0] == 0 && vz.lit[0] == 0 && vz.bass == 0 && vz.wave[0][10] == 0);
        vis_analyze(style, 44100, 0.04f, 100);
        for (unsigned now = 140; now <= 1600; now += 40) vis_analyze(style, 0, 0.04f, now);
        for (int i = 0; i < VIS_HALO; ++i) assert(vz.level[i] == 0);
        for (int i = 0; i < VIS_BARS; ++i) assert(vz.peak[i] == 0);
        for (int ch = 0; ch < 2; ++ch) {
            assert(vz.vu[ch] < 0.0001f);
            for (int i = 0; i < VIS_W; ++i) assert(fabsf(vz.wave[ch][i]) < 0.0003f);
        }
    }
}
""")
    checked = compile_host(tmp, 'visualizer_checks.so', harness, ROOT/'patch/peq.c', '-I', ROOT/'patch')
    checked.check_styles()
    print('Visualizer: FFT bands, selected-style work, stereo scope/VU and pause decay passed.')

SCROBBLE = (HERE/'host_c/peq_scrobble.inc').read_text()

def scrobble_check(tmp):
    """Upload Scrobbles: config, log parsing and batching, the ListenBrainz JSON, the signed Last.fm
    form, and the log rewrite, on a real pthread with libcurl scripted and the host's libcrypto MD5."""
    import hashlib, json, urllib.parse
    root = tmp/'scrobble'
    (root/'mnt/mmc').mkdir(parents=True)
    shim = ['#include <pthread.h>', '#define pthread_mutex_lock(m) pthread_mutex_lock((pthread_mutex_t *)(m))',
            '#define pthread_mutex_unlock(m) pthread_mutex_unlock((pthread_mutex_t *)(m))', '#define tk_snprintf snprintf',
            # addon.c and secrets.c aren't built here: no secrets app on the card (test/fw has the rest)
            '__attribute__((weak)) int addon_secrets(char *id, char *name, int scan) { (void)id, (void)name, (void)scan; return 0; }',
            '__attribute__((weak)) int secrets_get(const char *app, char *out, unsigned max) { (void)app, (void)out, (void)max; return -1; }',
            '__attribute__((weak)) int addon_wake(const char *id) { (void)id; return 0; }',
            '__attribute__((weak)) int secrets_put(const char *app, const char *body, unsigned len) { (void)app, (void)body, (void)len; return 0; }',
            # scrobble_auto_off's, which scrobble_ui.c calls (test/fw has it)
            '__attribute__((weak)) int toolsWriteConfig(const char *p, const char *s, const char *k, const char *v) { (void)p, (void)s, (void)k, (void)v; return -1; }']
    shim += [f'{PROTOTYPES[n][0]} {n}({PROTOTYPES[n][1]});' for n in PROTOTYPES if n.startswith(('curl_', 'MD5_', 'toolsReadConfig', 'toolsWriteConfig'))]
    (tmp/'scrobble_shim.h').write_text('\n'.join(shim) + '\n')
    (tmp/'scrobble_test.c').write_text(SCROBBLE)
    binary = tmp/'scrobble_test'
    subprocess.run(['cc', '-pthread', '-DPEQ_HOST', f'-DPEQ_ROOT="{root}"', f'-DROOT="{root}"', '-D_GNU_SOURCE',
                    '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter', '-I', str(ROOT/'patch'), '-include', str(tmp/'scrobble_shim.h'),
                    str(ROOT/'patch/scrobble.c'), str(ROOT/'patch/xiph.c'), str(tmp/'scrobble_test.c'), '-lcrypto', '-o', str(binary)],
                   check=True)  # xiph.c: utf8_mend, which parse() makes each name UTF-8 with
    subprocess.run([str(binary)], check=True)
    requests = [line.split('\t', 3) for line in (root/'requests').read_text().splitlines()]
    artist = lambda i: f'Art "{i}" \\ &=+%é'
    lb_sizes, fm_sizes = [], []
    for url, headers, verify, body in requests:
        if 'listenbrainz' in url:
            assert url == 'https://api.listenbrainz.org/1/submit-listens'
            assert headers == 'Authorization: Token tok|Content-Type: application/json|'
            listens = json.loads(body)['payload']
            assert json.loads(body)['listen_type'] == 'import'
            for x in listens:
                i = x['listened_at'] - 1700000000; m = x['track_metadata']
                assert m['artist_name'] == artist(i) and m['track_name'] == f'Title {i}'
                assert m.get('release_name') == ('Alb/um' if i % 10 else None)
            lb_sizes.append(len(listens))
            continue
        assert url == 'https://ws.audioscrobbler.com/2.0/' and not headers
        params = urllib.parse.parse_qsl(body, keep_blank_values=True, strict_parsing=True)
        assert params[-2:][1] == ('format', 'json') and params[-2][0] == 'api_sig'
        signed = sorted(params[:-2])
        assert [k for k, _ in params[:-2]] == [k for k, _ in signed]  # sent in signature order
        assert params[-2][1] == hashlib.md5((''.join(k + v for k, v in signed) + 'sec').encode()).hexdigest()
        p = dict(params)
        if p['method'] == 'auth.getMobileSession':
            assert (p['username'], p['password'], p['api_key']) == ('u', 'p&w', 'key'); continue
        assert p['method'] == 'track.scrobble' and p['sk'] == 'SK123'
        n = sum(k.startswith('artist[') for k in p)
        for j in range(n):
            i = int(p[f'timestamp[{j}]']) - 1700000000
            assert p[f'artist[{j}]'] == artist(i) and p[f'track[{j}]'] == f'Title {i}' and p[f'duration[{j}]'] == str(200 + i)
            assert p.get(f'album[{j}]') == ('Alb/um' if i % 10 else None)
        fm_sizes.append(n)
    assert lb_sizes == [50, 50, 20, 50, 10, 10, 1, 1, 1] and fm_sizes == [50, 50, 20, 50]  # the last 1: the damaged-time log's good listen
    assert [v for _, _, v, _ in requests] == ['1'] * len(requests)
    print('Scrobble upload: config, batching, JSON and form escaping, Last.fm signatures, log rewrite and failures passed.')

def video_check(tmp):
    """q2video (video.c): the Bluetooth volume, Mono Audio and the swap on its samples, and a station's tags."""
    lib = compile_host(tmp, 'q2video.so', ROOT/'patch/video.c')
    # Bluetooth: hciplayer's soft volume curve in 1/65536, clamped to 0-100, and the samples scaled by it.
    assert [lib.bt_gain(v) for v in (-5, 0, 1, 25, 49, 50, 75, 99, 100, 120)] == \
        [0, 0, 131, 3276, 6422, 6553, 36044, 64356, 65536, 65536]
    pcm = (C.c_short * 6)(32767, -32768, 1000, -1000, 1, -1)
    lib.scale(pcm, 6, 65536); assert list(pcm) == [32767, -32768, 1000, -1000, 1, -1]
    lib.scale(pcm, 5, lib.bt_gain(50)); assert list(pcm) == [3276, -3276, 100, -100, 0, -1]
    lib.scale(pcm, 6, 0); assert list(pcm) == [0] * 6
    # Mono Audio: each frame's mean in both channels, never clipping at the ends.
    pcm = (C.c_short * 8)(32767, 32767, -32768, -32768, 1000, -3000, 7, 0)
    lib.mono(pcm, 4, 1); assert list(pcm) == [32767, 32767, -32768, -32768, -1000, -1000, 3, 3]
    pcm = (C.c_short * 4)(32767, -32768, 1000, -3000)
    lib.swap(pcm, 2); assert list(pcm) == [-32768, 32767, -3000, 1000]
    lib.mono(pcm, 2, 1); lib.swap(pcm, 2); assert list(pcm) == [-1, -1, -1000, -1000]
    # The station player (-r): the ICY tags in stock ffmpeg 4.2's report, in its input dump or as updates.
    out = C.create_string_buffer(16)
    def meta(line, key, n=16):
        return lib.meta(line, key, out, n) and out.value.decode()
    assert meta(b'    icy-br          : 128\n', b'icy-br') == '128' and meta(b'    icy-name   : X', b'icy-br') == 0
    assert meta(b'[http @ 0x7f] Metadata update for StreamTitle: A - B\r', b'StreamTitle') == 'A - B'
    assert meta(b'    StreamTitle     : ', b'StreamTitle') == '' and meta(b'StreamTitle=x', b'StreamTitle') == 0
    assert meta(b'  Stream #0:0: Audio: mp3 (mp3float), 44100 Hz', b'Audio') == 'mp3 (mp3float),'
    assert meta(b'StreamTitle: a long title past the buffer', b'StreamTitle', 8) == 'a long '
    # An Ogg station's: a Vorbis comment's own line (its key in capitals), cut at a whole UTF-8 character.
    def tag(line, key, n=16):
        return lib.tag_line(line, key, out, n) and out.value.decode()
    assert tag(b'      TITLE           : Song', b'TITLE') == 'Song' and tag(b'  TITLE: x', b'TITLE') == 'x'
    assert tag(b'      SUBTITLE        : Live', b'TITLE') == 0 and tag(b'      title           : x', b'TITLE') == 0
    assert tag(b'      TITLES          : x', b'TITLE') == 0 and tag(b'      TITLE', b'TITLE') == 0
    assert tag('      TITLE           : 夜の歌夜'.encode(), b'TITLE', 11) == '夜の歌'  # 10 bytes: not a third of 夜
    print('q2video: Bluetooth volume, Mono Audio and swap passed; station tags passed.')


def audio_writer_check(tmp):
    """Exercise the actual shared writer with partial writes, underruns and lost outputs."""
    source = tmp/'writer_test.c'
    source.write_text(r'''#define main video_main
#define read mock_read
#define snd_pcm_writei mock_write
#define snd_pcm_recover mock_recover
#define snd_pcm_delay mock_delay
#define snd_pcm_avail mock_avail
#define usleep mock_sleep
#include "video.c"
#undef main
extern void abort(void);
#define CHECK(x) do { if (!(x)) abort(); } while (0)
static int reads, calls, recoveries, sleeps, mode;
static unsigned tail_out;
static const short *base;
int mock_read(int fd, void *b, unsigned n) {
    if (mode==3) return reads++ ? (reads==2 ? 1024 : 0) : 2048; /* 768 frames, then EOF */
    CHECK(n==2048);
    if (reads++) return 0;
    for (unsigned i=0; i<n/2; ++i) ((short *)b)[i]=(short)i;
    return (int)n;
}
long mock_write(void *pcm, const void *b, unsigned long n) {
    if (mode==3) return tail_out += n, (long)n;
    if (!calls) base=b;
    ++calls;
    if (mode==1) return -32;
    if (mode==2) return -19;
    if (calls==1) { CHECK(n==512); return 128; }
    CHECK(b==base+256 && n==384 && *(const short *)b==256);
    if (calls==2) return -32;
    if (calls==3) return 0;
    return 384;
}
int mock_recover(void *pcm, int err, int silent) {
    ++recoveries;
    return err==-19 ? err : 0;
}
int mock_delay(void *pcm, long *delay) { *delay=mode==3 ? 100 : 0; return 0; }
long mock_avail(void *pcm) { return 0; } /* au.buffer 0: nothing held in the ring */
const char *snd_strerror(int err) { return "mock error"; }
int mock_sleep(unsigned n) { CHECK(n==1000); ++sleeps; return 0; }
int main(void) {
    au.gain=65536;
    writer(0);
    CHECK(au.done && au.played==512 && calls==4 && recoveries==1 && sleeps==1);
    for (mode=1; mode<=2; ++mode) {
        reads=calls=recoveries=0; au.done=0;
        writer(0);
        CHECK(au.done && recoveries==1 && calls==(mode==1 ? 2 : 1));
        CHECK(au.error[0]);
    }
    reads=0; au.done=0; mode=3;
    writer(0);
    CHECK(au.done && tail_out==768 && au.played==668); /* still behind the buffer at the end */
    return 0;
}
''')
    binary=tmp/'writer_test'
    subprocess.run(['cc','-m32','-fno-builtin','-ffunction-sections','-fdata-sections',
                    '-I',str(ROOT/'patch'),str(source),'-Wl,--gc-sections','-o',str(binary)],check=True)
    subprocess.run([str(binary)],check=True)
    print('Audio writer: partial frames retained, underrun retry, zero progress, output failures and end delay passed.')

def q2spot_check(tmp):
    """Q2SPOT/1 (q2spot.c): replies cut in place and fields escaped."""
    lib = compile_host(tmp, 'q2spot.so', ROOT/'patch/q2spot.c')
    def reply(text, max=50):
        buf, f = C.create_string_buffer(text), (C.c_char_p * (4 + 6 * max))()
        n = lib.spot_reply(buf, len(text), f, max)
        return n if n < 0 else (f[:4], [f[4 + 6 * i:10 + 6 * i] for i in range(n)])
    # The header, then rows; %25, %09, %0A and %0D (any case) are the bytes, UTF-8 literal.
    assert reply(b'Q2SPOT/1\n7\tok\t\tCg4%25x\ntrack\tspotify:track:1\tA%09B%0a%0D\t\xc3\xa9\tspotify:user:a:collection\t0\n') == \
        ([b'7', b'ok', b'', b'Cg4%x'], [[b'track', b'spotify:track:1', b'A\tB\n\r', b'\xc3\xa9', b'spotify:user:a:collection', b'0']])
    assert reply(b'Q2SPOT/1\n3\tlogin\tOpen Spotify\t') == ([b'3', b'login', b'Open Spotify', b''], [])
    # Malformed: no version, a bad or cut escape, %00, a NUL, a line of the wrong width, too many rows.
    for bad in (b'Q2SPOT/2\n1\tok\t\t\n', b'', b'Q2SPOT/1\n', b'Q2SPOT/1\n1\tok\t%zz\t\n', b'Q2SPOT/1\n1\tok\t\t%2',
                b'Q2SPOT/1\n1\tok\t%00\t\n', b'Q2SPOT/1\n1\tok\t\0\t\n', b'Q2SPOT/1\n1\tok\t\n',
                b'Q2SPOT/1\n1\tok\t\t\t\n', b'Q2SPOT/1\n1\tok\t\t\ntrack\tu\tt\ts\tc\n'):
        assert reply(bad) == -1, bad
    two = b'Q2SPOT/1\n1\tok\t\t\n' + b'album\tu\tt\ts\t\t\n' * 2
    assert len(reply(two, 2)[1]) == 2 and reply(two, 1) == -1
    out = C.create_string_buffer(20)
    assert lib.spot_escape(b'a%b\tc\nd\re\xc3\xa9', out, 20) == 19 and out.value == b'a%25b%09c%0Ad%0De\xc3\xa9'
    assert lib.spot_escape(b'abc', out, 3) == -1 and lib.spot_escape(b'%', out, 3) == -1 and lib.spot_escape(b'%', out, 4) == 3
    print('Q2SPOT/1: replies, escapes and malformed input passed.')

TIDAL_DL = (HERE/'host_c/peq_tidal_dl.inc').read_text()

SHELF_SHIM = r"""
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
unsigned long long now_ms_on(int clock) { struct timespec t; clock_gettime(clock, &t); return t.tv_sec * 1000ULL + t.tv_nsec / 1000000; } /* peq.c's */
int card_path(const char *path) { return 1; } /* addon.c's */
/* remove_extra's reads (q2spot.c's, addon.c's): no q2app here; test/fw's test_netupdate.py checks it */
unsigned state_read(const char *path, char *raw, unsigned size) { return 0; }
void field(const char *raw, const char *key, char *out, unsigned n) { *out = 0; }
int valid_id(const char *s) { return 0; }
void *read_all(const char *path, unsigned max, unsigned *size) { /* scrobble.c's */
    FILE *f = fopen(path, "rb");
    char *p = 0;
    long n = f && !fseek(f, 0, 2) ? ftell(f) : -1;
    if (n >= 0 && (unsigned long)n <= max && !fseek(f, 0, 0) && (p = calloc(1, n + 1)) && fread(p, 1, n, f) != (size_t)n)
        free(p), p = 0;
    if (f) fclose(f);
    *size = p ? n : 0;
    return p;
}
"""


def netupdate_check(tmp):
    """Network Update (netupdate.c): the latest tag from GitHub's releases/latest redirect."""
    (tmp/'shelf_shim.c').write_text(SHELF_SHIM)
    lib = compile_host(tmp, 'netupdate.so', ROOT/'patch/netupdate.c', tmp/'shelf_shim.c')
    lib.netupdate_tag.restype = C.c_char_p
    tag = lib.netupdate_tag
    assert tag(b'https://github.com/DiamondBond/q2-pod/releases/tag/1.3.5') == b'1.3.5'
    for bad in (None, b'', b'https://github.com/DiamondBond/q2-pod/releases', b'https://github.com/login',
                b'https://github.com/DiamondBond/q2-pod/releases/tag/'):
        assert tag(bad) is None, bad
    return lib


def shelf_check(tmp, lib):
    """Q2 Shelf (netupdate.c): GitHub's release JSON, the unzip listing's checks, and an install and
    remove of Rockbox, its themes and a card app on a scratch card, host unzip (Info-ZIP)
    for busybox's."""
    import shutil, zipfile
    def release(json):
        tag, url, size = C.create_string_buffer(32), C.create_string_buffer(256), C.c_uint()
        ok = lib.shelf_release(json, tag, 32, url, 256, C.byref(size), C.create_string_buffer(65))
        return (tag.value.decode(), url.value.decode(), size.value) if ok else None
    gh = 'https://github.com/DiamondBond/'
    assert release((ROOT/'test/shelf/q2-rockbox.json').read_bytes()) == ('v3.2', gh + 'q2-rockbox/releases/download/v3.2/rockbox.zip', 13018581)
    assert release((ROOT/'test/shelf/q2-rockbox-themes.json').read_bytes()) == \
        ('v1.3', gh + 'q2-rockbox-themes/releases/download/v1.3/q2-rockbox-themes-1.3.zip', 44591509)
    spot = (ROOT/'test/shelf/q2-librespot.json').read_bytes()
    assert release(spot) == ('q2-v1.9', gh + 'q2-librespot/releases/download/q2-v1.9/q2-librespot-v1.9-2ea4406.zip', 7108981)
    pretty = b'{"tag_name" : "1.0", "assets" : [ {"name": "SHA256SUMS", "size": 9, "browser_download_url": "x"},\n' \
             b'  {"name": "a.zip", "size": 5, "browser_download_url": "https://h/a.zip"} ] }'
    assert release(pretty) == ('1.0', 'https://h/a.zip', 5)
    for bad in (b'', b'{}', spot.replace(b'.zip"', b'.tar"'), spot.replace(b'"tag_name"', b'"tag"'),
                pretty.replace(b'"size": 5', b'"size": 0'), b'{"tag_name":"a\\"b","assets":[]}'):
        assert release(bad) is None, bad[:40]
    def unpacked(text, cap=1 << 30):
        total = C.c_uint(); n = lib.shelf_unpacked(text.encode(), cap, C.byref(total))
        return (n, total.value) if n >= 0 else None
    head = '  Length      Date    Time    Name\n---------  ---------- -----   ----\n'
    row = lambda size, name: f'{size:9}  10-06-2026 13:18   {name}\n'
    foot = '---------                     -------\n 19786468                     3 files\n'
    assert unpacked(head + row(19783496, '.spotify/librespot') + row(2149, '.spotify/my run') + row(0, '.spotify/') + foot) == (3, 19785645)
    assert unpacked(head + foot) == (0, 0) and unpacked('') == (0, 0)
    assert unpacked(row(1000000000, '.rockbox/big') + row(4000000000, '.rockbox/huge')) is None  # past the cap
    assert unpacked(row(1, '.rockbox/a') + row(2, '.rockbox/b'), 2) is None and unpacked(row(1, '.rockbox/..a'), 2) == (1, 1)
    for evil in ('/etc/passwd', '.rockbox/../../x', '..', '.rockbox/..', '../x'):
        assert unpacked(head + row(1, '.rockbox/ok') + row(1, evil) + foot) is None, evil
    listed = lambda text, path: lib.shelf_listed(text, len(text or b''), path)
    assert listed(b'.rockbox/a\0.rockbox/fonts/b\0', b'.rockbox/fonts/b') and not listed(b'.rockbox/a\0', b'.rockbox/') and not listed(None, b'x')

    # Install and remove on a scratch card, from zips laid out as the releases are.
    card = tmp/'root/mnt/mmc'; staging = card/'.q2/store/staging'
    def zip_of(path, entries):
        with zipfile.ZipFile(path, 'w') as z:
            for name, data in entries: z.writestr(name, data)
        return path
    font = '.rockbox/fonts/15-Adobe-Helvetica.fnt'
    synthetic = {0: zip_of(tmp/'rockbox.zip', [('.rockbox/', b''), ('.rockbox/rockbox', b'ELF3.2'), (font, b'rb'),
                                                ('.rockbox/codecs/flac.codec', b'c'), ('.rockbox/config.cfg', b'release')]),
                 1: zip_of(tmp/'themes.zip', [('INSTALL.txt', b'readme'), ('.rockbox/._fonts', b'mac'), (font, b'th'),
                                              ('.rockbox/wps/Big Theme.wps', b'w'), ('.rockbox/themes/._x.cfg', b'mac'),
                                              ('__MACOSX/.rockbox/._wps', b'mac')]),
                 3: zip_of(tmp/'librespot.zip', [('.librespot/run', b'#!/bin/sh'), ('.librespot/q2-librespot', b'ELF'),
                                                 ('.librespot/q2app', b'name=Spotify\n')])}
    # sources.list's lines into the apps: the id less "q2-", Q2 Pod's own by their repo's name.
    class App(C.Structure):
        _fields_ = [('name', C.c_char * 32), ('id', C.c_char * 16), ('repo', C.c_char * 80), ('dir', C.c_char * 17),
                    ('bin', C.c_char * 40), ('latest', C.c_char * 32), ('keep', C.c_char_p)]
    apps = (App * 16).in_dll(lib, 'shelf_apps')
    def sources(text, into=apps):
        n = lib.shelf_sources(text.encode(), into, 16)
        return [(a.repo.decode(), a.name.decode(), a.id.decode(), a.dir.decode(), a.bin.decode(), a.keep.decode()) for a in into[:n]]
    scratch = (App * 16)()
    assert sources('# a comment\n\n  me/q2-foo  Foo Bar \r\nme/plain\nx/q2-librespot\nx/q2-rockbox-themes Themes\n', scratch) == [
        ('me/q2-foo', 'Foo Bar', 'foo', '.foo', '.foo/q2-foo', ''), ('me/plain', 'plain', 'plain', '.plain', '.plain/q2-plain', ''),
        ('x/q2-librespot', 'q2-librespot', 'librespot', '.librespot', '.librespot/q2-librespot', ''),
        ('x/q2-rockbox-themes', 'Themes', 'themes', '.rockbox', '', '.rockbox/config.cfg')]
    for bad in ('me/q2-Foo', 'me/q2-a;b', 'me/q2-' + 'a' * 16, 'me', '/q2-x', 'm e/q2-x', 'me/q2-x/y', 'me/q2-x a\x01b',
                'me/q2-x N' + 'n' * 31, 'a.b/q2-x', 'me/..'):
        assert sources(bad, scratch) == [], bad
    assert [a[2] for a in sources('a/q2-x\nb/q2-x\nc/x\n', scratch)] == ['x']  # a repeated id: the first
    assert len(sources(''.join(f'me/q2-a{i}\n' for i in range(20)), scratch)) == 16
    assert [a[2] for a in sources('a/q2\nb/q2-tidal\nc/downpic\nd/q2-tidal2\n', scratch)] == ['tidal2']  # never the firmware's folders
    own = {m for f in (ROOT/'patch').glob('*.[ch]')
           for m in re.findall(r'(?:mmc/|CARD "/)\.([a-z0-9-]+)["/]', f.read_text())} - {'rockbox'}  # card apps the firmware knows by path
    assert own and not [x for x in own if sources(f'a/q2-{x}\n', scratch)], own  # every card folder of the firmware's
    C.c_int.in_dll(lib, 'shelf_n').value = len(sources((ROOT/'sources.list').read_text()))
    ids = [a.id.decode() for a in apps[:7]]
    assert ids == ['rockbox', 'themes', 'rockwheel', 'librespot', 'deezer', 'soulseek', 'filebrowser'], ids
    def install(i, zip_path):
        shutil.rmtree(staging, ignore_errors=True); staging.mkdir(parents=True); (card/'.q2/store/apps').mkdir(exist_ok=True)
        shutil.copy(zip_path, staging/f'{ids[i]}.part')
        total = C.c_uint(); r = lib.shelf_list(i, C.byref(total))
        if r: return r
        assert total.value > 0 and lib.shelf_unpack(i) == 0
        r = lib.shelf_place(i); shutil.rmtree(staging); return r
    def tree():
        return sorted(str(f.relative_to(card)) for f in card.rglob('*') if f.is_file() and '.q2' not in f.parts)
    def files(i): return (card/f'.q2/store/apps/{ids[i]}.files').read_text().split('\n')[:-1]
    shutil.rmtree(card, ignore_errors=True); (card/'.rockbox').mkdir(parents=True); (card/'.librespot/cache').mkdir(parents=True)
    (card/'.rockbox/config.cfg').write_bytes(b'mine'); (card/'.librespot/cache/credentials.json').write_bytes(b'login')
    (card/'Music').mkdir(); (card/'Music/a.flac').write_bytes(b'song')
    for i in synthetic: assert install(i, synthetic[i]) == 0, i
    have = tree()
    assert '.rockbox/rockbox' in have and '.librespot/q2-librespot' in have and font in have and 'INSTALL.txt' not in have
    assert not [f for f in have if '/._' in f or f.startswith('__MACOSX')] and not list(staging.parent.glob('staging'))
    # a card app's own files (its login) are not the zip's: an install leaves them, and they aren't its listed files
    assert (card/'.rockbox/config.cfg').read_bytes() == b'mine' and (card/'.librespot/cache/credentials.json').read_bytes() == b'login'
    assert not [f for f in files(3) if 'cache' in f]
    assert set(files(0)) | set(files(1)) | set(files(3)) == set(have) - {'.rockbox/config.cfg', '.librespot/cache/credentials.json', 'Music/a.flac'}
    assert font in files(0) and font in files(1)
    assert install(0, synthetic[0]) == 0 and tree() == have  # an update: the same files again
    lib.shelf_remove(1)  # the themes: the font Rockbox lists stays, and so does Rockbox
    assert font in tree() and '.rockbox/rockbox' in tree() and not set(files(1) if (card/'.q2/store/apps/themes.files').exists() else []) and \
        not [f for f in tree() if f in set(have) - set(files(0)) and f.startswith('.rockbox/') and f != '.rockbox/config.cfg']
    lib.shelf_remove(0); lib.shelf_remove(3)
    assert tree() == ['.rockbox/config.cfg', 'Music/a.flac']  # a card app's folder goes whole, its login too
    assert [d.name for d in (card/'.rockbox').iterdir()] == ['config.cfg'] and not list((card/'.q2/store/apps').iterdir())
    # A failed codec replacement must leave the old binary and installed file list intact.
    (card/'.rockbox/rockbox').write_bytes(b'old')
    (card/'.rockbox/codecs').mkdir(); (card/'.rockbox/codecs/flac.codec').mkdir()
    (card/'.q2/store/apps/rockbox.files').write_bytes(b'old list')
    assert install(0, synthetic[0]) == 3  # SH_CARD: a directory blocks the codec's rename
    assert (card/'.rockbox/rockbox').read_bytes() == b'old'
    assert (card/'.q2/store/apps/rockbox.files').read_bytes() == b'old list'
    evil = zip_of(tmp/'evil.zip', [('.rockbox/ok', b'x'), ('.rockbox/../../../escaped', b'x')])
    assert install(0, evil) == 5 and not (tmp/'escaped').exists() and not (card.parent/'escaped').exists()  # SH_BAD, nothing unpacked
    assert install(1, zip_of(tmp/'empty.zip', [('INSTALL.txt', b'readme')])) == 5  # nothing for the app's folder

    # The card apps (patch/addon.c), zipped as their releases are: the app, its launcher and manifest.
    # What each saved (Deezer's sign-in, settings and queue; Soulseek's settings, transfers and
    # share index; File Browser's settings), never in a release, survives an install over it and an
    # update; a remove takes the whole folder, and nothing outside it.
    saved = {4: ['.deezer/arl', '.deezer/quality', '.deezer/organize', '.deezer/mode', '.deezer/layout',
                 '.deezer/queue.json'],
             5: ['.soulseek/config.json', '.soulseek/downloads.json', '.soulseek/shares.cache'],
             6: ['.filebrowser/config.json']}
    shutil.rmtree(card); (card/'Music').mkdir(parents=True); (card/'Music/a.flac').write_bytes(b'song')
    for i, kept in saved.items():
        d = '.' + ids[i]
        for f in kept: (card/f).parent.mkdir(exist_ok=True); (card/f).write_bytes(b'mine')
        z = zip_of(tmp/f'{ids[i]}.zip', [(f'{d}/q2-{ids[i]}', b'ELF'), (f'{d}/run', b'#!/bin/sh'),
                                         (f'{d}/q2app', b'name=x\n'), (f'{d}/README.txt', b'r')])
        assert install(i, z) == 0 and install(i, z) == 0, i
        assert sorted(files(i)) == sorted(f'{d}/{n}' for n in (f'q2-{ids[i]}', 'run', 'q2app', 'README.txt'))
        assert all((card/f).read_bytes() == b'mine' for f in kept), i
        (card/d/'stream').mkdir(); (card/d/'stream/01.flac').write_bytes(b'song')
        (card/f'{d}2').mkdir(); (card/f'{d}2/x').write_bytes(b'other')
        lib.shelf_remove(i)
        assert not (card/d).exists() and not (card/f'.q2/store/apps/{ids[i]}.tag').exists(), i
        assert (card/'Music/a.flac').exists() and (card/f'{d}2/x').exists(), i
    print("Q2 Shelf: release JSON, unzip listing checks, install, update, failed move, remove and card apps passed.")


def online_check(tmp):
    """Lyrics and cover search (onlinematch.c): LRCLIB's, MusicBrainz's and iTunes's search URLs,
    percent-encoded, iTunes artwork's 600 px size, and LRCLIB lyrics less their opening credits."""
    lib = compile_host(tmp, 'onlinematch.so', ROOT/'patch/onlinematch.c')
    def call(f, t, a, n=256):
        out = C.create_string_buffer(n)
        return out.value if f(out, n, t, a) else None
    url = lambda t, a, n=256: call(lib.lrclib_url, t, a, n)
    assert url('Café & Co/2'.encode(), b'AC~DC') == \
        b'https://lrclib.net/api/search?track_name=Caf%C3%A9%20%26%20Co%2F2&artist_name=AC~DC'
    assert url(b'Solo', b'') == b'https://lrclib.net/api/search?track_name=Solo&artist_name='
    assert url(b'x' * 300, b'a') is None and url(b'Solo', b'a', 59) is None and url(b'Solo', b'a', 60)  # too long for out
    mb = 'https://musicbrainz.org/ws/2/release/?fmt=json&limit=10&query=release%3A%22'
    assert call(lib.mb_url, b'OK Computer', b'Radiohead') == (mb + 'OK%20Computer%22%20AND%20artist%3A%22Radiohead%22').encode()
    assert call(lib.mb_url, b'Say "Hi" \\o', b'') == (mb + 'Say%20%5C%22Hi%5C%22%20%5C%5Co%22').encode()  # Lucene-escaped, no artist clause
    assert call(lib.mb_url, b'x' * 100, b'a', 200) is None
    assert call(lib.itunes_url, b'In Rainbows', b'Radiohead') == \
        b'https://itunes.apple.com/search?entity=album&limit=5&term=Radiohead%20In%20Rainbows'
    art = C.create_string_buffer(b'https://is1-ssl.mzstatic.com/image/thumb/a/100x100.png/100x100bb.jpg')
    assert lib.itunes_art(art) and art.value == b'https://is1-ssl.mzstatic.com/image/thumb/a/100x100.png/600x600bb.jpg'
    assert not lib.itunes_art(C.create_string_buffer(b'https://x/cover.jpg'))
    lib.lrc_body.restype = C.c_char_p
    body = lambda t: lib.lrc_body(t.encode())
    sung = '[00:06.10]안 봐도 보여 what is on your mind\n[00:09.00]Line : two\n'
    assert body('[00:00.00] 作词 : X\n[00:01.00]\r\n[00:03.00] Mix Engineer : N for 411 E. 9th Ave @ Z\n' + sung) == sung.encode()
    assert body(sung) == sung.encode() and body('[offset:+200]\n[00:00.00] A : B\n' + sung).startswith(b'[offset')  # tags stay
    assert body('[00:00.00]男：你好\n') == '[00:00.00]男：你好\n'.encode()  # a duet's label is sung
    assert body('[00:00.00] Lyrics : X\n[00:01.00]\n') == b''  # nothing sung: lrclib tries the next result
    def fold(s, n=256):
        out = C.create_string_buffer(n)
        return out.value.decode() if lib.lrc_fold(out, n, s.encode()) else None
    # Each folded code point against Python's own NFD base letters, strokes and ligatures spelled out.
    import unicodedata
    special = dict(zip('ÆæÞþßĲĳŒœ', ('AE', 'ae', 'TH', 'th', 'ss', 'IJ', 'ij', 'OE', 'oe')))
    special |= dict(zip('ÐðØøĐđĦħıĸĿŀŁłŉŊŋŦŧſ', 'DdOoDdHhikLlLlnNnTts'))
    for cp in [*range(0xc0, 0x180), *range(0x1e00, 0x1f00), 0x1a0, 0x1a1, 0x1af, 0x1b0]:
        ch = chr(cp); base = unicodedata.normalize('NFD', ch)[0]
        want = special.get(ch, base if base.isascii() and base.isalpha() else ch)
        assert fold(ch) == want, (hex(cp), fold(ch), want)
    assert fold('ẹ́x') == 'ex' and fold('×÷ẞ') == '×÷ẞ'  # combining marks dropped; no letter kept
    assert fold('Hataałii') == 'Hataalii' and fold('Rains Over Dził') == 'Rains Over Dzil' and fold('Sjøen') == 'Sjoen'
    assert fold('Straße') == 'Strasse' and fold('Æon') == 'AEon' and fold('Nơi Này Có Anh') == 'Noi Nay Co Anh'
    assert fold('Sơn Tùng M-TP') == 'Son Tung M-TP' and fold('東京 🎵 Ñu') == '東京 🎵 Nu' and fold('plain') == 'plain'
    assert fold('Hataałii', 9) == 'Hataalii' and fold('Hataałii', 8) is None  # folds into n, never longer


class LyrTrack(C.Structure):
    _fields_ = [('path', C.c_char * 0x200), ('title', C.c_char * 0x200), ('artist', C.c_char * 0x100),
                ('shadow', C.c_char * (len('/mnt/mmc/.downpic/') + 1 + 0x200))]

class LyrJob(C.Structure):
    _fields_ = [(n, C.c_int) for n in ('cancel', 'done', 'total', 'saved', 'had', 'none', 'failed', 'state')]

LRC_CANCELLED, LRC_CARD, LRC_OFFLINE, LRC_BUSY, LRC_NONE, LRC_SAVED = range(-4, 2)
LJ_DONE, LJ_OFFLINE, LJ_CARD, LJ_CANCELLED = range(4)


def album_check(tmp):
    """Download Album Lyrics (onlinematch.c): the .lrc beside a song, each track of an incomplete
    album on its own (gone, already with a .lrc, not found), LRCLIB's busy replies asked again, the
    retry once LRCLIB has answered, offline, busy and card-full ends, a cancel, no .part left behind,
    and the summary toast."""
    lib = compile_host(tmp, 'onlinematch.so', ROOT/'patch/onlinematch.c')
    def lrc(path, ext=b'.lrc', n=256):
        out = C.create_string_buffer(n)
        return out.value if lib.lrc_path(out, n, path, ext) else None
    assert lrc(b'/mnt/mmc/A/01 x.flac') == b'/mnt/mmc/A/01 x.lrc' and lrc(b'/mnt/mmc/A/b.mp3', b'.LRC') == b'/mnt/mmc/A/b.LRC'
    assert lrc(b'/mnt/mmc/A.b/song') == b'/mnt/mmc/A.b/song.lrc' and lrc(b'/mnt/mmc/.hidden') == b'/mnt/mmc/.hidden.lrc'
    assert lrc(b'a.tar.gz') == b'a.tar.lrc' and lrc(b'/x/song.flac', n=11) is None and lrc(b'/x/song.flac', n=12)
    def name(file, n=256):  # stock's .downpic name (modifystringtolrcsuffix): the last '.' on, else as it is
        out = C.create_string_buffer(n)
        return out.value if lib.lrc_name(out, n, file) else None
    assert name(b'01 x.flac') == b'01 x.lrc' and name(b'a.tar.gz') == b'a.tar.lrc' and name(b'.hidden') == b'.lrc'
    assert name(b'song') == b'song' and name(b'song.mp3', 8) is None and name(b'song.mp3', 9) == b'song.lrc'

    FETCH = C.CFUNCTYPE(C.c_int, C.POINTER(LyrTrack), C.c_char_p, C.POINTER(C.c_int))
    def run(name, songs, answers, cancel_at=None, shadows=()):
        """songs: (file, extra files beside it, on the card); answers: title -> fetch results, in turn;
        shadows: files with a .downpic copy of their lyrics."""
        album = tmp/name
        (album/'downpic').mkdir(parents=True)
        tracks = (LyrTrack * len(songs))()
        for t, (file, extra, present) in zip(tracks, songs):
            t.path, t.title, t.artist = str(album/file).encode(), file.split('.')[0].encode(), b'Artist'
            t.shadow = str(album/'downpic'/(file.rsplit('.', 1)[0] + '.lrc')).encode()
            if file in shadows: pathlib.Path(t.shadow.decode()).write_text('[00:00.00]Kugou')
            if present: (album/file).write_bytes(b'audio')
            for e in extra: (album/e).write_bytes(b'[00:01.00]mine\n')
        calls, left = [], {k: list(v) for k, v in answers.items()}
        def fetch(t, out, cancel):
            title = t.contents.title.decode(); calls.append((title, t.contents.artist.decode(), out.decode()))
            got = left[title].pop(0)
            if got == LRC_SAVED: pathlib.Path(out.decode()).write_text(f'[00:00.10]{title}\n')
            if got == LRC_CARD: pathlib.Path(out.decode()).write_text('[00:0')  # a write cut short
            if title == cancel_at: cancel[0] = 1; got = LRC_CANCELLED
            return got
        job, cb = LyrJob(), FETCH(fetch)
        state = lib.album_lyrics(C.byref(job), tracks, len(songs), cb)
        assert not [p for p in album.iterdir() if p.name.endswith('.part')], name
        assert all(not left[k] for k in left), (name, left)  # every scripted answer asked for
        return state, job, calls, album
    # An incomplete album: a file gone since the scan, two with a .lrc (either case).
    songs = [('01 Intro.flac', (), True), ('02 Song.flac', (), True), ('03 Gone.flac', (), False),
             ('04 Had.flac', ('04 Had.lrc',), True), ('05 Upper.mp3', ('05 Upper.LRC',), True),
             ('06 Tagged.m4a', (), True), ('07 NoExt', (), True)]
    state, job, calls, album = run('incomplete', songs, {'01 Intro': [LRC_NONE], '02 Song': [LRC_SAVED],
                                   '06 Tagged': [LRC_SAVED], '07 NoExt': [LRC_SAVED]})
    assert state == LJ_DONE and (job.total, job.done, job.saved, job.had, job.none, job.failed) == (7, 7, 3, 2, 1, 0)
    assert [c[0] for c in calls] == ['01 Intro', '02 Song', '06 Tagged', '07 NoExt'] and calls[1] == ('02 Song', 'Artist', str(album/'02 Song.lrc.part'))
    assert (album/'02 Song.lrc').read_text() == '[00:00.10]02 Song\n' and (album/'07 NoExt.lrc').exists()
    assert (album/'04 Had.lrc').read_text() == '[00:01.00]mine\n' and not (album/'01 Intro.lrc').exists()
    # A .downpic copy, which stock's loader would show first, goes once the song's own .lrc is saved;
    # a song LRCLIB lacks keeps its copy.
    state, job, calls, album = run('shadowed', [('0 T0.flac', (), True), ('1 T1.flac', (), True)],
                                   {'0 T0': [LRC_SAVED], '1 T1': [LRC_NONE]}, shadows={'0 T0.flac', '1 T1.flac'})
    assert state == LJ_DONE and (job.saved, job.none) == (1, 1) and (album/'0 T0.lrc').exists()
    assert not (album/'downpic'/'0 T0.lrc').exists() and (album/'downpic'/'1 T1.lrc').exists()
    # Offline from the start: no retry before LRCLIB has answered; two tracks unanswered end it.
    three = [(f'{i} T{i}.flac', (), True) for i in range(3)]
    state, job, calls, _ = run('offline', three, {'0 T0': [LRC_OFFLINE], '1 T1': [LRC_OFFLINE]})
    assert state == LJ_OFFLINE and (job.saved, job.failed, job.done) == (0, 2, 1) and len(calls) == 2
    # LRCLIB gone mid-album: each unanswered track retried once, then the job ends.
    state, job, calls, _ = run('drop', three, {'0 T0': [LRC_SAVED], '1 T1': [LRC_OFFLINE] * 2, '2 T2': [LRC_OFFLINE] * 2})
    assert state == LJ_OFFLINE and (job.saved, job.failed) == (1, 2) and len(calls) == 5
    # A blip: the retry answers.
    state, job, calls, album = run('blip', three, {'0 T0': [LRC_SAVED], '1 T1': [LRC_OFFLINE, LRC_SAVED], '2 T2': [LRC_NONE]})
    assert state == LJ_DONE and (job.saved, job.none, job.failed) == (2, 1, 0) and (album/'1 T1.lrc').exists()
    # LRCLIB busy (its 503): asked again, three requests at most; still busy counts as failed. A busy
    # reply is an answer, so the next unanswered request is retried too.
    state, job, calls, album = run('busy', three, {'0 T0': [LRC_BUSY, LRC_SAVED], '1 T1': [LRC_BUSY] * 3,
                                   '2 T2': [LRC_OFFLINE, LRC_SAVED]})
    assert state == LJ_DONE and (job.saved, job.failed) == (2, 1) and len(calls) == 7
    assert (album/'0 T0.lrc').exists() and not (album/'1 T1.lrc').exists() and (album/'2 T2.lrc').exists()
    # Busy for two tracks in a row ends the job.
    state, job, calls, _ = run('overloaded', three, {'0 T0': [LRC_BUSY] * 3, '1 T1': [LRC_BUSY] * 3})
    assert state == LJ_OFFLINE and (job.saved, job.failed, job.done) == (0, 2, 1) and len(calls) == 6
    # A card that can't be written ends the job, its cut-short .part removed.
    state, job, calls, album = run('card', three, {'0 T0': [LRC_CARD]})
    assert state == LJ_CARD and job.saved == 0 and len(calls) == 1 and not (album/'0 T0.lrc').exists()
    # A cancel mid-transfer keeps what was saved before it.
    state, job, calls, album = run('cancel', three, {'0 T0': [LRC_SAVED], '1 T1': [LRC_SAVED]}, cancel_at='1 T1')
    assert state == LJ_CANCELLED and job.saved == 1 and job.done == 1 and (album/'0 T0.lrc').exists() and not (album/'1 T1.lrc').exists()

    def note(state, saved=0, none=0, had=0, failed=0):
        job, out = LyrJob(state=state, saved=saved, none=none, had=had, failed=failed), C.create_string_buffer(96)
        lib.album_note(out, 96, C.byref(job))
        return out.value.decode()
    assert note(LJ_DONE, 9, 2, 1) == 'Album lyrics: 9 saved, 2 not found, 1 already had lyrics'
    assert note(LJ_DONE, had=12) == 'Album lyrics: 12 already had lyrics' and note(LJ_DONE) == 'Album lyrics: no songs on the card'
    assert note(LJ_OFFLINE, failed=2) == "Can't reach LRCLIB" and note(LJ_OFFLINE, 1, failed=2) == 'LRCLIB stopped answering: 1 saved, 2 failed'
    assert note(LJ_CARD, 3) == "Can't write to the card: 3 saved" and note(LJ_CANCELLED) == 'Cancelled'
    print('Album lyrics: .lrc paths, incomplete albums, busy retries, offline, card and cancel ends, and summaries passed.')


def tidal_check(tmp):
    """Tidal cache (tidal.c): the cached file's extension comes from the stream URL's path."""
    lib = compile_host(tmp, 'tidal.so', ROOT/'patch/tidal.c')
    lib.tidal_ext.restype = C.c_char_p
    ext = lambda url, n=8: lib.tidal_ext(url, C.create_string_buffer(n), n)
    assert ext(b'https://sp-pr-fa.audio.tidal.com/mediatracks/AbC/0.flac?token=1.2') == b'.flac'
    assert ext(b'https://x/a/b.mp4') == b'.mp4'
    assert ext(b'https://x.y/a/b?f=c.flac') is None and ext(b'https://x/a.') is None  # no extension in the path
    assert ext(b'https://x/a.longextension') is None and ext(b'https://x/a.flac', 5) is None  # too long for out
    lib.tidal_name.restype = C.c_char_p
    name = lambda n, artist, title, ext=b'.flac': lib.tidal_name(C.create_string_buffer(n), n, b'42-3', artist, title, ext)
    assert name(64, b'A/B', b'Song: "1"?') == b'42-3 A_B - Song_ _1__.flac'
    assert name(64, None, b'Solo') == b'42-3 Solo.flac' and name(64, b'A', b'') == b'42-3.flac'
    assert name(16, b'Artist', b'Title') == b'42-3 Artis.flac'  # cut to fit
    assert name(16, b'', '\u00e9\u00e9\u00e9'.encode()) == '42-3 \u00e9\u00e9.flac'.encode()  # never mid-character
    assert name(9, b'A', b'T') is None
    # Run the actual eviction loop with a synthetic directory, including a failed unlink.
    trim = (ROOT/'patch/tidal.c').read_text().split('static void trim(void) {', 1)[1].split('/* Stops the transfer once', 1)[0]
    unfinished = (ROOT/'patch/tidal.c').read_text().split('static int unfinished(', 1)[1].split('\n}\n', 1)[0]  # trim's test of a name
    source = tmp/'tidal_trim.c'
    source.write_text(r'''#include <assert.h>
#include <stdio.h>
#include <string.h>
#define TIDAL_DIR "/cache"
#define tk_snprintf snprintf
#define TIDAL_CAP_S 10
static unsigned time(void *t) { return 1 + TIDAL_CAP_S; } /* the size was chosen that long ago */
struct dirent { char d_name[16]; };
static int fail, left, cursor, attempts, choice = 2;
static int stream_cache(void) { return choice; } /* 512 << choice MB */
static void *opendir(const char *p) { cursor=0; return (void *)1; }
static struct dirent *readdir(void *d) {
    static struct dirent e;
    if (cursor == left) return 0;
    snprintf(e.d_name, sizeof e.d_name, "%d.flac", cursor++); return &e;
}
static int closedir(void *d) { return 0; }
static int __xstat(int v, const char *p, unsigned *s) {
    s[12]=1200u<<20; s[16]=1; return 0;
}
static int unlink(const char *p) { ++attempts; if (fail) return -1; --left; return 0; }
static struct { void *all; unsigned since; unsigned char full; } td; /* no Download All here */
static int unfinished(''' + unfinished + r'''
}
static void trim(void) {''' + trim + r'''
int main(void) {
    left=3; trim(); assert(left==1 && attempts==2);
    fail=1; left=3; attempts=0; trim(); assert(left==3 && attempts==1);
    fail=0; choice=3; attempts=0; trim(); assert(left==3 && !attempts); /* 4 GB holds 3600 MB */
    choice=0; trim(); assert(left==0 && attempts==3); /* 512 MB holds none of 1200 */
    return 0;
}
''')
    binary = tmp/'tidal_trim'
    subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter', str(source), '-o', str(binary)], check=True)
    subprocess.run([str(binary)], check=True, timeout=5)
    # tag()'s flac test: the end of the copy's name, not a title that holds ".flac.tmp".
    flac = re.search(r'int flac = (.*?);', (ROOT/'patch/tidal.c').read_text()).group(1)
    (tmp/'tidal_flac.c').write_text('#include <assert.h>\n#include <string.h>\nstatic int f(const char *tmp) { unsigned n = strlen(tmp); return ' + flac + '; }\n'
        'int main(void) { assert(f("a.flac.tmp") && !f("a.flac.tmp.m4a.tmp") && !f(".tmp") && !f("") && !f("1-0 x.flac.tmp.tag.tmp")); return 0; }\n')
    subprocess.run(['cc', '-Wall', '-Werror', str(tmp/'tidal_flac.c'), '-o', str(tmp/'tidal_flac')], check=True)
    subprocess.run([str(tmp/'tidal_flac')], check=True, timeout=5)
    # The download worker on a real pthread, curl scripted: perform runs the progress callback while
    # gate is open, then hands over a body (unless cancelled) and the worker renames or unlinks.
    body = re.sub(r'^(#include|#ifndef PEQ_HOST|#endif|__asm__).*$', '', (ROOT/'patch/tidal.c').read_text(), flags=re.M)
    (tmp/'tidal_dl.c').write_text(TIDAL_DL.replace('TIDAL_SOURCE', body))
    binary = tmp/'tidal_dl'
    subprocess.run(['cc', '-pthread', '-D_GNU_SOURCE', f'-DTIDAL_DIR="{tmp}/tidal"', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                    '-I', ROOT/'patch', str(tmp/'tidal_dl.c'), '-o', str(binary)], check=True)
    subprocess.run([str(binary)], check=True, timeout=30)
    print('Tidal cache: stream file extensions, eviction at the chosen cap, failed deletion, Stop, re-fetch and skip downloads, Clear All under a download, Tidal lists paged to the end passed.')

if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--captures', type=pathlib.Path, help="also draw 3EQ's page in both iPod themes as PNGs here")
    ap.add_argument('--font', type=pathlib.Path, help='the stock font for the captures (a build directory\'s default.ttf)')
    args = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix='q2-peq-check-') as directory:
        tmp = pathlib.Path(directory); lib = library(tmp)
        parser_check(lib, tmp)
        dsp_check(lib)
        crossfeed_check(tmp)
        width_tail_check(tmp)
        night_check(tmp)
        eq3_check(lib, tmp)
        editor_check(lib, tmp)
        output_check(tmp)
        player_check(tmp)
        room_player_check(tmp)
        visualizer_check(tmp)
        scrobble_check(tmp)
        video_check(tmp)
        audio_writer_check(tmp)
        q2spot_check(tmp)
        # The player uses fixed-size paths and the store changes directories. Give
        # these tests a short absolute path even when TMPDIR is long or has spaces.
        with tempfile.TemporaryDirectory(dir='/tmp') as short:
            card = pathlib.Path(short)/'card'
            card.symlink_to(tmp, target_is_directory=True)
            tidal_check(card)
            shelf_check(card, netupdate_check(card))
        online_check(tmp)
        album_check(tmp)
        if args.captures:
            args.captures.mkdir(parents=True, exist_ok=True)
            (tmp/'captures').mkdir()
            eq3_captures(tmp/'captures', args.captures, args.font or 'DejaVu-Sans')
