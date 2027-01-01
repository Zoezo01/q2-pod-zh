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
"""Rebuild the reflection edit from the recentered responses. See surround-notice.txt.

This is an offline fit. The player and firmware builder use the finished WAVs.
"""

import sys

import numpy as np
from scipy.fft import irfft, rfft, rfftfreq
from scipy.optimize import minimize
from scipy.sparse import csr_matrix


DIRECT = {44100: 19, 48000: 20}


def ms(taps):
    """Change basis at both ends. MM, MS, SM, SS. Its own inverse."""
    return taps @ np.array([[1, 1, 1, 1], [1, -1, 1, -1],
                            [1, 1, -1, -1], [1, -1, -1, 1]]) * .5


def time_ms(taps, rate):
    return (np.arange(len(taps)) - DIRECT[rate]) * 1000 / rate


def fade(x, start, stop):
    return .5 - .5 * np.cos(np.pi * np.clip((x - start) / (stop - start), 0, 1))


def window(x, a, b, c, d):
    return fade(x, a, b) * (1 - fade(x, c, d))


def mirror(h, rate, *, balance_weight=1.0):
    """Fit the reflections for balanced pans while retaining the mid and side spectra."""
    n = 32768
    f = rfftfreq(n, 1 / rate)
    t = time_ms(h, rate)
    count = np.searchsorted(t, 80)
    envelope = window(t[:count], 2, 7, 47, 80)[:, None]
    bandpass = window(f, 890, 1210, 11500, 14900)[:, None]
    scale = np.array([.65, 1, 1, .65])
    m = ms(h)
    original = rfft(m, n, axis=0)

    # Average cross-power over overlapping bands on the ERB-rate scale.
    def erb(hz):
        return 21.4 * np.log10(1 + .00437 * hz)

    grid = np.arange(erb(830), erb(13400) + .01, .4)
    centers = (10**(grid / 21.4) - 1) / .00437
    bands = np.exp(-.5 * ((erb(f) - grid[:, None]) / .4)**2)
    bands /= bands.sum(axis=1, keepdims=True)
    bands[bands < 1e-9] = 0
    bands = csr_matrix(bands)

    def features(x):
        # A pan with inputs (M,S) = (1,p) produces ear signals
        # a + b + p(c + d) and a - b + p(c - d). For opposite pans,
        # the first three real cross-terms below determine mirror error.
        a, b, c, d = x.T
        ab, dc = a.conj() * b, d.conj() * c
        power = (abs(x)**2).reshape(-1, 2, 2).sum(axis=2)
        values = np.column_stack([power, ab.real, dc.real, (a.conj()*c + d.conj()*b).real,
                                  ab.imag, dc.imag])
        return bands @ values, power

    target, power = features(original)
    mid, side = target[:, 0], target[:, 1]
    target[:, 2:] = 0
    gate = window(centers, 830, 1150, 10000, 13400)
    phase = 1 - fade(centers, 1370, 2210)
    weights = np.column_stack([2.2/mid, 2.2/side, 1.4/mid, .9/side, 1/np.sqrt(2*mid*side),
                               phase/mid, .6*phase/side])
    # The white paper varies the three real cross-terms together for sensitivity tests.
    weights[:, 2:5] *= balance_weight
    weights = (weights * gate[:, None])**2 / len(gate)

    # Also penalize changing the spectrum inside a band. Soften the relative
    # error in deep nulls to avoid chasing individual cancellation frequencies.
    smooth = np.column_stack([np.interp(f, centers, p) for p in (mid, side)])
    density = window(f, 830, 1150, 11300, 13700) / (f + 230)
    density /= density.sum()
    local = (.75 / (.55*smooth + .45*power))**2 * density[:, None]
    penalty = .045 / np.sum(m*m)

    def filter_change(x):
        return irfft(rfft(x, n, axis=0) * bandpass, axis=0)[:count]

    def residual(z):
        return envelope * filter_change(z.reshape(count, 4)) * scale

    def loss(z):
        x = original + rfft(residual(z), n, axis=0)
        values, energy = features(x)
        err, diff = values - target, energy - power
        cost = np.sum(weights * err**2) + np.sum(local * diff**2) + penalty * np.dot(z, z)
        # Differentiate through the power, band averages and Fourier transform.
        p, q, u, v, w, mid_phase, side_phase = (bands.T @ (weights * err)).T
        p += local[:, 0] * diff[:, 0]
        q += local[:, 1] * diff[:, 1]
        a, b, c, d = x.T
        grad = np.column_stack([2*p*a + (u-1j*mid_phase)*b + w*c,
                                2*p*b + (u+1j*mid_phase)*a + w*d,
                                2*q*c + (v+1j*side_phase)*d + w*a,
                                2*q*d + (v-1j*side_phase)*c + w*b])
        taps = irfft(grad, axis=0)[:count] * (n / 2)
        return .5 * cost, filter_change(taps * scale * envelope).ravel() + penalty * z

    fit = minimize(loss, np.zeros(count * 4), method="L-BFGS-B", jac=True,
                   options={"ftol": 1e-12, "gtol": 2e-7, "maxiter": 980})
    if not fit.success:
        raise RuntimeError(fit.message)
    out = h.copy()
    out[:count] += ms(residual(fit.x))
    return out


if __name__ == "__main__":
    wav = sys.stdin.buffer.read()
    rate = int.from_bytes(wav[24:28], "little")
    if rate not in DIRECT or wav[48:52] != b"data" or len(wav) != 56 + 16 * ((32768 * rate + 47999) // 48000):
        raise SystemExit("Expected a four-channel Q2 Pod surround WAV on stdin")
    taps = np.frombuffer(wav, dtype="<f4", offset=56).reshape(-1, 4).astype(float)
    sys.stdout.buffer.write(wav[:56] + mirror(taps, rate).astype("<f4").tobytes())
