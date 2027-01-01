# Diamond Sound Engine™ (DSE). Copyright (c) 2026 Diamond Bond
# SPDX-License-Identifier: GPL-3.0-only
#
# Additional terms under GPLv3 section 7(b) and 7(c): preserve this notice
# and the line below in this material and in the Appropriate Legal Notices
# displayed by works containing it. Mark changed versions as changed, and
# do not misrepresent their origin.
#
# "Contains the Diamond Sound Engine (DSE) by Diamond Bond,
# https://github.com/DiamondBond/libdse"
"""Prepare the measured loudspeaker pair shared by Studio and Spatial.

Modified to support a separate centre limit at the final reflection level.
studio.py fits the two rooms. See spatial-notice.txt for the measurement.
"""
from functools import cache

import numpy as np
from scipy.fft import irfft, rfft, rfftfreq
from scipy.io import loadmat
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import minimize
from scipy.sparse import csr_matrix

from mirror import DIRECT, fade, window
from rooms import checked, gain


RATE = 48000
PEAK = DIRECT[RATE]
N = 16384
F = rfftfreq(N, 1/RATE)
W = 2*np.pi*F/RATE
T = (np.arange(N) - PEAK)/48  # ms from the first peak
FRONT = 512
ROOM = 10240
SEND = .9  # Reference reflection level for the initial fit
IOSR = 'd944089e3c872b27dc9dcbf9112978b7fa170c483c3b240a8a3d62a3293c994a'


def fft(x):
    return rfft(x, n=N, axis=0)


def inverse(x):
    return irfft(x, n=N, axis=0)


def curve(*points):
    hz, value = np.array(points).reshape(-1, 2).T
    return np.interp(np.log(np.maximum(F, 1)), np.log(hz), value)


def speakers(mid, side):
    """Two ears per input, in LL, LR, RL, RR order."""
    return .5*np.column_stack((mid + side, mid - side))


def components(h):
    return h[:, :2] + h[:, 2:], h[:, :2] - h[:, 2:]


@cache
def filters(slope, floor):
    # Overlapping Gaussian bands. Keep finite bandwidth at low frequencies.
    shift = floor/slope
    hz = np.exp(np.linspace(np.log(shift), np.log(F[-1]+shift), 260)) - shift
    distance = (F - hz[:, None])/(floor + slope*hz[:, None])
    weights = np.exp(-.5*distance**2)
    weights[abs(distance) >= 3.5] = 0
    return hz, csr_matrix(weights/weights.sum(axis=1, keepdims=True))


def smooth(power, slope, floor):
    hz, bank = filters(slope, floor)
    return np.interp(F, hz, bank @ power)


def voicing(centre):
    # Small common pinna detail from the centre speaker. The independent
    # side target keeps stereo bass finite and most of the midrange intact.
    h = fft(centre * window(T, -.4, -.18, 1.5, 2)[:, None])
    power = np.mean(abs(h)**2, axis=1)
    detail = 10*np.log10(power/smooth(power, .135, 22))
    detail = .14*np.clip(detail, -4, 4)*window(F, 1300, 2500, 13400, 16800)
    level = curve(25, -.13, 85, -.26, 175, -.63, 320, -.75, 700, -1, 1200, -.96,
                  2250, -1.35, 3600, -1, 6500, -1.20, 10500, -.92, 15000, -1.32,
                  19000, -2.2, 21600, -6, 24000, -17)
    difference = curve(30, -8.5, 95, -7.7, 175, -5.6, 320, -2.9, 600, -.9, 910, .26,
                       1200, .56, 1800, 1, 2800, .75, 3900, .44, 6500, .76,
                       11000, .55, 16000, 0)
    return gain(np.column_stack((level + detail, level + difference)))


def ear_ratio(left, right):
    # Mirror the ±30° pair. Regularise the far/near ratio around notches,
    # constrain the bass lag and taper the cue before Nyquist.
    a = .5*(left + right[:, ::-1])*window(T, -.41, -.18, 1.4, 2.1)[:, None]
    near, far = fft(a).T
    ratio = far*near.conj()/(abs(near)**2 + .04*smooth(abs(near)**2, .07, 17) + 1e-12)
    ratio *= np.minimum(1, .76/np.maximum(abs(ratio), 1e-8))
    ratio = gaussian_filter1d(ratio*np.exp(-4j*W), 8)
    level = curve(60, .44, 320, .45, 630, .56, 950, .52, 1400, .49, 2000, .48, 3000, .45,
                  5000, .32, 9500, .25, 13500, .22, 17000, .12, 24000, .015)
    ratio *= np.minimum(2.8, level/np.sqrt(smooth(abs(ratio)**2, .148, 23) + 1e-12))**.86
    ratio *= np.minimum(1, .65/np.maximum(abs(ratio), 1e-7))
    bass = curve(75, .45, 470, .49, 730, .52, 1450, .40)
    low = bass*np.exp(-1j*W*curve(150, 10, 600, 10.5, 1000, 12.4, 1540, 11.8))
    return (low + (ratio-low)*fade(F, 690, 1550))*(1-fade(F, 17200, 22400))


