#pragma once

#include <math.h>
#include <stdbool.h>

#include "modelo_llanto.h"

static inline bool ac_cry_confirm(const float input[AC_CRY_FEATURES], unsigned *history, float *score)
{
    float window = AC_CRY_OUTPUT_BIAS;
    for (unsigned unit = 0; unit < AC_CRY_HIDDEN; ++unit) {
        float hidden = AC_CRY_WINDOW_BIAS[unit];
        for (unsigned i = 0; i < AC_FEATURES; ++i) {
            hidden += AC_CRY_WINDOW_WEIGHTS[unit][i] * input[i];
        }
        window += AC_CRY_OUTPUT_WEIGHTS[unit] * fmaxf(0.0f, hidden);
    }
    window = 1.0f / (1.0f + expf(-window));

    float frames = AC_CRY_FRAME_BIAS;
    for (unsigned i = 0; i < AC_CRY_FEATURES; ++i) {
        frames += AC_CRY_FRAME_WEIGHTS[i] * input[i];
    }
    frames = 1.0f / (1.0f + expf(-frames));
    *score = frames;

    const bool agrees = window >= AC_CRY_REPEAT_WINDOW && frames >= AC_CRY_REPEAT_FRAMES;
    const bool repeated = agrees && *history != 0;
    *history = ((*history << 1) | (unsigned)agrees) & AC_CRY_HISTORY_MASK;
    return repeated || (window >= AC_CRY_STRONG_WINDOW && frames >= AC_CRY_STRONG_FRAMES);
}

static inline bool ac_cry_apply(const float input[AC_CRY_FEATURES], float threshold, unsigned *history,
                                int *label, float *score, float *cry_score)
{
    const bool cry = ac_cry_confirm(input, history, cry_score);
    if (*label == 1 && *score >= threshold) {
        return true;
    }
    if (cry) {
        *label = 2;
        *score = *cry_score;
    }
    return cry;
}
