#include "acustica.h"

#include <math.h>
#include <stdint.h>
#include <string.h>

#define PI 3.14159265358979323846f
#define BAND_COUNT (AC_FEATURES / 2)
#define FRAME_COUNT (AC_RATE / AC_FRAME)
#define CRY_ACTIVE_FRAMES 12
#define CRY_QUIET_RANK 6

static const unsigned edges[BAND_COUNT + 1] = {
    1, 3, 5, 8, 12, 17, 23, 32, 45, 61, 82, 109, 145, 193, 257
};

static void fft(float real[AC_FRAME], float imag[AC_FRAME])
{
    for (unsigned i = 1, j = 0; i < AC_FRAME; ++i) {
        unsigned bit = AC_FRAME >> 1;
        for (; j & bit; bit >>= 1) {
            j ^= bit;
        }
        j ^= bit;
        if (i < j) {
            const float value = real[i];
            real[i] = real[j];
            real[j] = value;
        }
    }
    for (unsigned size = 2; size <= AC_FRAME; size *= 2) {
        const unsigned half = size / 2;
        const float angle = -2.0f * PI / size;
        const float step_r = cosf(angle);
        const float step_i = sinf(angle);
        for (unsigned start = 0; start < AC_FRAME; start += size) {
            float wr = 1.0f;
            float wi = 0.0f;
            for (unsigned offset = 0; offset < half; ++offset) {
                const unsigned a = start + offset;
                const unsigned b = a + half;
                const float tr = wr * real[b] - wi * imag[b];
                const float ti = wr * imag[b] + wi * real[b];
                real[b] = real[a] - tr;
                imag[b] = imag[a] - ti;
                real[a] += tr;
                imag[a] += ti;
                const float next_r = wr * step_r - wi * step_i;
                wi = wr * step_i + wi * step_r;
                wr = next_r;
            }
        }
    }
}

static void features_and_energies(const float samples[AC_RATE], float result[AC_FEATURES],
                                  float (*frame_energy)[BAND_COUNT])
{
    float real[AC_FRAME];
    float imag[AC_FRAME];
    float hann[AC_FRAME];
    float sum[BAND_COUNT] = {0};
    float squares[BAND_COUNT] = {0};
    for (unsigned i = 0; i < AC_FRAME; ++i) {
        hann[i] = 0.5f - 0.5f * cosf(2.0f * PI * i / (AC_FRAME - 1));
    }
    for (unsigned frame = 0; frame < FRAME_COUNT; ++frame) {
        for (unsigned i = 0; i < AC_FRAME; ++i) {
            real[i] = samples[frame * AC_FRAME + i] * hann[i];
            imag[i] = 0.0f;
        }
        fft(real, imag);
        float energy[BAND_COUNT] = {0};
        float total = 0.0f;
        for (unsigned band = 0; band < BAND_COUNT; ++band) {
            for (unsigned k = edges[band]; k < edges[band + 1]; ++k) {
                energy[band] += real[k] * real[k] + imag[k] * imag[k];
            }
            total += energy[band];
        }
        if (frame_energy) {
            memcpy(frame_energy[frame], energy, sizeof energy);
        }
        for (unsigned band = 0; band < BAND_COUNT; ++band) {
            const float value = logf((energy[band] + 1e-12f) / (total + 1e-12f));
            sum[band] += value;
            squares[band] += value * value;
        }
    }
    for (unsigned band = 0; band < BAND_COUNT; ++band) {
        const float mean = sum[band] / FRAME_COUNT;
        result[band] = mean;
        result[band + BAND_COUNT] = sqrtf(fmaxf(0.0f, squares[band] / FRAME_COUNT - mean * mean));
    }
}

void ac_features(const float samples[AC_RATE], float result[AC_FEATURES])
{
    features_and_energies(samples, result, NULL);
}

