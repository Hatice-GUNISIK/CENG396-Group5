#pragma once
#include <stddef.h>
#include <stdint.h>
#include "raw_sample.h"

constexpr uint8_t MAX_SENSORS = 4;

enum : uint8_t {
    FLAG_SATURATED = 1,
    FLAG_GAP       = 2,
    FLAG_BACKWARDS = 4,
    FLAG_SILENT    = 8,
};

struct Calibration {
    int16_t offset[3]   = {0, 0, 0};          // bias in raw counts (x, y, z)
    float   g_per_count = 1.0f / 16384.0f;    // +/-2 g, 16-bit
};

struct Packet {
    uint32_t seq;
    uint8_t  sensor_id;
    uint32_t timestamp;
    float    ax, ay, az;   // g
    uint8_t  flags;
};

typedef void (*LogSink)(const char* line);

// Stage 2: unit conversion + calibration
void convert(const RawSample& s, const Calibration& c, float& ax, float& ay, float& az);
// Stage 4 helpers: CSV format
const char* csvHeader();
int formatCsv(char* buf, size_t n, const Packet& p);

class Pipeline {
public:
    Pipeline(uint32_t period_us, LogSink sink);
    void setCalibration(uint8_t id, const Calibration& c);
    void process(const RawSample& s);        // one sample through all stages
    void tick(uint32_t now_us);              // reports sensors that went silent
    uint8_t validate(const RawSample& s);    // stage 1 (public for tests)
private:
    struct State { bool seen = false; bool silent = false; uint32_t last_ts = 0; };
    void emit(const Packet& p);
    State       state_[MAX_SENSORS];
    Calibration cal_[MAX_SENSORS];
    uint32_t    period_us_;
    uint32_t    seq_ = 0;
    LogSink     sink_;
};