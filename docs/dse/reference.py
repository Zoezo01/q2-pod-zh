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
"""The Diamond Sound Engine in plain Python, written from the white paper beside it.

This reference shares no code with the player. Its tests cover both Room inputs
and the complete decay. Run it to check the paper's test values. To process music,
call engine() with float samples, shape (frames, 2), where 1.0 is full scale. Needs NumPy."""
from pathlib import Path

import numpy as np

CROSSFEED = {"Low": (650, 9.5), "Medium": (700, 6.0), "High": (700, 4.5)}


def smart_width(x, rate, percent):
    """Above 100%: raise the side above 150 Hz and leave the middle alone."""
    amount, g = (percent - 100) / 100, np.pi * 166 / rate
    norm = 1 / (1 + g * (2**.5 + g))
    band = bass = 0.0
    out = np.empty_like(x)
    for n, (left, right) in enumerate(x):
        side = (left - right) / 2
        high = norm * (side - bass - (2**.5 + g) * band)
        mid = band + g * high
        band, bass = mid + g * high, bass + 2 * g * mid
        extra = amount * (high + 2 * (3**.5 - 2**.5) * mid)
        out[n] = left + extra, right - extra
    return out


def plain_width(x, percent):
    """50% to 150%, Smart Width off: above 100% the middle gets quieter instead."""
    w = percent / 100
    mid, side = (x[:, 0] + x[:, 1]) / 2, (x[:, 0] - x[:, 1]) / 2
    mid, side = mid / max(1, w), side * w / max(1, w)
    return np.stack([mid + side, mid - side], axis=1)


def attack_lift(x, rate, most):
    """Dynamics: the lift each frame asks for, and the highest input peak of its attack."""
    k, hold = 40 / rate, 3 * rate // 100
    peak = body = hit = 0.0
    wait = 0
    out = np.zeros((len(x), 2))
    for n, top in enumerate(np.clip(np.abs(x).max(axis=1), .001, 1)):
        fast = wait == 0
        wait = max(wait - 1, 0)
        peak -= 4 * k * peak if fast else k * min(peak, .5) / 2
        if top > peak:
            peak, wait = top, hold
        body = max(body, .001)
        edge = body + min(body, .5) / 4
        body += (2 * k if fast else k) * (peak - body)
        if peak <= edge:
            hit = 0.0
            continue
        hit = max(hit, peak)
        out[n] = min(most * min(1, 2 * (peak - edge) / peak), 1 - hit), hit
    return out


def share_lift(wide, lifts):
    """Give each attack only the lift that Smart Width has not already added."""
    out, top = wide.copy(), 0.0
    for n, (lift, hit) in enumerate(lifts):
        if not hit:
            top = 0.0
        elif lift:
            top = max(top, np.abs(wide[n]).max())
            out[n] *= max(1, hit * (1 + lift) / top) if top > hit else 1 + lift
    return out


def room(x, rate, paths):
    """paths: left to left, left to right, right to left, right to right, shape (frames, 4)."""
    size = 1 << (len(x) + len(paths) - 1).bit_length()
    left, right = np.fft.rfft(x, size, axis=0).T
    ll, lr, rl, rr = np.fft.rfft(paths * .5012 * 44100 / rate, size, axis=0).T
    ears = np.stack([left * ll + right * rl, left * lr + right * rr], axis=1)
    return np.fft.irfft(ears, size, axis=0)[:len(x)]


def crossfeed(x, rate, level):
    cut, feed = CROSSFEED[level]
    low_db, high_db = -5 / 6 * feed - 3, feed / 6 - 3
    low, high = 10 ** (low_db / 20), 1 - 10 ** (high_db / 20)
    a = np.exp(-2 * np.pi * cut / rate)
    b = np.exp(-2 * np.pi * cut * 2 ** ((low_db - 20 * np.log10(high)) / 12) / rate)
    lows = highs = last = np.zeros(2)
    out = np.empty_like(x)
    for n, now in enumerate(x):
        lows = low * (1 - a) * now + a * lows
        highs = (1 - high * (1 - b)) * now - b * last + b * highs
        last = now
        out[n] = (highs + lows[::-1]) / (1 - high + low)
    return out


