#include "pipeline.h"
#include <math.h>
#include <stdio.h>

static bool isSat(int16_t v) { return v == INT16_MAX || v == INT16_MIN; }

void convert(const RawSample& s, const Calibration& c, float& ax, float& ay, float& az) {
    ax = (float)(s.x - c.offset[0]) * c.g_per_count;
    ay = (float)(s.y - c.offset[1]) * c.g_per_count;
    az = (float)(s.z - c.offset[2]) * c.g_per_count;
}

const char* csvHeader() { return "seq,sensor_id,timestamp_us,ax_g,ay_g,az_g,flags"; }

int formatCsv(char* buf, size_t n, const Packet& p) {
    return snprintf(buf, n, "%lu,%u,%lu,%.5f,%.5f,%.5f,%u",
                    (unsigned long)p.seq, (unsigned)p.sensor_id,
                    (unsigned long)p.timestamp, p.ax, p.ay, p.az, (unsigned)p.flags);
}

Pipeline::Pipeline(uint32_t period_us, LogSink sink)
    : period_us_(period_us), sink_(sink) {}

void Pipeline::setCalibration(uint8_t id, const Calibration& c) {
    if (id < MAX_SENSORS) cal_[id] = c;
}

// Stage 1: validity. Flags the sample; never drops it, so the log shows every fault.
uint8_t Pipeline::validate(const RawSample& s) {
    State& st = state_[s.sensor_id];
    uint8_t flags = 0;

    if (isSat(s.x) || isSat(s.y) || isSat(s.z)) flags |= FLAG_SATURATED;

    if (st.seen) {
        uint32_t dt = s.timestamp - st.last_ts;      // unsigned math is wrap-safe
        if (dt == 0 || dt >= 0x80000000u)            flags |= FLAG_BACKWARDS;
        else if (dt > period_us_ + period_us_ / 2)   flags |= FLAG_GAP;
        if (!(flags & FLAG_BACKWARDS)) st.last_ts = s.timestamp;
    } else {
        st.last_ts = s.timestamp;
    }
    st.seen = true;
    st.silent = false;
    return flags;
}

void Pipeline::process(const RawSample& s) {
    if (s.sensor_id >= MAX_SENSORS) return;
    Packet p{};
    p.seq       = seq_++;
    p.sensor_id = s.sensor_id;
    p.timestamp = s.timestamp;
    p.flags     = validate(s);
    convert(s, cal_[s.sensor_id], p.ax, p.ay, p.az);
    emit(p);
}

// A sensor with no sample for 10 periods gets one SILENT row (NaN values).
void Pipeline::tick(uint32_t now_us) {
    for (uint8_t id = 0; id < MAX_SENSORS; ++id) {
        State& st = state_[id];
        if (!st.seen || st.silent) continue;
        uint32_t age = now_us - st.last_ts;
        if (age > 10 * period_us_ && age < 0x80000000u) {
            Packet p{};
            p.seq = seq_++;
            p.sensor_id = id;
            p.timestamp = now_us;
            p.ax = p.ay = p.az = NAN;
            p.flags = FLAG_SILENT;
            st.silent = true;
            emit(p);
        }
    }
}

// Stage 3 + 4: package into CSV line, hand to the sink
void Pipeline::emit(const Packet& p) {
    if (!sink_) return;
    char buf[96];
    formatCsv(buf, sizeof(buf), p);
    sink_(buf);
}