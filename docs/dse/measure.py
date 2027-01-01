"""Measurements for the Diamond Sound Engine white paper. See the reproducibility appendix."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import product, zip_longest
from multiprocessing import get_context
from pathlib import Path
import argparse
import ctypes as C
import hashlib
import json
import platform
import subprocess
import sys
import tempfile

import numpy as np
import scipy
from scipy import signal
from scipy.optimize import brentq, minimize_scalar

import reference as ref

ROOT = Path(__file__).resolve().parents[2]
ROOM = ROOT / 'assets/surround'
sys.path.insert(0, str(ROOM))
import mirror

ORIGINAL = '123ed706f9fbb2f2e12f762fb84fa9492dfa9fc6:assets/surround/surround-48000.wav'
DEMO = '72a93541884f06c1a935c144665b32db62f674d7:audio/side-street.flac'
WIDTHS = [(p, True) for p in (100, 50, 80, 110, 120, 150)] + [(120, False), (150, False)]
FEEDS = {1: 'Low', 3: 'High'}
SETTINGS = list(product(WIDTHS, range(3), (0, 1, 3, 4)))
FS = 48000
BASS = (100, 125, 160, 200, 250, 315, 400, 500)
TRANSITION = (630, 800)
LEVELS = (1000, 1250, 1600, 2000, 2500, 3150, 4000, 5000, 6300, 8000, 10000, 12500)
PANS = np.linspace(0, 1, 21)
WAV_HASHES = {
    44100: 'f4edf26a5fb2a5ebe5d26da3df3e0bad648f28ebe8a584fd9224d18cfe21cf05',
    48000: '88d15c2513e0dd3e899928e9b0b34b0e7a2a0197bf1d77cc0a2658af5b68b2c9',
}


def local_file(path, revision, digest):
    """Use the local Git history, or the same file from a separate checkout."""
    if path:
        data = path.read_bytes()
    else:
        data = subprocess.check_output(['git', '--no-lazy-fetch', 'show', revision], cwd=ROOT)
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f'Unexpected input file for {revision}')
    return data


def song(data, rate, excerpt=False):
    cmd = ['ffmpeg', '-v', 'error', '-i', 'pipe:0']
    if excerpt:
        cmd += ['-ss', '3', '-t', '2']
    raw = subprocess.check_output(cmd + ['-f', 'f32le', '-ar', str(rate), '-'], input=data)
    return np.frombuffer(raw, '<f4').reshape(-1, 2)


def compile_player(folder):
    """Drive the real stereo stage. Give the host build a private /etc with both WAVs."""
    (folder / 'etc').symlink_to(ROOM, target_is_directory=True)
    lib = folder / 'stereo.so'
    shim = r'''
#include "peq.h"
static unsigned bytes;
static void *count_room(size_t n, size_t size) {
    bytes = n * size;
    return calloc(n, size);
}
#define calloc count_room
#include "surround.c"
#undef calloc
long long now_ns(void) { return 0; }
unsigned room_bytes(void) {
    struct surround *s = room_prepare(room_key(48000, ROOM_CLASSIC));
    if (!s) return 0;
    free(s);
    return bytes;
}
int measure(float *x, int n, int rate, int percent, int smart, int dyn, int mode, int block) {
    stereo_dsp d;
    stereo_reset(&d, rate);
    if (mode == FEED_SURROUND) d.room = room_prepare(room_key(rate, ROOM_CLASSIC));
    int settings = mode | (dyn << DYNAMICS_SHIFT);
    if (percent != 100) {
        settings |= (width_id((percent - 50) / 5) + 1) << WIDTH_SHIFT;
        if (smart) settings |= WIDTH_SMART;
    }
    while (n) {
        int take = n < block ? n : block;
        stereo_run(&d, x, take, settings);
        n -= take;
        x += 2 * take;
    }
    int ok = mode != FEED_SURROUND || d.room != NULL;
    free(d.room);
    return ok;
}
'''
    # Only the converter is needed from the 32-bit player translation unit.
    source = (ROOT / 'patch/peq_player.c').read_text()
    shim += 'static struct { unsigned noise; } cs;\n'
    shim += source[source.index('static float dithered('):source.index('static void cast_put(')]
    shim += 'void convert(float *x, int n) { cs.noise = 0; while (n--) { *x = s16(*x); ++x; } }'
    subprocess.run(['cc', '-O2', '-ffp-contract=off', '-fno-fast-math', '-shared', '-fPIC',
                    '-DPEQ_HOST', f'-DPEQ_ROOT="{folder}"', '-Ipatch', 'patch/stereo.c',
                    'patch/crossfeed.c', 'patch/room_loader.c', '-pthread', '-xc', '-', '-lm', '-o', lib],
                   input=shim, text=True, cwd=ROOT, check=True)
    return lib


def player(lib):
    run = C.CDLL(str(lib)).measure
    run.argtypes = [np.ctypeslib.ndpointer(np.float32, ndim=2, flags='C_CONTIGUOUS')] + [C.c_int] * 7

    def process(x, rate=FS, width=100, smart=True, dynamics=0, mode=0, block=1024):
        y = np.array(x, dtype=np.float32, order='C', copy=True)
        if y.ndim != 2 or y.shape[1] != 2 or block <= 0:
            raise ValueError('Expected stereo frames and a positive block size')
        if not run(y, len(y), rate, width, smart, dynamics, mode, block):
            raise ValueError('Expected stereo input and matching response files')
        if not np.isfinite(y).all():
            raise ValueError('Non-finite output')
        return y.astype(float)

    return process


def stimuli(rate, demo):
    music = song(demo, rate, excerpt=True)
    if music.shape != (2*rate, 2):
        raise ValueError('Expected two seconds of stereo audio')
    rng = np.random.default_rng(1)
    n = int(1.5 * rate)
    hits = np.zeros((n, 2))
    for k, start in enumerate(np.arange(.05, 1.4, .17)):
        i = int(start * rate)
        noise = rng.standard_normal((n-i, 2)) * [1, .3 + .1*k]
        hits[i:] += noise * np.exp(-np.arange(n-i) / rate / .03)[:, None] * .2
    return {'excerpt': music, 'normalised': music / np.abs(music).max(),
            'hits': hits.astype('f'), 'noise': rng.uniform(-1, 1, (2*rate, 2)).astype('f')}


def compare(job):
    lib, rate, name, x = job
    run = player(lib)
    paths = ref.load_paths(rate)
    ramp = rate // 50
    primed = np.pad(x, ((ramp, 0), (0, 0)))
    cold = np.zeros(3)
    settled = 0
    worst, peak = (0, None), 0
    for (width, smart), dyn, mode in SETTINGS:
        feed = FEEDS.get(mode)
        if feed:
            # The player ramps from bypass. The reference starts at the chosen level.
            a = run(x, rate, width, smart, dyn, mode)
            b = ref.engine(x, rate, width, smart, dyn, feed=feed)
            diff = np.abs(a - b)
            cold = np.maximum(cold, [diff[:ramp].max(), diff[ramp:rate].max(), diff[rate:].max()])
            peak = max(peak, np.max(np.abs(a)))
        # Let the ramp finish in silence, then compare every stimulus frame.
        samples, start = (primed, ramp) if feed else (x, 0)
        a = run(samples, rate, width, smart, dyn, mode)
        b = ref.engine(samples, rate, width, smart, dyn, paths if mode == 4 else None, feed)
        error = np.max(np.abs(a[start:] - b[start:]))
        if not np.isfinite(error) or not np.isfinite(cold).all():
            raise ValueError('Non-finite difference')
        if feed:
            settled = max(settled, error)
        if error > worst[0]:
            worst = error, (width, smart, dyn, mode)
        peak = max(peak, np.max(np.abs(a)))
    print(f'{rate} Hz {name:10} {len(SETTINGS)} settings, peak {peak:.9g}, '
          f'max abs error {worst[0]:.9g} at {worst[1]}', flush=True)
    return worst[0], peak, settled, *cold


def matrix(lib, demo, jobs):
    tasks = [(lib, rate, name, x) for rate in (44100, FS)
             for name, x in stimuli(rate, demo).items()]
    if jobs == 1:
        results = list(map(compare, tasks))
    else:
        with ProcessPoolExecutor(max_workers=jobs, mp_context=get_context('spawn')) as pool:
            results = list(pool.map(compare, tasks))
    error, peak, settled, ramp, tail, late = np.max(results, axis=0)
    print(f'{len(tasks) * len(SETTINGS)} comparisons, max abs error {error:.9g}, peak {peak:.9g}')
    print(f'Crossfeed max abs error after 20 ms of silence {settled:.9g}')
    print(f'Crossfeed without silence: first 20 ms {ramp:.9g}, 20 ms to 1 s {tail:.9g}, '
          f'from 1 s {late:.9g}')
    if peak > 1:
        raise ValueError('Sample above full scale')


def rms(x):
    return np.sqrt(np.mean(np.square(x), axis=0))


def room_bands(paths):
    """Use identical rectangular bands for every room, independently of the fit."""
    n = 262144
    f = np.fft.rfftfreq(n, 1/FS)
    h = np.fft.rfft(paths, n, axis=0)
    centre = h[:, :2] + h[:, 2:]

    def band(c):
        return (f >= c / 2**(1/6)) & (f < c * 2**(1/6))

    delays = []
    for hz in BASS + TRANSITION:
        bins = band(hz)
        cross = centre[bins, 0] * centre[bins, 1].conj()
        phase = 2j * np.pi * f[bins] / 1e6
        # Refine the best discrete lag locally. A narrow band can have several maxima.

        def score(us):
            return (cross @ np.exp(phase * us)).real

        step = 1e6 / FS
        lag = max(np.arange(-48, 49) * step, key=score)
        fit = minimize_scalar(lambda t: -score(t), method='bounded',
                              bounds=(max(-1000, lag-step), min(1000, lag+step)))
        delays.append(abs(fit.x))
    errors, pans, sweep, powers = [], [], [], []
    for hz in TRANSITION + LEVELS:
        bins = band(hz)
        ll, lr, rl, rr = np.sum(abs(h[bins])**2, axis=0)
        mid = centre[bins]
        left, right = np.sum(abs(mid)**2, axis=0)
        pans.append(10*np.log10([ll/lr, rr/rl]))
        errors.append(10*np.log10([left/right, (ll/lr)/(rr/rl), (ll+lr)/(rr+rl)]))
        if hz in LEVELS:
            # (L,R) = (1+p,1-p). Mix coherently before summing power in a band.
            side = h[bins, :2] - h[bins, 2:]
            powers.append([left + right, np.sum(abs(side)**2)])

            def ild(p):
                a, b = np.sum(abs(mid + p * side)**2, axis=0)
                return 10*np.log10(a/b)

            sweep.append([ild(p) + ild(-p) for p in PANS])
    gap = len(TRANSITION)
    print('RMS mirror error including 630 and 800 Hz (dB)', rms(errors)[1])
    for i, hz in enumerate(TRANSITION):
        print(hz, 'Hz |lag| µs, centre ILD, mirror error, total mismatch dB',
              delays[len(BASS) + i], *errors[i])
    delays = np.array(delays[:len(BASS)])
    errors, pans = np.array(errors[gap:]), np.array(pans[gap:])
    np.testing.assert_allclose(np.array(sweep)[:, [0, -1]], errors[:, :2] * [2, 1], atol=1e-10)
    print('Fig 2 |lag| in µs', delays.round(3), 'max µs', max(delays))
    print('Fig 3 |mirror error| in dB', abs(errors[:, 1]).round(3))
    print('RMS dB (centre, mirror error, total energy)', rms(errors))
    print('Near minus far in dB (left pan, right pan) by band', pans.round(4))
    print('Mean ILD by pan in dB', pans.mean(axis=0), 'minimum', pans.min())
    print('RMS mirror error by pan in dB', rms(sweep))
    energy = np.sum(abs(centre)**2, axis=1)
    base = energy[(f >= 250) & (f < 2000)].mean()
    levels = [10*np.log10(energy[band(hz)].mean()/base) for hz in LEVELS if hz >= 2000]
    print('Centre from 2 to 12.5 kHz in dB', np.round(levels, 3), 'RMS', rms(levels))
    print('LL at frame 20', paths[20, 0])
    return dict(lag=max(delays), errors=errors, powers=np.array(powers), base=base)


def room_stages(original, paths):
    """Repeat the offline corrections, rounding to the WAV format at each file boundary."""
    ll, lr, rl, rr = original.T
    d = (ll + rl - lr - rr) / 4
    sos = signal.butter(2, 700, fs=FS, output='sos')
    e = signal.sosfiltfilt(sos, np.pad(d, 3000), padtype=None)[3000:-3000]
    t = mirror.time_ms(original, FS)
    w = 1 - mirror.fade(t, 20, 40)
    aligned = (original - np.outer(w * e, [1, -1, 1, -1])).astype('f').astype(float)
    fitted = mirror.mirror(aligned, FS).astype('f').astype(float)
    fixed = (t < 2) | (t >= 80)
    np.testing.assert_array_equal(fitted[fixed], aligned[fixed])
    eq = fitted
    for hz, q, db in [(3000, 2, -1.4), (8500, 1.2, -1.5)]:
        a = 10**(db/40)
        angle = 2*np.pi*hz/FS
        alpha, c = np.sin(angle)/(2*q), -2*np.cos(angle)
        eq = signal.lfilter([1+alpha*a, c, 1-alpha*a], [1+alpha/a, c, 1-alpha/a], eq, axis=0)
    print('Rebuilt vs supplied 48 kHz WAV, max abs error', np.max(abs(eq.astype('f') - paths)))
    # Reversing LL, LR, RL, RR exchanges both speakers and both ears.
    symmetric = (original + original[:, ::-1]) / 2
    return {'Original': original, 'Aligned': aligned, 'Fitted': fitted, 'DSE': paths,
            'Symmetric': symmetric, 'Mirror left': original[:, [0, 1, 1, 0]],
            'Mirror right': original[:, [3, 2, 2, 3]]}


def figures():
    # Measure the digital shelf from an antisymmetric impulse (side = 1).
    x = np.zeros((FS, 2))
    x[0] = [1, -1]
    freqs = np.unique(np.rint(np.geomspace(20, 20000, 90)).astype(int))
    print('Fig 4 frequency in Hz', freqs)
    for width in (110, 120, 150):
        side = ref.smart_width(x, FS, width)[:, 0]
        gain = 20*np.log10(abs(np.fft.rfft(side)))
        print(width, 'gain in dB', gain[freqs].round(4), 'at 60 Hz and 1 kHz', gain[[60, 1000]])
    x[0] = .5
    for most in (.2, .4):
        lift = ref.attack_lift(x[:2401], FS, most)[:, 0]
        print('Fig 5', 'Low' if most == .2 else 'High', '0 to 50 ms in 0.25 ms steps, dB',
              (20*np.log10(1+lift[::12])).round(4))


def iacc(y):
    values = []
    for hz in (500, 1000, 2000):
        sos = signal.butter(3, [hz / np.sqrt(2), hz * np.sqrt(2)], 'bandpass', fs=FS, output='sos')
        a, b = signal.sosfiltfilt(sos, y, axis=0).T
        n = 1 << (2 * len(a)).bit_length()
        corr = np.fft.irfft(np.fft.rfft(a, n) * np.fft.rfft(b, n).conj(), n)
        values.append(np.max(abs(corr[np.arange(-48, 49)])) / np.sqrt((a @ a) * (b @ b)))
    return np.mean(values)


def response_iacc(paths):
    """Gate the centred impulse before filtering, so no direct sound leaks into the tail."""
    y = paths[:, :2] + paths[:, 2:]
    t = mirror.time_ms(paths, FS)
    for name, block in [('whole', y), ('2–80 ms', y[(t >= 2) & (t < 80)]), ('≥80 ms', y[t >= 80])]:
        print(name, 'centred impulse IACC', iacc(np.pad(block, ((3000, 3000), (0, 0)))))


def pink_noise():
    n = 20 * FS
    f = np.fft.rfftfreq(n, 1/FS)
    z = np.fft.rfft(np.random.default_rng(3).standard_normal(n))
    z[1:] /= np.sqrt(f[1:])
    z[(f < 60) | (f > 16000)] = 0
    mono = np.fft.irfft(z, n)
    return np.repeat((.05 * mono / mono.std())[:, None], 2, axis=1)


def partial_symmetry(rooms, noise):
    """Match only noise IACC, without fitting to the demo or the balance measurements."""
    target = iacc(ref.room(noise, FS, rooms['DSE']))
    start = ref.room(noise, FS, rooms['Original'])
    change = ref.room(noise, FS, rooms['Symmetric']) - start
    alpha = brentq(lambda a: iacc(start + a * change) - target, 0, 1, xtol=1e-9)
    mixed = (1 - alpha) * rooms['Original'] + alpha * rooms['Symmetric']
    np.testing.assert_allclose(iacc(ref.room(noise, FS, mixed)), target, atol=1e-8, rtol=0)
    print('Fraction towards averaged symmetry at DSE mono IACC', alpha)
    return mixed


def room_results(rooms, noise):
    print('Mirror error sweep |p|', PANS)
    results = {}
    for label, response in rooms.items():
        print(label, '48 kHz')
        results[label] = room_bands(response)
        response_iacc(response)
    original, dse = results['Original'], results['DSE']
    before, after = (v['errors'][:, 1] for v in (original, dse))
    reduction = before**2 - after**2
    print('Lag and RMS mirror error reductions (%)',
          100*(1 - dse['lag']/original['lag']), 100*(1 - rms(after)/rms(before)))
    print('Fraction of squared mirror error reduction at 1.25 and 1.6 kHz',
          reduction[1:3].sum()/reduction.sum())
    print('Midrange reference change after alignment (dB)',
          10*np.log10(results['Aligned']['base']/original['base']))

    aligned = rooms['Aligned']
    for weight in (.75, 1, 1.25):
        print('Balance sensitivity, factor', weight)
        if weight == 1:
            fit, bands = rooms['Fitted'], results['Fitted']
        else:
            fit = mirror.mirror(aligned, FS, balance_weight=weight).astype('f').astype(float)
            bands = room_bands(fit)
        power_change = 10*np.log10(bands['powers'] / results['Aligned']['powers'])
        print('RMS centre ILD, mirror error, mid/side power change (dB), mono IACC',
              *rms(bands['errors'][:, :2]), *rms(power_change), iacc(ref.room(noise, FS, fit)))


def width_table(rooms, noise, demo):
    music = song(demo, FS).astype(float)
    if music.shape != noise.shape:
        raise ValueError('Expected 20 seconds at 48 kHz')
    print('Unprocessed mono IACC', iacc(noise), 'demo IACC', iacc(music))
    for label, paths in rooms.items():
        print(label, 'mono IACC', iacc(ref.room(noise, FS, paths)),
              'demo IACC', iacc(ref.room(music, FS, paths)))
    for width in (110, 120):
        for label, x in [('mono noise', noise), ('demo', music)]:
            wide = ref.smart_width(x, FS, width)
            print(label, width, 'IACC', iacc(ref.room(wide, FS, rooms['DSE'])))


def excerpt_iacc(path):
    """Measure one local excerpt. Keep titles and audio out of the results."""
    fmt = path.suffix.lower()[1:]
    probe = subprocess.run(['ffprobe', '-v', 'error', '-f', fmt, '-select_streams', 'a:0',
                            '-show_entries', 'stream=channels,sample_rate:format_tags=genre',
                            '-of', 'json', path], capture_output=True)
    info = {} if probe.returncode else json.loads(probe.stdout)
    if not info.get('streams') or info['streams'][0]['channels'] != 2:
        return None
    audio = subprocess.run(['ffmpeg', '-v', 'error', '-xerror', '-f', fmt, '-i', path, '-ss', '30',
                            '-t', '20', '-map', '0:a:0', '-ar', str(FS), '-f', 'f32le', '-'],
                           capture_output=True)
    if audio.returncode or len(audio.stdout) != 20 * FS * 2 * 4:
        return None
    x = np.frombuffer(audio.stdout, '<f4').reshape(-1, 2).astype(float)
    if np.array_equal(x[:, 0], x[:, 1]):
        return None
    paths = ref.load_paths(FS)
    values = [iacc(ref.room(x, FS, paths))]
    for width in (110, 120):
        values.append(iacc(ref.room(ref.smart_width(x, FS, width), FS, paths)))
    if not np.isfinite(values).all():
        raise ValueError('Undefined excerpt IACC')
    tags = info.get('format', {}).get('tags', {})
    genre = next((v.strip().lower() for k, v in tags.items() if k.lower() == 'genre'), '')
    return hashlib.sha256(audio.stdout).digest(), values, info['streams'][0]['sample_rate'], genre


def excerpt_stats(data):
    """Resample whole folders, retaining each excerpt's paired measurements."""
    values, delta, folders = data[:, :3], data[:, 3], data[:, 4]
    np.testing.assert_allclose(values[:, 2] - values[:, 0], delta, atol=1.51e-9, rtol=0)
    rounded = np.round(delta, 3)
    print('Medians', np.median(values, axis=0), 'lower, unchanged, higher to 0.001',
          sum(rounded < 0), sum(rounded == 0), sum(rounded > 0))
    print('Paired change, min, quartiles and max', np.quantile(delta, [0, .25, .5, .75, 1]))
    groups = [delta[folders == k] for k in np.unique(folders)]
    print('Excerpts per folder', list(map(len, groups)))
    if len(groups) > 1:
        draws = np.random.default_rng(10).integers(len(groups), size=(50000, len(groups)))
        medians = [np.median(np.concatenate([groups[i] for i in draw])) for draw in draws]
        print('Folder bootstrap, paired median, 95% percentile interval',
              np.quantile(medians, [.025, .975]))
        omitted = [np.median(delta[folders != k]) for k in np.unique(folders)]
        print('Leaving one folder out, range of paired medians', min(omitted), max(omitted))