def limit(x, rate):
    """One gain for both ears. It drops at once and comes back over 100 ms."""
    held, out = 0.0, x.copy()
    for n, top in enumerate(np.abs(x).max(axis=1)):
        over = max(top - 1, 0)
        held = max(over, over + (held - over) * (1 - 10 / rate))
        out[n] /= 1 + held
    return out


def engine(x, rate, percent=100, smart=True, dynamics=0, paths=None, feed=None):
    """dynamics: 0 Off, 1 Low, 2 High. Pass paths for the room or feed for Crossfeed, not both."""
    x = np.asarray(x, float)
    wider = smart and percent > 100
    y = smart_width(x, rate, percent) if wider else x
    if dynamics:
        y = share_lift(y, attack_lift(x, rate, .2 * dynamics))
    if not wider and percent != 100:
        y = plain_width(y, percent)
    if paths is not None:
        y = room(y, rate, paths)
    elif feed:
        y = crossfeed(y, rate, feed)
    return limit(y, rate) if wider or feed or paths is not None else y


def load_paths(rate):
    wav = Path(__file__).resolve().parents[2] / f"assets/surround/surround-{rate}.wav"
    return np.frombuffer(wav.read_bytes()[56:], "<f4").reshape(-1, 4).astype(float)


def check(name, y, wanted):
    for n, pair in wanted.items():
        np.testing.assert_allclose(y[n], pair, atol=2e-5, rtol=0, err_msg=f"{name} frame {n}")
    print("ok", name)


def check_room(process, show_targets=False):
    """Each input excites two paths. Check LL, LR, RL, RR in that order."""
    targets = {
        20:    ( .09368228526,  .00018432772,  .00016844594,  .09727925110),
        21:    ( .03896441506,  .00111062133,  .00072577714,  .04577549759),
        1000:  (-.00114193393,  .00030271976, -.00009443882,  .00073159871),
        2048:  (-.00008567001,  .00124622285, -.00000009903, -.00028752611),
        4096:  (-.00029436691, -.00023766904,  .00030789135,  .00006382572),
        8192:  ( .00003750296, -.00010483113,  .00004778998, -.00018017930),
        31438: (-.00000257474, -.00000372306,  .00000255011, -.00000289519),
    }
    energy = (.0378796700727, .0052971807404, .0054320664354, .0386703067290)
    outputs = []
    for speaker in range(2):
        click = np.zeros((32768, 2))
        click[0, speaker] = .5
        outputs.append(process(click))
    y = np.column_stack(outputs).astype(float)
    if y.shape != (32768, 4):
        raise ValueError("Expected 32,768 stereo output frames per impulse")
    for n, row in targets.items():
        np.testing.assert_allclose(y[n], row, atol=2e-7, rtol=0, err_msg=f"Room frame {n}")
        if show_targets:
            print(n, *(f"{value:.11f}" for value in y[n]))
    total = np.sum(y*y, axis=0)
    np.testing.assert_allclose(total, energy, atol=0, rtol=1e-5, err_msg="Room energy")
    if show_targets:
        print("Energy", *(f"{value:.13f}" for value in total))
    print("ok Room, both impulses and four path energies")


if __name__ == "__main__":
    # The test values from the paper, at 48 kHz.
    click, step, side, loud = np.zeros((4, 4800, 2))
    click[0, 0] = .5
    step[:] = .5
    side[:, 0] = .5
    loud[:] = .5
    loud[0] = 1.5
    check("Smart Width 150%", engine(click, 48000, 150),
          {0: (0.62394, -0.12394), 10: (-0.00202, 0.00202), 100: (-0.00039, 0.00039)})
    check("Dynamics High", engine(step, 48000, dynamics=2),
          {0: (0.7, 0.7), 1440: (0.5501, 0.5501), 2000: (0.5, 0.5)})
    check("Smart Width 120% and Dynamics High", engine(side, 48000, 120, dynamics=2),
          {0: (0.7, -0.06315), 100: (0.63584, 0.00101), 2000: (0.5, 0.0)})
    check("Peak limiter", engine(loud, 48000, 120),
          {0: (1.0, 1.0), 1: (0.33336, 0.33336), 4799: (0.42231, 0.42231)})
    check("Crossfeed Medium", engine(click, 48000, feed="Medium"),
          {0: (0.40898, 0.01462), 1: (-0.0091, 0.01334), 10: (-0.00288, 0.00585)})
    check_room(lambda x: engine(x, 48000, paths=load_paths(48000)))
