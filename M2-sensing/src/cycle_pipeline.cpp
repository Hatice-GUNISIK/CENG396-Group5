#include "cycle_pipeline.h"

namespace m2 {

static const double kG = 9.80665;

static void addEvent(CycleOut& out, EventKind k, uint8_t sensor, const char* detail) {
    if (out.n_events >= MAX_EVENTS_PER_CYCLE) return;
    Event& e = out.events[out.n_events++];
    e.kind = k;
    e.sensor = sensor;
    e.detail = detail;
}

CyclePipeline::CyclePipeline(const PipelineConfig& cfg) : cfg_(cfg) {}

void CyclePipeline::resetWindow(State& s) { s.sum = 0; s.n = 0; s.lo = 0; s.hi = 0; }

float CyclePipeline::biasMs2(size_t i) const {
    return (float)(st_[i].bias_counts * kG / cfg_.lsb_per_g);
}

CycleOut CyclePipeline::process(const RawCycle& in) {
    CycleOut out;
    out.timestamp_us = in.timestamp_us;
    out.sequence = seq_++;                       // exactly +1 per cycle, whatever happens to the sensors

    for (size_t i = 0; i < NUM_SENSORS; ++i) {
        State&         s  = st_[i];
        SlotOut&       o  = out.slot[i];
        const RawSlot& r  = in.slot[i];
        const uint8_t  id = (uint8_t)i;

        // Sensors that do not exist: reported as disconnected, no events.
        if (!cfg_.enabled[i]) { o.valid = false; o.reason = Reason::Disconnected; continue; }

        // Stage 1a: did the read work?
        if (r.status == ReadStatus::Failed) {
            if (s.fail_run < 255) ++s.fail_run;
            s.saturated = false;
            resetWindow(s);
            if (s.fail_run >= cfg_.lost_after) {
                o.reason = Reason::Disconnected;
                if (!s.lost) { s.lost = true; addEvent(out, EventKind::SensorLost, id, "read failed repeatedly"); }
            } else {
                o.reason = Reason::ReadError;
            }
            continue;
        }
        s.fail_run = 0;
        if (s.lost) { s.lost = false; addEvent(out, EventKind::SensorRecovered, id, "reads working again"); }

        // Stage 1b: saturation (raw value pinned at the 16-bit limit)
        const bool sat = (r.x == INT16_MAX || r.x == INT16_MIN);
        if (sat != s.saturated) {
            s.saturated = sat;
            addEvent(out, sat ? EventKind::SaturationStart : EventKind::SaturationEnd, id,
                     sat ? "reading at full scale" : "reading back in range");
        }
        if (sat) { resetWindow(s); o.reason = Reason::Saturated; continue; }

        // Stage 2: startup calibration. Average still cycles; restart if the sensor moves.
        if (!s.calibrated) {
            if (s.n == 0) { s.lo = r.x; s.hi = r.x; s.sum = 0; }
            if (r.x < s.lo) s.lo = r.x;
            if (r.x > s.hi) s.hi = r.x;
            if ((int32_t)s.hi - (int32_t)s.lo > cfg_.cal_max_spread) {
                s.lo = r.x; s.hi = r.x; s.sum = 0; s.n = 0;
            }
            s.sum += r.x;
            ++s.n;
            if (s.n >= cfg_.cal_cycles) {
                s.bias_counts = (double)s.sum / (double)s.n;
                s.calibrated = true;
            }
            o.reason = Reason::NotCalibrated;
            continue;
        }

        // Stage 3: convert to m/s^2 with the bias removed
        o.valid = true;
        o.reason = Reason::Ok;
        o.accel_m_s2 = (float)(((double)r.x - s.bias_counts) * kG / cfg_.lsb_per_g);
    }
    return out;
}

}  // namespace m2