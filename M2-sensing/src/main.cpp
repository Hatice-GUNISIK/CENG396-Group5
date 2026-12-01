#include <Arduino.h>
#include <Wire.h>
#include <esp_timer.h>
#include "cycle_pipeline.h"
#include "mpu6050.h"
#include "ndjson.h"

using namespace m2;

static const uint32_t PERIOD_US        = 10000;    // 100 Hz
static const uint64_t STATUS_PERIOD_US = 2000000;  // status record every 2 s
static const size_t   kBaseSlot        = 0;        // demo: the one sensor is BASE

static Mpu6050 imu(0x68);
 
static PipelineConfig makeConfig() {
    PipelineConfig pc;
    for (size_t i = 1; i < NUM_SENSORS; ++i) pc.enabled[i] = false;  // demo: only BASE exists
    pc.lsb_per_g      = MPU6050_LSB_PER_G;
    pc.cal_cycles     = 100;   // 1 s of still data at 100 Hz
    pc.cal_max_spread = 500;   // counts; tune on the real sensor
    pc.lost_after     = 5;     // 50 ms at 100 Hz
    return pc;
}
static CyclePipeline pipeline(makeConfig());

static StreamInfo si;
static char       line[1024];
static uint32_t   dropped = 0;
static uint64_t   next_us = 0;
static uint64_t   next_status_us = 0;

// Never block sampling: if the serial buffer is full, drop the line and count it.
static void sendLine(size_t n) {
    if (n == 0) return;  // did not fit in `line`
    if ((size_t)Serial.availableForWrite() < n) { ++dropped; return; }
    Serial.write((const uint8_t*)line, n);
}

void setup() {
    Serial.setTxBufferSize(4096);
    Serial.begin(921600);
    delay(1000);

    Wire.begin();              // default pins: SDA = GPIO21, SCL = GPIO22
    Wire.setClock(400000);
    Wire.setTimeOut(5);        // ms: a loose wire must not stall the loop

    const bool found = imu.begin();
    const bool is6500 = (imu.whoAmI() == 0x70);
    Serial.printf("# %s at 0x68: %s (WHO_AM_I=0x%02X)\n",
                  is6500 ? "MPU-6500-type chip" : "MPU6050",
                  found ? "found" : "NOT FOUND", imu.whoAmI());
    Serial.println("# keep the sensor still for 1 s while it calibrates");
    

    si.sample_rate_hz = 100;
    si.full_scale_g   = 4;
    si.filters = is6500
        ? "MPU-6500 accelerometer digital low-pass: A_DLPF_CFG=2, bandwidth 92 Hz, delay 7.8 ms (ACCEL_FCHOICE_B=0); internal rate 1 kHz, sampled by polling; no other filtering"
        : "MPU-6050 built-in digital low-pass: DLPF_CFG=2, accelerometer bandwidth 94 Hz, delay 3.0 ms; no other filtering";
    si.notes   = is6500
        ? "demo setup: only BASE is connected; chip reports WHO_AM_I 0x70 (MPU-6500 type), sold as MPU-6050"
        : "demo setup: only BASE is connected";
    si.firmware       = "m2-0.2.0-demo";

    next_us = (uint64_t)esp_timer_get_time();
}

void loop() {
    const uint64_t now = (uint64_t)esp_timer_get_time();
    if (now < next_us) return;
    next_us += PERIOD_US;
    if (next_us <= now) next_us = now + PERIOD_US;   // fell behind: skip ahead, no burst

    RawCycle c;
    c.timestamp_us = (uint64_t)esp_timer_get_time(); // taken just before the read
    int16_t x;
    if (imu.read(x)) { c.slot[kBaseSlot].x = x; c.slot[kBaseSlot].status = ReadStatus::Ok; }

    const CycleOut o = pipeline.process(c);

    if (c.timestamp_us >= next_status_us) {
        sendLine(formatStatus(line, sizeof(line), si, c.timestamp_us, pipeline, o, dropped));
        next_status_us = c.timestamp_us + STATUS_PERIOD_US;
    }
    sendLine(formatMeasurement(line, sizeof(line), si, o));
    for (uint8_t e = 0; e < o.n_events; ++e)
        sendLine(formatEvent(line, sizeof(line), si, o.timestamp_us, o.events[e]));
}