def library_iacc(root, jobs):
    """Shuffle folders and tracks, then sample folders in rotation until 32 distinct clips qualify."""
    files = {}
    for path in sorted(root.rglob('*')):
        if (path.suffix.lower() in ('.flac', '.mp3') and not path.is_symlink()
                and path.is_file() and path.stat().st_size >= 1_000_000):
            files.setdefault(path.parent, []).append(path)
    rng = np.random.default_rng(9)
    groups = list(files.values())
    rng.shuffle(groups)
    for group in groups:
        rng.shuffle(group)
    sample = [p for row in zip_longest(*groups) for p in row if p is not None]
    rows = {}
    folders = {}
    formats, rates, genres = Counter(), Counter(), Counter()
    with ProcessPoolExecutor(max_workers=jobs, mp_context=get_context('spawn')) as pool:
        while sample and len(rows) < 32:
            count = 32 - len(rows)
            for path, item in zip(sample, pool.map(excerpt_iacc, sample[:count])):
                if item is not None:
                    digest, values, rate, genre = item
                    if digest not in rows:
                        group = folders.setdefault(path.parent, len(folders) + 1)
                        rows[digest] = [*values, values[2] - values[0], group]
                        formats[path.suffix.lower()] += 1
                        rates[rate] += 1
                        genres[genre] += 1
            sample = sample[count:]
    if not rows:
        raise ValueError('No eligible stereo excerpts')
    data = np.array(list(rows.values()))
    print('Local excerpts by format, source rate and genre tag', formats, rates, genres)
    print('Local excerpts from', len(folders), 'folders, sorted by paired change')
    np.savetxt(sys.stdout, data[data[:, 3].argsort()], delimiter=',', fmt=['%.9f']*4 + ['%d'],
               comments='', header='iacc_100,iacc_110,iacc_120,change_120_minus_100,folder')
    excerpt_stats(data)