def fit_front(target, ratio):
    """Fit both ears at once, trading timing error against sum and difference colour."""
    n = 4096
    step = N//n
    t, c = target[::step], ratio[::step]
    weight = 800/(250 + F[::step])
    weight[[0, -1]] *= .5
    ref = np.exp(-1j*PEAK*W[::step])*np.sqrt(np.mean(t*t, axis=1)/(1+abs(c)**2))
    start = irfft(np.column_stack((ref, ref*c)), axis=0)[:FRONT]
    # Separate time penalties for precursors and excess ringing.
    tau = np.arange(FRONT)[:, None] - [PEAK, PEAK+12]
    penalty = .047*(np.maximum(-tau, 0)/[3, 7])**2 + .005*(np.maximum(tau, 0)/[18, 30])**1.5
    penalty[:, 0] += .047*(1-fade(tau[:, 0], -6, -1))
    penalty[:, 1] += .047*(1-fade(tau[:, 1], -13, -3)) + .1175*(1-fade(tau[:, 1], -18, -12))
    penalty[:, 1] *= 2
    colour = weight[:, None]*[1.45, .8]
    cue = weight*.85*curve(30, 2, 390, 2.5, 950, 1, 1460, 1.85, 2050, 1.85, 3700, 3.3,
                           12000, 3.3, 18000, .5)[::step]

    def loss(x):
        x = x.reshape(FRONT, 2)
        near, far = rfft(x, n=n, axis=0).T
        h = np.column_stack((near+far, near-far))
        mag = np.maximum(1e-9, abs(h))
        err, cross, change = mag-t, far-c*near, near-ref
        value = ((colour*err**2).sum() + (cue*abs(cross)**2).sum()
                 + .024*(weight*abs(change)**2).sum())
        m, s = (colour*err/mag*h).T
        grad = np.column_stack((m+s-cue*cross*c.conj()+.024*weight*change, m-s+cue*cross))
        grad[[0, -1]] *= 2
        grad = irfft(grad, n=n, axis=0)[:FRONT]
        return value/n + (penalty*x*x).sum(), (grad + 2*penalty*x).ravel()

    result = minimize(loss, start.ravel(), jac=True, method='L-BFGS-B',
                      options={'ftol': 1e-12, 'gtol': 1e-9, 'maxiter': 180})
    if result.status not in (0, 1):
        raise ValueError(result.message)
    x = result.x.reshape(FRONT, 2)*(1-fade(np.arange(FRONT), .76*FRONT, FRONT))[:, None]
    return np.pad(np.column_stack((x, x[:, ::-1])), ((0, N-FRONT), (0, 0)))


def reflections(channel, target):
    left, right = channel(7), channel(8)
    h = speakers(.73*(left+right) + .48*channel(3), left-right)
    h *= window(T, 2.6, 4, 153, 210)[:, None]
    # Short upper-front, side and upper-side arrivals, then the measured decay.
    early = (1-fade(T, 1, 2.5))[:, None]
    for i, dl, dr, level in [(13, 5.1, 6.5, 1), (11, 9.95, 8.95, .72), (19, 15.1, 17.3, .57)]:
        a = np.roll(channel(i)*early, round(dl*48), axis=0)
        b = np.roll(channel(i+1)*early, round(dr*48), axis=0)
        h += .16*level*speakers(.6*(a+b), a-b)

    spectrum = fft(h)
    room = np.zeros_like(h)
    edges = [0, 320, 800, 1500, 3150, 6300, 11000, 24000]
    decay = [-.004, -.0002, -.0015, -.001, .0065, .003, .021]
    for lo, hi, slope in zip(edges, edges[1:], decay):
        highpass = fade(F, lo*.68, lo*1.36) if lo else 1
        band = highpass*(1-fade(F, hi*.68, hi*1.36))
        envelope = (1 + .28*fade(T, 7, 26))*np.exp(-np.maximum(T, 0)*slope)
        room += inverse(spectrum*band[:, None])*envelope[:, None]

    # Keep sub-bass in the direct path. Set wet energy independently for
    # common and difference signals while keeping both ears linked.
    colour = curve(50, 0, 100, .01, 150, .1, 220, .63, 360, .94, 800, .95, 1550, 1, 3200, .96,
                   5000, .82, 7800, .68, 10800, .52, 16000, .21, 20200, 0)
    mask = window(T, 2.45, 3.3, 162, 209)[:, None]
    wet = []
    for x, t, amount in zip(components(room), target.T, [.33, .43]):
        h = fft(x)
        for _ in range(5):
            energy = np.sqrt(smooth(np.mean(abs(h)**2, axis=1), .105, 29))
            scale = np.clip(colour*amount*t/np.maximum(energy, 1e-8), 0, 6)
            h = fft(inverse(h*scale[:, None]**.88)*mask)
        wet.append(inverse(h))
    return speakers(*wet)


