"""Check the DSE room responses, routing and reconstructed peaks.

Run python3 test/rooms.py with NumPy and SciPy. An optional argument is the
previous patch directory for a bitwise Studio comparison.
"""
import ctypes as C
from functools import cache
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np
from scipy import signal


ROOT = Path(__file__).resolve().parents[1]
ROOMS = {4: 'studio', 3: 'spatial'}
ASSETS = ROOT/'assets/surround'
RATES = (44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000)
AUTO = (31 << 3) | 256
DRIVER = r'''
#include "peq.h"
#include <fenv.h>
long long now_ns(void) { return 0; }
int run(float *x, unsigned n, int rate, int id, int flags, unsigned block, float cut, int check_fp) {
    stereo_dsp d;
    stereo_reset(&d, rate);
    int setting = flags;
    d.cut = cut;
    if (id) {
        d.room = room_prepare(room_key(rate, id));
        if (!d.room) return 0;
        setting |= FEED_SURROUND | (id << ROOM_SHIFT);
    }
    int errors = FE_INVALID | FE_DIVBYZERO | FE_OVERFLOW | FE_UNDERFLOW;
    if (check_fp) feclearexcept(errors);
    unsigned sizes[] = {1, 511, 17, 1024, 4037, 4096, 177, 2048, 3};
    for (unsigned i = 0; n; ++i) {
        unsigned m = block ? block : sizes[i % (sizeof sizes / sizeof *sizes)];
        if (m > n) m = n;
        stereo_run(&d, x, m, setting);
        n -= m;
        x += 2 * m;
    }
    int ok = !id || d.room != 0;
    free(d.room);
    return ok && (!check_fp || !fetestexcept(errors));
}
'''


def compile_filter(folder, baseline=None):
    patch = baseline or ROOT/'patch'
    lib = folder/('old.so' if baseline else 'rooms.so')
    subprocess.run(['cc', '-O2', '-shared', '-fPIC', '-ffp-contract=off', '-DPEQ_HOST',
                    f'-DPEQ_ROOT="{folder}"', '-I', patch, patch/'room_loader.c', patch/'stereo.c',
                    patch/'surround.c', patch/'crossfeed.c', '-xc', '-', '-lm', '-pthread',
                    '-o', lib], input=DRIVER, text=True, check=True)
    run = C.CDLL(str(lib)).run
    run.argtypes = [np.ctypeslib.ndpointer(np.float32, ndim=2, flags='C_CONTIGUOUS'),
                    C.c_uint, C.c_int, C.c_int, C.c_int, C.c_uint, C.c_float, C.c_int]

    def process(x, rate, room, flags=0, block=0, cut=0, check_fp=False):
        y = np.array(x, dtype=np.float32, order='C', copy=True)
        assert run(y, len(y), rate, room, flags, block, cut, check_fp)
        return y
    return process


@cache
def halfband(rate, edge, k):
    h = signal.remez(4*k-1, [0, edge, rate/2-edge, rate/2], [1, 0], fs=rate, grid_density=64)
    h[::2] /= 2*h[::2].sum()
    h[1::2] = 0
    h[2*k-1] = .5
    return np.r_[0., h]  # align the centre with the even samples


