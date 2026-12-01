#include "mock_cycle_source.h"
#include <math.h>

namespace m2 {

static const double kPi = 3.14159265358979323846;

MockCycleSource::MockCycleSource(const MockCycleConfig& cfg) : cfg_(cfg) {
    for (size_t i = 0; i < NUM_SENSORS; ++i)
        rng_[i] = cfg.sensor[i].seed ? cfg.sensor[i].seed : 1u;
}

float MockCycleSource::noise(size_t i) {       // xorshift32, uniform [-1, 1)
    uint32_t& x = rng_[i];
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    return (float)x / 2147483648.0f - 1.0f;
}

void MockCycleSource::inject(size_t i, MockFault f, uint32_t count) {
    if (i >= NUM_SENSORS) return;
    switch (f) {
        case MockFault::None:       disc_[i] = false; sat_left_[i] = 0; err_left_[i] = 0; break;
        case MockFault::Saturate:   sat_left_[i] = count; break;
        case MockFault::ReadError:  err_left_[i] = count; break;
        case MockFault::Disconnect: disc_[i] = true; break;
    }
}

RawCycle MockCycleSource::read(uint64_t t_us) {
    RawCycle c;
    c.timestamp_us = t_us;
    const double t = (double)t_us * 1e-6;
    const bool shaking = t_us >= cfg_.still_until_us;

    for (size_t i = 0; i < NUM_SENSORS; ++i) {
        const MockSensorConfig& sc = cfg_.sensor[i];
        RawSlot& s = c.slot[i];
        s.status = ReadStatus::Failed;
        if (!sc.present || disc_[i]) continue;
        if (err_left_[i] > 0) { --err_left_[i]; continue; }

        double v = sc.bias_counts + sc.noise_counts * noise(i);
        if (shaking) v += sc.amp_counts * sin(2.0 * kPi * sc.shake_hz * t);
        if (sat_left_[i] > 0) { --sat_left_[i]; v = 32767.0; }
        if (v > 32767.0)  v = 32767.0;
        if (v < -32768.0) v = -32768.0;
        s.x = (int16_t)lround(v);
        s.status = ReadStatus::Ok;
    }
    return c;
}

}  // namespace m2