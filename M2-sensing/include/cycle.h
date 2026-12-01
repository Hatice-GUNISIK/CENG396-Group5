#pragma once
#include <stddef.h>
#include <stdint.h>

namespace m2 {

constexpr size_t NUM_SENSORS = 4;
enum SensorId : uint8_t { BASE = 0, STAGE = 1, FLOOR_1 = 2, FLOOR_3 = 3 };

inline const char* sensorName(size_t i) {
    static const char* const names[NUM_SENSORS] = {"BASE", "STAGE", "FLOOR_1", "FLOOR_3"};
    return i < NUM_SENSORS ? names[i] : "?";
}

//input: what acquisition hands to the pipeline 
enum class ReadStatus : uint8_t { Ok, Failed };

struct RawSlot {
    int16_t    x = 0;                          // raw counts, X axis
    ReadStatus status = ReadStatus::Failed;
};

struct RawCycle {
    uint64_t timestamp_us = 0;                 // monotonic, taken when the sensors were read
    RawSlot  slot[NUM_SENSORS];
};

//  output: what the pipeline hands to the writers 
enum class Reason : uint8_t { Ok, Saturated, ReadError, Disconnected, NotCalibrated };

inline const char* reasonName(Reason r) {
    switch (r) {
        case Reason::Ok:            return "ok";
        case Reason::Saturated:     return "saturated";
        case Reason::ReadError:     return "read_error";
        case Reason::Disconnected:  return "disconnected";
        case Reason::NotCalibrated: return "not_calibrated";
    }
    return "?";
}

struct SlotOut {
    bool   valid = false;
    float  accel_m_s2 = 0.0f;                  // meaningful only when valid
    Reason reason = Reason::NotCalibrated;
};

enum class EventKind : uint8_t { SensorLost, SensorRecovered, SaturationStart, SaturationEnd };

inline const char* eventName(EventKind k) {
    switch (k) {
        case EventKind::SensorLost:       return "sensor_lost";
        case EventKind::SensorRecovered:  return "sensor_recovered";
        case EventKind::SaturationStart:  return "saturation_start";
        case EventKind::SaturationEnd:    return "saturation_end";
    }
    return "?";
}

struct Event {
    EventKind   kind = EventKind::SensorLost;
    uint8_t     sensor = 0;
    const char* detail = "";                   // static string, goes into the event's "reason" text
};

constexpr size_t MAX_EVENTS_PER_CYCLE = 2 * NUM_SENSORS;

struct CycleOut {
    uint64_t timestamp_us = 0;
    uint32_t sequence = 0;
    SlotOut  slot[NUM_SENSORS];
    Event    events[MAX_EVENTS_PER_CYCLE];
    uint8_t  n_events = 0;
};

}  // namespace m2