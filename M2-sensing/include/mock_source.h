#pragma once
#include "raw_sample.h"

enum class Fault : uint8_t {
    None,              // clears Silence
    Saturated,         // next `count` samples have x pinned at full scale
    SkippedTimestamp,  // next `count` samples are dropped (gap in time)
    Silence            // sensor stops producing until Fault::None
};

struct MockConfig {
    uint8_t  sensor_id = 0;
    float    shake_hz  = 2.0f;
    float    amp[3]    = {4000.0f, 1500.0f, 0.0f};  // sine amplitude, counts
    int16_t  offset[3] = {120, -80, 16444};         // bias + 1 g on z, counts
    float    noise     = 30.0f;                     // uniform noise, +/- counts
    uint32_t seed      = 12345;
};

class MockSource {
public:
    explicit MockSource(const MockConfig& cfg);
    // Returns false if no sample is produced at this call (dropped / silent).
    bool read(uint32_t t_us, RawSample& out);
    void injectFault(Fault f, uint32_t count = 1);
private:
    float noise();
    MockConfig cfg_;
    uint32_t   rng_;
    uint32_t   sat_  = 0;
    uint32_t   drop_ = 0;
    bool       silent_ = false;
};