#include "ndjson.h"
#include <stdarg.h>
#include <stdio.h>

namespace m2 {
namespace {

// Appends formatted text to a fixed buffer and remembers if it ever ran out of room.
struct Out {
    char*  buf;
    size_t cap;
    size_t len = 0;
    bool   ok;
    Out(char* b, size_t c) : buf(b), cap(c), ok(c > 0) {}

    void fmt(const char* f, ...) {
        if (!ok) return;
        va_list a;
        va_start(a, f);
        int n = vsnprintf(buf + len, cap - len, f, a);
        va_end(a);
        if (n < 0 || (size_t)n >= cap - len) { ok = false; return; }
        len += (size_t)n;
    }

    // Quoted JSON string with the characters JSON requires escaped.
    void str(const char* s) {
        fmt("\"");
        for (; *s; ++s) {
            unsigned char ch = (unsigned char)*s;
            if (ch == '"' || ch == '\\') fmt("\\%c", ch);
            else if (ch < 0x20)          fmt("\\u%04x", ch);
            else                         fmt("%c", ch);
        }
        fmt("\"");
    }

    size_t finish() { fmt("\n"); return ok ? len : 0; }
};

}  // namespace

size_t formatMeasurement(char* buf, size_t cap, const StreamInfo& si, const CycleOut& c) {
    Out o(buf, cap);
    o.fmt("{\"type\":\"measurement\",\"schema_version\":1,\"source\":");
    o.str(si.source);
    o.fmt(",\"trial_id\":");
    o.str(si.trial_id);
    o.fmt(",\"sequence\":%lu,\"t_ms\":%.3f,\"timing_basis\":\"device_monotonic\",\"sensors\":[",
          (unsigned long)c.sequence, c.timestamp_us / 1000.0);
    for (size_t i = 0; i < NUM_SENSORS; ++i) {
        const SlotOut& s = c.slot[i];
        o.fmt("%s{\"id\":\"%s\",\"ax_m_s2\":", i ? "," : "", sensorName(i));
        if (s.valid) o.fmt("%.4f", s.accel_m_s2);
        else         o.fmt("null");
        o.fmt(",\"valid\":%s,\"reason\":\"%s\"}", s.valid ? "true" : "false", reasonName(s.reason));
    }
    o.fmt("]}");
    return o.finish();
}

size_t formatEvent(char* buf, size_t cap, const StreamInfo& si, uint64_t t_us, const Event& e) {
    Out o(buf, cap);
    o.fmt("{\"type\":\"event\",\"schema_version\":1,\"source\":");
    o.str(si.source);
    o.fmt(",\"t_ms\":%.3f,\"kind\":\"%s\",\"sensor_id\":\"%s\",\"reason\":",
          t_us / 1000.0, eventName(e.kind), sensorName(e.sensor));
    o.str(e.detail);
    o.fmt("}");
    return o.finish();
}

size_t formatStatus(char* buf, size_t cap, const StreamInfo& si, uint64_t t_us,
                    const CyclePipeline& pipe, const CycleOut& last, uint32_t dropped_lines) {
    bool degraded = false;                       // directive: at least one sensor invalid
    for (size_t i = 0; i < NUM_SENSORS; ++i) if (!last.slot[i].valid) degraded = true;

    Out o(buf, cap);
    o.fmt("{\"type\":\"status\",\"schema_version\":1,\"source\":");
    o.str(si.source);
    o.fmt(",\"t_ms\":%.3f,\"state\":\"%s\",\"sample_rate_hz\":%d,\"full_scale_g\":%d,"
          "\"gravity_removed\":true,\"bias_m_s2\":{",
          t_us / 1000.0, degraded ? "degraded" : "ok", si.sample_rate_hz, si.full_scale_g);
    for (size_t i = 0; i < NUM_SENSORS; ++i) {
        o.fmt("%s\"%s\":", i ? "," : "", sensorName(i));
        if (pipe.calibrated(i)) o.fmt("%.4f", pipe.biasMs2(i));
        else                    o.fmt("null");
    }
    o.fmt("},\"x_axis\":");
    o.str(si.x_axis);
    o.fmt(",\"placement\":{");
    for (size_t i = 0; i < NUM_SENSORS; ++i) {
        o.fmt("%s\"%s\":", i ? "," : "", sensorName(i));
        o.str(si.placement[i]);
    }
    o.fmt("},\"filters\":");
    o.str(si.filters);
    o.fmt(",\"clock\":");
    o.str(si.clock);
    o.fmt(",\"dropped_lines\":%lu,\"firmware\":", (unsigned long)dropped_lines);
    o.str(si.firmware);
    o.fmt(",\"notes\":");
    o.str(si.notes);
    o.fmt("}");
    return o.finish();
}

}  // namespace m2