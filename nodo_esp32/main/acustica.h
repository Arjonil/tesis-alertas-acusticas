#pragma once

#define AC_RATE 16000
#define AC_FRAME 512
#define AC_FEATURES 28
#define AC_CRY_FEATURES (2 * AC_FEATURES)
#define AC_CLASSES 3
#define AC_MIN_PEAK 0.0005f

void ac_features(const float samples[AC_RATE], float result[AC_FEATURES]);
void ac_cry_features(const float samples[AC_RATE], float result[AC_CRY_FEATURES]);
int ac_predict(const float input[AC_FEATURES],
               const float weights[AC_CLASSES][AC_FEATURES],
               const float bias[AC_CLASSES], float *score);

void ac_test_signal(unsigned pattern, float samples[AC_RATE]);
