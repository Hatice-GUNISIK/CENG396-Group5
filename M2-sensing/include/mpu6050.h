#pragma once
#ifdef ARDUINO
#include <Arduino.h>
#include <Wire.h>

// Counts per g for the range this driver configures (+/-4 g). Keep PipelineConfig::lsb_per_g
// and the status record's full_scale_g in step with it.
constexpr float MPU6050_LSB_PER_G = 8192.0f;

// Minimal MPU6050 driver: X-axis acceleration only.
class Mpu6050 {
public:
    explicit Mpu6050(uint8_t addr = 0x68, TwoWire& bus = Wire);
    bool    begin();            // reset + configure; false if the chip does not answer
    bool    read(int16_t& x);   // false on any I2C failure; re-configures itself after one
    uint8_t whoAmI() const { return who_; }

private:
    bool writeReg(uint8_t reg, uint8_t val);
    bool readRegs(uint8_t reg, uint8_t* buf, size_t n);
    bool configure();

    uint8_t  addr_;
    TwoWire& bus_;
    uint8_t  who_ = 0;
    bool     ready_ = false;
    uint32_t last_try_ms_ = 0;
};
#endif