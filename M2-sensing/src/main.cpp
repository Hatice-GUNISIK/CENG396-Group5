#include <Arduino.h>
#include <Wire.h>
#include <esp_timer.h>
#include "cycle_pipeline.h"
#include "mpu6050.h"
#include "ndjson.h"

using namespace m2;

static const uint32_t PERIOD_US        = 10000;    // 100 Hz
static const uint64_t STATUS_PERIOD_US = 2000000;  // status record every 2 s

// Demo setup: two MPU6050s, each on its own I2C bus at address 0x68.
struct ImuPort {
    size_t      slot;      // which pipeline slot this IMU fills
    TwoWire&    bus;
    int         sda, scl;
    const char* bus_name;
};
static ImuPort kPorts[] = {
    {BASE,    Wire,  21, 22, "Wire"},    // default pins
    {FLOOR_3, Wire1, 25, 26, "Wire1"},
};
static const size_t NUM_IMUS = sizeof(kPorts) / sizeof(kPorts[0]);

static Mpu6050 imus[NUM_IMUS] = {Mpu6050(0x68, Wire), Mpu6050(0x68, Wire1)};

static PipelineConfig makeConfig() {
    PipelineConfig pc;
    for (size_t i = 0; i < NUM_SENSORS; ++i) pc.enabled[i] = false;
    for (size_t k = 0; k < NUM_IMUS; ++k) pc.enabled[kPorts[k].slot] = true;
    pc.lsb_per_g      = MPU6050_LSB_PER_G;
    pc.cal_cycles     = 100;   // 1 s of still data at 100 Hz
    pc.cal_max_spread = 500;   // counts; tune on the real sensor
    pc.lost_after     = 5;     // 50 ms at 100 Hz
    return pc;
}
static CyclePipeline pipeline(makeConfig());

static StreamInfo si;
static char       line[2048];
static char       filters[512];
static char       notes[256];
static uint32_t   dropped = 0;
static uint64_t   next_us = 0;
static uint64_t   next_status_us = 0;

// Never block sampling: if the serial buffer is full, drop the line and count it.
static void sendLine(size_t n) {
    if (n == 0) return;  // did not fit in `line`
    if ((size_t)Serial.availableForWrite() < n) { ++dropped; return; }
    Serial.write((const uint8_t*)line, n);
}

static const char* filterText(bool is6500) {
    return is6500
        ? "MPU-6500 accelerometer digital low-pass: A_DLPF_CFG=2, bandwidth 92 Hz, delay 7.8 ms (ACCEL_FCHOICE_B=0); internal rate 1 kHz, sampled by polling"
        : "MPU-6050 built-in digital low-pass: DLPF_CFG=2, accelerometer bandwidth 94 Hz, delay 3.0 ms";
}

void setup() {
    Serial.setTxBufferSize(4096);
    Serial.begin(921600);
    delay(1000);

    bool any6500 = false, all6500 = true;
    for (size_t k = 0; k < NUM_IMUS; ++k) {
        const ImuPort& p = kPorts[k];
        p.bus.begin(p.sda, p.scl);
        p.bus.setClock(400000);
        p.bus.setTimeOut(5);   // ms: a loose wire must not stall the loop

        const bool found  = imus[k].begin();
        const bool is6500 = (imus[k].whoAmI() == 0x70);
        // Chip type is only known if it answered; an absent sensor does not decide the filter text.
        if (found) { any6500 |= is6500; all6500 &= is6500; }
        Serial.printf("# %s: %s on %s (SDA=GPIO%d, SCL=GPIO%d) at 0x68: %s (WHO_AM_I=0x%02X)\n",
                      sensorName(p.slot), is6500 ? "MPU-6500-type chip" : "MPU6050",
                      p.bus_name, p.sda, p.scl, found ? "found" : "NOT FOUND", imus[k].whoAmI());
    }
    Serial.println("# keep the sensors still for 1 s while they calibrate");

    si.sample_rate_hz = 100;
    si.full_scale_g   = 4;
    if (!any6500)      snprintf(filters, sizeof(filters), "%s; no other filtering", filterText(false));
    else if (all6500)  snprintf(filters, sizeof(filters), "%s; no other filtering", filterText(true));
    else               snprintf(filters, sizeof(filters), "mixed chips: %s / %s; no other filtering",
                                filterText(false), filterText(true));
    si.filters = filters;
    snprintf(notes, sizeof(notes), "demo setup: two IMUs, %s on %s and %s on %s, one I2C bus each%s",
             sensorName(kPorts[0].slot), kPorts[0].bus_name,
             sensorName(kPorts[1].slot), kPorts[1].bus_name,
             any6500 ? "; WHO_AM_I 0x70 (MPU-6500 type) seen on a module sold as MPU-6050" : "");
    si.notes    = notes;
    si.clock    = "device_monotonic, single board; both IMUs read back to back in each cycle";
    si.firmware = "m2-0.3.0-demo";

    next_us = (uint64_t)esp_timer_get_time();
}

void loop() {
    const uint64_t now = (uint64_t)esp_timer_get_time();
    if (now < next_us) return;
    next_us += PERIOD_US;
    if (next_us <= now) next_us = now + PERIOD_US;   // fell behind: skip ahead, no burst

    RawCycle c;
    c.timestamp_us = (uint64_t)esp_timer_get_time(); // taken just before the reads
    for (size_t k = 0; k < NUM_IMUS; ++k) {
        int16_t x;
        RawSlot& s = c.slot[kPorts[k].slot];
        if (imus[k].read(x)) { s.x = x; s.status = ReadStatus::Ok; }
    }

    const CycleOut o = pipeline.process(c);

    if (c.timestamp_us >= next_status_us) {
        sendLine(formatStatus(line, sizeof(line), si, c.timestamp_us, pipeline, o, dropped));
        next_status_us = c.timestamp_us + STATUS_PERIOD_US;
    }
    sendLine(formatMeasurement(line, sizeof(line), si, o));
    for (uint8_t e = 0; e < o.n_events; ++e)
        sendLine(formatEvent(line, sizeof(line), si, o.timestamp_us, o.events[e]));
}
