#include "mock_source.h"
#include <math.h>

static const double kPi = 3.14159265358979323846;

MockSource::MockSource(const MockConfig& cfg)
    : cfg_(cfg), rng_(cfg.seed ? cfg.seed : 1u) {}

// xorshift32: deterministic, same sequence on laptop and ESP32
float MockSource::noise() {
    rng_ ^= rng_ << 13;
    rng_ ^= rng_ >> 17;
    rng_ ^= rng_ << 5;
    return (float)rng_ / 2147483648.0f - 1.0f;  // [-1, 1)
}

static int16_t clampI16(float v) {
    if (v >= 32767.0f)  return INT16_MAX;
    if (v <= -32768.0f) return INT16_MIN;
    return (int16_t)lroundf(v);
}

void MockSource::injectFault(Fault f, uint32_t count) {
    switch (f) {
        case Fault::None:             silent_ = false; break;
        case Fault::Saturated:        sat_  = count;   break;
        case Fault::SkippedTimestamp: drop_ = count;   break;
        case Fault::Silence:          silent_ = true;  break;
    }
}

bool MockSource::read(uint32_t t_us, RawSample& out) {
    if (silent_) return false;
    if (drop_ > 0) { --drop_; return false; }

    double s = sin(2.0 * kPi * cfg_.shake_hz * ((double)t_us * 1e-6));
    int16_t v[3];
    for (int i = 0; i < 3; ++i)
        v[i] = clampI16(cfg_.offset[i] + cfg_.amp[i] * (float)s + cfg_.noise * noise());
    if (sat_ > 0) { v[0] = INT16_MAX; --sat_; }

    out.sensor_id = cfg_.sensor_id;
    out.timestamp = t_us;
    out.x = v[0]; out.y = v[1]; out.z = v[2];
    return true;
}