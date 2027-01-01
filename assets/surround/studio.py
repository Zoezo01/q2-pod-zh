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
"""Fit DSE Studio and Spatial from the Surrey measurements. See spatial-notice.txt.

OPENBLAS_NUM_THREADS=1 python3 -B assets/surround/studio.py path/to/angle_0.0.mat
Modified to limit centre ripple and ear level differences on held notes
through the treble in both rooms and refine Spatial's early reflections.
Only the finished WAVs go on the player.
"""
from pathlib import Path
import sys

import numpy as np
from scipy.fft import irfft, rfft, rfftfreq
from scipy.optimize import minimize
from scipy.sparse import csr_matrix

from field import (F, FRONT, N, PEAK, RATE, ROOM, T, W, components, curve, fft, filters,
                   inverse, prepare, smooth, speakers, steady_centre)
from mirror import fade, window
from rooms import gain, write


def voicing():
    # Common and difference inputs have separate targets. Keep some bass
    # crossfeed, then let the two curves converge through the vocal range.
    level = curve(30, .18, 85, .18, 160, .09, 300, .03, 700, .02, 1300, .055, 2300, .055,
                  3600, -.015, 5400, -.06, 12000, -.06, 16000, -.24, 18500, -.7,
                  20000, -2, 21600, -5, 24000, -16)
    side = curve(40, -4.8, 110, -4.32, 185, -3.216, 315, -1.824, 480, -.864, 690, -.30,
                 1000, -.26, 3000, -.26, 5000, -.10, 9200, -.06, 13500, -.03, 16000, 0)
    return gain(np.column_stack((level, level+side)) - 1.03)


def reflections(room, target, spatial):
    # Preserve the measured arrivals. Favour early reflections and fit the
    # power of the ear sum and difference separately for each input. Their
    # relative energies set the real part of the diffuse coherence.
    mask = window(T, 2.55, 3.5, 144, 206)
    decay = 1.05 if spatial else .61
    levels = (.42, .432) if spatial else (.26, .33)
    limits = (.335, .148) if spatial else (.21, .16)
    envelope = 1.2 + (decay-1.2)*fade(T, 8, 46)
    roll = curve(70, 0, 130, .02, 220, .16, 355, .63, 510, .91, 960, .99, 1500, .96,
                 2570, 1, 4100, 1, 7200, .83, 10500, .58, 14800, .26, 20000, .03, 23000, 0)
    coherence = curve(85, 1, 330, .98, 500, .60, 800, .22, 1250, 0, 2000, .025,
                      4900, .04, 13900, .02, 24000, 0)
    result = []
    for i, (pair, level) in enumerate(zip(components(room), levels)):
        left, right = inverse(fft(pair)).T * envelope * mask
        ears = np.column_stack((left+right, left-right))*.5
        for j in (0, 1):
            goal = target[:, i]*level*roll*np.sqrt(.5*(1 + (-1)**(i+j)*coherence))
            if not i:
                ramp = fade(F, 380, 1100)
                goal *= (1.15 if j else .85) * (.7 + .3*ramp if spatial else .55 + .45*ramp)
            h = fft(ears[:, j])
            for step in [.85, .65, .65, .65]:
                scale = goal/(np.sqrt(smooth(abs(h)**2, .088, 33)) + 1e-10)
                h = fft(inverse(h*np.clip(scale, 0, 2.6)**step)*mask)
            if not i:
                # A narrow cancellation at one ear can move a held note
                # even when the band average is flat. Bound both the sum
                # and the difference, changing only the early reflections.
                limit = limits[j]*target[:, 0]
                early = window(T, 2.6, 3.6, 40, 110)
                for _ in range(30):
                    excess = h * np.maximum(0, 1-limit/np.maximum(abs(h), 1e-9))
                    h -= 1.6 * fft(inverse(excess)*early)
            ears[:, j] = inverse(h)
        mid, side = ears.T
        result.append(np.column_stack((mid+side, mid-side)))
    return speakers(*result)[:ROOM]


