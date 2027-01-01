/* Diamond Sound Engine™ (DSE). Copyright (c) 2026 Diamond Bond
 * SPDX-License-Identifier: GPL-3.0-only
 *
 * Additional terms under GPLv3 section 7(b) and 7(c): preserve this notice
 * and the line below in this material and in the Appropriate Legal Notices
 * displayed by works containing it. Mark changed versions as changed, and
 * do not misrepresent their origin.
 *
 * "Contains the Diamond Sound Engine (DSE) by Diamond Bond,
 * https://github.com/DiamondBond/libdse" */

/* Spectral Contrast, modified for softer peaks in the vocal range.
 * Both ears and both room sends get the same real gain.
 * Build the two shapes on the loader thread. The points are extrema, so each
 * interval has zero slope at both ends in log frequency. */
static const struct {
    float hz, db;
} contour[] = { { 2500, 0 },
                { 2674.985f, -.207628f },
                { 3062.892f, .194501f },
                { 3547.329f, -.523423f },
                { 4004.223f, .201671f },
                { 4580.878f, -.751750f },
                { 5469.824f, .343f },
                { 6236.276f, -.806649f },
                { 6696.937f, .303810f },
                { 7075, 0 },
                { 8060, 0 },
                { 8466.968f, .106297f },
                { 9270.906f, -.149532f },
                { 10198.997f, .128603f },
                { 11916.422f, -.244928f },
                { 13028.251f, .297964f },
                { 14887.104f, -.251418f },
                { 15931.087f, .288258f },
                { 17398.621f, -.199682f },
                { 18172.672f, .013267f },
                { 20000, 0 } };

/* ln(a/b) = 2 atanh((a-b)/(a+b)). Only nearby frequencies are compared. */
static double log_ratio(double a, double b) {
    double v = (a - b) / (a + b), z = v * v;
    return 2 * v * (1 + z * (1. / 3 + z / 5));
}

static void contrast_prepare(spatial *x, unsigned rate) {
    for (unsigned k = 0; k < SHORT_BINS; ++k) {
        unsigned bin[] = { k, HOP + k, 2 * HOP - k, HOP - k };
        for (unsigned j = 0; j < 4; ++j) {
            double f = (double)(bin[j] * rate) / WINDOW;
            x->contour[k][j] = 1;
            if (f > contour[0].hz && f < contour[sizeof contour / sizeof *contour - 1].hz) {
                unsigned i = 1;
                while (f > contour[i].hz) ++i;
                double lo = contour[i - 1].hz, hi = contour[i].hz;
                double t = log_ratio(f, lo) / log_ratio(hi, lo);
                double db =
                    contour[i - 1].db + (contour[i].db - contour[i - 1].db) * t * t * (3 - 2 * t);
                x->contour[k][j] = pow(10, db * .05);
            }
            x->presence[k][j] = f <= 7075 ? x->contour[k][j] : 1;
        }
    }
}
