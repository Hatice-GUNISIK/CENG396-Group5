#pragma once
#include "cycle.h"

namespace m2 {

enum class MockFault : uint8_t { None, Saturate, ReadError, Disconnect };

struct MockSensorConfig {
    bool     present      = true;      // false = nothing wired: every read fails
    float    shake_hz     = 2.0f;
    float    amp_counts   = 2000.0f;   // vibration amplitude, raw counts
    int16_t  bias_counts  = 120;       // at-rest offset the pipeline has to remove
    float    noise_counts = 30.0f;     // uniform noise, +/- counts
    uint32_t seed         = 1;
};

struct MockCycleConfig {
    MockSensorConfig sensor[NUM_SENSORS];
    uint64_t still_until_us = 2000000; // no vibration before this, so calibration sees a still sensor
};

class MockCycleSource {
public:
    explicit MockCycleSource(const MockCycleConfig& cfg);
    RawCycle read(uint64_t t_us);
    // Saturate / ReadError apply to the next `count` cycles; Disconnect lasts until inject(i, None).
    void inject(size_t sensor, MockFault f, uint32_t count = 1);

private:
    float noise(size_t i);
    MockCycleConfig cfg_;
    uint32_t rng_[NUM_SENSORS];
    uint32_t sat_left_[NUM_SENSORS] = {0, 0, 0, 0};
    uint32_t err_left_[NUM_SENSORS] = {0, 0, 0, 0};
    bool     disc_[NUM_SENSORS]     = {false, false, false, false};
};

}  // namespace m2