def front(pair, room, target):
    """Fit a mirrored pair against both ears, including interference with the room."""
    n = 4096
    step = N//n
    hz, w, goal = F[::step], W[::step], target[::step]
    bands, bank = filters(.046, 18)
    bank = bank[:, ::step]
    bank = csr_matrix(bank.multiply(1/np.maximum(np.asarray(bank.sum(axis=1)), .0001)))
    power = np.maximum(bank @ (goal**2), .13)
    weight = (1-fade(bands, 15800, 21100))[:, None]*[1, .45]/(len(bands)*power**2)
    weight[:, 1] *= .35 + .65*fade(bands, 640, 960)
    wet = np.stack(components(fft(room)[::step]), axis=1)
    wet_power = np.mean(abs(wet)**2, axis=2)
    wet[:, 1, 1] *= -1  # The right ear has opposite polarity for a difference input.
    average = np.mean(wet, axis=2)

    # Retain the measured ear ratio at high frequencies. At low frequencies
    # anchor the delay independently of level, including near the bass shelf.
    original = fft(pair)[::step, :2]
    edge = np.sqrt(np.mean(goal**2, axis=1))
    guide = original*edge[:, None]/(np.linalg.norm(original, axis=1)[:, None] + 1e-9)
    low = curve(50, .305, 440, .30, 650, .275, 940, .235, 1500, .15, 3400, .165)[::step]
    delay = curve(40, 12.2, 660, 12.2, 1100, 12.3, 1750, 11.6)[::step]
    mix = fade(hz, 1050, 1540)
    ratio = (1-mix)*low*np.exp(-1j*w*delay) + mix*original[:, 1]/original[:, 0]
    guide[:, 1] = ratio*guide[:, 0]
    guide[:, 1] += .108*np.exp(-1j*w*(PEAK+12))*window(hz, 1650, 4300, 14400, 19100)
    far = curve(60, .3, 600, .287, 940, .26, 1280, .21, 1850, .12, 2800, .16, 4100, .13,
                6300, .1, 9700, .1, 14100, .085, 18700, .05, 22000, .02)[::step]*edge
    phase = np.exp(1j*w*12.2)
    scale = 1/(hz+280)
    scale /= scale.sum()
    ear_weight = scale[:, None]*[.1, .52]
    timing = 30*(1-fade(hz, 440, 1096))*scale*(500/np.maximum(hz, 150))**2
    level = .69*scale*window(hz, 450, 980, 12500, 17800)
    shape = scale[:, None]*.079*[1, .65]*(1-fade(hz, 7000, 18800))[:, None]**2
    tau = np.arange(FRONT)[:, None] - [PEAK, PEAK+12]
    penalty = .014*((np.maximum(-tau, 0)/[2, 6])**2 + .08*(np.maximum(tau, 0)/[12, 18])**1.75)
    penalty[:, 1] += .014*(1-fade(tau[:, 1], -10, -2))

    def loss(y):
        y = y.reshape(FRONT, 2)
        h = rfft(y, n=n, axis=0)
        error = h-guide
        cost = np.sum(abs(error)**2*ear_weight)
        grad = ear_weight*error
        lag = (h[:, 1]*phase*h[:, 0].conj()).imag
        cost += np.sum(timing*lag**2)
        grad[:, 1] += 1j*timing*lag*h[:, 0]*phase.conj()
        grad[:, 0] -= 1j*timing*lag*h[:, 1]*phase
        mag = np.maximum(abs(h[:, 1]), 1e-9)
        cost += np.sum(level*(mag-far)**2)
        grad[:, 1] += level*(mag-far)*h[:, 1]/mag

        # The front plays at every setting. Penalise narrow peaks in it
        # and broad colour in the combined response at three return levels.
        z = np.column_stack((h[:, 0]+h[:, 1], h[:, 0]-h[:, 1]))
        mag = np.maximum(1e-12, abs(z))
        cost += np.sum((mag-goal)**2*shape)
        change = shape*(mag-goal)*z/mag
        cross = 2*(z*average.conj()).real
        for g, amount in [(0, .235), (.66, .47), (1, .295)]:
            error = bank @ (mag**2 + g*cross + g*g*wet_power) - power
            cost += amount*np.sum(weight*error**2)
            change += 2*amount*(bank.T @ (weight*error))*(z+g*average)
        grad[:, 0] += change[:, 0]+change[:, 1]
        grad[:, 1] += change[:, 0]-change[:, 1]
        grad[[0, -1]] *= 2
        grad = irfft(grad, axis=0, n=n)[:FRONT]*n
        return cost + np.sum(y*y*penalty), (grad + 2*penalty*y).ravel()

    result = minimize(loss, pair[:, :2].ravel(), method='L-BFGS-B', jac=True,
                      options={'maxiter': 3000, 'ftol': 2e-11, 'gtol': 1e-8, 'maxcor': 12})
    if not result.success:
        raise RuntimeError(result.message)
    y = result.x.reshape(FRONT, 2)*(1-fade(np.arange(FRONT), FRONT*.77, FRONT))[:, None]
    return np.column_stack((y, y[:, ::-1]))


def restore_energy(before, after, part):
    # Solve ||after + gain*part||² = ||before||², keeping the late tail.
    missing = before @ before - after @ after
    overlap = after @ part
    after += part * (missing/(overlap + np.sqrt(overlap**2 + missing*(part @ part))))


def balance_centre(dry, wet):
    # Work from the fitted pair at WAV precision. A held centre gets the
    # full return in both rooms, including the direct sound at both ears.
    dry, wet = (h.astype('f').astype(float) for h in (dry, wet))
    centre = np.pad(components(dry)[0], ((0, N-FRONT), (0, 0)))
    mid = np.pad(components(wet)[0], ((0, N-ROOM), (0, 0)))
    before = .5*(mid[:, 0] - mid[:, 1])
    early = steady_centre(centre, mid, ratio=.16, send=1)
    after = .5*(mid[:, 0] - mid[:, 1])
    # Only the in-phase part of the difference moves the level towards
    # one ear. Limit it on a finer grid, retaining the quadrature cue.
    # Recheck after each energy correction as it can lift a narrow peak.
    mean = rfft((centre+mid).mean(axis=1), n=2*N)
    for _ in range(40):
        ratio = rfft(after, n=2*N)/mean
        target = np.clip(ratio.real, -.095, .095) + 1j*np.clip(ratio.imag, -.15, .15)
        after -= 1.75*irfft(mean*(ratio-target))[:N]*early
        restore_energy(before, after, after*early)
    # Apply one correction to both speakers so their difference is unchanged.
    return wet + (after-before)[:ROOM, None] * [.5, -.5, .5, -.5]


