#pragma once
#include <stddef.h>
#include "cycle.h"
#include "cycle_pipeline.h"

namespace m2 {

// Fixed facts about this producer. Fill in the real values once the hardware is mounted.
struct StreamInfo {
    const char* source         = "m2_imu";
    const char* trial_id       = "none";
    int         sample_rate_hz = 200;
    int         full_scale_g   = 2;
    const char* x_axis         = "not yet defined";
    const char* placement[NUM_SENSORS] = {"lower base centre", "stage centre",
                                          "floor 1 centre", "roof centre"};
    const char* filters        = "none";   // must describe the MPU6050's built-in low-pass setting
    const char* clock          = "device_monotonic, single board";
    const char* firmware       = "m2-0.1.0";
    const char* notes          = "";
};

// Each returns the bytes written including the final '\n', or 0 if `cap` is too small.
size_t formatMeasurement(char* buf, size_t cap, const StreamInfo& si, const CycleOut& c);
size_t formatEvent(char* buf, size_t cap, const StreamInfo& si, uint64_t t_us, const Event& e);
size_t formatStatus(char* buf, size_t cap, const StreamInfo& si, uint64_t t_us,
                    const CyclePipeline& pipe, const CycleOut& last, uint32_t dropped_lines);

}  // namespace m2