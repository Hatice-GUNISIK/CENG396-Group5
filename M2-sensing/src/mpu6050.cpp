#ifdef ARDUINO
#include "mpu6050.h"

namespace {
constexpr uint8_t REG_SMPLRT_DIV   = 0x19;
constexpr uint8_t REG_CONFIG       = 0x1A;
constexpr uint8_t REG_ACCEL_CONFIG = 0x1C;
constexpr uint8_t REG_ACCEL_XOUT_H = 0x3B;
constexpr uint8_t REG_PWR_MGMT_1   = 0x6B;
constexpr uint8_t REG_WHO_AM_I     = 0x75;
constexpr uint8_t REG_ACCEL_CONFIG2   = 0x1D;  // MPU-6500 only: accelerometer low-pass
constexpr uint8_t CFG_ACCEL_DLPF_92HZ = 0x02;  // ACCEL_FCHOICE_B = 0, A_DLPF_CFG = 2
constexpr uint8_t WHO_AM_I_MPU6500    = 0x70;

constexpr uint8_t CFG_DLPF_94HZ = 0x02;  // DLPF_CFG = 2: accelerometer bandwidth 94 Hz
constexpr uint8_t CFG_RANGE_4G  = 0x08;  // AFS_SEL = 1: +/-4 g
}  // namespace

Mpu6050::Mpu6050(uint8_t addr, TwoWire& bus) : addr_(addr), bus_(bus) {}

bool Mpu6050::writeReg(uint8_t reg, uint8_t val) {
    bus_.beginTransmission(addr_);
    bus_.write(reg);
    bus_.write(val);
    return bus_.endTransmission() == 0;
}

bool Mpu6050::readRegs(uint8_t reg, uint8_t* buf, size_t n) {
    bus_.beginTransmission(addr_);
    bus_.write(reg);
    if (bus_.endTransmission(false) != 0) return false;
    if (bus_.requestFrom((int)addr_, (int)n) != (int)n) return false;
    for (size_t i = 0; i < n; ++i) buf[i] = bus_.read();
    return true;
}

bool Mpu6050::configure() {
    if (!readRegs(REG_WHO_AM_I, &who_, 1)) return false;
    if (!writeReg(REG_PWR_MGMT_1, 0x01)) return false;   // leave sleep, clock from the gyro PLL
    delay(5);
    bool ok = writeReg(REG_CONFIG, CFG_DLPF_94HZ)         // MPU-6050: accel + gyro low-pass; MPU-6500: gyro only
           && writeReg(REG_SMPLRT_DIV, 0)
           && writeReg(REG_ACCEL_CONFIG, CFG_RANGE_4G);
    if (ok && who_ == WHO_AM_I_MPU6500)
        ok = writeReg(REG_ACCEL_CONFIG2, CFG_ACCEL_DLPF_92HZ);
    return ok;
}

bool Mpu6050::begin() {
    if (writeReg(REG_PWR_MGMT_1, 0x80)) delay(100);       // full reset, first start only
    ready_ = configure();
    return ready_;
}

bool Mpu6050::read(int16_t& x) {
    if (!ready_) {
        const uint32_t now = millis();
        if (now - last_try_ms_ < 500) return false;       // retry at most twice a second
        last_try_ms_ = now;
        ready_ = configure();
        if (!ready_) return false;
    }
    uint8_t b[2];
    if (!readRegs(REG_ACCEL_XOUT_H, b, 2)) { ready_ = false; return false; }
    x = (int16_t)((b[0] << 8) | b[1]);
    return true;
}
#endif