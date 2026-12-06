#include <cstdio>
#include <cstring>
#include <string>
#include "cycle_pipeline.h"
#include "mock_cycle_source.h"
#include "ndjson.h"

using namespace m2;

int main(int argc, char** argv) {
    const char* path = argc > 1 ? argv[1] : "cycle_log.csv";
    // Optional setup: "one" = only BASE (old demo), "two" = BASE + FLOOR_3 (two-IMU demo), else all four.
    const char* setup = argc > 2 ? argv[2] : "all";
    bool present[NUM_SENSORS] = {true, true, true, true};
    if (std::strcmp(setup, "one") == 0) {
        for (size_t i = 0; i < NUM_SENSORS; ++i) present[i] = (i == BASE);
    } else if (std::strcmp(setup, "two") == 0) {
        for (size_t i = 0; i < NUM_SENSORS; ++i) present[i] = (i == BASE || i == FLOOR_3);
    } else {
        setup = "all";
    }
    const bool all_sensors = std::strcmp(setup, "all") == 0;

    std::string json_path = path;
    size_t dot = json_path.rfind('.');
    if (dot != std::string::npos) json_path.resize(dot);
    json_path += ".ndjson";

    FILE* csv  = std::fopen(path, "w");
    FILE* json = std::fopen(json_path.c_str(), "wb");   // binary: keep '\n' as one byte on Windows
    if (!csv || !json) { std::perror("fopen"); return 1; }

    const uint64_t period_us = 5000;   // 200 Hz
    const uint32_t cycles    = 2000;   // 10 s

    MockCycleConfig mc;
    const float amp[NUM_SENSORS] = {2000.0f, 1800.0f, 3000.0f, 4500.0f};  // upper floors sway more
    for (size_t i = 0; i < NUM_SENSORS; ++i) {
        mc.sensor[i].amp_counts  = amp[i];
        mc.sensor[i].seed        = 1000 + 111 * (uint32_t)i;
        mc.sensor[i].bias_counts = (int16_t)(100 + 25 * (int)i);
        mc.sensor[i].present     = present[i];
    }
    MockCycleSource src(mc);

    PipelineConfig pc;
    for (size_t i = 0; i < NUM_SENSORS; ++i) pc.enabled[i] = present[i];
    CyclePipeline pipe(pc);

    StreamInfo si;
    si.sample_rate_hz = (int)(1000000 / period_us);
    if (std::strcmp(setup, "one") == 0) si.notes = "demo setup: only BASE is connected";
    if (std::strcmp(setup, "two") == 0) si.notes = "demo setup: two IMUs, BASE and FLOOR_3, one I2C bus each";

    std::fprintf(csv, "sequence,t_ms,sensor,ax_m_s2,valid,reason\n");

    char line[1024];
    auto emit = [&](size_t n) {
        if (n) std::fwrite(line, 1, n, json);
        else   std::fprintf(stderr, "NDJSON line did not fit in the buffer\n");
    };
    uint64_t next_status_us = 0;

    for (uint32_t k = 0; k < cycles; ++k) {
        const uint64_t t = (uint64_t)k * period_us;
        if (all_sensors) {
            if (k == 800)  src.inject(FLOOR_1, MockFault::Saturate, 3);   // 4.0 s
            if (k == 1000) src.inject(FLOOR_3, MockFault::ReadError, 3);  // 5.0 s, too short to count as lost
            if (k == 1200) src.inject(STAGE,   MockFault::Disconnect);    // 6.0 s unplugged
            if (k == 1600) src.inject(STAGE,   MockFault::None);          // 8.0 s plugged back in
        } else if (std::strcmp(setup, "two") == 0) {
            if (k == 800)  src.inject(FLOOR_3, MockFault::Saturate, 3);   // 4.0 s
            if (k == 1000) src.inject(BASE,    MockFault::ReadError, 3);  // 5.0 s, too short to count as lost
            if (k == 1200) src.inject(FLOOR_3, MockFault::Disconnect);    // 6.0 s: one bus unplugged
            if (k == 1600) src.inject(FLOOR_3, MockFault::None);          // 8.0 s plugged back in
        }

        const CycleOut o = pipe.process(src.read(t));

        // CSV log, one row per sensor per cycle
        for (size_t i = 0; i < NUM_SENSORS; ++i) {
            const SlotOut& s = o.slot[i];
            std::fprintf(csv, "%lu,%.3f,%s,", (unsigned long)o.sequence,
                         o.timestamp_us / 1000.0, sensorName(i));
            if (s.valid) std::fprintf(csv, "%.4f", s.accel_m_s2);
            std::fprintf(csv, ",%d,%s\n", s.valid ? 1 : 0, reasonName(s.reason));
        }

        // NDJSON stream: status first and every 2 s, then the measurement, then events
        if (t >= next_status_us) {
            emit(formatStatus(line, sizeof(line), si, t, pipe, o, 0));
            next_status_us += 2000000;
        }
        emit(formatMeasurement(line, sizeof(line), si, o));
        for (uint8_t e = 0; e < o.n_events; ++e) {
            emit(formatEvent(line, sizeof(line), si, o.timestamp_us, o.events[e]));
            std::printf("t=%9.3f ms  %-17s %-8s %s\n", o.timestamp_us / 1000.0,
                        eventName(o.events[e].kind), sensorName(o.events[e].sensor),
                        o.events[e].detail);
        }
    }
    std::fclose(csv);
    std::fclose(json);

    std::printf("\ncalibration:\n");
    for (size_t i = 0; i < NUM_SENSORS; ++i) {
        if (pipe.calibrated(i)) std::printf("  %-8s bias %+.4f m/s2\n", sensorName(i), pipe.biasMs2(i));
        else                    std::printf("  %-8s not calibrated\n", sensorName(i));
    }
    std::printf("wrote %s and %s\n", path, json_path.c_str());
    return 0;
}