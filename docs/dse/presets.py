"""Reproduce the DSE Studio and Spatial report from a full Q2 Pod Git checkout.

Run python3 docs/dse/presets.py OUT [--clips DIR] [--jobs 4] at the repository root.
Requires a Linux C compiler, Git, Python 3.12+, NumPy and SciPy. No network access.
Without --clips this runs the synthetic tests alone. Supply your own stereo 48 kHz
float32 little-endian clipNN.raw files (NN = 00, 01, ...) for the music comparison.
Each needs 901048 frames including the lead-in and the alignment margin.
"""
import argparse
import csv
import ctypes as C
from concurrent.futures import ThreadPoolExecutor
from functools import cache
import hashlib
from io import BytesIO
import json
from pathlib import Path
import platform
import re
import runpy
import subprocess
import tarfile
import tempfile

import numpy as np
import scipy
from scipy import signal
from scipy.io import wavfile

REVISIONS = {
    '2.0.8': '3e91ffef5101a615fbe0fbfd2a975ca8e0f25feb',
    '2.1.2': '29d7e33bd9da7d6e0ee5c35b82322f35a2e98ca6',
    '2.1.3': '17c7890c9edb401a64534976bcc3274f86c17038',
    '2.1.4': 'bb6b06064ea001cb42f407ed6f9264abda452e88',
    '2.1.7': '3337ee95bad1cdd0154d9e567ac066df1cc24d82',
}
CURRENT = '2.1.7'
FS = 48000
HZ = 1000 * 2**(np.arange(-16, 13)/3)
WINDOW = 16384
CHECK_WINDOWS = (WINDOW//2, WINDOW*2, WINDOW*4)
OCTAVES = (125, 250, 500, 1000, 2000, 4000, 8000)
DECAY_MS = range(0, 500, 10)
ROOMS = {'Studio': 4, 'Spatial': 3}
AUTO = (31 << 3) | 256
FIXED = (18 << 3) | 256 | (1 << 9)  # Smart Width On at 115%, Dynamics Low
FULL = 1 << 14
DYNAMICS = 3 << 9
PRESETS = {'Studio': AUTO, 'Spatial': AUTO | DYNAMICS | FULL}
CONTRAST = {'Full range': FULL, 'Presence only': 2 << 14, 'Off': 0}


def settings():
    yield '2.0.8', 'Realistic Surround', '100%', 0, 0
    yield '2.1.2', 'DSE 1.0', '100%', 0, 0
    yield '2.1.3', 'DSE X', '100%', 1, 0
    for version in ('2.1.4', CURRENT):
        for name, room in ROOMS.items():
            yield version, name, '100%', room, 0
            yield version, name, '115% Full range', room, FIXED | FULL
            if version == CURRENT:
                yield version, name, 'Preset', room, PRESETS[name]
                yield version, name, '115% Off', room, FIXED
                yield version, name, '115% Presence only', room, FIXED | CONTRAST['Presence only']


# The first three releases predate the Studio/Spatial test driver.
LEGACY = r"""
#include "peq.h"
long long now_ns(void) { return 0; }
int render(float *x, int n, int rate) {
    stereo_dsp d = {0};
    int setting = FEED_SURROUND;
#if VERSION == 208
    xfeed_reset(&d.feed, rate);
#else
    stereo_reset(&d, rate);
#endif
#if VERSION == 213
    d.room = room_prepare(room_key(rate, ROOM_X));
    if (!d.room) return 0;
    setting |= ROOM_X << ROOM_SHIFT;
#endif
    while (n) {
        int m = n < 1024 ? n : 1024;
        stereo_run(&d, x, m, setting);
        x += 2*m;
        n -= m;
    }
    if (!d.room) return 0;
    free(d.room);
    return 1;
}
"""


def build(root, version):
    folder = root/version
    paths = ['patch', 'assets/surround']
    if version >= '2.1.4':
        paths.append('test/rooms.py')
    archive = subprocess.check_output(['git', 'archive', REVISIONS[version], *paths])
    with tarfile.open(fileobj=BytesIO(archive)) as tar:
        tar.extractall(folder, filter='data')
    (folder/'etc').symlink_to(folder/'assets/surround')
    if version >= '2.1.4':
        # Compile with the release's own driver, headers and room files.
        runpy.run_path(str(folder/'test/rooms.py'))['compile_filter'](folder)
        return
    sources = ['patch/stereo.c', 'patch/surround.c', 'patch/crossfeed.c']
    if version == '2.1.3':
        sources.append('patch/room_loader.c')
    subprocess.run(['cc', '-O2', '-shared', '-fPIC', '-ffp-contract=off', '-DPEQ_HOST',
                    f'-DPEQ_ROOT="{folder}"', '-DVERSION='+version.replace('.', ''),
                    '-Ipatch', *sources, '-xc', '-', '-lm', '-pthread', '-o', 'rooms.so'],
                   cwd=folder, input=LEGACY, text=True, check=True)


@cache
def processor(root, version):
    lib = C.CDLL(str(root/version/'rooms.so'))
    vector = np.ctypeslib.ndpointer(np.float32, ndim=2, flags='C_CONTIGUOUS')
    if version < '2.1.4':
        run = lib.render
        run.argtypes = [vector, C.c_int, C.c_int]
    else:
        run = lib.run
        run.argtypes = [vector, C.c_uint, C.c_int, C.c_int, C.c_int, C.c_uint, C.c_float]
        if version == CURRENT:
            run.argtypes += [C.c_int]

    def render(x, rate, room, flags=0, cut=0):
        y = np.array(x, dtype=np.float32, order='C', copy=True)
        if y.ndim != 2 or y.shape[1] != 2:
            raise ValueError('Stereo frames required')
        args = []
        if version >= '2.1.4':
            args = [room, flags, 1024, cut]
            if version == CURRENT:
                args.append(0)
        elif flags or room != int(version == '2.1.3'):
            raise ValueError('Only the reference room configuration is supported here')
        if not run(y, len(y), rate, *args) or not np.isfinite(y).all():
            raise ValueError(f'Failed to render {version}, {rate}, {room}, {flags}')
        return y.astype(float)
    return render


def pulse(rate, pan=(1, 1)):
    x = np.zeros((rate, 2))
    x[rate//3] = np.array(pan)*.28
    return x


def arrival(render, rate, room):
    y = render(pulse(rate), rate, room)
    return int(np.argmax(abs(y).max(axis=1)) - rate//3)


def db(power):
    return 10*np.log10(power)


def loudness(x):
    """BS.1770 stereo programme loudness at 48 kHz, 400 ms blocks, 75% overlap."""
    weight = [[1.53512485958697, -2.69169618940638, 1.19839281085285,
               1, -1.69065929318241, .73248077421585],
              [1, -2, 1, 1, -1.99004745483398, .99007225036621]]
    power = (signal.sosfilt(weight, x, axis=0)**2).sum(axis=1).reshape(-1, 4800).mean(axis=1)
    blocks = np.convolve(power, np.ones(4)/4, 'valid')
    keep = blocks[blocks > 10**((-70+.691)/10)]
    if not len(keep):
        raise ValueError('No audio above the absolute gate')
    return db(keep[keep > keep.mean()*.1].mean())-.691


def spectrum(x, length=WINDOW):
    f, p = signal.welch(x, FS, window='hann', nperseg=length, axis=0)
    band = np.array([p[(f > hz*2**(-1/6)) & (f <= hz*2**(1/6))].sum(axis=0) for hz in HZ])
    return band


def true_peak(x, start, end):
    # Supply real samples on both sides of the excerpt to avoid artificial edge peaks.
    h = signal.firwin(2*16*48+1, 1/16, window=('kaiser', 10))
    peak = max(abs(signal.resample_poly(ch[start-48:end+48], 16, 1, window=h)[768:-768]).max()
               for ch in x.T)
    return 20*np.log10(peak)


def score(job):
    root, path, delays = job
    raw = path.read_bytes()
    x = np.frombuffer(raw, '<f4').reshape(-1, 2).astype(float)
    if x.shape != (901048, 2) or not np.isfinite(x).all():
        raise ValueError('Expected 901048 finite stereo frames')
    rows, checks, reference = [], [], {}
    for version, name, mode, room, flags in [('', 'Bypass', '', 0, 0), *settings()]:
        y = processor(root, version)(x, FS, room, flags) if version else x
        start = 35000 + delays.get((version, room), 0)
        end = start + 18*FS
        if end+48 > len(x):
            raise ValueError('Insufficient alignment margin')
        section = y[start:end]
        lufs = loudness(section)
        tp = true_peak(y, start, end)
        if not version:
            reference_plr = tp-lufs
        # Test the preset comparison at other resolutions on the same aligned audio.
        lengths = (WINDOW, *CHECK_WINDOWS) if not version or mode == 'Preset' else (WINDOW,)
        for length in lengths:
            bands = db(spectrum(section, length).sum(axis=1))-lufs
            if not version:
                reference[length] = bands
            change = bands-reference[length]
            rms = np.sqrt(np.mean(change[10:28]**2))
            if length == WINDOW:
                rows.append([path.stem, version, name, mode, flags, lufs, tp, tp-lufs-reference_plr,
                             rms, *change])
            if mode == 'Preset':
                checks.append([path.stem, name, length, rms])
    return hashlib.sha256(raw).hexdigest(), rows, checks


def write_csv(path, header, rows):
    with path.open('w', encoding='utf-8', newline='') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(header)
        for row in rows:
            writer.writerow([format(v, '.9g') if isinstance(v, float) else v for v in row])


def music(root, out, clips, jobs, delays):
    paths = sorted(clips.glob('clip[0-9][0-9].raw'))
    if not paths:
        raise ValueError('No clipNN.raw files found')
    hashes, rows, checks = {}, [], []
    with ThreadPoolExecutor(jobs) as pool:
        tasks = [(root, p, delays) for p in paths]
        for path, (digest, scores, windows) in zip(paths, pool.map(score, tasks)):
            hashes[path.name] = digest
            rows.extend(scores)
            checks.extend(windows)
            print(f'Measured {len(hashes)}/{len(paths)}', flush=True)
    write_csv(out/'music.csv', ['clip', 'version', 'room', 'controls', 'flags', 'LUFS',
              'dBTP', 'PLR_change_dB', 'tonal_RMS_dB', *[f'{hz:.2f}_Hz_dB' for hz in HZ]], rows)
    write_csv(out/'windows.csv', ['clip', 'room', 'window_frames', 'tonal_RMS_dB'], checks)
    return hashes


def curves(root, out):
    """Music-independent plots. Use the same pink pair as test/rooms.py."""
    render = processor(root, CURRENT)
    tests = runpy.run_path(str(root/CURRENT/'test/rooms.py'))
    m, s = tests['pink_pair'](FS, 10*FS)
    x = np.column_stack((m+s, m-s)).astype('f').astype(float)

    def levels(y, match=True):
        y = y[FS//2:19*FS//2]
        mid_side = np.column_stack((y[:, 0]+y[:, 1], y[:, 0]-y[:, 1]))*.5
        return db(spectrum(mid_side)) - (loudness(y) if match else 0)

    ref = levels(x)
    rows = []
    for name, room in ROOMS.items():
        for mode, flags in [('Preset', PRESETS[name]), *[(k, FIXED | v) for k, v in CONTRAST.items()]]:
            y = render(x, FS, room, flags)
            result = levels(y[1428:])-ref
            rows.extend([name, mode, hz, a, b] for hz, (a, b) in zip(HZ, result))
        # Isolate the width control. Loudness matching would also move the centre.
        off, auto = (levels(render(x, FS, room, flags)[1428:], match=False) for flags in (0, AUTO))
        rows.extend([name, 'Auto vs 100%', hz, a, b] for hz, (a, b) in zip(HZ, auto-off))
    # DSE Off can leave the ordinary stereo controls active.
    if not np.array_equal(render(x, FS, 0), x):
        raise ValueError('The neutral stereo path changed the input')
    stereo = levels(render(x, FS, 0, AUTO))-ref
    rows.extend(['DSE Off', 'Smart Width Auto', hz, a, b] for hz, (a, b) in zip(HZ, stereo))
    write_csv(out/'pink.csv', ['room', 'controls', 'Hz', 'mid_dB', 'side_dB'], rows)

    # With Presets Off the direct path has no speaker or reflection filters.
    source = (root/CURRENT/'patch/contrast.inc').read_text().split('contour[] =')[1].split(';')[0]
    contour = [[float(a), float(b)] for a, b in re.findall(r'{\s*([\d.]+)f?,\s*(-?[\d.]+)', source)]
    frequencies = np.unique(np.r_[np.geomspace(2150, 21100, 460).round(), np.array(contour)[:, 0]])

    def response(flags):
        y = render(pulse(FS), FS, 5, flags)
        return abs(np.fft.rfft(y[:, 0]))

    baseline = response(0)
    gains = [np.interp(frequencies, np.arange(len(baseline)), 20*np.log10(response(v)/baseline))
             for v in CONTRAST.values()]
    write_csv(out/'contrast.csv', ['Hz', *CONTRAST], zip(frequencies, *gains))
    return contour


def difference(a, b):
    return db(np.sum(a*a)/np.sum(b*b))


def filter_tests(folder, render, name, room):
    """Inspect the two fitted files separately, then check the rendered centre."""
    def centre(suffix):
        rate, h = wavfile.read(folder/'assets/surround'/f'{name.lower()}{suffix}-48000.wav')
        if rate != FS or h.shape[1] != 4:
            raise ValueError('Expected four paths at 48 kHz')
        h = h.astype(float)
        return h[:, :2] + h[:, 2:]  # LL + RL, LR + RR

    front, reflections = centre(''), centre('-room')
    direct = abs(np.fft.rfft(front[:, 0], n=FS))
    level = 20*np.log10(direct/direct[1000])
    yield 'front_p95_abs_vs_1k_500_4000_Hz_dB', np.percentile(abs(level[500:4001]), 95)
    # Signed zero-lag interaural correlation in octaves of the reflection file.
    reflected = np.fft.rfft(reflections, n=FS, axis=0)
    for hz in OCTAVES:
        yield f'front_{hz}_Hz_vs_1k_dB', level[hz]
        lo, hi = np.ceil([hz/np.sqrt(2), hz*np.sqrt(2)]).astype(int)
        l, r = reflected[lo:hi].T
        yield f'reflections_{hz}_Hz_r', np.vdot(l, r).real/(np.linalg.norm(l)*np.linalg.norm(r))

    x = pulse(FS).astype('f')
    reference = runpy.run_path(str(folder/'test/rooms.py'))['reference'](x, FS, room)
    yield 'partition_error_dB', difference(render(x, FS, room)-reference, reference)


def treble_tests(render, room):
    """The fading high band over a held note from test/rooms.py, pooled over both ears."""
    t = np.arange(FS)/FS
    u = np.maximum(t-.2, 0)
    filt = signal.butter(5, (6500, 14000), fs=FS, btype='bandpass', output='sos')
    noise = signal.sosfilt(filt, np.random.default_rng(53).normal(size=(FS, 2)), axis=0)
    env = (1-np.exp(-2500*u))*(.4*np.exp(-150*u)+.6*np.exp(-5*u))
    x = .09*noise*env[:, None] + .024*np.sin(2*np.pi*1100*t[:, None])
    pair = np.stack([render(x, FS, room, AUTO | FULL | d) for d in (0, DYNAMICS)])
    start = FS//5 + arrival(render, FS, room)
    high = signal.sosfiltfilt(filt, pair, axis=1)
    low = signal.sosfiltfilt(signal.butter(4, 2200, fs=FS, output='sos'), pair, axis=1)

    def change(band, a, b):
        off, auto = band[:, start+a*FS//1000:start+b*FS//1000]
        return difference(auto, off)

    for ms in DECAY_MS:
        yield f'treble_{ms}_{ms+10}_ms_dB', change(high, ms, ms+10)
    yield 'treble_240_430_ms_dB', change(high, 240, 430)
    yield 'low_240_430_ms_dB', change(low, 240, 430)


def spatial_tests(render, rate, room):
    # Equal probes following eight 25 ms bursts, with or without a decaying bed.
    n = rate//2
    t = np.arange(n)/rate
    hit = np.zeros(n)
    hit[0] = .4
    noise = np.random.default_rng(1059).normal(0, .08, (8, n))
    dry = noise*(t < .025)
    wet = dry + noise*.18*np.exp(-11.5*(t-.025))*((t >= .025) & (t < .25))

    def after(prelude):
        x = np.vstack((prelude, np.column_stack((hit, hit))))
        y = render(x, rate, room)
        start = len(prelude)+1408  # 1280 analysis frames plus 128 limiter frames
        return y[start:start+10240]

    a, b = (after(np.repeat(bursts.reshape(-1, 1), 2, axis=1)) for bursts in (dry, wet))
    yield 'first_512_after_tails_dB', difference(b[:512], a[:512])
    yield 'later_after_tails_dB', difference(b[512:], a[512:])

    # The long detector needs diffuse stereo. Leave 250 ms for the filters to drain.
    stereo = np.random.default_rng(9109).normal(0, .07, (6*rate, 2))
    tail = stereo*10**(-3*np.arange(len(stereo))[:, None]/(6*rate))
    mono = np.repeat(tail[:, :1], 2, axis=1)
    ref = after(np.zeros((len(stereo)+n//2, 2)))
    for label, prelude in [('stereo_fade', tail), ('mono_fade', mono), ('steady_stereo', stereo)]:
        y = after(np.vstack((prelude, np.zeros((n//2, 2)))))
        yield f'first_512_after_{label}_dB', difference(y[:512], ref[:512])
        yield f'later_after_{label}_dB', difference(y[512:], ref[512:])

    # Direct and reflected energy, Dynamics Auto vs Off. Both runs use the
    # same Smart Width and Full range contour. Sum both ears before taking dB.
    flags = AUTO | FULL
    pair = np.stack([render(pulse(rate), rate, room, flags | gain) for gain in (0, DYNAMICS)])
    at = np.argmax(abs(pair[0]).max(axis=1))
    for label, band in [('mid', (700, 2600)), ('high', (6000, 14000))]:
        filt = signal.butter(4, band, 'bandpass', fs=rate, output='sos')
        y = signal.sosfiltfilt(filt, pair, axis=1)
        for stage, start, end in [('direct', -.002, .0025), ('reflected', .003, .065)]:
            off, auto = y[:, at+round(start*rate):at+round(end*rate)]
            yield f'{label}_{stage}_auto_dB', difference(auto, off)

    # The kick has a higher crest factor. The taps have a higher absolute peak.
    t = np.arange(4*rate)/rate
    u, v = np.maximum(t-1.3, 0), np.maximum(t-3, 0) % .09
    kick = .58*np.sin(2*np.pi*110*u)*np.exp(-115*u)
    taps = .025*np.sin(2*np.pi*150*v)*np.exp(-120*v)
    bed = .1*np.sin(2*np.pi*997*t)
    mono = np.where(t < 1, bed, 10**(-30/20)*(bed+kick))
    mono[t >= 2] = .24*bed[t >= 2]+taps[t >= 2]
    off, low, auto = (render(np.column_stack((mono, mono)), rate, room, flags | (d << 9))
                      for d in (0, 1, 3))
    for label, start, end in [('kick', 1.28, 1.5), ('taps', 3.5, 3.98)]:
        part = slice(round(start*rate), round(end*rate))
        x = mono[part]
        yield f'{label}_input_crest_dB', db(np.max(x*x)/np.mean(x*x))
        yield f'{label}_input_peak_dBFS', 20*np.log10(abs(x).max())
        yield f'{label}_auto_fraction_of_low', (np.linalg.norm((auto-off)[part]) /
                                                np.linalg.norm((low-off)[part]))

    # Smart Width Auto vs 100%. Keep the 3 ms double separate from uncorrelated backing.
    rng = np.random.default_rng(3433)

    def noise_band(lo, hi):
        sos = signal.butter(6, (lo, hi), fs=rate, btype='bandpass', output='sos')
        y = signal.sosfilt(sos, rng.normal(size=(2, 2*rate)))
        return .025*y/y.std(axis=1, keepdims=True)

    lead, other = noise_band(1300, 3750)
    mid, side = noise_band(475, 920)
    delay = np.roll(lead, round(.003*rate))
    m = lead+.5*mid
    s = .35*(np.r_[other[:rate], delay[rate:]]+.5*side)
    x = np.column_stack((m+s, m-s))

    def bands(mode):
        y = render(x, rate, room, mode)[rate:]
        power = abs(np.fft.rfft((y[:, 0]-y[:, 1])*np.hanning(rate)))**2
        return np.array([power[1500:3500].sum(), power[475:920].sum()])

    lead_db, backing_db = db(bands(AUTO)/bands(0))
    yield 'delayed_copy_side_dB', lead_db
    yield 'backing_side_dB', backing_db


def peak_test(render, rate, room):
    """The quarter-rate stress signal from test/rooms.py, measured before volume."""
    n = np.arange(rate)
    wave = .1*np.sin(.5*np.pi*np.minimum(1, np.minimum(n, rate-1-n)*2.4/rate))**2
    x = np.zeros((rate, 2))
    x[:, 0] = wave*np.cos(.5*np.pi*n)
    i = rate//8*4
    y = render(x, rate, room)[i:i+128].T.reshape(2, -1, 4).mean(axis=1)
    z = y[:, 0] - 1j*y[:, 1]
    amp = z[np.argmax(abs(z))]
    x[:, 0] = wave*np.cos(.5*np.pi*n + np.pi/4 - np.angle(amp))*1.065/abs(amp)
    # The calibrated source exceeds full scale. The renderer accepts floating-point input.
    yield 'source_sample_dBFS', 20*np.log10(abs(x).max())
    yield 'source_peak_dBTP', true_peak(x, 48, len(x)-48)
    # Signal a downstream volume cut in the reference run so the limiter sees headroom.
    raw, limited = (render(x, rate, room, cut=cut) for cut in (.5, 0))
    for label, y in [('with_headroom', raw), ('limited', limited)]:
        yield f'{label}_sample_dBFS', 20*np.log10(abs(y).max())
        yield f'{label}_peak_dBTP', true_peak(y, 48, len(y)-48)
    for ear, a, b in zip(('left', 'right'), limited.T, raw.T):
        yield f'{ear}_gain_dB', difference(a[i:i+128], b[i:i+128])


def sustained(render, rate, room, flags):
    """Measure the last second of a two-second signal with integer-Hz partials."""
    t = np.arange(2*rate)/rate
    for lo, gap, count in [(80, 3, 1), (162, 6, 4), (440, 3, 1), (440, 10, 3), (9100, 40, 1)]:
        x = np.zeros((len(t), 2))
        carriers = []
        for i, pan in enumerate(([1, .35], [.35, 1])):
            hz = lo+i*gap
            for k in range(1, count+1):
                tone = np.sin(k*(2*np.pi*hz*t+i*.75))/k
                x += tone[:, None]*pan
                carriers.append(hz*k)
        y = render(x*(.32/abs(x).max()), rate, room, flags)
        power = abs(np.fft.rfft(y[-rate:], axis=0))**2
        reference = power[carriers].sum()
        power[carriers] = 0
        yield f'residual_{lo}_{lo+gap}_{count}partials_dB', db(power[20:20001].sum()/reference)


def room_tests(render, rate, room):
    # 100% width, Dynamics and Spectral Contrast off.
    y = render(pulse(rate), rate, room)
    at = np.argmax(abs(y).max(axis=1))
    yield 'centre_arrival_frames', at-rate//3
    h = abs(np.fft.rfft(y, axis=0))
    balance = abs(20*np.log10(h[:, 0]/h[:, 1]))
    yield 'centre_p95_ear_gap_500_4000_Hz_dB', np.percentile(balance[500:4001], 95)
    yield 'centre_max_ear_gap_500_4000_Hz_dB', balance[500:4001].max()
    yield 'centre_max_ear_gap_4000_16000_Hz_dB', balance[4000:16001].max()
    direct = y[at-round(.001*rate):at+round(.0025*rate)]
    early = y[at+round(.0025*rate):at+round(.08*rate)]
    late = y[at+round(.08*rate):at+round(.25*rate)]
    l, r = np.fft.rfft(np.vstack((direct, early)), n=rate, axis=0)[500:4001].T
    yield 'first_80ms_p95_ear_gap_dB', np.percentile(abs(20*np.log10(abs(l)/abs(r))), 95)
    yield 'first_80ms_p95_phase_deg', np.percentile(abs(np.angle(l*r.conj(), deg=True)), 95)
    yield 'early_vs_direct_dB', difference(early, direct)
    yield 'late_vs_direct_dB', difference(late, direct)
    for label, section in [('early', early), ('late', late)]:
        l, r = section.T
        corr = signal.correlate(l, r)/(np.linalg.norm(l)*np.linalg.norm(r))
        lag = round(.001*rate)
        yield label+'_IACC', abs(corr[len(l)-1-lag:len(l)+lag]).max()
    left = render(pulse(rate, (1, 0)), rate, room)
    peak = np.argmax(abs(left), axis=0)
    yield 'hard_left_peak_lag_us', (peak[1]-peak[0])*1e6/rate
    near, far = left[peak[0]-round(.001*rate):peak[0]+round(.0025*rate)].T
    yield 'hard_left_direct_ear_gap_dB', difference(near, far)


def probes(root, out, delays):
    rows = []
    for version, room in delays:
        name = next(n for v, n, _, r, _ in settings() if (v, r) == (version, room))
        render = processor(root, version)
        for rate in (44100, FS):
            def record(mode, results):
                rows.extend([version, name, rate, mode, key, val] for key, val in results)
            record('100%', room_tests(render, rate, room))
            if version in ('2.1.4', CURRENT):
                record('115% Full range', sustained(render, rate, room, FIXED | FULL))
            if version == CURRENT:
                record('Preset', sustained(render, rate, room, PRESETS[name]))
                record('Stage tests', spatial_tests(render, rate, room))
                record('Peak test', peak_test(render, rate, room))
                if rate == FS:
                    record('Room filters', filter_tests(root/version, render, name, room))
                    record('Treble decay', treble_tests(render, room))
        if version == CURRENT:
            base = {}
            for rate in (44100, FS, 88200, 96000, 176400, 192000, 352800, 384000):
                y = render(pulse(rate), rate, room)
                level = db((abs(np.fft.rfft(y, axis=0)[20:20001])**2).sum(axis=1))
                if rate <= FS:
                    base[rate] = level
                reference = 48000 if rate == 44100 or rate % 48000 == 0 else 44100
                if rate == FS:
                    for r in (44100, FS):
                        rows.append([version, name, r, '100%', 'max_vs_48000_Hz_dB',
                                     abs(base[r]-level).max()])
                elif rate > FS:
                    rows.append([version, name, rate, '100%', f'max_vs_{reference}_Hz_dB',
                                 abs(level-base[reference]).max()])
    write_csv(out/'probes.csv', ['version', 'room', 'Hz', 'controls', 'test', 'value'], rows)


def summary(out):
    """Recover all plotted values and summary statistics from the published CSVs."""
    def read(file):
        with (out/file).open() as f:
            return list(csv.reader(f))[1:]

    music_rows = read('music.csv')
    pink = read('pink.csv')
    probes = {(name, key): float(value) for v, name, rate, mode, key, value in read('probes.csv')
              if v == CURRENT and int(rate) == FS and mode in ('Room filters', 'Treble decay')}
    contrast = np.array(read('contrast.csv'), float)
    manifest = json.loads((out/'manifest.json').read_text())
    clips = list(manifest['clips'])

    def data(version, name, mode):
        rows = [r for r in music_rows if r[1:4] == [version, name, mode]]
        if [r[0]+'.raw' for r in rows] != clips:
            raise ValueError(f'Missing or misaligned excerpts for {version} {name} {mode}')
        return np.array([r[5:] for r in rows], float)

    def stats(x):
        tone = x[:, 3]
        return dict(table=[x[:, 1].max(), np.median(x[:, 2]), np.median(tone)],
                    spread=np.percentile(tone, [10, 90, 100]).tolist())

    def noise_levels(name, mode):
        noise = np.array([r[3:] for r in pink if r[:2] == [name, mode]], float)
        return dict(mid=noise[:, 0], side=noise[:, 1])

    def series(name, mode):
        x = data(CURRENT, name, 'Preset' if mode == 'Preset' else '115% '+mode)
        a, b, c = np.percentile(x[:, 4:], [10, 50, 90], axis=0)
        result = dict(**stats(x), lo=a, music=b, hi=c, **noise_levels(name, mode))
        if mode != 'Preset':
            off = data(CURRENT, name, '115% Off')
            result['pair'] = np.median(x[:, 4:]-off[:, 4:], axis=0)
        return result

    bypass = stats(data('', 'Bypass', ''))
    presets = {name: series(name, 'Preset') for name in ROOMS}
    components = {name: dict(**noise_levels(name, 'Auto vs 100%'),
                             correlation=[probes[name, f'reflections_{f}_Hz_r'] for f in OCTAVES],
                             decay=[probes[name, f'treble_{t}_{t+10}_ms_dB'] for t in DECAY_MS])
                  for name in ROOMS}
    sets = {}
    for i, mode in enumerate(CONTRAST, 1):
        sets[mode] = {name: series(name, mode) for name in ROOMS}
        sets[mode].update(Bypass=bypass, response=contrast[:, i])
    history = [dict(version=v, room=n, **stats(data(v, n, m)))
               for v, n, m, _, _ in settings() if m == '100%']
    studio, spatial = (data(CURRENT, name, 'Preset')[:, 3] for name in ROOMS)
    values = dict(hz=HZ, contour=manifest['contour'], f=contrast[:, 0], sets=sets,
                  presets=presets, history=history, components=components, octaves=OCTAVES,
                  decay_ms=[t+5 for t in DECAY_MS], count=len(clips),
                  closer=int(np.sum(studio < spatial)))

    def numbers(obj):
        if isinstance(obj, np.ndarray):
            return obj.round(7).tolist()
        raise TypeError(type(obj))

    (out/'summary.json').write_text(json.dumps(values, default=numbers, allow_nan=False,
                                               separators=(',', ':'))+'\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out', type=Path)
    parser.add_argument('--clips', type=Path)
    parser.add_argument('--jobs', type=int, default=4)
    parser.add_argument('--summarise', action='store_true', help='Read existing CSVs only')
    args = parser.parse_args()
    out = args.out
    if args.summarise:
        summary(out)
        return
    out.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        for version in REVISIONS:
            build(root, version)
        delays = {(v, r): arrival(processor(root, v), FS, r)
                  for v, _, m, r, _ in settings() if m == '100%'}
        contour = curves(root, out)
        probes(root, out, delays)
        clips = music(root, out, args.clips, args.jobs, delays) if args.clips else {}
        manifest = dict(revisions=REVISIONS, clips=clips, contour=contour,
                        python=platform.python_version(), numpy=np.__version__, scipy=scipy.__version__,
                        compiler=subprocess.check_output(['cc', '--version'], text=True).splitlines()[0])
        (out/'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n')
        if clips:
            summary(out)


if __name__ == '__main__':
    main()
