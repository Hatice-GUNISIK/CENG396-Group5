#pragma once
#include <stdint.h>

struct RawSample {
    uint8_t  sensor_id;
    uint32_t timestamp;
    int16_t  x;
    int16_t  y;
    int16_t  z;
};