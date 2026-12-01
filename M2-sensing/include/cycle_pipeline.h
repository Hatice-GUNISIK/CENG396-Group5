#pragma once
#include "cycle.h"

namespace m2 {

struct PipelineConfig {
    bool     enabled[NUM_SENSORS] = {true, true, true, true};  // sensors that physically exist
    float    lsb_per_g      = 16384.0f;  // 16384 = +/-2 g, 8192 = +/-4 g, 4096 = +/-8 g
    uint16_t cal_cycles     = 200;       // good still cycles averaged for the bias (1 s at 200 Hz)
    int16_t  cal_max_spread = 400;       // counts; the averaging window restarts if the sensor moves more
    uint8_t  lost_after     = 5;         // consecutive failed reads before 'disconnected'
};

class CyclePipeline {
public:
    explicit CyclePipeline(const PipelineConfig& cfg = PipelineConfig());

    // One acquisition cycle in, one output record (plus any events) out.
    CycleOut process(const RawCycle& in);

    // For the status record
    bool  calibrated(size_t i) const { return st_[i].calibrated; }
    float biasMs2(size_t i) const;
    bool  lost(size_t i) const { return st_[i].lost; }

private:
    struct State {
        bool     calibrated = false;
        double   bias_counts = 0.0;
        int64_t  sum = 0;                // calibration window
        uint16_t n = 0;
        int16_t  lo = 0, hi = 0;
        uint8_t  fail_run = 0;           // consecutive failed reads
        bool     lost = false;
        bool     saturated = false;
    };
    static void resetWindow(State& s);

    PipelineConfig cfg_;
    State          st_[NUM_SENSORS];
    uint32_t       seq_ = 0;
};

}  // namespace m2