def minimum_phase(log_gain):
    cepstrum = inverse(log_gain)
    cepstrum[1:N//2] *= 2
    cepstrum[N//2+1:] = 0
    return np.exp(fft(cepstrum))


def steady_centre(front, room, ratio=.20, send=SEND):
    # At a narrow cancellation in one ear, a centred note can appear far
    # to one side. Bound the ear difference relative to the combined mean.
    # The direct paths are identical for this input. Apply equal and opposite
    # corrections to early reflections, leaving the mean and late decay intact.
    limit = ratio*abs(fft((front/send + room).mean(axis=1)))
    early = window(T, 2.6, 3.6, 38, 74)
    for _ in range(12):
        d = .5*fft(room[:, 0] - room[:, 1])
        excess = d*np.maximum(0, 1-limit/np.maximum(abs(d), 1e-9))
        change = 1.5*inverse(excess)*early
        room[:, 0] -= change
        room[:, 1] += change
    return early


def balance(front, room, target):
    # Fit the combined response at typical room levels. Correct both direct
    # ears together, then adjust only early reflections to tame combs.
    direct, wet = [], []
    mask = window(T, 2.55, 3.25, 156, 207)[:, None]
    band = window(F, 105, 270, 15700, 19700)[:, None]
    for i, (a, b, t) in enumerate(zip(components(front), components(room), target.T)):
        v, u = fft(a), fft(b)
        goal = t*gain(curve(150, 0, 700, -.06, 2000, -.18, 4000, -.18, 8500, -.12, 15000, -.02, 21000, 0)*i)
        energy = np.sqrt(smooth(np.mean(abs(u)**2, axis=1), .105, 27))
        for _ in range(2):
            measured = smooth(np.mean(abs(v+.80*u)**2, axis=1), .068, 13)
            change = .5*np.log(smooth(goal**2, .068, 13)/np.maximum(measured, 1e-9))
            correction = minimum_phase(.64*(.78 if i else .94)*np.clip(change, -.2, .2))
            v = fft(inverse(v*correction[:, None])*(1-fade(T, 7.8, 10.1))[:, None])
        for _ in range(6):
            combined = v+SEND*u
            error = np.log(goal[:, None]/np.maximum(1e-4, abs(combined)))
            broad = np.column_stack([smooth(d, .045, 13) for d in error.T])
            change = np.clip(.20*error + .77*broad, -.31, .55)*band
            u = fft(inverse(u + combined*change)*mask)
            measured = np.sqrt(smooth(np.mean(abs(u)**2, axis=1), .105, 27))
            u *= np.clip(energy/np.maximum(1e-9, measured), .55, 1.9)[:, None]**.78
            u = fft((b + (inverse(u)-b)*(1-fade(T, 24, 86))[:, None])*mask)
        # Preserve low-frequency symmetry as the room gain changes.
        u += .46*(1-fade(F, 380, 830))[:, None]*((-1)**i*u[:, ::-1] - u)
        direct.append(inverse(v))
        wet.append(inverse(u)*mask)
    return direct, wet


def prepare(path):
    checked(path, IOSR)
    data = loadmat(path)['brir']

    @cache
    def channel(i):
        pair = data[:, :, i-1]
        first = abs(pair).max(axis=1).argmax()-PEAK
        h = pair[first:first+N]
        return h/np.linalg.norm(h[:PEAK+100])

    target = voicing(channel(3))
    front = fit_front(target, ear_ratio(channel(7), channel(8)))
    direct, wet = balance(front, reflections(channel, target), target)
    return speakers(*direct)[:FRONT], speakers(*wet)[:ROOM]