def first_arrivals(wet):
    # For a centred source, favour the measured differences between ears
    # in the first arrivals. Subtract the energy-weighted mean of the
    # envelope so the total difference power stays fixed. Both speakers
    # get the same correction, with opposite signs at the two ears.
    left, right = components(wet)[0].T
    side = .5*(left-right)
    span = window(T[:ROOM], 3, 4, 25, 30)
    early = 1-fade(T[:ROOM], 4, 10)
    power = span*side**2
    tilt = early - (power @ early)/power.sum()
    change = side*(np.sqrt(1 + .30*span*tilt) - 1)
    return wet + change[:, None]*[.5, -.5, .5, -.5]


def smooth_centre(dry, wet, goal, spatial):
    # A cancellation common to both ears passes the ear balance check.
    # Bound the combined magnitude at full return, moving only the early
    # reflections. Restore their energy inside the same window.
    early = window(T[:ROOM], 2.6, 3.6, 60, 105)
    if spatial:
        # Resolve peaks between the original FFT lines. Tighten the bound
        # near Spectral Contrast's 3.5 kHz dip while keeping the same target
        # for listeners who switch contrast off.
        n, steps = 2*N, 1400
        hz = rfftfreq(n, 1/RATE)
        goal = np.interp(hz, F, goal)
        limit = gain(1.45 - .4*window(hz, 2400, 3400, 3500, 3850))
        band = window(hz, 300, 500, 3800, 5400)
    else:
        n, steps = N, 24
        hz, limit = F, gain(.9)
        band = window(hz, 300, 600, 3800, 5400)
    # Favour the lower octaves when returning energy. Spatial's longer
    # fit would otherwise shift too much of it above the vocal range.
    weight = band/np.maximum(hz, 300)**(.7 if spatial else .4)
    # Preserve the 1 kHz level and phase used to match the bypass gain.
    reference = np.exp(2j*np.pi*1000*np.arange(ROOM)/RATE)
    basis = 2*early*reference/early.sum()

    def correction(spectrum):
        delta = early*irfft(spectrum, n=n)[:ROOM]
        return delta - (basis*(reference.conj() @ delta)).real

    front = rfft(.5*dry.sum(axis=1), n=n)
    before = .5*wet.sum(axis=1)
    after = before.copy()
    # Fit the treble separately so filling a narrow notch near 10 kHz
    # cannot take energy from the vocal range or change the direct pair.
    treble = window(hz, 3500, 4900, 16000, 17600)
    for count, region, bound, energy in (
        (steps, band, limit, weight),
        (48, treble, gain(1.75 if spatial else 1.3), treble/np.maximum(hz, 3500)),
    ):
        for _ in range(count):
            h = front + rfft(after, n=n)
            ratio = np.maximum(abs(h)/goal, 1e-9)
            change = h*(np.clip(ratio, 1/bound, bound)/ratio - 1)
            after += 1.25*correction(region*change)
            restore_energy(before, after, correction(energy*rfft(after, n=n)))
    # Equal changes on all four paths preserve both the stereo difference
    # input and the measured difference between ears for a centred input.
    return wet + .5*(after-before)[:, None]


def fit(pair, room, spatial):
    target = voicing()
    wet = reflections(room, target, spatial)
    dry = front(pair, wet, target)
    if spatial:
        # The stronger return needs a second pass on the centre after
        # fitting the front. Keep the stereo difference unchanged.
        mid, side = components(np.pad(wet, ((0, N-ROOM), (0, 0))))
        centre = np.pad(components(dry)[0], ((0, N-FRONT), (0, 0)))
        steady_centre(centre, mid)
        wet = speakers(mid, side)[:ROOM]
    # Balance each ear against the newly fitted centre, then shift the
    # timing of Spatial's ear difference without disturbing the common level.
    wet = smooth_centre(dry, wet, target[:, 0], spatial)
    wet = balance_centre(dry, wet)
    return dry, first_arrivals(wet) if spatial else wet


if __name__ == '__main__':
    # Share the measured pair at WAV precision.
    pair, room = (h.astype('f').astype(float) for h in prepare(Path(sys.argv[1])))
    for name in ('studio', 'spatial'):
        paths = fit(pair, room, name == 'spatial')
        for suffix, h in zip(('', '-room'), paths):
            wav = Path(__file__).with_name(f'{name}{suffix}-48000.wav')
            print(wav.name, f'0x{write(wav, RATE, h):08x}')