def reference(x, rate, room):
    base = 44100 if rate % 44100 == 0 else 48000
    stages = [(2*base, 20000, 48 if base == 44100 else 28), (176400, 23000, 9),
              (352800, 23000, 5)][:int(np.log2(rate//base))]
    # The impulse and steady noise keep the reflection level constant.
    # Sum the two responses independently of the player's FFT partitions.
    assert np.array_equal(x[:, 0], x[:, 1])
    def paths(suffix):
        wav = ASSETS/f'{ROOMS[room]}{suffix}-48000.wav'
        y = np.fromfile(wav, '<f4', offset=56).astype(float).reshape(-1, 4)
        if base == 44100:
            # Align input frame 20 with output frame 19. The first output
            # samples the kernel 19*160 - 20*147 = 100 taps before centre.
            kernel = 147*signal.firwin(2*48*160+1, 1/160, window=('kaiser', 12))
            y = signal.upfirdn(np.pad(kernel, (100, 0)), y, 147, 160, axis=0)[48:]
        return y
    h, front = paths('-room'), paths('')
    h[:len(front)] += front
    h *= .5012 * 44100/base
    delay = 19 if base == 44100 else 20
    low = x.astype(float)
    if stages:
        h[delay, (0, 3)] -= 1
    for stage in reversed(stages):
        low = signal.upfirdn(halfband(*stage), low, down=2, axis=0)
    # Sum the two speakers at each ear using full, unpartitioned convolutions.
    y = np.column_stack([sum(signal.fftconvolve(low[:, s], h[:, 2*s+ear]) for s in (0, 1))
                         for ear in (0, 1)])
    for stage in stages:
        y = signal.upfirdn(2*halfband(*stage), y, up=2, axis=0)
        delay = 2*delay + 4*stage[2]
    y = y[:len(x)]
    if stages:
        y[delay:] += x[:-delay]
    delay = 1280*(rate//base) + 128  # analysis windows and full-rate lookahead
    y = np.pad(y, ((delay, 0), (0, 0)))[:len(x)]
    return y


def true_peak_db(x):
    # Independent 16x reconstruction with a single long windowed sinc.
    h = signal.firwin(2*16*48+1, 1/16, window=('kaiser', 10))
    y = signal.resample_poly(x.astype(float), 16, 1, axis=0, window=h)
    return 20*np.log10(np.max(abs(y)))


def intersample(process, rate, speaker, room):
    # Phase a quarter-rate tone at the louder ear halfway between samples.
    # Taper both ends so neither a click nor truncation sets the peak.
    n = np.arange(rate)
    wave = .1*np.sin(.5*np.pi*np.minimum(1, np.minimum(n, rate-1-n)*2.4/rate))**2
    x = np.zeros((rate, 2))
    x[:, speaker] = wave*np.cos(.5*np.pi*n)
    i = rate//8*4
    y = process(x, rate, room)[i:i+128].T.reshape(2, -1, 4).mean(axis=1)
    z = y[:, 0] - 1j*y[:, 1]
    amp = z[np.argmax(abs(z))]
    x[:, speaker] = wave*np.cos(.5*np.pi*n + np.pi/4 - np.angle(amp))*1.065/abs(amp)
    # A following software volume can already provide the headroom.
    raw = process(x, rate, room, cut=.5)
    assert np.max(abs(raw)) < 10**(-1/20) and true_peak_db(raw) > .4
    # Keep the detector input identical. Scaling the stimulus can move
    # quiet FFT bins across the silence floor of the adaptive return.
    assert np.array_equal(process(x, rate, room, cut=.25), raw)
    y = process(x, rate, room)
    db = true_peak_db(y)
    assert -1.1 < db <= -.999, (rate, room, speaker, db)
    # Neither ear should change relative to the other under gain reduction.
    a, b = y[i:i+128], raw[i:i+128]
    assert np.max(abs(a[:, 0]*b[:, 1] - a[:, 1]*b[:, 0])) < 1e-6


def linked_peak(process, rate):
    # A hot impulse on the right can put a step in a steady high tone
    # on the left. Check between samples through the room's gain change.
    n = np.arange(640)
    x = np.zeros((2912, 2))
    wave = .887*np.sin(.5*np.pi*np.minimum(1, np.minimum(n, 639-n)/128))**2
    x[:640, 0] = wave*np.cos(2*np.pi*(n-320)*5/12 + 11*np.pi/16)
    x[384, 1] = 4
    for volume in (1, .25):
        for phase in (0, 12, 13, 31):
            # Allow for DSE's fixed gain and a following software volume.
            source = np.roll(x, phase, axis=0)/(.5012*volume)
            y = process(source, rate, 5, cut=1-volume)*volume
            peak = true_peak_db(y)
            assert -1.1 < peak <= -.999, (rate, phase, volume, peak)


def room_response(process, rate, room):
    # Measure the adaptive stage itself. Two separate hard pans do not
    # add up to the response to an instrument panned to the centre.
    factor = rate//44100
    base = rate//factor
    x = np.zeros((rate//2, 2), dtype='f')
    at = rate//10 + 43
    x[at, 0] = .3
    contrast(process, rate, room, x+x[:, ::-1])
    width = (18 << 3) | 256  # 115%, Smart
    flags = width | (1 << 9)  # Dynamics Low
    left, right, centre = (process(v, rate, room, flags) for v in (x, x[:, ::-1], x+x[:, ::-1]))
    near = np.argmax(abs(left[:, 0]))
    far = near + (11 if base == 44100 else 12)*factor
    assert np.argmax(abs(left[:, 1])) == np.argmax(abs(right[:, 0])) == far
    assert np.argmax(abs(right[:, 1])) == near and np.all(np.argmax(abs(centre), axis=0) == near)
    if factor == 1:
        assert near-at == (1427 if base == 44100 else 1428)
        # An unrelated backing must not change a held centre or its decay.
        # Swap the backing's polarity and average to cancel its own response.
        # Leave Dynamics off so the onset cannot lift the direct sound.
        t = np.arange(rate)/rate
        held = np.sin(2*np.pi*1800*t) + np.sin(2*np.pi*3770*t)
        voice = .04*held[:, None] * [1, 1]
        bed = .06*np.sin(2*np.pi*6000*t) * ((t > .25) & (t < .65))
        side = bed[:, None] * [1, -1]
        alone, a, b = (process(v, rate, room, width) for v in (voice, voice+side, voice-side))
        assert np.max(abs((a+b)*.5-alone)) < 1e-6

        # Check narrow cancellations at either ear, including between the
        # frequency bins used to fit the room. Use a linear centre impulse.
        mono = process(x+x[:, ::-1], rate, room)
        l, r = np.fft.rfft(mono, n=rate, axis=0)[250:16001].T
        assert np.max(abs((l-r)/(l+r))) < .17
        imbalance = np.max(abs(20*np.log10(abs(l/r))))
        assert imbalance < (1.9 if room == 3 else 2), (rate, room, imbalance)
        # A dip at both ears leaves their ratio unchanged. Check the full
        # 500–3500 Hz span at 1 Hz spacing, including the comb near 1.8 kHz.
        def ripple(left, right, lo=500, hi=3500):
            power = (abs(left)**2 + abs(right)**2)[lo-250:hi+1-250]
            return np.ptp(10*np.log10(power))

        span = ripple(l, r)
        assert span < (3.2 if room == 3 else 2.5), (rate, room, span)
        # Include the narrow cancellation common to both ears near 10.16 kHz.
        for lo, hi, limit in ((3500, 8500, 3.7 if room == 3 else 2.8),
                              (8500, 16000, 4.1 if room == 3 else 3.6)):
            span = ripple(l, r, lo, hi)
            assert span < limit, (rate, room, lo, span)
        if room == 3:
            # Full range contrast can deepen the dip near 3.5 kHz.
            preset = process(x+x[:, ::-1], rate, room, AUTO | (3 << 9) | (1 << 14))
            l, r = np.fft.rfft(preset, n=rate, axis=0)[250:16001].T
            span = ripple(l, r)
            assert span < 3.15, (rate, room, span)
            span = ripple(l, r, 8500, 16000)
            assert span < 4, (rate, room, span)

        # Test all four delay lanes in both directions and both limits.
        # Compare the settled side energy with Smart Width off.
        a, b = np.random.default_rng(3204).normal(0, .05, (2, rate//2))
        delays = [np.roll(a, sign*d) for d in (1, 2, 3, 4, rate//200) for sign in (-1, 1)]
        for r, detail in [(a, False), (.75*a, False), (-a, False),
                          *((delayed, False) for delayed in delays),
                          (.5*a+.7*b, True)]:
            stereo = np.column_stack((a, r))
            if detail:
                stereo = np.pad(stereo, ((0, rate//8), (0, 0)))  # let the room ring out
            plain, smart = (process(stereo, rate, room, f)[rate//4:] for f in (0, width))
            if detail:
                side = [np.sum((y[:rate//4, 0]-y[:rate//4, 1])**2) for y in (plain, smart)]
                lo, hi = (1.04, 1.07) if room == 4 else (1.07, 1.10)
                assert lo < side[1]/side[0] < hi, (rate, room, side[1]/side[0])
                # After the front has drained, only reflections remain. Widening
                # before the room split would change this tail as well.
                tail = slice(-rate//25, None)
                assert np.max(abs(plain[tail])) > 1e-5
                assert np.max(abs(plain[tail]-smart[tail])) < 1e-7
            else:
                assert np.max(abs(plain-smart)) < 1e-6
    sos = signal.butter(3, (480, 3500), 'bandpass', fs=rate, output='sos')
    split = near + round(.0025*rate)
    targets = (13.65, 10.25, 10.85) if room == 3 else (16.35, 12.8, 13.3)
    for y, target in zip((centre, left, right), targets):
        z = signal.sosfiltfilt(sos, y, axis=0)
        ratio = 10*np.log10(np.sum(z[:split]**2)/np.sum(z[split:]**2))
        assert abs(ratio-target) < .75, (rate, ratio)
    if rate == 48000:
        # Every long partition must carry its own upper bins and preserve
        # the measured waveform after the input gains have been applied.
        name = ROOMS[room]
        wet = np.fromfile(ASSETS/f'{name}-room-48000.wav', '<f4', offset=56).reshape(-1, 4)
        if room == 3:
            # Of the centred source's 3–30 ms ear-difference energy,
            # about 43% arrives in the first 10 ms. Frame 20 is time zero.
            side = wet @ [1, -1, 1, -1]
            share = np.sum(side[164:500]**2)/np.sum(side[164:1460]**2)
            assert .42 < share < .44, share
        for start in range(2048, len(wet), 2048):
            a = wet[start:start+2048]
            i = near-20+start
            b = np.column_stack((left[i:i+2048], right[i:i+2048]))
            assert np.corrcoef(a.ravel(), b.ravel())[0, 1] > .999, start


def rate_match(process):
    # Compare the rendered responses directly. A reference convolution using
    # the same resampling kernel cannot expose roll-off near 20 kHz.
    for room in ROOMS:
        levels = []
        for rate in (44100, 48000):
            x = np.zeros((rate//2, 2))
            x[rate//10] = .25
            y = process(x, rate, room, check_fp=True)
            levels.append(np.linalg.norm(np.fft.rfft(y, n=rate, axis=0)[20:20001], axis=1))
        delta = 20*np.log10(levels[0]/levels[1])
        assert np.max(abs(delta)) < .03, (room, np.argmax(abs(delta))+20, np.max(abs(delta)))

        # The centred impulse leaves Smart Width idle. Play the same
        # two panned notes near a band edge through each preset's Auto mix.
        flags = AUTO if room == 4 else AUTO | (3 << 9) | (1 << 14)
        for low, high in ((940, 1050), (1000, 1100), (6300, 6600)):
            levels = []
            for rate in (44100, 48000):
                t = np.arange(2*rate)/rate
                a = .085*np.sin(2*np.pi*low*t)
                b = .085*np.sin(2*np.pi*high*t+.75)
                x = np.column_stack((a+.27*b, b+.27*a))
                y = process(x, rate, room, flags, check_fp=True)[-rate:]
                tones = np.fft.rfft(y, axis=0)[[low, high]]/rate
                levels.append([np.linalg.norm(tones), np.linalg.norm(tones[:, 0]-tones[:, 1])])
            delta = 20*np.log10(np.divide(*levels))
            assert np.max(abs(delta)) < .05, (room, low, high, delta)


def reflections(process, rate, room):
    # Probe the same room before and after eight dry bursts, then those
    # same bursts with a 600 ms decay. Leave time for each response to end.
    n = rate//2
    t = np.arange(n)/rate
    hit = np.zeros(n)
    hit[0] = .4
    noise = np.random.default_rng(1059).normal(0, .08, (8, n))
    dry = noise*(t < .025)
    tail = .18*np.exp(-11.5*(t-.025))*((t >= .025) & (t < .25))
    wet = dry + noise*tail
    x = np.vstack((hit, dry, hit, wet, hit, dry, hit)).ravel()
    # Skip the analysis and limiter delays, retaining the FIR onset.
    y = process(np.column_stack((x, x)), rate, room, 0, check_fp=True)[1280+128:]

    def probe(index):
        return y[index*n:index*n+10240]

    ref = probe(0)
    assert np.max(abs(probe(9)-ref)) < 1e-6
    if room == 4:
        assert np.max(abs(probe(18)-ref)) < 1e-6
        return
    # The front and first reflection partition stay intact. Both ears
    # and both banks keep one gain through the rest of this response.
    def late_gain(after):
        assert np.max(abs(after[:512]-ref[:512])) < 1e-6
        gain = np.linalg.norm(after[512:])/np.linalg.norm(ref[512:])
        assert np.max(abs(after[512:]-gain*ref[512:])) < 1e-6
        return gain

    assert .80 <= late_gain(probe(18)) < .90
    assert np.linalg.norm(probe(27)[512:]) > .95*np.linalg.norm(ref[512:])

    # A six-second decay falls only about .2 dB per window. Probe early
    # and well into the tail, leaving a quarter second for the FIR to drain.
    stereo = np.random.default_rng(9109).normal(0, .07, (6*rate, 2))
    long_tail = stereo*10**(-3*np.arange(len(stereo))[:, None]/(6*rate))

    def after(x):
        stream = np.vstack((x, np.zeros((n//2, 2)), np.column_stack((hit, hit))))
        return process(stream, rate, room, 0, check_fp=True)[-n+1280+128:][:len(ref)]

    # The same slow drop on a single centred source is also a mix fade.
    fade = np.repeat(long_tail[:, :1], 2, axis=1)
    assert np.max(abs(after(fade)-ref)) < 1e-6
    assert np.max(abs(after(stereo)-ref)) < 1e-6
    assert np.max(abs(after(long_tail[:3*rate//10])-ref)) < 1e-6
    for end in (2*rate, 6*rate):
        assert .80 <= late_gain(after(long_tail[:end])) < .86

    # Dither after a wet passage cannot prolong the trim. Let the dither's
    # own reflections finish before probing the next hit.
    def paused(gap):
        x = np.vstack((np.repeat(wet.reshape(-1, 1), 2, axis=1), gap, np.column_stack((hit, hit))))
        return process(x, rate, room, 0)[-n+1280+128:][:len(ref)]

    gap = np.zeros((6*n, 2))
    silent = paused(gap)
    assert np.max(abs(silent-ref)) < 1e-6
    rng = np.random.default_rng(9384)
    gap[:-n//2] = np.rint(rng.triangular(-1, 0, 1, gap[:-n//2].shape))/32768
    assert np.max(abs(paused(gap)-silent)) < 1e-6

    # Almost opposite channels can leave roundoff in the centre power.
    # A decaying side must not turn that into evidence of a centre tail.
    mid = 3e-7*(np.sin(2*np.pi*t*440)+.5*np.cos(2*np.pi*t*1800))
    side = .05*np.sin(2*np.pi*t*400)*((t < .025)+tail)
    quiet = np.vstack([np.column_stack((mid+side, mid-side))]*8+[np.column_stack((hit, hit))])
    check = process(quiet, rate, room, 0)[8*n+1280+128:]
    assert np.max(abs(check[:len(ref)]-ref)) < 1e-6


def spatial_depth(process, rate):
    # Play the same short stereo phrase after dry hits, long tails and
    # silence. Leave 250 ms for the previous room to drain. Measure just
    # the reflected difference once the direct sound has passed.
    n = rate//4
    t = np.arange(n)/rate
    rng = np.random.default_rng(5213)
    hits = rng.normal(0, .09, (12, n))
    phrase = rng.normal(0, .08, (2*n, 2))
    phrase[n//5:] = 0

    def tail(envelope, pause):
        lead = (hits*envelope).ravel()
        x = np.vstack((np.column_stack((lead, lead)), np.zeros((pause, 2)), phrase))
        # Skip the pipeline delay and allow the 512-tap front to drain.
        start = -len(phrase) + 1280 + 128 + n//5 + 600
        y = process(x, rate, 3, check_fp=True)[start:]
        return np.linalg.norm(y[:, 0]-y[:, 1])

    ref = tail(0, n)
    dry = 20*np.log10(tail(t < .02, n)/ref)
    wet = 20*np.log10(tail(np.exp(-10*t), n)/ref)
    # Match the phrase offset within the analysis hop for each comparison.
    fresh = 20*np.log10(tail(np.exp(-10*t), 3*rate)/tail(0, 3*rate))
    assert .02 < dry < .1 and -2.1 < wet < -1.7 and abs(fresh) < .002, (rate, dry, wet, fresh)


def contrast(process, rate, room, impulse):
    # Divide out the room at each ear. The gap between contours stays flat.
    hz = [1000, 2675, 3063, 3547, 4004, 4581, 5470, 6236, 7398, 7730, 8076, 13028]

    def response(word):
        y = process(impulse, rate, room, word << 14)
        return np.fft.rfft(y, n=rate, axis=0)[hz]

    off = response(0)
    # Soften the first two crests without changing the dips or the 5.5 kHz peak.
    for mode in (1, 2):
        ratio = response(mode)/off
        db = 20*np.log10(abs(ratio))
        target = [0, -.208, .195, -.523, .202, -.752, .343, -.807, 0, 0, 0, .298 if mode == 1 else 0]
        assert np.max(abs(db.T-target)) < .05, (rate, room, mode, db)
        assert np.max(abs(np.angle(ratio))) < .001


def pink_pair(rate, n):
    rng = np.random.default_rng(1173)
    freq = np.fft.rfftfreq(n, 1/rate)
    pink = np.fft.rfft(rng.normal(size=(2, n)))/np.sqrt(np.maximum(freq, 18))
    a, b = np.fft.irfft(pink)
    return a*.035/a.std(), b*.0175/b.std()


def treble(process):
    # Figure 3 uses 10 s of 48 kHz pink noise with the sides 6 dB below
    # the centre. Match overall loudness to include the room's own lift.
    rate = 48000
    mid, side = pink_pair(rate, 10*rate)
    x = np.column_stack((mid+side, mid-side)).astype('f')
    weight = [[1.53512485958697, -2.69169618940638, 1.19839281085285,
               1, -1.69065929318241, .73248077421585],
              [1, -2, 1, 1, -1.99004745483398, .99007225036621]]

    def levels(y):
        y = y[rate//2:19*rate//2].astype(float)
        # K-weighted 400 ms windows at 100 ms steps. All pass the loudness gate.
        power = (signal.sosfilt(weight, y, axis=0)**2).sum(axis=1).reshape(-1, 4800).mean(axis=1)
        energy = np.convolve(power, np.ones(4)/4, 'valid').mean()
        f, psd = signal.welch(y[:, 0]-y[:, 1], rate, nperseg=16384)
        centres = 1000*2**(np.arange(-3, 13)/3)  # 500 Hz to 16 kHz
        bands = [psd[(f > hz*2**(-1/6)) & (f <= hz*2**(1/6))].sum() for hz in centres]
        return 10*np.log10(np.array(bands)/energy)

    ref = levels(x)
    flags = (18 << 3) | 256 | (1 << 9)  # 115%, Smart Width, Dynamics Low
    for room in ROOMS:
        for mode, target in enumerate((.625, .656, .665)):  # Off, Full range, Presence only
            y = process(x, rate, room, flags | (mode << 14))[1428:]
            gain = levels(y)-ref
            assert gain.max() <= .665, (room, mode, gain)
            # The treble peaks in the 10 kHz band with each contrast setting.
            assert gain[-3] == gain[-5:].max(), (room, mode, gain)
            assert abs(gain[-3]-target) < .001, (room, mode, gain[-3])
            if room == 3:
                # Spatial Auto opens the backing around 1.6 kHz without
                # also doubling the boost around the 10 kHz room peak.
                auto = process(x, rate, room, AUTO | (1 << 9) | (mode << 14))[1428:]
                change = levels(auto)-ref
                assert .25 < change[5]-gain[5] < .5, (mode, change)
                assert change[-5:].max() < .665, (mode, change)


def balance(process, rate, room):
    delay = 1428 if rate == 48000 else 1427
    width = (18 << 3) | 256

    def render(x, dynamics=1):
        return process(x, rate, room, width | (dynamics << 9))[delay:]

    # Reverse the backing under an unchanged centre. The half-sum and
    # half-difference reveal a dip that a stereo average can conceal.
    mid, side = pink_pair(rate, 4*rate)
    x = np.column_stack((mid+side, mid-side))
    left, right = render(x), render(x[:, ::-1])
    centre = np.column_stack((mid, mid))

    def transfer(y, source, hz):
        cut = slice(rate//2, 7*rate//2)
        f, psd = signal.welch(y[cut], rate, nperseg=16384, axis=0)
        _, ref = signal.welch(source[cut], rate, nperseg=16384, axis=0)
        band = (f > hz*2**(-1/6)) & (f <= hz*2**(1/6))
        return 10*np.log10(psd[band].sum(axis=0)/ref[band].sum(axis=0))

    mono = render(centre)
    tilt = transfer(mono, centre, 50) - transfer(mono, centre, 1587)
    assert np.max(abs(tilt)) < .6, (rate, tilt)
    for hz, limit in [(1587, .7), (8000, .5)]:
        vocal = transfer(.5*(left+right), centre, hz)
        backing = transfer(.5*(left-right), np.column_stack((side, -side)), hz)
        assert np.max(abs(backing-vocal)) < limit, (room, rate, hz, backing-vocal)

    # Isolate the width control from the room's own treble and overall gain.
    # Compare L-R at 115% and 100%, with Dynamics Low in both renders.
    normal = process(x, rate, room, 1 << 9)[delay:]
    assert np.max(abs(left.sum(axis=1)-normal.sum(axis=1))) < 1e-6
    wide = left[:, 0]-left[:, 1]
    plain = normal[:, 0]-normal[:, 1]
    studio = (.22, .28, .365, .25, .39, .215)
    spatial = (.64, .47, .48, .36, .41, .18)
    for hz, target in zip((4000, 6350, 8000, 10080, 12700, 16000), studio if room == 4 else spatial):
        added = transfer(wide, plain, hz)
        assert abs(added-target) < .03, (room, rate, hz, added)

    # A kick under two held notes. Compare the first 10 ms, then check
    # the detector has let go and the bed is back at its original level.
    t = np.arange(2*rate)/rate
    u = np.maximum(t-1, 0)
    kick = .18*np.exp(-25*u)*np.sin(2*np.pi*(68*u + 1.7*(1-np.exp(-94*u))))
    bed = .045*(np.cos(2*np.pi*630*t) + np.sin(2*np.pi*1587*t))
    x = np.column_stack((bed+kick, bed+kick))
    off, low, high = (render(x, i) for i in range(3))
    hit = slice(rate, rate+rate//100)
    peaks = [np.max(abs(y[hit])) for y in (off, low, high)]
    assert 1.05*peaks[0] < peaks[1] < peaks[2]/1.05 < 1.32*peaks[0], (rate, peaks)
    for start in (rate//2, rate+rate//10):
        steady = slice(start, start+rate//10)
        assert np.max(abs(off[steady]-high[steady])) < .0001


def quiet_gap(process, rate):
    # After independent channels and a three-second pause, Auto should
    # give the same stereo entrance as a fresh start. Dither at 16 bits
    # must not set the width or count as a series of room decays.
    rng = np.random.default_rng(9384)
    n = rate//2
    mid, side = rng.normal(0, .04, (2, n))
    phrase = np.column_stack((mid+.5*side, mid-.5*side))
    prior = rng.normal(0, .04, (n, 2))
    quiet = np.zeros((3*rate, 2))
    dither = np.rint(rng.triangular(-1, 0, 1, quiet.shape))/32768
    for room in (0, 3, 4, 5):
        def render(start, gap):
            x = np.vstack((start, gap, phrase))
            y = process(x, rate, room, AUTO)
            if np.any(gap):
                assert np.any(y[2*rate:3*rate])  # Keep the quiet samples themselves.
            return y[-n+rate//10:]

        fresh = render(np.zeros_like(prior), quiet)
        for gap in (quiet, dither):
            error = np.linalg.norm(render(prior, gap)-fresh)/np.linalg.norm(fresh)
            assert error < .0003, (rate, room, error)


def auto_dynamics(process, rate, room):
    # A strong hit after a 30 dB level drop needs less help than the
    # softer taps that follow. Change level without a gap or reset.
    t = np.arange(4*rate)/rate
    u = np.maximum(t-1.3, 0)
    kick = .58*np.sin(2*np.pi*110*u)*np.exp(-115*u)
    v = np.maximum(t-3, 0) % .09
    taps = .025*np.sin(2*np.pi*150*v)*np.exp(-120*v)
    bed = .1*np.sin(2*np.pi*997*t)
    mono = np.where(t < 1, bed, 10**(-30/20)*(bed+kick))
    mono[t >= 2] = .24*bed[t >= 2]+taps[t >= 2]
    x = np.column_stack((mono, mono))
    flags = AUTO | ((1 << 14) if room else 0)
    off, low, auto = (process(x, rate, room, flags | (d << 9)) for d in (0, 1, 3))
    assert np.array_equal(auto, process(x, rate, room, flags | (3 << 9), block=1024))

    def fraction(a, b):
        use = slice(round(a*rate), round(b*rate))
        reference = np.linalg.norm(low[use]-off[use])
        assert reference > .001
        return np.linalg.norm(auto[use]-off[use])/reference

    hit, soft = fraction(1.28, 1.5), fraction(3.5, 3.98)
    assert .24 < hit < .31 and .85 < soft < 1.001, (rate, room, hit, soft)

    # A 53 ms gap used to reset the room's meter while leaving the
    # sample path at full lift. Both should retire the old level gradually.
    if rate <= 48000:
        t = t[:2*rate//3]
        mono = np.where(t < .5, .2*np.sin(1000*np.pi*t),
                        .25*np.sin(2000*np.pi*np.maximum(t-.553, 0)))
        lifts = []
        for offset in (0, 64, 128, 192):
            x = np.pad(np.column_stack((mono, mono)), ((offset, 0), (0, 0)))
            off, low, auto = (process(x, rate, room, flags | (d << 9)) for d in (0, 1, 3))
            lifts.append(fraction(.5, 2/3))
        assert .45 < min(lifts) and max(lifts) < .82 and np.ptp(lifts) < .13, (rate, room, lifts)


def treble_attacks(process, rate):
    def change(y, start, a, b):
        section = y[:, start+round(a*rate):start+round(b*rate)]
        off, auto = np.sum(section**2, axis=1)
        return 10*np.log10(auto/off)

    # Check the direct attack and its reflection separately in each ear.
    # A centred hit and either pan must get the same upper-band treatment.
    at = rate//3
    flags = AUTO | (1 << 14)  # Smart Width Auto and Full range
    # Leave over half a second for the attack detector to decay into silence.
    x = np.zeros((rate, 2))
    for room in (3, 4):
        for pan in ((1, 0), (0, 1), (1, 1)):
            x[at] = np.array(pan)*.28
            pair = np.stack([process(x, rate, room, flags | (d << 9), check_fp=True) for d in (0, 3)])
            start = np.argmax(abs(pair[0]).max(axis=1))
            for band in ((6000, 14000), (700, 2600)):
                sos = signal.butter(4, band, 'bandpass', fs=rate, output='sos')
                y = signal.sosfiltfilt(sos, pair, axis=1)

                direct = change(y, start, -.002, .0025)
                reflected = change(y, start, .003, .065)
                if room == 3 and band[0] == 6000:
                    assert np.all((.10 < direct) & (direct < .18)), direct
                    assert np.all((-1.8 < reflected) & (reflected < -1.4)), reflected
                else:
                    assert np.all(direct > .20), direct
                    assert np.max(abs(reflected)) < .04, reflected

    # A steady high note recovers its full level after the attack.
    tone = .08*np.sin(2*np.pi*9100*np.arange(rate)/rate)
    x = np.column_stack((tone, tone))
    for room in ROOMS:
        off, auto = (process(x, rate, room, flags | (d << 9), check_fp=True) for d in (0, 3))
        assert np.max(abs(off[rate//2:]-auto[rate//2:])) < 1e-5

    # A broadband hit over a settled pair must still get its direct lift
    # and quieter new reflections. Subtract the pair in each mode and
    # measure only the treble around the two notes.
    t = np.arange(2*rate)/rate
    tone = .005*(np.sin(2*np.pi*9100*t) + np.sin(2*np.pi*9140*t+.75))
    bed = np.column_stack((tone, tone))
    hit = bed.copy()
    hit[rate] += .4
    pair = np.stack([process(hit, rate, 3, mode, check_fp=True) -
                     process(bed, rate, 3, mode, check_fp=True)
                     for mode in (flags, flags | (3 << 9))])
    start = np.argmax(abs(pair[0]).max(axis=1))
    sos = signal.butter(4, (8800, 9900), 'bandpass', fs=rate, output='sos')
    y = signal.sosfiltfilt(sos, pair, axis=1)
    direct = change(y, start, -.002, .0025)
    reflected = change(y, start, .003, .065)
    assert np.all((.07 < direct) & (direct < .22)), (rate, direct)
    assert np.all((-1.9 < reflected) & (reflected < -1.1)), (rate, reflected)


def treble_tail(process, rate):
    # A broadband splash dies away over a held note. Compare Auto to
    # Dynamics Off at the same width and contrast, in each ear.
    t = np.arange(rate)/rate
    u = np.maximum(t-.2, 0)
    filt = signal.butter(5, (6500, 14000), fs=rate, btype='bandpass', output='sos')
    noise = signal.sosfilt(filt, np.random.default_rng(53).normal(size=(rate, 2)), axis=0)
    env = (1-np.exp(-2500*u))*(.4*np.exp(-150*u)+.6*np.exp(-5*u))
    z = .09*noise*env[:, None] + .024*np.sin(2*np.pi*1100*t[:, None])
    flags = AUTO | (1 << 14)
    start = rate//5 + (1428 if rate == 48000 else 1427)
    for room in (3, 4, 5):
        y = np.stack([process(z, rate, room, flags | (d << 9), check_fp=True) for d in (0, 3)])
        top = signal.sosfiltfilt(filt, y, axis=1)
        low = signal.sosfiltfilt(signal.butter(4, 2200, fs=rate, output='sos'), y, axis=1)

        def gain(band, a, b):
            part = band[:, start+round(a*rate):start+round(b*rate)]
            off, auto = np.sum(part**2, axis=1)
            return 10*np.log10(auto/off)

        attack = gain(top, 0, .01)
        early = gain(top, .09, .11)
        middle = gain(top, .17, .19)
        tail = gain(top, .24, .43)
        assert np.min(attack) > (.10 if room == 3 else .20), (room, rate, attack)
        assert np.max(abs(gain(low, .24, .43))) < .001
        if room == 3:
            # At low level keep the same initial attack and let the tail
            # through. Also check a quiet band beneath a louder held note.
            for sample in (.02*z, z+.136*np.sin(2*np.pi*1100*t[:, None])):
                pair = np.stack([process(sample, rate, room, flags | (d << 9), check_fp=True)
                                 for d in (0, 3)])
                soft = signal.sosfiltfilt(filt, pair, axis=1)
                end = gain(soft, .48, .62)
                assert np.all((-.15 < end) & (end < -.04)), (rate, end)
                assert np.min(gain(soft, 0, .01)) > .10
            # A steady backing can keep Auto near full lift even when
            # the splash itself is already strong. Keep the softer hit.
            # Also straddle each edge of the treble measurement.
            for level, hz in ((.09, 1100), (.17, 1100), (.17, 3550), (.17, 18250)):
                bed = .18*np.sin(2*np.pi*hz*t[:, None])
                hit = bed + level*noise*env[:, None]
                pair = np.stack([process(hit, rate, room, flags | (d << 9), check_fp=True)
                                 for d in (0, 3)])
                lift = gain(signal.sosfiltfilt(filt, pair, axis=1), 0, .01)
                if level == .09:
                    assert np.min(lift) > .4, (rate, lift)
                else:
                    assert np.max(abs(lift)) < .08, (rate, lift)
        if room in ROOMS:
            assert np.all((-.14 < early) & (early < -.05)), (room, rate, early)
            assert np.all((-.38 < middle) & (middle < -.25)), (room, rate, middle)
            assert np.all((-.51 < tail) & (tail < -.43)), (rate, tail)
            assert np.max(abs(gain(top, .48, .62)-tail)) < .02
        else:
            assert np.max(np.abs([early, middle, tail])) < .001, (room, rate, early, middle, tail)


def width_onset(process, rate, room):
    # Repeat three entrances at different offsets within an analysis hop.
    # Start from silence, a held centre, or a centre with a panned kick
    # 80 ms before the stereo backing comes in.
    n, at = rate//2, rate//5
    noise = np.random.default_rng(762262).normal(size=(2, 24, n))
    filt = signal.butter(3, (450, 10500), 'bandpass', fs=rate, output='sos')
    mid, side = signal.sosfilt(filt, noise)
    mid *= .035/mid.std()
    side *= .0175/side.std()
    side[:, :at] = 0
    mid[::3, :at] = 0
    x = np.stack((mid+side, mid-side), axis=-1)
    t = np.maximum(np.arange(n)/rate-.12, 0)
    x[2::3] += (.54*np.exp(-27*t)*np.sin(2*np.pi*77*t))[:, None]*[1, .5]
    delay = 1428 if rate == 48000 else 1427
    x = np.pad(x.reshape(-1, 2), ((0, delay), (0, 0)))

    def energy(width):
        flags = width | (1 << 9) | (1 << 14)  # Dynamics Low, Full range
        y = process(x, rate, room, flags)[delay:]
        s = (y[:, 0]-y[:, 1]).reshape(8, 3, n)[:, :, at:]
        return [np.mean(s[:, :, rate*i//1000:rate*j//1000]**2, axis=(0, 2))
                for i, j in [(0, 10), (25, 35), (150, 250)]]

    # Protect the first 10 ms, then reach half the settled gain by 30 ms.
    hit, early, settled = 10*np.log10(np.divide(energy((18 << 3) | 256), energy(0)))
    assert np.all(hit < .2*settled), (rate, room, hit, settled)
    assert np.all((.5*settled < early) & (early < .85*settled)), (rate, room, early, settled)


def harmonic_pair(t, hz, gap, count, cross=.35, stretched=False):
    notes = []
    x = np.zeros((len(t), 2))
    for i in range(2*count):
        h = i//2 + 1
        f = h*(hz + (i % 2)*gap)
        phase = .75*i
        if stretched:
            # Piano-like stretch, rounded to a bin of the two-second FFT.
            f += .5*round(.00004*hz*h**3)
            phase *= i
        notes.append(f)
        pan = [cross, 1] if i % 2 else [1, cross]
        x += np.sin(2*np.pi*f*t + phase)[:, None]*pan/h
    return x*(.4/np.max(abs(x))), notes


def close_pitches(process, rate, room):
    # Two seconds after settling include a whole cycle even at 0.5 Hz.
    # Count all the extra lines, including products far from either note.
    t = np.arange(3*rate)/rate
    a, b = np.cos(np.pi/8), np.sin(np.pi/8)

    def residual(x, notes, flags):
        y = process(x, rate, room, flags, check_fp=True)
        bins = np.fft.rfft(y[-2*rate:], axis=0)
        lines = np.rint(2*np.asarray(notes)).astype(int)
        level = np.linalg.norm(bins[lines])
        assert level > .05*rate, (rate, room, notes, level)
        bins[lines] = 0
        return np.linalg.norm(bins[40:40001])/level

    def pair(hz, gap, left, right, flags):
        low = np.sin(2*np.pi*hz*t)[:, None]
        high = np.sin(2*np.pi*(hz+gap)*t+.75)[:, None]
        x = low*left + high*right
        return residual(.25*x/abs(x).max(), [hz, hz+gap], flags)

    # Fixed pans, including a fixed polarity reversal, don't move.
    for pan in ([a, b], [1, -1]):
        assert pair(997, 4, pan, pan, 0) < 1e-5
    # Near the first FFT line a fixed lead can look like a moving pan.
    hz = 43 if rate == 44100 else 47
    phase = 2*np.pi*hz*t
    for level, lead in ((.25, np.pi/15), (.032, np.pi/2)):
        x = .35*np.column_stack((np.cos(phase), level*np.cos(phase+lead)))
        ratio = residual(x, [hz], AUTO)
        assert ratio < .001, (rate, room, hz, level, ratio)
    # A shared swell changes the cross power but leaves the pan fixed.
    phase = 2*np.pi*80*t
    x = .2*np.column_stack((np.cos(phase), .07*np.cos(phase+.28)))
    x *= (1 + .4*np.sin(np.pi*t))[:, None]
    ratio = residual(x, [79.5, 80, 80.5], AUTO)
    assert ratio < .001, (rate, room, ratio)

    # A sustained chord can fill the bass and many reflection bands.
    # Alternating pans must not make the bass correction or room beat.
    chord = np.zeros((len(t), 2))
    notes = []
    for i, hz in enumerate((220, 294, 370, 440)):
        pan = [1, .2] if i % 2 else [.2, 1]
        for h in range(1, 11):
            chord += np.sin(2*np.pi*h*hz*t + .75*(h+i))[:, None]*pan/h
            notes.append(h*hz)
    ratio = residual(.35*chord/abs(chord).max(), sorted(set(notes)), 0)
    assert ratio < .001, (rate, room, ratio)

    for flags in (0, AUTO | (3 << 9) | (1 << 14)):
        # The direct bass correction must not follow phase as if it were a pan.
        for hz in (30, 45, 55, 100, 190, 250, 275, 355, 365, 395, 425):
            for gap in (1, 2, 4):
                ratio = pair(hz, gap, [a, b], [b, a], flags)
                assert ratio < .001, (rate, room, flags, hz, gap, ratio)
        # A slow beat with a quieter second note can resemble a fixed pan.
        ratio = pair(55, .5, [1, .1], [0, .02], flags)
        assert ratio < .001, (rate, room, flags, ratio)
        for hz, gap, level in ((55, 4, 1), (45, .5, 1), (110, .5, .1)):
            ratio = pair(hz, gap, [1, 0], [0, level], flags)
            assert ratio < .001, (rate, room, flags, hz, gap, level, ratio)
        for gap in (.5, 1, 2, 4):
            for pan in ([a, b], [1, 0]):
                ratio = pair(997, gap, pan, pan[::-1], flags)
                assert ratio < .001, (rate, room, flags, gap, pan, ratio)

        # Sustained notes beat at a different rate in every harmonic.
        # Include the bass, the midrange and a pair reaching the treble trim.
        for hz, gap, count, cross in ((30, .5, 12, 1), (82, .5, 8, .35), (165, 1, 8, .35),
                                      (330, 4, 12, 0), (440, 1, 8, .35), (659, 4, 4, .35),
                                      (1046, .5, 8, .35)):
            x, notes = harmonic_pair(t, hz, gap, count, cross)
            ratio = residual(x, notes, flags)
            assert ratio < .001, (rate, room, flags, hz, gap, count, ratio)
        for hz, gap in ((165, 4), (220, .5)):
            x, notes = harmonic_pair(t, hz, gap, 12, .65, stretched=True)
            ratio = residual(x, notes, flags)
            assert ratio < .001, (rate, room, flags, hz, gap, ratio)


def sidebands(process, rate, room):
    # Count all audible-band products after settling, including those beyond
    # the nearest two neighbours. Exercise band boundaries and treble decay.
    t = np.arange(2*rate)/rate
    flags = AUTO | (3 << 9) | (1 << 14)

    def residual(x, carriers, setting=flags):
        y = process(x, rate, room, setting, check_fp=True)
        bins = np.fft.rfft(y[-rate:], axis=0)
        level = np.linalg.norm(bins[carriers])
        bins[carriers] = 0
        return np.linalg.norm(bins[20:20001])/level

    # Unequal bass pans still beat. Two centred notes beat without any
    # phase motion between ears, including in the treble decay bands.
    for hz, pan in ((80, [1, 0]), (440, [1, 1]), (9100, [1, 1])):
        pair = (np.sin(2*np.pi*hz*t)[:, None]*pan +
                np.sin(2*np.pi*(hz+3)*t+.75)[:, None])
        for setting in (0, flags):
            ratio = residual(.18*pair, [hz, hz+3], setting)
            assert ratio < .001, (rate, room, hz, pan, setting, ratio)

    # A fast beat can cross both averages in a hop, even in the two
    # lowest bands. A quiet second tone can barely lift the first.
    # Above 8 kHz even leakage into lower bands can suggest a new hit.
    for hz, gap, level in ((131, 17, 1), (220, 28, 1), (440, 25, 1), (9100, 2, .2), (9100, 20, 1),
                           (9100, 40, 1), (14767, 55, 1)):
        pair = .18*(np.sin(2*np.pi*hz*t) + level*np.sin(2*np.pi*(hz+gap)*t+.75))
        ratio = residual(np.column_stack((pair, pair)), [hz, hz+gap])
        assert ratio < 1e-5, (rate, room, hz, gap, level, ratio)

    # Settled chords beat more deeply than pairs. Count every partial as
    # a carrier, including harmonics in the two room-decay ranges.
    for roots, harmonics in (((440, 450, 460), 1), ((440, 450, 463), 1),
                             ((440, 445, 450, 455), 1), ((262, 330, 392), 1),
                             ((9100, 9110, 9120), 1), ((110,), 8),
                             ((220, 225, 230), 4), ((440, 445, 450), 3)):
        chord = np.zeros_like(t)
        carriers = []
        for i, hz in enumerate(roots):
            for h in range(1, harmonics+1):
                chord += np.sin(h*(2*np.pi*hz*t + .75*i))/h
                carriers.append(h*hz)
        chord *= .36/np.max(abs(chord))
        ratio = residual(np.column_stack((chord, chord)), carriers)
        assert ratio < 1e-5, (rate, room, roots, harmonics, ratio)

    # Two pairs beat together. A quieter bass note on the right changes
    # the balance while the centred pair dips and recovers in both ears.
    mid = np.sin(2*np.pi*440*t) + np.sin(2*np.pi*443*t+.75)
    bass = np.sin(2*np.pi*83*t+.75)
    left = .14*mid + .028*bass
    right = left + .028*np.sin(2*np.pi*80*t)
    ratio = residual(np.column_stack((left, right)), [80, 83, 440, 443])
    assert ratio < (.0001 if room == 5 else .001), (rate, room, ratio)

    # A new hit in the same band must still get its attack lift.
    u = np.maximum(0, t-1)
    start = rate + (1428 if rate == 48000 else 1427)
    hit = slice(start, start+rate//100)
    for notes in ((131, 148), (220, 248), (440, 443), (440, 450, 460)):
        bed = .025*sum(np.sin(2*np.pi*hz*t+.75*i) for i, hz in enumerate(notes))
        x = bed + .21*np.sin(2*np.pi*notes[0]*u)*np.exp(-50*u)
        off, auto = (process(np.column_stack((x, x)), rate, room, mode, check_fp=True)[hit]
                     for mode in (flags & ~(3 << 9), flags))
        assert np.all(np.linalg.norm(auto, axis=0) > 1.02*np.linalg.norm(off, axis=0)), (rate, room, notes)

    # Repeated strikes also fit in the pair detector. Keep the lift after
    # a second of repetitions, including a note with weaker harmonics.
    u = (np.arange(len(t)) % (rate//5))/rate
    for hz, minimum in ((60, 1.025), (350, 1.05), (440, 1.05), (9100, 1.01)):
        phase = 2*np.pi*hz*t
        note = np.sin(phase)
        if hz == 350:
            note += .2*np.sin(2*phase) + .1*np.sin(3*phase)
        note *= .25*np.exp(-6.5*u)
        off, auto = (process(np.column_stack((note, note)), rate, room, mode, check_fp=True)
                     for mode in (flags & ~(3 << 9), flags))
        for at in range(start, 2*rate, rate//5):
            hit = slice(at, at+rate//100)
            gain = np.linalg.norm(auto[hit])/np.linalg.norm(off[hit])
            assert gain > minimum, (rate, room, hz, at, gain)
    if room == 5:
        return

    # Overtones can lie outside the group containing both fundamentals.
    # Neither the bass pan nor the reflected difference should follow the beat.
    for hz, gap, count in ((277, 10, 2), (190, 13, 3), (162, 6, 4)):
        pair, lines = harmonic_pair(t, hz, gap, count)
        for setting in (0, AUTO if room == 4 else flags):
            ratio = residual(pair, lines, setting)
            assert ratio < .0001, (rate, room, hz, gap, count, setting, ratio)

    # Opposite pans just over four FFT lines apart beat slowly from
    # one hop to the next. Check the bass and treble with effects off and on.
    gap = 193 if rate == 48000 else 178
    for hz in (190, 6600):
        pair = (np.sin(2*np.pi*hz*t)[:, None]*[1, .36] +
                np.sin(2*np.pi*(hz+gap)*t+.75)[:, None]*[.36, 1])
        for setting in (0, flags):
            ratio = residual(.16*pair, [hz, hz+gap], setting)
            assert ratio < 2e-5, (rate, room, hz, gap, setting, ratio)

    # Unequal pans near two and three times the hop rate can put a
    # sideband only a few Hz from the quieter note, even across bands.
    for low, high in ((440, 1008), (711, 1234), (870, 1251), (9900, 10277)):
        pair = (np.sin(2*np.pi*low*t)[:, None]*[1, .35] +
                .7*np.sin(2*np.pi*high*t+.75)[:, None]*[.35, 1])
        for setting in (0, AUTO if room == 4 else flags):
            ratio = residual(.16*pair, [low, high], setting)
            assert ratio < 2e-5, (rate, room, low, high, setting, ratio)

    # Around two FFT lines apart the notes can cancel in the summed
    # cross spectrum. Check both the bass correction and the reflections.
    for low, high, level in ((440, 523, .3), (512, 606, .3), (1100, 1200, .3),
                             (1100, 1200, .5), (3100, 3200, .1)):
        pair = np.column_stack((np.sin(2*np.pi*low*t), level*np.sin(2*np.pi*high*t+.75)))
        for setting in (0, flags):
            ratio = residual(.15*pair, [low, high], setting)
            assert ratio < 2e-5, (rate, room, low, high, level, setting, ratio)

    a, b = np.cos(np.pi/8), np.sin(np.pi/8)
    for hz, gap in ((350, 4), (485, 8), (600, 12), (997, 4), (3100, 20), (6000, 12),
                    (7950, 2), (8200, 8), (14888, 16)):
        for pan in ([a, b], [1, 0]):
            pair = (np.sin(2*np.pi*hz*t)[:, None]*pan +
                    np.sin(2*np.pi*(hz+gap)*t+.75)[:, None]*pan[::-1])
            for setting in (0, flags):
                ratio = residual(.18*pair, [hz, hz+gap], setting)
                assert ratio < .001, (rate, room, hz, gap, pan, setting, ratio)
    for hz in (3151, 6329):
        tone = .25*np.sin(2*np.pi*hz*t)
        assert residual(np.column_stack((tone, tone)), [hz]) < 2e-5


def panning(process, rate, room):
    # Two independent harmonic stacks on alternating 50 Hz lines.
    # Each 20 ms frame contains a whole cycle of every line.
    rng = np.random.default_rng(993)
    n = rate//50
    lines = np.zeros((2, n//2+1), complex)
    for j in (0, 1):
        lines[j, 6+j:166:2] = np.exp(2j*np.pi*rng.random(80))
    a, b = np.fft.irfft(lines)
    x, y = np.tile([a, b], 250)*(.05/a.std())
    t = np.arange(len(x))/rate
    delay = 1428 if rate == 48000 else 1427

    def pan(tone, p):
        angle = np.pi/4*(1+p)
        return np.column_stack((tone*np.cos(angle), tone*np.sin(angle)))

    def render(pair, width):
        flags = width | (3 << 9) | (1 << 14)
        return process(pair, rate, room, flags, check_fp=True)[delay:delay+245*n].reshape(-1, n, 2)

    # Flip the moving part to estimate the fixed source's balance at
    # the centre and on either side. Compare with the same room at 100%.
    moving = pan(.75*y, np.sin(.9*np.pi*(t-1)))

    def balance(fixed, width):
        both = render(fixed+moving, width) + render(fixed-moving, width)
        l, r = np.sum(both[50:]**2, axis=1).T
        return 10*np.log10(l/r)

    for p in (0, .35, -.5):
        fixed = pan(x, p)
        normal = balance(fixed, 0)
        shift = np.max(abs(balance(fixed, AUTO)-normal))
        limit = .10 if room == 4 else .20
        assert shift < (limit if p else .03), (rate, room, p, shift)
        widest = np.max(abs(balance(fixed, (11 << 3) | 256)-normal))
        limit = .36 if room == 4 else .70
        assert widest < (limit if p else .10), (rate, room, p, widest)

    # Now pan the two sources apart, then back, at Smart 150%.
    p = np.clip(1-abs(t-2.9)/2, 0, 1)
    z = render(pan(x, -p)+pan(y, p), (11 << 3) | 256)
    side = 10*np.log10(np.sum((z[:, :, 0]-z[:, :, 1])**2, axis=1))
    for outward in (side[50:145], side[239:144:-1]):
        dip = np.max(np.maximum.accumulate(outward)-outward)
        assert dip < .20, (rate, room, dip)


def width_dynamics(process, rate, room, noise):
    # The backing enters under a held centre. Below the limiter, the
    # extra difference at 115% should be 15/50 of that at 150% even
    # while Dynamics is lifting an attack. The centre must stay put.
    mid, side = noise.T
    side = .5*side
    side[:rate//6] = 0
    x = np.column_stack((mid+side, mid-side))
    for dynamics in range(4):
        flags = (dynamics << 9) | (1 << 14)
        normal, wide, widest = (process(x, rate, room, flags | w)
                                for w in (0, (18 << 3) | 256, (11 << 3) | 256))
        added = wide-normal
        assert np.array_equal(wide[:rate//6], normal[:rate//6]), (rate, room, dynamics)
        assert np.max(abs(added)) > 1e-4, (rate, room, dynamics)
        assert np.max(abs(added.sum(axis=1))) < 1e-6, (rate, room, dynamics)
        assert np.max(abs(added-.3*(widest-normal))) < 1e-6, (rate, room, dynamics)


def delayed_side(process, rate, room):
    # A delayed double added to one ear and subtracted from the other
    # is a copy of the mid in the side. At high rates place the delay
    # halfway between samples of the room analysis.
    factor = rate//44100
    lag = round(.003*(rate//factor))*factor + factor//2
    mid = np.random.default_rng(3204).normal(0, .035, rate//2)
    for direction in (-1, 1):
        side = .35*np.roll(mid, direction*lag)
        x = np.column_stack((mid+side, mid-side))
        plain = process(x, rate, room)[rate//4:]
        for mode in (AUTO, (11 << 3) | 256):
            y = process(x, rate, room, mode)[rate//4:]
            if factor == 1:
                assert np.max(abs(y-plain)) < 1e-6, (room, rate, mode)
            else:
                ratio = np.linalg.norm(y[:, 0]-y[:, 1])/np.linalg.norm(plain[:, 0]-plain[:, 1])
                assert abs(20*np.log10(ratio)) < .05, (room, rate, mode, ratio)


def mixed_delay(process, rate, room):
    # A clear mid/side delay can suppress unrelated lower detail.
    # Treble can instead hide the very same delay from a full-band check.
    rng = np.random.default_rng(3433)

    def noise(lo, hi):
        sos = signal.butter(6, (lo, hi), fs=rate, btype='bandpass', output='sos')
        y = signal.sosfilt(sos, rng.normal(size=(2, 2*rate)))
        return .025*y/y.std(axis=1, keepdims=True)

    lead, other = noise(1300, 3750)
    # The same train of sharp clicks can hit or miss every sparse
    # probe. Moving it by a few frames must not close the backing.
    for lag in (0, 32):
        gains = []
        for start in range(768, 776):
            x = np.column_stack((lead+.4*other, lead-.4*other))
            x[start::1024, 0] += .2
            x[start+lag::1024, 1] += .2
            plain, auto = (process(x, rate, room, w, check_fp=True)[rate:] for w in (0, AUTO))
            a, b = (np.linalg.norm(y[:, 0]-y[:, 1]) for y in (plain, auto))
            gains.append(20*np.log10(b/a))
        assert min(gains) > .1 and np.ptp(gains) < .02, (room, rate, lag, gains)

    copy = np.roll(lead, round(.003*rate))
    for lo, hi in ((475, 920), (6800, 8700)):
        mid, side = noise(lo, hi)

        def bands(y):
            power = abs(np.fft.rfft((y[:, 0]-y[:, 1])*np.hanning(rate)))**2
            return np.array([power[1500:3500].sum(), power[lo:hi].sum()])

        for delayed in (False, True):
            m = lead+.5*mid
            # Switch between the copy and unrelated detail in both directions.
            voice = np.r_[other[:rate], copy[rate:]] if delayed else np.r_[copy[:rate], other[rate:]]
            s = .35*(voice+.5*side)
            x = np.column_stack((m+s, m-s))
            plain = process(x, rate, room)[rate:]
            for mode in (AUTO, (11 << 3) | 256):
                wide = process(x, rate, room, mode)[rate:]
                assert np.max(abs((wide-plain).sum(axis=1))) < 1e-6
                voice, backing = 10*np.log10(bands(wide)/bands(plain))
                assert abs(voice) < .02 if delayed else voice > .1, (room, rate, mode, lo, voice)
                assert backing > .1, (room, rate, mode, lo, backing)

    # A quiet double makes L/R look almost identical at zero delay.
    # Its mid/side delay must still clear the preceding backing's width.
    s = np.r_[.35*other[:rate], .20*copy[rate:]]
    x = np.column_stack((lead+s, lead-s))
    plain, auto = (process(x, rate, room, w, check_fp=True) for w in (0, AUTO))
    for start, delayed in ((7*rate//10, False), (rate+3*rate//20, True)):
        part = slice(start, start+rate//10)
        a, b = (np.linalg.norm(y[part, 0]-y[part, 1]) for y in (plain, auto))
        gain = 20*np.log10(b/a)
        assert abs(gain) < .02 if delayed else gain > .1, (room, rate, gain)

    # A moving double can lose local coherence even when the full mix
    # has a strong delay match. Keep protecting it as the delay moves.
    i = np.arange(len(lead))
    delay = (3+np.sin(2*np.pi*i/rate))*rate/1000
    side = .35*np.interp(i-delay, i, lead)
    x = np.column_stack((lead+side, lead-side))
    plain, wide = (process(x, rate, room, f)[rate:] for f in (0, AUTO))
    ratio = np.linalg.norm(wide[:, 0]-wide[:, 1])/np.linalg.norm(plain[:, 0]-plain[:, 1])
    assert abs(20*np.log10(ratio)) < .05, (room, rate, ratio)

    # A hard-panned lead can mask the moving double between checks.
    if room == 3:
        x[:, 0] += .05*np.sin(2*np.pi*4687.5*i/rate)

        def voice_level(flags):
            y = process(x, rate, room, flags)[rate:]
            spectrum = np.fft.rfft((y[:, 0]-y[:, 1])*np.hanning(rate))
            return np.linalg.norm(spectrum[1500:3500])

        ratio = voice_level(AUTO)/voice_level(0)
        assert abs(20*np.log10(ratio)) < .05, (rate, ratio)

        # Faster modulation loses phase coherence between checks.
        # Compare a moving double with independent backing at the
        # same level under the same panned tone.
        delay = (2+.2*np.sin(8*np.pi*i/rate))*rate/1000
        for delayed in (True, False):
            side = .35*(np.interp(i-delay, i, lead) if delayed else other)
            x = np.column_stack((lead+side, lead-side))
            x[:, 0] += .03*np.sin(2*np.pi*4687.5*i/rate)
            gain = 20*np.log10(voice_level(AUTO)/voice_level(0))
            assert abs(gain) < .05 if delayed else gain > .6, (rate, delayed, gain)

    # Changing the phase of a centred tone must not steer unrelated width.
    mid, side = noise(1300, 2350)
    for period in (8, 16):
        levels = []
        for phase in (0, np.pi/2):
            m = mid+.055*np.sin(2*np.pi*i/period+phase)
            x = np.column_stack((m+.55*side, m-.55*side))
            y = process(x, rate, room, AUTO)[rate:]
            levels.append(np.linalg.norm(y[:, 0]-y[:, 1]))
        assert abs(20*np.log10(levels[0]/levels[1])) < .1, (room, rate, period, levels)


def auto_width(process, rate):
    # One continuous stream. A separate treble band can make the mix very
    # wide or nearly mono while the backing alone still invites widening.
    # Hide the wide passage under centred bass and drop its level by 30 dB.
    n = 4*rate
    t = np.arange(n)/rate
    noise = np.random.default_rng(1673).normal(size=(2, n))
    filt = signal.butter(5, (1400, 3600), 'bandpass', fs=rate, output='sos')
    mid, side = signal.sosfilt(filt, noise)
    mid *= .025/mid.std()
    side *= .025/side.std()
    top = np.sin(2*np.pi*9000*t)
    bass = .07*np.sin(2*np.pi*60*t)

    def pair(m, s):
        return np.column_stack((m+s, m-s))

    # A band-limited stereo backing can occupy as few FFT lines as two
    # rich notes. It should still widen once the detectors settle.
    band = signal.butter(8, (1000, 2200), 'bandpass', fs=rate, output='sos')
    m, s = signal.sosfilt(band, noise[:, :2*rate])
    backing = pair(.025*m/m.std(), .011*s/s.std())
    plain, auto = (process(backing, rate, 3, w)[rate:] for w in (0, AUTO))
    assert np.linalg.norm(auto-plain) > .01*np.linalg.norm(plain), rate

    x = np.vstack((pair(mid, .35*side), 10**(-30/20)*pair(mid+bass, .5*side+.04*top),
                   pair(mid, .50*side), pair(mid+.15*top, .5*side), pair(mid, .60*side)))
    for room in (*ROOMS, 5, 0):
        dry, wide, auto = (process(x, rate, room, flags) for flags in (0, (11 << 3) | 256, AUTO))
        assert np.array_equal(auto, process(x, rate, room, AUTO, block=1024))
        assert np.max(abs((auto-dry).sum(axis=1))) < 1e-6, room
        # Infer the ceiling from the extra side relative to Smart at 150%.
        # Spatial alone can go beyond 130% in this band. Its reference
        # when the side is half the centre is 130%, Studio's is 115%.
        limits = [(147, 150.1), (127, 132), (100, 110)] if room == 3 else [
            (128, 130.1), (113, 117), (100, 105)]

        def width_limit(part):
            strength = np.linalg.norm(wide[part]-dry[part])
            assert strength > .01, (room, part)
            return 100 + 50*np.linalg.norm(auto[part]-dry[part])/strength

        for i, (lo, hi) in zip((0, 2, 4), limits):
            end = (i+1)*n
            limit = width_limit(slice(end-rate//2, end))
            assert lo <= limit <= hi, (room, i, limit)
        if room == 3:
            # When the wide treble stops, the midrange backing can open
            # before the whole-mix average catches up. Keep the onset dry.
            start = 2*n + (1428 if rate == 48000 else 1427)
            onset = width_limit(slice(start, start+rate//10))
            recovered = width_limit(slice(start+4*rate//10, start+rate//2))
            assert onset < 103 and 120 < recovered < 132, (rate, onset, recovered)
        for i in (1, 3):
            part = slice(i*n+rate//3, (i+1)*n)
            for y in (wide, auto):
                assert np.max(abs(y[part]-dry[part])) < 1e-6, (room, i)
        mono = pair(mid, 0)
        centre = process(mono, rate, room)
        assert np.array_equal(process(mono, rate, room, AUTO), centre), room
        # Move the reference either way without widening the centre or
        # exceeding Spatial's 150% ceiling when the detector opens fully.
        for code, direction in ((20, -1), (10, 1)):
            flags = AUTO | (code << 16)
            assert np.array_equal(process(mono, rate, room, flags), centre), room
            biased = process(x[:3*n], rate, room, flags, check_fp=True)
            assert np.max(abs((biased-dry[:3*n]).sum(axis=1))) < 1e-6
            for i in (0, 2):
                part = slice((i+1)*n-rate//2, (i+1)*n)
                limit = 100 + 50*np.linalg.norm(biased[part]-dry[part])/np.linalg.norm(wide[part]-dry[part])
                assert limit <= 150.1, (room, code, limit)
                if i == 2:
                    assert 3 < direction*(limit-width_limit(part)) < 13, (room, code, limit)

    # A low-mid centre can make the mix narrow overall. Don't spend
    # the full 150% on a locally wide backing in the vocal range.
    split = pair(mid+.05*np.sin(2*np.pi*620*t), .56*side)
    dry, wide, auto = (process(split, rate, 3, flags)[-rate:] for flags in (0, (11 << 3) | 256, AUTO))
    limit = 100 + 50*np.linalg.norm(auto-dry)/np.linalg.norm(wide-dry)
    assert 125 < limit < 140, (rate, limit)

    # A separate lead pans to one ear and back. Track just the backing
    # in the last half-second of each held position.
    lead = .032*np.sin(2*np.pi*4687.5*t)
    angle = np.pi/4*np.interp(t, [1, 1.25, 2.5, 2.75], [1, 0, 0, 1])
    moving = pair(mid, .5*side) + lead[:, None]*np.column_stack((np.cos(angle), np.sin(angle)))

    def backing_gain(x):
        def backing(y):
            s = (y[:, 0]-y[:, 1]).reshape(8, rate//2)[[1, 4, 7]]
            return np.linalg.norm(np.fft.rfft(s*np.hanning(rate//2))[:, 700:1800], axis=1)

        plain, auto = (process(x, rate, 3, w, check_fp=True) for w in (0, AUTO))
        return 20*np.log10(backing(auto)/backing(plain)), auto-plain

    gain, _ = backing_gain(moving)
    assert np.ptp(gain) < .3 and np.min(gain) > .5, (rate, gain)

    # Hold the pan and let the note drift over the boundary near 6.21 kHz.
    edge = 145 if rate == 44100 else 133
    bins = edge-.5 + np.interp(t, [1, 1.25, 2.5, 2.75], [-3, 0, 0, 3])
    moving = pair(mid, .5*side)
    moving[:, 0] += .032*np.sin(2*np.pi*np.cumsum(bins)/1024)
    left, right = (backing_gain(x) for x in (moving, moving[:, ::-1]))
    for gain, _ in (left, right):
        assert np.ptp(gain) < .3 and np.min(gain) > .7, (rate, gain)
    # Subtract the asymmetric room before comparing the two orientations.
    assert np.max(abs(left[1]-right[1][:, ::-1])) < 1e-6

    # Two distinct notes in the same ear, separated across that boundary,
    # must not get the extra width allowed for a single moving note.
    phase = 2*np.pi*rate*t/1024
    separate = pair(mid, .5*side)
    separate[:, 0] += .032/np.sqrt(2)*(np.sin((edge-2)*phase) + np.sin((edge+1)*phase))
    gain, _ = backing_gain(separate)
    assert np.all((.3 < gain) & (gain < .85)), (rate, gain)

    # Cut from a widened backing to a lone source without a gap. Once
    # the analysis window has cleared, none of the old width may follow.
    bed = pair(mid[:rate], .4*side[:rate])
    note = mid[rate:rate+rate//4, None]
    cuts = np.vstack([np.vstack((bed, note*pan)) for pan in ((1, 1), (1, .4), (0, 1))])
    delay = 1428 if rate == 48000 else 1427
    for room in (*ROOMS, 5):
        plain, auto = (process(cuts, rate, room, w | (3 << 9) | (1 << 14), check_fp=True)
                       for w in (0, AUTO))
        added = (auto-plain)[delay:]
        for start in range(0, len(cuts), len(bed)+len(note)):
            assert np.max(abs(added[start+rate//2:start+3*rate//4])) > 1e-4
            at = start+rate
            assert np.max(abs(added[at+3*rate//100:at+rate//5])) < 1e-6

    # Repeat the same 100 ms of stereo backing under hard-left hits,
    # then louder centred hits. Measure only the backing, away from the hit.
    size = rate//10
    u = t % .5
    hit = np.sin(2*np.pi*580*u)*(1-np.exp(-1000*u))

    def backing_levels(beats, room, frame):
        def levels(width):
            y = process(beats, rate, room, width | (3 << 9) | (1 << 14), check_fp=True)
            y = y[delay:delay+35*size]
            side = (y[:, 0]-y[:, 1]).reshape(-1, frame)
            spectrum = np.fft.rfft(side*np.hanning(frame))
            return np.linalg.norm(spectrum[:, 1500*frame//rate:3600*frame//rate], axis=1)

        return 20*np.log10(levels(AUTO)/levels(0))

    for channels, level, decay in ((1, .21, .055), (2, .40, .085)):
        beats = np.tile(pair(mid[:size], .5*side[:size]), (40, 1))
        beats[:, :channels] += (level*hit*np.exp(-u/decay))[:, None]
        for room in (*ROOMS, 5):
            gain = backing_levels(beats, room, size)
            cycle = gain.reshape(7, 5)[3:].mean(axis=0)
            assert cycle.mean() > (.15 if room == 3 else .015), (rate, room, cycle)
            limit = .03 if channels == 1 else .06
            assert np.ptp(cycle) < (.16 if room == 3 else limit), (rate, room, cycle)

    # A sustained change must close the guard without a sudden drop.
    # Check adjacent 20 ms frames through a centred, panned or opposite tone.
    bed = np.tile(pair(mid[:size], .4*side[:size]), (40, 1))
    held = .22*top*np.clip(500*(t-2.5), 0, 1)
    for pan in ((1, 1), (1, 0), (1, -1)):
        gain = backing_levels(bed+held[:, None]*pan, 3, rate//50)[100:]
        # The change starts at frame 25. Keep width through the 160 ms
        # hold and finish the fade by the 260–280 ms frame at either rate.
        assert gain[:20].mean() > .9 and gain[32] > .4, (rate, pan, gain)
        assert np.max(abs(gain[38:])) < .001, (rate, pan, gain)
        assert np.max(abs(np.diff(gain[24:]))) < .33, (rate, pan, gain)


def direct(process, rate, noise, impulse):
    # Room Off keeps the DSE preamp and delay but has no cross-ear filter,
    # reflections or bass compensation. Check independent broadband channels.
    base = 44100 if rate % 44100 == 0 else 48000
    delay = 1280 + (19 if base == 44100 else 20)
    for k in ((48 if base == 44100 else 28), 9, 5)[:int(np.log2(rate//base))]:
        delay = 2*delay + 4*k
    delay += 128
    y = process(noise, rate, 5)
    assert np.max(abs(y[:delay])) < 1e-6
    assert np.max(abs(y[delay:] - .5012*noise[:-delay])) < 1e-6, rate
    assert np.array_equal(y, process(noise, rate, 5, block=1024))
    contrast(process, rate, 5, impulse)
    left = impulse.copy()
    left[:, 1] = 0
    for mode in (0, 1, 2):
        y = process(left, rate, 5, mode << 14)
        assert np.max(abs(y[:, 1])) < 1e-6


def check(process, old=None):
    rate_match(process)
    treble(process)
    rng = np.random.default_rng(129)
    for rate in RATES:
        if rate in RATES[:2]:
            auto_width(process, rate)
            treble_attacks(process, rate)
            treble_tail(process, rate)
            spatial_depth(process, rate)
            quiet_gap(process, rate)
            linked_peak(process, rate)
        for room in (0, 3, 4, 5):
            auto_dynamics(process, rate, room)
        n = rate//2 + 37
        impulse = np.zeros((n, 2), dtype='f')
        impulse[0] = .5
        noise = rng.uniform(-.1, .1, (n, 2)).astype('f')
        hot = np.pad(60*noise[:rate//8], ((0, rate//20), (0, 0)))
        flags = (11 << 3) | 256 | (2 << 9)
        probe = np.roll(impulse, rate//10, axis=0)
        direct(process, rate, noise, probe)
        for room, name in ROOMS.items():
            room_response(process, rate, room)
            if rate in RATES[:2]:
                balance(process, rate, room)
                reflections(process, rate, room)
                for speaker in (0, 1):
                    intersample(process, rate, speaker, room)
            # Exercise all resampler phases and compare with a single
            # unpartitioned convolution for each path to each ear.
            for x in (impulse, np.repeat(noise[:, :1], 2, axis=1)):
                y = process(x, rate, room)
                error = abs(y-reference(x, rate, room)).max()
                assert error < 1e-6, (rate, room, error)
        for room, name in (*ROOMS.items(), (5, 'direct')):
            width_dynamics(process, rate, room, noise)
            delayed_side(process, rate, room)
            if rate in RATES[:2]:
                close_pitches(process, rate, room)
                sidebands(process, rate, room)
                mixed_delay(process, rate, room)
                width_onset(process, rate, room)
                panning(process, rate, room)
            # An explicit 100% with Smart on must match neutral width, even
            # while Dynamics Low and Full range are processing a stereo mix.
            effects = (1 << 9) | (1 << 14)
            neutral = (6 << 3) | 256
            assert np.array_equal(process(noise, rate, room, effects),
                                  process(noise, rate, room, effects | neutral))
            default = ((9 if room == 3 else 18) << 3) | 256 | effects  # Spatial 130%, otherwise 115%
            both_auto = AUTO | (3 << 9) | (1 << 14)
            for setting in (0, default, AUTO | effects, both_auto, flags, flags | (1 << 14), flags | (2 << 14)):
                limited = process(hot, rate, room, setting)
                assert np.array_equal(limited, process(hot, rate, room, setting, block=1024))
                peak = true_peak_db(limited)
                assert peak <= -.99, (rate, room, peak)
                # The independent channels are already wide. Even 150%
                # must now match Dynamics High alone, including the limiter.
                if setting == flags:
                    assert np.array_equal(limited, process(hot, rate, room, 2 << 9))
                if old and name == 'studio' and setting == 0:
                    assert np.array_equal(limited, old(hot, rate, room))
            # Exercise the limiter with eligible stereo detail too. The
            # independent channels above deliberately veto widening.
            mid, side = hot.T
            narrow = np.column_stack((mid+.35*side, mid-.35*side))
            for setting in (default, AUTO | effects, both_auto):
                plain = process(narrow, rate, room, setting & ~AUTO)
                limited = process(narrow, rate, room, setting)
                assert np.max(abs(limited-plain)) > 1e-4, (rate, room, setting)
                assert true_peak_db(limited) <= -.99, (rate, room, setting)
            for code in (10, 20):
                setting = both_auto | (code << 16)
                limited = process(narrow, rate, room, setting)
                assert np.array_equal(limited, process(narrow, rate, room, setting, block=1024))
                assert true_peak_db(limited) <= -.99, (rate, room, setting)
            if old and name == 'studio':
                # Compare 150% bit for bit where the new guard is open.
                backing = np.column_stack((mid+.5*side, mid-.5*side))
                assert np.array_equal(process(backing, rate, room, flags), old(backing, rate, room, flags))
            print(rate, name, 'passed', flush=True)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder/'etc').symlink_to(ASSETS)
        check(compile_filter(folder), compile_filter(folder, Path(sys.argv[1])) if len(sys.argv) > 1 else None)