static float quiet_band_energy(const float frames[FRAME_COUNT][BAND_COUNT], unsigned band)
{
    float values[FRAME_COUNT];
    for (unsigned frame = 0; frame < FRAME_COUNT; ++frame) {
        values[frame] = frames[frame][band];
    }
    for (unsigned rank = 0; rank <= CRY_QUIET_RANK; ++rank) {
        unsigned least = rank;
        for (unsigned frame = rank + 1; frame < FRAME_COUNT; ++frame) {
            if (values[frame] < values[least]) {
                least = frame;
            }
        }
        const float previous = values[rank];
        values[rank] = values[least];
        values[least] = previous;
    }
    return values[CRY_QUIET_RANK];
}

void ac_cry_features(const float samples[AC_RATE], float result[AC_CRY_FEATURES])
{
    float energy[FRAME_COUNT][BAND_COUNT];
    features_and_energies(samples, result, energy);

    float total[FRAME_COUNT] = {0};
    unsigned order[FRAME_COUNT];
    for (unsigned frame = 0; frame < FRAME_COUNT; ++frame) {
        for (unsigned band = 0; band < BAND_COUNT; ++band) {
            total[frame] += energy[frame][band];
        }
        unsigned position = frame;
        while (position > 0 && total[order[position - 1]] > total[frame]) {
            order[position] = order[position - 1];
            --position;
        }
        order[position] = frame;
    }

    float quiet[BAND_COUNT];
    for (unsigned band = 0; band < BAND_COUNT; ++band) {
        quiet[band] = 0.8f * quiet_band_energy(energy, band);
    }

    float sum[BAND_COUNT] = {0};
    float squares[BAND_COUNT] = {0};
    for (unsigned i = FRAME_COUNT - CRY_ACTIVE_FRAMES; i < FRAME_COUNT; ++i) {
        const unsigned frame = order[i];
        float selected[BAND_COUNT];
        float selected_total = 0.0f;
        for (unsigned band = 0; band < BAND_COUNT; ++band) {
            selected[band] = fmaxf(energy[frame][band] - quiet[band], 0.10f * energy[frame][band]);
            selected_total += selected[band];
        }
        for (unsigned band = 0; band < BAND_COUNT; ++band) {
            const float value = logf((selected[band] + 1e-12f) / (selected_total + 1e-12f));
            sum[band] += value;
            squares[band] += value * value;
        }
    }
    for (unsigned band = 0; band < BAND_COUNT; ++band) {
        const float mean = sum[band] / CRY_ACTIVE_FRAMES;
        result[AC_FEATURES + band] = mean;
        result[AC_FEATURES + BAND_COUNT + band] =
            sqrtf(fmaxf(0.0f, squares[band] / CRY_ACTIVE_FRAMES - mean * mean));
    }
}

int ac_predict(const float input[AC_FEATURES],
               const float weights[AC_CLASSES][AC_FEATURES],
               const float bias[AC_CLASSES], float *score)
{
    float logits[AC_CLASSES];
    int best = 0;
    for (int label = 0; label < AC_CLASSES; ++label) {
        logits[label] = bias[label];
        for (unsigned i = 0; i < AC_FEATURES; ++i) {
            logits[label] += weights[label][i] * input[i];
        }
        if (logits[label] > logits[best]) {
            best = label;
        }
    }
    float denominator = 0.0f;
    for (int label = 0; label < AC_CLASSES; ++label) {
        denominator += expf(logits[label] - logits[best]);
    }
    *score = 1.0f / denominator;
    return best;
}

void ac_test_signal(unsigned pattern, float samples[AC_RATE])
{
    static const float frequencies[AC_CLASSES] = {140.0f, 1970.0f, 620.0f};
    uint32_t random = UINT32_C(2026) + pattern;
    for (unsigned i = 0; i < AC_RATE; ++i) {
        const float t = (float)i / AC_RATE;
        const float carrier = sinf(2.0f * PI * frequencies[pattern] * t);
        const float envelope = 0.6f + 0.3f * sinf(2.0f * PI * 4.0f * t);
        random = UINT32_C(1664525) * random + UINT32_C(1013904223);
        const float noise = ((random >> 8) / 16777216.0f - 0.5f) * 0.038f;
        samples[i] = 0.22f * carrier * envelope + noise;
    }
}