def high_rates(run):
    """Compare C outputs on periodic, equal-amplitude tones with matched phases."""
    hz = np.arange(1, 20001)
    tones = np.exp(2j*np.pi*np.random.default_rng(4).random(len(hz)))

    def spectrum(rate, ch):
        bins = np.zeros(rate//2+1, complex)
        bins[hz] = tones * rate * .05 / np.sqrt(2 * len(hz))
        x = np.zeros((2*rate, 2))
        x[:, ch] = np.tile(np.fft.irfft(bins), 2)
        y = run(x, rate, mode=4)[rate:]
        return np.fft.rfft(y, axis=0)[hz] / rate

    for base, taps in [(44100, (191, 35, 19)), (48000, (111, 35, 19))]:
        reference = np.stack([spectrum(base, ch) for ch in (0, 1)])
        delay = 0
        for factor, length in zip((2, 4, 8), taps):
            rate = base * factor
            delay = 2 * delay + length + 1
            out = np.stack([spectrum(rate, ch) for ch in (0, 1)])
            delta = out * np.exp(2j*np.pi*hz*delay/rate)[:, None] - reference
            db = 10*np.log10(np.sum(abs(delta)**2) / np.sum(abs(reference)**2))
            print(rate, 'extra delay ms', delay * 1000/rate, 'relative RMS error dB', db)
            # An isolated stop-band probe, including any alias or opposite-ear output.
            dry = np.zeros((rate, 2), dtype='f')
            dry[:, 0] = .1 * np.sin(2*np.pi*30000*np.arange(rate)/rate)
            y = run(np.tile(dry, (2, 1)), rate, mode=4)[rate:]
            expected = np.roll(dry.astype(float), delay + factor * mirror.DIRECT[base], axis=0)
            print(rate, '30 kHz vs delayed dry, relative RMS error dB',
                  10*np.log10(np.sum((y - expected)**2) / np.sum(expected**2)))


def shared_lift(run):
    """Six 300 ms bursts. The measurement window starts at each input onset."""
    rng = np.random.default_rng(5)
    segment = int(.3 * FS)
    y = rng.standard_normal((6, segment, 2))
    sos = signal.butter(4, [3000, 14000], 'bandpass', fs=FS, output='sos')
    y = signal.sosfilt(sos, y, axis=1)
    y *= np.exp(-np.arange(segment) / (.03 * FS))[None, :, None]
    y *= .55 / np.max(abs(y), axis=1, keepdims=True)
    stereo = y.reshape(-1, 2)
    mono = np.repeat(stereo[:, 1:], 2, axis=1)
    right = stereo * [0, 1]

    def onsets(out):
        return out.reshape(6, segment, 2)[:, :FS//100]

    def energy(out):
        return np.sum(onsets(out)**2)

    for name, x in [('centre', mono), ('right', right), ('independent', stereo)]:
        x = x.astype('f').astype(float)
        base = energy(run(x, mode=4))
        width = energy(run(x, width=120, mode=4))
        dynamics = energy(run(x, dynamics=1, mode=4))
        # Hold the detector, widening and room fixed. Vary only the post-width gain.
        wide = ref.smart_width(x, FS, 120)
        lifts = ref.attack_lift(x, FS, .2)
        full_input = wide * (1 + lifts[:, :1])
        shared_input = ref.share_lift(wide, lifts)
        full = energy(run(full_input, mode=4))
        shared = energy(run(shared_input, mode=4))
        player_out = run(x, width=120, dynamics=1, mode=4)
        player_gain = energy(player_out)
        np.testing.assert_allclose(player_gain, shared, rtol=1e-6, atol=0)
        print(name, 'lift (width, dynamics, full, shared, player) dB',
              10*np.log10(np.array([width, dynamics, full, shared, player_gain])/base))
        if name == 'independent':
            signals = [x, wide, x * (1 + lifts[:, :1]), full_input, shared_input]
            peaks = np.array([np.max(abs(onsets(y)), axis=(1, 2)) for y in signals])
            print('Pre-room onset peaks, original, width, dynamics, full, shared', peaks)
            print('Width peak gains dB', 20*np.log10(peaks[1]/peaks[0]))
            print('Shared vs width alone, added onset energy dB', 10*np.log10(shared/width))
            paths = ref.load_paths(FS)
            before_limit = [ref.room(y, FS, paths) for y in signals]
            print('Maximum absolute sample before limiting', np.max(np.abs(before_limit)))
            np.testing.assert_allclose(before_limit[-1], player_out, atol=2e-5, rtol=0)


def engine_tests(run):
    for width in (100, 120):
        y = run([[.5, .1]], width=width, dynamics=2)
        print('Stereo example', width, 'mid', y.mean(), 'dB vs .42', 20*np.log10(y.mean()/.42))
    count = 0
    for rate in (44100, FS):
        x = np.repeat(np.random.default_rng(6).uniform(-.5, .5, (rate, 1)), 2, axis=1)
        for dyn, mode in product(range(3), range(5)):
            base = run(x, rate, dynamics=dyn, mode=mode)
            for width in (105, 120, 150):
                wide = run(x, rate, width, dynamics=dyn, mode=mode)
                if base.tobytes() != wide.tobytes():
                    raise ValueError((rate, width, dyn, mode))
                count += 1
    print('Bit-identical dual-mono comparisons', count)
    t = np.arange(2*FS)/FS
    for hz in ([60], [1000], [261.63, 329.63, 392]):
        wave = sum(np.sin(2*np.pi*h*t) for h in hz) * (.5/len(hz))
        x = np.repeat(wave[:, None], 2, axis=1).astype('f')
        y = run(x, dynamics=2)[FS:]
        dry = x[FS:].astype(float)
        print(hz, 'bit-identical', y.tobytes() == dry.tobytes(),
              'RMS gain dB', 10*np.log10(np.sum(y**2) / np.sum(dry**2)))
    x = np.random.default_rng(7).uniform(-1, 1, (FS, 2))

    def split(n):
        return run(x, width=150, dynamics=2, mode=4, block=n)

    base = split(FS)
    for n in (1, 137, 1024, 2048, 4095):
        print('Frames', n, 'max abs error vs 48000', np.max(abs(split(n) - base)))


def dither(lib):
    convert = C.CDLL(str(lib)).convert
    convert.argtypes = [np.ctypeslib.ndpointer(np.float32, ndim=1), C.c_int]
    convert.restype = None
    x = np.random.default_rng(8).uniform(-.9, .9, 2**20).astype('f')
    y = x.copy()
    convert(y, len(y))
    rms = np.sqrt(np.mean((y.astype(float) - x*32768)**2))
    print('Dither RMS in LSB, dB vs peak and sine RMS', rms, 20*np.log10(rms/32768),
          20*np.log10(rms*np.sqrt(2)/32768))
    steps = np.arange(-32768, 32768, dtype='f')
    exact = steps / 32768
    convert(exact, len(exact))
    if not np.array_equal(steps, exact):
        raise ValueError('16-bit bypass')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--demo', type=Path, help='local side-street.flac (default: Git history)')
    parser.add_argument('--original', type=Path, help='original 48 kHz response (default: Git history)')
    parser.add_argument('--library', type=Path, help='also sample up to 32 local FLAC or MP3 excerpts')
    parser.add_argument('--jobs', type=int, default=1, help='workers for the comparisons and local excerpts')
    parser.add_argument('--quick', action='store_true', help='skip the 768 C/Python comparisons')
    args = parser.parse_args()
    print(platform.machine(), platform.python_version(), np.__version__, scipy.__version__)
    for cmd in (['cc', '--version'], ['ffmpeg', '-version']):
        print(subprocess.check_output(cmd, text=True).splitlines()[0])
    for rate, expected in WAV_HASHES.items():
        wav = ROOM / f'surround-{rate}.wav'
        if hashlib.sha256(wav.read_bytes()).hexdigest() != expected:
            raise ValueError(f'Unexpected response file: {wav}')
        print(wav.name, expected)
    original = local_file(args.original, ORIGINAL, 'cb57697955cac8a854fb1b86795c006214a5be08773fe28323a98179761bf558')
    original = np.frombuffer(original, '<f4', offset=56).reshape(-1, 4).astype(float)
    demo = local_file(args.demo, DEMO, '6f9f926c846dc82738efbf6bfe4617e514d493ea2bf6a8d7c52a634f2b670902')
    paths = ref.load_paths(FS)
    rooms = room_stages(original, paths)
    noise = pink_noise()
    rooms['Partial'] = partial_symmetry(rooms, noise)
    room_results(rooms, noise)
    figures()
    width_table(rooms, noise, demo)
    print('Published excerpts')
    excerpt_stats(np.loadtxt(Path(__file__).with_name('iacc.csv'), delimiter=',', skiprows=1))
    if args.library:
        library_iacc(args.library, args.jobs)
    with tempfile.TemporaryDirectory() as tmp:
        lib = compile_player(Path(tmp))
        print('Base-rate room allocation (host bytes)', C.CDLL(str(lib)).room_bytes())
        run = player(lib)
        print('Room targets from scaled taps, then checks against the C stage')
        taps = paths.reshape(-1, 2, 2) * (.5012 * 44100 / FS)
        ref.check_room(lambda x: x[0] @ taps, show_targets=True)
        ref.check_room(lambda x: run(x, mode=4))
        shared_lift(run)
        engine_tests(run)
        high_rates(run)
        dither(lib)
        if not args.quick:
            matrix(lib, demo, args.jobs)


if __name__ == '__main__':
    main()
